"""Đọc DXF, dựng vùng gia công 2D và kiểm tra lỗi bản vẽ."""
from __future__ import annotations

from functools import lru_cache

import os
import traceback

from collections import deque
from dataclasses import dataclass, field, replace
import math

import ezdxf
import numpy as np
import shapely
from ezdxf import path as ezpath
from shapely import make_valid
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union

from .bigfont import find_bigfont, find_unifont
from .cad_text import cjk_text_paths, has_cjk
from . import ignored, light_read
from .naming_config import is_frame_block
from .curve_arcs import curve_segs, segs_points
from .rules import CLOSED_KINDS, CUT_KINDS, LayerRule, fmt, is_cnc_engrave_layer, is_gerber_layer, parse_layer

FLATTEN = 0.01      # sai số chia cung tròn (mm)
JOIN_TOL = 0.02     # khe hở được tự nối (mm)
NEAR_EDGE = 1.0     # nét layer VAT được vẽ lệch ra ngoài mép tối đa (mm), để mũi dao tù không chạm đáy vát
SPLIT_MIN, SPLIT_STEP = 0.5, 0.25     # nét vát: đoạn dài từ SPLIT_MIN mm được dò tình trạng mép mỗi SPLIT_STEP mm
RUN_OUT = 3.0       # mặt vát kéo dài quá đầu mép tối đa chừng này lần cỡ C
ENGRAVE_DEPTH = 0.1     # laser khắc chìm vào mặt phôi (mm)
ENGRAVE_WIDTH = 0.15    # bề rộng rãnh khắc của nét vẽ đơn trên layer LASER (mm)
CURVE_TYPES = {"LINE", "ARC", "CIRCLE", "ELLIPSE", "LWPOLYLINE", "POLYLINE", "SPLINE"}
# đối tượng có hình nhưng không phải nét: phần mềm không đọc được, vẽ trên layer gia công là thiếu hẳn hốc / lỗ đó
AREA_TYPES = {"REGION", "BODY", "3DSOLID", "MLINE", "SOLID", "TRACE", "3DFACE", "MPOLYGON"}


@dataclass
class Shape:
    layer: str
    pts: np.ndarray          # (N, 2)
    closed: bool
    etype: str
    handle: str = ""
    segs: list | None = None   # đoạn gốc (thẳng/cung thật) để xuất STEP

    @property
    def start(self):
        return self.pts[0]

    @property
    def end(self):
        return self.pts[-1]


@dataclass
class Issue:
    level: str               # "error" | "warning" | "info"
    message: str
    layer: str = ""
    where: tuple[float, float] | None = None
    marks: list = field(default_factory=list)  # list[np.ndarray (N,2)] để tô đỏ
    spots: list = field(default_factory=list)  # [(x, y, bán kính)] từng vị trí -> mũi tên chỉ vào
    kind: str = ""           # phân loại lỗi lắp ghép: "shape" = không dựng được hình, "hit" = chồng thể tích

    @property
    def icon(self):
        return {"error": "❌", "warning": "⚠", "info": "ℹ"}[self.level]


@dataclass
class LayerInfo:
    name: str
    color: int
    rule: LayerRule
    count: int = 0           # số nét trong phạm vi phôi
    total: int = 0           # tổng số đối tượng trên layer


def _to_xy(vs) -> np.ndarray:
    return np.array([(v.x, v.y) for v in vs], dtype=float)


VIEW_PREFIX = "HC_"      # block hình chiếu đứng do phần mềm xuất (core/asm_views.py)
# hình chiếu chỉ để xem: bỏ qua hoàn toàn khi đọc (4 tên đầu: asm_views.SIDES, cả bộ hình chiếu: multi_view.VIEWS)
LOOK_PREFIXES = ("XEM_TRUOC_", "XEM_SAU_", "XEM_TRAI_", "XEM_PHAI_", "XEM_BANG_", "XEM_TREN_", "XEM_DUOI_", "XEM_TRUC_")


def _is_frame_insert(e, kind: str = "LAPGHEP") -> bool:
    """INSERT của block có tên 'lapghep' / 'xuatbanve' (người dùng đặt cả khung thành 1 block)."""
    if e.dxftype() != "INSERT":
        return False
    if kind == "LAPGHEP":
        return is_frame_block(e.dxf.name)
    return parse_layer(e.dxf.name).kind == kind


def _nested_views(doc) -> list:
    """Block hình chiếu nằm trong block khác (người dùng gom cụm), đã đổi sang toạ độ bản vẽ."""
    holds: dict[str, bool] = {}

    def has_view(name: str, depth: int) -> bool:
        if name not in holds:
            holds[name] = False                    # chặn block tự chứa chính nó
            holds[name] = depth < 8 and any(
                e.dxftype() == "INSERT" and (e.dxf.name.upper().startswith(VIEW_PREFIX)
                                             or has_view(e.dxf.name, depth + 1))
                for e in doc.blocks.get(name) or ())
        return holds[name]

    out: list = []

    def walk(ins, depth: int):
        if not has_view(ins.dxf.name, depth):
            return
        try:
            children = [e for e in ins.virtual_entities() if e.dxftype() == "INSERT"]
        except Exception:
            return
        for c in children:
            if c.dxf.name.upper().startswith(VIEW_PREFIX):
                out.append(c)
            elif depth < 8:
                walk(c, depth + 1)

    for e in doc.modelspace().query("INSERT"):
        if not e.dxf.name.upper().startswith(VIEW_PREFIX):
            walk(e, 0)
    return out


def _entity_shapes(e, layer_override: str | None = None):
    t = e.dxftype()
    if t == "INSERT":
        if e.dxf.name.upper().startswith((VIEW_PREFIX, *LOOK_PREFIXES)):
            return                 # hình chiếu nằm trong block cụm: không phải nét gia công
        try:
            ves = list(e.virtual_entities())
        except Exception:        # block tham chiếu thiếu định nghĩa / không biến đổi được: bỏ qua
            return
        for ve in ves:
            lay = ve.dxf.layer
            yield from _entity_shapes(ve, e.dxf.layer if lay == "0" else lay)
        return
    if t not in CURVE_TYPES:
        return
    layer = layer_override or e.dxf.layer
    handle = e.dxf.get("handle", "")
    pts = _straight_points(e)
    if pts is not None:            # phần lớn bản vẽ là đoạn thẳng: lấy thẳng các đỉnh (cùng kết quả), khỏi dựng Path
        yield _straight_shape(e, t, layer, handle, pts)
        return
    else:
        try:
            p = ezpath.make_path(e)
        except Exception:
            return
        subs = list(p.sub_paths()) if p.has_sub_paths else [p]
        paths, single = [_to_xy(sp.flattening(distance=FLATTEN)) for sp in subs], not p.has_sub_paths
    for pts in paths:
        if len(pts) < 2:
            continue
        arcs = None
        if single and t in ("ELLIPSE", "SPLINE") and parse_layer(layer).kind not in ("IGNORE", "LASER"):
            arcs = curve_segs(e)            # chuỗi cung tròn: STEP ra mặt cong thật thay vì hàng trăm mặt phẳng nhỏ
            if arcs:
                pts = segs_points(arcs, FLATTEN)
        closed = bool(np.linalg.norm(pts[0] - pts[-1]) < 1e-6)
        if t == "CIRCLE" or (t in ("LWPOLYLINE", "POLYLINE")
                             and (getattr(e, "closed", False) or getattr(e, "is_closed", False))):
            closed = True
        if t == "ELLIPSE" and e.dxf.start_param == 0 and abs(e.dxf.end_param - 2 * np.pi) < 1e-9:
            closed = True
        gap = np.linalg.norm(pts[0] - pts[-1])
        if closed and gap > 0:
            # đoạn cuối là cung thì điểm cuối tính ra lệch điểm đầu cỡ 1e-15: để 2 điểm gần trùng nhau là bị báo nhầm "tự cắt nhau"
            pts = np.vstack([pts[:-1] if gap < 1e-6 and len(pts) > 3 else pts, pts[:1]])
        segs = arcs or (_native_segs(e, closed) if single else None)
        yield Shape(layer, pts, closed, t, handle, segs)


def _straight_shape(e, t: str, layer: str, handle: str, pts: np.ndarray) -> Shape:
    """Shape của LINE / LWPOLYLINE không có cung (hàng chục nghìn nét ở layer mạch in): tính bằng số Python, vì
    np.linalg.norm / hypot trên mảng 2 phần tử tốn gấp hàng chục lần."""
    (x0, y0), (x1, y1) = pts[0].tolist(), pts[-1].tolist()
    gap = math.hypot(x0 - x1, y0 - y1)
    closed = gap < 1e-6 or (t == "LWPOLYLINE" and bool(e.closed))
    if closed and gap > 1e-9:
        pts = np.vstack([pts, pts[:1]])
    if t == "LINE":
        return Shape(layer, pts, closed, t, handle, _native_segs(e, closed))
    return Shape(layer, pts, closed, t, handle, _straight_segs(pts))


def _straight_segs(pts: np.ndarray) -> list:
    q = [tuple(v) for v in pts]                  # giữ kiểu np.float64 như _ocs_segs
    return [("L", a, b) for a, b in zip(q, q[1:])]


def _light_shape(light, i: int) -> Shape:
    """Dựng lại nét đã rút khỏi file (core/light_read.py), y như _entity_shapes đọc từ ezdxf."""
    pts = light.points(i)
    (x0, y0), (x1, y1) = pts[0].tolist(), pts[-1].tolist()
    closed = bool(light.closed[i]) or math.hypot(x0 - x1, y0 - y1) < 1e-6
    return Shape(light.layer[i], pts, closed, "LWPOLYLINE", light.handle[i], _straight_segs(pts))


def _straight_points(e) -> np.ndarray | None:
    """Đỉnh của LINE / LWPOLYLINE không có cung, đúng như Path của ezdxf sẽ cho. -> None: trường hợp khác
    (cung, mặt phẳng nghiêng / lật, có đỉnh gần trùng nhau) thì để ezdxf dựng Path."""
    t = e.dxftype()
    if t == "LINE":
        a, b = e.dxf.start, e.dxf.end
        xy = [(a.x, a.y), (b.x, b.y)]
    elif t == "LWPOLYLINE" and tuple(e.dxf.get("extrusion", (0, 0, 1))) == (0, 0, 1):
        data = np.asarray(e.lwpoints.values).tolist()          # (x, y, rộng đầu, rộng cuối, bulge); nhanh hơn get_points
        if len(data) < 2 or any(v[4] for v in data):
            return None
        xy = [(v[0], v[1]) for v in data]
        if e.closed and xy[-1] != xy[0]:
            xy.append(xy[0])
    else:
        return None
    for (x0, y0), (x1, y1) in zip(xy, xy[1:]):
        if abs(x1 - x0) + abs(y1 - y0) <= 1e-6:       # ezdxf bỏ đỉnh gần trùng: để đường chung xử lý
            return None
    return np.array(xy, dtype=float)


def _native_segs(e, closed=True):
    """Đoạn thẳng / cung tròn gốc của nét kín: ('L', p0, p1), ('A', p0, pmid, p1), ('C', tâm, r)."""
    ext = e.dxf.get("extrusion", (0, 0, 1))
    if abs(abs(ext[2]) - 1) > 1e-9:
        return None
    segs = _ocs_segs(e, closed)
    # đối tượng lật gương (extrusion -Z): toạ độ riêng của nó có trục X ngược; LINE thì luôn theo toạ độ thật
    if segs is None or ext[2] > 0 or e.dxftype() == "LINE":
        return segs
    flip = lambda p: (-p[0], p[1])  # noqa: E731
    return [("C", flip(s[1]), s[2]) if s[0] == "C" else (s[0], *map(flip, s[1:])) for s in segs]


def _ocs_segs(e, closed):
    """Như `_native_segs` nhưng theo toạ độ riêng (OCS) của đối tượng."""
    from ezdxf.math import bulge_to_arc
    t = e.dxftype()
    try:
        if t == "CIRCLE":
            c = e.dxf.center
            return [("C", (c.x, c.y), float(e.dxf.radius))]
        if t == "LINE":
            a, b = e.dxf.start, e.dxf.end
            return [("L", (a.x, a.y), (b.x, b.y))]
        if t == "ARC":
            c, r = e.dxf.center, float(e.dxf.radius)
            a0, a1 = np.radians(e.dxf.start_angle), np.radians(e.dxf.end_angle)
            am = a0 + ((a1 - a0) % (2 * np.pi)) / 2
            P = lambda a: (c.x + r * np.cos(a), c.y + r * np.sin(a))  # noqa: E731
            return [("A", P(a0), P(am), P(a1))]
        if t == "LWPOLYLINE":
            pts = [(x, y, b) for x, y, b in e.get_points("xyb")]
        elif t == "POLYLINE" and e.is_2d_polyline:
            pts = [(v.dxf.location.x, v.dxf.location.y, v.dxf.get("bulge", 0)) for v in e.vertices]
        else:
            return None
    except Exception:
        return None
    if len(pts) < 2:
        return None
    if closed and np.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) > 1e-9:
        pts = pts + [(pts[0][0], pts[0][1], pts[-1][2])]
    segs = []
    for (x0, y0, b), (x1, y1, _) in zip(pts[:-1], pts[1:]):
        if np.hypot(x1 - x0, y1 - y0) < 1e-9:
            continue
        if abs(b) < 1e-9:
            segs.append(("L", (x0, y0), (x1, y1)))
        else:
            c, a0, a1, r = bulge_to_arc((x0, y0), (x1, y1), b)
            sweep = (a1 - a0) % (2 * np.pi)
            am = a0 + sweep / 2
            segs.append(("A", (x0, y0), (c.x + r * np.cos(am), c.y + r * np.sin(am)), (x1, y1)))
    return segs or None


