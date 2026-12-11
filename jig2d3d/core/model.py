"""Đọc DXF, dựng vùng gia công 2D và kiểm tra lỗi bản vẽ."""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import ezdxf
import numpy as np
from ezdxf import path as ezpath
from shapely import make_valid
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union

from .rules import CLOSED_KINDS, CUT_KINDS, LayerRule, fmt, parse_layer

FLATTEN = 0.01      # sai số chia cung tròn (mm)
JOIN_TOL = 0.02     # khe hở được tự nối (mm)
CURVE_TYPES = {"LINE", "ARC", "CIRCLE", "ELLIPSE", "LWPOLYLINE", "POLYLINE", "SPLINE"}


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


def _is_frame_insert(e, kind: str = "LAPGHEP") -> bool:
    """INSERT của block có tên 'lapghep' / 'xuatbanve' (người dùng đặt cả khung thành 1 block)."""
    return e.dxftype() == "INSERT" and parse_layer(e.dxf.name).kind == kind


def _entity_shapes(e, layer_override: str | None = None):
    t = e.dxftype()
    if t == "INSERT":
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
    try:
        p = ezpath.make_path(e)
    except Exception:
        return
    layer = layer_override or e.dxf.layer
    subs = list(p.sub_paths()) if p.has_sub_paths else [p]
    for sp in subs:
        pts = _to_xy(sp.flattening(distance=FLATTEN))
        if len(pts) < 2:
            continue
        closed = bool(np.linalg.norm(pts[0] - pts[-1]) < 1e-6)
        if t == "CIRCLE" or (t in ("LWPOLYLINE", "POLYLINE")
                             and (getattr(e, "closed", False) or getattr(e, "is_closed", False))):
            closed = True
        if t == "ELLIPSE" and e.dxf.start_param == 0 and abs(e.dxf.end_param - 2 * np.pi) < 1e-9:
            closed = True
        if closed and np.linalg.norm(pts[0] - pts[-1]) > 1e-9:
            pts = np.vstack([pts, pts[:1]])
        segs = _native_segs(e, closed) if not p.has_sub_paths else None
        yield Shape(layer, pts, closed, t, e.dxf.get("handle", ""), segs)


def _native_segs(e, closed=True):
    """Đoạn thẳng / cung tròn gốc của nét kín: ('L', p0, p1), ('A', p0, pmid, p1), ('C', tâm, r)."""
    from ezdxf.math import bulge_to_arc
    t = e.dxftype()
    try:
        ext = e.dxf.get("extrusion", (0, 0, 1))
        if abs(ext[2] - 1) > 1e-9:
            return None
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


def _chain(shapes: list[Shape], tol: float):
    """Nối các nét hở thành chuỗi. Trả về (chuỗi_kín, chuỗi_hở)."""
    pool = [s.pts for s in shapes]
    used = [False] * len(pool)
    closed, opened = [], []
    for i in range(len(pool)):
        if used[i]:
            continue
        used[i] = True
        chain = pool[i].copy()
        grown = True
        while grown and np.linalg.norm(chain[0] - chain[-1]) > tol:
            grown = False
            for j in range(len(pool)):
                if used[j]:
                    continue
                q = pool[j]
                if np.linalg.norm(chain[-1] - q[0]) <= tol:
                    chain = np.vstack([chain, q[1:]])
                elif np.linalg.norm(chain[-1] - q[-1]) <= tol:
                    chain = np.vstack([chain, q[::-1][1:]])
                elif np.linalg.norm(chain[0] - q[-1]) <= tol:
                    chain = np.vstack([q[:-1], chain])
                elif np.linalg.norm(chain[0] - q[0]) <= tol:
                    chain = np.vstack([q[::-1][:-1], chain])
                else:
                    continue
                used[j] = True
                grown = True
                break
        if len(chain) > 2 and np.linalg.norm(chain[0] - chain[-1]) <= tol:
            chain[-1] = chain[0]
            closed.append(chain)
        else:
            opened.append(chain)
    return closed, opened


def _polys(geom):
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon) and not g.is_empty]


