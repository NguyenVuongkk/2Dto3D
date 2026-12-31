"""Ghi STEP dạng khối B-rep toàn mặt phẳng từ lưới tam giác.

Dùng khi có dao vát V: bề mặt nón được chia thành mặt phẳng nhỏ. Các tam giác đồng phẳng,
liền nhau được gộp thành 1 mặt (đáy hốc, mặt phôi, mặt vát phẳng...) cho file gọn.
"""
from __future__ import annotations

import datetime as _dt
import math
import logging
import re
from collections import defaultdict

import numpy as np
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from .step_surfaces import Body, build_body, closed, cut_fins, open_facets, split_joints


log = logging.getLogger("jig2d3d")


def _plane_groups(verts, tris):
    """Nhóm các tam giác cùng nằm trên 1 mặt phẳng (cùng pháp tuyến)."""
    p = verts[tris]
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    ln = np.linalg.norm(n, axis=1)
    keep = ln > 1e-12
    n[keep] /= ln[keep, None]
    d = np.einsum("ij,ij->i", n, p[:, 0])
    key = np.round(np.column_stack([n * 1e4, d * 1e3])).astype(np.int64)
    idx = np.nonzero(keep)[0]
    if not len(idx):
        return [], n
    _, inv = np.unique(key[idx], axis=0, return_inverse=True)
    inv = inv.ravel()
    order = np.argsort(inv, kind="stable")
    cuts = np.nonzero(np.diff(inv[order]))[0] + 1
    return np.split(idx[order], cuts), n


def _boundary_loops(tri_list):
    """Các vòng biên của một cụm tam giác (giữ chiều: vòng ngoài ngược kim đồng hồ, lỗ cùng chiều).
    Biên tự chạm tại 1 đỉnh hoặc có tam giác chồng nhau -> None (để shapely xử lý)."""
    half = set()
    for a, b, c in tri_list:
        half.add((a, b))
        half.add((b, c))
        half.add((c, a))
    if len(half) != 3 * len(tri_list):
        return None
    nxt = {}
    for a, b in half:
        if (b, a) not in half:
            if a in nxt:
                return None
            nxt[a] = b
    loops = []
    while nxt:
        start, v = nxt.popitem()
        loop = [start]
        while v != start:
            loop.append(v)
            v = nxt.pop(v, None)
            if v is None:
                return None
        loops.append(loop)
    return loops


def _group_faces(verts, loops, nrm):
    """Xếp vòng biên trên cùng mặt phẳng thành các mặt [vòng ngoài, lỗ...]."""
    if len(loops) == 1:
        return [loops]
    u = np.cross(nrm, [0, 0, 1] if abs(nrm[2]) < 0.9 else [1, 0, 0])
    u /= np.linalg.norm(u)
    v = np.cross(nrm, u)
    flat = [np.column_stack([verts[l] @ u, verts[l] @ v]) for l in loops]
    areas = [float((q[:, 0] * np.roll(q[:, 1], -1) - np.roll(q[:, 0], -1) * q[:, 1]).sum()) / 2 for q in flat]
    outers = sorted((i for i, a in enumerate(areas) if a > 0), key=lambda i: areas[i])
    if not outers:
        return None
    faces = {i: [loops[i]] for i in outers}
    polys = {i: Polygon(flat[i]) for i in outers} if len(outers) > 1 else {}
    for j, a in enumerate(areas):
        if a > 0:
            continue
        if len(outers) == 1:
            faces[outers[0]].append(loops[j])
            continue
        hole = Polygon(flat[j]).representative_point()
        home = next((i for i in outers if areas[i] > -a and polys[i].contains(hole)), None)
        if home is None:
            return None
        faces[home].append(loops[j])
    return list(faces.values())


