"""Cửa sổ thiết kế 3D: gõ lệnh, bấm chuột, bắt điểm, phóng to khung, xoay chỉ ở hình chiếu bằng, sửa biên dạng, lưu / xuất."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import ezdxf
import numpy as np
import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6 import QtCore
from PySide6.QtTest import QTest

from jig2d3d import i18n
from jig2d3d.core import design as ds
from jig2d3d.ui import design_window as dw

Q = QtCore.Qt


@pytest.fixture
def win(monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.clipboard().clear()
    w = dw.DesignWindow()
    w.show()
    app.processEvents()
    app.processEvents()
    yield w
    monkeypatch.setattr(w, "keep_changes", lambda: True)
    w.close()
    w.deleteLater()


def keys(w, *lines):
    for s in lines:
        QTest.keyClicks(w.line, s)
        QTest.keyClick(w.line, Q.Key_Space)


def click(w, view, p, mod=Q.NoModifier, button=Q.LeftButton):
    c = w.panes[view].canvas
    at = c.to_px(p).toPoint()
    QTest.mouseMove(c, at)
    QTest.mouseClick(c, button, mod, at)


def plate(w):
    keys(w, "rec", "0,0", "100,60", "ext")
    w.select_all()
    keys(w, "", "", "10")
    w.settle()
    w.fit_all()


def box(w, k=0):
    return ds.solid(w.design.parts[k]).box


def test_ve_dun_bang_ban_phim_va_chuot(win):
    plate(win)
    assert box(win) == ((0, 0, 0), (100, 60, 10))
    pid = win.design.parts[0].id
    assert all(win.projection(v)[pid][0] for v in ds.PLANES)
    # bấm gần góc tấm: bắt đúng đầu mút; chuột phải = Enter
    keys(win, "l")
    click(win, "BANG", (100.6, 59.5))
    click(win, "BANG", (0.7, 0.4))
    click(win, "BANG", (50, 30), button=Q.RightButton)
    assert not win.engine.busy
    line = win.design.ents[0].cur
    assert np.allclose(line[1], (100, 60)) and np.allclose(line[2], (0, 0))
    # khung kéo phải -> trái chọn cả nét lẫn linh kiện, Delete xoá, Ctrl+Z lấy lại
    click(win, "BANG", (104, 64))
    click(win, "BANG", (40, 20))
    assert win.engine.selection == {pid, win.design.ents[0].id}
    QTest.keyClick(win.line, Q.Key_Delete)
    assert not win.design.parts and not win.design.ents
    win.run("U")
    assert len(win.design.parts) == 1 and len(win.design.ents) == 1


def test_ve_o_hinh_phu_sinh_ra_cac_hinh_khac(win):
    win.toggle_max("DUOI")
    QtWidgets.QApplication.processEvents()
    assert win.engine.view == "DUOI" and [v for v, p in win.panes.items() if p.isVisible()] == ["DUOI"]
    keys(win, "rec", "0,0", "30,8", "ext")
    win.select_all()
    keys(win, "", "", "12")
    win.toggle_max("DUOI")
    win.settle()
    assert all(p.isVisible() for p in win.panes.values())
    assert np.allclose(box(win), ((0, -12, 0), (30, 0, 8)))
    assert all(win.projection(v) for v in ds.PLANES)


def test_dang_do_lenh_khong_nhay_sang_hinh_khac(win):
    keys(win, "l", "0,0")
    click(win, "PHAI", (0, 0))
    assert win.engine.view == "BANG" and win.engine.busy and not win.design.ents
    win.escape()
    click(win, "PHAI", (0, 0))
    assert win.engine.view == "PHAI"


def test_chi_hinh_bang_xoay_duoc(win):
    plate(win)
    for v, pane in win.panes.items():
        c = pane.canvas
        mid = c.rect().center()
        QTest.mousePress(c, Q.MiddleButton, Q.ShiftModifier, mid)
        ev = lambda p: QtCore.QCoreApplication.sendEvent(c, __import__("PySide6.QtGui", fromlist=["QMouseEvent"]).QMouseEvent(
            QtCore.QEvent.MouseMove, QtCore.QPointF(p), QtCore.QPointF(p), Q.NoButton, Q.MiddleButton, Q.ShiftModifier))
        ev(mid + QtCore.QPoint(30, 20))
        QTest.mouseRelease(c, Q.MiddleButton, Q.ShiftModifier, mid)
        assert c.turned == (v == "BANG"), v
        if v != "BANG":
            assert np.allclose(c.rot, ds.frame(v))
    top = win.panes["BANG"].canvas
    r = top.rot
    assert np.allclose(r @ r.T, np.eye(3)) and np.linalg.det(r) > 0
    if not os.environ.get("GITHUB_ACTIONS"):
        img = top.grab().toImage()
        colors = {img.pixelColor(x, y).name() for x in range(0, img.width(), 5) for y in range(0, img.height(), 5)}
        assert len(colors) > 3
    keys(win, "l")                                                 # gọi lệnh vẽ: tự về nhìn thẳng
    assert not top.turned
    win.escape()
    top.iso()
    assert top.turned and top.rot[1][2] > 0.5                      # Z đứng


def test_sua_so_va_sua_bien_dang(win, monkeypatch):
    plate(win)
    d = win.design
    p = d.parts[0]
    dlg = dw.FeatureDialog(win, p.features[0])
    dlg.hi.setValue(15)
    win._change(p, (dlg.result_feature(),))
    assert box(win)[1][2] == 15
    before = d.state
    win.edit_profile(d.parts[0], 0)
    assert len(d.ents) == 1 and win.editing
    win.run("EXT")
    assert not win.engine.busy                                     # đang sửa biên dạng thì chưa cho đùn
    keys(win, "c", "50,30", "10")
    assert win.finish_profile()
    assert abs(ds.solid(d.parts[0]).volume - 15 * (6000 - np.pi * 100)) < 0.1 and not d.ents
    win.run("U")
    assert d.state == before
    win.edit_profile(d.parts[0], 0)
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a, **k: None)
    keys(win, "l", "0,0", "5,5", "")
    assert not win.finish_profile() and win.editing                # biên dạng hỏng: ở lại sửa tiếp
    win.drop_profile()
    assert d.state == before and not win.editing


def test_an_linh_kien_va_ngon_ngu(win):
    plate(win)
    win.tree.topLevelItem(0).setCheckState(0, Q.Unchecked)
    QtWidgets.QApplication.processEvents()
    win.settle()
    assert not win.design.parts[0].visible and not win.projection("BANG")
    i18n.set_lang("zh")
    try:
        win.apply_lang()
        assert win.panes["BANG"].title.text() == i18n.ZH["Hình chiếu bằng"]
    finally:
        i18n.set_lang("vi")
        win.apply_lang()


def test_luu_mo_nhap_xuat(win, tmp_path, monkeypatch):
    M = QtWidgets.QMessageBox
    for name in ("information", "warning"):
        monkeypatch.setattr(M, name, lambda *a, **k: M.Ok)
    doc = ezdxf.new()
    doc.modelspace().add_lwpolyline([(500, 500), (540, 500), (540, 520), (500, 520)], close=True)
    src = str(tmp_path / "cad.dxf")
    doc.saveas(src)
    win.import_cad(src)
    keys(win, "0,0")
    assert len(win.design.ents) == 1
    keys(win, "ext")
    win.select_all()
    keys(win, "", "", "5")
    assert box(win) == ((0, 0, 0), (40, 20, 5))
    for suffix, fn in ((".jig3d", win.save_as), (".step", win.export_step), (".dxf", win.export_dxf)):
        out = str(tmp_path / ("ra" + suffix))
        monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, out=out, **k: (out, ""))
        fn()
        assert os.path.getsize(out) > 200, suffix
    assert not win.design.dirty
    state = win.design.state
    win._reset(ds.Design())
    assert not win.design.parts
    win.open_file(str(tmp_path / "ra.jig3d"))
    assert win.design.state == state and win.projection("PHAI")


def test_chep_dan_giua_cac_hinh(win):
    keys(win, "c", "0,0", "4")
    win.select_all()
    win.run("COPYCLIP")
    win.activate("PHAI")
    win.paste()
    keys(win, "20,20")
    got = win.design.ents[-1]
    assert got.view == "PHAI" and np.allclose(got.cur[1], (24, 24))


def test_nut_tren_cua_so_chinh(monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from jig2d3d.ui.main_window import MainWindow
    m = MainWindow()
    m.open_design()
    first = m._design
    m.open_design()
    assert m._design is first
    keys(first, "c", "0,0", "4")
    monkeypatch.setattr(first, "keep_changes", lambda: False)
    assert not m.close()                                           # bấm Huỷ ở câu hỏi lưu: phần mềm không đóng
    monkeypatch.setattr(first, "keep_changes", lambda: True)
    assert m.close() and m._design is None
    app.processEvents()
