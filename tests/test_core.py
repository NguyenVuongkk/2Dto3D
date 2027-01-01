import math
import os
import re
import ezdxf
import numpy as np
import pytest

from jig2d3d.core.model import JigModel
from jig2d3d.core.rules import parse_layer
from jig2d3d.core.solid import build_solid, mesh_volume


@pytest.mark.parametrize("name,kind,depth,start", [
    ("F1.2", "F", 1.2, None),
    ("F1.47+2.53--4.0", "F", 4.0, 1.47),
    ("F1.47+2.53=4.0", "F", 4.0, 1.47),
    ("B4.2", "B", 4.2, None),
    ("PHOI 6", "PHOI", 6.0, None),
    ("THR", "THR", None, None),
    ("刻字", "LASER", None, None),
    ("khung bv", "IGNORE", None, None),
])
def test_parse(name, kind, depth, start):
    r = parse_layer(name)
    assert r.kind == kind and r.depth == depth and r.start == start


def test_parse_vat_dao():
    r = parse_layer("vat 0.5+C1")
    assert (r.kind, r.chamfer, r.offset, r.side) == ("VAT", 1.0, 0.5, "F")
    assert parse_layer("VAT C1 BOT").side == "B"
    r = parse_layer("DAO VAT C0.2")
    assert (r.kind, r.chamfer) == ("DAO", 0.2)
    assert parse_layer("Đảo C0.2").kind == "DAO"


def test_sum_mismatch_note():
    assert parse_layer("F1.47+1.53--4.0").notes


def rect(msp, layer, x, y, w, h, closed=True):
    msp.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=closed,
                       dxfattribs={"layer": layer})


@pytest.fixture
def dxf(tmp_path):
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    rect(msp, "PHOI 6", 0, 0, 100, 80)
    rect(msp, "F2.0", 10, 10, 40, 30)               # hốc sâu 2
    msp.add_circle((30, 25), 3, dxfattribs={"layer": "F2.0"})   # đảo (lồng nhau)
    msp.add_circle((30, 25), 3, dxfattribs={"layer": "DAO VAT C0.2"})
    msp.add_circle((20, 20), 2, dxfattribs={"layer": "B3.5"})   # 6-2-3.5 = 0.5 < 0.6
    rect(msp, "THR", 60, 10, 20, 20)
    msp.add_lwpolyline([(60, 30), (60, 10)], dxfattribs={"layer": "vat C1"})
    rect(msp, "F1.0", 60, 50, 20, 20, closed=False)  # hở
    msp.add_line((-50, 0), (-40, 0), dxfattribs={"layer": "F2.0"})  # nét chú thích ngoài phôi
    p = tmp_path / "t.dxf"
    doc.saveas(p)
    return str(p)


def test_model_checks(dxf):
    m = JigModel(dxf)
    assert m.thickness == 6.0
    msgs = " | ".join(i.message for i in m.issues)
    assert any(i.level == "error" and "F1.0" in i.message and "không kín" in i.message for i in m.issues), msgs
    assert any(i.level == "warning" and "Đế mỏng 0.5" in i.message for i in m.issues), msgs
    # đảo được giữ lại
    assert m.depth_at(30, 25) == 0
    assert m.depth_at(15, 15) == 2.0
    assert m.depth_at(70, 20) == float("inf")


def test_wall_ok_when_06(dxf, tmp_path):
    doc = ezdxf.readfile(dxf)
    for e in doc.modelspace().query('*[layer=="B3.5"]'):
        e.dxf.layer = "B3.4"
    p = tmp_path / "t2.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    assert not any("Đế mỏng" in i.message for i in m.issues)


def test_solid(dxf):
    m = JigModel(dxf)
    v, t, labels = build_solid(m)
    assert len(t) > 100
    assert "F2.0" in labels and "B3.5" in labels and "@CHAMFER" in labels
    assert np.isclose(v[:, 2].max(), 6.0) and np.isclose(v[:, 2].min(), 0.0)
    assert np.isclose(v[:, 0].max(), 100.0)


def test_nesting_levels(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 6", 0, 0, 200, 100)
    rect(msp, "F2", 10, 10, 80, 80)       # 3 vòng lồng nhau
    rect(msp, "F2", 20, 20, 60, 60)
    rect(msp, "F2", 30, 30, 40, 40)
    rect(msp, "F3", 110, 10, 30, 30)      # 2 vòng cắt chéo nhau -> gộp
    rect(msp, "F3", 125, 25, 30, 30)
    rect(msp, "F1", 160, 60, 30, 30)      # 1 vòng -> phay trong
    p = tmp_path / "nest.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    assert m.depth_at(15, 15) == 2.0      # giữa vòng 1 và 2
    assert m.depth_at(25, 25) == 0.0      # giữa vòng 2 và 3: giữ lại
    assert m.depth_at(50, 50) == 2.0      # trong vòng trong cùng
    assert m.depth_at(130, 30) == 3.0     # phần chồng của 2 vòng cắt nhau
    assert m.depth_at(150, 50) == 3.0
    assert m.depth_at(175, 75) == 1.0


def test_step_export(dxf, tmp_path):
    pytest.importorskip("OCP")
    from jig2d3d.core.step import build_step_shape, save_step, shape_volume
    m = JigModel(dxf)
    sh = build_step_shape(m)
    out = tmp_path / "t.step"
    save_step(str(out), sh)
    assert out.stat().st_size > 1000
    v, t, _ = build_solid(m)
    p = v[t]
    mesh_vol = np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum() / 6
    assert abs(shape_volume(sh) - mesh_vol) < 0.5


def test_parse_vtool():
    r = parse_layer("BOT V120 sau 3.0")
    assert (r.kind, r.angle, r.depth, r.side) == ("VTOOL", 120.0, 3.0, "B")
    r = parse_layer("BOT VAT90 sau 2.5")
    assert (r.kind, r.angle, r.depth, r.side) == ("VTOOL", 90.0, 2.5, "B")
    r = parse_layer("V90 sâu 1.0")
    assert (r.kind, r.side) == ("VTOOL", "F")


def _vol(v, t):
    p = v[t]
    return np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum() / 6


def test_vtool_sweep_volume(tmp_path):
    """Dao V90 mũi sâu 2 chạy thẳng 40 mm giữa phôi: thể tích lấy đi = lăng trụ + 1 nón."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 6", 0, 0, 100, 80)
    msp.add_line((30, 40), (70, 40), dxfattribs={"layer": "BOT V90 sau 2.0"})
    p = tmp_path / "v.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    v, t, labels = build_solid(m)
    d, k, L = 2.0, np.tan(np.radians(45)), 40.0
    expect = d * d * k * L + np.pi / 3 * (d * k) ** 2 * d
    removed = 100 * 80 * 6 - _vol(v, t)
    assert abs(removed - expect) / expect < 0.01, (removed, expect)
    assert "@CHAMFER" in labels


def test_step_mesh_roundtrip(dxf, tmp_path):
    pytest.importorskip("OCP")
    from OCP.STEPControl import STEPControl_Reader
    from OCP.BRepCheck import BRepCheck_Analyzer
    from jig2d3d.core.step import shape_volume
    from jig2d3d.core.step_mesh import save_step_mesh
    m = JigModel(dxf)
    v, t, _ = build_solid(m, coarse=0.05)
    out = tmp_path / "m.step"
    save_step_mesh(str(out), v, t, "Thử nghiệm")
    r = STEPControl_Reader()
    r.ReadFile(str(out))
    r.TransferRoots()
    sh = r.OneShape()
    assert BRepCheck_Analyzer(sh).IsValid()
    assert abs(shape_volume(sh) - _vol(v, t)) < 0.1


def test_mesh_shape_direct(dxf, monkeypatch):
    """Khối dựng thẳng từ lưới (STEP lắp ráp): hợp lệ, đúng thể tích, khối rời tách riêng, không phải đi đường chậm."""
    pytest.importorskip("OCP")
    from manifold3d import Manifold
    from OCP.BRepCheck import BRepCheck_Analyzer
    from jig2d3d.core import step_mesh
    from jig2d3d.core.step import shape_volume

    v, t, _ = build_solid(JigModel(dxf), coarse=0.05)
    two = Manifold.cube((10, 10, 2)) + Manifold.cube((5, 5, 5)).translate((30, 0, 0))
    mesh = two.to_mesh()
    boxes = np.array(mesh.vert_properties, float)[:, :3], np.array(mesh.tri_verts, np.int64)

    def slow(*a, **k):
        raise AssertionError("lưới kín phải được dựng thẳng")

    monkeypatch.setattr(step_mesh, "save_step_mesh", slow)
    for verts, tris in ((v, t), boxes):
        sh = step_mesh.mesh_shape(verts, tris)
        assert BRepCheck_Analyzer(sh).IsValid()
        assert shape_volume(sh) == pytest.approx(_vol(verts, tris), abs=0.1)
    # lưới hở (thiếu 1 tam giác) thì không dựng thẳng được
    assert step_mesh._direct_shape(boxes[0], step_mesh._faces(boxes[0], boxes[1][1:])) is None


def test_shallow_step_inside_deep_pocket(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 5", 0, 0, 100, 100)
    rect(msp, "B1.8", 10, 10, 60, 60)
    rect(msp, "B0.9", 20, 20, 20, 20)     # bậc nông nằm trong hốc sâu -> giữ lại ở 0.9
    rect(msp, "F4", 22, 22, 10, 10)
    p = tmp_path / "step.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    assert m.depth_at(15, 15, "B") == 1.8
    assert m.depth_at(25, 25, "B") == 0.9
    assert not any("Thủng" in i.message for i in m.issues)
    assert any("Đế mỏng 0.1" in i.message for i in m.issues)
    v, t, _ = build_solid(m)
    expect = 100 * 100 * 5 - (60 * 60 - 20 * 20) * 1.8 - 20 * 20 * 0.9 - 10 * 10 * 4
    assert abs(_vol(v, t) - expect) / expect < 1e-3
    pytest.importorskip("OCP")
    from jig2d3d.core.step import build_step_shape, shape_volume
    assert abs(shape_volume(build_step_shape(m)) - expect) < 0.5


def test_same_contour_on_shallow_and_deep_layer(tmp_path):
    """Lỗ vẽ trùng khít ở layer 2.3 và layer phay tiếp 4.4 -> phay hết 4.4, không phải bậc."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 5", 0, 0, 100, 100)
    rect(msp, "F1.2+1.1--2.3", 10, 10, 60, 60)
    msp.add_circle((30, 30), 2, dxfattribs={"layer": "F1.2+1.1--2.3"})
    msp.add_circle((30, 30), 2, dxfattribs={"layer": "F1.2+1.1+2.1--4.4"})
    msp.add_circle((50, 50), 2, dxfattribs={"layer": "F1.2+1.1+2.1--4.4"})
    p = tmp_path / "same.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    assert not m.steps.get("F1.2+1.1+2.1--4.4")
    assert m.depth_at(30, 30, "F") == 4.4
    assert m.depth_at(50, 50, "F") == 4.4


