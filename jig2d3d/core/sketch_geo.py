"""Hình học nét 2D của sketch trong cửa sổ Thiết kế 3D. Không phụ thuộc Qt.

Nét là tuple không đổi được, góc tính bằng radian, cung luôn ngược chiều kim đồng hồ:
  ('L', p, q) | ('C', tâm, r) | ('A', tâm, r, góc đầu, góc quét)
Lúc đọc từ AutoCAD còn có ('W', ((x, y, bulge), …), kín) – đa tuyến, được tách thành các nét trên bằng `split`.
"""
from __future__ import annotations

import math

import numpy as np

EPS = 1e-9
JOIN = 0.01                    # mm – 2 đầu nét cách nhau dưới mức này coi như chạm
TAU = 2 * math.pi


class SketchError(ValueError):
    """Thao tác vẽ không làm được; nội dung hiện thẳng cho người dùng. `at`: chỗ có lỗi (nếu biết); `bad`: số thứ tự các ràng
    buộc mâu thuẫn nhau."""

    def __init__(self, text: str, at=None, bad=()):
        super().__init__(text)
        self.at = at
        self.bad = frozenset(bad)


def P(x, y) -> tuple:
    return (float(x), float(y))


def add(a, b):
    return (a[0] + b[0], a[1] + b[1])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def mul(a, k):
    return (a[0] * k, a[1] * k)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def angle(a, b=None):
    """Góc của vector a (hoặc từ a tới b)."""
    return math.atan2(a[1], a[0]) if b is None else math.atan2(b[1] - a[1], b[0] - a[0])


def polar(c, r, a):
    return (c[0] + r * math.cos(a), c[1] + r * math.sin(a))


def unit(a):
    n = math.hypot(*a)
    if n < EPS:
        raise SketchError("Hai điểm trùng nhau.")
    return (a[0] / n, a[1] / n)


def perp(a):
    return (-a[1], a[0])


def bulge_arc(p, q, b):
    """Đoạn đa tuyến có bulge -> ('A', …) góc quét có dấu."""
    sweep = 4 * math.atan(b)
    d = sub(q, p)
    k = (1 - b * b) / (4 * b)
    c = add(mul(add(p, q), 0.5), mul(perp(d), k))
    return ("A", c, dist(p, c), angle(c, p), sweep)


def at(prim, t):
    """Điểm ở vị trí t (0..1) của đoạn."""
    if prim[0] == "L":
        return (prim[1][0] + (prim[2][0] - prim[1][0]) * t, prim[1][1] + (prim[2][1] - prim[1][1]) * t)
    if prim[0] == "C":
        return polar(prim[1], prim[2], TAU * t)
    return polar(prim[1], prim[2], prim[3] + prim[4] * t)


def param(prim, p, free=False):
    """Vị trí t của điểm p (nằm trên đường mang đoạn). free: không ép vào 0..1 khi p nằm ngoài đoạn."""
    if prim[0] == "L":
        d = sub(prim[2], prim[1])
        t = dot(sub(p, prim[1]), d) / max(dot(d, d), EPS * EPS)
        return t if free else min(max(t, 0.0), 1.0)
    a = angle(prim[1], p)
    if prim[0] == "C":
        return (a % TAU) / TAU
    sweep = prim[4]
    turn = ((a - prim[3]) * (1 if sweep > 0 else -1)) % TAU
    size = abs(sweep)
    if turn > size and turn - size > (TAU - size) / 2:       # gần đầu cung hơn cuối cung
        turn -= TAU
    t = turn / size
    return t if free else min(max(t, 0.0), 1.0)


def part(prim, t0, t1):
    """Khúc t0..t1 của 1 đoạn."""
    if prim[0] == "L":
        return ("L", at(prim, t0), at(prim, t1))
    a0, sweep = (0.0, TAU) if prim[0] == "C" else (prim[3], prim[4])
    return ("A", prim[1], prim[2], a0 + sweep * t0, sweep * (t1 - t0))


