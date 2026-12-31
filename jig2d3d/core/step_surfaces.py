"""Nhận lại mặt trụ / mặt côn trong khối lưới để ghi STEP thành mặt cong thật (không bị chia mảnh phẳng).

Jig phay 2.5D chỉ có mặt cong trục đứng: thành lỗ / chốt / góc bo (mặt trụ), vát và dao V theo cung (mặt côn).
Tâm lấy từ cung / đường tròn trong bản vẽ nên không nhận nhầm đa giác thẳng thành đường tròn.
Chỗ nào không chắc (giao xiên, đỉnh không nằm trên đường tròn…) thì để nguyên mặt phẳng.

Kết quả là `Body`: đỉnh, cạnh (thẳng hoặc cung tròn nằm ngang) và mặt (phẳng / trụ / côn).
Vòng cạnh của mặt = list (chỉ số cạnh, đi đúng chiều cạnh?), ngược chiều kim đồng hồ quanh pháp tuyến
hướng ra ngoài khối.
"""
from __future__ import annotations

import itertools
import math
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import Polygon

TOL_Z = 2e-3          # mm – coi là cùng cao độ
TOL_ON = 4e-3         # mm – đỉnh nằm trên mặt trụ
TOL_CONE = 0.05       # mm – vát theo cung dựng bằng nhiều mặt phẳng ghép mí nên đỉnh lệch mặt côn chút ít
SAG = 0.06            # mm – điểm giao của mép hốc với dây cung lọt vào trong đường tròn tối đa chừng này
SLOPES = (1.0, float(np.tan(np.radians(30))), float(np.tan(np.radians(60))))     # dao vát 90°, 60°, 120°
TOL_CHORD = 0.01      # mm – tâm nằm trên trung trực dây cung
MAX_SPAN = 65.0       # độ – 1 mảnh phẳng của cung không rộng hơn thế
MIN_FACETS = 3        # ít mảnh hơn thì không đủ chắc là mặt cong (trừ mặt biết trước từ bản vẽ)
SAG_MESH = 0.08       # mm – sai số dây cung lớn nhất của lưới làm thô
JOIN = 2e-3
APEX_SNAP = 0.03    # mm – đỉnh sát đỉnh nón hơn mức này thì đưa về đúng đỉnh nón
APEX = 1e-3           # mm – đỉnh nón
NEAR_TIP = 0.02       # mm – đỉnh sát đỉnh nón (vụn do giao khối)
TOL_FLAT = 5e-3       # mm – mảnh kề có mọi đỉnh cách mặt phẳng không quá mức này thì thuộc mặt phẳng đó
SETTLE = 0.06         # mm – đưa đỉnh về đúng các mặt quanh nó, không dời xa hơn thế…
SLIDE = 0.4           # mm – …trừ khi về được đúng giao tuyến (2 mặt côn gặp nhau rất thoải thì phải trượt xa hơn)


@dataclass
class Face:
    kind: str                 # "plane" | "round"
    loops: list               # vòng đầu là vòng ngoài
    normal: np.ndarray | None = None      # mặt phẳng
    origin: int = -1                      # mặt phẳng: 1 đỉnh trên mặt
    surf: tuple | None = None             # mặt tròn xoay: (cx, cy, r0, k, z_min, z_max) với r(z) = r0 + k·z
    outward: bool = True                  # mặt tròn xoay: pháp tuyến khối hướng ra xa trục
    facets: list = field(default_factory=list)      # mặt tròn xoay: các mảnh phẳng của lưới làm nên nó


@dataclass
class Body:
    points: list                                  # [(x, y, z)]
    edges: list = field(default_factory=list)     # [(va, vb, None | (cx, cy, r, sweep))], sweep>0: CCW quanh +Z
    faces: list = field(default_factory=list)


class Centers(np.ndarray):
    """Mảng tâm cung (N, 2) kèm các mặt tròn xoay biết chắc từ bản vẽ: known[i] = [(k, r0)] quanh tâm i."""
    known: dict = {}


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
    for paths in model.tool_paths.values():          # gồm cả chữ khắc (không nằm trong shapes)
        for pts, _ in paths:
            out.extend(map(tuple, np.asarray(pts, float)[:, :2]))
    if not out:
        return np.zeros((0, 2))
    x0, y0, _, _ = model.plate.bounds
    pts = np.array(out, float)[:, :2] - (x0, y0)
    _, keep = np.unique(np.round(pts, 3), axis=0, return_index=True)
    pts = pts[np.sort(keep)].view(Centers)
    pts.known = _known_surfaces(model, np.asarray(pts), (x0, y0))
    return pts


