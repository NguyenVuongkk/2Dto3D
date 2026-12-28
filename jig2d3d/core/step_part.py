"""Linh kiện 3D (file STEP) <-> block 2D.

make_block_dxf: mỗi file STEP thành 1 block trong DXF (hình chiếu từ trên xuống) để người dùng chép vào bản vẽ
lắp ghép. Block mang đường dẫn file STEP trong XDATA, nên khi dựng lắp ghép phần mềm lấy ĐÚNG khối 3D gốc
(kể cả mặt cong), còn hình 2D chỉ quyết định vị trí XY và góc xoay.

Toạ độ trong block: góc trái-dưới của hình chiếu tại (0, 0), đáy linh kiện tại z = 0.

Hướng đặt linh kiện: người dùng chọn hướng Z rồi X trên file 3D, Y = Z × X. Lưu thành chuỗi
'XY:x1,x2,x3,y1,y2,y3' (orientation_code); các mã cũ 'Z+', 'Y-'… (UP_AXES) vẫn đọc được.
"""
from __future__ import annotations

import logging
import math
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import ezdxf
import numpy as np
import shapely
from shapely.geometry import Polygon
from shapely.ops import unary_union

from . import step_cache
from .batch import safe_name, unique_names
from .step import _fn, _occ

LOG = logging.getLogger("jig2d3d")
APPID = "JIG2D3D"
EDGE_LAYER = "STEP_NET"            # nét cạnh bên trong, chỉ để nhìn
THR_COLOR = 6                  # màu layer cắt thủng trong mọi DXF phần mềm tạo ra (người dùng chọn)
MESH_TOL = 0.05                    # mm – sai lệch khi chia lưới mặt cong
# mã theo mặt hướng lên: (hướng X, hướng Y) của bản vẽ tính trong toạ độ file 3D
UP_AXES = {"Z+": ((1, 0, 0), (0, 1, 0)), "Z-": ((1, 0, 0), (0, -1, 0)),
           "Y+": ((1, 0, 0), (0, 0, -1)), "Y-": ((1, 0, 0), (0, 0, 1)),
           "X+": ((0, 0, -1), (0, 1, 0)), "X-": ((0, 0, 1), (0, 1, 0))}


@dataclass
class StepPart:
    shape: object                  # TopoDS_Shape
    verts: np.ndarray
    tris: np.ndarray
    outline: object                # shapely Polygon / MultiPolygon: hình chiếu từ trên

    @property
    def height(self) -> float:
        return float(self.verts[:, 2].max() - self.verts[:, 2].min())


def _move(shape, trsf, copy: bool = True):
    """Dời/xoay khối. copy=False: chỉ đổi vị trí (dùng chung hình học với khối gốc) – nhanh hơn nhiều với khối lớn
    như bảng mạch; phép phản chiếu OpenCascade vẫn tự sao chép."""
    return _occ()["BRepBuilderAPI"].BRepBuilderAPI_Transform(shape, trsf, copy).Shape()


def orientation_code(x, y) -> str:
    return "XY:" + ",".join(f"{round(float(v), 7) + 0.0:g}" for v in (*x, *y))


def orientation_matrix(code: str) -> np.ndarray:
    """Ma trận quay 3×3, các hàng là trục X, Y, Z của bản vẽ trong toạ độ file 3D."""
    if code.startswith("XY:"):
        v = [float(t) for t in code[3:].split(",")]
        x, y = np.array(v[:3]), np.array(v[3:])
    else:
        x, y = (np.array(t, float) for t in UP_AXES.get(code, UP_AXES["Z+"]))
    x = x / np.linalg.norm(x)
    y = y - x * (x @ y)                     # ép Y vuông góc X
    if np.linalg.norm(y) < 1e-6:
        raise ValueError("Hướng Y phải vuông góc với hướng X.")
    y = y / np.linalg.norm(y)
    return np.array([x, y, np.cross(x, y)])


