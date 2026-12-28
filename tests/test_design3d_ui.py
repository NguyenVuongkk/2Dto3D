"""Cửa sổ Thiết kế 3D: bấm chuột chọn mặt, vẽ sketch, đùn, cắt, xoay, bo cạnh, dán từ AutoCAD, hoàn tác, xuất file."""
import math

import numpy as np
import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6 import QtCore, QtGui

from jig2d3d import i18n
from jig2d3d.core import cad_paste as cp
from jig2d3d.core import part3d as p3
from jig2d3d.core import sketch_geo as sk

Q, E = QtCore.Qt, QtCore.QEvent


@pytest.fixture
def win():
    from jig2d3d.ui.design3d_window import DesignWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = DesignWindow()
    w.setAttribute(Q.WA_DontShowOnScreen, True)
    w.resize(1200, 800)
    w.show()
    app.processEvents()
    yield w
    w.mode = "idle"
    w.part._saved = w.part.items
    w.close()
    w.deleteLater()


def send(w, kind, pos, button=Q.LeftButton, held=Q.NoButton, mods=Q.NoModifier):
    c = w.view.canvas
    QtWidgets.QApplication.sendEvent(c, QtGui.QMouseEvent(kind, pos, c.mapToGlobal(pos), button, held, mods))


def px(w, point):
    return QtCore.QPointF(*w.view.to_px(point)[0])


def click(w, point, mods=Q.NoModifier):
    """Bấm chuột trái vào chỗ có điểm 3D `point`."""
    at = px(w, point)
    send(w, E.MouseMove, at, Q.NoButton)
    send(w, E.MouseButtonPress, at, held=Q.LeftButton, mods=mods)
    send(w, E.MouseButtonRelease, at, mods=mods)


def on(w, u, v):
    return w.frame.to3d([(u, v)])[0]


def key(w, k, text=""):
    QtWidgets.QApplication.sendEvent(w.view.canvas, QtGui.QKeyEvent(E.KeyPress, k, Q.NoModifier, text))


def plate(w, t=10):
    """Tấm 100 × 60 vẽ bằng công cụ Chữ nhật: gõ số cho góc thứ 2."""
    w.sel = [("plane", "TOP")]
    w.start_feature(p3.EXTRUDE)
    assert w.mode == "sketch"
    w.set_tool("rect")
    click(w, on(w, 0.2, -0.2))                              # gần gốc: bắt đúng gốc
    w.at = (5.0, 5.0)
    w._typed([None, None], [100.0, 60.0])
    w.finish_sketch()
    assert w.mode == "feature"
    w.panel.depth.setValue(t)
    w.finish_feature()
    assert w.mode == "idle" and not w.body.errors


def test_quy_trinh_extrude_cut_fillet_bang_chuot(win):
    plate(win)
    assert win.body.box == ((0, 0, 0), (100, 60, 10))
    from jig2d3d.ui.nav3d import set_view
    set_view(win.view.plotter, "ISO", 1.0)
    # Extrude Cut khi chưa chọn mặt: phần mềm hỏi mặt, bấm mặt trên của tấm
    win.sel = []
    win.start_feature(p3.EXTRUDE, True)
    assert win.mode == "plane"
    click(win, (50, 30, 10))
    assert win.mode == "sketch" and win.sketch.plane.link[1] == "end"
    win.set_tool("circle")
    click(win, on(win, 50, 30))
    win.at = (55.0, 30.0)
    win._typed([None, None], [20.0, None])
    win.finish_sketch()
    win.panel.end.setCurrentIndex(win.panel.end.findData(p3.THROUGH))
    win._preview()
    assert not win.panel.error.text() and any(n.startswith("ghost") for n in win.view._names)
    win.finish_feature()
    assert win.body.volume == pytest.approx(60000 - 1000 * math.pi, rel=1e-5)
    # Fillet: bấm vào 1 cạnh trên, bấm lần nữa để bỏ, rồi bấm lại
    set_view(win.view.plotter, "ISO", 1.0)
    win.sel = []
    win.start_feature(p3.FILLET)
    for n in (1, 0, 1):
        click(win, (50, 0, 10))
        assert len(win.draft.edges) == n
    win.panel.size.setValue(500)
    win._preview()
    assert "giảm bán kính" in win.panel.error.text()
    win.finish_feature()
    assert win.mode == "feature"                            # lỗi thì bảng vẫn mở để sửa số
    win.panel.size.setValue(2)
    win.finish_feature()
    assert win.mode == "idle" and win.body.volume == pytest.approx(60000 - 1000 * math.pi - (4 - math.pi) * 100, rel=1e-5)
    # sửa lại chiều dày tấm từ cây lệnh: lỗ và cạnh bo đi theo
    ext = next(x for x in win.part.items if isinstance(x, p3.Feature))
    win.edit_item(ext.id)
    assert win.body.shape is None                           # lùi về trước bước đang sửa
    win.panel.depth.setValue(20)
    win.finish_feature()
    assert not win.body.errors and win.body.box[1][2] == 20
    win.undo()
    assert win.body.box[1][2] == 10
    win.redo()
    assert win.body.box[1][2] == 20


