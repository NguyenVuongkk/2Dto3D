"""Thứ chạy theo con trỏ khi vẽ sketch trong cửa sổ Thiết kế 3D: nét xem trước, nét đang rê, đường gióng, dấu bắt điểm, khung chọn, số.
Vẽ đè bằng QPainter, không đụng tới hình VTK."""
from __future__ import annotations

from functools import lru_cache

from PySide6 import QtCore, QtGui

from ..core import sketch_geo as sk
from ..core.sketch_geo import SketchError
from ..i18n import tr
from . import design3d_dim as dd
from . import design3d_sketch_tools as st
from . import design3d_view as dv
from .design3d_panels import fmt
from .design3d_sketch_ops import BY_NUMBER, PICK_FIRST
from .design3d_sketch_snap import REAL

ANGLES = {"Góc", "Góc quét"}                                # các số tính bằng độ
HINTS = {"NGANG": "H", "DỌC": "V", "TIẾP TUYẾN": "TAN", "VUÔNG GÓC": "PERP", "NÉT": "COIN", "END": "COIN", "MID": "MID", "CEN": "COIN",
         "GIAO": "COIN", "GỐC": "COIN", "QUA": "COIN"}      # loại bắt điểm -> ký hiệu vàng cạnh con trỏ
points = lru_cache(maxsize=20000)(sk.points)


class LiveMixin:
    def _rubber(self):
        """Tính lại nét xem trước theo con trỏ rồi vẽ đè."""
        self.live, self.gone = [], None
        p, t = self.at, self.tool
        try:
            if p is not None or t in BY_NUMBER:
                self._preview_tool(p, t)
        except SketchError:
            pass
        self.view.overlay.update()

    def _preview_tool(self, p, t: str):
        if t in st.NEEDS:
            if self.pts:
                self.live = st.shape(t, self.pts, self._aim(p), self.opt, self.geo, self.bend, self.way < 0)
        elif t in PICK_FIRST:
            if self.ready:
                self.live = self._op_shown(p)
        elif t == "trim":
            if self.hot is not None:
                self.gone, self.live = self.geo[self.hot], self._trimmed(self.hot, p)
        elif t == "extend":
            got = self._extended(self.hot, p) if self.hot is not None else ""
            self.live = [] if isinstance(got, str) else [got]
        elif t in ("fillet", "chamfer"):
            q = self._corner_at(self._mouse)
            got = self._cornered(q) if q is not None else ""
            self.live = [] if isinstance(got, str) else [c for i, c in enumerate(got) if i >= len(self.geo) or c != self.geo[i]]
        elif t == "offset":
            self.live = self._offset_new(self._locked([self._offset_gap(p)])[0], p)
        elif t == "convert":
            self.live = self._convert_under(self._mouse)

    def _paint_live(self, p, view):
        """Lớp vẽ đè: thứ dưới con trỏ, nét xem trước, đường gióng, dấu bắt điểm, số đang chạy."""
        if self.mode != "sketch" or self.frame is None:
            return
        m, hot = self._map(), QtGui.QColor(dv.EDGE_HOVER)

        def draw(curves, color, width, style=QtCore.Qt.SolidLine):
            path = QtGui.QPainterPath()
            for c in curves:
                q = self._px(m, points(c))
                path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(*x) for x in q]))
            p.setPen(QtGui.QPen(QtGui.QColor(color), width, style, QtCore.Qt.RoundCap))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawPath(path)
        if self.hot_rule is not None and self.hot_rule < len(self.sketch.rules):         # rê ký hiệu: sáng các nét liên quan
            draw([self.geo[i] for i, _ in self.sketch.rules[self.hot_rule].at if 0 <= i < len(self.geo)], hot, 3.5)
        if self.hot is not None and self.hot < len(self.geo) and self.gone is None:
            draw([self.geo[self.hot]], QtGui.QColor(255, 140, 26, 150), 4)
        for i, part in self.dim_refs:
            if i >= 0 and not part:
                draw([self.geo[i]], hot, 3.5)
        if self.gone is not None:
            draw([self.gone], dd.BAD, 4)
            draw(self.live, dv.ink(dv.LINE), 3)
        else:
            draw(self.live, hot, 2)
        dots = [r for r in (*self.refs, *self.dim_refs) if r[1] in dd.DOTS]
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(hot)
        for r in dots:
            p.drawEllipse(QtCore.QPointF(*self._px(m, self._dot(r))[0]), 5, 5)
        for a, b in self.guides:
            p.setPen(QtGui.QPen(QtGui.QColor("#5aa9ff" if dd.is_dark() else "#2f7fe0"), 1, QtCore.Qt.DashLine))
            p.drawLine(*(QtCore.QPointF(*x) for x in self._px(m, [a, b])))
        if self._box is not None:
            a, b = self._box
            color = QtGui.QColor(dv.EDGE_SEL if b.x() > a.x() else "#1d9e4b")      # trái -> phải xanh dương, phải -> trái xanh lá như AutoCAD
            p.setPen(QtGui.QPen(color, 1.2, QtCore.Qt.SolidLine if b.x() > a.x() else QtCore.Qt.DashLine))
            color.setAlpha(30)
            p.setBrush(color)
            p.drawRect(QtCore.QRectF(a, b).normalized())
            return
        if self.at is None:
            return
        q = QtCore.QPointF(*self._px(m, self.at)[0])
        if self.kind and self.tool in st.NEEDS or self.kind in REAL and self.tool in PICK_FIRST:
            _snap_mark(p, q, self.kind)
        icon = HINTS.get(self.kind)
        x = q.x() + 14
        if icon and self.tool in st.NEEDS:
            p.drawPixmap(QtCore.QPointF(x, q.y() - 26), dd.glyph(icon, dd.YELLOW))
        text = self._live_text()
        if text and self.entry is None:
            p.setFont(dd.dim_font())
            box = QtCore.QRectF(p.fontMetrics().boundingRect(text)).adjusted(-6, -3, 6, 3)
            c = view.canvas
            box.moveTopLeft(QtCore.QPointF(min(x + 4, c.width() - box.width() - 4), min(q.y() + 14, c.height() - box.height() - 4)))
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(28, 34, 42, 215))
            p.drawRoundedRect(box, 4, 4)
            p.setPen(QtGui.QColor("#ffffff"))
            p.drawText(box, QtCore.Qt.AlignCenter, text)

    def _live_text(self) -> str:
        """Số chạy cạnh con trỏ: 'Dài 25.3  Góc 45°'."""
        names = self._labels()
        if not names or (self.tool in st.NEEDS and not self.pts):
            return ""
        out = []
        for name, v in zip(names, self._locked(self._numbers(self.at))):
            mark = {"Đường kính": "Ø", "Bán kính": "R"}.get(name, tr(name) + " ")
            out.append(f"{mark}{fmt(round(v, 2))}{'°' if name in ANGLES else ''}")
        return "   ".join(out)


