"""Tìm nét theo vị trí, chọn khung, bắt điểm của Thiết kế 2D."""
import math
import statistics
import time

import numpy as np
import pytest

from jig2d3d.core.draft import shapes as sh
from jig2d3d.core.draft.document import Draft
from jig2d3d.core.draft.space import SNAPS, Space


@pytest.fixture
def d():
    return Draft.new()


def them(d, kind, attribs, **data):
    with d.step("Vẽ"):
        return d.add(kind, attribs, **data)


def line(d, p, q, **a):
    return them(d, "LINE", {"start": p, "end": q, **a})


def tron(d, c, r, **a):
    return them(d, "CIRCLE", {"center": c, "radius": r, **a})


def chen(d, ten, p, **a):
    return them(d, "INSERT", {"name": ten, "insert": p, **a})


def bat(d, p, kinds=SNAPS, reach=0.5, base=None):
    return Space(d).snap(p, reach, kinds if isinstance(kinds, tuple) else (kinds,), base)


def la(got, p, kind):
    assert got is not None and got[1] == kind
    assert got[0] == pytest.approx(p, abs=1e-6)


# ---------------------------------------------------------------- từng loại bắt điểm

def test_end(d):
    line(d, (0, 0), (10, 4))
    them(d, "ARC", {"center": (20, 0), "radius": 5, "start_angle": 0, "end_angle": 90})
    la(bat(d, (0.2, 0.1)), (0, 0), "END")
    la(bat(d, (10.1, 3.8)), (10, 4), "END")
    la(bat(d, (20.1, 5.1)), (20, 5), "END")
    assert bat(d, (9, 3.6), "END") is None


def test_mid(d):
    line(d, (0, 0), (10, 4))
    them(d, "ARC", {"center": (20, 0), "radius": 5, "start_angle": 0, "end_angle": 90})
    them(d, "LWPOLYLINE", {}, points=[(0, 20, 0, 0, 0), (10, 20, 0, 0, 1), (10, 30, 0, 0, 0)])
    la(bat(d, (5.1, 2.2)), (5, 2), "MID")
    la(bat(d, (23.5, 3.6), "MID"), (20 + 5 * math.sqrt(0.5), 5 * math.sqrt(0.5)), "MID")
    la(bat(d, (5, 20.1)), (5, 20), "MID")
    la(bat(d, (15.1, 25), "MID"), (15, 25), "MID")


def test_cen(d):
    tron(d, (3, 4), 2)
    them(d, "ARC", {"center": (100, 0), "radius": 50, "start_angle": 80, "end_angle": 100})       # tâm nằm ngoài hộp bao
    them(d, "LWPOLYLINE", {}, points=[(0, -100, 0, 0, 0.1), (10, -100, 0, 0, 0)])
    la(bat(d, (3.2, 4.1)), (3, 4), "CEN")
    la(bat(d, (100.2, 0.1)), (100, 0), "CEN")
    la(bat(d, (5, -100 + 5 * 0.99 / 0.2 + 0.1)), (5, -100 + 5 * 0.99 / 0.2), "CEN")
    assert bat(d, (4.2, 4.1), "CEN") is None


def test_qua(d):
    tron(d, (0, 0), 5)
    them(d, "ARC", {"center": (20, 0), "radius": 5, "start_angle": 45, "end_angle": 135})
    la(bat(d, (0.2, -5.1)), (0, -5), "QUA")
    la(bat(d, (20.2, 5.1), "QUA"), (20, 5), "QUA")
    assert bat(d, (25, 0), "QUA") is None                       # không nằm trên cung


def test_int(d):
    line(d, (0, 0), (10, 10))
    line(d, (0, 10), (10, 0.0))
    tron(d, (20, 0), 5)
    line(d, (20, 3), (30, 3))
    la(bat(d, (5.2, 5.1)), (5, 5), "INT")
    la(bat(d, (24.1, 3.1)), (24, 3), "INT")
    line(d, (40, 0), (41, 0))
    line(d, (42, -1), (42, 1))
    assert bat(d, (41.9, 0), "INT", 2) is None                  # kéo dài ra mới cắt thì không tính


