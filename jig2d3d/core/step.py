"""Xuất STEP: dựng khối B-rep bằng OpenCascade (OCP), giữ cung tròn thật từ DXF."""
from __future__ import annotations

import logging
import re

from dataclasses import replace

import numpy as np

from shapely.geometry import LineString, box
from shapely.geometry.polygon import orient

from .model import (ENGRAVE_DEPTH, JigModel, _polys, chamfer_path, chamfer_sides, has_lower_edge, near_edge, nest_groups,
                    path_rule, split_path)
from .rules import LayerRule
from .step_check import Reference, score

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


class _LocalGp:
    """Module gp của OpenCascade, điểm đưa vào được dời về góc phôi: khối dựng xa gốc toạ độ thì phép trừ kém chính xác,
    cùng 1 hình đặt chỗ khác trong bản vẽ có khi mất nguyên 1 hốc."""

    def __init__(self, gp, x0: float, y0: float):
        self._gp, self._x0, self._y0 = gp, x0, y0

    def __getattr__(self, name):
        return getattr(self._gp, name)

    def gp_Pnt(self, x, y, z):
        return self._gp.gp_Pnt(x - self._x0, y - self._y0, z)


def _occ_at(x0: float, y0: float) -> dict:
    o = dict(_occ())
    o["gp"], o["at"] = _LocalGp(o["gp"], x0, y0), (x0, y0)
    return o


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


def _bool(o, cls, args, tools, fuzzy: float = 0.0):
    op = getattr(o["BRepAlgoAPI"], cls)()
    if fuzzy:
        op.SetFuzzyValue(fuzzy)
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


