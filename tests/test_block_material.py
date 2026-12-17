"""Vật liệu lấy từ thuộc tính 'Vật-liệu' của block trong CAD, thắng lựa chọn đã lưu ở bảng BOM."""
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


def test_cad_material_wins_over_saved_choice(tmp_path):
    path = tmp_path / "bo.dxf"
    _doc().saveas(path)
    asm = _build(path)
    for p in asm.parts:
        p.material = "Thép"
    save_positions(asm)
    saved = json.loads((tmp_path / "bo.lapghep.json").read_text(encoding="utf-8"))
    assert list(saved) == ["A04_Tren1_3#0"]                    # vật liệu ghi trong CAD không lưu vào file
    again = {p.block: p.material for p in _build(path).parts}
    assert again["A02_Tren1_3"] == "Bakelite" and again["A04_Tren1_3"] == "Thép"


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