def test_thin_rib_warning(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 5", 0, 0, 100, 100)
    rect(msp, "F2", 10, 10, 20, 20)
    rect(msp, "F2", 30.4, 10, 20, 20)     # thành 0.4 giữa 2 hốc
    rect(msp, "F3", 60, 10, 20, 20)
    rect(msp, "F3", 81, 10, 10, 20)       # thành 1.0: không báo
    p = tmp_path / "rib.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    ribs = [i for i in m.issues if "Thành ngang mỏng" in i.message]
    assert len(ribs) == 1 and "0.4" in ribs[0].message and "1 vị trí" in ribs[0].message


def test_region_rules_all_cases(tmp_path):
    """5 quy tắc nhận dạng vùng phay."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 6", 0, 0, 300, 200)
    rect(msp, "F1", 10, 10, 30, 30)                                   # 1 nét: phay trong
    rect(msp, "F2", 60, 10, 40, 40); rect(msp, "F2", 70, 20, 20, 20)  # 2 nét lồng: phay giữa
    for k in range(3):                                                # 3 nét lồng: trong cùng + giữa 2 nét ngoài
        rect(msp, "F3", 120 + 5 * k, 10 + 5 * k, 50 - 10 * k, 50 - 10 * k)
    rect(msp, "F4", 10, 80, 100, 100)                                 # 1 nét ngoài bao nhiều nét trong:
    rect(msp, "F4", 20, 90, 20, 20); rect(msp, "F4", 60, 90, 20, 20)  # phay trong nét ngoài, nét trong = đảo
    p = tmp_path / "rules.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    d = lambda x, y: m.depth_at(x, y, "F")
    assert d(25, 25) == 1                                  # 1
    assert d(65, 15) == 2 and d(80, 30) == 0               # 2: giữa có, trong cùng không
    assert d(122, 12) == 3 and d(127, 27) == 0 and d(145, 35) == 3   # 3
    assert d(15, 85) == 4 and d(30, 100) == 0 and d(70, 100) == 0     # 4: đảo giữ lại
    # 5: 1 nét lớn sát mép phôi vẫn là 1 nét -> phay bên trong (không có quy tắc "nét viền")
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 6", 0, 0, 300, 200)
    rect(msp, "F2", 10, 10, 280, 180)
    p = tmp_path / "near_edge.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    assert m.depth_at(150, 100, "F") == 2 and m.depth_at(5, 100, "F") == 0
    assert not any(i.level == "error" for i in m.issues)


def _project(p, pos, fp, up, ang=30.0):
    """Chiếu pinhole: trả (x phải, y lên, độ sâu)."""
    p, pos, fp, up = (np.asarray(v, float) for v in (p, pos, fp, up))
    d = fp - pos; d /= np.linalg.norm(d)
    r = np.cross(d, up); r /= np.linalg.norm(r)
    u = np.cross(r, d)
    v = p - pos
    z = v @ d
    t = np.tan(np.radians(ang) / 2)
    return (v @ r) / (z * t), (v @ u) / (z * t), z


def test_nav3d_solidworks_like():
    from jig2d3d.ui import nav3d
    pos, fp, up = (0, 0, 10), (0, 0, 0), (0, 1, 0)
    piv = (0, 0, 0)
    near, top = (0, 0, 1), (0, 1, 0)
    # kéo chuột sang phải: mặt gần người xem chạy sang phải
    p2, f2, u2 = nav3d.rotate(pos, fp, up, piv, 50, 0)
    assert _project(near, p2, f2, u2)[0] > 0.01
    # kéo chuột xuống: mặt trên xoay về phía người xem (lại gần camera)
    p3, f3, u3 = nav3d.rotate(pos, fp, up, piv, 0, 50)
    assert _project(top, p3, f3, u3)[2] < _project(top, pos, fp, up)[2] - 0.01
    # xoay không làm đổi khoảng cách tới tâm, view-up vuông góc hướng nhìn
    assert abs(np.linalg.norm(np.array(p2) - piv) - 10) < 1e-9
    assert abs(np.dot(u2, np.array(f2) - np.array(p2))) < 1e-9
    # xoay 360° (900 px * 0.4) trở về chỗ cũ
    p, f, u = pos, fp, up
    for _ in range(9):
        p, f, u = nav3d.rotate(p, f, u, piv, 100, 0)
    assert np.allclose(p, pos, atol=1e-6)
    # dịch: điểm bám theo con trỏ (đúng bằng số px kéo)
    q = (1.0, 0.5, 0.0)
    x0, y0, _ = _project(q, pos, fp, up)
    np_, nf_ = nav3d.pan(pos, fp, up, 40, 20, 10, 30.0, 800)
    x1, y1, _ = _project(q, np_, nf_, up)
    ppx = 2 / (2 * np.tan(np.radians(15)) * 10) * 400 / 400   # px trên mỗi đơn vị chuẩn hoá
    assert (x1 - x0) * 400 == pytest.approx(40, rel=1e-6) and (y1 - y0) * 400 == pytest.approx(-20, rel=1e-6)
    # phóng tại con trỏ: điểm dưới con trỏ đứng yên trên màn hình, khoảng cách giảm
    P = (2.0, 1.0, 0.0)
    a = _project(P, pos, fp, up)
    pz, fz = nav3d.zoom_about(pos, fp, P, 2.0)
    b = _project(P, pz, fz, up)
    assert (a[0], a[1]) == pytest.approx((b[0], b[1]))
    assert b[2] == pytest.approx(a[2] / 2)
    # con lăn: mặc định ra trước = thu nhỏ (như SolidWorks), có đảo chiều
    assert nav3d.wheel_factor(120) < 1 < nav3d.wheel_factor(-120)
    assert nav3d.wheel_factor(120, reverse=True) > 1


def test_side_and_floor_limits_are_separate(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 5", 0, 0, 100, 100)
    rect(msp, "F2", 10, 10, 20, 20)
    rect(msp, "F2", 30.4, 10, 20, 20)     # thành ngang 0.4
    rect(msp, "F4.5", 60, 60, 10, 10)     # đế 0.5
    p = tmp_path / "lim.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    def kinds():
        m.analyze()
        return (any("Thành ngang mỏng" in i.message for i in m.issues),
                any("đáy còn" in i.message for i in m.issues))
    assert kinds() == (True, True)
    m.min_wall, m.min_floor = 0.3, 0.6
    assert kinds() == (False, True)
    m.min_wall, m.min_floor = 0.6, 0.4
    assert kinds() == (True, False)


def test_step_to_back_chamfer_thickness(tmp_path):
    """Hạ bậc mặt trước F3 cạnh đường dao V90 mặt sau: bề dày nhỏ nhất theo hình học mặt nón."""
    import numpy as np
    from jig2d3d.core.model import v_gap

    def model(x, tip):
        doc = ezdxf.new()
        msp = doc.modelspace()
        rect(msp, "PHOI 5", 0, 0, 100, 100)
        rect(msp, "F3", 20, 10, 20, 80)                 # mép hốc ở x = 40, đáy cách mặt sau 2
        msp.add_line((x, 5), (x, 95), dxfattribs={"layer": f"BOT V90 sau {tip}"})
        p = tmp_path / "sv.dxf"
        doc.saveas(p)
        return JigModel(str(p))

    exp = v_gap(1.0, 2.0, 1.5, np.pi / 4)
    assert abs(exp - 0.75 * np.sqrt(2)) < 1e-9
    m = model(41, 1.5)
    m.min_step_chamfer = 1.2
    m.analyze()
    hit = [i for i in m.issues if "Hạ bậc–vát mỏng" in i.message]
    assert len(hit) == 1 and "1.06 mm < 1.2" in hit[0].message and hit[0].spots
    m.min_step_chamfer = 1.0
    m.analyze()
    assert not [i for i in m.issues if "Hạ bậc–vát" in i.message]
    m = model(40.5, 3)                                  # mũi dao cao hơn đáy hốc -> thủng
    assert any(i.level == "error" and "chạm mặt vát" in i.message for i in m.issues)
    from jig2d3d import i18n
    i18n.set_lang("zh")
    try:
        assert all(not re.search("[ạảấầẩậắằẳặẹẻẽếềểễệịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹđ]", i18n.tr(i.message))
                   for i in m.issues if "vát" in i.message)
    finally:
        i18n.set_lang("vi")


@pytest.mark.parametrize("side,vat", [("F", "VAT 2.3+C1"), ("B", "VAT 2.3+C1 BOT")])
def test_chamfer_in_step_on_small_hole(tmp_path, side, vat):
    """Vát C1 trên lỗ R2 nằm trong bậc: không còn nêm vật liệu sót giữa các đoạn cung."""
    def make(with_vat):
        doc = ezdxf.new()
        doc.header["$INSUNITS"] = 4
        msp = doc.modelspace()
        rect(msp, "PHOI 5", 0, 0, 100, 100)
        rect(msp, f"{side}2.3", 20, 20, 40, 40)
        msp.add_circle((40, 40), 2, dxfattribs={"layer": f"{side}4.4"})
        if with_vat:
            msp.add_circle((40, 40), 2, dxfattribs={"layer": vat})
        p = tmp_path / f"v{int(with_vat)}.dxf"
        doc.saveas(p)
        v, t, _ = build_solid(JigModel(str(p)))
        return _vol(v, t)
    expect = 0.5 * 2 * np.pi * (2 + 1 / 3)      # tam giác C1 quay quanh tâm lỗ
    assert abs((make(False) - make(True)) - expect) / expect < 0.01


def test_vat_layer_bot_first_and_auto_edge_depth(tmp_path):
    """'BOT vat C1' cũng là vát mặt sau; nét vát nằm trong hốc B2 không ghi độ sâu -> tự lấy mép ở 2."""
    r = parse_layer("BOT vat C2.8")
    assert (r.kind, r.chamfer, r.side) == ("VAT", 2.8, "B")

    def make(with_vat):
        doc = ezdxf.new()
        doc.header["$INSUNITS"] = 4
        msp = doc.modelspace()
        rect(msp, "PHOI 7", 0, 0, 100, 100)
        rect(msp, "B2.0", 20, 20, 40, 40)
        for c in ((40, 40), (80, 80)):              # 1 lỗ trong hốc B2, 1 lỗ ở mặt phôi
            msp.add_circle(c, 3, dxfattribs={"layer": "THR"})
            if with_vat:
                msp.add_circle(c, 3, dxfattribs={"layer": "BOT vat C1"})
        p = tmp_path / f"a{int(with_vat)}.dxf"
        doc.saveas(p)
        m = JigModel(str(p))
        assert not any("không nằm trên mép" in i.message for i in m.issues)
        v, t, _ = build_solid(m)
        return _vol(v, t)
    expect = 2 * 0.5 * 2 * np.pi * (3 + 1 / 3)
    assert abs((make(False) - make(True)) - expect) / expect < 0.01


@pytest.mark.parametrize("layer", ["F1.5"])
def test_outer_contour_bigger_than_plate_keeps_islands(tmp_path, layer):
    """Nét bao ngoài vẽ to hơn phôi + các đảo bên trong -> phay hết, giữ lại tất cả đảo."""
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    rect(msp, "PHOI 4", 0, 0, 100, 40)
    rect(msp, layer, -0.5, -0.5, 101, 41)
    for x in (10, 40, 70):
        rect(msp, layer, x, 10, 10, 10)
    p = tmp_path / "isl.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    for x in (15, 45, 75):
        assert m.depth_at(x, 15, "F") == 0
    assert m.depth_at(5, 5, "F") == 1.5
    v, t, _ = build_solid(m)
    expect = 100 * 40 * 4 - (100 * 40 - 3 * 100) * 1.5
    assert abs(_vol(v, t) - expect) / expect < 1e-3


def test_mass_and_volume(tmp_path):
    """Khối lượng = thể tích khối 3D sau phay × khối lượng riêng vật liệu."""
    from jig2d3d.core.solid import mass_g, mesh_volume
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 5", 0, 0, 100, 100)
    rect(msp, "F2", 10, 10, 20, 20)       # hốc 20×20×2 = 800 mm³
    p = tmp_path / "kl.dxf"
    doc.saveas(p)
    v, t, _ = build_solid(JigModel(str(p)))
    vol = mesh_volume(v, t)
    assert np.isclose(vol, 100 * 100 * 5 - 800, rtol=1e-6)
    assert np.isclose(mass_g(vol, 2.70), 49.2 * 2.70)   # nhôm: 49.2 cm³ -> 132.84 g


def test_issue_arrow_points_3d(tmp_path):
    """Mũi tên 3D chỉ đúng vị trí lỗi, nằm trên mặt đã phay (tọa độ dời về góc phôi)."""
    from jig2d3d.core.model import issue_points_3d
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 5", 50, 50, 100, 100)
    rect(msp, "F2", 60, 60, 20, 20)
    rect(msp, "F2", 80.4, 60, 20, 20)     # thành 0.4 giữa 2 hốc
    rect(msp, "B1.5", 60, 110, 20, 20)
    rect(msp, "B1.5", 80.3, 110, 20, 20)
    p = tmp_path / "arrow.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    ribs = [i for i in m.issues if "Thành ngang mỏng" in i.message]
    assert ribs
    for iss in ribs:
        pts = issue_points_3d(m, iss)
        assert pts
        for x, y, z, back in pts:
            assert 29 < x < 32
            if y < 50:                       # hốc mặt trước: mũi tên trên mặt trên phôi (thành không phay)
                assert not back and np.isclose(z, 5.0)
            else:                            # hốc mặt sau: mũi tên từ dưới lên
                assert back and np.isclose(z, 0.0)


def _multi_dxf(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 6", 0, 0, 100, 80)            # linh kiện 1: có chữ bên dưới
    rect(msp, "F2", 10, 10, 20, 20)
    msp.add_text("JIG:A/01", height=5, dxfattribs={"insert": (10, -12)})
    rect(msp, "PHOI 5", 150, 0, 100, 80)          # linh kiện 2: không có chữ
    rect(msp, "B1", 160, 10, 30, 30)
    rect(msp, "PHOI 4", 0, -200, 100, 80)         # linh kiện 3: nằm hàng dưới, có chữ
    msp.add_text("AAA", height=5, dxfattribs={"insert": (5, -215)})
    rect(msp, "PHOI 3", 20, -190, 30, 30)         # viền nằm trong viền lớn hơn: không phải linh kiện
    msp.add_text("khac", height=4, dxfattribs={"layer": "LASER", "insert": (60, 40)})
    p = tmp_path / "multi.dxf"
    doc.saveas(p)
    return str(p)


def test_batch_find_parts_and_names(tmp_path):
    import datetime
    from jig2d3d.core.batch import find_parts
    m = JigModel(_multi_dxf(tmp_path))
    parts = find_parts(m, datetime.date(2026, 12, 10))
    assert len(parts) == 3
    # thứ tự: hàng trên (trái -> phải), rồi hàng dưới
    assert [p.plate.bounds[0] for p in parts] == [0, 150, 0]
    assert [p.label for p in parts] == ["JIG A 01", "", "AAA"]      # ký tự cấm trong tên file bị làm sạch
    assert [p.name for p in parts] == ["JIG A 01", "20261210_02", "AAA"]


def test_batch_single_part_is_not_batch(dxf):
    from jig2d3d.core.batch import find_parts
    assert len(find_parts(JigModel(dxf))) == 1


def test_batch_part_models_and_step(tmp_path):
    from jig2d3d.core.batch import export_part_step, find_parts, part_model
    m = JigModel(_multi_dxf(tmp_path))
    parts = find_parts(m)
    before = {n: i.count for n, i in m.layers.items()}
    vols = []
    for p in parts:
        pm = part_model(m, p)
        assert pm.plate.equals(p.plate) or pm.plate.symmetric_difference(p.plate).area < 1e-6
        out = tmp_path / f"p{p.index}.step"
        vols.append(export_part_step(pm, str(out), p.name))
        assert out.stat().st_size > 1000
    assert pm.thickness == 4 and part_model(m, parts[0]).thickness == 6
    assert np.isclose(vols[0], 100 * 80 * 6 - 20 * 20 * 2, rtol=1e-4)
    assert np.isclose(vols[1], 100 * 80 * 5 - 30 * 30 * 1, rtol=1e-4)
    assert np.isclose(vols[2], 100 * 80 * 4, rtol=1e-4)
    # mô hình gốc không bị đổi bởi mô hình linh kiện
    assert {n: i.count for n, i in m.layers.items()} == before and m.plate_hint is None


def test_batch_name_helpers():
    from jig2d3d.core.batch import safe_name, unique_names
    assert safe_name('  a<b>:c/d\\e|f?g*h"  ') == "a b c d e f g h"
    assert safe_name("") == "" and safe_name("...") == ""
    assert unique_names(["A", "a", "B", "A"]) == ["A", "a_2", "B", "A_3"]


def _asm_doc(pin_hole_in_tren1=True, extra=None):
    """Khung lắp ghép: base dày 10; Tren1 dày 5 (cao +5) + Tren1 cao +7; Tren2 dày 3; Duoi1 dày 4; Duoi2 dày 2; chốt dài 10."""
    doc = ezdxf.new()
    msp = doc.modelspace()

    def blk(name, T, w, h, holes=()):
        b = doc.blocks.new(name)
        b.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True, dxfattribs={"layer": f"PHOI {T}"})
        for x, y in holes:
            b.add_circle((x, y), 3, dxfattribs={"layer": "THR"})

    blk("A01_BASE", 10, 100, 80, holes=[(20, 30)])         # lỗ ở (30, 550)
    blk("A02_Tren1_5", 5, 60, 60, holes=[(10, 10)] if pin_hole_in_tren1 else [])
    blk("A03_Tren1_7", 5, 30, 30)
    blk("A04_Tren2_8", 3, 40, 40)
    blk("A05_Duoi1_-10", 4, 50, 50)
    blk("A06_Duoi2_-14", 2, 40, 40)
    b = doc.blocks.new("P1_CHOT_5")
    b.add_circle((0, 0), 2.5, dxfattribs={"layer": "PHOI 10"})
    msp.add_lwpolyline([(0, 500), (400, 500), (400, 700), (0, 700)], close=True, dxfattribs={"layer": "lapghep"})
    ins = lambda n, x, y, **k: msp.add_blockref(n, (x, y), dxfattribs=k)  # noqa: E731
    ins("A01_BASE", 10, 520)
    ins("A02_Tren1_5", 20, 540)          # lỗ Tren1 cũng ở (30, 550)
    ins("A03_Tren1_7", 80, 540)
    ins("A04_Tren2_8", 30, 550)
    ins("A05_Duoi1_-10", 20, 530)
    ins("A06_Duoi2_-14", 25, 535)
    ins("P1_CHOT_5", 30, 550)            # chốt đi qua lỗ base và lỗ Tren1
    if extra:
        extra(msp, ins)
    return doc


def _asm(tmp_path, doc):
    p = tmp_path / "asm.dxf"
    doc.saveas(p)
    return JigModel(str(p))


def test_frame_as_block_named_lapghep(tmp_path):
    """Khung đặt thành 1 block tên 'lapghep' (nét bên trong layer bất kỳ) vẫn được nhận."""
    doc = _asm_doc()
    msp = doc.modelspace()
    for e in list(msp):
        if e.dxftype() == "LWPOLYLINE":
            msp.delete_entity(e)
    fb = doc.blocks.new("lapghep")
    fb.add_lwpolyline([(0, 500), (400, 500), (400, 700), (0, 700)], close=True, dxfattribs={"layer": "3"})
    msp.add_blockref("lapghep", (0, 0), dxfattribs={"layer": "3"})
    m = _asm(tmp_path, doc)
    assert len(m.asm_frames) == 1
    assert len(m.asm_inserts) == 7      # khối khung không bị đếm là linh kiện


def test_parse_block_name():
    from jig2d3d.core.assembly import parse_block_name as pb
    r = pb("A_B_Tren1_0")
    assert (r.code, r.pos, r.level, r.gap) == ("A_B", "TREN", 1, 0.0)       # mã có dấu '_' vẫn đúng
    r = pb("X_Trên2_1.5")
    assert (r.pos, r.level, r.gap) == ("TREN", 2, 1.5)
    assert pb("Y_DUOI1_0").pos == "DUOI" and pb("P_chot_5").gap == 5.0
    assert pb("A01_BASE").pos == "BASE" and pb("A01_BASE").gap == 0
    assert pb("bad") is None and pb("A_Tren1") is None and pb("Z_Tren0_1") is None


def test_assembly_stacking_heights(tmp_path):
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.batch import find_parts
    m = _asm(tmp_path, _asm_doc())
    assert len(m.asm_inserts) == 7 and len(find_parts(m)) == 0      # trong khung -> không phải linh kiện thường
    a = build_assembly(m)
    z = {p.block: (round(p.z0, 3), round(p.z1, 3)) for p in a.parts}
    assert z["A01_BASE"] == (0, 10)
    assert z["A02_Tren1_5"] == (10, 15)
    assert z["A03_Tren1_7"] == (12, 17)             # mặt trên cao hơn mặt base 7
    assert z["A04_Tren2_8"] == (15, 18)             # cấp 2 không đổi chiều cao lắp
    assert z["A05_Duoi1_-10"] == (-4, 0)
    assert z["A06_Duoi2_-14"] == (-6, -4)
    assert z["P1_CHOT_5"] == (5, 15)                # chốt dài 10, đầu chốt cao hơn base 5
    assert not a.errors, [i.message for i in a.issues]
    assert np.isclose(a.volume, sum(p.volume for p in a.parts))


def test_assembly_material_per_part_and_size(tmp_path):
    """Mặc định nhôm; đổi vật liệu 1 linh kiện thì khối lượng cả bộ tính lại. Kích thước bao ngoài cả bộ."""
    from jig2d3d.core.assembly import build_assembly
    a = build_assembly(_asm(tmp_path, _asm_doc()))
    assert all(p.material == "Nhôm" for p in a.parts)
    assert np.isclose(a.mass_g, a.volume / 1000 * 2.70)
    base = next(p for p in a.parts if p.block == "A01_BASE")
    before = a.mass_g
    base.material = "SUS304"
    assert np.isclose(a.mass_g - before, base.volume / 1000 * (7.93 - 2.70))
    # base 100×80 chứa mọi tấm theo XY; Z từ đáy Duoi2 (-6) đến đỉnh Tren2 (18)
    assert np.allclose(a.size, (100, 80, 24), atol=1e-3)


def _stack(tmp_path, names):
    """Tấm nền 100×80×10 có hốc phay sâu 4 và 1 lỗ thủng; `names`: (tên block, dày, rộng, cao, x, y)."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    b = doc.blocks.new("N_BASE")
    b.add_lwpolyline([(0, 0), (100, 0), (100, 80), (0, 80)], close=True, dxfattribs={"layer": "PHOI 10"})
    b.add_lwpolyline([(5, 5), (25, 5), (25, 25), (5, 25)], close=True, dxfattribs={"layer": "F4"})
    b.add_lwpolyline([(70, 50), (90, 50), (90, 70), (70, 70)], close=True, dxfattribs={"layer": "THR"})
    msp.add_lwpolyline([(0, 500), (400, 500), (400, 700), (0, 700)], close=True, dxfattribs={"layer": "lapghep"})
    msp.add_blockref("N_BASE", (10, 510))
    for name, T, w, h, x, y in names:
        if name not in doc.blocks:
            p = doc.blocks.new(name)
            p.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True, dxfattribs={"layer": f"PHOI {T}"})
        msp.add_blockref(name, (10 + x, 510 + y))
    return _asm(tmp_path, doc)


