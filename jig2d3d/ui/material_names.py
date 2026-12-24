"""Đổi tên vật liệu (và tên tiếng Trung) ngay trong cửa sổ xem trước; thêm / xoá vật liệu bằng nút + và −."""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..core import materials as mt
from ..i18n import tr

C_NAME, C_ZH, C_DENS = 0, 1, 2
NEW_DENSITY = "1.0"            # gợi ý cho vật liệu mới, người dùng sửa ngay trong ô


class MaterialNamesDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Đổi tên vật liệu"))
        self.resize(640, 480)
        from ..core import safe_file
        if safe_file.held(mt.config_path()):
            mt.reload()
        self.cfg = mt.get_config()
        self.renames: dict[str, str] = {}
        self.orig: list[str | None] = [m.name for m in self.cfg.materials]    # tên gốc từng dòng, None = dòng mới
        v = QtWidgets.QVBoxLayout(self)
        self.table = QtWidgets.QTableWidget(len(self.cfg.materials), 3)
        self.table.setHorizontalHeaderLabels([tr("Tên vật liệu"), tr("Tên tiếng Trung"), tr("Khối lượng riêng (g/cm³)")])
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        for r, m in enumerate(self.cfg.materials):
            self.table.setItem(r, C_NAME, QtWidgets.QTableWidgetItem(m.name))
            self.table.setItem(r, C_ZH, QtWidgets.QTableWidgetItem(m.zh))
            dens = QtWidgets.QTableWidgetItem(f"{m.density:g}")
            dens.setFlags(dens.flags() & ~QtCore.Qt.ItemIsEditable)      # vật liệu có sẵn: sửa ở Cài đặt → Vật liệu
            self.table.setItem(r, C_DENS, dens)
        v.addWidget(self.table)
        row = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("+")
        add.setToolTip(tr("Thêm vật liệu"))
        add.setFixedWidth(40)
        add.setAutoDefault(False)
        add.clicked.connect(self.add_row)
        sub = QtWidgets.QPushButton("−")
        sub.setToolTip(tr("Xoá vật liệu đang chọn"))
        sub.setFixedWidth(40)
        sub.setAutoDefault(False)
        sub.clicked.connect(self.remove_rows)
        row.addWidget(add)
        row.addWidget(sub)
        row.addStretch(1)
        for text, slot in (("Lưu", self.accept), ("Huỷ", self.reject)):
            b = QtWidgets.QPushButton(tr(text))
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            row.addWidget(b)
        v.addLayout(row)

    def add_row(self):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.orig.append(None)
        for c, text in ((C_NAME, ""), (C_ZH, ""), (C_DENS, NEW_DENSITY)):
            self.table.setItem(r, c, QtWidgets.QTableWidgetItem(text))
        self.table.setCurrentCell(r, C_NAME)
        self.table.editItem(self.table.item(r, C_NAME))

    def remove_rows(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()} or {self.table.currentRow()}, reverse=True)
        if rows == [-1] or self.table.rowCount() - len(rows) < 1:
            return                                                        # phải còn ít nhất 1 vật liệu
        for r in rows:
            self.table.removeRow(r)
            del self.orig[r]

    def accept(self):
        self.table.setCurrentItem(None)          # chốt ô đang gõ dở
        old_cfg = mt.get_config()
        by_name = {m.name: m for m in old_cfg.materials}
        mats, renames, kept = [], {}, set()
        for r, orig in enumerate(self.orig):
            name = self.table.item(r, C_NAME).text().strip()
            zh = self.table.item(r, C_ZH).text().strip()
            if orig is not None and orig in by_name:
                m = by_name[orig]
                m.name, m.zh = name, zh
                kept.add(orig)
                if name != orig:
                    renames[orig] = name
            else:
                try:
                    dens = float(self.table.item(r, C_DENS).text().replace(",", "."))
                except ValueError:
                    dens = 0.0
                if not dens > 0:
                    QtWidgets.QMessageBox.warning(
                        self, self.windowTitle(),
                        tr("Khối lượng riêng của '{n}' phải là số lớn hơn 0.", n=name or f"#{r + 1}"))
                    return
                m = mt.Material(name, dens, mt.FALLBACK_COLOR, "", zh)
            mats.append(m)
        for gone in by_name:                     # vật liệu bị xoá: linh kiện đang dùng chuyển về để trống
            if gone not in kept:
                renames[gone] = ""
        old_cfg.materials = mats
        default = old_cfg.default.strip()
        default = renames.get(default, default)
        old_cfg.default = default if default in {m.name for m in mats} else (mats[0].name if mats else "")
        errs = mt.validate_config(old_cfg)
        if errs:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), "\n".join(m for _, m in errs[:6]))
            return
        try:
            mt.save_config(old_cfg)
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), tr("Không ghi được file:\n{e}", e=e))
            return
        self.renames = renames
        super().accept()
