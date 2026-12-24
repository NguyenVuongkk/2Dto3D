"""Kiểm tra chi phí 1 bộ jig (core/cost.py): bảng từng linh kiện, nhập tay thời gian / giá mua, xuất PDF.

2 nút ở màn hình lắp ghép (asm_panel.AssemblyView): 'Nhập thời gian gia công' (file JSON của phần mềm gia công)
và 'Kiểm tra chi phí' (mở hộp thoại này)."""
from __future__ import annotations

import os
import re
import traceback
from datetime import datetime

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import cost
from ..core.materials import material_label
from ..core.safe_file import why
from ..i18n import tr
from . import pdf_style, theme

(C_NAME, C_KIND, C_QTY, C_MAT, C_BLANK, C_KG, C_MATC, C_TIME, C_MACH, C_BUY, C_TOTAL, C_NOTE) = range(12)
HEADERS = ("Linh kiện", "Loại", "SL / bộ", "Vật liệu", "Phôi thô (mm)", "Khối lượng phôi (kg)", "Tiền vật liệu / cái",
           "Thời gian / cái", "Tiền gia công / cái", "Giá mua / cái", "Thành tiền", "Ghi chú")


def parse_minutes(text: str) -> float | None:
    """Thời gian nhập tay -> giây: '1:30' (phút:giây), '1h05:00', '2.5' / '2,5' (phút). Trống -> None."""
    s = text.strip().lower().replace(",", ".")
    if not s or s in ("—", "-"):
        return None
    m = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(\d+(?:\.\d+)?)(?::(\d+(?:\.\d+)?))?", s.replace(" ", ""))
    if not m:
        raise ValueError(s)
    h, mi, se = (float(g) if g else 0.0 for g in m.groups())
    return h * 3600 + mi * 60 + se


def kind_text(r: cost.CostRow) -> str:
    return tr("Gia công") if r.kind == "gia_cong" else tr("Mua")


def blank_text(r: cost.CostRow) -> str:
    return " × ".join(f"{round(v, 1):g}" for v in r.blank) if r.blank else ""


def time_text(r: cost.CostRow) -> str:
    if r.kind != "gia_cong":
        return ""
    t = cost.fmt_time(r.seconds)
    return t + (" " + tr("(tay)") if r.time_src == "tay" else "")


_rate_jobs: list = []         # luồng lấy tỷ giá chưa xong của hộp thoại đã đóng: giữ tới khi tự kết thúc


class RateJob(QtCore.QThread):
    done = QtCore.Signal(str)

    def __init__(self, cfg: cost.CostConfig):
        super().__init__()
        self.cfg = cfg

    def run(self):
        self.done.emit(cost.refresh_rate(self.cfg))


