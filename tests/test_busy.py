"""Giao diện không đứng hình: việc nặng chạy nền (ui/busy.py), đổi ngưỡng chỉ kiểm tra lại 1 lần."""
import os
import threading
import time

import ezdxf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtCore = pytest.importorskip("PySide6.QtCore")
from PySide6 import QtGui, QtWidgets  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_quick_call_processes_no_events(app):
    from jig2d3d.ui import busy

    fired = []
    QtCore.QTimer.singleShot(0, lambda: fired.append(1))
    assert busy.run(None, "x", lambda: 42) == 42
    assert not fired                      # xong nhanh: như gọi thẳng, không có sự kiện xen vào
    app.processEvents()
    assert fired


def test_slow_call_keeps_ui_alive_and_dialog_cannot_be_dismissed(app):
    from jig2d3d.ui import busy

    seen = {}

    def poke():
        dlg = next((w for w in app.topLevelWidgets() if isinstance(w, busy.WaitDialog) and w.isVisible()), None)
        if dlg is None:
            return
        app.sendEvent(dlg, QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_Escape, QtCore.Qt.NoModifier))
        seen["esc"] = dlg.isVisible()
        dlg.windowHandle().close()        # như bấm nút ✕
        app.processEvents()
        seen["close"] = dlg.isVisible()
        seen["dlg"] = dlg

    timer = QtCore.QTimer()
    timer.timeout.connect(poke)
    timer.start(50)
    worker = busy.run(None, "đang làm", lambda: (time.sleep(0.8), threading.current_thread())[1])
    timer.stop()
    assert worker is not threading.main_thread()
    assert seen["esc"] and seen["close"]
    assert not seen["dlg"].isVisible()    # xong việc thì tự đóng


def test_error_is_raised_in_caller(app):
    from jig2d3d.ui import busy

    def boom():
        raise ValueError("hỏng")

    with pytest.raises(ValueError, match="hỏng"):
        busy.run(None, "x", boom)


def _dxf(path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    for layer, r in (("PHOI 6", (0, 0, 100, 60)), ("F3", (1, 10, 30, 30))):     # thành 1 mm cạnh mép phôi
        x0, y0, x1, y1 = r
        msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})
    doc.saveas(path)
    return str(path)


def test_threshold_is_checked_once_after_pause(app, tmp_path, monkeypatch):
    from jig2d3d.ui import main_window

    monkeypatch.setattr(main_window.MainWindow, "_add_recent", lambda self, p: None)
    w = main_window.MainWindow()
    saved = {k: w.settings.value(k) for k in ("min_side", "min_floor", "min_step_chamfer", "min_corner_r")}
    try:
        w.sp_wall.setValue(0.6)
        w.open_file(_dxf(tmp_path / "a.dxf"))
        assert "Mở file DXF" not in w.statusBar().currentMessage()

        def thin():
            return any("Thành ngang mỏng" in i.message for i in w.model.issues)

        assert not thin()
        calls = []
        analyze = w.model.analyze
        w.model.analyze = lambda: (calls.append(1), analyze())[1]
        for v in (0.8, 1.0, 1.5):
            w.sp_wall.setValue(v)
        assert not calls                  # còn đang gõ / bấm: chưa kiểm tra lại
        w._flush_walls()                  # cần kết quả ngay (dựng 3D, xuất STEP)
        assert calls == [1] and thin() and not w._wall_timer.isActive()
    finally:
        for k, v in saved.items():
            w.settings.setValue(k, v) if v is not None else w.settings.remove(k)
        w._watcher.stop()
        w.deleteLater()
