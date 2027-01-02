"""Lưu dự phòng, khôi phục sau khi sập, và file bị sửa từ bên ngoài ở Thiết kế 2D."""
import os
import subprocess
import sys
from pathlib import Path

import ezdxf
import pytest
from PySide6 import QtCore, QtWidgets

from jig2d3d import i18n
from jig2d3d.core.draft.document import Draft
from jig2d3d.ui.draft import autosave as au
from jig2d3d.ui.draft import window as wd
from test_draft_window import app, cs, file_dxf, go, loai, luu_o  # noqa: F401

LAU = au.EVERY + 1


def co_file(duoi=".dxf"):
    return sorted(Path(au.folder()).glob("*" + duoi))


def cho(win, giay=LAU):
    """Từ lúc thấy có thay đổi tới `giay` giây sau."""
    win.autosave.tick(1000)
    win.autosave.tick(1000 + giay)


def sap(win):
    """Như bị tắt ngang: bản dự phòng còn, khoá không còn chủ."""
    for s in win.sheets:
        if s.slot.stem:
            s.slot.lock.unlock()
            s.slot = au.Slot()


def sua_ngoai(fn):
    doc = ezdxf.readfile(fn)
    doc.modelspace().add_circle((0, 0), 9)
    doc.saveas(fn)
    os.utime(fn, (1, os.path.getmtime(fn) + 5))


def co_so_2(app):
    win = wd.DraftWindow(None, QtCore.QSettings())
    win.show()
    app.processEvents()
    return win


# ---------------------------------------------------------------- ghi

def test_co_thay_doi_moi_ghi(cs, tmp_path):
    fn = file_dxf(tmp_path)
    cs.open_path(fn)
    goc = Path(fn).read_bytes()
    cho(cs)
    assert not co_file()
    go(cs, "C", "0,0", "5")
    cho(cs, au.EVERY - 10)
    assert not co_file()                                    # chưa đủ 5 phút
    cho(cs)
    ban, = co_file()
    assert len(ezdxf.readfile(ban).modelspace()) == 2
    assert Path(fn).read_bytes() == goc and cs.draft.path == fn and cs.draft.dirty
    gio = ban.stat().st_mtime_ns
    cho(cs)
    assert ban.stat().st_mtime_ns == gio                    # không đổi gì thêm thì không ghi lại
    go(cs, "C", "0,0", "6")
    cho(cs)
    assert co_file() == [ban] and len(ezdxf.readfile(ban).modelspace()) == 3


def test_luu_hoac_hoan_tac_het_thi_xoa(cs, tmp_path):
    cs.open_path(file_dxf(tmp_path))
    go(cs, "C", "0,0", "5")
    cho(cs)
    cs.save()
    assert not os.listdir(au.folder())
    go(cs, "C", "0,0", "6")
    cho(cs)
    assert co_file()
    cs.run("UNDO")
    cs.autosave.tick()
    assert not os.listdir(au.folder())


def test_dong_binh_thuong_thi_xoa(cs):
    go(cs, "C", "0,0", "5")
    cho(cs)
    cs.tra_loi = "Huỷ"
    assert not cs.close() and co_file()                     # chưa đóng: bản dự phòng phải còn
    cs.tra_loi = "Không lưu"
    assert cs.close() and not os.listdir(au.folder())


def test_cho_het_lenh(cs):
    go(cs, "C", "0,0", "5", "L", "0,0")
    cs.autosave.tick(1000)
    cs.autosave.tick(1000 + LAU)
    assert not co_file()
    cs.sheet.runner.cancel()
    cs.autosave.tick(1000 + LAU + 5)
    assert co_file()


def test_bo_may_giua_lenh_van_ghi(cs):
    go(cs, "C", "0,0", "5", "L", "0,0", "9,9")
    cho(cs, 2 * au.EVERY + 1)
    assert len(ezdxf.readfile(co_file()[0]).modelspace()) == 2 and cs.sheet.runner.running.key == "LINE"


def test_dang_re_chuot_thi_cho(cs, monkeypatch):
    go(cs, "C", "0,0", "5")
    monkeypatch.setattr(au.time, "monotonic", lambda: 1000 + LAU)
    cs.canvas.moved.emit(1, 1)
    cho(cs)
    assert not co_file()
    cs.autosave.tick(1000 + LAU + 5)
    assert co_file()


