"""Phép sửa của Thiết kế 2D: move … join, trim, extend, bo góc, chamfer."""
import math
import time

import ezdxf
import numpy as np
import pytest
from ezdxf.math import Matrix44
from shapely.geometry import Point, Polygon

from jig2d3d.core import sketch_geo as sk
from jig2d3d.core.draft import edits as ed
from jig2d3d.core.draft import shapes as sh
from jig2d3d.core.draft.document import Draft, DraftError
from jig2d3d.core.draft.space import Space
from jig2d3d.core.sketch_geo import SketchError


@pytest.fixture
def d():
    draft = Draft.new()
    draft.doc.appids.new("JIG2D3D")
    draft.doc.styles.add("ARIAL", font="arial.ttf")
    return draft


def them(d, kind, attribs, **data):
    with d.step("Vẽ"):
        return d.add(kind, attribs, **data)


def line(d, p, q, **a):
    return them(d, "LINE", {"start": p, "end": q, **a})


def tron(d, c, r, **a):
    return them(d, "CIRCLE", {"center": c, "radius": r, **a})


def cung(d, c, r, a0, a1, **a):
    return them(d, "ARC", {"center": c, "radius": r, "start_angle": a0, "end_angle": a1, **a})


def poly(d, pts, kin=False, **a):
    """pts: (x, y) hoặc (x, y, bulge)"""
    return them(d, "LWPOLYLINE", a, points=[(p[0], p[1], 0, 0, *(p[2:] or (0,))) for p in pts], closed=kin)


def chu_nhat(d, w=20, h=10, **a):
    return poly(d, [(0, 0), (w, 0), (w, h), (0, h)], True, **a)


def chen(d, ve):
    """Nét tạo bằng hàm add_… của ezdxf, đưa vào bản vẽ. ve(block) -> nét"""
    tam = d.doc.blocks.new_anonymous_block()
    e = ve(tam)
    tam.unlink_entity(e)
    with d.step("Vẽ"):
        return d.insert(e)


def lam(d, phep, *args, **kw):
    with d.step("Sửa"):
        return phep(d, *args, **kw)


def dien_tich(e):
    s = 0.0
    for p in sk.prims(sh.curve_of(e)):
        s += sk.cross(sk.at(p, 0), sk.at(p, 1)) / 2
        if p[0] == "A":
            s += p[2] ** 2 * (p[4] - math.sin(p[4])) / 2
    return abs(s)


def hop(d, e):
    pts = np.concatenate(sh.outline(d, e))
    return np.array([pts.min(axis=0), pts.max(axis=0)])


def la(cur, mong):
    """So 2 nét, đa tuyến so từng đỉnh."""
    assert cur[0] == mong[0]
    phang = lambda c: [v for x in c[1:] for v in np.ravel(np.array(x, float))]  # noqa: E731
    assert phang(cur) == pytest.approx(phang(mong), abs=1e-9)


def so_net(d):
    return sorted(e.dxftype() for e in d.entities())


# ---------------------------------------------------------------- bo góc

def test_fillet_hai_net_roi(d):
    a, b = line(d, (0, 0), (8, 0), layer="PHOI"), line(d, (10, 2), (10, 10), layer="PHOI")
    c = lam(d, ed.fillet, a, (5, 0), b, (10, 7), 2)
    la(sh.curve_of(c), ("A", (8, 2), 2, math.radians(270), math.pi / 2))
    la(sh.curve_of(a), ("L", (0, 0), (8, 0)))
    la(sh.curve_of(b), ("L", (10, 2), (10, 10)))
    assert c.dxf.layer == "PHOI"


def test_fillet_khac_layer_thi_cung_theo_layer_hien_hanh(d):
    d.add_layer("F2")
    d.layer = "F2"
    a, b = line(d, (0, 0), (10, 0), layer="PHOI", color=1), line(d, (10, 0), (10, 10), layer="THR", color=1)
    c = lam(d, ed.fillet, a, (5, 0), b, (10, 7), 2)
    assert (c.dxf.layer, c.dxf.color) == ("F2", 1)


def test_fillet_0(d):
    a, b = line(d, (0, 0), (8, 0)), line(d, (10, 2), (10, 10))
    assert lam(d, ed.fillet, a, (5, 0), b, (10, 7), 0) is None
    la(sh.curve_of(a), ("L", (0, 0), (10, 0)))
    la(sh.curve_of(b), ("L", (10, 0), (10, 10)))
    assert len(d.entities()) == 2


@pytest.mark.parametrize("p1, p2, tam", [((15, 0), (10, 7), (12, 2)), ((5, 0), (10, -7), (8, -2)),
                                         ((15, 0), (10, -7), (12, -2)), ((9.5, 0), (10, 0.2), (8, 2))])
def test_fillet_giu_phia_bam(d, p1, p2, tam):
    """Hai nét cắt nhau hình chữ thập: bấm phía nào giữ phía đó, kể cả khi bấm sát giao điểm hơn chỗ tiếp xúc."""
    a, b = line(d, (0, 0), (20, 0)), line(d, (10, -10), (10, 10))
    c = lam(d, ed.fillet, a, p1, b, p2, 2)
    assert sh.curve_of(c)[1] == pytest.approx(tam)
    assert sk.nearest(sh.curve_of(a), (0 if tam[0] < 10 else 20, 0))[0] < 1e-9
    assert sk.length(sh.curve_of(a)) == pytest.approx(8)


def test_fillet_trong_polyline(d):
    e = chu_nhat(d)
    h = e.dxf.handle
    assert lam(d, ed.fillet, e, (15, 0), e, (20, 6), 3) is e
    assert e.dxf.handle == h and e.closed and len(e) == 5
    assert dien_tich(e) == pytest.approx(200 - (4 - math.pi) * 9 / 4)
    lam(d, ed.fillet, e, (0, 6), e, (5, 0), 3)                  # góc ở chỗ khép vòng, bấm ngược thứ tự
    assert dien_tich(e) == pytest.approx(200 - 2 * (4 - math.pi) * 9 / 4)
    assert len(d.entities()) == 1


def test_fillet_doi_ban_kinh_goc_da_bo(d):
    e = chu_nhat(d)
    lam(d, ed.fillet, e, (10, 0), e, (20, 6), 3)
    lam(d, ed.fillet, e, (10, 0), e, (20, 6), 4)
    assert dien_tich(e) == pytest.approx(200 - (4 - math.pi) * 4)
    lam(d, ed.fillet, e, (10, 0), e, (20, 6), 0)
    assert dien_tich(e) == pytest.approx(200) and len(e) == 4


def test_fillet_polyline_khep_ma_chua_kin(d):
    e = poly(d, [(0, 0), (20, 0), (20, 10), (0, 10), (0, 0)])
    lam(d, ed.fillet, e, (5, 0), e, (0, 5), 2)
    assert e.closed and dien_tich(e) == pytest.approx(200 - (4 - math.pi))


def test_fillet_canh_khong_ke(d):
    e = chu_nhat(d)
    with pytest.raises(SketchError, match="kề nhau"):
        lam(d, ed.fillet, e, (10, 0), e, (10, 10), 2)
    with pytest.raises(SketchError, match="kề nhau"):
        lam(d, ed.fillet, e, (10, 0), e, (11, 0), 2)


def tiep_tuyen(c, *curves):
    """Mỗi đầu cung nằm đúng đầu 1 nét và nối trơn với nó."""
    arc = sh.curve_of(c)
    for k, q in enumerate(sk.ends(arc)):
        ok = []
        for cur in curves:
            for p in sk.prims(cur):
                off, x, t = sk.nearest(p, q)
                r = sk.unit(sk.sub(q, arc[1]))
                h = sk.unit(sk.sub(p[2], p[1])) if p[0] == "L" else sk.perp(sk.unit(sk.sub(q, p[1])))
                ok.append(off < 1e-6 and abs(sk.dot(r, h)) < 1e-6)
        assert any(ok), (k, q)


def test_fillet_line_cung(d):
    a, b = line(d, (-20, 0), (20, 0)), cung(d, (0, 0), 10, 0, 180)
    c = lam(d, ed.fillet, a, (18, 0), b, (0, 10), 2)            # phía ngoài, bên phải
    tiep_tuyen(c, sh.curve_of(a), sh.curve_of(b))
    x = math.sqrt(12 ** 2 - 2 ** 2)
    assert sh.curve_of(c)[1] == pytest.approx((x, 2))
    la(sh.curve_of(a), ("L", (x, 0), (20, 0)))
    assert sk.at(sh.curve_of(b), 1) == pytest.approx((-10, 0))


def test_fillet_line_khong_cham_cung(d):
    a, b = line(d, (0, 0), (30, 0)), cung(d, (10, 14), 10, 180, 360)
    c = lam(d, ed.fillet, a, (1, 0), b, (0.5, 12), 3)
    tiep_tuyen(c, sh.curve_of(a), sh.curve_of(b))
    assert sh.curve_of(c)[2] == 3 and sh.curve_of(c)[1][0] < 10


def _tron_va_net(d, loai):
    """Đường tròn cắt ngang 1 đường xiên từ (8.559, 10) tới (18.718, 15); loai "W": đường đó là đoạn cuối của đa tuyến hở."""
    a = tron(d, (10, 15), 2.111)
    if loai == "L":
        return a, line(d, (8.559, 10), (18.718, 15))
    return a, poly(d, [(8.559, 2), (8.559, 10), (18.718, 15)])


@pytest.mark.parametrize("truoc_tron", [True, False])
def test_fillet_bam_qua_dau_duong_thang(d, truoc_tron):
    """Bấm quá đầu (18.718, 15): giữ phía đầu đó."""
    a, b = _tron_va_net(d, "L")
    chon = [(a, (12.111, 15)), (b, (23.02, 15))]
    c = lam(d, ed.fillet, *(chon if truoc_tron else chon[::-1])[0], *(chon if truoc_tron else chon[::-1])[1], 1)
    giu = sh.curve_of(b)
    tiep_tuyen(c, sh.curve_of(a), giu)
    assert sh.curve_of(c)[2] == 1 and giu[2] == pytest.approx((18.718, 15)) and giu[1][0] > 10


