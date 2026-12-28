"""Nhập linh kiện STEP thành block 2D rồi lắp ghép lại bằng đúng khối 3D gốc."""
import math
import os

import ezdxf
import numpy as np
import pytest

from jig2d3d.core.assembly import build_assembly, save_assembly_step
from jig2d3d.core.model import JigModel
from jig2d3d.core.step import _occ, save_step, shape_volume
from jig2d3d.core.step_part import UP_AXES, load_step_part, make_block_dxf, orientation_code, orientation_matrix

# khối 40 × 20 × 10, lỗ thông Ø8, đỉnh có vòm cầu (mặt cong 3D) cao thêm 4
BOX = 40 * 20 * 10 - math.pi * 4 ** 2 * 10


@pytest.fixture
def step_file(tmp_path):
    o = _occ()
    gp, BP = o["gp"], o["BRepPrimAPI"]
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    box = BP.BRepPrimAPI_MakeBox(gp.gp_Pnt(100, 200, 50), 40, 20, 10).Shape()      # đặt lệch gốc
    hole = BP.BRepPrimAPI_MakeCylinder(
        gp.gp_Ax2(gp.gp_Pnt(110, 210, 40), gp.gp_Dir(0, 0, 1)), 4, 30).Shape()
    dome = BP.BRepPrimAPI_MakeSphere(gp.gp_Pnt(130, 210, 58), 6).Shape()           # nhô lên tới z = 64
    shape = BRepAlgoAPI_Cut(BRepAlgoAPI_Fuse(box, dome).Shape(), hole).Shape()
    path = str(tmp_path / "VOM-01.step")
    save_step(path, shape, "VOM-01")
    return path


def _assembly(tmp_path, block_dxf, **insert):
    """Bản vẽ lắp ghép: tấm nền 200×200×5 + block lấy từ file 3D đặt tại (50, 60)."""
    doc = ezdxf.readfile(block_dxf)          # như người dùng chép block sang bản vẽ lắp ghép
    msp = doc.modelspace()
    msp.delete_all_entities()
    base = doc.blocks.new("NEN_BASE")
    base.add_lwpolyline([(0, 0), (200, 0), (200, 200), (0, 200)], close=True, dxfattribs={"layer": "PHOI 5"})
    msp.add_lwpolyline([(-50, -50), (250, -50), (250, 250), (-50, 250)], close=True,
                       dxfattribs={"layer": "lapghep"})
    msp.add_blockref("NEN_BASE", (0, 0))
    msp.add_blockref("VOM-01", (50, 60), dxfattribs=insert)
    path = tmp_path / "lap.dxf"
    doc.saveas(path)
    return build_assembly(JigModel(str(path)))


def test_step_becomes_block(tmp_path, step_file):
    out = str(tmp_path / "khoi.dxf")
    assert make_block_dxf([step_file], out) == ["VOM-01"]
    m = JigModel(out)
    assert m.plate is not None and np.isclose(m.thickness, 14, atol=0.05)      # góc bao dời về gốc
    x0, y0, x1, y1 = m.plate.bounds
    assert np.allclose((x0, y0, x1, y1), (0, 0, 40, 20), atol=0.05)
    assert m.doc.layers.get("THR").color == 6


def test_choose_x_and_y_decides_z(tmp_path, step_file):
    """Người dùng chọn X, Y -> Z = X × Y; linh kiện xoay theo và hướng được lưu vào block."""
    code = orientation_code((0, 1, 0), (0, 0, 1))           # X bản vẽ = Y của file, Y bản vẽ = Z của file
    assert np.allclose(orientation_matrix(code)[2], (1, 0, 0))
    part = load_step_part(step_file, code)
    assert np.allclose(part.verts.max(axis=0), (20, 14, 40), atol=0.05)
    make_block_dxf([step_file], str(tmp_path / "khoi.dxf"), [code])
    a = _assembly(tmp_path, tmp_path / "khoi.dxf")
    p = {p.block: p for p in a.parts}["VOM-01"]
    assert np.allclose(p.plate.bounds, (50, 60, 70, 74), atol=0.05) and np.isclose(p.T, 40, atol=0.05)


def test_tilted_orientation_and_bad_input():
    s = math.sqrt(0.5)
    R = orientation_matrix(orientation_code((s, s, 0), (-s, s, 0)))      # linh kiện vẽ nghiêng 45°
    assert np.allclose(R @ R.T, np.eye(3), atol=1e-6) and np.isclose(np.linalg.det(R), 1)
    for code in UP_AXES:
        assert np.isclose(np.linalg.det(orientation_matrix(code)), 1)
    with pytest.raises(ValueError):
        orientation_matrix(orientation_code((1, 0, 0), (1, 0, 0)))


