"""Bộ giải ràng buộc của sketch: hình sau khi đặt kích thước phải giống SolidWorks trên các ca người vẽ jig hay gặp."""
import json
import math
import random
import time

import pytest

from jig2d3d.core import sketch_geo as sk
from jig2d3d.core import sketch_rules as sr
from jig2d3d.core.sketch_geo import SketchError
from jig2d3d.core.sketch_rules import ORIGIN, U, V, Rule, auto, carry, layout, make_dim, make_relation, measure, relations_for, solve, status

H = math.pi / 2
HV = tuple(Rule(k, ((i, ""),)) for i, k in enumerate("HVHV"))


def rect(x0, y0, x1, y1):
    return tuple(sk.rectangle((x0, y0), (x1, y1)))


def rounded(x0, y0, x1, y1, r):
    return (("L", (x0 + r, y0), (x1 - r, y0)), ("A", (x1 - r, y0 + r), r, 3 * H, H), ("L", (x1, y0 + r), (x1, y1 - r)),
            ("A", (x1 - r, y1 - r), r, 0.0, H), ("L", (x1 - r, y1), (x0 + r, y1)), ("A", (x0 + r, y1 - r), r, H, H),
            ("L", (x0, y1 - r), (x0, y0 + r)), ("A", (x0 + r, y0 + r), r, 2 * H, H))


def dim(kind, value, *at):
    return Rule(kind, tuple((a, "") if isinstance(a, int) else a for a in at), float(value))


def same(got, want, tol=1e-8):
    assert len(got) == len(want)
    for a, b in zip(got, want):
        assert a[0] == b[0]
        if a[0] != "L":
            assert a[1] == pytest.approx(b[1], abs=tol) and a[2] == pytest.approx(b[2], abs=tol)
        for p, q in zip(sk.ends(a), sk.ends(b)):
            assert p == pytest.approx(q, abs=tol)
        if a[0] == "A":
            assert a[4] == pytest.approx(b[4], abs=tol)


def closed(curves):
    rings, bad = sk.loops(curves, 1e-6)
    return rings and not bad


def test_chu_nhat_tu_goc_giu_goc_va_van_vuong():
    a = rect(0, 0, 40, 30)
    rules = [dim("DIST", 100, 0)]
    b = solve(a, rules)
    assert b == rect(0, 0, 100, 30)                       # đúng tuyệt đối, không phải 99.9999999
    assert solve(b, [*rules, dim("DIST", 60, 1)]) == rect(0, 0, 100, 60)
    assert solve(a, [dim("DIST", 100, 2)]) == rect(0, 0, 100, 30)      # chọn cạnh trên cũng vậy
    assert solve(a, [dim("DIST", 60, 3)]) == rect(0, 0, 40, 60)


def test_net_dan_bo_4_goc_van_tiep_tuyen():
    a = rounded(10, 10, 60, 40, 5)
    same(solve(a, [dim("DIST", 50, 0)]), rounded(10, 10, 70, 40, 5))
    same(solve(a, [dim("DIST", 80, 6, 2)]), rounded(10, 10, 90, 40, 5))
    same(solve(a, [dim("DIST", 80, 2, 6)]), rounded(-20, 10, 60, 40, 5))     # thứ chọn sau dời
    b = solve(a, [dim("RAD", 8, 1)])                       # đổi 1 góc bo: 4 cạnh đứng yên
    lo, hi = sk.bbox(b)
    assert (*lo, *hi) == pytest.approx((10, 10, 60, 40), abs=1e-9)
    assert b[1][2] == 8 and closed(b) and b[4:] == a[4:]


def test_thu_nho_qua_ban_kinh_thi_bao_loi():
    with pytest.raises(SketchError) as e:
        solve(rounded(10, 10, 60, 40, 5), [dim("DIST", 8, 2, 6)])
    assert 0 in e.value.bad


def test_vat_goc_di_theo_canh():
    a = (("L", (0, 0), (37, 0)), ("L", (37, 0), (40, 3)), ("L", (40, 3), (40, 30)), ("L", (40, 30), (0, 30)), ("L", (0, 30), (0, 0)))
    b = solve(a, [dim("DIST", 70, 4, 2)])
    same(b, (("L", (0, 0), (67, 0)), ("L", (67, 0), (70, 3)), ("L", (70, 3), (70, 30)), ("L", (70, 30), (0, 30)), a[4]))