@pytest.mark.parametrize("loai, cham", [("L", (3, 7.3)), ("W", (3, 7.3)), ("W", (23.02, 15))])
def test_fillet_bam_qua_dau_net_khong_loi_kho_hieu(d, loai, cham):
    """Bấm quá đầu nào thì cũng bo được, hoặc báo lý do."""
    a, b = _tron_va_net(d, loai)
    try:
        c = lam(d, ed.fillet, a, (12.111, 15), b, cham, 1)
    except SketchError as err:
        assert "quá lớn" in str(err) or "đa tuyến hở" in str(err)
    else:
        tiep_tuyen(c, sh.curve_of(a), sh.curve_of(b))
        assert sh.curve_of(c)[2] == 1


def test_fillet_cung_cung(d):
    a, b = cung(d, (0, 0), 10, 0, 180), cung(d, (16, 0), 10, 0, 180)
    c = lam(d, ed.fillet, a, (0, 10), b, (16, 10), 4)
    tiep_tuyen(c, sh.curve_of(a), sh.curve_of(b))
    assert sh.curve_of(c)[1] == pytest.approx((8, math.sqrt(14 ** 2 - 64)))


def test_fillet_duong_tron_giu_nguyen(d):
    a, b = line(d, (-20, 0), (20, 0)), tron(d, (0, 0), 10)
    c = lam(d, ed.fillet, a, (18, 0), b, (8, 6), 2)
    la(sh.curve_of(b), ("C", (0, 0), 10))
    tiep_tuyen(c, sh.curve_of(a), sh.curve_of(b))
    assert sh.curve_of(c)[1] == pytest.approx((math.sqrt(140), 2))


def test_fillet_song_song(d):
    a, b = line(d, (0, 0), (10, 0)), line(d, (14, 6), (-3, 6))
    c = lam(d, ed.fillet, a, (8, 0), b, (8, 6), 1)
    la(sh.curve_of(c), ("A", (10, 3), 3, math.radians(270), math.pi))
    la(sh.curve_of(b), ("L", (10, 6), (-3, 6)))


def test_fillet_line_voi_dau_polyline(d):
    """Như AutoCAD: LINE nhập vào đa tuyến."""
    w, b = poly(d, [(8, 0), (0, 0), (0, 5, 0.3), (-4, 8)]), line(d, (10, 2), (10, 10))
    got = lam(d, ed.fillet, b, (10, 7), w, (5, 0), 2)
    assert got is w and so_net(d) == ["LWPOLYLINE"]
    v = np.array([p[:2] for p in sh.curve_of(w)[1]])
    assert v == pytest.approx(np.array([(10, 10), (10, 2), (8, 0), (0, 0), (0, 5), (-4, 8)]))
    assert sh.curve_of(w)[1][-2][2] == pytest.approx(0.3)
    assert sh.curve_of(w)[1][1][2] == pytest.approx(-math.tan(math.pi / 8))


def test_fillet_hai_polyline_va_doan_giua(d):
    a, b = poly(d, [(0, 5), (0, 0), (10, 0)]), poly(d, [(10, 3), (10, 9), (20, 9)])
    with pytest.raises(SketchError, match="đa tuyến hở"):
        lam(d, ed.fillet, a, (0, 3), b, (10, 5), 1)
    lam(d, ed.fillet, a, (5, 0), b, (10, 5), 1)
    assert so_net(d) == ["LWPOLYLINE"] and len(a) == 6


def test_fillet_qua_lon(d):
    a, b = line(d, (0, 0), (8, 0)), line(d, (10, 2), (10, 10))
    e = chu_nhat(d)
    for args in ((a, (5, 0), b, (10, 7), 30), (e, (5, 0), e, (20, 5), 12)):
        with pytest.raises(SketchError, match="quá lớn"):
            lam(d, ed.fillet, *args)
    la(sh.curve_of(a), ("L", (0, 0), (8, 0)))
    la(sh.curve_of(b), ("L", (10, 2), (10, 10)))
    assert dien_tich(e) == 200 and len(d.entities()) == 3


def test_fillet_vua_het_net(d):
    """Bán kính ăn hết đúng chiều dài: nét dài 0 bị bỏ, không để lại."""
    a, b = line(d, (7, 0), (10, 0)), line(d, (10, 0), (10, 10))
    lam(d, ed.fillet, a, (8, 0), b, (10, 7), 3)
    assert so_net(d) == ["ARC", "LINE"] and a not in d.entities()


# ---------------------------------------------------------------- chamfer

def test_chamfer_2x3(d):
    a, b = line(d, (0, 0), (8, 0)), line(d, (10, 4), (10, 10))
    c = lam(d, ed.chamfer, a, (5, 0), b, (10, 7), 2, 3)
    la(sh.curve_of(c), ("L", (8, 0), (10, 3)))
    la(sh.curve_of(a), ("L", (0, 0), (8, 0)))
    la(sh.curve_of(b), ("L", (10, 3), (10, 10)))


@pytest.mark.parametrize("dao", [False, True])
def test_chamfer_polyline(d, dao):
    e = chu_nhat(d)
    bam = [(20, 6), (15, 0)] if dao else [(15, 0), (20, 6)]
    assert lam(d, ed.chamfer, e, bam[0], e, bam[1], 2, 3) is e
    v = np.array([p[:2] for p in sh.curve_of(e)[1]])
    assert v == pytest.approx(np.array([(0, 0), *([(17, 0), (20, 2)] if dao else [(18, 0), (20, 3)]), (20, 10), (0, 10)]))
    assert e.closed


def test_chamfer_loi(d):
    a, b = line(d, (0, 0), (8, 0)), line(d, (10, 4), (10, 10))
    for args, loi in (((a, (5, 0), b, (10, 7), 12, 1), "quá lớn"), ((a, (5, 0), b, (10, 7), -1, 1), "âm"),
                      ((a, (5, 0), cung(d, (0, 0), 5, 0, 90), (5, 0), 1, 1), "2 đường thẳng"),
                      ((a, (5, 0), line(d, (0, 5), (9, 5)), (5, 5), 1, 1), "song song")):
        with pytest.raises(SketchError, match=loi):
            lam(d, ed.chamfer, *args)
    assert lam(d, ed.chamfer, a, (5, 0), b, (10, 7), 0, 0) is None
    la(sh.curve_of(a), ("L", (0, 0), (10, 0)))


# ---------------------------------------------------------------- trim

def test_trim_line(d):
    e = line(d, (0, 0), (20, 0), layer="PHOI", color=3)
    line(d, (5, -5), (5, 5))
    line(d, (12, -5), (12, 5))
    got = lam(d, ed.trim, e, (8, 0.1))
    assert got[0] is e and len(got) == 2
    la(sh.curve_of(got[0]), ("L", (0, 0), (5, 0)))
    la(sh.curve_of(got[1]), ("L", (12, 0), (20, 0)))
    assert (got[1].dxf.layer, got[1].dxf.color) == ("PHOI", 3)


def test_trim_dau_line(d):
    e = line(d, (0, 0), (20, 0))
    line(d, (5, 0), (5, 5))                                     # chạm chữ T cũng cắt được
    assert lam(d, ed.trim, e, (1, 0)) == [e]
    la(sh.curve_of(e), ("L", (5, 0), (20, 0)))
    with pytest.raises(SketchError, match="Không có nét nào cắt"):       # còn chạm đúng đầu nét thì không tính là bị cắt
        lam(d, ed.trim, e, (10, 0))


def test_trim_circle(d):
    e = tron(d, (0, 0), 10, layer="F2")
    line(d, (0, -20), (0, 20))
    got, = lam(d, ed.trim, e, (10, 0))
    assert so_net(d) == ["ARC", "LINE"] and got.dxf.layer == "F2"
    la(sh.curve_of(got), ("A", (0, 0), 10, math.pi / 2, math.pi))


def test_trim_cung_tron_vong(d):
    e = cung(d, (0, 0), 10, 0, 360)
    line(d, (0, -20), (0, 20))
    assert lam(d, ed.trim, e, (-10, 0)) == [e]
    la(sh.curve_of(e), ("A", (0, 0), 10, math.radians(270), math.pi))


def test_trim_polyline_kin(d):
    e = poly(d, [(0, 0), (20, 0, 1), (20, 10), (0, 10)], True)
    line(d, (5, -5), (5, 5))
    line(d, (12, -5), (12, 5))
    assert lam(d, ed.trim, e, (8, 0)) == [e]
    assert not e.closed
    la(sh.curve_of(e), ("W", ((12, 0, 0), (20, 0, 1), (20, 10, 0), (0, 10, 0), (0, 0, 0), (5, 0, 0)), False))


def test_trim_polyline_con_1_doan(d):
    e = poly(d, [(0, 0), (10, 0), (10, 10)])
    line(d, (5, -5), (5, 5))
    lam(d, ed.trim, e, (10, 5))
    la(sh.curve_of(e), ("W", ((0, 0, 0), (5, 0, 0)), False))


def test_trim_trong_cung_cua_polyline(d):
    e = poly(d, [(0, 0, 1), (10, 0), (20, 0)])
    line(d, (5, -20), (5, 20))
    lam(d, ed.trim, e, (1, -3))
    la(sh.curve_of(e), ("W", ((5, -5, math.tan(math.pi / 8)), (10, 0, 0), (20, 0, 0)), False))


def test_trim_khong_bi_cat(d):
    e, c = line(d, (0, 0), (20, 0)), tron(d, (50, 0), 5)
    x = line(d, (45, -9), (45, 9))                              # tiếp xúc ở 1 điểm
    with pytest.raises(SketchError, match="Không có nét nào cắt"):
        lam(d, ed.trim, e, (8, 0))
    with pytest.raises(SketchError, match="2 chỗ"):
        lam(d, ed.trim, c, (55, 0))
    assert d.entities() == [e, c, x]


