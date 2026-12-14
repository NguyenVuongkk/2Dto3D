"""Dựng khối 3D từ JigModel bằng phép trừ khối (manifold3d)."""
from __future__ import annotations

import numpy as np
from manifold3d import CrossSection, Manifold, OpType
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.polygon import orient

from .materials import DENSITY_MAP
from .model import ENGRAVE_DEPTH, JigModel, _polys, chain_segs, chamfer_sides, path_rule
from .rules import LayerRule
from .step_surfaces import _circumcenter

EPS = 0.02
WELD = 0.012          # mm – gộp đỉnh sát nhau khi xuất STEP dạng lưới


def _center_key(c) -> tuple:
    return round(float(c[0]), 3), round(float(c[1]), 3)


def _angle_grid(model: JigModel, circles, tol: float) -> dict:
    """Số điểm / vòng theo từng tâm cung: mọi cung đồng tâm (tường, vát, đường dao V) chia cùng 1 bộ góc nên
    giao tuyến giữa chúng là cung nằm ngang đúng nghĩa (STEP ghi được mặt trụ / côn thật)."""
    widest: dict = {}
    reach = 0.0                                             # dao V nới bán kính ngoài thêm chừng này
    for n in model.layers_of("VTOOL"):
        r = model.rule(n)
        if r.angle and r.depth and 10 <= r.angle < 180:
            reach = max(reach, (r.depth + 1.0) * np.tan(np.radians(r.angle / 2)))
    for x, y, r in circles:
        widest[_center_key((x, y))] = max(widest.get(_center_key((x, y)), 0.0), r)
    return {c: _turn_steps(r + reach, tol) for c, r in widest.items()}


def _circles(model: JigModel) -> list[tuple]:
    """(tâm x, tâm y, bán kính) của mọi cung / đường tròn gốc trong bản vẽ."""
    out = set()
    for shapes in model.shapes.values():
        for sh in shapes:
            for sg in sh.segs or []:
                if sg[0] == "C":
                    out.add((round(float(sg[1][0]), 4), round(float(sg[1][1]), 4), round(float(sg[2]), 4)))
                elif sg[0] == "A":
                    c = _circumcenter(*sg[1:4])
                    if c is not None:
                        r = np.hypot(sg[1][0] - c[0], sg[1][1] - c[1])
                        out.add((round(float(c[0]), 4), round(float(c[1]), 4), round(float(r), 4)))
    return sorted(out)


