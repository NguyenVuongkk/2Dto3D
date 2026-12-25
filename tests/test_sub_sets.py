"""Bộ phụ gom thành block to '<tên>_Z<cao>' ghép vào bộ chính trong cùng khung 'lapghep' (core/groups.Tier)."""
import ezdxf
import pytest
from test_groups import _rect

from jig2d3d import i18n
from jig2d3d.core.asm_views import export_front_view
from jig2d3d.core.assembly import build_assembly, explode_offsets, save_assembly_step
from jig2d3d.core.model import JigModel


def _doc(main="BOCHINH"):
    """Bộ chính: tấm 100×60 dày 10, trụ nhô 8. Bộ phụ (định nghĩa SUB): tấm 80×40 dày 5, miếng dày 3 nằm trên."""
    doc = ezdxf.new("R2018", units=4)
    _rect(doc.blocks.new("D1_BASE"), "PHOI 10", 0, 0, 100, 60)
    _rect(doc.blocks.new("D2_Z8"), "PHOI 8", 0, 0, 10, 10)
    _rect(doc.blocks.new("T1_BASE"), "PHOI 5", 0, 0, 80, 40)
    _rect(doc.blocks.new("T2_Z3"), "PHOI 3", 0, 0, 20, 6)
    big = doc.blocks.new(main)
    big.add_blockref("D1_BASE", (0, 0))
    big.add_blockref("D2_Z8", (45, 25))
    _rect(doc.modelspace(), "lapghep", -100, -100, 500, 300)
    doc.modelspace().add_blockref(main, (0, 0))
    return doc


def _sub(doc, name, at=(10, 10), into=None, **attribs):
    if name not in doc.blocks:
        blk = doc.blocks.new(name)
        blk.add_blockref("T1_BASE", (0, 0))
        blk.add_blockref("T2_Z3", (5, 5))
    (into or doc.modelspace()).add_blockref(name, at, dxfattribs=attribs)


def _build(tmp_path, doc, name="t.dxf"):
    path = tmp_path / name
    doc.saveas(path)
    return build_assembly(JigModel(str(path)))


def _z(asm):
    return {p.block: (round(p.z0, 3), round(p.z1, 3)) for p in asm.parts}


MAIN = {"D1_BASE": (0, 10), "D2_Z8": (10, 18)}


@pytest.mark.parametrize("name, top", [("BOPHU_Z13", 23), ("BOPHU_Z-20", -10), ("BO_PHU_Z13.5", 23.5)])
def test_height_is_top_to_top(tmp_path, name, top):
    doc = _doc()
    _sub(doc, name)
    asm = _build(tmp_path, doc)
    assert _z(asm) == {**MAIN, "T1_BASE": (top - 5, top), "T2_Z3": (top, top + 3)}
    assert next(p for p in asm.parts if p.block == "T1_BASE").plate.bounds == pytest.approx((10, 10, 90, 50))
    assert not any("BASE" in i.message for i in asm.errors)


def test_order_and_loose_main_do_not_matter(tmp_path):
    doc = _doc()
    msp = doc.modelspace()
    msp.delete_entity(msp.query("INSERT").first)
    _sub(doc, "BOPHU_Z13")
    msp.add_blockref("D2_Z8", (45, 25))
    msp.add_blockref("D1_BASE", (0, 0))
    asm = _build(tmp_path, doc)
    assert _z(asm) == {**MAIN, "T1_BASE": (18, 23), "T2_Z3": (23, 26)} and not asm.errors


def test_rotated_sub_set_keeps_drawn_place(tmp_path):
    doc = _doc()
    _sub(doc, "BOPHU_Z13", (70, -10), rotation=90)
    asm = _build(tmp_path, doc)
    t1, t2 = (next(p for p in asm.parts if p.block == n) for n in ("T1_BASE", "T2_Z3"))
    assert t1.plate.bounds == pytest.approx((30, -10, 70, 70)) and t2.plate.bounds == pytest.approx((59, -5, 65, 15))


