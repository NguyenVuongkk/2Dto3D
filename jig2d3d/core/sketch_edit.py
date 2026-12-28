"""Phép sửa nét của sketch: offset, bo / vát góc, kéo dài, mirror, nhân bản, slot, đa giác… Không phụ thuộc Qt.

Nét vào và ra đều là nét đơn L / C / A như `sketch_geo`, cung luôn ngược chiều kim đồng hồ với góc quét dương. Góc người dùng nhập
tính bằng độ. Không làm được thì ném SketchError, nội dung hiện thẳng cho người dùng."""
from __future__ import annotations

import math

import numpy as np

from . import sketch_geo as sk
from .sketch_geo import TAU, SketchError, add, cross, dist, dot, mul, perp, sub, unit

TOL = 1e-4                      # 2 đầu nét gần hơn mức này là nối nhau


def _positive(v, text="Kích thước phải lớn hơn 0."):
    if not (math.isfinite(v) and v > 1e-6):
        raise SketchError(text)


def _count(n):
    if n != int(n) or n < 1:
        raise SketchError("Số lượng phải là số nguyên từ 1 trở lên.")
    return int(n)


def _ccw(p):
    """Đoạn có thể đi ngược chiều -> nét chuẩn (cung có góc quét dương)."""
    if p[0] != "A":
        return p
    c, r, a, s = p[1:]
    return ("A", c, r, (a if s > 0 else a + s) % TAU, abs(s))


def _reverse(p):
    if p[0] == "L":
        return ("L", p[2], p[1])
    return ("A", p[1], p[2], p[3] + p[4], -p[4])


def _heading(p, t):
    """Hướng đi (đơn vị) của đoạn tại t."""
    if p[0] == "L":
        return unit(sub(p[2], p[1]))
    a = p[3] + p[4] * t
    return (-math.sin(a), math.cos(a)) if p[4] > 0 else (math.sin(a), -math.cos(a))


def _line(cur):
    """Nét 'L' hoặc cặp điểm -> 2 điểm."""
    a, b = cur[1:3] if cur[0] == "L" else cur
    if dist(a, b) < 1e-9:
        raise SketchError("Hai điểm trùng nhau.")
    return a, b


def _spin(deg):
    """Ma trận quay; bội số của 90° thì đúng tuyệt đối."""
    k = deg / 90
    if abs(k - round(k)) < 1e-12:
        c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[round(k) % 4]
    else:
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return (c, -s), (s, c)


def _about(m, p):
    """Phần tịnh tiến để phép m giữ nguyên điểm p."""
    return p[0] - m[0][0] * p[0] - m[0][1] * p[1], p[1] - m[1][0] * p[0] - m[1][1] * p[1]


# ------------------------------------------------------------------ offset
def _chains(curves, ids) -> list:
    """Các nét đã chọn nối thành chuỗi có chiều: [(các đoạn, kín?)]."""
    out, ends, nodes = [], {}, []

    def node(p):
        for k, q in enumerate(nodes):
            if abs(p[0] - q[0]) <= TOL and abs(p[1] - q[1]) <= TOL and dist(p, q) <= TOL:
                return k
        nodes.append(p)
        return len(nodes) - 1

    links = {}
    for i in dict.fromkeys(ids):
        c = curves[i]
        if c[0] == "C":
            out.append(([c], True))
        elif c[0] == "A" and c[4] > TAU - 1e-9:
            out.append(([("C", c[1], c[2])], True))
        else:
            links[i] = tuple(node(p) for p in sk.ends(c))
            for k in links[i]:
                ends.setdefault(k, []).append(i)
    if any(len(v) > 2 for v in ends.values()):
        k = next(k for k, v in ends.items() if len(v) > 2)
        raise SketchError("Các nét đã chọn chia nhánh, hãy chọn 1 đường liên tục.", nodes[k])
    left = dict(links)
    for start in [*(k for k, v in ends.items() if len(v) == 1), *ends]:         # chuỗi hở đi từ đầu tự do trước
        i = next((i for i in ends[start] if i in left), None)
        if i is None:
            continue
        chain, here = [], start
        while i is not None:
            a, b = left.pop(i)
            chain.append(curves[i] if a == here else _reverse(curves[i]))
            here = b if a == here else a
            i = next((j for j in ends[here] if j in left), None)
        out.append((chain, here == start))
    return out


