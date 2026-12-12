"""Bảng linh kiện lắp ghép (GD14): mã bản vẽ dài đọc trọn, không có thanh cuộn ngang."""
from __future__ import annotations

import ezdxf
from PySide6 import QtGui, QtWidgets

NAMES = [("KTD00215-PLATE-BASE-A12_BASE", 10, 200, 150),
         ("KTD00215-PLATE-UPPER-A13_Tren1_0", 5, 150, 100),
         ("KTD00215-SUPPORT-LOWER-7_Duoi1_0", 4, 150, 120)]


def test_part_table_shows_full_codes(tmp_path):
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui.asm_panel import PartTable
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    doc = ezdxf.new()
    msp = doc.modelspace()
    for n, t, w, h in NAMES:
        b = doc.blocks.new(n)
        b.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True, dxfattribs={"layer": f"PHOI {t}"})
    msp.add_lwpolyline([(0, 500), (900, 500), (900, 900), (0, 900)], close=True, dxfattribs={"layer": "lapghep"})
    for i, (n, *_r) in enumerate(NAMES):
        msp.add_blockref(n, (20 + 8 * i, 520 + 8 * i))
    p = tmp_path / "a.dxf"
    doc.saveas(p)
    t = PartTable(build_assembly(JigModel(str(p))))
    t.resize(t.needed_width(), 300)
    t.show()
    app.processEvents()
    f = QtGui.QFont("Segoe UI")
    f.setPixelSize(13)
    fm = QtGui.QFontMetrics(f)
    for r, part in enumerate(t.parts):
        assert t.columnWidth(0) >= fm.horizontalAdvance(part.block)        # không bị cắt thành "…"
    assert not t.horizontalScrollBar().isVisible()
    assert t.columnWidth(4) < 70 and t.columnWidth(5) < 100                # Cấp, Khe thu gọn


def test_part_table_groups_same_parts(tmp_path):
    """Linh kiện cùng tên gộp 1 dòng, cột SL ghi tổng; đổi vật liệu áp cho cả nhóm."""
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui.asm_panel import PartTable
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    doc = ezdxf.new()
    b = doc.blocks.new("NAM5x2_Duoi1_0.6")
    b.add_lwpolyline([(0, 0), (5, 0), (5, 2), (0, 2)], close=True, dxfattribs={"layer": "PHOI 0.6"})
    b = doc.blocks.new("BASE_10")
    b.add_lwpolyline([(0, 0), (80, 0), (80, 60), (0, 60)], close=True, dxfattribs={"layer": "PHOI 10"})
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (200, 0), (200, 100), (0, 100)], close=True, dxfattribs={"layer": "lapghep"})
    m.add_blockref("BASE_10", (10, 10))
    for i in range(4):
        m.add_blockref("NAM5x2_Duoi1_0.6", (20 + i * 8, 20))
    p = tmp_path / "g.dxf"
    doc.saveas(p)
    asm = build_assembly(JigModel(str(p)))
    t = PartTable(asm)
    assert t.rowCount() == 2
    qty = {t.item(r, 0).text(): t.item(r, 2).text() for r in range(2)}
    assert qty["NAM5x2_Duoi1_0.6"] == "4" and qty["BASE_10"] == "1"


def test_part_table_check_hides_group(tmp_path):
    """Bỏ tích 1 dòng: cả nhóm bị ẩn khỏi bản dùng để xuất (PDF / STEP), khối lượng giảm."""
    from PySide6 import QtCore
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui.asm_panel import PartTable
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    doc = ezdxf.new()
    for n, w in (("A_BASE", 80), ("B_Tren1_0", 30)):
        b = doc.blocks.new(n)
        b.add_lwpolyline([(0, 0), (w, 0), (w, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (300, 0), (300, 100), (0, 100)], close=True, dxfattribs={"layer": "lapghep"})
    m.add_blockref("A_BASE", (10, 10))
    m.add_blockref("B_Tren1_0", (150, 10))
    p = tmp_path / "s.dxf"
    doc.saveas(p)
    asm = build_assembly(JigModel(str(p)))
    t = PartTable(asm)
    hits = []
    t.shown_changed.connect(lambda: hits.append(1))
    full = asm.mass_g
    t.item(0, 0).setCheckState(QtCore.Qt.Unchecked)
    assert hits and len(asm.only_shown().parts) == 1 and asm.only_shown().mass_g < full


def test_part_table_sort_by_header(tmp_path):
    """Bấm tiêu đề cột: sắp dòng theo cột đó (ô chọn đi theo dòng), bấm lại thì đảo chiều."""
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui.asm_panel import C_MASS, PartTable
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    doc = ezdxf.new()
    for n, w in (("P10_BASE", 80), ("P2_Tren1_0", 30)):
        b = doc.blocks.new(n)
        b.add_lwpolyline([(0, 0), (w, 0), (w, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (300, 0), (300, 100), (0, 100)], close=True, dxfattribs={"layer": "lapghep"})
    m.add_blockref("P10_BASE", (10, 10))
    m.add_blockref("P2_Tren1_0", (150, 10))
    p = tmp_path / "s.dxf"
    doc.saveas(p)
    t = PartTable(build_assembly(JigModel(str(p))))
    names = lambda: [t.item(r, 0).text() for r in range(t.rowCount())]
    t.sort_by(0)
    assert names() == ["P2_Tren1_0", "P10_BASE"]          # số trong tên so theo giá trị
    assert t.rows[0][0].currentData() == "TREN"
    t.sort_by(0)
    assert names() == ["P10_BASE", "P2_Tren1_0"]
    t.sort_by(C_MASS)
    assert names() == ["P2_Tren1_0", "P10_BASE"]
