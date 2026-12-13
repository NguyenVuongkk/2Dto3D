"""DxfWatcher: báo khi CAD lưu lại DXF (ghi đè, ghi từng đoạn, ghi file tạm rồi đổi tên)."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6 import QtCore, QtWidgets
except ImportError:                     # máy không có thư viện đồ hoạ (EGL…)
    pytest.skip("không có PySide6", allow_module_level=True)

from jig2d3d.ui import dxf_watch  # noqa: E402


@pytest.fixture
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(dxf_watch, "DEBOUNCE_MS", 40)
    monkeypatch.setattr(dxf_watch, "SETTLE_MS", 40)
    monkeypatch.setattr(dxf_watch, "POLL_MS", 100)


def _wait(ms):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _bump(path):
    """Đảm bảo mtime khác lần trước kể cả trên ổ phân giải thô."""
    t = time.time() + 5
    os.utime(path, (t, t))


def _setup(app, tmp_path):
    p = tmp_path / "a.dxf"
    p.write_text("0\nEOF\n")
    w = dxf_watch.DxfWatcher()
    hits = []
    w.changed.connect(lambda: hits.append(1))
    w.watch(str(p))
    return p, w, hits


def test_overwrite_emits_once(app, fast, tmp_path):
    p, w, hits = _setup(app, tmp_path)
    p.write_text("0\nSECTION\n0\nEOF\n")
    _bump(p)
    _wait(600)
    assert len(hits) == 1
    _wait(400)
    assert len(hits) == 1          # không báo lặp khi file đứng yên


def test_unchanged_file_is_silent(app, fast, tmp_path):
    p, w, hits = _setup(app, tmp_path)
    _wait(400)
    assert hits == []


def test_replace_by_rename_keeps_watching(app, fast, tmp_path):
    p, w, hits = _setup(app, tmp_path)
    for k in range(2):             # CAD ghi file tạm rồi đổi tên đè: 2 lần liên tiếp đều phải báo
        tmp = tmp_path / "a.tmp"
        tmp.write_text("0\nSECTION\n" * (k + 2) + "0\nEOF\n")
        _bump(tmp)
        os.replace(tmp, p)
        _wait(600)
        assert len(hits) == k + 1


def test_waits_until_write_finished(app, fast, tmp_path):
    p, w, hits = _setup(app, tmp_path)
    with open(p, "w") as f:
        for _ in range(4):         # đang ghi dở: chưa được báo
            f.write("0\nLINE\n" * 50)
            f.flush()
            _wait(25)
        assert hits == []
    _wait(600)
    assert len(hits) == 1


def test_mark_seen_and_stop(app, fast, tmp_path):
    p, w, hits = _setup(app, tmp_path)
    p.write_text("x" * 100)
    w.mark_seen()                  # đã nạp rồi -> không báo nữa
    _wait(400)
    assert hits == []
    w.stop()
    p.write_text("y" * 200)
    _wait(400)
    assert hits == [] and not w.active()
