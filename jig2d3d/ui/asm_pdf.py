"""Xuất bản vẽ lắp ráp PDF: hình chiếu trục đo đã nổ, mũi tên chỉ vào từng linh kiện (ghi mã bản vẽ),
bảng kích thước – vật liệu – trọng lượng (đơn vị mm) ở cuối trang.

Dựng ảnh offscreen 2 lượt cùng góc nhìn: lượt 1 mỗi linh kiện 1 màu mã số (để biết chỗ nào nhìn thấy được,
đầu mũi tên đặt đúng lên linh kiện đó), lượt 2 là hình đẹp nền trắng có cạnh. Chữ và mũi tên vẽ bằng Qt
nên giữ được tiếng Việt / 中文 và sắc nét khi phóng to.
"""
from __future__ import annotations

import math
import re

import numpy as np
from PySide6 import QtCore, QtGui

from ..core.assembly import Assembly, explode_offsets
from ..core.materials import material_label
from ..i18n import tr
from .view3d import fmt_mass

RENDER = (2000, 1600)       # khung dựng ảnh mã số linh kiện
QUALITY = 2                 # hình trong PDF nét gấp mấy lần khung trên (~500 dpi trên giấy A4)
EDGE_WIDTH = 2              # bề dày nét cạnh, tính theo khung RENDER
VIEW = (0.9, -1.0, 0.85)    # hướng nhìn trục đo
DEFAULT_EXPLODE = 0.6       # mức tách đặt sẵn khi người dùng chưa chọn lần nào
PRIORITY_CODE = "KTD"       # linh kiện có chữ này trong tên đứng trước trong bảng
ROW_H = 58                  # chiều cao 1 dòng bảng thông số
ANCHOR_INSET = 20           # đầu mũi tên cách mép phần nhìn thấy ít nhất chừng này (theo khung RENDER)
MAX_ROWS_BELOW = 8          # tối đa chừng này dòng linh kiện thì bảng ở dưới hình; nhiều hơn -> bảng bên phải
SIDE_LABEL_W = 430          # bề rộng cột nhãn mỗi bên khi bảng nằm bên phải trang
# (tiêu đề cột, bề rộng)
COLUMNS = (("STT", 130), ("Mã bản vẽ", 400), ("Tên linh kiện", 420), ("Dài (mm)", 260), ("Rộng (mm)", 260), ("Cao (mm)", 260),
           ("Vật liệu", 420), ("SL", 130), ("Trọng lượng", 330))
# bảng gọn đặt bên phải trang (~35% bề rộng): Dài/Rộng/Cao gộp 1 cột, STT và SL thu hẹp
COLUMNS_COMPACT = (("STT", 70), ("Mã bản vẽ", 240), ("Tên linh kiện", 250), ("D × R × C (mm)", 250),
                   ("Vật liệu", 140), ("SL", 60), ("Trọng lượng", 150))


