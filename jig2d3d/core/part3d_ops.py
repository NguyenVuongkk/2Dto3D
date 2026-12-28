"""Phép dựng của từng loại bước trong Thiết kế 3D (đùn, xoay, lỗ, bo / vát, vỏ mỏng, vát nghiêng, các phép lặp). Nhận Feature và khối
trước đó (`Body`), không biết gì về cây lệnh. Kết quả OpenCascade nào không soát được bằng phép hợp / trừ thì soát riêng ở đây."""
from __future__ import annotations

import math

import numpy as np

from . import part3d_hole as ph
from . import sketch_geo as sk
from .part3d_geom import (LOG, EdgeRef, Frame, Plane, circle_of, corners, faces_of, find_edges, find_face, flat_of, outward, resolve,
                          shape_edges, shape_faces, spot_at, transformed, volume)
from .sketch_geo import SketchError

EXTRUDE, REVOLVE, FILLET, CHAMFER = "extrude", "revolve", "fillet", "chamfer"
HOLE, SHELL, DRAFT = "hole", "shell", "draft"
LINEAR, CIRCULAR, MIRROR = "pattern_l", "pattern_c", "mirror"
BLIND, MID, THROUGH, BOTH, UPTO = "blind", "mid", "through", "both", "upto"
AXIS = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}
MISS = "Vết cắt không chạm vào khối. Hãy bấm Đảo chiều."


# ------------------------------------------------------------------ đùn
def span(f, frame: Frame, body, reach=()) -> tuple:
    """(đầu, cuối, mặt chặn nghiêng | None) của khối đùn, đo dọc pháp tuyến từ mặt vẽ. reach = điểm 3D trên biên dạng (Up To Surface)."""
    s = (-1.0 if f.cut else 1.0) * (-1.0 if f.flip else 1.0)
    w = corners(body.box) @ frame.n - frame.d if body.box is not None else None
    if w is None and THROUGH in (f.end, f.end2) or w is None and f.end == BOTH:
        raise SketchError("Chưa có khối để cắt.")
    if f.end == BOTH:
        return float(w.min()) - 1, float(w.max()) + 1, None
    stop = None
    if f.end == UPTO:
        far, stop = _upto(f, frame, body, reach)
        s = math.copysign(1.0, far)
    elif f.end == THROUGH:
        far = float(w.max()) + 1 if s > 0 else float(w.min()) - 1
        if far * s <= 1 and not f.end2:
            raise SketchError(MISS)
        far = s * max(far * s, 1.0)
    else:
        if not f.depth > 1e-6:
            raise SketchError("Chiều sâu phải lớn hơn 0.")
        if f.end == MID:
            return -s * f.depth / 2, s * f.depth / 2, None
        far = s * f.depth
    near = 0.0
    if f.end2 == THROUGH:
        near = float(w.min()) - 1 if s > 0 else float(w.max()) + 1
        near = -s * max(-near * s, 0.0)
    elif f.end2:
        if not f.depth2 > 1e-6:
            raise SketchError("Chiều sâu phải lớn hơn 0.")
        near = -s * f.depth2
    return near, far, stop


def _upto(f, frame: Frame, body, reach) -> tuple:
    if f.upto is None:
        raise SketchError("Bấm vào mặt phẳng hoặc điểm cần đùn tới.")
    if not isinstance(f.upto, Plane):
        far, stop = float(spot_at(f.upto, body) @ frame.n) - frame.d, None
    else:
        to = resolve(f.upto, body.planes)
        k = float(to.n @ frame.n)
        if abs(k) < 1e-6:
            raise SketchError("Mặt đích vuông góc với mặt vẽ nên không đùn tới được.")
        if abs(k) > 1 - 1e-9:
            far, stop = to.d * math.copysign(1, k) - frame.d, None
        else:
            h = (to.d - np.atleast_2d(reach) @ to.n) / k
            if h.min() < -1e-6 and h.max() > 1e-6:
                raise SketchError("Mặt đích cắt ngang biên dạng nên không đùn tới được.")
            far, stop = float(h[np.argmax(np.abs(h))]), to
            far += math.copysign(1.0, far)
    if abs(far) < 1e-6:
        raise SketchError("Mặt hoặc điểm đích nằm ngay trên mặt vẽ.")
    return far, stop


def axis_line(f, s):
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


def _placed(faces, frame: Frame, lift: float) -> list:
    m = np.eye(4)
    m[:3, :3] = np.column_stack((frame.x, frame.y, frame.n))
    m[:3, 3] = frame.o + frame.n * lift
    return [transformed(x, m) for x in faces]


