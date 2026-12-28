"""Hộp xem trước nguyên trang bản vẽ PDF: chọn góc xoay của bộ jig, tắt tạm từng chú thích hoặc bảng BOM, ghi thêm chữ."""
from __future__ import annotations

import traceback
from dataclasses import replace

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.assembly import PdfNote
from ..core.safe_file import why
from ..i18n import tr
from . import theme
from .asm_pdf import AsmDrawing
from .widgets import run_dialog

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
    """Trang xem trước: rê chuột vào chữ chú thích thì sáng lên, bấm thì báo `picked`. Chữ ghi thêm: bấm để chọn, kéo để
    dời, bấm đúp để sửa."""
    picked = QtCore.Signal(int)
    note_chosen = QtCore.Signal(int)                   # -1 = bỏ chọn
    note_dragged = QtCore.Signal(QtCore.QPointF)       # đã kéo đi chừng này (điểm màn hình) kể từ lúc bấm
    note_dropped = QtCore.Signal()
    note_opened = QtCore.Signal(int)

    def __init__(self):
        super().__init__()
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setMouseTracking(True)
        self.boxes: dict[int, QtCore.QRectF] = {}      # chú thích đang hiện -> khung chữ (điểm màn hình)
        self.hot = -1
        self.notes: list[QtCore.QRectF] = []
        self.chosen = -1
        self._from: QtCore.QPointF | None = None       # đang giữ chuột trên chữ ghi thêm, bấm xuống ở đây
        self._moving = False

    def _note_at(self, pos: QtCore.QPointF) -> int:
        return next((i for i in reversed(range(len(self.notes))) if self.notes[i].adjusted(-3, -3, 3, 3).contains(pos)), -1)

    def show_boxes(self, boxes: dict[int, QtCore.QRectF]):
        self.boxes = boxes
        self._light(self._at(QtCore.QPointF(self.mapFromGlobal(QtGui.QCursor.pos()))))

    def _at(self, pos: QtCore.QPointF) -> int:
        return next((i for i, r in self.boxes.items() if r.contains(pos)), -1)

    def _light(self, i: int, on_note: bool = False):
        self.hot = i
        if on_note:
            self.setCursor(QtCore.Qt.SizeAllCursor)
        elif i < 0:
            self.unsetCursor()
        else:
            self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setToolTip(tr("Bấm để tắt chú thích này") if i >= 0 else "")
        self.update()

    def mouseMoveEvent(self, e):
        if self._from is not None:
            gone = e.position() - self._from
            self._moving = self._moving or gone.manhattanLength() >= 4         # run tay lúc bấm chọn thì chưa tính là kéo
            if self._moving:
                self.note_dragged.emit(gone)
            return
        on_note = self._note_at(e.position()) >= 0
        i = -1 if on_note else self._at(e.position())
        if i != self.hot or on_note != (self.cursor().shape() == QtCore.Qt.SizeAllCursor):
            self._light(i, on_note)

    def leaveEvent(self, e):
        self._light(-1)

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.LeftButton:
            return
        note, i = self._note_at(e.position()), self._at(e.position())
        self.note_chosen.emit(note)
        if note >= 0:
            self._from, self._moving = e.position(), False
        elif i >= 0:
            self.picked.emit(i)

    def mouseReleaseEvent(self, e):
        if e.button() == QtCore.Qt.LeftButton and self._from is not None:
            self._from = None
            if self._moving:
                self.note_dropped.emit()

    def mouseDoubleClickEvent(self, e):
        note = self._note_at(e.position())
        if e.button() == QtCore.Qt.LeftButton and note >= 0:
            self.note_opened.emit(note)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.hot in self.boxes:
            pt = QtGui.QPainter(self)
            pt.setPen(QtGui.QPen(QtGui.QColor("#d93025"), 1))
            pt.setBrush(QtGui.QColor(217, 48, 37, 45))
            pt.drawRect(self.boxes[self.hot])
            pt.end()
        if 0 <= self.chosen < len(self.notes):
            pt = QtGui.QPainter(self)
            pt.setPen(QtGui.QPen(QtGui.QColor("#1a73e8"), 1, QtCore.Qt.DashLine))
            pt.drawRect(self.notes[self.chosen].adjusted(-3, -3, 3, 3))
            pt.end()


