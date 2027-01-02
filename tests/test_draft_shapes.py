"""Nét DXF ↔ nét tính toán, đường gấp khúc để vẽ / chọn của Thiết kế 2D."""
import logging
import math

import ezdxf.bbox
import numpy as np
import pytest
from ezdxf.entities import factory
from ezdxf.math import Matrix44, Vec3
from ezdxf.path import make_path
from ezdxf.xclip import XClip

from jig2d3d.core import sketch_geo as sk
from jig2d3d.core.draft import shapes as sh
from jig2d3d.core.draft.document import Draft

LAT = (0, 0, -1)
GOC = [(0, 0, 0, 0, 0.5), (10, 0, 0, 0, 0), (10, 5, 0, 0, -0.3), (2, 8, 0, 0, 0)]


@pytest.fixture
def d():
    return Draft.new()


def them(d, kind, attribs, **data):
    with d.step("Vẽ"):
        return d.add(kind, attribs, **data)


def chen(d, ve):
    """Nét tạo bằng hàm add_… của ezdxf, đưa vào bản vẽ. ve(block) -> nét"""
    tam = d.doc.blocks.new_anonymous_block()
    e = ve(tam)
    tam.unlink_entity(e)
    with d.step("Vẽ"):
        return d.insert(e)


def poly2d(d, pts, close=False, **attribs):
    """POLYLINE đời cũ; pts: (x, y, rộng đầu, rộng cuối, bulge)"""
    def ve(b):
        e = b.add_polyline2d(pts, format="xyseb", dxfattribs=attribs)
        e.close(close)
        return e
    return chen(d, ve)


def so(cur):
    return [v for x in cur[1:] for v in (np.ravel(x) if isinstance(x, tuple) else [x])]


def lech(cur, e):
    """Khoảng cách lớn nhất từ các điểm trên đường ezdxf dựng tới nét tính toán."""
    path = make_path(e)
    return max(sk.nearest(cur, (p.x, p.y))[0] for p in path.control_vertices() if _tren_duong(path, p))


def _tren_duong(path, p):
    return any(p.isclose(c.end) for c in path.commands()) or p.isclose(path.start)


def hop(lines):
    pts = np.concatenate(lines)
    return np.array([pts.min(axis=0), pts.max(axis=0)])


def hop_ezdxf(e):
    b = ezdxf.bbox.extents([e])
    return np.array([b.extmin.vec2, b.extmax.vec2])


# ---------------------------------------------------------------- đọc / ghi nét

@pytest.mark.parametrize("ext", [(0, 0, 1), LAT])
@pytest.mark.parametrize("ten", ["line", "circle", "arc", "arc_tron", "lw_ho", "lw_kin", "poly_ho", "poly_kin"])
def test_khu_hoi(d, ten, ext):
    e = {
        "line": lambda: them(d, "LINE", {"start": (1, 2, 5), "end": (30.1, -4, 5), "extrusion": ext}),
        "circle": lambda: them(d, "CIRCLE", {"center": (3, 4, 5), "radius": 2.5, "extrusion": ext}),
        "arc": lambda: them(d, "ARC", {"center": (3, 4, 5), "radius": 2.5, "start_angle": 350, "end_angle": 20.3, "extrusion": ext}),
        "arc_tron": lambda: them(d, "ARC", {"center": (3, 4, 5), "radius": 2, "start_angle": 10.1, "end_angle": 370.1,
                                            "extrusion": ext}),
        "lw_ho": lambda: them(d, "LWPOLYLINE", {"elevation": 5, "extrusion": ext}, points=GOC),
        "lw_kin": lambda: them(d, "LWPOLYLINE", {"elevation": 5, "extrusion": ext}, points=GOC, closed=True),
        "poly_ho": lambda: poly2d(d, GOC, extrusion=ext, elevation=(0, 0, 5)),
        "poly_kin": lambda: poly2d(d, GOC, True, extrusion=ext, elevation=(0, 0, 5)),
    }[ten]()
    cur, before = sh.curve_of(e), [(p.x, p.y, p.z) for p in make_path(e).flattening(0.1)]
    assert sh.write_curve(e, cur)
    again = sh.curve_of(e)
    assert again[0] == cur[0] and sk.is_closed(again) == sk.is_closed(cur)
    assert so(again) == pytest.approx(so(cur), abs=1e-9)
    after = [(p.x, p.y, p.z) for p in make_path(e).flattening(0.1)]      # kể cả cao độ
    assert np.array(after) == pytest.approx(np.array(before), abs=1e-9)


