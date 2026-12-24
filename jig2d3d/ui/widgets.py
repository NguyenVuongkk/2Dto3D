"""Ô điều khiển nhỏ dùng chung, không kéo theo thư viện nặng."""
from __future__ import annotations

import gc

from PySide6 import QtCore, QtWidgets


def dispose(dlg: QtWidgets.QWidget, collect: bool = True):
    """Huỷ hẳn hộp thoại đã đóng. Hộp thoại có cửa sổ cha không tự mất khi đóng: mở nhiều lần là chồng chất trong bộ nhớ.
    collect: thu luôn bản vẽ / lưới 3D mà nó giữ, ngay ở luồng giao diện."""
    dlg.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(dlg, QtCore.QEvent.DeferredDelete)
    if collect:
        gc.collect()


def run_dialog(dlg: QtWidgets.QDialog) -> int:
    """dlg.exec() rồi huỷ hẳn (hộp thoại mở nhiều lần có khung 3D / file PDF)."""
    try:
        return dlg.exec()
    finally:
        dlg.deleteLater()


class NoWheelCombo(QtWidgets.QComboBox):
    """Ô chọn loại trong bảng: bỏ qua con lăn chuột để cuộn bảng không vô tình đổi loại."""

    def wheelEvent(self, e):
        e.ignore()


class MinimizableDialog(QtWidgets.QDialog):
    """Cửa sổ xem trước có đủ nút thu nhỏ / phóng to / đóng. Hộp thoại con không có ô riêng trên taskbar nên bấm
    thu nhỏ thì thu cả phần mềm xuống; mở lại từ taskbar là về đúng cửa sổ đang xem."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(QtCore.Qt.Window | QtCore.Qt.WindowMinMaxButtonsHint | QtCore.Qt.WindowCloseButtonHint)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QtCore.QEvent.WindowStateChange and self.isMinimized() and self.parentWidget():
            before = e.oldState() & ~QtCore.Qt.WindowMinimized
            QtCore.QTimer.singleShot(0, lambda: self._minimize_app(before))

    def _minimize_app(self, state):
        self.setWindowState(state)
        top = self.parentWidget()
        while top.parentWidget() is not None:
            top = top.parentWidget()
        top.window().showMinimized()
