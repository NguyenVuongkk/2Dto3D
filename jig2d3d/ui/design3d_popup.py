"""Ô và thanh nhỏ nổi ngay tại con trỏ của cửa sổ Thiết kế 3D: ô nhập số kiểu "Modify", thanh nổi theo thứ vừa bấm, thanh phím S.

Tất cả là widget con của khung 3D (không phải cửa sổ riêng), nên không loé, không cướp focus và không tràn ra ngoài."""
from __future__ import annotations

import math

from PySide6 import QtCore, QtWidgets

from ..i18n import tr
from . import theme
from .design3d_panels import fmt, number
from .icons import load_icon


class Floating(QtWidgets.QFrame):
    """Khung nổi bo góc trên khung 3D; giữ lại sự kiện chuột để không lọt xuống hình bên dưới."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self.setObjectName("design3dFloat")
        self.setStyleSheet(
            f"#design3dFloat {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER_LIGHT}; border-radius: 7px; }}"
            f"#design3dFloat QToolButton {{ min-height: 28px; min-width: 28px; padding: 0 2px; }}")
        self.hide()

    def show_near(self, pos, gap=(16, 14)):
        """Hiện cạnh điểm `pos` (px trong khung 3D): dưới phải, hết chỗ thì sang phía kia; không bao giờ che chính điểm đó."""
        self.adjustSize()
        area, s = self.parentWidget().size(), self.sizeHint().expandedTo(self.minimumSize())
        x = pos.x() + gap[0]
        y = pos.y() + gap[1]
        if y + s.height() > area.height() - 4:
            y = pos.y() - gap[1] - s.height()
        x = max(4, min(x, area.width() - s.width() - 4))
        self.setGeometry(int(x), int(max(4, y)), s.width(), s.height())
        self.show()
        self.raise_()

    def mousePressEvent(self, ev):
        ev.accept()

    mouseReleaseEvent = mouseDoubleClickEvent = mouseMoveEvent = wheelEvent = mousePressEvent


class NumberPopup(Floating):
    """Ô sửa số tại con trỏ: Enter / ✓ nhận, Esc / ✗ bỏ, con lăn hoặc mũi tên lên / xuống tăng giảm (Shift × 10, Ctrl ÷ 10)."""

    def __init__(self, canvas, pos, value: float, unit: str, done, cancel=None, title: str = ""):
        super().__init__(canvas)
        self.done, self.cancel, self.open = done, cancel, True
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(8, 5, 5, 5)
        row.setSpacing(4)
        if title:
            name = QtWidgets.QLabel(title)
            theme.set_prop(name, role="muted")
            row.addWidget(name)
        self.edit = QtWidgets.QLineEdit(fmt(value))
        self.edit.setFixedWidth(104)
        self.edit.installEventFilter(self)
        row.addWidget(self.edit)
        if unit:
            row.addWidget(QtWidgets.QLabel(unit))
        for icon, tip, color, fn in (("d3_ok", "Nhận (Enter)", theme.SUCCESS, self.accept), ("d3_cancel", "Bỏ (Esc)", theme.ERROR, self.reject)):
            b = QtWidgets.QToolButton()
            b.setIcon(load_icon(icon, color, 20))
            b.setIconSize(QtCore.QSize(20, 20))
            b.setToolTip(tr(tip))
            b.setFocusPolicy(QtCore.Qt.NoFocus)
            b.clicked.connect(fn)
            row.addWidget(b)
        self.edit.textEdited.connect(lambda: self.edit.setStyleSheet(""))
        self.show_near(pos)
        self.edit.setFocus()
        self.edit.selectAll()

    def accept(self) -> bool:
        v = number(self.edit.text())
        if v is None:                                       # gõ sai: giữ ô lại để sửa
            self.edit.setStyleSheet(f"border-color: {theme.ERROR};")
            self.edit.setToolTip(tr("Không hiểu số này. Nhập số hoặc phép tính như 100/2+5."))
            self.edit.selectAll()
            return False
        self._close()
        self.done(v)
        return True

    def reject(self):
        self._close()
        if self.cancel:
            self.cancel()

    def _close(self):
        self.open = False
        self.hide()
        self.parentWidget().setFocus()
        self.deleteLater()

    def _step(self, n: float, mods):
        v = number(self.edit.text())
        if v is not None:
            k = 10 if mods & QtCore.Qt.ShiftModifier else 0.1 if mods & QtCore.Qt.ControlModifier else 1
            self.edit.setText(fmt(v + n * k))
            self.edit.selectAll()

    def eventFilter(self, obj, ev):
        t, E, Q = ev.type(), QtCore.QEvent.Type, QtCore.Qt
        if t == E.ShortcutOverride:                         # Ctrl+Z, Delete… là của ô chữ, không phải của cửa sổ
            ev.accept()
            return True
        if t == E.KeyPress:
            k = ev.key()
            if k in (Q.Key_Return, Q.Key_Enter, Q.Key_Tab):
                self.accept()
                return True
            if k == Q.Key_Escape:
                self.reject()
                return True
            if k in (Q.Key_Up, Q.Key_Down):
                self._step(1 if k == Q.Key_Up else -1, ev.modifiers())
                return True
        if t == E.Wheel:
            d = ev.angleDelta().y() or ev.angleDelta().x()
            if d:
                self._step(1 if d > 0 else -1, ev.modifiers())
            return True
        return False


FADE_NEAR, FADE_FAR = 60, 190                               # px từ con trỏ tới thanh nổi: bắt đầu mờ / biến mất


class ContextBar(Floating):
    """Thanh nổi cạnh con trỏ sau khi bấm 1 thứ. Hàng trên: nút có chữ (sửa sketch / bước nào); hàng dưới: nút icon."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self.box = QtWidgets.QVBoxLayout(self)
        self.box.setContentsMargins(4, 4, 4, 4)
        self.box.setSpacing(2)
        self.fx = QtWidgets.QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.fx)
        self.setMouseTracking(True)

    def open_at(self, pos, named, acts):
        """named: [(icon, chữ, chú thích, hàm)]; acts: QAction."""
        self._clear()
        for k in range(0, len(named), 2):
            row = self._row()
            for icon, text, tip, fn in named[k:k + 2]:
                b = QtWidgets.QToolButton()
                b.setIcon(load_icon(icon, size=20))
                b.setText(text)
                b.setToolTip(tip)
                b.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
                self._add(row, b, fn)
            row.addStretch(1)
        row = self._row()
        for a in acts:
            b = QtWidgets.QToolButton()
            b.setIcon(a.icon())
            b.setToolTip(f"{a.text()}\n{a.toolTip()}" if a.toolTip() != a.text() else a.text())
            b.setEnabled(a.isEnabled())
            self._add(row, b, a.trigger)
        row.addStretch(1)
        self.fx.setOpacity(1.0)
        self.show_near(pos)

    def _row(self):
        w = QtWidgets.QHBoxLayout()
        w.setSpacing(1)
        self.box.addLayout(w)
        return w

    def _add(self, row, b, fn):
        b.setIconSize(QtCore.QSize(20, 20))
        b.setFocusPolicy(QtCore.Qt.NoFocus)

        def go():
            self.hide()
            QtCore.QTimer.singleShot(0, self.window(), fn)  # lệnh có thể dựng lại thanh này: ra khỏi cú bấm đã
        b.clicked.connect(go)
        row.addWidget(b)

    def _clear(self):
        while self.box.count():
            row = self.box.takeAt(0).layout()
            while row.count():
                w = row.takeAt(0).widget()
                if w is not None:
                    w.hide()
                    w.deleteLater()
            row.deleteLater()

    def follow(self, pos):
        """Con trỏ động ở khung 3D: càng xa thanh càng mờ, xa hẳn thì ẩn."""
        if self.isHidden():
            return
        r = self.geometry()
        d = math.hypot(max(r.left() - pos.x(), 0, pos.x() - r.right()), max(r.top() - pos.y(), 0, pos.y() - r.bottom()))
        if d >= FADE_FAR:
            self.hide()
            return
        k = round(1 - max(0.0, d - FADE_NEAR) / (FADE_FAR - FADE_NEAR), 2)
        if abs(k - self.fx.opacity()) > 0.02:
            self.fx.setOpacity(k)

    def enterEvent(self, ev):
        self.fx.setOpacity(1.0)
        super().enterEvent(ev)


