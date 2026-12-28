"""Hình học nét 2D cho môi trường thiết kế 3D: bắt điểm, cắt, kéo dài, dời song song, bo góc, nối kín… Không phụ thuộc Qt.

Nét ('curve') là tuple không đổi được, góc tính bằng radian, cung luôn ngược chiều kim đồng hồ:
  ('L', p, q) | ('C', tâm, r) | ('A', tâm, r, góc đầu, góc quét) | ('W', ((x, y, bulge), …), kín)   – W: đa tuyến như AutoCAD
Nét chiếu từ khối (`step_part.block_curves`) có thêm ('P', [điểm…]) – chỉ dùng để nhìn, bắt điểm và làm biên cắt.

Mọi phép sửa đổi nét đi qua 'chuỗi đoạn' (`prims`): danh sách L / A / C nối tiếp nhau, vị trí trên chuỗi là s = số đoạn + phần
đi được của đoạn đó (0..1). Đoạn 'A' trong chuỗi có thể có góc quét âm (đi theo chiều kim đồng hồ).
"""
from __future__ import annotations

import math

import numpy as np

EPS = 1e-9
JOIN = 0.01                    # mm – 2 đầu nét cách nhau dưới mức này coi như chạm
TAU = 2 * math.pi


class SketchError(ValueError):
    """Thao tác vẽ không làm được; nội dung hiện thẳng cho người dùng. `at`: chỗ có lỗi (nếu biết)."""

    def __init__(self, text: str, at=None):
        super().__init__(text)
        self.at = at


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


# ------------------------------------------------------------------ đoạn đơn (L / A / C)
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


def tangent(prim, t):
    """Hướng đi (vector đơn vị) tại t."""
    if prim[0] == "L":
        return unit(sub(prim[2], prim[1]))
    a = (TAU * t) if prim[0] == "C" else prim[3] + prim[4] * t
    s = 1 if prim[0] == "C" or prim[4] > 0 else -1
    return (-math.sin(a) * s, math.cos(a) * s)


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


# ------------------------------------------------------------------ nét <-> chuỗi đoạn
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


def ends(cur):
    """(đầu, cuối) của nét hở; nét kín -> None."""
    if is_closed(cur):
        return None
    ps = prims(cur)
    return (at(ps[0], 0), at(ps[-1], 1)) if ps else None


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


def about(m, c):
    """Phép biến đổi m quanh điểm c -> (m, t)."""
    (a, b), (e, d) = m
    return m, (c[0] - a * c[0] - b * c[1], c[1] - e * c[0] - d * c[1])


def rotation(a, c=(0.0, 0.0)):
    return about(((math.cos(a), -math.sin(a)), (math.sin(a), math.cos(a))), c)


def scaling(k, c=(0.0, 0.0)):
    return about(((k, 0.0), (0.0, k)), c)


def mirroring(p, q):
    a = 2 * angle(p, q)
    return about(((math.cos(a), math.sin(a)), (math.sin(a), -math.cos(a))), p)


# ------------------------------------------------------------------ dựng nét
def rectangle(p, q):
    if abs(p[0] - q[0]) < EPS or abs(p[1] - q[1]) < EPS:
        raise SketchError("Hình chữ nhật phải có chiều dài và chiều rộng khác 0.")
    return ("W", ((p[0], p[1], 0.0), (q[0], p[1], 0.0), (q[0], q[1], 0.0), (p[0], q[1], 0.0)), True)


def polygon(c, p, n: int, circumscribed=False):
    """Đa giác đều n cạnh; p: 1 đỉnh (nội tiếp) hoặc điểm giữa cạnh (ngoại tiếp)."""
    r, a = dist(c, p), angle(c, p)
    if r < EPS:
        raise SketchError("Bán kính phải lớn hơn 0.")
    if circumscribed:
        r, a = r / math.cos(math.pi / n), a + math.pi / n
    return ("W", tuple((*polar(c, r, a + TAU * k / n), 0.0) for k in range(n)), True)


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


def tangent_arc(p, d, q):
    """Đoạn từ p theo hướng d uốn tới q (cung tiếp tuyến của đa tuyến) -> bulge."""
    a = angle(p, q) - angle(d)
    a = (a + math.pi) % TAU - math.pi
    return math.tan(a / 2) if abs(abs(a) - math.pi) > 1e-6 else 1e6