def _side(chain, closed, d, p) -> float:
    """Khoảng dời sang trái chiều đi của chuỗi (âm = sang phải). Không có p: d dương là ra ngoài (chuỗi hở: sang trái)."""
    if closed:
        area = _area(chain)
        out = -1.0 if area > 0 else 1.0
        if p is None:
            return d * out
        return abs(d) * (-out if _inside(chain, p) else out)
    if p is None:
        return d
    best = min(chain, key=lambda c: sk.nearest(c, p)[0])
    t = sk.param(best, p)
    return abs(d) * (1.0 if cross(_heading(best, t), sub(p, sk.at(best, t))) >= 0 else -1.0)


def _area(chain) -> float:
    s = 0.0
    for c in chain:
        p, q = sk.at(c, 0), sk.at(c, 1)
        s += cross(p, q) / 2
        if c[0] == "A":
            s += c[2] ** 2 * (c[4] - math.sin(c[4])) / 2
    return s


def _inside(chain, p) -> bool:
    from shapely.geometry import Point, Polygon
    pts = [tuple(q) for c in chain for q in sk.points(c)[:-1]]
    return Polygon(pts).buffer(0).contains(Point(p))


def _shift(c, d):
    """Đoạn dời sang trái d; cung bị thu hết bán kính thì None."""
    if c[0] == "L":
        n = mul(perp(_heading(c, 0)), d)
        return ("L", add(c[1], n), add(c[2], n))
    r = c[2] - d if c[4] > 0 else c[2] + d
    return ("A", c[1], r, c[3], c[4]) if r > 1e-7 else None


def _reach(c, k, p):
    """Đoạn kéo dài / rút ngắn sao cho đầu k (0 / 1) ở p."""
    if c[0] == "L":
        return ("L", p, c[2]) if k == 0 else ("L", c[1], p)
    a, way = sk.angle(c[1], p), 1 if c[4] > 0 else -1
    if k:
        turn = (a - c[3]) * way % TAU
        return ("A", c[1], c[2], c[3], way * (turn or TAU))
    end = c[3] + c[4]
    turn = (end - a) * way % TAU
    return ("A", c[1], c[2], end - way * (turn or TAU), way * (turn or TAU))


def _span(c):
    """Khung bao (rộng tay) của 1 đoạn."""
    if c[0] == "L":
        return min(c[1][0], c[2][0]), min(c[1][1], c[2][1]), max(c[1][0], c[2][0]), max(c[1][1], c[2][1])
    return c[1][0] - c[2], c[1][1] - c[2], c[1][0] + c[2], c[1][1] + c[2]


class _Near:
    """Khoảng cách từ nhiều điểm tới 1 chuỗi nét, tính 1 lượt."""

    def __init__(self, chain):
        lines = [(*c[1], *c[2]) for c in chain if c[0] == "L"]
        arcs = [(*c[1], c[2], *_ccw(c)[3:]) for c in chain if c[0] != "L"]
        self.l, self.a = np.array(lines, float).reshape(-1, 4), np.array(arcs, float).reshape(-1, 5)

    def __call__(self, pts) -> np.ndarray:
        p = np.asarray(pts, float)[:, None, :]
        best = np.full(len(pts), np.inf)
        if len(self.l):
            a, d = self.l[:, :2], self.l[:, 2:] - self.l[:, :2]
            t = np.clip(((p - a) * d).sum(-1) / np.maximum((d * d).sum(-1), 1e-18), 0, 1)
            best = np.minimum(best, np.linalg.norm(p - a - d * t[..., None], axis=-1).min(axis=1))
        if len(self.a):
            c, r, a0, s = self.a[:, :2], self.a[:, 2], self.a[:, 3], self.a[:, 4]
            w = p - c
            turn = (np.arctan2(w[..., 1], w[..., 0]) - a0) % TAU
            on = np.abs(np.linalg.norm(w, axis=-1) - r)
            tips = [np.linalg.norm(p - (c + r[:, None] * np.column_stack((np.cos(x), np.sin(x)))), axis=-1) for x in (a0, a0 + s)]
            best = np.minimum(best, np.where(turn <= s, on, np.minimum(*tips)).min(axis=1))
        return best


