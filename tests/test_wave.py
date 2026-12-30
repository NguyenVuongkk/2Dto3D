"""Mô phỏng hàn sóng: tìm cửa hàn, đặt PCB, tính mặt thiếc, ghi và chạy case CFD."""
import os

import manifold3d as m3
import numpy as np
import pytest

from jig2d3d.core import wave_cfd as cfd
from jig2d3d.core import wave_geo as geo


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


def test_narrow_slot_matches_capillary_formula():
    """Rãnh dài rộng w: lực vách cân bằng cột thiếc -> mức trung bình thấp hơn sóng 2·a²·|cosθ|/w."""
    w = 6.0
    u = geo.solder_surface(np.ones((400, int(w / geo.GRID)), bool), 10.0)
    drop = 10.0 - u[180:220].mean()
    assert drop == pytest.approx(2 * geo.A2 * abs(np.cos(np.radians(geo.QUICK_ANGLE))) / w, rel=0.02)


def test_wide_window_wets_narrow_does_not(jig):
    geo.check(jig, 3.5)
    big, small = sorted(jig.windows, key=lambda w: -w.area)
    assert big.touch > 0.6 and small.touch == 0
    assert set(np.unique(geo.cell_status(big))) <= {0, 1, 2, 3}
    before = small.touch
    geo.check(jig, 8.0)
    assert small.touch > before and small.status == geo.GOOD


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
    geo.check(jig, 3.5)
    assert big.touch < (big.reach[big.mask] >= big.seat).mean()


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
    tree = ast.parse(open(os.path.join(here, "..", "ui", "wave_dialog.py"), encoding="utf-8").read())
    texts = [n.args[0].value for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "tr"
             and n.args and isinstance(n.args[0], ast.Constant)]
    assert len(texts) > 30
    assert [t for t in texts if t not in i18n.ZH] == []
