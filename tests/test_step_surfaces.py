"""STEP từ khối lưới: lỗ, chốt, góc bo, vát theo cung phải là mặt cong thật (không bị chia mảnh phẳng)."""
import collections
import math

import ezdxf
import pytest

from jig2d3d.core.assembly import build_assembly, save_assembly_step
from jig2d3d.core.model import JigModel

pytest.importorskip("OCP")


def _faces(path):
    """(thể tích, hợp lệ, {loại mặt: số mặt}) của file STEP."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from jig2d3d.core.step import _fn, shape_volume

    r = STEPControl_Reader()
    r.ReadFile(str(path))
    r.TransferRoots()
    shape = r.OneShape()
    kinds, e = collections.Counter(), TopExp_Explorer(shape, TopAbs_FACE)
    while e.More():
        kinds[BRepAdaptor_Surface(_fn(TopoDS, "Face")(e.Current())).GetType().name.split("_")[1]] += 1
        e.Next()
    return shape_volume(shape), BRepCheck_Analyzer(shape).IsValid(), kinds


def _export(tmp_path, fill, mirror=False):
    doc = ezdxf.new()
    fill(doc.blocks.new("A_BASE"))
    m = doc.modelspace()
    m.add_lwpolyline([(-100, -100), (200, -100), (200, 200), (-100, 200)], close=True,
                     dxfattribs={"layer": "lapghep"})
    m.add_blockref("A_BASE", (60, 10), dxfattribs={"xscale": -1.0 if mirror else 1.0})
    # nét đường dao V bất kỳ: có layer này thì bộ lắp được xuất từ khối lưới
    m.add_line((150, 150), (151, 150), dxfattribs={"layer": "VAT V60 sau 1"})
    path = tmp_path / "a.dxf"
    doc.saveas(path)
    out = tmp_path / "a.step"
    save_assembly_step(build_assembly(JigModel(str(path))), str(out))
    return _faces(out)


def _rounded(b, layer, w, h, r, x=0.0, y=0.0):
    k = math.tan(math.pi / 8)               # bulge của cung 90°
    b.add_lwpolyline([(x + r, y, 0), (x + w - r, y, k), (x + w, y + r, 0), (x + w, y + h - r, k),
                      (x + w - r, y + h, 0), (x + r, y + h, k), (x, y + h - r, 0), (x, y + r, k)],
                     format="xyb", close=True, dxfattribs={"layer": layer})


@pytest.mark.parametrize("mirror", [False, True])
def test_holes_and_rounded_corners(tmp_path, mirror):
    """Phôi bo 4 góc R5 có 1 lỗ thông: đúng 4 góc + 2 nửa lỗ là mặt trụ, thể tích đúng như hình tròn thật."""
    def fill(b):
        _rounded(b, "PHOI 5", 40, 30, 5)
        b.add_circle((20, 15), 4, dxfattribs={"layer": "THR"})

    vol, ok, kinds = _export(tmp_path, fill, mirror)
    assert ok and kinds == {"Plane": 6, "Cylinder": 6}
    assert vol == pytest.approx((40 * 30 - (4 - math.pi) * 25 - math.pi * 16) * 5, abs=0.01)


def test_chamfered_boss_with_hole(tmp_path):
    """Gờ tròn giữ lại trong hốc, đỉnh vát C2, giữa có lỗ: thành gờ là trụ, mặt vát là côn."""
    def fill(b):
        b.add_lwpolyline([(0, 0), (40, 0), (40, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 10"})
        b.add_lwpolyline([(5, 5), (35, 5), (35, 35), (5, 35)], close=True, dxfattribs={"layer": "F6"})
        b.add_circle((20, 20), 8, dxfattribs={"layer": "F6"})
        b.add_circle((20, 20), 3, dxfattribs={"layer": "THR"})
        b.add_circle((20, 20), 8, dxfattribs={"layer": "VAT C2"})

    vol, ok, kinds = _export(tmp_path, fill)
    assert ok and kinds["Cone"] == 2 and kinds["Cylinder"] == 4
    assert kinds["Plane"] == 4 + 4 + 4          # hông phôi, thành hốc, đáy phôi, mặt phôi, đáy hốc, đỉnh gờ
    ring = math.pi * 2 ** 2 * (8 - 2 / 3)       # thể tích vành vát C2 quanh gờ R8
    assert vol == pytest.approx(40 * 40 * 10 - (30 * 30 - math.pi * 64) * 6 - math.pi * 9 * 10 - ring, abs=0.5)


def test_chamfer_along_arc(tmp_path):
    """Vát C2 chạy qua cạnh thẳng - cung - cạnh thẳng: đoạn cung là 1 mặt côn liền."""
    k = math.tan(math.pi / 8)

    def fill(b):
        b.add_lwpolyline([(0, 0, 0), (30, 0, 0), (30, 27, k), (27, 30, 0), (0, 30, 0)], format="xyb",
                         close=True, dxfattribs={"layer": "PHOI 10"})
        b.add_lwpolyline([(30, 0, 0), (30, 27, k), (27, 30, 0), (0, 30, 0)], format="xyb",
                         dxfattribs={"layer": "VAT C2"})

    _, ok, kinds = _export(tmp_path, fill)
    assert ok and kinds["Cone"] == 1 and kinds["Cylinder"] == 1
    assert sum(kinds.values()) <= 12


@pytest.mark.parametrize("x", [10.0, 8.3, 11.7])
def test_hole_cut_by_shallow_pocket(tmp_path, x):
    """Lỗ bị mép hốc nông cắt ngang (miệng lỗ 2 cao độ): thành lỗ vẫn là mặt trụ, không còn mảnh phẳng."""
    def fill(b):
        b.add_lwpolyline([(0, 0), (40, 0), (40, 30), (0, 30)], close=True, dxfattribs={"layer": "PHOI 5"})
        b.add_lwpolyline([(10, 5), (30, 5), (30, 25), (10, 25)], close=True, dxfattribs={"layer": "F1"})
        b.add_circle((x, 15), 4, dxfattribs={"layer": "THR"})

    vol, ok, kinds = _export(tmp_path, fill)
    assert ok and kinds["Cylinder"] == 2
    assert kinds["Plane"] == 4 + 5 + 3          # hông phôi, thành hốc (lỗ cắt đôi 1 thành), đáy, mặt, đáy hốc
    # phần lỗ nằm trong hốc thì hốc đã lấy mất 1 mm trên cùng
    d = 10 - x
    inside = 16 * math.acos(d / 4) - d * math.sqrt(16 - d * d)
    assert vol == pytest.approx(40 * 30 * 5 - 20 * 20 * 1 - math.pi * 16 * 5 + inside, abs=0.05)


@pytest.mark.parametrize("x, y", [(11.0, 6.0), (10.3, 7.4), (12.2, 5.1)])
def test_hole_cut_by_pocket_corner(tmp_path, x, y):
    """Lỗ cắt ngay góc bo của hốc (2 cung giao nhau): khối vẫn phải hợp lệ."""
    def fill(b):
        b.add_lwpolyline([(0, 0), (40, 0), (40, 30), (0, 30)], close=True, dxfattribs={"layer": "PHOI 5"})
        k = math.tan(math.radians(22.5))
        b.add_lwpolyline([(12, 5, 0), (28, 5, k), (30, 7, 0), (30, 23, k), (28, 25, 0), (12, 25, k),
                          (10, 23, 0), (10, 7, k)], format="xyb", close=True, dxfattribs={"layer": "F1"})
        b.add_circle((x, y), 3, dxfattribs={"layer": "THR"})

    _, ok, kinds = _export(tmp_path, fill)
    assert ok and kinds["Cylinder"] >= 5


def test_back_side_v_chamfer_around_window(tmp_path):
    """Vát dao V mặt sau quanh cửa sổ bo góc: 4 góc là mặt côn, 4 cạnh là mặt phẳng, không vụn mảnh."""
    def fill(b):
        b.add_lwpolyline([(0, 0), (60, 0), (60, 50), (0, 50)], close=True, dxfattribs={"layer": "PHOI 5"})
        _rounded(b, "THR", 30, 20, 3, 15, 15)
        _rounded(b, "VAT V90 sau 2", 30, 20, 3, 15, 15)

    _, ok, kinds = _export(tmp_path, fill)
    assert ok and kinds["Cone"] == 4 and kinds["Cylinder"] == 4
    assert kinds["Plane"] <= 16


def test_two_overlapping_v_paths(tmp_path):
    """2 đường dao V90 và V120 đè lên cùng cửa sổ: vẫn là mặt côn / trụ liền, không rơi về mảnh phẳng."""
    def fill(b):
        b.add_lwpolyline([(0, 0), (60, 0), (60, 50), (0, 50)], close=True, dxfattribs={"layer": "PHOI 5"})
        _rounded(b, "THR", 30, 20, 3, 15, 15)
        _rounded(b, "VAT V90 sau 2", 30, 20, 3, 15, 15)
        _rounded(b, "VAT V120 sau 2", 34, 24, 5, 13, 13)

    _, ok, kinds = _export(tmp_path, fill)
    assert ok and kinds["Cone"] >= 8
    assert kinds["Plane"] <= 32


def test_assembly_with_step_part_keeps_curved_faces(tmp_path):
    """Bộ lắp có dao V và 1 linh kiện từ file 3D: phần dạng lưới vẫn ghi mặt côn / trụ, khối 3D giữ nguyên."""
    from jig2d3d.core.step import _occ, save_step
    from jig2d3d.core.step_part import make_block_dxf

    o = _occ()
    step_in = tmp_path / "CHOT-01.step"
    pin = o["BRepPrimAPI"].BRepPrimAPI_MakeCylinder(4, 10).Shape()
    save_step(str(step_in), pin, "CHOT-01")
    make_block_dxf([str(step_in)], str(tmp_path / "khoi.dxf"))

    doc = ezdxf.readfile(tmp_path / "khoi.dxf")
    msp = doc.modelspace()
    msp.delete_all_entities()
    b = doc.blocks.new("NEN_BASE")
    b.add_lwpolyline([(0, 0), (60, 0), (60, 50), (0, 50)], close=True, dxfattribs={"layer": "PHOI 5"})
    _rounded(b, "THR", 30, 20, 3, 15, 15)
    _rounded(b, "VAT V90 sau 2", 30, 20, 3, 15, 15)
    msp.add_lwpolyline([(-50, -50), (150, -50), (150, 150), (-50, 150)], close=True,
                       dxfattribs={"layer": "lapghep"})
    msp.add_blockref("NEN_BASE", (0, 0))
    msp.add_blockref("CHOT-01", (80, 10))
    doc.saveas(tmp_path / "lap.dxf")

    out = tmp_path / "a.step"
    vol = save_assembly_step(build_assembly(JigModel(str(tmp_path / "lap.dxf"))), str(out))
    read, ok, kinds = _faces(out)
    assert ok and kinds["Cone"] == 4 and kinds["Cylinder"] == 5
    assert read == pytest.approx(vol, rel=1e-3)


def test_exact_step_with_overlapping_cuts(tmp_path):
    """STEP chính xác: các hốc / lỗ chồng nhau được trừ theo nhóm rời nhau, thể tích đúng."""
    from jig2d3d.core.step import build_step_shape, shape_volume

    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (40, 0), (40, 30), (0, 30)], close=True, dxfattribs={"layer": "PHOI 5"})
    m.add_lwpolyline([(5, 5), (25, 5), (25, 25), (5, 25)], close=True, dxfattribs={"layer": "F1"})
    m.add_lwpolyline([(15, 10), (35, 10), (35, 20), (15, 20)], close=True, dxfattribs={"layer": "F2"})
    m.add_circle((15, 15), 3, dxfattribs={"layer": "THR"})
    path = tmp_path / "a.dxf"
    doc.saveas(path)
    # F1 lấy 400 mm²×1, F2 lấy 200 mm²×2 (trùng F1 100 mm² ở 1 mm trên), lỗ sâu còn 3 mm trong F2 + F1
    holes = math.pi * 9 / 2
    removed = 400 + 400 - 100 + holes * (5 - 1) + holes * (5 - 2)
    assert shape_volume(build_step_shape(JigModel(str(path)))) == pytest.approx(40 * 30 * 5 - removed, abs=0.01)


def test_stitch_t_junction_and_drop_dust():
    """Mối nối chữ T được vá cho vỏ kín; mảnh vụn thể tích 0 bị bỏ."""
    import numpy as np
    from jig2d3d.core.step_mesh import _closed, _drop_dust, _stitch

    verts = np.array([(0, 0, 0), (4, 0, 0), (2, 0, 0), (0, 4, 0), (0, 0, 4),
                      (9, 9, 9), (10, 9, 9), (9, 10, 9)], float)
    # tứ diện, mặt đáy đi cạnh 0-1 nguyên vẹn còn mặt bên chia tại đỉnh 2
    body = [[[0, 3, 1]], [[0, 2, 1, 4]], [[1, 3, 4]], [[0, 4, 3]]]
    assert not _closed(body)
    fixed = _stitch(verts, body)
    assert _closed(fixed)
    dust = [[[5, 6, 7]], [[5, 7, 6]]]
    assert _drop_dust(verts, fixed + dust) == fixed


def _single(tmp_path, fill, mode):
    """Xuất STEP 1 linh kiện: 'mesh' (đầy đủ vát V) hoặc 'exact'."""
    from jig2d3d.core.batch import export_part_step

    doc = ezdxf.new()
    fill(doc.modelspace())
    path, out = tmp_path / "p.dxf", tmp_path / f"{mode}.step"
    doc.saveas(path)
    export_part_step(JigModel(str(path)), str(out), "P", mode)
    return _faces(out)


@pytest.mark.parametrize("mode", ["mesh", "exact"])
@pytest.mark.parametrize("kind", ["ELLIPSE", "SPLINE"])
def test_ellipse_and_spline_are_curved(tmp_path, mode, kind):
    """Hốc elip / spline kín tuần hoàn (từng bị báo nhầm nét hở): thành hốc là các mặt trụ nối nhau, không phải hàng chục mặt phẳng dọc."""
    def fill(m):
        m.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
        if kind == "ELLIPSE":
            m.add_ellipse((30, 20), (15, 0), 0.6, dxfattribs={"layer": "F2"})
        else:
            ring = [(30 + r * math.cos(a), 20 + r * math.sin(a), 0)
                    for a, r in ((2 * math.pi * i / 8, (12, 9)[i % 2]) for i in range(8))]
            m.add_spline(dxfattribs={"layer": "F2"}).set_closed(ring)

    vol, ok, kinds = _single(tmp_path, fill, mode)
    # chỗ spline đổi chiều cong gần như thẳng nên có thể có 1 mặt phẳng ngắn
    assert ok and 4 + 3 <= kinds["Plane"] <= 4 + 3 + 4 and 8 <= kinds["Cylinder"] <= 100
    if kind == "ELLIPSE":
        assert vol == pytest.approx(60 * 40 * 5 - math.pi * 15 * 9 * 2, abs=0.5)


def test_curve_segs_stay_on_curve():
    """Chuỗi cung thay elip lệch không quá TOL, nối liền và khép kín."""
    from jig2d3d.core.curve_arcs import TOL, curve_segs, segs_points

    e = ezdxf.new().modelspace().add_ellipse((5, 5), (20, 0), 0.3)
    segs = curve_segs(e)
    assert all(math.dist(a[-1], b[1]) < 1e-9 for a, b in zip(segs, segs[1:] + segs[:1]))
    for x, y in segs_points(segs, 0.001):
        t = math.atan2((y - 5) / 6, (x - 5) / 20)
        near = min(math.dist((x, y), (5 + 20 * math.cos(t + d / 1e4), 5 + 6 * math.sin(t + d / 1e4)))
                   for d in range(-30, 31))
        assert near < TOL + 0.002


def test_closed_spline_with_corner_is_clean(tmp_path):
    """Spline kín gãy góc ở chỗ khép (vẽ qua các điểm): không báo nhầm nét hở / tự cắt."""
    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
    ring = [(30 + r * math.cos(a), 20 + r * math.sin(a), 0)
            for a, r in ((2 * math.pi * i / 8, (12, 9)[i % 2]) for i in range(8))]
    m.add_spline(ring + ring[:1], dxfattribs={"layer": "F2"})
    doc.saveas(tmp_path / "a.dxf")
    model = JigModel(str(tmp_path / "a.dxf"))
    assert len(model.polys["F2"]) == 1 and not model.errors


def test_open_spot_keeps_other_curves(monkeypatch):
    """Vỏ hở ở 1 chỗ thì chỉ mặt cong ở đó về mặt phẳng, không bỏ mặt cong của cả khối."""
    import numpy as np
    from jig2d3d.core import step_mesh
    from jig2d3d.core.step_surfaces import build_body, closed

    from manifold3d import Manifold
    solid = Manifold.cube((40, 20, 5))
    for x in (10, 30):
        solid -= Manifold.cylinder(7, 4, 4, 48).translate((x, 10, -1))
    mesh = solid.to_mesh()
    verts, tris = np.asarray(mesh.vert_properties, float)[:, :3], np.asarray(mesh.tri_verts)
    calls = []

    def broken(v, faces, normals, centers, skip=frozenset()):
        body = build_body(v, faces, normals, centers, skip)
        calls.append(len(skip))
        if len(calls) == 1:                      # làm hở 1 mặt của lỗ bên trái
            next(f for f in body.faces if f.kind == "round" and f.surf[0] < 20).loops[0].pop()
        return body

    monkeypatch.setattr(step_mesh, "build_body", broken)
    body = step_mesh._solid_body(verts, step_mesh._clean_faces(verts, tris), np.array([(10.0, 10.0), (30.0, 10.0)]))
    left = [f for f in body.faces if f.kind == "round"]
    assert closed(body) and calls[1] > 0 and left and all(f.surf[0] > 20 for f in left)


def test_fin_faces_cancel():
    """2 mặt phẳng trùng khít quay lưng vào nhau (vây dày 0 do quét dao V) bị bỏ cả cặp."""
    from jig2d3d.core.step_surfaces import _drop_fins, Face

    a = Face("plane", [[(0, True), (1, True), (2, True)]])
    b = Face("plane", [[(2, False), (1, False), (0, False)]])
    c = Face("plane", [[(0, True), (3, True), (4, True)]])
    assert _drop_fins([a, c, b]) == [c]


def test_replacement_solid_keeps_curves(tmp_path):
    """Khối thay thế khi OpenCascade dựng sai cũng phải có mặt trụ thật."""
    from jig2d3d.core.step import _from_mesh, save_step

    doc = ezdxf.new()
    m = doc.modelspace()
    _rounded(m, "PHOI 5", 40, 30, 5)
    m.add_circle((20, 15), 4, dxfattribs={"layer": "THR"})
    doc.saveas(tmp_path / "a.dxf")
    save_step(str(tmp_path / "a.step"), _from_mesh(JigModel(str(tmp_path / "a.dxf"))))
    _, ok, kinds = _faces(tmp_path / "a.step")
    assert ok and kinds == {"Plane": 6, "Cylinder": 6}


def _wavy(b, layer, x, y, w, h, gap=0.0):
    """Cửa sổ có cạnh dưới lượn chữ S vào trong 2 chỗ (cung R3 quét 50° nối tiếp tuyến nhau, giống cửa hàn thật).
    gap: đường song song nằm lùi vào trong cửa sổ, cung vẫn đồng tâm."""
    t, q = math.radians(50), math.tan(math.pi / 8)
    k, sn, cs = math.tan(t / 4), math.sin(t), math.cos(t)
    low = 3 - gap                                           # cung có tâm phía trong cửa sổ
    pts = [(x + 3, y + gap, 0)]
    for x0 in (x + 30, x + 62):
        x1 = x0 + 12 * sn + 4                               # tâm: (x0, y + 3), (x0 + 6 sin, y + 3 - 6 cos), đối xứng
        mid, top = y + 3 - low * cs, y + 6 - 6 * cs + gap
        pts += [(x0, y + gap, k), (x0 + low * sn, mid, -k), (x0 + 6 * sn, top, 0),
                (x1 - 6 * sn, top, -k), (x1 - low * sn, mid, k), (x1, y + gap, 0)]
    pts += [(x + w - 3, y + gap, q), (x + w - gap, y + 3, 0), (x + w - gap, y + h - 3, q), (x + w - 3, y + h - gap, 0),
            (x + 3, y + h - gap, q), (x + gap, y + h - 3, 0), (x + gap, y + 3, q)]
    b.add_lwpolyline(pts, format="xyb", close=True, dxfattribs={"layer": layer})


def test_chamfer_between_windows_has_no_slivers(tmp_path):
    """2 cửa sổ sát nhau, 2 đường dao V120 cắt vào nhau ở thanh giữa: mỗi đoạn thẳng ra đúng 1 mặt vát phẳng, không
    vỡ thành nan quạt; các góc lượn chữ S vẫn là mặt côn."""
    import numpy as np
    from jig2d3d.core import step_mesh
    from jig2d3d.core.solid import build_solid
    from jig2d3d.core.step_surfaces import arc_centers, closed

    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (143.7, 0), (143.7, 141.3), (0, 141.3)], close=True, dxfattribs={"layer": "PHOI 5"})
    for y in (20.13, 73.47):
        _wavy(m, "THR", 21.37, y, 100, 46)
        _wavy(m, "BOT V120 sau 2.6", 21.37, y, 100, 46, 0.2)
    doc.saveas(tmp_path / "a.dxf")
    model = JigModel(str(tmp_path / "a.dxf"))
    verts, tris, _ = build_solid(model, coarse=0.05)
    body = step_mesh._solid_body(verts, step_mesh._clean_faces(verts, tris), arc_centers(model))
    assert closed(body)
    pts = np.array(body.points)
    sides = [f for f in body.faces if f.kind == "plane" and 0.02 < abs(f.normal[2]) < 0.999]
    assert sum(f.kind == "round" and abs(f.surf[3]) > 1 for f in body.faces) >= 24
    used = {}
    for i, f in enumerate(sides):
        for lp in f.loops:
            for e, _ in lp:
                used.setdefault(e, []).append(i)
    for e, both in used.items():
        if len(both) == 2:
            a, b = (sides[i] for i in both)
            ids = [v for lp in b.loops for g, _ in lp for v in body.edges[g][:2]]
            gap = np.abs((pts[ids] - pts[a.origin]) @ a.normal).max()
            assert gap > 0.01, "2 mặt vát kề nhau thực ra là 1 mặt phẳng"
    assert len(sides) == 16                              # 2 cửa sổ × 8 đoạn thẳng
    step_mesh.save_step_mesh(str(tmp_path / "a.step"), verts, tris, centers=arc_centers(model))
    assert _faces(tmp_path / "a.step")[1]


def test_merge_flat_ignores_vertex_noise():
    """Đỉnh giữa lệch 2 phần nghìn mm trên mặt dài và hẹp: vẫn gộp thành 1 mặt; mảnh của mặt cong (keep) thì không."""
    import numpy as np
    from jig2d3d.core.step_mesh import _loop_normal
    from jig2d3d.core.step_surfaces import _merge_flat

    v = np.array([(0, 0, 0), (50, 0, 0), (50, 0.05, 0), (25, 0.02, 0.002), (0, 4, 0), (50, 4, 0)], float)
    faces = [[[0, 1, 3]], [[1, 2, 3]], [[0, 3, 4]], [[3, 2, 5, 4]]]
    normals = [_loop_normal(v, f[0]) for f in faces]
    merged, _ = _merge_flat(v, faces, normals, set())
    assert [set(f[0]) for f in merged if f] == [{0, 1, 2, 5, 4}]
    kept, _ = _merge_flat(v, faces, normals, {2})
    assert kept[2] == faces[2]


def test_fins_are_cut_before_finding_curves():
    """Vây dày 0 (đỉnh lệch nhau 1 phần nghìn mm) được bỏ ngay từ lưới, lưới vẫn kín và không còn đỉnh trùng."""
    import numpy as np
    from jig2d3d.core.step_surfaces import cut_fins

    # khối chóp 0-1-2-3 bị xẻ theo tam giác 0-3-4 (4 nằm trên cạnh 1-2); 5, 6 là bản sao của 0, 3
    verts = np.array([(0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10), (5, 5, 0), (0, 0.001, 0), (0, 0.001, 10)], float)
    faces = [[[0, 1, 3]], [[0, 4, 1]], [[1, 4, 3]], [[0, 3, 4]],
             [[5, 6, 2]], [[5, 2, 4]], [[2, 6, 4]], [[5, 4, 6]]]
    out = cut_fins(verts, faces)
    half = [e for f in out for lp in f for e in zip(lp, lp[1:] + lp[:1])]
    assert len(out) == 6 and all((b, a) in half for a, b in half)
    assert len({v for e in half for v in e}) == 5


def _edge_gap(body) -> float:
    """Chỗ cạnh lệch xa mặt nhất (mm). SolidWorks chỉ khâu được thành khối đặc khi mọi cạnh nằm khít trên 2 mặt kề."""
    import numpy as np
    pts, worst = np.array(body.points), 0.0
    for f in body.faces:
        for e, _ in (h for lp in f.loops for h in lp):
            a, b, arc = body.edges[e]
            for t in np.linspace(0, 1, 7):
                if arc:
                    cx, cy, r, sweep = arc
                    w = math.atan2(pts[a][1] - cy, pts[a][0] - cx) + math.radians(sweep) * t
                    p = np.array([cx + r * math.cos(w), cy + r * math.sin(w), pts[a][2]])
                elif e in body.curves:
                    c = np.array(body.curves[e])
                    n = len(c) - 1
                    p = sum(math.comb(n, k) * t ** k * (1 - t) ** (n - k) * c[k] for k in range(n + 1))
                else:
                    p = pts[a] * (1 - t) + pts[b] * t
                if f.kind == "plane":
                    d = f.normal @ (p - pts[f.origin])
                else:
                    cx, cy, r0, k, *_ = f.surf
                    d = (math.hypot(p[0] - cx, p[1] - cy) - r0 - k * p[2]) / math.hypot(1, k)
                worst = max(worst, abs(float(d)))
    return worst


def test_edges_lie_on_their_faces(tmp_path):
    """Đỉnh giao khối lệch vài phần trăm mm, giao tuyến mặt côn ghi thành đoạn thẳng: SolidWorks nhập tấm thành hàng
    nghìn mặt rời, mọi cạnh hiện xanh."""
    from jig2d3d.core import step_mesh
    from jig2d3d.core.solid import build_solid
    from jig2d3d.core.step_surfaces import arc_centers, closed

    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (143.7, 0), (143.7, 141.3), (0, 141.3)], close=True, dxfattribs={"layer": "PHOI 5"})
    for y in (20.13, 73.47):
        _wavy(m, "THR", 21.37, y, 100, 46)
        _wavy(m, "BOT V120 sau 2.6", 21.37, y, 100, 46, 0.2)
    for k in range(4):                                      # nét khắc nhỏ cắt chéo nhau như nét chữ
        x = 30.03 + 7.1 * k
        for pts in ([(x, 5.01), (x + 1.3, 9.2), (x + 2.9, 5.4)], [(x + .4, 6.7), (x + 2.6, 7.1)], [(x + 1.2, 4.6), (x + 1.9, 9.6)]):
            m.add_lwpolyline(pts, dxfattribs={"layer": "TOP V90 sau 0.15"})
    doc.saveas(tmp_path / "a.dxf")
    model = JigModel(str(tmp_path / "a.dxf"))
    verts, tris, _ = build_solid(model, coarse=0.05)
    body = step_mesh._solid_body(verts, step_mesh._clean_faces(verts, tris), arc_centers(model))
    assert closed(body) and body.curves
    assert _edge_gap(body) < 1e-3
    step_mesh.save_step_mesh(str(tmp_path / "a.step"), verts, tris, centers=arc_centers(model))
    assert _faces(tmp_path / "a.step")[1]
