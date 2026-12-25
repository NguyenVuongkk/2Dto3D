"""BOM: số bộ cần sản xuất, linh kiện tiêu chuẩn (tiền tố lktc_) và bảng phụ."""
from __future__ import annotations

import ezdxf
from PySide6 import QtWidgets

NAMES = [("KTD1-01_BASE", 200, 150), ("KTD1-02_Tren1_0", 100, 20), ("lktc_LOXO_Duoi1_0", 10, 10)]


def make_dxf(tmp_path):
    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (900, 0), (900, 300), (0, 300)], close=True, dxfattribs={"layer": "lapghep"})
    for n, w, h in NAMES:
        b = doc.blocks.new(n)
        b.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True, dxfattribs={"layer": "PHOI 5"})
    m.add_blockref(NAMES[0][0], (10, 10))
    m.add_blockref(NAMES[1][0], (20, 20))
    m.add_blockref(NAMES[1][0], (20, 100))
    for i in range(4):
        m.add_blockref(NAMES[2][0], (30 + 20 * i, 60))
    p = tmp_path / "bom.dxf"
    doc.saveas(p)
    return p


def load(p):
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel
    return build_assembly(JigModel(str(p)))


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_standard_prefix_is_recognised_and_hidden(tmp_path):
    from jig2d3d.core.bom import machined_parts, standard_parts
    asm = load(make_dxf(tmp_path))
    assert {p.named.code for p in standard_parts(asm)} == {"LOXO"} and len(standard_parts(asm)) == 4
    assert {p.named.code for p in machined_parts(asm)} == {"KTD1-01", "KTD1-02"}
    assert standard_parts(asm)[0].bn.pos == "DUOI"                       # tiền tố không làm hỏng quy tắc tên


def test_totals_multiply_by_sets_and_moved_rows_leave_main_table(tmp_path):
    from jig2d3d.core.assembly import save_positions
    from jig2d3d.core.bom import ExtraRow, move_to_extra, remove_row
    from jig2d3d.ui.asm_pdf import bom_sections
    _app()
    p = make_dxf(tmp_path)
    asm = load(p)
    asm.sets = 10
    main, standard = bom_sections(asm)
    assert [(r[1], r[7], r[8]) for r in main.rows] == [("KTD1-01", "1", "10"), ("KTD1-02", "2", "20")]
    assert [(r[1], r[7], r[8]) for r in standard.rows] == [("LOXO", "4", "40")]

    row = move_to_extra(asm, "KTD1-02_Tren1_0")
    assert row.qty == 20
    row.qty = 25                                                          # tự điền, không theo số bộ
    asm.extra.append(ExtraRow(qty=7, code="OC M4x8"))
    asm.sets = 3
    main, standard, extra = bom_sections(asm)
    assert [r[1] for r in main.rows] == ["KTD1-01"]                       # không còn ở bảng chính
    assert extra.merge_qty and [(r[1], r[8]) for r in extra.rows] == [("KTD1-02", "25"), ("OC M4x8", "7")]

    save_positions(asm)
    again = load(p)
    assert again.sets == 3
    assert [(r.block, r.code, r.qty) for r in again.extra] == [("KTD1-02_Tren1_0", "", 25), ("", "OC M4x8", 7)]
    remove_row(again, again.extra[0])
    assert [r[1] for r in bom_sections(again)[0].rows] == ["KTD1-01", "KTD1-02"]


def test_editor_three_tables(tmp_path):
    from jig2d3d.ui.asm_panel import AssemblyEditor, AssemblyView, C_TOTAL, X_QTY
    app = _app()
    p = make_dxf(tmp_path)
    asm = load(p)
    view = AssemblyView(asm, "bom")
    ed = AssemblyEditor(asm, view)
    assert ed.table.rowCount() == 2 and ed.standard.rowCount() == 1      # linh kiện giống nhau gộp 1 dòng
    assert ed.extra.isHidden()                                           # chưa thêm thì không có bảng phụ
    ed.sets.setValue(5)
    assert ed.standard.item(0, C_TOTAL).text() == "20"
    ed.standard.selectRow(0)
    ed._move_to_extra()
    assert ed.standard.rowCount() == 0 and not ed.extra.isHidden()
    ed.extra.cellWidget(0, X_QTY).setValue(33)
    assert asm.extra[0].qty == 33
    ed._add_row()
    assert ed.extra.rowCount() == 2
    ed.extra._remove(asm.extra[0])
    assert ed.standard.rowCount() == 1 and len(asm.extra) == 1
    app.processEvents()
    view.close_plotter()


