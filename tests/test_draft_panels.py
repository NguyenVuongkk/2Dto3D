"""Bảng layer và bảng thuộc tính của Thiết kế 2D."""
import math

import ezdxf
import pytest
from PySide6 import QtCore, QtWidgets
from PySide6.QtTest import QTest

from jig2d3d import i18n
from jig2d3d.core.draft.document import Draft
from jig2d3d.core.draft.props import LayerCount, props_of, set_prop
from jig2d3d.ui.draft.color_pick import ColorMenu
from jig2d3d.ui.draft.layer_panel import COLOR, COUNT, CURRENT, EYE, NAME
from test_draft_window import app, cs, file_dxf, go, lich_su  # noqa: F401

Qt = QtCore.Qt


def ve(win, kind="LINE", layer="0", **attribs):
    attribs = attribs or {"start": (0, 0), "end": (10, 0)}
    with win.draft.step("vẽ"):
        e = win.draft.add(kind, {"layer": layer, **attribs})
    win.after()
    return e


def chon(win, *es):
    win.canvas.selection[:] = es
    win.after()
    QtWidgets.QApplication.processEvents()                  # ô vừa tạo phải hiện ra rồi mới nhận được bàn phím


def dong(win, ten):
    return next(k for k, r in enumerate(win.layers.rows) if r.name == ten)


def bam(win, ten, cot, dup=False):
    t = win.layers.table
    cho = t.visualItemRect(t.item(dong(win, ten), cot)).center()
    QTest.mouseClick(t.viewport(), Qt.LeftButton, pos=cho)
    if dup:
        QTest.mouseDClick(t.viewport(), Qt.LeftButton, pos=cho)


def nhap(o, chu):
    QTest.keyClicks(o, chu) if chu.isascii() else o.insert(chu)         # QTest sập khi gõ chữ có dấu


def sua(win, khoa, chu, phim=Qt.Key_Return):
    o = win.props.fields[khoa]
    o.setFocus()
    assert o.hasFocus()
    o.selectAll()
    nhap(o, chu)
    if phim:
        QTest.keyClick(o, phim)


def so(win, khoa):
    return win.props.fields[khoa].value()


def tra_loi(monkeypatch, nut):
    hoi = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a: hoi.append(a[2]) or nut)
    return hoi


@pytest.fixture
def lop(cs):
    for ten in ("PHOI 6", "F2", "F10"):
        cs.draft.add_layer(ten)
    cs.after()
    return cs


# ---------------------------------------------------------------- bảng layer

def test_danh_sach_va_so_net(lop):
    a = ve(lop, layer="F2")
    ve(lop, layer="F2")
    dem = lambda: {r.name: r.count for r in lop.layers.rows}
    assert [r.name for r in lop.layers.rows if r.name[0] in "FP"] == ["F2", "F10", "PHOI 6"]
    assert dem()["F2"] == 2 and lop.layers.table.item(dong(lop, "F2"), COUNT).text() == "2"
    with lop.draft.step("x"):
        lop.draft.change(a)
        a.dxf.layer = "f10"                                 # tên layer trong DXF không phân biệt hoa thường
    lop.after()
    assert (dem()["F2"], dem()["F10"]) == (1, 1)
    lop.run("UNDO")
    assert (dem()["F2"], dem()["F10"]) == (2, 0)
    lop.run("UNDO")
    assert dem()["F2"] == 1


def test_dem_lai_khop_dem_tu_dau():
    d = Draft.new()
    dem = LayerCount(d)
    with d.step("x"):
        es = [d.add("POINT", {"location": (k, 0)}) for k in range(5)]
    dem.rows()
    with d.step("x"):
        d.remove(es[0])
        new = d.add("POINT", {"location": (0, 0)})
        d.remove(new)                                       # vừa thêm vừa xoá giữa 2 lần đếm
    d.add_layer("A")
    assert dem.rows() == LayerCount(d).rows() and next(r.count for r in dem.rows() if r.name == "0") == 4


def test_tat_layer_hoan_tac(lop):
    e = ve(lop, layer="F2")
    chon(lop, e)
    bam(lop, "F2", EYE)
    assert not lop.canvas.selection and lop.sheet.ctx.space.pick((5, 0), 1) is None
    assert lop.sheet.title and lop.draft.dirty
    lop.run("UNDO")
    assert lop.sheet.ctx.space.pick((5, 0), 1) is e and lop.layers.rows[dong(lop, "F2")].on