def ellipse(c, major, ratio):
    """Elip thành đa tuyến gồm các cung (như AutoCAD PELLIPSE = 1), lệch dưới 0.01 mm với jig cỡ thường."""
    a, rot = math.hypot(*major), angle(major)
    b = a * ratio
    if a < EPS or b < EPS:
        raise SketchError("Bán kính phải lớn hơn 0.")
    if b > a:                                           # trục nhập vào là trục ngắn
        a, b, rot = b, a, rot + math.pi / 2
    n = 16
    pts, tans = [], []
    for k in range(n):
        t = TAU * k / n
        pts.append((a * math.cos(t), b * math.sin(t)))
        tans.append((-a * math.sin(t), b * math.cos(t)))
    v = []
    for k in range(n):                                   # mỗi khúc 2 cung nối tiếp tuyến (biarc)
        p, q, d, e = pts[k], pts[(k + 1) % n], unit(tans[k]), unit(tans[(k + 1) % n])
        w = sub(q, p)
        s = add(d, e)
        den = 2 * (1 - dot(d, e))
        dv = dot(w, s)
        h = (-dv + math.sqrt(dv * dv + den * dot(w, w))) / den
        m = mul(add(add(p, mul(d, h)), sub(q, mul(e, h))), 0.5)
        v.append((*p, tangent_arc(p, d, m)))
        v.append((*m, -tangent_arc(q, mul(e, -1), m)))
    return transform(("W", tuple(v), True), *(lambda m, _: (m, c))(*rotation(rot)))


# ------------------------------------------------------------------ bắt điểm / chọn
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


def snaps(cur, kinds, base=None):
    """[(loại, điểm)] của 1 nét. kinds: tập con của END MID CEN QUA PER TAN."""
    out = []
    v = set()
    for pr in prims(cur) if cur[0] != "P" else []:
        if "END" in kinds and pr[0] != "C":
            v.add(at(pr, 0))
            v.add(at(pr, 1))
        if "MID" in kinds and pr[0] != "C":
            out.append(("MID", at(pr, 0.5)))
        if pr[0] != "L":
            if "CEN" in kinds:
                out.append(("CEN", pr[1]))
            if "QUA" in kinds:
                for k in range(4):
                    q = polar(pr[1], pr[2], k * math.pi / 2)
                    if pr[0] == "C" or dist(at(pr, param(pr, q)), q) < 1e-6:
                        out.append(("QUA", q))
        if base is not None and "PER" in kinds:
            if pr[0] == "L":
                out.append(("PER", at(pr, param(pr, base, True))))
            elif dist(base, pr[1]) > EPS:
                out += [("PER", q) for q in meet(("L", base, pr[1]), pr, True)]
        if base is not None and "TAN" in kinds and pr[0] != "L":
            d = dist(base, pr[1])
            if d > pr[2] + 1e-6:
                a, h = angle(pr[1], base), math.acos(pr[2] / d)
                for q in (polar(pr[1], pr[2], a + h), polar(pr[1], pr[2], a - h)):
                    if pr[0] == "C" or dist(at(pr, param(pr, q)), q) < 1e-6:
                        out.append(("TAN", q))
    if cur[0] == "P" and "END" in kinds and cur[1]:
        v |= {tuple(cur[1][0]), tuple(cur[1][-1])}
    return [("END", q) for q in v] + out


def grips(cur) -> list:
    """Các điểm kéo được của nét, như chấm xanh của AutoCAD."""
    if cur[0] == "L":
        return [cur[1], cur[2], at(cur, 0.5)]
    if cur[0] == "C":
        return [cur[1]] + [polar(cur[1], cur[2], k * math.pi / 2) for k in range(4)]
    if cur[0] == "A":
        return [at(cur, 0), at(cur, 1), at(cur, 0.5)]
    return [v[:2] for v in cur[1]]


def drag_grip(cur, k: int, p):
    """Kéo điểm thứ k (theo `grips`) tới p."""
    if cur[0] == "L":
        if k == 2:
            return move(cur, sub(p, at(cur, 0.5)))
        return ("L", p, cur[2]) if k == 0 else ("L", cur[1], p)
    if cur[0] == "C":
        return ("C", p, cur[2]) if k == 0 else ("C", cur[1], max(dist(cur[1], p), 1e-6))
    if cur[0] == "A":
        g = [p if i == k else q for i, q in enumerate(grips(cur))]
        return arc3(g[0], g[2], g[1])
    return ("W", tuple((*p, v[2]) if i == k else v for i, v in enumerate(cur[1])), cur[2])


