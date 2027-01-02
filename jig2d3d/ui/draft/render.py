"""Ảnh nền của khung vẽ: gom nét thành mảng numpy rồi vẽ 1 lượt, giữ lại thành ảnh để kéo / phóng không phải vẽ lại.
Ảnh ở tỉ lệ mới vẽ dần từng mảnh, xen giữa các sự kiện, để lăn chuột không bị khựng.

Mọi ảnh cùng tỉ lệ nằm trên 1 lưới điểm ảnh chung, gốc là gốc bản vẽ: X = x·S, Y = -y·S (S: điểm ảnh thật trên mm). Nhờ vậy dời
ảnh luôn là dời nguyên điểm, phần vẽ thêm khớp với phần cũ, và ảnh nhóm chọn khớp với ảnh nền. Phép đổi sang điểm ảnh làm bằng số
thực 64 bit trước khi đưa cho Qt nên nét ở rất xa gốc vẫn đúng chỗ."""
from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

import numpy as np
import shiboken6
from PySide6 import QtCore, QtGui

from ...core.draft.space import Space, _meets

CHUNK = 1000                    # số nét mỗi cụm: sửa 1 nét chỉ dựng lại cụm của nó
PIECE = 15_000                  # số đỉnh mỗi mảnh: vẽ xong 1 mảnh mới nhường cho chuột, phím
MANY = 2000                     # đổi nhiều nét hơn mức này thì dựng lại hết
MARGIN = 0.1                    # ảnh rộng hơn khung nhìn chừng này mỗi phía
BLUR = 1                        # điểm ảnh: các đỉnh gần nhau hơn mức này thì gộp lại khi thu nhỏ
FINE = 0.02                     # mm: phóng to tới mức phải gộp nhỏ hơn thế này thì vẽ đủ mọi đỉnh
FAR = 20_000                    # điểm ảnh: nét vươn xa hơn thì cắt bớt trước khi đưa cho Qt
PAD = 3                         # điểm ảnh: nét nằm sát ngoài vùng vẽ vẫn có thể lem vào
DASH, GAP = 6, 4                # điểm ảnh: nét đứt của nhóm chọn
DASH_MAX = 100_000              # nhóm chọn nhiều đỉnh hơn thì chỉ vẽ sáng lên, không vẽ đứt (chậm)
SCALE_MIN, SCALE_MAX = 1e-7, 1e5            # điểm ảnh trên mm
CENTER_MAX = 1e10                           # mm


# ---------------------------------------------------------------- khung nhìn

