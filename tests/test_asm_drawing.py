"""Hình nét thấy trong PDF lắp ráp, góc xoay bộ jig, chú thích 2 bên hình."""
import numpy as np
import pytest
from PySide6 import QtWidgets
from test_asm_pdf import _device, build_asm

from jig2d3d.ui.asm_drawing import Camera, Item, Scene, _cross, _Edges, fit_picture, outline, place_labels, profile, view_axes, view_of


def test_view_axes_and_back():
    right, up, toward = view_axes((0, 0))
    assert np.allclose([right, up, toward], [(1, 0, 0), (0, 0, 1), (0, -1, 0)])             # nhìn mặt trước
    assert np.allclose(view_axes((0, 90))[1:], [(0, 1, 0), (0, 0, 1)])                      # nhìn thẳng từ trên
    for view in ((42, 32, 0), (-150, 10, 0), (90, 60, 25), (30, 90, 0), (-60, -90, 0), (10, -40, 180), (142, -36, -170)):
        right, up, toward = view_axes(view)
        assert np.allclose(np.cross(up, toward), right)
        assert np.allclose(view_axes(view_of(toward, up)), (right, up, toward), atol=0.003)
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


def _place(n_left, n_right, extra=0):
    sides, width = _diamond()
    area = (70.0, 200.0, 1960.0, 1300.0)
    items = [Item(300.0 + 15 * (k % 9), a) for k, a in enumerate([0] * n_left + [1] * n_right + [2] * extra)]
    fit = fit_picture(sides, width, area, items, 80)
    rng = np.random.default_rng(1)
    s = fit.scale
    tips = [[(fit.x + s * width * (0.3 + 0.4 * a), fit.y + s * len(sides) * (0.3 + 0.4 * b), 0.0) for a, b in rng.random((3, 2))]
            for _ in items]
    spots, anchors, messy = place_labels(tips, items, fit, sides, area, 80, 40)
    return sides, width, area, items, fit, tips, spots, anchors


def test_labels_grouped_in_bom_order_around_full_width_picture():
    """Gia công ở lề trái, tiêu chuẩn ở lề phải, trên xuống đúng thứ tự; hình vẫn hết bề ngang; không chữ nào đè nhau / đè hình."""
    sides, width, area, items, fit, tips, spots, anchors = _place(7, 6)
    assert fit.scale * width == pytest.approx(1960, rel=0.01)
    assert [p.left for p in spots] == [True] * 7 + [False] * 6
    for col in (spots[:7], spots[7:]):
        assert all(b.top - a.top >= 80 - 1e-6 for a, b in zip(col, col[1:]))
        assert col[0].top >= area[1] and col[-1].top + 80 <= area[1] + area[3] + 1e-6
    assert all(a in [t[:2] for t in ts] for a, ts in zip(anchors, tips))
    boxes = []
    for it, p in zip(items, spots):
        left = area[0] if p.left else area[0] + area[2] - it.width
        boxes.append((left, p.top, left + it.width, p.top + 80))
        for row in range(max(int((p.top - fit.y) / fit.scale), 0), min(int((p.top + 80 - fit.y) / fit.scale), len(sides))):
            assert left + it.width <= fit.x + sides[row, 0] * fit.scale or left >= fit.x + sides[row, 1] * fit.scale
    for i, (p, tip) in enumerate(zip(spots, anchors)):
        e = (p.elbow, p.top + 40)
        assert not any(_cross(e, tip, b[:2], b[2:]) or _cross(e, tip, (b[0], b[3]), (b[2], b[1])) for b in boxes)


def test_long_machined_list_continues_on_the_right_above_standard():
    *_, items, fit, _, spots, _ = _place(24, 3)
    assert 12 <= fit.split < 24 and [p.left for p in spots] == [k < fit.split for k in range(27)]
    right = spots[fit.split:]
    assert all(a.top < b.top for a, b in zip(right, right[1:]))
    assert right[-3].top - right[-4].top >= 80 * 1.7                              # 2 khu cách hẳn nhau
    *_, spots, _ = _place(3, 4, 2)
    assert [p.left for p in spots] == [True] * 3 + [False] * 6