def test_assembly_explode_follows_stack_order(tmp_path):
    """Nấc tách theo thứ tự xếp chồng (không theo khoảng cách), hướng tự xác định; chốt trên cùng."""
    from jig2d3d.core.assembly import build_assembly, explode_offsets, set_side
    a = build_assembly(_stack(tmp_path, [
        ("A_Z2", 2, 30, 30, 30, 20),           # đặt trên tấm nền
        ("B_Z2.5", 0.5, 20, 20, 35, 25),       # chỉ cao hơn A 0,5 mm vẫn tách hẳn 1 nấc
        ("C_Z2", 2, 20, 20, 30, 55),           # nằm cạnh A: cùng nấc
        ("D_Z0", 4, 20, 20, 5, 5),             # chìm ngang mặt trong hốc phay mặt trên: rút lên
        ("E_Z-10", 3, 30, 30, 30, 20),         # dưới đáy tấm nền: đi xuống
        ("F_Z-13", 2, 30, 30, 30, 20),
        ("G_CHOT_20", 10, 3, 3, 50, 35),
    ]))
    lift = {p.block: p.lift for p in a.parts}
    assert lift == {"N_BASE": 0, "A_Z2": 1, "B_Z2.5": 2, "C_Z2": 1, "D_Z0": 1,
                    "E_Z-10": -1, "F_Z-13": -2, "G_CHOT_20": 3}
    dz = [d / explode_offsets(a, 1.0)[1] for d in explode_offsets(a, 1.0)]
    assert np.allclose(dz, [0, 1, 2, 1, 1, -1, -2, 3])
    assert a.parts[1].name == "A" and a.parts[-1].name == "G_CHOT"
    # người dùng đổi hướng tay: nấc tính lại, "" trả về tự động
    set_side(a, [a.parts[1]], "down")
    assert a.parts[1].lift == -1 and a.parts[2].lift == 1
    set_side(a, [a.parts[1]], "")
    assert a.parts[1].lift == 1 and a.parts[2].lift == 2


