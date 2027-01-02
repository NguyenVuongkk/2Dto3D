"""Phần chạy theo con trỏ, vẽ đè lên ảnh nền mỗi khung hình: hình xem trước, dấu bắt điểm, nút nắm, khung chọn, con trỏ."""
from __future__ import annotations

import math

import numpy as np
from PySide6 import QtCore, QtGui

from ...core import sketch_geo as sk
from ...core.draft.space import _meets
from .render import View, clip, crisp, draw_points, draw_segments, pen, segments_of

SNAP_COLOR = "#39e75f"
PREVIEW_COLOR = "#f0f3f7"
GRIP_COLOR, HOT_COLOR = "#3b82f6", "#ef4444"
INSIDE_COLOR, TOUCH_COLOR = "#3b82f6", "#34d399"            # khung chọn: trọn trong khung, chạm khung
CURSOR_COLOR = "#dfe5ec"
LABEL_BG = "#dd10141a"
MARK = 6                        # nửa cạnh dấu bắt điểm
GRIP = 9                        # cạnh nút nắm
PICK_BOX = 5                    # nửa cạnh ô bấm chọn
CURSOR_ARM = 45                 # nửa bề ngang con trỏ chữ thập
SAG = 0.25                      # điểm trên màn hình: hình xem trước lệch cung thật tối đa
MARKS = {                       # dấu bắt điểm như AutoCAD, các đường gấp khúc; CEN và TAN có thêm vòng tròn
    "END": [[(-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1)]],
    "MID": [[(-1, 1), (1, 1), (0, -1), (-1, 1)]],
    "CEN": [],
    "QUA": [[(0, -1), (1, 0), (0, 1), (-1, 0), (0, -1)]],
    "INT": [[(-1, -1), (1, 1)], [(-1, 1), (1, -1)]],
    "PER": [[(-1, -1), (-1, 1), (1, 1)], [(-1, 0), (0, 0), (0, 1)]],
    "TAN": [[(-1, -1), (1, -1)]],
    "NEA": [[(-1, -1), (1, -1), (-1, 1), (1, 1), (-1, -1)]],
}


def polyline(shape, scale: float) -> np.ndarray:
    """1 hình của `Ask.preview` -> đường gấp khúc (mm)."""
    if isinstance(shape, np.ndarray):
        return shape
    size = max((pr[2] for pr in sk.prims(shape) if pr[0] != "L"), default=0) * scale
    step = 2 * math.acos(1 - SAG / max(size, SAG))
    return sk.points(shape, min(max(step, math.radians(0.05)), math.radians(7.5)))


def draw_shapes(p: QtGui.QPainter, view: View, shapes: list) -> None:
    s = view.segments(segments_of([polyline(shape, view.scale) for shape in shapes]))
    p.setPen(pen(PREVIEW_COLOR))
    draw_segments(p, crisp(clip(s[_meets(s, 0, 0, view.w, view.h)], 0, 0, view.w, view.h)[0]))


def draw_frame(p: QtGui.QPainter, view: View, a, b) -> None:
    """Khung chọn từ a tới b: kéo sang phải nền xanh viền liền, kéo sang trái nền lục viền đứt."""
    touch = b[0] < a[0]
    color = QtGui.QColor(TOUCH_COLOR if touch else INSIDE_COLOR)
    line = pen(color)
    if touch:
        line.setStyle(QtCore.Qt.DashLine)
    (x0, x1), (y0, y1) = (sorted(v) for v in zip(view.screen(a), view.screen(b)))
    # góc thứ nhất có thể đã ra rất xa sau khi phóng to
    rect = QtCore.QRectF(x0, y0, x1 - x0, y1 - y0) & QtCore.QRectF(-20, -20, view.w + 40, view.h + 40)
    p.setPen(line)
    color.setAlpha(45)
    p.setBrush(color)
    p.drawRect(rect)
    p.setBrush(QtCore.Qt.NoBrush)


def draw_grips(p: QtGui.QPainter, view: View, points: np.ndarray, hot=None) -> None:
    """points: (n, 2) mm; hot: nút đang kéo."""
    at = view.segments(np.hstack((points, points)))[:, :2]
    half = np.array((view.w, view.h)) / 2
    at = at[(np.abs(at - half) <= half + GRIP).all(axis=1)]
    for color, size in ((CURSOR_COLOR, GRIP), (GRIP_COLOR, GRIP - 2)):
        p.setPen(_square(color, size))
        draw_points(p, at)
    if hot:
        p.setPen(_square(HOT_COLOR, GRIP))
        draw_points(p, np.array([view.screen(hot)]))


def _square(color: str, size: float) -> QtGui.QPen:
    out = pen(color, size)
    out.setCapStyle(QtCore.Qt.SquareCap)
    return out


def draw_snap(p: QtGui.QPainter, view: View, point, kind: str) -> None:
    """Dấu bắt điểm kèm tên loại."""
    x, y = view.screen(point)
    p.setPen(pen(SNAP_COLOR, 2))
    for line in MARKS[kind]:
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x + MARK * u, y + MARK * v) for u, v in line]))
    if kind in ("CEN", "TAN"):
        p.drawEllipse(QtCore.QPointF(x, y), MARK, MARK)
    draw_label(p, view, x + MARK + 6, y - MARK - 20, kind, SNAP_COLOR)


def draw_label(p: QtGui.QPainter, view: View, x: float, y: float, text: str, color: str = CURSOR_COLOR) -> None:
    """Chữ trên nền tối, góc trên trái ở (x, y), ép nằm trong khung nhìn."""
    size = p.fontMetrics().size(0, text)
    w, h = size.width() + 8, size.height() + 2
    box = QtCore.QRectF(max(0, min(x, view.w - w)), max(0, min(y, view.h - h)), w, h)
    p.fillRect(box, QtGui.QColor(LABEL_BG))
    p.setPen(QtGui.QColor(color))
    p.drawText(box, QtCore.Qt.AlignCenter, text)


def reading(base, point) -> str:
    """Khoảng cách và góc từ điểm gốc tới con trỏ."""
    deg = round(math.degrees(sk.angle(base, point)) % 360, 1) % 360
    return f"{sk.dist(base, point):.3f} < {deg:.1f}°"


def draw_cursor(p: QtGui.QPainter, x: float, y: float, cross: bool, box: bool) -> None:
    """cross: chữ thập (đang cho điểm), box: ô vuông (đang bấm nét); rảnh thì có cả hai."""
    p.setPen(pen(CURSOR_COLOR))
    gap = PICK_BOX if box else 0
    if cross:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            p.drawLine(QtCore.QPointF(x + dx * gap, y + dy * gap),
                       QtCore.QPointF(x + dx * CURSOR_ARM, y + dy * CURSOR_ARM))
    if box:
        p.drawRect(QtCore.QRectF(x - PICK_BOX, y - PICK_BOX, 2 * PICK_BOX, 2 * PICK_BOX))
