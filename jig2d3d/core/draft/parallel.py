"""Nét song song của đa tuyến cho lệnh offset ở Thiết kế 2D.

Vùng ở bên trái nét gốc và cách nó hơn d, bỏ thêm phần mà các góc nhọn kéo dài lấn vào, có đường bao chính là nét offset. Mọi
nét dời được cắt ở mọi chỗ gặp nhau; khúc nào có đúng bên trái thuộc vùng, bên phải không thuộc thì là đường bao. Khe rộng
vừa bằng 2d có 2 mép dời trùng nhau: cả 2 bên đều không thuộc vùng nên tự mất."""
from __future__ import annotations

import math
from collections import Counter
from typing import NamedTuple

import numpy as np

from .. import sketch_edit as se
from .. import sketch_geo as sk
from ..sketch_geo import TAU, SketchError, add, cross, dist, dot, mul, perp, sub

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


def parallel(ps: list, closed: bool, d: float, p: tuple) -> list[tuple[list, bool]]:
    """Các đường cách chuỗi đoạn `ps` khoảng d > 0 về bên trái chiều đi -> [(chuỗi đoạn, kín)], góc nhọn như AutoCAD; không
    còn gì thì rỗng. Nét kín tự cắt hoặc đè lên chính nó thì không có bên trái: offset các vòng bao quanh phía có điểm bấm p.
    Không tính được chắc chắn thì ném SketchError, không trả kết quả thiếu."""
    o = sk.at(ps[0], 0)
    ps, p = [sk.move(c, mul(o, -1)) for c in ps], sub(p, o)      # tính quanh gốc 0: toạ độ cỡ 1e6 làm mất số lẻ
    spot = _self_hit(ps) if closed else None
    runs = None if spot else _offset([ps], closed, d)
    if closed and runs is None:
        loops = _faces(ps, p)
        runs = [] if loops == [] else _offset(loops, True, d) if loops else None
    if spot and runs is None:
        raise SketchError("Biên dạng này tự cắt hoặc đè lên chính nó, không offset được.", add(spot, o))
    if runs is None:
        raise SketchError("Không tính được nét offset ở khoảng này, hãy thử khoảng khác một chút.")
    return [([sk.move(c, o) for c in run], loop) for run, loop in runs]


def _offset(loops: list[list], closed: bool, d: float) -> list[tuple[list, bool]] | None:
    """Nét offset về bên trái của các chuỗi cùng bao quanh 1 vùng; không khép được vòng thì None."""
    ps = [c for loop in loops for c in loop]
    joints, k = [], 0                                       # (đoạn trước, đoạn sau) ở từng góc
    for loop in loops:
        n = len(loop)
        joints += [(k + i, k + (i + 1) % n) for i in range(n)]
        k += n
    side = _left_side(ps) if closed else None
    curves, wedges = _shifted(ps, joints if closed else joints[:-1], d)
    kept = len(curves)
    if side is None:                                        # nét dời có thể lọt sang phía bên kia: cắt cả ở đường bao phía đó
        curves = curves + [se._shift(p, -d) for p in ps] + [("C", sk.at(p, k), d) for p in ps for k in (0, 1)]
    pieces = _split(curves, kept)
    for probe, same in LEVELS:
        edges = _edges(_border(pieces, ps, side, d, wedges, probe), closed, same, 4 * math.sqrt(probe * d))
        runs = _trace(edges, closed) if edges is not None else None
        if runs is not None:
            runs = [(_merged(run, loop, {*joints}), loop) for run, loop in runs]
            if not any(_crosses_itself(c) for c, _ in runs):
                return runs
    return None


# ---------------------------------------------------------------- nét gốc tự cắt, tự đè

class _Side(NamedTuple):
    """Khúc thứ e của nét gốc, đi xuôi (way 0) hoặc ngược (1)."""
    e: int
    way: int


