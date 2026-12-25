"""Hộp thoại chồng bộ lắp ghép này lên bộ kia (quy tắc ở core/asm_stack.py)."""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..core.asm_stack import StackSpec
from ..i18n import tr
from . import theme


class StackDialog(QtWidgets.QDialog):
    """Kết quả: `spec` (dựng / dựng lại) hoặc `removed` (tên bộ chồng cần xoá)."""

    def __init__(self, parent, sets: list[str], stacks: list[StackSpec], current: str = ""):
        """sets: tên các bộ vẽ trong DXF đang mở; stacks: các bộ chồng đã có; current: tên bộ đang xem."""
        super().__init__(parent)
        self.spec: StackSpec | None = None
        self.removed = ""
        self.stacks = {s.name: s for s in stacks}
        self.members = {n: {n} for n in sets}
        for s in stacks:                                  # bộ chồng dựa trên bộ chồng luôn đứng sau
            self.members[s.name] = self.members.get(s.lower, {s.lower}) | {s.upper}
        self.setWindowTitle(tr("Chồng bộ lắp ghép"))
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        self.upper, self.lower = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        self.upper.addItems(sets)
        self.lower.addItems([*sets, *self.stacks])
        self.upper.setMinimumWidth(260)
        form.addRow(tr("Bộ nằm trên:"), self.upper)
        form.addRow(tr("Bộ nằm dưới:"), self.lower)
        self.b_swap = QtWidgets.QPushButton(tr("⇅ Đổi trên / dưới"))
        self.b_swap.clicked.connect(self._swap)
        form.addRow("", self.b_swap)
        self.align = QtWidgets.QComboBox()
        self.align.addItem(tr("Tâm 2 tấm BASE trùng nhau"), "center")
        self.align.addItem(tr("Góc trái-dưới 2 tấm BASE trùng nhau"), "corner")
        form.addRow(tr("Căn mặt bằng:"), self.align)
        self.rot = QtWidgets.QComboBox()
        for a in (0, 90, 180, 270):
            self.rot.addItem(f"{a}°", a)
        form.addRow(tr("Xoay bộ trên:"), self.rot)
        self.dx, self.dy, self.dz = (QtWidgets.QDoubleSpinBox() for _ in range(3))
        for box, text in ((self.dx, "Dời thêm X:"), (self.dy, "Dời thêm Y:"), (self.dz, "Nâng thêm Z:")):
            box.setRange(-10000, 10000)
            box.setDecimals(3)
            box.setSuffix(" mm")
            form.addRow(tr(text), box)
        tip = QtWidgets.QLabel(tr("Chiều cao tự tính: bộ trên thả thẳng xuống tới khi chạm bộ dưới. "
                                  "Nâng thêm Z: số dương để hở, số âm để lún xuống. Bản vẽ DXF không bị sửa."))
        tip.setWordWrap(True)
        theme.set_prop(tip, role="muted")
        lay.addWidget(tip)
        row = QtWidgets.QHBoxLayout()
        self.b_ok = QtWidgets.QPushButton(tr("Dựng bộ chồng"))
        self.b_del = QtWidgets.QPushButton(tr("Xoá bộ chồng này"))
        b_no = QtWidgets.QPushButton(tr("Huỷ"))
        for b in (self.b_ok, self.b_del, b_no):
            row.addWidget(b)
        lay.addLayout(row)
        self.b_ok.setDefault(True)
        theme.set_prop(self.b_ok, primary=True)
        self.b_ok.clicked.connect(self._accept)
        self.b_del.clicked.connect(self._remove)
        b_no.clicked.connect(self.reject)

        if current in self.stacks:                        # đang xem bộ chồng: mở ra để sửa chính nó
            self._pick(self.stacks[current].lower, self.stacks[current].upper)
        else:
            low = current if current in sets else sets[0]
            self._pick(low, next(n for n in sets if n != low))
        self.upper.currentIndexChanged.connect(self._pair_changed)
        self.lower.currentIndexChanged.connect(self._pair_changed)
        self._pair_changed()

    def _name(self) -> str:
        return StackSpec(self.lower.currentText(), self.upper.currentText()).name

    def _pick(self, lower: str, upper: str):
        self.lower.setCurrentIndex(self.lower.findText(lower, QtCore.Qt.MatchExactly | QtCore.Qt.MatchCaseSensitive))
        self.upper.setCurrentIndex(self.upper.findText(upper, QtCore.Qt.MatchExactly | QtCore.Qt.MatchCaseSensitive))

    def _swap(self):
        self._pick(self.upper.currentText(), self.lower.currentText())

    def _pair_changed(self, _=0):
        """Cặp đã chồng rồi thì điền lại số cũ để sửa; bộ trên đã nằm trong bộ dưới thì không cho dựng."""
        old = self.stacks.get(self._name())
        s = old or StackSpec("", "")
        self.align.setCurrentIndex(self.align.findData(s.align))
        self.rot.setCurrentIndex(self.rot.findData(s.rot))
        for box, v in ((self.dx, s.dx), (self.dy, s.dy), (self.dz, s.dz)):
            box.setValue(v)
        self.b_del.setVisible(old is not None)
        self.b_swap.setEnabled(self.lower.currentText() not in self.stacks)
        ok = self.upper.currentText() not in self.members[self.lower.currentText()]
        self.b_ok.setEnabled(ok)
        self.b_ok.setToolTip("" if ok else tr("Bộ nằm trên đã có trong bộ nằm dưới, hãy chọn bộ khác."))

    def _accept(self):
        self.spec = StackSpec(self.lower.currentText(), self.upper.currentText(), self.align.currentData(),
                              self.rot.currentData(), self.dx.value(), self.dy.value(), self.dz.value())
        self.accept()

    def _remove(self):
        self.removed = self._name()
        self.accept()