def _resample(pts: np.ndarray, circles, tol: float, grid: dict | None = None) -> np.ndarray | None:
    """Lấy lại điểm trên các cung theo góc chuẩn (cùng đường tròn thì cùng bộ điểm), sai số dây cung <= tol.
    Tường hốc, đường vát, đường dao nhờ vậy khớp đỉnh nhau, mặt vát ra đúng mặt côn.
    Trả None nếu đường không có cung nào."""
    n = len(pts) - 1
    if n < 2:
        return None
    closed = np.allclose(pts[0], pts[-1])
    owner = np.full(n, -1)
    best = np.full(n, np.inf)
    c = np.asarray(circles, float).reshape(-1, 3)
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    near = np.nonzero(((c[:, :2] + c[:, 2:] >= lo - 0.01) & (c[:, :2] - c[:, 2:] <= hi + 0.01)).all(axis=1))[0]
    if not len(near):
        return None
    dist = np.hypot(pts[:, 0] - c[near, 0, None], pts[:, 1] - c[near, 1, None])      # (đường tròn, điểm)
    hits = np.abs(dist - c[near, 2, None]) < 4e-3
    for row in np.nonzero(hits.sum(axis=1) >= 3)[0]:
        j, on = near[row], hits[row]
        rel = pts - c[j, :2]
        ang = np.arctan2(rel[:, 1], rel[:, 0])
        step = (np.diff(ang) + np.pi) % (2 * np.pi) - np.pi
        # 2 cung tiếp tuyến: gần điểm nối cả 2 đường tròn đều "trúng", lấy đường khít hơn để giữ đúng điểm nối
        dev = np.abs(dist[row, :-1] - c[j, 2]) + np.abs(dist[row, 1:] - c[j, 2])
        take = (dev < best - 1e-7) & on[:-1] & on[1:] & (np.abs(step) < np.radians(40)) & (np.abs(step) > 1e-9)
        owner[take] = j
        best[take] = dev[take]
    if (owner < 0).all():
        return None
    if closed:                                    # bắt đầu ở chỗ đổi cung để không cắt đôi 1 cung
        cut = np.nonzero(owner != np.roll(owner, 1))[0]
        if len(cut):
            pts = np.vstack([pts[cut[0]:-1], pts[:cut[0] + 1]])
            owner = np.roll(owner, -cut[0])
    out, i = [], 0
    while i < n:
        j = owner[i]
        k = i + 1
        while k < n and owner[k] == j:
            k += 1
        if j < 0 or k - i < 2:
            out.extend(pts[i:k])
        else:
            cx, cy, r = circles[j]
            rel = pts[i:k + 1] - (cx, cy)
            ang = np.unwrap(np.arctan2(rel[:, 1], rel[:, 0]))
            m = (grid or {}).get(_center_key((cx, cy))) or _turn_steps(r, tol)    # điểm / vòng
            d = 2 * np.pi / m
            lo, hi = sorted((ang[0], ang[-1]))
            full = closed and i == 0 and k == n and abs(hi - lo - 2 * np.pi) < 1e-3
            marks = [t * d for t in range(int(np.floor(lo / d)), int(np.ceil(hi / d)) + 1)
                     if full or lo + d / 4 < t * d < hi - d / 4]
            if full:
                marks = [t * d for t in range(m)]
            if ang[-1] < ang[0]:
                marks.reverse()
            if not full:
                out.append(pts[i])
            out.extend(np.array([cx + r * np.cos(a), cy + r * np.sin(a)]) for a in marks)
        i = k
    out.append(out[0] if closed else pts[-1])
    return np.array(out)


def _coarsen(geom, coarse: float, circles, grid=None):
    """Làm thô cung tròn để giảm số mặt; có cung gốc thì lấy điểm theo góc chuẩn."""
    polys = []
    for p in _polys(geom):
        rings, hit = [], False
        for ring in [p.exterior, *p.interiors]:
            c = np.array(ring.coords)
            q = _resample(c, circles, coarse, grid)
            hit = hit or q is not None
            rings.append(c if q is None else q)
        if not hit:
            polys.append(p.simplify(coarse, preserve_topology=True))
            continue
        new = Polygon(rings[0], rings[1:])
        polys.append(new if new.is_valid else p)
    return MultiPolygon([p for p in polys if p.geom_type == "Polygon"])


def _cross_section(geom) -> CrossSection:
    contours = []
    for p in _polys(geom):
        p = orient(p, 1.0)  # ngoài CCW, lỗ CW
        contours.append(np.array(p.exterior.coords)[:-1])
        contours += [np.array(i.coords)[:-1] for i in p.interiors]
    return CrossSection(contours) if contours else CrossSection()


def _prism(geom, z0, z1, coarse: float = 0.0, circles=(), grid=None) -> Manifold:
    if z1 <= z0:
        return Manifold()
    if coarse > 0:
        geom = _coarsen(geom, coarse, circles, grid)
    cs = _cross_section(geom)
    if cs.is_empty():
        return Manifold()
    return Manifold.extrude(cs, z1 - z0).translate((0, 0, z0))


