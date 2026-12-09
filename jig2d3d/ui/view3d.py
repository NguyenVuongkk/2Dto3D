"""Khung hiển thị 3D (pyvista / VTK)."""
from __future__ import annotations

import numpy as np
import pyvista as pv
from ezdxf.colors import aci2rgb
from PySide6 import QtCore, QtGui, QtWidgets
from pyvistaqt import QtInteractor

from ..i18n import Bind, tr

MATERIALS = {
    "Nhôm": "#c3c8cf",
    "Nhôm anode cafe": "#6b4a32",
    "Nhôm anode đen": "#3a3d42",
    "Durostone (xanh)": "#2f4a66",
    "Durostone (đen)": "#2b2b2b",
    "FR4": "#c9b45a",
    "Bakelite": "#b5652b",
    "Thép": "#8f969e",
}


def aci_rgb(aci: int):
    if aci in (7, 0, 256):
        return (235, 235, 235)
    r = aci2rgb(aci)
    return (r.r, r.g, r.b)


class View3D(QtWidgets.QWidget):
    info = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QtWidgets.QToolBar()
        bar.setIconSize(QtCore.QSize(16, 16))
        lay.addWidget(bar)
        self.plotter = QtInteractor(self)
        lay.addWidget(self.plotter.interactor)
        self.plotter.set_background("#1b2027", top="#39424f")
        self.plotter.enable_anti_aliasing("ssaa")
        self.plotter.add_axes(line_width=2, labels_off=False)

        self.tx = Bind()
        for text, fn in [("ISO", self.view_iso), ("Trên", self.view_top), ("Dưới", self.view_bottom),
                         ("Trước", self.view_front), ("Phải", self.view_right)]:
            self.tx.add(bar.addAction(text, fn).setText, text)
        bar.addSeparator()
        self.act_section = bar.addAction("Mặt cắt")
        self.tx.add(self.act_section.setText, "Mặt cắt")
        self.act_section.setCheckable(True)
        self.act_section.toggled.connect(lambda _: self.redraw(keep_camera=True))
        self.act_edges = bar.addAction("Cạnh")
        self.tx.add(self.act_edges.setText, "Cạnh")
        self.act_edges.setCheckable(True)
        self.act_edges.setChecked(True)
        self.act_edges.toggled.connect(lambda _: self.redraw(keep_camera=True))
        self.act_laser = bar.addAction("Laser")
        self.tx.add(self.act_laser.setText, "Laser")
        self.act_laser.setCheckable(True)
        self.act_laser.setChecked(True)
        self.act_laser.toggled.connect(lambda _: self.redraw(keep_camera=True))
        self.act_measure = bar.addAction("Đo")
        self.tx.add(self.act_measure.setText, "Đo")
        self.act_measure.setCheckable(True)
        self.act_measure.toggled.connect(self._toggle_measure)
        bar.addSeparator()
        lb = QtWidgets.QLabel()
        self.tx.add(lb.setText, " Màu: ")
        bar.addWidget(lb)
        self.cb_color = QtWidgets.QComboBox()
        for i, name in enumerate(["Theo độ sâu", "Vật liệu"]):
            self.cb_color.addItem("")
            self.tx.add(lambda t, i=i: self.cb_color.setItemText(i, t), name)
        self.cb_color.currentIndexChanged.connect(lambda _: self.redraw(keep_camera=True))
        bar.addWidget(self.cb_color)
        lb = QtWidgets.QLabel()
        self.tx.add(lb.setText, "  Vật liệu: ")
        bar.addWidget(lb)
        self.cb_mat = QtWidgets.QComboBox()
        for i, name in enumerate(MATERIALS):
            self.cb_mat.addItem("", name)        # dữ liệu = tên gốc (tiếng Việt) để lưu cài đặt
            self.tx.add(lambda t, i=i: self.cb_mat.setItemText(i, t), name)
        self.cb_mat.currentIndexChanged.connect(lambda _: self.redraw(keep_camera=True))
        bar.addWidget(self.cb_mat)
        bar.addSeparator()
        self.act_shot = bar.addAction("Chụp ảnh", self.screenshot)
        self.tx.add(self.act_shot.setText, "Chụp ảnh")

        self.model = None
        self.mesh: pv.PolyData | None = None
        self.labels: list[str] = []
        self.laser: list[np.ndarray] = []
        self.layer_colors: dict[str, tuple] = {}
        self.hidden_layers: set[str] = set()
        self.plotter.track_click_position(self._on_click, side="left", double=False)

    def retranslate(self):
        self.tx.apply()

    # ------------------------------------------------------------------ dữ liệu
    def set_solid(self, model, verts, tris, labels, laser, layer_colors):
        self.model = model
        faces = np.hstack([np.full((len(tris), 1), 3), tris]).ravel()
        self.mesh = pv.PolyData(verts, faces)
        self.labels = labels
        self.laser = laser
        self.layer_colors = layer_colors
        self.redraw(keep_camera=False)

    def clear(self):
        self.plotter.clear()
        self.mesh = None
        self.model = None

    def _face_colors(self):
        mat = np.array(QtGui.QColor(MATERIALS[self.cb_mat.currentData()]).getRgb()[:3], float)
        by_depth = self.cb_color.currentIndex() == 0
        cols = np.empty((len(self.labels), 3))
        cache = {}
        for i, lab in enumerate(self.labels):
            c = cache.get(lab)
            if c is None:
                if lab in ("@TOP", "@BOTTOM") or not by_depth:
                    c = mat
                elif lab in ("@WALL", "@CHAMFER", "@STEP"):
                    c = mat * 0.85 if not by_depth else mat * 0.75 + 20
                else:
                    c = np.array(self.layer_colors.get(lab, (200, 200, 200)), float) * 0.7 + mat * 0.3
                cache[lab] = c
            cols[i] = c
        return np.clip(cols, 0, 255).astype(np.uint8)

    def redraw(self, keep_camera=True):
        if self.mesh is None:
            return
        cam = self.plotter.camera_position if keep_camera else None
        p = self.plotter
        p.clear_plane_widgets()
        p.clear()
        p.add_axes(line_width=2)
        self.mesh.cell_data["rgb"] = self._face_colors()
        kw = dict(scalars="rgb", rgb=True, smooth_shading=False, specular=0.25, ambient=0.15,
                  show_scalar_bar=False)
        if self.act_section.isChecked():
            p.add_mesh_clip_plane(self.mesh, normal="-x", crinkle=False, **kw)
        else:
            p.add_mesh(self.mesh, **kw)
        if self.act_edges.isChecked():
            edges = self.mesh.extract_feature_edges(feature_angle=30, boundary_edges=False,
                                                    non_manifold_edges=False, manifold_edges=False)
            p.add_mesh(edges, color="#111111", line_width=1)
        if self.act_laser.isChecked() and self.laser:
            pts, lines, k = [], [], 0
            for arr in self.laser:
                pts.append(arr)
                lines.append(np.hstack([[len(arr)], np.arange(k, k + len(arr))]))
                k += len(arr)
            pd = pv.PolyData(np.vstack(pts))
            pd.lines = np.hstack(lines)
            p.add_mesh(pd, color="#ff8a3d", line_width=1.5)
        if cam is not None:
            p.camera_position = cam
        else:
            self.view_iso()

    # -------------------------------------------------------------- góc nhìn
    def view_iso(self):
        self.plotter.view_vector((0.45, -1.0, 1.1), viewup=(0, 0, 1))
        self.plotter.reset_camera()
        self.plotter.camera.zoom(1.35)

    def _fit(self):
        self.plotter.reset_camera()
        self.plotter.camera.zoom(1.3)

    def view_top(self):
        self.plotter.view_xy()
        self._fit()

    def view_bottom(self):
        self.plotter.view_vector((0, 0, -1), viewup=(0, 1, 0))
        self._fit()

    def view_front(self):
        self.plotter.view_xz()
        self._fit()

    def view_right(self):
        self.plotter.view_yz()
        self._fit()

    def _toggle_measure(self, on):
        if on:
            self.plotter.add_measurement_widget(
                callback=lambda a, b, d: self.info.emit(tr("Khoảng cách: {d} mm", d=f"{d:.3f}")))
            self.info.emit(tr("Đo: click 2 điểm trên mô hình"))
        else:
            self.plotter.clear_measure_widgets()

    def screenshot(self):
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, tr("Lưu ảnh"), "jig_3d.png", "PNG (*.png)")
        if fn:
            self.plotter.screenshot(fn, scale=2)
            self.info.emit(tr("Đã lưu ảnh: {fn}", fn=fn))

    def _on_click(self, pos):
        if self.model is None or self.mesh is None or self.act_measure.isChecked():
            return
        m = self.model
        x0, y0, _, _ = m.plate.bounds
        x, y = pos[0] + x0, pos[1] + y0
        dF, dB = m.depth_at(x, y, "F"), m.depth_at(x, y, "B")
        if dF == float("inf"):
            self.info.emit(tr("X={x} Y={y}: vùng thủng / ngoài phôi", x=f"{pos[0]:.2f}", y=f"{pos[1]:.2f}"))
            return
        left = m.thickness - dF - dB
        self.info.emit(tr("X={x} Y={y}: mặt trước sâu {a}, mặt sau sâu {b} → còn lại {c} mm",
                          x=f"{pos[0]:.2f}", y=f"{pos[1]:.2f}", a=f"{dF:g}", b=f"{dB:g}", c=f"{left:.2f}"))