def _mesh(shape, with_planar: bool = False, tol: float = MESH_TOL):
    """Lưới tam giác của khối, đỉnh trùng được gộp lại. with_planar=True -> thêm mảng bool mặt phẳng theo OCC."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    BRepMesh_IncrementalMesh(shape, tol, False, 0.3, True)
    verts, tris, planar = [], [], []
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        face = _fn(TopoDS, "Face")(ex.Current())
        loc = TopLoc_Location()
        mesh = _fn(BRep_Tool, "Triangulation")(face, loc)
        if mesh is not None:
            is_plane = (BRepAdaptor_Surface(face).GetType() == GeomAbs_Plane) if with_planar else True
            trsf = loc.Transformation()
            base = len(verts)
            for i in range(1, mesh.NbNodes() + 1):
                p = mesh.Node(i).Transformed(trsf)
                verts.append((p.X(), p.Y(), p.Z()))
            flip = face.Orientation() == TopAbs_REVERSED
            for i in range(1, mesh.NbTriangles() + 1):
                a, b, c = mesh.Triangle(i).Get()
                if flip:
                    b, c = c, b
                tris.append((base + a - 1, base + b - 1, base + c - 1))
                if with_planar:
                    planar.append(is_plane)
        ex.Next()
    if not tris:
        raise ValueError("File 3D không có khối nào.")
    v = np.array(verts, float)
    _, first, inverse = np.unique(np.round(v, 4), axis=0, return_index=True, return_inverse=True)
    t = inverse.ravel()[np.array(tris)]
    ok = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])
    if with_planar:
        return v[first], t[ok], np.array(planar, dtype=bool)[ok]
    return v[first], t[ok]


def _silhouette(verts, tris):
    """Hình chiếu của khối lên mặt phẳng XY."""
    p = verts[tris][:, :, :2]
    area = ((p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1])
            - (p[:, 2, 0] - p[:, 0, 0]) * (p[:, 1, 1] - p[:, 0, 1]))
    up = p[area > 1e-8]            # chỉ cần các mặt hướng lên
    u = _union_triangles(up).buffer(0.002).buffer(-0.002)
    return u.simplify(0.005)


def _union_triangles(tris_xy: np.ndarray):
    """Hợp các tam giác (n, 3, 2). File lớn (vd bảng mạch hàng trăm nghìn tam giác) thì chia thành dải theo X,
    hợp từng dải ở nhiều luồng (shapely nhả GIL khi gọi GEOS) rồi hợp các dải lại: kết quả như cũ nhưng nhanh gấp 5-6 lần."""
    polys = shapely.polygons(tris_xy)
    n = min(16, os.cpu_count() or 1)
    if len(polys) < 20000 or n < 2:
        return unary_union(polys)
    cx = tris_xy[:, :, 0].mean(axis=1)
    strip = np.minimum(((cx - cx.min()) / (np.ptp(cx) + 1e-9) * n).astype(int), n - 1)
    chunks = [polys[strip == k] for k in range(n) if (strip == k).any()]
    with ThreadPoolExecutor(len(chunks)) as ex:
        return unary_union(list(ex.map(shapely.union_all, chunks)))


def read_step_shape(path: str):
    """Đọc khối TopoDS_Shape gốc từ file STEP (chưa chia lưới, chưa xoay)."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    reader = STEPControl_Reader()
    if reader.ReadFile(path) != IFSelect_RetDone:
        raise ValueError("Không đọc được file STEP.")
    reader.TransferRoots()
    return reader.OneShape()


def orient_shape(shape, orient: str = "Z+"):
    """Xoay khối TopoDS_Shape theo mã hướng (không chia lưới)."""
    R = orientation_matrix(orient)
    if np.allclose(R, np.eye(3)):
        return shape
    gp = _occ()["gp"]
    t = gp.gp_Trsf()
    t.SetValues(*(float(v) for row in R for v in (*row, 0.0)))
    return _move(shape, t)


def read_step(path: str):
    """(khối gốc, đỉnh, tam giác) của file STEP, chưa xoay."""
    shape = read_step_shape(path)
    return (shape, *_mesh(shape))


def read_step_planar(path: str):
    """(khối gốc, đỉnh, tam giác, mảng bool mặt phẳng) dùng cho hộp thoại chọn hướng."""
    shape = read_step_shape(path)
    return (shape, *_mesh(shape, with_planar=True))


_MEM: dict[tuple, StepPart] = {}        # khối đọc gần nhất, dùng lại cho bộ sau / lần cập nhật bản vẽ sau
MEM_TRIS = 1_500_000                    # tổng số tam giác giữ trong bộ nhớ (~100 MB)


def load_step_part(path: str, orient: str = "Z+") -> StepPart:
    """Đọc file STEP, xoay theo hướng đã chọn, chia lưới 1 lần và dời góc bao về gốc toạ độ."""
    st = os.stat(path)
    key = (os.path.normcase(os.path.abspath(path)), st.st_size, st.st_mtime_ns, orient)
    part = _MEM.pop(key, None) or _load_step_part(path, orient)
    _MEM[key] = part                    # vừa dùng: xếp cuối
    while len(_MEM) > 1 and sum(len(p.tris) for p in _MEM.values()) > MEM_TRIS:
        del _MEM[next(iter(_MEM))]
    return part


def _load_step_part(path: str, orient: str) -> StepPart:
    cached = step_cache.load(path, orient, MESH_TOL)
    if cached is not None:
        return StepPart(*cached)
    stem = step_cache.key_of(path, orient, MESH_TOL)
    gp = _occ()["gp"]
    shape = orient_shape(read_step_shape(path), orient)
    verts, tris = _mesh(shape)
    low = verts.min(axis=0)
    t = gp.gp_Trsf()
    t.SetTranslation(gp.gp_Vec(*(float(-v) for v in low)))
    shape = _move(shape, t, False)
    verts = verts - low
    part = StepPart(shape, verts, tris, _silhouette(verts, tris))
    step_cache.save(path, orient, MESH_TOL, stem, part.shape, part.verts, part.tris, part.outline)
    return part


