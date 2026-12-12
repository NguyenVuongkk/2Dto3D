"""Khung xem 3D bộ lắp ghép: hình lớn (nét cạnh, mức tách), bảng đổi vị trí lắp + vật liệu, xuất PDF."""
from __future__ import annotations

import os
import traceback

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core.assembly import Assembly, explode_offsets, reset_positions, save_positions, set_position
from ..core.part_colors import PART_COLORS, part_rgb
from ..core.solid import PART_DENSITY
from ..i18n import tr
from . import theme
from .nav3d import set_view
from .viewbar import make_view_bar
from .asm_pdf import DEFAULT_EXPLODE, export_assembly_pdf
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
    rgb = part_rgb(p.color)
    return "#%02x%02x%02x" % rgb if rgb else role_color(p)


class ColorBox(QtWidgets.QComboBox):
    """Ô chọn màu 1 linh kiện: Tự động + 9 màu cơ bản của AutoCAD; bỏ qua con lăn để không đổi nhầm."""

    def __init__(self, current: int = 0):
        super().__init__()
        self.addItem(tr("Tự động"), 0)
        for aci, (name, rgb) in PART_COLORS.items():
            pm = QtGui.QPixmap(14, 14)
            pm.fill(QtGui.QColor(*rgb))
            self.addItem(QtGui.QIcon(pm), f"{aci} {tr(name)}", aci)
        self.setCurrentIndex(self.findData(current))
        f13 = QtGui.QFont("Segoe UI")
        f13.setPixelSize(13)
        w = max(QtGui.QFontMetrics(f13).horizontalAdvance(self.itemText(i)) for i in range(self.count()))
        self.setMinimumWidth(w + CHROME_COMBO + 20)

    def wheelEvent(self, e):
        e.ignore()


def role_color(p) -> str:
    c = ROLE_COLORS[p.bn.pos]
    return c if isinstance(c, str) else c[(p.bn.level - 1) % len(c)]


def poly_and_edges(verts, tris):
    """Lưới pyvista và các nét cạnh của nó (chỗ 2 mặt gấp nhau từ 30°)."""
    import pyvista as pv
    faces = np.hstack([np.full((len(tris), 1), 3), tris]).ravel()
    mesh = pv.PolyData(verts, faces)
    edges = mesh.extract_feature_edges(feature_angle=30, boundary_edges=False,
                                       non_manifold_edges=False, manifold_edges=False)
    return mesh, edges


def make_plotter(parent, center):
    """Khung 3D nhúng trong hộp thoại, điều khiển chuột kiểu SolidWorks (tôn trọng tuỳ chọn đảo chiều lăn)."""
    from pyvistaqt import QtInteractor
    from vtkmodules.vtkInteractionStyle import vtkInteractorStyleUser
    from .nav3d import SWNavigator, set_perspective
    pl = QtInteractor(parent)
    pl.set_background(theme.VIEW3D_BG, top=theme.VIEW3D_BG_TOP)
    pl.add_axes(line_width=2)
    set_perspective(pl.renderer.GetActiveCamera(), False)
    pl.iren.interactor.SetInteractorStyle(vtkInteractorStyleUser())
    return pl, SWNavigator(pl, pl.interactor, center, lambda: _setting("wheel_reverse", False))


CHROME_COMBO = 44     # lề + nút thả xuống của ô chọn trong bảng (theme.py: padding 6 + 18, viền 2)
CHROME_SPIN = 32      # lề + cặp nút tăng/giảm của ô số trong bảng
CHROME_CELL = 22      # lề trái phải của ô chữ trong bảng


