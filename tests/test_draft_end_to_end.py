"""Thiết kế 2D trọn vẹn: vẽ 1 linh kiện trong cửa sổ, lưu, JigModel đọc lại và dựng đúng khối."""
import math
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6 import QtCore, QtWidgets
from PySide6.QtTest import QTest

from jig2d3d.core.model import JigModel
from jig2d3d.core.solid import build_solid, mesh_volume
from jig2d3d.ui.draft.window import DraftWindow

Qt = QtCore.Qt
THE_TICH = 100 * 60 * 6 - 2 * (40 * 20 - (4 - math.pi) * 3 ** 2) - 6 * math.pi * 2.5 ** 2


@pytest.fixture
def cs(monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    bao = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda _, tieu_de, chu: bao.append(chu))
    win = DraftWindow(None, QtCore.QSettings())
    win.show()
    app.processEvents()
    yield win
    assert not bao and win.canvas.fault is None
    win.canvas.runner.cancel()
    win.autosave.stop()
    for s in win.sheets:
        s.watcher.stop()
    win.hide()
    win.deleteLater()
    app.processEvents()


def go(win, *dong):
    """Gõ từng dòng vào ô gõ rồi Enter; dòng rỗng = chỉ Enter."""
    win.line.input.setFocus()
    for chu in dong:
        QTest.keyClicks(win.line.input, chu)
        QTest.keyClick(win.line.input, Qt.Key_Return)


def layer(win, ten):
    go(win, "LA", ten, "C")                                 # C: tạo layer mới
    assert win.draft.layer == ten


def bam(win, *pts):
    for p in pts:
        QTest.mouseClick(win.canvas, Qt.LeftButton, Qt.NoModifier, win.canvas.to_screen(p).toPoint())


def phoi_va_lo(win):
    layer(win, "PHOI 6")
    go(win, "REC", "0,0", "100,60")
    layer(win, "THR")
    go(win, "C", "10,10", "D", "5")
    layer(win, "F2")


def luu_va_dung(win, tmp_path, monkeypatch):
    fn = str(tmp_path / "ve_tay.dxf")
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a: (fn, ""))
    QTest.keyClick(win, Qt.Key_S, Qt.ControlModifier)
    assert os.path.exists(fn) and not win.draft.dirty
    m = JigModel(fn)
    assert not m.issues, [i.message for i in m.issues]
    assert m.thickness == 6
    v, t, _ = build_solid(m)
    assert mesh_volume(v, t) == pytest.approx(THE_TICH, rel=1e-3)


def test_chi_go_chu(cs, tmp_path, monkeypatch):
    phoi_va_lo(cs)
    go(cs, "PL", "33,20", "67,20", "A", "70,23", "L", "70,37", "A", "67,40", "L", "33,40", "A", "30,37", "L", "30,23", "A", "C")
    assert len(cs.draft.entities()) == 3
    luu_va_dung(cs, tmp_path, monkeypatch)


def test_bo_goc_bang_chuot(cs, tmp_path, monkeypatch):
    """Hốc vẽ bằng RECTANG rồi bo 4 góc bằng FILLET, bấm chuột chọn cạnh như người dùng làm thật."""
    phoi_va_lo(cs)
    go(cs, "REC", "30,20", "70,40")
    cs.canvas.fit()
    go(cs, "F", "R", "3", "M")
    duoi, phai, tren, trai = (50, 20), (70, 30), (50, 40), (30, 30)
    bam(cs, duoi, phai, phai, tren, tren, trai, trai, duoi)
    go(cs, "")
    assert len(cs.draft.entities()) == 3
    luu_va_dung(cs, tmp_path, monkeypatch)
