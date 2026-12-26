"""Khung bản vẽ tự động: mỗi linh kiện `KTDxxxxxx-xx` 1 khung (công ty), điền thông tin theo bảng BOM.

Khung mẫu (DXF của công ty) là template:
  - nét kín trên layer `khungin` (ngoài cùng) = cửa sổ khi in PDF;
  - viền trong (nét kín nhỏ hơn) và bảng tên ở góc dưới; vùng vẽ = viền trong, bỏ dải bảng tên / yêu cầu kỹ thuật;
  - chữ giữ chỗ (MTEXT): `mã bản vẽ`, `mã hạng mục`, `vật liệu`, `phương pháp xử lý`, `số lượng`, `ngày tháng`
    được thay bằng giá trị lấy từ BOM; chữ khác trong khung giữ nguyên.

Mỗi khung gồm: hình chiếu chính (bản vẽ 2D của block, GIỮ NGUYÊN tỉ lệ 1:1), hình chiếu đứng đặt phía trên (đường
bao + nét đứt cho hốc/lỗ), kích thước dài × rộng (dài kéo xuống dưới, rộng sang phải), chiều dày bên phải hình chiếu
đứng, danh sách layer bên trái hình chiếu chính. Chỉ khung được scale (mức cố định 1×, 1.5×, 2×…); chữ kích thước
tỉ lệ với bề rộng khung. Các khung xếp 1 hàng, cách nhau đủ để không đè, thẳng hàng theo đáy khung.

Lệnh xuất PDF đọc lại các khung trong DXF gốc (nét `khungin` mang XDATA `JIG2D3D`), khung nào đã có bản vẽ
linh kiện bên trong mới xuất (xem `find_frames`, `frame_filled`).
Phần này không phụ thuộc Qt; vẽ PDF nằm ở `ui/sheet_pdf.py`.
"""
from __future__ import annotations

import datetime
import json
import os
import re
from dataclasses import asdict, dataclass, field

import ezdxf
import numpy as np
from ezdxf.math import Matrix44
from shapely.geometry import box

from . import safe_file
from .naming_config import normalize
from .rules import is_cnc_engrave_layer, parse_layer

FRAME_LAYER = "khungin"
APP_ID = "JIG2D3D"
CODE_RE = re.compile(r"KTD\d{6}-\d{2}", re.IGNORECASE)
ITEM_RE = re.compile(r"KTD\d{6}", re.IGNORECASE)
# mức scale khung 0.25× … 32×, mỗi mức hơn nhau 4% để bản vẽ to sát "tỉ lệ bản vẽ so với khung"
LEVELS = tuple(round(1.04 ** i, 3) for i in range(-35, 89))
SAME_LEVEL_RATIO = 1.2            # các khung chênh nhau không quá thế này thì dùng chung 1 mức
SKIP_LAYERS = {"98", "centerline", "center", "dim", "0", "defpoints"}   # không liệt kê trong danh sách layer
FIELDS = {                        # chữ giữ chỗ (đã normalize = chữ hoa không dấu) -> tên trường
    "MA BAN VE": "code", "MA HANG MUC": "item", "VAT LIEU": "material",
    "PHUONG PHAP XU LY": "finish", "SO LUONG": "qty", "NGAY THANG": "date",
}
TEMPLATE_LAYERS = {"0", "khungin", "khung bv", "dim", "defpoints", "a"}


@dataclass
class SheetOptions:
    template: str = ""             # đường dẫn DXF khung mẫu
    dim_ratio: float = 1 / 75      # chữ kích thước = bề rộng khung × tỉ lệ này (1/100 … 1/50)
    list_ratio: float = 1 / 80     # chữ danh sách layer = chiều cao khung × tỉ lệ này
    gap_ratio: float = 0.10        # khoảng cách giữa các khung = tỉ lệ × bề rộng khung lớn nhất
    fill_ratio: float = 0.70       # bản vẽ (cả chữ, kích thước) được chiếm tối đa tỉ lệ này của vùng vẽ
    layer_pos: str = "auto"        # danh sách layer: 'auto' | 'left' | 'top' (auto: linh kiện dài thì để phía trên)
    auto_pdf: bool = True          # tự xuất lại PDF khi DXF đổi

    def clamp(self) -> "SheetOptions":
        self.dim_ratio = min(max(self.dim_ratio, 1 / 100), 1 / 50)
        self.list_ratio = min(max(self.list_ratio, 1 / 200), 1 / 20)
        self.gap_ratio = min(max(self.gap_ratio, 0.02), 1.0)
        self.fill_ratio = min(max(self.fill_ratio, 0.30), 0.95)
        if self.layer_pos not in ("auto", "left", "top"):
            self.layer_pos = "auto"
        return self


