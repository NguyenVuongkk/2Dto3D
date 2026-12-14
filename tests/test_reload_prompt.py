"""DXF bị CAD sửa: chỉ hiện thông báo kèm nút cập nhật; bấm nút mới đọc lại và dựng lại xem trước 3D."""
import os

import ezdxf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6 import QtWidgets
    from jig2d3d.ui import batch_dialog, main_window
except ImportError:                     # máy không có thư viện đồ hoạ (EGL…)
    pytest.skip("không có PySide6", allow_module_level=True)


def _dxf(path, boxes):
    """Mỗi ô (x0, rộng) là 1 phôi 'PHOI 10' cao 50."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    for x, w in boxes:
        msp.add_lwpolyline([(x, 0), (x + w, 0), (x + w, 50), (x, 50)], close=True, dxfattribs={"layer": "PHOI 10"})
    doc.saveas(path)


@pytest.fixture
def win(monkeypatch):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(main_window.MainWindow, "_add_recent", lambda self, p: None)   # không ghi vào máy
    w = main_window.MainWindow()
    yield w
    w._watcher.stop()
    w.view3d.plotter.close()
    w.deleteLater()


def _wait_3d(w):
    app = QtWidgets.QApplication.instance()
    for _ in range(1000):
        if getattr(w, "_solid_job", None) is None:
            return
        w._solid_job[0].wait(20)
        app.processEvents()
    raise AssertionError("dựng 3D không xong")


def test_single_part_waits_for_button(win, tmp_path, monkeypatch):
    built = []
    monkeypatch.setattr(win.view3d, "set_solid", lambda m, *a: built.append(m))     # không cần card đồ hoạ
    p = str(tmp_path / "a.dxf")
    _dxf(p, [(0, 80)])
    win.open_file(p)
    old = win.model
    assert win.reload_bar.isHidden()

    _dxf(p, [(0, 120)])
    win._on_file_changed()
    assert not win.reload_bar.isHidden()
    assert win.lbl_changed.text() == "Phát hiện bản vẽ đã bị sửa đổi"
    assert win.model is old and not built             # chưa bấm thì chưa nạp

    win.btn_update.click()
    _wait_3d(win)
    assert win.model is not old and built == [win.model]
    assert win.solid is not None and win.reload_bar.isHidden()


def test_batch_preview_waits_for_button(win, tmp_path, monkeypatch):
    monkeypatch.setattr(main_window, "render_thumbs", lambda *a: None)
    p = str(tmp_path / "b.dxf")
    _dxf(p, [(0, 40), (100, 40)])
    base = main_window.JigModel(p)
    parts = main_window.select_parts(base).parts
    seen = []                                         # (số linh kiện, có thanh báo) của mỗi lần mở hộp thoại

    def fake_exec(box):
        seen.append((len(box.items), not box.banner.isHidden()))
        if len(seen) == 1:
            _dxf(p, [(0, 40), (100, 40), (200, 40)])
            win._on_batch_file_changed()
            assert not box.banner.isHidden() and box.result() == 0     # chỉ báo, không tự đóng
            return box.SWITCH                          # đổi bộ / ngôn ngữ: thông báo vẫn phải còn
        if len(seen) == 2:
            box.btn_update.click()
            return box.result()
        return QtWidgets.QDialog.Rejected

    monkeypatch.setattr(batch_dialog.BatchDialog, "exec", fake_exec)
    win._run_batch_inner(base, parts)
    assert seen == [(2, False), (2, True), (3, False)]
