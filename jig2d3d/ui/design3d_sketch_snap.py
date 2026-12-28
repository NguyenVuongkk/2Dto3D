"""Bắt điểm khi vẽ sketch trong cửa sổ Thiết kế 3D: điểm của nét và của khối, giao điểm, ngang / dọc, tiếp tuyến, vuông góc, đường gióng
từ các điểm vừa rê qua. Tính bằng numpy trên mảng dựng sẵn ở `SketchMixin._draw_sketch`, nên rê chuột nhanh cả khi có hàng trăm nét.
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from PySide6 import QtCore, QtWidgets

from ..core import sketch_geo as sk
from ..core import sketch_rules as sr
from . import design3d_sketch_tools as st
from . import design3d_view as dv
from .design3d_sketch_ops import PICK_FIRST

MAGNET = 0.6                                                # hút vào đường gióng: phần của SNAP_PX
REAL = {"END", "MID", "CEN", "GỐC", "KHỐI", "GIAO", "QUA"}   # bắt vào điểm có thật (không phải đường gióng)


class SnapMixin:
    def _find_model_snaps(self) -> np.ndarray:
        """Đỉnh và tâm lỗ của khối, chiếu lên mặt vẽ: bắt điểm được như nét của sketch."""
        if self.view.view is None:
            return np.zeros((0, 2))
        pts = []
        for path, (a, m, b) in self.view.view.edges:
            pts += [a, b]
            if len(path) > 2:                               # cạnh cong: thử tâm của cung
                q = np.array([path[0], path[len(path) // 3], path[2 * len(path) // 3]])
                u, v = q[1] - q[0], q[2] - q[0]
                n = np.cross(u, v)
                if n @ n > 1e-9:
                    c = q[0] + (np.cross(n, u) * (v @ v) + np.cross(v, n) * (u @ u)) / (2 * n @ n)
                    r = np.linalg.norm(path - c, axis=1)
                    if np.ptp(r) < 0.05:
                        pts.append(c)
            else:
                pts.append(m)
        return np.unique(np.round(self.frame.to2d(pts), 6), axis=0)

    def _snap(self, pos):
        """(điểm, loại bắt điểm) dưới con trỏ; các đường gióng ghi vào `self.guides`. Giữ Ctrl: không bắt gì cả."""
        self.guides = []
        p = self.view.on_plane(pos, self.frame)
        if p is None:
            return None, ""
        p = (round(p[0], 6) + 0.0, round(p[1], 6) + 0.0)
        if self.tool in st.NEEDS and QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.ControlModifier:
            return p, ""
        reach = self.view.per_px() * dv.SNAP_PX
        best = (reach, None, "")
        if math.hypot(*p) < reach:
            best = (math.hypot(*p) * 0.5, (0.0, 0.0), "GỐC")
        for xy, name in ((self._snap_xy, None), (self._model_snaps, "KHỐI")):
            if len(xy):
                d = np.hypot(*(xy - p).T)
                k = int(np.argmin(d))
                if d[k] < best[0]:
                    best = (float(d[k]), sk.P(*xy[k]), name or self._snaps[k][0])
        if best[1] is not None:
            return best[1], best[2]
        near = self._curves_at(p, reach)
        for i, a in enumerate(near):
            for b in near[i + 1:]:
                for q in sk.meet(self.geo[a], self.geo[b]):
                    if sk.dist(p, q) < reach:
                        return sk.P(*q), "GIAO"
        if self.tool not in st.NEEDS and self.tool not in PICK_FIRST:
            return p, ""
        first = next((self.geo[k] for k in near if self._curve_at(p, reach * 0.7) == k), None)
        if self.pts and self.tool in ("line", "center") and first is not None:
            got = _tangent_foot(self.pts[-1], first, p, reach * 1.5)
            if got:
                return got
        return self._infer(p, reach * MAGNET, first)

    def _infer(self, p, reach: float, near):
        """Hút vào đường gióng: ngang / dọc / tiếp tuyến / vuông góc với điểm vừa đặt, thẳng hàng với điểm vừa rê qua, nét gần đó."""
        ways = []                                           # (loại, điểm gốc, hướng)
        if self.pts and self.tool in ("line", "center", "rect3", "slot", "arc", "arc_center", "slot_arc", *PICK_FIRST):
            a = self.pts[-1]
            ways += [("NGANG", a, (1.0, 0.0)), ("DỌC", a, (0.0, 1.0))]
            last = self.geo[-1] if self.geo and self.tool == "line" else None
            if last is not None and any(sk.dist(e, a) < 1e-6 for e in sk.ends(last)):
                d = _heading(last, a)
                if min(abs(d[0]), abs(d[1])) > 1e-6:
                    ways += [("TIẾP TUYẾN", a, d), ("VUÔNG GÓC", a, sk.perp(d))]
        for q in self.awake:
            ways += [("GIÓNG", q, (1.0, 0.0)), ("GIÓNG", q, (0.0, 1.0))]
        found = []
        for kind, a, d in ways:
            gap = abs(sk.cross(d, sk.sub(p, a)))
            if gap < reach and sk.dist(a, p) > reach * 2 and all(abs(sk.cross(d, e)) > 1e-3 for _, _, _, e in found):
                found.append((gap, kind, a, d))
        if not found:
            return (sk.nearest(near, p)[1], "NÉT") if near is not None else (p, "")
        found.sort(key=lambda x: (x[1] == "GIÓNG", x[0]))
        _, kind, a, d = found[0]
        q = sk.add(a, sk.mul(d, sk.dot(sk.sub(p, a), d)))
        if len(found) > 1:                                  # 2 đường gióng cắt nhau
            _, _, b, e = found[1]
            hit = sk.meet(("L", a, sk.add(a, d)), ("L", b, sk.add(b, e)), True, True)
            if hit and sk.dist(hit[0], p) < reach * 2.5:
                q = hit[0]
                self.guides.append((b, q))
        elif near is not None:                              # đường gióng cắt nét gần đó
            hit = [x for x in sk.meet(("L", a, sk.add(a, d)), near, True) if sk.dist(x, p) < reach * 2.5]
            if hit:
                q = min(hit, key=lambda x: sk.dist(x, p))
        used = [(a, d), (b, e)] if len(self.guides) else [(a, d)]
        for (x, y), way in used:                            # nhân chia làm lệch số cuối: lấy đúng toạ độ của điểm gióng
            q = (q[0], y) if way == (1.0, 0.0) else (x, q[1]) if way == (0.0, 1.0) else q
        self.guides.append((a, q))
        return sk.P(*q), kind

    def _dists(self, p) -> np.ndarray:
        a, d = self._segs[:, :2], self._segs[:, 2:] - self._segs[:, :2]
        t = np.clip(((np.array(p) - a) * d).sum(axis=1) / np.maximum((d * d).sum(axis=1), 1e-18), 0, 1)
        return np.hypot(*(a + d * t[:, None] - p).T)

    def _curves_at(self, p, reach: float) -> list:
        """Vài nét nằm trong tầm `reach`."""
        if not len(self._segs):
            return []
        return [int(k) for k in np.unique(self._owner[self._dists(p) <= reach])[:8]]

    def _curve_at(self, p, reach: float) -> int | None:
        if not len(self._segs) or p is None:
            return None
        dist = self._dists(p)
        k = int(np.argmin(dist))
        return int(self._owner[k]) if dist[k] <= reach else None

    def _dot(self, ref) -> tuple:
        i, part = ref
        if i < 0:
            return 0.0, 0.0
        c = self.geo[i]
        return c[1] if part == "c" else sk.at(c, 0 if part == "s" else 1)

    def _dot_at(self, p):
        """Điểm chọn được (đầu nét, tâm, gốc) gần p nhất."""
        reach = self.view.per_px() * dv.SNAP_PX * 0.8
        if len(self._dot_xy):
            d = np.hypot(*(self._dot_xy - p).T)
            k = int(np.argmin(d))
            if d[k] < reach:
                return self._dot_refs[k]
        return sr.ORIGIN if math.hypot(*p) < reach else None

    def _ref_at(self, pos):
        """Điểm, nét hoặc trục toạ độ dưới con trỏ, dạng Ref."""
        p = self.view.on_plane(pos, self.frame)
        if p is None:
            return None
        got = self._dot_at(p)
        if got is not None:
            return got
        reach = self.view.per_px() * dv.SNAP_PX
        i = self._curve_at(p, reach)
        if i is not None:
            return i, ""
        r = self.view.reach * 0.35                          # 2 trục chỉ bắt trên đoạn đang vẽ
        return sr.U if abs(p[1]) < reach / 2 and 0 <= p[0] <= r else sr.V if abs(p[0]) < reach / 2 and 0 <= p[1] <= r else None


@lru_cache(maxsize=20000)
def snaps_of(c) -> list:
    return sk.snaps(c)


def _heading(c, p) -> tuple:
    """Hướng đi tiếp của nét khi ra khỏi đầu p."""
    if c[0] == "L":
        return sk.unit(sk.sub(c[2], c[1]) if sk.dist(c[2], p) < 1e-6 else sk.sub(c[1], c[2]))
    d = sk.perp(sk.unit(sk.sub(p, c[1])))
    return d if sk.dist(sk.at(c, 1), p) < 1e-6 else sk.mul(d, -1)


def _tangent_foot(a, c, p, reach: float):
    """Kẻ từ a tới nét c: chân vuông góc, hoặc điểm tiếp xúc của cung, nếu nằm sát con trỏ p."""
    if c[0] == "L":
        d = sk.unit(sk.sub(c[2], c[1]))
        q = sk.add(c[1], sk.mul(d, sk.dot(sk.sub(a, c[1]), d)))
        near = [(q, "VUÔNG GÓC")] if sk.dist(q, a) > 1e-6 else []
    else:
        far, near = sk.dist(a, c[1]), []
        if far > c[2] + 1e-6:
            w, turn = sk.angle(c[1], a), math.acos(c[2] / far)
            near = [(sk.polar(c[1], c[2], w + s * turn), "TIẾP TUYẾN") for s in (1, -1)]
    near = [(q, k) for q, k in near if sk.dist(q, p) < reach and sk.dist(sk.nearest(c, q)[1], q) < 1e-6]
    return (sk.P(*near[0][0]), near[0][1]) if near else None
