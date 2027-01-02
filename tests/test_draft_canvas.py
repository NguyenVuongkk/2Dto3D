"""Khung vẽ của Thiết kế 2D, thao tác bằng sự kiện chuột và phím thật của Qt."""
import math
import os
import statistics
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from jig2d3d.core.draft import shapes as sh
from jig2d3d.core.draft.command import Ctx, Runner
from jig2d3d.core.draft.document import Draft
from jig2d3d.core.draft.space import Space
from jig2d3d.ui.contrast import hex_to_rgb
from jig2d3d.ui.draft import render
from jig2d3d.ui.draft.canvas import BG, Canvas

Qt = QtCore.Qt
TRAI, GIUA, PHAI = Qt.LeftButton, Qt.MiddleButton, Qt.RightButton
NEN = hex_to_rgb(BG)


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class Ban:
    """Khung vẽ đang hiện, kèm thao tác theo toạ độ bản vẽ (mm)."""

    def __init__(self, draft, size=(800, 600)):
        self.d, self.said, self.chu = draft, [], []
        self.ctx = Ctx(draft, Space(draft), [], {}, self.said.append)
        self.r = Runner(self.ctx)
        self.c = Canvas(draft, self.r)
        self.c.typed.connect(self.chu.append)
        self.c.resize(*size)
        self.c.show()
        QtWidgets.QApplication.processEvents()

    def o(self, p):
        """Điểm ảnh gần p nhất."""
        return self.c.to_screen(p).toPoint()

    def bam(self, *pts, nut=TRAI, phim=Qt.NoModifier):
        for p in pts:
            QTest.mouseClick(self.c, nut, phim, self.o(p))

    def re(self, p, nut=Qt.NoButton):
        """Rê chuột tới p (nut: đang giữ nút nào)."""
        at = QtCore.QPointF(self.o(p))
        ev = QtGui.QMouseEvent(QtCore.QEvent.MouseMove, at, self.c.mapToGlobal(at), Qt.NoButton, nut, Qt.NoModifier)
        QtWidgets.QApplication.sendEvent(self.c, ev)

    def keo(self, a, b, nut=TRAI, phim=Qt.NoModifier):
        # tính trước: kéo nút giữa làm khung nhìn dời theo
        a, b = self.o(a), self.o(b)
        QTest.mousePress(self.c, nut, phim, a)
        at = QtCore.QPointF(b)
        ev = QtGui.QMouseEvent(QtCore.QEvent.MouseMove, at, self.c.mapToGlobal(at), Qt.NoButton, nut, phim)
        QtWidgets.QApplication.sendEvent(self.c, ev)
        QTest.mouseRelease(self.c, nut, phim, b)

    def lan(self, p, nac=1):
        at = QtCore.QPointF(self.o(p))
        ev = QtGui.QWheelEvent(at, self.c.mapToGlobal(at), QtCore.QPoint(), QtCore.QPoint(0, 120 * nac), Qt.NoButton,
                               Qt.NoModifier, Qt.NoScrollPhase, False)
        QtWidgets.QApplication.sendEvent(self.c, ev)

    def phim(self, *keys, mod=Qt.NoModifier):
        for k in keys:
            QTest.keyClick(self.c, k, mod)

    def lenh(self, ten):
        self.r.start(ten)
        self.c.refresh()

    def anh(self):
        return pixels(self.c.grab().toImage())

    def chay(self, giay=None):
        """Chạy vòng sự kiện trong `giay` giây, hoặc tới khi ảnh đã vẽ xong cho nét -> ms từng lượt."""
        dau, lau = time.perf_counter(), []
        xong = lambda: not (self.c._back.working or self.c._front.working)      # noqa: E731
        while time.perf_counter() - dau < (10 if giay is None else giay):
            t = time.perf_counter()
            QtWidgets.QApplication.processEvents()
            lau.append((time.perf_counter() - t) * 1000)
            if giay is None and xong():
                break
        return lau

    def mau(self, p):
        """Ô 5×5 điểm ảnh quanh p."""
        q, a = self.o(p), self.anh()
        return a[q.y() - 2:q.y() + 3, q.x() - 2:q.x() + 3]

    def co_net(self, p):
        return bool((np.abs(self.mau(p).astype(int) - NEN).max(axis=2) > 40).any())


def pixels(img):
    img = img.convertToFormat(QtGui.QImage.Format_RGB32)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)
    return a[:, :img.width(), 2::-1].copy()


@pytest.fixture
def d():
    return Draft.new()


@pytest.fixture
def ban(app):
    mo = []

    def make(draft, **kw):
        mo.append(Ban(draft, **kw))
        return mo[-1]
    yield make
    for b in mo:
        fault = b.c.fault
        b.c.close()
        b.c.deleteLater()
        assert fault is None


def them(d, kind, attribs, **data):
    with d.step("Có sẵn"):
        return d.add(kind, attribs, **data)


def line(d, p, q, **a):
    return them(d, "LINE", {"start": p, "end": q, **a})


def tron(d, c, r, **a):
    return them(d, "CIRCLE", {"center": c, "radius": r, **a})


def vuong(d, x, y, a, **kw):
    return them(d, "LWPOLYLINE", kw, points=[(x, y), (x + a, y), (x + a, y + a), (x, y + a)], format="xy", closed=True)


def cuoi(d):
    return d.entities()[-1]


def gan(p, q, sai=1e-6):
    assert p == pytest.approx(q, abs=sai)


# ---------------------------------------------------------------- khung nhìn

@pytest.mark.parametrize("goc", [(0, 0), (1e6, 1e6), (-3e6, 2e5)])
def test_toa_do_khu_hoi(d, ban, goc):
    line(d, goc, (goc[0] + 100, goc[1] + 80))
    b = ban(d)
    for zoom in range(6):
        for p in ((goc[0] + 3.123456, goc[1] + 77.7), goc):
            gan(b.c.to_world(b.c.to_screen(p)), p)
        b.lan((goc[0] + 50, goc[1] + 40), 5)