def _union_faces(verts, tris, idx, nrm):
    """Gộp bằng shapely (chậm) cho các cụm có biên tự chạm."""
    u = np.cross(nrm, [0, 0, 1] if abs(nrm[2]) < 0.9 else [1, 0, 0])
    u /= np.linalg.norm(u)
    v = np.cross(nrm, u)
    lookup = {}
    polys = []
    for i in idx:
        ring = []
        for vi in tris[i]:
            q = (round(float(verts[vi] @ u), 7), round(float(verts[vi] @ v), 7))
            lookup[q] = int(vi)
            ring.append(q)
        polys.append(Polygon(ring))
    merged = unary_union(polys)
    geoms = [merged] if merged.geom_type == "Polygon" else list(getattr(merged, "geoms", []))
    faces = []
    for g in geoms:
        if g.geom_type != "Polygon" or g.is_empty:
            continue
        g = orient(g, 1.0)     # ngoài ngược chiều kim đồng hồ (nhìn từ pháp tuyến), lỗ cùng chiều
        loops = []
        for ring in [g.exterior] + list(g.interiors):
            ids = []
            for c in list(ring.coords)[:-1]:
                k = (round(c[0], 7), round(c[1], 7))
                if k not in lookup:
                    return None
                ids.append(lookup[k])
            loops.append(ids)
        faces.append(loops)
    return faces


def _faces(verts, tris):
    """Trả về list mặt; mỗi mặt = [vòng ngoài, vòng lỗ...], mỗi vòng = list chỉ số đỉnh."""
    groups, normals = _plane_groups(verts, tris)
    tl = tris.tolist()
    faces = []
    for idx in groups:
        if len(idx) == 1:
            faces.append([list(tl[idx[0]])])
            continue
        nrm = normals[idx[0]]
        loops = _boundary_loops([tl[i] for i in idx])
        group = _group_faces(verts, loops, nrm) if loops else None
        if group is None:
            group = _union_faces(verts, tris, idx, nrm)
        if group:
            faces.extend(group)
        else:   # không gộp được toàn bộ mặt phẳng -> giữ nguyên các tam giác, tránh trùng mặt
            faces.extend([list(tl[i])] for i in idx)
    return faces


def _stitch(verts, faces):
    """Vá mối nối chữ T: gộp mặt phẳng có thể để một bên còn 1 cạnh dài, bên kia là nhiều đoạn thẳng hàng –
    vỏ bị hở. Chèn các đỉnh nằm trên cạnh dài vào vòng của nó."""
    half = {(a, b) for f in faces for lp in f for a, b in zip(lp, lp[1:] + lp[:1])}
    open_ = {(a, b) for a, b in half if (b, a) not in half}
    if not open_:
        return faces
    ends = np.array(sorted({v for e in open_ for v in e}))
    split = {}
    for a, b in open_:
        d = verts[b] - verts[a]
        n = float(d @ d)
        if n == 0:
            continue
        rel = verts[ends] - verts[a]
        t = rel @ d / n
        on = (t > 1e-9) & (t < 1 - 1e-9) & (np.linalg.norm(rel - t[:, None] * d, axis=1) < 1e-3)
        on &= (ends != a) & (ends != b)
        if on.any():
            split[(a, b)] = ends[on][np.argsort(t[on])].tolist()
    if not split:
        return faces
    return [[[v for a, b in zip(lp, lp[1:] + lp[:1]) for v in (a, *split.get((a, b), ()))] for lp in f]
            for f in faces]


def _drop_dust(verts, faces):
    """Bỏ các mảnh rời thể tích ~0 (vụn do giao khối): để lại thì phần mềm CAD không coi là khối đặc."""
    bodies = _bodies(faces)
    if len(bodies) < 2:
        return faces
    keep = [g for g in bodies if abs(_signed_volume(verts, [faces[k] for k in g])) > 1e-3]
    if len(keep) == len(bodies) or not keep:
        return faces
    return [faces[k] for g in keep for k in g]


def _clean_faces(verts, tris):
    """Mặt phẳng của lưới, đã vá mối nối chữ T và bỏ mảnh vụn."""
    faces = [[[int(i) for i in loop] for loop in fc] for fc in _faces(verts, tris)]
    return _drop_dust(verts, _stitch(verts, faces))


def _loop_normal(verts, loop):
    """Pháp tuyến (Newell) của vòng đa giác."""
    p = verts[loop]
    q = np.roll(p, -1, axis=0)
    n = np.array([((p[:, 1] - q[:, 1]) * (p[:, 2] + q[:, 2])).sum(),
                  ((p[:, 2] - q[:, 2]) * (p[:, 0] + q[:, 0])).sum(),
                  ((p[:, 0] - q[:, 0]) * (p[:, 1] + q[:, 1])).sum()])
    ln = np.linalg.norm(n)
    return n / ln if ln > 1e-12 else None


