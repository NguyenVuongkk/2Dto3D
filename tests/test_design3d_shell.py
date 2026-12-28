"""Khung cửa sổ Thiết kế 3D: vòng chuột phải, thanh nổi, phím tắt, menu, cây lệnh, mặt cắt, đo, bản phòng hờ. Giả lập sự kiện chuột thật."""
import math
import os
import time

import numpy as np
import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6 import QtCore, QtGui

from jig2d3d.core import part3d as p3
from jig2d3d.core import sketch_geo as sk
from jig2d3d.ui import design3d_files as files
from jig2d3d.ui import design3d_gesture as gs
from jig2d3d.ui.design3d_panels import number

Q, E = QtCore.Qt, QtCore.QEvent
P = QtCore.QPointF


def pump():
    for _ in range(3):
        QtWidgets.QApplication.processEvents()


@pytest.fixture
def win(tmp_path):
    from jig2d3d.ui.design3d_window import DesignWindow
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    files.set_draft_dir(str(tmp_path / "tam"))
    w = DesignWindow()
    w.setAttribute(Q.WA_DontShowOnScreen, True)
    w.resize(1360, 850)
    w.show()
    pump()
    yield w
    assert w.view.fault is None and "plane_names" in w.view.overlay.layers       # không có lỗi ngầm trong chuột / phím / lớp vẽ đè
    w.mode = "idle"
    w.part._saved = w.part.items
    w.close()
    w.deleteLater()
    files.set_draft_dir(None)


def send(w, kind, pos, button=Q.LeftButton, held=Q.NoButton, mods=Q.NoModifier):
    c = w.view.canvas
    QtWidgets.QApplication.sendEvent(c, QtGui.QMouseEvent(kind, pos, c.mapToGlobal(pos), button, held, mods))


def px(w, point):
    return P(*w.view.to_px(point)[0])


def move(w, at):
    send(w, E.MouseMove, at, Q.NoButton)


def click(w, at, mods=Q.NoModifier, kind=E.MouseButtonPress):
    at = at if isinstance(at, P) else px(w, at)
    move(w, at)
    send(w, kind, at, held=Q.LeftButton, mods=mods)
    send(w, E.MouseButtonRelease, at, mods=mods)
    pump()


def right_drag(w, *steps, at=P(500, 400), release=True):
    """Giữ chuột phải ở `at` rồi đi qua các độ lệch (dx, dy)."""
    send(w, E.MouseButtonPress, at, Q.RightButton, Q.RightButton)
    end = at
    for d in steps:
        end = at + P(*d)
        send(w, E.MouseMove, end, Q.NoButton, Q.RightButton)
    if release:
        send(w, E.MouseButtonRelease, end, Q.RightButton)
        pump()


def key(w, k, text="", mods=Q.NoModifier):
    QtWidgets.QApplication.sendEvent(w.view.canvas, QtGui.QKeyEvent(E.KeyPress, k, mods, text))
    pump()


def solid(w, t=10, name="Extrude1", plane=None, rect=((0, 0), (100, 60)), cut=False):
    """Thêm 1 bước đùn từ sketch chữ nhật."""
    s = p3.Sketch(w.part.new_id(), w.part.new_name("Sketch"), plane or p3.Plane(p3.BASE["TOP"]), tuple((c, False) for c in sk.rectangle(*rect)))
    w.part.put(s)
    f = p3.Feature(w.part.new_id(), name, p3.EXTRUDE, cut, s.id, depth=t)
    w.part.put(f)
    w.rebuild(fit=True)
    assert not w.body.errors
    return s, f


def words(bar) -> list:
    """Chữ của các nút đang hiện trên thanh nổi."""
    return [b.text() for b in bar.findChildren(QtWidgets.QToolButton) if not b.isHidden() and b.text()]


# ------------------------------------------------------------------ vòng chuột phải
def test_chia_huong():
    assert [gs.sector(*d, 4) for d in ((0, -9), (9, 0), (0, 9), (-9, 0))] == [0, 1, 2, 3]
    assert [gs.sector(*d, 8) for d in ((0, -9), (9, -9), (9, 0), (9, 9), (0, 9), (-9, 9), (-9, 0), (-9, -9))] == list(range(8))
    assert gs.sector(-1, -9, 4) == 0


