"""Tự bắt lỗi bản vẽ lắp: block vắt mép khung 'lapghep', chèn trùng, KTD thiếu Vật-liệu."""
import ezdxf

from jig2d3d.core.assembly import build_assembly
from jig2d3d.core.model import JigModel

BASE = "KTD100001-01_BASE"
TOP = "KTD100001-02_Tren1_0"


def _rect(blk, layer, x, y, w, h):
    blk.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True, dxfattribs={"layer": layer})


def _doc(hole_dx=0.0, material=True):
    """Tấm nền 100x60 có lỗ ren Ø2.5, tấm trên 30x30 có lỗ thoát Ø3.4 đặt đúng tâm (lệch hole_dx)."""
    doc = ezdxf.new("R2018", units=4)
    base = doc.blocks.new(BASE)
    _rect(base, "PHOI 5", 0, 0, 100, 60)
    base.add_circle((50, 30), 1.25, dxfattribs={"layer": "THR"})
    top = doc.blocks.new(TOP)
    _rect(top, "PHOI 3", 0, 0, 30, 30)
    top.add_circle((15 + hole_dx, 15), 1.7, dxfattribs={"layer": "THR"})
    if material:
        for b in (base, top):
            b.add_attdef("Vat-lieu", (0, 0), text="Nhom")
    msp = doc.modelspace()
    _rect(msp, "lapghep", -50, -50, 300, 200)
    msp.add_blockref(BASE, (0, 0))
    msp.add_blockref(TOP, (35, 15))
    return doc


def _issues(tmp_path, doc):
    path = tmp_path / "bo.dxf"
    doc.saveas(path)
    return [i.message for i in build_assembly(JigModel(str(path))).issues]


def test_clean_assembly_has_none_of_the_new_warnings(tmp_path):
    msgs = _issues(tmp_path, _doc())
    assert not [m for m in msgs if any(k in m for k in ("lệch tâm", "chèn trùng", "mép khung", "Vật-liệu"))]


def test_offset_holes_are_not_reported(tmp_path):
    """Người dùng không muốn báo lỗ lệch tâm (2026-12-25)."""
    msgs = _issues(tmp_path, _doc(hole_dx=0.6))
    assert len(msgs) == len(_issues(tmp_path, _doc())) and not any("Lỗ" in m or "tâm" in m for m in msgs)


def test_duplicate_insert_reported(tmp_path):
    doc = _doc()
    doc.modelspace().add_blockref(TOP, (35, 15))
    assert any(f"Block '{TOP}' bị chèn trùng 2 lần" in m for m in _issues(tmp_path, doc))


def test_ktd_without_material_reported(tmp_path):
    msgs = _issues(tmp_path, _doc(material=False))
    assert any(m.startswith("2 linh kiện KTD chưa ghi thuộc tính Vật-liệu") for m in msgs)


def test_block_across_frame_edge_reported(tmp_path):
    doc = _doc()
    other = doc.blocks.new("KTD100001-03_Tren1_0")
    _rect(other, "PHOI 3", 0, 0, 40, 20)
    doc.modelspace().add_blockref("KTD100001-03_Tren1_0", (220, 20))     # thò ra mép phải, tâm vẫn trong khung
    doc.modelspace().add_blockref("KTD100001-03_Tren1_0", (-80, 20))     # tâm ngoài khung, thân vắt vào
    msgs = _issues(tmp_path, doc)
    assert any("lòi ra ngoài mép khung" in m for m in msgs)
    assert any("KHÔNG được tính vào bộ lắp ghép" in m for m in msgs)
