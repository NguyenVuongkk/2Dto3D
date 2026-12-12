"""Đổi tên vật liệu (và tên tiếng Trung) ngay trong cửa sổ xem trước."""
from __future__ import annotations

from PySide6 import QtWidgets

from ..core import materials as mt
from ..i18n import tr


class MaterialNamesDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Đổi tên vật liệu"))
        self.resize(560, 480)
        self.cfg = mt.get_config()
        self.renames: dict[str, str] = {}
        v = QtWidgets.QVBoxLayout(self)
        self.table = QtWidgets.QTableWidget(len(self.cfg.materials), 2)
        self.table.setHorizontalHeaderLabels([tr("Tên vật liệu"), tr("Tên tiếng Trung")])
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        for r, m in enumerate(self.cfg.materials):
            self.table.setItem(r, 0, QtWidgets.QTableWidgetItem(m.name))
            self.table.setItem(r, 1, QtWidgets.QTableWidgetItem(m.zh))
        v.addWidget(self.table)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        for text, slot in (("Lưu", self.accept), ("Huỷ", self.reject)):
            b = QtWidgets.QPushButton(tr(text))
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            row.addWidget(b)
        v.addLayout(row)

    def accept(self):
        self.table.setCurrentItem(None)          # chốt ô đang gõ dở
        cfg = mt.get_config()
        renames = {}
        for r, m in enumerate(cfg.materials):
            old, new = m.name.strip(), self.table.item(r, 0).text().strip()
            m.name, m.zh = new, self.table.item(r, 1).text().strip()
            if new != old:
                renames[old] = new
        default = cfg.default.strip()
        cfg.default = renames.get(default, default)
        errs = mt.validate_config(cfg)
        if errs:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), "\n".join(m for _, m in errs[:6]))
            return
        try:
            mt.save_config(cfg)
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), tr("Không ghi được file:\n{e}", e=e))
            return
        self.renames = renames
        super().accept()
