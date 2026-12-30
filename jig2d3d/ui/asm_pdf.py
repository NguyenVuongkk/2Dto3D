"""Xuất bản vẽ lắp ráp PDF: hình chiếu trục đo đã nổ, mũi tên chỉ vào từng linh kiện (ghi mã bản vẽ),
bảng kích thước – vật liệu – trọng lượng (đơn vị mm). Đầu trang ghi mã hạng mục, kích thước tổng, 2 vật liệu
chính, khối lượng cả bộ, ngày khách đặt đơn và ngày giao hàng (nếu đã điền).

Luôn gọn trong ĐÚNG 1 trang A4 dọc: hình ở trên, bảng ở dưới (choose_page). Chữ cao 3,5 mm khi in; nhiều
linh kiện quá thì thu nhỏ dần chữ, rồi thu nhỏ bảng. Ô và nhãn dài thì xuống dòng, không cắt.

Hình (ui/asm_drawing.py) là bản vẽ nét: chỉ có nét thấy, không tô; chọn 'PDF có màu' thì mới tô màu linh kiện. Hình dùng
hết bề ngang trang, chú thích nằm vào chỗ trống quanh hình ở 2 lề. Góc nhìn: Assembly.pdf_view, chưa chọn thì tự lấy góc
cho hình to nhất. Chữ và mũi tên vẽ bằng Qt nên giữ được tiếng Việt / 中文 và sắc nét khi phóng to.

Chốt đã tách ra có nét đứt mờ dọc trục nối về đúng chỗ lắp (pin_axes), vẽ đè lên hình để không bị tấm che đứt.
Lỗ ren và vị trí bắt ốc giữa các linh kiện khác cũng nối bằng nét đứt đó (core/hole_axes.py), chỉ vẽ phần
không bị linh kiện che.
"""
from __future__ import annotations

import datetime
import math
import re
from dataclasses import dataclass, field

import numpy as np
from PySide6 import QtCore, QtGui

from ..core.assembly import Assembly, PdfNote, manual_ranks
from ..core.bom import machined_parts, part_code_of, row_parts, standard_parts
from ..core.hole_axes import hole_axes, visible_spans
from ..core.materials import material_finish_label, material_label
from ..i18n import tr
from . import pdf_style
from .asm_drawing import (AUTO_VIEWS, CROSS, MAX_SIDE, RENDER, Camera, Fit, Item, Layout, Scene, column_choices, fit_picture, place_labels, profile,
                          view_axes)
from .view3d import fmt_mass

DEFAULT_EXPLODE = 0.0       # mức tách đặt sẵn mỗi lần mở: chưa phân tách (lắp khít)
PRIORITY_CODE = "KTD"       # linh kiện có chữ này trong tên đứng trước trong bảng
ANCHOR_INSET = 20           # đầu mũi tên cách mép phần nhìn thấy ít nhất chừng này (theo khung RENDER)
ANCHOR_GAP = 140            # 2 đầu mũi tên cố cách nhau ít nhất chừng này (theo khung RENDER)
DPMM = 10                   # đơn vị vẽ trên 1 mm giấy (254 dpi)
CAPS_MM = (3.5, 3.1, 2.7, 2.4, 2.1, 1.8)     # chiều cao chữ (chữ hoa / số) khi in, thử từ to xuống nhỏ
A4 = (210 * DPMM, 297 * DPMM)               # khổ dọc
FRAME = 50                  # khung bản vẽ cách mép giấy
M = 70                      # nội dung cách mép giấy
PAD_X, PAD_Y = 14, 4        # lề trong ô bảng
LABEL_W = 620               # nhãn rộng hơn thì xuống dòng (1 nhãn 3 dòng làm mọi nhãn tốn chỗ, nên để rộng)
LABEL_KS = (1.0, 0.92, 0.85, 0.78)      # cỡ chữ chú thích so với chữ bảng: thử bằng nhau trước
GOOD = 0.88                 # hình đạt chừng này so với cỡ to nhất có thể thì giữ cỡ chữ lớn, không đổi lấy hình to hơn
TRY_VIEWS = 5               # số góc dựng thử đầy đủ khi tự chọn góc
QR_K = 1.35                 # dòng 'Nội dung QR' to hơn chữ bảng
LEADER, HALO = 3.5, 9        # bề dày đường dẫn chú thích và viền trắng quanh nó
DPI = 600                   # độ nét của hình khi in
MIN_PIC_H = 1200            # vùng hình 3D cao ít nhất chừng này, bảng dài hơn thì phải thu nhỏ
# tiêu đề cột; bảng gọn gộp Dài/Rộng/Cao thành 1 cột (khổ dọc, hoặc bảng đặt bên phải)
COLUMNS = ("STT", "Mã bản vẽ", "Dài (mm)", "Rộng (mm)", "Cao (mm)", "Vật liệu", "SL/bộ",
           "SL tổng", "Trọng lượng/bộ")
COLUMNS_COMPACT = ("STT", "Mã bản vẽ", "D × R × C (mm)", "Vật liệu", "SL/bộ", "SL tổng",
                   "Trọng lượng/bộ")
HEAD_COLOR = "#e8ecf0"      # nền dòng tiêu đề bảng
NAME_HEAD = "Tên linh kiện"  # cột 2 của bảng tiêu chuẩn / bảng phụ (bảng gia công ghi "Mã bản vẽ")
TITLES = ("LINH KIỆN GIA CÔNG", "LINH KIỆN TIÊU CHUẨN", "BẢNG PHỤ")


def pin_axes(asm: Assembly, offsets: list[float]) -> list[tuple[tuple, tuple]]:
    """Đường trục của từng chốt đã tách: (đáy chốt đang ở trên, đáy chốt lúc lắp), toạ độ 3D.
    Chốt người dùng cho rút xuống thì tính từ đầu trên của chốt."""
    out = []
    for p, dz in zip(asm.parts, offsets):
        if p.bn.pos != "CHOT" or abs(dz) <= 1e-6:
            continue
        x0, y0, x1, y1 = p.plate.bounds
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        z = p.z0 if dz > 0 else p.z1
        out.append(((x, y, z + dz), (x, y, z)))
    return out


def _pixels_by_part(ids: np.ndarray, n: int) -> list[tuple[np.ndarray, np.ndarray]]:
    """[(ys, xs)] các điểm nhìn thấy của từng linh kiện. Quét ảnh đúng 1 lượt (quét riêng cho mỗi linh kiện thì
    bộ vài chục chi tiết mất phần lớn thời gian xuất PDF ở đây)."""
    ys, xs = np.nonzero(ids)
    labels = ids[ys, xs]
    keep = labels <= n
    ys, xs, labels = ys[keep], xs[keep], labels[keep].astype(np.uint16)
    order = np.argsort(labels, kind="stable")           # giữ thứ tự dòng -> cột trong từng linh kiện
    ys, xs = ys[order], xs[order]
    ends = np.cumsum(np.bincount(labels, minlength=n + 1))
    return [(ys[a:b], xs[a:b]) for a, b in zip(ends[:n], ends[1:n + 1])]


