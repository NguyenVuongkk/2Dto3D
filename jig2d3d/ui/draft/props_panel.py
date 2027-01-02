"""Bảng thuộc tính của nét đang chọn: layer, màu, và số đo nếu chỉ chọn 1 nét.

Gõ số rồi Enter, hoặc bấm ra chỗ khác, là nhận. Gõ sai thì báo ở dòng lệnh và trả lại số cũ."""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ...core.draft.command import usable
from ...core.draft.props import MIXED, Prop, common_look, props_of, set_look, set_prop
from ...core.draft.shapes import BYLAYER, color_of, has_look
from ...core.draft.typed import NOT_NUMBER, number
from ...i18n import get_lang, tr
from .. import theme
from ..contrast import aci_rgb
from ..widgets import NoWheelCombo
from .color_pick import ColorMenu, swatch

Qt = QtCore.Qt
ENTERS = Qt.Key_Return, Qt.Key_Enter
STEP = "Sửa thuộc tính"
KINDS = {"LINE": "Đường thẳng", "CIRCLE": "Đường tròn", "ARC": "Cung tròn", "LWPOLYLINE": "Đa tuyến", "POLYLINE": "Đa tuyến",
         "ELLIPSE": "Ellipse", "TEXT": "Chữ 1 dòng", "MTEXT": "Chữ nhiều dòng", "DIMENSION": "Kích thước"}


def shown(v) -> str:
    """Tối đa 4 số lẻ, bỏ số 0 thừa."""
    return f"{round(v, 4) + 0.0:.4f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


class _Line(QtWidgets.QLineEdit):
    """Ô 1 dòng: số hoặc chữ."""
    commit, left = QtCore.Signal(), QtCore.Signal()         # rời ô hoặc Enter | Enter, Esc: trả bàn phím

    def value(self) -> str:
        return self.text()

    def put(self, s: str) -> None:
        self.setText(s)
        self.setCursorPosition(0)

    def dirty(self) -> bool:
        return self.isModified()

    def keyPressEvent(self, ev):
        _keys(self, ev, ev.key() in ENTERS) or super().keyPressEvent(ev)

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        if ev.reason() != Qt.PopupFocusReason:
            self.commit.emit()


class _Lines(QtWidgets.QPlainTextEdit):
    """Ô nhiều dòng: Enter xuống dòng, Ctrl+Enter nhận."""
    commit, left = QtCore.Signal(), QtCore.Signal()

    def __init__(self):
        super().__init__(tabChangesFocus=True)
        self.setStyleSheet(f"QPlainTextEdit {{ border: 1px solid {theme.BORDER}; border-radius: 6px; }}")
        self.setFixedHeight(self.fontMetrics().lineSpacing() * 4 + 14)

    def value(self) -> str:
        return self.toPlainText()

    def put(self, s: str) -> None:
        self.setPlainText(s)

    def dirty(self) -> bool:
        return self.document().isModified()

    def keyPressEvent(self, ev):
        _keys(self, ev, ev.key() in ENTERS and bool(ev.modifiers() & Qt.ControlModifier)) or super().keyPressEvent(ev)

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        if ev.reason() != Qt.PopupFocusReason:
            self.commit.emit()


def _keys(box, ev, enter: bool) -> bool:
    """Enter: nhận. Esc: trả lại giá trị cũ. Ctrl+Z, Ctrl+Y khi không gõ dở: hoàn tác bản vẽ."""
    if ev.modifiers() == Qt.ControlModifier and ev.key() in (Qt.Key_Z, Qt.Key_Y) and not box.dirty():
        return box.forward(ev)
    if enter:
        box.commit.emit()
    elif ev.key() == Qt.Key_Escape:
        box.put(box.old)
    else:
        return False
    box.left.emit()
    return True