def options_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".jig2d3d", "khung_ban_ve.json")


def load_options(path: str | None = None) -> SheetOptions:
    p = path or options_path()
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        keys = SheetOptions.__dataclass_fields__
        opt = SheetOptions(**{k: v for k, v in d.items() if k in keys}).clamp()
        safe_file.read_ok(p)
        return opt
    except (OSError, ValueError, TypeError, AttributeError) as e:
        safe_file.read_failed(p, e)
        return SheetOptions()


def save_options(opt: SheetOptions, path: str | None = None) -> None:
    p = path or options_path()
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    safe_file.write_json(p, asdict(opt.clamp()), indent=2)


# ------------------------------------------------------------------ mã linh kiện
def part_code(block: str) -> str:
    """'KTD123456-01' trong tên block (rỗng nếu không phải linh kiện cần xuất khung)."""
    m = CODE_RE.search(block or "")
    return m.group(0).upper() if m else ""


def item_code(code: str) -> str:
    m = ITEM_RE.search(code or "")
    return m.group(0).upper() if m else ""


def code_order(code: str) -> tuple:
    """-01 trước -02…: theo 2 số cuối, rồi theo mã hạng mục."""
    return (int(code[-2:]), code) if code else (10 ** 6, "")


@dataclass
class SheetItem:
    """1 dòng BOM -> 1 khung."""
    block: str
    code: str                 # KTDxxxxxx-xx
    item: str                 # KTDxxxxxx
    material: str = ""        # 'vật liệu' (không kèm bề mặt)
    finish: str = "-"         # phương pháp xử lý bề mặt (không có thì "-")
    qty: int = 1              # tổng số lượng (cột SL tổng)


def collect_items(asm, selected=None) -> list[SheetItem]:
    """Các linh kiện KTDxxxxxx-xx của bộ lắp ghép, gộp linh kiện giống nhau (1 dòng BOM = 1 khung).
    `selected`: tập handle/tên block được tích in; None = tất cả linh kiện KTD."""
    from .materials import finish_of, material_label
    groups: dict[tuple, list] = {}
    for p in asm.parts:
        code = part_code(p.block)
        if not code or p.model is None:
            continue
        if selected is not None and not (p.block in selected or p.handle in selected):
            continue
        x0, y0, x1, y1 = p.plate.bounds
        key = (code, p.alias, round(x1 - x0, 2), round(y1 - y0, 2), round(p.T, 2), p.material)
        groups.setdefault(key, []).append(p)
    items = []
    for (code, _a, _w, _h, _t, material), same in groups.items():
        items.append(SheetItem(same[0].block, code, item_code(code), material_label(material) if material else "",
                               finish_of(material) or "-", len(same) * max(1, int(getattr(asm, "sets", 1) or 1))))
    return sorted(items, key=lambda i: code_order(i.code))


# ------------------------------------------------------------------ khung mẫu
@dataclass
class Template:
    doc: object
    frame: tuple                 # (x0, y0, x1, y1) – cửa sổ in
    area: tuple                  # vùng vẽ (toạ độ template)
    entities: list = field(default_factory=list)
    fields: dict = field(default_factory=dict)      # tên trường -> MTEXT giữ chỗ
    cells: dict = field(default_factory=dict)       # tên trường -> ô chứa (xmin, ymin, xmax, ymax) nếu tìm được

    @property
    def size(self) -> tuple:
        return self.frame[2] - self.frame[0], self.frame[3] - self.frame[1]


