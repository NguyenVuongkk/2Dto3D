"""Khung hiển thị 3D (pyvista / VTK)."""
from __future__ import annotations

import numpy as np
import pyvista as pv
from PySide6 import QtCore, QtGui, QtWidgets
from pyvistaqt import QtInteractor
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleUser

from ..core.part_colors import part_rgb
from ..core.materials import COLOR_MAP, DENSITY_MAP, color_of, default_name, density_of, material_label
from ..core.solid import mass_g, mesh_volume
from ..i18n import Bind, tr
from . import theme
from .measure_tool import FaceMeasure, Target
from .contrast import aci_rgb  # noqa: F401  (nơi khác vẫn import từ view3d)
from .nav3d import SWNavigator, set_perspective, set_view
from .viewbar import make_view_bar

# danh sách vật liệu lấy từ core/materials.py (người dùng thêm/bớt trong Cài đặt → Vật liệu)
MATERIALS = COLOR_MAP      # tên -> màu #RRGGBB
DENSITY = DENSITY_MAP      # tên -> khối lượng riêng g/cm³ (cùng một dict với solid.PART_DENSITY)


def mass_str(volume_mm3: float, material: str) -> str:
    """Khối lượng chi tiết theo vật liệu, vd '126.4 g' hoặc '1.254 kg'."""
    return fmt_mass(mass_g(volume_mm3, density_of(material)))


def fmt_mass(g: float) -> str:
    if g <= 0:                     # vật liệu để trống -> không ghi khối lượng
        return ""
    return f"{g / 1000:.3f} kg" if g >= 1000 else f"{g:.1f} g"


def mass_text(volume_mm3: float, material: str) -> str:
    """Chuỗi hiển thị khối lượng chi tiết theo vật liệu."""
    rho = density_of(material)
    m = mass_str(volume_mm3, material)
    return tr("Khối lượng: {m}  (V = {v} cm³, ρ = {r} g/cm³)", m=m, v=f"{volume_mm3 / 1000:.2f}", r=f"{rho:.2f}")


def _setting(key, default):
    try:
        v = QtCore.QSettings("jig2d3d", "jig2d3d").value(key, default)
        return v if isinstance(v, bool) else str(v).lower() == "true"
    except Exception:
        return default


def _set_setting(key, value):
    try:
        QtCore.QSettings("jig2d3d", "jig2d3d").setValue(key, bool(value))
    except Exception:
        pass


def face_colors(labels, layer_colors, material: str, by_depth: bool, color: str = ""):
    """Màu từng mặt tam giác (RGB uint8) theo độ sâu layer hoặc theo vật liệu."""
    mat = np.array(part_rgb(color) or QtGui.QColor(color_of(material)).getRgb()[:3], float)
    by_depth = by_depth and not part_rgb(color)           # đã chọn màu riêng thì tô 1 màu cả linh kiện
    cols = np.empty((len(labels), 3))
    cache = {}
    for i, lab in enumerate(labels):
        c = cache.get(lab)
        if c is None:
            if lab == "@LASER":
                c = mat * 0.3                      # đáy nét khắc: tối hơn để đọc được chữ
            elif lab in ("@TOP", "@BOTTOM") or not by_depth:
                c = mat
            elif lab in ("@WALL", "@CHAMFER", "@STEP"):
                c = mat * 0.75 + 20
            else:
                c = np.array(layer_colors.get(lab, (200, 200, 200)), float) * 0.7 + mat * 0.3
            cache[lab] = c
        cols[i] = c
    return np.clip(cols, 0, 255).astype(np.uint8)


