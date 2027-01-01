"""Kho kích thước linh kiện SMT: mã -> dài × rộng × cao (mm), dùng chung mọi đơn hàng.

1 file SQLite `~/.jig2d3d/linh_kien_smt.db`, mở xem được bằng DB Browser for SQLite. Chiều cao là số LỚN NHẤT trong
datasheet. Không đoán: mã chưa có trong kho thì phần mềm hỏi, người dùng nhập 1 lần rồi nhớ luôn.
"""
from __future__ import annotations

import datetime
import os
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field, replace


from ..i18n import tr
from . import pcb_table as tab
from .pcb_board import Board, Comp, union

DIFFER = 0.1                # mm – kho và ODB++ lệch nhau quá mức này thì báo

_path: str | None = None
_SCHEMA = """CREATE TABLE IF NOT EXISTS linh_kien (
  ma_linh_kien TEXT PRIMARY KEY,
  ten_goc      TEXT,
  loai_vo      TEXT,
  dai          REAL,
  rong         REAL,
  cao          REAL,
  nguon        TEXT,
  ngay_nhap    TEXT
)"""
COLS = {
    "code": tab.COLS["code"] + ("malinhkien", "mahang", "tenlinhkien", "ten", "linhkien", "footprint", "package", "designation", "封装", "name"),
    "long": ("dai", "chieudai", "length", "l", "bodylength", "长", "长度", "sizex", "d"),
    "wide": ("rong", "chieurong", "width", "w", "bodywidth", "宽", "宽度", "sizey", "e"),
    "high": ("cao", "chieucao", "height", "h", "t", "thickness", "maxheight", "heightmax", "caomax", "chieucaomax", "高", "高度", "厚度", "a"),
}


@dataclass
class Size:
    code: str
    long: float | None = None
    wide: float | None = None
    high: float | None = None
    package: str = ""
    source: str = ""


def set_store_path(path: str | None):
    """Đổi file kho (test dùng để không đụng file thật); None = mặc định."""
    global _path
    _path = path


def store_path() -> str:
    return _path or os.path.join(os.path.expanduser("~"), ".jig2d3d", "linh_kien_smt.db")


def norm(code: str) -> str:
    """Khoá so mã: bỏ tên thư viện trước dấu ':', khoảng trắng, không phân biệt hoa thường."""
    return re.sub(r"\s+", "", str(code).rsplit(":", 1)[-1]).casefold()


def _open() -> sqlite3.Connection:
    path = store_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    db = sqlite3.connect(path, timeout=3)
    db.execute(_SCHEMA)
    return db


def load() -> dict[str, Size]:
    """Cả kho: {khoá: kích thước}. File hỏng / đang bị chiếm thì ném OSError có câu giải thích."""
    if not os.path.exists(store_path()):
        return {}
    try:
        with closing(_open()) as db:
            rows = db.execute("SELECT ma_linh_kien, ten_goc, dai, rong, cao, loai_vo, nguon FROM linh_kien").fetchall()
    except sqlite3.Error as e:
        raise OSError(_why(e)) from e
    return {r[0]: Size(r[1] or r[0], r[2], r[3], r[4], r[5] or "", r[6] or "") for r in rows}


def save(sizes: list[Size], exact: bool = False) -> int:
    """Thêm / sửa. Ô để trống (None) giữ số đang có trong kho; exact = ghi đúng như đưa vào, trống hết cả 3 số thì xoá mã đó."""
    today = datetime.date.today().isoformat()
    rows = [(norm(s.code), s.code.strip(), s.package, s.long, s.wide, s.high, s.source, today) for s in sizes if norm(s.code)]
    old = "excluded.{0}" if exact else "COALESCE(excluded.{0}, {0})"
    try:
        with closing(_open()) as db, db:
            db.executemany(
                "INSERT INTO linh_kien VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(ma_linh_kien) DO UPDATE SET "
                + ", ".join(f"{c}={old.format(c)}" for c in ("dai", "rong", "cao")) +
                ", loai_vo=CASE WHEN excluded.loai_vo<>'' THEN excluded.loai_vo ELSE loai_vo END, "
                "nguon=excluded.nguon, ngay_nhap=excluded.ngay_nhap", rows)
            if exact:
                db.executemany("DELETE FROM linh_kien WHERE ma_linh_kien=?", [(r[0],) for r in rows if not any(r[3:6])])
    except sqlite3.Error as e:
        raise OSError(_why(e)) from e
    return len(rows)