def test_up_axis(step_file):
    part = load_step_part(step_file, "Y+")          # trục Y của file thành chiều cao
    assert np.isclose(part.height, 20, atol=0.05)


@pytest.mark.parametrize("insert, bounds", [
    ({}, (50, 60, 90, 80)),
    ({"rotation": 90}, (30, 60, 50, 100)),
    ({"xscale": -1}, (10, 60, 50, 80)),               # lật gương
])
def test_assembly_follows_block_position(tmp_path, step_file, insert, bounds):
    make_block_dxf([step_file], str(tmp_path / "khoi.dxf"))
    a = _assembly(tmp_path, tmp_path / "khoi.dxf", **insert)
    part = {p.block: p for p in a.parts}["VOM-01"]
    assert part.shape is not None
    assert np.allclose(part.plate.bounds, bounds, atol=0.05)
    assert np.allclose(part.world_verts()[:, :2].min(axis=0), bounds[:2], atol=0.05)
    assert np.isclose(part.T, 14, atol=0.05)
    assert part.volume > BOX                          # giữ được vòm cong, không phải khối đùn phẳng
    assert np.isclose(part.volume, shape_volume(part.shape), rtol=0.01)


def test_assembly_step_export_uses_original_solid(tmp_path, step_file):
    make_block_dxf([step_file], str(tmp_path / "khoi.dxf"))
    a = _assembly(tmp_path, tmp_path / "khoi.dxf", rotation=30)
    vol = save_assembly_step(a, str(tmp_path / "asm.step"), "BO")
    assert np.isclose(vol, 200 * 200 * 5 + shape_volume(load_step_part(step_file).shape), rtol=1e-3)


def test_missing_step_file_is_reported(tmp_path, step_file):
    make_block_dxf([step_file], str(tmp_path / "khoi.dxf"))
    os.remove(step_file)
    a = _assembly(tmp_path, tmp_path / "khoi.dxf")
    assert any("không tìm thấy file 3D" in i.message for i in a.errors)
    assert len(a.parts) == 2                          # vẫn dựng tạm theo hình 2D


def test_chon_net_mat_truoc_sau(tmp_path):
    """Khối 40×30×10: hốc tròn R5 mặt trên, hốc tròn R3 mặt đáy."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    shape = BRepPrimAPI_MakeBox(40, 30, 10).Shape()
    for x, z, r in ((10, 7, 5), (30, 0, 3)):
        axis = gp_Ax2(gp_Pnt(x, 15, z), gp_Dir(0, 0, 1))
        shape = BRepAlgoAPI_Cut(shape, BRepPrimAPI_MakeCylinder(axis, r, 3).Shape()).Shape()
    path = str(tmp_path / "hai_mat.step")
    w = STEPControl_Writer()
    w.Transfer(shape, STEPControl_AsIs)
    w.Write(path)

    seen = {}
    for mode in ("all", "front", "back"):
        out = str(tmp_path / f"{mode}.dxf")
        make_block_dxf([path], out, edges=mode)
        circles = next(b for b in ezdxf.readfile(out).blocks if b.name == "hai_mat").query("CIRCLE")
        xs = [e.dxf.center.x for e in circles]                  # miệng hốc là đường tròn thật
        seen[mode] = (any(4 < x < 16 for x in xs), any(26 < x < 34 for x in xs))
    assert seen == {"all": (True, True), "front": (True, False), "back": (False, True)}


def test_block_lay_ca_net_goc_bo_va_duong_bao_mat_cong(tmp_path):
    """Khối 40×30×10 bo tròn 1 cạnh đứng và 1 cạnh trên (R4), thêm trụ Ø8 nằm ngang trên đỉnh."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from jig2d3d.core.step import _fn

    box = BRepPrimAPI_MakeBox(40, 30, 10).Shape()
    fillet = BRepFilletAPI_MakeFillet(box)
    ex = TopExp_Explorer(box, TopAbs_EDGE)
    while ex.More():
        fillet.Add(4, _fn(TopoDS, "Edge")(ex.Current()))      # bo mọi cạnh: toàn cạnh tiếp tuyến
        ex.Next()
    rod = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(10, 15, 13), gp_Dir(1, 0, 0)), 4, 20).Shape()
    path = str(tmp_path / "bo.step")
    save_step(path, BRepAlgoAPI_Fuse(fillet.Shape(), rod).Shape(), "bo")

    out = str(tmp_path / "khoi.dxf")
    make_block_dxf([path], out, edges="front")
    block = next(b for b in ezdxf.readfile(out).blocks if b.name == "bo")
    net = [e for e in block.query("LINE") if e.dxf.layer == "STEP_NET"]
    flat_x = {round(e.dxf.start.x, 1) for e in net if abs(e.dxf.start.x - e.dxf.end.x) < 1e-3}
    rod_y = {round(e.dxf.start.y, 1) for e in net if abs(e.dxf.start.y - e.dxf.end.y) < 1e-3}
    assert {4.0, 36.0} <= flat_x                     # đường ranh mặt phẳng – mặt bo
    assert {11.0, 19.0} <= rod_y                     # đường bao 2 bên của trụ nằm ngang
    (outline,) = block.query("LWPOLYLINE[layer!='STEP_NET']")
    assert any(b for _, _, b in outline.get_points("xyb"))                 # cung góc bo trên viền là cung thật
    keys = [(tuple(np.round(e.dxf.start, 3)), tuple(np.round(e.dxf.end, 3))) for e in net]
    assert len(keys) == len(set(keys))


