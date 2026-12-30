"""Lắp ghép: các block nằm trong khung chữ nhật layer 'lapghep' của file DXF.

Tên block:  <Mã bản vẽ>_Z<Chiều cao>  |  <Mã>_BASE (tấm nền)  |  <Mã>_CHOT_<Chiều cao> (linh kiện dạng trục)
  Chiều cao (mm): mặt trên của linh kiện so với mặt trên của tấm BASE (điểm cao nhất mặt trước, hốc đã phay
  không tính). 0 = ngang mặt; dương = nhô lên; âm = chìm xuống.
  Tách (nổ) trên mô phỏng được tự tính (_assign_layers): hướng lên / xuống theo phía không vướng tấm nền
  (người dùng đổi được), nấc theo THỨ TỰ XẾP CHỒNG chứ không theo khoảng cách; CHOT rút lên trên cùng.
  Tên cũ <Mã>_Tren<cấp>_<cao> / _Duoi<cấp>_<cao> vẫn đọc được, số cấp không còn dùng.
Bộ phụ ghép vào bộ chính: gom cả bộ phụ (gồm tấm BASE của nó) thành 1 block to '<tên>_Z<cao>', đặt đúng chỗ trong
  cùng khung. <cao> = mặt trên BASE bộ phụ so với mặt trên BASE bộ chính. Trong mỗi bộ, chiều cao linh kiện vẫn đo
  theo tấm BASE của chính nó (`AsmPart.tier`, `Assembly.tiers`).
Nội dung block là bản vẽ linh kiện (úp/ngửa đã chỉnh sẵn trong block); layer PHOI <dày> là chiều dày
(với chốt là chiều dài). Vị trí XY và góc xoay lấy thẳng từ hình học đặt trong khung.

Chiều cao trong tên block chỉ là chiều cao SƠ BỘ: block hình chiếu đứng 'HC_…' trong bản vẽ (xem
core/asm_views.py) luôn được ưu tiên. Tên sai quy tắc thì tạm đặt Tren1, đáy nằm trên mặt tấm BASE.
"""
from __future__ import annotations

import copy
import logging
import dataclasses
import datetime
import json
import math
import os
import re
from dataclasses import dataclass, field

import numpy as np
from shapely import affinity
from shapely.geometry import Polygon

from . import alias_memory, ignored, safe_file
from .groups import Tier, expand
from .asm_views import read_view_heights
from .batch import outer_plates
from .bom import (ExtraRow, drop_height, extra_from_json, extra_to_json, is_standard, own_height_tag,
                  part_code_of, strip_standard)
from .model import Issue, JigModel, LayerInfo, _entity_shapes
from .part_colors import PART_COLORS, part_rgb
from .naming_config import CompiledNaming, NamingConfig, _ensure_compiled, normalize
from .rules import parse_layer
from .block_attrs import material_attr, material_conflicts, match_material, qr_attr
from .materials import DENSITY_MAP, FALLBACK_DENSITY, PLASTIC, default_name, density_of
from .solid import PART_DENSITY, build_solid, mass_g, mesh_volume

MIN_OVERLAP = 0.01        # mm² – chồng lên nhau tối thiểu để tính là đỡ nhau
MIN_INTERFERE = 2.0       # mm³ – thể tích chạm nhau tối thiểu mới báo (bỏ sai số tạo lưới)
MIN_STACK = 0.5           # mm² – che nhau nhìn từ trên xuống tối thiểu mới coi là xếp chồng / vướng
TOUCH_GAP = 0.3           # mm – hở quá mức này với mọi chi tiết khác thì báo lơ lửng

_POS = re.compile(r"(BASE|CHOT|TREN(\d+)|DUOI(\d+))")
_NUMBER = re.compile(r"-?(?:\d+(?:\.\d+)?|\.\d+)")
_HEIGHT = re.compile(rf"[Zz]\s*({_NUMBER.pattern})")


@dataclass
class BlockName:
    code: str
    pos: str          # BASE | LAP (tên _Z<cao>) | TREN | DUOI | CHOT
    level: int
    gap: float        # mặt trên linh kiện so với mặt trên tấm BASE (mm)

    @property
    def label(self) -> str:
        return {"BASE": "BASE", "CHOT": "CHOT", "LAP": "Lắp"}.get(self.pos, f"{self.pos.title()}{self.level}")


def parse_block_name(name: str, cfg: CompiledNaming | NamingConfig | None = None) -> BlockName | None:
    """Đọc từ phải sang trái nên mã bản vẽ có dấu '_' bên trong vẫn đúng. Sai quy tắc -> None."""
    comp = _ensure_compiled(cfg)
    if tag := own_height_tag(name):      # 'kep_Z-10_H41': H chỉ ghi chú chiều cao linh kiện, giữ lại trong mã
        bn = parse_block_name(drop_height(name), comp)
        return dataclasses.replace(bn, code=bn.code + tag) if bn else None
    toks = strip_standard(name).split("_")          # 'lktc_' chỉ đánh dấu linh kiện tiêu chuẩn

    def pos_of(t: str):
        tn = normalize(t).replace(" ", "")
        if tn in comp.block_base:
            return "BASE", 0
        if tn in comp.block_chot:
            return "CHOT", 0
        if comp.block_tren_re and (m := comp.block_tren_re.fullmatch(tn)):
            return "TREN", int(m.group(1))
        if comp.block_duoi_re and (m := comp.block_duoi_re.fullmatch(tn)):
            return "DUOI", int(m.group(1))
        return None

    if len(toks) >= 2 and (r := pos_of(toks[-1])) and r[0] == "BASE":
        return BlockName("_".join(toks[:-1]), "BASE", 0, 0.0)
    if len(toks) >= 3 and _NUMBER.fullmatch(toks[-1].strip().replace(",", ".")):
        r = pos_of(toks[-2])
        if r and r[0] != "BASE" and (r[0] == "CHOT" or r[1] >= 1):
            return BlockName("_".join(toks[:-2]), r[0], r[1], float(toks[-1].strip().replace(",", ".")))
    if len(toks) >= 2 and (m := _HEIGHT.fullmatch(toks[-1].strip().replace(",", "."))):
        rest = toks[:-1]
        pin = len(rest) >= 2 and (r := pos_of(rest[-1])) and r[0] == "CHOT"
        return BlockName("_".join(rest[:-1] if pin else rest), "CHOT" if pin else "LAP", 0, float(m.group(1)))
    return None


@dataclass
class AsmPart:
    block: str
    bn: BlockName
    model: JigModel                # dùng chung giữa các lần chèn giống nhau
    verts: np.ndarray              # gốc tại góc phôi (dùng chung)
    tris: np.ndarray
    labels: list
    x0: float                      # góc phôi (thế giới) của lần chèn này
    y0: float
    plate: Polygon                 # viền phôi trong toạ độ thế giới
    T: float
    z0: float = 0.0
    z1: float = 0.0
    material: str = field(default_factory=default_name)   # tên trong danh sách vật liệu, chọn riêng từng linh kiện
    named: BlockName | None = None       # vị trí theo tên block (bn là vị trí đang dùng)
    shape: object = None                 # khối B-rep gốc (gốc tại góc phôi) nếu block tạo từ file STEP; model = None
    color: str = ""                      # màu người dùng chọn "#rrggbb", rỗng = tự động
    alias: str = ""                      # tên thay thế trong chú thích bản vẽ, rỗng = theo tên block
    shown: bool = True                   # false: người dùng bỏ tích -> ẩn trên 3D, không vào PDF / STEP lắp ráp
    handle: str = ""                     # handle của block chèn trong bản vẽ
    view_z: float | None = None          # đáy linh kiện theo hình chiếu đứng (so với đáy BASE), None = theo tên
    sheet: bool = False                  # tích 'In': xuất khung bản vẽ (chỉ linh kiện mã KTDxxxxxx-xx)
    side: str = ""                       # hướng tách người dùng chọn: "up" | "down", rỗng = tự xác định
    lift: int = 0                        # nấc tách: dương đi lên, âm đi xuống, 0 đứng yên (_assign_layers)
    own: int = 0                         # nấc tách trong riêng bộ của nó (bộ phụ: chưa kể độ dời cả bộ)
    mat_cad: str = ""                    # vật liệu ghi ở thuộc tính 'Vật-liệu' của block (core/block_attrs.py)
    mat_default: str = ""                # vật liệu mặc định (theo CAD / loại linh kiện); chọn khác thì lưu ghi đè
    tier: int = 0                        # thứ tự bộ trong Assembly.tiers: 0 = bộ chính, còn lại là bộ phụ
    big: tuple = ()                      # (tên, mã) các block to chứa nó, từ ngoài vào -> cụm con trong STEP lắp ráp

    @property
    def mass_g(self) -> float:
        return mass_g(self.volume, density_of(self.material))

    @property
    def name(self) -> str:
        return self.bn.code if self.bn.pos in ("BASE", "LAP") else f"{self.bn.code}_{self.bn.label}"

    @property
    def volume(self) -> float:
        # bảng BOM, khối lượng, khoá gộp dòng hỏi lại con số này hàng trăm lần mỗi thao tác: tính 1 lần cho mỗi lưới
        c = self.__dict__.get("_vol")
        if c is None or c[0] is not self.verts or c[1] is not self.tris:
            c = self.__dict__["_vol"] = (self.verts, self.tris, mesh_volume(self.verts, self.tris))
        return c[2]

    def local_bounds(self) -> tuple[np.ndarray, np.ndarray]:
        """(góc nhỏ nhất, góc lớn nhất) của lưới trong toạ độ riêng, nhớ theo lưới như `volume`."""
        c = self.__dict__.get("_box")
        if c is None or c[0] is not self.verts:
            c = self.__dict__["_box"] = (self.verts, self.verts.min(axis=0), self.verts.max(axis=0))
        return c[1], c[2]

    def world_verts(self) -> np.ndarray:
        return self.verts + np.array([self.x0, self.y0, self.z0])


