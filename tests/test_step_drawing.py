"""File 3D -> bản vẽ 2D: dựng 3D lại từ bản vẽ xuất ra phải đúng khối ban đầu."""
import math

import ezdxf
import numpy as np
import pytest

from jig2d3d.core.model import JigModel
from jig2d3d.core.step import build_step_shape, save_step, shape_volume
from jig2d3d.core.step_drawing import fit_loop, simplify_loop, step_to_drawing


def rect(msp, x0, y0, x1, y1, layer):
    msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})


def round_trip(tmp_path, draw):
    """DXF gốc -> STEP -> DXF xuất ngược. Trả về (model gốc, model mới, thể tích gốc, thể tích mới)."""
    doc = ezdxf.new("R2018", units=4)
    draw(doc.modelspace())
    src = str(tmp_path / "goc.dxf")
    doc.saveas(src)
    a = JigModel(src)
    shape = build_step_shape(a)
    step = str(tmp_path / "CT-01.step")
    save_step(step, shape, "CT-01")
    out = str(tmp_path / "nguoc.dxf")
    step_to_drawing([step], out)
    b = JigModel(out)
    return a, b, shape_volume(shape), shape_volume(build_step_shape(b))


def entities(model, layer):
    return [e for e in model.doc.modelspace() if e.dxf.layer == layer]


def test_depths_circles_and_through_holes(tmp_path):
    def draw(msp):
        rect(msp, 0, 0, 100, 80, "PHOI 8")
        msp.add_circle((25, 25), 12, dxfattribs={"layer": "F2"})       # hốc nông chứa hốc sâu
        msp.add_circle((25, 25), 6, dxfattribs={"layer": "F5"})
        rect(msp, 50, 10, 90, 40, "F2")                                # cùng sâu -> cùng layer
        msp.add_circle((25, 60), 4, dxfattribs={"layer": "THR"})
        rect(msp, 50, 50, 90, 70, "B3")
    a, b, va, vb = round_trip(tmp_path, draw)
    assert not b.errors
    assert vb == pytest.approx(va, rel=1e-5)
    assert {n for n in b.layers if b.layers[n].count} == {"PHOI 8", "F2", "F5", "B3", "THR"}
    assert len(entities(b, "F2")) == 2
    assert [e.dxftype() for e in entities(b, "F5")] == ["CIRCLE"]
    assert [e.dxftype() for e in entities(b, "THR")] == ["CIRCLE"]
    assert entities(b, "F5")[0].dxf.radius == pytest.approx(6)


def test_islands_and_lowered_step(tmp_path):
    def draw(msp):
        rect(msp, 0, 0, 120, 80, "PHOI 8")
        rect(msp, 10, 10, 60, 70, "F4")
        msp.add_circle((35, 40), 8, dxfattribs={"layer": "F4"})        # đảo cao bằng mặt phôi
        rect(msp, 70, 10, 110, 70, "F5")
        rect(msp, 80, 30, 100, 50, "F2")                               # bậc nông trong hốc sâu
    a, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    x0, y0 = a.plate.bounds[:2]
    for x, y in ((35, 40), (15, 15), (90, 40), (75, 15)):
        assert b.depth_at(x - x0, y - y0) == pytest.approx(a.depth_at(x, y))


def test_rim_pocket(tmp_path):
    def draw(msp):
        rect(msp, 0, 0, 100, 80, "PHOI 6")
        rect(msp, 4, 4, 96, 76, "F2")                                  # nét viền: phay dải ngoài
        rect(msp, 30, 30, 60, 50, "F3")
    _, _, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)


def test_large_pocket_near_edge_stays_inside(tmp_path):
    def draw(msp):
        rect(msp, 0, 0, 100, 80, "PHOI 6")
        rect(msp, 4, 4, 96, 76, "F2 TRONG")
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    assert "F2 TRONG" in b.layers


def test_chamfer_becomes_vat_layer(tmp_path):
    def draw(msp):
        rect(msp, 0, 0, 60, 60, "PHOI 6")
        msp.add_circle((30, 30), 10, dxfattribs={"layer": "THR"})
        msp.add_circle((30, 30), 10, dxfattribs={"layer": "VAT C1"})
    _, b, va, vb = round_trip(tmp_path, draw)
    assert "THR vat C1" in b.layers
    assert vb == pytest.approx(va, rel=1e-5)


@pytest.mark.parametrize("side", ["F", "B"])
def test_chamfer_is_merged_into_mill_layer(tmp_path, side):
    def draw(msp):
        rect(msp, 0, 0, 90, 60, "PHOI 6")
        rect(msp, 10, 10, 40, 40, f"{side}2 vat C1")
        msp.add_circle((65, 30), 8, dxfattribs={"layer": f"{side}2"})      # cùng sâu, không vát
    _, b, va, vb = round_trip(tmp_path, draw)
    used = {n for n in b.layers if b.layers[n].count}
    assert used == {"PHOI 6", f"{side}2", f"{side}2 vat C1"}
    assert vb == pytest.approx(va, rel=1e-5)


def test_chamfer_stays_separate_when_island_is_not_chamfered(tmp_path):
    def draw(msp):
        rect(msp, 0, 0, 80, 80, "PHOI 6")
        rect(msp, 10, 10, 70, 70, "B2")
        msp.add_circle((40, 40), 10, dxfattribs={"layer": "B2"})           # đảo
        rect(msp, 10, 10, 70, 70, "BOT VAT C1")
    _, b, va, vb = round_trip(tmp_path, draw)
    assert {"B2", "VAT C1 BOT"} <= {n for n in b.layers if b.layers[n].count}
    assert vb == pytest.approx(va, rel=1e-5)


