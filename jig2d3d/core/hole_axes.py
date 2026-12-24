"""Đường nối lỗ ren ↔ vị trí bắt ốc trên hình nổ của bản vẽ lắp ráp.

Nhận dạng theo hình khối, không theo tên block: lỗ tròn trên các mặt ngang của từng linh kiện (dùng được cả
cho linh kiện lấy từ file STEP), cộng tâm của linh kiện có viền tròn (ốc, đệm, chốt). Hai linh kiện lắp sát
nhau có tâm lỗ trùng nhau thì nối bằng 1 đoạn đứng trong khe tách; phần bị linh kiện che thì không vẽ.
Chốt 'CHOT' đã có đường trục riêng (asm_pdf.pin_axes) nên bỏ qua ở đây."""
from __future__ import annotations

import math

import numpy as np

from .assembly import Assembly

MAX_HOLE_R = 8.0        # lỗ to hơn thì không phải lỗ bắt ốc
MAX_ROUND_R = 15.0      # linh kiện tròn to hơn thì không coi là ốc / đệm
SAME_AXIS = 0.3         # tâm lệch không quá chừng này (mm) thì cùng 1 trục
TOUCH = 2.0             # lúc lắp, 2 linh kiện cách nhau theo Z quá chừng này thì không bắt vào nhau
SAMPLE = 0.25           # bước dò che khuất (mm)
STRIP = 4.0             # tam giác rộng hơn chừng này (mm, theo chiều ngang hình) thì đoạn nào cũng phải xét
MISALIGN = 0.05         # 2 lỗ lắp chồng lệch tâm quá chừng này (mm) thì báo lỗ vẽ lệch
SIMILAR = 2.5           # chỉ so lỗ cỡ gần nhau (ren / lỗ thoát / thân ốc); lỗ tránh to hơn nhiều thì bỏ qua


def _loops(edges: set) -> list[list[int]]:
    """Ghép các cạnh biên có hướng thành vòng kín."""
    nxt: dict[int, list[int]] = {}
    for a, b in edges:
        nxt.setdefault(a, []).append(b)
    out = []
    while nxt:
        start = next(iter(nxt))
        loop, cur = [], start
        while cur in nxt:
            loop.append(cur)
            to = nxt[cur].pop()
            if not nxt[cur]:
                del nxt[cur]
            cur = to
        if cur == start:
            out.append(loop)
    return out


def _circle(pts: np.ndarray, max_r: float) -> tuple[float, float] | None:
    """Tâm nếu vòng điểm là đường tròn bán kính <= max_r."""
    if len(pts) < 8:
        return None
    c = (pts.min(axis=0) + pts.max(axis=0)) / 2
    r = np.hypot(*(pts - c).T)
    mean = float(r.mean())
    chord = np.hypot(*(np.roll(pts, -1, axis=0) - pts).T)
    if not 0.2 < mean <= max_r or r.max() - r.min() > 0.04 * mean or chord.max() > 0.85 * mean:
        return None
    return float(c[0]), float(c[1])


def mesh_holes(verts: np.ndarray, tris: np.ndarray) -> list[tuple[float, float, float, float]]:
    """[(x, y, z thấp nhất, z cao nhất)] các lỗ tròn trên mặt ngang, toạ độ riêng của lưới."""
    return [h[:4] for h in mesh_holes_r(verts, tris)]


def mesh_holes_r(verts: np.ndarray, tris: np.ndarray) -> list[tuple[float, float, float, float, float]]:
    """Như mesh_holes, thêm bán kính lỗ (nhỏ nhất nếu lỗ bậc)."""
    # gộp đỉnh trùng: lưới đọc từ STEP không dùng chung đỉnh giữa các mặt
    pts, index = np.unique(np.round(np.asarray(verts, float), 3), axis=0, return_inverse=True)
    t = index.reshape(-1)[np.asarray(tris, dtype=np.int64)]
    a, b, c = pts[t[:, 0]], pts[t[:, 1]], pts[t[:, 2]]
    n = np.cross(b - a, c - a)
    length = np.linalg.norm(n, axis=1)
    flat = (length > 1e-9) & (np.abs(n[:, 2]) > 0.999 * length)
    faces: dict[tuple, set] = {}
    for tri, z, up in zip(t[flat].tolist(), a[flat, 2].tolist(), (n[flat, 2] > 0).tolist()):
        edges = faces.setdefault((up, round(z, 2)), set())
        for e in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            if (e[1], e[0]) in edges:
                edges.remove((e[1], e[0]))         # cạnh trong của mặt
            else:
                edges.add(e)
    found: list[list[float]] = []
    for (up, z), edges in faces.items():
        for loop in _loops(edges):
            xy = pts[loop, :2]
            x, y = xy[:, 0], xy[:, 1]
            area = float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
            if (area if up else -area) >= 0:       # biên ngoài của mặt (đỉnh trụ, đáy hốc), không phải lỗ
                continue
            center = _circle(xy, MAX_HOLE_R)
            if center is None:
                continue
            r = float(np.hypot(*(xy - center).T).mean())
            for h in found:
                if math.hypot(h[0] - center[0], h[1] - center[1]) <= SAME_AXIS:
                    h[2], h[3], h[4] = min(h[2], z), max(h[3], z), min(h[4], r)
                    break
            else:
                found.append([center[0], center[1], z, z, r])
    return [tuple(h) for h in found]


