"""Nét song song của đa tuyến cho lệnh offset ở Thiết kế 2D.

Vùng ở bên trái nét gốc và cách nó hơn d, bỏ thêm phần mà các góc nhọn kéo dài lấn vào, có đường bao chính là nét offset. Mọi
nét dời được cắt ở mọi chỗ gặp nhau; khúc nào có đúng bên trái thuộc vùng, bên phải không thuộc thì là đường bao. Khe rộng
vừa bằng 2d có 2 mép dời trùng nhau: cả 2 bên đều không thuộc vùng nên tự mất."""
from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

from .. import sketch_edit as se
from .. import sketch_geo as sk
from ..sketch_geo import TAU, SketchError, cross, dist, dot, mul, perp, sub

SAME = 1e-5                     # mm – 2 đầu nét vừa tính ra gần hơn mức này là nối nhau
TOUCH = 1e-6                    # mm – khúc ngắn hơn mức này bỏ qua
# mm – (thử 2 bên khúc cách chừng này, 2 đầu khúc gần hơn mức này là 1 điểm); không ra vòng kín thì thử mức sau. Các mức cuối
# dành cho cung bị xuất thành đoạn thẳng vụn có bán kính vừa bằng d: cả chùm nét dời co lại quanh 1 điểm
LEVELS = ((1e-5, SAME), (1e-6, SAME), (1e-5, 1e-4), (1e-5, 1e-3), (1e-4, 1e-4), (1e-4, 1e-3), (1e-3, 1e-3))
SHARP = 10                      # góc kéo nhọn xa quá chừng này lần d thì lượn tròn
BLOCK = 200_000                 # số cặp điểm × đoạn tính 1 lượt


class _Wedge(NamedTuple):
    """Phần góc nhọn lấn thêm: góc c, mũi nhọn x, 2 đoạn gốc a (tới góc) và b (rời góc)."""
    c: tuple
    x: tuple
    a: tuple
    b: tuple


class _Edge(NamedTuple):
    """Khúc s..t của nét dời thứ i, nối đầu m với đầu n."""
    m: int
    n: int
    i: int
    s: float
    t: float
    cur: tuple


def parallel(ps: list, closed: bool, d: float) -> list[tuple[list, bool]]:
    """Các đường cách chuỗi đoạn `ps` khoảng d > 0 về bên trái chiều đi -> [(chuỗi đoạn, kín)], góc nhọn như AutoCAD; không
    còn gì thì rỗng. Không tính được chắc chắn thì ném SketchError, không trả kết quả thiếu."""
    o = sk.at(ps[0], 0)
    ps = [sk.move(p, mul(o, -1)) for p in ps]               # tính quanh gốc 0: toạ độ cỡ 1e6 làm mất số lẻ
    side = _left_side(ps) if closed else None
    curves, wedges = _shifted(ps, closed, d)
    kept = len(curves)
    if side is None:                                        # nét dời có thể lọt sang phía bên kia: cắt cả ở đường bao phía đó
        curves = curves + [se._shift(p, -d) for p in ps] + [("C", sk.at(p, k), d) for p in ps for k in (0, 1)]
    pieces = _split(curves, kept)
    for probe, same in LEVELS:
        edges = _edges(_border(pieces, ps, side, d, wedges, probe), closed, same, 4 * math.sqrt(probe * d))
        runs = _trace(edges, closed) if edges is not None else None
        if runs is not None:
            runs = [(_merged(run, loop, len(ps)), loop) for run, loop in runs]
            if not any(_crosses_itself(c) for c, _ in runs):
                return [([sk.move(p, o) for p in c], loop) for c, loop in runs]
    raise SketchError("Không tính được nét offset ở khoảng này, hãy thử khoảng khác một chút.")


# ---------------------------------------------------------------- nét dời