def length(prim):
    if prim[0] == "L":
        return dist(prim[1], prim[2])
    return prim[2] * (TAU if prim[0] == "C" else abs(prim[4]))


def meet(a, b, extend_a=False, extend_b=False, tol=1e-6):
    """Các điểm cắt nhau của 2 đoạn đơn; extend_*: coi đoạn đó dài vô hạn / trọn vòng."""
    def on(prim, p, ext):
        if ext or prim[0] == "C":
            return True
        size = max(length(prim), EPS)
        t = param(prim, p, True)
        return -tol / size <= t <= 1 + tol / size

    if a[0] == "L" and b[0] == "L":
        d, e = sub(a[2], a[1]), sub(b[2], b[1])
        det = cross(d, e)
        if abs(det) <= 1e-10 * max(math.hypot(*d) * math.hypot(*e), EPS):
            return []
        t = cross(sub(b[1], a[1]), e) / det
        pts = [at(a, t)]
    elif a[0] == "L" or b[0] == "L":
        ln, ci = (a, b) if a[0] == "L" else (b, a)
        d = sub(ln[2], ln[1])
        n = math.hypot(*d)
        if n < EPS:
            return []
        u = mul(d, 1 / n)
        foot = add(ln[1], mul(u, dot(sub(ci[1], ln[1]), u)))
        h = dist(foot, ci[1])
        r = ci[2]
        if h > r + tol:
            return []
        k = math.sqrt(max(r * r - h * h, 0.0))
        pts = [foot] if k < math.sqrt(2 * r * tol) * 0.1 else [add(foot, mul(u, k)), add(foot, mul(u, -k))]
    else:
        d = dist(a[1], b[1])
        r, s = a[2], b[2]
        if d < 1e-7 or d > r + s + tol or d < abs(r - s) - tol:
            return []
        x = (d * d + r * r - s * s) / (2 * d)
        h = math.sqrt(max(r * r - x * x, 0.0))
        u = mul(sub(b[1], a[1]), 1 / d)
        m = add(a[1], mul(u, x))
        pts = [m] if h < math.sqrt(2 * min(r, s) * tol) * 0.1 else [add(m, mul(perp(u), h)), add(m, mul(perp(u), -h))]
    return [p for p in pts if on(a, p, extend_a) and on(b, p, extend_b)]


def prims(cur) -> list:
    if cur[0] in "LCA":
        return [cur]
    if cur[0] == "P":
        pts = cur[1]
        return [("L", tuple(p), tuple(q)) for p, q in zip(pts, pts[1:]) if dist(p, q) > EPS]
    v, closed = cur[1], cur[2]
    out = []
    for (x, y, b), (x2, y2, _) in zip(v, v[1:] + (v[:1] if closed else ())):
        p, q = (x, y), (x2, y2)
        if dist(p, q) > EPS:
            out.append(bulge_arc(p, q, b) if abs(b) > EPS else ("L", p, q))
    return out


def is_closed(cur) -> bool:
    return cur[0] == "C" or (cur[0] == "W" and bool(cur[2]))


def curve(chain: list, closed: bool = False):
    """Chuỗi đoạn nối tiếp -> 1 nét: đoạn đơn thành L / A / C, nhiều đoạn thành đa tuyến."""
    chain = [p for p in chain if length(p) > 1e-7]
    if not chain:
        return None
    if len(chain) == 1 and not (closed and chain[0][0] == "A"):
        p = chain[0]
        return ("A", p[1], p[2], (p[3] + p[4]) % TAU, -p[4]) if p[0] == "A" and p[4] < 0 else p
    v = []
    for p in chain:
        for q in ([part(p, 0, 0.5), part(p, 0.5, 1)] if p[0] == "C" or (p[0] == "A" and abs(p[4]) > math.pi * 1.5) else [p]):
            s = at(q, 0)
            v.append((s[0], s[1], math.tan(q[4] / 4) if q[0] == "A" else 0.0))
    if not closed:
        e = at(chain[-1], 1)
        v.append((e[0], e[1], 0.0))
    return ("W", tuple(v), closed)