def _poly_box(e):
    pts = [(p[0], p[1]) for p in e.get_points("xy")]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _is_rect(e) -> bool:
    return e.dxftype() == "LWPOLYLINE" and e.closed and len(list(e.get_points("xy"))) == 4


def read_template(path: str) -> Template:
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    frames = [e for e in msp if _is_rect(e) and e.dxf.layer.casefold() == FRAME_LAYER]
    if not frames:
        raise ValueError(f"Khung mẫu không có nét chữ nhật kín trên layer '{FRAME_LAYER}'.")
    fb = max((_poly_box(e) for e in frames), key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    eps = 1e-6

    def inside(b):
        return b[0] >= fb[0] - eps and b[1] >= fb[1] - eps and b[2] <= fb[2] + eps and b[3] <= fb[3] + eps

    ents, boxes = [], []
    for e in msp:
        t = e.dxftype()
        if t == "DIMENSION":
            continue
        try:
            b = _entity_box(e)
        except Exception:
            continue
        if b is not None and inside(b):
            ents.append(e)
            boxes.append((e, b))
    # viền trong: nét chữ nhật kín lớn nhất nằm trong cửa sổ (không kể chính cửa sổ)
    inner = [b for e, b in boxes if _is_rect(e) and e.dxf.layer.casefold() != FRAME_LAYER]
    ib = max(inner, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])) if inner else fb
    # dải bảng tên: đỉnh cao nhất của các nét nằm ở nửa dưới viền trong (không kể chính viền và vạch chia ở mép)
    half = ib[1] + 0.5 * (ib[3] - ib[1])
    top = ib[1]
    for e, b in boxes:
        if e.dxftype() in ("MTEXT", "TEXT") or _is_rect(e):
            continue
        if b[3] > half:
            continue
        if b[2] <= ib[0] + 1.0 or b[0] >= ib[2] - 1.0 or b[3] <= ib[1] + 1.0:
            continue                # ngoài viền trong (vạch chia vùng ở lề khung), không phải bảng tên
        on_edge = (abs(b[0] - b[2]) < eps and (abs(b[0] - ib[0]) < 1.0 or abs(b[0] - ib[2]) < 1.0)) or \
                  (abs(b[1] - b[3]) < eps and (abs(b[1] - ib[1]) < 1.0 or abs(b[1] - ib[3]) < 1.0))
        short_tick = max(b[2] - b[0], b[3] - b[1]) < 0.06 * (ib[2] - ib[0]) and (
            min(abs(b[0] - ib[0]), abs(b[2] - ib[2]), abs(b[1] - ib[1]), abs(b[3] - ib[3])) < 1.0)
        if on_edge or short_tick:
            continue
        top = max(top, b[3])
    area = (ib[0], top, ib[2], ib[3])
    fields = {}
    for e in ents:
        if e.dxftype() == "MTEXT":
            k = FIELDS.get(normalize(e.plain_text().strip()))
            if k and k not in fields:
                fields[k] = e
    tpl = Template(doc, fb, area, ents, fields)
    segs = _axis_segments(ents)
    for k, e in fields.items():
        cell = _cell_around(segs, e.dxf.insert.x + 1.0, e.dxf.insert.y - 0.5 * e.dxf.char_height)
        if cell:
            tpl.cells[k] = cell
    return tpl


def _axis_segments(ents) -> tuple:
    """Các đoạn thẳng đứng / ngang của khung mẫu: ([(x, y0, y1)], [(y, x0, x1)])."""
    ver, hor = [], []

    def add(a, b):
        if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) > 1e-6:
            ver.append((a[0], min(a[1], b[1]), max(a[1], b[1])))
        elif abs(a[1] - b[1]) < 1e-6 and abs(a[0] - b[0]) > 1e-6:
            hor.append((a[1], min(a[0], b[0]), max(a[0], b[0])))

    for e in ents:
        if e.dxftype() == "LINE":
            add(e.dxf.start, e.dxf.end)
        elif e.dxftype() == "LWPOLYLINE":
            pts = [(p[0], p[1]) for p in e.get_points("xy")]
            for a, b in zip(pts, pts[1:] + (pts[:1] if e.closed else [])):
                add(a, b)
    return ver, hor