def _apart(solids):
    """Chia thành các nhóm mà trong 1 nhóm không khối nào có hộp bao chạm nhau."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    add = _fn(BRepBndLib, "Add")
    groups: list[tuple[list, list]] = []
    for s in solids:
        box = Bnd_Box()
        add(s, box)
        for boxes, members in groups:
            if all(box.IsOut(b) for b in boxes):
                boxes.append(box)
                members.append(s)
                break
        else:
            groups.append(([box], [s]))
    return [members for _, members in groups]


def build_step_shape(model: JigModel, log=None):
    """Khối B-rep (TopoDS_Shape) của jig, gốc toạ độ tại góc phôi."""
    x0, y0, _, _ = model.plate.bounds
    o = _occ_at(float(x0), float(y0))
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
    if model.layers_of("VTOOL"):
        log("Dao vát V chưa có trong STEP chính xác (dùng kiểu 'đầy đủ vát V')")
    blank = shape
    try:
        ref = Reference(model)
    except Exception:
        logging.getLogger("jig2d3d").warning("Không dựng được khối lưới để đối chiếu.", exc_info=True)
        ref = None
    # mỗi phép trừ gom các khối cắt rời nhau: nhanh hơn trừ lần lượt hàng chục lần, nhưng thỉnh thoảng OpenCascade
    # bỏ sót khối cắt mà không báo -> soi với khối lưới, sai thì trừ lại từng khối
    for group in _apart(tools):
        shape = _bool(o, "BRepAlgoAPI_Cut", [shape], group)
    shape = _unify(shape)
    specs = _chamfer_specs(model)
    if not specs:
        spots = ref.compare(shape) if ref else None
        if spots:
            shape, spots = _cut_one_by_one(o, blank, tools, shape, spots, ref)
        nch = nfail = 0
    else:
        milled = shape
        shape, nch, nfail = _apply_chamfers(o, model, milled, specs, ref)
        spots = ref.compare(shape) if ref else None
        if spots:
            wrong = ref.compare(milled, done=False)
            if wrong:                                    # sai từ lúc khoét hốc: làm lại từ đó
                milled, _ = _cut_one_by_one(o, blank, tools, milled, wrong, ref, done=False)
                shape, nch, nfail = _apply_chamfers(o, model, milled, specs, ref)
                spots = ref.compare(shape)
            if spots:
                shape, spots = _mend_chamfers(o, model, milled, shape, specs, spots, ref)
        if ref and not spots:
            nfail = 0                                    # đã soi: đủ mọi mặt vát như hình 3D
    if nch:
        log(f"Vát {nch} cạnh")
    if nfail:
        log(f"Không vát được {nfail} nhóm cạnh")
    if spots:
        worst = max(spots, key=lambda s: s.area)
        at = f"X {worst.center[0]:.1f}, Y {worst.center[1]:.1f} mm tính từ góc phôi"
        solid = _from_mesh(model)
        if solid is not None:
            log(f"Khối chính xác bị sai ở quanh {at}: đã thay bằng khối dựng từ hình 3D")
            return solid
        log(f"File STEP khác hình 3D ở quanh {at}")
    shape = _engrave(o, model, shape, T)          # sau cùng để không làm lệch việc tìm cạnh vát

    return shape


def _unify(shape):
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    # gộp trên bản chép: gộp lỗi giữa chừng vẫn làm hỏng khối đầu vào
    u = ShapeUpgrade_UnifySameDomain(BRepBuilderAPI_Copy(shape).Shape(), True, True, True)
    try:
        u.Build()
    except Exception:            # "Courbes non jointives" trên vài bản vẽ: giữ khối chưa gộp mặt
        logging.getLogger("jig2d3d").warning("Không gộp được các mặt đồng phẳng khi xuất STEP.", exc_info=True)
        return shape
    return u.Shape()


def _near_gaps(model, pts, rule):
    """(nét đã chia ở chỗ đổi tình trạng mép, [(khoảng lệch, pháp tuyến) hoặc None] từng đoạn vẽ lệch ra ngoài mép); None nếu
    không đoạn nào lệch."""
    if not rule.near:
        return None
    pts = split_path(model, pts, rule)
    exact = chamfer_sides(model, pts, replace(rule, near=0.0)) or [None] * (len(pts) - 1)
    out = [near_edge(model, a, b, rule) if n is None else None for a, b, n in zip(pts[:-1], pts[1:], exact)]
    out = [h[:2] if h is not None and h[2] <= rule.offset + 1e-6 else None for h in out]
    return (pts, out) if any(out) else None


def _edge_gap(ps, pts, gaps):
    """Khoảng lệch đều giữa cạnh (các điểm ps) và nét vát; None nếu cạnh không phải mép ứng với nét."""
    a, b = pts[:-1], pts[1:]
    ab = b - a
    L2 = np.maximum((ab ** 2).sum(1), 1e-18)
    out = []
    for p in ps:
        foot = a + np.clip(((p - a) * ab).sum(1) / L2, 0, 1)[:, None] * ab
        dist = np.linalg.norm(p - foot, axis=1)
        d = float(dist.min())
        if not any(gaps[i] is not None and abs(gaps[i][0] - d) < TOL_EDGE and (p - foot[i]) @ gaps[i][1] > 0.9 * d
                   for i in np.nonzero(dist < d + 1e-6)[0]):
            return None
        out.append(d)
    return sum(out) / len(out) if max(out) - min(out) < TOL_EDGE else None


def _edges(o, shape) -> list[tuple]:
    """[(cạnh, đường cong, tham số đầu, cuối, điểm đầu)] mọi cạnh của khối, theo thứ tự duyệt của OCC."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopExp import TopExp_Explorer
    exp = TopExp_Explorer(shape, o["TopAbs"].TopAbs_EDGE)
    to_edge = _fn(o["TopoDS"].TopoDS, "Edge")
    out = []
    while exp.More():
        e = to_edge(exp.Current())
        exp.Next()
        c = BRepAdaptor_Curve(e)
        t0, t1 = c.FirstParameter(), c.LastParameter()
        out.append((e, c, t0, t1, c.Value(t0)))
    return out