def _shifted(ps: list, closed: bool, d: float) -> tuple[list, list[_Wedge]]:
    """(các nét dời, các góc nhọn). Nét dời thứ i < len(ps) là của đoạn i, đoạn mất hẳn thì None; sau đó là các góc lượn."""
    moved = [se._shift(p, d) for p in ps]
    moved = [m if m and (m[0] == "L" or m[2] > TOUCH) else None for m in moved]
    caps, wedges = [], []
    for i in range(len(ps) if closed else len(ps) - 1):
        j = (i + 1) % len(ps)
        a, b, c = ps[i], ps[j], sk.at(ps[i], 1)
        ha, hb = se._heading(a, 1), se._heading(b, 0)
        turn = math.atan2(cross(ha, hb), dot(ha, hb))
        open_ = turn < -1e-9 or abs(turn) > math.pi - 1e-9          # nét dời hở ra ở góc này
        x = _tip(moved[i], moved[j], c, ha, hb, d) if open_ and moved[i] and moved[j] else None
        if x:
            moved[i], moved[j] = se._reach(moved[i], 1, x), se._reach(moved[j], 0, x)
            wedges.append(_Wedge(c, x, a, b))
        elif open_ or not (moved[i] and moved[j]):                  # lượn quanh góc; vòng bắt đầu ở phía chắc chắn không dùng
            caps.append(("A", c, d, sk.angle(mul(perp(ha), -1)), -TAU))
    return moved + caps, wedges


def _tip(a: tuple, b: tuple, c: tuple, ha: tuple, hb: tuple, d: float) -> tuple | None:
    """Mũi nhọn: chỗ 2 nét dời kéo dài gặp nhau phía trước góc c; quá xa thì None."""
    hits = [x for x in sk.meet(a, b, True, True)
            if dist(x, c) <= SHARP * d and dot(sub(x, c), ha) > -TOUCH and dot(sub(x, c), hb) < TOUCH]
    return min(hits, key=lambda x: dist(x, c), default=None)


def _split(curves: list, kept: int) -> list[tuple[int, float, float, tuple]]:
    """Cắt các nét ở mọi chỗ gặp nhau -> [(nét thứ mấy, từ, tới, khúc đó)] của `kept` nét đầu; các nét sau chỉ dùng để cắt."""
    at = [i for i, c in enumerate(curves) if c and sk.length(c) > TOUCH]
    spans = np.array([se._span(curves[i]) for i in at]).reshape(-1, 4) + (-TOUCH, -TOUCH, TOUCH, TOUCH)
    cuts = {i: {0.0, 1.0} for i in at}
    for n, i in enumerate(at):
        x0, y0, x1, y1 = spans[n]
        rest = spans[n + 1:]
        for k in np.flatnonzero((rest[:, 0] <= x1) & (rest[:, 2] >= x0) & (rest[:, 1] <= y1) & (rest[:, 3] >= y0)).tolist():
            j = at[n + 1 + k]
            p, q = curves[i], curves[j]
            hits = sk.meet(p, q, tol=TOUCH)
            for one, two in ((p, q), (q, p)):               # 2 nét nằm chồng lên nhau: cắt ở đầu của nhau
                hits += [x for x in sk.ends(one) if dist(sk.at(two, sk.param(two, x)), x) < TOUCH]
            for m, c in ((i, p), (j, q)):
                cuts[m].update(sk.param(c, x) for x in hits)
    out = []
    for i in at:
        if i < kept:
            size, last = sk.length(curves[i]), 0.0
            for t in sorted(cuts[i]):
                if (t - last) * size > TOUCH and ((1 - t) * size > TOUCH or t == 1.0):
                    out.append((i, last, t))
                    last = t
    return [(i, s, t, sk.part(curves[i], s, t)) for i, s, t in out]


# ---------------------------------------------------------------- khúc nào là đường bao

def _border(pieces: list, ps: list, side: bool | None, d: float, wedges: list, probe: float) -> list:
    if not pieces:
        return []
    mid = np.array([sk.at(c, 0.5) for *_, c in pieces])
    left = np.array([perp(se._heading(c, 0.5)) for *_, c in pieces]) * probe
    good = _in_region(mid + left, ps, d, wedges, side) & ~_in_region(mid - left, ps, d, wedges, side)
    return [p for p, ok in zip(pieces, good) if ok]


