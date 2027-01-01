"""Khung xem trước của cửa sổ Jig từ PCB: phôi, hốc tô đậm dần theo độ sâu, cửa sổ thủng, khung linh kiện, chỗ báo lỗi.

Nhìn từ mặt trên của jig (giống bản vẽ DXF xuất ra). Chỉ vẽ lại kết quả đã tính, không tính gì thêm.
"""
from __future__ import annotations

import math

from PySide6 import QtCore, QtGui, QtWidgets
from shapely import STRtree
from shapely.geometry import Point

from ..core.pcb_board import polygons
from ..core.pcb_store import norm
from ..core.rules import fmt
from ..i18n import tr
from . import theme

PLATE, SEAT, HOLE = "#5b6675", "#6d7988", theme.VIEW2D_BG
DEPTHS = ("#9fcdff", "#6babf0", "#4488db", "#2f69b6", "#22508f", "#193a69")     # nông -> sâu
PCB, FRAME, PADS, STOP = "#34d399", "#101418", "#d9a441", "#fbbf24"
LEVELS = {"error": theme.ERROR, "warning": theme.WARNING, "info": theme.INFO}
MAX_RINGS = 80              # nhiều chỗ báo hơn thế thì khỏi khoanh vòng, tô màu là đủ thấy


def depth_color(n: int, total: int) -> str:
    """Màu của bậc thứ n (0 = nông nhất): ít bậc thì vẫn cách nhau xa cho dễ phân biệt."""
    return DEPTHS[min(len(DEPTHS) - 1, round(n * (len(DEPTHS) - 1) / max(3, total - 1)))]


def outline_path(geoms) -> QtGui.QPainterPath:
    path = QtGui.QPainterPath()
    path.setFillRule(QtCore.Qt.OddEvenFill)
    for g in geoms:
        for p in polygons(g):
            for ring in (p.exterior, *p.interiors):
                path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y, *_ in ring.coords]))
    return path