def test_trong(d, ban):
    b = ban(d)
    b.c.fit()
    b.anh()
    (x0, y1), (x1, y0) = b.c.to_world(QtCore.QPointF(0, 0)), b.c.to_world(QtCore.QPointF(800, 600))
    assert x0 <= -200 and x1 >= 200 and y0 <= -150 and y1 >= 150
    assert x1 - x0 < 500


def test_fit_bo_net_an_va_1_diem(d, ban):
    d.add_layer("AN")
    line(d, (0, 0), (100, 50))
    line(d, (0, 0), (9000, 50), layer="AN")
    d.set_layer("AN", on=False)
    b = ban(d)
    gan(b.c.to_world(QtCore.QPointF(400, 300)), (50, 25), 0.01)
    assert b.c.to_screen((100, 50)).x() > 700
    mot = Draft.new()
    them(mot, "POINT", {"location": (5, 6)})
    gan(ban(mot).c.to_world(QtCore.QPointF(400, 300)), (5, 6), 0.01)


def test_lan_chuot_phong_quanh_con_tro(d, ban):
    line(d, (0, 0), (100, 50))
    b = ban(d)
    p = b.c.to_world(QtCore.QPointF(200, 150))
    b.lan(p, 3)
    s = b.c.to_screen(p)
    gan((s.x(), s.y()), (200, 150), 1e-6)
    assert b.c.to_screen((100, 0)).x() - b.c.to_screen((0, 0)).x() > 1000


def test_phong_xong_tu_ve_lai_cho_net(d, ban):
    """Vừa lăn xong thì co giãn ảnh cũ, ảnh đúng tỉ lệ vẽ dần ở vòng sự kiện rồi mới thay vào."""
    line(d, (0, 0), (100, 50))
    b = ban(d)
    b.anh()
    for nac in (3, -3):
        renders = b.c._back.renders
        b.lan((50, 25), nac)
        assert all((np.abs(b.mau((x, x / 2)).astype(int) - NEN).max(axis=2) > 25).any() for x in range(40, 61))
        assert b.c._back.renders == renders
        b.chay()
        assert b.c._back.renders > renders
        tam = b.anh()
        b.c._redraw()
        assert (b.anh() == tam).all()


def test_phong_het_co_van_huu_han(d, ban):
    line(d, (0, 0), (100, 50))
    b = ban(d)
    for nac in (400, -900):
        b.lan((50, 25), nac)
        b.anh()
        assert all(map(math.isfinite, b.c.to_world(QtCore.QPointF(0, 0))))
    b.c.zoom_to((3, 3), (3, 3))
    b.c.zoom_to((0, 0), (1e300, 1e300))
    b.anh()
    assert all(map(math.isfinite, b.c.to_world(QtCore.QPointF(0, 0))))


def test_nut_giua_keo_va_bam_dup(d, ban):
    line(d, (0, 0), (100, 50))
    b = ban(d)
    truoc = b.c.to_screen((0, 0))
    b.keo((50, 25), (60, 30), GIUA)
    sau = b.c.to_screen((0, 0))
    assert sau.x() - truoc.x() > 50 and sau.y() < truoc.y()
    assert b.co_net((50, 25))
    QTest.mouseDClick(b.c, GIUA, Qt.NoModifier, QtCore.QPoint(300, 300))
    assert b.c.to_screen((0, 0)).x() == pytest.approx(truoc.x())


def test_doi_co_khung_giu_tam(d, ban):
    line(d, (0, 0), (100, 50))
    b = ban(d)
    b.anh()
    b.c.resize(500, 700)
    QtWidgets.QApplication.processEvents()
    gan(b.c.to_world(QtCore.QPointF(250, 350)), (50, 25), 1e-6)
    assert b.co_net((50, 25))


def test_lenh_zoom(d, ban):
    line(d, (0, 0), (100, 50))
    b = ban(d)
    b.lenh("ZOOM")
    b.bam((10, 5), (30, 15))
    (x0, _), (x1, _) = b.c.to_world(QtCore.QPointF(0, 0)), b.c.to_world(QtCore.QPointF(800, 600))
    assert x1 - x0 == pytest.approx(20, rel=0.05)


# ---------------------------------------------------------------- hình vẽ ra

def test_ve_dung_cho(d, ban):
    line(d, (0, 0), (100, 0))
    tron(d, (50, 40), 20)
    b = ban(d)
    assert b.co_net((30, 0)) and b.co_net((70, 40)) and b.co_net((50, 60))
    assert not b.co_net((50, 20 - 5)) and not b.co_net((20, 20))


def test_ve_dung_cho_o_rat_xa(d, ban):
    line(d, (1e6, 1e6), (1e6 + 10, 1e6 + 7))
    b = ban(d)
    b.c.zoom_to((1e6 + 4.9, 1e6 + 3.4), (1e6 + 5.1, 1e6 + 3.6))
    for t in (0.49, 0.5, 0.508):
        assert b.co_net((1e6 + 10 * t, 1e6 + 7 * t))
    assert not b.co_net((1e6 + 5, 1e6 + 3.55))


def test_net_rat_dai_khi_phong_to(d, ban):
    line(d, (-1e7, -1e7), (1e7, 1e7))
    line(d, (-1e7, 0.004), (1e7, 0.004))
    b = ban(d)
    b.c.zoom_to((-0.01, -0.01), (0.01, 0.01))
    assert b.co_net((0.005, 0.005)) and b.co_net((0, 0.004)) and not b.co_net((0.005, -0.005))


def test_mau_theo_layer_va_doi_layer(d, ban):
    d.add_layer("DO", 1)
    line(d, (0, 0), (100, 0), layer="DO")
    line(d, (0, 50), (100, 50))
    b = ban(d)
    r, g, bl = b.mau((50, 0)).max(axis=(0, 1))
    assert r > 200 and g < 100
    d.set_layer("DO", color=3)
    b.c.refresh()
    assert b.mau((50, 0)).max(axis=(0, 1))[1] > 200
    d.set_layer("DO", on=False)
    b.c.refresh()
    assert not b.co_net((50, 0)) and b.co_net((50, 50))