def _chain_shapes(shapes: list[Shape], tol: float):
    """Nối các nét hở thành chuỗi (dùng chỉ mục ô không gian).

    Trả về ([(pts, segs_hoặc_None)], [opened_pts]).
    Nếu mọi nét thành phần đều giữ được đoạn gốc (thẳng/cung thật), chuỗi kín cũng giữ nguyên cung thật cho STEP.
    """
    n = len(shapes)
    if not n:
        return [], []
    pool = [s.pts for s in shapes]
    used = [False] * n
    cell_sz = max(tol * 2.0, 1e-3)
    buckets: dict[tuple[int, int], list[int]] = {}

    def cell(pt):
        return (int(math.floor(pt[0] / cell_sz)), int(math.floor(pt[1] / cell_sz)))

    for j, arr in enumerate(pool):
        c0, c1 = cell(arr[0]), cell(arr[-1])
        buckets.setdefault(c0, []).append(j)
        if c1 != c0:
            buckets.setdefault(c1, []).append(j)

    def _near(pt):
        cx, cy = cell(pt)
        seen = set()
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in buckets.get((cx + dx, cy + dy), ()):
                    if not used[j] and j not in seen:
                        seen.add(j)
                        yield j

    closed, opened = [], []
    for i in range(n):
        if used[i]:
            continue
        used[i] = True
        chunks: deque = deque([(pool[i], shapes[i].segs, False)])
        head = pool[i][0]
        tail = pool[i][-1]
        grown = True
        while grown and np.linalg.norm(head - tail) > tol:
            grown = False
            best = None   # (dist, j, mode) mode: 'te'|'ts'|'hs'|'he'
            for j in _near(tail):
                q = pool[j]
                d0 = float(np.linalg.norm(tail - q[0]))
                if d0 <= tol and (best is None or d0 < best[0]):
                    best = (d0, j, "ts")
                d1 = float(np.linalg.norm(tail - q[-1]))
                if d1 <= tol and (best is None or d1 < best[0]):
                    best = (d1, j, "te")
            if best is None:
                for j in _near(head):
                    q = pool[j]
                    d1 = float(np.linalg.norm(head - q[-1]))
                    if d1 <= tol and (best is None or d1 < best[0]):
                        best = (d1, j, "he")
                    d0 = float(np.linalg.norm(head - q[0]))
                    if d0 <= tol and (best is None or d0 < best[0]):
                        best = (d0, j, "hs")
            if best is not None:
                _, j, mode = best
                used[j] = True
                q, sg = pool[j], shapes[j].segs
                if mode == "ts":
                    chunks.append((q, sg, False))
                    tail = q[-1]
                elif mode == "te":
                    chunks.append((q, sg, True))
                    tail = q[0]
                elif mode == "he":
                    chunks.appendleft((q, sg, False))
                    head = q[0]
                else:
                    chunks.appendleft((q, sg, True))
                    head = q[-1]
                grown = True
        parts = []
        for idx, (arr, _, rev) in enumerate(chunks):
            a = arr[::-1] if rev else arr
            parts.append(a if idx == 0 else a[1:])
        chain = np.vstack(parts) if len(parts) > 1 else parts[0].copy()
        if len(chain) > 2 and np.linalg.norm(chain[0] - chain[-1]) <= tol:
            chain[-1] = chain[0]
            c_segs = _assemble_chain_segs(chunks)
            closed.append((chain, c_segs))
        else:
            opened.append(chain)
    return closed, opened


def _assemble_chain_segs(chunks) -> list | None:
    """Ghép đoạn gốc (L/A) của các nét rời đã nối thành vòng kín khít tuyệt đối cho OpenCascade."""
    if any(not sg or sg[0][0] == "C" for _, sg, _ in chunks):
        return None
    out = []
    for arr, sg, rev in chunks:
        s0 = np.array(sg[0][1], float)
        s1 = np.array(sg[-1][-1], float)
        a0 = arr[-1] if rev else arr[0]
        # đảm bảo chiều của sg khớp với chiều thực của chuỗi điểm
        need_rev = np.linalg.norm(s1 - a0) < np.linalg.norm(s0 - a0)
        seq = [_rev_seg(x) for x in reversed(sg)] if need_rev else list(sg)
        out.extend(seq)
    if not out:
        return None
    # khép các mối nối cho khít tuyệt đối
    for k in range(1, len(out)):
        prev_end = out[k - 1][-1]
        out[k] = (out[k][0], prev_end) + tuple(out[k][2:])
    last = out[-1]
    out[-1] = last[:-1] + (out[0][1],)
    # kiểm tra đoạn không suy biến
    clean = []
    for seg in out:
        if seg[0] == "L":
            if np.linalg.norm(np.subtract(seg[1], seg[2])) > 1e-7:
                clean.append(seg)
        elif seg[0] == "A":
            p0, pm, p1 = np.array(seg[1]), np.array(seg[2]), np.array(seg[3])
            if np.linalg.norm(p0 - pm) > 1e-7 and np.linalg.norm(pm - p1) > 1e-7:
                clean.append(seg)
            else:
                return None
    return clean or None


def _chain(shapes: list[Shape], tol: float):
    """Nối các nét hở thành chuỗi. Trả về (chuỗi_kín, chuỗi_hở)."""
    closed_pairs, opened = _chain_shapes(shapes, tol)
    return [pts for pts, _ in closed_pairs], opened


def _polys(geom):
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon) and not g.is_empty]