class CostDialog(QtWidgets.QDialog):
    def __init__(self, parent, asm, name: str):
        super().__init__(parent)
        self.setWindowFlag(QtCore.Qt.WindowMaximizeButtonHint)
        self.asm, self.name = asm, name
        self.setWindowTitle(tr("Chi phí bộ jig – {n}", n=name))
        self.resize(1500, 760)
        self.cfg = cost.load_config()
        self.book = cost.PriceBook.load()
        self.times = cost.load_drawing_times(asm)
        self.report: cost.CostReport | None = None
        self._filling = False
        self._rate_note = ""

        v = QtWidgets.QVBoxLayout(self)
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        v.addWidget(self.info)
        hint = QtWidgets.QLabel(tr(
            "Chi phí 1 bộ (không nhân số bộ). Bấm đúp ô 'Thời gian / cái' để nhập tay thời gian gia công (phút, "
            "hoặc phút:giây), ô 'Giá mua / cái' để nhập giá linh kiện mua – giá tự lưu vào kho, lần sau tự điền. "
            "Để trống = bỏ qua."))
        hint.setWordWrap(True)
        theme.set_prop(hint, role="muted")
        v.addWidget(hint)

        self.table = QtWidgets.QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels([tr(h) for h in HEADERS])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked
                                   | QtWidgets.QAbstractItemView.EditKeyPressed)
        self.table.horizontalHeader().setSectionResizeMode(C_NOTE, QtWidgets.QHeaderView.Stretch)
        self.table.itemChanged.connect(self._edited)
        v.addWidget(self.table, 1)

        self.totals = QtWidgets.QLabel()
        self.totals.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.totals.setStyleSheet("font-size: 15px;")
        v.addWidget(self.totals)

        foot = QtWidgets.QHBoxLayout()
        b_imp = QtWidgets.QPushButton(tr("Nhập thời gian gia công…"))
        b_imp.clicked.connect(self._import)
        b_set = QtWidgets.QPushButton(tr("Cài đặt giá…"))
        b_set.clicked.connect(self._settings)
        b_pdf = QtWidgets.QPushButton(tr("Xuất báo cáo PDF…"))
        theme.set_prop(b_pdf, primary="true")
        b_pdf.clicked.connect(self._pdf)
        b_close = QtWidgets.QPushButton(tr("Đóng"))
        b_close.clicked.connect(self.accept)
        for b in (b_imp, b_set, b_pdf, b_close):
            b.setAutoDefault(False)
        foot.addWidget(b_imp)
        foot.addWidget(b_set)
        foot.addStretch(1)
        foot.addWidget(b_pdf)
        foot.addWidget(b_close)
        v.addLayout(foot)

        self.refresh()
        self._job = None
        if cost.use_cny():                      # giao diện tiếng Trung: lấy tỷ giá mới ở luồng nền
            self._rate_note = tr("Đang lấy tỷ giá Vietcombank…")
            self._job = RateJob(self.cfg)
            self._job.done.connect(self._rate_done)
            self._job.start()
            self._show_info()

    # ------------------------------------------------------------------ dữ liệu
    def cny(self) -> bool:
        return cost.use_cny() and self.cfg.rate_cny > 0

    def money(self, vnd) -> str:
        return cost.money(vnd, self.cfg.rate_cny, self.cny())

    def _rate_done(self, err: str):
        self._rate_note = tr("Không lấy được tỷ giá mới ({e}), dùng tỷ giá lần trước.", e=err) if err else ""
        self.refresh()

    def refresh(self):
        self.report = cost.compute(self.asm, self.cfg, self.book, self.times)
        self._fill()
        self._show_info()

    def _show_info(self):
        parts = []
        if self.times.file:
            parts.append(tr("File thời gian: {f} (nhập lúc {t})", f=os.path.basename(self.times.file),
                            t=self.times.loaded_at))
        else:
            parts.append(tr("Chưa nhập file thời gian gia công."))
        parts.append(tr("Đơn giá giờ máy: {m}/h", m=self.money(self.cfg.hour_rate)))
        if cost.use_cny():
            if self.cfg.rate_cny > 0:
                parts.append(tr("Tỷ giá bán CNY Vietcombank: 1 ¥ = {r} đ ({t})",
                                r=f"{self.cfg.rate_cny:,.2f}", t=self.cfg.rate_time))
            else:
                parts.append(tr("Chưa có tỷ giá – đang hiện bằng VNĐ."))
            if self._rate_note:
                parts.append(self._rate_note)
        self.info.setText("   |   ".join(parts))

    def _fill(self):
        self._filling = True
        try:
            rows = self.report.rows
            self.table.setRowCount(len(rows))
            warn = QtGui.QColor(theme.ERROR)
            for i, r in enumerate(rows):
                mat = material_label(r.material) if r.material else ""
                vals = {
                    C_NAME: r.name, C_KIND: kind_text(r), C_QTY: str(r.qty), C_MAT: mat, C_BLANK: blank_text(r),
                    C_KG: f"{r.kg:.3f}" if r.kind == "gia_cong" else "",
                    C_MATC: self.money(r.mat_cost) if r.kind == "gia_cong" else "",
                    C_TIME: time_text(r),
                    C_MACH: self.money(r.mach_cost) if r.kind == "gia_cong" else "",
                    C_BUY: self.money(r.buy_cost) if r.kind == "mua" else "",
                    C_TOTAL: self.money(r.total), C_NOTE: " ".join(r.notes),
                }
                for c, text in vals.items():
                    it = QtWidgets.QTableWidgetItem(text)
                    editable = (c == C_TIME and r.kind == "gia_cong") or (c == C_BUY and r.kind == "mua")
                    flags = QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable
                    it.setFlags(flags | QtCore.Qt.ItemIsEditable if editable else flags)
                    if c in (C_QTY, C_KG, C_MATC, C_TIME, C_MACH, C_BUY, C_TOTAL):
                        it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                    if editable:
                        it.setToolTip(tr("Bấm đúp để nhập tay"))
                        f = it.font()
                        f.setUnderline(True)
                        it.setFont(f)
                    if c == C_NOTE and r.notes:
                        it.setForeground(warn)
                        it.setToolTip("\n".join(r.notes))
                    it.setData(QtCore.Qt.UserRole, i)
                    self.table.setItem(i, c, it)
            self.table.resizeColumnsToContents()
            self.table.horizontalHeader().setSectionResizeMode(C_NOTE, QtWidgets.QHeaderView.Stretch)
        finally:
            self._filling = False
        rep = self.report
        self.totals.setText(tr(
            "Vật liệu: <b>{a}</b> &nbsp;&nbsp; Gia công: <b>{b}</b> &nbsp;&nbsp; Linh kiện mua: <b>{c}</b> "
            "&nbsp;&nbsp;&nbsp; TỔNG 1 BỘ: <b>{t}</b>", a=self.money(rep.material), b=self.money(rep.machining),
            c=self.money(rep.bought), t=self.money(rep.total))
            + ("" if not rep.problems else "<br><span style='color:%s'>%s</span>" % (
                theme.ERROR, tr("{n} dòng thiếu dữ liệu (xem cột Ghi chú) – tổng chưa đủ.", n=len(rep.problems)))))

    def _edited(self, it: QtWidgets.QTableWidgetItem):
        if self._filling:
            return
        r = self.report.rows[it.data(QtCore.Qt.UserRole)]
        text = it.text()
        try:
            if it.column() == C_TIME:
                sec = parse_minutes(text)
                if sec is None:
                    self.times.manual.pop(r.key, None)
                else:
                    self.times.manual[r.key] = sec
                cost.save_drawing_times(self.asm, self.times)
            elif it.column() == C_BUY:
                val = cost.parse_money(text) if text.strip() else None
                if text.strip() and (val is None or val < 0):
                    raise ValueError(text)
                if val is None:
                    self.book.items.pop(r.key, None)
                else:
                    if self.cny():               # đang hiện bằng ¥ -> người dùng gõ ¥, kho lưu VNĐ
                        val *= self.cfg.rate_cny
                    old = self.book.get(r.key)
                    self.book.set(r.name, val, old.note if old else "", key=r.key)
                fresh = cost.PriceBook.load()     # không đè thay đổi trong Cài đặt đang mở song song
                if val is None:
                    fresh.items.pop(r.key, None)
                else:
                    fresh.items[r.key] = self.book.items[r.key]
                fresh.save()
                self.book = fresh
        except ValueError:
            QtWidgets.QMessageBox.warning(self, tr("Chi phí"), tr("'{v}' không phải số hợp lệ.", v=text))
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, tr("Chi phí"), tr("Không lưu được: {e}", e=why(e)))
        QtCore.QTimer.singleShot(0, self.refresh)

    # ------------------------------------------------------------------ nút
    def _import(self):
        if ask_import_times(self, self.asm):
            self.times = cost.load_drawing_times(self.asm)
            self.refresh()

    def _settings(self):
        from .settings_dialog import TAB_COST, NamingSettingsDialog
        dlg = NamingSettingsDialog(self)
        dlg.tabs.setCurrentIndex(TAB_COST)
        if dlg.exec():
            rate, when = self.cfg.rate_cny, self.cfg.rate_time
            self.cfg = cost.load_config()
            if self.cfg.rate_cny <= 0:
                self.cfg.rate_cny, self.cfg.rate_time = rate, when
            self.book = cost.PriceBook.load()
            self.refresh()

    def _pdf(self):
        st = QtCore.QSettings("jig2d3d", "jig2d3d")
        start = os.path.join(str(st.value("pdf_dir", "")), self.name + "_chiphi.pdf")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, tr("Xuất báo cáo PDF…"), start, "PDF (*.pdf)")
        if not path:
            return
        try:
            write_cost_pdf(path, self.name, self.report, self.cfg, self.times, self.cny(),
                           mono=not pdf_style.in_color())
        except Exception as e:
            traceback.print_exc()
            QtWidgets.QMessageBox.warning(self, "PDF", tr("Lỗi xuất PDF:\n{e}", e=str(e) or type(e).__name__))
            return
        st.setValue("pdf_dir", os.path.dirname(path))
        if not QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path)):
            QtWidgets.QMessageBox.information(self, "PDF", tr("Đã lưu: {fn}", fn=path))

    def done(self, r):
        if self._job is not None and self._job.isRunning():
            job = self._job                      # đừng đợi: mạng chậm thì cửa sổ đứng tới 8 giây
            job.done.disconnect()
            _rate_jobs.append(job)
            job.finished.connect(lambda: _rate_jobs.remove(job) if job in _rate_jobs else None)
        super().done(r)


