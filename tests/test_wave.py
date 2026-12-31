"""Mô phỏng hàn sóng: tìm cửa hàn, đặt PCB, tính mặt thiếc, ghi và chạy case CFD."""
import os

import manifold3d as m3
import numpy as np
import pytest

from jig2d3d.core import wave_cfd as cfd
from jig2d3d.core import wave_geo as geo
from jig2d3d.core import wave_step


def box(x0, y0, z0, x1, y1, z1):
    return m3.Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def mesh(m):
    g = m.to_mesh()
    return np.asarray(g.vert_properties)[:, :3].astype(float), np.asarray(g.tri_verts)


def jig_solid():
    """Tấm 120×80×5, hốc PCB 100×60 (đỡ ở z = 3), cửa rộng 30×40, cửa hẹp 5×40, 1 lỗ ốc Ø4 ngoài hốc."""
    m = box(0, 0, 0, 120, 80, 5) - box(10, 10, 3, 110, 70, 6)
    m -= box(20, 20, -1, 50, 60, 6)
    m -= box(80, 20, -1, 85, 60, 6)
    return m - m3.Manifold.cylinder(8, 2).translate((5, 5, -1))


@pytest.fixture
def jig():
    return geo.jig_from_mesh(*mesh(jig_solid()))


def test_finds_windows_and_seat(jig):
    assert len(jig.windows) == 2                                    # lỗ ốc không phải cửa hàn
    big, small = sorted(jig.windows, key=lambda w: -w.area)
    assert big.area == pytest.approx(1200, rel=0.02) and small.area == pytest.approx(200, rel=0.03)
    assert big.seat == pytest.approx(3) and small.seat == pytest.approx(3)
    assert geo.default_level(jig) == pytest.approx(4.1)


def slots(depth, widths, turn=0):
    """Các khe dài (vách đứng) sâu `depth` tới PCB, xếp theo bề rộng."""
    m = box(0, 0, 0, 160, 60, depth + 2) - box(5, 5, depth, 155, 55, depth + 3)
    x = 10
    for w in widths:
        m -= box(x, 14, -1, x + w, 46, depth + 1).translate((-x - w / 2, -30, 0)).rotate((0, 0, turn)).translate((x + w / 2, 30, 0))
        x += w + (10 if not turn else 30)
    return sorted(geo.jig_from_mesh(*mesh(m)).windows, key=lambda w: w.box[0]), m


def test_slot_width_rule_and_capillarity():
    """Khe đủ rộng (>= 1.7 lần chiều sâu) đạt, khe hẹp bị cảnh báo, khe quá hẹp thiếc không vào."""
    _, m = slots(5.0, (2, 5, 8.5, 11))
    jig = geo.jig_from_mesh(*mesh(m))
    geo.check(jig, 6.1)
    got = [w.status for w in sorted(jig.windows, key=lambda w: w.box[0])]
    assert got == [geo.BAD, geo.WARN, geo.GOOD, geo.GOOD]
    tiny = min(jig.windows, key=lambda w: w.area)
    assert geo.NO_REACH in tiny.why and set(np.unique(tiny.state)) == {0, 1}


def test_slanted_wall_same_as_straight():
    """Vách xiên bị cắt bậc thang trên lưới: khe xoay 45° phải cho cùng kết quả với khe thẳng."""
    res = []
    for turn in (0, 45):
        _, m = slots(4.0, (6,), turn)
        jig = geo.jig_from_mesh(*mesh(m))
        w = jig.windows[0]
        res.append([geo.solder_reach(geo._block(jig, w), level, 135, w.seat).any() for level in (4.05, 4.6, 5.1)])
    assert res[0] == res[1]


def test_wave_below_pcb_never_wets(jig):
    geo.check(jig, 2.9)
    assert all(w.status == geo.BAD and w.touch == 0 and w.state.max() == 1 for w in jig.windows)


def test_levels_and_vent(jig):
    big, small = sorted(jig.windows, key=lambda w: -w.area)
    geo.check(jig, 4.1)
    assert big.status == geo.GOOD and big.why == [] and small.status == geo.WARN and geo.SLIM in small.why
    assert big.width == pytest.approx(30, abs=0.6) and small.width == pytest.approx(5, abs=0.3)
    geo.check(jig, 3.2)                                                  # sóng chỉ nhỉnh hơn PCB: hết phần dư
    assert big.status == geo.WARN and geo.EDGE in big.why
    geo.check(jig, 4.1, vent=False)
    assert big.status == geo.WARN and big.why == [geo.GAS]


def test_height_map_matches_exact_heights():
    top, bot, solid = geo.height_map(*mesh(box(0, 0, 1, 10, 10, 4) - box(3, 3, 3, 7, 7, 5)), -1, -1, 48, 48)
    assert solid.sum() == 1600 and np.allclose(bot[solid], 1)
    assert (np.isclose(top[solid], 3)).sum() == 256 and np.isclose(top[solid], 4).sum() == 1344