class JigView(QtWidgets.QGraphicsView):
    picked = QtCore.Signal(str)                 # bấm vào linh kiện: khoá mã (pcb_store.norm)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QtWidgets.QGraphicsScene(self))
        self.setBackgroundBrush(QtGui.QColor(HOLE))
        self.setRenderHints(QtGui.QPainter.Antialiasing | QtGui.QPainter.TextAntialiasing)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.AnchorUnderMouse)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setDragMode(QtWidgets.QGraphicsView.ScrollHandDrag)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.setMouseTracking(True)
        self.setAcceptDrops(False)              # thả file vào đây thì để cửa sổ xử lý
        self.viewport().setAcceptDrops(False)
        self.scale(1, -1)
        self.jig = None
        self._tree = None
        self._user = False                      # người dùng đã tự phóng / kéo hình
        self._press = None
        self._marks: list[QtWidgets.QGraphicsItem] = []
        self._chosen: QtWidgets.QGraphicsItem | None = None

    # ------------------------------------------------------------------ vẽ
    def _add(self, geoms, fill=None, pen=None, width=1.0, z=0, alpha=255, style=QtCore.Qt.SolidLine):
        path = outline_path(geoms)
        if path.isEmpty():
            return None
        q = QtCore.Qt.NoPen
        if pen:
            q = QtGui.QPen(QtGui.QColor(pen), width, style)
            q.setCosmetic(True)
        b = QtCore.Qt.NoBrush
        if fill:
            c = QtGui.QColor(fill)
            c.setAlpha(alpha)
            b = QtGui.QBrush(c)
        it = self.scene().addPath(path, q, b)
        it.setZValue(z)
        return it

    def clear(self):
        self.scene().clear()
        self.jig, self._tree, self._marks, self._chosen = None, None, [], None

    def show_jig(self, jig):
        """Vẽ lại; giữ nguyên chỗ đang phóng nếu người dùng đã tự chỉnh và phôi không đổi cỡ."""
        same = self.jig is not None and self.jig.plate.equals(jig.plate)
        self.clear()
        self.jig = jig
        self._add([jig.plate], PLATE, theme.TEXT_MUTED, 1.2, 0)
        if jig.seat is not None:
            self._add([jig.seat], SEAT, theme.BORDER, 1, 1)
        for s in jig.stops:
            self._add([s.seat], SEAT, theme.BORDER, 1, 1)
        for n, k in enumerate(jig.pockets):
            self._add([k.region], depth_color(n, len(jig.pockets)), theme.BORDER, 1, 2 + n * 0.01)
        self._add([jig.windows], HOLE, theme.TEXT_MUTED, 1, 3)
        self._add(jig.board.pads.get(jig.down, []), PADS, None, z=4, alpha=90)
        known = [g for g, h, c in jig.items if h is not None]
        self._add(known, None, FRAME, 1, 5)
        self._add([g for g, h, c in jig.items if h is None], theme.ERROR, theme.ERROR, 1, 5, 120)
        self._add([jig.board.outline], None, PCB, 1.6, 6)
        for s in jig.stops:
            self._add([s.shape, *(Point(h).buffer(0.8) for h in s.holes)], STOP, STOP, 1.4, 7, 50)
        if jig.items:
            self._tree = STRtree([g for g, _, _ in jig.items])
        x0, y0, x1, y1 = jig.plate.bounds
        m = max(x1 - x0, y1 - y0)
        self.setSceneRect(x0 - m, y0 - m, x1 - x0 + 2 * m, y1 - y0 + 2 * m)     # chừa rộng để kéo hình thoải mái
        if not (same and self._user):
            self.fit()

    def mark(self, shapes, level: str = "error"):
        """Tô các chỗ của dòng báo đang chọn. Chỗ nằm ngoài khung nhìn thì thu hình lại cho thấy đủ."""
        for it in self._marks:
            self.scene().removeItem(it)
        self._marks = []
        shapes = [p for g in shapes for p in polygons(g)]
        if not shapes:
            return
        color = LEVELS[level]
        self._marks.append(self._add(shapes, color, color, 1.5, 20, 150))
        if len(shapes) <= MAX_RINGS:
            rings = [Point(p.envelope.centroid).buffer(math.dist(p.bounds[:2], p.bounds[2:]) / 2 + 2, 24) for p in shapes]
            self._marks.append(self._add(rings, None, color, 2, 21))
        seen = self.mapToScene(self.viewport().rect()).boundingRect()
        if not seen.contains(self._marks[-1].path().boundingRect()):
            self.fit()

    def choose(self, keys: set[str]):
        """Viền sáng các linh kiện của những mã đang chọn trong bảng."""
        if self._chosen is not None:
            self.scene().removeItem(self._chosen)
            self._chosen = None
        if self.jig is not None and keys:
            self._chosen = self._add([g for g, _, c in self.jig.items if c is not None and norm(c.key) in keys], "#ffffff", "#ffffff", 2, 15, 90)

    # ------------------------------------------------------------------ nhìn
    def fit(self):
        if self.jig is None or self.viewport().width() < 20:
            return
        x0, y0, x1, y1 = self.jig.plate.bounds
        m = 0.03 * max(x1 - x0, y1 - y0)
        self.fitInView(QtCore.QRectF(x0 - m, y0 - m, x1 - x0 + 2 * m, y1 - y0 + 2 * m), QtCore.Qt.KeepAspectRatio)
        self._user = False

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if not self._user:
            self.fit()

    def showEvent(self, ev):
        super().showEvent(ev)
        if not self._user:
            self.fit()

    def wheelEvent(self, ev):
        k = 1.2 if ev.angleDelta().y() > 0 else 1 / 1.2
        if 0.05 < self.transform().m11() * k < 2000:
            self.scale(k, k)
            self._user = True

    def mouseDoubleClickEvent(self, ev):
        self.fit()

    def item_at(self, pos: QtCore.QPointF):
        """(hình, chiều cao, linh kiện) dưới con trỏ, hoặc None."""
        if self._tree is None:
            return None
        hit = self._tree.query(Point(pos.x(), pos.y()), predicate="intersects")
        return self.jig.items[int(min(hit, key=lambda i: self.jig.items[i][0].area))] if len(hit) else None

    def mouseMoveEvent(self, ev):
        super().mouseMoveEvent(ev)
        got = self.item_at(self.mapToScene(ev.position().toPoint()))
        QtWidgets.QToolTip.showText(ev.globalPosition().toPoint(), self.describe(got) if got else "", self)

    def describe(self, item) -> str:
        _, h, c = item
        if c is None:
            return tr("Pad có kem hàn nhưng không có linh kiện nào trong file")
        name = "  ".join(t for t in (c.ref, c.code or c.value, c.package) if t)
        return name + "\n" + (tr("Cao {h} mm ({s})", h=fmt(h), s=tr(c.source or "kho")) if h is not None else tr("Chưa có chiều cao"))

    def mousePressEvent(self, ev):
        self._press = ev.position().toPoint()
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        super().mouseReleaseEvent(ev)
        if self._press is None:
            return
        if (ev.position().toPoint() - self._press).manhattanLength() > 4:
            self._user = True                   # đã kéo hình
        elif ev.button() == QtCore.Qt.LeftButton:
            got = self.item_at(self.mapToScene(self._press))
            if got and got[2] is not None:
                self.picked.emit(norm(got[2].key))
        self._press = None
