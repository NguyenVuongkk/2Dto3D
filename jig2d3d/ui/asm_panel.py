"""Khung xem 3D bộ lắp ghép: hình lớn (nét cạnh, mức tách), bảng vật liệu, xuất PDF và hình chiếu đứng."""
from __future__ import annotations

import logging
import os
import traceback

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import alias_memory, extra_store
from ..core.assembly import Assembly, auto_step, explode_offsets, has_own_step, manual_ranks, move_step, save_positions, set_row_order, set_side, set_tier_height, tier_code
from ..core.asm_views import SIDES, export_front_view, export_side_views
from ..core.bom import (ExtraRow, is_standard, machined_parts, move_to_extra, part_code_of, shape_key, remove_row, row_parts, standard_parts,
                        strip_standard)
from ..core.materials import material_label
from ..core.part_colors import PART_COLORS, part_rgb
from ..core.safe_file import why
from ..core.solid import PART_DENSITY
from ..i18n import get_lang, tr
from . import busy, theme
from .issue_actions import ISSUE_ROLE, IssueActions
from .issue_filter import ERROR, KIND_ROLE, WARN, IssueFilter, kind_of
from .nav3d import set_view
from .viewbar import apply_bg, make_view_bar
from .measure_tool import FaceMeasure, Target, pick_actor
from .material_names import MaterialNamesDialog
from .row_drag import RowDrag
from .section_tool import SectionTool
from . import pdf_style
from .asm_drawing import view_of
from .widgets import run_dialog
from .asm_pdf import (DEFAULT_EXPLODE, AsmDrawing, default_key, export_assembly_pdf, group_key, is_priority, natural, part_code,
                      project_code, project_codes)
from .bom_excel import export_bom_excel
from .help_dialog import show_name_check_for
from .view3d import _setting, fmt_mass

ROLE_COLORS = {
    "BASE": "#c3c8cf",
    "TREN": ["#6fa8dc", "#8fbc8f", "#b4a7d6", "#76c7c0"],
    "DUOI": ["#e0a060", "#e6b8a2", "#d9c27a", "#c98f8f"],
    "CHOT": "#e06666",
}
EDGE_COLOR = "#0b0d10"


def part_color(p) -> str:
    """Màu hiển thị / xuất của linh kiện: màu người dùng chọn, không chọn thì theo vị trí lắp."""
    return p.color if part_rgb(p.color) else role_color(p)


def role_color(p) -> str:
    if p.bn.pos in ("BASE", "CHOT"):
        return ROLE_COLORS[p.bn.pos]
    c = ROLE_COLORS["DUOI" if p.lift < 0 else "TREN"]
    return c[(max(abs(p.lift), 1) - 1) % len(c)]


def poly_and_edges(verts, tris):
    """Lưới pyvista và các nét cạnh của nó (chỗ 2 mặt gấp nhau từ 30°)."""
    import pyvista as pv
    faces = np.hstack([np.full((len(tris), 1), 3), tris]).ravel()
    mesh = pv.PolyData(verts, faces)
    edges = mesh.extract_feature_edges(feature_angle=30, boundary_edges=False,
                                       non_manifold_edges=False, manifold_edges=False)
    return mesh, edges


def make_plotter(parent, center, axes: bool = True):
    """axes: hiện 3 trục toạ độ ở góc. Khung 3D nhúng trong hộp thoại, điều khiển chuột kiểu SolidWorks (tôn trọng tuỳ chọn đảo chiều lăn)."""
    from pyvistaqt import QtInteractor
    from vtkmodules.vtkInteractionStyle import vtkInteractorStyleUser
    from .nav3d import SWNavigator, set_perspective
    pl = QtInteractor(parent)
    apply_bg(pl)
    if axes:
        pl.add_axes(line_width=2)
    set_perspective(pl.renderer.GetActiveCamera(), False)
    pl.iren.interactor.SetInteractorStyle(vtkInteractorStyleUser())
    return pl, SWNavigator(pl, pl.interactor, center, lambda: _setting("wheel_reverse", False))


FONT_PX = 12          # cỡ chữ cột bên phải, khớp #asmPanel trong theme.py
ROW_H = 26            # chiều cao 1 dòng bảng linh kiện: thấp để hiện được nhiều dòng
CHROME_COMBO = 44     # lề + nút thả xuống của ô chọn trong bảng (theme.py: padding 6 + 18, viền 2)
CHROME_CELL = 22      # lề trái phải của ô chữ trong bảng
CELL_PAD = 10         # lề QTableWidget::item (theme.py) chừa quanh ô nhập / ô chọn đặt trong bảng
ALIAS_W = (120, 175)  # bề rộng cột tên thay thế: nhỏ nhất, lớn nhất


class MaterialBox(QtWidgets.QComboBox):
    """Ô chọn vật liệu của 1 linh kiện; bỏ qua con lăn để cuộn trang không đổi nhầm vật liệu."""

    def __init__(self, current: str, cad: str = "", locked: bool = False):
        """cad: chữ ghi ở thuộc tính Vật-liệu của block (giá trị mặc định); locked: linh kiện là block trong CAD.
        Vẫn chọn được – chọn khác thì ghi đè riêng cho bản vẽ này (core/assembly.save_positions)."""
        super().__init__()
        self._empty = tr("(chưa ghi trong CAD)") if locked and not cad else tr("(để trống)")
        self.reload(current)
        if cad:
            self.setToolTip(tr("Mặc định lấy từ thuộc tính Vật-liệu của block trong CAD ({m}); chọn khác ở đây thì dùng vật liệu đã chọn",
                               m=cad))
        elif locked:
            self.setToolTip(tr("Block chưa ghi thuộc tính Vật-liệu trong CAD (lệnh ABH): chọn ở đây hoặc ghi vào block rồi cập nhật bản vẽ"))

    def reload(self, current: str):
        """Nạp lại danh sách (sau khi đổi tên vật liệu) mà không phát tín hiệu."""
        self.blockSignals(True)
        self.clear()
        self.addItem(self._empty, "")                 # không ghi vật liệu của linh kiện này
        for name in PART_DENSITY:
            self.addItem(material_label(name), name)
        if current and self.findData(current) < 0:    # chữ ghi trong CAD chưa có trong danh sách
            self.addItem(current, current)
        self.setCurrentIndex(self.findData(current))
        self.blockSignals(False)
        self._fit()

    def _fit(self):
        font = QtGui.QFont("Segoe UI")
        font.setPixelSize(FONT_PX)
        w = max(QtGui.QFontMetrics(font).horizontalAdvance(t) for t in (*map(material_label, PART_DENSITY), self.currentText()))
        self.setMinimumWidth(w + CHROME_COMBO)

    def wheelEvent(self, e):
        e.ignore()


class _Date(QtWidgets.QDateEdit):
    """Ô ngày dd/mm/yyyy có lịch chọn; chưa có ngày thì để sẵn hôm nay."""

    def __init__(self, iso: str):
        super().__init__()
        self.setDisplayFormat("dd/MM/yyyy")
        self.setCalendarPopup(True)
        self.setDate(QtCore.QDate.fromString(iso, QtCore.Qt.ISODate) if iso else QtCore.QDate.currentDate())
        self.setMinimumWidth(105)

    def wheelEvent(self, e):
        e.ignore()


class TierHeight(QtWidgets.QWidget):
    """Hàng chỉnh chiều cao cả bộ phụ: chọn bộ phụ, gõ số, hoặc trả về theo bản vẽ. Không có bộ phụ thì ẩn."""
    changed = QtCore.Signal()

    def __init__(self, asm: Assembly):
        super().__init__()
        self.asm = asm
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QtWidgets.QLabel(tr("Chiều cao bộ phụ:")))
        self.pick = QtWidgets.QComboBox()
        names = [tier_code(t) for t in asm.tiers[1:]]
        for k, name in enumerate(names):
            self.pick.addItem(name if names.count(name) == 1 else f"{name} ({names[:k + 1].count(name)})")
        self.pick.currentIndexChanged.connect(lambda _: self.sync())
        row.addWidget(self.pick)
        self.value = QtWidgets.QDoubleSpinBox()
        self.value.setRange(-9999, 9999)
        self.value.setDecimals(2)
        self.value.setSuffix(" mm")
        self.value.setKeyboardTracking(False)            # gõ xong (Enter / rời ô) mới dời
        self.value.setMinimumWidth(110)
        self.value.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.value.installEventFilter(self)
        self.value.setToolTip(tr("Mặt trên tấm BASE bộ phụ so với mặt trên tấm BASE bộ chính: dương là cao hơn, âm là thấp hơn. "
                                 "Cả bộ phụ dời theo, bản vẽ DXF không bị sửa"))
        row.addWidget(self.value)
        self.reset = QtWidgets.QPushButton()
        self.reset.setAutoDefault(False)
        self.reset.clicked.connect(lambda: self._apply(None))
        row.addWidget(self.reset)
        row.addStretch(1)
        self._wait = QtCore.QTimer(self)                 # bấm giữ mũi tên: dời 1 lần khi đã dừng tay
        self._wait.setSingleShot(True)
        self._wait.setInterval(300)
        self._wait.timeout.connect(lambda: self._apply(self.value.value()))
        self.value.valueChanged.connect(lambda _: self._wait.start())
        self.value.editingFinished.connect(self.flush)
        self.setVisible(bool(names))
        self.sync()

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Type.Wheel:        # cuộn trang không đổi nhầm số
            ev.ignore()
            return True
        return False

    @property
    def tier(self):
        k = self.pick.currentIndex()
        return self.asm.tiers[k + 1] if 0 <= k < len(self.asm.tiers) - 1 else None

    def flush(self):
        """Dùng ngay số vừa gõ."""
        if self._wait.isActive():
            self._wait.stop()
            self._apply(self.value.value())

    def _apply(self, z: float | None):
        self._wait.stop()
        t = self.tier
        if t is None or abs((t.cad if z is None else z) - t.height) < 1e-6:
            self.sync()
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)       # bộ lớn kiểm chạm nhau mất vài giây
        try:
            set_tier_height(self.asm, t, z)
            self.sync()
            self.changed.emit()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

    def show_tier(self, tier: int):
        """Chọn bộ phụ chứa linh kiện vừa bấm (0 = bộ chính: giữ nguyên)."""
        if tier:
            self.flush()
            self.pick.setCurrentIndex(tier - 1)

    def sync(self):
        self._wait.stop()
        t = self.tier
        if t is None:
            return
        self.value.blockSignals(True)
        self.value.setValue(t.height)
        self.value.blockSignals(False)
        self.reset.setText(tr("Theo bản vẽ ({z} mm)", z=f"{t.cad:g}"))
        self.reset.setEnabled(t.z is not None)


class _ItemCode(QtWidgets.QComboBox):
    """Ô mã hạng mục in ở tiêu đề PDF: chọn mã KTD có trong bộ hoặc gõ mã bất kỳ; để trống = tự lấy (chữ mờ)."""

    def __init__(self, codes: list[str], current: str):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        self.setCompleter(None)                          # gõ sao in vậy, không tự điền nốt thành mã khác
        self.lineEdit().setClearButtonEnabled(True)      # bấm ✕ là trở về tự lấy
        self.addItems(codes)
        self.setCurrentIndex(-1)
        self.setEditText(current)
        self.setMinimumWidth(150)                        # khung hẹp thì co lại
        self.setMaximumWidth(230)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)

    def show_auto(self, code: str):
        self.lineEdit().setPlaceholderText(tr("Tự động: {code}", code=code))

    def wheelEvent(self, e):
        e.ignore()


