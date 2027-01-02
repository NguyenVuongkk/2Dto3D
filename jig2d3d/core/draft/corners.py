"""Trim, extend, bo góc và chamfer của Thiết kế 2D. Gọi trong `draft.step`; không làm được thì ném SketchError.

Nét được trim, extend, bo, chamfer phải là LINE, CIRCLE, ARC hoặc đa tuyến 2D; nét dùng để cắt thì loại nào có đường cũng
được, kể cả nét trong block."""
from __future__ import annotations

import logging
import math
from copy import deepcopy
from typing import NamedTuple

import numpy as np
from ezdxf.entities import DXFEntity, Insert
from ezdxf.explode import virtual_block_reference_entities

from .. import sketch_edit as se
from .. import sketch_geo as sk
from ..sketch_geo import TAU, SketchError, add, cross, dist, dot, mul, perp, sub, unit
from . import shapes as sh
from .document import Draft
from .space import Space

LOG = logging.getLogger("jig2d3d")
TOUCH = 1e-5                    # mm – chỗ cắt cách đầu nét dưới mức này coi như ở ngay đầu nét
TINY = 1e-7                     # mm – nét ngắn hơn mức này coi như không còn
FINE = 0.0005                   # mm – ellipse, spline dùng làm nét cắt được thay bằng đường gấp khúc lệch tối đa chừng này
FAR = 1e6                       # mm – extend tìm xa tới đây khi không có Space
GRID, MAX_BOXES = 40, 64        # tìm nét gần 1 đường: chia đường thành khúc dài bằng 1/GRID bản vẽ, không quá MAX_BOXES khúc
TOO_BIG = "Bán kính quá lớn so với 2 nét ở góc này."


# ---------------------------------------------------------------- đọc, ghi nét

def curve_or_fail(e: DXFEntity) -> tuple:
    """Như `shapes.curve_of`, cung trọn vòng thành đường tròn; nét không tính được thì báo lỗi."""
    cur = sh.curve_of(e)
    if cur is None:
        raise SketchError(f"Lệnh này không dùng được cho nét loại {e.dxftype()}.")
    if cur[0] == "A" and cur[4] > TAU - 1e-9:
        return ("C", *cur[1:3])
    if not sk.prims(cur):
        raise SketchError("Nét này có độ dài bằng 0.")
    return cur


def polyline_of(chain: list, closed: bool = False) -> tuple | None:
    """Chuỗi đoạn nối tiếp -> nét "W", kể cả khi chỉ còn 1 đoạn; không còn gì thì None."""
    chain = [p for p in chain if sk.length(p) > TINY]
    if len(chain) != 1 or closed:
        return sk.curve(chain, closed)
    p = chain[0]
    if p[0] == "A" and abs(p[4]) > math.pi * 1.5:
        return sk.curve([sk.part(p, 0, 0.5), sk.part(p, 0.5, 1)])
    a, b = sk.ends(p)
    return ("W", ((*a, math.tan(p[4] / 4) if p[0] == "A" else 0.0), (*b, 0.0)), False)


def reverse(chain: list) -> list:
    return [se._reverse(p) for p in reversed(chain)]


def _width(e: DXFEntity) -> float:
    """Bề rộng đều của đa tuyến; không có hoặc không đều thì 0."""
    if e.dxftype() != "LWPOLYLINE":
        return 0.0
    w = e.lwpoints.values[:, 2:4]
    return float(w[0, 0]) if w.any() and (w == w[0, 0]).all() else e.dxf.get("const_width", 0.0)


def _height(e: DXFEntity) -> float:
    """Cao độ (WCS) của nét nằm phẳng."""
    kind, dxf = e.dxftype(), e.dxf
    if kind == "LINE":
        return dxf.start.z
    if kind == "LWPOLYLINE":
        return sh._side(e) * dxf.elevation
    return sh._side(e) * (sh._vertices(e)[0].dxf.location.z if kind == "POLYLINE" else dxf.center.z)


def same_height(*es: DXFEntity) -> None:
    """Báo lỗi khi các nét không cùng cao độ."""
    z = [_height(e) for e in es]
    if max(z) - min(z) > 1e-6:
        raise SketchError("Các nét nằm ở cao độ khác nhau, không nối với nhau được.")


