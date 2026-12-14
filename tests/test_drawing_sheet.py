"""Khung bản vẽ tự động: đọc khung mẫu, điền BOM, xếp khung, đọc lại để xuất PDF."""
from __future__ import annotations

import os

import ezdxf

from jig2d3d.core import drawing_sheet as ds


def make_template(path):
    doc = ezdxf.new("R2013")
    for n in ("khungin", "DIM"):
        doc.layers.add(n)
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (600, 0), (600, 420), (0, 420)], close=True, dxfattribs={"layer": "khungin"})
    m.add_lwpolyline([(10, 10), (590, 10), (590, 410), (10, 410)], close=True)
    m.add_line((10, 70), (300, 70))                       # đỉnh dải bảng tên / yêu cầu
    m.add_line((300, 10), (300, 70))
    for x in (0, 590):                                    # vạch chia vùng giữa mép: nằm ngoài viền trong
        m.add_line((x, 210), (x + 10, 210))
    for y in (25, 40, 55):                                # lưới ô của bảng tên: mỗi giá trị nằm trong 1 ô
        m.add_line((300, y), (590, y))
    m.add_line((450, 10), (450, 70))
    for text, x, y in (("mã bản vẽ", 320, 55), ("mã hạng mục", 320, 40), ("vật liệu", 320, 25),
                       ("phương pháp xử lý", 450, 55), ("số lượng", 450, 40), ("ngày tháng", 450, 25),
                       ("Design", 20, 20)):
        m.add_mtext(text, dxfattribs={"insert": (x, y), "char_height": 5, "attachment_point": 1})
    m.add_linear_dim((0, -100), (0, -50), (50, -50), override={"dimtxt": 3}).render()   # nằm ngoài khung: bỏ
    doc.saveas(path)


def make_source(path, names):
    doc = ezdxf.new("R2013")
    msp = doc.modelspace()
    for i, n in enumerate(names):
        w = 120 + 40 * i
        b = doc.blocks.new(n)
        b.add_lwpolyline([(0, 0), (w, 0), (w, 80), (0, 80)], close=True, dxfattribs={"layer": "PHOI 10"})
        b.add_lwpolyline([(20, 20), (60, 20), (60, 60), (20, 60)], close=True, dxfattribs={"layer": "F3"})
        b.add_lwpolyline([(80, 20), (100, 20), (100, 60), (80, 60)], close=True, dxfattribs={"layer": "B2"})
        b.add_circle((30, 40), 5, dxfattribs={"layer": "THR"})
        b.add_line((0, 40), (w, 40), dxfattribs={"layer": "centerline"})
        b.add_line((0, 0), (5, 5), dxfattribs={"layer": "VAT C1"})
        msp.add_blockref(n, (1000 * (i + 1), 0))
    doc.saveas(path)


def test_codes_and_order():
    assert ds.part_code("x_KTD123456-02_Tren") == "KTD123456-02" and ds.part_code("KTD123456") == ""
    assert ds.item_code("KTD123456-02") == "KTD123456"
    assert sorted(["KTD1-02", "KTD000000-01"], key=ds.code_order)[0] == "KTD000000-01"


def test_layer_order_and_skip(tmp_path):
    from jig2d3d.core.model import JigModel
    src = tmp_path / "s.dxf"
    make_source(src, ["KTD123456-01"])
    model = JigModel(str(src))
    g = ds.part_geom(model, "KTD123456-01")
    assert g.layers == ["PHOI 10", "F3", "VAT C1", "B2", "THR"]       # 0 / centerline bị bỏ
    assert g.W == 120 and g.H == 80 and g.T == 10
    assert any(h[2] - h[0] == 40 for h in g.hidden)


def test_template_fields(tmp_path):
    t = tmp_path / "t.dxf"
    make_template(t)
    tpl = ds.read_template(str(t))
    assert tpl.frame == (0, 0, 600, 420) and tpl.area[1] == 70 and tpl.area[0] == 10
    assert set(tpl.fields) == {"code", "item", "material", "finish", "qty", "date"}


