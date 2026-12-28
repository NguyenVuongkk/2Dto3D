"""Bảng thuộc tính bên trái của cửa sổ Thiết kế 3D (như PropertyManager của SolidWorks): khung chung `Panel`, nhóm gập được `Section`,
ô số nhận phép tính `NumberBox`, hộp chọn `PickBox`. Bảng của từng bước ở `design3d_feature_panel.py`, bảng sketch ở
`design3d_sketch_panel.py`."""
from __future__ import annotations

import ast
import math
import operator

from PySide6 import QtCore, QtGui, QtWidgets

from ..i18n import tr
from . import theme
from .icons import load_icon

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.USub: operator.neg,
        ast.UAdd: operator.pos}


def fmt(v: float) -> str:
    return f"{round(v, 4) + 0.0:.10g}"


def number(text: str) -> float | None:
    """Số hoặc phép tính người dùng gõ: "12,5", "100/2+5", "8 mm". Không hiểu thì None."""
    def value(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](value(n.left), value(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](value(n.operand))
        raise ValueError(text)
    s = text.strip().lower().removesuffix("mm").removesuffix("°").strip().replace(",", ".").replace("×", "*").replace(":", "/")
    if len(s) > 200:
        return None
    try:
        v = value(ast.parse(s, mode="eval").body)
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, RecursionError, MemoryError):
        return None
    return v if math.isfinite(v) else None


class NumberBox(QtWidgets.QDoubleSpinBox):
    """Ô số lớn: gõ được phép tính, dấu phẩy hay chấm đều hiểu. Con lăn chỉ đổi số khi ô đang được gõ."""

    def __init__(self, value: float, unit: str = " mm", most: float = 100000.0, least: float = 0.0):
        super().__init__()
        self.setLocale(QtCore.QLocale.c())
        self.setGroupSeparatorShown(False)
        self.setDecimals(4)
        self.setRange(least, most)
        self.setSuffix(unit)
        self.setValue(value)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setMinimumHeight(32)
        self.setMinimumWidth(84)

    def textFromValue(self, v: float) -> str:
        return fmt(v)

    def valueFromText(self, text: str) -> float:
        v = number(text)
        return self.value() if v is None else v

    def validate(self, text: str, pos: int):
        v = number(text)
        good = v is not None and self.minimum() <= v <= self.maximum()
        return (QtGui.QValidator.Acceptable if good else QtGui.QValidator.Intermediate), text, pos

    def fixup(self, text: str) -> str:
        return self.textFromValue(self.value()) + self.suffix()

    def wheelEvent(self, ev):
        if self.hasFocus():
            super().wheelEvent(ev)
        else:
            ev.ignore()


class CountBox(QtWidgets.QSpinBox):
    def __init__(self, value: int, least: int = 1, most: int = 1000):
        super().__init__()
        self.setRange(least, most)
        self.setValue(value)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setMinimumHeight(32)

    def wheelEvent(self, ev):
        if self.hasFocus():
            super().wheelEvent(ev)
        else:
            ev.ignore()


class Section(QtWidgets.QFrame):
    """Nhóm gập được. check=True: có ô đánh dấu trên tiêu đề (vd Hướng 2), bỏ dấu thì gập lại và coi như không dùng."""
    toggled = QtCore.Signal(bool)

    def __init__(self, title: str, check: bool = False, on: bool = True):
        super().__init__()
        self.setObjectName("designSection")
        self.setStyleSheet(
            f"#designSection {{ background: {theme.SURFACE_ALT}; border: 1px solid {theme.BORDER}; border-radius: 6px; }}"
            f"#designSection > QToolButton {{ background: {theme.SURFACE}; border: none; border-radius: 5px; color: {theme.TEXT};"
            f" font-weight: 600; padding: 5px 6px; text-align: left; }}"
            f"#designSection > QToolButton:hover {{ background: {theme.SURFACE_HOVER}; }}")
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.check = check
        self.head = QtWidgets.QToolButton()
        self.head.setText(title)
        self.head.setCheckable(True)
        self.head.setChecked(on)
        self.head.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.head.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.head.setFocusPolicy(QtCore.Qt.NoFocus)
        v.addWidget(self.head)
        self.body = QtWidgets.QWidget()
        self.form = QtWidgets.QFormLayout(self.body)
        self.form.setContentsMargins(9, 8, 9, 9)
        self.form.setVerticalSpacing(7)
        self.form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        v.addWidget(self.body)
        self.head.toggled.connect(self._fold)
        self._fold(on, False)

    def _fold(self, on: bool, tell: bool = True):
        self.body.setVisible(on)
        self.head.setIcon(load_icon(("d3_tick_on" if on else "d3_tick_off") if self.check else "d3_unfold" if on else "d3_fold", size=16))
        if tell:
            self.toggled.emit(on)

    def isChecked(self) -> bool:
        return self.head.isChecked()

    def setChecked(self, on: bool):
        self.head.setChecked(on)


