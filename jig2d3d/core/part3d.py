"""Linh kiện thiết kế 3D kiểu SolidWorks: cây lệnh gồm sketch và các bước Extrude / Revolve / Fillet / Chamfer.

`Part.items` là danh sách theo thứ tự làm (`Sketch` hoặc `Feature`), không đổi được: sửa là tạo danh sách mới, nên hoàn tác chỉ
cần giữ danh sách cũ. `build(items)` dựng lần lượt từng bước và nhớ kết quả theo đoạn đầu danh sách, sửa bước cuối không phải
dựng lại các bước trước. Bước lỗi thì giữ khối của bước trước và ghi lỗi vào `Body.errors`.

Gốc toạ độ: gốc của sketch luôn là hình chiếu vuông góc của gốc linh kiện lên mặt vẽ, như SolidWorks. Z hướng lên.
Bám theo bước trước: sketch đặt trên mặt đầu / mặt đáy của 1 khối đùn, và cạnh bo / vát nằm trên mặt đó, giữ `link` = (mã bước,
'start' | 'end'), nên đổi chiều cao khối đùn thì chúng dời theo.
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache

import numpy as np

from . import sketch_geo as sk
from .safe_file import write_json
from .sketch_geo import SketchError

LOG = logging.getLogger("jig2d3d")
SUFFIX = ".jpart"
FORMAT = 1
BASE = {"TOP": (0.0, 0.0, 1.0), "FRONT": (0.0, -1.0, 0.0), "RIGHT": (1.0, 0.0, 0.0)}      # pháp tuyến 3 mặt gốc
EXTRUDE, REVOLVE, FILLET, CHAMFER = "extrude", "revolve", "fillet", "chamfer"
BLIND, MID, THROUGH = "blind", "mid", "through"
MESH_TOL = 0.05


# ------------------------------------------------------------------ dữ liệu
@dataclass(frozen=True)
class Plane:
    """Mặt vẽ: pháp tuyến n (về phía người nhìn), cách gốc d."""
    n: tuple
    d: float = 0.0
    link: tuple = ()                        # (mã bước, 'start' | 'end') – mặt đầu của khối đùn nào


@dataclass(frozen=True)
class Sketch:
    id: str
    name: str
    plane: Plane
    curves: tuple = ()                      # ((nét, là nét phụ), …)
    visible: bool = True
    rules: tuple = ()                       # ràng buộc và kích thước (`sketch_rules.Rule`)


@dataclass(frozen=True)
class EdgeRef:
    """Cạnh đã chọn: 2 đầu + điểm giữa lúc chọn; links[k] = ((mã bước, đầu nào, d lúc chọn), …) của đầu thứ k."""
    pts: tuple
    links: tuple = ((), ())


@dataclass(frozen=True)
class Feature:
    id: str
    name: str
    kind: str
    cut: bool = False
    sketch: str = ""
    picks: tuple = ()                       # điểm nằm trong các vùng đã chọn; rỗng = tự chọn (vòng trong là lỗ)
    end: str = BLIND
    depth: float = 10.0
    flip: bool = False
    axis: tuple | None = None               # nét làm trục xoay, hoặc ('U',) / ('V',) = trục ngang / dọc của sketch
    angle: float = 360.0
    edges: tuple = ()
    size: float = 1.0                       # bán kính bo / cạnh vát
    slope: float = 45.0                     # góc vát
    off: bool = False                       # tạm tắt bước này


@dataclass
class Body:
    shape: object = None
    volume: float = 0.0
    box: tuple | None = None
    planes: dict = field(default_factory=dict)      # (mã bước, 'start' | 'end') -> (n, d)
    sketches: dict = field(default_factory=dict)    # mã sketch -> (Sketch, Frame)
    errors: dict = field(default_factory=dict)      # mã bước -> báo lỗi
    _view: object = None                            # lưới để hiển thị, chỉ tính khi cần

    @property
    def view(self) -> "View | None":
        if self._view is None and self.shape is not None:
            self._view = tessellate(self.shape)
        return self._view


class Frame:
    """Hệ trục của mặt vẽ. X × Y = N; nhìn thẳng vào mặt thì trục Z (hoặc Y nếu mặt nằm ngang) hướng lên."""

    def __init__(self, n, d: float):
        n = np.array(n, float)
        n /= np.linalg.norm(n)
        up = np.array((0.0, 1.0, 0.0) if abs(n[2]) > 0.9999 else (0.0, 0.0, 1.0))
        y = up - n * float(up @ n)
        y /= np.linalg.norm(y)
        self.n, self.y, self.x, self.d = n, y, np.cross(y, n), float(d)
        self.o = n * self.d

    def to3d(self, pts, w: float = 0.0) -> np.ndarray:
        p = np.atleast_2d(np.asarray(pts, float))
        return self.o + p[:, :1] * self.x + p[:, 1:2] * self.y + self.n * w

    def to2d(self, pts) -> np.ndarray:
        p = np.atleast_2d(np.asarray(pts, float)) - self.o
        return np.column_stack((p @ self.x, p @ self.y))


# ------------------------------------------------------------------ vùng kín của sketch
@dataclass
class Region:
    ring: int
    holes: list
    level: int
    poly: object                            # shapely, đã khoét lỗ


class Profile:
    """Các vùng kín của 1 sketch (nét phụ không tính)."""

    def __init__(self, curves):
        import shapely
        from shapely.geometry import Polygon
        self.rings, self.open = sk.loops([c for c, aux in curves if not aux])
        pts = [sk.ring_points(r) for r in self.rings]
        polys = [Polygon(p) if len(p) > 2 else Polygon() for p in pts]
        keep = [i for i, p in enumerate(polys) if not p.is_empty and p.area > 1e-9]
        self.rings, polys = [self.rings[i] for i in keep], [polys[i] for i in keep]
        self.crossed = {i for i, p in enumerate(polys) if not p.is_valid}
        over = [[] for _ in polys]                      # các vòng bao ngoài vòng i
        good = [p if p.is_valid else p.buffer(0) for p in polys]
        for a, b in zip(*(shapely.STRtree(good).query(good) if good else ((), ()))):
            if a == b:
                continue
            both = good[a].intersection(good[b]).area
            if both <= 1e-3:
                continue
            if good[b].area >= good[a].area and both >= good[a].area - 0.02 * good[a].length - 1e-6:
                if good[b].area > good[a].area or b > a:
                    over[a].append(int(b))
            elif good[b].area > good[a].area or both < good[b].area - 0.02 * good[b].length - 1e-6:
                self.crossed |= {int(a), int(b)}
        self.regions = []
        for i in range(len(polys)):
            holes = [j for j in range(len(polys)) if i in over[j] and len(over[j]) == len(over[i]) + 1]
            rest = good[i].difference(shapely.union_all([good[j] for j in holes])) if holes else good[i]
            self.regions.append(Region(i, holes, len(over[i]), rest))

    def at(self, p) -> int | None:
        from shapely.geometry import Point
        q = Point(p)
        return next((k for k, r in enumerate(self.regions) if r.poly.contains(q)), None)

    def chosen(self, picks) -> list[int]:
        if not picks:
            return [k for k, r in enumerate(self.regions) if r.level % 2 == 0]
        got = [self.at(p) for p in picks]
        if None in got:
            raise SketchError("Vùng đã chọn không còn trong sketch, hãy chọn lại vùng.")
        return sorted(set(got))

    def toggled(self, picks, p) -> tuple:
        """Danh sách điểm chọn sau khi bấm vào vùng chứa p (bấm lần nữa là bỏ)."""
        hit = self.at(p)
        if hit is None:
            return picks
        now = self.chosen(picks)
        now = [k for k in now if k != hit] if hit in now else sorted([*now, hit])
        return tuple(tuple(self.regions[k].poly.representative_point().coords[0]) for k in now) or picks

    def faces(self, picks) -> list:
        """Mặt phẳng OpenCascade ở z = 0 của các vùng đã chọn."""
        from .step import _bool, _occ, _wire
        if not self.regions:
            x = self.open[0] if self.open else None
            raise SketchError("Sketch chưa có biên dạng kín." if x is None else
                              f"Biên dạng chưa kín hoặc chia nhánh ở ({x[0]:.2f}, {x[1]:.2f}).", x)
        o = _occ()
        make = lambda i: o["BRepBuilderAPI"].BRepBuilderAPI_MakeFace(_wire(o, self.rings[i], None), True).Face()  # noqa: E731
        out = []
        for k in self.chosen(picks):
            r = self.regions[k]
            if self.crossed & {r.ring, *r.holes}:
                raise SketchError("Các biên dạng cắt chéo nhau. Hãy dùng Trim bỏ phần thừa.")
            face = make(r.ring)
            if r.holes:
                face = _bool(o, "BRepAlgoAPI_Cut", [face], [make(j) for j in r.holes])
            out.append(face)
        return out


@lru_cache(maxsize=64)
def profile(curves: tuple) -> Profile:
    return Profile(curves)


# ------------------------------------------------------------------ dựng từng bước
def _volume(shape) -> float:
    from .step import shape_volume
    return shape_volume(shape)


def _box(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    from .step import _fn
    b = Bnd_Box()
    _fn(BRepBndLib, "AddOptimal")(shape, b, False, False)
    return None if b.IsVoid() else tuple(tuple(round(x, 6) for x in (p.X(), p.Y(), p.Z())) for p in (b.CornerMin(), b.CornerMax()))


def _corners(box) -> np.ndarray:
    return np.array([[box[i][0], box[j][1], box[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)])


def _outward(shape):
    """OpenCascade có khi trả khối lộn trong ra ngoài (kéo ngược pháp tuyến): lật lại, không thì phép trừ sai."""
    return shape.Reversed() if _volume(shape) < 0 else shape


def _span(f: Feature, frame: Frame, box) -> tuple[float, float]:
    """(đầu, cuối) của khối đùn, đo dọc pháp tuyến từ mặt vẽ."""
    s = (-1.0 if f.cut else 1.0) * (-1.0 if f.flip else 1.0)
    if f.end == THROUGH:
        if box is None:
            raise SketchError("Chưa có khối để cắt.")
        w = _corners(box) @ frame.n - frame.d
        far = float(w.max()) + 1 if s > 0 else float(w.min()) - 1
        if far * s <= 1:
            raise SketchError("Vết cắt không chạm vào khối. Hãy bấm Đảo chiều.")
        return 0.0, far
    if not f.depth > 1e-6:
        raise SketchError("Chiều sâu phải lớn hơn 0.")
    return (-s * f.depth / 2, s * f.depth / 2) if f.end == MID else (0.0, s * f.depth)


def axis_line(f: Feature, s: Sketch):
    """Trục xoay (điểm, điểm) trong sketch."""
    if f.axis == ("U",):
        return (0.0, 0.0), (1.0, 0.0)
    if f.axis == ("V",):
        return (0.0, 0.0), (0.0, 1.0)
    lines = [(c, aux) for c, aux in s.curves if c[0] == "L"]
    if f.axis and any(c == f.axis for c, _ in lines):
        return f.axis[1], f.axis[2]
    centers = [c for c, aux in lines if aux]
    if len(centers) == 1:
        return centers[0][1], centers[0][2]
    raise SketchError("Chọn trục xoay: bấm vào 1 đường thẳng của sketch, hoặc chọn trục ngang / dọc.")


def tools(f: Feature, s: Sketch, frame: Frame, box=None) -> list:
    """Các khối rời mà bước đùn / xoay thêm vào hoặc cắt đi."""
    from .step import _occ
    o = _occ()
    gp = o["gp"]
    prof = profile(s.curves)
    faces = prof.faces(f.picks)
    lo, hi = _span(f, frame, box) if f.kind == EXTRUDE else (0.0, 0.0)
    r = np.column_stack((frame.x, frame.y, frame.n))
    at = frame.o + frame.n * lo
    t = gp.gp_Trsf()
    t.SetValues(*(float(x) for i in range(3) for x in (*r[i], at[i])))
    faces = [o["BRepBuilderAPI"].BRepBuilderAPI_Transform(x, t, True).Shape() for x in faces]
    if f.kind == EXTRUDE:
        v = gp.gp_Vec(*(float(x) for x in frame.n * (hi - lo)))
        return [_outward(o["BRepPrimAPI"].BRepPrimAPI_MakePrism(x, v).Shape()) for x in faces]
    p, q = axis_line(f, s)
    d = sk.unit(sk.sub(q, p))
    for k in prof.chosen(f.picks):
        x = np.array(prof.regions[k].poly.exterior.coords)
        side = (x[:, 0] - p[0]) * d[1] - (x[:, 1] - p[1]) * d[0]
        if side.min() < -1e-3 and side.max() > 1e-3:
            raise SketchError("Biên dạng nằm ở cả 2 bên trục xoay. Biên dạng chỉ được nằm về 1 phía của trục.")
    if not 0 < f.angle <= 360:
        raise SketchError("Góc xoay phải lớn hơn 0 và không quá 360°.")
    a, b = frame.to3d([p, sk.add(p, d)])
    way = (b - a) * (-1 if f.flip else 1)
    ax = gp.gp_Ax1(gp.gp_Pnt(*map(float, a)), gp.gp_Dir(*map(float, way)))
    out = []
    for x in faces:
        mk = o["BRepPrimAPI"].BRepPrimAPI_MakeRevol
        out.append(_outward((mk(x, ax) if f.angle >= 360 else mk(x, ax, math.radians(f.angle))).Shape()))
    return out


def _combine(shape, tool, cut: bool):
    """Hợp / trừ 1 khối; OpenCascade có khi trả khối sai mà không báo nên soát lại bằng thể tích phần giao."""
    from .step import _bool, _occ, _unify, _valid
    o = _occ()
    a, b = _volume(shape), _volume(tool)
    for fuzzy in (0.0, 1e-4, 1e-3):
        both = _volume(_bool(o, "BRepAlgoAPI_Common", [shape], [tool], fuzzy))
        want = a - both if cut else a + b - both
        if want < 1e-6:
            raise SketchError("Vết cắt làm mất hết khối.")
        got = _bool(o, "BRepAlgoAPI_Cut" if cut else "BRepAlgoAPI_Fuse", [shape], [tool], fuzzy)
        ok = lambda s: abs(_volume(s) - want) <= 1e-4 * max(a, b) + 1e-3 and _valid(s)  # noqa: E731, B023
        if ok(got):
            neat = _unify(got)
            return neat if ok(neat) else got
    raise SketchError("Không dựng được khối này (biên dạng quá sát hoặc trùng mép khối có sẵn).")


def shape_edges(shape) -> list:
    """[(TopoDS_Edge, (đầu, giữa, cuối), dài)] – bỏ đường nối của mặt tròn và cạnh suy biến."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_AbscissaPoint
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    from .step import _fn
    seen: list = []
    buckets: dict = {}
    fx = TopExp_Explorer(shape, TopAbs_FACE)
    while fx.More():
        face = _fn(TopoDS, "Face")(fx.Current())
        fx.Next()
        ex = TopExp_Explorer(face, TopAbs_EDGE)
        while ex.More():
            e = _fn(TopoDS, "Edge")(ex.Current())
            ex.Next()
            if _fn(BRep_Tool, "Degenerated")(e) or _fn(BRep_Tool, "IsClosed")(e, face):
                continue
            c = BRepAdaptor_Curve(e)
            t0, t1 = c.FirstParameter(), c.LastParameter()
            pts = tuple(tuple(round(v, 7) for v in (p.X(), p.Y(), p.Z())) for p in (c.Value(t0), c.Value((t0 + t1) / 2), c.Value(t1)))
            key = tuple(round(v, 3) for v in pts[1])
            if any(e.IsSame(o) for o in buckets.get(key, ())):
                continue
            buckets.setdefault(key, []).append(e)
            seen.append((e, pts, _fn(GCPnts_AbscissaPoint, "Length")(c)))
    return seen