def test_per(d):
    line(d, (0, 0), (10, 0))
    tron(d, (20, 0), 5)
    la(bat(d, (3.2, 0.1), "PER", base=(3, 7)), (3, 0), "PER")
    la(bat(d, (20 - 3.1, 4), "PER", base=(14, 8)), (17, 4), "PER")
    la(bat(d, (23, -4.1), "PER", base=(14, 8)), (23, -4), "PER")
    assert bat(d, (3.2, 0.1), "PER") is None
    assert bat(d, (9.9, 0), "PER", base=(12, 5)) is None        # chân vuông góc nằm ngoài nét


@pytest.mark.parametrize("s", [1, -1])
def test_tan(d, s):
    tron(d, (10, 0), 5)
    la(bat(d, (7.4, 4.4 * s), "TAN", base=(0, 0)), (7.5, 4.330127019 * s), "TAN")
    assert bat(d, (7.4, 4.4 * s), "TAN") is None
    assert bat(d, (7.4, 4.4 * s), "TAN", base=(11, 0)) is None


def test_tan_tren_cung_phai_nam_trong_cung(d):
    them(d, "ARC", {"center": (10, 0), "radius": 5, "start_angle": 90, "end_angle": 180})
    la(bat(d, (7.4, 4.4), "TAN", base=(0, 0)), (7.5, 4.330127019), "TAN")
    assert bat(d, (7.4, -4.4), "TAN", 3, base=(0, 0)) is None


def test_nea(d):
    line(d, (0, 0), (10, 0))
    tron(d, (20, 0), 5)
    la(bat(d, (3.3, 0.2)), (3.3, 0), "NEA")
    la(bat(d, (20 + 3 * 1.02, 4 * 1.02), "NEA"), (23, 4), "NEA")
    assert bat(d, (3.3, 0.6)) is None


def test_cen_khi_re_len_duong_tron(d):
    """Như AutoCAD: con trỏ nằm trên đường tròn, cung là bắt tâm; gần điểm 1/4 thì điểm 1/4 hơn."""
    tron(d, (20, 0), 5)
    them(d, "ARC", {"center": (100, 0), "radius": 50, "start_angle": 80, "end_angle": 100})
    la(bat(d, (23.1, 4.1)), (20, 0), "CEN")
    la(bat(d, (24.9, 0.3)), (25, 0), "QUA")
    la(bat(d, (100 + 50 * math.cos(1.5), 50 * math.sin(1.5))), (100, 0), "CEN")
    assert bat(d, (22, 2)) is None                              # trong lòng, xa cả nét lẫn tâm
    assert bat(d, (23.1, 4.1), ("QUA", "NEA"))[1] == "NEA"
    tron(d, (20, 0), 4.5)
    tron(d, (19, 0), 5)
    la(bat(d, (20 - 3, 4), reach=1), (20, 0), "CEN")            # nhiều đường tròn: lấy đường gần con trỏ nhất


def test_cen_khi_re_len_elip(d):
    them(d, "ELLIPSE", {"center": (50, 0), "major_axis": (10, 0), "ratio": 0.5})
    la(bat(d, (50 + 10 * math.cos(1), 5 * math.sin(1) + 0.1)), (50, 0), "CEN")
    assert bat(d, (53, 1)) is None


