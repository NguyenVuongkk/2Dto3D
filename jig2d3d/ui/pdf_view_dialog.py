"""Hộp xem trước nguyên trang bản vẽ PDF: chọn góc xoay của bộ jig, tắt tạm từng chú thích."""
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


class _Paper(QtWidgets.QLabel):
    """Trang xem trước: rê chuột vào chữ chú thích thì sáng lên, bấm thì báo `picked`."""
    picked = QtCore.Signal(int)

    def __init__(self):
        super().__init__()
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setMouseTracking(True)
        self.boxes: dict[int, QtCore.QRectF] = {}      # chú thích đang hiện -> khung chữ (điểm màn hình)
        self.hot = -1

    def show_boxes(self, boxes: dict[int, QtCore.QRectF]):
        self.boxes = boxes
        self._light(self._at(QtCore.QPointF(self.mapFromGlobal(QtGui.QCursor.pos()))))

    def _at(self, pos: QtCore.QPointF) -> int:
        return next((i for i, r in self.boxes.items() if r.contains(pos)), -1)

    def _light(self, i: int):
        self.hot = i
        if i < 0:
            self.unsetCursor()
        else:
            self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setToolTip(tr("Bấm để tắt chú thích này") if i >= 0 else "")
        self.update()

    def mouseMoveEvent(self, e):
        i = self._at(e.position())
        if i != self.hot:
            self._light(i)

    def leaveEvent(self, e):
        self._light(-1)

    def mousePressEvent(self, e):
        i = self._at(e.position())
        if e.button() == QtCore.Qt.LeftButton and i >= 0:
            self.picked.emit(i)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.hot in self.boxes:
            pt = QtGui.QPainter(self)
            pt.setPen(QtGui.QPen(QtGui.QColor("#d93025"), 1))
            pt.setBrush(QtGui.QColor(217, 48, 37, 45))
            pt.drawRect(self.boxes[self.hot])
            pt.end()


