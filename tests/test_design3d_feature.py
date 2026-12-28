"""Cửa sổ Thiết kế 3D lúc nhập 1 bước dựng khối: bấm / kéo thật trên khung 3D, bảng thông số, các lệnh Hole, Pattern, Mirror, mặt tham
chiếu, Shell."""
import math
from dataclasses import replace

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6 import QtCore, QtGui, QtTest

from jig2d3d import i18n
from jig2d3d.core import part3d as p3
from jig2d3d.core import part3d_hole as ph
from jig2d3d.core import sketch_geo as sk
from jig2d3d.ui.design3d_drag import rounded, signed, step_for
from jig2d3d.ui.design3d_feature_panel import HOLES
from jig2d3d.ui.design3d_panels import NumberBox, number

Q, E = QtCore.Qt, QtCore.QEvent
PI = math.pi


@pytest.fixture
def win(tmp_path):
    from jig2d3d.ui.design3d_window import DesignWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = DesignWindow(settings=QtCore.QSettings(str(tmp_path / "a.ini"), QtCore.QSettings.IniFormat))
    w.setAttribute(Q.WA_DontShowOnScreen, True)
    w.resize(1200, 800)
    w.show()
    app.processEvents()
    rect = tuple((c, False) for c in sk.rectangle((0, 0), (100, 60)))
    w.part.set((p3.Sketch("1", "Sketch1", p3.Plane(p3.BASE["TOP"]), rect), p3.Feature("2", "Extrude1", p3.EXTRUDE, sketch="1")))
    w.rebuild(fit=True)
    yield w
    w.mode = "idle"
    w.part._saved = w.part.items
    w.close()
    w.deleteLater()


def send(w, kind, pos, button=Q.LeftButton, held=Q.NoButton):
    c = w.view.canvas
    QtWidgets.QApplication.sendEvent(c, QtGui.QMouseEvent(kind, pos, c.mapToGlobal(pos), button, held, Q.NoModifier))


def px(w, point):
    return QtCore.QPointF(*w.view.to_px(point)[0])


def click(w, at):
    at = at if isinstance(at, QtCore.QPointF) else px(w, at)
    send(w, E.MouseMove, at, Q.NoButton)
    send(w, E.MouseButtonPress, at, held=Q.LeftButton)
    send(w, E.MouseButtonRelease, at)


def drag(w, a, b):
    send(w, E.MouseMove, a, Q.NoButton)
    send(w, E.MouseButtonPress, a, held=Q.LeftButton)
    for t in (0.3, 0.7, 1.0):
        send(w, E.MouseMove, a + (b - a) * t, Q.NoButton, held=Q.LeftButton)
    send(w, E.MouseButtonRelease, b)


def middle(w, k=0):
    """Giữa thân mũi tên thứ k."""
    a, b, _ = w.grips._line(w.grips.arrows[k])
    return QtCore.QPointF(*((a + b) / 2))


def by(w, d):
    """Độ dời trên màn hình (px) ứng với độ dời 3D."""
    return px(w, d) - px(w, (0, 0, 0))


def test_o_so_nhan_phep_tinh():
    assert number("100/2+5") == 55 and number("12,5") == 12.5 and number(" 8 mm") == 8 and number("(2+3)*-2") == -10
    assert number("") is None and number("__import__('os')") is None and number("1/0") is None and number("9**9**9") is None
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    b = NumberBox(10)
    b.selectAll()
    QtTest.QTest.keyClicks(b, "100/8+0,5")
    assert b.value() == 13 and b.text() == "100/8+0,5 mm"
    b.interpretText()
    b.lineEdit().setText("abc")
    b.interpretText()
    assert b.value() == 13 and b.text() == "13 mm"
    assert step_for(0.01) == 0.1 and step_for(0.05) == 0.5 and step_for(0.2) == 1 and rounded(12.4, 0.5) == 12.5 and signed(0.0, 1) == 1