def test_cen_va_tan_per_khi_co_base(d):
    """Có base: TAN / PER chỉ hơn tâm khi điểm của nó gần con trỏ hơn (khoảng cách tới đường tròn + nửa reach)."""
    tron(d, (10, 0), 5)
    goc = lambda do: (10 + 5 * math.cos(math.radians(do)), 5 * math.sin(math.radians(do)))  # noqa: E731
    base, t = (0, 0), (7.5, 4.330127019)                        # tiếp điểm ở góc 120 độ
    la(bat(d, goc(119), base=base), t, "TAN")                   # cách tiếp điểm 0,09
    la(bat(d, goc(116), base=base), (10, 0), "CEN")             # cách 0,35: trong reach 0,5 nhưng xa hơn nửa reach
    la(bat(d, goc(116), ("PER", "TAN"), base=base), t, "TAN")
    b2 = (10 + 9 * math.cos(1), 9 * math.sin(1))
    chan = (10 + 5 * math.cos(1), 5 * math.sin(1))
    la(bat(d, (chan[0] + 0.05, chan[1]), base=b2), chan, "PER")


def test_uu_tien(d):
    """NEA luôn gần nhất nhưng chỉ dùng khi không có gì khác; END hơn INT hơn MID."""
    line(d, (0, 0), (10, 0))
    line(d, (4.7, -3), (4.7, 3))
    assert bat(d, (4.95, 0.1))[1] == "INT"
    assert bat(d, (4.95, 0.1), ("MID", "NEA"))[1] == "MID"
    line(d, (5.3, 0), (5.3, 2))
    la(bat(d, (4.95, 0.1)), (5.3, 0), "END")
    assert bat(d, (4.95, 0.1), ("NEA",))[1] == "NEA"
    got = bat(d, (0.1, 0.1))
    assert all(type(v) is float for v in got[0])


def test_xa_goc(d):
    line(d, (1e6, 2e6), (1e6 + 10, 2e6 + 5))
    la(bat(d, (1e6 + 5.1, 2e6 + 2.4)), (1e6 + 5, 2e6 + 2.5), "MID")


# ---------------------------------------------------------------- ellipse, spline, chữ, block

def test_ellipse_spline_chu(d):
    them(d, "ELLIPSE", {"center": (0, 0), "major_axis": (10, 0), "ratio": 0.5, "start_param": 0, "end_param": math.pi})
    them(d, "ELLIPSE", {"center": (50, 0), "major_axis": (10, 0), "ratio": 0.5})
    la(bat(d, (10.1, 0)), (10, 0), "END")
    la(bat(d, (-10.1, 0)), (-10, 0), "END")
    la(bat(d, (0.1, 5.1)), (0, 5), "MID")
    la(bat(d, (50.1, 0.1)), (50, 0), "CEN")
    assert bat(d, (60, 0), ("END", "MID")) is None                              # elip trọn vòng không có đầu mút
    them(d, "SPLINE", {"degree": 3}, control_points=[(0, 20), (5, 30), (10, 10), (15, 20)], knots=[0, 0, 0, 0, 1, 1, 1, 1])
    la(bat(d, (0.1, 20.1)), (0, 20), "END")
    la(bat(d, (15.1, 20.1)), (15, 20), "END")
    them(d, "TEXT", {"text": "A", "height": 3, "insert": (0, 50)})
    them(d, "TEXT", {"text": "A", "height": 3, "insert": (28, 48), "align_point": (30, 50), "halign": 1, "valign": 2})
    them(d, "MTEXT", {"char_height": 3, "insert": (60, 50)}, text="A")
    for p in ((0, 50), (30, 50), (60, 50)):
        la(bat(d, (p[0] + 0.1, p[1]), "END"), p, "END")


def test_trung_diem_cung_elip_theo_do_dai(d):
    e = them(d, "ELLIPSE", {"center": (0, 0), "major_axis": (10, 0), "ratio": 0.3, "start_param": 0, "end_param": math.pi / 2})
    (x, y), _ = bat(d, (9, 1), "MID", 9)
    pts = np.array([(p.x, p.y) for p in e.vertices(np.linspace(0, math.pi / 2, 20001))])
    dai = np.concatenate(([0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))))
    assert np.interp(dai[-1] / 2, dai, pts[:, 0]) == pytest.approx(x, abs=1e-5)
    assert (x / 10) ** 2 + (y / 3) ** 2 == pytest.approx(1)