def test_vong_chuot_phai_khi_ve_sketch(win):
    win.sel = [("plane", "TOP")]
    win.start_sketch()
    for d, tool in (((0, -80), "dim"), ((80, 0), "circle"), ((0, 80), "rect"), ((-80, 0), "line")):
        right_drag(win, (d[0] * 0.1, d[1] * 0.1), (d[0] * 0.5, d[1] * 0.5), d)
        assert win.tool == tool and "gesture" not in win.view.overlay.layers


def test_vong_hien_ra_huy_va_vay_nhanh(win, monkeypatch):
    win.sel = [("plane", "TOP")]
    win.start_sketch()
    now = [100.0]
    monkeypatch.setattr(gs.time, "monotonic", lambda: now[0])
    right_drag(win, (3, 2), release=False)
    assert not win.ring.shown                               # rung tay chưa phải kéo
    send(win, E.MouseMove, P(540, 400), Q.NoButton, Q.RightButton)
    assert win.ring.shown and win.ring.hot == 1 and "gesture" in win.view.overlay.layers
    now[0] += 1                                             # dừng lại xem rồi đưa về tâm: thôi
    send(win, E.MouseMove, P(502, 400), Q.NoButton, Q.RightButton)
    assert win.ring.hot is None
    send(win, E.MouseButtonRelease, P(502, 400), Q.RightButton)
    pump()
    assert win.tool == "line" and "gesture" not in win.view.overlay.layers
    right_drag(win, (0, 40), release=False)                 # chậm mà chưa chạm vòng rồi thả: thôi
    now[0] += 1
    send(win, E.MouseButtonRelease, P(500, 440), Q.RightButton)
    pump()
    assert win.tool == "line"
    right_drag(win, (0, 40))                                # vẩy nhanh
    assert win.tool == "rect"
    right_drag(win, (40, 0), release=False)
    key(win, Q.Key_Escape)                                  # Esc khi đang giữ chuột phải
    send(win, E.MouseMove, P(600, 400), Q.NoButton, Q.RightButton)
    send(win, E.MouseButtonRelease, P(600, 400), Q.RightButton)
    pump()
    assert win.tool == "rect"


def test_vong_khi_xem_khoi_va_tuy_chinh(win):
    solid(win)
    win.sel = [("face", win.view.face_at(px(win, (50, 30, 10))))]
    right_drag(win, (0, 90))
    assert win.mode == "sketch" and win.sketch.plane.n == (0, 0, 1)
    win.cancel_sketch()
    dlg = gs.GestureDialog(win, win.ring.conf)
    dlg.count.button(8).setChecked(True)
    c = dlg.rows[2][1]                                      # hướng phải
    c.setCurrentIndex(c.findData("v_top"))
    c.activated.emit(c.currentIndex())
    assert dlg.ring.acts[2] is win.acts["v_top"] and len(dlg.ring.acts) == 8
    conf = dlg.result_conf()
    dlg.deleteLater()
    gs.store(win.settings, conf)
    win.ring.conf = gs.load(win.settings)
    assert win.ring.conf["n"] == 8 and win.ring.conf["idle"][2] == "v_top"
    right_drag(win, (90, 0))
    assert win.view.looks_at(p3.Frame((0, 0, 1), 0)) == 1
    win.settings.setValue("design_gesture", "{hỏng")
    assert gs.load(win.settings)["n"] == 4


def test_vong_mac_dinh_deu_la_lenh_co_that(win):
    for name, keys in gs.DEFAULTS.items():
        assert not [k for k in keys if k not in win.acts], name