def _round_center(p) -> tuple[float, float] | None:
    """Tâm (toạ độ thế giới) của linh kiện nhỏ có viền tròn."""
    # hình chiếu linh kiện từ file STEP có thể gồm nhiều mảnh (MultiPolygon): xét mảnh lớn nhất,
    # và chỉ khi mảnh đó phủ gần hết cả linh kiện
    main = max(getattr(p.plate, "geoms", [p.plate]), key=lambda g: g.area)
    if any(abs(a - b) > 0.5 for a, b in zip(main.bounds, p.plate.bounds)):
        return None
    ring = main.exterior
    x0, y0, x1, y1 = main.bounds
    r = (x1 - x0 + y1 - y0) / 4
    if not 0 < r <= MAX_ROUND_R or 4 * math.pi * abs(_area(ring)) < 0.97 * ring.length ** 2:
        return None
    return (x0 + x1) / 2, (y0 + y1) / 2


def _area(ring) -> float:
    xy = np.asarray(ring.coords)[:, :2]
    x, y = xy[:, 0], xy[:, 1]
    return float(np.dot(x[:-1], y[1:]) - np.dot(y[:-1], x[1:])) / 2


def _part_holes(asm: Assembly, p) -> list[tuple[float, float, float, float, float]]:
    """mesh_holes_r của linh kiện, nhớ trong bộ lắp ghép: các lần chèn giống nhau, và lần xuất PDF sau khi đã kiểm
    lỗ lệch, không phải dò lại."""
    cache = asm.__dict__.setdefault("_hole_cache", {})
    key = id(p.verts)
    if key not in cache:
        cache[key] = (p.verts, mesh_holes_r(p.verts, p.tris))     # giữ verts để id không bị dùng lại
    return cache[key][1]


def _axis_points(asm: Assembly) -> list[tuple[float, float, int, float, float]]:
    """[(x, y, số linh kiện, z thấp, z cao)] theo toạ độ thế giới lúc lắp."""
    out = []
    for i, p in enumerate(asm.parts):
        if p.bn.pos == "CHOT":
            continue
        own = [(x + p.x0, y + p.y0, i, lo + p.z0, hi + p.z0) for x, y, lo, hi, _ in _part_holes(asm, p)]
        center = _round_center(p)
        if center is not None:
            # thân linh kiện tròn thay cho các lỗ đồng tâm của nó
            own = [h for h in own if math.hypot(h[0] - center[0], h[1] - center[1]) > SAME_AXIS]
            zs = p.verts[:, 2]
            own.append((*center, i, p.z0 + float(zs.min()), p.z0 + float(zs.max())))
        out += own
    return out


def hole_axes(asm: Assembly, offsets: list[float]) -> list[tuple[tuple, tuple]]:
    """Các đoạn nối trong khe tách, toạ độ 3D đã tách (chưa trừ phần bị che)."""
    groups: list[list] = []
    cells: dict[tuple, list] = {}
    for h in _axis_points(asm):
        kx, ky = int(round(h[0] / SAME_AXIS)), int(round(h[1] / SAME_AXIS))
        group = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for g in cells.get((kx + dx, ky + dy), ()):
                    if group is None and math.hypot(g[0][0] - h[0], g[0][1] - h[1]) <= SAME_AXIS:
                        group = g
        if group is None:
            group = []
            groups.append(group)
            cells.setdefault((kx, ky), []).append(group)
        group.append(h)

    out = []
    for g in groups:
        g.sort(key=lambda h: (h[3] + h[4]) / 2 + offsets[h[2]])
        for low, high in zip(g, g[1:]):
            _, _, i, lo_a, hi_a = low
            x, y, j, lo_b, hi_b = high
            if i == j or lo_b - hi_a > TOUCH or lo_a - hi_b > TOUCH:
                continue
            a, b = hi_a + offsets[i], lo_b + offsets[j]
            if b - a > 0.5:
                out.append(((x, y, a), (x, y, b)))
    return out


