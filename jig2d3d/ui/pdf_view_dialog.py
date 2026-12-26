"""Hộp chọn góc xoay của bộ jig trên bản vẽ PDF, xem trước nguyên trang giấy."""
from __future__ import annotations

import traceback

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.safe_file import why
from ..i18n import tr
from . import theme
from .asm_pdf import AsmDrawing

PREVIEW_DPI = 170


class _Angle(QtWidgets.QWidget):
    """Thanh trượt + ô số của 1 góc."""
    changed = QtCore.Signal()

    def __init__(self, low: int, high: int):
        super().__init__()
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.box = QtWidgets.QSpinBox()
        self.box.setSuffix("°")
        self.box.setKeyboardTracking(False)
        for w in (self.slider, self.box):
            w.setRange(low, high)
        row.addWidget(self.slider, 1)
        row.addWidget(self.box)
        self.slider.valueChanged.connect(self.box.setValue)
        self.box.valueChanged.connect(self.slider.setValue)
        self.box.valueChanged.connect(lambda _: self.changed.emit())

    def value(self) -> int:
        return self.box.value()

    def show_value(self, v: float):
        for w in (self.slider, self.box):
            w.blockSignals(True)
            w.setValue(round(v))
            w.blockSignals(False)


class PdfViewDialog(QtWidgets.QDialog):
    """exec() = Accepted thì `view` là góc đã chọn (None = tự chọn góc cho hình to nhất)."""

    def __init__(self, parent, drawing: AsmDrawing, view, current=None, save=None):
        """current: góc đang xem trên khung 3D (None = không có). save(view): nhớ góc cho các lần xuất sau."""
        super().__init__(parent)
        self.drawing, self.view = drawing, view
        self.setWindowTitle(tr("Góc xoay bộ jig trên PDF"))
        lay = QtWidgets.QHBoxLayout(self)
        self.page = QtWidgets.QLabel()
        self.page.setAlignment(QtCore.Qt.AlignCenter)
        self.paper = drawing.pages[0].size
        room = self.screen().availableGeometry()
        high = min(900, room.height() - 120)
        k = min(high / self.paper[1], min(1180, room.width() - 420) / self.paper[0])
        self.page.setFixedSize(round(self.paper[0] * k), round(self.paper[1] * k))
        lay.addWidget(self.page)
        side = QtWidgets.QVBoxLayout()
        lay.addLayout(side)
        self.auto = QtWidgets.QCheckBox(tr("Tự chọn góc cho hình to nhất"))
        self.auto.setChecked(view is None)
        side.addWidget(self.auto)
        self.turn, self.tilt, self.roll = _Angle(-180, 180), _Angle(-90, 90), _Angle(-180, 180)
        for text, w in (("Xoay bộ jig (0° = nhìn mặt trước):", self.turn), ("Nhìn từ trên xuống (90° = nhìn thẳng đứng):", self.tilt),
                        ("Nghiêng hình (180° = lật ngược trên dưới):", self.roll)):
            side.addWidget(QtWidgets.QLabel(tr(text)))
            side.addWidget(w)
            w.changed.connect(self._angle_changed)
        self.btn_current = QtWidgets.QPushButton(tr("Lấy góc đang xem trên hình 3D"))
        self.btn_current.setAutoDefault(False)
        self.btn_current.setVisible(current is not None)
        self.btn_current.clicked.connect(lambda: self.set_view(current))
        side.addWidget(self.btn_current)
        self.error = QtWidgets.QLabel()
        self.error.setWordWrap(True)
        theme.set_prop(self.error, role="muted")
        side.addWidget(self.error)
        side.addStretch(1)
        row = QtWidgets.QHBoxLayout()
        self.ok, cancel = QtWidgets.QPushButton(tr("Xuất PDF")), QtWidgets.QPushButton(tr("Huỷ"))
        theme.set_prop(self.ok, primary="true")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.btn_save = QtWidgets.QPushButton(tr("Lưu góc nhìn"))
        self.btn_save.setAutoDefault(False)
        self.btn_save.setToolTip(tr("Nhớ góc này cho các lần xuất PDF sau, kể cả bản vẽ khác chưa chọn góc riêng"))
        self.btn_save.setVisible(save is not None)
        self.btn_save.clicked.connect(lambda: self._save(save))
        row.addStretch(1)
        row.addWidget(self.btn_save)
        row.addWidget(self.ok)
        row.addWidget(cancel)
        side.addLayout(row)
        self._wait = QtCore.QTimer(self)                 # kéo thanh trượt: vẽ lại khi dừng tay
        self._wait.setSingleShot(True)
        self._wait.setInterval(150)
        self._wait.timeout.connect(self.redraw)
        self.auto.toggled.connect(self._auto_changed)
        self._show_angles()
        self._wait.start()

    def _show_angles(self):
        turn, tilt, roll = (*(self.view if self.view is not None else self.drawing.auto_view()), 0.0)[:3]
        self.turn.show_value(turn)
        self.tilt.show_value(tilt)
        self.roll.show_value(roll)

    def _angle_changed(self):
        roll = float(self.roll.value())
        self.set_view((float(self.turn.value()), float(self.tilt.value()), *([roll] if roll else [])))

    def _save(self, save):
        try:
            save(self.view)
        except OSError as e:
            self.error.setText(tr("Không lưu được góc nhìn: {e}", e=why(e)))
            return
        self.btn_save.setText(tr("Đã lưu góc nhìn"))
        self.btn_save.setEnabled(False)

    def set_view(self, view):
        self.view = view
        self.btn_save.setText(tr("Lưu góc nhìn"))
        self.btn_save.setEnabled(True)
        self.auto.blockSignals(True)
        self.auto.setChecked(view is None)
        self.auto.blockSignals(False)
        self._show_angles()
        self._wait.start()

    def _auto_changed(self, on: bool):
        self.set_view(None if on else self.drawing.auto_view())

    def redraw(self):
        """Vẽ lại trang xem trước (cùng mã vẽ với file PDF)."""
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            d = self.drawing.plan(self.view)
            dpr = self.devicePixelRatioF()
            img = QtGui.QImage(round(self.page.width() * dpr), round(self.page.height() * dpr), QtGui.QImage.Format_RGB32)
            img.fill(QtCore.Qt.white)
            pt = QtGui.QPainter(img)
            pt.setRenderHints(QtGui.QPainter.Antialiasing | QtGui.QPainter.SmoothPixmapTransform)
            pt.scale(img.width() / self.paper[0], img.height() / self.paper[1])
            self.drawing.paint(pt, d, self.drawing.image(d, PREVIEW_DPI))
            pt.end()
            img.setDevicePixelRatio(dpr)
            self.page.setPixmap(QtGui.QPixmap.fromImage(img))
            self.error.clear()
        except Exception as e:
            traceback.print_exc()
            self.error.setText(tr("Lỗi xuất PDF:\n{e}", e=why(e)))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
