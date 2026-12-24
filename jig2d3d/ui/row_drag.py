"""Kéo thả bằng chuột để đổi thứ tự dòng của bảng BOM (bảng có ô nhập liệu nên không dùng kéo thả sẵn của Qt:
cách đó làm mất ô nhập liệu của dòng bị kéo).

Nhấn giữ ở cột số thứ tự hoặc ở ô chữ rồi kéo lên / xuống, vạch xanh chỉ chỗ sẽ thả; Esc = thôi không đổi.
Bấm chọn dòng rồi Ctrl + ↑ / ↓ cũng đổi chỗ được.
"""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..i18n import tr
from . import theme

EDGE = 36            # px – kéo tới sát mép khung cuộn chừng này thì tự cuộn
STEP = 14            # px mỗi nhịp tự cuộn


class RowDrag(QtCore.QObject):
    """Gắn vào 1 QTableWidget. Chỉ báo người dùng muốn chuyển dòng nào tới đâu, bảng tự sắp lại."""
    moved = QtCore.Signal(int, int)          # (dòng đang kéo, vị trí mới của nó)

    def __init__(self, table: QtWidgets.QTableWidget):
        super().__init__(table)
        self.table = table
        self._row = -1                       # dòng đang nhấn giữ
        self._from = self._at = QtCore.QPoint()      # chỗ nhấn / chỗ chuột hiện tại, toạ độ màn hình
        self._on = False                     # đã kéo đủ xa để tính là kéo
        self._dead = False                   # vừa huỷ kéo, nút chuột còn đang nhấn
        head = table.verticalHeader()
        head.setVisible(True)
        head.setDefaultAlignment(QtCore.Qt.AlignCenter)
        head.setFixedWidth(head.fontMetrics().horizontalAdvance("000") + 14)      # mọi bảng bằng nhau thì cột mới thẳng hàng
        head.setToolTip(tr("Số thứ tự in trên PDF. Kéo lên / xuống để đổi thứ tự dòng"))
        head.viewport().setCursor(QtCore.Qt.OpenHandCursor)
        self.line = QtWidgets.QWidget(table.viewport())
        self.line.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        self.line.setAttribute(QtCore.Qt.WA_StyledBackground)
        self.line.setStyleSheet(f"background-color: {theme.ACCENT_HOVER};")
        self.line.hide()
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(25)
        self._timer.timeout.connect(self._scroll)
        for w in (table, table.viewport(), head.viewport()):
            w.installEventFilter(self)

    # ---- sự kiện chuột / phím
    def eventFilter(self, obj, e):
        kind = e.type()
        if obj is self.table:
            if kind == QtCore.QEvent.Hide:
                self._stop()
            return kind == QtCore.QEvent.KeyPress and self._key(e)
        if kind in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonDblClick):
            if self._on:                     # bấm thêm nút chuột khác giữa chừng: thôi
                self._cancel()
                return True
            if e.button() == QtCore.Qt.LeftButton:
                self._dead = False
                self._from = self._at = e.globalPosition().toPoint()
                self._row = self.table.rowAt(self._y())
        elif self._dead and kind in (QtCore.QEvent.MouseMove, QtCore.QEvent.MouseButtonRelease):
            if kind == QtCore.QEvent.MouseButtonRelease and e.button() == QtCore.Qt.LeftButton:
                self._dead = False
            return True                      # đã thôi kéo: nhả chuột trên ô tích không được đổi dấu tích
        elif kind == QtCore.QEvent.MouseMove and self._row >= 0 and e.buttons() & QtCore.Qt.LeftButton:
            self._at = e.globalPosition().toPoint()
            if not self._on and abs(self._at.y() - self._from.y()) >= QtWidgets.QApplication.startDragDistance():
                self._start()
            if self._on:
                self._show_line()
            return True                      # Qt không được đổi dòng chọn theo chuột đang kéo
        elif kind == QtCore.QEvent.MouseButtonRelease and e.button() == QtCore.Qt.LeftButton:
            row, on = self._row, self._on
            self._at = e.globalPosition().toPoint()
            to = self._gap() if on else row
            self._stop()
            if on:
                to -= to > row               # rút dòng ra thì các dòng dưới nó dồn lên 1
                if to != row:                # đợi Qt xử lý xong sự kiện chuột rồi mới dựng lại bảng
                    QtCore.QTimer.singleShot(0, self, lambda: self.moved.emit(row, to))
                return True                  # thả trên ô tích không được đổi dấu tích
        return False

    def _key(self, e) -> bool:
        if self._on:
            if e.key() == QtCore.Qt.Key_Escape:      # không để Esc đóng cả cửa sổ
                self._cancel()
            return True
        if e.modifiers() & QtCore.Qt.ControlModifier and e.key() in (QtCore.Qt.Key_Up, QtCore.Qt.Key_Down):
            self.step(-1 if e.key() == QtCore.Qt.Key_Up else 1)
            return True
        return False

    def step(self, by: int):
        """Chuyển dòng đang chọn lên (-1) / xuống (1) 1 nấc."""
        rows = self.table.selectionModel().selectedRows()
        if rows and 0 <= rows[0].row() + by < self.table.rowCount():
            self.moved.emit(rows[0].row(), rows[0].row() + by)

    # ---- trong lúc kéo
    def _start(self):
        self._on = True
        self.table.setFocus()
        self.table.selectRow(self._row)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.ClosedHandCursor)
        self._timer.start()

    def _stop(self):
        if self._on:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._row, self._on = -1, False
        self._timer.stop()
        self.line.hide()

    def _cancel(self):
        self._stop()
        self._dead = True                    # nuốt nốt sự kiện chuột tới khi nhả nút trái

    def _y(self) -> int:
        return self.table.viewport().mapFromGlobal(self._at).y()

    def _gap(self) -> int:
        """Khe giữa 2 dòng gần chuột nhất: 0 = trên dòng đầu, rowCount = dưới dòng cuối."""
        y = self._y()
        row = self.table.rowAt(y)
        if row < 0:
            return 0 if y < 0 else self.table.rowCount()
        return row + int(y > self.table.rowViewportPosition(row) + self.table.rowHeight(row) / 2)

    def _show_line(self):
        gap, n = self._gap(), self.table.rowCount()
        y = (self.table.rowViewportPosition(gap) if gap < n
             else self.table.rowViewportPosition(n - 1) + self.table.rowHeight(n - 1))
        self.line.setGeometry(0, max(y - 2, 0), self.table.viewport().width(), 4)
        self.line.show()
        self.line.raise_()

    def _scroll(self):
        """Bảng cao bằng số dòng và nằm trong khung cuộn của cửa sổ: kéo tới mép khung thì cuộn khung đó."""
        area = self.table.parentWidget()
        while area is not None and not isinstance(area, QtWidgets.QScrollArea):
            area = area.parentWidget()
        if area is None:
            return
        y, h = area.viewport().mapFromGlobal(self._at).y(), area.viewport().height()
        by = -STEP if y < EDGE else STEP if y > h - EDGE else 0
        if by:
            bar = area.verticalScrollBar()
            bar.setValue(bar.value() + by)
            self._show_line()