@dataclass(frozen=True)
class PdfNote:
    """1 đoạn chữ người dùng ghi thêm lên trang PDF lắp ráp."""
    text: str
    x: float                          # góc trên-trái của chữ, theo phần bề rộng / chiều cao trang (0..1)
    y: float
    size: float = 5.0                 # chiều cao chữ hoa khi in (mm)


@dataclass
class Assembly:
    parts: list[AsmPart] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    read_issues: list[Issue] = field(default_factory=list)    # lỗi lúc đọc block, không đổi khi xếp lại
    ignored: list[Issue] = field(default_factory=list)        # người dùng bỏ qua (core/ignored.py)
    source: str = ""                                          # đường dẫn DXF
    tag: str = ""                                             # tên bộ khi bản vẽ có nhiều khung 'lapghep'
    interferences: list[tuple] = field(default_factory=list)  # [(block_a, block_b, vol, verts, tris)]
    sort: tuple[int, bool] | None = None                      # (cột, giảm dần) người dùng sắp bảng lần cuối
    order: list = field(default_factory=list)                 # linh kiện theo thứ tự đang hiện trên bảng
    row_order: list[str] = field(default_factory=list)        # thứ tự dòng BOM tự xếp (khoá '_part_keys'), rỗng = tự động
    apart: list[tuple[str, str]] = field(default_factory=list)    # thứ tự phân rã tự chọn: (mã cái ở ngoài, mã cái ở trong)
    sets: int = 1                                             # số bộ jig cần sản xuất
    ordered: str = ""                                         # ngày khách đặt đơn 'YYYY-MM-DD', '' = chưa điền
    delivery: str = ""                                        # ngày giao hàng, cùng dạng
    item_code: str = ""                                       # mã hạng mục tự ghi cho tiêu đề PDF, '' = tự lấy
    extra: list[ExtraRow] = field(default_factory=list)       # bảng phụ (xem core/bom.py)
    unread: str = ""                                          # file thông số đang bị chương trình khác giữ, chưa đọc được
    qr: str = ""                                              # nội dung khắc QR (thuộc tính 'QR' của block), '' = không có
    qr_typed: str = ""                                        # nội dung QR gõ trên giao diện, thắng chữ trong CAD; '' = theo CAD
    pdf_auto: bool = False            # bản vẽ này cố ý tự chọn góc, không lấy góc đã lưu chung (ui/pdf_style.saved_view)
    pdf_view: tuple | None = None     # góc nhìn hình trong PDF (xoay, nhìn từ trên xuống[, nghiêng hình] – độ), None = tự chọn
    pdf_notes: tuple[PdfNote, ...] = ()                       # chữ ghi thêm trên trang PDF
    tiers: list[Tier] = field(default_factory=lambda: [Tier()])    # bộ chính rồi tới các bộ phụ (core/groups.py)
    # nhiều hạng mục lắp vào nhau (core/asm_items.py)
    overview: tuple = ()                                      # bộ tổng thể: tên các hạng mục; chỉ để xem, không có BOM
    item_of: dict = field(default_factory=dict)               # bộ tổng thể: {thứ tự bộ: thứ tự hạng mục}
    main_item: bool = True                                    # hạng mục chính (giữ các dòng gõ tay của bảng phụ cũ)
    shared_from: str = ""                                     # hạng mục chưa có file thông số riêng thì đọc tạm file này
    tier_issues: list = field(default_factory=list)           # [(thứ tự bộ, lỗi lúc đọc block của bộ đó)]
    tier_qr: dict = field(default_factory=dict)               # {thứ tự bộ: nội dung QR}

    @property
    def errors(self):
        return [i for i in self.issues if i.level == "error"]

    @property
    def qr_text(self) -> str:
        """Nội dung QR đang dùng (in ra PDF): chữ gõ trên giao diện, để trống thì theo CAD."""
        return self.qr_typed or self.qr

    def only_shown(self) -> "Assembly":
        """Bản chỉ gồm linh kiện còn tích chọn (dùng khi xuất PDF / STEP); không ai bỏ tích thì trả chính nó."""
        if all(p.shown for p in self.parts):
            return self
        import dataclasses
        out = dataclasses.replace(self, parts=[p for p in self.parts if p.shown])
        out.__dict__["_hole_cache"] = self.__dict__.setdefault("_hole_cache", {})     # lỗ đã dò (core/hole_axes.py)
        return out

    @property
    def volume(self) -> float:
        return sum(p.volume for p in self.parts)

    @property
    def mass_g(self) -> float:
        """Khối lượng cả bộ, mỗi linh kiện tính theo vật liệu của nó."""
        return sum(p.mass_g for p in self.parts)

    @property
    def size(self) -> tuple[float, float, float]:
        """Kích thước bao ngoài cả bộ đã lắp (X, Y, Z), gồm cả khe hở và chốt."""
        if not self.parts:
            return 0.0, 0.0, 0.0
        at = [np.array([p.x0, p.y0, p.z0]) for p in self.parts]
        lo = np.min([p.local_bounds()[0] + o for p, o in zip(self.parts, at)], axis=0)
        hi = np.max([p.local_bounds()[1] + o for p, o in zip(self.parts, at)], axis=0)
        x, y, z = (float(v) for v in hi - lo)
        return x, y, z


def explode_layers(asm: Assembly) -> list[int]:
    """Nấc tách của từng linh kiện (xem _assign_layers)."""
    return [p.lift for p in asm.parts]


def explode_offsets(asm: Assembly, amount: float) -> list[float]:
    """Độ dời Z của từng linh kiện ở chế độ nổ (amount 0..1). BASE đứng yên, nấc N dời xa đúng N lần nấc 1."""
    x, y, z = asm.size
    step = max(0.0, amount) * max(z + 20, 0.45 * max(x, y))      # tấm rộng mà mỏng vẫn tách rõ
    return [k * step for k in explode_layers(asm)]


def block_model(base: JigModel, insert) -> JigModel:
    """Mô hình riêng cho nội dung 1 block (toạ độ thế giới tại chỗ đã chèn)."""
    m = copy.copy(base)
    m.layers = {k: dataclasses.replace(v) for k, v in base.layers.items()}
    m.overrides = dict(base.overrides)
    m.plate_hint = None
    m.shapes = {}
    m._laser_entities = []
    m._laser_cache = {}
    m.unread = {}
    m._line_cache = {}
    m._later = {}
    for ve in insert.virtual_entities():
        m.note_unread(ve, insert.dxf.layer if ve.dxf.layer == "0" else ve.dxf.layer)
        if ve.dxftype() in ("TEXT", "MTEXT"):
            if ve.dxf.layer == "0":
                ve.dxf.layer = insert.dxf.layer
            m._laser_entities.append(ve)
            continue
        for s in _entity_shapes(ve, insert.dxf.layer if ve.dxf.layer == "0" else None):
            m.shapes.setdefault(s.layer, []).append(s)
    for n in m.shapes:
        if n not in m.layers:
            m.layers[n] = LayerInfo(n, 7, parse_layer(n))
    m.analyze()
    return m


def _transform_key(ins):
    d = ins.dxf
    return (d.name, round(d.get("rotation", 0.0), 6), round(d.get("xscale", 1.0), 6),
            round(d.get("yscale", 1.0), 6), round(d.get("zscale", 1.0), 6),
            tuple(round(v, 6) for v in d.get("extrusion", (0, 0, 1))))


_FASTENER = re.compile(r"(^|-)(oc|vit|vt|vb|do|nut|screw|bolt|spring|loxo|daioc)(-|$)|lo-xo|dai-oc|chot-ep|chotep")


def is_fastener(block: str) -> bool:
    """Linh kiện tiêu chuẩn là ốc / vít / đai ốc / lò xo / bộ chốt ép."""
    tokens = re.split(r"[-_ ]+", normalize(strip_standard(block)).lower())
    return is_standard(block) and bool(_FASTENER.search("-".join(tokens)))


def default_material(block: str) -> str:
    """Vật liệu mặc định của linh kiện: tiêu chuẩn (lktc_) là Nhựa, riêng ốc / vít / đai ốc / lò xo / bộ chốt ép là SUS304;
    linh kiện gia công dùng vật liệu mặc định chung. Tên không có trong danh sách thì rơi về mặc định chung."""
    if not is_standard(block):
        return default_name()
    want = "SUS304" if is_fastener(block) else PLASTIC
    return want if want in DENSITY_MAP else default_name()