def _sharp_pairs(verts, tris) -> list[tuple]:
    """Các cạnh lưới gấp từ 30° trở lên: cặp chỉ số đỉnh."""
    n = np.cross(verts[tris[:, 1]] - verts[tris[:, 0]], verts[tris[:, 2]] - verts[tris[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    owner: dict[tuple, list] = {}
    for k, t in enumerate(tris):
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            owner.setdefault((min(a, b), max(a, b)), []).append(k)
    return [ab for ab, ks in owner.items()
            if len(ks) != 2 or float(n[ks[0]] @ n[ks[1]]) <= math.cos(math.radians(30))]


def _sharp_edges(verts, tris) -> list[tuple]:
    """Các đoạn cạnh gấp, chiếu lên XY (bỏ đoạn thẳng đứng và đoạn trùng)."""
    out = {}
    for a, b in _sharp_pairs(verts, tris):
        p, q = tuple(np.round(verts[a, :2], 3)), tuple(np.round(verts[b, :2], 3))
        if p != q:
            out[(min(p, q), max(p, q))] = None
    return list(out)


def block_edges(verts, tris, mode: str = "all") -> list[tuple]:
    """Nét trong block (đoạn XY). mode: 'all' = mọi cạnh, 'front' = chỉ nét thấy khi nhìn từ mặt trước (Z+),
    'back' = chỉ nét thấy từ mặt sau. Nét mặt sau vẫn vẽ theo hướng nhìn từ trên (không lật) để khớp vị trí."""
    if mode == "all":
        return _sharp_edges(verts, tris)
    v = verts * (1.0, 1.0, -1.0 if mode == "back" else 1.0)      # mặt đang xét luôn là phía +Z
    ends = v[np.array(_sharp_pairs(verts, tris))]                 # (cạnh, 2 đầu, xyz)
    length = np.linalg.norm(ends[:, 1, :2] - ends[:, 0, :2], axis=1)
    ends, length = ends[length > 1e-3], length[length > 1e-3]     # bỏ cạnh thẳng đứng
    if not len(ends):
        return []
    # chia mỗi cạnh thành đoạn ≤ 0.5 mm, đoạn nào có mặt nằm cao hơn điểm giữa của nó thì bị che
    count = np.clip(np.ceil(length / 0.5), 1, 400).astype(int)
    edge = np.repeat(np.arange(len(ends)), count)
    k = np.arange(count.sum()) - np.repeat(np.cumsum(count) - count, count)
    t = (k + 0.5) / count[edge]
    mid = ends[edge, 0] + (ends[edge, 1] - ends[edge, 0]) * t[:, None]

    f = v[tris]
    u, w = f[:, 1] - f[:, 0], f[:, 2] - f[:, 0]
    det = u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0]
    flat = np.abs(det) > 0.01 * np.maximum(np.linalg.norm(np.cross(u, w), axis=1), 1e-12)   # bỏ mặt đứng
    f, u, w, det = f[flat], u[flat], w[flat], det[flat]
    lo, hi = f[:, :, :2].min(axis=1), f[:, :, :2].max(axis=1)
    tree = shapely.STRtree(shapely.box(lo[:, 0], lo[:, 1], hi[:, 0], hi[:, 1]))
    hidden = np.zeros(len(mid), bool)
    for start in range(0, len(mid), 20000):
        part = mid[start:start + 20000]
        i, j = tree.query(shapely.points(part[:, :2]))
        d = part[i] - f[j, 0]
        a = (d[:, 0] * w[j, 1] - d[:, 1] * w[j, 0]) / det[j]
        b = (u[j, 0] * d[:, 1] - u[j, 1] * d[:, 0]) / det[j]
        over = (a >= -1e-6) & (b >= -1e-6) & (a + b <= 1 + 1e-6) & (a * u[j, 2] + b * w[j, 2] - d[:, 2] > 0.02)
        hidden[start + i[over]] = True

    out = {}
    first = 0
    for e, n in enumerate(count):                                 # nối các đoạn thấy liên tiếp
        seen = np.concatenate(([False], ~hidden[first:first + n], [False]))
        first += n
        turns = np.flatnonzero(seen[1:] != seen[:-1])
        for s, stop in zip(turns[::2], turns[1::2]):
            p, q = (tuple(np.round(ends[e, 0, :2] + (ends[e, 1, :2] - ends[e, 0, :2]) * x / n, 3))
                    for x in (s, stop))
            if p != q:
                out[(min(p, q), max(p, q))] = None
    return list(out)


# ------------------------------------------------------------------ nét trong block
def _project(shape, mode: str, fast: bool = False) -> list:
    """Chiếu các cạnh B-rep và đường bao mặt cong của khối lên XY bằng OpenCascade (HLR).

    Lấy được cả nét mà lưới tam giác không có: cạnh tiếp tuyến ở góc bo / mặt lượn, đường ranh giữa 2 mặt
    phẳng nhau, đường bao trụ nằm ngang; cung tròn giữ là cung thật. fast=True: chiếu trên lưới tam giác (cùng bộ nét, chỉ toàn đoạn thẳng) – nhanh hơn
    vài chục lần với file lớn, dùng cho khung xem trước. Trả về danh sách nét (xem block_curves)."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape, HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape

    if mode == "back":                     # mặt đáy lật lên trên, XY giữ nguyên
        t = _occ()["gp"].gp_Trsf()
        t.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)))
        shape = _move(shape, t)
    view = HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1), gp_Dir(1, 0, 0)))
    if fast:
        BRepMesh_IncrementalMesh(shape, MESH_TOL, False, 0.3, True)      # khối vừa xoay chưa có lưới
        algo = HLRBRep_PolyAlgo()
        algo.Load(shape)
        algo.Projector(view)
        algo.Update()
        result = HLRBRep_PolyHLRToShape()
        result.Update(algo)
    else:
        algo = HLRBRep_Algo()
        algo.Add(shape)
        algo.Projector(view)
        algo.Update()
        algo.Hide()
        result = HLRBRep_HLRToShape(algo)

    kinds = _SEEN
    if mode == "hidden":                   # chỉ nét khuất khi nhìn từ Z+
        kinds = _HIDDEN
    elif mode == "all":                    # thêm cả nét khuất
        kinds = _SEEN + _HIDDEN
    return _hlr_curves(result, kinds)


_SEEN = ("VCompound", "Rg1LineVCompound", "OutLineVCompound")       # không lấy RgN: đường nối (seam) mặt tròn
_HIDDEN = tuple(k.replace("VCompound", "HCompound") for k in _SEEN)


def project_shapes(shapes: list, hidden: bool = True) -> list[tuple[list, list]]:
    """Chiếu nhiều khối cùng lúc lên XY (nhìn từ Z+), khối này che khối kia. -> [(nét thấy, nét khuất)] theo từng khối."""
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
    algo = HLRBRep_Algo()
    for s in shapes:
        algo.Add(s)
    algo.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1), gp_Dir(1, 0, 0))))
    algo.Update()
    algo.Hide()
    result = HLRBRep_HLRToShape(algo)
    return [(_merge_curves(_hlr_curves(result, _SEEN, s)),
             _merge_curves(_hlr_curves(result, _HIDDEN, s)) if hidden else []) for s in shapes]


def project_quick(shapes: list) -> list[tuple[list, list]]:
    """Như project_shapes nhưng chiếu trên lưới: nhanh gấp vài chục lần, dùng khi phải vẽ lại sau từng thao tác.
    Đoạn vụn được gộp lại thành đường thẳng dài và cung tròn thật (tâm, bán kính lấy từ cạnh của khối)."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape
    algo = HLRBRep_PolyAlgo()
    for s in shapes:
        BRepMesh_IncrementalMesh(s, MESH_TOL, False, 0.3, True)
        algo.Load(s)
    algo.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1), gp_Dir(1, 0, 0))))
    algo.Update()
    result = HLRBRep_PolyHLRToShape()
    result.Update(algo)
    out = []
    for s in shapes:
        rounds = _flat_circles(s)
        out.append(tuple(_rejoin(_hlr_curves(result, kinds, s), rounds) for kinds in (_SEEN, _HIDDEN)))
    return out


