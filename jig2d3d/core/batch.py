"""Xuất hàng loạt: 1 file DXF gộp nhiều linh kiện, mỗi viền phôi (layer PHOI) là 1 linh kiện.

Tên linh kiện = chữ (TEXT/MTEXT) nằm ngay bên dưới viền phôi; không có chữ thì đặt theo
"năm tháng ngày + số thứ tự" (vd 20261210_01).

Bản vẽ có khung layer 'xuatbanve' thì chỉ lấy linh kiện nằm hẳn trong khung.
"""
from __future__ import annotations

import copy
import dataclasses
import datetime
import re
from dataclasses import dataclass, field

import numpy as np
import shapely
from ezdxf import bbox as dxfbbox
from shapely.geometry import Polygon, box

from ..i18n import tr

from .bom import strip_standard
from .model import JigModel
from .part_colors import part_rgb
from .rules import parse_layer
from .solid import build_solid, mesh_volume

MAX_GAP_ABS = 60.0      # chữ cách mép dưới phôi tối đa (mm) hoặc 0.75 chiều cao phôi, lấy số lớn hơn
MAX_GAP_REL = 0.75


@dataclass
class Part:
    index: int                 # số thứ tự (từ 1), xếp từ trên xuống dưới, trái sang phải
    plate: Polygon
    layer: str
    label: str = ""            # chữ đọc được bên dưới phôi ("" = không có)
    default: str = ""          # tên tự đặt: năm tháng ngày + số thứ tự

    @property
    def name(self) -> str:
        return self.label or self.default


@dataclass
class Selection:
    """Linh kiện sẽ xuất, và những gì bị khung 'xuatbanve' loại ra."""
    parts: list[Part]
    outside: int = 0                                    # số linh kiện nằm ngoài khung
    crossing: list[str] = field(default_factory=list)   # tên các linh kiện vắt ngang mép khung


def safe_name(s: str, limit: int = 80) -> str:
    """Làm sạch chuỗi để dùng làm tên file Windows."""
    s = re.sub(r"[\x00-\x1f<>:\"/\\|?*]", " ", s or "")
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:limit].rstrip(" .")


def unique_names(names: list[str]) -> list[str]:
    """Trùng tên (không phân biệt hoa/thường) thì thêm _2, _3…"""
    seen: dict[str, int] = {}
    out = []
    for n in names:
        k = n.lower()
        seen[k] = seen.get(k, 0) + 1
        out.append(n if seen[k] == 1 else f"{n}_{seen[k]}")
    # tên đã thêm hậu tố có thể lại trùng tên khác: lặp cho tới khi hết trùng
    used: set[str] = set()
    for i, n in enumerate(out):
        base, k = n, 2
        while n.lower() in used:
            n = f"{base}_{k}"
            k += 1
        used.add(n.lower())
        out[i] = n
    return out


def _order(polys: list[Polygon]) -> list[int]:
    """Thứ tự đọc: hàng từ trên xuống, trong hàng từ trái sang phải."""
    info = [(i, p.centroid.x, p.centroid.y, p.bounds[3] - p.bounds[1]) for i, p in enumerate(polys)]
    info.sort(key=lambda t: -t[2])
    rows: list[list] = []
    for t in info:
        for r in rows:
            if abs(r[0][2] - t[2]) < 0.5 * min(r[0][3], t[3]):
                r.append(t)
                break
        else:
            rows.append([t])
    return [t[0] for r in rows for t in sorted(r, key=lambda t: t[1])]


def _texts(doc):
    """[(chữ, tâm x, y đỉnh chữ, tâm y)] của mọi TEXT/MTEXT trong modelspace."""
    out = []
    for e in doc.modelspace():
        t = e.dxftype()
        if t not in ("TEXT", "MTEXT"):
            continue
        try:
            raw = e.plain_text() if t == "MTEXT" else e.dxf.text
        except Exception:
            continue
        line = next((x.strip() for x in str(raw).replace("\\P", "\n").splitlines() if x.strip()), "")
        if not line:
            continue
        try:
            bb = dxfbbox.extents([e])
            if bb.has_data:
                out.append((line, (bb.extmin.x + bb.extmax.x) / 2, bb.extmax.y, (bb.extmin.y + bb.extmax.y) / 2))
                continue
        except Exception:
            pass
        ins = e.dxf.insert
        out.append((line, ins.x, ins.y, ins.y))
    return out


