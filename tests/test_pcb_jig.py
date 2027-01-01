"""Jig từ PCB – dựng hốc: độ sâu, khe hở, góc bo, lật mặt, miếng chữ L, chặn xuất khi thiếu dữ liệu, tự soát lại DXF."""
import math
import os
import sys

import ezdxf
import numpy as np
import pytest
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

sys.path.insert(0, os.path.dirname(__file__))
import pcb_samples as ps  # noqa: E402

from jig2d3d.core import pcb_jig as pj  # noqa: E402
from jig2d3d.core import pcb_store as st  # noqa: E402
from jig2d3d.core.assembly import build_assembly  # noqa: E402
from jig2d3d.core.batch import find_parts, part_model  # noqa: E402
from jig2d3d.core.model import JigModel  # noqa: E402
from jig2d3d.core.pcb_board import Board, Comp, polygons  # noqa: E402
from jig2d3d.core.pcb_job import PcbJob, export, file_name  # noqa: E402
from jig2d3d.core.solid import build_solid, mesh_volume  # noqa: E402

KHO = {st.norm(c): st.Size(c, high=h) for c, h in ps.HEIGHTS.items()}


@pytest.fixture(scope="module")
def odb(tmp_path_factory):
    job = PcbJob([ps.write_odb(tmp_path_factory.mktemp("odb") / "don", "tgz")])
    job.read()
    return job


@pytest.fixture(scope="module")
def ger(tmp_path_factory):
    job = PcbJob([ps.write_gerber(tmp_path_factory.mktemp("ger") / "don")])
    job.read()
    return job


def jig_of(job, kind, kho=KHO, **kw):
    return job.make(pj.Params.of(kind, **{"pcb": 1.6, "thick": 10.0, **kw}), kho).jig


def at(jig, x, y, board=0):
    """Toạ độ trên bo đơn -> toạ độ jig."""
    ox, oy = ps.origins()[board]
    x, y = ox + x - 46, oy + y - 36
    return (jig.params.length / 2 + (-x if jig.down == "T" else x), jig.params.width / 2 + y)


def depths(path, pts):
    m = JigModel(path)
    if len(find_parts(m)) > 1:
        m = part_model(m, max(find_parts(m), key=lambda q: q.plate.area))
    return m.depths_at(np.array(pts, float), "F")


def thin_spots(jig, r):
    """Chỗ vật liệu còn lại giữa các hốc / cửa sổ mỏng hay nhọn hơn 2r."""
    zone = unary_union([k.region for k in jig.pockets] + [jig.windows])
    return [g.bounds for g in polygons(zone.buffer(r, 16).buffer(-r, 16).difference(zone.buffer(0.03))) if g.area > 0.1]


def comps_of(side):
    return {r: p for r, p in ps.PARTS.items() if p[0] == side}


# ------------------------------------------------------------------ gom chiều cao
@pytest.mark.parametrize("hs,groups", [
    ([0.5, 0.55, 1.0], [(0.5, 0.5), (0.55, 0.55), (1.0, 1.0)]),                 # 3 chiều cao thì chia đủ 3 nhóm
    ([0.3, 0.5, 0.55, 0.9, 1.4, 1.6, 1.9], [(0.3, 0.55), (0.9, 1.4), (1.6, 1.9)]),
    ([1.0], [(1.0, 1.0)]), ([0.05, 0.02], []), ([], []), ([1.201], [(1.21, 1.21)])])
def test_height_groups(hs, groups):
    assert pj.group_heights(hs, 0.5) == [pytest.approx(g) for g in groups]


def test_groups_never_spread_more_than_allowed():
    rng = np.random.default_rng(5)
    for _ in range(200):
        hs = rng.uniform(0.1, 6, rng.integers(1, 40)).round(3)
        gs = pj.group_heights(hs, 0.5)
        assert all(b - a <= 0.5 + 1e-9 for a, b in gs)
        assert all(any(a - 0.011 <= h <= b + 1e-9 for a, b in gs) for h in hs)