def test_tat_layer_hien_hanh_phai_hoi(lop, monkeypatch):
    bam(lop, "F2", NAME, dup=True)
    assert lop.draft.layer == "F2" and "F2" in lop.layers.now.text()
    hoi = tra_loi(monkeypatch, QtWidgets.QMessageBox.No)
    bam(lop, "F2", EYE)
    assert len(hoi) == 1 and lop.layers.rows[dong(lop, "F2")].on
    tra_loi(monkeypatch, QtWidgets.QMessageBox.Yes)
    bam(lop, "F2", EYE)
    assert not lop.layers.rows[dong(lop, "F2")].on


def test_bam_dup_con_mat_khong_doi_layer(lop):
    bam(lop, "F2", EYE, dup=True)
    assert lop.draft.layer == "0"


def test_doi_layer_giua_lenh(lop):
    go(lop, "L", "0,0")
    bam(lop, "F2", NAME, dup=True)
    go(lop, "10,0", "")
    assert [e.dxf.layer for e in lop.draft.entities()] == ["F2"]


def test_layer_dong_bang(lop):
    lop.draft.set_layer("F2", frozen=True)
    lop.after()
    bam(lop, "F2", NAME, dup=True)
    assert lop.draft.layer == "0" and "đóng băng" in lich_su(lop)
    bam(lop, "F2", EYE)
    r = lop.layers.rows[dong(lop, "F2")]
    assert r.on and not r.frozen


def test_doi_mau_layer(lop):
    bam(lop, "F2", COLOR)
    menu, = lop.layers.findChildren(ColorMenu)
    o = menu.palette_
    QTest.mouseClick(o, Qt.LeftButton, pos=o.cell(1).center())
    assert lop.layers.rows[dong(lop, "F2")].rgb == (255, 0, 0)
    assert {o.at(o.cell(k).center()) for k in range(1, 256)} == set(range(1, 256))      # đủ 255 màu, không đè nhau


def test_them_layer(lop, monkeypatch):
    go_ten = iter(["F2", "a<b", " THR "])
    cu = []
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", lambda *a, text="", **k: cu.append(text) or (next(go_ten), True))
    lop.layers.filter.setText("phoi")
    lop.layers.add_button.click()
    assert len(lop.bao) == 2 and "F2" in lop.bao[0] and "a<b" in lop.bao[1]
    assert cu == ["", "F2", "a<b"]                          # gõ lại thì còn chữ cũ để sửa
    assert lop.draft.find_layer("THR") and not lop.layers.table.isRowHidden(dong(lop, "THR"))
    lop.run("UNDO")
    assert "THR" not in [r.name for r in lop.layers.rows]


def test_loc(lop):
    nhap(lop.layers.filter, "phôi")
    hien = [r.name for k, r in enumerate(lop.layers.rows) if not lop.layers.table.isRowHidden(k)]
    assert hien == ["PHOI 6"]
    QTest.keyClick(lop.layers.filter, Qt.Key_Escape)
    assert not lop.layers.filter.text() and lop.canvas.hasFocus()


def test_bam_bang_xong_go_lenh_duoc_ngay(lop):
    lop.line.input.setFocus()
    bam(lop, "F2", CURRENT, dup=True)
    assert lop.line.input.hasFocus()
    lop.canvas.setFocus()
    bam(lop, "F2", COUNT)
    assert lop.canvas.hasFocus()


def test_doi_tab_doi_bang(lop):
    lop.new_file()
    assert "F2" not in [r.name for r in lop.layers.rows]
    lop.tabs.setCurrentIndex(0)
    assert "F2" in [r.name for r in lop.layers.rows]


# ---------------------------------------------------------------- bảng thuộc tính

def test_doi_layer_5_net_1_buoc(lop):
    es = [ve(lop, start=(0, k), end=(9, k)) for k in range(5)]
    chon(lop, *es)
    assert not lop.props.fields and lop.props.layer.currentText() == "0"
    lop.props.set_layer("F2")
    assert {e.dxf.layer for e in es} == {"F2"} and lop.props.layer.currentText() == "F2"
    lop.run("UNDO")
    assert {e.dxf.layer for e in es} == {"0"}


def test_nhieu_layer_nhieu_mau(lop):
    a, b = ve(lop), ve(lop, layer="F2", start=(0, 0), end=(1, 1), color=1)
    chon(lop, a, b)
    assert lop.props.layer.currentIndex() == -1 and lop.props.color.text() == "Nhiều màu"
    lop.props.set_color(3)
    assert (a.dxf.color, b.dxf.color, lop.props.color.text()) == (3, 3, "3")
    lop.props.set_color(256)
    assert lop.props.color.text() == "Theo layer"


