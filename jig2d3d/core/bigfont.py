"""Đọc font SHX "bigfont" của AutoCAD (chữ Trung: fangsongII.shx, gbcbig.shx…) thành nét đơn.

ezdxf không đọc được loại font này nên chữ Trung trong TEXT/MTEXT bị mất khi khắc.
Đọc cả font SHX "unifont" tự chế (vd romans_vn.shx có thêm chữ Việt) mà ezdxf không có font TTF tương ứng.
Toạ độ trả về theo đơn vị của font; `BigFont.ref` cho biết mép dưới / mép trên của một chữ Hán
điển hình để căn ngang với chữ Latin.
"""
from __future__ import annotations

import glob
import math
import os
import struct
from functools import lru_cache

from ezdxf.fonts import fonts

HEADER = b"AutoCAD-86 bigfont"
UNI_HEADER = b"AutoCAD-86 unifont 1.0\r\n\x1a"
ENCODING = ("gbk", "big5")      # mã chữ trong font tiếng Trung
_REF_CHARS = "国圆团园固图"       # chữ có khung bao trọn ô chữ
_DIRS = [(1, 0), (1, .5), (1, 1), (.5, 1), (0, 1), (-.5, 1), (-1, 1), (-1, .5),
         (-1, 0), (-1, -.5), (-1, -1), (-.5, -1), (0, -1), (.5, -1), (1, -1), (1, -.5)]


def _s8(v: int) -> int:
    return v - 256 if v > 127 else v