def test_loai_net(d):
    assert sh.curve_of(them(d, "LINE", {"start": (0, 0), "end": (1, 2)})) == ("L", (0, 0), (1, 2))
    assert sh.curve_of(them(d, "CIRCLE", {"center": (1, 2), "radius": 3})) == ("C", (1, 2), 3)
    a = sh.curve_of(them(d, "ARC", {"center": (1, 2), "radius": 3, "start_angle": 270, "end_angle": 90}))
    assert a[0] == "A" and a[3:] == pytest.approx((1.5 * math.pi, math.pi))
    w = sh.curve_of(them(d, "LWPOLYLINE", {}, points=[(0, 0, 0, 0, 1), (4, 0)], closed=True))
    assert w == ("W", ((0, 0, 1), (4, 0, 0)), True)


@pytest.mark.parametrize("ten", ["arc", "lw", "poly"])
def test_net_lat(d, ten):
    """Nét bị MIRROR trong CAD đời cũ: đọc đúng chỗ, sửa xong không nhảy sang bên kia."""
    e = {
        "arc": lambda: them(d, "ARC", {"center": (3, 4, 2), "radius": 2.5, "start_angle": 20, "end_angle": 130, "extrusion": LAT}),
        "lw": lambda: them(d, "LWPOLYLINE", {"extrusion": LAT, "elevation": 2}, points=GOC, closed=True),
        "poly": lambda: poly2d(d, GOC, True, extrusion=LAT, elevation=(0, 0, 2)),
    }[ten]()
    cur = sh.curve_of(e)
    assert sk.bbox([cur])[1][0] < 1e-9                   # nằm bên trái trục Y
    assert lech(cur, e) < 1e-6
    moved = sk.move(cur, (100, 7))
    with d.step("Sửa"):
        d.change(e)
        assert sh.write_curve(e, moved)
    assert lech(moved, e) < 1e-6
    assert tuple(e.dxf.extrusion) == LAT
    assert make_path(e).start.z == pytest.approx(-2)
    d.undo()
    assert so(sh.curve_of(e)) == pytest.approx(so(cur), abs=1e-9)


def test_khong_doc_duoc_thi_none(d):
    nghieng = {"extrusion": (0, 1, 1)}
    cases = [
        them(d, "CIRCLE", {"center": (0, 0), "radius": 1, **nghieng}),
        them(d, "ARC", {"center": (0, 0), "radius": 1, "start_angle": 0, "end_angle": 9, **nghieng}),
        them(d, "LWPOLYLINE", nghieng, points=GOC),
        them(d, "LWPOLYLINE", {}, points=[(1, 1)]),
        them(d, "LINE", {"start": (0, 0, 0), "end": (1, 0, 3)}),
        them(d, "POINT", {"location": (0, 0)}),
        chen(d, lambda b: b.add_polyline3d([(0, 0, 0), (1, 1, 1)])),
        chen(d, lambda b: b.add_polymesh((3, 3))),
        chen(d, lambda b: b.add_ellipse((0, 0), (3, 0), 0.5)),
    ]
    for e in cases:
        assert sh.curve_of(e) is None, e
        assert not sh.write_curve(e, ("L", (0, 0), (1, 1))), e
        assert not sh.write_curve(e, ("W", ((0, 0, 0), (1, 1, 0)), False)), e


def test_ghi_sai_loai_thi_khong_doi(d):
    e = them(d, "CIRCLE", {"center": (1, 2), "radius": 3})
    assert sh.write_curve(e, ("A", (0, 0), 1, 0, 1)) is False
    assert sh.curve_of(e) == ("C", (1, 2), 3)


def test_ghi_giu_be_rong_va_thuoc_tinh(d):
    pts = [(0, 0, 1, 2, 0), (10, 0, 2, 1, 0.5), (10, 5, 0, 0, 0)]
    lw = them(d, "LWPOLYLINE", {"color": 3, "elevation": 4, "flags": 128}, points=pts)
    pl = poly2d(d, pts, color=3)
    handles = [v.dxf.handle for v in pl.vertices]
    for e in (lw, pl):
        assert sh.write_curve(e, sk.move(sh.curve_of(e), (1, 1)))
        assert e.dxf.color == 3
    assert [tuple(p)[2:4] for p in lw.get_points()] == [(1, 2), (2, 1), (0, 0)]
    assert lw.dxf.elevation == 4 and lw.dxf.flags == 128
    assert [(v.dxf.start_width, v.dxf.end_width) for v in pl.vertices] == [(1, 2), (2, 1), (0, 0)]
    assert [v.dxf.handle for v in pl.vertices] == handles


