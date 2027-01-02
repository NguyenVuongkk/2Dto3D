"""Phép sửa của Thiết kế 2D: move, copy, rotate, scale, mirror, mảng, offset, explode, join, stretch, chép thuộc tính; trim,
extend, bo góc, chamfer nằm ở `corners`.

Mọi hàm gọi trong `draft.step`; không làm được thì ném SketchError (layer khoá: DraftError), bước đó tự trả lại hết."""
from __future__ import annotations

import logging
import math

import numpy as np
from ezdxf.entities import Dimension, DXFEntity, Hatch, Insert, MPolygon, MText, Text, factory
from ezdxf.entities.copy import CopyNotSupported
from ezdxf.explode import IGNORE_FROM_ATTRIB, virtual_block_reference_entities
from ezdxf.math import Matrix44, Vec3
from ezdxf.math.transformtools import TransformError

from .. import sketch_edit as se
from .. import sketch_geo as sk
from ..sketch_geo import SketchError, add, cross, dist, dot, sub
from . import shapes as sh
from .corners import TINY, add_like, chamfer, curve_or_fail, extend, fillet, polyline_of, put, reverse, trim
from .document import Draft

__all__ = ["move", "copy", "rotate", "scale", "mirror", "array_rect", "array_polar", "offset", "trim", "extend", "fillet",
           "chamfer", "explode", "join", "stretch", "match_props"]

LOG = logging.getLogger("jig2d3d")
OVER = Matrix44.scale(-1, 1, -1)            # đổi giữa WCS và hệ toạ độ của nét lật (extrusion z = -1), chiều nào cũng vậy
SAME = 1e-5                                 # mm – 2 đầu nét vừa tính ra gần hơn mức này là nối nhau
STRAIGHT = 1e-6                             # mm – lệch dưới mức này là thẳng hàng
BYBLOCK = {"color": 0, "linetype": "BYBLOCK", "lineweight": -2}
SIMPLE = {"LINE", "CIRCLE", "ARC", "ELLIPSE", "SPLINE", "TEXT", "MTEXT", "POINT"}       # nét đơn, không có gì để explode


def _unique(es) -> list[DXFEntity]:
    return list(dict.fromkeys(es))


# ---------------------------------------------------------------- move, rotate, scale, mirror

def _matrix(m=((1, 0), (0, 1)), t=(0.0, 0.0), z: float = 1.0) -> Matrix44:
    (a, b), (c, d) = m
    return Matrix44([a, c, 0, 0, b, d, 0, 0, 0, 0, z, 0, *t, 0, 1])


def _spin(c, deg: float) -> Matrix44:
    m = se._spin(deg)
    return _matrix(m, se._about(m, c))


def _flat(m: Matrix44) -> tuple[tuple, tuple]:
    """Phần trong mặt phẳng của m, dạng của `sketch_geo.transform`."""
    return ((m[0, 0], m[1, 0]), (m[0, 1], m[1, 1])), (m[3, 0], m[3, 1])


def _transform(e: DXFEntity, m: Matrix44) -> None:
    """Dời / xoay / phóng / lật chính e, giữ loại nét. Chữ bị lật vẫn đọc được (như MIRRTEXT = 0)."""
    (a, b), t = _flat(m)
    flipped = cross(a, b) < 0
    try:
        if isinstance(e, Dimension):
            _own_picture(e)
        if flipped:
            cur = sh.curve_of(e)
            if cur and sh.write_curve(e, sk.transform(cur, (a, b), t)):     # không sinh ra nét extrusion -1
                e.post_transform(m)
                return
        texts = [(x, _upright(x)) for x in _texts(e)] if flipped else ()
        if isinstance(e, Dimension):
            _transform_dimension(e, m, flipped)
        else:
            e.transform(m)
        for x, upright in texts:
            _unmirror(x, upright)
    except (NotImplementedError, AttributeError, TransformError) as err:
        raise SketchError(f"Chưa dời, xoay, lật hay phóng được nét loại {e.dxftype()}.") from err