def _chamfer_solids(model: JigModel, pts: np.ndarray, rule: LayerRule, T: float, circles=()):
    c = rule.chamfer or 0
    if c <= 0:
        return []
    rule = path_rule(model, pts, rule)
    if rule is None:
        return []
    normals = chamfer_sides(model, pts, rule)
    if normals is None:
        return []
    if rule.side == "F":
        z0, dz = T - rule.offset, -1.0
    else:
        z0, dz = rule.offset, 1.0
    d = EPS
    # tam giác cắt (n, z): ngoài mép, phía trên mặt -> vát 45°
    prof = [(-d, z0 - dz * d), (c + d, z0 - dz * d), (-d, z0 + dz * (c + d))]
    if circles and (swept := _mitred_sweep(pts, normals, circles, prof)) is not None:
        return swept
    out = []
    for (a, b), n in zip(zip(pts[:-1], pts[1:]), normals):
        if n is None:
            continue
        cloud = [(*(p + n * s), z) for p in (a, b) for s, z in prof]
        out.append(Manifold.hull_points(np.array(cloud)))
    # lấp khe hình nêm giữa 2 đoạn liền nhau (cung tròn chia đoạn, C lớn so với bán kính
    # thì khe lớn, để lại các nêm vật liệu chưa vát): quạt pháp tuyến quanh đỉnh chung
    closed = len(pts) > 2 and np.allclose(pts[0], pts[-1])
    nseg = len(normals)
    for i in range(nseg if closed else nseg - 1):
        n1, n2 = normals[i], normals[(i + 1) % nseg]
        if n1 is None or n2 is None:
            continue
        ang = np.arctan2(n1[0] * n2[1] - n1[1] * n2[0], float(n1 @ n2))
        if abs(ang) < 1e-6:
            continue
        p = pts[i + 1]
        k = max(1, int(np.ceil(abs(ang) / np.radians(10))))
        cloud = []
        for t in np.linspace(0, ang, k + 1):
            c_, s_ = np.cos(t), np.sin(t)
            nn = np.array([c_ * n1[0] - s_ * n1[1], s_ * n1[0] + c_ * n1[1]])
            cloud += [(*(p + nn * s), z) for s, z in prof]
        out.append(Manifold.hull_points(np.array(cloud)))
    return out


def _mitred_sweep(pts, normals, circles, prof):
    """Dải vát liền mạch: 2 đoạn kề nhau dùng chung đúng 1 tiết diện ở đỉnh, nên không có nêm chồng / khe vụn.
    Trên cung, tiết diện đặt theo phương bán kính -> mọi đỉnh nằm đúng trên mặt côn (dùng khi xuất STEP).
    Trả None nếu có góc quá nhọn (dùng cách quạt pháp tuyến)."""
    n = len(normals)
    closed = len(pts) > 2 and np.allclose(pts[0], pts[-1])
    nv = n if closed else n + 1

    c = np.asarray(circles, float).reshape(-1, 3)

    def radial(p, around):
        """Phương bán kính tại đỉnh p của cung chứa 1 trong các đoạn kề, cùng phía với pháp tuyến đoạn."""
        for i in around:
            a, b = pts[i], pts[i + 1]
            on = ((np.abs(np.hypot(*(a - c[:, :2]).T) - c[:, 2]) < 4e-3)
                  & (np.abs(np.hypot(*(b - c[:, :2]).T) - c[:, 2]) < 4e-3)
                  & (np.linalg.norm(b - a) < 2 * c[:, 2] * np.sin(np.radians(20))))
            if on.any():
                j = int(on.argmax())
                v = (p - c[j, :2]) / c[j, 2]
                return v if v @ normals[i] > 0 else -v
        return None

    offs = []
    for v in range(nv):
        around = [i for i in ((v - 1) % n if closed else v - 1, v) if 0 <= i < n and normals[i] is not None]
        if not around:
            offs.append(None)
            continue
        m = radial(pts[v], around)
        if m is None:
            n1, n2 = normals[around[0]], normals[around[-1]]
            dot = float(n1 @ n2)
            if dot < -0.5:
                return None
            m = (n1 + n2) / (1 + dot) if len(around) == 2 else n1
        offs.append(m)
    out = []
    for i in range(n):
        if normals[i] is None:
            continue
        cloud = [(*(pts[v] + offs[v % nv] * s), z) for v in (i, i + 1) for s, z in prof]
        out.append(Manifold.hull_points(np.array(cloud)))
    return out


