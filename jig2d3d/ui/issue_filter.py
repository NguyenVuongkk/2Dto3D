"""Hàng nút phân loại phía trên danh sách báo lỗi của bộ lắp ghép: bấm nút nào chỉ hiện loại đó, kèm số dòng."""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..i18n import tr
from . import theme

KIND_ROLE = QtCore.Qt.UserRole + 2       # loại báo lỗi của 1 dòng; dòng không ghi loại (thông báo tạm) thì luôn hiện
ALL, SHAPE, HIT, ERROR, WARN = "", "shape", "hit", "error", "warning"
NAMES = {
    ALL: ("Tất cả", "Hiện mọi báo lỗi và cảnh báo"),
    SHAPE: ("Không dựng được hình", "Chỉ hiện các block không dựng được khối 3D (hoặc phải dựng tạm theo hình 2D)"),
    HIT: ("Chồng thể tích", "Chỉ hiện các cặp linh kiện chạm nhau, chồng thể tích"),
    ERROR: ("Lỗi khác", "Chỉ hiện các lỗi còn lại"),
    WARN: ("Cảnh báo khác", "Chỉ hiện cảnh báo và thông tin"),
}


def kind_of(issue) -> str:
    """Loại của 1 Issue; lỗi không ghi `kind` là lỗi khác, còn lại là cảnh báo."""
    if issue.level != "error":
        return WARN
    return issue.kind if issue.kind in (SHAPE, HIT) else ERROR


class IssueFilter(QtWidgets.QWidget):
    changed = QtCore.Signal()               # vừa đổi loại đang xem

    def __init__(self, listw: QtWidgets.QListWidget, parent=None):
        super().__init__(parent)
        self.listw, self.kind = listw, ALL
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.group = QtWidgets.QButtonGroup(self)
        self.buttons: dict[str, QtWidgets.QToolButton] = {}
        for kind in NAMES:
            b = QtWidgets.QToolButton(self)
            b.setCheckable(True)
            theme.set_prop(b, boxed=True)
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            b.setMinimumWidth(40)           # cột hẹp thì nút co lại, không đẩy rộng cả cột (chữ đủ ở lời nhắc)
            b.clicked.connect(lambda _=False, k=kind: self.show_kind(k))
            self.group.addButton(b)
            self.buttons[kind] = b
            lay.addWidget(b)                # rộng theo chữ, không chia đều
        self.apply()

    def show_kind(self, kind: str):
        self.kind = kind
        self.listw.clearSelection()         # dòng sắp bị ẩn mà còn chọn thì nút Bỏ qua lỗi vẫn sáng
        self.apply()
        self.listw.scrollToTop()
        self.changed.emit()

    def apply(self):
        """Đếm lại và ẩn / hiện từng dòng. Gọi sau mỗi lần nạp lại danh sách; loại đang xem đã hết thì về Tất cả."""
        items = [self.listw.item(r) for r in range(self.listw.count())]
        kinds = [it.data(KIND_ROLE) for it in items]
        count = {k: kinds.count(k) for k in NAMES}
        count[ALL] = sum(k is not None for k in kinds)
        if not count[self.kind]:
            self.kind = ALL
        for kind, b in self.buttons.items():
            name, tip = NAMES[kind]
            b.setText(f"{tr(name)} ({count[kind]})")
            b.setToolTip(f"{b.text()}\n{tr(tip)}")
            b.setEnabled(count[kind] > 0)
            b.setChecked(kind == self.kind)
        for it, k in zip(items, kinds):
            it.setHidden(self.kind != ALL and k is not None and k != self.kind)
