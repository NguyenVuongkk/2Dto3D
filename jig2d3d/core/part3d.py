"""Linh kiện thiết kế 3D kiểu SolidWorks: cây lệnh gồm sketch, mặt tham chiếu và các bước dựng khối.

`Part.items` là danh sách theo thứ tự làm (`Sketch`, `RefPlane` hoặc `Feature`), không đổi được: sửa là tạo danh sách mới, nên hoàn tác
chỉ cần giữ danh sách cũ. `build(items)` dựng lần lượt từng bước và nhớ kết quả theo đoạn đầu danh sách, sửa bước cuối không phải
dựng lại các bước trước. Bước lỗi thì giữ khối của bước trước và ghi lỗi vào `Body.errors`.

Gốc toạ độ: gốc của sketch luôn là hình chiếu vuông góc của gốc linh kiện lên mặt vẽ, như SolidWorks. Z hướng lên.
Bám theo bước trước, chọn / tìm lại cạnh và mặt: `part3d_geom.py`. Phép dựng từng loại bước: `part3d_ops.py`; vùng kín của sketch:
`part3d_profile.py`; cỡ lỗ tiêu chuẩn: `part3d_hole.py`.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, is_dataclass, replace
from functools import lru_cache

import numpy as np

from . import part3d_hole as ph
from . import part3d_ops as ops
from .part3d_geom import (FAIL, LOG, EdgeRef, FaceRef, Frame, Plane, Spot, View, box_of, combine, corners, edge_ref, face_ref,
                          find_edges, find_face, flat_of, link_plane, outward, resolve, shape_edges, shape_faces, spot, spot_at,
                          tessellate, transformed, vertex, volume)
from .part3d_hole import Hole
from .part3d_ops import (BLIND, BOTH, CHAMFER, CIRCULAR, DRAFT, EXTRUDE, FILLET, HOLE, LINEAR, MID, MIRROR, REVOLVE, SHELL, THROUGH,
                         UPTO, axis_line)
from .part3d_profile import Profile, profile
from .safe_file import write_json
from .sketch_geo import SketchError

__all__ = ["BLIND", "BOTH", "FAIL", "MID", "THROUGH", "UPTO", "axis_line", "ops", "EdgeRef", "FaceRef", "Hole", "Profile", "Spot", "View", "edge_ref", "face_ref",
           "find_edges", "find_face", "link_plane", "shape_edges", "spot", "spot_at"]
SUFFIX = ".jpart"
FORMAT = 2
BASE = {"TOP": (0.0, 0.0, 1.0), "FRONT": (0.0, -1.0, 0.0), "RIGHT": (1.0, 0.0, 0.0)}      # pháp tuyến 3 mặt gốc
PATTERNS = (LINEAR, CIRCULAR, MIRROR)
_corners, _volume = corners, volume


# ------------------------------------------------------------------ dữ liệu
@dataclass(frozen=True)
class Sketch:
    id: str
    name: str
    plane: Plane
    curves: tuple = ()                      # ((nét, là nét phụ), …)
    visible: bool = True
    rules: tuple = ()                       # ràng buộc và kích thước (`sketch_rules.Rule`)

    icon = "d3_sketch"


@dataclass(frozen=True)
class RefPlane:
    """Mặt tham chiếu. kind: 'offset' cách mặt `base` 1 khoảng dist; 'angle' chứa cạnh / trục `edge` và nghiêng góc angle so với `base`;
    'mid' nằm giữa `base` và `other`."""
    id: str
    name: str
    base: Plane | None = None
    kind: str = "offset"
    dist: float = 10.0
    angle: float = 45.0
    flip: bool = False
    edge: EdgeRef | str | None = None       # cạnh thẳng, hoặc trục 'X' / 'Y' / 'Z' qua gốc
    other: Plane | None = None
    visible: bool = True

    icon, sketch, cut, off = "d3_refplane", "", False, False        # đọc chung kiểu với Feature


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
    size: float = 1.0                       # bán kính bo / cạnh vát / bề dày vỏ
    slope: float = 45.0                     # góc vát / góc nghiêng
    off: bool = False                       # tạm tắt bước này
    end2: str = ""                          # phía kia (Direction 2): '' không làm, BLIND, THROUGH
    depth2: float = 10.0
    upto: Plane | Spot | None = None        # đích của Up To Surface
    two: bool = False                       # Chamfer 2 khoảng cách: size và size2
    size2: float = 1.0
    hole: Hole | None = None
    plane: Plane | None = None              # mặt đặt lỗ / mặt đối xứng / mặt chuẩn của Draft
    spots: tuple = ()                       # tâm lỗ (u, v) trên mặt đặt; có sketch thì lấy tâm các đường tròn của nó
    faces: tuple = ()                       # FaceRef: mặt bỏ của Shell, mặt nghiêng của Draft
    seeds: tuple = ()                       # mã các bước được lặp / đối xứng; rỗng = cả khối
    ways: tuple = (None, None)              # 2 hướng của Linear Pattern, trục của Circular Pattern: 'X' | 'Y' | 'Z' | EdgeRef
    counts: tuple = (3, 2)                  # số lượng mỗi hướng, kể cả bản gốc
    steps: tuple = (10.0, 10.0)
    backs: tuple = (False, False)
    even: bool = True                       # Circular Pattern: chia đều trong góc angle; tắt = angle là góc giữa 2 bản sao
    skip: tuple = ()                        # các bản sao bỏ qua: (i, j)

    @property
    def icon(self) -> str:
        return "d3_" + self.kind + ("_cut" if self.cut else "")


@dataclass
class Body:
    shape: object = None
    volume: float = 0.0
    box: tuple | None = None
    planes: dict = field(default_factory=dict)      # (mã bước, tên mặt) -> (n, d)
    axes: dict = field(default_factory=dict)        # (mã bước, tên mặt trụ) -> (điểm trên trục, hướng trục, bán kính)
    refs: dict = field(default_factory=dict)        # mã RefPlane -> Frame
    sketches: dict = field(default_factory=dict)    # mã sketch -> (Sketch, Frame)
    errors: dict = field(default_factory=dict)      # mã bước -> báo lỗi
    _view: object = None                            # lưới để hiển thị, chỉ tính khi cần

    @property
    def view(self) -> View | None:
        if self._view is None and self.shape is not None:
            self._view = tessellate(self.shape)
        return self._view


def plane_of(body: Body, key: str) -> Plane:
    """Mặt gốc ('TOP' / 'FRONT' / 'RIGHT') hoặc RefPlane (mã) -> mặt vẽ có `link`."""
    if key in BASE:
        return Plane(BASE[key])
    f = body.refs[key]
    return Plane(tuple(float(v) for v in f.n), f.d, (key, "plane"))


# ------------------------------------------------------------------ dựng từng bước
def tools(f: Feature, s: Sketch, frame: Frame, body: Body) -> list:
    """Các khối rời mà bước đùn / xoay thêm vào hoặc cắt đi."""
    prof = profile(s.curves)
    return ops.extrude_tools(f, prof, frame, body) if f.kind == EXTRUDE else ops.revolve_tools(f, s, prof, frame)


def _sketch_of(f: Feature, body: Body) -> tuple[Sketch, Frame]:
    if f.sketch not in body.sketches:
        raise SketchError("Không tìm thấy sketch của bước này.")
    return body.sketches[f.sketch]


def _hole(f: Feature, body: Body) -> tuple:
    """(khối dao của 1 lỗ, các ma trận đặt)."""
    at, depth, blind = ops.hole_matrices(f, body)
    return ph.tool(f.hole, depth, blind), at


def _work(items: tuple, f: Feature) -> list:
    """[(các khối, cắt?)] mà bước f làm trên khối của `items`; dùng để lặp lại bước đó ở chỗ khác."""
    body = _build(items)
    if f.kind in (EXTRUDE, REVOLVE):
        return [(tools(f, *_sketch_of(f, body), body), f.cut)]
    if f.kind == HOLE:
        one, at = _hole(f, body)
        return [([outward(transformed(one, m)) for m in at], True)]
    if f.kind in PATTERNS:
        ms = [m for k, m in ops.copies(f, body) if k not in f.skip]
        return [([outward(transformed(t, m)) for m in ms for t in ts], cut) for ts, cut in _seeds(items, f)]
    if f.kind in (FILLET, CHAMFER, DRAFT):                  # phần khối bị bớt đi / thêm vào
        from .step import _bool, _occ
        new, out = _build((*items, f)).shape, []
        for a, b, cut in ((body.shape, new, True), (new, body.shape, False)):
            t = _bool(_occ(), "BRepAlgoAPI_Cut", [a], [b])
            if volume(t) > 1e-6:
                out.append(([t], cut))
        return out
    raise SketchError("Không lặp lại được bước Shell. Hãy bỏ bước đó ra khỏi danh sách.")


def _seeds(items: tuple, f: Feature) -> list:
    """Việc cần lặp lại của Pattern / Mirror: của từng bước gốc, hoặc cả khối."""
    if not f.seeds:
        shape = _build(items).shape
        if shape is None:
            raise SketchError("Chưa có khối để lặp lại.")
        return [([shape], False)]
    out, left = [], set(f.seeds)
    for k, x in enumerate(items):
        if x.id not in left or not isinstance(x, Feature):
            continue
        left.discard(x.id)
        if x.off or x.id in _build(items[:k + 1]).errors:
            raise SketchError("Bước được lặp đang lỗi hoặc đang tạm tắt.")
        out += _work(items[:k], x)
    if left:
        raise SketchError("Bước được lặp không còn hoặc nằm sau bước này.")
    return out


def _ref_frame(r: RefPlane, body: Body) -> Frame:
    if r.base is None:
        raise SketchError("Bấm vào 1 mặt phẳng để làm mặt gốc.")
    a = resolve(r.base, body.planes)
    if r.kind == "offset":
        return Frame(a.n, a.d + (-r.dist if r.flip else r.dist))
    if r.kind == "mid":
        if r.other is None:
            raise SketchError("Bấm vào mặt phẳng thứ hai.")
        b = resolve(r.other, body.planes)
        s = -1.0 if a.n @ b.n > 0 else 1.0                  # mặt phân giác của góc nhọn; 2 mặt song song thì là mặt giữa
        n = a.n - b.n * s
        size = np.linalg.norm(n)
        return Frame(n, (a.d - b.d * s) / size)
    if r.edge is None:
        raise SketchError("Bấm vào cạnh thẳng làm trục nghiêng.")
    at, way = ops.way_of(r.edge, body)
    if abs(way @ a.n) > 1e-6:
        raise SketchError("Cạnh làm trục phải song song với mặt gốc.")
    n = ops.turn(np.zeros(3), way, np.radians(-r.angle if r.flip else r.angle))[:3, :3] @ a.n
    return Frame(n, float(n @ at))


def _run(f: Feature, items: tuple, prev: Body, out: Body):
    """Làm 1 bước dựng khối, ghi khối mới và các mặt mới vào `out`."""
    flat, tube = {}, {}
    if f.kind in (EXTRUDE, REVOLVE, HOLE):
        cut = f.cut or f.kind == HOLE
        if f.kind != HOLE:
            _sketch_of(f, prev)
        if cut and prev.shape is None:
            raise SketchError("Chưa có khối để cắt.")
        shape = combine(prev.shape, _work(items, f)[0][0], cut)
        if cut and prev.volume - volume(shape) < 1e-6:
            raise SketchError(ops.MISS)
        if f.kind == HOLE:
            flat, tube = ops.hole_marks(f, prev)
        else:
            s, frame = prev.sketches[f.sketch]
            if f.kind == EXTRUDE:
                lo, hi, stop = ops.span(f, frame, prev, frame.to3d([(0, 0)]))
                n = tuple(float(v) for v in frame.n)
                if f.end != BOTH and f.end2 != THROUGH:
                    flat[f.id, "start"] = (n, frame.d + lo)
                if f.end not in (BOTH, THROUGH) and stop is None:
                    flat[f.id, "end"] = (n, frame.d + hi)
            more = ops.sketch_marks(f, s, frame)
            flat.update(more[0])
            tube = more[1]
    elif f.kind in PATTERNS:
        shape = prev.shape
        for ts, cut in _work(items, f):
            shape = combine(shape, ts, cut)
        if abs(volume(shape) - prev.volume) < 1e-6:
            raise SketchError("Các bản sao không làm khối thay đổi. Hãy xem lại hướng và khoảng cách.")
        mine = lambda d: {k: v for k, v in d.items() if k[1] != "plane" and (not f.seeds or k[0] in f.seeds)}  # noqa: E731
        planes, axes = mine(prev.planes), mine(prev.axes)
        for (i, j), m in ops.copies(f, prev):
            if (i, j) in f.skip or len(flat) + len(tube) > 3000:
                continue
            more = ops.moved_marks(m, planes, axes, lambda k: (f.id, f"{i}.{j}|{k[0]}|{k[1]}"))  # noqa: B023
            flat.update(more[0])
            tube.update(more[1])
    else:
        shape = {SHELL: ops.shell, DRAFT: ops.draft}.get(f.kind, ops.dress)(f, prev)
    out.shape, out.volume, out.box, out._view = shape, volume(shape), box_of(shape), None
    out.planes.update(flat)
    out.axes.update(tube)


@lru_cache(maxsize=256)
def _build(items: tuple) -> Body:
    if not items:
        return Body()
    prev, it = _build(items[:-1]), items[-1]
    out = replace(prev, planes=dict(prev.planes), axes=dict(prev.axes), refs=dict(prev.refs), sketches=dict(prev.sketches),
                  errors=dict(prev.errors))
    if isinstance(it, Sketch):
        if it.plane.link and it.plane.link not in prev.planes:
            out.errors[it.id] = "Mặt đặt sketch không còn, đang dùng vị trí cũ."
        out.sketches[it.id] = (it, resolve(it.plane, prev.planes))
        return out
    if it.off:
        return out
    try:
        if isinstance(it, RefPlane):
            f = out.refs[it.id] = _ref_frame(it, prev)
            out.planes[it.id, "plane"] = (tuple(float(v) for v in f.n), f.d)
            if any(p is not None and p.link and p.link not in prev.planes for p in (it.base, it.other)):
                out.errors[it.id] = "Mặt gốc của mặt tham chiếu không còn, đang dùng vị trí cũ."
        else:
            _run(it, items[:-1], prev, out)
    except SketchError as e:
        out.errors[it.id] = str(e)
    except Exception:                                       # lỗi trong OpenCascade: giữ khối của bước trước
        LOG.exception("Không dựng được bước %s", it.name)
        out.errors[it.id] = FAIL
    return out


def build(items) -> Body:
    items = tuple(items)
    for k in range(50, len(items), 50):                     # cây lệnh dài: không để đệ quy quá sâu
        _build(items[:k])
    return _build(items)


def ghosts(items, f: Feature) -> list:
    """Hình xem trước [(View, cắt?)] của các khối bước f thêm / bớt; dời lưới thay vì dời khối nên nhanh cả khi lặp nhiều."""
    items, body = tuple(items), build(items)
    if f.kind == HOLE:
        one, at = _hole(f, body)
        return [(moved_view(tessellate(one), m), True) for m in at]
    if f.kind in PATTERNS:
        ms = [m for k, m in ops.copies(f, body) if k not in f.skip]
        base = [(tessellate(t), cut) for ts, cut in _seeds(items, f) for t in ts]
        return [(moved_view(v, m), cut) for m in ms for v, cut in base]
    return [(tessellate(t), cut) for ts, cut in _work(items, f) for t in ts]


def seed_center(items, f: Feature) -> np.ndarray:
    """Tâm hộp bao của thứ được lặp: chỗ đặt mũi tên và chấm của các bản sao."""
    boxes = np.array([box_of(t) for ts, _ in _seeds(tuple(items), f) for t in ts])
    return (boxes[:, 0].min(axis=0) + boxes[:, 1].max(axis=0)) / 2


def moved_view(v: View, m: np.ndarray) -> View:
    go = lambda p: np.asarray(p) @ m[:3, :3].T + m[:3, 3]  # noqa: E731
    return View(go(v.verts), v.tris, v.owner, [], [(go(p), e) for p, e in v.edges], [])


# ------------------------------------------------------------------ bước nào tạo ra mặt này
@lru_cache(maxsize=512)
def _on_face(items: tuple, p: tuple, n: tuple | None) -> bool:
    """Khối của `items` có mặt phẳng pháp tuyến n (n = None: có mặt cong) đi qua điểm p không."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    body = _build(items)
    if body.shape is None:
        return False
    tol = 1e-3 if n is not None else 0.08                   # điểm lấy trên lưới của mặt cong lệch tới MESH_TOL
    lo, hi = np.array(body.box)
    if (np.array(p) < lo - tol).any() or (np.array(p) > hi + tol).any():
        return False
    at = vertex(p)
    for face, flat in _skin(items):
        if (flat is None) != (n is None) or (n is not None and (flat[0] @ n < 0.9999 or abs(flat[0] @ p - flat[1]) > tol)):
            continue
        if BRepExtrema_DistShapeShape(at, face).Value() <= tol:
            return True
    return False


