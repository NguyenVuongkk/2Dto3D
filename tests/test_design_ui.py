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


def test_hinh_bang_to_nhat_va_doi_co_hinh_phu(win):
    app = QtWidgets.QApplication.instance()
    plate(win)
    top = win.panes["BANG"].canvas
    area = lambda v: win.panes[v].width() * win.panes[v].height()
    assert area("BANG") > 0.4 * win.cols.width() * win.cols.height()
    for v in dw.SIDES:                                             # cùng tỉ lệ thì gióng thẳng hàng với hình bằng
        c = win.panes[v].canvas
        assert c.scale == top.scale
        if c.scale == top.scale:
            a, b = (x.mapToGlobal(x.to_px((0, 0))) for x in (c, top))
            assert abs(a.y() - b.y() if v in dw.BESIDE else a.x() - b.x()) < 0.01, v
    # kéo ranh giới: hình trái to ra, nhớ cho lần mở sau
    win.cols.moveSplitter(300, 1)
    app.processEvents()
    assert abs(win.panes["TRAI"].width() - 300) < 10
    # thu gọn cả 4: hình bằng to thêm và vẽ to theo; mở lại đúng cỡ cũ
    before, width = area("BANG"), win.panes["TRAI"].width()
    for v in dw.SIDES:
        win.panes[v].buttons["small"].click()
    app.processEvents()
    app.processEvents()
    assert area("BANG") > before and not any(win.panes[v].canvas.isVisible() for v in dw.SIDES)
    again = dw.DesignWindow()
    assert again.small == set(dw.SIDES) and again.sides == win.sides
    again.deleteLater()
    win.toggle_max("TRAI")                                         # phóng to hình đang thu gọn rồi thu về
    app.processEvents()
    assert win.panes["TRAI"].canvas.isVisible() and not top.isVisible()
    win.toggle_max("TRAI")
    app.processEvents()
    assert not win.panes["TRAI"].canvas.isVisible() and top.isVisible()
    win.toggle_small("TRAI")
    app.processEvents()
    assert abs(win.panes["TRAI"].width() - width) < 3
    # đang phóng chi tiết ở hình bằng thì đổi cỡ khung không làm mất chỗ đang xem
    top.zoom(4)
    kept = top.scale, top.center
    win.toggle_small("PHAI")
    app.processEvents()
    assert (top.scale, top.center) == kept
    win.activate("DUOI")                                           # chuyển sang hình đang thu gọn: tự mở
    assert win.panes["DUOI"].canvas.isVisible()
    keys(win, "l", "0,0")
    win.toggle_small("DUOI")                                       # lệnh đang dở ở hình này: không cho thu gọn
    assert "DUOI" not in win.small
    win.escape()
    win.default_sides()
    app.processEvents()
    assert not win.small and win.sides == dw.SIDES


def test_thu_gon_hinh_bang_thi_hinh_khac_lap_cho(win):
    app = QtWidgets.QApplication.instance()
    plate(win)
    size = lambda v: (win.panes[v].width(), win.panes[v].height())
    before = {v: size(v) for v in ds.PLANES}

    def fold(*views):
        for v in views:
            win.panes[v].buttons["small"].click()
        app.processEvents()
        app.processEvents()
    fold("BANG")
    assert win.engine.view != "BANG" and size("BANG")[1] < 50
    assert size("TREN")[1] > 250 and size("DUOI")[1] > 250
    fold("TREN")                                                   # còn hình dưới lấp hết cột giữa
    assert size("DUOI")[1] > 550
    fold("DUOI")                                                   # cả cột giữa thu gọn: trái, phải chia nhau
    assert size("TRAI")[0] > 330 and size("PHAI")[0] > 330
    fold("TRAI")
    assert size("PHAI")[0] > 650
    fold("PHAI")                                                   # hình cuối cùng: không cho thu gọn
    assert "PHAI" not in win.small and win.panes["PHAI"].canvas.isVisible()
    fold("BANG", "TREN", "DUOI", "TRAI")
    assert not win.small and all(np.allclose(size(v), before[v], atol=3) for v in ds.PLANES)


