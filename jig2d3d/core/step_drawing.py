"""File 3D (STEP) -> bản vẽ 2D gia công theo đúng quy ước layer của phần mềm.

Mỗi khối thành 1 linh kiện: viền phôi (layer 'PHOI <dày>'), hốc mặt trước 'F<sâu>', hốc mặt sau 'B<sâu>',
lỗ thủng 'THR', vát 45° ghi chung layer phay ('B2 vat C1', 'THR vat C1 BOT';
vát không gộp được thì ở layer 'VAT C…' – xem _merge_chamfers). Các vị trí cùng độ sâu nằm chung 1 layer, mỗi biên dạng là 1 nét kín,
cung/tròn là cung/tròn thật (kể cả khi file 3D chia chúng thành nhiều đoạn thẳng).

Cách lấy hình:
  - viền phôi + lỗ thủng: chỗ trống ở mọi lát cắt ngang (giữa từng cặp cao độ);
  - hốc: các mặt phẳng ngang nằm giữa 2 mặt phôi. Lỗ nằm trong đáy hốc được lấp kín, trừ khi bên trong còn
    phần cao bằng mặt phôi (đảo). Biên bị hốc sâu hơn cắt ngang được vẽ lại trọn vẹn (complete_loop);
  - vát: mặt nghiêng 45°, nét vẽ là cạnh phía thành đứng.
Chữ, đường dao V và mặt cong 3D không có trong bản vẽ xuất ra.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import ezdxf
import numpy as np
from ezdxf.enums import TextEntityAlignment
from shapely import make_valid
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from .batch import safe_name, unique_names
from .rules import fmt
from .step import _bool, _fn, _occ
from .step_part import _mesh, orient_shape, read_step_shape

FIT_TOL = 0.02              # sai lệch cho phép khi gộp đoạn thẳng vụn thành cung (mm)
MAX_STEP = math.radians(31)  # 1 đoạn thẳng chắn góc lớn hơn thế này thì là cạnh thật, không phải cung
MAX_SAG = 0.05              # cung được phình xa đoạn thẳng nó thay thế tối đa bấy nhiêu (mm)
TEXT_H = 5.0
MAX_SLICES = 40             # nhiều cao độ hơn thế thì cắt lát quá chậm (hàng giờ) -> chiếu lưới tam giác


@dataclass
class Loop:
    """Một nét kín: danh sách ('L', p0, p1) / ('A', tâm, r, góc đầu, góc quét) hoặc [('C', tâm, r)]."""
    segs: list

    def points(self, deg: float = 3.0) -> np.ndarray:
        out = []
        for s in self.segs:
            if s[0] == "L":
                out.append(s[1])
            elif s[0] == "A":
                _, c, r, a0, sweep = s
                n = max(2, int(abs(sweep) / math.radians(deg)) + 1)
                out += [(c[0] + r * math.cos(a), c[1] + r * math.sin(a))
                        for a in a0 + sweep * np.arange(n) / n]
            else:
                _, c, r = s
                out += [(c[0] + r * math.cos(a), c[1] + r * math.sin(a))
                        for a in np.linspace(0, 2 * math.pi, 120, endpoint=False)]
        return np.array(out, float)

    def valid(self) -> bool:
        pts = self.points(0.25)         # chia mịn: cung lấn qua đoạn bên cạnh vài phần trăm mm cũng phải thấy
        return len(pts) >= 3 and Polygon(pts).is_valid

    def polygon(self) -> Polygon:
        """Luôn trả về đa giác hợp lệ (nét tự chạm rất nhỏ làm phép gộp hình của shapely báo lỗi)."""
        p = Polygon(self.points())
        if p.is_valid:
            return p
        parts = [g for g in getattr(make_valid(p), "geoms", [make_valid(p)]) if g.geom_type.endswith("Polygon")]
        parts = [q for g in parts for q in getattr(g, "geoms", [g])]
        return max(parts, key=lambda q: q.area) if parts else Polygon()


@dataclass
class PartDrawing:
    name: str
    T: float
    outline: list                 # [Loop]
    thr: list                     # [Loop]
    pockets: dict                 # (mặt 'F'/'B', độ sâu) -> [Loop]
    chamfers: dict                # (mặt, cạnh C, độ sâu mép) -> [(Loop hoặc đường hở, kín?)]
    skipped: int = 0              # số mặt cong/nghiêng không thể hiện được
    bounds: tuple = field(default=(0.0, 0.0, 0.0, 0.0))


# ------------------------------------------------------------------ đoạn hình học
def _end(s):
    if s[0] == "L":
        return s[2]
    _, c, r, a0, sweep = s
    return (c[0] + r * math.cos(a0 + sweep), c[1] + r * math.sin(a0 + sweep))


def _start(s):
    if s[0] == "L":
        return s[1]
    _, c, r, a0, _ = s
    return (c[0] + r * math.cos(a0), c[1] + r * math.sin(a0))


def _reverse(s):
    if s[0] == "L":
        return ("L", s[2], s[1])
    if s[0] == "A":
        return ("A", s[1], s[2], s[3] + s[4], -s[4])
    return s


def _circle3(p, q, r):
    """Đường tròn qua 3 điểm -> (tâm, bán kính) hoặc None nếu thẳng hàng."""
    ax, ay = q[0] - p[0], q[1] - p[1]
    bx, by = r[0] - p[0], r[1] - p[1]
    d = 2 * (ax * by - ay * bx)
    if abs(d) < 1e-9:
        return None
    ux = (by * (ax * ax + ay * ay) - ay * (bx * bx + by * by)) / d
    uy = (ax * (bx * bx + by * by) - bx * (ax * ax + ay * ay)) / d
    return (p[0] + ux, p[1] + uy), math.hypot(ux, uy)


def _fit(pts, tol):
    """Các điểm liên tiếp có nằm trên 1 cung không -> ('A', tâm, r, góc đầu, góc quét) hoặc None."""
    got = _circle3(pts[0], pts[len(pts) // 2], pts[-1] if math.dist(pts[0], pts[-1]) > FIT_TOL
                   else pts[2 * len(pts) // 3])
    if got is None:
        return None
    c, r = got
    if r > 1e4 or any(abs(math.dist(c, p) - r) > tol for p in pts):
        return None
    angles = [math.atan2(p[1] - c[1], p[0] - c[0]) for p in pts]
    steps = [(b - a + math.pi) % (2 * math.pi) - math.pi for a, b in zip(angles, angles[1:])]
    if not (all(s > 0 for s in steps) or all(s < 0 for s in steps)):
        return None
    if max(abs(s) for s in steps) > MAX_STEP or abs(sum(steps)) > 2 * math.pi + 1e-6:
        return None
    # đầu mút nằm trên cung chưa đủ: cạnh thẳng dài cạnh góc bo sẽ bị uốn cong theo cung rất lớn
    if r * (1 - math.cos(max(abs(s) for s in steps) / 2)) > MAX_SAG:
        return None
    return ("A", c, r, angles[0], sum(steps))


def _same_circle(a, b) -> bool:
    return math.dist(a[1], b[1]) < FIT_TOL and abs(a[2] - b[2]) < FIT_TOL


def simplify_loop(segs: list, closed: bool = True, tol: float = FIT_TOL) -> list:
    """Gộp đoạn thẳng vụn thành cung, nối các cung cùng tâm, nối đoạn thẳng hàng; đủ 360° -> đường tròn."""
    if len(segs) == 1 and segs[0][0] == "C":
        return segs
    segs = list(segs)
    # xoay danh sách để điểm bắt đầu không nằm giữa 1 cung
    if closed:
        for k in range(len(segs)):
            a, b = segs[k - 1], segs[k]
            if a[0] == "L" and b[0] == "L":
                u, v = np.subtract(a[2], a[1]), np.subtract(b[2], b[1])
                turn = abs(math.atan2(u[0] * v[1] - u[1] * v[0], u @ v))
                if turn > MAX_STEP:
                    segs = segs[k:] + segs[:k]
                    break
            elif a[0] != b[0]:
                segs = segs[k:] + segs[:k]
                break
    out, i = [], 0
    while i < len(segs):
        if segs[i][0] != "L":
            out.append(segs[i])
            i += 1
            continue
        best, j = None, i + 3                       # cần ít nhất 3 đoạn liên tiếp mới coi là cung
        while j <= len(segs) and all(s[0] == "L" for s in segs[i:j]):
            arc = _fit([segs[i][1]] + [s[2] for s in segs[i:j]], tol)
            if arc is None:
                break
            best, j = (arc, j), j + 1
        if best:
            out.append(best[0])
            i = best[1]
        else:
            out.append(segs[i])
            i += 1
    merged: list = []
    for s in out:
        if merged:
            m = _merge(merged[-1], s)
            if m:
                merged[-1] = m
                continue
        merged.append(s)
    if closed and len(merged) > 1:
        m = _merge(merged[-1], merged[0])
        if m:
            merged = [m] + merged[1:-1]
    if closed and len(merged) == 1 and merged[0][0] == "A" and abs(abs(merged[0][4]) - 2 * math.pi) < 0.01:
        return [("C", merged[0][1], merged[0][2])]
    return merged


def fit_loop(segs: list) -> Loop:
    """Gộp cung nhưng không để nét tự cắt: cung nội suy phình qua đoạn bên cạnh thì nội suy chặt hơn,
    vẫn không được thì giữ nguyên các đoạn gốc."""
    for tol in (FIT_TOL, FIT_TOL / 4):
        loop = Loop(simplify_loop(segs, tol=tol))
        if loop.valid():
            return loop
    return Loop(list(segs))


def _merge(a, b):
    if a[0] == "A" and b[0] == "A" and _same_circle(a, b) and a[4] * b[4] > 0 \
            and math.dist(_end(a), _start(b)) < FIT_TOL and abs(a[4] + b[4]) <= 2 * math.pi + 0.01:
        return ("A", a[1], a[2], a[3], a[4] + b[4])
    if a[0] == "L" and b[0] == "L":
        u, v = np.subtract(a[2], a[1]), np.subtract(b[2], b[1])
        if u @ v > 0 and abs(u[0] * v[1] - u[1] * v[0]) < 1e-6 * np.linalg.norm(u) * np.linalg.norm(v):
            return ("L", a[1], b[2])
    return None


# ------------------------------------------------------------------ dựng lại biên phay được
def _mid(s):
    if s[0] == "L":
        return ((s[1][0] + s[2][0]) / 2, (s[1][1] + s[2][1]) / 2)
    _, c, r, a0, sweep = s
    return (c[0] + r * math.cos(a0 + sweep / 2), c[1] + r * math.sin(a0 + sweep / 2))


def _line_cross(a, b):
    """Giao điểm 2 đường thẳng kéo dài của 2 đoạn ('L', p0, p1); song song -> None."""
    u, v = np.subtract(a[2], a[1]), np.subtract(b[2], b[1])
    d = u[0] * v[1] - u[1] * v[0]
    if abs(d) < 1e-6 * np.linalg.norm(u) * np.linalg.norm(v):
        return None
    w = np.subtract(b[1], a[1])
    t = (w[0] * v[1] - w[1] * v[0]) / d
    return (a[1][0] + t * u[0], a[1][1] + t * u[1])


def complete_loop(loop: Loop, deeper) -> list:
    """Biên hốc nông bị hốc sâu hơn cắt ngang -> vẽ lại trọn vẹn để dao phay được.

    deeper: vùng (shapely) đằng nào cũng bị phay sâu hơn. Biên mới chỉ được khác biên cũ ở trong vùng đó,
    nên khối sau phay không đổi. Trả về danh sách nét (1 hốc có thể tách thành nhiều đường tròn).
    """
    if deeper.is_empty or loop.segs[0][0] == "C":
        return [loop]
    old = loop.polygon()
    allowed = deeper.buffer(0.03)
    edge = deeper.boundary
    # đoạn "thật" là đoạn không chạy dọc theo mép hốc sâu
    real = [edge.distance(Point(_mid(s))) > FIT_TOL for s in loop.segs]
    if all(real) or not any(real):
        return [loop]

    def same_cut(new) -> bool:
        return new.is_valid and new.symmetric_difference(old).difference(allowed).area < 0.05

    # 1) các cung thật đều là 1 phần của đường tròn trọn vẹn
    circles: list = []
    for s, keep in zip(loop.segs, real):
        if keep and s[0] == "A" and not any(_same_circle(s, c) for c in circles):
            if Point(s[1]).buffer(s[2], 64).difference(old).difference(allowed).area < 0.05:
                circles.append(s)
    if circles:
        loops = [Loop([("C", s[1], s[2])]) for s in circles]
        if same_cut(unary_union([lp.polygon() for lp in loops])):
            return loops

    # 2) thay từng đoạn chạy dọc hốc sâu bằng góc kéo dài (khôi phục góc vuông) hoặc 1 đoạn thẳng
    k = real.index(True)
    segs, flags = loop.segs[k:] + loop.segs[:k], real[k:] + real[:k]
    i = 0
    while i < len(segs):
        if flags[i]:
            i += 1
            continue
        j = i
        while j < len(segs) and not flags[j]:
            j += 1
        a, b = segs[i - 1], segs[j % len(segs)]
        p, q = _end(a), _start(b)
        options = []
        if a[0] == "L" and b[0] == "L":
            x = _line_cross(a, b)
            if x is not None:
                options.append([("L", p, x), ("L", x, q)])
        options.append([("L", p, q)])
        for new in options:
            trial = Loop(segs[:i] + new + segs[j:])
            if len(trial.points()) >= 3 and same_cut(trial.polygon()):
                segs, flags = trial.segs, flags[:i] + [True] * len(new) + flags[j:]
                j = i + len(new)
                break
        i = j
    return [fit_loop(segs)]


# ------------------------------------------------------------------ đọc khối OCC
def _each(shape, kind):
    from OCP.TopExp import TopExp_Explorer
    ex = TopExp_Explorer(shape, kind)
    while ex.More():
        yield ex.Current()
        ex.Next()


def _faces(shape):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    return [_fn(TopoDS, "Face")(s) for s in _each(shape, TopAbs_FACE)]


def _edge_segs(edge) -> list:
    """Các đoạn 2D (theo chiều tham số) của 1 cạnh."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    c = BRepAdaptor_Curve(edge)
    t0, t1 = c.FirstParameter(), c.LastParameter()
    P = lambda t: (c.Value(t).X(), c.Value(t).Y())  # noqa: E731
    if c.GetType() == GeomAbs_Line:
        return [("L", P(t0), P(t1))]
    if c.GetType() == GeomAbs_Circle:
        circ = c.Circle()
        if abs(circ.Axis().Direction().Z()) > 0.999:
            ctr = (circ.Location().X(), circ.Location().Y())
            ang = [math.atan2(p[1] - ctr[1], p[0] - ctr[0]) for p in (P(t0), P((t0 + t1) / 2))]
            ccw = (ang[1] - ang[0]) % (2 * math.pi) < math.pi
            return [("A", ctr, circ.Radius(), ang[0], (t1 - t0) * (1 if ccw else -1))]
    # đường cong khác (spline…): chia đoạn thẳng, bước sau sẽ nội suy lại thành cung nếu được
    d = GCPnts_QuasiUniformDeflection(c, FIT_TOL / 4)
    pts = [(d.Value(i).X(), d.Value(i).Y()) for i in range(1, d.NbPoints() + 1)]
    return [("L", a, b) for a, b in zip(pts, pts[1:]) if math.dist(a, b) > 1e-7]