def test_extra_store_learns_typed_rows_and_adds_back(tmp_path):
    """Dòng gõ ở bảng phụ tự vào kho (lần đầu gặp mã); từ kho thêm lại vào bảng phụ không cần block 2D."""
    from jig2d3d.core import extra_store
    from jig2d3d.ui.asm_panel import AssemblyEditor, AssemblyView, X_ALIAS
    app = _app()
    asm = load(make_dxf(tmp_path))
    view = AssemblyView(asm, "bom")
    ed = AssemblyEditor(asm, view)
    ed._add_row()
    ed.extra.cellWidget(0, 0).setText("Ốc đầu bằng M3*5")
    ed.extra.cellWidget(0, 0).editingFinished.emit()
    ed.extra.cellWidget(0, X_ALIAS).setText("lắp QR")
    assert [(d["code"], d["alias"]) for d in extra_store.entries()] == [("Ốc đầu bằng M3*5", "lắp QR")]
    assert ed.store.rowCount() == 1
    ed.store.selectRow(0)
    ed.store.request()                                                   # thêm từ kho vào bảng phụ
    assert [(r.code, r.alias, r.qty) for r in asm.extra] == [
        ("Ốc đầu bằng M3*5", "lắp QR", 1), ("Ốc đầu bằng M3*5", "lắp QR", 1)]
    assert ed.store.rowCount() == 1                                      # cùng mã: kho không nhân đôi
    ed.store.selectRow(0)
    ed.store.delete_selected()
    assert ed.store.rowCount() == 0 and not extra_store.entries()
    app.processEvents()
    view.close_plotter()


def test_pdf_with_three_tables(tmp_path):
    import re
    from jig2d3d.core.bom import ExtraRow, move_to_extra
    from jig2d3d.ui.asm_pdf import export_assembly_pdf
    _app()
    asm = load(make_dxf(tmp_path))
    asm.sets = 10
    move_to_extra(asm, "KTD1-02_Tren1_0")
    asm.extra.append(ExtraRow(qty=7, code="OC M4x8"))
    out = tmp_path / "bom.pdf"
    export_assembly_pdf(asm, str(out), "bom", ["#6fa8dc"] * len(asm.parts), 0.6)
    data = out.read_bytes()
    assert data.startswith(b"%PDF") and len(re.findall(rb"/Type\s*/Page[^s]", data)) == 1


def test_long_sections_stay_on_one_page():
    from PySide6 import QtGui
    from jig2d3d.ui.asm_pdf import M, Section, page_options
    _app()
    import os
    dev = QtGui.QPdfWriter(os.devnull)
    dev.setResolution(254)
    row = ["1", "KTD1-01", "A", "250", "165", "5", "Nhôm", "1", "10", "400 g"]
    sections = [Section("LINH KIỆN GIA CÔNG", [row] * 40), Section("BẢNG PHỤ", [row] * 40, True)]
    page = page_options(dev, sections, ("BẢN VẼ", [], []))[0]
    assert page.table.height * page.table_scale <= page.size[1] - 2 * M - page.area.height()
    assert len(page.table.cells) == 84                        # 2 tiêu đề bảng + 2 dòng cột + 80 dòng


def test_standard_parts_default_material():
    """Linh kiện tiêu chuẩn mặc định là Nhựa, riêng ốc / vít / đai ốc / lò xo là SUS304; linh kiện gia công theo mặc định chung."""
    from jig2d3d.core.assembly import default_material
    from jig2d3d.core.materials import default_name
    for name in ("lktc_daioc-M4_Z14", "lktc_oc-daubang-M4x20_Duoi2_15", "lktc_VT_M3x8_TOP_H9.65", "lktc_loxo_D5_Z3",
                 "lktc_lo-xo-nen", "lktc_DO_M3_TOP_H2.4", "lktc_bo-chot-ep_Z25", "lktc_VB_M4x20_TOP_H20_Z0"):
        assert default_material(name) == "SUS304", name
    for name in ("lktc_chankep29_Z13", "lktc_KEP2_ngan_TOP_H15", "lktc_dechotdanhuong_Z14.85", "lktc_MAG_5x2", "lktc_chotdanhuong-phi7_Z-8"):
        assert default_material(name) == "Nhựa", name
    assert default_material("KTD002122-01_Z10") == default_name()