class JigModel:
    def __init__(self, path: str, *, min_wall: float = 0.6, min_floor: float = 0.6,
                 min_step_chamfer: float = 0.6, min_corner_r: float = 0.0,
                 overrides: dict[str, LayerRule] | None = None, auto_analyze: bool = True, light: bool = False):
        """light: cho phép đọc nhanh bản vẽ lắp ghép có mạch in (core/light_read.py); xem thêm `partial`."""
        self.path = path
        self.doc, self._light = self._open(light and not overrides)
        self.min_wall = min_wall                    # thành ngang tối thiểu (thành đứng giữa 2 hốc / hốc với mép phôi)
        self.min_floor = min_floor                  # đế tối thiểu (phần còn lại theo chiều dày)
        self.min_step_chamfer = min_step_chamfer    # chỗ mỏng nhất giữa hạ bậc 1 mặt và mặt vát ở mặt kia
        self.min_corner_r = min_corner_r            # bán kính góc trong tối thiểu (0 = không kiểm)
        self.overrides: dict[str, LayerRule] = {}
        self.plate_hint: Polygon | None = None      # file nhiều linh kiện: chọn đúng viền phôi này thay vì viền lớn nhất
        self.layers: dict[str, LayerInfo] = {}
        self.shapes: dict[str, list[Shape]] = {}
        self._laser_entities: list | None = None    # block_model: danh sách TEXT/MTEXT riêng của block
        self._laser_cache: dict[str, tuple] = {}
        self._line_cache: dict[str, tuple] = {}     # layer -> LineString của các nét (xem _lines_of)
        self._later: dict[str, list[int]] = {}      # layer -> nét đã rút khỏi file, chưa đưa vào shapes (_load_later)
        self._read()
        if overrides:
            self.overrides = {k: v for k, v in overrides.items() if k in self.layers}
        self.issues: list[Issue] = []               # có sẵn cả khi chưa phân tích (auto_analyze=False)
        self.ignored: list[Issue] = []
        self.plate: Polygon | None = None
        self.thickness: float | None = None
        if auto_analyze:
            self.analyze()

    # ------------------------------------------------------------------ đọc
    def _open(self, light: bool):
        """(tài liệu, nét đã rút hoặc None). light: bản vẽ lắp ghép thì khỏi dựng đối tượng cho các nét mạch in."""
        if light:
            got = light_read.load(self.path, lru_cache(maxsize=None)(lambda name: parse_layer(name).kind))
            if got is not None:
                return got
        return ezdxf.readfile(self.path), None

    @property
    def partial(self) -> bool:
        """Tài liệu `doc` thiếu các nét ở layer bỏ qua (chỉ đủ cho xem trước hàng loạt / lắp ghép, không vẽ 2D)."""
        return self._light is not None

    def _load_later(self):
        """Đưa các nét đã rút vào shapes trước khi phân tích (dùng chung với các bản sao nông của model)."""
        for n, idx in self._later.items():
            self.shapes.setdefault(n, []).extend(_light_shape(self._light, i) for i in idx)
        self._later.clear()

    def _read(self):
        doc = self.doc
        kind_of = lru_cache(maxsize=None)(lambda name: parse_layer(name).kind)     # gọi cho từng đối tượng
        totals: dict[str, int] = {}
        # block hình chiếu chỉ để đọc chiều cao: không phải linh kiện, không phải nét gia công
        top = [e for e in doc.modelspace()
               if e.dxftype() == "INSERT" and e.dxf.name.upper().startswith(VIEW_PREFIX)]
        views = {e.dxf.handle for e in top} | {e.dxf.handle for e in doc.modelspace().query("INSERT")
                                               if e.dxf.name.upper().startswith(LOOK_PREFIXES)}
        self.view_inserts = top + _nested_views(doc)        # kể cả block hình chiếu đã gom vào block cụm
        per = [(e, list(_entity_shapes(e))) for e in doc.modelspace() if e.dxf.handle not in views]
        # khung 'xuatbanve': chỉ những gì nằm hẳn trong khung mới được xuất (nét rời khít nhau cũng được)
        export_ins = [e for e, _ in per if _is_frame_insert(e, "XUAT")]
        marks = [s for e, ss in per
                 if e in export_ins or (e.dxftype() != "INSERT" and kind_of(e.dxf.layer) == "XUAT")
                 for s in ss]
        self.export_marked = bool(marks)     # bản vẽ có dùng khung xuất (kể cả khung vẽ hở)
        rings = [s.pts for s in marks if s.closed] + _chain([s for s in marks if not s.closed], JOIN_TOL)[0]
        frames = [Polygon(r) for r in rings if len(r) >= 4]
        self.export_frames = [p for p in frames if p.is_valid and p.area > 1.0]
        self._export_area = unary_union(self.export_frames)
        # khung lắp ghép: nét kín (hoặc nét rời khít nhau) trên layer 'lapghep', hoặc block tên 'lapghep'
        self.asm_frames: list[Polygon] = []
        self.asm_inserts: list = []     # block nằm trong khung -> bộ lắp ghép, không đọc như linh kiện thường
        self.asm_loose = 0              # đối tượng không phải block nằm trong khung (bị bỏ qua)
        self.asm_straddle: list = []    # [(tên block, hộp bao, tâm trong khung?)] block vắt ngang mép khung
        asm_at: list = []               # tâm của từng block trong asm_inserts
        frame_ins = [e for e, _ in per if _is_frame_insert(e)]     # block đặt tên 'lapghep' chứa khung
        asm_marks = [s for e, ss in per
                     if e in frame_ins or (e.dxftype() != "INSERT" and kind_of(e.dxf.layer) == "LAPGHEP")
                     for s in ss]
        self.asm_marked = bool(asm_marks)
        asm_rings = [s.pts for s in asm_marks if s.closed] + _chain([s for s in asm_marks if not s.closed], JOIN_TOL)[0]
        self.asm_frames = [p for r in asm_rings if len(r) >= 4
                           for p in (Polygon(r),) if p.is_valid and p.area > 1.0]
        self._area_blocks: dict[str, bool] = {}             # tên block -> có chứa đối tượng không đọc được không
        self.unread: dict[str, list] = {}                   # layer -> [(loại đối tượng không đọc được, (x, y) hoặc None)]
        framed = [(f, *f.bounds) for f in self.asm_frames]

        def in_frame(c: Point) -> bool:
            return any(f.contains(c) for f in self.asm_frames)

        for e, ss in per:
            totals[e.dxf.layer] = totals.get(e.dxf.layer, 0) + 1
            self.note_unread(e, e.dxf.layer)
            if e in frame_ins or e in export_ins:
                continue                # chính khối khung: không đọc như linh kiện
            is_ins = e.dxftype() == "INSERT"
            kind = None if is_ins else kind_of(e.dxf.layer)
            if self.asm_frames and kind not in ("LAPGHEP", "XUAT") and (is_ins or ss):
                if ss:
                    a = ss[0].pts if len(ss) == 1 else np.vstack([s.pts for s in ss])
                    (ax0, ay0), (ax1, ay1) = a.min(axis=0).tolist(), a.max(axis=0).tolist()
                    cx, cy = (ax0 + ax1) / 2, (ay0 + ay1) / 2
                else:
                    cx, cy = e.dxf.insert.x, e.dxf.insert.y
                if is_ins and ss:          # block vắt ngang mép khung: dễ sót linh kiện (tâm ngoài) hoặc khung quá nhỏ
                    bb = box(ax0, ay0, ax1, ay1)
                    if any(bb.intersects(f.exterior) and not f.contains(bb) for f in self.asm_frames):
                        self.asm_straddle.append((e.dxf.name, bb, in_frame(Point(cx, cy))))
                # xét hộp bao khung trước: hầu hết nét nằm ngoài, khỏi dựng Point cho từng nét
                if any(x0 <= cx <= x1 and y0 <= cy <= y1 for _, x0, y0, x1, y1 in framed) and in_frame(c := Point(cx, cy)):
                    if is_ins:
                        self.asm_inserts.append(e)
                        asm_at.append(c)
                    else:
                        self.asm_loose += 1
                    continue
            for s in ss:
                self.shapes.setdefault(s.layer, []).append(s)
        if self._light is not None:     # nét đã rút (đều ở layer bỏ qua): đếm như trên, chưa cần dựng
            c = self._light.centers()
            loose = np.zeros(len(c), bool)
            for f in self.asm_frames:
                loose |= shapely.contains_xy(f, c)
            self.asm_loose += int(loose.sum())
            for n, idx in self._light.by_layer.items():
                totals[n] = totals.get(n, 0) + len(idx)
                if rest := [i for i in idx if not loose[i]]:
                    self._later[n] = rest
        self.asm_skipped = 0            # khung lắp ghép có block nhưng không nằm hẳn trong khung xuất
        if self.export_marked:
            chosen = [f for f in self.asm_frames if self.in_export(f)]
            self.asm_skipped = sum(1 for f in self.asm_frames
                                   if f not in chosen and any(f.contains(c) for c in asm_at))
            keep = [(e, c) for e, c in zip(self.asm_inserts, asm_at) if any(f.contains(c) for f in chosen)]
            self.asm_inserts, asm_at = [e for e, _ in keep], [c for _, c in keep]
        self.asm_at = asm_at            # tâm từng block trong asm_inserts, để chia theo khung (core/asm_sets.py)
        for lay in doc.layers:
            name = lay.dxf.name
            self.layers[name] = LayerInfo(name, abs(lay.color), parse_layer(name),
                                          total=totals.get(name, 0))
        for name in sorted(set(totals) | set(self.shapes)):
            if name not in self.layers:
                self.layers[name] = LayerInfo(name, 7, parse_layer(name), total=totals.get(name, 0))
        units = doc.header.get("$INSUNITS", 0)
        self.units_ok = units in (0, 4)
        self.units = units

    def note_unread(self, e, layer: str, depth: int = 0):
        """Ghi lại đối tượng không đọc được thành nét, kể cả nằm trong block chèn (chỉ mở block nào có chứa)."""
        t = e.dxftype()
        if t in AREA_TYPES:
            at = next((e.dxf.get(k) for k in ("vtx0", "start_location") if e.dxf.is_supported(k) and e.dxf.hasattr(k)), None)
            self.unread.setdefault(layer, []).append((t, None if at is None else (at.x, at.y)))
        elif t == "INSERT" and depth < 8 and self._has_area(e.dxf.name):
            try:
                for ve in list(e.virtual_entities()):
                    self.note_unread(ve, layer if ve.dxf.layer == "0" else ve.dxf.layer, depth + 1)
            except Exception:
                pass

    def _has_area(self, name: str, depth: int = 0) -> bool:
        known = self._area_blocks
        if name not in known:
            known[name] = False
            known[name] = depth < 8 and any(
                e.dxftype() in AREA_TYPES or (e.dxftype() == "INSERT" and self._has_area(e.dxf.name, depth + 1))
                for e in self.doc.blocks.get(name) or ())
        return known[name]

    def in_export(self, poly) -> bool:
        """Hình nằm hẳn trong khung 'xuatbanve'."""
        return self._export_area.buffer(0.01).contains(poly)

    def crosses_export(self, poly) -> bool:
        """Hình vắt ngang mép khung 'xuatbanve' (một phần trong, một phần ngoài)."""
        return not self.in_export(poly) and self._export_area.intersection(poly).area > 1.0

    def rule(self, layer: str) -> LayerRule:
        return self.overrides.get(layer) or self.layers[layer].rule

    def set_rule(self, layer: str, rule: LayerRule):
        self.overrides[layer] = rule

    def layers_of(self, *kinds):
        return [n for n in self.layers if self.rule(n).kind in kinds]

    def reparse_rules(self):
        """Đọc lại quy tắc tên layer / block từ cấu hình mới và phân tích lại (giữ nguyên overrides tay)."""
        if self._light is not None:      # layer từng bỏ qua có thể thành layer gia công: cần đủ nét
            self.doc, self._light = self._open(False)
            self._later = {}
        self.layers = {}
        self.shapes = {}
        self._read()
        self.overrides = {k: v for k, v in self.overrides.items() if k in self.layers}
        self.analyze()

    # ------------------------------------------------------------ phân tích
    def analyze(self):
        self._load_later()
        self.issues: list[Issue] = []
        self.ignored: list[Issue] = []          # người dùng bỏ qua
        self.plate: Polygon | None = None
        self.thickness: float | None = None
        self.regions: dict[str, object] = {}     # layer -> vùng (shapely) đã chẵn-lẻ
        self.polys: dict[str, list[Polygon]] = {}
        self.segs: dict[str, list] = {}           # đoạn gốc tương ứng từng polygon (hoặc None)
        self.plate_segs = None
        self.open_paths: dict[str, tuple] = {}   # VAT, LASER
        self._bands: dict[str, list] = {}
        self._laser_cache: dict[str, tuple] = {}
        self._laser_failed: dict[str, str] = {}  # layer khắc có chữ không dựng được -> lý do
        self.open_lines: list = []   # [(layer, LineString)] nét hở
        self.steps: dict[str, list] = {}
        add = self.issues.append

        if getattr(self, "asm_marked", False) and not getattr(self, "asm_frames", []):
            add(Issue("warning", "Khung 'lapghep' chưa khép kín nên không nhận được bộ lắp ghép."))

        if not self.units_ok:
            add(Issue("warning", f"Đơn vị bản vẽ không phải mm ($INSUNITS={self.units}). "
                                 "Phần mềm vẫn hiểu là mm."))
        for n, info in self.layers.items():
            for note in self.rule(n).notes:
                add(Issue("warning", note, n))

        # --- phôi
        cands = self._plate_cands()
        if not cands:
            add(Issue("error", "Không tìm thấy biên dạng phôi kín (layer tên 'PHOI <dày>', vd 'PHOI 6')."))
            ignored.apply(self, self.path)
            return
        cands.sort(key=lambda c: -c[0].area)
        if self.plate_hint is not None:
            best = min(cands, key=lambda c: c[0].symmetric_difference(self.plate_hint).area)
            cands = [best] + [c for c in cands if c is not best]
        self.plate, plate_layer, self.plate_segs = cands[0]
        self.thickness = self.rule(plate_layer).depth
        if len(cands) > 1 and self.plate_hint is None:
            add(Issue("info", f"Có {len(cands)} biên dạng phôi, lấy biên lớn nhất.", plate_layer))
        if not self.thickness:
            add(Issue("error", f"Layer '{plate_layer}' chưa ghi chiều dày (vd 'PHOI 6'). "
                               "Tạm lấy 6 mm, sửa ở bảng layer.", plate_layer))
            self.thickness = 6.0
        T = self.thickness
        zone = self.plate.buffer(0.01)

        for n, found in self.unread.items():         # chỉ báo cái nằm trên tấm này (REGION… không có toạ độ thì luôn báo)
            kinds: dict[str, int] = {}
            for t, at in found:
                if at is None or shapely.intersects_xy(zone, *at):
                    kinds[t] = kinds.get(t, 0) + 1
            if kinds and n in self.layers and self.rule(n).kind in ("PHOI", "F", "B", "THR", "VAT", "DAO", "VTOOL"):
                what = ", ".join(f"{k} {t}" for t, k in sorted(kinds.items()))
                add(Issue("warning", f"Layer '{n}' có {what} không đọc được thành nét nên KHÔNG được gia công. "
                                     "Dùng lệnh EXPLODE (X) trong CAD rồi lưu lại.", n))

        touching = self._shapes_on(self.plate, zone)

        def inside(s: Shape):
            return id(s) in touching

        edge_zone = self.plate.buffer(NEAR_EDGE + 0.01)
        other = [p for p, _, _ in cands[1:]]

        def near_plate(s: Shape):
            """Nét vát: nhận cả nét nằm hẳn ngoài phôi nhưng lệch mép không quá NEAR_EDGE."""
            return inside(s) or (len(s.pts) > 1 and LineString(s.pts).intersects(edge_zone))

        for n, info in self.layers.items():
            test = near_plate if self.rule(n).kind == "VAT" else inside
            info.count = sum(1 for s in self.shapes.get(n, []) if test(s))

        # --- vùng gia công
        for n in self.layers_of(*CLOSED_KINDS):
            r = self.rule(n)
            if r.kind == "PHOI":
                continue
            polys, segs = self._closed_polys(n, filt=inside)
            self.polys[n] = polys
            self.segs[n] = segs
            for i, a in enumerate(polys):
                for b in polys[i + 1:]:
                    if a.overlaps(b) and a.intersection(b).area > 1e-4:
                        c = a.intersection(b).representative_point()
                        self.issues.append(Issue("info", f"Layer '{n}': 2 biên dạng cắt chéo nhau -> đã gộp "
                                                         "thành 1 vùng phay.", n, (c.x, c.y),
                                                 _outline(a.intersection(b))))
            reg = nested_region(polys)
            if reg is not None and not reg.is_empty:
                self.regions[n] = reg
        for n in {*self.layers_of("VAT", "LASER"), *(n for n, _ in self.chamfer_rules())}:
            test = near_plate if self.rule(n).kind == "VAT" else inside
            self.open_paths[n] = [s.pts for s in self.shapes.get(n, []) if test(s)]
        for n in self.layers_of("VAT"):          # lệch quá mức cho phép: báo để khỏi sót vát
            for s in self.shapes.get(n, []):
                if len(s.pts) < 2 or near_plate(s):
                    continue
                line = LineString(s.pts)
                gap = line.distance(self.plate)
                if gap <= 5 * NEAR_EDGE and all(line.distance(p) > gap for p in other):
                    add(Issue("warning", f"Layer '{n}': nét vát lệch ra ngoài mép phôi {fmt(gap)} mm, quá "
                                         f"{fmt(NEAR_EDGE)} mm -> bỏ qua khi dựng 3D.", n, tuple(s.pts[0]), [s.pts]))
        self.tool_paths: dict[str, list] = {}   # VTOOL: [(pts, segs)]
        for n in self.layers_of("VTOOL"):
            self.tool_paths[n] = [(s.pts, s.segs) for s in self.shapes.get(n, []) if inside(s)]
            if is_cnc_engrave_layer(n):         # chữ TEXT/MTEXT: dao chạy theo nét chữ
                self.tool_paths[n] += [(v, None) for v in self._text_paths(n)
                                       if len(v) > 1 and LineString(v).intersects(zone)]
            r = self.rule(n)
            if not r.angle or not r.depth:
                add(Issue("error", f"Layer '{n}': thiếu góc dao hoặc độ sâu (vd 'BOT V120 sau 3.0').", n))
            elif not 10 <= r.angle < 180:
                add(Issue("error", f"Layer '{n}': góc dao {fmt(r.angle)}° không hợp lệ.", n))
            elif r.depth >= T:
                add(Issue("warning", f"Layer '{n}': mũi dao sâu {fmt(r.depth)} ≥ phôi {fmt(T)}.", n))

        # đảo: giữ lại vật liệu ở mặt tương ứng
        islands = {"F": [], "B": []}
        for n in self.layers_of("DAO"):
            islands[self.rule(n).side] += self.polys.get(n, [])
        for side in ("F", "B"):
            if islands[side]:
                isl = unary_union(islands[side])
                for n in self.layers_of(side):
                    if n in self.regions:
                        self.regions[n] = self.regions[n].difference(isl)
        self._find_steps()

        self._check_depths(T)
        self._check_walls(T)
        self._check_ribs(T)
        self._check_step_chamfer(T)
        self._check_corners()
        self._check_chamfers()
        self._check_laser()
        for n, info in self.layers.items():
            if self.rule(n).kind == "IGNORE" and info.count and n != "0" and not is_gerber_layer(n):
                add(Issue("info", f"Layer '{n}' có {info.count} nét trong phôi nhưng không nhận dạng "
                                  "-> bỏ qua. Cần gia công thì bấm dòng này để hiện layer rồi đổi loại.", n))
        order = {"error": 0, "warning": 1, "info": 2}
        self.issues.sort(key=lambda i: order[i.level])
        ignored.apply(self, self.path)

    def _lines_of(self, layer: str):
        """(nét, LineString, hộp bao) của 1 layer, dựng 1 lần rồi dùng chung cho mọi linh kiện của bản vẽ
        (part_model chép nông nên cùng `shapes`)."""
        shapes = self.shapes[layer]
        hit = self._line_cache.get(layer)
        if hit is None or hit[0] is not shapes or hit[1] != len(shapes):
            sizes = [len(s.pts) for s in shapes]
            if min(sizes, default=2) > 1:
                lines = shapely.linestrings(np.vstack([s.pts for s in shapes]), indices=np.repeat(np.arange(len(sizes)), sizes))
            else:
                lines = np.array([LineString(s.pts) if len(s.pts) > 1 else Point(s.pts[0]) for s in shapes], dtype=object)
            hit = self._line_cache[layer] = (shapes, len(shapes), lines, shapely.bounds(lines))
        return hit[2:]

    def _shapes_on(self, plate, zone) -> set[int]:
        """id của mọi nét chạm phôi (`zone` = phôi nới 0.01 mm), hoặc nét kín bao trùm cả phôi (vẽ to hơn phôi ->
        vẫn xét: phay toàn bộ bên trong nét). Tính cả layer 1 lượt; lọc hộp bao trước nên bản vẽ hàng chục nghìn
        nét, nhiều linh kiện không phải thử từng nét với từng phôi."""
        shapely.prepare(zone)
        x0, y0, x1, y1 = zone.bounds
        px0, py0, px1, py1 = plate.bounds
        out: set[int] = set()
        for n, shapes in self.shapes.items():
            if not shapes:
                continue
            lines, b = self._lines_of(n)
            near = np.flatnonzero((b[:, 0] <= x1) & (b[:, 2] >= x0) & (b[:, 1] <= y1) & (b[:, 3] >= y0))
            on = shapely.intersects(zone, lines[near])
            out.update(id(shapes[i]) for i in near[on].tolist())
            for i in near[~on].tolist():
                s, (bx0, by0, bx1, by1) = shapes[i], b[i]
                if (s.closed and len(s.pts) > 2 and bx0 <= px0 and by0 <= py0 and bx1 >= px1 and by1 >= py1
                        and make_valid(Polygon(s.pts)).contains(plate)):
                    out.add(id(s))
        return out

    def _plate_cands(self):
        """Mọi nét kín trên layer PHOI: [(polygon, layer, segs)]."""
        cands = []
        for n in self.layers_of("PHOI"):
            closed, segs = self._closed_polys(n, report=False)
            cands += [(p, n, sg) for p, sg in zip(closed, segs)]
        return cands

    def _closed_polys(self, layer, filt=None, report=True):
        shapes = [s for s in self.shapes.get(layer, []) if filt is None or filt(s)]
        closed = [(s.pts, s.segs) for s in shapes if s.closed]
        loose = [s for s in shapes if not s.closed]
        if loose:
            joined_pairs, opened = _chain_shapes(loose, JOIN_TOL)
            if report and joined_pairs:
                joined_pts = [pts for pts, _ in joined_pairs]
                self.issues.append(Issue("info", f"Layer '{layer}': tự nối {len(loose) - len(opened)} nét rời "
                                                 f"thành {len(joined_pairs)} đường kín.", layer,
                                         tuple(joined_pts[0][0]), joined_pts))
            closed += joined_pairs
            if report:
                for o in opened:
                    gap = float(np.linalg.norm(o[0] - o[-1]))
                    self.open_lines.append((layer, LineString(o) if len(o) > 1 else Point(o[0])))
                    self.issues.append(Issue(
                        "error", f"Layer '{layer}': nét không kín, hở {gap:.3f} mm.",
                        layer, tuple(o[0]), [o, _cross(o[0]), _cross(o[-1])]))
        polys, segs = [], []
        for pts, sg in closed:
            if len(pts) < 4:
                continue
            p = Polygon(pts)
            if not p.is_valid:
                sg = None
                if report:
                    self.issues.append(Issue("warning", f"Layer '{layer}': đường bao tự cắt nhau.",
                                             layer, tuple(pts[0]), [pts]))
                p = unary_union(_polys(make_valid(p)))
            for q in _polys(p):
                if q.area > 1e-6:
                    polys.append(q)
                    segs.append(sg if len(_polys(p)) == 1 else None)
        # nét trùng
        if report:
            seen = []
            for p, sg in zip(polys, segs):
                key = (round(p.area, 3), tuple(round(v, 2) for v in p.bounds))
                for k2, q, _ in seen:
                    if k2 == key and p.symmetric_difference(q).area < 1e-3:
                        self.issues.append(Issue("warning", f"Layer '{layer}': có nét trùng/thừa.",
                                                 layer, tuple(p.exterior.coords[0]),
                                                 [np.array(p.exterior.coords)]))
                        break
                else:
                    seen.append((key, p, sg))
            polys = [q for _, q, _ in seen]
            segs = [g for _, _, g in seen]
        return polys, segs

    def _check_depths(self, T):
        for n in self.layers_of("F", "B"):
            if n not in self.regions:
                continue
            d = self.rule(n).depth or 0
            reg = self.regions[n].intersection(self.plate)
            if reg.is_empty:
                continue
            c = reg.representative_point()
            if d > T + 1e-6:
                self.issues.append(Issue("error", f"Layer '{n}': sâu {fmt(d)} > phôi dày {fmt(T)}. "
                                                  "Nếu muốn thủng hãy dùng layer THR.", n, (c.x, c.y),
                                         _outline(reg)))
            elif d > T - self.min_floor + 1e-6:
                self.issues.append(Issue("warning", f"Layer '{n}': sâu {fmt(d)}, đáy còn {fmt(T - d)} mm "
                                                    f"< {fmt(self.min_floor)}.", n, (c.x, c.y), _outline(reg)))

    def _find_steps(self):
        """Nét nông hơn nằm gọn trong vùng phay sâu hơn (cùng mặt) -> bậc giữ lại ở độ sâu nét nông.

        self.steps[layer sâu] = [(độ sâu nông, layer nông, chỉ số polygon), ...]
        """
        self.steps: dict[str, list] = {}
        for side in ("F", "B"):
            lays = [n for n in self.layers_of(side) if n in self.regions]
            for n in lays:
                dn = self.rule(n).depth or 0
                zone = self.regions[n].buffer(0.01)
                parts = list(_polys(self.regions[n]))
                for m in lays:
                    dm = self.rule(m).depth or 0
                    if m == n or dm >= dn:
                        continue
                    for j, q in enumerate(self.polys.get(m, [])):
                        sh = Polygon(q.exterior)
                        if not sh.within(zone):
                            continue
                        # nét nông trùng khít hốc sâu (cùng đường bao vẽ lại ở layer phay tiếp) -> không phải bậc
                        if any(p.intersects(sh) and p.difference(sh).area < max(0.01, 1e-3 * p.area)
                               for p in parts):
                            continue
                        self.steps.setdefault(n, []).append((dm, m, j))

    def step_shell(self, m, j) -> Polygon:
        return Polygon(self.polys[m][j].exterior)

    def cut_region(self, n):
        """Vùng phay hết độ sâu của layer n (đã trừ các bậc nông nằm bên trong)."""
        reg = self.regions[n]
        st = self.steps.get(n)
        if st:
            reg = reg.difference(unary_union([self.step_shell(m, j) for _, m, j in st]))
        return reg

    def depth_bands(self, side):
        """[(độ sâu, vùng)] không chồng nhau; bậc nông nằm trong hốc sâu được tính theo độ sâu nông."""
        cache = self.__dict__.setdefault("_bands", {})
        if side not in cache:
            cache[side] = self._depth_bands(side)
        return cache[side]

    def _depth_bands(self, side):
        by_d: dict[float, list] = {}
        for n in self.layers_of(side):
            if n in self.regions:
                by_d.setdefault(self.rule(n).depth or 0, []).append(self.cut_region(n))
                for dm, m, j in self.steps.get(n, []):
                    by_d.setdefault(dm, []).append(self.step_shell(m, j).intersection(self.regions[n]))
        out, covered = [], None
        for d in sorted(by_d, reverse=True):
            g = unary_union(by_d[d]).intersection(self.plate)
            if covered is not None:
                g = g.difference(covered)
            covered = g if covered is None else covered.union(g)
            if not g.is_empty:
                out.append((d, g))
        return out

    def _check_walls(self, T):
        thr = unary_union([self.regions[n] for n in self.layers_of("THR") if n in self.regions] or [Polygon()])
        fb, bb = self.depth_bands("F"), self.depth_bands("B")
        for dF, gF in fb:
            for dB, gB in bb:
                wall = T - dF - dB
                if wall >= self.min_floor - 1e-6:
                    continue
                inter = gF.intersection(gB).difference(thr)
                ps = [p for p in _polys(inter) if p.area > 1e-3]
                if not ps:
                    continue
                marks = [m for p in ps for m in _outline(p)]
                c = ps[0].representative_point()
                where = f"{len(ps)} vị trí" if len(ps) > 1 else "1 vị trí"
                where += self._open_hint(inter)
                spots = _spots(ps)
                if wall <= 1e-6:
                    self.issues.append(Issue(
                        "warning", f"Thủng xuyên do mặt trước sâu {fmt(dF)} + mặt sau sâu {fmt(dB)} "
                                   f"≥ phôi {fmt(T)} ({where}). Kiểm tra có đúng ý không.",
                        "", (c.x, c.y), marks, spots))
                else:
                    self.issues.append(Issue(
                        "warning", f"Đế mỏng {fmt(wall)} mm < {fmt(self.min_floor)}: mặt trước sâu {fmt(dF)} "
                                   f"+ mặt sau sâu {fmt(dB)} ({where}).", "", (c.x, c.y), marks, spots))

    def _open_hint(self, geom) -> str:
        """Gợi ý khi vùng bị báo nằm cạnh nét hở (nét hở không được tính là biên dạng)."""
        near = sorted({n for n, ln in self.open_lines if ln.distance(geom) < 1.0})
        return f"; gần nét hở ở layer {', '.join(near)} - có thể do nét hở" if near else ""

    def _near_walls(self, cut, mat, w: float) -> list[tuple]:
        """[(khoảng cách, vùng thành, vùng rộng hơn quanh nó)] giữa từng cặp hốc rời nhau, và giữa hốc với mép phôi, hẹp hơn `w`.
        cut: vùng bị cắt, mat: phần còn lại ở cùng độ cao. Khe dưới 0.05 mm coi như đã chạm nhau."""
        holes = _polys(cut)
        tree = shapely.STRtree(holes)
        out = []

        def add(a, b, gap):
            if 0.05 <= gap < w - 1e-3:
                q = a.buffer(w / 2).intersection(b.buffer(w / 2)).intersection(mat)
                if not q.is_empty:
                    out.append((gap, q, a.buffer(w).intersection(b.buffer(w))))
        for i, j in zip(*tree.query(holes, predicate="dwithin", distance=w).tolist()):
            if i < j:
                add(holes[i], holes[j], holes[i].distance(holes[j]))
        rim = self.plate.boundary
        for i in tree.query(rim, predicate="dwithin", distance=w).tolist():
            add(holes[i], rim, holes[i].distance(rim))
        return out

    def _check_ribs(self, T):
        """Thành ngang mỏng: thành đứng giữa các hốc / hốc với mép phôi < thành ngang tối thiểu."""
        w = self.min_wall
        fb, bb = self.depth_bands("F"), self.depth_bands("B")
        thr = [self.regions[n] for n in self.layers_of("THR") if n in self.regions]
        hs = sorted({0.0, T} | {T - d for d, _ in fb} | {d for d, _ in bb})
        hs = [h for h in hs if 0 <= h <= T]
        # vùng cắt cộng dồn: mặt trước theo độ sâu giảm dần, mặt sau theo độ sâu giảm dần
        fcum, acc = [], None
        for d, g in fb:                      # depth_bands đã sắp sâu -> nông
            acc = g if acc is None else acc.union(g)
            fcum.append((d, acc))
        bcum, acc = [], None
        for d, g in bb:
            acc = g if acc is None else acc.union(g)
            bcum.append((d, acc))
        thr_u = unary_union(thr) if thr else None
        found = []   # [(bề rộng, polygon)]

        def keep(width, p):
            for k, (w0, q) in enumerate(found):
                if q.intersects(p):
                    found[k] = (min(w0, width), q.union(p))
                    return
            found.append((width, p))
        seen: set[bytes] = set()     # nhiều độ cao cho ra đúng mảnh thành cũ: xét 1 lần (đo bề rộng rất tốn)
        for h0, h1 in zip(hs, hs[1:]):
            if h1 - h0 < 1e-3:
                continue
            h = (h0 + h1) / 2   # độ cao tính từ mặt sau
            cut = [c for c in (next((u for d, u in reversed(fcum) if T - d < h), None),
                               next((u for d, u in reversed(bcum) if d > h), None), thr_u) if c is not None]
            if not cut:
                continue
            mat = self.plate.difference(unary_union(cut))
            if mat.is_empty:
                continue
            # biên cong (lỗ tròn cạnh nhau, lỗ tròn sát mép phôi) chỉ gần nhau ở 1 điểm: mảnh thành quá nhỏ để phép
            # co - nở bên dưới bắt được, hoặc đo ra bề rộng sai -> đo thẳng khoảng cách từng cặp hốc, hốc với mép phôi
            near = self._near_walls(unary_union(cut), mat, w)
            for gap, q, _ in near:
                keep(gap, q)
            opened = mat.buffer(-w / 2, join_style=2).buffer(w / 2, join_style=2)
            for p in _polys(mat.difference(opened.buffer(1e-4))):
                if p.area < 0.5 * w * w:
                    continue
                # đường tròn nội tiếp lớn nhất có bán kính >= diện tích / chu vi: mảnh chắc chắn đủ dày thì bỏ
                if 2 * p.area / p.length >= w + 0.05:
                    continue
                key = p.wkb
                if key in seen:
                    continue
                seen.add(key)
                if any(p.difference(z).area < 0.1 * p.area for _, _, z in near if z.intersects(p)):
                    continue                    # mảnh của chính thành vừa đo ở trên: chỗ hẹp nhất đã biết
                try:
                    from shapely import maximum_inscribed_circle
                    width = 2 * maximum_inscribed_circle(p, 0.02).length
                except Exception:
                    width = 2 * p.area / max(p.length, 1e-9)
                if width < 0.05 or width >= w - 1e-3:
                    continue
                keep(width, p)
        groups: dict[int, list] = {}         # gộp theo khoảng 0.1 mm
        for width, p in found:
            groups.setdefault(int(width * 10 + 1e-6), []).append((width, p))
        for k in sorted(groups):
            items = sorted(groups[k], key=lambda t: t[0])
            ps = [p for _, p in items]
            lo, hi = items[0][0], items[-1][0]
            lo, hi = _floor2(lo), _floor2(hi)          # làm tròn xuống: không bao giờ hiện '0.5 < 0.5'
            rng = fmt(lo) if hi - lo < 0.005 else f"{fmt(lo)}-{fmt(hi)}"
            c = ps[0].representative_point()
            where = f"{len(ps)} vị trí" if len(ps) > 1 else "1 vị trí"
            where += self._open_hint(unary_union(ps))
            self.issues.append(Issue(
                "warning", f"Thành ngang mỏng {rng} mm < {fmt(w)}: thành đứng giữa 2 hốc hoặc hốc với mép phôi "
                           f"({where}).", "", (c.x, c.y), [m for p in ps for m in _outline(p)], _spots(ps)))

    def chamfer_rules(self) -> list[tuple[str, LayerRule]]:
        """[(layer, quy tắc vát)]: layer VAT, layer PHOI ghi 'vat C…' (1 hoặc 2 mặt, mỗi mặt 1 mục), và layer phay F/B có ghi vát chung tên ('B0.4 vat C0.3' vát mép
        phay ở mặt của chính layer đó), và 'THR vat 1.0+C1 BOT' (mặt và độ sâu mép đúng như tên ghi).
        Quy tắc trả về luôn có loại VAT để dùng chung đường xử lý vát."""
        out = []
        for n in self.layers_of("VAT", "F", "B", "THR", "PHOI"):
            r = self.rule(n)
            if r.kind == "PHOI":       # 'PHOI 5 vat C1 [BOT|TOPBOT]': vát biên dạng phôi (mép ngoài)
                if r.chamfer:
                    out += [(n, LayerRule("VAT", chamfer=r.chamfer, side=sd)) for sd in ("F", "B") if sd in r.side]
            elif r.kind == "VAT":
                out.append((n, replace(r, near=NEAR_EDGE)))
            elif r.chamfer and r.kind == "THR":
                out.append((n, LayerRule("VAT", chamfer=r.chamfer, offset=r.offset, side=r.side, fixed_offset=True)))
            elif r.chamfer:
                out.append((n, LayerRule("VAT", chamfer=r.chamfer, side=r.kind, floor=r.depth or float("inf"))))
        return out

    def _chamfer_tools(self):
        """Các mặt vát: [(layer, mặt, nửa góc rad, độ sâu mũi, độ sâu mép trên, MultiLineString)].

        VTOOL: dao V thật từ mặt phôi (z_top = 0) xuống zt = depth.
        VAT Cc (+offset): mặt vát 45° chỉ nằm từ z_top = offset tới zt = offset + c (không kéo lên mặt phôi).
        """
        out = []
        for n in self.layers_of("VTOOL"):
            r = self.rule(n)
            ls = [pts for pts, _ in self.tool_paths.get(n, []) if len(pts) > 1]
            if r.angle and r.depth and 10 <= r.angle < 180 and ls:
                out.append((n, r.side, np.radians(r.angle / 2), r.depth, 0.0, MultiLineString(ls)))
        for n, r in self.chamfer_rules():
            if not r.chamfer:
                continue
            by_off: dict[float, list] = {}     # nhóm nét theo độ sâu mép (tự nhận theo từng nét)
            for pts in self.open_paths.get(n, []):
                if len(pts) > 1:
                    pr = path_rule(self, pts, r)
                    if pr is not None:
                        by_off.setdefault(pr.offset, []).append(pts)
            for off, ls in by_off.items():
                out.append((n, r.side, np.pi / 4, off + r.chamfer, off, MultiLineString(ls)))
        return out

    def _check_step_chamfer(self, T):
        """Hạ bậc mặt này - mặt vát (dao V / VAT) mặt kia: chỗ mỏng nhất < giới hạn -> cảnh báo."""
        lim = self.min_step_chamfer
        name = {"F": "mặt trước", "B": "mặt sau"}
        for n, side, a, zt, z_top, lines in self._chamfer_tools():
            opp = "B" if side == "F" else "F"
            for d, g in self.depth_bands(opp):
                g = g.intersection(self.plate)
                if g.is_empty or d <= 0:
                    continue
                zf = T - d                          # đáy hốc mặt kia, tính từ mặt có vát
                f = lambda rho: v_gap(rho, zf, zt, a, z_top)
                rho0 = lines.distance(g)
                t0 = f(rho0)
                if t0 >= lim - 1e-6:
                    continue
                lo, hi = rho0, rho0 + lim + zt + T  # f tăng theo rho -> tìm rho* để f = lim
                for _ in range(40):
                    mid = (lo + hi) / 2
                    lo, hi = (mid, hi) if f(mid) < lim else (lo, mid)
                r = max(hi, rho0 + 0.02)
                near = [l for l in lines.geoms if l.distance(g) < r]     # chỉ buffer đoạn dao gần hốc
                bad = unary_union([g.intersection(l.buffer(r, quad_segs=3)) for l in near])
                ps = [p for p in _polys(bad) if p.area > 1e-6]
                if not ps:
                    continue
                c = ps[0].representative_point()
                where = (f"{len(ps)} vị trí" if len(ps) > 1 else "1 vị trí") + self._open_hint(unary_union(ps))
                marks = [m for p in ps for m in _outline(p)] + [np.array(l.coords) for l in lines.geoms]
                if t0 <= 1e-6:
                    msg = (f"Thủng xuyên: hạ bậc {name[opp]} sâu {fmt(d)} chạm mặt vát {name[side]} "
                           f"({n}) ({where}).")
                    lvl = "error"
                else:
                    msg = (f"Hạ bậc–vát mỏng {fmt(_floor2(t0))} mm < {fmt(lim)}: hạ bậc {name[opp]} sâu {fmt(d)} "
                           f"– vát {name[side]} ({n}) ({where}).")
                    lvl = "warning"
                self.issues.append(Issue(lvl, msg, n, (c.x, c.y), marks, _spots(ps)))

    def _check_corners(self):
        """Góc trong hốc quá sắc hoặc bán kính bo nhỏ hơn bán kính dao phay tối thiểu (min_corner_r)."""
        r_min = getattr(self, "min_corner_r", 0.0)
        if not r_min or r_min <= 0:
            return
        for n in self.layers_of(*CUT_KINDS):
            polys = self.polys.get(n, [])
            segs_list = self.segs.get(n, [None] * len(polys))
            if not polys:
                continue
            shells = [Polygon(p.exterior) for p in polys]
            grown = [s.buffer(1e-6) for s in shells]
            bnds = [s.bounds for s in shells]
            areas = [s.area for s in shells]
            bad_spots: list[tuple[float, float, float]] = []
            for idx, (p, sg) in enumerate(zip(polys, segs_list)):
                lv = sum(1 for j in range(len(shells)) if j != idx and areas[j] > areas[idx]
                         and bnds[j][0] <= bnds[idx][0] + 1e-5 and bnds[j][1] <= bnds[idx][1] + 1e-5
                         and bnds[j][2] >= bnds[idx][2] - 1e-5 and bnds[j][3] >= bnds[idx][3] - 1e-5
                         and grown[j].contains(shells[idx]))
                is_pocket = (lv % 2 == 0)
                if sg:
                    bad_spots.extend(_small_corners_segs(sg, is_pocket, r_min))
                else:
                    bad_spots.extend(_small_corners_poly(p, is_pocket, r_min))
            if bad_spots:
                bad_spots.sort(key=lambda t: (-round(t[1], 0), t[0]))
                where = f"{len(bad_spots)} vị trí" if len(bad_spots) > 1 else "1 vị trí"
                self.issues.append(Issue(
                    "warning",
                    f"Layer '{n}': góc trong sắc hoặc bán kính < {fmt(r_min)} mm ({where}).",
                    n, (bad_spots[0][0], bad_spots[0][1]), [], bad_spots))

    def depth_at(self, x, y, side="F"):
        """Độ sâu đã phay tại điểm (x, y) tính từ mặt F hoặc B. Thủng -> inf."""
        x, y = float(x), float(y)
        plate, holes, bands = self._depth_zones(side)
        if not shapely.intersects_xy(plate, x, y):         # với 1 điểm: intersects = covers
            return float("inf")
        for g in holes:
            if shapely.intersects_xy(g, x, y):
                return float("inf")
        for d, g in bands:
            if shapely.intersects_xy(g, x, y):
                return d
        return 0.0

    def depths_at(self, xy: np.ndarray, side="F") -> np.ndarray:
        """Như depth_at nhưng cho cả mảng điểm (n, 2)."""
        plate, holes, bands = self._depth_zones(side)
        x, y = np.asarray(xy, float).T
        out = np.zeros(len(x))
        for d, g in bands:                                 # các dải không chồng nhau
            out[shapely.intersects_xy(g, x, y)] = d
        for g in holes:
            out[shapely.intersects_xy(g, x, y)] = np.inf
        out[~shapely.intersects_xy(plate, x, y)] = np.inf
        return out

    def _depth_zones(self, side):
        """(phôi, các vùng thủng, các dải độ sâu) đã lập chỉ mục: depth_at được gọi hàng chục nghìn lần khi dò mép vát."""
        cache = self.__dict__.setdefault("_bands", {})
        key = ("depth_at", side)
        if key not in cache:
            holes = [self.regions[n] for n in self.layers_of("THR") if n in self.regions]
            bands = self.depth_bands(side)
            for g in (self.plate, *holes, *(g for _, g in bands)):
                shapely.prepare(g)
            cache[key] = self.plate, holes, bands
        return cache[key]

    def chamfer_depth_at(self, x, y, side="F") -> float:
        """Độ sâu tổng tại (x, y) trên mặt `side`, có tính thêm dao vát V (VTOOL) và vát cạnh (VAT)."""
        base = self.depth_at(x, y, side)
        if base == float("inf"):
            return base
        pt = Point(x, y)
        best = base
        for _, s, a, zt, z_top, lines in self._chamfer_tools():
            if s != side:
                continue
            rho = lines.distance(pt)
            max_r = (zt - z_top) * math.tan(a)
            if rho < max_r:
                # chiều sâu mặt nón tại khoảng cách ngang rho: z = zt - rho / tan(a)
                d_cut = zt - rho / math.tan(a)
                if d_cut > best:
                    best = d_cut
        return best

    def _check_chamfers(self):
        for n, r in self.chamfer_rules():
            if not r.chamfer:
                self.issues.append(Issue("error", f"Layer '{n}': không đọc được cạnh vát (vd 'VAT C1').", n))
                continue
            paths = self.open_paths.get(n, [])
            if r.fixed_offset:
                self._check_thr_chamfer(n, r, paths)
                continue
            bad = [pts for pts in paths if path_rule(self, pts, r) is None]
            if self.rule(n).kind == "VAT":
                for pts in bad:
                    self.issues.append(Issue("warning", f"Layer '{n}': nét vát không nằm trên mép phay nào "
                                                        "-> bỏ qua khi dựng 3D.", n, tuple(pts[0]), [pts]))
            elif paths and len(bad) == len(paths):       # vát ghi chung tên layer phay: chỉ báo khi không nét nào vát được
                self.issues.append(Issue("warning", f"Layer '{n}': không nét nào nằm trên mép phay để vát "
                                                    f"C{fmt(r.chamfer)} -> bỏ qua khi dựng 3D.", n,
                                         tuple(paths[0][0]), paths[:1]))

    def _check_thr_chamfer(self, n: str, r: LayerRule, paths):
        """'THR vat …': cảnh báo khi độ sâu mép ghi trong tên khác mép lỗ thật (không tự sửa theo đáy hốc)."""
        o, c = r.offset, r.chamfer
        above, partial, missed = [], [], []     # [(độ sâu mép thật, nét)]
        for pts in paths:
            depths = []
            for a, b in zip(pts[:-1], pts[1:]):
                d = b - a
                L = np.linalg.norm(d)
                if L < 1e-9:
                    continue
                nrm = np.array([-d[1], d[0]]) / L * 0.05
                m = (a + b) / 2
                lo = min(self.depth_at(*(m + nrm), r.side), self.depth_at(*(m - nrm), r.side))
                if lo < float("inf"):
                    depths.append(lo)
            if not depths:
                continue
            if min(depths) < o - 0.005:
                above.append((min(depths), pts))
            if max(depths) > o + 0.005:
                (partial if min(depths) < o + c - 0.005 else missed).append((max(depths), pts))
        for found, msg in (
                (above, "Layer '{n}': vát chém vào khối phía trên mép vát (mép lỗ ở sâu {d}, tên ghi {o})."),
                (partial, "Layer '{n}': mép lỗ ở sâu {d}, tên ghi {o} -> vát không trọn cạnh C{c}."),
                (missed, "Layer '{n}': mép lỗ ở sâu {d}, vát C{c} từ sâu {o} không chạm tới -> không có vát.")):
            for depth in sorted({round(d, 3) for d, _ in found}):
                hit = [pts for d, pts in found if round(d, 3) == depth]
                self.issues.append(Issue("warning", msg.format(n=n, d=fmt(depth), o=fmt(o), c=fmt(c)),
                                         n, tuple(hit[0][0]), hit))

    def laser_paths(self, layer: str) -> list[np.ndarray]:
        """Nét laser: đường vẽ + chữ (TEXT/MTEXT) đã đổi thành nét, toạ độ DXF."""
        return [s.pts for s in self.shapes.get(layer, [])] + self._text_paths(layer)

    def _text_paths(self, layer: str) -> list[np.ndarray]:
        """Chữ TEXT/MTEXT của layer thành đường: viền chữ (font TrueType) và nét đơn (font SHX)."""
        groups, strokes, _ = self._laser_texts(layer)
        return [v for group in groups for v in group] + strokes

    def _text_entities(self, layer: str) -> list:
        """TEXT/MTEXT của 1 layer: chữ rời và chữ nằm trong block (trừ block của bộ lắp ghép)."""
        src = getattr(self, "_laser_entities", None)
        if src is not None:
            return [e for e in src if e.dxf.layer == layer]
        return [e for name, e in self._all_texts() if name == layer]

    def _all_texts(self):
        """(layer, TEXT/MTEXT) của cả bản vẽ; chữ layer '0' trong block theo layer của block."""
        asm = {id(e) for e in getattr(self, "asm_inserts", [])}

        def walk(entities, inherit, depth):
            for e in entities:
                kind = e.dxftype()
                name = inherit if inherit and e.dxf.layer == "0" else e.dxf.layer
                if kind in ("TEXT", "MTEXT"):
                    yield name, e
                elif kind == "INSERT" and depth < 8 and id(e) not in asm:
                    try:
                        yield from walk(e.virtual_entities(), name, depth + 1)
                    except Exception:
                        pass

        return walk(self.doc.modelspace(), None, 0)

    def layers_in_plate(self) -> set[str]:
        """Layer phôi + layer có nét hoặc chữ nằm trong phạm vi phôi. Chưa có phôi: mọi layer."""
        if self.plate is None:
            return set(self.layers)
        zone = self.plate.buffer(0.01)
        out = {n for n, info in self.layers.items() if info.count or self.rule(n).kind == "PHOI"}
        for name, e in self._all_texts():
            if name in self.layers and name not in out and zone.intersects(Point(e.dxf.insert.x, e.dxf.insert.y)):
                out.add(name)
        return out

    def _shx_font(self, entity, attr, find):
        """Font SHX của kiểu chữ (`bigfont` = chữ Trung, `font` = chữ Latin), None nếu không cần / không thấy."""
        try:
            name = self.doc.styles.get(entity.dxf.get("style", "Standard")).dxf.get(attr, "")
        except Exception:
            return None
        folder = os.path.dirname(self.doc.filename or "")
        return find(name, [folder] if folder else [])

    def _laser_texts(self, layer: str) -> tuple[list[list[np.ndarray]], list[np.ndarray], set]:
        """(đường bao chữ theo nhóm – để biết nét nào là lỗ của chữ 'O', 'A'…, nét đơn, chữ thiếu font)."""
        if not hasattr(self, "_laser_cache"):
            self._laser_cache = {}
        if layer in self._laser_cache:
            return self._laser_cache[layer]
        out: list[list[np.ndarray]] = []
        strokes: list[np.ndarray] = []
        missing: set = set()
        try:
            from ezdxf.addons import MTextExplode, text2path
            tmp_blocks = []
            try:
                for idx, e in enumerate(self._text_entities(layer)):
                    plain = e.plain_text()
                    shx = self._shx_font(e, "font", find_unifont)
                    if shx or has_cjk(plain):
                        o, s, m = cjk_text_paths(self.doc, e, self._shx_font(e, "bigfont", find_bigfont), shx)
                        out += [g for g in o if g]
                        strokes += s
                        missing |= m
                        continue
                    texts = [e]
                    if e.dxftype() == "MTEXT":
                        tmp_name = f"JIG_TMP_{id(self)}_{idx}_{e.dxf.get('handle', '0')}"
                        if tmp_name in self.doc.blocks:
                            self.doc.blocks.delete_block(tmp_name, safe=False)
                        blk = self.doc.blocks.new(name=tmp_name)
                        tmp_blocks.append(tmp_name)
                        with MTextExplode(blk) as xpl:
                            xpl.explode(e, destroy=False)
                        texts = [v for v in blk if v.dxftype() == "TEXT"]
                    group = []
                    for t in texts:
                        for path in text2path.make_paths_from_entity(t):
                            for sp in path.sub_paths():
                                v = _to_xy(sp.flattening(distance=0.02, segments=3))     # ít đoạn: STEP nhẹ
                                if len(v) > 1:
                                    group.append(v)
                    if group:
                        out.append(group)
            finally:
                for tmp_name in tmp_blocks:
                    if tmp_name in self.doc.blocks:
                        self.doc.blocks.delete_block(tmp_name, safe=False)
        except Exception as e:
            traceback.print_exc()
            self._laser_failed[layer] = str(e) or type(e).__name__
        self._laser_cache[layer] = (out, strokes, missing)
        return self._laser_cache[layer]

    def engrave_region(self, side: str = "F"):
        """Vùng bị laser khắc chìm trên mặt F / B: ruột chữ (chẵn-lẻ) và rãnh theo các nét vẽ."""
        parts = []
        for n in self.layers_of("LASER"):
            if (self.rule(n).side or "F") != side:
                continue
            lines = [s.pts for s in self.shapes.get(n, [])]
            groups, strokes, _ = self._laser_texts(n)
            lines += strokes                        # font chữ Trung: nét đơn, không tô đặc
            for group in groups:
                fill = Polygon()
                for v in group:
                    if len(v) >= 4 and np.linalg.norm(v[0] - v[-1]) < 0.01:
                        ring = make_valid(Polygon(v))
                        fill = fill.symmetric_difference(unary_union(_polys(ring)))
                    else:
                        lines.append(v)              # font nét đơn: đường hở
                parts.append(fill)
            parts += [LineString(v).buffer(ENGRAVE_WIDTH / 2, quad_segs=2) for v in lines if len(v) > 1]
        if not parts or self.plate is None:
            return Polygon()
        region = unary_union(parts).intersection(self.plate).simplify(0.015)     # mỗi đoạn = 1 mặt STEP
        return unary_union([p for p in _polys(region) if p.area > 1e-3])

    def _check_laser(self):
        cnc = [n for n in self.layers_of("VTOOL") if is_cnc_engrave_layer(n)]
        for n in self.layers_of("LASER") + cnc:
            missing = self._laser_texts(n)[2]
            if n in self._laser_failed:
                self.issues.append(Issue("error", f"Layer '{n}': không dựng được chữ khắc ({self._laser_failed[n]}), "
                                                  "3D và STEP sẽ THIẾU chữ trên layer này.", n))
            if missing:
                self.issues.append(Issue("warning", f"Layer '{n}': thiếu font, không khắc được chữ "
                                                    f"'{''.join(sorted(missing))}'.", n))
        for n in self.layers_of("LASER") + cnc:
            side = self.rule(n).side if n in cnc else "F"
            cut = [self.regions[k] for k in self.layers_of(side, "THR") if k in self.regions]
            if not cut:
                continue
            cut = unary_union(cut)
            bad = []
            for pts in self.laser_paths(n):
                g = LineString(pts)
                if g.intersects(self.plate) and g.intersects(cut) and g.intersection(cut).length > 0.3 * g.length:
                    bad.append(pts)
            if bad:
                c = bad[0][0]
                self.issues.append(Issue("warning", f"Nét/chữ {'khắc CNC' if n in cnc else 'laser'} nằm trên vùng phay "
                                                    f"({n}): {len(bad)} nét.",
                                         n, (c[0], c[1]), bad))

    @property
    def errors(self):
        return [i for i in self.issues if i.level == "error"]


