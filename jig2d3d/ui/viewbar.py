"""Thanh chọn góc nhìn dùng chung cho mọi khung 3D: 6 hướng nhìn thẳng, ISO và bật/tắt phối cảnh."""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..i18n import Bind, tr
from .nav3d import set_perspective, set_view

BUTTONS = (("TOP", "Trên", "Mặt trước (mặt F)"), ("BOTTOM", "Dưới", "Mặt sau (mặt B)"), ("FRONT", "Trước", ""),
           ("BACK", "Sau", ""), ("LEFT", "Trái", ""), ("RIGHT", "Phải", ""), ("ISO", "ISO", ""))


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
    return bar
