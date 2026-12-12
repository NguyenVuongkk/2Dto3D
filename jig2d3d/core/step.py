"""Xuất STEP: dựng khối B-rep bằng OpenCascade (OCP), giữ cung tròn thật từ DXF."""
from __future__ import annotations

import math

import numpy as np

from shapely.geometry.polygon import orient

from .model import ENGRAVE_DEPTH, JigModel, _polys, chamfer_sides, half_angle, nest_groups, path_rule
from .rules import LayerRule
from .solid import chamfer_profile

TOL_EDGE = 0.02


def _occ():
    # import muộn: OCP nặng, chỉ nạp khi xuất STEP
    from OCP import (BRepAlgoAPI, BRepBuilderAPI, BRepFilletAPI, BRepPrimAPI, GC, gp,
                     IFSelect, Interface, STEPControl, TopAbs, TopExp, TopoDS, TopTools)
    return locals()


def _fn(obj, name):
    """OCP < 8 dùng hậu tố _s cho hàm tĩnh, OCP 8 thì không."""
    return getattr(obj, name + "_s", None) or getattr(obj, name)


def _split_full_arc(sg):
    """Cung khép kín 360° (đầu = cuối) -> 2 nửa cung để OpenCascade dựng được."""
    p0, pm, p1 = (np.array(x, float) for x in sg[1:])
    if np.linalg.norm(p0 - p1) > 1e-7:
        return [sg]
    c = (p0 + pm) / 2
    v = p0 - c
    q = c + np.array([-v[1], v[0]])
    q2 = c - np.array([-v[1], v[0]])
    return [("A", tuple(p0), tuple(q), tuple(pm)), ("A", tuple(pm), tuple(q2), tuple(p0))]


def _wire(o, segs, pts):
    gp, BB, GC = o["gp"], o["BRepBuilderAPI"], o["GC"]
    P = lambda q: gp.gp_Pnt(float(q[0]), float(q[1]), 0.0)  # noqa: E731
    mw = BB.BRepBuilderAPI_MakeWire()
    if segs:
        for sg in segs:
            if sg[0] == "C":
                ax = gp.gp_Ax2(P(sg[1]), gp.gp_Dir(0, 0, 1))
                mw.Add(BB.BRepBuilderAPI_MakeEdge(gp.gp_Circ(ax, float(sg[2]))).Edge())
            elif sg[0] == "L":
                mw.Add(BB.BRepBuilderAPI_MakeEdge(P(sg[1]), P(sg[2])).Edge())
            else:
                for a in _split_full_arc(sg):
                    arc = GC.GC_MakeArcOfCircle(P(a[1]), P(a[2]), P(a[3])).Value()
                    mw.Add(BB.BRepBuilderAPI_MakeEdge(arc).Edge())
    else:
        poly = BB.BRepBuilderAPI_MakePolygon()
        for q in pts[:-1] if np.allclose(pts[0], pts[-1]) else pts:
            poly.Add(P(q))
        poly.Close()
        return poly.Wire()
    if not mw.IsDone():
        return None
    return mw.Wire()


def _prism(o, wire, z0, z1):
    gp, BB, BP = o["gp"], o["BRepBuilderAPI"], o["BRepPrimAPI"]
    face = BB.BRepBuilderAPI_MakeFace(wire, True).Face()
    tr = gp.gp_Trsf()
    tr.SetTranslation(gp.gp_Vec(0, 0, z0))
    face = BB.BRepBuilderAPI_Transform(face, tr, True).Shape()
    return BP.BRepPrimAPI_MakePrism(face, gp.gp_Vec(0, 0, z1 - z0)).Shape()


def _list(o, shapes):
    try:
        from OCP.TopTools import TopTools_ListOfShape as L
    except ImportError:
        from OCP.collections import List_TopoDS_Shape as L
    lst = L()
    for s in shapes:
        lst.Append(s)
    return lst