def build_assembly(base: JigModel) -> Assembly:
    """Đọc các block trong khung 'lapghep', xếp chiều cao Z theo quy tắc, kiểm tra lỗi lắp ghép."""
    asm = Assembly()
    add = asm.issues.append
    if base.asm_loose:
        add(Issue("warning", f"Khung 'lapghep' có {base.asm_loose} đối tượng không phải block, đã bỏ qua."))
    if not base.asm_inserts:
        add(Issue("error", "Khung 'lapghep' trống: không có block nào."))
        return asm

    cache: dict = {}
    inserts, groups, asm.tiers = expand(base.doc, base.asm_inserts, parse_block_name)
    for name, n in groups:
        add(Issue("info", f"Block cụm '{name}': tự mở lấy {n} linh kiện bên trong."))
    first: dict[str, int] = {}              # handle block ngoài cùng -> bộ (nhỏ nhất) nằm trong nó
    for _ins, handle, tier, inside in inserts:
        outer = inside[0][1] if inside else handle
        first[outer] = min(tier, first.get(outer, tier))
    qrs: list[str] = []                     # nội dung QR khác nhau của các block trong khung (thường chỉ 1)
    # QR thường ghi ở block cụm ngoài cùng (đuôi -BANVELAP), nên xem cả block ngoài trước khi mở cụm
    qr_of: dict[int, list[str]] = {}
    for ins, tier in [*((i, first.get(i.dxf.handle, 0)) for i in base.asm_inserts), *((i, t) for i, _h, t, _ in inserts)]:
        q = qr_attr(base.doc, ins)
        if q and q not in qrs:
            qrs.append(q)
        if q and q not in qr_of.setdefault(tier, []):
            qr_of[tier].append(q)
    asm.tier_qr = {t: " | ".join(q) for t, q in qr_of.items()}
    asm.qr = " | ".join(qrs)
    big = _big_blocks([inside for *_, inside in inserts])
    count = len(asm.issues)
    owner = 0
    for (ins, handle, tier, _inside), inside in zip(inserts, big):
        asm.tier_issues += [(owner, i) for i in asm.issues[count:]]
        count, owner = len(asm.issues), tier
        name = ins.dxf.name
        bn = parse_block_name(name)
        unnamed = bn is None
        if unnamed:
            add(Issue("warning", f"Block '{name}': tên không ghi vị trí lắp, tạm đặt lên trên tấm nền "
                                 "(chỉnh trên hình chiếu đứng hoặc sửa tên block)."))
            bn = BlockName(strip_standard(name), "LAP", 0, 0.0)
        linked = _step_part(base, ins, bn, cache, add)
        if linked is not None:
            linked.handle, linked.tier, linked.big = handle, tier, inside
            linked.mat_cad = material_attr(base.doc, ins)
            if unnamed:
                _sit_on_base(linked)
            asm.parts.append(linked)
            continue
        key = _transform_key(ins)
        hit = cache.get(key)
        ix, iy, _ = ins.ocs().to_wcs(ins.dxf.insert)
        if hit is None:
            m = block_model(base, ins)
            if m.plate is None:
                add(Issue("error", f"Block '{name}': không có viền phôi (layer 'PHOI <dày>') nên không dựng được.",
                          kind="shape"))
                continue
            if len(outer_plates(m)) > 1:
                add(Issue("error", f"Block '{name}': có nhiều viền phôi, mỗi block chỉ được 1 linh kiện.", kind="shape"))
                continue
            if m.errors:
                add(Issue("warning", f"Block '{name}': bản vẽ còn {len(m.errors)} lỗi "
                                     "(xem khi xuất hàng loạt linh kiện), các nét lỗi bị bỏ qua."))
            v, t, lab = build_solid(m)
            x0, y0, _, _ = m.plate.bounds
            hit = cache[key] = (m, v, t, lab, ix, iy, x0, y0)
        m, v, t, lab, ix0, iy0, x0, y0 = hit
        dx, dy = ix - ix0, iy - iy0
        plate = affinity.translate(m.plate, dx, dy) if (dx or dy) else m.plate
        asm.parts.append(AsmPart(name, bn, m, v, t, lab, x0 + dx, y0 + dy, plate, float(m.thickness), named=bn,
                                 handle=handle, mat_cad=material_attr(base.doc, ins), tier=tier, big=inside))
        if unnamed:
            _sit_on_base(asm.parts[-1])

    asm.tier_issues += [(owner, i) for i in asm.issues[count:]]
    _pick_main(asm, add)
    _check_frame_edge(base, add)
    _check_duplicates(asm, add)
    _check_cad_material(asm, add, base.doc)
    asm.source = base.path
    asm.tag = getattr(base, "asm_set", "")
    finish_assembly(asm, base.view_inserts)
    return asm


def finish_assembly(asm: Assembly, view_inserts=None):
    """Các bước sau khi có linh kiện: vật liệu mặc định, thông số đã lưu, hình chiếu đứng, xếp chiều cao và kiểm lỗi.
    view_inserts None: `view_z` đã có sẵn (core/asm_items.py)."""
    asm.read_issues = list(asm.issues)
    for p in asm.parts:
        p.material = default_material(p.block)
    apply_cad_materials(asm)
    for p in asm.parts:
        p.mat_default = p.material
    load_positions(asm)
    alias_memory.recall(asm)
    if view_inserts is not None:
        read_view_heights(asm, view_inserts)
    restack(asm)


def _big_blocks(paths: list[tuple]) -> list[tuple]:
    """Từ các block cụm chứa mỗi linh kiện -> các block to thành cụm con trong STEP: cụm ngoài cùng và các bộ phụ nằm
    trong nó. Cụm nhỏ hơn không tách riêng; cụm bao trùm cả khung thì bỏ (chính là bộ lắp ráp)."""
    skip = 0
    while paths and all(len(p) > skip and p[skip] == paths[0][skip] for p in paths):
        skip += 1
    return [tuple(g[:2] for k, g in enumerate(p[skip:]) if not k or g[2]) for p in paths]


def _pick_main(asm: Assembly, add):
    """Bộ chính là bộ không ghi chiều cao. Mọi bộ đều ghi thì lấy bộ ghi _Z0; không có _Z0 thì báo lỗi, lấy bộ đầu."""
    if len(asm.tiers) > 1 and not any(p.tier == 0 and p.bn.pos == "BASE" for p in asm.parts):
        top = [k for k, t in enumerate(asm.tiers) if k and t.parent == 0]
        zero = [k for k in top if asm.tiers[k].gap == 0]
        main = (zero or top)[0]
        if len(top) > 1 and len(zero) != 1:
            add(Issue("error", f"Không rõ bộ nào là bộ chính, tạm lấy '{asm.tiers[main].name}': bộ chính không ghi "
                               "đuôi _Z<cao> ở tên block to."))
        order = [main, *(k for k in range(1, len(asm.tiers)) if k != main)]
        new = {k: n for n, k in enumerate(order)} | {0: 0}
        asm.tiers = [Tier(), *(dataclasses.replace(asm.tiers[k], parent=new[asm.tiers[k].parent]) for k in order[1:])]
        for p in asm.parts:
            p.tier = new[p.tier]
        asm.tier_issues = [(new[t], i) for t, i in asm.tier_issues]
        asm.tier_qr = {new[t]: " | ".join(dict.fromkeys(q for u, q in asm.tier_qr.items() if new[u] == new[t]))
                       for t in asm.tier_qr}
    for t in asm.tiers:
        t.cad = t.gap


def tier_code(t: Tier) -> str:
    """Tên bộ phụ không kèm chiều cao: 'BOPHU_Z25' -> 'BOPHU'."""
    bn = parse_block_name(t.name)
    return bn.code if bn else t.name


def _tier_keys(asm: Assembly):
    """Khoá lưu của từng bộ phụ: tên không kèm chiều cao + số thứ tự."""
    seen: dict[str, int] = {}
    for t in asm.tiers[1:]:
        code = tier_code(t)
        k = seen.get(code, 0)
        seen[code] = k + 1
        yield f"{code}#{k}", t


def set_tier_height(asm: Assembly, tier: Tier, z: float | None):
    """Đổi chiều cao cả bộ phụ (mặt trên BASE của nó so với mặt trên BASE bộ chứa nó); None = trở về theo bản vẽ."""
    tier.z = None if z is None or abs(z - tier.cad) < 1e-6 else float(z)
    tier.was = tier.cad
    restack(asm)


def _tier_shift(asm: Assembly, t: Tier) -> float:
    """Độ dời cả bộ phụ so với bản vẽ; bản vẽ đã đổi chiều cao từ lúc chỉnh tay thì bỏ số chỉnh tay."""
    if t.z is not None and abs(t.was - t.cad) > 0.005:
        note = Issue("warning", f"Bộ phụ '{t.name}': chiều cao trong bản vẽ đã đổi ({t.was:+g} → {t.cad:+g} mm), "
                                f"bỏ số đã chỉnh trên phần mềm ({t.z:+g} mm).")
        asm.read_issues.append(note)
        asm.issues.append(note)
        t.z = None
    asm.issues.append(Issue("info", f"Bộ phụ '{t.name}': mặt trên tấm BASE ở {t.height:+g} mm so với mặt trên tấm BASE "
                                    f"{'bộ chính' if not t.parent else repr(asm.tiers[t.parent].name)}"
                                    + ("." if t.z is None else f" (chỉnh trên phần mềm, bản vẽ ghi {t.cad:+g} mm).")))
    return t.height - t.cad


