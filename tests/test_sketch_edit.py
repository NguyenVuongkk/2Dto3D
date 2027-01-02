"""Phép sửa nét của sketch: kết quả phải nối khít và thành vùng kín dùng được để Extrude."""
import math
import random

import pytest

from jig2d3d.core import sketch_edit as se
from jig2d3d.core import sketch_geo as sk
from jig2d3d.core.part3d import profile
from jig2d3d.core.sketch_geo import SketchError

H = math.pi / 2


def rounded(x0, y0, x1, y1, r):
    c = tuple(sk.rectangle((x0, y0), (x1, y1)))
    for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        c = se.fillet_corner(c, p, r)
    return c


def area(curves):
    prof = profile(tuple((c, False) for c in curves))
    assert not prof.open and not prof.crossed, prof.open
    assert not sk.loops(curves, 1e-6)[1]
    assert all(c[0] != "A" or 0 < c[4] <= sk.TAU for c in curves)
    return sum(r.poly.area for r in prof.regions if r.level % 2 == 0)


def test_offset_chu_nhat_va_bo_goc():
    a = sk.rectangle((0, 0), (40, 30))
    assert area(se.offset(a, range(4), 2)) == pytest.approx(44 * 34)
    assert area(se.offset(a, range(4), -2)) == pytest.approx(36 * 26)
    assert area(se.offset(a, range(4), 2, (20, 15))) == pytest.approx(36 * 26)
    assert area(se.offset(a, range(4), 2, (99, 15))) == pytest.approx(44 * 34)
    assert len(se.offset(a, range(4), 2, both=True)) == 8
    with pytest.raises(SketchError):
        se.offset(a, range(4), 16, (20, 15))
    b = rounded(0, 0, 40, 30, 5)
    out = se.offset(b, range(8), 3)
    assert len(out) == 8 and area(out) == pytest.approx(46 * 36 - (4 - math.pi) * 64, rel=1e-3)
    inside = se.offset(b, range(8), 8, (20, 15))                 # cung bo bị thu hết: còn 4 cạnh vuông góc
    assert [c[0] for c in inside] == ["L"] * 4 and area(inside) == pytest.approx(24 * 14)
    clockwise = [("L", c[2], c[1]) for c in a[::-1]]
    assert area(se.offset(clockwise, range(4), 2)) == pytest.approx(44 * 34)


def test_offset_bo_doan_tu_cat():
    pts = [(0, 0), (60, 0), (60, 30), (35, 30), (35, 10), (30, 10), (30, 30), (0, 30)]       # khe rộng 5
    a = [("L", p, q) for p, q in zip(pts, pts[1:] + pts[:1])]
    out = se.offset(a, range(8), 3)                              # ra ngoài 3: khe khép lại
    assert area(out) == pytest.approx(66 * 36)
    pts = [(0, 0), (60, 0), (60, 30), (40, 30), (40, 4), (20, 4), (20, 30), (0, 30)]         # cổ hẹp 4
    a = [("L", p, q) for p, q in zip(pts, pts[1:] + pts[:1])]
    out = se.offset(a, range(8), -3)                             # vào trong: tách thành 2 vùng
    assert len(sk.loops(out)[0]) == 2 and area(out) == pytest.approx(2 * 14 * 24)


def test_offset_tron_cung_net_ho():
    c = [("C", (0.0, 0.0), 5.0)]
    assert se.offset(c, [0], 2) == [("C", (0.0, 0.0), 7.0)] and se.offset(c, [0], 2, (1, 0)) == [("C", (0.0, 0.0), 3.0)]
    with pytest.raises(SketchError):
        se.offset(c, [0], 6, (1, 0))
    a = [("L", (0, 0), (10, 0)), ("L", (10, 0), (10, 10))]
    assert se.offset(a, [0, 1], 2, (5, 5)) == [("L", (0.0, 2.0), pytest.approx((8, 2))), ("L", pytest.approx((8, 2)), (8.0, 10.0))]
    out = se.offset(a, [0, 1], 2, (5, -5))
    assert out[0][2] == pytest.approx((12, -2)) == out[1][1]
    s = se.slot((0, 0), (20, 0), 4)
    assert area(se.offset(s, range(4), 1)) == pytest.approx(200 + 25 * math.pi, rel=1e-3)
    assert area(se.offset(s, range(4), -1)) == pytest.approx(120 + 9 * math.pi, rel=1e-3)
    with pytest.raises(SketchError):
        se.offset([*a, ("L", (10, 0), (20, 0))], range(3), 1)