def _offset_chain(chain, closed, d) -> list:
    if chain[0][0] == "C":
        r = chain[0][2] - d
        return [("C", chain[0][1], r)] if r > 1e-6 else []
    raw = [_shift(c, d) for c in chain]
    n = len(chain)
    caps = []
    for i in range(n if closed else n - 1):                   # góc lồi hở ra: kéo dài 2 nét tới chỗ gặp nhau
        j = (i + 1) % n
        a, b = raw[i], raw[j]
        if a is None or b is None or cross(_heading(chain[i], 1), _heading(chain[j], 0)) * d > -1e-7 * abs(d):
            continue
        corner, p, q = sk.at(chain[i], 1), sk.at(a, 1), sk.at(b, 0)
        hits = [x for x in sk.meet(a, b, True, True) if dist(x, corner) <= 10 * abs(d)
                and dot(sub(x, corner), sub(mul(add(p, q), 0.5), corner)) > 0]
        if hits:
            x = min(hits, key=lambda x: dist(x, corner))
            raw[i], raw[j] = _reach(a, 1, x), _reach(raw[j] if j != i else b, 0, x)
        else:                                                  # góc quá nhọn: lượn quanh góc
            a0, a1 = sk.angle(corner, p), sk.angle(corner, q)
            turn = (a1 - a0 + math.pi) % TAU - math.pi
            caps.append(("A", corner, abs(d), a0, turn))
    raw = [c for c in (*raw, *caps) if c is not None and sk.length(c) > 1e-7]
    boxes = np.array([_span(c) for c in raw]).reshape(-1, 4)
    near = _Near(chain)
    pieces, probes = [], []
    for i, c in enumerate(raw):                                # cắt ở mọi chỗ gặp nhau, bỏ khúc lấn vào gần nét gốc hơn d
        x0, y0, x1, y1 = boxes[i]
        close = (boxes[:, 0] <= x1 + TOL) & (boxes[:, 2] >= x0 - TOL) & (boxes[:, 1] <= y1 + TOL) & (boxes[:, 3] >= y0 - TOL)
        size = sk.length(c)
        cuts = {0.0, 1.0}
        for j in np.flatnonzero(close).tolist():
            if j != i:
                hits = sk.meet(c, raw[j], tol=1e-7)
                hits += [x for x in sk.ends(raw[j]) if dist(sk.at(c, sk.param(c, x)), x) < 1e-7]      # 2 khúc nằm chồng lên nhau
                cuts |= {t for t in (sk.param(c, x) for x in hits) if 1e-7 < t * size < size - 1e-7}
        cuts = sorted(cuts)
        for s, t in zip(cuts, cuts[1:]):
            if (t - s) * size > 1e-7:
                pieces.append((i, s, t))
                probes += [sk.at(c, s + (t - s) * k) for k in (0.02, 0.5, 0.98)]
    if not pieces:
        return []
    good = (near(probes).reshape(-1, 3) >= abs(d) - 1e-6 * max(1.0, abs(d))).all(axis=1)
    out, last, seen = [], None, set()
    for n, ((i, s, t), ok) in enumerate(zip(pieces, good)):
        spot = (raw[i][0], *(round(v, 5) for v in probes[3 * n + 1]))
        if not ok or spot in seen:
            last = None
            continue
        seen.add(spot)
        if last and last[0] == i and last[2] == s:
            out.pop()
            s = last[1]
        last = (i, s, t)
        c = raw[i]
        out.append(_ccw(c if (s, t) == (0.0, 1.0) else sk.part(c, s, t)))
    return out