def _self_hit(ps: list) -> tuple | None:
    """1 chỗ nét kín cắt, chạm hoặc đè lên chính nó; không có thì None."""
    n, spans = len(ps), np.array([se._span(p) for p in ps]) + (-SAME, -SAME, SAME, SAME)
    run = np.concatenate(([0.0], np.cumsum([sk.length(p) for p in ps])))
    for i, p in enumerate(ps):
        x0, y0, x1, y1 = spans[i]
        rest = spans[i + 1:]
        for j in np.flatnonzero((rest[:, 0] <= x1) & (rest[:, 2] >= x0) & (rest[:, 1] <= y1) & (rest[:, 3] >= y0)).tolist():
            j += i + 1
            q = ps[j]
            tips = []                                       # 2 đoạn kề nhau (hoặc cách nhau 1 đoạn vụn) chung đầu là bình thường
            if run[j] - run[i + 1] < 2 * SAME:
                tips.append(sk.at(p, 1))
            if run[i] + run[n] - run[j + 1] < 2 * SAME:
                tips.append(sk.at(p, 0))
            hits = [x for one, two in ((p, q), (q, p)) for x in sk.ends(one) if dist(sk.at(two, sk.param(two, x)), x) < SAME]
            for x in sk.meet(p, q, tol=0):                  # 2 nét nối trơn: điểm gặp tính ra có thể xê dịch dọc nét
                across = abs(cross(se._heading(p, sk.param(p, x)), se._heading(q, sk.param(q, x)))) > 1e-3
                if across or not tips:
                    hits.append(x)
            for x in hits:
                if all(dist(x, t) > 2 * SAME for t in tips):
                    return x
    return None


def _faces(ps: list, p: tuple) -> list[list] | None:
    """Các vòng bao quanh phía có điểm p, vùng nằm bên trái. p ở trong 1 ô: ô đó; p ở ngoài: đường bao ngoài cùng và các ô rỗng
    (cửa sổ) bên trong. Khúc đè lên nhau tính 1 lần; khúc có cùng 1 ô ở 2 bên (đoạn thừa, cầu nối) thì bỏ. Không gỡ được: None."""
    pieces = _split(ps, len(ps), SAME)
    for same in (SAME, 1e-4, 1e-3):
        edges, busy = _graph(pieces, same)
        faces = _walk(edges, same)
        if len({k for e in edges for k in e[:2]}) - len(edges) + len(faces) == 2:       # Euler: hình phẳng, liền 1 khối
            break
    else:
        return None
    face_of = {h: k for k, face in enumerate(faces) for h in face}
    chains = [[_cur(edges, h) for h in face] for face in faces]
    outer = min(range(len(faces)), key=lambda k: se._area(chains[k]))
    picked = next((k for k, c in enumerate(chains) if k != outer and _winding(c, np.array([p]))[0]), outer)
    real = [e if face_of[_Side(i, 0)] != face_of[_Side(i, 1)] else None for i, e in enumerate(edges)]
    block = _blocks(real)
    edge_blocks = {block[real[h.e].m] for h in faces[outer] if real[h.e]}
    wanted = {picked}
    if picked == outer:
        for k, face in enumerate(faces):
            sides = [h for h in face if real[h.e]]
            if not sides:
                continue
            c = _cur(edges, max(sides, key=lambda h: sk.length(edges[h.e].cur)))
            inner = np.add(sk.at(c, 0.5), mul(perp(se._heading(c, 0.5)), SAME))
            turns = _winding(ps, inner[None])[0]
            apart = not any(block[real[h.e].m] in edge_blocks for h in sides)           # nối với bên ngoài chỉ bằng cầu
            if turns == 0 or apart and turns % 2 == 0:
                wanted.add(k)
    return [_tidy(edges, loop, busy) for loop in _walk(real, same) if face_of[loop[0]] in wanted]