@lru_cache(maxsize=64)
def _skin(items: tuple) -> list:
    return [(f, flat_of(f)) for f in shape_faces(_build(items).shape)]


def maker(items, point, n=None) -> str | None:
    """Mã bước đã tạo ra mặt chứa `point`. n = pháp tuyến ra ngoài khối, chỉ đưa vào khi mặt đó phẳng."""
    items = tuple(items)
    build(items)
    p = tuple(round(float(x), 5) for x in point)
    n = None if n is None else tuple(round(float(x), 6) for x in n)
    if not _on_face(items, p, n):
        return None
    last = None
    for k in range(len(items), 0, -1):
        x = items[k - 1]
        if not isinstance(x, Feature) or _build(items[:k]).shape is _build(items[:k - 1]).shape:
            continue
        last = x.id
        if not _on_face(items[:k - 1], p, n):
            return x.id
    return last


# ------------------------------------------------------------------ bản thiết kế
PREFIX = {(EXTRUDE, False): "Extrude", (EXTRUDE, True): "Extrude Cut", (REVOLVE, False): "Revolve", (REVOLVE, True): "Revolve Cut",
          (FILLET, False): "Fillet", (CHAMFER, False): "Chamfer", (HOLE, False): "Hole", (SHELL, False): "Shell",
          (DRAFT, False): "Draft", (LINEAR, False): "LPattern", (CIRCULAR, False): "CirPattern", (MIRROR, False): "Mirror"}


