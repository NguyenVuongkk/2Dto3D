"""Bản thiết kế 3D: nhiều linh kiện, mỗi linh kiện là chuỗi khối đùn / cắt từ biên dạng vẽ ở 5 hình chiếu.

Hình chiếu và chiều của từng hình lấy đúng theo `multi_view.VIEWS` (hình nằm phía nào thì nhìn từ phía đó), gốc toạ độ của bản
thiết kế nằm ở (0, 0) của mọi hình. Dữ liệu (`Ent`, `Feature`, `Part`) không đổi được: sửa là tạo bản mới, nên quay lại
(undo) chỉ cần giữ bản cũ và khối đã dựng được nhớ theo chính bộ khối của linh kiện.

Biên dạng của 1 khối nằm trong mặt phẳng `frame` (3 hàng: ngang, dọc, pháp tuyến – toạ độ chung) đi qua gốc toạ độ; khối là
biên dạng đó kéo từ `lo` tới `hi` dọc pháp tuyến. `frame` trùng 1 trong 5 hình chiếu thì biên dạng còn sửa được
bằng nét vẽ (`Feature.view`); linh kiện xoay góc lẻ thì không trùng hình nào, chỉ còn sửa được số.
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field, replace
from functools import lru_cache

import numpy as np

from . import multi_view as mv
from . import sketch as sk
from .safe_file import write_json
from .sketch import SketchError

LOG = logging.getLogger("jig2d3d")
SUFFIX = ".jig3d"
FORMAT = 1
PLANES = (mv.TOP, "TREN", "DUOI", "TRAI", "PHAI")           # 5 hình chiếu của môi trường thiết kế
COLORS = ("#4fc3f7", "#ffb74d", "#81c784", "#e57373", "#ba68c8", "#fff176", "#4db6ac", "#f06292", "#a1887f", "#90a4ae")
ADD, CUT = "dun", "cat"


@lru_cache(maxsize=None)
def frame(view: str) -> tuple:
    """3 hàng (ngang, dọc, về phía người nhìn) của hình chiếu, dạng tuple để làm khoá nhớ."""
    return tuple(tuple(float(round(v)) for v in row) for row in mv.view_matrix(view))


def axis_of(view: str) -> tuple[str, int]:
    """Trục vuông góc với hình chiếu và chiều của nó về phía người nhìn: ('Z', 1), ('Y', -1)…"""
    d = frame(view)[2]
    k = max(range(3), key=lambda i: abs(d[i]))
    return "XYZ"[k], 1 if d[k] > 0 else -1


@dataclass(frozen=True)
class Ent:
    """1 nét vẽ chưa thành khối, nằm trên mặt phẳng của 1 hình chiếu."""
    id: int
    view: str
    cur: tuple


@dataclass(frozen=True)
class Feature:
    op: str                         # ADD | CUT
    frame: tuple
    curves: tuple
    lo: float
    hi: float
    through: bool = False           # cắt xuyên suốt: không theo lo / hi

    @property
    def view(self) -> str | None:
        return next((v for v in PLANES if np.allclose(frame(v), self.frame, atol=1e-9)), None)


@dataclass(frozen=True)
class Part:
    id: str
    name: str
    color: str
    features: tuple = ()
    visible: bool = True


@dataclass(frozen=True)
class State:
    ents: tuple = ()
    parts: tuple = ()


# ------------------------------------------------------------------ dời / xoay / lật khối
def transform_feature(f: Feature, q: np.ndarray, t) -> Feature:
    """x -> q·x + t (q trực giao). Biên dạng về lại đúng 1 hình chiếu nếu mặt phẳng của nó còn trùng hình nào đó."""
    fr = np.array(f.frame) @ np.asarray(q, float).T
    off = fr @ np.asarray(t, float)
    lo, hi = f.lo + off[2], f.hi + off[2]
    curves = [sk.move(c, (off[0], off[1])) for c in f.curves]
    if np.linalg.det(fr) < 0:                               # phép lật: giữ hệ trục thuận
        fr[2], lo, hi = -fr[2], -hi, -lo
    order = PLANES if f.view is None else (f.view, *PLANES)
    for v in order:
        g = np.array(frame(v))
        s = float(g[2] @ fr[2])
        if abs(abs(s) - 1) < 1e-9:
            m = (g @ fr.T)[:2, :2]
            curves = [sk.transform(c, ((m[0, 0], m[0, 1]), (m[1, 0], m[1, 1]))) for c in curves]
            if s < 0:
                lo, hi = -hi, -lo
            fr = g
            break
    return replace(f, frame=tuple(tuple(float(x) for x in r) for r in fr), curves=tuple(curves), lo=float(lo),
                   hi=float(hi))


def transform_part(p: Part, q, t) -> Part:
    return replace(p, features=tuple(transform_feature(f, q, t) for f in p.features))


def transform_ent(e: Ent, q, t) -> Ent:
    """Dời / xoay nét vẽ trong không gian; xoay góc vuông thì nét nằm sang đúng 1 hình chiếu khác. Độ sâu bỏ qua."""
    f = transform_feature(Feature(ADD, frame(e.view), (e.cur,), 0.0, 0.0), q, t)
    return replace(e, view=f.view, cur=f.curves[0])


def quarter(axis: str, sign: int = 1) -> np.ndarray:
    """Ma trận xoay 90° quanh trục X / Y / Z (dương = theo quy tắc bàn tay phải), toàn số nguyên nên không lệch."""
    a = "XYZ".index(axis)
    b, c = (a + 1) % 3, (a + 2) % 3
    q = np.zeros((3, 3))
    q[a, a] = 1.0
    q[c, b], q[b, c] = float(sign), -float(sign)
    return q


def lift(view: str, m, t) -> tuple[np.ndarray, np.ndarray]:
    """Phép biến đổi 2D (m, t) trong 1 hình chiếu -> (q, t) trong không gian, giữ nguyên chiều sâu."""
    f = np.array(frame(view))
    q = np.eye(3)
    q[:2, :2] = m
    return f.T @ q @ f, f.T @ np.array([t[0], t[1], 0.0])


def to_view(p, view: str):
    f = frame(view)
    return tuple(sum(f[i][k] * p[k] for k in range(3)) for i in range(3))


def to_world(u: float, v: float, view: str, w: float = 0.0):
    f = frame(view)
    return tuple(f[0][k] * u + f[1][k] * v + f[2][k] * w for k in range(3))


# ------------------------------------------------------------------ dựng khối
@dataclass
class Solid:
    """Khối đã dựng của 1 linh kiện."""
    shape: object = None                                    # TopoDS_Shape, None = chưa có khối
    box: tuple | None = None                                # ((x, y, z) nhỏ nhất, lớn nhất)
    volume: float = 0.0
    errors: dict = field(default_factory=dict)              # số thứ tự khối -> báo lỗi
    mesh: tuple | None = None                               # (đỉnh, tam giác)


def _volume(shape) -> float:
    from .step import shape_volume
    return abs(shape_volume(shape))


def _box(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    from .step import _fn
    b = Bnd_Box()
    _fn(BRepBndLib, "AddOptimal")(shape, b, False, False)
    if b.IsVoid():
        return None
    return tuple(tuple(round(x, 6) for x in (p.X(), p.Y(), p.Z())) for p in (b.CornerMin(), b.CornerMax()))


def _faces(o, rings):
    """Các vòng kín -> mặt phẳng ở z = 0; vòng nằm trong vòng khác là lỗ, vòng trong lỗ lại là phần đặc."""
    from shapely.geometry import Polygon

    from .step import _bool, _wire
    polys = [Polygon(sk.ring_points(r)) for r in rings]
    if any(not p.is_valid or p.area < 1e-9 for p in polys):
        raise SketchError("Biên dạng tự cắt chéo, hãy sửa lại nét.")
    for i, a in enumerate(polys):
        for b in polys[:i]:
            if a.intersection(b).area > 1e-3 and not (a.buffer(0.02).contains(b) or b.buffer(0.02).contains(a)):
                raise SketchError("Các biên dạng cắt chéo nhau, hãy TRIM bớt hoặc đùn riêng từng cái.")
    inner = [p.representative_point() for p in polys]
    level = [sum(1 for j, q in enumerate(polys) if j != i and q.area > p.area and q.contains(inner[i]))
             for i, p in enumerate(polys)]
    make = lambda r: o["BRepBuilderAPI"].BRepBuilderAPI_MakeFace(_wire(o, r, None), True).Face()  # noqa: E731
    out, areas = [], 0.0
    for i, r in enumerate(rings):
        if level[i] % 2:
            continue
        holes = [j for j in range(len(rings))
                 if level[j] == level[i] + 1 and polys[i].contains(inner[j])]
        face = make(r)
        if holes:
            face = _bool(o, "BRepAlgoAPI_Cut", [face], [make(rings[j]) for j in holes])
        out.append(face)
        areas += polys[i].area - sum(polys[j].area for j in holes)
    return out, areas


def feature_solids(f: Feature, box=None) -> list:
    """Các khối rời của 1 lần đùn / cắt. box: hộp bao khối đang có (cho cắt xuyên suốt)."""
    from .step import _occ
    o = _occ()
    gp = o["gp"]
    rings = sk.loops(list(f.curves))
    if not rings:
        raise SketchError("Chưa có biên dạng kín.")
    lo, hi = f.lo, f.hi
    if f.through and box:
        corners = np.array([[box[i][0], box[j][1], box[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)])
        w = corners @ np.array(f.frame[2])
        lo, hi = float(w.min()) - 1, float(w.max()) + 1
    if hi - lo < 1e-6:
        raise SketchError("Chiều cao phải khác 0.")
    # đưa mặt phẳng z = 0 vào đúng chỗ: cột của ma trận là 3 trục của biên dạng
    r = np.array(f.frame).T
    at = r[:, 2] * lo
    t = gp.gp_Trsf()
    t.SetValues(*(float(x) for i in range(3) for x in (*r[i], at[i])))
    n = r[:, 2] * (hi - lo)
    faces, area = _faces(o, rings)
    out = []
    for face in faces:
        face = o["BRepBuilderAPI"].BRepBuilderAPI_Transform(face, t, True).Shape()
        out.append(o["BRepPrimAPI"].BRepPrimAPI_MakePrism(face, gp.gp_Vec(*(float(x) for x in n))).Shape())
    return out


def _combine(shape, tool, op: str):
    """Hợp / trừ 1 khối; OpenCascade có khi trả khối sai mà không báo nên soát lại bằng thể tích phần giao."""
    from .step import _bool, _occ, _unify, _valid
    o = _occ()
    a, b = _volume(shape), _volume(tool)
    for fuzzy in (0.0, 1e-4, 1e-3):
        common = _bool(o, "BRepAlgoAPI_Common", [shape], [tool], fuzzy)
        both = _volume(common)
        got = _bool(o, "BRepAlgoAPI_Fuse" if op == ADD else "BRepAlgoAPI_Cut", [shape], [tool], fuzzy)
        want = a + b - both if op == ADD else a - both
        ok = lambda s: abs(_volume(s) - want) <= 1e-4 * max(a, b) + 1e-3 and (want < 1e-6 or _valid(s))  # noqa: E731, B023
        if ok(got):
            neat = _unify(got)
            return neat if ok(neat) else got
    raise SketchError("Không dựng được khối này (biên dạng quá sát hoặc trùng mép khối có sẵn).")


@lru_cache(maxsize=256)
def _build(features: tuple) -> Solid:
    """Khối sau khi làm lần lượt các bước; các bước đầu giống lần dựng trước thì lấy lại, không tính lại."""
    if not features:
        return Solid()
    prev = _build(features[:-1])
    f, k = features[-1], len(features) - 1
    out = Solid(prev.shape, prev.box, prev.volume, dict(prev.errors))
    try:
        if f.op == CUT and prev.shape is None:
            raise SketchError("Chưa có khối để cắt.")
        shape = prev.shape
        for tool in feature_solids(f, prev.box):
            shape = tool if shape is None else _combine(shape, tool, f.op)
        vol = _volume(shape)
        if f.op == CUT and abs(vol - prev.volume) < 1e-6:
            raise SketchError("Vết cắt không chạm vào khối.")
        out.shape, out.volume = (shape, vol) if vol > 1e-6 else (None, 0.0)
        out.box = _box(shape) if out.shape is not None else None
    except SketchError as e:
        out.errors[k] = str(e)
    except Exception as e:                                  # lỗi trong OpenCascade: giữ khối của bước trước
        LOG.exception("Không dựng được khối thiết kế")
        out.errors[k] = f"Không dựng được khối: {e}"
    return out


def solid(part: Part) -> Solid:
    return _build(part.features)


def mesh(part: Part):
    s = solid(part)
    if s.shape is not None and s.mesh is None:
        from .step_part import _mesh
        s.mesh = _mesh(s.shape)
    return s.mesh


# ------------------------------------------------------------------ hình chiếu
def project(parts, view: str, hidden: bool = True, exact: bool = False) -> dict:
    """mã linh kiện -> (nét thấy, nét khuất) của 1 hình chiếu, có tính linh kiện này che linh kiện kia.
    exact: chiếu trên khối thật, chậm hơn nhiều, dùng khi ghi file."""
    from .step import _occ
    from .step_part import _move, block_edges, project_quick, project_shapes
    from .multi_view import _uncovered
    gp = _occ()["gp"]
    t = gp.gp_Trsf()
    t.SetValues(*(float(v) for row in frame(view) for v in (*row, 0.0)))
    live = [(p.id, solid(p).shape, p) for p in parts if p.visible and solid(p).shape is not None]
    if not live:
        return {}
    try:
        turned = [_move(s, t) for _, s, _ in live]
        got = project_shapes(turned, hidden) if exact else project_quick(turned)
    except Exception:                                       # lấy tạm cạnh của lưới, linh kiện không che nhau
        LOG.exception("Không chiếu được hình %s bằng OpenCascade", view)
        got = []
        for _, _, p in live:
            v, tr = mesh(p)
            got.append(([("L", a, b) for a, b in block_edges(v @ np.array(frame(view)).T, tr, "front")], []))
    return {pid: (seen, _uncovered(hid, seen) if hid and hidden else []) for (pid, _, _), (seen, hid) in zip(live, got)}


def project_all(parts, hidden: bool = True, exact: bool = False) -> dict:
    """hình chiếu -> {mã linh kiện: (nét thấy, nét khuất)}."""
    return {v: project(parts, v, hidden, exact) for v in PLANES}


# ------------------------------------------------------------------ bản thiết kế
class Design:
    """Bản thiết kế đang mở + lịch sử quay lại."""

    def __init__(self):
        self.state = State()
        self.path: str | None = None
        self.active: str | None = None                      # linh kiện đang vẽ
        self._undo: list[State] = []
        self._redo: list[State] = []
        self._saved = self.state
        self._next = 1

    # --- tra cứu
    @property
    def ents(self) -> tuple:
        return self.state.ents

    @property
    def parts(self) -> tuple:
        return self.state.parts

    @property
    def dirty(self) -> bool:
        return self.state != self._saved

    def ent(self, i: int) -> Ent | None:
        return next((e for e in self.ents if e.id == i), None)

    def part(self, pid: str | None) -> Part | None:
        return next((p for p in self.parts if p.id == pid), None)

    def active_part(self) -> Part | None:
        return self.part(self.active) or (self.parts[-1] if self.parts else None)

    def new_id(self) -> int:
        self._next += 1
        return self._next

    # --- sửa (chưa ghi lịch sử – `commit` gọi 1 lần khi lệnh xong)
    def set_ents(self, ents):
        self.state = replace(self.state, ents=tuple(ents))

    def set_parts(self, parts):
        self.state = replace(self.state, parts=tuple(parts))

    def add(self, view: str, *curves) -> list[int]:
        new = [Ent(self.new_id(), view, c) for c in curves if c is not None]
        self.set_ents((*self.ents, *new))
        return [e.id for e in new]

    def remove(self, ids):
        ids = set(ids)
        self.set_ents(e for e in self.ents if e.id not in ids)
        if any(p.id in ids for p in self.parts):
            self.set_parts(p for p in self.parts if p.id not in ids)

    def swap(self, i: int, curves) -> list[int]:
        """Thay nét i bằng các nét khác (nét đầu giữ mã cũ), đúng chỗ cũ trong danh sách."""
        out, ids = [], []
        for e in self.ents:
            if e.id != i:
                out.append(e)
                continue
            for k, c in enumerate(curves):
                n = Ent(i if k == 0 else self.new_id(), e.view, c)
                out.append(n)
                ids.append(n.id)
        self.set_ents(out)
        return ids

    def update_part(self, p: Part):
        self.set_parts(p if q.id == p.id else q for q in self.parts)

    def new_part(self, name: str = "", features: tuple = (), color: str = "") -> Part:
        used = {p.name for p in self.parts}
        n = len(self.parts) + 1
        while not name or name in used:
            name = f"LK{n:02d}"
            n += 1
        busy = {p.color for p in self.parts}
        color = color or next((c for c in COLORS if c not in busy), COLORS[len(self.parts) % len(COLORS)])
        p = Part(f"p{self.new_id()}", name, color, features)
        self.set_parts((*self.parts, p))
        self.active = p.id
        return p

    def copy_part(self, p: Part, features: tuple) -> Part:
        base = p.name.rsplit("_", 1)[0] if p.name.rsplit("_", 1)[-1].isdigit() else p.name
        k, used = 2, {q.name for q in self.parts}
        while f"{base}_{k}" in used:
            k += 1
        keep = self.active
        new = self.new_part(f"{base}_{k}", features)
        self.active = keep
        return new

    # --- lịch sử
    def commit(self, before: State):
        if before != self.state:
            self._undo.append(before)
            del self._undo[:-200]
            self._redo.clear()

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self.state)
        self.state = self._undo.pop()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self.state)
        self.state = self._redo.pop()
        return True

    # --- file
    def save(self, path: str):
        write_json(path, {
            "jig3d": FORMAT, "active": self.active,
            "ents": [{"id": e.id, "view": e.view, "cur": e.cur} for e in self.ents],
            "parts": [{"id": p.id, "name": p.name, "color": p.color, "visible": p.visible, "features": [
                {"op": f.op, "frame": f.frame, "curves": f.curves, "lo": f.lo, "hi": f.hi, "through": f.through}
                for f in p.features]} for p in self.parts]})
        self.path, self._saved = path, self.state

    @classmethod
    def load(cls, path: str) -> "Design":
        try:
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
            if d["jig3d"] > FORMAT:
                raise SketchError("File này do bản phần mềm mới hơn tạo ra, hãy cập nhật phần mềm.")
            out = cls()
            out.state = State(
                tuple(Ent(int(e["id"]), _known(e["view"]), _curve(e["cur"])) for e in d["ents"]),
                tuple(Part(str(p["id"]), str(p["name"]), str(p["color"]), tuple(
                    Feature(ADD if f["op"] == ADD else CUT, _tuple(f["frame"]), tuple(map(_curve, f["curves"])),
                            float(f["lo"]), float(f["hi"]), bool(f["through"]))
                    for f in p["features"]), bool(p["visible"])) for p in d["parts"]))
        except SketchError:
            raise
        except (ValueError, KeyError, TypeError, IndexError) as e:
            raise SketchError("File thiết kế bị hỏng hoặc không đúng định dạng.") from e
        out.active, out.path, out._saved = d.get("active"), path, out.state
        out._next = max([0] + [e.id for e in out.ents] + [int(p.id[1:]) for p in out.parts if p.id[1:].isdigit()])
        return out

    # --- xuất
    def export_step(self, path: str, name: str):
        """STEP: mỗi linh kiện đang hiện là 1 chi tiết có tên và màu; nhiều linh kiện thì ghi thành cụm lắp ráp."""
        from .assembly import _write_named
        from .step import _fn, save_step_colored
        items = [(solid(p).shape, (0, 0, 0), p.name, _rgb(p.color)) for p in self.live()]
        if len(items) == 1:
            save_step_colored(path, items[0][0], items[0][2], items[0][3])
        else:
            _write_named(path, items, name, _fn)

    def export_dxf(self, path: str, name: str, hidden: bool):
        """DXF bộ 5 hình chiếu, mỗi hình 1 block XEM_… như nút 'Hình chiếu'."""
        drawn = {}
        for view, got in project_all(self.live(), hidden, True).items():
            drawn[view] = tuple([c for pair in got.values() for c in pair[k]] for k in (0, 1))
        mv.write_views(path, name, drawn)

    def live(self) -> list[Part]:
        """Các linh kiện đang hiện và có khối; không có thì báo lỗi."""
        got = [p for p in self.parts if p.visible and solid(p).shape is not None]
        if not got:
            raise SketchError("Chưa có khối 3D nào đang hiện để xuất.")
        return got

    def broken(self) -> list[tuple[Part, int, str]]:
        """Các bước không dựng được: (linh kiện, số bước, lỗi)."""
        return [(p, k, e) for p in self.parts for k, e in solid(p).errors.items()]


def _rgb(color: str):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _known(view: str) -> str:
    if view not in PLANES:
        raise ValueError(view)
    return view


def _tuple(v):
    return tuple(_tuple(x) for x in v) if isinstance(v, (list, tuple)) else v


def _curve(c) -> tuple:
    c = _tuple(c)
    size = {"L": 3, "C": 3, "A": 5, "W": 3}[c[0]]
    flat = [x for v in c[1:] for w in (v if isinstance(v, tuple) else (v,)) for x in (w if isinstance(w, tuple) else (w,))]
    if len(c) != size or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in flat):
        raise ValueError(c)
    return c
