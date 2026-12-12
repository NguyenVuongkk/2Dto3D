"""Thanh chọn góc nhìn dùng chung cho mọi khung 3D: 6 hướng nhìn thẳng, ISO và bật/tắt phối cảnh."""
from __future__ import annotations

import weakref

from PySide6 import QtCore, QtWidgets

from ..i18n import Bind, tr
from . import theme
from .palette import PaletteButton
from .nav3d import set_perspective, set_view

BUTTONS = (("TOP", "Trên", "Mặt trước (mặt F)"), ("BOTTOM", "Dưới", "Mặt sau (mặt B)"), ("FRONT", "Trước", ""),
           ("BACK", "Sau", ""), ("LEFT", "Trái", ""), ("RIGHT", "Phải", ""), ("ISO", "ISO", ""))


_OPEN: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()      # nút màu nền -> khung 3D của nó


def view_bg() -> str:
    """Màu nền khung 3D người dùng chọn; "" = nền chuyển sắc mặc định."""
    return str(QtCore.QSettings("jig2d3d", "jig2d3d").value("view_bg", "") or "")


def apply_bg(plotter, color: str | None = None):
    color = view_bg() if color is None else color
    if color:
        plotter.set_background(color)
    else:
        plotter.set_background(theme.VIEW3D_BG, top=theme.VIEW3D_BG_TOP)


def set_view_bg(color: str):
    """Lưu màu nền và đổi ngay mọi khung 3D đang mở."""
    QtCore.QSettings("jig2d3d", "jig2d3d").setValue("view_bg", color)
    for button, plotter in list(_OPEN.items()):
        try:
            button.set_color(color)
            apply_bg(plotter, color)
            plotter.render()
        except Exception:          # khung của hộp thoại đã đóng
            _OPEN.pop(button, None)


def make_view_bar(plotter, tx: Bind | None = None, zoom: float = 1.2) -> QtWidgets.QToolBar:
    """tx: bộ gắn chữ của cửa sổ chính để đổi ngôn ngữ tức thì (hộp thoại mở mới mỗi lần thì không cần)."""
    tx = tx or Bind()
    bar = QtWidgets.QToolBar()
    bar.setIconSize(QtCore.QSize(16, 16))
    for key, text, tip in BUTTONS:
        act = bar.addAction("", lambda key=key: set_view(plotter, key, zoom))
        tx.add(act.setText, text)
        if tip:
            tx.add(act.setToolTip, tip)
    bar.addSeparator()
    persp = bar.addAction("")
    tx.add(persp.setText, "Phối cảnh")
    persp.setCheckable(True)

    def toggle(on):
        set_perspective(plotter.renderer.GetActiveCamera(), on)
        plotter.renderer.ResetCameraClippingRange()
        plotter.render()
    persp.toggled.connect(toggle)
    bar.addSeparator()
    label = QtWidgets.QLabel()
    tx.add(label.setText, " Màu nền: ")
    bar.addWidget(label)
    bg = PaletteButton(view_bg(), "Mặc định")
    tx.add(lambda t: (bg.btn_auto.setText(t), bg.set_color(bg.color)), "Mặc định")
    bg.changed.connect(set_view_bg)
    bar.addWidget(bg)
    bar.bg = bg
    _OPEN[bg] = plotter
    apply_bg(plotter)
    return bar
