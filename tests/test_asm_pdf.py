"""PDF lắp ráp: đúng 1 trang A4 dọc, chữ 3,5 mm (nhiều linh kiện thì nhỏ lại), chữ dài xuống dòng."""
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


ROW = ["1", "KTD002122-01", "250", "165", "5", "Nhôm A6061", "1", "10", "400.0 g"]


HEAD = ("BẢN VẼ", ["Kích thước"], ["Ngày giao hàng: 20/12/2026"])


@pytest.mark.parametrize("n,full_size", [(8, True), (60, False), (300, False)])
def test_everything_on_one_portrait_page(n, full_size):
    """Bảng ngắn giữ chữ 3,5 mm; bảng dài thì thu nhỏ chữ / bảng, không đè lên hình, không tràn trang."""
    from jig2d3d.ui.asm_pdf import M, MIN_PIC_H, page_options, text_px
    dev = _device()
    page = page_options(dev, [ROW] * n, HEAD)[0]                                     # chữ to nhất dùng được
    w, h = page.size
    assert w < h and (page.px == text_px(dev)) == full_size
    top = h - M - page.table.height * page.table_scale
    assert page.area.bottom() <= top and page.area.height() >= MIN_PIC_H
    assert page.table.width * page.table_scale <= w - 2 * M + 1
    assert len(page.table.cells) == n + 1                                            # không mất dòng nào


@pytest.mark.parametrize("n", [4, 9, 30])
def test_pdf_export(tmp_path, n):
    from jig2d3d.ui import asm_pdf
    _device()
    asm = build_asm(tmp_path, n)
    assert len(asm.parts) == n
    asm.ordered, asm.delivery = "2026-12-01", "2026-12-20"
    out = tmp_path / f"o{n}.pdf"
    asm_pdf.export_assembly_pdf(asm, str(out), "test", ["#6fa8dc"] * n, 0.6)
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    import re
    assert len(re.findall(rb"/Type\s*/Page[^s]", data)) == 1
    box = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)", data)
    assert float(box[1]) < float(box[2])                                             # khổ dọc


def test_qr_line_above_table(tmp_path):
    """Thuộc tính QR của block vào asm.qr; PDF có thêm dòng ngay trên bảng, vẫn gọn 1 trang."""
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.block_attrs import qr_attr
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui import asm_pdf
    _device()
    asm = build_asm(tmp_path, 3)
    doc = ezdxf.readfile(asm.source)
    ins = next(e for e in doc.modelspace() if e.dxftype() == "INSERT")
    ins.add_attrib("QR", "KTD002122-ABC", (0, 0))
    doc.saveas(asm.source)
    assert qr_attr(doc, ins) == "KTD002122-ABC"
    again = build_assembly(JigModel(asm.source))
    assert again.qr == "KTD002122-ABC"
    page = asm_pdf.plan_page(_device(), asm_pdf.text_px(_device()), [ROW] * 3, (*HEAD, again.qr))
    assert page.qr == "KTD002122-ABC"
    out = tmp_path / "qr.pdf"
    asm_pdf.export_assembly_pdf(again, str(out), "test", ["#6fa8dc"] * 3, 0.6)
    assert out.read_bytes().startswith(b"%PDF")