class _AliasEdit(QtWidgets.QLineEdit):
    """Ô tên thay thế: rời ô thì cuộn về đầu tên (tên dài hơn ô vẫn đọc được phần đầu, không phải phần đuôi)."""

    def __init__(self, text: str):
        super().__init__(text)
        self.setCursorPosition(0)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.setCursorPosition(0)


HEADERS = ("Linh kiện", "Tên thay thế", "SL", "SL tổng", "Vật liệu", "Màu", "Khối lượng", "In")
C_ALIAS, C_QTY, C_TOTAL, C_MAT, C_COLOR, C_MASS, C_PRINT = 1, 2, 3, 4, 5, 6, 7
HIDDEN = (C_COLOR, C_PRINT)       # không hiện nữa; giữ số cột vì kiểu sắp theo cột lưu trong .lapghep.json bằng số


def _counted(parts: list) -> list:
    """Các cái được tính số lượng: ẩn bớt vài cái giống nhau thì chỉ tính cái còn hiện (như PDF); ẩn hết thì ghi cả nhóm."""
    return [p for p in parts if p.shown] or parts


def _check_state(parts: list):
    n = sum(p.shown for p in parts)
    return QtCore.Qt.Checked if n == len(parts) else QtCore.Qt.PartiallyChecked if n else QtCore.Qt.Unchecked


def _row_name(parts) -> str:
    """Tên ở cột đầu: tên block; dòng gộp nhiều block (khác chiều cao) thì ghi mã bản vẽ."""
    return strip_standard(parts[0].block) if len({q.block for q in parts}) == 1 else part_code_of(parts[0])


class PartTable(QtWidgets.QTableWidget):
    """Bảng linh kiện trong bộ lắp ghép: tên thay thế, số lượng, vật liệu từng dòng."""
    changed = QtCore.Signal()      # đổi vật liệu
    renamed = QtCore.Signal()      # đổi tên thay thế
    picked = QtCore.Signal(object)  # bấm vào dòng -> linh kiện
    shown_changed = QtCore.Signal()  # tích / bỏ tích hiện-xuất linh kiện
    resorted = QtCore.Signal()       # người dùng sắp lại (bấm tiêu đề cột, kéo dòng) -> nhớ theo file DXF
    side_changed = QtCore.Signal()   # đổi hướng tách lên / xuống
    step_wanted = QtCore.Signal(object, bool)    # đổi thứ tự phân rã: (linh kiện của dòng, đi lên)
    step_auto = QtCore.Signal(object)            # trả thứ tự phân rã về tự động

    def __init__(self, asm: Assembly, parts: list | None = None):
        super().__init__(0, len(HEADERS))
        self.asm = asm
        self.groups = self._group(asm.parts if parts is None else parts)
        col_down = asm.sort
        self._sort = col_down if col_down and 0 <= col_down[0] < len(HEADERS) else None
        self._order_groups()
        self.setHorizontalHeaderLabels([tr(t) for t in HEADERS])
        self.drag = RowDrag(self)
        self.drag.moved.connect(self.move_row)
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        hh = self.horizontalHeader()
        hh.setStretchLastSection(False)
        for c in range(len(HEADERS)):            # độ rộng tính sẵn theo nội dung, vẫn cho kéo chỉnh
            hh.setSectionResizeMode(c, QtWidgets.QHeaderView.Interactive)
        for c in HIDDEN:
            self.setColumnHidden(c, True)
        self.verticalHeader().setMinimumSectionSize(ROW_H)
        self.verticalHeader().setDefaultSectionSize(ROW_H)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        self._fill()
        self._fit_columns()
        self._show_sort()
        hh.setSectionsClickable(True)
        hh.setToolTip(tr("Bấm tiêu đề cột để sắp xếp, bấm lần nữa để đảo chiều"))
        hh.sectionClicked.connect(self.sort_by)
        self.itemSelectionChanged.connect(self._selected)
        self.itemChanged.connect(self._check_changed)
        self.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._row_menu)

    def _row_menu(self, at):
        """Chuột phải: đổi chỗ dòng, và chọn tay hướng tách khi hướng tự tính chưa đúng ý."""
        row = self.rowAt(at.y())
        if row < 0:
            return
        menu = QtWidgets.QMenu(self)
        menu.addSection(tr("Thứ tự dòng"))
        last = len(self.groups) - 1
        for text, to in (("Lên đầu bảng", 0), ("Lên 1 dòng", row - 1), ("Xuống 1 dòng", row + 1), ("Xuống cuối bảng", last)):
            act = menu.addAction(tr(text), lambda to=to: self.move_row(row, to))
            act.setEnabled(0 <= to <= last and to != row)
        act = menu.addAction(tr("Trở về thứ tự tự động"), self.auto_order)
        act.setEnabled(self.manual or self._sort is not None)
        if self.parts[row].bn.pos != "BASE":
            menu.addSection(tr("Thứ tự phân rã"))
            for text, up in (("Phân rã lên 1 nấc", True), ("Phân rã xuống 1 nấc", False)):
                menu.addAction(tr(text), lambda up=up: self.step_wanted.emit(self.groups[row], up))
            act = menu.addAction(tr("Trở về thứ tự phân rã tự động"), lambda: self.step_auto.emit(self.groups[row]))
            act.setEnabled(has_own_step(self.asm, self.groups[row]))
            act = menu.addAction(tr("Cả bộ trở về thứ tự phân rã tự động"), lambda: self.step_auto.emit(self.asm.parts))
            act.setEnabled(has_own_step(self.asm, self.asm.parts))
            menu.addSection(tr("Hướng tách"))
            for side, text in (("", "Tự động"), ("up", "Lên trên"), ("down", "Xuống dưới")):
                act = menu.addAction(tr(text), lambda side=side: self._set_side(row, side))
                act.setCheckable(True)
                act.setChecked(self.parts[row].side == side)
        menu.exec(self.viewport().mapToGlobal(at))

    def _set_side(self, row: int, side: str):
        set_side(self.asm, self.groups[row], side)
        self.side_changed.emit()

    @staticmethod
    def _group(parts) -> list[list]:
        """Linh kiện giống nhau (kể cả khác chiều cao lắp) gộp thành 1 dòng, ghi số lượng."""
        groups: dict[tuple, list] = {}
        for q in parts:
            groups.setdefault((*shape_key(q), q.material, q.color, q.alias), []).append(q)
        return list(groups.values())

    def set_parts(self, parts: list):
        """Đổi danh sách linh kiện của bảng (chuyển qua lại với bảng phụ)."""
        self.groups = self._group(parts)
        self._order_groups()
        self._fill()
        self._fit_columns()

    def show_totals(self):
        for row, grp in enumerate(self.groups):
            self.item(row, C_TOTAL).setText(str(len(_counted(grp)) * self.asm.sets))

    def show_checks(self):
        """Linh kiện bị ẩn / hiện từ chỗ khác (hình 3D, nút hiện tất cả): đưa lên bảng, không phát tín hiệu."""
        self.blockSignals(True)
        for row, grp in enumerate(self.groups):
            self.item(row, 0).setCheckState(_check_state(grp))
            self.item(row, C_QTY).setText(str(len(_counted(grp))))
            self.item(row, C_MASS).setText(self._mass_text(row))
        self.show_totals()
        self.show_numbers()
        self.blockSignals(False)

    def row_of(self, part) -> int:
        """Dòng chứa linh kiện, -1 nếu nó nằm ở bảng khác."""
        return next((r for r, g in enumerate(self.groups) if any(q is part for q in g)), -1)

    def current_part(self):
        rows = self.selectionModel().selectedRows()
        return self.parts[rows[0].row()] if rows else None

    def fit_height(self):
        """Cao đúng bằng số dòng (cả khung bên phải cuộn chung, bảng không tự cuộn dọc)."""
        h = self.horizontalHeader().sizeHint().height() + 2 * self.frameWidth() + 2
        h += sum(self.rowHeight(r) for r in range(self.rowCount()))
        if self.horizontalHeader().length() > self.viewport().width():
            h += self.horizontalScrollBar().sizeHint().height()
        self.setFixedHeight(h)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if e.size().width() != e.oldSize().width():      # hẹp / rộng ra: thanh cuộn ngang hiện hay mất
            QtCore.QTimer.singleShot(0, self._refit)

    def _refit(self):
        try:
            self.fit_height()
        except RuntimeError:            # cửa sổ vừa đóng
            pass

    def _fill(self):
        """Dựng các dòng theo thứ tự self.groups."""
        self.blockSignals(True)
        self.setRowCount(0)
        self.setRowCount(len(self.groups))
        self.parts = [g[0] for g in self.groups]                 # đại diện mỗi dòng
        mine = [q for g in self.groups for q in g]               # bảng PDF đi theo thứ tự này
        ids = {id(q) for q in mine}
        self.asm.order = [q for q in self.asm.order if id(q) not in ids] + mine
        self.rows: list[tuple] = []
        self.aliases: list[QtWidgets.QLineEdit] = []
        for row, p in enumerate(self.parts):
            name_item = QtWidgets.QTableWidgetItem(_row_name(self.groups[row]))
            name_item.setFlags(name_item.flags() | QtCore.Qt.ItemIsUserCheckable)
            name_item.setCheckState(_check_state(self.groups[row]))
            self.setItem(row, 0, name_item)
            qty = QtWidgets.QTableWidgetItem(str(len(_counted(self.groups[row]))))
            qty.setTextAlignment(QtCore.Qt.AlignCenter)
            self.setItem(row, C_QTY, qty)
            total = QtWidgets.QTableWidgetItem(str(len(_counted(self.groups[row])) * self.asm.sets))
            total.setTextAlignment(QtCore.Qt.AlignCenter)
            self.setItem(row, C_TOTAL, total)
            alias = _AliasEdit(p.alias)
            alias.setPlaceholderText(part_code(p))
            alias.setToolTip((p.alias + "\n" if p.alias else "") + tr("Tên ghi ở bảng BOM và chú thích của bản vẽ PDF; để trống thì ghi mã bản vẽ"))
            self.setCellWidget(row, C_ALIAS, alias)
            self.aliases.append(alias)
            mat = MaterialBox(p.material, p.mat_cad, locked=True)
            self.setCellWidget(row, C_MAT, mat)
            if self.asm.overview:                                # bộ tổng thể chỉ để xem
                alias.setReadOnly(True)
                mat.setEnabled(False)
                for w in (alias, mat):
                    w.setToolTip(tr("Sửa ở từng hạng mục (ô Bộ lắp ráp)"))
            self.setItem(row, C_MASS, QtWidgets.QTableWidgetItem(self._mass_text(row)))
            self.rows.append(mat)
            mat.currentIndexChanged.connect(lambda _, r=row: self._pick(r))
            alias.textChanged.connect(lambda _, r=row: self._alias(r))
        self.sync()
        self.show_numbers()
        self.blockSignals(False)

    def show_numbers(self):
        """Số thứ tự đúng như cột STT của PDF: dòng bỏ tích không in nên không có số."""
        numbers: dict[tuple, int] = {}
        for row, grp in enumerate(self.groups):
            shown = next((q for q in grp if q.shown), None)
            n = numbers.setdefault(group_key(shown), len(numbers) + 1) if shown is not None else "–"
            self.setVerticalHeaderItem(row, QtWidgets.QTableWidgetItem(str(n)))

    def sort_by(self, col: int):
        """Sắp theo cột vừa bấm (bỏ thứ tự tự xếp của bảng này); bấm lại cột đó thì đảo chiều."""
        down = not self.manual and self._sort is not None and self._sort[0] == col and not self._sort[1]
        self._resort((col, down))

    def auto_order(self):
        """Bỏ thứ tự tự xếp / sắp theo cột, trở về mặc định (mã KTD trước)."""
        self._resort(None)

    def _resort(self, sort: tuple[int, bool] | None):
        self._sort = self.asm.sort = sort
        set_row_order(self.asm, [q for g in self.groups for q in g], manual=False)
        current = self.parts[self.currentRow()] if self.currentRow() >= 0 else None
        self._order_groups()
        self._refill(current)

    def move_row(self, row: int, to: int):
        """Đưa dòng `row` tới vị trí `to`; từ đó bảng giữ thứ tự người dùng xếp."""
        if row == to or not (0 <= row < len(self.groups) and 0 <= to < len(self.groups)):
            return
        self.groups.insert(to, self.groups.pop(row))
        set_row_order(self.asm, [q for g in self.groups for q in g])
        self.manual = True
        self._refill(self.groups[to][0])

    def _refill(self, current):
        """Dựng lại các dòng theo thứ tự mới, giữ dòng đang chọn."""
        self._fill()
        self._show_sort()
        if current is not None:
            self.selectRow(next(r for r, p in enumerate(self.parts) if p is current))      # so theo đối tượng: == so cả lưới, lỗi
        self.resorted.emit()

    def _order_groups(self):
        """Thứ tự dòng: người dùng đã tự xếp thì theo đó, linh kiện mới thêm vào bản vẽ nằm cuối. Chưa xếp thì
        mặc định mã KTD trước; đang sắp theo cột thì các dòng bằng nhau giữ thứ tự mặc định.
        Sắp theo cột tên linh kiện thì mã KTD vẫn đứng trên ở cả hai chiều."""
        self.groups.sort(key=lambda g: default_key(g[0]))
        ranks = manual_ranks(self.asm)
        self.manual = any(id(q) in ranks for g in self.groups for q in g)
        if self.manual:
            self.groups.sort(key=lambda g: min(ranks.get(id(q), len(self.asm.row_order)) for q in g))
            return
        if self._sort is None:
            return
        col, down = self._sort

        def key(grp):
            p = grp[0]
            return (
                lambda: natural(strip_standard(p.block)),
                lambda: natural(p.alias or part_code(p)),
                lambda: len(grp),
                lambda: len(grp),
                lambda: natural(material_label(p.material)),
                lambda: PART_COLORS.index(p.color) if p.color in PART_COLORS else -1,
                lambda: sum(q.mass_g for q in grp),
                lambda: p.sheet,
            )[col]()

        self.groups.sort(key=key, reverse=down)
        if col == 0:
            self.groups.sort(key=lambda g: not is_priority(g[0]))

    def _show_sort(self):
        hh = self.horizontalHeader()
        hh.setSortIndicatorShown(self._sort is not None and not self.manual)
        if not hh.isSortIndicatorShown():
            return
        col, down = self._sort
        hh.setSortIndicator(col, QtCore.Qt.DescendingOrder if down else QtCore.Qt.AscendingOrder)

    def _check_changed(self, it):
        """Tích / bỏ tích ở cột tên: áp cho cả nhóm giống nhau, hình 3D đổi theo."""
        if it.column() != 0 or not (0 <= it.row() < len(self.groups)):
            return
        on = it.checkState() == QtCore.Qt.Checked
        grp = self.groups[it.row()]
        if all(q.shown == on for q in grp):
            return
        for q in grp:
            q.shown = on
        self.show_checks()
        self.shown_changed.emit()

    def _mass_text(self, row: int) -> str:
        return fmt_mass(sum(q.mass_g for q in _counted(self.groups[row])))

    def _fit_columns(self):
        """Mỗi cột vừa đủ nội dung dài nhất: mã bản vẽ đọc trọn, ô số / ô chọn không thừa chỗ."""
        font = QtGui.QFont("Segoe UI")
        font.setPixelSize(FONT_PX)
        fm = QtGui.QFontMetrics(font)
        fb = QtGui.QFont(font)
        fb.setBold(True)
        fmb = QtGui.QFontMetrics(fb)
        head = [fmb.horizontalAdvance(tr(t)) + CHROME_CELL for t in HEADERS]
        want = [
            max((fm.horizontalAdvance(strip_standard(p.block)) for p in self.parts), default=0) + CHROME_CELL + 22,
            min(max((fm.horizontalAdvance(p.alias) + CHROME_CELL + CELL_PAD for p in self.parts), default=0), ALIAS_W[1]),
            fm.horizontalAdvance("0000") + CHROME_CELL,
            fm.horizontalAdvance("000000") + CHROME_CELL,
            max((m.minimumWidth() + CELL_PAD for m in self.rows), default=0),
            0,
            max((fm.horizontalAdvance(self._mass_text(r)) for r in range(len(self.parts))), default=0) + CHROME_CELL,
            0,
        ]
        want[C_ALIAS] = max(want[C_ALIAS], ALIAS_W[0])
        self.set_widths([max(a, b) for a, b in zip(want, head)])

    def set_widths(self, widths: list[int]):
        self._col_w = list(widths)
        for c, w in enumerate(self._col_w):
            if c not in HIDDEN:
                self.setColumnWidth(c, w)

    def needed_width(self) -> int:
        """Bề rộng khung bảng để thấy đủ mọi cột mà không có thanh cuộn ngang."""
        return (sum(w for c, w in enumerate(self._col_w) if c not in HIDDEN) + self.verticalHeader().width()
                + self.verticalScrollBar().sizeHint().width() + 2 * self.frameWidth() + 4)

    def sync(self):
        """Đưa giá trị đang dùng của từng linh kiện lên bảng."""
        for row, p in enumerate(self.parts):
            it = self.item(row, 0)
            it.setForeground(QtGui.QColor(role_color(p)))
            tip = tr("{name}: z {a} → {b} mm, dày {t} mm", name=p.block, a=f"{p.z0:g}", b=f"{p.z1:g}", t=f"{p.T:g}")
            if p.view_z is not None:
                tip += "\n" + tr("Chiều cao theo hình chiếu đứng")
            tip += "\n" + tr("Kéo lên / xuống để đổi thứ tự dòng, chuột phải để chọn thêm")
            it.setToolTip(tip)

    def _freeze(self, *cols):
        """Vừa sửa giá trị của cột đang sắp: giữ thứ tự đang thấy, kẻo mở lại thì dòng nhảy chỗ, STT khác PDF đã in."""
        if not self.manual and self._sort is not None and self._sort[0] in cols:
            set_row_order(self.asm, [q for g in self.groups for q in g])
            self.manual = True
            self._show_sort()

    def _pick(self, row: int):
        self._freeze(C_MAT, C_MASS)
        for q in self.groups[row]:
            q.material = self.rows[row].currentData()
        self.item(row, C_MASS).setText(self._mass_text(row))
        self.show_numbers()              # đổi vật liệu có thể gộp / tách dòng trên PDF
        self.changed.emit()

    def _alias(self, row: int):
        self._freeze(C_ALIAS)
        alias = self.aliases[row].text().strip()
        codes = {q.bn.code.casefold() for q in self.groups[row]}
        for q in self.asm.parts:                        # cùng tên linh kiện (khác chiều cao) dùng chung tên phụ
            if q.bn.code.casefold() in codes:
                q.alias = alias
        for other, edit in enumerate(self.aliases):
            if other != row and self.parts[other].bn.code.casefold() in codes:
                edit.blockSignals(True)
                edit.setText(alias)
                edit.setCursorPosition(0)
                edit.blockSignals(False)
        alias_memory.remember(codes, alias)
        self.renamed.emit()

    def reload_materials(self):
        for mat, p in zip(self.rows, self.parts):
            mat.reload(p.material)
        self.show_numbers()
        self._fit_columns()

    def show_values(self):
        """Vật liệu bị đổi từ bên ngoài bảng (thẻ linh kiện): đưa lên bảng, không phát tín hiệu."""
        for row, p in enumerate(self.parts):
            mat = self.rows[row]
            mat.blockSignals(True)
            mat.setCurrentIndex(mat.findData(p.material))
            mat.blockSignals(False)
            self.item(row, C_MASS).setText(self._mass_text(row))
        self.show_numbers()

    def _selected(self):
        self.picked.emit(self.current_part())