def test_assembly_insert_between_levels(tmp_path):
    """Thêm 1 tấm vào giữa: các nấc trên tự đẩy lên, không phải đổi tên tấm nào."""
    from jig2d3d.core.assembly import build_assembly
    two = [("A_Z2", 2, 30, 30, 30, 20), ("T_Z8", 2, 30, 30, 30, 20)]
    a = build_assembly(_stack(tmp_path, two))
    assert [p.lift for p in a.parts] == [0, 1, 2]
    assert any("T_Z8" in i.message and "lơ lửng" in i.message for i in a.issues)
    b = build_assembly(_stack(tmp_path, two + [("M_Z6", 4, 30, 30, 30, 20)]))
    assert {p.block: p.lift for p in b.parts} == {"N_BASE": 0, "A_Z2": 1, "M_Z6": 2, "T_Z8": 3}
    assert not any("lơ lửng" in i.message or "chạm nhau" in i.message for i in b.issues)


def test_assembly_side_is_remembered(tmp_path):
    from jig2d3d.core.assembly import build_assembly, save_positions, set_side
    m = _stack(tmp_path, [("A_Z2", 2, 30, 30, 30, 20)])
    a = build_assembly(m)
    set_side(a, [a.parts[1]], "down")
    save_positions(a)
    again = build_assembly(m).parts[1]
    assert again.side == "down" and again.lift == -1


