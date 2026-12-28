"""Lớp vẽ đè 2D trên khung 3D của cửa sổ Thiết kế 3D (kích thước, ký hiệu ràng buộc, vòng chuột phải…), vẽ bằng QPainter nên chữ rõ
và có dấu. Không nhận chuột: mọi sự kiện vẫn đi vào khung 3D.
"""
from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6 import QtCore, QtGui, QtWidgets

LOG = logging.getLogger("jig2d3d")


class Overlay(QtWidgets.QWidget):
    def __init__(self, view):
        super().__init__(view.canvas)
        self.view = view
        self.layers: dict[str, Callable] = {}               # tên lớp -> fn(painter, view); vẽ theo thứ tự thêm vào
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        self.setAttribute(QtCore.Qt.WA_NoSystemBackground)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.setGeometry(view.canvas.rect())
        view.canvas.installEventFilter(self)
        view.plotter.renderer.AddObserver("EndEvent", lambda *_: self.layers and self.update())      # xoay / phóng: vẽ lại theo
        self.show()

    def put(self, name: str, fn: Callable | None):
        """Thay (None = bỏ) 1 lớp vẽ. fn dùng view.to_px(điểm 3D) để ra toạ độ px."""
        if fn is None:
            if self.layers.pop(name, None) is None:
                return
        else:
            self.layers[name] = fn
        self.update()

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Resize:
            self.setGeometry(obj.rect())
        return False

    def paintEvent(self, _):
        if not self.layers:
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        for name, fn in list(self.layers.items()):
            p.save()
            try:
                fn(p, self.view)
            except Exception:                               # để lọt ra ngoài lúc đang vẽ thì Qt sập: bỏ lớp hỏng
                LOG.exception("Lỗi vẽ lớp %s", name)
                self.layers.pop(name, None)
            p.restore()
        p.end()