def test_keo_mui_ten_doi_chieu_sau_va_dao_chieu(win):
    win.edit_item("2")
    drag(win, middle(win), middle(win) + by(win, (0, 0, 7)))
    assert win.panel.depth.value() == 17 and not win.panel.flip.isChecked()
    drag(win, middle(win), middle(win) + by(win, (0, 0, -30)))      # kéo qua mặt vẽ: đảo chiều
    assert win.panel.depth.value() == 13 and win.panel.flip.isChecked()
    win.panel.end.setCurrentIndex(win.panel.end.findData(p3.MID))
    win._preview()
    win.panel.depth.setValue(20)
    win._preview()
    drag(win, middle(win), middle(win) + by(win, (0, 0, win.grips.arrows[0].value)))
    assert win.panel.depth.value() == 40                             # Mid Plane: đỉnh mũi tên dời 1, chiều sâu dời 2
    win.panel.end.setCurrentIndex(win.panel.end.findData(p3.BLIND))
    win.panel.side.setChecked(True)
    win.panel.depth2.setValue(4)
    win._preview()
    assert len(win.grips.arrows) == 2
    win.finish_feature()
    lo, hi = win.body.box
    assert not win.body.errors and hi[2] - lo[2] == 44 and not win.grips.arrows and "grips" not in win.view.overlay.layers


def test_bam_mui_ten_go_so(win):
    win.edit_item("2")
    click(win, middle(win))
    assert win.number is not None and win.number.open
    win.number.edit.setText("50/2")
    win.number.accept()
    assert win.panel.depth.value() == 25
    QtTest.QTest.keyClick(win.panel.depth, Q.Key_Return)            # Enter trong ô số = Xong
    assert win.mode == "idle" and win.body.box[1][2] == 25


def test_up_to_surface_va_nho_so_lan_truoc(win):
    face = p3.link_plane((0, 0, 1), 10.0, win.body.planes)
    small = lambda x: tuple((c, False) for c in sk.rectangle((x, 10), (x + 10, 20)))  # noqa: E731
    win.part.put(p3.Sketch("3", "Sketch2", face, small(10)))
    win.rebuild()
    win.start_feature(p3.EXTRUDE)
    assert win.draft.sketch == "3"
    win.panel.depth.setValue(12)
    win.finish_feature()
    win.part.put(p3.Sketch("5", "Sketch3", face, small(50)))
    win.rebuild()
    win.start_feature(p3.EXTRUDE)
    assert win.panel.depth.value() == 12                            # số lần trước
    win.panel.end.setCurrentIndex(win.panel.end.findData(p3.UPTO))
    assert win.panel.active == "upto"
    win._preview()
    assert "Bấm vào mặt phẳng" in win.panel.error.text()
    click(win, (15, 15, 22))
    win._preview()
    assert win.panel.f.upto.link == ("4", "end") and not win.panel.error.text()
    win.finish_feature()
    win.part.set(replace(x, depth=20.0) if x.id == "4" else x for x in win.part.items)
    win.rebuild()
    assert win.body.volume == pytest.approx(60000 + 2 * 100 * 20) and not win.body.errors
    win.edit_item("6")                                              # bấm đỉnh thay cho mặt
    click(win, (10, 10, 30))
    assert isinstance(win.panel.f.upto, p3.Spot) and win.panel.f.upto.p == (10, 10, 30)


def test_hole_wizard(win):
    win.start_feature(p3.HOLE)
    assert win.panel.active == "plane" and win.panel.f.hole.kind == ph.CLEAR
    win.panel.kinds.button([k for k, *_ in HOLES].index(ph.CBORE)).click()
    win.panel.size_box.setCurrentText("M5")
    assert (win.panel.dia.value(), win.panel.head_dia.value(), win.panel.head_depth.value()) == (5.5, 10, 5.4)
    click(win, (20, 20, 10))
    click(win, (80, 20.4, 10))                                      # gần thẳng hàng với lỗ đầu: bắt ngang
    assert win.panel.f.spots == ((20, 20), (80, 20)) and win.panel.table.rowCount() == 2
    click(win, px(win, (50, 0, 10)) + QtCore.QPointF(1, -3))
    assert win.panel.f.spots[2] == (50, 0)                          # trung điểm cạnh
    win._preview()
    drag(win, px(win, (50, 0, 10)), px(win, (50, 40, 10)))
    assert win.panel.f.spots[2] == (50, 40)
    win.panel.table.item(2, 1).setText("80/2-5")
    assert win.panel.f.spots[2] == (50, 35)
    click(win, (50, 0, 5))                                          # mặt bên: không cho lẫn mặt
    assert len(win.panel.f.spots) == 3
    win._preview()
    assert "ghost" in win.view._names
    win.finish_feature()
    one = PI * (25 * 5.4 + 2.75 ** 2 * 4.6)
    assert win.body.volume == pytest.approx(60000 - 3 * one, rel=1e-6) and win.part.items[-1].name == "M5 Counterbore1"
    win.start_feature(p3.HOLE)                                      # lần sau: nhớ kiểu và cỡ
    assert win.panel.f.hole.kind == ph.CBORE and win.panel.f.hole.size == "M5" and win.panel.fit.currentData() == "medium"
    win.cancel_feature()
    assert len(win.part.items) == 3


