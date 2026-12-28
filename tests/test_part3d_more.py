"""Các bước dựng khối thêm của Thiết kế 3D: kiểu đùn, lỗ, lặp, đối xứng, vỏ mỏng, mặt tham chiếu, vạch lùi, đổi thứ tự, file. Thể tích so với
công thức tính tay; đổi kích thước khối gốc thì các bước sau vẫn phải bám đúng."""
import math
from dataclasses import replace

import numpy as np
import pytest

from jig2d3d.core import part3d as p3
from jig2d3d.core import part3d_hole as ph
from jig2d3d.core import sketch_geo as sk

PI = math.pi
TOP = p3.Plane(p3.BASE["TOP"])


def rect(x0, y0, x1, y1):
    return tuple((c, False) for c in sk.rectangle((x0, y0), (x1, y1)))


def circle(x, y, r):
    return ((("C", (float(x), float(y)), float(r)), False),)


def sketch(i, curves, plane=TOP):
    return p3.Sketch(i, "S" + i, plane, tuple(curves))


def feat(i, kind, **k):
    return p3.Feature(i, "F" + i, kind, **k)


def plate(t=10.0, w=100, h=60):
    return (sketch("1", rect(0, 0, w, h)), feat("2", p3.EXTRUDE, sketch="1", depth=t))


def ok(items):
    b = p3.build(items)
    assert not b.errors, b.errors
    return b


def vol(items, want):
    got = ok(items)
    assert got.volume == pytest.approx(want, rel=1e-6)
    return got


def edge(items, *at):
    b = ok(items)
    return p3.edge_ref(next(p for _, p, _ in p3.shape_edges(b.shape) if np.allclose(p[1], at, atol=1e-4)), b)


def face(items, n, d):
    return p3.link_plane(n, d, ok(items).planes)


def face_ref(items, n, d, at):
    return p3.face_ref(n, d, at, ok(items))


# ------------------------------------------------------------------ đùn
def test_extrude_huong_2():
    s = sketch("1", rect(0, 0, 10, 10))
    b = vol((s, feat("2", p3.EXTRUDE, sketch="1", depth=5, end2=p3.BLIND, depth2=3)), 800)
    assert b.box[0][2] == -3 and b.box[1][2] == 5
    assert ok((s, feat("2", p3.EXTRUDE, sketch="1", depth=5, flip=True, end2=p3.BLIND, depth2=3))).box[1][2] == 3


def test_cat_xuyen_2_phia_va_huong_2_xuyen():
    mid = sketch("3", circle(30, 5, 2), p3.Plane(p3.BASE["FRONT"], -30.0))        # mặt vẽ nằm giữa tấm (y = 30)
    vol((*plate(), mid, feat("4", p3.EXTRUDE, cut=True, sketch="3", end=p3.BOTH)), 60000 - 4 * PI * 60)
    vol((*plate(), mid, feat("4", p3.EXTRUDE, cut=True, sketch="3", end=p3.THROUGH, end2=p3.THROUGH)), 60000 - 4 * PI * 60)
    vol((*plate(), mid, feat("4", p3.EXTRUDE, cut=True, sketch="3", depth=7, end2=p3.THROUGH)), 60000 - 4 * PI * 37)


def test_up_to_mat_va_diem():
    step = (*plate(), sketch("3", rect(0, 0, 20, 60), p3.Plane((0, 0, 1), 10.0, ("2", "end"))), feat("4", p3.EXTRUDE, sketch="3", depth=15))
    top = face(step, (0, 0, 1), 25.0)
    assert top.link == ("4", "end")
    boss = (sketch("5", rect(50, 10, 60, 20)), feat("6", p3.EXTRUDE, sketch="5", end=p3.UPTO, upto=top))
    base = 60000 + 20 * 60 * 15
    assert vol((*step, *boss), base + 100 * 15).box[1][2] == 25
    taller = (*step[:3], replace(step[3], depth=30.0))
    vol((*taller, *boss), 60000 + 20 * 60 * 30 + 100 * 30)          # đích cao lên thì cột cao theo
    corner = p3.spot((20, 0, 25), ok(step))
    vol((*taller, boss[0], replace(boss[1], upto=corner)), 60000 + 20 * 60 * 30 + 100 * 30)


