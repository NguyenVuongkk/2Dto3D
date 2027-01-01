"""Đọc BOM và file pick and place (toạ độ linh kiện): .csv, .txt, .tsv, .xlsx của mọi phần mềm vẽ mạch hay gặp.

Không bắt người dùng sửa file: tự dò bảng mã, dấu ngăn cột, dòng tiêu đề (Anh / Trung / Việt), đơn vị mm / mil / inch.
  read_rows(tên, dữ liệu)  -> các dòng chữ của bảng
  table_kind(dòng)         -> 'place', 'bom' hoặc ''
  read_place(dòng)         -> [Spot]      read_bom(dòng) -> [BomLine]
"""
from __future__ import annotations

import csv
import io
import re
import shlex
import unicodedata
from dataclasses import dataclass

from ..i18n import tr
from .pcb_board import BOT, TOP

MIL = 0.0254
# tên cột đã bỏ dấu, khoảng trắng, đơn vị; đứng trước là được ưu tiên
COLS = {
    "ref": ("designator", "refdes", "refdesignator", "referencedesignator", "refdesignators", "reference", "references", "ref",
            "component", "componentname", "partreference", "位号", "元件位号", "元件编号", "位置号", "元件标号", "kyhieu", "vitri", "vitrilinhkien"),
    "x": ("midx", "centerx", "centrex", "posx", "xcenter", "centroidx", "symx", "xcoord", "xcoordinate", "coordx", "locationx",
          "positionx", "xposition", "xlocation", "x", "中心x", "x坐标", "坐标x", "中心点x", "toadox", "refx", "padx"),
    "y": ("midy", "centery", "centrey", "posy", "ycenter", "centroidy", "symy", "ycoord", "ycoordinate", "coordy", "locationy",
          "positiony", "yposition", "ylocation", "y", "中心y", "y坐标", "坐标y", "中心点y", "toadoy", "refy", "pady"),
    "rot": ("rotation", "rot", "angle", "orientation", "symrotate", "rotate", "角度", "旋转", "旋转角度", "goc", "gocxoay"),
    "side": ("layer", "side", "tb", "boardside", "mountside", "mirror", "symmirror", "面", "层", "板层", "贴装面", "贴片面", "mat", "matlap"),
    "package": ("footprint", "package", "pattern", "partdecal", "pcbfootprint", "symname", "decal", "封装", "封装名称", "pcb封装", "vo", "loaivo",
                "footprintname", "packagereference"),
    "value": ("comment", "value", "val", "规格", "型号规格", "规格型号", "giatri", "thongso", "description", "描述", "name", "品名", "mota"),
    "code": ("mpn", "manufacturerpartnumber", "manufacturerpart", "mfrpartnumber", "mfgpartnumber", "mfrpart", "mfgpart", "mfrpn", "mfgpn",
             "manufacturerpn", "partnumber", "partno", "partnum", "pn", "型号", "厂家型号", "制造商料号", "物料编码", "物料编号", "料号", "物料号", "编码",
             "malinhkien", "mavattu", "ma", "compdevicetype", "parttype"),
    "dnp": ("dnp", "dni", "dnf", "donotpopulate", "nc", "不贴", "空贴", "khonggan"),
    "fit": ("fitted", "populate", "mount", "mounted", "贴装", "是否贴装", "gan"),
}
_EMPTY = ("", "-", "n/a", "na", "none", "null", "~", "0", "no", "false", "n", "f")
_NOT_FITTED = re.compile(r"^(?:dnp|dni|dnf|nc|nm|do ?not ?(?:populate|install|fit|mount)|no ?pop|not ?fitted|不贴|空贴|不上件|khong gan)$", re.I)


@dataclass
class Spot:
    """1 dòng pick and place."""
    ref: str
    x: float
    y: float
    rot: float = 0.0
    side: str = TOP
    package: str = ""
    value: str = ""
    code: str = ""


@dataclass
class BomLine:
    refs: list[str]
    code: str = ""
    package: str = ""
    value: str = ""
    skip: bool = False              # không gắn (DNP / NC)


