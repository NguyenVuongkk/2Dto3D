"""Kiểm thử hồi quy cho các sửa lỗi P0 và tính năng nâng cấp (CAD/STEP/DFM/Lắp ghép/i18n)."""
from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
import math
import os
import pathlib
import re

import ezdxf
import numpy as np
import pytest

from jig2d3d import i18n
from jig2d3d.core.assembly import (build_assembly, parse_block_name, save_assembly_step,
                                   save_positions)
from jig2d3d.core.model import JigModel, v_gap
from jig2d3d.core.rules import LayerRule, parse_layer
from jig2d3d.core.solid import build_solid, mesh_volume
from jig2d3d.core.step import build_step_shape, shape_volume
from jig2d3d.core.step_mesh import save_step_mesh


def _rect(space, layer, x, y, w, h, closed=True):
    space.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=closed,
                         dxfattribs={"layer": layer})


# ------------------------------------------------------------------ 1. rules.py
@pytest.mark.parametrize("name,kind,depth,chamfer,side", [
    ("F2-1", "F", 2.0, None, "F"),
    ("F3.0 - 01", "F", 3.0, None, "F"),
    ("F1.47+2.53-4.0", "F", 4.0, None, "F"),
    ("PHOI6", "PHOI", 6.0, None, "F"),
    ("PHOI_6.5", "PHOI", 6.5, None, "F"),
    ("PHOIHOP", "IGNORE", None, None, "F"),
    ("THR_1", "THR", None, None, "F"),
    ("THONG1", "THR", None, None, "F"),
    ("THONGSO", "IGNORE", None, None, "F"),
    ("BOT DAO VAT C0.2", "DAO", None, 0.2, "B"),
    ("激光", "LASER", None, None, "F"),
])
def test_rules_edge_cases(name, kind, depth, chamfer, side):
    r = parse_layer(name)
    assert (r.kind, r.depth, r.chamfer, r.side) == (kind, depth, chamfer, side)


# ------------------------------------------------------------------ 2. STEP đa cỡ vát & vát cục bộ
def test_step_multi_chamfer_adjacent_outer_corners(tmp_path):
    """2 cỡ vát khác nhau (VAT C2 + VAT C1) nằm trên 2 cạnh kề nhau đều vát đúng trong STEP."""
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    _rect(msp, "PHOI 6", 0, 0, 100, 80)
    msp.add_lwpolyline([(0, 0), (100, 0)], close=False, dxfattribs={"layer": "VAT C2"})
    msp.add_lwpolyline([(100, 0), (100, 80)], close=False, dxfattribs={"layer": "VAT C1"})
    fn = str(tmp_path / "mc.dxf")
    doc.saveas(fn)
    m = JigModel(fn)
    logs = []
    sh = build_step_shape(m, logs.append)
    v, t, _ = build_solid(m)
    assert any("Vát 2 cạnh" in s for s in logs)
    assert not any("Không vát được" in s for s in logs)
    assert abs(shape_volume(sh) - mesh_volume(v, t)) < 0.5


def test_step_partial_edge_chamfer(tmp_path):
    """Nét VAT ngắn hơn cạnh hốc vẫn được cắt vát chính xác trong STEP."""
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    _rect(msp, "PHOI 6", 0, 0, 100, 80)
    _rect(msp, "THR", 20, 20, 60, 40)
    msp.add_lwpolyline([(30, 20), (50, 20)], close=False, dxfattribs={"layer": "VAT C1"})
    fn = str(tmp_path / "partial.dxf")
    doc.saveas(fn)
    m = JigModel(fn)
    sh = build_step_shape(m)
    v, t, _ = build_solid(m)
    assert abs(shape_volume(sh) - mesh_volume(v, t)) < 0.5


