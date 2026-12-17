"""Chi phí 1 bộ jig (core/cost.py): phôi thô + lượng dư, thời gian từ JSON / nhập tay, kho giá linh kiện mua."""
from __future__ import annotations

import json

import ezdxf
import pytest
from PySide6 import QtWidgets

from jig2d3d.core import cost

# BASE 200×150 dày 5, 2 tấm 100×20 dày 5 (xoay 90°), 4 lò xo tiêu chuẩn
NAMES = [("KTD1-01_BASE", 200, 150), ("KTD1-02_Tren1_0", 100, 20), ("lktc_LOXO_Duoi1_0", 10, 10)]


def make_dxf(tmp_path):
    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (900, 0), (900, 300), (0, 300)], close=True, dxfattribs={"layer": "lapghep"})
    for n, w, h in NAMES:
        b = doc.blocks.new(n)
        b.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True, dxfattribs={"layer": "PHOI 5"})
    m.add_blockref(NAMES[0][0], (10, 10))
    m.add_blockref(NAMES[1][0], (300, 20), dxfattribs={"rotation": 90})
    m.add_blockref(NAMES[1][0], (340, 20), dxfattribs={"rotation": 90})
    for i in range(4):
        m.add_blockref(NAMES[2][0], (30 + 20 * i, 60))
    p = tmp_path / "chiphi.dxf"
    doc.saveas(p)
    return p


def load(p):
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel
    return build_assembly(JigModel(str(p)))


def write_times(tmp_path, data) -> str:
    p = tmp_path / "thoigian.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return str(p)


SAMPLE = {"dinh_dang": "giacong-thoigian", "phien_ban": 1, "linh_kien": {
    "KTD1-01": {"thoi_gian_1_cai_s": 1800.0, "thoi_gian_1_cai_phut": 30.0, "chuong_trinh": []},
    "KTD9-99": {"thoi_gian_1_cai_s": 5.0}}}


def test_allowance_defaults_by_material():
    assert cost.default_allowance("Nhôm A6061") == 10 and cost.default_allowance("Durostone (xanh)") == 10
    assert cost.default_allowance("FR4") == 20 and cost.default_allowance("Bakelite") == 20
    assert cost.default_allowance("SUS304") == 0


def test_load_times_variants(tmp_path):
    assert cost.load_times(write_times(tmp_path, SAMPLE)) == {"ktd1-01": 1800.0, "ktd9-99": 5.0}
    # chỉ có phút / chỉ có danh sách chương trình / dạng danh sách
    alt = {"linh_kien": {"A_H5": {"thoi_gian_1_cai_phut": 2},
                         "B": {"chuong_trinh": [{"thoi_gian_s": 10}, {"thoi_gian_s": 5.5}]}}}
    assert cost.load_times(write_times(tmp_path, alt)) == {"a": 120.0, "b": 15.5}
    lst = [{"ma": "C", "thoi_gian_s": 7}]
    assert cost.load_times(write_times(tmp_path, lst)) == {"c": 7.0}
    with pytest.raises(ValueError):
        cost.load_times(write_times(tmp_path, {"linh_kien": {}}))


def test_compute_material_machining_and_bought(tmp_path):
    asm = load(make_dxf(tmp_path))
    mat = next(p.material for p in asm.parts if p.block == "KTD1-01_BASE")
    cfg = cost.CostConfig(hour_rate=360_000, materials={mat.casefold(): cost.MatCost(100_000, 10, 10)})
    book = cost.PriceBook()
    times = cost.import_times(asm, write_times(tmp_path, SAMPLE))[0]
    rep = cost.compute(asm, cfg, book, times)
    rows = {r.name: r for r in rep.rows}
    base, top, spring = rows["KTD1-01"], rows["KTD1-02"], rows["LOXO"]
    from jig2d3d.core.materials import density_of
    d = density_of(mat)
    assert base.blank == pytest.approx((210, 160, 5)) and top.blank == pytest.approx((110, 30, 5))  # xoay 90° vẫn dài ≥ rộng
    assert base.kg == pytest.approx(210 * 160 * 5 * d / 1e6)
    assert base.mat_cost == pytest.approx(base.kg * 100_000)
    assert base.mach_cost == pytest.approx(0.5 * 360_000) and base.time_src == "file"
    assert top.qty == 2 and top.seconds is None and top.mach_cost == 0 and top.notes
    assert spring.kind == "mua" and spring.qty == 4 and spring.buy_cost is None and spring.total == 0
    # nhập tay: thời gian (lưu cạnh bản vẽ) và giá mua (kho, khớp mọi chiều cao)
    times.manual["ktd1-02"] = 90
    cost.save_drawing_times(asm, times)
    book.set("LOXO_Z13", 2500)
    book.save()
    rep = cost.compute(asm, cfg, cost.PriceBook.load(), cost.load_drawing_times(asm))
    rows = {r.name: r for r in rep.rows}
    assert rows["KTD1-02"].time_src == "tay" and rows["KTD1-02"].mach_cost == pytest.approx(9000)
    assert rows["LOXO"].buy_cost == 2500 and rep.bought == 10_000
    assert rep.total == pytest.approx(rep.material + rep.machining + 10_000)
    asm.parts[0].shown = False                       # bỏ tích -> không tính
    assert len(cost.compute(asm, cfg, book, times).rows) == len(rep.rows) - 1