def test_trim_chi_theo_net_cat_duoc_chon(d):
    e = line(d, (0, 0), (20, 0))
    a = line(d, (5, -5), (5, 5))
    line(d, (12, -5), (12, 5))
    lam(d, ed.trim, e, (8, 0), [a, e])
    la(sh.curve_of(e), ("L", (0, 0), (5, 0)))


@pytest.mark.parametrize("co_space", [False, True])
def test_trim_theo_net_trong_block(d, co_space):
    con = d.doc.blocks.new("CON")
    con.add_line((0, -1), (0, 1))
    con.add_ellipse((3, 0), (0, 1), 0.5)
    cha = d.doc.blocks.new("CHA")
    cha.add_blockref("CON", (1, 0), dxfattribs={"xscale": 2, "yscale": 2, "zscale": 2})
    d.add_layer("TAT")
    d.set_layer("TAT", on=False)
    cha.add_line((3, -1), (3, 1), dxfattribs={"layer": "TAT"})
    them(d, "INSERT", {"name": "CHA", "insert": (10, 0), "layer": "0"})     # nét đứng ở x = 11, ellipse từ 16 tới 18
    e = line(d, (0, 0), (40, 0))
    got = lam(d, ed.trim, e, (14, 0), space=Space(d) if co_space else None)
    la(sh.curve_of(got[0]), ("L", (0, 0), (11, 0)))
    assert sh.curve_of(got[1])[1] == pytest.approx((16, 0), abs=1e-3)


def test_trim_theo_spline_va_bo_qua_layer_tat(d):
    d.add_layer("TAT")
    line(d, (5, -5), (5, 5), layer="TAT")
    d.set_layer("TAT", on=False)
    chen(d, lambda b: b.add_spline([(10, -5), (12, 0), (10, 5)]))
    e = line(d, (0, 0), (20, 0))
    lam(d, ed.trim, e, (1, 0), space=Space(d))
    assert sh.curve_of(e)[1] == pytest.approx((12, 0), abs=2e-3)


def test_trim_loai_khong_duoc(d):
    e = chen(d, lambda b: b.add_ellipse((0, 0), (10, 0), 0.5))
    with pytest.raises(SketchError, match="ELLIPSE"):
        lam(d, ed.trim, e, (10, 0))


def test_trim_giu_be_rong(d):
    e = them(d, "LWPOLYLINE", {}, points=[(0, 0, 0.5, 0.5, 0), (10, 0, 0.5, 0.5, 0), (10, 10, 0.5, 0.5, 0)])
    line(d, (4, -5), (4, 5))
    line(d, (6, -5), (6, 5))
    for x in lam(d, ed.trim, e, (5, 0)):
        assert x.dxf.const_width == 0.5


def test_trim_nhanh_trong_ban_ve_lon(d):
    with d.step("Vẽ"):
        for i in range(200):
            for j in range(300):
                d.add("LINE", {"start": (i, j), "end": (i + 0.6, j + 0.3)})
    e = line(d, (-5, -5), (205, 305))
    space = Space(d)
    lam(d, ed.trim, e, (100, 150), space=space)                 # lần đầu còn dựng bảng đoạn thẳng
    mau = line(d, (-5, 305), (205, -5))
    space.sync()
    t = time.perf_counter()
    lam(d, ed.trim, mau, (100, 150), space=space)
    assert time.perf_counter() - t < 0.5                        # thật ra dưới 0,1 s; máy chạy test có lúc bận


# ---------------------------------------------------------------- extend

def test_extend_line(d):
    e = line(d, (0, 0), (5, 0))
    line(d, (12, -5), (12, 5))
    line(d, (9, 1), (9, 5))                                     # không chắn đường
    line(d, (20, -5), (20, 5))
    lam(d, ed.extend, e, (4, 0))
    la(sh.curve_of(e), ("L", (0, 0), (12, 0)))
    with pytest.raises(SketchError, match="Phía trước"):
        lam(d, ed.extend, e, (1, 0), space=Space(d))
    lam(d, ed.extend, e, (11, 0), space=Space(d))               # đang chạm nét này thì đi tiếp tới nét sau
    la(sh.curve_of(e), ("L", (0, 0), (20, 0)))


def test_extend_cung(d):
    e = cung(d, (0, 0), 10, 0, 60)
    line(d, (0, 0), (0, 20))
    line(d, (0, 0), (0, -20))
    lam(d, ed.extend, e, (6, 8))
    la(sh.curve_of(e), ("A", (0, 0), 10, 0, math.pi / 2))
    lam(d, ed.extend, e, (10, 1), space=Space(d))
    la(sh.curve_of(e), ("A", (0, 0), 10, math.radians(270), math.pi))


def test_extend_polyline(d):
    e = poly(d, [(0, 0), (5, 0), (5, 5)])
    line(d, (-9, 8), (9, 8))
    line(d, (-7, -5), (-7, 5))
    lam(d, ed.extend, e, (5, 4))
    lam(d, ed.extend, e, (1, 0), space=Space(d))
    la(sh.curve_of(e), ("W", ((-7, 0, 0), (5, 0, 0), (5, 8, 0)), False))
    with pytest.raises(SketchError, match="Nét kín"):
        lam(d, ed.extend, chu_nhat(d), (0, 0))


# ---------------------------------------------------------------- offset

def test_offset_chu_nhat(d):
    e = chu_nhat(d, layer="PHOI")
    ngoai, = lam(d, ed.offset, e, 2, (30, 5))
    trong, = lam(d, ed.offset, e, 2, (10, 5))
    assert ngoai.closed and len(ngoai) == 4 and hop(d, ngoai) == pytest.approx(np.array([(-2, -2), (22, 12)]))
    assert trong.closed and len(trong) == 4 and hop(d, trong) == pytest.approx(np.array([(2, 2), (18, 8)]))
    assert trong.dxf.layer == "PHOI" and dien_tich(e) == 200
    with pytest.raises(SketchError, match="quá lớn"):
        lam(d, ed.offset, e, 6, (10, 5))


def test_offset_tron(d):
    e = tron(d, (0, 0), 5)
    la(sh.curve_of(lam(d, ed.offset, e, 2, (1, 0))[0]), ("C", (0, 0), 3))
    la(sh.curve_of(lam(d, ed.offset, e, 2, (9, 0))[0]), ("C", (0, 0), 7))
    with pytest.raises(SketchError, match="quá lớn"):
        lam(d, ed.offset, e, 5, (1, 0))
    with pytest.raises(SketchError, match="lớn hơn 0"):
        lam(d, ed.offset, e, 0, (1, 0))


def test_offset_line_cung(d):
    la(sh.curve_of(lam(d, ed.offset, line(d, (0, 0), (10, 0)), 2, (5, -1))[0]), ("L", (0, -2), (10, -2)))
    got = lam(d, ed.offset, cung(d, (0, 0), 10, 0, 90), 3, (1, 1))
    la(sh.curve_of(got[0]), ("A", (0, 0), 7, 0, math.pi / 2))


def test_offset_polyline_ho_co_cung(d):
    e = poly(d, [(0, 0), (10, 0, math.tan(math.pi / 8)), (15, 5), (15, 20)])
    la(sh.curve_of(lam(d, ed.offset, e, 2, (5, 3))[0]),
       ("W", ((0, 2, 0), (10, 2, math.tan(math.pi / 8)), (13, 5, 0), (13, 20, 0)), False))
    la(sh.curve_of(lam(d, ed.offset, e, 2, (5, -3))[0]),
       ("W", ((0, -2, 0), (10, -2, math.tan(math.pi / 8)), (17, 5, 0), (17, 20, 0)), False))


def test_offset_bam_ngoai_goc_nhon(d):
    """Chỗ bấm gần đỉnh nhất: nằm ngoài góc nhọn thì dời ra ngoài, dù nó ở bên trái đoạn đầu."""
    got, = lam(d, ed.offset, poly(d, [(0, 0), (10, 0), (0, 3)]), 1, (12, 0.05))
    assert sh.curve_of(got)[1][0][1] == pytest.approx(-1)


def test_offset_cung_nho_mat_canh_goc_loi(d):
    """Tai tròn R1,5 cạnh 1 góc lồi: offset vào 2 thì tai mất, vòng vẫn phải kín."""
    e = poly(d, [(0, 0), (30, 0), (30, 20), (18, 20, 1), (15, 20), (15, 16), (0, 16)], True)
    got, = lam(d, ed.offset, e, 2, (5, 5))
    cur = sh.curve_of(got)
    # cao nhất ở giao của đường x = 17 với vòng tròn bán kính 2 quanh góc (18, 20)
    assert got.closed and hop(d, got) == pytest.approx(np.array([(2, 2), (28, 20 - math.sqrt(3))]), abs=1e-4)
    assert min(sk.nearest(sh.curve_of(e), p[:2])[0] for p in cur[1]) == pytest.approx(2, abs=1e-5)


def test_offset_cac_canh_gan_thang_hang(d):
    """Cung lớn bị xuất thành nhiều đoạn thẳng, mỗi đoạn gãy chưa tới 0,1°."""
    cong = [(1000 * math.sin(a), 1000 * math.cos(a) - 990) for a in np.linspace(-0.02, 0.02, 30)]
    got, = lam(d, ed.offset, poly(d, [*cong, (20, -10), (-20, -10)], True), 5.9, (0, 0))
    assert got.closed and hop(d, got)[1] == pytest.approx((14.1, 4.1), abs=0.01)