def offset(curves, ids, d, side_point=None, both=False) -> list:
    """Các nét song song cách d. side_point: phía cần dời; không có thì d dương là ra ngoài vòng kín (nét hở: bên trái chiều đi)."""
    if not math.isfinite(d) or abs(d) < 1e-6:
        raise SketchError("Kích thước phải lớn hơn 0.")
    out = []
    for chain, closed in _chains(curves, ids):
        s = _side(chain, closed, d, side_point)
        if chain[0][0] == "C" and side_point is not None:
            s = abs(d) if dist(side_point, chain[0][1]) < chain[0][2] else -abs(d)
        elif chain[0][0] == "C":
            s = -d
        got = [x for k in ((s, -s) if both else (s,)) for x in _offset_chain(chain, closed, k)]
        out += got
    if not out:
        raise SketchError("Khoảng offset quá lớn, không còn nét nào.")
    return out


# ------------------------------------------------------------------ bo / vát góc, kéo dài, chia
def _corner(curves, p) -> tuple:
    """2 nét gặp nhau ở góc gần p nhất: ((nét, đầu nào), (nét, đầu nào), góc)."""
    ends = [(dist(q, p), i, k, q) for i, c in enumerate(curves) for k, q in enumerate(sk.ends(c))]
    for _, i, k, q in sorted(ends):
        here = [(j, n) for _, j, n, x in ends if dist(x, q) <= TOL]
        if len(here) == 2 and here[0][0] != here[1][0]:
            return here[0], here[1], q
        if len(here) > 2:
            raise SketchError("Chỗ này có nhiều hơn 2 nét gặp nhau.", q)
    raise SketchError("Hãy chọn góc giữa 2 nét nối nhau.")


def _trimmed(curves, changes, extra) -> tuple:
    """Bộ nét sau khi rút ngắn 2 nét ở góc và thêm nét nối; nét bị rút hết thì bỏ."""
    out = [changes.get(i, c) for i, c in enumerate(curves)]
    return (*(c for i, c in enumerate(out) if i not in changes or sk.length(c) > 1e-6), extra)


def fillet_corner(curves, p, r) -> tuple:
    """Bo góc gần p với bán kính r; cung bo thêm ở cuối danh sách."""
    _positive(r, "Bán kính phải lớn hơn 0.")
    (i, ki), (j, kj), corner = _corner(curves, p)
    # đi tới góc theo nét a, đi tiếp theo nét b
    a = curves[i] if ki else _reverse(curves[i])
    b = curves[j] if kj == 0 else _reverse(curves[j])
    turn = cross(_heading(a, 1), _heading(b, 0))
    if abs(turn) < 1e-6 and dot(_heading(a, 1), _heading(b, 0)) > 0:
        raise SketchError("Hai nét ở đây đã nối trơn, không cần bo.")

    def tracks(c):
        """Quỹ tích tâm cung bo tiếp xúc với nét c."""
        if c[0] == "L":
            n = mul(perp(_heading(c, 0)), r)
            return [("L", add(c[1], n), add(c[2], n)), ("L", sub(c[1], n), sub(c[2], n))]
        return [("C", c[1], x) for x in (c[2] + r, abs(c[2] - r)) if x > 1e-9]

    def touch(c, m):
        """Vị trí t trên nét c mà cung bo tâm m chạm vào."""
        if c[0] == "L":
            return sk.param(c, m, True)
        if dist(c[1], m) < 1e-9:
            return math.nan
        side = 1 if dist(c[1], m) > c[2] or c[2] >= r else -1
        return sk.param(c, sk.polar(c[1], c[2], sk.angle(c[1], m) + (0 if side > 0 else math.pi)), True)

    best = None
    for u in tracks(a):
        for v in tracks(b):
            for m in sk.meet(u, v, True, True):
                s, t = touch(a, m), touch(b, m)
                if not (-1e-9 <= s < 1 - 1e-9 and 1e-9 < t <= 1 + 1e-9):
                    continue
                s, t = max(s, 0.0), min(t, 1.0)
                x, y = sk.at(a, s), sk.at(b, t)
                w = cross(sub(x, m), _heading(a, s))
                way = 1 if w > 0 else -1
                smooth = [abs(dist(x, m) - r) < 1e-6, abs(dist(y, m) - r) < 1e-6,
                          dot(mul(perp(sub(x, m)), way / r), _heading(a, s)) > 1 - 1e-9,
                          dot(mul(perp(sub(y, m)), way / r), _heading(b, t)) > 1 - 1e-9]
                if all(smooth):
                    a0 = sk.angle(m, x)
                    sweep = (sk.angle(m, y) - a0) * way % TAU
                    if best is None or dist(m, corner) < best[0]:
                        best = dist(m, corner), s, t, ("A", m, float(r), a0, way * sweep)
    if best is None:
        raise SketchError("Bán kính quá lớn so với 2 nét ở góc này.", corner)
    _, s, t, arc = best
    return _trimmed(curves, {i: _cut(curves[i], a, s, 0), j: _cut(curves[j], b, t, 1)}, _ccw(arc))


