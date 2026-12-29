"""Bộ giao diện chung (bảng màu + QSS toàn cục) cho toàn bộ cửa sổ và hộp thoại Jig 2D → 3D."""
from __future__ import annotations

import os
import tempfile

from PySide6 import QtCore, QtGui, QtWidgets

# ------------------------------------------------------------------ bảng màu chuẩn
BG = "#1e232b"                # nền chính cửa sổ / hộp thoại
SURFACE = "#272e38"           # khung, thanh công cụ, nút, thẻ
SURFACE_ALT = "#232933"       # nền xen kẽ / tab phụ
SURFACE_HOVER = "#313a47"     # rê chuột lên nút / dòng
SURFACE_PRESSED = "#1a1f27"   # trạng thái bấm nút
INPUT_BG = "#161b22"          # nền ô nhập liệu, bảng, danh sách
BORDER = "#374151"            # viền chuẩn
BORDER_LIGHT = "#4b5563"      # viền khi rê chuột
BORDER_SUBTLE = "#2d3542"     # đường kẻ nhẹ trong bảng / danh sách

TEXT = "#e6edf3"              # chữ chính
TEXT_MUTED = "#8b98a9"        # chữ phụ, ghi chú, layer bỏ qua
TEXT_DISABLED = "#6b7686"     # chữ khi bị khoá

ACCENT = "#3b82f6"            # màu nhấn chính
ACCENT_HOVER = "#60a5fa"      # màu nhấn khi rê chuột
ACCENT_PRESSED = "#2563eb"    # màu nhấn khi bấm
ACCENT_SOFT = "#24344d"       # nền dòng đang chọn / nút bật

SUCCESS = "#34d399"           # đạt, khối lượng, chế độ DXF
WARNING = "#fbbf24"           # cảnh báo
WARNING_BG = "#332a18"        # nền dải thông báo cảnh báo
WARNING_BORDER = "#b45309"    # viền dải cảnh báo
ERROR = "#f87171"             # lỗi
INFO = "#60a5fa"              # thông tin

VIEW2D_BG = "#1b2028"         # nền bản vẽ 2D
VIEW3D_BG = "#181d24"         # nền đáy khung 3D

LEVEL_COLORS = {
    "error": ERROR,
    "warning": WARNING,
    "info": TEXT_MUTED,
}

