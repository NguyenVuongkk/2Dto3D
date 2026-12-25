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
    from jig2d3d.ui.asm_panel import C_MASS, C_MAT, PartTable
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
    assert t.cellWidget(0, C_MAT) is t.rows[0]           # ô vật liệu đi theo dòng
    t.sort_by(0)
    assert names() == ["P10_BASE", "P2_Tren1_0"]
    t.sort_by(C_MASS)
    assert names() == ["P2_Tren1_0", "P10_BASE"]


def test_card_and_assembly_table_share_material_and_color(tmp_path, monkeypatch):
    """Đổi vật liệu / màu ở thẻ linh kiện thì bảng lắp ghép đổi theo, và ngược lại."""
    from PySide6 import QtCore
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.batch import find_parts
    from jig2d3d.core.materials import default_name
    from jig2d3d.core.model import JigModel
    from jig2d3d.core.part_colors import PART_COLORS
    from jig2d3d.core.solid import PART_DENSITY
    from jig2d3d.ui import asm_panel, batch_dialog
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    ini = str(tmp_path / "s.ini")                      # không đụng tới cài đặt thật của máy
    real = QtCore.QSettings
    monkeypatch.setattr(batch_dialog.QtCore, "QSettings", lambda *a: real(ini, real.IniFormat))
    doc = ezdxf.new()
    for n, w, h in (("A_BASE", 80, 60), ("B_Tren1_0", 30, 20)):
        b = doc.blocks.new(n)
        b.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True, dxfattribs={"layer": "PHOI 5"})
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (300, 0), (300, 100), (0, 100)], close=True, dxfattribs={"layer": "lapghep"})
    m.add_blockref("A_BASE", (10, 10))
    m.add_blockref("B_Tren1_0", (150, 10))
    m.add_blockref("B_Tren1_0", (0, 300))              # bản vẽ riêng ngoài khung -> thẻ tên theo block
    m.add_lwpolyline([(100, 300), (180, 300), (180, 360), (100, 360)], close=True,
                     dxfattribs={"layer": "PHOI 5"})   # hình giống A_BASE nhưng không phải block
    p = tmp_path / "s.dxf"
    doc.saveas(p)
    base = JigModel(str(p))
    job = batch_dialog.BuildJob(base, find_parts(base))
    job.run()
    asm = build_assembly(base)
    dlg = batch_dialog.BatchDialog(None, "s", job.result, asm)
    linked = {card.b.part.name: [q.block for q in links] for card, links in zip(dlg.cards, dlg.links)}
    assert sorted(linked.values()) == [["A_BASE"], ["B_Tren1_0"]]

    k = next(k for k, links in enumerate(dlg.links) if links[0].block == "B_Tren1_0")
    card, part = dlg.cards[k], dlg.links[k][0]
    row = dlg.editor.table.parts.index(part)
    box = dlg.editor.table.rows[row]
    other = next(n for n in PART_DENSITY if n != default_name())
    card.b.material = other                            # như khi chọn trong cửa sổ phóng to
    dlg._push(card, "material")
    assert part.material == other and box.currentData() == other
    card.color.set_color(PART_COLORS[3])
    card.color.changed.emit(PART_COLORS[3])
    assert part.color == PART_COLORS[3]

    box.setCurrentIndex(box.findData(""))              # đổi ở bảng -> thẻ đổi theo
    assert card.b.material == ""

    # 3 nút xuất tách riêng ở hàng dưới cùng; khung 3D không còn nút xuất / chi phí / khung bản vẽ
    calls = []
    monkeypatch.setattr(asm_panel, "ask_export_pdf", lambda parent, a, name, explode, open_after, current: calls.append(("pdf", explode)))
    monkeypatch.setattr(asm_panel, "ask_export_views", lambda parent, a: calls.append("views"))
    dlg.view.sl.setValue(40)
    dlg.btn_pdf.click()
    dlg.btn_views.click()
    assert calls == [("pdf", 0.4), "views"] and dlg.result() == 0       # không đóng cửa sổ
    texts = {b.text() for b in dlg.view.findChildren(QtWidgets.QPushButton)}
    assert not texts & {"Nhập thời gian gia công", "Kiểm tra chi phí", "Xuất khung bản vẽ", "Xem trước bản vẽ in",
                        "Xuất bản vẽ lắp ráp PDF", "Cài đặt khung…"}
    assert dlg.export_plan() == ([], asm)                               # có bộ lắp ghép: chỉ xuất bản lắp ráp
    head = [dlg.editor.table.horizontalHeaderItem(c).text() for c in range(dlg.editor.table.columnCount())
            if not dlg.editor.table.isColumnHidden(c)]
    assert head == ["Linh kiện", "Tên thay thế", "SL", "SL tổng", "Vật liệu", "Khối lượng"]
    dlg.btn_step.click()
    assert dlg.result() == QtWidgets.QDialog.Accepted