def in_box(cur, lo, hi, crossing: bool) -> bool:
    """Nét nằm trọn trong khung (window) hay chỉ cần chạm khung (crossing)."""
    pts = points(cur)
    if not len(pts):
        return False
    inside = ((pts >= lo) & (pts <= hi)).all(axis=1)
    if inside.all():
        return True
    if not crossing:
        return False
    if inside.any():
        return True
    c = [(lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1])]
    sides = [("L", c[i], c[(i + 1) % 4]) for i in range(4)]
    return any(meet(pr, s) for pr in prims(cur) for s in sides)


def stretch(cur, lo, hi, d):
    """Lệnh STRETCH: đỉnh nằm trong khung thì dời theo d."""
    inside = lambda p: lo[0] <= p[0] <= hi[0] and lo[1] <= p[1] <= hi[1]  # noqa: E731
    if cur[0] == "C":
        return move(cur, d) if inside(cur[1]) else cur
    if cur[0] == "L":
        return ("L", *(add(p, d) if inside(p) else p for p in cur[1:]))
    if cur[0] == "A":
        a, b = ends(cur)
        if inside(a) and inside(b):
            return move(cur, d)
        if not inside(a) and not inside(b):
            return cur
        b0 = math.tan(cur[4] / 4)
        w = ("W", ((*(add(a, d) if inside(a) else a), b0), (*(add(b, d) if inside(b) else b), 0.0)), False)
        return curve(prims(w)) or cur
    return ("W", tuple((*(add(v[:2], d) if inside(v[:2]) else v[:2]), v[2]) for v in cur[1]), cur[2])


# ------------------------------------------------------------------ cắt / kéo dài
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


def extend(cur, pick, others):
    """Kéo dài đầu nét gần pick nhất tới nét đầu tiên gặp phải; không gặp gì -> None."""
    if is_closed(cur):
        return None
    ps = prims(cur)
    a, b = ends(cur)
    at_end = dist(pick, b) <= dist(pick, a)
    if not at_end:
        ps = _reverse(ps)
    last = ps[-1]
    best = None
    for o in others:
        for q in prims(o):
            for p in meet(last, q, extend_a=True, tol=1e-5):
                t = _ahead(last, p)
                if t is not None and (best is None or t < best):
                    best = t
    if best is None:
        return None
    ps = ps[:-1] + [part(last, 0, best)]
    return curve(ps if at_end else _reverse(ps))


def _ahead(prim, p):
    """Vị trí t > 1 của p phía trước cuối đoạn; None nếu không ở phía trước."""
    if prim[0] == "L":
        t = param(prim, p, True)
        return t if (t - 1) * length(prim) > 1e-6 else None
    sweep = prim[4]
    turn = ((angle(prim[1], p) - prim[3]) * (1 if sweep > 0 else -1)) % TAU
    return turn / abs(sweep) if (turn - abs(sweep)) * prim[2] > 1e-6 else None


def _reverse(ps: list) -> list:
    return [("L", p[2], p[1]) if p[0] == "L" else ("A", p[1], p[2], p[3] + p[4], -p[4]) if p[0] == "A" else p
            for p in reversed(ps)]


# ------------------------------------------------------------------ dời song song (OFFSET)
def _shift(prim, d):
    """Đoạn dời sang trái (d > 0) theo chiều đi; cung bị thu hết -> None."""
    if prim[0] == "L":
        n = mul(perp(unit(sub(prim[2], prim[1]))), d)
        return ("L", add(prim[1], n), add(prim[2], n))
    ccw = prim[0] == "C" or prim[4] > 0
    r = prim[2] - d if ccw else prim[2] + d
    if r <= 1e-6:
        return None
    return ("C", prim[1], r) if prim[0] == "C" else ("A", prim[1], r, prim[3], prim[4])


def _turned(old, new) -> bool:
    return dot(tangent(old, 0.5), tangent(new, 0.5)) < 0


