"""Hình nét thấy trong PDF lắp ráp, góc xoay bộ jig, chú thích 2 bên hình."""
import numpy as np
import pytest
from PySide6 import QtWidgets
from test_asm_pdf import _device, build_asm

from jig2d3d.ui.asm_drawing import Camera, Item, Scene, _Edges, clearance, column_choices, fit_picture, outline, place_labels, profile, view_axes, view_of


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


AREA = (70.0, 200.0, 1960.0, 1300.0)


def _place(areas, seed=1, ends=3):
    """Xếp thử: mỗi chú thích có `ends` linh kiện giống nhau ở chỗ bất kỳ trong hình thoi."""
    sides, width = _diamond()
    items = [Item(300.0 + 15 * (k % 9), a) for k, a in enumerate(areas)]
    rng = np.random.default_rng(seed)
    tips = [[(width * (0.2 + 0.6 * a), len(sides) * (0.3 + 0.4 * b), 0.0) for a, b in rng.random((ends, 2))] for _ in items]
    done = []
    for columns in column_choices(areas, tips):
        fit = fit_picture(sides, width, AREA, items, 80, columns)
        if fit is not None:
            on_page = [[(fit.x + x * fit.scale, fit.y + y * fit.scale, f) for x, y, f in t] for t in tips]
            done.append((*place_labels(on_page, items, fit, sides, AREA, 80, 40), fit, on_page))
    spots, anchors, messy, fit, on_page = min(done, key=lambda d: d[2])
    return sides, items, fit, on_page, spots, anchors


def _leaders(spots, anchors):
    return [(complex(p.elbow, p.top + 40), complex(*a)) for p, a in zip(spots, anchors)]


@pytest.mark.parametrize("seed", range(4))
def test_leaders_do_not_cross_or_crowd(seed):
    """Mũi tên không cắt nhau, không sát nhau, không chạy qua chữ; chữ không đè nhau, không đè hình."""
    sides, items, fit, tips, spots, anchors = _place([0] * 4 + [1] * 8, seed)
    lines = _leaders(spots, anchors)
    apart = [float(clearance(*lines[i], *lines[j])) for i in range(12) for j in range(i)]
    assert min(apart) > 0 and sum(d < 40 for d in apart) <= 3                       # linh kiện đặt bừa nên vài cặp có thể hơi gần
    assert all(any(a == pytest.approx(t[:2]) for t in ts) for a, ts in zip(anchors, tips))       # vẫn trỏ đúng linh kiện của nó
    boxes = []
    for it, p in zip(items, spots):
        left = AREA[0] if p.left else AREA[0] + AREA[2] - it.width
        assert AREA[1] <= p.top and p.top + 80 <= AREA[1] + AREA[3] + 1e-6
        boxes.append((left, p.top, left + it.width, p.top + 80))
        for row in range(max(int((p.top - fit.y) / fit.scale), 0), min(int((p.top + 80 - fit.y) / fit.scale), len(sides))):
            assert left + it.width <= fit.x + sides[row, 0] * fit.scale or left >= fit.x + sides[row, 1] * fit.scale
    for x0, y0, x1, y1 in boxes:
        assert all(clearance(*line, complex(x0, y0), complex(x1, y1)) > 0 and clearance(*line, complex(x0, y1), complex(x1, y0)) > 0
                   for line in lines)
    for left in (True, False):
        col = sorted(p.top for p in spots if p.left == left)
        assert all(b - a >= 80 - 1e-6 for a, b in zip(col, col[1:]))


@pytest.mark.parametrize("areas", [[0] * 3 + [1] * 9, [0] * 10 + [1] * 2, [0] * 4 + [1] * 4 + [2] * 2])
def test_each_area_stays_in_one_block(areas):
    *_, spots, _ = _place(areas)
    for left in (True, False):
        col = [areas[i] for i in sorted((i for i, p in enumerate(spots) if p.left == left), key=lambda i: spots[i].top)]
        assert sum(a != b for a, b in zip(col, col[1:])) <= len(set(col))        # mỗi khu nằm liền 1 khối, vướng lắm mới chen 1 lần