# tên: (đỉnh, khoảng offset, điểm bấm, [(bề ngang, bề cao, diện tích) từng vòng phải ra])
KHE_VUA = {
    "tai": ([(0, 0), (30, 0), (30, 20), (17, 20), (17, 26), (13, 26), (13, 20), (0, 20)], 2, (5, 5), [(26, 16, 416)]),
    "khe": ([(0, 0), (30, 0), (30, 20), (17, 20), (17, 10), (13, 10), (13, 20), (0, 20)], 2, (-5, 5), [(34, 24, 816)]),
    "khe đáy tròn": ([(0, 0), (30, 0), (30, 20), (17, 20), (17, 10, -1), (13, 10), (13, 20), (0, 20)], 2, (-5, 5),
                     [(34, 24, 816)]),
    "chữ L": ([(0, 0), (30, 0), (30, 20), (26, 20), (26, 12), (0, 12)], 2, (5, 5), [(26, 8, 208)]),
    "chữ H": ([(0, 0), (10, 0), (10, 8), (20, 8), (20, 0), (30, 0), (30, 20), (20, 20), (20, 12), (10, 12), (10, 20), (0, 20)],
              2, (5, 5), [(6, 16, 96), (6, 16, 96)]),
    "3 khoang": ([(0, 0), (20, 0), (20, 8), (26, 8), (26, 0), (46, 0), (46, 8), (52, 8), (52, 0), (72, 0), (72, 20), (52, 20),
                  (52, 11), (46, 11), (46, 20), (26, 20), (26, 12), (20, 12), (20, 20), (0, 20)], 2, (5, 5),
                 [(16, 16, 256), (16, 16, 256), (16, 16, 256)]),
}


@pytest.mark.parametrize("goc", [0, 30])
@pytest.mark.parametrize("xa", [0, 1e6])
@pytest.mark.parametrize("dao", [False, True])
@pytest.mark.parametrize("ten", KHE_VUA)
def test_offset_khe_rong_vua_2_lan(d, ten, dao, xa, goc):
    """Tai, khe, cổ rộng đúng 2 lần khoảng offset: 2 mép dời trùng nhau thì khe biến mất, phần còn lại phải đủ."""
    pts, kc, bam, mong = KHE_VUA[ten]
    cur = ("W", tuple((*p[:2], p[2] if len(p) > 2 else 0.0) for p in pts), True)
    c, s = math.cos(math.radians(goc)), math.sin(math.radians(goc))
    m = (c, -s), (s, c)
    if dao:
        cur = sk.curve([sk.part(p, 1, 0) for p in sk.prims(cur)[::-1]], True)
    e = poly(d, sk.transform(cur, m, (xa, xa))[1], True)
    got = lam(d, ed.offset, e, kc, (c * bam[0] - s * bam[1] + xa, s * bam[0] + c * bam[1] + xa))
    ra = []
    for x in got:
        assert x.closed and len(x) == 4
        back = sk.transform(sk.move(sh.curve_of(x), (-xa, -xa)), ((c, s), (-s, c)))
        lo, hi = sk.bbox([back])
        ra.append((*(hi - lo), abs(sum(sk.cross(p[1], p[2]) for p in sk.prims(back))) / 2))
    assert np.array(sorted(ra)) == pytest.approx(np.array(mong), abs=1e-5)


def test_offset_co_hep_ra_2_vong(d):
    """Cổ hẹp, góc nhọn kéo dài đè qua nhau: tách thành 2 vòng, không ra 1 vòng tự cắt."""
    e = poly(d, [(0, 0), (20, 0), (21.83, 8.09), (28.75, 7.44), (30, 0), (50, 0), (50, 20), (30, 20), (29.73, 12.87),
                 (23.02, 12.44), (20, 20), (0, 20)], True)
    got = lam(d, ed.offset, e, 2.12, (5, 5))
    assert len(got) == 2 and all(x.closed for x in got)
    a, b = (Polygon([p[:2] for p in sh.curve_of(x)[1]]) for x in got)
    assert a.is_valid and b.is_valid and a.intersection(b).area < 1e-6 and min(a.area, b.area) > 200


def test_offset_cung_vun_ban_kinh_bang_khoang_offset(d):
    """Góc bo R2 bị xuất thành đoạn thẳng 1°, offset vào đúng 2: cả chùm nét dời co về 1 điểm, vẫn phải ra hình chữ nhật."""
    pts = []
    for x, y, a in ((28, 2, -90), (28, 18, 0), (2, 18, 90), (2, 2, 180)):
        pts += [(round(x + 2 * math.cos(math.radians(a + k)), 4), round(y + 2 * math.sin(math.radians(a + k)), 4))
                for k in range(91)]
    got, = lam(d, ed.offset, poly(d, pts, True), 2, (10, 10))
    assert got.closed and hop(d, got) == pytest.approx(np.array([(2, 2), (28, 18)]), abs=2e-3)
    assert dien_tich(got) == pytest.approx(26 * 16, abs=0.05)


def test_offset_polyline_ho_gan_dau_tu_do(d):
    """Nét offset không lại gần đầu hở của chính đa tuyến hơn khoảng đã nhập."""
    e = poly(d, [(0, 0), (20, 0), (20, 10), (10, 10), (10, 5)])
    got = lam(d, ed.offset, e, 3, (5, 1))
    for x in got:
        assert all(sk.nearest(sh.curve_of(e), p)[0] > 3 - 1e-5 for p in sk.points(sh.curve_of(x), 0.05))


NHAT = [(0, 0), (20, 0), (20, 10), (0, 10)]
CAU = [(0, 0), (20, 0), (20, 20), (0, 20), (0, 10), (8, 10), (8, 14), (12, 14), (12, 6), (8, 6), (8, 10), (0, 10)]
VUONG, CUA = [(0, 0), (20, 0), (20, 20), (0, 20)], [(8, 6), (12, 6), (12, 14), (8, 14)]
# tên: (đỉnh, điểm bấm, [các vòng sạch giới hạn phía đã bấm])
TU_CAT = {
    "đóng quá tay": ([*NHAT, (0, -0.5)], (5, 5), [NHAT]),
    "đóng quá tay, ngoài": ([*NHAT, (0, -0.5)], (40, 5), [NHAT]),
    "quá tay 0,001": ([*NHAT, (0, -0.001)], (5, 5), [NHAT]),
    "quá tay 0,001, ngoài": ([*NHAT, (0, -0.001)], (40, 5), [NHAT]),
    "móc ở góc": ([*NHAT, (0.3, -0.3)], (5, 5), [[(0.3 * 10 / 10.3, 0), *NHAT[1:]]]),
    "móc ở góc, ngoài": ([*NHAT, (0.3, -0.3)], (40, 5),
                         [[(0, 0), (0.3, -0.3), (0.3 * 10 / 10.3, 0), *NHAT[1:], (0.3 * 10 / 10.3, 0)]]),
    "góc chéo nhau": ([*NHAT[:3], (0.5, 10), (0.5, -0.5), (0, -0.5)], (5, 5), [[(0.5, 0), (20, 0), (20, 10), (0.5, 10)]]),
    "góc chéo nhau, ngoài": ([*NHAT[:3], (0.5, 10), (0.5, -0.5), (0, -0.5)], (40, 5),
                             [[(0, 0), (0, -0.5), (0.5, -0.5), (0.5, 0), (20, 0), (20, 10), (0.5, 10), (0.5, 0)]]),
    "nơ trái": ([(0, 0), (20, 10), (20, 0), (0, 10)], (2, 5), [[(0, 0), (10, 5), (0, 10)]]),
    "nơ phải": ([(0, 0), (20, 10), (20, 0), (0, 10)], (18, 5), [[(20, 0), (20, 10), (10, 5)]]),
    "nơ ngoài": ([(0, 0), (20, 10), (20, 0), (0, 10)], (40, 5), [[(0, 0), (10, 5), (0, 10)], [(20, 0), (20, 10), (10, 5)]]),
    "cầu, ngoài": (CAU, (40, 5), [VUONG, CUA]),
    "cầu, trong vật liệu": (CAU, (2, 2), [VUONG, CUA]),
    "cầu, trong cửa sổ": (CAU, (10, 10), [CUA]),
    "cầu, cửa sổ vẽ ngược chiều": ([*CAU[:6], *CAU[9:5:-1], *CAU[10:]], (40, 5), [VUONG, CUA]),
    "lùi 0,1": ([(0, 0), (12, 0), (11.9, 0), *NHAT[1:]], (5, 5), [NHAT]),
    "lùi 0,1, ngoài": ([(0, 0), (12, 0), (11.9, 0), *NHAT[1:]], (40, 5), [NHAT]),
}


def vung_offset(vong, bam, kc):
    """Lời giải riêng bằng shapely cho các vòng thẳng cạnh -> diện tích giới hạn bởi các nét offset (góc nhọn)."""
    hinh = [Polygon(v) for v in vong]
    vat = hinh[0]
    for h in hinh[1:]:
        vat = vat.symmetric_difference(h)
    if vat.contains(Point(bam)):
        return vat.buffer(-kc, join_style="mitre", mitre_limit=10)
    if any(h.contains(Point(bam)) for h in hinh):                       # trong cửa sổ
        return hinh[-1].buffer(-kc, join_style="mitre", mitre_limit=10)
    return vat.buffer(kc, join_style="mitre", mitre_limit=10)


@pytest.mark.parametrize("goc", [0, 30])
@pytest.mark.parametrize("dao", [False, True])
@pytest.mark.parametrize("kc", [0.5, 1, 2.3])
@pytest.mark.parametrize("ten", TU_CAT)
def test_offset_bien_dang_tu_cat(d, ten, kc, dao, goc):
    pts, bam, vong = TU_CAT[ten]
    c, s = math.cos(math.radians(goc)), math.sin(math.radians(goc))
    e = poly(d, sk.transform(("W", tuple((*p, 0.0) for p in (pts[::-1] if dao else pts)), True), ((c, -s), (s, c)))[1], True)
    bam_quay = c * bam[0] - s * bam[1], s * bam[0] + c * bam[1]
    mong = vung_offset(vong, bam, kc)
    if mong.is_empty:
        with pytest.raises(SketchError, match="quá lớn"):
            lam(d, ed.offset, e, kc, bam_quay)
        return
    got = lam(d, ed.offset, e, kc, bam_quay)
    ra = Polygon()
    for x in got:
        assert x.closed
        v = Polygon([p[:2] for p in sk.transform(sh.curve_of(x), ((c, s), (-s, c)))[1]])
        assert v.is_valid
        ra = ra.symmetric_difference(v)
    assert ra.symmetric_difference(mong).area < 1e-3
    if ten.startswith(("đóng", "quá", "lùi")):
        assert [len(x) for x in got] == [4]                 # không để lại đỉnh thừa của đoạn đè