def offset(cur, d: float, side):
    """Nét song song cách d về phía điểm side."""
    ps, closed = prims(cur), is_closed(cur)
    if not ps:
        raise SketchError("Không dời song song được nét này.")
    _, q, s = nearest(cur, side)
    i = min(int(s), len(ps) - 1)
    t = s - i
    # tại góc của đa tuyến thì xét cả 2 cạnh: bên trái cạnh nào gần hơn
    sides = [cross(tangent(ps[i], t), sub(side, q))]
    for j, edge in ((i - 1, t < 1e-9), (i + 1, t > 1 - 1e-9)):
        if edge and (closed or 0 <= j < len(ps)):
            sides.append(cross(tangent(ps[j % len(ps)], 1.0 if j < i else 0.0), sub(side, q)))
    d = d if max(sides, key=abs) > 0 else -d
    if ps[0][0] == "C":
        got = _shift(ps[0], d)
        if got is None:
            raise SketchError("Khoảng cách lớn hơn bán kính, không dời song song vào trong được.")
        return got
    old = [p for p in ps]
    new = [_shift(p, d) for p in ps]
    while True:
        keep = [(o, w) for o, w in zip(old, new) if w is not None]
        if not keep or (closed and len(keep) < 2):
            raise SketchError("Khoảng cách quá lớn, nét dời song song bị triệt tiêu.")
        old, new = map(list, zip(*keep))
        got = _connect(new, closed)
        bad = [k for k, (o, g) in enumerate(zip(old, got)) if g is None or length(g) < 1e-6 or _turned(o, g)]
        if not bad:
            break
        if len(bad) == len(old):
            raise SketchError("Khoảng cách quá lớn, nét dời song song bị triệt tiêu.")
        worst = min(bad, key=lambda k: length(old[k]))                  # cạnh ngắn nhất mất trước
        del old[worst], new[worst]
    # chỗ hẹp hơn 2 lần khoảng cách: nét mới tự chồng lên nhau, sát nét gốc hơn khoảng cách đã cho
    if any(nearest(cur, at(p, t))[0] < abs(d) - 1e-4 for p in got for t in (0.02, 0.25, 0.5, 0.75, 0.98)):
        raise SketchError("Khoảng cách quá lớn so với chỗ hẹp nhất của nét.")
    return curve(got, closed)


def _connect(ps: list, closed: bool) -> list:
    """Nối các đoạn đã dời ở giao điểm của 2 đoạn kề nhau."""
    n = len(ps)
    start, stop = [at(p, 0) for p in ps], [at(p, 1) for p in ps]
    for i in range(n if closed else n - 1):
        j = (i + 1) % n
        if dist(stop[i], start[j]) < 1e-7:
            continue
        mid = mul(add(stop[i], start[j]), 0.5)
        hits = meet(ps[i], ps[j], True, True)
        if hits:
            stop[i] = start[j] = min(hits, key=lambda p: dist(p, mid))
        else:
            stop[i] = start[j] = mid
    out = []
    for p, a, b in zip(ps, start, stop):
        if p[0] == "L":
            out.append(("L", a, b))
            continue
        a0 = angle(p[1], a)
        sweep = ((angle(p[1], b) - a0) * (1 if p[4] > 0 else -1)) % TAU
        if sweep > abs(p[4]) + math.pi:                                 # cung bị ăn quá đầu bên kia
            out.append(None)
            continue
        out.append(("A", p[1], p[2], a0, sweep if p[4] > 0 else -sweep))
    return out


# ------------------------------------------------------------------ bo góc / vát góc
def _trim_to(cur, p, pick):
    """Nét L / A sửa đầu cho kết thúc ở p, giữ phía có điểm pick."""
    if cur[0] == "L":
        a, b = cur[1], cur[2]
        tp, tk = param(cur, p, True), param(cur, pick)
        return ("L", a, p) if tk < tp else ("L", p, b)
    t = param(cur, p)
    if param(cur, pick) < t:
        return part(cur, 0, param(cur, p, True))
    return part(cur, param(cur, p, True), 1)