def near_edge(model: JigModel, a, b, rule: LayerRule):
    """Đoạn a-b của nét vát vẽ lệch ra ngoài mép (2 bên nét đều là khoảng trống): tìm mép gần nhất theo phương
    vuông góc. Trả về (khoảng lệch, pháp tuyến về phía vật liệu, độ sâu mép); None nếu không có mép nào trong
    phạm vi cho phép, hoặc 2 bên có 2 mép cách đều (không biết vát bên nào)."""
    # lệch từ C trở lên: dao không chạm mép; vẽ lệch đúng mức tối đa thì sai số chia cung không được làm hụt vài đoạn
    reach = min(rule.near + JOIN_TOL, (rule.chamfer or 0) - 0.01) if rule.near else 0.0
    d = b - a
    L = np.linalg.norm(d)
    if reach <= 0 or L < 1e-9:
        return None
    m = (a + b) / 2
    found = []
    for nrm in (np.array([-d[1], d[0]]) / L, np.array([d[1], -d[0]]) / L):
        deep = model.depth_at(*(m + nrm * 0.001), rule.side)
        lo = 0.0
        for hi in [*np.arange(0.1, reach, 0.1), reach + 0.001]:
            if model.depth_at(*(m + nrm * hi), rule.side) < deep - 1e-6:
                for _ in range(8):
                    mid = (lo + hi) / 2
                    if model.depth_at(*(m + nrm * mid), rule.side) < deep - 1e-6:
                        hi = mid
                    else:
                        lo = mid
                found.append((float(hi), nrm, model.depth_at(*(m + nrm * (hi + 0.001)), rule.side)))
                break
            lo = hi
    found.sort(key=lambda f: f[0])
    if not found or (len(found) == 2 and found[1][0] - found[0][0] < 0.02):
        return None
    return found[0]