def test_up_to_mat_nghieng():
    wedge = (sketch("1", ((("L", (0.0, 0.0), (40.0, 0.0)), False), (("L", (40.0, 0.0), (40.0, 20.0)), False), (("L", (40.0, 20.0), (0.0, 0.0)), False)),
                    p3.Plane(p3.BASE["FRONT"])), feat("2", p3.EXTRUDE, sketch="1", depth=30))           # y từ -30 tới 0
    vol(wedge, 12000)
    n = np.array((-20.0, 0, 40)) / math.hypot(20, 40)
    slope = face(wedge, tuple(n), 0.0)
    assert slope.link
    post = (sketch("3", rect(10, 5, 20, 15)), feat("4", p3.EXTRUDE, sketch="3", end=p3.UPTO, upto=slope))
    vol((*wedge, *post), 12000 + 10 * 10 * 7.5)                      # cao trung bình = 15/2


def test_up_to_bao_loi_ro():
    items = (*plate(), sketch("3", rect(1, 1, 2, 2)))
    f = feat("4", p3.EXTRUDE, sketch="3", end=p3.UPTO)
    assert "Bấm vào mặt phẳng" in p3.build((*items, f)).errors["4"]
    assert "vuông góc" in p3.build((*items, replace(f, upto=p3.Plane((1, 0, 0), 5)))).errors["4"]
    assert "nằm ngay trên" in p3.build((*items, replace(f, upto=TOP))).errors["4"]


# ------------------------------------------------------------------ bám theo sketch
def test_doi_kich_thuoc_sketch_thi_bo_vat_lo_bam_theo():
    base = plate()
    fil = feat("3", p3.FILLET, edges=(edge(base, 100, 60, 5),), size=5)
    one = (*base, fil)
    cha = feat("4", p3.CHAMFER, edges=(edge(one, 47.5, 60, 10),), size=1)      # cạnh trên đã bị góc bo làm ngắn
    big = plate(20.0, 150, 80)
    gone = (25 - 25 * PI / 4) * 20
    vol((*big, fil), 150 * 80 * 20 - gone)
    got = ok((*big, fil, cha))
    # vát chạy tiếp tuyến qua góc bo sang cạnh kia: 2 đoạn thẳng + vành quanh cung R5
    ring = PI / 2 * (5 - 1 / 3) * 0.5
    assert got.volume == pytest.approx(150 * 80 * 20 - gone - 0.5 * (145 + 75) - ring, rel=1e-5)


def test_canh_lo_bam_theo_khi_doi_tam_va_ban_kinh():
    base = plate()
    cut = lambda x, y, r: (sketch("3", circle(x, y, r), p3.Plane((0, 0, 1), 10.0, ("2", "end"))),  # noqa: E731
                           feat("4", p3.EXTRUDE, cut=True, sketch="3", end=p3.THROUGH))
    e = next(p for _, p, _ in p3.shape_edges(ok((*base, *cut(30, 30, 5))).shape) if p[0] == p[2] and p[0][2] == 10)
    c = feat("5", p3.CHAMFER, edges=(p3.edge_ref(e, ok((*base, *cut(30, 30, 5)))),), size=1)
    cone = lambda r: PI * ((r + 1) ** 2 + (r + 1) * r + r * r) / 3 - PI * r * r  # noqa: E731
    vol((*base, *cut(30, 30, 5), c), 60000 - 250 * PI - cone(5))
    vol((*base, *cut(70, 20, 8), c), 60000 - 640 * PI - cone(8))


def test_sketch_tren_mat_ben_bam_theo():
    side = face(plate(), (1, 0, 0), 100.0)
    assert side.link == ("2", "s1")
    pin = (sketch("3", rect(10, 2, 20, 8), side), feat("4", p3.EXTRUDE, sketch="3", depth=5))
    assert ok((*plate(), *pin)).box[1][0] == 105
    assert vol((*plate(10, 150), *pin), 150 * 600 + 300).box[1][0] == 155


