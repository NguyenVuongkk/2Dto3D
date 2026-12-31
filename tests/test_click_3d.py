"""Bấm linh kiện trên hình 3D: sáng dòng trong bảng, nút ẩn cạnh chuột, nút hiện tất cả."""
import ezdxf
import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from test_groups import _rect

from jig2d3d.core.assembly import build_assembly
from jig2d3d.core.model import JigModel
from jig2d3d.ui.nav3d import set_view

Qt = QtCore.Qt


@pytest.fixture
def ui(tmp_path):
    from jig2d3d.ui.asm_panel import AssemblyEditor, AssemblyView
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    doc = ezdxf.new("R2018", units=4)
    for name, w, h, t in (("A_BASE", 200, 100, 10), ("B_Z5", 30, 30, 5), ("lktc_oc_Z8", 12, 12, 8), ("C_Z4", 20, 20, 4)):
        _rect(doc.blocks.new(name), f"PHOI {t}", 0, 0, w, h)
    msp = doc.modelspace()
    _rect(msp, "lapghep", -50, -50, 400, 300)
    for name, x, y in (("A_BASE", 0, 0), ("B_Z5", 20, 20), ("B_Z5", 60, 20), ("B_Z5", 100, 20), ("lktc_oc_Z8", 150, 30),
                       ("C_Z4", 20, 70)):
        msp.add_blockref(name, (x, y))
    path = tmp_path / "bam.dxf"
    doc.saveas(path)
    asm = build_assembly(JigModel(str(path)))
    view = AssemblyView(asm, "bam")
    ed = AssemblyEditor(asm, view)
    for w in (view, ed):
        w.setAttribute(Qt.WA_DontShowOnScreen, True)
        w.resize(800, 600)
        w.show()
    QtWidgets.QApplication.processEvents()
    size = view.plotter.interactor.size()                 # chạy kiểu offscreen thì khung OpenGL không tự có kích thước
    view.plotter.render_window.SetSize(size.width(), size.height())
    set_view(view.plotter, zoom=1.2)
    yield asm, view, ed
    view.close_plotter()


def _at(view, x, y, z=10.0) -> QtCore.QPointF:
    """Chỗ trên khung hình của 1 điểm 3D."""
    ren, w = view.plotter.renderer, view.plotter.interactor
    ren.SetWorldPoint(x, y, z, 1.0)
    ren.WorldToDisplay()
    sx, sy, _ = ren.GetDisplayPoint()
    dpr = w.devicePixelRatioF()
    return QtCore.QPointF(sx / dpr, w.height() - sy / dpr)


def _mouse(view, at, to=None):
    E = QtCore.QEvent
    for kind, pos, held in ((E.MouseButtonPress, at, Qt.LeftButton), (E.MouseButtonRelease, to or at, Qt.NoButton)):
        QtWidgets.QApplication.sendEvent(view.plotter.interactor, QtGui.QMouseEvent(
            kind, pos, view.plotter.interactor.mapToGlobal(pos), Qt.LeftButton, held, Qt.NoModifier))


def _lit(ed):
    return [t.item(i.row(), 0).text() for t in (*ed.tables, ed.extra) for i in t.selectionModel().selectedRows()]


def test_click_lights_row_and_offers_hide(ui):
    asm, view, ed = ui
    bar = view.hide_bar
    _mouse(view, _at(view, 75, 35, 15))
    assert view.selected is asm.parts[2] and _lit(ed) == ["B_Z5"]
    assert not bar.isHidden() and not bar.all.isHidden() and "3" in bar.all.text()
    w = view.plotter.interactor
    near = w.mapTo(view, _at(view, 75, 35, 15).toPoint()) - bar.pos()
    assert near.manhattanLength() < 40
    _mouse(view, _at(view, 156, 36, 18))                       # bảng linh kiện tiêu chuẩn: dòng cũ tắt, dòng mới sáng
    assert _lit(ed) == ["oc_Z8"] and bar.all.isHidden()
    _mouse(view, _at(view, 156, 36, 18), _at(view, 60, 80))    # kéo chuột: không phải bấm chọn
    assert _lit(ed) == ["oc_Z8"]
    _mouse(view, QtCore.QPointF(3, 3))
    assert view.selected is None and _lit(ed) == [] and bar.isHidden()