def _cut(cur, way, t, tail):
    """Nét gốc cur sau khi giữ khúc 0..t (hoặc t..1 nếu tail) của `way` (cur hoặc cur đảo chiều); giữ chiều cũ của nét."""
    c = sk.part(way, t, 1) if tail else sk.part(way, 0, t)
    if cur[0] == "L":
        return c if dot(sub(c[2], c[1]), sub(cur[2], cur[1])) >= 0 else _reverse(c)
    return _ccw(c)


def chamfer_corner(curves, p, d) -> tuple:
    """Vát góc giữa 2 đường thẳng: cắt mỗi đường một khoảng d (hoặc d = (khoảng trên nét đầu, khoảng trên nét sau))."""
    d1, d2 = d if isinstance(d, (tuple, list)) else (d, d)
    _positive(d1)
    _positive(d2)
    (i, ki), (j, kj), corner = _corner(curves, p)
    if curves[i][0] != "L" or curves[j][0] != "L":
        raise SketchError("Chỉ vát được góc giữa 2 đường thẳng.", corner)
    a = curves[i] if ki else _reverse(curves[i])
    b = curves[j] if kj == 0 else _reverse(curves[j])
    if abs(cross(_heading(a, 1), _heading(b, 0))) < 1e-6:
        raise SketchError("Hai đường ở đây thẳng hàng, không có góc để vát.", corner)
    s, t = 1 - d1 / sk.length(a), d2 / sk.length(b)
    if s < -1e-9 or t > 1 + 1e-9:
        raise SketchError("Cạnh vát quá lớn so với 2 đường ở góc này.", corner)
    s, t = max(s, 0.0), min(t, 1.0)
    return _trimmed(curves, {i: _cut(curves[i], a, s, 0), j: _cut(curves[j], b, t, 1)}, ("L", sk.at(a, s), sk.at(b, t)))


def extend(curves, i, pick):
    """Nét i kéo dài ở đầu gần pick tới nét khác gần nhất phía trước."""
    c = curves[i]
    if c[0] == "C":
        raise SketchError("Đường tròn không kéo dài được.")
    ends = sk.ends(c)
    k = 1 if dist(pick, ends[1]) <= dist(pick, ends[0]) else 0
    rest = [q for j, q in enumerate(curves) if j != i]
    size = sk.length(c)
    best = None
    for q in rest:
        for x in sk.meet(c, q, True):
            if c[0] == "L":
                t = sk.param(c, x, True)
                ahead = (t - 1 if k else -t) * size
            else:
                a = sk.angle(c[1], x)
                ahead = ((a - c[3] - c[4]) if k else (c[3] - a)) % TAU * c[2]
                if ahead > (TAU - c[4]) * c[2] - 1e-6:          # đã vòng hết phần hở
                    continue
            if ahead > 1e-6 and (best is None or ahead < best[0]):
                best = ahead, x
    if best is None:
        raise SketchError("Phía trước không có nét nào để kéo dài tới.")
    return _ccw(_reach(c, k, best[1]))


# ------------------------------------------------------------------ mirror, nhân bản, dời
def _same(a, b, tol=1e-7) -> bool:
    if a[0] != b[0]:
        return False
    if a[0] == "C":
        return dist(a[1], b[1]) < tol and abs(a[2] - b[2]) < tol
    (p, q), (s, t) = sk.ends(a), sk.ends(b)
    return dist(sk.at(a, 0.5), sk.at(b, 0.5)) < tol and min(max(dist(p, s), dist(q, t)), max(dist(p, t), dist(q, s))) < tol