# ------------------------------------------------------------------ lỗ
def hole(i, spots=(), plane=None, **k):
    return feat(i, p3.HOLE, plane=plane, spots=tuple(spots), **{"hole": ph.Hole(dia=5.0), "end": p3.THROUGH, **k})


def test_lo_thang_xuyen_va_day_con():
    top = face(plate(), (0, 0, 1), 10.0)
    b = vol((*plate(), hole("3", [(20, 20), (50, 30), (80, 40)], top)), 60000 - 3 * 6.25 * PI * 10)
    assert ("3", "h2") in b.axes
    tip = 6.25 * PI * (2.5 / math.tan(math.radians(59))) / 3
    vol((*plate(), hole("3", [(20, 20)], top, end=p3.BLIND, depth=6.0)), 60000 - 6.25 * PI * 6 - tip)
    vol((*plate(), hole("3", [(20, 20)], top, end=p3.BLIND, depth=6.0, hole=ph.Hole(dia=5.0, tip=False))), 60000 - 6.25 * PI * 6)
    vol((*plate(25.0), hole("3", [(20, 20)], top, end=p3.BLIND, depth=6.0)), 150000 - 6.25 * PI * 6 - tip)      # mặt cao lên: lỗ đi theo


def test_counterbore_countersink_theo_tieu_chuan():
    top = face(plate(), (0, 0, 1), 10.0)
    h = ph.standard(ph.CBORE, "M4")
    assert (h.dia, h.head_dia, h.head_depth) == (4.5, 8.0, 4.4)
    vol((*plate(), hole("3", [(20, 20)], top, hole=h)), 60000 - PI * (16 * 4.4 + 2.25 ** 2 * 5.6))
    h = ph.standard(ph.CSINK, "M3")
    a, r = h.head_dia / 2, h.dia / 2
    vol((*plate(), hole("3", [(20, 20)], top, hole=h)), 60000 - PI * (a - r) * (a * a + a * r + r * r) / 3 - PI * r * r * (10 - (a - r)))
    assert ph.standard(ph.TAP, "M6").dia == 5.0 and ph.standard(ph.CLEAR, "M6", "fine").dia == 6.4
    assert "sâu hơn phần miệng" in p3.build((*plate(3.0), hole("3", [(20, 20)], face(plate(3.0), (0, 0, 1), 3.0), hole=ph.standard(ph.CBORE, "M4")))
                                            ).errors["3"]


def test_moi_co_lo_deu_khoan_duoc_va_so_tang_dan():
    top = face(plate(40.0), (0, 0, 1), 40.0)
    before = {}
    for size in ph.SIZES:
        for kind in (ph.CLEAR, ph.TAP, ph.CBORE, ph.CSINK):
            h = ph.standard(kind, size)
            assert h.dia > before.get(kind, 0)
            before[kind] = h.dia
            ok((*plate(40.0), hole("3", [(50, 30)], top, hole=h)))
        fits = ph.SIZES[size][0]
        assert float(size[1:]) < fits[0] < fits[1] < fits[2] < ph.SIZES[size][2][0]
        assert ph.SIZES[size][1] == pytest.approx(float(size[1:]) - ph.SIZES[size][4], abs=0.06)      # khoan mồi = d − bước ren


def test_lo_theo_tam_duong_tron_cua_sketch():
    dots = sketch("3", circle(20, 20, 1) + circle(80, 40, 3) + circle(80, 40, 1), p3.Plane((0, 0, 1), 10.0, ("2", "end")))
    vol((*plate(), dots, hole("4", sketch="3")), 60000 - 2 * 6.25 * PI * 10)
    under = sketch("3", circle(20, 20, 1))                      # sketch ở đáy: khoan ngược lên
    assert "không chạm" in p3.build((*plate(), under, hole("4", sketch="3"))).errors["4"]
    vol((*plate(), under, hole("4", sketch="3", flip=True)), 60000 - 6.25 * PI * 10)
    assert "không có đường tròn" in p3.build((*plate(), sketch("3", rect(0, 0, 1, 1)), hole("4", sketch="3"))).errors["4"]


