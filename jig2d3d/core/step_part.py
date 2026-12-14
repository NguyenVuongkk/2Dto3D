"""Linh kiện 3D (file STEP) <-> block 2D.

make_block_dxf: mỗi file STEP thành 1 block trong DXF (hình chiếu từ trên xuống) để người dùng chép vào bản vẽ
lắp ghép. Block mang đường dẫn file STEP trong XDATA, nên khi dựng lắp ghép phần mềm lấy ĐÚNG khối 3D gốc
(kể cả mặt cong), còn hình 2D chỉ quyết định vị trí XY và góc xoay.

Toạ độ trong block: góc trái-dưới của hình chiếu tại (0, 0), đáy linh kiện tại z = 0.

Hướng đặt linh kiện: người dùng chọn hướng X và Y trên file 3D, Z = X × Y. Lưu thành chuỗi
'XY:x1,x2,x3,y1,y2,y3' (orientation_code); các mã cũ 'Z+', 'Y-'… (UP_AXES) vẫn đọc được.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass

import ezdxf
import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

from .batch import safe_name, unique_names
from .step import _fn, _occ

APPID = "JIG2D3D"
EDGE_LAYER = "STEP_NET"            # nét cạnh bên trong, chỉ để nhìn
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


def _move(shape, trsf):
    return _occ()["BRepBuilderAPI"].BRepBuilderAPI_Transform(shape, trsf, True).Shape()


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


def _mesh(shape, with_planar: bool = False):
    """Lưới tam giác của khối, đỉnh trùng được gộp lại. with_planar=True -> thêm mảng bool mặt phẳng theo OCC."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    BRepMesh_IncrementalMesh(shape, MESH_TOL, False, 0.3, True)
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
    u = unary_union([Polygon(t) for t in up]).buffer(0.002).buffer(-0.002)
    return u.simplify(0.005)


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


def load_step_part(path: str, orient: str = "Z+") -> StepPart:
    """Đọc file STEP, xoay theo hướng đã chọn, chia lưới 1 lần và dời góc bao về gốc toạ độ."""
    gp = _occ()["gp"]
    shape = orient_shape(read_step_shape(path), orient)
    verts, tris = _mesh(shape)
    low = verts.min(axis=0)
    t = gp.gp_Trsf()
    t.SetTranslation(gp.gp_Vec(*(float(-v) for v in low)))
    shape = _move(shape, t)
    verts = verts - low
    return StepPart(shape, verts, tris, _silhouette(verts, tris))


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
    import shapely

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


def make_block_dxf(step_paths: list[str], out_path: str, orient: str | list[str] = "Z+",
                   edges: str | list[str] = "all") -> list[str]:
    """Ghi DXF chứa 1 block cho mỗi file STEP (xếp thành hàng). Trả về tên các block.
    orient: 1 mã hướng chung, hoặc danh sách mã theo từng file.
    edges: 'all' / 'front' / 'back' (xem block_edges), chung hoặc theo từng file."""
    orients = [orient] * len(step_paths) if isinstance(orient, str) else list(orient)
    modes = [edges] * len(step_paths) if isinstance(edges, str) else list(edges)
    names = unique_names([safe_name(os.path.splitext(os.path.basename(p))[0]).replace(";", " ")
                          .replace("=", "-").replace(",", " ").replace("`", "'") or "linhkien"
                          for p in step_paths])
    parts = [load_step_part(p, o) for p, o in zip(step_paths, orients)]
    doc = ezdxf.new("R2018", units=4)
    doc.appids.new(APPID)
    doc.layers.new(EDGE_LAYER, dxfattribs={"color": 8})
    x = 0.0
    for path, name, part, code, mode in zip(step_paths, names, parts, orients, modes):
        layer = f"PHOI {round(part.height, 2):g}"
        if layer not in doc.layers:
            doc.layers.new(layer, dxfattribs={"color": 7})
        blk = doc.blocks.new(name)
        polys = sorted(getattr(part.outline, "geoms", [part.outline]), key=lambda g: -g.area)
        for k, poly in enumerate(polys):
            line = blk.add_lwpolyline(list(poly.exterior.coords)[:-1], close=True,
                                      dxfattribs={"layer": layer if k == 0 else EDGE_LAYER})
            if k == 0:
                line.set_xdata(APPID, [(1000, "STEP"), (1000, os.path.abspath(path)), (1000, code)])
                for hole in poly.interiors:
                    blk.add_lwpolyline(list(hole.coords)[:-1], close=True, dxfattribs={"layer": "THR"})
        for p, q in block_edges(part.verts, part.tris, mode):
            blk.add_line(p, q, dxfattribs={"layer": EDGE_LAYER})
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


def place_step_part(part: StepPart, insert):
    """Đặt linh kiện theo vị trí/góc xoay/lật của block chèn (giữ kích thước thật).

    Trả về (shape, verts, tris, outline) trong toạ độ bản vẽ và cờ block có bị phóng to/thu nhỏ.
    """
    from shapely import affinity
    gp = _occ()["gp"]
    m = insert.matrix44()
    o, px, py = (np.array(tuple(m.transform(p)))[:2] for p in ((0, 0, 0), (1, 0, 0), (0, 1, 0)))
    ex, ey = px - o, py - o
    mirrored = ex[0] * ey[1] - ex[1] * ey[0] < 0
    scaled = abs(np.linalg.norm(ex) - 1) > 1e-6 or abs(np.linalg.norm(ey) - 1) > 1e-6
    angle = math.atan2(ex[1], ex[0])
    c, s = math.cos(angle), math.sin(angle)
    A = np.array([[c, -s], [s, c]]) @ np.diag([1.0, -1.0 if mirrored else 1.0])

    shape = part.shape
    if mirrored:
        t = gp.gp_Trsf()
        t.SetMirror(gp.gp_Ax2(gp.gp_Pnt(0, 0, 0), gp.gp_Dir(0, 1, 0)))
        shape = _move(shape, t)
    t = gp.gp_Trsf()
    t.SetRotation(gp.gp_Ax1(gp.gp_Pnt(0, 0, 0), gp.gp_Dir(0, 0, 1)), angle)
    shape = _move(shape, t)
    t = gp.gp_Trsf()
    t.SetTranslation(gp.gp_Vec(float(o[0]), float(o[1]), 0.0))
    shape = _move(shape, t)

    verts = part.verts.copy()
    verts[:, :2] = verts[:, :2] @ A.T + o
    tris = part.tris[:, ::-1] if mirrored else part.tris
    outline = affinity.affine_transform(part.outline, [A[0, 0], A[0, 1], A[1, 0], A[1, 1], o[0], o[1]])
    return shape, verts, tris, outline, scaled