def points(cur, step=math.radians(5)) -> np.ndarray:
    """Đường gấp khúc bám nét, để vẽ và để chọn bằng chuột."""
    out = []
    for p in prims(cur):
        n = 1 if p[0] == "L" else max(2, int((TAU if p[0] == "C" else abs(p[4])) / step) + 1)
        new = [at(p, k / n) for k in range(n + 1)]
        out += new[1:] if out else new
    return np.array(out, float).reshape(-1, 2)


def bbox(curves):
    """(thấp nhất, cao nhất) chính xác, kể cả chỗ cung phình ra giữa 2 đầu."""
    pts = []
    for c in curves:
        for p in prims(c):
            pts += [at(p, 0), at(p, 1)]
            if p[0] != "L":
                for k in range(4):
                    q = polar(p[1], p[2], k * math.pi / 2)
                    if p[0] == "C" or dist(at(p, param(p, q)), q) < 1e-9 * max(p[2], 1):
                        pts.append(q)
    if not pts:
        return None
    pts = np.array(pts, float)
    return pts.min(axis=0), pts.max(axis=0)


def transform(cur, m, t=(0.0, 0.0)):
    """p -> m·p + t; m là phép quay / lật / phóng đều."""
    (a, b), (c, d) = m
    f = lambda p: (a * p[0] + b * p[1] + t[0], c * p[0] + d * p[1] + t[1])  # noqa: E731
    det = a * d - b * c
    k = math.sqrt(abs(det))
    if cur[0] == "L":
        return ("L", f(cur[1]), f(cur[2]))
    if cur[0] == "C":
        return ("C", f(cur[1]), cur[2] * k)
    if cur[0] == "A":
        ctr = f(cur[1])
        a0, sweep = cur[3], cur[4]
        start = f(polar(cur[1], cur[2], a0 if det > 0 else a0 + sweep))      # lật: đầu và cuối đổi chỗ
        return ("A", ctr, cur[2] * k, angle(ctr, start) % TAU, sweep)
    if cur[0] == "P":
        return ("P", [f(p) for p in cur[1]])
    s = 1 if det > 0 else -1
    return ("W", tuple((*f(v[:2]), v[2] * s) for v in cur[1]), cur[2])


def move(cur, d):
    return transform(cur, ((1, 0), (0, 1)), d)


def arc3(p, m, q):
    """Cung qua 3 điểm."""
    c = center3(p, m, q)
    a0, am, a1 = angle(c, p), angle(c, m), angle(c, q)
    if (am - a0) % TAU < (a1 - a0) % TAU:
        return ("A", c, dist(c, p), a0 % TAU, (a1 - a0) % TAU)
    return ("A", c, dist(c, p), a1 % TAU, (a0 - a1) % TAU)


def center3(a, b, c):
    d = 2 * cross(sub(b, a), sub(c, a))
    if abs(d) < 1e-9 * max(dist(a, b) * dist(a, c), EPS):
        raise SketchError("Ba điểm thẳng hàng.")
    u, v = sub(b, a), sub(c, a)
    return add(a, ((v[1] * dot(u, u) - u[1] * dot(v, v)) / d, (u[0] * dot(v, v) - v[0] * dot(u, u)) / d))


def ellipse(c, major, ratio):
    """Elip thành đa tuyến gồm các cung (như AutoCAD PELLIPSE = 1), lệch dưới 0.01 mm với jig cỡ thường."""
    a, rot = math.hypot(*major), angle(major)
    b = a * ratio
    if a < EPS or b < EPS:
        raise SketchError("Bán kính phải lớn hơn 0.")
    if b > a:                                           # trục nhập vào là trục ngắn
        a, b, rot = b, a, rot + math.pi / 2
    n = 16
    cur = _ellipse_arcs(a, b, n)
    while n < 256 and _off_ellipse(cur, a, b) > 0.008:  # elip lớn hoặc dẹt: chia nhỏ thêm
        n *= 2
        cur = _ellipse_arcs(a, b, n)
    cos, sin = math.cos(rot), math.sin(rot)
    return transform(cur, ((cos, -sin), (sin, cos)), c)