def _render(asm: Assembly, explode: float, colors: list[str]):
    """Trả về (ảnh RGB cỡ RENDER×QUALITY, bản đồ mã linh kiện cỡ RENDER: 0 = nền, i+1 = linh kiện thứ i,
    vị trí các linh kiện bị che)."""
    import pyvista as pv
    meshes = []
    for p, dz in zip(asm.parts, explode_offsets(asm, explode)):
        faces = np.hstack([np.full((len(p.tris), 1), 3), p.tris]).ravel()
        meshes.append(pv.PolyData(p.world_verts() + np.array([0.0, 0.0, dz]), faces))
    pl = pv.Plotter(off_screen=True, window_size=list(RENDER))
    try:
        pl.disable_anti_aliasing()              # màu mã số không được pha trộn
        pl.set_background("black")
        for i, m in enumerate(meshes):
            n = i + 1
            pl.add_mesh(m, color=(n % 256 / 255, n // 256 / 255, 0.0), lighting=False)
        pl.enable_parallel_projection()
        pl.view_vector(VIEW, viewup=(0, 0, 1))
        pl.reset_camera()
        raw = pl.screenshot(return_img=True).astype(int)
        ids = raw[..., 0] + raw[..., 1] * 256
        camera = pl.camera_position
        scale = pl.camera.parallel_scale

        # linh kiện bị che hoàn toàn: lấy tâm của nó chiếu lên ảnh
        hidden = {}
        for i, m in enumerate(meshes):
            if not np.any(ids == i + 1):
                r = pl.renderer
                r.SetWorldPoint(*m.center, 1.0)
                r.WorldToDisplay()
                x, y, _ = r.GetDisplayPoint()
                hidden[i] = (float(x), float(ids.shape[0] - y))
    finally:
        pl.close()

    pl = pv.Plotter(off_screen=True, window_size=[v * QUALITY for v in RENDER])
    try:
        pl.set_background("white")
        for m, c in zip(meshes, colors):
            face = pl.add_mesh(m, color=c, smooth_shading=False, ambient=0.42, diffuse=0.7, specular=0.05)
            face.mapper.SetResolveCoincidentTopologyToPolygonOffset()      # mặt không đè đứt nét cạnh
            edges = m.extract_feature_edges(feature_angle=30, boundary_edges=False,
                                            non_manifold_edges=False, manifold_edges=False)
            pl.add_mesh(edges, color="#1a1a1a", line_width=EDGE_WIDTH * QUALITY)
        pl.enable_parallel_projection()
        pl.camera_position = camera
        pl.camera.parallel_scale = scale
        pl.enable_anti_aliasing("ssaa")
        img = np.ascontiguousarray(pl.screenshot(return_img=True)[..., :3])
    finally:
        pl.close()
    return img, ids, hidden


def anchor_points(ids: np.ndarray, n: int, hidden: dict) -> list[tuple[float, float]]:
    """Điểm đặt đầu mũi tên của từng linh kiện: điểm NHÌN THẤY ĐƯỢC gần trọng tâm phần nhìn thấy nhất,
    lùi vào cách mép ANCHOR_INSET (phần hẹp hơn thì lấy chỗ sâu nhất) để không nhầm sang linh kiện che nó."""
    out = []
    for i in range(n):
        ys, xs = np.nonzero(ids == i + 1)
        if not len(xs):
            out.append(hidden.get(i, (ids.shape[1] / 2, ids.shape[0] / 2)))
            continue
        cx, cy = xs.mean(), ys.mean()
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
        k = np.argmin((xs - cx) ** 2 + (ys - cy) ** 2)
        out.append((float(xs[k]), float(ys[k])))
    return out


def layout_labels(anchors, top: float, bottom: float, row_h: float):
    """Chia nhãn ra 2 cột trái/phải theo vị trí linh kiện, xếp theo chiều cao để mũi tên không cắt nhau.

    Trả về [(bên trái?, y của nhãn)] theo đúng thứ tự anchors; hai nhãn cùng cột cách nhau ít nhất row_h
    (cột quá đông thì co lại cho vừa khoảng top..bottom).
    """
    order = sorted(range(len(anchors)), key=lambda i: anchors[i][0])
    half = (len(anchors) + 1) // 2
    out: list = [None] * len(anchors)
    for left, idx in ((True, order[:half]), (False, order[half:])):
        idx = sorted(idx, key=lambda i: anchors[i][1])
        if not idx:
            continue
        gap = min(row_h, (bottom - top) / max(len(idx) - 1, 1))
        ys = []
        for i in idx:
            ys.append(max(anchors[i][1], ys[-1] + gap if ys else top))
        limit = bottom
        for k in range(len(ys) - 1, -1, -1):      # đẩy ngược lên nếu tràn đáy
            ys[k] = min(ys[k], limit)
            limit = ys[k] - gap
        for i, y in zip(idx, ys):
            out[i] = (left, y)
    return out


def drawing_code(p) -> str:
    """Mã bản vẽ = tên block bỏ phần đuôi vị trí lắp và khoảng cách."""
    return (p.named or p.bn).code or p.block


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
    """Khoá gộp linh kiện giống nhau (cùng mã, tên, kích thước, vật liệu, khối lượng)."""
    x0, y0, x1, y1 = p.plate.bounds
    return (drawing_code(p), p.alias, _mm(x1 - x0), _mm(y1 - y0), _mm(p.T), p.material, round(p.mass_g, 1))


def label_groups(asm: Assembly, hidden: dict) -> list[tuple[int, int]]:
    """[(chỉ số linh kiện đại diện, số lượng)] – mỗi nhóm giống nhau chỉ chú thích 1 lần.
    Đại diện ưu tiên linh kiện nhìn thấy được (không bị che)."""
    groups: dict[tuple, list[int]] = {}
    for i, p in enumerate(asm.parts):
        groups.setdefault(group_key(p), []).append(i)
    out = []
    for idx in groups.values():
        rep = next((i for i in idx if i not in hidden), idx[0])
        out.append((rep, len(idx)))
    return out


def total_mass_text(parts) -> str:
    """Khối lượng cả bộ; có linh kiện để trống vật liệu thì ghi '≥' (phần đó chưa được cộng)."""
    text = fmt_mass(sum(p.mass_g for p in parts))
    return "≥ " + text if text and any(not p.material for p in parts) else text


def bom_rows(asm: Assembly) -> list[list[str]]:
    """Dòng bảng thông số theo COLUMNS; linh kiện giống nhau (mã, tên, kích thước, vật liệu) gộp lại,
    trọng lượng là của cả số lượng. Dòng cuối là tổng thể cả bộ đã lắp."""
    groups: dict[tuple, list] = {}
    rank = {id(p): i for i, p in enumerate(asm.order)}          # theo bảng trên màn hình nếu đã có
    for p in sorted(sorted(asm.parts, key=default_key), key=lambda p: rank.get(id(p), len(rank))):
        groups.setdefault(group_key(p), []).append(p)
    rows = []
    for n, ((code, name, x, y, z, material, _), parts) in enumerate(groups.items(), start=1):
        rows.append([str(n), code, name, x, y, z, material_label(material), str(len(parts)),
                     fmt_mass(sum(p.mass_g for p in parts))])
    materials = ", ".join(dict.fromkeys(material_label(p.material) for p in asm.parts if p.material))
    rows.append(["", tr("Tổng thể cả bộ"), "", *(_mm(v) for v in asm.size), materials, str(len(asm.parts)),
                 total_mass_text(asm.parts)])
    return rows


def _breakable(text: str) -> str:
    """Chèn chỗ được phép ngắt dòng sau '-', '_', '.', '/' (mã bản vẽ không có dấu cách)."""
    for ch in "-_./":
        text = text.replace(ch, ch + "\u200b")
    return text


def fit_text(font: QtGui.QFont, pdf, text: str, width: float, max_px: int, min_px: int):
    """Chọn cỡ chữ lớn nhất (max_px..min_px) cho `text` vừa 1 dòng trong `width`.
    Không vừa ở cỡ nhỏ nhất thì ngắt thành nhiều dòng (ở -, _, dấu cách), không bao giờ cắt bằng '…'.
    Trả về (cỡ chữ, [dòng])."""
    f = QtGui.QFont(font)
    for px in range(int(max_px), int(min_px) - 1, -2):
        f.setPixelSize(px)
        if QtGui.QFontMetricsF(f, pdf).horizontalAdvance(text) <= width:
            return px, [text]
    f.setPixelSize(int(min_px))
    fm = QtGui.QFontMetricsF(f, pdf)
    lines, cur = [], ""
    for tok in _breakable(text).replace("\u200b", "\u200b\x00").split("\x00"):
        tok = tok.replace("\u200b", "")
        if cur and fm.horizontalAdvance(cur + tok) > width:
            lines.append(cur)
            cur = tok
        else:
            cur += tok
    if cur:
        lines.append(cur)
    return int(min_px), lines


def table_columns(compact: bool):
    """Cột bảng: (tiêu đề, bề rộng). Bảng bên phải (compact) gộp Dài/Rộng/Cao thành 1 cột."""
    if not compact:
        return list(COLUMNS)
    return list(COLUMNS_COMPACT)


def compact_rows(rows):
    """Gộp 3 cột kích thước của bom_rows thành 'D × R × C'."""
    return [[r[0], r[1], r[2], f"{r[3]} × {r[4]} × {r[5]}", *r[6:]] for r in rows]


def _draw_table(pt: QtGui.QPainter, pdf, rows, left: float, top: float, bold_last: bool,
                columns=None, row_h: float = ROW_H, font_px: int = 34):
    columns = columns or COLUMNS
    font = QtGui.QFont("Segoe UI")
    black = QtGui.QColor("#111111")
    width = sum(w for _, w in columns)
    lines = [[tr(h) for h, _ in columns]] + rows
    for r, row in enumerate(lines):
        y = top + r * row_h
        bold = r == 0 or (bold_last and r == len(lines) - 1)
        font.setBold(bold)
        if bold:
            pt.fillRect(QtCore.QRectF(left, y, width, row_h), QtGui.QColor("#e8ecf0"))
        x = left
        for text, (_, w) in zip(row, columns):
            cell = QtCore.QRectF(x, y, w, row_h)
            pt.setPen(QtGui.QPen(black, 2))
            pt.drawRect(cell)
            px, parts = fit_text(font, pdf, text, w - 16, font_px, max(16, int(font_px * 0.6)))
            if len(parts) > 1:                       # ngắt dòng: giảm chữ thêm cho vừa chiều cao dòng
                px = int(min(px, row_h / len(parts) * 0.8))
            f = QtGui.QFont(font)
            f.setPixelSize(max(px, 10))
            pt.setFont(f)
            pt.drawText(cell, QtCore.Qt.AlignCenter, "\n".join(parts))
            x += w


def export_assembly_pdf(asm: Assembly, path: str, title: str, colors: list[str],
                        explode: float = DEFAULT_EXPLODE):
    """Ghi bản vẽ lắp ráp ra PDF khổ A4 ngang, LUÔN đúng 1 trang. colors: màu từng linh kiện theo thứ tự
    asm.parts; explode: mức tách 0..1 người dùng đã chọn. Tối đa MAX_ROWS_BELOW linh kiện thì bảng ở dưới
    hình; nhiều hơn thì bảng gọn ở bên phải trang, hình 3D + nhãn ở bên trái."""
    asm = asm.only_shown()                      # linh kiện bỏ tích không vào bản vẽ
    if not asm.parts:
        raise ValueError(tr("Không có gì để xuất."))
    img, ids, hidden = _render(asm, explode, colors)
    anchors_all = anchor_points(ids, len(asm.parts), hidden)
    lbl = label_groups(asm, hidden)                       # mỗi nhóm giống nhau chỉ 1 nhãn, kèm số lượng
    anchors = [anchors_all[i] for i, _ in lbl]

    # cắt bỏ viền trắng quanh hình
    ys, xs = np.nonzero(ids)
    pad = 10
    x0, y0 = max(int(xs.min()) - pad, 0), max(int(ys.min()) - pad, 0)
    x1, y1 = min(int(xs.max()) + pad, ids.shape[1]), min(int(ys.max()) + pad, ids.shape[0])
    zoom = img.shape[1] / ids.shape[1]          # ảnh đẹp lớn hơn ảnh mã số bấy nhiêu lần
    crop = np.ascontiguousarray(img[round(y0 * zoom):round(y1 * zoom), round(x0 * zoom):round(x1 * zoom)])
    ch, cw = crop.shape[:2]
    qimg = QtGui.QImage(crop.data, cw, ch, 3 * cw, QtGui.QImage.Format_RGB888).copy()

    pdf = QtGui.QPdfWriter(path)
    pdf.setPageSize(QtGui.QPageSize(QtGui.QPageSize.A4))
    pdf.setPageOrientation(QtGui.QPageLayout.Landscape)
    pdf.setPageMargins(QtCore.QMarginsF(0, 0, 0, 0))
    pdf.setResolution(254)                      # 10 điểm = 1 mm
    pdf.setTitle(title)
    pt = QtGui.QPainter()
    if not pt.begin(pdf):
        raise OSError(tr("Không ghi được file PDF (file đang mở ở chương trình khác?)."))
    try:
        pt.setRenderHint(QtGui.QPainter.LosslessImageRendering)      # không nén JPEG làm nhoè nét
        W, H, M = 2970, 2100, 80
        black = QtGui.QColor("#111111")
        pt.setPen(QtGui.QPen(black, 4))
        pt.drawRect(QtCore.QRectF(M / 2, M / 2, W - M, H - M))          # khung bản vẽ

        rows = bom_rows(asm)
        side = len(rows) - 1 > MAX_ROWS_BELOW                           # không tính dòng "Tổng thể cả bộ"
        if side:
            cols = table_columns(True)
            rows = compact_rows(rows)
            table_w = sum(w for _, w in cols)
            table_left = W - M - 20 - table_w
            right = table_left - 30                                      # mép phải vùng hình + nhãn
            table_top = M + 20
            row_h = min(float(ROW_H), (H - M - 20 - table_top) / (len(rows) + 1))
            font_px = int(max(16, min(34, row_h * 0.58)))
            table_h = 0
            col_w = SIDE_LABEL_W
        else:
            cols = table_columns(False)
            table_w = sum(w for _, w in cols)
            table_left = (W - table_w) / 2
            right = W - M
            row_h, font_px = ROW_H, 34
            table_h = (len(rows) + 1) * row_h
            col_w = 560                                                  # bề rộng cột chữ mỗi bên

        font = QtGui.QFont("Segoe UI")
        font.setPixelSize(64)
        font.setBold(True)
        pt.setFont(font)
        head_w = right - M
        pt.drawText(QtCore.QRectF(M, M, head_w, 90), QtCore.Qt.AlignCenter,
                    tr("BẢN VẼ LẮP RÁP – {name}", name=title))
        font.setPixelSize(38)
        font.setBold(False)
        pt.setFont(font)
        sx, sy, sz = (f"{round(v, 2):g}" for v in asm.size)
        pt.drawText(QtCore.QRectF(M, M + 95, head_w, 60), QtCore.Qt.AlignCenter,
                    tr("Kích thước tổng thể: {x} × {y} × {z} mm (dài × rộng × cao)", x=sx, y=sy, z=sz))

        top = M + 220
        bottom = H - M - 40 - (table_h + 40 if not side else 0)
        area = QtCore.QRectF(M + col_w + 40, top, right - M - 2 * (col_w + 40), bottom - top)
        k = min(area.width() / cw, area.height() / ch)
        pic = QtCore.QRectF(area.center().x() - cw * k / 2, area.center().y() - ch * k / 2, cw * k, ch * k)
        pt.drawImage(pic, qimg)

        pts = [(pic.left() + (x - x0) * zoom * k, pic.top() + (y - y0) * zoom * k) for x, y in anchors]
        places = layout_labels(pts, top, bottom, 80)
        n_side = max(sum(p[0] for p in places), sum(not p[0] for p in places))
        row_lbl = min(80.0, (bottom - top) / max(n_side - 1, 1))
        base_px = int(max(18, min(40, row_lbl * 0.7)))
        font.setBold(True)
        for (ri, qty), (ax, ay), (left, ly) in zip(lbl, pts, places):
            p = asm.parts[ri]
            text = part_code(p) + (f" (×{qty})" if qty > 1 else "")
            # mã bản vẽ đọc trọn: giảm chữ (không dưới 28 nếu còn chỗ), dài quá thì xuống dòng, không cắt bằng "…"
            px, parts = fit_text(font, pdf, text, col_w - 20, base_px, min(base_px, max(28, 18)))
            f = QtGui.QFont(font)
            f.setPixelSize(px)
            pt.setFont(f)
            fm = QtGui.QFontMetricsF(f, pdf)
            tw = max(fm.horizontalAdvance(t) for t in parts)
            line_h = fm.height()
            tx = M + 20 if left else right - 20 - tw
            end = tx + tw + 12 if left else tx - 12           # đầu đường dẫn sát chữ
            elbow = M + col_w if left else right - col_w
            pt.setPen(QtGui.QPen(black, 3))
            y_first = ly + fm.ascent() / 2 - 4 - (len(parts) - 1) * line_h / 2
            for j, t in enumerate(parts):
                pt.drawText(QtCore.QPointF(tx, y_first + j * line_h), t)
            y_ul = y_first + (len(parts) - 1) * line_h + 10
            pt.drawLine(QtCore.QPointF(tx, y_ul), QtCore.QPointF(tx + tw, y_ul))
            pt.drawPolyline([QtCore.QPointF(end, ly), QtCore.QPointF(elbow, ly), QtCore.QPointF(ax, ay)])
            _arrow_head(pt, (elbow, ly), (ax, ay), black)

        if side:
            _draw_table(pt, pdf, rows, table_left, table_top, True, cols, row_h, font_px)
        else:
            _draw_table(pt, pdf, rows, table_left, H - M - 20 - table_h, True, cols, row_h, font_px)
    finally:
        pt.end()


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
