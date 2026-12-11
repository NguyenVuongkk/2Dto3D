"""Khung 'xuatbanve': chỉ xử lý những bản vẽ nằm trong khung."""
import datetime

import ezdxf

from jig2d3d import i18n
from jig2d3d.core.batch import export_notes, find_parts, part_model, select_parts
from jig2d3d.core.model import JigModel
from jig2d3d.core.rules import parse_layer

TODAY = datetime.date(2026, 12, 11)


def rect(space, layer, x, y, w, h, closed=True):
    space.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=closed,
                         dxfattribs={"layer": layer})


def text(msp, s, x, y):
    msp.add_text(s, height=5, dxfattribs={"insert": (x, y)})


def load(tmp_path, doc):
    p = tmp_path / "tong.dxf"
    doc.saveas(p)
    return JigModel(str(p))


def three_parts():
    """3 linh kiện A, B, C xếp ngang, mỗi cái 100×80, cách nhau 50."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    for i, name in enumerate("ABC"):
        rect(msp, "PHOI 5", i * 150, 0, 100, 80)
        text(msp, name, i * 150 + 45, -12)
    return doc, msp


def test_layer_name():
    for n in ("xuatbanve", "XUATBANVE", "Xuất bản vẽ", "xuat ban ve"):
        assert parse_layer(n).kind == "XUAT"


def test_no_frame_exports_everything(tmp_path):
    doc, _ = three_parts()
    m = load(tmp_path, doc)
    assert not m.export_marked
    assert [p.name for p in find_parts(m)] == ["A", "B", "C"]
    assert export_notes(m, select_parts(m)) == []


def test_only_parts_inside_frame(tmp_path):
    doc, msp = three_parts()
    rect(msp, "xuatbanve", 140, -30, 270, 130)       # bao B và C
    m = load(tmp_path, doc)
    sel = select_parts(m)
    assert [p.name for p in sel.parts] == ["B", "C"] and [p.index for p in sel.parts] == [1, 2]
    assert sel.outside == 1 and not sel.crossing
    assert "2" in export_notes(m, sel)[0] and "1" in export_notes(m, sel)[0]


def test_errors_outside_frame_are_ignored(tmp_path):
    doc, msp = three_parts()
    rect(msp, "F2", 20, 20, 30, 30, closed=False)    # nét hở trong A (ngoài khung)
    rect(msp, "F2", 170, 20, 30, 30)                 # hốc tốt trong B
    rect(msp, "xuatbanve", 140, -30, 120, 130)
    m = load(tmp_path, doc)
    (part,) = find_parts(m)
    assert not part_model(m, part).errors


def test_crossing_part_is_reported_not_exported(tmp_path):
    doc, msp = three_parts()
    rect(msp, "xuatbanve", -20, -30, 220, 130)       # bao A, cắt ngang B
    m = load(tmp_path, doc)
    sel = select_parts(m)
    assert [p.name for p in sel.parts] == ["A"] and sel.crossing == ["B"] and sel.outside == 1
    assert any("B" in line and "⚠" in line for line in export_notes(m, sel))


def test_name_text_just_outside_frame_still_used(tmp_path):
    doc, msp = three_parts()
    rect(msp, "xuatbanve", 145, -5, 110, 90)         # chữ "B" ở y=-12 nằm ngoài khung
    assert [p.name for p in find_parts(load(tmp_path, doc))] == ["B"]


def test_dated_names_numbered_within_frame(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    for i in range(3):
        rect(msp, "PHOI 5", i * 150, 0, 100, 80)
    rect(msp, "xuatbanve", 290, -10, 120, 100)
    assert [p.name for p in find_parts(load(tmp_path, doc), TODAY)] == ["20261211_01"]


def test_several_frames_are_combined(tmp_path):
    doc, msp = three_parts()
    rect(msp, "xuatbanve", -10, -20, 120, 110)
    rect(msp, "xuatbanve", 290, -20, 120, 110)
    assert [p.name for p in find_parts(load(tmp_path, doc))] == ["A", "C"]


def test_empty_frame(tmp_path):
    doc, msp = three_parts()
    rect(msp, "xuatbanve", 1000, 1000, 50, 50)
    m = load(tmp_path, doc)
    sel = select_parts(m)
    assert not sel.parts and export_notes(m, sel) == ["Khung 'xuatbanve' chưa có bản vẽ nào."]


def test_open_frame_exports_nothing(tmp_path):
    doc, msp = three_parts()
    rect(msp, "xuatbanve", -10, -20, 500, 110, closed=False)
    m = load(tmp_path, doc)
    sel = select_parts(m)
    assert m.export_marked and not sel.parts
    assert "chưa khép kín" in export_notes(m, sel)[0]


def test_frame_drawn_with_lines_or_as_block(tmp_path):
    doc, msp = three_parts()
    c = [(-10, -20), (110, -20), (110, 90), (-10, 90)]
    for a, b in zip(c, c[1:] + c[:1]):
        msp.add_line(a, b, dxfattribs={"layer": "xuatbanve"})
    assert [p.name for p in find_parts(load(tmp_path, doc))] == ["A"]

    doc, msp = three_parts()
    rect(doc.blocks.new("xuatbanve"), "0", 140, -20, 120, 110)
    msp.add_blockref("xuatbanve", (0, 0))
    assert [p.name for p in find_parts(load(tmp_path, doc))] == ["B"]


def _with_assembly(frame):
    """3 linh kiện + 1 khung lắp ghép ở y = 200..300; frame = (x, y, w, h) của khung xuất."""
    doc, msp = three_parts()
    for name, th in (("T_BASE", 10), ("T_Tren1_0", 5)):
        rect(doc.blocks.new(name), f"PHOI {th}", 0, 0, 50, 50)
    rect(msp, "lapghep", 0, 200, 200, 100)
    msp.add_blockref("T_BASE", (75, 225))
    msp.add_blockref("T_Tren1_0", (85, 235))
    rect(msp, "xuatbanve", *frame)
    return doc


def test_assembly_inside_frame(tmp_path):
    # khung xuất đồng tâm với khung lắp ghép: không được bị đếm là "đối tượng lạ" trong khung lắp ghép
    m = load(tmp_path, _with_assembly((-10, 190, 220, 120)))
    assert len(m.asm_inserts) == 2 and m.asm_loose == 0 and not m.asm_skipped
    assert find_parts(m) == []


def test_assembly_outside_frame_is_skipped(tmp_path):
    m = load(tmp_path, _with_assembly((-10, -20, 120, 110)))
    assert m.asm_inserts == [] and m.asm_skipped == 1
    assert [p.name for p in find_parts(m)] == ["A"]      # block lắp ghép cũng không bị đếm là linh kiện
    assert any("lapghep" in line for line in export_notes(m, select_parts(m)))


def test_notes_translated(tmp_path):
    doc, msp = three_parts()
    rect(msp, "xuatbanve", -20, -30, 220, 130)
    m = load(tmp_path, doc)
    i18n.set_lang("zh")
    try:
        lines = export_notes(m, select_parts(m))
    finally:
        i18n.set_lang("vi")
    assert lines and not any("khung" in line for line in lines)