def ask_import_times(parent, asm) -> bool:
    """Chọn file JSON thời gian gia công, lưu cho bản vẽ, báo linh kiện nào khớp / chưa có."""
    st = QtCore.QSettings("jig2d3d", "jig2d3d")
    fn, _ = QtWidgets.QFileDialog.getOpenFileName(parent, tr("Nhập thời gian gia công"), str(st.value("time_dir", "")),
                                                  "JSON (*.json)")
    if not fn:
        return False
    try:
        _, ok, missing = cost.import_times(asm, fn)
    except Exception as e:
        traceback.print_exc()
        QtWidgets.QMessageBox.warning(parent, tr("Nhập thời gian gia công"), why(e))
        return False
    st.setValue("time_dir", os.path.dirname(fn))
    msg = tr("Đã nhập thời gian cho {n} linh kiện gia công.", n=len(ok))
    if missing:
        msg += "\n\n" + tr("Chưa có trong file ({k}) – nhập tay trong 'Kiểm tra chi phí':", k=len(missing)) + "\n" + \
            "\n".join(missing[:20]) + ("\n…" if len(missing) > 20 else "")
    QtWidgets.QMessageBox.information(parent, tr("Nhập thời gian gia công"), msg)
    return True


def open_cost(parent, asm, name: str):
    CostDialog(parent, asm, name).exec()