def tool_cone_params(rule: LayerRule, T: float):
    """(z mũi dao, hướng mở (+1 lên / -1 xuống), chiều cao nón, bán kính đáy nón)."""
    d = rule.depth
    ext = 1.0                                   # nón nhô ra ngoài mặt phôi 1 mm
    h = d + ext
    R = h * np.tan(np.radians(rule.angle / 2))
    if rule.side == "B":
        return d, -1.0, h, R
    return T - d, 1.0, h, R


def _turn_steps(r: float, tol: float) -> int:
    """Số điểm / vòng của đường tròn bán kính r sao cho sai số dây cung <= tol (bội của 4)."""
    return 4 * max(3, int(np.ceil(np.pi / (4 * np.arccos(max(0.0, 1 - tol / r))))))


def _arc_of(sg):
    """(tâm, bán kính, góc đầu, góc quét có dấu) của đoạn cung / đường tròn; None nếu là đoạn thẳng."""
    if sg[0] == "C":
        return np.array(sg[1], float), float(sg[2]), 0.0, 2 * np.pi
    if sg[0] != "A":
        return None
    p0, pm, p1 = (np.array(x, float) for x in sg[1:4])
    if np.linalg.norm(p0 - p1) < 1e-7:                      # cung 360°
        c = (p0 + pm) / 2
        return c, float(np.linalg.norm(p0 - c)), float(np.arctan2(*(p0 - c)[::-1])), 2 * np.pi
    c = _circumcenter(p0, pm, p1)
    if c is None:
        return None
    c = np.array(c)
    a0, a1 = (float(np.arctan2(*(q - c)[::-1])) for q in (p0, p1))
    u, v = pm - p0, p1 - p0
    sweep = (a1 - a0) % (2 * np.pi)
    if u[0] * v[1] - u[1] * v[0] < 0:                       # đi theo chiều kim đồng hồ
        sweep -= 2 * np.pi
    return c, float(np.linalg.norm(p0 - c)), a0, sweep


def _path_chords(segs, tol: float, grid: dict | None = None):
    """Đường dao -> [(a, b, pháp tuyến trái tại a, tại b, bán kính cung hoặc 0, chiều quay)].
    Cung chia theo góc chuẩn (bội số của cùng 1 bước) nên đỉnh khớp với tường hốc đồng tâm."""
    out = []
    for sg in segs:
        arc = _arc_of(sg)
        if arc is None:
            a, b = np.array(sg[1], float), np.array(sg[-1], float)
            d = b - a
            length = float(np.hypot(*d))
            if length > 1e-6:
                n = np.array([-d[1], d[0]]) / length
                out.append((a, b, n, n, 0.0, 0.0))
            continue
        c, r, a0, sweep = arc
        if r < 1e-6 or abs(sweep) < 1e-9:
            continue
        step = 2 * np.pi / ((grid or {}).get(_center_key(c)) or _turn_steps(r, tol))
        lo, hi = sorted((a0, a0 + sweep))
        marks = [t * step for t in range(int(np.floor(lo / step)), int(np.ceil(hi / step)) + 1)
                 if lo + step / 4 < t * step < hi - step / 4]
        if sweep < 0:
            marks.reverse()
        angs = [a0, *marks, a0 + sweep]
        turn = 1.0 if sweep > 0 else -1.0
        pts = [c + r * np.array([np.cos(t), np.sin(t)]) for t in angs]
        nrm = [-turn * np.array([np.cos(t), np.sin(t)]) for t in angs]
        if sg[0] == "L" or sg[0] == "A":                    # 2 đầu đúng điểm gốc của bản vẽ
            pts[0], pts[-1] = np.array(sg[1], float), np.array(sg[3], float)
        for i in range(len(pts) - 1):
            out.append((pts[i], pts[i + 1], nrm[i], nrm[i + 1], r, turn))
    return out