def _wire_loop(wire, face) -> Loop | None:
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.TopAbs import TopAbs_REVERSED
    ex = BRepTools_WireExplorer(wire, face)
    segs = []
    while ex.More():
        e = ex.Current()
        part = _edge_segs(e)
        if e.Orientation() == TopAbs_REVERSED:
            part = [_reverse(s) for s in reversed(part)]
        segs += part
        ex.Next()
    if not segs:
        return None
    loop = fit_loop(segs)
    return loop if len(loop.points()) >= 3 else None


def _face_loops(face) -> tuple[Loop | None, list]:
    """(nét ngoài, [nét trong]) của 1 mặt phẳng ngang."""
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_WIRE
    from OCP.TopoDS import TopoDS
    outer = _fn(BRepTools, "OuterWire")(face)
    inner = [_wire_loop(w, face) for w in (_fn(TopoDS, "Wire")(s) for s in _each(face, TopAbs_WIRE))
             if not w.IsSame(outer)]
    return _wire_loop(outer, face), [x for x in inner if x]


def _normal(face) -> tuple[float, float, float]:
    """Pháp tuyến hướng ra ngoài tại giữa mặt."""
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.gp import gp_Pnt, gp_Vec
    f = BRepGProp_Face(face)
    u0, u1, v0, v1 = f.Bounds()
    p, n = gp_Pnt(), gp_Vec()
    f.Normal((u0 + u1) / 2, (v0 + v1) / 2, p, n)
    m = n.Magnitude() or 1.0
    return n.X() / m, n.Y() / m, n.Z() / m