def _flat_circles(shape) -> list:
    """(tâm, r) của các cạnh tròn nằm ngang trong khối."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    got = {}
    ex = TopExp_Explorer(shape, TopAbs_EDGE)
    while ex.More():
        c = BRepAdaptor_Curve(_fn(TopoDS, "Edge")(ex.Current()))
        ex.Next()
        if c.GetType() == GeomAbs_Circle and abs(c.Circle().Axis().Direction().Z()) > 0.999999:
            at, r = c.Circle().Location(), c.Circle().Radius()
            got[(round(at.X(), 4), round(at.Y(), 4), round(r, 4))] = (at.X(), at.Y(), r)
    return list(got.values())


def _rejoin(curves: list, rounds: list) -> list:
    """Các đoạn thẳng vụn của hình chiếu lưới -> đường thẳng liền và cung thật."""
    seg = np.array([(*c[1], *c[2]) for c in curves if c[0] == "L"], float).reshape(-1, 4)
    seg = seg[np.hypot(seg[:, 2] - seg[:, 0], seg[:, 3] - seg[:, 1]) > 1e-4]
    out = []
    for cx, cy, r in rounds:
        a, b = seg[:, :2] - (cx, cy), seg[:, 2:] - (cx, cy)
        ra, rb = np.hypot(*a.T) - r, np.hypot(*b.T) - r
        turn = np.arctan2(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0], (a * b).sum(axis=1))
        on = ((np.minimum(ra, rb) > -MESH_TOL - 0.01) & (np.maximum(ra, rb) < 0.002) & (np.abs(turn) < 0.75)
              & (r * (1 - np.cos(turn / 2)) < MESH_TOL + 0.02) & (np.maximum(ra, rb) > -0.002 - 0.5 * MESH_TOL))
        if not on.any():
            continue
        start = np.arctan2(a[on, 1], a[on, 0])
        spans = []
        for s, t in zip(start, turn[on]):
            lo = (s if t > 0 else s + t) % (2 * math.pi)
            spans += [(lo, lo + abs(t)), (lo + 2 * math.pi, lo + 2 * math.pi + abs(t))]
        gap = 0.02 / r + 1e-4
        joined = _touching(spans, gap)
        if any(hi - lo > 2 * math.pi - 2 * gap for lo, hi in joined):
            out.append(("C", (cx, cy), r))
        else:                                 # mỗi cung có 2 bản lệch nhau 1 vòng: lấy bản bắt đầu trong vòng đầu
            out += [("A", (cx, cy), r, lo, hi - lo) for lo, hi in joined
                    if lo < 2 * math.pi - 1e-9 and not (lo < gap and any(
                        abs(h - 2 * math.pi - hi) < gap and k < 2 * math.pi - gap for k, h in joined))]
        seg = seg[~on]
    d = seg[:, 2:] - seg[:, :2]
    flip = (d[:, 0] < -1e-9) | ((np.abs(d[:, 0]) <= 1e-9) & (d[:, 1] < 0))
    d[flip] *= -1
    d /= np.maximum(np.hypot(*d.T), 1e-12)[:, None]
    rows: dict = {}
    for (x0, y0, x1, y1), (ux, uy) in zip(seg, d):
        off = -uy * x0 + ux * y0
        u, v, o, spans = rows.setdefault((round(math.atan2(uy, ux), 3), round(off, 2)), (ux, uy, off, []))
        spans.append(tuple(sorted((u * x0 + v * y0, u * x1 + v * y1))))
    for u, v, o, spans in rows.values():
        out += [("L", (u * a - v * o, v * a + u * o), (u * b - v * o, v * b + u * o))
                for a, b in _touching(spans, 1e-3)]
    return out


def _touching(spans: list, gap: float) -> list:
    """Gộp các khoảng chồng hoặc chạm nhau."""
    out: list = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _hlr_curves(result, kinds, *only) -> list:
    """Nét trong kết quả chiếu của OpenCascade; only: chỉ lấy nét của 1 khối đã đưa vào."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepLib import BRepLib
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    out = []
    for kind in kinds:
        compound = getattr(result, kind)(*only)
        if compound.IsNull():
            continue
        _fn(BRepLib, "BuildCurves3d")(compound)
        ex = TopExp_Explorer(compound, TopAbs_EDGE)
        while ex.More():
            c = BRepAdaptor_Curve(_fn(TopoDS, "Edge")(ex.Current()))
            ex.Next()
            t0, t1 = c.FirstParameter(), c.LastParameter()
            P = lambda t: (c.Value(t).X(), c.Value(t).Y())  # noqa: E731
            if c.GetType() == GeomAbs_Line:
                out.append(("L", P(t0), P(t1)))
            elif c.GetType() == GeomAbs_Circle and abs(c.Circle().Axis().Direction().Z()) > 0.999:
                circ = c.Circle()
                ctr = (circ.Location().X(), circ.Location().Y())
                if abs(t1 - t0) > 2 * math.pi - 1e-6:
                    out.append(("C", ctr, circ.Radius()))
                    continue
                a0, am = (math.atan2(q[1] - ctr[1], q[0] - ctr[0]) for q in (P(t0), P((t0 + t1) / 2)))
                ccw = (am - a0) % (2 * math.pi) < math.pi
                start = a0 if ccw else a0 - (t1 - t0)          # luôn ghi theo chiều ngược kim đồng hồ
                out.append(("A", ctr, circ.Radius(), start % (2 * math.pi), t1 - t0))
            else:                                               # elip, spline: chia thành đoạn thẳng
                d = GCPnts_QuasiUniformDeflection(c, 0.01)
                pts = [(d.Value(i).X(), d.Value(i).Y()) for i in range(1, d.NbPoints() + 1)]
                if len(pts) > 1:
                    out.append(("P", pts))
    return out