def edge_ref(pts, planes: dict) -> EdgeRef:
    """Ghi nhớ 1 cạnh kèm các mặt đầu khối đùn mà 2 đầu cạnh nằm trên đó."""
    def on(p):
        got, ways = [], []
        for (fid, end), (n, d) in planes.items():
            if abs(float(np.dot(n, p)) - d) < 1e-4 and all(abs(np.dot(n, w)) < 0.999 for w in ways):
                got.append((fid, end, d))
                ways.append(n)
        return tuple(got)
    return EdgeRef(pts, (on(pts[0]), on(pts[2])))


def find_edges(shape, refs, planes: dict) -> list:
    """Tìm lại các cạnh đã chọn trên khối hiện tại."""
    have = shape_edges(shape)
    out = []
    for ref in refs:
        shift = [sum((np.array(planes[(f, e)][0]) * (planes[(f, e)][1] - d) for f, e, d in side if (f, e) in planes),
                     np.zeros(3)) for side in ref.links]
        a, m, b = (np.array(p) for p in ref.pts)
        want = np.array([a + shift[0], m + (shift[0] + shift[1]) / 2, b + shift[1]])
        err = [min(np.abs(want - p).max(), np.abs(want - np.array(p)[::-1]).max()) for _, p, _ in have]
        k = int(np.argmin(err)) if err else -1
        if k < 0 or err[k] > 0.02:
            raise SketchError("Không còn tìm thấy cạnh đã chọn (khối đã đổi hình). Hãy sửa bước này và chọn lại cạnh.")
        if all(not have[k][0].IsSame(o[0]) for o in out):
            out.append(have[k])
    return out