def test_hole_theo_sketch(win):
    face = p3.link_plane((0, 0, 1), 10.0, win.body.planes)
    dots = tuple((("C", (x, 30.0), 1.0), False) for x in (20.0, 50.0, 80.0))
    win.part.put(p3.Sketch("3", "Sketch2", face, dots))
    win.rebuild()
    win.sel = [("sketch", "3")]
    win.start_feature(p3.HOLE)
    assert win.panel.source.currentData() == "3" and not win.panel.flow()
    win._preview()
    assert len(win.grips.dots) == 3
    win.finish_feature()
    assert win.body.volume == pytest.approx(60000 - 3 * 2.25 ** 2 * PI * 10, rel=1e-6) and not win.body.errors
    win.part.set((replace(win.part.items[0], curves=tuple((c, False) for c in sk.rectangle((0, 0), (100, 70)))), replace(win.part.items[1], depth=30.0),
                  *win.part.items[2:]))
    win.rebuild()
    assert win.body.volume == pytest.approx(210000 - 3 * 2.25 ** 2 * PI * 30, rel=1e-6)


def drilled(w, *spots):
    face = p3.link_plane((0, 0, 1), 10.0, w.body.planes)
    w.part.put(p3.Feature("3", "Hole1", p3.HOLE, plane=face, spots=spots, hole=ph.Hole(dia=6.0), end=p3.THROUGH))
    w.rebuild()


def test_linear_pattern_bang_chuot(win):
    drilled(win, (10.0, 10.0))
    win.start_feature(p3.LINEAR)
    win.finish_feature()
    assert win.mode == "feature" and "Chọn bước" in win.panel.error.text()
    assert win.panel.active == "seeds"
    assert win.feature_tree("3") and win.panel.f.seeds == ("3",)
    win.panel.rows[0][1].setValue(20)
    win.panel.rows[0][2].setValue(4)
    win._preview()
    assert len(win.grips.dots) == 3 and not win.panel.error.text()
    drag(win, middle(win), middle(win) + by(win, (5, 0, 0)))
    assert win.panel.rows[0][1].value() == 25
    click(win, px(win, win.grips.dots[1].at))                       # bỏ bản sao thứ 3
    win._preview()
    assert win.panel.f.skip == ((2, 0),)
    win.panel.side.setChecked(True)
    assert win.panel.f.ways == ("X", "Y") and win.panel.active == "way1"
    click(win, (100, 30, 10))                                       # hướng 2 = cạnh ngắn của tấm
    assert isinstance(win.panel.f.ways[1], p3.EdgeRef)
    win.panel.rows[1][1].setValue(30)
    win.finish_feature()
    assert not win.body.errors and win.body.volume == pytest.approx(60000 - 7 * 90 * PI, rel=1e-6)


def test_circular_mirror_va_chon_buoc_qua_mat(win):
    drilled(win, (50.0, 10.0), (50.0, 30.0))
    win.start_feature(p3.CIRCULAR)
    win.panel.set_active("way0")
    wall = px(win, (50, 33, 8.5))                                   # thành trong của lỗ giữa
    f = win.view.face_hit(wall)[0]
    assert win.view.view.rounds[f]
    click(win, wall)
    assert isinstance(win.panel.f.ways[0], p3.EdgeRef) and win.panel.active == "seeds"
    click(win, wall)
    assert win.panel.f.seeds == ("3",)                              # bấm mặt của lỗ = chọn bước khoan
    win.panel.count.setValue(4)
    win.finish_feature()
    assert not win.body.errors and win.body.volume == pytest.approx(60000 - 5 * 90 * PI, rel=1e-6)
    win.start_feature(p3.MIRROR)
    assert win.panel.active == "plane" and win._planes_shown() == set(p3.BASE)
    assert win.feature_tree("RIGHT") and win.panel.active == "seeds" and win._planes_shown() == {"RIGHT"}
    win.panel.whole.setChecked(True)
    win.finish_feature()
    assert win.body.box[0][0] == -100 and win.body.volume == pytest.approx(2 * (60000 - 5 * 90 * PI), rel=1e-6)
    win.edit_item(win.part.items[-1].id)
    assert win.panel.whole.isChecked()                              # sửa lại: vẫn là cả khối