class MaterialBox(QtWidgets.QComboBox):
    """Ô chọn vật liệu của 1 linh kiện; bỏ qua con lăn để cuộn trang không đổi nhầm vật liệu."""

    def __init__(self, current: str):
        super().__init__()
        for name in PART_DENSITY:
            self.addItem(tr(name), name)
        self.setCurrentIndex(self.findData(current))
        f13 = QtGui.QFont("Segoe UI")
        f13.setPixelSize(13)
        w = max(QtGui.QFontMetrics(f13).horizontalAdvance(tr(n)) for n in PART_DENSITY)
        self.setMinimumWidth(w + CHROME_COMBO)

    def wheelEvent(self, e):
        e.ignore()


class _PosBox(QtWidgets.QComboBox):
    def __init__(self):
        super().__init__()
        labels = (("BASE", "Tấm nền"), ("TREN", "Lắp trên"), ("DUOI", "Lắp dưới"), ("CHOT", "Chốt"))
        for key, text in labels:
            self.addItem(tr(text), key)
        f13 = QtGui.QFont("Segoe UI")
        f13.setPixelSize(13)
        w = max(QtGui.QFontMetrics(f13).horizontalAdvance(tr(t)) for _, t in labels)
        self.setMinimumWidth(w + CHROME_COMBO)

    def wheelEvent(self, e):
        e.ignore()


class _Spin(QtWidgets.QDoubleSpinBox):
    def __init__(self, lo: float, hi: float, decimals: int):
        super().__init__()
        self.setRange(lo, hi)
        self.setDecimals(decimals)
        self.setKeyboardTracking(False)          # gõ xong mới xếp lại

    def wheelEvent(self, e):
        e.ignore()