# ------------------------------------------------------------------ jig in thiếc
@pytest.mark.parametrize("source", ["odb", "ger"])
def test_print_jig(request, source, tmp_path):
    """Mặt BOT (ít linh kiện) úp xuống, hốc chung sâu 5, khe ngang 3; L1 cao 4.8 thì hốc riêng 5.3; chân J1 khoét thủng."""
    jig = jig_of(request.getfixturevalue(source), pj.PRINT)
    assert jig.down == "B" and not jig.errors
    assert [(k.depth, k.count) for k in jig.pockets] == [(5.0, 20), (5.3, 4)]
    path = str(tmp_path / file_name(jig))
    assert export(jig, path) == []
    names = list(JigModel(path).layers)
    assert {"PHOI 10", "F5", "F5.3", "THR", "BOT_SMD", "BOARD_OUTLINE"} <= set(names)
    assert [i.message for i in JigModel(path, min_corner_r=1.9).issues] == []           # bản vẽ sạch: không nét hở, góc nhỏ, thành mỏng
    for n in range(4):
        spots = [at(jig, p[1], p[2], n) for p in comps_of("B").values()]
        assert depths(path, spots).tolist() == pytest.approx([5.3 if p[6] > 4.5 else 5.0 for p in comps_of("B").values()])
        assert np.isinf(depths(path, [at(jig, *q, n) for q in ps.PINS])).all()
        # cách chân cắm (lỗ Ø1.0) 2 mm mọi phía vẫn thủng; chỗ không có gì thì còn nguyên
        ring = [at(jig, ps.PINS[0][0] + 2.45 * math.cos(a), ps.PINS[0][1] + 2.45 * math.sin(a), n) for a in np.linspace(0, 6.2, 24)]
        assert np.isinf(depths(path, ring)).all() and depths(path, [at(jig, 2, 15, n)])[0] == 0
    zone = unary_union([k.region for k in jig.pockets] + [jig.windows])
    for g, h, c in jig.items:
        assert zone.contains(g.buffer(2.975, 32)) or c.ref == "L1"


def test_pocket_keeps_the_side_gap(odb):
    """Khe ngang đo từ thân linh kiện tới thành hốc không nhỏ hơn số đã đặt, góc bo không nhỏ hơn R."""
    for kind, gap in ((pj.PRINT, 3.0), (pj.CARRIER, 2.0), (pj.CARRIER, 4.0)):
        jig = jig_of(odb, kind, gap=gap)
        for k in jig.pockets:
            zone = unary_union([q.region for q in jig.pockets if q.depth >= k.depth] + [jig.windows])
            for g, h, c in jig.items:
                if k.heights[0] - 1e-9 <= h <= k.heights[1] + 1e-9:
                    assert zone.boundary.distance(g) >= gap - 0.02 or jig.params.kind == pj.CARRIER and jig.seat.boundary.distance(g) < gap
            lost = k.region.difference(k.region.buffer(-1.97, 32).buffer(1.97, 32))
            assert max((g.area for g in polygons(lost)), default=0) < 0.02


def test_small_gap_still_clears_square_corners(odb):
    """Khe 0.3 mà góc bo R2: góc bo không được lẹm vào góc linh kiện."""
    jig = jig_of(odb, pj.CARRIER, gap=0.3)
    assert not jig.errors and not any("dưới" in i.text and "cách thành" in i.text for i in jig.issues)
    for g, h, c in jig.items:
        assert pj.covers(jig, pj._need(jig, h)).contains(g.buffer(0.2))


# ------------------------------------------------------------------ jig SMT
def test_carrier_depths(odb, tmp_path):
    """Hạ PCB để nhô 0.1: sâu hốc = (1.6 - 0.1) + cao nhất nhóm + 0.5; giữa các hốc không còn thành mỏng, mũi nhọn."""
    jig = jig_of(odb, pj.CARRIER, thick=12.0)
    assert [k.depth for k in jig.pockets] == pytest.approx([2.55, 3.35, 6.8]) and not jig.errors
    assert thin_spots(jig, 2.4) == []
    path = str(tmp_path / "x.dxf")
    assert export(jig, path) == []
    got = depths(path, [at(jig, *p[1:3]) for p in comps_of("B").values()])
    assert got == pytest.approx([{0.55: 2.55, 1.35: 3.35, 4.8: 6.8}[p[6]] for p in comps_of("B").values()])
    assert depths(path, [at(jig, 2, 15)])[0] == pytest.approx(1.5)                      # chỗ đỡ PCB
    assert jig.seat.contains(jig.board.outline) and jig.seat.area < jig.board.outline.buffer(0.5).area + 30
    assert [i.message for i in JigModel(path, min_corner_r=1.9).issues] == []