def _edge_levels(rule: LayerRule) -> tuple[float, float]:
    """(độ sâu mép đúng tầm của nét vát, độ sâu thấp nhất mà nón vát offset .. offset + C còn chạm tới)."""
    # 'THR vat': mép ghi lệch mép thật vẫn vát, miễn nón vát còn chạm vật liệu
    lim = rule.offset + (rule.chamfer - 1e-3 if rule.fixed_offset else 1e-6)
    return lim, max(lim, min(rule.offset + rule.chamfer - 1e-3, rule.floor - 1e-6))


def chamfer_sides(model: JigModel, pts: np.ndarray, rule: LayerRule, lower: bool = True):
    """Với mỗi đoạn của nét vát, trả về pháp tuyến hướng về phía vật liệu (hoặc None).
    Quy tắc có `near` (layer VAT) thì nhận cả đoạn vẽ lệch ra ngoài mép.
    lower: nhận cả đoạn có mép thấp hơn `offset` (nét chạy qua bậc nông): dao đi 1 lượt cùng độ sâu nên mép thấp hơn
    h vẫn còn vát C - h, miễn nón vát (offset .. offset + C) còn chạm vật liệu."""
    side = rule.side
    eps = 0.05
    lim, deep = _edge_levels(rule)
    if not lower:
        deep = lim
    normals = []
    ok = 0
    for a, b in zip(pts[:-1], pts[1:]):
        d = b - a
        L = np.linalg.norm(d)
        if L < 1e-9:
            normals.append(None)
            continue
        nrm = np.array([-d[1], d[0]]) / L
        m = (a + b) / 2
        dl = model.depth_at(*(m + nrm * eps), side)
        dr = model.depth_at(*(m - nrm * eps), side)
        if dl <= lim < dr:
            normals.append(nrm)
            ok += 1
        elif dr <= lim < dl:
            normals.append(-nrm)
            ok += 1
        elif lim < min(dl, dr) <= deep and abs(dl - dr) > 1e-6:
            normals.append(nrm if dl < dr else -nrm)
            ok += 1
        else:
            hit = near_edge(model, a, b, rule) if rule.near and min(dl, dr) > lim else None
            if hit is not None and hit[2] <= deep and hit[0] + max(hit[2] - rule.offset, 0.0) < rule.chamfer - 1e-3:
                normals.append(hit[1])
                ok += 1
            else:
                normals.append(None)
    return normals if ok else None