# --------------------------------------------------------------------------- PDF
def write_cost_pdf(path: str, name: str, rep: cost.CostReport, cfg: cost.CostConfig, times: cost.DrawingTimes,
                   cny: bool, mono: bool = True):
    """Báo cáo chi phí A4 ngang: thông tin chung, bảng từng linh kiện (tự sang trang), tổng cộng.
    mono: đen trắng (mặc định của mọi PDF, xem pdf_style)."""
    shade, alert = "#dfe6ee", "#c0392b"
    if mono:
        shade, alert = pdf_style.gray(shade), "black"
    def money(v):
        return cost.money(v, cfg.rate_cny, cny)

    pdf = QtGui.QPdfWriter(path)
    pdf.setPageSize(QtGui.QPageSize(QtGui.QPageSize.A4))
    pdf.setPageOrientation(QtGui.QPageLayout.Landscape)
    pdf.setPageMargins(QtCore.QMarginsF(0, 0, 0, 0))
    pdf.setResolution(254)                   # 10 đơn vị = 1 mm
    pdf.setTitle(tr("Báo cáo chi phí – {n}", n=name))
    W, H, M = 2970, 2100, 100                 # trang, lề (đơn vị 0.1 mm)

    def font(pt: float, bold=False):
        f = QtGui.QFont("Segoe UI")
        f.setPointSizeF(pt)
        f.setBold(bold)
        return f

    cols = [(tr("STT"), 90), (tr("Linh kiện"), 340), (tr("Loại"), 130), (tr("SL"), 80), (tr("Vật liệu"), 220),
            (tr("Phôi thô (mm)"), 250), (tr("kg"), 130), (tr("Tiền VL / cái"), 230), (tr("T.gian / cái"), 180),
            (tr("Tiền GC / cái"), 230), (tr("Giá mua / cái"), 230), (tr("Thành tiền"), 260)]
    note_w = W - 2 * M - sum(w for _, w in cols)
    cols.append((tr("Ghi chú"), note_w))
    right = {3, 6, 7, 8, 9, 10, 11}

    pt = QtGui.QPainter()
    if not pt.begin(pdf):
        raise OSError(tr("Không ghi được {fn}: file đang mở ở chương trình khác? Đóng lại rồi xuất lại.",
                         fn=path))
    try:
        y = M

        def header():
            nonlocal y
            pt.setFont(font(15, True))
            pt.drawText(QtCore.QRectF(M, y, W - 2 * M, 90), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
                        tr("BÁO CÁO CHI PHÍ BỘ JIG – {n}", n=name))
            y += 100
            pt.setFont(font(8.5))
            info = [tr("Ngày lập: {d}", d=datetime.now().strftime("%d/%m/%Y %H:%M")),
                    tr("Đơn giá giờ máy: {m}/h", m=money(cfg.hour_rate))]
            if times.file:
                info.append(tr("File thời gian: {f} (nhập lúc {t})", f=os.path.basename(times.file), t=times.loaded_at))
            if cny:
                info.append(tr("Tỷ giá bán CNY Vietcombank: 1 ¥ = {r} đ ({t})", r=f"{cfg.rate_cny:,.2f}",
                               t=cfg.rate_time))
            pt.drawText(QtCore.QRectF(M, y, W - 2 * M, 60), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
                        "   |   ".join(info))
            y += 80
            table_head()

        def table_head():
            nonlocal y
            pt.setFont(font(8, True))
            x = M
            for title, w in cols:
                pt.fillRect(QtCore.QRectF(x, y, w, 70), QtGui.QColor(shade))
                pt.drawRect(QtCore.QRectF(x, y, w, 70))
                pt.drawText(QtCore.QRectF(x + 8, y, w - 16, 70), QtCore.Qt.AlignCenter | QtCore.Qt.TextWordWrap, title)
                x += w
            y += 70

        def row(cells: list[str], bold=False, color=None):
            nonlocal y
            pt.setFont(font(8, bold))
            fm = QtGui.QFontMetricsF(pt.font(), pdf)
            h = max(55.0, max(fm.boundingRect(QtCore.QRectF(0, 0, w - 16, 10000), QtCore.Qt.TextWordWrap, t).height()
                              for t, (_, w) in zip(cells, cols)) + 16)
            if y + h > H - M - 60:
                pdf.newPage()
                y = M
                table_head()
                pt.setFont(font(8, bold))
            x = M
            for i, (t, (_, w)) in enumerate(zip(cells, cols)):
                pt.drawRect(QtCore.QRectF(x, y, w, h))
                if color and i == len(cols) - 1:
                    pt.setPen(QtGui.QColor(color))
                al = (QtCore.Qt.AlignRight if i in right else QtCore.Qt.AlignLeft) | QtCore.Qt.AlignVCenter
                pt.drawText(QtCore.QRectF(x + 8, y, w - 16, h), al | QtCore.Qt.TextWordWrap, t)
                pt.setPen(QtGui.QColor("black"))
                x += w
            y += h

        header()
        for i, r in enumerate(rep.rows, 1):
            g = r.kind == "gia_cong"
            row([str(i), r.name, kind_text(r), str(r.qty), material_label(r.material) if r.material else "",
                 blank_text(r), f"{r.kg:.3f}" if g else "", money(r.mat_cost) if g else "", time_text(r),
                 money(r.mach_cost) if g else "", "" if g else money(r.buy_cost), money(r.total), " ".join(r.notes)],
                color=alert if r.notes else None)
        y += 30
        pt.setFont(font(10))
        lines = [(tr("Vật liệu"), rep.material), (tr("Gia công"), rep.machining), (tr("Linh kiện mua"), rep.bought)]
        need = 60 * (len(lines) + 2)
        if y + need > H - M:
            pdf.newPage()
            y = M
        x_lab, x_val = W - M - 1100, W - M - 500
        for lab, val in lines:
            pt.drawText(QtCore.QRectF(x_lab, y, 600, 60), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, lab)
            pt.drawText(QtCore.QRectF(x_val, y, 500, 60), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, money(val))
            y += 60
        pt.drawLine(QtCore.QPointF(x_lab, y + 5), QtCore.QPointF(W - M, y + 5))
        y += 15
        pt.setFont(font(12, True))
        pt.drawText(QtCore.QRectF(x_lab, y, 600, 75), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, tr("TỔNG 1 BỘ"))
        pt.drawText(QtCore.QRectF(x_val, y, 500, 75), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, money(rep.total))
        y += 90
        if rep.problems:
            pt.setFont(font(8.5))
            pt.setPen(QtGui.QColor(alert))
            pt.drawText(QtCore.QRectF(M, y, W - 2 * M, 60), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
                        tr("{n} dòng thiếu dữ liệu (xem cột Ghi chú) – tổng chưa đủ.", n=len(rep.problems)))
    finally:
        pt.end()
