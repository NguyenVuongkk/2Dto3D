"""Người dùng tự xếp thứ tự dòng bảng BOM (kéo thả, nút Lên / Xuống) và PDF đen trắng."""
import json
import os
from unittest.mock import MagicMock

import ezdxf
import pytest
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

NAMES = ("KTD000001-02_Base", "KTD000001-03_Z5", "KTD000001-04_Z10", "KTD000002-01_Z15", "lktc_OCM3_Z20", "lktc_CHOT6_Z20")


@pytest.fixture(autouse=True)
def app():
    yield QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def draw(path, names=NAMES):
    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (900, 0), (900, 200), (0, 200)], close=True, dxfattribs={"layer": "lapghep"})
    for i, n in enumerate(names):
        w = 60 - 5 * i
        b = doc.blocks.new(n)
        b.add_lwpolyline([(0, 0), (w, 0), (w, 30), (0, 30)], close=True, dxfattribs={"layer": "PHOI 5"})
        m.add_blockref(n, (10 + 100 * i, 10))
    doc.saveas(path)
    return str(path)


def read(path):
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel
    return build_assembly(JigModel(path))


class _View:
    """Thay khung 3D: bảng chỉ cần gọi được các hàm này."""
    name = "x"
    part_clicked = hide_bar = MagicMock()

    def __getattr__(self, _):
        return lambda *a, **k: None


def editor(asm):
    from jig2d3d.ui.asm_panel import AssemblyEditor
    e = AssemblyEditor(asm, _View())
    e.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
    e.resize(1100, 900)
    e.show()
    QtWidgets.QApplication.processEvents()
    return e


def codes(asm, parts=None):
    from jig2d3d.ui.asm_pdf import bom_rows
    return [r[1] for r in bom_rows(asm, parts)]


def on_screen(table):
    return [table.item(r, 0).text() for r in range(table.rowCount())]