def test_lo_tren_mat_ben_va_100_lo():
    side = face(plate(), (0, -1, 0), 0.0)
    f = p3.Frame(side.n, side.d)
    uv = tuple(f.to2d((30, 0, 5))[0])
    vol((*plate(), hole("3", [uv], side)), 60000 - 6.25 * PI * 60)
    grid = [(5 + 10 * i, 3 + 6 * j) for i in range(10) for j in range(10)]
    vol((*plate(), hole("3", grid, face(plate(), (0, 0, 1), 10.0), hole=ph.Hole(dia=3.0))), 60000 - 100 * 2.25 * PI * 10)


# ------------------------------------------------------------------ lặp, đối xứng
def drilled(*at, r=2.0):
    return (*plate(), sketch("3", circle(*at, r), p3.Plane((0, 0, 1), 10.0, ("2", "end"))), feat("4", p3.EXTRUDE, cut=True, sketch="3", end=p3.THROUGH))


def test_linear_pattern_1_va_2_huong():
    base = drilled(10, 10)
    pat = feat("5", p3.LINEAR, seeds=("4",), ways=("X", None), counts=(4, 1), steps=(20.0, 0.0))
    vol((*base, pat), 60000 - 4 * 40 * PI)
    two = replace(pat, ways=("X", "Y"), counts=(4, 3), steps=(20.0, 15.0))
    b = vol((*base, two), 60000 - 12 * 40 * PI)
    assert ("5", "3.2|4|s0") in b.axes
    vol((*base, replace(two, skip=((1, 1), (2, 0)))), 60000 - 10 * 40 * PI)
    along = edge(base, 50, 0, 10)                               # hướng = cạnh dài của tấm
    vol((*base, replace(pat, ways=(along, None))), 60000 - 4 * 40 * PI)
    vol((*drilled(90, 10), replace(pat, backs=(True, False))), 60000 - 4 * 40 * PI)
    assert "không làm khối thay đổi" in p3.build((*base, replace(pat, backs=(True, False)))).errors["5"]
    assert "phải khác nhau" in p3.build((*base, replace(two, ways=("X", "X")))).errors["5"]


def test_lap_ca_bo_va_fillet_cua_cot():
    top = p3.Plane((0, 0, 1), 10.0, ("2", "end"))
    post = (*plate(), sketch("3", rect(5, 5, 15, 15), top), feat("4", p3.EXTRUDE, sketch="3", depth=20))
    fil = feat("5", p3.FILLET, edges=(edge(post, 5, 5, 20),), size=3)
    one = 2000 - (9 - 9 * PI / 4) * 20
    vol((*post, fil), 60000 + one)
    pat = feat("6", p3.LINEAR, seeds=("4", "5"), ways=("X", None), counts=(3, 1), steps=(25.0, 0.0))
    vol((*post, fil, pat), 60000 + 3 * one)
    # đổi chiều cao cột gốc: các bản sao đổi theo
    tall = (*post[:3], replace(post[3], depth=30.0))
    vol((*tall, fil, pat), 60000 + 3 * (3000 - (9 - 9 * PI / 4) * 30))
    # chọn cạnh của bản sao để bo tiếp, sửa bước nhảy thì vẫn tìm thấy
    more = feat("7", p3.CHAMFER, edges=(edge((*post, fil, pat), 65, 10, 30),), size=1)
    vol((*post, fil, replace(pat, steps=(30.0, 0.0)), more), 60000 + 3 * one - 5)