def test_bam_chuot_phai_khong_keo_thi_mo_menu(win, monkeypatch):
    s, f = solid(win)
    got = []
    monkeypatch.setattr(win, "_open_menu", lambda m, at: got.append([a.text() for a in m.actions() if a.text()]))
    at = px(win, (50, 30, 10))
    right_drag(win, (1, 1), at=at)
    assert {"Sửa Sketch1", "Sửa Extrude1", "Extrude Cut", "Nhìn thẳng"} <= set(got[-1]) and win.sel[0][0] == "face"
    right_drag(win, (1, 1), at=P(15, 700))
    assert "Mass Properties" in got[-1] and "Sửa Sketch1" not in got[-1]
    win.tree_menu(("item", f.id), QtCore.QPoint())
    assert {"Đổi tên", "Xoá", "Tạm tắt / bật lại", "Lùi về trước bước này", "Tới cuối"} <= set(got[-1])


# ------------------------------------------------------------------ thanh nổi
def test_thanh_noi_tren_mat_co_nut_sua_sketch(win):
    s1, f1 = solid(win)
    top = p3.link_plane((0, 0, 1), 10, win.body.planes)
    s2, f2 = solid(win, 5, "Pad", top, ((20, 20), (40, 40)))
    at = px(win, (80, 30, 10))
    click(win, at)
    bar = win.context_bar
    assert not bar.isHidden() and not bar.geometry().contains(at.toPoint())
    assert words(bar)[:3] == ["Sửa Sketch2", "Sửa Sketch1", "Sửa Extrude1"]       # sketch nằm trên mặt đó đứng đầu
    next(b for b in bar.findChildren(QtWidgets.QToolButton) if b.text() == "Sửa Sketch2").click()
    pump()
    assert win.mode == "sketch" and win.sketch.id == s2.id and bar.isHidden()
    win.cancel_sketch()
    win.view.turn("ISO")
    click(win, (50, 0, 5))                                  # mặt bên: chỉ có bước tạo ra nó
    assert words(bar)[:2] == ["Sửa Sketch1", "Sửa Extrude1"]
    click(win, (100, 0, 5))                                 # cạnh đứng: Fillet / Chamfer
    assert win.sel[0][0] == "edge" and not words(bar) and not bar.isHidden()


def test_thanh_noi_mat_goc_va_mo_dan(win):
    s = p3.Sketch("1", "Sketch1", p3.Plane(p3.BASE["FRONT"]), ((("C", (0.0, 0.0), 5.0), False),))
    win.part.put(s)
    win.rebuild(fit=True)
    at = px(win, (-40, 0, 40))
    click(win, at)
    assert win.sel == [("plane", "FRONT")] and words(win.context_bar) == ["Sửa Sketch1", "Vẽ sketch mới"]
    r = win.context_bar.geometry()
    move(win, P(r.right() + 30, r.center().y()))
    assert win.context_bar.fx.opacity() == 1
    move(win, P(r.right() + 130, r.center().y()))
    assert 0 < win.context_bar.fx.opacity() < 0.8
    move(win, P(r.right() + 230, r.center().y()))
    assert win.context_bar.isHidden()
    click(win, at)
    key(win, Q.Key_Escape)
    assert win.context_bar.isHidden() and win.sel
    key(win, Q.Key_Escape)
    assert not win.sel


@pytest.mark.parametrize("at", [(4, 4), (1040, 4), (1040, 700), (4, 700)])
def test_thanh_noi_khong_tran_khung(win, at):
    solid(win)
    c = win.view.canvas.rect()
    win.show_context(P(*at), ("step", win.part.items[-1].id))
    assert c.contains(win.context_bar.geometry()) and not win.context_bar.geometry().contains(*at)
    win.toggle_key_bar("views", P(*at))
    assert c.contains(win.key_bar.geometry())


def test_bam_dup_sua_buoc_va_sketch(win):
    s, f = solid(win)
    click(win, (50, 30, 10))
    click(win, (50, 30, 10), kind=E.MouseButtonDblClick)
    assert win.mode == "feature" and win.draft.id == f.id
    win.cancel_feature()
    free = p3.Sketch(win.part.new_id(), "Sketch9", p3.Plane((0, 0, 1), 10), ((("C", (50.0, 30.0), 12.0), False),))
    win.part.put(free)
    win.rebuild()
    at = (62, 30, 10)                                       # nét sketch nằm trên mặt khối: bấm trúng sketch, không phải mặt
    click(win, at)
    assert win.sel == [("sketch", free.id)]
    click(win, at, kind=E.MouseButtonDblClick)
    assert win.mode == "sketch" and win.sketch.id == free.id


