"""File 3D -> bản vẽ 2D: dựng 3D lại từ bản vẽ xuất ra phải đúng khối ban đầu."""
import math

import ezdxf
import ezdxf.path
import numpy as np
import pytest
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from jig2d3d.core.model import JigModel
from jig2d3d.core.solid import build_solid, mesh_volume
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
    assert b.doc.layers.get("THR vat 2+C1 BOT").color == 6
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
    assert len(band) == 4                                              # góc ngoài phôi để vuông, không bo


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
    assert b.doc.layers.get("THR").color == 6                          # màu người dùng chọn cho lỗ thủng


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


def blend(msp, shapes, r, layer):
    """Hợp các hình, chỗ giáp nhau lượn tròn bán kính r (như file 3D của khách)."""
    whole = unary_union(shapes).buffer(r, quad_segs=16).buffer(-r, quad_segs=16)
    msp.add_lwpolyline(list(whole.exterior.coords)[:-1], close=True, dxfattribs={"layer": layer})


def soft(x0, y0, x1, y1, r):
    return box(x0 + r, y0 + r, x1 - r, y1 - r).buffer(r, quad_segs=16)


def rounded_cut(msp, x0, y0, x1, y1, xa, xb, layer, r=2.0):
    """Như rounded, thêm đỉnh ở chỗ rãnh cắt cạnh dưới (đoạn vát có điểm giữa rơi vào rãnh thì không được vát)."""
    k = math.tan(math.pi / 8)
    msp.add_lwpolyline([(x0 + r, y0, 0), (xa, y0, 0), (xb, y0, 0), (x1 - r, y0, k), (x1, y0 + r, 0), (x1, y1 - r, k),
                        (x1 - r, y1, 0), (x0 + r, y1, k), (x0, y1 - r, 0), (x0, y0 + r, k)], format="xyb", close=True,
                       dxfattribs={"layer": layer})


def test_pocket_edge_goes_straight_across_a_blended_hole(tmp_path):
    """Mép hốc lượn R0.5 ra gặp lỗ: vẽ thẳng qua lỗ, không gãy khúc theo góc lượn."""
    def draw(msp):
        rect(msp, 0, 0, 100, 80, "PHOI 8")
        blend(msp, [soft(20, 20, 80, 50, 2), Point(50, 18.8).buffer(1.35, 32)], 0.5, "B3")
        msp.add_circle((50, 18.8), 1.35, dxfattribs={"layer": "THR"})
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, abs=2)                              # chỉ để lại 2 mẩu góc lượn
    [one] = entities(b, "B3")
    assert len(one) == 8
    assert min(p[1] for p in one.get_points("xy")) == pytest.approx(20, abs=0.02)


def test_overlapping_through_holes_are_drawn_separately(tmp_path):
    """2 lỗ thủng chồng góc lên nhau, chỗ giáp gãy khúc: mỗi lỗ là 1 nét trọn."""
    def draw(msp):
        rect(msp, 0, 0, 80, 60, "PHOI 5")
        blend(msp, [soft(20, 20, 40, 40, 0.8), soft(39.5, 12, 48, 20.6, 0.8), box(39, 19.5, 40.5, 21)], 0.3, "THR")
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, abs=5)
    holes = entities(b, "THR")
    assert [len(h) for h in holes] == [8, 8]
    xs = sorted((min(p[0] for p in h.get_points("xy")), max(p[0] for p in h.get_points("xy"))) for h in holes)
    assert xs == [pytest.approx((20, 40), abs=0.03), pytest.approx((39.5, 48), abs=0.03)]


def test_simple_joint_between_holes_stays_one_loop(tmp_path):
    """2 lỗ nối nhau bằng góc lượn đơn (tay cầm + cửa sổ) vẫn là 1 nét như file 3D."""
    def draw(msp):
        rect(msp, 0, 0, 80, 60, "PHOI 5")
        blend(msp, [soft(10, 10, 40, 30, 2), soft(30, 25, 40, 40, 1.5)], 1.0, "THR")
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-4)
    assert len(entities(b, "THR")) == 1


def test_pocket_chamfer_follows_the_pocket_loop(tmp_path):
    """Vát quanh hốc bị rãnh thủng cắt đứt: 1 nét kín trùng đúng nét hốc."""
    def draw(msp):
        rect(msp, 0, 0, 100, 80, "PHOI 8")
        rounded(msp, 20, 20, 60, 50, "B3")
        rounded_cut(msp, 20, 20, 60, 50, 35, 45, "BOT VAT C0.5")
        rounded(msp, 35, 10, 45, 30, "THR")
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, rel=1e-5)
    [pocket], [edge] = entities(b, "B3"), entities(b, "VAT C0.5 BOT")
    corners = lambda e: {(round(p[0], 2), round(p[1], 2)) for p in e.get_points("xy")}  # noqa: E731
    assert edge.closed and corners(pocket) <= corners(edge)