def _texts(e: DXFEntity) -> list[DXFEntity]:
    """Chữ đi theo nét: chính nó, thuộc tính của block, chữ của kích thước."""
    some = e.attribs if isinstance(e, Insert) else e._block_content() if isinstance(e, Dimension) else (e,)
    return [x for x in some if isinstance(x, (Text, MText))]


def _direction(e) -> Vec3:
    """Chiều đọc của chữ (WCS)."""
    return e.get_text_direction() if isinstance(e, MText) else e.ocs().to_wcs(Vec3.from_deg_angle(e.dxf.rotation))


def _upright(e, turned: bool = False) -> bool:
    """Chữ đọc được khi nhìn từ dưới hoặc từ bên phải bản vẽ. turned: tính cho chiều ngược lại."""
    u = _direction(e) * (-1 if turned else 1)
    return u.x > 1e-6 or (abs(u.x) <= 1e-6 and u.y > 0)


def _unmirror(e, upright: bool) -> None:
    """Chữ vừa bị lật -> đọc được, vẫn nằm đúng trong khung đã lật. Đổi căn trái ↔ phải thay vì dời theo bề rộng chữ: bề rộng
    tuỳ font của từng máy."""
    if getattr(e, "has_embedded_mtext_entity", False):
        text = e.virtual_mtext_entity()
        _unmirror(text, upright)
        e.set_mtext(text, graphic_properties=False)
        return
    is_mtext = isinstance(e, MText)
    u = _direction(e).normalize()
    along = _upright(e, turned=True) == upright             # lật dọc theo dòng chữ, không thì lật qua đường đáy
    if is_mtext:
        p = q = Vec3(e.dxf.insert)
    else:
        align, p, q = e.get_placement()
        to_wcs = e.ocs().to_wcs
        p, q = Vec3(to_wcs(p)), Vec3(to_wcs(q if q is not None else p))
    c, s = (-u.x, -u.y) if along else (u.x, u.y)
    w = u if along else Vec3(-u.y, u.x)                     # pháp tuyến của trục lật
    m = ((1 - 2 * w.x * w.x, -2 * w.x * w.y), (-2 * w.x * w.y, 1 - 2 * w.y * w.y))
    e.transform(_matrix(m, se._about(m, (p.x, p.y))))
    if is_mtext:
        row, col = divmod(e.dxf.attachment_point - 1, 3)
        e.dxf.attachment_point = (row * 3 + 2 - col if along else (2 - row) * 3 + col) + 1
        return
    halign, valign = e.dxf.halign, e.dxf.valign
    if along:
        e.dxf.halign = {0: 2, 2: 0}.get(halign, halign)
        if halign in (3, 5):                                # căn theo 2 điểm
            p, q = q, p
    elif halign != 4 and valign != 2:
        up = e.ocs().to_wcs(Vec3.from_deg_angle(e.dxf.rotation + 90)) * e.dxf.height
        p, q = (p + up, q + up) if valign == 3 else (p - up, q - up)
    from_wcs = e.ocs().from_wcs
    e.dxf.insert, e.dxf.align_point = from_wcs(p), from_wcs(q)


def _own_picture(e: Dimension) -> None:
    """Hình của kích thước là 1 block riêng; nhiều kích thước dùng chung 1 hình (`insert`: chỗ đặt) thì chép ra cho riêng e."""
    if not e.dxf.hasattr("insert"):
        return
    content = list(e.virtual_entities())                    # theo WCS, đã dời tới chỗ
    e.dxf.discard("insert")
    block = e.doc.blocks.new_anonymous_block("D")
    for x in content:
        if sh._side(e) < 0:
            x.transform(OVER)
        block.add_entity(x)
    e.dxf.geometry = block.name