# ------------------------------------------------------------------ phím
def test_phim_s_phim_cach_lap_lai(win):
    solid(win)
    key(win, Q.Key_S, "s")
    assert not win.key_bar.isHidden() and win.key_bar.kind == "keys"
    key(win, Q.Key_S, "s")
    assert win.key_bar.isHidden()
    key(win, Q.Key_Space, " ")
    b = next(b for b in win.key_bar.findChildren(QtWidgets.QToolButton) if b.text() == "Top (trên)" and not b.isHidden())
    b.click()
    pump()
    assert win.key_bar.isHidden() and win.view.looks_at(p3.Frame((0, 0, 1), 0)) == 1
    win.sel = [("edge", 0)]
    win.acts["fillet"].trigger()
    assert win.mode == "feature"
    win.cancel_feature()
    m = win.build_menu()
    assert m.actions()[0].text() == "Lặp lại Fillet"
    m.deleteLater()
    key(win, Q.Key_Return)
    assert win.mode == "feature" and win.draft.kind == p3.FILLET
    win.cancel_feature()


def test_huong_nhin(win):
    solid(win)
    v = win.view
    for k, n in (("v_front", (0, -1, 0)), ("v_back", (0, 1, 0)), ("v_left", (-1, 0, 0)), ("v_right", (1, 0, 0)), ("v_bottom", (0, 0, -1)), ("v_top", (0, 0, 1))):
        win.acts[k].trigger()
        pos, at, *_ = v.camera()
        assert np.allclose((pos - at) / np.linalg.norm(pos - at), n)
        q = v.to_px([(0, 0, 0), (100, 60, 10)])             # vừa trong khung
        assert (q > 0).all() and (q < (v.canvas.width(), v.canvas.height())).all()
    win.acts["view_prev"].trigger()
    pos, at, *_ = v.camera()
    assert (pos - at)[2] < 0
    f = v.face_at(px(win, (50, 30, 0)))
    v.turn("FRONT")
    win.sel = [("face", f)]
    win.acts["normal"].trigger()
    frame = p3.Frame((0, 0, -1), 0)
    assert v.looks_at(frame) == 1
    win.acts["normal"].trigger()                            # lần 2: lật ra sau
    assert v.looks_at(frame) == -1
    win.acts["normal"].trigger()
    assert v.looks_at(frame) == 1
    scale = v.camera()[3]
    key(win, Q.Key_Z, "z")
    assert v.camera()[3] > scale
    key(win, Q.Key_Z, "Z", Q.ShiftModifier)
    assert v.camera()[3] == pytest.approx(scale)
    win.acts["zoom_area"].trigger()
    a, b = P(300, 300), P(400, 360)
    under = v.on_plane(P(350, 330), frame)
    send(win, E.MouseButtonPress, a, held=Q.LeftButton)
    send(win, E.MouseMove, b, Q.NoButton, held=Q.LeftButton)
    send(win, E.MouseButtonRelease, b)
    assert not v.zooming and v.camera()[3] < scale / 5
    mid = v.on_plane(P(v.canvas.width() / 2, v.canvas.height() / 2), frame)
    assert mid == pytest.approx(under, abs=0.2)


def test_mo_sketch_lan_2_khong_bi_lat(win):
    """Đang nhìn thẳng sẵn mà mở sketch thì không được lật ra mặt sau."""
    win.sel = [("plane", "TOP")]
    win.start_sketch()
    win.cancel_sketch()
    win.sel = [("plane", "TOP")]
    win.start_sketch()
    assert win.view.looks_at(win.frame) == 1


def test_quay_hinh_co_chuyen_dong(win, monkeypatch):
    solid(win)
    v = win.view
    monkeypatch.setattr(type(win), "testAttribute", lambda *_: False)
    monkeypatch.setattr(QtGui.QGuiApplication, "platformName", staticmethod(lambda: "windows"))
    v.turn("TOP")
    assert v._fly is not None and v.looks_at(p3.Frame((0, 0, 1), 0)) == 1       # hỏi tới camera thì tới đích ngay
    v.turn("FRONT")
    end = time.monotonic() + 3
    while v._fly is not None and time.monotonic() < end:
        QtWidgets.QApplication.processEvents()
    assert v._fly is None and v.looks_at(p3.Frame((0, -1, 0), 0)) == 1


