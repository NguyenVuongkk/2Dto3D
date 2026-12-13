"""Lắp ghép: các block nằm trong khung chữ nhật layer 'lapghep' của file DXF.

Tên block:  <Mã bản vẽ>_<Vị trí>_<Khoảng cách>
  Vị trí : BASE (tấm nền, không cần khoảng cách) | Tren1, Tren2… (lắp lên trên) | Duoi1, Duoi2… (lắp xuống dưới)
           | CHOT (linh kiện dạng trục)
  Khoảng cách (mm), đo từ điểm cao nhất của mặt trước (mặt phôi chưa phay):
    TrenN : khe hở giữa đáy nó và điểm cao nhất của linh kiện cấp N-1 ngay dưới (N=1: tấm BASE).
    DuoiN : khe hở giữa điểm cao nhất của nó và mặt đáy linh kiện cấp N-1 ngay trên (N=1: tấm BASE).
    CHOT  : điểm cao nhất của chốt cao hơn điểm cao nhất của BASE đúng khoảng cách này.
Nội dung block là bản vẽ linh kiện (úp/ngửa đã chỉnh sẵn trong block); layer PHOI <dày> là chiều dày
(với chốt là chiều dài). Vị trí XY và góc xoay lấy thẳng từ hình học đặt trong khung.

Vị trí/khoảng cách trong tên block chỉ là chiều cao SƠ BỘ: block hình chiếu đứng 'HC_…' trong bản vẽ (xem
core/asm_views.py) luôn được ưu tiên. Tên sai quy tắc thì tạm đặt Tren1.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import os
import re
from dataclasses import dataclass, field

import numpy as np
from shapely import affinity
from shapely.geometry import Polygon

from . import ignored
from .groups import expand
from .asm_views import read_view_heights
from .batch import outer_plates
from .bom import ExtraRow, extra_from_json, extra_to_json, strip_standard
from .model import Issue, JigModel, LayerInfo, _entity_shapes
from .part_colors import PART_COLORS, part_rgb
from .naming_config import CompiledNaming, NamingConfig, _ensure_compiled, normalize
from .rules import parse_layer
from .materials import default_name, density_of
from .solid import PART_DENSITY, build_solid, mass_g, mesh_volume

MIN_OVERLAP = 0.01        # mm² – chồng lên nhau tối thiểu để tính là đỡ nhau
MIN_INTERFERE = 2.0       # mm³ – thể tích chạm nhau tối thiểu mới báo (bỏ sai số tạo lưới)

_POS = re.compile(r"(BASE|CHOT|TREN(\d+)|DUOI(\d+))")
_NUMBER = re.compile(r"-?(?:\d+(?:\.\d+)?|\.\d+)")


@dataclass
class BlockName:
    code: str
    pos: str          # BASE | TREN | DUOI | CHOT
    level: int
    gap: float

    @property
    def label(self) -> str:
        return {"BASE": "BASE", "CHOT": "CHOT"}.get(self.pos, f"{self.pos.title()}{self.level}")


def parse_block_name(name: str, cfg: CompiledNaming | NamingConfig | None = None) -> BlockName | None:
    """Đọc từ phải sang trái nên mã bản vẽ có dấu '_' bên trong vẫn đúng. Sai quy tắc -> None."""
    comp = _ensure_compiled(cfg)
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
    cluster: str = ""                    # tên block cụm ngoài cùng chứa linh kiện, rỗng = không nằm trong cụm

    @property
    def mass_g(self) -> float:
        return mass_g(self.volume, density_of(self.material))

    @property
    def name(self) -> str:
        return f"{self.bn.code}_{self.bn.label}" if self.bn.pos != "BASE" else self.bn.code

    @property
    def volume(self) -> float:
        return mesh_volume(self.verts, self.tris)

    def world_verts(self) -> np.ndarray:
        return self.verts + np.array([self.x0, self.y0, self.z0])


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
    sets: int = 1                                             # số bộ jig cần sản xuất
    extra: list[ExtraRow] = field(default_factory=list)       # bảng phụ (xem core/bom.py)
    merged: set[str] = field(default_factory=set)             # cụm ghép thành 1 khối trong STEP lắp ráp

    @property
    def clusters(self) -> dict[str, int]:
        """Các cụm trong bản vẽ: tên block cụm -> số linh kiện bên trong (cộng mọi lần chèn)."""
        out: dict[str, int] = {}
        for p in self.parts:
            if p.cluster:
                out[p.cluster] = out.get(p.cluster, 0) + 1
        return out

    @property
    def errors(self):
        return [i for i in self.issues if i.level == "error"]

    def only_shown(self) -> "Assembly":
        """Bản chỉ gồm linh kiện còn tích chọn (dùng khi xuất PDF / STEP); không ai bỏ tích thì trả chính nó."""
        if all(p.shown for p in self.parts):
            return self
        import dataclasses
        return dataclasses.replace(self, parts=[p for p in self.parts if p.shown])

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
        lo = np.min([p.world_verts().min(axis=0) for p in self.parts], axis=0)
        hi = np.max([p.world_verts().max(axis=0) for p in self.parts], axis=0)
        x, y, z = (float(v) for v in hi - lo)
        return x, y, z


def explode_layers(asm: Assembly) -> list[int]:
    """Lớp tách của từng linh kiện: 0 = BASE, dương = phía trên, âm = phía dưới.

    Theo cấp ghi trong tên block, nhưng linh kiện chồng XY lên linh kiện khác mà nằm sâu hơn (xa BASE hơn)
    thì sang lớp sau, kể cả khi tên cùng cấp (vd 'Duoi1_35' lắp lọt vào rãnh dưới của 'Duoi1_0').
    Chốt được rút lên trên lớp cao nhất.
    """
    layers = [0] * len(asm.parts)
    for side, sign in (("TREN", 1), ("DUOI", -1)):
        def near(p, sign=sign):                       # mặt gần BASE, càng lớn càng xa BASE
            return p.z0 if sign > 0 else -p.z1

        done: list[tuple[AsmPart, int]] = []
        for i, p in sorted(((i, p) for i, p in enumerate(asm.parts) if _side(asm, p) == side),
                           key=lambda t: near(t[1])):
            inner = [k for q, k in done
                     if near(q) < near(p) - 1e-6 and q.plate.intersection(p.plate).area > MIN_OVERLAP]
            k = max([p.bn.level] + [n + 1 for n in inner])
            done.append((p, k))
            layers[i] = sign * k
    top = max(layers, default=0)
    return [max(top, 0) + 1 if p.bn.pos == "CHOT" else k for p, k in zip(asm.parts, layers)]


def _side(asm: Assembly, p: AsmPart) -> str:
    """Phía tách ra khi nổ: theo tên; linh kiện đặt theo hình chiếu thì theo chiều cao thật so với BASE."""
    if p.view_z is None or p.bn.pos not in ("TREN", "DUOI"):
        return p.bn.pos
    base = next((q for q in asm.parts if q.bn.pos == "BASE"), None)
    if base is None:
        return p.bn.pos
    return "TREN" if p.z0 + p.z1 >= base.z0 + base.z1 else "DUOI"


def explode_offsets(asm: Assembly, amount: float) -> list[float]:
    """Độ dời Z của từng linh kiện ở chế độ nổ (amount 0..1). BASE đứng yên, các lớp tách ra sao cho
    khe hở giữa 2 lớp liền nhau BẰNG NHAU (từ amount 0.1; dưới đó chuyển dần từ vị trí lắp)."""
    x, y, z = asm.size
    layers = explode_layers(asm)
    span: dict[int, tuple[float, float]] = {}
    for p, k in zip(asm.parts, layers):
        lo, hi = span.get(k, (p.z0, p.z1))
        span[k] = min(lo, p.z0), max(hi, p.z1)
    span.setdefault(0, (0.0, 0.0))
    # khe hở hiện có giữa mỗi lớp và lớp liền trong nó (âm = lồng vào nhau)
    gaps: dict[int, tuple[float, int]] = {}
    for sign in (1, -1):
        prev = 0
        for k in sorted((k for k in span if k * sign > 0), key=abs):
            g = span[k][0] - span[prev][1] if sign > 0 else span[prev][0] - span[k][1]
            gaps[k] = g, prev
            prev = k
    # tấm rộng mà mỏng vẫn tách rõ
    even = max([0.0] + [g for g, _ in gaps.values()]) + amount * max(z + 20, 0.45 * max(x, y))
    w = min(1.0, max(0.0, amount) / 0.1)
    shift = {0: 0.0}
    for k in sorted(gaps, key=abs):
        g, prev = gaps[k]
        shift[k] = shift[prev] + (1 if k > 0 else -1) * w * (even - g)
    return [shift[k] for k in layers]


def block_model(base: JigModel, insert) -> JigModel:
    """Mô hình riêng cho nội dung 1 block (toạ độ thế giới tại chỗ đã chèn)."""
    m = copy.copy(base)
    m.layers = {k: dataclasses.replace(v) for k, v in base.layers.items()}
    m.overrides = dict(base.overrides)
    m.plate_hint = None
    m.shapes = {}
    m._laser_entities = []
    m._laser_cache = {}
    for ve in insert.virtual_entities():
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
    inserts, groups = expand(base.doc, base.asm_inserts, lambda n: parse_block_name(n) is not None)
    for name, n in groups:
        add(Issue("info", f"Block cụm '{name}': tự mở lấy {n} linh kiện bên trong."))
    outer = {i.dxf.handle: i.dxf.name for i in base.asm_inserts}
    for ins, handle in inserts:
        name = ins.dxf.name
        cluster = outer.get(handle.split(".")[0], "") if "." in handle else ""
        bn = parse_block_name(name)
        if bn is None:
            add(Issue("warning", f"Block '{name}': tên không ghi vị trí lắp, tạm đặt lên trên tấm nền "
                                 "(chỉnh trên hình chiếu đứng hoặc sửa tên block)."))
            bn = BlockName(strip_standard(name), "TREN", 1, 0.0)
        linked = _step_part(base, ins, bn, cache, add)
        if linked is not None:
            linked.handle, linked.cluster = handle, cluster
            asm.parts.append(linked)
            continue
        key = _transform_key(ins)
        hit = cache.get(key)
        ix, iy, _ = ins.ocs().to_wcs(ins.dxf.insert)
        if hit is None:
            m = block_model(base, ins)
            if m.plate is None:
                add(Issue("error", f"Block '{name}': không có viền phôi (layer 'PHOI <dày>') nên không dựng được."))
                continue
            if len(outer_plates(m)) > 1:
                add(Issue("error", f"Block '{name}': có nhiều viền phôi, mỗi block chỉ được 1 linh kiện."))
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
                                 handle=handle, cluster=cluster))

    asm.read_issues = list(asm.issues)
    asm.source = base.path
    asm.tag = getattr(base, "asm_set", "")
    load_positions(asm)
    read_view_heights(asm, base.view_inserts)
    restack(asm)
    return asm


def _step_part(base: JigModel, ins, bn: BlockName, cache: dict, add) -> AsmPart | None:
    """Linh kiện lấy từ file 3D gốc nếu block được tạo từ file STEP; không được thì None (dựng theo 2D)."""
    from .step_part import find_step_file, load_step_part, place_step_part, step_link
    link = step_link(base.doc, ins)
    if link is None:
        return None
    name = ins.dxf.name
    path = find_step_file(link[0], base.path)
    if path is None:
        add(Issue("error", f"Block '{name}': không tìm thấy file 3D '{link[0]}', dựng tạm theo hình 2D."))
        return None
    try:
        key = ("STEP", path, link[1])
        if key not in cache:
            cache[key] = load_step_part(path, link[1])
        shape, verts, tris, outline, scaled = place_step_part(cache[key], ins)
    except Exception as e:
        add(Issue("error", f"Block '{name}': không đọc được file 3D ({e}), dựng tạm theo hình 2D."))
        return None
    if scaled:
        add(Issue("warning", f"Block '{name}': bị phóng to/thu nhỏ trong CAD, khối 3D vẫn giữ kích thước thật."))
    x0, y0 = float(verts[:, 0].min()), float(verts[:, 1].min())
    return AsmPart(name, bn, None, verts - np.array([x0, y0, 0.0]), tris, [], x0, y0, outline,
                   cache[key].height, named=bn, shape=_shifted(shape, -x0, -y0, 0.0))


def _shifted(shape, x: float, y: float, z: float):
    from .step import _occ
    o = _occ()
    t = o["gp"].gp_Trsf()
    t.SetTranslation(o["gp"].gp_Vec(float(x), float(y), float(z)))
    return o["BRepBuilderAPI"].BRepBuilderAPI_Transform(shape, t, True).Shape()


def restack(asm: Assembly):
    """Xếp lại chiều cao Z theo vị trí hiện tại của từng linh kiện và kiểm tra lại lỗi lắp ghép."""
    asm.issues = list(asm.read_issues)
    add = asm.issues.append
    for p in asm.parts:
        p.z0, p.z1 = 0.0, p.T

    bases = [p for p in asm.parts if p.bn.pos == "BASE"]
    if not bases:
        add(Issue("error", "Thiếu tấm BASE trong khung lắp ghép."))
        _sort_issues(asm)
        return
    base_part = bases[0]
    if len(bases) > 1:
        add(Issue("error", f"Có {len(bases)} block BASE, chỉ cần đúng 1 (lấy '{base_part.block}')."))

    for side in ("TREN", "DUOI"):
        groups: dict[int, list[AsmPart]] = {}
        for p in asm.parts:
            if p.bn.pos == side:
                groups.setdefault(p.bn.level, []).append(p)
        placed: dict[int, list[AsmPart]] = {0: [base_part]}
        for lv in sorted(groups):
            below = max((k for k in placed if k < lv), default=0)
            if below != lv - 1 and any(p.view_z is None for p in groups[lv]):
                add(Issue("warning", f"Có {side.title()}{lv} nhưng thiếu {side.title()}{lv - 1}: "
                                     "xếp tạm lên cấp thấp nhất hiện có."))
            for p in groups[lv]:
                sup = [q for q in placed[below] if q.plate.intersection(p.plate).area > MIN_OVERLAP]
                if p.view_z is not None:                    # hình chiếu đứng quyết định, không cần chỗ đỡ
                    p.z0 = base_part.z0 + p.view_z
                    p.z1 = p.z0 + p.T
                    continue
                if not sup:
                    add(Issue("error", f"'{p.block}' ({side.title()}{lv}) không chồng lên linh kiện nào "
                                       "ở cấp dưới -> lơ lửng, xếp tạm lên cấp đó."))
                    sup = placed[below]
                if side == "TREN":
                    p.z0 = max(q.z1 for q in sup) + p.bn.gap
                    p.z1 = p.z0 + p.T
                else:
                    p.z1 = min(q.z0 for q in sup) - p.bn.gap
                    p.z0 = p.z1 - p.T
            placed[lv] = groups[lv]
    for p in asm.parts:
        if p.bn.pos == "CHOT":
            p.z1 = base_part.z1 + p.bn.gap
            p.z0 = p.z1 - p.T
            if p.view_z is not None:
                p.z0 = base_part.z0 + p.view_z
                p.z1 = p.z0 + p.T
    _check_interference(asm)


def set_position(asm: Assembly, part: AsmPart, pos: str, level: int = 1, gap: float = 0.0):
    """Đổi vị trí lắp của 1 linh kiện (pos: BASE | TREN | DUOI | CHOT) rồi xếp lại.
    Chọn BASE mới thì tấm BASE cũ chuyển thành Tren1."""
    if pos == "BASE":
        for q in asm.parts:
            if q is not part and q.bn.pos == "BASE":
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
    return os.path.splitext(asm.source)[0] + ".lapghep.json"


def _part_keys(asm: Assembly):
    """Khoá lưu của từng linh kiện: tên block + số thứ tự lần chèn."""
    seen: dict[str, int] = {}
    for p in asm.parts:
        k = seen.get(p.block, 0)
        seen[p.block] = k + 1
        yield f"{p.block}#{k}", p


def save_positions(asm: Assembly):
    """Lưu vật liệu đã chọn, màu, tên thay thế, số bộ và bảng phụ; không còn gì khác mặc định thì xoá file."""
    data = {}
    for key, p in _part_keys(asm):
        entry = {}
        if p.material != default_name():
            entry["material"] = p.material
        if p.color:
            entry["color"] = p.color
        if p.alias:
            entry["alias"] = p.alias
        if entry:
            data[key] = entry
    if asm.sort:
        data["_sort"] = [*asm.sort, 3]           # 3: bảng không còn cột Vị trí / Cấp / Khe
    if asm.merged:
        data["_merge"] = sorted(asm.merged)
    if asm.sets != 1:
        data["_sets"] = asm.sets
    if asm.extra:
        data["_extra"] = extra_to_json(asm)
    path = positions_path(asm)
    if data:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    elif asm.tag and os.path.exists(_shared_path(asm)):
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")                        # không để đọc lại thiết lập cũ trong file chung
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
        asm.sets = max(1, int(data.get("_sets", 1)))
        asm.merged = {str(n) for n in data.get("_merge", [])} & set(asm.clusters)
        asm.extra, missing = extra_from_json(data.get("_extra", []), {p.block for p in asm.parts})
        for block in [] if shared else missing:     # file chung: dòng của bộ khác, không phải lỗi
            asm.read_issues.append(Issue("warning", f"Bảng phụ: bản vẽ không còn block '{block}', đã bỏ dòng này."))
        for row in asm.extra:
            if row.material not in PART_DENSITY:
                row.material = ""
        old = []                                     # vị trí đổi bằng bảng ở bản cũ, nay không dùng nữa
        for key, p in _part_keys(asm):
            if key in data:
                d = data[key]
                if "pos" in d:
                    old.append(p.block)
                if d.get("color") in PART_COLORS:
                    p.color = d["color"]
                p.alias = str(d.get("alias", ""))
                if "material" in d:
                    if d["material"] in PART_DENSITY or d["material"] == "":
                        p.material = d["material"]
                    else:
                        asm.read_issues.append(Issue(
                            "warning", f"Vật liệu '{d['material']}' của {p.block} không còn trong danh sách "
                                       f"(Cài đặt → Vật liệu), dùng vật liệu mặc định '{default_name()}'."))
        if old:
            asm.read_issues.append(Issue(
                "warning", f"Vị trí từng đổi trong bảng lắp ghép không còn dùng ({', '.join(sorted(set(old)))}): "
                           "chỉnh trên hình chiếu đứng hoặc sửa tên block."))
    except (OSError, ValueError, KeyError, TypeError):
        asm.read_issues.append(Issue("warning", "File lưu vị trí lắp bị hỏng, dùng vị trí theo tên block."))


def _manifold(p: AsmPart):
    from manifold3d import Manifold, Mesh
    return Manifold(Mesh(vert_properties=p.world_verts().astype(np.float32),
                         tri_verts=np.asarray(p.tris, dtype=np.uint32)))


def _check_interference(asm: Assembly):
    asm.interferences = []
    boxes = []
    for p in asm.parts:
        x0, y0, x1, y1 = p.plate.bounds
        boxes.append((x0, y0, p.z0, x1, y1, p.z1))
    man: dict[int, object] = {}
    for i, a in enumerate(asm.parts):
        for j in range(i + 1, len(asm.parts)):
            b = asm.parts[j]
            A, B = boxes[i], boxes[j]
            if any(A[k] >= B[k + 3] - 1e-6 or B[k] >= A[k + 3] - 1e-6 for k in range(3)):
                continue
            try:
                for k, p in ((i, a), (j, b)):
                    if k not in man:
                        man[k] = _manifold(p)
                inter = man[i] ^ man[j]
                v = inter.volume()
            except Exception:
                continue
            if v > MIN_INTERFERE:
                im = inter.to_mesh()
                iv = np.array(im.vert_properties, dtype=float)[:, :3]
                it = np.array(im.tri_verts, dtype=np.int64)
                asm.interferences.append((a.block, b.block, float(v), iv, it))
                asm.issues.append(Issue("error", f"'{a.block}' và '{b.block}' chạm nhau "
                                                 f"(thể tích chồng {v:.1f} mm³)."))
    _sort_issues(asm)


def _sort_issues(asm: Assembly):
    order = {"error": 0, "warning": 1, "info": 2}
    asm.issues.sort(key=lambda i: order[i.level])
    ignored.apply(asm, asm.source)


# ------------------------------------------------------------------------------ STEP
def save_assembly_step(asm: Assembly, path: str, name: str = "LAPGHEP"):
    """STEP lắp ráp: mỗi linh kiện là 1 chi tiết riêng, có tên, đặt đúng vị trí (dùng instancing cho chi tiết trùng);
    cụm người dùng chọn ghép (asm.merged) thì cả cụm là 1 chi tiết mang tên block cụm. Trả về thể tích (mm³)."""
    from .step import _fn, build_step_shape, save_step, shape_volume
    from .step_mesh import mesh_shape
    asm = asm.only_shown()
    cache: dict[int, object] = {}
    items = []   # (base_shape, (x0, y0, z0), part_name, màu)
    bodies: dict[str, list] = {}    # lần chèn cụm cần ghép -> [(linh kiện, khối đã đặt đúng chỗ)]
    for p in asm.parts:
        shape = p.shape
        if shape is None:
            if id(p.model) not in cache:
                if p.model.layers_of("VTOOL"):          # dao vát V chỉ có trong khối lưới
                    v, t, _ = build_solid(p.model, coarse=0.05)
                    cache[id(p.model)] = mesh_shape(v, t)
                else:
                    cache[id(p.model)] = build_step_shape(p.model)
            shape = cache[id(p.model)]
        if p.cluster in asm.merged:
            bodies.setdefault(p.handle.split(".")[0], []).append((p, _shifted(shape, p.x0, p.y0, p.z0)))
        else:
            items.append((shape, (p.x0, p.y0, p.z0), p.name, part_rgb(p.color)))
    for members in bodies.values():
        # gom nguyên các thân vào 1 chi tiết, không hợp khối (Fuse): bộ vài chục linh kiện hợp hàng phút không xong
        colors = {p.color for p, _ in members}
        items.append((_compound([s for _, s in members]), (0.0, 0.0, 0.0), members[0][0].cluster,
                      part_rgb(colors.pop() if len(colors) == 1 else "")))
    comp = _compound([_shifted(sh, x0, y0, z0) for sh, (x0, y0, z0), *_ in items])
    vol = shape_volume(comp)
    try:
        _write_named(path, items, name, _fn)
    except Exception:
        import traceback
        traceback.print_exc()
        save_step(path, comp, name)      # không có tên từng chi tiết nhưng vẫn đúng vị trí
    return vol


def _compound(shapes):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    comp = TopoDS_Compound()
    bb = BRep_Builder()
    bb.MakeCompound(comp)
    for s in shapes:
        bb.Add(comp, s)
    return comp


def _write_named(path, items, name, _fn):
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.Interface import Interface_Static
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool

    from .step import quantity_color
    _fn(Interface_Static, "SetCVal")("write.step.unit", "MM")
    app = _fn(XCAFApp_Application, "GetApplication")()
    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    app.InitDocument(doc)
    st = _fn(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main())
    colors = _fn(XCAFDoc_DocumentTool, "ColorTool")(doc.Main())
    top = st.NewShape()
    _fn(TDataStd_Name, "Set")(top, TCollection_ExtendedString(name))
    # linh kiện cùng khối + cùng tên dùng chung 1 PRODUCT với nhiều TopLoc_Location (nhỏ file, đúng BOM trong CAD)
    protos: dict[tuple, object] = {}
    for sh, (x0, y0, z0), nm, rgb in items:
        pkey = (id(sh), nm, rgb)
        lab = protos.get(pkey)
        if lab is None:
            lab = st.AddShape(sh, False)
            _fn(TDataStd_Name, "Set")(lab, TCollection_ExtendedString(nm))
            if rgb:
                colors.SetColor(lab, quantity_color(rgb), XCAFDoc_ColorType.XCAFDoc_ColorSurf)
            protos[pkey] = lab
        tr = gp_Trsf()
        tr.SetTranslation(gp_Vec(float(x0), float(y0), float(z0)))
        st.AddComponent(top, lab, TopLoc_Location(tr))
    st.UpdateAssemblies()
    w = STEPCAFControl_Writer()
    w.Transfer(doc, STEPControl_AsIs)
    if w.Write(path) != IFSelect_RetDone:
        raise RuntimeError("Ghi file STEP thất bại")