def _ellipse_arcs(a, b, n):
    """Elip nằm ngang tâm (0, 0) chia n khúc, mỗi khúc 2 cung nối tiếp tuyến (biarc)."""
    def bulge(p, d, m):
        """Cung từ p tới m, lúc đi ra khỏi p theo hướng d."""
        w = sub(m, p)
        return math.tan(math.atan2(cross(d, w), dot(d, w)) / 2)

    pts, tans = [], []
    for k in range(n):
        t = TAU * k / n
        pts.append((a * math.cos(t), b * math.sin(t)))
        tans.append(unit((-a * math.sin(t), b * math.cos(t))))
    v = []
    for k in range(n):
        p, q, d, e = pts[k], pts[(k + 1) % n], tans[k], tans[(k + 1) % n]
        w = sub(q, p)
        den = 2 * (1 - dot(d, e))
        dv = dot(w, add(d, e))
        h = (-dv + math.sqrt(dv * dv + den * dot(w, w))) / den
        m = mul(add(add(p, mul(d, h)), sub(q, mul(e, h))), 0.5)
        v.append((*p, bulge(p, d, m)))
        v.append((*m, -bulge(q, mul(e, -1), m)))
    return ("W", tuple(v), True)


def _off_ellipse(cur, a, b) -> float:
    """Chỗ nét lệch khỏi elip nhiều nhất."""
    x, y = np.array([at(p, t) for p in prims(cur) for t in (0.25, 0.5, 0.75)]).T / ((a,), (b,))
    return float((np.abs(x * x + y * y - 1) / (2 * np.hypot(x / a, y / b))).max())


def nearest(cur, p):
    """(khoảng cách, điểm gần nhất trên nét, s)."""
    best = (math.inf, None, 0.0)
    for i, pr in enumerate(prims(cur)):
        t = param(pr, p)
        for x in ((t, 0.0, 1.0) if pr[0] == "A" else (t,)):
            q = at(pr, x)
            d = dist(p, q)
            if d < best[0]:
                best = (d, q, i + x)
    return best


def _slice(ps: list, a: float, b: float) -> list:
    """Khúc a..b của chuỗi đoạn; b < a thì đi vòng qua đầu chuỗi (chuỗi kín)."""
    n = len(ps)
    if b < a - 1e-12:
        if n == 1:                                       # đường tròn: 1 cung liền qua góc 0
            return [part(ps[0], a, b + 1)]
        return _slice(ps, a, n) + _slice(ps, 0, b)
    out = []
    for i in range(int(a), n):
        t0, t1 = max(a - i, 0.0), min(b - i, 1.0)
        if t1 - t0 > 1e-9:
            out.append(part(ps[i], t0, t1))
        if b <= i + 1:
            break
    return out


def crossings(cur, others) -> list:
    """Các vị trí s trên nét mà nét khác (hoặc chính nó) cắt ngang, đã sắp."""
    ps = prims(cur)
    out = []
    n = len(ps)
    rest = [q for o in others for q in prims(o)]
    closed = is_closed(cur)
    for i, pr in enumerate(ps):
        hits = [p for q in rest for p in meet(pr, q, tol=1e-5)]
        for j, q in enumerate(ps):                                     # đa tuyến tự cắt
            if abs(i - j) > 1 and not (closed and {i, j} == {0, n - 1}):
                hits += meet(pr, q)
        out += [i + param(pr, p) for p in hits]
    out.sort()
    total = n if closed else None
    uniq = []
    for s in out:
        s = s % total if total else s
        if all(dist(_at(ps, s), _at(ps, u)) > 1e-5 for u in uniq):
            uniq.append(s)
    return sorted(uniq)