def test_sub_set_with_only_base_or_unnamed_part(tmp_path):
    doc = _doc()
    only = doc.blocks.new("MOT_Z13")
    only.add_blockref("T1_BASE", (0, 0))
    _rect(doc.blocks.new("LA"), "PHOI 2", 0, 0, 9, 9)
    only.add_blockref("LA", (0, 0))
    doc.modelspace().add_blockref("MOT_Z13", (10, 10))
    assert _z(_build(tmp_path, doc)) == {**MAIN, "T1_BASE": (18, 23), "LA": (23, 25)}


def test_same_sub_set_stacked_twice_and_real_duplicate(tmp_path):
    doc = _doc()
    _sub(doc, "P_Z13")
    _sub(doc, "P_Z21")
    asm = _build(tmp_path, doc)
    assert sorted(p.z1 for p in asm.parts if p.block == "T1_BASE") == [23, 31] and not asm.errors
    _sub(doc, "P_Z21")
    assert any("chèn trùng" in i.message for i in _build(tmp_path, doc, "b.dxf").errors)


def test_nested_sub_set_measures_from_its_container(tmp_path):
    doc = _doc()
    _rect(doc.blocks.new("N1_BASE"), "PHOI 4", 0, 0, 30, 30)
    small = doc.blocks.new("CON_Z7")
    small.add_blockref("N1_BASE", (0, 0))
    _sub(doc, "BOPHU_Z13")
    doc.blocks.get("BOPHU_Z13").add_blockref("CON_Z7", (0, 0))
    assert _z(_build(tmp_path, doc))["N1_BASE"] == (26, 30)


def test_which_set_is_main(tmp_path):
    doc = _doc("A_Z0")
    _sub(doc, "B_Z13")
    asm = _build(tmp_path, doc)
    assert _z(asm)["T1_BASE"] == (18, 23) and not asm.errors
    doc = _doc("A_Z5")
    _sub(doc, "B_Z13")
    asm = _build(tmp_path, doc, "b.dxf")
    assert any("Không rõ bộ nào là bộ chính" in i.message for i in asm.errors) and _z(asm)["T1_BASE"] == (18, 23)
    alone = _build(tmp_path, _doc("A_Z5"), "c.dxf")               # chỉ 1 bộ: số trong tên cụm không có tác dụng
    assert _z(alone) == MAIN and not alone.errors and len(alone.tiers) == 1


def test_explode_moves_sub_set_as_a_block(tmp_path):
    doc = _doc()
    _sub(doc, "BOPHU_Z13")
    asm = _build(tmp_path, doc)
    dz = dict(zip((p.block for p in asm.parts), explode_offsets(asm, 1.0)))
    assert 0 == dz["D1_BASE"] < dz["D2_Z8"] < dz["T1_BASE"] < dz["T2_Z3"]
    doc = _doc()
    _sub(doc, "BOPHU_Z-20")
    asm = _build(tmp_path, doc, "b.dxf")
    dz = dict(zip((p.block for p in asm.parts), explode_offsets(asm, 1.0)))
    assert dz["T1_BASE"] < dz["T2_Z3"] < 0 < dz["D2_Z8"]


def test_front_view_round_trip(tmp_path):
    """Xuất hình chiếu đứng rồi chép lại: giữ nguyên chiều cao; kéo cả bộ phụ lên thì theo hình chiếu."""
    doc = _doc()
    _sub(doc, "BOPHU_Z13")
    asm = _build(tmp_path, doc)
    export_front_view(asm, str(tmp_path / "hc.dxf"))
    for up in (0, 6):
        d = ezdxf.readfile(tmp_path / "t.dxf")
        src = ezdxf.readfile(tmp_path / "hc.dxf")
        for e in src.modelspace().query("INSERT"):
            blk = d.blocks.new(e.dxf.name)
            for line in src.blocks.get(e.dxf.name).query("LWPOLYLINE"):
                blk.add_lwpolyline(line.get_points("xy"), dxfattribs={"layer": "HC_NET"})
            x, y, _ = e.dxf.insert
            d.modelspace().add_blockref(e.dxf.name, (x, y - 1000 + (up if e.dxf.name.startswith("HC_T") else 0)))
        got = _build(tmp_path, d, f"v{up}.dxf")
        assert all(p.view_z is not None for p in got.parts)
        assert _z(got) == {**MAIN, "T1_BASE": (18 + up, 23 + up), "T2_Z3": (23 + up, 26 + up)}


