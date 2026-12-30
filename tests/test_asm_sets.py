"""Mỗi khung 'lapghep' là 1 bộ lắp ráp riêng."""
import os

from jig2d3d.core.asm_sets import asm_sets, use_set
from jig2d3d.core.asm_views import export_front_view
from jig2d3d.core.assembly import build_assembly, positions_path, save_positions
from jig2d3d.core.model import JigModel

import ezdxf
from test_groups import _doc, _rect


def _two(tmp_path, names=("JIG_TRAI",), name="hai.dxf", edit=None):
    """2 khung cạnh nhau: khung trái 2 linh kiện, khung phải 3."""
    doc = _doc()                                  # khung trái: x từ -100 đến 400
    msp = doc.modelspace()
    _rect(msp, "lapghep", 600, -100, 500, 300)
    msp.add_blockref("A01_BASE", (0, 0))
    msp.add_blockref("A02_Tren1_3", (10, 10))
    msp.add_blockref("A01_BASE", (700, 0))
    msp.add_blockref("A02_Tren1_3", (710, 10))
    msp.add_blockref("A02_Tren1_3", (750, 30))
    for k, text in enumerate(names):
        msp.add_text(text, height=10).set_placement((100 + 700 * k, -130))
    if edit:
        edit(doc)
    path = tmp_path / name
    doc.saveas(path)
    return JigModel(str(path))


def test_each_frame_is_one_set(tmp_path):
    base = _two(tmp_path)
    sets = asm_sets(base)
    assert [(s.name, len(s.inserts)) for s in sets] == [("JIG_TRAI", 2), ("Bo2", 3)]
    built = [build_assembly(use_set(base, sets, k)) for k in range(2)]
    assert [len(a.parts) for a in built] == [2, 3] and not any(a.errors for a in built)
    assert [a.tag for a in built] == ["JIG_TRAI", "Bo2"]
    assert len(base.asm_inserts) == 5                           # bản gốc không bị đổi


def test_one_frame_keeps_old_behaviour(tmp_path):
    doc = _doc()
    doc.modelspace().add_blockref("A01_BASE", (0, 0))
    path = tmp_path / "mot.dxf"
    doc.saveas(path)
    base = JigModel(str(path))
    sets = asm_sets(base)
    asm = build_assembly(use_set(base, sets, 0))
    assert [s.name for s in sets] == [""] and asm.tag == "" and positions_path(asm).endswith("mot.lapghep.json")


def test_settings_are_stored_per_set(tmp_path):
    base = _two(tmp_path, ("TRAI", "PHAI"))
    sets = asm_sets(base)
    left, right = (build_assembly(use_set(base, sets, k)) for k in range(2))
    left.sets, right.sets = 3, 7
    save_positions(left)
    save_positions(right)
    assert os.path.basename(positions_path(left)) == "hai.TRAI.lapghep.json"
    assert [build_assembly(use_set(base, sets, k)).sets for k in range(2)] == [3, 7]


def test_item_code_typed_before_second_frame_stays_with_its_set(tmp_path):
    """Mã hạng mục tự ghi lúc bản vẽ còn 1 khung: thêm khung nữa thì chỉ bộ có linh kiện mang mã đó giữ lại."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    for k, code in enumerate(("KTD000111", "KTD000222")):
        _rect(msp, "lapghep", 600 * k, 0, 500, 300)
        msp.add_text(f"BO{k + 1}", height=10).set_placement((600 * k + 200, -30))
        _rect(doc.blocks.new(f"{code}-01_BASE"), "PHOI 5", 0, 0, 200, 100)
        msp.add_blockref(f"{code}-01_BASE", (600 * k + 50, 50))
    path = tmp_path / "hai.dxf"
    doc.saveas(path)
    (tmp_path / "hai.lapghep.json").write_text('{"_item": "KTD000111"}', encoding="utf-8")
    base = JigModel(str(path))
    sets = asm_sets(base)
    first, second = (build_assembly(use_set(base, sets, k)) for k in range(2))
    assert (first.item_code, second.item_code) == ("KTD000111", "")
    second.item_code = "KTD000333"                               # mỗi bộ ghi riêng, mã nào cũng được
    save_positions(second)
    assert [build_assembly(use_set(base, sets, k)).item_code for k in range(2)] == ["KTD000111", "KTD000333"]


def test_qr_typed_before_second_frame_asks_to_check(tmp_path):
    """QR gõ lúc bản vẽ còn 1 khung: thêm khung nữa thì vẫn giữ nhưng nhắc kiểm tra; lưu riêng từng bộ thì hết nhắc."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    for k, code in enumerate(("KTD000111", "KTD000222")):
        _rect(msp, "lapghep", 600 * k, 0, 500, 300)
        msp.add_text(f"BO{k + 1}", height=10).set_placement((600 * k + 200, -30))
        _rect(doc.blocks.new(f"{code}-01_BASE"), "PHOI 5", 0, 0, 200, 100)
        msp.add_blockref(f"{code}-01_BASE", (600 * k + 50, 50))
    path = tmp_path / "hai.dxf"
    doc.saveas(path)
    (tmp_path / "hai.lapghep.json").write_text('{"_qr": "QR-CU"}', encoding="utf-8")
    base = JigModel(str(path))
    sets = asm_sets(base)

    def build(k):
        return build_assembly(use_set(base, sets, k))

    def asked(asm):
        return any("Nội dung QR 'QR-CU'" in i.message for i in asm.issues)
    second = build(1)
    assert second.qr_typed == "QR-CU" and asked(second)
    second.qr_typed = "QR-2"
    save_positions(second)
    assert [build(k).qr_typed for k in range(2)] == ["QR-CU", "QR-2"] and not asked(build(1))


def test_front_view_of_one_set_does_not_disturb_other(tmp_path):
    base = _two(tmp_path, ("TRAI", "PHAI"))
    views = tmp_path / "hc.dxf"
    export_front_view(build_assembly(use_set(base, asm_sets(base), 0)), str(views))

    def paste(doc):                               # chép hình chiếu bộ trái vào bản vẽ, nâng linh kiện lên 4 mm
        for ins in ezdxf.readfile(views).modelspace().query("INSERT"):
            doc.blocks.new(ins.dxf.name)
            y = ins.dxf.insert.y + (4 if "A02" in ins.dxf.name else 0)
            doc.modelspace().add_blockref(ins.dxf.name, (ins.dxf.insert.x, y - 500))

    base = _two(tmp_path, ("TRAI", "PHAI"), "co-hc.dxf", paste)
    sets = asm_sets(base)
    left, right = (build_assembly(use_set(base, sets, k)) for k in range(2))
    assert sorted(round(p.z0, 3) for p in left.parts) == [0, 9]
    assert sorted(round(p.z0, 3) for p in right.parts) == [0, 5, 5] and not right.errors
    assert not any("hình chiếu" in i.message.lower() for i in right.issues), [i.message for i in right.issues]
