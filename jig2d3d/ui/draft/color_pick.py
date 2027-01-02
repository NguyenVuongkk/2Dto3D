"""Bảng chọn màu của CAD (ACI 1–255), xếp như bảng màu của AutoCAD."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ...core.draft.shapes import BYLAYER
from ...i18n import tr
from .. import theme
from ..contrast import aci_rgb, display_rgb, hex_to_rgb

Qt = QtCore.Qt
CELL = 15
ROWS = (                        # hàng trên cùng hay dùng nhất, dưới là các sắc màu đậm dần
    tuple(range(1, 10)), tuple(range(250, 256)),
    *(tuple(range(10 + k, 250, 10)) for k in (8, 6, 4, 2, 0, 1, 3, 5, 7, 9)),
)
GROUND = hex_to_rgb(theme.VIEW2D_BG)


def swatch(rgb: tuple | None, size: int = 14) -> QtGui.QIcon:
    """Ô màu đúng như nét hiện trên khung vẽ; None: các nét khác màu nhau."""
    pm = QtGui.QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent if rgb is None else QtGui.QColor(*display_rgb(rgb, GROUND)))
    with QtGui.QPainter(pm) as p:
        p.setPen(QtGui.QColor(theme.BORDER_LIGHT))
        p.drawRect(QtCore.QRectF(0.5, 0.5, size - 1, size - 1))
    return QtGui.QIcon(pm)




class Palette(QtWidgets.QWidget):
    picked = QtCore.Signal(int)

    def __init__(self, now: int | None = None, parent=None):
        super().__init__(parent)
        self.now = now
        self.setMouseTracking(True)
        self.setFixedSize(max(map(len, ROWS)) * CELL + 9, len(ROWS) * CELL + 15)

    def cell(self, aci: int) -> QtCore.QRect:
        row = next(k for k, r in enumerate(ROWS) if aci in r)
        return QtCore.QRect(4 + ROWS[row].index(aci) * CELL, 4 + row * CELL + (6 if row > 1 else 0), CELL, CELL)

    def at(self, pos) -> int | None:
        return next((aci for r in ROWS for aci in r if self.cell(aci).contains(pos)), None)

    def paintEvent(self, _):
        with QtGui.QPainter(self) as p:
            for aci in (a for r in ROWS for a in r):
                p.fillRect(self.cell(aci).adjusted(1, 1, -1, -1), QtGui.QColor(*aci_rgb(aci)))
            if self.now in range(1, 256):
                p.setPen(QtGui.QPen(QtGui.QColor(theme.TEXT), 2))
                p.drawRect(self.cell(self.now))

    def mouseMoveEvent(self, ev):
        aci = self.at(ev.position().toPoint())
        QtWidgets.QToolTip.showText(ev.globalPosition().toPoint(), str(aci) if aci else "", self)

    def mouseReleaseEvent(self, ev):
        aci = self.at(ev.position().toPoint())
        if aci and ev.button() == Qt.LeftButton:
            self.picked.emit(aci)


class ColorMenu(QtWidgets.QMenu):
    """Bấm 1 màu là nhận. by_layer: có thêm lựa chọn "Theo layer"."""
    picked = QtCore.Signal(int)

    def __init__(self, parent, now: int | None = None, by_layer: bool = False):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        if by_layer:
            self.addAction(tr("Theo layer"), lambda: self.picked.emit(BYLAYER))
        self.palette_ = Palette(now)
        self.palette_.picked.connect(self._take)
        box = QtWidgets.QWidgetAction(self)
        box.setDefaultWidget(self.palette_)
        self.addAction(box)

    def _take(self, aci: int) -> None:
        self.close()
        self.picked.emit(aci)
