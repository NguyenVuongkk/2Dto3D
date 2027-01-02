"""Ctrl+V nét vừa Ctrl+C trong AutoCAD vào Thiết kế 2D. AutoCAD để đường dẫn file tạm trên clipboard; ở đây dùng DXF thay DWG."""
import os

import ezdxf
import pytest
from PySide6 import QtCore, QtWidgets

from test_draft_window import app, cs, go, lich_su  # noqa: F401


@pytest.fixture
def cad(app, tmp_path):  # noqa: F811
    doc = ezdxf.new("R2018", setup=True)
    doc.layers.add("PHOI 6 mặt", color=3, linetype="CENTER", lineweight=35)
    doc.layers.add("F2").rgb = (10, 20, 30)
    doc.appids.add("JIG2D3D")
    b = doc.blocks.new("KTD000001-01_Z5")
    b.add_lwpolyline([(0, 0), (10, 0), (10, 5)], close=True, dxfattribs={"layer": "PHOI 6 mặt"})
    b.add_attdef("QR", (1, 1), dxfattribs={"height": 2})
    m = doc.modelspace()
    i = m.add_blockref("KTD000001-01_Z5", (100, 50), {"layer": "F2", "rotation": 30})
    i.add_auto_attribs({"QR": "mã 刻"})
    i.set_xdata("JIG2D3D", [(1000, "STEP")])
    m.add_linear_dim(base=(0, 20), p1=(0, 0), p2=(30, 0), dimstyle="EZDXF").render()
    m.add_mtext("chữ", dxfattribs={"layer": "F2", "style": "OpenSans"})
    m.add_hatch(color=2).paths.add_polyline_path([(0, 0), (5, 0), (5, 5)])
    path = tmp_path / "A$C1.dxf"
    doc.saveas(path)

    def chep(ten=path):
        mime = QtCore.QMimeData()
        mime.setData('application/x-qt-windows-mime;value="AutoCAD.r24"', (str(ten) + "\0").encode("utf-16-le") + b"\1\2\3")
        QtWidgets.QApplication.clipboard().setMimeData(mime)
    chep()
    yield chep
    QtWidgets.QApplication.clipboard().clear()


def kiem(d):
    la = d.doc.layers.get("PHOI 6 mặt")
    assert la.color == 3 and la.dxf.linetype == "CENTER" and la.dxf.lineweight == 35
    assert d.doc.layers.get("F2").rgb == (10, 20, 30)
    i = next(e for e in d.entities() if e.dxftype() == "INSERT")
    assert i.dxf.rotation == 30 and i.get_attrib_text("QR") == "mã 刻" and i.has_xdata("JIG2D3D")
    assert {e.dxftype() for e in d.entities()} == {"INSERT", "DIMENSION", "MTEXT", "HATCH"}
    dim = next(e for e in d.entities() if e.dxftype() == "DIMENSION")
    assert dim.dxf.dimstyle == "EZDXF" and "EZDXF" in d.doc.dimstyles and "OpenSans" in d.doc.styles
    return i


def test_tab_trong_thanh_ban_ve_do(cs, cad, tmp_path):  # noqa: F811
    cs.paste()
    assert not cs.bao and len(cs.sheets) == 1 and cs.draft.dirty and cs.draft.path is None
    assert kiem(cs.draft).dxf.insert == (100, 50, 0)            # giữ toạ độ
    cs.draft.save(str(tmp_path / "ra.dxf"))
    assert not ezdxf.readfile(tmp_path / "ra.dxf").audit().errors


def test_dan_vao_ban_ve_dang_co(cs, cad, tmp_path):  # noqa: F811
    go(cs, "L", "0,0", "10,0", "")
    cs.paste()
    assert cs.sheet.runner.running.key == "PASTECLIP"
    go(cs, "O")
    assert len(cs.draft.entities()) == 5
    with cs.draft.step("x"):
        cs.draft.remove(cs.draft.entities()[0])
    assert kiem(cs.draft).dxf.insert == (100, 50, 0)
    cs.draft.save(str(tmp_path / "ra.dxf"))
    assert not ezdxf.readfile(tmp_path / "ra.dxf").audit().errors


def test_chep_sau_cung_thang(cs, cad):  # noqa: F811
    """Chép ở AutoCAD, rồi chép ở đây, rồi lại chép ở AutoCAD: luôn dán thứ vừa chép."""
    go(cs, "L", "0,0", "10,0", "")
    cs.canvas.selection[:] = cs.draft.entities()
    cs.run("COPYCLIP")
    cs.paste()
    go(cs, "O")
    assert [e.dxftype() for e in cs.draft.entities()] == ["LINE", "LINE"]
    cad()
    cs.paste()
    go(cs, "O")
    assert len(cs.draft.entities()) == 6


def test_file_tam_mat(cs, cad, tmp_path):  # noqa: F811
    cad(tmp_path / "mat.dwg")
    cs.paste()
    assert "Ctrl+C" in cs.bao[0] and not cs.draft.entities()