def test_only_holes_inside_zones_are_windows():
    ring = lambda x0, y0, x1, y1: np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])          # noqa: E731
    find = lambda *z: geo.jig_from_mesh(*mesh(jig_solid()), list(z)).windows                  # noqa: E731
    assert len(find(ring(70, 10, 95, 70))) == 1 and find(ring(70, 10, 95, 70))[0].box[0] == pytest.approx(80, abs=0.3)
    assert len(find(ring(15, 15, 55, 65), ring(70, 10, 95, 70))) == 2
    assert find(ring(25, 15, 55, 65))[0].area == pytest.approx(1200, rel=0.02)           # khoanh hụt mép: vẫn lấy trọn cửa
    for bad in (ring(45, 15, 70, 65), ring(1, 1, 9, 9)):                                 # chỉ chạm mép cửa / lỗ ốc
        with pytest.raises(ValueError, match="vùng đã khoanh"):
            find(bad)


def two_pocket_parts():
    """Jig 2 hốc giống nhau, PCB (bo + 1 chân) lắp ở hốc bên trái; cả bộ nằm lệch gốc toạ độ."""
    at = lambda m: mesh(m.translate((500, -200, 30)))                                    # noqa: E731
    jig = box(0, 0, 0, 100, 60, 5)
    for x in (0, 50):
        jig -= box(x + 5, 5, 3, x + 45, 55, 6) + box(x + 10, 10, -1, x + 30, 50, 6)
    pcb = [at(box(5.2, 5.2, 3, 44.8, 54.8, 4.6)), at(box(20, 30, 1.5, 21, 31, 6)), at(box(10, 10, 4.6, 40, 40, 20))]
    return at(jig), pcb


def test_pcb_keeps_place_and_fills_empty_pocket():
    plate, pcb = two_pocket_parts()
    jig = geo.jig_from_mesh(*plate)
    assert jig.lift == pytest.approx(30)
    assert geo.seat_pcb(jig, pcb) == pytest.approx(0, abs=0.05)
    left, right = sorted(jig.windows, key=lambda w: w.box[0])
    assert [len(left.pins), len(right.pins)] == [1, 1] and jig.pcb_fit[0] > 0.98
    p, q = left.pins[0], right.pins[0]
    assert (p.x, p.y, p.tip) == (pytest.approx(520.5, abs=0.2), pytest.approx(-169.5, abs=0.2), pytest.approx(1.5, abs=0.05))
    assert (q.x - p.x, q.y - p.y) == (pytest.approx(50, abs=0.6), pytest.approx(0, abs=0.6))
    with pytest.raises(ValueError, match="không nằm trên cửa hàn"):
        geo.seat_pcb(geo.jig_from_mesh(*plate), [(v + (300, 0, 0), t) for v, t in pcb])


