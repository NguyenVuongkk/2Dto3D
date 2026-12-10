"""Xuất bản vẽ lắp ráp PDF: hình chiếu trục đo đã nổ, mũi tên chỉ vào từng linh kiện, ghi tên block.

Dựng ảnh offscreen 2 lượt cùng góc nhìn: lượt 1 mỗi linh kiện 1 màu mã số (để biết chỗ nào nhìn thấy được,
đầu mũi tên đặt đúng lên linh kiện đó), lượt 2 là hình đẹp nền trắng có cạnh. Chữ và mũi tên vẽ bằng Qt
nên giữ được tiếng Việt / 中文 và sắc nét khi phóng to.
"""
from __future__ import annotations

import math

import numpy as np
from PySide6 import QtCore, QtGui

from ..core.assembly import Assembly, explode_offsets
from ..i18n import tr

RENDER = (2000, 1600)       # điểm ảnh của hình 3D trong PDF
VIEW = (0.9, -1.0, 0.85)    # hướng nhìn trục đo
DEFAULT_EXPLODE = 0.6       # mức tách đặt sẵn khi người dùng chưa chọn lần nào


def _render(asm: Assembly, explode: float, colors: list[str]):
    """Trả về (ảnh RGB, bản đồ mã linh kiện: 0 = nền, i+1 = linh kiện thứ i)."""
    import pyvista as pv
    meshes = []
    for p, dz in zip(asm.parts, explode_offsets(asm, explode)):
        faces = np.hstack([np.full((len(p.tris), 1), 3), p.tris]).ravel()
        meshes.append(pv.PolyData(p.world_verts() + np.array([0.0, 0.0, dz]), faces))
    pl = pv.Plotter(off_screen=True, window_size=list(RENDER))
    try:
        pl.disable_anti_aliasing()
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

        pl.clear()
        pl.set_background("white")
        for m, c in zip(meshes, colors):
            pl.add_mesh(m, color=c, smooth_shading=False, specular=0.1, ambient=0.25)
            edges = m.extract_feature_edges(feature_angle=30, boundary_edges=False,
                                            non_manifold_edges=False, manifold_edges=False)
            pl.add_mesh(edges, color="#222222", line_width=2)
        pl.camera_position = camera
        pl.camera.parallel_scale = scale
        img = np.ascontiguousarray(pl.screenshot(return_img=True)[..., :3])

        # linh kiện bị che hoàn toàn: lấy tâm của nó chiếu lên ảnh
        hidden = {}
        for i, m in enumerate(meshes):
            if not np.any(ids == i + 1):
                r = pl.renderer
                r.SetWorldPoint(*m.center, 1.0)
                r.WorldToDisplay()
                x, y, _ = r.GetDisplayPoint()
                hidden[i] = (float(x), float(img.shape[0] - y))
    finally:
        pl.close()
    return img, ids, hidden


def anchor_points(ids: np.ndarray, n: int, hidden: dict) -> list[tuple[float, float]]:
    """Điểm đặt đầu mũi tên của từng linh kiện: điểm NHÌN THẤY ĐƯỢC gần trọng tâm phần nhìn thấy nhất."""
    out = []
    for i in range(n):
        ys, xs = np.nonzero(ids == i + 1)
        if not len(xs):
            out.append(hidden.get(i, (ids.shape[1] / 2, ids.shape[0] / 2)))
            continue
        k = np.argmin((xs - xs.mean()) ** 2 + (ys - ys.mean()) ** 2)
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


def export_assembly_pdf(asm: Assembly, path: str, title: str, colors: list[str],
                        explode: float = DEFAULT_EXPLODE):
    """Ghi bản vẽ lắp ráp ra PDF khổ A4 ngang. colors: màu từng linh kiện theo thứ tự asm.parts;
    explode: mức tách 0..1 người dùng đã chọn."""
    if not asm.parts:
        raise ValueError(tr("Không có gì để xuất."))
    img, ids, hidden = _render(asm, explode, colors)
    anchors = anchor_points(ids, len(asm.parts), hidden)

    # cắt bỏ viền trắng quanh hình
    ys, xs = np.nonzero(ids)
    pad = 10
    x0, y0 = max(int(xs.min()) - pad, 0), max(int(ys.min()) - pad, 0)
    x1, y1 = min(int(xs.max()) + pad, img.shape[1]), min(int(ys.max()) + pad, img.shape[0])
    crop = np.ascontiguousarray(img[y0:y1, x0:x1])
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
        W, H, M = 2970, 2100, 80
        black = QtGui.QColor("#111111")
        pt.setPen(QtGui.QPen(black, 4))
        pt.drawRect(QtCore.QRectF(M / 2, M / 2, W - M, H - M))      # khung bản vẽ

        font = QtGui.QFont("Segoe UI")
        font.setPixelSize(64)
        font.setBold(True)
        pt.setFont(font)
        pt.drawText(QtCore.QRectF(M, M, W - 2 * M, 90), QtCore.Qt.AlignCenter,
                    tr("BẢN VẼ LẮP RÁP – {name}", name=title))
        font.setPixelSize(38)
        font.setBold(False)
        pt.setFont(font)
        sx, sy, sz = (f"{round(v, 2):g}" for v in asm.size)
        pt.drawText(QtCore.QRectF(M, M + 95, W - 2 * M, 60), QtCore.Qt.AlignCenter,
                    tr("Kích thước tổng thể: {x} × {y} × {z} mm (dài × rộng × cao)", x=sx, y=sy, z=sz))

        top, bottom = M + 220, H - M - 40
        col_w = 560                             # bề rộng cột chữ mỗi bên
        area = QtCore.QRectF(M + col_w + 40, top, W - 2 * (M + col_w + 40), bottom - top)
        k = min(area.width() / cw, area.height() / ch)
        pic = QtCore.QRectF(area.center().x() - cw * k / 2, area.center().y() - ch * k / 2, cw * k, ch * k)
        pt.drawImage(pic, qimg)

        pts = [(pic.left() + (x - x0) * k, pic.top() + (y - y0) * k) for x, y in anchors]
        places = layout_labels(pts, top, bottom, 80)
        n_side = max(sum(p[0] for p in places), sum(not p[0] for p in places))
        row_h = min(80.0, (bottom - top) / max(n_side - 1, 1))
        font.setPixelSize(int(max(18, min(40, row_h * 0.7))))
        font.setBold(True)
        pt.setFont(font)
        fm = QtGui.QFontMetricsF(font, pdf)
        for p, (ax, ay), (left, ly) in zip(asm.parts, pts, places):
            text = fm.elidedText(p.block, QtCore.Qt.ElideMiddle, col_w - 20)
            tw = fm.horizontalAdvance(text)
            tx = M + 20 if left else W - M - 20 - tw
            end = tx + tw + 12 if left else tx - 12           # đầu đường dẫn sát chữ
            elbow = M + col_w if left else W - M - col_w
            pt.setPen(QtGui.QPen(black, 3))
            pt.drawText(QtCore.QPointF(tx, ly + fm.ascent() / 2 - 4), text)
            pt.drawLine(QtCore.QPointF(tx, ly + fm.ascent() / 2 + 6),
                        QtCore.QPointF(tx + tw, ly + fm.ascent() / 2 + 6))
            pt.drawPolyline([QtCore.QPointF(end, ly), QtCore.QPointF(elbow, ly), QtCore.QPointF(ax, ay)])
            _arrow_head(pt, (elbow, ly), (ax, ay), black)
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
