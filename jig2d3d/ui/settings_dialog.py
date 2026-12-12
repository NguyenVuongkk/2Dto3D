"""Hộp thoại Cài đặt quy tắc đặt tên layer và tên block (GD18).

Thiết kế cho người dùng không biết lập trình: bảng bấm-sửa trực tiếp (Từ khoá | Loại | Cách viết mẫu | Ghi chú),
không dùng biểu thức regex; ô "Thử tên" kiểm tra trực tiếp bằng chính `parse_layer` / `parse_block_name`;
hỗ trợ Thêm dòng, Xoá dòng, Khôi phục mặc định, Xuất ra file và Nạp từ file.
"""
from __future__ import annotations

import os

from PySide6 import QtCore, QtGui, QtWidgets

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
from ..i18n import tr
from . import theme

COL_KW, COL_TYPE, COL_SYNTAX, COL_NOTE = range(4)

_DEFAULT_NOTES = (
    {r.note.strip() for r in default_config().layer_rules if r.note.strip()}
    | {r.note.strip() for r in default_config().block_rules if r.note.strip()}
)


class _NoWheelCombo(QtWidgets.QComboBox):
    """Ô chọn loại trong bảng: bỏ qua con lăn chuột để cuộn bảng không vô tình đổi loại."""

    def wheelEvent(self, e):
        e.ignore()


def _layer_syntax_preview(kw: str, kind: str) -> str:
    k = kw.strip() or "?"
    if kind == "PHOI":
        return tr("{k} <dày>  (vd: {k} 6)", k=k)
    if kind == "F":
        return tr("{k}<sâu>  (vd: {k}1.2, {k}3 VIEN)", k=k)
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
        return tr("<Mã>_{k}<cấp>_<khe>  (vd: A02_{k}1_0)", k=k)
    if role == "DUOI":
        return tr("<Mã>_{k}<cấp>_<khe>  (vd: A05_{k}1_0)", k=k)
    if role == "CHOT":
        return tr("<Mã>_{k}_<khe>  (vd: P1_{k}_5)", k=k)
    return kw.strip() or "?"


