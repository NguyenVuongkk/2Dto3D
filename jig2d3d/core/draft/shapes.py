"""Nét DXF ↔ nét tính toán của `sketch_geo` (toạ độ WCS), và đường gấp khúc của mọi loại nét để vẽ và chọn.

Nét bị lật (extrusion z = -1, CAD đời cũ sinh ra khi MIRROR) ghi toạ độ trong hệ OCS có trục X ngược lại: đọc và ghi đều đổi
dấu x, chiều cung và bulge, extrusion giữ nguyên."""
from __future__ import annotations

import logging
import math
from weakref import WeakKeyDictionary

import numpy as np
from ezdxf.addons import acadctb
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.backend import Backend
from ezdxf.addons.drawing.config import Configuration, HatchPolicy, ImagePolicy, LinePolicy, TextPolicy
from ezdxf.addons.drawing.gfxproxy import DXFGraphicProxy
from ezdxf.addons.drawing.properties import layer_key
from ezdxf.colors import aci2rgb, int2rgb
from ezdxf.entities import Dimension, DXFEntity, DXFGraphic, Insert, Text
from ezdxf.explode import virtual_block_reference_entities
from ezdxf.path import from_vertices

from .. import sketch_geo as sk
from .document import Draft

LOG = logging.getLogger("jig2d3d")
SAG = 0.008                                 # mm – đường gấp khúc lệch nét thật tối đa
STEP_MAX, STEP_MIN = math.radians(7.5), math.radians(0.25)      # cung nhỏ vẫn tròn khi phóng to, cung rất lớn không quá nhiều điểm
FLAT = 1e-6
KINDS = {"L": "LINE", "C": "CIRCLE", "A": "ARC", "W": "LWPOLYLINE"}
LOOK = {"layer", "color", "true_color", "linetype", "ltscale", "lineweight"}
BYLAYER = 256
CURVE_FIT, SPLINE_FIT, FRAME = 2, 4, 16     # cờ của POLYLINE đã làm trơn (PEDIT); FRAME: đỉnh khung điều khiển, không phải nét


# ---------------------------------------------------------------- đọc

def _side(e) -> int:
    """1: nét nằm phẳng bình thường; -1: bị lật; 0: nghiêng so với mặt XY."""
    if not e.dxf.hasattr("extrusion"):
        return 1
    n = e.dxf.extrusion
    if max(abs(n.x), abs(n.y)) > FLAT * abs(n.z):
        return 0
    return 1 if n.z > 0 else -1


def curve_of(e) -> tuple | None:
    """LINE -> L, CIRCLE -> C, ARC -> A, LWPOLYLINE / POLYLINE 2D -> W (bỏ qua bề rộng). Loại khác, nét nghiêng so với mặt XY
    hoặc đa tuyến chưa đủ 2 đỉnh -> None."""
    kind, dxf = e.dxftype(), e.dxf
    if kind == "LINE":                      # toạ độ LINE luôn là WCS, không theo extrusion
        p, q = dxf.start, dxf.end
        return ("L", (p.x, p.y), (q.x, q.y)) if abs(p.z - q.z) <= FLAT else None
    if kind not in ("CIRCLE", "ARC", "LWPOLYLINE", "POLYLINE"):
        return None
    s = _side(e)
    if not s:
        return None
    if kind in ("CIRCLE", "ARC"):
        c, r = (s * dxf.center.x, dxf.center.y), float(dxf.radius)
        if kind == "CIRCLE":
            return ("C", c, r)
        a, b = dxf.start_angle, dxf.end_angle
        span = (b - a) % 360
        if span < 1e-9:                     # 0..360, kể cả khi lẻ số thập phân
            span = 360.0
        return ("A", c, r, math.radians(a if s > 0 else 180 - b) % sk.TAU, math.radians(span))
    if kind == "LWPOLYLINE":
        v = tuple((s * x, y, s * b) for x, y, _, _, b in e.lwpoints.values.tolist())
        closed = e.closed
    else:
        if not e.is_2d_polyline:
            return None
        v = tuple((s * p.dxf.location.x, p.dxf.location.y, s * p.dxf.get("bulge", 0.0)) for p in _vertices(e))
        closed = e.is_closed
    return ("W", v, bool(closed)) if len(v) > 1 else None


def _vertices(e) -> list:
    return [v for v in e.vertices if not v.dxf.flags & FRAME]