def _dress(f: Feature, body: Body):
    """Bo góc / vát mép."""
    from .step import _fn, _occ, _valid
    if body.shape is None:
        raise SketchError("Chưa có khối để bo / vát.")
    if not f.edges:
        raise SketchError("Chọn ít nhất 1 cạnh.")
    if not f.size > 1e-6:
        raise SketchError("Kích thước bo / vát phải lớn hơn 0.")
    fail = SketchError("Không bo được với bán kính này. Hãy giảm bán kính hoặc bỏ bớt cạnh." if f.kind == FILLET else
                       "Không vát được với kích thước này. Hãy giảm kích thước hoặc bỏ bớt cạnh.")
    edges = find_edges(body.shape, f.edges, body.planes)
    fillet = _occ()["BRepFilletAPI"]
    try:
        if f.kind == FILLET:
            mk = fillet.BRepFilletAPI_MakeFillet(body.shape)
            for e, _, _ in edges:
                mk.Add(float(f.size), e)
        else:
            mk = fillet.BRepFilletAPI_MakeChamfer(body.shape)
            if not 0 < f.slope < 90:
                raise SketchError("Góc vát phải lớn hơn 0 và nhỏ hơn 90°.")
            for e, _, _ in edges:
                if abs(f.slope - 45) < 1e-9:
                    mk.Add(float(f.size), e)
                else:
                    sides = _faces_of(body.shape, e)
                    mk.AddDA(float(f.size), math.radians(f.slope), e, _fn(_occ()["TopoDS"].TopoDS, "Face")(sides[-1 if f.flip else 0]))
        mk.Build()
        if not mk.IsDone():
            raise fail
        got = mk.Shape()
    except SketchError:
        raise
    except Exception as e:                                  # Standard_Failure: bán kính quá lớn
        LOG.info("Bo / vát lỗi: %s", e)
        raise fail from e
    # khối hỏng mà đem ghi STEP thì có khi sập cả chương trình; phần đổi không thể quá tổng chiều dài cạnh × cỡ²
    most = sum(n for _, _, n in shape_edges(body.shape)) * f.size ** 2 * max(1.0, math.tan(math.radians(f.slope)))
    change = abs(_volume(got) - body.volume)
    if not _valid(got) or not 1e-9 < change <= most:
        raise fail
    return got