def test_price_book_import_csv_and_xlsx(tmp_path):
    csv_path = tmp_path / "kho.csv"
    csv_path.write_text("Tên block;Giá;Ghi chú\nlktc_daioc-M4_Z14;1.500;đai ốc\nOC M3;abc\n", encoding="utf-8")
    book = cost.PriceBook()
    n, skipped = book.import_file(str(csv_path))
    assert n == 1 and len(skipped) == 1
    assert book.get("daioc-m4").price == 1500 and book.get(cost.price_key("daioc-M4_Z20")).note == "đai ốc"
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    wb.active.append(["Tên", "Giá"])
    wb.active.append(["chankep29", 12000])
    xp = tmp_path / "kho.xlsx"
    wb.save(xp)
    assert book.import_file(str(xp))[0] == 1 and book.get("chankep29").price == 12000


def test_money_and_vcb_rate():
    assert cost.money(1234567.4, cny=False) == "1.234.567 đ"
    assert cost.money(3953.16 * 10, 3953.16, cny=True) == "¥10.00"
    assert cost.money(5000, 0, cny=True) == "5.000 đ"            # chưa có tỷ giá -> VNĐ
    xml = ('<ExrateList><DateTime>12/17/2026 8:02:19 PM</DateTime>'
           '<Exrate CurrencyCode="CNY" CurrencyName="YUAN" Buy="3,792.13" Transfer="3,830.44" Sell="3,953.16" />'
           '</ExrateList>')
    assert cost.parse_vcb(xml) == (3953.16, "12/17/2026 8:02:19 PM")


def test_cost_dialog_and_pdf(tmp_path):
    from jig2d3d.ui.cost_dialog import CostDialog, parse_minutes, write_cost_pdf
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert parse_minutes("1:30") == 90 and parse_minutes("2,5") == 150 and parse_minutes("1h05:00") == 3900
    assert parse_minutes("") is None
    asm = load(make_dxf(tmp_path))
    dlg = CostDialog(None, asm, "chiphi")
    assert dlg.table.rowCount() == 3
    out = tmp_path / "bao_cao.pdf"
    write_cost_pdf(str(out), "chiphi", dlg.report, dlg.cfg, dlg.times, False)
    assert out.stat().st_size > 1000
    dlg.close()


def test_settings_saves_cost_columns_and_book():
    from jig2d3d.ui.settings_dialog import MCOL_ADDL, MCOL_NAME, MCOL_PRICE, TAB_COST, NamingSettingsDialog
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dlg = NamingSettingsDialog()
    t = dlg.t_mat
    row = next(r for r in range(t.rowCount()) if t.item(r, MCOL_NAME).text() == "FR4")
    assert t.item(row, MCOL_ADDL).text() == "20"                  # lượng dư mặc định
    t.item(row, MCOL_PRICE).setText("250.000")
    dlg.cost_tab.hour.setValue(300_000)
    dlg.tabs.setCurrentIndex(TAB_COST)
    r = dlg.cost_tab.table.rowCount()
    dlg.cost_tab.add_row()
    dlg.cost_tab.table.item(r, 0).setText("lktc_oc-M4_Z5")
    dlg.cost_tab.table.item(r, 1).setText("800")
    assert dlg.try_save(interactive=False)
    cfg = cost.load_config()
    assert cfg.hour_rate == 300_000 and cfg.mat("FR4").price_kg == 250_000 and cfg.mat("FR4").add_len == 20
    assert cost.PriceBook.load().get("oc-m4").price == 800
    dlg.close()