def snap_curves(e) -> list[tuple]:
    """Hình để bắt điểm vào chính e, không mở block: nét như `curve_of`, và điểm riêng lẻ (loại bắt điểm, điểm) của ellipse,
    spline, chữ, block; ellipse trọn vòng có thêm ("RIM", tâm, các điểm trên đường). LINE có 2 đầu khác cao độ: lấy hình
    chiếu. Nét hỏng -> danh sách rỗng: vẫn có thể vẽ được."""
    try:
        return _snap_curves(e)
    except Exception as err:
        LOG.info("Không bắt điểm được vào nét %s: %s", e, err)
        return []


def _snap_curves(e) -> list[tuple]:
    kind, dxf = e.dxftype(), e.dxf
    if kind == "LINE":
        return [("L", (dxf.start.x, dxf.start.y), (dxf.end.x, dxf.end.y))]
    if kind == "ELLIPSE":
        return _ellipse_marks(e)
    if kind == "SPLINE":
        tool = e.construction_tool()
        return [_mark("END", tool.point(t)) for t in (0, tool.max_t)]
    if kind == "MTEXT":
        return [_mark("END", dxf.insert)]
    if isinstance(e, Text):
        return [_mark("END", e.ocs().to_wcs(e.get_placement()[1]))]
    if isinstance(e, Insert):
        return [_mark("END", e.ocs().to_wcs(dxf.insert))]
    cur = curve_of(e)
    return [cur] if cur else []


def _mark(kind: str, p) -> tuple:
    return kind, (float(p[0]), float(p[1]))


def _ellipse_marks(e) -> list[tuple]:
    c, a, b = (np.array((v.x, v.y)) for v in (e.dxf.center, e.dxf.major_axis, e.minor_axis))
    t0 = e.dxf.start_param
    span = (e.dxf.end_param - t0) % sk.TAU
    out = [_mark("CEN", c)]
    if 1e-9 < span < sk.TAU - 1e-9:
        t = np.linspace(t0, t0 + span, 2001)
        speed = np.hypot(*(np.outer(b, np.cos(t)) - np.outer(a, np.sin(t))))
        run = np.concatenate(([0.0], np.cumsum(speed[1:] + speed[:-1])))
        mid = np.interp(run[-1] / 2, run, t)            # giữa theo độ dài, không theo tham số
        out += [_mark(k, c + a * math.cos(u) + b * math.sin(u)) for k, u in (("END", t0), ("END", t0 + span), ("MID", mid))]
    else:
        out.append(("RIM", out[0][1], [(p.x, p.y) for p in e.flattening(SAG)]))
    return out


# ---------------------------------------------------------------- ghi

def write_curve(e, cur) -> bool:
    """Ghi cur vào chính e. Loại không khớp, hoặc e là nét `curve_of` không đọc được: trả False, e còn nguyên.

    Chỉ ghi vào e: nơi gọi phải gọi `draft.change(e)` TRƯỚC thì mới hoàn tác được. Cao độ, extrusion và các thuộc tính khác
    giữ nguyên; bề rộng từng đỉnh của đa tuyến chỉ giữ được khi số đỉnh không đổi."""
    old = curve_of(e)
    if old is None or old[0] != cur[0]:
        return False
    dxf = e.dxf
    if cur[0] == "L":
        dxf.start, dxf.end = (*cur[1], dxf.start.z), (*cur[2], dxf.end.z)
        return True
    s = _side(e)
    if cur[0] == "W":
        pts = [(s * x, y, s * b) for x, y, b in cur[1]]
        (_write_lwpolyline if e.dxftype() == "LWPOLYLINE" else _write_polyline)(e, pts, cur[2])
        return True
    dxf.center = (s * cur[1][0], cur[1][1], dxf.center.z)
    dxf.radius = cur[2]
    if cur[0] == "A":
        a, span = math.degrees(cur[3]), math.degrees(cur[4])
        if span < 0:                        # quét ngược: cùng cung đó tính từ đầu kia
            a, span = a + span, -span
        if s < 0:
            a = 180 - a - span
        a %= 360
        dxf.start_angle = a
        dxf.end_angle = a + 360 if span > 360 - 1e-9 else (a + span) % 360
    return True


def _write_lwpolyline(e, pts: list, closed: bool):
    wide = e.lwpoints.values[:, 2:4].tolist()
    if len(wide) != len(pts):
        wide = [(0.0, 0.0)] * len(pts)
    e.set_points([(x, y, *w, b) for (x, y, b), w in zip(pts, wide)], format="xyseb")
    e.closed = closed


