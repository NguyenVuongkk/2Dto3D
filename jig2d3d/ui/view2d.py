"""Khung hiển thị 2D: vẽ DXF giống AutoCAD, bật/tắt layer, đánh dấu lỗi."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration
from ezdxf.addons.drawing.pyqt import (CorrespondingDXFEntity, CorrespondingDXFParentStack,
                                       PyQtBackend)

from ..i18n import tr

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
        self._focus_items: list[QtWidgets.QGraphicsItem] = []
        self._has_doc = False
        self._empty_hint()

    def retranslate(self):
        """Đổi ngôn ngữ: vẽ lại dòng hướng dẫn khi chưa có bản vẽ."""
        if not self._has_doc:
            self.scene().clear()
            self._empty_hint()

    def _empty_hint(self):
        t = self.scene().addSimpleText(tr("Kéo thả file DXF vào đây hoặc bấm  Mở DXF"))
        t.setBrush(QtGui.QColor("#8a94a6"))
        f = t.font()
        f.setPointSize(14)
        t.setFont(f)
        t.setTransform(QtGui.QTransform.fromScale(1, -1))

    def reset(self):
        """Về trạng thái ban đầu: xoá bản vẽ, hiện dòng hướng dẫn."""
        self.scene().clear()
        self._has_doc = False
        self._marks.clear()
        self._focus_items = []
        self._layer_items.clear()
        self.resetTransform()
        self.scale(1, -1)
        self._empty_hint()
        self.scene().setSceneRect(self.scene().itemsBoundingRect())

    # ------------------------------------------------------------ nạp file
    def load(self, doc):
        sc = self.scene()
        sc.clear()
        self._has_doc = True
        self._marks.clear()
        self._focus_items = []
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
        self._clear_focus()

    def add_marks(self, issues):
        self.clear_marks()
        for iss in issues:
            if iss.level == "info" or not iss.marks:
                continue
            color = QtGui.QColor("#ff3b3b" if iss.level == "error" else "#ffb020")
            for pts in iss.marks:
                it = self._poly(pts, color, 3)
                it.setToolTip(tr(iss.message))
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

    def _clear_focus(self):
        for it in self._focus_items:
            self.scene().removeItem(it)
        self._focus_items = []

    def _arrow(self, x, y, num, current):
        """Mũi tên đỏ cỡ cố định trên màn hình, mũi chỉ đúng vào (x, y)."""
        col = QtGui.QColor("#ff2020" if current else "#ff6a6a")
        L = 46 if current else 34
        path = QtGui.QPainterPath()
        path.moveTo(0, 0)
        path.lineTo(-L, -L)
        head = QtGui.QPainterPath()
        head.moveTo(0, 0)
        head.lineTo(-16, -5)
        head.lineTo(-5, -16)
        head.closeSubpath()
        pen = QtGui.QPen(col, 4 if current else 3)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        a = QtWidgets.QGraphicsPathItem(path)
        a.setPen(pen)
        h = QtWidgets.QGraphicsPathItem(head, a)
        h.setPen(QtGui.QPen(col, 1))
        h.setBrush(col)
        t = QtWidgets.QGraphicsSimpleTextItem(str(num), a)
        f = t.font()
        f.setPointSize(11 if current else 9)
        f.setBold(True)
        t.setFont(f)
        t.setBrush(col)
        br = t.boundingRect()
        t.setPos(-L - br.width() - 2, -L - br.height())
        for it in (a,):
            it.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
            it.setPos(x, y)
            it.setZValue(1003 if current else 1002)
            self.scene().addItem(it)
            self._focus_items.append(it)

    def focus_issue(self, iss, idx=0) -> int:
        """Hiện mũi tên ở mọi vị trí của cảnh báo, phóng tới vị trí idx. Trả về số vị trí."""
        self._clear_focus()
        spots = list(getattr(iss, "spots", None) or [])
        if not spots:
            if not iss.where:
                return 0
            x, y = iss.where
            r = 3.0
            if iss.marks and len(iss.marks) <= 4:
                xs = [p[0] for m in iss.marks for p in m]
                ys = [p[1] for m in iss.marks for p in m]
                r = max(3.0, (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2)
            spots = [(x, y, r)]
        idx %= len(spots)
        for k, (x, y, _) in enumerate(spots):
            self._arrow(x, y, k + 1, k == idx)
        x, y, r = spots[idx]
        pen = QtGui.QPen(QtGui.QColor("#00e5ff"), 2, QtCore.Qt.DashLine)
        pen.setCosmetic(True)
        rr = max(r, 1.0) + 1.0
        ring = self.scene().addEllipse(x - rr, y - rr, 2 * rr, 2 * rr, pen)
        ring.setZValue(1001)
        self._focus_items.append(ring)
        h = max(r * 4, 15.0)       # khung nhìn tối thiểu 30 mm quanh vị trí
        self.fitInView(QtCore.QRectF(x - h, y - h, 2 * h, 2 * h), QtCore.Qt.KeepAspectRatio)
        return len(spots)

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