def _bodies(faces):
    """Chia các mặt thành từng khối rời nhau (mặt chung cạnh thì cùng khối)."""
    root = list(range(len(faces)))

    def find(i):
        while root[i] != i:
            root[i] = root[root[i]]
            i = root[i]
        return i

    seen = {}
    for k, f in enumerate(faces):
        for loop in f:
            for a, b in zip(loop, loop[1:] + loop[:1]):
                j = seen.setdefault((a, b) if a < b else (b, a), k)
                root[find(k)] = find(j)
    groups = defaultdict(list)
    for k in range(len(faces)):
        groups[find(k)].append(k)
    return list(groups.values())


def _signed_volume(verts, faces):
    """Thể tích có dấu (âm = vỏ quay vào trong, tức là lỗ rỗng nằm kín trong khối)."""
    tri = [(loop[0], a, b) for f in faces for loop in f for a, b in zip(loop[1:], loop[2:])]
    p = verts[np.array(tri)]
    return float(np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum()) / 6.0


def _closed(faces) -> bool:
    """Vỏ kín: mỗi cạnh được đi đúng 1 lần mỗi chiều."""
    half = defaultdict(int)
    for f in faces:
        for loop in f:
            for a, b in zip(loop, loop[1:] + loop[:1]):
                half[(a, b)] += 1
    return all(n == 1 and half.get((b, a)) == 1 for (a, b), n in half.items())