def test_countersink_in_pocket_keeps_depth_in_thr_name(tmp_path):
    def draw(msp):
        rect(msp, 0, 0, 60, 60, "PHOI 6")
        msp.add_circle((30, 30), 20, dxfattribs={"layer": "B2"})
        msp.add_circle((30, 30), 8, dxfattribs={"layer": "THR vat 2+C1 BOT"})
    _, b, va, vb = round_trip(tmp_path, draw)
    assert "THR vat 2+C1 BOT" in b.layers
    assert vb == pytest.approx(va, rel=1e-4)
    assert not [i for i in b.issues if "THR" in i.layer]


def test_faceted_circle_is_restored(tmp_path):
    """File 3D chia đường tròn thành nhiều đoạn thẳng -> bản vẽ xuất ra là đường tròn thật."""
    def draw(msp):
        rect(msp, 0, 0, 60, 60, "PHOI 6")
        t = np.linspace(0, 2 * math.pi, 72, endpoint=False)
        msp.add_lwpolyline([(30 + 10 * math.cos(a), 30 + 10 * math.sin(a)) for a in t], close=True,
                           dxfattribs={"layer": "F3"})
    _, b, _, _ = round_trip(tmp_path, draw)
    [c] = entities(b, "F3")
    assert c.dxftype() == "CIRCLE" and c.dxf.radius == pytest.approx(10, abs=0.02)


def test_rounded_slot_keeps_arcs(tmp_path):
    def draw(msp):
        rect(msp, 0, 0, 80, 40, "PHOI 6")
        msp.add_lwpolyline([(20, 10, 0), (60, 10, 1), (60, 30, 0), (20, 30, 1)], format="xyb", close=True,
                           dxfattribs={"layer": "F3"})
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    [slot] = entities(b, "F3")
    assert sum(1 for *_, bulge in slot.get_points("xyb") if abs(bulge) > 0.1) >= 2


@pytest.mark.parametrize("sides", [4, 6, 8])
def test_real_polygons_are_not_turned_into_circles(sides):
    p = [(10 * math.cos(2 * math.pi * i / sides), 10 * math.sin(2 * math.pi * i / sides)) for i in range(sides)]
    segs = [("L", p[i], p[(i + 1) % sides]) for i in range(sides)]
    assert [s[0] for s in simplify_loop(segs)] == ["L"] * sides


def test_shallow_circles_cut_by_deeper_pocket_become_full_circles(tmp_path):
    """Phần tròn nông bị hốc sâu cắt mất -> vẽ lại đủ đường tròn (dao phay được, khối không đổi)."""
    def draw(msp):
        rect(msp, 0, 0, 100, 100, "PHOI 8")
        r, k = 8, math.tan(math.pi / 8)                                # hốc sâu chữ nhật bo góc
        msp.add_lwpolyline([(28, 20, 0), (62, 20, k), (62 + r, 28, 0), (70, 72, k), (62, 80, 0),
                            (28, 80, k), (20, 72, 0), (20, 28, k)], format="xyb", close=True,
                           dxfattribs={"layer": "F5"})
        msp.add_circle((20, 65), 8, dxfattribs={"layer": "F2"})        # vắt qua cạnh trái
        msp.add_circle((68, 70), 8, dxfattribs={"layer": "F2"})        # vắt qua góc bo
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    found = entities(b, "F2")
    assert [e.dxftype() for e in found] == ["CIRCLE", "CIRCLE"]
    assert [e.dxf.radius for e in found] == pytest.approx([8, 8])


def test_shallow_rectangle_corner_is_restored(tmp_path):
    def draw(msp):
        rect(msp, 0, 0, 100, 80, "PHOI 8")
        rect(msp, 10, 10, 50, 40, "F2")
        msp.add_circle((50, 40), 12, dxfattribs={"layer": "F5"})       # nuốt mất 1 góc chữ nhật
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    [r] = entities(b, "F2")
    pts = r.get_points("xyb")
    assert len(pts) == 4 and all(abs(p[2]) < 1e-9 for p in pts)


def test_fitted_arc_must_not_cross_its_neighbour():
    """Góc bo chia đoạn, đoạn thẳng đi quá tiếp điểm một chút: cung nội suy không được phình qua nó."""
    corner = [(36 + math.cos(math.radians(a)), 19 + math.sin(math.radians(a))) for a in (67, 45, 23, 0)]
    pts = [(0, 0), (37, 0)] + corner[::-1] + [(35.866, 20), (0, 20)]
    loop = fit_loop([("L", p, q) for p, q in zip(pts, pts[1:] + pts[:1])])
    assert loop.valid()
    assert loop.polygon().area == pytest.approx(37 * 20, abs=0.5)
    assert any(s[0] == "A" for s in loop.segs)


def test_long_straight_edge_is_not_bent_into_the_corner_arc():
    """Cạnh thẳng dài nối với góc bo chia đoạn: không được gộp cạnh vào cung (viền sẽ phình ra)."""
    corner = [(2 - 2 * math.sin(math.radians(a)), 2 - 2 * math.cos(math.radians(a))) for a in range(0, 91, 15)]
    pts = [(40, 0), (12, 0), (11.8, 0)] + corner + [(0, 20), (40, 20)]
    loop = fit_loop([("L", p, q) for p, q in zip(pts, pts[1:] + pts[:1])])
    assert loop.points()[:, 1].min() == pytest.approx(0, abs=0.01)
    assert any(s[0] == "A" and s[2] == pytest.approx(2, abs=0.02) for s in loop.segs)