# ------------------------------------------------------------------ QSS toàn cục
STYLESHEET = f"""
/* ==== nền và chữ mặc định ==== */
QWidget {{
    color: {TEXT};
    font-family: "Segoe UI", "Microsoft YaHei UI", sans-serif;
    font-size: 13px;
}}
QMainWindow, QDialog {{
    background-color: {BG};
}}
QWidget:disabled {{
    color: {TEXT_DISABLED};
}}

/* ==== thanh công cụ ==== */
QToolBar {{
    background-color: {SURFACE};
    border: none;
    border-bottom: 1px solid {BORDER};
    spacing: 2px;
    padding: 3px 6px;
}}
QToolBar::separator {{
    background-color: {BORDER};
    width: 1px;
    margin: 4px 4px;
}}
QToolButton {{
    background-color: transparent;
    color: {TEXT};
    border: 1px solid transparent;
    border-radius: 6px;
    min-height: 30px;
    padding: 0 6px;
}}
QToolButton[boxed="true"] {{      /* nút lọc báo lỗi: có viền như nút thường */
    background-color: {SURFACE};
    border-color: {BORDER};
    min-height: 24px;
    padding: 0 4px;
}}
QToolButton:hover {{
    background-color: {SURFACE_HOVER};
    border-color: {BORDER};
}}
QToolButton:pressed {{
    background-color: {SURFACE_PRESSED};
}}
QToolButton:checked {{
    background-color: {ACCENT_SOFT};
    border-color: {ACCENT};
    color: {TEXT};
}}
QToolButton:disabled {{
    color: {TEXT_DISABLED};
    background-color: transparent;
    border-color: transparent;
}}
QToolButton[popupMode="2"] {{
    padding-right: 18px;
}}
QToolButton::menu-indicator {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    right: 5px;
    width: 8px;
    height: 8px;
}}
QToolButton[primary="true"] {{
    background-color: {ACCENT};
    border-color: {ACCENT};
    color: #ffffff;
    font-weight: 600;
}}
QToolButton[primary="true"]:hover {{
    background-color: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QToolButton[primary="true"]:pressed {{
    background-color: {ACCENT_PRESSED};
    border-color: {ACCENT_PRESSED};
}}
QToolButton[primary="true"]:disabled {{
    background-color: {SURFACE_ALT};
    border-color: {BORDER};
    color: {TEXT_DISABLED};
}}
QLineEdit QToolButton {{     /* nút ✕ xoá nhanh trong ô nhập: theo cỡ mặc định, cao như nút thường thì bị lệch xuống */
    min-height: 0;
}}

/* ==== nút bấm ==== */
QPushButton {{
    background-color: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    min-height: 30px;
    padding: 0 12px;
}}
QPushButton:hover {{
    background-color: {SURFACE_HOVER};
    border-color: {BORDER_LIGHT};
}}
QPushButton:pressed {{
    background-color: {SURFACE_PRESSED};
    border-color: {ACCENT};
}}
QPushButton:focus {{
    border-color: {ACCENT};
}}
QPushButton:disabled {{
    background-color: {SURFACE_ALT};
    border-color: {BORDER_SUBTLE};
    color: {TEXT_DISABLED};
}}
QPushButton[primary="true"], QPushButton:default {{
    background-color: {ACCENT};
    border-color: {ACCENT};
    color: #ffffff;
}}
/* chữ đậm chỉ đặt theo thuộc tính: đặt ở :default thì Qt không tính vào bề rộng nút -> chữ bị cắt */
QPushButton[primary="true"] {{
    font-weight: 600;
}}
QPushButton[primary="true"]:hover, QPushButton:default:hover {{
    background-color: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton[primary="true"]:pressed, QPushButton:default:pressed {{
    background-color: {ACCENT_PRESSED};
    border-color: {ACCENT_PRESSED};
}}
QPushButton[primary="true"]:disabled, QPushButton:default:disabled {{
    background-color: {SURFACE_ALT};
    border-color: {BORDER};
    color: {TEXT_DISABLED};
}}

/* ==== ô nhập liệu, spinbox, combobox ==== */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit {{
    background-color: {INPUT_BG};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    min-height: 28px;
    padding: 0 8px;
    selection-background-color: {ACCENT};
    selection-color: #ffffff;
}}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover, QDateEdit:hover {{
    border-color: {BORDER_LIGHT};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QDateEdit:focus {{
    border-color: {ACCENT};
}}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled, QDateEdit:disabled {{
    background-color: {SURFACE_ALT};
    border-color: {BORDER_SUBTLE};
    color: {TEXT_DISABLED};
}}
QComboBox {{
    padding-right: 22px;
}}
QSpinBox, QDoubleSpinBox {{
    padding-right: 22px;
}}
QComboBox::drop-down, QDateEdit::drop-down {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 22px;
    border: none;
    border-left: 1px solid {BORDER_SUBTLE};
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
    background-color: transparent;
}}
QComboBox::drop-down:hover, QDateEdit::drop-down:hover {{
    background-color: {SURFACE_HOVER};
}}
QComboBox::down-arrow, QDateEdit::down-arrow {{
    image: url("{{ARROW_DOWN}}");
    width: 10px;
    height: 10px;
}}
QComboBox::down-arrow:disabled, QDateEdit::down-arrow:disabled {{
    image: url("{{ARROW_DOWN_DIS}}");
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 18px;
    border: none;
    border-left: 1px solid {BORDER_SUBTLE};
    border-bottom: 1px solid {BORDER_SUBTLE};
    border-top-right-radius: 5px;
    background-color: {SURFACE};
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: padding;
    subcontrol-position: bottom right;
    width: 18px;
    border: none;
    border-left: 1px solid {BORDER_SUBTLE};
    border-bottom-right-radius: 5px;
    background-color: {SURFACE};
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: {SURFACE_HOVER};
}}
QSpinBox::up-button:disabled, QDoubleSpinBox::up-button:disabled,
QSpinBox::down-button:disabled, QDoubleSpinBox::down-button:disabled {{
    background-color: {SURFACE_ALT};
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url("{{ARROW_UP}}");
    width: 8px;
    height: 8px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url("{{ARROW_DOWN}}");
    width: 8px;
    height: 8px;
}}
QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled {{
    image: url("{{ARROW_UP_DIS}}");
}}
QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled {{
    image: url("{{ARROW_DOWN_DIS}}");
}}
QComboBox QAbstractItemView {{
    background-color: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px;
    selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT};
    outline: none;
}}
QTableWidget QComboBox {{
    min-height: 24px;
    border-radius: 4px;
    padding: 0 18px 0 6px;
}}
QTableWidget QDoubleSpinBox, QTableWidget QSpinBox {{
    min-height: 24px;
    border-radius: 4px;
    padding: 0 18px 0 4px;
}}
QTableWidget QComboBox::drop-down,
QTableWidget QSpinBox::up-button, QTableWidget QSpinBox::down-button,
QTableWidget QDoubleSpinBox::up-button, QTableWidget QDoubleSpinBox::down-button {{
    width: 16px;
}}

/* ==== hộp kiểm ==== */
QCheckBox {{
    spacing: 6px;
}}
QCheckBox:disabled {{
    color: {TEXT_DISABLED};
}}

/* ==== bảng & danh sách ==== */
QTableWidget, QListWidget {{
    background-color: {INPUT_BG};
    alternate-background-color: {SURFACE_ALT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    gridline-color: {BORDER_SUBTLE};
    outline: none;
}}
QTableWidget::item, QListWidget::item {{
    padding: 3px 4px;
}}
QTableWidget::item:selected, QListWidget::item:selected {{
    background-color: {ACCENT_SOFT};
    color: {TEXT};
}}
QTableWidget::item:hover, QListWidget::item:hover {{
    background-color: {SURFACE_ALT};
}}
QHeaderView::section {{
    background-color: {SURFACE};
    color: {TEXT_MUTED};
    font-weight: 600;
    border: none;
    border-right: 1px solid {BORDER_SUBTLE};
    border-bottom: 1px solid {BORDER};
    padding: 5px 4px;
}}
QTableCornerButton::section {{
    background-color: {SURFACE};
    border: none;
    border-bottom: 1px solid {BORDER};
}}

/* ==== tab ==== */
QTabWidget::pane {{
    background-color: {BG};
    border: 1px solid {BORDER};
    border-radius: 6px;
    top: -1px;
}}
QTabBar::tab {{
    background-color: {SURFACE_ALT};
    color: {TEXT_MUTED};
    border: 1px solid {BORDER};
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    min-height: 28px;
    padding: 4px 16px;
    margin-right: 4px;
}}
QTabBar::tab:hover {{
    background-color: {SURFACE_HOVER};
    color: {TEXT};
}}
QTabBar::tab:selected {{
    background-color: {SURFACE};
    color: {TEXT};
    font-weight: 600;
    border-top: 2px solid {ACCENT};
}}

/* ==== menu & tooltip ==== */
QMenu {{
    background-color: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 16px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: {ACCENT_SOFT};
}}
QMenu::item:disabled {{
    color: {TEXT_DISABLED};
}}
QMenu::separator {{
    height: 1px;
    background-color: {BORDER};
    margin: 4px 8px;
}}
QToolTip {{
    background-color: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER_LIGHT};
    border-radius: 6px;
    padding: 6px 8px;
}}

/* ==== thanh trượt, thanh cuộn, thanh chia, thanh trạng thái, tiến trình ==== */
QSlider::groove:horizontal {{
    height: 6px;
    background-color: {INPUT_BG};
    border: 1px solid {BORDER};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background-color: {ACCENT};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background-color: {TEXT};
    border: 2px solid {ACCENT};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{
    background-color: #ffffff;
    border-color: {ACCENT_HOVER};
}}

QScrollBar:vertical {{
    background-color: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background-color: {BORDER};
    min-height: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {BORDER_LIGHT};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
    height: 0;
}}
QScrollBar:horizontal {{
    background-color: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background-color: {BORDER};
    min-width: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:horizontal:hover {{
    background-color: {BORDER_LIGHT};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: none;
    width: 0;
}}

QSplitter::handle {{
    background-color: {BORDER_SUBTLE};
}}
QSplitter::handle:horizontal {{
    width: 2px;
    margin: 0 2px;
}}
QSplitter::handle:vertical {{
    height: 2px;
    margin: 2px 0;
}}
QSplitter::handle:hover {{
    background-color: {ACCENT};
}}

QStatusBar {{
    background-color: {SURFACE};
    border-top: 1px solid {BORDER};
    min-height: 28px;
    padding: 0 4px;
}}
QStatusBar::item {{
    border: none;
}}

QProgressBar {{
    background-color: {INPUT_BG};
    border: 1px solid {BORDER};
    border-radius: 6px;
    text-align: center;
    min-height: 18px;
}}
QProgressBar::chunk {{
    background-color: {ACCENT};
    border-radius: 5px;
}}
QScrollArea {{
    background-color: transparent;
    border: none;
}}

/* ==== cột bên phải cửa sổ xem trước lắp ghép: nhỏ gọn để hiện nhiều dòng BOM (số đo khớp FONT_PX, ROW_H ở asm_panel.py) ==== */
#asmPanel QWidget {{
    font-size: 12px;
}}
#asmPanel QPushButton {{
    min-height: 22px;
    padding: 0 8px;
}}
#asmPanel QLineEdit, #asmPanel QSpinBox, #asmPanel QComboBox, #asmPanel QDateEdit {{
    min-height: 22px;
}}
#asmPanel QTableWidget QLineEdit, #asmPanel QTableWidget QComboBox, #asmPanel QTableWidget QSpinBox {{
    min-height: 18px;
    border-radius: 3px;
}}
#asmPanel QTableWidget::item {{
    padding: 0 4px;
}}
#asmPanel QTableWidget::item:selected {{     /* bấm linh kiện trên hình 3D: dòng của nó phải thấy ngay */
    background-color: {ACCENT_PRESSED};
    color: white;
}}
#hideBar {{
    background-color: {SURFACE};
    border: 1px solid {ACCENT};
    border-radius: 6px;
}}
#hideBar QPushButton {{
    min-height: 22px;
    padding: 0 10px;
}}
#asmPanel QListWidget::item {{
    padding: 1px 4px;
}}
#asmPanel QHeaderView::section {{
    padding: 2px 4px;
}}
#asmPanel QLabel[role="heading"] {{
    padding: 0;
}}

/* ==== kiểu chữ & sắc thái dùng qua thuộc tính động (không dùng setStyleSheet rải rác) ==== */
QLabel[role="title"] {{
    font-size: 15px;
    font-weight: 600;
    padding: 4px 0;
}}
QLabel[role="heading"] {{
    font-weight: 600;
    padding: 4px 0;
}}
QLabel[role="section"] {{
    font-weight: 600;
    padding-top: 8px;
    padding-bottom: 4px;
}}
QLabel[role="muted"] {{
    color: {TEXT_MUTED};
}}
QLabel[role="metric"] {{
    color: {SUCCESS};
    font-weight: 600;
    padding: 0 8px;
}}

[tone="error"] {{
    color: {ERROR};
}}
[tone="warning"] {{
    color: {WARNING};
}}
[tone="success"] {{
    color: {SUCCESS};
}}
[tone="info"] {{
    color: {INFO};
}}
[tone="muted"] {{
    color: {TEXT_MUTED};
}}
[weight="bold"] {{
    font-weight: 600;
}}

/* ==== thanh cảnh báo file DXF thay đổi ==== */
QFrame#reloadBar {{
    background-color: {WARNING_BG};
    border: 1px solid {WARNING_BORDER};
    border-radius: 6px;
}}
QFrame#reloadBar QLabel {{
    background-color: transparent;
    border: none;
    color: {WARNING};
    font-weight: 600;
}}

/* ==== thẻ linh kiện trong cửa sổ xuất hàng loạt ==== */
QFrame#partCard {{
    background-color: {SURFACE};
    border: 2px solid {BORDER};
    border-radius: 6px;
}}
QFrame#partCard:hover {{
    background-color: {SURFACE_HOVER};
}}
QFrame#partCard[state="error"] {{
    border-color: {ERROR};
}}
QFrame#partCard[state="warning"] {{
    border-color: {WARNING};
}}
QFrame#partCard[state="ok"] {{
    border-color: {BORDER};
}}
QFrame#partCard[state="muted"] {{
    background-color: {SURFACE_ALT};
    border-color: {BORDER_SUBTLE};
}}
"""