def test_qr_typed_on_screen(tmp_path):
    """Gõ QR trên giao diện: nhớ theo bản vẽ, in ra PDF, thắng QR trong CAD (có cảnh báo); xoá trống thì theo CAD."""
    from jig2d3d.core.assembly import build_assembly, positions_path
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui.asm_pdf import AsmDrawing
    from jig2d3d.ui.asm_panel import AssemblyEditor, AssemblyView
    _device()
    asm = build_asm(tmp_path, 3)

    def warned(ed):
        return any("khác trong CAD" in ed.issues.item(k).text() for k in range(ed.issues.count()))
    view = AssemblyView(asm, "qr")
    ed = AssemblyEditor(asm, view)
    ed.qr.setText(" LITEON-001 ")
    assert not warned(ed)
    view.close_plotter()

    doc = ezdxf.readfile(asm.source)
    next(e for e in doc.modelspace() if e.dxftype() == "INSERT").add_attrib("QR", "TU-CAD", (0, 0))
    doc.saveas(asm.source)
    again = build_assembly(JigModel(asm.source))
    assert (again.qr, again.qr_typed, again.qr_text) == ("TU-CAD", "LITEON-001", "LITEON-001")
    drawing = AsmDrawing(again, "qr", ["#6fa8dc"] * 3, 0.6)
    assert drawing.pages[0].qr == "LITEON-001"
    drawing.close()
    view = AssemblyView(again, "qr")
    ed = AssemblyEditor(again, view)
    assert ed.qr.text() == "LITEON-001" and "TU-CAD" in ed.qr.placeholderText() and warned(ed)
    ed.qr.clear()
    assert again.qr_text == "TU-CAD" and not warned(ed) and not os.path.exists(positions_path(again))
    view.close_plotter()


def test_order_dates_saved_and_printed(tmp_path):
    from jig2d3d.core.assembly import build_assembly, positions_path, save_positions
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui.asm_panel import AssemblyEditor, AssemblyView
    from jig2d3d.ui.asm_pdf import order_info
    _device()
    asm = build_asm(tmp_path, 3)
    assert order_info(asm) == []
    view = AssemblyView(asm, "don")
    ed = AssemblyEditor(asm, view)
    from PySide6 import QtCore
    for attr, day in (("ordered", 1), ("delivery", 20)):
        check, edit = ed.dates[attr]
        check.setChecked(True)
        edit.setDate(QtCore.QDate(2026, 12, day))
    again = build_assembly(JigModel(asm.source))
    assert (again.ordered, again.delivery) == ("2026-12-01", "2026-12-20")
    assert order_info(again) == ["Ngày khách đặt đơn: 01/12/2026", "Ngày giao hàng: 20/12/2026"]
    ed.dates["ordered"][0].setChecked(False)
    ed.dates["delivery"][0].setChecked(False)
    assert not os.path.exists(positions_path(asm)) and order_info(asm) == []
    view.close_plotter()


def test_heading_project_code_and_materials():
    """Mã hạng mục theo số KTD nhiều mã bản vẽ nhất; 2 vật liệu nặng nhất, phần còn lại = 100 - phần đầu."""
    from types import SimpleNamespace as NS
    from jig2d3d.ui.asm_pdf import material_share, project_code, project_codes

    def part(code, material="Nhôm", g=100.0, pos="TREN"):
        return NS(named=NS(code=code), bn=NS(pos=pos), block=code, material=material, mass_g=g)

    parts = [part("KTD002122-01", "Nhôm", 700, "BASE"), part("KTD002122-02", "SUS304", 200),
             *(part("KTD000999-07", "POM", 50) for _ in range(5)), part("CHOT3X15", "", 0)]
    assert project_code(parts) == "KTD002122"          # linh kiện dùng chung nhiều chiếc không lấn át
    assert project_codes(parts) == ["KTD002122", "KTD000999"]
    text = material_share(parts)
    assert "(61%)" in text and "(39%)" in text          # 700 / 1150; POM 250 đứng thứ 2
    assert text.index("(61%)") < text.index("(39%)")
    assert project_code([part("CHOT3X15")]) == "" and material_share([part("A", "", 0)]) == "—"