@pytest.fixture
def khoi(d):
    """Block A: 2 nét chéo cắt ở (5, 5), đường tròn tâm (20, 5) r 5; block B chứa A dời (100, 0), xoay 90 độ."""
    a = d.doc.blocks.new("A")
    a.add_line((0, 0), (10, 10))
    a.add_line((0, 10), (10, 0))
    a.add_circle((20, 5), 5)
    d.doc.blocks.new("B").add_blockref("A", (100, 0), dxfattribs={"rotation": 90})
    return d


@pytest.mark.parametrize("ten, f", [("A", lambda x, y: (x + 1000, y)), ("B", lambda x, y: (1100 - y, x))])
def test_bat_diem_trong_block(khoi, ten, f):
    d = khoi
    e = chen(d, ten, (1000, 0))
    sp = Space(d)
    for p, kind in (((10, 10), "END"), ((5, 5), "INT"), ((20, 5), "CEN"), ((20, 10), "QUA"), ((2, 2), "NEA")):
        la(sp.snap(f(*p), 0.3), f(*p), kind)
    la(sp.snap(f(5, 5), 0.3, ("MID",)), f(5, 5), "MID")
    la(sp.snap(f(2.1, 2), 0.3, ("PER",), f(4, 0)), f(2, 2), "PER")
    t = (20 - 2.5, 5 + 4.330127019)
    la(sp.snap(f(*t), 0.3, ("TAN",), f(10, 5)), f(*t), "TAN")
    x, y = f(2, 2)
    assert sp.pick((x, y), 0.3) is e
    assert sp.window((x + 0.1, y + 0.1), (x - 0.1, y - 0.1)) == [e] and sp.window((x - 0.1, y - 0.1), (x + 0.1, y + 0.1)) == []


def test_int_giua_block_va_net_le(khoi):
    d = khoi
    chen(d, "A", (1000, 0))
    line(d, (1000, 2), (1010, 2))
    la(Space(d).snap((1002.1, 2.1), 0.3), (1002, 2), "INT")


def test_re_len_duong_tron_trong_block(khoi):
    chen(khoi, "B", (1000, 0))
    la(bat(khoi, (1100 - 9, 23)), (1095, 20), "CEN")            # điểm (23, 9) trên đường tròn của A
    chen(khoi, "A", (0, 200), xscale=2)
    la(bat(khoi, (46, 209)), (40, 205), "CEN")                  # thành elip


def test_diem_chen(khoi):
    """Điểm chèn nằm xa hình của block vẫn bắt được, block con cũng vậy."""
    d = khoi
    chen(d, "B", (1000, -50))
    la(bat(d, (1000.1, -50.1)), (1000, -50), "END")
    la(bat(d, (1100.1, -50.1)), (1100, -50), "END")


def test_block_keo_lech_ti_le(khoi):
    """Đường tròn trong block phóng lệch tỉ lệ thành elip: vẫn bắt được tâm."""
    chen(khoi, "A", (0, 0), xscale=2)
    la(bat(khoi, (40.1, 5)), (40, 5), "CEN")


def test_net_an_trong_block_khong_bat(d):
    d.add_layer("AN")
    b = d.doc.blocks.new("K")
    b.add_line((0, 0), (1, 0))
    b.add_line((0, 5), (1, 5), dxfattribs={"layer": "AN"})
    e = chen(d, "K", (10, 0))
    sp = Space(d)
    assert sp.pick((10.5, 5), 0.3) is e and sp.snap((11, 5), 0.3)[1] == "END"
    d.set_layer("AN", on=False)
    sp.sync()
    assert sp.pick((10.5, 5), 0.3) is None and sp.snap((11, 5), 0.3) is None
    assert sp.pick((10.5, 0), 0.3) is e