def test_picture_shrinks_only_when_labels_need_room():
    sides, width = np.tile([0, 1000], (900, 1)), 1000                              # hình chữ nhật: không có góc trống
    area = (0.0, 0.0, 1960.0, 1300.0)
    few = fit_picture(sides, width, area, [Item(300.0, k % 2) for k in (0, 0, 1, 1)], 80)
    many = fit_picture(sides, width, area, [Item(300.0, int(k > 11)) for k in range(24)], 80)
    assert few.scale >= many.scale
    assert fit_picture(sides, width, area, [Item(300.0)] * 200, 80) is None


def test_label_order_matches_bom(tmp_path):
    from jig2d3d.core.assembly import set_row_order
    from jig2d3d.core.bom import machined_parts
    from jig2d3d.ui.asm_pdf import bom_rows, drawing_code, label_groups
    _device()
    asm = build_asm(tmp_path, 6)
    set_row_order(asm, machined_parts(asm)[::-1])                                 # người dùng tự xếp ngược
    groups, areas = label_groups(asm)
    assert [drawing_code(asm.parts[g[0]]) for g in groups] == [r[1] for r in bom_rows(asm)] and areas == [0] * 6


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
            assert len(d.layout.spots) == 5 and d.layout.scale > 0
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


def test_saved_view_is_used_for_next_exports(tmp_path, monkeypatch):
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui import asm_panel, pdf_style
    _device()
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    first, second = build_asm(tmp_path / "a", 3), build_asm(tmp_path / "b", 3)
    seen = []

    def run(act, answer=QtWidgets.QDialog.Rejected):
        def fake(dlg):
            seen.append(dlg.view)
            act(dlg)
            return answer
        monkeypatch.setattr(asm_panel, "run_dialog", fake)

    def save(dlg):
        dlg.set_view((45.0, -34.0, 179.0))
        dlg.btn_save.click()
        assert not dlg.btn_save.isEnabled()
        dlg.turn.slider.setValue(10)                                               # chỉnh tiếp thì lưu lại được
        assert dlg.btn_save.isEnabled()
    run(save)
    asm_panel.ask_export_pdf(None, first, "a", 0.0)                                # lưu rồi bấm Huỷ vẫn nhớ
    assert build_assembly(JigModel(first.source)).pdf_view == (45.0, -34.0, 179.0)
    run(lambda dlg: dlg.set_view(None), QtWidgets.QDialog.Accepted)
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    asm_panel.ask_export_pdf(None, second, "b", 0.0)                               # bản vẽ khác: có sẵn góc đã lưu
    assert seen == [None, (45.0, -34.0, 179.0)]
    again = build_assembly(JigModel(second.source))                                # riêng bản này cố ý tự chọn góc
    assert again.pdf_view is None and again.pdf_auto
    run(lambda dlg: dlg.btn_save.click())
    asm_panel.ask_export_pdf(None, again, "b", 0.0)
    assert seen[-1] is None and pdf_style.saved_view() is None                     # lưu lúc tự chọn góc: bỏ góc chung


def test_current_3d_view_is_copied_exactly(tmp_path):
    """Lật, xoay tự do trên khung 3D rồi lấy góc: mọi điểm nằm trên PDF đúng như trên màn hình (chỉ khác tỉ lệ)."""
    from jig2d3d.ui.asm_panel import AssemblyView
    _device()
    asm = build_asm(tmp_path, 3)
    view = AssemblyView(asm, "x")
    size = view.plotter.interactor.size()
    view.plotter.render_window.SetSize(size.width(), size.height())
    scene = Scene(asm, 0.0)
    pts = np.array([(0, 500, 0), (420, 500, 0), (0, 800, 0), (100, 600, 50)], float)
    try:
        for dx, dy in ((0, 0), (120, -60), (0, 400), (-700, 90), (35, 333)):          # kéo chuột giữa, có lần quá đỉnh -> lật ngược
            view.nav.do_rotate(dx, dy)
            ren = view.plotter.renderer
            screen = []
            for p in pts:
                ren.SetWorldPoint(*p, 1.0)
                ren.WorldToDisplay()
                screen.append(ren.GetDisplayPoint()[:2])
            screen = np.array(screen) * (1, -1)
            cam = scene.camera(view.view_angle())
            paper = np.array([cam.on_image(p) for p in pts])
            a, b = screen - screen[0], paper - paper[0]
            k = np.linalg.norm(b) / np.linalg.norm(a)
            assert np.allclose(a * k, b, atol=0.01 * np.abs(b).max())
    finally:
        scene.close()
        view.close_plotter()
