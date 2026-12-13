"""Nhận lại mặt trụ / mặt côn trong khối lưới để ghi STEP thành mặt cong thật (không bị chia mảnh phẳng).

Jig phay 2.5D chỉ có mặt cong trục đứng: thành lỗ / chốt / góc bo (mặt trụ), vát và dao V theo cung (mặt côn).
Tâm lấy từ cung / đường tròn trong bản vẽ nên không nhận nhầm đa giác thẳng thành đường tròn.
Chỗ nào không chắc (giao xiên, đỉnh không nằm trên đường tròn…) thì để nguyên mặt phẳng.

Kết quả là `Body`: đỉnh, cạnh (thẳng hoặc cung tròn nằm ngang) và mặt (phẳng / trụ / côn).
Vòng cạnh của mặt = list (chỉ số cạnh, đi đúng chiều cạnh?), ngược chiều kim đồng hồ quanh pháp tuyến
hướng ra ngoài khối.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

TOL_Z = 2e-3          # mm – coi là cùng cao độ
TOL_ON = 4e-3         # mm – đỉnh nằm trên mặt trụ
TOL_CONE = 0.05       # mm – vát theo cung dựng bằng nhiều mặt phẳng ghép mí nên đỉnh lệch mặt côn chút ít
SAG = 0.06            # mm – điểm giao của mép hốc với dây cung lọt vào trong đường tròn tối đa chừng này
SLOPES = (1.0, float(np.tan(np.radians(30))), float(np.tan(np.radians(60))))     # dao vát 90°, 60°, 120°
TOL_CHORD = 0.01      # mm – tâm nằm trên trung trực dây cung
MAX_SPAN = 65.0       # độ – 1 mảnh phẳng của cung không rộng hơn thế
MIN_FACETS = 3        # ít mảnh hơn thì không đủ chắc là mặt cong
APEX = 1e-3           # mm – đỉnh nón


@dataclass
class Face:
    kind: str                 # "plane" | "round"
    loops: list               # vòng đầu là vòng ngoài
    normal: np.ndarray | None = None      # mặt phẳng
    origin: int = -1                      # mặt phẳng: 1 đỉnh trên mặt
    surf: tuple | None = None             # mặt tròn xoay: (cx, cy, r0, k, z_min, z_max) với r(z) = r0 + k·z
    outward: bool = True                  # mặt tròn xoay: pháp tuyến khối hướng ra xa trục


@dataclass
class Body:
    points: list                                  # [(x, y, z)]
    edges: list = field(default_factory=list)     # [(va, vb, None | (cx, cy, r, sweep))], sweep>0: CCW quanh +Z
    faces: list = field(default_factory=list)


def arc_centers(model) -> np.ndarray:
    """Tâm các cung / đường tròn của bản vẽ (cùng toạ độ với khối 3D: gốc tại góc phôi), kèm các đỉnh
    đường dao V và đường vát (đầu dao quét tạo mặt nón quanh đỉnh đó)."""
    out = []
    for shapes in model.shapes.values():
        for s in shapes:
            if s.segs is None:                   # đường cong đã làm thành đường gãy (spline, nét ghép…)
                out.extend(_flat_centers(np.asarray(s.pts, float)[:, :2]))
            for sg in s.segs or []:
                if sg[0] == "C":
                    out.append(sg[1])
                elif sg[0] == "A":
                    c = _circumcenter(*sg[1:4])
                    if c is not None:
                        out.append(c)
                    elif np.allclose(sg[1], sg[3]):       # cung 360°: tâm là trung điểm đầu - giữa
                        out.append(tuple((np.array(sg[1]) + np.array(sg[2])) / 2))
    for n in model.layers_of("VTOOL", "VAT"):
        for s in model.shapes.get(n, []):
            out.extend(map(tuple, np.asarray(s.pts, float)[:, :2]))
    if not out:
        return np.zeros((0, 2))
    x0, y0, _, _ = model.plate.bounds
    pts = np.array(out, float)[:, :2] - (x0, y0)
    _, keep = np.unique(np.round(pts, 3), axis=0, return_index=True)
    return pts[np.sort(keep)]


def _flat_centers(p):
    """Tâm các cung đã bị làm thành đường gãy: 3 bộ 3 điểm liên tiếp trở lên cho cùng 1 tâm."""
    if len(p) < 5:
        return []
    a, b, c = p[:-2], p[1:-1], p[2:]
    u, v = b - a, c - a
    d = 2 * (u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0])
    ok = np.abs(d) > 1e-6
    uu, vv = (u ** 2).sum(1)[ok], (v ** 2).sum(1)[ok]
    u, v, d = u[ok], v[ok], d[ok]
    cen = a[ok] + np.column_stack([v[:, 1] * uu - u[:, 1] * vv, u[:, 0] * vv - v[:, 0] * uu]) / d[:, None]
    _, first, n = np.unique(np.round(cen, 2), axis=0, return_index=True, return_counts=True)
    return list(map(tuple, cen[first[n >= 3]]))


def _circumcenter(a, b, c):
    ax, ay = a[0], a[1]
    bx, by = b[0] - ax, b[1] - ay
    cx, cy = c[0] - ax, c[1] - ay
    d = 2 * (bx * cy - by * cx)
    if abs(d) < 1e-9:
        return None
    ux = (cy * (bx * bx + by * by) - by * (cx * cx + cy * cy)) / d
    uy = (bx * (cx * cx + cy * cy) - cx * (bx * bx + by * by)) / d
    return ax + ux, ay + uy


def _wrap(a):
    return (a + 180.0) % 360.0 - 180.0


def _on(verts, loop, c, k, r0, sag=0.0):
    """Mọi đỉnh của mảnh nằm trên mặt tròn xoay, và mảnh không rộng quá 1 đoạn cung.
    sag: cho phép đỉnh mặt trụ lọt vào trong đường tròn (điểm cắt giữa dây cung)."""
    p = verts[loop]
    rel = p[:, :2] - c
    d = np.hypot(rel[:, 0], rel[:, 1])
    dev = d - r0 - k * p[:, 2]
    tol = TOL_ON if k == 0 else TOL_CONE
    if dev.max() > tol or dev.min() < -(tol + (sag if k == 0 else 0.0)):
        return False
    ang = np.degrees(np.arctan2(rel[d > APEX, 1], rel[d > APEX, 0]))
    if not len(ang):
        return False
    span = _wrap(ang - ang[0])
    return span.max() - span.min() <= MAX_SPAN


def _fit(verts, loop, normal, centers):
    """Các mặt tròn xoay suy được từ 1 mảnh có cạnh nằm ngang: [(chỉ số tâm, k, r0, hướng ra ngoài)]."""
    p = verts[loop]
    z = p[:, 2]
    if z.max() - z.min() < 10 * TOL_Z:
        return []
    q = np.roll(p, -1, axis=0)
    flat = np.nonzero((np.abs(p[:, 2] - q[:, 2]) < TOL_Z) & (np.abs(p[:, :2] - q[:, :2]).sum(1) > 1e-6))[0]
    if not len(flat):
        return []
    a, b = p[flat[0], :2], q[flat[0], :2]
    mid, t = (a + b) / 2, (b - a) / np.linalg.norm(b - a)
    hits = np.nonzero(np.abs((centers - mid) @ t) < TOL_CHORD)[0]
    low, high = z < z.min() + TOL_Z, z > z.max() - TOL_Z
    out = []
    for h in hits:
        c = centers[h]
        d = np.hypot(*(p[:, :2] - c).T)
        if d.max() < 0.05:
            continue
        k = (d[high].mean() - d[low].mean()) / (z[high].mean() - z[low].mean())
        if abs(k) < 5e-3:
            k = 0.0
        else:
            near = min(SLOPES, key=lambda v: abs(abs(k) - v))
            if abs(abs(k) - near) < 0.07 * near:
                k = float(np.copysign(near, k))
        if abs(k) > 50:
            continue
        dev = d - k * z
        r0 = float(dev[low].mean())                  # ưu tiên khớp đúng cạnh đáy
        if _on(verts, loop, c, k, r0):
            out.append((int(h), float(k), r0, float(normal[:2] @ (mid - c)) > 0))
    return out


def _group_facets(verts, faces, normals, centers, edge_owner):
    """Gán mỗi mảnh vào 1 mặt tròn xoay. Mảnh có cạnh ngang lập ra mặt; các mảnh kề còn lại nằm trên
    mặt đó (mảnh ghép mí, tam giác vát) được lan sang. Trả ({mảnh: mã mặt}, [mặt])."""
    surfs: list = []                  # [chỉ số tâm, k, r0, outward, số mảnh]
    if not len(centers):
        return {}, surfs
    by_center = defaultdict(list)
    side = [i for i, f in enumerate(faces) if len(f) == 1 and abs(normals[i][2]) < 0.999]
    height = {i: float(np.ptp(verts[faces[i][0], 2])) for i in side}
    cand = {}
    for i in sorted(side, key=lambda i: -height[i]):       # mảnh cao cho số liệu chính xác hơn
        ids = []
        for h, k, r0, out in _fit(verts, faces[i][0], normals[i], centers):
            for s in by_center[h]:
                if surfs[s][3] == out and abs(surfs[s][1] - k) < 0.02 and _on(verts, faces[i][0], centers[h],
                                                                               surfs[s][1], surfs[s][2]):
                    break
            else:
                s = len(surfs)
                surfs.append([h, k, r0, out, 0])
                by_center[h].append(s)
            surfs[s][4] += 1
            ids.append(s)
        if ids:
            cand[i] = ids
    facet = {}
    for i, ids in cand.items():
        best = max(ids, key=lambda s: surfs[s][4])
        if surfs[best][4] >= MIN_FACETS:
            facet[i] = best
    todo = list(facet)
    allowed = set(side)
    while todo:
        i = todo.pop()
        s = facet[i]
        h, k, r0 = surfs[s][:3]
        loop = faces[i][0]
        for a, b in zip(loop, loop[1:] + loop[:1]):
            j = edge_owner.get((b, a))
            if j in allowed and j not in facet and _on(verts, faces[j][0], centers[h], k, r0, SAG):
                facet[j] = s
                todo.append(j)
    return facet, surfs


def _snap_cuts(verts, faces, normals, centers, facet, surfs):
    """Đỉnh mặt trụ do mép hốc cắt ngang dây cung (lọt vào trong đường tròn) được đưa ra đúng đường tròn,
    trượt dọc theo thành hốc nên thành hốc vẫn phẳng. Chỉ đẩy điểm thuộc đúng 1 đường tròn và nằm trên
    thành thẳng (giao 2 cung mà đẩy ra 1 bên thì hỏng biên bên kia). Trả về toạ độ đỉnh mới."""
    cut = {}
    for i, s in facet.items():
        h, k, r0 = surfs[s][:3]
        if k:
            continue
        for v in faces[i][0]:
            if r0 - np.hypot(*(verts[v][:2] - centers[h])) > TOL_ON:
                cut[tuple(np.round(verts[v][:2], 4))] = (centers[h], r0)
    if not cut:
        return verts
    same = defaultdict(list)                    # (x, y) -> mọi đỉnh ở mọi cao độ
    for v, q in enumerate(np.round(verts[:, :2], 4)):
        key = tuple(q)
        if key in cut:
            same[key].append(v)
    walls = defaultdict(list)
    for i, f in enumerate(faces):
        if i not in facet and abs(normals[i][2]) < 1e-3:
            for loop in f:
                for v in loop:
                    key = tuple(np.round(verts[v][:2], 4))
                    if key in cut:
                        walls[key].append(normals[i][:2])
    circles = defaultdict(set)
    for i, s in facet.items():
        h, _, r0 = surfs[s][:3]
        for v in faces[i][0]:
            key = tuple(np.round(verts[v][:2], 4))
            if key in cut:
                circles[key].add((h, round(float(r0), 2)))
    out = verts.copy()
    for key, (c, r) in cut.items():
        ids = same[key]
        w = verts[ids[0]][:2] - c
        ns = walls.get(key)
        if len(circles[key]) != 1 or not ns or any(abs(ns[0][0] * n[1] - ns[0][1] * n[0]) > 1e-3 for n in ns):
            continue
        t = np.array([-ns[0][1], ns[0][0]])
        b = float(w @ t)
        disc = b * b - (float(w @ w) - r * r)
        if disc >= 0:
            step = min((-b + disc ** 0.5, -b - disc ** 0.5), key=abs)
            if abs(step) < 0.5:
                out[ids, :2] = verts[ids[0]][:2] + step * t
    return out


def _connected(ids, owner_edge):
    """Chia 1 tập mảnh thành các mảng liền cạnh."""
    left, out = set(ids), []
    while left:
        todo = [left.pop()]
        group = []
        while todo:
            i = todo.pop()
            group.append(i)
            for loop in owner_edge["loops"][i]:
                for a, b in zip(loop, loop[1:] + loop[:1]):
                    j = owner_edge["edge"].get((b, a))
                    if j in left:
                        left.remove(j)
                        todo.append(j)
        out.append(group)
    return out


def _walk(half):
    """Nối các cạnh có hướng thành vòng; tự chạm tại đỉnh -> None."""
    nxt = {}
    for a, b in half:
        if a in nxt:
            return None
        nxt[a] = b
    loops = []
    while nxt:
        start, v = nxt.popitem()
        loop = [start]
        while v != start:
            loop.append(v)
            v = nxt.pop(v, None)
            if v is None:
                return None
        loops.append(loop)
    return loops


def _sweep(verts, loop, c):
    """Tổng góc quay (độ) của vòng quanh tâm c."""
    rel = verts[loop][:, :2] - c
    ang = np.degrees(np.arctan2(rel[:, 1], rel[:, 0]))
    return float(_wrap(np.roll(ang, -1) - ang).sum())


class _Comp:
    def __init__(self, facets, surf, center):
        self.facets, self.center = facets, center
        _, self.k, self.r0, self.outward, _ = surf
        self.loops, self.rings, self.apex, self.patch = [], [], None, False
        self.surf, self.halved = surf, False


def _components(verts, faces, facet, surfs, centers, owner):
    """Các mảng mảnh liền nhau cùng 1 mặt, chỉ giữ mảng có biên ghi được chính xác."""
    normals_flat = owner["flat"]
    parent = {i: i for i in facet}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for (a, b), i in owner["edge"].items():
        j = owner["edge"].get((b, a))
        if i in facet and j in facet and facet[i] == facet[j]:
            parent[find(i)] = find(j)
    groups = defaultdict(list)
    for i in facet:
        groups[find(i)].append(i)

    comps = [_Comp(g, surfs[facet[g[0]]], centers[surfs[facet[g[0]]][0]]) for g in groups.values()]
    while True:
        of = {i: c for c in comps for i in c.facets}
        bad = set()
        for c in comps:
            half = {(a, b) for i in c.facets for loop in faces[i] for a, b in zip(loop, loop[1:] + loop[:1])}
            edge = [(a, b) for a, b in half if (b, a) not in half]
            for a, b in edge:
                pa, pb = verts[a], verts[b]
                ra, rb = pa[:2] - c.center, pb[:2] - c.center
                if abs(pa[2] - pb[2]) < TOL_Z:          # cạnh ngang: phải thành cung tròn được
                    j = owner["edge"].get((b, a))
                    o = of.get(j)
                    if not (j in normals_flat or (o is not None and np.allclose(o.center, c.center))):
                        bad.add(id(c))
                elif min(np.hypot(*ra), np.hypot(*rb)) > APEX:      # cạnh xiên: phải là đường sinh
                    if abs(_wrap(np.degrees(np.arctan2(ra[1], ra[0]) - np.arctan2(rb[1], rb[0])))) > 0.3:
                        c.patch_bad = True
            c.loops = _walk(edge)
            if c.loops is None:
                bad.add(id(c))
                continue
            c.rings, c.patch, c.apex = [], False, None
            for loop in c.loops:
                z = verts[loop][:, 2]
                if z.max() - z.min() < TOL_Z and abs(abs(_sweep(verts, loop, c.center)) - 360) < 1:
                    c.rings.append(loop)
            if len(c.rings) == len(c.loops) == 2:
                pass
            elif len(c.rings) == len(c.loops) == 1:
                used = {v for i in c.facets for v in faces[i][0]}
                tips = [v for v in used if np.hypot(*(verts[v][:2] - c.center)) <= APEX]
                if tips:
                    c.apex = tips[0]
                else:
                    bad.add(id(c))
            elif len(c.loops) == 1 and not c.rings:
                c.patch = True
                if getattr(c, "patch_bad", False):
                    bad.add(id(c))
            else:
                bad.add(id(c))
        if not bad:
            # vòng tròn đủ: mặt bên kia phải dùng đúng nguyên vòng đó
            ring_of = {frozenset(r) for c in comps for r in c.rings}
            for c in comps:
                for ring in c.rings:
                    for a, b in zip(ring, ring[1:] + ring[:1]):
                        j = owner["edge"].get((b, a))
                        o = of.get(j)
                        if o is not None:
                            ok = any(frozenset(r) == frozenset(ring) for r in o.rings)
                        else:
                            ok = j is not None and any(frozenset(lp) == frozenset(ring) for lp in faces[j])
                        if not ok:
                            bad.add(id(c))
            for c in comps:
                if c.patch:
                    for a, b in zip(c.loops[0], c.loops[0][1:] + c.loops[0][:1]):
                        if frozenset((a, b)) in {frozenset(e) for r in ring_of for e in [tuple(r)] if len(e) == 2}:
                            bad.add(id(c))
        if not bad:
            return comps
        # mảng không ghi được nguyên khối (miệng nhiều bậc…): thử chia 2 nửa 0–180° / 180–360°, rồi mới bỏ
        kept = [c for c in comps if id(c) not in bad]
        for c in comps:
            if id(c) not in bad or c.halved:
                continue
            upper = [i for i in c.facets if verts[faces[i][0], 1].mean() > c.center[1]]
            for half in (upper, [i for i in c.facets if i not in set(upper)]):
                for g in _connected(half, owner):
                    part = _Comp(g, c.surf, c.center)
                    part.halved = True
                    kept.append(part)
        comps = kept


def build_body(verts: np.ndarray, faces, normals, centers) -> Body:
    """Khối B-rep từ các mảnh phẳng (vòng đỉnh) + tâm cung của bản vẽ. centers rỗng -> toàn mặt phẳng."""
    owner = {"edge": {}, "flat": set()}
    for i, f in enumerate(faces):
        if abs(normals[i][2]) > 0.999:
            owner["flat"].add(i)
        for loop in f:
            for a, b in zip(loop, loop[1:] + loop[:1]):
                owner["edge"][(a, b)] = i
    facet, surfs = _group_facets(verts, faces, normals, centers, owner["edge"])
    owner["loops"] = faces
    verts = _snap_cuts(verts, faces, normals, centers, facet, surfs)
    comps = _components(verts, faces, facet, surfs, centers, owner) if facet else []

    points = verts.tolist()
    body = Body(points)
    lines: dict = {}
    arcs: dict = {}          # dây cung -> chỉ số cạnh cung
    moved = verts.copy()

    def line(a, b):
        key = (a, b) if a < b else (b, a)
        if key not in lines:
            lines[key] = len(body.edges)
            body.edges.append((key[0], key[1], None))
        return lines[key]

    def use(a, b):
        """(cạnh, đúng chiều) để đi từ a tới b."""
        e = arcs.get(frozenset((a, b)))
        if e is None:
            e = line(a, b)
        return e, body.edges[e][0] == a

    # đỉnh đưa hẳn lên mặt tròn (lưới float32 lệch chừng 1e-5)
    for c in comps:
        for i in c.facets:
            for v in faces[i][0]:
                rel = verts[v][:2] - c.center
                d = float(np.hypot(*rel))
                r = c.r0 + c.k * verts[v][2]
                if d > APEX and abs(d - r) < (TOL_ON if c.k == 0 else TOL_CONE):
                    moved[v, :2] = c.center + rel * (r / d)
    body.points = points = moved.tolist()

    def arc(a, b, center, r, sweep):
        body.edges.append((a, b, (float(center[0]), float(center[1]), float(r), float(sweep))))
        return len(body.edges) - 1

    # vòng tròn đủ -> 2 nửa cung, đỉnh mới ở 0° và 180° (dùng chung giữa các mặt kề)
    rings: dict = {}

    def ring(loop, center):
        key = frozenset(loop)
        if key not in rings:
            z = float(verts[loop][:, 2].mean())
            r = float(np.hypot(*(moved[loop][:, :2] - center).T).mean())
            p0, p1 = len(points), len(points) + 1
            points.append([float(center[0]) + r, float(center[1]), z])
            points.append([float(center[0]) - r, float(center[1]), z])
            rings[key] = (p0, p1, arc(p0, p1, center, r, 180.0), arc(p1, p0, center, r, 180.0), z, center)
        return rings[key]

    for c in comps:
        for loop in c.rings:
            ring(loop, c.center)
        if c.patch:
            for a, b in zip(c.loops[0], c.loops[0][1:] + c.loops[0][:1]):
                if abs(verts[a][2] - verts[b][2]) < TOL_Z and frozenset((a, b)) not in arcs:
                    ra, rb = moved[a][:2] - c.center, moved[b][:2] - c.center
                    sweep = _wrap(np.degrees(np.arctan2(rb[1], rb[0]) - np.arctan2(ra[1], ra[0])))
                    arcs[frozenset((a, b))] = arc(a, b, c.center, (np.hypot(*ra) + np.hypot(*rb)) / 2, sweep)

    def rev(loop):
        return [(e, not fwd) for e, fwd in reversed(loop)]

    done = set()
    for c in comps:
        done.update(c.facets)
        zs = [verts[v][2] for i in c.facets for v in faces[i][0]]
        surf = (float(c.center[0]), float(c.center[1]), c.r0, c.k, float(min(zs)), float(max(zs)))
        loops_out = []
        if c.patch:
            lp = c.loops[0]
            loops_out.append([use(a, b) for a, b in zip(lp, lp[1:] + lp[:1])])
        else:
            rs = sorted((ring(lp, c.center) for lp in c.rings), key=lambda t: t[4])
            for half in (0, 1):
                s, t = (0, 1) if half == 0 else (1, 0)         # đỉnh đầu / cuối của nửa cung này
                if len(rs) == 2:
                    lo, hi = rs
                    lp = [(lo[2 + half], True), use(lo[t], hi[t]), (hi[2 + half], False), use(hi[s], lo[s])]
                else:
                    one = rs[0]
                    tip = c.apex
                    if points[tip][2] > one[4]:
                        lp = [(one[2 + half], True), use(one[t], tip), use(tip, one[s])]
                    else:
                        lp = [use(tip, one[t]), (one[2 + half], False), use(one[s], tip)]
                loops_out.append(lp if c.outward else rev(lp))
        if c.patch:
            body.faces.append(Face("round", loops_out, surf=surf, outward=c.outward))
        else:
            body.faces.extend(Face("round", [lp], surf=surf, outward=c.outward) for lp in loops_out)

    for i, f in enumerate(faces):
        if i in done:
            continue
        loops_out = []
        for loop in f:
            r = rings.get(frozenset(loop))
            if r is not None:
                lp = [(r[2], True), (r[3], True)]
                loops_out.append(lp if _sweep(verts, loop, r[5]) > 0 else rev(lp))
            else:
                loops_out.append([use(a, b) for a, b in zip(loop, loop[1:] + loop[:1])])
        body.faces.append(Face("plane", loops_out, normal=normals[i], origin=f[0][0]))
    _merge_arcs(body)
    return body


def _merge_arcs(body: Body):
    """Gộp các cung nhỏ liên tiếp của cùng 1 đường tròn (đỉnh giữa không nối gì khác), tối đa 180°."""
    at = defaultdict(set)
    for f in body.faces:
        for lp in f.loops:
            for e, _ in lp:
                a, b, _c = body.edges[e]
                at[a].add(e)
                at[b].add(e)
    swap = {}                                    # (cạnh trước, cạnh sau) -> (cạnh gộp, đúng chiều)
    alias = {}

    def current(e):
        while e in alias:
            e = alias[e]
        return e

    for v in list(at):
        if len(at[v]) != 2:
            continue
        e1, e2 = (current(e) for e in at[v])
        if e1 == e2:
            continue
        a1, b1, c1 = body.edges[e1]
        a2, b2, c2 = body.edges[e2]
        if c1 is None or c2 is None or max(abs(x - y) for x, y in zip(c1[:3], c2[:3])) > 2e-3:
            continue
        u, s1 = (a1, c1[3]) if b1 == v else (b1, -c1[3])         # u -> v
        w, s2 = (b2, c2[3]) if a2 == v else (a2, -c2[3])         # v -> w
        if u == w or s1 * s2 <= 0 or abs(s1 + s2) > 180.0 + 1e-6:
            continue
        n = len(body.edges)
        body.edges.append((u, w, (c1[0], c1[1], c1[2], s1 + s2)))
        alias[e1] = alias[e2] = n
        swap[n] = (e1, e2, v)
    if not swap:
        return

    def expand(e):
        """Các cạnh gốc làm nên cạnh e."""
        if e not in swap:
            return [e]
        e1, e2, _ = swap[e]
        return expand(e1) + expand(e2)

    member = {old: n for n in swap if n not in alias for old in expand(n)}
    for f in body.faces:
        for k, lp in enumerate(f.loops):
            # xoay vòng để không cắt ngang 1 chuỗi đang gộp
            start = next((i for i in range(len(lp))
                          if member.get(lp[i][0], -i - 1) != member.get(lp[i - 1][0], -len(lp) - i - 1)), 0)
            lp = lp[start:] + lp[:start]
            out = []
            for e, fwd in lp:
                m = member.get(e)
                if m is None:
                    out.append((e, fwd))
                elif not out or out[-1][0] != m:
                    a, b, _ = body.edges[e]
                    first = a if fwd else b
                    out.append((m, body.edges[m][0] == first))
            f.loops[k] = out


def closed(body: Body) -> bool:
    """Mỗi cạnh được đi đúng 1 lần mỗi chiều và mọi vòng nối liền đỉnh."""
    count = defaultdict(int)
    for f in body.faces:
        for lp in f.loops:
            prev = None
            for e, fwd in lp:
                count[(e, fwd)] += 1
                a, b, _ = body.edges[e]
                s, t = (a, b) if fwd else (b, a)
                if prev is not None and prev != s:
                    return False
                prev = t
            a, b, _ = body.edges[lp[0][0]]
            if prev != (a if lp[0][1] else b):
                return False
    return all(n == 1 and count.get((e, not fwd)) == 1 for (e, fwd), n in count.items())
