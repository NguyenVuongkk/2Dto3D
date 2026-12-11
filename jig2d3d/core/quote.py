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

from ..i18n import tr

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
    "phut_ga": 20.0,                    # phút gá phôi mỗi mặt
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
        # tương thích ngược file baogia.json cũ từng ghi 'phut_gá' có dấu
        if "phut_gá" in user and "phut_ga" not in user:
            user["phut_ga"] = user.pop("phut_gá")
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
_INCH = 25.4


def _key(s: str) -> str:
    s = re.sub(r"\((mm|mil|inch|in)\)|\[(mm|mil|inch|in)\]", "", s.strip().lower())
    return re.sub(r"[\s_\-\"'()]", "", s)


def _header_unit(text: str) -> str | None:
    low = text.lower()
    if re.search(r"\bmils?\b|\(mil\)|\[mil\]", low):
        return "mil"
    if re.search(r"\binch(?:es)?\b|\(in\)|\[in\]", low):
        return "inch"
    if re.search(r"\bmm\b|\(mm\)|\[mm\]", low):
        return "mm"
    return None


def _num(s: str, default_unit: str = "mm") -> tuple[float, bool]:
    """'12.5mm' → (12.5, False); '500mil' → (12.7, True); '1.5in' → (38.1, True)."""
    s = s.strip().replace(",", ".")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        raise ValueError(s)
    v = float(m.group(0))
    low = s.lower()
    if "mil" in low:
        return v * _MIL, True
    if re.search(r"(?:inch|in)\b", low):
        return v * _INCH, True
    if "mm" in low:
        return v, False
    if default_unit == "mil":
        return v * _MIL, True
    if default_unit == "inch":
        return v * _INCH, True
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
    hdr_i, cols, delim, hdr_cells = -1, {}, ",", []
    file_unit = "mm"
    for i, ln in enumerate(lines[:60]):
        if hdr_i < 0:
            u = _header_unit(ln)
            if u and ("unit" in ln.lower() or "đơn vị" in ln.lower()):
                file_unit = u
        for d in (",", ";", "\t", None):
            cells = next(csv.reader([ln], delimiter=d)) if d else ln.split()
            keys = [_key(c) for c in cells]
            found = {}
            for role, names in _ALIASES.items():
                for j, k in enumerate(keys):
                    if k in names and role not in found and j not in found.values():
                        found[role] = j
            if {"x", "y"} <= found.keys() and len(found) >= 3:
                hdr_i, cols, delim, hdr_cells = i, found, d, cells
                break
        if hdr_i >= 0:
            break
    if hdr_i < 0:
        raise ValueError("Không tìm thấy dòng tiêu đề có cột X, Y trong file pick & place")
    unit_x = _header_unit(hdr_cells[cols["x"]]) or file_unit
    unit_y = _header_unit(hdr_cells[cols["y"]]) or file_unit
    out: list[Comp] = []
    body = lines[hdr_i + 1:]
    rows = csv.reader(body, delimiter=delim) if delim else (ln.split() for ln in body)
    for cells in rows:
        cells = [c.strip() for c in cells]
        try:
            x, _ = _num(cells[cols["x"]], unit_x)
            y, _ = _num(cells[cols["y"]], unit_y)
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
    if comps:   # dời gốc tọa độ về trong board nếu file dùng gốc khác (vd gốc ở tâm hoặc lệch góc)
        x0, x1 = min(c.x for c in comps), max(c.x for c in comps)
        y0, y1 = min(c.y for c in comps), max(c.y for c in comps)
        if x0 < 0 or y0 < 0 or x1 > qi.pcb_w or y1 > qi.pcb_h:
            span_x, span_y = x1 - x0, y1 - y0
            if span_x <= qi.pcb_w + 1e-6 and span_y <= qi.pcb_h + 1e-6:
                dx = (qi.pcb_w - span_x) / 2.0 - x0
                dy = (qi.pcb_h - span_y) / 2.0 - y0
                comps = [Comp(c.ref, c.x + dx, c.y + dy, c.bottom, c.tht, c.footprint, c.size, c.rot)
                         for c in comps]
                warn.append("Đã tự dời gốc tọa độ linh kiện về trong kích thước PCB.")
            else:
                comps = [Comp(c.ref, c.x - x0, c.y - y0, c.bottom, c.tht, c.footprint, c.size, c.rot)
                         for c in comps]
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
    t_ga = so_mat * p.get("phut_ga", p.get("phut_gá", 20.0))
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


