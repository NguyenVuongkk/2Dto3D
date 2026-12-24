"""Hộp thoại Trợ giúp (hướng dẫn, quy tắc đặt tên layer / block) và hộp thoại "Đối chiếu tên" khi xuất lỗi."""
from __future__ import annotations

import html

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.rules import KINDS, normalize
from ..i18n import tr
from . import help_data as hd
from . import theme


def _wrap_able(text: str) -> str:
    """Cho phép Qt xuống dòng sau '_', '+', '/' khi mã dài không có khoảng trắng."""
    for ch in ("_", "+", "/"):
        text = text.replace(ch, ch + "\u200b")
    return text


class RulesTable(QtWidgets.QTableWidget):
    """Bảng quy tắc / đối chiếu chữ tự xuống dòng, vừa bề rộng khung (không có thanh cuộn ngang)."""

    def __init__(self, headers: list[str], rows: list[list[str]], weights: list[int]):
        super().__init__(0, len(headers))
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.setWordWrap(True)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setTextElideMode(QtCore.Qt.ElideNone)
        self._weights = weights
        hh = self.horizontalHeader()
        hh.setSectionResizeMode(QtWidgets.QHeaderView.Fixed)
        hh.setStretchLastSection(False)
        self.set_content(headers, rows)

    def set_content(self, headers: list[str], rows: list[list[str]]):
        self.setColumnCount(len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                it = QtWidgets.QTableWidgetItem(_wrap_able(text))
                it.setData(QtCore.Qt.UserRole, text)
                it.setToolTip(text)
                if c == 0:
                    it.setForeground(QtGui.QColor(theme.ACCENT_HOVER))
                self.setItem(r, c, it)
        self._fit()

    def _fit(self):
        total = max(self.viewport().width(), 240)
        s = sum(self._weights)
        used = 0
        widths = []
        for c, w in enumerate(self._weights):
            cw = total - used if c == len(self._weights) - 1 else int(total * w / s)
            cw = max(cw, 36)
            self.setColumnWidth(c, cw)
            widths.append(cw)
            used += cw
        fm = self.fontMetrics()
        flags = int(QtCore.Qt.TextWordWrap | QtCore.Qt.AlignLeft)
        for r in range(self.rowCount()):
            h = 30
            for c, cw in enumerate(widths):
                it = self.item(r, c)
                if it is not None and it.text():
                    bh = fm.boundingRect(QtCore.QRect(0, 0, max(cw - 24, 20), 10000), flags, it.text()).height()
                    h = max(h, bh + 18)
            self.setRowHeight(r, h)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self, self._fit)        # bảng đã đóng thì thôi

    def filter(self, text: str):
        q = normalize(text)
        for r in range(self.rowCount()):
            hit = not q or any(
                q in normalize((self.item(r, c).data(QtCore.Qt.UserRole) or self.item(r, c).text()).replace("\u200b", ""))
                for c in range(self.columnCount())
            )
            self.setRowHidden(r, not hit)


def _layer_rule_data():
    headers = [tr(h) for h in ("Layer mẫu", "Loại", "Ý nghĩa", "Ví dụ")]
    rows = [[hd.T(d.pattern), tr(KINDS[d.kind]), hd.T(d.meaning), hd.T(d.example)] for d in hd.layer_rules()]
    return headers, rows


def _block_rule_data():
    headers = [tr(h) for h in ("Block mẫu", "Vị trí", "Ý nghĩa", "Ví dụ")]
    rows = [[hd.T(d.pattern), hd.T(d.role), hd.T(d.meaning), hd.T(d.example)] for d in hd.block_rules()]
    return headers, rows


def layer_rules_table() -> RulesTable:
    headers, rows = _layer_rule_data()
    return RulesTable(headers, rows, [24, 15, 39, 22])


def block_rules_table() -> RulesTable:
    headers, rows = _block_rule_data()
    return RulesTable(headers, rows, [24, 15, 39, 22])


def _tone(item: QtWidgets.QTableWidgetItem, color: str):
    item.setForeground(QtGui.QColor(color))


