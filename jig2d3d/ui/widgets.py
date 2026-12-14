"""Ô điều khiển nhỏ dùng chung, không kéo theo thư viện nặng."""
from __future__ import annotations

from PySide6 import QtWidgets


class NoWheelCombo(QtWidgets.QComboBox):
    """Ô chọn loại trong bảng: bỏ qua con lăn chuột để cuộn bảng không vô tình đổi loại."""

    def wheelEvent(self, e):
        e.ignore()