def _at(ps, s):
    i = min(int(s), len(ps) - 1)
    return at(ps[i], s - i)


def trim(cur, pick, others) -> list:
    """Bỏ khúc của nét chứa điểm pick, tới 2 chỗ cắt gần nhất. Không bị cắt ở đâu thì bỏ cả nét. Trả về các nét còn lại."""
    ps = prims(cur)
    s = nearest(cur, pick)[2]
    cuts = crossings(cur, others)
    if is_closed(cur):
        if len(cuts) < 2:
            return []
        lo = max((c for c in cuts if c <= s), default=cuts[-1])
        hi = min((c for c in cuts if c > s), default=cuts[0])
        return [c for c in [curve(_slice(ps, hi, lo))] if c]
    n = len(ps)
    cuts = [c for c in cuts if 1e-7 < c < n - 1e-7]
    lo = max((c for c in cuts if c <= s), default=None)
    hi = min((c for c in cuts if c > s), default=None)
    keep = ([] if lo is None else [_slice(ps, 0, lo)]) + ([] if hi is None else [_slice(ps, hi, n)])
    return [c for c in map(curve, keep) if c]


def _r(p):
    return (round(p[0], 3), round(p[1], 3))


def _seg(edge, p, q):
    return ("L", p, q) if edge[0] == "L" else ("A", p, edge[2], q)


def ring_points(ring) -> np.ndarray:
    """Đa giác bám 1 vòng của `loops`."""
    if ring[0][0] == "C":
        return points(("C", ring[0][1], ring[0][2]))[:-1]
    out = []
    for s in ring:
        pts = [s[1]] if s[0] == "L" else _arc_points(s)
        out += [tuple(p) for p in pts]
    return np.array(out)


def _arc_points(s):
    if dist(s[1], s[3]) < 1e-9:                      # cung trọn vòng
        return points(("C", mul(add(s[1], s[2]), 0.5), dist(s[1], s[2]) / 2))[:-1]
    a = arc3(s[1], s[2], s[3])
    pts = points(a)
    if dist(pts[0], s[1]) > dist(pts[-1], s[1]):
        pts = pts[::-1]
    return pts[:-1]


def split(cur) -> list:
    """Nét bất kỳ -> các nét đơn L / C / A để chọn và sửa từng cái như trong SolidWorks."""
    return [c for c in (curve([p]) for p in prims(cur)) if c]


def ends(cur) -> tuple:
    """2 đầu của nét; đường tròn thì không có."""
    return () if cur[0] == "C" else (at(cur, 0), at(cur, 1))


def snaps(cur) -> list:
    """[(loại, điểm)]: đầu mút, điểm giữa, tâm, điểm 1/4 của 1 nét đơn."""
    out = [("END", p) for p in ends(cur)]
    if cur[0] != "C":
        out.append(("MID", at(cur, 0.5)))
    if cur[0] != "L":
        out.append(("CEN", cur[1]))
        out += [("QUA", q) for q in (polar(cur[1], cur[2], k * math.pi / 2) for k in range(4))
                if cur[0] == "C" or dist(at(cur, param(cur, q)), q) < 1e-6]
    return out


def rectangle(p, q) -> list:
    if abs(p[0] - q[0]) < 1e-6 or abs(p[1] - q[1]) < 1e-6:
        raise SketchError("Hình chữ nhật phải có chiều dài và chiều rộng khác 0.")
    c = [P(*p), P(q[0], p[1]), P(*q), P(p[0], q[1])]
    return [("L", c[i], c[(i + 1) % 4]) for i in range(4)]


def _with_end(cur, k: int, p):
    """Nét với đầu thứ k dời tới p; cung giữ nguyên góc quét."""
    e = list(ends(cur))
    e[k] = P(*p)
    if dist(*e) < 1e-6:
        raise SketchError("Hai điểm trùng nhau.")
    return ("L", *e) if cur[0] == "L" else curve([bulge_arc(e[0], e[1], math.tan(cur[4] / 4))])