def test_circular_pattern():
    base = drilled(50, 10)
    ring = (sketch("7", circle(50, 30, 6), p3.Plane((0, 0, 1), 10.0, ("2", "end"))), feat("8", p3.EXTRUDE, cut=True, sketch="7", end=p3.THROUGH))
    items = (*base, *ring)
    e = next(p for _, p, _ in p3.shape_edges(ok(items).shape) if p[0] == p[2] and np.allclose(p[0], (56, 30, 10)))
    axis = p3.edge_ref(e, ok(items))
    want = 60000 - 360 * PI
    pat = feat("5", p3.CIRCULAR, seeds=("4",), ways=(axis, None), counts=(6, 1))
    b = vol((*items, pat), want - 6 * 40 * PI)
    assert np.allclose(sorted(round(float(c[0]), 6) for k, (c, _, _) in b.axes.items() if k[0] == "5"),
                       sorted(50 + 20 * math.cos(math.radians(-90 + 60 * i)) for i in range(1, 6)))
    vol((*items, replace(pat, angle=90.0, counts=(3, 1))), want - 3 * 40 * PI)
    vol((*items, replace(pat, angle=30.0, counts=(3, 1), even=False, skip=((1, 0),))), want - 2 * 40 * PI)
    assert "quá 1 vòng" in p3.build((*items, replace(pat, angle=90.0, counts=(5, 1), even=False))).errors["5"]


def test_mirror_buoc_va_ca_khoi():
    base = drilled(10, 10)
    mid = p3.RefPlane("9", "Plane1", p3.Plane(p3.BASE["RIGHT"]), dist=50.0)
    m = feat("5", p3.MIRROR, seeds=("4",), plane=p3.Plane((1, 0, 0), 50.0, ("9", "plane")))
    b = vol((*base, mid, m), 60000 - 80 * PI)
    assert np.allclose(b.axes["5", "1.0|4|s0"][0][:2], (90, 10))
    vol((*base, replace(mid, dist=40.0), m), 60000 - 80 * PI)           # dời mặt đối xứng: lỗ dời theo
    whole = feat("5", p3.MIRROR, plane=p3.Plane(p3.BASE["RIGHT"]))
    b = vol((*base, whole), 2 * (60000 - 40 * PI))
    assert b.box[0][0] == -100 and len(p3.shape_faces(b.shape)) == 8    # 2 nửa liền thành 1 khối: 6 mặt + 2 lỗ
    side = face(base, (1, 0, 0), 100.0)
    assert ok((*plate(10, 120), *base[2:], replace(whole, plane=side))).box[1][0] == 240


def test_lap_lai_lo_va_lap_cua_lap():
    top = face(plate(), (0, 0, 1), 10.0)
    h = hole("3", [(10, 10)], top, hole=ph.standard(ph.CBORE, "M4"))
    one = PI * (16 * 4.4 + 2.25 ** 2 * 5.6)
    a = feat("4", p3.LINEAR, seeds=("3",), ways=("X", None), counts=(3, 1), steps=(20.0, 0.0))
    c = feat("5", p3.LINEAR, seeds=("3", "4"), ways=("Y", None), counts=(2, 1), steps=(30.0, 0.0))
    vol((*plate(), h, a, c), 60000 - 6 * one)
    sh = feat("4", p3.SHELL, faces=(face_ref(plate(), (0, 0, 1), 10.0, (1, 1, 10)),), size=2.0)
    assert "Shell" in p3.build((*plate(), sh, replace(a, id="5", seeds=("4",)))).errors["5"]
    assert "không còn" in p3.build((*plate(), replace(a, seeds=("3",)))).errors["4"]


def test_xem_truoc_khop_voi_khoi_that():
    items = drilled(10, 10)
    pat = feat("5", p3.LINEAR, seeds=("4",), ways=("X", None), counts=(4, 1), steps=(20.0, 0.0), skip=((2, 0),))
    got = p3.ghosts(items, pat)
    assert len(got) == 2 and all(cut for _, cut in got)
    assert sorted(round(float(v.verts[:, 0].mean())) for v, _ in got) == [30, 70]
    assert np.allclose(p3.seed_center(items, pat)[:2], (10, 10), atol=1e-6)