def drag(table, row, to, header=False):
    """Kéo bằng chuột thật: nhấn ở dòng `row`, thả ở nửa trên (to < row) hoặc nửa dưới dòng `to`."""
    view = table.verticalHeader().viewport() if header else table.viewport()
    x = 8 if header else table.columnViewportPosition(2) + 5

    def y(r, part):
        return int(table.rowViewportPosition(r) + table.rowHeight(r) * part)

    QtTest.QTest.mousePress(view, QtCore.Qt.LeftButton, pos=QtCore.QPoint(x, y(row, 0.5)))
    for part in (0.5, 0.2 if to < row else 0.8):
        at = QtCore.QPoint(x, y(to, part))
        ev = QtGui.QMouseEvent(QtCore.QEvent.MouseMove, QtCore.QPointF(at), QtCore.QPointF(view.mapToGlobal(at)),
                               QtCore.Qt.NoButton, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
        QtWidgets.QApplication.sendEvent(view, ev)
    assert table.drag.line.isVisible()
    QtTest.QTest.mouseRelease(view, QtCore.Qt.LeftButton, pos=at)
    assert not table.drag.line.isVisible()
    QtTest.QTest.qWait(20)


def test_drag_last_row_to_top_follows_into_pdf_and_is_remembered(tmp_path):
    """Kéo dòng 4 lên đầu: bảng, PDF, Excel cùng đổi; mở lại bản vẽ vẫn giữ; bảng tiêu chuẩn không bị ảnh hưởng."""
    from jig2d3d.core.bom import standard_parts
    from jig2d3d.ui.bom_excel import machined_summary
    path = draw(tmp_path / "a.dxf")
    asm = read(path)
    e = editor(asm)
    assert codes(asm) == ["KTD000001-02", "KTD000001-03", "KTD000001-04", "KTD000002-01"]
    std = codes(asm, standard_parts(asm))

    drag(e.table, 3, 0)
    want = ["KTD000002-01", "KTD000001-02", "KTD000001-03", "KTD000001-04"]
    assert codes(asm) == want and [r[0] for r in machined_summary(asm)] == want
    assert on_screen(e.table)[0] == "KTD000002-01_Z15"
    assert e.table.currentRow() == 0                                     # vẫn chọn đúng dòng vừa kéo
    assert e.table.cellWidget(0, 1) is e.table.aliases[0]                # ô nhập liệu đi theo dòng
    assert codes(asm, standard_parts(asm)) == std

    again = read(path)
    assert codes(again) == want                                          # chưa dựng bảng vẫn đúng thứ tự
    assert on_screen(editor(again).table) == on_screen(e.table)


def test_drag_by_number_column_and_down(tmp_path):
    asm = read(draw(tmp_path / "a.dxf"))
    e = editor(asm)
    drag(e.table, 0, 2, header=True)
    assert codes(asm) == ["KTD000001-03", "KTD000001-04", "KTD000001-02", "KTD000002-01"]
    drag(e.standard, 1, 0, header=True)
    assert on_screen(e.standard)[0] == "OCM3_Z20"
    assert codes(asm)[2] == "KTD000001-02"                               # xếp bảng này không làm mất thứ tự bảng kia


def test_drag_on_checkbox_does_not_untick_and_click_still_ticks(tmp_path):
    asm = read(draw(tmp_path / "a.dxf"))
    e = editor(asm)
    t = e.table
    box = QtCore.QPoint(t.columnViewportPosition(0) + 12, t.rowViewportPosition(1) + t.rowHeight(1) // 2)
    QtTest.QTest.mouseClick(t.viewport(), QtCore.Qt.LeftButton, pos=box)
    assert t.item(1, 0).checkState() == QtCore.Qt.Unchecked
    assert [t.verticalHeaderItem(r).text() for r in range(4)] == ["1", "–", "2", "3"]      # như STT của PDF
    drag(t, 0, 3)
    assert sorted(p.shown for p in asm.parts) == [False] + [True] * 5


def test_escape_cancels_drag(tmp_path):
    asm = read(draw(tmp_path / "a.dxf"))
    t = editor(asm).table
    view = t.viewport()
    at = QtCore.QPoint(5, t.rowViewportPosition(3) + 5)
    QtTest.QTest.mousePress(view, QtCore.Qt.LeftButton, pos=at)
    up = QtCore.QPoint(5, 2)
    QtWidgets.QApplication.sendEvent(view, QtGui.QMouseEvent(
        QtCore.QEvent.MouseMove, QtCore.QPointF(up), QtCore.QPointF(view.mapToGlobal(up)),
        QtCore.Qt.NoButton, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier))
    assert t.drag.line.isVisible() and QtWidgets.QApplication.overrideCursor() is not None
    QtTest.QTest.keyClick(t, QtCore.Qt.Key_Escape)
    QtTest.QTest.mouseRelease(view, QtCore.Qt.LeftButton, pos=up)
    QtTest.QTest.qWait(20)
    assert QtWidgets.QApplication.overrideCursor() is None
    assert codes(asm)[0] == "KTD000001-02" and not asm.row_order


def test_buttons_keyboard_and_back_to_auto(tmp_path):
    path = draw(tmp_path / "a.dxf")
    asm = read(path)
    e = editor(asm)
    auto = on_screen(e.table)
    e.table.selectRow(3)
    e.btn_up.click()
    e.btn_up.click()
    assert codes(asm) == ["KTD000001-02", "KTD000002-01", "KTD000001-03", "KTD000001-04"]
    QtTest.QTest.keyClick(e.table, QtCore.Qt.Key_Up, QtCore.Qt.ControlModifier)
    assert codes(asm)[0] == "KTD000002-01"
    e.btn_up.click()                                                     # đang ở đầu: không làm gì
    assert codes(asm)[0] == "KTD000002-01"
    e.table.auto_order()
    assert on_screen(e.table) == auto and not asm.row_order
    assert not os.path.exists(os.path.splitext(path)[0] + ".lapghep.json")
    e.table.move_row(3, 0)
    e.table.sort_by(0)                                                   # bấm tiêu đề cột: sắp lại theo cột, từ nhỏ đến lớn
    assert on_screen(e.table) == auto and e.table.horizontalHeader().isSortIndicatorShown()


def test_order_survives_height_change_and_new_parts(tmp_path):
    """Sửa chiều cao trong CAD (đổi tên block) không làm mất thứ tự; linh kiện mới vẽ thêm nằm cuối bảng."""
    path = draw(tmp_path / "a.dxf")
    asm = read(path)
    editor(asm).table.move_row(3, 0)
    draw(path, ("KTD000001-02_Base", "KTD000001-01_Z3", "KTD000001-03_Z6", "KTD000001-04_Z11", "KTD000002-01_Z16_H5"))
    again = read(path)
    want = ["KTD000002-01_H5", "KTD000001-02", "KTD000001-03", "KTD000001-04", "KTD000001-01"]
    assert codes(again) == want
    editor(again)
    assert codes(again) == want


def test_part_keeps_its_place_after_a_trip_to_the_extra_table(tmp_path):
    asm = read(draw(tmp_path / "a.dxf"))
    e = editor(asm)
    e.table.move_row(3, 1)
    want = codes(asm)
    e.table.selectRow(1)
    e._move_to_extra()
    e.table.move_row(2, 0)
    assert "KTD000002-01" not in codes(asm)
    e.extra._remove(asm.extra[0])
    assert sorted(codes(asm)) == sorted(want) and codes(asm)[1] == "KTD000002-01"


def test_extra_rows_reorder(tmp_path):
    from jig2d3d.core.bom import ExtraRow
    from jig2d3d.ui.asm_pdf import extra_rows
    path = draw(tmp_path / "a.dxf")
    asm = read(path)
    asm.extra = [ExtraRow(qty=n + 1, code=c) for n, c in enumerate("ABC")]
    e = editor(asm)
    drag(e.extra, 2, 0, header=True)
    assert [r[:2] for r in extra_rows(asm)] == [["1", "C"], ["2", "A"], ["3", "B"]]
    assert [w["code"].text() for w in e.extra.widgets] == ["C", "A", "B"]
    assert [r.code for r in read(path).extra] == ["C", "A", "B"]


def test_bad_saved_order_is_reported_not_crashed(tmp_path):
    path = draw(tmp_path / "a.dxf")
    with open(os.path.splitext(path)[0] + ".lapghep.json", "w", encoding="utf-8") as f:
        json.dump({"_rows": 5}, f)
    asm = read(path)
    assert codes(asm)[0] == "KTD000001-02" and any("hỏng" in i.message for i in asm.issues)


def _colors_in(pdf):
    """Có điểm nào trong trang PDF khác xám không."""
    import numpy as np
    from PySide6 import QtPdf
    d = QtPdf.QPdfDocument()
    d.load(str(pdf))
    size = d.pagePointSize(0).toSize()
    img = d.render(0, size).convertToFormat(QtGui.QImage.Format_RGB888)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())[:, :img.width() * 3]
    a = a.reshape(img.height(), img.width(), 3).astype(int)
    d.close()
    return int((a.max(axis=2) - a.min(axis=2)).max()) > 12


@pytest.mark.skipif(bool(os.environ.get("GITHUB_ACTIONS")), reason="máy build không dựng được ảnh 3D")
def test_pdf_is_black_and_white_unless_asked(tmp_path):
    from jig2d3d.ui import pdf_style
    from jig2d3d.ui.asm_panel import write_pdf
    asm = read(draw(tmp_path / "a.dxf"))
    for p in asm.parts:
        p.color = "#ff0000"
    assert not pdf_style.in_color()                                      # mặc định đen trắng
    mono, color = tmp_path / "den_trang.pdf", tmp_path / "mau.pdf"
    assert write_pdf(None, asm, str(mono), "a", 0.0) == ""
    pdf_style.set_in_color(True)
    assert write_pdf(None, asm, str(color), "a", 0.0) == ""
    assert not _colors_in(mono) and _colors_in(color)


def test_gray_keeps_brightness_order():
    from jig2d3d.ui.pdf_style import DARKEST, gray
    assert gray("#ffffff") == "#ffffff" and gray("#000000") == "#000000"
    assert gray("#ffffff", DARKEST) == "#ffffff" and int(gray("#000000", DARKEST)[1:3], 16) > 100
    assert gray("#ffff00") > gray("#0000ff")


def test_two_rows_of_the_same_block_can_be_moved(tmp_path):
    """Cùng block nhưng khác màu là 2 dòng: đổi chỗ từng văng lỗi và không lưu thứ tự."""
    path = draw(tmp_path / "a.dxf")
    doc = ezdxf.readfile(path)
    doc.modelspace().add_blockref(NAMES[1], (700, 10))
    doc.saveas(path)
    asm = read(path)
    [p for p in asm.parts if p.block == NAMES[1]][1].color = "Đỏ"
    e = editor(asm)
    e.table.selectRow(2)
    before = [id(p) for p in e.table.parts]
    e._step_row(-1)
    after = [id(p) for p in e.table.parts]
    assert after == [before[0], before[2], before[1], *before[3:]] and e.table.current_part() is e.table.parts[1]
    keys = json.load(open(os.path.splitext(path)[0] + ".lapghep.json", encoding="utf-8"))["_rows"]
    assert keys[1:3] == [f"{NAMES[1]}#1", f"{NAMES[1]}#0"]


def test_step_button_moves_the_typed_extra_row_not_another_table(tmp_path):
    from jig2d3d.core.bom import ExtraRow
    asm = read(draw(tmp_path / "a.dxf"))
    asm.extra = [ExtraRow(qty=1, code=c) for c in ("MOT", "HAI")]
    e = editor(asm)
    e.table.selectRow(2)
    order = on_screen(e.table)
    e.extra.selectRow(1)
    assert not e.table.selectionModel().selectedRows()
    e._step_row(-1)
    assert [r.code for r in e.asm.extra] == ["HAI", "MOT"] and on_screen(e.table) == order


def test_numbers_follow_the_pdf_when_material_merges_rows(tmp_path):
    names = ("KTD000001-02_Base", "KTD000001-03_Z5", "KTD000001-03_Z15", "KTD000001-04_Z10")
    path = draw(tmp_path / "a.dxf", names)
    asm = read(path)
    for p in asm.parts:                                      # 2 tấm -03 giống hình, chỉ khác chiều cao lắp
        if p.block == names[2]:
            q = next(x for x in asm.parts if x.block == names[1])
            p.verts, p.tris, p.plate, p.model, p.material = q.verts, q.tris, q.plate, q.model, "SUS304"
    e = editor(asm)

    def numbers():
        return [e.table.verticalHeaderItem(r).text() for r in range(e.table.rowCount())]
    assert numbers() == ["1", "2", "3", "4"] and len(codes(asm)) == 4
    row = next(r for r, p in enumerate(e.table.parts) if p.block == names[2])
    box = e.table.rows[row]
    box.setCurrentIndex(box.findData(e.table.parts[1].material))
    n = len(codes(asm))
    assert n == 3 and numbers()[-1] == "3"                   # PDF gộp còn 3 dòng: số trên màn hình đổi theo ngay


def _mouse(view, kind, y, buttons=QtCore.Qt.LeftButton, button=QtCore.Qt.LeftButton, x=8):
    p = QtCore.QPointF(x, y)
    QtWidgets.QApplication.sendEvent(view, QtGui.QMouseEvent(kind, p, QtCore.QPointF(view.mapToGlobal(p.toPoint())),
                                                             button, buttons, QtCore.Qt.NoModifier))


def test_drag_right_after_a_click_works(tmp_path):
    """Bấm chọn dòng rồi nhấn-kéo ngay: Qt gửi lần nhấn thứ 2 dưới dạng bấm đúp."""
    e = editor(read(draw(tmp_path / "a.dxf")))
    t, view, E = e.table, e.table.viewport(), QtCore.QEvent
    x = t.columnViewportPosition(2) + 5
    order = on_screen(t)
    _mouse(view, E.MouseButtonDblClick, t.rowViewportPosition(3) + 10, x=x)
    for y in (t.rowViewportPosition(2) + 5, 2):
        _mouse(view, E.MouseMove, y, button=QtCore.Qt.NoButton, x=x)
    _mouse(view, E.MouseButtonRelease, 2, buttons=QtCore.Qt.NoButton, x=x)
    QtWidgets.QApplication.processEvents()
    assert on_screen(t) == [order[3], *order[:3]]


def test_cancelled_drag_does_not_untick_the_part(tmp_path):
    e = editor(read(draw(tmp_path / "a.dxf")))
    t, view, E = e.table, e.table.viewport(), QtCore.QEvent
    rect = t.visualItemRect(t.item(1, 0))
    x, y = rect.x() + 14, rect.center().y()                   # ô tích
    _mouse(view, E.MouseButtonPress, y, x=x)
    _mouse(view, E.MouseMove, y + 60, button=QtCore.Qt.NoButton, x=x)
    QtTest.QTest.keyClick(t, QtCore.Qt.Key_Escape)
    _mouse(view, E.MouseMove, y, button=QtCore.Qt.NoButton, x=x)
    _mouse(view, E.MouseButtonRelease, y, buttons=QtCore.Qt.NoButton, x=x)
    QtWidgets.QApplication.processEvents()
    assert all(p.shown for p in e.asm.parts)


def test_sorting_one_table_gives_the_same_pdf_after_reopening(tmp_path):
    path = draw(tmp_path / "a.dxf")
    e = editor(read(path))
    e.standard.sort_by(0)
    e.standard.sort_by(0)                                      # giảm dần
    from jig2d3d.ui.asm_pdf import bom_sections
    now = [[r[1] for r in s.rows] for s in bom_sections(e.asm)]
    again = [[r[1] for r in s.rows] for s in bom_sections(editor(read(path)).asm)]
    assert now == again and now[1] == ["OCM3", "CHOT6"]


def test_editing_the_sorted_column_keeps_the_order_seen_on_screen(tmp_path):
    """Đang sắp theo cột Vật liệu mà đổi vật liệu 1 dòng: mở lại bản vẽ thì STT vẫn như PDF đã in."""
    from jig2d3d.ui.asm_panel import C_MAT
    path = draw(tmp_path / "a.dxf")
    e = editor(read(path))
    e.table.sort_by(C_MAT)
    box = e.table.rows[0]
    box.setCurrentIndex(box.findData("SUS304"))
    now = codes(e.asm)
    assert codes(editor(read(path)).asm) == now