def test_doi_so_dinh(d):
    """Thêm / bớt đỉnh rồi hoàn tác, lưu ra và đọc lại đều đúng."""
    for e in (them(d, "LWPOLYLINE", {}, points=GOC), poly2d(d, GOC)):
        cu = sh.curve_of(e)
        for moi in (("W", ((0, 0, 0), (5, 0, 0.2), (5, 5, 0), (0, 5, 0), (-3, 3, 0), (-4, 0, 0)), True),
                    ("W", ((0, 0, 0), (5, 0, 0)), False)):
            with d.step("Sửa"):
                d.change(e)
                assert sh.write_curve(e, moi)
            assert sh.curve_of(e) == moi
            d.undo()
            assert sh.curve_of(e) == cu
            d.redo()
            assert sh.curve_of(e) == moi
            d.undo()


def test_doi_so_dinh_luu_lai(d, tmp_path):
    e = poly2d(d, GOC, layer="0", elevation=(0, 0, 3))
    moi = ("W", ((0, 0, 0), (5, 0, 0.2), (5, 5, 0), (0, 5, 0), (-3, 3, 0)), True)
    with d.step("Sửa"):
        d.change(e)
        sh.write_curve(e, moi)
    d.save(str(tmp_path / "a.dxf"))
    (again,) = Draft.open(str(tmp_path / "a.dxf")).entities()
    assert sh.curve_of(again) == moi
    assert all(p.z == 3 for p in make_path(again).flattening(0.1))


def test_polyline_lam_tron(d):
    """PEDIT Spline: đỉnh khung điều khiển không phải là nét; sửa xong thành đa tuyến thường, hình giữ nguyên."""
    e = poly2d(d, [(x, x * x / 10, 0, 0, 0) for x in range(6)], flags=4, smooth_type=6)
    for v in e.vertices[:2]:
        v.dxf.flags = 16
    for v in e.vertices[2:]:
        v.dxf.flags = 8
    cur = sh.curve_of(e)
    assert [v[0] for v in cur[1]] == [2, 3, 4, 5]
    assert sh.write_curve(e, cur)
    assert sh.curve_of(e) == cur
    assert e.dxf.flags == 0 and not e.dxf.hasattr("smooth_type") and all(v.dxf.flags == 0 for v in e.vertices)


# ---------------------------------------------------------------- nét mới, màu

def test_net_moi(d):
    d.add_layer("F2", 1)
    d.layer = "F2"
    mau = them(d, "CIRCLE", {"center": (0, 0), "radius": 1, "layer": "0", "color": 5, "true_color": 0x102030,
                             "linetype": "DASHED", "lineweight": 50, "ltscale": 2.0})
    curves = [("L", (0, 0), (1, 2)), ("C", (1, 2), 3), ("A", (1, 2), 3, 1.0, 2.0),
              ("W", ((0, 0, 0.5), (4, 0, 0), (4, 4, 0)), True)]
    with d.step("Vẽ"):
        for cur in curves:
            e = sh.new_from(d, cur)
            assert so(sh.curve_of(e)) == pytest.approx(so(cur)) and sh.curve_of(e)[0] == cur[0]
            assert e.dxf.layer == "F2" and e in d.entities()
            g = sh.new_from(d, cur, mau)
            for k in ("layer", "color", "true_color", "linetype", "lineweight", "ltscale"):
                assert g.dxf.get(k) == mau.dxf.get(k)
    d.undo()
    assert d.entities() == [mau]


def test_mau(d):
    d.add_layer("DO", 1)
    d.add_layer("RGB", 2)
    d.doc.layers.get("RGB").rgb = (9, 8, 7)
    mau = lambda **a: sh.color_of(d, them(d, "POINT", a))  # noqa: E731
    assert mau(layer="DO") == (255, 0, 0)
    assert mau(layer="RGB") == (9, 8, 7)
    assert mau(layer="DO", color=3) == (0, 255, 0)
    assert mau(layer="DO", color=3, true_color=0x010203) == (1, 2, 3)
    assert mau(layer="DO", color=0) == (255, 255, 255)           # BYBLOCK ngoài block
    assert mau(layer="khong co") == (255, 255, 255)
    d.set_layer("DO", on=False)
    assert mau(layer="DO") == (255, 0, 0)
    d.set_layer("DO", color=5)
    assert mau(layer="do") == (0, 0, 255)