def _candidates(ids: np.ndarray, n: int, keep: int = 600):
    """Từng linh kiện: (xs, ys, cx, cy, r) – các điểm có thể đặt đầu mũi tên (đã lùi vào cách mép ANCHOR_INSET,
    lấy thưa tối đa keep điểm), trọng tâm phần nhìn thấy và bán kính cỡ của nó; không nhìn thấy thì None."""
    out = []
    for i, (ys, xs) in enumerate(_pixels_by_part(ids, n)):
        if not len(xs):
            out.append(None)
            continue
        cx, cy = xs.mean(), ys.mean()
        r = max(np.sqrt(len(xs) / np.pi), 1.0)
        left, top = xs.min(), ys.min()
        inner = np.pad(ids[top:ys.max() + 1, left:xs.max() + 1] == i + 1, 1)
        for _ in range(ANCHOR_INSET):                    # gọt dần mép phần nhìn thấy
            e = (inner[1:-1, 1:-1] & inner[:-2, 1:-1] & inner[2:, 1:-1]
                 & inner[1:-1, :-2] & inner[1:-1, 2:])
            if not e.any():
                break
            inner = np.pad(e, 1)
        ys, xs = np.nonzero(inner)
        ys, xs = ys + top - 1, xs + left - 1
        k = np.argmin((xs - cx) ** 2 + (ys - cy) ** 2)  # luôn giữ điểm gần trọng tâm nhất
        pick = np.unique(np.r_[np.linspace(0, len(xs) - 1, min(keep, len(xs))).astype(int), k])
        out.append((xs[pick].astype(float), ys[pick].astype(float), cx, cy, r))
    return out