def _known_surfaces(model, centers, origin) -> dict:
    """Thành trụ, mặt vát, rãnh dao V suy thẳng từ cung / đỉnh trong bản vẽ: {chỉ số tâm: [(k, r0)]}.
    Mảnh phẳng khớp đúng 1 mặt biết trước thì 1-2 mảnh cũng đủ nhận là mặt cong."""
    index = {(round(float(x), 3), round(float(y), 3)): i for i, (x, y) in enumerate(centers)}
    known: dict = defaultdict(set)

    def add(c, k, r0):
        i = index.get((round(float(c[0]) - origin[0], 3), round(float(c[1]) - origin[1], 3)))
        if i is not None:
            known[i].add((round(float(k), 6), round(float(r0), 4)))

    circles = []                                    # (tâm, bán kính) của cung / đường tròn
    for shapes in model.shapes.values():
        for sh in shapes:
            for sg in sh.segs or []:
                if sg[0] == "C":
                    circles.append((sg[1], float(sg[2])))
                elif sg[0] == "A":
                    c = _circumcenter(*sg[1:4])
                    if c is not None:
                        circles.append((c, float(np.hypot(sg[1][0] - c[0], sg[1][1] - c[1]))))
    T = model.thickness
    chamfers = set()                                # (z mép, hướng vào phôi, cỡ vát)
    for n, r in (*model.chamfer_rules(), *((n, model.rule(n)) for n in model.layers_of("DAO"))):
        if not r.chamfer:
            continue
        for side in ("F", "B") if r.side not in ("F", "B") else (r.side,):
            off = r.offset or 0.0
            chamfers.add((T - off, -1.0, r.chamfer) if side == "F" else (off, 1.0, r.chamfer))
    for c, r in circles:
        add(c, 0.0, r)
        for z0, dz, size in chamfers:               # bán kính = r ± (C - dz·(z - z0))
            for s in (1.0, -1.0):
                add(c, -s * dz, r + s * (size + dz * z0))
    from .solid import tool_cone_params
    for n in model.layers_of("VTOOL"):
        r = model.rule(n)
        if not r.angle or not r.depth or not 10 <= r.angle < 180:
            continue
        zt, up, _, _ = tool_cone_params(r, T)
        k = up * np.tan(np.radians(r.angle / 2))    # bán kính dao ở cao độ z: k·(z - zt)
        for pts, segs in model.tool_paths.get(n, []):
            for q in np.asarray(pts, float):
                add(q, k, -k * zt)
            for sg in segs or []:
                if sg[0] == "C":
                    c, rp = sg[1], float(sg[2])
                elif sg[0] == "A":
                    c = _circumcenter(*sg[1:4])
                    if c is None:
                        continue
                    rp = float(np.hypot(sg[1][0] - c[0], sg[1][1] - c[1]))
                else:
                    continue
                add(c, k, rp - k * zt)
                add(c, -k, rp + k * zt)
    return {i: sorted(v) for i, v in known.items()}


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


def _on(p, cx, cy, k, r0, sag=0.0):
    """Mọi đỉnh của mảnh (p = [(x, y, z)]) nằm trên mặt tròn xoay, và mảnh không rộng quá 1 đoạn cung.
    sag: cho phép đỉnh mặt trụ lọt vào trong đường tròn (điểm cắt giữa dây cung).
    Viết bằng số thực thuần: mảnh chỉ vài đỉnh, numpy chậm hơn nhiều lần."""
    hi = TOL_ON if k == 0 else TOL_CONE
    lo = -(hi + (sag if k == 0 else 0.0))
    first = None
    low = high = 0.0
    for x, y, z in p:
        dx, dy = x - cx, y - cy
        d = math.hypot(dx, dy)
        dev = d - r0 - k * z
        if dev > hi or dev < lo:
            return False
        if d > APEX:
            a = math.degrees(math.atan2(dy, dx))
            if first is None:
                first = a
            else:
                a = (a - first + 180.0) % 360.0 - 180.0
                low, high = min(low, a), max(high, a)
    return first is not None and high - low <= MAX_SPAN