class NamingSettingsDialog(QtWidgets.QDialog):
    """Hộp thoại chỉnh sửa quy tắc đặt tên layer (tab 1) và tên block (tab 2)."""

    def __init__(self, parent=None, on_saved=None, initial_config: NamingConfig | None = None):
        super().__init__(parent)
        self.setWindowFlag(QtCore.Qt.WindowMaximizeButtonHint)
        self.resize(1020, 680)
        self._on_saved = on_saved
        self._loading = False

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
        for b in (self.btn_add, self.btn_del, self.btn_default, self.btn_import, self.btn_export):
            b.setAutoDefault(False)
            b.setDefault(False)
        self.btn_add.clicked.connect(self.add_row)
        self.btn_del.clicked.connect(self.remove_selected_rows)
        self.btn_default.clicked.connect(lambda: self.restore_defaults(confirm=True))
        self.btn_import.clicked.connect(self._import_dialog)
        self.btn_export.clicked.connect(self._export_dialog)
        bar.addWidget(self.btn_add)
        bar.addWidget(self.btn_del)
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

        self.tabs.addTab(w_layer, "")
        self.tabs.addTab(w_block, "")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self.tabs, 1)

        # ---- Ô "Thử tên" trực tiếp bằng hàm parse thật
        probe_row = QtWidgets.QHBoxLayout()
        probe_row.setSpacing(8)
        self.lbl_probe = QtWidgets.QLabel()
        theme.set_prop(self.lbl_probe, role="heading")
        self.probe_edit = QtWidgets.QLineEdit()
        self.probe_edit.setClearButtonEnabled(True)
        self.probe_edit.textChanged.connect(self._update_probe)
        probe_row.addWidget(self.lbl_probe)
        probe_row.addWidget(self.probe_edit, 2)
        self.lbl_probe_out = QtWidgets.QLabel()
        self.lbl_probe_out.setWordWrap(True)
        self.lbl_probe_out.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        probe_row.addWidget(self.lbl_probe_out, 3)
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

        self.load_config_into_tables(initial_config if initial_config is not None else get_config())
        self.retranslate()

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

        cb = _NoWheelCombo()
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

        cb = _NoWheelCombo()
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
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, tr("Nạp quy tắc tên từ file"), "", "JSON (*.json)")
        if not fn:
            return
        warn = self.import_from_path(fn)
        if warn:
            QtWidgets.QMessageBox.warning(self, tr("Cài đặt quy tắc đặt tên"), warn)

    def _export_dialog(self):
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
        self._update_probe_placeholder()
        self._update_probe()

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

    def _refresh_validation(self) -> list[ValidationIssue]:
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
        return tr("Block → Không đọc được (cần dạng <Mã>_BASE hoặc <Mã>_<VịTrí>[<cấp>]_<khe hở>)"), "warning"

    @staticmethod
    def _describe_block(bn) -> str:
        role_txt = tr(BLOCK_ROLES[bn.pos])
        if bn.pos == "BASE":
            return tr("Mã: {c} · Vị trí: {r} · Khe hở: 0 mm", c=bn.code, r=role_txt)
        if bn.pos == "CHOT":
            return tr("Mã: {c} · Vị trí: {r} · Khe hở: {g} mm", c=bn.code, r=role_txt, g=fmt(bn.gap))
        return tr("Mã: {c} · Vị trí: {r} (cấp {lv}) · Khe hở: {g} mm",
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
                tr("Ví dụ: A01_BASE, KTD02_Tren1_0, P1_CHOT_-1.5, lapghep…"))

    def _focus_issue(self, issue: ValidationIssue):
        idx = 0 if issue.tab == "layer" else 1
        self.tabs.setCurrentIndex(idx)
        t = self.t_layer if idx == 0 else self.t_block
        if 0 <= issue.row < t.rowCount():
            t.selectRow(issue.row)
            t.scrollToItem(t.item(issue.row, COL_KW))

    def try_save(self, interactive: bool = True) -> bool:
        """Kiểm tra lỗi và lưu vào `~/.jig2d3d/quy_tac_ten.json`. Có lỗi nặng thì chặn lưu và trả về False."""
        issues = self._refresh_validation()
        if issues:
            self._focus_issue(issues[0])
            if interactive:
                QtWidgets.QMessageBox.warning(
                    self, tr("Cài đặt quy tắc đặt tên"),
                    tr("Không thể lưu vì còn lỗi trong bảng quy tắc:\n\n{errs}",
                       errs="\n".join(i.message for i in issues[:8])))
            return False
        save_config(self.build_config())
        if self._on_saved is not None:
            self._on_saved()
        return True

    def _on_save_clicked(self):
        if self.try_save(interactive=True):
            self.accept()

    def retranslate(self):
        self.setWindowTitle(tr("Cài đặt quy tắc đặt tên"))
        self.lbl_intro.setText(tr(
            "Chỉ cần gõ từ khoá nhận dạng (không phân biệt chữ hoa/thường, có dấu hay không dấu). "
            "Cú pháp đọc số độ sâu, cỡ vát C, cấp lắp và số khe hở được giữ cố định để đảm bảo an toàn."
        ))
        self.btn_add.setText(tr("Thêm dòng"))
        self.btn_del.setText(tr("Xoá dòng"))
        self.btn_default.setText(tr("Khôi phục mặc định"))
        self.btn_import.setText(tr("Nạp từ file…"))
        self.btn_export.setText(tr("Xuất ra file…"))
        self.tabs.setTabText(0, tr("Tên layer"))
        self.tabs.setTabText(1, tr("Tên block"))
        self.lbl_block_gap.setText(tr(
            "Quy tắc đọc số khe hở (cố định): ghi số mm ở cuối tên block sau dấu '_' "
            "(dùng dấu chấm thập phân, hỗ trợ cả số âm như _-0.5; Tấm nền không cần ghi khe hở)."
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