@pytest.mark.parametrize("seed", range(60))
def test_offset_ngau_nhien_khop_shapely(seed):
    """So diện tích với phép buffer của shapely (góc nhọn kéo dài) trên đa giác hình sao có bo góc."""
    from shapely.geometry import Polygon
    rng = random.Random(seed)
    n = rng.randint(4, 9)
    pts = [sk.polar((0, 0), rng.uniform(15, 40), sk.TAU * (k + rng.uniform(-0.25, 0.25)) / n) for k in range(n)]
    a = tuple(("L", p, q) for p, q in zip(pts, pts[1:] + pts[:1]))
    for p in rng.sample(pts, 2):
        try:
            a = se.fillet_corner(a, p, rng.uniform(0.5, 3))
        except SketchError:
            pass
    d = rng.choice((-1, 1)) * rng.uniform(0.5, 5)
    ring = sk.ring_points(sk.loops(a)[0][0])
    want = Polygon(ring).buffer(d, join_style="mitre", mitre_limit=10, quad_segs=64)
    if want.is_empty:
        return
    got = se.offset(a, range(len(a)), d)
    assert area(got) == pytest.approx(want.area, rel=6e-3, abs=0.5)


def test_fillet():
    a = tuple(sk.rectangle((0, 0), (40, 30)))
    b = se.fillet_corner(a, (39.9, 0.2), 5)
    assert b == (("L", (0.0, 0.0), (35.0, 0.0)), ("L", (40.0, 5.0), (40.0, 30.0)), a[2], a[3], ("A", (35.0, 5.0), 5.0, pytest.approx(3 * H),
                                                                                              pytest.approx(H)))
    assert area(rounded(0, 0, 40, 30, 5)) == pytest.approx(1200 - (4 - math.pi) * 25, rel=1e-3)
    assert area(rounded(0, 0, 40, 30, 15)) > 0                    # cạnh ngắn bị bo hết: bỏ cạnh đó
    with pytest.raises(SketchError):
        se.fillet_corner(a, (0, 0), 31)
    with pytest.raises(SketchError):
        se.fillet_corner(b, (35, 0), 1)                          # chỗ đã nối trơn
    with pytest.raises(SketchError):
        se.fillet_corner(a[:1], (0, 0), 1)


def test_fillet_duong_cung():
    a = (("L", (-10, 0), (10, 0)), ("A", (0.0, 0.0), 10.0, 0.0, math.pi))       # nửa hình tròn
    b = se.fillet_corner(a, (10, 0), 2)
    b = se.fillet_corner(b, (-10, 0), 2)
    assert 0 < 50 * math.pi - area(b) < 4
    for i, arc in enumerate(b[2:]):
        assert arc[2] == 2 and arc[4] < math.pi and sk.dist(arc[1], (0, 0)) == pytest.approx(8)
    for seed in range(40):                                       # 2 cung bất kỳ gặp nhau
        rng = random.Random(seed)
        m, k = (rng.uniform(4, 9), 0.0), (-rng.uniform(4, 9), 0.0)
        r, s = m[0] + rng.uniform(1, 4), -k[0] + rng.uniform(1, 4)
        pts = sk.meet(("C", m, r), ("C", k, s))
        if len(pts) != 2:
            continue
        hi, lo = sorted(pts, key=lambda p: -p[1])
        lens = (("A", m, r, sk.angle(m, hi) % sk.TAU, (sk.angle(m, lo) - sk.angle(m, hi)) % sk.TAU),
                ("A", k, s, sk.angle(k, lo) % sk.TAU, (sk.angle(k, hi) - sk.angle(k, lo)) % sk.TAU))
        whole = area(lens)
        done = se.fillet_corner(lens, hi, 0.3)
        assert whole - 1 < area(done) < whole


def test_chamfer():
    a = tuple(sk.rectangle((0, 0), (40, 30)))
    b = se.chamfer_corner(a, (40, 30), 3)
    assert b[-1] == ("L", (40.0, 27.0), (37.0, 30.0)) and area(b) == pytest.approx(1200 - 4.5)
    assert area(se.chamfer_corner(a, (0, 0), (2, 6))) == pytest.approx(1200 - 6)
    for bad in ((a, (0, 0), 31), (a, (0, 0), 0), (rounded(0, 0, 40, 30, 5), (5, 0), 1)):
        with pytest.raises(SketchError):
            se.chamfer_corner(*bad)