def build_palette() -> QtGui.QPalette:
    """Bảng màu Qt đồng bộ với QSS (đảm bảo icon/mũi tên/dấu tích mặc định của Fusion hiển thị rõ)."""
    p = QtGui.QPalette()
    c = QtGui.QColor
    p.setColor(p.ColorRole.Window, c(BG))
    p.setColor(p.ColorRole.WindowText, c(TEXT))
    p.setColor(p.ColorRole.Base, c(INPUT_BG))
    p.setColor(p.ColorRole.AlternateBase, c(SURFACE_ALT))
    p.setColor(p.ColorRole.Text, c(TEXT))
    p.setColor(p.ColorRole.Button, c(SURFACE))
    p.setColor(p.ColorRole.ButtonText, c(TEXT))
    p.setColor(p.ColorRole.Highlight, c(ACCENT))
    p.setColor(p.ColorRole.HighlightedText, c("#ffffff"))
    p.setColor(p.ColorRole.ToolTipBase, c(SURFACE))
    p.setColor(p.ColorRole.ToolTipText, c(TEXT))
    p.setColor(p.ColorRole.PlaceholderText, c(TEXT_MUTED))
    p.setColor(p.ColorGroup.Disabled, p.ColorRole.Text, c(TEXT_DISABLED))
    p.setColor(p.ColorGroup.Disabled, p.ColorRole.ButtonText, c(TEXT_DISABLED))
    p.setColor(p.ColorGroup.Disabled, p.ColorRole.WindowText, c(TEXT_DISABLED))
    return p