def test_net_be_hon_1_diem_anh_van_thay(d, ban):
    line(d, (0, 0), (10000, 0))
    tron(d, (5000, 3000), 0.5)
    assert ban(d).co_net((5000, 3000))


def test_sua_1_net_chi_ve_lai_cho_do(d, ban):
    es = [vuong(d, 20 * i, 20 * j, 10) for i in range(10) for j in range(8)]
    b = ban(d)
    truoc, image = b.anh(), b.c._back.sheet.image
    with d.step("Xoá"):
        d.remove(es[0])
    b.c.refresh()
    assert not b.co_net((5, 0)) and b.co_net((25, 0))
    assert b.c._back.sheet.image is image
    d.undo()
    b.c.refresh()
    assert (b.anh() == truoc).all()


def test_keo_ra_hinh_giong_ve_moi(d, ban):
    """Phần vẽ thêm khi kéo phải khớp với ảnh vẽ 1 lượt."""
    for i in range(12):
        line(d, (i * 9, 0), (i * 7 + 13, 80))
        tron(d, (i * 9, 40), 7)
    b = ban(d)
    b.lan((50, 40), 4)
    b.c._redraw()
    b.anh()
    for p in ((52, 47), (38, 33), (60, 44), (45, 60), (41, 20)):
        b.keo((50, 40), p, GIUA)
        b.anh()
    b.re((0, 0))
    ghep = b.anh()
    b.c._redraw()
    assert np.abs(b.anh().astype(int) - ghep).max() <= 4            # Qt làm tròn khi khử răng cưa


def test_man_hinh_hidpi(d, ban, monkeypatch):
    monkeypatch.setattr(Canvas, "devicePixelRatioF", lambda self: 1.5)
    line(d, (0, 0), (100, 50))
    b = ban(d)
    b.anh()
    assert b.c._back.sheet.image.width() >= 1200
    assert b.co_net((50, 25)) and b.co_net((90, 45)) and not b.co_net((50, 40))


# ---------------------------------------------------------------- cho điểm

def test_ve_line_bang_chuot(d, ban):
    line(d, (10.123, 20.456), (50, 70.2))
    line(d, (90.7, 11.1), (130, 80))
    b = ban(d)
    b.lenh("LINE")
    for p in ((10.123, 20.456), (90.7, 11.1)):
        QTest.mouseClick(b.c, TRAI, Qt.NoModifier, b.o(p) + QtCore.QPoint(4, -3))
    b.bam((0, 0), nut=PHAI)
    assert b.r.ask is None
    cur = sh.curve_of(cuoi(d))
    gan(cur[1], (10.123, 20.456), 1e-9)
    gan(cur[2], (90.7, 11.1), 1e-9)
    assert b.co_net((50.4, 15.8))


def test_khong_bat_diem_khi_tat_f3(d, ban):
    line(d, (10, 20), (50, 70))
    b = ban(d)
    b.phim(Qt.Key_F3)
    assert b.c.osnap is False
    b.lenh("LINE")
    at = b.o((10, 20)) + QtCore.QPoint(4, -3)
    QTest.mouseClick(b.c, TRAI, Qt.NoModifier, at)
    gan(b.r.ask.base, b.c.to_world(QtCore.QPointF(at)))


def test_f8(d, ban):
    b = ban(d)
    b.phim(Qt.Key_F8)
    assert b.c.ortho is True
    b.lenh("LINE")
    b.bam((0, 0), (80, 11))
    b.phim(Qt.Key_Return)
    cur = sh.curve_of(cuoi(d))
    assert cur[1][1] == cur[2][1] and cur[2][0] == pytest.approx(80, abs=1)
    b.lenh("RECTANG")                                       # góc đối diện của khung: không ép thẳng góc
    b.bam((10, 30), (60, 90))
    low, high = np.array(sh.curve_of(cuoi(d))[1])[:, :2].min(0), np.array(sh.curve_of(cuoi(d))[1])[:, :2].max(0)
    assert high[1] - low[1] > 50


def test_bat_diem_thang_ve_thang_goc(d, ban):
    line(d, (80, 30), (90, 70))
    b = ban(d)
    b.c.ortho = True
    b.lenh("LINE")
    b.bam((0, 0), (80, 30))
    b.phim(Qt.Key_Space)
    gan(sh.curve_of(cuoi(d))[2], (80, 30), 1e-9)


def test_hoi_so_bam_diem(d, ban):
    b = ban(d)
    b.lenh("CIRCLE")
    b.bam((0, 0), (40, 0))
    assert sh.curve_of(cuoi(d))[2] == pytest.approx(40, abs=1)


def test_dau_bat_diem_va_con_so(d, ban):
    line(d, (0, 0), (100, 60))
    b = ban(d)
    b.lenh("LINE")
    b.bam((0, 50))
    b.re((99.5, 60))
    gan(b.c.cursor_point, (100, 60))
    a = b.anh()
    xanh = (a[:, :, 1] > 180) & (a[:, :, 0] < 110) & (a[:, :, 2] < 140)
    at = b.o((100, 60))
    assert xanh[at.y() - 9:at.y() + 10, at.x() - 9:at.x() + 10].sum() > 20


# ---------------------------------------------------------------- bấm nét

def test_pick_truot_thi_hoi_lai(d, ban):
    line(d, (0, 0), (100, 0))
    b = ban(d)
    b.lenh("RADIUS")
    b.bam((50, 30))
    assert b.said == ["Không trúng nét nào."] and b.r.ask.kind == "pick"


def _chu_thap(d):
    """Nét ngang bị 1 nét đứng cắt; nét ngắn còn cách nét đứng 20 mm."""
    line(d, (50, -50), (50, 50))
    return line(d, (0, 0), (100, 0)), line(d, (0, 30), (30, 30))


