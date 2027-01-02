"""Lệnh sửa: ERASE, MOVE, COPY, ROTATE, MIRROR, SCALE, OFFSET, TRIM, EXTEND, FILLET, CHAMFER, EXPLODE, JOIN, STRETCH, ARRAY,
MATCHPROP, CHLAYER."""
from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import NamedTuple

import numpy as np

from .. import sketch_edit as se
from .. import sketch_geo as sk
from ..sketch_geo import TAU, SketchError, dist, sub
from . import edits as ed
from . import shapes as sh
from .command import (ENTER, ERRORS, MAX_GHOST, YES_NO, Ask, Ctx, box, command, frame, ghost, heading, layer_name, measured, need,
                      select, usable)
from .corners import TINY, curve_or_fail
from .document import Draft
from .space import _foot

MAX_PREVIEW = 30                            # đa tuyến nhiều đoạn hơn mức này thì chỉ xem trước offset gần đúng: tính đủ quá lâu


# ---------------------------------------------------------------- xoá, move, copy, stretch

def _erase(d: Draft, es: list) -> None:
    for e in es:
        d.remove(e)


@command("ERASE", "E", text="Xoá", group="Sửa")
def erase(ctx: Ctx):
    yield from select(ctx, "Chọn nét cần xoá", lambda es: ctx.do(_erase, es))


def _shift(ctx: Ctx, work: Callable, show: Callable, again: bool = False):
    """Hỏi điểm gốc, điểm đến rồi work(draft, độ dời); show(độ dời): hình xem trước. Enter ở điểm đến: lấy điểm gốc làm độ dời.
    again: đặt tiếp tới khi Enter."""
    p = yield from need(ctx, Ask("point", "Điểm gốc"))
    ask = Ask("point", "Điểm đến, Enter: lấy điểm gốc làm độ dời", base=p, preview=lambda q: [("L", p, q), *show(sub(q, p))])
    while True:
        got = yield ask
        if got is ENTER and ctx.own:
            return
        if ctx.attempt(work, p if got is ENTER else sub(got, p)):
            if got is ENTER or not again:
                return
            ask = Ask("point", "Điểm đến tiếp theo", base=p, preview=ask.preview)


@command("MOVE", "M", text="Move", group="Sửa")
def move(ctx: Ctx):
    es = yield from select(ctx, "Chọn nét cần move")
    shape = ghost(ctx, es)
    yield from _shift(ctx, lambda d, v: ed.move(d, es, v), lambda v: shape(t=v))


@command("COPY", "CO", "CP", text="Copy", group="Sửa")
def copy(ctx: Ctx):
    es = yield from select(ctx, "Chọn nét cần copy", locked=True)
    shape = ghost(ctx, es)
    yield from _shift(ctx, lambda d, v: ed.copy(d, es, v), lambda v: shape(t=v), again=True)


@command("STRETCH", "S", text="Stretch", group="Sửa")
def stretch(ctx: Ctx):
    chosen = set(usable(ctx, ctx.selection, locked=True))          # không còn nét nào thì chọn bằng khung trên mọi nét
    ctx.selection.clear()
    if chosen and not any(map(ctx.draft.editable, chosen)):
        ctx.say("Mọi nét đã chọn đều ở layer đang khoá, không stretch được.")
        return
    while True:
        a = yield from need(ctx, Ask("point", "Góc thứ nhất của khung trùm các đỉnh cần kéo"))
        b = yield from need(ctx, Ask("point", "Góc đối diện", base=a, corner=True, preview=frame(a)))
        es = ctx.space.window((max(a[0], b[0]), a[1]), (min(a[0], b[0]), b[1]))         # kiểu chạm khung
        es = ctx.held = usable(ctx, [e for e in es if not chosen or e in chosen])
        show = _stretch_ghost(ctx, es, a, b)
        if show:
            break
        ctx.say("Khung không trùm đỉnh nào kéo được.")
    yield from _shift(ctx, lambda d, v: ed.stretch(d, es, a, b, v), show)


