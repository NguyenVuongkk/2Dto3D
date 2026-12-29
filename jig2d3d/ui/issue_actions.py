"""Bỏ qua / hiện lại báo lỗi trên 1 danh sách: hàng 2 nút, menu chuột phải và phím Delete."""
from __future__ import annotations

import traceback

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import ignored
from ..i18n import tr

ISSUE_ROLE = QtCore.Qt.UserRole + 1      # số thứ tự trong owner.issues (hoặc danh sách số thứ tự khi 1 dòng gộp nhiều báo lỗi)


class _WrapDelegate(QtWidgets.QStyledItemDelegate):
    """Tính ngắt dòng theo bề rộng đã trừ sẵn thanh cuộn. Qt tính lúc chưa có thanh cuộn: thanh cuộn hiện ra thì câu dài
    không còn vừa 1 dòng, phần cuối bị thay bằng '…'."""

    def sizeHint(self, option, index):
        lw = self.parent()
        bar = lw.verticalScrollBar()
        w = lw.viewport().width() - (0 if bar.isVisible() else bar.sizeHint().width())
        opt = QtWidgets.QStyleOptionViewItem(option)
        opt.rect = QtCore.QRect(0, 0, max(w - 10, 60), 10)        # 10: lề QListWidget::item trong theme.py
        return QtCore.QSize(max(w, 60), super().sizeHint(opt, index).height())


class IssueActions(QtWidgets.QWidget):
    changed = QtCore.Signal()           # danh sách báo lỗi vừa đổi -> nơi dùng vẽ lại

    def __init__(self, listw: QtWidgets.QListWidget, target):
        """target() -> (owner, đường dẫn DXF) hoặc None; owner là JigModel / Assembly."""
        super().__init__(listw)         # có cha ngay từ đầu: update_state() bên dưới gọi setVisible, không cha thì loé 1 cửa sổ
        self.listw, self.target = listw, target
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.btn_dismiss = QtWidgets.QPushButton()
        self.btn_dismiss.clicked.connect(self.dismiss)
        self.btn_restore = QtWidgets.QPushButton()
        self.btn_restore.clicked.connect(self.restore)
        lay.addWidget(self.btn_dismiss)
        lay.addWidget(self.btn_restore)
        lay.addStretch(1)

        listw.setItemDelegate(_WrapDelegate(listw))
        listw.setResizeMode(QtWidgets.QListView.Adjust)       # hẹp lại thì ngắt dòng lại, không cắt cuối câu
        listw.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        listw.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        listw.itemSelectionChanged.connect(self.update_state)
        listw.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        listw.customContextMenuRequested.connect(self._menu)
        sc = QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Delete), listw)
        sc.setContext(QtCore.Qt.WidgetShortcut)
        sc.activated.connect(self.dismiss)
        self.update_state()

    def _selected(self) -> list:
        t = self.target()
        if t is None:
            return []
        owner = t[0]
        rows = []
        for it in self.listw.selectedItems():
            if it.isHidden():                       # đang lọc theo loại: Ctrl+A vẫn chọn cả dòng ẩn
                continue
            d = it.data(ISSUE_ROLE)                 # 1 dòng có thể gộp nhiều báo lỗi cùng nội dung
            rows += d if isinstance(d, list) else [d]
        return [owner.issues[r] for r in rows if r is not None and r < len(owner.issues)]

    def update_state(self):
        t = self.target()
        hidden = len(t[0].ignored) if t else 0
        self.btn_dismiss.setText(tr("Bỏ qua lỗi đã chọn"))
        self.btn_dismiss.setToolTip(tr("Ẩn báo lỗi bạn cho là không phải lỗi (phím Delete). "
                                       "Được nhớ theo bản vẽ này."))
        self.btn_dismiss.setEnabled(bool(self._selected()))
        self.btn_restore.setText(tr("Hiện lại lỗi đã bỏ qua ({n})", n=hidden))
        self.btn_restore.setVisible(hidden > 0)
        self.setVisible(bool(t) and bool(t[0].issues or hidden))

    def _run(self, action, *args):
        t = self.target()
        if t is None:
            return
        try:
            action(*t, *args)
        except OSError as e:            # vẫn ẩn trên màn hình, chỉ không nhớ được cho lần sau
            traceback.print_exc()
            QtWidgets.QMessageBox.warning(self, tr("Bỏ qua lỗi"), tr("Không lưu được danh sách bỏ qua: {e}", e=e))
        self.changed.emit()

    def dismiss(self):
        picked = self._selected()
        if picked:
            self._run(ignored.dismiss, picked)

    def restore(self):
        self._run(ignored.restore)

    def _menu(self, pos):
        item = self.listw.itemAt(pos)
        if item is not None and not item.isSelected():
            self.listw.clearSelection()
            item.setSelected(True)
        menu = QtWidgets.QMenu(self)
        a = menu.addAction(tr("Bỏ qua lỗi đã chọn"), self.dismiss)
        a.setEnabled(bool(self._selected()))
        t = self.target()
        if t and t[0].ignored:
            menu.addAction(tr("Hiện lại lỗi đã bỏ qua ({n})", n=len(t[0].ignored)), self.restore)
        menu.exec(self.listw.viewport().mapToGlobal(pos))