def write_assembly(path):
    """STEP lắp ráp: tấm jig + 2 con ốc cùng 1 chi tiết + cụm PCB (bo, tụ)."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.TCollection import TCollection_ExtendedString as Text
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from jig2d3d.core.step import _fn
    doc = TDocStd_Document(Text("x"))
    st = _fn(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main())

    def named(label, text):
        _fn(TDataStd_Name, "Set")(label, Text(text))
        return label

    def at(x, y, z):
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(x, y, z))
        return TopLoc_Location(t)
    top, board = named(st.NewShape(), "BO"), named(st.NewShape(), "PCB")
    plate = named(st.AddShape(BRepPrimAPI_MakeBox(100.0, 60.0, 5.0).Shape(), False), "TAM-DAY")
    screw = named(st.AddShape(BRepPrimAPI_MakeCylinder(2.0, 8.0).Shape(), False), "OC")
    bo = named(st.AddShape(BRepPrimAPI_MakeBox(40.0, 30.0, 1.6).Shape(), False), "BO-MACH")
    cap = named(st.AddShape(BRepPrimAPI_MakeCylinder(4.0, 12.0).Shape(), False), "TU")
    st.AddComponent(top, plate, at(0, 0, 0))
    for x in (5, 95):
        st.AddComponent(top, screw, at(x, 5, 5))
    st.AddComponent(board, bo, at(0, 0, 0))
    st.AddComponent(board, cap, at(20, 15, 1.6))
    st.AddComponent(top, board, at(10, 20, 5))
    st.UpdateAssemblies()
    wr = STEPCAFControl_Writer()
    wr.Transfer(doc)
    wr.Write(str(path))
    return str(path)


def test_step_is_read_part_by_part(tmp_path):
    scene = wave_step.load(write_assembly(tmp_path / "bo.step"))
    names = [p.name for p in scene.parts]
    assert sorted(names) == ["BO-MACH", "OC", "OC", "TAM-DAY", "TU"]
    k = {n: i for i, n in enumerate(names)}
    v = scene.parts[k["TU"]].mesh()[0]
    assert v.min(axis=0) == pytest.approx((26, 31, 6.6), abs=0.05)                       # đúng vị trí qua 2 tầng lắp ráp
    assert sorted(round(p.mesh()[0][:, 0].mean()) for p in scene.parts if p.name == "OC") == [5, 95]
    assert scene.unit(k["TU"], k["TAM-DAY"]) == {k["TU"], k["BO-MACH"]}                  # bấm tụ = chọn cả cụm PCB
    assert scene.unit(k["OC"], k["TAM-DAY"]) == {k["OC"]}
    assert geo._closed(scene.plate(k["TAM-DAY"])[1])
    with pytest.raises(ValueError, match="không phải tấm phẳng"):
        scene.plate(k["TU"])


def test_open_plate_is_mended_alone(tmp_path, monkeypatch):
    scene = wave_step.load(write_assembly(tmp_path / "bo.step"))
    k = next(i for i, p in enumerate(scene.parts) if p.name == "TAM-DAY")
    v, t = scene.parts[k].solids[0]
    scene.parts[k].solids[0] = (v, t[1:])                                               # giả mất 1 tam giác
    v, t = scene.plate(k)
    assert geo._closed(t) and v.max(axis=0) == pytest.approx((100, 60, 5))


def test_pcb_is_rotated_into_pocket_and_pins_assigned(jig):
    """PCB lưu ở gốc toạ độ khác và xoay 90° vẫn vào đúng hốc; phần nhô lớn (linh kiện dán) không tính là chân."""
    flat = box(0, 0, 0, 99, 59, 1.6)
    pins = [m3.Manifold.cube((1, 1, 2), True).translate((x, y, -0.5)) for x, y in ((15, 20), (25, 35), (72, 30))]
    chip = box(55, 25, -1, 65, 35, 0)                                # 100 mm², nằm ngoài cửa hàn
    turn = lambda m: m.rotate((0, 0, 90)).translate((500, -300, 40))          # noqa: E731
    pv, pt = mesh(turn(sum(pins, chip)))
    board, drop = geo.pcb_from_mesh(*mesh(turn(flat)), pv, pt)
    geo.place_pcb(jig, board, drop)
    assert min(jig.pcb_fit) > 0.98
    big, small = sorted(jig.windows, key=lambda w: -w.area)
    assert (len(big.pins), len(small.pins)) == (2, 1)
    assert all(p.tip == pytest.approx(1.5, abs=0.05) for w in jig.windows for p in w.pins)
    p = min(big.pins, key=lambda p: p.x)
    assert (p.x, p.y) == (pytest.approx(25.5, abs=0.8), pytest.approx(30.5, abs=0.8))
    geo.check(jig, 4.1)
    assert big.status == geo.GOOD


def test_wrong_pcb_is_reported(jig):
    board, drop = geo.pcb_from_mesh(*mesh(box(0, 0, 0, 150, 90, 1.6)))
    geo.place_pcb(jig, board, drop)
    assert max(jig.pcb_fit) < 0.9 and not any(w.pins for w in jig.windows)


@pytest.mark.parametrize("direction, dx, dy", [("+X", 1, 0), ("-X", -1, 0), ("+Y", 0, 1), ("-Y", 0, -1)])
def test_cfd_grid_x_axis_follows_travel(jig, direction, dx, dy):
    w = jig.windows[0]
    c = cfd.plan(jig, w, cfd.Setup(4.1, direction=direction, cell=1.0))
    jj, ii = c.index
    mid = jj.shape[0] // 2, jj.shape[1] // 2
    assert np.sign(ii[mid[0], mid[1] + 5] - ii[mid]) == dx
    assert np.sign(jj[mid[0], mid[1] + 5] - jj[mid]) == dy
    assert c.window.sum() == pytest.approx(w.area, rel=0.1)


def test_score_counts_only_rim(jig):
    """Đánh giá chỉ tính dải 3 mm sát thành, giữa cửa không kéo số % lên."""
    big = max(jig.windows, key=lambda w: w.area)
    assert big.rim.sum() * geo.GRID ** 2 == pytest.approx(30 * 40 - 24 * 34, rel=0.03)
    assert not (big.rim & ~big.mask).any()
    hole = np.ones((41, 41), bool)
    hole[20, 20] = False
    j, i = np.indices(hole.shape) - 20
    d = np.hypot(j, i)
    inner = np.s_[8:-8, 8:-8]                              # xa mép ngoài: chỉ còn khoảng cách tới ô thủng ở giữa
    assert ((d <= 5) & hole)[inner].tolist() == geo.near_wall(hole, 5)[inner].tolist()
    geo.check(jig, 3.2)
    assert big.touch == (big.state[big.rim] == 3).mean()


def test_one_cell_streak_is_only_doubtful():
    m = np.zeros((8, 8), bool)
    m[1, 1:6] = m[4:6, 4:6] = True
    got = cfd._thick(m)
    assert got[4:6, 4:6].all() and got.sum() == 4


def test_thin_miss_shown_yellow_thick_shown_red(jig, tmp_path):
    w = max(jig.windows, key=lambda w: w.area)
    c = cfd.plan(jig, w, cfd.Setup(4.1, cell=1.0))
    j, i = np.nonzero(c.window)
    a = np.ones(c.shape)
    a[:, j.min() + 5, i.min():i.min() + 6] = 0                       # vệt dày 1 ô
    a[:, j.min() + 12:j.min() + 15, i.min():i.min() + 6] = 0         # vùng dày 3 ô
    d = tmp_path / "1.5"
    d.mkdir()
    v = a[c.fluid]
    (d / "alpha.solder").write_text(f"internalField   nonuniform List<scalar> \n{len(v)}\n(\n" + "\n".join(map(str, v)) + "\n)\n;")
    s = cfd.read_result(c, str(tmp_path)).state
    x = i.min() + 2
    assert (s[j.min() + 5, x], s[j.min() + 13, x], s[j.min() + 9, x]) == (2, 1, 3)


def test_wsl_path():
    assert cfd.linux_path(r"C:\Users\A B\x\chay.sh") == "/mnt/c/Users/A B/x/chay.sh"
    assert cfd.linux_path("/tmp/x") == "/tmp/x"


def test_result_maps_back_to_jig(jig, tmp_path):
    """Kết quả giả: nửa X lớn của cửa có thiếc -> trên lưới jig cũng đúng nửa đó, kể cả khi jig chạy hướng -X."""
    w = max(jig.windows, key=lambda w: w.area)
    c = cfd.plan(jig, w, cfd.Setup(4.1, direction="-X", cell=1.0))
    x = jig.x0 + c.index[1] * geo.GRID
    a = np.broadcast_to((x > 35)[None], c.shape)[c.fluid].astype(float)
    d = tmp_path / "1.5"
    d.mkdir()
    (d / "alpha.solder").write_text(f"internalField   nonuniform List<scalar> \n{len(a)}\n(\n" + "\n".join(map(str, a)) + "\n)\n;")
    r = cfd.read_result(c, str(tmp_path))
    g = r.on_grid(jig, w)
    xs = jig.x0 + (np.indices(g.shape)[1] + 0.5) * geo.GRID
    assert (g[w.mask & (xs > 37)] == 3).all() and (g[w.mask & (xs < 33)] == 1).all() and not g[~w.mask].any()
    assert r.touch[-1] == pytest.approx(0.5, abs=0.06)


@pytest.mark.skipif(not cfd.solver_ready(), reason="máy không cài OpenFOAM")
def test_openfoam_runs_with_pin_and_vent(jig, tmp_path):
    """Chạy thật vài phần nghìn giây: lưới, patch chân / lỗ thoát khí và điều kiện biên phải hợp lệ."""
    pv, pt = mesh(m3.Manifold.cube((1, 1, 2), True).translate((72, 30, -0.5)))
    geo.place_pcb(jig, *geo.pcb_from_mesh(*mesh(box(0, 0, 0, 99, 59, 1.6)), pv, pt))
    w = min(jig.windows, key=lambda w: w.area)
    for cores in (1, 2):
        setup = cfd.Setup(4.1, cell=1.0, cores=cores)
        case = cfd.plan(jig, w, setup)
        assert case.pins.any() and cfd.vent_cells(case)
        case.end = 0.004
        run = cfd.Run(case, setup, str(tmp_path / f"c{cores}"))
        run.proc.wait(90)
        assert not run.error(), run.error()
        r = run.result()
        assert len(r.touch) >= 1 and r.touch[-1] == 0


def test_all_texts_have_chinese():
    """Mọi chữ tr("…") của phần hàn sóng đều có bản dịch."""
    import ast
    from jig2d3d import i18n
    here = os.path.dirname(cfd.__file__)
    trees = [ast.parse(open(os.path.join(here, "..", "ui", f), encoding="utf-8").read()) for f in ("wave_dialog.py", "wave_pick.py")]
    from jig2d3d.ui import wave_pick
    texts = [*wave_pick.TEXTS, "Không có PCB", "Xoá khung vừa khoanh", "Quay lại bước trước", "Hiện lại linh kiện đã ẩn", "Huỷ"]
    texts += [n.args[0].value for tree in trees for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "tr"
             and n.args and isinstance(n.args[0], ast.Constant)]
    assert len(texts) > 30
    assert [t for t in texts if t not in i18n.ZH] == []
