"""Giao diện khung bản vẽ tự động: cài đặt, xuất khung, xem trước PDF, in tất cả, tự cập nhật khi DXF đổi."""
from __future__ import annotations

import os
import traceback

from PySide6 import QtCore, QtGui, QtPdf, QtPdfWidgets, QtPrintSupport, QtWidgets

from ..core import drawing_sheet as ds
from ..i18n import tr
from . import busy, sheet_pdf, theme


# ------------------------------------------------------------------ cài đặt
class SheetSettingsDialog(QtWidgets.QDialog):
    """Khung mẫu, cỡ chữ (theo tỉ lệ khung), khoảng cách khung, tự cập nhật PDF."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Cài đặt khung bản vẽ"))
        self.setMinimumWidth(720)
        opt = ds.load_options()
        form = QtWidgets.QFormLayout(self)
        row = QtWidgets.QHBoxLayout()
        self.ed_tpl = QtWidgets.QLineEdit(opt.template)
        self.ed_tpl.textChanged.connect(self.ed_tpl.setToolTip)      # đường dẫn dài: rê chuột thấy trọn
        self.ed_tpl.setToolTip(opt.template)
        browse = QtWidgets.QPushButton(tr("Chọn…"))
        browse.clicked.connect(self._browse)
        row.addWidget(self.ed_tpl, 1)
        row.addWidget(browse)
        form.addRow(tr("Khung mẫu (DXF)"), row)
        self.sp_dim = QtWidgets.QSpinBox()
        self.sp_dim.setRange(50, 100)
        self.sp_dim.setPrefix("1/")
        self.sp_dim.setValue(round(1 / opt.dim_ratio))
        self.sp_dim.setToolTip(tr("Chữ kích thước = bề rộng khung / số này (1/100 đến 1/50; số nhỏ = chữ to)"))
        form.addRow(tr("Cỡ chữ kích thước (theo bề rộng khung)"), self.sp_dim)
        self.sp_list = QtWidgets.QSpinBox()
        self.sp_list.setRange(20, 200)
        self.sp_list.setPrefix("1/")
        self.sp_list.setValue(round(1 / opt.list_ratio))
        self.sp_list.setToolTip(tr("Chữ danh sách layer = chiều cao khung / số này (số nhỏ = chữ to)"))
        form.addRow(tr("Cỡ chữ danh sách layer (theo chiều cao khung)"), self.sp_list)
        self.sp_gap = QtWidgets.QSpinBox()
        self.sp_gap.setRange(2, 100)
        self.sp_gap.setSuffix(" %")
        self.sp_gap.setValue(round(opt.gap_ratio * 100))
        form.addRow(tr("Khoảng cách giữa các khung (theo bề rộng khung)"), self.sp_gap)
        self.sp_fill = QtWidgets.QSpinBox()
        self.sp_fill.setRange(30, 95)
        self.sp_fill.setSuffix(" %")
        self.sp_fill.setValue(round(opt.fill_ratio * 100))
        self.sp_fill.setToolTip(tr("Bản vẽ (cả chữ, kích thước) chiếm tối đa tỉ lệ này của vùng vẽ; khung tự chọn mức nhỏ nhất vừa đủ"))
        form.addRow(tr("Tỉ lệ bản vẽ so với khung"), self.sp_fill)
        self.cb_pos = QtWidgets.QComboBox()
        for key, text in (("auto", "Tự động (linh kiện dài thì lên trên)"), ("left", "Bên trái hình chiếu"),
                          ("top", "Phía trên hình chiếu đứng")):
            self.cb_pos.addItem(tr(text), key)
        self.cb_pos.setCurrentIndex(max(0, self.cb_pos.findData(opt.layer_pos)))
        form.addRow(tr("Vị trí danh sách layer"), self.cb_pos)
        self.ck_auto = QtWidgets.QCheckBox(tr("Tự xuất lại PDF khi lưu DXF"))
        self.ck_auto.setChecked(opt.auto_pdf)
        form.addRow(self.ck_auto)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.Save).setText(tr("Lưu"))
        bb.button(QtWidgets.QDialogButtonBox.Cancel).setText(tr("Huỷ"))
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _browse(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Chọn khung mẫu"), self.ed_tpl.text(), "DXF (*.dxf)")
        if p:
            self.ed_tpl.setText(p)

    def _save(self):
        tpl = self.ed_tpl.text().strip()
        if tpl:
            try:
                ds.read_template(tpl)
            except Exception as e:                       # khung mẫu hỏng / thiếu nét khungin
                QtWidgets.QMessageBox.warning(self, tr("Khung mẫu"), str(e))
                return
        ds.save_options(ds.SheetOptions(
            template=tpl, dim_ratio=1 / self.sp_dim.value(), list_ratio=1 / self.sp_list.value(),
            gap_ratio=self.sp_gap.value() / 100, fill_ratio=self.sp_fill.value() / 100,
            layer_pos=self.cb_pos.currentData(), auto_pdf=self.ck_auto.isChecked()))
        self.accept()


def ensure_options(parent) -> ds.SheetOptions | None:
    """Tuỳ chọn có khung mẫu hợp lệ; chưa có thì mở cài đặt."""
    opt = ds.load_options()
    if not opt.template or not os.path.isfile(opt.template):
        QtWidgets.QMessageBox.information(parent, tr("Khung bản vẽ"), tr("Chưa chọn khung mẫu: chọn file DXF khung của công ty."))
        if SheetSettingsDialog(parent).exec() != QtWidgets.QDialog.Accepted:
            return None
        opt = ds.load_options()
        if not opt.template:
            return None
    return opt


# ------------------------------------------------------------------ xuất khung
def default_frames_path(source: str) -> str:
    return os.path.splitext(source)[0] + "_khungbanve.dxf"


def export_frames(parent, asm) -> str:
    """Xuất DXF các khung cho linh kiện đã tích 'In'. Trả đường dẫn đã ghi ('' nếu huỷ / lỗi)."""
    ticked = {p.block for p in asm.parts if getattr(p, "sheet", False)}
    items = ds.collect_items(asm, ticked)
    if not items:
        QtWidgets.QMessageBox.information(
            parent, tr("Khung bản vẽ"),
            tr("Chưa có linh kiện nào để xuất: tích cột 'In' ở các linh kiện có mã KTDxxxxxx-xx."))
        return ""
    opt = ensure_options(parent)
    if opt is None:
        return ""
    path, _ = QtWidgets.QFileDialog.getSaveFileName(parent, tr("Xuất khung bản vẽ"), default_frames_path(asm.source),
                                                    "DXF (*.dxf)")
    if not path:
        return ""
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        model = next(p.model for p in asm.parts if p.model is not None)
        frames = busy.run(parent, tr("Đang xuất khung bản vẽ..."),
                          lambda: ds.build_sheets(items, model, opt, path))
    except Exception as e:
        traceback.print_exc()
        QtWidgets.QApplication.restoreOverrideCursor()
        QtWidgets.QMessageBox.warning(parent, tr("Khung bản vẽ"), tr("Lỗi xuất khung:\n{e}", e=str(e)))
        return ""
    QtWidgets.QApplication.restoreOverrideCursor()
    skipped = len(items) - len(frames)
    msg = tr("Đã xuất {n} khung: {fn}", n=len(frames), fn=path)
    if skipped:
        msg += "\n" + tr("{n} linh kiện không đọc được hình dạng nên bị bỏ qua.", n=skipped)
    QtWidgets.QMessageBox.information(parent, tr("Khung bản vẽ"), msg)
    return path


# ------------------------------------------------------------------ in tất cả
def load_pdf(doc: QtPdf.QPdfDocument, path: str):
    """Nạp PDF từ bộ nhớ: nạp theo đường dẫn thì phần mềm giữ file tới khi thoát, không xoá / đổi tên thư mục được."""
    buf = QtCore.QBuffer(doc)
    try:
        with open(path, "rb") as fh:
            buf.setData(fh.read())
    except OSError:
        traceback.print_exc()
    buf.open(QtCore.QIODevice.ReadOnly)
    doc.load(buf)


def print_pdfs(parent, files: list[str]) -> bool:
    """In từng PDF (mỗi file 1 trang) ra máy in chọn trong hộp thoại."""
    if not files:
        return False
    printer = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.HighResolution)
    dlg = QtPrintSupport.QPrintDialog(printer, parent)
    dlg.setWindowTitle(tr("In tất cả bản vẽ"))
    if dlg.exec() != QtWidgets.QDialog.Accepted:
        return False
    painter = QtGui.QPainter()
    first = True
    for f in files:
        doc = QtPdf.QPdfDocument()
        load_pdf(doc, f)
        if doc.pageCount() < 1:
            continue
        pt = doc.pagePointSize(0)
        landscape = pt.width() >= pt.height()
        printer.setPageOrientation(QtGui.QPageLayout.Landscape if landscape else QtGui.QPageLayout.Portrait)
        if first:
            painter.begin(printer)
            first = False
        else:
            printer.newPage()
        rect = printer.pageRect(QtPrintSupport.QPrinter.DevicePixel)
        scale = min(rect.width() / pt.width(), rect.height() / pt.height())
        size = QtCore.QSize(int(pt.width() * scale), int(pt.height() * scale))
        img = doc.render(0, size)
        painter.drawImage(QtCore.QPoint(int(rect.x()), int(rect.y())), img)
    if not first:
        painter.end()
    return not first


# ------------------------------------------------------------------ xem trước PDF
class SheetPreviewDialog(QtWidgets.QDialog):
    """Danh sách PDF của các khung đã có bản vẽ trong DXF gốc, xem từng tờ trước khi in."""

    def __init__(self, parent, dxf_path: str):
        super().__init__(parent)
        self.setWindowTitle(tr("Xem trước bản vẽ in"))
        self.resize(1100, 720)
        self.dxf_path = dxf_path
        self.files: list[str] = []
        lay = QtWidgets.QHBoxLayout(self)
        left = QtWidgets.QVBoxLayout()
        self.lst = QtWidgets.QListWidget()
        self.lst.setMaximumWidth(260)
        left.addWidget(self.lst, 1)
        self.lbl = QtWidgets.QLabel()
        self.lbl.setWordWrap(True)
        left.addWidget(self.lbl)
        b_re = QtWidgets.QPushButton(tr("Xuất lại PDF"))
        b_re.clicked.connect(self.refresh)
        b_dir = QtWidgets.QPushButton(tr("Mở thư mục PDF"))
        b_dir.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(
            QtCore.QUrl.fromLocalFile(sheet_pdf.pdf_dir(dxf_path))))
        b_print = QtWidgets.QPushButton(tr("In tất cả"))
        b_print.clicked.connect(lambda: print_pdfs(self, self.files))
        self.b_print = b_print
        for b in (b_re, b_dir, b_print):
            b.setAutoDefault(False)
            left.addWidget(b)
        theme.set_prop(b_print, primary=True)            # việc chính của cửa sổ này là in
        lay.addLayout(left)
        self.doc = QtPdf.QPdfDocument(self)
        self.view = QtPdfWidgets.QPdfView()
        self.view.setDocument(self.doc)
        self.view.setPageMode(QtPdfWidgets.QPdfView.PageMode.SinglePage)
        self.view.setZoomMode(QtPdfWidgets.QPdfView.ZoomMode.FitInView)
        lay.addWidget(self.view, 1)
        self.lst.currentRowChanged.connect(self._show)
        self.refresh()

    def refresh(self):
        keep = self.lst.currentRow()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.files = busy.run(self, tr("Đang xuất PDF khung bản vẽ..."),
                                  lambda: sheet_pdf.export_pdfs(self.dxf_path))
            err = ""
        except Exception as e:
            traceback.print_exc()
            self.files, err = [], str(e)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.lst.blockSignals(True)
        self.lst.clear()
        for f in self.files:
            self.lst.addItem(os.path.splitext(os.path.basename(f))[0])
        self.lst.blockSignals(False)
        self.b_print.setEnabled(bool(self.files))
        if self.files:
            self.lbl.setText(tr("{n} bản vẽ", n=len(self.files)))
            self.lst.setCurrentRow(min(max(keep, 0), len(self.files) - 1))
            self._show(self.lst.currentRow())
        else:
            self.doc.close()
            self.lbl.setText(err or tr("Chưa có khung nào có bản vẽ linh kiện bên trong DXF gốc."))

    def _show(self, row: int):
        if 0 <= row < len(self.files):
            load_pdf(self.doc, self.files[row])


def open_preview(parent, dxf_path: str):
    if not dxf_path or not os.path.isfile(dxf_path):
        QtWidgets.QMessageBox.information(parent, tr("Khung bản vẽ"), tr("Chưa có file DXF gốc."))
        return
    SheetPreviewDialog(parent, dxf_path).exec()


# ------------------------------------------------------------------ tự cập nhật khi lưu DXF
class _AutoJob(QtCore.QThread):
    failed = QtCore.Signal(str)

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.path = path
        self.again = False           # CAD lại lưu trong lúc đang xuất: xong thì xuất thêm 1 lượt

    def run(self):
        try:
            sheet_pdf.export_pdfs(self.path)
        except Exception as e:
            traceback.print_exc()
            self.failed.emit(str(e))


_jobs: list = []


def wait_jobs():
    """Chờ các lượt tự xuất PDF xong (gọi khi đóng phần mềm: huỷ luồng đang chạy là cả tiến trình sập)."""
    for job in list(_jobs):
        job.again = False
        job.wait()


def auto_update(parent, dxf_path: str):
    """CAD vừa lưu DXF: xuất lại PDF nếu bản vẽ đã từng xuất khung (thư mục PDF có sẵn) và bật tự cập nhật."""
    if not dxf_path or not os.path.isfile(dxf_path) or not os.path.isdir(sheet_pdf.pdf_dir(dxf_path)):
        return
    if not ds.load_options().auto_pdf:
        return
    for job in _jobs:
        if job.path == dxf_path:             # 2 lượt cùng ghi 1 bộ PDF thì hỏng file
            job.again = True
            return
    job = _AutoJob(dxf_path, parent)
    _jobs.append(job)

    def finished():
        _jobs.remove(job)
        job.deleteLater()
        if job.again:
            auto_update(parent, dxf_path)

    def failed(text: str):
        bar = getattr(parent, "statusBar", None)
        if bar is not None:
            bar().showMessage("⚠ " + tr("Không tự cập nhật được PDF khung bản vẽ: {e}", e=text))
    job.finished.connect(finished)
    job.failed.connect(failed)
    job.start()
