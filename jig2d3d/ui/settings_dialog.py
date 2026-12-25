"""Hộp thoại Cài đặt: quy tắc đặt tên layer, tên block (GD18) và danh sách vật liệu (GD19).

Thiết kế cho người dùng không biết lập trình: bảng bấm-sửa trực tiếp (Từ khoá | Loại | Cách viết mẫu | Ghi chú),
không dùng biểu thức regex; ô "Thử tên" kiểm tra trực tiếp bằng chính `parse_layer` / `parse_block_name`;
hỗ trợ Thêm dòng, Xoá dòng, Khôi phục mặc định, Xuất ra file và Nạp từ file.
"""
from __future__ import annotations

import os

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import cost as cost_mod
from ..core import materials as mt
from ..core.assembly import parse_block_name
from ..core.naming_config import (
    BLOCK_ROLES,
    LAYER_KINDS,
    BlockKeyword,
    LayerKeyword,
    NamingConfig,
    ValidationIssue,
    compile_config,
    default_config,
    export_to_file,
    get_config,
    is_explicit_ignore,
    is_frame_block,
    load_from_file,
    save_config,
    validate_config,
)
from ..core.rules import KINDS, fmt, parse_layer
from ..core import naming_config as nc, safe_file
from ..core.safe_file import why
from ..i18n import tr
from . import theme
from .cost_settings import CostTab
from .view_settings import ViewTab
from .widgets import NoWheelCombo

COL_KW, COL_TYPE, COL_SYNTAX, COL_NOTE = range(4)
(MCOL_NAME, MCOL_ZH, MCOL_FINISH, MCOL_DENS, MCOL_PRICE, MCOL_ADDL, MCOL_ADDW, MCOL_COLOR, MCOL_DEF,
 MCOL_NOTE) = range(10)
MCOL_COST = (MCOL_PRICE, MCOL_ADDL, MCOL_ADDW)      # chi phí: đơn giá đ/kg, lượng dư dài / rộng (mm) – core/cost.py
TAB_LAYER, TAB_BLOCK, TAB_MAT, TAB_COST, TAB_VIEW = range(5)

_DEFAULT_NOTES = (
    {r.note.strip() for r in default_config().layer_rules if r.note.strip()}
    | {r.note.strip() for r in default_config().block_rules if r.note.strip()}
)


def _mm(raw: str) -> float | None:
    """Số mm (lượng dư): trống = 0, dấu phẩy hay chấm thập phân đều được; sai -> None."""
    raw = raw.strip().replace(",", ".")
    if not raw:
        return 0.0
    try:
        return float(raw)
    except ValueError:
        return None


def _layer_syntax_preview(kw: str, kind: str) -> str:
    k = kw.strip() or "?"
    if kind == "PHOI":
        return tr("{k} <dày>  (vd: {k} 6)", k=k)
    if kind == "F":
        return tr("{k}<sâu>  (vd: {k}1.2, {k}3)", k=k)
    if kind == "B":
        return tr("{k}<sâu>  (vd: {k}4.2)", k=k)
    if kind == "VAT":
        return tr("{k} C<cỡ> [BOT]  (vd: {k} C1)", k=k)
    if kind == "VTOOL":
        return tr("{k}<góc> sau <sâu>  (vd: {k}90 sau 1.0)", k=k)
    if kind == "DAO":
        return tr("{k} [VAT C<cỡ>]  (vd: {k})", k=k)
    return k


def _block_syntax_preview(kw: str, role: str) -> str:
    k = kw.strip().replace(" ", "") or "?"
    if role == "BASE":
        return tr("<Mã>_{k}  (vd: A01_{k})", k=k)
    if role == "TREN":
        return tr("<Mã>_{k}<cấp>_<cao>  (vd: A02_{k}1_5)", k=k)
    if role == "DUOI":
        return tr("<Mã>_{k}<cấp>_<cao>  (vd: A05_{k}1_-10)", k=k)
    if role == "CHOT":
        return tr("<Mã>_{k}_<cao>  (vd: P1_{k}_5)", k=k)
    return kw.strip() or "?"


