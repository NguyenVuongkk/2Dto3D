"""Lệnh vẽ: LINE, PLINE, CIRCLE, ARC, RECTANG, POLYGON, ELLIPSE, TEXT, MTEXT."""
from __future__ import annotations

import math

from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

from .. import sketch_edit as se
from .. import sketch_geo as sk
from ..sketch_geo import TAU, SketchError, add, cross, dist, dot, mul, perp, sub
from . import shapes as sh
from .command import ENTER, Ask, Ctx, command, frame, heading, measured, need, rectangle, rubber
from .document import Draft, DraftError

SAME = 1e-6                     # mm – 2 điểm gần hơn mức này coi như trùng nhau
TEXT_HEIGHT = 2.5               # mm – chiều cao chữ khi chưa ghi chữ nào


def _apart(a, b) -> None:
    if dist(a, b) < SAME:
        raise SketchError("Hai điểm trùng nhau.")


def _size(c, v) -> float:
    """Số gõ vào, hoặc khoảng cách từ c tới điểm bấm."""
    return dist(c, v) if isinstance(v, tuple) else v


# ---------------------------------------------------------------- đường thẳng, đa tuyến

def _new_line(d: Draft, a, b):
    _apart(a, b)
    return sh.new_from(d, ("L", a, b))


@command("LINE", "L", text="Đường thẳng", group="Vẽ")
def line(ctx: Ctx):
    pts = [(yield from need(ctx, Ask("point", "Điểm đầu")))]
    while True:
        words = ("C", "U") if len(pts) > 2 else ("U",)
        got = yield Ask("point", "Điểm tiếp theo", words, base=pts[-1], preview=rubber(pts[-1]))
        if got is ENTER:
            return
        if got == "U":
            if ctx.take_back():
                pts.pop()
        elif got == "C":
            if dist(pts[-1], pts[0]) < SAME or ctx.attempt(_new_line, pts[-1], pts[0]):
                return
        elif ctx.attempt(_new_line, pts[-1], got):
            pts.append(got)


class _Path:
    """Đa tuyến đang vẽ: các đỉnh (x, y, bulge của đoạn đi ra) và nét của nó trong bản vẽ."""

    def __init__(self, start):
        self.v = [(*start, 0.0)]
        self.entity = None
        self.arc = False                    # đang vẽ cung

    @property
    def end(self) -> tuple:
        return self.v[-1][:2]

    def closable(self) -> bool:
        return len(self.v) > 2 or len(self.v) == 2 and (self.arc or self.v[0][2] != 0)

    def bulge(self, p) -> float:
        """Độ cong của đoạn từ đỉnh cuối tới p: cung nối trơn với đoạn trước."""
        _apart(self.end, p)
        if not self.arc:
            return 0.0
        heading = (1.0, 0.0)
        if len(self.v) > 1:
            heading = se._heading(sk.prims(("W", tuple(self.v[-2:]), False))[0], 1)
        way = sub(p, self.end)
        half = math.atan2(cross(heading, way), dot(heading, way))           # nửa góc quét
        if math.pi - abs(half) < 1e-6:
            raise SketchError("Không có cung tiếp tuyến đi tới điểm này.")
        return math.tan(half / 2)

    def preview(self, p) -> list:
        return [("W", ((*self.end, self.bulge(p)), (*p, 0.0)), False)]

    def extend(self, d: Draft, p) -> None:
        self._write(d, [*self.v[:-1], (*self.end, self.bulge(p)), (*p, 0.0)], False)

    def close(self, d: Draft) -> None:
        start = self.v[0][:2]
        v = self.v[:-1] if dist(self.end, start) < SAME else [*self.v[:-1], (*self.end, self.bulge(start))]
        if not _encloses(("W", tuple(v), True)):
            raise SketchError("Đa tuyến này khép lại thì không có diện tích.")
        self._write(d, v, True)

    def _write(self, d: Draft, v: list, closed: bool) -> None:
        cur = ("W", tuple(v), closed)
        if self.entity:
            d.change(self.entity, locked=True)              # layer hiện hành đang khoá vẫn vẽ tiếp được
            sh.write_curve(self.entity, cur)
        else:
            self.entity = sh.new_from(d, cur)
        self.v = v

    def take_back(self) -> None:
        self.v = [*self.v[:-2], (*self.v[-2][:2], 0.0)]
        if len(self.v) == 1:
            self.entity = None


def _encloses(cur) -> bool:
    """Nét kín có bao được vùng nào không, kể cả khi tự cắt (hình số 8)."""
    pts = sk.points(cur)
    pts[-1] = pts[0]                        # cung về điểm đầu còn lệch phần lẻ rất nhỏ
    ring = LineString(pts)
    return sum(p.area for p in polygonize(unary_union(ring))) > SAME * ring.length