def _match_edges(o, shape, specs, edges=None, only=None):
    """Tìm cạnh OCC khớp với từng spec (pts, z0, ch, rule, khoảng lệch). Trả về ([(ch, edge)], set chỉ số spec đã khớp).
    Nét vẽ lệch ra ngoài mép: khớp với cạnh song song cách nét đúng khoảng lệch, cỡ vát còn C - khoảng lệch."""
    matched: list[tuple[float, object]] = []
    seen_specs: set[int] = set()
    dx, dy = o["at"]                                 # khối dựng ở gốc riêng, nét vẽ theo toạ độ bản vẽ
    # khung bao mỗi nét, nới đúng bằng khoảng lệch lớn nhất còn được khớp: cạnh có đầu nằm ngoài khung / khác
    # độ cao thì chắc chắn không khớp, khỏi đo khoảng cách
    zones = []
    for pts, z0, _, _, gaps in specs:
        far = TOL_EDGE + max((g[0] for g in (gaps[1] if gaps else ()) if g is not None), default=0.0)
        (ax, ay), (bx, by) = pts.min(axis=0).tolist(), pts.max(axis=0).tolist()
        zones.append((z0, ax - far, ay - far, bx + far, by + far))
    for e, c, t0, t1, p in edges if edges is not None else _edges(o, shape):
        x, y, z = p.X() + dx, p.Y() + dy, p.Z()
        near = [k for k, (z0, ax, ay, bx, by) in enumerate(zones)
                if (only is None or k in only) and abs(z - z0) < 1e-3 and ax <= x <= bx and ay <= y <= by]
        if not near:
            continue
        ps = [p, *(c.Value(t0 + (t1 - t0) * t) for t in (0.25, 0.5, 0.75, 1.0))]
        flat = [np.array([p.X() + dx, p.Y() + dy]) for p in ps]
        for idx in near:
            pts, z0, ch, _, gaps = specs[idx]
            if any(abs(p.Z() - z0) >= 1e-3 for p in ps):
                continue
            hit = all(_seg_dist(p, pts) < TOL_EDGE for p in flat)
            if not hit and gaps is not None and (gap := _edge_gap(flat, *gaps)) is not None:
                hit, ch = True, ch - gap
            if hit:
                if not any(e.IsSame(x) for _, x in matched):
                    matched.append((ch, e))
                seen_specs.add(idx)
                break
    return matched, seen_specs


def _path_tools(o, model: JigModel, pts: np.ndarray, rule: LayerRule) -> list:
    """Khối cắt vát dựng riêng cho 1 nét (nét ngắn hơn cạnh hốc, hoặc OpenCascade không vát được cạnh đó)."""
    c = rule.chamfer or 0.0
    run = chamfer_path(model, pts, rule) if c > 0 else None
    if run is None:
        return []
    pts, normals = run
    T = model.thickness
    z0, dz = (T - rule.offset, -1.0) if rule.side == "F" else (rule.offset, 1.0)
    d = 0.02
    prof = [(-d, z0 - dz * d), (c + d, z0 - dz * d), (-d, z0 + dz * (c + d))]
    ring = _revolved_chamfer(o, pts, normals, prof)
    return [ring] if ring is not None else _chamfer_tools(o, model, pts, normals, prof)


def _cut_each(o, shape, tools, fuzzy: float = 0.0):
    """Trừ từng khối cắt một: cắt cả nhóm một lượt có khi OpenCascade bỏ sót mà không báo. Khối cắt nào làm hỏng khối thì
    đổi dung sai cho riêng nó, vẫn hỏng thì bỏ."""
    out = shape
    try:
        for t in tools:
            out = _bool(o, "BRepAlgoAPI_Cut", [out], [t], fuzzy)
            if fuzzy and not _valid(out):               # trừ tiếp trên khối đã hỏng: OpenCascade có khi treo hẳn
                break
        if _valid(out):
            return out
    except RuntimeError:
        pass
    out = shape
    for t in tools:
        for f in dict.fromkeys((fuzzy, 0.0, 1e-3, 1e-4)):
            try:
                cut = _bool(o, "BRepAlgoAPI_Cut", [out], [t], f)
            except RuntimeError:
                continue
            if _valid(cut):
                out = cut
                break
    return out


