"""Ghi STEP dạng khối B-rep toàn mặt phẳng từ lưới tam giác.

Dùng khi có dao vát V: bề mặt nón được chia thành mặt phẳng nhỏ. Các tam giác đồng phẳng,
liền nhau được gộp thành 1 mặt (đáy hốc, mặt phôi, mặt vát phẳng...) cho file gọn.
"""
from __future__ import annotations

import datetime as _dt
from collections import defaultdict

import numpy as np
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union


def _plane_groups(verts, tris):
    p = verts[tris]
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    ln = np.linalg.norm(n, axis=1)
    keep = ln > 1e-12
    n[keep] /= ln[keep, None]
    d = np.einsum("ij,ij->i", n, p[:, 0])
    key = np.round(np.column_stack([n * 1e4, d * 1e3])).astype(np.int64)
    groups = defaultdict(list)
    for i in np.nonzero(keep)[0]:
        groups[tuple(key[i])].append(i)
    return groups, n


def _faces(verts, tris):
    """Trả về list mặt; mỗi mặt = [vòng ngoài, vòng lỗ...], mỗi vòng = list chỉ số đỉnh."""
    groups, normals = _plane_groups(verts, tris)
    faces = []
    for idx in groups.values():
        if len(idx) == 1:
            faces.append([list(tris[idx[0]])])
            continue
        nrm = normals[idx[0]]
        u = np.cross(nrm, [0, 0, 1] if abs(nrm[2]) < 0.9 else [1, 0, 0])
        u /= np.linalg.norm(u)
        v = np.cross(nrm, u)
        lookup = {}
        polys = []
        for i in idx:
            ring = []
            for vi in tris[i]:
                q = (round(float(verts[vi] @ u), 7), round(float(verts[vi] @ v), 7))
                lookup[q] = vi
                ring.append(q)
            polys.append(Polygon(ring))
        merged = unary_union(polys)
        geoms = [merged] if merged.geom_type == "Polygon" else list(getattr(merged, "geoms", []))
        group_faces = []
        group_ok = True
        for g in geoms:
            if g.geom_type != "Polygon" or g.is_empty:
                continue
            g = orient(g, 1.0)     # ngoài ngược chiều kim đồng hồ (nhìn từ pháp tuyến), lỗ cùng chiều
            loops = []
            ok = True
            for ring in [g.exterior] + list(g.interiors):
                ids = []
                for c in list(ring.coords)[:-1]:
                    k = (round(c[0], 7), round(c[1], 7))
                    if k not in lookup:
                        ok = False
                        break
                    ids.append(lookup[k])
                if not ok:
                    break
                loops.append(ids)
            if ok:
                group_faces.append(loops)
            else:
                group_ok = False
                break
        if group_ok and group_faces:
            faces.extend(group_faces)
        else:   # không gộp được toàn bộ mặt phẳng -> giữ nguyên các tam giác, tránh trùng mặt
            for i in idx:
                faces.append([list(tris[i])])
    return faces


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


def _direct_shape(verts: np.ndarray, faces):
    """Dựng thẳng khối OpenCascade từ danh sách mặt, mỗi khối rời là 1 solid. Vỏ không kín (mỗi cạnh phải đi
    đúng 1 lần mỗi chiều), có lỗ rỗng kín bên trong hoặc dựng lỗi thì trả None."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
    from OCP.TopoDS import TopoDS_Compound, TopoDS_Shell, TopoDS_Solid, TopoDS_Vertex, TopoDS_Wire

    planes, off = [], defaultdict(float)      # off: đỉnh lệch khỏi mặt phẳng bao nhiêu (lưới float32)
    half = defaultdict(int)
    for f in faces:
        nrm = _loop_normal(verts, f[0])
        if nrm is None:
            return None
        planes.append(nrm)
        for loop in f:
            for i, d in zip(loop, np.abs((verts[loop] - verts[f[0][0]]) @ nrm)):
                off[i] = max(off[i], float(d))
            for a, b in zip(loop, loop[1:] + loop[:1]):
                half[(a, b)] += 1
    if any(n != 1 or half.get((b, a)) != 1 for (a, b), n in half.items()):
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
    """Khối OpenCascade từ lưới – dùng khi ghép vào STEP lắp ráp. Dựng thẳng trong bộ nhớ; lưới không kín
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