EXTRA_HEADERS = ("Linh kiện", "Tên thay thế", "Tổng số lượng", "Vật liệu", "Khối lượng", "")
X_NAME, X_ALIAS, X_QTY, X_MAT, X_MASS, X_BACK = range(6)


class _Count(QtWidgets.QSpinBox):
    def __init__(self, value: int):
        super().__init__()
        self.setRange(0, 999999)
        self.setValue(value)
        self.setKeyboardTracking(False)

    def wheelEvent(self, e):
        e.ignore()


class ExtraTable(QtWidgets.QTableWidget):
    """Bảng phụ: dòng chuyển từ bảng chính hoặc gõ thêm; số lượng là tổng, người dùng tự điền."""
    changed = QtCore.Signal()          # số lượng / chữ: chỉ cần lưu
    restyled = QtCore.Signal()         # vật liệu / tên thay thế của linh kiện chuyển sang
    removed = QtCore.Signal()          # trả về bảng cũ / xoá dòng
    picked = QtCore.Signal(object)
    stored = QtCore.Signal()           # kho linh kiện phụ vừa có thay đổi

    def __init__(self, asm: Assembly):
        super().__init__(0, len(EXTRA_HEADERS))
        self.asm = asm
        self.setHorizontalHeaderLabels([tr(t) if t else "" for t in EXTRA_HEADERS])
        self.drag = RowDrag(self)
        self.drag.moved.connect(self.move_row)
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        hh = self.horizontalHeader()
        hh.setSectionResizeMode(X_NAME, QtWidgets.QHeaderView.Stretch)
        hh.setSectionResizeMode(X_ALIAS, QtWidgets.QHeaderView.Stretch)
        for c in (X_QTY, X_MAT, X_MASS, X_BACK):
            hh.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeToContents)
        self.itemSelectionChanged.connect(self._selected)
        self.refill()

    def row_of(self, part) -> int:
        return next((r for r, row in enumerate(self.asm.extra) if any(q is part for q in row_parts(self.asm, row))), -1)

    def refill(self):
        self.blockSignals(True)
        self.setRowCount(0)
        self.setRowCount(len(self.asm.extra))
        self.widgets: list[dict] = []
        for r, row in enumerate(self.asm.extra):
            parts = row_parts(self.asm, row)
            w: dict = {}
            if row.block:
                name = _row_name(parts) if parts else strip_standard(row.block)
                self.setItem(r, X_NAME, QtWidgets.QTableWidgetItem(name))
            else:
                w["code"] = QtWidgets.QLineEdit(row.code)
                w["code"].setPlaceholderText(tr("Tên / mã linh kiện"))
                w["code"].textChanged.connect(lambda t, o=row: self._set(o, "code", t.strip()))
                w["code"].editingFinished.connect(lambda o=row: self._store(o))      # mã mới -> vào kho
                self.setCellWidget(r, X_NAME, w["code"])
            w["alias"] = QtWidgets.QLineEdit(parts[0].alias if parts else row.alias)
            w["alias"].textChanged.connect(lambda t, o=row: self._alias(o, t.strip()))
            w["qty"] = _Count(row.qty)
            w["qty"].valueChanged.connect(lambda v, o=row: self._set(o, "qty", v))
            w["mat"] = MaterialBox(parts[0].material if parts else row.material, parts[0].mat_cad if parts else "",
                                   locked=bool(parts))
            w["mat"].currentIndexChanged.connect(lambda _, o=row, box=w["mat"]: self._material(o, box.currentData()))
            back = QtWidgets.QPushButton(tr("Trả về") if row.block else tr("Xoá"))
            back.setAutoDefault(False)
            back.setStyleSheet("padding: 0 8px; min-height: 18px;")      # cỡ nút thường cao hơn ô bảng, bị lệch và cắt chữ
            back.setMinimumWidth(back.fontMetrics().horizontalAdvance(back.text()) + 28)
            back.clicked.connect(lambda _=False, o=row: self._remove(o))
            w["back"] = back
            for col, key in ((X_ALIAS, "alias"), (X_QTY, "qty"), (X_MAT, "mat"), (X_BACK, "back")):
                self.setCellWidget(r, col, w[key])
            self.setItem(r, X_MASS, QtWidgets.QTableWidgetItem(self._mass_text(row)))
            self.widgets.append(w)
        self.show_numbers()
        self.verticalHeader().setMinimumSectionSize(ROW_H)
        for r in range(self.rowCount()):                 # cao như bảng linh kiện
            self.setRowHeight(r, ROW_H)
        self.blockSignals(False)
        self.fit_height()

    def show_numbers(self):
        """Số thứ tự như cột STT của PDF (linh kiện bỏ tích không in)."""
        n = 0
        for r, row in enumerate(self.asm.extra):
            printed = not row.block or any(p.shown for p in row_parts(self.asm, row))
            n += printed
            self.setVerticalHeaderItem(r, QtWidgets.QTableWidgetItem(str(n) if printed else "–"))

    def move_row(self, row: int, to: int):
        """Đưa dòng `row` tới vị trí `to`; PDF in theo đúng thứ tự này."""
        rows = self.asm.extra
        if row == to or not (0 <= row < len(rows) and 0 <= to < len(rows)):
            return
        rows.insert(to, rows.pop(row))
        self.refill()
        self.selectRow(to)
        self.changed.emit()

    def fit_height(self):
        h = self.horizontalHeader().sizeHint().height() + 2 * self.frameWidth() + 2
        self.setFixedHeight(h + sum(self.rowHeight(r) for r in range(self.rowCount())))

    def _mass_text(self, row: ExtraRow) -> str:
        parts = row_parts(self.asm, row)
        return fmt_mass(parts[0].mass_g * row.qty) if parts else ""

    def show_values(self):
        """Vật liệu bị đổi từ thẻ linh kiện / số lượng đổi: đưa lên bảng, không phát tín hiệu."""
        for r, (row, w) in enumerate(zip(self.asm.extra, self.widgets)):
            parts = row_parts(self.asm, row)
            box = w["mat"]
            box.blockSignals(True)
            box.setCurrentIndex(box.findData(parts[0].material if parts else row.material))
            box.blockSignals(False)
            self.item(r, X_MASS).setText(self._mass_text(row))

    def reload_materials(self):
        for row, w in zip(self.asm.extra, self.widgets):
            parts = row_parts(self.asm, row)
            w["mat"].reload(parts[0].material if parts else row.material)

    def _set(self, row: ExtraRow, attr: str, value):
        setattr(row, attr, value)
        self.show_values()
        self.changed.emit()

    def _alias(self, row: ExtraRow, text: str):
        parts = row_parts(self.asm, row)
        if parts:
            for p in parts:
                p.alias = text
            alias_memory.remember({p.bn.code for p in parts}, text.strip())
            self.restyled.emit()
        else:
            alias_memory.remember({row.code}, text.strip())
            self._set(row, "alias", text)
            self._store(row)

    def _material(self, row: ExtraRow, name: str):
        parts = row_parts(self.asm, row)
        if parts:
            for p in parts:
                p.material = name
        else:
            row.material = name
            self._store(row)
        self.show_values()
        self.restyled.emit()

    def _store(self, row: ExtraRow):
        """Dòng gõ tay có mã: nhớ vào kho linh kiện phụ (mã mới thì thêm, đã có thì cập nhật tên / vật liệu)."""
        if not row.block and row.code and extra_store.remember(row.code, row.alias, row.material):
            self.stored.emit()

    def learn(self):
        """Dòng gõ tay đã có sẵn trong bản vẽ (file lưu) cũng được thêm vào kho."""
        if any([extra_store.remember(r.code, r.alias, r.material) for r in self.asm.extra if not r.block and r.code]):
            self.stored.emit()

    def _remove(self, row: ExtraRow):
        remove_row(self.asm, row)
        self.removed.emit()

    def _selected(self):
        rows = self.selectionModel().selectedRows()
        if rows:
            parts = row_parts(self.asm, self.asm.extra[rows[0].row()])
            self.picked.emit(parts[0] if parts else None)