def _in_region(pts: np.ndarray, ps: list, d: float, wedges: list, side: bool | None) -> np.ndarray:
    near = se._Near(ps)
    step = max(1, BLOCK // len(ps))
    ok = np.concatenate([near(pts[k:k + step]) for k in range(0, len(pts), step)]) > d
    for w in wedges:
        v = pts - w.c
        ahead = (v @ se._heading(w.a, 1) > 0) & (v @ se._heading(w.b, 0) < 0) & (np.hypot(*v.T) <= dist(w.x, w.c) + SAME)
        ok &= ~(ahead & (_off_left(w.a, pts) < d) & (_off_left(w.b, pts) < d))
    if side is not None:
        ok &= np.concatenate([_inside(ps, pts[k:k + step]) for k in range(0, len(pts), step)]) == side
    return ok


def _off_left(p: tuple, pts: np.ndarray) -> np.ndarray:
    """Khoảng cách có dấu sang bên trái đường mang đoạn p."""
    v = pts - p[1]
    if p[0] == "L":
        return v @ perp(se._heading(p, 0))
    return (p[2] - np.hypot(*v.T)) * (1 if p[4] > 0 else -1)


def _inside(ps: list, pts: np.ndarray) -> np.ndarray:
    """Điểm nằm trong vòng kín: tổng góc quét nhìn từ điểm đó."""
    a, b = (np.array([sk.at(p, k) for p in ps]) for k in (0, 1))
    u, v = a - pts[:, None], b - pts[:, None]
    turn = np.arctan2(u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0], (u * v).sum(-1))
    arcs = [k for k, p in enumerate(ps) if p[0] != "L"]
    if arcs:                                                # điểm nằm giữa cung và dây cung: góc quét theo cung hơn 1 vòng
        c, r = np.array([ps[k][1] for k in arcs]), np.array([ps[k][2] for k in arcs])
        way = np.sign([ps[k][4] for k in arcs])
        e, w = b[arcs] - a[arcs], -u[:, arcs]
        beyond = (e[:, 0] * w[..., 1] - e[:, 1] * w[..., 0]) * way < 0
        turn[:, arcs] += TAU * way * (beyond & (np.linalg.norm(pts[:, None] - c, axis=-1) < r))
    return np.round(turn.sum(axis=1) / TAU) % 2 == 1


def _left_side(ps: list) -> bool | None:
    """Bên trái nét gốc là bên trong (True) hay bên ngoài; nét gốc tự cắt thì chỗ này chỗ kia: None."""
    mid = np.array([sk.at(p, 0.5) for p in ps])
    left = np.array([perp(se._heading(p, 0.5)) for p in ps]) * SAME
    got = _inside(ps, mid + left)
    return bool(got[0]) if (got == got[0]).all() else None


# ---------------------------------------------------------------- nối các khúc

def _edges(pieces: list, closed: bool, same: float, spare: float) -> list[_Edge] | None:
    """Các khúc đường bao, đã bỏ khúc trùng nhau và khúc thừa cụt đầu. Khúc cụt đầu mà dài hơn `spare` là vòng bị đứt chứ không
    phải phần thừa: None."""
    nodes, grid, edges = [], {}, []

    def node(p):
        x, y = math.floor(p[0] / same), math.floor(p[1] / same)
        for k in (k for i in (x - 1, x, x + 1) for j in (y - 1, y, y + 1) for k in grid.get((i, j), ())):
            if dist(p, nodes[k]) <= same:
                return k
        nodes.append(p)
        grid.setdefault((x, y), []).append(len(nodes) - 1)
        return len(nodes) - 1

    seen = {}
    for i, s, t, c in pieces:
        e = _Edge(node(sk.at(c, 0)), node(sk.at(c, 1)), i, s, t, c)
        twins = seen.setdefault((e.m, e.n), [])
        q = sk.at(c, 0.5)
        if (e.m == e.n and sk.length(c) < 4 * same) or any(dist(q, x) < same for x in twins):
            continue
        twins.append(q)
        edges.append(e)
    at: dict[int, set] = {}
    for e in edges:
        at.setdefault(e.m, set()).add(e)
        at.setdefault(e.n, set()).add(e)
    # 2 nét dời gần thẳng hàng chồng quá nhau một chút, phần thừa lệch ít tới mức không phân biệt được: bỏ từ khúc ngắn nhất
    for e in sorted(edges, key=lambda e: sk.length(e.cur)):
        for k, far in ((e.m, e.n), (e.n, e.m)):
            while e and len(at[k]) == 1 and (closed or len(at[far]) > 2):
                if sk.length(e.cur) > spare:
                    if closed:
                        return None
                    break
                at[k].discard(e)
                at[far].discard(e)
                e = next(iter(at[far])) if closed and len(at[far]) == 1 else None
                if e:
                    k, far = far, e.m if e.n == far else e.n
            if not e:
                break
    return [e for e in edges if e in at[e.m]]