def test_sua_ban_kinh(cs):
    e = ve(cs, "CIRCLE", center=(1, 2), radius=5)
    chon(cs, e)
    assert (so(cs, "r"), so(cs, "d")) == ("5", "10")
    sua(cs, "r", "6")
    assert e.dxf.radius == 6 and so(cs, "d") == "12" and cs.canvas.hasFocus()
    sua(cs, "d", "7")
    assert e.dxf.radius == 3.5
    cs.run("UNDO")
    cs.run("UNDO")
    assert e.dxf.radius == 5


@pytest.mark.parametrize("chu", ["abc", "", "0", "-3"])
def test_so_sai_tra_lai_so_cu(cs, chu):
    e = ve(cs, "CIRCLE", center=(0, 0), radius=5)
    chon(cs, e)
    o = cs.props.fields["r"]
    truoc = cs.draft.rev
    o.setFocus()
    o.selectAll()
    QTest.keyClick(o, Qt.Key_Delete)
    QTest.keyClicks(o, chu)
    QTest.keyClick(o, Qt.Key_Return)
    assert e.dxf.radius == 5 and so(cs, "r") == "5" and lich_su(cs) and cs.draft.rev == truoc


def test_esc_va_khong_sua_gi(cs):
    e = ve(cs, "CIRCLE", center=(0, 0), radius=5.123456789)
    chon(cs, e)
    truoc = cs.draft.rev
    sua(cs, "r", "8", Qt.Key_Escape)
    sua(cs, "r", "5.1235")                                  # gõ lại đúng số đang hiện: không được làm tròn nét
    assert e.dxf.radius == 5.123456789 and cs.draft.rev == truoc


def test_tab_sang_o_ke(cs):
    e = ve(cs)
    chon(cs, e)
    sua(cs, "x1", "3", Qt.Key_Tab)
    assert e.dxf.start.x == 3 and cs.props.fields["y1"].hasFocus()
    QTest.keyClicks(cs.props.fields["y1"], "4")             # Tab tới là bôi đen sẵn, gõ đè
    QTest.keyClick(cs.props.fields["y1"], Qt.Key_Tab)
    assert e.dxf.start.y == 4


def test_bam_net_khac_khi_dang_go(cs):
    """Số đang gõ dở là của nét cũ, không được ghi sang nét mới hay mất."""
    a = ve(cs, "CIRCLE", center=(0, 0), radius=5)
    b = ve(cs, "CIRCLE", center=(50, 0), radius=5)
    cs.canvas.fit()
    chon(cs, a)
    sua(cs, "r", "6", None)
    QTest.mouseClick(cs.canvas, Qt.LeftButton, pos=cs.canvas.to_screen((50, 5)).toPoint())
    assert (a.dxf.radius, b.dxf.radius) == (6, 5) and b in cs.canvas.selection


def test_dang_go_ma_luu_chay_lenh_doi_tab(cs, tmp_path):
    e = ve(cs, "CIRCLE", center=(0, 0), radius=5)
    cs.draft.save(str(tmp_path / "a.dxf"))
    chon(cs, e)
    sua(cs, "r", "6", None)
    cs.save()
    assert ezdxf.readfile(tmp_path / "a.dxf").modelspace()[0].dxf.radius == 6
    sua(cs, "r", "7", None)
    cs.run("MOVE")
    assert e.dxf.radius == 7
    assert not cs.props.fields or not cs.props.fields["r"].isEnabled()
    cs.sheet.runner.cancel()
    chon(cs, e)
    sua(cs, "r", "8", None)
    cu = cs.draft
    cs.new_file()
    assert e.dxf.radius == 8 and cu.dirty and not cs.draft.entities()


def test_layer_khoa_thi_mo(lop):
    e = ve(lop, "CIRCLE", layer="F2", center=(0, 0), radius=5)
    lop.draft.set_layer("F2", locked=True)
    chon(lop, e)
    assert not any(o.isEnabled() for o in (lop.props.layer, lop.props.color, lop.props.fields["r"]))
    g = ve(lop)
    chon(lop, e, g)
    lop.props.set_color(2)
    assert g.dxf.color == 2 and e.dxf.color == 256 and "Bỏ qua 1 nét" in lich_su(lop)


def test_chuyen_sang_layer_tat(lop):
    e = ve(lop)
    lop.draft.set_layer("F2", on=False)
    chon(lop, e)
    lop.props.set_layer("F2")
    assert e.dxf.layer == "F2" and not lop.canvas.selection and "đang ẩn" in lich_su(lop)