@pytest.mark.parametrize("trong", [True, False])
@pytest.mark.parametrize("dao", [False, True])
def test_offset_qua_tay_khi_goc_da_bo(d, dao, trong):
    """Biên dạng bo R2 cả 4 góc, nét cuối đè quá lên cung đầu 0,5 mm rồi quay lại."""
    b = math.tan(math.pi / 8)
    sach = [(2, 0, 0), (18, 0, b), (20, 2, 0), (20, 8, b), (18, 10, 0), (2, 10, b), (0, 8, 0), (0, 2, b)]
    a = math.radians(180) + 0.25
    qua = (2 + 2 * math.cos(a), 2 + 2 * math.sin(a))
    k = math.tan(0.25 / 4)
    v = [*sach[:7], (0, 2, k), (*qua, -k), (0, 2, b)]
    if dao:
        v = [(*p[:2], -q[2]) for p, q in zip(v[::-1], [*v[-2::-1], v[-1]])]
    bam = (5, 5) if trong else (40, 5)
    e, f = poly(d, v, True), poly(d, sach, True)
    x, = lam(d, ed.offset, e, 1, bam)
    y, = lam(d, ed.offset, f, 1, bam)
    assert x.closed and len(x) == len(y) == 8
    assert hop(d, x) == pytest.approx(hop(d, y), abs=1e-6) and dien_tich(x) == pytest.approx(dien_tich(y), abs=1e-5)


@pytest.mark.parametrize("lech", [0, 9e-7])
@pytest.mark.parametrize("bam, mong", [((5, 5), 18 * 8), ((40, 5), 22 * 12)])
def test_offset_ho_ma_dau_trung_cuoi(d, bam, mong, lech):
    """Người dùng tự đóng về điểm đầu mà không gõ C: offset như biên dạng kín, ra đa tuyến kín."""
    e = poly(d, [*NHAT, (lech, 0)])
    x, = lam(d, ed.offset, e, 1, bam)
    assert x.closed and len(x) == 4 and dien_tich(x) == pytest.approx(mong, abs=1e-4)


def test_offset_tu_cat_khong_go_duoc(d, monkeypatch):
    """Không gỡ được thì nói rõ là biên dạng tự cắt và ở đâu, không bảo thử khoảng khác."""
    from jig2d3d.core.draft import parallel as pl
    monkeypatch.setattr(pl, "_faces", lambda *a: None)
    e = poly(d, [(100, 0), (120, 10), (120, 0), (100, 10)], True)
    with pytest.raises(SketchError, match="tự cắt") as err:
        lam(d, ed.offset, e, 1, (102, 5))
    assert err.value.at == pytest.approx((110, 5)) and "thử khoảng" not in str(err.value)


# ---------------------------------------------------------------- move, rotate, scale, mirror

def _ve(d, ten):
    def ins(b):
        blk = d.doc.blocks.new("KTD")
        blk.add_lwpolyline([(0, 0, 0.4), (20, 0, 0), (20, 10, 0)], format="xyb", close=True)
        e = b.add_blockref("KTD", (5, 6), dxfattribs={"rotation": 30})
        e.add_attrib("MA", "A12", (7, 8), dxfattribs={"height": 2, "style": "ARIAL"})
        e.set_xdata("JIG2D3D", [(1000, "STEP"), (1000, "D:\\刻.step"), (1000, "Z+")])
        return e

    def hatch(b):
        h = b.add_hatch(color=2)
        h.paths.add_polyline_path([(0, 0), (20, 0), (20, 10)])
        return h

    def dim(b):
        r = d.doc.modelspace().add_linear_dim((0, 15), (0, 0), (30, 4), dimstyle="EZDXF")
        r.render()
        d.doc.modelspace().unlink_entity(r.dimension)
        b.add_entity(r.dimension)
        return r.dimension

    def lat(b):
        e = b.add_lwpolyline([(0, 0, 0.4), (20, 0, 0), (20, 10, 0)], format="xyb")
        return e.transform(Matrix44.scale(-1, 1, 1))
    return chen(d, {
        "LINE": lambda b: b.add_line((1, 2), (9, 5)),
        "CIRCLE": lambda b: b.add_circle((3, 4), 2),
        "ARC": lambda b: b.add_arc((3, 4), 5, 20, 130),
        "LWPOLYLINE": lambda b: b.add_lwpolyline([(0, 0, 0.4), (20, 0, 0), (20, 10, 0)], format="xyb"),
        "LAT": lat,
        "POLYLINE": lambda b: b.add_polyline2d([(0, 0, 0.4), (20, 0, 0), (20, 10, 0)], format="xyb"),
        "ELLIPSE": lambda b: b.add_ellipse((3, 4), (20, 2), 0.5, 0.3, 4),
        "SPLINE": lambda b: b.add_spline([(0, 0), (10, 15), (30, -5), (40, 0)]),
        "TEXT": lambda b: b.add_text("JIG 1H", height=5, dxfattribs={"style": "ARIAL"}).set_placement((10, 20)),
        "MTEXT": lambda b: b.add_mtext("DONG HAI\\PEH", dxfattribs={"char_height": 5, "insert": (10, 20), "style": "ARIAL",
                                                                    "attachment_point": 1}),
        "POINT": lambda b: b.add_point((3, 4)),
        "INSERT": ins, "HATCH": hatch, "DIMENSION": dim}[ten])


MOI_LOAI = ["LINE", "CIRCLE", "ARC", "LWPOLYLINE", "LAT", "POLYLINE", "ELLIPSE", "SPLINE", "TEXT", "MTEXT", "POINT", "INSERT",
            "HATCH", "DIMENSION"]
PHEP = {"move": (ed.move, ((7, -3),), lambda p: p + (7, -3)),
        "rotate": (ed.rotate, ((1, 2), 90), lambda p: np.column_stack((3 - p[:, 1], 1 + p[:, 0]))),
        "scale": (ed.scale, ((1, 2), 2.5), lambda p: p * 2.5 + (-1.5, -3)),
        "mirror": (ed.mirror, ((4, 0), (4, 9), False), lambda p: p * (-1, 1) + (8, 0)),
        "mirror ngang": (ed.mirror, ((0, 4), (9, 4), False), lambda p: p * (1, -1) + (0, 8))}


@pytest.mark.parametrize("phep", PHEP)
@pytest.mark.parametrize("ten", MOI_LOAI)
def test_mirror_giu_loai(d, ten, phep):
    e = _ve(d, ten)
    ham, args, dich = PHEP[phep]
    kind, truoc = e.dxftype(), hop(d, e)
    goc = sh.outline(d, e)
    lam(d, ham, [e, e], *args)                                  # chọn trùng chỉ tính 1 lần
    assert d.entities() == [e] and e.dxftype() == kind
    mong = dich(truoc)
    mong = np.array([mong.min(axis=0), mong.max(axis=0)])
    if (ten, phep) == ("DIMENSION", "scale"):
        return                                                  # cỡ chữ, mũi tên không phóng theo: xem test riêng
    # khung chữ tính theo dòng, hình chữ không lấp kín khung: lề 2 bên và trên dưới khác nhau
    le = {"TEXT": 0.5, "MTEXT": 1.6, "DIMENSION": 0.4}.get(ten, 0.05) if "mirror" in phep else 0.05
    assert hop(d, e) == pytest.approx(mong, abs=le)
    if ten not in ("TEXT", "MTEXT", "INSERT", "DIMENSION") and "mirror" in phep:
        assert np.concatenate(sh.outline(d, e)).shape == np.concatenate(goc).shape


@pytest.mark.parametrize("truc, goc, mong", [(((4, 0), (4, 9)), 0, 0), (((0, 4), (9, 4)), 0, 0), (((4, 0), (4, 9)), 90, 90),
                                             (((0, 0), (1, 1)), 0, 90), (((4, 0), (4, 9)), 30, -30)])
@pytest.mark.parametrize("kieu", ["TEXT", "MTEXT", "ATTRIB", "ATTRIB nhiều dòng"])
def test_mirror_chu_van_doc_duoc(d, kieu, truc, goc, mong):
    if kieu == "TEXT":
        e = chu = them(d, "TEXT", {"insert": (10, 20), "height": 5, "rotation": goc, "text": "AB"})
    elif kieu == "MTEXT":
        e = chu = them(d, "MTEXT", {"insert": (10, 20), "char_height": 5, "rotation": goc}, text="AB")
    else:
        d.doc.blocks.new("B").add_line((0, 0), (5, 0))
        e = them(d, "INSERT", {"name": "B", "insert": (0, 0)})
        chu = e.add_attrib("MA", "AB", (10, 20), dxfattribs={"height": 5, "rotation": goc})
        if "nhiều" in kieu:
            kieu_chu = {"insert": (10, 20), "char_height": 5, "rotation": goc}
            chu.embed_mtext(chen(d, lambda b: b.add_mtext("AB", dxfattribs=kieu_chu)))
    lam(d, ed.mirror, [e], *truc, False)
    if kieu == "ATTRIB nhiều dòng":
        chu = chu.virtual_mtext_entity()
    assert tuple(chu.dxf.get("extrusion", (0, 0, 1))) == pytest.approx((0, 0, 1))
    quay = chu.get_rotation() if "MTEXT" in chu.dxftype() else chu.dxf.rotation
    assert (quay - mong + 180) % 360 == pytest.approx(180)


def test_mirror_net_don_khong_bi_lat(d):
    for ten in ("CIRCLE", "ARC", "LWPOLYLINE", "POLYLINE", "DIMENSION"):
        for e in lam(d, ed.mirror, [_ve(d, ten)], (0, 0), (0, 1)):
            assert tuple(e.dxf.get("extrusion", (0, 0, 1))) == (0, 0, 1)


