"""Dữ liệu mạch (pcb_board.Board) -> hốc tránh linh kiện của jig in thiếc / jig SMT -> DXF đúng quy tắc layer.

Quy tắc do người dùng đặt (01/01/2027, README mục "Jig từ PCB"):
  * mặt ÍT linh kiện úp xuống jig;
  * jig in thiếc: không hạ PCB, mọi linh kiện chung 1 hốc sâu 5, khe hở ngang 3;
  * jig SMT: hạ PCB sao cho PCB nhô 0.1 (sâu hốc = phần hạ PCB + cao nhất nhóm + 0.5), hoặc không hạ PCB mà chặn 4 góc bằng
    miếng chữ L RỜI bắt ốc; khe hở ngang 2;
  * góc bo R2, không để thành mỏng / đảo nhỏ; chân cắm xuyên lỗ khoét thủng cách chân 2;
  * thiếu dữ liệu thì báo đỏ và không cho xuất, không đoán chiều cao.
Hình bo góc chỉ được PHÌNH RA (`_grow`, `_smooth`): mọi phép làm trơn đều giữ nguyên vùng tránh tối thiểu, sau đó `_verify` soát
lại từng linh kiện và `check_dxf` soát lần nữa trên chính file DXF đã ghi.

Toạ độ trong Jig: nhìn từ mặt trên của jig (mặt F), gốc ở góc trái dưới phôi. Mặt TOP úp xuống thì hình được lật gương.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, fields

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box

from ..i18n import tr
from .pcb_board import BOT, OTHER, SIDE_NAMES, TOP, Board, Comp, polygons, union
from .pcb_match import NOT_PART, clusters
from .pcb_odb import LOW
from .pcb_store import LOOSE
from .rules import fmt

PRINT, CARRIER, CORNER = "in", "smt", "smt_l"
KINDS = {PRINT: "Jig in thiếc", CARRIER: "Jig SMT – hạ PCB", CORNER: "Jig SMT – chặn góc chữ L"}
MATERIALS = {"Nhôm": 2.0, "Durostone": 2.5, "Bakelite": 2.5, "FR4": 2.5}     # thành mỏng nhất = hệ số × góc bo
QS = 16                     # số đoạn cho 1/4 vòng khi nới hình
SIDE_MIN = 0.2              # mm – khe ngang còn lại dưới mức này thì cảnh báo
FLOOR_MIN = 1.0             # mm – đáy hốc mỏng hơn thế thì nên khoét thủng hoặc tăng độ dày phôi
MARK, WARN = 3.0, 4.0       # mm – linh kiện cao hơn thì đánh dấu / cảnh báo
SUPPORT_MIN = 0.25          # phần diện tích PCB còn được đỡ dưới mức này thì cảnh báo
THIN = 1.0                  # mm – thành còn lại giữa 2 hốc mỏng hơn thế thì cảnh báo
SEAT = 0.15                 # mm – khe giữa PCB với thành hốc (và với miếng chữ L)
ERROR, WARNING, INFO = "error", "warning", "info"


@dataclass
class Params:
    kind: str = PRINT
    down: str = ""                  # mặt úp xuống jig: "T" / "B"; rỗng = tự chọn mặt ít linh kiện
    gap: float = 3.0                # khe hở ngang từ linh kiện tới thành hốc
    radius: float = 2.0             # góc bo nhỏ nhất
    depth: float = 5.0              # jig in thiếc: độ sâu cố định
    floor_gap: float = 0.5          # khe hở đáy
    tol: float = 0.5                # chênh chiều cao tối đa trong 1 nhóm
    pcb: float = 0.0                # dày PCB, 0 = chưa nhập (jig in thiếc không cần)
    proud: float = 0.1              # PCB nhô lên khỏi mặt jig / mặt miếng chữ L
    length: float = 0.0             # phôi
    width: float = 0.0
    thick: float = 0.0
    material: str = "Nhôm"
    pins: bool = True               # khoét thủng tránh chân cắm của linh kiện mặt kia
    pin_gap: float = 2.0
    pin_min: float = 0.55           # lỗ mạ nhỏ hơn thế là lỗ via, không phải lỗ chân cắm
    low_ok: bool = False            # người dùng xác nhận mã chưa có chiều cao đều không cao quá mức cho phép
    lost_height: float = 0.0        # chiều cao cho pad không rõ linh kiện; 0 = chưa nhập
    stop_len: float = 20.0          # miếng chữ L: dài cạnh ôm PCB, rộng, dày, ốc
    stop_wide: float = 8.0
    stop_thick: float = 2.0
    screw: str = "M2"

    @classmethod
    def of(cls, kind: str, **kw) -> "Params":
        """Thông số mặc định của từng loại jig."""
        base = {PRINT: {"gap": 3.0, "material": "Nhôm"}, CARRIER: {"gap": 2.0, "material": "Durostone"},
                CORNER: {"gap": 2.0, "material": "Durostone"}}[kind]
        return cls(kind=kind, **{**base, **kw})

    @classmethod
    def load(cls, data: dict) -> "Params":
        kind = data.get("kind") if data.get("kind") in KINDS else PRINT
        good = {f.name: data[f.name] for f in fields(cls) if f.name in data and isinstance(data[f.name], type(f.default))
                or f.name in data and isinstance(f.default, float) and isinstance(data[f.name], int)}
        return cls.of(kind, **{k: v for k, v in good.items() if k != "kind"})

    @property
    def sink(self) -> float:
        """Phần hạ PCB xuống jig."""
        return max(0.0, self.pcb - self.proud) if self.kind == CARRIER else 0.0

    @property
    def wall(self) -> float:
        return MATERIALS.get(self.material, 2.5) * self.radius

    @property
    def high_limit(self) -> float:
        """Jig in thiếc: linh kiện cao hơn mức này thì hốc cố định không đủ khe đáy."""
        return self.depth - self.floor_gap


@dataclass
class Issue:
    level: str
    text: str
    spots: list = field(default_factory=list)       # hình cần tô trên khung xem (toạ độ jig)


@dataclass
class Pocket:
    depth: float
    region: object
    heights: tuple = ()             # (thấp nhất, cao nhất) của nhóm
    count: int = 0


@dataclass
class Stop:
    """Miếng chữ L rời ở 1 góc. seat = chỗ khoét trên tấm jig cho miếng này chìm xuống."""
    shape: Polygon
    holes: list
    seat: object = None


@dataclass
class Jig:
    params: Params
    board: Board                    # đã dời / lật về toạ độ jig
    down: str
    plate: Polygon
    pockets: list[Pocket]           # nông trước; các hốc có thể chồng lên nhau, chỗ chồng lấy bậc sâu hơn
    windows: object                 # vùng khoét thủng tránh chân cắm
    seat: object = None             # hốc hạ PCB
    stops: list[Stop] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    items: list = field(default_factory=list)       # [(hình, chiều cao hoặc None, Comp hoặc None)] phải tránh
    lost: list = field(default_factory=list)        # cụm pad không rõ linh kiện
    missing: list[Comp] = field(default_factory=list)
    support: float = 1.0            # phần diện tích PCB còn được jig đỡ
    name: str = ""

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.level == ERROR]


# ------------------------------------------------------------------ gom chiều cao
def group_heights(heights, tol: float = 0.5) -> list[tuple[float, float]]:
    """Các nhóm (thấp nhất, cao nhất): ít nhóm nhất mà mỗi nhóm chênh không quá tol (đúng bằng tol vẫn được), cố chia đủ 3
    nhóm khi có từ 3 chiều cao khác nhau trở lên."""
    hs = sorted({_up(h) for h in heights if h >= LOW})
    groups: list[list[float]] = []
    for h in hs:
        if groups and h - groups[-1][0] <= tol + 1e-9:
            groups[-1].append(h)
        else:
            groups.append([h])
    while len(groups) < min(3, len(hs)):
        k = max(range(len(groups)), key=lambda i: (len(groups[i]) > 1, groups[i][-1] - groups[i][0]))
        g = groups[k]
        cut = max(range(1, len(g)), key=lambda i: g[i] - g[i - 1])      # tách ở chỗ hở nhiều nhất
        groups[k:k + 1] = [g[:cut], g[cut:]]
    return [(g[0], g[-1]) for g in groups]


def _up(v: float) -> float:
    """Làm tròn lên 0.01 để tên layer gọn mà không bao giờ nông hơn."""
    return math.ceil(v * 100 - 1e-6) / 100


# ------------------------------------------------------------------ vùng tránh
def _grow(shape, gap: float, r: float):
    """Nới hình ra `gap`, mọi góc lồi có bán kính ≥ r. gap < r thì góc bo R sẽ lấn vào góc linh kiện: phình cạnh ra vừa đủ để
    góc vẫn còn khe."""
    out = []
    for p in polygons(shape):
        if gap >= r:
            out.append(_buf(p, gap))
            continue
        inner = shapely.maximum_inscribed_circle(p).length
        least = min(gap, SIDE_MIN + 0.1)
        e = max(0.0, min(r - gap, (r - least) / math.sqrt(2), 0.98 * inner))
        big = _buf(p.buffer(-e, join_style=2), r)
        out.append(big if big.buffer(1e-3).contains(p.buffer(0.9 * least)) else _buf(p, r))
    return union(out)


def _buf(g, d: float):
    """Nới (d > 0) / thu (d < 0), bỏ các đỉnh thừa: nới nhiều lần liên tiếp thì số đỉnh tăng gấp nhiều lần và chậm theo."""
    return g.buffer(d, QS).simplify(0.004)


def _smooth(region, r: float, wall: float):
    """Lấp khe và thành mỏng hơn `wall`, bo mọi góc ≥ r, bỏ đảo nhỏ. Kết quả luôn chứa trọn `region`."""
    return _mill(region, [], r, wall)[0] if not region.is_empty else region


def _mill(raw, extra: list, r: float, wall: float):
    """(hốc phay được chứa trọn `raw`, các đường dao đã thêm). `extra`: chỗ muốn phay thêm, không bắt buộc phủ kín.

    Nới rồi thu (lấp khe, bo góc lõm), sau đó thu rồi nới (chỉ giữ phần dao vào được). Chỗ thắt mà dao không lọt qua sẽ để lại
    mũi nhọn hoặc thành mỏng: cho hẳn 1 đường dao băng qua chỗ thắt (`_passes`) rồi làm lại, tới khi hết chỗ thắt."""
    raw, rc, tool = raw.simplify(0.004), max(r, wall / 2), r - 0.01
    region = union([raw, *extra]) if extra else raw
    extra = list(extra)
    for _ in range(8):
        full = _buf(_buf(region, rc), -rc)
        center = full.buffer(-tool, QS).simplify(0.001)          # nơi tâm dao tới được
        out = _buf(center, tool)
        more = _passes(full, center, out, r, wall)
        if not more:
            break
        extra += more
        region = union([region, *more])
    if raw.difference(out.buffer(0.02, 2)).area > 0.01:
        out = union([out, raw])
    return union([Polygon(p.exterior, [h for h in p.interiors if Polygon(h).area >= wall * wall]) for p in polygons(out)]), extra


def _hollow(raw, done, r: float, wall: float):
    """Vùng phải tránh `raw` -> hốc phay được. Nằm sát hốc sâu hơn / cửa sổ thủng (`done`) thì thành mỏng và mũi nhọn ở giữa 2 chỗ
    được phay thông, bo tròn. Nét chỉ thò vào trong `done` ở đúng chỗ đó, không chạy men theo mép của nó: 2 nét gần trùng nhau vừa
    khó phay vừa làm STEP dựng sai."""
    if raw.is_empty:
        return raw
    region, extra = _mill(raw, [], r, wall)
    near = done.intersection(box(*raw.bounds).buffer(wall + 4 * r))
    for _ in range(3):
        if near.is_empty:
            break
        both = union([region, near])
        thin = _buf(_buf(both, wall / 2), -wall / 2).difference(both)
        thin = [g for g in polygons(thin) if g.area > 0.03 and g.distance(region) < 0.01 and g.distance(near) < 0.01]
        if not thin:
            break
        for g in thin:
            around = g.buffer(2 * r + 0.2, 4)                   # lấn sang 2 bên đủ 1 đường dao, hẹp hơn thì dao không vào được
            extra += [g, around.intersection(both)]
            line = shapely.shortest_line(region.intersection(around), near.intersection(around))
            if line.length > 0.05:                              # 2 chỗ chưa chạm nhau: cho 1 đường dao băng qua chỗ hẹp nhất
                (x0, y0), (x1, y1) = line.coords
                ux, uy = (x1 - x0) / line.length * r, (y1 - y0) / line.length * r
                extra.append(LineString([(x0 - ux, y0 - uy), (x1 + ux, y1 + uy)]).buffer(r + 0.03, QS))
        region, extra = _mill(raw, extra, r, wall)              # làm lại từ hình gốc: làm trơn chồng lên nhau thì khe hở hao dần
    return _tidy(region, raw, done, r)


def _tidy(region, raw, done, r: float):
    """Bỏ phần nét chạy trong chỗ đã phay sâu hơn, chỉ để nét lấn vào đủ 1 đường dao. Nét nông (kể cả nét đảo) mà nằm gọn trong hốc
    sâu thì nhất định phải bỏ: phần mềm đọc nét kiểu đó là bậc GIỮ LẠI (model._find_steps)."""
    if done.is_empty or region.is_empty:
        return region
    left = [g for g in polygons(region.difference(done)) if g.area > 0.02]      # phần thật sự phải phay ở bậc này
    if not left:
        return Polygon()
    region = _buf(_buf(union(left).buffer(2 * r + 0.3, 8).intersection(region), 0.01 - r), r - 0.01)
    lost = raw.difference(union([region, done]).buffer(0.02, 2))
    if lost.area > 0.01:                                        # chỗ dao không vào hết (linh kiện sát mép PCB) vẫn phải tránh
        region = union([region, raw.intersection(lost.buffer(2 * r))])
    zone = done.buffer(0.03)
    shapely.prepare(zone)
    return union([Polygon(g.exterior, [h for h in g.interiors if not zone.covers(Polygon(h))])
                        for g in polygons(region) if not zone.covers(Polygon(g.exterior))])


def _passes(full, center, out, r: float, wall: float) -> list:
    """Đường dao nối 2 phía của từng chỗ thắt: theo đoạn ngắn nhất giữa 2 vùng tâm dao ở 2 bên."""
    reach, more, seen = wall + 2 * r + 0.1, [], []
    roomy = full.buffer(1e-2, 2)
    shapely.prepare(roomy)
    for g in polygons(full.difference(out.buffer(2e-3, 2))):
        if g.area < 2e-3:
            continue
        at = g.representative_point()
        if any(at.distance(m) < 0.05 for m in seen):
            continue
        near = polygons(center.intersection(at.buffer(reach, 8)))
        for i in range(len(near)):
            for k in range(i):
                line = shapely.shortest_line(near[i], near[k])
                if 1e-3 < line.length <= reach and line.distance(at) < reach / 2 and roomy.covers(line):
                    more.append(line.buffer(r + 0.03, QS))
                    seen.append(line)
    return more


def choose_down(board: Board) -> str:
    """Mặt ít linh kiện (không tính linh kiện thấp dưới 0.1). Bằng nhau thì BOT."""
    n = {s: sum(c.side == s and (c.height is None or c.height >= LOW) for c in board.comps) for s in (TOP, BOT)}
    if not any(n.values()):
        n = {s: len(board.pads.get(s, [])) for s in (TOP, BOT)}
    return TOP if n[TOP] < n[BOT] else BOT


def suggest_plate(board: Board, p: Params) -> tuple[float, float, float]:
    """Cỡ phôi gợi ý: chừa quanh panel đủ chỗ cho miếng chữ L / thành hốc, chẵn 5 mm. Người dùng sửa theo từng đơn."""
    x0, y0, x1, y1 = board.outline.bounds
    rim = p.stop_wide + 7 if p.kind == CORNER else 15
    up5 = lambda v: 5 * math.ceil((v + 2 * rim) / 5 - 1e-9)  # noqa: E731
    return up5(x1 - x0), up5(y1 - y0), 10.0 if p.kind == PRINT else 5.0


def _seat(outline: Polygon, r: float):
    """Hốc đặt PCB: viền PCB nới SEAT. Góc PCB nhọn hơn dao thì khoét thêm 1 lỗ thoát góc bán kính r, PCB vẫn lọt hết góc."""
    seat = outline.buffer(SEAT, join_style=2)
    reach = seat.buffer(-r, QS).buffer(r, QS)                   # phần dao chạy tới
    dots = []
    for g in polygons(seat.difference(reach.buffer(0.02))):
        q = max((Point(c) for c in g.exterior.coords), key=reach.distance)
        d = reach.distance(q)
        if d < 0.4 * SEAT:                                      # dao lẹm chưa tới PCB: khỏi khoét
            continue
        near = shapely.shortest_line(q, reach).coords[1]
        u = np.subtract(near, q.coords[0]) / d
        dots.append(Point(np.add(q.coords[0], u * r)).buffer(r, 32))
    for g in polygons(outline.difference(union([reach, *dots]).buffer(-0.03)).buffer(0.01)):
        if g.area > 0.02:                                       # tai PCB hẹp hơn dao: nới vừa đủ cho dao chạy qua
            t = min(0.9 * shapely.maximum_inscribed_circle(g).length, 0.65 * r)
            dots.append(g.buffer(-t, join_style=2).buffer(r, QS))
    if not dots:
        return reach
    return union([reach, *dots]).buffer(0.5, QS).buffer(-0.5, QS)     # chỗ vòng thoát gặp thành: không để mũi nhọn


def _stop_shape(p: Params) -> tuple[Polygon, list]:
    """Miếng chữ L của góc phải trên, gốc = góc PCB (đã kể khe SEAT). Góc ngoài bo lớn hơn dao 1 chút để hốc ngồi của nó phay được."""
    a, b = p.stop_len, p.stop_wide
    ell = union([box(0, -a, b, b), box(-a, 0, b, b)])
    r = min(p.radius, 0.45 * b)
    ell = ell.buffer(-r, join_style=2).buffer(r, QS)
    notch = Point(0, 0).buffer(r, 32)                                       # góc PCB vuông không chạm góc trong chữ L
    ell = ell.difference(notch).buffer(-0.5, QS).buffer(0.5, QS)
    far = a - max(4.0, b / 2)
    return max(polygons(ell), key=lambda g: g.area), [(b / 2, -far), (-far, b / 2)]


def _stops(pcb: Polygon, p: Params) -> list[Stop]:
    shape, holes = _stop_shape(p)
    x0, y0, x1, y1 = pcb.bounds
    out = []
    for n, (x, y) in enumerate(((x1 + SEAT, y1 + SEAT), (x0 - SEAT, y1 + SEAT), (x0 - SEAT, y0 - SEAT), (x1 + SEAT, y0 - SEAT))):
        c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[n]
        m = (c, -s, s, c, x, y)
        out.append(Stop(affinity.affine_transform(shape, m), [(c * u - s * v + x, s * u + c * v + y) for u, v in holes]))
    return out


# ------------------------------------------------------------------ dựng jig
def build(board: Board, params: Params, lost: dict | None = None, name: str = "") -> Jig:
    """lost: pad không thuộc linh kiện nào của từng mặt (pcb_match.fill_bodies)."""
    p = params
    down = p.down or choose_down(board)
    x0, y0, x1, y1 = board.outline.bounds
    length, width, thick = (v or s for v, s in zip((p.length, p.width, p.thick), suggest_plate(board, p)))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    sx = -1 if down == TOP else 1                       # mặt TOP úp xuống: nhìn từ trên jig thấy mạch lật gương
    m = (sx, 0, 0, 1, length / 2 - sx * cx, width / 2 - cy)
    at = lambda g: affinity.affine_transform(g, m)  # noqa: E731
    here = Board(at(board.outline), [c.moved(m) for c in board.comps], {s: [at(g) for g in v] for s, v in board.pads.items()},
                 [type(h)(at(h.shape), h.d, h.plated) for h in board.holes], board.boards, board.name, board.kind, list(board.notes))
    jig = Jig(p, here, down, box(0, 0, length, width), [], Polygon(), name=name or board.name)
    jig.params = Params(**{**p.__dict__, "length": length, "width": width, "thick": thick})
    p = jig.params
    jig.issues = [Issue(lv, t) for lv, t in board.notes]
    _collect(jig, {s: [at(g) for g in v] for s, v in (lost or {}).items()})
    _pockets(jig)
    _check(jig)
    order = {ERROR: 0, WARNING: 1, INFO: 2}
    jig.issues.sort(key=lambda i: order[i.level])
    return jig


def _collect(jig: Jig, lost: dict):
    """Những gì phải tránh ở mặt úp xuống, và những gì còn thiếu dữ liệu."""
    p, down = jig.params, jig.down
    # điểm định vị, lỗ bắt vít, điểm đo: thư viện để chiều cao trống hoặc gần 0
    mine = [c for c in jig.board.comps if c.side == down and not (c.height is not None and c.height < LOW)
            and not (c.height is None and NOT_PART.match(c.ref))]
    later = [c for c in mine if c.body is None and down in jig.board.pads]
    nowhere = [c for c in mine if c.body is None and down not in jig.board.pads]
    mine = [c for c in mine if c.body is not None]
    jig.items = [(c.body, None if c.height is None else _up(c.height), c) for c in mine]
    names = lambda cs, n=12: ", ".join(sorted({c.ref for c in cs})[:n]) + (" …" if len({c.ref for c in cs}) > n else "")  # noqa: E731
    if later:
        jig.issues.append(Issue(INFO, tr("Không có pad kem hàn nên coi là linh kiện cắm sau SMT, không tránh thân: {list}.",
                                         list=names(later))))
    if nowhere:
        jig.missing += nowhere
        jig.issues.append(Issue(ERROR, tr("Chưa biết dài × rộng của {n} mã (Gerber không có lớp kem hàn mặt {s}): nhập vào bảng "
                                          "linh kiện.", n=len({c.key for c in nowhere}), s=SIDE_NAMES[down]),
                                [Point(c.x, c.y).buffer(1) for c in nowhere]))
    blank = [c for c in mine if c.height is None]
    if blank:
        jig.missing += blank
        kinds = len({c.key for c in blank})
        if p.kind != PRINT:
            jig.issues.append(Issue(ERROR, tr("{n} mã chưa có chiều cao ({c} linh kiện): nhập vào bảng linh kiện.", n=kinds,
                                              c=len(blank)), [c.body for c in blank]))
        elif not p.low_ok:
            jig.issues.append(Issue(ERROR, tr("{n} mã chưa có chiều cao ({c} linh kiện). Nhập chiều cao, hoặc kiểm tra rồi tích "
                                              "ô xác nhận không con nào cao quá {h} mm.", n=kinds, c=len(blank), h=fmt(p.high_limit)),
                                    [c.body for c in blank]))
    if jig.board.kind == "gerber" and down not in jig.board.pads:
        jig.issues.append(Issue(WARNING, tr("Chưa có Gerber kem hàn mặt {s} (mặt úp xuống jig): không soát được linh kiện bị sót trong "
                                            "pick and place.", s=SIDE_NAMES[down])))
    pads = lost.get(down, [])
    jig.lost = clusters(pads)
    if jig.lost:
        h = p.lost_height or None
        jig.items += [(g, h, None) for g in jig.lost]
        if p.lost_height:
            jig.issues.append(Issue(INFO, tr("{n} cụm pad không rõ linh kiện được tính cao {h} mm.", n=len(jig.lost),
                                             h=fmt(p.lost_height)), list(jig.lost)))
        else:
            text = tr("{n} cụm pad có kem hàn mà không có linh kiện nào trong pick and place: có thể linh kiện bị SÓT trong file.",
                      n=len(jig.lost))
            if p.kind == PRINT:
                text += " " + tr("Đã khoét tránh luôn; hãy kiểm không con nào cao quá {h} mm.", h=fmt(p.high_limit))
            else:
                text += " " + tr("Nhập chiều cao cho các pad này ở ô bên dưới.")
            jig.issues.append(Issue(WARNING if p.kind == PRINT else ERROR, text, list(jig.lost)))


def _pin_shapes(jig: Jig) -> list:
    """Chân cắm thò xuống phía jig: của linh kiện nằm ở mặt kia (ODB++), hoặc lỗ mạ đủ to (Gerber không nói lỗ nào có chân)."""
    p = jig.params
    if not p.pins:
        return []
    if jig.board.kind == "odb":
        return [Point(x, y).buffer(max(d, 0.5) / 2, 12) for c in jig.board.comps
                if c.side == OTHER[jig.down] and not (c.height is not None and c.height < LOW) for x, y, d in c.pins]
    return [h.shape for h in jig.board.holes if h.plated is not False and h.d >= p.pin_min]


def _pockets(jig: Jig):
    p = jig.params
    pcb = jig.board.outline
    seat = pcb.buffer(SEAT, join_style=2) if p.kind == CARRIER else None
    jig.seat = _seat(pcb, p.radius) if p.kind == CARRIER else None
    known = [h for _, h, _ in jig.items if h is not None]
    if p.kind == PRINT:
        levels = [(p.depth, 0.0, p.high_limit)]
        levels += [(_up(hi + p.floor_gap), lo, hi) for lo, hi in group_heights([h for h in known if h > p.high_limit + 1e-9], p.tol)]
        if not jig.items:
            levels = []
    else:
        levels = [(_up(p.sink + hi + p.floor_gap), lo, hi) for lo, hi in group_heights(known, p.tol)]
        if not levels and jig.items:                    # chưa có chiều cao nào: vẽ tạm cho người dùng thấy vùng
            levels = [(_up(p.sink + 1.0 + p.floor_gap), 0.0, 1.0)]
    grown = {id(g): _grow(g, p.gap, p.radius) for g, _, _ in jig.items}
    pins = _pin_shapes(jig)
    # hàng chân cắm: lấp thêm cho mép cửa sổ thẳng, không lượn sóng theo từng chân
    windows = _smooth(union([_grow(g, p.pin_gap, p.radius) for g in pins]), p.radius, max(p.wall, 8.0)) if pins else Polygon()
    # cửa sổ vòng kín quanh 1 mảng jig thì cắt xong mảng đó rơi ra: khoét bỏ luôn
    islands = [Polygon(h) for w in polygons(windows) for h in w.interiors]
    if islands:
        windows = union([Polygon(w.exterior) for w in polygons(windows)])
        jig.issues.append(Issue(INFO, tr("{n} mảng jig nằm lọt giữa cửa sổ tránh chân cắm, cắt xong sẽ rơi ra nên đã khoét bỏ luôn.",
                                         n=len(islands)), islands))
    top = levels[-1][2] if levels else 0.0
    done = windows                                      # những chỗ đã phay sâu hơn bậc đang xét
    for depth, lo, hi in reversed(levels):              # từ sâu tới nông, mỗi bậc chỉ vẽ cho linh kiện của bậc đó
        # chưa biết chiều cao thì tạm coi cao nhất (có báo đỏ)
        high = [h if h is not None else (top if p.kind != PRINT else 0.0) for _, h, _ in jig.items]
        mine = [g for (g, _, _), h in zip(jig.items, high) if lo - 1e-9 <= h <= hi + 1e-9]
        region = _hollow(_clip(union([grown[id(g)] for g in mine]), seat, mine, p), done, p.radius, p.wall)
        done = union([done, region])
        jig.pockets.insert(0, Pocket(depth, region, (lo, hi), len(mine)))
    jig.pockets = [k for k in jig.pockets if not k.region.is_empty]
    jig.windows = windows
    cut = union([k.region for k in jig.pockets] + [windows])
    if p.kind == CORNER:
        jig.stops = _stops(pcb, p)
        for s in jig.stops:                             # hở đều 0.1, lấp khe thoát góc cho dao chạy gọn
            s.seat = _hollow(_buf(_buf(s.shape, p.radius), 0.1 - p.radius), cut, p.radius, p.wall)
    jig.support = pcb.intersection(jig.plate).difference(cut).area / max(pcb.area, 1e-9)


def _clip(raw, seat, bodies, p: Params):
    """Jig hạ PCB: hốc tránh không ăn vào thành định vị PCB, trừ chỗ linh kiện nhô ra khỏi mép PCB."""
    if seat is None or raw.is_empty or seat.contains(raw):
        return raw
    inside = raw.intersection(seat)
    inside = _buf(_buf(inside, -p.radius + 1e-3), p.radius - 1e-3).intersection(seat)
    ok = inside.buffer(1e-3)
    shapely.prepare(ok)
    return union([inside] + [_grow(g, p.gap, p.radius) for g in bodies if not ok.covers(g.buffer(0.1))])


# ------------------------------------------------------------------ soát
def _check(jig: Jig):
    p, add = jig.params, jig.issues.append
    _verify(jig)
    for k in jig.pockets:
        rest = p.thick - k.depth
        if rest <= 0:
            add(Issue(ERROR, tr("Hốc sâu {d} mm xuyên thủng phôi dày {t}: tăng độ dày phôi.", d=fmt(k.depth), t=fmt(p.thick)),
                      polygons(k.region)))
        elif rest < FLOOR_MIN - 1e-9:
            add(Issue(WARNING, tr("Hốc sâu {d} mm: đáy chỉ còn {r} mm, nên khoét thủng hoặc tăng độ dày phôi.", d=fmt(k.depth),
                                  r=fmt(rest)), polygons(k.region)))
    if p.kind != PRINT and p.pcb <= p.proud:
        add(Issue(ERROR, tr("Chưa nhập độ dày PCB.")))
    if jig.seat is not None and not jig.seat.buffer(-0.02).contains(jig.board.outline):
        add(Issue(ERROR, tr("PCB không lọt hết vào hốc đặt: viền PCB có góc quá nhọn so với góc bo R{r}.", r=fmt(p.radius)),
                  polygons(jig.board.outline.difference(jig.seat.buffer(-0.02)))))
    room = jig.plate.buffer(-2.0, join_style=2)
    cut = union([k.region for k in jig.pockets] + [jig.windows] + ([jig.seat] if jig.seat is not None else []))
    if not room.contains(jig.board.outline):
        add(Issue(ERROR, tr("Phôi {a} × {b} nhỏ hơn panel: sửa lại kích thước phôi.", a=fmt(p.length), b=fmt(p.width)),
                  [jig.board.outline]))
    elif not cut.is_empty and not room.contains(cut):
        add(Issue(WARNING, tr("Có hốc cách mép phôi dưới 2 mm: nên lấy phôi lớn hơn."), polygons(cut.difference(room))))
    thin = [g for g in polygons(cut.buffer(THIN / 2, 8).buffer(-THIN / 2, 8).difference(cut.buffer(0.02, 2))) if g.area > 0.05]
    if thin:
        add(Issue(WARNING, tr("Còn {n} chỗ thành mỏng hoặc mũi nhọn dưới {t} mm giữa các hốc: xem hình, nên sửa tay trên bản vẽ.", n=len(thin),
                              t=fmt(THIN)), thin))
    high = [(g, h, c) for g, h, c in jig.items if h is not None and h > MARK]
    over = [t for t in high if t[1] > (p.high_limit if p.kind == PRINT else WARN)]
    label = lambda ts: ", ".join(f"{c.ref if c else '?'} ({fmt(h)})" for _, h, c in sorted(ts, key=lambda t: -t[1])[:8]) + (  # noqa: E731
        " …" if len(ts) > 8 else "")
    if over and p.kind == PRINT:
        add(Issue(WARNING, tr("{n} linh kiện cao quá {h} mm, hốc {d} mm không đủ khe đáy nên đã khoét riêng sâu hơn: {list}.",
                              n=len(over), h=fmt(p.high_limit), d=fmt(p.depth), list=label(over)), [t[0] for t in over]))
    elif over:
        add(Issue(WARNING, tr("{n} linh kiện cao trên {h} mm, phải báo người phụ trách: {list}.", n=len(over), h=fmt(WARN),
                              list=label(over)), [t[0] for t in over]))
    if p.kind != PRINT and len(high) > len(over):
        rest = [t for t in high if t not in over]
        add(Issue(INFO, tr("{n} linh kiện cao trên {h} mm: {list}.", n=len(rest), h=fmt(MARK), list=label(rest)), [t[0] for t in rest]))
    if p.kind != PRINT and len(jig.pockets) > 5:
        add(Issue(INFO, tr("Có {n} bậc độ sâu vì chiều cao linh kiện trải rộng. Muốn ít bậc hơn thì tăng độ chênh trong 1 nhóm.",
                           n=len(jig.pockets))))
    guess = [(g, c) for g, _, c in jig.items if c is not None and c.source in LOOSE]
    if guess:
        names = sorted({c.key for _, c in guess})
        add(Issue(WARNING, tr("{n} mã mới chỉ tra được chiều cao theo loại vỏ: {list}. Cùng 1 vỏ vẫn có con cao hơn (tụ, cuộn cảm): kiểm "
                              "rồi bấm nút xác nhận dưới bảng.", n=len(names),
                              list=", ".join(names[:6]) + (" …" if len(names) > 6 else "")), [g for g, _ in guess]))
    rough = {c.key for _, _, c in jig.items if c is not None and c.by_pads}
    if rough:
        add(Issue(INFO, tr("{n} mã chưa có dài × rộng trong kho: đang lấy theo vùng pad. Linh kiện có thân to hơn pad (cổng nối, cuộn "
                           "cảm) thì nhập thêm dài × rộng.", n=len(rough))))
    if jig.support < SUPPORT_MIN:
        add(Issue(WARNING, tr("Jig chỉ còn đỡ {p} diện tích PCB. Giảm khe hở ngang, hoặc bỏ tích khoét thủng tránh chân cắm nếu lúc "
                              "gá chưa cắm linh kiện chân.", p=f"{jig.support:.0%}")))
    if p.kind == CORNER:
        _check_stops(jig)
    if not jig.items:
        add(Issue(INFO, tr("Mặt {s} không có linh kiện nào phải tránh.", s=SIDE_NAMES[jig.down])))


def _check_stops(jig: Jig):
    from .part3d_hole import SIZES
    p, add = jig.params, jig.issues.append
    clear, _, _, head, _ = SIZES[p.screw]
    cone = (head - clear[1]) / 2
    if p.stop_thick < cone + 0.3:
        add(Issue(ERROR, tr("Miếng chữ L dày {t} mm không đủ cho đầu ốc chìm {s} (cần từ {n} mm).", t=fmt(p.stop_thick), s=p.screw,
                            n=fmt(_up(cone + 0.3)))))
    if p.stop_wide < head + 1.5:
        add(Issue(ERROR, tr("Miếng chữ L rộng {w} mm quá hẹp cho ốc {s} (cần từ {n} mm).", w=fmt(p.stop_wide), s=p.screw,
                            n=fmt(_up(head + 1.5)))))
    if p.stop_thick < p.pcb - p.proud - 1e-9:
        add(Issue(WARNING, tr("Miếng chữ L dày {t} mm, mỏng hơn mức cần {n} mm: PCB nhô cao hơn {p} mm.", t=fmt(p.stop_thick),
                              n=fmt(p.pcb - p.proud), p=fmt(p.proud))))
    if not jig.plate.buffer(-1.0, join_style=2).contains(union([s.shape for s in jig.stops])):
        add(Issue(ERROR, tr("Miếng chữ L thò ra ngoài phôi: tăng dài, rộng phôi.")))
    cut = union([k.region for k in jig.pockets] + [jig.windows])
    bad = [s.shape for s in jig.stops if any(cut.distance(Point(h)) < 2.0 for h in s.holes)]
    if bad:
        add(Issue(WARNING, tr("Hốc tránh chạy sát lỗ ốc của miếng chữ L: kiểm lại vị trí ốc."), bad))
    edge = jig.board.outline.exterior
    loose = [s.shape for s in jig.stops if edge.distance(s.shape) > SEAT + 0.3 or
             edge.intersection(s.shape.buffer(SEAT + 0.1)).length < 0.6 * p.stop_len]
    if loose:
        add(Issue(WARNING, tr("Góc panel không vuông hoặc bị khuyết: miếng chữ L không ôm sát PCB, hãy chỉnh lại bằng tay."), loose))


def covers(jig: Jig, need: float):
    """Vùng đã hạ tới độ sâu `need` trở lên."""
    return union([k.region for k in jig.pockets if k.depth >= need - 1e-6] + [jig.windows])


def _need(jig: Jig, height: float | None) -> float:
    p = jig.params
    if height is None:
        return p.depth if p.kind == PRINT else 0.0
    return p.sink + height + p.floor_gap if p.kind != PRINT or height > p.high_limit else p.depth


def _verify(jig: Jig):
    """Từng linh kiện phải nằm trọn trong hốc đủ sâu. Đây là chốt chặn cuối: hốc vẽ kiểu gì cũng phải qua đây."""
    levels: dict[float, list] = {}
    for g, h, c in jig.items:
        levels.setdefault(round(_need(jig, h), 4), []).append((g, c))
    hit, tight = [], []
    for need, items in levels.items():
        zone = covers(jig, need)
        shapes = np.array([g for g, _ in items], dtype=object)
        shapely.prepare(zone)
        ok = shapely.covers(zone.buffer(1e-4), shapes) if not zone.is_empty else np.zeros(len(shapes), bool)
        gap = shapely.distance(shapes, zone.boundary) if not zone.is_empty else np.zeros(len(shapes))
        hit += [t for t, good in zip(items, ok) if not good]
        tight += [(t, d) for t, good, d in zip(items, ok, gap) if good and d < SIDE_MIN - 1e-6]
    refs = lambda ts: ", ".join(t[1].ref if t[1] else "?" for t in ts[:10]) + (" …" if len(ts) > 10 else "")  # noqa: E731
    if hit:
        jig.issues.append(Issue(ERROR, tr("CẤN: {n} linh kiện chưa nằm trọn trong hốc đủ sâu: {list}.", n=len(hit), list=refs(hit)),
                                [t[0] for t in hit]))
    if tight:
        jig.issues.append(Issue(WARNING, tr("{n} linh kiện cách thành hốc dưới {g} mm: {list}.", n=len(tight), g=fmt(SIDE_MIN),
                                            list=refs([t for t, _ in tight])), [t[0][0] for t in tight]))


# ------------------------------------------------------------------ ghi DXF
FRAME = {TOP: "TOP_SMD", BOT: "BOT_SMD"}                # tên kiểu lớp mạch in: phần mềm lờ đi khi đọc lại
COLORS = (3, 4, 30, 5, 6, 40, 150, 200)


SHORT = 0.2                 # mm – đoạn nét ngắn hơn thế thì gộp vào đoạn kế bên
LONG = 0.8                  # mm – đoạn thẳng dài hơn thế là cạnh thật: giữ nguyên hướng
CORNER_TURN = math.radians(40)      # gãy gắt hơn thế là góc thật, không làm trơn
KINK = math.radians(8)              # 2 cung nối nhau lệch hướng dưới mức này thì mắt và dao đều không thấy


def _loops(region, r: float = 0.0) -> list:
    """Các nét kín (viền ngoài, đảo): ('C', tâm, r) hoặc danh sách đỉnh (x, y, bulge) của đa tuyến có cung tròn thật.
    r: bán kính dao, góc trong hốc không được nhỏ hơn."""
    out = []
    for p in polygons(region):
        for n, ring in enumerate((p.exterior, *p.interiors)):
            segs = _segments(np.array(ring.coords)[:-1, :2])
            if not segs:
                continue
            if segs[0][0] == "C":
                out.append(segs[0])
                continue
            raw, want = _vertices(segs), Polygon(ring)
            ccw = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(raw, raw[1:] + raw[:1])) > 0       # khớp cung có thể đổi chiều nét
            inside = (1 if ccw else -1) * (-1 if n else 1)      # dấu bulge của góc trong hốc (n > 0: đảo)
            exact = [(*c[:2], 0.0) for c in ring.coords[:-1]]   # cổ hẹp mà khớp cung thì 2 bên đè lên nhau: giữ nguyên đa giác
            out.append(next((v for v in (_drop_short(_flow(raw, inside, r)), _drop_short(raw), raw) if _same(v, want)), exact))
    return out


def _segments(pts: np.ndarray) -> list:
    """Đa giác dày điểm -> ('L', a, b) / ('A', tâm, r, góc đầu, góc quét) / [('C', tâm, r)]. Cạnh thẳng thật được tách ra trước, chỉ
    các mẩu ngắn ở giữa mới gộp thành cung: gộp chung thì cạnh thẳng bị uốn cong theo góc bo bên cạnh."""
    from .step_loops import fit_loop, simplify_loop
    for _ in range(2):                                          # bỏ đỉnh trùng và đỉnh nằm giữa cạnh thẳng
        edge = np.roll(pts, -1, axis=0) - pts
        size = np.hypot(*edge.T)
        back = np.roll(edge, 1, axis=0)
        bend = np.abs(back[:, 0] * edge[:, 1] - back[:, 1] * edge[:, 0]) / np.maximum(np.roll(size, 1) * size, 1e-12)
        keep = (size > 1e-3) & ((bend > 1e-3) | ((back * edge).sum(axis=1) < 0))
        if keep.sum() < 3:
            return []
        pts = pts[keep]
    size = np.hypot(*(np.roll(pts, -1, axis=0) - pts).T)
    flat = (size > LONG) & (size > 3 * np.minimum(np.roll(size, 1), np.roll(size, -1)))
    ring = [tuple(v) for v in pts.tolist()]
    segs = [("L", a, b) for a, b in zip(ring, ring[1:] + ring[:1])]
    if not flat.any():
        return fit_loop(segs).segs
    at = int(np.argmax(flat))
    segs, flat = segs[at:] + segs[:at], np.roll(flat, -at)
    out, run = [], []
    for s, f in zip(segs + [None], [*flat, True]):
        if f:
            out += simplify_loop(run, closed=False) if len(run) > 2 else run
            run = []
            if s:
                out.append(s)
        else:
            run.append(s)
    return out


def _same(pts: list, want: Polygon) -> bool:
    """Nét sau khi làm trơn không tự cắt và không lệch nét gốc quá ~0.02 mm."""
    got = _flat(pts) if len(pts) >= 2 else Polygon()
    return got.is_valid and got.symmetric_difference(want).area < 0.02 * want.length


def _vertices(segs: list) -> list[tuple[float, float, float]]:
    out = []
    for s in segs:
        if s[0] == "L":
            out.append((s[1][0], s[1][1], 0.0))
            continue
        _, c, r, a0, sweep = s
        n = max(1, math.ceil(abs(sweep) / (math.pi / 2) - 0.12))
        out += [(c[0] + r * math.cos(a0 + sweep * k / n), c[1] + r * math.sin(a0 + sweep * k / n), math.tan(sweep / n / 4))
                for k in range(n)]
    return out


def _wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


def _flow(pts: list, inside: int = 1, r: float = 0.0) -> list:
    """Chỗ 2 cung nối nhau bị gãy nhẹ (do khớp cung) thì chỉnh 2 bên về cùng 1 hướng, đoạn đó thành 2 cung nối trơn. Góc thật (gãy
    gắt) và cạnh thẳng dài giữ nguyên; chỗ nào chỉnh xong sinh góc trong nhỏ hơn dao thì trả về như cũ."""
    n = len(pts)
    size, come, go, hard = [], [], [], []
    for (x0, y0, b), (x1, y1, _) in zip(pts, pts[1:] + pts[:1]):
        size.append(math.hypot(x1 - x0, y1 - y0))
        a = math.atan2(y1 - y0, x1 - x0)
        go.append(a - 2 * math.atan(b))                         # hướng lúc rời đầu đoạn / lúc tới cuối đoạn
        come.append(a + 2 * math.atan(b))
        hard.append(abs(b) < 1e-6 and size[-1] > LONG)

    def radius(p, q, b):
        return math.dist(p[:2], q[:2]) * (1 + b * b) / (4 * b * inside) if b * inside > 1e-6 else math.inf
    least = [min(0.97 * r, 0.97 * radius(pts[k], pts[(k + 1) % n], pts[k][2])) for k in range(n)]
    kink = [_wrap(go[k] - come[k - 1]) for k in range(n)]
    bend = [KINK < abs(v) <= CORNER_TURN and not (hard[k - 1] and hard[k]) for k, v in enumerate(kink)]
    while True:
        way = []                                                # (hướng tới, hướng rời) tại đầu đoạn k
        for k in range(n):
            # đoạn dài thì hướng đáng tin hơn
            t = 0.0 if hard[k - 1] else 1.0 if hard[k] else size[k] / (size[k - 1] + size[k])
            way.append((come[k - 1] + kink[k] * t,) * 2 if bend[k] else (come[k - 1], go[k]))
        out, undo = [], set()
        for k in range(n):
            m = (k + 1) % n
            if not (bend[k] or bend[m]):
                out.append(pts[k])
                continue
            new = _two_arcs(pts[k], way[k][1], pts[m], way[m][0])
            ends = [*new[1:], pts[m]] if new else []
            if not new or any(radius(u, w, u[2]) < least[k] for u, w in zip(new, ends)):
                undo |= {k, m}
            else:
                out += new
        if not undo:
            return out
        for k in undo:
            bend[k] = False


def _two_arcs(p0, a0: float, p1, a1: float) -> list | None:
    """Đi từ p0 (hướng a0) tới p1 (hướng a1) bằng 1 cung, không khớp thì 2 cung nối trơn."""
    vx, vy = p1[0] - p0[0], p1[1] - p0[1]
    chord, along = math.hypot(vx, vy), math.atan2(vy, vx)
    h0, h1 = _wrap(along - a0), _wrap(a1 - along)
    if chord < 1e-9 or max(abs(h0), abs(h1)) > 1.2:
        return None
    if abs(h0 - h1) < 0.02:                                     # lệch dưới ~1 độ: 1 cung là đủ
        return [(p0[0], p0[1], math.tan((h0 + h1) / 4))]
    ax, ay, bx, by = math.cos(a0), math.sin(a0), math.cos(a1), math.sin(a1)
    q, h = 2 * (1 - (ax * bx + ay * by)), vx * (ax + bx) + vy * (ay + by)       # |v - d(a + b)| = 2d
    den = h + math.sqrt(h * h + q * chord * chord)
    if den <= 1e-9:
        return None
    d = chord * chord / den
    mx, my = (p0[0] + p1[0] + d * (ax - bx)) / 2, (p0[1] + p1[1] + d * (ay - by)) / 2
    s0 = _wrap(math.atan2(my - p0[1], mx - p0[0]) - a0)
    s1 = _wrap(a1 - math.atan2(p1[1] - my, p1[0] - mx))
    return [(p0[0], p0[1], math.tan(s0 / 2)), (mx, my, math.tan(s1 / 2))]


def _drop_short(pts: list) -> list:
    """Bỏ đoạn ngắn hơn SHORT: đoạn sau bắt đầu sớm hơn 1 chút, giữ nguyên hướng tới ở cuối đoạn nên nét vẫn trơn."""
    pts, k = list(pts), 0
    while k < len(pts) and len(pts) > 3:
        a, b, c = pts[k], pts[(k + 1) % len(pts)], pts[(k + 2) % len(pts)]
        if math.dist(a[:2], b[:2]) >= SHORT:
            k += 1
            continue
        old = math.atan2(c[1] - b[1], c[0] - b[0]) + 2 * math.atan(b[2])        # hướng nét khi tới c
        turn = _wrap(2 * (old - math.atan2(c[1] - a[1], c[0] - a[0])))
        pts[k] = (a[0], a[1], math.tan(turn / 4) if abs(turn) > 1e-3 else 0.0)
        del pts[(k + 1) % len(pts)]
        k = max(0, k - 1)
    return pts


def _flat(pts: list) -> Polygon:
    out = []
    for (x0, y0, b), (x1, y1, _) in zip(pts, pts[1:] + pts[:1]):
        out.append((x0, y0))
        d = math.hypot(x1 - x0, y1 - y0)
        if abs(b) > 1e-6 and d > 1e-9:
            t = 4 * math.atan(b)
            r, n = d / (2 * math.sin(t / 2)), max(2, int(abs(t) / math.radians(5)) + 1)
            a = math.atan2(y1 - y0, x1 - x0) - t / 2 - math.pi / 2
            cx, cy = x0 - r * math.cos(a), y0 - r * math.sin(a)
            out += [(cx + r * math.cos(a + t * k / n), cy + r * math.sin(a + t * k / n)) for k in range(1, n)]
    return Polygon(out)


def layers(jig: Jig) -> dict[str, list]:
    """{tên layer: [hình]} của tấm jig."""
    p = jig.params
    out: dict[str, list] = {f"PHOI {fmt(p.thick)}": [jig.plate]}
    if jig.seat is not None:
        out[f"F{fmt(_up(p.sink))}"] = [jig.seat]
    if jig.stops:
        deep = _up(p.stop_thick - (p.pcb - p.proud))
        if deep > 0.02:                                 # chữ L dày hơn phần cần nhô: khoét chỗ ngồi cho nó chìm xuống
            out.setdefault(f"F{fmt(deep)}", []).extend(s.seat for s in jig.stops)
    for k in jig.pockets:
        out.setdefault(f"F{fmt(k.depth)}", []).append(k.region)
    thr = [jig.windows] if not jig.windows.is_empty else []
    if jig.stops:
        from .part3d_hole import SIZES
        thr += [Point(h).buffer(SIZES[p.screw][1] / 2, 32) for s in jig.stops for h in s.holes]
    if thr:
        out["THR"] = thr
    return {n: g if len(g) == 1 else [union(g)] for n, g in out.items()}         # cùng độ sâu mà chồng nhau thì thành 1 nét


def write_dxf(jig: Jig, path: str):
    """Tấm jig + khung linh kiện để đối chiếu. Jig chặn góc: thêm miếng chữ L và khung lapghep để xem cả bộ trên 3D."""
    import ezdxf
    p = jig.params
    doc = ezdxf.new("R2010")
    doc.units = 4                                       # mm
    msp = doc.modelspace()
    plate = layers(jig)
    tones = iter(COLORS * 4)
    for n in plate:
        color = 7 if n.startswith("PHOI") else 1 if n == "THR" else next(tones)
        doc.layers.add(n, color=color)
    for n, color in ((FRAME[jig.down], 8), ("BOARD_OUTLINE", 9)):
        doc.layers.add(n, color=color)

    done: dict[int, list] = {}                          # tấm jig vẽ 2 lần (chi tiết + khung lapghep): chỉ dựng nét 1 lần

    def draw(space, shapes: dict[str, list], dx=0.0, dy=0.0, plain=False):
        for layer, geoms in shapes.items():
            for g in geoms:
                if id(g) not in done:                   # plain: khung linh kiện, viền PCB – chỉ để đối chiếu, giữ đúng hình gốc
                    done[id(g)] = _loops(g, p.radius) if not plain else [
                        [(*c[:2], 0.0) for c in ring.coords[:-1]] for q in polygons(g) for ring in (q.exterior, *q.interiors)]
                for lp in done[id(g)]:
                    if lp[0] == "C":
                        space.add_circle((lp[1][0] + dx, lp[1][1] + dy), round(lp[2], 4), dxfattribs={"layer": layer})
                    else:
                        space.add_lwpolyline([(round(x + dx, 4), round(y + dy, 4), b) for x, y, b in lp], format="xyb", close=True,
                                             dxfattribs={"layer": layer})

    def text(s, x, y, h=5.0, layer="0"):
        msp.add_text(s, height=h, dxfattribs={"layer": layer, "insert": (x, y)})
    name = jig.name or "JIG"
    draw(msp, plate)
    draw(msp, {"BOARD_OUTLINE": [jig.board.outline]}, plain=True)
    for g, h, c in jig.items:
        draw(msp, {FRAME[jig.down]: [g]}, plain=True)
        x, y = (c.x, c.y) if c else (g.centroid.x, g.centroid.y)
        text(fmt(h) if h is not None else "?", x - 0.6, y - 0.3, 0.6, FRAME[jig.down])
    text(name, 0, -12)
    note = [tr(KINDS[p.kind]) + f" | {p.material} {fmt(p.length)} x {fmt(p.width)} x {fmt(p.thick)}",
            tr("Mặt {s} úp xuống jig, hình nhìn từ trên jig", s=SIDE_NAMES[jig.down]) + (f" | PCB {fmt(p.pcb)}" if p.pcb else ""),
            tr("Khe hở ngang {g}, góc bo R{r}, khe hở đáy {f}", g=fmt(p.gap), r=fmt(p.radius), f=fmt(p.floor_gap))]
    for n, s in enumerate(note):
        text(s, 0, p.width + 8 + 7 * (len(note) - 1 - n), 4)
    if jig.stops:
        _draw_stops(doc, msp, jig, draw, text, plate, name)
    doc.saveas(path)


def stop_layers(jig: Jig) -> dict[str, list]:
    """Miếng chữ L: lỗ xỏ ốc vát chìm đầu ốc. Đặt ở vị trí của miếng góc phải trên."""
    from .part3d_hole import SIZES
    p = jig.params
    clear, _, _, head, _ = SIZES[p.screw]
    s = jig.stops[0]
    return {f"PHOI {fmt(p.stop_thick)}": [s.shape],
            f"THR vat C{fmt(round((head - clear[1]) / 2, 2))}": [Point(h).buffer(clear[1] / 2, 32) for h in s.holes]}


def _draw_stops(doc, msp, jig: Jig, draw, text, plate, name):
    p = jig.params
    piece = stop_layers(jig)
    for n in piece:
        if n not in doc.layers:
            doc.layers.add(n, color=7 if n.startswith("PHOI") else 2)
    bx0, by0, bx1, by1 = jig.stops[0].shape.bounds
    right = p.length + 30
    draw(msp, piece, right - bx0, -by0)
    text("CHAN_L", right, -12)
    text(tr("4 miếng, ốc {s}: tấm jig khoan mồi {d} để ta rô", s=p.screw, d=_drill(p.screw)), right, by1 - by0 + 8, 4)
    # khung lắp ghép: mở bằng phần mềm là thấy cả bộ
    base = doc.blocks.new("JIG_BASE")
    draw(base, plate)
    ell = doc.blocks.new(f"CHAN_L_Z{fmt(p.pcb - p.proud)}")
    cx, cy = jig.board.outline.bounds[2] + SEAT, jig.board.outline.bounds[3] + SEAT
    draw(ell, piece, -cx, -cy)
    fx, fy = 0.0, p.width + 60
    msp.add_blockref(base.name, (fx, fy), dxfattribs={"layer": "0"})
    x0, y0, x1, y1 = jig.board.outline.bounds
    for n, (x, y) in enumerate(((x1 + SEAT, y1 + SEAT), (x0 - SEAT, y1 + SEAT), (x0 - SEAT, y0 - SEAT), (x1 + SEAT, y0 - SEAT))):
        msp.add_blockref(ell.name, (fx + x, fy + y), dxfattribs={"layer": "0", "rotation": 90 * n})
    if "lapghep" not in doc.layers:
        doc.layers.add("lapghep", color=7)
    msp.add_lwpolyline([(fx - 10, fy - 10), (fx + p.length + 10, fy - 10), (fx + p.length + 10, fy + p.width + 10),
                        (fx - 10, fy + p.width + 10)], close=True, dxfattribs={"layer": "lapghep"})
    text(f"{name}_LAP", fx - 10, fy - 20)


def _drill(screw: str) -> str:
    from .part3d_hole import SIZES
    return "Ø" + fmt(SIZES[screw][1])


def check_dxf(path: str, jig: Jig) -> list[str]:
    """Đọc lại file vừa ghi bằng chính phần đọc bản vẽ của phần mềm, đo độ sâu ở mép và tâm từng linh kiện. Trả về ký hiệu các
    linh kiện còn cấn (rỗng = đạt)."""
    from .batch import find_parts, part_model
    from .model import JigModel
    model = JigModel(path)
    if jig.stops:
        model = part_model(model, max(find_parts(model), key=lambda q: q.plate.area))
    bad = []
    pts, need, who = [], [], []
    for n, (g, h, c) in enumerate(jig.items):
        for poly in polygons(g):
            ring = np.array(poly.exterior.coords)[:-1]
            pts += [*ring.tolist(), list(poly.representative_point().coords[0])]
            need += [_need(jig, h)] * (len(ring) + 1)
            who += [n] * (len(ring) + 1)
    if not pts:
        return []
    got = model.depths_at(np.array(pts, float), "F")
    for n in sorted({w for w, d, q in zip(who, got, need) if not d >= q - 0.011}):
        c = jig.items[n][2]
        bad.append(c.ref if c else "?")
    return bad