class JigModel:
    def __init__(self, path: str):
        self.path = path
        self.doc = ezdxf.readfile(path)
        self.min_wall = 0.6     # thành ngang tối thiểu (thành đứng giữa 2 hốc / hốc với mép phôi)
        self.min_floor = 0.6    # đế tối thiểu (phần còn lại theo chiều dày)
        self.min_step_chamfer = 0.6   # chỗ mỏng nhất giữa hạ bậc 1 mặt và mặt vát ở mặt kia
        self.overrides: dict[str, LayerRule] = {}
        self.plate_hint: Polygon | None = None   # file nhiều linh kiện: chọn đúng viền phôi này thay vì viền lớn nhất
        self.layers: dict[str, LayerInfo] = {}
        self.shapes: dict[str, list[Shape]] = {}
        self._read()
        self.analyze()

    # ------------------------------------------------------------------ đọc
    def _read(self):
        doc = self.doc
        totals: dict[str, int] = {}
        per = [(e, list(_entity_shapes(e))) for e in doc.modelspace()]
        # khung 'xuatbanve': chỉ những gì nằm hẳn trong khung mới được xuất (nét rời khít nhau cũng được)
        export_ins = [e for e, _ in per if _is_frame_insert(e, "XUAT")]
        marks = [s for e, ss in per
                 if e in export_ins or (e.dxftype() != "INSERT" and parse_layer(e.dxf.layer).kind == "XUAT")
                 for s in ss]
        self.export_marked = bool(marks)     # bản vẽ có dùng khung xuất (kể cả khung vẽ hở)
        rings = [s.pts for s in marks if s.closed] + _chain([s for s in marks if not s.closed], JOIN_TOL)[0]
        frames = [Polygon(r) for r in rings if len(r) >= 4]
        self.export_frames = [p for p in frames if p.is_valid and p.area > 1.0]
        self._export_area = unary_union(self.export_frames)
        # khung lắp ghép: nét kín (không phải block) trên layer 'lapghep'
        self.asm_frames: list[Polygon] = []
        self.asm_inserts: list = []     # block nằm trong khung -> bộ lắp ghép, không đọc như linh kiện thường
        self.asm_loose = 0              # đối tượng không phải block nằm trong khung (bị bỏ qua)
        asm_at: list = []               # tâm của từng block trong asm_inserts
        frame_ins = [e for e, _ in per if _is_frame_insert(e)]     # block đặt tên 'lapghep' chứa khung
        for e, ss in per:
            if (e.dxftype() != "INSERT" and parse_layer(e.dxf.layer).kind == "LAPGHEP") or e in frame_ins:
                for s in ss:
                    if s.closed and len(s.pts) >= 4:
                        p = Polygon(s.pts)
                        if p.is_valid and p.area > 1.0:
                            self.asm_frames.append(p)
        for e, ss in per:
            totals[e.dxf.layer] = totals.get(e.dxf.layer, 0) + 1
            if e in frame_ins or e in export_ins:
                continue                # chính khối khung: không đọc như linh kiện
            is_ins = e.dxftype() == "INSERT"
            kind = None if is_ins else parse_layer(e.dxf.layer).kind
            if self.asm_frames and kind not in ("LAPGHEP", "XUAT") and (is_ins or ss):
                if ss:
                    a = np.vstack([s.pts for s in ss])
                    c = Point((a[:, 0].min() + a[:, 0].max()) / 2, (a[:, 1].min() + a[:, 1].max()) / 2)
                else:
                    c = Point(e.dxf.insert.x, e.dxf.insert.y)
                if any(f.contains(c) for f in self.asm_frames):
                    if is_ins:
                        self.asm_inserts.append(e)
                        asm_at.append(c)
                    else:
                        self.asm_loose += 1
                    continue
            for s in ss:
                self.shapes.setdefault(s.layer, []).append(s)
        self.asm_skipped = 0            # khung lắp ghép có block nhưng không nằm hẳn trong khung xuất
        if self.export_marked:
            chosen = [f for f in self.asm_frames if self.in_export(f)]
            self.asm_skipped = sum(1 for f in self.asm_frames
                                   if f not in chosen and any(f.contains(c) for c in asm_at))
            self.asm_inserts = [e for e, c in zip(self.asm_inserts, asm_at) if any(f.contains(c) for f in chosen)]
        for lay in doc.layers:
            name = lay.dxf.name
            self.layers[name] = LayerInfo(name, abs(lay.color), parse_layer(name),
                                          total=totals.get(name, 0))
        for name in set(totals) | set(self.shapes):
            if name not in self.layers:
                self.layers[name] = LayerInfo(name, 7, parse_layer(name), total=totals.get(name, 0))
        units = doc.header.get("$INSUNITS", 0)
        self.units_ok = units in (0, 4)
        self.units = units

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

    # ------------------------------------------------------------ phân tích
    def analyze(self):
        self.issues: list[Issue] = []
        self.plate: Polygon | None = None
        self.thickness: float | None = None
        self.regions: dict[str, object] = {}     # layer -> vùng (shapely) đã chẵn-lẻ
        self.polys: dict[str, list[Polygon]] = {}
        self.segs: dict[str, list] = {}           # đoạn gốc tương ứng từng polygon (hoặc None)
        self.plate_segs = None
        self.open_paths: dict[str, list[np.ndarray]] = {}   # VAT, LASER
        self._rim: dict[str, bool] = {}
        self._bands: dict[str, list] = {}
        self.open_lines: list = []   # [(layer, LineString)] nét hở
        self.steps: dict[str, list] = {}
        add = self.issues.append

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

        def inside(s: Shape):
            g = LineString(s.pts) if len(s.pts) > 1 else Point(s.pts[0])
            if g.intersects(zone):
                return True
            # nét kín bao trùm cả phôi (vẽ to hơn phôi) -> vẫn xét: phay toàn bộ bên trong nét
            return bool(s.closed and len(s.pts) > 2 and make_valid(Polygon(s.pts)).contains(self.plate))

        for n, info in self.layers.items():
            info.count = sum(1 for s in self.shapes.get(n, []) if inside(s))

        # --- vùng gia công
        rim_cands = []
        for n in self.layers_of(*CLOSED_KINDS):
            r = self.rule(n)
            if r.kind == "PHOI":
                continue
            polys, segs = self._closed_polys(n, filt=inside)
            if r.kind in ("F", "B") and (r.rim or (r.rim is None and self._is_rim(polys))):
                rim_cands.append(n)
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
        self._decide_rims(rim_cands, T)
        for n in self.layers_of("VAT", "LASER"):
            self.open_paths[n] = [s.pts for s in self.shapes.get(n, []) if inside(s)]
        self.tool_paths: dict[str, list] = {}   # VTOOL: [(pts, segs)]
        for n in self.layers_of("VTOOL"):
            self.tool_paths[n] = [(s.pts, s.segs) for s in self.shapes.get(n, []) if inside(s)]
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
        self._check_chamfers()
        self._check_laser()
        for n, info in self.layers.items():
            if self.rule(n).kind == "IGNORE" and info.count and n not in ("0", "Defpoints"):
                add(Issue("info", f"Layer '{n}' có {info.count} nét trong phôi nhưng không nhận dạng "
                                  "-> bỏ qua. Đổi loại ở bảng layer nếu cần.", n))
        order = {"error": 0, "warning": 1, "info": 2}
        self.issues.sort(key=lambda i: order[i.level])

    def _plate_cands(self):
        """Mọi nét kín trên layer PHOI: [(polygon, layer, segs)]."""
        cands = []
        for n in self.layers_of("PHOI"):
            closed, segs = self._closed_polys(n, report=False)
            cands += [(p, n, sg) for p, sg in zip(closed, segs)]
        return cands

    def _decide_rims(self, cands, T):
        """Layer F/B có nét viền (nét kín lớn bao gần hết phôi, sát mép phôi) -> mặc định phay VIỀN NGOÀI.

        Vùng phay = phần giữa mép phôi và nét viền; các nét nằm trong viền xử lý theo cấp lồng nhau như
        bình thường (1 nét -> phay trong, 2 nét lồng -> phay giữa, ...). Nét nằm ngoài viền (trong dải viền)
        đã được phay sẵn nên không ảnh hưởng. Ghi 'TRONG' vào tên layer để phay bên trong nét viền.
        """
        for n in cands:
            r = self.rule(n)
            polys, segs = self.polys[n], self.segs[n]
            if not polys:
                continue
            rim = max(range(len(polys)), key=lambda k: polys[k].area)
            shell = Polygon(polys[rim].exterior)
            if shell.buffer(1e-6).contains(self.plate):
                # nét ngoài cùng bao trùm cả phôi -> không có dải viền: theo quy tắc lồng nhau thường
                self.issues.append(Issue(
                    "info", f"Layer '{n}': nét ngoài cùng bao trùm cả phôi -> phay toàn bộ bên trong, "
                            "các nét con là đảo giữ lại (bỏ qua chữ VIEN).", n))
                continue
            if shell.area < 0.5 * self.plate.area:
                # ghi VIEN nhưng không có nét viền lớn -> mép phôi là viền: phay hết, các nét là đảo
                rim = None
                shell = self.plate
            grown = shell.buffer(1e-6)
            keep = [k for k in range(len(polys)) if k == rim or grown.contains(Polygon(polys[k].exterior))]
            for k in range(len(polys)):
                if k not in keep and Polygon(polys[k].exterior).intersection(shell).area > 1e-4:
                    c = polys[k].representative_point()
                    self.issues.append(Issue(
                        "warning", f"Layer '{n}': nét cắt qua nét viền -> bỏ qua nét này.", n,
                        (c.x, c.y), _outline(polys[k])))
            keep.sort(key=lambda k: k != rim)
            if rim is None:     # không có nét viền: các nét là đảo nằm thẳng trong vùng phay
                keep.sort(key=lambda k: -polys[k].area)
            big = self.plate.buffer(1.0, join_style=2)
            r_polys = [big] + [polys[k] for k in keep]
            self.polys[n], self.segs[n] = r_polys, [None] + [segs[k] for k in keep]
            self.regions[n] = nested_region(r_polys)
            self._rim[n] = True
            why = "tên layer có chữ VIEN" if r.rim else "quy tắc mặc định"
            self.issues.append(Issue(
                "info", f"Layer '{n}': nét kín lớn sát mép phôi -> hiểu là phay viền ngoài (giữa mép phôi "
                        f"và nét) vì {why}. Muốn phay bên trong thì thêm chữ TRONG vào tên layer.", n))

    def _is_rim(self, polys) -> bool:
        """Biên dạng ngoài cùng của layer chạy song song, sát mép phôi (phay viền)."""
        if not polys:
            return False
        p = max(polys, key=lambda q: q.area)
        shell = Polygon(p.exterior)
        x0, y0, x1, y1 = self.plate.bounds
        lim = 0.1 * min(x1 - x0, y1 - y0)
        if shell.area < 0.5 * self.plate.area or not self.plate.buffer(0.01).contains(shell):
            return False
        if shell.exterior.hausdorff_distance(self.plate.exterior) > lim:
            return False
        # có nét trong chiếm >= 50% diện tích nét ngoài -> là cụm nét lồng nhau (quy tắc 2/3 nét), không phải viền
        grown = shell.buffer(1e-6)
        for q in polys:
            if q is not p and grown.contains(Polygon(q.exterior)) and Polygon(q.exterior).area >= 0.5 * shell.area:
                return False
        return True

    def _closed_polys(self, layer, filt=None, report=True):
        shapes = [s for s in self.shapes.get(layer, []) if filt is None or filt(s)]
        closed = [(s.pts, s.segs) for s in shapes if s.closed]
        loose = [s for s in shapes if not s.closed]
        if loose:
            joined, opened = _chain(loose, JOIN_TOL)
            if report and joined:
                self.issues.append(Issue("info", f"Layer '{layer}': tự nối {len(loose) - len(opened)} nét rời "
                                                 f"thành {len(joined)} đường kín.", layer,
                                         tuple(joined[0][0]), joined))
            closed += [(j, None) for j in joined]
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
                        if j == 0 and getattr(self, "_rim", {}).get(m):
                            continue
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
            opened = mat.buffer(-w / 2, join_style=2).buffer(w / 2, join_style=2)
            for p in _polys(mat.difference(opened.buffer(1e-4))):
                if p.area < 0.5 * w * w:
                    continue
                try:
                    from shapely import maximum_inscribed_circle
                    width = 2 * maximum_inscribed_circle(p, 0.02).length
                except Exception:
                    width = 2 * p.area / max(p.length, 1e-9)
                if width < 0.05 or width >= w - 1e-3:
                    continue
                for k, (w0, q) in enumerate(found):
                    if q.intersects(p):
                        found[k] = (min(w0, width), q.union(p))
                        break
                else:
                    found.append((width, p))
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

    def _chamfer_tools(self):
        """Các mặt vát: [(layer, mặt, nửa góc rad, độ sâu mũi tính từ mặt đó, MultiLineString)].

        VTOOL: dao V thật. VAT Cc (+offset): coi như dao V90 mũi sâu offset + c chạy dọc nét vát.
        """
        out = []
        for n in self.layers_of("VTOOL"):
            r = self.rule(n)
            ls = [pts for pts, _ in self.tool_paths.get(n, []) if len(pts) > 1]
            if r.angle and r.depth and 10 <= r.angle < 180 and ls:
                out.append((n, r.side, np.radians(r.angle / 2), r.depth, MultiLineString(ls)))
        for n in self.layers_of("VAT"):
            r = self.rule(n)
            if not r.chamfer:
                continue
            by_off: dict[float, list] = {}     # nhóm nét theo độ sâu mép (tự nhận theo từng nét)
            for pts in self.open_paths.get(n, []):
                if len(pts) > 1:
                    pr = path_rule(self, pts, r) or r
                    by_off.setdefault(pr.offset, []).append(pts)
            for off, ls in by_off.items():
                out.append((n, r.side, np.pi / 4, off + r.chamfer, MultiLineString(ls)))
        return out

    def _check_step_chamfer(self, T):
        """Hạ bậc mặt này - mặt vát (dao V / VAT) mặt kia: chỗ mỏng nhất < giới hạn -> cảnh báo."""
        lim = self.min_step_chamfer
        name = {"F": "mặt trước", "B": "mặt sau"}
        for n, side, a, zt, lines in self._chamfer_tools():
            opp = "B" if side == "F" else "F"
            for d, g in self.depth_bands(opp):
                g = g.intersection(self.plate)
                if g.is_empty or d <= 0:
                    continue
                zf = T - d                          # đáy hốc mặt kia, tính từ mặt có vát
                f = lambda rho: v_gap(rho, zf, zt, a)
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

    def depth_at(self, x, y, side="F"):
        """Độ sâu đã phay tại điểm (x, y) tính từ mặt F hoặc B. Thủng -> inf."""
        pt = Point(x, y)
        if not self.plate.covers(pt):
            return float("inf")
        for n in self.layers_of("THR"):
            if n in self.regions and self.regions[n].covers(pt):
                return float("inf")
        for d, g in self.depth_bands(side):
            if g.covers(pt):
                return d
        return 0.0

    def _check_chamfers(self):
        for n in self.layers_of("VAT"):
            r = self.rule(n)
            if not r.chamfer:
                self.issues.append(Issue("error", f"Layer '{n}': không đọc được cạnh vát (vd 'VAT C1').", n))
                continue
            for pts in self.open_paths.get(n, []):
                if path_rule(self, pts, r) is None:
                    self.issues.append(Issue("warning", f"Layer '{n}': nét vát không nằm trên mép phay nào "
                                                        "-> bỏ qua khi dựng 3D.", n, tuple(pts[0]), [pts]))

    def laser_paths(self, layer: str) -> list[np.ndarray]:
        """Nét laser: đường vẽ + chữ (TEXT/MTEXT) đã đổi thành nét, toạ độ DXF."""
        if not hasattr(self, "_laser_cache"):
            self._laser_cache = {}
        if layer in self._laser_cache:
            return self._laser_cache[layer]
        out = [s.pts for s in self.shapes.get(layer, [])]
        try:
            from ezdxf.addons import text2path
            texts = []
            for e in self.doc.modelspace().query(f'TEXT MTEXT[layer=="{layer}"]'):
                if e.dxftype() == "MTEXT":
                    from ezdxf.addons import MTextExplode
                    blk = self.doc.blocks.new(name=f"JIG_TMP_{e.dxf.handle}") \
                        if f"JIG_TMP_{e.dxf.handle}" not in self.doc.blocks else None
                    if blk is not None:
                        with MTextExplode(blk) as xpl:
                            xpl.explode(e, destroy=False)
                        texts += [v for v in blk if v.dxftype() == "TEXT"]
                else:
                    texts.append(e)
            for e in texts:
                for p in text2path.make_paths_from_entity(e):
                    v = _to_xy(p.flattening(distance=0.02))
                    if len(v) > 1:
                        out.append(v)
        except Exception:
            pass
        self._laser_cache[layer] = out
        return out

    def _check_laser(self):
        cut = [self.regions[n] for n in self.layers_of("F", "THR") if n in self.regions]
        if not cut:
            return
        cut = unary_union(cut)
        for n in self.layers_of("LASER"):
            bad = []
            for pts in self.laser_paths(n):
                g = LineString(pts)
                if g.intersects(self.plate) and g.intersects(cut) and g.intersection(cut).length > 0.3 * g.length:
                    bad.append(pts)
            if bad:
                c = bad[0][0]
                self.issues.append(Issue("warning", f"Nét/chữ laser nằm trên vùng phay ({n}): {len(bad)} nét.",
                                         n, (c[0], c[1]), bad))

    @property
    def errors(self):
        return [i for i in self.issues if i.level == "error"]


