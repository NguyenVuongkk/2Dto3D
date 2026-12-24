"""Ô điều khiển nhỏ dùng chung, không kéo theo thư viện nặng."""
from __future__ import annotations

import gc

from PySide6 import QtCore, QtGui, QtWidgets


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


def reserve_opengl(parent: QtWidgets.QWidget):
    """Đặt sẵn 1 khung OpenGL rỗng (không bao giờ hiện) để cửa sổ thuộc loại OpenGL ngay từ lúc mở.

    Khung 3D tạo sau khi cửa sổ đã hiện. Nếu đó là khung OpenGL đầu tiên của cửa sổ thì Qt phải huỷ cửa sổ thật rồi tạo
    lại: cả phần mềm biến mất khoảng 1/4 giây (nháy 1 phát). Gọi trước khi cửa sổ hiện lần đầu."""
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    F = QtGui.QSurfaceFormat
    fmt = F.defaultFormat()
    if not (fmt.renderableType() == F.RenderableType.OpenGL and fmt.profile() == F.OpenGLContextProfile.CoreProfile
            and (fmt.majorVersion(), fmt.minorVersion()) >= (3, 2)):
        # giống hệt pyvistaqt.rwi._default_format: cửa sổ và khung 3D phải cùng loại thì mới dùng chung được
        fmt = F()
        fmt.setRenderableType(F.RenderableType.OpenGL)
        fmt.setProfile(F.OpenGLContextProfile.CoreProfile)
        fmt.setVersion(3, 2)
        fmt.setSwapBehavior(F.SwapBehavior.DoubleBuffer)
        fmt.setRedBufferSize(8)
        fmt.setGreenBufferSize(8)
        fmt.setBlueBufferSize(8)
        fmt.setAlphaBufferSize(8)
        fmt.setDepthBufferSize(8)
        fmt.setStencilBufferSize(0)
        fmt.setSamples(0)
        F.setDefaultFormat(fmt)
    seed = QOpenGLWidget(parent)
    seed.hide()
    return seed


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
