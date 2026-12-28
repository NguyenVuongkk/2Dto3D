"""Hole Wizard: cỡ lỗ theo bu lông hệ mét M2–M12 và khối dao của 1 lỗ.

Lỗ xỏ vít theo ISO 273; lỗ khoan mồi ren bước lớn; hốc đầu lục giác chìm (ISO 4762) theo DIN 974; lỗ vát đầu chìm 90° (ISO 10642, M2 và
M2.5 theo ISO 7046) lấy đường kính lý thuyết của đầu vít. Mọi số đều sửa được trên bảng thông số.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .sketch_geo import SketchError

SIMPLE, CBORE, CSINK, TAP, CLEAR = "simple", "cbore", "csink", "tap", "clear"
FITS = ("fine", "medium", "coarse")
TIP = 118.0
#        lỗ xỏ khít / vừa / rộng, khoan mồi, hốc đầu lục giác (Ø, sâu), Ø đầu chìm 90°, bước ren
SIZES = {
    "M2": ((2.2, 2.4, 2.6), 1.6, (4.3, 2.4), 4.4, 0.4),
    "M2.5": ((2.7, 2.9, 3.1), 2.05, (5.0, 2.9), 5.5, 0.45),
    "M3": ((3.2, 3.4, 3.6), 2.5, (6.5, 3.4), 6.72, 0.5),
    "M4": ((4.3, 4.5, 4.8), 3.3, (8.0, 4.4), 8.96, 0.7),
    "M5": ((5.3, 5.5, 5.8), 4.2, (10.0, 5.4), 11.2, 0.8),
    "M6": ((6.4, 6.6, 7.0), 5.0, (11.0, 6.4), 13.44, 1.0),
    "M8": ((8.4, 9.0, 10.0), 6.8, (15.0, 8.6), 17.92, 1.25),
    "M10": ((10.5, 11.0, 12.0), 8.5, (18.0, 10.6), 22.4, 1.5),
    "M12": ((13.0, 13.5, 14.5), 10.2, (20.0, 12.6), 26.88, 1.75),
}


@dataclass(frozen=True)
class Hole:
    kind: str = SIMPLE
    size: str = "M4"
    fit: str = "medium"
    dia: float = 5.0
    head_dia: float = 0.0                   # Ø hốc (Counterbore) hoặc Ø miệng vát (Countersink)
    head_depth: float = 0.0                 # sâu hốc
    angle: float = 90.0                     # góc vát của Countersink
    tip: bool = True                        # đáy côn mũi khoan 118° (chỉ lỗ không xuyên)


def standard(kind: str, size: str = "M4", fit: str = "medium", old: Hole | None = None) -> Hole:
    """Cỡ lỗ theo tiêu chuẩn; lỗ thẳng giữ đường kính đang nhập."""
    clear, drill, bore, sink, _ = SIZES[size]
    tip = old.tip if old else True
    if kind == SIMPLE:
        return Hole(kind, size, fit, old.dia if old else 5.0, tip=tip)
    dia = drill if kind == TAP else clear[FITS.index(fit)]
    if kind == CBORE:
        return Hole(kind, size, fit, dia, *bore, tip=tip)
    return Hole(kind, size, fit, dia, sink if kind == CSINK else 0.0, tip=tip)


def outline(h: Hole, depth: float, blind: bool) -> list:
    """Nửa tiết diện [(bán kính, độ sâu)] từ trục ra, đi từ miệng xuống đáy."""
    r, top = h.dia / 2, h.head_dia / 2
    if not r > 1e-6 or not depth > 1e-6:
        raise SketchError("Đường kính và chiều sâu lỗ phải lớn hơn 0.")
    out = [(0.0, 0.0)]
    if h.kind in (CBORE, CSINK):
        if top <= r + 1e-9:
            raise SketchError("Đường kính miệng phải lớn hơn đường kính lỗ.")
        if h.kind == CSINK and not 0 < h.angle < 180:
            raise SketchError("Góc vát phải lớn hơn 0 và nhỏ hơn 180°.")
        low = h.head_depth if h.kind == CBORE else (top - r) / math.tan(math.radians(h.angle / 2))
        if not 1e-6 < low < depth - 1e-9:
            raise SketchError("Lỗ phải sâu hơn phần miệng.")
        out += [(top, 0.0), (top, low), (r, low)] if h.kind == CBORE else [(top, 0.0), (r, low)]
    else:
        out.append((r, 0.0))
    out.append((r, depth))
    out.append((0.0, depth + (r / math.tan(math.radians(TIP / 2)) if blind and h.tip else 0.0)))
    return out


def tool(h: Hole, depth: float, blind: bool):
    """Khối dao: miệng lỗ ở gốc toạ độ, khoan theo hướng −Z."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt

    from .part3d_geom import outward
    poly = BRepBuilderAPI_MakePolygon()
    for r, z in outline(h, depth, blind):
        poly.Add(gp_Pnt(r, 0.0, -z))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    return outward(BRepPrimAPI_MakeRevol(face, gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1))).Shape())
