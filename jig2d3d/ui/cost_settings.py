"""Tab 'Chi phí' trong Cài đặt: đơn giá giờ máy + kho giá linh kiện mua (nhập tay / import Excel, CSV).

Đơn giá vật liệu (đ/kg) và lượng dư phôi nằm ở các cột của tab 'Vật liệu' (settings_dialog.py)."""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..core import cost
from ..i18n import tr
from . import theme

KCOL_NAME, KCOL_PRICE, KCOL_NOTE = range(3)


class MoneySpin(QtWidgets.QDoubleSpinBox):
    """Ô nhập tiền VNĐ: không lẻ, nhóm nghìn, không đổi khi lăn chuột ngang qua."""

    def __init__(self, value: float = 0.0, suffix: str = " đ"):
        super().__init__()
        self.setRange(0, 1e12)
        self.setDecimals(0)
        self.setGroupSeparatorShown(True)
        self.setSuffix(suffix)
        self.setValue(value)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)

    def wheelEvent(self, e):
        e.ignore()


class CostTab(QtWidgets.QWidget):
    def __init__(self, cfg: cost.CostConfig, book: cost.PriceBook):
        super().__init__()
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(6)

        row = QtWidgets.QHBoxLayout()
        self.lbl_rate = QtWidgets.QLabel()
        theme.set_prop(self.lbl_rate, role="heading")
        self.hour = MoneySpin(cfg.hour_rate, " đ/h")
        self.hour.setMinimumWidth(180)
        row.addWidget(self.lbl_rate)
        row.addWidget(self.hour)
        row.addStretch(1)
        v.addLayout(row)
        self.lbl_rate_hint = QtWidgets.QLabel()
        self.lbl_rate_hint.setWordWrap(True)
        theme.set_prop(self.lbl_rate_hint, role="muted")
        v.addWidget(self.lbl_rate_hint)

        self.lbl_book = QtWidgets.QLabel()
        theme.set_prop(self.lbl_book, role="heading")
        v.addWidget(self.lbl_book)
        self.lbl_book_hint = QtWidgets.QLabel()
        self.lbl_book_hint.setWordWrap(True)
        theme.set_prop(self.lbl_book_hint, role="muted")
        v.addWidget(self.lbl_book_hint)

        bar = QtWidgets.QHBoxLayout()
        self.btn_add = QtWidgets.QPushButton()
        self.btn_del = QtWidgets.QPushButton()
        self.btn_import = QtWidgets.QPushButton()
        self.find = QtWidgets.QLineEdit()
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(self._filter)
        for b in (self.btn_add, self.btn_del, self.btn_import):
            b.setAutoDefault(False)
        self.btn_add.clicked.connect(self.add_row)
        self.btn_del.clicked.connect(self.remove_rows)
        self.btn_import.clicked.connect(self._import)
        bar.addWidget(self.btn_add)
        bar.addWidget(self.btn_del)
        bar.addWidget(self.find, 1)
        bar.addWidget(self.btn_import)
        v.addLayout(bar)

        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.verticalHeader().setVisible(True)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(KCOL_NAME, QtWidgets.QHeaderView.Interactive)
        hh.setSectionResizeMode(KCOL_PRICE, QtWidgets.QHeaderView.Interactive)
        hh.setSectionResizeMode(KCOL_NOTE, QtWidgets.QHeaderView.Stretch)
        self.table.setColumnWidth(KCOL_NAME, 320)
        self.table.setColumnWidth(KCOL_PRICE, 160)
        v.addWidget(self.table, 1)
        for it in sorted(book.items.values(), key=lambda i: i.name.casefold()):
            self._append(it.name, it.price, it.note)
        self.retranslate()

    def retranslate(self):
        self.lbl_rate.setText(tr("Đơn giá gia công (giờ máy):"))
        self.lbl_rate_hint.setText(tr(
            "Tiền gia công 1 linh kiện = thời gian gia công 1 cái × đơn giá này. Đơn giá vật liệu (đ/kg) và lượng "
            "dư phôi của từng vật liệu nhập ở tab 'Vật liệu'."))
        self.lbl_book.setText(tr("Kho giá linh kiện mua"))
        self.lbl_book_hint.setText(tr(
            "Linh kiện tiêu chuẩn (block 'lktc_') và linh kiện nhập từ STEP chỉ tính giá mua 1 cái. Tên block "
            "không cần tiền tố 'lktc_' và đuôi chiều cao (_Z13, _H5): 'daioc-M4' dùng cho mọi 'lktc_daioc-M4_Z..'. "
            "Import nhận Excel (.xlsx) hoặc CSV: cột 1 tên block, cột 2 giá (đ/cái), cột 3 ghi chú."))
        self.btn_add.setText(tr("Thêm dòng"))
        self.btn_del.setText(tr("Xoá dòng"))
        self.btn_import.setText(tr("Import Excel / CSV…"))
        self.find.setPlaceholderText(tr("Tìm theo tên…"))
        self.table.setHorizontalHeaderLabels([tr("Tên block"), tr("Giá (đ/cái)"), tr("Ghi chú")])

    def _append(self, name: str, price: float, note: str) -> int:
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, KCOL_NAME, QtWidgets.QTableWidgetItem(name))
        it = QtWidgets.QTableWidgetItem(f"{round(price):,}".replace(",", "."))
        it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.table.setItem(r, KCOL_PRICE, it)
        self.table.setItem(r, KCOL_NOTE, QtWidgets.QTableWidgetItem(note))
        return r

    def add_row(self):
        self.find.clear()
        r = self._append("", 0, "")
        self.table.selectRow(r)
        self.table.editItem(self.table.item(r, KCOL_NAME))

    def remove_rows(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)

    def _filter(self, text: str):
        key = text.strip().casefold()
        for r in range(self.table.rowCount()):
            it = self.table.item(r, KCOL_NAME)
            self.table.setRowHidden(r, bool(key) and key not in (it.text() if it else "").casefold())

    def _import(self):
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Import kho giá linh kiện"), "",
                                                      "Excel / CSV (*.xlsx *.xlsm *.csv *.txt)")
        if not fn:
            return
        book, _ = self.build()
        try:
            n, skipped = book.import_file(fn)
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, tr("Cài đặt"), tr("Lỗi đọc file:\n{e}", e=str(e)))
            return
        self.find.clear()
        self.table.setRowCount(0)
        for it in sorted(book.items.values(), key=lambda i: i.name.casefold()):
            self._append(it.name, it.price, it.note)
        msg = tr("Đã nạp {n} linh kiện. Bấm Lưu để ghi vào kho.", n=n)
        if skipped:
            msg += "\n\n" + tr("Bỏ qua {k} dòng không đọc được giá:", k=len(skipped)) + "\n" + "\n".join(skipped[:15])
        QtWidgets.QMessageBox.information(self, tr("Cài đặt"), msg)

    def build(self) -> tuple[cost.PriceBook, list[str]]:
        """(kho giá theo bảng, lỗi). Dòng trống tên bị bỏ; giá không đọc được là lỗi."""
        book = cost.PriceBook()
        errs = []
        for r in range(self.table.rowCount()):
            name = (self.table.item(r, KCOL_NAME).text() if self.table.item(r, KCOL_NAME) else "").strip()
            if not name:
                continue
            raw = self.table.item(r, KCOL_PRICE).text() if self.table.item(r, KCOL_PRICE) else ""
            price = cost.parse_money(raw)
            if price is None or price < 0:
                errs.append(tr("Kho giá, dòng {r}: giá '{v}' không phải số hợp lệ.", r=r + 1, v=raw))
                continue
            note = self.table.item(r, KCOL_NOTE).text() if self.table.item(r, KCOL_NOTE) else ""
            book.set(name, price, note.strip())
        return book, errs
