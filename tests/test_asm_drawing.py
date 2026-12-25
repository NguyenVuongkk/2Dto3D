"""Hình nét thấy trong PDF lắp ráp, góc xoay bộ jig, chú thích 2 bên hình."""
import math

import numpy as np
import pytest
from PySide6 import QtWidgets
from test_asm_pdf import _device, build_asm

from jig2d3d.ui.asm_drawing import Camera, Scene, _cross, _Edges, fit_picture, outline, place_labels, profile, view_axes, view_of


def test_view_axes_and_back():
    right, up, toward = view_axes((0, 0))
    assert np.allclose([right, up, toward], [(1, 0, 0), (0, 0, 1), (0, -1, 0)])             # nhìn mặt trước
    assert np.allclose(view_axes((0, 90))[1:], [(0, 1, 0), (0, 0, 1)])                      # nhìn thẳng từ trên
    for view in ((42, 32), (-150, 10), (90, 60), (30, 90), (-60, -90), (10, -40)):
        _, up, toward = view_axes(view)
        assert view_of(toward, up) == pytest.approx(view, abs=0.1)
    cam = Camera((0, 90), np.zeros(3), (200, 100), 0.5)
    assert cam.on_image((10, 5, 99)) == pytest.approx((120, 40))


def test_edges_are_sharp_folds_plus_outline_of_round_faces():
    from manifold3d import Manifold
    mesh = Manifold.cylinder(10, 5, 5, 64).to_mesh()
    e = _Edges(np.array(mesh.vert_properties)[:, :3], np.array(mesh.tri_verts))
    assert len(e.visible(view_axes((20, 0))[2])) == 128 + 2             # 2 vòng tròn + 2 đường sinh ngoài cùng
    assert len(e.visible(view_axes((0, 90))[2])) == 128
    v, t = np.array(mesh.vert_properties)[:, :3], np.array(mesh.tri_verts)
    loose = _Edges(v[t].reshape(-1, 3), np.arange(3 * len(t)).reshape(-1, 3))     # lưới từ STEP: đỉnh không dùng chung
    assert len(loose.visible(view_axes((20, 0))[2])) == 128 + 2


def test_outline_between_parts():
    ids = np.zeros((40, 60), int)
    ids[10:30, 10:30], ids[10:30, 30:50] = 1, 2
    ink = outline(ids, 3)
    assert ink[20, 30] == 1 and ink[20, 10] == 1 and ink[20, 20] == 0 and ink[5, 5] == 0


def test_picture_is_lines_only(tmp_path):
    _device()
    scene = Scene(build_asm(tmp_path, 4), 0.0)
    try:
        cam = scene.camera((30, 40), (800, 600))
        img = scene.picture(cam, 8, None)
        assert scene.ids(cam).max() == 4
    finally:
        scene.close()
    dark = (img.max(axis=2) < 128).mean()
    assert np.ptp(img, axis=2).max() == 0 and 0.002 < dark < 0.12                  # không màu, không mảng tô đen
    assert (img.min(axis=2) == 255).mean() > 0.85


def _diamond(w=1000, h=500):
    ids = np.zeros((h, w), int)
    y, x = np.mgrid[0:h, 0:w]
    ids[np.abs(x - w / 2) / (w / 2) + np.abs(y - h / 2) / (h / 2) <= 1] = 1
    sides, (x0, _, x1, _) = profile(ids)
    return sides, x1 - x0


