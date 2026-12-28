"""Chọn hướng linh kiện 3D trước khi xuất block 2D: bấm mặt hướng Z (quay lên), bấm mặt hướng X, Y tự tính.

Linh kiện tròn (ốc, chốt) không có 2 mặt bên vuông góc: bấm 1 mặt đầu rồi chọn mặt đó hướng lên / xuống."""
from __future__ import annotations

import json
import os
import traceback

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core.step_part import (_sharp_edges, _silhouette, block_curves, curve_segments, orient_shape, orientation_code,
                              orientation_matrix, read_step_planar)
from ..i18n import tr
from . import theme
from .asm_panel import make_plotter, poly_and_edges
from .viewbar import make_view_bar

X_COLOR, Y_COLOR, Z_COLOR = "#e0603a", "#1d9e75", "#378add"
PICK_COLOR = "#e8b64c"
FACE_COLOR = (195, 200, 207)
EDGE_MODES = (("all", "Toàn bộ các nét (cả nét khuất)"), ("front", "Chỉ nét mặt trước (nhìn từ Z)"),
              ("back", "Chỉ nét mặt sau (vẫn theo hướng nhìn từ trên)"))


class Preview2D(QtWidgets.QWidget):
    """Hình chiếu từ trên xuống theo hướng đã chọn."""

    def __init__(self):
        super().__init__()
        self.edges: list = []
        self.size_text = ""
        self.mode = None
        self.setMinimumSize(320, 320)

    def set_part(self, verts, tris, shape=None):
        """verts, shape đã xoay theo hướng chọn; None = chưa chọn đủ."""
        if verts is None:
            self.edges, self.size_text = [], ""
        else:
            low = verts.min(axis=0)
            v = verts - low
            outline = _silhouette(v, tris)                  # viền phôi + lỗ thủng luôn có trong DXF
            rings = [r for g in getattr(outline, "geoms", [outline]) for r in (g.exterior, *g.interiors)]
            if self.mode is None:       # xuất bản vẽ gia công: chỉ cần hình dáng để kiểm hướng
                curves = [("L", p, q) for p, q in _sharp_edges(v, tris)]
            else:                       # block 2D: các nét sẽ ghi vào DXF (chiếu nhanh, dời về cùng gốc với v)
                curves = block_curves(shape, verts, tris, self.mode, fast=True)
            shift = (0.0, 0.0) if self.mode is None else low[:2]
            self.edges = [(np.subtract(p, shift), np.subtract(q, shift)) for p, q in curve_segments(curves)] + [
                (p, q) for r in rings for p, q in zip(r.coords, r.coords[1:])]
            x, y, z = (f"{round(float(t), 2):g}" for t in v.max(axis=0))
            self.size_text = tr("{x} × {y} mm, cao {z} mm", x=x, y=y, z=z)
        self.update()

    def paintEvent(self, _):
        pt = QtGui.QPainter(self)
        pt.setRenderHint(QtGui.QPainter.Antialiasing)
        pt.fillRect(self.rect(), QtGui.QColor(theme.VIEW3D_BG))
        white = QtGui.QColor(theme.TEXT)
        pt.setPen(white)
        if not self.edges:
            pt.drawText(self.rect(), QtCore.Qt.AlignCenter, tr("Chọn đủ Z và X để xem"))
            return
        pts = np.array(self.edges)                      # (n, 2 đầu, xy)
        lo, hi = pts.reshape(-1, 2).min(axis=0), pts.reshape(-1, 2).max(axis=0)
        span = np.maximum(hi - lo, 1e-6)
        m = 50
        k = min((self.width() - 2 * m) / span[0], (self.height() - 2 * m) / span[1])
        ox = (self.width() - span[0] * k) / 2
        oy = (self.height() + span[1] * k) / 2
        pt.setPen(QtGui.QPen(white, 1))
        pt.drawLines([QtCore.QLineF(ox + (a[0] - lo[0]) * k, oy - (a[1] - lo[1]) * k,
                                    ox + (b[0] - lo[0]) * k, oy - (b[1] - lo[1]) * k) for a, b in pts])
        base = QtCore.QPointF(18, self.height() - 18)
        for end, color, name in ((QtCore.QPointF(58, self.height() - 18), X_COLOR, "X"),
                                 (QtCore.QPointF(18, self.height() - 58), Y_COLOR, "Y")):
            pt.setPen(QtGui.QPen(QtGui.QColor(color), 3))
            pt.drawLine(base, end)
            pt.drawText(end + QtCore.QPointF(4, 4), name)
        pt.setPen(white)
        pt.drawText(QtCore.QRectF(0, 6, self.width(), 20), QtCore.Qt.AlignCenter, self.size_text)