def test_step_export(tmp_path):
    doc = _doc()
    _sub(doc, "BOPHU_Z13")
    asm = _build(tmp_path, doc)
    out = tmp_path / "bo.step"
    assert save_assembly_step(asm, str(out)) == pytest.approx(asm.volume, rel=1e-3)
    from jig2d3d.core.step_part import load_step_part
    verts = load_step_part(str(out), "Z+").verts
    assert verts[:, 2].max() - verts[:, 2].min() == pytest.approx(26, abs=1e-3)


def test_messages_have_chinese(tmp_path):
    doc = _doc("A_Z5")
    _sub(doc, "B_Z13")
    msgs = [i.message for i in _build(tmp_path, doc).issues]
    doc = _doc()
    doc.modelspace().add_blockref("T1_BASE", (0, 0))
    msgs += [i.message for i in _build(tmp_path, doc, "b.dxf").issues]
    _rect(doc.blocks.new("N1_BASE"), "PHOI 4", 0, 0, 30, 30)
    doc.blocks.new("CON_Z7").add_blockref("N1_BASE", (0, 0))
    _sub(doc, "BOPHU_Z13")
    doc.blocks.get("BOPHU_Z13").add_blockref("CON_Z7", (0, 0))
    msgs += [i.message for i in _build(tmp_path, doc, "c.dxf").issues]
    mine = {m for m in msgs if "bộ phụ" in m.lower() or "bộ chính" in m}
    assert len(mine) == 5 and all(i18n._by_pattern(m) for m in mine)


