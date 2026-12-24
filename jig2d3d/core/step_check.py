"""Soi khối STEP chính xác (OpenCascade) với khối lưới của solid.py – 2 cách dựng độc lập từ cùng 1 JigModel.

OpenCascade có khi báo xong mà khối thiếu hẳn 1 hốc / 1 mặt vát, và số đo thể tích của nó cũng có lúc sai theo. So tổng thể
tích vì thế bỏ lọt mặt vát nhỏ trên tấm lớn. Ở đây 2 khối được cắt lát ngang ở từng khoảng giữa 2 cao độ có thay đổi rồi so
từng lát: biết đúng chỗ sai để cắt lại (core/step.py), hoặc chỉ cho người dùng.

Mọi toạ độ ở đây tính từ góc trái dưới của phôi.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

JOIN = 0.02             # mm – 2 đầu đoạn biên cách nhau dưới chừng này là 1 điểm
SKIN = 0.025            # mm – bỏ lớp mỏng dưới 2 lần chừng này (sai số chia cung của 2 bên)
EXTRA = 0.02            # mm² – phần STEP còn thừa vật liệu từ chừng này là lỗi
BROKEN = 1e9            # mm² – diện tích ghi cho khối không cắt lát được
MISSING = 0.5           # mm² – phần STEP bị lẹm: rộng hơn, vì góc nhọn của hốc 2 bên hiểu khác nhau (mặt phẳng / mặt nón)


@dataclass
class Spot:
    extra: bool                                 # True: STEP thừa vật liệu, False: bị lẹm
    z: float
    bounds: tuple[float, float, float, float]
    area: float

    @property
    def center(self) -> tuple[float, float]:
        x0, y0, x1, y1 = self.bounds
        return (x0 + x1) / 2, (y0 + y1) / 2


class Reference:
    """Khối lưới chuẩn của 1 linh kiện, trước và sau khi vát (không kể dao V và chữ khắc)."""

    def __init__(self, model):
        from .solid import chamfer_solids, milled_solid
        x0, y0, _, _ = model.plate.bounds
        plate = milled_solid(model)
        self.milled = plate.translate((-x0, -y0, 0))
        cuts = chamfer_solids(model)
        self.done = (plate - cuts).translate((-x0, -y0, 0)) if cuts is not None else self.milled
        self.chamfered = float(self.milled.volume() - self.done.volume())        # mm³ các mặt vát lấy đi
        self.heights = _heights(model)

    def compare(self, shape, done: bool = True) -> list[Spot]:
        """Các chỗ khối `shape` (gốc ở góc phôi) khác khối lưới. Không cắt lát được thì coi cả tấm là sai."""
        try:
            got = self._compare(shape, done)
        except Exception:
            logging.getLogger("jig2d3d").warning("Không soi được khối STEP.", exc_info=True)
            got = None
        if got is None:                              # biên không khép kín: khối hỏng dù OpenCascade coi là hợp lệ
            x0, y0, _, x1, y1, _ = self.done.bounding_box()
            got = [Spot(extra, z, (x0, y0, x1, y1), BROKEN) for z in self.heights for extra in (True, False)]
        return got

    def _compare(self, shape, done: bool) -> list[Spot] | None:
        tri = _triangles(shape)
        want = self.done if done else self.milled
        out = []
        for z in self.heights:
            a, b = _slice(tri, z), want.slice(z)
            if a is None:
                return None
            more = a - b
            short = b.area() - a.area() + more.area()                # diện tích của b - a, khỏi trừ thêm lần nữa
            for extra, area, least in ((True, more.area(), EXTRA), (False, short, MISSING)):
                if area < least:
                    continue
                d = more if extra else b - a
                for p in d.offset(-SKIN, _miter()).decompose():
                    if p.area() >= least / 2 and p.offset(SKIN, _miter()).area() >= least:
                        out.append(Spot(extra, z, tuple(p.bounds()), p.area()))
        return out


def score(spots: list[Spot]) -> float:
    return sum(s.area for s in spots)


def _miter():
    from manifold3d import JoinType
    return JoinType.Miter


def _heights(model) -> list[float]:
    """Cao độ cắt lát: 1 lát trong mỗi khoảng giữa 2 mức có đáy hốc / bậc / mặt vát, 2 lát nếu khoảng đó có mặt vát."""
    from .model import path_rule
    from .rules import LayerRule
    T = model.thickness
    zs = {0.0, T}
    slopes = []                                             # các khoảng có mặt vát: tiết diện đổi dần theo cao độ
    for side in ("F", "B"):
        for n in model.layers_of(side):
            for d in (model.rule(n).depth or 0, *(dm for dm, _, _ in model.steps.get(n, []))):
                zs.add(T - d if side == "F" else d)
    rules = [(r, pts) for n, r in model.chamfer_rules() if r.chamfer for pts in model.open_paths.get(n, [])]
    rules += [(LayerRule("VAT", chamfer=model.rule(n).chamfer, side=model.rule(n).side), np.array(p.exterior.coords))
              for n in model.layers_of("DAO") if model.rule(n).chamfer for p in model.polys.get(n, [])]
    for r, pts in rules:
        r = path_rule(model, pts, r)
        if r is not None:
            ends = [T - d if r.side == "F" else d for d in (r.offset, r.offset + r.chamfer)]
            zs.update(ends)
            slopes.append((min(ends), max(ends)))
    zs = sorted(z for z in zs if 0 <= z <= T)
    out = []
    for a, b in zip(zs, zs[1:]):
        if b - a > 0.02:
            sloped = any(lo < b - 1e-6 and hi > a + 1e-6 for lo, hi in slopes)
            out += [a + (b - a) * t for t in ((0.15, 0.85) if sloped else (0.5,))]
    return out


def _triangles(shape) -> np.ndarray:
    """(n, 3 đỉnh, xyz) lưới của khối B-rep, chia trên bản chép để khối gốc giữ nguyên."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy

    from .step_part import _mesh
    v, t = _mesh(BRepBuilderAPI_Copy(shape).Shape(), tol=0.01)
    return np.asarray(v, float)[np.asarray(t, int)]