def test_carrier_volume_matches_hand_calculation(tmp_path):
    """Mạch 1 linh kiện: thể tích khối 3D dựng từ DXF phải bằng số tính tay."""
    c = Comp("U1", "B", 30, 20, body=box(25, 17, 35, 23), height=1.0)
    jig = pj.build(Board(box(0, 0, 60, 40), [c], kind="odb"), pj.Params.of(pj.CARRIER, down="B", pcb=1.6, length=100, width=80, thick=5), {},
                   "x")
    path = str(tmp_path / "x.dxf")
    assert export(jig, path) == [] and [k.depth for k in jig.pockets] == [3.0]
    v, t, _ = build_solid(JigModel(path))
    pocket = 14 * 10 - (4 - math.pi) * 4                                                # 10 × 6 nới 2, góc R2
    assert mesh_volume(v, t) == pytest.approx(100 * 80 * 5 - jig.seat.area * 1.5 - pocket * 1.5, rel=2e-4)
    assert jig.seat.area == pytest.approx(60.3 * 40.3, abs=12)                          # thêm 4 lỗ thoát góc


def test_corner_stops(odb, tmp_path):
    """Không hạ PCB: 4 miếng chữ L rời bắt ốc, mặt trên thấp hơn mặt PCB 0.1, lắp vào không chạm, đầu ốc không nhô."""
    jig = jig_of(odb, pj.CORNER)
    assert [k.depth for k in jig.pockets] == pytest.approx([1.05, 1.85, 5.3]) and len(jig.stops) == 4 and not jig.errors
    for s in jig.stops:
        assert s.shape.distance(jig.board.outline) == pytest.approx(pj.SEAT, abs=0.01)  # ôm sát PCB nhưng không chạm
        assert s.seat.buffer(1e-3).contains(s.shape) and all(s.shape.contains(Point(h).buffer(2.5)) for h in s.holes)
    path = str(tmp_path / "x.dxf")
    assert export(jig, path) == []
    m = JigModel(path)
    parts = {p.name: p for p in find_parts(m)}
    assert set(parts) == {"don", "CHAN_L"} and not part_model(m, parts["CHAN_L"]).issues
    asm = build_assembly(m)
    assert not asm.issues and sorted(p.block for p in asm.parts) == ["CHAN_L_Z1.5"] * 4 + ["JIG_BASE"]
    top = {round(p.z1, 3) for p in asm.parts if p.block != "JIG_BASE"}
    assert top == {10 + 1.6 - 0.1}                                                      # mặt PCB ở 11.6


def test_corner_stop_sizes_are_checked(odb):
    texts = lambda **kw: " ".join(i.text for i in jig_of(odb, pj.CORNER, **kw).errors)  # noqa: E731
    assert "đầu ốc" in texts(stop_thick=1.0) and "quá hẹp" in texts(stop_wide=4.0) and "ngoài phôi" in texts(length=96, width=76)
    assert "độ dày PCB" in texts(pcb=0.0)


# ------------------------------------------------------------------ lật mặt, chân cắm
def test_top_down_is_mirrored(odb, tmp_path):
    jig = jig_of(odb, pj.CARRIER, down="T", pins=False, thick=8.0)
    path = str(tmp_path / "x.dxf")
    assert jig.down == "T" and export(jig, path) == [] and "TOP_SMD" in JigModel(path).layers
    tops = comps_of("T")
    for n in range(4):
        got = depths(path, [at(jig, *p[1:3], n) for p in tops.values()])
        assert (got >= [1.5 + p[6] + 0.5 - 1e-6 for p in tops.values()]).all()
    straight = jig_of(odb, pj.CARRIER, pins=False).board.outline.bounds
    assert jig.board.outline.bounds == pytest.approx(straight)
    u1 = next(c for c in jig.board.comps if c.ref == "U1" and c.board == 0)
    assert (u1.x, u1.y) == pytest.approx(at(jig, 12, 18))


