"""File 3D (STEP) -> bản vẽ 2D gia công theo đúng quy ước layer của phần mềm.

Mỗi khối thành 1 linh kiện: viền phôi (layer 'PHOI <dày>'), hốc mặt trước 'F<sâu>', hốc mặt sau 'B<sâu>',
lỗ thủng 'THR', vát 45° ('VAT C1 BOT', hoặc ghi chung tên layer phay / phôi khi như vậy ít layer hơn – xem
_plan_layers), chữ và mũi tên khắc 'LASER'. Các vị trí cùng độ sâu nằm chung 1 layer, mỗi biên dạng là 1 nét kín,
cung/tròn là cung/tròn thật (kể cả khi file 3D chia chúng thành nhiều đoạn thẳng).

Cách lấy hình:
  - viền phôi + lỗ thủng: chỗ trống ở mọi lát cắt ngang (giữa từng cặp cao độ);
  - hốc: các mặt phẳng ngang nằm giữa 2 mặt phôi. Lỗ nằm trong đáy hốc được lấp kín, trừ khi bên trong còn
    phần cao bằng mặt phôi (đảo). Hốc bị lỗ thủng, hốc sâu hơn, mặt vát hoặc mép phôi cắt thành nhiều mảnh thì
    được vẽ lại trọn vẹn (step_loops.close_loops);
  - vát: mặt nghiêng 45°, nét vẽ là cạnh phía thành đứng. Các mặt vát cùng mặt, cùng độ sâu mũi dao là 1 đường
    dao (vát C1 chạy qua bậc 0.2 thành C0.8) nên ghi chung 1 nét;
  - chữ khắc: hốc nông mặt trước có nét mảnh hơn dao phay nhỏ nhất, và mũi tên chỉ hướng.
Chữ chỉ còn là viền chữ; đường dao V và mặt cong 3D không có trong bản vẽ xuất ra.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import ezdxf
import numpy as np
from ezdxf.enums import TextEntityAlignment
from shapely import make_valid
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from .batch import safe_name, unique_names
from .rules import fmt
from .step import _bool, _fn, _occ
from .step_loops import (FIT_TOL, Edge, Frame, Loop, _end, _heading, _mid, _reverse, _start, close_edges, close_loops,
                         complete_loop, fit_loop, narrow_spots, reach_out, simplify_loop, split_overlaps, TOOLS, _trace)
from .step_part import THR_COLOR, _mesh, orient_shape, read_step_shape

TEXT_H = 5.0
SLIVER = 0.08               # mặt hẹp hơn thế này là vụn của phép khối, không phải hốc (mm)
SAME_DEPTH = 0.011          # độ sâu lệch nhau dưới mức này là do làm tròn trong file 3D -> chung 1 layer (mm)
ENGRAVE_W = 1.0             # nét khắc mảnh hơn thế này: không có dao phay vừa (mm)
ENGRAVE_DEEP = 0.5          # chữ khắc không sâu hơn thế này (mm)
ENGRAVE_NEAR = 5.0          # chữ cùng dòng cách nhau tối đa bấy nhiêu (mm)
MAX_SLICES = 40             # nhiều cao độ hơn thế thì cắt lát quá chậm (hàng giờ) -> chiếu lưới tam giác


@dataclass
class PartDrawing:
    name: str
    T: float
    outline: list                 # [Loop]
    thr: list                     # [Loop]
    pockets: dict                 # (mặt 'F'/'B', độ sâu) -> [Loop]
    chamfers: dict                # (mặt, cạnh C, độ sâu mép) -> [Edge]
    skipped: int = 0              # số mặt cong/nghiêng không thể hiện được
    bounds: tuple = field(default=(0.0, 0.0, 0.0, 0.0))
    engraved: list = field(default_factory=list)    # [Loop] chữ / mũi tên khắc mặt trước
    tight: dict = field(default_factory=dict)       # layer -> số chỗ có sẵn mà từng dao TOOLS không vào hết được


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
    loop.raw = segs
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


def _chamfer_edges(face, z, strip) -> list:
    """Các cạnh nằm ngang ở cao độ z của mặt vát, xếp chiều sao cho dải vát (`strip`, hình chiếu của mặt) nằm bên
    phải, khoảng trống bên trái – cùng chiều với nét hốc."""
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    out = []
    for s in _each(face, TopAbs_EDGE):
        e = _fn(TopoDS, "Edge")(s)
        lo, hi = _z_range(e)
        if abs(lo - z) < 0.005 and abs(hi - z) < 0.005:
            segs = _edge_segs(e)
            m = segs[len(segs) // 2]
            (x, y), u = _mid(m), _heading(("L", _start(m), _end(m)), True)
            left, right = (Point(x - k * u[1], y + k * u[0]) for k in (0.05, -0.05))
            if strip.distance(left) < strip.distance(right):
                segs = [_reverse(q) for q in reversed(segs)]
            out += segs
    return out


def _join(items: list) -> list[tuple[list, list, bool]]:
    """Nối các đoạn rời (đoạn, nhãn) thành chuỗi -> [(các đoạn, các nhãn, kín?)]."""
    pool, chains = list(items), []
    while pool:
        chain = [pool.pop(0)]
        grown = True
        while grown:
            grown = False
            for k, (s, tag) in enumerate(pool):
                head, tail = _start(chain[0][0]), _end(chain[-1][0])
                if math.dist(tail, _start(s)) < FIT_TOL:
                    chain.append(pool.pop(k))
                elif math.dist(head, _end(s)) < FIT_TOL:
                    chain.insert(0, pool.pop(k))
                elif math.dist(tail, _end(s)) < FIT_TOL:
                    pool.pop(k)
                    chain.append((_reverse(s), tag))
                elif math.dist(head, _start(s)) < FIT_TOL:
                    pool.pop(k)
                    chain.insert(0, (_reverse(s), tag))
                else:
                    continue
                grown = True
                break
        segs = [s for s, _ in chain]
        closed = math.dist(_start(segs[0]), _end(segs[-1])) < FIT_TOL
        chains.append((simplify_loop(segs, closed), [t for _, t in chain], closed))
    return chains


def _chamfer_runs(faces: list, void, loops) -> dict[tuple, list]:
    """[(mặt, C, độ sâu mép, các đoạn)] của từng mặt vát -> {(mặt, C, độ sâu mép): [Edge]}.

    Mũi dao cùng độ sâu (mép + C) là cùng 1 lần chạy dao: 'vát C1' đi qua bậc 0.2 thành mặt C0.8 mép 0.2 trong file
    3D, nối lại thì vẫn là 1 nét C1. void(mặt, độ sâu mũi): vùng trống dao chạy qua được; loops(mặt, độ sâu mũi): các
    nét hốc sâu hơn mũi dao."""
    runs: dict[tuple, list] = {}
    for side, c, offset, segs in faces:
        runs.setdefault((side, round(offset + c, 2)), []).extend((s, offset) for s in segs)
    out: dict[tuple, list] = {}
    for (side, tip), items in runs.items():
        edges = [Edge(segs, closed, round(tip - min(tags), 2), min(tags)) for segs, tags, closed in _join(items)]
        for e in close_edges(edges, void(side, tip), loops(side, tip)):
            out.setdefault((side, e.c, e.offset), []).append(e)
    return out


def _sharp(loop: Loop, least: float = 35.0) -> list[float]:
    """Các góc gãy (độ, dương = lồi) giữa những đoạn liền nhau của nét kín ngược chiều kim đồng hồ."""
    if loop.segs[0][0] == "C":
        return []
    out = []
    for a, b in zip(loop.segs, loop.segs[1:] + loop.segs[:1]):
        u, v = _heading(a, True), _heading(b, False)
        turn = math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]))
        if abs(turn) > least:
            out.append(turn)
    pts = loop.points()
    x, y = pts.T
    return out if x @ np.roll(y, -1) > y @ np.roll(x, -1) else [-t for t in out]


def _is_arrow(loop: Loop) -> bool:
    """Mũi tên chỉ hướng: 7 cạnh thẳng, 2 góc lõm, đối xứng qua trục đi qua mũi."""
    if len(loop.segs) != 7 or any(s[0] != "L" for s in loop.segs):
        return False
    if sum(t < 0 for t in _sharp(loop, 5.0)) != 2:
        return False
    d = [math.dist(s[1], s[2]) for s in loop.segs]
    return any(all(abs(d[(k + i) % 7] - d[(k - 1 - i) % 7]) < 0.05 for i in range(3)) for k in range(7))


def _engraved(items: list, deeper) -> set[int]:
    """Số thứ tự các hốc thật ra là chữ / mũi tên khắc: items = [(độ sâu, nét ngoài, vùng)] của mặt trước.

    Chữ: nét mảnh hơn ENGRAVE_W, có góc nhọn, không dính vào hốc sâu hơn hay lỗ nào (mảnh vụn của hốc thật cũng
    mảnh, nhưng luôn dính). Từ các chữ đó lan sang những hình cùng hàng, cùng cỡ: chữ 'O' không có góc nhọn, chữ
    'p', 'e' bị file 3D khoét đặc cả ruột thì không mảnh."""
    found, alone = set(), []
    for i, (depth, outer, region) in enumerate(items):
        if depth > ENGRAVE_DEEP + 1e-6 or region.distance(deeper) < FIT_TOL:
            continue
        alone.append(i)
        if _is_arrow(outer) or (_sharp(outer) and region.buffer(-ENGRAVE_W / 2).is_empty):
            found.add(i)

    def size(i) -> float:
        x0, y0, x1, y1 = items[i][2].bounds
        return max(x1 - x0, y1 - y0)

    def same_row(i, j) -> bool:
        p, q = items[i][2].bounds, items[j][2].bounds
        return any(min(p[k + 2], q[k + 2]) - max(p[k], q[k]) > 0.5 * min(p[k + 2] - p[k], q[k + 2] - q[k])
                   for k in (0, 1))

    todo = [i for i in found if not _is_arrow(items[i][1])]
    while todo:
        i = todo.pop()
        near = [j for j in alone if j not in found and abs(items[i][0] - items[j][0]) < 0.12
                and items[i][2].distance(items[j][2]) < ENGRAVE_NEAR and size(j) < 1.6 * size(i) and same_row(i, j)]
        found.update(near)
        todo += near
    return found


def _same_depths(floors: dict) -> dict:
    """Gộp các độ sâu chỉ lệch nhau do làm tròn: lấy độ sâu của phần có diện tích lớn nhất."""
    size = {k: sum(o.polygon().area for o, _ in v) for k, v in floors.items()}
    out: dict[tuple, list] = {}
    for side, depth in sorted(floors, key=lambda k: -size[k]):
        key = next((k for k in out if k[0] == side and abs(k[1] - depth) <= SAME_DEPTH), (side, depth))
        out.setdefault(key, []).extend(floors[side, depth])
    return out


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
    chamfers: list[tuple] = []          # (mặt, C, độ sâu mép, các đoạn, hình chiếu mặt vát)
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
            strip = _face_loops(face)[0]
            strip = strip.polygon() if strip else Polygon()
            segs = _chamfer_edges(face, wall_z, strip)
            if segs:
                chamfers.append((side, round(hi - lo, 2), offset, segs, strip))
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

    through = [lp.polygon() for lp in thr]
    # hình chiếu ghép (visible_only) dựng khối từ từng hình chiếu: giữ nét sát khối, không thêm gì
    plate = unary_union([lp.polygon() for lp in outline])
    frame = None if visible_only else Frame(plate)
    if not visible_only:
        floors = _same_depths(floors)
    pockets: dict[tuple, list] = {}
    cut: dict[tuple, list] = {}         # vùng bị phay của từng (mặt, độ sâu)
    islands: dict[tuple, list] = {}
    rings: dict[tuple, list] = {}       # nét của đảo
    shallow: list = []                  # hốc nông mặt trước có thể là chữ khắc: (độ sâu, nét ngoài, vùng, nét đảo)
    for (side, depth), items in floors.items():
        key = (side, depth)
        for outer, inner in items:
            keep = []
            for hole in inner:
                area = hole.polygon().buffer(0.01)
                # bên trong còn phần cao bằng mặt phôi -> đảo, giữ nét; không thì là hốc sâu hơn/bậc -> lấp
                if any(area.contains(s.representative_point()) for s in skins[side]):
                    keep.append(hole)
            full = outer.polygon()
            region = full.difference(unary_union([h.polygon() for h in keep]))
            if not visible_only and region.buffer(-SLIVER / 2).is_empty:
                continue
            if not visible_only and side == "F" and depth <= ENGRAVE_DEEP + 1e-6:
                shallow.append((depth, outer, region, keep))
                continue
            pockets.setdefault(key, []).append(outer)
            rings.setdefault(key, []).extend(keep)
            islands.setdefault(key, []).extend(h.polygon() for h in keep)
            cut.setdefault(key, []).append(region)
    solid_cut = unary_union(through + [g for (s, _), gs in cut.items() if s == "F" for g in gs])
    engraved: list = []
    letters = _engraved([t[:3] for t in shallow], solid_cut)
    for i, (depth, outer, region, keep) in enumerate(shallow):
        if i in letters:
            engraved += [outer, *keep]
            continue
        key = ("F", depth)
        pockets.setdefault(key, []).append(outer)
        rings.setdefault(key, []).extend(keep)
        islands.setdefault(key, []).extend(h.polygon() for h in keep)
        cut.setdefault(key, []).append(region)

    def below(side: str, depth: float, equal: bool = False) -> list:
        least = depth - 0.005 if equal else depth + 0.005
        return through + [g for (s, d), gs in cut.items() if s == side and d > least for g in gs]

    milled: dict[tuple, object] = {}        # vùng phay của từng (mặt, độ sâu) theo nét đã vẽ lại
    tight: dict = {}
    if through and not visible_only:
        tight["THR"] = [len(narrow_spots(unary_union(through), r)) for r in TOOLS]
    for (side, depth), loops in pockets.items():
        deeper = below(side, depth)
        if not visible_only:                    # đáy hốc kề mặt vát: phần vát cũng bị cắt sâu hơn đáy
            for s, c, offset, segs, strip in chamfers:
                if s != side or offset + c < depth + 0.005:
                    continue
                if offset < depth - 0.005:      # chỉ phần thấp hơn đáy: cách thành đứng không quá (mũi dao - đáy)
                    near = [LineString(_trace([q])).buffer(offset + c - depth + 0.005, quad_segs=32) for q in segs]
                    strip = strip.intersection(unary_union(near))
                deeper.append(strip)
        deeper = unary_union(deeper)
        if not visible_only:
            here = unary_union(cut[side, depth])
            tight[f"{side}{fmt(depth)}"] = [sum(g.difference(deeper).area > 0.02 for g in narrow_spots(here, r))
                                            for r in TOOLS]
        kept = rings.get((side, depth), [])
        whole = close_loops(loops, deeper, islands.get((side, depth), ()), frame)
        milled[side, depth] = unary_union([lp.polygon() for lp in whole]).difference(
            unary_union(islands.get((side, depth), [])))
        pockets[side, depth] = whole + [n for lp in kept for n in complete_loop(lp, deeper)]
    if not visible_only:
        # hốc mặt trước gặp hốc mặt sau thì tự thủng: chỗ đó không cần cắt thủng, vẽ dính vào nét THR thành gãy khúc
        def meeting(areas: dict):
            return unary_union([a.intersection(b) for (s, d), a in areas.items() if s == "F"
                                for (t, e), b in areas.items() if t == "B" and d + e > T - 0.005])

        met, short = meeting(milled), []
        holes = split_overlaps(thr, met, short)
        if short:                               # hốc ăn thông sang lỗ bên cạnh: cho hốc thò vào lỗ rồi tách lại
            longer = {key: reach_out(loops, thr, short) for key, loops in pockets.items()}
            wider = {key: area.union(unary_union([n.polygon() for n, o in zip(longer[key], pockets[key]) if n is not o]))
                     for key, area in milled.items()}
            again, still = meeting(wider), []
            parts = split_overlaps(thr, again, still)
            if len(still) < len(short):
                pockets, met, holes = longer, again, parts
        thr = close_loops(holes, met)
    pts = np.vstack([lp.points() for lp in outline])
    chains = _chamfer_runs([c[:4] for c in chamfers],
                           lambda side, tip: unary_union(below(side, tip, equal=True) + [
                               strip for s, _, offset, _, strip in chamfers if s == side and offset > tip - 0.005]),
                           lambda side, tip: [lp for (s, d), lps in pockets.items() if s == side and d > tip - 0.005
                                              for lp in lps])
    return PartDrawing(name, T, outline, thr, pockets, chains, skipped,
                       (*pts.min(axis=0), *pts.max(axis=0)), engraved, {k: v for k, v in tight.items() if any(v)})


# ------------------------------------------------------------------ ghi DXF
def _add_path(msp, segs, closed, layer, dx, dy):
    attr = {"layer": layer}
    # làm tròn: 2 cạnh trùng nhau mà lệch cỡ 0.000001 mm làm OpenCascade không cắt được khối
    R = lambda v: round(float(v), 4)  # noqa: E731
    if len(segs) == 1 and segs[0][0] == "C":
        _, c, r = segs[0]
        msp.add_circle((R(c[0] + dx), R(c[1] + dy)), R(r), dxfattribs=attr)
        return
    if closed:      # bắt đầu ở đầu 1 cung: bắt đầu ngay sau cung thì sai số làm tròn khiến nét bị coi là tự cắt
        k = next((k for k in range(len(segs)) if segs[k][0] == "A" and segs[k - 1][0] == "L"), 0)
        segs = segs[k:] + segs[:k]
    pts = []
    for s in segs:
        if s[0] == "L":
            pts.append((s[1][0] + dx, s[1][1] + dy, 0.0))
            continue
        _, c, r, a0, sweep = s
        n = max(1, math.ceil(abs(sweep) / (math.pi / 2) - 0.12))     # mỗi đoạn 90°, góc bo hơi quá vẫn để 1 cung
        for k in range(n):
            a = a0 + sweep * k / n
            pts.append((c[0] + r * math.cos(a) + dx, c[1] + r * math.sin(a) + dy,
                        math.tan(sweep / n / 4)))
    if not closed:
        e = _end(segs[-1])
        pts.append((e[0] + dx, e[1] + dy, 0.0))
    msp.add_lwpolyline([(R(x), R(y), b) for x, y, b in pts], format="xyb", close=closed, dxfattribs=attr)


def _match(part: PartDrawing) -> tuple[list, list, dict]:
    """Nét vát nào trùng nét nào: (cụm hốc, vát của từng lỗ thủng, vát quanh mép phôi).

    Cụm hốc: [((mặt, độ sâu), [số thứ tự nét], khoá vát hoặc None, [vát])]. Layer phay ghi 'vat' thì vát MỌI nét của
    nó, còn quy tắc lồng nhau (đảo) tính trong từng layer, nên xét cả cụm nét chạm / lồng nhau: nét nào trong cụm cũng
    phải có đúng 1 cỡ vát đó. Vát ở đây là (khoá, số thứ tự). Chỉ xét vát kín không có đoạn vẽ thêm (Edge.whole)."""
    rings = [((key, i), Loop(e.segs).polygon().boundary) for key, edges in sorted(part.chamfers.items())
             for i, e in enumerate(edges) if e.closed and e.whole]

    def same(a, b) -> bool:
        return all(abs(p - q) <= 0.02 for p, q in zip(a.bounds, b.bounds)) and a.hausdorff_distance(b) <= 0.02

    used: set = set()
    phoi: dict = {}
    if len(part.outline) == 1:
        edge = part.outline[0].polygon().boundary
        for at, ring in rings:
            if at[0][2] < 0.005 and at[0][0] not in phoi and same(ring, edge):
                phoi[at[0][0]] = at
                used.add(at)
    hit: dict[tuple, tuple] = {}                # (khoá hốc, số thứ tự nét) -> vát
    lines = {pk: [lp.polygon().boundary for lp in loops] for pk, loops in part.pockets.items()}
    for at, ring in rings:
        side, _, offset = at[0]
        for pk in sorted(k for k in lines if k[0] == side and k[1] > offset + 0.004):
            j = next((j for j, g in enumerate(lines[pk]) if (pk, j) not in hit and same(ring, g)), None)
            if at not in used and j is not None:
                hit[pk, j] = at
                used.add(at)
                break
    clusters = []
    for pk, loops in part.pockets.items():
        polys = [lp.polygon() for lp in loops]
        left = set(range(len(loops)))
        while left:
            group = [left.pop()]
            for a in group:                     # danh sách dài thêm trong lúc duyệt -> gom cả cụm
                near = [b for b in left if polys[a].intersects(polys[b])]
                left.difference_update(near)
                group += near
            found = [hit.get((pk, j)) for j in group]
            keys = {at and at[0] for at in found}
            key = keys.pop() if len(keys) == 1 else None
            clusters.append((pk, sorted(group), key, found if key else []))
    thr: list = []
    for lp in part.thr:
        edge = lp.polygon().boundary
        mine = {at[0]: at for at, ring in rings if at not in used and same(ring, edge)}
        used.update(mine.values())
        thr.append(mine)
    return clusters, thr, phoi


def _plan_layers(parts: list[PartDrawing]) -> tuple[list, tuple | None, list]:
    """Chọn cách ghi vát ra ÍT LAYER nhất cho cả file. Trả về (_match của từng linh kiện, khoá vát ghi vào tên layer
    THR hoặc None, các khoá phải có layer VAT riêng).

    Vát quanh mép phôi luôn ghi vào tên layer phôi. Vát mép hốc ghi vào tên layer phay ('B2 vat C1') và vát mép lỗ
    ghi vào 'THR vat …' chỉ khi nhờ vậy khỏi cần layer VAT; đã phải có layer VAT cỡ đó, hoặc chỉ vài lỗ được vát, thì
    mọi lỗ nằm chung layer THR và nét vát nằm ở layer VAT."""
    plans = [_match(p) for p in parts]
    kinds: dict[tuple, set] = {}                # hốc -> các khoá vát (None = không vát) có ở độ sâu đó
    free: dict[tuple, int] = {}                 # khoá vát -> số nét không trùng hốc / lỗ / phôi nào
    for part, (clusters, thr, phoi) in zip(parts, plans):
        taken = {at for *_, ats in clusters for at in ats} | set(phoi.values()) | {a for m in thr for a in m.values()}
        for key, edges in part.chamfers.items():
            free[key] = free.get(key, 0) + sum((key, i) not in taken for i in range(len(edges)))
        for pk, _, key, _ in clusters:
            kinds.setdefault(pk, set()).add(key)
    holes = [m for _, thr, _ in plans for m in thr]
    thr_key, alone = None, []
    for key in sorted(free):
        extra = sum(key in ks and len(ks) > 1 for ks in kinds.values())     # layer phay bị tách làm 2 vì vát này
        some = any(key in m for m in holes)
        every = some and thr_key is None and all(key in m for m in holes)
        if free[key] or extra > 1 or (some and not every):
            alone.append(key)
        elif every:
            thr_key = key
    return plans, thr_key, alone


def _chamfer_name(key: tuple) -> str:
    side, c, offset = key
    return "VAT " + (f"{fmt(offset)}+" if offset else "") + f"C{fmt(c)}" + (" BOT" if side == "B" else "")


def write_drawing(parts: list[PartDrawing], out_path: str, places: list | None = None) -> list[str]:
    """Ghi các linh kiện thành 1 file DXF, tên ghi dưới từng cái (layer 0). Trả về tên layer đã tạo.

    places: góc trái-dưới (x, y) của từng linh kiện; không có thì xếp thành 1 hàng."""
    doc = ezdxf.new("R2018", units=4)
    msp = doc.modelspace()
    used: list[str] = []

    def layer(name, color):
        if name not in used:
            used.append(name)
            doc.layers.new(name, dxfattribs={"color": color})
        return name

    palette = (1, 4, 5, 32, 30, 94, 150, 200, 40, 52)
    depths = sorted({k for p in parts for k in p.pockets})
    colors = {k: palette[i % len(palette)] for i, k in enumerate(depths)}
    plans, thr_key, alone = _plan_layers(parts)
    x = 0.0
    for n, (part, (clusters, _, phoi)) in enumerate(zip(parts, plans)):
        x0, y0, x1, _ = part.bounds
        left, bottom = places[n] if places else (x, 0.0)
        dx, dy = left - x0, bottom - y0
        done = set()                            # vát đã ghi vào tên layer phôi / phay / lỗ
        name = f"PHOI {fmt(part.T)}"
        if phoi:
            at = phoi.get("F") or phoi["B"]
            both = len(phoi) == 2 and phoi["F"][0][1] == phoi["B"][0][1]
            name += f" vat C{fmt(at[0][1])}" + (" TOPBOT" if both else " BOT" if at[0][0] == "B" else "")
            done.update(phoi.values() if both else [at])
        for lp in part.outline:
            _add_path(msp, lp.segs, True, layer(name, 7), dx, dy)
        for (side, depth), group, key, ats in sorted(clusters, key=lambda k: (k[0], k[2] or ())):
            name = f"{side}{fmt(depth)}"
            if key and key not in alone:
                name += f" vat C{fmt(key[1])}"
                done.update(ats)
            for j in group:
                _add_path(msp, part.pockets[side, depth][j].segs, True, layer(name, colors[side, depth]), dx, dy)
        for lp, mine in zip(part.thr, plans[n][1]):
            if thr_key:
                done.add(mine[thr_key])
            name = "THR" + (" vat" + _chamfer_name(thr_key)[3:] if thr_key else "")
            _add_path(msp, lp.segs, True, layer(name, THR_COLOR), dx, dy)
        for key, edges in sorted(part.chamfers.items()):
            for i, e in enumerate(edges):
                if (key, i) not in done:
                    _add_path(msp, e.segs, e.closed, layer(_chamfer_name(key), 2 if key[0] == "B" else 3), dx, dy)
        for lp in part.engraved:
            _add_path(msp, lp.segs, True, layer("LASER", 11), dx, dy)
        label = msp.add_text(part.name, height=TEXT_H, dxfattribs={"layer": "0"})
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