def test_old_material_file_gets_plastic(tmp_path):
    import json
    from jig2d3d.core import materials
    path = tmp_path / "vl.json"
    path.write_text(json.dumps({"version": 1, "default": "Nhôm",
                                "materials": [{"name": "Nhôm", "density": 2.7, "color": "#c3c8cf"}]}), encoding="utf-8")
    cfg, warn = materials.load_from_file(str(path))
    assert not warn and [m.name for m in cfg.materials] == ["Nhôm", "Nhựa"]


def test_snapshot_saves_and_restores_all_sidecars(tmp_path):
    """Lưu trạng thái chép mọi file thông số của bản vẽ (mọi bộ); khôi phục ghi trả đúng như lúc lưu."""
    from jig2d3d.core import snapshot
    dxf = tmp_path / "bv.dxf"
    dxf.write_text("x")
    (tmp_path / "bv.Bo1.lapghep.json").write_text('{"_sets": 5}', encoding="utf-8")
    (tmp_path / "bv_Bo1.chiphi.json").write_text('{"a": 1}', encoding="utf-8")
    (tmp_path / "bv2.lapghep.json").write_text('{"khac": 1}', encoding="utf-8")    # bản vẽ khác: không đụng
    assert not snapshot.differs(str(dxf)) and snapshot.load_snapshot(str(dxf)) is None
    snapshot.save_snapshot(str(dxf), {"bo": "Bo1"})
    assert not snapshot.differs(str(dxf))
    (tmp_path / "bv.Bo1.lapghep.json").write_text('{"_sets": 1}', encoding="utf-8")   # lỡ đổi
    (tmp_path / "bv.boqua.json").write_text("[]", encoding="utf-8")                    # file mới sau khi lưu
    assert snapshot.differs(str(dxf))
    snap = snapshot.restore_snapshot(str(dxf))
    assert snap["giao_dien"] == {"bo": "Bo1"}
    assert (tmp_path / "bv.Bo1.lapghep.json").read_text(encoding="utf-8") == '{"_sets": 5}'
    assert not (tmp_path / "bv.boqua.json").exists() and (tmp_path / "bv2.lapghep.json").exists()
    assert snapshot.dxf_of(snapshot.snapshot_path(str(dxf))) == str(dxf)


def test_excel_lists_only_machined_parts(tmp_path):
    import openpyxl
    from jig2d3d.ui.bom_excel import export_bom_excel
    _app()
    asm = load(make_dxf(tmp_path))
    asm.sets = 10
    out = tmp_path / "bom.xlsx"
    export_bom_excel(asm, str(out))
    rows = list(openpyxl.load_workbook(out).active.iter_rows(values_only=True))
    assert rows[0] == ("Mã linh kiện", "Vật liệu", "Số lượng")
    assert [(r[0], r[2]) for r in rows[1:]] == [("KTD1-01", 10), ("KTD1-02", 20)]     # không có lktc_
    assert all(r[1] for r in rows[1:])


def test_step_fasteners_default_to_sus304(tmp_path):
    """Block 3D chưa ghi vật liệu: ốc, đai ốc, bộ chốt ép mặc định SUS304; block 3D khác vẫn để trống; vẫn đổi được."""
    from types import SimpleNamespace

    from jig2d3d.core.assembly import Assembly, apply_cad_materials, default_material
    names = ("lktc_VB_M4x12_TOP_H12_Z0", "lktc_DO_M4_LATNGUOC_TOP_H5_Z-13", "lktc_bo-chot-ep_Z25", "lktc_kep29_Z-9", "banmach_Z3")
    parts = [SimpleNamespace(block=n, model=None, mat_cad="", material=default_material(n)) for n in names]
    apply_cad_materials(Assembly(parts=parts))
    assert [p.material for p in parts] == ["SUS304"] * 3 + ["", ""]
    parts[0].mat_cad = "Nhôm"
    apply_cad_materials(Assembly(parts=parts))
    assert parts[0].material == "Nhôm"