def _bool(o, cls, args, tools):
    op = getattr(o["BRepAlgoAPI"], cls)()
    op.SetArguments(_list(o, args))
    op.SetTools(_list(o, tools))
    op.SetRunParallel(True)
    op.Build()
    if not op.IsDone():
        raise RuntimeError(f"Lỗi phép {cls}")
    return op.Shape()


def _layer_solids(o, model: JigModel, layer, z0, z1, steps=None):
    polys = model.polys.get(layer, [])
    segs = model.segs.get(layer, [None] * len(polys))
    out = []
    if steps:   # [(z0, z1, layer, j)]: bậc nông giữ lại trong vùng sâu
        hold = []
        for a, b, m, j in steps:
            sg = model.segs.get(m, [None] * len(model.polys[m]))[j]
            w = _wire(o, sg, np.array(model.polys[m][j].exterior.coords))
            if w is not None:
                hold.append(_prism(o, w, a, b))
        sol = _layer_solids(o, model, layer, z0, z1)
        return [_bool(o, "BRepAlgoAPI_Cut", [x], hold) for x in sol] if hold else sol
    for i, kids in nest_groups(polys):
        w = _wire(o, segs[i], np.array(polys[i].exterior.coords))
        if w is None:
            continue
        s = _prism(o, w, z0, z1)
        ks = []
        for j in kids:
            wk = _wire(o, segs[j], np.array(polys[j].exterior.coords))
            if wk is not None:
                ks.append(_prism(o, wk, z0 - 0.1, z1 + 0.1))
        out.append(_bool(o, "BRepAlgoAPI_Cut", [s], ks) if ks else s)
    return out


def _engrave(o, model: JigModel, shape, T: float):
    """Khắc chìm chữ / nét laser vào mặt phôi (mọi nét cắt trong 1 phép trừ)."""
    gp, BB, BP = o["gp"], o["BRepBuilderAPI"], o["BRepPrimAPI"]

    def wire(ring, z):
        poly = BB.BRepBuilderAPI_MakePolygon()
        for x, y in list(ring.coords)[:-1]:
            poly.Add(gp.gp_Pnt(float(x), float(y), float(z)))
        poly.Close()
        return poly.Wire()

    prisms = []
    for side, z0, z1 in (("F", T - ENGRAVE_DEPTH, T + 1), ("B", -1.0, ENGRAVE_DEPTH)):
        for p in _polys(model.engrave_region(side)):
            p = orient(p, 1.0)                # ngoài CCW, lỗ CW
            face = BB.BRepBuilderAPI_MakeFace(wire(p.exterior, z0), True)
            for hole in p.interiors:
                face.Add(wire(hole, z0))
            prisms.append(BP.BRepPrimAPI_MakePrism(face.Face(), gp.gp_Vec(0, 0, z1 - z0)).Shape())
    return _bool(o, "BRepAlgoAPI_Cut", [shape], prisms) if prisms else shape


def _seg_dist(p, pts):
    a, b = pts[:-1], pts[1:]
    ab = b - a
    L2 = (ab ** 2).sum(1)
    L2[L2 == 0] = 1
    t = np.clip(((p - a) * ab).sum(1) / L2, 0, 1)
    d = a + ab * t[:, None] - p
    return float(np.sqrt((d ** 2).sum(1)).min())