def _stretch_ghost(ctx: Ctx, es: list, a, b) -> Callable | None:
    """Độ dời -> hình các nét bị kéo, cùng cách hiểu với `edits.stretch`; không kéo được nét nào thì None."""
    (x0, x1), (y0, y1) = sorted((a[0], b[0])), sorted((a[1], b[1]))

    def inside(pts) -> list[bool]:
        return [x0 - TINY <= p[0] <= x1 + TINY and y0 - TINY <= p[1] <= y1 + TINY for p in pts]

    whole, partly = [], []                  # nét dời cả; (nét chỉ dời vài đỉnh, đỉnh nào dời)
    for e in es:
        cur = sh.curve_of(e)
        if cur and cur[0] != "C":
            hit = inside(sk.ends(cur) if cur[0] in "LA" else cur[1])
            if any(hit) and not all(hit):
                partly.append((cur, hit))
        else:
            hit = inside([c[1] for c in sh.snap_curves(e) if c[0] in ("C", "CEN")] or ed._insert_point(e)
                         or ed._all_points(ctx.draft, e))
        if hit and all(hit):
            whole.append(e)
    if not whole and not partly:
        return None
    moved = ghost(ctx, whole)
    if len(partly) > MAX_GHOST:             # nhiều quá: chỉ kéo khung bao chung
        ring = box(np.array([p[:2] for cur, _ in partly for p in (sk.ends(cur) if cur[0] in "LA" else cur[1])]))[:-1].tolist()
        partly = [(("W", tuple((x, y, 0.0) for x, y in ring), True), inside(ring))]
    return lambda v: [*moved(t=v), *(ed._stretched(cur, hit, v) for cur, hit in partly)]


# ---------------------------------------------------------------- rotate, scale, mirror, mảng

class _Turn(NamedTuple):
    """Phần khác nhau giữa ROTATE và SCALE. Giá trị là góc (độ) hoặc tỉ lệ."""
    select: str
    base: str
    value: str
    ref: str                                # giá trị gốc khi chọn R
    new: str
    one: float                              # giá trị gốc mặc định
    measure: Callable                       # đo giữa 2 điểm
    combine: Callable                       # (giá trị mới, giá trị gốc) -> giá trị áp dụng
    check: Callable
    matrix: Callable
    work: Callable


ROTATE = _Turn("Chọn nét cần xoay", "Tâm xoay", "Góc xoay", "Góc gốc", "Góc mới", 0.0, heading, lambda new, ref: new - ref,
               lambda v: None, se._spin, ed.rotate)
SCALE = _Turn("Chọn nét cần scale", "Điểm gốc", "Tỉ lệ", "Chiều dài gốc", "Chiều dài mới", 1.0, dist, lambda new, ref: new / ref,
              lambda v: se._positive(v, "Tỉ lệ phải lớn hơn 0."), lambda k: ((k, 0), (0, k)), ed.scale)


def _turn(ctx: Ctx, how: _Turn):
    es = yield from select(ctx, how.select)
    c = yield from need(ctx, Ask("point", how.base))
    shape = ghost(ctx, es)
    keep, ref = False, None                 # giữ nét gốc; giá trị gốc nếu đã chọn R

    def value(v):
        v = how.measure(c, v) if isinstance(v, tuple) else v
        v = v if ref is None else how.combine(v, ref)
        how.check(v)
        return v

    def show(p):
        m = how.matrix(value(p))
        return [("L", c, p), *shape(m, se._about(m, c))]

    def apply(d: Draft, v):
        how.work(d, ed.copy(d, es, (0, 0)) if keep else es, c, v)

    while True:
        words = tuple(w for w, used in (("R", ref is not None), ("C", keep)) if not used)
        ask = Ask("number", how.value if ref is None else how.new, words, base=c, points=True, preview=show)
        got = yield from need(ctx, ask, lambda v: ctx.do(apply, value(v)))
        if got == "C":
            keep = True
        elif got == "R":
            ref = yield from measured(ctx, Ask("number", how.ref, default=how.one, points=True), how.measure, how.check)
        else:
            return


@command("ROTATE", "RO", text="Rotate", group="Sửa")
def rotate(ctx: Ctx):
    yield from _turn(ctx, ROTATE)


