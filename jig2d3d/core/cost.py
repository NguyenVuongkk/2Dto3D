"""Chi phí 1 bộ jig: vật liệu (theo kg phôi thô) + gia công (thời gian × đơn giá giờ máy) + linh kiện mua.

Quy tắc (người dùng chốt ngày 2026-12-17):
  * Linh kiện gia công (có viền phôi 2D): phôi thô = hình chữ nhật nhỏ nhất bao viền phôi (dài ≥ rộng)
    + lượng dư theo vật liệu (mỗi chiều dài / rộng cộng thêm X mm, chiều dày giữ nguyên).
    Khối lượng = dài × rộng × dày × khối lượng riêng; tiền vật liệu = kg × đơn giá (đ/kg).
    Tiền gia công = thời gian 1 cái (file JSON của phần mềm gia công, hoặc người dùng nhập tay) × đơn giá giờ máy.
  * Linh kiện tiêu chuẩn (block 'lktc_') và linh kiện nhập từ STEP: chỉ có giá mua 1 cái, lấy ở KHO GIÁ
    (theo mã block đã bỏ đuôi chiều cao). Chưa có giá thì người dùng nhập tay -> tự thêm vào kho; không nhập
    thì bỏ qua (không tính tiền, có ghi chú).
  * Chỉ tính giá 1 bộ (không nhân số bộ cần sản xuất), chỉ linh kiện đang hiện (cột tích trên bảng).
  * Tiền lưu bằng VNĐ. Giao diện tiếng Trung đổi sang Nhân dân tệ theo tỷ giá BÁN CNY của Vietcombank.

File:
  ~/.jig2d3d/chi_phi.json   – đơn giá giờ máy, đơn giá + lượng dư từng vật liệu, tỷ giá lần lấy gần nhất
  ~/.jig2d3d/kho_gia.json   – kho giá linh kiện mua (nhập tay / import Excel, CSV)
  <bản vẽ>[_<bộ>].chiphi.json – thời gian gia công đã nhập cho bản vẽ đó (file JSON + nhập tay)
"""
from __future__ import annotations

import csv
import dataclasses
import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime

from ..i18n import get_lang, tr
from . import safe_file
from .bom import drop_height, is_standard, part_code_of, shape_key
from .materials import density_of, material_label

LOG = logging.getLogger("jig2d3d")

VCB_URL = "https://portal.vietcombank.com.vn/Usercontrols/TVPortal.TyGia/pXML.aspx"


# --------------------------------------------------------------------------- cấu hình giá
@dataclass
class MatCost:
    price_kg: float = 0.0       # đ/kg
    add_len: float = 0.0        # mm cộng vào chiều dài phôi
    add_wid: float = 0.0        # mm cộng vào chiều rộng phôi


def default_allowance(name: str) -> float:
    """Lượng dư mặc định theo tên vật liệu: nhôm / durostone +10 mm, FR4 / bakelite +20 mm, còn lại 0."""
    n = name.strip().casefold()
    if n.startswith(("nhôm", "nhom", "durostone")):
        return 10.0
    if n.startswith(("fr4", "fr-4", "bakelite")):
        return 20.0
    return 0.0