def _graph(pieces: list, same: float) -> tuple[list[_Edge], set[int]]:
    """(các khúc nối những điểm khác nhau, khúc đè lên nhau chỉ giữ 1; những điểm nét gốc đi qua hơn 1 lần)."""
    node, out, seen, ends = _nodes(same), [], {}, []
    for i, s, t, c in pieces:
        m, n, q = node(sk.at(c, 0)), node(sk.at(c, 1)), sk.at(c, 0.5)
        if m == n and sk.length(c) < 4 * same:
            continue
        ends += m, n
        twins = seen.setdefault(frozenset((m, n)), [])
        if not any(dist(q, x) < same for x in twins):
            twins.append(q)
            out.append(_Edge(m, n, i, s, t, c))
    return out, {k for k, n in Counter(ends).items() if n > 2}


def _cur(edges: list, h: _Side) -> tuple:
    return se._reverse(edges[h.e].cur) if h.way else edges[h.e].cur


def _walk(edges: list, same: float) -> list[list[_Side]]:
    """Đi vòng quanh từng ô, ô nằm bên trái: tới mỗi điểm thì rẽ vào khúc kế tiếp theo chiều kim đồng hồ tính từ khúc vừa đi."""
    outs: dict[int, list[_Side]] = {}
    for k, e in enumerate(edges):
        if e:
            outs.setdefault(e.m, []).append(_Side(k, 0))
            outs.setdefault(e.n, []).append(_Side(k, 1))
    after = {}
    for sides in outs.values():
        far = min(sk.length(edges[h.e].cur) for h in sides) / 3             # nhìn cách điểm 1 quãng để phân biệt 2 nét tiếp xúc
        far = max(min(far, 0.01), same)

        def angle(h):
            c = _cur(edges, h)
            return sk.angle(sk.at(c, 0), sk.at(c, min(far / sk.length(c), 0.5)))

        sides = sorted(sides, key=angle)
        for k, h in enumerate(sides):
            after[_Side(h.e, 1 - h.way)] = sides[k - 1]
    out = []
    while after:
        h = next(iter(after))
        face = []
        while h in after:
            face.append(h)
            h = after.pop(h)
        out.append(face)
    return out


def _blocks(edges: list) -> dict[int, int]:
    """Điểm -> số hiệu cụm khúc dính liền chứa nó."""
    out: dict[int, int] = {}
    for e in filter(None, edges):
        a, b = out.setdefault(e.m, e.m), out.setdefault(e.n, e.n)
        if a != b:
            out.update({k: a for k, v in out.items() if v == b})
    return out


def _tidy(edges: list, loop: list[_Side], busy: set) -> list:
    """Vòng đã gỡ -> chuỗi đoạn; 2 khúc cùng đường gặp nhau ở chỗ cắt thì nhập lại."""
    out = []
    for h in loop:
        e, c = edges[h.e], _cur(edges, h)
        start, end = (e.n, e.m) if h.way else (e.m, e.n)
        out.append((start, end, c))
    k = 0
    while len(out) > 1 and k < len(out):
        (a, m, c), (_, b, q) = out[k - 1], out[k]
        new = _same_line(c, q) if m in busy else None
        if new:
            out[k - 1] = a, b, new
            del out[k]
            k = max(k - 1, 0)
        else:
            k += 1
    return [c for *_, c in out]


def _same_line(a: tuple, b: tuple) -> tuple | None:
    if a[0] != b[0] or abs(_turn(a, b)) > 1e-6:
        return None
    if a[0] == "L":
        return "L", a[1], b[2]
    if dist(a[1], b[1]) > SAME or abs(a[2] - b[2]) > SAME or a[4] * b[4] < 0:
        return None
    return "A", *a[1:4], a[4] + b[4]


# ---------------------------------------------------------------- nét dời

def _shifted(ps: list, joints: list, d: float) -> tuple[list, list[_Wedge]]:
    """(các nét dời, các góc nhọn). Nét dời thứ i < len(ps) là của đoạn i, đoạn mất hẳn thì None; sau đó là các góc lượn."""
    moved = [se._shift(p, d) for p in ps]
    moved = [m if m and (m[0] == "L" or m[2] > TOUCH) else None for m in moved]
    caps, wedges = [], []
    for i, j in joints:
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