def test_column_choices_balance_the_two_sides():
    tips = [[(100.0 * k, 0.0, 0.0)] for k in range(11)]
    choices = column_choices([0] * 3 + [1] * 8, tips)
    assert sorted(choices[0][0]) == [0, 1, 2, 3, 4]                                 # linh kiện ở nửa trái thì ở lề trái
    assert all(sorted(a + b) == list(range(11)) for a, b in choices)
    right = column_choices([0] * 4 + [1] * 2, [[(x, 0.0, 0.0)] for x in (900, 950, 100, 920, 50, 80)], (0, 1000))
    assert sorted(right[0][0]) == [2, 4, 5]                                         # gia công ở nửa phải thì ra lề phải, tiêu chuẩn ở nửa trái thì về lề trái
    assert column_choices([1, 0], [[(0.0, 0, 0), (1000.0, 0, 0)]] * 2)[0] == ([1], [0])       # 2 bên như nhau: gia công bên trái
    lop = column_choices([0] * 8, [[(10.0 * k, 0.0, 0.0)] for k in range(8)], (0, 1000))
    assert len(lop[0][0]) == 8 and sorted(lop[-1][0]) == [0, 1, 2, 3]               # dồn hết 1 phía: nhường cái gần giữa nhất
    assert sorted(map(len, column_choices([1] * 5)[0])) == [2, 3] and column_choices([]) == [([], [])]


def test_leaders_go_out_on_the_side_of_the_part():
    """Linh kiện sát mép nào thì chú thích ở lề đó, dù thuộc khu nào; đường dẫn không gạch ngang hình."""
    ids = np.zeros((500, 1000), int)
    ids[60:440, 20:980] = 1
    sides, (x0, y0, x1, y1) = profile(ids)
    tips = [[(x, y, 0.0)] for x, y in ((930, 50), (40, 330), (935, 320), (30, 60), (45, 200), (940, 180))]
    items = [Item(300.0, a) for a in (0, 0, 0, 1, 1, 1)]
    area = (70.0, 200.0, 1960.0, 900.0)
    columns = column_choices([it.area for it in items], tips, (0, x1 - x0))[0]
    wrong = ([0, 1, 2], [3, 4, 5])                                                  # chia theo khu như trước: nửa số chú thích ở sai phía
    for cols in (columns, wrong):
        fit = fit_picture(sides, x1 - x0, area, items, 80, cols, most=0.6)
        on_page = [[(fit.x + x * fit.scale, fit.y + y * fit.scale, f) for x, y, f in t] for t in tips]
        spots, anchors, messy = place_labels(on_page, items, fit, sides, area, 80, 40, mask=ids[y0:y1, x0:x1] > 0)
        assert [p.left for p in spots] == [False, True, False, True, True, False]
        for a, b in _leaders(spots, anchors):
            t = np.linspace(0, 1, 200)
            u, v = ((a + (b - a) * t).real - fit.x) / fit.scale, ((a + (b - a) * t).imag - fit.y) / fit.scale
            assert (abs(b - a) * ((u > 0) & (u < x1 - x0) & (v > 0) & (v < y1 - y0)).mean()) < 0.15 * (x1 - x0) * fit.scale