@pytest.mark.parametrize("flip", [False, True])
def test_kich_thuoc_lo_chi_lo_doi(flip):
    a = rounded(10, 10, 60, 40, 5) + (("C", (20.0, 20.0), 2.0), ("C", (40.0, 20.0), 2.0))
    order = (lambda *x: x[::-1]) if flip else (lambda *x: x)
    b = solve(a, [dim("DIST", 15, *order(6, 8))])
    assert b[:8] == a[:8] and b[8] == ("C", (25.0, 20.0), 2.0) and b[9] == a[9]
    b = solve(a, [dim("DX", 30, *order(ORIGIN, (8, "c"))), dim("DY", 25, *order(ORIGIN, (8, "c")))])
    assert b[:8] == a[:8] and b[8] == ("C", (30.0, 25.0), 2.0)
    b = solve(a, [dim("DX", 30, *order((8, "c"), (9, "c")))])
    assert b == ((*a[:8], ("C", (10.0, 20.0), 2.0), a[9]) if flip else (*a[:9], ("C", (50.0, 20.0), 2.0)))


def test_o_cat_doi_nguyen_khoi():
    a = rect(0, 0, 100, 60) + rect(20, 20, 40, 35)
    assert solve(a, [dim("DIST", 30, 3, 7)]) == rect(0, 0, 100, 60) + rect(30, 20, 50, 35)
    assert solve(a, [dim("DIST", 30, 7, 3)]) == rect(0, 0, 100, 60) + rect(30, 20, 50, 35)
    # đã có khoảng cách bên phải thì ô cắt phải đổi rộng, viền vẫn yên
    b = solve(a, [dim("DIST", 60, 5, 1), dim("DIST", 30, 3, 7)])
    assert b == rect(0, 0, 100, 60) + rect(30, 20, 40, 35)


def test_doi_duong_kinh():
    a = (("C", (5.0, 5.0), 2.0), ("C", (15.0, 5.0), 3.0))
    assert solve(a, [dim("DIA", 6.4, 0)]) == (("C", (5.0, 5.0), 3.2), a[1])
    assert solve(a, [dim("DIA", 6.4, 0), Rule("EQ", ((0, ""), (1, "")))])[1] == ("C", (15.0, 5.0), 3.2)


@pytest.mark.parametrize("value", [30, 90, 120, 179])
def test_goc_giua_2_duong(value):
    a = (("L", (0, 0), (10, 0)), ("L", (0, 0), (5, 5)))
    b = solve(a, [dim("ANG", value, 0, 1)])
    r = math.sqrt(50)
    assert b[0] == a[0] and b[1][1] == (0, 0)
    assert b[1][2] == pytest.approx((r * math.cos(math.radians(value)), r * math.sin(math.radians(value))), abs=1e-8)


def test_goc_bu_theo_cho_con_tro():
    a = (("L", (0, 0), (10, 0)), ("L", (0, 0), (5, 5)))
    refs = [(0, ""), (1, "")]
    assert [make_dim(a, refs, p).value for p in ((5, 2), (0, 5), (-5, -2), (0, -5))] == pytest.approx([45, 135, 45, 135])
    d = make_dim(a, refs, (0, 5))
    b = solve(a, [Rule(d.kind, d.at, 120.0, d.pos)])
    assert sk.angle(b[1][2]) == pytest.approx(math.radians(60))
    # góc với trục: trục không có chiều ngược
    for p in ((5, 2), (0, 5), (-5, -2), (0, -5)):
        d = make_dim(a, [U, (1, "")], p)
        assert d.at[0] == U and d.value == pytest.approx(45 if p[1] * p[0] > 0 else 135)
        assert measure(solve(a, [Rule(d.kind, d.at, 70.0)]), Rule(d.kind, d.at)) == pytest.approx(70)


def test_doi_xung():
    a = (("L", (0, -5), (0, 20)), ("C", (-10.0, 3.0), 2.0), ("C", (12.0, 5.0), 3.0))
    b = solve(a, [Rule("SYM", ((1, "c"), (2, "c"), (0, "")))])
    assert b == (a[0], a[1], ("C", (10.0, 3.0), 3.0))
    b = solve(a, [Rule("SYM", ((1, ""), (2, ""), V))])
    assert b == (a[0], a[1], ("C", (10.0, 3.0), 2.0))
    lines = (("L", (2, 0), (3, 9)), ("L", (-4, 9), (-1, 0)))
    b = solve(lines, [Rule("SYM", ((0, ""), (1, ""), V))])
    same(b, (lines[0], ("L", (-3, 9), (-2, 0))))
    arcs = (("A", (10.0, 0.0), 3.0, 0.2, 1.0), ("A", (-9.0, 1.0), 2.0, 2.0, 1.1))
    b = solve(arcs, [Rule("SYM", ((0, ""), (1, ""), V))])
    same(b, (arcs[0], ("A", (-10.0, 0.0), 3.0, math.pi - 1.2, 1.0)))