def _direct_shape(verts: np.ndarray, faces):
    """Dựng thẳng khối OpenCascade từ danh sách mặt, mỗi khối rời là 1 solid. Vỏ không kín (mỗi cạnh phải đi
    đúng 1 lần mỗi chiều), có lỗ rỗng kín bên trong hoặc dựng lỗi thì trả None."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
    from OCP.TopoDS import TopoDS_Compound, TopoDS_Shell, TopoDS_Solid, TopoDS_Vertex, TopoDS_Wire

    planes, off = [], defaultdict(float)      # off: đỉnh lệch khỏi mặt phẳng bao nhiêu (lưới float32)
    for f in faces:
        nrm = _loop_normal(verts, f[0])
        if nrm is None:
            return None
        planes.append(nrm)
        for loop in f:
            for i, d in zip(loop, np.abs((verts[loop] - verts[f[0][0]]) @ nrm)):
                off[i] = max(off[i], float(d))
    if not _closed(faces):
        return None
    bodies = _bodies(faces)
    if len(bodies) > 1 and any(_signed_volume(verts, [faces[k] for k in g]) <= 0 for g in bodies):
        return None

    bb = BRep_Builder()
    pts, vs, edges = {}, {}, {}

    def vertex(i):
        if i not in vs:
            pts[i] = gp_Pnt(float(verts[i][0]), float(verts[i][1]), float(verts[i][2]))
            vs[i] = TopoDS_Vertex()
            bb.MakeVertex(vs[i], pts[i], max(1e-7, off[i] * 1.1))
        return vs[i]

    def edge(a, b):
        key = (a, b) if a < b else (b, a)
        e = edges.get(key)
        if e is None:
            mk = BRepBuilderAPI_MakeEdge(vertex(key[0]), vertex(key[1]))
            if not mk.IsDone():
                raise RuntimeError("cạnh suy biến")
            e = edges[key] = mk.Edge()
            bb.UpdateEdge(e, max(1e-7, off[a] * 1.1, off[b] * 1.1))
        return e if a == key[0] else e.Reversed()

    def wire(loop):
        w = TopoDS_Wire()
        bb.MakeWire(w)
        for a, b in zip(loop, loop[1:] + loop[:1]):
            bb.Add(w, edge(a, b))
        w.Closed(True)
        return w

    def face(f, nrm):
        outer = wire(f[0])
        pln = gp_Pln(pts[f[0][0]], gp_Dir(float(nrm[0]), float(nrm[1]), float(nrm[2])))
        mk = BRepBuilderAPI_MakeFace(pln, outer, True)
        for loop in f[1:]:
            mk.Add(wire(loop))
        return mk.Face()

    solids = []
    try:
        for g in bodies:
            shell = TopoDS_Shell()
            bb.MakeShell(shell)
            for k in g:
                bb.Add(shell, face(faces[k], planes[k]))
            shell.Closed(True)
            solid = TopoDS_Solid()
            bb.MakeSolid(solid)
            bb.Add(solid, shell)
            solids.append(solid)
    except Exception:
        return None
    if len(solids) == 1:
        return solids[0]
    comp = TopoDS_Compound()
    bb.MakeCompound(comp)
    for solid in solids:
        bb.Add(comp, solid)
    return comp


def mesh_shape(verts: np.ndarray, tris: np.ndarray):
    """Khối OpenCascade toàn mặt phẳng từ lưới – đường dự phòng của STEP lắp ráp. Dựng thẳng trong bộ nhớ; lưới không kín
    thì đi đường chậm (ghi STEP tạm rồi đọc lại để OpenCascade tự sửa)."""
    import os
    import tempfile

    faces = _faces(verts, tris)
    shape = _direct_shape(verts, [[[int(i) for i in loop] for loop in f] for f in faces])
    if shape is not None:
        return shape
    from OCP.STEPControl import STEPControl_Reader
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "part.step")
        save_step_mesh(path, verts, tris)
        r = STEPControl_Reader()
        r.ReadFile(path)
        r.TransferRoots()
        return r.OneShape()


def round_shape(verts: np.ndarray, tris: np.ndarray, centers):
    """Như `mesh_shape` nhưng thành lỗ, góc bo, vát theo cung là mặt trụ / côn thật; khối không hợp lệ hoặc lệch thể tích
    so với lưới thì trả về khối toàn mặt phẳng."""
    import os
    import tempfile

    from OCP.STEPControl import STEPControl_Reader

    from .solid import mesh_volume
    from .step import _valid, shape_volume
    try:
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "part.step")
            if save_step_assembly(path, [(verts, tris, "JIG", None, centers)], [(0, (0.0, 0.0, 0.0))], "JIG"):
                r = STEPControl_Reader()
                r.ReadFile(path)
                r.TransferRoots()
                shape, vol = r.OneShape(), mesh_volume(verts, tris)
                # lưới chia cung thành dây cung nên thể tích vốn lệch chút ít
                if _valid(shape) and abs(shape_volume(shape) - vol) < 0.02 * vol:
                    return shape
    except Exception:
        log.warning("Không dựng được mặt cong cho khối lưới, dùng mặt phẳng.", exc_info=True)
    return mesh_shape(verts, tris)


def _text(s: str) -> str:
    """Chuỗi trong file STEP: ký tự ngoài ASCII (tiếng Việt, tiếng Trung) mã hoá \\X2\\....\\X0\\."""
    out, wide = [], []

    def flush():
        if wide:
            out.append("\\X2\\" + "".join(wide).encode("utf-16-be").hex().upper() + "\\X0\\")
            wide.clear()

    for c in s:
        if " " <= c <= "~":
            flush()
            out.append("''" if c == "'" else "\\\\" if c == "\\" else c)
        else:
            wide.append(c)
    flush()
    return "".join(out)


class _StepFile:
    """Gom các thực thể của 1 file STEP AP214 rồi ghi ra."""

    def __init__(self):
        self.lines: list[str] = []
        self.n = 0
        self.app = self.ent("APPLICATION_CONTEXT('automotive design')")
        self.ent(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{self.app})")
        ulen = self.ent("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
        uang = self.ent("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
        usol = self.ent("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
        unc = self.ent(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-05),#{ulen},'distance_accuracy_value','')")
        self.gctx = self.ent(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc}))"
                             f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{ulen},#{uang},#{usol}))REPRESENTATION_CONTEXT('',''))")
        self.pctx = self.ent(f"PRODUCT_CONTEXT('',#{self.app},'mechanical')")
        self.pdc = self.ent(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{self.app},'design')")

    def ent(self, txt: str) -> int:
        self.n += 1
        self.lines.append(f"#{self.n}={txt};")
        return self.n

    def product(self, name: str):
        """(PRODUCT, PRODUCT_DEFINITION, PRODUCT_DEFINITION_SHAPE) của 1 chi tiết hoặc bộ lắp."""
        t = _text(name)
        prod = self.ent(f"PRODUCT('{t}','{t}','',(#{self.pctx}))")
        pdf = self.ent(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
        pd = self.ent(f"PRODUCT_DEFINITION('design','',#{pdf},#{self.pdc})")
        return prod, pd, self.ent(f"PRODUCT_DEFINITION_SHAPE('','',#{pd})")

    def brep(self, body: Body, name: str) -> int:
        """1 khối đặc từ `Body` (mặt phẳng, trụ, côn; cạnh thẳng hoặc cung tròn nằm ngang)."""
        ent = self.ent
        pts = body.points
        used_edges = sorted({e for f in body.faces for lp in f.loops for e, _ in lp})
        used = sorted({v for e in used_edges for v in body.edges[e][:2]} | {f.origin for f in body.faces
                                                                            if f.origin >= 0})
        pid, vid = {}, {}
        for i in used:
            x, y, z = pts[i]
            pid[i] = ent(f"CARTESIAN_POINT('',({x:.6f},{y:.6f},{z:.6f}))")
            vid[i] = ent(f"VERTEX_POINT('',#{pid[i]})")

        def direction(x, y, z):
            return ent(f"DIRECTION('',({x:.9f},{y:.9f},{z:.9f}))")

        def placement(x, y, z, axis, ref):
            p = ent(f"CARTESIAN_POINT('',({x:.6f},{y:.6f},{z:.6f}))")
            return ent(f"AXIS2_PLACEMENT_3D('',#{p},#{direction(*axis)},#{direction(*ref)})")

        edge_ids = {}
        for e in used_edges:
            a, b, arc = body.edges[e]
            if e in body.curves:
                ctrl = body.curves[e]
                ids = [pid[a], *(ent(f"CARTESIAN_POINT('',({x:.6f},{y:.6f},{z:.6f}))") for x, y, z in ctrl[1:-1]), pid[b]]
                n = len(ids)
                curve = ent(f"B_SPLINE_CURVE_WITH_KNOTS('',{n - 1},({','.join(f'#{i}' for i in ids)}),.UNSPECIFIED.,"
                            f".F.,.F.,({n},{n}),(0.,1.),.UNSPECIFIED.)")
                edge_ids[e] = ent(f"EDGE_CURVE('',#{vid[a]},#{vid[b]},#{curve},.T.)")
            elif arc is None:
                dx, dy, dz = (q - p for p, q in zip(pts[a], pts[b]))
                L = (dx * dx + dy * dy + dz * dz) ** 0.5 or 1e-9
                vec = ent(f"VECTOR('',#{direction(dx / L, dy / L, dz / L)},{L:.6f})")
                curve = ent(f"LINE('',#{pid[a]},#{vec})")
                edge_ids[e] = ent(f"EDGE_CURVE('',#{vid[a]},#{vid[b]},#{curve},.T.)")
            else:
                cx, cy, r, sweep = arc
                ax = placement(cx, cy, pts[a][2], (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
                curve = ent(f"CIRCLE('',#{ax},{r:.6f})")
                edge_ids[e] = ent(f"EDGE_CURVE('',#{vid[a]},#{vid[b]},#{curve},{'.T.' if sweep > 0 else '.F.'})")

        face_ids = []
        for f in body.faces:
            sense = ".T."
            if f.kind == "plane":
                nrm = f.normal
                ref = np.cross(nrm, [0.0, 0.0, 1.0] if abs(nrm[2]) < 0.9 else [1.0, 0.0, 0.0])
                ref /= np.linalg.norm(ref) or 1.0
                ax = ent(f"AXIS2_PLACEMENT_3D('',#{pid[f.origin]},#{direction(*nrm.tolist())},"
                         f"#{direction(*ref.tolist())})")
                surface = ent(f"PLANE('',#{ax})")
            else:
                cx, cy, r0, k, z0, z1 = f.surf
                sense = ".T." if f.outward else ".F."
                if abs(k) < 1e-3:
                    ax = placement(cx, cy, z0, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
                    surface = ent(f"CYLINDRICAL_SURFACE('',#{ax},{r0 + k * (z0 + z1) / 2:.6f})")
                else:                       # trục nón hướng về phía bán kính tăng
                    z = z0 if k > 0 else z1
                    if r0 + k * z < 1e-3:       # mặt tới đỉnh nón: đặt hệ trục ở đầu kia cho bán kính > 0
                        z = z1 if k > 0 else z0
                    ax = placement(cx, cy, z, (0.0, 0.0, 1.0 if k > 0 else -1.0), (1.0, 0.0, 0.0))
                    surface = ent(f"CONICAL_SURFACE('',#{ax},{max(0.0, r0 + k * z):.6f},{math.atan(abs(k)):.9f})")
            bounds = []
            for j, lp in enumerate(f.loops):
                oes = [ent(f"ORIENTED_EDGE('',*,*,#{edge_ids[e]},{'.T.' if fwd else '.F.'})") for e, fwd in lp]
                el = ent("EDGE_LOOP('',(" + ",".join(f"#{x}" for x in oes) + "))")
                kind = "FACE_OUTER_BOUND" if j == 0 else "FACE_BOUND"
                bounds.append(ent(f"{kind}('',#{el},.T.)"))
            face_ids.append(ent("ADVANCED_FACE('',(" + ",".join(f"#{b}" for b in bounds)
                                + f"),#{surface},{sense})"))
        shell = ent("CLOSED_SHELL('',(" + ",".join(f"#{fi}" for fi in face_ids) + "))")
        return ent(f"MANIFOLD_SOLID_BREP('{_text(name)}',#{shell})")

    def splice(self, shape, name: str, origin: int):
        """Chép 1 khối OpenCascade (linh kiện từ file 3D / dựng B-rep) vào file này: OpenCascade ghi ra file
        tạm, đánh lại số thực thể rồi nối vào, nên không phải ghi - đọc lại các linh kiện dạng lưới.
        Trả (PRODUCT, PRODUCT_DEFINITION, biểu diễn, [khối đặc])."""
        import os
        import tempfile

        from OCP.IFSelect import IFSelect_RetDone
        from OCP.Interface import Interface_Static
        from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
        setval = getattr(Interface_Static, "SetCVal_s", None) or Interface_Static.SetCVal
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "part.step")
            w = STEPControl_Writer()
            setval("write.step.unit", "MM")
            mode = getattr(Interface_Static, "IVal_s", None) or Interface_Static.IVal
            seti = getattr(Interface_Static, "SetIVal_s", None) or Interface_Static.SetIVal
            old, old_pc = mode("write.step.assembly"), mode("write.surfacecurve.mode")
            seti("write.step.assembly", 0)                  # khối ghép nhiều solid vẫn là 1 chi tiết
            seti("write.surfacecurve.mode", 0)              # không ghi PCURVE (lưới chia mặt sinh ra): file nhỏ 3 lần, ghi nhanh gấp đôi
            try:
                w.Transfer(shape, STEPControl_AsIs)
            finally:
                seti("write.step.assembly", old)
                seti("write.surfacecurve.mode", old_pc)
            if w.Write(path) != IFSelect_RetDone:
                raise RuntimeError("Ghi file STEP thất bại")
            with open(path, "rb") as fh:
                text = fh.read().decode("latin-1")
        data = text.split("DATA;", 1)[1].split("ENDSEC;", 1)[0]
        base = self.n
        data = re.sub(r"#(\d+)", lambda m: f"#{int(m[1]) + base}", data)
        ents = {int(m[1]): " ".join(m[2].split())
                for m in re.finditer(r"#(\d+)\s*=\s*(.*?);\s*(?=#\d+\s*=|$)", data, re.S)}

        def one(kind):
            found = [i for i, v in ents.items() if v.startswith(kind + "(")]
            if len(found) != 1:
                raise RuntimeError(f"STEP của linh kiện có {len(found)} {kind}")
            return found[0]

        def refs(i):
            return [int(x) for x in re.findall(r"#(\d+)", ents[i])]

        sdr = one("SHAPE_DEFINITION_REPRESENTATION")
        pds, rep = refs(sdr)
        pd = refs(pds)[0]
        prod = one("PRODUCT")
        t = _text(name)
        # OpenCascade có khi ngắt dòng giữa 2 tên (còn lại dấu cách): bắt đúng 2 chuỗi đầu, đừng nuốt sang ô mô tả
        ents[prod] = re.sub(r"^PRODUCT\(\s*'(?:[^']|'')*'\s*,\s*'(?:[^']|'')*'", lambda _: f"PRODUCT('{t}','{t}'", ents[prod])
        ents[rep] = ents[rep].replace("',(#", f"',(#{origin},#", 1)
        for i in sorted(ents):
            self.lines.append(f"#{i}={ents[i]};")
        self.n = max(ents)
        solids = [i for i, v in ents.items() if v.startswith(("MANIFOLD_SOLID_BREP(", "BREP_WITH_VOIDS("))]
        return prod, pd, rep, solids

    def write(self, path: str, name: str):
        now = _dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        head = ["ISO-10303-21;", "HEADER;", "FILE_DESCRIPTION(('jig2d3d mesh brep'),'2;1');",
                f"FILE_NAME('{_text(name)}.step','{now}',(''),(''),'jig2d3d','jig2d3d','');",
                "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));", "ENDSEC;", "DATA;"]
        with open(path, "w", encoding="ascii") as fh:
            fh.write("\n".join(head + self.lines + ["ENDSEC;", "END-ISO-10303-21;", ""]))


RETRY = 10            # số lần thử trả bớt mặt cong về mặt phẳng khi khối ghép không kín


def _solid_body(verts, faces, centers) -> Body:
    """`Body` của 1 khối rời: nhận mặt cong theo tâm cung. Ghép không kín thì chỉ các mặt cong sát chỗ hở bị trả về mặt
    phẳng, các chỗ khác vẫn là mặt cong; hết cách mới để cả khối toàn mặt phẳng."""
    faces = cut_fins(verts, faces)
    normals = [_loop_normal(verts, f[0]) for f in faces]
    faces = [f for f, n in zip(faces, normals) if n is not None]
    normals = [n for n in normals if n is not None]
    if centers is not None and len(centers):
        verts, faces, normals = split_joints(verts, faces, normals, centers)
        skip: set = set()
        spare = None
        for _ in range(RETRY):
            body = build_body(verts, faces, normals, centers, skip)
            whole = closed(body)
            more = (body.stuck if whole else open_facets(body)) - skip
            if whole and not more:
                return body
            if whole:
                spare = body                    # còn cạnh chưa nằm khít trên mặt cong: vẫn dùng được nếu hết cách
            if not more:
                break
            skip |= more
        if spare is not None:
            return spare
        log.warning("Ghép mặt cong không kín, ghi khối này bằng mặt phẳng.")
    return build_body(verts, faces, normals, np.zeros((0, 2)))


def save_step_mesh(path: str, verts: np.ndarray, tris: np.ndarray, name: str = "JIG", centers=None):
    import unicodedata
    name = unicodedata.normalize("NFD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", name) or "JIG"
    faces = _clean_faces(verts, tris)
    f = _StepFile()
    _, _, pds = f.product(name)
    origin = f.ent("CARTESIAN_POINT('',(0.,0.,0.))")
    ax = f.ent(f"AXIS2_PLACEMENT_3D('',#{origin},$,$)")
    body = _solid_body(verts, faces, centers)
    brep = f.brep(body, name)
    rep = f.ent(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',(#{brep},#{ax}),#{f.gctx})")
    f.ent(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{rep})")
    f.write(path, name)
    return len(body.faces)


def save_step_assembly(path: str, parts, instances, name: str, subs=()) -> bool:
    """STEP lắp ráp ghi thẳng.

    parts: [(verts, tris, tên, rgb|None[, tâm cung để dựng mặt cong])] – mỗi phần tử là 1 chi tiết; chi tiết đã là
    khối OpenCascade thì (None, shape, tên, rgb). instances: [(chỉ số chi tiết, (x, y, z))].
    subs: cụm lắp ráp con [(tên, instances)], cụm thứ k mang chỉ số len(parts) + k và đứng trước cụm chứa nó.
    Trả False (không ghi gì) nếu có lưới không ghi được thành khối đặc – khi đó đi đường OpenCascade."""
    cache: dict[int, list | None] = {}
    built: dict[int, list] = {}
    solids = []
    for verts, tris, *_ in parts:
        if verts is None:
            solids.append(None)
            continue
        if id(verts) not in cache:
            faces = _clean_faces(verts, tris)
            ok = faces and all(_loop_normal(verts, fc[0]) is not None for fc in faces) and _closed(faces)
            bodies = [[faces[k] for k in g] for g in _bodies(faces)] if ok else []
            ok = ok and all(_signed_volume(verts, b) > 0 for b in bodies)     # âm = lỗ rỗng nằm kín
            cache[id(verts)] = bodies if ok else None
        if cache[id(verts)] is None:
            return False
        solids.append(cache[id(verts)])

    f = _StepFile()
    ent = f.ent
    dz = ent("DIRECTION('',(0.,0.,1.))")
    dx = ent("DIRECTION('',(1.,0.,0.))")

    def axis(x, y, z):
        p = ent(f"CARTESIAN_POINT('',({x:.6f},{y:.6f},{z:.6f}))")
        return ent(f"AXIS2_PLACEMENT_3D('',#{p},#{dz},#{dx})")

    origin = axis(0.0, 0.0, 0.0)

    def group(title, children):
        """PRODUCT của 1 bộ lắp ráp: (PRODUCT_DEFINITION, biểu diễn, chỗ đặt từng con)."""
        prod, pd, pds = f.product(title)
        products.append(prod)
        places = [axis(*(float(v) for v in xyz)) for _, xyz in children]
        rep = ent("SHAPE_REPRESENTATION('',(" + ",".join(f"#{a}" for a in [origin, *places]) + f"),#{f.gctx})")
        ent(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{rep})")
        return pd, rep, places

    products, styled, made = [], [], []
    top = group(name, instances)
    for (verts, shape, nm, rgb, *rest), bodies in zip(parts, solids):
        if verts is None:
            prod, pd, rep, breps = f.splice(shape, nm, origin)
            products.append(prod)
        else:
            prod, pd, pds = f.product(nm)
            products.append(prod)
            if id(verts) not in built:
                built[id(verts)] = [_solid_body(verts, b, rest[0] if rest else None) for b in bodies]
            breps = [f.brep(body, nm) for body in built[id(verts)]]
            rep = ent("ADVANCED_BREP_SHAPE_REPRESENTATION('',(" + ",".join(f"#{a}" for a in [origin, *breps])
                      + f"),#{f.gctx})")
            ent(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{rep})")
        made.append((pd, rep, nm))
        if rgb:
            r, g, b = (v / 255 for v in rgb)
            col = ent(f"COLOUR_RGB('',{r:.9f},{g:.9f},{b:.9f})")
            area = ent(f"FILL_AREA_STYLE('',(#{ent(f'FILL_AREA_STYLE_COLOUR({chr(39)}{chr(39)},#{col})')}))")
            side = ent(f"SURFACE_SIDE_STYLE('',(#{ent(f'SURFACE_STYLE_FILL_AREA(#{area})')}))")
            psa = ent(f"PRESENTATION_STYLE_ASSIGNMENT((#{ent(f'SURFACE_STYLE_USAGE(.BOTH.,#{side})')}))")
            styled += [ent(f"STYLED_ITEM('color',(#{psa}),#{brep})") for brep in breps]

    uses = []                                   # (bộ chứa, biểu diễn của nó, chỉ số con, chỗ đặt)
    for title, children in subs:
        pd, rep, places = group(title, children)
        made.append((pd, rep, title))
        uses += [(pd, rep, i, place) for (i, _), place in zip(children, places)]
    top_pd, top_rep, places = top
    uses += [(top_pd, top_rep, i, place) for (i, _), place in zip(instances, places)]
    for k, (owner_pd, owner_rep, i, place) in enumerate(uses, 1):
        pd, rep, nm = made[i]
        tr = ent(f"ITEM_DEFINED_TRANSFORMATION('','',#{origin},#{place})")
        rel = ent(f"(REPRESENTATION_RELATIONSHIP('','',#{rep},#{owner_rep})"
                  f"REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION(#{tr})SHAPE_REPRESENTATION_RELATIONSHIP())")
        use = ent(f"NEXT_ASSEMBLY_USAGE_OCCURRENCE('{k}','{_text(nm)}','',#{owner_pd},#{pd},$)")
        pds = ent(f"PRODUCT_DEFINITION_SHAPE('Placement','',#{use})")
        ent(f"CONTEXT_DEPENDENT_SHAPE_REPRESENTATION(#{rel},#{pds})")
    ent("PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(" + ",".join(f"#{p}" for p in products) + "))")
    if styled:
        ent("MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION('',("
            + ",".join(f"#{x}" for x in styled) + f"),#{f.gctx})")
    f.write(path, name)
    return True