class KeyBar(Floating):
    """Bảng nút tại con trỏ: phím S (lệnh hay dùng) và phím cách (hướng nhìn). Bấm 1 nút là chạy rồi tự ẩn."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self.grid = QtWidgets.QGridLayout(self)
        self.grid.setContentsMargins(5, 5, 5, 5)
        self.grid.setSpacing(2)
        self.kind = ""

    def open_at(self, pos, kind: str, acts, columns: int, words: bool):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        self.kind = kind
        for k, a in enumerate(acts):
            b = QtWidgets.QToolButton()
            b.setIcon(a.icon())
            b.setText(a.text())
            b.setToolTip(f"{a.text()}\n{a.toolTip()}" if a.toolTip() != a.text() else a.text())
            b.setIconSize(QtCore.QSize(24, 24))
            b.setToolButtonStyle(QtCore.Qt.ToolButtonTextUnderIcon if words else QtCore.Qt.ToolButtonIconOnly)
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
            b.setEnabled(a.isEnabled())
            b.setCheckable(a.isCheckable())
            b.setChecked(a.isChecked())
            b.setFocusPolicy(QtCore.Qt.NoFocus)
            b.clicked.connect(lambda *_, a=a: self._go(a))
            self.grid.addWidget(b, k // columns, k % columns)
        self.show_near(pos, (6, 6))

    def _go(self, act):
        self.hide()
        QtCore.QTimer.singleShot(0, self.window(), act.trigger)