def _split(curves: list, kept: int, near: float = TOUCH) -> list[tuple[int, float, float, tuple]]:
    """Cắt các nét ở mọi chỗ gặp nhau -> [(nét thứ mấy, từ, tới, khúc đó)] của `kept` nét đầu; các nét sau chỉ dùng để cắt."""
    at = [i for i, c in enumerate(curves) if c and sk.length(c) > TOUCH]
    spans = np.array([se._span(curves[i]) for i in at]).reshape(-1, 4) + (-near, -near, near, near)
    cuts = {i: {0.0, 1.0} for i in at}
    for n, i in enumerate(at):
        x0, y0, x1, y1 = spans[n]
        rest = spans[n + 1:]
        for k in np.flatnonzero((rest[:, 0] <= x1) & (rest[:, 2] >= x0) & (rest[:, 1] <= y1) & (rest[:, 3] >= y0)).tolist():
            j = at[n + 1 + k]
            p, q = curves[i], curves[j]
            hits = sk.meet(p, q, tol=near)
            for one, two in ((p, q), (q, p)):               # 2 nét nằm chồng lên nhau: cắt ở đầu của nhau
                hits += [x for x in sk.ends(one) if dist(sk.at(two, sk.param(two, x)), x) < near]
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
    return _winding(ps, pts) % 2 == 1


def _winding(ps: list, pts: np.ndarray) -> np.ndarray:
    """Các vòng kín quấn quanh từng điểm mấy vòng: tổng góc quét nhìn từ điểm đó."""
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
    return np.round(turn.sum(axis=1) / TAU).astype(int)


def _left_side(ps: list) -> bool | None:
    """Bên trái nét gốc là bên trong (True) hay bên ngoài; nét gốc tự cắt thì chỗ này chỗ kia: None."""
    mid = np.array([sk.at(p, 0.5) for p in ps])
    left = np.array([perp(se._heading(p, 0.5)) for p in ps]) * SAME
    got = _inside(ps, mid + left)
    return bool(got[0]) if (got == got[0]).all() else None


# ---------------------------------------------------------------- nối các khúc

def _nodes(same: float):
    """Hàm đổi toạ độ thành số thứ tự điểm; gần nhau không quá `same` là cùng 1 điểm."""
    nodes, grid = [], {}

    def node(p):
        x, y = math.floor(p[0] / same), math.floor(p[1] / same)
        for k in (k for i in (x - 1, x, x + 1) for j in (y - 1, y, y + 1) for k in grid.get((i, j), ())):
            if dist(p, nodes[k]) <= same:
                return k
        nodes.append(p)
        grid.setdefault((x, y), []).append(len(nodes) - 1)
        return len(nodes) - 1

    return node


def _edges(pieces: list, closed: bool, same: float, spare: float) -> list[_Edge] | None:
    """Các khúc đường bao, đã bỏ khúc trùng nhau và khúc thừa cụt đầu. Khúc cụt đầu mà dài hơn `spare` là vòng bị đứt chứ không
    phải phần thừa: None."""
    node, edges, seen = _nodes(same), [], {}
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


def _merged(run: list[_Edge], loop: bool, joints: set) -> list:
    """Nối lại các khúc liền nhau của cùng 1 nét, và 2 cạnh thẳng hàng vốn cách nhau bởi khe đã mất."""
    out = []
    for e in run:
        if out and (new := _joined(out[-1], e, joints)):
            out[-1] = new
        else:
            out.append(e)
    if loop and len(out) > 2 and (new := _joined(out[-1], out[0], joints)):
        out = [new, *out[1:-1]]
    return [e.cur for e in out]


def _joined(a: _Edge, b: _Edge, joints: set) -> _Edge | None:
    if a.i == b.i and a.t == b.s:
        turn = a.cur[4] + b.cur[4] if a.cur[0] == "A" else 0
        cur = ("A", *a.cur[1:4], turn) if turn else ("L", a.cur[1], b.cur[2])
        return _Edge(a.m, b.n, a.i, a.s, b.t, cur)
    near = (a.i, b.i) in joints or (b.i, a.i) in joints     # 2 cạnh kề nhau thẳng hàng: đỉnh có sẵn, giữ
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
