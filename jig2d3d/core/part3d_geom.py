"""Hình học dùng chung của Thiết kế 3D: mặt vẽ, hệ trục, cách ghi nhớ điểm / cạnh / mặt của khối để tìm lại sau khi sửa, phép hợp /
trừ có soát lại, lưới để hiển thị.

Bám theo bước trước: mỗi bước ghi các mặt nó sinh ra vào `Body.planes` (mặt đầu, mặt bên) và `Body.axes` (mặt trụ), khoá = (mã bước,
tên mặt). Thứ người dùng bấm chọn giữ khoá đó (`link`, `links`, `on`), nên đổi chiều cao hoặc đổi kích thước sketch thì nó dời theo.
Tham số `body` ở đây chỉ cần có 2 bảng đó.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import numpy as np

from .sketch_geo import SketchError

LOG = logging.getLogger("jig2d3d")
MESH_TOL = 0.05
FAIL = "Không dựng được khối này (biên dạng quá sát hoặc trùng mép khối có sẵn)."


# ------------------------------------------------------------------ mặt vẽ
@dataclass(frozen=True)
class Plane:
    """Mặt vẽ: pháp tuyến n (về phía người nhìn), cách gốc d."""
    n: tuple
    d: float = 0.0
    link: tuple = ()                        # (mã bước, tên mặt) – mặt nào của khối, hoặc (mã RefPlane, 'plane')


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


# ------------------------------------------------------------------ điểm / cạnh / mặt đã chọn
@dataclass(frozen=True)
class Spot:
    """Điểm đã chọn (đỉnh, trung điểm, tâm lỗ). links: các mặt đi qua nó – mặt phẳng (mã, tên, d), mặt trụ (mã, tên, tâm, hướng, R)."""
    p: tuple
    links: tuple = ()


@dataclass(frozen=True)
class EdgeRef:
    """Cạnh đã chọn: 2 đầu + điểm giữa lúc chọn; links[k] như `Spot.links` của đầu thứ k; on = các mặt chứa cả cạnh."""
    pts: tuple
    links: tuple = ((), ())
    on: tuple = ()


@dataclass(frozen=True)
class FaceRef:
    """Mặt phẳng đã chọn: mặt + 1 điểm nằm trên nó (2 mặt đồng phẳng thì lấy mặt gần điểm này)."""
    plane: Plane
    at: Spot


def _links(p, body) -> tuple:
    p = np.asarray(p, float)
    got, ways = [], []
    if body.planes:
        keys, val = list(body.planes), list(body.planes.values())
        n, d = np.array([v[0] for v in val]), np.array([v[1] for v in val])
        for k in np.flatnonzero(np.abs(n @ p - d) < 1e-4):
            if keys[k][1] != "plane" and all(abs(n[k] @ w) < 0.999 for w in ways):
                got.append((*keys[k], float(d[k])))
                ways.append(n[k])
    for key, (c, a, r) in body.axes.items():
        v = p - c
        if abs(np.linalg.norm(v - a * (v @ a)) - r) < 1e-4:
            got.append((*key, tuple(map(float, c)), tuple(map(float, a)), float(r)))
            break
    return tuple(got)


def _moved(p, links, body) -> np.ndarray:
    """Vị trí hiện tại của điểm đã ghi nhớ."""
    p = np.array(p, float)
    pin = [body.planes[k[:2]] for k in links if len(k) == 3 and k[:2] in body.planes]
    for k in links:
        if len(k) == 5 and k[:2] in body.axes:
            c, a, r = body.axes[k[:2]]
            v = p - np.array(k[2])
            v -= a * (v @ a)
            p = c + a * ((p - c) @ a) + v * (r / k[4])
            pin = [x for x in pin if abs(np.dot(x[0], a)) > 0.999]
            break
    if pin:
        n, d = np.array([x[0] for x in pin]), np.array([x[1] for x in pin])
        gap = d - n @ p
        if np.abs(gap).max() > 1e-9:
            p = p + np.linalg.lstsq(n, gap, rcond=None)[0]
    return p


def spot(p, body) -> Spot:
    return Spot(tuple(float(x) for x in p), _links(p, body))


def spot_at(s: Spot, body) -> np.ndarray:
    return _moved(s.p, s.links, body)


def _surfaces(pts, body) -> set:
    """Các mặt đã ghi chứa cả 3 điểm của cạnh."""
    q = np.asarray(pts, float)
    out = {k for k, (n, d) in body.planes.items() if k[1] != "plane" and np.abs(q @ np.asarray(n) - d).max() < 1e-4}
    for k, (c, a, r) in body.axes.items():
        v = q - c
        if np.abs(np.linalg.norm(v - np.outer(v @ a, a), axis=1) - r).max() < 1e-4:
            out.add(k)
    return out


def edge_ref(pts, body) -> EdgeRef:
    """Ghi nhớ 1 cạnh kèm các mặt mà nó nằm trên đó."""
    return EdgeRef(pts, (_links(pts[0], body), _links(pts[2], body)), tuple(sorted(_surfaces(pts, body))))


def find_edges(shape, refs, body) -> list:
    """Tìm lại các cạnh đã chọn trên khối hiện tại: [(TopoDS_Edge, (đầu, giữa, cuối), dài)]."""
    have = shape_edges(shape)
    mid = np.array([p for _, p, _ in have]).reshape(-1, 3, 3)
    out = []
    for ref in refs:
        a, m, b = (np.array(p) for p in ref.pts)
        a1, b1 = (_moved(p, k, body) for p, k in zip((a, b), ref.links))
        want = np.array([a1, m + (a1 - a + b1 - b) / 2, b1])
        if np.abs(a - b).max() < 1e-6:                      # vòng tròn kín: điểm giữa nằm ở phía đối diện
            want[1] = _moved(m, ref.links[0], body)
        err = np.minimum(np.abs(mid - want).max(axis=(1, 2)), np.abs(mid[:, ::-1] - want).max(axis=(1, 2)))
        k = int(np.argmin(err)) if len(err) else None
        if k is None or err[k] > 0.02:
            k = _same_surfaces(ref, have, mid, want, body)
        if k is None:
            raise SketchError("Không còn tìm thấy cạnh đã chọn (khối đã đổi hình). Hãy sửa bước này và chọn lại cạnh.")
        if all(not have[k][0].IsSame(o[0]) for o in out):
            out.append(have[k])
    return out


def _same_surfaces(ref: EdgeRef, have, mid, want, body) -> int | None:
    """Cạnh đã dài ra / ngắn đi: lấy cạnh nằm trên đúng 2 mặt cũ, gần chỗ cũ nhất."""
    on = {k for k in ref.on if k in body.planes or k in body.axes}
    if len(on) < 2:
        return None
    near = [k for k in range(len(have)) if len(on & _surfaces(mid[k], body)) >= 2]
    if not near:
        return None
    gap = [min(np.linalg.norm(q - want[1]) for q in mid[k]) for k in near]
    best = near[int(np.argmin(gap))]
    return best if len(near) == 1 or min(gap) <= have[best][2] else None


def resolve(plane: Plane, planes: dict) -> Frame:
    """Hệ trục của mặt vẽ, dời theo mặt mà nó bám vào."""
    if plane.link in planes:
        n, d = planes[plane.link]
        s = 1 if np.dot(n, plane.n) > 0 else -1
        return Frame(np.array(n) * s, d * s)
    return Frame(plane.n, plane.d)


def link_plane(n, d: float, planes: dict) -> Plane:
    """Mặt phẳng người dùng bấm -> Plane, có nhớ mặt của bước dựng khối trùng với nó (không có thì tới mặt tham chiếu)."""
    n = tuple(round(float(v), 9) + 0.0 for v in n)
    hit = ()
    for key, (m, e) in planes.items():
        s = float(np.dot(n, m))
        if abs(abs(s) - 1) < 1e-9 and abs(e * s - d) < 1e-5 and (not hit or hit[1] == "plane"):
            hit = key
            if key[1] != "plane":
                break
    return Plane(n, float(d), hit)


def face_ref(n, d: float, at, body) -> FaceRef:
    return FaceRef(link_plane(n, d, body.planes), spot(at, body))


def find_face(shape, ref: FaceRef, body):
    """TopoDS_Face đã chọn trên khối hiện tại."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    f = resolve(ref.plane, body.planes)
    at = vertex(spot_at(ref.at, body))
    best = (math.inf, None)
    for face in shape_faces(shape):
        flat = flat_of(face)
        if flat is None or flat[0] @ f.n < 1 - 1e-9 or abs(flat[1] - f.d) > 1e-4:
            continue
        dist = BRepExtrema_DistShapeShape(at, face).Value()
        if dist < best[0]:
            best = (dist, face)
    if best[1] is None:
        raise SketchError("Không còn tìm thấy mặt đã chọn (khối đã đổi hình). Hãy sửa bước này và chọn lại mặt.")
    return best[1]