def _write_polyline(e, pts: list, closed: bool):
    keep = _vertices(e)
    if e.dxf.flags & (CURVE_FIT | SPLINE_FIT):      # thành đa tuyến thường, không thì CAD dựng lại theo khung điều khiển cũ
        e.dxf.flags &= ~(CURVE_FIT | SPLINE_FIT)
        e.dxf.discard("smooth_type")
        for v in keep:
            v.dxf.flags = 0
    z = keep[0].dxf.location.z
    if len(keep) != len(pts):
        for v in keep:
            v.dxf.discard("start_width")
            v.dxf.discard("end_width")
    e.vertices[:] = keep[:len(pts)]                 # đỉnh bị bỏ không huỷ, còn dùng khi hoàn tác
    e.append_vertices([(0, 0, z)] * (len(pts) - len(keep)))
    for v, (x, y, b) in zip(e.vertices, pts):
        v.dxf.location = (x, y, z)
        v.dxf.bulge = b
    e.m_close(closed)


def new_from(draft: Draft, cur, like=None) -> DXFEntity:
    """Thêm nét mới vào bản vẽ (gọi trong `draft.step`). like: chép layer, màu, kiểu nét, độ dày của nét đó."""
    look = {k: v for k, v in like.graphic_properties().items() if k in LOOK} if like is not None else {}
    data = {"points": cur[1], "format": "xyb"} if cur[0] == "W" else {}
    e = draft.add(KINDS[cur[0]], look, **data)
    write_curve(e, cur)
    return e


def has_look(e) -> bool:
    """Đổi được layer, màu, kiểu nét của e."""
    return all(map(e.dxf.is_supported, LOOK))


def layer_rgb(la) -> tuple[int, int, int]:
    """Màu của layer, hiện trên nền tối."""
    return _rgb(la.dxf.get("true_color"), la.color)


def _rgb(rgb: int | None, aci: int) -> tuple[int, int, int]:
    return tuple(int2rgb(rgb) if rgb is not None else aci2rgb(aci if 0 < aci < 256 else 7))


def look_of(draft: Draft, e) -> tuple[tuple[int, int, int], str]:
    """(màu hiện trên nền tối, tên layer như trong bảng layer) của nét nằm ngoài block."""
    look = e.graphic_properties()
    rgb, aci, name = look.get("true_color"), look.get("color", BYLAYER), look.get("layer", "0")
    layers = draft.doc.layers
    if layers.has_entry(name):
        la = layers.get(name)
        name = la.dxf.name
        if rgb is None and aci == BYLAYER:
            rgb, aci = la.dxf.get("true_color"), la.color
    return _rgb(rgb, aci), name


def color_of(draft: Draft, e) -> tuple[int, int, int]:
    """Màu hiện trên nền tối, đã giải BYLAYER / BYBLOCK (màu 7 là trắng)."""
    return look_of(draft, e)[0]


# ---------------------------------------------------------------- đường gấp khúc

Part = tuple[tuple[int, int, int], str, np.ndarray]     # màu, layer, đường gấp khúc


def parts(draft: Draft, e) -> list[Part]:
    """(màu, layer, đường gấp khúc) từng nét vẽ của e, kể cả nét trong block lồng nhau: đã giải BYLAYER, BYBLOCK và layer 0
    theo block, bỏ nét trên layer ẩn. Đường gấp khúc như `outline`."""
    return detail(draft, e)[0]


def outline(draft: Draft, e) -> list[np.ndarray]:
    """Các đường gấp khúc (n, 2), n ≥ 2, của nét; điểm là đoạn dài 0. Hatch, mảng tô: đường bao. Nét đứt: nét liền.
    Nét không vẽ được -> danh sách rỗng, có ghi log. Không xét layer của chính e đang ẩn hay hiện."""
    return [pts for _, _, pts in parts(draft, e)]


def detail(draft: Draft, e) -> tuple[list[Part], list[tuple]]:
    """(`parts`, `snap_curves` của e và của mọi nét hiện trong block) – mở block 1 lần cho cả hai."""
    try:
        pts = _quick(e)
        if pts is not None:
            return [(*look_of(draft, e), pts)], snap_curves(e)
        lines, curves = _drawer(draft).draw(e)
    except Exception:                       # file ngoài: ezdxf có thể ném đủ loại lỗi, 1 nét hỏng không được chặn cả bản vẽ
        LOG.warning("Không vẽ được nét %s", e, exc_info=True)
        _DRAWERS.pop(draft, None)           # lỗi giữa chừng để lại trạng thái dở dang
        return [], []
    if not lines:
        LOG.info("Nét %s không có gì để vẽ", e)
    return lines, curves