def quote_from_model(model, *, solid_vol: float | None = None, vat_lieu: str = "Durostone",
                     so_luong: int = 1, so_kep: int = 0, co_nap: bool = False,
                     p: dict | None = None) -> Quote:
    """Báo giá CNC chính xác trực tiếp từ JigModel đã phân tích (dùng thể tích & chu vi gia công thật)."""
    from shapely.geometry import LineString
    from .model import _polys
    from .solid import build_solid, mesh_volume

    if model.plate is None or not model.thickness:
        raise ValueError("Chưa có biên dạng phôi (layer 'PHOI <dày>').")
    p = p or load_params()
    mat = p["vat_lieu"].get(vat_lieu) or next(iter(p["vat_lieu"].values()))
    k = mat["he_so"]
    qty = max(1, int(so_luong))
    x0, y0, x1, y1 = model.plate.bounds
    pw0, ph0, T = float(x1 - x0), float(y1 - y0), float(model.thickness)
    pw, ph = pw0 + 2 * p["bu_cat"], ph0 + 2 * p["bu_cat"]
    kg = pw * ph * T * mat["ty_trong"] / 1e6

    if solid_vol is None:
        v, t, _ = build_solid(model)
        solid_vol = mesh_volume(v, t)
    plate_vol = float(model.plate.area) * T
    v_removed = max(0.0, plate_vol - float(solid_vol))
    v_vien = float(model.plate.exterior.length) * 6.0 * T
    v_tong = v_removed + v_vien

    ap, ft = p["ap_mm"], p["f_tinh_mm_phut"]
    perim_passes = float(model.plate.exterior.length) * math.ceil(T / ap)
    n_regions = 0
    has_back = False
    thr_area = thr_perim = 0.0
    n_thr = 0
    for n in model.layers_of("THR"):
        reg = model.regions.get(n)
        if reg is not None and not reg.is_empty:
            ps = _polys(reg.intersection(model.plate))
            n_thr += len(ps)
            n_regions += len(ps)
            thr_area += sum(g.area for g in ps)
            thr_perim += sum(g.length for g in ps)
            perim_passes += reg.length * math.ceil(T / ap)
    hoc_area = hoc_perim = max_d = 0.0
    n_hoc = 0
    for side in ("F", "B"):
        for n in model.layers_of(side):
            reg = model.regions.get(n)
            d = model.rule(n).depth or 0.0
            if reg is None or reg.is_empty or d <= 0:
                continue
            if side == "B":
                has_back = True
            ps = _polys(reg.intersection(model.plate))
            n_hoc += len(ps)
            n_regions += len(ps)
            hoc_area += sum(g.area for g in ps)
            hoc_perim += sum(g.length for g in ps)
            max_d = max(max_d, d)
            perim_passes += reg.length * math.ceil(d / ap)

    vat_len = 0.0
    for n in model.layers_of("VTOOL"):
        if model.rule(n).side == "B":
            has_back = True
        for pts, _ in model.tool_paths.get(n, []):
            if len(pts) > 1:
                vat_len += float(LineString(pts).length)
    for n in model.layers_of("VAT"):
        if model.rule(n).side == "B":
            has_back = True
        for pts in model.open_paths.get(n, []):
            if len(pts) > 1:
                vat_len += float(LineString(pts).length)

    t_tho = v_tong / 1000.0 / p["mrr_cm3_phut"] * k
    t_tinh = perim_passes / ft * k
    t_vat = vat_len / p["f_vat_mm_phut"] if vat_len > 0 else 0.0
    so_mat = 2 if has_back else 1
    t_ga = so_mat * p.get("phut_ga", p.get("phut_gá", 20.0))
    t_may = t_tho + t_tinh + t_vat + t_ga
    t_cam = (p["phut_cam_co_ban"] + p["phut_cam_moi_vung"] * max(1, n_regions)) / qty
    nap = 1.6 if co_nap else 1.0
    gm, gc = p["gio_may"] / 60, p["gio_cong"] / 60

    lines = [
        Line(f"Phôi {vat_lieu} {pw:.0f}×{ph:.0f}×{T:g} mm", round(kg * nap, 3), "kg", mat["gia_kg"]),
        Line("Phay thô (hốc board, cửa sổ, hốc SMD, viền)", round(t_tho * nap, 1), "phút", gm),
        Line("Phay tinh biên dạng", round(t_tinh * nap, 1), "phút", gm),
        Line("Vát cạnh / dao V", round(t_vat, 1), "phút", gm),
        Line(f"Gá phôi ({so_mat} mặt)", round(t_ga * nap, 1), "phút", gm),
        Line(f"Lập trình CAM (chia cho {qty} pallet)", round(t_cam * nap, 1), "phút", gm),
        Line("Kẹp giữ board", int(so_kep), "cái", p["kep_gia"]),
        Line("Lắp ráp, QC, đóng gói", p["phut_lap_rap"] * nap, "phút", gc),
    ]
    lines = [ln for ln in lines if ln.so_luong > 0]
    von = sum(ln.thanh_tien for ln in lines)
    ban = von * (1 + p["rui_ro"]) * (1 + p["loi_nhuan"]) * _discount(p, qty)
    ban = math.ceil(ban / 1000) * 1000
    feat = Features(pw0, ph0, T, n_thr, thr_area, thr_perim, n_hoc, hoc_area, hoc_perim, max_d, int(so_kep))
    qi = QuoteInput(pcb_w=pw0, pcb_h=ph0, pcb_day=T, so_board=1, vat_lieu=vat_lieu, so_luong=qty,
                    vat_dong_thiec=vat_len > 0, co_nap=co_nap)
    gd = [
        f"Tính trực tiếp từ DXF: phôi {pw0:g}×{ph0:g}×{T:g} mm, thể tích phay bỏ {v_removed / 1000:.1f} cm³",
        f"{n_thr} lỗ thủng THR, {n_hoc} vùng phay F/B, dài vát {vat_len:.0f} mm, gá {so_mat} mặt",
        f"Rủi ro +{p['rui_ro'] * 100:.0f} %, lợi nhuận +{p['loi_nhuan'] * 100:.0f} %, "
        f"hệ số lô ×{_discount(p, qty):g}",
    ]
    return Quote(qi, feat, lines, t_may * nap, von, ban, ban * qty, gd)


def export_csv(q: Quote, path: str) -> None:
    """Xuất bảng báo giá ra CSV (mở bằng Excel), theo đúng ngôn ngữ đang chọn."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([tr(h) for h in ("Hạng mục", "Số lượng", "Đơn vị", "Đơn giá", "Thành tiền")])
    for ln in q.lines:
        w.writerow([tr(ln.hang_muc), ln.so_luong, tr(ln.don_vi), round(ln.don_gia), round(ln.thanh_tien)])
    w.writerow([])
    w.writerow([tr("Giá vốn / pallet"), "", "", "", round(q.gia_von)])
    w.writerow([tr("Đơn giá bán / pallet"), "", "", "", round(q.don_gia)])
    w.writerow([tr("Tổng {n} pallet", n=q.inp.so_luong), "", "", "", round(q.tong)])
    w.writerow([])
    w.writerow([tr("Giả định")])
    for s in q.gia_dinh:
        w.writerow([tr(s)])
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(buf.getvalue())
