"""Bảng layer chỉ liệt kê layer phôi và layer có nét / chữ trong phạm vi phôi."""
import os

import ezdxf
import pytest

from jig2d3d.core.model import JigModel


def _rect(msp, layer, x0, y0, x1, y1):
    msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})


def _dxf(path, plate="PHOI 6"):
    doc = ezdxf.new()
    msp = doc.modelspace()
    for empty in ("F0.5", "THR"):                                  # khai báo nhưng không vẽ gì
        doc.layers.add(empty)
    _rect(msp, plate, 0, 0, 100, 60)
    _rect(msp, "F3", 10, 10, 30, 30)
    _rect(msp, "84", 40, 30, 60, 50)                               # trong phôi nhưng "Bỏ qua"
    _rect(msp, "khung bv", 200, 0, 300, 60)                        # ngoài phôi
    msp.add_text("A1", dxfattribs={"layer": "LASER", "insert": (50, 20), "height": 3})
    msp.add_text("ghi chu", dxfattribs={"layer": "TEN BV", "insert": (50, -40), "height": 3})
    doc.saveas(path)
    return str(path)


def test_layers_in_plate(tmp_path):
    assert JigModel(_dxf(tmp_path / "a.dxf")).layers_in_plate() == {"PHOI 6", "84", "F3", "LASER"}


def test_no_plate_keeps_everything(tmp_path):
    m = JigModel(_dxf(tmp_path / "b.dxf", plate="LA_LA"))
    assert m.layers_in_plate() == set(m.layers)


def test_table_rows_follow_plate(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6 import QtWidgets
        from jig2d3d.ui import main_window
    except ImportError:
        pytest.skip("không có PySide6")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(main_window.MainWindow, "_add_recent", lambda self, p: None)
    w = main_window.MainWindow()

    def rows():
        return {w._layer_of_row(r) for r in range(w.table.rowCount())}

    try:
        w.open_file(_dxf(tmp_path / "c.dxf", plate="LA_LA"))
        assert rows() == set(w.model.layers) - {"Defpoints"}     # chưa có phôi: hiện hết để còn chọn
        cb = w.table.cellWidget(w._row_of("LA_LA"), main_window.COL_KIND)
        cb.setCurrentIndex(cb.findData("PHOI"))
        app.processEvents()
        assert rows() == {"LA_LA", "F3", "LASER"}

        monkeypatch.setattr(w, "make_3d", lambda **k: None)
        w._issue_clicked(next(i for i, s in enumerate(w.model.issues) if s.layer == "84"))
        assert rows() == {"LA_LA", "F3", "LASER", "84"}          # bấm báo lỗi: hiện lại để đổi loại
    finally:
        w._watcher.stop()
        w.view3d.plotter.close()
        w.deleteLater()
