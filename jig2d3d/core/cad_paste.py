"""Đưa nét vẽ từ AutoCAD vào sketch của cửa sổ Thiết kế 3D, giữ đúng vị trí so với gốc UCS.

Ctrl+C trong AutoCAD: AutoCAD ghi phần đã chọn ra 1 file DWG tạm (toạ độ WCS) rồi để đường dẫn file đó trong clipboard
(định dạng 'AutoCAD.r24'… tuỳ đời). DWG được đổi sang DXF bằng `accoreconsole.exe` có sẵn trong bộ cài AutoCAD (chạy ngầm).
File đó KHÔNG ghi UCS (đã kiểm: DXFOUT chọn đối tượng cũng để UCSORG = 0), nên UCS được hỏi thẳng AutoCAD đang mở qua COM
(chỉ đọc biến hệ thống), rồi mọi nét được quy đổi: gốc UCS -> gốc sketch, trục X / Y của UCS -> trục ngang / dọc sketch."""
from __future__ import annotations

import glob
import logging
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import ezdxf
import numpy as np
from ezdxf import recover
from ezdxf.math import Matrix44

from . import sketch_geo as sk
from .sketch_geo import SketchError

LOG = logging.getLogger("jig2d3d")
CONVERT_SECONDS = 90
FLAT = 0.01                                    # mm – sai lệch khi chia spline thành đoạn thẳng
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CLIP_NAME = re.compile(r"AutoCAD\.r\d+", re.I)


@dataclass(frozen=True)
class Ucs:
    """Hệ toạ độ người dùng của AutoCAD, tính trong WCS."""
    org: tuple = (0.0, 0.0, 0.0)
    x: tuple = (1.0, 0.0, 0.0)
    y: tuple = (0.0, 1.0, 0.0)

    def matrix(self) -> Matrix44:
        """WCS -> UCS."""
        x = np.array(self.x, float) / np.linalg.norm(self.x)
        y = np.array(self.y, float) - x * float(x @ np.array(self.y, float))
        y /= np.linalg.norm(y)
        r = np.array([x, y, np.cross(x, y)])
        t = -r @ np.array(self.org, float)
        return Matrix44([*r[:, 0], 0, *r[:, 1], 0, *r[:, 2], 0, *t, 1])


@dataclass
class Imported:
    curves: list = field(default_factory=list)      # [(nét đơn, là nét phụ / đường tâm)]
    skipped: dict = field(default_factory=dict)     # loại đối tượng không lấy được -> số lượng
    ucs: Ucs | None = None                          # None: không hỏi được AutoCAD, đang tính theo WCS


def read_file(path: str, ucs: Ucs | None = None) -> Imported:
    """Đọc nét của file DXF hoặc DWG."""
    if path.lower().endswith(".dwg"):
        with tempfile.TemporaryDirectory(prefix="jig2d3d_") as folder:
            return read_dxf(dwg_to_dxf(path, folder), ucs)
    return read_dxf(path, ucs)


def read_dxf(path: str, ucs: Ucs | None = None) -> Imported:
    """ucs None: lấy UCS ghi trong đầu file DXF (lúc lưu bản vẽ đang dùng UCS nào)."""
    try:
        try:
            doc = ezdxf.readfile(path)
        except (ezdxf.DXFStructureError, UnicodeDecodeError):
            doc, _ = recover.readfile(path)
    except (OSError, ezdxf.DXFError) as e:
        raise SketchError("Không đọc được file DXF.") from e
    return from_doc(doc, ucs or header_ucs(doc))


def header_ucs(doc) -> Ucs:
    get = lambda k, d: tuple(float(v) for v in doc.header.get(k, d))  # noqa: E731
    ucs = Ucs(get("$UCSORG", (0, 0, 0)), get("$UCSXDIR", (1, 0, 0)), get("$UCSYDIR", (0, 1, 0)))
    return ucs if np.linalg.norm(np.cross(ucs.x, ucs.y)) > 0.5 else Ucs()