class HelpDialog(QtWidgets.QDialog):
    """Trợ giúp không chặn: 3 tab + ô tìm kiếm + nút mở "Đối chiếu tên"."""

    def __init__(self, parent, on_check):
        super().__init__(parent)
        self.setWindowFlag(QtCore.Qt.WindowMaximizeButtonHint)
        self.resize(1040, 660)
        v = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        self.search = QtWidgets.QLineEdit()
        self.search.setClearButtonEnabled(True)
        top.addWidget(self.search, 1)
        self.btn_check = QtWidgets.QPushButton()
        self.btn_check.setAutoDefault(False)
        self.btn_check.setDefault(False)
        self.btn_check.clicked.connect(on_check)
        top.addWidget(self.btn_check)
        v.addLayout(top)
        self.tabs = QtWidgets.QTabWidget()
        self.guide = QtWidgets.QTextBrowser()
        self.guide.setOpenExternalLinks(False)
        self.t_layer = layer_rules_table()
        self.t_block = block_rules_table()
        self.tabs.addTab(self.guide, "")
        self.tabs.addTab(self.t_layer, "")
        self.tabs.addTab(self.t_block, "")
        v.addWidget(self.tabs, 1)
        self.search.textChanged.connect(self._search)
        self.retranslate()

    def retranslate(self):
        self.setWindowTitle(tr("Trợ giúp"))
        self.search.setPlaceholderText(tr("Tìm kiếm…"))
        self.btn_check.setText(tr("Đối chiếu tên của bản vẽ đang mở"))
        self.tabs.setTabText(0, tr("Hướng dẫn sử dụng"))
        self.tabs.setTabText(1, tr("Quy tắc đặt tên layer"))
        self.tabs.setTabText(2, tr("Quy tắc đặt tên block"))
        self.t_layer.set_content(*_layer_rule_data())
        self.t_block.set_content(*_block_rule_data())
        self._search(self.search.text())

    @staticmethod
    def _guide_html(query: str = "") -> str:
        q = normalize(query)
        parts = [f"<style>h3{{color:{theme.ACCENT_HOVER};margin:14px 0 4px}}p{{margin:0 0 8px;line-height:145%}}</style>"]
        for title, body in hd.GUIDE:
            t_str, b_str = hd.T(title), hd.T(body)
            if q and q not in normalize(t_str) and q not in normalize(b_str):
                continue
            parts.append(f"<h3>{html.escape(t_str)}</h3><p>{html.escape(b_str)}</p>")
        return "".join(parts)

    def _search(self, text: str):
        self.t_layer.filter(text)
        self.t_block.filter(text)
        self.guide.setHtml(self._guide_html(text))
        if text:
            self.guide.find(text)


