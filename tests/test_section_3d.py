"""Mặt cắt X / Y / Z của khung xem trước bộ lắp ghép."""
import numpy as np
import pytest
from test_click_3d import _at, _mouse, ui  # noqa: F401

from jig2d3d.ui.nav3d import set_view
from jig2d3d.ui.section_tool import cut_faces, welded


def _area(cut):
    v, f, _ = cut
    a, b, c = (v[f[:, k]] for k in range(3))
    return np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2


@pytest.mark.parametrize("split", (False, True))        # True: mỗi tam giác có đỉnh riêng, như khối đọc từ STEP
def test_cut_faces_leaves_holes_open(split):
    import pyvista as pv
    from manifold3d import Manifold
    m = (Manifold.cube((40, 30, 10)) - Manifold.cylinder(20, 5, 5, 64).translate((20, 15, -5))).to_mesh()
    v, t = np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts)
    if split:
        v, t = v[t].reshape(-1, 3), np.arange(3 * len(t)).reshape(-1, 3)
    vt = welded(pv.PolyData(v, np.column_stack([np.full(len(t), 3), t]).ravel()))
    assert _area(cut_faces(*vt, 0, 20.0003)) == pytest.approx(200, abs=0.1)          # qua tâm lỗ: 2 mảng 10 x 10
    assert _area(cut_faces(*vt, 1, 2.0)) == pytest.approx(400, abs=0.1)              # không chạm lỗ
    assert _area(cut_faces(*vt, 2, 5.0)) == pytest.approx(1200 - np.pi * 25, abs=0.3)
    assert cut_faces(*vt, 2, 10.5) is None


def test_buttons_cut_move_and_restore(ui):  # noqa: F811
    asm, view, ed = ui
    s = view.section
    x, y, z = s.actions
    assert s.row.isHidden() and s.cap is None
    x.trigger()
    assert not s.row.isHidden() and s.at == pytest.approx(100) and s.spin.value() == pytest.approx(100)
    assert all(a.GetMapper().GetClippingPlanes().GetNumberOfItems() == 1 for a in (*view.actors, *view.edges))
    assert s.cap.GetBounds()[0] == pytest.approx(100, abs=0.01)
    s.spin.setValue(35)                                 # A_BASE, B_Z5 thứ nhất, C_Z4
    assert len(set(s._cap_part)) == 3
    first = next(i for i in set(s._cap_part) if asm.parts[i].x0 == 20 and asm.parts[i].y0 == 20)
    asm.parts[first].shown = False
    view.restyle()
    assert first not in s._cap_part                     # linh kiện ẩn thì không tô
    z.trigger()                                         # đổi trục: nút X tự nhả
    assert not x.isChecked() and s.axis == 2
    view.sl.setValue(100)                               # tách xa: khoảng cắt dài ra theo bộ
    assert s.spin.maximum() > 20
    z.trigger()
    assert s.axis is None and s.row.isHidden() and s.cap is None
    assert all(a.GetMapper().GetClippingPlanes() is None or a.GetMapper().GetClippingPlanes().GetNumberOfItems() == 0
               for a in view.actors)
    x.trigger()
    assert s.at == pytest.approx(35)                    # bật lại: nhớ vị trí đã chỉnh


def test_cut_opens_towards_viewer_and_flips(ui):  # noqa: F811
    _, view, _ = ui
    s = view.section
    for key, k, low in (("FRONT", 1, False), ("BACK", 1, True), ("TOP", 2, True), ("BOTTOM", 2, False)):
        set_view(view.plotter, key)
        s.actions[k].trigger()
        assert s.keep_low is low, key
        s.btn_flip.click()
        assert s.keep_low is not low and s._plane.GetNormal()[k] == (1.0 if s.keep_low is False else -1.0)
        s.actions[k].trigger()


def test_click_on_cut_face_selects_part_and_is_not_measured(ui):  # noqa: F811
    asm, view, _ = ui
    s = view.section
    set_view(view.plotter, "FRONT")
    s.actions[1].trigger()
    s.spin.setValue(35)
    at = _at(view, 75, 35, 12.5)                        # giữa tiết diện của B_Z5 thứ 2
    _mouse(view, at)
    assert view.selected is asm.parts[2]
    view.faces.action.setChecked(True)
    view.faces.click(at.x(), at.y())
    assert view.faces.picks == []


def test_buttons_fit_beside_table(ui):  # noqa: F811
    from PySide6 import QtWidgets
    from jig2d3d.ui.asm_panel import VIEW_MIN_W
    _, view, _ = ui
    view.resize(VIEW_MIN_W, 600)
    QtWidgets.QApplication.processEvents()
    if view.fontMetrics().horizontalAdvance("Phối cảnh") > 70:
        pytest.skip("máy test không có font thật")
    assert all(view.bar.widgetForAction(a).isVisible() for a in view.section.actions)


def _drag(view, start, move):
    """Kéo chuột trái từ start, dời move (px, y hướng lên)."""
    from PySide6 import QtCore, QtGui, QtWidgets
    E, Qt, w = QtCore.QEvent, QtCore.Qt, view.plotter.interactor
    k = w.devicePixelRatioF()
    a = QtCore.QPointF(start[0] / k, w.height() - start[1] / k)
    b = a + QtCore.QPointF(move[0] / k, -move[1] / k)
    for kind, pos, btn, held in ((E.MouseButtonPress, a, Qt.LeftButton, Qt.LeftButton), (E.MouseMove, b, Qt.NoButton, Qt.LeftButton),
                                 (E.MouseButtonRelease, b, Qt.LeftButton, Qt.NoButton)):
        QtWidgets.QApplication.sendEvent(w, QtGui.QMouseEvent(kind, pos, w.mapToGlobal(pos), btn, held, Qt.NoModifier))


@pytest.mark.parametrize("axis", (0, 1, 2))
def test_cut_follows_arrow_under_the_mouse(ui, axis):  # noqa: F811
    _, view, _ = ui
    s = view.section
    set_view(view.plotter, "ISO", 1.2)
    s.actions[axis].trigger()
    for sign in (1, -1):
        c, u, rate = s.arrow.layout()
        before = s.at
        _drag(view, c, u * rate * 4 * sign)              # kéo dọc mũi tên đoạn ứng với 4 mm
        assert s.at - before == pytest.approx(4 * sign, abs=0.05)
        assert np.allclose(s.arrow.layout()[0] - c, u * rate * 4 * sign, atol=1.0)      # mũi tên nằm đúng dưới chuột
        assert view.selected is None                     # kéo mũi tên không phải bấm chọn linh kiện
    _drag(view, s.arrow.layout()[0], u * rate * 5000)
    assert s.at == pytest.approx(s._range[1])            # không chạy ra ngoài bộ


def test_arrow_when_looking_straight_at_the_cut(ui):  # noqa: F811
    _, view, _ = ui
    s = view.section
    for key, away in (("FRONT", 1), ("BACK", -1)):
        set_view(view.plotter, key)
        if s.axis is None:
            s.actions[1].trigger()
        before, (c, _, _) = s.at, s.arrow.layout()
        _drag(view, c, (0, 20))                          # kéo lên: mặt cắt ra xa người xem
        assert (s.at - before) * away > 0


def test_arrow_off_leaves_mouse_alone(ui):  # noqa: F811
    asm, view, _ = ui
    s = view.section
    s.actions[1].trigger()
    s.actions[1].trigger()
    assert not s.arrow.actor.GetVisibility()
    set_view(view.plotter, "TOP")
    _mouse(view, _at(view, 75, 35, 15))
    assert view.selected is asm.parts[2]
