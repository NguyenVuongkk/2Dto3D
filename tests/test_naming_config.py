"""Kiểm thử cấu hình quy tắc đặt tên layer / block và hộp thoại Cài đặt (GD18).

Mọi test đều dùng thư mục tạm `tmp_path` qua `set_config_path`, tuyệt đối không ghi vào `~/.jig2d3d` thật
và không mở hộp thoại (`show()` / `exec()`) trên màn hình.
"""
from __future__ import annotations

import json
import subprocess
import sys

import ezdxf
import pytest

from jig2d3d import i18n
from jig2d3d.core import naming_config as nc
from jig2d3d.core.assembly import build_assembly, parse_block_name
from jig2d3d.core.model import JigModel
from jig2d3d.core.rules import parse_layer
from jig2d3d.core.solid import build_solid, mesh_volume
from jig2d3d.ui import help_data as hd


@pytest.fixture(autouse=True)
def _isolated_naming_config(tmp_path):
    """Mỗi test dùng file JSON tạm riêng, kết thúc tự trả lại đường dẫn mặc định."""
    cfg_file = tmp_path / "quy_tac_ten.json"
    nc.set_config_path(str(cfg_file))
    try:
        yield cfg_file
    finally:
        i18n.set_lang("vi")
        nc.set_config_path(None)


def test_naming_config_has_no_qt_dependency():
    """core/naming_config.py phải thuần Python, không kéo PySide6 khi import."""
    code = (
        "import sys, jig2d3d.core.naming_config as nc; "
        "assert 'PySide6' not in sys.modules; "
        "assert nc.validate_config(nc.default_config()) == []"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


def test_default_config_valid_and_matches_legacy_cases():
    cfg = nc.default_config()
    assert nc.validate_config(cfg) == []
    cases = [
        ("PHOI 6", "PHOI", 6.0),
        ("PHOI_6.5", "PHOI", 6.5),
        ("F1.47+2.53--4.0", "F", 4.0),
        ("B4.2", "B", 4.2),
        ("THR", "THR", None),
        ("Thông", "THR", None),
        ("VAT 0.5+C1 BOT", "VAT", None),
        ("BOT V120 sau 3.0", "VTOOL", 3.0),
        ("BOT VAT90 sau 2.5", "VTOOL", 2.5),
        ("DAO VAT C0.2", "DAO", None),
        ("刻字", "LASER", None),
        ("激光", "LASER", None),
        ("lapghep", "LAPGHEP", None),
        ("Xuất bản vẽ", "XUAT", None),
        ("0", "IGNORE", None),
        ("Defpoints", "IGNORE", None),
    ]
    for name, kind, depth in cases:
        r = parse_layer(name)
        assert (r.kind, r.depth) == (kind, depth), name

    assert parse_block_name("A_B_Tren1_0").pos == "TREN"
    assert parse_block_name("P1_CHOT_-1.5").gap == -1.5
    assert parse_block_name("A01_BASE").pos == "BASE"
    assert nc.is_frame_block("lapghep") and nc.is_frame_block("LAP GHEP")


def test_add_and_delete_keywords_update_parser_model_and_help(_isolated_naming_config, tmp_path):
    # Tạo bản vẽ dùng layer "KHOAN" (ban đầu chưa được nhận dạng -> bị bỏ qua, không có lỗ thủng)
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True, dxfattribs={"layer": "PHOI 6"})
    msp.add_lwpolyline([(20, 20), (40, 20), (40, 40), (20, 40)], close=True, dxfattribs={"layer": "KHOAN"})
    fn = str(tmp_path / "khoan.dxf")
    doc.saveas(fn)

    m = JigModel(fn)
    assert parse_layer("KHOAN").kind == "IGNORE"
    v0, t0, _ = build_solid(m)
    assert mesh_volume(v0, t0) == pytest.approx(100 * 60 * 6)

    # Thêm từ khoá mới (KHOAN -> THR, tiếng Trung 毛坯 -> PHOI, 倒角 -> VAT) và xoá từ khoá cũ "THONG"
    cfg = nc.get_config()
    cfg.layer_rules = [r for r in cfg.layer_rules if nc.normalize(r.keyword) != "THONG"]
    cfg.layer_rules.append(nc.LayerKeyword("KHOAN", "THR", "Lỗ khoan thông"))
    cfg.layer_rules.append(nc.LayerKeyword("毛坯", "PHOI", "Phôi tiếng Trung"))
    cfg.layer_rules.append(nc.LayerKeyword("倒角", "VAT", "Vát tiếng Trung"))
    nc.save_config(cfg)

    assert _isolated_naming_config.is_file()
    data = json.loads(_isolated_naming_config.read_text(encoding="utf-8"))
    assert data["version"] == nc.CONFIG_VERSION

    # KHOAN được nhận là THR, THONG bị xoá nên không còn nhận
    assert parse_layer("KHOAN").kind == "THR"
    assert parse_layer("khoan_1").kind == "THR"
    assert parse_layer("THONG").kind == "IGNORE"
    assert parse_layer("Thông").kind == "IGNORE"
    assert parse_layer("毛坯 8").kind == "PHOI" and parse_layer("毛坯 8").depth == 8.0
    assert parse_layer("倒角C1.5").kind == "VAT" and parse_layer("倒角C1.5").chamfer == 1.5

    # Bản vẽ đang mở gọi reparse_rules() tự khoét lỗ thủng ngay
    m.reparse_rules()
    v1, t1, _ = build_solid(m)
    assert mesh_volume(v1, t1) == pytest.approx((100 * 60 - 20 * 20) * 6)

    # Bảng Trợ giúp và Đối chiếu tên tự phản ánh từ khoá mới
    thr_doc = next(d for d in hd.layer_rules() if d.kind == "THR")
    assert "KHOAN" in hd.T(thr_doc.pattern) and "THONG" not in hd.T(thr_doc.pattern)
    checks, _ = hd.collect_from_model(m)
    assert all(c.ok for c in checks)