class PartTable(QtWidgets.QTableWidget):
    """Bảng linh kiện trong bộ lắp ghép: đổi vị trí, cấp, khoảng cách, vật liệu từng dòng."""
    changed = QtCore.Signal()      # đổi vật liệu
    painted = QtCore.Signal()      # đổi màu
    moved = QtCore.Signal()        # đổi vị trí -> đã xếp lại
    picked = QtCore.Signal(object)  # bấm vào dòng -> linh kiện
    shown_changed = QtCore.Signal()  # tích / bỏ tích hiện-xuất linh kiện

    def __init__(self, asm: Assembly):
        # linh kiện giống nhau (cùng tên block, vị trí, cấp, khe, vật liệu) gộp thành 1 dòng, ghi số lượng
        groups: dict[tuple, list] = {}
        for q in asm.parts:
            groups.setdefault((q.block, q.bn.pos, q.bn.level, round(q.bn.gap, 4), q.material, q.color),
                              []).append(q)
        self.groups = sorted(groups.values(), key=lambda g: -g[0].z1)      # trên xuống dưới
        super().__init__(len(self.groups), 8)
        self.asm = asm
        self.parts = [g[0] for g in self.groups]                 # đại diện mỗi dòng
        self.rows: list[tuple] = []
        self.colors: list[ColorBox] = []
        self.setHorizontalHeaderLabels([tr(t) for t in (
            "Linh kiện", "SL", "Vị trí", "Cấp", "Khe (mm)", "Vật liệu", "Màu", "Khối lượng")])
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        hh = self.horizontalHeader()
        hh.setStretchLastSection(False)
        for c in range(8):                       # độ rộng tính sẵn theo nội dung, vẫn cho kéo chỉnh
            hh.setSectionResizeMode(c, QtWidgets.QHeaderView.Interactive)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        for row, p in enumerate(self.parts):
            name_item = QtWidgets.QTableWidgetItem(p.block)
            name_item.setFlags(name_item.flags() | QtCore.Qt.ItemIsUserCheckable)
            name_item.setCheckState(QtCore.Qt.Checked if p.shown else QtCore.Qt.Unchecked)
            self.setItem(row, 0, name_item)
            qty = QtWidgets.QTableWidgetItem(str(len(self.groups[row])))
            qty.setTextAlignment(QtCore.Qt.AlignCenter)
            self.setItem(row, 1, qty)
            pos, level, gap = _PosBox(), _Spin(1, 20, 0), _Spin(-2000, 2000, 2)
            mat = MaterialBox(p.material)
            for c, w in enumerate((pos, level, gap, mat), start=2):
                self.setCellWidget(row, c, w)
            color = ColorBox(p.color)
            self.setCellWidget(row, 6, color)
            self.colors.append(color)
            self.setItem(row, 7, QtWidgets.QTableWidgetItem(self._mass_text(row)))
            self.rows.append((pos, level, gap, mat))
            pos.currentIndexChanged.connect(lambda _, r=row: self._move(r))
            level.valueChanged.connect(lambda _, r=row: self._move(r))
            gap.valueChanged.connect(lambda _, r=row: self._move(r))
            mat.currentIndexChanged.connect(lambda _, r=row: self._pick(r))
            color.currentIndexChanged.connect(lambda _, r=row: self._paint(r))
        self.sync()
        self.resizeRowsToContents()
        self._fit_columns()
        self.itemSelectionChanged.connect(self._selected)
        self.itemChanged.connect(self._check_changed)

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
        self.shown_changed.emit()

    def _mass_text(self, row: int) -> str:
        return fmt_mass(sum(q.mass_g for q in self.groups[row]))

    def _fit_columns(self):
        """Mỗi cột vừa đủ nội dung dài nhất: mã bản vẽ đọc trọn, ô số / ô chọn không thừa chỗ."""
        f13 = QtGui.QFont("Segoe UI")
        f13.setPixelSize(13)
        fm = QtGui.QFontMetrics(f13)
        fb = QtGui.QFont(f13)
        fb.setBold(True)
        fmb = QtGui.QFontMetrics(fb)
        head = [fmb.horizontalAdvance(tr(t)) + CHROME_CELL for t in (
            "Linh kiện", "SL", "Vị trí", "Cấp", "Khe (mm)", "Vật liệu", "Màu", "Khối lượng")]
        pos, level, gap, mat = self.rows[0] if self.rows else (None,) * 4
        gap_txt = "-2000.00"
        want = [
            max((fm.horizontalAdvance(p.block) for p in self.parts), default=0) + CHROME_CELL + 22,         # + ô tích
            fm.horizontalAdvance("0000") + CHROME_CELL,
            pos.minimumWidth() if pos else 0,
            fm.horizontalAdvance("20") + CHROME_SPIN + 8,
            fm.horizontalAdvance(gap_txt) + CHROME_SPIN + 6,
            mat.minimumWidth() if mat else 0,
            self.colors[0].minimumWidth() if self.colors else 0,
            max((fm.horizontalAdvance(self._mass_text(r)) for r in range(len(self.parts))), default=0) + CHROME_CELL,
        ]
        self._col_w = [max(a, b) for a, b in zip(want, head)]
        for c, w in enumerate(self._col_w):
            self.setColumnWidth(c, w)

    def needed_width(self) -> int:
        """Bề rộng khung bảng để thấy đủ mọi cột mà không có thanh cuộn ngang."""
        return sum(self._col_w) + self.verticalScrollBar().sizeHint().width() + 2 * self.frameWidth() + 4

    def sync(self):
        """Đưa giá trị đang dùng của từng linh kiện lên bảng."""
        for row, (p, (pos, level, gap, _)) in enumerate(zip(self.parts, self.rows)):
            for w in (pos, level, gap):
                w.blockSignals(True)
            pos.setCurrentIndex(pos.findData(p.bn.pos))
            level.setValue(max(1, p.bn.level))
            gap.setValue(p.bn.gap)
            level.setEnabled(p.bn.pos in ("TREN", "DUOI"))
            gap.setEnabled(p.bn.pos != "BASE")
            for w in (pos, level, gap):
                w.blockSignals(False)
            it = self.item(row, 0)
            it.setForeground(QtGui.QColor(role_color(p)))
            it.setToolTip(tr("{name}: z {a} → {b} mm, dày {t} mm", name=p.block,
                             a=f"{p.z0:g}", b=f"{p.z1:g}", t=f"{p.T:g}"))

    def _move(self, row: int):
        pos, level, gap, _ = self.rows[row]
        for q in self.groups[row]:
            set_position(self.asm, q, pos.currentData(), int(level.value()), gap.value())
        self.sync()
        self.moved.emit()

    def _pick(self, row: int):
        for q in self.groups[row]:
            q.material = self.rows[row][3].currentData()
        self.item(row, 7).setText(self._mass_text(row))
        self.changed.emit()

    def _paint(self, row: int):
        for q in self.groups[row]:
            q.color = self.colors[row].currentData()
        self.painted.emit()

    def _selected(self):
        rows = self.selectionModel().selectedRows()
        self.picked.emit(self.parts[rows[0].row()] if rows else None)


