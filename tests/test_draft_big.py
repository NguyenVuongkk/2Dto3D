"""Mở bản vẽ lớn ở Thiết kế 2D: cửa sổ không đứng, huỷ được giữa chừng."""
import os
import time

import ezdxf
import pytest
from PySide6 import QtCore, QtGui, QtWidgets

from jig2d3d.core.draft import old_dxf
from jig2d3d.core.draft.document import Draft
from jig2d3d.core.draft.space import Space
from jig2d3d.ui import busy
from test_draft_window import app, cs, file_dxf, go, lich_su, loai  # noqa: F401

Qt = QtCore.Qt


@pytest.fixture(scope="module")
def lon(tmp_path_factory):
    """60.000 nét, 20.000 nét trong số đó nằm trong 1 block như gerber."""
    doc = ezdxf.new("R2010")
    msp, block = doc.modelspace(), doc.blocks.new("GERBER")
    for k in range(20_000):
        block.add_line((k % 200, k // 200), (k % 200 + .5, k // 200 + .5))
    for k in range(40_000):
        x, y = k % 250, k // 250
        msp.add_lwpolyline([(x, y), (x + .6, y), (x + .6, y + .4)])
    msp.add_blockref("GERBER", (300, 0))
    fn = tmp_path_factory.mktemp("lon") / "lon.dxf"
    doc.saveas(fn)
    return str(fn)


def hop_cho(app):
    return [w for w in app.topLevelWidgets() if isinstance(w, busy.WaitDialog) and w.isVisible()]


@pytest.fixture
def canh(app):
    """canh(việc): gọi việc(hộp chờ) 1 lần, ngay khi hộp chờ hiện ra."""
    hen = []

    def dat(viec):
        t = QtCore.QTimer()

        def xem():
            hop = hop_cho(app)
            if hop:
                t.stop()
                viec(hop[0])
        t.timeout.connect(xem)
        t.start(10)
        hen.append(t)
    yield dat
    for t in hen:
        t.stop()


def test_khong_dung_cua_so(cs, lon):
    """Đồng hồ 50 ms của luồng giao diện không trễ quá 300 ms, tính cả lúc dựng khung vẽ và vẽ lần đầu."""
    # cửa sổ của các test trước mới chỉ hẹn xoá: dọn trước, kẻo bị xoá dồn đúng lúc đang đo (phần mềm thật dọn ngay khi đóng)
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
    nhip = [time.perf_counter()]
    t = QtCore.QTimer()
    t.timeout.connect(lambda: nhip.append(time.perf_counter()))
    t.start(50)
    assert cs.open_path(lon)
    for _ in range(5):
        QtWidgets.QApplication.processEvents()
        time.sleep(.05)
    t.stop()
    assert len(nhip) > 5                                    # đồng hồ có chạy trong lúc đọc
    assert max(b - a for a, b in zip(nhip[1:], nhip[2:])) < .35
    assert len(cs.draft.entities()) == 40_001 and len(cs.sheets) == 1
    assert cs.sheet.ctx.space.pick((.3, 0), .1) is cs.draft.entities()[0]


@pytest.mark.parametrize("cach", ["nut", "esc", "x"])
def test_huy(cs, lon, canh, app, cach):
    go(cs, "C", "0,0", "5")
    sau = []

    def huy(hop):
        if cach == "nut":
            hop.findChild(QtWidgets.QPushButton).click()
        elif cach == "esc":
            app.sendEvent(hop, QtGui.QKeyEvent(QtCore.QEvent.ShortcutOverride, Qt.Key_Escape, Qt.NoModifier))
            hop.canceled.emit()                             # phím tắt không chạy ở chế độ offscreen
        else:
            hop.windowHandle().close()
        sau.extend(h.labelText() for h in hop_cho(app))
    canh(huy)
    bat_dau = time.perf_counter()
    assert not cs.open_path(lon)
    assert time.perf_counter() - bat_dau < 3
    assert sau == ["Đang huỷ..."] and not hop_cho(app)
    assert len(cs.sheets) == cs.tabs.count() == 1 and loai(cs) == ["CIRCLE"]
    assert not cs.bao and "Đã huỷ mở file." in lich_su(cs)


def test_huy_khoi_phuc_van_con_ban_du_phong(cs, lon, canh, tmp_path):
    from jig2d3d.ui.draft import autosave as au
    os.makedirs(au.folder(), exist_ok=True)
    ban = os.path.join(au.folder(), "b.dxf")
    with open(lon, "rb") as a, open(ban, "wb") as b:
        b.write(a.read())
    canh(lambda hop: hop.canceled.emit())
    cs.tra_loi = "Mở lại"
    cs.offer_restore()
    assert os.path.exists(ban) and len(au.pending()) == 1 and len(cs.sheets) == 1


def test_khong_mo_chong_khong_dong_luc_dang_doc(cs, lon, canh, tmp_path):
    kq = []
    canh(lambda hop: kq.extend((cs.open_path(file_dxf(tmp_path)), cs.close())))
    assert cs.open_path(lon)
    assert kq == [False, False] and cs.isVisible() and len(cs.sheets) == 1


def test_tha_nhieu_file(cs, lon, tmp_path):
    """File sau chờ file trước đọc xong, không file nào bị bỏ."""
    nho = file_dxf(tmp_path)
    mime = QtCore.QMimeData()
    mime.setUrls([QtCore.QUrl.fromLocalFile(f) for f in (lon, nho)])
    cs.dropEvent(QtGui.QDropEvent(QtCore.QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
    QtWidgets.QApplication.processEvents()
    assert [s.title for s in cs.sheets] == ["lon.dxf", "a.dxf"]


def test_nhanh_thi_khong_hien_hop(cs, tmp_path, monkeypatch):
    monkeypatch.setattr(busy, "QUICK_MS", 10_000)
    monkeypatch.setattr(busy, "WaitDialog", None)
    assert cs.open_path(file_dxf(tmp_path))


@pytest.mark.parametrize("doi", ["R12", "R2000", "R2010"])
def test_doc_tung_khuc_nhu_doc_lien(tmp_path, monkeypatch, doi):
    """Khúc rất ngắn: không mất dòng nào ở chỗ nối, và check được gọi giữa các khúc."""
    fn = file_dxf(tmp_path, phien_ban=doi)
    goi = []
    monkeypatch.setattr(old_dxf, "BATCH", 50)
    d = Draft.open(fn, lambda: goi.append(1))
    Space(d, lambda: goi.append(1))
    e, = d.entities()
    assert e.dxf.end.isclose((50, 20)) and len(goi) > 20
    assert len(d.doc.entitydb) >= len(ezdxf.readfile(fn).entitydb)
    with pytest.raises(busy.Cancelled):
        Draft.open(fn, lambda: (_ for _ in ()).throw(busy.Cancelled()))


def test_dong_ban_ve_lon_thi_tra_bo_nho(cs, lon):
    """Xếp vào nhóm sống lâu nhưng đóng rồi vẫn dọn được."""
    import gc
    import weakref
    assert cs.open_path(lon)
    d = weakref.ref(cs.draft)
    assert gc.isenabled()
    cs.close_sheet(cs.sheet)
    QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
    QtWidgets.QApplication.processEvents()
    gc.collect()
    assert d() is None