class PickBox(QtWidgets.QFrame):
    """Hộp chọn: liệt kê thứ đã bấm trên hình, mỗi dòng 1 nút ✕. Hộp đang sáng là hộp nhận cú bấm tiếp theo.
    takes = những thứ nhận được: 'edge' cạnh, 'flat' mặt phẳng của khối, 'round' mặt trụ, 'plane' mặt gốc / tham chiếu, 'point' điểm,
    'step' bước dựng khối."""
    removed = QtCore.Signal(int)
    activated = QtCore.Signal(str)

    def __init__(self, name: str, takes, empty: str, icon: str):
        super().__init__()
        self.name, self.takes, self.empty = name, frozenset(takes), empty
        self.setObjectName("designPick")
        self.setCursor(QtCore.Qt.PointingHandCursor)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(6, 4, 4, 4)
        pic = QtWidgets.QLabel()
        pic.setPixmap(load_icon(icon, size=18).pixmap(18, 18))
        row.addWidget(pic, 0, QtCore.Qt.AlignTop)
        inner = QtWidgets.QWidget()
        self.rows = QtWidgets.QVBoxLayout(inner)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(1)
        self.area = QtWidgets.QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.area.setWidget(inner)
        self.area.viewport().installEventFilter(self)
        row.addWidget(self.area, 1)
        self.texts: list = []
        self.set_active(False)
        self.show_items([])

    def set_active(self, on: bool):
        self.on = on
        self.setStyleSheet(
            f"#designPick {{ background: {theme.ACCENT_SOFT if on else theme.INPUT_BG}; border: 1px solid "
            f"{theme.ACCENT if on else theme.BORDER}; border-radius: 5px; }}"
            f"#designPick QScrollArea, #designPick QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}"
            f"#designPick QToolButton {{ border: none; background: transparent; min-height: 18px; min-width: 18px; padding: 0; }}"
            f"#designPick QToolButton:hover {{ background: {theme.SURFACE_HOVER}; }}")

    def show_items(self, texts):
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        self.texts = list(texts)
        for k, text in enumerate(self.texts):
            line = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(line)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(QtWidgets.QLabel(text), 1)
            x = QtWidgets.QToolButton()
            x.setIcon(load_icon("d3_cancel", theme.TEXT_MUTED, 14))
            x.setIconSize(QtCore.QSize(14, 14))
            x.setToolTip(tr("Bỏ khỏi danh sách"))
            x.setFocusPolicy(QtCore.Qt.NoFocus)
            x.clicked.connect(lambda *_, k=k: self.removed.emit(k))
            h.addWidget(x)
            self.rows.addWidget(line)
        if not self.texts:
            hint = QtWidgets.QLabel(self.empty)
            hint.setWordWrap(True)
            theme.set_prop(hint, role="muted")
            self.rows.addWidget(hint)
        self.area.setFixedHeight(max(22, min(len(self.texts), 6) * 23) if self.texts else 38 if len(self.empty) > 26 else 22)

    def mousePressEvent(self, ev):
        self.activated.emit(self.name)

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.MouseButtonPress:
            self.activated.emit(self.name)
        return False


class Panel(QtWidgets.QWidget):
    """Khung chung: tên + nút ✓ ✗ ở trên, nội dung ở dưới, dòng báo lỗi."""
    accepted = QtCore.Signal()
    rejected = QtCore.Signal()

    def __init__(self, title: str, icon: str):
        super().__init__()
        self.box = QtWidgets.QVBoxLayout(self)
        head = QtWidgets.QHBoxLayout()
        pic = QtWidgets.QLabel()
        pic.setPixmap(load_icon(icon, size=20).pixmap(20, 20))
        name = QtWidgets.QLabel(title)
        theme.set_prop(name, role="title")
        name.setWordWrap(True)
        head.addWidget(pic)
        head.addWidget(name, 1)
        self.box.addLayout(head)
        row = QtWidgets.QHBoxLayout()
        self.ok = QtWidgets.QPushButton("✓  " + tr("Xong"))
        theme.set_prop(self.ok, primary="true")
        self.no = QtWidgets.QPushButton("✗  " + tr("Huỷ"))
        self.ok.clicked.connect(self.accepted)
        self.no.clicked.connect(self.rejected)
        row.addWidget(self.ok, 1)
        row.addWidget(self.no, 1)
        self.box.addLayout(row)
        self.hint = QtWidgets.QLabel()
        self.hint.setWordWrap(True)
        self.box.addWidget(self.hint)

    def finish(self):
        self.error = QtWidgets.QLabel()
        self.error.setWordWrap(True)
        theme.set_prop(self.error, tone="error")
        self.box.addWidget(self.error)
        self.box.addStretch(1)

    def section(self, title: str, check: bool = False, on: bool = True) -> Section:
        s = Section(title, check, on)
        self.box.addWidget(s)
        return s

    def group(self, title: str) -> QtWidgets.QFormLayout:
        return self.section(title).form