def _chamfer_tools(o, model: JigModel, pts: np.ndarray, normals: list, prof) -> list:
    """Khối cắt vát dọc 1 nét, cùng cách hiểu với solid._chamfer_sweep nhưng giữ mặt côn thật:
    đoạn thẳng -> lăng trụ tam giác; cung tròn gốc -> tiết diện quay quanh tâm cung (cung lồi nhỏ hơn C thì dừng ở
    tâm); góc gãy có vật liệu ở phía ngoài -> nón quay quanh đỉnh, không có nó thì hở khe hình nêm giữa 2 khối."""
    from .solid import _circles, _seg_circles
    gp, BB, BP = o["gp"], o["BRepBuilderAPI"], o["BRepPrimAPI"]
    keep = np.r_[True, np.linalg.norm(np.diff(pts, axis=0), axis=1) > 1e-6]
    normals = [n for n, k in zip(normals, keep[1:]) if k]
    pts = pts[keep]
    n = len(normals)
    (back, ztop), (reach, _), (_, zlow) = prof

    def slope(s):                                            # cao độ mặt vát ở khoảng cách s từ mép
        return zlow + (ztop - zlow) * (s - back) / (reach - back)

    def face(at, u, section):
        poly = BB.BRepBuilderAPI_MakePolygon()
        for s, z in section:
            poly.Add(gp.gp_Pnt(float(at[0] + u[0] * s), float(at[1] + u[1] * s), float(z)))
        poly.Close()
        return BB.BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()

    def turn(f, center, ang):
        up = 1.0 if ang > 0 else -1.0
        axis = gp.gp_Ax1(gp.gp_Pnt(float(center[0]), float(center[1]), 0.0), gp.gp_Dir(0.0, 0.0, up))
        if abs(ang) > 2 * np.pi - 1e-6:
            return BP.BRepPrimAPI_MakeRevol(f, axis).Shape()
        return BP.BRepPrimAPI_MakeRevol(f, axis, float(abs(ang))).Shape()

    arcs = _seg_circles(pts, _circles(model))
    tools, runs = [], []                                     # runs: (đoạn đầu, đoạn cuối, pháp tuyến đầu, cuối)
    i = 0
    while i < n:
        nr = normals[i]
        if nr is None:
            i += 1
            continue
        circle = arcs[i]
        if circle is not None:
            c, r = circle[:2], float(circle[2])
            inward = (pts[i] + pts[i + 1]) / 2 @ nr < c @ nr      # vật liệu nằm về phía tâm
            k = i + 1
            while (k < n and normals[k] is not None and arcs[k] is not None and np.allclose(arcs[k], circle)
                   and ((pts[k] + pts[k + 1]) / 2 @ normals[k] < c @ normals[k]) == inward):
                k += 1
            rel = pts[i:k + 1] - c
            ang = np.unwrap(np.arctan2(rel[:, 1], rel[:, 0]))
            sweep = float(ang[-1] - ang[0])
            if (inward or r + back > 0) and abs(sweep) > 1e-6:
                u = rel[0] / np.linalg.norm(rel[0]) * (-1.0 if inward else 1.0)
                v = rel[-1] / np.linalg.norm(rel[-1]) * (-1.0 if inward else 1.0)
                section = prof
                if inward and r < reach + 1e-6:
                    section = [(back, ztop), (r, ztop), (r, slope(r)), (back, zlow)]
                start = c + rel[0] / np.linalg.norm(rel[0]) * r
                tools.append(turn(face(start, u, section), c, sweep))
                runs.append((i, k - 1, u, v))
                i = k
                continue
        a, b = pts[i], pts[i + 1]
        tools.append(BP.BRepPrimAPI_MakePrism(face(a, nr, prof), gp.gp_Vec(float(b[0] - a[0]), float(b[1] - a[1]), 0.0)).Shape())
        runs.append((i, i, nr, nr))
        i += 1

    closed = n > 2 and np.allclose(pts[0], pts[-1])
    pairs = [(p, q) for p, q in zip(runs, runs[1:]) if p[1] + 1 == q[0]]
    if closed and len(runs) > 1 and runs[0][0] == 0 and runs[-1][1] == n - 1:
        pairs.append((runs[-1], runs[0]))
    for (_, i, _, n1), (j, _, n2, _) in pairs:
        t1, t2 = pts[i + 1] - pts[i], pts[j + 1] - pts[j]
        opening = (n2 - n1) @ (t1 / np.linalg.norm(t1) + t2 / np.linalg.norm(t2)) > 0
        ang = float(np.arctan2(n1[0] * n2[1] - n1[1] * n2[0], n1 @ n2))
        if opening and abs(ang) > 1e-3:
            tools.append(turn(face(pts[i + 1], n1, [(0.0, ztop), (reach, ztop), (0.0, slope(0.0))]), pts[i + 1], ang))
    return tools