def _z_range(face) -> tuple[float, float]:
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopoDS import TopoDS
    zs = [_fn(BRep_Tool, "Pnt")(_fn(TopoDS, "Vertex")(v)).Z() for v in _each(face, TopAbs_VERTEX)]
    return (min(zs), max(zs)) if zs else (0.0, 0.0)


def _manifold(solid):
    """Lưới của khối dạng Manifold để chiếu nhanh; None nếu lưới không kín."""
    import manifold3d as mf
    verts, tris = _mesh(solid)
    m = mf.Manifold(mf.Mesh(np.asarray(verts, np.float32), np.asarray(tris, np.uint32)))
    return None if m.is_empty() else m


def _projected_silhouette(m) -> tuple[list, list]:
    """(viền phôi, lỗ thủng) bằng cách chiếu cả lưới xuống XY: đỉnh lưới nằm đúng trên mặt cong nên
    fit_loop vẫn dựng lại được cung/tròn thật."""
    outline, holes = [], []
    for ring in m.project().to_polygons():
        pts = [tuple(float(v) for v in p) for p in ring]
        pts = [p for k, p in enumerate(pts) if math.dist(p, pts[k - 1]) > 1e-4]
        if len(pts) < 3:
            continue
        x, y = np.array(pts).T
        area = float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2
        if abs(area) > 0.05:
            loop = fit_loop([("L", a, b) for a, b in zip(pts, pts[1:] + pts[:1])])
            (outline if area > 0 else holes).append(loop)
    return outline, holes


