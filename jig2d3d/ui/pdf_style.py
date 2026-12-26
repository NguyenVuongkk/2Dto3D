"""PDF đen trắng (mặc định) hay có màu: 1 lựa chọn dùng chung cho mọi PDF phần mềm xuất, nhớ giữa các lần mở."""
from __future__ import annotations

from PySide6 import QtCore, QtGui

KEY = "pdf_color"


def in_color() -> bool:
    return str(QtCore.QSettings("jig2d3d", "jig2d3d").value(KEY, "false")).lower() == "true"


def set_in_color(on: bool):
    QtCore.QSettings("jig2d3d", "jig2d3d").setValue(KEY, bool(on))


def open_after() -> bool:
    """Tự mở PDF vừa xuất (mặc định bật)."""
    return str(QtCore.QSettings("jig2d3d", "jig2d3d").value("pdf_open", "true")).lower() == "true"


def set_open_after(on: bool):
    QtCore.QSettings("jig2d3d", "jig2d3d").setValue("pdf_open", bool(on))


def saved_view() -> tuple | None:
    """Góc nhìn PDF lắp ráp người dùng bấm Lưu: dùng cho bản vẽ chưa có góc riêng. None = tự chọn góc."""
    text = str(QtCore.QSettings("jig2d3d", "jig2d3d").value("pdf_view", "") or "")
    try:
        view = tuple(float(v) for v in text.split(";"))
    except ValueError:
        return None
    return view if len(view) in (2, 3) and all(abs(v) <= 360 for v in view) else None


def set_saved_view(view: tuple | None):
    QtCore.QSettings("jig2d3d", "jig2d3d").setValue("pdf_view", ";".join(str(v) for v in view or ()))


def gray(color: str) -> str:
    """Màu xám cùng độ sáng với `color`."""
    c = QtGui.QColor(color)
    light = 0.299 * c.redF() + 0.587 * c.greenF() + 0.114 * c.blueF()
    v = round(255 * light)
    return f"#{v:02x}{v:02x}{v:02x}"