def _check_frame_edge(base: JigModel, add):
    """Block vắt ngang mép khung 'lapghep': tâm ngoài khung thì bị bỏ khỏi bộ (dễ sót linh kiện), tâm trong thì lòi ra."""
    here = [f for f in base.asm_frames if any(f.contains(c) for c in getattr(base, "asm_at", []))]
    for name, bb, inside in getattr(base, "asm_straddle", []):
        if not any(bb.intersects(f) for f in here):
            continue                                        # khung của bộ khác
        x, y = bb.centroid.x, bb.centroid.y
        if inside:
            add(Issue("warning", f"Block '{name}' lòi ra ngoài mép khung 'lapghep' (quanh {x:.0f}, {y:.0f}): "
                                 "kiểm tra khung có đủ rộng không.", where=(x, y)))
        else:
            add(Issue("error", f"Block '{name}' vắt ngang mép khung 'lapghep' nhưng tâm nằm ngoài khung "
                               f"(quanh {x:.0f}, {y:.0f}): KHÔNG được tính vào bộ lắp ghép.", where=(x, y)))


def _check_duplicates(asm: Assembly, add):
    """2 lần chèn cùng block ở cùng chỗ (chép đè nhầm): BOM đếm thừa số lượng."""
    seen: dict[tuple, int] = {}
    for p in asm.parts:
        t = asm.tiers[p.tier]                    # 2 bộ phụ giống nhau chồng thẳng cột, khác chiều cao: không phải trùng
        key = (p.block, *(round(float(v), 2) for v in p.plate.bounds), round(p.plate.area, 1), t.parent, t.gap)
        seen[key] = seen.get(key, 0) + 1
    for (block, x0, y0, *_), n in seen.items():
        if n > 1:
            add(Issue("error", f"Block '{block}' bị chèn trùng {n} lần cùng một chỗ (quanh {x0:.0f}, {y0:.0f}): "
                               "xoá bản thừa, nếu không BOM đếm thừa số lượng.", where=(x0, y0)))


def _check_cad_material(asm: Assembly, add, asm_doc=None):
    """Linh kiện gia công mã KTD… chưa ghi thuộc tính Vật-liệu trong CAD."""
    from .drawing_sheet import part_code
    missing = sorted({strip_standard(p.block) for p in asm.parts
                      if p.model is not None and part_code(p.block) and not p.mat_cad})
    if missing:
        more = f" (+{len(missing) - 8})" if len(missing) > 8 else ""
        add(Issue("warning", f"{len(missing)} linh kiện KTD chưa ghi thuộc tính Vật-liệu trong CAD (lệnh ABH): "
                             f"{', '.join(missing[:8])}{more}."))
    used = {p.block for p in asm.parts}
    for block, texts in material_conflicts(asm_doc).items() if asm_doc is not None else ():
        if block in used:
            add(Issue("warning", f"Block '{block}': các lần chèn ghi Vật-liệu khác nhau ({' / '.join(texts)}), "
                                 f"tạm lấy '{texts[0]}' – sửa cho giống nhau trong CAD."))


def apply_cad_materials(asm: Assembly):
    """Vật liệu mặc định lấy từ CAD (thuộc tính 'Vật-liệu' của block); linh kiện mã KTD hoặc khối STEP chưa ghi thì
    để trống (trừ ốc, đai ốc, bộ chốt ép: SUS304), block khác (tiêu chuẩn lktc_…) chưa ghi giữ vật liệu mặc định theo loại. Người dùng chọn khác trên bảng
    thì load_positions ghi đè (chỉ khi chữ trong CAD chưa đổi kể từ lúc chọn).
    Tên chưa có trong danh sách vẫn ghi nguyên lên BOM, khối lượng tính tạm và báo cảnh báo."""
    from .drawing_sheet import part_code
    unknown: dict[str, list[str]] = {}
    for p in asm.parts:
        if not p.mat_cad:
            if (p.model is None and not is_fastener(p.block)) or part_code(p.block):
                p.material = ""          # KTD (đã báo) / khối STEP chưa ghi: BOM để trống, không tự gán mặc định
            continue
        name = match_material(p.mat_cad)
        p.material = name or p.mat_cad
        if name is None:
            unknown.setdefault(p.mat_cad, []).append(p.block)
    for text, blocks in unknown.items():
        asm.read_issues.append(Issue(
            "warning", f"Vật liệu '{text}' (thuộc tính Vật-liệu của {', '.join(sorted(set(blocks)))}) chưa có trong "
                       f"danh sách (Cài đặt → Vật liệu): BOM ghi nguyên chữ, khối lượng tính tạm {FALLBACK_DENSITY:g} g/cm³."))


def _sit_on_base(p: AsmPart):
    """Tên không ghi chiều cao: đặt đáy linh kiện lên mặt tấm BASE (mặt trên cao hơn đúng chiều dày)."""
    p.bn = p.named = dataclasses.replace(p.bn, gap=float(p.T))


def _step_part(base: JigModel, ins, bn: BlockName, cache: dict, add) -> AsmPart | None:
    """Linh kiện lấy từ file 3D gốc nếu block được tạo từ file STEP; không được thì None (dựng theo 2D)."""
    from .step_part import find_step_file, load_step_part, place_step_part, placement_key, step_link
    link = step_link(base.doc, ins)
    if link is None:
        return None
    name = ins.dxf.name
    path = find_step_file(link[0], base.path)
    if path is None:
        add(Issue("error", f"Block '{name}': không tìm thấy file 3D '{link[0]}', dựng tạm theo hình 2D.", kind="shape"))
        return None
    try:
        key = ("STEP", path, link[1])
        if key not in cache:
            cache[key] = load_step_part(path, link[1])
        shape, verts, tris, outline, scaled = place_step_part(cache[key], ins)
    except Exception as e:
        add(Issue("error", f"Block '{name}': không đọc được file 3D ({e}), dựng tạm theo hình 2D.", kind="shape"))
        return None
    if scaled:
        add(Issue("warning", f"Block '{name}': bị phóng to/thu nhỏ trong CAD, khối 3D vẫn giữ kích thước thật."))
    x0, y0 = float(verts[:, 0].min()), float(verts[:, 1].min())
    # cùng file + cùng hướng/góc xoay -> dùng chung 1 khối + 1 lưới (STEP chỉ ghi 1 lần, các chỗ đặt khác nhau là bản
    # sao vị trí)
    placed = ("PLACED", *key, *placement_key(ins))
    if placed not in cache:
        cache[placed] = _shifted(shape, -x0, -y0, 0.0), verts - np.array([x0, y0, 0.0]), tris
    shape, verts, tris = cache[placed]
    return AsmPart(name, bn, None, verts, tris, [], x0, y0, outline,
                   cache[key].height, named=bn, shape=shape)


def _shifted(shape, x: float, y: float, z: float):
    from .step import _occ
    o = _occ()
    t = o["gp"].gp_Trsf()
    t.SetTranslation(o["gp"].gp_Vec(float(x), float(y), float(z)))
    return o["BRepBuilderAPI"].BRepBuilderAPI_Transform(shape, t, False).Shape()


def restack(asm: Assembly):
    """Xếp lại chiều cao Z theo vị trí hiện tại của từng linh kiện và kiểm tra lại lỗi lắp ghép."""
    asm.issues = list(asm.read_issues)
    add = asm.issues.append
    for p in asm.parts:
        p.z0, p.z1, p.lift = 0.0, p.T, 0

    base_of: list[AsmPart] = []                     # mỗi bộ đo chiều cao theo tấm BASE của nó
    shift = [0.0] * len(asm.tiers)                  # hình chiếu đứng ghi cao độ tuyệt đối: phải cộng độ dời của cả bộ
    for k, t in enumerate(asm.tiers):               # bộ chứa luôn đứng trước bộ phụ của nó
        bases = [p for p in asm.parts if p.tier == k and p.bn.pos == "BASE"]
        if not bases:
            add(Issue("error", f"Bộ phụ '{t.name}' không dựng được tấm BASE nên không xếp được chiều cao." if k
                      else "Thiếu tấm BASE trong khung lắp ghép.", kind="shape" if k else ""))
            _sort_issues(asm)
            return
        base_of.append(bases[0])
        if len(bases) > 1:
            add(Issue("error", f"Có {len(bases)} block BASE, chỉ cần đúng 1 (lấy '{bases[0].block}')."))
            if not k:
                add(Issue("info", "Muốn ghép bộ phụ vào bộ chính: gom cả bộ phụ (gồm tấm BASE của nó) thành 1 block to, "
                                  "tên có đuôi _Z<cao>."))
        for b in bases if k else ():
            if b.view_z is not None:                # hình chiếu đứng quyết định cả chiều cao của bộ phụ
                b.z0 = base_of[0].z0 + b.view_z + shift[t.parent]
                b.z1 = b.z0 + b.T
            else:
                b.z1 = base_of[t.parent].z1 + t.gap
                b.z0 = b.z1 - b.T
        if k:
            t.cad = round(bases[0].z1 - base_of[t.parent].z1, 3) + 0.0
            move = _tier_shift(asm, t)
            shift[k] = shift[t.parent] + move
            for b in bases:
                b.z0, b.z1 = b.z0 + move, b.z1 + move

    for p in asm.parts:
        if p.bn.pos == "BASE":
            continue
        base_part = base_of[p.tier]
        if p.view_z is not None:                    # hình chiếu đứng quyết định
            p.z0 = base_of[0].z0 + p.view_z + shift[p.tier]         # đo theo tấm BASE bộ chính
            p.z1 = p.z0 + p.T
        else:
            p.z1 = base_part.z1 + p.bn.gap
            p.z0 = p.z1 - p.T
    solids: dict[int, object] = {}                  # khối Manifold theo vị trí đã xếp, dùng chung 3 bước dưới
    _assign_layers(asm, solids)
    _check_floating(asm, solids)
    _check_interference(asm, solids)