def _transform_dimension(e: Dimension, m: Matrix44, flipped: bool) -> None:
    """Hình của kích thước ghi theo hệ toạ độ của kích thước: ezdxf đổi sai khi nét bị lật."""
    over = sh._side(e) < 0
    if over:
        back = m.copy()
        back.inverse()
        e._transform_block_content(OVER if flipped else OVER * m * OVER * back)
    e.transform(m)
    if flipped and not over:                                # về lại extrusion +1
        dxf = e.dxf
        for name in ("text_midpoint", "defpoint5"):
            if dxf.hasattr(name):
                dxf.set(name, OVER.transform(dxf.get(name)))
        for name in ("text_rotation", "horizontal_direction", "angle"):
            if dxf.hasattr(name):
                dxf.set(name, -dxf.get(name))
        dxf.extrusion = (0, 0, 1)


def _redraw(e: DXFEntity) -> None:
    """Dựng lại hình kích thước để con số đúng với độ dài mới."""
    try:
        e.render()
    except Exception as err:                                # ezdxf ném đủ loại lỗi với kiểu kích thước nó không dựng được
        raise SketchError("Chưa phóng được kích thước này, hãy xoá rồi ghi lại.") from err


def _clone(e: DXFEntity) -> DXFEntity:
    """Bản sao chưa đưa vào bản vẽ."""
    try:
        new = e.copy()
    except CopyNotSupported as err:
        raise SketchError(f"Chưa chép được nét loại {e.dxftype()}.") from err
    if isinstance(e, Dimension) and sh._side(e) < 0:        # ezdxf chép hình theo WCS
        new._transform_block_content(OVER)
    if isinstance(new, (Hatch, MPolygon)):
        new.remove_association()                            # không thì bản sao vẫn bám theo đường bao của bản gốc
    return new


def _copies(d: Draft, es, matrices) -> list[DXFEntity]:
    out, es = [], _unique(es)
    for m in matrices:
        for e in es:
            new = _clone(e)
            _transform(new, m)
            out.append(d.insert(new))
    return out


def _change_all(d: Draft, es, m: Matrix44) -> list[DXFEntity]:
    es = _unique(es)
    moving = {e.dxf.handle for e in es}
    for e in es:
        d.change(e)
        if isinstance(e, (Hatch, MPolygon)) and any(h not in moving for p in e.paths for h in p.source_boundary_objects):
            e.remove_association()                          # đường bao ở lại chỗ cũ
        _transform(e, m)
    return es


def move(d: Draft, es, v) -> None:
    _change_all(d, es, _matrix(t=v))


def copy(d: Draft, es, v) -> list[DXFEntity]:
    return _copies(d, es, [_matrix(t=v)])


def rotate(d: Draft, es, c, deg: float) -> None:
    _change_all(d, es, _spin(c, deg))


def scale(d: Draft, es, c, k: float) -> None:
    se._positive(k, "Tỉ lệ phải lớn hơn 0.")
    m = ((k, 0), (0, k))
    for e in _change_all(d, es, _matrix(m, se._about(m, c), k)):
        if isinstance(e, Dimension):
            _redraw(e)


def mirror(d: Draft, es, a, b, keep: bool = True) -> list[DXFEntity]:
    """Lật qua đường a-b. keep: giữ nét cũ, trả về các bản sao; không thì lật chính các nét đó."""
    ux, uy = sk.unit(sub(b, a))
    m = ((ux * ux - uy * uy, 2 * ux * uy), (2 * ux * uy, uy * uy - ux * ux))
    m = _matrix(m, se._about(m, a))
    return _copies(d, es, [m]) if keep else _change_all(d, es, m)


def array_rect(d: Draft, es, rows: int, cols: int, dx: float, dy: float) -> list[DXFEntity]:
    """Mảng `rows` hàng cách nhau dy, `cols` cột cách nhau dx, kể cả bản gốc -> các bản sao."""
    rows, cols = se._count(rows), se._count(cols)
    if (cols > 1 and abs(dx) < TINY) or (rows > 1 and abs(dy) < TINY):
        raise SketchError("Khoảng cách phải khác 0.")
    return _copies(d, es, [_matrix(t=(dx * i, dy * j)) for j in range(rows) for i in range(cols) if i or j])