def test_extend_va_split():
    a = (("L", (0, 0), (10, 0)), ("L", (20, -5), (20, 5)), ("L", (30, -5), (30, 5)), ("A", (0.0, 0.0), 30.0, 0.5, 1.0))
    assert se.extend(a, 0, (9, 0)) == ("L", (0, 0), pytest.approx((20, 0)))
    with pytest.raises(SketchError):
        se.extend(a, 0, (1, 0))
    b = (*a[:3], ("L", (-50, -40), (50, -40)), ("L", (0, 0), (0, 60)), ("A", (0.0, 0.0), 25.0, 0.5, 0.5))
    got = se.extend(b, 5, sk.polar((0, 0), 25, 1.0))
    assert got[3:] == pytest.approx((0.5, H - 0.5))
    got = se.extend((("L", (0, 0), (60, 0)), b[5]), 1, sk.polar((0, 0), 25, 0.5))
    assert got[3] % sk.TAU == pytest.approx(0, abs=1e-9) and got[4] == pytest.approx(1.0)


def test_mirror():
    a = rounded(5, 0, 40, 30, 5) + (("C", (10.0, 9.0), 2.0),)
    axis = ("L", (0, 0), (0, 10))
    b = se.mirror(a, range(len(a)), axis)
    assert area(b) == pytest.approx(area(a)) and b[-1] == ("C", (-10.0, 9.0), 2.0)
    assert sk.bbox(b)[0] == pytest.approx((-40, 0)) and sk.bbox(b)[1] == pytest.approx((-5, 30))
    half = (("L", (0, 0), (20, 0)), ("A", (20.0, 10.0), 10.0, 3 * H, math.pi), ("L", (20, 20), (0, 20)))
    assert area([*half, *se.mirror(half, range(3), axis)]) == pytest.approx(800 + 100 * math.pi, rel=1e-3)
    assert se.mirror([("L", (-5, 3), (5, 3)), axis], [0, 1], axis) == []
    back = se.mirror(se.mirror(a, range(len(a)), ((1, 2), (5, 9))), range(len(a)), ((1, 2), (5, 9)))
    assert all(se._same(x, y) for x, y in zip(a, back))


def test_nhan_ban_va_doi():
    a = (("C", (5.0, 5.0), 1.0), ("L", (0, 0), (1, 0)))
    got = se.linear_copy(a, [0], (10, 0), 3, (0, 20), 2)
    assert [c[1] for c in got] == [(15, 5), (25, 5), (5, 25), (15, 25), (25, 25)]
    got = se.circular_copy(a, [0], (0, 0), 4)
    assert [c[1] for c in got] == [(-5, 5), (-5, -5), (5, -5)]
    got = se.circular_copy(a, [1], (0, 0), 3, 90)
    assert got[-1] == ("L", (0, 0), (0, 1)) and got[0][2] == pytest.approx((math.sqrt(0.5),) * 2)
    assert se.linear_copy(a, [0], (0, 0), 1) == []
    b = se.transform_ids(a, [0], (1, 2), 90, (5, 0), 2)
    assert b == (("C", (-4.0, 2.0), 2.0), a[1])
    for bad in (lambda: se.linear_copy(a, [0], (0, 0), 3), lambda: se.linear_copy(a, [0], (1, 0), 0), lambda: se.circular_copy(a, [0], (0, 0), 3, 0),
                lambda: se.transform_ids(a, [0], scale=0), lambda: se.mirror(a, [0], ((1, 1), (1, 1)))):
        with pytest.raises(SketchError):
            bad()


def test_hinh_dung_san():
    assert area(se.slot((0, 0), (12, 9), 4)) == pytest.approx(120 + 16 * math.pi, rel=1e-3)
    for cw, sweep in ((None, H), (True, 3 * H), (False, H)):
        got = se.arc_slot((0, 0), (20, 0), (0, 7), 3, cw)
        assert got[0][4] == pytest.approx(sweep) and area(got) == pytest.approx(sweep * 20 * 6 + 9 * math.pi, rel=2e-3)
    for n in (3, 6, 9):
        assert area(se.polygon((1, 2), (11, 2), n)) == pytest.approx(n / 2 * 100 * math.sin(sk.TAU / n))
    assert area(se.rect_center((5, 5), (15, 8))) == pytest.approx(120)
    assert area(se.rect3((0, 0), (8, 6), (0, 10))) == pytest.approx(80)
    bad = [(se.slot, (0, 0), (0, 0), 1), (se.slot, (0, 0), (5, 0), 0), (se.arc_slot, (0, 0), (2, 0), (0, 2), 3), (se.polygon, (0, 0), (1, 0), 2),
           (se.rect3, (0, 0), (1, 0), (5, 0)), (se.rect_center, (0, 0), (0, 3)), (se.arc_center, (0, 0), (0, 0), (1, 1)),
           (se.arc_slot, (0, 0), (20, 0), (20, -2), 3, False)]
    for f, *args in bad:
        with pytest.raises(SketchError):
            f(*args)