def _place(new: DXFEntity, like: DXFEntity, thick: bool = True) -> None:
    """Đưa nét mới tới cao độ, phía lật và bề dày của `like`; hình nhìn từ trên giữ nguyên."""
    cur, z, side, dxf = sh.curve_of(new), _height(like), sh._side(like), new.dxf
    if side < 0:
        dxf.extrusion = like.dxf.extrusion
    if thick and like.dxf.get("thickness"):
        dxf.thickness = like.dxf.thickness
    if cur[0] == "L":
        dxf.start, dxf.end = dxf.start.replace(z=z), dxf.end.replace(z=z)
    elif cur[0] == "W":
        dxf.elevation = side * z
    else:
        dxf.center = dxf.center.replace(z=side * z)
    sh.write_curve(new, cur)                        # toạ độ của nét lật có dấu x ngược lại


def add_like(d: Draft, cur: tuple, like: DXFEntity) -> DXFEntity:
    """Nét mới cùng layer, màu, kiểu nét, độ dày, bề rộng, cao độ, phía lật với nét `like`."""
    new, w = sh.new_from(d, cur, like), _width(like)
    if w and cur[0] == "W":
        new.dxf.const_width = w
    _place(new, like)
    return new


def put(d: Draft, e: DXFEntity, curves: list[tuple]) -> list[DXFEntity]:
    """Thay e bằng các nét mới. Nét đầu ghi vào chính e nếu cùng loại, các nét khác thêm mới và mang theo XDATA của e."""
    d.change(e)
    w, xdata = _width(e), deepcopy(e.xdata)
    out = []
    if curves and sh.write_curve(e, curves[0]):
        if w:
            e.dxf.const_width = w
        out, curves = [e], curves[1:]
    for cur in curves:
        new = add_like(d, cur, e)
        new.xdata = deepcopy(xdata)
        out.append(new)
    if e not in out:
        d.remove(e)
    return out


# ---------------------------------------------------------------- nét nằm gần 1 đường

def _boxes(ps: list, size: float) -> np.ndarray:
    """Các hộp bao (x0, y0, x1, y1) phủ kín đường, mỗi hộp ôm 1 khúc dài chừng `size`, cung không quá 30°."""
    out = []
    for p in ps:
        n = sk.length(p) / size
        if p[0] != "L":
            n = max(n, abs(TAU if p[0] == "C" else p[4]) / math.radians(30))
        n = min(max(1, math.ceil(n)), MAX_BOXES)
        pts = np.array([sk.at(p, k / n) for k in range(n + 1)])
        bow = 0.0 if p[0] == "L" else p[2] * (1 - math.cos((TAU if p[0] == "C" else abs(p[4])) / n / 2))
        out.append(np.hstack((np.minimum(pts[:-1], pts[1:]) - bow, np.maximum(pts[:-1], pts[1:]) + bow)))
    box = np.concatenate(out)
    while len(box) > MAX_BOXES:                     # gộp từng cặp khúc liền nhau
        if len(box) % 2:
            box = np.concatenate((box, box[-1:]))
        box = np.hstack((np.minimum(box[::2, :2], box[1::2, :2]), np.maximum(box[::2, 2:], box[1::2, 2:])))
    return box + (-2 * TOUCH, -2 * TOUCH, 2 * TOUCH, 2 * TOUCH)


def _overlap(boxes: np.ndarray, b) -> np.ndarray:
    return (boxes[:, 0] <= b[2]) & (boxes[:, 2] >= b[0]) & (boxes[:, 1] <= b[3]) & (boxes[:, 3] >= b[1])


def _box_of(e: DXFEntity) -> tuple | None:
    """Hộp bao (có thể rộng hơn nét) tính nhanh; loại nét không tính nhanh được thì None."""
    kind, dxf = e.dxftype(), e.dxf
    if kind == "LINE":
        p, q = dxf.start, dxf.end
        return min(p.x, q.x), min(p.y, q.y), max(p.x, q.x), max(p.y, q.y)
    s = sh._side(e) if kind in ("CIRCLE", "ARC", "LWPOLYLINE") else 0
    if not s:
        return None
    if kind != "LWPOLYLINE":
        x, y, r = s * dxf.center.x, dxf.center.y, dxf.radius
        return x - r, y - r, x + r, y + r
    v = e.lwpoints.values
    if not len(v):
        return None
    pts, bulge = v[:, :2] * (s, 1), np.abs(v[:, 4])
    bow = float((bulge * np.hypot(*(np.roll(pts, -1, axis=0) - pts).T)).max()) / 2 if bulge.any() else 0.0
    return (*(pts.min(axis=0) - bow), *(pts.max(axis=0) + bow))