def test_trim_va_shift_thanh_extend(d, ban):
    ngang, ngan = _chu_thap(d)
    b = ban(d)
    b.lenh("TRIM")
    hoi = b.r.ask.text
    b.bam((28, 30), phim=Qt.ShiftModifier)
    gan(sh.curve_of(ngan)[2], (50, 30))
    assert b.r.ask.text == hoi
    b.bam((80, 0))
    gan(sh.curve_of(ngang)[2], (50, 0))


def test_shift_hong_khong_doi_phep(d, ban):
    _chu_thap(d)
    le = line(d, (60, -40), (90, -40))                      # bên phải không có gì để kéo tới
    b = ban(d)
    b.lenh("TRIM")
    hoi = b.r.ask.text
    b.bam((88, -40), phim=Qt.ShiftModifier)
    assert b.r.ask.text == hoi and sh.curve_of(le)[2] == (90, -40)
    b.bam((80, 20), phim=Qt.ShiftModifier)                  # bấm vào chỗ trống
    assert b.r.ask.text == hoi


def test_shift_trong_extend_thanh_trim(d, ban):
    ngang, _ = _chu_thap(d)
    b = ban(d)
    b.lenh("EXTEND")
    b.bam((80, 0), phim=Qt.ShiftModifier)
    gan(sh.curve_of(ngang)[2], (50, 0))


# ---------------------------------------------------------------- chọn

def test_bam_chon_va_shift_bo(d, ban):
    p, q = line(d, (0, 0), (100, 0)), line(d, (0, 50), (100, 50))
    b = ban(d)
    b.bam((30, 0), (30, 50))
    assert b.c.selection == [p, q] and b.ctx.selection is b.c.selection
    b.bam((30, 0), phim=Qt.ShiftModifier)
    assert b.c.selection == [q]
    b.phim(Qt.Key_Escape)
    assert b.c.selection == []


def test_keo_khung(d, ban):
    trong, cham = vuong(d, 20, 20, 10), vuong(d, 40, 20, 40)
    line(d, (-20, -20), (120, 90))
    b = ban(d)
    b.keo((15, 50), (60, 15))                               # sang phải: chỉ nét nằm trọn
    assert b.c.selection == [trong]
    b.phim(Qt.Key_Escape)
    b.keo((60, 16), (15, 50))                               # sang trái: chạm là được
    assert set(b.c.selection) >= {trong, cham}
    b.keo((15, 50), (35, 15), phim=Qt.ShiftModifier)
    assert trong not in b.c.selection and cham in b.c.selection


def test_khung_2_lan_bam(d, ban):
    trong = vuong(d, 20, 20, 10)
    line(d, (-20, -20), (120, 90))
    b = ban(d)
    b.bam((15, 50))
    b.re((60, 15))
    assert b.c.selection == []
    b.anh()
    b.bam((60, 15))
    assert b.c.selection == [trong]
    b.bam((15, 50))
    b.phim(Qt.Key_Escape)                                   # Esc: bỏ khung, giữ nhóm chọn
    b.re((60, 15))
    assert b.c.selection == [trong] and b.c._corner is None


def test_mau_khung_chon(d, ban):
    line(d, (0, 0), (100, 80))
    b = ban(d)
    b.bam((10, 70))
    b.re((40, 50))
    r, g, bl = b.mau((25, 60)).mean(axis=(0, 1))
    assert bl > g > r
    b.re((-10, 50))
    r, g, bl = b.mau((0, 60)).mean(axis=(0, 1))
    assert g > bl > r


def test_loi_hoi_select(d, ban):
    p, q = line(d, (0, 0), (100, 0)), line(d, (0, 50), (100, 50))
    b = ban(d)
    b.lenh("MOVE")
    assert b.r.ask.kind == "select"
    b.bam((30, 0), (30, 50))
    b.bam((30, 50), phim=Qt.ShiftModifier)
    b.bam((50, 25), nut=PHAI)
    assert b.r.ask.kind == "point" and b.c.selection == []
    b.bam((30, 20), (30, 30))
    assert sh.curve_of(p)[1][1] == pytest.approx(10, abs=0.5) and sh.curve_of(q)[1][1] == 50


def test_chon_san_roi_goi_lenh(d, ban):
    p = line(d, (0, 0), (100, 0))
    b = ban(d)
    b.bam((30, 0))
    b.lenh("MOVE")
    assert b.r.ask.kind == "point"
    b.re((30, 20))
    b.anh()
    b.phim(Qt.Key_Escape)
    assert b.r.ask is None and sh.curve_of(p)[1] == (0, 0)


def test_ctrl_a_bo_layer_khoa_va_an(d, ban):
    for ten in ("KHOA", "AN"):
        d.add_layer(ten)
    p = line(d, (0, 0), (100, 0))
    line(d, (0, 10), (100, 10), layer="KHOA")
    line(d, (0, 20), (100, 20), layer="AN")
    d.set_layer("KHOA", locked=True)
    d.set_layer("AN", on=False)
    b = ban(d)
    b.phim(Qt.Key_A, mod=Qt.ControlModifier)
    assert b.c.selection == [p]


def test_net_chon_ve_dut(d, ban):
    line(d, (0, 0), (100, 0), color=1)
    b = ban(d)
    hang = lambda: b.anh()[b.o((0, 0)).y() - 1:b.o((0, 0)).y() + 2, b.o((20, 0)).x():b.o((45, 0)).x()].max(axis=0)  # noqa: E731
    lien = hang()
    assert (lien[:, 0] > 150).all()
    renders = b.c._back.renders
    b.bam((70, 0))
    b.re((70, 30))
    dut = hang()
    assert (dut[:, 0] < 80).any() and dut[:, 1].max() > lien[:, 1].max() + 50       # có chỗ đứt, và sáng hơn
    assert b.c._back.renders == renders


