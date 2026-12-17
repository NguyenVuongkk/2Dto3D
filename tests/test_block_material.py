"""Vật liệu mặc định lấy từ thuộc tính 'Vật-liệu' của block trong CAD; chọn khác ở bảng BOM thì ghi đè."""
import json

import ezdxf

from jig2d3d.core.assembly import build_assembly, save_positions
from jig2d3d.core.block_attrs import match_material
from jig2d3d.core.model import JigModel


def _rect(blk, layer, x, y, w, h):
    blk.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True, dxfattribs={"layer": layer})


def _doc():
    doc = ezdxf.new("R2018", units=4)
    base = doc.blocks.new("A01_BASE")
    _rect(base, "PHOI 5", 0, 0, 100, 60)
    base.add_attdef("VAT-LIEU", (0, 0), dxfattribs={"prompt": "Nhập vật liệu"})
    part = doc.blocks.new("A02_Tren1_3")
    _rect(part, "PHOI 3", 0, 0, 20, 12)
    part.add_attdef("Vật-liệu", (0, 0), text="Bakelite")           # chỉ có giá trị mặc định
    pin = doc.blocks.new("A03_Tren1_3")
    _rect(pin, "PHOI 3", 0, 0, 10, 10)
    pin.add_attdef("VAT_LIEU", (0, 0), dxfattribs={"prompt": "FR4"})   # ghi ở dòng Prompt
    plain = doc.blocks.new("A04_Tren1_3")
    _rect(plain, "PHOI 3", 0, 0, 10, 10)
    msp = doc.modelspace()
    _rect(msp, "lapghep", -100, -100, 500, 300)
    msp.add_blockref("A01_BASE", (0, 0)).add_auto_attribs({"VAT-LIEU": "nhom anode den"})
    msp.add_blockref("A02_Tren1_3", (10, 10))
    msp.add_blockref("A03_Tren1_3", (40, 10))
    msp.add_blockref("A04_Tren1_3", (60, 10))
    return doc


def _build(path):
    return build_assembly(JigModel(str(path)))


def test_match_material_ignores_accents_and_case():
    assert match_material("NHÔM ANODE ĐEN") == "Nhôm anode đen"
    assert match_material("durostone(xanh)") == "Durostone (xanh)"
    assert match_material("POM") is None


def test_material_from_block_attribute(tmp_path):
    path = tmp_path / "bo.dxf"
    _doc().saveas(path)
    asm = _build(path)
    mats = {p.block: p.material for p in asm.parts}
    assert mats == {"A01_BASE": "Nhôm anode đen", "A02_Tren1_3": "Bakelite",
                    "A03_Tren1_3": "FR4", "A04_Tren1_3": "Nhôm"}
    cad = {p.block: p.mat_cad for p in asm.parts}
    assert cad["A04_Tren1_3"] == "" and cad["A02_Tren1_3"] == "Bakelite"


def test_table_choice_overrides_cad_until_cad_changes(tmp_path):
    """CAD chỉ là mặc định: chọn khác trên bảng thì lưu và dùng; sửa chữ trong CAD thì lại theo CAD."""
    path = tmp_path / "bo.dxf"
    doc = _doc()
    doc.saveas(path)
    asm = _build(path)
    for p in asm.parts:
        if p.block in ("A01_BASE", "A04_Tren1_3"):
            p.material = "Thép"
    save_positions(asm)
    saved = json.loads((tmp_path / "bo.lapghep.json").read_text(encoding="utf-8"))
    assert saved["A01_BASE#0"] == {"material": "Thép", "cad": "nhom anode den"}
    again = {p.block: p.material for p in _build(path).parts}
    assert again["A01_BASE"] == "Thép" and again["A04_Tren1_3"] == "Thép" and again["A02_Tren1_3"] == "Bakelite"
    for ins in doc.modelspace().query("INSERT"):
        if ins.dxf.name == "A01_BASE":
            ins.get_attrib("VAT-LIEU").dxf.text = "FR4"          # sửa trong CAD sau khi đã chọn trên bảng
    doc.saveas(path)
    assert next(p for p in _build(path).parts if p.block == "A01_BASE").material == "FR4"


def test_material_from_other_insert_of_same_block(tmp_path):
    """Bản trong cụm ở khung lắp ghép để trống: lấy theo bản chèn cùng tên ở khung bản vẽ (ngoài lapghep)."""
    doc = ezdxf.new("R2018", units=4)
    blk = doc.blocks.new("KTD000001-02_Z5")
    _rect(blk, "PHOI 3", 0, 0, 20, 12)
    blk.add_attdef("Vật-liệu", (0, 0))
    base = doc.blocks.new("KTD000001-01_BASE")
    _rect(base, "PHOI 5", 0, 0, 100, 60)
    base.add_attdef("Vật-liệu", (0, 0))
    grp = doc.blocks.new("CUM")
    grp.add_blockref("KTD000001-01_BASE", (0, 0)).add_auto_attribs({"Vật-liệu": ""})
    grp.add_blockref("KTD000001-02_Z5", (10, 10)).add_auto_attribs({"Vật-liệu": ""})
    msp = doc.modelspace()
    _rect(msp, "lapghep", -100, -100, 500, 300)
    msp.add_blockref("CUM", (0, 0))
    msp.add_blockref("KTD000001-02_Z5", (1000, 0)).add_auto_attribs({"Vật-liệu": "FR4"})   # bản ở khung bản vẽ
    path = tmp_path / "bo.dxf"
    doc.saveas(path)
    asm = _build(path)
    mats = {p.block: p.material for p in asm.parts}
    assert mats == {"KTD000001-02_Z5": "FR4", "KTD000001-01_BASE": ""}      # KTD chưa ghi: để trống, không tự gán
    assert any("chưa ghi thuộc tính Vật-liệu" in i.message and "KTD000001-01_BASE" in i.message for i in asm.issues)


def test_conflicting_material_inserts_warned(tmp_path):
    doc = _doc()
    doc.modelspace().add_blockref("A02_Tren1_3", (1000, 0)).add_auto_attribs({"Vật-liệu": "FR4"})
    doc.modelspace().add_blockref("A02_Tren1_3", (1100, 0)).add_auto_attribs({"Vật-liệu": "Bakelite"})
    path = tmp_path / "bo.dxf"
    doc.saveas(path)
    assert any("A02_Tren1_3" in i.message and "khác nhau" in i.message for i in _build(path).issues)


def test_unknown_cad_material_kept_and_warned(tmp_path):
    doc = _doc()
    for ins in doc.modelspace().query("INSERT"):
        if ins.dxf.name == "A01_BASE":
            ins.get_attrib("VAT-LIEU").dxf.text = "POM"
    path = tmp_path / "bo.dxf"
    doc.saveas(path)
    asm = _build(path)
    base = next(p for p in asm.parts if p.block == "A01_BASE")
    assert base.material == "POM" and base.mass_g > 0
    assert any("Vật liệu 'POM'" in i.message for i in asm.issues)


def test_material_attribute_inside_group_block(tmp_path):
    doc = _doc()
    grp = doc.blocks.new("CUM")
    grp.add_blockref("A02_Tren1_3", (10, 10)).add_auto_attribs({"Vật-liệu": "SUS304"})
    doc.modelspace().add_blockref("CUM", (0, 0))
    path = tmp_path / "bo.dxf"
    doc.saveas(path)
    mats = sorted(p.material for p in _build(path).parts if p.block == "A02_Tren1_3")
    assert mats == ["Bakelite", "SUS304"]
