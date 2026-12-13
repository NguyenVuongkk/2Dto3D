"""Block cụm lồng nhau trong khung 'lapghep' được tự mở, kết quả như khi không gom."""
import ezdxf

from jig2d3d.core.asm_views import export_front_view
from jig2d3d.core.assembly import build_assembly
from jig2d3d.core.model import JigModel


def _rect(msp, layer, x, y, w, h):
    msp.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True, dxfattribs={"layer": layer})


def _doc():
    """Bản vẽ có sẵn định nghĩa linh kiện và khung 'lapghep'."""
    doc = ezdxf.new("R2018", units=4)
    _rect(doc.blocks.new("A01_BASE"), "PHOI 5", 0, 0, 100, 60)
    part = doc.blocks.new("A02_Tren1_0")                 # hình chữ L để thấy xoay / lật
    part.add_lwpolyline([(0, 0), (20, 0), (20, 5), (8, 5), (8, 12), (0, 12)], close=True,
                        dxfattribs={"layer": "PHOI 3"})
    _rect(doc.modelspace(), "lapghep", -100, -100, 500, 300)
    return doc


def _build(tmp_path, doc, name="t.dxf"):
    path = tmp_path / name
    doc.saveas(path)
    return build_assembly(JigModel(str(path)))


def _shape(asm):
    return sorted((p.block, *(round(float(v), 3) for v in p.plate.bounds), round(p.plate.area, 3),
                   round(p.z0, 3), round(p.z1, 3)) for p in asm.parts)


def _flat(tmp_path):
    doc = _doc()
    msp = doc.modelspace()
    msp.add_blockref("A01_BASE", (0, 0))
    msp.add_blockref("A02_Tren1_0", (10, 10))
    msp.add_blockref("A02_Tren1_0", (70, 30), dxfattribs={"rotation": 90})
    msp.add_blockref("A02_Tren1_0", (50, 10), dxfattribs={"xscale": -1})
    return _build(tmp_path, doc, "flat.dxf")


def _grouped():
    doc = _doc()
    inner = doc.blocks.new("CUM_nho")
    inner.add_blockref("A02_Tren1_0", (70, 30), dxfattribs={"rotation": 90})
    inner.add_blockref("A02_Tren1_0", (50, 10), dxfattribs={"xscale": -1})
    outer = doc.blocks.new("HE_THONG")
    outer.add_blockref("A01_BASE", (0, 0))
    outer.add_blockref("A02_Tren1_0", (10, 10))
    outer.add_blockref("CUM_nho", (0, 0))
    doc.modelspace().add_blockref("HE_THONG", (0, 0))
    return doc


def test_nested_group_blocks_are_opened(tmp_path):
    flat, grouped = _flat(tmp_path), _build(tmp_path, _grouped())
    assert not grouped.errors and _shape(grouped) == _shape(flat) and len(grouped.parts) == 4
    assert any("tự mở lấy 4 linh kiện" in i.message for i in grouped.issues)
    assert len({p.handle for p in grouped.parts}) == 4


def test_mirrored_rotated_group_matches_flat_position(tmp_path):
    doc = _doc()
    g = doc.blocks.new("CUM")
    g.add_blockref("A01_BASE", (0, 0))
    g.add_blockref("A02_Tren1_0", (10, 10))
    doc.modelspace().add_blockref("CUM", (200, 0), dxfattribs={"xscale": -1})
    a = _build(tmp_path, doc)
    small = next(p for p in a.parts if p.block == "A02_Tren1_0")
    assert not a.errors and [round(v, 3) for v in small.plate.bounds] == [170, 10, 190, 22]
    assert round(float(small.x0), 3) == 170


def test_part_block_drawn_with_nested_block_stays_one_part(tmp_path):
    doc = _doc()
    _rect(doc.blocks.new("ruot"), "PHOI 5", 0, 0, 40, 30)
    doc.blocks.new("B_BASE").add_blockref("ruot", (0, 0))
    doc.modelspace().add_blockref("B_BASE", (0, 0))
    a = _build(tmp_path, doc)
    assert [p.block for p in a.parts] == ["B_BASE"] and not a.errors


def test_front_view_heights_work_with_groups(tmp_path):
    doc = _grouped()
    views = tmp_path / "hc.dxf"
    export_front_view(_build(tmp_path, doc), str(views))
    # chép block hình chiếu vào bản vẽ (gom luôn thành 1 block, đặt ngoài khung), nâng 1 linh kiện lên 4 mm
    src = ezdxf.readfile(views)
    group = doc.blocks.new("CUM_hinh_chieu")
    lifted = False
    for ins in src.modelspace().query("INSERT"):
        target = doc.blocks.new(ins.dxf.name)
        for e in src.blocks.get(ins.dxf.name):
            target.add_lwpolyline(e.get_points("xy"), dxfattribs={"layer": "HC_NET"})
        x, y = ins.dxf.insert.x, ins.dxf.insert.y
        if "A02" in ins.dxf.name and not lifted:
            y, lifted = y + 4, True
        group.add_blockref(ins.dxf.name, (x, y))
    doc.modelspace().add_blockref("CUM_hinh_chieu", (0, -500))
    a = _build(tmp_path, doc, "co-hc.dxf")
    assert any("4/4 linh kiện lấy theo hình chiếu đứng" in i.message for i in a.issues), [i.message for i in a.issues]
    heights = sorted(round(p.z0, 3) for p in a.parts if p.block == "A02_Tren1_0")
    assert heights == [5, 5, 9]


def test_merged_cluster_exports_as_one_body(tmp_path):
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader

    from jig2d3d.core.assembly import save_assembly_step, save_positions

    def read(asm, name):
        out = tmp_path / name
        volume = save_assembly_step(asm, str(out))
        r = STEPControl_Reader()
        assert r.ReadFile(str(out)) == IFSelect_RetDone
        r.TransferRoots()
        return volume, out.read_text(errors="ignore")

    asm = _build(tmp_path, _grouped())
    assert asm.clusters == {"HE_THONG": 4} and not asm.merged
    loose_vol, loose = read(asm, "roi.step")
    asm.merged = {"HE_THONG"}
    merged_vol, merged = read(asm, "gop.step")
    assert "A02" in loose
    assert "HE_THONG" in merged and "HE_THONG" not in loose and "A02" not in merged
    assert abs(merged_vol - loose_vol) < loose_vol * 1e-3 + 1
    save_positions(asm)
    assert _build(tmp_path, _grouped()).merged == {"HE_THONG"}