def test_net_bi_xoa_hoac_an_thi_roi_nhom_chon(d, ban):
    d.add_layer("L")
    p, q = line(d, (0, 0), (100, 0)), line(d, (0, 50), (100, 50), layer="L")
    b = ban(d)
    b.bam((30, 0), (30, 50))
    with d.step("Xoá"):
        d.remove(p)
    d.set_layer("L", on=False)
    b.c.refresh()
    assert b.c.selection == [] and b.ctx.selection is b.c.selection
    assert q in d


# ---------------------------------------------------------------- phím

def test_delete(d, ban):
    p, q = line(d, (0, 0), (100, 0)), line(d, (0, 50), (100, 50))
    b = ban(d)
    b.bam((30, 0))
    b.phim(Qt.Key_Delete)
    assert p not in d and q in d and not b.co_net((30, 0))
    b.phim(Qt.Key_Z, mod=Qt.ControlModifier)
    assert p in d and b.co_net((30, 0))
    b.phim(Qt.Key_Y, mod=Qt.ControlModifier)
    assert p not in d


def test_ctrl_z_giua_lenh(d, ban):
    line(d, (0, 0), (100, 0))
    b = ban(d)
    b.lenh("LINE")
    b.bam((20, 20), (40, 40))
    assert len(d.entities()) == 2
    b.phim(Qt.Key_Z, mod=Qt.ControlModifier)
    assert b.r.ask is None and len(d.entities()) == 1


def test_chu_go_phat_ra(d, ban):
    b = ban(d)
    QTest.keyClicks(b.c, "l@1")
    assert b.chu == ["l", "@", "1"]
    b.phim(Qt.Key_F5)
    b.phim(Qt.Key_C, mod=Qt.ControlModifier)
    assert len(b.chu) == 3


def test_handle_key(d, ban):
    """Dòng lệnh chuyển phím vào đây; phím không thuộc khung vẽ thì False."""
    b = ban(d)
    phim = lambda k, t="": QtGui.QKeyEvent(QtCore.QEvent.KeyPress, k, Qt.NoModifier, t)     # noqa: E731
    assert b.c.handle_key(phim(Qt.Key_Escape)) is True
    assert b.c.handle_key(phim(Qt.Key_F8)) is True
    assert b.c.handle_key(phim(Qt.Key_L, "l")) is False
    assert b.c.handle_key(phim(Qt.Key_Delete)) is False     # không có gì để xoá: để dòng lệnh xoá chữ
    assert b.chu == []


def test_space_khi_hoi_chu_la_dau_cach(d, ban):
    b = ban(d)
    b.lenh("TEXT")
    while b.r.ask and b.r.ask.kind != "text":
        b.bam((0, 0)) if b.r.ask.kind == "point" else b.phim(Qt.Key_Return)
    assert b.r.ask is not None
    b.phim(Qt.Key_Space)
    assert b.chu == [" "] and b.r.ask.kind == "text"


def test_enter_lap_lai_lenh(d, ban):
    b = ban(d)
    b.lenh("CIRCLE")
    b.bam((0, 0), (40, 0))
    assert b.r.ask is None
    b.bam((70, 70), nut=PHAI)
    assert b.r.ask is not None
    b.bam((70, 70), (90, 70))
    assert [e.dxftype() for e in d.entities()] == ["CIRCLE"] * 2


def test_bam_nhanh_2_lan(d, ban):
    """Lần bấm thứ hai Qt báo là bấm đúp, vẫn phải tính là 1 điểm."""
    b = ban(d)
    b.lenh("LINE")
    b.bam((0, 0))
    QTest.mouseDClick(b.c, TRAI, Qt.NoModifier, b.o((50, 0)))
    b.phim(Qt.Key_Return)
    assert len(d.entities()) >= 1 and b.r.ask is None


def test_tin_hieu_changed(d, ban):
    line(d, (0, 0), (100, 0))
    b = ban(d)
    lan = []
    b.c.changed.connect(lambda: lan.append(1))
    b.re((50, 20))
    b.c.refresh()
    assert not lan
    b.bam((30, 0))
    b.phim(Qt.Key_F8)
    assert len(lan) == 2


# ---------------------------------------------------------------- nút nắm

def test_keo_nut_nam(d, ban):
    p = line(d, (0, 0), (100, 0))
    b = ban(d)
    b.bam((30, 0))
    truoc = d.mark()[0]
    b.keo((100, 0), (80, 40))
    gan(sh.curve_of(p)[2], (80, 40), 0.3)
    assert sh.curve_of(p)[1] == (0, 0) and d.mark()[0] == truoc + 1
    b.phim(Qt.Key_Z, mod=Qt.ControlModifier)
    assert sh.curve_of(p)[2] == (100, 0)


def test_nut_nam_2_lan_bam_va_esc(d, ban):
    p = line(d, (0, 0), (100, 0))
    b = ban(d)
    b.bam((30, 0), (50, 0))                                 # nút giữa: dời cả nét
    b.re((50, 30))
    b.anh()
    assert sh.curve_of(p)[1] == (0, 0)
    b.phim(Qt.Key_Escape)
    assert b.c.selection == [p]
    b.bam((50, 30))
    b.phim(Qt.Key_Escape)
    assert sh.curve_of(p) == ("L", (0, 0), (100, 0))
    b.bam((50, 0), (50, 30))
    gan(sh.curve_of(p)[1], (0, 30), 0.3)
    gan(sh.curve_of(p)[2], (100, 30), 0.3)


def test_nut_nam_bat_diem_va_thang_goc(d, ban):
    p = line(d, (0, 0), (100, 0))
    line(d, (90, 50), (40, 70))
    b = ban(d)
    b.bam((30, 0))
    QTest.mouseClick(b.c, TRAI, Qt.NoModifier, b.o((100, 0)))
    QTest.mouseClick(b.c, TRAI, Qt.NoModifier, b.o((90, 50)) + QtCore.QPoint(3, 3))
    gan(sh.curve_of(p)[2], (90, 50), 1e-9)
    b.c.ortho = True
    b.keo((90, 50), (93, 20))
    gan(sh.curve_of(p)[2][0], 90, 1e-9)