# ------------------------------------------------------------------ 3. Nối LINE + ARC giữ cung thật
def test_chained_line_and_arc_preserves_true_arc_in_step(tmp_path):
    """Hốc vẽ bằng LINE + ARC rời sau khi tự nối vẫn giữ cung tròn thật ('A') cho STEP."""
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    _rect(msp, "PHOI 6", 0, 0, 100, 80)
    msp.add_line((30, 20), (30, 60), dxfattribs={"layer": "F2"})
    msp.add_arc((30, 40), 20, -90, 90, dxfattribs={"layer": "F2"})
    fn = str(tmp_path / "arc_chain.dxf")
    doc.saveas(fn)
    m = JigModel(fn)
    segs = m.segs["F2"][0]
    assert segs is not None and any(s[0] == "A" for s in segs)
    sh = build_step_shape(m)
    expect = 100 * 80 * 6 - (0.5 * math.pi * 20 ** 2) * 2
    assert abs(shape_volume(sh) - expect) < 0.2


# ------------------------------------------------------------------ 4. Vát có offset không báo mỏng giả
def test_offset_vat_no_false_positive_step_chamfer(tmp_path):
    """VAT 2+C1 BOT chỉ nằm ở z=2..3 (r=0..1); hốc F8.5 cách 2 mm có bề dày thật 1.5 mm -> không báo mỏng."""
    assert v_gap(2.0, 1.5, 3.0, math.pi / 4, z_top=2.0) == pytest.approx(math.hypot(1.0, 0.5))
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    _rect(msp, "PHOI 10", 0, 0, 100, 80)
    _rect(msp, "B2", 20, 20, 21.5, 40)
    _rect(msp, "B6", 20, 20, 20, 40)
    msp.add_lwpolyline([(40, 20), (40, 60)], close=False, dxfattribs={"layer": "VAT 2+C1 BOT"})
    _rect(msp, "F8.5", 42, 20, 13, 40)
    fn = str(tmp_path / "off_vat.dxf")
    doc.saveas(fn)
    m = JigModel(fn)
    assert not any("Hạ bậc–vát" in i.message or "chạm mặt vát" in i.message for i in m.issues)


# ------------------------------------------------------------------ 5. Kiểm tra góc trong & độ sâu vát
def test_internal_corner_radius_dfm_check(tmp_path):
    """Kiểm tra góc lõm sắc / cung lõm nhỏ hơn min_corner_r; mặc định (0) không báo."""
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    _rect(msp, "PHOI 6", 0, 0, 120, 80)
    _rect(msp, "F2", 10, 10, 40, 40)                                  # 4 góc vuông sắc -> phải báo
    _rect(msp, "F2", 20, 20, 10, 10)                                  # đảo bên trong: góc lồi ngoài -> không báo
    # hốc bo góc R=2.5 (đạt khi min_corner_r = 2.0, báo khi min_corner_r = 3.0)
    r, k = 2.5, math.tan(math.pi / 8)
    msp.add_lwpolyline([
        (60 + r, 10, 0), (100 - r, 10, k), (100, 10 + r, 0), (100, 50 - r, k),
        (100 - r, 50, 0), (60 + r, 50, k), (60, 50 - r, 0), (60, 10 + r, k),
    ], format="xyb", close=True, dxfattribs={"layer": "F3"})
    fn = str(tmp_path / "corner.dxf")
    doc.saveas(fn)
    m0 = JigModel(fn, min_corner_r=0.0)
    assert not any("góc trong" in i.message for i in m0.issues)
    m2 = JigModel(fn, min_corner_r=2.0)
    f2_warns = [i for i in m2.issues if "góc trong" in i.message and i.layer == "F2"]
    f3_warns = [i for i in m2.issues if "góc trong" in i.message and i.layer == "F3"]
    assert len(f2_warns) == 1 and len(f2_warns[0].spots) == 4
    assert not f3_warns
    m3 = JigModel(fn, min_corner_r=3.0)
    f3_warns_3 = [i for i in m3.issues if "góc trong" in i.message and i.layer == "F3"]
    assert len(f3_warns_3) == 1 and len(f3_warns_3[0].spots) == 4