# ------------------------------------------------------------------ ô nhập số
def test_phep_tinh():
    assert number("100/2+5") == 55 and number(" 12,5 mm") == 12.5 and number("-(3+1)*2") == -8 and number("45°") == 45
    assert [number(x) for x in ("", "abc", "1/0", "__import__('os')", "2**9**9", "1 2")] == [None] * 6


def test_o_nhap_so(win):
    got = []
    n = win.popup_number(P(300, 300), 20, "mm", got.append, lambda: got.append("bỏ"), "Dài")
    assert n.edit.text() == "20" and not n.isHidden()
    ev = lambda k, m=Q.NoModifier: QtWidgets.QApplication.sendEvent(n.edit, QtGui.QKeyEvent(E.KeyPress, k, m))  # noqa: E731
    ev(Q.Key_Up)
    ev(Q.Key_Up, Q.ShiftModifier)
    assert n.edit.text() == "31"
    n.edit.setText("abc")
    ev(Q.Key_Return)
    assert n.open and not got                               # gõ sai thì ô vẫn mở
    n.edit.setText("100/2+5")
    ev(Q.Key_Return)
    assert got == [55] and not n.open
    win.popup_number(P(300, 300), 1, "mm", got.append, lambda: got.append("bỏ"))
    win.close_number()
    assert got == [55, "bỏ"]
    win.popup_number(P(300, 300), 7, "mm", got.append)
    click(win, P(600, 500))                                 # bấm ra ngoài: nhận
    assert got[-1] == 7


# ------------------------------------------------------------------ cây lệnh
def test_cay_doi_ten_sang_buoc_xoa_nhieu(win):
    s1, f1 = solid(win)
    top = p3.link_plane((0, 0, 1), 10, win.body.planes)
    s2, f2 = solid(win, 5, "Pad", top, ((20, 20), (40, 40)))
    t = win.tree
    row = t.rows["item", f2.id]
    row.setText(0, "Gờ chặn")                               # như gõ xong ở ô đổi tên
    pump()
    assert win.part.get(f2.id).name == "Gờ chặn"
    move(win, px(win, (80, 30, 10)))                        # rê trên hình: cây sáng đúng bước
    from jig2d3d.ui.design3d_tree import MARK
    assert t.rows["item", f1.id].data(0, MARK) and not t.rows["item", f2.id].data(0, MARK)
    t.hovered.emit(("item", f2.id))                         # rê trên cây: các mặt của bước đó sáng trên hình
    assert win.hover == ("step", f2.id) and len(win.faces_of(f2.id)) == 5 and len(win.faces_of(f1.id)) == 6
    t.hovered.emit(None)
    win.sel = [("step", f2.id), ("sketch", s2.id)]
    win._selected()
    assert t.rows["item", f2.id].isSelected()
    key(win, Q.Key_Delete)
    assert [x.id for x in win.part.items] == [s1.id, f1.id]
    win.undo()                                              # xoá nhiều là 1 bước hoàn tác
    assert len(win.part.items) == 4


def test_vach_lui_va_doi_thu_tu(win):
    s1, f1 = solid(win)
    top = p3.link_plane((0, 0, 1), 10, win.body.planes)
    s2, f2 = solid(win, 5, "Pad", top, ((20, 20), (40, 40)))
    s3, f3 = solid(win, 5, "Pad2", top, ((60, 20), (80, 40)))
    full = win.body.volume
    win._tree_drop(("roll", ""), f2.id)                     # kéo vạch lên trước Pad (và sketch của nó)
    assert win.part.roll == 2 and win.body.volume == pytest.approx(60000) and win.acts["roll_end"].isEnabled()
    win.acts["roll_end"].trigger()
    assert win.part.roll is None and win.body.volume == pytest.approx(full)
    win._tree_drop(("item", f3.id), f2.id)                  # Pad2 lên trước Pad, sketch đi cùng
    assert [x.id for x in win.part.items] == [s1.id, f1.id, s3.id, f3.id, s2.id, f2.id] and not win.body.errors
    before = win.part.items
    win._tree_drop(("item", f1.id), None)                   # khối gốc xuống cuối: các bước kia cần nó
    assert win.part.items == before and "Không dời" in win.msg.text()
    win.sel = [("step", f2.id)]
    win.acts["roll_before"].trigger()
    assert win.part.roll == 5                               # sketch của bước vẫn còn để sửa
    win.edit_item(f2.id)                                    # sửa bước nằm sau vạch: vạch tự xuống
    assert win.mode == "feature" and win.part.roll is None
    win.cancel_feature()