class NoteDialog(QtWidgets.QDialog):
    """Gõ / sửa 1 đoạn chữ ghi thêm. exec() = Accepted thì đọc `text`, `size_mm`."""

    def __init__(self, parent, text: str = "", size: float = 5.0):
        super().__init__(parent)
        self.setWindowTitle(tr("Chữ ghi thêm trên PDF"))
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(QtWidgets.QLabel(tr("Nội dung (Enter để xuống dòng):")))
        self.edit = QtWidgets.QPlainTextEdit(text)
        self.edit.setTabChangesFocus(True)
        lay.addWidget(self.edit)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(tr("Chiều cao chữ khi in (mm):")))
        self.box = QtWidgets.QDoubleSpinBox()
        self.box.setDecimals(1)
        self.box.setSingleStep(0.5)
        self.box.setRange(1.5, 30.0)
        self.box.setValue(size)
        row.addWidget(self.box)
        row.addStretch(1)
        lay.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        self.ok, cancel = QtWidgets.QPushButton(tr("Đồng ý")), QtWidgets.QPushButton(tr("Huỷ"))
        theme.set_prop(self.ok, primary="true")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(self.ok)
        row.addWidget(cancel)
        lay.addLayout(row)
        self.edit.textChanged.connect(self._check)
        self._check()
        self.resize(420, 240)
        self.edit.setFocus()

    def _check(self):
        self.ok.setEnabled(bool(self.text))

    @property
    def text(self) -> str:
        return self.edit.toPlainText().strip()

    @property
    def size_mm(self) -> float:
        return round(self.box.value(), 1)


