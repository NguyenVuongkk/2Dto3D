"""Đổi elip / spline trong bản vẽ thành chuỗi cung tròn tiếp tuyến nhau.

STEP chỉ ghi được mặt trụ / mặt côn thật từ cung tròn; để elip, spline ở dạng đường gãy thì mỗi đoạn thẳng nhỏ thành 1 mặt
phẳng, file STEP đầy vệt dọc. Mỗi khúc cong được thay bằng 2 cung nối trơn, chia đôi đến khi lệch không quá `TOL`.
"""
from __future__ import annotations

import math

import numpy as np

TOL = 0.003             # mm – cung thay thế lệch đường cong gốc nhiều nhất chừng này
MAX_DEPTH = 9           # chia đôi tối đa chừng này lần
MAX_TURN = 2.0          # rad – 1 khúc không đổi hướng nhiều hơn thế
FLAT = 1e-9


def curve_segs(e) -> list | None:
    """Đoạn ('L', p0, p1) / ('A', p0, pmid, p1) của ELLIPSE / SPLINE; None nếu là đối tượng khác hoặc không đổi được."""
    t = e.dxftype()
    try:
        if t == "ELLIPSE":
            at, knots = _ellipse(e)
        elif t == "SPLINE":
            at, knots = _spline(e)
        else:
            return None
        out: list = []
        for a, b in zip(knots, knots[1:]):
            if not _fit(at, a, b, 0, out):
                return None
    except Exception:            # dữ liệu đường cong hỏng: để nguyên đường gãy như cũ
        return None
    if not out:
        return None
    if math.dist(out[0][1], out[-1][-1]) < 1e-6:          # nét kín: 2 đầu trùng hẳn, lệch 1e-15 mm cũng bị coi là tự cắt
        out[-1] = (*out[-1][:-1], out[0][1])
    return out


def _ellipse(e):
    c = e.construction_tool()
    m, n, o = c.major_axis, c.minor_axis, c.center
    a0 = c.start_param
    span = (c.end_param - a0) % math.tau or math.tau

    def at(t, _side):
        s, k = math.sin(t), math.cos(t)
        return (o.x + k * m.x + s * n.x, o.y + k * m.y + s * n.y), (k * n.x - s * m.x, k * n.y - s * m.y)
    return at, [a0, a0 + span]


def _spline(e):
    c = e.construction_tool()
    # ranh giới giữa các khúc: đường cong có thể gãy góc ở đó nên hướng 2 bên lấy riêng
    # spline kín kiểu tuần hoàn: đường cong chỉ có thật giữa 2 nút này, ezdxf chạy lố ra ngoài nên tưởng là nét hở
    lo, hi = c.knots()[c.order - 1], c.knots()[-c.order]
    knots = sorted({round(float(k), 12) for k in c.knots() if lo <= k <= hi})
    knots = [k for i, k in enumerate(knots) if i == 0 or k - knots[i - 1] > 1e-9 * (hi - lo)]

    def at(t, side):
        p = c.point(min(max(t, lo), hi))
        d = c.derivative(min(max(t + side * 1e-7 * (hi - lo), lo), hi), 1)[1]
        return (p.x, p.y), (d.x, d.y)
    return at, knots


def _fit(at, t0: float, t1: float, depth: int, out: list) -> bool:
    (p0, d0), (p1, d1) = at(t0, 1), at(t1, -1)
    if math.dist(p0, p1) < 1e-7:
        if math.dist(p0, at((t0 + t1) / 2, 0)[0]) < 1e-7:
            return True                                     # khúc dài 0
    else:
        inner = [at(t0 + (t1 - t0) * k / 16, 0)[0] for k in range(1, 16)]
        segs = _biarc(p0, d0, p1, d1)
        if segs and max(_off(q, segs) for q in inner) < TOL:
            out.extend(segs)
            return True
    if depth >= MAX_DEPTH:
        return False
    m = (t0 + t1) / 2
    return _fit(at, t0, m, depth + 1, out) and _fit(at, m, t1, depth + 1, out)


