"""Tên tiếng Trung / Việt trong STEP ghi bằng OpenCascade: đọc lại đúng tên, file thuần ASCII (\\X2\\)."""
import pytest

pytest.importorskip("OCP")

from jig2d3d.core import assembly, step
from jig2d3d.core.step_mesh import _text

# tên dài: OpenCascade ngắt dòng giữa ký tự nếu nhận thẳng UTF-8
NAMES = ["Đế 治具", "治具底板" * 12 + " tấm đế " * 8, "a'b\\c 𠀀"]


def _box(x=10):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    return BRepPrimAPI_MakeBox(x, 10, 5).Shape()


def _read(path):
    """Tên mọi nhãn hình trong file (chi tiết và bộ lắp), đọc bằng STEPCAFControl_Reader."""
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    try:
        from OCP.TDF import TDF_LabelSequence as Seq
    except ImportError:
        from OCP.collections import Sequence_TDF_Label as Seq

    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.ReadFile(str(path))
    reader.Transfer(doc)
    labels = Seq()
    step._fn(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main()).GetShapes(labels)
    out = []
    for i in range(1, labels.Length() + 1):
        n = TDataStd_Name()
        if labels.Value(i).FindAttribute(step._fn(TDataStd_Name, "GetID")(), n):
            out.append(n.Get().ToExtString())
    return out


def _check_file(path, *names):
    data = path.read_bytes()
    assert data.isascii()
    text = data.decode("ascii")
    for name in names:
        assert f"PRODUCT('{_text(name)}'" in "".join(text.replace("PRODUCT(\n", "PRODUCT(").splitlines())


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("rgb", [None, (200, 10, 10)])
def test_part_name(tmp_path, name, rgb):
    out = tmp_path / "治具 đế.step"
    if rgb:
        step.save_step_colored(str(out), _box(), name, rgb)
    else:
        step.save_step(str(out), _box(), name)
    assert _read(out) == [name]
    _check_file(out, name)


def test_assembly_names(tmp_path):
    out = tmp_path / "a.step"
    box = _box()
    items = [(box, (0, 0, 0), NAMES[0], None), (box, (20, 0, 0), NAMES[0], None),
             (_box(20), (0, 20, 0), NAMES[1], (1, 2, 3))]
    assembly._write_named(str(out), items, "Bộ 治具", step._fn)
    assert sorted(_read(out)) == sorted(["Bộ 治具", NAMES[0], NAMES[1]])
    _check_file(out, "Bộ 治具", NAMES[0], NAMES[1])


def test_save_step_compound_stays_one_part(tmp_path):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    comp = TopoDS_Compound()
    bb = BRep_Builder()
    bb.MakeCompound(comp)
    bb.Add(comp, _box())
    bb.Add(comp, assembly._shifted(_box(), 30, 0, 0))
    out = tmp_path / "c.step"
    step.save_step(str(out), comp, "Đế")
    assert _read(out) == ["Đế"]