class _Cover:
    """Trả lời nhanh _covered cho nhiều mặt: mỗi cao độ chỉ chiếu phần vật liệu phía trên 1 lần."""

    def __init__(self, solid, m):
        self.solid, self.m, self.cache = solid, m, {}

    def __call__(self, face, up: bool, z: float, height: float) -> bool:
        outer, inner = _face_loops(face)
        if self.m is None:
            return _covered(self.solid, face, up, height)
        full = outer.polygon().difference(unary_union([h.polygon() for h in inner]))
        area, least = full.buffer(-0.1), 0.05    # co mép để bỏ sai số dây cung của lưới
        if area.is_empty:                        # mặt hẹp hơn 0.2 mm: tính là bị che khi che quá nửa
            area, least = full, full.area / 2
        key = (up, round(z, 3))
        if key not in self.cache:
            sign = 1.0 if up else -1.0
            above = self.m.trim_by_plane((0.0, 0.0, sign), sign * z + 0.01).project()
            region = Polygon()
            for ring in above.to_polygons():     # chẵn lẻ: vòng trong vòng là lỗ
                if len(ring) >= 3:
                    region = region.symmetric_difference(make_valid(Polygon(ring)))
            self.cache[key] = region
        return area.intersection(self.cache[key]).area > least


def _silhouette(solid, levels, bbox) -> tuple[list, list]:
    """(viền phôi, lỗ thủng) theo hình chiếu chính xác của khối.

    Lấy một tấm phẳng trừ đi lát cắt ngang ở giữa từng cặp cao độ: phần còn trống là chỗ không có vật liệu ở
    mọi độ cao. Mảnh trống chạm mép tấm là phía ngoài (lỗ bên trong nó = viền phôi), các mảnh khác là lỗ thủng.
    Phải trừ LẦN LƯỢT từng lát: các lát chồng lên nhau, đưa vào OpenCascade một lượt (hợp hoặc trừ) thì
    file thật cho kết quả sai, hốc thành ra lỗ thủng.
    """
    o = _occ()
    gp, BB = o["gp"], o["BRepBuilderAPI"]
    x0, y0, x1, y1 = bbox

    def sheet(z):
        pln = gp.gp_Pln(gp.gp_Pnt(0, 0, z), gp.gp_Dir(0, 0, 1))
        return BB.BRepBuilderAPI_MakeFace(pln, x0 - 1, x1 + 1, y0 - 1, y1 + 1).Face()

    slices = []
    for a, b in zip(levels, levels[1:]):
        if b - a < 0.005:
            continue
        cut = _bool(o, "BRepAlgoAPI_Common", [solid], [sheet((a + b) / 2)])
        t = gp.gp_Trsf()
        t.SetTranslation(gp.gp_Vec(0, 0, -(a + b) / 2))
        slices += _faces(BB.BRepBuilderAPI_Transform(cut, t, True).Shape())
    if not slices:
        return [], []
    outline, holes = [], []
    empty = sheet(0.0)
    for s in slices:
        empty = _bool(o, "BRepAlgoAPI_Cut", [empty], [s])
    for face in _faces(empty):
        outer, inner = _face_loops(face)
        if outer is None:
            continue
        if outer.points()[:, 0].min() < x0 - 0.5:
            outline += inner
        elif outer.polygon().area > 0.05:               # bỏ khe li ti giữa các lát
            holes.append(outer)
    return outline, holes


