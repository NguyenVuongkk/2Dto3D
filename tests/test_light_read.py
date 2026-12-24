"""Đọc nhanh bản vẽ lắp ghép có mạch in (core/light_read.py): phải ra đúng kết quả như đọc bình thường."""
import random

import ezdxf
import pytest

from jig2d3d.core import light_read
from jig2d3d.core.assembly import build_assembly
from jig2d3d.core.model import JigModel


@pytest.fixture(autouse=True)
def few(monkeypatch):
    monkeypatch.setattr(light_read, "MIN_LINES", 20)


def draw(path, frame="lapghep", version="R2010", plate=False):
    """1 bộ lắp ghép + nhiều nét mạch in đủ kiểu, có nét nằm trong khung, có nét khác thường phải để ezdxf đọc."""
    rnd = random.Random(1)
    doc = ezdxf.new(version)
    m = doc.modelspace()
    for i, n in enumerate(("KTD000001-01_Base", "KTD000001-02_Z5")):
        b = doc.blocks.new(n)
        b.add_lwpolyline([(0, 0), (60 - i * 20, 0), (60 - i * 20, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
        b.add_lwpolyline([(5, 5), (9, 5), (9, 9)], close=True, dxfattribs={"layer": "MACH_IN"})
        m.add_blockref(n, (10 + 100 * i, 10))
    m.add_lwpolyline([(0, 0), (300, 0), (300, 100), (0, 100)], close=True, dxfattribs={"layer": frame})
    if plate:
        m.add_lwpolyline([(1000, 0), (1200, 0), (1200, 100), (1000, 100)], close=True, dxfattribs={"layer": "PHOI 6"})
        m.add_circle((1050, 50), 5, dxfattribs={"layer": "F2"})
    for k in range(60):
        x, y = (1000 + rnd.random() * 190, rnd.random() * 90) if k % 2 else (rnd.random() * 280, rnd.random() * 90)
        pts = [(x + rnd.random() * 9, y + rnd.random() * 9) for _ in range(rnd.randint(2, 7))]
        m.add_lwpolyline(pts, close=k % 3 == 0, dxfattribs={"layer": ("MACH_IN", "PHA TREN", "覆铜")[k % 3], "color": k % 7,
                                                            "elevation": k % 2, "const_width": 0.1})
    lay = {"layer": "MACH_IN"}
    m.add_lwpolyline([(1010, 10), (1020, 10), (1020, 10), (1030, 20)], dxfattribs=lay)                # đỉnh trùng
    m.add_lwpolyline([(1010, 10), (1020, 10), (1010, 10)], close=True, dxfattribs=lay)                # đã khép sẵn
    m.add_lwpolyline([(1010, 30, 0, 0, 0.5), (1020, 30, 0, 0, 0)], dxfattribs=lay)                    # có cung
    m.add_lwpolyline([(-1040, 50), (-1050, 50)], dxfattribs={**lay, "extrusion": (0, 0, -1)})         # lật gương
    e = m.add_lwpolyline([(1060, 60), (1070, 60)], dxfattribs=lay)
    doc.appids.new("MAY_KHAC")
    e.set_xdata("MAY_KHAC", [(1000, "0"), (1000, "LWPOLYLINE")])                                      # chữ giống mã DXF
    m.add_line((1000, 5), (1100, 5), dxfattribs=lay)
    m.add_text("0", dxfattribs={**lay, "insert": (1010, 80)})
    doc.saveas(path)
    return str(path)


def shapes(m):
    return {n: sorted((s.closed, s.pts.tolist(), repr(s.segs)) for s in v) for n, v in m.shapes.items() if v}


def summary(m):
    return ([(i.level, i.message) for i in m.issues], {n: (i.count, i.total, i.rule.kind) for n, i in m.layers.items()},
            m.asm_loose, [e.dxf.name for e in m.asm_inserts], shapes(m))


@pytest.mark.parametrize("version", ("R2000", "R2010"))
@pytest.mark.parametrize("plate", (True, False))
def test_same_result_as_normal_reading(tmp_path, version, plate):
    p = draw(tmp_path / "a.dxf", version=version, plate=plate)
    slow, fast = JigModel(p), JigModel(p, light=True)
    n = 61 if version == "R2010" else 41          # R2000 ghi tên layer 覆铜 bằng mã \\U+…: để ezdxf tự đọc
    assert not slow.partial and fast.partial and len(fast._light.layer) == n
    assert len(fast.doc.modelspace()) == len(slow.doc.modelspace()) - n
    assert summary(fast) == summary(slow) and slow.asm_loose > 10
    a, b = build_assembly(slow), build_assembly(fast)
    assert [(q.block, q.z0, q.lift, q.volume) for q in a.parts] == [(q.block, q.z0, q.lift, q.volume) for q in b.parts]
    assert [i.message for i in a.issues] == [i.message for i in b.issues]


def test_parts_outside_the_frame_are_still_checked_with_all_lines(tmp_path):
    """Linh kiện rời ngoài khung vẫn được báo 'có N nét … không nhận dạng' đúng số nét."""
    from jig2d3d.core.batch import part_model, select_parts
    p = draw(tmp_path / "a.dxf", plate=True)
    got = []
    for light in (False, True):
        m = JigModel(p, light=light, auto_analyze=False)
        parts = select_parts(m).parts
        got.append([[(i.level, i.message) for i in part_model(m, q).issues] for q in parts])
    assert got[0] == got[1] and any("không nhận dạng" in t for _, t in got[0][0])


def test_not_used_without_frame_or_with_edited_layers(tmp_path):
    p = draw(tmp_path / "a.dxf", frame="KHAC_THUONG")
    assert not JigModel(p, light=True).partial
    p = draw(tmp_path / "b.dxf")
    rule = JigModel(p).rule("MACH_IN")
    assert not JigModel(p, light=True, overrides={"MACH_IN": rule}).partial


def test_rules_changed_reads_everything_again(tmp_path):
    p = draw(tmp_path / "a.dxf", plate=True)
    m = JigModel(p, light=True)
    m.reparse_rules()
    assert not m.partial and summary(m) == summary(JigModel(p))


def test_single_part_drawing_keeps_every_line_for_the_2d_view(tmp_path):
    """Có khung nhưng không có block nào trong khung: mở như 1 linh kiện, bản vẽ 2D phải đủ nét."""
    from PySide6 import QtWidgets
    from jig2d3d.ui.main_window import MainWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    p = draw(tmp_path / "a.dxf", plate=True)
    doc = ezdxf.readfile(p)
    for e in list(doc.modelspace().query("INSERT")):
        doc.modelspace().delete_entity(e)
    doc.saveas(p)
    w = MainWindow()
    m, sel = w._read_drawing(p)
    assert not m.partial and m.plate is not None and len(sel.parts) == 1
    assert len(m.doc.modelspace()) == len(ezdxf.readfile(p).modelspace())
    w.close()
    app.processEvents()