class ExtraStoreTable(QtWidgets.QTableWidget):
    """Kho linh kiện phụ: mọi dòng đã gõ ở bảng phụ (mọi bản vẽ); chọn rồi thêm vào bảng phụ hoặc xoá khỏi kho."""
    add_requested = QtCore.Signal(list)        # các mục kho (dict code/alias/material)

    def __init__(self):
        super().__init__(0, 3)
        self.setHorizontalHeaderLabels([tr("Linh kiện"), tr("Tên thay thế"), tr("Vật liệu")])
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        hh = self.horizontalHeader()
        hh.setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.setMinimumHeight(130)
        self.setMaximumHeight(220)
        self.cellDoubleClicked.connect(lambda *_: self.request())
        self.items: list[dict] = []
        self.refill()

    def refill(self):
        self.items = extra_store.entries()
        self.setRowCount(len(self.items))
        for r, d in enumerate(self.items):
            for c, text in enumerate((d["code"], d["alias"], material_label(d["material"]) if d["material"] else "")):
                self.setItem(r, c, QtWidgets.QTableWidgetItem(text))

    def selected(self) -> list[dict]:
        return [self.items[i.row()] for i in self.selectionModel().selectedRows()]

    def request(self):
        sel = self.selected()
        if sel:
            self.add_requested.emit(sel)

    def delete_selected(self):
        for d in self.selected():
            extra_store.forget(d["code"])
        self.refill()


def write_pdf(parent, asm: Assembly, path: str, name: str, explode: float, drawing: AsmDrawing | None = None) -> str:
    """Ghi bản vẽ lắp ráp PDF (ở luồng giao diện vì phải dựng ảnh 3D). Trả về thông báo lỗi, rỗng = được."""
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        with busy.notice(parent, tr("Đang xuất bản vẽ PDF...")):
            export_assembly_pdf(asm, path, name, [part_color(p) for p in asm.parts], explode,
                                mono=not pdf_style.in_color(), drawing=drawing)
        return ""
    except Exception as e:
        traceback.print_exc()
        return str(e) or type(e).__name__
    finally:
        QtWidgets.QApplication.restoreOverrideCursor()


def _keep_view(asm: Assembly, view, notes: tuple | None = None):
    """Nhớ góc nhìn PDF và chữ ghi thêm (None = không đổi) riêng cho bản vẽ này."""
    notes = asm.pdf_notes if notes is None else notes
    auto = view is None and pdf_style.saved_view() is not None
    if (view, auto, notes) != (asm.pdf_view, asm.pdf_auto, asm.pdf_notes):
        asm.pdf_view, asm.pdf_auto, asm.pdf_notes = view, auto, notes
        save_positions(asm)


def _save_view(asm: Assembly, view):
    """Nút Lưu góc nhìn: nhớ cho bản vẽ này và làm góc mặc định cho bản vẽ / hạng mục chưa có góc riêng."""
    pdf_style.set_saved_view(view)
    _keep_view(asm, view)


def ask_export_pdf(parent, asm: Assembly, name: str, explode: float, open_after: bool = False, current=None):
    """Chọn góc xoay bộ jig (xem trước nguyên trang), hỏi nơi lưu rồi xuất bản vẽ lắp ráp PDF.
    current: góc đang xem trên khung 3D."""
    from .pdf_view_dialog import PdfViewDialog
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        with busy.notice(parent, tr("Đang dựng bản vẽ PDF...")):
            drawing = AsmDrawing(asm, name, [part_color(p) for p in asm.parts], explode, not pdf_style.in_color())
            drawing.auto_view()
    except Exception as e:
        traceback.print_exc()
        QtWidgets.QApplication.restoreOverrideCursor()
        QtWidgets.QMessageBox.warning(parent, "PDF", tr("Lỗi xuất PDF:\n{e}", e=why(e)))
        return
    QtWidgets.QApplication.restoreOverrideCursor()
    try:
        view = asm.pdf_view if asm.pdf_view is not None or asm.pdf_auto else pdf_style.saved_view()
        dlg = PdfViewDialog(parent, drawing, view, current, lambda v: _save_view(asm, v))
        if run_dialog(dlg) != QtWidgets.QDialog.Accepted:
            return
        try:
            _keep_view(asm, dlg.view, drawing.notes)
        except OSError as e:                         # không nhớ được góc, chữ ghi thêm cho lần sau, vẫn xuất
            logging.getLogger("jig2d3d").warning("Không lưu được góc nhìn PDF: %s", e)
        _save_pdf(parent, asm, name, explode, open_after, drawing)
    finally:
        drawing.close()


def _save_pdf(parent, asm: Assembly, name: str, explode: float, open_after: bool, drawing: AsmDrawing):
    settings = QtCore.QSettings("jig2d3d", "jig2d3d")
    start = os.path.join(str(settings.value("pdf_dir", "")), name + ".pdf")
    path, _ = QtWidgets.QFileDialog.getSaveFileName(parent, tr("Xuất bản vẽ lắp ráp PDF"), start, "PDF (*.pdf)")
    if not path:
        return
    error = write_pdf(parent, asm, path, name, explode, drawing)
    if error:
        QtWidgets.QMessageBox.warning(parent, "PDF", tr("Lỗi xuất PDF:\n{e}", e=error))
        show_name_check_for(parent, tr("Lỗi xuất PDF:\n{e}", e=error))
    else:
        settings.setValue("pdf_dir", os.path.dirname(path))
        opened = open_after and QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))
        if not opened:               # bật "Mở PDF sau khi xuất" mà mở không được -> vẫn báo đã lưu ở đâu
            QtWidgets.QMessageBox.information(parent, "PDF", tr("Đã lưu: {fn}", fn=path))


def ask_export_excel(parent, asm: Assembly):
    """Hỏi nơi lưu rồi xuất Excel bảng linh kiện gia công."""
    settings = QtCore.QSettings("jig2d3d", "jig2d3d")
    stem = os.path.splitext(os.path.basename(asm.source))[0] + (f"_{asm.tag}" if asm.tag else "")
    start = os.path.join(str(settings.value("excel_dir", "") or os.path.dirname(asm.source)), stem + "_BOM.xlsx")
    path, _ = QtWidgets.QFileDialog.getSaveFileName(parent, tr("Xuất BOM Excel"), start, "Excel (*.xlsx)")
    if not path:
        return
    try:
        export_bom_excel(asm, path)
    except Exception as e:          # hay gặp: file đang mở trong Excel
        traceback.print_exc()
        QtWidgets.QMessageBox.warning(parent, "Excel", tr("Lỗi xuất Excel:\n{e}", e=why(e)))
        return
    settings.setValue("excel_dir", os.path.dirname(path))
    QtWidgets.QMessageBox.information(parent, "Excel", tr("Đã lưu: {fn}", fn=path))