def _solid(asm: Assembly, solids: dict, i: int):
    if i not in solids:
        solids[i] = _manifold(asm.parts[i])
    return solids[i]


def _footprint(p: AsmPart):
    """Hình chiếu từ trên xuống (toạ độ gốc phôi), co nhẹ để kề vách không tính là che."""
    from manifold3d import Manifold, Mesh
    mesh = Mesh(vert_properties=np.asarray(p.verts, dtype=np.float32), tri_verts=np.asarray(p.tris, dtype=np.uint32))
    return Manifold(mesh).project().offset(-0.05)


def _hits(plate, foot, lo: float, hi: float) -> bool:
    """Lăng trụ đáy `foot` cao từ lo tới hi có đụng vật liệu tấm nền không. Giao khối 3D nhanh hơn nhiều so với
    chiếu cả tấm nền (hàng chục nghìn tam giác) xuống mặt phẳng."""
    if hi <= lo:
        return False
    from manifold3d import Manifold
    prism = Manifold.extrude(foot, hi - lo).translate((0, 0, lo))
    return (plate ^ prism).volume() > 0.05


def _assign_layers(asm: Assembly, solids: dict | None = None):
    """Nấc tách của cả bộ. Có bộ phụ thì tính riêng từng bộ, rồi cả bộ phụ (kể cả tấm BASE của nó) dời ra ngoài mọi
    nấc của các bộ gần bộ chính hơn: BASE cao hơn BASE bộ chính thì đi lên, thấp hơn thì đi xuống."""
    solids = {} if solids is None else solids
    if len(asm.tiers) < 2:
        _tier_layers(asm, solids)
        return
    levels: dict[float, list] = {}               # các bộ phụ cùng chiều cao đi cùng nấc
    lo = hi = main = 0
    for tier in range(len(asm.tiers)):
        at = [i for i, p in enumerate(asm.parts) if p.tier == tier]
        sub = Assembly(parts=[asm.parts[i] for i in at], apart=asm.apart)
        local = {k: solids[i] for k, i in enumerate(at) if i in solids}
        _tier_layers(sub, local)
        solids.update({at[k]: s for k, s in local.items()})
        top = next((p.z1 for p in sub.parts if p.bn.pos == "BASE"), None)
        if not tier:
            main, lo, hi = top or 0.0, min((p.lift for p in sub.parts), default=0), max((p.lift for p in sub.parts), default=0)
        elif top is not None:
            levels.setdefault(round(top - main, 2), []).extend(sub.parts)
    for gap in sorted(levels, key=lambda g: (g < 0, abs(g))):
        lifts = [p.lift for p in levels[gap]]
        shift = lo - 1 - max(lifts) if gap < 0 else hi + 1 - min(lifts)
        for p in levels[gap]:
            p.lift += shift
        lo, hi = min(lo, min(lifts) + shift), max(hi, max(lifts) + shift)


def _tier_layers(asm: Assembly, solids: dict):
    """Nấc tách theo THỨ TỰ XẾP CHỒNG, không theo khoảng cách.
    Hướng: rút thẳng lên / xuống được mà không vướng tấm BASE thì đi hướng đó; cả 2 hoặc không hướng nào
    thì theo tâm chi tiết nằm trên hay dưới giữa tấm nền. Nấc: chi tiết che lên nhau (nhìn từ trên) thì cái
    ở xa tấm nền hơn đi xa hơn 1 nấc, nằm cạnh nhau thì cùng nấc. Chốt đi trên cùng.
    Người dùng đổi thứ tự (Assembly.apart, move_step) thì 2 mã đó theo ý người dùng, còn lại vẫn tự tính."""
    for p in asm.parts:
        p.lift = p.own = 0
    base_i = next((i for i, p in enumerate(asm.parts) if p.bn.pos == "BASE"), None)
    if base_i is None:
        return
    base = asm.parts[base_i]
    moving = [i for i, p in enumerate(asm.parts) if p.bn.pos != "BASE" and not _loose_pin(p)]
    foot, sign, shapes = {}, {}, {}
    for i in moving:
        p = asm.parts[i]
        try:
            if id(p.verts) not in shapes:                   # các lần chèn giống nhau chỉ chiếu 1 lần
                shapes[id(p.verts)] = _footprint(p)
            foot[i] = shapes[id(p.verts)].translate((p.x0, p.y0))
        except Exception:
            foot[i] = None
        if p.side:
            sign[i] = 1 if p.side == "up" else -1
            continue
        up = down = False
        if foot[i] is not None:
            try:
                plate = _solid(asm, solids, base_i)
                up = _hits(plate, foot[i], p.z0 + 0.01, base.z1 + 1)
                down = _hits(plate, foot[i], base.z0 - 1, p.z1 - 0.01)
            except Exception:
                up = down = False
        if up != down:
            sign[i] = -1 if up else 1
        else:
            sign[i] = 1 if p.z0 + p.z1 >= base.z0 + base.z1 else -1

    boxes = {i: f.bounds() for i, f in foot.items() if f is not None}

    def stacked(i, j):
        if foot[i] is None or foot[j] is None:
            return asm.parts[i].plate.intersection(asm.parts[j].plate).area > MIN_STACK
        a, b = boxes[i], boxes[j]                           # phần chung không thể rộng hơn phần chung của 2 hộp bao
        w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
        return w > 0 and h > 0 and w * h > MIN_STACK and (foot[i] ^ foot[j]).area() > MIN_STACK

    def rank(i, s):
        """Thứ tự tự động từ tấm nền ra ngoài; chốt luôn ngoài cùng."""
        p = asm.parts[i]
        return math.inf if p.bn.pos == "CHOT" else s * (p.z0 + p.z1) / 2

    chosen = set(asm.apart)
    for s in (1, -1):
        group = sorted((i for i in moving if sign[i] == s), key=lambda i: rank(i, s))
        codes = {_step_code(asm.parts[i]) for i in group}
        if any(a in codes and b in codes for a, b in chosen):
            for i, n in _chosen_levels(asm, group, lambda i: rank(i, s), stacked, chosen).items():
                asm.parts[i].lift = s * n
            continue
        done: list[int] = []
        for i in group:
            # chỉ cần nấc cao nhất trong số chi tiết bị che: xét từ nấc cao xuống, gặp cái đầu tiên là đủ
            lower = sorted((j for j in done if rank(i, s) - rank(j, s) > 0.01), key=lambda j: -abs(asm.parts[j].lift))
            under = next((abs(asm.parts[j].lift) for j in lower if stacked(i, j)), 0)
            asm.parts[i].lift = s * (1 + under)
            done.append(i)
    top = max((p.lift for p in asm.parts), default=0)
    for p in asm.parts:
        if _loose_pin(p):
            p.lift = max(top, 0) + 1
        p.own = p.lift


def _loose_pin(p: AsmPart) -> bool:
    """Chốt chưa bị người dùng đổi thứ tự / hướng: luôn rút lên trên cùng."""
    return p.bn.pos == "CHOT" and not p.side


def _step_code(p: AsmPart) -> str:
    """Mã nhớ thứ tự phân rã: không kể chiều cao lắp, nên dời linh kiện trong CAD vẫn giữ thứ tự đã chọn."""
    return p.bn.code.casefold()


def _same_column(p: AsmPart, q: AsmPart) -> bool:
    """2 linh kiện nằm trên cùng 1 trục rút (nhìn từ trên). Tính theo viền ngoài: chốt nằm lọt trong lỗ cũng là có."""
    a, b = Polygon(p.plate.exterior), Polygon(q.plate.exterior)
    return a.intersects(b) and a.intersection(b).area > MIN_STACK


def _chosen_levels(asm: Assembly, group: list[int], rank, stacked, chosen: set) -> dict[int, int]:
    """{linh kiện: nấc} khi có thứ tự người dùng chọn; group xếp sẵn theo thứ tự tự động."""
    parts, codes = asm.parts, {i: _step_code(asm.parts[i]) for i in group}
    inner: dict[int, dict[int, bool]] = {i: {} for i in group}      # {i: {cái phải nằm trong i: do người dùng chọn}}
    for n, i in enumerate(group):
        for j in group[:n]:
            pair = next(((a, b) for a, b in ((i, j), (j, i)) if (codes[a], codes[b]) in chosen), None)
            if pair and _same_column(parts[i], parts[j]):
                inner[pair[0]][pair[1]] = True
            elif rank(i) - rank(j) > 0.01 and stacked(i, j):
                inner[i][j] = False
    level: dict[int, int] = {}
    left = list(group)
    while left:
        def waits(i, only_chosen=False):
            return any(j not in level and (mine or not only_chosen) for j, mine in inner[i].items())
        # các lựa chọn mâu thuẫn với thứ tự tự động (vòng tròn): giữ ý người dùng, bỏ thứ tự tự động
        i = next((i for i in left if not waits(i)), None)
        if i is None:
            i = next((i for i in left if not waits(i, True)), left[0])
            for j in [j for j in inner[i] if j not in level]:
                del inner[i][j]
                inner[j][i] = True
        level[i] = 1 + max((level[j] for j in inner[i]), default=0)
        left.remove(i)
    return level