def _faces_of(shape, edge) -> list:
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    out = []
    fx = TopExp_Explorer(shape, TopAbs_FACE)
    while fx.More():
        ex = TopExp_Explorer(fx.Current(), TopAbs_EDGE)
        while ex.More():
            if ex.Current().IsSame(edge):
                out.append(fx.Current())
                break
            ex.Next()
        fx.Next()
    return out


def resolve(plane: Plane, planes: dict) -> Frame:
    """Hệ trục của mặt vẽ, dời theo mặt đầu khối đùn mà nó bám vào."""
    if plane.link in planes:
        n, d = planes[plane.link]
        s = 1 if np.dot(n, plane.n) > 0 else -1
        return Frame(np.array(n) * s, d * s)
    return Frame(plane.n, plane.d)


def link_plane(n, d: float, planes: dict) -> Plane:
    """Mặt phẳng người dùng bấm -> Plane, có nhớ mặt đầu khối đùn trùng với nó."""
    n = tuple(round(float(v), 9) + 0.0 for v in n)
    for key, (m, e) in planes.items():
        s = float(np.dot(n, m))
        if abs(abs(s) - 1) < 1e-9 and abs(e * s - d) < 1e-5:
            return Plane(n, float(d), key)
    return Plane(n, float(d))


@lru_cache(maxsize=256)
def _build(items: tuple) -> Body:
    if not items:
        return Body()
    prev, it = _build(items[:-1]), items[-1]
    out = replace(prev, planes=dict(prev.planes), sketches=dict(prev.sketches), errors=dict(prev.errors))
    if isinstance(it, Sketch):
        if it.plane.link and it.plane.link not in prev.planes:
            out.errors[it.id] = "Mặt đặt sketch không còn, đang dùng vị trí cũ."
        out.sketches[it.id] = (it, resolve(it.plane, prev.planes))
        return out
    if it.off:
        return out
    try:
        if it.kind in (EXTRUDE, REVOLVE):
            if it.sketch not in prev.sketches:
                raise SketchError("Không tìm thấy sketch của bước này.")
            s, frame = prev.sketches[it.sketch]
            if it.cut and prev.shape is None:
                raise SketchError("Chưa có khối để cắt.")
            shape = prev.shape
            for tool in tools(it, s, frame, prev.box):
                shape = tool if shape is None else _combine(shape, tool, it.cut)
            if it.cut and prev.volume - _volume(shape) < 1e-6:
                raise SketchError("Vết cắt không chạm vào khối. Hãy bấm Đảo chiều.")
            if it.kind == EXTRUDE:
                lo, hi = _span(it, frame, prev.box)
                n = tuple(float(v) for v in frame.n)
                out.planes[(it.id, "start")] = (n, frame.d + lo)
                if it.end != THROUGH:
                    out.planes[(it.id, "end")] = (n, frame.d + hi)
        else:
            shape = _dress(it, prev)
        out.shape, out.volume, out.box, out._view = shape, _volume(shape), _box(shape), None
    except SketchError as e:
        out.errors[it.id] = str(e)
    except Exception:                                       # lỗi trong OpenCascade: giữ khối của bước trước
        LOG.exception("Không dựng được bước %s", it.name)
        out.errors[it.id] = "Không dựng được khối này (biên dạng quá sát hoặc trùng mép khối có sẵn)."
    return out