def ask_export_views(parent, asm: Assembly):
    """Hỏi nơi lưu rồi xuất DXF hình chiếu đứng (block HC_…) để chỉnh chiều cao trong CAD."""
    stem = os.path.splitext(asm.source)[0] + (f"_{asm.tag}" if asm.tag else "")
    path, _ = QtWidgets.QFileDialog.getSaveFileName(parent, tr("Xuất hình chiếu đứng"), stem + "_hinhchieu.dxf",
                                                    "DXF (*.dxf)")
    if not path:
        return
    if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(asm.source)):
        QtWidgets.QMessageBox.warning(parent, "DXF", tr("Không được ghi đè lên bản vẽ gốc, hãy chọn tên khác."))
        return
    try:
        busy.run(parent, tr("Đang xuất hình chiếu đứng..."), lambda: export_front_view(asm, path))
    except Exception as e:
        traceback.print_exc()
        QtWidgets.QMessageBox.warning(parent, "DXF", tr("Lỗi xuất hình chiếu:\n{e}", e=why(e)))
        return
    QtWidgets.QMessageBox.information(parent, "DXF", tr(
        "Đã lưu: {fn}\n\nMở trong CAD, chép các block HC_… vào bản vẽ gốc (ngoài khung 'lapghep'), kéo lên / "
        "xuống để đổi chiều cao, rồi mở lại bản vẽ gốc trong phần mềm.", fn=path))


def ask_export_sides(parent, asm: Assembly, sides: tuple):
    """Hỏi nơi lưu rồi xuất DXF hình chiếu trước / sau / trái / phải chỉ để xem."""
    stem = os.path.splitext(asm.source)[0] + (f"_{asm.tag}" if asm.tag else "")
    tail = "_4phia" if len(sides) > 1 else "_" + SIDES[sides[0]][0].split("_")[1].lower()
    path, _ = QtWidgets.QFileDialog.getSaveFileName(parent, tr("Xuất hình chiếu để xem"), stem + tail + ".dxf", "DXF (*.dxf)")
    if not path:
        return
    if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(asm.source)):
        QtWidgets.QMessageBox.warning(parent, "DXF", tr("Không được ghi đè lên bản vẽ gốc, hãy chọn tên khác."))
        return
    try:
        busy.run(parent, tr("Đang xuất hình chiếu..."), lambda: export_side_views(asm, path, sides))
    except Exception as e:
        traceback.print_exc()
        QtWidgets.QMessageBox.warning(parent, "DXF", tr("Lỗi xuất hình chiếu:\n{e}", e=why(e)))
        return
    QtWidgets.QMessageBox.information(parent, "DXF", tr("Đã lưu: {fn}", fn=path))


VIEW_MIN_W = 820       # đủ ô Nét cạnh, Khung dây, thanh nút hướng nhìn (tiếng Việt) và 3 nút mặt cắt trên 1 hàng
VIEW_LEAST_W = 704     # màn hình 1366 px: nhường chỗ cho bảng, nút không đủ chỗ thì vào mũi tên » cuối thanh


class HideBar(QtWidgets.QFrame):
    """Ô nhỏ hiện cạnh chuột sau khi bấm 1 linh kiện trên hình 3D: tên linh kiện, nút ẩn, nút đổi thứ tự phân rã."""
    hide_parts = QtCore.Signal(list)
    step = QtCore.Signal(object, bool)         # (linh kiện, đi lên)
    step_auto = QtCore.Signal(object)

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("hideBar")
        rows = QtWidgets.QVBoxLayout(self)           # 2 hàng: 1 hàng thì rộng quá, bị đẩy ra xa chỗ vừa bấm
        rows.setContentsMargins(8, 4, 4, 4)
        rows.setSpacing(4)
        row, steps = QtWidgets.QHBoxLayout(), QtWidgets.QHBoxLayout()
        for r in (row, steps):
            r.setSpacing(4)
            rows.addLayout(r)
        self.name = QtWidgets.QLabel()
        self.one, self.all = QtWidgets.QPushButton(), QtWidgets.QPushButton()
        row.addWidget(self.name)
        for b in (self.one, self.all):
            b.setAutoDefault(False)
            b.setFocusPolicy(QtCore.Qt.NoFocus)          # phím mũi tên, F vẫn điều khiển hình 3D
            b.setToolTip(tr("Linh kiện ẩn cũng không vào PDF, Excel, STEP. Bấm \"Hiện tất cả\" ở bảng bên phải để hiện lại"))
            row.addWidget(b)
        self.one.clicked.connect(lambda: self.hide_parts.emit([self.part]))
        self.all.clicked.connect(lambda: self.hide_parts.emit(list(self.same)))
        self.step_label = QtWidgets.QLabel(tr("Phân rã:"))
        self.up, self.down, self.auto = (QtWidgets.QPushButton(t) for t in ("▲", "▼", tr("Tự động")))
        steps.addWidget(self.step_label)
        for b, tip in ((self.up, "Đưa lên 1 nấc: đổi chỗ với linh kiện kế trên khi phân rã"),
                       (self.down, "Đưa xuống 1 nấc: đổi chỗ với linh kiện kế dưới khi phân rã"),
                       (self.auto, "Trở về thứ tự phân rã tự động")):
            b.setAutoDefault(False)
            b.setFocusPolicy(QtCore.Qt.NoFocus)
            b.setToolTip(tr(tip))
            steps.addWidget(b)
        steps.addStretch(1)
        self.up.clicked.connect(lambda: self.step.emit(self.part, True))
        self.down.clicked.connect(lambda: self.step.emit(self.part, False))
        self.auto.clicked.connect(lambda: self.step_auto.emit(self.part))
        self.part, self.same = None, []
        self.hide()

    def open(self, part, same: list, at: QtCore.QPoint, area: QtCore.QRect, own_step: bool = False):
        """own_step: đang theo thứ tự phân rã người dùng chọn (có nút trả về tự động); at: chỗ chuột; area: khung hình 3D (cùng toạ độ với cha) – ô luôn nằm trọn trong đó."""
        self.part, self.same = part, same
        self.name.setText(strip_standard(part.block))
        self.one.setText(tr("Ẩn"))
        self.all.setText(tr("Ẩn cả {n} cái giống nhau", n=len(same)))
        self.all.setVisible(len(same) > 1)
        for w in (self.step_label, self.up, self.down):        # tấm nền luôn đứng yên
            w.setVisible(part.bn.pos != "BASE")
        self.auto.setVisible(own_step)
        self.layout().activate()
        self.adjustSize()
        x, y = at.x() + 14, at.y() + 14
        if x + self.width() > area.right():
            x = at.x() - 14 - self.width()
        if y + self.height() > area.bottom():
            y = at.y() - 14 - self.height()
        self.move(max(area.left(), x), max(area.top(), y))
        self.show()
        self.raise_()