class _ThemeStyle(QtWidgets.QProxyStyle):
    """Vẽ ô kiểm và mũi tên thả xuống / tăng giảm sắc nét bằng vector trên nền tối (không cần file ảnh rời)."""

    def drawPrimitive(self, element, option, painter, widget=None):
        PE = QtWidgets.QStyle.PrimitiveElement
        st = option.state
        enabled = bool(st & QtWidgets.QStyle.StateFlag.State_Enabled)
        hovered = bool(st & QtWidgets.QStyle.StateFlag.State_MouseOver)
        if element in (PE.PE_IndicatorCheckBox, PE.PE_IndicatorItemViewItemCheck):
            partly = bool(st & QtWidgets.QStyle.StateFlag.State_NoChange)      # nửa chừng: vẽ gạch ngang
            checked = partly or bool(st & QtWidgets.QStyle.StateFlag.State_On)
            r = QtCore.QRectF(option.rect)
            sz = min(r.width(), r.height(), 16.0)
            box = QtCore.QRectF(r.center().x() - sz / 2.0, r.center().y() - sz / 2.0, sz, sz)
            painter.save()
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            if checked:
                fill = ACCENT if enabled else BORDER
                bdr = ACCENT_HOVER if (enabled and hovered) else fill
            else:
                fill = INPUT_BG if enabled else SURFACE_ALT
                bdr = ACCENT if (enabled and hovered) else (TEXT_MUTED if enabled else BORDER_SUBTLE)
            painter.setBrush(QtGui.QColor(fill))
            painter.setPen(QtGui.QPen(QtGui.QColor(bdr), 1.4))
            painter.drawRoundedRect(box.adjusted(0.7, 0.7, -0.7, -0.7), 3.5, 3.5)
            if checked:
                pen = QtGui.QPen(QtGui.QColor("#ffffff" if enabled else TEXT_MUTED), 2.0)
                pen.setCapStyle(QtCore.Qt.RoundCap)
                pen.setJoinStyle(QtCore.Qt.RoundJoin)
                painter.setPen(pen)
                x, y, w, h = box.x(), box.y(), box.width(), box.height()
                painter.drawPolyline([
                    QtCore.QPointF(x + w * 0.27, y + h * 0.5),
                    QtCore.QPointF(x + w * 0.73, y + h * 0.5),
                ] if partly else [
                    QtCore.QPointF(x + w * 0.24, y + h * 0.52),
                    QtCore.QPointF(x + w * 0.43, y + h * 0.72),
                    QtCore.QPointF(x + w * 0.77, y + h * 0.30),
                ])
            painter.restore()
            return
        if element in (PE.PE_IndicatorArrowDown, PE.PE_IndicatorArrowUp,
                       PE.PE_IndicatorSpinUp, PE.PE_IndicatorSpinDown):
            up = element in (PE.PE_IndicatorArrowUp, PE.PE_IndicatorSpinUp)
            r = QtCore.QRectF(option.rect)
            cx, cy = r.center().x(), r.center().y()
            dx = min(r.width() * 0.24, 3.6)
            dy = min(r.height() * 0.22, 2.2)
            col = TEXT if (enabled and hovered) else (TEXT_MUTED if enabled else TEXT_DISABLED)
            painter.save()
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            pen = QtGui.QPen(QtGui.QColor(col), 1.6)
            pen.setCapStyle(QtCore.Qt.RoundCap)
            pen.setJoinStyle(QtCore.Qt.RoundJoin)
            painter.setPen(pen)
            y0, y1 = (cy + dy * 0.6, cy - dy * 0.6) if up else (cy - dy * 0.6, cy + dy * 0.6)
            painter.drawPolyline([
                QtCore.QPointF(cx - dx, y0),
                QtCore.QPointF(cx, y1),
                QtCore.QPointF(cx + dx, y0),
            ])
            painter.restore()
            return
        super().drawPrimitive(element, option, painter, widget)