def test_lead_windows_can_be_switched_off(odb):
    assert jig_of(odb, pj.PRINT, pins=False).windows.is_empty and not jig_of(odb, pj.PRINT).windows.is_empty


def test_ring_of_leads_does_not_leave_a_loose_island():
    """Hàng chân vòng kín quanh 1 mảng jig: cắt thủng xong mảng đó rơi ra, nên phải khoét bỏ luôn và báo."""
    pins = tuple((30 + 9 * math.cos(a), 20 + 9 * math.sin(a), 1.0) for a in np.linspace(0, 2 * math.pi, 24, endpoint=False))
    board = Board(box(0, 0, 60, 40), [Comp("J1", "T", 30, 20, pins=pins, body=box(20, 10, 40, 30), height=9.0)], kind="odb")
    jig = pj.build(board, pj.Params.of(pj.PRINT), {}, "x")
    assert len(polygons(jig.windows)) == 1 and not polygons(jig.windows)[0].interiors
    assert len(polygons(jig.plate.difference(jig.windows))) == 1 and any("rơi ra" in i.text for i in jig.issues)


def test_no_thin_walls_between_neighbours():
    """2 linh kiện mà hốc cách nhau dưới 2 × R (nhôm) thì nhập làm 1, xa hơn thì để riêng."""
    for space, n in ((3.0 * 2 + 3.5, 1), (3.0 * 2 + 6.0, 2)):
        a, b = box(20, 20, 24, 24), box(24 + space, 20, 28 + space, 24)
        board = Board(box(0, 0, 80, 50), [Comp("U1", "B", 22, 22, body=a, height=1), Comp("U2", "B", 26 + space, 22, body=b, height=1)], kind="odb")
        assert len(polygons(pj.build(board, pj.Params.of(pj.PRINT, down="B"), {}, "x").pockets[0].region)) == n


def part(ref, x, y, w, h, high, side="B"):
    return Comp(ref, side, x, y, body=box(x - w / 2, y - h / 2, x + w / 2, y + h / 2), height=high)


def test_tall_part_inside_a_ring_of_low_parts(tmp_path):
    """Hốc nông bao quanh hốc sâu: nét đảo của hốc nông mà nằm gọn trong hốc sâu thì phần mềm hiểu là bậc giữ lại -> cấn."""
    ring = [part(f"R{n}", 40 + 11 * math.cos(a), 40 + 11 * math.sin(a), 1.6, 0.8, 0.5) for n, a in enumerate(np.linspace(0, 2 * math.pi, 16, endpoint=False))]
    jig = pj.build(Board(box(0, 0, 80, 80), [*ring, part("U1", 40, 40, 14, 14, 2.0)], kind="odb"), pj.Params.of(pj.CARRIER, down="B", pcb=1.0), {}, "x")
    path = str(tmp_path / "x.dxf")
    assert export(jig, path) == [] and thin_spots(jig, 2.4) == []
    c = (jig.params.length / 2, jig.params.width / 2)
    assert depths(path, [c, (c[0] + 6, c[1] + 6), (c[0] + 11, c[1])]).tolist() == pytest.approx([3.4, 3.4, 1.9])
    v, t, _ = build_solid(JigModel(path))                                               # khối 3D cũng hiểu đúng như vậy
    low = v[(np.abs(v[:, 0] - c[0]) < 3) & (np.abs(v[:, 1] - c[1]) < 3)]
    assert not len(low) or low[:, 2].max() <= 5 - 3.4 + 1e-6


@pytest.mark.parametrize("space", [4.2, 4.6, 5.5, 7.0, 9.5])
def test_pockets_of_different_depth_side_by_side(tmp_path, space):
    """Linh kiện cao và thấp cạnh nhau ở mọi khoảng cách: không cấn, không để thành mỏng hay mũi nhọn giữa 2 bậc."""
    a, b = part("C1", 30, 30, 3, 2, 1.3), part("U1", 30 + 4.5 + space, 31, 6, 6, 2.6)
    jig = pj.build(Board(box(0, 0, 80, 60), [a, b], kind="odb"), pj.Params.of(pj.CARRIER, down="B", pcb=1.0), {}, "x")
    path = str(tmp_path / "x.dxf")
    assert export(jig, path) == [] and len(jig.pockets) == 2 and thin_spots(jig, 2.4) == []
    assert not [i.message for i in JigModel(path, min_corner_r=1.9).issues]