def tip_choices(ids: np.ndarray, n: int, groups: list[list[int]], hidden: dict) -> list[list[tuple[float, float, float]]]:
    """Các đầu mũi tên được phép của từng nhóm chú thích: [(x, y, phạt)] trên ảnh mã số. Mỗi linh kiện trong nhóm góp điểm
    gần trọng tâm phần nhìn thấy; tấm lớn góp thêm vài điểm rải đều (phạt theo độ xa trọng tâm)."""
    cand = _candidates(ids, n)
    out = []
    for g in groups:
        pts = []
        for i in g:
            c = cand[i]
            if c is None:
                continue
            xs, ys, cx, cy, r = c
            k = int(np.argmin((xs - cx) ** 2 + (ys - cy) ** 2))
            pts.append((float(xs[k]), float(ys[k]), 0.0))
            if r > 2 * ANCHOR_INSET:
                near = np.hypot(xs - xs[k], ys - ys[k])
                for _ in range(max(2, 8 // len(g))):        # mỗi lần lấy điểm xa mọi điểm đã lấy nhất
                    m = int(np.argmax(near))
                    if near[m] < ANCHOR_GAP / 2:
                        break
                    pts.append((float(xs[m]), float(ys[m]), 40.0 * math.hypot(xs[m] - cx, ys[m] - cy) / r))
                    near = np.minimum(near, np.hypot(xs - xs[m], ys - ys[m]))
        out.append(pts or [(*hidden.get(g[0], (ids.shape[1] / 2, ids.shape[0] / 2)), 0.0)])
    return out


def drawing_code(p) -> str:
    """Mã bản vẽ = tên block bỏ phần đuôi vị trí lắp và khoảng cách."""
    return part_code_of(p)


def natural(text: str) -> list:
    """Khoá so sánh chữ lẫn số: '-2' đứng trước '-10', không phân biệt hoa/thường."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", text.casefold())]


def is_priority(p) -> bool:
    return PRIORITY_CODE.casefold() in p.block.casefold()


def default_key(p) -> tuple:
    """Thứ tự mặc định của bảng: mã KTD trước (theo số), rồi tới các linh kiện còn lại."""
    return (not is_priority(p), natural(drawing_code(p)), natural(p.block), natural(p.alias))


def part_code(p) -> str:
    """Chữ ghi ở chú thích trên hình: tên thay thế người dùng đặt; không có thì mã bản vẽ."""
    return p.alias or drawing_code(p)


def _mm(v: float) -> str:
    return f"{round(float(v), 2):g}"


def group_key(p) -> tuple:
    """Khoá gộp linh kiện giống nhau (cùng mã, tên, hình, vật liệu), không kể chiều cao lắp hay góc xoay."""
    return (drawing_code(p).casefold(), p.alias, _mm(p.T), p.material, round(p.plate.area), round(p.mass_g))


def part_cells(p) -> tuple:
    """(tên thay thế – chưa đặt thì mã bản vẽ, dài, rộng, dày, vật liệu) ghi vào bảng BOM."""
    x0, y0, x1, y1 = p.plate.bounds
    return part_code(p), _mm(x1 - x0), _mm(y1 - y0), _mm(p.T), p.material


def label_groups(asm: Assembly) -> tuple[list[list[int]], list[int]]:
    """(các nhóm linh kiện giống nhau – mỗi nhóm 1 chú thích, khu của từng nhóm) đúng thứ tự các dòng BOM: gia công (0),
    tiêu chuẩn (1), bảng phụ (2)."""
    index = {id(p): i for i, p in enumerate(asm.parts)}
    extra = [p for row in asm.extra for p in row_parts(asm, row)]
    groups, areas, used = [], [], set()
    for area, parts in enumerate((table_order(asm, machined_parts(asm)), table_order(asm, standard_parts(asm)), extra)):
        same: dict[tuple, list[int]] = {}
        for p in parts:
            if id(p) in index and id(p) not in used:
                used.add(id(p))
                same.setdefault(group_key(p), []).append(index[id(p)])
        groups += same.values()
        areas += [area] * len(same)
    return groups, areas


def total_mass_text(parts) -> str:
    """Khối lượng cả bộ; có linh kiện để trống vật liệu thì ghi '≥' (phần đó chưa được cộng)."""
    text = fmt_mass(sum(p.mass_g for p in parts))
    return "≥ " + text if text and any(not p.material for p in parts) else text


def project_codes(parts) -> list[str]:
    """Các mã hạng mục 'KTDxxxxxx' có trong bộ, mã có nhiều mã bản vẽ nhất đứng đầu (linh kiện dùng chung lấy từ
    hạng mục khác không lấn át); bằng nhau thì theo tấm BASE, rồi theo số chi tiết."""
    codes: dict[str, set] = {}
    count: dict[str, int] = {}
    base = set()
    for p in parts:
        code = drawing_code(p)
        m = re.search(PRIORITY_CODE + r"[-_ ]?(\d+)", code, re.IGNORECASE)
        if not m:
            continue
        key = PRIORITY_CODE + m[1]
        codes.setdefault(key, set()).add(code.casefold())
        count[key] = count.get(key, 0) + 1
        if p.bn.pos == "BASE":
            base.add(key)
    return sorted(codes, key=lambda k: (len(codes[k]), k in base, count[k]), reverse=True)


def project_code(parts) -> str:
    """Mã hạng mục tự lấy khi người dùng không ghi (Assembly.item_code). Không có mã KTD nào thì ''."""
    return next(iter(project_codes(parts)), "")


def material_share(parts) -> str:
    """2 vật liệu nặng nhất: 'A (x%) + B (100-x%)'; vật liệu khác không tính, linh kiện để trống bỏ qua."""
    mass: dict[str, float] = {}
    for p in parts:
        if p.material and p.mass_g > 0:
            mass[p.material] = mass.get(p.material, 0.0) + p.mass_g
    if not mass:
        return "—"
    top = sorted(mass, key=lambda m: -mass[m])
    if len(top) == 1:
        return f"{material_label(top[0])} (100%)"
    first = min(99, round(100 * mass[top[0]] / sum(mass.values())))
    return f"{material_label(top[0])} ({first}%) + {material_label(top[1])} ({100 - first}%)"


def heading_text(asm: Assembly, title: str) -> tuple[str, list[str]]:
    """(tiêu đề trang, các mục của dòng thông tin chung)."""
    if asm.overview:                    # bộ tổng thể: chỉ để kiểm tra vị trí, không có số liệu đơn hàng
        x, y, z = (f"{round(v, 2):g}" for v in asm.size)
        return (tr("BẢN VẼ LẮP TỔNG THỂ {codes}", codes=" + ".join(asm.overview)),
                [tr("Kích thước tổng: {x} × {y} × {z} mm (dài × rộng × cao)", x=x, y=y, z=z)])
    code = asm.item_code or project_code(asm.parts)
    head = tr("BẢN VẼ LẮP GHÉP VÀ BOM HẠNG MỤC {code}", code=code or title)
    x, y, z = (f"{round(v, 2):g}" for v in asm.size)
    kg = f"{sum(p.mass_g for p in asm.parts) / 1000:.3f} kg"
    if any(not p.material for p in asm.parts):
        kg = "≥ " + kg                  # phần để trống vật liệu chưa được cộng
    return head, [tr("Kích thước tổng: {x} × {y} × {z} mm (dài × rộng × cao)", x=x, y=y, z=z),
                  tr("Vật liệu: {m}", m=material_share(asm.parts)), tr("Trọng lượng: {m}", m=kg),
                  tr("Số bộ sản xuất: {n}", n=asm.sets)]


def date_text(iso: str) -> str:
    """'2026-12-13' -> '13/12/2026'."""
    return datetime.date.fromisoformat(iso).strftime("%d/%m/%Y")


def order_info(asm: Assembly) -> list[str]:
    """Các mục thông tin đơn hàng ở đầu trang; ngày nào chưa điền thì không in."""
    out = []
    if asm.ordered:
        out.append(tr("Ngày khách đặt đơn: {d}", d=date_text(asm.ordered)))
    if asm.delivery:
        out.append(tr("Ngày giao hàng: {d}", d=date_text(asm.delivery)))
    return out


def label_text(p, qty: int) -> str:
    """Chữ chú thích 1 linh kiện: chỉ tên thay thế, chưa đặt thì mã bản vẽ; kèm số lượng."""
    return part_code(p) + (f" (×{qty})" if qty > 1 else "")


def label_lines(fm: QtGui.QFontMetricsF, p, qty: int) -> list[str]:
    """Các dòng chú thích 1 linh kiện, nằm trên đường dẫn."""
    return wrap_text(fm, label_text(p, qty), LABEL_W)


def table_order(asm: Assembly, parts: list) -> list:
    """Thứ tự trong bảng BOM: theo bảng trên màn hình nếu đã có; không thì theo thứ tự người dùng đã xếp, phần
    chưa xếp theo default_key."""
    rank = {id(p): i for i, p in enumerate(asm.order)} or manual_ranks(asm)
    return sorted(sorted(parts, key=default_key), key=lambda p: rank.get(id(p), math.inf))


def bom_rows(asm: Assembly, parts: list | None = None) -> list[list[str]]:
    """Dòng bảng thông số theo COLUMNS (mặc định: bảng linh kiện gia công); linh kiện giống nhau (mã, tên,
    kích thước, vật liệu) gộp lại, trọng lượng là của 1 bộ."""
    if parts is None:
        parts = machined_parts(asm)
    groups: dict[tuple, list] = {}
    for p in table_order(asm, parts):
        groups.setdefault(group_key(p), []).append(p)
    rows = []
    for n, same in enumerate(groups.values(), start=1):
        name, x, y, z, material = part_cells(same[0])
        rows.append([str(n), name, x, y, z, material_finish_label(material), str(len(same)),
                     str(len(same) * asm.sets), fmt_mass(sum(p.mass_g for p in same))])
    return rows


def extra_rows(asm: Assembly) -> list[list[str]]:
    """Dòng bảng phụ theo COLUMNS: chỉ có tổng số lượng (ô 'SL/bộ' để trống, khi vẽ gộp với 'SL tổng'),
    trọng lượng là của cả số lượng."""
    rows = []
    for row in asm.extra:
        parts = row_parts(asm, row)
        if row.block and not parts:            # linh kiện đã bỏ tích
            continue
        n = str(len(rows) + 1)
        if parts:
            p = parts[0]
            name, x, y, z, material = part_cells(p)
            rows.append([n, name, x, y, z, material_finish_label(material), "", str(row.qty),
                         fmt_mass(p.mass_g * row.qty)])
        else:
            rows.append([n, row.alias or row.code, "", "", "",
                         material_finish_label(row.material), "", str(row.qty), ""])
    return rows


@dataclass
class Section:
    """1 bảng con: tiêu đề, các dòng, có gộp 2 cột số lượng thành 'Tổng số lượng' hay không, tiêu đề cột 2 ('' = theo COLUMNS)."""
    title: str
    rows: list[list[str]]
    merge_qty: bool = False
    name_head: str = ""


def bom_sections(asm: Assembly) -> list[Section]:
    """Các bảng in ra PDF, bảng nào trống thì bỏ; bộ tổng thể không có bảng (BOM nằm ở từng hạng mục). Chỉ có bảng gia công thì không ghi tiêu đề bảng (đỡ tốn chỗ)."""
    if asm.overview:
        return []
    out = [Section(TITLES[0], bom_rows(asm)),
           Section(TITLES[1], bom_rows(asm, standard_parts(asm)), name_head=NAME_HEAD),
           Section(TITLES[2], extra_rows(asm), merge_qty=True, name_head=NAME_HEAD)]
    out = [s for s in out if s.rows]
    if len(out) == 1 and out[0].title == TITLES[0]:
        out[0].title = ""
    return out


def as_sections(rows) -> list[Section]:
    """Nhận danh sách Section, hoặc danh sách dòng (1 bảng không tiêu đề)."""
    return rows if rows and isinstance(rows[0], Section) else [Section("", rows)]


_TOKEN = re.compile("[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]"                     # chữ Hán: ngắt đâu cũng được
                    "|[^\\s\\-_/\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]*[\\s\\-_/]"
                    "|[^\\s\\-_/\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]+")


def wrap_text(fm: QtGui.QFontMetricsF, text: str, width: float) -> list[str]:
    """Ngắt `text` thành các dòng vừa `width` (ở dấu cách, - _ / hoặc giữa 2 chữ Hán; một từ dài hơn cả
    dòng thì ngắt giữa từ). Không bao giờ bỏ chữ."""
    lines, cur = [], ""
    for tok in _TOKEN.findall(text):
        if cur and fm.horizontalAdvance((cur + tok).rstrip()) > width:
            lines.append(cur.rstrip())
            cur = ""
        cur += tok
        while len(cur) > 1 and fm.horizontalAdvance(cur.rstrip()) > width:
            n = len(cur) - 1
            while n > 1 and fm.horizontalAdvance(cur[:n]) > width:
                n -= 1
            lines.append(cur[:n])
            cur = cur[n:]
    if cur.rstrip() or not lines:
        lines.append(cur.rstrip())
    return lines


def text_px(device, cap_mm: float = CAPS_MM[0]) -> int:
    """Cỡ chữ (đơn vị vẽ) để chữ hoa / số cao đúng cap_mm khi in."""
    f = QtGui.QFont("Segoe UI")
    f.setPixelSize(1000)
    return math.ceil(cap_mm * DPMM * 1000 / QtGui.QFontMetricsF(f, device).capHeight())


def _font(px: int, bold: bool = False) -> QtGui.QFont:
    f = QtGui.QFont("Segoe UI")
    f.setPixelSize(px)
    f.setBold(bold)
    return f


def compact_rows(rows):
    """Gộp 3 cột kích thước của bom_rows thành 'D × R × C' (nhận cả danh sách Section)."""
    if rows and isinstance(rows[0], Section):
        return [Section(s.title, compact_rows(s.rows), s.merge_qty, s.name_head) for s in rows]
    return [[r[0], r[1], f"{r[2]} × {r[3]} × {r[4]}" if r[2] else "", *r[5:]] for r in rows]


@dataclass
class Table:
    """Bảng đã tính bố cục. spans[r][c] = số cột ô thứ c của dòng r chiếm; heads[r] = các dòng tiêu đề phải
    in lại khi dòng r sang trang mới."""
    widths: list[float]
    cells: list[list[list[str]]]     # [dòng][ô] -> các dòng chữ
    heights: list[float]
    spans: list[list[int]]
    bold: list[bool]

    @property
    def width(self) -> float:
        return sum(self.widths)

    @property
    def height(self) -> float:
        return sum(self.heights)


def layout_table(device, px: int, header, rows, max_w: float) -> Table | None:
    """Cột rộng vừa đủ chữ; quá `max_w` thì bóp dần cột rộng nhất (chữ xuống dòng). Không nổi -> None.
    rows: danh sách dòng, hoặc danh sách Section (các bảng con dùng chung độ rộng cột)."""
    q = len(header) - 3                          # cột 'SL/bộ'; 'SL tổng' ngay sau nó
    lines, kinds = [], []                        # kinds: (loại dòng, gộp 2 cột số lượng?, số thứ tự bảng con)
    for k, sec in enumerate(as_sections(rows)):
        if sec.title:
            lines.append([tr(sec.title)])
            kinds.append(("title", False, k))
        head = [tr(h) for h in header]
        if sec.name_head:
            head[1] = tr(sec.name_head)
        if sec.merge_qty:
            head[q:q + 2] = [tr("Tổng số lượng"), ""]
            head[-1] = tr("Trọng lượng")
        lines.append(head)
        kinds.append(("head", sec.merge_qty, k))
        for row in sec.rows:
            lines.append(row)
            kinds.append(("row", sec.merge_qty, k))

    fms = [QtGui.QFontMetricsF(_font(px, b), device) for b in (False, True)]
    want, soft, least = [], [], []     # soft: đủ cho các dòng linh kiện không phải ngắt
    for c in range(len(header)):
        w = m = 0.0
        own = 0.0
        for row, (kind, merged, _) in zip(lines, kinds):
            if kind == "title" or (merged and c in (q, q + 1)):
                continue
            fm = fms[kind == "head"]
            w = max(w, fm.horizontalAdvance(row[c]))
            if kind == "row":
                own = max(own, fm.horizontalAdvance(row[c]))
            m = max([m] + [fm.horizontalAdvance(t.rstrip()) for t in _TOKEN.findall(row[c])])
        want.append(math.ceil(w) + 2 * PAD_X + 2)
        least.append(math.ceil(min(m, w)) + 2 * PAD_X + 2)
        soft.append(max(least[-1], math.ceil(own) + 2 * PAD_X + 2))
    # ô gộp 'Tổng số lượng' phải đủ chỗ cho số dài nhất của nó
    for row, (kind, merged, _) in zip(lines, kinds):
        if merged and kind != "title":
            text = row[q] if kind == "head" else row[q + 1]
            short = math.ceil(fms[kind == "head"].horizontalAdvance(text)) + 2 * PAD_X + 2
            for widths in (want, soft, least):
                widths[q + 1] = max(widths[q + 1], short - widths[q])
    for floor in (soft, least):              # ngắt tiêu đề trước, dòng linh kiện sau cùng
        while sum(want) > max_w:
            c = max(range(len(want)), key=lambda i: want[i] - floor[i])
            if want[c] <= floor[c]:
                break
            want[c] = max(floor[c], want[c] - 10)
    if sum(want) > max_w:
        return None

    cells, heights, spans, bold = [], [], [], []
    for row, (kind, merged, _) in zip(lines, kinds):
        if kind == "title":
            texts, span = row, [len(header)]
        elif merged:
            qty = row[q] if kind == "head" else row[q + 1]
            texts = [*row[:q], qty, *row[q + 2:]]
            span = [1] * q + [2] + [1] * (len(header) - q - 2)
        else:
            texts, span = row, [1] * len(header)
        fm = fms[kind != "row"]
        wrapped, c = [], 0
        for text, n in zip(texts, span):
            wrapped.append(wrap_text(fm, text, sum(want[c:c + n]) - 2 * PAD_X))
            c += n
        cells.append(wrapped)
        spans.append(span)
        bold.append(kind != "row")
        heights.append(max(len(x) for x in wrapped) * math.ceil(fm.lineSpacing()) + 2 * PAD_Y)
    return Table(want, cells, heights, spans, bold)


def best_table(device, px: int, rows, max_w: float) -> Table | None:
    """Bảng đủ cột nếu vừa mà không tốn chiều cao hơn bảng gọn; không thì bảng gọn (ít dòng phải ngắt)."""
    full = layout_table(device, px, COLUMNS, rows, max_w)
    compact = layout_table(device, px, COLUMNS_COMPACT, compact_rows(rows), max_w)
    if full is None or (compact is not None and compact.height < full.height):
        return compact
    return full


@dataclass
class Page:
    """Khung trang A4 dọc (không có bảng thì ngang): tiêu đề ở trên, vùng hình + chú thích ở giữa (hết bề ngang), bảng ở dưới."""
    px: int                      # cỡ chữ bảng
    size: tuple[int, int]
    area: QtCore.QRectF          # vùng đặt hình và chú thích
    head: list[tuple[int, bool, list[str]]]      # tiêu đề: (cỡ chữ, đậm, các dòng)
    table: Table | None          # None: trang không có bảng
    table_scale: float           # < 1: bảng phải thu nhỏ thêm cho vừa trang
    qr: str = ""                 # nội dung khắc QR, in ngay trên bảng ('' = không in)
    qr_lines: list[str] = field(default_factory=list)      # dòng 'Nội dung QR', dài quá thì xuống dòng

    @property
    def right(self) -> float:
        return self.size[0] - M

    @property
    def box(self) -> tuple[float, float, float, float]:
        return self.area.x(), self.area.y(), self.area.width(), self.area.height()


def plan_page(device, px: int, rows, heading, table_scale: float = 1.0) -> Page | None:
    """Khung trang ở 1 cỡ chữ. heading: (tiêu đề, các mục thông tin chung, các mục đơn hàng[, nội dung QR]).
    None = bảng không đặt vừa hoặc không còn đủ chỗ cho hình."""
    W, H = A4 if rows else A4[::-1]              # không có bảng: giấy ngang cho hình to nhất
    right = W - M
    table = best_table(device, px, rows, (W - 2 * M) / table_scale) if rows else None
    if table is None and rows:
        return None
    bottom = H - M - (table.height * table_scale + 30 if table else 0)
    qr = heading[3] if len(heading) > 3 and heading[3] else ""
    qr_lines: list[str] = []
    if qr:                                       # dòng 'Nội dung QR' nằm ngay trên bảng
        fm = QtGui.QFontMetricsF(_font(round(px * QR_K), True), device)
        qr_lines = wrap_text(fm, tr("Nội dung QR: {q}", q=qr), right - M)
        bottom -= len(qr_lines) * math.ceil(fm.lineSpacing()) + 10
    head, top = [], float(M)
    groups = [([heading[0]], round(px * 1.3), True), (heading[1], px, False), (heading[2], px, True)]
    for segments, size, bold in groups:
        fm = QtGui.QFontMetricsF(_font(size, bold), device)
        parts: list[str] = []
        for seg in segments:            # các mục nằm chung dòng nếu vừa, không thì xuống dòng cả mục
            joined = f"{parts[-1]}      {seg}" if parts else seg
            if parts and fm.horizontalAdvance(joined) <= right - M:
                parts[-1] = joined
            else:
                parts += wrap_text(fm, seg, right - M)
        head.append((size, bold, parts))
        top += len(parts) * math.ceil(fm.lineSpacing())
    top += 20
    area = QtCore.QRectF(M, top, right - M, bottom - top)
    if area.height() < MIN_PIC_H:
        return None
    return Page(px, (W, H), area, head, table, table_scale, qr, qr_lines)


def page_options(device, rows, heading) -> list[Page]:
    """Các khung trang dùng được, chữ từ to xuống nhỏ. Hết cỡ chữ vẫn không vừa thì thu nhỏ bảng."""
    out = [p for cap in CAPS_MM if (p := plan_page(device, text_px(device, cap), rows, heading)) is not None]
    k = 1.0
    while not out and k > 0.05:
        k *= 0.92
        page = plan_page(device, text_px(device, CAPS_MM[-1]), rows, heading, k)
        out = [page] if page is not None else []
    if not out:
        raise ValueError(tr("Quá nhiều linh kiện, không xếp vừa 1 trang A4."))
    return out


@dataclass
class Labels:
    """Chữ các chú thích ở 1 cỡ chữ."""
    px: int
    texts: list[list[str]]                       # các dòng của mỗi nhãn, đều nằm trên đường dẫn
    widths: list[float]
    line_h: float
    rows: int                                    # số dòng của nhãn nhiều dòng nhất

    @property
    def line(self) -> float:
        """Đường dẫn nằm dưới mép trên của nhãn chừng này."""
        return self.rows * self.line_h + 6

    @property
    def height(self) -> float:
        return self.line + 16


def make_labels(device, px: int, parts: list[tuple]) -> Labels:
    """parts: [(linh kiện, số lượng)]."""
    fm = QtGui.QFontMetricsF(_font(px, True), device)
    texts = [label_lines(fm, p, qty) for p, qty in parts]
    widths = [max(map(fm.horizontalAdvance, lines)) for lines in texts]
    return Labels(px, texts, widths, 1.17 * px, max(map(len, texts)))


def choose_page(pages: list[Page], sides, width: float, labels_at, areas: list[int], columns) -> tuple[Page, Labels, Fit]:
    """Chữ to nhất mà hình vẫn gần to nhất có thể. sides, width: bao hình (asm_drawing.profile); labels_at(px) -> Labels;
    areas: khu của từng chú thích (Item.area); columns: cách chia 2 lề (asm_drawing.column_choices).
    Trả về (khung trang, chú thích, kết quả fit_picture)."""
    last = pages[-1]
    full = min(last.area.width() / width, last.area.height() / len(sides))       # hình to nhất: chưa kể chú thích
    def items(labels):
        return [Item(w, a) for w, a in zip(labels.widths, areas)]

    best = None
    for page in pages:
        for k in LABEL_KS:
            labels = labels_at(round(page.px * k))
            fit = fit_picture(sides, width, page.box, items(labels), labels.height, columns)
            if fit is None:
                continue
            if fit.scale >= GOOD * full:
                return page, labels, fit
            if best is None or fit.scale > best[2].scale * 1.08:       # chữ nhỏ hơn phải đổi được hình to hơn hẳn
                best = page, labels, fit
    px = last.px
    while best is None:                                          # quá nhiều chú thích: thu nhỏ chữ chú thích tới khi đủ chỗ
        px = int(px * 0.88)
        if px < 4:
            raise ValueError(tr("Quá nhiều linh kiện, không xếp vừa 1 trang A4."))
        labels = labels_at(px)
        fit = fit_picture(sides, width, last.box, items(labels), labels.height, columns, 0.25)
        best = (last, labels, fit) if fit is not None else None
    return best


def _draw_table(pt: QtGui.QPainter, table: Table, px: int, left: float, top: float, mono: bool = True):
    black = QtGui.QColor("#111111")
    shade = QtGui.QColor(pdf_style.gray(HEAD_COLOR) if mono else HEAD_COLOR)
    y = top
    for r in range(len(table.cells)):
        bold = table.bold[r]
        h = table.heights[r]
        if bold:
            pt.fillRect(QtCore.QRectF(left, y, table.width, h), shade)
        pt.setFont(_font(px, bold))
        x, c = left, 0
        for parts, n in zip(table.cells[r], table.spans[r]):
            w = sum(table.widths[c:c + n])
            c += n
            cell = QtCore.QRectF(x, y, w, h)
            pt.setPen(QtGui.QPen(black, 2))
            pt.drawRect(cell)
            pt.drawText(cell, QtCore.Qt.AlignCenter, "\n".join(parts))
            x += w
        y += h


@dataclass
class Drawing:
    """1 trang đã tính xong bố cục theo 1 góc nhìn."""
    view: tuple[float, float]
    page: Page
    labels: Labels
    layout: Layout
    camera: Camera               # đúng phần hình đã cắt viền, ở độ phân giải RENDER
    anchors: list[tuple]         # đầu mũi tên trên giấy
    axes: list[tuple]            # nét đứt trên giấy
    worth: float                 # điểm để so các góc nhìn: hình to, đường dẫn gọn


def _tidy(messy: float) -> float:
    """Hệ số trừ điểm vì đường dẫn đè chữ, cắt nhau (8% mỗi chỗ) hoặc sát nhau."""
    return 0.92 ** (messy / CROSS)


class AsmDrawing:
    """Bản vẽ lắp ráp: đổi góc nhìn nhiều lần không phải dựng lại từ đầu (hộp chọn góc xoay). Dùng xong gọi close()."""

    def __init__(self, asm: Assembly, title: str, colors: list[str], explode: float = DEFAULT_EXPLODE, mono: bool = True):
        self.colors = None if mono else [c for c, p in zip(colors, asm.parts) if p.shown]
        self.mono = mono
        self.asm = asm = asm.only_shown()           # linh kiện bỏ tích không vào bản vẽ
        if not asm.parts:
            raise ValueError(tr("Không có gì để xuất."))
        self.title = title
        self._buffer = QtCore.QBuffer()
        self._buffer.open(QtCore.QIODevice.WriteOnly)
        self.device = QtGui.QPdfWriter(self._buffer)                # chỉ để đo chữ
        _setup(self.device, title)
        self._heading = (*heading_text(asm, title), [] if asm.overview else order_info(asm), "" if asm.overview else asm.qr_text)
        self._sections = bom_sections(asm)
        self.table = bool(self._sections)           # đang in bảng BOM (tắt / bật bằng show_table)
        self.pages = page_options(self.device, self._sections, self._heading)
        self.groups, self.areas = label_groups(asm)
        self.muted: frozenset[int] = frozenset()    # chú thích người dùng tắt ở hộp xem trước (số thứ tự trong groups), không lưu lại
        self.notes: tuple[PdfNote, ...] = asm.pdf_notes      # chữ người dùng ghi thêm lên trang
        self._labels: dict[int, Labels] = {}
        self.scene = Scene(asm, explode)
        self.pins = pin_axes(asm, self.scene.offsets)
        self.holes = hole_axes(asm, self.scene.offsets)
        self._auto: tuple[float, float] | None = None

    def close(self):
        self.scene.close()

    @property
    def has_table(self) -> bool:
        """Bản vẽ này có bảng BOM để mà tắt / bật không (bộ tổng thể thì không)."""
        return bool(self._sections)

    def show_table(self, on: bool):
        """Tắt / bật bảng BOM. Không có bảng thì trang quay ngang, hình to ra; phải plan() lại."""
        on = on and self.has_table
        if on != self.table:
            self.pages = page_options(self.device, self._sections if on else [], self._heading)
            self.table, self._auto = on, None

    def _note_font(self, note: PdfNote) -> tuple[QtGui.QFont, QtGui.QFontMetricsF]:
        f = _font(text_px(self.device, note.size), True)
        return f, QtGui.QFontMetricsF(f, self.device)

    def note_lines(self, note: PdfNote) -> list[str]:
        """Các dòng của chữ ghi thêm; dòng dài hơn trang thì xuống dòng."""
        fm = self._note_font(note)[1]
        return [t for line in note.text.splitlines() for t in wrap_text(fm, line, self.pages[0].size[0] - 2 * M)]

    def note_box(self, note: PdfNote) -> QtCore.QRectF:
        """Khung chữ ghi thêm trên giấy, luôn nằm trong khung bản vẽ."""
        fm, lines = self._note_font(note)[1], self.note_lines(note)
        W, H = self.pages[0].size
        w, h = max(map(fm.horizontalAdvance, lines), default=0.0), len(lines) * fm.lineSpacing()
        edge = FRAME + 10
        return QtCore.QRectF(max(edge, min(note.x * W, W - edge - w)), max(edge, min(note.y * H, H - edge - h)), w, h)

    def labels_at(self, px: int) -> Labels:
        if px not in self._labels:
            self._labels[px] = make_labels(self.device, px, [(self.asm.parts[g[0]], len(g)) for g in self.groups])
        return self._labels[px]

    def label_names(self) -> list[str]:
        """Chữ của từng chú thích, theo thứ tự groups."""
        return [label_text(self.asm.parts[g[0]], len(g)) for g in self.groups]

    def label_boxes(self, d: Drawing) -> list[QtCore.QRectF]:
        """Khung chữ của từng chú thích trên giấy (kể cả cái đang tắt)."""
        area = d.page.area
        return [QtCore.QRectF(area.left() if s.left else area.right() - w, s.top, w, d.labels.height)
                for w, s in zip(d.labels.widths, d.layout.spots)]

    def _ends(self) -> list:
        return [p for a in self.pins for p in a]

    def auto_view(self) -> tuple[float, float]:
        """Góc cho hình chiếm nhiều giấy nhất (thử AUTO_VIEWS ở ảnh nhỏ)."""
        if self._auto is None:
            def score(view):
                cam = self.scene.camera(view, (400, 320), self._ends())
                ids = self.scene.ids(cam)
                sides, (x0, _, x1, _) = profile(ids, [cam.on_image(p) for p in self._ends()])
                fits = [choose_page(self.pages, sides, x1 - x0, self.labels_at, self.areas, c) for c in column_choices(self.areas)]
                return np.count_nonzero(ids) * max(fit.scale ** 2 * (labels.px / self.pages[0].px) ** 0.5 for _, labels, fit in fits)
            scores = {v: score(v) for v in AUTO_VIEWS}
            short = sorted(AUTO_VIEWS, key=lambda v: -scores[v])[:TRY_VIEWS]      # vài góc hình to nhất: dựng thử cả chú thích
            worth = {v: self.plan(v, rough=True).worth for v in short}
            top = max(worth.values())
            self._auto = next(v for v in AUTO_VIEWS if worth.get(v, 0) >= 0.97 * top)       # hơn kém ít thì lấy góc quen dùng
        return self._auto

    def plan(self, view: tuple[float, float] | None = None, rough: bool = False) -> Drawing:
        """Bố cục trang; view None = tự chọn góc. rough: xếp chú thích sơ bộ cho nhanh, chỉ để so các góc nhìn."""
        view = tuple(view) if view is not None else self.auto_view()
        cam = self.scene.camera(view, RENDER, self._ends())
        ids = self.scene.ids(cam)
        seen = np.bincount(ids.ravel(), minlength=len(self.asm.parts) + 1)
        hidden = {i: cam.on_image(m.center) for i, m in enumerate(self.scene.meshes) if not seen[i + 1]}
        toward = view_axes(view)[2]
        links = self.holes
        if links and np.hypot(*toward[:2]) > 1e-3:
            links = visible_spans(links, np.concatenate([m.points[m.faces.reshape(-1, 4)[:, 1:]] for m in self.scene.meshes]),
                                  toward)
        axes = [(cam.on_image(a), cam.on_image(b)) for a, b in [*self.pins, *links]]
        tips = tip_choices(ids, len(self.asm.parts), self.groups, hidden)
        sides, (x0, y0, x1, y1) = profile(ids, [p for a in axes for p in a])

        def on_page(p):
            return x + (p[0] - x0) * s, y + (p[1] - y0) * s
        mask = ids[y0:y1, x0:x1] > 0
        best = None

        def attempt(columns, page, labels, fit) -> float:
            nonlocal best, s, x, y
            s, x, y = fit.scale, fit.x, fit.y
            items = [Item(w, a) for w, a in zip(labels.widths, self.areas)]
            spots, anchors, messy = place_labels([[(*on_page(p), p[2]) for p in t] for t in tips], items, fit, sides, page.box,
                                                 labels.height, labels.line, 1 if rough else 6, mask)
            worth = s * s * (labels.px / self.pages[0].px) ** 0.5 * _tidy(messy)
            if best is None or worth > best[0]:
                best = worth, s, x, y, spots, anchors, page, labels, columns, messy
            return messy

        s = x = y = 0.0
        for columns in column_choices(self.areas, tips, (x0, x1)):
            if attempt(columns, *choose_page(self.pages, sides, x1 - x0, self.labels_at, self.areas, columns)) < CROSS / 8:
                break                               # gọn rồi: khỏi thử cách chia 2 lề khác
        *_, page, labels, columns, messy = best
        for most in (0.92, 0.85) if messy >= CROSS / 2 and not rough else ():     # còn vướng nhau thì thử thu hình lại chút cho nhãn có chỗ tốt hơn
            small = fit_picture(sides, x1 - x0, page.box, [Item(w, a) for w, a in zip(labels.widths, self.areas)], labels.height,
                                columns, 0.25, most)
            if small is not None and small.scale < best[1] and attempt(columns, page, labels, small) < CROSS / 4:
                break
        big = labels
        for k in LABEL_KS[1:] if best[-1] >= CROSS / 2 and not rough and len(tips) <= 20 else ():     # vẫn vướng: chữ chú thích nhỏ hơn chút (đông quá thì thôi, chờ lâu)
            labels = self.labels_at(round(big.px * k))
            fit = fit_picture(sides, x1 - x0, page.box, [Item(w, a) for w, a in zip(labels.widths, self.areas)], labels.height, columns, 0.25)
            if fit is not None and attempt(columns, page, labels, fit) < CROSS / 4:
                break
        worth, s, x, y, spots, anchors, page, labels, *_ = best
        right, up, _ = view_axes(view)
        focus = cam.focus + (right * ((x0 + x1 - cam.size[0]) / 2) - up * ((y0 + y1 - cam.size[1]) / 2)) * cam.unit
        return Drawing(view, page, labels, Layout(s, x, y, spots), Camera(view, focus, (x1 - x0, y1 - y0), cam.unit),
                       anchors, [(on_page(a), on_page(b)) for a, b in axes], np.count_nonzero(ids) * worth)

    def image(self, d: Drawing, dpi: float = DPI) -> QtGui.QImage:
        """Hình in, nét đúng bề dày trên giấy."""
        w, h = d.camera.size
        zoom = min(d.layout.scale * dpi / (25.4 * DPMM), MAX_SIDE / max(w, h))      # điểm ảnh in / điểm ảnh RENDER
        size = max(1, round(w * zoom)), max(1, round(h * zoom))
        cam = Camera(d.view, d.camera.focus, size, d.camera.unit * w / size[0])
        img = np.ascontiguousarray(self.scene.picture(cam, zoom / d.layout.scale * DPMM, self.colors))
        out = QtGui.QImage(img.data, size[0], size[1], 3 * size[0], QtGui.QImage.Format_RGB888).copy()
        return out.convertToFormat(QtGui.QImage.Format_Grayscale8) if self.mono else out      # đen trắng: file nhẹ hơn

    def paint(self, pt: QtGui.QPainter, d: Drawing, image: QtGui.QImage):
        """Vẽ cả trang, đơn vị 0,1 mm. Chú thích trong `muted` bỏ cả chữ lẫn mũi tên, các chú thích khác giữ nguyên chỗ."""
        page, labels, lay = d.page, d.labels, d.layout
        W, H = page.size
        black = QtGui.QColor("#111111")
        pt.setPen(QtGui.QPen(black, 4))
        pt.drawRect(QtCore.QRectF(FRAME, FRAME, W - 2 * FRAME, H - 2 * FRAME))
        y = M
        for size, bold, parts in page.head:
            f = _font(size, bold)
            pt.setFont(f)
            h = math.ceil(QtGui.QFontMetricsF(f, self.device).lineSpacing())
            for t in parts:
                pt.drawText(QtCore.QRectF(M, y, page.right - M, h), QtCore.Qt.AlignCenter, t)
                y += h
        w, h = d.camera.size
        pt.drawImage(QtCore.QRectF(lay.x, lay.y, w * lay.scale, h * lay.scale), image)
        if d.axes:
            pen = QtGui.QPen(QtGui.QColor(70, 70, 70, 150), 3, QtCore.Qt.CustomDashLine, QtCore.Qt.FlatCap)
            pen.setDashPattern([6, 4])                         # tính theo bề dày nét: gạch 1,8 mm, hở 1,2 mm
            pt.setPen(pen)
            for a, b in d.axes:
                pt.drawLine(QtCore.QPointF(*a), QtCore.QPointF(*b))

        f = _font(labels.px, True)
        fm = QtGui.QFontMetricsF(f, self.device)
        pt.setFont(f)
        paths = []
        shown = [v for i, v in enumerate(zip(labels.texts, labels.widths, d.anchors, lay.spots)) if i not in self.muted]
        for _, _, tip, slot in shown:
            ly = slot.top + labels.line
            paths.append([QtCore.QPointF(page.area.left() if slot.left else page.area.right(), ly), QtCore.QPointF(slot.elbow, ly),
                          QtCore.QPointF(*tip)])
        for color, thick in ((QtCore.Qt.white, HALO), (black, LEADER)):          # viền trắng: đường dẫn tách hẳn khỏi nét của hình
            pt.setPen(QtGui.QPen(QtGui.QColor(color), thick, QtCore.Qt.SolidLine, QtCore.Qt.FlatCap, QtCore.Qt.RoundJoin))
            for path in paths:
                pt.drawPolyline(path)
        for lines, tw, tip, slot in shown:
            tx = page.area.left() if slot.left else page.area.right() - tw
            ly = slot.top + labels.line
            pt.setPen(QtGui.QPen(black, 3))
            first = ly - 6 - 0.2 * labels.px - (len(lines) - 1) * labels.line_h
            for j, t in enumerate(lines):                # nằm trên đường dẫn, canh giữa
                pt.drawText(QtCore.QPointF(tx + (tw - fm.horizontalAdvance(t)) / 2, first + j * labels.line_h), t)
            _arrow_head(pt, (slot.elbow, ly), tip, black)

        k = page.table_scale
        table_h = page.table.height * k if page.table else 0.0
        if page.qr:
            f = _font(round(page.px * QR_K), True)
            pt.setFont(f)
            pt.setPen(QtGui.QPen(black, 3))
            qh = math.ceil(QtGui.QFontMetricsF(f, self.device).lineSpacing())
            qy = H - M - table_h - len(page.qr_lines) * qh - 8
            for j, t in enumerate(page.qr_lines):
                pt.drawText(QtCore.QRectF(M, qy + j * qh, page.right - M, qh), QtCore.Qt.AlignCenter, t)
        if page.table:
            pt.save()
            pt.translate((W - page.table.width * k) / 2, H - M - table_h)
            pt.scale(k, k)
            _draw_table(pt, page.table, page.px, 0, 0, self.mono)
            pt.restore()
        pt.setPen(QtGui.QPen(black, 3))
        for note in self.notes:
            f, fm = self._note_font(note)
            pt.setFont(f)
            box = self.note_box(note)
            for j, t in enumerate(self.note_lines(note)):
                pt.drawText(QtCore.QPointF(box.x(), box.y() + fm.ascent() + j * fm.lineSpacing()), t)


def _setup(pdf: QtGui.QPdfWriter, title: str, landscape: bool = False):
    pdf.setPageSize(QtGui.QPageSize(QtGui.QPageSize.A4))
    pdf.setPageMargins(QtCore.QMarginsF(0, 0, 0, 0))
    pdf.setResolution(25 * DPMM + 4)            # 254 dpi: 10 đơn vị = 1 mm
    pdf.setTitle(title)
    pdf.setPageOrientation(QtGui.QPageLayout.Landscape if landscape else QtGui.QPageLayout.Portrait)


def export_assembly_pdf(asm: Assembly, path: str, title: str, colors: list[str],
                        explode: float = DEFAULT_EXPLODE, mono: bool = True, drawing: AsmDrawing | None = None):
    """Ghi bản vẽ lắp ráp ra PDF 1 trang A4 dọc. colors: màu từng linh kiện theo thứ tự asm.parts (chỉ dùng khi in màu);
    explode: mức tách 0..1 người dùng đã chọn; mono: chỉ có nét, không tô. Góc nhìn: asm.pdf_view. drawing: đã dựng sẵn (hộp chọn góc xoay) thì dùng lại, người gọi tự đóng."""
    mine = drawing is None
    drawing = drawing or AsmDrawing(asm, title, colors, explode, mono)
    try:
        d = drawing.plan(asm.pdf_view)
        image = drawing.image(d)
        pdf = QtGui.QPdfWriter(path)
        _setup(pdf, title, d.page.size[0] > d.page.size[1])
        pt = QtGui.QPainter()
        if not pt.begin(pdf):
            raise OSError(tr("Không ghi được {fn}: file đang mở ở chương trình khác? Đóng lại rồi xuất lại.", fn=path))
        try:
            pt.setRenderHint(QtGui.QPainter.LosslessImageRendering)      # không nén JPEG làm nhoè nét
            drawing.paint(pt, d, image)
        finally:
            pt.end()
    finally:
        if mine:
            drawing.close()


def _arrow_head(pt: QtGui.QPainter, start, tip, color, size: float = 32):
    a = math.atan2(tip[1] - start[1], tip[0] - start[0])
    poly = [QtCore.QPointF(*tip)]
    for da in (0.33, -0.33):
        poly.append(QtCore.QPointF(tip[0] - size * math.cos(a + da), tip[1] - size * math.sin(a + da)))
    pt.save()
    pt.setBrush(color)
    pt.setPen(QtGui.QPen(color, 1))
    pt.drawPolygon(poly)
    pt.restore()