def _why(e: sqlite3.Error) -> str:
    if "locked" in str(e) or "busy" in str(e):
        return tr("Kho linh kiện đang được mở ở chương trình khác (DB Browser?). Hãy lưu và đóng bên đó rồi thử lại.")
    return tr("Không đọc / ghi được kho linh kiện {f}: {e}", f=store_path(), e=str(e))


def read_table(name: str, data: bytes) -> list[Size]:
    """Bảng Excel / CSV có cột mã và ít nhất 1 cột kích thước (mm)."""
    rows = tab.read_rows(name, data)
    best: tuple[int, dict] = (-1, {})
    for n, row in enumerate(rows[:30]):
        keys = [tab._key(c) for c in row]
        cols = {}
        for field, names in COLS.items():
            hit = [(names.index(k), i) for i, k in enumerate(keys) if k in names and i not in cols.values()]
            if hit:
                cols[field] = min(hit)[1]
        if "code" in cols and "high" in cols and len(cols) > len(best[1]):
            best = (n, cols)
    head, cols = best
    if head < 0:
        raise ValueError(tr("Bảng cần có cột mã linh kiện và cột chiều cao (ví dụ: Mã, Dài, Rộng, Cao)."))
    get = lambda r, f: str(r[cols[f]]).strip() if f in cols and cols[f] < len(r) else ""  # noqa: E731
    out = []
    for r in rows[head + 1:]:
        code = get(r, "code")
        vals = [tab._length(get(r, f), 1.0) for f in ("long", "wide", "high")]
        vals = [v if v and v > 0 else None for v in vals]
        if code and any(vals):
            out.append(Size(code, *vals, source=name))
    return out


def import_file(path: str) -> int:
    with open(path, "rb") as f:
        return save(read_table(os.path.basename(path), f.read()))


# ------------------------------------------------------------------ dùng kho cho 1 mạch
BY_CODE, BY_PACKAGE, BY_NAME, BY_ODB = "kho", "kho, theo vỏ", "tên vỏ IPC", "ODB++"
LOOSE = (BY_PACKAGE, BY_NAME)       # số chung của cả loại vỏ, chưa chắc đúng con đang dùng: phải nhắc người dùng kiểm
# tên vỏ IPC-7351: 'CAPC2012X135N', 'SOIC127P600X175-8N' – số cuối là chiều cao lớn nhất, đơn vị 0.01 mm
_IPC = re.compile(r"^(?:(?P<chip>RESC|CAPC|CAPCP|INDC|DIOC|LEDC|FUSC|BEADC|CAPMP)(?P<l>\d\d)(?P<w>\d\d)"
                  r"|(?:SOIC|SOP|SOT|SOD|DIOM|QFP|QFN|SON|DFN|SOJ|BGA|LGA|TO|DIOMELF|RESMELF|INDM|CAPAE)[A-Z0-9]*\d)X(?P<h>\d{2,4})(?:-\d+)?[A-Z]?$", re.I)


@dataclass
class Row:
    """1 mã linh kiện trong bảng kích thước của cửa sổ Jig từ PCB."""
    key: str
    package: str = ""
    values: list[str] = field(default_factory=list)     # BOM không có mã thì 1 dòng gồm nhiều giá trị khác nhau của cùng 1 vỏ
    refs: list[str] = field(default_factory=list)
    long: float | None = None
    wide: float | None = None
    high: float | None = None       # None = còn ít nhất 1 con chưa có chiều cao
    source: str = ""                # chiều cao lấy từ đâu: BY_…
    by_pads: bool = False           # chưa có dài × rộng, đang lấy theo vùng pad
    count: int = 0
    lasting: bool = True            # có mã hoặc loại vỏ để nhớ cho đơn sau


def lasting(comp: Comp) -> bool:
    """Chỉ nhớ lâu dài theo mã linh kiện hoặc loại vỏ. Ký hiệu (U1) và giá trị (100nF) ở đơn khác là con khác, cao khác."""
    return bool(comp.code or comp.package)


def from_name(package: str) -> Size | None:
    """Kích thước ghi ngay trong tên vỏ theo IPC-7351 (Altium hay dùng). Không phải tên IPC thì None."""
    m = _IPC.match(package.rsplit(":", 1)[-1].strip())
    if not m or not 20 <= int(m["h"]) <= 2000:
        return None
    long, wide = (int(m["l"]) / 10, int(m["w"]) / 10) if m["chip"] else (None, None)
    return Size(package, long, wide, int(m["h"]) / 100)