def _tool_chains(model: JigModel, layer: str, tol: float):
    """Các đường dao của 1 layer đã nối liền: [[đoạn...]] (đoạn như `Shape.segs`)."""
    from shapely.geometry import LineString
    pieces = model.tool_paths.get(layer, [])
    out = [sg for sg, _ in chain_segs(pieces)]
    for pts, sg in pieces:                                   # spline, ellipse…: đường gãy
        if not sg:
            q = np.array(LineString(pts).simplify(tol).coords)
            out.append([("L", tuple(a), tuple(b)) for a, b in zip(q[:-1], q[1:])])
    return out


def _tool_sweeps(model: JigModel, T: float, tol: float = 0.02, grid: dict | None = None):
    """Khối vật liệu bị dao vát lấy đi: nón quét dọc đường tâm dao.

    Dọc mỗi dây, khối quét là lăng trụ tam giác (2 sườn đúng góc dao); trên cung tiết diện đặt theo phương
    bán kính nên đỉnh nằm đúng trên mặt nón quanh tâm cung. Chỉ ở góc gãy và đầu đường mới cần cả hình nón.
    Nhờ vậy lưới ít tam giác hơn và STEP nhận lại được đúng mặt phẳng / mặt nón."""
    out = []
    for n in model.layers_of("VTOOL"):
        r = model.rule(n)
        if not r.angle or not r.depth or not 10 <= r.angle < 180:
            continue
        zt, up, h, R = tool_cone_params(r, T)
        ztop = zt + up * h
        ring = 2 * np.pi / _turn_steps(R, tol)
        cones: dict[tuple, tuple] = {}                       # đỉnh -> (điểm, các phương phải có trên vành)

        def cone(p, *dirs):
            entry = cones.setdefault((round(float(p[0]), 4), round(float(p[1]), 4)), (p, []))
            entry[1].extend(dirs)

        def section(p, nl, arc_r, turn):
            """Tiết diện vuông góc đường dao tại p; phía tâm cung không vượt quá tâm."""
            pts = [(p[0], p[1], zt)]
            for s in (1.0, -1.0):                            # trái, phải
                w = R
                if arc_r and s == turn and arc_r < R:
                    w = arc_r
                    pts.append((*(p + nl * s * w), zt + up * h * w / R))
                pts.append((*(p + nl * s * w), ztop))
            return pts

        for segs in _tool_chains(model, n, tol):
            chords = _path_chords(segs, tol, grid)
            if not chords:                                   # đường dao 1 điểm
                if segs:
                    cone(np.array(segs[0][1], float))
                continue
            closed = np.linalg.norm(chords[0][0] - chords[-1][1]) < 1e-6
            ends = [[c[2], c[3]] for c in chords]
            for i in range(len(chords) if closed else len(chords) - 1):
                j = (i + 1) % len(chords)
                n1, n2 = ends[i][1], ends[j][0]
                dot = float(n1 @ n2)
                if dot > np.cos(np.radians(12)):             # gần thẳng: 2 dây chung 1 tiết diện
                    if dot < 1 - 1e-12:
                        ends[i][1] = ends[j][0] = (n1 + n2) / (1 + dot)
                else:
                    cone(chords[i][1], n1, -n1, n2, -n2)
            if not closed:
                cone(chords[0][0], ends[0][0], -ends[0][0])
                cone(chords[-1][1], ends[-1][1], -ends[-1][1])
            for (a, b, _, _, arc_r, turn), (na, nb) in zip(chords, ends):
                out.append(Manifold.hull_points(np.array(section(a, na, arc_r, turn) + section(b, nb, arc_r, turn))))
        for p, dirs in cones.values():
            marks = [(float(np.arctan2(d[1], d[0])), d) for d in dirs]
            for k in range(int(round(2 * np.pi / ring))):
                t = k * ring
                if all(abs((t - a + np.pi) % (2 * np.pi) - np.pi) > 1e-6 for a, _ in marks):
                    marks.append((t, np.array([np.cos(t), np.sin(t)])))
            rim = [(*(p + d * R), ztop) for _, d in marks]   # đúng điểm của tiết diện kề (khít tuyệt đối)
            out.append(Manifold.hull_points(np.array([(p[0], p[1], zt), *rim])))
    return out