def test_mirror_2_lan_ve_cho_cu(d):
    for ten in MOI_LOAI:
        e = _ve(d, ten)
        truoc = np.concatenate(sh.outline(d, e))
        lam(d, ed.mirror, [e], (1, 2), (5, 3), False)
        lam(d, ed.mirror, [e], (1, 2), (5, 3), False)
        sau = np.concatenate(sh.outline(d, e))
        gan = np.hypot(*(sau[:, None] - truoc[None]).T).min(axis=0)
        assert sau.shape == truoc.shape and gan.max() < 1e-6, ten
        lam(d, lambda dr, es: [dr.remove(x) for x in es], [e])
        if "KTD" in d.doc.blocks:
            d.doc.blocks.delete_block("KTD", safe=False)


def test_giu_xdata(d):
    e = _ve(d, "INSERT")
    mong = [tuple(t) for t in e.get_xdata("JIG2D3D")]
    lam(d, ed.move, [e], (1, 2))
    lam(d, ed.rotate, [e], (0, 0), 30)
    cac = [e, *lam(d, ed.mirror, [e], (0, 0), (0, 1)), *lam(d, ed.copy, [e], (5, 5))]
    lam(d, ed.mirror, [e], (0, 0), (0, 1), False)
    assert len(cac) == 3 == len({x.dxf.handle for x in cac})
    for x in cac:
        assert [tuple(t) for t in x.get_xdata("JIG2D3D")] == mong
        assert [a.dxf.text for a in x.attribs] == ["A12"]


def test_copy_giu_extension_dict(d):
    e = line(d, (0, 0), (1, 0))
    e.new_extension_dict().add_dictionary_var("GHI_CHU", "abc")
    new, = lam(d, ed.copy, [e], (5, 0))
    assert new.get_extension_dict()["GHI_CHU"].dxf.value == "abc"
    assert new.get_extension_dict().handle != e.get_extension_dict().handle


def test_kich_thuoc(d):
    """Hình kích thước đi theo, bản sao có hình riêng, phóng to thì con số đúng độ dài mới."""
    def chu(x):
        return [t.text for t in x.get_geometry_block().query("MTEXT")]

    e = _ve(d, "DIMENSION")
    new, = lam(d, ed.copy, [e], (100, 0))
    assert new.dxf.geometry != e.dxf.geometry
    assert hop(d, new) == pytest.approx(hop(d, e) + (100, 0))
    assert tuple(new.dxf.defpoint2)[:2] == pytest.approx((100, 0))
    cu = chu(e)
    lam(d, ed.scale, [e], (0, 0), 2)
    assert cu != chu(e) and "60" in chu(e)[0]
    d.undo()
    assert chu(e) == cu and chu(new) == cu


def test_kich_thuoc_dung_chung_hinh_va_bi_lat(d):
    """DXF do CAD ghi: bản sao dùng chung hình, đặt bằng `insert`; và kích thước có extrusion -1."""
    a = _ve(d, "DIMENSION")
    b = chen(d, lambda blk: blk.add_entity(a.copy()) or blk[0])
    b.dxf.geometry, b.dxf.insert = a.dxf.geometry, (50, 0)
    truoc, goc = hop(d, b), hop(d, a)
    assert truoc == pytest.approx(goc + (50, 0))
    lam(d, ed.move, [b], (0, 5))
    lam(d, ed.rotate, [b], (0, 0), 180)
    assert hop(d, b) == pytest.approx(-(truoc + (0, 5))[::-1], abs=1e-6) and hop(d, a) == pytest.approx(goc)
    a.dxf.extrusion = (0, 0, -1)
    goc = hop(d, a)                                             # cả hình nằm bên trái
    assert goc[1][0] < 1
    c, = lam(d, ed.copy, [a], (-10, 0))
    assert hop(d, c) == pytest.approx(goc + (-10, 0), abs=1e-6)
    lam(d, ed.move, [a], (7, 0))
    assert hop(d, a) == pytest.approx(goc + (7, 0), abs=1e-6)
    lam(d, ed.mirror, [a], (0, 0), (0, 1), False)
    sau = hop(d, a)
    assert sau[:, 0] == pytest.approx(-(goc + (7, 0))[::-1, 0], abs=0.4) and sau[:, 1] == pytest.approx(goc[:, 1], abs=0.4)


def test_hatch_bam_duong_bao(d):
    bao = chu_nhat(d)

    h = chen(d, lambda b: b.add_hatch())
    h.associate(h.paths.add_polyline_path([(0, 0), (20, 0), (20, 10), (0, 10)]), [bao])
    lam(d, ed.move, [h, bao], (1, 1))
    assert h.dxf.associative
    assert not lam(d, ed.copy, [h], (1, 1))[0].dxf.associative
    lam(d, ed.move, [h], (1, 1))
    assert not h.dxf.associative
    d.undo()
    assert h.dxf.associative and h.paths[0].source_boundary_objects == [bao.dxf.handle]


def test_loai_khong_doi_duoc(d, tmp_path):
    path = tmp_path / "la.dxf"
    doc = ezdxf.new("R2010")
    doc.modelspace().add_line((0, 0), (1, 0))
    doc.saveas(path)
    s = path.read_text("utf8").replace("  0\nLINE\n", "  0\nLOAI_LA\n")
    path.write_text(s, "utf8")
    d = Draft.open(str(path))
    e, = d.entities()
    for ham, args in ((ed.move, ((1, 0),)), (ed.copy, ((1, 0),)), (ed.scale, ((0, 0), 2)), (ed.mirror, ((0, 0), (1, 1)))):
        with pytest.raises(SketchError, match="LOAI_LA"):
            lam(d, ham, [e], *args)


def test_layer_khoa(d):
    e = line(d, (0, 0), (5, 0), layer="0")
    line(d, (3, -3), (3, 3))
    d.set_layer("0", locked=True)
    for ham, args in ((ed.move, ([e], (1, 0))), (ed.trim, (e, (1, 0))), (ed.explode, ([chu_nhat(d)],)),
                      (ed.match_props, (d.entities()[1], [e]))):
        with pytest.raises(DraftError, match="khoá"):
            lam(d, ham, *args)
    la(sh.curve_of(e), ("L", (0, 0), (5, 0)))


def test_scale_sai(d):
    with pytest.raises(SketchError):
        lam(d, ed.scale, [line(d, (0, 0), (1, 0))], (0, 0), 0)
    with pytest.raises(SketchError, match="trùng nhau"):
        lam(d, ed.mirror, d.entities(), (1, 1), (1, 1))


# ---------------------------------------------------------------- mảng

def test_array_rect(d):
    e = tron(d, (0, 0), 1, layer="THR")
    got = lam(d, ed.array_rect, [e, e], 2, 3, 10, 5)
    assert sorted(sh.curve_of(x)[1] for x in d.entities()) == [(0, 0), (0, 5), (10, 0), (10, 5), (20, 0), (20, 5)]
    assert len(got) == 5 and e not in got and {x.dxf.layer for x in got} == {"THR"}
    with pytest.raises(SketchError):
        lam(d, ed.array_rect, [e], 2, 3, 10, 0)


def test_array_polar(d):
    e = tron(d, (10, 0), 1)
    for args, mong in (((4,), [(0, 10), (-10, 0), (0, -10)]), ((3, 180), [(0, 10), (-10, 0)])):
        got = [sh.curve_of(x)[1] for x in lam(d, ed.array_polar, [e], (0, 0), *args)]
        assert np.array(got) == pytest.approx(np.array(mong))


# ---------------------------------------------------------------- explode

def test_explode_polyline(d):
    e = poly(d, [(0, 0), (10, 0, -1), (10, 10)], True, layer="PHOI", color=2)
    moc = line(d, (50, 0), (60, 0))
    got = lam(d, ed.explode, [e, e, moc])
    assert [x.dxftype() for x in got] == ["LINE", "ARC", "LINE"] and so_net(d) == ["ARC", "LINE", "LINE", "LINE"]
    assert {(x.dxf.layer, x.dxf.color) for x in got} == {("PHOI", 2)}
    la(sh.curve_of(got[1]), ("A", (10, 5), 5, math.pi / 2, math.pi))


def test_explode_insert(d, caplog):
    d.doc.linetypes.add("DUT", [0.2, 0.1, -0.1])
    con = d.doc.blocks.new("CON")
    con.add_circle((0, 0), 1)
    b = d.doc.blocks.new("B")
    b.add_line((0, 0), (1, 0), dxfattribs={"color": 0, "linetype": "ByBlock", "lineweight": -2})
    b.add_lwpolyline([(0, 0), (1, 0)], dxfattribs={"layer": "THR", "color": 3}).dxf.extrusion = (0, 0, 0)      # nét hỏng
    b.add_blockref("CON", (5, 0))
    b.add_arc((0, 0), 2, 0, 90, dxfattribs={"layer": "THR", "color": 3})
    b.add_attdef("MA", (0, 3))
    e = them(d, "INSERT", {"name": "B", "insert": (100, 0), "rotation": 90, "xscale": 2, "yscale": 2, "zscale": 2,
                           "layer": "PHOI", "color": 5, "linetype": "DUT", "lineweight": 30})
    e.add_attrib("MA", "số 1", (100, 9), dxfattribs={"height": 3})
    handle = e.attribs[0].dxf.handle
    got = lam(d, ed.explode, [e])
    kinds = {x.dxftype(): x for x in got}
    assert {"LINE", "INSERT", "ARC", "TEXT"} <= kinds.keys() and e not in d.entities()
    ln = kinds["LINE"]
    la(sh.curve_of(ln), ("L", (100, 0), (100, 2)))
    assert (ln.dxf.layer, ln.dxf.color, ln.dxf.linetype, ln.dxf.lineweight) == ("PHOI", 5, "DUT", 30)
    assert (kinds["ARC"].dxf.layer, kinds["ARC"].dxf.color) == ("THR", 3)
    assert kinds["INSERT"].dxf.name == "CON" and kinds["INSERT"].dxf.layer == "PHOI"
    assert kinds["TEXT"].dxf.text == "số 1" and kinds["TEXT"].dxf.layer == "PHOI"
    d.undo()
    assert d.entities() == [e] and e.attribs[0].dxf.handle == handle and d.doc.entitydb[handle] is e.attribs[0]


