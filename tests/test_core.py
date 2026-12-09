import ezdxf
import numpy as np
import pytest

from jig2d3d.core.model import JigModel
from jig2d3d.core.rules import parse_layer
from jig2d3d.core.solid import build_solid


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
    assert any(i.level == "warning" and "Thành mỏng 0.5" in i.message for i in m.issues), msgs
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
    assert not any("Thành mỏng" in i.message for i in m.issues)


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


def test_rim_contour_mills_outside(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 5", 0, 0, 200, 150)
    rect(msp, "B2.5", 6, 6, 188, 138)     # nét viền sát mép phôi -> phay viền ngoài
    rect(msp, "F2.3", 50, 50, 40, 40)
    p = tmp_path / "rim.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    assert m.depth_at(3, 3, "B") == 2.5
    assert m.depth_at(100, 75, "B") == 0.0
    assert not any("Thành mỏng" in i.message for i in m.issues)
    v, t, _ = build_solid(m)
    expect = 200 * 150 * 5 - (200 * 150 - 188 * 138) * 2.5 - 40 * 40 * 2.3
    assert abs(_vol(v, t) - expect) / expect < 1e-3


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
    assert any("Thành mỏng 0.1" in i.message for i in m.issues)
    v, t, _ = build_solid(m)
    expect = 100 * 100 * 5 - (60 * 60 - 20 * 20) * 1.8 - 20 * 20 * 0.9 - 10 * 10 * 4
    assert abs(_vol(v, t) - expect) / expect < 1e-3
    pytest.importorskip("OCP")
    from jig2d3d.core.step import build_step_shape, shape_volume
    assert abs(shape_volume(build_step_shape(m)) - expect) < 0.5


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
    ribs = [i for i in m.issues if "Cạnh mỏng" in i.message]
    assert len(ribs) == 1 and "0.4" in ribs[0].message and "1 vị trí" in ribs[0].message


def test_rim_keywords(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    rect(msp, "PHOI 5", 0, 0, 200, 150)
    rect(msp, "F1.2", 6, 6, 188, 138)      # không xung đột -> mặc định phay trong
    rect(msp, "B1 VIEN", 6, 6, 188, 138)   # chỉ định phay viền
    p = tmp_path / "kw.dxf"
    doc.saveas(p)
    m = JigModel(str(p))
    assert m.depth_at(100, 75, "F") == 1.2 and m.depth_at(3, 3, "F") == 0.0
    assert m.depth_at(3, 3, "B") == 1.0 and m.depth_at(100, 75, "B") == 0.0


_VI = __import__("re").compile(
    "[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]", __import__("re").I)


def test_i18n_patterns_and_messages(tmp_path):
    from jig2d3d import i18n
    from jig2d3d.core.rules import KINDS
    i18n.set_lang("zh")
    try:
        # mọi mẫu thông báo phải dịch được và không còn chữ Việt
        for vi, zh in i18n.PATTERNS:
            sample = __import__("re").sub(r"\{(\w+)\}", lambda m: "7" if m.group(1) != "w" else "3 vị trí", vi)
            out = i18n.tr(sample)
            assert not _VI.search(out), (vi, out)
        for k in KINDS.values():
            assert not _VI.search(i18n.tr(k)), k
        for k, v in i18n.ZH.items():
            assert not _VI.search(v.replace("Ngôn ngữ", "")), (k, v)
        # thông báo thật từ file mẫu
        doc = ezdxf.new()
        msp = doc.modelspace()
        rect(msp, "PHOI 5", 0, 0, 100, 100)
        rect(msp, "F2.5", 10, 10, 20, 20)
        rect(msp, "B2.5", 10, 10, 20, 20)          # thủng/thành mỏng
        rect(msp, "F1.47+1.53--4.0", 50, 10, 10, 10)  # ghi chú tổng sai
        rect(msp, "F3", 70, 10, 20, 20, closed=False)  # nét hở
        msp.add_line((0, 0), (1, 1), dxfattribs={"layer": "KHONG_BIET"})
        p = tmp_path / "i18n.dxf"
        doc.saveas(p)
        m = JigModel(str(p))
        assert m.issues
        for i in m.issues:
            assert not _VI.search(i18n.tr(i.message)), i.message
        assert i18n.tr("Mở DXF") == "打开 DXF"
        assert i18n.tr("Đã lưu: {fn}", fn="a.stl") == "已保存：a.stl"
    finally:
        i18n.set_lang("vi")
    assert i18n.tr("Mở DXF") == "Mở DXF"