def _tree(path):
    """[(tên cụm / linh kiện, [con…], vị trí tuyệt đối)] đọc lại từ file STEP."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool as T

    from jig2d3d.core.step import _fn
    try:
        from OCP.TDF import TDF_LabelSequence
    except ImportError:                                    # OCP mới đổi tên
        from OCP.collections import Sequence_TDF_Label as TDF_LabelSequence
    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    _fn(XCAFApp_Application, "GetApplication")().InitDocument(doc)
    r = STEPCAFControl_Reader()
    r.SetNameMode(True)
    assert r.ReadFile(str(path)) == IFSelect_RetDone and r.Transfer(doc)

    def walk(label, loc):
        ref = TDF_Label()
        if _fn(T, "IsReference")(label):
            loc = loc.Multiplied(_fn(T, "GetLocation")(label))
            _fn(T, "GetReferredShape")(label, ref)
            label = ref
        name = TDataStd_Name()
        label.FindAttribute(_fn(TDataStd_Name, "GetID")(), name)
        kids = TDF_LabelSequence()
        if _fn(T, "IsAssembly")(label):
            _fn(T, "GetComponents")(label, kids)
        t = loc.Transformation().TranslationPart()
        return (name.Get().ToExtString(), [walk(kids.Value(k + 1), loc) for k in range(kids.Length())],
                tuple(round(v, 3) + 0.0 for v in (t.X(), t.Y(), t.Z())))

    roots = TDF_LabelSequence()
    _fn(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main()).GetFreeShapes(roots)
    assert roots.Length() == 1
    return walk(roots.Value(1), TopLoc_Location())


@pytest.mark.parametrize("tool", [False, True])           # True: có dao V nên đi đường ghi thẳng từ lưới
def test_step_has_one_subassembly_per_big_block(tmp_path, tool):
    doc = _doc()
    if tool:
        blk = doc.blocks.get("D1_BASE")
        blk.add_line((10, 5), (60, 5), dxfattribs={"layer": "VAT V60 sau 2"})
    _sub(doc, "BOPHU_Z13")
    _sub(doc, "BOPHU_Z13", (10, 100))                     # chèn 2 lần: cùng 1 cụm con
    doc.modelspace().add_blockref("D2_Z8", (0, 0))        # linh kiện để rời
    asm = _build(tmp_path, doc)
    assert any(p.model.layers_of("VTOOL") for p in asm.parts) == tool
    out = tmp_path / "cum.step"
    vol = save_assembly_step(asm, str(out), "BO LAP")
    assert vol == pytest.approx(asm.volume, rel=1e-2)
    name, kids, _ = _tree(out)
    assert name == "BO LAP" and [k[0] for k in kids] == ["BOCHINH", "BOPHU_Z13", "BOPHU_Z13", "D2"]
    assert [[c[0] for c in k[1]] for k in kids] == [["D1", "D2"], ["T1", "T2"], ["T1", "T2"], []]
    got = sorted((n, at) for k in kids for n, _, at in (k[1] or [k]))
    assert got == sorted((p.name, tuple(round(float(v), 3) + 0.0 for v in (p.x0, p.y0, p.z0))) for p in asm.parts)
    text = out.read_text("ascii")
    assert text.count("PRODUCT('BOPHU_Z13'") == 1
    from jig2d3d.core.step_part import load_step_part
    verts = load_step_part(str(out), "Z+").verts
    assert verts.max(axis=0) - verts.min(axis=0) == pytest.approx((100, 140, 26), abs=1e-2)


def test_step_tree_nested_single_and_same_name(tmp_path):
    doc = _doc()                                          # chỉ 1 block to: chính là bộ lắp ráp, không thêm tầng
    asm = _build(tmp_path, doc)
    save_assembly_step(asm, str(tmp_path / "a.step"), "BO")
    assert [k[0] for k in _tree(tmp_path / "a.step")[1]] == ["D1", "D2"]

    _sub(doc, "BOPHU_Z13")
    _sub(doc, "BOPHU_Z13", (150, 150), rotation=90)       # cùng tên nhưng đã xoay: cụm riêng, tên không trùng
    _rect(doc.blocks.new("N1_BASE"), "PHOI 4", 0, 0, 30, 30)
    doc.blocks.new("CON_Z7").add_blockref("N1_BASE", (0, 0))
    small = doc.blocks.new("CUM_nho")
    small.add_blockref("T2_Z3", (30, 20))
    small.add_blockref("T2_Z3", (30, 30))
    doc.blocks.get("BOPHU_Z13").add_blockref("CON_Z7", (0, 0))
    doc.blocks.get("BOPHU_Z13").add_blockref("CUM_nho", (0, 0))
    asm = _build(tmp_path, doc, "b.dxf")
    save_assembly_step(asm, str(tmp_path / "b.step"), "BOCHINH")
    name, kids, _ = _tree(tmp_path / "b.step")
    assert [k[0] for k in kids] == ["BOCHINH_2", "BOPHU_Z13", "BOPHU_Z13_2"]
    assert [c[0] for c in kids[1][1]] == ["T1", "T2", "CON_Z7", "T2", "T2"]
    assert [c[0] for c in kids[1][1][2][1]] == ["N1"]

    for p in asm.parts:                                   # ẩn cả bộ chính: bộ phụ vẫn là cụm con
        p.shown = not p.big[0][0] == "BOCHINH"
    save_assembly_step(asm, str(tmp_path / "c.step"), "BO")
    assert [k[0] for k in _tree(tmp_path / "c.step")[1]] == ["BOPHU_Z13", "BOPHU_Z13_2"]