@pytest.mark.parametrize("x,y", [(22, 1.6), (22, 0.5), (1.0, 1.0), (59, 20), (30, 39.2)])
def test_part_on_the_board_edge(tmp_path, x, y):
    """Linh kiện sát mép hoặc nhô ra khỏi PCB, góc bo lớn hơn khe hở: dao không vào hết hốc đặt PCB nhưng thân linh kiện vẫn phải được tránh."""
    jig = pj.build(Board(box(0, 0, 60, 40), [part("J1", x, y, 5, 4, 1.5), part("C1", 40, 20, 2, 1, 0.9)], kind="odb"),
                   pj.Params.of(pj.CARRIER, down="B", pcb=1.0, gap=1.5, radius=3.0, thick=8.0), {}, "x")
    assert not jig.errors and export(jig, str(tmp_path / "x.dxf")) == []


def test_union_survives_near_coincident_edges(monkeypatch):
    """Nhiều nét gần trùng nhau thì shapely có khi ném TopologyException: phải hợp lại được chứ không dừng giữa chừng."""
    from shapely.errors import GEOSException

    from jig2d3d.core import pcb_board

    def broken(_):
        raise GEOSException("TopologyException: Ring edge missing")
    monkeypatch.setattr(pcb_board, "unary_union", broken)
    assert pcb_board.union([box(0, 0, 10, 10), box(5, 0, 15, 10)]).area == pytest.approx(150, abs=1e-4)


# ------------------------------------------------------------------ thiếu dữ liệu thì chặn
def test_missing_height_blocks_export(ger):
    jig = jig_of(ger, pj.CARRIER, kho={})
    assert any("3 mã chưa có chiều cao" in i.text for i in jig.errors) and len(jig.missing) == 24
    assert jig.pockets and jig.errors[0].spots                                          # vẫn vẽ tạm cho thấy chỗ
    jig = jig_of(ger, pj.PRINT, kho={})
    assert any("4.5 mm" in i.text for i in jig.errors)
    assert not jig_of(ger, pj.PRINT, kho={}, low_ok=True).errors                        # người dùng đã kiểm là đều thấp


def test_missing_part_is_cleared_anyway(tmp_path):
    """L1 sót trong BOM lẫn pick and place: jig in vẫn khoét tránh và báo; jig SMT bắt nhập chiều cao mới cho xuất."""
    job = PcbJob([ps.write_gerber(tmp_path / "g", skip=("L1",))])
    job.read()
    jig = jig_of(job, pj.PRINT)
    warn = next(i for i in jig.issues if "SÓT" in i.text)
    assert warn.level == pj.WARNING and len(warn.spots) == 4
    path = str(tmp_path / "x.dxf")
    assert export(jig, path) == [] and depths(path, [at(jig, 10, 24, n) for n in range(4)]).tolist() == [5] * 4
    jig = jig_of(job, pj.CARRIER)
    assert any("SÓT" in i.text for i in jig.errors)
    jig = jig_of(job, pj.CARRIER, lost_height=4.8, thick=12)
    assert not jig.errors and export(jig, path) == [] and depths(path, [at(jig, 10, 24)])[0] == pytest.approx(6.8)


def test_missing_paste_layer_is_reported(tmp_path):
    job = PcbJob([ps.write_gerber(tmp_path / "g", gbp=None)])
    job.read()
    jig = jig_of(job, pj.PRINT)
    assert any("không soát được linh kiện bị sót" in i.text for i in jig.issues)
    assert any("dài × rộng" in i.text for i in jig.errors)                              # không có pad thì phải có kích thước thân
    kho = {k: st.Size(s.code, 5, 5, s.high) for k, s in KHO.items()}
    assert not jig_of(job, pj.PRINT, kho=kho).errors


def test_package_heights_ask_for_confirmation(ger):
    kho = {**KHO, **{}}
    del kho[st.norm("CL21A106")]
    kho["c0805"] = st.Size("C0805", high=0.85)
    assert any("theo loại vỏ" in i.text and "CL21A106" in i.text for i in jig_of(ger, pj.PRINT, kho=kho).issues)
    res = ger.make(pj.Params.of(pj.PRINT), kho, sure={st.norm("CL21A106")})
    assert not any("theo loại vỏ" in i.text for i in res.jig.issues)