def test_cung_tiep_tuyen_va_cung_tam():
    a = [("L", (0, 0), (10, 0))]
    assert se.tangent_arc(a, (10, 0), (10, 8)) == ("A", (10.0, 4.0), 4.0, pytest.approx(3 * H), pytest.approx(math.pi))
    b = se.tangent_arc(a, (0, 0), (-3, -3))                       # đi tiếp về bên trái của đầu trái
    assert b[2] == pytest.approx(3) and sk.at(b, 0.5)[0] < 0 and b[4] == pytest.approx(H)
    assert se.tangent_arc(a, (10, 0), (20, 0)) == ("L", (10, 0), (20, 0))
    with pytest.raises(SketchError):
        se.tangent_arc(a, (10, 0), (5, 0))
    with pytest.raises(SketchError):
        se.tangent_arc(a, (3, 3), (5, 0))
    assert se.arc_center((0, 0), (5, 0), (0, 2)) == ("A", (0, 0), 5.0, 0.0, pytest.approx(H))
    assert se.arc_center((0, 0), (5, 0), (0, -2)) == ("A", (0, 0), 5.0, pytest.approx(3 * H), pytest.approx(H))
    assert se.arc_center((0, 0), (5, 0), (0, -2), False)[4] == pytest.approx(3 * H)


def test_bao_loi_deu_co_ban_dich():
    import ast
    from pathlib import Path

    from jig2d3d.i18n import ZH
    from jig2d3d.i18n_tk_loi_phac import ZH as MINE
    core = Path(se.__file__).parent
    for name in ("sketch_rules", "sketch_edit", "sketch_geo"):
        for n in ast.walk(ast.parse((core / f"{name}.py").read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("SketchError", "_positive"):
                for a in n.args:
                    if isinstance(a, ast.Constant) and isinstance(a.value, str):
                        assert a.value in ZH or a.value in MINE, a.value


def _lech_elip(poly, c, a, b, rot, n=360):
    """Khoảng cách lớn nhất từ n điểm của nét tới elip thật (bán trục a, b, xoay rot)."""
    ps = sk.prims(poly)
    worst = 0.0
    for k in range(n):
        s = k / n * len(ps)
        x, y = sk.sub(sk.at(ps[int(s)], s % 1), c)
        x, y = x * math.cos(rot) + y * math.sin(rot), y * math.cos(rot) - x * math.sin(rot)
        t = math.atan2(y / b, x / a)
        for _ in range(20):                            # Newton: chân đường vuông góc hạ xuống elip
            dx, dy = a * math.cos(t) - x, b * math.sin(t) - y
            g = -dx * a * math.sin(t) + dy * b * math.cos(t)
            t -= g / ((a * math.sin(t)) ** 2 + (b * math.cos(t)) ** 2 - dx * a * math.cos(t) - dy * b * math.sin(t))
        worst = max(worst, math.hypot(a * math.cos(t) - x, b * math.sin(t) - y))
    return worst


@pytest.mark.parametrize("major, ratio", [((10, 2), 0.5), ((0, 3), 1.0), ((150, 0), 0.3), ((-60, 90), 0.08), ((4, 1), 2.5)])
def test_ellipse(major, ratio):
    e = sk.ellipse((3, 4), major, ratio)
    a = math.hypot(*major)
    assert sk.is_closed(e)
    assert _lech_elip(e, (3, 4), a, a * ratio, sk.angle(major)) < 0.01
    ps = sk.prims(e)
    for p, q in zip(ps, ps[1:] + ps[:1]):              # nối khít và trơn
        assert sk.dist(sk.at(p, 1), sk.at(q, 0)) < 1e-6
        turn = (p[3] + p[4] - q[3]) % sk.TAU
        assert min(turn, sk.TAU - turn) < 1e-6
    assert area([e]) == pytest.approx(math.pi * a * a * ratio, rel=2e-3)


def test_ellipse_khong_hop_le():
    with pytest.raises(SketchError):
        sk.ellipse((0, 0), (0, 0), 0.5)


def test_dan_ellipse(tmp_path):
    """Chép elip trọn vòng trong AutoCAD rồi dán vào sketch."""
    import ezdxf

    from jig2d3d.core import cad_paste as cp
    doc = ezdxf.new()
    doc.modelspace().add_ellipse((3, 4), (10, 2), 0.5)
    path = tmp_path / "chep.dxf"
    doc.saveas(path)
    got = cp.read_clip({"AutoCAD.r22": str(path).encode("utf-16-le") + b"\0\0"})
    assert not got.skipped
    curves = [c for c, _ in got.curves]
    assert area(curves) == pytest.approx(math.pi * 104 * 0.5, rel=2e-3)