def test_custom_block_keywords_and_deleted_old_block_keyword(tmp_path):
    cfg = nc.get_config()
    # Xoá "Tren", thêm "NEN" -> BASE, "UP" -> TREN, "PIN" -> CHOT, "KHUNG_RAP" -> LAPGHEP
    cfg.block_rules = [b for b in cfg.block_rules if nc.normalize(b.keyword) != "TREN"]
    cfg.block_rules.extend([
        nc.BlockKeyword("NEN", "BASE", "Tấm đế"),
        nc.BlockKeyword("UP", "TREN", "Lắp trên"),
        nc.BlockKeyword("PIN", "CHOT", "Chốt định vị"),
        nc.BlockKeyword("KHUNG_RAP", "LAPGHEP", "Block khung lắp"),
    ])
    nc.save_config(cfg)

    assert parse_block_name("A01_Tren1_0") is None          # từ khoá cũ đã xoá -> không nhận
    assert parse_block_name("A01_NEN").pos == "BASE"
    bn = parse_block_name("KTD_02_UP2_1.5")
    assert bn is not None and (bn.code, bn.pos, bn.level, bn.gap) == ("KTD_02", "TREN", 2, 1.5)
    pin = parse_block_name("P_PIN_-0.5")
    assert pin is not None and (pin.pos, pin.gap) == ("CHOT", -0.5)
    assert nc.is_frame_block("KHUNG_RAP")

    # Dựng lắp ghép thật với block khung và từ khoá mới
    doc = ezdxf.new()
    b1 = doc.blocks.new("M1_NEN")
    b1.add_lwpolyline([(0, 0), (50, 0), (50, 50), (0, 50)], close=True, dxfattribs={"layer": "PHOI 10"})
    b2 = doc.blocks.new("M2_UP1_2")
    b2.add_lwpolyline([(0, 0), (30, 0), (30, 30), (0, 30)], close=True, dxfattribs={"layer": "PHOI 4"})
    fb = doc.blocks.new("KHUNG_RAP")
    fb.add_lwpolyline([(0, 0), (150, 0), (150, 150), (0, 150)], close=True, dxfattribs={"layer": "0"})
    msp = doc.modelspace()
    msp.add_blockref("KHUNG_RAP", (0, 0))
    msp.add_blockref("M1_NEN", (10, 10))
    msp.add_blockref("M2_UP1_2", (15, 15))
    p = tmp_path / "asm_custom.dxf"
    doc.saveas(p)
    asm = build_assembly(JigModel(str(p)))
    assert len(asm.parts) == 2 and not asm.errors
    assert asm.parts[1].z0 == pytest.approx(12.0)

    # Help block_rules phản ánh UP và NEN
    b_docs = {d.key: d for d in hd.block_rules()}
    assert "NEN" in hd.T(b_docs["BASE"].pattern)
    assert "UP" in hd.T(b_docs["TREN"].pattern) and "Tren" not in hd.T(b_docs["TREN"].pattern)


def test_corrupt_or_missing_json_falls_back_to_default(_isolated_naming_config, tmp_path):
    # 1. File chưa tồn tại -> mặc định, không cảnh báo lỗi lúc khởi động
    nc.reload()
    assert nc.get_load_warning() == ""
    assert parse_layer("PHOI 6").kind == "PHOI"

    # 2. Nạp tường minh một đường dẫn không tồn tại -> rơi về mặc định + có cảnh báo nhẹ
    cfg_missing, warn_missing = nc.load_from_file(str(tmp_path / "khong_co.json"))
    assert warn_missing and len(cfg_missing.layer_rules) == len(nc.default_config().layer_rules)

    # 3. File JSON hỏng cú pháp -> không crash, rơi về mặc định + ghi nhận cảnh báo
    _isolated_naming_config.write_text("{json_hong: [1, 2", encoding="utf-8")
    nc.reload()
    assert "bị hỏng" in nc.get_load_warning()
    assert parse_layer("F2.5").depth == 2.5

    # 4. File JSON đúng cú pháp nhưng dữ liệu bên trong trùng từ khoá -> rơi về mặc định + cảnh báo
    bad_data = nc.default_config().to_dict()
    bad_data["layer_rules"].append({"keyword": "THR", "kind": "F", "note": ""})
    _isolated_naming_config.write_text(json.dumps(bad_data), encoding="utf-8")
    nc.reload()
    assert nc.get_load_warning() != ""
    assert parse_layer("THR").kind == "THR"