def _weld(verts, tris, tol):
    """Gộp các đỉnh sát nhau (cạnh vụn do giao khối) trước khi ghi STEP, để mặt cong không có gai.
    Gộp xong mà lưới hở / chạm nhau thì giữ lưới cũ."""
    root = np.arange(len(verts))
    def find(i):
        while root[i] != i:
            root[i] = root[root[i]]
            i = root[i]
        return i
    grid = {}
    pts = verts.tolist()
    for i, (x, y, z) in enumerate(pts):
        c = (int(x // tol), int(y // tol), int(z // tol))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for j in grid.get((c[0] + dx, c[1] + dy, c[2] + dz), ()):
                        q = pts[j]
                        if abs(q[0] - x) < tol and abs(q[1] - y) < tol and abs(q[2] - z) < tol:
                            root[find(i)] = find(j)
        grid.setdefault(c, []).append(i)
    rep = np.array([find(i) for i in range(len(verts))])
    t = rep[tris]
    out = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 2] != t[:, 0])]
    half = set()
    for a, b, c in out.tolist():
        for e in ((a, b), (b, c), (c, a)):
            if e in half:
                return tris
            half.add(e)
    if any((b, a) not in half for a, b in half):
        return tris
    return out


def build_solid(model: JigModel, coarse: float = 0.0):
    """coarse > 0: làm thô cung tròn (mm) để giảm số mặt, dùng khi xuất STEP dạng lưới."""
    return _build_solid(model, coarse)


def _build_solid(model: JigModel, coarse: float):
    """Trả về (verts (N,3), tris (M,3), nhãn mặt list[str]) đã dời gốc về góc phôi."""
    T = model.thickness
    if not T or T <= 0:
        raise ValueError("Chiều dày phôi phải lớn hơn 0.")
    circles = _circles(model) if coarse > 0 else []
    grid = _angle_grid(model, circles, coarse) if coarse > 0 else {}
    prism = lambda g, z0, z1: _prism(g, z0, z1, coarse, circles, grid)  # noqa: E731

    def path(pts):                                  # đường vát lấy điểm trùng với tường hốc
        q = _resample(np.asarray(pts, float), circles, coarse, grid) if circles else None
        return pts if q is None else q

    plate = prism(model.plate, 0, T)
    cuts = []
    for side in ("F", "B"):
        for n in model.layers_of(side):
            if n not in model.regions:
                continue
            d = model.rule(n).depth or 0
            if d <= 0:
                continue
            c = (prism(model.regions[n], T - d, T + 1) if side == "F"
                 else prism(model.regions[n], -1, d))
            for dm, m, j in model.steps.get(n, []):   # bậc nông nằm trong: giữ lại phần dưới độ sâu nông
                sh = model.step_shell(m, j)
                c = c - (prism(sh, T - d - 1, T - dm) if side == "F"
                         else prism(sh, dm, d + 1))
            cuts.append(c)
    for n in model.layers_of("THR"):
        if n in model.regions:
            cuts.append(prism(model.regions[n], -1, T + 1))
    if cuts:
        plate = plate - Manifold.batch_boolean(cuts, OpType.Add)

    chams = []
    for n in model.layers_of("VAT"):
        r = model.rule(n)
        for pts in model.open_paths.get(n, []):
            chams += _chamfer_solids(model, path(pts), r, T, circles)
    for n in model.layers_of("DAO"):
        r = model.rule(n)
        if not r.chamfer:
            continue
        rr = LayerRule("VAT", chamfer=r.chamfer, side=r.side)
        for p in model.polys.get(n, []):
            chams += _chamfer_solids(model, path(np.array(p.exterior.coords)), rr, T, circles)
    chams += _tool_sweeps(model, T, max(coarse, 0.02), grid)
    if chams:
        plate = plate - Manifold.batch_boolean(chams, OpType.Add)

    # khắc laser chìm nông; không làm thô theo coarse để chữ nhỏ không méo
    for side, z0, z1 in (("F", T - ENGRAVE_DEPTH, T + 1), ("B", -1, ENGRAVE_DEPTH)):
        region = model.engrave_region(side)
        if not region.is_empty:
            plate = plate - _prism(region, z0, z1)

    mesh = plate.to_mesh()
    verts = np.array(mesh.vert_properties, dtype=float)[:, :3]
    tris = np.array(mesh.tri_verts, dtype=np.int64)
    if coarse > 0:
        tris = _weld(verts, tris, WELD)
    x0, y0, _, _ = model.plate.bounds
    verts[:, 0] -= x0
    verts[:, 1] -= y0
    return verts, tris, _label_faces(model, verts, tris)