def test_explode_net_hong_khong_chan_net_khac(d, monkeypatch):
    b = d.doc.blocks.new("B")
    hong = b.add_line((0, 0), (1, 0))
    b.add_line((0, 0), (2, 0))
    goc = ezdxf.entities.Line.transform

    def transform(self, m):
        if self.source_of_copy is hong:
            raise ValueError("hỏng")
        return goc(self, m)
    monkeypatch.setattr(ezdxf.entities.Line, "transform", transform)
    e = them(d, "INSERT", {"name": "B", "insert": (0, 0)})
    with pytest.raises(SketchError, match="1 nét.*LINE"):
        lam(d, ed.explode, [e])
    got = lam(d, ed.explode, [e], force=True)
    assert [sh.curve_of(x) for x in got] == [("L", (0, 0), (2, 0))]


def test_explode_thieu_net_thi_bao_loi(d):
    """Nét không tách được vì bất cứ lý do gì: báo số lượng, loại nét và không đổi gì; force thì vẫn làm."""
    b = d.doc.blocks.new("B")
    b.add_line((0, 0), (2, 0))
    b.add_text("A", height=1)
    b.add_hatch().paths.add_polyline_path([(0, 0), (1, 0), (1, 1)])
    b.add_circle((0, 0), 0)                     # phóng lệch 2 trục thì phải đổi ra ellipse, bán kính 0 không đổi được
    e = them(d, "INSERT", {"name": "B", "insert": (0, 0), "xscale": 2, "column_count": 2, "column_spacing": 50})
    with pytest.raises(ed.LostChildren, match="2 nét.*CIRCLE"):
        lam(d, ed.explode, [e])
    assert d.entities() == [e]
    got = lam(d, ed.explode, [e], force=True)
    assert not {"CIRCLE", "ELLIPSE"} & {x.dxftype() for x in got} and len([x for x in got if x.dxftype() == "LINE"]) == 2
    assert e not in d.entities()


def test_explode_net_ezdxf_bo_qua(d, monkeypatch):
    b = d.doc.blocks.new("B")
    b.add_line((0, 0), (2, 0))
    b.add_point((1, 1))

    def transform(self, m):
        raise NotImplementedError                               # ezdxf bắt lỗi này và chỉ gọi skipped_entity_callback
    monkeypatch.setattr(ezdxf.entities.Point, "transform", transform)
    e = them(d, "INSERT", {"name": "B", "insert": (0, 0)})
    with pytest.raises(SketchError, match="1 nét.*POINT"):
        lam(d, ed.explode, [e])
    assert d.entities() == [e]
    assert [x.dxftype() for x in lam(d, ed.explode, [e], force=True)] == ["LINE"]


def test_explode_minsert_va_kich_thuoc_trong_block(d):
    b = d.doc.blocks.new("B")
    r = b.add_linear_dim((0, 15), (0, 0), (30, 0), dimstyle="EZDXF")
    r.render()
    e = them(d, "INSERT", {"name": "B", "insert": (0, 0), "column_count": 2, "column_spacing": 100, "xscale": 2, "yscale": 2,
                           "zscale": 2})
    got = lam(d, ed.explode, [e])
    assert [x.dxftype() for x in got] == ["DIMENSION"] * 2
    assert all("60" in x.get_geometry_block().query("MTEXT")[0].text for x in got)
    roi = lam(d, ed.explode, got[:1])
    assert "LINE" in {x.dxftype() for x in roi}


def test_explode_khong_duoc(d):
    with pytest.raises(SketchError, match="HATCH"):
        lam(d, ed.explode, [_ve(d, "HATCH")])
    with pytest.raises(SketchError, match="nét đơn"):
        lam(d, ed.explode, [line(d, (0, 0), (1, 0))])
    with pytest.raises(SketchError, match="KHONG_CO"):
        lam(d, ed.explode, [them(d, "INSERT", {"name": "KHONG_CO", "insert": (0, 0)})])


# ---------------------------------------------------------------- join

def test_join_4_line(d):
    a = line(d, (20, 0), (0, 0), layer="PHOI", color=4)
    cac = [a, line(d, (20, 10), (0, 10)), line(d, (20, 0), (20, 10.005)), line(d, (0, 10), (0, 0))]
    e = lam(d, ed.join, cac)
    assert so_net(d) == ["LWPOLYLINE"] and e.closed and len(e) == 4
    assert (e.dxf.layer, e.dxf.color) == ("PHOI", 4) and dien_tich(e) == pytest.approx(200, abs=0.1)
    assert sh.curve_of(e)[1][0][:2] == (20, 0)


def test_join_ho_0_5(d):
    cac = [line(d, (0, 0), (10, 0)), line(d, (10.5, 0), (20, 0)), line(d, (20, 0), (20, 5))]
    with pytest.raises(SketchError, match="chưa nối liền"):
        lam(d, ed.join, cac)
    with pytest.raises(SketchError, match="chưa nối liền"):
        lam(d, ed.join, cac[:2])
    with pytest.raises(SketchError, match="chia nhánh"):
        lam(d, ed.join, [*cac[1:], line(d, (20, 0), (30, 9))])
    with pytest.raises(SketchError, match="Nét kín"):
        lam(d, ed.join, [cac[0], tron(d, (0, 0), 3)])
    assert d.entities()[:3] == cac


def test_join_thang_hang(d):
    a = line(d, (10, 10), (5, 5), layer="PHOI")
    assert lam(d, ed.join, [a, line(d, (0, 0), (5, 5)), line(d, (8, 8), (20, 20))]) is a
    la(sh.curve_of(a), ("L", (20, 20), (0, 0)))
    assert d.entities() == [a]


def test_join_lon_xon(d):
    a = cung(d, (10, 5), 5, 270, 90)
    w = poly(d, [(10, 10), (0, 10, 0.5), (0, 3)])
    e = lam(d, ed.join, [a, line(d, (0, 0), (10, 0)), w])
    la(sh.curve_of(e), ("W", ((0, 0, 0), (10, 0, 1), (10, 10, 0), (0, 10, 0.5), (0, 3, 0)), False))
    with pytest.raises(SketchError):
        lam(d, ed.join, [e])


@pytest.mark.parametrize("vun", [[(10.003, 0.004)], [(10.003, 0.004), (10.005, 0.001), (10.008, 0.002), (10.004, 0.006)]])
@pytest.mark.parametrize("cuoi", [[(10, 10)], [(10, 10), (0, 10), (0, 0)], []])
def test_join_co_doan_ngan_hon_tol(d, vun, cuoi):
    pts = [(0, 0), (10, 0), *vun, *cuoi]
    cac = [line(d, *((q, p) if k % 2 else (p, q))) for k, (p, q) in enumerate(zip(pts, pts[1:]))]
    e = lam(d, ed.join, [cac[0], *cac[:0:-1]])
    cur = sh.curve_of(e)
    assert cur[2] == (len(cuoi) == 3)
    assert np.array([p[:2] for p in cur[1]]) == pytest.approx(np.array(pts[:-1] if cur[2] else pts))


# ---------------------------------------------------------------- stretch, chép thuộc tính

def test_stretch(d):
    e = chu_nhat(d)
    lam(d, ed.stretch, [e, e], (25, 15), (15, -5), (5, 0))
    assert hop(d, e) == pytest.approx(np.array([(0, 0), (25, 10)])) and e.closed


def test_stretch_tung_loai(d):
    khung = (10, -50), (100, 50)
    ln, ar = line(d, (0, 0), (20, 0)), cung(d, (10, 0), 5, 0, 180)
    w = poly(d, [(0, 0, 0.5), (20, 0), (0, 9)])
    trong, ngoai = tron(d, (12, 0), 30), tron(d, (9, 0), 30)
    chu = them(d, "TEXT", {"insert": (8, 0), "height": 3, "text": "WWWWWW"})
    sp = chen(d, lambda b: b.add_open_spline([(0, 0), (10, 15), (30, -5), (40, 0)]))
    lam(d, ed.stretch, d.entities(), *khung, (3, 1))
    la(sh.curve_of(ln), ("L", (0, 0), (23, 1)))
    assert sk.at(sh.curve_of(ar), 0) == pytest.approx((18, 1)) and sk.at(sh.curve_of(ar), 1) == pytest.approx((5, 0))
    assert sh.curve_of(ar)[4] == pytest.approx(math.pi)
    la(sh.curve_of(w), ("W", ((0, 0, 0.5), (23, 1, 0), (0, 9, 0)), False))
    assert sh.curve_of(trong)[1] == (15, 1) and sh.curve_of(ngoai)[1] == (9, 0)
    assert tuple(chu.dxf.insert)[:2] == (8, 0) and tuple(sp.control_points[0])[:2] == pytest.approx((0, 0))
    with pytest.raises(SketchError, match="Không có đỉnh"):
        lam(d, ed.stretch, [ln], (50, 50), (60, 60), (1, 0))
    with pytest.raises(SketchError, match="trùng nhau"):
        lam(d, ed.stretch, [ln], (-1, -1), (1, 1), (23, 1))


def test_match_props(d):
    src = line(d, (0, 0), (1, 0), layer="THR", color=3, lineweight=50)
    e = tron(d, (0, 0), 1, color=1, linetype="DASHED", true_color=0x123456)
    lam(d, ed.match_props, src, [e, src])
    assert (e.dxf.layer, e.dxf.color, e.dxf.lineweight) == ("THR", 3, 50)
    assert not e.dxf.hasattr("linetype") and not e.dxf.hasattr("true_color")