def _chamfer_edges(face, z) -> list:
    """Các cạnh nằm ngang ở cao độ z của mặt vát."""
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    out = []
    for s in _each(face, TopAbs_EDGE):
        e = _fn(TopoDS, "Edge")(s)
        lo, hi = _z_range(e)
        if abs(lo - z) < 0.005 and abs(hi - z) < 0.005:
            out += _edge_segs(e)
    return out


def _join(segs: list) -> list:
    """Nối các đoạn rời thành chuỗi -> [(segs, kín?)]."""
    pool, chains = list(segs), []
    while pool:
        chain = [pool.pop(0)]
        grown = True
        while grown:
            grown = False
            for k, s in enumerate(pool):
                head, tail = _start(chain[0]), _end(chain[-1])
                if math.dist(tail, _start(s)) < FIT_TOL:
                    chain.append(pool.pop(k))
                elif math.dist(tail, _end(s)) < FIT_TOL:
                    chain.append(_reverse(pool.pop(k)))
                elif math.dist(head, _end(s)) < FIT_TOL:
                    chain.insert(0, pool.pop(k))
                elif math.dist(head, _start(s)) < FIT_TOL:
                    chain.insert(0, _reverse(pool.pop(k)))
                else:
                    continue
                grown = True
                break
        closed = math.dist(_start(chain[0]), _end(chain[-1])) < FIT_TOL
        chains.append((simplify_loop(chain, closed), closed))
    return chains