def test_ve_duong_thang_trim_keo_dau_net_hoan_tac(win):
    win.sel = [("plane", "FRONT")]
    win.start_sketch()
    assert win.tool == "line"
    for p in ((0, 0), (30, 0), (30, 20), (0, 0)):
        click(win, on(win, *p))
    assert len(win.sketch.curves) == 3 and not win.pts      # khép kín thì tự dừng
    assert len(p3.profile(win.sketch.curves).regions) == 1
    win.set_tool("select")
    a, b = px(win, on(win, 30, 20)), px(win, on(win, 30, 28))
    send(win, E.MouseButtonPress, a, held=Q.LeftButton)
    send(win, E.MouseMove, b, Q.NoButton, held=Q.LeftButton)
    send(win, E.MouseButtonRelease, b)
    assert len(p3.profile(win.sketch.curves).regions) == 1  # 2 nét nối nhau cùng đi theo
    assert sk.bbox([c for c, _ in win.sketch.curves])[1][1] == pytest.approx(28, abs=0.6)
    win.undo()
    assert sk.bbox([c for c, _ in win.sketch.curves])[1][1] == pytest.approx(20, abs=0.3)
    win.set_curves([(("L", (-10.0, 0.0), (10.0, 0.0)), False), (("L", (0.0, -10.0), (0.0, 10.0)), False)])
    win.normal_to()
    win.set_tool("trim")
    click(win, on(win, 7, 0))
    assert (("L", (-10.0, 0.0), (0.0, 0.0)), False) in win.sketch.curves and len(win.sketch.curves) == 2
    key(win, Q.Key_Escape)
    assert win.tool == "select"
    click(win, on(win, -6, 0))
    assert len(win.chosen) == 1
    key(win, Q.Key_Delete)
    assert len(win.sketch.curves) == 1
    win.cancel_sketch()
    assert not win.part.items


def test_sua_so_net_dang_chon(win):
    win.sel = [("plane", "TOP")]
    win.start_sketch()
    win.set_curves([(c, False) for c in sk.rectangle((0, 0), (10, 10))])
    win.set_tool("select")
    win.chosen = {0}                                        # cạnh dưới (0, 0) -> (10, 0)
    win._draw_sketch()
    e = win.panel.fields[4]
    e.setText("25")
    e.editingFinished.emit()
    QtWidgets.QApplication.processEvents()
    assert sk.bbox([c for c, _ in win.sketch.curves])[1].tolist() == [25, 10]
    assert len(p3.profile(win.sketch.curves).regions) == 1


def test_revolve_bam_chon_truc(win):
    win.sel = [("plane", "FRONT")]
    win.start_feature(p3.REVOLVE)
    win.set_curves([(c, False) for c in sk.rectangle((5, 0), (15, 20))])
    win.normal_to()
    win.finish_sketch()
    win._preview()
    assert "trục xoay" in win.panel.error.text()
    win.view.look(win.body.sketches[win.draft.sketch][1])
    click(win, (5, 0, 7))                                   # cạnh trái của chữ nhật làm trục
    win._preview()
    assert not win.panel.error.text()
    win.finish_feature()
    assert win.body.volume == pytest.approx(math.pi * 100 * 20, rel=1e-5)


def test_dan_tu_autocad(win, monkeypatch, tmp_path):
    import ezdxf
    doc = ezdxf.new()
    doc.modelspace().add_lwpolyline([(110, 70), (130, 70), (130, 80), (110, 80)], close=True)
    f = str(tmp_path / "c.dxf")
    doc.saveas(f)
    monkeypatch.setattr(cp, "live_ucs", lambda: cp.Ucs((100, 50, 0)))
    mime = QtCore.QMimeData()
    mime.setData('application/x-qt-windows-mime;value="AutoCAD.r24"', f.encode("utf-16-le") + b"\0\0")

    class Clip:
        def mimeData(self):
            return mime
    monkeypatch.setattr(QtWidgets.QApplication, "clipboard", staticmethod(lambda: Clip()))
    win.paste()                                             # chưa có sketch: hỏi mặt rồi mới dán
    assert win.mode == "plane"
    win._pick(("plane", "TOP"), False)
    assert win.mode == "sketch" and len(win.sketch.curves) == 4
    assert np.allclose(sk.bbox([c for c, _ in win.sketch.curves]), ((10, 20), (30, 30)))
    win.start_feature(p3.EXTRUDE)
    win.panel.depth.setValue(5)
    win.finish_feature()
    assert win.body.box == ((10, 20, 0), (30, 30, 5))       # gốc UCS = gốc toạ độ linh kiện


def test_xuat_va_mo_lai(win, monkeypatch, tmp_path):
    plate(win)
    F = QtWidgets.QFileDialog
    said = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *a, **k: said.append(a[2]))
    monkeypatch.setattr(F, "getSaveFileName", lambda *a, **k: (str(tmp_path / "tam_khoi.dxf"), ""))
    win.export_block()
    assert (tmp_path / "tam_khoi.dxf").exists() and (tmp_path / "tam.step").exists() and said
    monkeypatch.setattr(F, "getSaveFileName", lambda *a, **k: (str(tmp_path / "tam.jpart"), ""))
    assert win.save() and not win.part.dirty
    items = win.part.items
    win.new_file()
    assert not win.part.items
    win.open_file(str(tmp_path / "tam.jpart"))
    assert win.part.items == items and win.body.box == ((0, 0, 0), (100, 60, 10))


def test_doi_tieng_trung(win):
    plate(win)
    i18n.set_lang("zh")
    try:
        win.apply_lang()
        assert win.acts["extrude"].text() == "拉伸" and "3D 设计" in win.windowTitle()
        win.start_feature(p3.FILLET)
        win._preview()
        win.cancel_feature()
    finally:
        i18n.set_lang("vi")


def test_mo_tu_cua_so_chinh():
    from jig2d3d.ui.main_window import MainWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    main = MainWindow()
    main.act_design.trigger()
    app.processEvents()
    first = main._design
    assert first is not None and first.isVisible()
    main.open_design()                                      # bấm lại: vẫn cửa sổ đó
    assert main._design is first
    main.close()                                            # đóng phần mềm thì đóng luôn cửa sổ thiết kế
    assert main._design is None
    main.deleteLater()
