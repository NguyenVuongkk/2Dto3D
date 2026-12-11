"""Khung hiển thị 2D: vẽ DXF giống AutoCAD, bật/tắt layer (giữ nguyên bản vẽ, không vẽ thêm)."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration
from ezdxf.addons.drawing.pyqt import (CorrespondingDXFEntity, CorrespondingDXFParentStack,
                                       PyQtBackend)

from ..i18n import tr
from . import theme

BG = theme.VIEW2D_BG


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
        self._has_doc = False
        self._empty_hint()

    def retranslate(self):
        """Đổi ngôn ngữ: vẽ lại dòng hướng dẫn khi chưa có bản vẽ."""
        if not self._has_doc:
            self.scene().clear()
            self._empty_hint()

    def _empty_hint(self):
        t = self.scene().addSimpleText(tr("Kéo thả file DXF vào đây hoặc bấm  Mở DXF"))
        t.setBrush(QtGui.QColor(theme.TEXT_MUTED))
        f = t.font()
        f.setPointSize(14)
        t.setFont(f)
        t.setTransform(QtGui.QTransform.fromScale(1, -1))

    def reset(self):
        """Về trạng thái ban đầu: xoá bản vẽ, hiện dòng hướng dẫn."""
        self.scene().clear()
        self._has_doc = False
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