# ------------------------------------------------------------------ mặt tham chiếu
def test_refplane_3_kieu():
    base = plate()
    top = face(base, (0, 0, 1), 10.0)
    r = p3.RefPlane("9", "P", top, dist=15.0)
    b = ok((*base, r))
    assert b.refs["9"].d == 25 and p3.plane_of(b, "9") == p3.Plane((0, 0, 1), 25.0, ("9", "plane"))
    assert ok((*plate(20.0), replace(r, flip=True))).refs["9"].d == 5
    on = sketch("3", rect(0, 0, 10, 10), p3.plane_of(b, "9"))
    assert ok((*plate(20.0), r, on, feat("4", p3.EXTRUDE, sketch="3", depth=1))).box[1][2] == 36      # sketch trên mặt tham chiếu dời theo
    mid = p3.RefPlane("9", "P", top, "mid", other=p3.Plane((0, 0, -1), 0.0, ("2", "start")))
    f = ok((*plate(30.0), mid)).refs["9"]
    assert abs(f.n[2]) == 1 and f.d * f.n[2] == pytest.approx(15)
    lean = p3.RefPlane("9", "P", top, "angle", angle=30.0, edge=edge(base, 50, 0, 10))
    f = ok((*plate(20.0), lean)).refs["9"]
    assert f.n[2] == pytest.approx(math.cos(PI / 6)) and f.n @ (0, 0, 20) == pytest.approx(f.d) and f.n @ (100, 0, 20) == pytest.approx(f.d)
    assert "song song" in p3.build((*base, replace(lean, edge="Z"))).errors["9"]
    assert "không còn" in p3.build((base[0], replace(r, base=top))).errors["9"]
    assert p3.plane_of(b, "FRONT") == p3.Plane((0.0, -1.0, 0.0))


# ------------------------------------------------------------------ vỏ mỏng, vát
def test_shell():
    f = feat("3", p3.SHELL, size=2.0, faces=(face_ref(plate(), (0, 0, 1), 10.0, (50, 30, 10)),))
    vol((*plate(), f), 60000 - 96 * 56 * 8)
    vol((*plate(20.0, 120), f), 120 * 60 * 20 - 116 * 56 * 18)
    two = replace(f, faces=(*f.faces, face_ref(plate(), (1, 0, 0), 100.0, (100, 30, 5))))
    vol((*plate(), two), 60000 - 98 * 56 * 8)
    vol((*plate(), replace(f, flip=True)), 104 * 64 * 12 - 60000)
    assert "Shell" not in p3.build((*plate(), replace(f, size=40.0))).errors["3"] and p3.build((*plate(), replace(f, size=40.0))).volume == pytest.approx(60000)
    assert "Bấm vào mặt" in p3.build((*plate(), replace(f, faces=()))).errors["3"]


def test_shell_khoi_co_bo_goc_va_lo():
    base = plate(20.0)
    fil = feat("3", p3.FILLET, size=6, edges=tuple(edge(base, x, y, 10) for x in (0, 100) for y in (0, 60)))
    f = feat("4", p3.SHELL, size=2.0, faces=(face_ref((*base, fil), (0, 0, 1), 20.0, (50, 30, 20)),))
    out = 6000 - (4 - PI) * 36
    vol((*base, fil, f), out * 20 - (96 * 56 - (4 - PI) * 16) * 18)


def test_chamfer_2_khoang_cach():
    e = edge(plate(), 50, 0, 10)
    f = feat("3", p3.CHAMFER, edges=(e,), size=2.0, two=True, size2=5.0)
    a, b = (vol((*plate(), replace(f, flip=x)), 60000 - 5 * 100) for x in (False, True))
    low = lambda s: min(p[1][2] for _, p, _ in p3.shape_edges(s.shape) if abs(p[1][1]) < 1e-6 and p[1][2] > 1 and abs(p[1][0] - 50) < 1)  # noqa: E731
    assert sorted((low(a), low(b))) == [5, 8]