# ------------------------------------------------------------------ đọc bảng thô
def _key(s: str) -> str:
    """'Center-X(mm)' -> 'centerx'; 'Góc xoay' -> 'gocxoay'; giữ chữ Trung."""
    s = re.sub(r"[(\[（].*?[)\]）]", "", str(s).replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower()
    s = re.sub(r"[\W_]+", "", s)
    return re.sub(r"(?<=[xy])(?:mm|mil|mils|inch)$", "", s)


def _columns(row: list[str]) -> dict[str, int]:
    keys = [_key(c) for c in row]
    out: dict[str, int] = {}
    for field, names in COLS.items():
        hit = [(names.index(k), i) for i, k in enumerate(keys) if k in names and i not in out.values()]
        if hit:
            out[field] = min(hit)[1]
    return out


def _header(rows: list[list[str]]) -> tuple[int, dict[str, int]]:
    """(số dòng tiêu đề, cột nào là gì): dòng nhận ra nhiều cột nhất trong 60 dòng đầu."""
    best = (-1, {})
    for n, row in enumerate(rows[:60]):
        cols = _columns(row)
        if "ref" in cols and len(cols) >= 2 and len(cols) > len(best[1]):
            best = (n, cols)
    return best


def _decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if data[:200].count(0) > 40:                            # UTF-16 không có dấu đầu file
        return data.decode("utf-16-le" if data[1:2] == b"\0" else "utf-16-be", "replace")
    for enc in ("utf-8-sig", "gbk", "cp1258"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _score(rows: list[list[str]]) -> tuple[int, int]:
    """(số cột nhận ra, số dòng đọc được) – dòng lệch số ô so với tiêu đề thì không tính: ngăn sai cột."""
    head, cols = _header(rows)
    if head < 0:
        return 0, 0
    body = [r for r in rows[head + 1:] if abs(len(r) - len(rows[head])) <= 1 and len(r) > max(cols.values())]
    if {"x", "y"} <= set(cols):
        body = [r for r in body if _length(r[cols["x"]], 1.0) is not None and _length(r[cols["y"]], 1.0) is not None]
    return (len(cols), len(body)) if body else (0, 0)


def _by_columns(lines: list[str]) -> list[list[str]]:
    """Bảng canh cột bằng dấu cách (Altium đời cũ: tiêu đề 'Mid X' tự nó có dấu cách): ranh giới là chỗ mọi dòng đều trống."""
    lines = [ln.expandtabs() for ln in lines]
    for n, ln in enumerate(lines[:60]):
        if not any(_key(w) in COLS["ref"] for w in ln.split()):
            continue
        block = [ln]
        for other in lines[n + 1:]:
            if other.strip() and not set(other.strip()) <= set("-=_ "):
                block.append(other)
            elif len(block) > 1:
                break
        width = max(map(len, block))
        empty = [all(i >= len(b) or b[i] == " " for b in block) for i in range(width)]
        cuts = [i for i in range(1, width) if empty[i - 1] and not empty[i]]
        return [[b[i:k].strip().strip('"') for i, k in zip([0, *cuts], [*cuts, width])] for b in block]
    return []


def _split(text: str) -> list[list[str]]:
    """Thử từng kiểu ngăn cột, lấy kiểu cho ra bảng nhận được nhiều cột và nhiều dòng nhất."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    tries = []
    for sep in ("\t", ",", ";", "|", "!"):
        if sep in text:
            tries.append([[c.strip() for c in r] for r in csv.reader(io.StringIO("\n".join(lines)), delimiter=sep)])

    def by_space(line):
        try:
            return shlex.split(line.replace("'", "\\'"))
        except ValueError:
            return line.split()
    tries.append([re.split(r"\s{2,}|\t", ln.strip()) for ln in lines])
    tries.append([by_space(ln) for ln in lines])
    tries.append(_by_columns(lines))
    return max(tries, key=_score)


def read_rows(name: str, data: bytes) -> list[list[str]]:
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise ValueError(tr("{f} là Excel đời cũ (.xls): mở bằng Excel rồi lưu lại thành .xlsx.", f=name))
    if data[:2] == b"PK":
        import openpyxl
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            sheets = [[["" if v is None else str(v).strip() for v in row] for row in ws.iter_rows(values_only=True)]
                      for ws in book.worksheets]
        finally:
            book.close()
        return max(sheets, key=lambda rows: len(_header(rows)[1]), default=[])
    return _split(_decode(data))


def table_kind(rows: list[list[str]]) -> str:
    _, cols = _header(rows)
    if {"ref", "x", "y"} <= set(cols):
        return "place"
    return "bom" if "ref" in cols and {"value", "package", "code", "dnp", "fit"} & set(cols) else ""


# ------------------------------------------------------------------ ý nghĩa từng ô
def _side(s: str) -> str:
    """'T', 'TopLayer', 'top', 'No' (không lật) -> TOP; 'B', 'BottomLayer', 'Yes', '反面' -> BOT."""
    k = _key(s)
    return BOT if k.startswith(("b", "反", "底", "背")) or k in ("yes", "y", "m", "mirrored", "true", "2", "sold", "solder") else TOP


def _length(s: str, unit: float) -> float | None:
    """'53.21mm', '-1234.5mil', '12,5' -> mm."""
    m = re.match(r"^\s*([-+]?[\d.,]+(?:[eE][-+]?\d+)?)\s*(mm|mils?|th|inch|in|\")?\s*$", str(s), re.I)
    if not m:
        return None
    n = m.group(1)
    n = n.replace(",", "") if "," in n and "." in n else n.replace(",", ".")
    try:
        v = float(n)
    except ValueError:
        return None
    u = (m.group(2) or "").lower()
    return v * ({"mm": 1.0, "in": 25.4, "inch": 25.4, '"': 25.4}.get(u, MIL) if u else unit)


def _unit(rows: list[list[str]], head: int, cols: dict[str, int]) -> float | None:
    """Đơn vị ghi ở tiêu đề cột hoặc ở phần đầu file; None = không ghi."""
    title = str(rows[head][cols["x"]])
    above = " ".join(c for r in rows[:head] for c in r)
    for text in (title, above):
        if re.search(r"\bmils?\b|\bthou\b|[xy]_?mils?\b", text, re.I):
            return MIL
        if re.search(r"\bmm\b|millimet|[xy]_?mm\b", text, re.I):
            return 1.0
        if re.search(r"\binch(?:es)?\b", text, re.I):
            return 25.4
    return None


def read_place(rows: list[list[str]]) -> list[Spot]:
    head, cols = _header(rows)
    if not {"ref", "x", "y"} <= set(cols):
        raise ValueError(tr("File pick and place thiếu cột ký hiệu, X hoặc Y."))
    unit = _unit(rows, head, cols)
    get = lambda r, f: str(r[cols[f]]).strip() if f in cols and cols[f] < len(r) else ""  # noqa: E731
    out = []
    for r in rows[head + 1:]:
        ref = get(r, "ref")
        x, y = _length(get(r, "x"), unit or 1.0), _length(get(r, "y"), unit or 1.0)
        if not ref or x is None or y is None:
            continue
        try:
            rot = float(re.sub(r"[^\d.+-]", "", get(r, "rot").replace(",", ".")) or 0)
        except ValueError:
            rot = 0.0
        out.append(Spot(ref, x, y, rot, _side(get(r, "side")) if "side" in cols else TOP, get(r, "package"), get(r, "value"),
                        get(r, "code")))
    if unit is None and out:                                # không ghi đơn vị: bo lớn hơn 0.6 m thì chắc là mil
        span = max(max(s.x for s in out) - min(s.x for s in out), max(s.y for s in out) - min(s.y for s in out))
        tagged = any(re.search(r"[a-z\"]\s*$", get(r, "x"), re.I) for r in rows[head + 1:head + 4])
        k = 1.0 if tagged else MIL if span > 600 else 25.4 if span < 12 and len(out) > 20 else 1.0
        for s in out:
            s.x, s.y = s.x * k, s.y * k
    return out


def expand_refs(text: str) -> list[str]:
    """'C1, C3-C5 R2' -> [C1, C3, C4, C5, R2]."""
    out = []
    text = re.sub(r"\s*(?:-|~|～|\.\.|—|–)\s*(?=[A-Za-z]*\d)", "-", str(text))
    for part in re.split(r"[\s,;，；、/]+", text):
        m = re.match(r"^([A-Za-z_]*)(\d+)-([A-Za-z_]*)(\d+)$", part)
        if m and m.group(3) in ("", m.group(1)) and 0 < int(m.group(4)) - int(m.group(2)) <= 500:
            out += [f"{m.group(1)}{n}" for n in range(int(m.group(2)), int(m.group(4)) + 1)]
        elif part:
            out.append(part)
    return out


def read_bom(rows: list[list[str]]) -> list[BomLine]:
    head, cols = _header(rows)
    if "ref" not in cols:
        raise ValueError(tr("BOM thiếu cột ký hiệu vị trí (Designator)."))
    get = lambda r, f: str(r[cols[f]]).strip() if f in cols and cols[f] < len(r) else ""  # noqa: E731
    out = []
    for r in rows[head + 1:]:
        refs = expand_refs(get(r, "ref"))
        if not refs:
            if out and get(r, "ref") == "" and not any(str(c).strip() for c in r):
                continue
            continue
        words = [get(r, f) for f in ("value", "code", "dnp", "fit")]
        skip = (any(_NOT_FITTED.match(w) for w in words) or get(r, "dnp").lower() not in _EMPTY
                or "fit" in cols and get(r, "fit").lower() in ("no", "false", "0", "n", "x", "不贴", "khong"))
        out.append(BomLine(refs, get(r, "code"), get(r, "package"), get(r, "value"), skip))
    return out
