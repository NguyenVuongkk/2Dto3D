"""Bộ ghi STEP lắp ráp riêng (bộ lắp toàn khối có dao vát V): đọc lại bằng OpenCascade."""
import ezdxf
import pytest

from jig2d3d.core import step_mesh
from jig2d3d.core.assembly import build_assembly, save_assembly_step
from jig2d3d.core.model import JigModel

pytest.importorskip("OCP")


def _asm(tmp_path):
    doc = ezdxf.new()
    for name, w in (("Đế治具_BASE", 80), ("P_Tren1_0", 20)):
        b = doc.blocks.new(name)
        b.add_lwpolyline([(0, 0), (w, 0), (w, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
        b.add_line((5, 20), (w - 5, 20), dxfattribs={"layer": "VAT V60 sau 2"})
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (300, 0), (300, 100), (0, 100)], close=True, dxfattribs={"layer": "lapghep"})
    m.add_blockref("Đế治具_BASE", (10, 10))
    m.add_blockref("P_Tren1_0", (15, 15))
    m.add_blockref("P_Tren1_0", (50, 15))
    path = tmp_path / "a.dxf"
    doc.saveas(path)
    asm = build_assembly(JigModel(str(path)))
    asm.parts[0].color = "#c55a11"
    return asm


def _read(path):
    """(tên các chi tiết, tên bộ, khối cả bộ)."""
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    try:
        from OCP.TDF import TDF_LabelSequence as Seq
    except ImportError:
        from OCP.collections import Sequence_TDF_Label as Seq
    from jig2d3d.core.step import _fn

    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.ReadFile(str(path))
    reader.Transfer(doc)
    st = _fn(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main())
    free, comps = Seq(), Seq()
    st.GetFreeShapes(free)
    _fn(st, "GetComponents")(free.Value(1), comps)

    def name(label):
        n = TDataStd_Name()
        assert label.FindAttribute(_fn(TDataStd_Name, "GetID")(), n)
        return n.Get().ToExtString()

    names = []
    for i in range(1, comps.Length() + 1):
        ref = TDF_Label()
        _fn(st, "GetReferredShape")(comps.Value(i), ref)
        names.append(name(ref))
    return names, name(free.Value(1)), _fn(st, "GetShape")(free.Value(1))


@pytest.mark.parametrize("direct", [True, False])
def test_assembly_step(tmp_path, monkeypatch, direct):
    """Ghi thẳng và đường OpenCascade dự phòng cho cùng kết quả: tên, số chi tiết, thể tích, kích thước."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepCheck import BRepCheck_Analyzer
    from jig2d3d.core.step import _fn, shape_volume

    asm = _asm(tmp_path)
    used = []
    orig = step_mesh.save_step_assembly
    monkeypatch.setattr(step_mesh, "save_step_assembly",
                        lambda *a: used.append(orig(*a)) or used[-1] if direct else False)
    out = tmp_path / "a.step"
    vol = save_assembly_step(asm, str(out), "Bộ 治具")
    assert used == ([True] if direct else [])
    names, top, shape = _read(out)
    assert BRepCheck_Analyzer(shape).IsValid()
    assert shape_volume(shape) == pytest.approx(vol, abs=0.1)
    box = Bnd_Box()
    _fn(BRepBndLib, "AddOptimal")(shape, box, False, False)
    lo, hi = box.CornerMin(), box.CornerMax()
    assert (hi.X() - lo.X(), hi.Y() - lo.Y(), hi.Z() - lo.Z()) == pytest.approx((80, 45, 10), abs=0.01)
    assert len(names) == 3 and len(set(names)) == 2
    if direct:                      # đường OpenCascade làm vỡ chữ tiếng Việt / Trung
        assert top == "Bộ 治具" and "Đế治具" in names
        assert "COLOUR_RGB" in out.read_text(encoding="ascii")


def test_direct_writer_refuses_open_mesh(tmp_path):
    asm = _asm(tmp_path)
    p = asm.parts[0]
    out = tmp_path / "x.step"
    assert not step_mesh.save_step_assembly(str(out), [(p.verts, p.tris[1:], "A", None)], [(0, (0, 0, 0))], "B")
    assert not out.exists()