def build(items) -> Body:
    items = tuple(items)
    for k in range(50, len(items), 50):                     # cây lệnh dài: không để đệ quy quá sâu
        _build(items[:k])
    return _build(items)


# ------------------------------------------------------------------ lưới để hiển thị và chọn
@dataclass
class View:
    verts: np.ndarray
    tris: np.ndarray
    owner: np.ndarray                       # tam giác -> số thứ tự mặt
    planes: list                            # mặt -> (n, d) nếu phẳng, None nếu cong
    edges: list                             # [(đường gấp khúc, (đầu, giữa, cuối))]
    face_edges: list                        # mặt -> các số thứ tự cạnh

    def pick(self, at, way):
        """(khoảng cách, mặt) đầu tiên mà tia gặp; không gặp -> None."""
        if not len(self.tris):
            return None
        a, b, c = (self.verts[self.tris[:, k]] for k in range(3))
        u, v = b - a, c - a
        h = np.cross(np.broadcast_to(way, v.shape), v)
        det = np.einsum("ij,ij->i", u, h)
        with np.errstate(divide="ignore", invalid="ignore"):
            s = np.asarray(at) - a
            p = np.einsum("ij,ij->i", s, h) / det
            q = np.cross(s, u)
            r = q @ np.asarray(way) / det
            t = np.einsum("ij,ij->i", v, q) / det
            hit = (np.abs(det) > 1e-14) & (p >= -1e-9) & (r >= -1e-9) & (p + r <= 1 + 1e-9)
        if not hit.any():
            return None
        t = np.where(hit, t, np.inf)
        k = int(np.argmin(t))
        return float(t[k]), int(self.owner[k])


