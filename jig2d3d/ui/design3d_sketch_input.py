"""Ô gõ số cạnh con trỏ khi đang vẽ sketch, như Dynamic Input của AutoCAD: gõ số là hiện, Tab sang ô kế, Enter đặt điểm, Esc bỏ.
Ô để trống thì lấy theo con trỏ. Dấu phẩy nhảy sang ô kế; với Line thì đổi sang nhập ΔX, ΔY (dấu < quay về dài, góc)."""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..i18n import tr
from .design3d_panels import fmt, number
from .design3d_popup import Floating


class CursorInput(Floating):
    accepted = QtCore.Signal(list, bool)                    # (các số, None = để trống; là ΔX ΔY?)
    closed = QtCore.Signal()
    changed = QtCore.Signal()

    def __init__(self, canvas, pos, names, values, text: str, can_delta: bool = False):
        super().__init__(canvas)
        self.names, self.can_delta, self.delta = tuple(names), can_delta, False
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(8, 4, 8, 4)
        row.setSpacing(5)
        self.labels, self.edits = [], []
        for name in self.names:
            lb, e = QtWidgets.QLabel(tr(name)), QtWidgets.QLineEdit()
            e.setFixedWidth(74)
            e.installEventFilter(self)
            e.textEdited.connect(self.changed)
            row.addWidget(lb)
            row.addWidget(e)
            self.labels.append(lb)
            self.edits.append(e)
        self.live(values)
        self.show_near(pos)
        self.edits[0].setText(text)
        self.edits[0].setFocus()

    def live(self, values):
        """Số tại con trỏ, hiện mờ trong ô còn trống."""
        for e, v in zip(self.edits, values):
            e.setPlaceholderText("" if self.delta else fmt(round(v, 3)))

    def values(self) -> list:
        return [number(e.text()) if e.text().strip() else None for e in self.edits]

    def shut(self):
        self.hide()
        self.deleteLater()

    def _to_delta(self, on: bool):
        self.delta = on
        for lb, name in zip(self.labels, ("ΔX", "ΔY") if on else self.names):
            lb.setText(tr(name))
        for e in self.edits:
            e.setPlaceholderText("")
        self.adjustSize()

    def eventFilter(self, obj, ev):
        t, E, Q = ev.type(), QtCore.QEvent.Type, QtCore.Qt
        if t == E.ShortcutOverride:                         # Ctrl+Z, Delete… là của ô chữ
            ev.accept()
            return True
        if t != E.KeyPress:
            return False
        k = ev.key()
        if k in (Q.Key_Return, Q.Key_Enter):
            bad = next((e for e, v in zip(self.edits, self.values()) if v is None and e.text().strip()), None)
            if bad is not None:                             # gõ sai: giữ ô lại để sửa
                bad.setFocus()
                bad.selectAll()
            else:
                self.accepted.emit(self.values(), self.delta)
        elif k == Q.Key_Escape:
            self.closed.emit()
        elif k in (Q.Key_Tab, Q.Key_Backtab) or ev.text() in (",", "<"):
            if ev.text() == "," and self.can_delta:
                self._to_delta(True)
            elif ev.text() == "<" and self.delta:
                self._to_delta(False)
            e = self.edits[(self.edits.index(obj) + (-1 if k == Q.Key_Backtab else 1)) % len(self.edits)]
            e.setFocus()
            e.selectAll()
            self.changed.emit()
        else:
            return False
        return True
