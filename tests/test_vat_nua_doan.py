"""Đoạn thẳng của nét vát chỉ có 1 khúc nằm trên mép, khúc còn lại chạy ra lỗ thủng / vào mặt phôi: vát đúng hết phần mép,
không bỏ cả đoạn chỉ vì điểm giữa đoạn không nằm trên mép."""
import ezdxf
import numpy as np
import pytest

from jig2d3d.core.model import JigModel, chamfer_path, path_rule
from jig2d3d.core.solid import build_solid, mesh_volume
from jig2d3d.core.step import build_step_shape, shape_volume

SLOT = [(-1, 10), (41, 10), (41, 30), (-1, 30)]                  # rãnh sâu 2 chạy suốt phôi, mép dưới ở y = 10
SQUARE = [(15, -1), (41, -1), (41, 20), (15, 20)]                # cửa sổ thủng: mép dưới chỉ còn vật liệu ở x < 15
SLANT = [(17, -1), (41, -1), (41, 20), (15, 20), (15, 10), (17, 8)]          # thành cửa sổ nghiêng ra xa nét vát


def _model(tmp_path, *lines):
    doc = ezdxf.new("R2018", units=4)
    msp = doc.modelspace()
    for layer, pts in (("PHOI 5", [(0, 0), (40, 0), (40, 40), (0, 40)]), *lines):
        msp.add_lwpolyline(pts, close=len(pts) > 2, dxfattribs={"layer": layer})
    path = tmp_path / "a.dxf"
    doc.saveas(path)
    return JigModel(str(path))


def _removed(tmp_path, vat, *polys):
    """Thể tích mặt vát lấy đi: [lưới hiển thị, lưới STEP, STEP chính xác]."""
    a, b = _model(tmp_path, *polys), _model(tmp_path, *polys, vat)
    assert not [i.message for i in b.issues if "nét vát" in i.message]
    mesh = [mesh_volume(*build_solid(a, c)[:2]) - mesh_volume(*build_solid(b, c)[:2]) for c in (0.0, 0.05)]
    return [*mesh, shape_volume(build_step_shape(a)) - shape_volume(build_step_shape(b))]


@pytest.mark.parametrize("side", ["F", "B"])
@pytest.mark.parametrize("line", [[(0, 10), (40, 10)], [(40, 10), (0, 10)]])
def test_line_leaves_the_edge_before_its_middle(tmp_path, side, line):
    """Nét dài 40, mép chỉ có ở 15 mm đầu: vẫn vát đủ 15 mm, theo cả 2 chiều vẽ."""
    vat = "vat C1" + (" BOT" if side == "B" else "")
    got = _removed(tmp_path, (vat, line), (f"{side}2", SLOT), ("THR", SQUARE))
    assert got == pytest.approx([15 * 0.5] * 3, abs=0.02)


def test_line_drawn_beside_the_edge(tmp_path):
    """Nét vẽ lệch 0.3 ra ngoài mép (trong rãnh) cũng vậy: vát còn C0.7 trên đúng 15 mm có mép."""
    got = _removed(tmp_path, ("vat C1", [(0, 10.3), (40, 10.3)]), ("F2", SLOT), ("THR", SQUARE))
    assert got == pytest.approx([15 * 0.7 ** 2 / 2] * 3, abs=0.02)


def test_chamfer_runs_out_past_a_slanted_wall(tmp_path):
    """Thành lỗ nghiêng: tim dao đã ra khỏi mép nhưng dao còn chạm vật liệu, vát hết tới thành, không chừa mũi nhọn."""
    got = _removed(tmp_path, ("vat C1", [(0, 10), (40, 10)]), ("F2", SLOT), ("THR", SLANT))
    assert got == pytest.approx([15 * 0.5 + 1 / 6] * 3, abs=0.02)


def test_lower_edge_runs_out_too(tmp_path):
    """Mép nằm trên bậc F0.2 (còn vát C0.8) cũng vát hết tới thành nghiêng."""
    got = _removed(tmp_path, ("VAT C1", [(0, 10), (8, 10), (40, 10)]), ("F2", SLOT), ("THR", SLANT),
                   ("F0.2", [(8, -1), (41, -1), (41, 10), (8, 10)]))
    want = 8 * 0.5 + 7 * 0.8 ** 2 / 2 + 0.8 ** 3 / 6
    assert got == pytest.approx([want] * 3, abs=0.03)


def test_pocket_outline_layer_runs_out_too(tmp_path):
    """Vát ghi chung tên layer phay ('F2 vat C1'): mép trên y = 30 trọn 40 mm, mép dưới tới hết thành nghiêng."""
    plain = _model(tmp_path, ("F2", SLOT), ("THR", SLANT))
    both = _model(tmp_path, ("F2 vat C1", SLOT), ("THR", SLANT))
    want = 40 * 0.5 + 15 * 0.5 + 1 / 6
    for c in (0.0, 0.05):
        assert mesh_volume(*build_solid(plain, c)[:2]) - mesh_volume(*build_solid(both, c)[:2]) == pytest.approx(want, abs=0.03)
    assert shape_volume(build_step_shape(plain)) - shape_volume(build_step_shape(both)) == pytest.approx(want, abs=0.03)