def array_polar(d: Draft, es, c, n: int, total: float = 360.0) -> list[DXFEntity]:
    """n phần kể cả bản gốc, rải trong góc total (độ, âm = theo chiều kim đồng hồ), đủ vòng thì chia đều -> các bản sao."""
    n = se._count(n)
    if n > 1 and (abs(total) < 1e-9 or abs(total) > 360 + 1e-9):
        raise SketchError("Góc phải khác 0 và không quá 360°.")
    step = total / (n if abs(abs(total) - 360) < 1e-9 else max(n - 1, 1))
    return _copies(d, es, [_spin(c, step * i) for i in range(1, n)])


# ---------------------------------------------------------------- offset

def offset(d: Draft, e: DXFEntity, dist: float, side) -> list[DXFEntity]:
    """Nét song song cách `dist` về phía điểm side; đa tuyến vẫn ra đa tuyến (thắt lại thì ra nhiều nét)."""
    se._positive(dist, "Khoảng offset phải lớn hơn 0.")
    cur = curve_or_fail(e)
    ps, closed = sk.prims(cur), sk.is_closed(cur)
    if cur[0] == "C":
        left = sk.dist(side, cur[1]) < cur[2]
    else:
        left = _on_left(ps, side)
    d_left = dist if left else -dist
    if cur[0] == "W":
        runs = _parallel(ps, closed, d_left)
        if closed and not all(loop for _, loop in runs) or not runs:
            # góc nhọn kéo dài đâm sang phía bên kia làm đứt vòng: lượn quanh các góc thay vì kéo nhọn
            runs = _parallel(ps, closed, d_left, sharp=False)
        got = [polyline_of(c, loop) for c, loop in runs if loop or not closed]
    else:
        got = se._offset_chain(ps, closed, d_left)
    got = [c for c in got if c]
    if not got:
        raise SketchError("Khoảng offset quá lớn, không còn nét nào.")
    return [add_like(d, c, e) for c in got]


def _parallel(ps: list, closed: bool, d: float, sharp: bool = True) -> list[tuple[list, bool]]:
    """Các chuỗi đoạn cách đều `ps` khoảng d về bên trái (âm: bên phải) -> [(chuỗi, kín)]. sharp: góc nhọn như AutoCAD.

    Cung nhỏ hơn d thì mất hẳn, góc lồi cạnh nó không còn nét để kéo dài cho khít. Góc như vậy (hoặc mọi góc lồi, khi không
    `sharp`) được thay bằng cung bán kính gần bằng 0 để nét offset lượn quanh góc."""
    chain = []
    for i, p in enumerate(ps):
        chain.append(p)
        if i + 1 == len(ps) and not closed:
            break
        q = ps[(i + 1) % len(ps)]
        a, b = se._heading(p, 1), se._heading(q, 0)
        turn = math.atan2(cross(a, b), dot(a, b))
        if turn * d < -1e-7 * abs(d) and (not sharp or None in (se._shift(p, d), se._shift(q, d))):
            chain.append(("A", sk.at(p, 1), TINY, sk.angle(sk.perp(a)) + (0 if d > 0 else math.pi), turn))
    runs = _chains([[p] for p in se._offset_chain(chain, closed, d)], SAME)
    broken = [c for c, loop in runs if not loop]
    if closed and broken or len(broken) > 1:
        # 2 đoạn gần thẳng hàng: chỗ cắt nhau không rõ, đầu nét chồng quá nhau vài phần nghìn của d
        runs = [r for r in runs if r[1]] + _chains(broken, max(SAME, 4e-3 * abs(d)))
    return runs