def _snap_mark(p, q, kind: str):
    """Dấu bắt điểm như AutoCAD: vuông = đầu, tam giác = giữa, tròn = tâm, X = giao, thoi = điểm 1/4, tròn có chữ thập = gốc."""
    p.setPen(QtGui.QPen(QtGui.QColor("#e91e63"), 2))
    p.setBrush(QtCore.Qt.NoBrush)
    x, y, r = q.x(), q.y(), 5.5
    line = lambda *v: p.drawLine(QtCore.QLineF(*v))  # noqa: E731
    if kind in ("END", "KHỐI"):
        p.drawRect(QtCore.QRectF(x - r, y - r, 2 * r, 2 * r))
    elif kind == "MID":
        p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(*v) for v in ((x - r - 1, y + r), (x + r + 1, y + r), (x, y - r - 1))]))
    elif kind in ("CEN", "GỐC"):
        p.drawEllipse(q, r, r)
        if kind == "GỐC":
            line(x - r - 3, y, x + r + 3, y)
            line(x, y - r - 3, x, y + r + 3)
    elif kind == "GIAO":
        line(x - r, y - r, x + r, y + r)
        line(x - r, y + r, x + r, y - r)
    elif kind == "QUA":
        p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(*v) for v in ((x - r - 1, y), (x, y - r - 1), (x + r + 1, y), (x, y + r + 1))]))
    else:                                                   # ngang, dọc, trên nét, gióng: chấm nhỏ
        p.setBrush(QtGui.QColor("#e91e63"))
        p.drawEllipse(q, 2.5, 2.5)