@pytest.mark.parametrize("long_nhau", [False, True])
def test_block_tren_layer_tat_hay_dong_bang(d, long_nhau):
    """Như AutoCAD: layer của block tắt thì chỉ mất nét theo layer đó, đóng băng thì mất cả block."""
    d.add_layer("L1")
    d.add_layer("L2")
    b = d.doc.blocks.new("K")
    b.add_line((0, 0), (1, 0))
    b.add_line((0, 5), (1, 5), dxfattribs={"layer": "L2"})
    d.doc.blocks.new("CHI 0").add_line((0, 9), (1, 9))
    if long_nhau:
        for ten in ("K", "CHI 0"):
            d.doc.blocks.new(f"CHA {ten}").add_blockref(ten, (0, 0), dxfattribs={"layer": "L1"})
        e, trong = chen(d, "CHA K", (0, 0)), chen(d, "CHA CHI 0", (0, 0))
    else:
        e, trong = chen(d, "K", (0, 0), layer="L1"), chen(d, "CHI 0", (0, 0), layer="L1")
    sp = Space(d)
    assert sp.pick((0.5, 0), 0.3) is e and sp.pick((0.5, 9), 0.3) is trong
    d.set_layer("L1", on=False)
    sp.sync()
    assert sp.pick((0.5, 0), 0.3) is None and sp.pick((0.5, 9), 0.3) is None
    assert sp.pick((0.5, 5), 0.3) is e and sp.snap((1, 5), 0.3)[1] == "END"
    assert sp.window((-1, -1), (20, 20)) == [e] and len(sp.parts(e.dxf.handle)) == 1
    d.set_layer("L1", on=True, frozen=True)
    sp.sync()
    assert sp.pick((0.5, 5), 0.3) is None and sp.snap((1, 5), 0.3) is None
    assert sp.window((-1, -1), (20, 20)) == [] and sp.parts(e.dxf.handle) == []


def test_block_co_net_hong_van_chon_va_bat_diem(d):
    b = d.doc.blocks.new("K")
    b.add_ellipse((0, 0), (0, 0, 5), 0.5)
    b.add_line((0, 0), (10, 0))
    e = chen(d, "K", (0, 0))
    sp = Space(d)
    assert sp.pick((3, 0), 0.3) is e and sp.window((-1, -1), (20, 20)) == [e]
    la(sp.snap((10, 0.1), 0.3), (10, 0), "END")


# ---------------------------------------------------------------- chọn

def test_pick_gan_nhat(d):
    a, b = line(d, (0, 0), (10, 0)), line(d, (0, 1), (10, 1))
    to = tron(d, (5, 0), 100)
    sp = Space(d)
    assert sp.pick((5, 0.4), 2) is a and sp.pick((5, 0.6), 2) is b
    assert sp.pick((5, 50), 2) is None and sp.pick((5, 99), 2) is to
    tren = line(d, (0, 0), (10, 0))
    sp.sync()
    assert sp.pick((5, 0.1), 2) is tren                         # trùng nhau: nét vẽ sau nằm trên
    assert Space(Draft.new()).pick((0, 0), 1) is None


def test_chon_khung(d):
    trong, ngang = line(d, (1, 1), (2, 2)), line(d, (3, 3), (30, 3))
    to, cheo = tron(d, (0, 0), 50), line(d, (20, 0), (0, 20))
    sp = Space(d)
    assert sp.window((0, 0), (5, 5)) == [trong]
    assert sp.window((5, 5), (0, 0)) == [trong, ngang]
    assert sp.window((5, 0), (0, 5)) == [trong, ngang]
    assert sp.window((8, 8), (7, 7)) == []                      # hộp bao của nét chéo phủ khung nhưng nét không chạm
    assert sp.window((11, 11), (8, 8)) == [cheo]
    assert sp.window((60, 60), (-60, -60)) == [trong, ngang, to, cheo]
    assert sp.window((-60, -60), (60, 60)) == [trong, ngang, to, cheo]