def test_hole_chamfer_closes_while_a_partial_one_stays_open(tmp_path):
    """Vát mép lỗ bị rãnh cắt đứt được nối kín; vát đúng 1 cạnh của lỗ khác vẫn để hở, không vát lan sang."""
    def draw(msp):
        rect(msp, 0, 0, 120, 80, "PHOI 8")
        rounded(msp, 10, 30, 50, 60, "THR")
        rounded(msp, 25, 10, 35, 40, "THR")
        rounded_cut(msp, 10, 30, 50, 60, 25, 35, "VAT C0.5")
        rounded(msp, 70, 30, 110, 60, "THR")
        msp.add_line((75, 60), (105, 60), dxfattribs={"layer": "VAT C0.5"})
    a, b, _, _ = round_trip(tmp_path, draw)
    va, vb = (mesh_volume(*build_solid(m)[:2]) for m in (a, b))        # thể tích OpenCascade tính sai với khối này
    assert vb == pytest.approx(va, abs=0.6)
    assert not [i for i in b.issues if "tự cắt" in i.message]
    assert sorted(e.closed for e in entities(b, "VAT C0.5")) == [False, True]


def test_pocket_does_not_run_along_the_hole_when_a_flare_cannot_be_dropped(tmp_path):
    """Hốc thắt eo có góc lõm nằm trong lỗ: vẽ góc đó ra, không men theo mép lỗ (2 nét trùng nhau làm STEP hở)."""
    hole = soft(16, 24.2, 24.4, 36, 0.8)

    def draw(msp):
        rect(msp, 0, 0, 40, 50, "PHOI 6")
        blend(msp, [soft(10, 10, 30, 24, 0.5), soft(11, 24.6, 29, 40, 0.5), box(14, 23, 24, 26)], 0.2, "F2")
        msp.add_lwpolyline(list(hole.exterior.coords)[:-1], close=True, dxfattribs={"layer": "THR"})
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, abs=2)
    [one] = entities(b, "F2")
    x0, y0 = b.plate.bounds[:2]
    on_hole = [p for p in one.get_points("xy") if hole.exterior.distance(Point(p[0] - x0, p[1] - y0)) < 0.03]
    assert len(on_hole) <= 2


def outline(model, entity):
    """Nét vẽ (toạ độ bản vẽ gốc) dưới dạng vùng của shapely."""
    x0, y0 = model.plate.bounds[:2]
    pts = [(p.x - x0, p.y - y0) for p in ezdxf.path.make_path(entity).flattening(0.01)]
    return Polygon(pts)


def radii(entity):
    """Bán kính các cung của nét, làm tròn 0.01."""
    rows = list(entity.get_points("xyb"))
    return [round(math.dist(p[:2], q[:2]) * (1 + p[2] ** 2) / (4 * abs(p[2])), 2)
            for p, q in zip(rows, rows[1:] + rows[:1]) if abs(p[2]) > 1e-6]


def bent(msp, layer, corners):
    """Nét kín theo các đỉnh (x, y, bán kính bo), bo bằng cung thật."""
    rows = []
    for k, (x, y, r) in enumerate(corners):
        p, x0, q = (np.array(corners[i][:2], float) for i in (k - 1, k, (k + 1) % len(corners)))
        u, v = (x0 - p) / np.linalg.norm(x0 - p), (q - x0) / np.linalg.norm(q - x0)
        turn = math.atan2(u[0] * v[1] - u[1] * v[0], u @ v)
        back = r * math.tan(abs(turn) / 2)
        rows += [(*(x0 - u * back), math.tan(turn / 4)), (*(x0 + v * back), 0)]
    msp.add_lwpolyline(rows, format="xyb", close=True, dxfattribs={"layer": layer})


def square(x0, y0, x1, y1, r):
    return [(x0, y0, r), (x1, y0, r), (x1, y1, r), (x0, y1, r)]


