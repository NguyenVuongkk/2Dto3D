"""Tay nắm vẽ đè trên khung 3D của cửa sổ Thiết kế 3D lúc nhập 1 bước: mũi tên kéo để đổi chiều sâu / khoảng cách (số chạy theo con trỏ),
chấm tròn để dời tâm lỗ hoặc bỏ bản sao. Tính bằng phép chiếu của `Viewport`, không cần bộ chọn của VTK."""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from PySide6 import QtCore, QtGui

from . import theme
from .design3d_panels import fmt

LONG, NEAR, DOT = 46, 9, 8                                  # px: chiều dài mũi tên, vùng bắt chuột, vùng bắt chấm
STEPS = ((0.02, 0.1), (0.1, 0.5), (0.7, 1.0), (3.0, 5.0))   # (mm mỗi px tới mức này, bắt tròn mm)
GOLD, GOLD_ON = "#f5b301", "#ff7a1a"


def step_for(per_px: float) -> float:
    """Bước bắt tròn theo mức phóng: phóng to thì mịn hơn."""
    return next((s for k, s in STEPS if per_px < k), 10.0)


def rounded(v: float, step: float) -> float:
    return round(round(v / step) * step, 6) + 0.0


@dataclass
class Arrow:
    """Mũi tên nằm ở điểm `at + way × value`, kéo dọc `way`."""
    at: np.ndarray
    way: np.ndarray
    value: float                            # mm, có dấu
    drag: Callable                          # drag(giá trị mới)
    click: Callable                         # click(vị trí px): bấm mà không kéo
    text: Callable = fmt                    # số hiện cạnh con trỏ
    stops: list = field(default_factory=list)       # giá trị nên bắt vào (cao độ đỉnh của khối)

    def tip(self) -> np.ndarray:
        return self.at + self.way * self.value


@dataclass
class Dot:
    at: np.ndarray
    click: Callable | None = None           # click()
    drag: Callable | None = None            # drag(vị trí px)
    on: bool = True                         # False: bản sao đang bỏ


