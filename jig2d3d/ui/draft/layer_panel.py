"""Bảng layer: layer hiện hành, bật / tắt, màu, số nét. Bảng không giữ bàn phím, bấm xong gõ lệnh được ngay."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ...core.draft.document import Draft, DraftError
from ...core.draft.props import LayerCount, LayerRow
from ...core.rules import normalize
from ...i18n import get_lang, tr
from .. import theme
from ..icons import load_icon
from .color_pick import ColorMenu, swatch

Qt = QtCore.Qt
CURRENT, EYE, COLOR, NAME, COUNT = range(5)
HEADS = ("", "", "", "Tên layer", "Số nét")


class _Filter(QtWidgets.QLineEdit):
    left = QtCore.Signal()                                  # Enter hoặc Esc: trả bàn phím

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.clear()
        if ev.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter):
            self.left.emit()
        else:
            super().keyPressEvent(ev)


class LayerPanel(QtWidgets.QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.rows: list[LayerRow] = []
        self._counts: LayerCount | None = None
        self._key = None                                    # trạng thái bản vẽ mà bảng đang theo
        self.now = QtWidgets.QLabel()
        self.now.setMinimumWidth(10)                        # tên layer dài không được đẩy rộng bảng
        self.add_button = QtWidgets.QPushButton()
        self.add_button.setFocusPolicy(Qt.NoFocus)
        window.tx.add(self.add_button.setText, "Thêm")
        window.tx.add(self.add_button.setToolTip, "Thêm layer mới")
        self.add_button.clicked.connect(self.add)
        self.filter = _Filter(clearButtonEnabled=True)
        window.tx.add(self.filter.setPlaceholderText, "Gõ để lọc layer")
        self.filter.textChanged.connect(self._apply_filter)
        self.filter.left.connect(lambda: window.canvas.setFocus())

        t = self.table = QtWidgets.QTableWidget(0, len(HEADS))
        t.setFocusPolicy(Qt.NoFocus)
        t.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        t.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        t.setShowGrid(False)
        t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        t.verticalHeader().hide()
        t.verticalHeader().setDefaultSectionSize(26)
        head = t.horizontalHeader()
        head.setSectionsClickable(False)
        head.setMinimumSectionSize(24)
        for k in (CURRENT, EYE, COLOR):
            head.setSectionResizeMode(k, QtWidgets.QHeaderView.Fixed)
            t.setColumnWidth(k, 28)
        head.setSectionResizeMode(NAME, QtWidgets.QHeaderView.Stretch)
        head.setSectionResizeMode(COUNT, QtWidgets.QHeaderView.ResizeToContents)
        t.cellClicked.connect(self._clicked)
        t.cellDoubleClicked.connect(self._double)

        top = QtWidgets.QHBoxLayout()
        top.addWidget(self.now, 1)
        top.addWidget(self.add_button)
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(8, 8, 4, 4)
        box.setSpacing(6)
        box.addLayout(top)
        box.addWidget(self.filter)
        box.addWidget(t, 1)

    # ------------------------------------------------------------ hiện

    def refresh(self) -> None:
        d: Draft = self.window_.draft
        key = d, d.rev, d.layer, get_lang()
        if key == self._key:
            return
        if self._counts is None or self._counts.draft is not d:
            self._counts = LayerCount(d)
        old, was = self.rows, self._key
        self.rows = self._counts.rows()
        full = was is None or was[0] is not d or was[2:] != key[2:] or [r.name for r in old] != [r.name for r in self.rows]
        self._key = key
        if full:
            self.table.setHorizontalHeaderLabels([h and tr(h) for h in HEADS])
            self.table.horizontalHeaderItem(COUNT).setToolTip(tr("Nét vẽ thẳng trên bản vẽ, không kể nét nằm trong block"))
            self.table.setRowCount(len(self.rows))
            text = tr("Đang vẽ trên: {v}", v=d.layer)
            self.now.setText(text)
            self.now.setToolTip(text)
        for k, r in enumerate(self.rows):
            if full or r != old[k]:
                self._show(k, r, r.name == d.layer)
        if full:
            self._apply_filter()

    def _show(self, k: int, r: LayerRow, current: bool) -> None:
        hidden = not r.on or r.frozen
        eye = ("dr_freeze", "Đang đóng băng, bấm để hiện") if r.frozen else ("d3_eye", "Đang hiện, bấm để tắt") if r.on \
            else ("d3_hide", "Đang tắt, bấm để bật")
        name = tr("Layer đang khoá, nét trên đó không sửa được") if r.locked else tr("Bấm đúp để vẽ trên layer này")
        cells = {
            CURRENT: ("", load_icon("d3_ok", theme.SUCCESS) if current else None, tr("Layer hiện hành") if current else ""),
            EYE: ("", load_icon(eye[0], theme.TEXT_DISABLED if hidden else None), tr(eye[1])),
            COLOR: ("", swatch(r.rgb), tr("Bấm để đổi màu")),
            NAME: (r.name, load_icon("dr_lock", theme.WARNING) if r.locked else None, f"{r.name}\n{name}"),
            COUNT: (str(r.count), None, ""),
        }
        for col, (text, icon, tip) in cells.items():
            item = QtWidgets.QTableWidgetItem(text)
            if icon:
                item.setIcon(icon)
            item.setToolTip(tip)
            item.setForeground(QtGui.QColor(theme.TEXT_DISABLED if hidden else theme.TEXT))
            if col == COUNT:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if current:
                item.setBackground(QtGui.QColor(theme.ACCENT_SOFT))
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.table.setItem(k, col, item)

    def _apply_filter(self) -> None:
        want = normalize(self.filter.text())
        for k, r in enumerate(self.rows):
            self.table.setRowHidden(k, want not in normalize(r.name))

    # ------------------------------------------------------------ bấm

    def _clicked(self, k: int, col: int) -> None:
        if col == EYE:
            self.toggle(self.rows[k].name)
        elif col == COLOR:
            r = self.rows[k]
            menu = ColorMenu(self, r.color)
            menu.picked.connect(lambda aci: self.window_.change("Sửa layer", Draft.set_layer, r.name, color=aci))
            menu.popup(self.table.viewport().mapToGlobal(self.table.visualItemRect(self.table.item(k, col)).bottomLeft()))

    def _double(self, k: int, col: int) -> None:
        if col not in (EYE, COLOR):
            self.use(self.rows[k].name)

    def _row(self, name: str) -> LayerRow:
        return next(r for r in self.rows if r.name == name)

    def use(self, name: str) -> None:
        """Chọn layer hiện hành."""
        r = self._row(name)
        if r.frozen:
            self.window_.say(f"Layer '{name}' đang đóng băng, hãy bấm biểu tượng bông tuyết để hiện rồi mới vẽ lên đó được.")
            return
        self.window_.draft.layer = name
        if not r.on:
            self.window_.say(f"Layer '{name}' đang tắt, nét vẽ lên đó sẽ không hiện.")
        self.window_.after()

    def toggle(self, name: str) -> None:
        r = self._row(name)
        if r.frozen or not r.on:
            self.window_.change("Sửa layer", Draft.set_layer, name, on=True, frozen=False)
            return
        B = QtWidgets.QMessageBox
        if name == self.window_.draft.layer and B.question(
                self, tr("Bảng layer"), tr("'{v}' là layer đang vẽ. Tắt đi thì nét vẽ tiếp theo không hiện ra. Vẫn tắt?", v=name),
                B.Yes | B.No, B.No) != B.Yes:
            return
        self.window_.change("Sửa layer", Draft.set_layer, name, on=False)

    def add(self) -> None:
        d, name = self.window_.draft, ""
        while True:
            name, ok = QtWidgets.QInputDialog.getText(self, tr("Thêm layer mới"), tr("Tên layer"), text=name)
            if not ok:
                return
            try:
                d.add_layer(name)
            except DraftError as err:
                self.window_.warn(tr(str(err)))
                continue
            break
        self.filter.clear()
        self.window_.after()
        k = next(k for k, r in enumerate(self.rows) if r.name == name.strip())
        self.table.scrollToItem(self.table.item(k, NAME))
