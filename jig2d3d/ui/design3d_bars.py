"""Các thanh lệnh của cửa sổ Thiết kế 3D: dải thẻ Features / Sketch / Evaluate ở trên (CommandManager), thanh nhỏ nổi giữa mép trên khung
3D (heads-up), 2 nút ✓ ✗ ở góc phải trên khung 3D (confirmation corner). Nút nào cũng dùng QAction trong `window.acts`."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ..i18n import tr
from . import theme
from .design3d_popup import Floating
from .icons import load_icon

Q = QtCore.Qt


def drop_button(acts, icon: str = "") -> QtWidgets.QToolButton:
    """Nút thả xuống cho nhiều lệnh. Có `icon`: bấm là mở danh sách; không thì bấm chạy lệnh vừa dùng gần nhất trong nhóm."""
    b = QtWidgets.QToolButton()
    m = QtWidgets.QMenu(b)
    for a in acts:
        m.addSeparator() if a is None else m.addAction(a)
    b.setMenu(m)
    if icon:
        b.setIcon(load_icon(icon, size=20))
        b.setPopupMode(b.ToolButtonPopupMode.InstantPopup)
    else:
        b.setPopupMode(b.ToolButtonPopupMode.MenuButtonPopup)
        b.setDefaultAction(acts[0])
        for a in acts:
            a.triggered.connect(lambda *_, a=a: b.setDefaultAction(a))
    return b


def fill(bar: QtWidgets.QToolBar, layout, acts):
    """Xếp nút theo bố cục (xem design3d_cmd.py)."""
    for part in layout:
        if part is None:
            bar.addSeparator()
        elif isinstance(part, tuple):
            bar.addWidget(drop_button([acts[k] for k in part]))
        else:
            bar.addAction(acts[part])


def two_lines(text: str) -> str:
    """Ngắt tên dài thành 2 dòng ở khoảng trắng gần giữa nhất; tên ngắn thêm dòng trống để icon các nút ngang hàng."""
    gaps = [k for k, c in enumerate(text) if c == " "]
    if not gaps and len(text) > 4 and max(text) > "\u2e80":      # chữ Trung không có khoảng trắng
        return text[:(len(text) + 1) // 2] + "\n" + text[(len(text) + 1) // 2:]
    if len(text) < 9 or not gaps:
        return text + "\n "
    k = min(gaps, key=lambda k: abs(k - len(text) / 2))
    return text[:k] + "\n" + text[k + 1:]


class Ribbon(QtWidgets.QFrame):
    """Dải thẻ: hàng trên là tên thẻ + các nút file, hàng dưới là nút lớn của thẻ đang chọn."""

    def __init__(self, tabs, quick, acts):
        super().__init__()
        self.setObjectName("design3dRibbon")
        self.setStyleSheet(
            f"#design3dRibbon {{ background: {theme.SURFACE}; border-bottom: 1px solid {theme.BORDER}; }}"
            f"#design3dRibbon QToolBar {{ background: transparent; border: none; padding: 0; spacing: 1px; }}"
            f"#design3dRibbon #big QToolButton {{ min-height: 60px; min-width: 40px; padding: 2px 4px; font-size: 12px; }}"
            f"#design3dRibbon #big QToolButton[popupMode=\"1\"] {{ padding-right: 15px; }}"
            f"#design3dRibbon #quick QToolButton {{ min-height: 24px; padding: 0 5px; }}"
            f"#design3dRibbon #quick QToolButton[popupMode=\"1\"] {{ padding-right: 17px; }}"
            f"#design3dRibbon QToolButton::menu-button {{ border: none; width: 14px; }}"
            f"#design3dRibbon QToolButton::menu-button:hover {{ background: {theme.BORDER_LIGHT}; border-radius: 4px; }}"
            f"#design3dRibbon QTabBar {{ background: transparent; }}"
            f"#design3dRibbon QTabBar::tab {{ background: transparent; border: none; border-bottom: 2px solid transparent;"
            f" padding: 5px 16px; margin: 0; color: {theme.TEXT_MUTED}; font-weight: 600; min-width: 0; }}"
            f"#design3dRibbon QTabBar::tab:hover {{ color: {theme.TEXT}; }}"
            f"#design3dRibbon QTabBar::tab:selected {{ color: {theme.TEXT}; border-bottom-color: {theme.ACCENT}; }}")
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(6, 2, 6, 3)
        box.setSpacing(2)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(0)
        self.tabs = QtWidgets.QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setFocusPolicy(Q.NoFocus)
        top.addWidget(self.tabs)
        top.addStretch(1)
        self.quick = QtWidgets.QToolBar()
        self.quick.setObjectName("quick")
        self.quick.setIconSize(QtCore.QSize(18, 18))
        fill(self.quick, quick, acts)
        for key in ("step", "block"):
            self.quick.widgetForAction(acts[key]).setToolButtonStyle(Q.ToolButtonTextBesideIcon)
        top.addWidget(self.quick)
        box.addLayout(top)
        self.pages = QtWidgets.QStackedWidget()
        for name, layout in tabs:
            page = QtWidgets.QToolBar()
            page.setObjectName("big")
            page.setIconSize(QtCore.QSize(24, 24))
            page.setToolButtonStyle(Q.ToolButtonTextUnderIcon)
            fill(page, layout, acts)
            for b in page.findChildren(QtWidgets.QToolButton):
                b.setToolButtonStyle(Q.ToolButtonTextUnderIcon)
            self.tabs.addTab(name)
            self.pages.addWidget(page)
        box.addWidget(self.pages)
        self.tabs.currentChanged.connect(self.pages.setCurrentIndex)

    def fit_text(self):
        """Tên dài xuống dòng dưới icon như SolidWorks (chỉ ở nút lớn, menu vẫn 1 dòng). Gọi lại sau khi đổi ngôn ngữ."""
        for page in self.pages.findChildren(QtWidgets.QToolBar):
            for b in page.findChildren(QtWidgets.QToolButton):
                for a in (b.menu().actions() if b.menu() is not None else [b.defaultAction()]):
                    if a is not None:
                        a.setIconText(two_lines(a.text()))

    def quick_button(self, act) -> QtWidgets.QToolButton:
        return self.quick.widgetForAction(act)


class HeadsUp(Floating):
    """Thanh nhỏ giữa mép trên khung 3D: phóng, hướng nhìn, kiểu hiển thị, mặt cắt, ẩn / hiện."""
    MENUS = (("d3_v_iso", "Hướng nhìn"), ("d3_s_edges", "Kiểu hiển thị"), ("d3_section", "Mặt cắt"), ("d3_eye", "Ẩn / hiện"))

    def __init__(self, canvas, layout, acts):
        super().__init__(canvas)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(4, 2, 4, 2)
        row.setSpacing(1)
        self.drops, menus = [], iter(self.MENUS)
        for part in layout:
            if part is None:
                line = QtWidgets.QFrame()
                line.setFixedSize(1, 18)
                line.setStyleSheet(f"background: {theme.BORDER_LIGHT};")
                row.addWidget(line)
                continue
            if isinstance(part, tuple):
                icon, tip = next(menus)
                b = drop_button([k and acts[k] for k in part], icon)
                self.drops.append((b, tip))
            else:
                b = QtWidgets.QToolButton()
                b.setDefaultAction(acts[part])
                b.setToolButtonStyle(Q.ToolButtonIconOnly)
            b.setIconSize(QtCore.QSize(18, 18))
            b.setFocusPolicy(Q.NoFocus)
            row.addWidget(b)
        self.setStyleSheet(self.styleSheet() + "#design3dFloat QToolButton { min-height: 24px; min-width: 26px; }"
                           "#design3dFloat QToolButton[popupMode=\"2\"] { padding-right: 14px; }")
        self.apply_lang()

    def apply_lang(self):
        for b, tip in self.drops:
            b.setToolTip(tr(tip))

    def place(self, y: int = 6):
        self.adjustSize()
        self.move(max(4, (self.parentWidget().width() - self.width()) // 2), y)
        self.raise_()


class Strip(Floating):
    """Dải thông tin ngay dưới thanh nhỏ: vị trí mặt cắt, kết quả đo. Không có gì thì tự ẩn."""

    def __init__(self, canvas, *rows):
        super().__init__(canvas)
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(10, 5, 10, 5)
        self.rows = rows
        for r in rows:
            box.addWidget(r)

    def place(self, y: int):
        self.setVisible(any(not r.isHidden() for r in self.rows))
        area = self.parentWidget().width()
        self.setMaximumWidth(max(200, area - 160))
        self.adjustSize()
        self.move(max(4, (area - self.width()) // 2), y)
        self.raise_()


class _CornerButton(QtWidgets.QAbstractButton):
    def __init__(self, icon: str, color: str):
        super().__init__()
        self.setFixedSize(46, 46)
        self.setFocusPolicy(Q.NoFocus)
        self.setCursor(Q.PointingHandCursor)
        self.setIcon(load_icon(icon, color, 32))

    def enterEvent(self, ev):
        self.update()

    leaveEvent = enterEvent

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        hot = self.underMouse()
        p.setOpacity(1.0 if hot else 0.55)
        if hot:
            p.setPen(QtGui.QPen(QtGui.QColor(theme.BORDER_LIGHT), 1))
            p.setBrush(QtGui.QColor(theme.SURFACE))
            p.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        p.drawPixmap(7, 7, self.icon().pixmap(32, 32))
        p.end()


class Corner(QtWidgets.QWidget):
    """✓ / ✗ lớn, mờ ở góc phải trên khung 3D khi đang vẽ sketch hoặc nhập thông số."""

    def __init__(self, canvas, yes, no):
        super().__init__(canvas)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.ok, self.no = _CornerButton("d3_ok", "#12a150"), _CornerButton("d3_cancel", "#dc2f2f")
        self.ok.clicked.connect(yes)
        self.no.clicked.connect(no)
        row.addWidget(self.ok)
        row.addWidget(self.no)
        self.hide()

    def place(self, mode: str):
        self.setVisible(mode in ("sketch", "feature"))
        self.ok.setToolTip(tr("Xong sketch, về lại khối 3D") if mode == "sketch" else tr("Nhận (Enter)"))
        self.no.setToolTip(tr("Bỏ mọi thay đổi của sketch này") if mode == "sketch" else tr("Bỏ (Esc)"))
        self.adjustSize()
        self.move(self.parentWidget().width() - self.width() - 10, 6)
        self.raise_()