def test_draft():
    base = plate(20.0)
    side = face_ref(base, (1, 0, 0), 100.0, (100, 30, 10))
    f = feat("3", p3.DRAFT, faces=(side,), plane=p3.Plane((0, 0, -1), 0.0, ("2", "start")), slope=5.0)
    wedge = 20 * 20 * math.tan(math.radians(5)) / 2 * 60
    got = {round(ok((*base, replace(f, flip=x))).volume - 120000, 3) for x in (False, True)}
    assert got == {round(-wedge, 3), round(wedge, 3)}
    assert "đứng" in p3.build((*base, replace(f, faces=(face_ref(base, (0, 0, 1), 20.0, (1, 1, 20)),)))).errors["3"]


def test_chuoi_canh_tiep_tuyen():
    base = plate()
    fil = feat("3", p3.FILLET, size=5, edges=tuple(edge(base, x, y, 5) for x in (0, 100) for y in (0, 60)))
    v = ok((*base, fil)).view
    top = next(k for k, (_, e) in enumerate(v.edges) if np.allclose(e[1], (50, 0, 10)))
    ring = v.chain(top)
    assert len(ring) == 8 and all(e[1][2] == 10 for e in (v.edges[k][1] for k in ring))
    w = ok(base).view
    assert w.chain(0) == [0]                                    # góc vuông thì chỉ 1 cạnh


# ------------------------------------------------------------------ bước nào tạo ra mặt
def test_maker():
    items = (*drilled(20, 20, r=5.0), feat("5", p3.LINEAR, seeds=("4",), ways=("X", None), counts=(2, 1), steps=(40.0, 0.0)),
             feat("6", p3.FILLET, edges=(edge(plate(), 0, 0, 5),), size=5))
    assert p3.maker(items, (50, 30, 10), (0, 0, 1)) == "2"
    assert p3.maker(items, (100, 30, 5), (1, 0, 0)) == "2"
    assert p3.maker(items, (25, 20, 5)) == "4"
    assert p3.maker(items, (65, 20, 5)) == "5"
    q = 5 - 5 / math.sqrt(2)
    assert p3.maker(items, (q, q, 5)) == "6"
    assert p3.maker(items, (50, 30, 50)) is None and p3.maker((), (0, 0, 0)) is None


# ------------------------------------------------------------------ thứ tự, vạch lùi, file
def part_of(items):
    p = p3.Part()
    for x in items:
        p.put(x)
    return p


def test_doi_thu_tu():
    p = part_of((*drilled(20, 20), feat("5", p3.FILLET, edges=(edge(plate(), 0, 0, 5),), size=5)))
    ids = lambda: [x.id for x in p.items]  # noqa: E731
    assert not p.can_move("5", 1) and not p.can_move("4", 0)    # không đứng trước khối mà nó dùng
    assert not p.can_move("5", 5) and not p.can_move("1", 2)
    want = p.body().volume
    p.move("5", 2)
    assert ids() == ["1", "2", "5", "3", "4"] and p.body().volume == pytest.approx(want) and not p.body().errors
    p.move("4", 2)                                              # sketch riêng đi theo bước
    assert ids() == ["1", "2", "3", "4", "5"]
    assert p.undo() and ids() == ["1", "2", "5", "3", "4"]


def test_vach_lui(tmp_path):
    p = part_of(drilled(20, 20))
    p.roll = 2
    assert [x.id for x in p.active()] == ["1", "2"] and p.body().volume == pytest.approx(60000)
    p.put(feat("5", p3.FILLET, edges=(edge(plate(), 0, 0, 5),), size=5))
    assert [x.id for x in p.items] == ["1", "2", "5", "3", "4"] and p.roll == 3
    f = str(tmp_path / "a.jpart")
    p.save(f)
    q = p3.Part.load(f)
    assert q.roll == 3 and q.items == p.items
    assert p.undo() and p.roll == 2 and p.redo() and p.roll == 3
    p.remove("3")
    assert p.roll is None and [x.id for x in p.items] == ["1", "2", "5"]