def _path_circles(model: JigModel, pts: np.ndarray) -> list:
    """Đường tròn gốc chứa từng đoạn của nét vát (None = đoạn thẳng)."""
    from .solid import _circles, _seg_circles
    cache = model.__dict__.setdefault("_bands", {})
    if "circles" not in cache:
        cache["circles"] = _circles(model)
    return _seg_circles(pts, cache["circles"])


def split_path(model: JigModel, pts: np.ndarray, rule: LayerRule) -> np.ndarray:
    """Chia đoạn dài của nét vát ở chỗ 2 bên nét đổi độ sâu (nét chạy hết mép rồi ra lỗ thủng, qua bậc…), để mỗi đoạn chỉ
    còn 1 tình trạng: `chamfer_sides` chỉ xét điểm giữa đoạn. Điểm chia dây cung nằm đúng trên cung tròn gốc."""
    reach = min(rule.near + JOIN_TOL, (rule.chamfer or 0) - 0.01) if rule.near else 0.0
    lanes = (0.05, -0.05, reach, -reach) if reach > 0.05 else (0.05, -0.05)     # reach: nét vẽ lệch ra ngoài mép
    lengths = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    if not (lengths >= SPLIT_MIN).any():
        return pts
    out = [pts[0]]
    for a, b, L, arc in zip(pts[:-1], pts[1:], lengths, _path_circles(model, pts)):
        if L >= SPLIT_MIN:
            across = np.array([a[1] - b[1], b[0] - a[0]]) / L

            def state(t):
                at = a + np.asarray(t)[:, None] * (b - a)
                return np.array([model.depths_at(at + across * k, rule.side) for k in lanes]).T
            k = int(np.ceil(L / SPLIT_STEP))
            ts = (np.arange(k) + 0.5) / k
            st = state(ts)
            i = np.nonzero((st[1:] != st[:-1]).any(axis=1))[0]
            if len(i):
                lo, hi, first = ts[i], ts[i + 1], st[i]
                for _ in range(20):
                    mid = (lo + hi) / 2
                    same = (state(mid) == first).all(axis=1)
                    lo, hi = np.where(same, mid, lo), np.where(same, hi, mid)
                for p in (a + t * (b - a) for t in hi):
                    out.append(p if arc is None else arc[:2] + (p - arc[:2]) * arc[2] / np.linalg.norm(p - arc[:2]))
        out.append(b)
    return np.array(out)


