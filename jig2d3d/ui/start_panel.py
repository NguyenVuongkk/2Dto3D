"""Danh sách file vừa mở, hiện ngay giữa khung 2D khi chưa có bản vẽ: bấm 1 lần là mở lại."""
from __future__ import annotations

import os
import time

from PySide6 import QtCore, QtGui, QtWidgets

from ..i18n import tr
from . import theme

MAX_ROWS = 6
WIDTH = 520


class StartPanel(QtWidgets.QWidget):
    """Đặt chồng lên khung 2D, ngay dưới dòng "Kéo thả file DXF vào đây"."""
    opened = QtCore.Signal(str)

    def __init__(self, view: QtWidgets.QWidget):
        super().__init__(view)
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(4)
        self.files: list[str] = []
        self.wanted = True              # khung 2D đang trống
        view.installEventFilter(self)

    def set_files(self, files: list[str]):
        self.files = files[:MAX_ROWS]
        while self.lay.count():
            self.lay.takeAt(0).widget().deleteLater()
        if self.files:
            title = QtWidgets.QLabel(tr("File vừa mở (bấm để mở lại):"))
            theme.set_prop(title, role="muted")
            self.lay.addWidget(title)
        for p in self.files:
            b = QtWidgets.QPushButton()
            b.setStyleSheet("text-align: left;")
            b.setCursor(QtCore.Qt.PointingHandCursor)
            b.setAutoDefault(False)
            try:
                when = time.strftime("%d/%m/%Y %H:%M", time.localtime(os.path.getmtime(p)))
            except OSError:
                when = ""
            folder = os.path.basename(os.path.dirname(p))
            fm = QtGui.QFontMetrics(b.font())
            tail = f"   {folder}   {when}"
            name = fm.elidedText(os.path.basename(p), QtCore.Qt.ElideMiddle, WIDTH - 40 - fm.horizontalAdvance(tail))
            b.setText((name + tail).replace("&", "&&"))
            b.setToolTip(p)
            b.clicked.connect(lambda _=False, fn=p: self.opened.emit(fn))
            self.lay.addWidget(b)
        for i in range(self.lay.count()):       # ô mới thêm còn ẩn thì sizeHint = 0, khung xẹp mất
            self.lay.itemAt(i).widget().show()
        self.place()

    def set_wanted(self, on: bool):
        self.wanted = on
        self.place()

    def place(self):
        view = self.parentWidget()
        w = min(WIDTH, view.width() - 24)
        h = self.lay.sizeHint().height()
        top = view.height() // 2 + 28
        room = top + h <= view.height() - 8            # khung quá thấp thì thôi, vẫn còn menu "Gần đây"
        self.setVisible(self.wanted and bool(self.files) and room and w > 240)
        self.setGeometry((view.width() - w) // 2, top, w, h)
        self.raise_()

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Resize:
            self.place()
        return False