def _revolved_chamfer(o, pts: np.ndarray, normals: list, prof):
    """Nét vát là đường tròn trọn: 1 vành nón tròn xoay. Cắt lần lượt hàng chục lăng trụ chồng nhau dọc các dây
    cung thì OpenCascade cho khối rỗng."""
    if len(pts) < 12 or not np.allclose(pts[0], pts[-1]) or any(n is None for n in normals):
        return None
    center = (pts[:-1].max(axis=0) + pts[:-1].min(axis=0)) / 2
    radii = np.linalg.norm(pts - center, axis=1)
    R = float(radii.mean())
    if np.abs(radii - R).max() > 0.01:
        return None
    out = 1.0 if float(np.dot(normals[0], (pts[0] + pts[1]) / 2 - center)) > 0 else -1.0     # phía vật liệu
    if min(R + out * s for s, _ in prof) <= 0:
        return None
    gp, BB, BP = o["gp"], o["BRepBuilderAPI"], o["BRepPrimAPI"]
    poly = BB.BRepBuilderAPI_MakePolygon()
    for s, z in prof:
        poly.Add(gp.gp_Pnt(float(center[0]) + R + out * s, float(center[1]), float(z)))
    poly.Close()
    face = BB.BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    axis = gp.gp_Ax1(gp.gp_Pnt(float(center[0]), float(center[1]), 0.0), gp.gp_Dir(0.0, 0.0, 1.0))
    return BP.BRepPrimAPI_MakeRevol(face, axis).Shape()