def test_keo_diem():
    a = rect(0, 0, 40, 30)
    assert solve(a, HV, ((2, "s"), (55, 44))) == rect(0, 0, 55, 44)
    assert solve(a, (*HV, Rule("COIN", ((0, "s"), ORIGIN)), dim("DIST", 40, 0)), ((2, "s"), (55, 44)))[1][2] == (40, 44)
    b = solve(a, (), ((2, "s"), (55, 44)))                 # không ràng buộc: chỉ đỉnh đó dời
    assert b == (a[0], ("L", (40, 0), (55, 44)), ("L", (55, 44), (0, 30)), a[3])
    assert solve(a, HV, ((1, ""), (70, 11))) == rect(0, 0, 70, 30)       # kéo thân cạnh
    assert solve(a, HV, ((1, "m"), (70, 11))) == rect(0, 0, 70, 30)
    assert solve((("L", (0, 0), (4, 2)),), (), ((0, "m"), (12, 5))) == (("L", (10, 4), (14, 6)),)
    c = (("C", (5.0, 5.0), 2.0),)
    assert solve(c, (), ((0, "c"), (8, 9))) == (("C", (8.0, 9.0), 2.0),)
    assert solve(c, (), ((0, ""), (5, 12))) == (("C", (5.0, 5.0), 7.0),)
    moved = solve(c, (dim("DIA", 4, 0),), ((0, ""), (5, 12)))[0]
    assert moved == ("C", (5.0, 10.0), 2.0)
    fixed = (dim("DIA", 4, 0), dim("DX", 5, ORIGIN, (0, "c")), dim("DY", 5, ORIGIN, (0, "c")))
    assert solve(c, fixed, ((0, "c"), (8, 9))) == c


def test_keo_diem_chi_chay_tren_1_duong():
    a = (("L", (0, 0), (10, 10)), ("C", (3.0, 3.0), 1.0))
    rules = (Rule("FIX", ((0, ""),)), Rule("COIN", ((1, "c"), (0, ""))), dim("DIA", 2, 1))
    assert solve(a, rules, ((1, "c"), (8, 2)))[1][1] == pytest.approx((5, 5), abs=1e-7)
    ring = (("C", (0.0, 0.0), 10.0), ("L", (10, 0), (30, 0)))
    rules = (Rule("COIN", ((0, "c"), ORIGIN)), dim("DIA", 20, 0), Rule("COIN", ((1, "s"), (0, ""))))
    b = solve(ring, rules, ((1, "s"), (0, 25)))
    assert b[0] == ring[0] and b[1][1] == pytest.approx((0, 10), abs=1e-3)
    arm = (("L", (0, 0), (10, 0)),)                        # kéo quá tầm với
    rules = (Rule("COIN", ((0, "s"), ORIGIN)), dim("DIST", 10, 0))
    assert solve(arm, rules, ((0, "e"), (30, 40)))[0][2] == pytest.approx((6, 8), abs=1e-3)


def test_mau_thuan_bao_dung_rang_buoc():
    a = rect(0, 0, 40, 30) + (("C", (90.0, 90.0), 3.0),)
    rules = (dim("DIA", 6, 4), *HV, dim("DIST", 40, 0), dim("DIST", 90, 2))
    with pytest.raises(SketchError) as e:
        solve(a, rules)
    assert {5, 6} <= e.value.bad and 0 not in e.value.bad and not e.value.bad & {1, 3}
    t = (("L", (0, 0), (10, 0)), ("L", (10, 0), (5, 8)), ("L", (5, 8), (0, 0)))
    with pytest.raises(SketchError) as e:
        solve(t, [dim("DIST", v, i) for i, v in enumerate((10, 10, 100))])
    assert e.value.bad == {0, 1, 2}
    with pytest.raises(SketchError) as e:
        solve(a, [dim("DIA", 0, 4)])
    assert e.value.bad == {0}
    with pytest.raises(SketchError) as e:
        solve(a, [dim("DIA", 5, 4), dim("DIA", 5, 77)])
    assert e.value.bad == {1}


