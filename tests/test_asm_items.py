"""Nhiều hạng mục lắp vào nhau: mỗi hạng mục 1 BOM riêng, bộ tổng thể chỉ để kiểm tra vị trí (core/asm_items.py)."""
import re

import pytest
from PySide6 import QtWidgets
from test_groups import _rect
from test_sub_sets import _doc as _plain

from jig2d3d.core.asm_items import pull, split_items
from jig2d3d.core.assembly import build_assembly, positions_path, save_assembly_step, save_positions, set_tier_height
from jig2d3d.core.model import JigModel
from jig2d3d.ui import asm_pdf


def _doc(spin=0):
    """KTD000111 (tấm + trụ) và KTD000222 chèn 2 lần, mỗi cụm 1 tấm + 2 miếng."""
    doc = _plain("KTD000111-BANVELAP")
    big = doc.blocks.new("KTD000222-banvelap_Z13")
    big.add_blockref("T1_BASE", (0, 0))
    big.add_blockref("T2_Z3", (5, 5))
    big.add_blockref("T2_Z3", (5, 20))
    msp = doc.modelspace()
    a = msp.add_blockref("KTD000222-banvelap_Z13", (10, 10))
    b = msp.add_blockref("KTD000222-banvelap_Z13", (150, 10), dxfattribs={"rotation": spin})
    main = msp.query("INSERT").first
    main.add_attrib("QR", "QR-CHINH", (0, 0))
    for e in (a, b):
        e.add_attrib("QR", "QR-PHU", (0, 0))
    return doc


def _split(tmp_path, doc, name="hm.dxf"):
    path = tmp_path / name
    doc.saveas(path)
    m = JigModel(str(path))
    asm = build_assembly(m)
    return asm, split_items(asm, m.doc)


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.mark.parametrize("spin", [0, 90])
def test_each_item_has_its_own_bom_for_one_unit(tmp_path, spin):
    asm, items = _split(tmp_path, _doc(spin))
    assert [i.tag for i in items] == ["KTD000111", "KTD000222"] == list(asm.overview)
    first, second = ([(r[1], r[6]) for r in asm_pdf.bom_rows(i)] for i in items)
    assert first == [("D1", "1"), ("D2", "1")] and second == [("T1", "1"), ("T2", "2")]          # 1 cụm = 1 bộ
    assert [i.qr for i in items] == ["QR-CHINH", "QR-PHU"] and len(asm.parts) == 8
    z = {p.block: (p.z0, p.z1) for p in items[1].parts}
    assert z == {"T1_BASE": (0, 5), "T2_Z3": (5, 8)} and not items[1].errors                     # đo theo BASE của nó
    assert asm_pdf.bom_sections(asm) == [] and len(asm_pdf.bom_sections(items[0])) == 1


def test_one_set_is_not_split(tmp_path):
    asm, items = _split(tmp_path, _plain())
    assert items == [] and asm.overview == ()


def test_settings_separate_and_shown_in_overview(tmp_path):
    asm, items = _split(tmp_path, _doc())
    items[0].sets, items[1].sets = 25, 20
    items[1].parts[0].material, items[1].parts[0].alias = "SUS304", "Tấm ép"
    items[1].parts[1].color = "#ff0000"
    for i in items:
        save_positions(i)
    pull(asm, items)
    assert [p.alias for p in asm.parts if p.block == "T1_BASE"] == ["Tấm ép"] * 2
    assert positions_path(items[1]).endswith("hm.KTD000222.lapghep.json")
    set_tier_height(asm, asm.tiers[1], 30)                    # chỉnh chiều cao ở tổng thể: hạng mục không đổi
    save_positions(asm)
    asm, items = _split(tmp_path, _doc())
    assert [i.sets for i in items] == [25, 20] and asm.tiers[1].height == 30 and asm.tiers[2].height == 13
    assert items[1].parts[0].material == "SUS304" and items[1].parts[0].z0 == 0
    assert [p.material for p in asm.parts if p.block == "T1_BASE"] == ["SUS304"] * 2


