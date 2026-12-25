"""Chồng bộ lắp ghép này lên bộ kia (core/asm_stack.py)."""
import os

import ezdxf
import pytest
from test_groups import _rect

from jig2d3d.core import snapshot
from jig2d3d.core.asm_sets import asm_sets, use_set
from jig2d3d.core.asm_stack import (StackSpec, build_stack, drop_stack, inherit, load_stacks, put_stack, save_stacks,
                                    stacks_path)
from jig2d3d.core.assembly import build_assembly, explode_offsets, save_assembly_step, save_positions
from jig2d3d.core.model import JigModel


def _circle(blk, layer, x, y, r):
    blk.add_circle((x, y), r, dxfattribs={"layer": layer})


def _load(tmp_path, hole=None, extra=None):
    """DUOI: tấm 100×60 dày 10, trụ vuông 10×10 nhô 8 ở giữa. TREN: tấm 80×40 dày 5 (hole: lỗ thông ở giữa), 1 miếng dày 3."""
    doc = ezdxf.new("R2018", units=4)
    _rect(doc.blocks.new("D1_BASE"), "PHOI 10", 0, 0, 100, 60)
    _rect(doc.blocks.new("D2_Z8"), "PHOI 8", 0, 0, 10, 10)
    top = doc.blocks.new("T1_BASE")
    _rect(top, "PHOI 5", 0, 0, 80, 40)
    if hole:
        _rect(top, "THR", 40 - hole / 2, 20 - hole / 2, hole, hole)
    _rect(doc.blocks.new("T2_Z3"), "PHOI 3", 0, 0, 20, 6)
    msp = doc.modelspace()
    for k, name in enumerate(("DUOI", "TREN")):
        _rect(msp, "lapghep", 600 * k, 0, 500, 300)
        msp.add_text(name, height=10).set_placement((600 * k + 200, -30))
    msp.add_blockref("D1_BASE", (50, 50))
    msp.add_blockref("D2_Z8", (95, 75))
    msp.add_blockref("T1_BASE", (700, 100))
    msp.add_blockref("T2_Z3", (705, 105))
    if extra:
        extra(doc)
    path = tmp_path / "chong.dxf"
    doc.saveas(path)
    base = JigModel(str(path))
    sets = asm_sets(base)
    return base, sets, {s.name: build_assembly(use_set(base, sets, k)) for k, s in enumerate(sets)}


def _stack(data, **kw):
    base, sets, asms = data
    spec = StackSpec(kw.pop("lower", "DUOI"), kw.pop("upper", "TREN"), **kw)
    return build_stack(base, sets, spec, asms[spec.lower], asms[spec.upper])


def _z(asm):
    return {p.block: (round(p.z0, 3), round(p.z1, 3)) for p in asm.parts}


def test_upper_set_rests_on_first_contact(tmp_path):
    data = _load(tmp_path)
    asm = _stack(data)
    assert _z(asm) == {"D1_BASE": (0, 10), "D2_Z8": (10, 18), "T1_BASE": (18, 23), "T2_Z3": (23, 26)}
    assert not asm.errors and asm.tag == "DUOI+TREN" and asm.members == ("DUOI", "TREN")
    low, up = (next(p for p in asm.parts if p.block == n).plate.centroid for n in ("D1_BASE", "T1_BASE"))
    assert (up.x, up.y) == pytest.approx((low.x, low.y))
    assert any("'T1_BASE' tựa lên 'D2_Z8'" in i.message for i in asm.issues)
    assert _z(data[2]["TREN"]) == {"T1_BASE": (0, 5), "T2_Z3": (5, 8)}          # bộ gốc không đổi
    assert data[2]["TREN"].parts[0].plate.bounds[0] == pytest.approx(700)


@pytest.mark.parametrize("hole", [10, 12])          # lỗ khít và lỗ rộng: trụ chui lọt, tấm trên nằm hẳn xuống
def test_post_passes_through_hole(tmp_path, hole):
    asm = _stack(_load(tmp_path, hole))
    assert _z(asm)["T1_BASE"] == (10, 15) and not asm.errors


