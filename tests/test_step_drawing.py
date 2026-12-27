"""File 3D -> bản vẽ 2D: dựng 3D lại từ bản vẽ xuất ra phải đúng khối ban đầu."""
import math

import ezdxf
import numpy as np
import pytest

from jig2d3d.core.model import JigModel
from jig2d3d.core.step import build_step_shape, save_step, shape_volume
from jig2d3d.core.step_drawing import fit_loop, simplify_loop, step_to_drawing
from jig2d3d.core.step_loops import EDGE_OVER, _links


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
        rect(msp, 4, 4, 96, 76, "F2")
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    assert "F2" in b.layers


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
    bulges = [p[2] for p in r.get_points("xyb") if abs(p[2]) > 1e-9]
    assert len(r) == 5 and bulges == pytest.approx([math.tan(math.pi / 8)])     # góc vẽ thêm bo R1 cho dao phi 2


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


def used(model):
    return {n for n, info in model.layers.items() if info.count}


def rounded(msp, x0, y0, x1, y1, layer, r=2.0):
    k = math.tan(math.pi / 8)
    msp.add_lwpolyline([(x0 + r, y0, 0), (x1 - r, y0, k), (x1, y0 + r, 0), (x1, y1 - r, k), (x1 - r, y1, 0),
                        (x0 + r, y1, k), (x0, y1 - r, 0), (x0, y0 + r, k)], format="xyb", close=True,
                       dxfattribs={"layer": layer})


def test_pocket_split_by_a_slot_is_drawn_as_one_loop(tmp_path):
    """Hốc bị rãnh thủng cắt đôi -> vẽ lại đúng 1 nét chữ nhật bo góc, không phải 2 mảnh."""
    def draw(msp):
        rect(msp, 0, 0, 100, 80, "PHOI 8")
        rounded(msp, 20, 20, 80, 50, "F2")
        rounded(msp, 40, 10, 55, 70, "THR")
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    [one] = entities(b, "F2")
    assert len(one) == 8


def test_pocket_corner_eaten_by_a_hole_gets_the_same_radius(tmp_path):
    def draw(msp):
        rect(msp, 0, 0, 100, 80, "PHOI 8")
        rounded(msp, 20, 20, 60, 50, "F2")
        msp.add_circle((60, 50), 8, dxfattribs={"layer": "THR"})
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    [one] = entities(b, "F2")
    bulges = [p[2] for p in one.get_points("xyb") if abs(p[2]) > 1e-9]
    assert len(one) == 8 and bulges == pytest.approx([math.tan(math.pi / 8)] * 4, abs=1e-4)


def test_pocket_open_at_the_plate_edge_runs_past_it(tmp_path):
    """Hạ bậc sát mép phôi: nét phải vượt ra ngoài phôi để dao ăn hết mép."""
    def draw(msp):
        rounded(msp, 0, 0, 100, 80, "PHOI 8", 5)
        rect(msp, -3, 70, 103, 83, "B3")
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    [band] = entities(b, "B3")
    xs, ys = zip(*((p[0], p[1]) for p in band.get_points("xy")))
    assert (min(xs), max(xs)) == pytest.approx((-EDGE_OVER, 100 + EDGE_OVER))
    assert (min(ys), max(ys)) == pytest.approx((70, 80 + EDGE_OVER))


def test_chamfer_across_a_shallow_step_is_one_layer(tmp_path):
    """Vát C1 quanh lỗ, 1 cạnh nằm trên bậc 0.2: 1 đường dao, không đẻ thêm layer 'VAT 0.2+C0.8'."""
    def draw(msp):
        rect(msp, 0, 0, 100, 80, "PHOI 6")
        rounded(msp, 40, 10, 90, 70, "F0.2")
        rounded(msp, 20, 25, 60, 55, "THR")
        rounded(msp, 20, 25, 60, 55, "VAT C1")
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    assert used(b) == {"PHOI 6", "F0.2", "THR vat C1"}
    assert len(entities(b, "F0.2")) == 1


def test_plate_edge_chamfer_goes_into_the_plate_layer(tmp_path):
    def draw(msp):
        rounded(msp, 0, 0, 80, 60, "PHOI 6 vat C0.5", 5)
        rounded(msp, 20, 20, 50, 40, "F2")
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    assert used(b) == {"PHOI 6 vat C0.5", "F2"}