class NameCheckDialog(QtWidgets.QDialog):
    """Đối chiếu tên: trái = layer / block của bản vẽ (bất thường tô màu, xếp đầu), phải = bảng quy tắc."""

    def __init__(self, parent, error: str, layers: list | None, blocks: list | None, title: str = ""):
        super().__init__(parent)
        self.setWindowFlag(QtCore.Qt.WindowMaximizeButtonHint)
        self.resize(1240, 700)
        self._raw_error = error
        self._doc_title = title
        self._has_model = layers is not None
        self.layers = layers or []
        self.blocks = blocks or []

        v = QtWidgets.QVBoxLayout(self)
        self.head = QtWidgets.QLabel()
        self.head.setWordWrap(True)
        theme.set_prop(self.head, tone="error", weight="bold")
        self.head.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.head.setVisible(bool(error))
        v.addWidget(self.head)

        self.sum = QtWidgets.QLabel()
        self.sum.setWordWrap(True)
        v.addWidget(self.sum)

        split = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 4, 0)
        self.lbl_no_doc = QtWidgets.QLabel()
        self.lbl_no_doc.setWordWrap(True)
        theme.set_prop(self.lbl_no_doc, tone="warning", weight="bold")
        self.lbl_no_doc.setVisible(not self._has_model)
        lv.addWidget(self.lbl_no_doc)

        self.only_bad = QtWidgets.QCheckBox()
        self.only_bad.toggled.connect(self._apply_filter)
        self.only_bad.setVisible(self._has_model)
        lv.addWidget(self.only_bad)

        self.lbl_layers = self._heading("")
        self.lbl_layers.setVisible(self._has_model)
        lv.addWidget(self.lbl_layers)
        self.t_layers = RulesTable(["", "", "", ""], [], [25, 23, 12, 40])
        self.t_layers.setVisible(self._has_model)
        lv.addWidget(self.t_layers, 3)

        self.lbl_blocks = self._heading("")
        self.lbl_blocks.setVisible(self._has_model)
        lv.addWidget(self.lbl_blocks)
        self.t_blocks = RulesTable(["", "", "", ""], [], [30, 22, 12, 36])
        self.t_blocks.setVisible(self._has_model)
        lv.addWidget(self.t_blocks, 2)
        if not self._has_model:
            lv.addStretch(1)
        split.addWidget(left)

        self.right_tabs = QtWidgets.QTabWidget()
        self.r_layer = layer_rules_table()
        self.r_block = block_rules_table()
        self.right_tabs.addTab(self.r_layer, "")
        self.right_tabs.addTab(self.r_block, "")
        split.addWidget(self.right_tabs)
        split.setSizes([610, 610])
        v.addWidget(split, 1)
        self.retranslate()

    @staticmethod
    def _heading(text: str) -> QtWidgets.QLabel:
        lb = QtWidgets.QLabel(text)
        theme.set_prop(lb, role="heading")
        return lb

    def retranslate(self):
        self.setWindowTitle(tr("Đối chiếu tên") + (f" – {self._doc_title}" if self._doc_title else ""))
        if self._raw_error:
            self.head.setText(tr("Lỗi vừa xảy ra:") + "\n" + self._raw_error)
        self.lbl_no_doc.setText(tr("Chưa mở bản vẽ."))
        self.only_bad.setText(tr("Chỉ hiện tên bất thường"))
        self.lbl_layers.setText(tr("Layer của bản vẽ"))
        self.lbl_blocks.setText(tr("Block của bản vẽ"))
        self.right_tabs.setTabText(0, tr("Quy tắc đặt tên layer"))
        self.right_tabs.setTabText(1, tr("Quy tắc đặt tên block"))
        self.r_layer.set_content(*_layer_rule_data())
        self.r_block.set_content(*_block_rule_data())
        if not self._has_model:
            self.sum.setVisible(False)
            return
        self.sum.setVisible(True)
        bad_l = sum(1 for c in self.layers if not c.ok)
        bad_b = sum(1 for c in self.blocks if not c.ok)
        self.sum.setText(tr("{a} layer và {b} block có tên bất thường (tô màu, xếp trên cùng).", a=bad_l, b=bad_b))
        theme.set_prop(self.sum, tone="warning" if (bad_l or bad_b) else "success")
        self._fill()

    def _fill(self):
        self.t_layers.setHorizontalHeaderLabels([tr(h) for h in ("Layer", "Nhận dạng", "Số nét", "Gợi ý")])
        self._fill_table(self.t_layers, [
            ([c.name, self._layer_reading(c), str(c.n), tr(c.hint) if c.hint else ""], c.ok,
             c.reading == hd.UNRECOGNIZED) for c in self.layers])
        self.t_blocks.setHorizontalHeaderLabels([tr(h) for h in ("Block", "Đọc được", "Số lần", "Gợi ý")])
        self._fill_table(self.t_blocks, [
            ([c.name, self._block_reading(c), str(c.count), tr(c.hint) if c.hint else ""], c.ok,
             c.reading == hd.UNREADABLE) for c in self.blocks])
        self._apply_filter()

    @staticmethod
    def _layer_reading(c) -> str:
        if c.reading == hd.UNRECOGNIZED:
            return tr(hd.UNRECOGNIZED)
        return tr(KINDS.get(c.kind, c.kind))

    @staticmethod
    def _block_reading(c) -> str:
        if c.reading in (hd.UNREADABLE, "(không dùng để lắp ghép)", "Khung lắp ghép"):
            return tr(c.reading)
        return c.reading.replace(", khe ", ", " + tr("khe") + " ")

    @staticmethod
    def _fill_table(t: RulesTable, rows):
        t.setRowCount(len(rows))
        for r, (cells, ok, is_red) in enumerate(rows):
            for c, text in enumerate(cells):
                it = QtWidgets.QTableWidgetItem(_wrap_able(text))
                it.setData(QtCore.Qt.UserRole, text)
                it.setToolTip(text)
                if not ok:
                    _tone(it, (theme.ERROR if is_red else theme.WARNING) if c < 2 else theme.WARNING)
                t.setItem(r, c, it)
        t._fit()
        t._ok = [ok for _, ok, _ in rows]

    def _apply_filter(self):
        only = self.only_bad.isChecked()
        for t in (self.t_layers, self.t_blocks):
            for r, ok in enumerate(getattr(t, "_ok", [])):
                t.setRowHidden(r, only and ok)


def find_main(widget):
    """Đi ngược cây cha để tìm cửa sổ chính (có show_name_check)."""
    w = widget
    while w is not None:
        if hasattr(w, "show_name_check"):
            return w
        w = w.parent()
    return None


def show_name_check_for(widget, error: str = "", model=None) -> None:
    """Gọi từ nơi báo lỗi xuất: mở hộp thoại Đối chiếu tên của bản vẽ đang mở (hoặc model gắn trên hộp thoại cha)."""
    if model is None:
        w = widget
        while w is not None:
            if getattr(w, "base_model", None) is not None:
                model = w.base_model
                break
            w = w.parent()
    mw = find_main(widget)
    if mw is not None:
        mw.show_name_check(error, model=model)