def _biarc(p0, d0, p1, d1) -> list | None:
    """2 cung nối trơn đi từ p0 (hướng d0) tới p1 (hướng d1)."""
    l0, l1 = math.hypot(*d0), math.hypot(*d1)
    if l0 < 1e-12 or l1 < 1e-12:
        return None
    a, b = (d0[0] / l0, d0[1] / l0), (d1[0] / l1, d1[1] / l1)
    vx, vy = p1[0] - p0[0], p1[1] - p0[1]
    chord = math.hypot(vx, vy)
    turn = abs(math.atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1]))
    if max(abs(a[0] * vy - a[1] * vx), abs(b[0] * vy - b[1] * vx)) < 1e-6 * max(chord, 1.0) and turn < 0.1:
        return [("L", p0, p1)]
    if turn > MAX_TURN:
        return None
    # |v - d(a + b)| = 2d  ->  2(1 - a·b)d² + 2 v·(a + b) d - v·v = 0
    q = 2 * (1 - (a[0] * b[0] + a[1] * b[1]))
    h = vx * (a[0] + b[0]) + vy * (a[1] + b[1])
    disc = h * h + q * chord * chord
    den = h + math.sqrt(disc)
    if den <= FLAT:
        return None
    d = chord * chord / den
    j = ((p0[0] + p1[0] + d * (a[0] - b[0])) / 2, (p0[1] + p1[1] + d * (a[1] - b[1])) / 2)
    return [*_arc(p0, a, j), *_arc(j, None, p1, b)]


def _arc(p, start, q, end=None) -> list:
    """Cung từ p tới q, biết hướng ở đầu (`start`) hoặc ở cuối (`end`)."""
    vx, vy = q[0] - p[0], q[1] - p[1]
    chord = math.hypot(vx, vy)
    if chord < 1e-7:
        return []
    u = start or end
    half = math.atan2(u[0] * vy - u[1] * vx, u[0] * vx + u[1] * vy)      # góc từ tiếp tuyến tới dây cung
    if end is not None:
        half = -half
    bow = chord / 2 * math.tan(half / 2)
    if abs(bow) < 1e-5:
        return [("L", p, q)]
    return [("A", p, ((p[0] + q[0]) / 2 + vy / chord * bow, (p[1] + q[1]) / 2 - vx / chord * bow), q)]


def _circle(s):
    from .step_surfaces import _circumcenter
    c = _circumcenter(*s[1:4])
    return None if c is None else (c, math.dist(c, s[1]))


def _off(q, segs) -> float:
    """Khoảng cách từ q tới đoạn gần nhất (điểm nằm giữa 2 đầu khúc nên chỉ cần xét đường mang)."""
    best = math.inf
    for s in segs:
        if s[0] == "L":
            (x0, y0), (x1, y1) = s[1], s[2]
            best = min(best, abs((x1 - x0) * (q[1] - y0) - (y1 - y0) * (q[0] - x0)) / math.dist(s[1], s[2]))
        else:
            c = _circle(s)
            if c:
                best = min(best, abs(math.dist(q, c[0]) - c[1]))
    return best


def segs_points(segs, sag: float) -> np.ndarray:
    """Đường gãy của chuỗi đoạn, sai số dây cung không quá `sag`: điểm nằm đúng trên các cung."""
    pts = [segs[0][1]]
    for s in segs:
        c = _circle(s) if s[0] == "A" else None
        if c:
            (cx, cy), r = c
            a0 = math.atan2(s[1][1] - cy, s[1][0] - cx)
            am = math.atan2(s[2][1] - cy, s[2][0] - cx)
            half = (am - a0 + math.pi) % math.tau - math.pi
            n = max(1, math.ceil(abs(2 * half) / (2 * math.acos(max(0.0, 1 - min(sag / r, 1.0))))))
            pts += [(cx + r * math.cos(a0 + 2 * half * k / n), cy + r * math.sin(a0 + 2 * half * k / n)) for k in range(1, n)]
        pts.append(s[-1])
    return np.array(pts, float)