def test_chu(cs):
    e = ve(cs, "TEXT", insert=(0, 0), height=3, text="A1")
    chon(cs, e)
    sua(cs, "text", "tấm B 2")
    sua(cs, "height", "4")
    assert (e.dxf.text, e.dxf.height) == ("tấm B 2", 4)
    with cs.draft.step("x"):
        m = cs.draft.add("MTEXT", {"insert": (0, 9), "char_height": 3}, text=r"{\fArial|b0;mot}\Phai\\Pba")
    chon(cs, m)
    o = cs.props.fields["text"]
    assert o.value() == "{\\fArial|b0;mot}\nhai\\\\Pba"
    o.setFocus()
    o.moveCursor(o.textCursor().MoveOperation.End)
    QTest.keyClick(o, Qt.Key_Return)
    QTest.keyClicks(o, "bon")
    assert m.text.endswith("Pba")                           # Enter mới chỉ xuống dòng
    QTest.keyClick(o, Qt.Key_Return, Qt.ControlModifier)
    assert m.text == r"{\fArial|b0;mot}\Phai\\Pba\Pbon" and cs.canvas.hasFocus()


def test_net_la_va_block_khong_hong(cs, tmp_path):
    doc = ezdxf.new()
    doc.blocks.new("lk").add_line((0, 0), (5, 5))
    msp = doc.modelspace()
    msp.add_blockref("lk", (0, 0))
    msp.add_ellipse((0, 0), (5, 0), 0.5)
    msp.add_line((0, 0, 0), (1, 1, 5))
    msp.add_spline([(0, 0), (1, 2), (3, 0)])
    msp.add_hatch().paths.add_polyline_path([(0, 0), (1, 0), (1, 1)])
    doc.saveas(tmp_path / "a.dxf")
    cs.open_path(str(tmp_path / "a.dxf"))
    for e in cs.draft.entities():
        chon(cs, e)
        assert cs.props.title.text()
    chon(cs, cs.draft.entities()[0])
    assert so(cs, "name") == "lk"


def test_tieng_trung(lop):
    chon(lop, ve(lop))
    try:
        i18n.set_lang("zh")
        lop.apply_lang()
        assert lop.props.title.text() == "直线" and lop.layers.table.horizontalHeaderItem(NAME).text() == "图层名称"
        assert lop.props.form.itemAt(2, QtWidgets.QFormLayout.LabelRole).widget().text() == "起点 X"
    finally:
        i18n.set_lang("vi")
        lop.apply_lang()


# ---------------------------------------------------------------- số đo cung (phần lõi)

@pytest.mark.parametrize("lat", [1, -1])
def test_cung_sua_goc(lat):
    """Nét bị lật (extrusion z = -1) cũng đọc và ghi theo góc nhìn thấy trên bản vẽ."""
    d = Draft.new()
    with d.step("x"):
        e = d.add("ARC", {"center": (0, 0), "radius": 5, "start_angle": 30, "end_angle": 90, "extrusion": (0, 0, lat)})
    cu = {p.key: p.value for p in props_of(e)}
    with d.step("x"):
        set_prop(d, e, "b", 200)
    moi = {p.key: p.value for p in props_of(e)}
    assert moi["a"] == pytest.approx(cu["a"]) and moi["b"] == pytest.approx(200)
    assert moi["length"] == pytest.approx(5 * math.radians((200 - cu["a"]) % 360))
    with pytest.raises(ValueError), d.step("x"):
        set_prop(d, e, "a", 200)
    assert props_of(e)[4].value == pytest.approx(cu["a"])


def test_ctrl_z_trong_o_so(cs):
    """Ô vừa nhận số: Ctrl+Z hoàn tác nét. Đang gõ dở: chỉ hoàn tác chữ trong ô."""
    e = ve(cs)
    chon(cs, e)
    sua(cs, "x1", "3", Qt.Key_Tab)
    o = cs.props.fields["y1"]
    QTest.keyClicks(o, "4")
    QTest.keyClick(o, Qt.Key_Z, Qt.ControlModifier)
    assert e.dxf.start.x == 3 and o.value() == "0"
    QTest.keyClick(o, Qt.Key_Escape)
    o.setFocus()
    QTest.keyClick(o, Qt.Key_Z, Qt.ControlModifier)
    assert e.dxf.start.x == 0 and so(cs, "x1") == "0"


def test_chon_lai_layer_mau_cu_khong_them_buoc(lop):
    e = ve(lop)
    chon(lop, e)
    truoc = lop.draft.mark()
    lop.props.set_layer("0")
    lop.props.set_color(256)
    assert lop.draft.mark() == truoc


def test_khong_chuyen_duoc_thi_khong_bao_da_chuyen(lop):
    e = ve(lop, layer="F2")
    lop.draft.set_layer("F2", locked=True)
    lop.draft.set_layer("F10", on=False)
    chon(lop, e)
    lop.props.set_layer("F10")
    assert e.dxf.layer == "F2" and "vừa chuyển" not in lich_su(lop) and lop.props.layer.currentText() == "F2"