def _cell_around(segs: tuple, px: float, py: float, eps: float = 0.6):
    """Ô nhỏ nhất bao điểm (px, py) bởi các nét ngang / dọc của bảng tên; không đủ 4 cạnh thì None."""
    ver, hor = segs
    xs_l = [x for x, y0, y1 in ver if x <= px and y0 - eps <= py <= y1 + eps]
    xs_r = [x for x, y0, y1 in ver if x >= px and y0 - eps <= py <= y1 + eps]
    ys_b = [y for y, x0, x1 in hor if y <= py and x0 - eps <= px <= x1 + eps]
    ys_t = [y for y, x0, x1 in hor if y >= py and x0 - eps <= px <= x1 + eps]
    if not (xs_l and xs_r and ys_b and ys_t):
        return None
    return max(xs_l), max(ys_b), min(xs_r), min(ys_t)


def _entity_box(e):
    from ezdxf import bbox
    if e.dxftype() in ("MTEXT", "TEXT"):          # hộp chữ phụ thuộc font/độ rộng khai báo: lấy điểm chèn
        p = e.dxf.insert
        return p.x, p.y, p.x, p.y
    b = bbox.extents([e], fast=True)
    if not b.has_data:
        return None
    return b.extmin.x, b.extmin.y, b.extmax.x, b.extmax.y


# ------------------------------------------------------------------ hình học linh kiện (theo hệ toạ độ block)
@dataclass
class PartGeom:
    block: str
    bounds: tuple               # viền phôi trong toạ độ block
    T: float
    layers: list                # tên layer theo thứ tự in
    hidden: list                # nét đứt hình chiếu đứng: [(x0, z0, x1, z1)] theo toạ độ (x block, z)

    @property
    def W(self) -> float:
        return self.bounds[2] - self.bounds[0]

    @property
    def H(self) -> float:
        return self.bounds[3] - self.bounds[1]


def layer_hidden(name: str) -> bool:
    n = name.strip().casefold()
    return n in SKIP_LAYERS or bool(re.match(r"^98(\s|$)", n))


def layer_sort_key(model, name: str) -> tuple:
    """PHOI, phay mặt trước (sâu dần), vát mặt trước, phay mặt sau (sâu dần), vát mặt sau, còn lại."""
    r = model.rule(name)
    depth = r.depth if r.depth is not None else 0.0
    if r.kind == "PHOI":
        grp = 0
    elif r.kind == "F":
        grp = 1
    elif r.kind in ("VAT", "VTOOL", "DAO"):
        grp = 2 if r.side != "B" else 4
    elif r.kind == "B":
        grp = 3
    else:
        grp = 5
    return grp, depth, name.casefold()


def block_layers(doc, block: str) -> list[str]:
    seen = []
    for e in doc.blocks.get(block):
        n = e.dxf.layer
        if n not in seen:
            seen.append(n)
    return seen


def part_geom(base_model, block: str) -> PartGeom | None:
    """Phân tích block ở gốc toạ độ của chính nó (không xoay, không dời)."""
    from ezdxf.entities import Insert
    from .assembly import block_model
    doc = base_model.doc
    ins = Insert.new(dxfattribs={"name": block, "insert": (0, 0, 0), "layer": "0"}, doc=doc)
    m = block_model(base_model, ins)
    if m.plate is None or not m.thickness:
        return None
    names = [n for n in block_layers(doc, block) if not layer_hidden(n)]
    names.sort(key=lambda n: layer_sort_key(m, n))
    T = float(m.thickness)
    hidden = []
    for n, reg in m.regions.items():
        r = m.rule(n)
        if r.kind not in ("F", "B", "THR") or reg.is_empty:
            continue
        for g in getattr(reg, "geoms", [reg]):
            if g.is_empty:
                continue
            x0, _, x1, _ = g.bounds
            if r.kind == "THR" or not r.depth:
                z0, z1 = 0.0, T
            elif r.kind == "F":
                z0, z1 = max(0.0, T - r.depth), T
            else:
                z0, z1 = 0.0, min(T, r.depth)
            hidden.append((x0, z0, x1, z1))
    return PartGeom(block, tuple(m.plate.bounds), T, names, hidden)