def fillet(a, pa, b, pb, r: float):
    """Bo góc 2 nét (điểm bấm pa, pb = phía giữ lại) -> (nét a mới, nét b mới, cung). r = 0: chỉ kéo 2 nét gặp nhau."""
    if "W" in (a[0], b[0]) or "P" in (a[0], b[0]):
        raise SketchError("Bo góc đa tuyến: bấm 2 cạnh kề nhau của cùng 1 đa tuyến, hoặc EXPLODE trước.")
    if r < 1e-9:
        hits = meet(a, b, True, True)
        if not hits:
            raise SketchError("Hai nét song song, không gặp nhau.")
        p = min(hits, key=lambda q: dist(q, pa) + dist(q, pb))
        return (a if a[0] == "C" else _trim_to(a, p, pa)), (b if b[0] == "C" else _trim_to(b, p, pb)), None
    if a[0] == b[0] == "L" and abs(cross(unit(sub(a[2], a[1])), unit(sub(b[2], b[1])))) < 1e-9:
        raise SketchError("Hai nét song song, không bo góc được.")

    def rails(c):
        if c[0] == "L":
            n = mul(perp(unit(sub(c[2], c[1]))), r)
            return [("L", add(c[1], mul(n, k)), add(c[2], mul(n, k))) for k in (1, -1)]
        return [("C", c[1], x) for x in (c[2] + r, c[2] - r, r - c[2]) if x > 1e-9]

    def touch(c, m):
        if c[0] == "L":
            return at(c, param(c, m, True))
        d = sub(m, c[1])
        p = add(c[1], mul(unit(d), c[2]))
        return p if abs(dist(p, m) - r) < 1e-6 else add(c[1], mul(unit(d), -c[2]))

    best = None
    for x in rails(a):
        for y in rails(b):
            for m in meet(x, y, True, True):
                ta, tb = touch(a, m), touch(b, m)
                if abs(dist(ta, m) - r) > 1e-5 or abs(dist(tb, m) - r) > 1e-5 or dist(ta, tb) < 1e-7:
                    continue
                cost = dist(ta, pa) + dist(tb, pb)
                if a[0] == b[0] == "L":              # 2 đường thẳng: cung phải nằm trong góc có 2 điểm bấm
                    v = meet(a, b, True, True)[0]
                    if dot(sub(ta, v), sub(pa, v)) < 0 or dot(sub(tb, v), sub(pb, v)) < 0:
                        continue
                if best is None or cost < best[0]:
                    best = (cost, m, ta, tb)
    if best is None:
        raise SketchError("Không bo góc được với bán kính này.")
    _, m, ta, tb = best
    a0 = angle(m, ta)
    sweep = (angle(m, tb) - a0) % TAU
    arc = ("A", m, r, a0 % TAU, sweep) if sweep <= math.pi else ("A", m, r, angle(m, tb) % TAU, TAU - sweep)
    na = a if a[0] == "C" else _trim_to(a, ta, pa)
    nb = b if b[0] == "C" else _trim_to(b, tb, pb)
    if min(length(na), length(nb)) < 1e-7:
        raise SketchError("Không bo góc được với bán kính này.")
    return na, nb, arc


def chamfer(a, pa, b, pb, d1: float, d2: float):
    """Vát góc 2 đường thẳng -> (a mới, b mới, cạnh vát hoặc None)."""
    if a[0] != "L" or b[0] != "L":
        raise SketchError("Chỉ vát góc được 2 đường thẳng.")
    na, nb, _ = fillet(a, pa, b, pb, 0)
    v = meet(a, b, True, True)[0]
    far = lambda c: c[1] if dist(c[1], v) > dist(c[2], v) else c[2]  # noqa: E731
    fa, fb = far(na), far(nb)
    if d1 >= dist(fa, v) or d2 >= dist(fb, v):
        raise SketchError("Khoảng vát dài hơn cạnh.")
    p, q = add(v, mul(unit(sub(fa, v)), d1)), add(v, mul(unit(sub(fb, v)), d2))
    return ("L", fa, p), ("L", q, fb), (("L", p, q) if dist(p, q) > EPS else None)


def poly_corner(cur, i: int, j: int, make):
    """Bo / vát góc giữa 2 cạnh kề i, j của đa tuyến. make(a, pa, b, pb) -> (a, b, nét chèn)."""
    ps, closed = prims(cur), is_closed(cur)
    n = len(ps)
    if closed and {i, j} == {0, n - 1} and n > 2:
        i, j = n - 1, 0
    else:
        i, j = min(i, j), max(i, j)
        if j != i + 1:
            raise SketchError("Hai cạnh phải kề nhau trên đa tuyến.")
    a, b = ps[i], ps[j]
    if a[0] == "A" and a[4] < 0 or b[0] == "A" and b[4] < 0:                  # các hàm trên chỉ nhận cung ngược kim
        a, b = (curve([a]), curve([b]))
    na, nb, mid = make(a, at(ps[i], 0.5), b, at(ps[j], 0.5))
    s, e = at(ps[i], 0), at(ps[j], 1)
    na = _from(na, s)
    nb = _reverse([_from(nb, e)])[0]
    if na is None or nb is None:
        raise SketchError("Không bo góc được với bán kính này.")
    if dist(at(na, 0), s) > 1e-6 or dist(at(nb, 1), e) > 1e-6:
        raise SketchError("Không bo góc được với bán kính này.")
    ps[i], ps[j] = na, nb
    if mid is not None:
        ps.insert(i + 1, _from(mid, at(na, 1)))
    return curve(ps, closed)