class Grips:
    """Tập tay nắm của bước đang nhập."""

    def __init__(self, view):
        self.view = view
        self.arrows: list[Arrow] = []
        self.dots: list[Dot] = []
        self.hover = None                                   # ('arrow' | 'dot', số)
        self.held = None
        self._start = None                                  # (px lúc bấm, giá trị lúc bấm, đã kéo chưa)

    def set(self, arrows=(), dots=()):
        self.arrows, self.dots = list(arrows), list(dots)
        if self.held is not None and self.held[1] >= len(self._list(self.held[0])):
            self.held = None
        self.view.overlay.put("grips", self._draw if self.arrows or self.dots else None)

    def clear(self):
        self.hover = self.held = None
        self.set()

    def _list(self, kind: str) -> list:
        return self.arrows if kind == "arrow" else self.dots

    def _line(self, a: Arrow):
        """(gốc mũi tên px, đỉnh px, px mỗi mm dọc hướng kéo)."""
        unit = 100 * self.view.per_px()                     # đoạn thử dài ~100 px cho phép chiếu đủ chính xác
        e = a.tip()
        p, q = self.view.to_px([e, e + a.way * unit])
        per = (q - p) / unit
        size = float(np.hypot(*per))
        if size * self.view.per_px() < 0.12:                # nhìn dọc theo hướng kéo: vẽ thẳng đứng, kéo lên / xuống
            per, size = np.array((0.0, -1.0)) / self.view.per_px(), 1 / self.view.per_px()
        return p, p + per / size * LONG * (1 if a.value >= 0 else -1), per

    def at(self, pos):
        """Tay nắm dưới con trỏ."""
        m = np.array((pos.x(), pos.y()))
        if self.dots:
            d = np.hypot(*(self.view.to_px([x.at for x in self.dots]) - m).T)
            k = int(np.argmin(d))
            if d[k] <= DOT:
                return "dot", k
        for k, a in enumerate(self.arrows):
            p, q, _ = self._line(a)
            t = min(max(float((m - p) @ (q - p)) / LONG ** 2, 0.0), 1.0)
            if np.hypot(*(p + (q - p) * t - m)) <= NEAR:
                return "arrow", k
        return None

    # --- chuột
    def press(self, pos) -> bool:
        self.held = self.at(pos)
        if self.held is None:
            return False
        x = self._list(self.held[0])[self.held[1]]
        self._start = pos, getattr(x, "value", 0.0), False
        return True

    def move(self, pos) -> bool:
        """Đang giữ tay nắm: kéo. Trả True nếu sự kiện đã dùng."""
        if self.held is None:
            return False
        at, was, moved = self._start
        if not moved and (pos - at).manhattanLength() < 4:
            return True
        self._start = at, was, True
        x = self._list(self.held[0])[self.held[1]]
        if self.held[0] == "dot":
            if x.drag:
                x.drag(pos)
            return True
        _, _, per = self._line(x)
        d = np.array((pos.x() - at.x(), pos.y() - at.y()))
        v = was + float(d @ per) / float(per @ per)
        near = min(x.stops, key=lambda s: abs(s - v), default=None)
        if near is None or abs(near - v) > 6 / float(np.hypot(*per)):
            near = rounded(v, step_for(self.view.per_px()))
        x.drag(near)
        return True

    def release(self, pos) -> bool:
        if self.held is None:
            return False
        kind, k = self.held
        x, moved = self._list(kind)[k], self._start[2]
        self.held = None
        self.view.overlay.update()
        if not moved and x.click:
            x.click(pos) if kind == "arrow" else x.click()
        return True

    def track(self, pos) -> bool:
        """Con trỏ động (không giữ chuột). True nếu đang ở trên 1 tay nắm."""
        now = self.at(pos)
        if now != self.hover:
            self.hover = now
            self.view.overlay.update()
        return now is not None

    # --- vẽ
    def _draw(self, p: QtGui.QPainter, _):
        if self.dots:
            for k, (q, x) in enumerate(zip(self.view.to_px([x.at for x in self.dots]), self.dots)):
                on = ("dot", k) in (self.hover, self.held)
                p.setPen(QtGui.QPen(QtGui.QColor("#1b1f26"), 1.2))
                p.setBrush(QtGui.QColor(GOLD_ON if on else GOLD if x.on else "#ffffff"))
                r = 6 if on else 4.5
                p.drawEllipse(QtCore.QPointF(*q), r, r)
                if not x.on:                                # bản sao đang bỏ: chấm rỗng gạch chéo
                    p.drawLine(QtCore.QPointF(q[0] - 3, q[1] - 3), QtCore.QPointF(q[0] + 3, q[1] + 3))
                    p.drawLine(QtCore.QPointF(q[0] - 3, q[1] + 3), QtCore.QPointF(q[0] + 3, q[1] - 3))
        for k, a in enumerate(self.arrows):
            on = ("arrow", k) in (self.hover, self.held)
            tail, tip, _ = self._line(a)
            d = (tip - tail) / LONG
            n = np.array((-d[1], d[0]))
            neck = tip - d * 17
            shape = QtGui.QPolygonF([QtCore.QPointF(*x) for x in (tail + n * 3, neck + n * 3, neck + n * 9, tip, neck - n * 9, neck - n * 3,
                                                                  tail - n * 3)])
            p.setPen(QtGui.QPen(QtGui.QColor("#1b1f26"), 1.2))
            p.setBrush(QtGui.QColor(GOLD_ON if on else GOLD))
            p.drawPolygon(shape)
            if on:
                self._label(p, tip + d * 12, a.text(a.value))

    @staticmethod
    def _label(p, at, text: str):
        f = p.font()
        f.setPixelSize(15)
        f.setBold(True)
        p.setFont(f)
        m = QtGui.QFontMetrics(f)
        w, h = m.horizontalAdvance(text) + 14, m.height() + 6
        box = QtCore.QRectF(at[0] + 8, at[1] - h / 2, w, h)
        p.setPen(QtGui.QPen(QtGui.QColor(theme.ACCENT), 1))
        p.setBrush(QtGui.QColor(theme.SURFACE))
        p.drawRoundedRect(box, 4, 4)
        p.setPen(QtGui.QColor(theme.TEXT))
        p.drawText(box, QtCore.Qt.AlignCenter, text)


def signed(v: float, step: float) -> float:
    """Chiều sâu không được bằng 0: giữ lại 1 bước nhỏ, đúng phía đang kéo."""
    return v if abs(v) > 1e-9 else math.copysign(step, v)
