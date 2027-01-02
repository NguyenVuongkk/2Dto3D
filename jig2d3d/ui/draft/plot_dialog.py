"""Hộp thoại in bản vẽ (lệnh PLOT): chọn tờ, xem trước, in ra máy in hoặc ghi chung 1 file PDF.

Mỗi khung trên layer `banvein` / `khungin` là 1 tờ. Tờ in vừa khổ giấy và nằm giữa, khung ngang mà giấy dọc thì tự xoay, như lệnh INHL."""
from __future__ import annotations

import os

from PySide6 import QtCore, QtGui, QtPrintSupport, QtWidgets

from ...core.draft import sheets
from ...core.draft.document import Draft
from ...core.draft.space import Space
from ...i18n import tr
from .. import pdf_style, theme
from ..sheet_pdf import draw_scene, paint_window

Qt = QtCore.Qt
PICK = 2                        # mã đóng: người dùng muốn bấm chọn vùng in
DPI = 300
PREVIEW_DPI = 150               # nét dày theo điểm ảnh: vẽ to rồi thu nhỏ mới giống bản in
MARGIN = 5.0                    # mm – lề của file PDF; máy in thì theo lề của máy
PAPERS = ("A4", "A3", "A2", "A1", "A0")
SCALES = ("1:1", "1:2", "1:5", "1:10", "2:1", "5:1")


def _paper(name: str) -> QtGui.QPageSize:
    return QtGui.QPageSize(getattr(QtGui.QPageSize, name))


def place(window: tuple, room: QtCore.QRectF, scale: float | None, per_mm: float) -> tuple[bool, QtCore.QRectF]:
    """(có xoay 90° không, ô vẽ tờ này) trong vùng in `room`. scale: mm trên giấy của 1 mm bản vẽ, None = vừa khổ giấy."""
    w, h = window[2] - window[0], window[3] - window[1]
    turn = (w > h) != (room.width() > room.height()) and w != h
    a, b = (room.height(), room.width()) if turn else (room.width(), room.height())
    k = scale * per_mm if scale else min(a / w, b / h)
    return turn, QtCore.QRectF((a - w * k) / 2, (b - h * k) / 2, w * k, h * k)


def paint_sheet(painter: QtGui.QPainter, scene, window: tuple, room: QtCore.QRectF, scale: float | None, per_mm: float) -> None:
    painter.save()
    painter.setClipRect(room)
    painter.translate(room.topLeft())
    turn, target = place(window, room, scale, per_mm)
    if turn:
        painter.translate(0, room.height())
        painter.rotate(-90)
    paint_window(painter, scene, window, target)
    painter.restore()