def test_keo_tha_trong_cay(win):
    s1, f1 = solid(win)
    top = p3.link_plane((0, 0, 1), 10, win.body.planes)
    s2, f2 = solid(win, 5, "Pad", top, ((20, 20), (40, 40)))
    t = win.tree
    bar = next(t.topLevelItem(0).child(k) for k in range(t.topLevelItem(0).childCount()) if t.topLevelItem(0).child(k).data(0, Q.UserRole)[0] == "roll")

    def drop(it, on, low):
        """Thả dòng `it` vào nửa trên / nửa dưới của dòng `on`."""
        t.setCurrentItem(it)
        assert it in t.selectedItems() and it.flags() & Q.ItemIsDragEnabled
        r = t.visualItemRect(on)
        at = P(r.center().x(), r.bottom() - 1 if low else r.top() + 1)
        t.dropEvent(QtGui.QDropEvent(at, Q.MoveAction, QtCore.QMimeData(), Q.LeftButton, Q.NoModifier))
        pump()
    drop(bar, t.rows["item", f2.id], False)
    assert win.part.roll == 2
    win.roll_to(None)
    drop(t.rows["item", s2.id], t.rows["item", f1.id], False)    # sketch dùng mặt của Extrude1: không lên trước được
    assert [x.id for x in win.part.items] == [s1.id, f1.id, s2.id, f2.id] and "Không dời" in win.msg.text()
    assert t.target(QtCore.QPoint(20, 700)) is None and t.target(t.visualItemRect(t.topLevelItem(0)).center()) is False


def test_cay_noi_luc_nhap_thong_so(win):
    s, f = solid(win)
    win.sel = []
    win.acts["mirror3d"].trigger()
    assert win.mode == "feature" and not win.fly_tree.isHidden() and win.fly_rows.isHidden()
    win.fly_button.click()
    assert not win.fly_rows.isHidden() and ("item", f.id) in win.fly_rows.rows
    before = win.draft.seeds
    win.fly_rows.picked.emit(("item", f.id), False)         # bấm bước trên cây để chọn / bỏ bước cần lặp
    assert win.draft.seeds != before
    win.cancel_feature()
    assert win.fly_tree.isHidden()


def test_tam_tat_an_hien(win):
    s, f = solid(win)
    win.sel = [("step", f.id)]
    win.acts["suppress"].trigger()
    assert win.body.shape is None
    win.sel = [("step", f.id)]
    win.acts["suppress"].trigger()
    assert win.body.shape is not None and not win._planes_shown()
    win.acts["show_planes"].trigger()
    assert win._planes_shown() == set(p3.BASE) and win.acts["show_planes"].isChecked()
    win.sel = [("plane", "TOP")]
    win.acts["hide"].trigger()
    assert win._planes_shown() == {"FRONT", "RIGHT"}


def test_mat_tham_chieu_bam_duoc(win):
    ref = p3.RefPlane(win.part.new_id(), "Mặt phẳng 1", p3.Plane(p3.BASE["TOP"]), "offset", dist=40.0)
    win.part.put(ref)
    win.planes_on = set()
    win.rebuild(fit=True)
    assert win._planes_shown() == {ref.id}
    click(win, (10, 10, 40))
    assert win.sel == [("plane", ref.id)] and "Sửa Mặt phẳng 1" in words(win.context_bar)
    win.acts["sketch"].trigger()
    assert win.mode == "sketch" and win.frame.d == pytest.approx(40) and win.sketch.plane.link[0] == ref.id