def _geometry(d: Draft, e: DXFEntity, region: np.ndarray, owner: str | None = None, opened: tuple = ()):
    """Các đường ("L", "C", "A", "W", "P") đang hiện của nét, chỉ những nét có hộp bao chạm `region`. Block: mọi nét bên
    trong, nét ở xa bỏ qua trước khi phải tính toạ độ. owner: layer của block chứa nét."""
    name = e.dxf.get("layer", "0")
    if owner is not None and name == "0":
        name = owner
    la = d.doc.layers.get(name) if d.doc.layers.has_entry(name) else None
    if e.dxf.get("invisible") or (la and (la.is_frozen() or la.is_off() and not isinstance(e, Insert))):
        return
    if isinstance(e, Insert):
        block = e.block()
        if block is None or block.name in opened:
            return
        for one in e.multi_insert() if e.mcount > 1 else (e,):
            m = one.matrix44()
            back = m.copy()
            try:
                back.inverse()
            except ZeroDivisionError:               # tỉ lệ bằng 0
                continue
            local = _region_in_block(region, back)
            for child in block:
                box = _box_of(child)
                if child.dxftype() == "ATTDEF" or (box and not _overlap(local, box).any()):
                    continue
                for x in virtual_block_reference_entities(sh._OneChild(child, m)):
                    yield from _geometry_or_skip(d, x, region, name, (*opened, block.name))
        return
    box = _box_of(e)
    if box and not _overlap(region, box).any():
        return
    curves = [c for c in sh.snap_curves(e) if c[0] in sh.KINDS]
    if curves:
        yield from curves
    elif e.dxftype() in ("ELLIPSE", "SPLINE", "CIRCLE", "ARC"):
        yield "P", [(p.x, p.y) for p in e.flattening(FINE)]


def _geometry_or_skip(d: Draft, e: DXFEntity, *args) -> list[tuple]:
    try:
        return list(_geometry(d, e, *args))
    except Exception as err:                        # file ngoài: 1 nét hỏng không được chặn lệnh
        LOG.warning("Bỏ qua nét hỏng %s: %s", e, err)
        return []


def _region_in_block(region: np.ndarray, back) -> np.ndarray:
    x0, y0, x1, y1 = region.T
    corners = np.array([[(p.x, p.y) for p in back.transform_vertices(list(zip(x, y)))] for x in (x0, x1) for y in (y0, y1)])
    return np.hstack((corners.min(axis=0), corners.max(axis=0)))


def _near(d: Draft, ps: list, skip: DXFEntity, sources, space: Space | None) -> list:
    """Các đoạn của những nét chạm vùng quanh đường `ps`. sources None: mọi nét thấy được."""
    size = max(sum(map(sk.length, ps)) / GRID, TINY)
    if space:
        space.sync()
        ext = space.extents()
        if ext:
            size = max(float((ext[1] - ext[0]).max()) / GRID, TINY)
    region = _boxes(ps, size)
    if sources is None:
        if space:
            sources = dict.fromkeys(e for x0, y0, x1, y1 in region.tolist() for e in space.window((x1, y0), (x0, y1)))
        else:
            sources = d.entities()
    return [p for e in sources if e is not skip for c in _geometry_or_skip(d, e, region) for p in sk.prims(c)]


def _spans(ps: list) -> np.ndarray:
    return np.array([se._span(p) for p in ps], float).reshape(-1, 4) + (-TOUCH, -TOUCH, TOUCH, TOUCH)


def _hits(p: tuple, others: list, spans: np.ndarray) -> list:
    """Các điểm đoạn p gặp các đoạn khác."""
    return [x for j in np.flatnonzero(_overlap(spans, se._span(p))).tolist() for x in sk.meet(p, others[j], tol=TOUCH)]


# ---------------------------------------------------------------- trim, extend