def _quick(e) -> np.ndarray | None:
    """Đường gấp khúc của nét thường gặp, không qua bộ vẽ của ezdxf; loại khác -> None."""
    kind = e.dxftype()
    if kind == "LINE":
        p, q = e.dxf.start, e.dxf.end
        return np.array(((p.x, p.y), (q.x, q.y)))
    if kind == "LWPOLYLINE":
        v, s = e.lwpoints.values, _side(e)
        if s and len(v) and (len(v) == 1 or not v[:, 4].any()):
            pts = v[:, :2] * (s, 1)
            return np.concatenate((pts, pts[:1])) if e.closed or len(v) == 1 else pts
    cur = curve_of(e)
    if cur is None:
        return None
    parts = []
    for p in sk.prims(cur):
        pts = np.array(p[1:]) if p[0] == "L" else sk.points(p, _arc_step(p[2]))
        parts.append(pts[1:] if parts else pts)
    if not parts:                           # mọi đỉnh trùng nhau
        return np.array((cur[1][0][:2],) * 2)
    return parts[0] if len(parts) == 1 else np.concatenate(parts)


def _arc_step(r: float) -> float:
    """Góc mỗi đoạn để dây cung lệch cung không quá SAG."""
    return min(STEP_MAX, max(STEP_MIN, 2 * math.acos(max(0.0, 1 - SAG / r)))) if r > 0 else STEP_MAX


class _Collector(Backend):
    """Nơi nhận nét của bộ vẽ ezdxf: gom đường kèm màu và layer, bỏ độ dày."""

    def __init__(self):
        super().__init__()
        self.parts: list[Part] = []

    def _add(self, points, properties):
        rgb = tuple(bytes.fromhex(properties.color[1:7]))       # sau đó có thể còn độ trong suốt
        self.parts.append((rgb, properties.layer, np.array([(p.x, p.y) for p in points])))

    def draw_point(self, pos, properties):
        self._add((pos, pos), properties)

    def draw_line(self, start, end, properties):
        self._add((start, end), properties)

    def draw_path(self, path, properties):
        for p in path.sub_paths():
            self._add(p.flattening(SAG), properties)

    def draw_filled_paths(self, paths, properties):
        for p in paths:
            self.draw_path(p, properties)

    def draw_filled_polygon(self, points, properties):
        v = points.vertices()
        if v:
            self._add([*v, v[0]], properties)

    def enter_entity(self, entity, properties):
        pass                                # không giữ chồng nét đang vẽ: nét hỏng giữa chừng sẽ làm nó lệch

    def exit_entity(self, entity):
        pass

    def draw_image(self, image_data, properties):
        pass

    def set_background(self, color):
        pass

    def clear(self):
        self.parts = []


class _OneChild:
    """Đóng vai INSERT của block chỉ có 1 nét, cho `virtual_block_reference_entities`."""

    def __init__(self, child, m):
        self.block, self.matrix44 = lambda: [child], lambda: m

    def dxftype(self) -> str:
        return "INSERT"


class _SafeInsert(Insert):
    """INSERT mở từng nét con riêng: nét không đổi toạ độ được thì chỉ mất nét đó, ezdxf thì bỏ luôn các nét đứng sau."""

    @classmethod
    def of(cls, insert: Insert) -> _SafeInsert:
        """Dùng chung dữ liệu với insert, chỉ khác cách mở block."""
        safe = cls.__new__(cls)
        safe.__dict__ = insert.__dict__
        return safe

    def virtual_entities(self, *, skipped_entity_callback=None, redraw_order=False):
        block = self.block()
        if block is None:
            LOG.warning("Không có block '%s'", self.dxf.name)
            return
        m = self.matrix44()
        for child in block:
            try:
                for e in virtual_block_reference_entities(_OneChild(child, m), skipped_entity_callback=skipped_entity_callback):
                    e.set_source_block_reference(self)
                    yield e
            except Exception as err:
                LOG.warning("Bỏ qua nét hỏng %s trong block '%s': %s", child, self.dxf.name, err)