def test_nut_nam_duong_tron(d, ban):
    c = tron(d, (50, 50), 20)
    line(d, (0, 0), (120, 100))
    b = ban(d)
    b.c.osnap = False
    b.bam((50 + 20 * math.cos(2), 50 + 20 * math.sin(2)))
    assert b.c.selection == [c]
    b.keo((70, 50), (80, 50))
    assert sh.curve_of(c)[2] == pytest.approx(30, abs=0.3)
    b.keo((50, 50), (60, 40))
    gan(sh.curve_of(c)[1], (60, 40), 0.3)
    assert sh.curve_of(c)[2] == pytest.approx(30, abs=0.3)


def test_nut_nam_da_tuyen_cung_chu_block(d, ban):
    v = vuong(d, 0, 0, 40)
    b = ban(d)
    b.c.osnap = False
    b.bam((20, 0))
    b.keo((40, 40), (60, 60))
    gan(sh.curve_of(v)[1][2][:2], (60, 60), 0.3)
    assert len(sh.curve_of(v)[1]) == 4

    d.doc.blocks.new("K").add_circle((0, 0), 5)
    k = them(d, "INSERT", {"name": "K", "insert": (80, 20)})
    cung = them(d, "ARC", {"center": (100, 60), "radius": 20, "start_angle": 0, "end_angle": 90})
    b.c.refresh()
    b.c.fit()
    b.phim(Qt.Key_Escape)
    b.bam((85, 20))
    b.keo((80, 20), (90, 10))
    gan(tuple(k.dxf.insert)[:2], (90, 10), 0.3)
    b.phim(Qt.Key_Escape)
    b.bam((100 + 20 * math.cos(0.3), 60 + 20 * math.sin(0.3)))
    b.keo((120, 60), (120, 50))
    a = sh.curve_of(cung)
    gan((a[1][0] + a[2] * math.cos(a[3]), a[1][1] + a[2] * math.sin(a[3])), (120, 50), 0.3)


def test_nut_nam_khong_hop_le(d, ban):
    p = line(d, (0, 0), (100, 0))
    b = ban(d)
    b.bam((30, 0))
    b.bam((100, 0), (0, 0))                                 # bắt trúng đầu kia: nét dài 0
    assert sh.curve_of(p)[2] == (100, 0) and b.said


def test_khoa_layer_khong_co_nut_nam(d, ban):
    d.add_layer("KHOA")
    p = line(d, (0, 0), (100, 0), layer="KHOA")
    d.set_layer("KHOA", locked=True)
    b = ban(d)
    b.bam((30, 0))
    assert b.c.selection == [p] and not b.c._grips
    b.keo((100, 0), (80, 40))
    assert sh.curve_of(p)[2] == (100, 0)


def test_chon_nhieu_thi_khong_hien_nut_nam(d, ban):
    for k in range(201):
        line(d, (k, 0), (k, 50))
    b = ban(d)
    b.phim(Qt.Key_A, mod=Qt.ControlModifier)
    assert len(b.c.selection) == 201 and not b.c._grips
    b.bam((200, 25), phim=Qt.ShiftModifier)
    assert len(b.c._grips) == 600


# ---------------------------------------------------------------- lỗi

def test_loi_trong_su_kien(d, app, monkeypatch, caplog):
    line(d, (0, 0), (100, 0))
    b = Ban(d)
    monkeypatch.setattr(b.ctx.space, "pick", lambda *a: 1 / 0)
    b.bam((50, 20))
    assert isinstance(b.c.fault, ZeroDivisionError) and "ZeroDivisionError" in caplog.text
    monkeypatch.undo()
    b.bam((30, 0))
    assert len(b.c.selection) == 1
    b.c.close()


def _hong(*a, **k):
    raise ZeroDivisionError("thử")


@pytest.fixture
def hong(monkeypatch, ban):
    """Khung vẽ mà 1 phần có thể làm cho hỏng; cuối test phải dùng lại được nên bỏ qua `fault`."""
    mo = []

    def make(draft):
        mo.append(ban(draft))
        return mo[-1]
    make.pha = lambda o, ten: monkeypatch.setattr(o, ten, _hong)
    make.sua = monkeypatch.undo
    yield make
    for b in mo:
        assert isinstance(b.c.fault, ZeroDivisionError)
        b.c.fault = None


def test_loi_luc_ve(d, hong, caplog):
    line(d, (0, 0), (100, 0))
    b = hong(d)
    lan = []
    hong.pha(render, "draw_segments")
    goc = b.c._back.draw
    b.c._back.draw = lambda *a: lan.append(1) or goc(*a)
    b.c._redraw()
    b.chay(0.1)
    assert 1 <= len(lan) <= 3                               # không tự gọi vẽ lại liên tục
    assert caplog.text.count("ZeroDivisionError: thử") == 1
    hong.sua()
    b.re((50, 30))
    assert b.co_net((50, 0))


def test_loi_luc_keo(d, hong):
    """Hỏng khi vẽ phần mới lộ ra: không được để lại ảnh vẽ dở."""
    for k in range(40):
        line(d, (k * 10, 0), (k * 10, 200))
    b = hong(d)
    b.lan((200, 100), 5)
    b.chay()
    b.anh()
    hong.pha(render, "draw_segments")
    b.keo((200, 100), (180, 100), GIUA)
    b.anh()
    hong.sua()
    b.re((205, 105))
    ghep = b.anh()
    b.c._redraw()
    assert np.abs(b.anh().astype(int) - ghep).max() <= 4