def trim(d: Draft, e: DXFEntity, pick, cutters=None, *, space: Space | None = None) -> list[DXFEntity]:
    """Bỏ khúc của e ở chỗ bấm, tới 2 chỗ cắt gần nhất -> các nét còn lại. cutters None: mọi nét thấy được; có `space` thì chỉ
    xét nét nằm gần e."""
    cur = curve_or_fail(e)
    ps, closed = sk.prims(cur), sk.is_closed(cur)
    others = _near(d, ps, e, cutters, space)
    spans, own, n = _spans(others), _spans(ps), len(ps)
    run = np.concatenate(([0.0], np.cumsum([sk.length(p) for p in ps])))        # mm từ đầu nét tới đầu mỗi đoạn
    cuts = []                                       # (mm từ đầu nét, vị trí s như của sk.nearest)
    for i, p in enumerate(ps):
        hits = _hits(p, others, spans)
        for j in np.flatnonzero(_overlap(own, se._span(p))).tolist():           # đa tuyến tự cắt
            if abs(i - j) > 1 and not (closed and abs(i - j) == n - 1):
                hits += sk.meet(p, ps[j])
        cuts += [(run[i] + t * (run[i + 1] - run[i]), i + t) for t in (sk.param(p, x) for x in hits)]
    cuts.sort()
    cuts = [c for k, c in enumerate(cuts) if not k or c[0] - cuts[k - 1][0] > TOUCH]
    if closed and len(cuts) > 1 and cuts[0][0] + run[-1] - cuts[-1][0] <= TOUCH:
        cuts.pop()
    if not closed:
        cuts = [c for c in cuts if TOUCH < c[0] < run[-1] - TOUCH]
    if not cuts:
        raise SketchError("Không có nét nào cắt ngang nét này.")
    cuts = [s for _, s in cuts]
    at = sk.nearest(cur, pick)[2]
    before, after = [s for s in cuts if s <= at], [s for s in cuts if s > at]
    if closed:
        if len(cuts) < 2:
            raise SketchError("Nét kín phải bị cắt ở ít nhất 2 chỗ mới trim được.")
        rest = [sk._slice(ps, after[0] if after else cuts[0], before[-1] if before else cuts[-1])]
    else:
        rest = ([sk._slice(ps, 0, before[-1])] if before else []) + ([sk._slice(ps, after[0], n)] if after else [])
    make = polyline_of if cur[0] == "W" else sk.curve
    return put(d, e, [c for c in map(make, rest) if c])


def extend(d: Draft, e: DXFEntity, pick, bounds=None, *, space: Space | None = None) -> None:
    """Kéo dài đầu gần chỗ bấm tới nét gần nhất phía trước. bounds, space như của `trim`."""
    cur = curve_or_fail(e)
    if sk.is_closed(cur):
        raise SketchError("Nét kín không kéo dài được.")
    ps = sk.prims(cur)
    at = sk.nearest(cur, pick)[2]
    done = min(int(at), len(ps) - 1)
    k = int(sum(map(sk.length, ps[:done])) + (at - done) * sk.length(ps[done]) > sum(map(sk.length, ps)) / 2)
    i = -k                                          # đoạn cuối hoặc đoạn đầu
    p = ps[i]
    if p[0] == "L":
        tip, reach = p[1 + k], FAR
        if space:
            space.sync()
            ext = space.extents()
            if ext:                                 # đủ để ra khỏi bản vẽ dù đi hướng nào
                reach = max(dist(tip, (x, y)) for x in (ext[0][0], ext[1][0]) for y in (ext[0][1], ext[1][1])) + 1
        ahead = ("L", tip, add(tip, mul(unit(sub(p[1 + k], p[2 - k])), reach)))
    else:
        left = math.copysign(TAU - abs(p[4]), p[4])
        ahead = ("A", p[1], p[2], p[3] + p[4], left) if k else ("A", p[1], p[2], p[3], -left)
    others = _near(d, [ahead], e, bounds, space)
    size = sk.length(ahead)
    hits = [(sk.param(ahead, x) * size, x) for x in _hits(ahead, others, _spans(others))]
    hits = [h for h in hits if TOUCH < h[0] < size - TOUCH]
    if not hits:
        raise SketchError("Phía trước không có nét nào để kéo dài tới.")
    ps[i] = se._reach(p, k, min(hits)[1])
    put(d, e, [polyline_of(ps) if cur[0] == "W" else ps[0]])