def ask_export_pdf(parent, asm: Assembly, name: str, explode: float, open_after: bool = False):
    """Hỏi nơi lưu rồi xuất bản vẽ lắp ráp PDF."""
    settings = QtCore.QSettings("jig2d3d", "jig2d3d")
    start = os.path.join(str(settings.value("pdf_dir", "")), name + ".pdf")
    path, _ = QtWidgets.QFileDialog.getSaveFileName(parent, tr("Xuất bản vẽ lắp ráp PDF"), start, "PDF (*.pdf)")
    if not path:
        return
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    error = ""
    try:
        export_assembly_pdf(asm, path, name, [part_color(p) for p in asm.parts], explode)
    except Exception as e:
        traceback.print_exc()
        error = str(e)
    finally:
        QtWidgets.QApplication.restoreOverrideCursor()
    if error:
        QtWidgets.QMessageBox.warning(parent, "PDF", tr("Lỗi xuất PDF:\n{e}", e=error))
        show_name_check_for(parent, tr("Lỗi xuất PDF:\n{e}", e=error))
    else:
        settings.setValue("pdf_dir", os.path.dirname(path))
        settings.setValue("pdf_explode", round(explode * 100))
        opened = open_after and QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))
        if not opened:               # bật "Mở PDF sau khi xuất" mà mở không được -> vẫn báo đã lưu ở đâu
            QtWidgets.QMessageBox.information(parent, "PDF", tr("Đã lưu: {fn}", fn=path))


def size_text(asm: Assembly) -> str:
    x, y, z = (f"{round(v, 2):g}" for v in asm.only_shown().size)
    return tr("Kích thước tổng thể: {x} × {y} × {z} mm (dài × rộng × cao)", x=x, y=y, z=z)