def mirror(curves, ids, line) -> list:
    """Ảnh đối xứng qua đường `line` (nét 'L' hoặc cặp điểm). Nét vốn đã đối xứng qua chính nó thì không chép thêm."""
    a, b = _line(line)
    ux, uy = unit(sub(b, a))
    m = ((ux * ux - uy * uy, 2 * ux * uy), (2 * ux * uy, uy * uy - ux * ux))
    t = _about(m, a)
    out = []
    for i in dict.fromkeys(ids):
        c = sk.transform(curves[i], m, t)
        if not _same(c, curves[i]):
            out.append(c)
    return out


def linear_copy(curves, ids, step, n, step2=None, m=1) -> list:
    """Các bản sao theo hàng (n) và cột (m), kể cả bản gốc trong số lượng; chỉ trả về bản sao."""
    n, m = _count(n), _count(m)
    if (n > 1 and math.hypot(*step) < 1e-9) or (m > 1 and (step2 is None or math.hypot(*step2) < 1e-9)):
        raise SketchError("Khoảng cách phải khác 0.")
    step2 = step2 or (0.0, 0.0)
    return [sk.move(curves[k], (step[0] * i + step2[0] * j, step[1] * i + step2[1] * j))
            for j in range(m) for i in range(n) if i or j for k in dict.fromkeys(ids)]


def circular_copy(curves, ids, centre, n, total=360.0) -> list:
    """n phần (kể cả bản gốc) rải trong góc total (độ, âm = theo chiều kim đồng hồ); đủ vòng thì chia đều."""
    n = _count(n)
    if n > 1 and (abs(total) < 1e-9 or abs(total) > 360 + 1e-9):
        raise SketchError("Góc phải khác 0 và không quá 360°.")
    step = 0.0 if n == 1 else total / (n if abs(abs(total) - 360) < 1e-9 else n - 1)
    out = []
    for i in range(1, n):
        m = _spin(step * i)
        out += [sk.transform(curves[k], m, _about(m, centre)) for k in dict.fromkeys(ids)]
    return out


def transform_ids(curves, ids, move=(0.0, 0.0), rotate=0.0, about=(0.0, 0.0), scale=1.0) -> tuple:
    """Dời / xoay (độ) / phóng các nét ids quanh điểm about."""
    _positive(scale, "Tỉ lệ phải lớn hơn 0.")
    m = tuple(tuple(v * scale for v in row) for row in _spin(rotate))
    t = add(_about(m, about), move)
    ids = set(ids)
    return tuple(sk.transform(c, m, t) if i in ids else c for i, c in enumerate(curves))


# ------------------------------------------------------------------ hình dựng sẵn
def slot(a, b, r) -> list:
    """Rãnh thẳng: a, b là tâm 2 đầu tròn."""
    _positive(r, "Bán kính phải lớn hơn 0.")
    a, b = sk.P(*a), sk.P(*b)
    if dist(a, b) < 1e-6:
        raise SketchError("Hai điểm trùng nhau.")
    n = mul(perp(unit(sub(b, a))), float(r))
    w = sk.angle(n)
    return [("L", sub(a, n), sub(b, n)), ("A", b, float(r), (w - math.pi) % TAU, math.pi), ("L", add(b, n), add(a, n)),
            ("A", a, float(r), w % TAU, math.pi)]


def _turn(c, a, p, cw):
    """(góc đầu, góc quét) từ a tới hướng p; cw None: đi đường ngắn."""
    if dist(c, a) < 1e-6 or dist(c, p) < 1e-6:
        raise SketchError("Bán kính phải lớn hơn 0.")
    a0, a1 = sk.angle(c, a), sk.angle(c, p)
    turn = (a1 - a0) % TAU
    if min(turn, TAU - turn) < 1e-9:
        raise SketchError("Góc quét phải khác 0.")
    if cw is None:
        cw = turn > math.pi + 1e-9
    return (a1 % TAU, TAU - turn) if cw else (a0 % TAU, turn)