# ------------------------------------------------------------------ mặt cắt, kiểu hiển thị, đo, khối lượng
def test_mat_cat_va_chon_mat(win):
    solid(win)
    win.acts["section_x"].trigger()
    assert win.view.clip is not None and not win.strip.isHidden() and win.section.cap is not None
    win.section.move_to(50)
    keep, gone = ((20, 30, 10), (80, 30, 10)) if win.section.keep_low else ((80, 30, 10), (20, 30, 10))
    assert win.view.face_at(px(win, keep)) is not None
    hit = win.view.face_hit(px(win, gone))
    assert hit is None or win.view.clip[0] @ hit[1] >= win.view.clip[1] - 1e-6    # không chọn trúng phần đã bị cắt
    top = p3.link_plane((0, 0, 1), 10, win.body.planes)
    solid(win, 5, "Pad", top, ((20, 20), (80, 40)))         # dựng lại khối: mặt cắt gắn vào khối mới
    assert win.view.body_actors[0].GetMapper().GetClippingPlanes().GetNumberOfItems() == 1
    win.acts["section_x"].trigger()
    assert win.view.clip is None and win.strip.isHidden()


@pytest.mark.parametrize("style", ["shaded", "hlr", "hlv", "wire", "edges"])
def test_kieu_hien_thi(win, style):
    solid(win)
    win.acts["s_" + style].trigger()
    names = win.view._names
    assert ("body" in names) == (style != "wire") and ("edges" in names) == (style != "shaded")
    assert ("edges_hid" in names) == (style == "hlv") and ("outline" in names) == (style in ("hlr", "hlv", "wire"))
    click(win, (50, 30, 10))
    assert win.sel[0][0] == "face"
    assert win.settings.value("design_style") == style and win.acts["s_" + style].isChecked()


def test_so_do_goc_duoi_va_khoi_luong(win):
    from jig2d3d.ui.design3d_look import MassDialog
    solid(win)
    click(win, (50, 0, 10))
    assert win.where.text() == "Cạnh dài 100 mm"
    a, b = (win.view.face_at(px(win, p)) for p in ((50, 30, 10), (50, 0, 5)))
    win.sel = [("face", a), ("face", b)]
    win._report()
    assert "90" in win.where.text()
    low = next(k for k, p in enumerate(win.view.view.planes) if p[0][2] < -0.9)
    win.sel = [("face", a), ("face", low)]
    win._report()
    assert "10 mm" in win.where.text()
    d = MassDialog(win, win.body)
    d.pick.setCurrentIndex(d.pick.findData("Nhôm"))
    assert d.mass == pytest.approx(60 * 2.7, rel=0.02) and np.allclose(d.centre, (50, 30, 5)) and d.area == pytest.approx(15200)
    assert "100 × 60 × 10 mm" in d.plain
    d.deleteLater()


def test_do_mat(win):
    solid(win)
    win.acts["measure"].trigger()
    assert win.ruler.on and not win.strip.isHidden()
    sel = list(win.sel)
    click(win, (50, 30, 10))
    assert win.sel == sel                                   # đang đo: bấm là để đo, không đổi thứ đang chọn
    key(win, Q.Key_Escape)
    key(win, Q.Key_Escape)
    assert not win.ruler.on and win.strip.isHidden()


# ------------------------------------------------------------------ thanh lệnh, góc xác nhận
def test_the_lenh_va_goc_xac_nhan(win, monkeypatch):
    assert win.corner.isHidden() and win.ribbon.tabs.currentIndex() == 0
    win.sel = [("plane", "TOP")]
    win.acts["sketch"].trigger()
    assert win.ribbon.tabs.currentIndex() == 1 and not win.corner.isHidden() and win.acts["sketch"].text() == "Thoát sketch"
    win.set_curves([(c, False) for c in sk.rectangle((0, 0), (10, 10))])
    B = QtWidgets.QMessageBox
    monkeypatch.setattr(B, "question", lambda *a, **k: B.No)
    win.corner.no.click()
    assert win.mode == "sketch"                             # có sửa thì hỏi lại trước khi bỏ
    win.corner.ok.click()
    assert win.mode == "idle" and win.ribbon.tabs.currentIndex() == 0 and win.corner.isHidden()
    assert len(win.part.items) == 1