def test_chamfer_depth_probe_includes_vtool(tmp_path):
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    _rect(msp, "PHOI 6", 0, 0, 100, 80)
    msp.add_line((20, 40), (80, 40), dxfattribs={"layer": "BOT V90 sau 2.0"})
    fn = str(tmp_path / "probe.dxf")
    doc.saveas(fn)
    m = JigModel(fn)
    assert m.chamfer_depth_at(50, 40, "B") == pytest.approx(2.0)
    assert m.chamfer_depth_at(50, 41, "B") == pytest.approx(1.0)
    assert m.chamfer_depth_at(50, 45, "B") == pytest.approx(0.0)


# ------------------------------------------------------------------ 6. Lắp ghép: 4 LINE, khe âm, vật liệu, chạm, laser, instancing
def test_lapghep_lines_negative_gap_material_and_laser_isolation(tmp_path):
    """Khung lapghep vẽ 4 LINE, khe âm, lưu vật liệu vào .lapghep.json, cô lập laser modelspace, trích lưới chạm."""
    assert parse_block_name("B_Tren1_-2").gap == -2.0
    assert parse_block_name("P1_CHOT_-1.5").gap == -1.5

    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_text("OUTSIDE_LASER", height=5, dxfattribs={"layer": "LASER", "insert": (20, 20)})
    pts = [(0, 0), (200, 0), (200, 200), (0, 200)]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        msp.add_line(a, b, dxfattribs={"layer": "lapghep"})
    b1 = doc.blocks.new("A_BASE")
    _rect(b1, "PHOI 10", 0, 0, 80, 80)
    _rect(b1, "F2", 10, 10, 30, 30)
    b2 = doc.blocks.new("B_Tren1_-2")
    _rect(b2, "PHOI 5", 0, 0, 30, 30)
    p = doc.blocks.new("P_CHOT_3")
    p.add_circle((0, 0), 2, dxfattribs={"layer": "PHOI 8"})
    msp.add_blockref("A_BASE", (10, 10))
    msp.add_blockref("B_Tren1_-2", (45, 45))   # lún 2 mm vào phần không có hốc -> chạm nhau
    msp.add_blockref("P_CHOT_3", (15, 15))
    msp.add_blockref("P_CHOT_3", (75, 75))
    fn = str(tmp_path / "asm_ext.dxf")
    doc.saveas(fn)

    m = JigModel(fn)
    assert len(m.asm_frames) == 1 and len(m.asm_inserts) == 4
    asm = build_assembly(m)
    base_part = next(x for x in asm.parts if x.block == "A_BASE")
    # không bị báo nhầm chữ LASER ở modelspace ngoài block
    assert not any("laser" in i.message.lower() for i in base_part.model.issues)
    # khe âm & lưới chạm nhau được trích xuất
    top_part = next(x for x in asm.parts if x.block == "B_Tren1_-2")
    assert (top_part.z0, top_part.z1) == (8.0, 13.0)
    assert any(ba == "A_BASE" and bb == "B_Tren1_-2" and len(it) > 0 for ba, bb, _, _, it in asm.interferences)
    # lưu và nạp lại vật liệu từ .lapghep.json
    base_part.material = "SUS304"
    save_positions(asm)
    asm2 = build_assembly(m)
    assert next(x for x in asm2.parts if x.block == "A_BASE").material == "SUS304"
    # xuất STEP lắp ráp dùng XCAF instancing: 2 chốt P_CHOT dùng chung 1 PRODUCT
    step_out = tmp_path / "asm_inst.step"
    vol = save_assembly_step(asm, str(step_out), "INST")
    txt = step_out.read_text(errors="ignore")
    assert txt.count("PRODUCT('P_CHOT'") == 1
    assert np.isclose(vol, asm.volume, rtol=2e-3)