def _check_floating(asm: Assembly, solids: dict):
    """Chi tiết không chạm chi tiết nào: thường là gõ sai số chiều cao trong tên block."""
    if len(asm.parts) < 2:
        return
    boxes = []
    for p in asm.parts:
        x0, y0, x1, y1 = p.plate.bounds
        boxes.append((x0, y0, p.z0, x1, y1, p.z1))
    for i, p in enumerate(asm.parts):
        if p.bn.pos in ("BASE", "CHOT"):
            continue
        A = boxes[i]
        near = [j for j, B in enumerate(boxes) if j != i
                and all(A[k] <= B[k + 3] + TOUCH_GAP and B[k] <= A[k + 3] + TOUCH_GAP for k in range(3))]
        near.sort(key=lambda j: len(asm.parts[j].tris))     # chạm được chi tiết nhỏ thì khỏi đo tới tấm nền nhiều mặt
        try:
            held = any(_solid(asm, solids, i).min_gap(_solid(asm, solids, j), 1.0) <= TOUCH_GAP for j in near)
        except Exception:
            continue
        if not held:
            asm.issues.append(Issue("warning", f"'{p.block}' lơ lửng: không chạm chi tiết nào "
                                               "(kiểm tra số chiều cao trong tên block)."))


def set_side(asm: Assembly, parts, side: str):
    """Đổi hướng tách ("up" | "down" | "" = tự động) rồi tính lại nấc."""
    for p in parts:
        p.side = side
    _assign_layers(asm)


def move_step(asm: Assembly, parts: list, up: bool) -> bool:
    """Đưa linh kiện lên / xuống 1 nấc trong thứ tự phân rã: đổi chỗ với cái kế bên trên cùng trục rút; đã sát tấm nền
    thì chuyển sang phía bên kia tấm nền. Nhớ theo cặp mã, nên những chỗ khác có đúng cặp linh kiện đó đổi theo.
    False: không còn gì để đổi chỗ (đã ngoài cùng)."""
    parts = [p for p in parts if p.bn.pos != "BASE"]
    before = [p.lift for p in asm.parts]
    old = list(asm.apart), [p.side for p in asm.parts]
    pins = [p for p in parts if _loose_pin(p)]
    if pins:
        set_side(asm, pins, "up")
    codes = {_step_code(p) for p in parts}

    def beside(p, above: bool):
        """Các linh kiện khác trên cùng trục rút, ở phía trên / dưới tấm nền."""
        return [q for q in asm.parts if q.tier == p.tier and q.bn.pos != "BASE" and (q.own > 0) == above
                and _step_code(q) not in codes and _same_column(p, q)]

    def pair(outer, inner):
        for q in (outer, inner):
            if _loose_pin(q):
                q.side = "up"
        a, b = _step_code(outer), _step_code(inner)
        asm.apart = [x for x in asm.apart if x not in ((a, b), (b, a))] + [(a, b)]

    across = []
    for p in parts:
        above, n = p.own > 0, abs(p.own)
        near = beside(p, above)
        if above == up:                              # ra xa tấm nền
            near = [q for q in near if abs(q.own) >= n]
            at = min((abs(q.own) for q in near), default=0)
            for q in near:
                if abs(q.own) == at:
                    pair(p, q)
            continue
        near = [q for q in near if abs(q.own) < n] or [q for q in near if abs(q.own) == n]      # lại gần tấm nền
        at = max((abs(q.own) for q in near if abs(q.own) <= n), default=0)
        for q in near:
            if abs(q.own) == at:
                pair(q, p)
        if not near:
            across.append(p)
    for p in across:
        # các cái giống hệt, cũng đang sát tấm nền ở cùng phía, đi theo
        for q in [q for q in asm.parts if _step_code(q) == _step_code(p) and q.tier == p.tier and q.own == p.own]:
            if q is p or not [r for r in beside(q, q.own > 0) if abs(r.own) <= abs(q.own)]:
                q.side = "up" if up else "down"
                for r in beside(q, up):
                    pair(r, q)
    _assign_layers(asm)
    if [p.lift for p in asm.parts] != before:
        return True
    asm.apart = old[0]
    for p, side in zip(asm.parts, old[1]):
        p.side = side
    _assign_layers(asm)
    return False


def has_own_step(asm: Assembly, parts: list) -> bool:
    """Có linh kiện nào đang theo thứ tự / hướng phân rã do người dùng chọn."""
    codes = {_step_code(p) for p in parts}
    return any(p.side for p in parts) or any(codes & set(x) for x in asm.apart)


def auto_step(asm: Assembly, parts: list):
    """Trả thứ tự và hướng phân rã của các linh kiện này về tự động."""
    codes = {_step_code(p) for p in parts}
    asm.apart = [x for x in asm.apart if not codes & set(x)]
    set_side(asm, parts, "")


def set_position(asm: Assembly, part: AsmPart, pos: str, level: int = 1, gap: float = 0.0):
    """Đổi vị trí lắp của 1 linh kiện (pos: BASE | TREN | DUOI | CHOT) rồi xếp lại.
    Chọn BASE mới thì tấm BASE cũ chuyển thành Tren1."""
    if pos == "BASE":
        for q in asm.parts:
            if q is not part and q.tier == part.tier and q.bn.pos == "BASE":
                q.bn = dataclasses.replace(q.bn, pos="TREN", level=1, gap=0.0)
    level = max(1, int(level)) if pos in ("TREN", "DUOI") else 0
    part.bn = dataclasses.replace(part.bn, pos=pos, level=level, gap=0.0 if pos == "BASE" else float(gap))
    restack(asm)


def reset_positions(asm: Assembly):
    """Trả mọi linh kiện về vị trí ghi trong tên block."""
    for p in asm.parts:
        p.bn = p.named
    restack(asm)


def positions_path(asm: Assembly) -> str:
    """'<tên DXF>.lapghep.json'; bản vẽ nhiều bộ thì mỗi bộ 1 file '<tên DXF>.<tên bộ>.lapghep.json'."""
    return os.path.splitext(asm.source)[0] + (f".{asm.tag}" if asm.tag else "") + ".lapghep.json"


def _shared_path(asm: Assembly) -> str:
    """File lưu chung từ lúc bản vẽ còn 1 khung: bộ chưa có file riêng thì đọc tạm file này."""
    return asm.shared_from or os.path.splitext(asm.source)[0] + ".lapghep.json"


def _part_keys(asm: Assembly):
    """Khoá lưu của từng linh kiện: tên block + số thứ tự lần chèn."""
    seen: dict[str, int] = {}
    for p in asm.parts:
        k = seen.get(p.block, 0)
        seen[p.block] = k + 1
        yield f"{p.block}#{k}", p


def _key_code(key: str) -> str:
    """Mã bản vẽ của 1 khoá lưu 'tên block#lần chèn', không kể đuôi '_H..'."""
    block = drop_height(key.rpartition("#")[0])
    bn = parse_block_name(block)
    return (bn.code if bn else strip_standard(block)).casefold()


def manual_ranks(asm: Assembly) -> dict[int, int]:
    """{id(linh kiện): thứ hạng} của các linh kiện nằm trong thứ tự người dùng tự xếp (Assembly.row_order).
    Tên block đã đổi chiều cao trong CAD (GA_Z20 -> GA_Z25) hoặc chèn thêm thì nhận theo mã bản vẽ."""
    if not asm.row_order:
        return {}
    exact = {k: n for n, k in enumerate(asm.row_order)}
    by_code: dict[str, int] = {}
    for n, k in enumerate(asm.row_order):
        by_code.setdefault(_key_code(k), n)
    out = {}
    for key, p in _part_keys(asm):
        n = exact.get(key, by_code.get(drop_height(part_code_of(p)).casefold()))
        if n is not None:
            out[id(p)] = n
    return out


def set_row_order(asm: Assembly, parts: list, manual: bool = True):
    """Nhớ thứ tự người dùng vừa xếp cho `parts` (mọi linh kiện của 1 bảng); manual=False: bảng đó trở về tự động.
    Linh kiện của bảng khác giữ nguyên chỗ của nó trong danh sách."""
    keys = {id(p): k for k, p in _part_keys(asm)}
    ranks = manual_ranks(asm)
    mine = {id(p) for p in parts}
    left = list(parts) if manual else []
    out = []
    for p in sorted((p for p in asm.parts if id(p) in ranks), key=lambda p: ranks[id(p)]):
        if id(p) not in mine:
            out.append(p)
        elif left:
            out.append(left.pop(0))
    asm.row_order = [keys[id(p)] for p in out + left]