def test_plate_problems(odb):
    texts = lambda **kw: " ".join(i.text for i in jig_of(odb, pj.CARRIER, **kw).errors)  # noqa: E731
    assert "xuyên thủng" in texts(thick=5.0) and "nhỏ hơn panel" in texts(length=90.0) and "độ dày PCB" in texts(pcb=0.0)
    length, width, _ = pj.suggest_plate(odb.board, pj.Params.of(pj.PRINT))
    assert length % 5 == 0 and width % 5 == 0 and length >= 92 + 20 and width >= 72 + 20


# ------------------------------------------------------------------ tự soát
def test_self_check_catches_a_wrong_drawing(odb, tmp_path):
    """Chốt chặn cuối: file DXF bị nông đi, bị mất nét hoặc bị dời thì check_dxf phải chỉ đúng linh kiện cấn."""
    jig = jig_of(odb, pj.PRINT)
    path, bad = str(tmp_path / "x.dxf"), str(tmp_path / "y.dxf")
    assert export(jig, path) == []
    for edit, refs in ((lambda e: e.dxf.layer == "F5.3" and setattr(e.dxf, "layer", "F4.9"), {"L1"}),
                       (lambda e: e.dxf.layer == "F5" and e.translate(4, 0, 0), None)):
        doc = ezdxf.readfile(path)
        for e in list(doc.modelspace().query("LWPOLYLINE CIRCLE")):
            edit(e)
        doc.saveas(bad)
        got = set(pj.check_dxf(bad, jig))
        assert got == refs if refs else got


def test_internal_check_catches_a_bad_pocket(odb):
    jig = jig_of(odb, pj.PRINT)
    jig.issues, jig.pockets[0].region = [], jig.pockets[0].region.difference(Point(at(jig, 30, 8)).buffer(1))
    pj._verify(jig)
    assert jig.errors and "CẤN" in jig.errors[0].text and "R5" in jig.errors[0].text


def test_outlines_have_real_arcs_and_no_crumbs(odb, tmp_path):
    jig = jig_of(odb, pj.CARRIER, thick=12.0)
    path = str(tmp_path / "x.dxf")
    pj.write_dxf(jig, path)
    for e in ezdxf.readfile(path).modelspace().query("LWPOLYLINE"):
        if e.dxf.layer.startswith(("F", "THR")):
            p = list(e.get_points("xyb"))
            assert any(abs(v[2]) > 0.05 for v in p) and all(math.dist(a[:2], b[:2]) > 0.19 for a, b in zip(p, p[1:] + p[:1]))


def test_arc_fitting_keeps_straight_edges_and_shape():
    """Cạnh thẳng dài không bị uốn theo góc bo bên cạnh, nét không lệch hình gốc, góc trong không nhỏ hơn dao."""
    shape = unary_union([box(0, 0, 30, 8), box(10, -12, 16, 12)]).buffer(-2, join_style=2).buffer(2, 16).buffer(1, 16).buffer(-1, 16)
    (loop,) = pj._loops(shape, 2.0)
    got = pj._flat(loop)
    assert got.symmetric_difference(shape).area < 0.02 * shape.length
    long = [math.dist(a[:2], b[:2]) for a, b in zip(loop, loop[1:] + loop[:1]) if abs(a[2]) < 1e-6]
    assert sum(v > 3 for v in long) >= 8
    assert isinstance(pj._loops(Point(3, 4).buffer(2.5, 32))[0][0], str)                # lỗ tròn ra đúng CIRCLE
    assert LineString([v[:2] for v in loop]).is_simple and Polygon([v[:2] for v in loop]).is_valid


def test_params_survive_saving():
    p = pj.Params.of(pj.CORNER, gap=1.5, screw="M3", pins=False)
    import json
    from dataclasses import asdict
    assert pj.Params.load(json.loads(json.dumps(asdict(p)))) == p
    q = pj.Params.load({"kind": "la", "gap": "hỏng", "radius": 3, "khong_co": 1})
    assert (q.kind, q.gap, q.radius) == (pj.PRINT, 3.0, 3)