# ------------------------------------------------------------------ 7. solid thread-safety & guard + step_mesh
def test_solid_thread_safety_and_invalid_depth_guard(tmp_path):
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    _rect(msp, "PHOI 6", 0, 0, 100, 80)
    msp.add_circle((50, 40), 15, dxfattribs={"layer": "F2"})
    fn = str(tmp_path / "th.dxf")
    doc.saveas(fn)
    m = JigModel(fn)

    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(build_solid, m, 0.0 if i % 2 == 0 else 0.05) for i in range(8)]
        vols = [mesh_volume(f.result()[0], f.result()[1]) for f in futs]
    expect = 100 * 80 * 6 - math.pi * 15 ** 2 * 2
    assert all(abs(v - expect) / expect < 0.01 for v in vols)

    # bước bảo vệ độ sâu <= 0 không làm crash Manifold
    m.set_rule("F2", LayerRule("F", depth=-2.0))
    m.analyze()
    v, t, _ = build_solid(m)
    assert np.isclose(mesh_volume(v, t), 100 * 80 * 6)

    # step_mesh nhiều hốc cùng độ sâu tạo khối hợp lệ
    m.overrides.clear()
    m.analyze()
    v, t, _ = build_solid(m, coarse=0.05)
    out = tmp_path / "mesh_ok.step"
    nf = save_step_mesh(str(out), v, t, "TEST")
    assert nf > 0 and out.stat().st_size > 1000


# ------------------------------------------------------------------ 9. Nhận diện mặt phẳng / mặt cong STEP
def test_read_step_planar_separates_plane_and_curved(tmp_path):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from jig2d3d.core.step import _occ, save_step
    from jig2d3d.core.step_part import read_step_planar

    o = _occ()
    gp, BP = o["gp"], o["BRepPrimAPI"]
    box = BP.BRepPrimAPI_MakeBox(gp.gp_Pnt(0, 0, 0), 40, 20, 10).Shape()
    dome = BP.BRepPrimAPI_MakeSphere(gp.gp_Pnt(20, 10, 10), 6).Shape()
    path = str(tmp_path / "mix.step")
    save_step(path, BRepAlgoAPI_Fuse(box, dome).Shape(), "MIX")
    _, _, tris, planar = read_step_planar(path)
    assert len(planar) == len(tris)
    assert planar.any() and (~planar).any()


# ------------------------------------------------------------------ 10. Kiểm tra bao phủ dịch i18n toàn bộ mã nguồn
def test_i18n_complete_coverage():
    """Mọi chuỗi literal gọi tr(), Bind.add() và Issue() trong jig2d3d/ phải có bản dịch tiếng Trung."""
    root = pathlib.Path(__file__).resolve().parents[1] / "jig2d3d"
    missing = []
    for p in root.rglob("*.py"):
        if p.name == "i18n.py":
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            s = None
            if isinstance(node.func, ast.Name) and node.func.id == "tr":
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    s = node.args[0].value
            elif isinstance(node.func, ast.Attribute) and node.func.attr == "add":
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                    s = node.args[1].value
            elif isinstance(node.func, ast.Name) and node.func.id == "Issue":
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                    s = node.args[1].value
            if s and s not in ("ISO",) and s not in i18n.ZH and i18n._by_pattern(s) is None:
                missing.append((p.name, s))
    assert not missing, f"Thiếu bản dịch 中文 trong i18n.py: {missing}"
    # kiểm tra bản dịch động của thông báo góc trong
    i18n.set_lang("zh")
    try:
        out = i18n.tr("Layer 'F2': góc trong sắc hoặc bán kính < 1 mm (4 vị trí).")
        assert not re.search("[ạảấầẩậắằẳặẹẻẽếềểễệịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹđ]", out), out
    finally:
        i18n.set_lang("vi")