class AssemblyView(QtWidgets.QWidget):
    """Hình 3D lớn của cả bộ + thanh công cụ (mức tách, nét cạnh, nhìn xuyên, xuất PDF)."""

    def __init__(self, asm: Assembly, name: str):
        super().__init__()
        self.asm, self.name = asm, name
        self.selected = None
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.plotter, self.nav = make_plotter(self, self._center)
        v.addWidget(make_view_bar(self.plotter))
        v.addWidget(self.plotter.interactor, 1)
        self.actors, self.edges, self._hit_actors = [], [], []
        self._active_hit: tuple[str, str] | None = None
        for p in asm.parts:
            mesh, edges = poly_and_edges(p.verts + np.array([p.x0, p.y0, 0.0]), p.tris)
            self.actors.append(self.plotter.add_mesh(mesh, color=part_color(p), smooth_shading=False,
                                                     specular=0.25, ambient=0.15))
            self.edges.append(self.plotter.add_mesh(edges, color=EDGE_COLOR, line_width=1.5))

        bar = QtWidgets.QVBoxLayout()            # 3 hàng để thanh trượt luôn đủ rộng ở cửa sổ 1280px
        bar.setSpacing(4)
        row1, row2, row3 = QtWidgets.QHBoxLayout(), QtWidgets.QHBoxLayout(), QtWidgets.QHBoxLayout()
        self.level = QtWidgets.QLabel()
        row1.addWidget(self.level)
        self.sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl.setRange(0, 100)
        self.sl.setMinimumWidth(160)
        row1.addWidget(self.sl, 1)
        self.cb_edges = QtWidgets.QCheckBox(tr("Nét cạnh"))
        self.cb_edges.setChecked(True)
        self.cb_wire = QtWidgets.QCheckBox(tr("Khung dây (nhìn xuyên)"))
        for cb in (self.cb_edges, self.cb_wire):
            cb.toggled.connect(lambda _: self.restyle())
            row2.addWidget(cb)
        row2.addStretch(1)
        pdf = QtWidgets.QPushButton(tr("Xuất bản vẽ lắp ráp PDF"))
        pdf.setToolTip(tr("PDF xuất đúng mức tách đang chọn"))
        self.cb_open_pdf = QtWidgets.QCheckBox(tr("Mở PDF sau khi xuất"))
        st = QtCore.QSettings("jig2d3d", "jig2d3d")
        self.cb_open_pdf.setChecked(str(st.value("pdf_open", "true")).lower() == "true")      # mặc định bật
        self.cb_open_pdf.toggled.connect(lambda on: QtCore.QSettings("jig2d3d", "jig2d3d").setValue("pdf_open", bool(on)))
        pdf.clicked.connect(lambda: ask_export_pdf(self, asm, name, self.sl.value() / 100,
                                                   self.cb_open_pdf.isChecked()))
        pdf.setEnabled(bool(asm.parts))
        row3.addWidget(self.cb_open_pdf)
        row3.addStretch(1)
        row3.addWidget(pdf)
        for r in (row1, row2, row3):
            bar.addLayout(r)
        v.addLayout(bar)

        self.sl.valueChanged.connect(lambda _: self.place(refit=True))
        saved = QtCore.QSettings("jig2d3d", "jig2d3d").value("pdf_explode", round(DEFAULT_EXPLODE * 100))
        self.sl.setValue(int(saved))
        self.place()
        set_view(self.plotter, zoom=1.2)

    def _center(self):
        if not self.asm.parts:
            return 0.0, 0.0, 0.0
        zs = [p.z0 for p in self.asm.parts] + [p.z1 for p in self.asm.parts]
        b = np.array([p.plate.bounds for p in self.asm.parts])
        return ((b[:, 0].min() + b[:, 2].max()) / 2, (b[:, 1].min() + b[:, 3].max()) / 2, (min(zs) + max(zs)) / 2)

    def place(self, refit: bool = False):
        """Đặt các linh kiện theo chiều cao lắp + mức tách đang chọn."""
        self.level.setText(tr("Mức tách các chi tiết: {p}%", p=self.sl.value()))
        offs = explode_offsets(self.asm, self.sl.value() / 100) if self.asm.parts else []
        for p, a, e, dz in zip(self.asm.parts, self.actors, self.edges, offs):
            a.SetPosition(0, 0, p.z0 + dz)
            e.SetPosition(0, 0, p.z0 + dz)
        if refit:
            self.plotter.reset_camera()      # giữ góc nhìn, thu/phóng cho vừa các tấm đã tách xa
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
        if self.sl.value() != 0 or not self.asm.interferences:
            return
        for idx, (ba, bb, _, iv, it) in enumerate(self.asm.interferences):
            if len(it) == 0:
                continue
            hot = self._active_hit is None or self._active_hit == (ba, bb)
            faces = np.hstack([np.full((len(it), 1), 3), it]).ravel()
            m = pv.PolyData(iv, faces)
            name = f"_hit_{idx}"
            self.plotter.add_mesh(m, color="#ff1e1e" if hot else "#ff8888", opacity=0.95 if hot else 0.4,
                                  smooth_shading=False, name=name, pickable=False, render=False, reset_camera=False)
            self._hit_actors.append(name)

    def select(self, part):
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
        self.plotter.render()

    def close_plotter(self):
        try:
            self.plotter.close()
        except Exception:
            pass