# ---------------------------------------------------------------- đường gấp khúc

def _ve(d, ten):
    def dim():
        r = d.doc.modelspace().add_linear_dim((0, 15), (0, 0), (30, 0), dimstyle="Standard")
        r.render()
        d.doc.modelspace().unlink_entity(r.dimension)
        return r.dimension

    def ins(b):
        blk = d.doc.blocks.new("KTD")
        blk.add_lwpolyline([(0, 0, 0.4), (20, 0, 0), (20, 10, 0)], format="xyb", close=True)
        blk.add_circle((5, 5), 2)
        blk.add_text("A1", height=2).set_placement((8, 4))
        return b.add_blockref("KTD", (50, 60), dxfattribs={"rotation": 30, "xscale": -1})

    def hatch(b):
        h = b.add_hatch(color=2)
        h.set_pattern_fill("ANSI31", scale=0.5)
        h.paths.add_polyline_path([(0, 0), (20, 0), (20, 10), (0, 10)])
        return h
    # ezdxf.bbox chỉ ước lượng khung chữ: font khác Arial, hoặc MTEXT không có bề rộng, thì nó tính sai bề ngang
    d.doc.styles.add("ARIAL", font="arial.ttf")
    if ten == "DIMENSION":
        e = dim()
        with d.step("Vẽ"):
            return d.insert(e)
    return chen(d, {
        "TEXT": lambda b: b.add_text("Jig 123", height=5, dxfattribs={"style": "ARIAL"}).set_placement((10, 20)),
        "MTEXT": lambda b: b.add_mtext("Dòng D\\PAg", dxfattribs={"char_height": 5, "insert": (10, 20), "width": 24,
                                                                 "style": "ARIAL"}),
        "INSERT": ins,
        "ELLIPSE": lambda b: b.add_ellipse((3, 4), (200, 20), 0.5),
        "SPLINE": lambda b: b.add_spline([(0, 0), (10, 15), (30, -5), (40, 0)]),
        "HATCH": hatch,
        "SOLID": lambda b: b.add_solid([(0, 0), (10, 0), (0, 5), (10, 5)]),
    }[ten])


@pytest.mark.parametrize("ten", ["TEXT", "MTEXT", "INSERT", "DIMENSION", "ELLIPSE", "SPLINE", "HATCH", "SOLID"])
def test_outline_moi_loai(d, ten):
    e = _ve(d, ten)
    lines = sh.outline(d, e)
    assert lines and all(p.ndim == 2 and p.shape[1] == 2 and len(p) > 1 for p in lines)
    tol = 1.0 if ten in ("TEXT", "MTEXT") else 0.1            # chữ: 20% chiều cao chữ
    assert hop(lines) == pytest.approx(hop_ezdxf(e), abs=tol)


@pytest.mark.parametrize("trong_block", [False, True])
@pytest.mark.parametrize("r", [0.3, 5, 200])
def test_cung_tron_du_muot(d, r, trong_block):
    """Cung vẽ ra lệch cung thật dưới 0,01 mm, nét ở ngoài hay nằm trong block đều vậy."""
    tren = {"CIRCLE": lambda b: b.add_circle((7, 8), r), "ARC": lambda b: b.add_arc((7, 8), r, 300, 100),
            "LW": lambda b: b.add_lwpolyline([(7 - r, 8, 1), (7 + r, 8, 1)], format="xyb", close=True),
            "ELLIPSE": lambda b: b.add_ellipse((7, 8), (r, 0), 1)}
    for ten, ve in tren.items():
        if trong_block:
            ve(d.doc.blocks.new(ten))
            e = chen(d, lambda b: b.add_blockref(ten, (0, 0)))
        else:
            e = chen(d, ve)
        (p,) = sh.outline(d, e)
        giua = (p[1:] + p[:-1]) / 2
        for q in (p, giua):
            assert np.abs(np.hypot(*(q - (7, 8)).T) - r).max() < 0.01, ten
        assert 16 <= len(p) < 700, ten