def test_ghi_loi_khong_lam_phien(cs, monkeypatch, caplog):
    go(cs, "C", "0,0", "5")

    def day(*_):
        raise OSError(28, "day dia")
    with monkeypatch.context() as m:
        m.setattr(Draft, "write_copy", day)
        cho(cs)
    assert not cs.bao and not cs.hoi and "dự phòng" in caplog.text
    cs.autosave.tick(1000 + 2 * LAU + 1)
    assert co_file()                                        # 5 phút sau thử lại


# ---------------------------------------------------------------- khôi phục

def test_khoi_phuc(cs, app, tmp_path):
    fn = file_dxf(tmp_path)
    goc = Path(fn).read_bytes()
    cs.open_path(fn)
    go(cs, "C", "0,0", "5")
    cs.new_file()
    go(cs, "L", "0,0", "7,7", "")
    cho(cs)
    cs.autosave.tick(1000 + LAU + 5)                        # mỗi lần ghi 1 bản
    assert len(co_file()) == 2
    sap(cs)

    win = co_so_2(app)
    win.bao, cs.tra_loi = [], "Mở lại"
    # hộp hỏi của `cs` nghe `tra_loi` của cs
    win.offer_restore()
    assert fn in cs.hoi[0] and "banve2.dxf" in cs.hoi[0]
    assert [(s.title, s.draft.path, s.draft.dirty) for s in win.sheets] == [("a.dxf", fn, True), ("banve2.dxf", None, True)]
    assert [e.dxftype() for e in win.sheets[0].draft.entities()] == ["LINE", "CIRCLE"]
    assert Path(fn).read_bytes() == goc and not win.sheets[0].noticed
    assert len(co_file()) == 2 and not au.pending()         # vẫn được giữ, và cửa sổ khác không lấy
    win.open_path(fn)
    assert len(win.sheets) == 2                             # mở đúng file đó: về tab vừa khôi phục
    assert win.save() and len(co_file()) == 1 and len(ezdxf.readfile(fn).modelspace()) == 2
    cs.tra_loi = "Không lưu"
    win.close()
    assert not co_file()


def test_de_sau_va_bo(cs, app):
    go(cs, "C", "0,0", "5")
    cho(cs)
    sap(cs)
    cs.tra_loi = "Để sau"
    cs.offer_restore()
    assert co_file() and len(au.pending()) == 1
    cs.tra_loi = "Bỏ, không cần nữa"
    cs.offer_restore()
    assert not co_file() and not au.pending()
    dem = len(cs.hoi)
    cs.offer_restore()
    assert len(cs.hoi) == dem                               # không có gì thì không hỏi


def test_khoi_phuc_ma_file_goc_da_doi(cs, tmp_path):
    fn = file_dxf(tmp_path)
    cs.open_path(fn)
    go(cs, "C", "0,0", "5")
    cho(cs)
    sap(cs)
    cs.tra_loi = "Không lưu"
    cs.close_sheet(cs.sheet)
    sua_ngoai(fn)
    cs.tra_loi = "Mở lại"
    cs.offer_restore()
    assert cs.draft.path == fn and cs.notice.isVisible()


def test_ban_du_phong_hong_thi_de_nguyen(cs):
    os.makedirs(au.folder(), exist_ok=True)
    hong = Path(au.folder()) / "x.dxf"
    hong.write_text("hong", encoding="utf-8")               # và không có file .json đi kèm
    cs.tra_loi = "Mở lại"
    cs.offer_restore()
    assert cs.bao and hong.exists() and len(cs.sheets) == 1 and len(au.pending()) == 1


