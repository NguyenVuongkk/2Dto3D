"""Vùng kín của sketch trong Thiết kế 3D: vòng nào bao vòng nào, vùng đang chọn, mặt phẳng OpenCascade của từng vùng."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from . import sketch_geo as sk
from .sketch_geo import SketchError


@dataclass
class Region:
    ring: int
    holes: list
    level: int
    poly: object                            # shapely, đã khoét lỗ


class Profile:
    """Các vùng kín của 1 sketch (nét phụ không tính)."""

    def __init__(self, curves):
        import shapely
        from shapely.geometry import Polygon
        self.rings, self.open = sk.loops([c for c, aux in curves if not aux])
        pts = [sk.ring_points(r) for r in self.rings]
        polys = [Polygon(p) if len(p) > 2 else Polygon() for p in pts]
        keep = [i for i, p in enumerate(polys) if not p.is_empty and p.area > 1e-9]
        self.rings, polys = [self.rings[i] for i in keep], [polys[i] for i in keep]
        self.crossed = {i for i, p in enumerate(polys) if not p.is_valid}
        over = [[] for _ in polys]                      # các vòng bao ngoài vòng i
        good = [p if p.is_valid else p.buffer(0) for p in polys]
        for a, b in zip(*(shapely.STRtree(good).query(good) if good else ((), ()))):
            if a == b:
                continue
            both = good[a].intersection(good[b]).area
            if both <= 1e-3:
                continue
            if good[b].area >= good[a].area and both >= good[a].area - 0.02 * good[a].length - 1e-6:
                if good[b].area > good[a].area or b > a:
                    over[a].append(int(b))
            elif good[b].area > good[a].area or both < good[b].area - 0.02 * good[b].length - 1e-6:
                self.crossed |= {int(a), int(b)}
        self.regions = []
        for i in range(len(polys)):
            holes = [j for j in range(len(polys)) if i in over[j] and len(over[j]) == len(over[i]) + 1]
            rest = good[i].difference(shapely.union_all([good[j] for j in holes])) if holes else good[i]
            self.regions.append(Region(i, holes, len(over[i]), rest))

    def at(self, p) -> int | None:
        from shapely.geometry import Point
        q = Point(p)
        return next((k for k, r in enumerate(self.regions) if r.poly.contains(q)), None)

    def chosen(self, picks) -> list[int]:
        if not picks:
            return [k for k, r in enumerate(self.regions) if r.level % 2 == 0]
        got = [self.at(p) for p in picks]
        if None in got:
            raise SketchError("Vùng đã chọn không còn trong sketch, hãy chọn lại vùng.")
        return sorted(set(got))

    def toggled(self, picks, p) -> tuple:
        """Danh sách điểm chọn sau khi bấm vào vùng chứa p (bấm lần nữa là bỏ)."""
        hit = self.at(p)
        if hit is None:
            return picks
        now = self.chosen(picks)
        now = [k for k in now if k != hit] if hit in now else sorted([*now, hit])
        return tuple(tuple(self.regions[k].poly.representative_point().coords[0]) for k in now) or picks

    def faces(self, picks) -> list:
        """Mặt phẳng OpenCascade ở z = 0 của các vùng đã chọn."""
        from .step import _bool, _occ, _wire
        if not self.regions:
            x = self.open[0] if self.open else None
            raise SketchError("Sketch chưa có biên dạng kín." if x is None else
                              f"Biên dạng chưa kín hoặc chia nhánh ở ({x[0]:.2f}, {x[1]:.2f}).", x)
        o = _occ()
        make = lambda i: o["BRepBuilderAPI"].BRepBuilderAPI_MakeFace(_wire(o, self.rings[i], None), True).Face()  # noqa: E731
        out = []
        for k in self.chosen(picks):
            r = self.regions[k]
            if self.crossed & {r.ring, *r.holes}:
                raise SketchError("Các biên dạng cắt chéo nhau. Hãy dùng Trim bỏ phần thừa.")
            face = make(r.ring)
            if r.holes:
                face = _bool(o, "BRepAlgoAPI_Cut", [face], [make(j) for j in r.holes])
            out.append(face)
        return out


@lru_cache(maxsize=64)
def profile(curves: tuple) -> Profile:
    return Profile(curves)