def _on_left(ps: list, p) -> bool:
    """p nằm bên trái chiều đi của chuỗi. Gần 1 góc nhất thì 2 đoạn cùng gần như nhau: lấy đoạn mà p lệch khỏi nhiều hơn."""
    near = [(sk.nearest(c, p)[0], c) for c in ps]
    low = min(near, key=lambda x: x[0])[0]
    turns = []
    for off, c in near:
        if off <= low + 1e-9 * max(1.0, low):
            t = sk.param(c, p)
            turns.append(cross(se._heading(c, t), sub(p, sk.at(c, t))))
    return max(turns, key=abs) >= 0


def _chains(items: list[list], tol: float) -> list[tuple[list, bool]]:
    """Nối các chuỗi đoạn rời chạm đầu nhau -> [(chuỗi đoạn, kín)]."""
    runs, _ = _link(items, tol)
    return [([p for i, back in run for p in (reverse(items[i]) if back else items[i])], loop) for run, loop in runs]


def _link(items: list[list], tol: float) -> tuple[list[tuple[list, bool]], bool]:
    """Nối các chuỗi đoạn theo đầu mút cách nhau không quá tol -> ([([(số thứ tự, đi ngược)], kín)], có chỗ chia nhánh)."""
    nodes, grid, at = [], {}, {}

    def node(p):
        gx, gy = math.floor(p[0] / tol), math.floor(p[1] / tol)
        near = [k for x in (gx - 1, gx, gx + 1) for y in (gy - 1, gy, gy + 1) for k in grid.get((x, y), ())]
        k = min(near, key=lambda k: dist(p, nodes[k]), default=None)
        if k is None or dist(p, nodes[k]) > tol:
            k = len(nodes)
            nodes.append(p)
            grid.setdefault((gx, gy), []).append(k)
        return k

    links = [(node(sk.at(c[0], 0)), node(sk.at(c[-1], 1))) for c in items]
    for i, pair in enumerate(links):
        for k in pair:
            at.setdefault(k, []).append(i)
    left, out = set(range(len(items))), []
    for start in [*(k for k, v in at.items() if len(v) == 1), *at]:            # chuỗi hở đi từ đầu tự do trước
        here, run = start, []
        while (i := next((i for i in at[here] if i in left), None)) is not None:
            left.discard(i)
            back = links[i][0] != here
            run.append((i, back))
            here = links[i][0 if back else 1]
            if here == start:
                break
        if run:
            out.append((run, here == start))
    return out, any(len(v) > 2 for v in at.values())


# ---------------------------------------------------------------- explode, join

def explode(d: Draft, es) -> list[DXFEntity]:
    """Tách block, đa tuyến, kích thước… thành nét rời -> các nét mới. Nét đơn (LINE, CIRCLE, chữ…) nằm lẫn thì để nguyên."""
    es = _unique(es)
    odd = next((e for e in es if not (e.dxftype() in SIMPLE or hasattr(e, "virtual_entities"))), None)
    if odd:
        raise SketchError(f"Không explode được nét loại {odd.dxftype()}.")
    es = [e for e in es if e.dxftype() not in SIMPLE]
    if not es:
        raise SketchError("Nét đã chọn là nét đơn, không có gì để explode.")
    return [new for e in es for new in _explode(d, e)]


def _explode(d: Draft, e: DXFEntity) -> list[DXFEntity]:
    cur = sh.curve_of(e)
    if cur:
        out = [add_like(d, c, e) for c in sk.split(cur)]
    elif isinstance(e, Insert):
        out = _explode_insert(d, e)
    else:
        try:
            parts = list(e.virtual_entities())
        except Exception as err:                            # nét từ file ngoài thiếu dữ liệu
            raise SketchError(f"Không explode được nét loại {e.dxftype()}.") from err
        if not parts:
            raise SketchError(f"Không explode được nét loại {e.dxftype()}.")
        out = [d.insert(_inherit(x, e)) for x in parts]
    d.remove(e)
    return out