def extrude_tools(f, prof, frame: Frame, body) -> list:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Vec
    faces = prof.faces(f.picks)
    rings = [np.array(prof.regions[k].poly.exterior.coords) for k in prof.chosen(f.picks)]
    lo, hi, stop = span(f, frame, body, frame.to3d(np.vstack(rings)))
    v = gp_Vec(*map(float, frame.n * (hi - lo)))
    out = [outward(BRepPrimAPI_MakePrism(x, v).Shape()) for x in _placed(faces, frame, lo)]
    if stop is not None:
        from .step import _bool, _occ
        wall = _beyond(stop, frame.o + frame.n * hi, np.vstack([frame.to3d(r, h) for r in rings for h in (lo, hi)]))
        out = [_bool(_occ(), "BRepAlgoAPI_Cut", [x], [wall]) for x in out]
    return out


def _beyond(at: Frame, p, pts):
    """Khối hộp nằm sát mặt `at`, về phía điểm p, trùm hết các điểm pts."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec
    side = math.copysign(1.0, float(at.n @ p) - at.d)
    q = at.to2d(pts)
    (x0, y0), (x1, y1) = q.min(axis=0) - 10, q.max(axis=0) + 10
    poly = BRepBuilderAPI_MakePolygon()
    for c in at.to3d([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]):
        poly.Add(gp_Pnt(*map(float, c)))
    poly.Close()
    deep = float(np.abs(pts @ at.n - at.d).max()) + 10
    return outward(BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(poly.Wire(), True).Face(), gp_Vec(*map(float, at.n * side * deep))).Shape())


def revolve_tools(f, s, prof, frame: Frame) -> list:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt
    faces = prof.faces(f.picks)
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
    ax = gp_Ax1(gp_Pnt(*map(float, a)), gp_Dir(*map(float, (b - a) * (-1 if f.flip else 1))))
    turn = () if f.angle >= 360 else (math.radians(f.angle),)
    return [outward(BRepPrimAPI_MakeRevol(x, ax, *turn).Shape()) for x in _placed(faces, frame, 0.0)]


def sketch_marks(f, s, frame: Frame) -> tuple[dict, dict]:
    """(mặt phẳng, mặt trụ) do từng nét của sketch sinh ra khi đùn / xoay."""
    flat, tube = {}, {}
    if f.kind == EXTRUDE:
        for i, (c, aux) in enumerate(s.curves):
            if aux:
                continue
            key = (f.id, f"s{i}")
            if c[0] == "L":
                dx, dy = c[2][0] - c[1][0], c[2][1] - c[1][1]
                size = math.hypot(dx, dy)
                if size > 1e-9:
                    n = (frame.x * dy - frame.y * dx) / size
                    flat[key] = (tuple(map(float, n)), float(n @ frame.to3d(c[1])[0]))
            else:
                tube[key] = (frame.to3d(c[1])[0], frame.n, float(c[2]))
        return flat, tube
    p, q = axis_line(f, s)
    d = sk.unit(sk.sub(q, p))
    at, way = frame.to3d(p)[0], frame.x * d[0] + frame.y * d[1]
    flat[f.id, "start"] = (tuple(map(float, frame.n)), frame.d)
    for i, (c, aux) in enumerate(s.curves):
        if aux or c[0] != "L" or sk.dist(c[1], c[2]) < 1e-9:
            continue
        t = sk.unit(sk.sub(c[2], c[1]))
        if abs(sk.dot(t, d)) < 1e-9:
            flat[f.id, f"s{i}"] = (tuple(map(float, way)), float(way @ frame.to3d(c[1])[0]))
        elif abs(sk.cross(t, d)) < 1e-9 and abs(sk.cross(sk.sub(c[1], p), d)) > 1e-6:
            tube[f.id, f"s{i}"] = (at, way, abs(sk.cross(sk.sub(c[1], p), d)))
    return flat, tube


# ------------------------------------------------------------------ lỗ
def hole_frame(f, body) -> Frame:
    """Hệ trục mặt đặt lỗ; lỗ khoan ngược chiều n."""
    if f.sketch:
        if f.sketch not in body.sketches:
            raise SketchError("Không tìm thấy sketch của bước này.")
        frame = body.sketches[f.sketch][1]
    elif f.plane is not None:
        frame = resolve(f.plane, body.planes)
    else:
        raise SketchError("Bấm lên 1 mặt phẳng để đặt lỗ.")
    return frame


def hole_spots(f, body) -> list:
    """Tâm các lỗ trên mặt đặt."""
    if not f.sketch:
        return list(f.spots)
    out: list = []
    for c, _ in body.sketches[f.sketch][0].curves if f.sketch in body.sketches else ():
        if c[0] == "C" and all(sk.dist(c[1], p) > 1e-4 for p in out):
            out.append(c[1])
    return out


def hole_matrices(f, body) -> tuple[list, float, bool]:
    """(ma trận đặt từng lỗ, chiều sâu, không xuyên?)."""
    frame, spots = hole_frame(f, body), hole_spots(f, body)
    if body.box is None:
        raise SketchError("Chưa có khối để cắt.")
    if not spots:
        raise SketchError("Sketch này không có đường tròn nào để lấy tâm lỗ." if f.sketch else "Bấm lên mặt để đặt tâm lỗ.")
    s = -1.0 if f.flip else 1.0                             # khoan theo −n·s
    depth, blind = f.depth, f.end != THROUGH
    if not blind:
        w = (corners(body.box) @ frame.n - frame.d) * s
        depth = 1.0 - float(w.min())
        if depth <= 1.0 + 1e-6:
            raise SketchError(MISS)
    r = np.column_stack((frame.x, frame.y * s, frame.n * s))
    out = []
    for p in spots:
        m = np.eye(4)
        m[:3, :3], m[:3, 3] = r, frame.to3d(p)[0]
        out.append(m)
    return out, depth, blind


def hole_marks(f, body) -> tuple[dict, dict]:
    ms, depth, blind = hole_matrices(f, body)
    n = ms[0][:3, 2]
    top = float(n @ ms[0][:3, 3])
    flat, tube = {}, {}
    if blind and not f.hole.tip:
        flat[f.id, "end"] = (tuple(map(float, n)), top - depth)
    if f.hole.kind == ph.CBORE:
        flat[f.id, "head"] = (tuple(map(float, n)), top - f.hole.head_depth)
    for i, m in enumerate(ms):
        tube[f.id, f"h{i}"] = (m[:3, 3].copy(), n.copy(), f.hole.dia / 2)
        if f.hole.kind == ph.CBORE:
            tube[f.id, f"c{i}"] = (m[:3, 3].copy(), n.copy(), f.hole.head_dia / 2)
    return flat, tube


# ------------------------------------------------------------------ bo góc, vát mép
def dress(f, body):
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet

    from .step import _valid
    if body.shape is None:
        raise SketchError("Chưa có khối để bo / vát.")
    if not f.edges:
        raise SketchError("Chọn ít nhất 1 cạnh.")
    if not f.size > 1e-6 or (f.two and not f.size2 > 1e-6):
        raise SketchError("Kích thước bo / vát phải lớn hơn 0.")
    fail = SketchError("Không bo được với bán kính này. Hãy giảm bán kính hoặc bỏ bớt cạnh." if f.kind == FILLET else
                       "Không vát được với kích thước này. Hãy giảm kích thước hoặc bỏ bớt cạnh.")
    if f.kind == CHAMFER and not f.two and not 0 < f.slope < 90:
        raise SketchError("Góc vát phải lớn hơn 0 và nhỏ hơn 90°.")
    other = f.size2 if f.two else f.size * math.tan(math.radians(f.slope)) if f.kind == CHAMFER else f.size
    edges = find_edges(body.shape, f.edges, body)
    try:
        if f.kind == FILLET:
            mk = BRepFilletAPI_MakeFillet(body.shape)
            for e, _, _ in edges:
                mk.Add(float(f.size), e)
        else:
            mk = BRepFilletAPI_MakeChamfer(body.shape)
            for e, _, _ in edges:
                if abs(other - f.size) < 1e-9:
                    mk.Add(float(f.size), e)
                else:
                    mk.Add(float(f.size), float(other), e, faces_of(body.shape, e)[-1 if f.flip else 0])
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
    most = sum(n for _, _, n in shape_edges(body.shape)) * f.size * max(f.size, other)
    if not _valid(got) or not 1e-9 < abs(volume(got) - body.volume) <= most:
        raise fail
    return got


# ------------------------------------------------------------------ vỏ mỏng, vát nghiêng
def shell(f, body):
    from OCP.BRepOffset import BRepOffset_Mode
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
    from OCP.GeomAbs import GeomAbs_JoinType

    from .step import _bool, _list, _occ, _valid
    if body.shape is None:
        raise SketchError("Chưa có khối để làm vỏ mỏng.")
    if not f.faces:
        raise SketchError("Bấm vào mặt cần bỏ (mặt để hở).")
    if not f.size > 1e-6:
        raise SketchError("Bề dày phải lớn hơn 0.")
    fail = SketchError("Không làm vỏ mỏng được với bề dày này. Hãy giảm bề dày hoặc chọn mặt khác.")
    faces = [find_face(body.shape, x, body) for x in f.faces]
    o = _occ()
    try:
        mk = BRepOffsetAPI_MakeThickSolid()
        mk.MakeThickSolidByJoin(body.shape, _list(o, faces), float(f.size if f.flip else -f.size), 1e-4,
                                BRepOffset_Mode.BRepOffset_Skin, False, False, GeomAbs_JoinType.GeomAbs_Intersection)
        if not mk.IsDone():
            raise fail
        got = outward(mk.Shape())
        if not _valid(got):
            raise fail
        both, new = volume(_bool(o, "BRepAlgoAPI_Common", [body.shape], [got])), volume(got)
    except SketchError:
        raise
    except Exception as e:
        LOG.info("Shell lỗi: %s", e)
        raise fail from e
    # vỏ vào trong nằm gọn trong khối cũ, vỏ ra ngoài nằm hẳn ngoài khối cũ
    if abs(both - (0.0 if f.flip else new)) > 1e-4 * body.volume or new < 1e-6 or (not f.flip and new >= body.volume - 1e-6):
        raise fail
    _check_walls(got, faces, body.shape, f.size, f.flip, fail)
    return got


def _check_walls(got, opened, old, size: float, out: bool, fail):
    """Mỗi mặt phẳng còn lại của khối cũ phải có 1 mặt song song cách đúng bề dày."""
    have = [x for x in (flat_of(y) for y in shape_faces(got)) if x is not None]
    n, d = np.array([x[0] for x in have]), np.array([x[1] for x in have])
    for face in shape_faces(old):
        flat = flat_of(face)
        if flat is None or any(face.IsSame(x) for x in opened):
            continue
        k = n @ flat[0]
        ok = (k > 1 - 1e-6) & (np.abs(d - flat[1] - size) < 1e-3) if out else (k < -1 + 1e-6) & (np.abs(d + flat[1] - size) < 1e-3)
        if not ok.any():
            raise fail


def draft(f, body):
    """Nghiêng các mặt đã chọn quanh giao tuyến của chúng với mặt chuẩn `f.plane`."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_DraftAngle
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

    from .step import _valid
    if body.shape is None:
        raise SketchError("Chưa có khối để vát nghiêng.")
    if f.plane is None:
        raise SketchError("Chọn mặt chuẩn (mặt giữ nguyên kích thước).")
    if not f.faces:
        raise SketchError("Chọn ít nhất 1 mặt cần vát nghiêng.")
    if not 0 < f.slope < 45:
        raise SketchError("Góc nghiêng phải lớn hơn 0 và nhỏ hơn 45°.")
    fail = SketchError("Không vát nghiêng được các mặt này. Hãy giảm góc hoặc chọn mặt khác.")
    base = resolve(f.plane, body.planes)
    n, a = gp_Dir(*map(float, base.n)), math.radians(f.slope) * (-1 if f.flip else 1)
    try:
        mk = BRepOffsetAPI_DraftAngle(body.shape)
        for x in f.faces:
            face = find_face(body.shape, x, body)
            if abs(flat_of(face)[0] @ base.n) > 0.5:
                raise SketchError("Mặt vát nghiêng phải đứng so với mặt chuẩn.")
            mk.Add(face, n, a, gp_Pln(gp_Pnt(*map(float, base.o)), n), True)
            if not mk.AddDone():
                raise fail
        mk.Build()
        if not mk.IsDone():
            raise fail
        got = outward(mk.Shape())
    except SketchError:
        raise
    except Exception as e:
        LOG.info("Draft lỗi: %s", e)
        raise fail from e
    if not _valid(got) or not abs(volume(got) - body.volume) > 1e-9 or volume(got) < 1e-6:
        raise fail
    for x in f.faces:                                       # mặt đã chọn phải nghiêng đúng góc
        old = resolve(x.plane, body.planes).n
        if not any(p is not None and p[0] @ old > 0.5 and abs(abs(p[0] @ base.n) - math.sin(abs(a))) < 1e-6
                   for p in map(flat_of, shape_faces(got))):
            raise fail
    return got


