"""Đọc ODB++ (thư mục, .tgz, .tar, .zip) -> Board: viền, linh kiện kèm chiều cao, chân xuyên lỗ, panel lồng nhau.

Chỉ đọc các file chữ cần cho jig, không giải nén ra đĩa:
  steps/<step>/stephdr                        bước này chứa những bước nào (panel)
  steps/<step>/profile                        viền
  steps/<step>/eda/data                       hình thân, chân của từng loại vỏ (PKG, PIN)
  steps/<step>/layers/comp_+_top|bot/components   vị trí từng linh kiện, thuộc tính .comp_height
Theo "ODB++ Design Format Specification" v8.1. Phần mềm xuất ODB++ hiểu góc xoay / lật mặt BOT mỗi nơi một kiểu, nên
cách đặt vỏ lên bo không tin vào đặc tả mà dò theo vị trí chân thật ghi ở các dòng TOP (`_best_way`).
"""
from __future__ import annotations

import io
import math
import os
import re
import tarfile
import zipfile
from dataclasses import dataclass, field

import numpy as np
from shapely import affinity, make_valid
from shapely.geometry import MultiPoint, Point, Polygon, box

from ..i18n import tr
from .pcb_board import BOT, TOP, Board, Comp, arc_points, polygons, union

INCH = 25.4
LOW = 0.1                   # mm – linh kiện thấp hơn thế không cần tránh
OFF = 0.3                   # mm – hình vỏ lệch chân thật quá mức này thì không dùng hình vỏ
_WANTED = re.compile(r"(?:^|/)(matrix/matrix|misc/info|steps/[^/]+/(?:stephdr|profile|eda/data"
                     r"|layers/comp_\+_(?:top|bot)/components))(\.z)?$")


