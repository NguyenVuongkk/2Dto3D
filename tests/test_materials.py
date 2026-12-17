"""Danh sách vật liệu tuỳ chỉnh (GD19): mặc định, thêm/xoá, file hỏng, kiểm tra lỗi, hộp thoại Cài đặt.

Mọi test dùng file tạm (conftest cô lập `~/.jig2d3d`) và không mở hộp thoại lên màn hình.
"""
from __future__ import annotations

import json
import subprocess
import sys

import ezdxf
import pytest

from jig2d3d import i18n
from jig2d3d.core import materials as mt
from jig2d3d.core.solid import PART_DENSITY, mass_g


def test_materials_module_has_no_qt_dependency():
    code = ("import sys, jig2d3d.core.materials as m; assert 'PySide6' not in sys.modules; "
            "assert m.validate_config(m.default_config()) == []")
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


def test_default_values_match_legacy():
    assert mt.default_name() == "Nhôm"
    legacy = {"Nhôm": 2.70, "Bakelite": 1.40, "FR4": 1.85, "Durostone": 1.90, "SUS304": 7.93,
              "Nhôm anode cafe": 2.70, "Nhôm anode đen": 2.70, "Durostone (xanh)": 1.90,
              "Durostone (đen)": 1.90, "Thép": 7.85}
    for k, v in legacy.items():
        assert PART_DENSITY[k] == v
    assert mt.COLOR_MAP["Nhôm"] == "#c3c8cf" and mt.COLOR_MAP["Bakelite"] == "#b5652b"
    assert mass_g(1000, mt.density_of("Nhôm")) == pytest.approx(2.70)


def test_add_material_applies_everywhere_without_restart():
    cfg = mt.get_config()
    cfg.materials.append(mt.Material("Ertalyte", 1.38, "#aabbcc"))
    mt.save_config(cfg)
    assert PART_DENSITY["Ertalyte"] == 1.38                  # cùng dict với solid.PART_DENSITY
    from jig2d3d.ui.view3d import DENSITY, MATERIALS, mass_str
    assert DENSITY["Ertalyte"] == 1.38 and MATERIALS["Ertalyte"] == "#aabbcc"
    assert mass_str(1000, "Ertalyte") == "1.4 g"
    assert list(PART_DENSITY)[-1] == "Ertalyte"              # giữ thứ tự thêm vào


def test_remove_material_and_default_switch():
    cfg = mt.get_config()
    cfg.materials = [m for m in cfg.materials if m.name != "Nhôm"]
    cfg.default = "FR4"
    mt.save_config(cfg)
    assert "Nhôm" not in PART_DENSITY and mt.default_name() == "FR4"
    assert mt.density_of("Nhôm") == mt.FALLBACK_DENSITY       # vật liệu cũ không làm crash


def test_corrupt_file_falls_back_to_defaults():
    p = mt.config_path()
    with open(p, "w", encoding="utf-8") as f:
        f.write("{khong phai json")
    mt.reload()
    assert mt.get_load_warning() and "Nhôm" in PART_DENSITY
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"materials": [{"name": "A", "density": -1}], "default": "A"}, f)
    mt.reload()
    assert "Nhôm" in PART_DENSITY and "A" not in PART_DENSITY


def test_validation_rules():
    ok = mt.default_config()
    assert mt.validate_config(ok) == []
    bad = mt.default_config()
    bad.materials.append(mt.Material("nhôm", 2.7))                       # trùng tên (không phân biệt hoa/thường)
    bad.materials.append(mt.Material("", 2.7))                            # tên rỗng
    bad.materials.append(mt.Material("X", 0))                             # khối lượng riêng ≤ 0
    bad.materials.append(mt.Material("Y", 99))                            # quá vô lý
    bad.materials.append(mt.Material("Z", 1, "đỏ"))                       # màu sai
    assert len(mt.validate_config(bad)) == 5
    assert mt.validate_config(mt.MaterialConfig([], "")) != []            # phải còn ít nhất 1
    nodef = mt.default_config()
    nodef.default = "không có"
    assert mt.validate_config(nodef) != []
    with pytest.raises(ValueError):
        mt.save_config(bad)                                               # không cho lưu khi còn lỗi


def test_removed_material_in_saved_positions_warns_not_crashes(tmp_path):
    from jig2d3d.core.assembly import build_assembly, load_positions, save_positions
    from jig2d3d.core.model import JigModel
    doc = ezdxf.new()
    msp = doc.modelspace()
    b = doc.blocks.new("A01_BASE")
    b.add_lwpolyline([(0, 0), (100, 0), (100, 80), (0, 80)], close=True, dxfattribs={"layer": "PHOI 6"})
    msp.add_lwpolyline([(-10, -10), (300, -10), (300, 300), (-10, 300)], close=True, dxfattribs={"layer": "lapghep"})
    msp.add_blockref("A01_BASE", (20, 20))
    p = tmp_path / "a.dxf"
    doc.saveas(p)

    cfg = mt.get_config()
    cfg.materials.append(mt.Material("Tam", 3.0, "#112233"))
    mt.save_config(cfg)
    asm = build_assembly(JigModel(str(p)))
    asm.parts[0].material = "Tam"
    save_positions(asm)

    cfg.materials = [m for m in cfg.materials if m.name != "Tam"]
    mt.save_config(cfg)                                                   # xoá vật liệu đang dùng
    asm2 = build_assembly(JigModel(str(p)))
    load_positions(asm2)
    assert asm2.parts[0].material == mt.default_name()
    assert any("Tam" in i.message for i in asm2.read_issues)
    assert asm2.parts[0].mass_g > 0                                       # vẫn tính được khối lượng