def _union(spans: list) -> list:
    """Gộp các khoảng (đầu, cuối) CHỒNG lên nhau; chỉ chạm đầu mút thì giữ nguyên để còn điểm bắt."""
    out: list = []
    for a, b in sorted(spans):
        if out and a < out[-1][1] - 1e-4:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _merge_curves(curves: list) -> list:
    """Bỏ nét trùng / đè lên nhau (cạnh trên và cạnh dưới của 1 thành đứng chiếu xuống cùng chỗ)."""
    lines: dict = {}            # (góc, khoảng lệch) -> (hướng, pháp tuyến, lệch, [khoảng dọc đường])
    circles: dict = {}          # (tâm, bán kính) -> (tâm, r, [khoảng góc] hoặc None nếu trọn vòng)
    polys: dict = {}
    for cur in curves:
        if cur[0] == "L":
            p, q = np.array(cur[1]), np.array(cur[2])
            length = float(np.linalg.norm(q - p))
            if length < 1e-3:
                continue
            d = (q - p) / length
            if d[0] < -1e-9 or (abs(d[0]) <= 1e-9 and d[1] < 0):
                d = -d
            n = np.array((-d[1], d[0]))
            off = float(n @ p)
            item = lines.setdefault((round(math.atan2(d[1], d[0]), 4), round(off, 3)), (d, n, off, []))
            item[3].append(tuple(sorted((float(item[0] @ p), float(item[0] @ q)))))
        elif cur[0] in "CA":
            c, r = cur[1], cur[2]
            if r < 1e-3:
                continue
            key = (round(c[0], 3), round(c[1], 3), round(r, 3))
            spans = circles.setdefault(key, [c, r, []])
            if cur[0] == "C":
                spans[2] = None
            elif spans[2] is not None:
                a0, sweep = cur[3], cur[4]
                spans[2] += [(a0, a0 + sweep), (a0 + 2 * math.pi, a0 + 2 * math.pi + sweep)]
        else:
            pts = [tuple(np.round(v, 3)) for v in cur[1]]
            polys[min(tuple(pts), tuple(pts[::-1]))] = ("P", pts)

    out = []
    for d, n, off, spans in lines.values():
        for a, b in _union(spans):
            out.append(("L", tuple(d * a + n * off), tuple(d * b + n * off)))
    for c, r, spans in circles.values():
        if spans is None:
            out.append(("C", c, r))
            continue
        done = []                     # mỗi cung được thêm 2 lần (lệch 360°) để gộp được cung vắt qua 0°
        for a, b in _union(spans):
            if b - a >= 2 * math.pi - 1e-4:
                done = None
                break
            a0 = a % (2 * math.pi)
            if not any((a0 - x) % (2 * math.pi) + (b - a) <= y + 1e-4 for x, y in done):
                done = [(x, y) for x, y in done if not (x - a0) % (2 * math.pi) + y <= b - a + 1e-4]
                done.append((a0, b - a))
        if done is None:
            out.append(("C", c, r))
        else:
            out += [("A", c, r, a, sweep) for a, sweep in done]
    return out + list(polys.values())


