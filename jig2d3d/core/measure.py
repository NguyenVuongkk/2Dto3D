"""Đo khoảng cách giữa 2 mặt trên lưới tam giác (khung xem 3D). Không phụ thuộc Qt / VTK.

`Surfaces(verts, tris).face_at(i)` gom các tam giác quanh tam giác thứ i thành 1 mặt đúng như người dùng nhìn thấy:
mặt phẳng, mặt trụ (thành lỗ, góc bo – lưới là nhiều dải phẳng nhỏ) hoặc mặt cong khác (côn vát mép lỗ).
`measure(a, b)` đo 2 mặt:
- 2 mặt phẳng song song: khoảng cách vuông góc, không phụ thuộc bấm vào chỗ nào;
- có mặt trụ: tính từ tâm (trục) – tâm lỗ tới mặt, tâm tới tâm – kèm khe hở nhỏ nhất;
- còn lại: khoảng cách nhỏ nhất giữa 2 mặt, 2 mặt phẳng nghiêng nhau thì kèm góc.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

PLANE_TOL = 2e-3            # mm: đỉnh lệch khỏi mặt phẳng tối đa
FLAT_COS = np.cos(np.radians(0.5))
ROUND_TOL = 0.01            # mm: đỉnh lệch khỏi đường tròn tối đa
SMOOTH_COS = np.cos(np.radians(35))      # 2 dải kề nhau của mặt cong gấp tối đa chừng này
SLIVER = 0.005              # mm: tam giác thấp hơn mức này thì pháp tuyến không đáng tin
MIN_FACETS = 4              # thành phẳng + 2 dải đầu của 2 góc bo đối xứng cũng nằm trên 1 đường tròn: phải từ 4 dải
PARALLEL_COS = np.cos(np.radians(0.5))


@dataclass
class Face:
    kind: str                         # "plane" | "cylinder" | "curved"
    pts: np.ndarray                   # (n, 3, 3) các tam giác của mặt
    direction: np.ndarray | None = None      # pháp tuyến mặt phẳng / trục mặt trụ
    center: np.ndarray | None = None  # 1 điểm trên mặt phẳng / trên trục (giữa chiều dài mặt trụ)
    radius: float = 0.0
    full: bool = False                # mặt trụ quá nửa vòng (lỗ, chốt) thì ghi Ø, không thì là góc bo ghi R
    ids: np.ndarray | None = None     # số thứ tự tam giác trong lưới

    def moved(self, offset) -> "Face":
        o = np.asarray(offset, float)
        return Face(self.kind, self.pts + o, self.direction, None if self.center is None else self.center + o,
                    self.radius, self.full, self.ids)


@dataclass
class Result:
    kind: str                 # "parallel" | "angle" | "axis_plane" | "axis_axis" | "min"
    value: float              # số chính (mm)
    p: np.ndarray             # 2 đầu đường kích thước
    q: np.ndarray
    gap: float | None = None  # khe hở nhỏ nhất giữa 2 mặt (khi số chính tính từ tâm)
    angle: float | None = None       # độ, 2 mặt phẳng nghiêng nhau


class Surfaces:
    """Lưới của 1 khối kèm quan hệ kề nhau giữa các tam giác."""

    def __init__(self, verts, tris):
        v = np.asarray(verts, float)
        tris = np.asarray(tris, np.int64)
        # lưới từ STEP có đỉnh riêng cho từng mặt: gộp đỉnh trùng để biết mặt nào kề nhau
        _, inv = np.unique(np.round(v, 4), axis=0, return_inverse=True)
        t = inv.reshape(-1)[tris]
        self.pts = v[tris]
        cross = np.cross(self.pts[:, 1] - self.pts[:, 0], self.pts[:, 2] - self.pts[:, 0])
        area2 = np.linalg.norm(cross, axis=1)
        side = np.linalg.norm(self.pts - np.roll(self.pts, 1, axis=1), axis=2).max(axis=1)
        self.normal = cross / np.maximum(area2, 1e-30)[:, None]
        self.sliver = area2 < SLIVER * np.maximum(side, 1e-12)
        # cặp tam giác chung cạnh
        e = np.sort(np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
        owner = np.tile(np.arange(len(t)), 3)
        key = e[:, 0] * (int(t.max(initial=0)) + 1) + e[:, 1]
        order = np.argsort(key, kind="stable")
        key, owner = key[order], owner[order]
        pairs = []
        for k in (1, 2, 3):                  # cạnh không đa tạp có thể chung hơn 2 tam giác
            same = key[k:] == key[:-k]
            pairs.append(np.column_stack([owner[:-k][same], owner[k:][same]]))
        ab = np.vstack(pairs)
        ab = np.vstack([ab, ab[:, ::-1]])
        ab = ab[np.argsort(ab[:, 0], kind="stable")]
        self._next = ab[:, 1]
        self._start = np.searchsorted(ab[:, 0], np.arange(len(t) + 1))

    def _around(self, ids) -> np.ndarray:
        """Các tam giác kề 1 nhóm tam giác (có thể gồm cả nhóm đó)."""
        a, n = self._start[ids], self._start[np.asarray(ids) + 1] - self._start[ids]
        if not n.sum():
            return np.empty(0, np.int64)
        idx = np.repeat(a - np.concatenate([[0], np.cumsum(n)[:-1]]), n) + np.arange(n.sum())
        return np.unique(self._next[idx])

    def _component(self, mask, seed: int) -> np.ndarray:
        """Phần liền nhau chứa `seed` trong các tam giác đạt `mask`."""
        left = mask.copy()
        left[seed] = False
        front, out = np.array([seed]), [np.array([seed])]
        while len(front):
            front = self._around(front)
            front = front[left[front]]
            left[front] = False
            out.append(front)
        return np.concatenate(out)

    def _flat(self, seed: int) -> np.ndarray:
        n = self.normal[seed]
        near = (np.abs((self.pts - self.pts[seed, 0]) @ n) < PLANE_TOL).all(axis=1)
        return self._component(near & ((self.normal @ n > FLAT_COS) | self.sliver), seed)

    def _smooth_neighbours(self, ids, n) -> np.ndarray:
        """Tam giác kề vùng phẳng `ids` (pháp tuyến n) mà chỉ gấp nhẹ, mỗi hướng 1 tam giác."""
        near = np.setdiff1d(self._around(ids), ids)
        near = near[~self.sliver[near]]
        c = self.normal[near] @ n
        near = near[(c > SMOOTH_COS) & (c < FLAT_COS)]
        if not len(near):
            return near
        _, first = np.unique(np.round(self.normal[near], 3), axis=0, return_index=True)
        return near[first][:8]

    def _facets(self, ids) -> int:
        """Số dải phẳng (hướng khác nhau) trong 1 vùng."""
        ids = ids[~self.sliver[ids]]
        return len(np.unique(np.round(self.normal[ids], 2), axis=0))

    def _cylinder(self, seed: int, flat, other: int) -> Face | None:
        axis = _snap(np.cross(self.normal[seed], self.normal[other]))
        u = _unit(np.cross(axis, [1.0, 0, 0] if abs(axis[0]) < 0.9 else [0, 1.0, 0]))
        w = np.cross(axis, u)
        xy = np.stack([self.pts @ u, self.pts @ w], axis=2)
        upright = np.abs(self.normal @ axis) < 0.02
        ids = np.concatenate([flat, self._flat(other)])
        for _ in range(4):                   # ban đầu chỉ có 2 dải nên tâm còn thô: loang ra rồi tính lại tâm
            fit = _circle(xy[ids].reshape(-1, 2))
            if fit is None:
                return None
            c, r = fit
            on = (np.abs(np.linalg.norm(xy - c, axis=2) - r) < ROUND_TOL).all(axis=1)
            if not on[seed]:
                return None
            out = xy.mean(axis=1) - c        # cùng phía lõm / lồi với chỗ bấm
            facing = (self.normal @ u) * out[:, 0] + (self.normal @ w) * out[:, 1]
            same = facing * facing[seed] > 0
            new = self._component(on & ((upright & same) | self.sliver), seed)
            if len(new) == len(ids) and np.array_equal(np.sort(new), np.sort(ids)):
                break
            ids = new
        if self._facets(ids) < MIN_FACETS:
            return None
        h = self.pts[ids] @ axis
        a = np.sort(np.arctan2(*(xy[ids].reshape(-1, 2) - c).T[::-1]))
        hole = max(np.diff(a).max(), a[0] + 2 * np.pi - a[-1])       # khoảng hở lớn nhất trên vòng tròn
        return Face("cylinder", self.pts[ids], axis, u * c[0] + w * c[1] + axis * (h.min() + h.max()) / 2, float(r),
                    bool(hole < np.pi + 0.05), ids)

    def _curved(self, seed: int, flat, near) -> Face | None:
        """Mặt côn / cong tự do: các dải kế tiếp gấp đều nhau. Thành phẳng nối tiếp góc bo thì dải đầu chỉ gấp nửa bước."""
        n0 = self.normal[seed]
        for other in near:
            n1 = self.normal[other]
            step = np.arccos(np.clip(n0 @ n1, -1, 1))
            for third in self._smooth_neighbours(self._flat(other), n1):
                n2 = self.normal[third]
                if n2 @ n0 > n1 @ n0 or abs(np.arccos(np.clip(n1 @ n2, -1, 1)) / step - 1) > 0.15:
                    continue
                axis = np.cross(n1 - n0, n2 - n1)
                if np.linalg.norm(axis) > 1e-9:
                    axis = _unit(axis)
                    cone = self._component((np.abs((self.normal - n0) @ axis) < 0.01) | self.sliver, seed)
                    if self._facets(cone) >= MIN_FACETS:
                        flat = cone
                return Face("curved", self.pts[flat], ids=flat)
        return None

    def face_at(self, seed: int) -> Face:
        flat = self._flat(seed)
        near = self._smooth_neighbours(flat, self.normal[seed])
        found = [f for f in (self._cylinder(seed, flat, int(o)) for o in near) if f is not None]
        if found:
            return max(found, key=lambda f: len(f.ids))
        curved = self._curved(seed, flat, near)
        if curved is not None:
            return curved
        return Face("plane", self.pts[flat], _snap(self.normal[seed]), self.pts[flat].reshape(-1, 3).mean(axis=0), ids=flat)


def _unit(v):
    return v / max(float(np.linalg.norm(v)), 1e-30)


def _snap(v):
    """Hướng gần trùng trục toạ độ thì lấy đúng trục (bỏ sai số làm tròn của lưới)."""
    v = _unit(np.asarray(v, float))
    k = int(np.abs(v).argmax())
    if np.abs(np.delete(v, k)).max() < 1e-4:
        s = np.sign(v[k])
        v = np.zeros(3)
        v[k] = s
    return v


def _circle(p):
    """Đường tròn khít nhất qua các điểm 2D -> (tâm, bán kính)."""
    m = p.mean(axis=0)
    q = p - m
    sol, _, rank, _ = np.linalg.lstsq(np.column_stack([2 * q, np.ones(len(q))]), (q ** 2).sum(axis=1), rcond=None)
    if rank < 3:
        return None
    return sol[:2] + m, float(np.sqrt(max(sol[2] + sol[:2] @ sol[:2], 0.0)))


def measure(a: Face, b: Face, at=None) -> Result:
    """at: điểm đã bấm trên mặt a, để đường kích thước giữa 2 mặt phẳng song song đi qua đúng chỗ đó."""
    if a.kind == b.kind == "plane":
        c = min(abs(float(a.direction @ b.direction)), 1.0)
        if c > PARALLEL_COS:
            p = a.center if at is None else np.asarray(at, float)
            d = float((b.center - p) @ b.direction)
            return Result("parallel", abs(d), p, p + b.direction * d)
        gap, p, q = closest(a.pts, b.pts)
        return Result("angle", gap, p, q, angle=float(np.degrees(np.arccos(c))))
    gap, p, q = closest(a.pts, b.pts)
    if a.kind == b.kind == "cylinder" and abs(a.direction @ b.direction) > PARALLEL_COS:
        d = b.center - a.center
        d = d - a.direction * (d @ a.direction)
        return Result("axis_axis", float(np.linalg.norm(d)), a.center, a.center + d, gap)
    if {a.kind, b.kind} == {"cylinder", "plane"}:
        cyl, pl = (a, b) if a.kind == "cylinder" else (b, a)
        if abs(cyl.direction @ pl.direction) < np.sin(np.radians(0.5)):
            d = float((pl.center - cyl.center) @ pl.direction)
            return Result("axis_plane", abs(d), cyl.center, cyl.center + pl.direction * d, gap)
    return Result("min", gap, p, q)


# ------------------------------------------------------------------ khoảng cách nhỏ nhất giữa 2 nhóm tam giác
def closest(a: np.ndarray, b: np.ndarray, batch: int = 20000) -> tuple[float, np.ndarray, np.ndarray]:
    """(khoảng cách, điểm trên a, điểm trên b). Chỉ tính các cặp tam giác có hộp bao gần hơn kết quả đang có."""
    lo_b, hi_b = b.min(axis=1), b.max(axis=1)
    best, bp, bq = np.inf, a[0, 0], b[0, 0]
    lo_a, hi_a = a.min(axis=1), a.max(axis=1)

    def box(i):
        gap = np.maximum(0, np.maximum(lo_b - hi_a[i, None], lo_a[i, None] - hi_b))
        return np.sqrt((gap ** 2).sum(axis=-1))

    # xét trước tam giác của a gần hộp bao cả mặt b nhất để sớm có kết quả tốt
    whole = np.maximum(0, np.maximum(b.min(axis=(0, 1)) - hi_a, lo_a - b.max(axis=(0, 1))))
    whole = np.sqrt((whole ** 2).sum(axis=1))
    order = np.argsort(whole, kind="stable")
    rows = max(1, 2_000_000 // len(b))
    for s in range(0, len(order), rows):
        part = order[s:s + rows]
        if whole[part[0]] >= best:
            break
        d = box(part)
        i, j = np.nonzero(d < best)
        d = d[i, j]
        near = np.argsort(d, kind="stable")
        for k in range(0, len(near), batch):
            sel = near[k:k + batch]
            if d[sel[0]] >= best:
                break
            dist, p, q = _tri_tri(a[part[i[sel]]], b[j[sel]])
            m = int(dist.argmin())
            if dist[m] < best:
                best, bp, bq = float(dist[m]), p[m], q[m]
            if best < 1e-9:
                return 0.0, bp, bq
    return best, bp, bq


def _dot(a, b):
    return np.einsum("...i,...i->...", a, b)


def _on_segment(p, a, b):
    d = b - a
    t = np.clip(_dot(p - a, d) / np.maximum(_dot(d, d), 1e-30), 0, 1)
    return a + d * t[:, None]


def _on_triangle(p, t):
    """Điểm của tam giác gần p nhất (từng cặp)."""
    a, b, c = t[:, 0], t[:, 1], t[:, 2]
    n = np.cross(b - a, c - a)
    nn = np.maximum(_dot(n, n), 1e-30)
    foot = p - n * (_dot(p - a, n) / nn)[:, None]
    inside = np.ones(len(p), bool)
    cands = []
    for u, v in ((a, b), (b, c), (c, a)):
        inside &= _dot(np.cross(v - u, foot - u), n) >= 0
        cands.append(_on_segment(p, u, v))
    inside &= _dot(n, n) > 1e-20
    cands = np.stack(cands)
    best = np.linalg.norm(cands - p, axis=2).argmin(axis=0)
    out = cands[best, np.arange(len(p))]
    out[inside] = foot[inside]
    return out


def _segments(p1, q1, p2, q2):
    """2 điểm gần nhau nhất của từng cặp đoạn thẳng."""
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, b = _dot(d1, d1), _dot(d2, d2), _dot(d1, d2)
    den = a * e - b * b
    s = np.where(den > 1e-12 * a * e, (b * _dot(d2, r) - _dot(d1, r) * e) / np.maximum(den, 1e-30), 0.0)
    y = _on_segment(p1 + d1 * np.clip(s, 0, 1)[:, None], p2, q2)
    x = _on_segment(y, p1, q1)
    return x, _on_segment(x, p2, q2)


def _tri_tri(s, t):
    """Khoảng cách từng cặp tam giác: đỉnh–mặt, cạnh–cạnh và cạnh đâm xuyên mặt."""
    ps, qs = [], []
    for k in range(3):
        for tri, other, swap in ((s, t, False), (t, s, True)):
            v, w = tri[:, k], tri[:, (k + 1) % 3]
            n = np.cross(other[:, 1] - other[:, 0], other[:, 2] - other[:, 0])
            h0, h1 = _dot(v - other[:, 0], n), _dot(w - other[:, 0], n)
            x = np.where(h0 * h1 < 0, h0 / np.where(h0 == h1, 1, h0 - h1), 0.0)       # chỗ cạnh cắt mặt phẳng kia
            for p in (v, v + (w - v) * x[:, None]):
                q = _on_triangle(p, other)
                ps.append(q if swap else p)
                qs.append(p if swap else q)
        for m in range(3):
            p, q = _segments(s[:, k], s[:, (k + 1) % 3], t[:, m], t[:, (m + 1) % 3])
            ps.append(p)
            qs.append(q)
    ps, qs = np.stack(ps), np.stack(qs)
    d = np.linalg.norm(ps - qs, axis=2)
    k = d.argmin(axis=0)
    i = np.arange(len(s))
    return d[k, i], ps[k, i], qs[k, i]
