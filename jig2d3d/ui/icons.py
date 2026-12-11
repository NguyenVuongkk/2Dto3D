"""Bộ icon SVG nét đơn đồng bộ cho thanh công cụ (GD3).

File SVG nằm trong `jig2d3d/ui/icons/` (cùng cỡ nét 1.8 trên khung 24x24). Khi nạp, màu nét được thay bằng
màu chữ của `theme.py`; trạng thái bị khoá thì vẽ mờ đi.
"""
from __future__ import annotations

import os
import sys

from PySide6 import QtCore, QtGui, QtSvg

from . import theme

DISABLED_OPACITY = 0.35
_BASE_COLOR = "#e6edf3"          # màu nét ghi trong file SVG gốc
_cache: dict[tuple, QtGui.QIcon] = {}


def icons_dir() -> str:
    """Thư mục icon; chạy từ PyInstaller thì nằm trong thư mục giải nén."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        p = os.path.join(base, "jig2d3d", "ui", "icons")
        if os.path.isdir(p):
            return p
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")


def _render(svg: bytes, size: int, opacity: float) -> QtGui.QPixmap:
    scale = 2                                   # vẽ gấp đôi cho nét sắc trên màn hình DPI cao
    pm = QtGui.QPixmap(size * scale, size * scale)
    pm.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setOpacity(opacity)
    QtSvg.QSvgRenderer(QtCore.QByteArray(svg)).render(p)
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


def load_icon(name: str, color: str | None = None, size: int = 16) -> QtGui.QIcon:
    """Icon `name` (không có đuôi .svg) màu `color` (mặc định = chữ theme); trạng thái khoá thì mờ."""
    color = color or theme.TEXT
    key = (name, color, size)
    ic = _cache.get(key)
    if ic is not None:
        return ic
    ic = QtGui.QIcon()
    try:
        with open(os.path.join(icons_dir(), name + ".svg"), "rb") as fh:
            svg = fh.read().replace(_BASE_COLOR.encode(), color.encode())
    except OSError:
        return ic
    ic.addPixmap(_render(svg, size, 1.0), QtGui.QIcon.Normal)
    ic.addPixmap(_render(svg, size, DISABLED_OPACITY), QtGui.QIcon.Disabled)
    _cache[key] = ic
    return ic
