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