class View3D(QtWidgets.QWidget):
    info = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.tx = Bind()
        self.plotter = QtInteractor(self)
        self.plotter.setAcceptDrops(False)       # pyvistaqt tự nhận file thả vào rồi bỏ qua .dxf: để cửa sổ chính mở
        lay.addWidget(make_view_bar(self.plotter, self.tx, zoom=1.3))
        bar = QtWidgets.QToolBar()
        bar.setIconSize(QtCore.QSize(16, 16))
        lay.addWidget(bar)
        bar2 = QtWidgets.QToolBar()
        bar2.setIconSize(QtCore.QSize(16, 16))
        lay.addWidget(bar2)
        lay.addWidget(self.plotter.interactor)
        set_perspective(self.plotter.renderer.GetActiveCamera(), False)
        self.plotter.enable_anti_aliasing("ssaa")
        self.plotter.add_axes(line_width=2, labels_off=False)

        self.act_section = bar.addAction("Mặt cắt")
        self.tx.add(self.act_section.setText, "Mặt cắt")
        self.act_section.setCheckable(True)
        self.act_section.toggled.connect(self._toggle_section)
        self.cb_sec_axis = QtWidgets.QComboBox()
        for axis in ("X", "Y", "Z"):
            self.cb_sec_axis.addItem(axis, axis)
        self.cb_sec_axis.setFixedWidth(64)
        self.cb_sec_axis.setToolTip(tr("Trục mặt cắt"))
        self.cb_sec_axis.setEnabled(False)
        self.cb_sec_axis.currentIndexChanged.connect(lambda _: self.redraw(keep_camera=True))
        bar.addWidget(self.cb_sec_axis)
        self.act_xray = bar.addAction("Trong suốt")
        self.tx.add(self.act_xray.setText, "Trong suốt")
        self.act_xray.setCheckable(True)
        self.act_xray.toggled.connect(self._update_style)
        self.act_edges = bar.addAction("Cạnh")
        self.tx.add(self.act_edges.setText, "Cạnh")
        self.act_edges.setCheckable(True)
        self.act_edges.setChecked(True)
        self.act_edges.toggled.connect(self._update_style)
        self.act_laser = bar.addAction("Laser")
        self.tx.add(self.act_laser.setText, "Laser")
        self.act_laser.setCheckable(True)
        self.act_laser.setChecked(True)
        self.act_laser.toggled.connect(self._update_style)
        bar.addSeparator()
        self.act_measure = bar.addAction("Đo")
        self.tx.add(self.act_measure.setText, "Đo")
        self.act_measure.setCheckable(True)
        self.act_measure.toggled.connect(self._toggle_measure)
        self.faces = FaceMeasure(self.plotter, self._measure_targets)      # đo giữa 2 mặt
        bar.addAction(self.faces.action)
        self.faces.action.toggled.connect(lambda on: on and self.act_measure.setChecked(False))
        lay.insertWidget(lay.indexOf(self.plotter.interactor), self.faces.label)

        lb = QtWidgets.QLabel()
        self.tx.add(lb.setText, " Màu: ")
        bar2.addWidget(lb)
        self.cb_color = QtWidgets.QComboBox()
        for i, name in enumerate(["Theo độ sâu", "Vật liệu"]):
            self.cb_color.addItem("")
            self.tx.add(lambda t, i=i: self.cb_color.setItemText(i, t), name)
        self.cb_color.currentIndexChanged.connect(self._update_colors)
        bar2.addWidget(self.cb_color)
        lb = QtWidgets.QLabel()
        self.tx.add(lb.setText, "  Vật liệu: ")
        bar2.addWidget(lb)
        self.cb_mat = QtWidgets.QComboBox()
        self.refresh_materials()
        self.cb_mat.currentIndexChanged.connect(self._update_colors)
        self.cb_mat.currentIndexChanged.connect(lambda _: self._update_mass())
        bar2.addWidget(self.cb_mat)
        self.lbl_mass = QtWidgets.QLabel()      # cửa sổ chính đặt nhãn này ở thanh trạng thái
        theme.set_prop(self.lbl_mass, role="metric")
        bar2.addSeparator()
        self.act_shot = bar2.addAction("Chụp ảnh", self.screenshot)
        self.tx.add(self.act_shot.setText, "Chụp ảnh")
        bar2.addSeparator()
        self.act_wheel = bar2.addAction("Đảo chiều lăn")
        self.tx.add(self.act_wheel.setText, "Đảo chiều lăn")
        self.tx.add(self.act_wheel.setToolTip, "Mặc định như SolidWorks: lăn ra trước = thu nhỏ, lăn về sau = phóng to. "
                                                "Bấm để đảo lại.")
        self.act_wheel.setCheckable(True)
        self.act_wheel.setChecked(_setting("wheel_reverse", False))
        self.act_wheel.toggled.connect(lambda on: _set_setting("wheel_reverse", on))
        self.act_help = bar2.addAction("Chuột 3D", self.show_help)
        self.tx.add(self.act_help.setText, "Chuột 3D")

        # điều khiển kiểu SolidWorks: bỏ kiểu mặc định (chuột trái xoay) của VTK
        self.plotter.iren.interactor.SetInteractorStyle(vtkInteractorStyleUser())
        self.nav = SWNavigator(self.plotter, self.plotter.interactor, self._pivot,
                               lambda: self.act_wheel.isChecked())

        self.model = None
        self.mesh: pv.PolyData | None = None
        self._solid: tuple = ()          # (đỉnh, tam giác) của khối đang xem
        self._edges_poly: pv.PolyData | None = None
        self._laser_poly: pv.PolyData | None = None
        self._mesh_actor = None
        self._edge_actor = None
        self._laser_actor = None
        self.labels: list[str] = []
        self.laser: list[np.ndarray] = []
        self.layer_colors: dict[str, tuple] = {}
        self.volume = 0.0
        self._marks: list[tuple] = []      # [(x, y, z, mặt_sau)] vị trí mũi tên chỉ lỗi
        self._mark_cur = 0
        self._mark_names: list[str] = []
        self.plotter.track_click_position(self._on_click, side="left", double=False)

    def retranslate(self):
        self.tx.apply()
        self.faces.retranslate()
        for i in range(self.cb_mat.count()):
            self.cb_mat.setItemText(i, material_label(self.cb_mat.itemData(i)))
        self.cb_sec_axis.setToolTip(tr("Trục mặt cắt"))
        self._update_mass()

    def refresh_materials(self):
        """Nạp lại ô chọn vật liệu từ danh sách hiện hành (sau khi người dùng sửa trong Cài đặt), giữ lựa chọn nếu còn."""
        cur = self.cb_mat.currentData()
        self.cb_mat.blockSignals(True)
        self.cb_mat.clear()
        for name in MATERIALS:
            self.cb_mat.addItem(material_label(name), name)      # dữ liệu = tên gốc để lưu cài đặt
        i = self.cb_mat.findData(cur)
        self.cb_mat.setCurrentIndex(i if i >= 0 else max(0, self.cb_mat.findData(default_name())))
        self.cb_mat.blockSignals(False)
        if hasattr(self, "mesh"):
            self._update_colors()
            self._update_mass()

    def _update_mass(self):
        self.lbl_mass.setText(mass_text(self.volume, self.cb_mat.currentData()) if self.mesh is not None else "")

    def _pivot(self):
        """Tâm xoay = tâm mô hình."""
        return None if self.mesh is None else self.mesh.center

    def show_help(self):
        QtWidgets.QMessageBox.information(self, tr("Chuột 3D"), tr(
            "Điều khiển giống SolidWorks:\n"
            "• Chuột giữa (kéo): xoay mô hình\n"
            "• Ctrl + chuột giữa (kéo): dịch\n"
            "• Shift + chuột giữa (kéo): phóng to / thu nhỏ\n"
            "• Con lăn: phóng / thu tại vị trí con trỏ\n"
            "• Nhấp đúp chuột giữa hoặc phím F: vừa khít\n"
            "• Phím mũi tên: xoay 15° (Shift: 90°); Ctrl + mũi tên: dịch\n"
            "• Chuột trái: chọn điểm xem độ sâu / đo"))

    # ------------------------------------------------------------------ dữ liệu
    def set_solid(self, model, verts, tris, labels, laser, layer_colors):
        self.model = model
        faces = np.hstack([np.full((len(tris), 1), 3), tris]).ravel()
        self.mesh = pv.PolyData(verts, faces)
        # trích nét cạnh và đường laser 1 lần khi dựng khối để bật/tắt tức thì
        self._edges_poly = self.mesh.extract_feature_edges(
            feature_angle=30, boundary_edges=False, non_manifold_edges=False, manifold_edges=False)
        self._laser_poly = None
        if laser:
            pts, lines, k = [], [], 0
            for arr in laser:
                pts.append(arr)
                lines.append(np.hstack([[len(arr)], np.arange(k, k + len(arr))]))
                k += len(arr)
            pd = pv.PolyData(np.vstack(pts))
            pd.lines = np.hstack(lines)
            self._laser_poly = pd
        self.labels = labels
        self.laser = laser
        self.layer_colors = layer_colors
        self.volume = mesh_volume(verts, tris)
        self._solid = (np.asarray(verts, float), np.asarray(tris))
        self.faces.reset()
        self._marks, self._mark_cur = [], 0
        self._update_mass()
        self.redraw(keep_camera=False)

    def clear(self):
        """Xoá mô hình và các công cụ đang bám vào nó (mặt cắt, đo)."""
        self.faces.action.setChecked(False)
        self.faces.reset()
        for a in (self.act_measure, self.act_section, self.act_xray):
            a.blockSignals(True)
            a.setChecked(False)
            a.blockSignals(False)
        self.cb_sec_axis.setEnabled(False)
        p = self.plotter
        for fn in ("clear_measure_widgets", "clear_plane_widgets"):
            try:
                getattr(p, fn)()
            except Exception:
                pass
        p.clear()
        p.add_axes(line_width=2)
        self.mesh = None
        self._edges_poly = self._laser_poly = None
        self._mesh_actor = self._edge_actor = self._laser_actor = None
        self.model = None
        self.labels = []
        self.laser = []
        self.volume = 0.0
        self._marks, self._mark_cur, self._mark_names = [], 0, []
        self._update_mass()
        self.info.emit("")

    def _face_colors(self):
        return face_colors(self.labels, self.layer_colors, self.cb_mat.currentData(),
                           self.cb_color.currentIndex() == 0)

    def _toggle_section(self, on: bool):
        self.cb_sec_axis.setEnabled(on)
        self.redraw(keep_camera=True)

    def _update_colors(self, _=None):
        if self.mesh is None:
            return
        if self.act_section.isChecked():
            self.redraw(keep_camera=True)
            return
        self.mesh.cell_data["rgb"] = self._face_colors()
        self.plotter.render()

    def _update_style(self, _=None):
        if self.mesh is None:
            return
        if self._mesh_actor is not None:
            self._mesh_actor.prop.opacity = 0.35 if self.act_xray.isChecked() else 1.0
        if self._edge_actor is not None:
            self._edge_actor.SetVisibility(self.act_edges.isChecked() or self.act_xray.isChecked())
        if self._laser_actor is not None:
            self._laser_actor.SetVisibility(self.act_laser.isChecked())
        self.plotter.render()

    def redraw(self, keep_camera=True):
        if self.mesh is None:
            return
        cam = self.plotter.camera_position if keep_camera else None
        scale, angle = self.plotter.camera.parallel_scale, self.plotter.camera.view_angle
        p = self.plotter
        p.clear_plane_widgets()
        p.clear()
        p.add_axes(line_width=2)
        self.mesh.cell_data["rgb"] = self._face_colors()
        kw = dict(scalars="rgb", rgb=True, smooth_shading=False, specular=0.25, ambient=0.15,
                  opacity=0.35 if self.act_xray.isChecked() else 1.0, show_scalar_bar=False)
        if self.act_section.isChecked():
            axis = {"X": "-x", "Y": "-y", "Z": "-z"}.get(self.cb_sec_axis.currentData(), "-x")
            self._mesh_actor = p.add_mesh_clip_plane(self.mesh, normal=axis, crinkle=False, **kw)
        else:
            self._mesh_actor = p.add_mesh(self.mesh, **kw)
        self._edge_actor = None
        if self._edges_poly is not None:
            self._edge_actor = p.add_mesh(self._edges_poly, color="#111111", line_width=1)
            self._edge_actor.SetVisibility(self.act_edges.isChecked() or self.act_xray.isChecked())
        self._laser_actor = None
        if self._laser_poly is not None:
            self._laser_actor = p.add_mesh(self._laser_poly, color="#ff8a3d", line_width=1.5)
            self._laser_actor.SetVisibility(self.act_laser.isChecked())
        self._mark_names = []
        self._draw_marks()
        self.faces.refresh()
        if cam is not None:
            p.camera_position = cam
            p.camera.parallel_scale, p.camera.view_angle = scale, angle      # giữ cả cỡ hình đang xem
        else:
            set_view(p)

    # ---------------------------------------------------------- mũi tên lỗi
    def show_marks(self, pts, cur=0):
        """Gắn mũi tên cố định vào mô hình tại các vị trí lỗi (xoay theo mô hình); dời khung nhìn tới vị trí cur."""
        self._marks = list(pts)
        self._mark_cur = cur
        self._draw_marks()
        if self.mesh is not None and self._marks:
            x, y, z, _ = self._marks[cur % len(self._marks)]
            cam = self.plotter.camera
            fp = np.array(cam.focal_point)
            d = np.array((x, y, z)) - fp
            cam.position = tuple(np.array(cam.position) + d)
            cam.focal_point = (x, y, z)
        self.plotter.render()

    def clear_marks(self):
        self._marks = []
        self._draw_marks()
        self.plotter.render()

    def _draw_marks(self):
        p = self.plotter
        for n in self._mark_names:
            p.remove_actor(n, render=False)
        self._mark_names = []
        if self.mesh is None or not self._marks:
            return
        b = self.mesh.bounds
        L = float(np.clip(0.08 * max(b[1] - b[0], b[3] - b[2]), 8.0, 40.0))
        for i, (x, y, z, back) in enumerate(self._marks):
            cur = i == self._mark_cur % len(self._marks)
            k = L * (1.0 if cur else 0.75)
            o = np.array((-0.45, -0.6, -1.2 if back else 1.2))
            o /= np.linalg.norm(o)
            tip = np.array((x, y, z))
            arrow = pv.Arrow(start=tip + o * k, direction=-o, scale=k, tip_length=0.35, tip_radius=0.13,
                             shaft_radius=0.045)
            name = f"_mark{i}"
            p.add_mesh(arrow, color="#ff2020" if cur else "#ff8a8a", name=name, pickable=False,
                       smooth_shading=True, render=False, reset_camera=False)
            self._mark_names.append(name)

    def _measure_targets(self):
        if self.mesh is None:
            return []
        return [Target(self._mesh_actor, *self._solid, clipped=self.act_section.isChecked())]

    def _toggle_measure(self, on):
        if on:
            self.faces.action.setChecked(False)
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
        if self.model is None or self.mesh is None or self.act_measure.isChecked() or self.faces.on:
            return
        m = self.model
        x0, y0, _, _ = m.plate.bounds
        x, y = pos[0] + x0, pos[1] + y0
        dF, dB = m.chamfer_depth_at(x, y, "F"), m.chamfer_depth_at(x, y, "B")
        if dF == float("inf"):
            self.info.emit(tr("X={x} Y={y}: vùng thủng / ngoài phôi", x=f"{pos[0]:.2f}", y=f"{pos[1]:.2f}"))
            return
        left = max(0.0, m.thickness - dF - dB)
        self.info.emit(tr("X={x} Y={y}: mặt trước sâu {a}, mặt sau sâu {b} → còn lại {c} mm",
                          x=f"{pos[0]:.2f}", y=f"{pos[1]:.2f}", a=f"{dF:.2f}".rstrip("0").rstrip("."),
                          b=f"{dB:.2f}".rstrip("0").rstrip("."), c=f"{left:.2f}"))
