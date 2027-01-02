"""Số liệu cho bảng layer và bảng thuộc tính: số nét mỗi layer, layer / màu chung của nhóm nét, số đo sửa được của 1 nét."""
from __future__ import annotations

import math
import re
from typing import NamedTuple

from ezdxf.entities import DXFEntity

from .. import sketch_geo as sk
from ..sketch_geo import SketchError
from . import shapes as sh
from .document import Draft, DraftError, _layer_name

TINY = 1e-6                     # mm
MIXED = object()                # các nét không cùng giá trị
BREAK = re.compile(r"\\(.)", re.DOTALL)         # "\P" là xuống dòng, còn "\\P" là dấu \ rồi chữ P


class LayerRow(NamedTuple):
    name: str
    on: bool
    frozen: bool
    locked: bool
    rgb: tuple
    color: int                  # số màu ACI
    count: int                  # nét vẽ thẳng trên bản vẽ, không kể nét trong block


class LayerCount:
    """Số nét trên từng layer, chỉ đếm lại nét vừa đổi."""

    def __init__(self, draft: Draft):
        self.draft = draft
        self._rev = -1
        self._on: dict[str, str] = {}                       # handle -> khoá layer
        self._count: dict[str, int] = {}

    def _move(self, handle: str, key: str | None):
        old = self._on.pop(handle, None)
        if old is not None:
            self._count[old] -= 1
        if key is not None:
            self._on[handle] = key
            self._count[key] = self._count.get(key, 0) + 1

    def rows(self) -> list[LayerRow]:
        """Mọi layer, xếp theo tên (số trong tên xếp theo giá trị: F2 trước F10)."""
        d, layers = self.draft, self.draft.doc.layers
        diff = d.changes_since(self._rev)
        if diff is None:
            self._on.clear()
            self._count.clear()
            for e in d.entities():
                self._move(e.dxf.handle, layers.key(_layer_name(e)))
        else:
            for h in diff[0]:
                self._move(h, layers.key(_layer_name(d.doc.entitydb[h])))
            for h in diff[1]:
                self._move(h, None)
        self._rev = d.rev
        return [LayerRow(la.dxf.name, la.is_on(), la.is_frozen(), la.is_locked(), sh.layer_rgb(la), la.color,
                         self._count.get(layers.key(la.dxf.name), 0))
                for la in sorted(layers, key=lambda la: _natural(la.dxf.name))]


def _natural(name: str) -> list:
    return [(0, int(s), "") if s.isdecimal() else (1, 0, s) for s in re.split(r"(\d+)", name.casefold()) if s]


# ---------------------------------------------------------------- layer, màu

def common_look(draft: Draft, es) -> tuple:
    """(tên layer, màu) chung của các nét; không giống nhau thì MIXED. Màu: số ACI, 256 = theo layer, hoặc (r, g, b)."""
    layer = color = None
    for e in es:
        look = e.graphic_properties()
        name, rgb = look.get("layer", "0"), look.get("true_color")
        ink = look.get("color", sh.BYLAYER) if rgb is None else tuple(sh.int2rgb(rgb))
        layer = name if layer in (None, name) else MIXED
        color = ink if color in (None, ink) else MIXED
        if layer is MIXED and color is MIXED:
            break
    if isinstance(layer, str):
        layer = draft.find_layer(layer) or layer
    return layer, color


def set_look(d: Draft, es, *, layer: str | None = None, color: int | None = None) -> None:
    """Đổi layer hoặc màu (256 = theo layer) của các nét."""
    for e in es:
        d.change(e)
        if layer is not None:
            e.dxf.layer = layer
        if color is not None:
            e.dxf.color = color
            e.dxf.discard("true_color")                     # còn màu RGB thì CAD không dùng tới màu vừa chọn


# ---------------------------------------------------------------- số đo của 1 nét

class Prop(NamedTuple):
    key: str
    text: str                   # tên hiện trên bảng
    value: object               # số, hoặc chữ
    kind: str = "number"        # "number" | "text" | "lines" (chữ nhiều dòng) | "info" (chỉ xem)


def props_of(e: DXFEntity) -> list[Prop]:
    kind, cur = e.dxftype(), sh.curve_of(e)
    if kind == "TEXT":
        return [Prop("text", "Nội dung", e.dxf.text, "text"), Prop("height", "Cao chữ", e.dxf.height)]
    if kind == "MTEXT":
        return [Prop("text", "Nội dung", _shown(e.text), "lines"), Prop("char_height", "Cao chữ", e.dxf.char_height)]
    if kind == "INSERT":
        return [Prop("name", "Tên block", e.dxf.name, "info")]
    if cur is None:
        return []
    size = Prop("length", "Chiều dài", sum(map(sk.length, sk.prims(cur))), "info")
    if cur[0] == "L":
        (xa, ya), (xb, yb) = cur[1:]
        return [Prop("x1", "X đầu", xa), Prop("y1", "Y đầu", ya), Prop("x2", "X cuối", xb), Prop("y2", "Y cuối", yb), size]
    if cur[0] == "W":
        return [Prop("count", "Số đỉnh", len(cur[1]), "info"), size]
    round_ = [Prop("x", "X tâm", cur[1][0]), Prop("y", "Y tâm", cur[1][1]), Prop("r", "Bán kính", cur[2]),
              Prop("d", "Đường kính", 2 * cur[2])]
    if cur[0] == "C":
        return round_
    a, b = math.degrees(cur[3]), math.degrees(cur[3] + cur[4])
    return [*round_, Prop("a", "Góc đầu", a % 360), Prop("b", "Góc cuối", b % 360), size]


def set_prop(d: Draft, e: DXFEntity, key: str, value) -> None:
    """Ghi 1 số đo của `props_of` (gọi trong `draft.step`); không được thì ném lỗi, e còn nguyên."""
    if key in ("text", "height", "char_height"):
        if key == "text":
            if not value.strip():
                raise DraftError("Chưa có chữ nào.")
        elif value < TINY:
            raise DraftError("Chiều cao chữ phải lớn hơn 0.")
        d.change(e)
        if e.dxftype() == "MTEXT" and key == "text":
            e.text = value.replace("\n", "\\P")
        else:
            e.dxf.set(key, " ".join(value.splitlines()) if key == "text" else value)
        return
    new = _with(sh.curve_of(e), key, value)
    d.change(e)
    sh.write_curve(e, new)


def _with(cur: tuple, key: str, v: float) -> tuple:
    if cur[0] == "L":
        p = [*cur[1], *cur[2]]
        p[("x1", "y1", "x2", "y2").index(key)] = v
        if sk.dist(p[:2], p[2:]) < TINY:
            raise SketchError("Hai điểm trùng nhau.")
        return "L", tuple(p[:2]), tuple(p[2:])
    kind, (x, y), r, *arc = cur
    if key in "ab":
        a, b = (v, math.degrees(arc[0] + arc[1])) if key == "a" else (math.degrees(arc[0]), v)
        span = (b - a) % 360
        if min(span, 360 - span) < TINY:
            raise SketchError("Góc đầu và góc cuối trùng nhau.")
        return kind, (x, y), r, math.radians(a), math.radians(span)
    if key in "rd":
        r = v if key == "r" else v / 2
        if r < TINY:
            raise SketchError("Bán kính phải lớn hơn 0.")
    return kind, (v if key == "x" else x, v if key == "y" else y), r, *arc


def _shown(text: str) -> str:
    """Nội dung MTEXT để sửa: \\P thành xuống dòng, các mã định dạng khác giữ nguyên."""
    return BREAK.sub(lambda m: "\n" if m[1] == "P" else m[0], text)