def test_thua_nhung_khop_va_driven():
    a = rect(0, 0, 40, 30)
    more = (Rule("PAR", ((0, ""), (2, ""))), Rule("PERP", ((0, ""), (1, ""))), Rule("EQ", ((0, ""), (2, ""))))
    assert solve(a, (*HV, *more, dim("DIST", 100, 0), dim("DIST", 100, 2))) == rect(0, 0, 100, 30)
    driven = Rule("DIST", ((2, ""),), 40.0, None, True)
    assert solve(a, (*HV, driven, dim("DIST", 100, 0))) == rect(0, 0, 100, 30)
    assert sr.redundant(a, (*HV, dim("DIST", 40, 0)), dim("DIST", 40, 2))
    assert not sr.redundant(a, (*HV, dim("DIST", 40, 0)), dim("DIST", 30, 1))


def test_345_va_song_song():
    t = (("L", (0, 0), (10, 0)), ("L", (10, 0), (5, 8)), ("L", (5, 8), (0, 0)))
    b = solve(t, [dim("DIST", v, i) for i, v in enumerate((30, 40, 50))])
    assert [sk.length(c) for c in b] == pytest.approx([30, 40, 50]) and closed(b)
    a = rect(0, 0, 50, 30) + (("L", (10, 10), (20, 12)),)
    for kind, way in (("PAR", (1, 0)), ("PERP", (0, 1))):
        b = solve(a, make_relation(kind, a, [(0, ""), (4, "")]))
        assert b[:4] == a[:4]
        assert abs(sk.dot(sk.unit(sk.sub(b[4][2], b[4][1])), way)) == pytest.approx(1)
        assert sk.length(b[4]) == pytest.approx(sk.length(a[4]))


@pytest.mark.parametrize("kind", ["TAN", "COIN", "MID", "CONC", "COLL", "EQ", "H", "V", "FIX"])
def test_tung_quan_he(kind):
    a = (("L", (0, 0), (20, 0)), ("L", (3, 7), (9, 8)), ("C", (10.0, 9.0), 4.0), ("C", (30.0, 9.0), 5.0), ("A", (40.0, 0.0), 6.0, 0.3, 2.0))
    pick = {"TAN": [[(0, ""), (2, "")], [(2, ""), (3, "")], [(4, ""), (0, "")]], "COIN": [[(1, "s"), (0, "")], [(1, "e"), (2, "")],
            [(1, "s"), (3, "c")], [(1, "s"), ORIGIN], [(2, "c"), U], [(1, "s"), (4, "e")]], "MID": [[(0, ""), (2, "c")], [(1, "s"), (0, "")]],
            "CONC": [[(2, ""), (3, "")], [(2, ""), (4, "")]], "COLL": [[(0, ""), (1, "")], [V, (1, "")]],
            "EQ": [[(0, ""), (1, "")], [(2, ""), (3, ""), (4, "")]], "H": [[(1, "")], [(1, "s"), (2, "c")]], "V": [[(1, "")], [(1, "s"), (2, "c")]],
            "FIX": [[(1, "")], [(2, "")]]}[kind]
    for refs in pick:
        assert kind in relations_for(a, refs), refs
        rules = make_relation(kind, a, refs)
        b = solve(a, rules)
        assert solve(b, rules) == b                        # đã thoả thì không đổi nữa
        g = sr._geo(b)
        assert all(sr._satisfied(g, r, 1e-8) for r in rules)
        assert sum(x != y for x, y in zip(a, b)) <= 2


def test_tiep_tuyen_cho_noi_va_duong_dai():
    a = (("L", (0, 0), (20, 0)), ("A", (20.0, 6.0), 6.0, 3 * H, H), ("L", (26, 6), (30, 20)))
    b = solve(a, [Rule("TAN", ((2, ""), (1, "")))])
    c, t = b[1][1], b[2][1]
    assert abs(sk.dot(sk.unit(sk.sub(t, c)), sk.unit(sk.sub(b[2][2], t)))) < 1e-9 and dist(sk.at(b[1], 1), t) < 1e-8


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def test_da_giac_deu():
    n, r = 6, 10.0
    pts = [sk.polar((0, 0), r, sk.TAU * k / n) for k in range(n)]
    a = tuple(("L", pts[k], pts[(k + 1) % n]) for k in range(n)) + (("C", (0.0, 0.0), r),)
    rules = (*sr.polygon_rules(range(n), n), Rule("COIN", ((n, "c"), ORIGIN)), Rule("H", ((1, ""),)))
    b = solve(a, (*rules, dim("DIST", 20, 0)))
    assert [sk.length(c) for c in b[:n]] == pytest.approx([20] * n)
    assert b[n][1:] == ((0.0, 0.0), pytest.approx(20))
    assert status(b, (*rules, dim("DIST", 20, 0))) == (set(range(n + 1)), True)