@command("SCALE", "SC", text="Scale", group="Sửa")
def scale(ctx: Ctx):
    yield from _turn(ctx, SCALE)


@command("MIRROR", "MI", text="Mirror", group="Sửa")
def mirror(ctx: Ctx):
    es = yield from select(ctx, "Chọn nét cần mirror", locked=True)
    a = yield from need(ctx, Ask("point", "Điểm thứ nhất của trục đối xứng"))
    shape = ghost(ctx, es)

    def show(p):
        x, y = sk.unit(sub(p, a))
        m = ((x * x - y * y, 2 * x * y), (2 * x * y, y * y - x * x))
        return [("L", a, p), *shape(m, se._about(m, a))]

    b = yield from need(ctx, Ask("point", "Điểm thứ hai của trục đối xứng", base=a, preview=show),
                        lambda p: sk.unit(sub(p, a)) and p)
    if (yield from need(ctx, Ask("word", "Xoá nét gốc?", YES_NO, default="K"))) == "K":
        ctx.do(ed.mirror, es, a, b)
        return
    stay = [e for e in es if not ctx.draft.editable(e)]

    def flip(d: Draft):
        ed.mirror(d, [e for e in es if e not in stay], a, b, keep=False)
        ed.mirror(d, stay, a, b)
    ctx.do(flip)
    if stay:
        ctx.say(f"Giữ lại {len(stay)} nét gốc ở layer đang khoá.")


def _not_zero(v: float) -> float:
    if abs(v) < 1e-6:
        raise SketchError("Khoảng cách phải khác 0.")
    return v


@command("ARRAY", "AR", text="Mảng", group="Sửa")
def array(ctx: Ctx):
    es = yield from select(ctx, "Chọn nét cần nhân mảng", locked=True)
    if (yield from need(ctx, Ask("word", "Mảng hàng cột (R) hay mảng tròn (P)", ("R", "P"), default="R"))) == "P":
        c = yield from need(ctx, Ask("point", "Tâm mảng"))
        n = yield from need(ctx, Ask("number", "Số phần tử, kể cả nét gốc"), partial(_count, 2))
        yield from need(ctx, Ask("number", "Góc trải (độ)", default=360.0), lambda v: ctx.do(ed.array_polar, es, c, n, v))
        return
    rows = yield from need(ctx, Ask("number", "Số hàng", default=1), partial(_count, 1))
    cols = yield from need(ctx, Ask("number", "Số cột", default=1), partial(_count, 1 if rows > 1 else 2))
    dy = (yield from need(ctx, Ask("number", "Khoảng cách hàng"), _not_zero)) if rows > 1 else 0.0
    dx = (yield from need(ctx, Ask("number", "Khoảng cách cột"), _not_zero)) if cols > 1 else 0.0
    ctx.do(ed.array_rect, es, rows, cols, dx, dy)


def _count(least: int, n: float) -> int:
    n = se._count(n)
    if n < least:
        raise SketchError("Mảng phải có từ 2 phần tử trở lên.")
    return n


# ---------------------------------------------------------------- offset, trim, extend

@command("OFFSET", "O", text="Offset", group="Sửa")
def offset(ctx: Ctx):
    size = yield from measured(ctx, Ask("number", "Khoảng offset", default=ctx.last.get("offset"), points=True), dist,
                               lambda v: se._positive(v, "Khoảng offset phải lớn hơn 0."))
    ctx.last["offset"] = size
    while True:
        got = yield Ask("pick", "Bấm nét cần offset", ("U",))
        if got is ENTER:
            return
        if got == "U":
            ctx.take_back()
            continue
        e = got.entity
        try:
            curve_or_fail(e)
        except SketchError as err:
            ctx.say(str(err))
            continue
        ctx.held = [e]
        yield from need(ctx, Ask("point", "Bấm về phía đặt nét mới", preview=_offset_preview(ctx, e, size)),
                        lambda p: ctx.do(ed.offset, e, size, p))
        ctx.held = []