def test_old_shared_settings_are_inherited(tmp_path):
    """Thông số đã điền lúc chưa tách hạng mục (file chung) vẫn dùng được cho từng hạng mục."""
    path = tmp_path / "hm.dxf"
    _doc().saveas(path)
    old = build_assembly(JigModel(str(path)))
    for p in old.parts:
        if p.block == "T1_BASE":
            p.material = "SUS304"
    old.sets = 7
    save_positions(old)
    _, items = _split(tmp_path, _doc())
    assert [i.sets for i in items] == [7, 7] and items[1].parts[0].material == "SUS304"


def test_read_errors_go_to_the_right_item(tmp_path):
    doc = _doc()
    doc.blocks.new("HONG_Z1").add_circle((0, 0), 3, dxfattribs={"layer": "0"})
    doc.blocks.get("KTD000222-banvelap_Z13").add_blockref("HONG_Z1", (0, 0))
    asm, items = _split(tmp_path, doc)
    bad = [["HONG_Z1" in i.message for i in a.issues].count(True) for a in (*items, asm)]
    assert bad == [0, 1, 2]


def test_names_without_ktd_code(tmp_path):
    doc = _plain()
    sub = doc.blocks.new("CUM_EP_Z13")
    sub.add_blockref("T1_BASE", (0, 0))
    doc.modelspace().add_blockref("CUM_EP_Z13", (10, 10))
    assert [i.tag for i in _split(tmp_path, doc)[1]] == ["BOCHINH", "CUM_EP"]


def test_pdf_and_step_per_item(tmp_path):
    from test_sub_sets import _tree
    _app()
    asm, items = _split(tmp_path, _doc())
    head, info = asm_pdf.heading_text(asm, "x")
    assert "TỔNG THỂ KTD000111 + KTD000222" in head and len(info) == 1
    for k, a in enumerate((*items, asm)):
        out = tmp_path / f"{k}.pdf"
        asm_pdf.export_assembly_pdf(a, str(out), "x", ["#888888"] * len(a.parts))
        assert len(re.findall(rb"/Type\s*/Page[^s]", out.read_bytes())) == 1
    d = asm_pdf.AsmDrawing(asm, "x", ["#888888"] * 8)
    try:
        assert d.pages[0].table is None and d.pages[0].area.width() > 2700           # giấy ngang, hình dùng hết trang
    finally:
        d.close()
    save_assembly_step(items[1], str(tmp_path / "i.step"), "BO")
    assert [k[0] for k in _tree(tmp_path / "i.step")[1]] == ["T1", "T2", "T2"]


def test_preview_lists_items_then_overview(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from jig2d3d.ui import main_window
    from jig2d3d.ui.batch_dialog import BatchDialog
    _app()
    path = tmp_path / "hm.dxf"
    _doc().saveas(path)
    base = JigModel(str(path))

    class _Wait:
        def __getattr__(self, _):
            return lambda *a, **k: None
    monkeypatch.setattr(main_window, "render_thumbs", lambda *a: None)
    fake = SimpleNamespace(_progress=lambda *a: _Wait(), _wait=lambda job: job.run(), _set_pick=None,
                           view3d=SimpleNamespace(cb_mat=SimpleNamespace(currentData=lambda: ""),
                                                  cb_color=SimpleNamespace(currentIndex=lambda: 0)))
    items, sets, asms = main_window.MainWindow._build_batch(fake, base, [])
    names = main_window._set_names(sets, asms)
    assert names == ["KTD000111", "KTD000222", "Tổng thể"] and items == []
    dlg = BatchDialog(None, "s", [], asms[2], base=base, sets=names, current=2)
    ed = dlg.editor
    hidden = (ed.btn_excel, ed.sets, ed.item_code, ed.store, ed.btn_move, ed.dates["ordered"][0], ed.qr)
    assert all(w.isHidden() for w in hidden) and not ed.btn_show_all.isHidden() and not ed.tier_height.isHidden()
    assert not ed.table.rows[0].isEnabled() and ed.table.aliases[0].isReadOnly()
    dlg.reject()
    dlg = BatchDialog(None, "s", [], asms[1], base=base, sets=names, current=1)
    ed = dlg.editor
    assert not ed.btn_excel.isHidden() and ed.table.rows[0].isEnabled() and ed.tier_height.isHidden()
    dlg.reject()