def test_assembly_alias_remembered_by_part_name(tmp_path):
    """Tên phụ nhớ theo tên linh kiện: chiều cao khác, bản vẽ khác vẫn tự điền; xoá thì không điền lại."""
    from jig2d3d.core import alias_memory
    from jig2d3d.core.assembly import build_assembly, save_positions

    def build(name, z):
        d = tmp_path / name
        d.mkdir()
        return build_assembly(_stack(d, [(f"GA-01_Z{z}", 2, 30, 30, 30, 20)]))

    first = build("a", 2)
    first.parts[1].alias = "Gá trái"          # tên đã điền sẵn trong file lưu của bản vẽ từ trước
    save_positions(first)
    again = build_assembly(_asm_reload(tmp_path / "a"))
    assert again.parts[1].alias == "Gá trái"
    assert build("b", 5).parts[1].alias == "Gá trái"            # bản vẽ khác, chiều cao khác
    alias_memory.remember({"ga-01"}, "")
    assert build_assembly(_asm_reload(tmp_path / "a")).parts[1].alias == ""
    assert build("c", 2).parts[1].alias == ""


def _asm_reload(folder):
    return JigModel(str(folder / "asm.dxf"))


def test_assembly_bom_merges_parts_differing_only_in_height(tmp_path):
    """GA_Z2 và GA_Z5 là cùng 1 linh kiện: BOM 1 dòng, số lượng cộng lại, chuyển bảng phụ cùng nhau."""
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.bom import machined_parts, move_to_extra
    from jig2d3d.ui.asm_pdf import bom_rows, extra_rows
    a = build_assembly(_stack(tmp_path, [("GA_Z2", 2, 30, 30, 30, 20), ("GA_Z5", 2, 30, 30, 62, 20),
                                         ("KHAC_Z2", 2, 30, 30, 30, 52)]))
    rows = {r[1]: r[6] for r in bom_rows(a)}
    assert rows == {"N": "1", "GA": "2", "KHAC": "1"}
    row = move_to_extra(a, "GA_Z2")
    assert row.qty == 2 and {p.block for p in machined_parts(a)} == {"N_BASE", "KHAC_Z2"}
    assert move_to_extra(a, "GA_Z5") is None
    assert [r[7] for r in extra_rows(a)] == ["2"]


def test_parse_height_block_name():
    from jig2d3d.core.assembly import parse_block_name as pb
    r = pb("KTD-01_A_Z-0,5")
    assert (r.code, r.pos, r.gap) == ("KTD-01_A", "LAP", -0.5)
    assert (pb("lktc_OC_z3").code, pb("P1_CHOT_Z5").pos) == ("OC", "CHOT")
    assert pb("GA_2") is None and pb("Z5") is None


def test_assembly_height_is_top_above_base(tmp_path):
    """Số cuối = mặt trên linh kiện so với mặt trên BASE, Tren hay Duoi như nhau; âm thì chìm xuống."""
    from jig2d3d.core.assembly import build_assembly

    def extra(msp, ins):
        for name, x in (("B1_Tren1_0", 200), ("B2_Duoi3_0", 230), ("B3_Tren2_-4", 260)):
            b = msp.doc.blocks.new(name)
            b.add_lwpolyline([(0, 0), (10, 0), (10, 10), (0, 10)], close=True, dxfattribs={"layer": "PHOI 2"})
            ins(name, x, 650)
    a = build_assembly(_asm(tmp_path, _asm_doc(extra=extra)))
    z = {p.block: (round(p.z0, 3), round(p.z1, 3)) for p in a.parts}
    assert z["B1_Tren1_0"] == z["B2_Duoi3_0"] == (8, 10)
    assert z["B3_Tren2_-4"] == (4, 6)


def test_assembly_pin_hits_plate_without_hole(tmp_path):
    from jig2d3d.core.assembly import build_assembly
    a = build_assembly(_asm(tmp_path, _asm_doc(pin_hole_in_tren1=False)))
    hit = [i.message for i in a.errors if "chạm nhau" in i.message]
    assert len(hit) == 1 and "P1_CHOT_5" in hit[0] and "A02_Tren1_5" in hit[0]


def test_assembly_rotation_reuse_and_errors(tmp_path):
    from jig2d3d.core.assembly import build_assembly

    def extra(msp, ins):
        ins("A03_Tren1_7", 300, 600, rotation=90)       # cùng block chèn xoay 90°
        ins("A03_Tren1_7", 200, 545)                     # cùng block, không xoay: dùng lại lần dựng đầu
        ins("Ten_sai", 350, 650)                         # tên block không ghi vị trí
        ins("A07_Tren3_0", 150, 650)                     # nằm ngoài các tấm khác vẫn đặt theo tên
        msp.add_circle((200, 600), 5, dxfattribs={"layer": "F2"})   # đối tượng không phải block trong khung
        doc = msp.doc
        for nm in ("A07_Tren3_0", "Ten_sai"):
            b = doc.blocks.new(nm)
            b.add_lwpolyline([(0, 0), (10, 0), (10, 10), (0, 10)], close=True, dxfattribs={"layer": "PHOI 2"})
    m = _asm(tmp_path, _asm_doc(extra=extra))
    assert m.asm_loose == 1
    a = build_assembly(m)
    t1 = [p for p in a.parts if p.block == "A03_Tren1_7"]
    assert len(t1) == 3 and t1[0].model is t1[2].model and t1[0].model is not t1[1].model
    assert np.allclose(t1[2].plate.bounds, [200, 545, 230, 575])     # dời theo điểm chèn
    assert np.allclose(t1[1].plate.bounds, [270, 600, 300, 630])     # 30x30 xoay 90° quanh điểm chèn (300, 600)
    msgs = [i.message for i in a.issues]
    assert any("Ten_sai" in x and "không ghi vị trí" in x for x in msgs)
    bad = next(p for p in a.parts if p.block == "Ten_sai")
    assert bad.bn.pos == "LAP" and (bad.z0, bad.z1) == (10, 12)     # tạm đặt đáy trên mặt BASE
    assert any("không phải block" in x for x in msgs)