def test_chu_nhat_tam_o_goc_dan_deu_2_ben():
    a = rect(-20, -15, 20, 15) + (("L", (-20, -15), (20, 15)),)
    rules = (*auto(a, range(5)), Rule("MID", (ORIGIN, (4, ""))))
    b = solve(a, (*rules, dim("DIST", 100, 0)))
    assert b == rect(-50, -15, 50, 15) + (("L", (-50, -15), (50, 15)),)
    assert status(b, (*rules, dim("DIST", 100, 0), dim("DIST", 30, 1)))[1]


def test_day_lo_theo_nhau():
    """Lỗ 2, 3 đo từ lỗ 1: đổi chỗ lỗ 1 thì cả dãy dời, viền đứng yên."""
    a = rect(0, 0, 100, 50) + tuple(("C", (20.0 + 25 * k, 20.0), 2.0) for k in range(3))
    chain = tuple(dim("DX", 25, (4 + k, "c"), (5 + k, "c")) for k in range(2)) + tuple(Rule("H", ((4, "c"), (5 + k, "c"))) for k in range(2))
    b = solve(a, (*HV, *chain, dim("DIST", 15, 3, 4), dim("DIST", 30, 0, 4)))
    assert b == a[:4] + tuple(("C", (15.0 + 25 * k, 30.0), 2.0) for k in range(3))


def test_status():
    a = rect(0, 0, 40, 30) + (("C", (9.0, 9.0), 2.0),)
    rules = auto(a, range(5))
    assert status(a, ()) == (set(), False)
    assert status(a, rules) == (set(), False)
    rules += (dim("DIST", 40, 0),)
    assert status(a, rules)[0] == {0}
    rules += (dim("DIST", 30, 1),)
    assert status(a, rules) == ({0, 1, 2, 3}, False)
    rules += (dim("DIA", 4, 4), dim("DIST", 9, 3, 4), dim("DIST", 9, 0, 4))
    assert status(a, rules) == ({0, 1, 2, 3, 4}, True)
    assert status(a, [Rule("FIX", ((i, ""),)) for i in range(5)])[1]
    assert status((), ()) == (set(), False)


def test_auto():
    kinds = lambda rs: sorted(r.kind for r in rs)  # noqa: E731
    a = rounded(10, 10, 60, 40, 5)
    assert kinds(auto(a, range(8))) == ["H", "H"] + ["TAN"] * 8 + ["V", "V"]
    b = rect(0, 0, 40, 30)
    got = auto(b, range(4))
    assert kinds(got) == ["COIN", "H", "H", "V", "V"] and Rule("COIN", ((0, "s"), ORIGIN)) in got
    c = b + (("L", (20, 0), (25, 12)), ("C", (25.0, 12.0), 3.0), ("C", (25.0, 12.0), 5.0))
    assert auto(c, [4], [("MID", (20, 0))])[0] == Rule("MID", ((4, "s"), (0, "")))
    assert auto(c, [4])[0] == Rule("COIN", ((4, "s"), (0, "")))
    assert Rule("CONC", ((5, ""), (6, ""))) in auto(c, [6])
    d = tuple(sk.transform(x, *(lambda m: (m, (3, 4)))(((0.8, -0.6), (0.6, 0.8)))) for x in b)
    assert kinds(auto(d, range(4))) == ["PERP"] * 3             # cái thứ 4 là thừa
    e = (("C", (0.0, 0.0), 5.0), ("L", (5, 0), (5, 9)))          # đầu đường nằm trên đường tròn và tiếp tuyến
    rules = auto(e, [1])
    assert kinds(rules) == ["COIN", "TAN", "V"]
    f = solve(e, (*rules, dim("DIA", 16, 0), Rule("COIN", ((0, "c"), ORIGIN))))
    assert f[1][1] == pytest.approx((8, 0), abs=1e-7)
    assert all(status(x, auto(x, range(len(x)))) for x in (a, b, c, d, e))