def _covered(solid, face, up: bool, height: float) -> bool:
    """Phía trước mặt phẳng ngang còn vật liệu che (đứng từ phía nhìn không thấy trọn mặt này)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.gp import gp_Vec
    from OCP.GProp import GProp_GProps
    o = _occ()
    prism = o["BRepPrimAPI"].BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, height if up else -height)).Shape()
    props = GProp_GProps()
    _fn(BRepGProp, "VolumeProperties")(_bool(o, "BRepAlgoAPI_Common", [solid], [prism]), props)
    return props.Mass() > 0.01


def read_drawing(solid, name: str, visible_only: bool = False) -> PartDrawing:
    """Phân tích 1 khối đã đặt đúng hướng (đáy z = 0) thành các nét theo độ sâu.

    visible_only: bỏ đáy hốc bị vật liệu che (hốc ngang, gầm) – dùng cho hình chiếu ghép, để khối đùn từ
    1 hình chiếu không bao giờ cắt lẹm vào linh kiện thật."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane
    faces = _faces(solid)
    ranges = [_z_range(f) for f in faces]
    z_low, z_high = min(r[0] for r in ranges), max(r[1] for r in ranges)
    T = round(z_high - z_low, 2)

    floors: dict[tuple, list] = {}      # ('F'|'B', độ sâu) -> [(nét ngoài, [nét trong])]
    skins = {"F": [], "B": []}          # phần còn nguyên mặt phôi
    chamfers: dict[tuple, list] = {}
    skipped = 0
    levels = {z_low, z_high}
    mesh = _manifold(solid) if visible_only else None
    covered = _Cover(solid, mesh)
    for face, (lo, hi) in zip(faces, ranges):
        levels.update((lo, hi))
        surf = BRepAdaptor_Surface(face)
        kind = surf.GetType()
        nz = _normal(face)[2]
        if kind == GeomAbs_Plane and abs(nz) > 0.9999:
            side = "F" if nz > 0 else "B"
            depth = round(z_high - lo if side == "F" else lo - z_low, 2)
            outer, inner = _face_loops(face)
            if outer is None:
                continue
            if depth < 0.005:
                # trừ lỗ trong mặt: điểm đại diện phải nằm trên vật liệu, không thì lỗ giữa phôi bị coi là đảo
                skins[side].append(outer.polygon().difference(unary_union([h.polygon() for h in inner])))
            elif depth < T - 0.005:
                if visible_only and covered(face, side == "F", lo, depth + 1):
                    skipped += 1
                    continue
                floors.setdefault((side, depth), []).append((outer, inner))
        elif (kind == GeomAbs_Plane and abs(nz) < 1e-3) or \
                (kind == GeomAbs_Cylinder and abs(surf.Cylinder().Axis().Direction().Z()) > 0.999):
            continue                    # thành đứng
        elif abs(abs(nz) - math.sqrt(0.5)) < 0.01 and hi - lo > 0.005 and kind in (GeomAbs_Plane, GeomAbs_Cone):
            side = "F" if nz > 0 else "B"
            wall_z = lo if side == "F" else hi
            offset = round(z_high - hi if side == "F" else lo - z_low, 2)
            segs = _chamfer_edges(face, wall_z)
            if segs:
                chamfers.setdefault((side, round(hi - lo, 2), offset), []).extend(segs)
            else:
                skipped += 1
        elif abs(nz) < 1e-3:
            continue                    # thành đứng dạng khác (spline đùn thẳng)
        else:
            skipped += 1

    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    box = Bnd_Box()
    _fn(BRepBndLib, "Add")(solid, box)
    lo_p, hi_p = box.CornerMin(), box.CornerMax()
    bbox = (lo_p.X(), lo_p.Y(), hi_p.X(), hi_p.Y())
    levels = sorted(levels)
    outline, thr = [], []
    if sum(b - a >= 0.005 for a, b in zip(levels, levels[1:])) > MAX_SLICES:
        mesh = mesh or _manifold(solid)
        if mesh is not None:
            outline, thr = _projected_silhouette(mesh)
    if not outline:
        outline, thr = _silhouette(solid, levels, bbox)
    if not outline:
        raise ValueError("File 3D không có khối nào.")

    pockets: dict[tuple, list] = {}
    cut: dict[tuple, list] = {}         # vùng bị phay của từng (mặt, độ sâu)
    for (side, depth), items in floors.items():
        loops = pockets.setdefault((side, depth), [])
        for outer, inner in items:
            loops.append(outer)
            islands = []
            for hole in inner:
                area = hole.polygon().buffer(0.01)
                # bên trong còn phần cao bằng mặt phôi -> đảo, giữ nét; không thì là hốc sâu hơn/bậc -> lấp
                if any(area.contains(s.representative_point()) for s in skins[side]):
                    loops.append(hole)
                    islands.append(hole.polygon())
            cut.setdefault((side, depth), []).append(outer.polygon().difference(unary_union(islands)))
    through = [lp.polygon() for lp in thr]
    for (side, depth), loops in pockets.items():
        deeper = unary_union(through + [g for (s, d), gs in cut.items() if s == side and d > depth for g in gs])
        done: list = []
        for lp in loops:
            for new in complete_loop(lp, deeper):
                if not any(new.segs[0][0] == "C" == o.segs[0][0] and _same_circle(new.segs[0], o.segs[0])
                           for o in done):
                    done.append(new)
        pockets[(side, depth)] = done
    pts = np.vstack([lp.points() for lp in outline])
    chains = {k: _join(v) for k, v in chamfers.items()}
    return PartDrawing(name, T, outline, thr, pockets, chains, skipped,
                       (*pts.min(axis=0), *pts.max(axis=0)))