@dataclass
class CostConfig:
    hour_rate: float = 0.0                                   # đ/giờ máy
    materials: dict[str, MatCost] = field(default_factory=dict)   # khoá: tên vật liệu (casefold)
    rate_cny: float = 0.0                                    # 1 ¥ = ? đ (tỷ giá bán VCB lần lấy gần nhất)
    rate_time: str = ""                                      # thời điểm VCB công bố tỷ giá đó

    def mat(self, name: str) -> MatCost:
        """Giá + lượng dư của vật liệu; chưa cài thì giá 0 và lượng dư theo quy tắc mặc định."""
        got = self.materials.get(name.strip().casefold())
        if got is not None:
            return got
        a = default_allowance(name)
        return MatCost(0.0, a, a)

    def to_dict(self) -> dict:
        return {"phien_ban": 1, "gia_gio_may": self.hour_rate,
                "vat_lieu": {k: {"gia_kg": m.price_kg, "du_dai": m.add_len, "du_rong": m.add_wid}
                             for k, m in self.materials.items()},
                "ty_gia_cny": self.rate_cny, "ty_gia_luc": self.rate_time}

    @classmethod
    def from_dict(cls, d: dict) -> "CostConfig":
        mats = {}
        for k, v in (d.get("vat_lieu") or {}).items():
            mats[str(k).strip().casefold()] = MatCost(float(v.get("gia_kg", 0) or 0), float(v.get("du_dai", 0) or 0),
                                                      float(v.get("du_rong", 0) or 0))
        return cls(float(d.get("gia_gio_may", 0) or 0), mats, float(d.get("ty_gia_cny", 0) or 0),
                   str(d.get("ty_gia_luc", "")))


_dir_override: str | None = None


def config_dir() -> str:
    return _dir_override or os.path.join(os.path.expanduser("~"), ".jig2d3d")


def set_config_dir(path: str | None):
    """Đổi thư mục lưu (kiểm thử: không chạm ~/.jig2d3d thật)."""
    global _dir_override
    _dir_override = str(path) if path else None


def _read_json(path: str):
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        safe_file.read_ok(path)
        return data
    except Exception as e:
        LOG.warning("Không đọc được %s: %s", path, e)
        safe_file.read_failed(path, e)
        return None