def outer_plates(model: JigModel) -> list[tuple[Polygon, str]]:
    """Viền phôi ngoài cùng: [(polygon, layer)]. Viền nằm trong / trùng viền lớn hơn không phải linh kiện riêng."""
    cands = sorted(model._plate_cands(), key=lambda c: -c[0].area)
    kept: list[tuple[Polygon, str]] = []
    for p, lay, _ in cands:
        if any(k.intersection(p).area > 0.9 * p.area for k, _ in kept):
            continue
        kept.append((p, lay))
    return kept


def _block_plates(doc) -> list[tuple[tuple[float, float, float, float], str]]:
    """(khung bao nét phôi, tên block) của từng block chèn trong bản vẽ."""
    out = []
    for ins in doc.modelspace().query("INSERT"):
        name = ins.dxf.name
        if name.startswith("*"):          # block ẩn do CAD tự đặt
            continue
        try:
            ents = [e for e in ins.virtual_entities()
                    if parse_layer(ins.dxf.layer if e.dxf.layer == "0" else e.dxf.layer).kind == "PHOI"]
            bb = dxfbbox.extents(ents)
        except Exception:
            continue
        if bb.has_data:
            out.append(((bb.extmin.x, bb.extmin.y, bb.extmax.x, bb.extmax.y), name))
    return out


def find_parts(model: JigModel, today: datetime.date | None = None) -> list[Part]:
    """Các linh kiện cần xuất (mỗi viền phôi ngoài cùng là 1 linh kiện), đã đặt tên."""
    return select_parts(model, today).parts


def select_parts(model: JigModel, today: datetime.date | None = None) -> Selection:
    """Đặt tên mọi linh kiện rồi lọc theo khung 'xuatbanve' (không có khung thì lấy hết).

    Đặt tên trước khi lọc: chữ còn nằm ngoài mép khung vẫn thuộc đúng linh kiện của nó, và chữ của
    linh kiện bên ngoài không bị linh kiện trong khung lấy nhầm.
    """
    today = today or datetime.date.today()
    kept = outer_plates(model)
    order = _order([p for p, _ in kept])
    parts = [Part(n + 1, kept[i][0], kept[i][1]) for n, i in enumerate(order)]
    stamp = f"{today:%Y%m%d}"
    for pt in parts:
        pt.default = f"{stamp}_{pt.index:02d}"
    # linh kiện vẽ thành block: không có chữ bên dưới thì lấy tên block thay cho ngày
    blocks = _block_plates(model.doc)
    for pt in parts:
        for bounds, name in blocks:
            if max(abs(a - b) for a, b in zip(bounds, pt.plate.bounds)) < 1.0:
                pt.default = safe_name(strip_standard(name)) or pt.default
                break

    # chữ bên dưới: chữ thuộc về viền phôi nằm ngay phía trên nó (x của chữ nằm trong bề ngang phôi)
    plates = [p.plate for p in parts]
    best: dict[int, tuple[float, str]] = {}
    grown = np.array([p.buffer(0.5) for p in plates], dtype=object)      # nới 1 lần, dùng cho mọi chữ
    shapely.prepare(grown)
    for text, cx, ytop, cy in _texts(model.doc):
        if shapely.contains_xy(grown, cx, cy).any():
            continue                      # chữ khắc laser nằm trong phôi: không phải tên
        owner, gap = None, None
        for i, p in enumerate(plates):
            x0, y0, x1, y1 = p.bounds
            g = y0 - ytop
            if x0 - 0.05 * (x1 - x0) <= cx <= x1 + 0.05 * (x1 - x0) and g >= -1.0:
                if gap is None or g < gap:
                    owner, gap = i, g
        if owner is None:
            continue
        x0, y0, x1, y1 = plates[owner].bounds
        if gap > max(MAX_GAP_ABS, MAX_GAP_REL * (y1 - y0)):
            continue
        if owner not in best or gap < best[owner][0]:
            best[owner] = (gap, text)
    for i, (_, text) in best.items():
        parts[i].label = safe_name(text)
    if not model.export_marked:
        return Selection(parts)

    sel = Selection([])
    for pt in parts:
        dated = pt.default == f"{stamp}_{pt.index:02d}"      # không có tên block
        if model.in_export(pt.plate):
            pt.index = len(sel.parts) + 1                    # đánh số lại trong số được xuất
            if dated:
                pt.default = f"{stamp}_{pt.index:02d}"
            sel.parts.append(pt)
        elif model.crosses_export(pt.plate):
            c = pt.plate.centroid
            sel.crossing.append(pt.label or (f"({c.x:.0f}, {c.y:.0f})" if dated else pt.default))
        else:
            sel.outside += 1
    return sel