def test_item_code_chosen_by_user(tmp_path):
    """Linh kiện của hạng mục khác có nhiều mã hơn thì mã tự lấy bị sai: chọn / gõ mã trên bảng lắp ghép, PDF ghi
    đúng mã đó và nhớ theo file DXF; để trống thì tự lấy như cũ."""
    from PySide6 import QtCore
    from jig2d3d.core.assembly import build_assembly, positions_path
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui.asm_panel import AssemblyEditor, AssemblyView
    from jig2d3d.ui.asm_pdf import heading_text
    _device()
    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (900, 0), (900, 400), (0, 400)], close=True, dxfattribs={"layer": "lapghep"})
    for i, nm in enumerate(("KTD002122-01_BASE", "KTD000999-05_Tren1_0", "KTD000999-06_Tren1_0")):
        w = 40 if i else 300
        b = doc.blocks.new(nm)
        b.add_lwpolyline([(0, 0), (w, 0), (w, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
        msp.add_blockref(nm, (10 + 60 * i, 10))
    path = tmp_path / "hm.dxf"
    doc.saveas(path)

    def printed(a):
        return heading_text(a.only_shown(), "hm")[0].split("HẠNG MỤC ")[1]

    asm = build_assembly(JigModel(str(path)))
    view = AssemblyView(asm, "hm")
    ed = AssemblyEditor(asm, view)
    box = ed.item_code
    assert printed(asm) == "KTD000999" and box.currentText() == ""
    assert box.lineEdit().placeholderText() == "Tự động: KTD000999"
    box.setCurrentIndex(box.findText("KTD002122"))                      # chọn trong danh sách
    assert printed(asm) == "KTD002122"
    again = build_assembly(JigModel(str(path)))
    assert again.item_code == "KTD002122" and printed(again) == "KTD002122"
    box.setEditText(" KTD009999 ")                                      # gõ mã không có trong bộ
    assert printed(asm) == "KTD009999"
    box.clearEditText()
    assert printed(asm) == "KTD000999" and not os.path.exists(positions_path(asm))
    for row in range(ed.table.rowCount()):                              # bỏ tích linh kiện: mã tự lấy đổi theo
        if "KTD000999" in ed.table.item(row, 0).text():
            ed.table.item(row, 0).setCheckState(QtCore.Qt.Unchecked)
    assert printed(asm) == "KTD002122" and box.lineEdit().placeholderText() == "Tự động: KTD002122"
    view.close_plotter()


def test_label_shows_only_the_alias(monkeypatch):
    """Chú thích chỉ ghi tên thay thế; chưa đặt tên thì ghi tên block (mã bản vẽ)."""
    from types import SimpleNamespace as NS
    from PySide6 import QtGui
    from jig2d3d.ui import asm_pdf
    from jig2d3d.ui.asm_pdf import _font, label_lines
    monkeypatch.setattr(asm_pdf, "LABEL_W", 5000)      # bề rộng chữ tuỳ font của máy; ở đây không kiểm xuống dòng
    fm = QtGui.QFontMetricsF(_font(50), _device())
    p = NS(alias="定位销", named=NS(code="CHOT3X15"), bn=None, block="CHOT3X15_Chot_6")
    assert label_lines(fm, p, 24) == ["定位销 (×24)"]
    p.alias = ""
    assert label_lines(fm, p, 24) == ["CHOT3X15 (×24)"]


def test_pin_axes_link_exploded_pin_to_its_seat():
    """Chỉ chốt đã tách ra mới có đường trục: từ đáy chốt ở trên thẳng xuống đáy chốt lúc lắp."""
    from types import SimpleNamespace as NS
    from shapely.geometry import box
    from jig2d3d.ui.asm_pdf import pin_axes
    parts = [NS(bn=NS(pos=pos), plate=box(10, 20, 14, 24), z0=z0) for pos, z0 in (("BASE", 0), ("TREN", 10), ("CHOT", -2))]
    asm = NS(parts=parts)
    assert pin_axes(asm, [0, 30, 60]) == [((12, 22, 58), (12, 22, -2))]
    assert pin_axes(asm, [0, 0, 0]) == []                  # không tách thì không vẽ


def _screwed_asm(tmp_path):
    """Tấm nền có 2 lỗ ren, thanh bắt dưới đáy có 2 lỗ trùng tâm (+ 1 lỗ không trùng), 1 đệm tròn dưới 1 lỗ."""
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel
    doc = ezdxf.new()
    msp = doc.modelspace()

    def part(name, at, outline, thick, holes):
        b = doc.blocks.new(name)
        if outline:
            b.add_lwpolyline(outline, close=True, dxfattribs={"layer": f"PHOI {thick}"})
        else:
            b.add_circle((0, 0), 6, dxfattribs={"layer": f"PHOI {thick}"})
        for c, r in holes:
            b.add_circle(c, r, dxfattribs={"layer": "THR"})
        msp.add_blockref(name, at)

    part("P1_BASE", (0, 600), [(0, 0), (200, 0), (200, 120), (0, 120)], 10, [((30, 20), 2), ((170, 20), 2)])
    part("R1_Z-10", (0, 600), [(10, 10), (190, 10), (190, 30), (10, 30)], 8,
         [((30, 20), 2.5), ((170, 20), 2.5), ((100, 20), 2.5)])
    part("D1_Z-18", (30, 620), None, 3, [((0, 0), 2.5)])
    msp.add_lwpolyline([(-50, 500), (500, 500), (500, 900), (-50, 900)], close=True, dxfattribs={"layer": "lapghep"})
    p = tmp_path / "oc.dxf"
    doc.saveas(p)
    return build_assembly(JigModel(str(p)))


def test_hole_axes_link_screw_holes_across_the_exploded_gap(tmp_path):
    """Nối đúng các cặp lỗ trùng tâm (nền - thanh, thanh - đệm), mỗi đoạn chỉ nằm trong khe tách."""
    from jig2d3d.core.hole_axes import hole_axes
    asm = _screwed_asm(tmp_path)
    assert [p.block for p in asm.parts] == ["P1_BASE", "R1_Z-10", "D1_Z-18"]
    got = sorted((round(a[0]), round(a[1] - 600), round(a[2]), round(b[2])) for a, b in hole_axes(asm, [0, -40, -80]))
    # nền z 0..10, thanh -8..0, đệm -11..-8
    assert got == [(30, 20, -88, -48), (30, 20, -40, 0), (170, 20, -40, 0)]
    assert hole_axes(asm, [0, 0, 0]) == []                  # không tách thì không vẽ


def test_visible_spans_cut_the_part_hidden_behind_a_face():
    """Nhìn ngang theo -Y: mặt chắn phía trước che đoạn giữa, mặt phía sau không che."""
    import numpy as np
    from jig2d3d.core.hole_axes import visible_spans

    def wall(y, z0, z1):
        a, b, c, d = (-5, y, z0), (5, y, z0), (5, y, z1), (-5, y, z1)
        return [(a, b, c), (a, c, d)]

    spans = visible_spans([((0, 0, 0), (0, 0, 30))], np.array(wall(-2, 10, 20) + wall(2, 0, 30), float), (0, -1, 0))
    assert [(round(a[2]), round(b[2])) for a, b in spans] == [(0, 10), (20, 30)]


def test_round_center_accepts_multipolygon_outline():
    """Linh kiện từ file STEP có hình chiếu nhiều mảnh (MultiPolygon) không được làm xuất PDF lỗi."""
    from types import SimpleNamespace

    from shapely.geometry import MultiPolygon, Point, box

    from jig2d3d.core.hole_axes import _round_center

    disc = Point(10, 20).buffer(3, quad_segs=32)
    crumb = box(7.1, 17.1, 7.2, 17.2)                   # mảnh vụn rời, nằm trong hộp bao của đĩa
    center = _round_center(SimpleNamespace(plate=MultiPolygon([disc, crumb])))
    assert center == pytest.approx((10, 20))
    assert _round_center(SimpleNamespace(plate=MultiPolygon([box(0, 0, 5, 40), box(20, 0, 25, 40)]))) is None