# ------------------------------------------------------------------ mở file
def unlzw(data: bytes) -> bytes:
    """Giải nén '.Z' (lệnh compress của UNIX): mã dài 9–16 bit, xếp theo từng cụm 8 mã."""
    if data[:2] != b"\x1f\x9d":
        return data
    top, block = data[2] & 0x1F, bool(data[2] & 0x80)
    first = 257 if block else 256
    base = {i: bytes((i,)) for i in range(256)}
    table, free, bits, prev, pos, out = dict(base), first, 9, None, 3, []
    while pos < len(data):
        chunk = data[pos:pos + bits]
        pos += bits
        word, mask = int.from_bytes(chunk, "little"), (1 << bits) - 1
        for k in range(len(chunk) * 8 // bits):
            code = word >> (k * bits) & mask
            if block and code == 256:
                table, free, bits, prev = dict(base), first, 9, None
                break
            if prev is None:
                entry = base.get(code, b"")
            elif code < free:
                entry = table[code]
            else:
                entry = prev + prev[:1]
            out.append(entry)
            if prev is not None and free < 1 << top:
                table[free] = prev + entry[:1]
                free += 1
            prev = entry
            if free == 1 << bits and bits < top:
                bits += 1
                break
    return b"".join(out)


def looks_odb(src) -> bool:
    """Thư mục / file nén (đường dẫn hoặc dữ liệu đã đọc) có phải ODB++ không: chỉ nhìn tên file bên trong."""
    try:
        return any("/steps/" in "/" + n and _WANTED.search(n) for n, _ in _members(src))
    except (OSError, tarfile.TarError, zipfile.BadZipFile, EOFError):
        return False


def _members(src):
    """(tên chữ thường, hàm đọc) của từng file bên trong."""
    if isinstance(src, str) and os.path.isdir(src):
        for root, _, files in os.walk(src):
            for f in files:
                full = os.path.join(root, f)
                yield os.path.relpath(full, src).replace(os.sep, "/").lower(), lambda full=full: _read(full)
        return
    fh = io.BytesIO(src) if isinstance(src, bytes) else src
    if zipfile.is_zipfile(fh):
        with zipfile.ZipFile(fh) as z:
            for n in z.namelist():
                yield n.lower(), lambda n=n: z.read(n)
    elif tarfile.is_tarfile(fh):
        if isinstance(src, bytes):
            fh.seek(0)
        with tarfile.open(fileobj=fh, mode="r:*") if isinstance(src, bytes) else tarfile.open(src, "r:*") as t:
            for m in t:
                if m.isfile():
                    yield m.name.lower(), lambda m=m: t.extractfile(m).read()


def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _load(src) -> dict[str, str]:
    """{đường dẫn tính từ gốc ODB++, chữ thường: nội dung} của những file cần đọc."""
    out: dict[str, str] = {}
    for name, read in _members(src):
        m = _WANTED.search(name)
        if m:
            text = (unlzw(read()) if m.group(2) else read()).decode("utf-8", "replace")
            out.setdefault(m.group(1), text)
    return out


# ------------------------------------------------------------------ các dòng chữ trong file
def _unit(text: str, default: float) -> float:
    m = re.search(r"^\s*U(?:NITS)?\s*[=\s]\s*(INCH|MM)\b", text, re.M | re.I)
    return default if not m else 1.0 if m.group(1).upper() == "MM" else INCH


def _contours(lines: list[str], k: float):
    """Các dòng OB / OS / OC / OE -> hình (đảo cộng, lỗ trừ)."""
    rings, pts = [], []
    for ln in lines:
        t = ln.split()
        if t[0] == "OB":
            pts, hole = [(float(t[1]) * k, float(t[2]) * k)], len(t) > 3 and t[3].upper() == "H"
        elif t[0] == "OS":
            pts.append((float(t[1]) * k, float(t[2]) * k))
        elif t[0] == "OC":
            end, c = (float(t[1]) * k, float(t[2]) * k), (float(t[3]) * k, float(t[4]) * k)
            pts += arc_points(pts[-1], end, c, ccw=t[5].upper() == "N")
        elif t[0] == "OE" and len(pts) >= 3:
            rings.append((hole, make_valid(Polygon(pts))))
    solid = union([g for h, g in rings if not h])
    cut = [g for h, g in rings if h]
    return solid.difference(union(cut)) if cut else solid


def _outline_records(lines: list[str], k: float):
    """RC / CR / SQ / CT…CE của 1 vỏ hoặc 1 chân -> hình (None khi không có)."""
    parts, ring = [], []
    for ln in lines:
        t = ln.split(";")[0].split()
        if t[0] == "RC":
            x, y, w, h = (float(v) * k for v in t[1:5])
            parts.append(box(min(x, x + w), min(y, y + h), max(x, x + w), max(y, y + h)))
        elif t[0] == "CR":
            parts.append(Point(float(t[1]) * k, float(t[2]) * k).buffer(float(t[3]) * k))
        elif t[0] == "SQ":
            x, y, h = (float(v) * k for v in t[1:4])
            parts.append(box(x - h, y - h, x + h, y + h))
        elif t[0] in ("OB", "OS", "OC", "OE"):
            ring.append(ln)
    if ring:
        parts.append(_contours(ring, k))
    parts = [p for g in parts for p in polygons(g)]
    return union(parts) if parts else None


def _attrs(text: str) -> tuple[dict[str, str], dict[str, str]]:
    return (dict(re.findall(r"^@(\d+)\s+(\S+)", text, re.M)), dict(re.findall(r"^&(\d+)\s+(.*?)\s*$", text, re.M)))


def _values(part: str, names: dict[str, str]) -> dict[str, str]:
    """'0=0.05,1=2,3' -> {'.comp_height': '0.05', '.comp_mount_type': '2', '.no_pop': ''}."""
    out = {}
    for item in part.split(","):
        i, _, v = item.strip().partition("=")
        if i in names:
            out[names[i].lower()] = v
    return out


def _height(vals: dict[str, str], k: float) -> float | None:
    hs = []
    for name in (".comp_height", ".comp_height_max"):
        try:
            hs.append(float(vals.get(name, "")) * k)
        except ValueError:
            pass
    return max(hs) if hs and max(hs) > 0 else None


# ------------------------------------------------------------------ vỏ linh kiện (eda/data)
@dataclass
class Package:
    name: str
    body: object = None
    pins: list = field(default_factory=list)        # (x, y, xuyên lỗ, đường kính)
    leads: object = None                            # hình mọi chân
    height: float | None = None


def _packages(text: str, default: float) -> list[Package]:
    k = _unit(text, default)
    names, _ = _attrs(text)
    start = re.search(r"^PKG\s", text, re.M)
    out: list[Package] = []
    if not start:
        return out
    body, pin, leads = [], [], []

    def close_pin():
        if pin:
            shape = _outline_records(pin, k)
            pin.clear()
            if shape is not None:
                leads.append(shape)
                x, y, thru, _ = out[-1].pins[-1]
                x0, y0, x1, y1 = shape.bounds
                out[-1].pins[-1] = (x, y, thru, min(x1 - x0, y1 - y0))

    def close_pkg():
        close_pin()
        if out:
            out[-1].body = _outline_records(body, k)
            out[-1].leads = union(leads) if leads else None
        body.clear()
        leads.clear()

    inside = False                                  # đang ở phần chân của vỏ
    for ln in text[start.start():].splitlines():
        head = ln[:3]
        if head == "PKG":
            close_pkg()
            main, _, rest = ln.partition(";")
            t = main.split()
            out.append(Package(t[1] if len(t) > 1 else "", height=_height(_values(rest.split(";")[0], names), k)))
            inside = False
        elif head == "PIN" and out:
            close_pin()
            t = ln.split(";")[0].split()
            thru = len(t) > 2 and t[2].upper() == "T" or len(t) > 7 and t[7].upper() in ("T", "R", "P")
            out[-1].pins.append((float(t[3]) * k, float(t[4]) * k, thru, 0.0))
            inside = True
        elif head[:2] in ("RC", "CR", "SQ", "CT", "OB", "OS", "OC", "OE", "CE") and ln[2:3] in ("", " ", "\t", "\r"):
            (pin if inside else body).append(ln)
        elif head in ("NET", "FGR"):
            break
    close_pkg()
    return out


# ------------------------------------------------------------------ linh kiện (components)
@dataclass
class _Raw:
    pkg: int
    x: float
    y: float
    rot: float
    mirror: bool
    ref: str
    part: str
    height: float | None
    skip: bool                                      # .no_pop: không gắn
    toes: list = field(default_factory=list)        # (số thứ tự chân, x, y)
    mpn: str = ""


def _components(text: str, default: float) -> list[_Raw]:
    k = _unit(text, default)
    names, _ = _attrs(text)
    out: list[_Raw] = []
    for ln in text.splitlines():
        head = ln[:4]
        if head == "CMP ":
            part = ln.split(";")
            t = part[0].split()
            vals = _values(part[1], names) if len(part) > 1 else {}
            out.append(_Raw(int(t[1]), float(t[2]) * k, float(t[3]) * k, float(t[4]), t[5].upper() == "M", t[6],
                            " ".join(t[7:]), _height(vals, k), ".no_pop" in vals))
        elif head == "TOP " and out:
            t = ln.split()
            out[-1].toes.append((int(t[1]), float(t[2]) * k, float(t[3]) * k))
        elif out and not out[-1].mpn and (ln.startswith("VPL_MPN ") or head == "MPN "):
            name = ln.split(None, 1)[1].strip() if head != "MPN " else ln.split(None, 3)[3] if len(ln.split()) > 3 else ""
            out[-1].mpn = name.strip()
    return out


_WAYS = [(s, f) for s in (-1, 1) for f in ("", "x", "x sau", "y", "y sau")]     # -1: xoay thuận chiều kim đồng hồ


def _matrix(way, rot: float) -> np.ndarray:
    """Ma trận 2×2 đặt vỏ lên bo: xoay, kèm lật x / y trước hoặc sau khi xoay."""
    sign, flip = way
    a = math.radians(sign * rot)
    turn = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    if not flip:
        return turn
    mir = np.diag([-1.0, 1.0] if flip[0] == "x" else [1.0, -1.0])
    return mir @ turn if flip.endswith("sau") else turn @ mir


def _pin_error(raw: _Raw, pkg: Package, way) -> float | None:
    got = [(pkg.pins[i][:2], (x - raw.x, y - raw.y)) for i, x, y in raw.toes if i < len(pkg.pins)]
    if not got:
        return None
    a, b = np.array([g[0] for g in got]), np.array([g[1] for g in got])
    return float(np.abs(a @ _matrix(way, raw.rot).T - b).max())


def _best_way(raws: list[_Raw], pkgs: list[Package]):
    """Cách đặt vỏ khớp chân thật nhất cho 1 nhóm linh kiện cùng mặt, cùng cờ lật."""
    sample = [r for r in raws if 0 <= r.pkg < len(pkgs) and len(r.toes) >= 2][:400]
    if not sample:
        return (-1, "x sau" if raws and raws[0].mirror else "")
    score = {w: float(np.median([min(_pin_error(r, pkgs[r.pkg], w) or 0.0, 5.0) for r in sample])
                      + np.mean([min(_pin_error(r, pkgs[r.pkg], w) or 0.0, 5.0) for r in sample])) for w in _WAYS}
    return min(score, key=score.get)


def _place(raw: _Raw, pkg: Package | None, way, side: str) -> tuple[Comp, bool]:
    """(linh kiện trên bo, hình vỏ có khớp chân không)."""
    m = _matrix(way, raw.rot)
    at = (m[0, 0], m[0, 1], m[1, 0], m[1, 1], raw.x, raw.y)
    err = _pin_error(raw, pkg, way) if pkg else None
    fits = err is None or err <= OFF
    shapes, pins = [], ()
    if pkg and fits:
        shapes = [affinity.affine_transform(g, at) for g in (pkg.body, pkg.leads) if g is not None]
        pins = tuple((*(m @ np.array(p[:2]) + (raw.x, raw.y)), p[3]) for p in pkg.pins if p[2])
    elif pkg:                                       # hình vỏ không khớp: giữ hình vỏ theo mọi hướng + chân thật
        reach = max((abs(v) for g in (pkg.body, pkg.leads) if g is not None for v in g.bounds), default=0.0)
        if reach:
            shapes = [box(raw.x - reach, raw.y - reach, raw.x + reach, raw.y + reach)]
        pins = tuple((x, y, pkg.pins[i][3]) for i, x, y in raw.toes if i < len(pkg.pins) and pkg.pins[i][2])
    if raw.toes and not (pkg and fits and shapes):
        shapes.append(MultiPoint([(x, y) for _, x, y in raw.toes]).convex_hull.buffer(0.3))
    body = union([p for g in shapes for p in polygons(g)]) if shapes else None
    height = raw.height if raw.height is not None else pkg.height if pkg else None
    return (Comp(raw.ref, side, raw.x, raw.y, math.degrees(math.atan2(m[1, 0], m[0, 0])), raw.mpn or raw.part,
                 pkg.name if pkg else "", "", body if body is not None and not body.is_empty else None, height, pins,
                 "ODB++" if height is not None else ""), fits)


# ------------------------------------------------------------------ các bước (step) và panel
@dataclass
class Repeat:
    name: str
    x: float
    y: float
    dx: float
    dy: float
    nx: int
    ny: int
    angle: float
    flip: bool
    mirror: bool


class OdbJob:
    """File ODB++ đã nạp: `steps` là các bước có linh kiện, `board(step)` dựng ra Board."""

    def __init__(self, path: str, data: bytes = b""):
        """data: nội dung file nén khi ODB++ nằm bên trong 1 file .zip khác."""
        self.path = path
        try:
            self.files = _load(data or path)
        except (tarfile.TarError, zipfile.BadZipFile, EOFError) as e:
            raise ValueError(tr("File nén bị hỏng hoặc chép chưa xong: {f}", f=os.path.basename(path))) from e
        names = sorted({f.split("/")[1] for f in self.files if f.startswith("steps/")})
        if not names:
            raise ValueError(tr("Không phải ODB++: không thấy thư mục steps trong {f}", f=os.path.basename(path)))
        self.default = _unit(self.files.get("misc/info", ""), INCH)
        self.children = {n: self._repeats(n) for n in names}
        self._own: dict[str, list[Comp]] = {}
        self._bad: dict[str, int] = {}
        self.steps = [n for n in names if self.count(n)[0]]
        if not self.steps:
            raise ValueError(tr("ODB++ này không có linh kiện (thiếu comp_+_top và comp_+_bot). Hãy xin khách bản có "
                                "linh kiện, hoặc dùng Gerber + BOM + pick and place."))

    def _text(self, step: str, rest: str) -> str:
        return self.files.get(f"steps/{step}/{rest}", "")

    def _repeats(self, step: str) -> list[Repeat]:
        text = self._text(step, "stephdr")
        k, out = _unit(text, self.default), []
        for block in re.findall(r"STEP-REPEAT\s*\{(.*?)\}", text, re.S | re.I):
            v = {a.upper(): b.strip() for a, b in re.findall(r"^\s*(\w+)\s*=\s*(.*?)\s*$", block, re.M)}
            num = lambda key, d=0.0: float(v.get(key) or d)  # noqa: E731
            out.append(Repeat(v.get("NAME", "").lower(), num("X") * k, num("Y") * k, num("DX") * k, num("DY") * k,
                              max(1, int(num("NX", 1))), max(1, int(num("NY", 1))), num("ANGLE"),
                              v.get("FLIP", "").upper() == "YES", v.get("MIRROR", "").upper() == "YES"))
        return [r for r in out if f"steps/{r.name}/stephdr" in self.files or f"steps/{r.name}/profile" in self.files]

    def count(self, step: str, seen: tuple = ()) -> tuple[int, int]:
        """(số linh kiện, số bo) kể cả các bước lồng bên trong."""
        if step in seen:
            return 0, 0
        own = sum(len(re.findall(r"^CMP ", self._text(step, f"layers/comp_+_{s}/components"), re.M))
                  for s in ("top", "bot"))
        n, b = own, 1 if own else 0
        for r in self.children[step]:
            cn, cb = self.count(r.name, (*seen, step))
            n, b = n + cn * r.nx * r.ny, b + cb * r.nx * r.ny
        return n, b

    def best_step(self) -> str:
        """Panel nhỏ nhất chứa bo (panel giao khách); không ghép panel thì là bo nhiều linh kiện nhất."""
        own = [n for n in self.steps if self._text(n, "layers/comp_+_top/components")
               or self._text(n, "layers/comp_+_bot/components")]
        arrays = [n for n in self.steps if any(r.name in own for r in self.children[n])]
        return max(arrays or own or self.steps, key=lambda n: self.count(n)[0] if not arrays else -self.count(n)[1])

    def outline(self, step: str):
        text = self._text(step, "profile")
        lines = [ln for ln in text.splitlines() if ln[:2] in ("OB", "OS", "OC", "OE")]
        return _contours(lines, _unit(text, self.default)) if lines else Polygon()

    def _datum(self, step: str) -> tuple[float, float]:
        text = self._text(step, "stephdr")
        k = _unit(text, self.default)
        get = lambda a: float(m.group(1)) * k if (m := re.search(rf"^\s*{a}\s*=\s*([-+.\deE]+)", text, re.M)) else 0.0  # noqa: E731,E501
        return get("X_DATUM"), get("Y_DATUM")

    def _comps(self, step: str) -> list[Comp]:
        if step in self._own:
            return self._own[step]
        pkgs = _packages(self._text(step, "eda/data"), self.default)
        out, bad = [], 0
        for side, name in ((TOP, "top"), (BOT, "bot")):
            raws = [r for r in _components(self._text(step, f"layers/comp_+_{name}/components"), self.default)
                    if not r.skip]
            for mirror in (False, True):
                group = [r for r in raws if r.mirror == mirror]
                if not group:
                    continue
                way = _best_way(group, pkgs)
                for r in group:
                    comp, fits = _place(r, pkgs[r.pkg] if 0 <= r.pkg < len(pkgs) else None, way, side)
                    out.append(comp)
                    bad += not fits
        self._own[step], self._bad[step] = out, bad
        return out

    def _all(self, step: str, seen: tuple = ()) -> list[list[Comp]]:
        """Linh kiện của từng bo trong bước này, toạ độ của bước này."""
        out = [self._comps(step)] if self._comps(step) else []
        if step in seen:
            return []
        frame = self.outline(step)
        for r in self.children[step]:
            kids = self._all(r.name, (*seen, step))
            if kids:
                for m in self._spots(r, frame):
                    out += [[c.moved(m, r.flip) for c in kid] for kid in kids]
        return out

    def _spots(self, r: Repeat, frame) -> list[tuple]:
        """Ma trận đặt từng bản sao. Góc / bước nhảy mỗi phần mềm hiểu một kiểu: lấy cách mà bo nằm lọt trong panel."""
        x0, y0 = self._datum(r.name)
        kid = self.outline(r.name)
        best = None
        for sign in (-1, 1):
            for turned in (False, True):
                a = math.radians(sign * r.angle)
                turn = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
                m = np.diag([-1.0, 1.0]) @ turn if r.mirror or r.flip else turn
                spots = []
                for i in range(r.nx):
                    for j in range(r.ny):
                        step = np.array([i * r.dx, j * r.dy])
                        go = (r.x, r.y) + (turn @ step if turned else step) - m @ np.array([x0, y0])
                        spots.append((m[0, 0], m[0, 1], m[1, 0], m[1, 1], go[0], go[1]))
                if kid.is_empty or frame.is_empty:
                    return spots
                out = sum(affinity.affine_transform(kid, s).difference(frame).area for s in spots)
                if best is None or out < best[0] - 1e-3:
                    best = (out, spots)
        return best[1]

    def board(self, step: str | None = None) -> Board:
        step = step or self.best_step()
        groups = self._all(step)
        comps = [c for n, g in enumerate(groups) for c in _tag(g, n)]
        outline = max(polygons(self.outline(step)), key=lambda p: p.area, default=Polygon())
        notes = []
        if outline.is_empty and comps:
            outline = union([c.body if c.body is not None else Point(c.x, c.y).buffer(1) for c in comps]).envelope.buffer(
                3, join_style=2)
            notes.append(("warning", tr("ODB++ không có viền mạch: tạm lấy khung bao mọi linh kiện. Hãy kiểm lại kích thước.")))
        bad = sum(self._bad.values())
        if bad:
            notes.append(("warning", tr("{n} linh kiện có hình vỏ không khớp vị trí chân trong ODB++: lấy vùng bao rộng hơn "
                                        "cho chắc.", n=bad)))
        known = [c.height for c in comps if c.height is not None]
        if len(comps) >= 10 and len({c.package for c in comps}) >= 5 and len({round(h, 3) for h in known}) == 1:
            notes.append(("warning", tr("Mọi linh kiện trong ODB++ đều ghi cùng chiều cao {h} mm: đây là số mặc định, không "
                                        "phải số thật, nên coi như chưa có chiều cao.", h=f"{known[0]:.2f}")))
            for c in comps:
                c.height, c.source = None, ""
        return Board(Polygon(outline.exterior), comps, boards=max(1, len(groups)), name=step, kind="odb", notes=notes)


def _tag(comps: list[Comp], n: int) -> list[Comp]:
    """Bản sao riêng của từng bo: cùng 1 linh kiện gốc không được dùng chung giữa các bo."""
    return [c.moved((1, 0, 0, 1, 0, 0), board=n) for c in comps]