class BigFont:
    wide = False        # unifont: số hiệu shape con dài 2 byte

    def __init__(self, data: bytes):
        if not data.startswith(HEADER):
            raise ValueError("không phải font bigfont")
        i = data.index(b"\x1a") + 1
        _, count, ranges = struct.unpack_from("<HHH", data, i)
        i += 6 + ranges * 4
        self._shapes: dict[int, bytes] = {}
        for k in range(count):
            code, size, off = struct.unpack_from("<HHI", data, i + k * 8)
            if size:
                rec = data[off:off + size]
                self._shapes[code] = rec[rec.find(b"\0") + 1:]     # bỏ tên shape
        info = self._shapes.get(0, b"")
        # font mở rộng: cao, 0, kiểu, rộng; font thường: trên, dưới, kiểu
        self.height = info[0] if info else 1
        self.width = info[3] if len(info) >= 5 and info[1] == 0 else self.height
        self._cache: dict[int, tuple] = {}      # mã -> (các nét, bước sang chữ sau)
        ys = [y for c in _REF_CHARS for s in self.strokes(c) or [] for _, y in s]
        self.ref = (min(ys), max(ys)) if ys else (0.0, float(self.height))

    def strokes(self, char: str) -> list[list[tuple[float, float]]] | None:
        """Các nét của 1 chữ, gốc ở điểm bắt đầu chữ. None nếu font không có chữ này."""
        found = self._glyph(char)
        return found[0] if found else None

    def advance(self, char: str) -> float:
        """Khoảng cách tới chữ sau: điểm bút dừng lại sau khi vẽ (thường rộng hơn ô chữ)."""
        found = self._glyph(char)
        return found[1] if found and found[1] > 0 else float(self.width)

    def _cached(self, code: int) -> tuple[list, float]:
        if code not in self._cache:
            out: list = []
            end_x, _ = self._run(code, 0.0, 0.0, 1.0, 1.0, out, 0)
            self._cache[code] = ([s for s in out if len(s) > 1], end_x)
        return self._cache[code]

    def _glyph(self, char: str) -> tuple[list, float] | None:
        for enc in ENCODING:
            try:
                raw = char.encode(enc)
            except UnicodeEncodeError:
                continue
            if len(raw) != 2:
                continue
            for code in (raw[0] << 8 | raw[1], raw[1] << 8 | raw[0]):
                if code in self._shapes:
                    return self._cached(code)
        return None

    def _run(self, code, x, y, sx, sy, out, depth):
        """Chạy lệnh vẽ của shape `code` từ (x, y) với tỉ lệ (sx, sy); trả về điểm cuối."""
        d = self._shapes.get(code, b"")
        n = len(d)
        i = 0
        scale = 1.0
        pen = True
        cur: list | None = None
        stack: list = []
        skip = False

        def byte():
            nonlocal i
            v = d[i] if i < n else 0
            i += 1
            return v

        def move(nx, ny):
            nonlocal x, y, cur
            if pen:
                if cur is None:
                    cur = [(x, y)]
                    out.append(cur)
                cur.append((nx, ny))
            else:
                cur = None
            x, y = nx, ny

        def arc(cx, cy, r, a0, sweep):
            steps = max(2, int(abs(sweep) / (math.pi / 12)) + 1)
            for k in range(1, steps + 1):
                a = a0 + sweep * k / steps
                move(cx + r * math.cos(a) * scale * sx, cy + r * math.sin(a) * scale * sy)

        def bulge(dx, dy, b):
            ex, ey = x + dx * scale * sx, y + dy * scale * sy
            chord = math.hypot(dx, dy)
            if not b or not chord:
                move(ex, ey)
                return
            theta = 4 * math.atan(b / 127)
            r = chord / (2 * math.sin(theta / 2))          # có dấu theo chiều cung
            mid = math.atan2(dy, dx) + math.pi / 2
            h = r * math.cos(theta / 2)
            ux, uy = dx / 2 + h * math.cos(mid), dy / 2 + h * math.sin(mid)
            ox, oy = x, y
            a0 = math.atan2(-uy, -ux)
            arc(ox + ux * scale * sx, oy + uy * scale * sy, abs(r), a0, theta)

        def octant(r, sc, start_off=0.0, end_off=0.0):
            ccw = not sc & 0x80
            s = (sc >> 4) & 7
            c = sc & 7 or 8
            sign = 1 if ccw else -1
            a0 = sign * 0 + s * math.pi / 4 + sign * start_off
            sweep = sign * (c * math.pi / 4 - start_off - end_off)
            cx, cy = x - r * math.cos(a0) * scale * sx, y - r * math.sin(a0) * scale * sy
            arc(cx, cy, r, a0, sweep)

        while i < n:
            op = byte()
            run = not skip
            skip = False
            if op > 15:
                if run:
                    ln, (vx, vy) = op >> 4, _DIRS[op & 15]
                    move(x + vx * ln * scale * sx, y + vy * ln * scale * sy)
                continue
            if op == 0:
                break
            if op in (1, 2):
                if run:
                    pen = op == 1
                    cur = None
            elif op in (3, 4):
                v = byte() or 1
                if run:
                    scale = scale / v if op == 3 else scale * v
            elif op == 5:
                if run:
                    stack.append((x, y))
            elif op == 6:
                if run and stack:
                    x, y = stack.pop()
                    cur = None
            elif op == 7:
                num = byte()
                if self.wide:
                    num |= byte() << 8
                if num:
                    if run and depth < 6:
                        x, y = self._run(num, x, y, sx * scale, sy * scale, out, depth + 1)
                        cur = None
                else:                               # bigfont mở rộng: ghép bộ thủ vào khung chữ nhật
                    hi, lo = byte(), byte()
                    bx, by, w, h = _s8(byte()), _s8(byte()), byte(), byte()
                    if run and depth < 6:
                        self._run(hi << 8 | lo, x + bx * scale * sx, y + by * scale * sy,
                                  sx * scale * w / self.width, sy * scale * h / self.height, out, depth + 1)
                        cur = None
            elif op == 8:
                dx, dy = _s8(byte()), _s8(byte())
                if run:
                    move(x + dx * scale * sx, y + dy * scale * sy)
            elif op == 9:
                while i < n:
                    dx, dy = _s8(byte()), _s8(byte())
                    if not dx and not dy:
                        break
                    if run:
                        move(x + dx * scale * sx, y + dy * scale * sy)
            elif op == 10:
                r, sc = byte(), byte()
                if run:
                    octant(r, sc)
            elif op == 11:
                so, eo, hi, lo, sc = byte(), byte(), byte(), byte(), byte()
                if run:
                    a = so * math.pi / 4 / 256
                    b = (256 - eo) * math.pi / 4 / 256 if eo else 0.0
                    octant(hi * 256 + lo, sc, a, b)
            elif op == 12:
                dx, dy, b = _s8(byte()), _s8(byte()), _s8(byte())
                if run:
                    bulge(dx, dy, b)
            elif op == 13:
                while i < n:
                    dx, dy = _s8(byte()), _s8(byte())
                    if not dx and not dy:
                        break
                    b = _s8(byte())
                    if run:
                        bulge(dx, dy, b)
            elif op == 14:
                skip = True                         # lệnh sau chỉ dùng cho chữ viết dọc
        return x, y