def _chevron_svgs() -> dict[str, str]:
    """Tạo 4 icon mũi tên SVG vector nhỏ cho combobox & spinbox trong thư mục tạm (không cần file rời khi đóng gói)."""
    folder = os.path.join(tempfile.gettempdir(), "jig2d3d_theme_v1")
    os.makedirs(folder, exist_ok=True)
    specs = {
        "ARROW_DOWN": ("arrow_down.svg", TEXT_MUTED, "2 4 L6 8 L10 4"),
        "ARROW_UP": ("arrow_up.svg", TEXT_MUTED, "2 8 L6 4 L10 8"),
        "ARROW_DOWN_DIS": ("arrow_down_dis.svg", TEXT_DISABLED, "2 4 L6 8 L10 4"),
        "ARROW_UP_DIS": ("arrow_up_dis.svg", TEXT_DISABLED, "2 8 L6 4 L10 8"),
    }
    paths = {}
    for key, (fname, color, path_d) in specs.items():
        fp = os.path.join(folder, fname)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12">'
               f'<path d="M{path_d}" fill="none" stroke="{color}" stroke-width="1.8" '
               f'stroke-linecap="round" stroke-linejoin="round"/></svg>')
        try:
            if not os.path.isfile(fp) or open(fp, encoding="utf-8").read() != svg:
                with open(fp, "w", encoding="utf-8") as fh:
                    fh.write(svg)
        except OSError:
            pass
        paths[key] = fp.replace("\\", "/")
    return paths


def stylesheet() -> str:
    """Chuỗi QSS hoàn chỉnh (đã gắn đường dẫn icon mũi tên vector)."""
    qss = STYLESHEET
    for k, v in _chevron_svgs().items():
        qss = qss.replace("{" + k + "}", v)
    return qss


def apply_theme(app) -> None:
    """Áp dụng kiểu Fusion, bảng màu và QSS chung cho toàn bộ ứng dụng."""
    app.setStyle(_ThemeStyle("Fusion"))
    app.setPalette(build_palette())
    app.setStyleSheet(stylesheet())


def set_prop(widget, **props) -> None:
    """Đặt thuộc tính động QSS (role / tone / weight / state / primary) và làm mới hiển thị tức thì."""
    for k, v in props.items():
        widget.setProperty(k, v)
    st = widget.style()
    if st is not None:
        st.unpolish(widget)
        st.polish(widget)
    widget.update()