# ------------------------------------------------------------------ dựng khung
@dataclass
class Frame:
    item: SheetItem
    geom: PartGeom
    k: float = 1.0
    x: float = 0.0              # góc trái-dưới khung trong file xuất
    y: float = 0.0


def _text_w(text: str, h: float) -> float:
    return sum(h * (1.0 if ord(c) > 0x2E80 else 0.62) for c in text)


def _list_w(text: str, h: float) -> float:
    """Bề rộng tên layer: chữ Times in hoa cao h rộng tới ~0.85h, ước hẹp hơn thì chữ đè lên hình."""
    return sum(h * (1.35 if ord(c) > 0x2E80 else 0.85) for c in text)


LIST_TOP_BOOST = 1.25          # danh sách layer đặt phía trên: chữ to hơn một chút cho dễ đọc
LONG_ASPECT = 2.5              # dài / rộng từ mức này (chế độ auto) thì danh sách layer lên phía trên


def list_mode(g: PartGeom, opt: SheetOptions) -> str:
    if not g.layers:
        return "left"
    if opt.layer_pos in ("left", "top"):
        return opt.layer_pos
    return "top" if g.W >= LONG_ASPECT * g.H else "left"


@dataclass
class Layout:
    mode: str                  # vị trí danh sách layer: 'left' | 'top'
    th: float                  # chữ kích thước
    lh: float                  # chữ danh sách layer
    box: tuple                 # (xmin, ymin, xmax, ymax) nội dung, gốc (0, 0) = góc trái-dưới hình chiếu chính
    front_y: float             # đáy hình chiếu đứng
    cols: list = field(default_factory=list)   # chế độ 'top': các cột tên layer