# ---------------------------------------------------------------- cao độ, bề dày, nét lật

def dat(e, lat):
    """Đưa nét lên cao độ 5, dày 2, lật nếu cần; hình nhìn từ trên giữ nguyên."""
    cur = sh.curve_of(e)
    if lat:
        e.dxf.extrusion = (0, 0, -1)
    z = -5 if lat else 5
    if e.dxftype() == "LINE":
        e.dxf.start, e.dxf.end = e.dxf.start.replace(z=5), e.dxf.end.replace(z=5)
    elif e.dxftype() == "LWPOLYLINE":
        e.dxf.elevation = z
    else:
        e.dxf.center = e.dxf.center.replace(z=z)
    e.dxf.thickness = 2
    assert sh.write_curve(e, cur)
    return e


def cao_do(e):
    s = -1 if tuple(e.dxf.get("extrusion", (0, 0, 1))) == (0, 0, -1) else 1
    z = (e.dxf.start.z if e.dxftype() == "LINE" else s * (e.dxf.elevation if e.dxftype() == "LWPOLYLINE" else e.dxf.center.z))
    return z, s, e.dxf.get("thickness", 0)


@pytest.mark.parametrize("lat", [False, True])
@pytest.mark.parametrize("phep", ["trim line", "trim tròn", "trim đa tuyến", "offset", "offset tròn", "offset line", "explode",
                                  "join", "fillet", "fillet nhập", "chamfer"])
def test_giu_cao_do(d, phep, lat):
    cat = [line(d, (x, -50), (x, 50)) for x in (5, 12)]
    if phep.startswith("trim") or phep.startswith("offset") or phep == "explode":
        e = {"line": lambda: line(d, (0, 0), (20, 0)), "tròn": lambda: tron(d, (8, 0), 10)}.get(
            phep.split()[-1], lambda: poly(d, [(0, 0), (20, 0, 0.5), (20, 10)]))()
        es = [dat(e, lat)]
    else:
        es = [dat(line(d, (0, 0), (20, 0)), lat),
              dat(poly(d, [(20, 0), (20, 10), (30, 10)]) if phep == "fillet nhập" else line(d, (20, 0), (20, 10)), lat)]
    hinh = sh.curve_of(es[0])
    if phep.startswith("trim"):
        got = lam(d, ed.trim, es[0], (8, 10) if "tròn" in phep else (8, 0), cat)
        assert len(got) == (1 if "tròn" in phep else 2)
    elif phep.startswith("offset"):
        got = lam(d, ed.offset, es[0], 1, (8, 2))
    elif phep == "explode":
        got = lam(d, ed.explode, es)
        assert len(got) == 2 and all(sk.nearest(hinh, sk.at(sh.curve_of(x), t))[0] < 1e-9 for x in got for t in (0, 0.5, 1))
    elif phep == "join":
        got = [lam(d, ed.join, es)]
    else:
        args = (es[0], (5, 0), es[1], (20, 5))
        got = [lam(d, ed.chamfer, *args, 1, 1) if phep == "chamfer" else lam(d, ed.fillet, *args, 1)]
    assert [cao_do(x) for x in got] == [(5, -1 if lat else 1, 2)] * len(got)
    if phep.startswith("trim") or phep.startswith("offset"):
        kc = 1 if phep.startswith("offset") else 0
        giua = [sk.at(p, 0.5) for x in got for p in sk.prims(sh.curve_of(x))]
        assert [sk.nearest(hinh, q)[0] for q in giua] == pytest.approx([kc] * len(giua), abs=1e-6)


def test_khac_cao_do_khong_noi(d):
    a, b = dat(line(d, (0, 0), (20, 0)), False), line(d, (20, 0), (20, 10))
    for ham, args in ((ed.fillet, (1,)), (ed.fillet, (0,)), (ed.chamfer, (1, 1))):
        with pytest.raises(SketchError, match="cao độ"):
            lam(d, ham, a, (5, 0), b, (20, 5), *args)
    with pytest.raises(SketchError, match="cao độ"):
        lam(d, ed.join, [a, b])


# ---------------------------------------------------------------- chép từ layer khoá

@pytest.mark.parametrize("phep", [lambda d, e: ed.copy(d, [e], (0, 5)), lambda d, e: ed.offset(d, e, 1, (5, 5)),
                                  lambda d, e: ed.mirror(d, [e], (0, 9), (1, 9))])
def test_chep_tu_layer_khoa(d, phep):
    for ten in ("KHOA", "VE", "THR"):
        d.add_layer(ten)
    d.layer = "VE"
    khoa, mo = line(d, (0, 0), (10, 0), layer="KHOA"), line(d, (0, 0), (10, 0), layer="THR")
    d.set_layer("KHOA", locked=True)
    assert [lam(d, phep, e)[0].dxf.layer for e in (khoa, mo)] == ["VE", "THR"]
    assert khoa.dxf.layer == "KHOA"
    d.set_layer("VE", locked=True)
    n = len(d.entities())
    with pytest.raises(DraftError, match="VE.*khoá"):
        lam(d, phep, khoa)
    assert len(d.entities()) == n
    assert lam(d, phep, mo)[0].dxf.layer == "THR"


# ---------------------------------------------------------------- hoàn tác

HOAN_TAC = {
    "move": lambda d, a, w, c, i: ed.move(d, d.entities(), (1, 2)),
    "copy": lambda d, a, w, c, i: ed.copy(d, d.entities(), (1, 2)),
    "rotate": lambda d, a, w, c, i: ed.rotate(d, d.entities(), (1, 2), 33),
    "scale": lambda d, a, w, c, i: ed.scale(d, d.entities(), (1, 2), 3),
    "mirror": lambda d, a, w, c, i: ed.mirror(d, d.entities(), (1, 2), (5, 3), False),
    "mirror giữ": lambda d, a, w, c, i: ed.mirror(d, d.entities(), (1, 2), (5, 3)),
    "array_rect": lambda d, a, w, c, i: ed.array_rect(d, d.entities(), 2, 2, 3, 3),
    "array_polar": lambda d, a, w, c, i: ed.array_polar(d, d.entities(), (1, 2), 3),
    "offset": lambda d, a, w, c, i: ed.offset(d, w, 1, (5, 5)),
    "trim": lambda d, a, w, c, i: ed.trim(d, c, (3, 0)),
    "extend": lambda d, a, w, c, i: ed.extend(d, a, (9, -4), [d.add("CIRCLE", {"center": (30, -4), "radius": 2})]),
    "fillet": lambda d, a, w, c, i: ed.fillet(d, w, (10, 0), w, (20, 5), 2),
    "fillet nhập": lambda d, a, w, c, i: ed.fillet(d, a, (5, -4), d.entities()[-1], (40, 5), 1),
    "chamfer": lambda d, a, w, c, i: ed.chamfer(d, w, (10, 0), w, (20, 5), 2, 1),
    "explode": lambda d, a, w, c, i: ed.explode(d, [w, i]),
    "join": lambda d, a, w, c, i: ed.join(d, [d.entities()[-1], d.add("LINE", {"start": (40, 9), "end": (0, 30)})]),
    "stretch": lambda d, a, w, c, i: ed.stretch(d, d.entities(), (8, -9), (25, 30), (1, 2)),
    "match_props": lambda d, a, w, c, i: ed.match_props(d, a, d.entities()),
}


@pytest.mark.parametrize("ten", HOAN_TAC)
def test_hoan_tac(d, ten):
    """1 bước hoàn tác trả lại đúng y nguyên, làm lại cũng vậy."""
    a = line(d, (0, -4), (10, -4), layer="PHOI")
    w, c = chu_nhat(d, color=2), tron(d, (0, 0), 3)
    i = _ve(d, "INSERT")
    _ve(d, "DIMENSION")
    _ve(d, "TEXT")
    poly(d, [(40, 0), (40, 9)])

    def anh():
        out = []
        for e in d.entities():
            subs = [*getattr(e, "attribs", ()), *(e.get_geometry_block() if e.dxftype() == "DIMENSION" else ())]
            out.append([(x.dxf.all_existing_dxf_attribs(), x.lwpoints.values.tolist() if x.dxftype() == "LWPOLYLINE" else 0)
                        for x in (e, *subs)])
        return out

    truoc = anh()
    lam(d, lambda dr: HOAN_TAC[ten](dr, a, w, c, i))
    sau = anh()
    assert sau != truoc
    assert d.undo() == "Sửa"
    assert anh() == truoc
    d.redo()
    assert anh() == sau


def test_luu_mo_lai(d, tmp_path):
    """Sửa đủ kiểu rồi lưu: ezdxf kiểm tra không thấy lỗi."""
    for ten in ("INSERT", "DIMENSION", "TEXT", "MTEXT", "HATCH", "ELLIPSE"):
        _ve(d, ten)
    w = chu_nhat(d)
    lam(d, ed.mirror, d.entities(), (1, 2), (5, 3))
    lam(d, ed.scale, d.entities(), (0, 0), 1.5)
    lam(d, ed.fillet, w, (10, 0), w, (30, 5), 2)
    lam(d, ed.explode, [e for e in d.entities() if e.dxftype() in ("INSERT", "DIMENSION")])
    d.save(str(tmp_path / "a.dxf"))
    doc = ezdxf.readfile(tmp_path / "a.dxf")
    audit = doc.audit()
    assert not audit.errors and not audit.fixes
    assert len(doc.modelspace()) == len(d.entities())


def test_fillet_r0_da_tuyen_3_dinh_co_cung(d):
    """2 cạnh chỉ gặp nhau ở phía kia của đa tuyến: báo lỗi, không được làm mất nét."""
    e = poly(d, [(17.07, 0), (-20, 20), (20, 5, -0.4)], True)
    cu = sh.curve_of(e)
    with pytest.raises(SketchError), d.step("Bo"):
        ed.fillet(d, e, (7.41, 4.60), e, (12.60, 7.69), 0)
    assert sh.curve_of(e) == cu and e in d