@pytest.mark.parametrize("cho", ["space", "update", "touch", "load"])
def test_loi_luc_refresh(d, hong, cho):
    line(d, (0, 0), (100, 0))
    line(d, (0, 80), (100, 80))
    b = hong(d)
    if cho == "load":
        d.add_layer("L")                                    # layer đổi: dựng lại hết
    moi = line(d, (0, 40), (100, 40))
    hong.pha(*{"space": (b.ctx.space, "parts"), "update": (b.c._scene, "update"), "touch": (render, "draw_segments"),
               "load": (b.c._scene, "load")}[cho])
    b.c.refresh()
    hong.sua()
    b.c.refresh()
    assert b.co_net((30, 40)) and b.co_net((30, 0))
    b.bam((30, 40))
    assert b.c.selection == [moi]


def test_loi_luc_danh_dau_nhom_chon(d, hong):
    line(d, (0, 0), (100, 0))
    b = hong(d)
    hong.pha(b.c._marked, "load")
    b.bam((30, 0))
    hong.sua()
    b.c.refresh()
    assert len(b.c._grips) == 3 and b.c._marked.chunks


def test_loi_luc_ve_tung_phan(d, hong):
    line(d, (0, 0), (100, 0))
    b = hong(d)
    b.lan((50, 0), 2)
    lan = []
    hong.pha(render, "draw_segments")
    goc = b.c._back.draw
    b.c._back.draw = lambda *a: lan.append(1) or goc(*a)
    b.chay(0.1)
    assert isinstance(b.c.fault, ZeroDivisionError) and len(lan) <= 3
    assert b.co_net((60, 0))                                # ảnh tạm vẫn còn
    hong.sua()
    b.re((50, 10))
    b.chay()
    ghep = b.anh()
    b.c._redraw()
    assert (b.anh() == ghep).all()


def test_loi_o_cho_khac_van_ghi_log(d, hong, caplog):
    line(d, (0, 0), (100, 0))
    b = hong(d)
    hong.pha(b.ctx.space, "pick")
    b.bam((50, 20), (50, 20))
    assert caplog.text.count("ZeroDivisionError: thử") == 1
    hong.pha(b.ctx.space, "window")
    b.c._corner = (0, 0)
    b.bam((50, 20))
    assert caplog.text.count("ZeroDivisionError: thử") == 2


def test_phim_cua_khung_ve_bi_loi(d, hong):
    b = hong(d)
    hong.pha(b.r, "repeat")
    b.phim(Qt.Key_Space)
    assert b.chu == []


def test_loi_ngoai_chuot_phim(d, hong):
    """Đồng hồ, đổi cỡ, hiện khung, `refresh` gọi từ cửa sổ: lỗi không được lọt ra ngoài."""
    b = hong(d)
    for o, ten, lam in ((b.c._back, "drop", b.c._redraw), (b.ctx.space, "sync", b.c.refresh),
                        (b.ctx.space, "extents", lambda: b.c.resizeEvent(None)),
                        (b.ctx.space, "extents", lambda: b.c.showEvent(None))):
        b.c.fault, b.c._fit_again = None, True
        hong.pha(o, ten)
        lam()
        assert isinstance(b.c.fault, ZeroDivisionError), ten
        hong.sua()


# ---------------------------------------------------------------- mất lần thả nút

def _mat_tieu_diem(b, ly_do):
    QtWidgets.QApplication.sendEvent(b.c, QtGui.QFocusEvent(QtCore.QEvent.FocusOut, ly_do))


def _mat_tha_nut(b, cach):
    if cach == "rê":
        b.re((70, 40))
    elif cach == "ẩn":
        b.c.hide()
        b.c.show()
    else:
        _mat_tieu_diem(b, Qt.ActiveWindowFocusReason)


CACH = pytest.mark.parametrize("cach", ["rê", "ẩn", "mất tiêu điểm"])


@CACH
def test_keo_ma_mat_lan_tha(d, ban, cach):
    line(d, (0, 0), (100, 50))
    b = ban(d)
    QTest.mousePress(b.c, GIUA, Qt.NoModifier, b.o((50, 25)))
    _mat_tha_nut(b, cach)
    truoc = b.c.to_screen((0, 0))
    b.re((60, 30))
    b.re((20, 10))
    assert b.c.to_screen((0, 0)) == truoc
    assert b.c.cursor().shape() == Qt.BlankCursor


@CACH
@pytest.mark.parametrize("cho", [(100, 0), (50, 40)])       # nút nắm; chỗ trống: khung chọn
def test_nhan_ma_mat_lan_tha(d, ban, cach, cho):
    p = line(d, (0, 0), (100, 0))
    b = ban(d)
    b.bam((30, 0))
    QTest.mousePress(b.c, TRAI, Qt.NoModifier, b.o(cho))
    assert b.c._hot or b.c._corner
    _mat_tha_nut(b, cach)
    assert b.c._hot is None and b.c._corner is None and b.c.selection == [p]


@CACH
@pytest.mark.parametrize("cho", [(100, 0), (50, 40)])
def test_bam_2_lan_khong_bi_mat(d, ban, cach, cho):
    line(d, (0, 0), (100, 0))
    b = ban(d)
    b.bam((30, 0), cho)
    _mat_tha_nut(b, cach)
    assert b.c._hot or b.c._corner


def test_tieu_diem_sang_dong_lenh_khong_huy_gi(d, ban):
    line(d, (0, 0), (100, 0))
    b = ban(d)
    b.lenh("LINE")
    b.bam((10, 10))
    hoi = b.r.ask
    QTest.mousePress(b.c, GIUA, Qt.NoModifier, b.o((50, 25)))
    truoc = b.c.to_screen((0, 0))
    _mat_tieu_diem(b, Qt.OtherFocusReason)
    assert b.r.ask is hoi
    b.re((60, 30), GIUA)
    assert b.c.to_screen((0, 0)) != truoc


# ---------------------------------------------------------------- vẽ từng phần