def test_ktd_codes_first_and_pdf_follows_table(tmp_path):
    """Mặc định mã KTD đứng trước theo số; PDF đi theo thứ tự bảng; thứ tự đã sắp được nhớ theo file DXF."""
    from jig2d3d.core.assembly import build_assembly, save_positions
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui.asm_panel import PartTable
    from jig2d3d.ui.asm_pdf import bom_rows
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    names = ["CHANCAOSU_Duoi2_0", "CHOT3X15_Chot_6", "KTD1-10_Duoi1_0", "KTD1-01_Base", "KTD1-02_Tren1_0"]
    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (900, 0), (900, 100), (0, 100)], close=True, dxfattribs={"layer": "lapghep"})
    for i, n in enumerate(names):
        b = doc.blocks.new(n)
        w = 20 + 5 * i
        b.add_lwpolyline([(0, 0), (w, 0), (w, 30), (0, 30)], close=True, dxfattribs={"layer": "PHOI 5"})
        m.add_blockref(n, (10 + 100 * i, 10))
    p = tmp_path / "o.dxf"
    doc.saveas(p)
    asm = build_assembly(JigModel(str(p)))

    def codes():
        return [r[1] for r in bom_rows(asm)]

    want = ["KTD1-01", "KTD1-02", "KTD1-10", "CHANCAOSU", "CHOT3X15"]
    assert codes() == want
    t = PartTable(asm)
    assert [q.named.code for q in t.parts] == want
    t.sort_by(0)                                              # cột tên: KTD vẫn ở trên
    assert [q.named.code for q in t.parts] == want
    t.sort_by(0)
    flipped = ["KTD1-10", "KTD1-02", "KTD1-01", "CHOT3X15", "CHANCAOSU"]
    assert [q.named.code for q in t.parts] == flipped and codes() == flipped
    save_positions(asm)
    again = build_assembly(JigModel(str(p)))
    assert again.sort == (0, True)
    assert [q.named.code for q in PartTable(again).parts] == flipped


def test_issue_list_three_rows_and_zoom(tmp_path):
    """Cảnh báo cao tối đa 3 dòng; phóng to thì chiếm hết cột bên phải; hết cảnh báo thì tự thu về."""
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel, Issue
    from jig2d3d.ui.asm_panel import AssemblyEditor, AssemblyView
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    doc = ezdxf.new()
    doc.blocks.new("A_BASE").add_lwpolyline([(0, 0), (80, 0), (80, 60), (0, 60)], close=True, dxfattribs={"layer": "PHOI 5"})
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (300, 0), (300, 100), (0, 100)], close=True, dxfattribs={"layer": "lapghep"})
    m.add_blockref("A_BASE", (10, 10))
    p = tmp_path / "s.dxf"
    doc.saveas(p)
    asm = build_assembly(JigModel(str(p)))
    asm.issues = [Issue("warning", f"thử {k}") for k in range(10)]
    view = AssemblyView(asm, "x")
    ed = AssemblyEditor(asm, view)
    ed.resize(700, 700)
    ed.show()
    app.processEvents()
    row = ed.issues.sizeHintForRow(0)
    assert 3 * row <= ed.issues.height() < 4 * row
    ed.btn_zoom.click()
    app.processEvents()
    assert ed.body.isHidden() and ed.issues.height() > 600
    ed.btn_zoom.click()
    app.processEvents()
    assert not ed.body.isHidden() and ed.issues.height() < 4 * row
    ed.btn_zoom.click()
    asm.issues = []
    ed.refresh()
    assert not ed.body.isHidden() and ed.issue_box.isHidden()
    ed.close()
    view.close_plotter()
