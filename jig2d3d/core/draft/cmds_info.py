"""Lệnh đo, hoàn tác, phóng, layer hiện hành: DIST, ANGLE, RADIUS, AREA, UNDO, REDO, ZOOM, LAYER."""
from __future__ import annotations

import math

from .. import sketch_geo as sk
from ..sketch_geo import SketchError, cross, dist, dot, sub
from . import shapes as sh
from .command import ENTER, Ask, Ctx, Picked, command, frame, heading, layer_name, need, rubber, usable
from .corners import _leg

FINE = 1e-6                     # mm – ellipse, spline kín đổi thành đường gấp khúc lệch tối đa chừng này để tính diện tích


def _num(v: float) -> str:
    """Tối đa 3 số lẻ, bỏ số 0 thừa."""
    return f"{round(v, 3) + 0.0:.3f}".rstrip("0").rstrip(".")


# ---------------------------------------------------------------- đo

@command("DIST", "DI", text="Đo khoảng cách", group="Khác")
def distance(ctx: Ctx):
    a = yield from need(ctx, Ask("point", "Điểm thứ nhất"))
    b = yield from need(ctx, Ask("point", "Điểm thứ hai", base=a, preview=rubber(a)))
    x, y = sub(b, a)
    angle = heading(a, b) % 360 if (x or y) else 0.0
    ctx.say(f"Khoảng cách: {_num(dist(a, b))} mm, ΔX = {_num(x)}, ΔY = {_num(y)}, góc {_num(angle)}°")


def _segment(got: Picked, kinds: str, error: str) -> tuple:
    """Đoạn được bấm (1 đoạn của đa tuyến cũng được)."""
    seg = _leg(got.entity, got.point).seg
    if seg[0] not in kinds:
        raise SketchError(error)
    return seg


@command("ANGLE", "DAN", text="Đo góc", group="Khác")
def angle(ctx: Ctx):
    error = "Hãy bấm đường thẳng hoặc cung."
    one, p = yield from need(ctx, Ask("pick", "Bấm đường thẳng thứ nhất hoặc cung"),
                             lambda g: (_segment(g, "LA", error), g.point))
    if one[0] == "A":
        ctx.say(f"Góc: {_num(abs(math.degrees(one[4])))}°")
        return
    two, q = yield from need(ctx, Ask("pick", "Bấm đường thẳng thứ hai"),
                             lambda g: (_segment(g, "L", "Hãy bấm đường thẳng."), g.point))
    corner = sk.meet(one, two, True, True)
    if not corner:
        ctx.say("Hai đường song song.")
        return
    u, v = _arm(one, corner[0], p), _arm(two, corner[0], q)
    deg = abs(math.degrees(math.atan2(cross(u, v), dot(u, v))))
    ctx.say(f"Góc: {_num(deg)}° (góc bù {_num(180 - deg)}°)")


def _arm(seg: tuple, corner, p) -> tuple:
    """Cạnh của góc: từ đỉnh về phía chỗ bấm; bấm đúng đỉnh thì về phía đầu xa."""
    foot = sk.at(seg, sk.param(seg, p))
    if dist(foot, corner) < 1e-6:
        foot = max(sk.ends(seg), key=lambda x: dist(x, corner))
    return sub(foot, corner)


@command("RADIUS", "DRA", text="Đo bán kính", group="Khác")
def radius(ctx: Ctx):
    _, _, r, *_ = yield from need(ctx, Ask("pick", "Bấm đường tròn hoặc cung"),
                                  lambda g: _segment(g, "CA", "Hãy bấm đường tròn hoặc cung."))
    ctx.say(f"Bán kính: R{_num(r)}, đường kính: Ø{_num(2 * r)}")