@command("PLINE", "PL", text="Đa tuyến", group="Vẽ")
def pline(ctx: Ctx):
    path = _Path((yield from need(ctx, Ask("point", "Điểm đầu"))))
    while True:
        words = ("L" if path.arc else "A", *(("C",) if path.closable() else ()), "U")
        text = "Điểm cuối của cung" if path.arc else "Điểm tiếp theo"
        got = yield Ask("point", text, words, base=path.end, preview=path.preview)
        if got is ENTER:
            return
        if path.entity and path.entity not in ctx.draft:
            ctx.say("Đa tuyến đang vẽ không còn trong bản vẽ, lệnh dừng ở đây.")
            return
        if got in ("A", "L"):
            path.arc = got == "A"
        elif got == "U":
            if ctx.take_back():
                path.take_back()
        elif got == "C":
            if ctx.attempt(path.close):
                return
        else:
            ctx.attempt(path.extend, got)


# ---------------------------------------------------------------- đường tròn, cung, ellipse

def _circle(c, r: float) -> tuple:
    se._positive(r, "Bán kính phải lớn hơn 0.")
    return "C", c, r


def _circle2(a, b) -> tuple:
    return _circle(mul(add(a, b), 0.5), dist(a, b) / 2)


def _circle3(a, b, p) -> tuple:
    c = sk.center3(a, b, p)
    return _circle(c, dist(c, a))


@command("CIRCLE", "C", text="Đường tròn", group="Vẽ")
def circle(ctx: Ctx):
    c = yield from need(ctx, Ask("point", "Tâm đường tròn", ("2P", "3P")))
    if c in ("2P", "3P"):
        yield from _circle_through(ctx, int(c[0]))
        return
    for word, text, k in (("D", "Bán kính", 1), (None, "Đường kính", 0.5)):
        def shape(v, k=k):
            return _circle(c, _size(c, v) * k)

        ask = Ask("number", text, (word,) if word else (), base=c, points=True, preview=lambda p: [("L", c, p), shape(p)])
        if (yield from need(ctx, ask, lambda v: ctx.do(sh.new_from, shape(v)))) != "D":
            return


def _circle_through(ctx: Ctx, n: int):
    a = yield from need(ctx, Ask("point", "Điểm thứ nhất"))
    if n == 2:
        pts, make = (a,), _circle2
    else:
        b = yield from need(ctx, Ask("point", "Điểm thứ hai", base=a, preview=rubber(a)), lambda p: _apart(a, p) or p)
        pts, make = (a, b), _circle3
    yield from need(ctx, Ask("point", "Điểm cuối", base=pts[-1], preview=lambda p: [make(*pts, p)]),
                    lambda p: ctx.do(sh.new_from, make(*pts, p)))


@command("ARC", "A", text="Cung tròn", group="Vẽ")
def arc(ctx: Ctx):
    a = yield from need(ctx, Ask("point", "Điểm đầu của cung", ("C",)))
    if a == "C":
        c = yield from need(ctx, Ask("point", "Tâm cung"))
        a = yield from need(ctx, Ask("point", "Điểm đầu của cung", base=c, preview=rubber(c)), lambda p: _apart(c, p) or p)

        def shape(p):
            _apart(c, p)
            return se.arc_center(c, a, p, False)            # ngược chiều kim đồng hồ như AutoCAD
        base, show = c, lambda p: [("L", c, p), shape(p)]
    else:
        b = yield from need(ctx, Ask("point", "Điểm trên cung", base=a, preview=rubber(a)), lambda p: _apart(a, p) or p)

        def shape(p):
            return sk.arc3(a, b, p)
        base, show = b, lambda p: [shape(p)]
    yield from need(ctx, Ask("point", "Điểm cuối của cung", base=base, preview=show), lambda p: ctx.do(sh.new_from, shape(p)))


def _axes(half, h: float) -> tuple[tuple, float]:
    """1 nửa trục (vector) và độ dài nửa trục kia -> (nửa trục dài, tỉ lệ ngắn / dài)."""
    size = math.hypot(*half)
    se._positive(h, "Bán kính phải lớn hơn 0.")
    return (half, h / size) if h <= size else (mul(perp(half), h / size), size / h)


def _new_ellipse(d: Draft, c, half, h: float):
    major, ratio = _axes(half, h)
    return d.add("ELLIPSE", {"center": c, "major_axis": major, "ratio": ratio, "start_param": 0, "end_param": TAU})


