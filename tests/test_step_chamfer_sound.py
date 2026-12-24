"""STEP 'Chính xác' phải có đủ mặt vát như hình 3D, và không bao giờ ra khối hỏng."""
import ezdxf
import pytest

from jig2d3d.core import batch, solid, step, step_part
from jig2d3d.core.model import JigModel


def volumes(path):
    pm = JigModel(str(path))
    v, t, _ = solid.build_solid(pm)
    notes = []
    out = str(path)[:-4] + ".step"
    batch.export_part_step(pm, out, "x", notes=notes)
    return solid.mesh_volume(v, t), step.shape_volume(step_part.read_step_shape(out)), notes


@pytest.mark.parametrize("c, real", ((2, 5960.0), (5, 5750.0), (6, 5640.0)))
def test_chamfer_as_big_as_the_pocket_depth(tmp_path, c, real):
    """Vát C bằng / lớn hơn chiều sâu hốc: OpenCascade không vát được, trước đây STEP thiếu hẳn mặt vát."""
    d = ezdxf.new()
    m = d.modelspace()
    m.add_lwpolyline([(0, 0), (40, 0), (40, 20), (0, 20)], close=True, dxfattribs={"layer": "PHOI 10"})
    m.add_lwpolyline([(20, 0), (40, 0), (40, 20), (20, 20)], close=True, dxfattribs={"layer": "F5"})
    m.add_line((20, 0), (20, 20), dxfattribs={"layer": f"vat C{c}"})
    d.saveas(tmp_path / "a.dxf")
    mesh, got, notes = volumes(tmp_path / "a.dxf")
    assert mesh == pytest.approx(real, abs=1.5) and got == pytest.approx(mesh, abs=1.5)
    assert not [n for n in notes if "Không vát được" in n[1]]


@pytest.mark.parametrize("gap", (0.15, 0.3, 0.5, 1.0))
def test_two_chamfered_holes_side_by_side(tmp_path, gap):
    """2 mép vát sát nhau: OpenCascade báo xong nhưng khối hỏng (mất 17% thể tích, có khi sập cả chương trình)."""
    d = ezdxf.new()
    m = d.modelspace()
    m.add_lwpolyline([(0, 0), (80, 0), (80, 60), (0, 60)], close=True, dxfattribs={"layer": "PHOI 8 vat C0.5"})
    m.add_circle((25, 30), 8, dxfattribs={"layer": "THR vat C0.5"})
    x = 33 + gap
    m.add_lwpolyline([(x, 22), (x + 20, 22), (x + 20, 38), (x, 38)], close=True, dxfattribs={"layer": "THR vat C0.5 BOT"})
    d.saveas(tmp_path / "a.dxf")
    mesh, got, _ = volumes(tmp_path / "a.dxf")
    assert got == pytest.approx(mesh, rel=2e-3)