def test_hide_one_then_all_then_show(ui):
    asm, view, ed = ui
    row = ed.table.row_of(asm.parts[2])
    assert not ed.btn_show_all.isEnabled()
    _mouse(view, _at(view, 75, 35, 15))
    view.hide_bar.one.click()
    assert [p.shown for p in asm.parts] == [True, True, False, True, True, True]
    assert not view.actors[2].GetVisibility() and view.actors[1].GetVisibility()
    it = ed.table.item(row, 0)
    assert it.checkState() == Qt.PartiallyChecked and ed.table.item(row, 2).text() == "2"
    assert view.hide_bar.isHidden() and _lit(ed) == [] and "1" in ed.btn_show_all.text()
    _mouse(view, _at(view, 75, 35, 10))                        # cái đã ẩn không chắn nữa: bấm trúng tấm nền
    assert view.selected is asm.parts[0]
    _mouse(view, _at(view, 35, 35, 15))
    assert "2" in view.hide_bar.all.text()
    view.hide_bar.all.click()
    assert it.checkState() == Qt.Unchecked and sum(p.shown for p in asm.parts) == 3 and "3" in ed.btn_show_all.text()
    ed.btn_show_all.click()
    assert all(p.shown for p in asm.parts) and it.checkState() == Qt.Checked and ed.table.item(row, 2).text() == "3"
    assert all(a.GetVisibility() for a in view.actors) and not ed.btn_show_all.isEnabled()


def test_part_in_extra_table_and_table_uncheck(ui):
    from jig2d3d.core.bom import move_to_extra
    asm, view, ed = ui
    move_to_extra(asm, "C_Z4")
    ed._regroup()
    _mouse(view, _at(view, 30, 80, 14))
    assert _lit(ed) == ["C_Z4"] and view.hide_bar.part is asm.parts[5]
    view.hide_bar.one.click()
    assert not asm.parts[5].shown
    ed.table.item(ed.table.row_of(asm.parts[1]), 0).setCheckState(Qt.Unchecked)      # bỏ tích trong bảng cũng tính
    assert "4" in ed.btn_show_all.text()
    ed.btn_show_all.click()
    assert all(p.shown for p in asm.parts)


def test_measuring_and_escape(ui):
    asm, view, ed = ui
    _mouse(view, _at(view, 75, 35, 15))
    view.faces.action.trigger()
    assert view.hide_bar.isHidden()
    _mouse(view, _at(view, 156, 36, 18))
    assert len(view.faces.picks) == 1 and view.hide_bar.isHidden() and _lit(ed) == ["B_Z5"]
    view.faces.action.trigger()
    QtWidgets.QApplication.sendEvent(view.plotter.interactor, QtGui.QKeyEvent(QtCore.QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    assert view.selected is None and _lit(ed) == []


def test_bar_stays_inside_view(ui):
    asm, view, ed = ui
    w = view.plotter.interactor
    area = QtCore.QRect(w.mapTo(view, QtCore.QPoint(0, 0)), w.size())
    for at in ((2, 2), (w.width() - 2, w.height() - 2), (w.width() - 2, 2)):
        view._clicked_at = QtCore.QPoint(*at)
        view.offer_hide(asm.parts[1], asm.parts[1:4])
        assert area.contains(view.hide_bar.geometry())


def test_hide_standard_and_hide_all(ui):
    asm, view, ed = ui
    ed.btn_hide_std.click()
    assert [p.shown for p in asm.parts] == [True, True, True, True, False, True]
    assert not view.actors[4].GetVisibility() and "1" in ed.btn_show_all.text() and "Hiện" in ed.btn_hide_std.text()
    ed.btn_hide_std.click()
    assert all(p.shown for p in asm.parts) and "Ẩn" in ed.btn_hide_std.text()
    ed.btn_hide_all.click()
    assert not any(p.shown for p in asm.parts) and not ed.btn_hide_all.isEnabled()
    ed.table.item(ed.table.row_of(asm.parts[1]), 0).setCheckState(Qt.Checked)          # chỉ xem lại đúng 1 dòng
    assert sum(p.shown for p in asm.parts) == 3 and ed.btn_hide_all.isEnabled()
    ed.btn_show_all.click()
    assert all(p.shown for p in asm.parts)


def test_hide_collision_results(ui):
    import numpy as np
    from jig2d3d.core.model import Issue
    asm, view, ed = ui
    assert not ed.btn_hits.isEnabled()                                                  # không chạm: không có gì để ẩn
    tri = (np.array([[0, 0, 10], [9, 0, 10], [0, 9, 10.0]]), np.array([[0, 1, 2]]))
    asm.interferences.append(("A_BASE", "B_Z5", 5.0, *tri))
    asm.issues += [Issue("error", "'A_BASE' và 'B_Z5' chạm nhau (thể tích chồng 5.0 mm³).", kind="hit"), Issue("warning", "khác")]
    view._draw_hits()
    ed.refresh()

    def rows():
        return [ed.issues.item(r).text() for r in range(ed.issues.count())]
    before = len(rows())
    assert view._hit_actors and any("chạm nhau" in t for t in rows())
    ed.btn_hits.click()
    assert not view._hit_actors and len(rows()) == before - 1 and any("khác" in t for t in rows())
    assert "1" in ed.btn_hits.text() and len(asm.errors) == 1                           # lỗi vẫn còn đó, chỉ không hiện
    view.place()
    assert not view._hit_actors
    ed.btn_hits.click()
    assert view._hit_actors and len(rows()) == before
