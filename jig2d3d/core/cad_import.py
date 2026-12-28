"""Đưa nét vẽ từ AutoCAD sang môi trường thiết kế 3D: mở file DXF / DWG, hoặc dán thẳng thứ vừa Ctrl+C trong AutoCAD.

Ctrl+C trong AutoCAD: AutoCAD ghi phần đã chọn ra 1 file DWG tạm rồi để đường dẫn file đó trong clipboard (định dạng
'AutoCAD.r24', 'AutoCAD.r25'… tuỳ đời). DWG được đổi sang DXF bằng `accoreconsole.exe` có sẵn trong bộ cài AutoCAD (chạy
ngầm, không mở cửa sổ), nên máy phải cài AutoCAD."""
from __future__ import annotations

import glob
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

import ezdxf
import numpy as np
from ezdxf import recover

from . import sketch as sk
from .sketch import SketchError

LOG = logging.getLogger("jig2d3d")
CONVERT_SECONDS = 90
FLAT = 0.01                                    # mm – sai lệch khi chia spline thành đoạn thẳng
CLIP_NAME = re.compile(r"AutoCAD\.r\d+", re.I)


@dataclass
class Imported:
    curves: list = field(default_factory=list)
    base: tuple = (0.0, 0.0)                   # điểm gốc khi dán
    skipped: dict = field(default_factory=dict)     # loại đối tượng không lấy được -> số lượng


def read_file(path: str) -> Imported:
    """Đọc nét của file DXF hoặc DWG."""
    if path.lower().endswith(".dwg"):
        with tempfile.TemporaryDirectory(prefix="jig2d3d_") as folder:
            return read_dxf(dwg_to_dxf(path, folder))
    return read_dxf(path)


def read_dxf(path: str) -> Imported:
    try:
        doc = ezdxf.readfile(path)
    except ezdxf.DXFStructureError:
        try:
            doc, _ = recover.readfile(path)
        except ezdxf.DXFError as e:
            raise SketchError("Không đọc được file DXF.") from e
    except UnicodeDecodeError:
        doc, _ = recover.readfile(path)
    except OSError as e:
        raise SketchError("Không đọc được file DXF.") from e
    return from_doc(doc)


def from_doc(doc) -> Imported:
    out = Imported()
    hidden = {la.dxf.name.lower() for la in doc.layers if la.is_off() or la.is_frozen()}
    for e in doc.modelspace():
        _collect(e, out, hidden, 0)
    if not out.curves:
        return out
    lo, hi = sk.bbox(out.curves)
    # Ctrl+Shift+C ghi điểm gốc người dùng chọn vào INSBASE; Ctrl+C thường thì lấy góc trái-dưới như AutoCAD
    base = np.array(tuple(doc.header.get("$INSBASE", (0, 0, 0)))[:2], float)
    size = max(float((hi - lo).max()), 1.0)
    chosen = bool(np.any(base)) and bool((base >= lo - size).all() and (base <= hi + size).all())
    out.base = sk.P(*(base if chosen else lo))
    return out


def _collect(e, out: Imported, hidden: set, depth: int):
    if str(e.dxf.get("layer", "0")).lower() in hidden or e.dxf.get("invisible", 0):
        return
    kind = e.dxftype()
    try:
        if kind == "INSERT" and depth < 12:
            for one in (e.multi_insert() if e.mcount > 1 else (e,)):
                for sub in one.virtual_entities():
                    _collect(sub, out, hidden, depth + 1)
            return
        got = _curve(e, kind)
    except (ValueError, ArithmeticError, AttributeError, ezdxf.DXFError):
        LOG.warning("Không đọc được nét %s khi nhập bản vẽ", kind, exc_info=True)
        got = None
    if got is None:
        out.skipped[kind] = out.skipped.get(kind, 0) + 1
    else:
        out.curves += [c for c in got if _usable(c)]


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
    src, out, scr = (os.path.join(folder, n) for n in ("nguon.dwg", "ra.dxf", "doi.scr"))
    try:
        shutil.copyfile(path, src)                     # làm trên bản chép: file gốc có thể đang mở trong AutoCAD
    except OSError as e:
        raise SketchError("Không đọc được file DWG.") from e
    target = out.replace("\\", "/")
    with open(scr, "w", encoding="mbcs" if os.name == "nt" else "utf-8") as fh:
        fh.write('(setvar "FILEDIA" 0)\n(command "_.DXFOUT" "%s" "16")\n' % target)
    try:
        subprocess.run([console, "/i", src, "/s", scr], cwd=folder, timeout=CONVERT_SECONDS, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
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


def read_clip(formats: dict) -> Imported | None:
    """formats: tên định dạng clipboard -> dữ liệu. Không phải thứ chép từ AutoCAD -> None."""
    for name, data in formats.items():
        if CLIP_NAME.search(name):
            path = clip_path(data)
            if path is None or not os.path.isfile(path):
                raise SketchError("Không thấy dữ liệu AutoCAD vừa chép. Hãy bấm Ctrl+C lại trong AutoCAD rồi dán.")
            return read_file(path)
    return None