def test_relations_for():
    a = rect(0, 0, 40, 30) + (("C", (9.0, 9.0), 2.0), ("C", (20.0, 9.0), 2.0))
    f = lambda *r: relations_for(a, r)  # noqa: E731
    assert f((0, "")) == ["H", "V", "FIX"]
    assert f((0, ""), (1, ""))[:6] == ["H", "V", "PAR", "PERP", "COLL", "EQ"]
    assert "EQ" not in f((0, ""), U) and "PAR" in f((0, ""), U)
    assert f((4, ""), (5, "")) == ["TAN", "CONC", "EQ", "FIX"]
    assert f((4, ""), (0, "")) == ["TAN"]
    assert f((4, "c"), (0, "")) == ["COIN", "MID"] and f((4, "c"), U) == ["COIN"]
    assert f((4, "c"), (5, "c"), (0, "")) == ["SYM"] == f((4, ""), (5, ""), V)
    assert "SYM" in f((1, ""), (3, ""), V)
    assert f(ORIGIN, (4, "c")) == ["H", "V", "COIN"]
    assert f() == [] == f(U) == f((99, ""))


def test_make_dim():
    a = rect(0, 0, 40, 30) + (("C", (9.0, 8.0), 2.0), ("A", (60.0, 0.0), 5.0, 0.0, 2.0), ("L", (0, 50), (30, 90)))
    m = lambda cur, *r: (lambda d: d and (d.kind, d.value))(make_dim(a, r, cur))  # noqa: E731
    assert m((5, -9), (0, "")) == ("DIST", 40)
    assert m((5, -9), (4, "")) == ("DIA", 4) and m((5, -9), (5, "")) == ("RAD", 5)
    assert m((5, 5), (4, "c"), (3, "")) == ("DIST", 9) and m((5, 5), (4, ""), (3, "")) == ("DIST", 9)
    assert m((5, 5), (1, ""), (3, "")) == ("DIST", 40)
    assert m((10, 100), (6, "")) == ("DX", 30) and m((-10, 70), (6, "")) == ("DY", 40) and m((10, 70), (6, "")) == ("DIST", 50)
    assert m((4, 20), ORIGIN, (4, "c")) == ("DX", 9) and m((20, 4), ORIGIN, (4, "c")) == ("DY", 8)
    assert m((5, 5), U, (4, "c")) == ("DIST", 8)
    assert m((5, 5), ORIGIN, (0, "s")) is None                 # trùng nhau thì không có gì để đo
    assert m((5, 5), U, V) is None and m((1, 1), (0, ""), (1, ""), (2, "")) is None


def _finite(lay):
    nums = [*lay.text, lay.angle, *(v for p, q in lay.lines for v in (*p, *q)), *(v for t, d in lay.arrows for v in (*t, *d)),
            *(v for arc in lay.arcs for v in (*arc[1], *arc[2:]))]
    assert all(math.isfinite(v) for v in nums) and -90 < lay.angle <= 90.001 and lay.label
    assert all(math.hypot(*d) == pytest.approx(1) for _, d in lay.arrows) and all(arc[4] > 0 for arc in lay.arcs)


def test_layout():
    a = rect(0, 0, 40, 30) + (("C", (9.0, 8.0), 2.0), ("A", (60.0, 0.0), 5.0, 0.0, 2.0))
    lay = layout(a, Rule("DIST", ((0, ""),), 40.0, (20, -10)), 0.1)
    assert lay.label == "40" and lay.text == (20, -10) and lay.angle == 0
    assert sorted(t for t, _ in lay.arrows) == [(0, -10), (40, -10)]
    assert {d[0] for _, d in lay.arrows} == {-1.0, 1.0} and len(lay.lines) == 3
    for (tip, way) in lay.arrows:                             # đủ chỗ: mũi tên chỉ ra 2 đầu
        assert (tip[0] - 20) * way[0] > 0
    lay = layout(a, Rule("DIST", ((0, ""),), 40.0, (20, -10)), 2.0)          # thu nhỏ: mũi tên lật vào trong
    assert all((t[0] - 20) * d[0] < 0 for t, d in lay.arrows)
    assert layout(a, Rule("DIST", ((1, ""),), 30.0, (50, 15)), 0.1).angle == pytest.approx(90)
    lay = layout(a, Rule("DIA", ((4, ""),), 4.0, (20, 8)), 0.05)
    assert lay.label == "Ø4" and sorted(t[0] for t, _ in lay.arrows) == pytest.approx([7, 11])
    assert layout(a, Rule("RAD", ((5, ""),), 5.0, (60, -20), True), 0.05).label == "(R5)"
    lay = layout(a, Rule("RAD", ((5, ""),), 5.0, (58, -4)), 0.05)       # chữ ở phía bên kia tâm: đường dẫn xuyên qua tâm tới cung
    assert not lay.arcs and sk.dist(lay.arrows[0][0], (60, 0)) == pytest.approx(5) and lay.arrows[0][0][1] > 0
    lay = layout(a, Rule("ANG", ((0, ""), (3, "r")), 90.0, (20, 20)), 0.1)
    assert lay.label == "90°" and lay.arcs[0][2] == pytest.approx(math.hypot(20, 20)) and lay.arcs[0][4] == pytest.approx(H)
    rng = random.Random(3)
    refs = [(0, ""), (1, ""), (2, "s"), (4, ""), (4, "c"), (5, ""), (5, "e"), (3, ""), ORIGIN, U, V]
    n = 0
    for _ in range(600):
        d = make_dim(a, rng.sample(refs, rng.choice((1, 2))), (rng.uniform(-40, 90), rng.uniform(-40, 60)))
        if d:
            n += 1
            assert measure(a, d) == d.value
            _finite(layout(a, d, rng.choice((0.02, 0.1, 1.0))))
            _finite(layout(a, Rule(d.kind, d.at, d.value), 0.1))
    assert n > 300