# ------------------------------------------------------------------ hướng, trục, phép lặp
def way_of(way, body) -> tuple[np.ndarray, np.ndarray]:
    """(điểm, hướng đơn vị) của trục toạ độ, cạnh thẳng, hoặc trục của cạnh tròn."""
    if isinstance(way, str):
        return np.zeros(3), np.array(AXIS[way])
    if not isinstance(way, EdgeRef):
        raise SketchError("Chọn hướng / trục: bấm vào 1 cạnh, hoặc chọn trục X / Y / Z.")
    edge, pts, _ = find_edges(body.shape, (way,), body)[0]
    c = circle_of(edge)
    if c is not None:
        at, d = c[0], c[1]
    else:
        a, m, b = np.array(pts)
        if np.linalg.norm(np.cross(m - a, b - a)) > 1e-6 * max(1.0, np.linalg.norm(b - a) ** 2):
            raise SketchError("Chọn cạnh thẳng hoặc cạnh tròn.")
        at, d = a, (b - a) / np.linalg.norm(b - a)
    k = int(np.argmax(np.abs(d) > 0.3))                     # chiều cố định, không theo chiều OpenCascade trả về
    return at, d * math.copysign(1.0, d[k])


def turn(at, d, a: float) -> np.ndarray:
    """Ma trận xoay góc a quanh trục (at, d)."""
    x, y, z = d
    c, s = math.cos(a), math.sin(a)
    k = np.array(((0, -z, y), (z, 0, -x), (-y, x, 0)))
    m = np.eye(4)
    m[:3, :3] = np.eye(3) * c + s * k + (1 - c) * np.outer(d, d)
    m[:3, 3] = at - m[:3, :3] @ at
    return m