def _fit(p, normal, centers, cen, known, apexes):
    """Các mặt tròn xoay suy được từ 1 mảnh: [(chỉ số tâm, k, r0, hướng ra ngoài, biết chắc)].
    centers: mảng (N, 2); cen: cùng dữ liệu dạng list; apexes: ô lưới -> tâm có mặt nón biết trước."""
    zs = [v[2] for v in p]
    zmin, zmax = min(zs), max(zs)
    if zmax - zmin < 10 * TOL_Z:
        return []
    flat = next(((a, b) for a, b in zip(p, p[1:] + p[:1])
                 if abs(a[2] - b[2]) < TOL_Z and abs(a[0] - b[0]) + abs(a[1] - b[1]) > 1e-6), None)
    if flat is None:
        return _fit_apex(p, normal, cen, known, apexes)
    a, b = flat
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    chord = math.hypot(b[0] - a[0], b[1] - a[1])
    tx, ty = (b[0] - a[0]) / chord, (b[1] - a[1]) / chord
    hits = np.nonzero(np.abs(centers[:, 0] * tx + centers[:, 1] * ty - (mx * tx + my * ty)) < TOL_CHORD)[0]
    out = []
    for h in hits.tolist():
        cx, cy = cen[h]
        d = [math.hypot(v[0] - cx, v[1] - cy) for v in p]
        dmax = max(d)
        if dmax < 0.05:
            continue
        out_way = normal[0] * (mx - cx) + normal[1] * (my - cy) > 0
        # dây cung của lưới luôn rất sát cung (sai số dây cung nhỏ); cạnh thẳng dài thì không nhận
        if chord * chord <= 8 * SAG_MESH * dmax:
            exact = next(((h, k, r0, out_way, True) for k, r0 in known.get(h, ())
                          if _on(p, cx, cy, k, r0)), None)
            if exact:
                out.append(exact)
                continue
        low = [i for i, z in enumerate(zs) if z < zmin + TOL_Z]
        high = [i for i, z in enumerate(zs) if z > zmax - TOL_Z]
        d_low = sum(d[i] for i in low) / len(low)
        k = ((sum(d[i] for i in high) / len(high) - d_low)
             / (sum(zs[i] for i in high) / len(high) - sum(zs[i] for i in low) / len(low)))
        if abs(k) < 5e-3:
            k = 0.0
        else:
            near = min(SLOPES, key=lambda v: abs(abs(k) - v))
            if abs(abs(k) - near) < 0.07 * near:
                k = math.copysign(near, k)
        if abs(k) > 50:
            continue
        r0 = sum(d[i] - k * zs[i] for i in low) / len(low)    # ưu tiên khớp đúng cạnh đáy
        if _on(p, cx, cy, k, r0):
            out.append((h, k, r0, out_way, False))
    return out


