"""Nét vát (layer VAT) vẽ lệch ra ngoài mép để mũi dao tù không chạm đáy vát: vẫn vát, cỡ C tính từ nét vẽ."""
import ezdxf
import pytest
from shapely.geometry import Polygon

from jig2d3d.core.model import JigModel
from jig2d3d.core.solid import build_solid, mesh_volume
from jig2d3d.core.step import build_step_shape, shape_volume


def _model(tmp_path, *lines, plate=None, extra=()):
    doc = ezdxf.new("R2018", units=4)
    msp = doc.modelspace()
    msp.add_lwpolyline(plate or [(0, 0), (25, 0), (25, 25), (0, 25)], close=True, dxfattribs={"layer": "PHOI 8"})
    for layer, pts in extra:
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})
    for layer, item in lines:
        if len(item) == 3 and not isinstance(item[0], tuple):
            msp.add_circle(item[:2], item[2], dxfattribs={"layer": layer})
        else:
            msp.add_lwpolyline(item, close=len(item) > 2, dxfattribs={"layer": layer})
    path = tmp_path / "a.dxf"
    doc.saveas(path)
    return JigModel(str(path))


def _removed(m):
    """Thể tích bị vát mất: (lưới hiển thị, lưới STEP, STEP chính xác)."""
    whole = Polygon(m.plate).area * m.thickness
    for n in m.layers_of("F", "THR"):
        d = m.rule(n).depth or m.thickness
        whole -= m.regions[n].area * d if not any(
            m.regions[k].contains(m.regions[n]) for k in m.layers_of("F") if k != n) else 0
    return [whole - mesh_volume(*build_solid(m, c)[:2]) for c in (0.0, 0.05)] + [whole - shape_volume(build_step_shape(m))]


@pytest.mark.parametrize("gap", [0.0, 0.2, 0.5, 1.0])
@pytest.mark.parametrize("side", ["", " BOT"])
def test_line_outside_plate_edge(tmp_path, gap, side):
    """'vat C5' lệch 0.2: ở mép còn 4.8 (cả 3D và STEP), không báo lỗi."""
    m = _model(tmp_path, ("vat C5" + side, [(-0.7, -gap), (25.8, -gap)]))
    assert _removed(m) == pytest.approx([(5 - gap) ** 2 / 2 * 25] * 3, rel=2e-3)
    assert not [i for i in m.issues if i.layer.startswith("vat")]


def test_partial_line_outside_edge(tmp_path):
    """Nét lệch ngắn hơn cạnh: chỉ vát đúng đoạn đó."""
    m = _model(tmp_path, ("vat C3", [(5, -0.3), (15, -0.3)]))
    assert _removed(m) == pytest.approx([2.7 ** 2 / 2 * 10] * 3, rel=2e-3)


def test_closed_outline_outside_plate(tmp_path):
    """Nét kín lệch đều ra ngoài cả 4 cạnh."""
    g, c = 0.2, 1.8
    m = _model(tmp_path, ("vat C2", [(-g, -g), (25 + g, -g), (25 + g, 25 + g), (-g, 25 + g)]))
    want = 4 * 25 * c * c / 2 - 4 * c ** 3 / 3
    assert _removed(m) == pytest.approx([want] * 3, rel=2e-3)


def test_circle_inside_hole(tmp_path):
    """Lỗ R5, nét vát tròn R4.8 (lệch về phía khoảng trống)."""
    import math
    plain = _model(tmp_path, ("THR", (12.5, 12.5, 5)))
    m = _model(tmp_path, ("THR", (12.5, 12.5, 5)), ("vat C2", (12.5, 12.5, 4.8)))
    c = 1.8
    want = math.pi * c * c * (5 + c / 3)
    mesh = mesh_volume(*build_solid(plain)[:2]) - mesh_volume(*build_solid(m)[:2])
    step = shape_volume(build_step_shape(plain)) - shape_volume(build_step_shape(m))
    assert [mesh, step] == pytest.approx([want] * 2, rel=5e-3)
    assert not [i for i in m.issues if i.layer == "vat C2"]


def test_edge_depth_from_nearest_edge(tmp_path):
    """Lỗ trong bậc F2, thành bậc cách mép lỗ 0.5: lấy mép lỗ (sâu 2) gần nét nhất, không nhảy lên mép bậc."""
    m = _model(tmp_path, ("THR", (12.5, 12.5, 5)), ("vat C1", (12.5, 12.5, 4.8)),
               extra=[("F2", [(6.5, 6.5), (18.5, 6.5), (18.5, 18.5), (6.5, 18.5)])])
    (_, _, _, tip, top, _), = m._chamfer_tools()
    assert (top, tip) == (2.0, 3.0)


@pytest.mark.parametrize("layer,pts,warn", [
    ("vat C5", [(0, -1.2), (25, -1.2)], "quá 1 mm"),                 # lệch quá mức
    ("vat C0.5", [(0, -0.6), (25, -0.6)], "không nằm trên mép"),    # lệch hơn cỡ C: dao không chạm mép
    ("vat C2", [(0, 0.3), (25, 0.3)], "không nằm trên mép"),        # lệch vào phía vật liệu
])
def test_rejected_lines_warn(tmp_path, layer, pts, warn):
    m = _model(tmp_path, (layer, pts))
    assert _removed(m) == pytest.approx([0, 0, 0], abs=1e-3)
    assert [warn in i.message for i in m.issues if i.layer == layer] == [True]


def test_middle_of_narrow_slot_is_ambiguous(tmp_path):
    """Nét nằm chính giữa rãnh hẹp: không biết vát mép nào -> báo, không đoán."""
    slot = [("F3", [(5, 12), (20, 12), (20, 13), (5, 13)])]
    m = _model(tmp_path, ("vat C2", [(6, 12.5), (19, 12.5)]), extra=slot)
    assert any("không nằm trên mép" in i.message for i in m.issues)
    m = _model(tmp_path, ("vat C2", [(6, 12.2), (19, 12.2)]), extra=slot)       # gần 1 mép hơn: vát mép đó
    assert _removed(m) == pytest.approx([1.8 ** 2 / 2 * 13] * 3, rel=5e-3)
