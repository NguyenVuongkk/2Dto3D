"""Cửa sổ Hàn sóng: 1 nút mở file, chọn jig / PCB trên 3D, khoanh cửa hàn."""
import numpy as np
import pytest

from jig2d3d.core.wave_step import Part, Scene
from test_wave import box, mesh, two_pocket_parts


@pytest.fixture
def win(monkeypatch, tmp_path):
    from PySide6 import QtCore, QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from jig2d3d.ui import wave_dialog
    errors = []
    monkeypatch.setattr(wave_dialog.WaveWindow, "_error", lambda self, e: errors.append(str(e)))
    w = wave_dialog.WaveWindow(None, QtCore.QSettings(str(tmp_path / "s.ini"), QtCore.QSettings.IniFormat))
    w.errors = errors
    w.resize(1100, 700)
    w.show()
    app.processEvents()
    yield w
    w.close()


def scene():
    plate, pcb = two_pocket_parts()
    cover = mesh(box(0, 0, 60, 100, 60, 65).translate((500, -200, 30)))            # đồ gá che phía trên, thuộc cụm khác
    return Scene([Part("JIG", (1, 2), [plate]), Part("PCB", (1, 2), pcb), Part("GA-EP", (1, 3), [cover]), Part("OC", (1, 3), [cover])])


def point(w, xyz):
    from PySide6 import QtCore
    ren, ia = w.plotter.renderer, w.plotter.interactor
    ren.SetWorldPoint(*xyz, 1)
    ren.WorldToDisplay()
    x, y, _ = ren.GetDisplayPoint()
    r = ia.devicePixelRatioF()
    return QtCore.QPoint(round(x / r), round(ia.height() - y / r))


def click(w, xyz, right=False):
    from PySide6 import QtCore
    from PySide6.QtTest import QTest
    QTest.mouseClick(w.plotter.interactor, QtCore.Qt.RightButton if right else QtCore.Qt.LeftButton, pos=point(w, xyz))


def drag(w, a, b):
    from PySide6 import QtCore
    from PySide6.QtTest import QTest
    QTest.mousePress(w.plotter.interactor, QtCore.Qt.LeftButton, pos=point(w, a))
    QTest.mouseRelease(w.plotter.interactor, QtCore.Qt.LeftButton, pos=point(w, b))


def test_pick_jig_pcb_zone_by_mouse(win):
    p = win.picker
    win.scene, win.name = scene(), "bo.step"
    win._start_pick(False)
    assert p.active and not p.b_next.isEnabled() and not win.b_run.isEnabled()
    click(win, (547, -170, 30))                                                    # nhìn từ dưới: gân giữa 2 hốc
    assert p.jig == 0
    p.b_next.click()
    click(win, (550, -170, 95), right=True)                                        # ẩn cả cụm đồ gá che PCB
    assert p.hidden == {2, 3}
    click(win, (525, -175, 50))
    assert p.pcb == {1}
    click(win, (525, -175, 50))                                                    # bấm lại = bỏ chọn
    assert p.pcb == set() and not p.b_next.isEnabled()
    click(win, (525, -175, 50))
    p.b_next.click()
    assert not p.b_next.isEnabled()
    drag(win, (507, -193, 30), (533, -147, 30))
    assert np.allclose(sorted(p.zones[0][:, 0]), (507, 507, 533, 533), atol=0.6)
    p.b_next.click()
    assert win.errors == [] and not p.active and p.isHidden()
    assert [len(w.pins) for w in win.jig.windows] == [1] and win.table.rowCount() == 1 and win.b_run.isEnabled()

    win.b_again.click()                                                            # chọn lại: giữ jig, PCB, khung cũ
    assert p.step == 2 and p.jig == 0 and p.pcb == {1} and len(p.zones) == 1
    drag(win, (557, -193, 30), (583, -147, 30))
    p.b_next.click()
    assert [len(w.pins) for w in win.jig.windows] == [1, 1]
    win.b_again.click()
    p.b_cancel.click()
    assert len(win.jig.windows) == 2 and win.b_run.isEnabled() and not p.active


def test_wrong_choice_stays_in_picker(win):
    p = win.picker
    win.scene, win.name = scene(), "bo.step"
    win._start_pick(False)
    p.pick(0)
    p.next()
    p.pick(2)                                                                      # bấm nhầm đồ gá phía trên làm PCB
    p.next()
    p.zones = [np.array([(500, -200), (600, -200), (600, -140), (500, -140)])]
    p.next()
    assert p.active and win.jig is None and "bấm nhầm" in win.errors[-1]
    p.back()
    p.skip_pcb()
    p.zones = [np.array([(546, -199), (549, -199), (549, -190), (546, -190)])]
    p.next()
    assert p.active and "vùng đã khoanh" in win.errors[-1]
