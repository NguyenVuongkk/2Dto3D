"""Bảng kích thước linh kiện của cửa sổ Jig từ PCB: mỗi mã 1 dòng, gõ 1 lần là nhớ vào kho (core/pcb_store.py)."""
from __future__ import annotations

import logging
import os
from dataclasses import replace

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import pcb_store as st
from ..core.rules import fmt
from ..core.safe_file import why
from ..i18n import tr
from . import theme

LOG = logging.getLogger("jig2d3d")
APP = "Jig 2D → 3D"
HEAD = ("Mã linh kiện", "SL", "Cao", "Dài", "Rộng", "Nguồn", "Vỏ / giá trị", "Vị trí")
C_CODE, C_NUM, C_HIGH, C_LONG, C_WIDE, C_FROM, C_PACK, C_REFS = range(8)
FIELDS = {C_LONG: "long", C_WIDE: "wide", C_HIGH: "high"}
TOP_MM = {"long": 400.0, "wide": 400.0, "high": 60.0}       # gõ quá mức này thì chắc là nhầm đơn vị
LACK, GUESS = "#5c2529", "#4d3c14"                          # nền ô cao: chưa có số / mới tra theo loại vỏ


def number(text: str, field: str = "high") -> float | None:
    """'1,25' -> 1.25; rỗng -> None. Sai thì ném ValueError có câu giải thích."""
    text = text.strip().lower().removesuffix("mm").strip().replace(",", ".")
    if not text:
        return None
    try:
        v = float(text)
    except ValueError:
        raise ValueError(tr("'{t}' không phải là số.", t=text)) from None
    if not 0 < v <= TOP_MM[field]:
        raise ValueError(tr("Số {v} không hợp lý: cần lớn hơn 0 và không quá {m} mm.", v=fmt(v), m=fmt(TOP_MM[field])))
    return v