def _from(prim, p):
    """Đoạn đổi chiều cho bắt đầu ở p."""
    return prim if dist(at(prim, 0), p) <= dist(at(prim, 1), p) else _reverse([prim])[0]


def poly_corners(cur, make):
    """Bo / vát mọi góc của đa tuyến; góc nào không làm được thì giữ nguyên. -> (nét mới, số góc làm được)."""
    done = 0
    k = 0
    while True:
        ps = prims(cur)
        n = len(ps)
        if k >= (n if is_closed(cur) else n - 1):
            return cur, done
        j = (k + 1) % n
        sharp = abs(cross(tangent(ps[k], 1), tangent(ps[j], 0))) > 1e-6
        if sharp and ps[k][0] == ps[j][0] == "L":
            try:
                new = poly_corner(cur, k, j, make)
                k += len(prims(new)) - n
                cur, done = new, done + 1
            except SketchError:
                pass
        k += 1


# ------------------------------------------------------------------ nối nét
def join(curves: list, tol=JOIN) -> list:
    """Nối các nét chạm đầu nhau thành đa tuyến (JOIN). Nét kín giữ nguyên."""
    done = [c for c in curves if is_closed(c)]
    chains = [prims(c) for c in curves if not is_closed(c)]
    while chains:
        ch = chains.pop(0)
        grew = True
        while grew and dist(at(ch[0], 0), at(ch[-1], 1)) > tol:
            grew = False
            for k, o in enumerate(chains):
                for ps in (o, _reverse(o)):
                    if dist(at(ch[-1], 1), at(ps[0], 0)) <= tol:
                        ch, grew = ch + ps, True
                    elif dist(at(ch[0], 0), at(ps[-1], 1)) <= tol:
                        ch, grew = ps + ch, True
                    if grew:
                        break
                if grew:
                    del chains[k]
                    break
        closed = len(ch) > 1 and dist(at(ch[0], 0), at(ch[-1], 1)) <= tol
        done.append(curve(ch, closed))
    return [c for c in done if c]


def loops(curves: list, tol=JOIN) -> list:
    """Các vòng kín tạo từ những nét đã chọn, mỗi vòng là danh sách ('C', tâm, r) | ('L', p, q) | ('A', p, điểm giữa, q)
    nối khít tuyệt đối – đúng dạng `step._wire` cần. Nét hở hoặc chia nhánh thì báo lỗi kèm vị trí."""
    out = [[("C", c[1], c[2])] for c in curves if c[0] == "C"]
    edges = []
    seen = set()
    for c in curves:
        if c[0] == "C":
            continue
        for p in prims(c):
            if length(p) <= tol / 10:
                continue
            a, m, b = at(p, 0), at(p, 0.5), at(p, 1)
            key = (frozenset((_r(a), _r(b))), _r(m))
            if key not in seen:                                         # 2 nét vẽ chồng khít lên nhau
                seen.add(key)
                edges.append((p[0], a, m, b))
    nodes: list = []

    def node(p):
        for k, q in enumerate(nodes):
            if dist(p, q) <= tol:
                return k
        nodes.append(p)
        return len(nodes) - 1

    links = [(node(a), node(b)) for _, a, _, b in edges]
    at_node: dict = {}
    for e, (a, b) in enumerate(links):
        at_node.setdefault(a, []).append(e)
        at_node.setdefault(b, []).append(e)
    for k, es in at_node.items():
        if len(es) != 2:
            x, y = nodes[k]
            raise SketchError(f"Biên dạng chưa kín ở ({x:.2f}, {y:.2f})." if len(es) == 1 else
                              f"Các nét chia nhánh ở ({x:.2f}, {y:.2f}), hãy TRIM bớt.", nodes[k])
    left = set(range(len(edges)))
    while left:
        e = left.pop()
        ring = []
        start, here = links[e]
        ring.append(_seg(edges[e], nodes[start], nodes[here]))
        while here != start:
            e = next(x for x in at_node[here] if x in left)
            left.discard(e)
            a, b = links[e]
            there = b if a == here else a
            ring.append(_seg(edges[e], nodes[here], nodes[there]))
            here = there
        out.append(ring)
    return out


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