def from_doc(doc, ucs: Ucs | None = None) -> Imported:
    out = Imported(ucs=ucs)
    m = (ucs or Ucs()).matrix()
    hidden = {la.dxf.name.lower() for la in doc.layers if la.is_off() or la.is_frozen()}
    for e in doc.modelspace():
        _collect(e, out, hidden, 0, m, doc)
    return out


def _is_axis(e, doc) -> bool:
    """Nét tâm (linetype CENTER…, đặt riêng hoặc theo layer) -> đường tâm, không tính vào biên dạng."""
    lt = str(e.dxf.get("linetype", "BYLAYER"))
    if lt.upper() == "BYLAYER":
        try:
            lt = str(doc.layers.get(e.dxf.get("layer", "0")).dxf.linetype)
        except (ezdxf.DXFError, AttributeError):
            return False
    return any(w in lt.upper() for w in ("CENTER", "DASHDOT", "ACAD_ISO04", "ACAD_ISO10"))


def _collect(e, out: Imported, hidden: set, depth: int, m, doc):
    if str(e.dxf.get("layer", "0")).lower() in hidden or e.dxf.get("invisible", 0):
        return
    kind = e.dxftype()
    try:
        if kind == "INSERT" and depth < 12:
            for one in (e.multi_insert() if e.mcount > 1 else (e,)):
                for sub in one.virtual_entities():
                    _collect(sub, out, hidden, depth + 1, m, doc)
            return
        axis = _is_axis(e, doc)
        e.transform(m)
        got = _curve(e, kind)
    except (ValueError, ArithmeticError, AttributeError, NotImplementedError, ezdxf.DXFError):
        LOG.warning("Không đọc được nét %s khi nhập bản vẽ", kind, exc_info=True)
        got = None
    if got is None:
        out.skipped[kind] = out.skipped.get(kind, 0) + 1
    else:
        out.curves += [(_neat(p), axis) for c in got if _usable(c) for p in sk.split(c)]


def _neat(c):
    """Bỏ sai số 1e-14 do xoay UCS: 10.000000000000028 -> 10."""
    return tuple(tuple(round(v, 9) + 0.0 for v in x) if isinstance(x, tuple) else round(x, 12) if isinstance(x, float) else x
                 for x in c)


def _usable(c) -> bool:
    ps = sk.prims(c)
    pts = [sk.at(p, t) for p in ps for t in (0, 1)]
    return bool(ps) and all(math.isfinite(v) for p in pts for v in p) and sum(map(sk.length, ps)) > 1e-6


def _curve(e, kind: str):
    """Đối tượng DXF -> các nét; loại không phải nét -> None."""
    if kind == "LINE":
        return [("L", sk.P(*e.dxf.start.vec2), sk.P(*e.dxf.end.vec2))]
    if kind in ("CIRCLE", "ARC") and abs(abs(e.dxf.extrusion.z) - 1) < 1e-9:
        c = e.ocs().to_wcs(e.dxf.center)
        r = float(e.dxf.radius)
        if kind == "CIRCLE":
            return [("C", sk.P(c.x, c.y), r)]
        a, b = math.radians(e.dxf.start_angle), math.radians(e.dxf.end_angle)
        if e.dxf.extrusion.z < 0:                     # cung bị lật (MIRROR trong CAD đời cũ)
            a, b = math.pi - b, math.pi - a
        return [("A", sk.P(c.x, c.y), r, a % sk.TAU, (b - a) % sk.TAU or sk.TAU)]
    if kind == "LWPOLYLINE" and abs(abs(e.dxf.extrusion.z) - 1) < 1e-9:
        s = 1 if e.dxf.extrusion.z > 0 else -1
        return [_poly([(x * s, y, b * s) for x, y, b in e.get_points("xyb")], e.closed)]
    if kind == "POLYLINE" and e.is_2d_polyline and abs(abs(e.dxf.extrusion.z) - 1) < 1e-9:
        s = 1 if e.dxf.extrusion.z > 0 else -1
        return [_poly([(v.dxf.location.x * s, v.dxf.location.y, v.dxf.get("bulge", 0.0) * s) for v in e.vertices
                       if not v.dxf.get("flags", 0) & 16], e.is_closed)]
    if kind in ("SPLINE", "ELLIPSE", "POLYLINE", "LWPOLYLINE", "CIRCLE", "ARC"):
        from ezdxf.path import make_path
        if kind == "ELLIPSE" and abs(abs(e.dxf.extrusion.z) - 1) < 1e-9 and \
                abs(e.dxf.end_param - e.dxf.start_param - sk.TAU) < 1e-9:
            m = e.dxf.major_axis
            return [sk.ellipse(sk.P(*e.dxf.center.vec2), (m.x, m.y), e.dxf.ratio)]
        if kind == "POLYLINE" and not (e.is_2d_polyline or e.is_3d_polyline):
            return None
        pts = [(float(p.x), float(p.y), 0.0) for p in make_path(e).flattening(FLAT)]
        closed = len(pts) > 3 and sk.dist(pts[0], pts[-1]) < 1e-6
        return [_poly(pts[:-1] if closed else pts, closed)]
    return None