def test_parallel_projection_and_six_views():
    """Chiếu vuông góc: 6 hướng nhìn thẳng tuyệt đối; đổi phối cảnh và phóng to giữ đúng khung hình."""
    from vtkmodules.vtkRenderingCore import vtkCamera

    from jig2d3d.ui import nav3d

    for key, (vector, up) in nav3d.VIEWS.items():
        if key != "ISO":
            assert sorted(map(abs, vector)) == [0, 0, 1] and np.dot(vector, up) == 0
    cam = vtkCamera()
    cam.SetPosition(0, 0, 100)
    nav3d.set_perspective(cam, False)
    half = np.tan(np.radians(cam.GetViewAngle()) / 2)
    assert cam.GetParallelProjection() and cam.GetParallelScale() == pytest.approx(100 * half)
    cam.SetParallelScale(50)
    nav3d.set_perspective(cam, True)
    assert not cam.GetParallelProjection() and cam.GetDistance() == pytest.approx(50 / half)
    # phóng 2 lần quanh điểm (10, 0): điểm đó đứng yên trên màn hình, camera không tiến vào mô hình
    pos, fp = nav3d.zoom_parallel((0, 0, 100), (0, 0, 0), (10, 0, 5), 2.0)
    assert np.allclose(fp, (5, 0, 0)) and np.allclose(pos, (5, 0, 100))


def test_asm_part_files_one_file_per_distinct_part():
    """Xuất riêng linh kiện của bộ lắp ghép: chi tiết giống nhau 1 file, tên theo mã bản vẽ, không trùng."""
    from types import SimpleNamespace

    from jig2d3d.core.batch import asm_part_files

    def part(code, t, vol):
        return SimpleNamespace(named=SimpleNamespace(code=code), bn=None, block=code, T=t, volume=vol, color="")

    parts = [part("JIG01", 5, 1000), part("JIG01", 5, 1000.2), part("CHOT", 8, 50), part("JIG01", 6, 1200)]
    parts[0].block, parts[3].block = "JIG01_BASE", "JIG01_Tren1"
    assert [name for _, name in asm_part_files(parts)] == ["JIG01_BASE", "CHOT", "JIG01_Tren1"]