class SizePanel(QtWidgets.QWidget):
    changed = QtCore.Signal()                       # kích thước vừa đổi, cần tính lại
    chosen = QtCore.Signal(object)                  # khoá mã của các dòng đang chọn

    def __init__(self, parent, settings):
        super().__init__(parent)
        self.settings = settings
        self.rows: list[st.Row] = []
        self.store: dict[str, st.Size] = {}         # bản đang dùng của kho
        self.typed: dict[str, st.Size] = {}         # linh kiện không có mã lẫn vỏ: chỉ nhớ cho lần này
        self.sure: set[str] = set()                 # mã vừa nhập / xác nhận, khỏi nhắc "lấy theo loại vỏ"
        self._filling = False
        self._build()
        self.reload()

    def _build(self):
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.title = QtWidgets.QLabel()
        theme.set_prop(self.title, role="heading")
        lay.addWidget(self.title)
        self.table = t = QtWidgets.QTableWidget(0, len(HEAD))
        t.setHorizontalHeaderLabels([tr(h) for h in HEAD])
        t.verticalHeader().hide()
        t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        t.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        t.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked | QtWidgets.QAbstractItemView.EditKeyPressed
                          | QtWidgets.QAbstractItemView.AnyKeyPressed)
        for c, w in ((C_CODE, 165), (C_NUM, 42), (C_HIGH, 56), (C_LONG, 56), (C_WIDE, 56), (C_FROM, 92), (C_PACK, 130)):
            t.setColumnWidth(c, w)
        t.horizontalHeader().setSectionResizeMode(C_REFS, QtWidgets.QHeaderView.Stretch)
        t.verticalHeader().setDefaultSectionSize(25)
        t.horizontalHeaderItem(C_HIGH).setToolTip(tr("Chiều cao LỚN NHẤT trong datasheet, tính từ mặt PCB (mm)."))
        for c in (C_LONG, C_WIDE):
            t.horizontalHeaderItem(c).setToolTip(tr("Kích thước thân kể cả chân (mm). Để trống thì lấy theo vùng pad."))
        t.itemChanged.connect(self._edited)
        t.itemSelectionChanged.connect(self._selected)
        lay.addWidget(t, 1)
        foot = QtWidgets.QHBoxLayout()
        foot.addWidget(QtWidgets.QLabel(tr("Cao:")))
        self.fill = QtWidgets.QLineEdit()
        self.fill.setFixedWidth(64)
        self.fill.setPlaceholderText("mm")
        self.fill.returnPressed.connect(self.fill_selected)
        foot.addWidget(self.fill)
        self.b_fill = QtWidgets.QPushButton(tr("Điền cho dòng đang chọn"))
        self.b_fill.setToolTip(tr("Chọn nhiều dòng bằng Ctrl hoặc Shift, gõ chiều cao rồi bấm nút này."))
        self.b_fill.clicked.connect(self.fill_selected)
        self.b_sure = QtWidgets.QPushButton(tr("Xác nhận số đang hiện"))
        self.b_sure.setToolTip(tr("Ghi số đang hiện của các dòng đang chọn vào kho theo đúng mã đó (dùng khi số mới chỉ lấy theo loại vỏ)."))
        self.b_sure.clicked.connect(self.confirm_selected)
        self.b_excel = QtWidgets.QPushButton(tr("Nhập từ Excel..."))
        self.b_excel.setToolTip(tr("Bảng Excel / CSV có cột mã và cột chiều cao (thêm cột dài, rộng nếu có), đơn vị mm."))
        self.b_excel.clicked.connect(self.pick_excel)
        for b in (self.b_fill, self.b_sure, self.b_excel):
            foot.addWidget(b)
        foot.addStretch(1)
        lay.addLayout(foot)
        self._selected()

    def _error(self, e):
        LOG.error("Bảng kích thước linh kiện: %s", e)
        QtWidgets.QMessageBox.warning(self, APP, tr(why(e)) if isinstance(e, BaseException) else e)

    # ------------------------------------------------------------------ kho
    def reload(self):
        try:
            self.store = st.load()
        except OSError as e:
            self._error(e)

    def lookup(self) -> dict[str, st.Size]:
        return {**self.store, **self.typed}

    def new_job(self):
        """Nạp đơn khác: bỏ những số chỉ nhớ cho đơn trước, đọc lại kho (có thể vừa được sửa ở chỗ khác)."""
        self.typed, self.sure, self.rows = {}, set(), []
        self.reload()

    def _write(self, rows: list[st.Row], make) -> bool:
        """make(dòng, số đang có) -> số mới. Ghi vào kho, hoặc nhớ tạm khi linh kiện không có mã lẫn vỏ."""
        keep, temp = {}, {}
        for r in rows:
            k = st.norm(r.key)
            (keep if r.lasting else temp)[k] = make(r, replace((self.store if r.lasting else self.typed).get(k) or st.Size(r.key),
                                                               package=r.package, source=tr("nhập tay")))
        if keep:
            try:
                st.save(list(keep.values()), exact=True)
            except OSError as e:
                self._error(e)
                return False
        for bag, new in ((self.store, keep), (self.typed, temp)):
            bag.update(new)
            for k in [k for k, s in new.items() if not (s.long or s.wide or s.high)]:
                del bag[k]
        self.sure |= {k for k, s in {**keep, **temp}.items() if s.high}
        self.changed.emit()
        return True

    # ------------------------------------------------------------------ hiện bảng
    def set_rows(self, rows: list[st.Row], side: str = ""):
        """Giữ nguyên thứ tự dòng đang có: đang nhập dở mà dòng nhảy chỗ thì dễ gõ nhầm."""
        was = {st.norm(r.key): n for n, r in enumerate(self.rows)}
        rows = sorted(rows, key=lambda r: was.get(st.norm(r.key), len(was)))
        same = [st.norm(r.key) for r in rows] == list(was)
        lack = sum(r.high is None for r in rows)
        text = tr("Linh kiện mặt {s}: {n} mã", s=side, n=len(rows)) + (", " + tr("{n} mã chưa có chiều cao", n=lack) if lack else "")
        self.title.setText(text)
        chosen = self.selected_keys()
        self.rows = rows
        t, self._filling = self.table, True
        try:
            if not same:
                t.setRowCount(0)
                t.setRowCount(len(rows))
            editing = t.currentIndex() if t.state() == QtWidgets.QAbstractItemView.EditingState else None
            for n, r in enumerate(rows):
                high, long, wide = (fmt(v) if v else "" for v in (r.high, r.long, r.wide))
                cells = (r.key, str(r.count), high, long, wide, tr(r.source) if r.high is not None else tr("chưa có"),
                         r.package if r.package != r.key else ", ".join(r.values), ", ".join(r.refs))
                for c, text in enumerate(cells):
                    if editing is not None and (editing.row(), editing.column()) == (n, c):
                        continue                        # đang gõ dở ô này
                    it = t.item(n, c)
                    if it is None:
                        it = QtWidgets.QTableWidgetItem()
                        if c not in FIELDS:
                            it.setFlags(it.flags() & ~QtCore.Qt.ItemIsEditable)
                        if c in (C_NUM, *FIELDS):
                            it.setTextAlignment(QtCore.Qt.AlignCenter)
                        t.setItem(n, c, it)
                    it.setText(text)
                    if c in (C_CODE, C_PACK, C_REFS):
                        it.setToolTip(text if r.lasting or c != C_CODE else
                                      text + "\n" + tr("Không có mã lẫn loại vỏ nên số nhập chỉ nhớ cho lần này."))
                    if c in (C_LONG, C_WIDE):
                        it.setToolTip(tr("Chưa nhập: đang lấy theo vùng pad.") if r.by_pads else "")
                    if c in (C_HIGH, C_FROM):
                        back = LACK if r.high is None else GUESS if r.source in st.LOOSE else None
                        it.setBackground(QtGui.QColor(back) if back else QtGui.QBrush())
            if not same:
                self.select_keys(chosen)
        finally:
            self._filling = False
        self._selected()

    def selected_rows(self) -> list[st.Row]:
        return [self.rows[i.row()] for i in self.table.selectionModel().selectedRows() if i.row() < len(self.rows)]

    def selected_keys(self) -> set[str]:
        return {st.norm(r.key) for r in self.selected_rows()}

    def select_keys(self, keys: set[str], show: bool = False):
        sel, model = QtCore.QItemSelection(), self.table.model()
        first = None
        for n, r in enumerate(self.rows):
            if st.norm(r.key) in keys:
                sel.select(model.index(n, 0), model.index(n, len(HEAD) - 1))
                first = n if first is None else first
        F = QtCore.QItemSelectionModel
        self.table.selectionModel().select(sel, F.ClearAndSelect)
        if show and first is not None:
            self.table.selectionModel().setCurrentIndex(model.index(first, C_HIGH), F.NoUpdate)
            self.table.scrollToItem(self.table.item(first, C_HIGH))

    def _selected(self):
        n = len(self.table.selectionModel().selectedRows())
        for w in (self.fill, self.b_fill, self.b_sure):
            w.setEnabled(n > 0)
        if not self._filling:
            self.chosen.emit(self.selected_keys())

    # ------------------------------------------------------------------ nhập
    def _edited(self, item):
        if self._filling or item.column() not in FIELDS or item.row() >= len(self.rows):
            return
        field, row = FIELDS[item.column()], self.rows[item.row()]
        try:
            v = number(item.text(), field)
        except ValueError as e:
            self._put_back(item, row, field)
            self._error(str(e))
            return
        if v == getattr(row, field):
            self._put_back(item, row, field)
            return
        # đang chọn nhiều dòng rồi gõ số: điền cho tất cả
        rows = self.selected_rows()
        if row not in rows:
            rows = [row]
        if not self._write(rows, lambda r, s: replace(s, **{field: v})):
            self._put_back(item, row, field)

    def _put_back(self, item, row, field):
        self._filling = True
        item.setText(fmt(getattr(row, field)) if getattr(row, field) else "")
        self._filling = False

    def fill_selected(self):
        try:
            v = number(self.fill.text())
        except ValueError as e:
            self._error(str(e))
            return
        if v and self._write(self.selected_rows(), lambda r, s: replace(s, high=v)):
            self.fill.clear()

    def confirm_selected(self):
        rows = [r for r in self.selected_rows() if r.high]
        if rows:
            self._write(rows, lambda r, s: replace(s, high=r.high, long=s.long or r.long, wide=s.wide or r.wide))

    def pick_excel(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Chọn bảng kích thước linh kiện"), str(self.settings.value("pcb_dir", "")),
                                                        "Excel / CSV (*.xlsx *.xlsm *.csv *.txt *.tsv)")
        if path:
            self.settings.setValue("pcb_dir", os.path.dirname(path))
            self.load_excel(path)

    def load_excel(self, path: str):
        try:
            n = st.import_file(path)
        except Exception as e:  # noqa: BLE001 – file Excel lạ: báo cho người dùng, không tắt phần mềm
            self._error(e)
            return
        self.reload()
        self.changed.emit()
        QtWidgets.QMessageBox.information(self, APP, tr("Đã nhập {n} mã vào kho kích thước.", n=n))