def export_notes(model: JigModel, sel: Selection) -> list[str]:
    """Các dòng báo cho người dùng khung 'xuatbanve' chọn / bỏ những gì (rỗng nếu bản vẽ không có khung)."""
    if not model.export_marked:
        return []
    if not model.export_frames:
        return [tr("Khung 'xuatbanve' chưa khép kín nên không biết cần xuất bản vẽ nào.")]
    if not sel.parts and not model.asm_inserts:
        out = [tr("Khung 'xuatbanve' chưa có bản vẽ nào.")]
    else:
        out = [tr("Trong khung 'xuatbanve' có {n} linh kiện, bỏ qua {k} linh kiện ngoài khung.",
                  n=len(sel.parts), k=sel.outside)]
    if model.asm_inserts:
        from .assembly import parse_block_name
        from .groups import expand
        inserts, _ = expand(model.doc, model.asm_inserts, lambda n: parse_block_name(n) is not None)
        out.append(tr("Có bộ lắp ghép trong khung ({k} block).", k=len(inserts)))
    if sel.crossing:
        out.append(tr("⚠ {n} linh kiện nằm vắt ngang mép khung nên KHÔNG xuất: {names}. "
                      "Kéo hẳn vào trong khung.", n=len(sel.crossing), names=", ".join(sel.crossing)))
    if model.asm_skipped:
        out.append(tr("⚠ Khung 'lapghep' không nằm hẳn trong khung 'xuatbanve' nên không dựng lắp ghép."))
    return out


def link_asm_parts(items, parts) -> list[list]:
    """Ghép mỗi linh kiện xem trước (thẻ, có .part .model .volume) với các AsmPart là cùng chi tiết đó, để
    vật liệu / màu chọn ở thẻ và ở bảng lắp ghép đi theo nhau.

    Khớp theo tên trước (tên block, hoặc mã bản vẽ nếu chỉ 1 block mang mã đó); linh kiện bộ lắp ghép không
    khớp tên với thẻ nào thì so hình (dày, thể tích, kích thước phôi) với các thẻ chưa khớp."""
    def key(s: str) -> str:
        return safe_name(s).casefold()

    def code(p) -> str:
        return key((p.named or p.bn).code or strip_standard(p.block))

    names = [{key(b.part.label), key(b.part.default)} - {""} for b in items]
    codes: dict[str, set] = {}
    for p in parts:
        codes.setdefault(code(p), set()).add(p.block)

    links: list[list] = [[] for _ in items]
    rest = []
    for p in parts:
        hit = [k for k, n in enumerate(names) if key(strip_standard(p.block)) in n]
        if not hit and len(codes[code(p)]) == 1:
            hit = [k for k, n in enumerate(names) if code(p) in n]
        for k in hit:
            links[k].append(p)
        if not hit:
            rest.append(p)

    free = [k for k in range(len(items)) if not links[k]]
    for p in rest:
        for k in free:
            if _same_shape(items[k], p):
                links[k].append(p)
    return links