def make_layout(g: PartGeom, opt: SheetOptions, tw: float, th_frame: float, k: float) -> Layout:
    """Bố cục (đơn vị mm thật) của 1 khung scale k: hình chính, hình đứng phía trên, kích thước dưới / phải,
    danh sách layer bên trái (linh kiện thường) hoặc phía trên hình đứng (linh kiện dài)."""
    mode = list_mode(g, opt)
    th = opt.dim_ratio * tw * k
    lh = opt.list_ratio * th_frame * k * (LIST_TOP_BOOST if mode == "top" else 1.0)
    front_y = g.H + 2.5 * th
    right = g.W + 5.0 * th + _text_w(f"{g.W:.1f}", th)
    top = front_y + g.T
    left = 0.0
    cols: list = []
    if g.layers and mode == "left":
        list_w = max(_list_w(n, lh) for n in g.layers)
        left = -(list_w + 2.0 * lh)
        top = max(top, g.H, 1.7 * lh * len(g.layers))
    elif g.layers:
        col_w = max(_list_w(n, lh) for n in g.layers) + 3.0 * lh
        n_cols = max(1, min(len(g.layers), int(g.W // col_w)))
        rows = -(-len(g.layers) // n_cols)
        cols = [g.layers[i * rows:(i + 1) * rows] for i in range(n_cols) if g.layers[i * rows:(i + 1) * rows]]
        top += 3.0 * lh + 1.7 * lh * rows
        right = max(right, col_w * len(cols))
    return Layout(mode, th, lh, (left, -3.2 * th, right, top), front_y, cols)


def choose_level(g: PartGeom, area: tuple, opt: SheetOptions, tw: float, th_frame: float) -> float:
    """Mức nhỏ nhất mà bản vẽ chiếm không quá `fill_ratio` vùng vẽ."""
    aw, ah = area[2] - area[0], area[3] - area[1]
    for k in LEVELS:
        l, b, r, t = make_layout(g, opt, tw, th_frame, k).box
        if (r - l) <= opt.fill_ratio * aw * k and (t - b) <= opt.fill_ratio * ah * k:
            return k
    return LEVELS[-1]


def plan_frames(items: list[SheetItem], geoms: dict, tpl: Template, opt: SheetOptions) -> list[Frame]:
    tw, thf = tpl.size
    frames = [Frame(i, geoms[i.block]) for i in items if i.block in geoms]
    for f in frames:
        f.k = choose_level(f.geom, tpl.area, opt, tw, thf)
    if frames:
        lo, hi = min(f.k for f in frames), max(f.k for f in frames)
        if hi / lo <= SAME_LEVEL_RATIO:
            for f in frames:
                f.k = hi
    gap = opt.gap_ratio * tw * max((f.k for f in frames), default=1.0)
    x = 0.0
    for f in frames:
        f.x, f.y = x, 0.0
        x += tw * f.k + gap
    return frames


def _add_value(msp, e, value: str, cell: tuple | None = None):
    """MTEXT mới mang giá trị, thay cho chữ giữ chỗ. Không sao chép chữ cũ: MTEXT của CAD còn dữ liệu cột và
    thụt đầu dòng ẩn, làm CAD đặt chữ lệch ô. Có ô chứa thì căn GIỮA ô, chữ to vừa phải theo chiều cao ô và
    thu nhỏ nếu dài quá bề rộng ô."""
    at = {k: e.dxf.get(k) for k in ("layer", "style", "color", "true_color", "char_height", "attachment_point",
                                     "insert", "width") if e.dxf.hasattr(k)}
    if cell:
        x0, y0, x1, y1 = cell
        w, h = x1 - x0, y1 - y0
        ch = max(e.dxf.char_height, min(0.45 * h, 6.5))
        need = _text_w(value, ch)
        if need > 0.92 * w:
            ch = max(0.6 * ch, ch * 0.92 * w / need)
        at.update(char_height=ch, insert=(x0 + w / 2, y0 + h / 2, 0), attachment_point=5, width=w * 0.96)
    return msp.add_mtext(value.replace("\\", "\\\\"), dxfattribs=at)


def _ensure_linetype(doc):
    if "DASHED" not in doc.linetypes:
        doc.linetypes.add("DASHED", pattern=[1.0, 0.6, -0.4], description="Dashed")


def build_sheets(items: list[SheetItem], base_model, opt: SheetOptions, out_path: str,
                 today: datetime.date | None = None) -> list[Frame]:
    """Ghi DXF gồm các khung đã điền. `base_model`: JigModel đã đọc bản vẽ gốc (có `doc`)."""
    tpl = read_template(opt.template)
    src = base_model.doc
    geoms, missing = {}, []
    for i in items:
        if i.block in geoms:
            continue
        g = part_geom(base_model, i.block)
        if g is None:
            missing.append(i.block)
        else:
            geoms[i.block] = g
    frames = plan_frames(items, geoms, tpl, opt)
    out = ezdxf.readfile(opt.template)
    msp = out.modelspace()
    for e in list(msp):
        msp.delete_entity(e)
    _ensure_linetype(out)
    out.appids.add(APP_ID) if APP_ID not in out.appids else None
    from ezdxf.addons.importer import Importer
    imp = Importer(src, out)
    for b in {f.item.block for f in frames}:
        for n in block_layers(src, b):
            if n not in out.layers:
                if n in src.layers:
                    imp.import_table("layers", [n])
                else:
                    out.layers.add(n)
        imp.import_block(b)
    imp.finalize()
    date = (today or datetime.date.today()).strftime("%Y-%m-%d")
    tw, thf = tpl.size
    for f in frames:
        _draw_frame(out, msp, tpl, f, opt, date)
    out.saveas(out_path)
    return frames


def _draw_frame(out, msp, tpl: Template, f: Frame, opt: SheetOptions, date: str):
    k = f.k
    fx0, fy0 = tpl.frame[0], tpl.frame[1]
    m = Matrix44.translate(-fx0, -fy0, 0) @ Matrix44.scale(k, k, 1) @ Matrix44.translate(f.x, f.y, 0)
    values = {"code": f.item.code, "item": f.item.item, "material": f.item.material, "finish": f.item.finish,
              "qty": f"{f.item.qty} pcs", "date": date}
    texts = {id(e): (values.get(key, ""), tpl.cells.get(key)) for key, e in tpl.fields.items()}
    for e in tpl.entities:
        if id(e) in texts:
            c = _add_value(msp, e, *texts[id(e)])
        else:
            c = e.copy()
            msp.add_entity(c)
        c.transform(m)
        if c.dxftype() == "LWPOLYLINE" and c.dxf.layer.casefold() == FRAME_LAYER and c.closed:
            c.set_xdata(APP_ID, [(1000, "KHUNG"), (1000, f.item.code), (1000, f.item.item), (1000, f.item.block)])
    # --- nội dung trong vùng vẽ
    g = f.geom
    ly = make_layout(g, opt, tpl.size[0], tpl.size[1], k)
    th, lh = ly.th, ly.lh
    l, b, r, t = ly.box
    ax0 = (tpl.area[0] - fx0) * k + f.x
    ay0 = (tpl.area[1] - fy0) * k + f.y
    aw, ah = (tpl.area[2] - tpl.area[0]) * k, (tpl.area[3] - tpl.area[1]) * k
    ox = ax0 + (aw - (r - l)) / 2 - l           # gốc hình chiếu chính (góc trái-dưới viền phôi)
    oy = ay0 + (ah - (t - b)) / 2 - b
    ref = msp.add_blockref(g.block, (ox - g.bounds[0], oy - g.bounds[1]), dxfattribs={"layer": "0"})
    ref.set_xdata(APP_ID, [(1000, "PART"), (1000, f.item.code)])
    # hình chiếu đứng
    fy = oy + ly.front_y
    lt = {"layer": "0"}
    msp.add_lwpolyline([(ox, fy), (ox + g.W, fy), (ox + g.W, fy + g.T), (ox, fy + g.T)], close=True, dxfattribs=lt)
    dash = {"layer": "0", "linetype": "DASHED", "ltscale": max(th * 0.8, 0.1)}
    for hx0, hz0, hx1, hz1 in g.hidden:
        x0, x1 = ox + hx0 - g.bounds[0], ox + hx1 - g.bounds[0]
        msp.add_line((x0, fy + hz0), (x0, fy + hz1), dxfattribs=dash)
        msp.add_line((x1, fy + hz0), (x1, fy + hz1), dxfattribs=dash)
        if hz0 > 1e-6:
            msp.add_line((x0, fy + hz0), (x1, fy + hz0), dxfattribs=dash)
        if hz1 < g.T - 1e-6:
            msp.add_line((x0, fy + hz1), (x1, fy + hz1), dxfattribs=dash)
    # kích thước
    ov = {"dimtxt": th, "dimasz": th * 0.8, "dimexe": th * 0.4, "dimexo": th * 0.3, "dimgap": th * 0.3,
          "dimtad": 1, "dimdec": 1, "dimzin": 8, "dimtxsty": "Standard"}
    da = {"layer": "DIM"}
    off = 2.5 * th
    msp.add_linear_dim((ox, oy - off), (ox, oy), (ox + g.W, oy), dimstyle="Standard", override=ov,
                       dxfattribs=da).render()
    msp.add_linear_dim((ox + g.W + off, oy), (ox + g.W, oy), (ox + g.W, oy + g.H), angle=90, dimstyle="Standard",
                       override=ov, dxfattribs=da).render()
    msp.add_linear_dim((ox + g.W + off, fy), (ox + g.W, fy), (ox + g.W, fy + g.T), angle=90, dimstyle="Standard",
                       override=ov, dxfattribs=da).render()
    # danh sách layer: mỗi dòng 1 chữ nằm trên chính layer đó (cùng màu, tắt / mở cùng layer)
    def add_name(name, x, y, attach):
        # chữ trên layer khắc (laser, CNC) sẽ bị khắc khi chép về DXF gốc: để layer '0', chỉ lấy màu
        at = {"layer": name, "char_height": lh, "attachment_point": attach, "insert": (x, y, 0)}
        if parse_layer(name).kind == "LASER" or is_cnc_engrave_layer(name):
            at.update(layer="0", color=out.layers.get(name).color)
        msp.add_mtext(name.replace("\\", "\\\\"), dxfattribs=at)
    step = 1.7 * lh
    if ly.mode == "left" and g.layers:        # bên trái hình chính, căn trái, đỉnh ngang mép trên hình chính
        for i, name in enumerate(g.layers):
            add_name(name, ox + l, oy + g.H - i * step, 1)        # l: mép trái của bố cục
    elif ly.cols:                             # phía trên hình đứng, chia cột, căn trái theo hình chính
        col_w = max(_list_w(n, lh) for n in g.layers) + 3.0 * lh
        y_top = fy + g.T + 3.0 * lh + step * max(len(c) for c in ly.cols)
        for i, names in enumerate(ly.cols):
            for j, name in enumerate(names):
                add_name(name, ox + i * col_w, y_top - j * step, 1)


# ------------------------------------------------------------------ đọc lại khung trong DXF gốc
@dataclass
class FrameInfo:
    bounds: tuple               # (x0, y0, x1, y1) cửa sổ in
    code: str = ""              # KTDxxxxxx-xx (rỗng nếu khung không có XDATA)
    item: str = ""
    filled: bool = False        # có bản vẽ linh kiện bên trong


def find_frames(doc) -> list[FrameInfo]:
    msp = doc.modelspace()
    out = []
    for e in msp:
        if not (_is_rect(e) and e.dxf.layer.casefold() == FRAME_LAYER):
            continue
        fi = FrameInfo(_poly_box(e))
        try:
            xd = e.get_xdata(APP_ID)
            vals = [v for _c, v in xd]
            if vals and vals[0] == "KHUNG":
                fi.code = vals[1] if len(vals) > 1 else ""
                fi.item = vals[2] if len(vals) > 2 else ""
        except ezdxf.DXFValueError:
            pass
        out.append(fi)
    out.sort(key=lambda f: (f.bounds[0], f.bounds[1]))
    if not out:
        return out
    ents = list(msp)
    first = np.array([_first_point(e) for e in ents], dtype=float).reshape(-1, 2)
    for fi in out:
        fi.filled = frame_filled(ents, fi.bounds, first)
    return out


def _first_point(e) -> tuple[float, float]:
    """1 điểm của nét (đỉnh đầu / điểm chèn), nan nếu phải xét kỹ: nét có điểm này ngoài cửa sổ thì chắc chắn
    không nằm trọn trong cửa sổ, khỏi tính hộp bao."""
    t = e.dxftype()
    if t in ("LINE", "LWPOLYLINE") and tuple(e.dxf.get("extrusion", (0, 0, 1))) == (0, 0, 1):
        if t == "LWPOLYLINE" and len(e.lwpoints.values):
            return tuple(e.lwpoints.values[0][:2])
        if t == "LINE":
            return e.dxf.start.x, e.dxf.start.y
    return float("nan"), float("nan")


def frame_filled(msp, b: tuple, first=None) -> bool:
    """Có INSERT nằm trong cửa sổ, hoặc nét ở layer ngoài layer của khung (bản vẽ đã nổ).
    first: `_first_point` của từng đối tượng, để bỏ nhanh hàng chục nghìn nét nằm ngoài cửa sổ."""
    win = box(*b)
    if first is not None:
        x, y, m = first[:, 0], first[:, 1], 1e-3
        out = (x < b[0] - m) | (x > b[2] + m) | (y < b[1] - m) | (y > b[3] + m)
        msp = [e for e, far in zip(msp, out.tolist()) if not far]
    for e in msp:
        t = e.dxftype()
        if t in ("DIMENSION",):
            continue
        n = e.dxf.layer.casefold()
        if t != "INSERT" and n in TEMPLATE_LAYERS:
            continue
        if t == "INSERT":
            if win.contains(_pt(e.dxf.insert)):
                return True
            continue
        try:
            eb = _entity_box(e)
        except Exception:
            continue
        if eb is not None and win.contains(box(*eb)):
            return True
    return False


def _pt(v):
    from shapely.geometry import Point
    return Point(v[0], v[1])