def _trace(edges: list[_Edge], closed: bool) -> list[tuple[list[_Edge], bool]] | None:
    """Đi theo các khúc, gặp lại 1 điểm đã qua thì tách ra thành 1 vòng. Nét gốc kín mà có chỗ không khép được: None."""
    outs, free = {}, {}
    for e in edges:
        outs.setdefault(e.m, []).append(e)
        free[e.m] = free.get(e.m, 0) + 1
        free[e.n] = free.get(e.n, 0) - 1
    if closed and any(free.values()):
        return None
    runs = []
    for start in [*(k for k, v in free.items() if v > 0), *outs]:
        while outs.get(start):
            path, here = [], start
            while outs.get(here):
                # nhiều lối: rẽ trái nhiều nhất, tức là ở lại đúng phần vùng đang đi quanh
                e = max(outs[here], key=lambda e: _turn(path[-1].cur, e.cur) if path else 0)
                outs[here].remove(e)
                path.append(e)
                here = e.n
                k = next((k for k, x in enumerate(path) if x.m == here), None)
                if k is not None:
                    runs.append((path[k:], True))
                    del path[k:]
            if path:
                runs.append((path, False))
    return runs


def _turn(a: tuple, b: tuple) -> float:
    u, v = se._heading(a, 1), se._heading(b, 0)
    return math.atan2(cross(u, v), dot(u, v))


def _merged(run: list[_Edge], loop: bool, n: int) -> list:
    """Nối lại các khúc liền nhau của cùng 1 nét, và 2 cạnh thẳng hàng vốn cách nhau bởi khe đã mất."""
    out = []
    for e in run:
        if out and (new := _joined(out[-1], e, n)):
            out[-1] = new
        else:
            out.append(e)
    if loop and len(out) > 2 and (new := _joined(out[-1], out[0], n)):
        out = [new, *out[1:-1]]
    return [e.cur for e in out]


def _joined(a: _Edge, b: _Edge, n: int) -> _Edge | None:
    if a.i == b.i and a.t == b.s:
        turn = a.cur[4] + b.cur[4] if a.cur[0] == "A" else 0
        cur = ("A", *a.cur[1:4], turn) if turn else ("L", a.cur[1], b.cur[2])
        return _Edge(a.m, b.n, a.i, a.s, b.t, cur)
    near = a.i < n and b.i < n and (a.i - b.i) % n in (1, n - 1)            # 2 cạnh kề nhau thẳng hàng: đỉnh có sẵn, giữ
    if a.cur[0] == b.cur[0] == "L" and not near and abs(_turn(a.cur, b.cur)) < 1e-7:
        return _Edge(a.m, b.n, a.i, a.s, math.nan, ("L", a.cur[1], b.cur[2]))
    return None


def _crosses_itself(chain: list) -> bool:
    """Soát lại lần cuối: 2 đoạn cắt ngang nhau ở chỗ không phải đầu mút."""
    spans = np.array([se._span(p) for p in chain])
    for i, p in enumerate(chain):
        x0, y0, x1, y1 = spans[i]
        rest = spans[i + 1:]
        for k in np.flatnonzero((rest[:, 0] <= x1) & (rest[:, 2] >= x0) & (rest[:, 1] <= y1) & (rest[:, 3] >= y0)).tolist():
            q = chain[i + 1 + k]
            tips = [*sk.ends(p), *sk.ends(q)]
            for x in sk.meet(p, q, tol=0):                  # 2 nét nối trơn: điểm gặp tính ra có thể xê dịch dọc nét
                across = abs(cross(se._heading(p, sk.param(p, x)), se._heading(q, sk.param(q, x)))) > 1e-3
                if across and min(dist(x, t) for t in tips) > 2 * SAME:
                    return True
    return False