def test_gap_sink_corner_and_offsets(tmp_path):
    data = _load(tmp_path)
    assert _z(_stack(data, dz=2))["T1_BASE"][0] == 20
    sunk = _stack(data, dz=-1)
    assert _z(sunk)["T1_BASE"][0] == 17 and any("chạm nhau" in i.message for i in sunk.errors)
    asm = _stack(data, align="corner", dx=55, dy=1)            # né trụ: nằm trên tấm dưới
    assert _z(asm)["T1_BASE"][0] == 10
    assert next(p for p in asm.parts if p.block == "T1_BASE").plate.bounds[:2] == pytest.approx((105, 51))
    away = _stack(data, dx=500)
    assert any("không nằm trên phần nào" in i.message for i in away.issues)


def test_rotated_upper_set(tmp_path):
    asm = _stack(_load(tmp_path), rot=90)
    t1, t2 = (next(p for p in asm.parts if p.block == n) for n in ("T1_BASE", "T2_Z3"))
    x0, y0, x1, y1 = t1.plate.bounds
    assert (x1 - x0, y1 - y0) == pytest.approx((40, 80)) and ((x0 + x1) / 2, (y0 + y1) / 2) == pytest.approx((100, 80))
    # góc trái-dưới lúc chưa xoay (cách mép 5, 5) thành góc phải-dưới
    assert t2.plate.bounds == pytest.approx((x1 - 11, y0 + 5, x1 - 5, y0 + 25))
    v = t1.world_verts()
    assert v[:, 0].min() == pytest.approx(x0) and v[:, 1].max() == pytest.approx(y1)
    assert _z(asm)["T2_Z3"] == (23, 26) and t2.handle and not asm.errors


def test_explode_keeps_upper_set_above_lower(tmp_path):
    asm = _stack(_load(tmp_path))
    dz = dict(zip((p.block for p in asm.parts), explode_offsets(asm, 1.0)))
    assert 0 == dz["D1_BASE"] < dz["D2_Z8"] < dz["T1_BASE"] < dz["T2_Z3"]


def test_third_tier(tmp_path):
    def third(doc):
        msp = doc.modelspace()
        _rect(msp, "lapghep", 1200, 0, 500, 300)
        msp.add_text("BA", height=10).set_placement((1400, -30))
        _rect(doc.blocks.new("B1_BASE"), "PHOI 4", 0, 0, 80, 40)
        msp.add_blockref("B1_BASE", (1300, 100))
    data = _load(tmp_path, extra=third)
    data[2]["DUOI+TREN"] = _stack(data)
    asm = _stack(data, lower="DUOI+TREN", upper="BA")
    assert _z(asm)["B1_BASE"] == (26, 30) and asm.members == ("DUOI", "TREN", "BA") and not asm.errors
    specs = [data[2]["DUOI+TREN"].spec, asm.spec, StackSpec("DUOI", "BA")]
    assert [s.name for s in drop_stack(specs, "DUOI+TREN")] == ["DUOI+BA"]


def test_settings_follow_sources_until_edited(tmp_path):
    data = _load(tmp_path)
    low, up = data[2]["DUOI"], data[2]["TREN"]
    asm = _stack(data)
    up.parts[0].color, low.sets = "#112233", 4
    inherit(asm, low, up)
    assert asm.parts[2].color == "#112233" and asm.sets == 4
    asm.parts[0].alias = "Đế"
    save_positions(asm)
    assert os.path.exists(tmp_path / "chong.DUOI+TREN.lapghep.json")
    up.parts[0].color = ""
    again = _stack(data)
    assert again.parts[0].alias == "Đế"
    assert low.parts[0].alias == ""


def test_times_come_from_source_sets(tmp_path):
    from jig2d3d.core import cost
    data = _load(tmp_path)
    cost.save_drawing_times(data[2]["DUOI"], cost.DrawingTimes(manual={"D1": 60.0}))
    cost.save_drawing_times(data[2]["TREN"], cost.DrawingTimes(manual={"T1": 90.0}))
    assert cost.load_drawing_times(_stack(data)).manual == {"D1": 60.0, "T1": 90.0}