def test_mat_tham_chieu(win):
    win.start_feature("refplane")
    click(win, (50, 30, 10))
    win._preview()
    drag(win, middle(win), middle(win) + by(win, (0, 0, 10)))
    assert win.panel.size.value() == 20
    win.finish_feature()
    plane = win.part.items[-1]
    assert isinstance(plane, p3.RefPlane) and win.body.refs[plane.id].d == 30
    win.start_feature("refplane")
    win.feature_tree(plane.id)
    assert win.panel.f.base.link == (plane.id, "plane")
    win.panel.mode.setCurrentIndex(win.panel.mode.findData("angle"))
    assert win.panel.active == "edge"
    click(win, (50, 0, 10))
    win.panel.angle.setValue(90)
    win.finish_feature()
    assert abs(win.body.refs[win.part.items[-1].id].n[1]) == pytest.approx(1)


def test_shell_fillet_chuoi_va_menu(win):
    win.start_feature(p3.FILLET)
    for x, y in ((0, 0), (100, 0), (100, 60)):
        click(win, (x, y, 5))
    win.panel.size.setValue(5)
    win.finish_feature()
    win.start_feature(p3.CHAMFER)
    click(win, (50, 0, 10))
    assert len(win.panel.f.edges) == 7                              # cạnh trên nối tiếp tuyến qua 3 góc bo
    assert win.feature_menu() == ["ok", "cancel"]
    win.panel.mode.setCurrentIndex(1)
    win.panel.size2.setValue(2)
    win._preview()
    assert win.feature_menu()[-1] == "feature_flip"
    was = win.panel.flip.isChecked()
    win.acts["feature_flip"].trigger()
    assert win.panel.flip.isChecked() != was
    win.finish_feature()
    assert not win.body.errors
    win.undo()
    win.start_feature(p3.SHELL)
    click(win, (50, 30, 10))
    assert win.feature_marks()[0] == win._draft_faces() and len(win._draft_faces()) == 1
    win.finish_feature()
    out, inn = 6000 - 3 * (25 - 25 * PI / 4), 96 * 56 - 3 * (9 - 9 * PI / 4)
    assert win.body.volume == pytest.approx(out * 10 - inn * 8, rel=1e-6)


def test_xem_truoc_du_nhanh_khi_keo(win):
    import time
    win.edit_item("2")
    for v in (11, 12, 13):
        t = time.perf_counter()
        win._live(lambda v=v: win.panel.depth.setValue(v))
        cost = time.perf_counter() - t
    assert cost < 0.25 and win.grips.arrows[0].value == 13          # máy dùng chung: chỉ chặn mức chậm hẳn


def test_moi_bang_mo_duoc_bang_tieng_trung(win):
    i18n.set_lang("zh")
    try:
        for x in ("hole", "fillet", "chamfer", "pattern_l", "pattern_c", "mirror3d", "shell", "draft", "refplane"):
            win.acts[x].trigger()
            assert win.mode == "feature", x
            win._preview()
            if QtWidgets.QApplication.platformName() != "offscreen":        # font của offscreen rộng hơn font thật
                assert win.panel.minimumSizeHint().width() <= 268, x    # cột trái hẹp nhất (có thanh cuộn) vẫn đủ chỗ
            for w in win.panel.findChildren(QtWidgets.QLabel):
                assert not any(c in "ăâđêôơưĂÂĐÊÔƠƯạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ" for c in w.text()), (x, w.text())
            win.cancel_feature()
    finally:
        i18n.set_lang("vi")