class PdfViewDialog(QtWidgets.QDialog):
    """exec() = Accepted thì `view` là góc đã chọn (None = tự chọn góc cho hình to nhất). Chú thích bị tắt, bảng
    BOM bị tắt (`drawing.muted`, `drawing.table`) chỉ cho lần xuất này; chữ ghi thêm ở `drawing.notes`."""

    def __init__(self, parent, drawing: AsmDrawing, view, current=None, save=None):
        """current: góc đang xem trên khung 3D (None = không có). save(view): nhớ góc cho các lần xuất sau."""
        super().__init__(parent)
        self.drawing, self.view = drawing, view
        self.setWindowTitle(tr("Góc xoay bộ jig trên PDF"))
        lay = QtWidgets.QHBoxLayout(self)
        self.page = _Paper()
        self.page.picked.connect(lambda i: self.set_muted(self.drawing.muted | {i}))
        self.page.note_chosen.connect(self._choose_note)
        self.page.note_dragged.connect(self._drag_note)
        self.page.note_dropped.connect(self._drop_note)
        self.page.note_opened.connect(self.edit_note)
        self._fit_paper()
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
        self.table = QtWidgets.QCheckBox(tr("In bảng BOM"))
        self.table.setChecked(drawing.table)
        self.table.setVisible(drawing.has_table)
        self.table.setToolTip(tr("Tắt bảng thì trang quay ngang, hình to ra. Chỉ áp dụng cho lần xuất này."))
        self.table.toggled.connect(self.show_table)
        side.addWidget(self.table)
        self._history: list[tuple] = []                  # (chú thích tắt, chữ ghi thêm) trước mỗi lần sửa
        self._held: tuple | None = None                  # chữ ghi thêm lúc bắt đầu kéo
        self._add_note_buttons(side)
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

    def _fit_paper(self):
        """Cỡ trang xem trước theo khổ giấy (bật / tắt bảng BOM thì đổi dọc / ngang)."""
        self.paper = self.drawing.pages[0].size
        room = self.screen().availableGeometry()
        k = min(min(900, room.height() - 120) / self.paper[1], min(1180, room.width() - 420) / self.paper[0])
        self.page.setFixedSize(round(self.paper[0] * k), round(self.paper[1] * k))

    def show_table(self, on: bool):
        """Bật / tắt bảng BOM."""
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.drawing.show_table(on)
            self._plan = None
            self._show_angles()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.page.clear()
        self._fit_paper()
        self.redraw()
        self.adjustSize()
        room, box = self.screen().availableGeometry(), self.frameGeometry()      # trang ngang rộng hơn: đừng tràn ra ngoài màn hình
        self.move(max(room.left(), min(box.left(), room.right() - box.width())), max(room.top(), min(box.top(), room.bottom() - box.height())))

    # ---------------------------------------------------------------- chữ ghi thêm
    def _add_note_buttons(self, side: QtWidgets.QVBoxLayout):
        side.addSpacing(8)
        side.addWidget(QtWidgets.QLabel(tr("Chữ ghi thêm:")))
        hint = QtWidgets.QLabel(tr("Kéo chữ trên hình để dời chỗ, bấm đúp để sửa. Được nhớ theo bản vẽ khi xuất."))
        hint.setWordWrap(True)
        theme.set_prop(hint, role="muted")
        side.addWidget(hint)
        row = QtWidgets.QHBoxLayout()
        self.btn_add, self.btn_edit, self.btn_del = (QtWidgets.QPushButton(tr(t)) for t in ("Thêm chữ…", "Sửa chữ…", "Xoá chữ"))
        self.btn_add.clicked.connect(self.add_note)
        self.btn_edit.clicked.connect(lambda: self.edit_note(self.page.chosen))
        self.btn_del.clicked.connect(self.delete_note)
        self.btn_del.setShortcut(QtGui.QKeySequence.Delete)
        for b in (self.btn_add, self.btn_edit, self.btn_del):
            b.setAutoDefault(False)
            row.addWidget(b)
        side.addLayout(row)
        self._choose_note(-1)

    def _choose_note(self, i: int):
        self.page.chosen = i
        self.btn_edit.setEnabled(i >= 0)
        self.btn_del.setEnabled(i >= 0)
        if i >= 0:
            self.btn_edit.setFocus()                     # rời ô số góc xoay, không thì ô đó nuốt mất Delete / Ctrl+Z
        self.page.update()

    def _ask_note(self, text: str = "", size: float = 5.0) -> tuple[str, float] | None:
        dlg = NoteDialog(self, text, size)
        return (dlg.text, dlg.size_mm) if run_dialog(dlg) == QtWidgets.QDialog.Accepted else None

    def add_note(self):
        notes = self.drawing.notes
        got = self._ask_note(size=notes[-1].size if notes else 5.0)
        if got:
            n = len(notes) % 8                           # các chữ thêm liên tiếp không nằm chồng lên nhau
            self._change(notes=(*notes, self._inside(PdfNote(got[0], 0.35, 0.3 + 0.05 * n, got[1]))))
            self._choose_note(len(notes))

    def edit_note(self, i: int):
        note = self.drawing.notes[i]
        got = self._ask_note(note.text, note.size)
        if got:
            self._change(notes=self._with(i, self._inside(replace(note, text=got[0], size=got[1]))))

    def delete_note(self):
        i = self.page.chosen
        if i >= 0:
            self._change(notes=tuple(n for k, n in enumerate(self.drawing.notes) if k != i))

    def _with(self, i: int, note: PdfNote) -> tuple[PdfNote, ...]:
        return tuple(note if k == i else n for k, n in enumerate(self.drawing.notes))

    def _inside(self, note: PdfNote, by: QtCore.QPointF = QtCore.QPointF()) -> PdfNote:
        """Dời chữ đi `by` (đơn vị giấy), không ra khỏi khung bản vẽ."""
        for step in (by, QtCore.QPointF()):
            at = self.drawing.note_box(note).topLeft() + step
            note = replace(note, x=at.x() / self.paper[0], y=at.y() / self.paper[1])
        return note

    def _drag_note(self, gone: QtCore.QPointF):
        i = self.page.chosen
        if self._held is None:
            self._held = self.drawing.notes
        k = self.paper[0] / self.page.width()
        self.drawing.notes = self._with(i, self._inside(self._held[i], gone * k))
        self._repaint()

    def _drop_note(self):
        was, now, self._held = self._held, self.drawing.notes, None
        if was is not None and was != now:
            self.drawing.notes = was
            self._change(notes=now)

    # ---------------------------------------------------------------- chú thích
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
        self.btn_undo.setToolTip(tr("Trả lại lần tắt chú thích hoặc sửa chữ ghi thêm vừa rồi (Ctrl+Z)"))
        self.btn_undo.clicked.connect(self.undo)
        self.btn_all.clicked.connect(lambda: self.set_muted(frozenset()))
        for b in (self.btn_undo, self.btn_all):
            b.setAutoDefault(False)
            row.addWidget(b)
        side.addLayout(row)
        self._show_muted()

    def _ticked(self, it: QtWidgets.QListWidgetItem):
        i = self.labels.row(it)
        self.set_muted(self.drawing.muted - {i} if it.checkState() == QtCore.Qt.Checked else self.drawing.muted | {i})

    def set_muted(self, muted):
        """Tắt đúng các chú thích này."""
        self._change(muted=frozenset(muted))
        self.labels.setFocus()                           # con trỏ đang ở ô số góc xoay thì ô đó nuốt mất Ctrl+Z

    def _change(self, muted: frozenset[int] | None = None, notes: tuple | None = None):
        """Đổi chú thích tắt / chữ ghi thêm (None = giữ nguyên), nhớ trạng thái trước để hoàn tác."""
        was = self.drawing.muted, self.drawing.notes
        now = was[0] if muted is None else muted, was[1] if notes is None else notes
        if now != was:
            self._history.append(was)
            self._apply(*now)

    def undo(self):
        if self._history:
            self._apply(*self._history.pop())

    def _apply(self, muted: frozenset[int], notes: tuple):
        changed = muted ^ self.drawing.muted
        if len(notes) != len(self.drawing.notes):
            self._choose_note(-1)
        self.drawing.muted, self.drawing.notes = muted, notes
        self._show_muted()
        if changed:
            self.labels.scrollToItem(self.labels.item(min(changed)))
        self._repaint()

    def _repaint(self):
        """Vẽ lại chữ trên trang, không dựng lại hình."""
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
        self.page.notes = [to_screen.mapRect(self.drawing.note_box(n)) for n in self.drawing.notes]
        self.page.show_boxes({i: to_screen.mapRect(r) for i, r in enumerate(self.drawing.label_boxes(d)) if i not in self.drawing.muted})