@command("ELLIPSE", "EL", text="Ellipse", group="Vẽ")
def ellipse(ctx: Ctx):
    a = yield from need(ctx, Ask("point", "Đầu thứ nhất của trục", ("C",)))
    if a == "C":
        c = yield from need(ctx, Ask("point", "Tâm ellipse"))
        b = yield from need(ctx, Ask("point", "Đầu của trục", base=c, preview=rubber(c)), lambda p: _apart(c, p) or p)
    else:
        b = yield from need(ctx, Ask("point", "Đầu thứ hai của trục", base=a, preview=rubber(a)), lambda p: _apart(a, p) or p)
        c = mul(add(a, b), 0.5)
    half = sub(b, c)
    yield from need(ctx, Ask("number", "Nửa độ dài trục kia", base=c, points=True,
                             preview=lambda p: [("L", c, p), sk.ellipse(c, *_axes(half, dist(c, p)))]),
                    lambda v: ctx.do(_new_ellipse, c, half, _size(c, v)))


# ---------------------------------------------------------------- chữ nhật, đa giác

@command("RECTANG", "REC", text="Chữ nhật", group="Vẽ")
def rectang(ctx: Ctx):
    a = yield from need(ctx, Ask("point", "Góc thứ nhất"))
    yield from need(ctx, Ask("point", "Góc đối diện", base=a, corner=True, preview=frame(a)),
                    lambda b: ctx.do(sh.new_from, rectangle(a, b)))


@command("POLYGON", "POL", text="Đa giác đều", group="Vẽ")
def polygon(ctx: Ctx):
    def count(n):
        se.polygon((0, 0), (1, 0), n)                       # báo lỗi khi số cạnh không hợp
        return int(n)

    n = yield from need(ctx, Ask("number", "Số cạnh", default=4), count)
    c = yield from need(ctx, Ask("point", "Tâm đa giác"))
    inside = (yield from need(ctx, Ask("word", "Nội tiếp (I) hay ngoại tiếp (C) đường tròn", ("I", "C"), default="I"))) == "I"
    half = math.pi / n

    def shape(v):
        """Bấm điểm: 1 đỉnh (nội tiếp) hoặc giữa 1 cạnh (ngoại tiếp) ở đó. Gõ bán kính: cạnh đáy nằm ngang."""
        r = _size(c, v)
        a = (sk.angle(c, v) + (0 if inside else half)) if isinstance(v, tuple) else half - math.pi / 2
        return sk.curve(se.polygon(c, sk.polar(c, r if inside else r / math.cos(half), a), n), True)

    yield from need(ctx, Ask("number", "Bán kính đường tròn", base=c, points=True, preview=lambda p: [("L", c, p), shape(p)]),
                    lambda v: ctx.do(sh.new_from, shape(v)))


# ---------------------------------------------------------------- chữ

def _text_height(ctx: Ctx):
    ask = Ask("number", "Chiều cao chữ", default=ctx.last.get("text_height", TEXT_HEIGHT), points=True)
    h = yield from measured(ctx, ask, dist, lambda v: se._positive(v, "Chiều cao chữ phải lớn hơn 0."))
    ctx.last["text_height"] = h
    return h


def _written(text: str) -> None:
    if not text.strip():
        raise DraftError("Chưa có chữ nào.")


@command("TEXT", "DT", text="Chữ 1 dòng", group="Vẽ")
def text(ctx: Ctx):
    p = yield from need(ctx, Ask("point", "Điểm đặt chữ"))
    h = yield from _text_height(ctx)
    turn = yield from need(ctx, Ask("number", "Góc nghiêng của chữ", default=0.0, base=p, points=True, preview=rubber(p)),
                           lambda v: heading(p, v) if isinstance(v, tuple) else v)

    def write(s):
        _written(s)
        ctx.do(Draft.add, "TEXT", {"insert": p, "height": h, "rotation": turn, "text": s})
    yield from need(ctx, Ask("text", "Nội dung chữ"), write)


@command("MTEXT", "T", "MT", text="Chữ nhiều dòng", group="Vẽ")
def mtext(ctx: Ctx):
    a = yield from need(ctx, Ask("point", "Góc thứ nhất của khung chữ"))
    b = yield from need(ctx, Ask("point", "Góc đối diện", base=a, corner=True, preview=frame(a)),
                        lambda p: sk.rectangle(a, p) and p)
    h = yield from _text_height(ctx)
    lines = []
    while (got := (yield Ask("text", "Dòng chữ tiếp theo, Enter để xong"))) is not ENTER:
        lines.append(got)
    if lines:
        content = "\\P".join(lines)
        _written(content)
        look = {"insert": (min(a[0], b[0]), max(a[1], b[1])), "char_height": h, "width": abs(a[0] - b[0]), "attachment_point": 1}
        ctx.do(Draft.add, "MTEXT", look, text=content)
