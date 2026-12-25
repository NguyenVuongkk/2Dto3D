"""PDF đen trắng (mặc định) hay có màu: 1 lựa chọn dùng chung cho mọi PDF phần mềm xuất, nhớ giữa các lần mở."""
from __future__ import annotations

from PySide6 import QtCore, QtGui

KEY = "pdf_color"
DARKEST = 0.45           # linh kiện màu đen in thành xám chừng này: nét cạnh đen vẫn thấy rõ, đỡ tốn mực


def in_color() -> bool:
    return str(QtCore.QSettings("jig2d3d", "jig2d3d").value(KEY, "false")).lower() == "true"


def set_in_color(on: bool):
    QtCore.QSettings("jig2d3d", "jig2d3d").setValue(KEY, bool(on))


def open_after() -> bool:
    """Tự mở PDF vừa xuất (mặc định bật)."""
    return str(QtCore.QSettings("jig2d3d", "jig2d3d").value("pdf_open", "true")).lower() == "true"


def set_open_after(on: bool):
    QtCore.QSettings("jig2d3d", "jig2d3d").setValue("pdf_open", bool(on))


def gray(color: str, darkest: float = 0.0) -> str:
    """Màu xám cùng độ sáng với `color`; darkest > 0: nâng màu tối lên ít nhất độ sáng đó (0..1)."""
    c = QtGui.QColor(color)
    light = 0.299 * c.redF() + 0.587 * c.greenF() + 0.114 * c.blueF()
    v = round(255 * (darkest + (1 - darkest) * light))
    return f"#{v:02x}{v:02x}{v:02x}"