def _cell(x, y):
    return int(x * 100 // 1), int(y * 100 // 1)


def _fit_apex(p, normal, cen, known, apexes):
    """Mảnh không có cạnh ngang nhưng chạm đỉnh nón (nón đầu dao tại góc đường dao bị khối khác cắt xiên)."""
    out = []
    mx, my = sum(v[0] for v in p) / len(p), sum(v[1] for v in p) / len(p)
    for x, y, z in p:
        i, j = _cell(x, y)
        for h in (h for di in (-1, 0, 1) for dj in (-1, 0, 1) for h in apexes.get((i + di, j + dj), ())):
            cx, cy = cen[h]
            if abs(cx - x) >= APEX or abs(cy - y) >= APEX:
                continue
            out_way = normal[0] * (mx - cx) + normal[1] * (my - cy) > 0
            out.extend((h, k, r0, out_way, True) for k, r0 in known[h]
                       if k and abs(r0 + k * z) < APEX and _on(p, cx, cy, k, r0))
    return out


def _group_facets(verts, faces, normals, centers, edge_owner):
    """Gán mỗi mảnh vào 1 mặt tròn xoay. Mảnh có cạnh ngang lập ra mặt; các mảnh kề còn lại nằm trên
    mặt đó (mảnh ghép mí, tam giác vát) được lan sang. Trả ({mảnh: mã mặt}, [mặt])."""
    surfs: list = []                  # [chỉ số tâm, k, r0, outward, số mảnh, biết chắc]
    if not len(centers):
        return {}, surfs
    by_center = defaultdict(list)
    arr = np.asarray(centers, float)
    cen = arr.tolist()
    known = getattr(centers, "known", None) or {}
    apexes = defaultdict(list)
    for h, items in known.items():
        if any(k for k, _ in items):
            apexes[_cell(*cen[h])].append(h)
    side = [i for i, f in enumerate(faces) if len(f) == 1 and abs(normals[i][2]) < 0.999]
    xyz = verts.tolist()
    pts = {i: [xyz[v] for v in faces[i][0]] for i in side}
    height = {i: max(v[2] for v in p) - min(v[2] for v in p) for i, p in pts.items()}
    cand = {}
    for i in sorted(side, key=lambda i: -height[i]):       # mảnh cao cho số liệu chính xác hơn
        ids = []
        for h, k, r0, out, sure in _fit(pts[i], normals[i].tolist(), arr, cen, known, apexes):
            for s in by_center[h]:
                if (surfs[s][3] == out and abs(surfs[s][1] - k) < 0.02
                        and _on(pts[i], *cen[h], surfs[s][1], surfs[s][2])):
                    break
            else:
                s = len(surfs)
                surfs.append([h, k, r0, out, 0, sure])
                by_center[h].append(s)
            surfs[s][4] += 1
            ids.append(s)
        if ids:
            cand[i] = ids
    facet = {}
    for i, ids in cand.items():
        best = max(ids, key=lambda s: surfs[s][4])
        if surfs[best][4] >= MIN_FACETS or surfs[best][5]:
            facet[i] = best
    todo = list(facet)
    while todo:
        i = todo.pop()
        s = facet[i]
        h, k, r0 = surfs[s][:3]
        loop = faces[i][0]
        for a, b in zip(loop, loop[1:] + loop[:1]):
            j = edge_owner.get((b, a))
            if j in pts and j not in facet and _on(pts[j], *cen[h], k, r0, SAG):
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


def _merge_flat(verts, faces, normals, keep):
    """Gộp các mặt phẳng kề nhau thực ra là 1 mặt: đỉnh giao khối lệch vài phần nghìn mm làm tam giác dài và mảnh
    quay hướng đi, so hướng (`_plane_groups`) không nhận ra nên mặt vát hiện thành nan quạt. Ở đây xét khoảng cách
    từ đỉnh tới mặt phẳng, lan từ mặt lớn nhất. keep: các mảnh của mặt cong, không được đụng tới – 2 cung nối
    chữ S có 2 mảnh đầu cung đồng phẳng, gộp trước khi nhận mặt cong thì mất cung.
    Trả về (faces, normals): mặt bị gộp mất để [] cho số thứ tự các mặt khác không đổi."""
    from .step_mesh import _group_faces
    edge = {(a, b): i for i, f in enumerate(faces) for lp in f for a, b in zip(lp, lp[1:] + lp[:1])}
    xyz, nrm = verts.tolist(), [n.tolist() for n in normals]
    used = [i in keep or not f for i, f in enumerate(faces)]
    faces, normals = list(faces), list(normals)
    for s in sorted((i for i, u in enumerate(used) if not u), key=lambda i: -_area(verts, faces[i])):
        if used[s]:
            continue
        used[s] = True
        nx, ny, nz = nrm[s]
        ring = [xyz[v] for v in faces[s][0]]
        d = sum(nx * x + ny * y + nz * z for x, y, z in ring) / len(ring)
        group, todo = [s], [s]
        while todo:
            for lp in faces[todo.pop()]:
                for a, b in zip(lp, lp[1:] + lp[:1]):
                    j = edge.get((b, a))
                    if j is None or used[j]:
                        continue
                    m = nrm[j]
                    if m[0] * nx + m[1] * ny + m[2] * nz > 0.5 and all(
                            abs(nx * xyz[v][0] + ny * xyz[v][1] + nz * xyz[v][2] - d) <= TOL_FLAT
                            for q in faces[j] for v in q):
                        used[j] = True
                        group.append(j)
                        todo.append(j)
        if len(group) == 1:
            continue
        half = {(a, b) for i in group for lp in faces[i] for a, b in zip(lp, lp[1:] + lp[:1])}
        loops = _walk([(a, b) for a, b in half if (b, a) not in half])
        merged = _group_faces(verts, loops, normals[s]) if loops else None
        if merged is None or len(merged) != 1:              # biên tự chạm: để nguyên các mảnh
            continue
        for i in group:
            faces[i] = []
        faces[s] = merged[0]
    return faces, normals


def _area(verts, face) -> float:
    p = verts[face[0]] - verts[face[0][0]]
    return float(np.linalg.norm(np.cross(p[1:-1], p[2:]).sum(axis=0))) / 2


def _settle(verts, faces, normals, comps):
    """Toạ độ đỉnh mới: mỗi đỉnh nằm đúng trên mọi mặt phẳng / trụ / côn quanh nó. Đỉnh lưới lệch tới vài phần trăm mm
    (cung chia dây, mí vát, số float32); để lệch thì cạnh không nằm trên mặt, phần mềm CAD không khâu được thành khối."""
    around = defaultdict(list)                              # đỉnh -> [(pháp tuyến, d) | mảng cong]
    done = set()
    for c in comps:
        done.update(c.facets)
        for v in {v for i in c.facets for lp in faces[i] for v in lp}:
            around[v].append(c)
    for i, f in enumerate(faces):
        if f and i not in done:
            ids = list({v for lp in f for v in lp})
            n = normals[i]
            plane = (n, float(np.median(verts[ids] @ n)))
            for v in ids:
                around[v].append(plane)
    short: dict = {}                                        # đỉnh -> cạnh ngắn nhất chạm vào nó
    for f in faces:
        for lp in f:
            for a, b in zip(lp, lp[1:] + lp[:1]):
                n = math.dist(verts[a], verts[b])
                short[a], short[b] = min(n, short.get(a, n)), min(n, short.get(b, n))
    out = verts.copy()
    for c in comps:                                         # tối thiểu: đưa lên mặt tròn theo phương bán kính
        for v in {v for i in c.facets for v in faces[i][0]}:
            rel = verts[v][:2] - c.center
            d = float(np.hypot(*rel))
            r = c.r0 + c.k * verts[v][2]
            if d > APEX and abs(d - r) < (TOL_ON if c.k == 0 else TOL_CONE):
                out[v, :2] = c.center + rel * (r / d)
    for v, surfs in around.items():
        x = verts[v].copy()
        for _ in range(12):
            rows, off = [], []
            for s in surfs:
                if isinstance(s, tuple):
                    rows.append(s[0])
                    off.append(float(s[0] @ x) - s[1])
                    continue
                rel = x[:2] - s.center
                r = float(np.hypot(*rel))
                if r <= NEAR_TIP:                           # đỉnh nón: phương bán kính không xác định
                    rows = None
                    break
                size = math.hypot(1.0, s.k)
                rows.append(np.array([rel[0] / r, rel[1] / r, -s.k]) / size)
                off.append((r - s.r0 - s.k * float(x[2])) / size)
            if rows is None or max(map(abs, off)) < 1e-9:
                break
            # 2 mặt gần song song (tiếp tuyến) coi như 1: cắt đúng giao tuyến thì đỉnh chạy đi rất xa
            x = x - np.linalg.pinv(np.array(rows), rcond=0.05) @ np.array(off)
        if rows is not None:
            step = float(np.linalg.norm(x - verts[v]))
            # nét chữ khắc chỉ cỡ vài phần trăm mm: dời xa so với cạnh kề thì biên mặt bị xoắn
            if step <= min(SETTLE if max(map(abs, off)) > 1e-5 else SLIDE, short[v] / 4):
                out[v] = x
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
        _, self.k, self.r0, self.outward = surf[:4]
        self.loops, self.rings, self.apex, self.patch = [], [], None, False
        self.surf, self.halved, self.good = surf, False, None


def _simple_uv(verts, loop, center) -> bool:
    """Biên mảng cong trải phẳng ra (góc, z) phải là đa giác đơn: không tự cắt, chạm đỉnh nón nhiều nhất 1 chỗ."""
    rel = verts[loop][:, :2] - center
    d = np.hypot(rel[:, 0], rel[:, 1])
    tip = d <= NEAR_TIP                             # sát đỉnh nón thì góc không còn tin được
    if tip.any():
        if tip.all() or int((tip & ~np.roll(tip, 1)).sum()) > 1:
            return False                            # thắt nút: qua đỉnh nhiều lần
        k = int(np.argmax(~tip & np.roll(tip, 1)))  # bắt đầu vòng ngay sau đỉnh nón
        loop, rel, d, tip = loop[k:] + loop[:k], np.roll(rel, -k, 0), np.roll(d, -k), np.roll(tip, -k)
    n = len(loop) - int(tip.sum())
    ang = np.arctan2(rel[:n, 1], rel[:n, 0])
    u = ang[0] + np.concatenate([[0.0], np.cumsum((np.diff(ang) + np.pi) % (2 * np.pi) - np.pi)])
    z = verts[loop][:, 2]
    r = float(d.max())
    ring = np.column_stack([u * r, z[:n]])
    if tip.any():                                   # đỉnh nón trải thành 1 cạnh: góc cuối rồi góc đầu
        ring = np.vstack([ring, (u[-1] * r, z[n]), (u[0] * r, z[n])])
    elif abs((ang[0] - ang[-1] + np.pi) % (2 * np.pi) - np.pi - (u[0] - u[-1])) > 1e-6:
        return False                                # vòng quấn quanh trục mà không phải vòng tròn đủ
    if len(ring) < 3:
        return False
    poly = Polygon(ring)
    return poly.is_valid or poly.simplify(0.02, preserve_topology=False).is_valid     # bỏ qua gai vụn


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
        for c in comps:                       # phần tự thân của mảng chỉ xét 1 lần
            if c.good is None:
                c.good = _shape_comp(c, verts, faces)
            if not c.good:
                bad.add(id(c))
        if not bad:
            # vòng tròn đủ: mặt bên kia phải dùng đúng nguyên vòng đó
            rings_of = {id(c): {frozenset(r) for r in c.rings} for c in comps}
            face_loops: dict[int, set] = {}
            ring_of = set().union(*rings_of.values())
            for c in comps:
                for ring in c.rings:
                    key = frozenset(ring)
                    seen = set()                        # mỗi mặt / mảng bên kia chỉ xét 1 lần
                    for a, b in zip(ring, ring[1:] + ring[:1]):
                        j = owner["edge"].get((b, a))
                        o = of.get(j)
                        other = id(o) if o is not None else j
                        if other in seen:
                            continue
                        seen.add(other)
                        if o is not None:
                            ok = key in rings_of[id(o)]
                        elif j is not None:
                            if j not in face_loops:
                                face_loops[j] = {frozenset(lp) for lp in faces[j]}
                            ok = key in face_loops[j]
                        else:
                            ok = False
                        if not ok:
                            bad.add(id(c))
            pairs = {r for r in ring_of if len(r) == 2}
            for c in comps:
                if c.patch and pairs:
                    for a, b in zip(c.loops[0], c.loops[0][1:] + c.loops[0][:1]):
                        if frozenset((a, b)) in pairs:
                            bad.add(id(c))
        if not bad:
            break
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

    # cạnh ngang thành cung tròn, trừ giao tuyến với mặt khác trục: giữ là dây cung
    of = {i: c for c in comps for i in c.facets}
    for c in comps:
        c.chords = set()
        for a, b in c.edge:
            if abs(verts[a][2] - verts[b][2]) < TOL_Z:
                j = owner["edge"].get((b, a))
                o = of.get(j)
                if not (j in normals_flat or (o is not None and o.surf[0] == c.surf[0])):
                    c.chords.add(frozenset((a, b)))
    return comps


def _shape_comp(c, verts, faces) -> bool:
    """Tìm biên của mảng, phân loại (2 vòng tròn / chóp nón / mảng vá); False nếu không ghi được."""
    half = {(a, b) for i in c.facets for loop in faces[i] for a, b in zip(loop, loop[1:] + loop[:1])}
    c.edge = [(a, b) for a, b in half if (b, a) not in half]
    c.loops = _walk(c.edge)
    if c.loops is None:
        return False
    c.rings, c.patch, c.apex = [], False, None
    for loop in c.loops:
        z = verts[loop][:, 2]
        if z.max() - z.min() < TOL_Z and abs(abs(_sweep(verts, loop, c.center)) - 360) < 1:
            c.rings.append(loop)
    if len(c.rings) == len(c.loops) == 2:
        return True
    if len(c.rings) == len(c.loops) == 1:
        used = {v for i in c.facets for v in faces[i][0]}
        c.apex = next((v for v in used if np.hypot(*(verts[v][:2] - c.center)) <= APEX), None)
        return c.apex is not None
    if len(c.loops) == 1 and not c.rings:
        c.patch = True
        return _simple_uv(verts, c.loops[0], c.center)
    return False


def _index(faces, normals, owner):
    """owner: cạnh có hướng -> mảnh, các mảnh nằm ngang, vòng của từng mảnh."""
    owner["loops"] = faces
    owner["flat"] = {i for i, f in enumerate(faces) if f and abs(normals[i][2]) > 0.999}
    owner["edge"] = {(a, b): i for i, f in enumerate(faces) for lp in f for a, b in zip(lp, lp[1:] + lp[:1])}


def build_body(verts: np.ndarray, faces, normals, centers, skip=frozenset()) -> Body:
    """Khối B-rep từ các mảnh phẳng (vòng đỉnh) + tâm cung của bản vẽ. centers rỗng -> toàn mặt phẳng.
    skip: các mảnh phải để nguyên mặt phẳng."""
    owner: dict = {}
    _index(faces, normals, owner)
    facet, surfs = _group_facets(verts, faces, normals, centers, owner["edge"])
    facet = {i: s for i, s in facet.items() if i not in skip}
    faces, normals = _merge_flat(verts, faces, normals, facet)
    _index(faces, normals, owner)
    verts = _snap_cuts(verts, faces, normals, centers, facet, surfs)
    comps = _components(verts, faces, facet, surfs, centers, owner) if facet else []
    if facet:                               # mảng cong không ghi được thì về mặt phẳng, gộp nốt
        faces, normals = _merge_flat(verts, faces, normals, {i for c in comps for i in c.facets})

    points = verts.tolist()
    body = Body(points)
    lines: dict = {}
    arcs: dict = {}          # dây cung -> chỉ số cạnh cung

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

    moved = _settle(verts, faces, normals, comps)
    # đỉnh sát đỉnh nón (lệch vài phần trăm mm) đưa về đúng đỉnh nón: để lệch thì biên mặt côn bị coi là hở
    for c in comps:
        if c.k:
            tip = np.array([c.center[0], c.center[1], -c.r0 / c.k])
            used = np.array(sorted({v for i in c.facets for v in faces[i][0]}))
            moved[used[np.linalg.norm(verts[used] - tip, axis=1) < APEX_SNAP]] = tip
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
                if abs(verts[a][2] - verts[b][2]) < TOL_Z and frozenset((a, b)) not in arcs and frozenset((a, b)) not in c.chords:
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
            body.faces.append(Face("round", loops_out, surf=surf, outward=c.outward, facets=c.facets))
        else:
            body.faces.extend(Face("round", [lp], surf=surf, outward=c.outward, facets=c.facets) for lp in loops_out)

    for i, f in enumerate(faces):
        if i in done or not f:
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
    _join_points(body)
    _merge_arcs(body)
    return body


_AROUND = list(itertools.product((0, -1, 1), repeat=3))


def _same_points(points, tol):
    """canon[i] = đỉnh đại diện của cụm đỉnh cách nhau không quá `tol`; None nếu không đỉnh nào trùng.
    Dò cả ô lưới bên cạnh: làm tròn toạ độ thì 2 đỉnh sát nhau nằm hai bên ranh ô bị sót."""
    pts = np.asarray(points, float)
    cells: dict = defaultdict(list)                  # ô lưới cạnh `tol` -> các đỉnh đại diện
    canon = list(range(len(pts)))
    for i, c in enumerate(np.floor(pts / tol).astype(np.int64).tolist()):
        for d in _AROUND:
            near = cells.get((c[0] + d[0], c[1] + d[1], c[2] + d[2]))
            j = next((j for j in near or () if np.abs(pts[j] - pts[i]).max() <= tol), None)
            if j is not None:
                canon[i] = j
                break
        else:
            cells[tuple(c)].append(i)
    return None if all(j == i for i, j in enumerate(canon)) else canon


def _join_points(body: Body):
    """Gộp các đỉnh trùng nhau (đưa lên mặt tròn thì chập làm một) và bỏ cạnh dài 0: cạnh như vậy làm
    phần mềm CAD đọc mặt cong thành mặt vô hạn."""
    canon = _same_points(body.points, JOIN)
    if canon is None:
        return
    lines: dict = {}
    remap: list = []                                 # cạnh cũ -> (cạnh mới, đảo chiều) | None
    edges: list = []
    for a, b, arc in body.edges:
        a, b = canon[a], canon[b]
        if a == b:
            remap.append(None)
            continue
        key = None if arc else frozenset((a, b))
        if key in lines:
            e = lines[key]
            remap.append((e, edges[e][0] != a))
            continue
        if key:
            lines[key] = len(edges)
        remap.append((len(edges), False))
        edges.append((a, b, arc))
    body.edges = edges
    faces = []
    for f in body.faces:
        loops = []
        for loop in f.loops:
            out: list = []
            for e, fwd in loop:
                if remap[e] is None:
                    continue
                new = (remap[e][0], fwd != remap[e][1])
                if out and out[-1] == (new[0], not new[1]):    # đi rồi quay lại đúng cạnh đó
                    out.pop()
                else:
                    out.append(new)
            while len(out) > 1 and out[0] == (out[-1][0], not out[-1][1]):
                out = out[1:-1]
            if len(out) > 1:
                loops.append(out)
        if loops:
            f.loops = loops
            faces.append(f)
    body.faces = _drop_fins(faces)


def cut_fins(verts, faces):
    """Bỏ vây dày 0 (2 mặt trùng khít quay lưng vào nhau, đỉnh lệch nhau dưới `JOIN`) ngay từ lưới. Phải làm trước khi
    nhận mặt cong: vây xẻ ngang mặt côn thì mặt côn bị chia thành nhiều mảnh, hiện các tia ở góc bo."""
    canon = _same_points(verts, JOIN)
    if canon is None:
        return faces

    def joined(loop, name):
        out = [name(v) for v in loop]
        return [v for v, w in zip(out, out[-1:] + out[:-1]) if v != w]

    waiting, fins = defaultdict(list), set()
    for i, f in enumerate(faces):
        lp = joined(f[0], canon.__getitem__) if len(f) == 1 else []
        if len(lp) < 3:
            continue
        ring = list(zip(lp, lp[1:] + lp[:1]))
        other = waiting.get(frozenset((b, a) for a, b in ring))
        if other:
            fins.update((i, other.pop()))
        else:
            waiting[frozenset(ring)].append(i)
    if not fins:
        return faces
    rim = {canon[v] for i in fins for v in faces[i][0]}      # chỉ gộp các đỉnh của vây, chỗ khác để nguyên
    out = []
    for i, f in enumerate(faces):
        if i in fins:
            continue
        loops = [joined(lp, lambda v: canon[v] if canon[v] in rim else v) for lp in f]
        if len(loops[0]) >= 3:
            out.append([lp for lp in loops if len(lp) >= 3])
    half = [e for f in out for lp in f for e in zip(lp, lp[1:] + lp[:1])]
    whole = set(half)
    return out if len(whole) == len(half) and all((b, a) in whole for a, b in half) else faces


def _drop_fins(faces):
    """Bỏ từng cặp mặt phẳng trùng khít quay lưng vào nhau: vây dày 0 còn lại khi gộp đỉnh (lưới sót vây dày vài
    phần trăm nghìn mm ở chỗ khối quét dao V nối cung với cung). Để lại thì 1 cạnh có 4 mặt, cả khối bị coi là hở."""
    waiting: dict = defaultdict(list)
    gone = set()
    for i, f in enumerate(faces):
        if f.kind != "plane" or len(f.loops) != 1:
            continue
        other = waiting.get(frozenset((e, not fwd) for e, fwd in f.loops[0]))
        if other:
            gone.update((i, other.pop()))
        else:
            waiting[frozenset(f.loops[0])].append(i)
    return [f for i, f in enumerate(faces) if i not in gone] if gone else faces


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


def open_facets(body: Body) -> set:
    """Các mảnh lưới của những mặt cong nằm sát chỗ vỏ bị hở."""
    count = defaultdict(int)
    bad = set()                                       # đỉnh ở chỗ hở
    for f in body.faces:
        for lp in f.loops:
            prev = None
            for e, fwd in [*lp, lp[0]]:
                a, b, _ = body.edges[e]
                s, t = (a, b) if fwd else (b, a)
                if prev is not None and prev != s:
                    bad.update((prev, s))
                prev = t
            for h in lp:
                count[h] += 1
    for (e, fwd), n in count.items():
        if n != 1 or count.get((e, not fwd)) != 1:
            bad.update(body.edges[e][:2])
    return {i for f in body.faces if f.kind == "round"
            and any(v in bad for lp in f.loops for e, _ in lp for v in body.edges[e][:2]) for i in f.facets}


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