def test_picture_shrinks_only_when_labels_need_room():
    sides, width = np.tile([0, 1000], (900, 1)), 1000                              # hình chữ nhật: không có góc trống
    area = (0.0, 0.0, 1960.0, 1300.0)

    def fit(n):
        return fit_picture(sides, width, area, [Item(300.0)] * n, 80, (list(range(n // 2)), list(range(n // 2, n))))
    assert fit(4).scale >= fit(24).scale and fit(200) is None


def test_label_groups_follow_bom_rows(tmp_path):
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
        dlg._wait.stop()                                                            # kẻo vẽ xen vào test sau
        assert dlg.view is None and (dlg.turn.value(), dlg.tilt.value()) == tuple(round(v) for v in drawing.auto_view())
    finally:
        drawing.close()


def test_labels_can_be_hidden_and_undone(tmp_path):
    from PySide6 import QtCore, QtTest

    from jig2d3d.ui.asm_pdf import AsmDrawing, bom_sections
    from jig2d3d.ui.pdf_view_dialog import PdfViewDialog
    _device()
    asm = build_asm(tmp_path, 5)
    rows = [s.rows for s in bom_sections(asm)]
    drawing = AsmDrawing(asm, "x", ["#888888"] * 5)
    try:
        dlg = PdfViewDialog(None, drawing, (42.0, 32.0))
        dlg.redraw()

        def ink(i):
            """Trong khung chữ của chú thích i có nét mực không."""
            r = boxes[i].toRect()
            img = dlg.page.pixmap().toImage()
            k = img.devicePixelRatio()
            return any(img.pixelColor(int(x * k), int(y * k)).lightness() < 128
                       for x in range(r.left(), r.right()) for y in range(r.top(), r.bottom()))
        boxes = dict(dlg.page.boxes)
        full = dlg.page.pixmap().toImage()
        assert len(boxes) == dlg.labels.count() == 5 and all(map(ink, boxes)) and not dlg.btn_undo.isEnabled()

        QtTest.QTest.mouseClick(dlg.page, QtCore.Qt.LeftButton, pos=boxes[2].center().toPoint())      # bấm trên hình
        assert drawing.muted == {2} and dlg.labels.item(2).checkState() == QtCore.Qt.Unchecked
        assert [ink(i) for i in range(5)] == [True, True, False, True, True]                          # cái khác giữ nguyên chỗ
        QtTest.QTest.mouseClick(dlg.page, QtCore.Qt.LeftButton, pos=boxes[2].center().toPoint())      # chỗ trống: không có gì
        assert drawing.muted == {2}
        dlg.labels.item(0).setCheckState(QtCore.Qt.Unchecked)                                          # bỏ tích trong danh sách
        assert drawing.muted == {0, 2} and not ink(0)
        dlg.redraw()                                                                                  # đổi góc vẫn giữ
        assert drawing.muted == {0, 2} and set(dlg.page.boxes) == {1, 3, 4}

        dlg.btn_all.click()
        assert not drawing.muted and dlg.page.pixmap().toImage() == full
        assert dlg.btn_undo.shortcut().toString() == "Ctrl+Z"
        dlg.btn_undo.click()                                                                          # lùi từng bước
        assert drawing.muted == {0, 2}
        dlg.btn_undo.click()
        assert drawing.muted == {2}
        dlg.btn_undo.click()
        assert not drawing.muted and not dlg.btn_undo.isEnabled() and dlg.page.pixmap().toImage() == full
        assert [s.rows for s in bom_sections(asm)] == rows
    finally:
        drawing.close()


def test_hidden_label_is_missing_in_the_pdf_for_this_export_only(tmp_path, monkeypatch):
    from jig2d3d.ui import asm_panel, asm_pdf
    _device()
    asm = build_asm(tmp_path, 3)
    out = tmp_path / "ra.pdf"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *a, **k: None)
    heads, arrow = [], asm_pdf._arrow_head
    monkeypatch.setattr(asm_pdf, "_arrow_head", lambda *a, **k: (heads.append(1), arrow(*a, **k)))
    counts = []
    for hide in ({1}, set()):
        def choose(dlg, hide=hide):
            assert not dlg.drawing.muted                          # mở lại là hiện đủ
            dlg.set_muted(hide)
            heads.clear()
            return QtWidgets.QDialog.Accepted
        monkeypatch.setattr(asm_panel, "run_dialog", choose)
        asm_panel.ask_export_pdf(None, asm, "ra", 0.0)
        assert out.read_bytes().startswith(b"%PDF")
        counts.append(len(heads))
    assert counts == [2, 3]


def test_bom_table_can_be_turned_off(tmp_path):
    from jig2d3d.ui.asm_pdf import AsmDrawing
    from jig2d3d.ui.pdf_view_dialog import PdfViewDialog
    _device()
    asm = build_asm(tmp_path, 4)
    asm.qr = "MA-QR"
    drawing = AsmDrawing(asm, "x", ["#888888"] * 4)
    try:
        dlg = PdfViewDialog(None, drawing, (42.0, 32.0))
        dlg.redraw()
        full, size = dlg.page.pixmap().toImage(), dlg.page.size()
        dlg.table.click()
        page = drawing.plan((42.0, 32.0)).page
        assert page.table is None and page.qr == "MA-QR" and page.size[0] > page.size[1]              # giấy ngang, còn dòng QR
        assert dlg.page.width() > dlg.page.height() and not dlg.page.pixmap().isNull() and dlg.error.text() == ""
        assert drawing.auto_view()                                                                    # vẫn tự chọn góc được
        dlg.table.click()
        assert dlg.page.size() == size and dlg.page.pixmap().toImage() == full
    finally:
        drawing.close()


def test_text_can_be_added_moved_edited_deleted_and_undone(tmp_path, monkeypatch):
    from PySide6 import QtCore, QtTest

    from jig2d3d.ui.asm_pdf import AsmDrawing
    from jig2d3d.ui.pdf_view_dialog import NoteDialog, PdfViewDialog
    _device()
    drawing = AsmDrawing(build_asm(tmp_path, 3), "x", ["#888888"] * 3)
    try:
        dlg = PdfViewDialog(None, drawing, (42.0, 32.0))
        dlg.redraw()
        empty = dlg.page.pixmap().toImage()
        ask = {"got": ("Ghi chú 注意\ndòng 2", 5.0)}
        monkeypatch.setattr(dlg, "_ask_note", lambda *a, **k: ask["got"])
        dlg.btn_add.click()
        assert [n.text for n in drawing.notes] == ["Ghi chú 注意\ndòng 2"] and dlg.page.pixmap().toImage() != empty
        assert dlg.page.chosen == 0 and dlg.btn_del.isEnabled() and len(drawing.note_lines(drawing.notes[0])) == 2

        def drag(a, b):
            QtTest.QTest.mousePress(dlg.page, QtCore.Qt.LeftButton, pos=a)
            QtTest.QTest.mouseMove(dlg.page, (a + b) / 2)
            QtTest.QTest.mouseMove(dlg.page, b)
            QtTest.QTest.mouseRelease(dlg.page, QtCore.Qt.LeftButton, pos=b)
        was, box = drawing.notes[0], dlg.page.notes[0]
        at = box.center().toPoint()
        drag(at, at + QtCore.QPoint(40, 60))
        new = dlg.page.notes[0]
        assert abs(new.x() - box.x() - 40) < 1 and abs(new.y() - box.y() - 60) < 1 and not drawing.muted
        dlg.btn_undo.click()                                                      # cả lần kéo là 1 bước
        assert drawing.notes == (was,)
        drag(at, at + QtCore.QPoint(-5000, 5000))                                 # kéo ra ngoài: dừng ở khung
        assert QtCore.QRectF(dlg.page.rect()).contains(dlg.page.notes[0])
        dlg.btn_undo.click()

        ask["got"] = ("khác", 9.0)
        QtTest.QTest.mouseDClick(dlg.page, QtCore.Qt.LeftButton, pos=at)
        QtTest.QTest.mouseRelease(dlg.page, QtCore.Qt.LeftButton, pos=at)         # không thả thì test sau tưởng chuột còn giữ
        assert (drawing.notes[0].text, drawing.notes[0].size) == ("khác", 9.0)
        ask["got"] = None                                                         # bấm Huỷ
        dlg.edit_note(0)
        assert drawing.notes[0].text == "khác"
        dlg.table.click()                                                         # đổi khổ giấy: chữ vẫn còn trong trang
        assert QtCore.QRectF(dlg.page.rect()).contains(dlg.page.notes[0])
        dlg.table.click()
        dlg._choose_note(0)
        dlg.btn_del.click()
        assert not drawing.notes and dlg.page.pixmap().toImage() == empty and not dlg.btn_del.isEnabled()
        for left in (1, 1, 0):
            dlg.btn_undo.click()
            assert len(drawing.notes) == left
        assert not dlg.btn_undo.isEnabled()
        assert QtWidgets.QApplication.mouseButtons() == QtCore.Qt.NoButton

        form = NoteDialog(None)
        assert not form.ok.isEnabled()                                            # chưa gõ gì
        form.edit.setPlainText(" abc ")
        assert form.ok.isEnabled() and (form.text, form.size_mm) == ("abc", 5.0)
    finally:
        drawing.close()


def test_added_text_is_remembered_with_the_drawing(tmp_path, monkeypatch):
    from jig2d3d.core.assembly import PdfNote, build_assembly
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui import asm_panel
    _device()
    asm = build_asm(tmp_path, 3)
    out = tmp_path / "ra.pdf"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(asm_panel.AsmDrawing, "auto_view", lambda self: (42.0, 32.0))      # khỏi dò góc cho nhanh
    note = PdfNote("Ghi chú\n注意", 0.25, 0.5, 6.0)

    def run(notes, answer):
        def fake(dlg):
            seen.append((dlg.drawing.notes, dlg.drawing.table))
            dlg.drawing.show_table(False)
            dlg._change(notes=notes)
            return answer
        monkeypatch.setattr(asm_panel, "run_dialog", fake)
        asm_panel.ask_export_pdf(None, asm, "ra", 0.0)
    seen = []
    run((note,), QtWidgets.QDialog.Rejected)
    assert asm.pdf_notes == () and not out.exists()
    run((note,), QtWidgets.QDialog.Accepted)
    assert out.read_bytes().startswith(b"%PDF")
    assert build_assembly(JigModel(asm.source)).pdf_notes == (note,)
    run((), QtWidgets.QDialog.Accepted)
    assert build_assembly(JigModel(asm.source)).pdf_notes == ()
    assert seen == [((), True), ((), True), ((note,), True)]                      # bảng BOM lần nào mở lại cũng có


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