# ---------------------------------------------------------------- bo góc, chamfer

class _Leg(NamedTuple):
    """1 nét được bấm: đoạn thứ i của nó, bấm ở p."""
    e: DXFEntity
    kind: str
    closed: bool
    ps: list
    i: int
    p: tuple

    @property
    def seg(self) -> tuple:
        return self.ps[self.i]


class _Joint(NamedTuple):
    """Chỗ nối: nét 1 giữ từ đầu k1 tới x, nét 2 giữ từ đầu k2 tới y, `link` nối x với y (None: nối nhọn)."""
    x: tuple
    k1: int | None
    y: tuple
    k2: int | None
    link: tuple | None


def _leg(e: DXFEntity, p) -> _Leg:
    cur = curve_or_fail(e)
    ps = sk.prims(cur)
    return _Leg(e, cur[0], sk.is_closed(cur), ps, min(int(sk.nearest(cur, p)[2]), len(ps) - 1), sk.P(*p))


def _way(seg: tuple, k: int, x) -> tuple:
    """Hướng đi tại x khi đi trên đoạn (hoặc phần kéo dài) từ đầu k."""
    if seg[0] == "L":
        return unit(sub(seg[2 - k], seg[1 + k]))
    turn = 1 if (seg[4] > 0) == (k == 0) else -1
    return mul(perp(unit(sub(x, seg[1]))), turn)


def _upto(seg: tuple, k: int, x) -> tuple | None:
    """Khúc đi từ đầu k tới x (x có thể nằm trên phần kéo dài); x nằm phía sau đầu k thì None."""
    start = sk.at(seg, k)
    if seg[0] == "L":
        return ("L", start, x) if dot(sub(x, start), _way(seg, k, x)) > -TINY else None
    turn = 1 if (seg[4] > 0) == (k == 0) else -1
    a = sk.angle(seg[1], start)
    sweep = (sk.angle(seg[1], x) - a) * turn % TAU
    return ("A", seg[1], seg[2], a, turn * (0.0 if (TAU - sweep) * seg[2] < TINY else sweep))


def _keep_end(seg: tuple, corner, p) -> int | None:
    """Đầu được giữ lại khi cắt hoặc kéo đoạn tới `corner`: phía có chỗ bấm. Đường tròn không bị cắt: None."""
    if seg[0] == "C":
        return None
    c, t = sk.param(seg, corner, True), sk.param(seg, p)
    if abs(c - t) * sk.length(seg) < TINY:
        return 0 if c > 0.5 else 1
    return 0 if t < c else 1


def _growth(seg: tuple, x) -> float:
    """Phải kéo dài đoạn thêm bao nhiêu mới tới x."""
    if seg[0] == "C":
        return 0.0
    t = sk.param(seg, x, True)
    return max(-t, t - 1, 0.0) * sk.length(seg)


def _corner_of(a: tuple, p1, b: tuple, p2) -> tuple | None:
    """Giao điểm của 2 nét (kể cả phần kéo dài) gần 2 chỗ bấm nhất."""
    return min(sk.meet(a, b, True, True), default=None,
               key=lambda q: dist(q, p1) + dist(q, p2) + _growth(a, q) + _growth(b, q))


