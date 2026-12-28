"""Hình học của từng công cụ vẽ sketch trong cửa sổ Thiết kế 3D: cần mấy điểm, số nào hiện cạnh con trỏ, gõ số thì điểm rơi vào đâu,
nét nào sinh ra. Chỉ là hàm thuần (không giữ trạng thái, không vẽ), `design3d_sketch.py` gọi tới.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from ..core import sketch_edit as se
from ..core import sketch_geo as sk
from ..core import sketch_rules as sr
from ..core.sketch_geo import SketchError

NEEDS = {"line": 2, "center": 2, "rect": 2, "rect_center": 2, "rect3": 3, "circle": 2, "circle3": 3, "arc": 3, "arc_center": 3,
         "arc_tangent": 2, "slot": 3, "slot_arc": 4, "polygon": 2}


@dataclass
class Options:
    """Thông số giữ lại giữa các lần dùng công cụ."""
    sides: int = 6                          # số cạnh đa giác
    flats: bool = False                     # đa giác đo theo 2 cạnh đối diện (như khoá đai ốc) thay vì theo đỉnh
    radius: float = 5.0                     # Sketch Fillet
    chamfer: float = 2.0                    # Sketch Chamfer
    chain: bool = True                      # Offset lấy cả chuỗi nét nối nhau
    both: bool = False                      # Offset cả 2 phía
    dx: float = 20.0                        # Linear Pattern: bước và số lượng theo 2 phương
    nx: int = 3
    dy: float = 20.0
    ny: int = 1
    count: int = 4                          # Circular Pattern
    total: float = 360.0


def labels(tool: str, n: int, bend: bool = False) -> tuple:
    """Tên các số hiện cạnh con trỏ khi đã bấm n điểm. bend: Line đang ở chế độ cung tiếp tuyến."""
    if not n:
        return ("X", "Y") if tool in NEEDS else ()
    if tool in ("line", "center"):
        return () if bend else ("Dài", "Góc")
    if tool in ("rect", "rect_center"):
        return "Rộng", "Cao"
    if tool == "rect3":
        return ("Dài", "Góc") if n == 1 else ("Rộng",)
    if tool == "circle":
        return ("Đường kính",)
    if tool == "polygon":
        return ("Đường kính", "Góc")
    if tool == "arc_center":
        return ("Bán kính", "Góc") if n == 1 else ("Góc quét",)
    if tool == "slot":
        return ("Dài", "Góc") if n == 1 else ("Rộng",)
    if tool == "slot_arc":
        return ("Bán kính", "Góc") if n == 1 else ("Góc quét",) if n == 2 else ("Rộng",)
    if tool == "arc":
        return ("Dài", "Góc") if n == 1 else ("Bán kính",)
    return ()


def _side(a, b, p) -> float:
    """Khoảng cách có dấu từ p tới đường a -> b."""
    return sk.cross(sk.unit(sk.sub(b, a)), sk.sub(p, a))


def _turn(c, a, p) -> float:
    """Góc quét có dấu (−180..180) từ a tới p quanh c."""
    return math.remainder(sk.angle(c, p) - sk.angle(c, a), sk.TAU)


def _sweep(c, a, p, cw: bool) -> float:
    """Góc quét có dấu (−360..360) từ a tới p quanh c theo chiều cw."""
    t = _turn(c, a, p) % sk.TAU
    return t - sk.TAU if cw and t > 1e-9 else t


def numbers(tool: str, a: list, p, bend: bool = False, cw: bool = False) -> list:
    """Giá trị của các số trong `labels` nếu bấm vào p. cw: cung đang rê theo chiều kim đồng hồ."""
    n = len(a)
    if not n:
        return [*p] if tool in NEEDS else []
    names = labels(tool, n, bend)
    try:
        if names[:1] in (("Dài",), ("Bán kính",)) and len(names) == 2:
            return [sk.dist(a[-1], p), math.degrees(sk.angle(a[-1], p))]
        if tool == "rect":
            return [abs(p[0] - a[0][0]), abs(p[1] - a[0][1])]
        if tool == "rect_center":
            return [2 * abs(p[0] - a[0][0]), 2 * abs(p[1] - a[0][1])]
        if tool in ("circle", "polygon"):
            return [2 * sk.dist(a[0], p), math.degrees(sk.angle(a[0], p))][:len(names)]
        if tool == "rect3":
            return [abs(_side(a[0], a[1], p))]
        if tool == "slot":
            return [2 * abs(_side(a[0], a[1], p))]
        if tool in ("arc_center", "slot_arc") and n == 2:
            return [abs(math.degrees(_sweep(a[0], a[1], p, cw)))]
        if tool == "slot_arc":
            return [2 * abs(sk.dist(a[0], p) - sk.dist(a[0], a[1]))]
        if tool == "arc" and n == 2:
            return [sk.arc3(a[0], p, a[1])[2]]
    except SketchError:
        return [0.0] * len(names)
    return []


def target(tool: str, a: list, v: list, p, cw: bool = False) -> tuple:
    """Điểm ứng với các số v (đã điền đủ); p là con trỏ, để biết người dùng muốn phía nào."""
    n = len(a)
    if not n:
        return v[0], v[1]
    names = labels(tool, n)
    if names[0] in ("Dài", "Bán kính") and len(names) == 2:
        return sk.polar(a[-1], v[0], math.radians(v[1]))
    if tool in ("rect", "rect_center"):
        k = 1 if tool == "rect" else 0.5
        return tuple(a[0][i] + math.copysign(v[i] * k, p[i] - a[0][i] or 1) for i in (0, 1))
    if tool == "circle":
        return a[0][0] + v[0] / 2, a[0][1]
    if tool == "polygon":
        return sk.polar(a[0], v[0] / 2, math.radians(v[1]))
    if tool in ("rect3", "slot"):
        s = _side(a[0], a[1], p)
        out = sk.mul(sk.perp(sk.unit(sk.sub(a[1], a[0]))), math.copysign(v[0] * (1 if tool == "rect3" else 0.5), s))
        return sk.add(a[1], out)
    if tool in ("arc_center", "slot_arc") and n == 2:
        way = math.radians(-v[0] if cw else v[0])
        return sk.polar(a[0], sk.dist(a[0], a[1]), sk.angle(a[0], a[1]) + way)
    if tool == "slot_arc":
        r = sk.dist(a[0], a[1])
        return sk.polar(a[0], r + math.copysign(v[0] / 2, sk.dist(a[0], p) - r), sk.angle(a[0], p))
    if tool == "arc":                                       # bán kính cho trước, phồng về phía con trỏ
        half = sk.dist(a[0], a[1]) / 2
        if v[0] < half:
            raise SketchError("Bán kính nhỏ hơn nửa khoảng cách 2 đầu cung.")
        s = _side(a[0], a[1], p)
        h = v[0] - math.sqrt(max(v[0] ** 2 - half ** 2, 0.0))
        return sk.add(sk.mul(sk.add(a[0], a[1]), 0.5), sk.mul(sk.perp(sk.unit(sk.sub(a[1], a[0]))), math.copysign(h, s)))
    return tuple(p)


def _polygon(c, p, opt: Options) -> list:
    if opt.flats:                                           # p là giữa 1 cạnh: đổi ra đỉnh
        half = math.pi / opt.sides
        p = sk.polar(c, sk.dist(c, p) / math.cos(half), sk.angle(c, p) + half)
    return se.polygon(c, p, opt.sides)


def shape(*args) -> list:
    """Như `build_shape`, để xem trước: không ra hình thì []."""
    try:
        return build_shape(*args)
    except SketchError:
        return []


def build_shape(tool: str, a: list, p, opt: Options, curves=(), bend: bool = False, cw: bool = False) -> list:
    """Nét sinh ra (hoặc nét dẫn, khi chưa đủ điểm) nếu bấm thêm điểm p."""
    n = len(a)
    if not n or p is None or sk.dist(a[-1], p) < 1e-6:
        return []
    p = sk.P(*p)
    if tool == "arc_tangent" or (tool == "line" and bend):
        return [se.tangent_arc(curves, a[-1], p)]
    if tool in ("line", "center"):
        return [("L", a[-1], p)]
    if tool == "rect":
        return sk.rectangle(a[0], p)
    if tool == "rect_center":
        return list(se.rect_center(a[0], p))
    if tool == "circle":
        return [("C", a[0], sk.dist(a[0], p))]
    if tool == "polygon":
        return list(_polygon(a[0], p, opt))
    if n == 1:
        return [("L", a[0], p)]
    if tool == "rect3":
        return list(se.rect3(a[0], a[1], p))
    if tool == "circle3":
        c = sk.center3(a[0], a[1], p)
        return [("C", c, sk.dist(c, p))]
    if tool == "arc":
        return [sk.arc3(a[0], p, a[1])]
    if tool == "slot":
        return list(se.slot(a[0], a[1], abs(_side(a[0], a[1], p))))
    if tool in ("arc_center", "slot_arc") and n == 2:
        return [se.arc_center(a[0], a[1], p, cw)]
    if tool == "slot_arc":
        return list(se.arc_slot(a[0], a[1], a[2], abs(sk.dist(a[0], p) - sk.dist(a[0], a[1])), cw))
    return []


def helpers(tool: str, a: list, new: list) -> list:
    """Nét phụ đi kèm hình vừa vẽ: 2 đường chéo của chữ nhật theo tâm, đường tròn ngoài của đa giác (như SolidWorks)."""
    if tool == "rect_center":
        c = [x[1] for x in new]
        return [("L", c[0], c[2]), ("L", c[1], c[3])]
    if tool == "polygon":
        return [("C", a[0], sk.dist(a[0], new[0][1]))]
    return []


def links(tool: str, first: int, new: list, centre=None) -> list:
    """Quan hệ giữ dáng của hình vừa vẽ (ngoài những quan hệ `sketch_rules.auto` tự nhận). first: số thứ tự nét đầu tiên của hình;
    các nét phụ của `helpers` nằm ngay sau. centre: Ref của điểm có sẵn mà tâm hình đã bắt vào."""
    n, R = len(new), sr.Rule
    if tool == "rect_center":
        return [R("MID", (centre, (first + n, "")))] if centre else []
    if tool == "polygon":
        return list(sr.polygon_rules(range(first, first + n), first + n))
    if tool == "slot":
        arcs = [(first + k, "") for k, c in enumerate(new) if c[0] == "A"]
        return [R("EQ", tuple(arcs))] if len(arcs) == 2 else []
    if tool == "slot_arc":
        arcs = [k for k, c in enumerate(new) if c[0] == "A"]
        both = [(first + i, "c") for i in arcs if any(j != i and sk.dist(new[i][1], new[j][1]) < 1e-6 for j in arcs)]
        return [R("CONC", tuple(both))] if len(both) == 2 else []
    return []


def concentric(curves, first: int) -> list:
    """Quan hệ đồng tâm cho các cung / đường tròn vốn chung tâm trong nét vừa dán (lỗ bậc dời cùng nhau). first: số thứ tự nét đầu."""
    seen, out = {}, []
    for k, c in enumerate(curves, first):
        if c[0] != "L":
            base = seen.setdefault((round(c[1][0], 6), round(c[1][1], 6)), k)
            if base != k:
                out.append(sr.Rule("CONC", ((base, "c"), (k, "c"))))
    return out


def typed_dims(tool: str, n: int, given: list, first: int, new: list) -> list:
    """[(các Ref, chỗ đặt chữ)] của kích thước nên ghi cho các số người dùng đã gõ (như SolidWorks khi nhập số lúc vẽ)."""
    def beside(c, k=0.18):
        a, b = c[1], c[2]
        return sk.add(sk.mul(sk.add(a, b), 0.5), sk.mul(sk.perp(sk.sub(b, a)), -k))
    out = []
    if tool in ("line", "center") and n == 1 and given[0]:
        out.append((((first, ""),), beside(new[0])))
    elif tool in ("rect", "rect_center") and n == 1:
        flat = [k for k in range(4) if abs(new[k][1][1] - new[k][2][1]) < 1e-9]
        low = min(flat, key=lambda k: new[k][1][1])
        left = min((k for k in range(4) if k not in flat), key=lambda k: new[k][1][0])
        lo, hi = sk.bbox(new)
        gap = 0.12 * max(hi - lo)
        if given[0]:
            out.append((((first + low, ""),), ((lo[0] + hi[0]) / 2, lo[1] - gap)))
        if given[1]:
            out.append((((first + left, ""),), (lo[0] - gap, (lo[1] + hi[1]) / 2)))
    elif tool == "circle" and given[0]:
        c, r = new[0][1], new[0][2]
        out.append((((first, ""),), sk.polar(c, r * 1.35, math.pi / 4)))
    elif tool in ("arc", "arc_center") and new[0][0] == "A" and given[0] and (tool == "arc" and n == 2):
        out.append((((first, ""),), sk.polar(new[0][1], new[0][2] * 1.2, new[0][3] + new[0][4] / 2)))
    elif tool == "rect3" and n == 2 and given[0]:
        out.append((((first + 1, ""),), beside(new[1])))
    return [(refs, sk.P(*at)) for refs, at in out]


# ------------------------------------------------------------------ dùng chung cho các phép sửa nét
def holds(curves, rule) -> bool:
    """Ràng buộc còn đúng với hình hiện tại không."""
    try:
        if rule.driven:
            return True
        if rule.kind in sr.DIMS:
            return abs(sr.measure(curves, rule) - rule.value) < 1e-4
        got = sr.solve(curves, (rule,))
    except (SketchError, IndexError, ValueError, ZeroDivisionError):
        return False
    return all(a == b or max(abs(x - y) for x, y in zip(nums(a), nums(b))) < 1e-5 for a, b in zip(curves, got))


def nums(c) -> list:
    """Các số mô tả 1 nét, góc của cung đổi ra điểm để so được."""
    return [x for p in (*sk.ends(c), c[1]) for x in p] + ([c[2]] if c[0] != "L" else [])


def flags(old, new) -> tuple:
    """Gắn lại cờ nét phụ cho danh sách nét đã sửa; old: ((nét, phụ), …)."""
    by = dict(old)
    return tuple((c, by[c] if c in by else i < len(old) and old[i][1]) for i, c in enumerate(new))