def test_carry():
    a = rect(0, 0, 40, 30) + (("C", (9.0, 8.0), 2.0), ("C", (20.0, 8.0), 2.0))
    rules = (*HV, dim("DIST", 40, 0), dim("DIA", 4, 5), dim("DX", 11, (4, "c"), (5, "c")), dim("DX", 9, ORIGIN, (4, "c")))
    assert carry(a, a + (("L", (1, 1), (2, 2)),), rules) == rules
    assert carry(a, (a[5], *a[:5]), rules) == tuple(Rule(r.kind, tuple(((i + 1) % 6 if i >= 0 else i, p) for i, p in r.at), r.value) for r in rules)
    got = carry(a, a[:4] + a[5:], rules)                       # xoá lỗ số 4
    assert got == (*HV, dim("DIST", 40, 0), dim("DIA", 4, 4))
    moved = solve(a, (*HV, dim("DIST", 60, 0)))
    assert carry(a, moved, rules) == rules
    # trim cạnh dưới thành 2 khúc: vẫn ngang, kích thước dài 40 thành đo giữa 2 đầu cũ
    b = (("L", (0, 0), (10, 0)), ("L", (25, 0), (40, 0)), *a[1:])
    got = carry(a, b, rules)
    assert Rule("H", ((0, ""),)) in got and Rule("H", ((1, ""),)) in got and dim("DIST", 40, (0, "s"), (1, "e")) in got
    assert Rule("V", ((2, ""),)) in got and dim("DIA", 4, 6) in got
    # trim cụt 1 đầu (số nét không đổi): kích thước dài cũ không còn đúng
    c = (("L", (0, 0), (25, 0)), *a[1:])
    got = carry(a, c, (*HV, dim("DIST", 40, 0)))
    assert got[:4] == HV and all(measure(c, r) == r.value for r in got[4:])


def test_carry_khi_bo_goc_giu_goc_ao():
    from jig2d3d.core.sketch_edit import fillet_corner
    a = rect(0, 0, 40, 30)
    rules = (*HV, Rule("COIN", ((0, "s"), ORIGIN)), dim("DIST", 40, 0), dim("DIST", 30, 1))
    b = a
    for p in ((0, 0), (40, 0), (40, 30), (0, 30)):
        c = fillet_corner(b, p, 5)
        rules = carry(b, c, rules)
        new = [i for i, x in enumerate(c) if x[0] == "A" and x not in b]
        rules = (*rules, *auto(c, new), dim("RAD", 5, new[0]))
        b = c
    assert status(b, rules)[1]                                 # vẫn xác định đủ như trước khi bo
    k = next(i for i, r in enumerate(rules) if r.kind == "DIST" and r.value == 40)
    big = solve(b, (*rules[:k], Rule("DIST", rules[k].at, 100.0), *rules[k + 1:]))
    lo, hi = sk.bbox(big)
    assert (*lo, *hi) == pytest.approx((0, 0, 100, 30), abs=1e-8) and closed(big)


def test_ghi_doc():
    rules = (dim("DIST", 40, 0), Rule("COIN", ((0, "s"), ORIGIN)), Rule("ANG", ((0, "r"), U), 30.0, (1.5, 2.0), True))
    assert sr.from_plain(json.loads(json.dumps(sr.to_plain(rules)))) == rules
    for bad in ([{"kind": "XX", "at": [[0, ""]]}], [{"kind": "H", "at": [["a", ""]]}], [{"kind": "H"}], [3], 5,
                [{"kind": "DIST", "at": [[0, ""]], "value": "1"}], [{"kind": "H", "at": [[-2, ""]]}]):
        with pytest.raises(SketchError):
            sr.from_plain(bad)


