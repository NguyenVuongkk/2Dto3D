"""Báo giá nhanh pallet hàn sóng (không cần bản vẽ jig)."""
from jig2d3d.core.quote import QuoteInput, estimate_features, export_csv, load_params, quote, read_pnp

ALTIUM = """Altium Designer Pick and Place Locations
Units used in this file : mm

"Designator","Comment","Layer","Footprint","Center-X(mm)","Center-Y(mm)","Rotation","Description"
"R1","10k","BottomLayer","0603","10.00","10.00","0",""
"R2","10k","BottomLayer","0603","12.00","10.00","90",""
"C1","1u","TopLayer","0805","50.00","40.00","0",""
"J1","HDR","TopLayer","HDR-1X4","30.00","60.00","0",""
"J2","HDR","TopLayer","HDR-1X4","33.00","60.00","0",""
"U1","","TopLayer","DIP-8","80.00","20.00","90",""
"""

KICAD = """Ref,Val,Package,PosX,PosY,Rot,Side
R1,10k,R_0603,10,10,0,bottom
J1,Conn,PinHeader_1x04,30,60,0,top
"""


def test_read_pnp_altium_and_kicad():
    c = read_pnp(ALTIUM)
    assert len(c) == 6
    assert sum(x.tht for x in c) == 3
    assert sum(x.bottom for x in c) == 2
    assert c[0].size == (1.6, 0.8)
    k = read_pnp(KICAD)
    assert [x.ref for x in k] == ["R1", "J1"] and k[0].bottom and k[1].tht


def test_features_merge_close_parts():
    f = estimate_features(QuoteInput(pcb_w=100, pcb_h=80, comps=read_pnp(ALTIUM)))
    assert f.so_cua_so == 2          # J1 + J2 sát nhau → 1 cửa sổ, U1 riêng
    assert f.so_hoc == 1             # R1 + R2 gộp 1 hốc
    assert f.phoi_w == 150 and f.phoi_h == 130
    assert f.phoi_day >= 1.6 + 2.5 + 1.5


def test_quote_manual_and_qty_discount(tmp_path):
    p = load_params(str(tmp_path / "khong_co.json"))
    kw = dict(pcb_w=200, pcb_h=150, so_smd_duoi=10)
    q1 = quote(QuoteInput(so_tht=5, so_luong=1, **kw), p)
    q10 = quote(QuoteInput(so_tht=5, so_luong=10, **kw), p)
    q_more = quote(QuoteInput(so_tht=15, so_luong=1, **kw), p)
    assert q1.don_gia > q10.don_gia > 0
    assert q_more.don_gia > q1.don_gia
    assert q1.feat.so_cua_so > 0
    out = tmp_path / "bg.csv"
    export_csv(q1, str(out))
    assert "Đơn giá bán" in out.read_text(encoding="utf-8-sig")


def test_user_params_override(tmp_path):
    f = tmp_path / "bg.json"
    f.write_text('{"gio_may": 1, "vat_lieu": {"Durostone": {"gia_kg": 1}}}', encoding="utf-8")
    p = load_params(str(f))
    assert p["gio_may"] == 1 and p["vat_lieu"]["Durostone"]["gia_kg"] == 1
    assert p["vat_lieu"]["Durostone"]["ty_trong"] == 1.9
