"""Hình chiếu trước / sau / trái / phải chỉ để xem, tuỳ chọn hiển thị trong Cài đặt."""
import ezdxf
import pytest
from ezdxf import bbox
from PySide6 import QtWidgets
from test_groups import _rect

from jig2d3d.core.asm_views import SIDES, export_side_views
from jig2d3d.core.assembly import build_assembly
from jig2d3d.core.model import JigModel


def _asm(tmp_path):
    doc = ezdxf.new("R2018", units=4)
    _rect(doc.blocks.new("A_BASE"), "PHOI 10", 0, 0, 100, 60)
    _rect(doc.blocks.new("B_Z5"), "PHOI 5", 0, 0, 20, 10)
    msp = doc.modelspace()
    _rect(msp, "lapghep", -50, -50, 300, 200)
    msp.add_blockref("A_BASE", (0, 0))
    msp.add_blockref("B_Z5", (5, 40))
    msp.add_blockref("B_Z5", (60, 40))
    msp.add_blockref("B_Z5", (90, 10), dxfattribs={"rotation": 90})
    path = tmp_path / "goc.dxf"
    doc.saveas(path)
    return build_assembly(JigModel(str(path))), path


def _boxes(path):
    """{tên block: [(x trái, z đáy, x phải, z trên)]} so với tấm BASE."""
    doc = ezdxf.readfile(path)
    out = {}
    for e in doc.modelspace().query("INSERT"):
        b = bbox.extents([e])
        out.setdefault(e.dxf.name, []).append((b.extmin.x, b.extmin.y, b.extmax.x, b.extmax.y))
    x0 = min(v[0] for vs in out.values() for v in vs)
    return {k: sorted(tuple(round(c - x0 * (i % 2 == 0), 3) for i, c in enumerate(v)) for v in vs) for k, vs in out.items()}


@pytest.mark.parametrize("side, base, rot0, rot90", [
    ("FRONT", 100, [(5, 10, 25, 15), (60, 10, 80, 15)], (80, 10, 90, 15)),
    ("BACK", 100, [(20, 10, 40, 15), (75, 10, 95, 15)], (10, 10, 20, 15)),
    ("LEFT", 60, [(10, 10, 20, 15)] * 2, (30, 10, 50, 15)),          # nhìn từ trái: phía sau jig nằm bên trái hình
    ("RIGHT", 60, [(40, 10, 50, 15)] * 2, (10, 10, 30, 15)),
])
def test_each_side(tmp_path, side, base, rot0, rot90):
    asm, _ = _asm(tmp_path)
    out = tmp_path / "v.dxf"
    assert export_side_views(asm, str(out), (side,)) == 4
    pre = SIDES[side][0]
    assert _boxes(out) == {pre + "A_BASE": [(0, 0, base, 10)], pre + "B_Z5": rot0, pre + "B_Z5~2": [rot90]}
    texts = [t.dxf.text for t in ezdxf.readfile(out).modelspace().query("TEXT")]
    assert texts == [SIDES[side][1]]


def test_four_views_do_not_overlap_and_skip_hidden(tmp_path):
    asm, _ = _asm(tmp_path)
    asm.parts[1].shown = False
    out = tmp_path / "v.dxf"
    assert export_side_views(asm, str(out)) == 12
    doc = ezdxf.readfile(out)
    spans = []
    for pre, *_ in SIDES.values():
        b = bbox.extents([e for e in doc.modelspace().query("INSERT") if e.dxf.name.startswith(pre)])
        spans.append((b.extmin.x, b.extmax.x))
        assert b.extmin.y == pytest.approx(0) and b.extmax.y == pytest.approx(15)
    assert all(a[1] < b[0] for a, b in zip(spans, spans[1:]))
    for p in asm.parts:
        p.shown = False
    with pytest.raises(ValueError):
        export_side_views(asm, str(out))