def test_outline_net_don(d):
    (p,) = sh.outline(d, them(d, "LINE", {"start": (1, 2, 0), "end": (3, 4, 9)}))
    assert p.tolist() == [[1, 2], [3, 4]]
    (p,) = sh.outline(d, them(d, "LWPOLYLINE", {"extrusion": LAT}, points=[(0, 0), (4, 0), (4, 3)], closed=True))
    assert p.tolist() == [[0, 0], [-4, 0], [-4, 3], [0, 0]]
    for e in (them(d, "POINT", {"location": (5, 6)}), them(d, "LWPOLYLINE", {}, points=[(5, 6)])):
        (p,) = sh.outline(d, e)
        assert p.tolist() == [[5, 6], [5, 6]]                # điểm: đoạn dài 0 để còn vẽ và chọn được
    (p,) = sh.outline(d, them(d, "CIRCLE", {"center": (0, 0, 0), "radius": 5, "extrusion": (1, 0, 0)}))
    assert np.ptp(p[:, 0]) < 1e-9 and np.ptp(p[:, 1]) == pytest.approx(10, abs=0.02)


def test_outline_khong_dung_chung_du_lieu(d):
    """Sửa nét không làm đổi đường đã trả ra, và ngược lại."""
    e = them(d, "LWPOLYLINE", {}, points=[(0, 0), (4, 0), (4, 3)])
    (p,) = sh.outline(d, e)
    p += 100
    assert sh.curve_of(e)[1][0] == (0, 0, 0)


def test_outline_loi_thi_rong_va_ghi_log(d, caplog):
    caplog.set_level(logging.INFO, "jig2d3d")
    d.doc.blocks.new("VONG").add_blockref("VONG", (0, 0))
    vong = them(d, "INSERT", {"name": "VONG", "insert": (0, 0)})
    assert sh.outline(d, vong) == [] and caplog.records
    caplog.clear()
    hong = them(d, "SPLINE", {"degree": 3})
    assert sh.outline(d, hong) == [] and caplog.records
    caplog.clear()
    la = them(d, "BODY", {})
    assert sh.outline(d, la) == [] and caplog.records
    assert sh.outline(d, _ve(d, "INSERT"))                   # lỗi trước đó không làm hỏng nét sau


def test_outline_theo_layer_moi_doi(d):
    """Nét trong block nằm trên layer vừa tắt / bật thì hình đổi theo."""
    d.add_layer("AN")
    b = d.doc.blocks.new("K")
    b.add_line((0, 0), (1, 0))
    b.add_line((0, 5), (1, 5), dxfattribs={"layer": "AN"})
    e = them(d, "INSERT", {"name": "K", "insert": (0, 0)})
    assert len(sh.outline(d, e)) == 2
    d.set_layer("AN", on=False)
    assert len(sh.outline(d, e)) == 1
    d.undo()
    assert len(sh.outline(d, e)) == 2


def test_toa_do_xa_goc(d):
    e = them(d, "CIRCLE", {"center": (1e6, -2e6), "radius": 1})
    (p,) = sh.outline(d, e)
    assert np.abs(np.hypot(p[:, 0] - 1e6, p[:, 1] + 2e6) - 1).max() < 0.01


def test_transform_xong_van_khop(d):
    e = them(d, "LWPOLYLINE", {}, points=GOC, closed=True)
    e.transform(Matrix44.scale(-1, 1, 1) @ Matrix44.translate(5, 6, 0))
    (p,) = sh.outline(d, e)
    assert hop([p]) == pytest.approx(hop_ezdxf(e), abs=0.02)
    assert Vec3(e.dxf.extrusion).z == -1


# ---------------------------------------------------------------- màu và layer từng nét vẽ

def _khoi(d, ten, *nets):
    """Block gồm các LINE dài 1 xếp theo y = 0, 1, 2…; nets: thuộc tính từng nét."""
    b = d.doc.blocks.new(ten)
    for y, a in enumerate(nets):
        b.add_line((0, y), (1, y), dxfattribs=a)
    return b


def _theo_y(d, e):
    return {round(float(p[0][1])): (rgb, la) for rgb, la, p in sh.parts(d, e)}