def test_assembly_missing_base(tmp_path):
    from jig2d3d.core.assembly import build_assembly
    doc = ezdxf.new()
    msp = doc.modelspace()
    b = doc.blocks.new("A_Tren1_0")
    b.add_lwpolyline([(0, 0), (10, 0), (10, 10), (0, 10)], close=True, dxfattribs={"layer": "PHOI 2"})
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 100), (0, 100)], close=True, dxfattribs={"layer": "LAPGHEP"})
    msp.add_blockref("A_Tren1_0", (20, 20))
    a = build_assembly(_asm(tmp_path, doc))
    assert any("Thiếu tấm BASE" in i.message for i in a.errors)


def test_assembly_saved_table_positions_are_ignored(tmp_path):
    """Vị trí từng đổi bằng bảng (bản cũ) không còn được áp dụng, chỉ cảnh báo."""
    import json
    from jig2d3d.core.assembly import build_assembly, positions_path
    m = _asm(tmp_path, _asm_doc())
    a = build_assembly(m)
    with open(positions_path(a), "w", encoding="utf-8") as f:
        json.dump({"A06_Duoi2_-14#0": {"pos": "TREN", "level": 3, "gap": 1.5}}, f)
    b = build_assembly(m)
    assert {p.block: p for p in b.parts}["A06_Duoi2_-14"].z1 == -4
    assert any("không còn dùng" in i.message for i in b.issues)


def test_part_drawn_as_block_is_named_after_block(tmp_path):
    from jig2d3d.core.batch import find_parts
    doc = ezdxf.new()
    b = doc.blocks.new("KTD-01_base")
    b.add_lwpolyline([(0, 0), (40, 0), (40, 30), (0, 30)], close=True, dxfattribs={"layer": "PHOI 5"})
    doc.modelspace().add_blockref("KTD-01_base", (100, 100))
    assert [p.name for p in find_parts(_asm(tmp_path, doc))] == ["KTD-01_base"]


def test_pdf_table_and_codes(tmp_path):
    """PDF: nhãn chỉ ghi mã bản vẽ; bảng có kích thước (mm), vật liệu, trọng lượng và dòng tổng cả bộ."""
    from jig2d3d.core.assembly import build_assembly, set_position
    from jig2d3d.ui.asm_pdf import bom_rows, part_code
    a = build_assembly(_asm(tmp_path, _asm_doc()))
    part = {p.block: p for p in a.parts}
    assert part_code(part["A06_Duoi2_-14"]) == "A06" and part_code(part["A01_BASE"]) == "A01"
    set_position(a, part["A06_Duoi2_-14"], "TREN", 3)
    assert part_code(part["A06_Duoi2_-14"]) == "A06"
    rows = bom_rows(a)
    assert [r[1] for r in rows] == ["A01", "A02", "A03", "A04", "A05", "A06", "P1"]
    assert rows[0][2:5] == ["100", "80", "10"] and rows[0][5] == "Nhôm" and rows[0][8].endswith("g")
    part["A06_Duoi2_-14"].alias = "定位销"                  # có tên thay thế thì bảng và chú thích ghi tên đó, còn lại vẫn mã bản vẽ
    assert [r[1] for r in bom_rows(a)] == ["A01", "A02", "A03", "A04", "A05", "定位销", "P1"] and part_code(part["A06_Duoi2_-14"]) == "定位销"


def test_assembly_step_and_i18n(tmp_path):
    from jig2d3d.core.assembly import build_assembly, save_assembly_step
    from jig2d3d import i18n
    a = build_assembly(_asm(tmp_path, _asm_doc(pin_hole_in_tren1=False)))
    out = tmp_path / "asm.step"
    vol = save_assembly_step(a, str(out), "BO")
    txt = out.read_text(errors="ignore")
    assert np.isclose(vol, a.volume, rtol=2e-3)                      # STEP chính xác ≈ lưới
    assert all(f"PRODUCT('{n}'" in txt for n in ("A01", "A02_Tren1", "A05_Duoi1", "P1_CHOT"))
    i18n.set_lang("zh")
    try:
        assert all(not re.search("[ạảấầẩậắằẳặẹẻẽếềểễệịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹđ]", i18n.tr(i.message))
                   for i in a.issues)
    finally:
        i18n.set_lang("vi")


def test_arrow_tip_stays_away_from_covering_part():
    """Tấm nền bị che ở giữa: đầu mũi tên phải nằm sâu trong phần nhìn thấy, không sát mép linh kiện đè lên."""
    import numpy as np
    from jig2d3d.ui.asm_pdf import ANCHOR_INSET, tip_choices
    ids = np.zeros((300, 400), int)
    ids[20:280, 20:380] = 1
    ids[60:240, 60:300] = 2
    x, y = (int(v) for v in tip_choices(ids, 2, [[0], [1]], {})[0][0][:2])
    r = ANCHOR_INSET - 1
    assert np.all(ids[y - r:y + r + 1, x] == 1) and np.all(ids[y, x - r:x + r + 1] == 1)


def test_arrow_tip_choices():
    """Mọi đầu mũi tên được phép đều nằm trong phần nhìn thấy của đúng linh kiện; nhóm giống nhau góp đủ các cái."""
    import numpy as np
    from jig2d3d.ui.asm_pdf import tip_choices
    ids = np.zeros((600, 1200), int)
    ids[100:500, 100:300] = 1
    ids[100:500, 300:1100] = 2
    ids[150:450, 500:1100] = 3
    ids[260:300, 350:390] = 4
    ids[520:560, 1100:1140] = 5
    groups = [[0], [1], [2], [3, 4], [5]]
    tips = tip_choices(ids, 6, groups, {5: (7.0, 8.0)})
    for g, pts in zip(groups[:4], tips):
        assert {ids[int(y), int(x)] - 1 for x, y, _ in pts} == set(g) and pts[0][2] == 0
    assert len(tips[1]) > 2 and tips[4] == [(7.0, 8.0, 0.0)]              # tấm lớn có nhiều chỗ chọn; bị che hết: lấy tâm


def test_laser_text_engraved_in_solid_and_step(tmp_path):
    """Chữ (cả trong block) và nét trên layer khắc laser (KHAC) khắc chìm 0.1 mm, lưới và STEP khớp nhau."""
    from jig2d3d.core.model import ENGRAVE_DEPTH, ENGRAVE_WIDTH
    from jig2d3d.core.solid import build_solid, mesh_volume
    from jig2d3d.core.step import build_step_shape, shape_volume

    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    rect(msp, "PHOI 5", 0, 0, 100, 60)
    msp.add_text("JIG-08", height=8, dxfattribs={"layer": "KHAC", "insert": (10, 10)})
    msp.add_line((10, 30), (60, 30), dxfattribs={"layer": "KHAC"})
    doc.blocks.new("MA").add_text("AB", height=8, dxfattribs={"layer": "KHAC"})
    msp.add_blockref("MA", (10, 40))
    path = tmp_path / "khac.dxf"
    doc.saveas(path)
    m = JigModel(str(path))
    region = m.engrave_region("F")
    line = 50 * ENGRAVE_WIDTH
    assert region.area > line + 20                              # có ruột chữ, không chỉ nét kẻ
    assert any(p.bounds[1] >= 39 for p in region.geoms)         # chữ nằm trong block
    verts, tris, labels = build_solid(m)
    expect = 100 * 60 * 5 - region.area * ENGRAVE_DEPTH
    assert abs(mesh_volume(verts, tris) - expect) < 0.05
    assert "@LASER" in labels
    assert abs(shape_volume(build_step_shape(m)) - expect) < 0.05



def test_parse_thr_with_chamfer():
    for name, side, off in (("THR vat C1", "F", 0.0), ("THR vat C1 BOT", "B", 0.0),
                            ("THR vat 1.0+C1", "F", 1.0), ("THR vat 1.0+C1 BOT", "B", 1.0)):
        r = parse_layer(name)
        assert (r.kind, r.side, r.offset, r.chamfer) == ("THR", side, off, 1.0), name
    assert parse_layer("THR").chamfer is None


