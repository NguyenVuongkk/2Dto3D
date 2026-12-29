"""Hàng nút phân loại báo lỗi của cửa sổ lắp ghép (ui/issue_filter.py)."""
from test_groups import _rect
from test_sub_sets import _build, _doc

from jig2d3d import i18n
from jig2d3d.ui import issue_filter as f


def _asm(tmp_path):
    doc = _doc()
    msp = doc.modelspace()
    doc.blocks.new("HONG_Z2").add_line((0, 0), (5, 5))         # không có viền phôi
    _rect(doc.blocks.new("CHAM_Z4"), "PHOI 4", 0, 0, 10, 10)   # chồng lên D2_Z8
    msp.add_blockref("HONG_Z2", (5, 5))
    msp.add_blockref("CHAM_Z4", (45, 25))
    msp.add_line((200, 0), (210, 0), dxfattribs={"layer": "0"})      # đối tượng rời: cảnh báo
    return _build(tmp_path, doc)


def _editor(asm):
    from PySide6 import QtWidgets

    from jig2d3d.ui.asm_panel import AssemblyEditor, AssemblyView
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    view = AssemblyView(asm, "x")
    return AssemblyEditor(asm, view), view


def _shown(ed):
    return [it.text() for it in map(ed.issues.item, range(ed.issues.count())) if not it.isHidden()]


def test_buttons_filter_by_kind(tmp_path):
    asm = _asm(tmp_path)
    ed, view = _editor(asm)
    flt, total = ed.issue_filter, len(_shown(ed))
    assert flt.buttons[f.ALL].text() == f"Tất cả ({total})"
    flt.buttons[f.SHAPE].click()
    assert len(_shown(ed)) == 1 and "HONG_Z2" in _shown(ed)[0]
    flt.buttons[f.WARN].click()
    assert _shown(ed) and all(t[0] in "⚠ℹ" for t in _shown(ed))
    assert not flt.buttons[f.ERROR].isEnabled()
    flt.buttons[f.HIT].click()
    assert len(_shown(ed)) == 1 and "chạm nhau" in _shown(ed)[0]


def test_dismiss_only_shown_rows(tmp_path):
    """Đang lọc: Ctrl+A + Bỏ qua không được đụng tới dòng đang ẩn; hết loại đang xem thì về Tất cả."""
    asm = _asm(tmp_path)
    ed, view = _editor(asm)
    flt = ed.issue_filter
    flt.buttons[f.HIT].click()
    ed.issues.selectAll()
    ed.issue_actions.dismiss()
    assert [i.kind for i in asm.ignored] == ["hit"]
    assert flt.kind == f.ALL and flt.buttons[f.ALL].isChecked() and not flt.buttons[f.HIT].isEnabled()
    assert len(_shown(ed)) == ed.issues.count()


def test_translated():
    assert all(t in i18n.ZH for pair in f.NAMES.values() for t in pair)