def test_step_overwritten_while_reading_is_not_cached(tmp_path, monkeypatch):
    """CAD ghi đè file STEP đúng lúc đang đọc: đệm trên đĩa không được giữ khối cũ dưới tên file mới."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from jig2d3d.core import step_cache
    monkeypatch.setattr(step_cache, "MIN_SIZE", 0)
    f, new = str(tmp_path / "x.step"), str(tmp_path / "moi.step")
    step.save_step(f, BRepPrimAPI_MakeBox(10.0, 20.0, 5.0).Shape())
    step.save_step(new, BRepPrimAPI_MakeBox(60.0, 40.0, 6.0).Shape())
    real, once = step_part.read_step_shape, []

    def read(path):
        shape = real(path)
        if not once:
            once.append(1)
            open(f, "wb").write(open(new, "rb").read() + b"\n")
        return shape
    monkeypatch.setattr(step_part, "read_step_shape", read)
    step_part.load_step_part(f)
    step_part._MEM.clear()
    assert step_part.load_step_part(f).verts.max(axis=0).round(3).tolist() == [60.0, 40.0, 6.0]


@pytest.mark.parametrize("bulge", (0.41421356, 0.0))
@pytest.mark.parametrize("native", (True, False))
def test_chamfer_around_a_corner_has_no_wedge_gaps(tmp_path, monkeypatch, bulge, native):
    """Vát quanh góc hốc có vật liệu phía ngoài (bo tròn hoặc nhọn), C = chiều sâu hốc: cắt từng lăng trụ dọc cung thì hở
    các khe hình nêm, STEP thừa vật liệu. Bo tròn thành mặt côn, góc nhọn thành nón quanh đỉnh."""
    d = ezdxf.new()
    m = d.modelspace()
    m.add_lwpolyline([(0, 0), (60, 0), (60, 60), (0, 60)], close=True, dxfattribs={"layer": "PHOI 10"})
    k = 6 if bulge else 0
    ring = ([(20, 20, 0), (40 - k, 20, bulge), (40, 20 + k, 0), (40, 40 - k, bulge), (40 - k, 40, 0), (20, 40, 0)] if k
            else [(20, 20, 0), (40, 20, 0), (40, 40, 0), (20, 40, 0)])
    for lay in ("F5", "vat C5"):
        m.add_lwpolyline(ring, format="xyb", close=True, dxfattribs={"layer": lay})
    d.saveas(tmp_path / "a.dxf")
    if not native:
        real = step._apply_chamfers
        monkeypatch.setattr(step, "_apply_chamfers", lambda o, m, s, specs, ref, plain=(): real(
            o, m, s, specs, ref, plain=range(len(specs))))
    mesh, got, notes = volumes(tmp_path / "a.dxf")
    assert got == pytest.approx(mesh, abs=4.0) and not [n for n in notes if "khác hình 3D" in n[1] or "Không vát" in n[1]]


def test_wrong_boolean_result_is_caught(tmp_path, monkeypatch):
    """OpenCascade trừ nhiều khối 1 lượt có khi bỏ sót mà không báo: soi với hình 3D rồi trừ lại từng khối; vẫn sai thì
    thay bằng khối dựng từ hình 3D và ghi chú cho người dùng."""
    d = ezdxf.new()
    m = d.modelspace()
    m.add_lwpolyline([(0, 0), (60, 0), (60, 60), (0, 60)], close=True, dxfattribs={"layer": "PHOI 10"})
    for x in (10, 30, 50):
        m.add_circle((x, 30), 5, dxfattribs={"layer": "THR"})
    d.saveas(tmp_path / "a.dxf")
    real = step._bool
    monkeypatch.setattr(step, "_bool", lambda o, cls, a, tools, fuzzy=0.0: real(o, cls, a, tools[:1]))
    mesh, got, notes = volumes(tmp_path / "a.dxf")
    assert got == pytest.approx(mesh, rel=1e-3) and not notes
    monkeypatch.setattr(step, "_bool", lambda o, cls, a, tools, fuzzy=0.0: a[0])
    mesh, got, notes = volumes(tmp_path / "a.dxf")
    assert got == pytest.approx(mesh, rel=2e-3) and any(n[1].startswith("Khối chính xác bị sai ở quanh X ") for n in notes)
    monkeypatch.setattr(step, "_from_mesh", lambda model: None)
    notes = volumes(tmp_path / "a.dxf")[2]
    assert any(n[1].startswith("File STEP khác hình 3D ở quanh X ") for n in notes)


def test_empty_result_of_a_cut_is_not_taken_as_valid(tmp_path):
    """Phép trừ hỏng có khi trả về khối rỗng mà OpenCascade vẫn coi là hợp lệ."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.TopoDS import TopoDS_Compound
    empty = TopoDS_Compound()
    BRep_Builder().MakeCompound(empty)
    assert not step._valid(empty) and step._valid(BRepPrimAPI_MakeBox(1.0, 1.0, 1.0).Shape())


@pytest.mark.parametrize("at", ((0, 0), (25000, 18000)))
def test_step_does_not_depend_on_where_the_part_is_drawn(tmp_path, at):
    """Khối dựng ở góc phôi: bản vẽ đặt xa gốc toạ độ vẫn ra đúng khối, đúng gốc."""
    d = ezdxf.new()
    m = d.modelspace()
    x, y = at
    m.add_lwpolyline([(x, y), (x + 60, y), (x + 60, y + 40), (x, y + 40)], close=True, dxfattribs={"layer": "PHOI 8"})
    m.add_circle((x + 20, y + 20), 6, dxfattribs={"layer": "F3 vat C1"})
    m.add_circle((x + 45, y + 20), 5, dxfattribs={"layer": "THR"})
    d.saveas(tmp_path / "a.dxf")
    mesh, got, notes = volumes(tmp_path / "a.dxf")
    assert got == pytest.approx(mesh, rel=1e-3) and not [n for n in notes if "Vát" not in n[1]]
    v = step_part._mesh(step_part.read_step_shape(str(tmp_path / "a.step")))[0]
    assert v.min(axis=0).round(3).tolist() == [0, 0, 0] and v.max(axis=0).round(3).tolist() == [60, 40, 8]