class _Drawer(Frontend):
    """Bộ vẽ của ezdxf cho 1 bản vẽ, dùng lại cho mọi nét (dựng bảng layer, font mất thời gian)."""

    def __init__(self, draft: Draft):
        self.rev = draft.rev
        self.fonts = _fonts(draft)
        self.frozen = {layer_key(la.dxf.name) for la in draft.doc.layers if la.is_frozen()}
        self.out = _Collector()
        self.curves: list[tuple] = []
        self.opened: list[str] = []         # các block đang mở, ngoài vào trong
        config = Configuration(line_policy=LinePolicy.SOLID, text_policy=TextPolicy.OUTLINE, max_flattening_distance=SAG,
                               hatch_policy=HatchPolicy.SHOW_OUTLINE, image_policy=ImagePolicy.RECT)
        # bảng màu in rỗng: khỏi đi tìm file .ctb, giữ đúng màu của nét
        super().__init__(RenderContext(draft.doc, ctb=acadctb.new_ctb()), self.out, config)

    def draw(self, e) -> tuple[list[Part], list[tuple]]:
        self.out.clear()
        self.curves = []
        if not isinstance(e, DXFGraphic):
            e = DXFGraphicProxy(e)
        self.draw_entity(e, self.ctx.resolve_all(e))
        return self.out.parts, self.curves

    def draw_entities(self, entities, *, filter_func=None):
        """Nét con của block: nét nào hỏng chỉ bỏ nét đó, trạng thái đang dở của nó trả lại như trước."""
        ctx, clips, opened = self.ctx, self.pipeline.clipping_portal, len(self.opened)
        states, depth = len(ctx._saved_states), clips.stack_depth
        for e in entities:
            try:
                super().draw_entities([e], filter_func=filter_func)
            except Exception as err:
                LOG.warning("Bỏ qua nét hỏng %s trong block: %s", e, err)
                while len(ctx._saved_states) > states:
                    ctx.pop_state()
                while clips.stack_depth > depth:
                    clips.pop()
                del self.opened[opened:]

    def draw_entity(self, entity, properties):
        layer = layer_key(properties.layer)
        if isinstance(entity, Insert) and self.ctx.inside_block_reference and layer in self.frozen:
            return                          # như CAD: đóng băng layer của block con là mất cả block đó
        if layer in self.ctx.layers:
            properties.layer = self.ctx.layers[layer].layer     # tên như trong bảng layer
        self.curves += snap_curves(entity)
        super().draw_entity(entity, properties)

    def draw_composite_entity(self, entity, properties):
        if isinstance(entity, Insert):
            name = entity.dxf.name.lower()
            if name in self.opened:
                LOG.warning("Block '%s' chứa chính nó", entity.dxf.name)
                return
            self.opened.append(name)
            super().draw_composite_entity(_SafeInsert.of(entity), properties)
            self.opened.pop()
            return
        if not isinstance(entity, Dimension):
            super().draw_composite_entity(entity, properties)
            return
        self.ctx.push_state(properties)     # hình của kích thước cũng là 1 block: BYBLOCK là màu của kích thước
        super().draw_composite_entity(entity, properties)
        self.ctx.pop_state()

    def draw_curve_entity(self, entity, properties):
        """Nét trong block cũng chính xác như nét ngoài; ezdxf đổi cung ra Bézier, bán kính 200 đã lệch 0,05 mm."""
        pts = _quick(entity)
        pts = entity.flattening(SAG) if pts is None else pts.tolist()
        self.pipeline.draw_path(from_vertices(pts), properties)

    def draw_polyline_entity(self, entity, properties):
        pts = _quick(entity)
        if pts is None:
            super().draw_polyline_entity(entity, properties)
        else:
            self.pipeline.draw_path(from_vertices(pts.tolist()), properties)

    def log_message(self, message: str):
        LOG.info(message)


_DRAWERS: WeakKeyDictionary[Draft, _Drawer] = WeakKeyDictionary()


def _fonts(draft: Draft) -> list[tuple]:
    """Tên và font các kiểu chữ; khác đi là bộ vẽ phải dựng lại."""
    return [(s.dxf.name, s.dxf.font or s.get_extended_font_data()) for s in draft.doc.styles]


def _drawer(draft: Draft) -> _Drawer:
    d = _DRAWERS.get(draft)
    # changes_since là None: layer đã đổi, nét trong block có thể vừa ẩn / hiện
    if d is None or draft.changes_since(d.rev) is None or d.fonts != _fonts(draft):
        d = _DRAWERS[draft] = _Drawer(draft)
    d.rev = draft.rev
    return d