class OrientDialog(QtWidgets.QDialog):
    """Chọn hướng cho 1 file 3D. Sau khi OK, self.code là mã hướng."""
    TITLE = "Chọn hướng linh kiện ({i}/{n}) – {name}"
    OK_TEXT = "Dùng hướng này (Enter)"
    PREVIEW_TEXT = "Hình 2D sẽ xuất ra DXF"
    BUTTONS = (("Đảo chiều Z", "flip_z"), ("Đảo chiều X", "flip_x"), ("Xoay 90°", "rotate_90"),
               ("Chọn lại", "clear"), ("Giữ hướng gốc của file", "keep_file_axes"))

    def __init__(self, parent, path: str, index: int = 1, total: int = 1, saved: str | None = None,
                 edge_mode: str | None = None):
        """edge_mode != None: cho chọn lấy nét mặt nào (chỉ dùng khi xuất block 2D)."""
        super().__init__(parent)
        self.setWindowTitle(tr(self.TITLE, i=index, n=total,
                               name=os.path.basename(path)))
        self.setWindowFlag(QtCore.Qt.WindowMaximizeButtonHint)
        self.resize(1200, 750)
        self.shape, self.verts, self.tris, self.planar = read_step_planar(path)
        n = np.cross(self.verts[self.tris[:, 1]] - self.verts[self.tris[:, 0]],
                     self.verts[self.tris[:, 2]] - self.verts[self.tris[:, 0]])
        self.normals = n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
        self.x = self.y = None              # hướng đã chọn (vector đơn vị trong toạ độ file)
        self.z = None                       # hướng Z đã bấm, đang chờ hướng X
        self.x_cells = self.z_cells = None  # các tam giác của mặt đã chọn làm X / Z
        self.picked = None                  # (pháp tuyến, tam giác) của mặt phẳng bấm gần nhất
        self.code = ""
        self.center = (self.verts.min(axis=0) + self.verts.max(axis=0)) / 2
        self.reach = float(np.linalg.norm(np.ptp(self.verts, axis=0))) * 0.6

        v = QtWidgets.QVBoxLayout(self)
        self.step_lb = QtWidgets.QLabel()
        theme.set_prop(self.step_lb, role="title")
        v.addWidget(self.step_lb)
        self.err_lb = QtWidgets.QLabel()
        theme.set_prop(self.err_lb, tone="error", weight="bold")
        v.addWidget(self.err_lb)

        views = QtWidgets.QHBoxLayout()
        left = QtWidgets.QVBoxLayout()
        self.plotter, self.nav = make_plotter(self, lambda: tuple(self.center))
        left.addWidget(make_view_bar(self.plotter, zoom=0.75))
        left.addWidget(self.plotter.interactor, 1)
        left.addWidget(QtWidgets.QLabel(tr("Linh kiện 3D: bấm để chọn mặt, kéo để xoay")))
        vertical = QtWidgets.QHBoxLayout()
        vertical.addWidget(QtWidgets.QLabel(tr("Ốc, chốt, trụ tròn: bấm mặt đầu rồi chọn")))
        self.up_btn = QtWidgets.QPushButton(tr("⬆ Mặt đó hướng LÊN"))
        self.down_btn = QtWidgets.QPushButton(tr("⬇ Mặt đó hướng XUỐNG"))
        for b, up in ((self.up_btn, True), (self.down_btn, False)):
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, up=up: self.set_vertical(up))
            vertical.addWidget(b)
        vertical.addStretch(1)
        left.addLayout(vertical)
        views.addLayout(left, 3)
        right = QtWidgets.QVBoxLayout()
        self.preview = self._make_preview()
        right.addWidget(self.preview, 1)
        self.cb_edges = None
        if edge_mode is not None:
            self.cb_edges = QtWidgets.QComboBox()
            for key, text in EDGE_MODES:
                self.cb_edges.addItem(tr(text), key)
            self.cb_edges.setCurrentIndex(max(self.cb_edges.findData(edge_mode), 0))
            self.preview.mode = self.cb_edges.currentData()
            self.cb_edges.currentIndexChanged.connect(self._edges_changed)
            pick = QtWidgets.QHBoxLayout()
            pick.addWidget(QtWidgets.QLabel(tr("Lấy nét:")))
            pick.addWidget(self.cb_edges, 1)
            right.addLayout(pick)
        self._add_options(right)
        right.addWidget(QtWidgets.QLabel(tr(self.PREVIEW_TEXT)))
        views.addLayout(right, 2)
        v.addLayout(views, 1)

        self.mesh, edges = poly_and_edges(self.verts, self.tris)
        self.mesh.cell_data["rgb"] = np.tile(np.array(FACE_COLOR, np.uint8), (len(self.tris), 1))
        self.actor = self.plotter.add_mesh(self.mesh, scalars="rgb", rgb=True, smooth_shading=False,
                                           ambient=0.2, show_scalar_bar=False)
        self.plotter.add_mesh(edges, color="#111111", line_width=1.5, pickable=False)
        self.plotter.view_vector((0.5, -1.0, 0.8), viewup=(0, 0, 1))
        self.plotter.reset_camera()
        self.plotter.camera.zoom(0.75)                  # chừa chỗ cho mũi tên trục
        self._arrows: list = []
        self._press = self._last = None
        self._dragged = False
        self.plotter.interactor.installEventFilter(self)

        row = QtWidgets.QHBoxLayout()
        for text, slot in self.BUTTONS:
            b = QtWidgets.QPushButton(tr(text))
            b.setAutoDefault(False)
            b.clicked.connect(getattr(self, slot))
            row.addWidget(b)
        row.addStretch(1)
        self.ok = QtWidgets.QPushButton(tr(self.OK_TEXT))
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        cancel = QtWidgets.QPushButton(tr("Huỷ"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        row.addWidget(self.ok)
        row.addWidget(cancel)
        v.addLayout(row)

        if saved:
            try:
                R = orientation_matrix(saved)
                self.x, self.y = R[0], R[1]
            except ValueError:
                traceback.print_exc()
        self.refresh()

    # --- phần hộp thoại con thay được (xem views_dialog)
    def _make_preview(self) -> QtWidgets.QWidget:
        return Preview2D()

    def _add_options(self, column: QtWidgets.QVBoxLayout):
        """Thêm lựa chọn dưới khung xem trước."""

    def _axes(self) -> list[tuple]:
        """Các mũi tên hướng đã chọn: (vector, màu)."""
        if self.done_choosing:
            return [(self.x, X_COLOR), (self.y, Y_COLOR), (np.cross(self.x, self.y), Z_COLOR)]
        return [(self.z, Z_COLOR)]

    def _step_text(self) -> str:
        return ("Xong. Hướng Y đã tự tính. Nhấn Enter để dùng hướng này." if self.done_choosing else
                "Bước 1/2: bấm vào mặt quay LÊN, tức mặt nhìn thấy ở hình chiếu bằng (hướng Z)." if self.z is None else
                "Bước 2/2: bấm vào mặt quay sang PHẢI (hướng X).")

    def _show_preview(self):
        """Vẽ lại khung xem trước theo hướng đang chọn."""
        if not self.done_choosing:
            self.preview.set_part(None, None)
            return
        code = orientation_code(self.x, self.y)
        shape = None if self.preview.mode is None else orient_shape(self.shape, code)
        self.preview.set_part(self.verts @ orientation_matrix(code).T, self.tris, shape)

    def _edges_changed(self, _=None):
        self.preview.mode = self.cb_edges.currentData()
        self.refresh()

    # --- chọn hướng: Z trước, X sau, Y = Z × X
    def _set(self, z, x):
        self.x, self.y, self.z = x, np.cross(z, x), None
        self.x_cells = self.z_cells = None

    def pick_cell(self, cell: int):
        """Người dùng bấm vào tam giác thứ cell."""
        self.err_lb.clear()
        if not self.planar[cell]:
            self.err_lb.setText(tr("Bấm vào mặt phẳng. Mặt cong không xác định được hướng."))
            return
        n = self.normals[cell]
        offset = (self.verts[self.tris[:, 0]] - self.verts[self.tris[cell, 0]]) @ n
        face = self.planar & (self.normals @ n > 0.9999) & (np.abs(offset) < 0.02)
        self.picked = (n, face)
        if not self.done_choosing:
            if self.z is None:
                self.z, self.z_cells = n, face
            elif abs(float(self.z @ n)) > 0.1:            # lệch quá ~6° so với vuông góc
                self.err_lb.setText(tr("Mặt X phải vuông góc với mặt Z. Chọn mặt khác."))
            else:
                x, z_cells = n - self.z * float(self.z @ n), self.z_cells
                self._set(self.z, x / np.linalg.norm(x))
                self.x_cells, self.z_cells = face, z_cells
        self.refresh()

    def set_vertical(self, up: bool):
        """Mặt vừa bấm quay lên (+Z) hoặc xuống (−Z); X lấy theo trục X của file (không được thì trục Y)."""
        if self.picked is None:
            return
        n, face = self.picked
        z = n if up else -n
        for axis in np.eye(3)[:2]:
            x = axis - z * float(axis @ z)
            if np.linalg.norm(x) > 0.5:
                break
        self._set(z, x / np.linalg.norm(x))
        self.z_cells = face
        self.err_lb.clear()
        self.refresh()

    def rotate_90(self):
        """Xoay hình chiếu 90° ngược kim đồng hồ quanh trục đứng Z."""
        if self.done_choosing:
            self.x, self.y = -self.y, self.x
            self.x_cells = None
            self.refresh()

    def flip_x(self):
        """Quay ngược X, giữ Z (Y đổi theo)."""
        if self.done_choosing:
            self._set(np.cross(self.x, self.y), -self.x)
            self.refresh()

    def flip_z(self):
        """Quay ngược Z, giữ X: hình chiếu bằng nhìn mặt đối diện."""
        if self.done_choosing:
            self._set(-np.cross(self.x, self.y), self.x)
        elif self.z is not None:
            self.z, self.z_cells = -self.z, None
        self.refresh()

    def clear(self):
        self.x = self.y = self.z = self.x_cells = self.z_cells = self.picked = None
        self.err_lb.clear()
        self.refresh()

    def keep_file_axes(self):
        self.x, self.y = np.array([1.0, 0, 0]), np.array([0, 1.0, 0])
        self.z = self.x_cells = self.z_cells = self.picked = None
        self.err_lb.clear()
        self.refresh()

    @property
    def done_choosing(self) -> bool:
        return self.x is not None and self.y is not None

    def refresh(self):
        import pyvista as pv
        rgb = np.tile(np.array(FACE_COLOR, np.uint8), (len(self.tris), 1))
        picked = None if self.picked is None else self.picked[1]
        for cells, color in ((picked, PICK_COLOR), (self.x_cells, X_COLOR), (self.z_cells, Z_COLOR)):
            if cells is not None:
                rgb[cells] = QtGui.QColor(color).getRgb()[:3]
        self.mesh.cell_data["rgb"] = rgb
        for a in self._arrows:
            self.plotter.remove_actor(a)
        self._arrows = []
        for d, color in self._axes():
            if d is not None:
                arrow = pv.Arrow(start=self.center, direction=d, scale=self.reach,
                                 shaft_radius=0.015, tip_radius=0.04, tip_length=0.12)
                self._arrows.append(self.plotter.add_mesh(arrow, color=color, pickable=False,
                                                          reset_camera=False))
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self._show_preview()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.step_lb.setText(tr(self._step_text()))
        self.ok.setEnabled(self.done_choosing)
        self.up_btn.setEnabled(self.picked is not None)
        self.down_btn.setEnabled(self.picked is not None)
        self.plotter.render()

    # --- chuột / phím trên khung 3D
    def _cell_at(self, pos) -> int:
        from vtkmodules.vtkRenderingCore import vtkCellPicker
        w = self.plotter.interactor
        dpr = w.devicePixelRatioF()
        picker = vtkCellPicker()
        picker.SetTolerance(0.0005)
        picker.PickFromListOn()
        picker.AddPickList(self.actor)
        picker.Pick(pos.x() * dpr, (w.height() - pos.y()) * dpr, 0, self.plotter.renderer)
        return picker.GetCellId()

    def eventFilter(self, obj, ev):
        t, E, Q = ev.type(), QtCore.QEvent.Type, QtCore.Qt
        if t == E.KeyPress and ev.key() in (Q.Key_Return, Q.Key_Enter):
            self.accept()
            return True
        if t in (E.MouseButtonPress, E.MouseButtonDblClick) and ev.button() == Q.LeftButton:
            self._press = self._last = ev.position()
            self._dragged = False
            return True
        if t == E.MouseMove and self._press is not None and (ev.buttons() & Q.LeftButton):
            p = ev.position()
            if self._dragged or (p - self._press).manhattanLength() > 4:
                self._dragged = True
                self.nav.do_rotate(p.x() - self._last.x(), p.y() - self._last.y())
            self._last = p
            return True
        if t == E.MouseButtonRelease and ev.button() == Q.LeftButton:
            if self._press is not None and not self._dragged:
                cell = self._cell_at(ev.position())
                if cell >= 0:
                    self.pick_cell(cell)
            self._press = None
            return True
        return False

    def accept(self):
        if not self.done_choosing:
            return
        self.code = orientation_code(self.x, self.y)
        super().accept()

    def done(self, r):
        try:
            self.plotter.close()
        except Exception:
            pass
        super().done(r)


def ask_orientations(parent, files: list[str], edge_modes: list | None = None) -> list[str] | None:
    """Hỏi hướng từng file (đặt sẵn hướng đã chọn lần trước). Huỷ -> None.
    edge_modes là danh sách rỗng thì hỏi thêm lấy nét nào và điền lựa chọn từng file vào đó."""
    settings = QtCore.QSettings("jig2d3d", "jig2d3d")
    try:
        saved = json.loads(str(settings.value("step_orient", "{}")))
    except ValueError:
        saved = {}
    out = []
    for i, path in enumerate(files, start=1):
        key = os.path.normcase(os.path.abspath(path))
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            mode = None if edge_modes is None else str(settings.value("step_edges", "all"))
            dlg = OrientDialog(parent, path, i, len(files), saved.get(key), mode)
        except Exception as e:
            traceback.print_exc()
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(parent, os.path.basename(path), tr("Lỗi nhập file 3D:\n{e}", e=tr(str(e))))
            return None
        QtWidgets.QApplication.restoreOverrideCursor()
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return None
        saved[key] = dlg.code
        settings.setValue("step_orient", json.dumps(saved, ensure_ascii=False))
        out.append(dlg.code)
        if edge_modes is not None:
            edge_modes.append(dlg.cb_edges.currentData())
            settings.setValue("step_edges", edge_modes[-1])
    return out