def _slice(tri: np.ndarray, z: float):
    """Tiết diện ngang ở cao độ z của lưới tam giác -> CrossSection; None nếu đường biên không khép kín.
    Không qua Manifold: khối B-rep có cạnh chung của 4 mặt là chuyện thường, Manifold coi là lưới hỏng."""
    from manifold3d import CrossSection
    up = tri[:, :, 2] > z
    k = up.sum(axis=1)
    hit = (k == 1) | (k == 2)
    t, up, k = tri[hit], up[hit], k[hit]
    if not len(t):
        return CrossSection()
    lone = np.where(k == 1, up.argmax(axis=1), (~up).argmax(axis=1))         # đỉnh nằm riêng 1 phía
    rows = np.arange(len(t))
    a, b, c = t[rows, lone], t[rows, (lone + 1) % 3], t[rows, (lone + 2) % 3]

    def cross(p, q):
        f = (z - p[:, 2]) / (q[:, 2] - p[:, 2])
        return p[:, :2] + (q[:, :2] - p[:, :2]) * f[:, None]
    p, q = cross(a, b), cross(a, c)
    flip = k == 2                                            # giữ vật liệu ở bên trái mọi đoạn
    start, end = np.where(flip[:, None], q, p), np.where(flip[:, None], p, q)
    ends = np.vstack([start, end])
    _, ids = np.unique(np.round(ends, 3), axis=0, return_inverse=True)
    ids = ids.reshape(-1)
    n = len(start)
    head, tail = ids[:n].tolist(), ids[n:].tolist()
    follow: dict[int, list[int]] = {}
    for i in range(n):
        if head[i] != tail[i]:
            follow.setdefault(head[i], []).append(i)
    rings = []

    def nearest(i: int) -> int | None:
        """2 mặt kề chia lưới lệch nhau chút ít: đầu đoạn kế tiếp nằm sát cuối đoạn i."""
        left = [k[0] for k in follow.values()]
        if not left:
            return None
        gap = np.abs(start[left] - end[i]).max(axis=1)
        k = int(gap.argmin())
        return head[left[k]] if gap[k] < JOIN else None
    while follow:
        first = next(iter(follow))
        at, ring, i = first, [], None
        while True:
            if at not in follow:
                if ring and np.abs(ring[0] - end[i]).max() < JOIN:
                    break
                at = nearest(i) if i is not None else None
                if at is None:
                    return None                              # biên hở: lưới thiếu mặt
            nexts = follow[at]
            i = nexts.pop()
            if not nexts:
                del follow[at]
            ring.append(start[i])
            at = tail[i]
            if at == first:
                break
        if len(ring) > 2:
            rings.append(np.array(ring))
    return CrossSection(rings) if rings else CrossSection()       # quy tắc tô Positive: ngoài ngược, lỗ thuận chiều kim