def block_curves(shape, verts, tris, mode: str = "all", fast: bool = False) -> list:
    """Nét trong block (hình chiếu XY). mode: 'all' = mọi nét kể cả khuất, 'front' = chỉ nét thấy khi nhìn từ
    mặt trước (Z+), 'back' = chỉ nét thấy từ mặt sau (vẫn theo hướng nhìn từ trên, không lật, để khớp vị trí).

    Mỗi nét: ('L', p, q) | ('C', tâm, r) | ('A', tâm, r, góc đầu, góc quét – radian, ngược kim đồng hồ) |
    ('P', [điểm…]). OpenCascade chiếu lỗi thì lấy tạm các cạnh gấp của lưới (ít nét hơn)."""
    try:
        got = _merge_curves(_project(shape, mode, fast))
        if got:
            return got
    except Exception:
        LOG.exception("Không chiếu được nét bằng OpenCascade, lấy cạnh của lưới.")
    return [("L", p, q) for p, q in block_edges(verts, tris, mode)]


def curve_segments(curves: list) -> list[tuple]:
    """Đổi các nét của block_curves thành đoạn thẳng (đầu, cuối) để vẽ xem trước."""
    out = []
    for cur in curves:
        if cur[0] == "L":
            out.append((cur[1], cur[2]))
            continue
        if cur[0] == "P":
            pts = cur[1]
        else:
            c, r = cur[1], cur[2]
            a0, sweep = (0.0, 2 * math.pi) if cur[0] == "C" else (cur[3], cur[4])
            n = max(2, int(sweep / math.radians(6)) + 1)
            pts = [(c[0] + r * math.cos(a), c[1] + r * math.sin(a)) for a in a0 + sweep * np.arange(n + 1) / n]
        out += list(zip(pts, pts[1:]))
    return out


def _arc_ring(coords, circles: list):
    """Vòng viền (đa giác chia từ lưới) -> nét thật: ('C', tâm, r) nếu trọn 1 đường tròn, không thì ('R', [(x, y,
    bulge)]) – đa tuyến kín có cung. circles: các (tâm, r) lấy từ nét chiếu của khối."""
    pts = np.array(coords, float)[:-1, :2]
    n = len(pts)

    def fit(p, q):
        """Đường tròn mà đoạn p-q là 1 dây cung chia lưới của nó; không có -> None."""
        best, err = None, math.inf
        for k, (c, r) in enumerate(circles):
            u, v = p - c, q - c
            off = [float(np.linalg.norm(w)) - r for w in (u, v)]     # điểm trên dây cung nằm hơi trong đường tròn
            turn = abs(math.atan2(u[0] * v[1] - u[1] * v[0], u @ v))
            if (min(off) >= -MESH_TOL - 0.01 and max(off) <= 0.01 and turn <= 0.75
                    and r * (1 - math.cos(turn / 2)) <= MESH_TOL + 0.02 and max(map(abs, off)) < err):
                best, err = k, max(map(abs, off))
        return best

    ids = [fit(pts[i], pts[(i + 1) % n]) for i in range(n)]          # đường tròn của từng cạnh
    start = next((i for i in range(n) if ids[i] != ids[i - 1]), None)
    if start is None:
        if ids[0] is not None:
            return ("C", *circles[ids[0]])
        start = 0

    def onto(p, k):
        c, r = circles[k]
        return c + (p - c) * (r / np.linalg.norm(p - c))

    out, i = [], 0
    while i < n:
        a = (start + i) % n
        k = ids[a]
        if k is None:
            prev = ids[a - 1]
            p = pts[a] if prev is None else onto(pts[a], prev)         # đầu đoạn thẳng = cuối cung trước
            out.append((float(p[0]), float(p[1]), 0.0))
            i += 1
            continue
        c, sweep = circles[k][0], 0.0
        while i < n and ids[(start + i) % n] == k:
            u, v = pts[(start + i) % n] - c, pts[(start + i + 1) % n] - c
            sweep += math.atan2(u[0] * v[1] - u[1] * v[0], u @ v)
            i += 1
        p = onto(pts[a], k)
        out.append((float(p[0]), float(p[1]), math.tan(sweep / 4)))
    return ("R", out)


