"""Báo giá nhanh PALLET HÀN SÓNG khi chưa có bản vẽ jig.

Đầu vào: kích thước PCB + file pick & place (tọa độ linh kiện) hoặc số lượng nhập tay.
Từ đó ước lượng đặc trưng pallet (phôi, cửa sổ hở chân THT, hốc tránh SMD mặt dưới, vát dòng thiếc,
hạ bậc đặt board, số kẹp) → thời gian máy → giá. Đây là ước lượng ±15–20 %, dùng để chào giá;
khi đã có DXF thì tính lại bằng JigModel.

Đơn giá mặc định ở DEFAULT_PARAMS chỉ là số mẫu: công ty sửa trong file JSON (`load_params`).
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
from dataclasses import dataclass, field

from shapely.geometry import box
from shapely.ops import unary_union

DEFAULT_PARAMS: dict = {
    "tien_te": "VND",
    "vat_lieu": {                       # tỷ trọng g/cm³, giá/kg, hệ số khó gia công
        "Durostone": {"ty_trong": 1.9, "gia_kg": 450000, "he_so": 1.3},
        "Ricocel": {"ty_trong": 1.9, "gia_kg": 600000, "he_so": 1.0},
        "FR4": {"ty_trong": 1.85, "gia_kg": 300000, "he_so": 1.3},
        "Nhôm 6061": {"ty_trong": 2.7, "gia_kg": 120000, "he_so": 1.0},
    },
    "do_day_phoi": [5, 6, 8, 10],       # mm, chiều dày tấm có sẵn
    "le_phoi": 25.0,                    # mm, lề mỗi bên quanh PCB/panel (thanh tì băng tải)
    "khoang_board": 10.0,               # mm, khoảng cách giữa các board trên 1 pallet
    "bu_cat": 5.0,                      # mm, bù cắt phôi mỗi cạnh
    "khe_ho_board": 0.2,                # mm, khe hở hốc đặt board mỗi bên
    "tht_kich_thuoc": [10.0, 6.0],      # mm, vùng chân 1 linh kiện THT khi không biết footprint
    "tht_le": 1.5,                      # mm, nới cửa sổ quanh chân THT
    "smd_kich_thuoc": [3.0, 2.0],       # mm, linh kiện SMD mặt dưới khi không biết footprint
    "smd_le": 1.0,                      # mm, nới hốc tránh SMD
    "smd_cao": 2.0,                     # mm, chiều cao SMD mặt dưới → độ sâu hốc
    "gop_cach": 3.0,                    # mm, 2 vùng gần hơn thì gộp chung 1 cửa sổ/hốc
    "day_de_toi_thieu": 1.5,            # mm, đế còn lại dưới hốc SMD
    "mrr_cm3_phut": 12.0,               # tốc độ bóc vật liệu phay thô (vật liệu hệ số 1)
    "f_tinh_mm_phut": 1500.0,           # bước tiến phay tinh biên dạng
    "ap_mm": 2.0,                       # chiều sâu mỗi lớp phay tinh
    "f_vat_mm_phut": 1200.0,            # bước tiến dao V vát dòng thiếc
    "gio_may": 350000,                  # đơn giá giờ máy CNC
    "gio_cong": 80000,                  # đơn giá giờ công (lắp, QC, đóng gói)
    "phut_gá": 20.0,                    # phút gá phôi mỗi mặt
    "phut_cam_co_ban": 30.0,            # phút lập trình CAM cơ bản / mã hàng
    "phut_cam_moi_vung": 1.5,           # phút CAM thêm cho mỗi cửa sổ/hốc
    "phut_lap_rap": 20.0,               # phút lắp kẹp, QC mỗi pallet
    "kep_gia": 35000,                   # giá 1 kẹp giữ board (titan/thép + vít)
    "kep_moi_mm": 120.0,                # cứ bao nhiêu mm chu vi board thì 1 kẹp
    "rui_ro": 0.10,
    "loi_nhuan": 0.30,
    "chiet_khau_lo": [[1, 1.0], [5, 0.92], [10, 0.85], [30, 0.8]],
}

USER_PARAMS = os.path.join(os.path.expanduser("~"), ".jig2d3d", "baogia.json")


def load_params(path: str | None = None) -> dict:
    """Đơn giá mặc định, ghi đè bằng file JSON của công ty nếu có."""
    p = json.loads(json.dumps(DEFAULT_PARAMS))
    path = path or USER_PARAMS
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            user = json.load(f)
        _deep_update(p, user)
    return p


def _deep_update(dst: dict, src: dict) -> None:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_update(dst[k], v)
        else:
            dst[k] = v


def save_default_params(path: str | None = None) -> str:
    path = path or USER_PARAMS
    if not os.path.isfile(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_PARAMS, f, ensure_ascii=False, indent=2)
    return path


# ---------------------------------------------------------------- đọc pick & place
@dataclass
class Comp:
    ref: str
    x: float
    y: float
    bottom: bool = False
    tht: bool = False
    footprint: str = ""
    size: tuple[float, float] | None = None   # (dài, rộng) mm nếu đoán được từ footprint
    rot: float = 0.0


_ALIASES = {
    "ref": ("designator", "refdes", "ref", "reference", "part", "name", "comp", "component"),
    "x": ("centerx", "midx", "posx", "x", "xmm", "x(mm)", "locationx", "refx"),
    "y": ("centery", "midy", "posy", "y", "ymm", "y(mm)", "locationy", "refy"),
    "side": ("layer", "side", "tb", "mirror"),
    "rot": ("rotation", "rot", "angle"),
    "fp": ("footprint", "package", "pattern", "pcbfootprint", "value"),
    "type": ("type", "technology", "mount", "mounttype", "tech"),
}
_THT_WORDS = re.compile(r"(^|[^A-Z])(THT|PTH|TH|DIP|SIP|TB\d)([^A-Z]|$)|TO-?220|TO-?247|TO-?92|RADIAL|AXIAL|"
                        r"HDR|HEADER|PINSOCKET|CONN|RELAY|XFMR|TRAFO|TERMINAL|JACK|USB-?A|RJ45|CP_ELEC|"
                        r"CAP-?POL|THROUGH", re.I)
_SMD_PKG = {  # kích thước gần đúng (mm) theo mã kiểu chân phổ biến
    "0201": (0.6, 0.3), "0402": (1.0, 0.5), "0603": (1.6, 0.8), "0805": (2.0, 1.25),
    "1206": (3.2, 1.6), "1210": (3.2, 2.5), "2512": (6.4, 3.2), "SOT23": (3.0, 2.6),
    "SOD123": (3.7, 1.6), "SOIC8": (5.0, 6.0), "SOIC16": (10.0, 6.0), "SSOP": (7.0, 8.0),
    "TSSOP": (6.5, 6.4), "QFN": (5.0, 5.0), "QFP": (12.0, 12.0), "SOT223": (6.5, 7.0),
    "DPAK": (6.6, 10.0), "D2PAK": (10.0, 15.0), "SMA": (5.0, 2.6), "SMB": (5.4, 3.6), "SMC": (7.9, 6.0),
}
_MIL = 0.0254


def _key(s: str) -> str:
    s = re.sub(r"\((mm|mil|inch|in)\)|\[(mm|mil)\]", "", s.strip().lower())
    return re.sub(r"[\s_\-\"'()]", "", s)


def _num(s: str) -> tuple[float, bool]:
    """'12.5mm' → (12.5, False); '500mil' → (12.7, True)."""
    s = s.strip().replace(",", ".")
    m = re.search(r"-?\d+(\.\d+)?", s)
    if not m:
        raise ValueError(s)
    v = float(m.group(0))
    if "mil" in s.lower():
        return v * _MIL, True
    return v, False


def guess_size(fp: str) -> tuple[float, float] | None:
    k = re.sub(r"[\s_\-]", "", fp.upper())
    for name, sz in sorted(_SMD_PKG.items(), key=lambda t: -len(t[0])):
        if name in k:
            return sz
    return None


def read_pnp(path_or_text: str) -> list[Comp]:
    """Đọc file pick & place (CSV/TXT của Altium, KiCad, Eagle, OrCAD…): tự dò dấu phân cách và tên cột."""
    if os.path.isfile(path_or_text):
        raw = open(path_or_text, "rb").read()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
    else:
        text = path_or_text
    lines = [ln for ln in text.splitlines() if ln.strip()]
    hdr_i, cols, delim = -1, {}, ","
    for i, ln in enumerate(lines[:60]):
        for d in (",", ";", "\t", None):
            cells = next(csv.reader([ln], delimiter=d)) if d else ln.split()
            keys = [_key(c) for c in cells]
            found = {}
            for role, names in _ALIASES.items():
                for j, k in enumerate(keys):
                    if k in names and role not in found and j not in found.values():
                        found[role] = j
            if {"x", "y"} <= found.keys() and len(found) >= 3:
                hdr_i, cols, delim = i, found, d
                break
        if hdr_i >= 0:
            break
    if hdr_i < 0:
        raise ValueError("Không tìm thấy dòng tiêu đề có cột X, Y trong file pick & place")
    out: list[Comp] = []
    body = lines[hdr_i + 1:]
    rows = csv.reader(body, delimiter=delim) if delim else (ln.split() for ln in body)
    for cells in rows:
        cells = [c.strip() for c in cells]
        try:
            x, _ = _num(cells[cols["x"]])
            y, _ = _num(cells[cols["y"]])
        except (ValueError, IndexError):
            continue

        def get(role):
            j = cols.get(role)
            return cells[j] if j is not None and j < len(cells) else ""
        side = get("side").lower()
        fp = get("fp")
        typ = get("type").lower()
        tht = ("th" in typ and "smd" not in typ and "smt" not in typ) or bool(_THT_WORDS.search(fp))
        if "smd" in typ or "smt" in typ:
            tht = False
        try:
            rot = float(get("rot").replace(",", ".") or 0)
        except ValueError:
            rot = 0.0
        out.append(Comp(ref=get("ref"), x=x, y=y, footprint=fp, rot=rot,
                        bottom=side.startswith(("b", "bot")) or side in ("yes", "mirror", "1"),
                        tht=tht, size=None if tht else guess_size(fp)))
    return out


# ---------------------------------------------------------------- ước lượng đặc trưng pallet
@dataclass
class QuoteInput:
    pcb_w: float = 100.0                # mm
    pcb_h: float = 80.0
    pcb_day: float = 1.6
    so_board: int = 1                   # số board / pallet
    vat_lieu: str = "Durostone"
    so_luong: int = 1                   # số pallet đặt hàng
    comps: list[Comp] = field(default_factory=list)
    so_tht: int | None = None           # nhập tay khi không có file (ghi đè số đếm từ file)
    so_smd_duoi: int | None = None
    cao_smd_duoi: float | None = None   # mm
    vat_dong_thiec: bool = True         # vát 45° mặt dưới quanh cửa sổ
    co_nap: bool = False                # có nắp đè linh kiện (chi tiết thứ 2)


@dataclass
class Features:
    phoi_w: float
    phoi_h: float
    phoi_day: float
    so_cua_so: int
    dt_cua_so: float                    # mm² (1 board)
    cv_cua_so: float                    # mm chu vi
    so_hoc: int
    dt_hoc: float
    cv_hoc: float
    sau_hoc: float
    so_kep: int
    canh_bao: list[str] = field(default_factory=list)


def _layout(comps: list[Comp], n_tht: int, n_smd: int, w: float, h: float):
    """Trả về danh sách vị trí (x, y, dài, rộng) cho THT và SMD mặt dưới (tọa độ trong board)."""
    tht = [c for c in comps if c.tht]
    smd = [c for c in comps if c.bottom and not c.tht]

    def grid(n):   # không có tọa độ: rải đều trên board (trường hợp xấu – ít gộp)
        if n <= 0:
            return []
        k = math.ceil(math.sqrt(n * w / max(h, 1)))
        r = math.ceil(n / k)
        return [((i % k + 0.5) * w / k, (i // k + 0.5) * h / r) for i in range(n)]
    pt = [(c.x, c.y, c.size, c.rot) for c in tht] if tht else []
    ps = [(c.x, c.y, c.size, c.rot) for c in smd] if smd else []
    if len(pt) != n_tht:
        pt = (pt + [(x, y, None, 0) for x, y in grid(n_tht)])[:n_tht] if n_tht > len(pt) else pt[:n_tht]
    if len(ps) != n_smd:
        ps = (ps + [(x, y, None, 0) for x, y in grid(n_smd)])[:n_smd] if n_smd > len(ps) else ps[:n_smd]
    return pt, ps


def _merge(pts, default, le, gap, w, h):
    """Gộp các vùng chữ nhật gần nhau → (số vùng, diện tích, chu vi), cắt trong board."""
    if not pts:
        return 0, 0.0, 0.0
    rects = []
    for x, y, size, rot in pts:
        a, b = size or default
        if int(round(rot / 90.0)) % 2:
            a, b = b, a
        rects.append(box(x - a / 2 - le, y - b / 2 - le, x + a / 2 + le, y + b / 2 + le))
    u = unary_union([r.buffer(gap / 2, join_style=2) for r in rects]).buffer(-gap / 2, join_style=2)
    u = u.intersection(box(0, 0, w, h))
    geoms = list(getattr(u, "geoms", [u]))
    geoms = [g for g in geoms if g.area > 1e-6]
    return len(geoms), sum(g.area for g in geoms), sum(g.length for g in geoms)


def estimate_features(qi: QuoteInput, p: dict | None = None) -> Features:
    p = p or DEFAULT_PARAMS
    warn = []
    comps = qi.comps
    if comps:   # dời gốc tọa độ về góc board nếu file dùng gốc khác
        x0 = min(c.x for c in comps)
        y0 = min(c.y for c in comps)
        if x0 < 0 or y0 < 0 or max(c.x for c in comps) > qi.pcb_w or max(c.y for c in comps) > qi.pcb_h:
            warn.append("Tọa độ linh kiện vượt ngoài kích thước PCB – kiểm tra lại gốc tọa độ / đơn vị")
    n_tht = qi.so_tht if qi.so_tht is not None else sum(c.tht for c in comps)
    n_smd = qi.so_smd_duoi if qi.so_smd_duoi is not None else sum(c.bottom and not c.tht for c in comps)
    if comps and not any(c.tht for c in comps) and qi.so_tht is None:
        warn.append("File pick & place không có linh kiện THT (thường chỉ xuất SMD) – nhập tay số THT")
    pt, ps = _layout(comps, n_tht, n_smd, qi.pcb_w, qi.pcb_h)
    nw, aw, lw = _merge(pt, p["tht_kich_thuoc"], p["tht_le"], p["gop_cach"], qi.pcb_w, qi.pcb_h)
    nh, ah, lh = _merge(ps, p["smd_kich_thuoc"], p["smd_le"], p["gop_cach"], qi.pcb_w, qi.pcb_h)
    sau = (qi.cao_smd_duoi or p["smd_cao"]) + 0.5
    # phôi
    nb = max(1, qi.so_board)
    cols = math.ceil(math.sqrt(nb))
    rows = math.ceil(nb / cols)
    kb, le = p["khoang_board"], p["le_phoi"]
    pw = cols * qi.pcb_w + (cols - 1) * kb + 2 * le
    ph = rows * qi.pcb_h + (rows - 1) * kb + 2 * le
    need = qi.pcb_day + sau + p["day_de_toi_thieu"] if n_smd else qi.pcb_day + 3.0
    day = next((t for t in sorted(p["do_day_phoi"]) if t >= need), max(p["do_day_phoi"]))
    if day < need:
        warn.append(f"Linh kiện mặt dưới cao, cần phôi dày ≥ {need:.1f} mm")
    if aw > 0.6 * qi.pcb_w * qi.pcb_h:
        warn.append("Cửa sổ chiếm >60 % diện tích board – pallet yếu, cân nhắc gân tăng cứng")
    kep = max(2, math.ceil(2 * (qi.pcb_w + qi.pcb_h) / p["kep_moi_mm"])) * nb
    return Features(pw, ph, day, nw * nb, aw * nb, lw * nb, nh * nb, ah * nb, lh * nb, sau, kep, warn)


# ---------------------------------------------------------------- tính giá
@dataclass
class Line:
    hang_muc: str
    so_luong: float
    don_vi: str
    don_gia: float

    @property
    def thanh_tien(self) -> float:
        return self.so_luong * self.don_gia


@dataclass
class Quote:
    inp: QuoteInput
    feat: Features
    lines: list[Line]
    phut_may: float
    gia_von: float              # / pallet
    don_gia: float              # giá bán / pallet
    tong: float
    gia_dinh: list[str]


def _discount(p, qty):
    f = 1.0
    for n, k in sorted(p["chiet_khau_lo"]):
        if qty >= n:
            f = k
    return f


def quote(qi: QuoteInput, p: dict | None = None) -> Quote:
    p = p or load_params()
    f = estimate_features(qi, p)
    mat = p["vat_lieu"].get(qi.vat_lieu) or next(iter(p["vat_lieu"].values()))
    k = mat["he_so"]
    qty = max(1, qi.so_luong)
    pw, ph = f.phoi_w + 2 * p["bu_cat"], f.phoi_h + 2 * p["bu_cat"]
    kg = pw * ph * f.phoi_day * mat["ty_trong"] / 1e6
    # hốc đặt board (hạ bậc sâu = chiều dày PCB) – mặt trên
    g = p["khe_ho_board"]
    nb = max(1, qi.so_board)
    bw, bh = qi.pcb_w + 2 * g, qi.pcb_h + 2 * g
    v_board = nb * bw * bh * qi.pcb_day
    cv_board = nb * 2 * (bw + bh)
    v_cs = f.dt_cua_so * max(0.0, f.phoi_day - qi.pcb_day)      # cửa sổ xuyên, dưới đáy hốc board
    v_hoc = f.dt_hoc * f.sau_hoc
    v_vien = 2 * (f.phoi_w + f.phoi_h) * 6 * f.phoi_day         # phay viền ngoài dao Ø6
    v_tong = v_board + v_cs + v_hoc + v_vien                     # mm³
    t_tho = v_tong / 1000 / p["mrr_cm3_phut"] * k
    ap, ft = p["ap_mm"], p["f_tinh_mm_phut"]
    t_tinh = (cv_board * math.ceil(qi.pcb_day / ap)
              + f.cv_cua_so * math.ceil(f.phoi_day / ap)
              + f.cv_hoc * math.ceil(f.sau_hoc / ap)
              + 2 * (f.phoi_w + f.phoi_h) * math.ceil(f.phoi_day / ap)) / ft * k
    t_vat = f.cv_cua_so / p["f_vat_mm_phut"] if qi.vat_dong_thiec else 0.0
    so_mat = 2 if (f.so_hoc or qi.vat_dong_thiec) else 1
    t_ga = so_mat * p["phut_gá"]
    t_may = t_tho + t_tinh + t_vat + t_ga
    t_cam = (p["phut_cam_co_ban"] + p["phut_cam_moi_vung"] * (f.so_cua_so + f.so_hoc)) / qty
    nap = 1.6 if qi.co_nap else 1.0                              # nắp đè ≈ thêm 60 % gia công + phôi
    gm, gc = p["gio_may"] / 60, p["gio_cong"] / 60
    lines = [
        Line(f"Phôi {qi.vat_lieu} {pw:.0f}×{ph:.0f}×{f.phoi_day:g} mm", round(kg * nap, 3), "kg", mat["gia_kg"]),
        Line("Phay thô (hốc board, cửa sổ, hốc SMD, viền)", round(t_tho * nap, 1), "phút", gm),
        Line("Phay tinh biên dạng", round(t_tinh * nap, 1), "phút", gm),
        Line("Vát dòng thiếc mặt dưới (dao V)", round(t_vat, 1), "phút", gm),
        Line(f"Gá phôi ({so_mat} mặt)", round(t_ga * nap, 1), "phút", gm),
        Line(f"Lập trình CAM (chia cho {qty} pallet)", round(t_cam * nap, 1), "phút", gm),
        Line("Kẹp giữ board", f.so_kep, "cái", p["kep_gia"]),
        Line("Lắp ráp, QC, đóng gói", p["phut_lap_rap"] * nap, "phút", gc),
    ]
    lines = [ln for ln in lines if ln.so_luong > 0]
    von = sum(ln.thanh_tien for ln in lines)
    ban = von * (1 + p["rui_ro"]) * (1 + p["loi_nhuan"]) * _discount(p, qty)
    ban = math.ceil(ban / 1000) * 1000
    gd = [f"{f.so_cua_so} cửa sổ hở chân THT (tổng {f.dt_cua_so / 100:.1f} cm²)",
          f"{f.so_hoc} hốc tránh SMD mặt dưới sâu {f.sau_hoc:.1f} mm",
          f"{nb} board/pallet, phôi dày {f.phoi_day:g} mm, {f.so_kep} kẹp",
          "Có nắp đè" if qi.co_nap else "Không có nắp đè",
          f"Rủi ro +{p['rui_ro'] * 100:.0f} %, lợi nhuận +{p['loi_nhuan'] * 100:.0f} %, "
          f"hệ số lô ×{_discount(p, qty):g}"]
    return Quote(qi, f, lines, t_may * nap, von, ban, ban * qty, gd + f.canh_bao)


def export_csv(q: Quote, path: str) -> None:
    """Xuất bảng báo giá ra CSV (mở bằng Excel)."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Hạng mục", "Số lượng", "Đơn vị", "Đơn giá", "Thành tiền"])
    for ln in q.lines:
        w.writerow([ln.hang_muc, ln.so_luong, ln.don_vi, round(ln.don_gia), round(ln.thanh_tien)])
    w.writerow([])
    w.writerow(["Giá vốn / pallet", "", "", "", round(q.gia_von)])
    w.writerow(["Đơn giá bán / pallet", "", "", "", round(q.don_gia)])
    w.writerow([f"Tổng {q.inp.so_luong} pallet", "", "", "", round(q.tong)])
    w.writerow([])
    w.writerow(["Giả định"])
    for s in q.gia_dinh:
        w.writerow([s])
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(buf.getvalue())