def build_step_shape(model: JigModel, log=None):
    """Khối B-rep (TopoDS_Shape) của jig, gốc toạ độ tại góc phôi."""
    o = _occ()
    gp, BB = o["gp"], o["BRepBuilderAPI"]
    log = log or (lambda s: None)
    T = model.thickness
    pw = _wire(o, model.plate_segs, np.array(model.plate.exterior.coords))
    shape = _prism(o, pw, 0, T)

    f_cuts, tools = [], []
    for n in model.layers_of("F"):
        d = model.rule(n).depth or 0
        if d <= 0:
            continue
        st = [(T - d - 1, T - dm, m, j) for dm, m, j in model.steps.get(n, [])]
        f_cuts += _layer_solids(o, model, n, T - d, T + 1, st)
    islands = []
    for n in model.layers_of("DAO"):
        if model.rule(n).side == "F":
            islands += _layer_solids(o, model, n, -1, T + 2)
    if islands:
        f_cuts = [_bool(o, "BRepAlgoAPI_Cut", [c], islands) for c in f_cuts]
    tools += f_cuts
    b_cuts = []
    for n in model.layers_of("B"):
        d = model.rule(n).depth or 0
        if d <= 0:
            continue
        st = [(dm, d + 1, m, j) for dm, m, j in model.steps.get(n, [])]
        b_cuts += _layer_solids(o, model, n, -1, d, st)
    b_isl = []
    for n in model.layers_of("DAO"):
        if model.rule(n).side == "B":
            b_isl += _layer_solids(o, model, n, -2, T + 1)
    if b_isl:
        b_cuts = [_bool(o, "BRepAlgoAPI_Cut", [c], b_isl) for c in b_cuts]
    tools += b_cuts
    for n in model.layers_of("THR"):
        tools += _layer_solids(o, model, n, -1, T + 1)
    # cắt lần lượt từng khối: chậm hơn nhưng chắc chắn đúng khi các khối chồng nhau
    if model.layers_of("VTOOL"):
        log("Dao vát V chưa có trong STEP chính xác (dùng kiểu 'đầy đủ vát V')")
    for i, t in enumerate(tools):
        shape = _bool(o, "BRepAlgoAPI_Cut", [shape], [t])
    shape = _unify(shape)
    shape, nch, nfail = _chamfers(o, model, shape)
    if nch:
        log(f"Vát {nch} cạnh")
    if nfail:
        log(f"Không vát được {nfail} nhóm cạnh")
    shape = _engrave(o, model, shape, T)          # sau cùng để không làm lệch việc tìm cạnh vát

    x0, y0, _, _ = model.plate.bounds
    tr = gp.gp_Trsf()
    tr.SetTranslation(gp.gp_Vec(-x0, -y0, 0))
    return BB.BRepBuilderAPI_Transform(shape, tr, True).Shape()


def _unify(shape):
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    u = ShapeUpgrade_UnifySameDomain(shape, True, True, True)
    u.Build()
    return u.Shape()


def _match_edges(o, shape, specs):
    """Tìm cạnh OCC khớp với từng spec (pts, z0, ch, rule). Trả về ([(rule, edge)], set chỉ số spec đã khớp)."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopExp import TopExp_Explorer
    exp = TopExp_Explorer(shape, o["TopAbs"].TopAbs_EDGE)
    matched: list[tuple[LayerRule, object]] = []
    seen_specs: set[int] = set()
    while exp.More():
        e = _fn(o["TopoDS"].TopoDS, "Edge")(exp.Current())
        exp.Next()
        c = BRepAdaptor_Curve(e)
        t0, t1 = c.FirstParameter(), c.LastParameter()
        ps = [c.Value(t0 + (t1 - t0) * t) for t in (0.0, 0.25, 0.5, 0.75, 1.0)]
        for idx, (pts, z0, ch, rule) in enumerate(specs):
            if all(abs(p.Z() - z0) < 1e-3 and _seg_dist(np.array([p.X(), p.Y()]), pts) < TOL_EDGE for p in ps):
                if not any(e.IsSame(x) for _, x in matched):
                    matched.append((rule, e))
                seen_specs.add(idx)
                break
    return matched, seen_specs


def _flat_face(o, shape, edge):
    """Mặt phẳng nằm ngang kề cạnh (mặt phôi / đáy hốc) – mặt chuẩn để vát khác 45°."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopExp import TopExp_Explorer
    faces = TopExp_Explorer(shape, o["TopAbs"].TopAbs_FACE)
    while faces.More():
        face = _fn(o["TopoDS"].TopoDS, "Face")(faces.Current())
        faces.Next()
        s = BRepAdaptor_Surface(face)
        if s.GetType() != GeomAbs_Plane or abs(s.Plane().Axis().Direction().Z()) < 0.99:
            continue
        ex = TopExp_Explorer(face, o["TopAbs"].TopAbs_EDGE)
        while ex.More():
            if ex.Current().IsSame(edge):
                return face
            ex.Next()
    return None