def test_parts_net_don(d):
    d.add_layer("F2", 1)
    e = them(d, "LINE", {"start": (0, 0), "end": (1, 2), "layer": "f2"})
    ((rgb, la, p),) = sh.parts(d, e)
    assert (rgb, la) == ((255, 0, 0), "F2") and p.tolist() == [[0, 0], [1, 2]]      # tên đúng như trong bảng layer
    assert d not in sh._DRAWERS                             # nét thường không đi qua bộ vẽ của ezdxf


def test_parts_trong_block(d):
    for ten, mau in (("F2", 1), ("B1", 3), ("PHOI", 5), ("AN", 6)):
        d.add_layer(ten, mau)
    _khoi(d, "CON", {"layer": "0"}, {"layer": "0", "color": 0}, {"layer": "B1"}, {"layer": "B1", "true_color": 0x010203},
          {"layer": "b1", "color": 4}, {"layer": "AN"})
    cha = d.doc.blocks.new("CHA")
    cha.add_blockref("CON", (0, 0), dxfattribs={"layer": "F2", "color": 2})
    cha.add_blockref("CON", (0, 10), dxfattribs={"layer": "0", "color": 0})
    e = them(d, "INSERT", {"name": "CHA", "insert": (0, 0), "layer": "PHOI", "true_color": 0x0A0B0C})
    d.set_layer("AN", on=False)
    vang, xam = (255, 255, 0), (10, 11, 12)
    assert _theo_y(d, e) == {
        0: ((255, 0, 0), "F2"), 1: (vang, "F2"), 2: ((0, 255, 0), "B1"), 3: ((1, 2, 3), "B1"), 4: ((0, 255, 255), "B1"),
        10: ((0, 0, 255), "PHOI"), 11: (xam, "PHOI"), 12: ((0, 255, 0), "B1"), 13: ((1, 2, 3), "B1"), 14: ((0, 255, 255), "B1")}
    assert [p.tolist() for p in sh.outline(d, e)] == [p.tolist() for _, _, p in sh.parts(d, e)]


def test_parts_block_con_tren_layer_dong_bang(d):
    """Như CAD: block con chèn trên layer đóng băng thì mất cả block, layer chỉ tắt thì nét ở layer khác vẫn hiện."""
    d.add_layer("L1")
    d.add_layer("L2")
    _khoi(d, "CON", {"layer": "0"}, {"layer": "L2"})
    d.doc.blocks.new("CHA").add_blockref("CON", (0, 0), dxfattribs={"layer": "L1"})
    e = them(d, "INSERT", {"name": "CHA", "insert": (0, 0)})
    assert set(_theo_y(d, e)) == {0, 1}
    d.set_layer("L1", on=False)
    assert set(_theo_y(d, e)) == {1}
    d.set_layer("L1", on=True, frozen=True)
    assert set(_theo_y(d, e)) == set()


def test_parts_kich_thuoc_theo_mau_cua_no(d):
    """Hình của kích thước là 1 block: nét BYBLOCK lấy màu, nét ở layer 0 lấy layer của chính kích thước."""
    d.add_layer("DIM", 3)
    e = _ve(d, "DIMENSION")
    with d.step("Sửa"):
        d.change(e)
        e.dxf.color, e.dxf.layer = 1, "DIM"
        for sub in e.get_geometry_block():
            if sub.dxftype() == "LINE":
                sub.dxf.color = 0
    assert {(rgb, la) for rgb, la, _ in sh.parts(d, e) if la != "Defpoints"} == {((255, 0, 0), "DIM"), ((0, 255, 0), "DIM")}


def test_outline_theo_kieu_chu_moi(d):
    """Thêm kiểu chữ, đổi font sau khi đã vẽ: chữ phải vẽ bằng font mới."""
    d.doc.styles.add("A", font="arial.ttf")
    chu = lambda kieu: them(d, "TEXT", {"text": "Wim", "height": 5, "insert": (0, 0), "style": kieu})  # noqa: E731
    a = chu("A")
    arial = hop(sh.outline(d, a))
    d.doc.styles.add("B", font="cour.ttf")
    courier = hop(sh.outline(d, chu("B")))
    assert abs(courier - arial).max() > 0.3
    d.doc.styles.get("A").dxf.font = "cour.ttf"
    assert hop(sh.outline(d, a)) == pytest.approx(courier)