def test_validation_catches_empty_duplicate_and_ambiguous_in_vi_and_zh(tmp_path):
    cfg = nc.default_config()
    cfg.layer_rules.append(nc.LayerKeyword("   ", "THR"))                   # rỗng
    cfg.layer_rules.append(nc.LayerKeyword("thr", "LASER"))                 # trùng khác loại
    cfg.layer_rules.append(nc.LayerKeyword("KHOAN", "THR"))
    cfg.layer_rules.append(nc.LayerKeyword("KHOAN LO", "F"))                # nằm lọt / nhập nhằng
    cfg.layer_rules.append(nc.LayerKeyword("PHAY1", "F"))                   # kết thúc bằng chữ số
    cfg.block_rules.append(nc.BlockKeyword("BASE", "CHOT"))                 # trùng block
    cfg.block_rules.append(nc.BlockKeyword("TAM_NEN", "BASE"))              # chứa dấu '_'
    cfg.block_rules.append(nc.BlockKeyword("TREN_MOI", "DUOI"))             # chứa '_' / lọt

    errs_vi = nc.validate_config(cfg)
    assert len(errs_vi) >= 6
    joined_vi = "\n".join(e.message for e in errs_vi)
    assert "không được để trống" in joined_vi
    assert "trùng từ khoá" in joined_vi
    assert "nhập nhằng" in joined_vi
    assert "chữ số" in joined_vi
    assert "'_'" in joined_vi

    # Không cho lưu khi còn lỗi nặng
    out_path = tmp_path / "blocked.json"
    with pytest.raises(ValueError):
        nc.export_to_file(cfg, str(out_path))
    assert not out_path.exists()

    # Dịch đầy đủ sang tiếng Trung
    i18n.set_lang("zh")
    errs_zh = nc.validate_config(cfg)
    assert len(errs_zh) == len(errs_vi)
    for e in errs_zh:
        assert any("\u4e00" <= ch <= "\u9fff" for ch in e.message), e.message


def test_settings_dialog_in_memory_without_showing(_isolated_naming_config, tmp_path):
    from PySide6 import QtWidgets
    from jig2d3d.ui.settings_dialog import COL_KW, NamingSettingsDialog

    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    saved_calls = []
    dlg = NamingSettingsDialog(None, on_saved=lambda: saved_calls.append(1))

    # Thêm dòng mới "KHOAN" -> THR (mặc định add_row ở tab 0 chọn THR)
    row = dlg.add_row()
    # Khi vừa thêm dòng trống -> try_save(interactive=False) phải chặn lưu
    assert not dlg.try_save(interactive=False)
    assert not _isolated_naming_config.exists()

    dlg.t_layer.item(row, COL_KW).setText("KHOAN")
    # Ô "Thử tên" dùng hàm parse thật ngay trên dữ liệu đang sửa
    dlg.probe_edit.setText("KHOAN 1")
    desc, tone = dlg.probe_description("KHOAN 1")
    assert tone == "success" and "Phay thủng" in desc

    # Thử tên ở tab Block
    dlg.tabs.setCurrentIndex(1)
    b_desc, b_tone = dlg.probe_description("KTD01_Tren2_-0.5")
    assert b_tone == "success" and "KTD01" in b_desc and "-0.5" in b_desc

    # Xuất ra file & nạp lại từ file
    exported = tmp_path / "exported_rules.json"
    assert dlg.export_to_path(str(exported)) == []
    assert exported.is_file()

    # Khôi phục mặc định trong hộp thoại -> KHOAN biến mất
    dlg.tabs.setCurrentIndex(0)
    dlg.restore_defaults(confirm=False)
    _, tone_after_rst = dlg.probe_description("KHOAN")
    assert tone_after_rst == "warning"

    # Nạp lại từ file đã xuất -> KHOAN quay trở lại, bấm Lưu thành công
    assert dlg.import_from_path(str(exported)) == ""
    assert dlg.try_save(interactive=False)
    assert len(saved_calls) == 1
    assert parse_layer("KHOAN").kind == "THR"

    # Đổi sang tiếng Trung và về lại tiếng Việt không lỗi
    i18n.set_lang("zh")
    dlg.retranslate()
    assert "图层" in dlg.tabs.tabText(0) and "块" in dlg.tabs.tabText(1)
    i18n.set_lang("vi")
    dlg.retranslate()