def test_phan_mem_khac_dang_mo_thi_khong_lay(cs, tmp_path):
    """Bản của tiến trình đang chạy thì không lấy; tiến trình đó chết ngang thì lấy được."""
    code = ("import sys; from PySide6 import QtWidgets, QtCore; from jig2d3d.ui.draft import autosave as au, window as wd\n"
            "a = QtWidgets.QApplication([]); au.set_folder(sys.argv[1])\n"
            "w = wd.DraftWindow(None, QtCore.QSettings(sys.argv[2], QtCore.QSettings.IniFormat))\n"
            "with w.draft.step('x'): w.draft.add('CIRCLE', {'radius': 4})\n"
            "w.autosave.tick(1000); w.autosave.tick(2000)\n"
            "print('xong', flush=True); sys.stdin.read()")
    p = subprocess.Popen([sys.executable, "-c", code, au.folder(), str(tmp_path / "s.ini")], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    try:
        assert p.stdout.readline().strip() == "xong"
        assert len(co_file()) == 1 and not au.pending()
    finally:
        p.kill()
        p.communicate()
    cs.tra_loi = "Mở lại"
    cs.offer_restore()
    assert loai(cs) == ["CIRCLE"] and cs.draft.dirty


# ---------------------------------------------------------------- file đổi bên ngoài

def test_bao_khi_bi_sua_ngoai(cs, tmp_path, app):
    fn = file_dxf(tmp_path)
    cs.open_path(fn)
    bao = []
    cs.sheet.watcher.changed.connect(lambda: bao.append(1))
    assert not cs.notice.isVisible()
    sua_ngoai(fn)
    het = QtCore.QElapsedTimer()
    het.start()
    while not bao and het.elapsed() < 15000:
        app.processEvents(QtCore.QEventLoop.AllEvents, 50)
    assert bao and cs.notice.isVisible()
    cs.new_file()
    assert not cs.notice.isVisible()                        # thanh báo theo từng bản vẽ
    cs.tabs.setCurrentIndex(0)
    assert cs.notice.isVisible()
    cu = cs.canvas
    cs.canvas.zoom_to((1, 2), (3, 4))
    assert cs.reload(cs.sheet)
    assert loai(cs) == ["LINE", "CIRCLE"] and not cs.notice.isVisible() and not cs.draft.dirty
    assert cs.tabs.currentIndex() == 0 and len(cs.sheets) == cs.tabs.count() == 2
    assert cs.canvas is not cu and cs.canvas.to_world(cs.canvas.rect().center()) == pytest.approx((2, 3), abs=.1)


def test_chinh_minh_luu_khong_bao(cs, tmp_path, app):
    cs.open_path(file_dxf(tmp_path))
    bao = []
    cs.sheet.watcher.changed.connect(lambda: bao.append(1))
    go(cs, "C", "0,0", "5")
    assert cs.save()
    het = QtCore.QElapsedTimer()
    het.start()
    while het.elapsed() < 3500:                             # qua cả vòng kiểm tra định kỳ
        app.processEvents(QtCore.QEventLoop.AllEvents, 50)
    assert not bao and not cs.notice.isVisible() and cs.save() and not cs.hoi


@pytest.mark.parametrize("nut, kq", [("Huỷ", False), ("Lưu đè", True), ("Lưu thành file khác", True)])
def test_luu_de_phai_hoi(cs, tmp_path, monkeypatch, nut, kq):
    """Hỏi cả khi bộ theo dõi chưa kịp báo, và khi đã bấm Bỏ qua."""
    fn, khac = file_dxf(tmp_path), str(tmp_path / "b.dxf")
    cs.open_path(fn)
    go(cs, "C", "0,0", "5", "C", "0,0", "6")
    sua_ngoai(fn)
    cs._dismiss()
    luu_o(monkeypatch, khac)
    cs.tra_loi = nut
    assert cs.save() is kq and len(cs.hoi) == 1
    assert len(ezdxf.readfile(fn).modelspace()) == (3 if nut == "Lưu đè" else 2)
    assert os.path.exists(khac) is (nut == "Lưu thành file khác")
    if kq:
        assert cs.save() and len(cs.hoi) == 1               # lần sau không hỏi nữa
        assert cs.draft.path == (fn if nut == "Lưu đè" else khac)


def test_nap_lai_hoi_khi_chua_luu(cs, tmp_path, monkeypatch):
    fn = file_dxf(tmp_path)
    cs.open_path(fn)
    go(cs, "C", "0,0", "5")
    hoi = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a: hoi.append(a[2]) or QtWidgets.QMessageBox.No)
    assert not cs.reload(cs.sheet) and loai(cs) == ["LINE", "CIRCLE"] and len(hoi) == 1
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a: QtWidgets.QMessageBox.Yes)
    Path(fn).write_text("dang ghi do", encoding="utf-8")
    assert not cs.reload(cs.sheet) and cs.bao and loai(cs) == ["LINE", "CIRCLE"]        # file hỏng: giữ bản đang vẽ


def test_mat_file_goc_van_luu_duoc(cs, tmp_path):
    fn = file_dxf(tmp_path)
    cs.open_path(fn)
    os.remove(fn)
    go(cs, "C", "0,0", "5")
    assert cs.save() and not cs.hoi and os.path.exists(fn)


def test_thanh_bao_tieng_trung(cs):
    try:
        i18n.set_lang("zh")
        cs.apply_lang()
        assert {b.text() for b in cs.notice.findChildren(QtWidgets.QPushButton)} == {"重新加载", "忽略"}
    finally:
        i18n.set_lang("vi")
        cs.apply_lang()