def _explode_insert(d: Draft, e: Insert) -> list[DXFEntity]:
    block = e.block()
    if block is None:
        raise SketchError(f"Bản vẽ không có block '{e.dxf.name}'.")
    children = [x for x in block if x.dxftype() != "ATTDEF"]
    out = []
    for one in e.multi_insert() if e.mcount > 1 else (e,):
        m = one.matrix44()
        for child in children:
            try:
                if isinstance(child, Dimension):
                    new = _clone(child)
                    _transform(new, m)
                    d.insert(_inherit(new, e))
                    if abs(m.transform_direction(Vec3(1, 0)).magnitude - 1) > 1e-9:
                        try:
                            _redraw(new)
                        except SketchError:
                            d.remove(new)                   # thà thiếu còn hơn để lại con số sai
                            raise
                    out.append(new)
                else:
                    out += [d.insert(_inherit(x, e)) for x in virtual_block_reference_entities(sh._OneChild(child, m))]
            except Exception as err:                        # 1 nét hỏng không được chặn các nét khác
                LOG.warning("Explode: bỏ qua nét hỏng %s trong block '%s': %s", child, e.dxf.name, err)
        out += [d.insert(_inherit(_attrib_text(x), e)) for x in one.attribs if not x.is_invisible]
    if children and not out:
        raise SketchError(f"Không đọc được nét nào trong block '{e.dxf.name}'.")
    return out


def _attrib_text(e) -> DXFEntity:
    """Thuộc tính của block -> chữ thường mang giá trị của nó."""
    if e.has_embedded_mtext_entity:
        return e.virtual_mtext_entity()
    return factory.new("TEXT", e.dxfattribs(drop=IGNORE_FROM_ATTRIB | {"handle", "owner"}), e.doc)


def _inherit(new: DXFEntity, owner: DXFEntity) -> DXFEntity:
    """Nét lấy ra khỏi block: layer 0 và thuộc tính BYBLOCK theo block."""
    look = owner.graphic_properties()
    for x in (new, *new.attribs) if isinstance(new, Insert) else (new,):
        dxf = x.dxf
        if dxf.get("layer", "0") == "0":
            dxf.layer = look.get("layer", "0")
        for name, value in BYBLOCK.items():
            got = dxf.get(name)
            if got == value or isinstance(got, str) and got.upper() == value:
                if name in look:
                    dxf.set(name, look[name])
                else:
                    dxf.discard(name)
                if name == "color" and "true_color" in look and not dxf.hasattr("true_color"):
                    dxf.true_color = look["true_color"]
    return new


def join(d: Draft, es, tol: float = 0.01) -> DXFEntity:
    """Nối LINE, ARC, đa tuyến hở chạm đầu nhau thành 1 đa tuyến; các LINE thẳng hàng thành 1 LINE. Thuộc tính theo nét đầu."""
    es = _unique(es)
    curves = [curve_or_fail(e) for e in es]
    if len(es) < 2:
        raise SketchError("Hãy chọn từ 2 nét trở lên để nối.")
    if any(map(sk.is_closed, curves)):
        raise SketchError("Nét kín không nối thêm được.")
    new = _one_line(curves, tol) or _one_polyline(curves, tol)
    for e in es[1:]:
        d.remove(e)
    return put(d, es[0], [new])[0]


def _one_line(curves: list, tol: float) -> tuple | None:
    """Các đường thẳng cùng nằm trên 1 đường, chạm hoặc đè lên nhau -> đường nối 2 đầu xa nhất; không phải vậy thì None."""
    if any(c[0] != "L" for c in curves):
        return None
    _, a, b = max(curves, key=sk.length)
    u = sk.unit(sub(b, a))
    ends = [p for c in curves for p in c[1:]]
    if max(abs(cross(u, sub(p, a))) for p in ends) > STRAIGHT:
        return None
    spans = sorted(sorted((dot(u, sub(p, a)), p) for p in c[1:]) for c in curves)
    last = spans[0][1]
    for start, end in spans[1:]:
        if start[0] - last[0] > tol:
            raise SketchError("Các nét chưa nối liền nhau.", last[1])
        last = max(last, end)
    p, q = spans[0][0][1], last[1]
    return ("L", p, q) if dot(sub(q, p), sub(*curves[0][:0:-1])) > 0 else ("L", q, p)