def _poly(v: list, closed: bool):
    clean = []
    for x, y, b in v:                                  # đỉnh trùng: giữ bulge của đỉnh sau
        if clean and sk.dist(clean[-1], (x, y)) < 1e-9:
            clean.pop()
        clean.append((float(x), float(y), float(b)))
    if closed and len(clean) > 1 and sk.dist(clean[0], clean[-1]) < 1e-9:
        clean.pop()
    if not closed:                                     # vẽ khép kín bằng tay mà không dùng Close
        if len(clean) > 3 and sk.dist(clean[0], clean[-1]) < 1e-6:
            clean.pop()
            closed = True
    if len(clean) < 2:
        raise ValueError("polyline")
    return ("W", tuple(clean), bool(closed))


# ------------------------------------------------------------------ DWG
def find_console() -> str | None:
    """accoreconsole.exe của bản AutoCAD mới nhất trên máy."""
    found = []
    for root in {os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramW6432", r"C:\Program Files")}:
        found += glob.glob(os.path.join(root, "Autodesk", "AutoCAD*", "accoreconsole.exe"))
    found += _registry_consoles()
    return max(found, key=lambda p: ([int(n) for n in re.findall(r"\d{4}", p)] or [0])[-1], default=None)


def _registry_consoles() -> list[str]:
    """AutoCAD cài ở ổ khác: hỏi Registry."""
    try:
        import winreg
    except ImportError:
        return []
    out = []
    base = r"SOFTWARE\Autodesk\AutoCAD"

    def subs(key):
        k = 0
        while True:
            try:
                yield winreg.EnumKey(key, k)
            except OSError:
                return
            k += 1
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as top:
            for ver in subs(top):
                with winreg.OpenKey(top, ver) as v:
                    for prod in subs(v):
                        try:
                            with winreg.OpenKey(v, prod) as p:
                                exe = os.path.join(winreg.QueryValueEx(p, "AcadLocation")[0], "accoreconsole.exe")
                                if os.path.isfile(exe):
                                    out.append(exe)
                        except OSError:
                            continue
    except OSError:
        pass
    return out


def dwg_to_dxf(path: str, folder: str, console: str | None = None) -> str:
    """Đổi DWG sang DXF trong `folder` bằng AutoCAD chạy ngầm."""
    console = console or find_console()
    if console is None:
        raise SketchError("Không tìm thấy AutoCAD trên máy này để đọc DWG. Hãy lưu bản vẽ thành DXF rồi bấm Nhập DXF.")
    src, out = (os.path.join(folder, n) for n in ("nguon.dwg", "ra.dxf"))
    try:
        shutil.copyfile(path, src)                     # làm trên bản chép: file gốc có thể đang mở trong AutoCAD
    except OSError as e:
        raise SketchError("Không đọc được file DWG.") from e
    # đưa lệnh qua stdin (qua /s có khi treo); không đụng FILEDIA vì biến đó lưu chung với AutoCAD của người dùng
    keys = "_.DXFOUT\r\nra.dxf\r\n16\r\n_.QUIT\r\n_Y\r\n"
    try:
        subprocess.run([console, "/i", src], cwd=folder, timeout=CONVERT_SECONDS, input=keys.encode("ascii"),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        raise SketchError("AutoCAD chạy ngầm bị lỗi khi đổi DWG sang DXF. Hãy lưu bản vẽ thành DXF rồi bấm Nhập DXF.") from e
    if not os.path.isfile(out):
        raise SketchError("AutoCAD chạy ngầm bị lỗi khi đổi DWG sang DXF. Hãy lưu bản vẽ thành DXF rồi bấm Nhập DXF.")
    return out


# ------------------------------------------------------------------ clipboard
def clip_path(data: bytes) -> str | None:
    """Đường dẫn DWG tạm trong dữ liệu clipboard của AutoCAD (chuỗi UTF-16 đầu tiên, có ổ đĩa và đuôi .dwg)."""
    text = data[:len(data) // 2 * 2].decode("utf-16-le", "ignore")
    first = text.split("\0", 1)[0]
    if first.lower().endswith((".dwg", ".dxf")) or os.path.isfile(first):
        return first
    m = re.search(r"(?:[A-Za-z]:\\|\\\\)[^\0<>|\"*?]+?\.dwg", text, re.I)
    return m[0] if m else None


def has_clip(formats) -> bool:
    return any(CLIP_NAME.search(n) for n in formats)


def read_clip(formats: dict) -> Imported | None:
    """formats: tên định dạng clipboard -> dữ liệu. Không phải thứ chép từ AutoCAD -> None."""
    for name, data in formats.items():
        if CLIP_NAME.search(name):
            path = clip_path(data)
            if path is None or not os.path.isfile(path):
                raise SketchError("Không thấy dữ liệu AutoCAD vừa chép. Hãy bấm Ctrl+C lại trong AutoCAD rồi dán.")
            with ThreadPoolExecutor(1) as pool, tempfile.TemporaryDirectory(prefix="jig2d3d_") as folder:
                asked = pool.submit(live_ucs)                   # hỏi UCS trong lúc đổi file
                dxf = dwg_to_dxf(path, folder) if path.lower().endswith(".dwg") else path
                ucs = asked.result()
                got = read_dxf(dxf, ucs or Ucs())
            got.ucs = ucs
            return got
    return None


# ------------------------------------------------------------------ UCS của AutoCAD đang mở
_ASK_UCS = r"""
$ErrorActionPreference = 'Stop'
$inv = [Globalization.CultureInfo]::InvariantCulture
$app = [Runtime.InteropServices.Marshal]::GetActiveObject('AutoCAD.Application')
$doc = [__ComObject].InvokeMember('ActiveDocument', [Reflection.BindingFlags]::GetProperty, $null, $app, $null)
$rows = foreach ($n in 'UCSORG', 'UCSXDIR', 'UCSYDIR') {
  $v = [__ComObject].InvokeMember('GetVariable', [Reflection.BindingFlags]::InvokeMethod, $null, $doc, @($n))
  '[' + (($v | ForEach-Object { ([double]$_).ToString('R', $inv) }) -join ',') + ']'
}
'[' + ($rows -join ',') + ']'
"""


def live_ucs() -> Ucs | None:
    """UCS của bản vẽ đang mở trong AutoCAD (chỉ đọc). Không hỏi được (AutoCAD đã đóng, chạy quyền khác…) -> None."""
    if os.name != "nt":
        return None
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _ASK_UCS], timeout=20,
                           stdin=subprocess.DEVNULL, capture_output=True, creationflags=_NO_WINDOW)
        return parse_ucs(r.stdout.decode("ascii", "ignore")) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def parse_ucs(text: str) -> Ucs | None:
    try:
        rows = json.loads(text.strip())
        ucs = Ucs(*(tuple(float(v) for v in row) for row in rows))
        if any(len(v) != 3 for v in (ucs.org, ucs.x, ucs.y)) or np.linalg.norm(np.cross(ucs.x, ucs.y)) < 0.5:
            return None
        return ucs
    except (ValueError, TypeError):
        return None