def test_specs_are_saved_and_in_snapshot(tmp_path):
    data = _load(tmp_path)
    dxf = data[0].path
    specs = put_stack([], StackSpec("DUOI", "TREN", "corner", 90, 1, 2, 3))
    specs = put_stack(specs, StackSpec("DUOI", "TREN", dz=5))
    save_stacks(dxf, specs)
    assert load_stacks(dxf) == specs == [StackSpec("DUOI", "TREN", dz=5)]
    snapshot.save_snapshot(dxf)
    save_stacks(dxf, [])
    assert load_stacks(dxf) == [] and not os.path.exists(stacks_path(dxf))
    snapshot.restore_snapshot(dxf)
    assert load_stacks(dxf) == specs
    with open(stacks_path(dxf), "w") as f:
        f.write("{hong")
    assert load_stacks(dxf) == []


def test_missing_base_is_refused(tmp_path):
    data = _load(tmp_path)
    data[2]["TREN"].parts.pop(0)
    with pytest.raises(ValueError, match="'TREN' thiếu tấm BASE"):
        _stack(data)


@pytest.mark.parametrize("rot", [0, 90])
def test_step_export(tmp_path, rot):
    asm = _stack(_load(tmp_path), rot=rot)
    out = tmp_path / "chong.step"
    assert save_assembly_step(asm, str(out)) == pytest.approx(asm.volume, rel=1e-3)
    from jig2d3d.core.step_part import load_step_part
    verts = load_step_part(str(out), "Z+").verts
    assert verts[:, 2].max() - verts[:, 2].min() == pytest.approx(26, abs=1e-3)


def test_dialog(monkeypatch):
    from PySide6 import QtWidgets
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from jig2d3d.ui.stack_dialog import StackDialog
    old = StackSpec("A", "B", "corner", 180, 1, 2, -3)
    d = StackDialog(None, ["A", "B", "C"], [old], "A+B")
    d._accept()
    assert d.spec == old and not d.b_del.isHidden()
    d._pick("A+B", "B")
    assert not d.b_ok.isEnabled()
    d._pick("A+B", "C")
    assert d.b_ok.isEnabled() and d.b_del.isHidden() and d.dx.value() == 0
    d._pick("A", "B")
    d._swap()
    assert (d.lower.currentText(), d.upper.currentText()) == ("B", "A")


def test_messages_have_chinese(tmp_path):
    from jig2d3d import i18n
    data = _load(tmp_path)
    msgs = [i.message for a in (_stack(data), _stack(data, dx=500)) for i in a.issues if i.message.startswith("Bộ '")]
    assert len(msgs) == 2 and all(i18n._by_pattern(m) for m in msgs)


def test_main_window_flow(tmp_path, monkeypatch):
    """Bấm Chồng bộ -> bộ mới hiện ra; mở lại thì tự dựng; xoá thì mất."""
    from types import SimpleNamespace

    from jig2d3d.ui.main_window import MainWindow
    base, sets, asms = _load(tmp_path)
    fake = SimpleNamespace(_progress=lambda *a: SimpleNamespace(setLabelText=lambda t: None, close=lambda: None),
                           _wait=lambda job: job.run())
    fake._add_stacks = lambda *a: MainWindow._add_stacks(fake, *a)
    s, a = list(sets), list(asms.values())
    k = MainWindow._change_stacks(fake, base, s, a, SimpleNamespace(spec=StackSpec("DUOI", "TREN"), removed=""), 0)
    assert k == 2 and s[2].name == a[2].tag == "DUOI+TREN" and not fake._stack_warn
    s2, a2 = list(sets), list(asms.values())
    fake._add_stacks(base, s2, a2, fake._progress())
    assert [x.name for x in s2] == ["DUOI", "TREN", "DUOI+TREN"]
    k = MainWindow._change_stacks(fake, base, s, a, SimpleNamespace(spec=None, removed="DUOI+TREN"), 2)
    assert k == 0 and len(s) == len(a) == 2 and load_stacks(base.path) == []
    save_stacks(base.path, [StackSpec("DUOI", "MAT")])
    fake._add_stacks(base, s, a, fake._progress())
    assert len(s) == 2 and "'MAT'" in fake._stack_warn
