"""Nút chọn màu: bấm vào thả xuống bảng ô màu."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.part_colors import COLUMNS, PART_COLORS
from ..i18n import tr


def swatch(color: str, w: int = 30, h: int = 14) -> QtGui.QIcon:
    pm = QtGui.QPixmap(w, h)
    pm.fill(QtGui.QColor(color))
    p = QtGui.QPainter(pm)
    p.setPen(QtGui.QColor("#808080"))
    p.drawRect(0, 0, w - 1, h - 1)
    p.end()
    return QtGui.QIcon(pm)


class PaletteButton(QtWidgets.QToolButton):
    """color = "#rrggbb" hoặc "" (mục đầu bảng: 'Tự động' / 'Mặc định')."""
    changed = QtCore.Signal(str)

    def __init__(self, color: str = "", auto: str = "Tự động"):
        super().__init__()
        self.auto = auto
        self.color = ""
        self.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.setIconSize(QtCore.QSize(30, 14))
        menu = QtWidgets.QMenu(self)
        menu.aboutToShow.connect(self._build)        # 31 nút con: chỉ dựng khi bấm mở (bảng nào cũng vài chục ô màu)
        self.setMenu(menu)
        self.btn_auto: QtWidgets.QPushButton | None = None
        self.set_color(color)

    def set_auto_text(self):
        """Đổi chữ mục đầu (đổi ngôn ngữ)."""
        if self.btn_auto is not None:
            self.btn_auto.setText(tr(self.auto))
        self.set_color(self.color)

    def _build(self):
        if self.btn_auto is not None:
            return
        menu = self.menu()
        host = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(host)
        grid.setContentsMargins(8, 8, 8, 8)
        grid.setSpacing(4)
        self.btn_auto = QtWidgets.QPushButton(tr(self.auto))
        self.btn_auto.setAutoDefault(False)
        self.btn_auto.clicked.connect(lambda: self.pick(""))
        grid.addWidget(self.btn_auto, 0, 0, 1, COLUMNS)
        for i, c in enumerate(PART_COLORS):
            b = QtWidgets.QToolButton()
            b.setFixedSize(30, 30)
            b.setStyleSheet(f"QToolButton{{background:{c};border:1px solid #808080;border-radius:3px;padding:0}}"
                            "QToolButton:hover{border:3px solid #4a90ff}")
            b.setToolTip(c)
            b.clicked.connect(lambda _=False, c=c: self.pick(c))
            grid.addWidget(b, 1 + i // COLUMNS, i % COLUMNS)
        act = QtWidgets.QWidgetAction(menu)
        act.setDefaultWidget(host)
        menu.addAction(act)

    def set_color(self, color: str):
        """Đổi màu hiển thị, không phát tín hiệu."""
        self.color = color if color in PART_COLORS else ""
        self.setIcon(swatch(self.color) if self.color else QtGui.QIcon())
        self.setText("" if self.color else tr(self.auto))

    def pick(self, color: str):
        self.menu().close()
        if color != self.color:
            self.set_color(color)
            self.changed.emit(self.color)

    def wheelEvent(self, e):
        e.ignore()
