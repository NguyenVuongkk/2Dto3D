"""Người dùng đổi thứ tự phân rã: vít nằm giữa thanh đỡ và đệm -> đưa ra dưới đệm."""
from __future__ import annotations

import ezdxf
import pytest

from jig2d3d.core.assembly import (auto_step, build_assembly, explode_offsets, has_own_step, move_step, save_positions,
                                   set_side)
from jig2d3d.core.model import JigModel


def _asm(tmp_path, items, size=(200, 80), name="a.dxf"):
    """Tấm nền dày 10; items: (tên block, dày, rộng, cao, x, y[, lỗ vuông])."""
    doc = ezdxf.new()
    msp = doc.modelspace()

    def rect(b, x, y, w, h, layer):
        b.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True, dxfattribs={"layer": layer})

    rect(doc.blocks.new("N_BASE"), 0, 0, *size, "PHOI 10")
    rect(msp, 0, 500, 400, 200, "lapghep")
    msp.add_blockref("N_BASE", (10, 510))
    for block, T, w, h, x, y, *hole in items:
        if block not in doc.blocks:
            b = doc.blocks.new(block)
            rect(b, 0, 0, w, h, f"PHOI {T}")
            if hole:
                rect(b, (w - hole[0]) / 2, (h - hole[0]) / 2, hole[0], hole[0], "THR")
        msp.add_blockref(block, (10 + x, 510 + y))
    p = tmp_path / name
    doc.saveas(p)
    return build_assembly(JigModel(str(p)))


# thanh đỡ dưới tấm nền; vít ở 2 chỗ có đệm, 1 chỗ không có đệm
JIG = [("BAR_Z-10", 20, 180, 30, 5, 5),
       ("VIT_Z-26", 8, 6, 6, 20, 15), ("DEM_Z-30", 6, 14, 14, 16, 11),
       ("VIT_Z-26", 8, 6, 6, 80, 15), ("DEM_Z-30", 6, 14, 14, 76, 11),
       ("VIT_Z-26", 8, 6, 6, 140, 15)]


def _lifts(a):
    return [p.lift for p in a.parts]


def test_screw_goes_below_washer_everywhere_the_pair_appears(tmp_path):
    a = _asm(tmp_path, JIG)
    auto = [0, -1, -2, -3, -2, -3, -2]
    assert _lifts(a) == auto and not has_own_step(a, a.parts)
    assert move_step(a, [a.parts[2]], up=False)
    assert _lifts(a) == [0, -1, -3, -2, -3, -2, -2]
    assert explode_offsets(a, 1.0)[2] < explode_offsets(a, 1.0)[3]
    assert not move_step(a, [a.parts[2]], up=False)           # đã ngoài cùng
    assert _lifts(a) == [0, -1, -3, -2, -3, -2, -2]
    assert move_step(a, [a.parts[2]], up=True)                # bấm ngược lại là về chỗ cũ
    assert _lifts(a) == auto


def test_moving_past_plate_then_auto(tmp_path):
    a = _asm(tmp_path, JIG)
    auto = _lifts(a)
    assert move_step(a, [a.parts[2]], up=True)                # vít lên trên thanh đỡ
    assert a.parts[2].lift == -1 and a.parts[1].lift == -2 and a.parts[3].lift == -3
    assert move_step(a, [a.parts[2]], up=True)                # sát tấm nền rồi: chuyển lên phía trên
    assert a.parts[2].lift == 1 and a.parts[1].lift == -1
    assert has_own_step(a, [a.parts[2]])
    auto_step(a, a.parts)
    assert _lifts(a) == auto and not a.apart


def test_order_is_saved_and_survives_height_change(tmp_path):
    a = _asm(tmp_path, JIG)
    move_step(a, [a.parts[2]], up=False)
    save_positions(a)
    assert _lifts(_asm(tmp_path, JIG)) == _lifts(a)
    taller = [(n.replace("VIT_Z-26", "VIT_Z-27"), *r) for n, *r in JIG]
    assert _lifts(_asm(tmp_path, taller)) == _lifts(a)
    auto_step(a, a.parts)
    save_positions(a)
    assert _lifts(_asm(tmp_path, JIG)) == [0, -1, -2, -3, -2, -3, -2]


def test_pin_inside_hole_can_be_ordered(tmp_path):
    """Chốt lọt trong lỗ không 'che' linh kiện nào, vẫn đổi thứ tự được; chốt CHOT cũng vậy."""
    a = _asm(tmp_path, [("VONG_Z6", 6, 30, 30, 20, 20, 10), ("TRUC_Z8", 8, 6, 6, 32, 32), ("P_CHOT_9", 9, 4, 4, 90, 40),
                        ("NAP_Z4", 4, 30, 30, 80, 30)])
    lift = lambda: {p.bn.code: p.lift for p in a.parts}
    ring, shaft, pin, cap = a.parts[1:]
    assert lift()["VONG"] == lift()["TRUC"] == 1 and pin.lift > cap.lift
    assert move_step(a, [shaft], up=True) and shaft.lift == 2 and ring.lift == 1
    assert move_step(a, [pin], up=False) and pin.lift < cap.lift
    assert move_step(a, [pin], up=False) and pin.lift == -1
    auto_step(a, [pin])
    assert pin.lift == max(lift().values())


def test_contradicting_choices_still_give_an_order(tmp_path):
    """Cặp đã chọn ngược với thứ tự tự động của cái nằm giữa: không treo, vẫn đúng cặp đã chọn."""
    a = _asm(tmp_path, [("A_Z2", 2, 30, 30, 20, 20), ("B_Z4", 2, 30, 30, 20, 20), ("C_Z6", 2, 30, 30, 20, 20)])
    a.apart = [("a", "c")]
    set_side(a, [], "")
    A, B, C = (p.lift for p in a.parts[1:])
    assert A > C and sorted((A, B, C)) == [1, 2, 3]


@pytest.mark.parametrize("n", [1, 2])
def test_buttons_on_3d(tmp_path, n):
    from PySide6 import QtWidgets
    from jig2d3d.ui.asm_panel import AssemblyEditor, AssemblyView
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    a = _asm(tmp_path, JIG)
    view = AssemblyView(a, "A")
    ed = AssemblyEditor(a, view)
    try:
        view.resize(900, 600)
        view.show()
        app.processEvents()
        view._clicked_at = view.rect().center()
        view.part_clicked.emit(a.parts[2])
        bar = view.hide_bar
        assert not bar.isHidden() and bar.auto.isHidden() and not bar.down.isHidden()
        bar.down.click()
        assert a.parts[2].lift == -3 and view.sl.value() == 100
        assert not bar.isHidden() and bar.part is a.parts[2] and not bar.auto.isHidden()      # bấm tiếp được
        if n == 2:
            bar.auto.click()
            assert a.parts[2].lift == -2 and bar.auto.isHidden()
        view.part_clicked.emit(a.parts[0])
        assert bar.down.isHidden()                             # tấm nền đứng yên
    finally:
        view.close_plotter()
        ed.close()
        view.close()