def _strip_reach(model: JigModel, a, b, nr, rule: LayerRule) -> float:
    """Đoạn a-b của nét vát chạy trên khoảng trống, nối tiếp 1 mép đang vát ở a: dao còn chạm vật liệu của mép đó
    (thành lỗ nghiêng hoặc bo tròn) tới khoảng cách nào tính từ a. 0 = không chạm."""
    c = rule.chamfer - 0.02                                 # mép cách nét đúng bằng C: dao chỉ sượt qua, không tính là chạm
    u = (b - a) / np.linalg.norm(b - a)
    rest = Polygon([a, b, b + nr * c, a + nr * c])
    plate, holes, bands = model._depth_zones(rule.side)
    rest = rest.intersection(plate)
    deep = _edge_levels(rule)[1]
    for g in (*holes, *(g for d, g in bands if d > deep)):
        if g.intersects(rest):
            rest = rest.difference(g)
    start = LineString([a, a + nr * c])
    return max((float(((np.array(p.exterior.coords) - a) @ u).max()) for p in _polys(rest)
                if p.area > 1e-6 and p.distance(start) < 0.02), default=0.0)


def _run_out(model: JigModel, pts: list, normals: list, rule: LayerRule, closed: bool):
    """Kéo dài mặt vát ở cuối mỗi mép (theo chiều đi của nét) ra khoảng trống cho tới khi dao hết chạm vật liệu, như dao
    chạy thật. Dừng đúng chỗ tim dao ra khỏi mép thì phần vật liệu nằm chéo phía sau còn sót thành mũi nhọn.
    Chỉ dọn đầu mép (tối đa RUN_OUT x C): mép khác chạy song song gần đó không phải mép của nét này."""
    if closed and any(n is None for n in normals):          # bắt đầu ở đầu 1 mép: mép nằm vắt qua điểm nối không bị cắt
        k = next((i for i, n in enumerate(normals) if n is not None and normals[i - 1] is None), 0)
        pts, normals = [*pts[k:-1], *pts[:k + 1]], [*normals[k:], *normals[:k]]
    arcs = _path_circles(model, np.array(pts))
    deep = _edge_levels(rule)[1]
    i, room = 0, None                                       # room: còn được kéo thêm bao xa, None = đang ở mép thật
    while i < len(normals) - 1:
        if normals[i] is None or normals[i + 1] is not None:
            i, room = i + 1, None
            continue
        room = RUN_OUT * rule.chamfer if room is None else room
        a, b = pts[i + 1], pts[i + 2]
        before, d = a - pts[i], b - a
        L = float(np.linalg.norm(d))
        turn = before[0] * normals[i][1] - before[1] * normals[i][0]             # vật liệu ở bên trái / phải nét
        nr = np.array([-d[1], d[0]]) / L * (1.0 if turn > 0 else -1.0)
        m = (a + b) / 2
        i += 1
        if min(model.depth_at(*(m + nr * 0.05), rule.side), model.depth_at(*(m - nr * 0.05), rule.side)) <= deep:
            continue                                        # nét chạy vào giữa mặt phôi, không phải khoảng trống
        far = min(_strip_reach(model, a, b, nr, rule), room)
        room -= L
        more = far > L - 1e-3 and room > 0                  # hết đoạn vẫn còn chạm: xét tiếp đoạn sau
        if normals[i - 1] @ nr > 0.98:                      # luôn ló ra 1 chút, khỏi để lại vách mỏng sát thành lỗ
            far = max(far + 0.02, 0.05)
        if far < 0.005:
            continue
        normals[i] = nr
        if arcs[i] is None and far < L - SPLIT_MIN / 2:     # dây cung thì lấy cả dây để cung không bị vỡ
            pts.insert(i + 1, a + d / L * far)
            normals.insert(i + 1, None)
            arcs.insert(i + 1, None)
        if not more:
            i, room = i + 1, None
    return pts, normals


def chamfer_path(model: JigModel, pts: np.ndarray, rule: LayerRule, resample=None):
    """(điểm, pháp tuyến từng đoạn về phía vật liệu hoặc None) để dựng khối cắt vát dọc 1 nét; None nếu không vát được.
    Quy tắc phải đã biết độ sâu mép (`path_rule`). resample: hàm lấy lại điểm trên cung (STEP dạng lưới)."""
    drawn = shapely.STRtree(shapely.points(pts))
    pts = split_path(model, pts, rule)
    added = np.ones(len(pts), bool)
    added[drawn.query(shapely.points(pts), predicate="dwithin", distance=1e-7)[0]] = False
    added = {tuple(p) for p in pts[added]}
    if resample is not None:
        pts = resample(pts)
    pts = pts[np.r_[True, np.linalg.norm(np.diff(pts, axis=0), axis=1) > 1e-9]]
    normals = chamfer_sides(model, pts, rule)
    if normals is None:
        return None
    closed = len(normals) > 2 and np.allclose(pts[0], pts[-1])
    ps, ns = list(pts), list(normals)
    for _ in range(2):                                      # lần lượt 2 chiều đi
        ps, ns = _run_out(model, ps, ns, rule, closed)
        ps, ns = ps[::-1], ns[::-1]
    # bỏ các điểm vừa chia mà 2 bên cùng 1 tình trạng: mặt vát không bị chia vụn, dây cung trở lại như nét vẽ
    i = 1
    while i < len(ps) - 1:
        a, b = ns[i - 1], ns[i]
        if tuple(ps[i]) in added and (a is None) == (b is None) and (a is None or a @ b > 0.9):
            if a is not None:
                d = ps[i + 1] - ps[i - 1]
                nr = np.array([-d[1], d[0]]) / np.linalg.norm(d)
                ns[i - 1] = nr if nr @ a > 0 else -nr
            del ps[i], ns[i]
        else:
            i += 1
    return np.array(ps), ns


def has_lower_edge(model: JigModel, pts: np.ndarray, rule: LayerRule) -> bool:
    """Nét vát (đã biết độ sâu mép) có đoạn chạy trên mép thấp hơn `offset`, vd 'vat C1' đi qua bậc F0.2."""
    if rule.fixed_offset:
        return False
    pts = split_path(model, pts, rule)
    every, level = chamfer_sides(model, pts, rule), chamfer_sides(model, pts, rule, lower=False)
    return every is not None and (level is None or any(
        a is not None and (b is None or a @ b < 0.99) for a, b in zip(every, level)))


def path_rule(model: JigModel, pts: np.ndarray, rule: LayerRule) -> LayerRule | None:
    """Quy tắc vát áp cho 1 nét. Tên layer không ghi độ sâu mép (vd 'VAT C2.8 BOT') mà nét nằm
    trong hốc cùng mặt (mép thấp hơn mặt phôi) -> tự lấy độ sâu mép từ phía vật liệu.
    Nét nằm đúng trên mép được ưu tiên; không có mới xét nét vẽ lệch ra ngoài mép (`rule.near`).
    Trả về None nếu nét không thuộc mép phay nào."""
    found = _path_rule(model, pts, rule)
    if found is None:                       # điểm giữa mọi đoạn đều nằm ngoài mép: xét kỹ từng khúc của đoạn dài
        parts = split_path(model, pts, rule)
        found = _path_rule(model, parts, rule) if len(parts) > len(pts) else None
    return found


def _path_rule(model: JigModel, pts: np.ndarray, rule: LayerRule) -> LayerRule | None:
    if rule.near:
        exact = _path_rule(model, pts, replace(rule, near=0.0))
        if exact is not None:
            return replace(exact, near=rule.near)
        hits = [near_edge(model, a, b, rule) for a, b in zip(pts[:-1], pts[1:])]
        depths = [round(h[2], 4) for h in hits if h is not None]
        if not depths:
            return None
        if not rule.offset:
            rule = replace(rule, offset=max(set(depths), key=lambda k: (depths.count(k), -k)), notes=[])
        return rule if chamfer_sides(model, pts, rule, lower=False) is not None else None
    if chamfer_sides(model, pts, rule, lower=False) is not None:
        return rule
    if rule.offset or rule.fixed_offset:
        return None          # đã ghi rõ độ sâu mép (hoặc 'THR vat') -> không đoán
    eps = 0.05
    count: dict[float, int] = {}
    for a, b in zip(pts[:-1], pts[1:]):
        d = b - a
        L = np.linalg.norm(d)
        if L < 1e-9:
            continue
        nrm = np.array([-d[1], d[0]]) / L
        m = (a + b) / 2
        dl = model.depth_at(*(m + nrm * eps), rule.side)
        dr = model.depth_at(*(m - nrm * eps), rule.side)
        lo = min(dl, dr)
        if abs(dl - dr) > 1e-6 and 1e-6 < lo < float("inf"):
            k = round(lo, 4)
            count[k] = count.get(k, 0) + 1
    if not count:
        return None
    r2 = replace(rule, offset=max(count, key=count.get), notes=[])
    return r2 if chamfer_sides(model, pts, r2, lower=False) is not None else None


