"""Nét vát 'VAT C…' chạy qua cả mặt phôi lẫn bậc nông: dao đi 1 lượt cùng độ sâu nên mép thấp hơn h vẫn còn vát C - h."""
import math

import ezdxf
import pytest

from jig2d3d.core.model import JigModel
from jig2d3d.core.solid import build_solid, mesh_volume
from jig2d3d.core.step import build_step_shape, shape_volume

HOLE = [(10, 10), (30, 10), (30, 30), (10, 30)]


def _model(tmp_path, *polys):
    doc = ezdxf.new("R2018", units=4)
    msp = doc.modelspace()
    for layer, pts in (("PHOI 5", [(0, 0), (40, 0), (40, 40), (0, 40)]), *polys):
        msp.add_lwpolyline(pts, close=len(pts) > 2, dxfattribs={"layer": layer})
    path = tmp_path / "a.dxf"
    doc.saveas(path)
    return JigModel(str(path))


def _step_area(d, side="F"):
    return f"{side}{d}", [(25, -1), (41, -1), (41, 41), (25, 41)]          # hạ bậc nửa phải, trùm mép phải của lỗ


def _removed(tmp_path, vat, *polys):
    """Thể tích riêng các mặt vát lấy đi: (lưới hiển thị, lưới STEP, STEP chính xác)."""
    a, b = _model(tmp_path, *polys), _model(tmp_path, *polys, *vat)
    mesh = [mesh_volume(*build_solid(a, c)[:2]) - mesh_volume(*build_solid(b, c)[:2]) for c in (0.0, 0.05)]
    return [*mesh, shape_volume(build_step_shape(a)) - shape_volume(build_step_shape(b))]


def _ring(c, length):
    """Vát C quanh nửa lỗ vuông: `length` mm cạnh thẳng + 2 góc (mỗi góc 1/4 nón)."""
    return length * c * c / 2 + math.pi * c ** 3 / 6


@pytest.mark.parametrize("side", ["F", "B"])
def test_chamfer_follows_line_over_shallow_step(tmp_path, side):
    """Nửa trái lỗ ở mặt phôi vát C1, nửa phải nằm trên bậc 0.2 vát C0.8, không bỏ sót cạnh nào."""
    layer = "vat C1" + (" BOT" if side == "B" else "")
    got = _removed(tmp_path, [(layer, HOLE)], ("THR", HOLE), _step_area(0.2, side))
    assert got == pytest.approx([_ring(1.0, 50) + _ring(0.8, 30)] * 3, rel=3e-3)


def test_extra_line_for_lower_edge_changes_nothing(tmp_path):
    """Bản vẽ cũ vẽ thêm nét 'VAT 0.2+C0.8' ở cạnh thấp: cùng 1 mặt vát, không cắt sâu thêm."""
    vat = [("vat C1", HOLE), ("VAT 0.2+C0.8", [(30, 10), (30, 30)])]
    got = _removed(tmp_path, vat, ("THR", HOLE), _step_area(0.2))
    assert got == pytest.approx([_ring(1.0, 50) + _ring(0.8, 30)] * 3, rel=3e-3)


def test_edge_below_cutter_is_left_alone(tmp_path):
    """Bậc sâu 1.5, dao vát C1 không chạm tới: chỉ vát phần ở mặt phôi."""
    got = _removed(tmp_path, [("vat C1", HOLE)], ("THR", HOLE), _step_area(1.5))
    assert got[:2] == pytest.approx([_ring(1.0, 50)] * 2, rel=3e-3)
    assert got[2] == pytest.approx(got[0], rel=1e-2)          # lệnh vát của OpenCascade: góc nhọn là 2 mặt gặp nhau, không phải nón


def test_chamfer_deeper_than_pocket_keeps_top_edge(tmp_path):
    """C lớn hơn chiều sâu hốc: mép ở mặt phôi vẫn vát như thường, mép trên bậc cũng vậy."""
    slot = [(0, 10), (40, 10), (40, 30), (0, 30)]
    lines = [("vat C1", [(0, 10), (40, 10)])]
    got = _removed(tmp_path, lines, ("F0.8", slot), ("F0.2", [(25, -1), (41, -1), (41, 10), (25, 10)]))
    want = 25 * 0.5 + 15 * 0.8 ** 2 / 2
    assert got == pytest.approx([want] * 3, abs=0.3)                 # khối cắt chờm EPS xuống dưới đáy hốc


def test_line_entirely_on_step_keeps_full_size(tmp_path):
    """Cả nét nằm trong bậc: vẫn tự lấy đáy bậc làm mép vát, đủ C1."""
    m = _model(tmp_path, ("THR", HOLE), ("F0.2", [(5, 5), (35, 5), (35, 35), (5, 35)]), ("vat C1", HOLE))
    (_, _, _, tip, top, _), = m._chamfer_tools()
    assert (top, tip) == pytest.approx((0.2, 1.2))


def test_pocket_layer_does_not_chamfer_own_floor(tmp_path):
    """'F0.5 vat C0.8' trùng mép phôi ở 2 đầu: đáy hốc hở ra mép phôi không phải mép phay, không vát."""
    slot = [(0, 10), (40, 10), (40, 30), (0, 30)]
    a, b = _model(tmp_path, ("F0.5", slot)), _model(tmp_path, ("F0.5 vat C0.8", slot))
    got = mesh_volume(*build_solid(a)[:2]) - mesh_volume(*build_solid(b)[:2])
    assert got == pytest.approx(2 * 40 * 0.8 ** 2 / 2, abs=0.6)     # vát nhầm 2 đầu hở thì thêm 1.8; C sâu hơn đáy hốc nên có rãnh EPS