class AssemblyView(QtWidgets.QWidget):
    """Hình 3D lớn của cả bộ + thanh công cụ (mức tách, nét cạnh, nhìn xuyên, tuỳ chọn PDF)."""
    part_clicked = QtCore.Signal(object)          # bấm linh kiện trên hình (None = bấm ra ngoài)

    def __init__(self, asm: Assembly, name: str):
        super().__init__()
        self.asm, self.name = asm, name
        self.selected = None
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.plotter, self.nav = make_plotter(self, self._center, axes=False)
        self.bar = make_view_bar(self.plotter)
        v.addWidget(self.plotter.interactor, 1)
        self.actors, self.edges, self._hit_actors = [], [], []
        self.meshes = []
        self._hits_cut = False                 # vùng chạm nhau đang bị mặt cắt cắt bớt
        self.section = SectionTool(self.plotter, self._section_items)      # mặt cắt X / Y / Z
        self.bar.addSeparator()
        self.bar.addActions(self.section.actions)
        self.section.changed.connect(self._section_changed)
        self.faces = FaceMeasure(self.plotter, self._measure_targets,      # đo khoảng cách giữa 2 mặt
                                 lambda: [self.section.cap] if self.section.cap is not None else [])
        v.addWidget(self.faces.label)
        self.hide_bar = HideBar(self)
        self._press = None
        self.faces.action.toggled.connect(lambda on: self.hide_bar.hide())
        self.plotter.interactor.installEventFilter(self)
        self.section.arrow.watch()             # sau cùng: bấm trúng mũi tên thì không chọn linh kiện / mặt đo
        self._active_hit: tuple[str, str] | None = None
        self.show_hits = True                    # nút Ẩn va chạm ở bảng bên phải
        shapes: dict[int, tuple] = {}                    # ốc, chốt lặp lại dùng chung 1 lưới (toạ độ riêng)
        for p in asm.parts:
            if id(p.verts) not in shapes:
                shapes[id(p.verts)] = poly_and_edges(p.verts, p.tris)
            mesh, edges = shapes[id(p.verts)]
            self.meshes.append(mesh)
            self.actors.append(self.plotter.add_mesh(mesh, color=part_color(p), smooth_shading=False, specular=0.25,
                                                     ambient=0.15, render=False, reset_camera=False))
            self.edges.append(self.plotter.add_mesh(edges, color=EDGE_COLOR, line_width=1.5, render=False,
                                                    reset_camera=False))

        bar = QtWidgets.QVBoxLayout()            # 2 hàng để thanh trượt luôn đủ rộng ở cửa sổ 1280px
        bar.setSpacing(4)
        row1, row2 = QtWidgets.QHBoxLayout(), QtWidgets.QHBoxLayout()
        self.level = QtWidgets.QLabel()
        row1.addWidget(self.level)
        self.sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl.setRange(0, 100)
        self.sl.setMinimumWidth(160)
        row1.addWidget(self.sl, 1)
        b_measure = QtWidgets.QToolButton()
        b_measure.setDefaultAction(self.faces.action)
        row1.addWidget(b_measure)
        self.btn_settings = QtWidgets.QToolButton()      # cửa sổ xem trước nối vào (BatchDialog)
        self.btn_settings.setText(tr("Cài đặt"))
        self.btn_settings.setToolTip(tr("Màu nền khung 3D, PDF có màu, mở PDF sau khi xuất"))
        row1.addWidget(self.btn_settings)
        self.cb_edges = QtWidgets.QCheckBox(tr("Nét cạnh"))
        self.cb_edges.setChecked(True)
        self.cb_wire = QtWidgets.QCheckBox(tr("Khung dây (nhìn xuyên)"))
        for cb in (self.cb_edges, self.cb_wire):
            cb.toggled.connect(lambda _: self.restyle())
            row2.addWidget(cb)
        row2.addWidget(self.bar, 1)                      # 6 hướng nhìn, ISO, phối cảnh
        bar.addWidget(self.section.row)                  # vị trí cắt, chỉ hiện khi đang bật X / Y / Z
        for r in (row1, row2):
            bar.addLayout(r)
        v.addLayout(bar)
        self.setMinimumWidth(VIEW_LEAST_W)

        self.sl.valueChanged.connect(lambda _: self.place(refit=True))
        self.sl.setValue(round(DEFAULT_EXPLODE * 100))       # luôn mở ở mức chưa phân tách
        self.place()
        set_view(self.plotter, zoom=1.2)

    # ------------------------------------------------------------------ bấm chọn linh kiện trên hình
    def eventFilter(self, obj, ev):
        t, E, Q = ev.type(), QtCore.QEvent.Type, QtCore.Qt
        if obj is not self.plotter.interactor:
            return False
        if t in (E.Wheel, E.Resize) or t == E.MouseButtonPress and ev.button() == Q.MiddleButton:
            self.hide_bar.hide()               # hình sắp dời đi, ô nút không còn nằm cạnh linh kiện
        if self.faces.on:                      # đang đo mặt: bấm là để chọn mặt
            self._press = None
        elif t in (E.MouseButtonPress, E.MouseButtonDblClick) and ev.button() == Q.LeftButton:
            self._press = ev.position()
        elif t == E.MouseButtonRelease and ev.button() == Q.LeftButton and self._press is not None:
            moved = (ev.position() - self._press).manhattanLength()
            self._press = None
            if moved <= 4:
                self.click(ev.position().toPoint())
        elif t == E.KeyPress:
            self.hide_bar.hide()
            if ev.key() == Q.Key_Escape and self.selected is not None:
                self.part_clicked.emit(None)
                return True
        return False

    def click(self, at: QtCore.QPoint):
        """at: toạ độ chuột trong khung hình 3D."""
        self.hide_bar.hide()
        shown = {a: p for p, a in zip(self.asm.parts, self.actors) if p.shown}
        cap = self.section.cap
        hit = pick_actor(self.plotter, [*shown, *([cap] if cap is not None else [])], at.x(), at.y())
        self._clicked_at = at
        if hit and hit[0] is cap:              # bấm trên mặt cắt
            part = self.asm.parts[self.section.part_at(hit[1])]
        else:
            part = shown.get(hit[0]) if hit else None
        self.part_clicked.emit(part)

    def offer_hide(self, part, same: list):
        """Hiện nút ẩn cạnh chỗ vừa bấm; same: các linh kiện cùng dòng trong bảng đang hiện."""
        w = self.plotter.interactor
        self.hide_bar.open(part, same, w.mapTo(self, self._clicked_at), QtCore.QRect(w.mapTo(self, QtCore.QPoint(0, 0)), w.size()),
                           has_own_step(self.asm, same))

    def export_pdf(self):
        """Bản vẽ lắp ráp PDF, đúng mức tách đang chọn (nút ở góc phải dưới cửa sổ xem trước)."""
        ask_export_pdf(self, self.asm, self.name, self.sl.value() / 100, pdf_style.open_after(),
                       current=self.view_angle())

    def view_angle(self) -> tuple[float, float, float]:
        """Góc đang xem trên khung 3D (xoay, nhìn từ trên xuống, nghiêng hình – độ)."""
        c = self.plotter.renderer.GetActiveCamera()
        return view_of(np.subtract(c.GetPosition(), c.GetFocalPoint()), c.GetViewUp())

    def export_views(self):
        ask_export_views(self, self.asm)

    def export_sides(self, sides: tuple):
        ask_export_sides(self, self.asm, sides)

    def _center(self):
        if not self.asm.parts:
            return 0.0, 0.0, 0.0
        zs = [p.z0 for p in self.asm.parts] + [p.z1 for p in self.asm.parts]
        b = np.array([p.plate.bounds for p in self.asm.parts])
        return ((b[:, 0].min() + b[:, 2].max()) / 2, (b[:, 1].min() + b[:, 3].max()) / 2, (min(zs) + max(zs)) / 2)

    def _section_items(self):
        return [(m, a, e, "#ffe14d" if p is self.selected else part_color(p), p.shown)
                for p, m, a, e in zip(self.asm.parts, self.meshes, self.actors, self.edges)]

    def _section_changed(self):
        self.hide_bar.hide()
        self.section.refresh()
        if self._hits_cut != (self.section.axis is not None):
            self._draw_hits()
        self.plotter.render()

    def _measure_targets(self):
        """Số đo lấy theo vị trí lắp khít, không theo mức tách đang xem."""
        return [Target(a, p.verts, p.tris, (p.x0, p.y0, p.z0)) for p, a in zip(self.asm.parts, self.actors)]

    def place(self, refit: bool = False):
        """Đặt các linh kiện theo chiều cao lắp + mức tách đang chọn."""
        self.hide_bar.hide()
        self.level.setText(tr("Mức tách các chi tiết: {p}%", p=self.sl.value()))
        offs = explode_offsets(self.asm, self.sl.value() / 100) if self.asm.parts else []
        for p, a, e, dz in zip(self.asm.parts, self.actors, self.edges, offs):
            a.SetPosition(p.x0, p.y0, p.z0 + dz)
            e.SetPosition(p.x0, p.y0, p.z0 + dz)
        if refit:
            self.plotter.reset_camera(render=False)      # giữ góc nhìn, thu/phóng cho vừa các tấm đã tách xa
        self._draw_hits()
        self.restyle()

    def focus_interference(self, pair: tuple[str, str] | None):
        """Thu về trạng thái lắp khít (mức tách 0%), bật nhìn xuyên và tô đỏ vùng chạm nhau."""
        self._active_hit = pair
        if pair is not None:
            if self.sl.value() != 0:
                self.sl.setValue(0)
            if not self.cb_wire.isChecked():
                self.cb_wire.setChecked(True)
        self._draw_hits()
        self.plotter.render()

    def _draw_hits(self):
        import pyvista as pv
        for name in self._hit_actors:
            self.plotter.remove_actor(name, render=False)
        self._hit_actors = []
        self._hits_cut = self.section.axis is not None
        if self.sl.value() != 0 or not self.show_hits or not self.asm.interferences:
            return
        for idx, (ba, bb, _, iv, it) in enumerate(self.asm.interferences):
            if len(it) == 0:
                continue
            hot = self._active_hit is None or self._active_hit == (ba, bb)
            faces = np.hstack([np.full((len(it), 1), 3), it]).ravel()
            m = pv.PolyData(iv, faces)
            name = f"_hit_{idx}"
            a = self.plotter.add_mesh(m, color="#ff1e1e" if hot else "#ff8888", opacity=0.95 if hot else 0.4,
                                      smooth_shading=False, name=name, pickable=False, render=False, reset_camera=False)
            if self._active_hit is None:       # đang xem đúng lỗi này thì hiện đủ, kể cả ở nửa đã cắt bỏ
                self.section.clip(a)
            self._hit_actors.append(name)

    def select(self, part):
        self.hide_bar.hide()
        self.selected = part
        self.restyle()

    def restyle(self):
        wire = self.cb_wire.isChecked()
        for p, a, e in zip(self.asm.parts, self.actors, self.edges):
            a.SetVisibility(p.shown)
            hot = p is self.selected
            color = "#ffe14d" if hot else part_color(p)
            a.prop.color = color
            a.prop.opacity = (0.35 if hot else 0.08) if wire else 1.0
            e.prop.color = color if wire else EDGE_COLOR
            e.SetVisibility(p.shown and (wire or self.cb_edges.isChecked()))
        self.section.refresh()
        self.faces.refresh()
        self.plotter.render()

    def close_plotter(self):
        try:
            self.plotter.close()
        except Exception:
            pass


HIT_TEXT = "chạm nhau"      # có trong mọi báo lỗi của phần kiểm tra va chạm (assembly.py)
ISSUE_ROWS = 3         # số dòng cảnh báo hiện cùng lúc


