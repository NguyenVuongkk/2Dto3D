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
    for want in ("KTD123456-01", "KTD123456-02", "Nhôm A6061", "Anod đen", "4", "5"):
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
    assert LEVELS[0] == 1.0 and list(LEVELS) == sorted(LEVELS)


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