class PdfViewDialog(QtWidgets.QDialog):
    """exec() = Accepted thì `view` là góc đã chọn (None = tự chọn góc cho hình to nhất). Chú thích bị tắt ghi vào
    `drawing.muted` (chỉ cho lần xuất này)."""

    def __init__(self, parent, drawing: AsmDrawing, view, current=None, save=None):
        """current: góc đang xem trên khung 3D (None = không có). save(view): nhớ góc cho các lần xuất sau."""
        super().__init__(parent)
        self.drawing, self.view = drawing, view
        self.setWindowTitle(tr("Góc xoay bộ jig trên PDF"))
        lay = QtWidgets.QHBoxLayout(self)
        self.page = _Paper()
        self.page.picked.connect(lambda i: self.set_muted(self.drawing.muted | {i}))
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
        self._add_label_list(side)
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
        self._plan = None                                # (bố cục, ảnh hình) đang xem: tắt / bật chú thích không phải dựng lại
        self._show_angles()
        self._wait.start()

    def _add_label_list(self, side: QtWidgets.QVBoxLayout):
        """Danh sách chú thích có ô tích, nút Hoàn tác / Hiện tất cả."""
        side.addSpacing(8)
        side.addWidget(QtWidgets.QLabel(tr("Chú thích trên hình:")))
        hint = QtWidgets.QLabel(tr("Bấm vào chữ trên hình hoặc bỏ tích để tắt. Chỉ áp dụng cho lần xuất này."))
        hint.setWordWrap(True)
        theme.set_prop(hint, role="muted")
        side.addWidget(hint)
        self.labels = QtWidgets.QListWidget()
        self.labels.setTextElideMode(QtCore.Qt.ElideMiddle)
        self.labels.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        for i, name in enumerate(self.drawing.label_names()):
            it = QtWidgets.QListWidgetItem(name, self.labels)
            it.setToolTip(name)
            it.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable | QtCore.Qt.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.Unchecked if i in self.drawing.muted else QtCore.Qt.Checked)
        self.labels.itemChanged.connect(self._ticked)
        side.addWidget(self.labels, 1)
        row = QtWidgets.QHBoxLayout()
        self.btn_undo, self.btn_all = QtWidgets.QPushButton(tr("Hoàn tác")), QtWidgets.QPushButton(tr("Hiện tất cả"))
        self.btn_undo.setShortcut(QtGui.QKeySequence.Undo)
        self.btn_undo.setToolTip(tr("Trả lại lần tắt / bật chú thích vừa rồi (Ctrl+Z)"))
        self.btn_undo.clicked.connect(self.undo)
        self.btn_all.clicked.connect(lambda: self.set_muted(frozenset()))
        for b in (self.btn_undo, self.btn_all):
            b.setAutoDefault(False)
            row.addWidget(b)
        side.addLayout(row)
        self._history: list[frozenset[int]] = []
        self._show_muted()

    def _ticked(self, it: QtWidgets.QListWidgetItem):
        i = self.labels.row(it)
        self.set_muted(self.drawing.muted - {i} if it.checkState() == QtCore.Qt.Checked else self.drawing.muted | {i})

    def set_muted(self, muted):
        """Tắt đúng các chú thích này, nhớ trạng thái trước để hoàn tác."""
        muted = frozenset(muted)
        if muted != self.drawing.muted:
            self._history.append(self.drawing.muted)
            self._apply_muted(muted)
            self.labels.setFocus()                       # con trỏ đang ở ô số góc xoay thì ô đó nuốt mất Ctrl+Z

    def undo(self):
        if self._history:
            self._apply_muted(self._history.pop())

    def _apply_muted(self, muted: frozenset[int]):
        changed = muted ^ self.drawing.muted
        self.drawing.muted = muted
        self._show_muted()
        self.labels.scrollToItem(self.labels.item(min(changed)))
        if self._plan is not None:
            self._draw_page()

    def _show_muted(self):
        muted = self.drawing.muted
        self.labels.blockSignals(True)
        for i in range(self.labels.count()):
            self.labels.item(i).setCheckState(QtCore.Qt.Unchecked if i in muted else QtCore.Qt.Checked)
        self.labels.blockSignals(False)
        self.labels.viewport().update()
        self.btn_undo.setEnabled(bool(self._history))
        self.btn_all.setEnabled(bool(muted))
        self.btn_all.setText(tr("Hiện tất cả ({n} đang ẩn)", n=len(muted)) if muted else tr("Hiện tất cả"))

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
            self._plan = None
            d = self.drawing.plan(self.view)
            self._plan = d, self.drawing.image(d, PREVIEW_DPI)
            self._draw_page()
            self.error.clear()
        except Exception as e:
            traceback.print_exc()
            self.page.show_boxes({})
            self.error.setText(tr("Lỗi xuất PDF:\n{e}", e=why(e)))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

    def _draw_page(self):
        d, picture = self._plan
        dpr = self.devicePixelRatioF()
        img = QtGui.QImage(round(self.page.width() * dpr), round(self.page.height() * dpr), QtGui.QImage.Format_RGB32)
        img.fill(QtCore.Qt.white)
        pt = QtGui.QPainter(img)
        pt.setRenderHints(QtGui.QPainter.Antialiasing | QtGui.QPainter.SmoothPixmapTransform)
        pt.scale(img.width() / self.paper[0], img.height() / self.paper[1])
        self.drawing.paint(pt, d, picture)
        pt.end()
        img.setDevicePixelRatio(dpr)
        self.page.setPixmap(QtGui.QPixmap.fromImage(img))
        to_screen = QtGui.QTransform.fromScale(self.page.width() / self.paper[0], self.page.height() / self.paper[1])
        self.page.show_boxes({i: to_screen.mapRect(r) for i, r in enumerate(self.drawing.label_boxes(d)) if i not in self.drawing.muted})