def arc_slot(c, a, b, r, cw=None) -> list:
    """Rãnh cong: đường tâm là cung tâm c từ a tới hướng của b. cw: đi thuận chiều kim đồng hồ; None = đường ngắn hơn."""
    _positive(r, "Bán kính phải lớn hơn 0.")
    c, r, size = sk.P(*c), float(r), dist(c, a)
    a0, sweep = _turn(c, a, b, cw)
    if size - r < 1e-6:
        raise SketchError("Bề rộng rãnh quá lớn so với bán kính cong.")
    p, q = sk.polar(c, size, a0), sk.polar(c, size, a0 + sweep)
    if 2 * r > 2 * size * math.sin(min(TAU - sweep, math.pi) / 2) - 1e-6 and sweep > math.pi:
        raise SketchError("Hai đầu rãnh chồng lên nhau.")
    return [("A", c, size + r, a0, sweep), ("A", q, r, (a0 + sweep) % TAU, math.pi), ("A", c, size - r, a0, sweep),
            ("A", p, r, (a0 + math.pi) % TAU, math.pi)]


def polygon(c, p, n) -> list:
    """Đa giác đều n cạnh tâm c, 1 đỉnh ở p."""
    if n != int(n) or not 3 <= n <= 100:
        raise SketchError("Số cạnh phải từ 3 tới 100.")
    r = dist(c, p)
    _positive(r, "Bán kính phải lớn hơn 0.")
    a = sk.angle(c, p)
    pts = [sk.P(*p), *(sk.polar(c, r, a + TAU * k / n) for k in range(1, int(n)))]
    return [("L", pts[k - 1], pts[k]) for k in range(1, len(pts))] + [("L", pts[-1], pts[0])]


def rect_center(c, p) -> list:
    """Hình chữ nhật tâm c, 1 góc ở p."""
    return sk.rectangle((2 * c[0] - p[0], 2 * c[1] - p[1]), p)


def rect3(a, b, p) -> list:
    """Hình chữ nhật nghiêng: cạnh a-b, cạnh đối đi qua p."""
    a, b = sk.P(*a), sk.P(*b)
    n = perp(unit(sub(b, a)))
    h = dot(sub(p, a), n)
    if abs(h) < 1e-6 or dist(a, b) < 1e-6:
        raise SketchError("Hình chữ nhật phải có chiều dài và chiều rộng khác 0.")
    c, d = add(b, mul(n, h)), add(a, mul(n, h))
    return [("L", a, b), ("L", b, c), ("L", c, d), ("L", d, a)]


def tangent_arc(curves, start, p):
    """Cung từ đầu nét `start` tới p, tiếp tuyến với nét đang có ở đó (nét vẽ sau cùng được ưu tiên). p nằm thẳng phía trước thì
    trả về đường thẳng."""
    for c in reversed(curves):
        for k, q in enumerate(sk.ends(c)):
            if dist(q, start) <= TOL:
                d = _heading(c, k) if k else mul(_heading(c, 0), -1)
                w = sub(p, q)
                if math.hypot(*w) < 1e-6:
                    raise SketchError("Hai điểm trùng nhau.")
                side = cross(d, w)
                if abs(side) < 1e-9 * math.hypot(*w):
                    if dot(d, w) > 0:
                        return ("L", q, sk.P(*p))
                    raise SketchError("Không có cung tiếp tuyến đi tới điểm này.")
                r = dot(w, w) / (2 * side)                     # dương: rẽ trái
                m = add(q, mul(perp(d), r))
                a0, a1 = sk.angle(m, q), sk.angle(m, p)
                return ("A", m, abs(r), a0 % TAU, (a1 - a0) % TAU) if r > 0 else ("A", m, abs(r), a1 % TAU, (a0 - a1) % TAU)
    raise SketchError("Hãy bắt đầu từ đầu 1 nét có sẵn.")


def arc_center(c, a, p, cw=None):
    """Cung tâm c bắt đầu ở a, kết thúc theo hướng p. cw: thuận chiều kim đồng hồ; None = đường ngắn hơn."""
    a0, sweep = _turn(c, a, p, cw)
    return ("A", sk.P(*c), dist(c, a), a0, sweep)
