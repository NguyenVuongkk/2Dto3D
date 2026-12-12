"""PDF lắp ráp (GD15): luôn 1 trang; ≤ 8 dòng bảng ở dưới, nhiều hơn bảng bên phải; mã dài không bị cắt '…'."""
from __future__ import annotations

import os
import sys

import ezdxf
import pytest

sys.path.insert(0, os.path.dirname(__file__))

CODE = "KTD00215-PLATE-PART-{:03d}"          # 25 ký tự


def build_asm(tmp_path, n):
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel
    doc = ezdxf.new()
    msp = doc.modelspace()
    names = [CODE.format(0) + "_BASE"] + [f"{CODE.format(i)}_Tren{1 + (i - 1) % 3}_0" for i in range(1, n)]
    for i, nm in enumerate(names):
        w = 400 - 6 * i if i else 420
        b = doc.blocks.new(nm)
        b.add_lwpolyline([(0, 0), (w, 0), (w, 300), (0, 300)], close=True, dxfattribs={"layer": "PHOI 3"})
        msp.add_blockref(nm, (20 + (i % 5) * 2, 520 + (i % 7)))
    msp.add_lwpolyline([(0, 500), (2000, 500), (2000, 1000), (0, 1000)], close=True, dxfattribs={"layer": "lapghep"})
    p = tmp_path / f"a{n}.dxf"
    doc.saveas(p)
    return build_assembly(JigModel(str(p)))


def test_fit_text_never_elides():
    from PySide6 import QtGui, QtWidgets
    from jig2d3d.ui.asm_pdf import fit_text
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    pdf = QtGui.QPdfWriter(os.devnull)
    f = QtGui.QFont("Segoe UI")
    px, lines = fit_text(f, pdf, CODE.format(7), 60, 40, 20)       # quá hẹp -> xuống dòng
    assert len(lines) > 1 and "".join(lines) == CODE.format(7) and "…" not in "".join(lines)
    px, lines = fit_text(f, pdf, CODE.format(7), 2000, 40, 20)     # rộng -> 1 dòng cỡ lớn nhất
    assert lines == [CODE.format(7)] and px == 40


@pytest.mark.parametrize("n,side", [(4, False), (9, True), (30, True)])
def test_pdf_one_page(tmp_path, n, side):
    from PySide6 import QtGui, QtWidgets
    from jig2d3d.ui import asm_pdf
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    asm = build_asm(tmp_path, n)
    assert len(asm.parts) == n
    out = tmp_path / f"o{n}.pdf"
    asm_pdf.export_assembly_pdf(asm, str(out), "test", ["#6fa8dc"] * n, 0.6)
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    import re
    assert len(re.findall(rb"/Type\s*/Page[^s]", data)) == 1            # đúng 1 trang
    assert (len(asm_pdf.bom_rows(asm)) - 1 > asm_pdf.MAX_ROWS_BELOW) == side