def _area(e) -> tuple[float, float]:
    """(diện tích, chu vi) của nét kín."""
    cur = sh.curve_of(e)
    if cur is None and e.dxftype() in ("ELLIPSE", "SPLINE"):
        cur = "P", [(p.x, p.y) for p in e.flattening(FINE)]
    ps = sk.prims(cur) if cur else []
    if not ps or dist(sk.at(ps[0], 0), sk.at(ps[-1], 1)) > 1e-6 and not sk.is_closed(cur):
        raise SketchError("Nét này không kín, không có diện tích.")
    x0, y0 = sk.at(ps[0], 0)                                # tính quanh nét: ở xa gốc không mất số lẻ
    total = 0.0
    for p in ps:
        (xa, ya), (xb, yb) = sk.at(p, 0), sk.at(p, 1)
        total += cross((xa - x0, ya - y0), (xb - x0, yb - y0)) / 2
        if p[0] != "L":
            span = sk.TAU if p[0] == "C" else p[4]
            total += p[2] ** 2 * (span - math.sin(span)) / 2
    return abs(total), sum(map(sk.length, ps))


@command("AREA", text="Đo diện tích", group="Khác")
def area(ctx: Ctx):
    def report(sizes: list):
        ctx.say(f"Diện tích: {_num(sum(a for a, _ in sizes))} mm², chu vi: {_num(sum(p for _, p in sizes))} mm")

    sizes, es = [], usable(ctx, ctx.selection, locked=True)
    for e in es:
        try:
            sizes.append(_area(e))
        except SketchError:
            pass
    if sizes:
        if len(sizes) < len(es):
            ctx.say(f"Bỏ qua {len(es) - len(sizes)} nét không kín.")
        report(sizes)
        return
    got = yield from need(ctx, Ask("point", "Điểm đầu tiên của vùng, hoặc O để bấm nét kín", ("O",)))
    if got == "O":
        report([(yield from need(ctx, Ask("pick", "Bấm nét kín"), lambda g: _area(g.entity)))])
        return
    pts = [got]
    while True:
        got = yield Ask("point", "Điểm tiếp theo, Enter để tính", base=pts[-1],
                        preview=lambda p: [("W", tuple((*q, 0.0) for q in (*pts, p)), True)])
        if got is ENTER:
            break
        pts.append(got)
    if len(pts) < 3:
        ctx.say("Cần ít nhất 3 điểm để tính diện tích.")
        return
    ring = [*pts, pts[0]]
    twice = sum(cross(sub(a, pts[0]), sub(b, pts[0])) for a, b in zip(ring, ring[1:]))
    report([(abs(twice) / 2, sum(map(dist, ring, ring[1:])))])


# ---------------------------------------------------------------- hoàn tác, phóng, layer

def _travel(ctx: Ctx, move, done: str, nothing: str):
    name = move()
    ctx.space.sync()
    ctx.say(f"{done}: {name}" if name else nothing)
    yield from ()


@command("UNDO", "U", text="Hoàn tác", group="Khác", merge=False)
def undo(ctx: Ctx):
    return _travel(ctx, ctx.draft.undo, "Hoàn tác", "Không có gì để hoàn tác.")


@command("REDO", text="Làm lại", group="Khác", merge=False)
def redo(ctx: Ctx):
    return _travel(ctx, ctx.draft.redo, "Làm lại", "Không có gì để làm lại.")


@command("ZOOM", "Z", text="Phóng", group="Khác")
def zoom(ctx: Ctx):
    if ctx.zoom_all is None or ctx.zoom_window is None:
        ctx.say("Không có khung nhìn để phóng.")
        return
    a = yield from need(ctx, Ask("point", "Góc thứ nhất của khung (W), hoặc E để xem cả bản vẽ", ("E", "W")))
    if a == "E":
        ctx.zoom_all()
        return
    if a == "W":
        a = yield from need(ctx, Ask("point", "Góc thứ nhất của khung"))
    b = yield from need(ctx, Ask("point", "Góc đối diện", base=a, corner=True, preview=frame(a)))
    ctx.zoom_window(a, b)


@command("LAYER", "LA", text="Layer hiện hành", group="Khác")
def layer(ctx: Ctx):
    ctx.draft.layer = yield from layer_name(ctx, "Layer hiện hành", ctx.draft.layer)
