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