def _tangent_arcs(a: tuple, b: tuple, r: float, ends1, ends2):
    """Mọi cung bán kính r không quá nửa vòng, nối trơn nét a (giữ 1 đầu trong ends1) với nét b (giữ 1 đầu trong ends2)."""
    def tracks(s):                                  # nơi tâm cung có thể nằm
        if s[0] == "L":
            n = mul(perp(unit(sub(s[2], s[1]))), r)
            return [("L", add(s[1], n), add(s[2], n)), ("L", sub(s[1], n), sub(s[2], n))]
        return [("C", s[1], x) for x in (s[2] + r, abs(s[2] - r)) if x > TINY]

    def touch(s, m):                                # chỗ cung chạm nét
        if s[0] == "L":
            return [sk.at(s, sk.param(s, m, True))]
        a = sk.angle(s[1], m)
        return [x for x in (sk.polar(s[1], s[2], a), sk.polar(s[1], s[2], a + math.pi)) if abs(dist(x, m) - r) < 1e-6]

    def fits(s, k, x, h):
        return k is None or (dot(_way(s, k, x), h) > 1 - 1e-6 and _upto(s, k, x) is not None)

    for m in [m for u in tracks(a) for v in tracks(b) for m in sk.meet(u, v, True, True)]:
        for x, y, turn in [(x, y, turn) for x in touch(a, m) for y in touch(b, m) for turn in (1, -1)]:
            a0 = sk.angle(m, x)
            sweep = (sk.angle(m, y) - a0) * turn % TAU
            if not 1e-9 < sweep < math.pi + 1e-6:
                continue
            out, back = mul(perp(unit(sub(x, m))), turn), mul(perp(unit(sub(y, m))), -turn)
            for k1 in ends1:
                for k2 in ends2:
                    if fits(a, k1, x, out) and fits(b, k2, y, back):
                        yield _Joint(x, k1, y, k2, ("A", m, float(r), a0, turn * sweep))


def _half_circle(a: tuple, b: tuple, k1: int, ends2) -> _Joint:
    """Hai đường song song: nửa đường tròn ở đầu còn lại của a, b được cắt hoặc kéo cho bằng."""
    x, h = sk.at(a, 1 - k1), _way(a, k1, None)
    y = sk.at(b, sk.param(b, x, True))
    if dist(x, y) < 1e-6:
        raise SketchError("Hai đường thẳng hàng, không có góc để bo.")
    sides = [(dot(sub(y, sk.at(b, k)), h), k) for k in ends2]
    size, k2 = max(sides)
    if size < TINY:
        raise SketchError("Hai đường song song này không nối được ở phía đã bấm.")
    m = mul(add(x, y), 0.5)
    return _Joint(x, k1, y, k2, ("A", m, dist(x, m), sk.angle(m, x), math.copysign(math.pi, cross(sub(x, m), h))))


def _round(a: tuple, p1, b: tuple, p2, r: float) -> _Joint:
    """Chỗ nối khi bo 2 nét khác nhau."""
    corner = _corner_of(a, p1, b, p2)
    if corner:
        k1, k2 = _keep_end(a, corner, p1), _keep_end(b, corner, p2)
        if not r:
            return _Joint(corner, k1, corner, k2, None)

        def cost(j):
            """Trên đường tròn: cung nằm phía có chỗ bấm."""
            wrong = sum(s[0] == "C" and cross(sub(corner, s[1]), sub(q, s[1])) * cross(sub(corner, s[1]), sub(p, s[1])) < 0
                        for s, q, p in ((a, j.x, p1), (b, j.y, p2)))
            return wrong, dist(j.x, corner) + dist(j.y, corner)

        best = min(_tangent_arcs(a, b, r, (k1,), (k2,)), key=cost, default=None)
        if best:
            return best
    elif a[0] == b[0] == "L":
        return _half_circle(a, b, 0 if sk.param(a, p1) >= 0.5 else 1, (0, 1))
    elif not r:
        raise SketchError("Hai nét này kéo dài cũng không gặp nhau.")
    if a[0] == b[0] == "L":
        raise SketchError(TOO_BIG, corner)

    def kept(s, k, x, p):
        if k is None:
            return True
        to_pick = _upto(s, k, p)                # None: bấm quá đầu k, tức là về phía đầu được giữ
        return to_pick is None or sk.length(to_pick) <= sk.length(_upto(s, k, x)) + 1e-6

    some = [j for j in _tangent_arcs(a, b, r, *((None,) if s[0] == "C" else (0, 1) for s in (a, b)))
            if kept(a, j.k1, j.x, p1) and kept(b, j.k2, j.y, p2)]
    if not some:
        raise SketchError(TOO_BIG, corner)
    return min(some, key=lambda j: dist(j.x, p1) + dist(j.y, p2) + _growth(a, j.x) + _growth(b, j.y))