class AssemblyEditor(QtWidgets.QWidget):
    """Cột bên phải: kích thước, khối lượng, bảng đổi vị trí, danh sách lỗi."""

    def __init__(self, asm: Assembly, view: AssemblyView):
        super().__init__()
        self.asm, self.view = asm, view
        v = QtWidgets.QVBoxLayout(self)
        hint = QtWidgets.QLabel(tr("Đổi vị trí lắp ngay tại bảng này, không cần sửa bản vẽ. "
                                   "Phần mềm tự nhớ cho file DXF này."))
        hint.setWordWrap(True)
        theme.set_prop(hint, role="muted")
        v.addWidget(hint)
        self.size_lb = QtWidgets.QLabel()
        self.size_lb.setWordWrap(True)
        theme.set_prop(self.size_lb, role="heading")
        v.addWidget(self.size_lb)
        self.mass_lb = QtWidgets.QLabel()
        theme.set_prop(self.mass_lb, role="metric")
        v.addWidget(self.mass_lb)
        self.table = PartTable(asm)
        self.table.changed.connect(self._material_changed)
        self.table.painted.connect(self._material_changed)        # cùng được lưu theo file DXF
        self.table.painted.connect(view.restyle)
        self.table.moved.connect(self._moved)
        self.table.picked.connect(view.select)
        self.table.shown_changed.connect(self._shown_changed)
        v.addWidget(self.table, 3)
        reset = QtWidgets.QPushButton(tr("Trả vị trí về như tên block"))
        reset.clicked.connect(self._reset)
        v.addWidget(reset)
        self.issues = QtWidgets.QListWidget()
        self.issues.setWordWrap(True)
        self.issues.itemClicked.connect(self._issue_clicked)
        v.addWidget(self.issues, 1)
        self.save_error = ""
        self.refresh()

    def _shown_changed(self):
        self.view.restyle()
        self.refresh()

    def _issue_clicked(self, item):
        pair = item.data(QtCore.Qt.UserRole)
        if pair:
            self.view.focus_interference(pair)

    def _material_changed(self):
        try:
            save_positions(self.asm)
            self.save_error = ""
        except OSError as e:
            traceback.print_exc()
            self.save_error = str(e)
        self.refresh()

    def refresh(self):
        self.size_lb.setText(size_text(self.asm))
        self.mass_lb.setText(tr("Khối lượng cả bộ: {m}", m=fmt_mass(self.asm.only_shown().mass_g)))
        self.issues.clear()
        if self.save_error:
            self.issues.addItem(tr("Không lưu được vị trí lắp: {e}", e=self.save_error))
        hit_pairs = {(ba, bb): (ba, bb) for ba, bb, *_ in self.asm.interferences}
        for i in self.asm.issues:
            it = QtWidgets.QListWidgetItem(f"{i.icon} {tr(i.message)}")
            it.setForeground(QtGui.QColor(theme.LEVEL_COLORS.get(i.level, theme.WARNING)))
            for (ba, bb) in hit_pairs:
                if f"'{ba}' và '{bb}' chạm nhau" in i.message:
                    it.setData(QtCore.Qt.UserRole, (ba, bb))
                    it.setToolTip(tr("Bấm để xem vùng chạm nhau màu đỏ trên 3D"))
                    break
            self.issues.addItem(it)
        self.issues.setVisible(self.issues.count() > 0)

    def _moved(self):
        try:
            save_positions(self.asm)
            self.save_error = ""
        except OSError as e:
            traceback.print_exc()
            self.save_error = str(e)
        self.view.place(refit=True)
        self.refresh()

    def _reset(self):
        reset_positions(self.asm)
        self.table.sync()
        self._moved()