def _ring_line(ring):
    """Đường gấp khúc bám sát vòng viền (cung chia mịn) để so nét trùng."""
    if ring[0] == "C":
        return shapely.LinearRing(_curve_points(ring))
    out, verts = [], ring[1]
    for (x, y, bulge), (x2, y2, _) in zip(verts, verts[1:] + verts[:1]):
        p, q = np.array((x, y)), np.array((x2, y2))
        out.append(p)
        if abs(bulge) > 1e-9:
            d = q - p
            c = (p + q) / 2 + np.array((-d[1], d[0])) * (1 - bulge * bulge) / (4 * bulge)
            a0, sweep = math.atan2(p[1] - c[1], p[0] - c[0]), 4 * math.atan(bulge)
            r = np.linalg.norm(p - c)
            out += [c + r * np.array((math.cos(a), math.sin(a)))
                    for a in a0 + sweep * np.arange(1, 90) / 90]
    return shapely.LinearRing(out)


def _curve_points(cur) -> np.ndarray:
    """Các điểm nằm đúng trên 1 nét của block_curves."""
    if cur[0] in "CA":
        a0, sweep = (0.0, 2 * math.pi) if cur[0] == "C" else (cur[3], cur[4])
        a = a0 + sweep * np.linspace(0, 1, max(9, int(sweep / math.radians(2)) + 1))
        return np.asarray(cur[1]) + cur[2] * np.column_stack((np.cos(a), np.sin(a)))
    pts = np.array(cur[1:] if cur[0] == "L" else cur[1], float)
    t = np.linspace(0, 1, 9)[:, None]
    return np.vstack([p + (q - p) * t for p, q in zip(pts, pts[1:])])


def _add_outline(blk, ring, layer: str):
    """Ghi vòng viền của _arc_ring vào block."""
    if ring[0] == "C":
        return blk.add_circle(tuple(round(float(v), 4) for v in ring[1]), round(float(ring[2]), 4),
                              dxfattribs={"layer": layer})
    return blk.add_lwpolyline([(round(x, 4), round(y, 4), round(b, 6)) for x, y, b in ring[1]], format="xyb",
                              close=True, dxfattribs={"layer": layer})


def _add_curve(blk, cur, layer: str = EDGE_LAYER):
    attr = {"layer": layer}
    R = lambda p: tuple(round(float(v), 4) for v in p)  # noqa: E731
    if cur[0] == "L":
        blk.add_line(R(cur[1]), R(cur[2]), dxfattribs=attr)
    elif cur[0] == "C":
        blk.add_circle(R(cur[1]), float(cur[2]), dxfattribs=attr)
    elif cur[0] == "A":
        blk.add_arc(R(cur[1]), float(cur[2]), math.degrees(cur[3]), math.degrees(cur[3] + cur[4]), dxfattribs=attr)
    else:
        blk.add_lwpolyline([R(p) for p in cur[1]], dxfattribs=attr)