def _count(n) -> int:
    if not 1 <= n <= 1000:
        raise SketchError("Số lượng phải từ 1 đến 1000.")
    return int(n)


def copies(f, body) -> list:
    """[((i, j), ma trận)] của mọi bản sao, không kể bản gốc (0, 0)."""
    if f.kind == MIRROR:
        if f.plane is None:
            raise SketchError("Chọn mặt đối xứng.")
        p = resolve(f.plane, body.planes)
        m = np.eye(4)
        m[:3, :3] -= 2 * np.outer(p.n, p.n)
        m[:3, 3] = 2 * p.d * p.n
        return [((1, 0), m)]
    n = _count(f.counts[0])
    if f.kind == CIRCULAR:
        at, d = way_of(f.ways[0], body)
        a = f.angle
        if not 0 < abs(a) <= 360:
            raise SketchError("Góc xoay phải lớn hơn 0 và không quá 360°.")
        if f.even:
            a = a / n if a >= 360 else a / max(n - 1, 1)
        if abs(a) * (n - 1) > 360 - 1e-6:
            raise SketchError("Các bản sao đi quá 1 vòng nên chồng lên nhau. Hãy giảm góc hoặc số lượng.")
        a = math.radians(-a if f.flip else a)
        out = [((i, 0), turn(at, d, a * i)) for i in range(1, n)]
    else:
        m2 = _count(f.counts[1]) if f.ways[1] is not None else 1
        steps = [np.zeros(3), np.zeros(3)]
        for k in range(2 if m2 > 1 else 1):
            if not f.steps[k] > 1e-6:
                raise SketchError("Khoảng cách giữa các bản sao phải lớn hơn 0.")
            steps[k] = way_of(f.ways[k], body)[1] * f.steps[k] * (-1 if f.backs[k] else 1)
        if n * m2 > 1000:
            raise SketchError("Số lượng phải từ 1 đến 1000.")
        if m2 > 1 and np.linalg.norm(np.cross(steps[0], steps[1])) < 1e-9 * np.linalg.norm(steps[0]) * np.linalg.norm(steps[1]):
            raise SketchError("Hai hướng lặp phải khác nhau.")
        out = []
        for j in range(m2):
            for i in range(n):
                if i or j:
                    m = np.eye(4)
                    m[:3, 3] = steps[0] * i + steps[1] * j
                    out.append(((i, j), m))
    if not out:
        raise SketchError("Số lượng phải từ 2 trở lên.")
    return out


def moved_marks(m: np.ndarray, planes: dict, axes: dict, name) -> tuple[dict, dict]:
    """Các mặt đã ghi sau khi qua phép dời; name(khoá cũ) -> khoá mới."""
    r, t = m[:3, :3], m[:3, 3]
    flat = {}
    for k, (n, d) in planes.items():
        v = r @ np.asarray(n)
        flat[name(k)] = (tuple(map(float, v)), float(v @ (r @ (np.asarray(n) * d) + t)))
    return flat, {name(k): (r @ c + t, r @ a, x) for k, (c, a, x) in axes.items()}