class PlotDialog(QtWidgets.QDialog):
    def __init__(self, parent, draft: Draft, space: Space, settings: QtCore.QSettings, name: str, chosen: list, area: tuple | None):
        super().__init__(parent)
        self.draft, self.settings, self.name, self.area = draft, settings, name, area
        self._scenes: dict = {}                             # (các khung, có màu) -> hình đã dựng
        self.setWindowTitle(tr("In bản vẽ"))
        self.resize(980, 640)
        found = sheets.frames(draft)
        mine = sheets.frames(draft, chosen) if chosen else []
        box = space.extents()
        self.windows: list[tuple] = []

        self.list = QtWidgets.QListWidget()
        for k, f in enumerate(found, 1):
            self._row(tr("Tờ {n}:  {w} x {h}", n=f"{k:02d}", w=f"{f[2] - f[0]:.0f}", h=f"{f[3] - f[1]:.0f}"), f,
                      not area and (not mine or f in mine))
        if area:
            self._row(tr("Vùng vừa chọn"), area, True)
        if box is not None:
            (x0, y0), (x1, y1) = box
            pad = max(x1 - x0, y1 - y0, 1) * 0.01           # nét nằm sát mép giấy không bị cắt nửa bề dày
            self._row(tr("Cả bản vẽ"), (float(x0) - pad, float(y0) - pad, float(x1) + pad, float(y1) + pad), not found and not area)
        self.list.setCurrentRow(next((k for k in range(self.list.count()) if self._checked(k)), 0))

        hint = QtWidgets.QLabel(tr("Mỗi khung trên layer banvein hoặc khungin là 1 tờ."))
        hint.setWordWrap(True)
        theme.set_prop(hint, tone="muted")
        every, pick = QtWidgets.QPushButton(tr("Chọn tất cả các tờ")), QtWidgets.QPushButton(tr("Chọn vùng trên bản vẽ…"))
        every.setEnabled(bool(found))
        every.clicked.connect(lambda: self._check_frames(len(found)))
        pick.clicked.connect(lambda: self.done(PICK))

        self.device = QtWidgets.QComboBox()
        self.device.addItem(tr("File PDF"), "")
        for p in QtPrintSupport.QPrinterInfo.availablePrinterNames():
            self.device.addItem(p, p)
        self.paper, self.scale = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        self.paper.addItems(PAPERS)
        self.scale.addItem(tr("Vừa khổ giấy"), None)
        for text in SCALES:
            a, b = text.split(":")
            self.scale.addItem(text, int(a) / int(b))
        self.color = QtWidgets.QCheckBox(tr("In màu"))
        self.copies = QtWidgets.QSpinBox(minimum=1, maximum=99)
        self._select(self.device, self.device.findData(str(settings.value("plot_device", "") or "")))
        self._select(self.paper, self.paper.findText(str(settings.value("plot_paper", "A4"))))
        self.color.setChecked(pdf_style.in_color())

        form = QtWidgets.QFormLayout()
        for text, w in (("In ra", self.device), ("Khổ giấy", self.paper), ("Tỉ lệ", self.scale), ("Số bản", self.copies), ("", self.color)):
            form.addRow(tr(text) if text else "", w)
        self.go = QtWidgets.QPushButton()
        theme.set_prop(self.go, variant="primary")
        self.go.setDefault(True)
        close = QtWidgets.QPushButton(tr("Đóng"))
        self.go.clicked.connect(self._print)
        close.clicked.connect(self.reject)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addWidget(self.go, 1)
        buttons.addWidget(close)
        left = QtWidgets.QVBoxLayout()
        for w in (self.list, hint, every, pick):
            left.addWidget(w)
        left.addLayout(form)
        left.addLayout(buttons)
        self.picture = QtWidgets.QLabel(alignment=Qt.AlignCenter)
        self.picture.setMinimumSize(420, 420)
        whole = QtWidgets.QHBoxLayout(self)
        whole.addLayout(left, 2)
        whole.addWidget(self.picture, 5)

        self.list.currentRowChanged.connect(self._preview)
        self.list.itemChanged.connect(lambda *_: self._update())
        self.device.currentIndexChanged.connect(lambda *_: self._update())
        for signal in (self.paper.currentIndexChanged, self.scale.currentIndexChanged, self.color.toggled):
            signal.connect(self._preview)
        self._update()
        self._preview()

    @staticmethod
    def _select(combo: QtWidgets.QComboBox, k: int) -> None:
        combo.setCurrentIndex(max(k, 0))

    def _row(self, text: str, window: tuple, on: bool) -> None:
        item = QtWidgets.QListWidgetItem(text)
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.list.addItem(item)
        self.windows.append(window)

    def _checked(self, k: int) -> bool:
        return self.list.item(k).checkState() == Qt.Checked

    def _check_frames(self, count: int) -> None:
        for k in range(self.list.count()):
            self.list.item(k).setCheckState(Qt.Checked if k < count else Qt.Unchecked)

    @property
    def chosen(self) -> list[tuple]:
        return [w for k, w in enumerate(self.windows) if self._checked(k)]

    def _update(self) -> None:
        count, pdf = len(self.chosen), not self.device.currentData()
        self.go.setEnabled(bool(count))
        self.go.setText(tr("Xuất PDF ({n} tờ)", n=count) if pdf else tr("In ({n} tờ)", n=count))
        self.copies.setEnabled(not pdf)

    # ------------------------------------------------------------ vẽ

    def _scene(self, window: tuple):
        """Hình của bản vẽ quanh `window`; các khung dùng chung 1 hình."""
        small = tuple(self.windows[:-1])                    # dòng cuối là cả bản vẽ: có gerber thì lâu, chỉ dựng khi cần
        group = small if window in small else (window,)
        key = group, self.color.isChecked()
        if key not in self._scenes:
            QtWidgets.QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self._scenes[key] = draw_scene(self.draft.doc, list(group), self.color.isChecked(), plot=True)
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
        return self._scenes[key]

    def _preview(self, *_) -> None:
        k = self.list.currentRow()
        if k < 0:
            self.picture.setText(tr("Bản vẽ chưa có gì để in."))
            return
        window = self.windows[k]
        size = _paper(self.paper.currentText()).size(QtGui.QPageSize.Millimeter)
        wide = window[2] - window[0] > window[3] - window[1]
        w, h = (size.height(), size.width()) if wide else (size.width(), size.height())
        per_mm = PREVIEW_DPI / 25.4 * min(1.0, 297 / max(w, h))     # khổ lớn: giữ ảnh cỡ A4 cho nhanh
        page = QtGui.QImage(round(w * per_mm), round(h * per_mm), QtGui.QImage.Format_RGB32)
        page.fill(Qt.white)
        m = MARGIN * per_mm
        with QtGui.QPainter(page) as painter:
            paint_sheet(painter, self._scene(window), window, QtCore.QRectF(page.rect()).adjusted(m, m, -m, -m),
                        self.scale.currentData(), per_mm)
        self._page = QtGui.QPixmap.fromImage(page)
        self._fit()

    def _fit(self) -> None:
        if getattr(self, "_page", None):
            ratio = self.devicePixelRatioF()
            small = self._page.scaled((self.picture.size() - QtCore.QSize(16, 16)) * ratio, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            small.setDevicePixelRatio(ratio)
            self.picture.setPixmap(small)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit()

    # ------------------------------------------------------------ in

    def _ask_file(self) -> str:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, tr("Xuất PDF"), self.name, "PDF (*.pdf)")
        return path + ".pdf" if path and not path.lower().endswith(".pdf") else path

    def _print(self) -> None:
        device = self.device.currentData()
        path = "" if device else self._ask_file()
        if not device and not path:
            return
        printer = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.HighResolution)
        if device:
            printer.setPrinterName(device)
            printer.setCopyCount(self.copies.value())
        else:
            printer.setOutputFormat(QtPrintSupport.QPrinter.PdfFormat)
            printer.setOutputFileName(path)
        printer.setResolution(DPI)
        printer.setColorMode(QtPrintSupport.QPrinter.Color if self.color.isChecked() else QtPrintSupport.QPrinter.GrayScale)
        printer.setDocName(os.path.basename(path or self.name))
        printer.setPageSize(_paper(self.paper.currentText()))
        if not device:
            printer.setPageMargins(QtCore.QMarginsF(MARGIN, MARGIN, MARGIN, MARGIN), QtGui.QPageLayout.Millimeter)
        if not self._write(printer, to_file=not device):
            QtWidgets.QMessageBox.warning(self, tr("In bản vẽ"), tr(
                "Không ghi được {fn}: file đang mở ở chương trình khác? Đóng lại rồi xuất lại.", fn=path) if path else
                tr("Máy in {name} không nhận lệnh in. Kiểm tra máy in đã bật và còn kết nối.", name=device))
            return
        self.settings.setValue("plot_device", device)
        self.settings.setValue("plot_paper", self.paper.currentText())
        pdf_style.set_in_color(self.color.isChecked())
        self.result_text = (tr("Đã xuất PDF: {fn}", fn=path) if path else
                            tr("Đã gửi {n} tờ tới máy in {name}.", n=len(self.chosen), name=device))
        if path and pdf_style.open_after():
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))
        self.accept()

    def _write(self, printer: QtPrintSupport.QPrinter, to_file: bool) -> bool:
        painter = QtGui.QPainter()
        for k, window in enumerate(self.chosen):
            if to_file:                                     # PDF: xoay cả trang cho dễ đọc; máy in: giấy để nguyên, xoay hình
                wide = window[2] - window[0] > window[3] - window[1]
                printer.setPageOrientation(QtGui.QPageLayout.Landscape if wide else QtGui.QPageLayout.Portrait)
            if k == 0 and not painter.begin(printer) or k and not printer.newPage():
                painter.end()
                return False
            page = printer.pageLayout().paintRectPixels(DPI)
            paint_sheet(painter, self._scene(window), window, QtCore.QRectF(0, 0, page.width(), page.height()),
                        self.scale.currentData(), DPI / 25.4)
        return painter.end()