class UniFont(BigFont):
    """Font SHX chữ Latin (unifont): mã shape là mã Unicode, `height` là chiều cao chữ hoa."""
    wide = True

    def __init__(self, data: bytes):
        if not data.startswith(UNI_HEADER):
            raise ValueError("không phải font unifont")
        i = len(UNI_HEADER)
        _, _, size = struct.unpack_from("<HHH", data, i)
        info = data[i + 6:i + 6 + size]
        self.height = self.width = info[info.index(0) + 1] or 1
        i += 6 + size
        self._shapes: dict[int, bytes] = {}
        while i + 4 <= len(data):
            code, size = struct.unpack_from("<HH", data, i)
            rec = data[i + 4:i + 4 + size]
            self._shapes[code] = rec[rec.find(b"\0") + 1:]
            i += 4 + size
        self._cache: dict[int, tuple] = {}

    def _glyph(self, char: str) -> tuple[list, float] | None:
        return self._cached(ord(char)) if ord(char) in self._shapes else None


def _font_dirs(extra: list[str]) -> list[str]:
    home = os.path.expanduser("~")
    dirs = list(extra) + [os.path.join(home, ".jig2d3d", "fonts"), os.path.join(home, "Documents", "FontCAD")]
    for root in ("C:/Program Files", "D:/Program Files", "D:/Autodesk"):
        dirs += sorted(glob.glob(root + "/Autodesk/*/Fonts"), reverse=True)
    return dirs


@lru_cache(maxsize=8)
def _load(path: str, mtime: float) -> BigFont | None:
    try:
        with open(path, "rb") as f:
            data = f.read()
        return UniFont(data) if data.startswith(UNI_HEADER) else BigFont(data)
    except (OSError, ValueError, IndexError, struct.error):
        return None


def find_bigfont(name: str, extra_dirs: list[str] = ()) -> BigFont | None:
    """Tìm và đọc font `name` (vd 'fangsongii.shx') cạnh bản vẽ, trong FontCAD hoặc thư mục Fonts của CAD."""
    font = _find(name, extra_dirs)
    return None if isinstance(font, UniFont) else font


def find_unifont(name: str, extra_dirs: list[str] = ()) -> UniFont | None:
    """Font chữ Latin SHX cần đọc trực tiếp: chỉ khi ezdxf không có font TTF cùng tên để thay."""
    stem = os.path.splitext(os.path.basename(name.strip()))[0].lower()
    if not stem or not name.strip().lower().endswith(".shx"):
        return None
    if os.path.basename(fonts.get_font_face(name).filename).lower().startswith(stem):
        return None             # romans.shx -> romans__.ttf: giữ cách vẽ cũ
    font = _find(name, extra_dirs)
    return font if isinstance(font, UniFont) else None


def _find(name: str, extra_dirs) -> BigFont | None:
    name = os.path.basename(name.strip())
    if not name:
        return None
    if not name.lower().endswith(".shx"):
        name += ".shx"
    for d in _font_dirs(list(extra_dirs)):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return _load(p, os.path.getmtime(p))
    return None