def test_bo_layer_tat_dong_bang(d):
    for ten in ("TAT", "BANG", "KHOA"):
        d.add_layer(ten)
    a, b = line(d, (0, 0), (10, 0), layer="TAT"), line(d, (0, 20), (10, 20), layer="BANG")
    c = line(d, (0, 40), (10, 40), layer="KHOA")
    sp = Space(d)
    assert sp.pick((3, 0), 1) is a and sp.pick((3, 20), 1) is b
    d.set_layer("TAT", on=False)
    d.set_layer("BANG", frozen=True)
    d.set_layer("KHOA", locked=True)
    for s in (sp, Space(d)):
        s.sync()
        for y in (0, 20):
            assert s.pick((3, y), 1) is None and s.snap((0, y), 1) is None
        assert s.window((-1, -1), (50, 50)) == s.window((50, 50), (-1, -1)) == [c]
        assert s.pick((3, 40), 1) is c and s.snap((0, 40), 1)[1] == "END"
        assert s.parts(a.dxf.handle) == [] and [v.tolist() for v in s.extents()] == [[0, 40], [10, 40]]
    d.set_layer("TAT", on=True)
    sp.sync()
    assert sp.pick((3, 0), 1) is a


# ---------------------------------------------------------------- cập nhật

def doi(d, e, p, q):
    with d.step("Sửa"):
        d.change(e)
        sh.write_curve(e, ("L", p, q))


def test_sync_sau_hoan_tac(d):
    e = line(d, (0, 0), (10, 0))
    sp = Space(d)
    doi(d, e, (0, 50), (10, 50))
    sp.sync()
    assert sp.pick((3, 0), 1) is None and sp.pick((3, 50), 1) is e and sp.snap((0, 50), 1)[1] == "END"
    d.undo()
    sp.sync()
    assert sp.pick((3, 0), 1) is e and sp.pick((3, 50), 1) is None and sp.snap((0, 50), 1) is None


def test_sync_them_xoa(d):
    a = line(d, (0, 0), (10, 0))
    sp = Space(d)
    b = line(d, (0, 5), (10, 5))
    with d.step("Xoá"):
        d.remove(a)
    sp.sync()
    assert sp.pick((3, 0), 1) is None and sp.pick((3, 5), 1) is b and sp.window((-1, -1), (20, 20)) == [b]
    assert sp.outline(a.dxf.handle) == []
    d.undo()
    sp.sync()
    assert sp.pick((3, 0), 1) is a and sp.window((-1, -1), (20, 20)) == [a, b]


def test_sync_sua_net_cung_luc_doi_layer(d):
    """Đổi layer làm mất danh sách nét đã đổi: nét sửa, thêm, xoá trước đó vẫn phải cập nhật đủ."""
    a, b = line(d, (-1, 0), (10, 0)), line(d, (0, 5), (10, 5))
    sp = Space(d)
    giu = sp.outline(b.dxf.handle)[0]
    doi(d, a, (-2, 0), (10, 0))
    c = line(d, (0, 9), (10, 9))
    d.add_layer("X", 1)
    sp.sync()
    la(sp.snap((-2, 0), 0.1), (-2, 0), "END")
    assert sp.pick((3, 9), 1) is c
    assert sp.outline(b.dxf.handle)[0] is giu                   # nét không đổi thì không dựng lại
    with d.step("Xoá"):
        d.remove(c)
    d.set_layer("0", color=1)
    sp.sync()
    assert sp.pick((3, 9), 1) is None
    assert sp.parts(b.dxf.handle)[0][:2] == ((255, 0, 0), "0")


def test_parts_nho_lai(khoi):
    e = chen(khoi, "A", (0, 0))
    sp = Space(khoi)
    h = e.dxf.handle
    assert sp.parts(h) is sp.parts(h) and len(sp.parts(h)) == 3
    assert [p.tolist() for p in sp.outline(h)] == [p.tolist() for p in sh.outline(khoi, e)]