@pytest.mark.parametrize("ext", [(0, 0, 1), LAT])
@pytest.mark.parametrize("dau, quet", [(1.0, -0.5), (0.2, -3.0), (1.0, -sk.TAU)])
def test_ghi_cung_quet_am(d, dau, quet, ext):
    """Góc quét âm vẫn là đúng cung đó, không thành phần cung bù."""
    am, duong = ("A", (1, 2), 3, dau, quet), ("A", (1, 2), 3, (dau + quet) % sk.TAU, -quet)
    e = them(d, "ARC", {"center": (0, 0), "radius": 1, "start_angle": 0, "end_angle": 9, "extrusion": ext})
    assert sh.write_curve(e, am)
    with d.step("Vẽ"):
        moi = sh.new_from(d, am)
    for x in (e, moi):
        assert so(sh.curve_of(x)) == pytest.approx(so(duong))


# ---------------------------------------------------------------- nét hỏng trong block

HONG = {
    "block khong co": lambda b: b.add_blockref("KHONG CO", (0, 0)),
    "spline khong diem": lambda b: b.add_entity(factory.new("SPLINE", {"degree": 3})),
    "elip truc song song phap tuyen": lambda b: b.add_ellipse((0, 0), (0, 0, 5), 0.5),
}


@pytest.mark.parametrize("ten", HONG)
def test_net_hong_trong_block(d, caplog, ten):
    """1 nét hỏng chỉ mất chính nó; nét đứng trước và sau trong block vẫn đủ."""
    b = d.doc.blocks.new("K")
    b.add_line((0, 0), (1, 0))
    HONG[ten](b)
    b.add_line((0, 1), (1, 1))
    e = them(d, "INSERT", {"name": "K", "insert": (0, 0)})
    assert set(_theo_y(d, e)) == {0, 1} and caplog.records


@pytest.mark.parametrize("ten", HONG)
def test_hong_trong_block_con(d, ten):
    """Block con hỏng giữa chừng: nét đứng sau ở block ngoài vẫn đúng màu và layer."""
    d.add_layer("F2", 1)
    d.add_layer("B1", 3)
    con = _khoi(d, "CON", {"layer": "0"})
    HONG[ten](con)
    cha = d.doc.blocks.new("CHA")
    cha.add_blockref("CON", (0, 0), dxfattribs={"layer": "F2", "color": 2})
    cha.add_blockref("KHONG CO", (0, 0), dxfattribs={"layer": "F2", "color": 2})
    for y, mau in ((5, 256), (6, 0)):
        cha.add_line((0, y), (1, y), dxfattribs={"layer": "0", "color": mau})
    e = them(d, "INSERT", {"name": "CHA", "insert": (0, 0), "layer": "B1", "color": 5})
    assert _theo_y(d, e) == {0: ((255, 0, 0), "F2"), 5: ((0, 255, 0), "B1"), 6: ((0, 0, 255), "B1")}


def test_khung_cat_khong_con_lai_sau_khi_hong(d, monkeypatch):
    """Block con bị cắt bằng XCLIP mà hỏng giữa chừng: khung cắt không được áp lên nét đứng sau."""
    _khoi(d, "CON", {})
    cha = d.doc.blocks.new("CHA")
    XClip(cha.add_blockref("CON", (0, 0))).set_block_clipping_path([(0, -1), (0.5, 1)])
    cha.add_line((0, 5), (1, 5))
    e = them(d, "INSERT", {"name": "CHA", "insert": (0, 0)})
    assert [p[:, 0].max() for p in sh.outline(d, e) if p[0][1] == 0 and len(p) == 2] == [0.5]
    monkeypatch.setattr(XClip, "get_xclip_frame_policy", lambda self: 1 / 0)
    assert [p.tolist() for p in sh.outline(d, e)][-1] == [[0, 5], [1, 5]]


def test_block_chua_chinh_no(d):
    """Block tự chứa chính nó 2 lần: không treo, nét thường trong đó vẫn hiện."""
    b = _khoi(d, "VONG", {})
    b.add_blockref("VONG", (0, 5))
    b.add_blockref("VONG", (0, 9))
    e = them(d, "INSERT", {"name": "VONG", "insert": (0, 0)})
    assert set(_theo_y(d, e)) == {0}


def test_loi_bat_diem_khong_lam_mat_hinh(d, monkeypatch):
    monkeypatch.setattr(sh, "_ellipse_marks", lambda e: 1 / 0)
    e = chen(d, lambda b: b.add_ellipse((0, 0), (3, 0), 0.5))
    lines, curves = sh.detail(d, e)
    assert lines and curves == []
