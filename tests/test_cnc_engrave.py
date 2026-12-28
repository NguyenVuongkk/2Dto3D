"""Layer 'CNC khac chu' / 'CNC 刻字': nét và chữ khắc bằng dao vát 90° sâu 0.15 mm."""
import ezdxf
import pytest

from jig2d3d.core.model import JigModel
from jig2d3d.core.rules import parse_layer
from jig2d3d.core.solid import build_solid, mesh_volume


@pytest.mark.parametrize("name, angle, depth, side", [
    ("CNC khac chu", 90, 0.15, "F"),
    ("cnc khắc chữ", 90, 0.15, "F"),
    ("CNC_KHAC_CHU", 90, 0.15, "F"),
    ("CNC khac chu BOT", 90, 0.15, "B"),
    ("BOT_CNC_KHAC_CHU", 90, 0.15, "B"),
    ("CNC khac chu V60 sau 0.2", 60, 0.2, "F"),
    ("CNC 刻字", 90, 0.15, "F"),
    ("cnc刻字", 90, 0.15, "F"),
    ("CNC_刻字", 90, 0.15, "F"),
    ("CNC 刻字 BOT", 90, 0.15, "B"),
    ("BOT CNC 刻字", 90, 0.15, "B"),
    ("CNC 刻字 V60 sau 0.2", 60, 0.2, "F"),
])
def test_parse(name, angle, depth, side):
    r = parse_layer(name)
    assert (r.kind, r.angle, r.depth, r.side) == ("VTOOL", angle, depth, side)


def test_other_names_unchanged():
    assert parse_layer("CNC").kind == "IGNORE"
    assert parse_layer("CNC khac chung").kind == "IGNORE"
    assert parse_layer("刻字").kind == "LASER"


def _model(tmp_path, fill):
    doc = ezdxf.new(setup=True, units=4)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True, dxfattribs={"layer": "PHOI 5"})
    fill(msp)
    path = tmp_path / "a.dxf"
    doc.saveas(path)
    return JigModel(str(path))


@pytest.mark.parametrize("layer", ["CNC khac chu", "CNC khac chu BOT", "CNC 刻字", "CNC 刻字 BOT"])
def test_line_groove(tmp_path, layer):
    m = _model(tmp_path, lambda s: s.add_line((10, 30), (60, 30), dxfattribs={"layer": layer}))
    assert not m.issues
    v, t, _ = build_solid(m)
    # rãnh chữ V 90°: tiết diện d², thêm 1 nón (2 nửa) ở hai đầu
    assert 100 * 60 * 5 - mesh_volume(v, t) == pytest.approx(50 * 0.15 ** 2 + 3.1416 * 0.15 ** 3 / 3, abs=2e-3)


def test_text_is_engraved_only_inside_plate(tmp_path):
    def fill(s):
        s.add_text("AB", height=8, dxfattribs={"layer": "CNC khac chu", "insert": (10, 10)})
        s.add_text("NGOAI", height=8, dxfattribs={"layer": "CNC khac chu", "insert": (10, -40)})
    m = _model(tmp_path, fill)
    paths = m.tool_paths["CNC khac chu"]
    assert paths and all(p[:, 1].min() > 0 for p, _ in paths)
    v, t, _ = build_solid(m)
    assert 100 * 60 * 5 - mesh_volume(v, t) > 0.5
    assert v[t][:, :, 2].max() == pytest.approx(5)
    assert any(abs(z - 4.85) < 1e-6 for z in v[:, 2])


def test_text_step_with_v_grooves(tmp_path):
    pytest.importorskip("OCP")
    from test_step_surfaces import _faces
    from jig2d3d.core.assembly import build_assembly, save_assembly_step
    doc = ezdxf.new(setup=True, units=4)
    doc.layers.add("CNC khac chu")                 # CAD luôn khai báo layer trong bảng LAYER
    b = doc.blocks.new("A_BASE")
    b.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True, dxfattribs={"layer": "PHOI 5"})
    b.add_text("AB8", height=8, dxfattribs={"layer": "CNC khac chu", "insert": (10, 10)})
    msp = doc.modelspace()
    msp.add_lwpolyline([(-50, -50), (150, -50), (150, 150), (-50, 150)], close=True, dxfattribs={"layer": "lapghep"})
    msp.add_blockref("A_BASE", (0, 0))
    path = tmp_path / "a.dxf"
    doc.saveas(path)
    asm = build_assembly(JigModel(str(path)))
    save_assembly_step(asm, str(tmp_path / "a.step"))
    vol, valid, _ = _faces(tmp_path / "a.step")
    v, t, _ = build_solid(asm.parts[0].model)
    assert valid and 30000 - vol == pytest.approx(30000 - mesh_volume(v, t), rel=0.05)
    assert 30000 - vol > 0.5


def test_warns_on_milled_area(tmp_path):
    def fill(s):
        s.add_lwpolyline([(5, 5), (50, 5), (50, 50), (5, 50)], close=True, dxfattribs={"layer": "F2"})
        s.add_line((10, 30), (40, 30), dxfattribs={"layer": "CNC khac chu"})
    m = _model(tmp_path, fill)
    assert any("khắc CNC nằm trên vùng phay" in i.message for i in m.issues)