def test_thin_tongue_cut_by_a_hole_keeps_its_round_tip(tmp_path):
    """Lưỡi vật liệu mỏng giữa 2 ô bị lỗ cắt mất đầu: vẽ lại đầu lưỡi như file 3D, không kéo thành mũi nhọn dài."""
    # phía trên lưỡi, góc bo R0.6 của ô nối thẳng vào góc lượn R0.2 của đầu lưỡi (chưa quay đủ 90°)
    cy = 15.65 - math.sqrt(0.8 ** 2 - 0.13 ** 2)                       # tâm góc lượn (10.8, cy), tâm góc bo (10.93, 15.65)
    t = math.acos(0.13 / 0.8)
    part, q = math.tan(t / 4), math.tan(math.pi / 8)
    cell = [(10.62, 9.53, 0), (15.23, 9.53, q), (15.83, 10.13, 0), (15.83, 18.15, q), (15.23, 18.75, 0), (10.93, 18.75, q),
            (10.33, 18.15, 0), (10.33, 15.65, part), (10.93 - 0.6 * math.cos(t), 15.65 - 0.6 * math.sin(t), -part),
            (11, cy, 0), (11, 14.77, -q), (10.8, 14.57, 0), (10.62, 14.57, q), (10.02, 13.97, 0), (10.02, 10.13, q)]

    def draw(msp):
        rect(msp, 0, 0, 40, 30, "PHOI 5")
        msp.add_lwpolyline(cell, format="xyb", close=True, dxfattribs={"layer": "F2.2"})
        bent(msp, "THR", square(10.89, 14.36, 14.99, 18.46, 0.8))
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, abs=0.3)
    [one] = entities(b, "F2.2")
    assert not outline(b, one).exterior.intersects(box(11.1, 14, 15.5, 16.5))
    assert set(radii(one)) == {0.2, 0.6}                               # góc thật giữ nguyên, không tự nới


def test_hole_joined_to_a_front_and_back_pocket_crossing_stays_plain(tmp_path):
    """Hốc F2.2 gặp hốc B3 (tự thủng) ngay cạnh ô thủng: THR chỉ là ô vuông, không ôm theo chỗ tự thủng."""
    def draw(msp):
        rect(msp, 0, 0, 50, 40, "PHOI 5")
        bent(msp, "F2.2", square(20, 10, 26, 19, .6))
        bent(msp, "B3", [(11, 16.9, 2), (20.6, 16.9, 1), (20.6, 14.6, .8), (24.7, 14.6, .8), (24.7, 18.7, .8),
                         (21.6, 18.7, 1), (21.6, 30, 2), (11, 30, 2)])     # góc lượn R1 ở chỗ giáp ô thủng
        bent(msp, "THR", square(20.6, 14.6, 24.7, 18.7, 0.8))
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, abs=3)                              # để lại vài mẩu góc lượn
    [one] = entities(b, "THR")
    assert len(one) == 8 and outline(b, one).symmetric_difference(soft(20.6, 14.6, 24.7, 18.7, 0.8)).area < 0.05


def test_pocket_reaches_into_the_window_it_opens_to(tmp_path):
    """Góc hốc F2.2 thông sang cửa sổ qua 1 khe hẹp (mặt sau đã phay B3): F2.2 thò qua khe, THR là 2 nét trọn."""
    def draw(msp):
        rect(msp, 0, 0, 50, 40, "PHOI 5")
        bent(msp, "F2.2", [(20, 10, .6), (26, 10, .6), (26, 18.9, 1), (34, 18.9, 1), (34, 28, 1), (25.5, 28, 1),
                           (25.5, 19, 1), (20, 19, .6)])
        bent(msp, "B3", [(20.6, 14.6, .8), (24.7, 14.6, .8), (24.7, 16.9, 1), (36, 16.9, 2), (36, 30, 2), (23.5, 30, 2),
                         (23.5, 18.7, 1), (20.6, 18.7, .8)])
        bent(msp, "THR", square(20.6, 14.6, 24.7, 18.7, 0.8))
        bent(msp, "THR", square(25.5, 18.9, 34, 28, 1))
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, abs=4)
    [pocket] = entities(b, "F2.2")
    assert sorted(len(e) for e in entities(b, "THR")) == [8, 8]
    inside = outline(b, pocket).intersection(box(25.5, 18.9, 34, 28))
    assert inside.area > 3 and max(radii(pocket)) == 1.0               # thò hẳn vào cửa sổ, dao Ø2 quay đầu được
    assert not [i for i in b.issues if "tự cắt" in i.message]


def test_pocket_corner_lost_in_a_window_is_not_a_triangle(tmp_path):
    """2 mép hốc lượn R2 ra gặp cửa sổ: kéo thẳng 2 mép tới góc vuông, không nối chéo theo hướng góc lượn."""
    def draw(msp):
        rect(msp, 0, 0, 50, 40, "PHOI 6")
        bent(msp, "B3", [(4, 5, 2), (23.5, 5, 2), (23.5, 20, 2), (30, 20, 1), (30, 30, 1), (20, 30, 1), (20, 25.5, 2),
                         (4, 25.5, 2)])
        bent(msp, "THR", square(4, 5, 24, 26, 2))
    _, b, va, vb = round_trip(tmp_path, draw)
    assert vb == pytest.approx(va, abs=3)
    [one] = entities(b, "B3")
    assert len(one) == 8
    assert outline(b, one).bounds == pytest.approx((20, 20, 30, 30), abs=0.02)