# ------------------------------------------------------------------ file
def test_ban_phong_ho(win, tmp_path):
    solid(win)
    win.save_draft()
    folder = tmp_path / "tam"
    assert [f.suffix for f in folder.iterdir() if f.suffix == ".jpart"] == [".jpart"]
    assert win.part.path is None and win.part.dirty          # bản phòng hờ không tính là đã lưu
    assert not files.orphans()                               # cửa sổ đang mở: chưa phải bản bỏ lại
    items = win.part.items
    win.drafts.lock.unlock()                                 # như chương trình đã chết
    (stem, path, when), = files.orphans()
    win.drafts.stem = ""
    win.part = p3.Part()
    win.restore(stem, str(tmp_path / "goc.jpart"))
    assert win.part.items == items and win.part.dirty and win.part.path.endswith("goc.jpart")
    assert not os.path.exists(stem + ".jpart") and win.drafts.stem
    assert win.save() and not win.part.dirty
    assert not list(folder.glob("*.jpart"))                  # đã lưu: bỏ bản phòng hờ
    assert win.recent() == [os.path.abspath(str(tmp_path / "goc.jpart"))]


def test_sketch_dang_ve_cung_duoc_giu(win, tmp_path):
    win.sel = [("plane", "TOP")]
    win.start_sketch()
    win.set_curves([(c, False) for c in sk.rectangle((0, 0), (10, 10))])
    win.save_draft()
    fn, = (tmp_path / "tam").glob("*.jpart")
    assert len(p3.Part.load(str(fn)).items[0].curves) == 4 and win.mode == "sketch"


def test_khong_dung_thu_muc_that_khi_test():
    files.set_draft_dir(None)
    assert files.draft_dir() == ""


def test_cac_phan_khong_trung_ten_ham():
    """Cửa sổ ghép từ nhiều phần: 2 phần đặt trùng tên hàm thì phần sau bị che mất mà không báo gì."""
    from jig2d3d.ui.design3d_window import DesignWindow
    seen, twice = {}, []
    for c in DesignWindow.__mro__:
        if c.__module__.startswith("jig2d3d.ui.design3d"):
            for name, v in vars(c).items():
                if callable(v) and not name.startswith("__"):
                    twice += [f"{name}: {seen[name]}, {c.__name__}"] if name in seen else []
                    seen.setdefault(name, c.__name__)
    assert not twice


# ------------------------------------------------------------------ tốc độ
def test_re_chuot_nhanh(win):
    plate = tuple((c, False) for c in sk.rectangle((0, 0), (200, 120)))
    holes = tuple((("C", (10.0 + 12 * i, 10.0 + 12 * j), 3.0), False) for i in range(15) for j in range(9))
    win.part.put(p3.Sketch("1", "Sketch1", p3.Plane(p3.BASE["TOP"]), (*plate, *holes)))
    win.part.put(p3.Feature("2", "Extrude1", p3.EXTRUDE, sketch="1"))
    win.rebuild(fit=True)
    assert len(win.view.view.planes) == 141
    win.tree.hovered.emit(("item", "2"))                    # khối nhiều mặt: dò dần lúc rảnh, không làm khựng
    assert len(win.faces_of("2")) < 141 and win._maker_timer.isActive()
    end = time.monotonic() + 10
    while win._maker_timer.isActive() and time.monotonic() < end:
        QtWidgets.QApplication.processEvents()
    assert len(win.faces_of("2")) == 141
    win.tree.hovered.emit(None)
    pts = [P(200 + 6 * k, 250 + 3 * k) for k in range(60)]
    for p in pts:                                           # lượt đầu còn phải nhớ bước tạo ra từng mặt
        win._under(p)
    t = time.perf_counter()
    for p in pts:
        win._under(p)
    each = (time.perf_counter() - t) / len(pts) * 1000
    assert each < 25, f"{each:.1f} ms"                      # máy bận vẫn phải dưới mức này; bình thường ~5 ms
    assert not math.isnan(each)
