"""Đo khoảng cách giữa 2 mặt trên khung xem 3D (core/measure.py, ui/measure_tool.py)."""
import numpy as np
import pytest
from manifold3d import CrossSection, Manifold

from jig2d3d.core.measure import Surfaces, closest, measure


def _mesh(m):
    m = m.to_mesh()
    return np.asarray(m.vert_properties, float)[:, :3], np.asarray(m.tri_verts, np.int64)


def _pick(s, point, normal):
    """Tam giác chứa điểm, quay về hướng normal."""
    n = np.asarray(normal, float)
    ok = np.nonzero(s.normal @ n > 0.97)[0]
    d = [closest(s.pts[[i]], np.array([[point] * 3], float))[0] for i in ok]
    return int(ok[int(np.argmin(d))])


@pytest.fixture(scope="module")
def plate():
    """Tấm 100 x 60 x 10: hốc sâu 4 (20..50 x 10..40), lỗ Ø6 tại (70, 30), lỗ Ø10 tại (90, 45)."""
    m = Manifold.cube((100, 60, 10))
    m -= Manifold.cube((30, 30, 10)).translate((20, 10, 6))
    m -= Manifold.cylinder(20, 3, 3, 48).translate((70, 30, -5))
    m -= Manifold.cylinder(20, 5, 5, 64).translate((90, 45, -5))
    return Surfaces(*_mesh(m))


def test_parallel_planes(plate):
    top = plate.face_at(_pick(plate, (5, 5, 10), (0, 0, 1)))
    floor = plate.face_at(_pick(plate, (35, 25, 6), (0, 0, 1)))
    bottom = plate.face_at(_pick(plate, (5, 5, 0), (0, 0, -1)))
    assert top.kind == floor.kind == bottom.kind == "plane"
    assert measure(top, bottom).value == pytest.approx(10, abs=1e-4)
    r = measure(top, floor, at=(5, 5, 10))
    assert (r.kind, r.value) == ("parallel", pytest.approx(4, abs=1e-4))
    assert r.q == pytest.approx((5, 5, 6), abs=1e-4)               # đường kích thước đi qua chỗ bấm
    left = plate.face_at(_pick(plate, (20, 25, 8), (1, 0, 0)))     # thành hốc
    edge = plate.face_at(_pick(plate, (0, 25, 5), (-1, 0, 0)))     # mép phôi
    assert measure(left, edge).value == pytest.approx(20, abs=1e-4)


def test_holes_measured_from_centre(plate):
    a = plate.face_at(_pick(plate, (67, 30, 5), (1, 0, 0)))
    b = plate.face_at(_pick(plate, (85, 45, 5), (1, 0, 0)))
    assert a.kind == b.kind == "cylinder" and a.full and b.full
    assert (a.radius, b.radius) == (pytest.approx(3, abs=1e-3), pytest.approx(5, abs=1e-3))
    assert a.center == pytest.approx((70, 30, 5), abs=1e-3)
    r = measure(a, b)
    assert (r.kind, r.value) == ("axis_axis", pytest.approx(25, abs=1e-3))
    assert r.gap == pytest.approx(17, abs=0.03)                    # lưới là đa giác nên khe hở nhỉnh hơn chút ít
    edge = plate.face_at(_pick(plate, (100, 25, 5), (1, 0, 0)))
    for r in (measure(a, edge), measure(edge, a)):
        assert (r.kind, r.value) == ("axis_plane", pytest.approx(30, abs=1e-3))
        assert r.gap == pytest.approx(27, abs=0.03)
    top = plate.face_at(_pick(plate, (5, 5, 10), (0, 0, 1)))
    assert measure(a, top).kind == "min"                           # trục vuông góc mặt: không có "tâm tới mặt"


def test_flat_wall_next_to_fillet_stays_flat():
    """Hốc bo góc: bấm thành phẳng ra mặt phẳng, bấm góc ra mặt trụ R."""
    pts = []
    for cx, cy, a0 in ((25, 15, 0), (5, 15, 90), (5, 5, 180), (25, 5, 270)):
        pts += [(cx + 5 * np.cos(t), cy + 5 * np.sin(t)) for t in np.radians(a0 + np.linspace(0, 90, 9))]
    s = Surfaces(*_mesh(CrossSection([pts]).extrude(8)))
    wall = s.face_at(_pick(s, (15, 20, 4), (0, 1, 0)))
    other = s.face_at(_pick(s, (15, 0, 4), (0, -1, 0)))
    assert wall.kind == "plane" and measure(wall, other).value == pytest.approx(20, abs=1e-4)
    k = 5 / np.sqrt(2)
    fillet = s.face_at(_pick(s, (25 + k, 15 + k, 4), (np.sqrt(.5), np.sqrt(.5), 0)))
    assert fillet.kind == "cylinder" and not fillet.full
    assert fillet.radius == pytest.approx(5, abs=1e-3)
    assert fillet.center[:2] == pytest.approx((25, 15), abs=1e-3)