class AssemblyEditor(QtWidgets.QWidget):
    """Cột bên phải: thông tin đơn hàng, bảng linh kiện, danh sách lỗi. Chữ và hàng nhỏ để hiện nhiều dòng BOM nhất."""
    issues_changed = QtCore.Signal()     # bỏ qua / hiện lại báo lỗi
    materials_renamed = QtCore.Signal(dict)      # {tên cũ: tên mới}
    edited = QtCore.Signal()                     # vật liệu đổi ở một bảng

    def __init__(self, asm: Assembly, view: AssemblyView):
        super().__init__()
        self.asm, self.view = asm, view
        self.setObjectName("asmPanel")                   # cỡ chữ nhỏ riêng cho cột này: theme.py
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.setSpacing(4)
        self.body = QtWidgets.QWidget()                  # mọi thứ trừ phần cảnh báo: ẩn đi khi phóng to cảnh báo
        v = QtWidgets.QVBoxLayout(self.body)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        outer.addWidget(self.body, 1)
        hint = self.hint = QtWidgets.QLabel(tr("Chiều cao lắp lấy theo hình chiếu đứng (block HC_…) trong bản vẽ; không có "
                                   "thì theo tên block."))
        hint.setWordWrap(True)
        theme.set_prop(hint, role="muted")
        self.top_row = QtWidgets.QHBoxLayout()           # cửa sổ xem trước đặt ô ngôn ngữ (chọn bộ) ở cuối hàng này
        self.top_row.addWidget(hint, 1)
        v.addLayout(self.top_row)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(tr("Số bộ jig cần sản xuất:")))
        self.sets = QtWidgets.QSpinBox()
        self.sets.setRange(1, 99999)
        self.sets.setValue(asm.sets)
        self.sets.setKeyboardTracking(False)
        self.sets.setMinimumWidth(80)
        self.sets.valueChanged.connect(self._sets_changed)
        row.addWidget(self.sets)
        row.addSpacing(16)
        row.addWidget(QtWidgets.QLabel(tr("Mã hạng mục trên PDF:")))
        self.item_code = _ItemCode(project_codes(asm.parts), asm.item_code)
        self.item_code.setToolTip(tr("Mã in ở tiêu đề bản vẽ PDF: chọn trong danh sách hoặc gõ mã khác. Để trống thì tự lấy "
                                     "mã KTD có nhiều mã bản vẽ nhất trong bộ"))
        self.item_code.editTextChanged.connect(self._item_code_changed)
        row.addWidget(self.item_code, 100)
        row.addStretch(1)
        v.addLayout(row)
        order_rows = [row]                               # các hàng của đơn hàng / BOM: bộ tổng thể không có

        row = QtWidgets.QHBoxLayout()
        self.dates: dict[str, tuple[QtWidgets.QCheckBox, QtWidgets.QDateEdit]] = {}
        for attr, text in (("ordered", "Ngày khách đặt đơn:"), ("delivery", "Ngày giao hàng:")):
            check = QtWidgets.QCheckBox(tr(text))
            check.setToolTip(tr("Tích để điền ngày; ngày đã điền được in ở đầu bản vẽ PDF"))
            edit = _Date(getattr(asm, attr))
            check.setChecked(bool(getattr(asm, attr)))
            edit.setEnabled(check.isChecked())
            check.toggled.connect(lambda _, a=attr: self._date_changed(a))
            edit.dateChanged.connect(lambda _, a=attr: self._date_changed(a))
            row.addWidget(check)
            row.addWidget(edit)
            row.addSpacing(16)
            self.dates[attr] = (check, edit)
        row.addWidget(QtWidgets.QLabel(tr("Nội dung QR:")))
        self.qr = QtWidgets.QLineEdit(asm.qr_typed)
        self.qr.setClearButtonEnabled(True)              # bấm ✕ là trở về theo CAD
        self.qr.setPlaceholderText(tr("Theo CAD: {q}", q=asm.qr) if asm.qr else tr("Chưa có – gõ vào đây"))
        self.qr.setToolTip(tr("Nội dung khắc QR, in ngay trên bảng BOM của PDF. Để trống thì lấy thuộc tính QR của block "
                              "trong CAD"))
        self.qr.setMinimumWidth(120)
        self.qr.setCursorPosition(0)
        self.qr.textChanged.connect(self._qr_changed)
        row.addWidget(self.qr, 1)
        v.addLayout(row)
        order_rows.append(row)
        self.tier_height = TierHeight(asm)
        self.tier_height.changed.connect(self._tier_moved)
        v.addWidget(self.tier_height)

        host = QtWidgets.QWidget()
        tables = QtWidgets.QVBoxLayout(host)
        tables.setContentsMargins(0, 0, 0, 0)
        tables.setSpacing(4)

        def title(text: str) -> QtWidgets.QLabel:
            lb = QtWidgets.QLabel(tr(text))
            theme.set_prop(lb, role="heading")
            tables.addWidget(lb)
            return lb

        row = QtWidgets.QHBoxLayout()
        self.table_title = title("Linh kiện gia công")
        row.addWidget(self.table_title)
        self.btn_excel = QtWidgets.QPushButton(tr("Xuất BOM Excel"))
        self.btn_excel.setToolTip(tr("File Excel chỉ gồm linh kiện gia công: mã linh kiện, vật liệu, số lượng"))
        self.btn_excel.clicked.connect(lambda: ask_export_excel(self, self.asm))
        self.btn_show_all = QtWidgets.QPushButton()
        self.btn_show_all.setAutoDefault(False)
        self.btn_show_all.setToolTip(tr("Hiện lại mọi linh kiện đã ẩn (bấm Ẩn trên hình 3D hoặc bỏ tích trong bảng)"))
        self.btn_show_all.clicked.connect(self.show_all)
        names = self.btn_names = QtWidgets.QPushButton(tr("Đổi tên vật liệu…"))
        names.clicked.connect(self._rename_materials)
        row.addSpacing(12)
        row.addWidget(self.btn_excel)
        row.addWidget(self.btn_show_all)
        self.btn_hide_std, self.btn_hide_all, self.btn_hits = (QtWidgets.QPushButton() for _ in range(3))
        for b, fn in ((self.btn_hide_std, self.toggle_standard), (self.btn_hide_all, self.hide_all),
                      (self.btn_hits, self.toggle_hits)):
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(names)
        v.addLayout(row)                                 # ngoài vùng cuộn: bảng dài vẫn thấy nút hiện tất cả
        self.table = PartTable(asm, machined_parts(asm))
        tables.addWidget(self.table)
        self.standard_title = title("Linh kiện tiêu chuẩn")
        self.standard = PartTable(asm, standard_parts(asm))
        tables.addWidget(self.standard)
        self.tables = (self.table, self.standard)
        for t in self.tables:
            t.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
            t.changed.connect(self._edited)
            t.renamed.connect(self._material_changed)
            t.picked.connect(lambda p, src=t: self._picked(src, p))
            t.shown_changed.connect(self._shown_changed)
            t.resorted.connect(lambda src=t: self._follow_sort(src))
            t.resorted.connect(self._material_changed)
            t.side_changed.connect(self._side_changed)
            t.step_wanted.connect(self.move_step)
            t.step_auto.connect(self.auto_step)

        row = QtWidgets.QHBoxLayout()
        self.btn_move = QtWidgets.QPushButton(tr("Chuyển sang bảng phụ"))
        self.btn_move.setToolTip(tr("Chọn 1 dòng ở bảng trên rồi bấm: linh kiện đó rời sang bảng phụ"))
        self.btn_move.clicked.connect(self._move_to_extra)
        add = QtWidgets.QPushButton(tr("Thêm dòng bảng phụ"))
        add.clicked.connect(self._add_row)
        row.addWidget(self.btn_move)
        row.addWidget(add)
        row.addSpacing(16)
        self.btn_up, self.btn_down = QtWidgets.QPushButton("▲ " + tr("Lên")), QtWidgets.QPushButton("▼ " + tr("Xuống"))
        for b, by in ((self.btn_up, -1), (self.btn_down, 1)):
            b.setAutoDefault(False)
            b.setToolTip(tr("Bấm chọn 1 dòng rồi bấm nút này để đổi thứ tự trong bảng và trong PDF (hoặc kéo số thứ tự)"))
            b.clicked.connect(lambda _=False, by=by: self._step_row(by))
            row.addWidget(b)
        row.addStretch(1)
        tables.addLayout(row)
        order_rows.append(row)
        self.extra_title = title("Bảng phụ")
        self.extra = ExtraTable(asm)
        self.extra.changed.connect(self._material_changed)
        self.extra.restyled.connect(self._edited)
        self.extra.removed.connect(self._regroup)
        self.extra.picked.connect(lambda p: self._picked(self.extra, p))
        tables.addWidget(self.extra)
        self.store_title = title("Kho linh kiện phụ")
        self.store = ExtraStoreTable()
        self.store.add_requested.connect(self._add_from_store)
        tables.addWidget(self.store)
        row = QtWidgets.QHBoxLayout()
        b_add = QtWidgets.QPushButton(tr("Thêm vào bảng phụ"))
        b_add.setToolTip(tr("Chọn linh kiện trong kho rồi bấm (hoặc bấm đúp): thêm 1 dòng vào bảng phụ, không cần chèn vào bản vẽ 2D"))
        b_add.clicked.connect(self.store.request)
        b_del = QtWidgets.QPushButton(tr("Xoá khỏi kho"))
        b_del.clicked.connect(self.store.delete_selected)
        row.addWidget(b_add)
        row.addWidget(b_del)
        row.addStretch(1)
        tables.addLayout(row)
        self.order_rows = [*order_rows, row]
        self.extra.stored.connect(self.store.refill)
        self.extra.learn()
        tables.addStretch(1)
        self._align_columns()

        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        self.scroll.setWidget(host)
        v.addWidget(self.scroll, 1)
        self.issues = QtWidgets.QListWidget()
        self.issues.setWordWrap(True)
        self.issues.itemClicked.connect(self._issue_clicked)
        self.issue_box = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.issue_box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(4)
        self.issue_filter = IssueFilter(self.issues, self.issue_box)
        self.issue_filter.changed.connect(self._fit_issues)
        col.addWidget(self.issue_filter)
        col.addWidget(self.issues, 1)
        row.addLayout(col, 1)
        self.btn_zoom = QtWidgets.QPushButton()
        self.btn_zoom.setCheckable(True)
        self.btn_zoom.toggled.connect(self._zoom_issues)
        row.addWidget(self.btn_zoom, 0, QtCore.Qt.AlignTop)
        outer.addWidget(self.issue_box)
        self.issue_actions = IssueActions(self.issues, lambda: (self.asm, self.asm.source))
        self.issue_actions.changed.connect(self._issues_changed)
        self.issue_actions.hide()                # cửa sổ xem trước đặt ở hàng nút dưới cùng (BatchDialog)
        self.save_error = ""
        self._issues_key = None                  # nội dung danh sách thông báo đang hiện
        self._zoom_issues(False)
        if asm.overview:
            self._only_check()
        self.view.part_clicked.connect(self._clicked_3d)
        self.view.hide_bar.hide_parts.connect(self.hide_parts)
        self.view.hide_bar.step.connect(lambda p, up: self._step_3d(p, lambda: self.move_step([p], up)))
        self.view.hide_bar.step_auto.connect(lambda p: self._step_3d(p, lambda: self.auto_step(self.view.hide_bar.same)))
        self.refresh()

    def _only_check(self):
        """Bộ tổng thể: chỉ kiểm tra vị trí giữa các hạng mục, bỏ mọi thứ của đơn hàng và BOM."""
        self.hint.setText(tr("Tổng thể chỉ để kiểm tra vị trí giữa các hạng mục. BOM, số bộ, ngày giao: chọn từng hạng mục ở ô Bộ lắp ráp."))
        for row in self.order_rows:
            for k in range(row.count()):
                if w := row.itemAt(k).widget():
                    w.hide()
        for w in (self.btn_excel, self.btn_names, self.store_title, self.store):
            w.hide()
        self.table_title.setText(tr("Linh kiện"))
        self.extra.setEnabled(False)

    def _zoom_issues(self, on: bool):
        """Phần cảnh báo chiếm hết cột bên phải, hoặc thu về ISSUE_ROWS dòng."""
        self.body.setVisible(not on)
        self.btn_zoom.setText(tr("Thu nhỏ") if on else tr("Phóng to"))
        self.btn_zoom.setToolTip(tr("Thu nhỏ phần cảnh báo") if on else tr("Phóng to phần cảnh báo hết bảng bên phải"))
        self._fit_issues()

    def _show_issues(self):
        """Hết cảnh báo thì ẩn cả khung; đang phóng to thì thu về, kẻo cột bên phải trống trơn."""
        some = self.issues.count() > 0
        if not some:
            self.btn_zoom.setChecked(False)
        self.issue_box.setVisible(some)

    def needed_width(self) -> int:
        """Bề rộng để các bảng không phải cuộn ngang."""
        return max(t.needed_width() for t in self.tables) + 4

    def _align_columns(self):
        """2 bảng linh kiện dùng chung độ rộng cột cho thẳng hàng, chiều cao vừa số dòng."""
        widths = [max(w) for w in zip(*(t._col_w for t in self.tables))]
        for t in self.tables:
            t.set_widths(widths)
            t.fit_height()
        for w in (self.standard_title, self.standard):        # bộ không có linh kiện mua sẵn: đỡ 1 bảng trống
            w.setVisible(bool(self.standard.groups))
        self.extra.setVisible(bool(self.asm.extra))
        self.extra_title.setVisible(bool(self.asm.extra))

    def _picked(self, source, part):
        for t in (*self.tables, self.extra):
            if t is not source and (part is not None or source.selectionModel().hasSelection()):
                t.blockSignals(True)
                t.clearSelection()
                t.setCurrentCell(-1, -1)
                t.blockSignals(False)
        self.view.select(part)

    def _clicked_3d(self, part):
        """Bấm linh kiện trên hình 3D: sáng dòng của nó trong bảng (cuộn tới nơi) và hiện nút ẩn cạnh chuột."""
        found = None
        for t in (*self.tables, self.extra):
            row = t.row_of(part) if part is not None else -1
            t.blockSignals(True)
            if row >= 0:
                found = (t, row)
                t.selectRow(row)
            else:
                t.clearSelection()
                t.setCurrentCell(-1, -1)
            t.blockSignals(False)
        self.view.select(part)
        if found is None:
            return
        self.tier_height.show_tier(part.tier)
        self.btn_zoom.setChecked(False)                  # bảng đang bị danh sách cảnh báo che
        t, row = found
        at = t.viewport().mapTo(self.scroll.widget(), t.visualRect(t.model().index(row, 0)).center())
        self.scroll.ensureVisible(self.scroll.horizontalScrollBar().value(), at.y(), 0, 2 * ROW_H)
        same = t.groups[row] if t is not self.extra else row_parts(self.asm, self.asm.extra[row])
        self.view.offer_hide(part, [q for q in same if q.shown])

    def hide_parts(self, parts: list):
        """Ẩn linh kiện, y như bỏ tích trong bảng (không vào PDF / Excel / STEP)."""
        for p in parts:
            p.shown = False
        self._clicked_3d(None)
        self._sync_shown()

    def hide_all(self):
        """Ẩn hết để rồi chỉ tích lại vài linh kiện cần xem."""
        self.hide_parts(self.asm.parts)

    def toggle_standard(self):
        """Ẩn / hiện lại mọi linh kiện tiêu chuẩn (block lktc_…), kể cả cái đã chuyển sang bảng phụ."""
        parts = [p for p in self.asm.parts if is_standard(p.block)]
        if any(p.shown for p in parts):
            self.hide_parts(parts)
            return
        for p in parts:
            p.shown = True
        self._sync_shown()

    def toggle_hits(self):
        """Ẩn / hiện kết quả kiểm tra va chạm: vùng đỏ trên 3D và các dòng "chạm nhau". Chỉ là cách xem, mở lại bản vẽ thì hiện đủ."""
        self.view.show_hits = not self.view.show_hits
        self.view.focus_interference(None)
        self.refresh()

    def _show_hide_buttons(self):
        std = [p for p in self.asm.parts if is_standard(p.block)]
        off = bool(std) and not any(p.shown for p in std)
        self.btn_hide_std.setText(tr("Hiện tiêu chuẩn") if off else tr("Ẩn tiêu chuẩn"))
        self.btn_hide_std.setToolTip(tr("Ẩn / hiện tất cả linh kiện tiêu chuẩn. Linh kiện ẩn cũng không vào PDF, Excel, STEP"))
        self.btn_hide_std.setEnabled(bool(std))
        self.btn_hide_all.setText(tr("Ẩn tất cả"))
        self.btn_hide_all.setToolTip(tr("Ẩn tất cả linh kiện, rồi tích lại trong bảng những cái cần xem. Linh kiện ẩn cũng không vào PDF, Excel, STEP"))
        self.btn_hide_all.setEnabled(any(p.shown for p in self.asm.parts))
        n = sum(HIT_TEXT in i.message for i in self.asm.issues)
        self.btn_hits.setText(tr("Ẩn va chạm") if self.view.show_hits else tr("Hiện va chạm ({n})", n=n))
        self.btn_hits.setToolTip(tr("Ẩn / hiện tất cả kết quả kiểm tra va chạm: vùng đỏ trên hình 3D và các dòng báo chạm nhau"))
        self.btn_hits.setEnabled(n > 0)

    def show_all(self):
        for p in self.asm.parts:
            p.shown = True
        self._sync_shown()

    def _sync_shown(self):
        for t in self.tables:
            t.show_checks()
        self._shown_changed()

    def _regroup(self):
        """Linh kiện vừa đổi bảng: dựng lại cả 3 bảng."""
        self.table.set_parts(machined_parts(self.asm))
        self.standard.set_parts(standard_parts(self.asm))
        self.extra.refill()
        self._align_columns()
        self.view.select(None)
        self._material_changed()

    def _follow_sort(self, source):
        """Kiểu sắp cột lưu chung 1 chỗ (Assembly.sort): bảng kia theo ngay, không đợi mở lại mới đổi thứ tự."""
        for t in self.tables:
            if t is not source and not t.manual and t._sort != self.asm.sort:
                t._sort = self.asm.sort
                t._order_groups()
                t._fill()
                t._show_sort()

    def _step_row(self, by: int):
        """Nút Lên / Xuống: đổi chỗ dòng đang chọn ở bảng nào thì bảng đó."""
        table = next((t for t in (*self.tables, self.extra) if t.selectionModel().selectedRows()), None)
        if table is None:
            QtWidgets.QMessageBox.information(self, tr("Thứ tự dòng"), tr("Hãy bấm chọn 1 dòng trong bảng trước."))
            return
        table.drag.step(by)

    def _move_to_extra(self):
        part = next((p for p in (t.current_part() for t in self.tables) if p is not None), None)
        if part is None:
            QtWidgets.QMessageBox.information(self, tr("Bảng phụ"),
                                              tr("Hãy bấm chọn 1 linh kiện trong bảng trước."))
            return
        move_to_extra(self.asm, part.block)
        self._regroup()

    def _add_row(self):
        self.asm.extra.append(ExtraRow(qty=1))
        self._regroup()

    def _add_from_store(self, items: list):
        for d in items:
            self.asm.extra.append(ExtraRow(qty=1, code=d["code"], alias=d["alias"], material=d["material"]))
        self._regroup()

    def _sets_changed(self, value: int):
        self.asm.sets = value
        for t in self.tables:
            t.show_totals()
        self._material_changed()

    def _item_code_changed(self, text: str):
        self.asm.item_code = text.strip()
        self._material_changed()

    def _qr_changed(self, text: str):
        self.asm.qr_typed = text.strip()
        self._material_changed()

    def _date_changed(self, attr: str):
        check, edit = self.dates[attr]
        edit.setEnabled(check.isChecked())
        setattr(self.asm, attr, edit.date().toString(QtCore.Qt.ISODate) if check.isChecked() else "")
        self._material_changed()

    def _edited(self):
        self.extra.show_values()
        self._material_changed()
        self.edited.emit()

    def _rename_materials(self):
        dlg = MaterialNamesDialog(self)
        if dlg.exec():
            self.apply_renames(dlg.renames)

    def set_values(self, parts, **values):
        """Đặt vật liệu / màu cho các linh kiện (chọn ở thẻ linh kiện), cập nhật bảng, 3D và file lưu."""
        for t in self.tables:
            t._freeze(C_MAT, C_MASS, C_COLOR)
        for q in parts:
            for attr, value in values.items():
                setattr(q, attr, value)
        for t in self.tables:
            t.show_values()
        self.extra.show_values()
        self.view.restyle()
        self._material_changed()

    def apply_renames(self, renames: dict):
        for q in (*self.asm.parts, *self.asm.extra):
            q.material = renames.get(q.material, q.material)
        for t in self.tables:
            t.reload_materials()
        self.extra.reload_materials()
        self._align_columns()
        self._material_changed()
        self.materials_renamed.emit(renames)

    def _shown_changed(self):
        self.view.hide_bar.hide()
        self.extra.show_numbers()
        self.view.restyle()
        self.refresh()

    def _issue_clicked(self, item):
        pair = item.data(QtCore.Qt.UserRole)
        if pair:
            self.view.focus_interference(pair)

    def _issues_changed(self):
        self.refresh()
        self.issues_changed.emit()

    def _tier_moved(self):
        """Vừa đổi chiều cao cả bộ phụ: dời trên 3D, lưu, cập nhật cảnh báo chạm nhau / lơ lửng."""
        for t in self.tables:
            t.sync()
        self.view.focus_interference(None)
        self.view.place(refit=self.view.sl.value() > 0)
        self._material_changed()
        self.issues_changed.emit()

    def _side_changed(self):
        for t in self.tables:
            t.sync()                             # màu chữ theo nấc tách
        self._material_changed()
        if self.view.sl.value() == 0:            # đang lắp khít: tách ra mới thấy thứ tự vừa đổi
            self.view.sl.setValue(100)
        else:
            self.view.place(refit=True)

    def move_step(self, parts: list, up: bool):
        """Đổi thứ tự phân rã: lên / xuống 1 nấc (nút trên hình 3D, chuột phải trong bảng)."""
        if move_step(self.asm, parts, up):
            self._side_changed()
        else:
            self.flash(tr("Linh kiện đã ở ngoài cùng, không còn gì để đổi chỗ."))

    def auto_step(self, parts: list):
        auto_step(self.asm, parts)
        self._side_changed()

    def _step_3d(self, part, action):
        """Bấm nút trên hình: làm xong giữ nguyên ô nút để bấm tiếp."""
        same = self.view.hide_bar.same
        action()
        self.view.offer_hide(part, same)

    def _material_changed(self):
        try:
            save_positions(self.asm)
            self.save_error = ""
        except OSError as e:
            traceback.print_exc()
            self.save_error = why(e)
        self.refresh()

    def flash(self, text: str, ms: int = 3000):
        """Hiện 1 dòng thông báo ở đầu danh sách thông báo, tự mất sau `ms` mili giây."""
        item = QtWidgets.QListWidgetItem("✔ " + text)
        item.setForeground(QtGui.QColor(theme.SUCCESS))
        self.issues.insertItem(0, item)
        self._show_issues()
        self._fit_issues()
        self.issues.scrollToTop()

        def drop():
            try:
                row = self.issues.row(item)
                if row >= 0:
                    self.issues.takeItem(row)
                self._show_issues()
                self._fit_issues()
            except RuntimeError:       # cửa sổ đã đóng
                pass
        QtCore.QTimer.singleShot(ms, drop)

    def refresh(self):
        hidden = sum(not p.shown for p in self.asm.parts)
        self.btn_show_all.setText(tr("Hiện tất cả ({n} đang ẩn)", n=hidden) if hidden else tr("Hiện tất cả"))
        self.btn_show_all.setEnabled(hidden > 0)
        self._show_hide_buttons()
        self.item_code.show_auto(project_code(self.asm.only_shown().parts) or self.view.name)
        key = (get_lang(), self.view.show_hits, self.save_error, self.asm.ordered, self.asm.delivery, self.asm.qr_typed,
               [tuple(x[:3]) for x in self.asm.interferences],
               [(i.level, i.message) for i in self.asm.issues])
        if key == self._issues_key:             # không đổi thì để yên: giữ chỗ đang cuộn, dòng đang chọn
            return
        self._issues_key = key
        self.issues.clear()
        if self.save_error:
            bad = QtWidgets.QListWidgetItem(tr("Không lưu được vị trí lắp: {e}", e=self.save_error))
            bad.setData(KIND_ROLE, ERROR)
            self.issues.addItem(bad)
        if self.asm.ordered and self.asm.delivery and self.asm.delivery < self.asm.ordered:
            late = QtWidgets.QListWidgetItem("⚠ " + tr("Ngày giao hàng đang sớm hơn ngày khách đặt đơn."))
            late.setForeground(QtGui.QColor(theme.WARNING))
            late.setData(KIND_ROLE, WARN)
            self.issues.addItem(late)
        if self.asm.qr and self.asm.qr_typed and self.asm.qr_typed != self.asm.qr:
            other = QtWidgets.QListWidgetItem("⚠ " + tr("Nội dung QR gõ ở đây khác trong CAD ('{q}'): PDF in theo chữ gõ ở đây.",
                                                       q=self.asm.qr))
            other.setForeground(QtGui.QColor(theme.WARNING))
            other.setData(KIND_ROLE, WARN)
            self.issues.addItem(other)
        hit_pairs = {(ba, bb): (ba, bb) for ba, bb, *_ in self.asm.interferences}
        same: dict[tuple, list[int]] = {}             # cùng 1 câu (14 con ốc cùng chạm đai ốc) -> 1 dòng kèm số lần
        for row, i in enumerate(self.asm.issues):
            if HIT_TEXT in i.message and not self.view.show_hits:
                continue
            same.setdefault((i.level, i.message), []).append(row)
        for rows in same.values():
            i = self.asm.issues[rows[0]]
            text = f"{i.icon} " + (f"(×{len(rows)}) " if len(rows) > 1 else "") + tr(i.message)
            it = QtWidgets.QListWidgetItem(text)
            it.setToolTip(text)
            it.setData(ISSUE_ROLE, rows)
            it.setData(KIND_ROLE, kind_of(i))
            it.setForeground(QtGui.QColor(theme.LEVEL_COLORS.get(i.level, theme.WARNING)))
            for (ba, bb) in hit_pairs:
                if f"'{ba}' và '{bb}' chạm nhau" in i.message:
                    it.setData(QtCore.Qt.UserRole, (ba, bb))
                    it.setToolTip(text + "\n" + tr("Bấm để xem vùng chạm nhau màu đỏ trên 3D"))
                    break
            self.issues.addItem(it)
        self.issue_filter.apply()
        self._show_issues()
        self._fit_issues()
        self.issue_actions.update_state()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if e.size().width() != e.oldSize().width():
            QtCore.QTimer.singleShot(0, self._fit_issues)

    def _fit_issues(self):
        """Cao tối đa ISSUE_ROWS dòng (nhiều hơn thì cuộn), nhường chỗ cho bảng linh kiện."""
        try:
            if self.btn_zoom.isChecked():
                self.issues.setMinimumHeight(0)
                self.issues.setMaximumHeight(16777215)       # QWIDGETSIZE_MAX
                return
            hints = [self.issues.sizeHintForRow(r) for r in range(self.issues.count())
                     if not self.issues.item(r).isHidden()]
        except RuntimeError:            # cửa sổ vừa đóng
            return
        if hints:
            self.issues.setFixedHeight(min(sum(hints), ISSUE_ROWS * min(hints)) + 2 * self.issues.frameWidth() + 2)