def tessellate(shape) -> View:
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_Line, GeomAbs_Plane
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    from .step import _fn
    BRepMesh_IncrementalMesh(shape, MESH_TOL, False, 0.2, True)
    edges = shape_edges(shape)
    lines = []
    for e, pts, _ in edges:
        c = BRepAdaptor_Curve(e)
        if c.GetType() == GeomAbs_Line:
            lines.append((np.array(pts)[[0, 2]], pts))
            continue
        d = GCPnts_QuasiUniformDeflection(c, MESH_TOL)
        lines.append((np.array([(p.X(), p.Y(), p.Z()) for p in (d.Value(i) for i in range(1, d.NbPoints() + 1))]), pts))
    verts, tris, owner, planes, face_edges, base = [], [], [], [], [], 0
    fx = TopExp_Explorer(shape, TopAbs_FACE)
    while fx.More():
        face = _fn(TopoDS, "Face")(fx.Current())
        fx.Next()
        back = face.Orientation() == TopAbs_REVERSED
        surf = BRepAdaptor_Surface(face)
        if surf.GetType() == GeomAbs_Plane:
            pl = surf.Plane()
            n = pl.Axis().Direction()
            n = np.array((n.X(), n.Y(), n.Z())) * (1 if pl.Direct() else -1) * (-1 if back else 1)
            at = pl.Location()
            planes.append((n, float(n @ (at.X(), at.Y(), at.Z()))))
        else:
            planes.append(None)
        mine = []
        ex = TopExp_Explorer(face, TopAbs_EDGE)
        while ex.More():
            mine += [k for k, (e, _, _) in enumerate(edges) if e.IsSame(ex.Current())]
            ex.Next()
        face_edges.append(sorted(set(mine)))
        loc = TopLoc_Location()
        mesh = _fn(BRep_Tool, "Triangulation")(face, loc)
        if mesh is None:
            continue
        t = loc.Transformation()
        verts += [(p.X(), p.Y(), p.Z()) for p in (mesh.Node(i).Transformed(t) for i in range(1, mesh.NbNodes() + 1))]
        for i in range(1, mesh.NbTriangles() + 1):
            a, b, c = mesh.Triangle(i).Get()
            tris.append((base + a - 1, base + c - 1, base + b - 1) if back else (base + a - 1, base + b - 1, base + c - 1))
            owner.append(len(planes) - 1)
        base += mesh.NbNodes()
    return View(np.array(verts, float).reshape(-1, 3), np.array(tris, int).reshape(-1, 3), np.array(owner, int), planes, lines,
                face_edges)