def save_step_mesh(path: str, verts: np.ndarray, tris: np.ndarray, name: str = "JIG"):
    import re
    import unicodedata
    name = unicodedata.normalize("NFD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", name) or "JIG"
    faces = _faces(verts, tris)
    lines = []
    k = [0]

    def ent(txt):
        k[0] += 1
        lines.append(f"#{k[0]}={txt};")
        return k[0]

    ctx = ent("APPLICATION_CONTEXT('automotive design')")
    ent(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{ctx})")
    pctx = ent(f"PRODUCT_CONTEXT('',#{ctx},'mechanical')")
    prod = ent(f"PRODUCT('{name}','{name}','',(#{pctx}))")
    pdf = ent(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
    pdc = ent(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{ctx},'design')")
    pd = ent(f"PRODUCT_DEFINITION('design','',#{pdf},#{pdc})")
    pds = ent(f"PRODUCT_DEFINITION_SHAPE('','',#{pd})")
    ulen = ent("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    uang = ent("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    usol = ent("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    unc = ent(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-05),#{ulen},'distance_accuracy_value','')")
    gctx = ent(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc}))"
               f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{ulen},#{uang},#{usol}))REPRESENTATION_CONTEXT('',''))")
    o = ent("CARTESIAN_POINT('',(0.,0.,0.))")
    ax = ent(f"AXIS2_PLACEMENT_3D('',#{o},$,$)")

    used = sorted({i for f in faces for loop in f for i in loop})
    pid, vid = {}, {}
    for i in used:
        x, y, z = verts[i]
        pid[i] = ent(f"CARTESIAN_POINT('',({x:.6f},{y:.6f},{z:.6f}))")
        vid[i] = ent(f"VERTEX_POINT('',#{pid[i]})")
    edges = {}

    def edge(i, j):
        key = (i, j) if i < j else (j, i)
        if key not in edges:
            a_, b_ = key
            d = verts[b_] - verts[a_]
            L = float(np.linalg.norm(d)) or 1e-9
            dr = ent(f"DIRECTION('',({d[0] / L:.9f},{d[1] / L:.9f},{d[2] / L:.9f}))")
            vec = ent(f"VECTOR('',#{dr},{L:.6f})")
            ln = ent(f"LINE('',#{pid[a_]},#{vec})")
            edges[key] = ent(f"EDGE_CURVE('',#{vid[a_]},#{vid[b_]},#{ln},.T.)")
        return edges[key], ".T." if (i, j) == key else ".F."

    face_ids = []
    for f in faces:
        nrm = _loop_normal(verts, f[0])
        if nrm is None:
            continue
        # chọn trục tham chiếu vuông góc pháp tuyến từ cạnh dài nhất, tránh vector 0 khi đỉnh trùng/thẳng hàng
        ring = f[0]
        ref, best_len = None, 0.0
        for a_, b_ in zip(ring, ring[1:] + ring[:1]):
            cand = verts[b_] - verts[a_]
            cand = cand - nrm * (cand @ nrm)
            ln = float(np.linalg.norm(cand))
            if ln > best_len:
                best_len, ref = ln, cand
        if ref is None or best_len < 1e-9:
            ref = np.cross(nrm, [0.0, 0.0, 1.0] if abs(nrm[2]) < 0.9 else [1.0, 0.0, 0.0])
            best_len = float(np.linalg.norm(ref)) or 1.0
        ref = ref / best_len
        dn = ent(f"DIRECTION('',({nrm[0]:.9f},{nrm[1]:.9f},{nrm[2]:.9f}))")
        du = ent(f"DIRECTION('',({ref[0]:.9f},{ref[1]:.9f},{ref[2]:.9f}))")
        pl = ent(f"PLANE('',#{ent(f'AXIS2_PLACEMENT_3D({chr(39)}{chr(39)},#{pid[f[0][0]]},#{dn},#{du})')})")
        bounds = []
        for j, loop in enumerate(f):
            oes = []
            for a_, b_ in zip(loop, loop[1:] + loop[:1]):
                e, sense = edge(a_, b_)
                oes.append(ent(f"ORIENTED_EDGE('',*,*,#{e},{sense})"))
            el = ent("EDGE_LOOP('',(" + ",".join(f"#{x}" for x in oes) + "))")
            kind = "FACE_OUTER_BOUND" if j == 0 else "FACE_BOUND"
            bounds.append(ent(f"{kind}('',#{el},.T.)"))
        face_ids.append(ent("ADVANCED_FACE('',(" + ",".join(f"#{b}" for b in bounds) + f"),#{pl},.T.)"))
    shell = ent("CLOSED_SHELL('',(" + ",".join(f"#{fi}" for fi in face_ids) + "))")
    brep = ent(f"MANIFOLD_SOLID_BREP('{name}',#{shell})")
    rep = ent(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',(#{brep},#{ax}),#{gctx})")
    ent(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{rep})")

    now = _dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    head = ["ISO-10303-21;", "HEADER;", "FILE_DESCRIPTION(('jig2d3d mesh brep'),'2;1');",
            f"FILE_NAME('{name}.step','{now}',(''),(''),'jig2d3d','jig2d3d','');",
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));", "ENDSEC;", "DATA;"]
    with open(path, "w", encoding="ascii") as fh:
        fh.write("\n".join(head + lines + ["ENDSEC;", "END-ISO-10303-21;", ""]))
    return len(face_ids)