def test_thu_gon_cot_lenh_va_bang_linh_kien(win):
    app = QtWidgets.QApplication.instance()
    plate(win)
    top = win.panes["BANG"].canvas
    start, scale, old = win.cols.width(), top.scale, win.parts_panel.width()
    for panel in (win.tools, win.parts_panel):
        before = win.cols.width()
        panel.button.click()
        app.processEvents()
        app.processEvents()
        assert panel.width() <= dw.STRIP and win.cols.width() > before + 150
    assert top.scale > scale                                       # hình vẽ to theo
    again = dw.DesignWindow()
    assert again.tools.small and again.parts_panel.small
    again.deleteLater()
    for panel in (win.tools, win.parts_panel):
        panel.button.click()
    app.processEvents()
    app.processEvents()
    assert abs(win.cols.width() - start) < 4 and abs(win.parts_panel.width() - old) < 4
    assert win.tree.isVisible()


def test_doi_truc_bang_nut_bam(win):
    plate(win)

    def press(text):
        row = win.choice_row
        next(b for b in (row.itemAt(i).widget() for i in range(row.count())) if b.text() == text).click()
    assert not win.choices
    win.run("HETRUC")
    keys(win, "")
    QtWidgets.QApplication.processEvents()
    assert win.minimumSizeHint().width() < 1300                    # hàng nút không làm cửa sổ giãn ra
    press("X +90°")
    press("Góc về 0")
    while win._timer.isActive():
        QtWidgets.QApplication.processEvents()
    assert np.allclose(box(win), ((0, 0, 0), (100, 10, 60)))
    for v in ds.PLANES:                                            # các khung tự canh lại, thấy trọn khối
        c = win.panes[v].canvas
        lo, hi = win.extent(v, bare=True)
        assert c.rect().contains(c.to_px(lo).toPoint()) and c.rect().contains(c.to_px(hi).toPoint()), v
    press("Xong")
    assert not win.engine.busy and not win.choice_row.count()
    win.run("U")
    assert np.allclose(box(win), ((0, 0, 0), (100, 60, 10)))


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


def test_xoay_3d_thi_anh_khoi_xoay_theo(win):
    """Ảnh tô bóng phải chụp lại theo góc nhìn, mức phóng và khối mới, không giữ ảnh của lần xoay đầu."""
    plate(win)
    c = win.panes["BANG"].canvas
    size = 400, 300

    def spot():
        """Hộp bao phần có khối trong ảnh, so với hộp bao tính từ góc nhìn (px)."""
        parts = win.design.parts
        focus = c.rot.T @ np.array([*c.center, 0.0])
        img = win.shade.image(parts, c.rot, focus, 2.0, *size)
        assert img is not None
        a = np.frombuffer(img.constBits(), np.uint8).reshape(size[1], img.bytesPerLine())[:, :3 * size[0]]
        a = a.reshape(size[1], size[0], 3).astype(int)
        y, x = np.nonzero(np.abs(a - a[0, 0]).max(axis=2) > 12)
        v = (np.asarray(ds.mesh(parts[0])[0]) @ c.rot.T)[:, :2] - c.center
        want = np.array([v[:, 0].min(), -v[:, 1].max(), v[:, 0].max(), -v[:, 1].min()]) * 2.0 + [200, 150, 200, 150]
        return np.array([x.min(), y.min(), x.max(), y.max()]), want

    c.iso()
    seen = []
    for turn in ((0, 0), (40, 0), (0, 25), (-70, 10)):
        c.orbit(*turn)
        got, want = spot()
        assert np.allclose(got, want, atol=3), turn
        seen.append(tuple(got))
    assert len(set(seen)) == len(seen)