def make_block_dxf(step_paths: list[str], out_path: str, orient: str | list[str] = "Z+",
                   edges: str | list[str] = "all") -> list[str]:
    """Ghi DXF chứa 1 block cho mỗi file STEP (xếp thành hàng). Trả về tên các block.
    orient: 1 mã hướng chung, hoặc danh sách mã theo từng file.
    edges: 'all' / 'front' / 'back' (xem block_curves), chung hoặc theo từng file."""
    orients = [orient] * len(step_paths) if isinstance(orient, str) else list(orient)
    modes = [edges] * len(step_paths) if isinstance(edges, str) else list(edges)
    names = unique_names([safe_name(os.path.splitext(os.path.basename(p))[0]).replace(";", " ")
                          .replace("=", "-").replace(",", " ").replace("`", "'") or "linhkien"
                          for p in step_paths])
    parts = [load_step_part(p, o) for p, o in zip(step_paths, orients)]
    doc = ezdxf.new("R2018", units=4)
    doc.appids.new(APPID)
    doc.layers.new(EDGE_LAYER, dxfattribs={"color": 8})
    doc.layers.new("THR", dxfattribs={"color": THR_COLOR})
    x = 0.0
    for path, name, part, code, mode in zip(step_paths, names, parts, orients, modes):
        layer = f"PHOI {round(part.height, 2):g}"
        if layer not in doc.layers:
            doc.layers.new(layer, dxfattribs={"color": 7})
        blk = doc.blocks.new(name)
        polys = sorted(getattr(part.outline, "geoms", [part.outline]), key=lambda g: -g.area)
        curves = block_curves(part.shape, part.verts, part.tris, mode)
        circles = list({(round(float(c[1][0]), 3), round(float(c[1][1]), 3), round(float(c[2]), 3)):
                        (np.array(c[1], float), float(c[2])) for c in curves if c[0] in "CA"}.values())
        drawn = []
        for k, poly in enumerate(polys):
            ring = _arc_ring(poly.exterior.coords, circles)
            line = _add_outline(blk, ring, layer if k == 0 else EDGE_LAYER)
            drawn.append(_ring_line(ring))
            if k == 0:
                line.set_xdata(APPID, [(1000, "STEP"), (1000, os.path.abspath(path)), (1000, code)])
                for hole in poly.interiors:
                    ring = _arc_ring(hole.coords, circles)
                    _add_outline(blk, ring, "THR")
                    drawn.append(_ring_line(ring))
        outlines = shapely.MultiLineString(drawn)
        shapely.prepare(outlines)
        for cur in curves:                         # nét đè đúng lên viền / lỗ thì không ghi lần nữa
            tol = MESH_TOL + 0.01 if cur[0] == "P" else 0.02
            if not shapely.dwithin(outlines, shapely.points(_curve_points(cur)), tol).all():
                _add_curve(blk, cur)
        doc.modelspace().add_blockref(name, (x, 0))
        x += float(part.verts[:, 0].max()) + 20
    doc.saveas(out_path)
    return names


def step_link(doc, insert) -> tuple[str, str] | None:
    """(đường dẫn STEP, mã hướng) nếu block được tạo từ file 3D."""
    block = doc.blocks.get(insert.dxf.name)
    for e in block or ():
        if e.has_xdata(APPID):
            data = [v for c, v in e.get_xdata(APPID) if c == 1000]
            if len(data) >= 3 and data[0] == "STEP":
                return data[1], data[2]
    return None


def find_step_file(stored: str, dxf_path: str) -> str | None:
    """File STEP theo đường dẫn đã lưu; không còn thì tìm file cùng tên cạnh bản vẽ."""
    fn = stored.replace("\\", "/").rsplit("/", 1)[-1]
    for p in (stored, os.path.join(os.path.dirname(os.path.abspath(dxf_path)), fn)):
        if os.path.isfile(p):
            return p
    return None


def _placement(insert):
    """(gốc o, góc xoay, có lật không, có phóng to/thu nhỏ không) của block chèn."""
    m = insert.matrix44()
    o, px, py = (np.array(tuple(m.transform(p)))[:2] for p in ((0, 0, 0), (1, 0, 0), (0, 1, 0)))
    ex, ey = px - o, py - o
    mirrored = ex[0] * ey[1] - ex[1] * ey[0] < 0
    scaled = abs(np.linalg.norm(ex) - 1) > 1e-6 or abs(np.linalg.norm(ey) - 1) > 1e-6
    return o, math.atan2(ex[1], ex[0]), bool(mirrored), bool(scaled)


def placement_key(insert) -> tuple:
    """Khoá (lật, góc xoay) – hai block chèn cùng khoá thì khối 3D giống hệt nhau (chỉ khác chỗ đặt)."""
    _, angle, mirrored, _ = _placement(insert)
    return mirrored, round(angle, 6)


def place_step_part(part: StepPart, insert):
    """Đặt linh kiện theo vị trí/góc xoay/lật của block chèn (giữ kích thước thật).

    Trả về (shape, verts, tris, outline) trong toạ độ bản vẽ và cờ block có bị phóng to/thu nhỏ.
    """
    from shapely import affinity
    gp = _occ()["gp"]
    o, angle, mirrored, scaled = _placement(insert)
    c, s = math.cos(angle), math.sin(angle)
    A = np.array([[c, -s], [s, c]]) @ np.diag([1.0, -1.0 if mirrored else 1.0])

    shape = part.shape
    if mirrored:
        t = gp.gp_Trsf()
        t.SetMirror(gp.gp_Ax2(gp.gp_Pnt(0, 0, 0), gp.gp_Dir(0, 1, 0)))
        shape = _move(shape, t)
    t = gp.gp_Trsf()
    t.SetRotation(gp.gp_Ax1(gp.gp_Pnt(0, 0, 0), gp.gp_Dir(0, 0, 1)), angle)
    shape = _move(shape, t, False)
    t = gp.gp_Trsf()
    t.SetTranslation(gp.gp_Vec(float(o[0]), float(o[1]), 0.0))
    shape = _move(shape, t, False)

    verts = part.verts.copy()
    verts[:, :2] = verts[:, :2] @ A.T + o
    tris = part.tris[:, ::-1] if mirrored else part.tris
    outline = affinity.affine_transform(part.outline, [A[0, 0], A[0, 1], A[1, 0], A[1, 1], o[0], o[1]])
    return shape, verts, tris, outline, scaled