def test_line_runs_on_into_the_plate(tmp_path):
    """Nét kéo quá góc lỗ vào giữa mặt phôi: chỉ vát phần mép lỗ, không xẻ rãnh vào mặt phôi."""
    hole = [(10, 10), (30, 10), (30, 30), (10, 30)]
    got = _removed(tmp_path, ("vat C1", [(10, 30), (39, 30)]), ("THR", hole))
    assert got == pytest.approx([20 * 0.5] * 3, abs=0.02)


def _run(m):
    (name, rule), = m.chamfer_rules()
    pts, = m.open_paths[name]
    ps, normals = chamfer_path(m, pts, path_rule(m, pts, rule))
    return pts, ps, normals


def test_run_out_stops_when_cutter_is_clear(tmp_path):
    """Dao hết chạm vật liệu thì dừng: không vát tiếp trong khoảng trống (STEP phải cắt thừa hàng trăm khối).
    Thành cửa sổ cách nét đúng bằng C chỉ là dao sượt qua, không tính là còn chạm."""
    for hole in (SQUARE, [(15, -1), (41, -1), (41, 20), (15, 20), (15, 9), (40, 9), (40, 8), (15, 8)]):
        _, ps, normals = _run(_model(tmp_path, ("F2", SLOT), ("THR", hole), ("vat C1", [(0, 10), (40, 10)])))
        cut = [np.linalg.norm(b - a) for a, b, n in zip(ps[:-1], ps[1:], normals) if n is not None]
        assert len(cut) == 1 and 15 < cut[0] < 15.2


def test_run_out_does_not_follow_a_parallel_wall(tmp_path):
    """Cửa sổ rộng hơn rãnh 0.5 mm suốt 25 mm: mép cửa sổ không phải mép của nét, chỉ dọn đầu mép (3 lần C)."""
    window = [(15, 9.5), (41, 9.5), (41, 20), (15, 20)]
    _, ps, normals = _run(_model(tmp_path, ("F2 vat C1", SLOT), ("THR", window)))
    low = sum(np.linalg.norm(b - a) for a, b, n in zip(ps[:-1], ps[1:], normals) if n is not None and n[1] < -0.9)
    assert low == pytest.approx(1 + 15 + 3, abs=1.05)            # nét rãnh thò ra ngoài phôi 1 mm


def test_circle_drawn_exactly_one_mm_off(tmp_path):
    """Nét vát tròn lệch đúng 1 mm so với lỗ (mức tối đa): vát trọn vòng, không mất vài mảnh vì sai số chia cung."""
    doc = ezdxf.new("R2018", units=4)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (40, 0), (40, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
    msp.add_circle((20, 20), 4.0005, dxfattribs={"layer": "THR"})
    msp.add_circle((20, 20), 3, dxfattribs={"layer": "vat C2"})
    doc.saveas(tmp_path / "a.dxf")
    _, _, normals = _run(JigModel(str(tmp_path / "a.dxf")))
    assert all(n is not None for n in normals)


def test_arc_stays_an_arc(tmp_path):
    """Nét vát tròn bị cửa sổ cắt ngang: mọi điểm vẫn nằm trên đường tròn gốc, STEP giữ được mặt côn thật."""
    doc = ezdxf.new("R2018", units=4)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (40, 0), (40, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
    for layer in ("F2", "vat C1"):
        msp.add_circle((20, 20), 12, dxfattribs={"layer": layer})
    msp.add_lwpolyline([(-1, 16.3), (41, 16.3), (41, 23.1), (-1, 23.1)], close=True, dxfattribs={"layer": "THR"})
    doc.saveas(tmp_path / "a.dxf")
    _, ps, normals = _run(JigModel(str(tmp_path / "a.dxf")))
    assert any(n is None for n in normals)
    assert np.hypot(*(ps - (20, 20)).T) == pytest.approx(12, abs=4e-3)          # ngưỡng nhận cung của _seg_circles


def test_whole_edge_is_not_cut_into_pieces(tmp_path):
    """Nét nằm trọn trên mép, có hốc khác nằm sát: không sinh thêm điểm trên mặt vát phẳng."""
    m = _model(tmp_path, ("F2", SLOT), ("F1", [(5, 5), (12, 5), (12, 9.5), (5, 9.5)]), ("vat C1", [(0, 10), (40, 10)]))
    pts, ps, normals = _run(m)
    assert np.allclose(ps, pts) and np.allclose(normals, [(0, -1)])


def test_ring_closed_by_the_last_cutter(tmp_path, monkeypatch):
    """OpenCascade trừ lần lượt quanh 1 vòng thì lặng lẽ bỏ sót khối khép vòng: bước vá phải trừ trọn cả nét 1 lượt."""
    from jig2d3d.core import step
    hole = [(10, 10), (30, 10), (30, 30), (10, 30)]
    m = _model(tmp_path, ("THR", hole), ("F0.2", [(25, -1), (41, -1), (41, 41), (25, 41)]), ("vat C1", hole))
    right = shape_volume(build_step_shape(m))
    apart, seen = step._apart, []
    monkeypatch.setattr(step, "_apart", lambda tools: (seen.append(1), apart(tools if len(seen) == 1 else tools[:-1]))[1])
    monkeypatch.setattr(step, "_cut_each", lambda o, shape, tools, fuzzy=0.0: shape)
    log = []
    assert shape_volume(build_step_shape(m, log.append)) == pytest.approx(right, abs=0.01)
    assert len(seen) > 1 and not [t for t in log if "khác" in t or "thay bằng" in t]