def test_dwgdxf_launch_command(monkeypatch):
    """Công cụ DWG -> DXF mở thành tiến trình riêng: mã nguồn dùng -m, bản .exe dùng cờ --dwgdxf."""
    import sys

    dwgdxf = pytest.importorskip("jig2d3d.dwgdxf", reason="cần Windows", exc_type=ImportError)
    args, cwd = dwgdxf.command(minimized=True)
    assert args[1:] == ["-m", "jig2d3d.dwgdxf", "--minimized"] and os.path.isdir(os.path.join(cwd, "jig2d3d"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert dwgdxf.command()[0][1:] == ["--dwgdxf"]


def test_part_color_written_to_step(tmp_path):
    """Màu chọn cho linh kiện (bảng 30 màu) ghi vào file STEP; rỗng = tự động, không ghi màu."""
    from jig2d3d.core.batch import export_part_step
    from jig2d3d.core.part_colors import PART_COLORS, part_rgb

    assert 20 <= len(set(PART_COLORS)) == len(PART_COLORS) <= 30
    assert part_rgb("") is None and part_rgb("#ff0000") == (255, 0, 0)
    doc = ezdxf.new()
    doc.modelspace().add_lwpolyline([(0, 0), (40, 0), (40, 30), (0, 30)], close=True,
                                    dxfattribs={"layer": "PHOI 5"})
    doc.saveas(tmp_path / "m.dxf")
    m = JigModel(str(tmp_path / "m.dxf"))
    for mode in ("exact", "mesh"):
        red, auto = tmp_path / f"red_{mode}.step", tmp_path / f"auto_{mode}.step"
        assert export_part_step(m, str(red), "A", mode, color="#ff0000") == pytest.approx(40 * 30 * 5, abs=0.5)
        export_part_step(m, str(auto), "A", mode)
        assert "COLOUR" in red.read_text(errors="ignore")
        assert "COLOUR" not in auto.read_text(errors="ignore")


def test_material_chinese_name_and_part_alias(tmp_path):
    """Tên tiếng Trung của vật liệu hiện khi giao diện 中文; tên thay thế dùng cho chú thích bản vẽ."""
    from types import SimpleNamespace

    from jig2d3d import i18n
    from jig2d3d.core import materials as mt
    from jig2d3d.ui.asm_pdf import part_code

    cfg = mt.default_config()
    cfg.materials[0].zh = "铝合金"
    mt.set_materials_path(tmp_path / "vl.json")
    try:
        mt.save_config(cfg)
        assert mt.material_label("Nhôm") == "Nhôm"
        i18n.set_lang("zh")
        assert mt.material_label("Nhôm") == "铝合金"
    finally:
        i18n.set_lang("vi")
        mt.set_materials_path(None)

    p = SimpleNamespace(alias="", named=SimpleNamespace(code="A01"), bn=None, block="A01_Tren1_0")
    assert part_code(p) == "A01"
    p.alias = "Tấm ép"
    assert part_code(p) == "Tấm ép"


def test_v_tool_60_in_assembly_step(tmp_path):
    """Dao 60° ghi 'VAT V60 sau 2' (chữ C chỉ dành cho dao 90°); STEP lắp ráp phải có vát V."""
    from jig2d3d.core.assembly import build_assembly, save_assembly_step
    from jig2d3d.core.rules import parse_layer

    for name, angle in (("vat V60 sau 5", 60), ("vat V90 sau 5", 90), ("VAT V120 sau 5 BOT", 120)):
        r = parse_layer(name)
        assert (r.kind, r.angle, r.depth) == ("VTOOL", angle, 5)
    bad = parse_layer("VAT V60 C1")
    assert bad.kind == "VAT" and bad.notes and not parse_layer("VAT V90 C1").notes

    vols = []
    for tool in (False, True):
        doc = ezdxf.new()
        b = doc.blocks.new("A_BASE")
        b.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
        if tool:
            b.add_line((10, 20), (50, 20), dxfattribs={"layer": "VAT V60 sau 2"})
        m = doc.modelspace()
        m.add_lwpolyline([(0, 0), (200, 0), (200, 100), (0, 100)], close=True, dxfattribs={"layer": "lapghep"})
        m.add_blockref("A_BASE", (10, 10))
        p = tmp_path / f"a{int(tool)}.dxf"
        doc.saveas(p)
        asm = build_assembly(JigModel(str(p)))
        vols.append(save_assembly_step(asm, str(tmp_path / f"a{int(tool)}.step")))
    groove = vols[0] - vols[1]
    # rãnh chữ V: rộng 2·2·tan30, sâu 2, dài 40 (+ 2 đầu nón)
    assert groove == pytest.approx(2 * 2 * 0.57735 * 40, rel=0.08)


def test_blank_material_writes_nothing(tmp_path):
    """Chọn (để trống): không ghi vật liệu / khối lượng của linh kiện đó, nhớ lại được khi mở lại."""
    from PySide6 import QtWidgets

    from jig2d3d.core.assembly import build_assembly, save_positions
    from jig2d3d.ui.asm_panel import MaterialBox
    from jig2d3d.ui.asm_pdf import bom_rows, heading_text

    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    box = MaterialBox("")
    assert box.currentData() == "" and box.currentText() == "(để trống)"
    doc = ezdxf.new()
    for n, w in (("A_BASE", 80), ("B_Tren1_0", 30)):
        b = doc.blocks.new(n)
        b.add_lwpolyline([(0, 0), (w, 0), (w, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (300, 0), (300, 100), (0, 100)], close=True, dxfattribs={"layer": "lapghep"})
    m.add_blockref("A_BASE", (10, 10))
    m.add_blockref("B_Tren1_0", (150, 10))
    p = tmp_path / "m.dxf"
    doc.saveas(p)
    asm = build_assembly(JigModel(str(p)))
    part = next(q for q in asm.parts if q.block == "B_Tren1_0")
    part.material = ""
    assert part.mass_g == 0
    rows = bom_rows(asm)
    blank = next(r for r in rows if r[1] == "B")
    assert blank[6] == "" and blank[8] == ""
    head = heading_text(asm, "m")[1]
    assert "(100%)" in head[1] and "≥ " in head[2]
    save_positions(asm)
    again = build_assembly(JigModel(str(p)))
    assert next(q for q in again.parts if q.block == "B_Tren1_0").material == ""