def test_chon_huong_oc_bang_mot_mat_dau(tmp_path, monkeypatch):
    """Ốc đầu lục giác nằm ngang: không có 2 mặt bên vuông góc -> bấm mặt đầu rồi chọn hướng lên / xuống."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from PySide6 import QtWidgets
    from jig2d3d.ui import orient_dialog

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    class Plotter(QtWidgets.QWidget):               # không mở khung VTK thật khi test
        def __init__(self):
            super().__init__()
            self.interactor = QtWidgets.QWidget()
            self.camera = self
            self.render = self.close_all = lambda *a, **k: None

        def add_mesh(self, *a, **k):
            return object()

        def __getattr__(self, name):
            return lambda *a, **k: None

    monkeypatch.setattr(orient_dialog, "make_plotter", lambda *a: (Plotter(), None))
    monkeypatch.setattr(orient_dialog, "make_view_bar", lambda *a, **k: QtWidgets.QWidget())
    axis = gp_Dir(1, 0, 0)                          # thân ốc nằm dọc trục X của file, đầu ốc ở phía -X
    head = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 0), axis), 5, 4).Shape()
    body = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(4, 0, 0), axis), 2.5, 20).Shape()
    path = str(tmp_path / "oc.step")
    save_step(path, BRepAlgoAPI_Fuse(head, body).Shape(), "oc")

    dlg = orient_dialog.OrientDialog(None, path, edge_mode="front")
    assert not dlg.up_btn.isEnabled()
    dlg.pick_cell(int(np.flatnonzero(dlg.planar & (dlg.normals[:, 0] < -0.99))[0]))     # mặt đầu ốc
    assert dlg.up_btn.isEnabled()
    for up, z in ((True, (-1, 0, 0)), (False, (1, 0, 0))):
        dlg.set_vertical(up)
        assert np.allclose(np.cross(dlg.x, dlg.y), z)
        dlg.rotate_90()
        assert np.allclose(np.cross(dlg.x, dlg.y), z)          # xoay quanh Z, không lật
    dlg.clear()                                     # tấm / khối thường: bấm mặt Z trước, mặt X sau

    def pick(n):
        dlg.pick_cell(int(np.flatnonzero(dlg.planar & (dlg.normals @ np.array(n, float) > 0.99))[0]))
    pick((-1, 0, 0))
    assert np.allclose(dlg.z, (-1, 0, 0)) and "hướng X" in dlg.step_lb.text()
    pick((1, 0, 0))                                 # song song với Z: không nhận
    assert dlg.err_lb.text() and not dlg.done_choosing and not dlg.ok.isEnabled()
    dlg.set_vertical(True)                          # bỏ dở Z rồi dùng nút: theo mặt vừa bấm
    assert dlg.done_choosing and dlg.z is None
    dlg.keep_file_axes()
    dlg.clear()
    pick((-1, 0, 0))
    dlg.set_vertical(True)
    dlg.accept()
    assert np.isclose(load_step_part(path, dlg.code).height, 24, atol=0.05)
    app.processEvents()


def test_vien_va_lo_la_cung_tron_that(tmp_path):
    """Tấm 40×30×10 bo 4 góc đứng R5, lỗ thông Ø8; thêm trụ Ø20: viền / lỗ là cung thật, không có nét đè lên."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from jig2d3d.core.step import _fn
    from OCP.BRep import BRep_Tool
    from OCP.TopExp import TopExp

    def axis(x, y):
        return gp_Ax2(gp_Pnt(x, y, 0), gp_Dir(0, 0, 1))

    box = BRepPrimAPI_MakeBox(40, 30, 10).Shape()
    fillet = BRepFilletAPI_MakeFillet(box)
    ex = TopExp_Explorer(box, TopAbs_EDGE)
    while ex.More():
        edge = _fn(TopoDS, "Edge")(ex.Current())
        a, b = (_fn(BRep_Tool, "Pnt")(_fn(TopExp, f)(edge)) for f in ("FirstVertex", "LastVertex"))
        if abs(a.Z() - b.Z()) > 1:                      # chỉ cạnh đứng
            fillet.Add(5, edge)
        ex.Next()
    plate = BRepAlgoAPI_Cut(fillet.Shape(), BRepPrimAPI_MakeCylinder(axis(12, 15), 4, 10).Shape()).Shape()
    paths = [str(tmp_path / "tam.step"), str(tmp_path / "tru.step")]
    save_step(paths[0], plate, "tam")
    save_step(paths[1], BRepPrimAPI_MakeCylinder(axis(0, 0), 10, 6).Shape(), "tru")
    out = str(tmp_path / "khoi.dxf")
    make_block_dxf(paths, out)
    blocks = ezdxf.readfile(out).blocks

    tam = list(blocks.get("tam"))
    hole = [e for e in tam if e.dxftype() == "CIRCLE"]
    assert [(e.dxf.layer, round(e.dxf.radius, 3)) for e in hole] == [("THR", 4.0)]
    assert np.allclose(hole[0].dxf.center, (12, 15, 0), atol=1e-3)
    (outline,) = [e for e in tam if e.dxftype() == "LWPOLYLINE"]
    bulges = [b for _, _, b in outline.get_points("xyb") if abs(b) > 1e-9]
    assert len(outline) == 8 and np.allclose(np.abs(bulges), math.tan(math.pi / 8), atol=1e-3)
    assert not [e for e in tam if e.dxf.layer == "STEP_NET"]        # khối đùn thẳng: mọi nét đều trùng viền / lỗ

    (tru,) = list(blocks.get("tru"))
    assert tru.dxftype() == "CIRCLE" and math.isclose(tru.dxf.radius, 10, abs_tol=1e-3)
    assert tru.has_xdata("JIG2D3D")

    a = build_assembly_of(tmp_path, out, "tam")
    assert np.allclose(a.plate.bounds, (50, 60, 90, 90), atol=0.05)