@pytest.mark.parametrize("seed", range(40))
def test_ngau_nhien_ban_ve_jig(seed):
    """Viền bậc thang bo góc + lỗ + ô cắt; đặt lần lượt kích thước ngẫu nhiên: luôn thoả, luôn kín, phần khác đứng yên."""
    rng = random.Random(seed)
    w, h = rng.uniform(80, 200), rng.uniform(60, 120)
    a = rounded(0, 0, w, h, rng.uniform(2, 6)) + rect(20, 20, 20 + rng.uniform(5, 20), 40)
    holes = range(12, 18)
    a += tuple(("C", (rng.uniform(10, 70), rng.uniform(10, 50)), rng.uniform(1, 3)) for _ in holes)
    rules = ()
    if seed % 2:
        rules = auto(a, range(len(a)))
    for _ in range(8):
        i, j = rng.sample(holes, 2)
        refs, cur = rng.choice([([(i, "")], (0, 0)), ([(i, "c"), (6, "")], (0, 0)), ([(i, "c"), (0, "")], (0, 0)), ([(8, "")], (0, 0)),
                                ([(i, "c"), (j, "c")], (1000, 30)), ([(1, "")], (0, 0)), ([(6, ""), (2, "")], (50, 0)),
                                ([(11, ""), (6, "")], (0, 0))]), None
        refs, cur = refs
        d = make_dim(a, refs, cur)
        if d is None or sr.redundant(a, rules, d):
            continue
        d = Rule(d.kind, d.at, round(d.value * rng.uniform(0.9, 1.3), 2))
        b = solve(a, (*rules, d))
        rules = (*rules, d)
        g = sr._geo(b)
        assert all(sr._satisfied(g, r, 1e-8) for r in rules)
        assert measure(b, d) == d.value
        assert len(sk.loops(b, 1e-6)[0]) == 8 and not sk.loops(b, 1e-6)[1]
        for x, y in zip(a, b):
            if x[0] == "A":
                assert y[4] == pytest.approx(H, abs=1e-8)
        assert solve(b, rules) == b
        a = b


@pytest.mark.parametrize("seed", range(20))
def test_ngau_nhien_keo(seed):
    rng = random.Random(100 + seed)
    a = rounded(0, 0, 60, 40, 4) + (("C", (20.0, 20.0), 3.0),)
    rules = auto(a, range(9)) + tuple(rng.sample([dim("RAD", 4, 1), dim("DIST", 20, 6, 8), dim("DIST", 60, 6, 2), dim("DIA", 6, 8),
                                                  dim("RAD", 4, 5)], 3))
    for _ in range(12):
        i = rng.randrange(9)
        part = rng.choice("se") if a[i][0] == "L" else rng.choice(["c", ""])
        a = solve(a, rules, ((i, part), (rng.uniform(-10, 80), rng.uniform(-10, 60))))
        g = sr._geo(a)
        assert all(sr._satisfied(g, r, 1e-7) for r in rules)
        assert not sk.loops(a, 1e-6)[1]


def test_toc_do():
    big = rounded(0, 0, 300, 200, 5)
    for i in range(10):
        for j in range(12):
            big += rounded(10 + 28 * i, 8 + 15 * j, 30 + 28 * i, 20 + 15 * j, 2)
    big += tuple(("C", (5 + k * 3.0, 195.0), 1.0) for k in range(40))
    assert len(big) > 1000

    def ms(f):
        best = 1e9
        for _ in range(5):
            sr._geo.cache_clear()
            sr._status.cache_clear()
            t = time.perf_counter()
            f()
            best = min(best, (time.perf_counter() - t) * 1000)
        return best

    hole = len(big) - 1
    assert ms(lambda: solve(big, [dim("DX", 130, ORIGIN, (hole, "c"))])) < 100
    assert ms(lambda: solve(big, [dim("DIST", 310, 6, 2)])) < 100
    some = big[:60]
    rules = auto(some, range(60))
    assert ms(lambda: solve(some, rules, ((2, "s"), (290, 9)))) < 45          # đo thật < 5 ms; nới cho máy đang bận
    assert ms(lambda: status(some, rules)) < 60