# ------------------------------------------------------------------ ghi DXF
def _add_path(msp, segs, closed, layer, dx, dy):
    attr = {"layer": layer}
    # làm tròn: 2 cạnh trùng nhau mà lệch cỡ 0.000001 mm làm OpenCascade không cắt được khối
    R = lambda v: round(float(v), 4)  # noqa: E731
    if len(segs) == 1 and segs[0][0] == "C":
        _, c, r = segs[0]
        msp.add_circle((R(c[0] + dx), R(c[1] + dy)), R(r), dxfattribs=attr)
        return
    pts = []
    for s in segs:
        if s[0] == "L":
            pts.append((s[1][0] + dx, s[1][1] + dy, 0.0))
            continue
        _, c, r, a0, sweep = s
        n = max(1, math.ceil(abs(sweep) / (math.pi / 2) - 1e-6))     # mỗi đoạn tối đa 90°
        for k in range(n):
            a = a0 + sweep * k / n
            pts.append((c[0] + r * math.cos(a) + dx, c[1] + r * math.sin(a) + dy,
                        math.tan(sweep / n / 4)))
    if not closed:
        e = _end(segs[-1])
        pts.append((e[0] + dx, e[1] + dy, 0.0))
    msp.add_lwpolyline([(R(x), R(y), b) for x, y, b in pts], format="xyb", close=closed, dxfattribs=attr)


def _needs_inside(part: PartDrawing, loops) -> bool:
    """Nét lớn sát mép phôi sẽ bị hiểu là phay viền ngoài -> phải ghi TRONG vào tên layer."""
    plate = max((lp.polygon() for lp in part.outline), key=lambda p: p.area)
    big = max((lp.polygon() for lp in loops), key=lambda p: p.area)
    x0, y0, x1, y1 = plate.bounds
    return (big.area >= 0.5 * plate.area
            and big.exterior.hausdorff_distance(plate.exterior) <= 0.1 * min(x1 - x0, y1 - y0) + 0.01)


def _merge_chamfers(part: PartDrawing):
    """Gộp vát vào layer phay ('B2 vat C1', 'THR vat 1+C1 BOT').

    Trả về ({(mặt, độ sâu, C hoặc None): [Loop]}, khoá vát của từng lỗ thủng hoặc None, vát còn lại).

    Layer phay ghi 'vat' thì vát MỌI nét của nó, còn quy tắc lồng nhau (đảo) tính trong từng layer. Vì vậy
    chỉ chuyển cả cụm nét chạm / lồng nhau khi nét nào trong cụm cũng có đúng 1 cỡ vát đó; còn lại vẫn ghi ở
    layer VAT riêng. Lỗ thủng vát cả 2 mặt: 1 mặt ghi vào tên, mặt kia ở layer VAT."""
    hit: dict[tuple, tuple] = {}        # (khoá hốc, số thứ tự nét) -> (C, khoá vát, số thứ tự nét vát)
    for key, chains in sorted(part.chamfers.items()):
        side, c, offset = key
        for i, (segs, closed) in enumerate(chains):
            if not closed:
                continue
            ring = Loop(segs).polygon().boundary
            for pk in sorted(k for k in part.pockets if k[0] == side and k[1] > offset + 0.004):
                j = next((j for j, lp in enumerate(part.pockets[pk]) if (pk, j) not in hit
                          and ring.hausdorff_distance(lp.polygon().boundary) <= 0.02), None)
                if j is not None:
                    hit[pk, j] = (c, key, i)
                    break
    layers: dict[tuple, list] = {}
    moved = set()
    for pk, loops in part.pockets.items():
        polys = [lp.polygon() for lp in loops]
        left = set(range(len(loops)))
        while left:
            group = [left.pop()]
            for a in group:                 # danh sách dài thêm trong lúc duyệt -> gom cả cụm
                near = [b for b in left if polys[a].intersects(polys[b])]
                left.difference_update(near)
                group += near
            sizes = {hit[pk, j][0] if (pk, j) in hit else None for j in group}
            c = sizes.pop() if len(sizes) == 1 else None
            if c is not None:
                moved.update(hit[pk, j][1:] for j in group)
            layers.setdefault((*pk, c), []).extend(loops[j] for j in sorted(group))
    holes = [lp.polygon().boundary for lp in part.thr]
    thr: list = [None] * len(part.thr)          # khoá vát gộp vào tên 'THR vat …' của từng lỗ (tối đa 1)
    for key, chains in sorted(part.chamfers.items()):
        for i, (segs, closed) in enumerate(chains):
            if not closed or (key, i) in moved:
                continue
            ring = Loop(segs).polygon().boundary
            j = next((j for j, h in enumerate(holes) if thr[j] is None and ring.hausdorff_distance(h) <= 0.02), None)
            if j is not None:
                thr[j] = key
                moved.add((key, i))
    rest = {k: [ch for i, ch in enumerate(v) if (k, i) not in moved] for k, v in part.chamfers.items()}
    return layers, thr, {k: v for k, v in rest.items() if v}