def test_ho_mep_duoc_ve_truoc(d, ban, monkeypatch):
    """Thu nhỏ: phần hở mép phải có hình trước khi cả ảnh được vẽ lại cho nét."""
    for k in range(60):
        line(d, (k * 10, 0), (k * 10, 600))
    b = ban(d)
    b.lan((300, 300), 8)
    b.chay()
    monkeypatch.setattr(render, "PIECE", 20)
    b.c._scene.load(e.dxf.handle for e in d.entities())
    monkeypatch.setattr("jig2d3d.ui.draft.canvas.SLICE", 0)
    b.lan((300, 300), -8)
    b.anh()
    assert not b.co_net((20, 300))
    sheet = b.c._back.sheet
    while b.c._back.sheet is sheet:
        QtWidgets.QApplication.processEvents()
    assert b.c._back.working and b.co_net((20, 300)) and b.co_net((570, 100))
    b.chay()
    ghep = b.anh()
    b.c._redraw()
    assert (b.anh() == ghep).all()


def test_sua_net_khi_dang_ve_do(d, ban, monkeypatch):
    for k in range(60):
        line(d, (k * 10, 0), (k * 10, 600))
    b = ban(d)
    monkeypatch.setattr("jig2d3d.ui.draft.canvas.SLICE", 0)
    b.lan((300, 300), 1)
    b.anh()
    QtWidgets.QApplication.processEvents()
    line(d, (0, 305), (600, 305))
    b.c.refresh()
    assert b.co_net((305, 305))                             # thấy ngay trên ảnh tạm
    b.chay()
    assert b.co_net((305, 305)) and not b.c._back.working
    ghep = b.anh()
    b.c._redraw()
    assert (b.anh() == ghep).all()


# ---------------------------------------------------------------- phép vẽ

def test_net_dut_chay_lien_qua_dinh():
    s = np.array([(0, 0, 4, 0), (4, 0, 25, 0)], float)
    got = render.dashes(s, np.array([0.0, 4.0]), 6, 4)
    gan(got[:, [0, 2]].ravel().tolist(), [0, 4, 4, 6, 10, 16, 20, 25])


def test_cat_net_vuon_xa():
    s = np.array([(-1e9, 5, 1e9, 5), (1, 1, 2, 2), (-1e9, 1e9, 1e9, 2e9)], float)
    got, rows, head = render.clip(s, 0, 0, 800, 600)
    assert rows.tolist() == [0, 1]
    assert np.abs(got[0]).max() < 2000 and got[0, 1] == got[0, 3] == 5
    assert head[0] == pytest.approx(0.5, abs=1e-5) and head[1] == 0


# ---------------------------------------------------------------- tốc độ

@pytest.fixture(scope="module")
def nang():
    """60.000 pad chữ nhật, 300 cột."""
    d = Draft.new()
    with d.step("Gerber"):
        for k in range(60000):
            x, y = k % 300 * 2.0, k // 300 * 2.0
            d.add("LWPOLYLINE", {}, points=[(x, y), (x + 1.5, y), (x + 1.5, y + 1), (x, y + 1)], closed=True)
    return d


def _trung_vi(b, lam, n=15):
    """ms, trung vị của `lam(k)` rồi vẽ xong khung hình."""
    t = []
    for k in range(n):
        dau = time.perf_counter()
        lam(k)
        b.c.repaint()
        t.append(time.perf_counter() - dau)
    return statistics.median(t) * 1000


def test_toc_do_60000(nang, ban):
    b = ban(nang, size=(1600, 900))
    giua = (300, 200)
    for nac in (0, 6):                                      # cả bản vẽ, rồi phóng to 3 lần
        b.lan(giua, nac)
        b.c._redraw()
        b.c.repaint()
        QTest.mousePress(b.c, GIUA, Qt.NoModifier, QtCore.QPoint(800, 450))

        def keo(k):
            at = QtCore.QPointF(800 - 37 * (k + 1), 450 + 11 * (k + 1))
            ev = QtGui.QMouseEvent(QtCore.QEvent.MouseMove, at, at, Qt.NoButton, GIUA, Qt.NoModifier)
            QtWidgets.QApplication.sendEvent(b.c, ev)
        assert _trung_vi(b, keo) < 30
        QTest.mouseRelease(b.c, GIUA, Qt.NoModifier, QtCore.QPoint(245, 615))
    b.c.fit()
    b.c.repaint()
    assert _trung_vi(b, lambda k: b.lan(giua, 1 if k % 6 < 3 else -1)) < 30


def test_re_chuot_60000(nang, ban):
    b = ban(nang, size=(1600, 900))
    b.lenh("LINE")
    b.bam((100, 100))
    b.c.repaint()
    renders = b.c._back.renders
    assert _trung_vi(b, lambda k: b.re((150 + 9 * k, 120 + 5 * k))) < 16
    assert b.c._back.renders == renders


@pytest.fixture(scope="module")
def nang_tron():
    """60.000 pad tròn."""
    d = Draft.new()
    with d.step("Gerber"):
        for k in range(60000):
            d.add("CIRCLE", {"center": (k % 300 * 2.0, k // 300 * 2.0), "radius": 0.7})
    return d


def lan_deu(b, nac, nghi=0.1):
    """Lăn từng nấc cách nhau `nghi` giây như tay người -> ms vòng sự kiện bị chặn lâu nhất ở mỗi nấc."""
    out = []
    for k in nac:
        t = time.perf_counter()
        b.lan((300, 200), k)
        out.append(max((time.perf_counter() - t) * 1000, *b.chay(nghi)))
    return out


@pytest.mark.parametrize("chon", [False, True])
@pytest.mark.parametrize("ten", ["nang", "nang_tron"])
def test_lan_chuot_khong_khung(ten, chon, ban, request):
    b = ban(request.getfixturevalue(ten), size=(1600, 900))
    if chon:
        b.phim(Qt.Key_A, mod=Qt.ControlModifier)
    b.c.repaint()
    lau = sorted(lan_deu(b, [1] * 6 + [-1] * 8))
    assert lau[-3] < 30 and lau[-1] < 60, lau               # máy bận có thể chen vào 1, 2 nấc
    b.chay()
    assert not b.c._back.working and not b.c._front.working