def chamfer_sides(model: JigModel, pts: np.ndarray, rule: LayerRule):
    """Với mỗi đoạn của nét vát, trả về pháp tuyến hướng về phía vật liệu (hoặc None)."""
    side = rule.side
    eps = 0.05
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
        lim = rule.offset + 1e-6
        if dl <= lim < dr:
            normals.append(nrm)
            ok += 1
        elif dr <= lim < dl:
            normals.append(-nrm)
            ok += 1
        else:
            normals.append(None)
    return normals if ok else None


def path_rule(model: JigModel, pts: np.ndarray, rule: LayerRule) -> LayerRule | None:
    """Quy tắc vát áp cho 1 nét. Tên layer không ghi độ sâu mép (vd 'VAT C2.8 BOT') mà nét nằm
    trong hốc cùng mặt (mép thấp hơn mặt phôi) -> tự lấy độ sâu mép từ phía vật liệu.
    Trả về None nếu nét không nằm trên mép phay nào."""
    if chamfer_sides(model, pts, rule) is not None:
        return rule
    if rule.offset:
        return None          # đã ghi rõ độ sâu mép -> không đoán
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
    return r2 if chamfer_sides(model, pts, r2) is not None else None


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
    level = [sum(1 for j in range(len(shells)) if j != i and grown[j].contains(shells[i])
                 and shells[j].area > shells[i].area) for i in range(len(shells))]
    out = []
    for i in range(len(shells)):
        if level[i] % 2:
            continue
        kids = [j for j in range(len(shells))
                if level[j] == level[i] + 1 and grown[i].contains(shells[j])]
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


def v_gap(rho, zf, zt, a):
    """Bề dày nhỏ nhất giữa mặt nón dao V và góc hốc mặt đối diện (mặt cắt vuông góc đường dao).

    Toạ độ (r, z): r = khoảng cách ngang tới đường tâm dao, z = độ sâu tính từ mặt có vát.
    Mặt nón: tia từ mũi (0, zt) đi lên theo nửa góc a, tới mặt phôi z = 0.
    Góc hốc: (rho, zf), hốc chiếm z >= zf, r >= rho. Âm = dao ăn vào hốc (thủng).
    """
    if zf < zt and rho < (zt - zf) * np.tan(a):   # góc hốc nằm trong vùng dao cắt
        return -1.0
    tx, tz = zt * np.tan(a), 0.0                # đầu trên của mặt nón
    vx, vz = tx, tz - zt                        # vector mũi -> đầu trên
    px, pz = rho, zf - zt
    L2 = vx * vx + vz * vz
    t = max(0.0, min(1.0, (px * vx + pz * vz) / L2)) if L2 > 0 else 0.0
    return float(np.hypot(px - t * vx, pz - t * vz))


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
    elif r is not None and r.kind in ("VAT", "DAO", "VTOOL"):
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