def test_copied_views_never_change_assembly(tmp_path):
    """Chép vào bản vẽ (ngoài khung, trong khung, gom cụm) đều bị bỏ qua: không đổi chiều cao, không thành linh kiện."""
    asm, path = _asm(tmp_path)
    export_side_views(asm, str(tmp_path / "v.dxf"))
    doc, src = ezdxf.readfile(path), ezdxf.readfile(tmp_path / "v.dxf")
    msp, group = doc.modelspace(), doc.blocks.new("GOM")
    for k, e in enumerate(src.modelspace().query("INSERT")):
        if e.dxf.name not in doc.blocks:
            blk = doc.blocks.new(e.dxf.name)
            for line in src.blocks.get(e.dxf.name).query("LWPOLYLINE"):
                blk.add_lwpolyline(line.get_points("xy"), dxfattribs={"layer": "XEM_NET"})
        x, y, _ = e.dxf.insert
        msp.add_blockref(e.dxf.name, (x, y + 400 + 7 * k))
        msp.add_blockref(e.dxf.name, (20, 100))
        group.add_blockref(e.dxf.name, (x / 10, y))
    msp.add_blockref("GOM", (150, 100))
    doc.saveas(tmp_path / "chep.dxf")
    m = JigModel(str(tmp_path / "chep.dxf"))
    again = build_assembly(m)
    assert m.view_inserts == [] and [(p.block, p.z0, p.z1) for p in again.parts] == [(p.block, p.z0, p.z1) for p in asm.parts]
    assert [i.message for i in again.issues] == [i.message for i in asm.issues]


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """Cài đặt giả, không đụng cài đặt thật của máy."""
    from PySide6 import QtCore
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    real, ini = QtCore.QSettings, str(tmp_path / "s.ini")
    monkeypatch.setattr(QtCore, "QSettings", lambda *a: real(ini, real.IniFormat))


def test_view_settings(settings, tmp_path):
    from jig2d3d.ui import pdf_style
    from jig2d3d.ui.asm_panel import AssemblyView
    from jig2d3d.ui.settings_dialog import TAB_VIEW, NamingSettingsDialog
    from jig2d3d.ui.viewbar import view_bg
    assert view_bg() == "#ffffff" and pdf_style.open_after() and not pdf_style.in_color()
    view = AssemblyView(_asm(tmp_path)[0], "x")
    assert view.plotter.background_color.hex_rgb == "#ffffff"
    assert not view.plotter.renderer.axes_enabled
    saved = []
    dlg = NamingSettingsDialog(None, on_saved=lambda: saved.append(1))
    dlg.tabs.setCurrentIndex(TAB_VIEW)
    dlg.view_tab.bg.set_color("#000000")
    color = dlg.view_tab.bg.color or "#ffffff"
    dlg.view_tab.color_pdf.setChecked(True)
    dlg.view_tab.open_pdf.setChecked(False)
    assert not pdf_style.in_color()                                  # chưa bấm Lưu
    assert dlg.try_save(interactive=False)
    assert pdf_style.in_color() and not pdf_style.open_after() and view_bg() == color
    assert view.plotter.background_color.hex_rgb == color            # khung đang mở đổi ngay
    assert saved == []                                               # không bắt phân tích lại bản vẽ
    assert dlg.try_save(interactive=False) and saved == [1]
    view.close_plotter()


def test_preview_buttons(settings, tmp_path, monkeypatch):
    from jig2d3d.ui import asm_panel
    from jig2d3d.ui.batch_dialog import BatchDialog
    asm, _ = _asm(tmp_path)
    dlg = BatchDialog(None, "s", [], asm)
    calls = []
    monkeypatch.setattr(asm_panel, "ask_export_sides", lambda parent, a, sides: calls.append(sides))
    for act in dlg.btn_sides.menu().actions():
        act.trigger()
    assert calls == [("FRONT",), ("BACK",), ("LEFT",), ("RIGHT",), ("FRONT", "BACK", "LEFT", "RIGHT")]
    boxes = {b.text() for b in dlg.view.findChildren(QtWidgets.QCheckBox)}
    assert boxes == {"Nét cạnh", "Khung dây (nhìn xuyên)"}
    dlg.reject()