def nested_region(polys: list[Polygon]):
    """Vùng phay theo cấp lồng nhau trên cùng 1 layer.

    Cấp 0 (ngoài cùng) phay, cấp 1 giữ lại, cấp 2 phay, ... :
      1 biên dạng      -> phay bên trong
      2 lồng nhau      -> phay phần giữa 2 nét
      3 lồng nhau      -> phay giữa 2 nét ngoài + bên trong vòng trong cùng
    Các biên dạng cắt chéo nhau (không chứa nhau) cùng cấp -> gộp lại.
    """
    if not polys:
        return None
    shells = [Polygon(p.exterior) for p in polys]
    pieces = []
    for i, kids in nest_groups(polys):
        k = [shells[j] for j in kids]
        pieces.append(shells[i].difference(unary_union(k)) if k else shells[i])
    return unary_union(pieces)


def nest_groups(polys: list[Polygon]):
    """[(chỉ số biên phay, [chỉ số biên con giữ lại]), ...] theo cấp lồng nhau."""
    shells = [Polygon(p.exterior) for p in polys]
    grown = [s.buffer(1e-6) for s in shells]
    areas = [s.area for s in shells]
    bnds = [s.bounds for s in shells]
    n = len(shells)

    def _contains(j: int, i: int) -> bool:
        bj, bi = bnds[j], bnds[i]
        return (areas[j] > areas[i]
                and bj[0] <= bi[0] + 1e-5 and bj[1] <= bi[1] + 1e-5
                and bj[2] >= bi[2] - 1e-5 and bj[3] >= bi[3] - 1e-5
                and grown[j].contains(shells[i]))

    level = [sum(1 for j in range(n) if j != i and _contains(j, i)) for i in range(n)]
    out = []
    for i in range(n):
        if level[i] % 2:
            continue
        kids = [j for j in range(n) if level[j] == level[i] + 1 and _contains(i, j)]
        out.append((i, kids))
    return out


def _rev_seg(sg):
    if sg[0] == "L":
        return ("L", sg[2], sg[1])
    if sg[0] == "A":
        return ("A", sg[3], sg[2], sg[1])
    return sg


def chain_segs(pieces, tol=JOIN_TOL):
    """Nối các đoạn đường dao [(pts, segs)] thành chuỗi liên tục. Trả về [(segs, kín?)]."""
    items = [list(sg) for _, sg in pieces if sg]
    out = []
    for sg in items:
        if sg[0][0] == "C":
            out.append((sg, True))
    items = [sg for sg in items if sg[0][0] != "C"]
    used = [False] * len(items)
    S = lambda sg: np.array(sg[0][1])          # noqa: E731
    E = lambda sg: np.array(sg[-1][-1])        # noqa: E731
    for i in range(len(items)):
        if used[i]:
            continue
        used[i] = True
        ch = items[i]
        grown = True
        while grown and np.linalg.norm(S(ch) - E(ch)) > tol:
            grown = False
            for j in range(len(items)):
                if used[j]:
                    continue
                q = items[j]
                if np.linalg.norm(E(ch) - S(q)) <= tol:
                    ch = ch + q
                elif np.linalg.norm(E(ch) - E(q)) <= tol:
                    ch = ch + [_rev_seg(x) for x in reversed(q)]
                elif np.linalg.norm(S(ch) - E(q)) <= tol:
                    ch = q + ch
                elif np.linalg.norm(S(ch) - S(q)) <= tol:
                    ch = [_rev_seg(x) for x in reversed(q)] + ch
                else:
                    continue
                used[j] = True
                grown = True
                break
        # khép các mối nối cho khít tuyệt đối
        for k in range(1, len(ch)):
            prev_end = ch[k - 1][-1]
            ch[k] = (ch[k][0], prev_end) + tuple(ch[k][2:])
        closed = np.linalg.norm(S(ch) - E(ch)) <= tol
        if closed:
            last = ch[-1]
            ch[-1] = last[:-1] + (ch[0][1],)
        out.append((ch, bool(closed)))
    return out


def _floor2(x):
    return np.floor(x * 100 + 1e-6) / 100


def v_gap(rho, zf, zt, a, z_top: float = 0.0):
    """Bề dày nhỏ nhất giữa mặt nón dao V / mặt vát và góc hốc mặt đối diện (mặt cắt vuông góc đường dao).

    Toạ độ (r, z): r = khoảng cách ngang tới đường tâm dao, z = độ sâu tính từ mặt có vát.
    Mặt nón: đoạn từ mũi (0, zt) đi lên theo nửa góc a tới mép trên ((zt - z_top)*tan(a), z_top).
    Góc hốc: (rho, zf), hốc chiếm z >= zf, r >= rho. Âm = dao ăn vào hốc (thủng).
    """
    if zf < zt and rho < (zt - max(zf, z_top)) * np.tan(a):   # góc hốc nằm trong vùng mặt vát cắt
        return -1.0
    h = max(0.0, zt - z_top)
    vx, vz = h * np.tan(a), -h                  # vector mũi -> đầu trên mặt vát
    px, pz = rho, zf - zt
    L2 = vx * vx + vz * vz
    t = max(0.0, min(1.0, (px * vx + pz * vz) / L2)) if L2 > 0 else 0.0
    return float(np.hypot(px - t * vx, pz - t * vz))


def _arc_circle(p0, pm, p1):
    """Tâm, bán kính và chiều (+1 CCW / -1 CW) của cung 3 điểm."""
    ax, ay = pm[0] - p0[0], pm[1] - p0[1]
    bx, by = p1[0] - p0[0], p1[1] - p0[1]
    d = 2.0 * (ax * by - ay * bx)
    if abs(d) < 1e-9:
        return None
    ux = (by * (ax * ax + ay * ay) - ay * (bx * bx + by * by)) / d
    uy = (ax * (bx * bx + by * by) - bx * (ax * ax + ay * ay)) / d
    return (p0[0] + ux, p0[1] + uy), math.hypot(ux, uy), (1.0 if d > 0 else -1.0)


def _seg_tangent(sg, at_end: bool):
    """Vector tiếp tuyến đơn vị tại đầu/cuối đoạn ('L'|'A')."""
    if sg[0] == "L":
        v = np.subtract(sg[2], sg[1])
    else:
        info = _arc_circle(sg[1], sg[2], sg[3])
        if info is None:
            v = np.subtract(sg[3], sg[1])
        else:
            c, _, sign = info
            pt = sg[3] if at_end else sg[1]
            rv = np.subtract(pt, c)
            v = np.array([-rv[1], rv[0]]) * sign
    ln = float(np.linalg.norm(v))
    return v / ln if ln > 1e-9 else None


def _small_corners_segs(segs: list, is_pocket: bool, r_min: float) -> list[tuple[float, float, float]]:
    """Tìm góc lõm sắc hoặc cung lõm có R < r_min trên biên dạng gốc (C/L/A)."""
    if len(segs) == 1 and segs[0][0] == "C":
        _, ctr, rad = segs[0]
        return [(ctr[0], ctr[1], rad)] if is_pocket and rad < r_min - 1e-3 else []
    pts = []
    for sg in segs:
        pts.append(sg[1])
        if sg[0] == "A":
            pts.append(sg[2])
    if len(pts) < 3:
        return []
    arr = np.array(pts, float)
    signed_area = 0.5 * float(np.sum(arr[:, 0] * np.roll(arr[:, 1], -1) - np.roll(arr[:, 0], -1) * arr[:, 1]))
    orient_sign = 1.0 if signed_area >= 0 else -1.0
    want = orient_sign if is_pocket else -orient_sign
    bad = []
    m = len(segs)
    for k, sg in enumerate(segs):
        if sg[0] == "A":
            info = _arc_circle(sg[1], sg[2], sg[3])
            if info is not None:
                _, rad, arc_sign = info
                if arc_sign * want > 0 and rad < r_min - 1e-3:
                    bad.append((float(sg[2][0]), float(sg[2][1]), max(rad, 0.5)))
        t_out = _seg_tangent(sg, True)
        t_in = _seg_tangent(segs[(k + 1) % m], False)
        if t_out is not None and t_in is not None:
            cross = float(t_out[0] * t_in[1] - t_out[1] * t_in[0])
            dot = float(np.clip(t_out @ t_in, -1.0, 1.0))
            ang = math.atan2(cross, dot)
            if ang * want > math.radians(15):
                corner = sg[-1]
                bad.append((float(corner[0]), float(corner[1]), max(r_min, 0.5)))
    return bad


def _small_corners_poly(poly: Polygon, is_pocket: bool, r_min: float) -> list[tuple[float, float, float]]:
    """Dự phòng khi không có segs gốc: phát hiện góc nhọn rõ rệt trên đa giác đã làm phẳng."""
    coords = np.array(poly.simplify(0.02, preserve_topology=True).exterior.coords[:-1], float)
    if len(coords) < 3:
        return []
    signed_area = 0.5 * float(np.sum(coords[:, 0] * np.roll(coords[:, 1], -1)
                                     - np.roll(coords[:, 0], -1) * coords[:, 1]))
    want = (1.0 if signed_area >= 0 else -1.0) * (1.0 if is_pocket else -1.0)
    bad = []
    m = len(coords)
    for k in range(m):
        u = coords[k] - coords[(k - 1) % m]
        v = coords[(k + 1) % m] - coords[k]
        lu, lv = float(np.linalg.norm(u)), float(np.linalg.norm(v))
        if lu < 0.2 or lv < 0.2:
            continue
        ang = math.atan2(u[0] * v[1] - u[1] * v[0], float(u @ v))
        if ang * want > math.radians(35):
            bad.append((float(coords[k][0]), float(coords[k][1]), max(r_min, 0.5)))
    return bad


def issue_points_3d(model: "JigModel", iss: Issue):
    """Vị trí mũi tên 3D của cảnh báo, theo tọa độ khối 3D (gốc = góc phôi).

    Trả về [(x, y, z, mat_sau)]: z là mặt đã phay tại điểm đó; mat_sau=True -> mũi tên chỉ từ dưới lên.
    """
    if model.plate is None:
        return []
    spots = [tuple(sp) for sp in (iss.spots or [])]
    if not spots and iss.where:
        spots = [(*iss.where, 1.0)]
    T = model.thickness
    r = model.rule(iss.layer) if iss.layer in model.layers else None
    side = None
    if r is not None and r.kind in ("F", "B"):
        side = r.kind
    elif r is not None and (r.kind in ("VAT", "DAO", "VTOOL") or (r.kind == "THR" and r.chamfer)):
        side = r.side
    x0, y0, _, _ = model.plate.bounds
    out = []
    for x, y, rad in spots:
        back = side == "B" if side else _back_side_near(model, x, y, rad)
        d = model.depth_at(x, y, "B" if back else "F")
        if d == float("inf"):
            d = 0.0
        out.append((x - x0, y - y0, d if back else T - d, back))
    return out


def _back_side_near(model, x, y, rad) -> bool:
    """Lỗi không gắn layer (thành mỏng…): xem quanh vị trí, phay mặt sau sâu hơn mặt trước -> chỉ từ mặt sau."""
    k = min(max(rad, 0.5), 5.0) + 0.5
    dF = dB = 0.0
    for a in np.linspace(0, 2 * np.pi, 16, endpoint=False):
        px, py = x + k * np.cos(a), y + k * np.sin(a)
        f, b = model.depth_at(px, py, "F"), model.depth_at(px, py, "B")
        if f != float("inf"):
            dF = max(dF, f)
        if b != float("inf"):
            dB = max(dB, b)
    return dB > dF


def _spots(ps):
    """Điểm chỉ mũi tên cho từng vùng: điểm nằm trong vùng, bán kính theo kích thước vùng."""
    out = []
    for p in ps:
        c = p.representative_point()
        x0, y0, x1, y1 = p.bounds
        out.append((c.x, c.y, max(x1 - x0, y1 - y0) / 2))
    out.sort(key=lambda t: (-round(t[1], 0), t[0]))   # trên xuống, trái sang
    return out


def _cross(p, s=1.0):
    x, y = p
    return np.array([[x - s, y - s], [x + s, y + s], [x, y], [x - s, y + s], [x + s, y - s]])


def _outline(geom):
    out = []
    for p in _polys(geom):
        out.append(np.array(p.exterior.coords))
        out += [np.array(i.coords) for i in p.interiors]
    return out
