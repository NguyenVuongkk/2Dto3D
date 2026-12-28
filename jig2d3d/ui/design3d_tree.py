"""Cây lệnh của cửa sổ Thiết kế 3D (như FeatureManager): mặt gốc, sketch, các bước, vạch lùi kéo được.

F2 hoặc bấm chậm vào dòng đang chọn để đổi tên tại chỗ; kéo dòng để đổi thứ tự; kéo vạch xanh để lùi. Mỗi dòng mang (loại, mã) ở `HOME`:
('plane', khoá | mã mặt tham chiếu) | ('item', mã) | ('origin', '') | ('roll', '')."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import part3d as p3
from ..i18n import tr
from . import theme
from .icons import load_icon

HOME = QtCore.Qt.UserRole
MARK = QtCore.Qt.UserRole + 1                               # dòng ứng với thứ đang rê chuột / chọn trên hình
Q = QtCore.Qt


class _Rows(QtWidgets.QStyledItemDelegate):
    """Vẽ vạch lùi và nền của dòng đang được chỉ tới từ khung 3D."""

    def paint(self, p, opt, index):
        what = index.data(HOME)
        if what and what[0] == "roll":
            r = opt.widget.viewport().rect()
            p.fillRect(QtCore.QRect(2, opt.rect.center().y() - 1, r.width() - 4, 4), QtGui.QColor(theme.ACCENT))
            return
        if index.data(MARK):
            p.fillRect(opt.rect, QtGui.QColor(theme.SURFACE_HOVER))
        super().paint(p, opt, index)

    def sizeHint(self, opt, index):
        what = index.data(HOME)
        return QtCore.QSize(10, 10) if what and what[0] == "roll" else super().sizeHint(opt, index)


class FeatureTree(QtWidgets.QTreeWidget):
    picked = QtCore.Signal(object, bool)                    # (loại, mã), đang giữ Ctrl / Shift
    opened = QtCore.Signal(object)                          # bấm đúp
    hovered = QtCore.Signal(object)                         # (loại, mã) hoặc None
    renamed = QtCore.Signal(str, str)
    dropped = QtCore.Signal(object, object)                 # dòng đang kéo, mã bước mà nó phải đứng TRƯỚC (None = cuối)
    menu_at = QtCore.Signal(object, QtCore.QPoint)

    def __init__(self, host, fixed: bool = False):
        """fixed: bản chỉ để bấm chọn (cây nổi trên khung 3D lúc đang nhập thông số)."""
        super().__init__()
        self.host = host
        self.fixed = fixed
        self._filling = False
        self._over = None
        self.rows: dict = {}                                # (loại, mã) -> dòng
        self.setHeaderHidden(True)
        self.setItemDelegate(_Rows(self))
        self.setMouseTracking(True)
        self.setIndentation(16)
        self.itemClicked.connect(lambda it: self._click(it))
        self.itemDoubleClicked.connect(lambda it: it.data(0, HOME) and self.opened.emit(it.data(0, HOME)))
        self.itemEntered.connect(lambda it: self._hover(it.data(0, HOME)))
        if fixed:
            self.setSelectionMode(self.SelectionMode.NoSelection)
            self.setFocusPolicy(Q.NoFocus)
            self.setEditTriggers(self.EditTrigger.NoEditTriggers)
            return
        self.setSelectionMode(self.SelectionMode.ExtendedSelection)
        self.setEditTriggers(self.EditTrigger.EditKeyPressed | self.EditTrigger.SelectedClicked)
        self.setDragDropMode(self.DragDropMode.InternalMove)
        self.setContextMenuPolicy(Q.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemChanged.connect(self._changed)

    # --- nội dung
    def fill(self, part, body, planes, active: int):
        """Dựng lại cây. planes: [(khoá, tên)] mặt gốc; active: số bước đầu còn hiệu lực (sau đó là phần đã lùi)."""
        self._filling = True
        at = self.verticalScrollBar().value()
        shut = {k for k, it in self.rows.items() if it.childCount() and not it.isExpanded()}
        self.clear()
        self.rows, self._over = {}, None
        root = QtWidgets.QTreeWidgetItem(self, [tr("Linh kiện")])
        root.setIcon(0, load_icon("d3_v_iso"))
        root.setFlags(Q.ItemIsEnabled | Q.ItemIsDropEnabled)
        for key, name in planes:
            self._row(root, ("plane", key), name, "d3_plane")
        self._row(root, ("origin", ""), tr("Gốc toạ độ"), "d3_origin")
        items = part.items
        owner = {}
        for x in items:
            if isinstance(x, p3.Feature) and x.sketch:
                owner.setdefault(x.sketch, x.id)
        shown = {x.id: k for k, x in enumerate(items)}
        inside = {}
        for x in items:
            if x.id in owner and owner[x.id] in shown:
                inside.setdefault(owner[x.id], []).append(x)
        bar = False
        for k, x in enumerate(items):
            if k >= active and not bar and not self.fixed and x.id not in owner:
                self._bar(root)
                bar = True
            if x.id in owner:
                continue
            it = self._step(root, x, body, k >= active)
            for s in inside.get(x.id, ()):                  # sketch nằm trong bước dùng nó đầu tiên
                self._step(it, s, body, shown[s.id] >= active)
        if not bar and not self.fixed:
            self._bar(root)
        self.expandAll()
        for k in shut & self.rows.keys():
            self.rows[k].setExpanded(False)
        self.verticalScrollBar().setValue(at)
        self._filling = False

    def _row(self, parent, what, text: str, icon: str):
        it = QtWidgets.QTreeWidgetItem(parent, [text])
        it.setData(0, HOME, what)
        it.setIcon(0, load_icon(icon))
        it.setFlags(Q.ItemIsEnabled | Q.ItemIsSelectable)
        self.rows[what] = it
        return it

    def _step(self, parent, x, body, gone: bool):
        ref = not isinstance(x, (p3.Sketch, p3.Feature))
        it = self._row(parent, ("plane" if ref else "item", x.id), x.name, x.icon)
        it.setFlags(it.flags() | Q.ItemIsEditable | Q.ItemIsDragEnabled)
        tip = self.host.item_tip(x)
        if gone or getattr(x, "off", False):
            it.setForeground(0, QtGui.QColor(theme.TEXT_DISABLED))
            it.setIcon(0, load_icon(x.icon, theme.TEXT_DISABLED))
            tip += "\n" + (tr("Đang nằm sau vạch lùi") if gone else tr("Đang tạm tắt"))
        elif x.id in body.errors:
            it.setForeground(0, QtGui.QColor(theme.ERROR))
            it.setIcon(0, load_icon("d3_warn", theme.ERROR))
            tip += "\n⚠ " + tr(body.errors[x.id])
        elif not getattr(x, "visible", True):
            it.setForeground(0, QtGui.QColor(theme.TEXT_MUTED))
        it.setToolTip(0, tip)
        return it

    def _bar(self, root):
        it = QtWidgets.QTreeWidgetItem(root, [""])
        it.setData(0, HOME, ("roll", ""))
        it.setFlags(Q.ItemIsEnabled | Q.ItemIsSelectable | Q.ItemIsDragEnabled)      # Qt chỉ kéo được dòng chọn được
        it.setToolTip(0, tr("Vạch lùi: kéo lên để xem khối như lúc chưa có các bước bên dưới"))

    def mark(self, whats, chosen):
        """Đánh dấu các dòng ứng với thứ đang rê trên hình; chọn (bôi xanh) các dòng `chosen`."""
        self._filling = True
        for what, it in self.rows.items():
            on = what in whats
            if bool(it.data(0, MARK)) != on:
                it.setData(0, MARK, on)
            if it.isSelected() != (what in chosen):
                it.setSelected(what in chosen)
        self._filling = False

    def rename(self, what):
        """Mở ô đổi tên ngay trong cây."""
        it = self.rows.get(what)
        if it is not None:
            self.scrollToItem(it)
            self.setCurrentItem(it)
            self.editItem(it, 0)

    # --- thao tác
    def _click(self, it):
        what = it.data(0, HOME)
        if what and what[0] not in ("roll", "origin"):
            more = bool(QtWidgets.QApplication.keyboardModifiers() & (Q.ControlModifier | Q.ShiftModifier))
            self.picked.emit(what, more)

    def _hover(self, what):
        if what != self._over:
            self._over = what
            self.hovered.emit(what)

    def leaveEvent(self, ev):
        self._hover(None)
        super().leaveEvent(ev)

    def mouseMoveEvent(self, ev):
        if self.itemAt(ev.position().toPoint()) is None:
            self._hover(None)
        super().mouseMoveEvent(ev)

    def _changed(self, it):
        what = it.data(0, HOME)
        if not self._filling and what and what[0] in ("item", "plane"):
            name = it.text(0)                               # đổi tên xong là dựng lại cây: đợi ô nhập đóng hẳn đã
            QtCore.QTimer.singleShot(0, self, lambda: self.renamed.emit(what[1], name))

    def _menu(self, pos):
        it = self.itemAt(pos)
        what = it.data(0, HOME) if it is not None else None
        if what and what[0] not in ("roll", "origin"):
            self.menu_at.emit(what, self.viewport().mapToGlobal(pos))

    def chosen(self) -> list:
        """(loại, mã) các dòng đang bôi chọn, từ trên xuống."""
        return [w for w, it in self.rows.items() if it.isSelected()]

    def keyPressEvent(self, ev):
        if ev.key() in (Q.Key_F2, Q.Key_Up, Q.Key_Down, Q.Key_Left, Q.Key_Right, Q.Key_Home, Q.Key_End) or self.fixed:
            super().keyPressEvent(ev)
        elif not self.host.key_press(ev):
            ev.ignore()

    # --- kéo thả
    def dragMoveEvent(self, ev):
        super().dragMoveEvent(ev)
        if ev.source() is self and self.target(ev.position().toPoint()) is not False:
            ev.setDropAction(Q.MoveAction)
            ev.accept()
        else:
            ev.ignore()

    def target(self, pos):
        """Mã bước phải đứng ngay sau chỗ thả; None = cuối cây; False = không thả ở đây được."""
        it = self.itemAt(pos)
        if it is None:
            return None
        while it.parent() is not None and it.parent().parent() is not None:      # sketch con: tính theo bước mẹ
            it = it.parent()
        root = self.topLevelItem(0)
        if it is root:
            return False
        k = root.indexOfChild(it) + (pos.y() > self.visualItemRect(it).center().y())
        for j in range(k, root.childCount()):
            what = root.child(j).data(0, HOME)
            if what[1] and what[1] not in p3.BASE:
                return what[1]
        return None

    def dropEvent(self, ev):
        it, at = self.currentItem(), self.target(ev.position().toPoint())
        ev.setDropAction(Q.IgnoreAction)                    # tự đổi thứ tự trong Part rồi dựng lại cây, không để Qt dời dòng
        ev.accept()
        if it is not None and at is not False:
            what = it.data(0, HOME)
            QtCore.QTimer.singleShot(0, self, lambda: self.dropped.emit(what, at))