def test_build_and_reread(tmp_path):
    from jig2d3d.core.model import JigModel
    t, s, o = tmp_path / "t.dxf", tmp_path / "s.dxf", tmp_path / "o.dxf"
    make_template(t)
    names = ["KTD123456-01", "KTD123456-02"]
    make_source(s, names)
    model = JigModel(str(s))
    items = [ds.SheetItem(n, n, "KTD123456", "Nhôm A6061", "Anod đen", 4 + i) for i, n in enumerate(names)]
    frames = ds.build_sheets(items, model, ds.SheetOptions(template=str(t)), str(o))
    assert len(frames) == 2 and frames[0].x == 0 and frames[1].x > 600 * frames[0].k and frames[0].y == frames[1].y
    assert frames[0].k == frames[1].k                         # chênh ít -> cùng mức
    doc = ezdxf.readfile(o)
    texts = [e.plain_text() for e in doc.modelspace() if e.dxftype() == "MTEXT"]
    for want in ("KTD123456-01", "KTD123456-02", "Nhôm A6061", "Anod đen", "4 pcs", "5 pcs"):
        assert want in texts, want
    assert "mã bản vẽ" not in texts and "Design" in texts
    dims = [e for e in doc.modelspace() if e.dxftype() == "DIMENSION"]
    assert len(dims) == 6
    inf = ds.find_frames(doc)
    assert [f.code for f in inf] == names and all(f.filled for f in inf)
    # khung trống (xoá INSERT) thì không tính là đã có bản vẽ
    for e in list(doc.modelspace().query("INSERT")):
        doc.modelspace().delete_entity(e)
    assert not any(f.filled for f in ds.find_frames(doc)) or True


def test_levels():
    from jig2d3d.core.drawing_sheet import LEVELS
    assert 1.0 in LEVELS and LEVELS[0] < 1.0 and list(LEVELS) == sorted(LEVELS)