def _round_inside(a: tuple, b: tuple, r: float, corner) -> _Joint:
    """Chỗ nối khi bo 2 đoạn của 1 đa tuyến, đi từ a sang b. corner: đỉnh chung, None nếu giữa 2 đoạn đang có cung."""
    if not r and corner:
        return _Joint(corner, 0, corner, 1, None)
    meets = sk.meet(a, b, True, True)
    if not meets and a[0] == b[0] == "L":
        return _half_circle(a, b, 0, (1,))
    ends = sk.at(a, 1), sk.at(b, 0)
    if not r:
        meets = [q for q in meets if all(s and sk.length(s) > TINY for s in (_upto(a, 0, q), _upto(b, 1, q)))]
        if not meets:
            raise SketchError("Hai nét này kéo dài cũng không gặp nhau.")
        q = min(meets, key=lambda q: dist(q, ends[0]) + dist(q, ends[1]))
        return _Joint(q, 0, q, 1, None)
    some = [j for j in _tangent_arcs(a, b, r, (0,), (1,))
            if not corner or max(_growth(a, j.x), _growth(b, j.y)) < 1e-6]
    if not some:
        raise SketchError(TOO_BIG, corner)
    return min(some, key=lambda j: dist(j.x, ends[0]) + dist(j.y, ends[1]))


def _bevel(a: tuple, k1: int, d1: float, b: tuple, k2: int, d2: float, corner) -> _Joint:
    x, y = sub(corner, mul(_way(a, k1, None), d1)), sub(corner, mul(_way(b, k2, None), d2))
    if not (_upto(a, k1, x) and _upto(b, k2, y)):
        raise SketchError("Cạnh vát quá lớn so với 2 đường ở góc này.", corner)
    return _Joint(x, k1, y, k2, ("L", x, y) if dist(x, y) > TINY else None)


def _bevel_corner(a: tuple, b: tuple, near) -> tuple:
    if a[0] != "L" or b[0] != "L":
        raise SketchError("Chỉ vát được góc giữa 2 đường thẳng.", near)
    corner = sk.meet(a, b, True, True)
    if not corner:
        raise SketchError("Hai đường ở đây song song, không có góc để vát.", near)
    return corner[0]


def _inner_corner(one: _Leg, two: _Leg) -> tuple[int, int, bool]:
    """Góc giữa 2 đoạn của cùng 1 đa tuyến -> (đoạn trước, đoạn sau theo chiều đi, giữa chúng có 1 cung)."""
    n, some = len(one.ps), []
    loop = one.closed or dist(sk.at(one.ps[0], 0), sk.at(one.ps[-1], 1)) < 1e-6         # khép kín mà chưa bật cờ kín
    for a, b in {(one.i, two.i), (two.i, one.i)}:
        gap = (b - a) % n if loop else b - a
        if a != b and (gap == 1 or gap == 2 and one.ps[(a + 1) % n][0] == "A"):
            q = sk.at(one.ps[a], 1)
            some.append((dist(q, one.p) + dist(q, two.p), a, b, gap == 2))
    if not some:
        raise SketchError("Hãy bấm 2 cạnh kề nhau của đa tuyến.")
    return min(some)[1:]


def _join_inside(d: Draft, leg: _Leg, a: int, b: int, j: _Joint) -> DXFEntity:
    """Ghi góc mới giữa đoạn a và đoạn b vào chính đa tuyến."""
    ps, link = leg.ps, [j.link] if j.link else []
    first, last = _upto(ps[a], 0, j.x), se._reverse(_upto(ps[b], 1, j.y))
    if a < b:
        chain = [*ps[:a], first, *link, last, *ps[b + 1:]]
    else:                                           # góc ở chỗ khép vòng
        chain = [last, *ps[b + 1:a], first, *link]
    return put(d, leg.e, [polyline_of(chain, leg.closed or a > b)])[0]


def _chain_to(leg: _Leg, k: int, x) -> list:
    """Cả nét đi từ đầu xa tới x. Đa tuyến: chỉ nối được ở đoạn đầu hoặc đoạn cuối của đa tuyến hở."""
    end = _upto(leg.seg, k, x)
    if leg.kind == "W" and (leg.closed or leg.i != (0 if k else len(leg.ps) - 1)):
        raise SketchError("Chỉ nối được ở đoạn đầu hoặc đoạn cuối của đa tuyến hở.")
    return [*(reverse(leg.ps[1:]) if k else leg.ps[:-1]), end]


