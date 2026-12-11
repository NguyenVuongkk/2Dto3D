"""Hộp thoại báo giá nhanh pallet hàn sóng (từ kích thước PCB + file pick & place, chưa cần bản vẽ jig)."""
from __future__ import annotations

import os

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.quote import (Quote, QuoteInput, export_csv, load_params, quote, quote_from_model,
                          read_pnp, save_default_params)
from ..i18n import tr
from . import theme


def money(v: float) -> str:
    return f"{v:,.0f}".replace(",", ".")


class QuoteDialog(QtWidgets.QDialog):
    def __init__(self, parent=None, settings: QtCore.QSettings | None = None,
                 model=None, solid_vol: float | None = None):
        super().__init__(parent)
        self.settings = settings
        self.model = model if (model is not None and model.plate is not None) else None
        self.solid_vol = solid_vol
        self.setWindowTitle(tr("Báo giá nhanh pallet hàn sóng"))
        self.resize(980, 680)
        self.comps = []
        self.q: Quote | None = None
        self.params = load_params()

        form = QtWidgets.QFormLayout()
        self.ck_dxf = None
        self.sp_kep_dxf = None
        if self.model is not None:
            rdxf = QtWidgets.QHBoxLayout()
            self.ck_dxf = QtWidgets.QCheckBox(
                tr("Tính trực tiếp từ bản vẽ DXF đang mở ({f})", f=os.path.basename(self.model.path)))
            self.ck_dxf.setChecked(True)
            theme.set_prop(self.ck_dxf, tone="success", weight="bold")
            self.ck_dxf.toggled.connect(self._toggle_mode)
            rdxf.addWidget(self.ck_dxf, 1)
            rdxf.addWidget(QtWidgets.QLabel(tr("Số kẹp giữ board")))
            self.sp_kep_dxf = QtWidgets.QSpinBox()
            self.sp_kep_dxf.setRange(0, 200)
            self.sp_kep_dxf.setValue(0)
            self.sp_kep_dxf.valueChanged.connect(self.recalc)
            rdxf.addWidget(self.sp_kep_dxf)
            form.addRow(rdxf)

        row = QtWidgets.QHBoxLayout()
        self.lbl_pnp = QtWidgets.QLabel(tr("Chưa chọn file (nhập tay số linh kiện)"))
        self.lbl_pnp.setWordWrap(True)
        f13 = QtGui.QFont("Segoe UI")
        f13.setPixelSize(13)
        fm = QtGui.QFontMetrics(f13)
        pnp_txt = tr("Chọn file pick & place…")
        self.btn_pnp = QtWidgets.QPushButton(pnp_txt.replace("&", "&&"))
        self.btn_pnp.setMinimumWidth(fm.horizontalAdvance(pnp_txt) + 36)
        self.btn_pnp.clicked.connect(self.open_pnp)
        clr_txt = tr("Bỏ file")
        self.btn_clr = QtWidgets.QPushButton(clr_txt)
        self.btn_clr.setMinimumWidth(fm.horizontalAdvance(clr_txt) + 32)
        self.btn_clr.clicked.connect(self.clear_pnp)
        row.addWidget(self.btn_pnp)
        row.addWidget(self.btn_clr)
        row.addWidget(self.lbl_pnp, 1)
        form.addRow(tr("Tọa độ linh kiện:"), row)

        def dsp(v, lo, hi, dec=1, suf=" mm"):
            s = QtWidgets.QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setValue(v)
            s.setSuffix(suf)
            s.valueChanged.connect(self.recalc)
            return s

        def isp(v, lo, hi, special=None):
            s = QtWidgets.QSpinBox()
            s.setRange(lo, hi)
            if special:
                s.setSpecialValueText(special)
            s.setValue(v)
            s.valueChanged.connect(self.recalc)
            return s
        self.sp_w = dsp(100, 5, 2000)
        self.sp_h = dsp(80, 5, 2000)
        self.sp_t = dsp(1.6, 0.2, 10, 2)
        r2 = QtWidgets.QHBoxLayout()
        for lb, w in ((tr("Dài"), self.sp_w), (tr("Rộng"), self.sp_h), (tr("Dày"), self.sp_t)):
            r2.addWidget(QtWidgets.QLabel(lb))
            r2.addWidget(w)
        form.addRow(tr("Kích thước PCB/panel:"), r2)
        self.sp_nb = isp(1, 1, 50)
        self.sp_qty = isp(1, 1, 10000)
        self.cb_mat = QtWidgets.QComboBox()
        self.cb_mat.addItems(list(self.params["vat_lieu"]))
        self.cb_mat.currentIndexChanged.connect(self.recalc)
        r3 = QtWidgets.QHBoxLayout()
        for lb, w in ((tr("Số board/pallet"), self.sp_nb), (tr("Số lượng pallet"), self.sp_qty),
                      (tr("Vật liệu"), self.cb_mat)):
            r3.addWidget(QtWidgets.QLabel(lb))
            r3.addWidget(w)
        form.addRow(r3)
        self.sp_tht = isp(-1, -1, 5000, tr("theo file"))
        self.sp_smd = isp(-1, -1, 5000, tr("theo file"))
        self.sp_hs = dsp(0, 0, 30, 1)
        self.sp_hs.setSpecialValueText(tr("mặc định"))
        r4 = QtWidgets.QHBoxLayout()
        for lb, w in ((tr("Số linh kiện THT"), self.sp_tht), (tr("Số SMD mặt dưới"), self.sp_smd),
                      (tr("Cao SMD dưới"), self.sp_hs)):
            r4.addWidget(QtWidgets.QLabel(lb))
            r4.addWidget(w)
        form.addRow(r4)
        self.ck_vat = QtWidgets.QCheckBox(tr("Vát dòng thiếc mặt dưới"))
        self.ck_vat.setChecked(True)
        self.ck_nap = QtWidgets.QCheckBox(tr("Có nắp đè linh kiện"))
        for c in (self.ck_vat, self.ck_nap):
            c.toggled.connect(self.recalc)
        r5 = QtWidgets.QHBoxLayout()
        r5.addWidget(self.ck_vat)
        r5.addWidget(self.ck_nap)
        r5.addStretch(1)
        form.addRow(r5)

        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([tr(s) for s in ("Hạng mục", "Số lượng", "Đơn vị", "Đơn giá",
                                                               "Thành tiền")])
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.lbl_total = QtWidgets.QLabel()
        theme.set_prop(self.lbl_total, role="title")
        self.lst = QtWidgets.QListWidget()
        self.lst.setMaximumHeight(92)

        btns = QtWidgets.QHBoxLayout()
        be = QtWidgets.QPushButton(tr("Sửa đơn giá…"))
        be.setToolTip(tr("Mở file đơn giá (JSON) của công ty, sửa xong bấm 'Nạp lại đơn giá'"))
        be.clicked.connect(self.edit_params)
        br = QtWidgets.QPushButton(tr("Nạp lại đơn giá"))
        br.clicked.connect(self.reload_params)
        bx = QtWidgets.QPushButton(tr("Xuất CSV (Excel)…"))
        bx.clicked.connect(self.export)
        bk = QtWidgets.QPushButton(tr("Đóng"))
        bk.clicked.connect(self.accept)
        for w in (be, br):
            btns.addWidget(w)
        btns.addStretch(1)
        btns.addWidget(bx)
        btns.addWidget(bk)

        lay = QtWidgets.QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.lbl_total)
        lay.addWidget(QtWidgets.QLabel(tr("Giả định / cảnh báo:")))
        lay.addWidget(self.lst)
        lay.addLayout(btns)
        self._pnp_widgets = (self.btn_pnp, self.btn_clr, self.sp_w, self.sp_h, self.sp_t,
                             self.sp_nb, self.sp_tht, self.sp_smd, self.sp_hs, self.ck_vat)
        self._toggle_mode()

    def _use_dxf(self) -> bool:
        return self.ck_dxf is not None and self.ck_dxf.isChecked()

    def _toggle_mode(self, *_):
        dxf_mode = self._use_dxf()
        for w in self._pnp_widgets:
            w.setEnabled(not dxf_mode)
        if self.sp_kep_dxf is not None:
            self.sp_kep_dxf.setEnabled(dxf_mode)
        self.recalc()

    # ------------------------------------------------------------------
    def _dir(self):
        return self.settings.value("last_dir", "") if self.settings else ""

    def open_pnp(self):
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Chọn file pick & place"), self._dir(),
                                                      "Pick & Place (*.csv *.txt *.pos *.mnt *.xy);;* (*)")
        if not fn:
            return
        try:
            self.comps = read_pnp(fn)
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), tr("Không đọc được file:\n{e}", e=tr(str(e))))
            return
        n_t = sum(c.tht for c in self.comps)
        n_b = sum(c.bottom and not c.tht for c in self.comps)
        self.lbl_pnp.setText(tr("{f}: {n} linh kiện ({t} THT, {b} SMD mặt dưới)",
                                f=os.path.basename(fn), n=len(self.comps), t=n_t, b=n_b))
        if self.comps:   # đề xuất kích thước board theo bề rộng vùng tọa độ linh kiện
            xs = [c.x for c in self.comps]
            ys = [c.y for c in self.comps]
            span_x = (max(xs) - min(xs)) + 10.0
            span_y = (max(ys) - min(ys)) + 10.0
            for sp, need in ((self.sp_w, span_x), (self.sp_h, span_y)):
                if sp.value() < need:
                    sp.blockSignals(True)
                    sp.setValue(need)
                    sp.blockSignals(False)
        self.recalc()

    def clear_pnp(self):
        self.comps = []
        self.lbl_pnp.setText(tr("Chưa chọn file (nhập tay số linh kiện)"))
        self.recalc()

    def edit_params(self):
        path = save_default_params()
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))

    def reload_params(self):
        try:
            self.params = load_params()
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), tr("File đơn giá bị lỗi:\n{e}", e=e))
            return
        cur = self.cb_mat.currentText()
        self.cb_mat.blockSignals(True)
        self.cb_mat.clear()
        self.cb_mat.addItems(list(self.params["vat_lieu"]))
        self.cb_mat.setCurrentIndex(max(0, self.cb_mat.findText(cur)))
        self.cb_mat.blockSignals(False)
        self.recalc()

    def recalc(self, *_):
        try:
            if self._use_dxf():
                qty = self.sp_qty.value()
                self.q = q = quote_from_model(
                    self.model, solid_vol=self.solid_vol, vat_lieu=self.cb_mat.currentText(),
                    so_luong=qty, so_kep=self.sp_kep_dxf.value() if self.sp_kep_dxf else 0,
                    co_nap=self.ck_nap.isChecked(), p=self.params)
            else:
                qi = QuoteInput(pcb_w=self.sp_w.value(), pcb_h=self.sp_h.value(), pcb_day=self.sp_t.value(),
                                so_board=self.sp_nb.value(), vat_lieu=self.cb_mat.currentText(),
                                so_luong=self.sp_qty.value(), comps=self.comps,
                                so_tht=None if self.sp_tht.value() < 0 else self.sp_tht.value(),
                                so_smd_duoi=None if self.sp_smd.value() < 0 else self.sp_smd.value(),
                                cao_smd_duoi=self.sp_hs.value() or None,
                                vat_dong_thiec=self.ck_vat.isChecked(), co_nap=self.ck_nap.isChecked())
                self.q = q = quote(qi, self.params)
        except Exception as e:
            self.q = None
            self.lbl_total.setText(tr("Lỗi tính giá: {e}", e=e))
            return
        self.table.setRowCount(len(q.lines))
        for i, ln in enumerate(q.lines):
            vals = [tr(ln.hang_muc), f"{ln.so_luong:g}", tr(ln.don_vi), money(ln.don_gia), money(ln.thanh_tien)]
            for j, v in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(v)
                if j:
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                self.table.setItem(i, j, it)
        cur = self.params.get("tien_te", "")
        self.lbl_total.setText(tr("Giá vốn {v} – Đơn giá bán {d} {c}/pallet – Tổng {n} pallet: {t} {c} "
                                  "(máy ≈ {m} phút/pallet)", v=money(q.gia_von), d=money(q.don_gia),
                                  c=cur, n=q.inp.so_luong, t=money(q.tong), m=f"{q.phut_may:.0f}"))
        self.lst.clear()
        for s in q.gia_dinh:
            self.lst.addItem(tr(s))

    def export(self):
        if not self.q:
            return
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, tr("Lưu báo giá"),
                                                      os.path.join(self._dir(), "bao_gia_pallet.csv"), "CSV (*.csv)")
        if not fn:
            return
        try:
            export_csv(self.q, fn)
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), tr("Không ghi được file:\n{e}", e=e))
            return
        QtWidgets.QMessageBox.information(self, self.windowTitle(), tr("Đã lưu: {fn}", fn=fn))
