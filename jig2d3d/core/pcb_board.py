"""Dữ liệu mạch in dùng để làm jig: viền, linh kiện, pad, lỗ – không phụ thuộc định dạng file nguồn.

Toạ độ mm, luôn NHÌN TỪ MẶT TOP, trục y hướng lên. Nơi đọc file: pcb_odb.py (ODB++), pcb_gerber.py + pcb_table.py
(Gerber + BOM + pick and place, ghép ở pcb_match.py). Nơi tạo hốc tránh và bản vẽ: pcb_jig.py.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import shapely
from shapely import affinity
from shapely.errors import GEOSException
from shapely.geometry import Polygon
from shapely.ops import unary_union

TOP, BOT = "T", "B"
OTHER = {TOP: BOT, BOT: TOP}
SIDE_NAMES = {TOP: "TOP", BOT: "BOT"}
ARC_SAG = 0.005             # cung đổi thành đa giác lệch tối đa bấy nhiêu (mm)


@dataclass
class Comp:
    """1 linh kiện đã gắn trên mạch. body là hình chiếu thân + chân (None = chưa biết), height tính từ mặt PCB."""
    ref: str
    side: str
    x: float
    y: float
    rot: float = 0.0                # độ, ngược chiều kim đồng hồ, nhìn từ TOP
    code: str = ""                  # mã nhà sản xuất hoặc mã vật tư
    package: str = ""
    value: str = ""
    body: object = None
    height: float | None = None
    pins: tuple = ()                # chân xuyên lỗ: (x, y, đường kính)
    source: str = ""                # chiều cao lấy từ đâu ("ODB++", "kho")
    by_pads: bool = False           # body lấy theo pad vì chưa có dài × rộng
    board: int = 0                  # bo thứ mấy trong panel

    @property
    def key(self) -> str:
        """Mã dùng để tra kho: mã linh kiện, không có thì loại vỏ."""
        return self.code or self.package or self.value or self.ref

    def moved(self, m: tuple, flip: bool = False, board: int | None = None) -> "Comp":
        """Dời / xoay / lật theo ma trận affine (a, b, d, e, dx, dy) của shapely. flip: mặt TOP thành BOT."""
        a, b, d, e, dx, dy = m
        at = lambda px, py: (a * px + b * py + dx, d * px + e * py + dy)  # noqa: E731
        x, y = at(self.x, self.y)
        c, s = math.cos(math.radians(self.rot)), math.sin(math.radians(self.rot))
        rot = math.degrees(math.atan2(d * c + e * s, a * c + b * s))
        return Comp(self.ref, OTHER[self.side] if flip else self.side, x, y, rot, self.code, self.package, self.value,
                    affinity.affine_transform(self.body, m) if self.body is not None else None, self.height,
                    tuple((*at(px, py), r) for px, py, r in self.pins), self.source, self.by_pads,
                    self.board if board is None else board)


@dataclass
class Hole:
    shape: Polygon
    d: float
    plated: bool | None = None      # None = file không nói


@dataclass
class Board:
    """Cả tấm đem gá lên jig (panel, hoặc bo đơn khi không ghép panel)."""
    outline: Polygon
    comps: list[Comp] = field(default_factory=list)
    pads: dict[str, list[Polygon]] = field(default_factory=dict)    # pad có kem hàn; không có lớp thì không có khoá
    holes: list[Hole] = field(default_factory=list)
    boards: int = 1
    name: str = ""
    kind: str = ""                                                  # "odb" / "gerber"
    notes: list[tuple[str, str]] = field(default_factory=list)      # (mức, câu báo) gặp lúc đọc


def arc_points(a, b, c, ccw: bool, sag: float = ARC_SAG) -> list[tuple[float, float]]:
    """Các điểm trên cung từ a tới b quanh tâm c (không gồm a, có b). a trùng b = cả vòng tròn."""
    r = math.dist(a, c)
    if r < 1e-9:
        return [tuple(b)]
    a0, a1 = math.atan2(a[1] - c[1], a[0] - c[0]), math.atan2(b[1] - c[1], b[0] - c[0])
    sweep = (a1 - a0) % (2 * math.pi) if ccw else -((a0 - a1) % (2 * math.pi))
    if abs(sweep) < 1e-9 or math.dist(a, b) < 1e-9:
        sweep = 2 * math.pi if ccw else -2 * math.pi
    step = 2 * math.acos(1 - min(1.0, sag / r))
    n = max(2, math.ceil(abs(sweep) / max(step, 0.02)))
    pts = [(c[0] + r * math.cos(a0 + sweep * k / n), c[1] + r * math.sin(a0 + sweep * k / n)) for k in range(1, n)]
    return pts + [tuple(b)]


def union(shapes):
    """Hợp nhiều hình. Nhiều nét gần trùng nhau thì shapely có khi bỏ cuộc (TopologyException): bắt toạ độ về lưới 1 nm rồi hợp lại."""
    shapes = list(shapes)
    try:
        return unary_union(shapes)
    except GEOSException:
        return shapely.union_all(shapes, grid_size=1e-6)


def polygons(geom) -> list[Polygon]:
    """Mọi đa giác có diện tích trong 1 hình bất kỳ của shapely."""
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    return [p for g in getattr(geom, "geoms", ()) for p in polygons(g)]