def _add_chamfer(o, maker, shape, rule: LayerRule, edge):
    """Thêm 1 cạnh vào phép vát: 45° vát đều C; góc dao khác thì rộng C·tan(nửa góc) trên mặt ngang, sâu C."""
    if not rule.angle:
        maker.Add(float(rule.chamfer), edge)
        return
    a = half_angle(rule)
    face = _flat_face(o, shape, edge)
    if face is None:
        raise ValueError("không tìm thấy mặt ngang kề cạnh vát")
    maker.AddDA(float(rule.chamfer * math.tan(a)), math.pi / 2 - a, edge, face)


def _partial_chamfer_cut(o, model: JigModel, shape, pts: np.ndarray, rule: LayerRule, T: float):
    """Cắt vát cục bộ (nét VAT ngắn hơn cạnh hốc) bằng lăng trụ tam giác B-rep dọc từng đoạn thẳng."""
    gp, BB, BP = o["gp"], o["BRepBuilderAPI"], o["BRepPrimAPI"]
    c = rule.chamfer or 0.0
    if c <= 0:
        return shape, 0
    normals = chamfer_sides(model, pts, rule)
    if normals is None:
        return shape, 0
    z0, dz = (T - rule.offset, -1.0) if rule.side == "F" else (rule.offset, 1.0)
    prof = chamfer_profile(rule, z0, dz, 0.02)
    prisms = []
    for (a, b), n in zip(zip(pts[:-1], pts[1:]), normals):
        if n is None:
            continue
        vec = b - a
        if float(np.linalg.norm(vec)) < 1e-6:
            continue
        poly = BB.BRepBuilderAPI_MakePolygon()
        for s, z in prof:
            q = a + n * s
            poly.Add(gp.gp_Pnt(float(q[0]), float(q[1]), float(z)))
        poly.Close()
        face = BB.BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
        prisms.append(BP.BRepPrimAPI_MakePrism(face, gp.gp_Vec(float(vec[0]), float(vec[1]), 0.0)).Shape())
    if not prisms:
        return shape, 0
    for pr in prisms:
        shape = _bool(o, "BRepAlgoAPI_Cut", [shape], [pr])
    return shape, len(prisms)