def needs(x) -> set:
    """Mã các bước mà x dùng tới (sketch, bước gốc, bước sinh ra mặt / cạnh đã chọn)."""
    if isinstance(x, Plane):
        return {x.link[0]} if x.link else set()
    if isinstance(x, Spot):
        return {k[0] for k in x.links}
    if isinstance(x, EdgeRef):
        return {k[0] for side in x.links for k in side} | {k[0] for k in x.on}
    if isinstance(x, FaceRef):
        return needs(x.plane) | needs(x.at)
    out = set()
    if isinstance(x, Feature):
        out |= {x.sketch, *x.seeds} - {""}
        for v in (x.upto, x.plane, *x.edges, *x.faces, *x.ways):
            out |= needs(v)
    elif isinstance(x, RefPlane):
        for v in (x.base, x.other, x.edge):
            out |= needs(v)
    elif isinstance(x, Sketch):
        out = needs(x.plane)
    return out


class Part:
    """Linh kiện đang thiết kế + lịch sử hoàn tác. `roll` = vạch lùi (rollback bar): chỉ dựng `roll` bước đầu; None = dựng hết."""

    def __init__(self):
        self.items: tuple = ()
        self.roll: int | None = None
        self.path: str | None = None
        self._undo: list = []                               # [(items, roll)]
        self._redo: list = []
        self._saved = self.items

    @property
    def dirty(self) -> bool:
        return self.items != self._saved

    def get(self, i: str):
        return next((x for x in self.items if x.id == i), None)

    def index(self, i: str) -> int:
        return next(k for k, x in enumerate(self.items) if x.id == i)

    def active(self) -> tuple:
        """Các bước nằm trước vạch lùi."""
        return self.items if self.roll is None else self.items[:self.roll]

    def new_id(self) -> str:
        return str(max((int(x.id) for s, _ in ((self.items, 0), *self._undo, *self._redo) for x in s if x.id.isdigit()), default=0) + 1)

    def new_name(self, prefix: str) -> str:
        used, k = {x.name for x in self.items}, 1
        while f"{prefix}{k}" in used:
            k += 1
        return f"{prefix}{k}"

    def set(self, items):
        """Thay cả danh sách; vạch lùi giữ nguyên chỗ so với bước đứng ngay sau nó."""
        items = tuple(items)
        if items == self.items:
            return
        self._undo.append((self.items, self.roll))
        del self._undo[:-200]
        self._redo.clear()
        if self.roll is not None:
            at = {x.id: k for k, x in enumerate(items)}
            self.roll = next((at[x.id] for x in self.items[self.roll:] if x.id in at), None)
        self.items = items

    def put(self, item):
        """Thêm vào cuối cây lệnh (đang lùi thì thêm trước vạch), hoặc thay bước cùng mã."""
        if self.get(item.id) is None:
            k = len(self.active())
            self.set((*self.items[:k], item, *self.items[k:]))
        else:
            self.set(item if x.id == item.id else x for x in self.items)

    def users(self, i: str) -> list:
        """Các bước dùng sketch i."""
        return [x for x in self.items if isinstance(x, Feature) and x.sketch == i]

    def remove(self, i: str):
        """Xoá 1 bước; xoá sketch thì xoá luôn các bước dùng nó."""
        gone = {i, *(x.id for x in self.users(i))}
        self.set(x for x in self.items if x.id not in gone)

    def _order(self, i: str, to: int) -> tuple | None:
        """Danh sách sau khi đưa bước i tới khe `to` (trước bước đang đứng số `to`); None = không được."""
        x = self.get(i)
        if x is None or not 0 <= to <= len(self.items):
            return None
        block = [x]                                         # sketch riêng của bước đi cùng nó
        if isinstance(x, Feature) and x.sketch and len(self.users(x.sketch)) == 1 and self.get(x.sketch) is not None:
            block.insert(0, self.get(x.sketch))
        ids = {b.id for b in block}
        head = [y for y in self.items[:to] if y.id not in ids]
        tail = [y for y in self.items[to:] if y.id not in ids]
        if len(block) == 2 and self.index(x.sketch) < to:   # sketch vốn đã đứng trước chỗ mới: để yên
            sketch = block.pop(0)
            head.insert(sum(y.id not in ids for y in self.items[:self.index(sketch.id)]), sketch)
        out, seen, known = (*head, *block, *tail), set(), {y.id for y in self.items}
        for y in out:
            if needs(y) & known - seen:
                return None
            seen.add(y.id)
        return out

    def can_move(self, i: str, to: int) -> bool:
        """Đưa được bước i tới khe `to` không (0 = đầu cây, k = ngay trước bước đang đứng số k, len(items) = cuối cây): không bước
        nào được đứng trước thứ nó dùng. Sketch riêng của 1 bước đi theo bước đó."""
        out = self._order(i, to)
        return out is not None and out != self.items

    def move(self, i: str, to: int):
        if self.can_move(i, to):
            self.set(self._order(i, to))

    def undo(self) -> bool:
        return self._back(self._undo, self._redo)

    def redo(self) -> bool:
        return self._back(self._redo, self._undo)

    def _back(self, src: list, dst: list) -> bool:
        if not src:
            return False
        dst.append((self.items, self.roll))
        self.items, self.roll = src.pop()
        return True

    def body(self) -> Body:
        return build(self.active())

    # --- file
    def save(self, path: str):
        write_json(path, {"jpart": FORMAT, "roll": self.roll, "items": [_plain(x) for x in self.items]})
        self.path, self._saved = path, self.items

    @classmethod
    def load(cls, path: str) -> "Part":
        try:
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
            if d["jpart"] > FORMAT:
                raise SketchError("File này do bản phần mềm mới hơn tạo ra, hãy cập nhật phần mềm.")
            items = tuple(_item(x) for x in d["items"])
            roll = d.get("roll")
            if roll is not None and not 0 <= int(roll) <= len(items):
                raise ValueError(roll)
        except SketchError:
            raise
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
            raise SketchError("File thiết kế bị hỏng hoặc không đúng định dạng.") from e
        out = cls()
        out.items = out._saved = items
        out.path, out.roll = path, roll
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


