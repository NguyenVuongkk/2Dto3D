"""PDF lắp ráp: khổ dọc/ngang cho hình to nhất, chữ cao 3,5 mm, chữ dài xuống dòng chứ không bị cắt."""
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


def _device():
    from PySide6 import QtGui, QtWidgets
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    pdf = QtGui.QPdfWriter(os.devnull)
    pdf.setResolution(254)
    return pdf


def test_wrap_text_keeps_everything():
    from PySide6 import QtGui
    from jig2d3d.ui.asm_pdf import _font, wrap_text
    fm = QtGui.QFontMetricsF(_font(50), _device())
    for text in (CODE.format(7), "耐高温磁铁耐高温磁铁", "Nhôm A6061, SUS301, Bakelite đen"):
        lines = wrap_text(fm, text, 200)
        assert len(lines) > 1 and "".join(lines).replace(" ", "") == text.replace(" ", "")
        assert all(fm.horizontalAdvance(t) <= 200 for t in lines)
    assert wrap_text(fm, CODE.format(7), 3000) == [CODE.format(7)]


def test_text_at_least_3_5_mm():
    from PySide6 import QtGui
    from jig2d3d.ui.asm_pdf import _font, text_px
    dev = _device()
    assert QtGui.QFontMetricsF(_font(text_px(dev)), dev).capHeight() >= 35          # 10 đơn vị = 1 mm


ROW = ["1", "KTD002122-01", "全程载具", "250", "165", "5", "Nhôm A6061", "1", "10", "400.0 g"]


@pytest.mark.parametrize("pic,portrait", [((550, 1000), True), ((1600, 700), False)])
def test_orientation_follows_picture(pic, portrait):
    """Hình cao -> khổ dọc, hình rộng -> khổ ngang; bảng không đè lên vùng hình."""
    from jig2d3d.ui.asm_pdf import M, choose_page, text_px
    dev = _device()
    page = choose_page(dev, text_px(dev), pic, [ROW] * 8, ("BẢN VẼ", ["Kích thước"]), (400, 400, 90, 4))
    assert page.portrait == portrait and page.mode == "bottom"
    assert page.area.bottom() <= page.size[1] - M - page.table.height
    assert page.table.width <= page.size[0] - 2 * M


def test_long_table_moves_to_next_page():
    from jig2d3d.ui.asm_pdf import COLUMNS, choose_page, layout_table, table_pages, text_px
    dev = _device()
    px = text_px(dev)
    rows = [ROW] * 60
    assert choose_page(dev, px, (550, 1000), rows, ("BẢN VẼ", ["Kích thước"]), (400, 400, 90, 4)).mode == "next"
    table = layout_table(dev, px, COLUMNS, rows, 2830)
    pages = table_pages(table, 1960)
    assert len(pages) > 1 and all(p[0] == 0 for p in pages)
    assert [r for p in pages for r in p[1:]] == list(range(1, 61))                  # không mất dòng nào


@pytest.mark.parametrize("n", [4, 9, 30])
def test_pdf_export(tmp_path, n):
    from jig2d3d.ui import asm_pdf
    _device()
    asm = build_asm(tmp_path, n)
    assert len(asm.parts) == n
    out = tmp_path / f"o{n}.pdf"
    asm_pdf.export_assembly_pdf(asm, str(out), "test", ["#6fa8dc"] * n, 0.6)
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    import re
    pages = len(re.findall(rb"/Type\s*/Page[^s]", data))
    assert pages == 1 if n < 10 else pages >= 1


def test_heading_project_code_and_materials():
    """Mã hạng mục theo số KTD nhiều mã bản vẽ nhất; 2 vật liệu nặng nhất, phần còn lại = 100 - phần đầu."""
    from types import SimpleNamespace as NS
    from jig2d3d.ui.asm_pdf import material_share, project_code

    def part(code, material="Nhôm", g=100.0, pos="TREN"):
        return NS(named=NS(code=code), bn=NS(pos=pos), block=code, material=material, mass_g=g)

    parts = [part("KTD002122-01", "Nhôm", 700, "BASE"), part("KTD002122-02", "SUS304", 200),
             *(part("KTD000999-07", "POM", 50) for _ in range(5)), part("CHOT3X15", "", 0)]
    assert project_code(parts) == "KTD002122"          # linh kiện dùng chung nhiều chiếc không lấn át
    text = material_share(parts)
    assert "(61%)" in text and "(39%)" in text          # 700 / 1150; POM 250 đứng thứ 2
    assert text.index("(61%)") < text.index("(39%)")
    assert project_code([part("CHOT3X15")]) == "" and material_share([part("A", "", 0)]) == "—"


def test_label_shows_code_and_name():
    """Chú thích ghi cả mã bản vẽ (trên đường dẫn) và tên linh kiện (dưới), số lượng ghi một lần."""
    from types import SimpleNamespace as NS
    from PySide6 import QtGui
    from jig2d3d.ui.asm_pdf import _font, label_lines
    fm = QtGui.QFontMetricsF(_font(50), _device())
    p = NS(alias="定位销", named=NS(code="CHOT3X15"), bn=None, block="CHOT3X15_Chot_6")
    assert label_lines(fm, p, 24) == (["CHOT3X15"], ["定位销 (×24)"])
    p.alias = ""
    assert label_lines(fm, p, 24) == (["CHOT3X15 (×24)"], [])