def test_only_some_holes_chamfered_share_one_thr_layer(tmp_path):
    """Lỗ vát 2 mặt nằm lẫn lỗ thường: mọi lỗ ở 1 layer THR, mỗi cỡ vát 1 layer VAT."""
    def draw(msp):
        rect(msp, 0, 0, 100, 60, "PHOI 6")
        for x, kinds in ((20, ("THR", "VAT C1", "VAT C1 BOT")), (50, ("THR",)), (80, ("THR", "VAT C1"))):
            for name in kinds:
                msp.add_circle((x, 30), 6, dxfattribs={"layer": name})
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    assert used(b) == {"PHOI 6", "THR", "VAT C1", "VAT C1 BOT"}
    assert len(entities(b, "THR")) == 3


def letters(msp, layer, x=20.0, y=10.0):
    """Chữ 'L', 'I' nét 0.4 mm và 1 hình đặc bo tròn (chữ 'O' bị khoét cả ruột) cùng hàng."""
    msp.add_lwpolyline([(x, y), (x + 2, y), (x + 2, y + .4), (x + .4, y + .4), (x + .4, y + 4), (x, y + 4)], close=True,
                       dxfattribs={"layer": layer})
    rect(msp, x + 3, y, x + 3.4, y + 4, layer)
    msp.add_lwpolyline([(x + 5, y + 1, 1), (x + 7, y + 1, 0), (x + 7, y + 3, 1), (x + 5, y + 3, 0)], format="xyb",
                       close=True, dxfattribs={"layer": layer})


def test_engraved_text_and_arrow_go_to_the_laser_layer(tmp_path):
    def draw(msp):
        rect(msp, 0, 0, 100, 60, "PHOI 6")
        letters(msp, "F0.3")
        rounded(msp, 40, 30, 80, 50, "F0.3")                           # hốc nông thật cùng độ sâu
        msp.add_lwpolyline([(40, 9), (55, 9), (55, 7), (65, 10.5), (55, 14), (55, 12), (40, 12)], close=True,
                           dxfattribs={"layer": "F0.08"})
    _, b, _, _ = round_trip(tmp_path, draw)
    assert used(b) == {"PHOI 6", "F0.3", "LASER"}
    assert len(entities(b, "F0.3")) == 1 and len(entities(b, "LASER")) == 4


def test_narrow_real_pocket_is_not_text(tmp_path):
    """Rãnh sâu hoặc rãnh hẹp 2 đầu tròn vẫn là phay, không phải chữ."""
    def draw(msp):
        rect(msp, 0, 0, 100, 60, "PHOI 6")
        rounded(msp, 20, 20, 60, 20.8, "F0.3", 0.4)
        rect(msp, 20, 40, 60, 40.8, "F2")
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    assert used(b) == {"PHOI 6", "F0.3", "F2"}


@pytest.mark.parametrize("room, radius", [(3.0, 1.0), (0.8, 0.75), (0.5, None)])
def test_new_corner_prefers_the_2mm_tool(room, radius):
    """Góc vẽ thêm: bo R1 (dao phi 2), không đủ chỗ thì R0.75 (phi 1.5), vẫn không đủ mới để nhọn."""
    a, b = ("L", (0.0, 0.0), (10 - room, 0.0)), ("L", (10.0, room), (10.0, 10.0))
    best = min((o for o in _links(a, b, 1.0) if o[0] < 5), key=lambda o: o[0])[1]
    assert [s[2] for s in best if s[0] == "A"] == ([radius] if radius else [])


def test_spots_too_narrow_for_the_tools_are_reported(tmp_path):
    doc = ezdxf.new("R2018", units=4)
    msp = doc.modelspace()
    rect(msp, 0, 0, 100, 60, "PHOI 6")
    rounded(msp, 10, 10, 30, 30, "F2", 0.8)                            # Ø1.5 vào được, Ø2 thì không
    rounded(msp, 40, 10, 60, 30, "THR", 2)
    rect(msp, 70, 10, 90, 30, "B1")
    src, step = str(tmp_path / "goc.dxf"), str(tmp_path / "A.step")
    doc.saveas(src)
    save_step(step, build_step_shape(JigModel(src)), "A")
    [part], _ = step_to_drawing([step], str(tmp_path / "ra.dxf"))
    assert part.tight == {"F2": [4, 0], "B1": [4, 4]}