def _same_shape(b, p) -> bool:
    """Thẻ b (đã dựng 3D) và AsmPart p có cùng hình không (chấp nhận block xoay 90°)."""
    if b.model is None or b.model.plate is None or b.volume <= 0:
        return False

    def sides(poly):
        x0, y0, x1, y1 = poly.bounds
        return sorted((x1 - x0, y1 - y0))

    return (abs(float(b.model.thickness) - p.T) < 0.01
            and abs(b.volume - p.volume) <= max(1.0, 1e-4 * p.volume)
            and all(abs(u - v) < 0.1 for u, v in zip(sides(b.model.plate), sides(p.plate))))


def part_model(base: JigModel, part: Part) -> JigModel:
    """Mô hình riêng cho 1 linh kiện (dùng chung dữ liệu đã đọc của file gốc)."""
    m = copy.copy(base)
    m.layers = {k: dataclasses.replace(v) for k, v in base.layers.items()}
    m.overrides = dict(base.overrides)
    m.plate_hint = part.plate
    m.analyze()
    return m


def export_part_step(pm: JigModel, path: str, name: str, mode: str = "exact", color: str = "",
                     shapes: dict | None = None, notes: list | None = None) -> float:
    """Ghi STEP của 1 linh kiện; trả về thể tích (mm³). mode: 'exact' (cung thật) | 'mesh' (đủ vát V).
    shapes: {id(model): khối đã dựng} dùng chung trong 1 lần xuất (file lắp ráp khỏi dựng lại).
    notes: nhận thêm (tên, ghi chú của step.build_step_shape), vd cạnh không vát được."""
    if mode == "mesh":
        from .step_mesh import save_step_mesh
        from .step_surfaces import arc_centers
        v, t, _ = build_solid(pm, coarse=0.05)
        save_step_mesh(path, v, t, name, centers=arc_centers(pm))
        if part_rgb(color):
            from .step import recolor_step
            recolor_step(path, name, part_rgb(color))
        return mesh_volume(v, t)
    from .step import build_step_shape, save_step, save_step_colored, shape_volume
    shape = build_step_shape(pm, None if notes is None else lambda text: notes.append((name, text)))
    if shapes is not None:
        shapes[id(pm)] = shape
    if part_rgb(color):
        save_step_colored(path, shape, name, part_rgb(color))
    else:
        save_step(path, shape, name)
    return shape_volume(shape)


def asm_part_files(parts) -> list[tuple]:
    """Linh kiện của bộ lắp ghép cần ghi file riêng: [(AsmPart, tên file)], mỗi chi tiết giống nhau 1 file.
    Tên = mã bản vẽ (tên block bỏ phần quy định vị trí lắp); nhiều chi tiết khác nhau chung mã thì lấy cả tên
    block cho dễ phân biệt. Xoay khi chèn vẫn là cùng một chi tiết."""
    uniq: dict[tuple, object] = {}
    for p in parts:
        code = (p.named or p.bn).code or p.block
        uniq.setdefault((code, round(p.T, 2), round(p.volume), p.color), p)
    codes = [key[0] for key in uniq]
    names = unique_names([safe_name(code if codes.count(code) == 1 else strip_standard(p.block)) or "linh_kien"
                          for code, p in zip(codes, uniq.values())])
    return list(zip(uniq.values(), names))


def export_asm_part(p, path: str, name: str, mode: str = "exact", shapes: dict | None = None,
                    notes: list | None = None) -> float:
    """Ghi STEP riêng 1 linh kiện của bộ lắp ghép (block 2D hoặc khối gốc từ file STEP); trả về thể tích (mm³)."""
    if p.shape is None:
        return export_part_step(p.model, path, name, mode, p.color, shapes, notes)
    from .step import save_step, save_step_colored
    if part_rgb(p.color):
        save_step_colored(path, p.shape, name, part_rgb(p.color))
    else:
        save_step(path, p.shape, name)
    return p.volume             # theo lưới: tích phân trên khối bảng mạch hàng trăm mảnh mất nhiều giây