@dataclass
class View:
    """Tâm khung nhìn (mm), tỉ lệ (điểm trên mm), cỡ khung (điểm)."""
    cx: float = 0.0
    cy: float = 0.0
    scale: float = 1.0
    w: float = 1.0
    h: float = 1.0

    def screen(self, p) -> tuple[float, float]:
        return (float(p[0]) - self.cx) * self.scale + self.w / 2, (self.cy - float(p[1])) * self.scale + self.h / 2

    def world(self, x: float, y: float) -> tuple[float, float]:
        return self.cx + (x - self.w / 2) / self.scale, self.cy - (y - self.h / 2) / self.scale

    def segments(self, s: np.ndarray) -> np.ndarray:
        """Đoạn thẳng (n, 4) từ mm sang điểm trên màn hình."""
        mid = self.w / 2, self.h / 2
        return (s - (self.cx, self.cy, self.cx, self.cy)) * self.scale * (1, -1, 1, -1) + (*mid, *mid)

    def place(self, cx: float, cy: float, scale: float) -> None:
        cx, cy, scale = float(cx), float(cy), float(scale)      # số của numpy thì Qt có chỗ không nhận
        if not all(map(math.isfinite, (cx, cy, scale))):
            return
        self.cx, self.cy = (min(max(v, -CENTER_MAX), CENTER_MAX) for v in (cx, cy))
        self.scale = min(max(scale, SCALE_MIN), SCALE_MAX)

    def zoom(self, k: float, x: float, y: float) -> None:
        """Phóng k lần, điểm bản vẽ nằm ở (x, y) trên màn hình đứng yên."""
        wx, wy = self.world(x, y)
        scale = min(max(self.scale * k, SCALE_MIN), SCALE_MAX)
        self.place(wx - (x - self.w / 2) / scale, wy + (y - self.h / 2) / scale, scale)

    def show(self, low, high, air: float = 1.0) -> None:
        """Vừa khít khung từ low tới high; air: nhân thêm cho thoáng mép."""
        w, h = high[0] - low[0], high[1] - low[1]
        if max(w, h) > 0:
            fits = min(self.w / max(w, 1e-12), self.h / max(h, 1e-12)) / air
            self.place((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, fits)


# ---------------------------------------------------------------- vẽ đoạn thẳng

def segments_of(lines: Iterable[np.ndarray]) -> np.ndarray:
    """Các đường gấp khúc -> đoạn thẳng (n, 4)."""
    return np.concatenate([np.empty((0, 4)), *(np.hstack((p[:-1], p[1:])) for p in lines)])


def draw_segments(p: QtGui.QPainter, s: np.ndarray) -> None:
    """Vẽ các đoạn (n, 4) đã ở toạ độ của p. Đưa thẳng vùng nhớ cho Qt: nhanh gấp 3 lần dựng QPainterPath."""
    if len(s):
        s = np.ascontiguousarray(s, dtype=np.float64)       # QLineF là 4 số thực 64 bit; s phải sống tới khi vẽ xong
        p.drawLines(shiboken6.wrapInstance(s.ctypes.data, QtCore.QLineF), len(s))


def crisp(s: np.ndarray) -> np.ndarray:
    """Đoạn nằm ngang, thẳng đứng dời về giữa hàng điểm ảnh: không thì khử răng cưa chia nét ra 2 hàng, vừa mờ vừa dày."""
    s = s.copy()
    for k in (0, 1):
        flat = np.abs(s[:, k] - s[:, k + 2]) < 0.01
        s[flat, k] = s[flat, k + 2] = np.floor(s[flat, k]) + 0.5
    return s


def draw_points(p: QtGui.QPainter, pts: np.ndarray) -> None:
    if len(pts):
        pts = np.ascontiguousarray(pts, dtype=np.float64)
        p.drawPoints(shiboken6.wrapInstance(pts.ctypes.data, QtCore.QPointF), len(pts))


def pen(color, width: float = 1) -> QtGui.QPen:
    out = QtGui.QPen(QtGui.QColor(*color) if isinstance(color, tuple) else QtGui.QColor(color), width)
    out.setCosmetic(True)
    return out


def clip(s: np.ndarray, x0, y0, x1, y1) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Cắt các đoạn vươn quá xa về khung (nới rộng) -> (đoạn, hàng còn lại, phần bị cắt ở đầu 0..1). Chỉ nhận đoạn có hộp bao
    chạm khung; đoạn không vươn xa thì giữ nguyên."""
    head = np.zeros(len(s))
    rows = np.arange(len(s))
    far = np.flatnonzero((np.abs(s) > FAR).any(axis=1))
    if not len(far):
        return s, rows, head
    a, d = s[far, :2], s[far, 2:] - s[far, :2]
    low, high = np.array((x0, y0)) - 100, np.array((x1, y1)) + 100
    with np.errstate(divide="ignore", invalid="ignore"):
        one, two = (low - a) / d, (high - a) / d
    flat = d == 0                                           # song song với mép khung: mép đó không cắt được đoạn
    t0 = np.maximum(np.where(flat, 0, np.minimum(one, two)).max(axis=1), 0)
    t1 = np.minimum(np.where(flat, 1, np.maximum(one, two)).min(axis=1), 1)
    s, keep = s.copy(), np.ones(len(s), bool)
    s[far] = np.hstack((a + d * t0[:, None], a + d * t1[:, None]))
    head[far], keep[far] = t0, t0 <= t1
    return s[keep], rows[keep], head[keep]


def dashes(s: np.ndarray, run: np.ndarray, on: float, off: float) -> np.ndarray:
    """Chia đoạn thành nét đứt; run: quãng đường từ đầu nét tới đầu đoạn, để nét đứt chạy liền qua các đỉnh."""
    size = np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1])
    step = on + off
    first = np.floor(run / step)
    count = (np.floor((run + size) / step) - first).astype(int) + 1
    row = np.repeat(np.arange(len(s)), count)
    k = first[row] + np.arange(len(row)) - np.repeat(np.cumsum(count) - count, count)
    a = np.maximum(k * step - run[row], 0)
    b = np.minimum(k * step + on - run[row], size[row])
    keep = b > a
    row, a, b = row[keep], a[keep, None], b[keep, None]
    way = (s[row, 2:] - s[row, :2]) / size[row, None]
    return np.hstack((s[row, :2] + way * a, s[row, :2] + way * b))


# ---------------------------------------------------------------- nét gom thành cụm

@dataclass
class Lines:
    """Đoạn thẳng và chấm của 1 mảnh, ứng với 1 mức gộp đỉnh."""
    segs: np.ndarray            # (n, 4) mm
    inks: np.ndarray            # số màu từng đoạn
    run: np.ndarray             # mm từ đầu nét tới đầu đoạn
    dots: np.ndarray            # (m, 2) nét thu lại còn 1 điểm
    dot_inks: np.ndarray


class Chunk:
    """Các nét sửa chung 1 lượt, chia thành mảnh để vẽ dần."""

    def __init__(self, parts: dict[str, list], ink: Callable[[tuple], int]):
        self.parts = parts                                  # handle -> Space.parts
        strokes, size = [[]], 0
        for rgb, _, pts in (part for some in parts.values() for part in some):
            for k in range(0, max(len(pts) - 1, 1), PIECE - 1):                 # nét rất dài: khúc sau bắt đầu ở đỉnh cuối khúc trước
                some = pts[k:k + PIECE]
                if size + len(some) > PIECE and strokes[-1]:
                    strokes.append([])
                    size = 0
                strokes[-1].append((ink(rgb), some))
                size += len(some)
        self.pieces = [Piece(some) for some in strokes if some]


class Piece:
    def __init__(self, strokes: list[tuple[int, np.ndarray]]):
        self.pts = np.concatenate([pts for _, pts in strokes])
        size = np.array([len(pts) for _, pts in strokes], int)
        self.start = np.zeros(len(self.pts), bool)          # đỉnh đầu của từng nét
        self.start[np.cumsum(size) - size] = True
        self.inks = np.repeat(np.array([k for k, _ in strokes], np.int32), size)
        self.box = box_of(self.pts)
        self._lines: dict[float, Lines] = {}                # đủ đỉnh (0) và mức gộp dùng gần nhất

    def lines(self, tol: float) -> Lines:
        got = self._lines.get(tol)
        if got is None:
            self._lines = {t: v for t, v in self._lines.items() if t == 0}
            got = self._lines[tol] = self._reduce(tol)
        return got

    def _reduce(self, tol: float) -> Lines:
        """Bỏ đỉnh nằm cùng ô vuông cạnh tol với đỉnh đứng trước."""
        cell = np.floor((self.pts - self.box[:2]) / tol) if tol else self.pts
        keep = self.start.copy()
        keep[1:] |= (cell[1:] != cell[:-1]).any(axis=1)
        pts, start, inks = self.pts[keep], self.start[keep], self.inks[keep]
        inner = ~start[1:]                                  # đỉnh i+1 nối với đỉnh i
        segs = np.hstack((pts[:-1], pts[1:]))[inner]
        size = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1])
        before = np.cumsum(size) - size
        first = start[:-1][inner]                           # đoạn đầu của từng nét
        run = before - before[first][np.cumsum(first) - 1] if len(segs) else before
        alone = start & np.append(start[1:], True)
        return Lines(segs, inks[1:][inner], run, pts[alone], inks[alone])


def box_of(pts: np.ndarray) -> np.ndarray:
    """(x0, y0, x1, y1); không có điểm nào thì NaN: không chạm khung nào."""
    return np.concatenate((pts.min(axis=0), pts.max(axis=0))) if len(pts) else np.full(4, np.nan)


class Scene:
    """Hình của 1 nhóm nét, chia cụm theo vị trí để vùng ngoài khung nhìn bỏ được cả cụm."""

    def __init__(self, space: Space, color: Callable[[tuple], tuple]):
        self.space = space
        self._color = color                                 # màu của nét -> màu vẽ ra
        self.colors: list[tuple] = []                       # số màu -> màu vẽ ra
        self._inks: dict[tuple, int] = {}
        self.chunks: list[Chunk] = []
        self._home: dict[str, int] = {}                     # handle -> cụm

    def _ink(self, rgb: tuple) -> int:
        k = self._inks.get(rgb)
        if k is None:
            k = self._inks[rgb] = len(self.colors)
            self.colors.append(self._color(rgb))
        return k

    def load(self, handles: Iterable[str]) -> None:
        parts = [(h, got) for h in handles if (got := self.space.parts(h))]
        if len(parts) > CHUNK:                              # cắt thành cột theo x, mỗi cột cắt theo y
            at = np.array([got[0][2][0] for _, got in parts])
            columns = np.array_split(np.argsort(at[:, 0], kind="stable"), math.ceil(math.sqrt(len(parts) / CHUNK)))
            parts = [parts[k] for col in columns for k in col[np.argsort(at[col, 1], kind="stable")]]
        groups = [dict(parts[k:k + CHUNK]) for k in range(0, len(parts), CHUNK)]
        self.chunks = [Chunk(g, self._ink) for g in groups]
        self._home = {h: k for k, g in enumerate(groups) for h in g}

    def update(self, changed: Iterable[str]) -> np.ndarray:
        """Dựng lại các cụm có nét đổi -> khung bao (mm) chỗ phải vẽ lại, tính cả hình cũ."""
        dirty, seen = {}, []
        for h in changed:
            k = self._home.get(h)
            if k is None:
                k = len(self.chunks) - 1
                if k < 0 or len(dirty.get(k) or self.chunks[k].parts) >= CHUNK:
                    self.chunks.append(Chunk({}, self._ink))
                    k += 1
                self._home[h] = k
            if k not in dirty:
                dirty[k] = dict(self.chunks[k].parts)
            now = self.space.parts(h)
            seen += [pts for _, _, pts in (*dirty[k].pop(h, ()), *now)]
            if now:
                dirty[k][h] = now
            else:
                del self._home[h]
        for k, parts in dirty.items():
            self.chunks[k] = Chunk(parts, self._ink)
        return box_of(np.concatenate(seen)) if seen else box_of(np.empty((0, 2)))


# ---------------------------------------------------------------- ảnh

class Sheet:
    """1 tấm ảnh và chỗ của nó trên lưới điểm ảnh chung."""

    def __init__(self, left: int, top: int, w: int, h: int, scale: float, clear: bool):
        self.left, self.top, self.scale = left, top, scale
        self.sharp = False                                  # nét vẽ đúng tỉ lệ, không phải co giãn từ ảnh cũ
        self.image = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32_Premultiplied if clear else QtGui.QImage.Format_RGB32)

    def rect(self) -> QtCore.QRect:
        return self.image.rect()

    def covers(self, x, y, w, h) -> bool:
        return (self.left <= x and self.top <= y and self.left + self.image.width() >= x + w
                and self.top + self.image.height() >= y + h)


class Picture:
    """Ảnh của 1 Scene, rộng hơn khung nhìn 1 chút. Kéo thì dời ảnh và chỉ vẽ thêm phần mới lộ ra. Phóng thì tạm co giãn ảnh cũ,
    ảnh đúng tỉ lệ vẽ dần qua các lần gọi `work` rồi mới thay vào; ảnh co giãn bị hở mép thì vẽ mép trước."""

    def __init__(self, scene: Scene, ground: str, dashed: bool = False):
        self.scene = scene
        self.ground = QtGui.QColor(ground)
        self.dashed = dashed                                # nhóm chọn: nền trong suốt, nét đứt
        self.renders = 0                                    # số lần phải vẽ nét vào ảnh
        self.sheet: Sheet | None = None
        self._job: Iterator | None = None                   # việc vẽ dần đang dở
        self._goal: Sheet | None = None                     # ảnh đang vẽ dần; None: còn đang vẽ mép

    @property
    def working(self) -> bool:
        return self._job is not None

    def drop(self) -> None:
        self.sheet = None
        self._stop()

    def _stop(self):
        self._job = self._goal = None

    def draw(self, p: QtGui.QPainter, view: View, dpr: float) -> None:
        """Vẽ lên khung nhìn; ảnh chưa đúng tỉ lệ thì bắt đầu việc vẽ dần (`working`)."""
        if not self.scene.chunks:
            self.drop()
            return
        scale = view.scale * dpr
        w, h = math.ceil(view.w * dpr), math.ceil(view.h * dpr)
        x = round(view.cx * scale - view.w * dpr / 2)
        y = round(-view.cy * scale - view.h * dpr / 2)
        if self.sheet is None or self.sheet.sharp and self.sheet.scale == scale:
            self._stop()
            if self.sheet is None or not self.sheet.covers(x, y, w, h):
                self._move_to(x, y, w, h, scale)
            at = QtCore.QPointF((self.sheet.left - x) / dpr, (self.sheet.top - y) / dpr)
            self.sheet.image.setDevicePixelRatio(dpr)
            p.drawImage(at, self.sheet.image)
            self.sheet.image.setDevicePixelRatio(1)
            return
        k = scale / self.sheet.scale
        seen, target = self._stretched(x, y, w, h, k)
        p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, k < 1)            # thu nhỏ mà không làm mượt thì mất nét mảnh
        p.drawImage(QtCore.QRectF(target.x() / dpr, target.y() / dpr, target.width() / dpr, target.height() / dpr),
                    self.sheet.image, seen)
        bare = not target.toAlignedRect().contains(QtCore.QRect(0, 0, w, h))
        goal = self._goal
        # việc vẽ mép thì để chạy cho xong dù khung nhìn đã đổi: lăn nhanh liên tục vẫn có hình ở mép
        if self._job is None or goal and (goal.scale != scale or not goal.covers(x, y, w, h) or bare):
            self._goal = None
            self._job = self._draw_slowly(x, y, w, h, scale, bare)

    def _stretched(self, x, y, w, h, k: float) -> tuple[QtCore.QRectF, QtCore.QRectF]:
        """(phần ảnh đang có dùng được, chỗ của nó trong khung (x, y, w, h)) khi co giãn ảnh k lần."""
        s = self.sheet
        seen = QtCore.QRectF(x / k, y / k, w / k, h / k) & QtCore.QRectF(s.left, s.top, s.image.width(), s.image.height())
        target = QtCore.QRectF(seen.x() * k - x, seen.y() * k - y, seen.width() * k, seen.height() * k)
        return seen.translated(-s.left, -s.top), target

    # ------------------------------------------------------------ vẽ dần

    def work(self, seconds: float) -> bool:
        """Vẽ tiếp chừng `seconds` giây; True: ảnh vừa thay, phải vẽ lại khung nhìn. Lỗi thì bỏ việc này, ảnh cũ còn nguyên."""
        end, before = time.perf_counter() + seconds, self.sheet
        try:
            while self._job is not None:
                if next(self._job, self) is self:
                    self._stop()
                if self.sheet is not before or time.perf_counter() >= end:
                    break
        except BaseException:
            self._stop()
            raise
        return self.sheet is not before

    def _draw_slowly(self, x, y, w, h, scale: float, bare: bool) -> Iterator:
        if bare:
            sheet = self._new_sheet(x, y, w, h, scale)
            size = sheet.image.width(), sheet.image.height()
            seen, target = self._stretched(sheet.left, sheet.top, *size, scale / self.sheet.scale)
            # chỉ giữ các điểm ảnh nằm trọn trong ảnh cũ, còn lại vẽ mới
            inner = QtCore.QRect(QtCore.QPoint(math.ceil(target.left()), math.ceil(target.top())),
                                 QtCore.QPoint(math.floor(target.right()) - 1, math.floor(target.bottom()) - 1))
            with QtGui.QPainter(sheet.image) as p:
                p.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
                p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
                p.drawImage(target, self.sheet.image, seen)
            yield
            yield from self._paint(sheet, QtGui.QRegion(sheet.rect()) - QtGui.QRegion(inner))
            self.sheet = sheet
            yield
        self._goal = sheet = self._new_sheet(x, y, w, h, scale)
        yield from self._paint(sheet, QtGui.QRegion(sheet.rect()))
        sheet.sharp = True
        self.sheet = sheet

    # ------------------------------------------------------------ vẽ ngay

    def _new_sheet(self, x, y, w, h, scale: float) -> Sheet:
        """Tấm ảnh trống quanh khung nhìn."""
        mx, my = math.ceil(w * MARGIN), math.ceil(h * MARGIN)
        return Sheet(x - mx, y - my, w + 2 * mx, h + 2 * my, scale, self.dashed)

    def _move_to(self, x, y, w, h, scale: float):
        """Ảnh mới quanh khung nhìn; phần trùng với ảnh cũ thì chép, chỉ vẽ phần còn lại."""
        old, new = self.sheet, self._new_sheet(x, y, w, h, scale)
        todo = QtGui.QRegion(new.rect())
        if old is not None:
            dx, dy = old.left - new.left, old.top - new.top
            if abs(dx) < 1 << 20 and abs(dy) < 1 << 20:     # xa hơn thì chắc chắn không trùng, mà tràn số của QPoint
                with QtGui.QPainter(new.image) as p:
                    p.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
                    p.drawImage(dx, dy, old.image)
                todo -= QtGui.QRegion(old.rect().translated(dx, dy))
        for _ in self._paint(new, todo):
            pass
        new.sharp = True
        self.sheet = new

    def touch(self, box: np.ndarray) -> None:
        """Nét vừa đổi trong khung bao (mm): vẽ lại ngay phần ảnh đó, việc vẽ dần thì làm lại từ đầu."""
        self._stop()
        if self.sheet is None or np.isnan(box[0]):
            return
        sheet, pad = self.sheet, PAD + 1
        s, size = sheet.scale, (sheet.image.width(), sheet.image.height())
        x0, x1 = (min(max(v * s - sheet.left, -pad), size[0] + pad) for v in (box[0], box[2]))
        y0, y1 = (min(max(-v * s - sheet.top, -pad), size[1] + pad) for v in (box[3], box[1]))
        rect = QtCore.QRect(QtCore.QPoint(math.floor(x0) - pad, math.floor(y0) - pad),
                            QtCore.QPoint(math.ceil(x1) + pad, math.ceil(y1) + pad)) & sheet.rect()
        try:
            for _ in self._paint(sheet, QtGui.QRegion(rect)):
                pass
        except BaseException:
            self.drop()                                     # vẽ dở: bỏ cả ảnh, lần sau vẽ lại hết
            raise

    # ------------------------------------------------------------ vẽ nét vào ảnh

    def _paint(self, sheet: Sheet, region: QtGui.QRegion) -> Iterator:
        """Vẽ lại hoàn toàn 1 phần của ảnh, dừng (yield) sau mỗi mảnh."""
        self.renders += 1
        s = sheet.scale
        tol = 2.0 ** math.floor(math.log2(BLUR / s))        # theo bậc: phóng trong cùng 1 bậc dùng lại các đoạn đã gộp
        tol = tol if tol > FINE else 0.0
        corner = np.array((sheet.left, sheet.top) * 2, float)
        pieces = [piece for c in self.scene.chunks for piece in c.pieces]
        boxes = np.array([piece.box for piece in pieces]).reshape(-1, 4)[:, [0, 3, 2, 1]] * (s, -s, s, -s) - corner
        draws = (self._plain,)
        if self.dashed and sum(len(piece.pts) for piece in pieces) <= DASH_MAX:
            draws = self._mask, self._dashes                # che hết nét gốc rồi mới vẽ, không thì che mất nét đứt của mảnh trước
        for rect in region:
            with QtGui.QPainter(sheet.image) as p:
                p.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
                p.fillRect(rect, QtCore.Qt.transparent if self.dashed else self.ground)
            yield
            edges = rect.left() - PAD, rect.top() - PAD, rect.right() + 1 + PAD, rect.bottom() + 1 + PAD
            near = np.flatnonzero(_meets(boxes, *edges))
            for draw in draws:
                for k in near:
                    self._put(sheet, rect, edges, pieces[k].lines(tol), corner, draw)
                    yield

    def _put(self, sheet: Sheet, rect: QtCore.QRect, edges: tuple, got: Lines, corner: np.ndarray, draw: Callable):
        s = sheet.scale
        full = got.segs * (s, -s, s, -s) - corner
        keep = np.flatnonzero(_meets(full, *edges))
        full = full[keep]
        at, rows, head = clip(full, *edges)
        if len(at):
            full, keep = full[rows], keep[rows]
            run = got.run[keep] * s + head * np.hypot(full[:, 2] - full[:, 0], full[:, 3] - full[:, 1])
            with QtGui.QPainter(sheet.image) as p:
                p.setClipRect(rect)
                p.setRenderHint(QtGui.QPainter.Antialiasing)
                draw(p, crisp(at), got.inks[keep], run)
        if len(got.dots):
            self._put_dots(sheet.image, got.dots * (s, -s) - corner[:2], got.dot_inks, rect)

    def _plain(self, p, at: np.ndarray, ink: np.ndarray, run: np.ndarray):
        for k, rows in _by_ink(ink):
            p.setPen(pen(self.scene.colors[k]))
            draw_segments(p, at[rows])

    def _mask(self, p, at: np.ndarray, ink: np.ndarray, run: np.ndarray):
        """Che nét gốc để thấy rõ chỗ đứt."""
        p.setPen(pen(self.ground.name(), 3))
        draw_segments(p, at)

    def _dashes(self, p, at: np.ndarray, ink: np.ndarray, run: np.ndarray):
        for k, rows in _by_ink(ink):
            p.setPen(pen(self.scene.colors[k]))
            draw_segments(p, dashes(at[rows], run[rows], DASH, GAP))

    def _put_dots(self, image: QtGui.QImage, at: np.ndarray, ink: np.ndarray, rect: QtCore.QRect):
        """Nét bé hơn 1 điểm ảnh: ghi thẳng màu vào ảnh."""
        x, y = at = np.floor(at).T
        keep = (x >= rect.left()) & (x <= rect.right()) & (y >= rect.top()) & (y <= rect.bottom())
        x, y = at[:, keep].astype(int)
        if len(x):
            rgb = np.array([0xFF000000 | r << 16 | g << 8 | b for r, g, b in self.scene.colors], np.uint32)
            np.frombuffer(image.bits(), np.uint32).reshape(image.height(), image.bytesPerLine() // 4)[y, x] = rgb[ink[keep]]


def _by_ink(ink: np.ndarray) -> Iterator:
    """(số màu, các hàng có màu đó)."""
    if (ink == ink[0]).all():
        yield ink[0], slice(None)
        return
    order = np.argsort(ink, kind="stable")
    for rows in np.split(order, np.flatnonzero(np.diff(ink[order])) + 1):
        yield ink[rows[0]], rows