@pytest.mark.parametrize("layer, removed, warn", [
    ("THR vat 2+C1", True, ""),                      # đúng đáy hốc F2
    ("THR vat C1", False, "không chạm tới"),          # không ghi sâu: KHÔNG tự lấy đáy hốc
    ("THR vat 1.5+C1", True, "không trọn cạnh"),
    ("THR vat 3+C1", True, "chém vào khối"),
])
def test_thr_chamfer_uses_written_depth(tmp_path, layer, removed, warn):
    from jig2d3d.core.solid import mesh_volume
    from jig2d3d.core.step import build_step_shape, shape_volume

    def make(name):
        doc = ezdxf.new("R2018", units=4)
        msp = doc.modelspace()
        rect(msp, "PHOI 6", 0, 0, 60, 60)
        msp.add_circle((30, 30), 20, dxfattribs={"layer": "F2"})
        msp.add_circle((30, 30), 8, dxfattribs={"layer": name})
        path = str(tmp_path / f"{len(name)}.dxf")
        doc.saveas(path)
        model = JigModel(path)
        verts, tris, _ = build_solid(model)
        return model, mesh_volume(verts, tris), shape_volume(build_step_shape(model))
    _, plain, _ = make("THR")
    model, mesh, step = make(layer)
    assert (plain - mesh > 1) is removed
    assert step == pytest.approx(mesh, rel=1e-3)
    msgs = [i for i in model.issues if i.layer == layer]
    assert [i.level for i in msgs] == (["warning"] if warn else [])
    assert not warn or warn in msgs[0].message


def test_parse_mill_with_chamfer_in_name():
    """'B0.4 vat C0.3': phay + vát mép phay ghi chung 1 layer; tên không có 'vat' thì không vát."""
    for name, side, depth, c in (("B0.4 vat C0.3", "B", 0.4, 0.3), ("b0.4 VAT c0.3", "B", 0.4, 0.3),
                                 ("B0.4 vát C0.3", "B", 0.4, 0.3), ("F1.2 VAT C1", "F", 1.2, 1.0),
                                 ("F1 vat 0.2+C0.3", "F", 1.0, 0.3), ("B1.5+0.5--2 VAT C0.2", "B", 2.0, 0.2)):
        r = parse_layer(name)
        assert (r.kind, r.depth, r.chamfer) == (side, depth, c), name
    assert parse_layer("B0.4").chamfer is None and parse_layer("B2.0 - C1.5").chamfer is None
    assert "vát mép C0.3" in parse_layer("B0.4 vat C0.3").describe()


def test_mill_with_chamfer_in_name_matches_separate_vat_layer(tmp_path):
    from jig2d3d.core.step import build_step_shape, shape_volume
    """Layer 'B2.0 vat C1' cho đúng khối như 'B2.0' + 'BOT VAT C1' trên cùng nét (lưới và STEP)."""
    def make(layer, vat=None):
        doc = ezdxf.new()
        doc.header["$INSUNITS"] = 4
        msp = doc.modelspace()
        rect(msp, "PHOI 7", 0, 0, 100, 100)
        msp.add_circle((50, 50), 10, dxfattribs={"layer": layer})
        if vat:
            msp.add_circle((50, 50), 10, dxfattribs={"layer": vat})
        p = tmp_path / f"m{abs(hash((layer, vat)))}.dxf"
        doc.saveas(p)
        m = JigModel(str(p))
        assert not any("mép phay" in i.message for i in m.issues), [i.message for i in m.issues]
        v, t, _ = build_solid(m)
        return _vol(v, t), shape_volume(build_step_shape(m))
    plain = make("B2.0")
    both = make("B2.0 vat C1")
    sep = make("B2.0", "BOT VAT C1")
    expect = 0.5 * 1 * 2 * np.pi * (10 + 1 / 3)             # tam giác C1 quay quanh tâm hốc
    for k in (0, 1):
        assert abs((plain[k] - both[k]) - expect) / expect < 0.02       # vát lấy thêm vật liệu quanh hốc
        assert abs(both[k] - sep[k]) / expect < 0.01


def test_block_name_with_own_height_suffix():
    """Đuôi '_H<cao>' ghi chiều cao linh kiện: không đổi vị trí lắp, giữ lại trong mã."""
    from jig2d3d.core.assembly import parse_block_name
    for name in ("lktc_bochotep_Z21", "lktc_dauep6x10_tren4_20", "lktc_bochotep_Tren5", "A01_BASE",
                 "P1_CHOT_5", "lktc_daioc-M4_Z14.8"):
        old, new = parse_block_name(name), parse_block_name(name + "_H3.8")
        assert (old is None) == (new is None), name
        if old:
            assert (new.pos, new.level, new.gap, new.code) == (old.pos, old.level, old.gap, old.code + "_H3.8")
    assert parse_block_name("lktc_kep_H5") is None       # H không phải vị trí lắp


def _plate_chamfer_dxf(tmp_path, name, plate, extra=()):
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, plate, 0, 0, 100, 60)
    for layer in extra:
        rect(msp, layer, 0, 0, 100, 60)
    p = tmp_path / name
    doc.saveas(p)
    return JigModel(str(p))


@pytest.mark.parametrize("plate,ref_layers", [
    ("PHOI 10 vat C1", ["VAT C1"]),                           # mặt trước
    ("PHOI 10 vat C1 BOT", ["VAT C1 BOT"]),                   # mặt sau
    ("PHOI 10 vat C1 TOPBOT", ["VAT C1", "VAT C1 BOT"]),      # cả hai mặt
])
def test_plate_outline_chamfer_in_name(tmp_path, plate, ref_layers):
    """'PHOI <dày> vat C… [BOT|TOPBOT]' vát biên dạng phôi, giống hệt vẽ thêm layer VAT trùng nét phôi."""
    m = _plate_chamfer_dxf(tmp_path, "a.dxf", plate)
    assert m.rule(plate).kind == "PHOI" and m.rule(plate).depth == 10
    ref = _plate_chamfer_dxf(tmp_path, "b.dxf", "PHOI 10", ref_layers)
    v, t, _ = build_solid(m)
    v2, t2, _ = build_solid(ref)
    assert _vol(v, t) < 60000 - 100 * len(ref_layers)
    assert _vol(v, t) == pytest.approx(_vol(v2, t2), rel=1e-6)
    assert not any(i.level == "error" or "vát" in i.message for i in m.issues if i.level != "info")
    pytest.importorskip("OCP")
    from jig2d3d.core.step import build_step_shape, shape_volume
    assert shape_volume(build_step_shape(m)) == pytest.approx(shape_volume(build_step_shape(ref)), rel=1e-4)


def test_plate_chamfer_name_parse():
    r = parse_layer("PHOI 5 vat C1")
    assert (r.kind, r.depth, r.chamfer, r.side) == ("PHOI", 5, 1, "F")
    assert parse_layer("PHOI 5 vat C1 BOT").side == "B"
    assert parse_layer("PHOI 5 VAT C0.5 topbot").side == "FB"
    assert parse_layer("PHOI 5").chamfer is None


def test_thickness_with_t_suffix_means_phoi():
    """Layer chỉ ghi '<dày>T' (số liền chữ T, không có chữ PHOI) = 'PHOI <dày>', kể cả khi ghi thêm vát."""
    for name, d in (("5T", 5), ("12T", 12), ("6.5t", 6.5), ("0.8T", 0.8)):
        r = parse_layer(name)
        assert (r.kind, r.depth) == ("PHOI", d), name
    r = parse_layer("5T vat C1 TOPBOT")
    assert (r.kind, r.depth, r.chamfer, r.side) == ("PHOI", 5, 1, "FB")
    assert parse_layer("5T vat C1 BOT").side == "B"
    assert parse_layer("PHOI 5").depth == 5
    # số không liền chữ T thì không phải phôi
    assert parse_layer("5").kind == "IGNORE" and parse_layer("5 T").kind == "IGNORE" and parse_layer("5TX").kind == "IGNORE"


@pytest.mark.parametrize("name, depth", [
    ("A6061 20T", 20), ("Durostone 5T", 5), ("FR4 8T", 8), ("fr4_8t", 8), ("Nhôm 6.5T", 6.5), ("AL6061-T6 12T", 12),
    ("Durostone5T", 5), ("Durostone (xanh) 5T", 5), ("SUS304 1,5T", 1.5), ("PHOI A6061 20T", 20), ("Bakelite đen 10T", 10),
])
def test_material_and_thickness_means_phoi(name, depth):
    r = parse_layer(name)
    assert (r.kind, r.depth) == ("PHOI", depth)


def test_material_thickness_chamfer_and_other_names():
    r = parse_layer("FR4 8T vat C1 TOPBOT")
    assert (r.kind, r.depth, r.chamfer, r.side) == ("PHOI", 8, 1, "FB")
    for name in ("KHUNG 5T", "GHI CHU 5T", "A6061", "FR4", "A6061 20", "SUS304T", "A6061 20TX", "PCB 5T"):
        assert parse_layer(name).kind == "IGNORE", name
    assert parse_layer("F2 5T").kind == "F" and parse_layer("B4.2 5T").kind == "B"


def test_material_thickness_uses_user_materials():
    from jig2d3d.core import materials as mt
    assert parse_layer("Ricocel 6T").kind == "IGNORE"
    cfg = mt.get_config()
    cfg.materials.append(mt.Material("Ricocel ESD", 1.9))
    mt.save_config(cfg)
    assert parse_layer("Ricocel 6T").depth == 6