def _offset_preview(ctx: Ctx, e, size: float) -> Callable:
    """Kết quả chỉ khác nhau ở phía nào của nét: mỗi phía tính 1 lần, trên 1 bản vẽ nháp."""
    cur = curve_or_fail(e)
    chain = [("A", *cur[1:], 0.0, TAU)] if cur[0] == "C" else sk.prims(cur)
    if len(chain) > MAX_PREVIEW:
        return _rough_offset(ctx.space.outline(e.dxf.handle)[0], size)
    sides, scratch = {}, Draft.new()

    def compute(p) -> list:
        try:
            with scratch.step("Thử"):
                return [sh.curve_of(x) for x in ed.offset(scratch, sh.new_from(scratch, cur), size, p)]
        except SketchError:
            return []

    def show(p) -> list:
        left = ed._on_left(chain, p)
        if left not in sides:
            sides[left] = compute(p)
        return sides[left]
    return show


def _rough_offset(pts: np.ndarray, size: float) -> Callable:
    """Xem trước offset của đường gấp khúc nhiều đỉnh: dời từng đỉnh, không cắt bỏ chỗ nét mới tự chồng lên nhau."""
    pts = pts[np.concatenate(([True], np.hypot(*np.diff(pts, axis=0).T) > TINY))]
    segs = np.hstack((pts[:-1], pts[1:]))
    way = np.diff(pts, axis=0)
    way /= np.hypot(*way.T)[:, None]
    left = np.column_stack((-way[:, 1], way[:, 0]))
    closed = dist(pts[0], pts[-1]) <= TINY
    before = np.concatenate((left[-1:] if closed else left[:1], left))
    after = np.concatenate((left, left[:1] if closed else left[-1:]))
    sharp = np.maximum(1 + (before * after).sum(axis=1), 0.2)           # góc rất nhọn: không kéo quá xa
    shift = (before + after) / sharp[:, None] * size

    def show(p) -> list:
        off = np.asarray(p, float) - _foot(segs, p)
        far = np.hypot(*off.T)
        near = far <= far.min() + 1e-9 * max(1.0, far.min())
        turn = way[near, 0] * off[near, 1] - way[near, 1] * off[near, 0]
        side = 1 if turn[np.abs(turn).argmax()] >= 0 else -1            # ở góc: theo đoạn mà p lệch khỏi nhiều hơn
        return [pts + shift * side]
    return show


def _cut_or_reach(ctx: Ctx, works: tuple, texts: tuple, word: str):
    """TRIM và EXTEND: bấm nét nào làm ngay nét đó, mọi nét đang hiện đều là biên. word: lần bấm sau dùng phép còn lại."""
    other = False
    while True:
        got = yield Ask("pick", texts[other], (word, "U"))
        if got is ENTER:
            return
        if got == word:
            other = not other
        elif got == "U":
            ctx.take_back()
        elif ctx.attempt(works[other], *got, space=ctx.space):
            other = False


CUT, REACH = "Bấm phần cần trim", "Bấm gần đầu cần extend"


@command("TRIM", "TR", text="Trim", group="Sửa")
def trim(ctx: Ctx):
    yield from _cut_or_reach(ctx, (ed.trim, ed.extend), (CUT, REACH), "E")


@command("EXTEND", "EX", text="Extend", group="Sửa")
def extend(ctx: Ctx):
    yield from _cut_or_reach(ctx, (ed.extend, ed.trim), (REACH, CUT), "T")


# ---------------------------------------------------------------- bo góc, chamfer

def _radius(ctx: Ctx):
    def keep(r):
        if r < 0:
            raise SketchError("Bán kính không được âm.")
        ctx.last["fillet"] = r
    yield from need(ctx, Ask("number", "Bán kính bo", default=ctx.last.get("fillet", 0.0)), keep)


def _distances(ctx: Ctx):
    def check(v):
        if v < 0:
            raise SketchError("Khoảng vát không được âm.")
        return v
    last = ctx.last.get("chamfer", (0.0, 0.0))[0]
    d1 = yield from need(ctx, Ask("number", "Khoảng vát trên nét thứ nhất", default=last), check)
    d2 = yield from need(ctx, Ask("number", "Khoảng vát trên nét thứ hai", default=d1), check)
    ctx.last["chamfer"] = d1, d2


