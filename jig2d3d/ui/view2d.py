"""Khung hiển thị 2D: vẽ DXF giống AutoCAD, bật/tắt layer (giữ nguyên bản vẽ, không vẽ thêm)."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ..i18n import tr
from . import theme
from .contrast import display_rgb, hex_to_rgb
from .start_panel import StartPanel

BG = theme.VIEW2D_BG
MIN_RATIO = 3.0          # tương phản tối thiểu của nét với nền
HL_RATIO = 7.0           # nét layer đang chọn / rê chuột
HL_WIDTH = 2.5           # hệ số dày nét khi nổi bật
DIM_OPACITY = 0.35       # độ đậm của layer khác khi có layer nổi bật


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
        # mặc định Qt gộp vùng bẩn theo từng đối tượng: đổi màu cả layer vài chục nghìn nét thì riêng việc gộp
        # đã đứng hình vài giây, vẽ lại cả khung chỉ mất phần mười giây
        self.setViewportUpdateMode(QtWidgets.QGraphicsView.FullViewportUpdate)
        self.scale(1, -1)
        self._layer_items: dict[str, list[QtWidgets.QGraphicsItem]] = {}
        self._base: dict = {}              # item -> (pen, brush) gốc từ DXF
        self._hl: str | None = None        # layer đang nổi bật
        self._user_view = False            # người dùng đã tự phóng / dịch
        self._press_scroll = None
        self._bg_rgb = hex_to_rgb(BG)
        self._color_cache: dict = {}
        self._pen_cache: dict = {}         # (màu, độ dày, nét) gốc + kiểu nổi bật -> QPen dùng chung
        self._has_doc = False
        self._empty_hint()
        # QGraphicsScene nhận "kéo vào" rồi từ chối lúc thả -> thả file giữa khung 2D không ăn. Tắt nhận thả ở đây để
        # cửa sổ chính (dragEnterEvent / dropEvent) xử lý như mọi chỗ khác.
        self.setAcceptDrops(False)
        self.viewport().setAcceptDrops(False)
        self.start = StartPanel(self)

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
        self._base.clear()
        self._pen_cache.clear()
        self._hl = None
        self._user_view = False
        self.resetTransform()
        self.scale(1, -1)
        self._empty_hint()
        self.scene().setSceneRect(self.scene().itemsBoundingRect())
        self.start.set_wanted(True)

    # ------------------------------------------------------------ nạp file
    def load(self, doc):
        # import ở đây (không ở đầu file): ezdxf.addons.drawing nặng, lúc mở phần mềm chưa cần
        from ezdxf.addons.drawing import Frontend, RenderContext
        from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration
        from ezdxf.addons.drawing.pyqt import CorrespondingDXFEntity, CorrespondingDXFParentStack, PyQtBackend

        sc = self.scene()
        sc.clear()
        self._has_doc = True
        self.start.set_wanted(False)
        self._layer_items.clear()
        self._base.clear()
        self._pen_cache.clear()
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
            self._base[it] = (it.pen() if hasattr(it, "pen") else None,
                              it.brush() if hasattr(it, "brush") else None)
        self._hl = None
        self._restyle(None, force=True)      # chỉ đổi màu lúc vẽ, dữ liệu DXF giữ nguyên
        self._user_view = False
        self.fit()

    def set_layer_visible(self, layer: str, on: bool):
        for it in self._layer_items.get(layer, []):
            it.setVisible(on)

    # ------------------------------------------------------------ màu hiển thị / nổi bật
    def _map_color(self, c: QtGui.QColor, ratio: float) -> QtGui.QColor:
        key = (c.rgb(), ratio)
        out = self._color_cache.get(key)
        if out is None:
            r, g, b = display_rgb((c.red(), c.green(), c.blue()), self._bg_rgb, ratio)
            out = QtGui.QColor(r, g, b, c.alpha())
            self._color_cache[key] = out
        return QtGui.QColor(out)

    def _restyle(self, layer: str | None, force: bool = False):
        """Vẽ lại màu nét: mọi nét tương phản >= 3:1; layer `layer` dày + sáng, layer khác mờ."""
        if layer is not None and layer not in self._layer_items:
            layer = None
        if not force and layer == self._hl:
            return
        prev, self._hl = self._hl, layer
        # rê chuột trên bảng layer: chỉ đổi màu 2 layer liên quan (đặt lại nét cho vài chục nghìn đối tượng
        # mỗi lần sẽ giật); độ mờ của layer khác chỉ đổi khi bật / tắt chế độ nổi bật
        fade_all = force or (prev is None) != (layer is None)
        for lay, items in self._layer_items.items():
            recolor = force or lay in (prev, layer)
            if not recolor and not fade_all:
                continue
            on = layer is not None and lay == layer
            ratio = HL_RATIO if on else MIN_RATIO
            k = HL_WIDTH if on else 1.0
            opacity = DIM_OPACITY if (layer is not None and not on) else 1.0
            for it in items:
                pen0, brush0 = self._base.get(it, (None, None)) if recolor else (None, None)
                if pen0 is not None:
                    key = (pen0.color().rgba(), pen0.widthF(), pen0.style().value, pen0.isCosmetic(), ratio, k)
                    p = self._pen_cache.get(key)
                    if p is None:          # bản vẽ vài chục nghìn nét chỉ có vài kiểu bút
                        p = QtGui.QPen(pen0)
                        p.setColor(self._map_color(pen0.color(), ratio))
                        if k != 1.0:
                            p.setWidthF(max(pen0.widthF(), 1.0) * k)
                        self._pen_cache[key] = p
                    it.setPen(p)
                if brush0 is not None and brush0.style() != QtCore.Qt.NoBrush:
                    b = QtGui.QBrush(brush0)
                    b.setColor(self._map_color(brush0.color(), ratio))
                    it.setBrush(b)
                if it.opacity() != opacity:
                    it.setOpacity(opacity)

    def set_highlight(self, layer: str | None):
        """Làm nổi bật 1 layer (None = trở lại bình thường)."""
        self._restyle(layer)

    # ------------------------------------------------------------ thao tác
    def fit(self):
        items = [it for its in self._layer_items.values() for it in its if it.isVisible()]
        rect = QtCore.QRectF()
        for it in items:
            rect = rect.united(it.sceneBoundingRect())
        if rect.isNull():
            rect = self.scene().itemsBoundingRect()
        vp = self.viewport().size()
        if vp.width() < 20 or vp.height() < 20:
            return          # khung chưa hiện / quá nhỏ: sẽ vừa lại khi hiện (showEvent)
        self.fitInView(rect.adjusted(-5, -5, 5, 5), QtCore.Qt.KeepAspectRatio)
        self._user_view = False

    def _autofit(self):
        if self._has_doc and not self._user_view:
            self.fit()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._autofit()                    # đổi cỡ cửa sổ / kéo thanh chia -> tự thu vừa

    def showEvent(self, ev):
        super().showEvent(ev)
        self._autofit()                    # chuyển sang tab 2D -> tự thu vừa

    def wheelEvent(self, ev: QtGui.QWheelEvent):
        k = 1.2 if ev.angleDelta().y() > 0 else 1 / 1.2
        self.scale(k, k)
        self._user_view = True

    def mouseMoveEvent(self, ev):
        p = self.mapToScene(ev.position().toPoint())
        self.mouse_at.emit(p.x(), p.y())
        super().mouseMoveEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == QtCore.Qt.MiddleButton or ev.button() == QtCore.Qt.LeftButton:
            self.fit()

    def mouseReleaseEvent(self, ev):
        super().mouseReleaseEvent(ev)
        if self._press_scroll is not None:
            now = (self.horizontalScrollBar().value(), self.verticalScrollBar().value())
            if now != self._press_scroll:
                self._user_view = True     # người dùng đã kéo (dịch) bản vẽ
            self._press_scroll = None

    def mousePressEvent(self, ev):
        self._press_scroll = (self.horizontalScrollBar().value(), self.verticalScrollBar().value())
        if ev.button() == QtCore.Qt.LeftButton and self._has_doc:
            from ezdxf.addons.drawing.pyqt import CorrespondingDXFEntity, CorrespondingDXFParentStack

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