def test_settings_dialog_materials_tab():
    from PySide6 import QtWidgets
    from jig2d3d.ui.settings_dialog import MCOL_COLOR, MCOL_DEF, MCOL_DENS, MCOL_NAME, TAB_MAT, NamingSettingsDialog
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    saved = []
    dlg = NamingSettingsDialog(None, on_saved=lambda: saved.append(1))
    dlg.tabs.setCurrentIndex(TAB_MAT)
    n0 = dlg.t_mat.rowCount()
    assert n0 == len(mt.get_config().materials)

    r = dlg.add_row()                                          # dòng trống -> chặn lưu
    assert dlg.t_mat.rowCount() == n0 + 1
    assert not dlg.try_save(interactive=False) and not saved
    dlg.t_mat.item(r, MCOL_NAME).setText("Ertalyte")
    dlg.t_mat.item(r, MCOL_DENS).setText("1,38")               # chấp nhận dấu phẩy
    btn = dlg.t_mat.cellWidget(r, MCOL_COLOR)
    dlg.set_material_color(btn, "#112233")
    assert dlg.try_save(interactive=False) and saved
    assert PART_DENSITY["Ertalyte"] == 1.38 and mt.COLOR_MAP["Ertalyte"] == "#112233"

    # đổi thứ tự + đặt mặc định + xoá
    dlg.t_mat.selectRow(r)
    dlg.move_material(-1)
    assert dlg.t_mat.item(r - 1, MCOL_NAME).text() == "Ertalyte"      # đã lên 1 dòng
    last = dlg.t_mat.rowCount() - 1
    dlg.t_mat.item(last, MCOL_DEF).setCheckState(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Checked)
    assert dlg.build_material_config().default == dlg.t_mat.item(last, MCOL_NAME).text()
    dlg.t_mat.selectRow(last)
    dlg.remove_material()                                      # xoá dòng mặc định -> dòng đầu thành mặc định
    assert dlg.build_material_config().default == dlg.t_mat.item(0, MCOL_NAME).text()
    dlg.restore_material_defaults(confirm=False)
    assert dlg.t_mat.rowCount() == len(mt.default_config().materials)
    dlg.close()


def test_settings_dialog_import_export_materials(tmp_path):
    from PySide6 import QtWidgets
    from jig2d3d.ui.settings_dialog import NamingSettingsDialog
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    f = tmp_path / "vl.json"
    cfg = mt.default_config()
    cfg.materials.append(mt.Material("Ngoai", 4.4, "#010203"))
    mt.export_to_file(cfg, str(f))
    dlg = NamingSettingsDialog(None)
    assert dlg.import_materials_from_path(str(f)) == ""
    assert dlg.t_mat.rowCount() == len(cfg.materials)
    assert dlg.import_materials_from_path(str(tmp_path / "khong_co.json")) != ""
    dlg.close()


def test_material_translations():
    i18n.set_lang("zh")
    try:
        cfg = mt.MaterialConfig([mt.Material("", 1.0)], "")
        for _, msg in mt.validate_config(cfg):
            assert any("一" <= ch <= "鿿" for ch in msg), msg
        out = i18n.tr("Vật liệu '{m}' của {b} không còn trong danh sách (Cài đặt → Vật liệu), "
                      "dùng vật liệu mặc định '{d}'.".format(m="Tam", b="A01_BASE", d="Nhôm"))
        assert any("一" <= ch <= "鿿" for ch in out), out
    finally:
        i18n.set_lang("vi")


def test_finish_label(tmp_path):
    """Vật liệu mang theo xử lý bề mặt: nhãn BOM = 'vật liệu / xử lý bề mặt'."""
    cfg = mt.default_config()
    cfg.materials[0].finish = "Anod đen"
    mt.set_materials_path(tmp_path / "vl.json")
    try:
        mt.save_config(cfg)
        assert mt.finish_of(cfg.materials[0].name) == "Anod đen"
        assert mt.material_finish_label(cfg.materials[0].name) == f"{cfg.materials[0].name} / Anod đen"
        assert mt.material_finish_label(cfg.materials[1].name) == cfg.materials[1].name
        assert mt.material_finish_label("") == ""
    finally:
        mt.set_materials_path(None)


def test_material_names_dialog_add_and_remove(tmp_path, monkeypatch):
    """Nút + thêm vật liệu mới (kèm khối lượng riêng), nút − xoá; vật liệu bị xoá báo đổi về 'để trống'."""
    from PySide6 import QtWidgets
    from jig2d3d.core import materials
    from jig2d3d.ui.material_names import C_DENS, C_NAME, MaterialNamesDialog
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    materials.set_materials_path(tmp_path / "vl.json")
    try:
        dlg = MaterialNamesDialog()
        n = dlg.table.rowCount()
        dlg.add_row()
        dlg.table.item(n, C_NAME).setText("Đồng")
        dlg.table.item(n, C_DENS).setText("8,9")
        dlg.table.selectRow(0)                      # xoá dòng đầu (vật liệu mặc định cũ)
        gone = dlg.table.item(0, C_NAME).text()
        dlg.remove_rows()
        dlg.accept()
        assert dlg.renames.get(gone) == ""
        assert materials.DENSITY_MAP["Đồng"] == 8.9 and gone not in materials.DENSITY_MAP
        assert materials.default_name() in materials.DENSITY_MAP     # mặc định bị xoá thì đổi sang vật liệu còn lại
    finally:
        materials.set_materials_path(None)