def _one_polyline(curves: list, tol: float) -> tuple:
    items = [sk.prims(c) for c in curves]
    runs, branched = _link(items, tol)
    if branched:
        raise SketchError("Các nét đã chọn chia nhánh, hãy chọn 1 đường liên tục.")
    if len(runs) > 1:
        raise SketchError("Các nét chưa nối liền nhau.")
    run, closed = runs[0]
    chain = [p for i, back in run for p in (reverse(items[i]) if back else items[i])]
    if dict(run)[0]:                                        # đi theo chiều của nét đầu
        chain = reverse(chain)
    return polyline_of(chain, closed)


# ---------------------------------------------------------------- stretch, chép thuộc tính

def stretch(d: Draft, es, a, b, v) -> None:
    """Dời các đầu nét, đỉnh đa tuyến nằm trong khung a-b; cung giữ nguyên góc quét. Đường tròn, ellipse, chữ, block dời khi tâm
    hoặc điểm chèn nằm trong khung; nét loại khác dời khi nằm trọn trong khung."""
    (x0, x1), (y0, y1) = sorted((a[0], b[0])), sorted((a[1], b[1]))
    done = False
    for e in _unique(es):
        def inside(p):
            return x0 - TINY <= p[0] <= x1 + TINY and y0 - TINY <= p[1] <= y1 + TINY

        cur = sh.curve_of(e)
        if cur and cur[0] != "C":
            pts = list(sk.ends(cur)) if cur[0] in "LA" else [p[:2] for p in cur[1]]
        else:
            pts = [c[1] for c in sh.snap_curves(e) if c[0] in ("C", "CEN")] or _insert_point(e) or _all_points(d, e)
        hit = [inside(p) for p in pts]
        if all(hit) and hit:
            _change_all(d, [e], _matrix(t=v))
        elif any(hit) and cur and cur[0] != "C":
            put(d, e, [_stretched(cur, hit, v)])
        else:
            continue
        done = True
    if not done:
        raise SketchError("Không có đỉnh nào của nét đã chọn nằm trong khung.")


def _insert_point(e: DXFEntity) -> list:
    return [c[1] for c in sh.snap_curves(e)] if isinstance(e, (Insert, Text, MText)) else []


def _all_points(d: Draft, e: DXFEntity) -> list:
    lines = sh.outline(d, e)
    return np.concatenate(lines).tolist() if lines else []


def _stretched(cur: tuple, hit: list, v) -> tuple:
    if cur[0] in "LA":
        k = hit.index(True)
        return sk._with_end(cur, k, add(sk.ends(cur)[k], v))
    pts = [(*add(p[:2], v), p[2]) if h else p for p, h in zip(cur[1], hit)]
    keep = [p for k, p in enumerate(pts) if (k == len(pts) - 1 and not cur[2]) or dist(p, pts[(k + 1) % len(pts)]) > TINY]
    if len(keep) < 2:
        raise SketchError("Hai điểm trùng nhau.")
    return "W", tuple(keep), cur[2]


def match_props(d: Draft, src: DXFEntity, es) -> None:
    """Chép layer, màu, kiểu nét, độ dày của src cho các nét."""
    look = {k: v for k, v in src.graphic_properties().items() if k in sh.LOOK}
    for e in _unique(es):
        if e is src:
            continue
        d.change(e)
        for name in sh.LOOK:
            if not e.dxf.is_supported(name):
                raise SketchError(f"Chưa đổi được thuộc tính của nét loại {e.dxftype()}.")
            e.dxf.set(name, look[name]) if name in look else e.dxf.discard(name)