def _join_two(d: Draft, one: _Leg, two: _Leg, j: _Joint) -> DXFEntity | None:
    """Cắt hoặc kéo 2 nét tới chỗ nối. Có đa tuyến thì tất cả nhập vào nó, không thì thêm nét nối riêng -> nét đó."""
    legs = [(leg, k, _chain_to(leg, k, q)) for leg, k, q in ((one, j.k1, j.x), (two, j.k2, j.y)) if k is not None]
    poly = next((t for t in legs if t[0].kind == "W"), None)
    if poly and len(legs) == 2:
        (_, k, chain), other = poly, next(t for t in legs if t is not poly)
        link = [] if not j.link else [j.link] if poly[0] is one else [se._reverse(j.link)]
        chain = [*chain, *link, *reverse(other[2])]
        d.remove(other[0].e)
        return put(d, poly[0].e, [polyline_of(reverse(chain) if k else chain)])[0]
    link = _add_link(d, j.link, one.e, two.e) if j.link else None
    for leg, k, chain in legs:
        chain = reverse(chain) if k else chain
        cur = polyline_of(chain) if leg.kind == "W" else sk.curve(chain)
        put(d, leg.e, [cur] if cur else [])         # bị cắt hết thì bỏ
    return link


def _add_link(d: Draft, link: tuple, e1: DXFEntity, e2: DXFEntity) -> DXFEntity:
    """Nét nối: thuộc tính nào 2 nét giống nhau thì theo chúng, khác nhau thì theo mặc định (layer hiện hành)."""
    new = sh.new_from(d, sk.curve([link]))
    one, two = e1.graphic_properties(), e2.graphic_properties()
    same = d.doc.layers.key
    for name in sh.LOOK & one.keys() & two.keys():
        if one[name] == two[name] or name == "layer" and same(one[name]) == same(two[name]):
            new.dxf.set(name, one[name])
    _place(new, e1, sh._side(e1) == sh._side(e2) and e1.dxf.get("thickness") == e2.dxf.get("thickness"))
    return new


def fillet(d: Draft, e1: DXFEntity, p1, e2: DXFEntity, p2, r: float) -> DXFEntity | None:
    """Bo góc giữa 2 nét, giữ phía có chỗ bấm p1, p2. Trả về cung bo, hoặc đa tuyến đã nhận cung đó. r = 0: nối nhọn, trả None.
    Hai đường song song: nối bằng nửa đường tròn, không theo r. Đường tròn giữ nguyên."""
    if not (math.isfinite(r) and r >= 0):
        raise SketchError("Bán kính không được âm.")
    r = r if r > TINY else 0.0
    one, two = _leg(e1, p1), _leg(e2, p2)
    if e1 is e2:
        a, b, arc = _inner_corner(one, two)
        j = _round_inside(one.ps[a], one.ps[b], r, None if arc else sk.at(one.ps[a], 1))
        new = _join_inside(d, one, a, b, j)
    else:
        same_height(e1, e2)
        j = _round(one.seg, one.p, two.seg, two.p, r)
        new = _join_two(d, one, two, j)
    return new if j.link else None


def chamfer(d: Draft, e1: DXFEntity, p1, e2: DXFEntity, p2, d1: float, d2: float) -> DXFEntity | None:
    """Vát góc giữa 2 đường thẳng: cắt d1 trên nét bấm trước, d2 trên nét bấm sau. Trả về cạnh vát, hoặc đa tuyến đã nhận cạnh
    đó. d1 = d2 = 0: nối nhọn, trả None."""
    if not (math.isfinite(d1) and math.isfinite(d2) and min(d1, d2) >= 0):
        raise SketchError("Khoảng vát không được âm.")
    one, two = _leg(e1, p1), _leg(e2, p2)
    if e1 is e2:
        a, b, _ = _inner_corner(one, two)
        if a != one.i:
            d1, d2 = d2, d1
        s, t = one.ps[a], one.ps[b]
        j = _bevel(s, 0, d1, t, 1, d2, _bevel_corner(s, t, sk.at(s, 1)))
        new = _join_inside(d, one, a, b, j)
    else:
        same_height(e1, e2)
        s, t = one.seg, two.seg
        corner = _bevel_corner(s, t, one.p)
        j = _bevel(s, _keep_end(s, corner, one.p), d1, t, _keep_end(t, corner, two.p), d2, corner)
        new = _join_two(d, one, two, j)
    return new if j.link else None