# ------------------------------------------------------------------ ghi / đọc file .jpart
KINDS = {"sketch": Sketch, "feature": Feature, "plane": RefPlane}
PARTS = {c.__name__: c for c in (Plane, Spot, EdgeRef, FaceRef, Hole)}


def _plain(x):
    """Dữ liệu -> kiểu json; mỗi dataclass con mang tên lớp ở khoá '$'."""
    if is_dataclass(x):
        kind = next((k for k, c in KINDS.items() if isinstance(x, c)), None)
        out = {"type": kind} if kind else {"$": type(x).__name__}
        for f in fields(x):
            v = getattr(x, f.name)
            if f.name == "rules":
                if v:
                    from .sketch_rules import to_plain
                    out["rules"] = to_plain(v)
            else:
                out[f.name] = _plain(v)
        return out
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    return x.item() if isinstance(x, np.generic) else x


def _item(d: dict):
    d = dict(d)
    cls, rules = KINDS[d.pop("type")], d.pop("rules", None)
    x = {k: _tuple(v) for k, v in d.items()}
    if cls is Sketch:
        for c, _ in x["curves"]:
            if c[0] not in "LCA" or len(c) != {"L": 3, "C": 3, "A": 5}[c[0]]:
                raise ValueError(c)
        if rules:
            from .sketch_rules import from_plain
            x["rules"] = tuple(from_plain(rules))
    return cls(**x)


def _tuple(v):
    if isinstance(v, dict):
        v = {k: _tuple(x) for k, x in v.items()}
        name = v.pop("$", None) or ("EdgeRef" if "pts" in v else "Plane")      # file cũ (jpart 1) không ghi tên lớp
        return PARTS[name](**v)
    return tuple(_tuple(x) for x in v) if isinstance(v, (list, tuple)) else v