def _write_json(path: str, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    safe_file.write_json(path, data, indent=2)


def load_config() -> CostConfig:
    d = _read_json(os.path.join(config_dir(), "chi_phi.json"))
    try:
        return CostConfig.from_dict(d) if isinstance(d, dict) else CostConfig()
    except (TypeError, ValueError, AttributeError) as e:
        LOG.warning("File chi_phi.json hỏng (%s), dùng giá trị trống", e)
        safe_file.keep_broken(os.path.join(config_dir(), "chi_phi.json"))
        return CostConfig()


def save_config(cfg: CostConfig):
    _write_json(os.path.join(config_dir(), "chi_phi.json"), cfg.to_dict())


# --------------------------------------------------------------------------- kho giá linh kiện mua
def price_key(name: str) -> str:
    """Khoá kho giá: bỏ tiền tố 'lktc_', bỏ đuôi chiều cao (_Z.., _H.., vị trí lắp), không phân biệt hoa thường."""
    from .assembly import parse_block_name
    bn = parse_block_name(name.strip())
    code = (bn.code if bn is not None else "") or name.strip()
    if is_standard(code):
        code = code[len("lktc_"):]
    return drop_height(code).strip().casefold()


def part_price_key(p) -> str:
    return drop_height(part_code_of(p)).strip().casefold()


@dataclass
class PriceItem:
    name: str            # tên hiển thị (như người dùng gõ / tên block bỏ đuôi)
    price: float         # đ/cái
    note: str = ""


class PriceBook:
    def __init__(self, items: dict[str, PriceItem] | None = None):
        self.items: dict[str, PriceItem] = items or {}

    @staticmethod
    def path() -> str:
        return os.path.join(config_dir(), "kho_gia.json")

    @classmethod
    def load(cls) -> "PriceBook":
        d = _read_json(cls.path())
        items = {}
        for row in (d or {}).get("linh_kien", []) if isinstance(d, dict) else []:
            try:
                it = PriceItem(str(row["ten"]).strip(), float(row["gia"]), str(row.get("ghi_chu", "")))
            except (KeyError, TypeError, ValueError):
                continue
            if it.name:
                items[price_key(it.name)] = it
        return cls(items)

    def save(self):
        rows = [{"ten": it.name, "gia": it.price, "ghi_chu": it.note}
                for it in sorted(self.items.values(), key=lambda i: i.name.casefold())]
        _write_json(self.path(), {"phien_ban": 1, "linh_kien": rows})

    def get(self, key: str) -> PriceItem | None:
        return self.items.get(key)

    def set(self, name: str, price: float, note: str = "", key: str | None = None):
        self.items[key or price_key(name)] = PriceItem(name.strip(), float(price), note)

    def import_file(self, path: str) -> tuple[int, list[str]]:
        """Nạp thêm từ Excel (.xlsx) / CSV: cột 1 tên block, cột 2 giá (đ/cái), cột 3 ghi chú (tuỳ chọn).
        Dòng tiêu đề hoặc dòng giá không phải số thì bỏ qua. Trùng tên thì giá trong file thắng.
        Trả về (số dòng đã nạp, các dòng bị bỏ qua)."""
        rows = _read_table(path)
        added, skipped = 0, []
        for i, row in enumerate(rows, 1):
            cells = [("" if c is None else str(c)).strip() for c in row]
            if not cells or not any(cells):
                continue
            name = cells[0]
            price = parse_money(cells[1]) if len(cells) > 1 else None
            if not name or price is None or price < 0:
                if i > 1:                     # dòng 1 thường là tiêu đề
                    skipped.append(tr("Dòng {r}: {t}", r=i, t=" | ".join(cells[:3])))
                continue
            self.set(name, price, cells[2] if len(cells) > 2 else "")
            added += 1
        return added, skipped


def _read_table(path: str) -> list[list]:
    ext = os.path.splitext(path)[1].casefold()
    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError as e:
            raise ValueError(tr("Thiếu thư viện openpyxl để đọc Excel – chạy lại run_windows.bat để cài.")) from e
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            return [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
        finally:
            wb.close()
    if ext in (".csv", ".txt"):
        raw = open(path, "rb").read()
        for enc in ("utf-8-sig", "cp1258", "gbk", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        head = "\n".join(text.splitlines()[:20])
        delim = max(";\t,", key=head.count)          # Excel tiếng Việt hay lưu CSV bằng dấu ';'
        return [r for r in csv.reader(text.splitlines(), delimiter=delim)]
    raise ValueError(tr("Chỉ nhận file Excel (.xlsx) hoặc CSV."))


def parse_money(text) -> float | None:
    """'12.500' / '12,500' / '12500đ' / '1.234,5' -> số; không đọc được -> None."""
    if isinstance(text, (int, float)):
        return float(text)
    s = re.sub(r"[^\d.,\-]", "", str(text))
    if not s or not re.search(r"\d", s):
        return None
    if "," in s and "." in s:                        # dấu sau cùng là dấu thập phân
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif s.count(".") > 1 or s.count(",") > 1:       # 1.234.567 -> nghìn
        s = s.replace(".", "").replace(",", "")
    elif re.fullmatch(r"-?\d{1,3}[.,]\d{3}", s):    # 12.500 -> 12500 (tiền VNĐ không có lẻ 3 số)
        s = s.replace(".", "").replace(",", "")
    else:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


# --------------------------------------------------------------------------- thời gian gia công
def load_times(path: str) -> dict[str, float]:
    """Đọc file JSON thời gian của phần mềm gia công -> {mã linh kiện (casefold): giây / 1 cái}.

    Nhận định dạng 'giacong-thoigian' (khoá 'linh_kien' là dict mã -> {...}) và vài biến thể: danh sách
    [{'ma'|'ten'|'code': ..., ...}] hoặc dict ở cấp ngoài cùng. Thời gian lấy theo thứ tự: thoi_gian_1_cai_s,
    thoi_gian_1_cai_phut × 60, thoi_gian_s, tổng chuong_trinh[].thoi_gian_s."""
    try:
        with open(path, encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        raise ValueError(tr("Không đọc được file thời gian: {e}", e=str(e))) from e
    parts = data.get("linh_kien", data) if isinstance(data, dict) else data
    entries: list[tuple[str, object]] = []
    if isinstance(parts, dict):
        entries = [(str(k), v) for k, v in parts.items()]
    elif isinstance(parts, list):
        for v in parts:
            if isinstance(v, dict):
                code = v.get("ma") or v.get("ma_linh_kien") or v.get("code") or v.get("ten") or v.get("name")
                if code:
                    entries.append((str(code), v))
    out: dict[str, float] = {}
    for code, v in entries:
        sec = _seconds(v)
        if sec is not None and code.strip():
            key = drop_height(code.strip()).casefold()
            out[key] = out.get(key, 0.0) + sec       # trùng mã (nhiều nguyên công ghi tách) -> cộng
    if not out:
        raise ValueError(tr("File không có thời gian gia công của linh kiện nào (cần khoá 'linh_kien')."))
    return out


def _num(v) -> float | None:
    try:
        return None if v is None or isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        return None


def _seconds(v) -> float | None:
    if not isinstance(v, dict):
        return _num(v)
    for k, mul in (("thoi_gian_1_cai_s", 1), ("thoi_gian_1_cai_phut", 60), ("thoi_gian_s", 1),
                   ("thoi_gian_phut", 60)):
        n = _num(v.get(k))
        if n is not None:
            return n * mul
    progs = v.get("chuong_trinh")
    if isinstance(progs, list):
        vals = [_num(p.get("thoi_gian_s")) for p in progs if isinstance(p, dict)]
        vals = [x for x in vals if x is not None]
        if vals:
            return sum(vals)
    return None


@dataclass
class DrawingTimes:
    """Thời gian gia công của 1 bản vẽ lắp ghép (lưu cạnh DXF)."""
    from_file: dict[str, float] = field(default_factory=dict)    # mã -> giây (file JSON)
    file: str = ""                                               # đường dẫn file JSON đã nhập
    loaded_at: str = ""
    manual: dict[str, float] = field(default_factory=dict)      # mã -> giây (nhập tay, thắng file)

    def seconds(self, key: str) -> tuple[float | None, str]:
        if key in self.manual:
            return self.manual[key], "tay"
        if key in self.from_file:
            return self.from_file[key], "file"
        return None, ""


def times_path(asm) -> str:
    stem = os.path.splitext(asm.source)[0] + (f"_{asm.tag}" if getattr(asm, "tag", "") else "")
    return stem + ".chiphi.json"


def load_drawing_times(asm) -> DrawingTimes:
    d = _read_json(times_path(asm)) if asm.source else None
    if not isinstance(d, dict) and getattr(asm, "members", ()) and not os.path.exists(times_path(asm)):
        out = DrawingTimes()                 # bộ chồng chưa nhập riêng: gộp thời gian đã nhập của các bộ gốc
        for tag in reversed(asm.members):
            t = load_drawing_times(dataclasses.replace(asm, tag=tag, members=()))
            out.from_file.update(t.from_file)
            out.manual.update(t.manual)
            out.file, out.loaded_at = t.file or out.file, t.loaded_at or out.loaded_at
        return out
    if not isinstance(d, dict):
        return DrawingTimes()
    try:
        return DrawingTimes({str(k): float(v) for k, v in (d.get("thoi_gian_file") or {}).items()},
                            str(d.get("file", "")), str(d.get("nhap_luc", "")),
                            {str(k): float(v) for k, v in (d.get("thoi_gian_tay") or {}).items()})
    except (TypeError, ValueError, AttributeError):
        safe_file.keep_broken(times_path(asm))
        return DrawingTimes()


def save_drawing_times(asm, t: DrawingTimes):
    if not asm.source:
        return
    _write_json(times_path(asm), {"phien_ban": 1, "file": t.file, "nhap_luc": t.loaded_at,
                                  "thoi_gian_file": t.from_file, "thoi_gian_tay": t.manual})


def import_times(asm, path: str) -> tuple[DrawingTimes, list[str], list[str]]:
    """Nhập file JSON thời gian cho bộ lắp ghép, lưu lại. Trả về (dữ liệu, mã khớp, mã linh kiện gia công
    chưa có trong file). Nhập tay cũ vẫn giữ."""
    found = load_times(path)
    t = load_drawing_times(asm)
    t.from_file, t.file, t.loaded_at = found, os.path.abspath(path), datetime.now().strftime("%Y-%m-%d %H:%M")
    save_drawing_times(asm, t)
    keys = sorted({part_price_key(p) for p in asm.parts if p.shown and is_machined(p)})
    return t, [k for k in keys if k in found], [k for k in keys if k not in found]


# --------------------------------------------------------------------------- tính tiền
def is_machined(p) -> bool:
    """Linh kiện tự gia công: có mô hình 2D và không phải linh kiện tiêu chuẩn."""
    return getattr(p, "model", None) is not None and not is_standard(p.block)


def blank_size(p) -> tuple[float, float]:
    """(dài, rộng) của hình chữ nhật nhỏ nhất bao viền phôi, dài ≥ rộng (đúng cả khi block bị xoay)."""
    rect = p.plate.minimum_rotated_rectangle
    xs, ys = rect.exterior.coords.xy
    sides = [((xs[i + 1] - xs[i]) ** 2 + (ys[i + 1] - ys[i]) ** 2) ** 0.5 for i in range(min(2, len(xs) - 1))]
    if len(sides) < 2:
        minx, miny, maxx, maxy = p.plate.bounds
        sides = [maxx - minx, maxy - miny]
    return max(sides), min(sides)


@dataclass
class CostRow:
    key: str
    name: str                  # tên hiển thị (mã block bỏ đuôi / tên thay thế)
    kind: str                  # "gia_cong" | "mua"
    qty: int
    material: str = ""
    blank: tuple = ()          # (dài, rộng, dày) phôi thô đã cộng lượng dư, mm
    kg: float = 0.0            # 1 cái
    mat_cost: float = 0.0      # đ / 1 cái
    seconds: float | None = None
    time_src: str = ""         # "file" | "tay" | ""
    mach_cost: float = 0.0     # đ / 1 cái
    buy_cost: float | None = None   # đ / 1 cái (linh kiện mua), None = chưa có giá -> bỏ qua
    notes: list[str] = field(default_factory=list)

    @property
    def unit(self) -> float:
        return self.mat_cost + self.mach_cost + (self.buy_cost or 0.0)

    @property
    def total(self) -> float:
        return self.unit * self.qty


@dataclass
class CostReport:
    rows: list[CostRow]
    hour_rate: float

    @property
    def material(self) -> float:
        return sum(r.mat_cost * r.qty for r in self.rows)

    @property
    def machining(self) -> float:
        return sum(r.mach_cost * r.qty for r in self.rows)

    @property
    def bought(self) -> float:
        return sum((r.buy_cost or 0.0) * r.qty for r in self.rows)

    @property
    def total(self) -> float:
        return self.material + self.machining + self.bought

    @property
    def problems(self) -> list[CostRow]:
        return [r for r in self.rows if r.notes]


def compute(asm, cfg: CostConfig, book: PriceBook, times: DrawingTimes) -> CostReport:
    """Chi phí 1 bộ, gộp linh kiện giống nhau (cùng shape_key như bảng BOM) thành 1 dòng."""
    groups: dict[tuple, list] = {}
    for p in asm.parts:
        if p.shown:
            groups.setdefault(shape_key(p), []).append(p)
    rows: list[CostRow] = []
    for parts in groups.values():
        p = parts[0]
        key = part_price_key(p)
        name = drop_height(part_code_of(p))
        if is_machined(p):
            r = CostRow(key, name, "gia_cong", len(parts), p.material)
            mc = cfg.mat(p.material)
            ln, wd = blank_size(p)
            L, W, T = ln + mc.add_len, wd + mc.add_wid, float(p.T)
            r.blank = (L, W, T)
            r.kg = L * W * T * density_of(p.material) / 1e6
            r.mat_cost = r.kg * mc.price_kg
            if mc.price_kg <= 0:
                r.notes.append(tr("Vật liệu '{m}' chưa có đơn giá (Cài đặt → Vật liệu).", m=material_label(p.material)))
            r.seconds, r.time_src = times.seconds(key)
            if r.seconds is None:
                r.notes.append(tr("Chưa có thời gian gia công."))
            else:
                r.mach_cost = r.seconds / 3600.0 * cfg.hour_rate
        else:
            r = CostRow(key, name, "mua", len(parts))
            item = book.get(key)
            if item is None:
                r.notes.append(tr("Chưa có giá trong kho – bỏ qua."))
            else:
                r.buy_cost = item.price
        rows.append(r)
    rows.sort(key=lambda r: (r.kind != "gia_cong", _natural(r.name)))
    return CostReport(rows, cfg.hour_rate)


def _natural(s: str):
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", s)]


# --------------------------------------------------------------------------- tiền tệ
def fetch_vcb_rate(timeout: float = 8.0) -> tuple[float, str]:
    """Tỷ giá BÁN CNY của Vietcombank: (đ / 1 ¥, thời điểm công bố). Lỗi mạng -> OSError / ValueError."""
    import urllib.request
    req = urllib.request.Request(VCB_URL, headers={"User-Agent": "jig2d3d"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        text = resp.read().decode("utf-8", "replace")
    return parse_vcb(text)


def parse_vcb(text: str) -> tuple[float, str]:
    m = re.search(r'<Exrate[^>]*CurrencyCode="CNY"[^>]*>', text)
    if not m:
        raise ValueError(tr("Bảng tỷ giá Vietcombank không có CNY."))
    sell = re.search(r'Sell="([^"]+)"', m.group(0))
    rate = parse_money(sell.group(1)) if sell else None
    if not rate or rate <= 0:
        raise ValueError(tr("Bảng tỷ giá Vietcombank không có CNY."))
    when = re.search(r"<DateTime>([^<]*)</DateTime>", text)
    return rate, (when.group(1).strip() if when else "")


def refresh_rate(cfg: CostConfig) -> str:
    """Lấy tỷ giá mới, lưu vào cấu hình. Trả về thông báo lỗi (rỗng = được); lỗi thì giữ tỷ giá cũ."""
    try:
        cfg.rate_cny, cfg.rate_time = fetch_vcb_rate()
    except Exception as e:
        LOG.warning("Không lấy được tỷ giá Vietcombank: %s", e)
        return str(e) or type(e).__name__
    try:
        fresh = load_config()                      # chỉ ghi tỷ giá, không đè thay đổi khác
        fresh.rate_cny, fresh.rate_time = cfg.rate_cny, cfg.rate_time
        save_config(fresh)
    except OSError:
        pass
    return ""


def use_cny() -> bool:
    return get_lang() == "zh"


def money(vnd: float | None, rate_cny: float = 0.0, cny: bool | None = None) -> str:
    """Định dạng tiền theo ngôn ngữ: VNĐ '1.234.567 đ'; tiếng Trung '¥1,234.56' (chưa có tỷ giá -> VNĐ)."""
    if vnd is None:
        return "—"
    if (use_cny() if cny is None else cny) and rate_cny > 0:
        return f"¥{vnd / rate_cny:,.2f}"
    return f"{round(vnd):,}".replace(",", ".") + " đ"


def fmt_time(sec: float | None) -> str:
    if sec is None:
        return "—"
    m, s = divmod(round(sec), 60)
    return f"{m}:{s:02d}" if m < 60 else f"{m // 60}h{m % 60:02d}:{s:02d}"
