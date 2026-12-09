"""Khung hiển thị 2D: vẽ DXF giống AutoCAD, bật/tắt layer, đánh dấu lỗi."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration
from ezdxf.addons.drawing.pyqt import (CorrespondingDXFEntity, CorrespondingDXFParentStack,
                                       PyQtBackend)

BG = "#212830"


class View2D(QtWidgets.QGraphicsView):
    mouse_at = QtCore.Signal(float, float)
    picked = QtCore.Signal(object)       # entity DXF được click

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QtWidgets.QGraphicsScene(self))
        self.setBackgroundBrush(QtGui.QColor(BG))
        self.setRenderHints(QtGui.QPainter.Antialiasing | QtGui.QPainter.TextAntialiasing)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QtWidgets.QGraphicsView.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setDragMode(QtWidgets.QGraphicsView.ScrollHandDrag)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.setMouseTracking(True)
        self.scale(1, -1)
        self._layer_items: dict[str, list[QtWidgets.QGraphicsItem]] = {}
        self._marks: list[QtWidgets.QGraphicsItem] = []
        self._focus: QtWidgets.QGraphicsItem | None = None
        self._empty_hint()

    def _empty_hint(self):
        t = self.scene().addSimpleText("Kéo thả file DXF vào đây hoặc bấm  Mở DXF")
        t.setBrush(QtGui.QColor("#8a94a6"))
        f = t.font()
        f.setPointSize(14)
        t.setFont(f)
        t.setTransform(QtGui.QTransform.fromScale(1, -1))

    # ------------------------------------------------------------ nạp file
    def load(self, doc):
        sc = self.scene()
        sc.clear()
        self._marks.clear()
        self._focus = None
        self._layer_items.clear()
        ctx = RenderContext(doc)
        cfg = Configuration(background_policy=BackgroundPolicy.CUSTOM, custom_bg_color=BG)
        Frontend(ctx, PyQtBackend(sc), config=cfg).draw_layout(doc.modelspace(), finalize=True)
        for it in sc.items():
            e = it.data(CorrespondingDXFEntity)
            if e is None:
                continue
            stack = it.data(CorrespondingDXFParentStack) or ()
            lay = e.dxf.get("layer", "0")
            if lay == "0" and stack:
                lay = stack[0].dxf.get("layer", "0")
            self._layer_items.setdefault(lay, []).append(it)
        # bỏ hình nền do ezdxf vẽ (nếu có) để dùng nền của view
        self.fit()

    def set_layer_visible(self, layer: str, on: bool):
        for it in self._layer_items.get(layer, []):
            it.setVisible(on)

    # -------------------------------------------------------------- lỗi
    def clear_marks(self):
        for it in self._marks:
            self.scene().removeItem(it)
        self._marks.clear()
        self._focus = None

    def add_marks(self, issues):
        self.clear_marks()
        for iss in issues:
            if iss.level == "info" or not iss.marks:
                continue
            color = QtGui.QColor("#ff3b3b" if iss.level == "error" else "#ffb020")
            for pts in iss.marks:
                it = self._poly(pts, color, 3)
                it.setToolTip(iss.message)
                self._marks.append(it)

    def _poly(self, pts, color, width):
        path = QtGui.QPainterPath(QtCore.QPointF(*pts[0]))
        for p in pts[1:]:
            path.lineTo(QtCore.QPointF(*p))
        pen = QtGui.QPen(color, width)
        pen.setCosmetic(True)
        it = self.scene().addPath(path, pen)
        it.setZValue(1000)
        return it

    def focus_issue(self, iss):
        if self._focus is not None:
            self.scene().removeItem(self._focus)
            self._focus = None
        if not iss.where:
            return
        x, y = iss.where
        r = 6.0
        if iss.marks:
            xs = [p[0] for m in iss.marks for p in m]
            ys = [p[1] for m in iss.marks for p in m]
            r = max(6.0, (max(xs) - min(xs)) / 2 + 3, (max(ys) - min(ys)) / 2 + 3)
            x, y = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        pen = QtGui.QPen(QtGui.QColor("#00e5ff"), 2, QtCore.Qt.DashLine)
        pen.setCosmetic(True)
        self._focus = self.scene().addEllipse(x - r, y - r, 2 * r, 2 * r, pen)
        self._focus.setZValue(1001)
        rect = QtCore.QRectF(x - r * 1.6, y - r * 1.6, r * 3.2, r * 3.2)
        self.fitInView(rect, QtCore.Qt.KeepAspectRatio)

    # ------------------------------------------------------------ thao tác
    def fit(self):
        items = [it for its in self._layer_items.values() for it in its if it.isVisible()]
        rect = QtCore.QRectF()
        for it in items:
            rect = rect.united(it.sceneBoundingRect())
        if rect.isNull():
            rect = self.scene().itemsBoundingRect()
        self.fitInView(rect.adjusted(-5, -5, 5, 5), QtCore.Qt.KeepAspectRatio)

    def wheelEvent(self, ev: QtGui.QWheelEvent):
        k = 1.2 if ev.angleDelta().y() > 0 else 1 / 1.2
        self.scale(k, k)

    def mouseMoveEvent(self, ev):
        p = self.mapToScene(ev.position().toPoint())
        self.mouse_at.emit(p.x(), p.y())
        super().mouseMoveEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == QtCore.Qt.MiddleButton or ev.button() == QtCore.Qt.LeftButton:
            self.fit()

    def mousePressEvent(self, ev):
        if ev.button() == QtCore.Qt.LeftButton:
            p = self.mapToScene(ev.position().toPoint())
            tol = 4 / max(self.transform().m11(), 1e-9)
            rect = QtCore.QRectF(p.x() - tol, p.y() - tol, 2 * tol, 2 * tol)
            for it in self.scene().items(rect):
                e = it.data(CorrespondingDXFEntity)
                if e is not None and it.isVisible():
                    stack = it.data(CorrespondingDXFParentStack) or ()
                    self.picked.emit(stack[0] if stack else e)
                    break
        super().mousePressEvent(ev)
