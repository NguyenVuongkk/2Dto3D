"""Bộ lệnh vẽ kiểu AutoCAD của môi trường thiết kế 3D (không phụ thuộc Qt).

Mỗi lệnh là 1 generator: `yield Ask(...)` để hỏi điểm / số / từ khoá / chọn nét, nhận câu trả lời qua `send`. `Engine` nối
generator với bàn phím và chuột: hiểu toạ độ gõ (`10,20`  `@10,20`  `@50<30`  `#10,20`, hoặc chỉ 1 số theo hướng chuột),
Enter / phím cách = xong hoặc nhắc lại lệnh trước, Esc = huỷ. Mọi thay đổi của 1 lệnh gộp thành 1 bước quay lại.

Đang chọn (`Engine.selection`) là tập mã: số nguyên = nét vẽ, chuỗi 'p…' = linh kiện.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from typing import Callable

import numpy as np

from ..i18n import tr
from . import design as ds
from . import sketch as sk
from .design import ADD, CUT, Design, Feature
from .sketch import SketchError

O = (0.0, 0.0)


@dataclass
class Ask:
    """1 câu hỏi của lệnh. kind: 'point' | 'number' | 'select' | 'pick' | 'text' | 'corner' | 'key' (chỉ nhận từ khoá)."""
    kind: str
    text: str
    base: tuple | None = None                   # điểm tính toạ độ tương đối, gốc dây kéo
    keys: tuple = ()                            # từ khoá nhận được, vd ("C", "U"); chữ thường cũng nhận
    default: object = None                      # Enter trống trả về giá trị này
    ghost: Callable | None = None               # điểm chuột -> các nét xem trước
    number: bool = False                        # 'point' nhận thêm 1 số trần (bán kính, góc…) thay vì khoảng cách theo hướng chuột
    parts: bool = True                          # 'select' / 'pick' có nhận linh kiện không
    ents: bool = True
    ortho: bool = True
    choices: tuple = ()                         # nút bấm cạnh dòng lệnh: (chữ gõ vào, chữ trên nút)


@dataclass
class Pick:
    """Nét được bấm: mã, nét, điểm bấm. id = None: nét chiếu của khối (chỉ dùng làm biên)."""
    id: object
    cur: tuple | None
    at: tuple
    shift: bool = False


ENTER = object()                                 # Enter khi không có giá trị mặc định


class Engine:
    def __init__(self, design: Design):
        self.design = design
        self.view = ds.PLANES[0]                 # hình chiếu đang vẽ
        self.selection: set = set()
        self.refs: Callable = lambda view, parts=None: []    # nét chiếu của khối (hoặc của vài linh kiện) trên 1 hình
        self.cursor = O
        self.relative = True                     # DYN bật: toạ độ gõ từ điểm thứ 2 là tương đối
        self.log: Callable = lambda text: None
        self.changed: Callable = lambda: None    # bản thiết kế đổi
        self.refit: Callable = lambda: None      # hình đổi chỗ nhiều: canh lại các khung
        self.last_command = ""
        self.memory = {"fillet": 0.0, "chamfer": (0.0, 0.0), "offset": 1.0, "polygon": 4, "height": 10.0,
                       "circle": 5.0, "last": O}
        self.clip: tuple | None = None           # (các nét, điểm gốc) của Ctrl+C
        self._gen = None
        self._name = ""
        self._before = None
        self.ask: Ask | None = None
        self._picked: list = []                  # đang chọn trong lệnh
        self._used_selection = False             # lệnh đã lấy những gì chọn sẵn trước khi gọi

    # ---------------------------------------------------------------- vòng đời lệnh
    @property
    def busy(self) -> bool:
        return self._gen is not None

    def run(self, name: str) -> bool:
        """Bắt đầu lệnh theo tên / tên tắt; không có lệnh đó -> False."""
        key = ALIASES.get(name.strip().upper())
        if key is None:
            self.log(tr("Không có lệnh \"{name}\".", name=name))
            return False
        self.start(key, COMMANDS[key])
        return True

    def start(self, name: str, make, *args):
        self.cancel(quiet=True)
        self._name = name
        if name in COMMANDS:
            self.last_command = name
        self._before = self.design.state
        self.log(f"{tr('Lệnh')}: {name}")
        self._gen = make(self, *args)
        self._step(None, first=True)

    def _step(self, value, first=False):
        state = self.design.state
        gen = self._gen
        try:
            self._ask(next(gen) if first else gen.send(value))
        except StopIteration:
            self._finish()
        except SketchError as e:
            self.log(tr("Lỗi: {e}", e=tr(str(e))))
            self._finish()
        except Exception:
            self._gen = self.ask = None
            self.design.state = self._before
            self._picked, self._used_selection = [], False
            self.changed()
            raise
        else:
            if self.design.state is not state:
                self.changed()

    def _ask(self, ask: Ask):
        self.ask = ask
        self._picked = []
        if ask.kind == "select" and self.selection:           # chọn trước, gọi lệnh sau
            ids = [i for i in self.selection if ask.parts and isinstance(i, str) or ask.ents and isinstance(i, int)]
            if ids and not self._used_selection:
                self._used_selection = True
                self._step(sorted(ids, key=str))

    def _finish(self):
        self._gen = self.ask = None
        self._picked = []
        self._used_selection = False
        self.selection = {i for i in self.selection if self.design.ent(i) or self.design.part(i)} \
            if self._name in KEEP_SELECTION else set()
        self.design.commit(self._before)
        self.changed()

    def cancel(self, quiet=False):
        """Esc: dừng lệnh, phần đã vẽ xong vẫn giữ như AutoCAD; không có lệnh thì bỏ chọn."""
        if self._gen is not None:
            self._gen.close()
            if not quiet:
                self.log(tr("*Huỷ*"))
            self._finish()
        elif not quiet:
            self.selection = set()

    # ---------------------------------------------------------------- nhập liệu
    def text(self, s: str) -> bool:
        """Dòng người dùng gõ rồi Enter. Trả về False nếu không hiểu."""
        s = s.strip()
        if self.ask is None:
            return self.run(s) if s else self.enter()
        if not s:
            return self.enter()
        a = self.ask
        if a.kind == "text":
            self._step(s)
            return True
        if s.upper() in a.keys:
            self._step(s.upper())
            return True
        if a.kind == "select" and s.upper() in ("ALL", "TATCA"):
            self.toggle([i for i in self.all_ids(a)], add=True)
            return True
        try:
            if a.kind == "number" or (a.kind == "point" and a.number and _is_number(s)):
                self._step(_num(s))
                return True
            if a.kind in ("point", "corner"):
                self.point(self.parse_point(s))
                return True
        except ValueError:
            pass
        self.log(tr("Không hiểu \"{s}\". Nhập lại.", s=s))
        return False

    def parse_point(self, s: str):
        base = self.ask.base
        rel = s.startswith("@")
        absolute = s.startswith("#")
        body = s.lstrip("@#").replace(" ", "")
        rel = (rel or (self.relative and base is not None)) and not absolute
        origin = (base or self.memory["last"]) if rel else O
        if "<" in body:
            r, a = body.split("<")
            return sk.polar(origin, _num(r), math.radians(_num(a)))
        if "," in body:
            x, y = body.split(",")[:2]
            return sk.add(origin, (_num(x), _num(y)))
        d = _num(body)                                            # 1 số: đi theo hướng chuột
        if base is None:
            raise ValueError(s)
        return sk.add(base, sk.mul(sk.unit(sk.sub(self.cursor, base)), d))

    def enter(self) -> bool:
        """Enter / phím cách / chuột phải."""
        a = self.ask
        if a is None:
            if self.last_command:
                self.run(self.last_command)
            return True
        if a.kind == "select":
            self._step(list(self._picked))
        else:
            self._step(a.default if a.default is not None else ENTER)
        return True

    def point(self, p):
        if self.ask is not None and self.ask.kind in ("point", "corner"):
            self.memory["last"] = p
            self._step(sk.P(*p))

    def pick(self, pick: Pick):
        if self.ask is not None and self.ask.kind == "pick":
            self._step(pick)

    def all_ids(self, ask: Ask | None = None) -> list:
        ids = [e.id for e in self.design.ents if e.view == self.view] if ask is None or ask.ents else []
        return ids + ([p.id for p in self.design.parts if p.visible] if ask is None or ask.parts else [])

    def toggle(self, ids, add: bool):
        """Thêm / bớt vào tập đang chọn (trong lệnh hoặc ngoài lệnh)."""
        a = self.ask
        if a is not None and a.kind == "select":
            ids = [i for i in ids if (a.parts if isinstance(i, str) else a.ents)]
            for i in ids:
                if add and i not in self._picked:
                    self._picked.append(i)
                elif not add and i in self._picked:
                    self._picked.remove(i)
        elif a is None:
            self.selection = self.selection | set(ids) if add else self.selection - set(ids)

    @property
    def chosen(self) -> set:
        """Những gì phải tô sáng."""
        return self.selection | set(self._picked)

    def preview(self, p) -> list:
        """Nét kéo theo chuột của câu hỏi hiện tại."""
        self.cursor = p
        a = self.ask
        if a is None or a.ghost is None:
            return []
        try:
            return [c for c in a.ghost(p) if c]
        except (SketchError, ZeroDivisionError, OverflowError, ValueError):
            return []

    # ---------------------------------------------------------------- tiện ích cho lệnh
    def curve_of(self, i):
        e = self.design.ent(i)
        return e.cur if e else None

    def others(self, i=None) -> list:
        """Mọi nét trên hình đang vẽ trừ nét i, kể cả nét chiếu của khối."""
        return [e.cur for e in self.design.ents if e.view == self.view and e.id != i] + list(self.refs(self.view))

    def move_items(self, ids, m, t, copy=False) -> list:
        """Biến đổi 2D trên hình đang vẽ: nét thì đổi nét, linh kiện thì đổi cả khối."""
        q, s = ds.lift(self.view, m, t)
        out = []
        for i in ids:
            e = self.design.ent(i) if isinstance(i, int) else None
            if e is not None:
                new = sk.transform(e.cur, m, t)
                out += self.design.add(e.view, new) if copy else self.design.swap(i, [new])
            elif self.design.part(i):
                p = self.design.part(i)
                moved = ds.transform_part(p, q, s)
                if copy:
                    out.append(self.design.copy_part(p, moved.features).id)
                else:
                    self.design.update_part(moved)
                    out.append(i)
        return out

    def ghosts(self, ids) -> list:
        """Nét của các mục đang chọn trên hình đang vẽ, để kéo xem trước."""
        out = [self.curve_of(i) for i in ids if isinstance(i, int)]
        parts = [i for i in ids if isinstance(i, str)]
        return [c for c in out if c] + (list(self.refs(self.view, parts)) if parts else [])


def _num(s: str) -> float:
    s = s.strip()
    m = re.fullmatch(r"([-+]?[\d.]+)/([\d.]+)", s)
    v = float(m[1]) / float(m[2]) if m and float(m[2]) else float(s)
    if not math.isfinite(v):
        raise ValueError(s)
    return v


def _is_number(s: str) -> bool:
    try:
        _num(s)
        return True
    except ValueError:
        return False


# ======================================================================== lệnh vẽ
def _line(e: Engine):
    p = yield Ask("point", "Điểm đầu:")
    if p is ENTER:
        p = e.memory["last"]
    pts, ids = [p], []
    while True:
        keys = (("C",) if len(pts) > 2 else ()) + (("U",) if len(pts) > 1 else ())
        q = yield Ask("point", "Điểm tiếp theo:", pts[-1], keys, ghost=lambda c: [("L", pts[-1], c)])
        if q is ENTER:
            return
        if q == "C":
            e.design.add(e.view, ("L", pts[-1], pts[0]))
            return
        if q == "U":
            pts.pop()
            e.design.remove([ids.pop()])
            continue
        if sk.dist(q, pts[-1]) < 1e-9:
            continue
        ids += e.design.add(e.view, ("L", pts[-1], q))
        pts.append(q)


def _pline(e: Engine):
    p = yield Ask("point", "Điểm đầu:")
    if p is ENTER:
        return
    v = [(*p, 0.0)]
    arc = False

    def heading():
        ps = sk.prims(("W", tuple(v), False))
        return sk.tangent(ps[-1], 1) if ps else (1.0, 0.0)

    def closed_by(q):
        b = sk.tangent_arc(v[-1][:2], heading(), q) if arc else 0.0
        return (*v[:-1], (*v[-1][:2], b))

    while True:
        def ghost(c):
            return [("W", (*closed_by(c), (*c, 0.0)), False)]
        keys = (("L",) if arc else ("A",)) + (("C", "U") if len(v) > 1 else ())
        q = yield Ask("point", "Điểm cuối của cung:" if arc else "Điểm tiếp theo:", v[-1][:2], keys, ghost=ghost)
        if q in ("A", "L"):
            arc = q == "A"
            continue
        if q == "U":
            v.pop()
            v[-1] = (*v[-1][:2], 0.0)
            continue
        if q == "C" or q is ENTER:
            if len(v) > 1:
                done = closed_by(v[0][:2]) if q == "C" else tuple(v)
                e.design.add(e.view, ("W", done, q == "C"))
            return
        if sk.dist(q, v[-1][:2]) > 1e-9:
            v = [*closed_by(q), (*q, 0.0)]


def _rectang(e: Engine):
    p = yield Ask("point", "Góc thứ nhất:", keys=("F",))
    r = 0.0
    if p == "F":
        r = yield Ask("number", "Bán kính bo góc <0>:", default=0.0)
        p = yield Ask("point", "Góc thứ nhất:")
    if p is ENTER:
        return

    def make(q):
        c = sk.rectangle(p, q)
        return sk.poly_corners(c, lambda a, pa, b, pb: sk.fillet(a, pa, b, pb, r))[0] if r > 0 else c
    q = yield Ask("point", "Góc đối diện:", p, ("D",), ghost=lambda c: [make(c)], ortho=False)
    if q == "D":
        w = yield Ask("number", "Chiều dài (ngang):")
        h = yield Ask("number", "Chiều rộng (dọc):")
        if ENTER in (w, h):
            return
        q = yield Ask("point", "Bấm phía đặt hình:", p, ghost=lambda c: [make(_toward(p, c, w, h))], ortho=False)
        q = _toward(p, q if q is not ENTER else sk.add(p, (1, 1)), w, h)
    if q is not ENTER:
        e.design.add(e.view, make(q))


def _toward(p, c, w, h):
    return (p[0] + (w if c[0] >= p[0] else -w), p[1] + (h if c[1] >= p[1] else -h))


def _circle(e: Engine):
    c = yield Ask("point", "Tâm đường tròn:", keys=("2P", "3P", "T"))
    if c is ENTER:
        return
    if c == "2P":
        a = yield Ask("point", "Đầu thứ nhất của đường kính:")
        if a is ENTER:
            return
        two = lambda q: ("C", sk.mul(sk.add(a, q), 0.5), sk.dist(a, q) / 2)  # noqa: E731
        b = yield Ask("point", "Đầu thứ hai của đường kính:", a, ghost=lambda q: [two(q)])
        if b is not ENTER and sk.dist(a, b) > 1e-9:
            e.design.add(e.view, two(b))
        return
    if c == "3P":
        pts = []
        for k in range(3):
            q = yield Ask("point", "Điểm trên đường tròn:", pts[-1] if pts else None,
                          ghost=(lambda q: [_round3(pts[0], pts[1], q)]) if k == 2 else None, ortho=False)
            if q is ENTER:
                return
            pts.append(q)
        e.design.add(e.view, _round3(*pts))
        return
    if c == "T":
        a = yield Ask("pick", "Nét tiếp xúc thứ nhất:", parts=False)
        b = yield Ask("pick", "Nét tiếp xúc thứ hai:", parts=False)
        if ENTER in (a, b) or not (a.cur and b.cur):
            return
        r = yield Ask("number", "Bán kính:", default=e.memory["circle"])
        a1, b1 = (next(iter(sorted(sk.prims(x.cur), key=lambda s: sk.nearest(_one(s), x.at)[0]))) for x in (a, b))
        arc = sk.fillet(_one(a1), a.at, _one(b1), b.at, r)[2]
        e.memory["circle"] = r
        e.design.add(e.view, ("C", arc[1], r))
        return
    r = yield Ask("point", _d("Bán kính", e.memory["circle"]), c, ("D",), e.memory["circle"], number=True,
                  ghost=lambda q: [("C", c, sk.dist(c, q))])
    if r == "D":
        r = yield Ask("point", _d("Đường kính", 2 * e.memory["circle"]), c, (), 2 * e.memory["circle"], number=True,
                      ghost=lambda q: [("C", c, sk.dist(c, q) / 2)])
        r = r / 2 if isinstance(r, float) else sk.dist(c, r) / 2
    r = r if isinstance(r, float) else sk.dist(c, r)
    if r <= 1e-9:
        raise SketchError("Bán kính phải lớn hơn 0.")
    e.memory["circle"] = r
    e.design.add(e.view, ("C", c, r))


def _d(label: str, value) -> str:
    return tr("{label} <{v}>:", label=tr(label), v=f"{value:g}")


def _one(prim):
    return sk.curve([prim])


def _round3(a, b, c):
    m = sk.center3(a, b, c)
    return ("C", m, sk.dist(m, a))


def _arc(e: Engine):
    a = yield Ask("point", "Điểm đầu cung:", keys=("C",))
    if a is ENTER:
        return
    if a == "C":
        c = yield Ask("point", "Tâm cung:")
        a = yield Ask("point", "Điểm đầu cung:", c)
        if ENTER in (c, a):
            return
        yield from _arc_center(e, c, a)
        return
    m = yield Ask("point", "Điểm thứ hai của cung:", a, ("C", "E"), ghost=lambda q: [("L", a, q)], ortho=False)
    if m is ENTER:
        return
    if m == "C":
        c = yield Ask("point", "Tâm cung:", a)
        if c is not ENTER:
            yield from _arc_center(e, c, a)
        return
    if m == "E":
        b = yield Ask("point", "Điểm cuối cung:", a, ghost=lambda q: [("L", a, q)])
        if b is ENTER:
            return

        def by_radius(r):
            half = sk.dist(a, b) / 2
            if abs(r) < half - 1e-9:
                raise SketchError("Bán kính nhỏ hơn nửa khoảng cách 2 đầu cung.")
            h = math.sqrt(max(r * r - half * half, 0.0)) * (1 if r > 0 else -1)
            c = sk.add(sk.mul(sk.add(a, b), 0.5), sk.mul(sk.perp(sk.unit(sk.sub(b, a))), h))
            return ("A", c, abs(r), sk.angle(c, a) % sk.TAU, (sk.angle(c, b) - sk.angle(c, a)) % sk.TAU)
        r = yield Ask("point", "Bán kính cung (âm = cung lớn):", b, number=True, ghost=lambda q: [by_radius(sk.dist(b, q))],
                      ortho=False)
        if r is not ENTER:
            e.design.add(e.view, by_radius(r if isinstance(r, float) else sk.dist(b, r)))
        return
    b = yield Ask("point", "Điểm cuối cung:", m, ghost=lambda q: [sk.arc3(a, m, q)], ortho=False)
    if b is not ENTER:
        e.design.add(e.view, sk.arc3(a, m, b))


def _arc_center(e: Engine, c, a):
    r, a0 = sk.dist(c, a), sk.angle(c, a)
    if r < 1e-9:
        raise SketchError("Bán kính phải lớn hơn 0.")
    make = lambda t: ("A", c, r, a0 % sk.TAU, t % sk.TAU)  # noqa: E731
    b = yield Ask("point", "Điểm cuối cung, hoặc gõ góc quét:", c, number=True,
                  ghost=lambda q: [make(sk.angle(c, q) - a0)])
    if b is ENTER:
        return
    t = math.radians(b) if isinstance(b, float) else sk.angle(c, b) - a0
    if t < 0 and isinstance(b, float):                    # góc âm: quét theo chiều kim đồng hồ
        a0, t = a0 + t, -t
    if t % sk.TAU < 1e-9:
        raise SketchError("Góc quét phải khác 0.")
    e.design.add(e.view, ("A", c, r, a0 % sk.TAU, t % sk.TAU))


def _ellipse(e: Engine):
    c = yield Ask("point", "Tâm elip:")
    if c is ENTER:
        return
    a = yield Ask("point", "Đầu trục thứ nhất:", c, ghost=lambda q: [("L", c, q)])
    if a is ENTER:
        return
    major = sk.sub(a, c)
    size = math.hypot(*major)
    if size < 1e-9:
        raise SketchError("Bán kính phải lớn hơn 0.")
    b = yield Ask("point", "Nửa trục còn lại:", c, number=True, ghost=lambda q: [sk.ellipse(c, major, sk.dist(c, q) / size)],
                  ortho=False)
    if b is not ENTER:
        e.design.add(e.view, sk.ellipse(c, major, (b if isinstance(b, float) else sk.dist(c, b)) / size))


def _polygon(e: Engine):
    n = yield Ask("number", _d("Số cạnh", e.memory["polygon"]), default=float(e.memory["polygon"]))
    n = int(round(n))
    if not 3 <= n <= 1024:
        raise SketchError("Số cạnh phải từ 3 tới 1024.")
    e.memory["polygon"] = n
    c = yield Ask("point", "Tâm đa giác:")
    if c is ENTER:
        return
    how = yield Ask("number", "Nội tiếp [I] hay ngoại tiếp [C] đường tròn <I>:", keys=("I", "C"), default="I")
    out = how == "C"
    make = lambda q: sk.polygon(c, q, n, out)  # noqa: E731
    r = yield Ask("point", "Bán kính đường tròn:", c, number=True, ghost=lambda q: [make(q)])
    if r is not ENTER:                                    # gõ số: 1 cạnh nằm ngang phía dưới như AutoCAD
        flat = -math.pi / 2 if out else -math.pi / 2 + math.pi / n
        e.design.add(e.view, make(sk.polar(c, r, flat) if isinstance(r, float) else r))


# ======================================================================== lệnh sửa
def _select(e: Engine, text="Chọn đối tượng, Enter khi xong:", **kw):
    ids = yield Ask("select", text, **kw)
    return [i for i in ids if e.design.ent(i) or e.design.part(i)] if isinstance(ids, list) else []


def _erase(e: Engine):
    e.design.remove((yield from _select(e)))


def _move(e: Engine, copy=False):
    ids = yield from _select(e)
    if not ids:
        return
    base = yield Ask("point", "Điểm gốc để dời:")
    if base is ENTER:
        return
    shapes = e.ghosts(ids)
    ident = ((1.0, 0.0), (0.0, 1.0))
    while True:
        q = yield Ask("point", "Điểm đặt tiếp theo, Enter để xong:" if copy else "Điểm đến:", base,
                      ghost=lambda c: [("L", base, c)] + [sk.move(s, sk.sub(c, base)) for s in shapes])
        if q is ENTER:
            return
        e.move_items(ids, ident, sk.sub(q, base), copy)
        if not copy:
            return


def _copy(e: Engine):
    return _move(e, True)


def _rotate(e: Engine):
    ids = yield from _select(e)
    if not ids:
        return
    c = yield Ask("point", "Tâm xoay:")
    if c is ENTER:
        return
    shapes, copy = e.ghosts(ids), False
    spin = lambda q: [sk.transform(s, *sk.rotation(sk.angle(c, q), c)) for s in shapes]  # noqa: E731
    while True:
        a = yield Ask("point", "Góc xoay (độ, dương = ngược kim đồng hồ):", c, ("C",), number=True,
                      ghost=lambda q: [("L", c, q), *spin(q)])
        if a != "C":
            break
        copy = True
    if a is ENTER:
        return
    a = math.radians(a) if isinstance(a, float) else sk.angle(c, a)
    quarter = round(a / (math.pi / 2))
    m, t = sk.rotation(a, c)
    if abs(a - quarter * math.pi / 2) < 1e-9:             # 90°, 180°…: số tròn tuyệt đối, khối còn sửa được ở hình khác
        s, k = ((0, 1), (1, 0), (0, -1), (-1, 0))[quarter % 4]
        m, t = sk.about(((float(k), float(-s)), (float(s), float(k))), c)
    e.move_items(ids, m, t, copy)


def _scale(e: Engine):
    ids = yield from _select(e, "Chọn nét cần phóng to / thu nhỏ, Enter khi xong:", parts=False)
    if not ids:
        return
    c = yield Ask("point", "Điểm gốc:")
    if c is ENTER:
        return
    shapes = e.ghosts(ids)
    k = yield Ask("point", "Hệ số phóng:", c, number=True, ghost=lambda q: [
        sk.transform(s, *sk.scaling(max(sk.dist(c, q), 1e-6), c)) for s in shapes], ortho=False)
    if k is ENTER:
        return
    k = k if isinstance(k, float) else sk.dist(c, k)
    if k <= 1e-9:
        raise SketchError("Hệ số phóng phải lớn hơn 0.")
    m, t = sk.scaling(k, c)
    for i in ids:
        e.design.swap(i, [sk.transform(e.curve_of(i), m, t)])


def _mirror(e: Engine):
    ids = yield from _select(e)
    if not ids:
        return
    a = yield Ask("point", "Điểm thứ nhất của trục đối xứng:")
    if a is ENTER:
        return
    shapes = e.ghosts(ids)
    b = yield Ask("point", "Điểm thứ hai của trục đối xứng:", a, ghost=lambda q: [("L", a, q)] + [
        sk.transform(s, *sk.mirroring(a, q)) for s in shapes])
    if b is ENTER or sk.dist(a, b) < 1e-9:
        return
    gone = yield Ask("number", "Xoá hình gốc? [Y/N] <N>:", keys=("Y", "N"), default="N")
    m, t = sk.mirroring(a, b)
    if abs(a[0] - b[0]) < 1e-9 or abs(a[1] - b[1]) < 1e-9:
        m, t = sk.about(tuple(tuple(float(round(x)) for x in r) for r in m), a)
    e.move_items(ids, m, t, gone != "Y")


def _offset(e: Engine):
    d = yield Ask("number", _d("Khoảng cách", e.memory["offset"]), default=e.memory["offset"])
    if d <= 0:
        raise SketchError("Khoảng cách phải lớn hơn 0.")
    e.memory["offset"] = d
    while True:
        p = yield Ask("pick", "Chọn nét cần dời song song, Enter để xong:")
        if p is ENTER:
            return
        if p.cur is None or p.cur[0] == "P":
            continue
        q = yield Ask("point", "Bấm phía cần dời sang:", ghost=lambda c: [sk.offset(p.cur, d, c)])
        if q is ENTER:
            return
        try:
            e.design.add(e.view, sk.offset(p.cur, d, q))
        except SketchError as err:
            e.log(tr("Lỗi: {e}", e=tr(str(err))))


def _trim(e: Engine, extend=False):
    """Kiểu nhanh của AutoCAD 2021 trở lên: mọi nét đều là biên, bấm khúc nào bỏ khúc đó; giữ Shift để đổi TRIM <-> EXTEND."""
    steps = []
    while True:
        p = yield Ask("pick", "Bấm đầu nét cần kéo dài (giữ Shift = cắt), Enter để xong:" if extend else
                      "Bấm khúc cần cắt bỏ (giữ Shift = kéo dài), Enter để xong:", keys=("U",) if steps else (), parts=False)
        if p is ENTER:
            return
        if p == "U":
            e.design.state = steps.pop()
            continue
        if not isinstance(p.id, int) or e.curve_of(p.id) is None:
            continue
        cur, before = e.curve_of(p.id), e.design.state
        if extend != p.shift:
            got = sk.extend(cur, p.at, e.others(p.id))
            if got is None:
                e.log(tr("Không có nét nào để kéo dài tới."))
                continue
            e.design.swap(p.id, [got])
        else:
            e.design.swap(p.id, sk.trim(cur, p.at, e.others(p.id)))
        steps.append(before)


def _extend(e: Engine):
    return _trim(e, True)


def _corner(e: Engine, what: str, make):
    """Phần chung của FILLET / CHAMFER sau khi đã có kích thước."""
    a = yield Ask("pick", "Chọn nét thứ nhất:", keys=("R" if what == "fillet" else "D", "P"), parts=False)
    if a in ("R", "D") or a is ENTER:
        return a
    if a == "P":
        w = yield Ask("pick", "Chọn đa tuyến:", parts=False)
        if w is not ENTER and isinstance(w.id, int):
            new, n = sk.poly_corners(e.curve_of(w.id), make)
            e.design.swap(w.id, [new])
            e.log(tr("Đã làm {n} góc.", n=n))
        return ENTER
    b = yield Ask("pick", "Chọn nét thứ hai:", parts=False)
    if b is ENTER or not isinstance(a.id, int) or not isinstance(b.id, int):
        return ENTER
    ca, cb = e.curve_of(a.id), e.curve_of(b.id)
    if a.id == b.id:
        if ca[0] != "W":
            raise SketchError("Phải chọn 2 nét khác nhau.")
        n = len(sk.prims(ca))
        i, j = (min(int(sk.nearest(ca, x.at)[2]), n - 1) for x in (a, b))
        e.design.swap(a.id, [sk.poly_corner(ca, i, j, make)])
        return ENTER
    na, nb, mid = make(ca, a.at, cb, b.at)
    e.design.swap(a.id, [na])
    e.design.swap(b.id, [nb])
    e.design.add(e.view, mid)
    return ENTER


def _fillet(e: Engine):
    while True:
        r = e.memory["fillet"]
        e.log(tr("Bán kính bo hiện tại = {r}", r=f"{r:g}"))
        got = yield from _corner(e, "fillet", lambda a, pa, b, pb: sk.fillet(a, pa, b, pb, r))
        if got != "R":
            return
        new = yield Ask("number", _d("Bán kính bo", r), default=r)
        if new < 0:
            raise SketchError("Bán kính không được âm.")
        e.memory["fillet"] = new


def _chamfer(e: Engine):
    while True:
        d1, d2 = e.memory["chamfer"]
        e.log(tr("Khoảng vát hiện tại = {a}, {b}", a=f"{d1:g}", b=f"{d2:g}"))
        got = yield from _corner(e, "chamfer", lambda a, pa, b, pb: sk.chamfer(a, pa, b, pb, d1, d2))
        if got != "D":
            return
        x = yield Ask("number", _d("Khoảng vát thứ nhất", d1), default=d1)
        y = yield Ask("number", _d("Khoảng vát thứ hai", x), default=x)
        if min(x, y) < 0:
            raise SketchError("Khoảng vát không được âm.")
        e.memory["chamfer"] = (x, y)


def _explode(e: Engine):
    for i in (yield from _select(e, parts=False)):
        cur = e.curve_of(i)
        if cur[0] == "W":
            e.design.swap(i, [sk.curve([p]) for p in sk.prims(cur)])


def _join(e: Engine):
    ids = yield from _select(e, "Chọn các nét cần nối, Enter khi xong:", parts=False)
    if len(ids) < 2:
        return
    before = len(ids)
    by_view: dict = {}
    for i in ids:
        by_view.setdefault(e.design.ent(i).view, []).append(i)
    after = 0
    for view, group in by_view.items():
        got = sk.join([e.curve_of(i) for i in group])
        e.design.remove(group)
        e.design.add(view, *got)
        after += len(got)
    e.log(tr("{a} nét nối thành {b} nét.", a=before, b=after))


def _stretch(e: Engine):
    a = yield Ask("corner", "Góc thứ nhất của khung bao phần cần kéo:")
    if a is ENTER:
        return
    b = yield Ask("corner", "Góc đối diện:", a)
    if b is ENTER:
        return
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    ids = [x.id for x in e.design.ents if x.view == e.view and sk.in_box(x.cur, lo, hi, True)]
    if not ids:
        raise SketchError("Không có nét nào trong khung.")
    base = yield Ask("point", "Điểm gốc để kéo:")
    if base is ENTER:
        return
    shapes = [e.curve_of(i) for i in ids]
    q = yield Ask("point", "Điểm đến:", base, ghost=lambda c: [sk.stretch(s, lo, hi, sk.sub(c, base)) for s in shapes])
    if q is not ENTER:
        for i, s in zip(ids, shapes):
            e.design.swap(i, [sk.stretch(s, lo, hi, sk.sub(q, base))])


def _array(e: Engine):
    ids = yield from _select(e)
    if not ids:
        return
    kind = yield Ask("number", "Kiểu mảng: chữ nhật [R] hay tròn [P] <R>:", keys=("R", "P"), default="R")
    ident = ((1.0, 0.0), (0.0, 1.0))
    if kind == "P":
        c = yield Ask("point", "Tâm mảng:")
        n = yield Ask("number", "Tổng số hình (kể cả hình gốc) <4>:", default=4.0)
        full = yield Ask("number", "Góc rải <360>:", default=360.0)
        n = _count(n)
        if c is ENTER or n < 2:
            return
        step = full / n if abs(abs(full) - 360) < 1e-9 else full / (n - 1)
        for k in range(1, n):
            e.move_items(ids, *sk.rotation(math.radians(step * k), c), copy=True)
        return
    rows = _count((yield Ask("number", "Số hàng <1>:", default=1.0)))
    cols = _count((yield Ask("number", "Số cột <1>:", default=1.0)))
    dy = (yield Ask("number", "Khoảng cách hàng:", default=0.0)) if rows > 1 else 0.0
    dx = (yield Ask("number", "Khoảng cách cột:", default=0.0)) if cols > 1 else 0.0
    if (rows > 1 and not dy) or (cols > 1 and not dx):
        raise SketchError("Khoảng cách phải khác 0.")
    for i in range(rows):
        for j in range(cols):
            if i or j:
                e.move_items(ids, ident, (dx * j, dy * i), copy=True)


def _count(v) -> int:
    n = int(round(v))
    if not 1 <= n <= 500:
        raise SketchError("Số lượng phải từ 1 tới 500.")
    return n


def _dist(e: Engine):
    a = yield Ask("point", "Điểm thứ nhất:")
    if a is ENTER:
        return
    b = yield Ask("point", "Điểm thứ hai:", a, ghost=lambda q: [("L", a, q)], ortho=False)
    if b is not ENTER:
        d = sk.sub(b, a)
        e.log(tr("Khoảng cách = {d}, góc = {a}°, ngang = {x}, dọc = {y}", d=f"{sk.dist(a, b):.4g}" if sk.dist(a, b) < 1 else
                 f"{sk.dist(a, b):.3f}", a=f"{math.degrees(sk.angle(d)) % 360:.2f}", x=f"{abs(d[0]):.3f}", y=f"{abs(d[1]):.3f}"))


# ======================================================================== khối 3D
def _profile(e: Engine):
    ids = yield from _select(e, "Chọn biên dạng kín, Enter khi xong:", parts=False)
    ids = [i for i in ids if e.design.ent(i).view == e.view]
    if not ids:
        raise SketchError("Chưa chọn biên dạng nào trên hình đang vẽ.")
    curves = tuple(e.curve_of(i) for i in ids)
    sk.loops(list(curves))                                  # hở / chia nhánh thì báo ngay, chưa hỏi chiều cao
    return ids, curves


def _side(e: Engine, part) -> tuple[str, int, tuple | None]:
    """(tên trục, chiều về phía người nhìn, (thấp nhất, cao nhất) của linh kiện dọc trục đó)."""
    name, sign = ds.axis_of(e.view)
    box = ds.solid(part).box if part else None
    k = "XYZ".index(name)
    return name, sign, (box[0][k], box[1][k]) if box else None


def _face(e: Engine, name: str, span, default: float):
    """Hỏi toạ độ mặt bắt đầu; N / X = mặt nhỏ nhất / lớn nhất của linh kiện đang vẽ."""
    text = tr("Mặt bắt đầu theo trục {k} [N = mặt nhỏ nhất / X = mặt lớn nhất] <{v}>:" if span else
              "Mặt bắt đầu theo trục {k} <{v}>:", k=name, v=f"{default:g}")
    got = yield Ask("number", text, keys=("N", "X") if span else (), default=default)
    return span[0] if got == "N" else span[1] if got == "X" else got


def _extrude(e: Engine):
    ids, curves = yield from _profile(e)
    d = e.design
    part = d.active_part()
    name, sign, span = _side(e, part)
    start = yield from _face(e, name, span, 0.0)
    h = yield Ask("number", tr("Chiều cao đùn, dương = về phía người nhìn [M = thành linh kiện mới] <{v}>:",
                               v=f"{e.memory['height']:g}"), keys=("M",), default=e.memory["height"])
    if h == "M":
        part = None
        h = yield Ask("number", _d("Chiều cao đùn", e.memory["height"]), default=e.memory["height"])
    if abs(h) < 1e-9:
        raise SketchError("Chiều cao phải khác 0.")
    e.memory["height"] = abs(h)
    f = _feature(e, ADD, curves, start, h, sign)
    _apply(e, part, f, ids)


def _feature(e: Engine, op, curves, start: float, h: float, sign: int, through=False) -> Feature:
    w0 = start * sign                                       # toạ độ trên trục -> độ cao theo hướng người nhìn
    return Feature(op, ds.frame(e.view), curves, min(w0, w0 + h), max(w0, w0 + h), through)


def _apply(e: Engine, part, f: Feature, ids):
    """Thêm 1 bước vào linh kiện; dựng không được thì báo lỗi và giữ nguyên nét vẽ."""
    d = e.design
    features = (*(part.features if part else ()), f)
    err = ds._build(features).errors.get(len(features) - 1)
    if err:
        raise SketchError(err)
    if part is None:
        d.new_part(features=features)
    else:
        d.update_part(replace(part, features=features))
        d.active = part.id
    d.remove(ids)


def _cut(e: Engine):
    part = e.design.active_part()
    if part is None or ds.solid(part).shape is None:
        raise SketchError("Chưa có khối để cắt.")
    ids, curves = yield from _profile(e)
    name, sign, span = _side(e, part)
    start = yield from _face(e, name, span, span[1] if sign > 0 else span[0])
    h = yield Ask("number", tr("Chiều sâu cắt vào trong khối [T = xuyên suốt] <T>:"), keys=("T",), default="T")
    if h != "T" and abs(h) < 1e-9:
        raise SketchError("Chiều sâu phải khác 0.")
    f = _feature(e, CUT, curves, start, 0.0 if h == "T" else -h, sign, h == "T")
    _apply(e, part, f, ids)


def _origin(e: Engine):
    """Bắt điểm gốc của linh kiện vào gốc toạ độ (hoặc vào điểm khác)."""
    ids = yield from _select(e, "Chọn linh kiện, Enter khi xong:", ents=False)
    ids = [i for i in ids if ds.solid(e.design.part(i)).box]
    if not ids:
        return
    base = yield Ask("point", "Điểm gốc của linh kiện:")
    if base is ENTER:
        return
    boxes = [ds.solid(e.design.part(i)).box for i in ids]
    name, sign = ds.axis_of(e.view)
    k = "XYZ".index(name)
    lo, hi = min(b[0][k] for b in boxes), max(b[1][k] for b in boxes)
    shapes = e.ghosts(ids)
    q = yield Ask("point", "Điểm đặt <gốc toạ độ 0,0>:", base, default=O,
                  ghost=lambda c: [("L", base, c)] + [sk.move(s, sk.sub(c, base)) for s in shapes], ortho=False)
    how = yield Ask("number", tr("Theo trục {k}: đưa về 0 mặt nhỏ nhất [N], mặt lớn nhất [X], hay giữ nguyên [G] <N>:", k=name),
                    keys=("N", "X", "G"), default="N")
    depth = {"N": -lo, "X": -hi}.get(how, 0.0)
    t = np.array(ds.to_world(*sk.sub(q, base), e.view))
    t[k] = depth if how in ("N", "X", "G") else float(how)
    for i in ids:
        e.design.update_part(ds.transform_part(e.design.part(i), np.eye(3), t))


TURNS = {s + a: (a, -1 if s else 1) for a in "XYZ" for s in ("", "-")}


def _axes(e: Engine):
    """Đổi hướng trục X / Y / Z và gốc toạ độ khi vẽ giữa chừng mới thấy sai: xoay từng 90°, thấy ngay trên 5 hình."""
    d = e.design
    ids = yield from _select(e, "Chọn linh kiện cần đổi trục <tất cả, kể cả nét đang vẽ>:", ents=False)
    everything = not ids or len(set(ids)) == len(d.parts)       # đổi cả bản vẽ thì nét chưa thành khối cũng đi theo
    ids = [p.id for p in d.parts] if everything else ids
    if not ids and not d.ents:
        raise SketchError("Chưa có gì để đổi trục.")

    def apply(q, t):
        d.set_parts(ds.transform_part(p, q, t) if p.id in ids else p for p in d.parts)
        if everything:
            d.set_ents(ds.transform_ent(x, q, t) for x in d.ents)
        e.refit()

    def box():
        pts = [c for i in ids for c in ds.solid(d.part(i)).box or ()]
        for x in d.ents if everything else ():
            pts += [ds.to_world(*q, x.view) for q in sk.bbox([x.cur])]
        return np.min(pts, axis=0), np.max(pts, axis=0)

    while True:
        got = yield Ask("key", "Xoay quanh trục (Enter = xong):", keys=(*TURNS, "N", "G"),
                        choices=(*((k, f"{a} {'+' if s > 0 else '−'}90°") for k, (a, s) in TURNS.items()),
                                 ("N", "Góc về 0"), ("G", "Chọn gốc mới"), ("", "Xong")))
        if got is ENTER:
            return
        if got in TURNS:
            apply(ds.quarter(*TURNS[got]), np.zeros(3))
        elif got == "N":
            apply(np.eye(3), -box()[0])
        else:
            p = yield Ask("point", "Bấm điểm làm gốc toạ độ mới:")
            if p is ENTER:
                continue
            name, _ = ds.axis_of(e.view)
            k = "XYZ".index(name)
            how = yield Ask("key", tr("Theo trục {k}: đưa về 0 mặt nhỏ nhất [N], mặt lớn nhất [X], hay giữ nguyên [G] <N>:",
                                      k=name), keys=("N", "X", "G"), default="N",
                            choices=(("N", "Mặt nhỏ nhất"), ("X", "Mặt lớn nhất"), ("G", "Giữ nguyên")))
            t = -np.array(ds.to_world(*p, e.view))
            lo, hi = box()
            t[k] = {"N": -lo[k], "X": -hi[k]}.get(how, 0.0)
            apply(np.eye(3), t)


def _new_part(e: Engine):
    name = yield Ask("text", "Tên linh kiện mới (Enter = tự đặt):")
    p = e.design.new_part("" if name is ENTER else name)
    e.log(tr("Đang vẽ linh kiện {n}.", n=p.name))


# ======================================================================== dán / nhập
def paste(e: Engine, curves, base):
    """Dán các nét: hỏi điểm chèn như AutoCAD."""
    q = yield Ask("point", "Điểm chèn:", ghost=lambda c: [sk.move(s, sk.sub(c, base)) for s in curves[:2000]])
    if q is not ENTER:
        e.design.add(e.view, *[sk.move(s, sk.sub(q, base)) for s in curves])


def drag_grip(e: Engine, i: int, k: int):
    """Kéo chấm xanh của nét đang chọn."""
    cur = e.curve_of(i)
    base = sk.grips(cur)[k]
    q = yield Ask("point", "Điểm đến:", base, ghost=lambda c: [sk.drag_grip(cur, k, c)])
    if q is not ENTER:
        e.design.swap(i, [sk.drag_grip(cur, k, q)])


def _copy_clip(e: Engine):
    ids = yield from _select(e, parts=False)
    curves = [e.curve_of(i) for i in ids]
    if curves:
        lo, _ = sk.bbox(curves)
        e.clip = (curves, sk.P(*lo))
        e.log(tr("Đã chép {n} nét.", n=len(curves)))


def _paste_clip(e: Engine):
    if e.clip is None:
        raise SketchError("Chưa chép nét nào.")
    yield from paste(e, *e.clip)


def _undo(e: Engine):
    e.log(tr("Đã quay lại 1 bước.") if e.design.undo() else tr("Không còn gì để quay lại."))
    e._before = e.design.state
    return
    yield


def _redo(e: Engine):
    e.log(tr("Đã làm lại 1 bước.") if e.design.redo() else tr("Không còn gì để làm lại."))
    e._before = e.design.state
    return
    yield


COMMANDS = {
    "LINE": _line, "PLINE": _pline, "RECTANG": _rectang, "CIRCLE": _circle, "ARC": _arc, "ELLIPSE": _ellipse,
    "POLYGON": _polygon,
    "ERASE": _erase, "MOVE": _move, "COPY": _copy, "ROTATE": _rotate, "SCALE": _scale, "MIRROR": _mirror,
    "OFFSET": _offset, "TRIM": _trim, "EXTEND": _extend, "FILLET": _fillet, "CHAMFER": _chamfer, "EXPLODE": _explode,
    "JOIN": _join, "STRETCH": _stretch, "ARRAY": _array, "DIST": _dist,
    "EXTRUDE": _extrude, "CUT": _cut, "GOC": _origin, "HETRUC": _axes, "LKMOI": _new_part,
    "COPYCLIP": _copy_clip, "PASTECLIP": _paste_clip, "UNDO": _undo, "REDO": _redo,
}
SHORT = {
    "LINE": "L", "PLINE": "PL", "RECTANG": "REC RECTANGLE", "CIRCLE": "C", "ARC": "A", "ELLIPSE": "EL", "POLYGON": "POL",
    "ERASE": "E DELETE", "MOVE": "M", "COPY": "CO CP", "ROTATE": "RO", "SCALE": "SC", "MIRROR": "MI", "OFFSET": "O",
    "TRIM": "TR", "EXTEND": "EX", "FILLET": "F", "CHAMFER": "CHA", "EXPLODE": "X", "JOIN": "J", "STRETCH": "S",
    "ARRAY": "AR", "DIST": "DI", "EXTRUDE": "EXT DUN", "CUT": "CAT", "GOC": "G", "HETRUC": "HT TRUC",
    "LKMOI": "LK", "UNDO": "U",
}
ALIASES = {a: k for k in COMMANDS for a in (k, *SHORT.get(k, "").split())}
KEEP_SELECTION = {"COPYCLIP", "GRIP"}