def save_positions(asm: Assembly):
    """Lưu vật liệu chọn khác mặc định (kèm chữ CAD lúc chọn), màu, tên thay thế, số bộ, mã hạng mục, nội dung QR, ngày đơn hàng và bảng phụ; không còn gì khác mặc định thì xoá file."""
    if asm.unread:
        raise safe_file.NotReadYet(asm.unread)
    data = {}
    for key, p in _part_keys(asm):
        entry = {}
        if p.material != p.mat_default:
            entry["material"] = p.material
            if p.mat_cad:
                entry["cad"] = p.mat_cad           # CAD sửa thành chữ khác thì bỏ lựa chọn này, theo CAD
        if p.color:
            entry["color"] = p.color
        if p.alias:
            entry["alias"] = p.alias
        if p.sheet:
            entry["sheet"] = True
        if p.side:
            entry["side"] = p.side
        if entry:
            data[key] = entry
    if asm.sort:
        data["_sort"] = [*asm.sort, 3]           # 3: bảng không còn cột Vị trí / Cấp / Khe
    if asm.row_order:
        data["_rows"] = asm.row_order
    if asm.apart:
        data["_apart"] = [list(x) for x in asm.apart]
    if asm.sets != 1:
        data["_sets"] = asm.sets
    if asm.item_code:
        data["_item"] = asm.item_code
    if asm.qr_typed:
        data["_qr"] = asm.qr_typed
    if asm.ordered or asm.delivery:
        data["_order"] = {"ordered": asm.ordered, "delivery": asm.delivery}
    if asm.extra:
        data["_extra"] = extra_to_json(asm)
    if asm.pdf_view is not None:
        data["_pdf_view"] = list(asm.pdf_view)
    elif asm.pdf_auto:
        data["_pdf_auto"] = True
    if asm.pdf_notes:
        data["_pdf_notes"] = [[n.text, round(n.x, 4), round(n.y, 4), n.size] for n in asm.pdf_notes]
    if moved := {key: {"z": t.z, "cad": t.was} for key, t in _tier_keys(asm) if t.z is not None}:
        data["_tiers"] = moved
    path = positions_path(asm)
    if data:
        safe_file.write_json(path, data)
    elif asm.tag and os.path.exists(_shared_path(asm)):
        safe_file.write_text(path, "{}")         # không để đọc lại thiết lập cũ trong file chung
    elif os.path.exists(path):
        os.remove(path)


def load_positions(asm: Assembly):
    path = positions_path(asm)
    shared = bool(asm.tag) and not os.path.exists(path)
    if shared:
        path = _shared_path(asm)
    if not asm.source or not os.path.exists(path):
        return
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if "_sort" in data:
            col, down, *version = data["_sort"]
            col = int(col)
            if not version and col >= 3:             # file cũ chưa có cột 'SL tổng'
                col += 1
            if version != [3] and col >= 4:          # file cũ còn 3 cột vị trí (4, 5, 6)
                col = col - 3 if col >= 7 else None
            asm.sort = None if col is None else (col, bool(down))
        asm.row_order = [str(k) for k in data.get("_rows", [])]
        asm.apart = [(str(a), str(b)) for a, b in data.get("_apart", [])]
        asm.sets = max(1, int(data.get("_sets", 1)))
        code = str(data.get("_item", ""))
        # file chung (ghi lúc bản vẽ còn 1 bộ): chỉ bộ có linh kiện mang mã đó mới giữ, bộ khác vẫn tự lấy mã của nó
        if not shared or any(code.casefold() in p.block.casefold() for p in asm.parts):
            asm.item_code = code
        qr = str(data.get("_qr", ""))
        if qr and (not shared or asm.main_item):
            asm.qr_typed = qr
            if shared:                               # file chung không ghi QR là của bộ nào: khắc nhầm là hỏng hàng
                asm.read_issues.append(Issue("warning", f"Nội dung QR '{qr}' gõ từ lúc bản vẽ chưa chia nhiều bộ, "
                                                        "kiểm tra lại có đúng của bộ này không."))
        dates = data.get("_order", {})
        for attr in ("ordered", "delivery"):
            value = str(dates.get(attr, ""))
            if value:
                datetime.date.fromisoformat(value)         # sai dạng -> ValueError (file hỏng)
                setattr(asm, attr, value)
        asm.extra, missing = extra_from_json(data.get("_extra", []), {p.block for p in asm.parts})
        if shared and not asm.main_item:             # dòng gõ tay của bảng phụ chung: chỉ để ở hạng mục chính
            asm.extra = [r for r in asm.extra if r.block]
        for block in [] if shared else missing:     # file chung: dòng của bộ khác, không phải lỗi
            asm.read_issues.append(Issue("warning", f"Bảng phụ: bản vẽ không còn block '{block}', đã bỏ dòng này."))
        if "_pdf_view" in data:
            view = tuple(float(v) for v in data["_pdf_view"])
            if len(view) not in (2, 3) or not np.isfinite(view).all():
                raise ValueError("_pdf_view")
            asm.pdf_view = view
        asm.pdf_auto = bool(data.get("_pdf_auto", False))
        if not shared or asm.main_item:              # file chung: chữ ghi thêm chỉ để ở hạng mục chính
            notes = [PdfNote(str(t), float(x), float(y), float(size)) for t, x, y, size in data.get("_pdf_notes", [])]
            if not np.isfinite([(n.x, n.y, n.size) for n in notes]).all() or any(n.size <= 0 for n in notes):
                raise ValueError("_pdf_notes")
            asm.pdf_notes = tuple(notes)
        moved = data.get("_tiers", {})
        for key, t in _tier_keys(asm):
            if key in moved:
                z, was = float(moved[key]["z"]), float(moved[key]["cad"])
                if not np.isfinite([z, was]).all():
                    raise ValueError(key)
                t.z, t.was = z, was
        for row in asm.extra:
            if row.material not in PART_DENSITY:
                row.material = ""
        old = []                                     # vị trí đổi bằng bảng ở bản cũ, nay không dùng nữa
        for key, p in _part_keys(asm):
            if key not in data:                      # block vừa được gắn thêm đuôi '_H..'
                key = drop_height(p.block) + key[len(p.block):]
            if key in data:
                d = data[key]
                if "pos" in d:
                    old.append(p.block)
                if d.get("color") in PART_COLORS:
                    p.color = d["color"]
                p.alias = str(d.get("alias", ""))
                p.sheet = bool(d.get("sheet", False))
                if d.get("side") in ("up", "down"):
                    p.side = d["side"]
                if "material" in d and str(d.get("cad", "")) == p.mat_cad:
                    if d["material"] in PART_DENSITY or d["material"] == "":
                        p.material = d["material"]
                    else:
                        asm.read_issues.append(Issue(
                            "warning", f"Vật liệu '{d['material']}' của {p.block} không còn trong danh sách "
                                       f"(Cài đặt → Vật liệu), dùng vật liệu mặc định '{p.material or '-'}'."))
        if old:
            asm.read_issues.append(Issue(
                "warning", f"Vị trí từng đổi trong bảng lắp ghép không còn dùng ({', '.join(sorted(set(old)))}): "
                           "chỉnh trên hình chiếu đứng hoặc sửa tên block."))
    except OSError:                              # đang bị chương trình khác giữ: dữ liệu vẫn còn, đừng ghi đè
        asm.unread = path
        asm.read_issues.append(Issue("error", f"Chưa đọc được file thông số '{os.path.basename(path)}' (đang bị chương "
                                              "trình khác giữ): mở lại bản vẽ rồi hãy sửa, thông số sửa lúc này không "
                                              "được lưu."))
    except (ValueError, KeyError, TypeError, AttributeError):
        safe_file.keep_broken(path)              # sửa 1 ô là file bị ghi đè: giữ bản hỏng để còn cứu
        asm.read_issues.append(Issue("warning", "File lưu vị trí lắp bị hỏng, dùng vị trí theo tên block."))


def _manifold(p: AsmPart):
    from manifold3d import Manifold, Mesh
    return Manifold(Mesh(vert_properties=p.world_verts().astype(np.float32),
                         tri_verts=np.asarray(p.tris, dtype=np.uint32)))


def _check_interference(asm: Assembly, man: dict | None = None):
    asm.interferences = []
    boxes = []
    for p in asm.parts:
        x0, y0, x1, y1 = p.plate.bounds
        boxes.append((x0, y0, p.z0, x1, y1, p.z1))
    man = {} if man is None else man
    broken: set[int] = set()            # lưới hở (thường là file STEP mua ngoài): không giao khối được

    def solid(k: int):
        if k not in broken:
            try:
                m = _solid(asm, man, k)
                if m.status() == Error.NoError:
                    return m
            except Exception:
                pass
            broken.add(k)
        return None

    from manifold3d import Error
    for i, a in enumerate(asm.parts):
        for j in range(i + 1, len(asm.parts)):
            b = asm.parts[j]
            A, B = boxes[i], boxes[j]
            if any(A[k] >= B[k + 3] - 1e-6 or B[k] >= A[k + 3] - 1e-6 for k in range(3)):
                continue
            ma, mb = solid(i), solid(j)
            if ma is None or mb is None:
                continue
            try:
                inter = ma ^ mb
                v = inter.volume()
            except Exception:
                broken |= {i, j}
                continue
            if v > MIN_INTERFERE:
                im = inter.to_mesh()
                iv = np.array(im.vert_properties, dtype=float)[:, :3]
                it = np.array(im.tri_verts, dtype=np.int64)
                asm.interferences.append((a.block, b.block, float(v), iv, it))
                asm.issues.append(Issue("error", f"'{a.block}' và '{b.block}' chạm nhau "
                                                 f"(thể tích chồng {v:.1f} mm³).", kind="hit"))
    if broken:                          # đừng để người dùng tưởng là không chạm
        count: dict[str, int] = {}
        for k in sorted(broken):
            count[strip_standard(asm.parts[k].block)] = count.get(strip_standard(asm.parts[k].block), 0) + 1
        names = ", ".join(n + (f" (×{c})" if c > 1 else "") for n, c in count.items())
        asm.issues.append(Issue("warning", f"Không kiểm được chạm nhau cho {len(broken)} linh kiện vì khối 3D bị hở: "
                                           f"{names}. Hãy tự xem trên hình 3D."))
    _sort_issues(asm)