def _label_faces(model: JigModel, verts, tris):
    T = model.thickness
    p = verts[tris]
    nrm = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    ln = np.linalg.norm(nrm, axis=1)
    ln[ln == 0] = 1
    nz = nrm[:, 2] / ln
    zc = p[:, :, 2].mean(axis=1)
    fdep = {n: model.rule(n).depth for n in model.layers_of("F") if n in model.regions}
    bdep = {n: model.rule(n).depth for n in model.layers_of("B") if n in model.regions}
    fz = T - ENGRAVE_DEPTH if not model.engrave_region("F").is_empty else None     # đáy nét khắc
    bz = ENGRAVE_DEPTH if not model.engrave_region("B").is_empty else None
    labels = []
    for z, k in zip(zc, nz):
        if k > 0.99:
            if abs(z - T) < 1e-3:
                labels.append("@TOP")
                continue
            lab = next((n for n, d in fdep.items() if abs(T - d - z) < 1e-3),
                       "@LASER" if fz is not None and abs(z - fz) < 1e-3 else "@STEP")
        elif k < -0.99:
            if abs(z) < 1e-3:
                labels.append("@BOTTOM")
                continue
            lab = next((n for n, d in bdep.items() if abs(d - z) < 1e-3),
                       "@LASER" if bz is not None and abs(z - bz) < 1e-3 else "@STEP")
        elif 0.05 < abs(k) < 0.99:
            lab = "@CHAMFER"
        else:
            lab = "@WALL"
        labels.append(lab)
    return labels


def laser_lines(model: JigModel):
    """Nét khắc laser (đường + chữ) dạng polyline 3D trên mặt phôi."""
    T = model.thickness
    x0, y0, _, _ = model.plate.bounds
    zone = model.plate.buffer(0.01)
    out = []

    def add(pts2, z):
        from shapely.geometry import LineString
        if len(pts2) > 1 and LineString(pts2).intersects(zone):
            arr = np.column_stack([pts2[:, 0] - x0, pts2[:, 1] - y0, np.full(len(pts2), z)])
            out.append(arr)

    for n in model.layers_of("LASER"):
        for pts in model.laser_paths(n):
            add(pts, T + 0.01)
    return out


def mesh_volume(verts, tris) -> float:
    """Thể tích khối lưới kín (mm³)."""
    if len(tris) == 0:
        return 0.0
    p = np.asarray(verts, float)[np.asarray(tris)]
    return float(abs(np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum()) / 6)


# vật liệu chọn được -> khối lượng riêng (g/cm³): lấy từ core/materials.py (người dùng tự thêm/bớt trong Cài đặt)
PART_DENSITY = DENSITY_MAP


def mass_g(volume_mm3: float, density: float) -> float:
    """Khối lượng (g) từ thể tích mm³ và khối lượng riêng g/cm³."""
    return volume_mm3 / 1000.0 * density