def _chamfers(o, model: JigModel, shape):
    """Vát cạnh theo layer VAT và đỉnh đảo DAO."""
    T = model.thickness
    specs = []   # (đường 2D, z mép, C, LayerRule đã giải offset)
    for n in model.layers_of("VAT"):
        r = model.rule(n)
        if not r.chamfer:
            continue
        for pts in model.open_paths.get(n, []):
            pr = path_rule(model, pts, r)
            if pr is None:
                continue
            specs.append((pts, T - pr.offset if pr.side == "F" else pr.offset, pr.chamfer, pr))
    for n in model.layers_of("DAO"):
        r = model.rule(n)
        if not r.chamfer:
            continue
        rr = LayerRule("VAT", chamfer=r.chamfer, side=r.side, angle=r.angle)
        for p in model.polys.get(n, []):
            pts = np.array(p.exterior.coords)
            pr = path_rule(model, pts, rr)
            if pr is None:
                continue
            specs.append((pts, T - pr.offset if pr.side == "F" else pr.offset, pr.chamfer, pr))
    if not specs:
        return shape, 0, 0

    matched, seen_specs = _match_edges(o, shape, specs)
    n_ok = n_fail = 0
    if matched:
        # gộp mọi cỡ vát vào CÙNG 1 lần Build để các cạnh kề có cỡ vát khác nhau vẫn giữ đúng liên kết topology
        mk = o["BRepFilletAPI"].BRepFilletAPI_MakeChamfer(shape)
        good = []
        for rule, e in matched:
            try:
                _add_chamfer(o, mk, shape, rule, e)
                good.append((rule, e))
            except Exception:
                n_fail += 1
        done_all = False
        if good:
            try:
                mk.Build()
                if mk.IsDone():
                    shape = mk.Shape()
                    n_ok += len(good)
                    done_all = True
            except Exception:
                pass
        if not done_all:
            # thử từng spec một, tìm lại cạnh trên shape MỚI sau mỗi lần cắt thành công để không dùng handle cũ
            for idx in sorted(seen_specs):
                sub, _ = _match_edges(o, shape, [specs[idx]])
                for rule, e in sub:
                    try:
                        m1 = o["BRepFilletAPI"].BRepFilletAPI_MakeChamfer(shape)
                        _add_chamfer(o, m1, shape, rule, e)
                        m1.Build()
                        if m1.IsDone():
                            shape = m1.Shape()
                            n_ok += 1
                        else:
                            n_fail += 1
                    except Exception:
                        n_fail += 1
    # vát cục bộ (nét VAT ngắn hơn cạnh hốc OCC -> không khớp nguyên cạnh): cắt bằng lăng trụ tam giác B-rep
    for idx, (pts, _, _, pr) in enumerate(specs):
        if idx in seen_specs:
            continue
        try:
            shape, cut_n = _partial_chamfer_cut(o, model, shape, pts, pr, T)
            if cut_n:
                n_ok += cut_n
            else:
                n_fail += 1
        except Exception:
            n_fail += 1
    return shape, n_ok, n_fail


def save_step(path: str, shape, name: str = "JIG"):
    o = _occ()
    Interface = o["Interface"]
    _fn(Interface.Interface_Static, "SetCVal")("write.step.unit", "MM")
    _fn(Interface.Interface_Static, "SetCVal")("write.step.product.name", name)
    w = o["STEPControl"].STEPControl_Writer()
    w.Transfer(shape, o["STEPControl"].STEPControl_AsIs)
    st = w.Write(path)
    if st != o["IFSelect"].IFSelect_RetDone:
        raise RuntimeError("Ghi file STEP thất bại")


def quantity_color(rgb):
    from OCP.Quantity import Quantity_Color, Quantity_TypeOfColor
    return Quantity_Color(*(v / 255 for v in rgb), Quantity_TypeOfColor.Quantity_TOC_sRGB)


def save_step_colored(path: str, shape, name: str, rgb):
    """Ghi STEP 1 chi tiết kèm màu (XCAF) để phần mềm CAD mở ra đúng màu đã chọn."""
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool
    o = _occ()
    _fn(o["Interface"].Interface_Static, "SetCVal")("write.step.unit", "MM")
    app = _fn(XCAFApp_Application, "GetApplication")()
    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    app.InitDocument(doc)
    label = _fn(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main()).AddShape(shape, False)
    _fn(TDataStd_Name, "Set")(label, TCollection_ExtendedString(name))
    colors = _fn(XCAFDoc_DocumentTool, "ColorTool")(doc.Main())
    colors.SetColor(label, quantity_color(rgb), XCAFDoc_ColorType.XCAFDoc_ColorSurf)
    w = STEPCAFControl_Writer()
    w.Transfer(doc, o["STEPControl"].STEPControl_AsIs)
    if w.Write(path) != o["IFSelect"].IFSelect_RetDone:
        raise RuntimeError("Ghi file STEP thất bại")


def recolor_step(path: str, name: str, rgb):
    """Thêm màu cho file STEP đã ghi (dùng cho STEP dạng lưới vát V)."""
    from OCP.STEPControl import STEPControl_Reader
    r = STEPControl_Reader()
    r.ReadFile(path)
    r.TransferRoots()
    save_step_colored(path, r.OneShape(), name, rgb)


def shape_volume(shape) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    _fn(BRepGProp, "VolumeProperties")(shape, g)
    return g.Mass()
