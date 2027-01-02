"""Dòng lệnh của Thiết kế 2D: lịch sử ở trên, lời hỏi và ô gõ ở dưới.

Chữ gõ lúc khung vẽ giữ bàn phím cũng được đưa vào ô gõ thật ở đây: Unikey sửa chữ đã gõ bằng phím lùi, phải có ô nhập thật thì
mới ra đúng chữ."""
from __future__ import annotations

from collections.abc import Callable

from PySide6 import QtCore, QtGui, QtWidgets

from ...core.draft.command import Ask
from ...i18n import tr
from .. import theme

Qt = QtCore.Qt
LINES = 4                       # số dòng lịch sử nhìn thấy
KEEP = 500                      # số dòng lịch sử giữ lại
RECALL = 50                     # số lần gõ nhớ để gọi lại bằng mũi tên
ENTERS = Qt.Key_Return, Qt.Key_Enter


def question(ask: Ask) -> str:
    """Lời hỏi kèm lựa chọn trong [ ] và giá trị mặc định trong < >."""
    words = f" [{'/'.join(ask.words)}]" if ask.words else ""
    value = ask.default
    default = "" if value is None else f" <{value:.10g}>" if isinstance(value, (int, float)) else f" <{value}>"
    return f"{tr(ask.text)}{words}{default}:"


class _Input(QtWidgets.QLineEdit):
    """Ô gõ: Enter và Space đều nhận, phím lệnh của khung vẽ thì chuyển đi."""

    def __init__(self, owner: CommandLine):
        super().__init__()
        self.owner = owner

    def keyPressEvent(self, ev: QtGui.QKeyEvent):
        if not self.owner.take_key(ev):
            super().keyPressEvent(ev)


class _History(QtWidgets.QPlainTextEdit):
    """Bấm vào để bôi đen chép chữ; gõ tiếp thì chữ vào ô gõ."""

    def __init__(self, owner: CommandLine):
        super().__init__(readOnly=True, maximumBlockCount=KEEP)
        self.owner = owner

    def keyPressEvent(self, ev: QtGui.QKeyEvent):
        text = ev.text()
        if text and text.isprintable() and not ev.modifiers() & Qt.ControlModifier:
            self.owner.begin(text)
        elif ev.key() == Qt.Key_Escape or ev.key() in ENTERS:
            self.owner.input.setFocus()
            self.owner.take_key(ev)
        else:
            super().keyPressEvent(ev)


class CommandLine(QtWidgets.QWidget):
    submitted = QtCore.Signal(str)                          # chữ vừa nhận, không rỗng

    def __init__(self, forward: Callable[[QtGui.QKeyEvent], bool], parent=None):
        """forward(phím) -> đã xử lý chưa: phím lệnh của khung vẽ, và Enter / Space khi chưa gõ gì."""
        super().__init__(parent)
        self._forward = forward
        self._ask: Ask | None = None
        self._typed: list[str] = []                         # các lần đã gõ, mới nhất ở cuối
        self._at = 0                                        # đang xem lần nào
        self.history = _History(self)
        self.history.setFocusPolicy(Qt.ClickFocus)
        self.history.setAcceptDrops(False)
        self.history.setMinimumHeight(round(self.history.fontMetrics().lineSpacing() * LINES) + 12)
        self.history.setStyleSheet(f"QPlainTextEdit {{ background: {theme.INPUT_BG}; color: {theme.TEXT_MUTED}; border: none; }}")
        self.label = QtWidgets.QLabel()
        self.input = _Input(self)
        self.input.setAcceptDrops(False)                    # thả file vào đây thì cửa sổ nhận
        self.label.setBuddy(self.input)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(8, 0, 8, 6)
        row.addWidget(self.label)
        row.addWidget(self.input, 1)
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        box.addWidget(self.history, 1)
        box.addLayout(row)
        self.prompt(None)

    def say(self, text: str) -> None:
        self.history.appendPlainText(text)
        bar = self.history.verticalScrollBar()
        bar.setValue(bar.maximum())

    def prompt(self, ask: Ask | None) -> None:
        self._ask = ask
        self.label.setText(question(ask) if ask else tr("Lệnh:"))

    def begin(self, text: str) -> None:
        """Nhận chữ gõ ở khung vẽ rồi giữ bàn phím."""
        self.input.setFocus(Qt.OtherFocusReason)
        self.input.end(False)
        self.input.insert(text)

    def take_key(self, ev: QtGui.QKeyEvent) -> bool:
        key, empty = ev.key(), not self.input.text()
        mods = ev.modifiers() & ~Qt.KeypadModifier
        ctrl = mods == Qt.ControlModifier
        if key in ENTERS or key == Qt.Key_Space and not mods and not (self._ask and self._ask.kind == "text"):
            if empty:
                return self._forward(ev)
            self._submit()
            return True
        if key == Qt.Key_Escape:
            self.input.clear()
        if key in (Qt.Key_Escape, Qt.Key_F3, Qt.Key_F8) or ctrl and key in (Qt.Key_Z, Qt.Key_Y) \
                or empty and (key == Qt.Key_Delete or ctrl and key in (Qt.Key_A, Qt.Key_C, Qt.Key_X, Qt.Key_V)):
            return self._forward(ev)
        if key in (Qt.Key_Up, Qt.Key_Down) and not mods:
            self._recall(-1 if key == Qt.Key_Up else 1)
            return True
        return False

    def _submit(self) -> None:
        text = self.input.text()
        self.input.clear()
        if not self._typed or self._typed[-1] != text:
            self._typed = [*self._typed[1 - RECALL:], text]
        self._at = len(self._typed)
        self.say(f"{self.label.text()} {text}")
        self.submitted.emit(text)

    def _recall(self, step: int) -> None:
        self._at = min(max(self._at + step, 0), len(self._typed))
        self.input.setText(self._typed[self._at] if self._at < len(self._typed) else "")