def find(store: dict[str, Size], comp: Comp) -> tuple[Size | None, str]:
    """(kích thước, chiều cao lấy từ đâu). Mã thiếu số nào thì lấy số đó của loại vỏ. Cùng 1 vỏ vẫn có con cao con thấp (tụ 0805
    cao 0.85 – 1.45) nên phải phân biệt."""
    own = store.get(norm(comp.key))
    pack = store.get(norm(comp.package)) if comp.package else None
    name = from_name(comp.package) if comp.package else None
    if own is None and pack is None and name is None:
        return None, ""
    tries = [s or Size(comp.key) for s in (own, pack, name)]
    flat = next((s for s in tries if s.long and s.wide), tries[0])
    tall = next((n for n, s in enumerate(tries) if s.high), 0)
    by = (BY_CODE if comp.code or not comp.package else BY_PACKAGE, BY_PACKAGE, BY_NAME)[tall]
    return Size(comp.key, flat.long, flat.wide, tries[tall].high, comp.package), by


def apply(board: Board, store: dict[str, Size], sure: frozenset | set = frozenset()) -> tuple[Board, dict[str, list]]:
    """(mạch đã điền kích thước từ kho, pad không thuộc linh kiện nào của từng mặt). `board` giữ nguyên để tính lại nhiều lần.

    Số trong kho thắng số ghi trong ODB++ (thư viện của khách hay để sai); lệch quá DIFFER thì báo cho người dùng biết.
    sure: khoá (norm) của các mã người dùng vừa nhập / xác nhận, khỏi nhắc lại là lấy theo loại vỏ."""
    from .pcb_match import body_box, fill_bodies
    out = replace(board, comps=[replace(c) for c in board.comps], notes=list(board.notes))
    got = {id(c): find(store, c) for c in out.comps}

    def size(c):
        s = got[id(c)][0]
        return (max(s.long, s.wide), min(s.long, s.wide)) if s and s.long and s.wide else None
    lost = {}
    if board.kind == "gerber":
        lost = fill_bodies(out, size)
    else:
        for c in out.comps:
            if size(c) and c.body is not None:
                c.body = union([c.body, body_box(c, *size(c), [c.body])])
    differ: dict[str, tuple] = {}
    for c in out.comps:
        s, by = got[id(c)]
        if s and s.high and not (by in LOOSE and c.height is not None):     # số ODB++ ghi cho đúng con đó hơn số chung của loại vỏ
            if c.height is not None and abs(c.height - s.high) > DIFFER:
                differ.setdefault(c.key, (c.ref, c.height, s.high))
            c.height, c.source = s.high, BY_CODE if norm(c.key) in sure else by
    if differ:
        text = ", ".join(f"{r} ({a:.2f} / {b:.2f})" for r, a, b in list(differ.values())[:8]) + (" …" if len(differ) > 8 else "")
        out.notes.append(("warning", tr("{n} mã có chiều cao trong kho khác ODB++ (ODB++ / kho): {list}. Đang dùng số trong kho.",
                                        n=len(differ), list=text)))
    return out, lost


def rows(board: Board, store: dict[str, Size], side: str) -> list[Row]:
    """Các mã linh kiện ở 1 mặt của mạch đã qua `apply`: mã thiếu chiều cao đứng trước, rồi tới mã lấy theo vỏ, mã nhiều con."""
    from .pcb_match import NOT_PART
    out: dict[str, Row] = {}
    lack = set()
    for c in board.comps:
        if c.side != side or c.height is None and NOT_PART.match(c.ref):
            continue
        k = norm(c.key)
        r = out.get(k)
        if r is None:
            s = find(store, c)[0]
            r = out[k] = Row(c.key, c.package, long=s.long if s else None, wide=s.wide if s else None, source=c.source,
                             by_pads=c.by_pads or c.body is None, lasting=lasting(c))
        r.count += 1
        if c.ref not in r.refs:
            r.refs.append(c.ref)
        if c.value and c.value not in r.values:
            r.values.append(c.value)
        if c.height is None:
            lack.add(k)
        else:                                           # ODB++ có thể ghi chiều cao riêng từng vị trí: bảng hiện số lớn nhất
            r.high = max(r.high or 0.0, c.height)
    for k in lack:
        out[k].high, out[k].source = None, ""
    return sorted(out.values(), key=lambda r: (r.high is not None, r.source not in LOOSE, -r.count, r.key))
