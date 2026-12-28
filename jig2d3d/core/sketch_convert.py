"""Convert Entities của cửa sổ Thiết kế 3D: chiếu cạnh của khối (hoặc nét của sketch khác) vuông góc lên mặt vẽ thành nét 2D.

Cạnh thẳng ra đường thẳng, cung / đường tròn song song mặt vẽ ra đúng cung / đường tròn. Đường cong nghiêng hoặc tự do chiếu xuống
không còn là cung, nên được ghép từ các cung lệch không quá `TOL`. Cạnh đứng (chiếu thành 1 điểm) thì bỏ. Không phụ thuộc Qt.
"""
from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np

from . import sketch_geo as sk
from .part3d import Frame, shape_edges

TOL = 0.005                    # mm – độ lệch cho phép khi ghép cung
FLAT = 1e-6


def _line(p, q) -> list:
    return [("L", p, q)] if sk.dist(p, q) > 1e-5 else []


def _pt(p) -> tuple:
    """Điểm 2D, bỏ nhiễu số thực của phép chiếu (3.0000000000004 -> 3)."""
    return (round(float(p[0]), 9) + 0.0, round(float(p[1]), 9) + 0.0)


def fit(at: Callable, t0: float, t1: float, tol: float = TOL, depth: int = 0) -> list:
    """Đường cong phẳng at(t) -> các đường thẳng / cung nối tiếp, lệch không quá tol."""
    q = [_pt(at(t0 + (t1 - t0) * k / 8)) for k in range(9)]
    if sk.dist(q[0], q[-1]) > 1e-7:
        a, b = q[0], q[-1]
        u = sk.unit(sk.sub(b, a))
        along = [sk.dot(sk.sub(p, a), u) for p in q]
        if max(abs(sk.cross(u, sk.sub(p, a))) for p in q) < 1e-4 and all(x <= y + 1e-7 for x, y in zip(along, along[1:])):
            return [("L", a, b)]
        try:
            arc = sk.arc3(a, q[4], b)
        except sk.SketchError:
            arc = None
        if arc is not None and max(abs(sk.dist(p, arc[1]) - arc[2]) for p in q) < tol and arc[4] < math.pi * 1.2:
            return [arc]
    if depth > 9:
        return _line(q[0], q[-1])
    m = (t0 + t1) / 2
    return fit(at, t0, m, tol, depth + 1) + fit(at, m, t1, tol, depth + 1)


def _shadow_line(at: Callable, t0: float, t1: float) -> list | None:
    """Đường cong nằm trong mặt phẳng vuông góc mặt vẽ thì bóng của nó là 1 đoạn thẳng (đi qua đi lại chỉ lấy 1 lần)."""
    q = np.array([at(t) for t in np.linspace(t0, t1, 73)], float)
    mid = q.mean(axis=0)
    w = np.linalg.svd(q - mid, full_matrices=False)[2]
    if np.abs((q - mid) @ w[1]).max() > 1e-6:
        return None
    s = (q - mid) @ w[0]
    return _line(_pt(mid + w[0] * s.min()), _pt(mid + w[0] * s.max()))


def _curved(at: Callable, t0: float, t1: float) -> list:
    line = _shadow_line(at, t0, t1)
    return fit(at, t0, t1) if line is None else line


def edge_curves(edge, frame: Frame) -> list:
    """Bóng của 1 cạnh OpenCascade trên mặt vẽ."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    c = BRepAdaptor_Curve(edge)
    t0, t1 = c.FirstParameter(), c.LastParameter()

    def at(t):
        p = c.Value(t)
        return frame.to2d([(p.X(), p.Y(), p.Z())])[0]
    if c.GetType() == GeomAbs_Line:
        return _line(_pt(at(t0)), _pt(at(t1)))
    if c.GetType() == GeomAbs_Circle:
        ci = c.Circle()
        n, o = ci.Axis().Direction(), ci.Location()
        if abs(abs(float(np.dot((n.X(), n.Y(), n.Z()), frame.n))) - 1) < FLAT:
            ctr, r = _pt(frame.to2d([(o.X(), o.Y(), o.Z())])[0]), round(ci.Radius(), 9)
            if t1 - t0 > sk.TAU - 1e-9:
                return [("C", ctr, r)]
            got = sk.arc3(*(_pt(at(t)) for t in (t0, (t0 + t1) / 2, t1)))
            return [("A", ctr, r, got[3], got[4])]
    return _curved(at, t0, t1)


def _same(a, b) -> bool:
    """2 nét trùng khít nhau (cạnh mặt trên và mặt dưới của tấm chiếu xuống cùng 1 chỗ)."""
    if a[0] != b[0]:
        return False
    if a[0] == "C":
        return sk.dist(a[1], b[1]) < 1e-5 and abs(a[2] - b[2]) < 1e-5
    (p, q), (r, s) = sk.ends(a), sk.ends(b)
    ends = max(sk.dist(p, r), sk.dist(q, s)) < 1e-5 or max(sk.dist(p, s), sk.dist(q, r)) < 1e-5
    return ends and sk.dist(sk.at(a, 0.5), sk.at(b, 0.5)) < 1e-5


def fresh(new, have=()) -> list:
    """Bỏ nét trùng nhau trong `new` và nét đã có trong `have`."""
    out: list = []
    for c in new:
        if not any(_same(c, o) for o in (*have, *out)):
            out.append(c)
    return out


def convert(shape, edges, frame: Frame, have=()) -> list:
    """Nét 2D của các cạnh (số thứ tự như `part3d.View.edges`) chiếu lên mặt vẽ."""
    found = shape_edges(shape)
    return fresh([c for k in edges for c in edge_curves(found[k][0], frame)], have)


def from_sketch(curves, src: Frame, frame: Frame, have=()) -> list:
    """Nét của sketch khác chiếu lên mặt vẽ (nét phụ không lấy)."""
    flat = abs(abs(float(np.dot(src.n, frame.n))) - 1) < FLAT
    out = []
    for c, aux in curves:
        if aux:
            continue

        def at(t, c=c):
            return frame.to2d(src.to3d([sk.at(c, t)]))[0]
        if c[0] == "L":
            out += _line(_pt(at(0)), _pt(at(1)))
        elif not flat:
            out += _curved(at, 0, 1)
        else:
            ctr = _pt(frame.to2d(src.to3d([c[1]]))[0])
            if c[0] == "C":
                out.append(("C", ctr, c[2]))
            else:
                got = sk.arc3(*(_pt(at(t)) for t in (0, 0.5, 1)))
                out.append(("A", ctr, c[2], got[3], got[4]))
    return fresh(out, have)
