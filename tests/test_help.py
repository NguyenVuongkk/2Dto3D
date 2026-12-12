"""Trợ giúp + Đối chiếu tên (GD16): dữ liệu khớp core/rules.py, README; hàm lập danh sách tên bất thường không cần Qt."""
from __future__ import annotations

import pathlib
import re
from types import SimpleNamespace

import ezdxf

from jig2d3d import i18n
from jig2d3d.core.assembly import parse_block_name
from jig2d3d.core.rules import KINDS, parse_layer
from jig2d3d.ui import help_data as hd

README = (pathlib.Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
CJK = re.compile("[\u4e00-\u9fff]")


def test_help_covers_every_rule_kind():
    """Thêm kind mới vào rules.KINDS mà quên ghi Help thì test đỏ."""
    assert {d.kind for d in hd.LAYER_RULES} == set(KINDS)


def test_layer_samples_parse_to_documented_kind():
    for d in hd.LAYER_RULES:
        for s in d.samples:
            assert parse_layer(s).kind == d.kind, (d.kind, s)


def test_block_samples_parse_as_documented():
    for d in hd.BLOCK_RULES:
        for s in d.samples:
            bn = parse_block_name(s[0])
            if s[1] is None:
                assert bn is None, s
            else:
                assert bn is not None and (bn.pos, bn.level, bn.gap) == s[1:], s


def test_help_texts_have_chinese_and_readme_matches():
    pairs = ([d.meaning for d in hd.LAYER_RULES]
             + [d.meaning for d in hd.BLOCK_RULES]
             + [d.role for d in hd.BLOCK_RULES])
    for t, b in hd.GUIDE:
        pairs += [t, b]
    for vi, zh in pairs:
        assert vi.strip() and CJK.search(zh), (vi, zh)
    low = README.lower()
    for d in hd.LAYER_RULES:                     # README phải nhắc ví dụ đầu của mỗi loại layer (trừ "tên khác")
        if d.kind != "IGNORE":
            assert d.samples[0].lower() in low, d.samples[0]
    for token in ("BASE", "Tren1", "Duoi1", "CHOT", "lapghep", "Tren1_-0.5"):
        assert token.lower() in low, token


def test_help_language_switch():
    p = ("tiếng Việt", "中文")
    try:
        i18n.set_lang("zh")
        assert hd.T(p) == "中文"
    finally:
        i18n.set_lang("vi")
    assert hd.T(p) == "tiếng Việt"


def _info(name, rule, n=1):
    return SimpleNamespace(name=name, rule=parse_layer(name), count=n, total=n)


def test_check_layers_flags_unknown_names_first():
    layers = {n: _info(n, None) for n in ("PHOI 6", "F1.2", "Fx", "0", "Defpoints", "PHOI", "VAT", "KICH THUOC")}
    out = hd.check_layers(layers)
    bad = [c.name for c in out if not c.ok]
    assert set(bad) == {"Fx", "PHOI", "VAT", "KICH THUOC"}
    assert [c.ok for c in out] == sorted(c.ok for c in out)            # bất thường xếp lên đầu
    fx = next(c for c in out if c.name == "Fx")
    assert fx.reading == hd.UNRECOGNIZED and "F" in fx.hint
    assert next(c for c in out if c.name == "0").ok                     # layer 0 / Defpoints không bị báo


def test_check_blocks_only_strict_when_assembly():
    counts = {"A01_BASE": 1, "A02_Tren1_0": 2, "BAD": 1, "A09_Tren1": 1, "A09_Tren0_0": 1, "lapghep": 1, "*U1": 1}
    asm = hd.check_blocks(counts, True)
    names = {c.name: c for c in asm}
    assert "*U1" not in names
    assert not names["BAD"].ok and names["BAD"].reading == hd.UNREADABLE
    assert not names["A09_Tren1"].ok and "_Tren1_0" in names["A09_Tren1"].hint
    assert not names["A09_Tren0_0"].ok and "1" in names["A09_Tren0_0"].hint
    assert names["A02_Tren1_0"].ok and names["lapghep"].ok
    assert [c.ok for c in asm] == sorted(c.ok for c in asm)              # bất thường lên đầu
    plain = {c.name: c for c in hd.check_blocks(counts, False)}
    assert plain["BAD"].ok                                               # không lắp ghép thì không bắt lỗi tên block
    # mọi gợi ý sinh ra đều phải có bản dịch 中文
    for probe in ("Fx", "PHOI_SAI", "THONG_SAI", "LAP_SAI", "XUAT_SAI", "DA_SAI", "VA_SAI", "KICH THUOC"):
        assert hd.suggest_layer(probe) in i18n.ZH
    for probe in ("BAD", "A09_Tren1", "A09_Tren0_0"):
        assert hd.suggest_block(probe) in i18n.ZH


def test_collect_from_model_and_dialog(tmp_path):
    from PySide6 import QtWidgets
    from jig2d3d.core.model import JigModel
    from jig2d3d.ui.help_dialog import HelpDialog, NameCheckDialog
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    doc = ezdxf.new()
    msp = doc.modelspace()
    for n in ("PHOI 6", "Fx", "lapghep"):
        doc.layers.add(n)
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True, dxfattribs={"layer": "PHOI 6"})
    msp.add_lwpolyline([(10, 10), (40, 10), (40, 40), (10, 40)], close=True, dxfattribs={"layer": "Fx"})
    msp.add_lwpolyline([(-10, -10), (150, -10), (150, 100), (-10, 100)], close=True, dxfattribs={"layer": "lapghep"})
    b = doc.blocks.new("SAITEN")
    b.add_lwpolyline([(0, 0), (10, 0), (10, 10), (0, 10)], close=True, dxfattribs={"layer": "PHOI 3"})
    msp.add_blockref("SAITEN", (20, 20))
    p = tmp_path / "x.dxf"
    doc.saveas(p)
    layers, blocks = hd.collect_from_model(JigModel(str(p)))
    assert any(c.name == "Fx" and not c.ok for c in layers)
    assert any(c.name == "SAITEN" and not c.ok for c in blocks)
    for lang in ("vi", "zh"):
        i18n.set_lang(lang)
        try:
            dlg = NameCheckDialog(None, "Lỗi giả lập", layers, blocks, "x.dxf")      # không show / exec
            assert dlg.t_layers.rowCount() == len(layers) and dlg.t_blocks.rowCount() == len(blocks)
            dlg.only_bad.setChecked(True)
            assert all(dlg.t_layers.isRowHidden(r) == c.ok for r, c in enumerate(dlg.layers))
            h = HelpDialog(None, lambda: None)
            assert h.tabs.count() == 3
            h.search.setText("THR")
            assert any(not h.t_layer.isRowHidden(r) for r in range(h.t_layer.rowCount()))
            empty = NameCheckDialog(None, "", None, None)                # chưa mở bản vẽ -> báo rõ, không lỗi
            assert not empty.lbl_no_doc.isHidden() and empty.lbl_no_doc.text() == i18n.tr("Chưa mở bản vẽ.")
        finally:
            i18n.set_lang("vi")
