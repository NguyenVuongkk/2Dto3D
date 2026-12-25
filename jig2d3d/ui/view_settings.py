"""Tuỳ chọn hiển thị và xuất PDF: màu nền khung 3D, PDF có màu, mở PDF sau khi xuất.

1 phần nội dung (`ViewTab`) dùng ở 2 chỗ: tab "Hiển thị / PDF" của hộp Cài đặt, và nút Cài đặt trong cửa sổ xem trước
(cửa sổ đó che cửa sổ chính nên không bấm tới nút Cài đặt chính được)."""
from __future__ import annotations

from PySide6 import QtWidgets

from ..i18n import tr
from . import pdf_style, theme
from .palette import PaletteButton
from .viewbar import set_view_bg, view_bg


class ViewTab(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(10)
        row = QtWidgets.QHBoxLayout()
        self.lbl_bg = QtWidgets.QLabel()
        self.bg = PaletteButton(view_bg(), "Mặc định (trắng)")
        row.addWidget(self.lbl_bg)
        row.addWidget(self.bg)
        row.addStretch(1)
        v.addLayout(row)
        self.color_pdf = QtWidgets.QCheckBox()
        self.color_pdf.setChecked(pdf_style.in_color())
        self.open_pdf = QtWidgets.QCheckBox()
        self.open_pdf.setChecked(pdf_style.open_after())
        v.addWidget(self.color_pdf)
        v.addWidget(self.open_pdf)
        v.addStretch(1)
        self._before = self._values()
        self.retranslate()

    def retranslate(self):
        self.lbl_bg.setText(tr("Màu nền khung 3D:"))
        self.bg.set_auto_text()
        self.color_pdf.setText(tr("PDF có màu"))
        self.color_pdf.setToolTip(tr("Bỏ tích: mọi PDF (lắp ráp, chi phí) in đen trắng. Tích: giữ màu linh kiện như trên hình 3D"))
        self.open_pdf.setText(tr("Mở PDF sau khi xuất"))

    def _values(self) -> tuple:
        return self.bg.color, self.color_pdf.isChecked(), self.open_pdf.isChecked()

    @property
    def changed(self) -> bool:
        return self._values() != self._before

    def save(self):
        """Lưu và đổi ngay màu nền mọi khung 3D đang mở."""
        if self.changed:
            self._before = bg, color, after = self._values()
            set_view_bg(bg)
            pdf_style.set_in_color(color)
            pdf_style.set_open_after(after)


class ViewSettingsDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Hiển thị / PDF"))
        v = QtWidgets.QVBoxLayout(self)
        self.tab = ViewTab()
        v.addWidget(self.tab)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        save, cancel = QtWidgets.QPushButton(tr("Lưu")), QtWidgets.QPushButton(tr("Huỷ"))
        theme.set_prop(save, primary="true")
        save.setDefault(True)
        save.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        row.addWidget(save)
        row.addWidget(cancel)
        v.addLayout(row)
        self.setMinimumWidth(320)

    def accept(self):
        self.tab.save()
        super().accept()