def _corner(ctx: Ctx, word: str, setting: Callable, work: Callable):
    """FILLET và CHAMFER. setting(ctx): hỏi lại kích thước khi gõ `word`, lúc nào cũng gõ được; work(draft, nét 1, chỗ bấm 1,
    nét 2, chỗ bấm 2)."""
    many = False

    def first(got):
        curve_or_fail(got.entity)
        ctx.draft.check_editable(got.entity)
        return got

    while True:
        got = yield from need(ctx, Ask("pick", "Bấm nét thứ nhất", (word, "U") if many else (word, "M")), first)
        if got == word:
            yield from setting(ctx)
        elif got == "M":
            many = True
        elif got == "U":
            ctx.take_back()
        else:
            ctx.held = [got.entity]
            while True:
                two = yield from need(ctx, Ask("pick", "Bấm nét thứ hai", (word,)))
                if two == word:
                    yield from setting(ctx)
                elif ctx.attempt(work, *got, *two):
                    break
            ctx.held = []
            if not many:
                return


@command("FILLET", "F", text="Bo góc", group="Sửa")
def fillet(ctx: Ctx):
    ctx.say(f"Bán kính bo đang là {ctx.last.get('fillet', 0.0):g}.")
    yield from _corner(ctx, "R", _radius, lambda d, *picks: ed.fillet(d, *picks, ctx.last.get("fillet", 0.0)))


@command("CHAMFER", "CHA", text="Chamfer", group="Sửa")
def chamfer(ctx: Ctx):
    ctx.say("Khoảng vát đang là {:g} x {:g}.".format(*ctx.last.get("chamfer", (0.0, 0.0))))
    yield from _corner(ctx, "D", _distances, lambda d, *picks: ed.chamfer(d, *picks, *ctx.last.get("chamfer", (0.0, 0.0))))


# ---------------------------------------------------------------- explode, join

def _explodable(e) -> bool:
    return e.dxftype() not in ed.SIMPLE and hasattr(e, "virtual_entities")


@command("EXPLODE", "X", text="Explode", group="Sửa")
def explode(ctx: Ctx):
    while True:
        es = yield from select(ctx, "Chọn nét cần explode", fits=_explodable)
        try:
            ctx.do(ed.explode, es)
            return
        except ERRORS as err:
            ctx.say(str(err))
            if not isinstance(err, ed.LostChildren):
                continue
        if (yield Ask("word", "Vẫn phá?", YES_NO, default="K")) == "C":
            ctx.do(ed.explode, es, force=True)
        return


def _joinable(e) -> bool:
    cur = sh.curve_of(e)
    return cur is not None and not sk.is_closed(cur)


@command("JOIN", "J", text="Join", group="Sửa")
def join(ctx: Ctx):
    yield from select(ctx, "Chọn các nét cần nối", lambda es: ctx.do(ed.join, es), fits=_joinable)


# ---------------------------------------------------------------- thuộc tính, layer

def _has_look(e) -> bool:
    return all(map(e.dxf.is_supported, sh.LOOK))


@command("MATCHPROP", "MA", text="Chép thuộc tính", group="Sửa")
def matchprop(ctx: Ctx):
    if len(ctx.selection) == 1:
        src = (yield from select(ctx, "Chọn nét mẫu", locked=True))[0]
    else:
        ctx.selection.clear()
        src = (yield from need(ctx, Ask("pick", "Bấm nét mẫu"))).entity
        ctx.held = [src]
    yield from select(ctx, "Chọn nét nhận thuộc tính", lambda es: ctx.do(ed.match_props, src, es), fits=_has_look)


def _to_layer(d: Draft, es: list, name: str) -> None:
    for e in es:
        d.change(e)
        e.dxf.layer = name


@command("CHLAYER", "CH", text="Chuyển sang layer", group="Sửa")
def chlayer(ctx: Ctx):
    es = yield from select(ctx, "Chọn nét cần chuyển layer", fits=_has_look)
    name = yield from layer_name(ctx, "Chuyển sang layer")
    ctx.do(_to_layer, es, name)