class NamingSettingsDialog(QtWidgets.QDialog):
    """Hộp thoại chỉnh sửa quy tắc đặt tên layer (tab 1) và tên block (tab 2)."""

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.KeyPress and ev.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            return True
        return super().eventFilter(obj, ev)

    def __init__(self, parent=None, on_saved=None, initial_config: NamingConfig | None = None):
        super().__init__(parent)
        self.setWindowFlag(QtCore.Qt.WindowMaximizeButtonHint)
        room = (parent or self).screen().availableGeometry()       # rộng hơn cho cột Ghi chú / bảng vật liệu, không quá màn hình
        self.resize(min(1360, room.width() - 80), min(800, room.height() - 80))
        self._on_saved = on_saved
        self._loading = False
        for m in (nc, mt):                          # lúc mở phần mềm file đang bị giữ: đọc lại
            if safe_file.held(m.config_path()):
                m.reload()
        self._cost_cfg = cost_mod.load_config()     # đơn giá + lượng dư vật liệu (cột chi phí của bảng vật liệu)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        self.lbl_intro = QtWidgets.QLabel()
        self.lbl_intro.setWordWrap(True)
        theme.set_prop(self.lbl_intro, role="muted")
        root.addWidget(self.lbl_intro)

        # ---- Thanh nút thao tác bảng & xuất/nạp file
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(6)
        self.btn_add = QtWidgets.QPushButton()
        self.btn_del = QtWidgets.QPushButton()
        self.btn_default = QtWidgets.QPushButton()
        self.btn_import = QtWidgets.QPushButton()
        self.btn_export = QtWidgets.QPushButton()
        self.btn_up = QtWidgets.QPushButton()
        self.btn_down = QtWidgets.QPushButton()
        for b in (self.btn_add, self.btn_del, self.btn_default, self.btn_import, self.btn_export,
                  self.btn_up, self.btn_down):
            b.setAutoDefault(False)
            b.setDefault(False)
        self.btn_add.clicked.connect(self.add_row)
        self.btn_del.clicked.connect(self.remove_selected_rows)
        self.btn_default.clicked.connect(lambda: self.restore_defaults(confirm=True))
        self.btn_up.clicked.connect(lambda: self.move_material(-1))
        self.btn_down.clicked.connect(lambda: self.move_material(1))
        self.btn_import.clicked.connect(self._import_dialog)
        self.btn_export.clicked.connect(self._export_dialog)
        bar.addWidget(self.btn_add)
        bar.addWidget(self.btn_del)
        bar.addWidget(self.btn_up)
        bar.addWidget(self.btn_down)
        bar.addWidget(self.btn_default)
        bar.addStretch(1)
        bar.addWidget(self.btn_import)
        bar.addWidget(self.btn_export)
        root.addLayout(bar)

        # ---- 2 Tab: Tên layer / Tên block
        self.tabs = QtWidgets.QTabWidget()

        w_layer = QtWidgets.QWidget()
        vl = QtWidgets.QVBoxLayout(w_layer)
        vl.setContentsMargins(8, 8, 8, 8)
        vl.setSpacing(6)
        self.t_layer = self._make_table()
        vl.addWidget(self.t_layer, 1)

        w_block = QtWidgets.QWidget()
        vb = QtWidgets.QVBoxLayout(w_block)
        vb.setContentsMargins(8, 8, 8, 8)
        vb.setSpacing(6)
        self.lbl_block_gap = QtWidgets.QLabel()
        self.lbl_block_gap.setWordWrap(True)
        theme.set_prop(self.lbl_block_gap, role="muted")
        vb.addWidget(self.lbl_block_gap)
        self.t_block = self._make_table()
        vb.addWidget(self.t_block, 1)

        w_mat = QtWidgets.QWidget()
        vm = QtWidgets.QVBoxLayout(w_mat)
        vm.setContentsMargins(8, 8, 8, 8)
        vm.setSpacing(6)
        self.lbl_mat_hint = QtWidgets.QLabel()
        self.lbl_mat_hint.setWordWrap(True)
        theme.set_prop(self.lbl_mat_hint, role="muted")
        vm.addWidget(self.lbl_mat_hint)
        self.t_mat = self._make_mat_table()
        vm.addWidget(self.t_mat, 1)

        self.tabs.addTab(w_layer, "")
        self.tabs.addTab(w_block, "")
        self.tabs.addTab(w_mat, "")
        self.cost_tab = CostTab(self._cost_cfg, cost_mod.PriceBook.load())
        self.tabs.addTab(self.cost_tab, "")
        self.view_tab = ViewTab()
        self.tabs.addTab(self.view_tab, "")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self.tabs, 1)

        # ---- Ô "Thử tên" trực tiếp bằng hàm parse thật
        probe_row = QtWidgets.QHBoxLayout()
        probe_row.setSpacing(8)
        self.lbl_probe = QtWidgets.QLabel()
        theme.set_prop(self.lbl_probe, role="heading")
        self._probe_widgets = [self.lbl_probe]
        self.probe_edit = QtWidgets.QLineEdit()
        self.probe_edit.setClearButtonEnabled(True)
        self.probe_edit.textChanged.connect(self._update_probe)
        self.probe_edit.installEventFilter(self)          # Enter ở ô thử tên: không được lưu + đóng cả hộp thoại
        probe_row.addWidget(self.lbl_probe)
        probe_row.addWidget(self.probe_edit, 2)
        self.lbl_probe_out = QtWidgets.QLabel()
        self.lbl_probe_out.setWordWrap(True)
        self.lbl_probe_out.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        probe_row.addWidget(self.lbl_probe_out, 3)
        self._probe_widgets += [self.probe_edit, self.lbl_probe_out]
        root.addLayout(probe_row)

        # ---- Dòng trạng thái kiểm tra lỗi trùng / rỗng / nhập nhằng
        self.lbl_status = QtWidgets.QLabel()
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        root.addWidget(self.lbl_status)

        # ---- Nút Lưu / Huỷ
        foot = QtWidgets.QHBoxLayout()
        foot.addStretch(1)
        self.btn_save = QtWidgets.QPushButton()
        theme.set_prop(self.btn_save, primary="true")
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._on_save_clicked)
        self.btn_cancel = QtWidgets.QPushButton()
        self.btn_cancel.setAutoDefault(False)
        self.btn_cancel.clicked.connect(self.reject)
        foot.addWidget(self.btn_save)
        foot.addWidget(self.btn_cancel)
        root.addLayout(foot)

        paths = (nc.config_path(), mt.config_path(), os.path.join(cost_mod.config_dir(), "chi_phi.json"), cost_mod.PriceBook.path())
        self._unread = next((p for p in paths if safe_file.held(p)), "")      # bảng đang trống vì chưa đọc được file
        self.load_config_into_tables(initial_config if initial_config is not None else get_config())
        self.load_materials_into_table(mt.get_config())
        self.retranslate()
        self._opened = self.build_config(), self.build_material_config()
        self._on_tab_changed()

    def _make_table(self) -> QtWidgets.QTableWidget:
        t = QtWidgets.QTableWidget(0, 4)
        t.verticalHeader().setVisible(True)
        t.verticalHeader().setDefaultSectionSize(32)
        t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        t.setEditTriggers(
            QtWidgets.QAbstractItemView.DoubleClicked
            | QtWidgets.QAbstractItemView.EditKeyPressed
            | QtWidgets.QAbstractItemView.SelectedClicked
        )
        t.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(COL_KW, QtWidgets.QHeaderView.Interactive)
        hh.setSectionResizeMode(COL_TYPE, QtWidgets.QHeaderView.Interactive)
        hh.setSectionResizeMode(COL_SYNTAX, QtWidgets.QHeaderView.Interactive)
        hh.setSectionResizeMode(COL_NOTE, QtWidgets.QHeaderView.Stretch)
        t.itemChanged.connect(self._on_cell_edited)
        return t

    def _fit_columns(self):
        fm = self.t_layer.fontMetrics()
        w_layer_kind = max(fm.horizontalAdvance(tr(v)) for v in LAYER_KINDS.values()) + 66
        w_block_role = max(fm.horizontalAdvance(tr(v)) for v in BLOCK_ROLES.values()) + 66
        w_layer_syn = max(
            [fm.horizontalAdvance(tr("Cách viết mẫu"))]
            + [fm.horizontalAdvance(self.t_layer.item(r, COL_SYNTAX).text())
               for r in range(self.t_layer.rowCount()) if self.t_layer.item(r, COL_SYNTAX)]
        ) + 38
        w_block_syn = max(
            [fm.horizontalAdvance(tr("Cách viết mẫu"))]
            + [fm.horizontalAdvance(self.t_block.item(r, COL_SYNTAX).text())
               for r in range(self.t_block.rowCount()) if self.t_block.item(r, COL_SYNTAX)]
        ) + 38
        self.t_layer.setColumnWidth(COL_KW, 130)
        self.t_layer.setColumnWidth(COL_TYPE, max(175, w_layer_kind))
        self.t_layer.setColumnWidth(COL_SYNTAX, min(390, max(230, w_layer_syn)))
        self.t_block.setColumnWidth(COL_KW, 130)
        self.t_block.setColumnWidth(COL_TYPE, max(175, w_block_role))
        self.t_block.setColumnWidth(COL_SYNTAX, min(400, max(240, w_block_syn)))

    # ------------------------------------------------------------------ nạp & đọc dữ liệu bảng
    def load_config_into_tables(self, cfg: NamingConfig):
        self._loading = True
        try:
            self.t_layer.setRowCount(0)
            for r in cfg.layer_rules:
                self._append_layer_row(r.keyword, r.kind, r.note)
            self.t_block.setRowCount(0)
            for b in cfg.block_rules:
                self._append_block_row(b.keyword, b.role, b.note)
        finally:
            self._loading = False
        self._refresh_all()

    def _append_layer_row(self, keyword: str, kind: str, note: str) -> int:
        r = self.t_layer.rowCount()
        self.t_layer.insertRow(r)
        it_kw = QtWidgets.QTableWidgetItem(keyword)
        it_kw.setForeground(QtGui.QColor(theme.ACCENT_HOVER))
        self.t_layer.setItem(r, COL_KW, it_kw)

        cb = NoWheelCombo()
        for k, label in LAYER_KINDS.items():
            cb.addItem(tr(label), k)
        cb.setCurrentIndex(max(0, cb.findData(kind)))
        cb.currentIndexChanged.connect(self._on_combo_changed)
        self.t_layer.setCellWidget(r, COL_TYPE, cb)

        it_syn = QtWidgets.QTableWidgetItem(_layer_syntax_preview(keyword, kind))
        it_syn.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
        it_syn.setForeground(QtGui.QColor(theme.TEXT_MUTED))
        self.t_layer.setItem(r, COL_SYNTAX, it_syn)

        canon = note.strip() if note.strip() in _DEFAULT_NOTES else None
        it_note = QtWidgets.QTableWidgetItem(tr(canon) if canon else note)
        if canon:
            it_note.setData(QtCore.Qt.UserRole, canon)
        self.t_layer.setItem(r, COL_NOTE, it_note)
        return r

    def _append_block_row(self, keyword: str, role: str, note: str) -> int:
        r = self.t_block.rowCount()
        self.t_block.insertRow(r)
        it_kw = QtWidgets.QTableWidgetItem(keyword)
        it_kw.setForeground(QtGui.QColor(theme.ACCENT_HOVER))
        self.t_block.setItem(r, COL_KW, it_kw)

        cb = NoWheelCombo()
        for k, label in BLOCK_ROLES.items():
            cb.addItem(tr(label), k)
        cb.setCurrentIndex(max(0, cb.findData(role)))
        cb.currentIndexChanged.connect(self._on_combo_changed)
        self.t_block.setCellWidget(r, COL_TYPE, cb)

        it_syn = QtWidgets.QTableWidgetItem(_block_syntax_preview(keyword, role))
        it_syn.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
        it_syn.setForeground(QtGui.QColor(theme.TEXT_MUTED))
        self.t_block.setItem(r, COL_SYNTAX, it_syn)

        canon = note.strip() if note.strip() in _DEFAULT_NOTES else None
        it_note = QtWidgets.QTableWidgetItem(tr(canon) if canon else note)
        if canon:
            it_note.setData(QtCore.Qt.UserRole, canon)
        self.t_block.setItem(r, COL_NOTE, it_note)
        return r

    def build_config(self) -> NamingConfig:
        layers: list[LayerKeyword] = []
        for r in range(self.t_layer.rowCount()):
            kw = (self.t_layer.item(r, COL_KW).text() if self.t_layer.item(r, COL_KW) else "").strip()
            cb = self.t_layer.cellWidget(r, COL_TYPE)
            kind = cb.currentData() if cb is not None else "IGNORE"
            it_n = self.t_layer.item(r, COL_NOTE)
            note = (it_n.data(QtCore.Qt.UserRole) or it_n.text() if it_n is not None else "").strip()
            layers.append(LayerKeyword(kw, kind, note))

        blocks: list[BlockKeyword] = []
        for r in range(self.t_block.rowCount()):
            kw = (self.t_block.item(r, COL_KW).text() if self.t_block.item(r, COL_KW) else "").strip()
            cb = self.t_block.cellWidget(r, COL_TYPE)
            role = cb.currentData() if cb is not None else "TREN"
            it_n = self.t_block.item(r, COL_NOTE)
            note = (it_n.data(QtCore.Qt.UserRole) or it_n.text() if it_n is not None else "").strip()
            blocks.append(BlockKeyword(kw, role, note))
        return NamingConfig(layer_rules=layers, block_rules=blocks)

    # ------------------------------------------------------------------ thao tác dòng & file
    def add_row(self) -> int:
        if self.tabs.currentIndex() == TAB_MAT:
            return self.add_material()
        self._loading = True
        try:
            if self.tabs.currentIndex() == 0:
                r = self._append_layer_row("", "THR", "")
                t = self.t_layer
            else:
                r = self._append_block_row("", "TREN", "")
                t = self.t_block
        finally:
            self._loading = False
        self._refresh_all()
        t.selectRow(r)
        t.scrollToItem(t.item(r, COL_KW))
        t.editItem(t.item(r, COL_KW))
        return r

    def remove_selected_rows(self):
        if self.tabs.currentIndex() == TAB_MAT:
            return self.remove_material()
        t = self.t_layer if self.tabs.currentIndex() == 0 else self.t_block
        rows = sorted({idx.row() for idx in t.selectedIndexes()}, reverse=True)
        if not rows and t.currentRow() >= 0:
            rows = [t.currentRow()]
        if not rows:
            return
        self._loading = True
        try:
            for r in rows:
                t.removeRow(r)
        finally:
            self._loading = False
        self._refresh_all()

    def restore_defaults(self, confirm: bool = False):
        if self.tabs.currentIndex() == TAB_MAT:
            return self.restore_material_defaults(confirm)
        if confirm:
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle(tr("Cài đặt quy tắc đặt tên"))
            box.setIcon(QtWidgets.QMessageBox.Question)
            box.setText(tr("Khôi phục toàn bộ từ khoá layer và block về mặc định ban đầu?"))
            yes = box.addButton(tr("Có"), QtWidgets.QMessageBox.YesRole)
            box.addButton(tr("Không"), QtWidgets.QMessageBox.NoRole)
            box.exec()
            if box.clickedButton() is not yes:
                return
        self.load_config_into_tables(default_config())

    def import_from_path(self, path: str) -> str:
        """Nạp file quy tắc từ `path` vào bảng (chưa lưu vào máy cho đến khi bấm Lưu). Trả về cảnh báo nếu lỗi."""
        cfg, warn = load_from_file(path, warn_if_missing=True)
        if warn:
            return warn
        self.load_config_into_tables(cfg)
        return ""

    def export_to_path(self, path: str) -> list[ValidationIssue]:
        """Kiểm tra rồi xuất cấu hình trên bảng ra `path`. Trả về danh sách lỗi nếu chưa hợp lệ."""
        cfg = self.build_config()
        issues = validate_config(cfg)
        if issues:
            self._focus_issue(issues[0])
            return issues
        export_to_file(cfg, path)
        return []

    def _import_dialog(self):
        if self.tabs.currentIndex() == TAB_MAT:
            return self._import_materials_dialog()
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, tr("Nạp quy tắc tên từ file"), "", "JSON (*.json)")
        if not fn:
            return
        warn = self.import_from_path(fn)
        if warn:
            QtWidgets.QMessageBox.warning(self, tr("Cài đặt quy tắc đặt tên"), warn)

    def _export_dialog(self):
        if self.tabs.currentIndex() == TAB_MAT:
            return self._export_materials_dialog()
        cfg = self.build_config()
        issues = validate_config(cfg)
        if issues:
            self._focus_issue(issues[0])
            QtWidgets.QMessageBox.warning(
                self, tr("Cài đặt quy tắc đặt tên"),
                tr("Chưa thể xuất file vì còn lỗi quy tắc:\n\n{errs}",
                   errs="\n".join(i.message for i in issues[:8])))
            return
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, tr("Xuất quy tắc tên ra file"),
            os.path.join(os.path.expanduser("~"), "quy_tac_ten.json"),
            "JSON (*.json)")
        if not fn:
            return
        try:
            export_to_file(cfg, fn)
            QtWidgets.QMessageBox.information(
                self, tr("Cài đặt quy tắc đặt tên"), tr("Đã lưu: {fn}", fn=fn))
        except OSError as exc:
            QtWidgets.QMessageBox.critical(
                self, tr("Cài đặt quy tắc đặt tên"), tr("Không ghi được file:\n{e}", e=exc))

    # ------------------------------------------------------------------ cập nhật & kiểm tra trực tiếp
    def _on_cell_edited(self, item: QtWidgets.QTableWidgetItem):
        if self._loading:
            return
        if item.column() == COL_NOTE:
            canon = item.data(QtCore.Qt.UserRole)
            if canon and item.text().strip() != tr(canon).strip():
                item.setData(QtCore.Qt.UserRole, None)
        self._refresh_all()

    def _on_combo_changed(self):
        if self._loading:
            return
        self._refresh_all()

    def _on_tab_changed(self):
        is_mat = self.tabs.currentIndex() == TAB_MAT
        is_cost = self.tabs.currentIndex() in (TAB_COST, TAB_VIEW)       # 2 tab này không có bảng tên / vật liệu
        for w in self._probe_widgets:
            w.setVisible(not is_mat and not is_cost)
        for b in (self.btn_add, self.btn_del, self.btn_default, self.btn_import, self.btn_export):
            b.setVisible(not is_cost)          # tab Chi phí có nút riêng
        self.btn_up.setVisible(is_mat)
        self.btn_down.setVisible(is_mat)
        self._update_probe_placeholder()
        self._update_probe()
        self._refresh_validation()

    def _refresh_all(self):
        self._loading = True
        try:
            for r in range(self.t_layer.rowCount()):
                kw = self.t_layer.item(r, COL_KW).text() if self.t_layer.item(r, COL_KW) else ""
                cb = self.t_layer.cellWidget(r, COL_TYPE)
                kind = cb.currentData() if cb else "IGNORE"
                self.t_layer.item(r, COL_SYNTAX).setText(_layer_syntax_preview(kw, kind))
            for r in range(self.t_block.rowCount()):
                kw = self.t_block.item(r, COL_KW).text() if self.t_block.item(r, COL_KW) else ""
                cb = self.t_block.cellWidget(r, COL_TYPE)
                role = cb.currentData() if cb else "TREN"
                self.t_block.item(r, COL_SYNTAX).setText(_block_syntax_preview(kw, role))
        finally:
            self._loading = False
        self._refresh_validation()
        self._update_probe()

    def _refresh_validation(self, force_naming: bool = False) -> list[ValidationIssue]:
        if self.tabs.currentIndex() == TAB_MAT and not force_naming:
            self._refresh_mat_validation()
            return []
        cfg = self.build_config()
        issues = validate_config(cfg)
        bad_layer = {i.row for i in issues if i.tab == "layer"}
        bad_block = {i.row for i in issues if i.tab == "block"}

        self._loading = True
        try:
            for r in range(self.t_layer.rowCount()):
                it = self.t_layer.item(r, COL_KW)
                if it is not None:
                    it.setForeground(QtGui.QColor(theme.ERROR if r in bad_layer else theme.ACCENT_HOVER))
            for r in range(self.t_block.rowCount()):
                it = self.t_block.item(r, COL_KW)
                if it is not None:
                    it.setForeground(QtGui.QColor(theme.ERROR if r in bad_block else theme.ACCENT_HOVER))
        finally:
            self._loading = False

        if issues:
            lines = [i.message for i in issues[:4]]
            if len(issues) > 4:
                lines.append(tr("… và {n} lỗi khác.", n=len(issues) - 4))
            self.lbl_status.setText("\n".join(lines))
            theme.set_prop(self.lbl_status, tone="error", weight="bold")
        else:
            self.lbl_status.setText(tr(
                "✓ Bộ quy tắc hợp lệ ({a} từ khoá layer, {b} từ khoá block).",
                a=len(cfg.layer_rules), b=len(cfg.block_rules)))
            theme.set_prop(self.lbl_status, tone="success", weight="")
        return issues

    def probe_description(self, text: str) -> tuple[str, str]:
        """Dùng chính `parse_layer` / `parse_block_name` trên cấu hình đang sửa để mô tả kết quả nhận dạng.
        Trả về `(chuỗi_mô_tả, tone)`."""
        s = text.strip()
        if not s:
            return tr("Gõ thử 1 tên layer hoặc tên block vào ô bên trái để xem kết quả nhận dạng ngay."), "muted"
        comp = compile_config(self.build_config())
        if self.tabs.currentIndex() == 0:
            r = parse_layer(s, cfg=comp)
            if r.kind == "IGNORE":
                if is_explicit_ignore(s, cfg=comp):
                    return tr("Layer → Loại: {k} (khớp từ khoá bỏ qua đã khai báo)", k=tr(KINDS["IGNORE"])), "info"
                bn = parse_block_name(s, cfg=comp)
                if bn is not None:
                    return (tr("Layer → Bỏ qua  |  Nếu là Block → {b}", b=self._describe_block(bn)), "info")
                return tr("Layer → Loại: {k} (không khớp từ khoá gia công nào)", k=tr(KINDS["IGNORE"])), "warning"
            msg = tr("Layer → Loại: {k}  |  {desc}", k=tr(KINDS[r.kind]), desc=r.describe())
            if r.kind in ("PHOI", "F", "B", "VTOOL") and not r.depth:
                return msg + "  ⚠ " + tr("Thiếu số (chiều dày / độ sâu) ngay sau tên"), "warning"
            if r.kind == "VAT" and r.chamfer is None:
                return msg + "  ⚠ " + tr("Thiếu cỡ vát: viết VAT C<cỡ> (vd VAT C1)"), "warning"
            if r.notes:
                return msg + f"  ⚠ {r.notes[0]}", "warning"
            return msg, "success"

        # Tab Tên block
        if is_frame_block(s, cfg=comp):
            return tr("Block → Loại: {k}", k=tr(BLOCK_ROLES["LAPGHEP"])), "success"
        bn = parse_block_name(s, cfg=comp)
        if bn is not None:
            return tr("Block → {b}", b=self._describe_block(bn)), "success"
        r = parse_layer(s, cfg=comp)
        if r.kind != "IGNORE":
            return (tr("Block → Không đọc được vị trí lắp  |  Nếu là Layer → {k} ({desc})",
                       k=tr(KINDS[r.kind]), desc=r.describe()), "warning")
        return tr("Block → Không đọc được (cần dạng <Mã>_BASE, <Mã>_Z<chiều cao> hoặc <Mã>_CHOT_<chiều cao>)"), "warning"

    @staticmethod
    def _describe_block(bn) -> str:
        if bn.pos == "LAP":
            return tr("Mã: {c} · Cao so với mặt tấm nền: {g} mm", c=bn.code, g=fmt(bn.gap))
        role_txt = tr(BLOCK_ROLES[bn.pos])
        if bn.pos == "BASE":
            return tr("Mã: {c} · Vị trí: {r}", c=bn.code, r=role_txt)
        if bn.pos == "CHOT":
            return tr("Mã: {c} · Vị trí: {r} · Cao so với mặt tấm nền: {g} mm", c=bn.code, r=role_txt, g=fmt(bn.gap))
        return tr("Mã: {c} · Vị trí: {r} (cấp {lv}) · Cao so với mặt tấm nền: {g} mm",
                  c=bn.code, r=role_txt, lv=bn.level, g=fmt(bn.gap))

    def _update_probe(self):
        msg, tone = self.probe_description(self.probe_edit.text())
        self.lbl_probe_out.setText(msg)
        theme.set_prop(self.lbl_probe_out, tone=tone)

    def _update_probe_placeholder(self):
        if self.tabs.currentIndex() == 0:
            self.probe_edit.setPlaceholderText(
                tr("Ví dụ: PHOI 6, F1.5+1.0--2.5, VAT C1 BOT, THR…"))
        else:
            self.probe_edit.setPlaceholderText(
                tr("Ví dụ: A01_BASE, KTD02_Tren1_5, P1_CHOT_-1.5, lapghep…"))

    def _focus_issue(self, issue: ValidationIssue):
        idx = 0 if issue.tab == "layer" else 1
        self.tabs.setCurrentIndex(idx)
        t = self.t_layer if idx == 0 else self.t_block
        if 0 <= issue.row < t.rowCount():
            t.selectRow(issue.row)
            t.scrollToItem(t.item(issue.row, COL_KW))

    def try_save(self, interactive: bool = True) -> bool:
        """Kiểm tra lỗi rồi lưu quy tắc tên (`~/.jig2d3d/quy_tac_ten.json`) và vật liệu (`vat_lieu.json`).
        Có lỗi nặng ở bên nào thì chặn lưu cả hai và trả về False."""
        mat_errs = mt.validate_config(self.build_material_config())
        if mat_errs:
            self.tabs.setCurrentIndex(TAB_MAT)
            self._refresh_mat_validation()
            self._focus_mat_row(mat_errs[0][0])
            if interactive:
                QtWidgets.QMessageBox.warning(
                    self, tr("Cài đặt"),
                    tr("Không thể lưu vì còn lỗi trong bảng vật liệu:\n\n{errs}",
                       errs="\n".join(m for _, m in mat_errs[:8])))
            return False
        issues = self._refresh_validation(force_naming=True)
        if issues:
            self._focus_issue(issues[0])
            if interactive:
                QtWidgets.QMessageBox.warning(
                    self, tr("Cài đặt quy tắc đặt tên"),
                    tr("Không thể lưu vì còn lỗi trong bảng quy tắc:\n\n{errs}",
                       errs="\n".join(i.message for i in issues[:8])))
            return False
        cost_cfg, cost_errs = self.build_cost_config()
        book, book_errs = self.cost_tab.build()
        if cost_errs or book_errs:
            self.tabs.setCurrentIndex(TAB_MAT if cost_errs else TAB_COST)
            if interactive:
                QtWidgets.QMessageBox.warning(self, tr("Cài đặt"), tr(
                    "Không thể lưu vì còn lỗi ở phần chi phí:\n\n{errs}", errs="\n".join((cost_errs + book_errs)[:8])))
            return False
        only_view = (self.view_tab.changed and self.build_config() == self._opened[0]
                     and self.build_material_config() == self._opened[1])
        self.view_tab.save()
        try:
            if self._unread:
                raise safe_file.NotReadYet(self._unread)
            save_config(self.build_config())
            mt.save_config(self.build_material_config())
            cost_mod.save_config(cost_cfg)
            book.save()
        except OSError as e:
            if interactive:
                QtWidgets.QMessageBox.warning(self, tr("Cài đặt"), tr("Không lưu được: {e}", e=why(e)))
            return False
        if self._on_saved is not None and not only_view:       # chỉ đổi màu nền / PDF: khối 3D đang xem giữ nguyên
            self._on_saved()
        return True

    def _on_save_clicked(self):
        if self.try_save(interactive=True):
            self.accept()

    def retranslate(self):
        self.setWindowTitle(tr("Cài đặt"))
        self.lbl_intro.setText(tr(
            "Chỉ cần gõ từ khoá nhận dạng (không phân biệt chữ hoa/thường, có dấu hay không dấu). "
            "Cú pháp đọc số độ sâu, cỡ vát C, cấp lắp và số chiều cao được giữ cố định để đảm bảo an toàn."
        ))
        self.btn_add.setText(tr("Thêm dòng"))
        self.btn_del.setText(tr("Xoá dòng"))
        self.btn_default.setText(tr("Khôi phục mặc định"))
        self.btn_import.setText(tr("Nạp từ file…"))
        self.btn_export.setText(tr("Xuất ra file…"))
        self.tabs.setTabText(0, tr("Tên layer"))
        self.tabs.setTabText(1, tr("Tên block"))
        self.tabs.setTabText(2, tr("Vật liệu"))
        self.tabs.setTabText(3, tr("Chi phí"))
        self.tabs.setTabText(TAB_VIEW, tr("Hiển thị / PDF"))
        self.cost_tab.retranslate()
        self.view_tab.retranslate()
        self.btn_up.setText(tr("Lên"))
        self.btn_down.setText(tr("Xuống"))
        self.lbl_mat_hint.setText(tr(
            "Khối lượng riêng tính bằng g/cm³ (nhôm 2.70, thép 7.85). Bấm ô màu để chọn màu 3D. "
            "Tích cột Mặc định cho vật liệu dùng khi linh kiện chưa chọn. "
            "Xoá vật liệu đang dùng trong bản vẽ lắp ghép cũ thì linh kiện đó tự chuyển về vật liệu mặc định.") + " " + tr(
            "Đơn giá (đ/kg) và lượng dư dùng để tính chi phí: phôi thô = (dài + dư dài) × (rộng + dư rộng) × dày."))
        self.t_mat.setHorizontalHeaderLabels([
            tr("Tên vật liệu"), tr("Tên tiếng Trung"), tr("Xử lý bề mặt"), tr("Khối lượng riêng (g/cm³)"),
            tr("Đơn giá (đ/kg)"), tr("Dư dài (mm)"), tr("Dư rộng (mm)"), tr("Màu 3D"), tr("Mặc định"), tr("Ghi chú"),
        ])
        self.lbl_block_gap.setText(tr(
            "Quy tắc đọc số chiều cao (cố định): số mm cuối tên block sau dấu '_' là mặt trên linh kiện so với "
            "mặt trên tấm nền (số âm = chìm xuống; dùng dấu chấm thập phân; Tấm nền không cần ghi)."
        ))
        self.t_layer.setHorizontalHeaderLabels([
            tr("Từ khoá nhận dạng"), tr("Loại"), tr("Cách viết mẫu"), tr("Ghi chú"),
        ])
        self.t_block.setHorizontalHeaderLabels([
            tr("Từ khoá nhận dạng"), tr("Vị trí / Loại"), tr("Cách viết mẫu"), tr("Ghi chú"),
        ])
        self._loading = True
        try:
            for r in range(self.t_layer.rowCount()):
                cb = self.t_layer.cellWidget(r, COL_TYPE)
                for i in range(cb.count()):
                    cb.setItemText(i, tr(LAYER_KINDS[cb.itemData(i)]))
                it_n = self.t_layer.item(r, COL_NOTE)
                canon = it_n.data(QtCore.Qt.UserRole) if it_n else None
                if canon:
                    it_n.setText(tr(canon))
            for r in range(self.t_block.rowCount()):
                cb = self.t_block.cellWidget(r, COL_TYPE)
                for i in range(cb.count()):
                    cb.setItemText(i, tr(BLOCK_ROLES[cb.itemData(i)]))
                it_n = self.t_block.item(r, COL_NOTE)
                canon = it_n.data(QtCore.Qt.UserRole) if it_n else None
                if canon:
                    it_n.setText(tr(canon))
        finally:
            self._loading = False
        self.lbl_probe.setText(tr("Thử tên:"))
        self._update_probe_placeholder()
        self.btn_save.setText(tr("Lưu"))
        self.btn_cancel.setText(tr("Huỷ"))
        self._refresh_all()
        self._fit_columns()
        self._fit_mat_columns()

    # ------------------------------------------------------------------ tab Vật liệu (GD19)
    def _make_mat_table(self) -> QtWidgets.QTableWidget:
        t = QtWidgets.QTableWidget(0, MCOL_NOTE + 1)
        t.verticalHeader().setVisible(True)
        t.verticalHeader().setDefaultSectionSize(32)
        t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        t.setEditTriggers(
            QtWidgets.QAbstractItemView.DoubleClicked
            | QtWidgets.QAbstractItemView.EditKeyPressed
            | QtWidgets.QAbstractItemView.SelectedClicked
        )
        t.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        hh = t.horizontalHeader()
        for c in (MCOL_NAME, MCOL_ZH, MCOL_FINISH, MCOL_DENS, MCOL_COLOR, MCOL_DEF) + MCOL_COST:
            hh.setSectionResizeMode(c, QtWidgets.QHeaderView.Interactive)
        hh.setSectionResizeMode(MCOL_NOTE, QtWidgets.QHeaderView.Stretch)
        t.itemChanged.connect(self._on_mat_edited)
        return t

    def _fit_mat_columns(self):
        fm = self.t_mat.fontMetrics()
        self.t_mat.setColumnWidth(MCOL_NAME, 210)
        self.t_mat.setColumnWidth(MCOL_ZH, 160)
        self.t_mat.setColumnWidth(MCOL_FINISH, 150)
        self.t_mat.setColumnWidth(MCOL_DENS, max(170, fm.horizontalAdvance(tr("Khối lượng riêng (g/cm³)")) + 30))
        self.t_mat.setColumnWidth(MCOL_COLOR, 150)
        self.t_mat.setColumnWidth(MCOL_DEF, max(90, fm.horizontalAdvance(tr("Mặc định")) + 30))
        self.t_mat.setColumnWidth(MCOL_PRICE, max(120, fm.horizontalAdvance(tr("Đơn giá (đ/kg)")) + 30))
        for c, key in ((MCOL_ADDL, "Dư dài (mm)"), (MCOL_ADDW, "Dư rộng (mm)")):
            self.t_mat.setColumnWidth(c, max(90, fm.horizontalAdvance(tr(key)) + 30))

    @staticmethod
    def _color_icon(hexcolor: str) -> QtGui.QIcon:
        pm = QtGui.QPixmap(28, 14)
        c = QtGui.QColor(hexcolor)
        pm.fill(c if c.isValid() else QtGui.QColor(theme.BORDER))
        return QtGui.QIcon(pm)

    def load_materials_into_table(self, cfg: mt.MaterialConfig):
        self._loading = True
        try:
            self.t_mat.setRowCount(0)
            dflt = cfg.default.strip().casefold()
            for m in cfg.materials:
                self._append_mat_row(m.name, m.density, m.color, m.name.strip().casefold() == dflt, m.note, m.zh, m.finish)
        finally:
            self._loading = False
        self._refresh_mat_validation()

    def _append_mat_row(self, name: str, density: float, color: str, is_default: bool, note: str,
                        zh: str = "", finish: str = "") -> int:
        r = self.t_mat.rowCount()
        self.t_mat.insertRow(r)
        self.t_mat.setItem(r, MCOL_NAME, QtWidgets.QTableWidgetItem(name))
        self.t_mat.setItem(r, MCOL_ZH, QtWidgets.QTableWidgetItem(zh))
        self.t_mat.setItem(r, MCOL_FINISH, QtWidgets.QTableWidgetItem(finish))
        it_d = QtWidgets.QTableWidgetItem(f"{density:g}")
        it_d.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.t_mat.setItem(r, MCOL_DENS, it_d)
        btn = QtWidgets.QPushButton(color)
        btn.setIcon(self._color_icon(color))
        btn.setProperty("hex", color)
        btn.setAutoDefault(False)
        btn.clicked.connect(lambda _=False, b=btn: self._pick_color(b))
        self.t_mat.setCellWidget(r, MCOL_COLOR, btn)
        it_f = QtWidgets.QTableWidgetItem()
        it_f.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable | QtCore.Qt.ItemIsUserCheckable)
        it_f.setCheckState(QtCore.Qt.Checked if is_default else QtCore.Qt.Unchecked)
        it_f.setTextAlignment(QtCore.Qt.AlignCenter)
        self.t_mat.setItem(r, MCOL_DEF, it_f)
        self.t_mat.setItem(r, MCOL_NOTE, QtWidgets.QTableWidgetItem(note))
        mc = self._cost_cfg.mat(name)
        for c, val in ((MCOL_PRICE, f"{round(mc.price_kg):,}".replace(",", ".")), (MCOL_ADDL, f"{mc.add_len:g}"),
                       (MCOL_ADDW, f"{mc.add_wid:g}")):
            it = QtWidgets.QTableWidgetItem(val)
            it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            self.t_mat.setItem(r, c, it)
        return r

    def build_cost_config(self) -> tuple[cost_mod.CostConfig, list[str]]:
        """Cấu hình chi phí theo bảng vật liệu (cột đơn giá, lượng dư) + đơn giá giờ máy của tab Chi phí."""
        cfg = cost_mod.load_config()          # giữ tỷ giá đã lấy
        cfg.hour_rate = self.cost_tab.hour.value()
        cfg.materials = {}
        errs = []
        for r in range(self.t_mat.rowCount()):
            name = (self.t_mat.item(r, MCOL_NAME).text() if self.t_mat.item(r, MCOL_NAME) else "").strip()
            if not name:
                continue
            vals = []
            for c in MCOL_COST:
                raw = self.t_mat.item(r, c).text() if self.t_mat.item(r, c) else ""
                v = cost_mod.parse_money(raw) if c == MCOL_PRICE else _mm(raw)
                if v is None or v < 0:
                    errs.append(tr("Vật liệu '{n}': '{v}' không phải số hợp lệ (≥ 0).", n=name, v=raw))
                    v = 0.0
                vals.append(v)
            cfg.materials[name.casefold()] = cost_mod.MatCost(*vals)
        return cfg, errs

    def _pick_color(self, btn: QtWidgets.QPushButton):
        c = QtWidgets.QColorDialog.getColor(
            QtGui.QColor(btn.property("hex")), self, tr("Chọn màu 3D"))
        if c.isValid():
            self.set_material_color(btn, c.name())

    def set_material_color(self, btn: QtWidgets.QPushButton, hexcolor: str):
        btn.setProperty("hex", hexcolor)
        btn.setText(hexcolor)
        btn.setIcon(self._color_icon(hexcolor))
        self._refresh_mat_validation()

    def build_material_config(self) -> mt.MaterialConfig:
        mats: list[mt.Material] = []
        default = ""
        for r in range(self.t_mat.rowCount()):
            name = (self.t_mat.item(r, MCOL_NAME).text() if self.t_mat.item(r, MCOL_NAME) else "").strip()
            try:
                dens = float((self.t_mat.item(r, MCOL_DENS).text() or "0").strip().replace(",", "."))
            except ValueError:
                dens = 0.0
            btn = self.t_mat.cellWidget(r, MCOL_COLOR)
            color = str(btn.property("hex")) if btn is not None else mt.FALLBACK_COLOR
            note = (self.t_mat.item(r, MCOL_NOTE).text() if self.t_mat.item(r, MCOL_NOTE) else "").strip()
            zh = (self.t_mat.item(r, MCOL_ZH).text() if self.t_mat.item(r, MCOL_ZH) else "").strip()
            finish = (self.t_mat.item(r, MCOL_FINISH).text() if self.t_mat.item(r, MCOL_FINISH) else "").strip()
            mats.append(mt.Material(name, dens, color, note, zh, finish))
            if self.t_mat.item(r, MCOL_DEF).checkState() == QtCore.Qt.Checked and not default:
                default = name
        if not default and mats:
            default = mats[0].name
        return mt.MaterialConfig(mats, default)

    def _on_mat_edited(self, item: QtWidgets.QTableWidgetItem):
        if self._loading:
            return
        if item.column() == MCOL_DEF and item.checkState() == QtCore.Qt.Checked:
            self._loading = True        # chỉ 1 vật liệu mặc định
            try:
                for r in range(self.t_mat.rowCount()):
                    other = self.t_mat.item(r, MCOL_DEF)
                    if other is not item:
                        other.setCheckState(QtCore.Qt.Unchecked)
            finally:
                self._loading = False
        elif item.column() == MCOL_DEF:
            self._loading = True        # bỏ tích hết -> giữ nguyên dòng này là mặc định
            try:
                item.setCheckState(QtCore.Qt.Checked)
            finally:
                self._loading = False
        self._refresh_mat_validation()

    def _refresh_mat_validation(self) -> list[tuple[int, str]]:
        cfg = self.build_material_config()
        errs = mt.validate_config(cfg)
        bad = {i for i, _ in errs}
        self._loading = True
        try:
            for r in range(self.t_mat.rowCount()):
                for c in (MCOL_NAME, MCOL_DENS):
                    it = self.t_mat.item(r, c)
                    if it is not None:
                        it.setForeground(QtGui.QColor(theme.ERROR if r in bad else theme.TEXT))
        finally:
            self._loading = False
        if self.tabs.currentIndex() != TAB_MAT:
            return errs
        if errs:
            lines = [m for _, m in errs[:4]]
            if len(errs) > 4:
                lines.append(tr("… và {n} lỗi khác.", n=len(errs) - 4))
            self.lbl_status.setText("\n".join(lines))
            theme.set_prop(self.lbl_status, tone="error", weight="bold")
        else:
            self.lbl_status.setText(tr("✓ Danh sách vật liệu hợp lệ ({n} vật liệu).", n=len(cfg.materials)))
            theme.set_prop(self.lbl_status, tone="success", weight="")
        return errs

    def _focus_mat_row(self, row: int):
        if 0 <= row < self.t_mat.rowCount():
            self.t_mat.selectRow(row)
            self.t_mat.scrollToItem(self.t_mat.item(row, MCOL_NAME))

    def add_material(self) -> int:
        self._loading = True
        try:
            r = self._append_mat_row("", 1.0, mt.FALLBACK_COLOR, self.t_mat.rowCount() == 0, "")
        finally:
            self._loading = False
        self._refresh_mat_validation()
        self.t_mat.selectRow(r)
        self.t_mat.scrollToItem(self.t_mat.item(r, MCOL_NAME))
        self.t_mat.editItem(self.t_mat.item(r, MCOL_NAME))
        return r

    def remove_material(self):
        rows = sorted({i.row() for i in self.t_mat.selectedIndexes()}, reverse=True)
        if not rows and self.t_mat.currentRow() >= 0:
            rows = [self.t_mat.currentRow()]
        if not rows:
            return
        was_default = any(self.t_mat.item(r, MCOL_DEF).checkState() == QtCore.Qt.Checked for r in rows)
        self._loading = True
        try:
            for r in rows:
                self.t_mat.removeRow(r)
            if was_default and self.t_mat.rowCount():     # xoá vật liệu mặc định -> dòng đầu thành mặc định
                self.t_mat.item(0, MCOL_DEF).setCheckState(QtCore.Qt.Checked)
        finally:
            self._loading = False
        self._refresh_mat_validation()

    def move_material(self, delta: int):
        r = self.t_mat.currentRow()
        r2 = r + delta
        if r < 0 or not (0 <= r2 < self.t_mat.rowCount()):
            return
        cfg = self.build_material_config()
        self._cost_cfg, _ = self.build_cost_config()        # giữ đơn giá / lượng dư đang sửa khi dựng lại bảng
        cfg.materials[r], cfg.materials[r2] = cfg.materials[r2], cfg.materials[r]
        self.load_materials_into_table(cfg)
        self.t_mat.selectRow(r2)

    def restore_material_defaults(self, confirm: bool = False):
        if confirm:
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle(tr("Cài đặt"))
            box.setIcon(QtWidgets.QMessageBox.Question)
            box.setText(tr("Khôi phục danh sách vật liệu về mặc định ban đầu?"))
            yes = box.addButton(tr("Có"), QtWidgets.QMessageBox.YesRole)
            box.addButton(tr("Không"), QtWidgets.QMessageBox.NoRole)
            box.exec()
            if box.clickedButton() is not yes:
                return
        self.load_materials_into_table(mt.default_config())

    def import_materials_from_path(self, path: str) -> str:
        cfg, warn = mt.load_from_file(path, warn_if_missing=True)
        if warn:
            return warn
        self.load_materials_into_table(cfg)
        return ""

    def _import_materials_dialog(self):
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Nạp danh sách vật liệu từ file"), "", "JSON (*.json)")
        if not fn:
            return
        warn = self.import_materials_from_path(fn)
        if warn:
            QtWidgets.QMessageBox.warning(self, tr("Cài đặt"), warn)

    def _export_materials_dialog(self):
        cfg = self.build_material_config()
        errs = mt.validate_config(cfg)
        if errs:
            self._focus_mat_row(errs[0][0])
            QtWidgets.QMessageBox.warning(
                self, tr("Cài đặt"),
                tr("Chưa thể xuất file vì còn lỗi trong bảng vật liệu:\n\n{errs}",
                   errs="\n".join(m for _, m in errs[:8])))
            return
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, tr("Xuất danh sách vật liệu ra file"),
            os.path.join(os.path.expanduser("~"), "vat_lieu.json"), "JSON (*.json)")
        if not fn:
            return
        try:
            mt.export_to_file(cfg, fn)
            QtWidgets.QMessageBox.information(self, tr("Cài đặt"), tr("Đã lưu: {fn}", fn=fn))
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, tr("Cài đặt"), tr("Không ghi được file:\n{e}", e=exc))