def vertex(p):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.gp import gp_Pnt
    return BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, p))).Vertex()


# ------------------------------------------------------------------ đo khối, hợp / trừ
def volume(shape) -> float:
    from .step import shape_volume
    return shape_volume(shape)


def box_of(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    from .step import _fn
    b = Bnd_Box()
    _fn(BRepBndLib, "AddOptimal")(shape, b, False, False)
    return None if b.IsVoid() else tuple(tuple(round(x, 6) for x in (p.X(), p.Y(), p.Z())) for p in (b.CornerMin(), b.CornerMax()))


def corners(box) -> np.ndarray:
    return np.array([[box[i][0], box[j][1], box[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)])


def outward(shape):
    """OpenCascade có khi trả khối lộn trong ra ngoài (kéo ngược pháp tuyến): lật lại, không thì phép trừ sai."""
    return shape.Reversed() if volume(shape) < 0 else shape


def transformed(shape, m: np.ndarray):
    """Bản sao qua phép dời / xoay / đối xứng (ma trận 4 × 4)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    t = gp_Trsf()
    t.SetValues(*(float(x) for x in m[:3].ravel()))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def combine(shape, tools: list, cut: bool):
    """Hợp / trừ nhiều khối. Các khối rời nhau làm 1 lượt cho nhanh, soát thấy sai thì làm lại từng khối."""
    groups: list = []
    for t in tools:
        b = np.array(box_of(t) or ((0,) * 3,) * 2)
        for g in groups:
            if all((b[0] > o[1] + 1e-3).any() or (o[0] > b[1] + 1e-3).any() for o in g[1]):
                g[0].append(t)
                g[1].append(b)
                break
        else:
            groups.append(([t], [b]))
    for some, _ in groups:
        try:
            shape = _combine(shape, some, cut)
        except SketchError:
            if len(some) == 1:
                raise
            for t in some:
                shape = _combine(shape, [t], cut)
    return shape


def _combine(shape, tools: list, cut: bool):
    """1 lượt hợp / trừ; OpenCascade có khi trả khối sai mà không báo nên soát lại bằng thể tích phần giao."""
    from .step import _bool, _occ, _unify, _valid
    o = _occ()
    if shape is None:
        shape, tools = tools[0], tools[1:]
        if not tools:
            return shape
    a, b = volume(shape), sum(volume(t) for t in tools)
    for fuzzy in (0.0, 1e-4, 1e-3):
        both = volume(_bool(o, "BRepAlgoAPI_Common", [shape], tools, fuzzy))
        want = a - both if cut else a + b - both
        if want < 1e-6:
            raise SketchError("Vết cắt làm mất hết khối.")
        got = _bool(o, "BRepAlgoAPI_Cut" if cut else "BRepAlgoAPI_Fuse", [shape], tools, fuzzy)
        ok = lambda s: abs(volume(s) - want) <= 1e-4 * max(a, b) + 1e-3 and _valid(s)  # noqa: E731, B023
        if ok(got):
            neat = _unify(got)
            return neat if ok(neat) else got
    raise SketchError(FAIL)


# ------------------------------------------------------------------ mặt và cạnh của khối
def shape_faces(shape) -> list:
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    from .step import _fn
    out, fx = [], TopExp_Explorer(shape, TopAbs_FACE)
    while fx.More():
        out.append(_fn(TopoDS, "Face")(fx.Current()))
        fx.Next()
    return out


def _vec(p) -> np.ndarray:
    return np.array((p.X(), p.Y(), p.Z()))


def flat_of(face):
    """(pháp tuyến hướng ra ngoài khối, d) của mặt phẳng; mặt cong -> None."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_REVERSED
    s = BRepAdaptor_Surface(face)
    if s.GetType() != GeomAbs_Plane:
        return None
    pl = s.Plane()
    n = _vec(pl.Axis().Direction()) * (1 if pl.Direct() else -1) * (-1 if face.Orientation() == TopAbs_REVERSED else 1)
    return n, float(n @ _vec(pl.Location()))


def round_of(face):
    """(điểm trên trục, hướng trục, bán kính) của mặt trụ; mặt khác -> None."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    s = BRepAdaptor_Surface(face)
    if s.GetType() != GeomAbs_Cylinder:
        return None
    c = s.Cylinder()
    return _vec(c.Axis().Location()), _vec(c.Axis().Direction()), c.Radius()


def circle_of(edge):
    """(tâm, hướng trục, bán kính) của cạnh tròn / cung tròn; cạnh khác -> None."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle
    c = BRepAdaptor_Curve(edge)
    if c.GetType() != GeomAbs_Circle:
        return None
    k = c.Circle()
    return _vec(k.Location()), _vec(k.Axis().Direction()), k.Radius()


def face_edges(face) -> list:
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    from .step import _fn
    out, ex = [], TopExp_Explorer(face, TopAbs_EDGE)
    while ex.More():
        out.append(_fn(TopoDS, "Edge")(ex.Current()))
        ex.Next()
    return out


def shape_edges(shape) -> list:
    """[(TopoDS_Edge, (đầu, giữa, cuối), dài)] – bỏ đường nối của mặt tròn và cạnh suy biến."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_AbscissaPoint

    from .step import _fn
    seen: list = []
    buckets: dict = {}
    for face in shape_faces(shape):
        for e in face_edges(face):
            if any(e.IsSame(o) for o in buckets.get(hash(e), ())):
                continue
            if _fn(BRep_Tool, "Degenerated")(e) or _fn(BRep_Tool, "IsClosed")(e, face):
                continue
            c = BRepAdaptor_Curve(e)
            t0, t1 = c.FirstParameter(), c.LastParameter()
            pts = tuple(tuple(round(v, 7) for v in (p.X(), p.Y(), p.Z())) for p in (c.Value(t0), c.Value((t0 + t1) / 2), c.Value(t1)))
            buckets.setdefault(hash(e), []).append(e)
            seen.append((e, pts, _fn(GCPnts_AbscissaPoint, "Length")(c)))
    return seen


def faces_of(shape, edge) -> list:
    """Các mặt có cạnh này."""
    return [f for f in shape_faces(shape) if any(e.IsSame(edge) for e in face_edges(f))]


# ------------------------------------------------------------------ lưới để hiển thị và chọn
@dataclass
class View:
    verts: np.ndarray
    tris: np.ndarray
    owner: np.ndarray                       # tam giác -> số thứ tự mặt
    planes: list                            # mặt -> (n, d) nếu phẳng, None nếu cong
    edges: list                             # [(đường gấp khúc, (đầu, giữa, cuối))]
    face_edges: list                        # mặt -> các số thứ tự cạnh
    circles: list = field(default_factory=list)     # cạnh -> (tâm, hướng trục, bán kính) nếu là cung tròn, None nếu không
    rounds: list = field(default_factory=list)      # mặt -> (điểm trên trục, hướng trục, bán kính) nếu là mặt trụ
    _tips: tuple | None = None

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

    def chain(self, k: int) -> list:
        """Cạnh k và các cạnh nối tiếp tuyến với nó (Fillet / Chamfer luôn chạy hết chuỗi này)."""
        if self._tips is None:
            at: dict = {}
            tips = []
            for i, (path, _) in enumerate(self.edges):
                tips.append(((path[0], self._leave(i, 0)), (path[-1], self._leave(i, -1))))
                for p, w in tips[-1]:
                    at.setdefault(tuple(np.round(p, 3) + 0.0), []).append((i, w))
            self._tips = tips, at
        tips, at = self._tips
        got, todo = {k}, [k]
        while todo:
            for p, w in tips[todo.pop()]:
                for j, v in at[tuple(np.round(p, 3) + 0.0)]:
                    if j not in got and v @ w < -0.9998:    # lệch dưới 1°
                        got.add(j)
                        todo.append(j)
        return sorted(got)

    def _leave(self, i: int, end: int) -> np.ndarray:
        """Hướng đơn vị đi từ đầu cạnh vào trong cạnh."""
        path, c = self.edges[i][0], self.circles[i]
        v = path[1] - path[0] if end == 0 else path[-2] - path[-1]
        if c is not None:                                   # tiếp tuyến đúng, không theo dây cung
            t = np.cross(c[1], path[end] - c[0])
            v = t if t @ v > 0 else -t
        return v / max(np.linalg.norm(v), 1e-12)


def tessellate(shape) -> View:
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_Line
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location

    from .step import _fn
    BRepMesh_IncrementalMesh(shape, MESH_TOL, False, 0.2, True)
    number: dict = {}
    lines, circles = [], []
    for k, (e, pts, _) in enumerate(shape_edges(shape)):
        number.setdefault(hash(e), []).append((e, k))
        circles.append(circle_of(e))
        c = BRepAdaptor_Curve(e)
        if c.GetType() == GeomAbs_Line:
            lines.append((np.array(pts)[[0, 2]], pts))
            continue
        d = GCPnts_QuasiUniformDeflection(c, MESH_TOL)
        lines.append((np.array([(p.X(), p.Y(), p.Z()) for p in (d.Value(i) for i in range(1, d.NbPoints() + 1))]), pts))
    verts, tris, owner, planes, rounds, sides, base = [], [], [], [], [], [], 0
    for face in shape_faces(shape):
        back = face.Orientation() == TopAbs_REVERSED
        planes.append(flat_of(face))
        rounds.append(round_of(face) if planes[-1] is None else None)
        sides.append(sorted({k for x in face_edges(face) for e, k in number.get(hash(x), ()) if e.IsSame(x)}))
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
                sides, circles, rounds)