def test_khung_ban_ve(d):
    sp = Space(d)
    assert sp.extents() is None and sp.snap((0, 0), 1) is None and sp.window((0, 0), (1, 1)) == []
    line(d, (-3, 2), (7, 4))
    tron(d, (20, 0), 5)
    sp.sync()
    lo, hi = sp.extents()
    assert lo == pytest.approx([-3, -5], abs=0.01) and hi == pytest.approx([25, 5], abs=0.01)


# ---------------------------------------------------------------- tốc độ

def _trung_vi(f, n=50):
    t = []
    for k in range(n):
        t0 = time.perf_counter()
        f(k)
        t.append(time.perf_counter() - t0)
    return statistics.median(t) * 1000


def _luoi(d, n=60000, buoc=2.0):
    """n pad chữ nhật xếp lưới 300 cột."""
    with d.step("Gerber"):
        for k in range(n):
            x, y = k % 300 * buoc, k // 300 * buoc
            d.add("LWPOLYLINE", {}, points=[(x, y), (x + 1.5, y), (x + 1.5, y + 1), (x, y + 1)], closed=True)


def test_toc_do(d):
    _luoi(d)
    sp = Space(d)
    for reach in (0.5, 50):                                     # phóng to vừa phải; thu nhỏ cả nghìn nét quanh con trỏ
        for kinds in (SNAPS, ("INT", "NEA")):
            ms = _trung_vi(lambda k: sp.snap((200 + k * 1.7, 150 + k), reach, kinds, (0, 0)))
            assert ms < 16, (reach, kinds)


def _vuong_chong(d, n=900):
    """n hình vuông 5 mm chồng lên nhau quanh (0, 0), và 1 nét dài có đầu mút ở gần đó."""
    with d.step("Vẽ"):
        for k in range(n):
            x, y = -1 - k % 30 * 0.1, -1 - k // 30 * 0.1
            d.add("LWPOLYLINE", {}, points=[(x, y), (x + 5, y), (x + 5, y + 5), (x, y + 5)], closed=True)
    line(d, (0.01, 0.01), (300, 200))


@pytest.mark.parametrize("reach", [0.5, 3, 20])
def test_nhieu_net_chong_khong_bo_sot(d, reach):
    _vuong_chong(d)
    la(Space(d).snap((0, 0), reach, ("END",)), (0.01, 0.01), "END")


def test_toc_do_nhieu_net_chong(d):
    _vuong_chong(d)
    sp = Space(d)
    for reach in (0.5, 20):
        for kinds in (SNAPS, ("INT",)):
            ms = _trung_vi(lambda k: sp.snap((k * 0.03, k * 0.02), reach, kinds, (-50, 9)))
            assert ms < 16, (reach, kinds)


def test_toc_do_nhieu_block_quanh_con_tro(d):
    """200 block 50 nét chồng quanh con trỏ: trung vị vẫn dưới 16 ms, chỗ cắt nhau vẫn tìm ra."""
    b = d.doc.blocks.new("K")
    for k in range(25):
        b.add_line((k, 0), (k, 25))
        b.add_circle((k, 12), 3)
    for k in range(200):
        chen(d, "K", (k % 20 * 0.37, k // 20 * 0.61))
    sp = Space(d)
    for kinds in (SNAPS, ("INT",)):
        ms = _trung_vi(lambda k: sp.snap((10 + k * 0.1, 12 + k * 0.05), 1, kinds, (0, 0)))
        assert ms < 16, kinds
    assert sp.snap((10, 12), 1, ("INT",))[1] == "INT"


def test_sync_hong_giua_chung_thi_lan_sau_lam_lai(d, monkeypatch):
    """1 lần tính hỏng không được làm nét mất hẳn khỏi màn hình."""
    s = Space(d)
    e = line(d, (0, 0), (10, 0))
    monkeypatch.setattr(s, "_measure", lambda rows: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        s.sync()
    monkeypatch.undo()
    s.sync()
    assert s.pick((5, 0), 0.5) is e and s.snap((10, 0.1), 0.5)[1] == "END"
