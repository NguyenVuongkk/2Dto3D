"""Cửa sổ Thiết kế 2D: tab, dòng lệnh, nút, lưu / đóng."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import ezdxf
import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from jig2d3d import i18n
from jig2d3d.core.draft.command import REGISTRY, Ask
from jig2d3d.core.draft.document import Draft
from jig2d3d.ui.draft import window as wd
from jig2d3d.ui.draft.command_line import question
from jig2d3d.ui.icons import icons_dir

Qt = QtCore.Qt
CTRL = Qt.ControlModifier


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def cs(app, monkeypatch):
    """Cửa sổ đang hiện; `bao` ghi các hộp cảnh báo, `tra_loi` là nút bấm ở hộp hỏi lưu."""
    bao = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda _, tieu_de, chu: bao.append(chu))
    win = wd.DraftWindow(None, QtCore.QSettings())
    win.bao, win.tra_loi, win.hoi = bao, None, []

    def bam(box):
        win.hoi.append(box.text())
        nut = next(b for b in box.buttons() if b.text() == win.tra_loi)
        monkeypatch.setattr(box, "clickedButton", lambda: nut)
        return 0
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", bam)
    win.show()
    win.activateWindow()
    app.processEvents()
    yield win
    assert all(s.canvas.fault is None for s in win.sheets)
    win.tra_loi = "Không lưu"
    win.close()
    win.deleteLater()
    app.processEvents()


def go(win, *dong):
    """Gõ từng dòng vào ô gõ rồi Enter."""
    win.line.input.setFocus()
    for chu in dong:
        QTest.keyClicks(win.line.input, chu) if chu.isascii() else win.line.input.insert(chu)
        QTest.keyClick(win.line.input, Qt.Key_Return)


def phim(win, key, mod=Qt.NoModifier):
    QTest.keyClick(win.line.input, key, mod)


def lich_su(win):
    return win.line.history.toPlainText()


def loai(win):
    return [e.dxftype() for e in win.draft.entities()]


def luu_o(monkeypatch, fn):
    dem = []
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a: dem.append(a) or (str(fn), ""))
    return dem


def file_dxf(tmp_path, ten="a.dxf", phien_ban="R2010"):
    doc = ezdxf.new(phien_ban)
    doc.modelspace().add_line((0, 0), (50, 20))
    fn = str(tmp_path / ten)
    doc.saveas(fn)
    return fn


# ---------------------------------------------------------------- gõ lệnh

def test_go_lenh(cs):
    go(cs, "L", "0,0", "10,0", "")
    line, = cs.draft.entities()
    assert line.dxf.end.isclose((10, 0)) and cs.sheet.runner.ask is None
    go(cs, "Ẽ")
    assert cs.sheet.runner.running.key == "EXTEND" and cs.acts["EXTEND"].isChecked()


def test_space_nhu_enter_tru_luc_hoi_chu(cs):
    cs.line.input.setFocus()
    QTest.keyClicks(cs.line.input, "dt 0,0 3 0 ")
    assert cs.sheet.runner.ask.kind == "text"
    QTest.keyClicks(cs.line.input, "tam A1")
    QTest.keyClick(cs.line.input, Qt.Key_Return)
    assert cs.draft.entities()[0].dxf.text == "tam A1"


def test_chu_dau_tu_khung_ve_vao_o_go(cs):
    cs.canvas.setFocus()
    QTest.keyClick(cs.canvas, Qt.Key_L)
    assert cs.line.input.text().upper() == "L" and cs.line.input.hasFocus()
    phim(cs, Qt.Key_Backspace)                              # Unikey sửa chữ bằng phím lùi
    assert cs.line.input.text() == ""


def test_lenh_sai_va_go_sai_thi_hoi_lai(cs):
    go(cs, "khongco")
    assert "Không có lệnh 'khongco'." in lich_su(cs) and cs.sheet.runner.ask is None
    go(cs, "L", "abc")
    assert "Hãy gõ toạ độ x,y" in lich_su(cs) and cs.sheet.runner.ask.text == "Điểm đầu"
    assert cs.line.label.text() == "Điểm đầu:"


def test_loi_hoi():
    assert question(Ask("point", "Điểm tiếp theo", ("C", "U"))) == "Điểm tiếp theo [C/U]:"
    assert question(Ask("number", "Góc trải (độ)", default=360.0)) == "Góc trải (độ) <360>:"


def test_enter_trong_lap_lai_lenh(cs):
    go(cs, "C", "0,0", "5", "")
    assert cs.sheet.runner.running.key == "CIRCLE"


def test_esc(cs):
    go(cs, "L", "0,0")
    cs.line.input.insert("12")
    phim(cs, Qt.Key_Escape)
    assert cs.sheet.runner.ask is None and cs.line.input.text() == "" and cs.line.label.text() == "Lệnh:"


def test_phim_chuyen_cho_khung_ve(cs):
    go(cs, "REC", "0,0", "10,10")
    phim(cs, Qt.Key_F3)
    phim(cs, Qt.Key_F8)
    assert not cs.canvas.osnap and cs.canvas.ortho
    assert not cs.osnap_button.isChecked() and cs.ortho_button.isChecked()
    phim(cs, Qt.Key_A, CTRL)
    assert len(cs.canvas.selection) == 1
    phim(cs, Qt.Key_Delete)
    assert not cs.draft.entities()
    phim(cs, Qt.Key_Z, CTRL)
    assert loai(cs) == ["LWPOLYLINE"]
    phim(cs, Qt.Key_Z, CTRL)
    phim(cs, Qt.Key_Y, CTRL)
    assert loai(cs) == ["LWPOLYLINE"]


def test_ctrl_z_giua_lenh(cs):
    go(cs, "L", "0,0", "10,0")
    phim(cs, Qt.Key_Z, CTRL)
    assert not cs.draft.entities() and cs.sheet.runner.ask is None


def test_mui_ten_goi_lai(cs):
    go(cs, "C", "0,0", "5")
    phim(cs, Qt.Key_Up)
    phim(cs, Qt.Key_Up)
    assert cs.line.input.text() == "0,0"
    phim(cs, Qt.Key_Down)
    phim(cs, Qt.Key_Down)
    assert cs.line.input.text() == ""


# ---------------------------------------------------------------- nút

def test_nut_lenh(cs):
    cs.acts["LINE"].trigger()
    assert cs.acts["LINE"].isChecked() and cs.sheet.runner.running.key == "LINE"
    cs.acts["CIRCLE"].trigger()
    assert cs.acts["CIRCLE"].isChecked() and not cs.acts["LINE"].isChecked()
    QTest.keyClick(cs.canvas, Qt.Key_Escape)
    assert not cs.acts["CIRCLE"].isChecked()


def test_moi_lenh_ve_sua_co_nut_va_bieu_tuong(cs):
    co = {k for _, keys in wd.BARS for k in keys}
    assert {c.key for c in REGISTRY.values() if c.group in ("Vẽ", "Sửa")} <= co
    for a in cs.acts.values():
        assert not a.icon().isNull(), a.text()
    assert all(os.path.exists(os.path.join(icons_dir(), f"dr_{k.lower()}.svg")) for k in co)


def test_nut_bat_diem(cs):
    cs.osnap_button.click()
    assert not cs.canvas.osnap
    cs.ortho_button.click()
    assert cs.canvas.ortho


def test_toa_do(cs):
    cs.canvas.moved.emit(1.5, -2)
    assert cs.where.text() == "1.500, -2.000"


# ---------------------------------------------------------------- file, tab

def test_ctrl_s(cs, tmp_path, monkeypatch):
    fn = tmp_path / "moi.dxf"
    dem = luu_o(monkeypatch, fn)
    go(cs, "C", "0,0", "5")
    assert cs.tabs.tabText(0) == "banve1.dxf *"
    cs.acts["save"].trigger()
    assert cs.tabs.tabText(0) == "moi.dxf" and len(ezdxf.readfile(fn).modelspace()) == 1
    go(cs, "C", "0,0", "6")
    assert cs.tabs.tabText(0) == "moi.dxf *" and cs.windowTitle().endswith("moi.dxf *")
    cs.acts["save"].trigger()
    assert len(dem) == 1 and len(ezdxf.readfile(fn).modelspace()) == 2


def test_luu_them_duoi_dxf(cs, tmp_path, monkeypatch):
    luu_o(monkeypatch, tmp_path / "ten.v2")
    assert cs.save() and (tmp_path / "ten.v2.dxf").exists()


def test_bo_hop_luu(cs, monkeypatch):
    luu_o(monkeypatch, "")
    assert not cs.save() and cs.draft.path is None


def test_luu_loi(cs, tmp_path, monkeypatch):
    cs.open_path(file_dxf(tmp_path))
    go(cs, "C", "0,0", "5")

    def hong(*_):
        raise PermissionError(13, "x", cs.draft.path)
    monkeypatch.setattr(Draft, "save", hong)
    assert not cs.save()
    assert "Không ghi được file" in cs.bao[0] and cs.tabs.tabText(0) == "a.dxf *"


def test_mo_file(cs, tmp_path):
    fn = file_dxf(tmp_path)
    assert cs.open_path(fn) and len(cs.sheets) == 1         # thay bản trống
    cs.new_file()
    assert len(cs.sheets) == 2
    assert cs.open_path(fn.upper() if os.name == "nt" else fn)
    assert len(cs.sheets) == 2 and cs.draft.path == fn      # đang mở thì chuyển sang tab đó


def test_mo_khong_thay_ban_dang_ve(cs, tmp_path):
    go(cs, "C", "0,0", "5")
    cs.open_path(file_dxf(tmp_path))
    assert len(cs.sheets) == 2


def test_mo_loi(cs, tmp_path):
    fn = tmp_path / "hong.dxf"
    fn.write_text("khong phai dxf", encoding="utf-8")
    assert not cs.open_path(str(fn)) and not cs.open_path(str(tmp_path / "khong_co.dxf"))
    assert cs.bao[0].startswith("Không đọc được file DXF.") and "Không còn thấy file" in cs.bao[1]
    assert len(cs.sheets) == 1


def test_bao_len_doi(cs, tmp_path):
    cs.open_path(file_dxf(tmp_path, phien_ban="R12"))
    assert "File này là đời R12, khi lưu sẽ thành đời R2010." in lich_su(cs)


def test_luu_de_len_file_o_tab_khac(cs, tmp_path, monkeypatch):
    fn = file_dxf(tmp_path)
    cs.open_path(fn)
    cs.new_file()
    go(cs, "C", "0,0", "5")
    luu_o(monkeypatch, fn)
    assert not cs.save() and "đang mở ở tab khác" in cs.bao[0]
    assert ezdxf.readfile(fn).modelspace()[0].dxftype() == "LINE"


def test_dong_chua_luu(cs, tmp_path, monkeypatch):
    go(cs, "C", "0,0", "5")
    cs.tra_loi = "Huỷ"
    assert not cs.close() and cs.isVisible() and loai(cs) == ["CIRCLE"]
    assert cs.hoi == ["Bản vẽ banve1.dxf chưa lưu. Lưu lại không?"]
    cs.tra_loi = "Lưu"
    luu_o(monkeypatch, "")                                  # bỏ hộp chọn tên: coi như huỷ
    assert not cs.close_sheet(cs.sheet)
    fn = tmp_path / "x.dxf"
    luu_o(monkeypatch, fn)
    assert cs.close_sheet(cs.sheet) and fn.exists()
    assert len(cs.sheets) == cs.tabs.count() == 1 and not cs.draft.entities()       # luôn còn 1 bản trống


def test_dong_giua_lenh_van_hoi(cs):
    go(cs, "PL", "0,0", "10,0")
    cs.tra_loi = "Không lưu"
    assert cs.close_sheet(cs.sheet) and len(cs.hoi) == 1


def test_dong_cua_so(cs):
    bao = []
    cs.closed.connect(lambda: bao.append(1))
    assert cs.close() and bao == [1] and cs.hoi == []


def test_moi_tab_giu_lenh_rieng(cs):
    go(cs, "L", "0,0")
    cs.new_file()
    assert cs.line.label.text() == "Lệnh:" and not cs.acts["LINE"].isChecked()
    cs.tabs.setCurrentIndex(0)
    assert cs.line.label.text() == "Điểm tiếp theo [U]:" and cs.acts["LINE"].isChecked()


def test_keo_tha(cs, tmp_path, app):
    mime = QtCore.QMimeData()
    mime.setUrls([QtCore.QUrl.fromLocalFile(file_dxf(tmp_path)), QtCore.QUrl.fromLocalFile(str(tmp_path / "b.txt"))])
    vao = QtGui.QDragEnterEvent(QtCore.QPoint(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    app.sendEvent(cs, vao)
    assert vao.isAccepted()
    app.sendEvent(cs, QtGui.QDropEvent(QtCore.QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
    app.processEvents()
    assert cs.tabs.tabText(0) == "a.dxf"


# ---------------------------------------------------------------- chép dán

def test_chep_giua_tab(cs):
    go(cs, "REC", "10,10", "30,20")
    phim(cs, Qt.Key_A, CTRL)
    phim(cs, Qt.Key_C, CTRL)
    cs.new_file()
    cs.line.input.setFocus()
    phim(cs, Qt.Key_V, CTRL)
    go(cs, "100,100")
    e, = cs.draft.entities()
    assert min(p[:2] for p in e.get_points()) == (100, 100)
    phim(cs, Qt.Key_Z, CTRL)
    assert not cs.draft.entities()


def test_dan_block_trung_ten(cs):
    for r in (2, 3):
        cs.new_file()
        cs.draft.doc.blocks.new("P1").add_circle((0, 0), r)
        with cs.draft.step("t"):
            cs.draft.add("INSERT", {"name": "P1", "insert": (0, 0)})
        cs.canvas.refresh()
    phim(cs, Qt.Key_A, CTRL)
    phim(cs, Qt.Key_C, CTRL)
    cs.tabs.setCurrentIndex(cs.tabs.currentIndex() - 1)
    phim(cs, Qt.Key_V, CTRL)
    go(cs, "o")
    assert [e.dxf.name for e in cs.draft.entities()] == ["P1", "P1_2"]
    assert "bản dán đổi tên thành 'P1_2'" in lich_su(cs)


def test_ctrl_v_luc_hoi_chu_thi_dan_chu(cs, app):
    app.clipboard().setText("KTD000001")
    go(cs, "DT", "0,0", "3", "0")
    cs.canvas.setFocus()
    cs.acts["PASTECLIP"].trigger()
    assert cs.line.input.text() == "KTD000001" and cs.sheet.runner.ask.kind == "text"


# ---------------------------------------------------------------- ngôn ngữ, màn hình chính

def test_doi_ngon_ngu(cs):
    try:
        i18n.set_lang("zh")
        cs.apply_lang()
        assert cs.line.label.text() == "命令：" and cs.acts["LINE"].toolTip() == "直线 (L)"
        go(cs, "khongco")
        assert "没有命令 'khongco'。" in lich_su(cs)
        cs.acts["LINE"].trigger()
        assert cs.line.label.text() == "指定起点:"
    finally:
        i18n.set_lang("vi")


def test_nut_mo(app, tmp_path):
    from jig2d3d.ui.main_window import MainWindow
    main = MainWindow()
    main.act_draft.trigger()
    app.processEvents()
    first = main._draft
    assert first is not None and first.isVisible()
    main.open_draft()
    assert main._draft is first and len(first.sheets) == 1
    main.close()
    assert main._draft is None
    main.deleteLater()


def test_mo_ban_ve_dang_xem(app, tmp_path):
    from jig2d3d.ui.main_window import MainWindow
    main, fn = MainWindow(), file_dxf(tmp_path)
    main.model = type("M", (), {"path": fn})()
    main.open_draft()
    win = main._draft
    assert win.draft.path == fn
    win.new_file()
    main.open_draft()                                       # bấm lại: ở nguyên tab đang vẽ
    assert win.draft.path is None
    main.model = None
    main.close()
    main.deleteLater()


def test_go_luc_dang_o_lich_su(cs):
    cs.line.history.setFocus()
    QTest.keyClick(cs.line.history, Qt.Key_L)
    assert cs.line.input.text().upper() == "L" and cs.line.input.hasFocus()