def _valid(shape) -> bool:
    """Khối hợp lệ và có thật: phép trừ hỏng có khi trả về khối rỗng mà OpenCascade vẫn coi là hợp lệ."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    return (shape is not None and not shape.IsNull() and TopExp_Explorer(shape, TopAbs_SOLID).More()
            and BRepCheck_Analyzer(shape).IsValid())


def _sound(before: float, shape, most: float) -> bool:
    """Khối sau khi vát còn dùng được: hợp lệ và mất không quá `most` mm³ (OpenCascade báo IsDone cả khi khối đã hỏng;
    khối hỏng mà đem ghi file thì có khi sập cả chương trình)."""
    return _valid(shape) and before - most <= shape_volume(shape) <= before + 1e-3


def _from_mesh(model: JigModel):
    """Khối B-rep dựng từ khối lưới của solid.py (có cả dao V, chữ khắc): dùng khi OpenCascade dựng khối chính xác bị sai."""
    from .solid import build_solid
    from .step_mesh import round_shape
    from .step_surfaces import arc_centers
    try:
        v, t, _ = build_solid(model, coarse=0.05)
        solid = round_shape(v, t, arc_centers(model))
        return solid if _valid(solid) else None
    except Exception:
        logging.getLogger("jig2d3d").warning("Không dựng được khối thay thế từ lưới.", exc_info=True)
        return None


def _cut_one_by_one(o, blank, tools, shape, spots, ref, done: bool = True):
    """Trừ lại từng khối cắt một, đổi dung sai nếu vẫn sai. -> (khối ít sai nhất, các chỗ còn sai)."""
    for fuzzy in (0.0, 1e-3, 1e-4):
        again = blank
        try:
            for t in tools:
                again = _bool(o, "BRepAlgoAPI_Cut", [again], [t], fuzzy)
            again = _unify(again)
            left = ref.compare(again, done) if _valid(again) else None
        except Exception:
            left = None
        if left is not None and score(left) < score(spots):
            shape, spots = again, left
        if not spots:
            break
    return shape, spots


def _near_spots(spec, spots, at) -> bool:
    """Nét vát này có thể gây ra 1 trong các chỗ sai không."""
    pts, z0, c, rule, _ = spec
    line = LineString(np.asarray(pts, float) - at)
    lo, hi = (z0 - c, z0) if rule.side == "F" else (z0, z0 + c)
    return any(lo - 0.01 <= s.z <= hi + 0.01 and line.distance(box(*s.bounds)) <= c + 0.5 for s in spots)


def _mend_chamfers(o, model: JigModel, milled, shape, specs, spots, ref):
    """Sửa các chỗ mặt vát khác hình 3D. -> (khối, các chỗ còn sai).
    Bị lẹm: bỏ lệnh vát của OpenCascade ở các nét gần đó, cắt bằng khối riêng.
    Còn thừa: cắt thêm lần nữa ở đúng các nét gần đó (khối cắt nằm trọn trong phần đáng lẽ phải mất nên cắt lại không bao giờ
    lẹm). Vẫn sót thì làm lại, trừ trọn cả nét trong 1 lượt: trừ lần lượt quanh 1 vòng, OpenCascade hay bỏ sót khối khép vòng.
    Cuối cùng mới đổi dung sai."""
    at = np.asarray(o["at"], float)
    over = {i for i, sp in enumerate(specs) if _near_spots(sp, [s for s in spots if not s.extra], at)}
    if over:
        again, _, _ = _apply_chamfers(o, model, milled, specs, ref, plain=over)
        left = ref.compare(again)
        if left is not None and score(left) < score(spots):
            shape, spots = again, left
    for fuzzy in (0.0, None, 1e-3, 1e-4):                    # None: trừ trọn cả nét trong 1 lượt
        extra = [s for s in spots if s.extra]
        if not extra:
            break
        redo = {i for i, sp in enumerate(specs) if _near_spots(sp, extra, at)}
        if fuzzy is None:
            again, _, _ = _apply_chamfers(o, model, milled, specs, ref, plain=over | redo, at_once=redo)
        else:
            again = shape
            for i in sorted(redo):
                try:
                    again = _cut_each(o, again, _path_tools(o, model, specs[i][0], specs[i][3]), fuzzy)
                except Exception:
                    logging.getLogger("jig2d3d").warning("Cắt lại mặt vát lỗi.", exc_info=True)
        left = ref.compare(again) if _valid(again) else None
        if left is not None and score(left) < score(spots):
            shape, spots = again, left
    return shape, spots


def _chamfer_specs(model: JigModel) -> list[tuple]:
    """[(đường 2D, z mép, C, quy tắc đã biết độ sâu mép, khoảng lệch từng đoạn)] của mọi nét vát."""
    T = model.thickness
    specs = []   # (đường 2D, z mép, C, LayerRule đã giải offset, khoảng lệch từng đoạn)
    for n, r in model.chamfer_rules():
        if not r.chamfer:
            continue
        for pts in model.open_paths.get(n, []):
            pr = path_rule(model, pts, r)
            if pr is None:
                continue
            specs.append((pts, T - pr.offset if pr.side == "F" else pr.offset, pr.chamfer, pr,
                          _near_gaps(model, pts, pr)))
    for n in model.layers_of("DAO"):
        r = model.rule(n)
        if not r.chamfer:
            continue
        rr = LayerRule("VAT", chamfer=r.chamfer, side=r.side)
        for p in model.polys.get(n, []):
            pts = np.array(p.exterior.coords)
            pr = path_rule(model, pts, rr)
            if pr is None:
                continue
            specs.append((pts, T - pr.offset if pr.side == "F" else pr.offset, pr.chamfer, pr,
                          _near_gaps(model, pts, pr)))
    return specs


def _apply_chamfers(o, model: JigModel, shape, specs, ref, plain=(), at_once=()):
    """Vát mọi nét `specs`. -> (khối, số cạnh đã vát, số nhóm cạnh hỏng). plain: số thứ tự các nét không dùng lệnh vát của
    OpenCascade mà cắt bằng khối riêng; at_once: trong đó, các nét trừ trọn cả nét trong 1 lượt. Người gọi soi lại kết quả (step_check) rồi sửa chỗ sai (_mend_chamfers)."""
    whole = shape_volume(shape)
    most = 1.3 * ref.chamfered + 1.0 if ref else 0.5 * whole
    # nét chạy qua cả mép thấp hơn (bậc nông): lệnh vát của OpenCascade chỉ làm được phần mép đúng độ sâu
    plain = {*plain, *(i for i, sp in enumerate(specs) if has_lower_edge(model, sp[0], sp[3]))}
    matched, seen = _match_edges(o, shape, specs, only={i for i in range(len(specs)) if i not in plain})
    n_ok = n_fail = 0
    if matched:
        # gộp mọi cỡ vát vào CÙNG 1 lần Build để các cạnh kề có cỡ vát khác nhau vẫn giữ đúng liên kết topology
        try:
            mk = o["BRepFilletAPI"].BRepFilletAPI_MakeChamfer(shape)
            for ch, e in matched:
                mk.Add(float(ch), e)
            mk.Build()
            done = mk.IsDone() and _sound(whole, mk.Shape(), most)
        except Exception:
            done = False
        if done:
            shape, n_ok = mk.Shape(), len(matched)
        else:
            seen = set()                        # 1 cạnh không vát được là hỏng cả lệnh: cắt mọi nét bằng khối riêng
    tools = []
    for idx, (pts, _, _, pr, _) in enumerate(specs):
        if idx in seen:
            continue
        try:
            own = _path_tools(o, model, pts, pr)
        except Exception:
            logging.getLogger("jig2d3d").warning("Không dựng được khối cắt vát.", exc_info=True)
            own = []
        n_fail += not own
        n_ok += len(own)
        if own and idx in at_once:
            try:
                cut = _bool(o, "BRepAlgoAPI_Cut", [shape], own)
            except RuntimeError:
                cut = None
            if _valid(cut):
                shape = cut
                continue
        tools += own
    if tools:
        cut = shape
        try:
            for group in _apart(tools):
                cut = _bool(o, "BRepAlgoAPI_Cut", [cut], group)
        except Exception:
            cut = None
        shape = cut if _valid(cut) else _cut_each(o, shape, tools)
    return shape, n_ok, n_fail


def quantity_color(rgb):
    from OCP.Quantity import Quantity_Color, Quantity_TypeOfColor
    return Quantity_Color(*(v / 255 for v in rgb), Quantity_TypeOfColor.Quantity_TOC_sRGB)


class StepNames:
    """Tên chi tiết trong STEP ghi bằng OpenCascade.

    Đưa thẳng tên tiếng Trung / Việt cho OpenCascade thì vỡ: str Python bị mã hoá UTF-8 hai lần, và tên
    dài bị ngắt dòng ngay giữa 1 ký tự. Nên OpenCascade chỉ nhận tên giữ chỗ ASCII ngắn; ghi file xong
    mới thay bằng tên thật mã hoá \\X2\\ (cùng kiểu với bộ ghi của step_mesh)."""

    def __init__(self):
        self._names: list[str] = []

    def __call__(self, name: str):
        from OCP.TCollection import TCollection_ExtendedString
        self._names.append(name)
        return TCollection_ExtendedString(f"__J{len(self._names) - 1}__")

    def write(self, doc, path: str):
        from OCP.STEPCAFControl import STEPCAFControl_Writer

        from .safe_file import check_writable
        from .step_mesh import _text
        check_writable(path)          # đang mở ở CAD: OpenCascade chỉ báo "thất bại", không nói vì sao
        o = _occ()
        w = STEPCAFControl_Writer()
        w.Transfer(doc, o["STEPControl"].STEPControl_AsIs)
        if w.Write(path) != o["IFSelect"].IFSelect_RetDone:
            raise RuntimeError("Ghi file STEP thất bại")
        with open(path, "rb") as fh:
            data = fh.read()
        data = re.sub(rb"__J(\d+)__", lambda m: _text(self._names[int(m[1])]).encode("ascii"), data)
        with open(path, "wb") as fh:
            fh.write(data)


def save_step(path: str, shape, name: str = "JIG"):
    save_step_colored(path, shape, name, None)


def save_step_colored(path: str, shape, name: str, rgb):
    """Ghi STEP 1 chi tiết có tên (XCAF); có rgb thì kèm màu để phần mềm CAD mở ra đúng màu đã chọn."""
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
    names = StepNames()
    _fn(TDataStd_Name, "Set")(label, names(name))
    if rgb:
        colors = _fn(XCAFDoc_DocumentTool, "ColorTool")(doc.Main())
        colors.SetColor(label, quantity_color(rgb), XCAFDoc_ColorType.XCAFDoc_ColorSurf)
    names.write(doc, path)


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