def test_ghi_doc_moi_loai_buoc(tmp_path):
    base = plate()
    top = face(base, (0, 0, 1), 10.0)
    items = (*base, p3.RefPlane("3", "P", top, "angle", edge=edge(base, 50, 0, 10)), hole("4", [(20, 20)], top, hole=ph.standard(ph.CBORE, "M4")),
             feat("5", p3.LINEAR, seeds=("4",), ways=("X", edge(base, 100, 30, 10)), counts=(2, 2), steps=(20.0, 10.0), skip=((1, 1),)),
             feat("6", p3.SHELL, faces=(face_ref(base, (0, 0, -1), 0.0, (50, 30, 0)),), size=1.0),
             feat("7", p3.EXTRUDE, sketch="1", end=p3.UPTO, upto=p3.spot((0, 0, 10), ok(base))))
    p = part_of(items)
    p.save(str(tmp_path / "a.jpart"))
    assert p3.Part.load(str(tmp_path / "a.jpart")).items == p.items == items


def test_ghi_doc_kich_thuoc_cua_sketch(tmp_path):
    from jig2d3d.core.sketch_rules import Rule
    rules = (Rule("DIST", ((0, ""),), 100.0, (50.0, -8.0)), Rule("H", ((0, ""),)))
    p = part_of((replace(plate()[0], rules=rules), plate()[1]))
    p.save(str(tmp_path / "a.jpart"))
    assert p3.Part.load(str(tmp_path / "a.jpart")).items == p.items


def test_mo_file_cu(tmp_path):
    """File jpart 1 (chưa ghi tên lớp, chưa có các trường mới)."""
    f = tmp_path / "cu.jpart"
    f.write_text("""{"jpart": 1, "items": [
      {"type": "sketch", "id": "1", "name": "Sketch1", "plane": {"n": [0, 0, 1], "d": 0.0, "link": []}, "visible": true, "rules": [],
       "curves": [[["L", [0, 0], [10, 0]], false], [["L", [10, 0], [10, 10]], false], [["L", [10, 10], [0, 10]], false], [["L", [0, 10], [0, 0]], false]]},
      {"type": "feature", "id": "2", "name": "Extrude1", "kind": "extrude", "cut": false, "sketch": "1", "picks": [], "end": "blind", "depth": 5.0,
       "flip": false, "axis": null, "angle": 360.0, "edges": [], "size": 1.0, "slope": 45.0, "off": false},
      {"type": "feature", "id": "3", "name": "Fillet1", "kind": "fillet", "cut": false, "sketch": "", "picks": [], "end": "blind", "depth": 10.0,
       "flip": false, "axis": null, "angle": 360.0, "size": 2.0, "slope": 45.0, "off": false,
       "edges": [{"pts": [[0, 0, 0], [0, 0, 2.5], [0, 0, 5]], "links": [[["2", "start", 0.0]], [["2", "end", 5.0]]]}]}]}""", encoding="utf-8")
    p = p3.Part.load(str(f))
    assert p.body().volume == pytest.approx(500 - (4 - PI) * 5) and not p.body().errors
    p.set((p.items[0], replace(p.items[1], depth=8.0), p.items[2]))
    assert p.body().volume == pytest.approx(800 - (4 - PI) * 8)


def test_moi_loi_deu_co_ban_dich():
    """Mọi câu SketchError trong lõi dựng khối phải có bản dịch 中文."""
    import ast
    import inspect

    from jig2d3d import i18n
    from jig2d3d.core import part3d_geom, part3d_ops, part3d_profile
    said = set()
    for m in (p3, part3d_ops, part3d_geom, part3d_profile, ph):
        for n in ast.walk(ast.parse(inspect.getsource(m))):
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "SketchError":
                said |= {c.value for a in n.args for c in ast.walk(a) if isinstance(c, ast.Constant) and isinstance(c.value, str) and " " in c.value}
    assert len(said) > 40
    skip = {"Biên dạng chưa kín hoặc chia nhánh ở (", ", "}
    assert not [s for s in said - skip if s not in i18n.ZH]