class PropsPanel(QtWidgets.QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self._key = None                                    # nhóm nét và trạng thái bản vẽ mà bảng đang theo
        self._look_key = None                               # danh sách layer đang nằm trong ô chọn
        self._sheet = None                                  # bản vẽ của các ô đang hiện
        self._entity = None                                 # nét của các ô số đo đang hiện
        self._color = None
        self.fields: dict[str, QtWidgets.QWidget] = {}      # khoá của Prop -> ô
        self._shape: list = []                              # các ô đang có, để khỏi dựng lại
        self.title = QtWidgets.QLabel()
        theme.set_prop(self.title, tone="muted")
        self.layer = NoWheelCombo()
        self.layer.setFocusPolicy(Qt.NoFocus)
        self.layer.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.layer.activated.connect(lambda k: self.set_layer(self.layer.itemText(k)))
        self.color = QtWidgets.QPushButton()
        self.color.setFocusPolicy(Qt.NoFocus)
        self.color.clicked.connect(self._ask_color)

        self.form = QtWidgets.QFormLayout()
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setSpacing(6)
        self.form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        for name, box in (("Layer", self.layer), ("Màu", self.color)):
            label = QtWidgets.QLabel()
            window.tx.add(label.setText, name)
            self.form.addRow(label, box)
        inner = QtWidgets.QWidget()
        box = QtWidgets.QVBoxLayout(inner)
        box.setContentsMargins(8, 4, 4, 8)
        box.addWidget(self.title)
        box.addLayout(self.form)
        box.addStretch(1)
        scroll = QtWidgets.QScrollArea(widgetResizable=True, frameShape=QtWidgets.QFrame.NoFrame)
        scroll.setFocusPolicy(Qt.NoFocus)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    # ------------------------------------------------------------ hiện

    def refresh(self) -> None:
        s = self.window_.sheet
        d, es, busy = s.draft, s.canvas.selection, s.runner.running is not None
        key = s, d.rev, busy, get_lang(), [e.dxf.handle for e in es]
        if key == self._key:
            return
        self._key, self._sheet = key, s
        one = es[0] if len(es) == 1 else None
        self._entity = one
        if one is not None:
            kind = one.dxftype()
            self.title.setText(tr(KINDS[kind]) if kind in KINDS else kind)
        else:
            self.title.setText(tr("Đang chọn {n} nét", n=len(es)) if es else tr("Chưa chọn nét nào"))
        free = not busy and any(has_look(e) and d.editable(e) for e in es)
        self._show_look(d, es, free)
        self._show_props(props_of(one) if one is not None else [], free)

    def _show_look(self, d, es: list, free: bool) -> None:
        names = [r.name for r in self.window_.layers.rows]
        if names != self._look_key:
            self._look_key = names
            self.layer.clear()
            self.layer.addItems(names)
        name, color = common_look(d, es)
        self.layer.setPlaceholderText(tr("Nhiều layer") if name is MIXED else "")
        self.layer.setCurrentIndex(self.layer.findText(name, Qt.MatchExactly | Qt.MatchCaseSensitive) if isinstance(name, str) else -1)
        self.layer.setEnabled(free)
        self._color = color if isinstance(color, int) else None
        if color is None or color is MIXED:
            text, rgb = tr("Nhiều màu") if es else "", None
        elif isinstance(color, tuple):
            text, rgb = "RGB {}, {}, {}".format(*color), color
        elif color == BYLAYER:
            text, rgb = tr("Theo layer"), color_of(d, es[0]) if isinstance(name, str) else None
        else:
            text, rgb = (str(color) if color else tr("Theo block")), aci_rgb(color)
        self.color.setText(text)
        self.color.setIcon(swatch(rgb))
        self.color.setEnabled(free)

    def _show_props(self, props: list[Prop], free: bool) -> None:
        shape = [(p.key, p.text, p.kind) for p in props], get_lang()
        if shape != self._shape:
            self._shape = shape
            self.fields.clear()
            while self.form.rowCount() > 2:
                row = self.form.takeRow(2)
                for item in (row.labelItem, row.fieldItem):
                    item.widget().hide()
                    item.widget().deleteLater()             # có thể đang ở giữa tín hiệu của chính ô này
            for p in props:
                self.form.addRow(tr(p.text), self._field(p))
        for p in props:
            box = self.fields[p.key]
            box.old = shown(p.value)
            box.put(box.old)
            box.setEnabled(free or p.kind == "info")

    def _field(self, p: Prop) -> QtWidgets.QWidget:
        box = self.fields[p.key] = _Lines() if p.kind == "lines" else _Line()
        if p.kind == "info":
            box.setReadOnly(True)
            box.setFocusPolicy(Qt.ClickFocus)               # bôi đen chép được, Tab thì bỏ qua
            box.setStyleSheet("QLineEdit { background: transparent; border-color: transparent; }")
        elif p.kind == "lines":
            box.setToolTip(tr("Enter để xuống dòng, Ctrl+Enter để nhận"))
        box.forward = lambda ev: self.window_.canvas.handle_key(ev)
        box.commit.connect(lambda: self._take(p, box))
        box.left.connect(lambda: self.window_.canvas.setFocus())
        return box

    # ------------------------------------------------------------ sửa

    def commit(self) -> None:
        """Nhận số đang gõ dở: gọi trước khi lưu, chạy lệnh, chuyển bản vẽ."""
        for key, text, kind in self._shape[0] if self._shape else ():
            box = self.fields.get(key)
            if box is not None and box.dirty():
                box.commit.emit()

    def _take(self, p: Prop, box) -> None:
        if not box.dirty() or self.fields.get(p.key) is not box:
            return
        text, e = box.value(), self._entity
        box.put(box.old)                                    # hết "đang gõ dở"; nhận được thì `refresh` điền số mới
        if text == box.old:
            return
        value = text
        if p.kind == "number":
            value = number(text.strip())
            if value is None:
                self.window_.say(NOT_NUMBER)
                return
        self.window_.change(STEP, set_prop, e, p.key, value, sheet=self._sheet, focus=False)

    def _usable(self) -> list:
        return usable(self.window_.sheet.ctx, self.window_.canvas.selection, has_look)

    def set_layer(self, name: str) -> None:
        if self._set(layer=name) and any(r.name == name and (not r.on or r.frozen) for r in self.window_.layers.rows):
            self.window_.say(f"Layer '{name}' đang ẩn nên nét vừa chuyển không hiện ra.")

    def set_color(self, aci: int) -> None:
        self._set(color=aci)

    def _set(self, **look) -> bool:
        """Đổi layer hoặc màu cho các nét đang chọn -> có đổi không."""
        self.commit()
        done, now = False, common_look(self.window_.draft, self.window_.canvas.selection)
        if now[0 if "layer" in look else 1] not in look.values():
            es = self._usable()
            done = bool(es) and self.window_.change(STEP, set_look, es, **look)
        self._key = None                                    # ô chọn đã đổi chữ: không làm được thì trả lại như cũ
        self.refresh()
        return done

    def _ask_color(self) -> None:
        menu = ColorMenu(self, self._color, by_layer=True)
        menu.picked.connect(self.set_color)
        menu.popup(self.color.mapToGlobal(QtCore.QPoint(0, self.color.height())))