def build_assembly_of(tmp_path, block_dxf, name):
    doc = ezdxf.readfile(block_dxf)
    msp = doc.modelspace()
    msp.delete_all_entities()
    msp.add_lwpolyline([(-50, -50), (250, -50), (250, 250), (-50, 250)], close=True,
                       dxfattribs={"layer": "lapghep"})
    msp.add_blockref(name, (50, 60))
    path = tmp_path / "lap2.dxf"
    doc.saveas(path)
    asm = build_assembly(JigModel(str(path)))
    return {p.block: p for p in asm.parts}[name]


def test_bo_nho_dem_step(tmp_path, monkeypatch):
    """Lần 2 đọc từ đệm (không đọc lại file STEP), kết quả như lần đầu; file STEP đổi thì đọc lại."""
    import os

    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    from jig2d3d.core import step_cache, step_part
    from jig2d3d.core.step import shape_volume

    path = str(tmp_path / "hop.step")
    w = STEPControl_Writer()
    w.Transfer(BRepPrimAPI_MakeBox(10, 20, 5).Shape(), STEPControl_AsIs)
    w.Write(path)
    monkeypatch.setattr(step_cache, "MIN_SIZE", 0)
    reads = []
    real = step_part.read_step_shape
    monkeypatch.setattr(step_part, "read_step_shape", lambda p: reads.append(p) or real(p))

    a = step_part.load_step_part(path)
    b = step_part.load_step_part(path)
    assert len(reads) == 1
    assert (a.verts == b.verts).all() and (a.tris == b.tris).all()
    assert b.outline.equals(a.outline)
    assert shape_volume(b.shape) == pytest.approx(1000.0)

    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    step_part.load_step_part(path)
    assert len(reads) == 2
