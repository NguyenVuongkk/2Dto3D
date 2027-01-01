"""Đọc Gerber RS-274X / X2 và file khoan Excellon cho phần làm jig: viền panel, pad có kem hàn, lỗ.

Chỉ dựng hình cần cho jig (không vẽ lại mạch). `gerber_outline.py` là công cụ riêng đổi viền Gerber sang DXF.
  read_gerber(text)   -> Gerber: `shapes` (hình đặc, đã trừ phần xoá) và `lines` (tim nét, để tìm viền)
  read_drill(text)    -> [Hole]
  guess_kind(tên, nội dung) -> lớp gì: ưu tiên thuộc tính X2 trong file, sau đó tới tên / đuôi file
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from shapely import affinity, make_valid, set_precision
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box
from shapely.ops import polygonize

from ..i18n import tr
from .pcb_board import ARC_SAG, BOT, TOP, Hole, arc_points, polygons, union

OUTLINE, DRILL = "outline", "drill"
PASTE = {TOP: "paste_top", BOT: "paste_bot"}
SEGS = 12                   # số đoạn cho 1/4 vòng tròn của pad
SNAP = 0.05                 # mm – đầu nét viền hở dưới mức này vẫn coi là nối liền


@dataclass
class Gerber:
    shapes: list = field(default_factory=list)          # đa giác rời nhau
    lines: list = field(default_factory=list)           # tim nét vẽ và mép vùng tô, LineString
    flashes: list = field(default_factory=list)         # (x, y, đường kính) của từng pad chớp – khoan ghi kiểu Gerber
    warnings: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ lớp gì
_X2 = re.compile(r"TF\.FileFunction,([^*%\r\n]+)", re.I)
_SIDE = {TOP: r"(?:top|front|f|t|l1|comp(?:onent)?|正面|顶)", BOT: r"(?:bot(?:tom)?|back|b|sold(?:er)?side|反面|底)"}


def guess_kind(name: str, text: str = "") -> str:
    """'outline', 'paste_top', 'paste_bot', 'drill', 'npth' hoặc '' (lớp khác / không biết)."""
    m = _X2.search(text[:6000])
    if m:
        f = [p.strip().lower() for p in m.group(1).split(",")]
        side = TOP if "top" in f else BOT if "bot" in f else ""
        if f[0] == "profile":
            return OUTLINE
        if f[0] == "paste" and side:
            return PASTE[side]
        if f[0] in ("plated", "nonplated"):
            return DRILL if f[0] == "plated" else "npth"
        if f[0] not in ("other", "otherdrawing"):
            return ""
    base = re.split(r"[/\\]", name)[-1].lower()
    stem, _, ext = base.rpartition(".")
    ext = {"gtp": PASTE[TOP], "gbp": PASTE[BOT], "gko": OUTLINE, "gm1": OUTLINE, "gml": OUTLINE, "gpt": "", "spt": PASTE[TOP],
           "spb": PASTE[BOT], "crc": PASTE[TOP], "crs": PASTE[BOT], "drl": DRILL, "xln": DRILL, "exc": DRILL, "drd": DRILL,
           "nc": DRILL, "tap": DRILL, "ncd": DRILL}.get(ext, None) if stem else None
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.split(r"[/\\]", name)[-1].rpartition(".")[0] or name)
    w = " " + re.sub(r"[\W_]+", " ", words).lower() + " "
    if ext == DRILL or ext is None and re.search(r" (?:n?pth|drills?|holes?) ", w) or _is_drill(text):
        return "npth" if re.search(r"npth| non ?plated", w) else DRILL if _is_drill(text) or not text else ""
    if ext:
        return ext
    if re.search(r"paste|stencil|钢网|锡膏", w):
        for side, pat in _SIDE.items():
            if re.search(rf" {pat} ?(?:solder ?)?(?:paste|stencil)|(?:paste(?: ?mask)?|stencil|钢网|锡膏) ?(?:layer ?)?{pat}(?: |layer)", w):
                return PASTE[side]
        return ""
    if re.search(r" edge ?cuts? |outline|profile|board ?(?:shape|edge|geometry|border)| border | contour |外形|板框", w):
        return OUTLINE
    return ""


def is_gerber(text: str) -> bool:
    head = text[:8000]
    return bool(re.search(r"%FS[LT]?[AI]X\d\dY\d\d", head) or "%MOMM*%" in head or "%MOIN*%" in head)


def _is_drill(text: str) -> bool:
    head = text[:4000]
    return bool(re.search(r"^\s*M48\b", head, re.M) or not is_gerber(text) and re.search(r"^T\d+.*C[\d.]+", head, re.M))


# ------------------------------------------------------------------ macro pad (%AM)
def _calc(expr: str, v: dict[int, float]) -> float:
    """Biểu thức trong macro: $1, + - x /, ngoặc. Không dùng eval: file từ bên ngoài."""
    toks = re.findall(r"\$\d+|\d*\.?\d+|[-+xX/()]", expr)
    pos = 0

    def atom():
        nonlocal pos
        t = toks[pos] if pos < len(toks) else "0"
        pos += 1
        if t == "(":
            r = add()
            pos += 1
            return r
        if t in "+-":
            return atom() if t == "+" else -atom()
        return v.get(int(t[1:]), 0.0) if t[0] == "$" else float(t)

    def mul():
        nonlocal pos
        r = atom()
        while pos < len(toks) and toks[pos] in "xX/":
            t = toks[pos]
            pos += 1
            q = atom()
            r = r / q if t == "/" and q else r * q if t != "/" else 0.0
        return r

    def add():
        nonlocal pos
        r = mul()
        while pos < len(toks) and toks[pos] in "+-":
            t = toks[pos]
            pos += 1
            q = mul()
            r = r + q if t == "+" else r - q
        return r
    return add() if toks else 0.0


def _circle(x, y, d):
    return Point(x, y).buffer(d / 2, SEGS) if d > 0 else Polygon()


def _ngon(x, y, d, n, rot):
    n = max(3, int(round(n)))
    return Polygon([(x + d / 2 * math.cos(math.radians(rot) + 2 * math.pi * k / n),
                     y + d / 2 * math.sin(math.radians(rot) + 2 * math.pi * k / n)) for k in range(n)])


def _macro(body: list[str], args: list[float], k: float):
    """Hình của 1 macro, đơn vị mm."""
    v = {i + 1: a for i, a in enumerate(args)}
    solid = Polygon()
    for st in body:
        if not st or st[0] == "0":
            continue
        if st[0] == "$":
            name, _, expr = st.partition("=")
            v[int(name[1:])] = _calc(expr, v)
            continue
        p = [_calc(e, v) for e in st.split(",")]
        code, p = int(p[0]), p[1:]
        try:
            on, rot, g = True, 0.0, None
            if code == 1:
                on, g, rot = p[0], _circle(p[2], p[3], p[1]), p[4] if len(p) > 4 else 0.0
            elif code in (2, 20):
                on, rot = p[0], p[6] if len(p) > 6 else 0.0
                g = LineString([(p[2], p[3]), (p[4], p[5])]).buffer(p[1] / 2, cap_style=2)
            elif code == 21:
                on, rot = p[0], p[5] if len(p) > 5 else 0.0
                g = box(p[3] - p[1] / 2, p[4] - p[2] / 2, p[3] + p[1] / 2, p[4] + p[2] / 2)
            elif code == 22:
                on, rot = p[0], p[5] if len(p) > 5 else 0.0
                g = box(p[3], p[4], p[3] + p[1], p[4] + p[2])
            elif code == 4:
                n = int(p[1])
                pts = list(zip(p[2:2 + 2 * (n + 1):2], p[3:3 + 2 * (n + 1):2]))
                on, g, rot = p[0], make_valid(Polygon(pts)), p[2 + 2 * (n + 1)] if len(p) > 2 + 2 * (n + 1) else 0.0
            elif code == 5:
                on, g, rot = p[0], _ngon(p[2], p[3], p[4], p[1], 0), p[5] if len(p) > 5 else 0.0
            elif code == 7:
                g = _circle(p[0], p[1], p[2]).difference(_circle(p[0], p[1], p[3]))
                bar = box(p[0] - p[2], p[1] - p[4] / 2, p[0] + p[2], p[1] + p[4] / 2)
                g, rot = g.difference(union([bar, affinity.rotate(bar, 90, origin=(p[0], p[1]))])), p[5] if len(p) > 5 else 0
            if g is None or g.is_empty:
                continue
        except (IndexError, ValueError):
            continue
        if rot:
            g = affinity.rotate(g, rot, origin=(0, 0))
        solid = solid.union(g) if on else solid.difference(g)
    return affinity.scale(solid, k, k, origin=(0, 0)) if k != 1 else solid


# ------------------------------------------------------------------ Gerber
def _aperture(kind: str, nums: list[float], macros: dict, k: float):
    """(hình pad tâm ở gốc, bề rộng nét khi vẽ)."""
    if kind in macros:
        g = _macro(macros[kind], nums, k)
        x0, y0, x1, y1 = g.bounds if not g.is_empty else (0, 0, 0, 0)
        return g, min(x1 - x0, y1 - y0)
    n = [v * k for v in nums]
    if kind == "C":
        return _circle(0, 0, n[0] if n else 0), n[0] if n else 0.0
    w, h = (n + n)[:2] if n else (0.0, 0.0)
    if kind == "R":
        return box(-w / 2, -h / 2, w / 2, h / 2), min(w, h)
    if kind == "O":
        r, a, b = min(w, h) / 2, max(w - h, 0) / 2, max(h - w, 0) / 2
        g = LineString([(-a, -b), (a, b)]).buffer(r, SEGS) if a or b else _circle(0, 0, 2 * r)
        return g, min(w, h)
    if kind == "P":
        return _ngon(0, 0, n[0], nums[1] if len(nums) > 1 else 6, nums[2] if len(nums) > 2 else 0), n[0]
    return Polygon(), 0.0


def read_gerber(text: str, want_shapes: bool = True) -> Gerber:
    out = Gerber()
    fs = re.search(r"%FS([LTD]?)([AI]?)X(\d)(\d)Y(\d)(\d)", text)
    if not fs and "D0" not in text:
        raise ValueError(tr("Không phải file Gerber"))
    trail, rel = bool(fs) and fs.group(1) == "T", bool(fs) and fs.group(2) == "I"
    ni, nd = (int(fs.group(3)), int(fs.group(4))) if fs else (2, 4)
    k = 25.4 if re.search(r"%MOIN\*", text) or not re.search(r"%MOMM\*", text) and re.search(r"(?<!\d)G70\*", text) else 1.0
    if rel:
        out.warnings.append(tr("Gerber ghi toạ độ tương đối: chưa đọc được kiểu này"))

    def num(s: str) -> float:
        if "." in s:
            return float(s) * k
        neg, d = s.startswith("-"), s.lstrip("+-")
        if trail:
            d = d.ljust(ni + nd, "0")
        v = int(d or "0") / 10 ** nd * k
        return -v if neg else v

    macros: dict[str, list[str]] = {}
    tools: dict[int, tuple] = {}
    tool: tuple = (Polygon(), 0.0)
    layers: list[tuple[bool, list]] = [(True, [])]       # (tô hay xoá, các hình) theo thứ tự
    cur, mode, multi, op = (0.0, 0.0), 1, True, 2
    region: list | None = None
    ring: list = []
    repeat, mark = None, 0
    stroke: list = []                                    # nét đang vẽ liền với cùng 1 dao
    turn, mirror, size = 0.0, "N", 1.0

    def add(g):
        if g is not None and not g.is_empty:
            layers[-1][1].append(g)

    def end_stroke():
        if len(stroke) > 1:
            out.lines.append(LineString(stroke))
            if want_shapes and tool[1] > 0:
                add(LineString(stroke).buffer(tool[1] / 2, 6))
        stroke.clear()

    def end_ring():
        if len(ring) > 2:
            out.lines.append(LineString(ring + ring[:1]))
            region.append(make_valid(Polygon(ring)))
        ring.clear()

    def end_repeat():
        nonlocal repeat
        if repeat:
            nx, ny, dx, dy = repeat
            pol, items = layers[-1]
            base, marks = items[mark:], out.flashes[flash_mark:]
            for i in range(nx):
                for j in range(ny):
                    if i or j:
                        items += [affinity.translate(g, i * dx, j * dy) for g in base]
                        out.flashes += [(x + i * dx, y + j * dy, d) for x, y, d in marks]
            repeat = None

    flash_mark = 0
    for tok in re.finditer(r"%([^%]*)%|([^%*]*)\*", text):
        if tok.group(1) is not None:                     # lệnh mở rộng
            block = tok.group(1).strip()
            if block.startswith("AM"):
                name, *body = [re.sub(r"\s+", "", s) for s in block[2:].split("*")]
                macros[name] = body
                continue
            for cmd in (re.sub(r"\s+", "", s) for s in block.split("*")):
                if cmd.startswith("ADD"):
                    m = re.match(r"ADD(\d+)([^,]+),?(.*)", cmd)
                    if m:
                        nums = [float(v) for v in re.split(r"[Xx]", m.group(3)) if v]
                        tools[int(m.group(1))] = _aperture(m.group(2), nums, macros, k)
                elif cmd.startswith("LP"):
                    end_stroke()
                    dark = cmd[2:3] != "C"
                    if dark != layers[-1][0]:
                        layers.append((dark, []))
                elif cmd.startswith("LR"):
                    turn = float(cmd[2:] or 0)
                elif cmd.startswith("LM"):
                    mirror = cmd[2:] or "N"
                elif cmd.startswith("LS"):
                    size = float(cmd[2:] or 1)
                elif cmd.startswith("AB"):
                    out.warnings.append(tr("Gerber có khối pad (%AB) chưa đọc được: hình có thể thiếu"))
                elif cmd.startswith("SR"):
                    end_stroke()
                    end_repeat()
                    m = re.match(r"SRX(\d+)Y(\d+)I([-\d.]+)J([-\d.]+)", cmd)
                    if m and (int(m.group(1)) > 1 or int(m.group(2)) > 1):
                        repeat = (int(m.group(1)), int(m.group(2)), float(m.group(3)) * k, float(m.group(4)) * k)
                        layers.append((layers[-1][0], []))
                        mark, flash_mark = 0, len(out.flashes)
            continue
        t = re.sub(r"\s+", "", tok.group(2))
        if not t or t.startswith("G04") or t.startswith("G4"):
            continue
        m = re.match(r"(?:G54)?D(\d+)$", t)
        if m and int(m.group(1)) >= 10:
            end_stroke()
            tool = tools.get(int(m.group(1)), (Polygon(), 0.0))
            continue
        for g in re.findall(r"G0*(\d+)", t):
            g = int(g)
            if g in (1, 2, 3):
                mode = g
            elif g in (74, 75):
                multi = g == 75
            elif g == 36:
                end_stroke()
                region = []
            elif g == 37:
                if region is not None:
                    end_ring()
                    for g2 in region:
                        add(g2)
                region = None
        d = re.search(r"D0*([123])$", t)
        xy = {a: num(b) for a, b in re.findall(r"([XYIJ])([+-]?[\d.]+)", t)}
        if d:
            op = int(d.group(1))
        elif "X" not in xy and "Y" not in xy:
            continue
        new = (xy.get("X", cur[0]), xy.get("Y", cur[1]))
        if op == 2:
            end_stroke()
            if region is not None:
                end_ring()
        elif op == 1:
            if mode == 1:
                pts = [new] if new != cur else []
            else:
                pts = _arc(cur, new, xy.get("I", 0.0), xy.get("J", 0.0), mode == 3, multi)
            if region is not None:
                if not ring:
                    ring.append(cur)
                ring += pts
            elif pts:
                if not stroke:
                    stroke.append(cur)
                stroke += pts
            elif not stroke and want_shapes and tool[1] > 0:      # nét dài 0 = 1 chấm tròn
                add(_circle(*new, tool[1]))
        elif op == 3:
            end_stroke()
            g = tool[0]
            out.flashes.append((*new, tool[1]))
            if want_shapes and not g.is_empty:
                if size != 1:
                    g = affinity.scale(g, size, size, origin=(0, 0))
                if mirror != "N":
                    g = affinity.scale(g, -1 if "X" in mirror else 1, -1 if "Y" in mirror else 1, origin=(0, 0))
                if turn:
                    g = affinity.rotate(g, turn, origin=(0, 0))
                add(affinity.translate(g, *new))
        cur = new
    end_stroke()
    end_repeat()
    if want_shapes:
        solid = Polygon()
        for dark, items in layers:
            if items:
                solid = solid.union(union(items)) if dark else solid.difference(union(items))
        out.shapes = polygons(solid)
    return out


def _arc(a, b, i, j, ccw, multi):
    if multi:
        return arc_points(a, b, (a[0] + i, a[1] + j), ccw)
    best = None                                          # G74: I / J không dấu, chọn tâm khớp bán kính, cung ≤ 90°
    for si in (1, -1):
        for sj in (1, -1):
            c = (a[0] + si * abs(i), a[1] + sj * abs(j))
            err = abs(math.dist(c, a) - math.dist(c, b))
            a0, a1 = math.atan2(a[1] - c[1], a[0] - c[0]), math.atan2(b[1] - c[1], b[0] - c[0])
            sweep = (a1 - a0 if ccw else a0 - a1) % (2 * math.pi)
            if sweep <= math.pi / 2 + 1e-3 and (best is None or err < best[0]):
                best = (err, c)
    return arc_points(a, b, best[1], ccw) if best else [b]


def outline_from(lines: list) -> Polygon:
    """Viền ngoài của panel từ các nét của lớp viền. Trong lớp này còn có viền từng bo, khe phay, lỗ: gộp mọi ô kín rồi
    lấy viền ngoài cùng của mảng lớn nhất. Không có vòng kín nào -> Polygon rỗng."""
    lines = [ln for ln in lines if ln.length > 1e-6]
    if not lines:
        return Polygon()
    for snap in (0.001, SNAP / 2, SNAP, 4 * SNAP):
        # làm tròn toạ độ về lưới: 2 đầu nét hở vài phần trăm mm vẫn chập vào nhau
        net = union([g for g in (set_precision(ln, snap) for ln in lines) if not g.is_empty])
        cells = [p for p in polygonize(net) if p.area > 1]
        if cells:
            best = max(polygons(union(cells)), key=lambda p: p.area)
            span = MultiPoint([p for ln in lines for p in ln.coords]).envelope
            if best.envelope.area > 0.5 * span.area:
                return Polygon(best.exterior).simplify(ARC_SAG)
    return Polygon()


# ------------------------------------------------------------------ khoan (Excellon)
def read_drill(text: str, plated: bool | None = None) -> list[Hole]:
    if is_gerber(text):                                  # khoan ghi theo kiểu Gerber X2: mỗi pad chớp là 1 lỗ
        return [Hole(_circle(x, y, d), d, plated) for x, y, d in read_gerber(text).flashes if d > 0]
    head, _, body = re.split(r"(^\s*(?:%|M95)\s*$)", text, maxsplit=1, flags=re.M) if re.search(
        r"^\s*(?:%|M95)\s*$", text, re.M) else (text, "", text)
    k = 1.0 if re.search(r"^\s*(?:METRIC|M71)", head, re.M) else 25.4
    fmt = re.search(r"FILE_FORMAT=(\d):(\d)", text) or re.search(r"^\s*(?:METRIC|INCH).*?,(0+)\.(0+)", head, re.M)
    ni, nd = (3, 3) if k == 1.0 else (2, 4)
    if fmt:
        ni, nd = (int(fmt.group(1)), int(fmt.group(2))) if fmt.group(1).isdigit() and len(fmt.group(1)) == 1 and \
            "FILE" in fmt.group(0) else (len(fmt.group(1)), len(fmt.group(2)))
    lead = bool(re.search(r"^\s*(?:METRIC|INCH)\s*,\s*LZ", head, re.M))      # LZ: giữ số 0 đầu, bỏ số 0 cuối

    def num(s: str) -> float:
        if "." in s:
            return float(s) * k
        neg, d = s.startswith("-"), s.lstrip("+-")
        if lead:
            d = d.ljust(ni + nd, "0")
        v = int(d or "0") / 10 ** nd * k
        return -v if neg else v

    size = {int(a): float(b) * k for a, b in re.findall(r"^\s*T0*(\d+)[^\n;]*?C([\d.]+)", text, re.M)}
    out, d, cur, rout, down = [], 0.0, (0.0, 0.0), None, False
    for ln in body.splitlines():
        ln = ln.split(";")[0].strip()
        t = re.match(r"T0*(\d+)", ln)
        if t:
            d = size.get(int(t.group(1)), 0.0)
            continue
        if ln in ("M15", "M16", "M17"):
            down, rout = ln == "M15", cur if ln == "M15" else None
            continue
        g = re.match(r"G0*(\d+)", ln)
        code = int(g.group(1)) if g else None
        parts = ln.split("G85")
        pts = []
        for p in parts:
            v = dict(re.findall(r"([XY])([+-]?[\d.]+)", p))
            if v:
                cur = (num(v["X"]) if "X" in v else cur[0], num(v["Y"]) if "Y" in v else cur[1])
                pts.append(cur)
        if not pts or d <= 0:
            continue
        if len(pts) == 2:                                # rãnh: khoan chạy từ điểm này tới điểm kia
            out.append(Hole(LineString(pts).buffer(d / 2, SEGS), d, plated))
        elif down and code in (1, 2, 3) and rout:
            out.append(Hole(LineString([rout, pts[0]]).buffer(d / 2, SEGS) if rout != pts[0] else _circle(*pts[0], d), d, plated))
            rout = pts[0]
        elif code != 0 and not down:
            out.append(Hole(_circle(*pts[0], d), d, plated))
    return out