def test_labels_use_corners_so_picture_keeps_full_width():
    sides, width = _diamond()
    area = (70.0, 200.0, 1960.0, 1300.0)
    widths = [300.0 + 20 * k for k in range(14)]
    s, x, y, slots = fit_picture(sides, width, area, widths, 80)
    assert s * width == pytest.approx(1960, rel=0.01)                              # hết bề ngang, không mất chỗ cho cột nhãn
    rng = np.random.default_rng(1)
    anchors = [(x + s * width * (0.3 + 0.4 * a), y + s * len(sides) * (0.3 + 0.4 * b)) for a, b in rng.random((14, 2))]
    order = place_labels(anchors, widths, slots, area, 80, 40)
    assert len(set(order)) == 14 and {slots[k].left for k in order} == {True, False}
    boxes, leads = [], []
    for i, k in enumerate(order):
        slot, w = slots[k], widths[i]
        assert slot.room >= w and area[1] <= slot.top and slot.top + 80 <= area[1] + area[3]
        left = area[0] if slot.left else area[0] + area[2] - w
        boxes.append((left, slot.top, left + w, slot.top + 80))
        leads.append(((left + w + 14 if slot.left else left - 14, slot.top + 40), anchors[i]))
    for i, a in enumerate(boxes):
        for j, b in enumerate(boxes):
            assert i == j or a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] + 1e-6 or b[3] <= a[1] + 1e-6
            assert not (_cross(*leads[i], b[:2], b[2:]) or _cross(*leads[i], (b[0], b[3]), (b[2], b[1])))
    crossed = sum(_cross(*leads[i], *leads[j]) for i in range(14) for j in range(i))
    assert crossed <= 1                                   # đầu mũi tên ngẫu nhiên, dày đặc: gần như không cắt nhau
    # nhãn không nằm đè lên hình
    for x0, y0, x1, y1 in boxes:
        for row in range(max(int((y0 - y) / s), 0), min(math.ceil((y1 - y) / s), len(sides))):
            assert x1 <= x + sides[row, 0] * s or x0 >= x + sides[row, 1] * s


def test_picture_shrinks_only_when_labels_need_room():
    sides, width = np.tile([0, 1000], (900, 1)), 1000                              # hình chữ nhật: không có góc trống
    area = (0.0, 0.0, 1960.0, 1300.0)
    few = fit_picture(sides, width, area, [300.0] * 4, 80)
    many = fit_picture(sides, width, area, [300.0] * 24, 80)
    assert few[0] >= many[0] and few is not None and many is not None
    assert fit_picture(sides, width, area, [300.0] * 200, 80) is None


def test_chosen_view_is_used_saved_and_previewed(tmp_path):
    from jig2d3d.core.assembly import build_assembly, save_positions
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui.asm_drawing import AUTO_VIEWS
    from jig2d3d.ui.asm_pdf import AsmDrawing
    from jig2d3d.ui.pdf_view_dialog import PdfViewDialog
    _device()
    asm = build_asm(tmp_path, 5)
    asm.pdf_view = (15.0, 50.0)
    save_positions(asm)
    again = build_assembly(JigModel(asm.source))
    assert again.pdf_view == (15.0, 50.0)
    drawing = AsmDrawing(again, "x", ["#888888"] * 5)
    try:
        assert drawing.plan().view in AUTO_VIEWS and drawing.plan((15.0, 50.0)).view == (15.0, 50.0)
        for view in ((0.0, 90.0), (0.0, 0.0), (180.0, -90.0)):                      # góc đặc biệt vẫn dựng được
            d = drawing.plan(view)
            assert len(d.layout.order) == 5 and d.layout.scale > 0
        dlg = PdfViewDialog(None, drawing, again.pdf_view, (77.0, 22.0))
        assert not dlg.auto.isChecked() and (dlg.turn.value(), dlg.tilt.value()) == (15, 50)
        dlg.redraw()
        assert not dlg.page.pixmap().isNull() and dlg.error.text() == ""
        dlg.btn_current.click()
        assert dlg.view == (77.0, 22.0)
        dlg.turn.slider.setValue(-30)
        assert dlg.view == (-30.0, 22.0)
        dlg.auto.setChecked(True)
        assert dlg.view is None and (dlg.turn.value(), dlg.tilt.value()) == tuple(round(v) for v in drawing.auto_view())
    finally:
        drawing.close()


def test_export_flow_remembers_view(tmp_path, monkeypatch):
    from jig2d3d.ui import asm_panel, pdf_view_dialog
    _device()
    asm = build_asm(tmp_path, 3)
    out = tmp_path / "ra.pdf"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *a, **k: None)

    def choose(dlg):
        dlg.set_view((25.0, 60.0))
        return QtWidgets.QDialog.Accepted
    monkeypatch.setattr(asm_panel, "run_dialog", choose)
    asm_panel.ask_export_pdf(None, asm, "ra", 0.0)
    assert asm.pdf_view == (25.0, 60.0) and out.read_bytes().startswith(b"%PDF")
    out.unlink()
    monkeypatch.setattr(asm_panel, "run_dialog", lambda dlg: QtWidgets.QDialog.Rejected)
    asm_panel.ask_export_pdf(None, asm, "ra", 0.0)
    assert not out.exists() and pdf_view_dialog.PREVIEW_DPI < 600