def _sort_issues(asm: Assembly):
    order = {"error": 0, "warning": 1, "info": 2}
    asm.issues.sort(key=lambda i: order[i.level])
    ignored.apply(asm, asm.source)


# ------------------------------------------------------------------------------ STEP
def _step_tree(parts: list, refs: list[int], first: int, name: str) -> tuple[list, list]:
    """Cây lắp ráp để ghi STEP: (cụm con [(tên, [(số, vị trí)])], [(số, vị trí)] của bộ ngoài cùng).

    refs: số của khối 3D ứng với mỗi linh kiện; cụm con thứ k mang số `first` + k, cụm con luôn đứng trước cụm chứa nó.
    Gốc của cụm con là góc tấm BASE của nó. Block to chèn nhiều lần giống hệt nhau thì dùng chung 1 cụm con."""
    subs, known, used = [], {}, {name.casefold()}

    def level(items, depth, origin):
        out, groups = [], {}
        for p, ref in items:
            if len(p.big) > depth:
                if p.big[depth] not in groups:
                    groups[p.big[depth]] = []
                    out.append(p.big[depth])
                groups[p.big[depth]].append((p, ref))
            else:
                out.append((ref, np.array([p.x0, p.y0, p.z0]) - origin))
        for k, g in enumerate(out):
            if not isinstance(g[0], str):          # linh kiện rời, đã xong
                continue
            inside = groups[g]
            own = [p for p, _ in inside if len(p.big) == depth + 1] or [p for p, _ in inside]
            base = next((p for p in own if p.bn.pos == "BASE"), own[0])
            corner = np.array([base.x0, base.y0, base.z0])
            content = level(inside, depth + 1, corner)
            key = (g[0], tuple((r, *(round(float(v), 4) + 0.0 for v in at)) for r, at in content))
            if key not in known:
                title, n = g[0], 1
                while title.casefold() in used:          # 2 cụm khác nhau trùng tên: SolidWorks lưu mỗi cụm 1 file
                    n += 1
                    title = f"{g[0]}_{n}"
                used.add(title.casefold())
                known[key] = first + len(subs)
                subs.append((title, content))
            out[k] = (known[key], corner - origin)
        return out

    top = level(list(zip(parts, refs)), 0, np.zeros(3))
    return subs, top


def save_assembly_step(asm: Assembly, path: str, name: str = "LAPGHEP", shapes: dict | None = None,
                       notes: list | None = None):
    """STEP lắp ráp: mỗi linh kiện là 1 chi tiết riêng, có tên, đặt đúng vị trí (dùng instancing cho chi tiết trùng).
    Mỗi block to trong khung là 1 cụm lắp ráp con (`AsmPart.big`).
    Trả về thể tích (mm³). shapes: {id(model): khối đã dựng} từ lượt xuất từng linh kiện (batch.export_asm_part).
    notes: nhận thêm (tên, ghi chú) của các khối dựng ở đây."""
    from .step import _fn, build_step_shape, save_step, shape_volume
    from .step_mesh import round_shape, save_step_assembly
    from .step_surfaces import arc_centers
    asm = asm.only_shown()

    def build(p):
        return build_step_shape(p.model, None if notes is None else lambda text: notes.append((p.name, text)))
    meshes: dict[int, tuple] = {}
    centers: dict[int, np.ndarray] = {}
    for p in asm.parts:     # dao vát V chỉ có trong khối lưới
        if p.shape is None and id(p.model) not in meshes and p.model.layers_of("VTOOL"):
            v, t, _ = build_solid(p.model, coarse=0.05)
            meshes[id(p.model)] = (v, t)
            centers[id(p.model)] = arc_centers(p.model)

    # có linh kiện dạng lưới -> ghi thẳng file (giữ mặt trụ / côn); linh kiện đã là khối OpenCascade được chép vào
    cache: dict[int, object] = {k: s for k, s in (shapes or {}).items() if k not in meshes}
    if meshes:
        protos, keys, refs, vols = [], {}, [], []
        for p in asm.parts:
            src = p.shape if p.shape is not None else p.model
            key = (id(src), p.name, part_rgb(p.color))
            if key not in keys:
                keys[key] = len(protos)
                if p.shape is None and id(p.model) in meshes:
                    protos.append((*meshes[id(p.model)], p.name, part_rgb(p.color), centers[id(p.model)]))
                    vols.append(mesh_volume(*meshes[id(p.model)]))
                else:
                    shape = p.shape
                    if shape is None:
                        shape = cache[id(p.model)] = cache.get(id(p.model)) or build(p)
                    protos.append((None, shape, p.name, part_rgb(p.color)))
                    # khối từ file STEP (vd bảng mạch hàng trăm khối): tính theo lưới, nhanh gấp hàng chục lần
                    vols.append(mesh_volume(p.verts, p.tris) if p.shape is not None else shape_volume(shape))
            refs.append(keys[key])
        try:
            subs, instances = _step_tree(asm.parts, refs, len(protos), name)
            if save_step_assembly(path, protos, instances, name, subs):
                return sum(vols[i] for i in refs)
        except Exception:
            logging.getLogger("jig2d3d").exception("Ghi thẳng STEP lắp ráp lỗi, chuyển sang OpenCascade.")

    items = []   # (base_shape, (x0, y0, z0), part_name)
    vol, part_vol = 0.0, {}
    for p in asm.parts:
        shape = p.shape
        if shape is None:
            if id(p.model) not in cache:
                cache[id(p.model)] = (round_shape(*meshes[id(p.model)], centers[id(p.model)]) if id(p.model) in meshes
                                      else build(p))
            shape = cache[id(p.model)]
        if id(shape) not in part_vol:
            part_vol[id(shape)] = mesh_volume(p.verts, p.tris) if p.shape is not None else shape_volume(shape)
        vol += part_vol[id(shape)]
        items.append((shape, (p.x0, p.y0, p.z0), p.name, part_rgb(p.color)))
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    comp = TopoDS_Compound()
    bb = BRep_Builder()
    bb.MakeCompound(comp)
    for sh, (x0, y0, z0), *_ in items:
        bb.Add(comp, _shifted(sh, x0, y0, z0))
    try:
        same: dict[tuple, int] = {}
        refs = [same.setdefault((id(sh), nm, rgb), k) for k, (sh, _, nm, rgb) in enumerate(items)]
        _write_named(path, items, name, _fn, _step_tree(asm.parts, refs, len(items), name))
    except Exception:
        import traceback
        traceback.print_exc()
        save_step(path, comp, name)      # không có tên từng chi tiết nhưng vẫn đúng vị trí
    return vol


def _write_named(path, items, name, _fn, tree=None):
    """items: [(khối, vị trí, tên, màu)]; tree: kết quả `_step_tree` (số của khối = thứ tự trong items), None = không có cụm con."""
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.Interface import Interface_Static
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool

    from .step import StepNames, quantity_color
    _fn(Interface_Static, "SetCVal")("write.step.unit", "MM")
    app = _fn(XCAFApp_Application, "GetApplication")()
    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    app.InitDocument(doc)
    st = _fn(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main())
    colors = _fn(XCAFDoc_DocumentTool, "ColorTool")(doc.Main())
    names = StepNames()
    top = st.NewShape()
    _fn(TDataStd_Name, "Set")(top, names(name))
    # linh kiện cùng khối + cùng tên dùng chung 1 PRODUCT với nhiều TopLoc_Location (nhỏ file, đúng BOM trong CAD)
    protos: dict[tuple, object] = {}
    labels = []
    for sh, _at, nm, rgb in items:
        pkey = (id(sh), nm, rgb)
        lab = protos.get(pkey)
        if lab is None:
            lab = st.AddShape(sh, False)
            _fn(TDataStd_Name, "Set")(lab, names(nm))
            if rgb:
                colors.SetColor(lab, quantity_color(rgb), XCAFDoc_ColorType.XCAFDoc_ColorSurf)
            protos[pkey] = lab
        labels.append(lab)

    def fill(owner, children):
        for ref, at in children:
            tr = gp_Trsf()
            tr.SetTranslation(gp_Vec(*(float(v) for v in at)))
            st.AddComponent(owner, labels[ref], TopLoc_Location(tr))

    subs, instances = tree or ((), [(k, at) for k, (_, at, *_) in enumerate(items)])
    for title, children in subs:
        lab = st.NewShape()
        _fn(TDataStd_Name, "Set")(lab, names(title))
        fill(lab, children)
        labels.append(lab)
    fill(top, instances)
    st.UpdateAssemblies()
    names.write(doc, path)