def test_cone_and_tilted_planes():
    cone = Surfaces(*_mesh(Manifold.cylinder(5, 10, 5, 48)))
    f = cone.face_at(_pick(cone, (7.5, 0, 2.5), (np.sqrt(.5), 0, np.sqrt(.5))))
    assert f.kind == "curved" and len(f.ids) >= 48
    top = cone.face_at(_pick(cone, (0, 0, 5), (0, 0, 1)))
    assert measure(top, f).value == pytest.approx(0, abs=1e-6)     # 2 mặt chạm nhau
    a = Surfaces(*_mesh(Manifold.cube((10, 10, 10))))
    b = Surfaces(*_mesh(Manifold.cube((10, 10, 10)).rotate((0, 30, 0)).translate((30, 0, 0))))
    r = measure(a.face_at(_pick(a, (10, 5, 5), (1, 0, 0))),
                b.face_at(_pick(b, (30, 5, 0), b.normal[(b.normal @ (-1, 0, 0)).argmax()])))
    assert r.kind == "angle" and r.angle == pytest.approx(30, abs=0.01)
    assert r.value == pytest.approx(20, abs=1e-4)


def test_closest_matches_brute_force():
    rng = np.random.default_rng(3)
    a, b = rng.random((40, 3, 3)), rng.random((50, 3, 3)) + (1.3, 0.2, 0)
    d, p, q = closest(a, b, batch=64)
    assert np.linalg.norm(p - q) == pytest.approx(d)
    w = np.array([(i, j, 20 - i - j) for i in range(21) for j in range(21 - i)]) / 20
    pa, pb = (np.einsum("kv,tvi->tki", w, x).reshape(-1, 3) for x in (a, b))
    rough = min(np.linalg.norm(pb - x, axis=1).min() for x in pa)
    assert d <= rough + 1e-9 and rough - d < 0.03
    crossing = np.array([[(0.2, 0.2, -1), (0.2, 0.2, 1), (5, 5, 1)]], float)
    assert closest(np.array([[(0, 0, 0), (1, 0, 0), (0, 1, 0)]], float), crossing)[0] == pytest.approx(0, abs=1e-9)


def test_assembly_view_measures_assembled_position(tmp_path):
    """Đo giữa 2 linh kiện: số đo theo vị trí lắp khít dù đang tách xa; ẩn linh kiện thì bỏ mặt đang chọn."""
    from jig2d3d.ui.asm_panel import AssemblyView
    from tests.test_asm_pdf import _device, build_asm
    _device()
    asm = build_asm(tmp_path, 2)
    view = AssemblyView(asm, "do")
    tool = view.faces
    assert tool.label.isHidden()
    tool.action.trigger()
    assert not tool.label.isHidden()
    tops = [_pick(Surfaces(p.verts, p.tris), (5, 5, 3), (0, 0, 1)) for p in asm.parts]
    want = abs(asm.parts[0].z1 - asm.parts[1].z1)
    tool.pick(0, tops[0], (5, 5, 3))
    tool.pick(1, tops[1], (5, 5, 3))
    assert tool.result.value == pytest.approx(want, abs=1e-4) and "lắp khít" not in tool.label.text()
    view.sl.setValue(80)
    assert tool.result.value == pytest.approx(want, abs=1e-4) and "lắp khít" in tool.label.text()
    asm.parts[1].shown = False
    view.restyle()
    assert tool.picks == [] and tool.result is None
    tool.action.trigger()
    assert tool.label.isHidden()
    view.close_plotter()


def test_measure_texts_translated():
    import re

    from jig2d3d import i18n
    from jig2d3d.core.measure import Face, Result
    from jig2d3d.ui.measure_tool import TIP, result_text
    o = np.zeros(3)
    faces = [Face("plane", None), Face("cylinder", None, radius=3, full=True), Face("curved", None)]
    i18n.set_lang("zh")
    try:
        texts = [i18n.tr(TIP), i18n.tr("Đo mặt")]
        for kind in ("parallel", "angle", "axis_plane", "axis_axis", "min"):
            texts += [result_text(Result(kind, v, o, o, 1.0, 30.0), a, b) for v in (0.0, 5.0) for a in faces for b in faces]
        assert all(not re.search("[à-ỹđ]", t.lower().replace("ø", "")) for t in texts)
    finally:
        i18n.set_lang("vi")