def test_material_thickness_builds_solid(tmp_path):
    doc = ezdxf.new(units=4)
    rect(doc.modelspace(), "A6061 20T", 0, 0, 100, 80)
    rect(doc.modelspace(), "F2", 10, 10, 40, 30)
    doc.saveas(tmp_path / "a.dxf")
    m = JigModel(str(tmp_path / "a.dxf"))
    assert not m.issues
    v, t, _ = build_solid(m)
    assert mesh_volume(v, t) == pytest.approx(100 * 80 * 20 - 40 * 30 * 2, rel=1e-6)


def _slanted_errors(verts, tris):
    """Diện tích mặt nghiêng không đúng 45°."""
    p = verts[tris]
    nrm = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    ln = np.linalg.norm(nrm, axis=1)
    nz = np.abs(nrm[:, 2]) / np.maximum(ln, 1e-12)
    wrong = (nz > 0.02) & (nz < 0.98) & (np.abs(nz - math.sqrt(0.5)) > 0.02)
    return float(ln[wrong].sum() / 2)


def _fan_part(k8=math.tan(math.pi / 8)):
    """Khối chữ L như bản vẽ thật: cung lõm R5 nối 2 cạnh bằng góc bo nhỏ R1 (nhỏ hơn cỡ vát C5)."""
    d = math.sqrt(35)                                       # tâm góc bo cách góc trong 1 đoạn d dọc theo cạnh
    k = 5 / 6
    j1, j2 = (12 - d * k, 12 + k), (12 + k, 12 - d * k)
    big = (math.atan2(j1[1] - 12, j1[0] - 12) - math.atan2(j2[1] - 12, j2[0] - 12)) / 4
    small = (math.atan2(j1[1] - 13, j1[0] - 12 + d) + math.pi / 2) / 4
    inner = [(1, 12, 0), (12 - d, 12, math.tan(small)), (*j1, -math.tan(big)), (*j2, math.tan(small)),
             (12, 12 - d, 0), (12, 1, 0)]
    outer = [*inner[:-1], (12, 1, k8), (13, 0, 0), (29, 0, k8), (30, 1, 0), (30, 29, k8), (29, 30, 0),
             (1, 30, k8), (0, 29, 0), (0, 13, k8)]
    return outer, inner


_ROUND_SQ = [(2, 0, 0), (38, 0, math.tan(math.pi / 8)), (40, 2, 0), (40, 38, math.tan(math.pi / 8)), (38, 40, 0),
             (2, 40, math.tan(math.pi / 8)), (0, 38, 0), (0, 2, math.tan(math.pi / 8))]
_NOTCH = [(0, 0, 0), (40, 0, 0), (40, 40, 0), (20, 40, 0), (20, 20, 0), (0, 20, 0)]
_SHORT = [(0, 0, 0), (40, 0, 0), (40, 38, 0), (38, 40, 0), (0, 40, 0)]
_PIN = [(20, 0, 1), (26, 0, 1)]
_KINK = [(0, 0, 0), (40, 0, 0), (40, 40, 0), (28, 40, -0.6), (12, 40, 0), (0, 40, 0)]


@pytest.mark.parametrize("coarse", [0.0, 0.05])
@pytest.mark.parametrize("shape,max_len", [
    ("fan", 12.6), (_ROUND_SQ, 20.8), (_NOTCH, 43.3), (_SHORT, 36.0), (_PIN, 0), (_KINK, 38.2)],
    ids=["cung_lom_bo_nho", "vuong_bo", "goc_trong", "canh_ngan", "chot_tron", "cung_gay"])
def test_big_chamfer_is_one_clean_surface(tmp_path, shape, max_len, coarse):
    """Vát C lớn: mặt vát liền, không vỡ thành nan quạt (vách mỏng giữa các đoạn cung), đúng thể tích."""
    from shapely.geometry import LineString, Point
    plate, vat = _fan_part() if shape == "fan" else (shape, shape)
    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline(plate, format="xyb", close=True, dxfattribs={"layer": "PHOI 10"})
    msp.add_lwpolyline(vat, format="xyb", close=vat is plate, dxfattribs={"layer": "vat C5"})
    path = tmp_path / "vat.dxf"
    doc.saveas(path)
    m = JigModel(str(path))
    verts, tris, _ = build_solid(m, coarse)

    # chuẩn: ở độ sâu t, dao lấy đi mọi điểm cách nét vát dưới C - t
    line = LineString(m.open_paths["vat C5"][0])
    steps = 200
    want = m.plate.area * 10 - sum(
        m.plate.intersection(line.buffer(5 * (i + 0.5) / steps, quad_segs=32, cap_style="flat")).area
        for i in range(steps)) * 5 / steps
    assert mesh_volume(verts, tris) == pytest.approx(want, rel=0.02 if coarse else 5e-4)
    assert _slanted_errors(verts, tris) < 0.01

    # cạnh gãy giữa 2 mặt nghiêng: tổng dài không vượt quá các đường giao thật (nan quạt làm dài thêm nhiều)
    p = verts[tris]
    nrm = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    ln = np.linalg.norm(nrm, axis=1)
    nrm /= np.maximum(ln, 1e-12)[:, None]
    owner = {}
    sharp = 0.0
    for i, (a, b, c) in enumerate(tris.tolist()):
        for a_b in ((a, b), (b, c), (c, a)):
            j = owner.pop(a_b[::-1], None)
            if j is None:
                owner[a_b] = i
            elif (0.02 < abs(nrm[i, 2]) < 0.98 and 0.02 < abs(nrm[j, 2]) < 0.98 and nrm[i] @ nrm[j] < math.cos(0.7)):
                sharp += np.linalg.norm(verts[a_b[0]] - verts[a_b[1]])
    assert sharp <= max_len * 1.05
    # không có vách đứng nào nhô lên trong vùng đã vát
    wall = np.abs(nrm[:, 2]) < 0.02
    inside = m.plate.buffer(-0.05)
    x0, y0 = m.plate.bounds[:2]
    if vat is plate:
        assert not any(inside.contains(Point(q[:, 0].mean() + x0, q[:, 1].mean() + y0)) for q in p[wall])


@pytest.mark.parametrize("gap", (0.1, 0.3, 0.45, 0.55))
@pytest.mark.parametrize("other", ("lo", "vuong", "mep"))
def test_thin_wall_next_to_round_hole(tmp_path, gap, other):
    """Lỗ tròn sát lỗ tròn / hốc vuông / mép phôi: báo đúng bề rộng thật (trước đây khe từ 0.4 bị bỏ sót)."""
    d = ezdxf.new()
    m = d.modelspace()
    rect(m, "PHOI 8", 0, 0, 80, 60)
    x = 8 + gap if other == "mep" else 25
    m.add_circle((x, 30), 8, dxfattribs={"layer": "THR"})
    if other == "lo":
        m.add_circle((41 + gap, 30), 8, dxfattribs={"layer": "THR"})
    elif other == "vuong":
        rect(m, "THR", 33 + gap, 22, 20, 16)
    d.saveas(tmp_path / "a.dxf")
    ribs = [i.message for i in JigModel(str(tmp_path / "a.dxf")).issues if "Thành ngang mỏng" in i.message]
    assert len(ribs) == 1 and f"mỏng {gap:g} mm" in ribs[0] and "1 vị trí" in ribs[0]


def test_layer_names_written_as_dxf_unicode_codes():
    """DXF 2004 trở về trước lưu bằng bảng mã Trung: 'PHÔI 10' nằm trong file là 'PH\\U+00D4I 10'."""
    from jig2d3d.core.rules import parse_layer
    assert parse_layer("PH\\U+00D4I 10") == parse_layer("PHÔI 10") and parse_layer("Th\\U+00F4ng").kind == "THR"


@pytest.mark.parametrize("x,y,w,h", [(5.7, 10.7, 20, 10), (5.8, 21.4, 30, 20), (5.7, 8.0, 10, 10), (5.3, 9.5, 10, 20)])
def test_rounded_pocket_is_not_self_crossing(tmp_path, x, y, w, h):
    """Hốc bo góc có nét khép lại bằng 1 cung: điểm cuối tính ra lệch điểm đầu cỡ 1e-15, không được báo nhầm 'tự cắt nhau'."""
    r, b = 2, math.tan(math.pi / 8)
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 6", 0, 0, 100, 80)
    msp.add_lwpolyline([(x + r, y, 0), (x + w - r, y, b), (x + w, y + r, 0), (x + w, y + h - r, b), (x + w - r, y + h, 0), (x + r, y + h, b),
                        (x, y + h - r, 0), (x, y + r, b)], format="xyb", close=True, dxfattribs={"layer": "F2"})
    doc.saveas(tmp_path / "t.dxf")
    m = JigModel(str(tmp_path / "t.dxf"))
    assert [i.message for i in m.issues if "tự cắt" in i.message] == []
    assert m.regions["F2"].area == pytest.approx(w * h - (4 - math.pi) * r * r, abs=0.1)