# ------------------------------------------------------------------ bản thiết kế
PREFIX = {(EXTRUDE, False): "Extrude", (EXTRUDE, True): "Extrude Cut", (REVOLVE, False): "Revolve", (REVOLVE, True): "Revolve Cut",
          (FILLET, False): "Fillet", (CHAMFER, False): "Chamfer"}


class Part:
    """Linh kiện đang thiết kế + lịch sử hoàn tác."""

    def __init__(self):
        self.items: tuple = ()
        self.path: str | None = None
        self._undo: list = []
        self._redo: list = []
        self._saved = self.items

    @property
    def dirty(self) -> bool:
        return self.items != self._saved

    def get(self, i: str):
        return next((x for x in self.items if x.id == i), None)

    def index(self, i: str) -> int:
        return next(k for k, x in enumerate(self.items) if x.id == i)

    def new_id(self) -> str:
        used = {int(x.id) for x in self.items if x.id.isdigit()}
        used |= {int(x.id) for s in (*self._undo, *self._redo) for x in s if x.id.isdigit()}
        return str(max(used, default=0) + 1)

    def new_name(self, prefix: str) -> str:
        used, k = {x.name for x in self.items}, 1
        while f"{prefix}{k}" in used:
            k += 1
        return f"{prefix}{k}"

    def set(self, items):
        items = tuple(items)
        if items != self.items:
            self._undo.append(self.items)
            del self._undo[:-200]
            self._redo.clear()
            self.items = items

    def put(self, item):
        """Thêm vào cuối cây lệnh, hoặc thay bước cùng mã."""
        if self.get(item.id) is None:
            self.set((*self.items, item))
        else:
            self.set(item if x.id == item.id else x for x in self.items)

    def users(self, i: str) -> list:
        """Các bước dùng sketch i."""
        return [x for x in self.items if isinstance(x, Feature) and x.sketch == i]

    def remove(self, i: str):
        """Xoá 1 bước; xoá sketch thì xoá luôn các bước dùng nó."""
        gone = {i, *(x.id for x in self.users(i))}
        self.set(x for x in self.items if x.id not in gone)

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self.items)
        self.items = self._undo.pop()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self.items)
        self.items = self._redo.pop()
        return True

    def body(self) -> Body:
        return build(self.items)

    # --- file
    def save(self, path: str):
        write_json(path, {"jpart": FORMAT, "items": [
            {"type": "sketch" if isinstance(x, Sketch) else "feature", **asdict(x)} for x in self.items]})
        self.path, self._saved = path, self.items

    @classmethod
    def load(cls, path: str) -> "Part":
        try:
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
            if d["jpart"] > FORMAT:
                raise SketchError("File này do bản phần mềm mới hơn tạo ra, hãy cập nhật phần mềm.")
            items = []
            for x in d["items"]:
                x = {k: _tuple(v) for k, v in x.items()}
                kind = x.pop("type")
                if kind == "sketch":
                    x["plane"] = Plane(**x["plane"])
                    for c, _ in x["curves"]:
                        if c[0] not in "LCA" or len(c) != {"L": 3, "C": 3, "A": 5}[c[0]]:
                            raise ValueError(c)
                    items.append(Sketch(**x))
                else:
                    x["edges"] = tuple(EdgeRef(**e) for e in x["edges"])
                    items.append(Feature(**x))
        except SketchError:
            raise
        except (ValueError, KeyError, TypeError, IndexError) as e:
            raise SketchError("File thiết kế bị hỏng hoặc không đúng định dạng.") from e
        out = cls()
        out.items = out._saved = tuple(items)
        out.path = path
        return out

    # --- xuất
    def solid(self):
        b = self.body()
        if b.shape is None:
            raise SketchError("Chưa có khối 3D để xuất.")
        return b.shape

    def export_step(self, path: str, name: str):
        from .step import save_step
        save_step(path, self.solid(), name)

    def export_block(self, dxf: str, step: str, name: str, edges: str = "all") -> str:
        """Ghi STEP và DXF chứa block 2D trỏ tới STEP đó: chép block vào khung lapghep thì phần mềm dựng lại đúng khối này.
        Trả về tên block."""
        from .step_part import make_block_dxf
        self.export_step(step, name)
        return make_block_dxf([step], dxf, "Z+", edges)[0]


def _tuple(v):
    if isinstance(v, dict):
        return {k: _tuple(x) for k, x in v.items()}
    return tuple(_tuple(x) for x in v) if isinstance(v, (list, tuple)) else v