def write_drawing(parts: list[PartDrawing], out_path: str, places: list | None = None) -> list[str]:
    """Ghi các linh kiện thành 1 file DXF, tên ghi dưới từng cái. Trả về tên layer đã tạo.

    places: góc trái-dưới (x, y) của từng linh kiện; không có thì xếp thành 1 hàng."""
    inside = {key for p in parts for key, loops in p.pockets.items() if loops and _needs_inside(p, loops)}
    doc = ezdxf.new("R2018", units=4)
    msp = doc.modelspace()
    used: list[str] = []

    def layer(name, color):
        if name not in used:
            used.append(name)
            doc.layers.new(name, dxfattribs={"color": color})
        return name

    palette = (1, 3, 5, 6, 4, 30, 94, 150, 200, 40)
    depths = sorted({k for p in parts for k in p.pockets})
    colors = {k: palette[i % len(palette)] for i, k in enumerate(depths)}
    x = 0.0
    for n, part in enumerate(parts):
        x0, y0, x1, _ = part.bounds
        left, bottom = places[n] if places else (x, 0.0)
        dx, dy = left - x0, bottom - y0
        for lp in part.outline:
            _add_path(msp, lp.segs, True, layer(f"PHOI {fmt(part.T)}", 7), dx, dy)
        pockets, thr_cham, chamfers = _merge_chamfers(part)
        for key in sorted(pockets, key=lambda k: (k[0], k[1], k[2] or 0.0)):
            side, depth, c = key
            name = f"{side}{fmt(depth)}" + (" TRONG" if (side, depth) in inside else "") \
                + (f" vat C{fmt(c)}" if c else "")
            for lp in pockets[key]:
                _add_path(msp, lp.segs, True, layer(name, colors[side, depth]), dx, dy)
        for lp, key in zip(part.thr, thr_cham):
            name = "THR"
            if key:
                side, c, offset = key
                name += " vat " + (f"{fmt(offset)}+" if offset else "") + f"C{fmt(c)}" + (" BOT" if side == "B" else "")
            _add_path(msp, lp.segs, True, layer(name, 2), dx, dy)
        for (side, c, offset), chains in sorted(chamfers.items()):
            name = "VAT " + (f"{fmt(offset)}+" if offset else "") + f"C{fmt(c)}" + (" BOT" if side == "B" else "")
            for segs, closed in chains:
                _add_path(msp, segs, closed, layer(name, 8), dx, dy)
        label = msp.add_text(part.name, height=TEXT_H, dxfattribs={"layer": layer("TEN", 9)})
        if places:      # canh giữa: hình chiếu hẹp hơn chữ vẫn nhận đúng tên
            label.set_placement((left + (x1 - x0) / 2, bottom - TEXT_H), align=TextEntityAlignment.TOP_CENTER)
        else:
            label.set_placement((x, -TEXT_H * 2))
        x += (x1 - x0) + 30
    doc.saveas(out_path)
    return used


def step_to_drawing(step_paths: list[str], out_path: str, orient: str | list[str] = "Z+"):
    """File STEP -> DXF bản vẽ gia công. Trả về (danh sách PartDrawing, tên các layer)."""
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopoDS import TopoDS
    orients = [orient] * len(step_paths) if isinstance(orient, str) else list(orient)
    solids, names = [], []
    for path, code in zip(step_paths, orients):
        shape = orient_shape(read_step_shape(path), code)
        found = [_fn(TopoDS, "Solid")(s) for s in _each(shape, TopAbs_SOLID)]
        if not found:
            raise ValueError("File 3D không có khối nào.")
        stem = safe_name(os.path.splitext(os.path.basename(path))[0]) or "linhkien"
        solids += found
        names += [stem] * len(found)
    parts = [read_drawing(s, n) for s, n in zip(solids, unique_names(names))]
    return parts, write_drawing(parts, out_path)