def move_vertex(curves, old, new, tol=1e-4, skip=()) -> list:
    """Dời mọi đầu nét đang nằm ở `old` tới `new`: các nét nối nhau vẫn dính nhau."""
    out = []
    for i, c in enumerate(curves):
        if i not in skip:
            for k, p in enumerate(ends(c)):
                if dist(p, old) <= tol:
                    c = _with_end(c, k, new)
        out.append(c)
    return out


def replace_curve(curves, i: int, new) -> list:
    """Thay nét i, kéo theo đầu của các nét đang nối với nó."""
    out = list(curves)
    old = out[i]
    pairs = list(zip(ends(old), ends(new)))
    out[i] = new
    for j, c in enumerate(out):
        if j == i or c[0] == "C":
            continue
        for k, p in enumerate(ends(c)):
            for a, b in pairs:
                if dist(p, a) <= 1e-4 and dist(a, b) > 1e-12:
                    c = _with_end(c, k, b)
                    break
        out[j] = c
    return out


def loops(curves, tol=JOIN) -> tuple[list, list]:
    """(các vòng kín, các chỗ hở / chia nhánh). Mỗi vòng là danh sách ('C', tâm, r) | ('L', p, q) | ('A', p, điểm giữa, q)
    nối khít tuyệt đối – đúng dạng `step._wire` cần. Cụm nét không khép kín thì không dùng, chỉ báo điểm hở."""
    out = [[("C", c[1], c[2])] for c in dict.fromkeys(c for c in curves if c[0] == "C")]
    edges, seen = [], set()
    for c in curves:
        for p in prims(c) if c[0] != "C" else ():
            if length(p) <= tol / 10:
                continue
            a, m, b = at(p, 0), at(p, 0.5), at(p, 1)
            key = (frozenset((_r(a), _r(b))), _r(m))
            if key not in seen:                                         # 2 nét vẽ chồng khít lên nhau
                seen.add(key)
                edges.append((p[0], a, m, b))
    nodes: list = []
    grid: dict = {}

    def node(p):
        gx, gy = math.floor(p[0] / tol), math.floor(p[1] / tol)
        for x in (gx - 1, gx, gx + 1):
            for y in (gy - 1, gy, gy + 1):
                for k in grid.get((x, y), ()):
                    if dist(p, nodes[k]) <= tol:
                        return k
        nodes.append(p)
        grid.setdefault((gx, gy), []).append(len(nodes) - 1)
        return len(nodes) - 1

    links = [(node(a), node(b)) for _, a, _, b in edges]
    keep = [a != b or dist(e[1], e[2]) > 2 * tol for e, (a, b) in zip(edges, links)]      # nét vụn: 2 đầu đã là 1 điểm
    edges, links = [e for e, k in zip(edges, keep) if k], [x for x, k in zip(links, keep) if k]
    at_node: dict = {}
    for e, (a, b) in enumerate(links):
        at_node.setdefault(a, []).append(e)
        at_node.setdefault(b, []).append(e)
    bad, left = [], set(range(len(edges)))
    while left:
        todo, group = [min(left)], set()                                # cụm nét dính nhau
        while todo:
            e = todo.pop()
            if e not in group:
                group.add(e)
                todo += [x for n in links[e] for x in at_node[n]]
        left -= group
        wrong = {n for e in group for n in links[e] if len(at_node[n]) != 2}
        if wrong:
            bad += [nodes[n] for n in sorted(wrong)]
            continue
        rest = set(group)
        e = min(rest)
        rest.discard(e)
        start, here = links[e]
        ring = [_seg(edges[e], nodes[start], nodes[here])]
        while here != start:
            e = next(x for x in at_node[here] if x in rest)
            rest.discard(e)
            a, b = links[e]
            there = b if a == here else a
            ring.append(_seg(edges[e], nodes[here], nodes[there]))
            here = there
        out.append(ring)
    return out, bad