def misaligned_holes(asm: Assembly) -> list[tuple[str, str, float, float, float]]:
    """[(block a, block b, x, y, độ lệch)] lỗ tròn cỡ gần nhau của 2 linh kiện lắp sát nhau (theo Z), tâm lỗ này nằm
    trong lỗ kia nhưng không trùng tâm – gần như chắc chắn là vẽ lệch. Toạ độ thế giới, vị trí lắp (chưa tách)."""
    pts = []                                              # (x, y, r, linh kiện, z thấp, z cao)
    for i, p in enumerate(asm.parts):
        pts += [(x + p.x0, y + p.y0, r, i, lo + p.z0, hi + p.z0) for x, y, lo, hi, r in _part_holes(asm, p)]
        center = _round_center(p)
        if center is not None and p.bn.pos != "CHOT":               # thân ốc / đệm / chốt tròn
            x0, _, x1, _ = p.plate.bounds
            zs = p.verts[:, 2]
            pts.append((*center, (x1 - x0) / 2, i, p.z0 + float(zs.min()), p.z0 + float(zs.max())))
    pts.sort(key=lambda h: h[0])
    out, seen = [], set()
    for k, a in enumerate(pts):
        for b in pts[k + 1:]:
            if b[0] - a[0] > 2 * MAX_ROUND_R:
                break
            if a[3] == b[3] or b[4] - a[5] > TOUCH or a[4] - b[5] > TOUCH:
                continue
            d = math.hypot(a[0] - b[0], a[1] - b[1])
            small, big = sorted((a[2], b[2]))
            if MISALIGN < d < big and big <= SIMILAR * small:
                pair = tuple(sorted((asm.parts[a[3]].block, asm.parts[b[3]].block)))
                spot = (pair, round(a[0]), round(a[1]))
                if spot not in seen:
                    seen.add(spot)
                    out.append((*pair, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, d))
    return out


def visible_spans(segments, triangles: np.ndarray, toward_viewer) -> list[tuple[tuple, tuple]]:
    """Cắt bỏ phần đoạn thẳng đứng bị che (phép chiếu song song). triangles: (N, 3, 3) toạ độ 3D đã tách."""
    d = np.asarray(toward_viewer, float)
    d /= np.linalg.norm(d)
    u = np.cross((0.0, 0.0, 1.0), d)
    u /= np.linalg.norm(u)                  # ngang màn hình: đoạn đứng có u không đổi
    basis = np.array([u, np.cross(d, u), d])
    tri = triangles @ basis.T               # (ngang, dọc, sâu)
    lo, hi = tri.min(axis=1), tri.max(axis=1)
    # tam giác hẹp xếp theo mép trái: mỗi đoạn chỉ xét dải STRIP quanh nó thay vì quét cả lưới vài trăm nghìn mặt
    wide = hi[:, 0] - lo[:, 0] > STRIP
    narrow = np.flatnonzero(~wide)
    narrow = narrow[np.argsort(lo[narrow, 0])]
    left, wide = lo[narrow, 0], np.flatnonzero(wide)
    out = []
    for a, b in segments:
        a, b = np.asarray(a, float), np.asarray(b, float)
        n = min(1000, max(2, int(np.linalg.norm(b - a) / SAMPLE) + 1))
        points = a + (b - a) * np.linspace(0.0, 1.0, n)[:, None]
        q = points @ basis.T
        near = np.concatenate([narrow[np.searchsorted(left, q[0, 0] - STRIP - 1e-6):
                                      np.searchsorted(left, q[0, 0], side="right")], wide])
        near = near[(lo[near, 0] <= q[0, 0]) & (hi[near, 0] >= q[0, 0]) & (lo[near, 1] <= q[:, 1].max())
                    & (hi[near, 1] >= q[:, 1].min()) & (hi[near, 2] > q[:, 2].min())]
        p0, p1, p2 = tri[near, 0], tri[near, 1], tri[near, 2]
        e1, e2 = p1 - p0, p2 - p0
        det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
        ok = np.abs(det) > 1e-9             # mặt nhìn nghiêng thành 1 nét thì không che được gì
        p0, e1, e2, det = p0[ok], e1[ok], e2[ok], det[ok]
        hidden = np.zeros(n, dtype=bool)
        for k in range(0, len(p0), 4000):   # chia khúc cho đỡ tốn bộ nhớ
            s = slice(k, k + 4000)
            rx = q[:, 0, None] - p0[s, 0]
            ry = q[:, 1, None] - p0[s, 1]
            w1 = (rx * e2[s, 1] - ry * e2[s, 0]) / det[s]
            w2 = (ry * e1[s, 0] - rx * e1[s, 1]) / det[s]
            depth = p0[s, 2] + w1 * e1[s, 2] + w2 * e2[s, 2]
            inside = (w1 >= -1e-6) & (w2 >= -1e-6) & (w1 + w2 <= 1 + 1e-6)
            hidden |= (inside & (depth > q[:, 2, None] + 0.05)).any(axis=1)
        seen = np.concatenate([[False], ~hidden, [False]]).astype(np.int8)
        starts = np.flatnonzero(np.diff(seen) == 1)
        ends = np.flatnonzero(np.diff(seen) == -1) - 1
        out += [(tuple(points[s].tolist()), tuple(points[e].tolist())) for s, e in zip(starts, ends) if e > s]
    return out