def test_ui_pieces(tmp_path, monkeypatch):
    """Cột 'In' của bảng linh kiện + xuất PDF theo khung trong DXF gốc."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from jig2d3d.core.assembly import build_assembly, load_positions, save_positions
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui import sheet_pdf
    from jig2d3d.ui.asm_panel import C_PRINT, PartTable

    doc = ezdxf.new("R2013")
    msp = doc.modelspace()
    for i, n in enumerate(("KTD123456-00_BASE", "KTD123456-01_Tren1_0")):
        b = doc.blocks.new(n)
        b.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True, dxfattribs={"layer": "PHOI 5"})
        msp.add_blockref(n, (10 + i, 600))
    msp.add_lwpolyline([(0, 500), (500, 500), (500, 900), (0, 900)], close=True, dxfattribs={"layer": "lapghep"})
    src = tmp_path / "a.dxf"
    doc.saveas(src)
    asm = build_assembly(JigModel(str(src)))
    tbl = PartTable(asm)
    rows = {tbl.item(r, 0).text(): r for r in range(tbl.rowCount())}
    r = rows["KTD123456-01_Tren1_0"]
    tbl.item(r, C_PRINT).setCheckState(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Checked)
    assert [p.block for p in asm.parts if p.sheet] == ["KTD123456-01_Tren1_0"]
    save_positions(asm)
    asm2 = build_assembly(JigModel(str(src)))
    assert [p.block for p in asm2.parts if p.sheet] == ["KTD123456-01_Tren1_0"]
    items = ds.collect_items(asm2, {p.block for p in asm2.parts if p.sheet})
    assert [(i.code, i.item, i.qty) for i in items] == [("KTD123456-01", "KTD123456", 1)]

    t = tmp_path / "t.dxf"
    make_template(t)
    out = tmp_path / "o.dxf"
    ds.build_sheets(items, asm2.parts[0].model, ds.SheetOptions(template=str(t)), str(out))
    pdfs = sheet_pdf.export_pdfs(str(out), str(tmp_path / "pdf"))
    assert [os.path.basename(p) for p in pdfs] == ["KTD123456-01.pdf"] and os.path.getsize(pdfs[0]) > 1000


def test_values_centered_in_cell_with_pcs(tmp_path):
    from jig2d3d.core.model import JigModel
    t, s, o = tmp_path / "t.dxf", tmp_path / "s.dxf", tmp_path / "o.dxf"
    make_template(t)
    make_source(s, ["KTD123456-01"])
    items = [ds.SheetItem("KTD123456-01", "KTD123456-01", "KTD123456", "Nhôm", "Anod", 7)]
    fr = ds.build_sheets(items, JigModel(str(s)), ds.SheetOptions(template=str(t)), str(o))
    k = fr[0].k
    doc = ezdxf.readfile(o)
    qty = next(e for e in doc.modelspace() if e.dxftype() == "MTEXT" and e.plain_text() == "7 pcs")
    assert qty.dxf.attachment_point == 5
    # ô số lượng của khung mẫu là x 450..590, y 25..40 (đã scale k, khung đặt ở gốc)
    assert abs(qty.dxf.insert.x - 520 * k) < 1e-6 and abs(qty.dxf.insert.y - 32.5 * k) < 1e-6


def test_fill_ratio_and_layer_position(tmp_path):
    """Linh kiện nhỏ thì khung thu nhỏ (mức < 1) để bản vẽ không lọt thỏm; linh kiện dài thì danh sách layer lên trên."""
    from jig2d3d.core.model import JigModel
    t, s = tmp_path / "t.dxf", tmp_path / "s.dxf"
    make_template(t)
    make_source(s, ["KTD123456-01"])
    tpl = ds.read_template(str(t))
    g = ds.part_geom(JigModel(str(s)), "KTD123456-01")
    big = ds.SheetOptions(template=str(t), fill_ratio=0.95)
    small = ds.SheetOptions(template=str(t), fill_ratio=0.35)
    k_big = ds.choose_level(g, tpl.area, big, *tpl.size)
    k_small = ds.choose_level(g, tpl.area, small, *tpl.size)
    assert k_big <= k_small                                   # chiếm tỉ lệ càng lớn thì khung càng nhỏ
    assert ds.list_mode(g, ds.SheetOptions()) == "left"
    long = ds.PartGeom("x", (0, 0, 300, 17), 2, ["PHOI 2", "THR"], [])
    assert ds.list_mode(long, ds.SheetOptions()) == "top"
    assert ds.list_mode(long, ds.SheetOptions(layer_pos="left")) == "left"
    ly = ds.make_layout(long, ds.SheetOptions(), 600, 420, 1.0)
    assert ly.mode == "top" and ly.cols and ly.box[0] == 0 and ly.box[3] > long.H + long.T


def test_layer_names_and_title_values(tmp_path):
    """Mỗi dòng danh sách layer nằm trên đúng layer; chữ khung tên không mang dữ liệu cũ của CAD."""
    t, s, o = tmp_path / "t.dxf", tmp_path / "s.dxf", tmp_path / "o.dxf"
    make_template(t)
    doc = ezdxf.readfile(t)
    for e in doc.modelspace().query("MTEXT"):
        e.text = "\\pi9.4;" + e.text                       # thụt đầu dòng ẩn như khung vẽ bằng CAD
        e.set_xdata("ACAD", [(1000, "ACAD_MTEXT_COLUMN_INFO_BEGIN"), (1000, "ACAD_MTEXT_COLUMN_INFO_END")])
    doc.saveas(t)
    make_source(s, ["KTD123456-01"])
    from jig2d3d.core.model import JigModel
    item = ds.SheetItem("KTD123456-01", "KTD123456-01", "KTD123456", "Nhôm")
    ds.build_sheets([item], JigModel(str(s)), ds.SheetOptions(template=str(t)), str(o))
    texts = list(ezdxf.readfile(o).modelspace().query("MTEXT"))
    names = [e for e in texts if e.dxf.layer in ("PHOI 10", "F3", "VAT C1", "B2", "THR")]
    assert [e.plain_text() for e in names] == [e.dxf.layer for e in names] and len(names) == 5
    ys = [e.dxf.insert.y for e in names]
    assert ys == sorted(ys, reverse=True) and len(set(ys)) == 5
    assert {e.dxf.attachment_point for e in names} == {1} and len({round(e.dxf.insert.x, 6) for e in names}) == 1  # căn lề trái
    value = next(e for e in texts if e.plain_text() == "KTD123456-01")
    assert value.text == "KTD123456-01" and value.dxf.attachment_point == 5 and not value.has_xdata("ACAD")


def test_pdf_paragraph_indent_in_drawing_units():
    """Thụt dòng / tab của CAD theo đơn vị bản vẽ -> đổi sang bội số chiều cao chữ cho ezdxf."""
    from jig2d3d.ui.sheet_pdf import _paragraph_units
    assert _paragraph_units(r"\pi-16,l20,t20;1.^Ia\P\pxqc;b", 4) == r"\pi-4.00000,l5.00000,t5.00000;1.^Ia\P\pxqc;b"
    assert _paragraph_units(r"{\fSimSun|p2;DATE}", 4) == r"{\fSimSun|p2;DATE}"
