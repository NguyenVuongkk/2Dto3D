"""Lệnh in: chọn tờ, xem trước, PDF nhiều trang; không in gì ra máy in thật."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6 import QtCore, QtGui, QtPdf, QtPrintSupport, QtWidgets

from jig2d3d.core.draft.document import Draft
from jig2d3d.core.draft.space import Space
from jig2d3d.ui.draft import plot_dialog as pd

Qt = QtCore.Qt


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def ve():
    """2 tờ A3 ngang, tờ 2 có 1 ô đặc màu đỏ ở góc dưới trái; 1 MTEXT và 1 nét Defpoints."""
    d = Draft.new()
    d.add_layer("khungin")
    with d.step("Vẽ"):
        for x in (0, 500):
            d.add("LWPOLYLINE", {"layer": "khungin"}, points=[(x, 0), (x + 420, 0), (x + 420, 297), (x, 297)], format="xy", closed=True)
        d.add("SOLID", {"vtx0": (520, 20), "vtx1": (620, 20), "vtx2": (520, 80), "vtx3": (620, 80), "color": 1})
        d.add("SOLID", {"vtx0": (720, 20), "vtx1": (820, 20), "vtx2": (720, 80), "vtx3": (820, 80), "layer": "Defpoints"})
        d.add("MTEXT", {"insert": (100, 200), "char_height": 10, "width": 120}, text="\\pi4,t8;Jig mặt TOP")
    return d


@pytest.fixture
def mo(app, tmp_path, monkeypatch):
    monkeypatch.setattr(QtPrintSupport.QPrinterInfo, "availablePrinterNames", staticmethod(lambda: []))
    monkeypatch.setattr(pd.pdf_style, "open_after", lambda: False)
    monkeypatch.setattr(pd.pdf_style, "set_in_color", lambda on: None)
    hop = []

    def mo(d, chosen=(), area=None):
        st = QtCore.QSettings(str(tmp_path / "s.ini"), QtCore.QSettings.IniFormat)
        dlg = pd.PlotDialog(None, d, Space(d), st, str(tmp_path / "ra.pdf"), list(chosen), area)
        hop.append(dlg)
        return dlg
    yield mo
    for dlg in hop:
        dlg.deleteLater()


def xuat(dlg, path, monkeypatch):
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    dlg.go.click()
    doc = QtPdf.QPdfDocument()
    doc.load(str(path))
    return doc


def mau(doc, trang, x, y):
    """Màu tại (x, y) theo phần của trang, gốc trên trái."""
    img = doc.render(trang, QtCore.QSize(1000, 707)).convertToFormat(QtGui.QImage.Format_RGB32)
    nen = QtGui.QImage(img.size(), QtGui.QImage.Format_RGB32)
    nen.fill(Qt.white)
    with QtGui.QPainter(nen) as p:
        p.drawImage(0, 0, doc.render(trang, QtCore.QSize(1000, 707)))
    return nen.pixelColor(round(x * 1000), round(y * 707))


def test_hai_to_vao_1_pdf(mo, tmp_path, monkeypatch):
    dlg = mo(ve())
    assert len(dlg.chosen) == 2 and dlg.list.count() == 3        # 2 tờ + cả bản vẽ
    doc = xuat(dlg, tmp_path / "a.pdf", monkeypatch)
    assert doc.pageCount() == 2
    s = doc.pagePointSize(0)
    assert s.width() > s.height()                               # khung ngang: trang ngang
    o = (70 / 420, 1 - 50 / 297)
    assert mau(doc, 0, *o).lightness() > 250 and mau(doc, 1, *o).lightness() < 30
    assert mau(doc, 1, 270 / 420, o[1]).lightness() > 250       # Defpoints không in


def test_in_mau(mo, tmp_path, monkeypatch):
    dlg = mo(ve())
    dlg.color.setChecked(True)
    c = mau(xuat(dlg, tmp_path / "a.pdf", monkeypatch), 1, 70 / 420, 1 - 50 / 297)
    assert c.red() > 200 and c.green() < 60


def test_khung_chon_san_va_vung(mo):
    d = ve()
    khung = d.entities()[1]
    assert mo(d, [khung]).chosen == [(500, 0, 920, 297)]
    assert mo(d, area=(1, 2, 30, 40)).chosen == [(1, 2, 30, 40)]


def test_khong_sua_ban_ve(mo):
    d = ve()
    t = d.entities()[-1]
    truoc = t.text, t.dxf.width, d.rev
    dlg = mo(d)
    dlg.list.setCurrentRow(2)
    assert (t.text, t.dxf.width, d.rev) == truoc


def test_ve_trong(mo):
    dlg = mo(Draft.new())
    assert not dlg.go.isEnabled() and dlg.list.count() == 0


def test_ti_le_va_xoay():
    giay = QtCore.QRectF(0, 0, 200, 287)
    xoay, o = pd.place((0, 0, 420, 297), giay, None, 1)
    assert xoay and o.height() == pytest.approx(200) and o.width() == pytest.approx(420 * 200 / 297)
    xoay, o = pd.place((0, 0, 50, 100), giay, 2, 1)
    assert not xoay and (o.width(), o.height()) == (100, 200) and o.center() == giay.center()


def test_file_dang_mo(mo, tmp_path, monkeypatch):
    bao = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a: bao.append(a[2]))
    dlg = mo(ve())
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "khong co" / "a.pdf"), ""))
    dlg.go.click()
    assert bao and dlg.result() != QtWidgets.QDialog.Accepted
