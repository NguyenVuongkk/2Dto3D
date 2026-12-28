"""Khung 3D của cửa sổ Thiết kế 3D: vẽ khối, mặt gốc, sketch, hình xem trước; đổi qua lại giữa điểm trên màn hình và điểm 3D.

Chọn mặt / cạnh tính bằng tia và phép chiếu (numpy), không dùng bộ chọn của VTK, nên chạy được cả khi không có card đồ hoạ (test).
Chuột giữa, con lăn do `nav3d.SWNavigator` lo; các sự kiện còn lại chuyển cho `host` (cửa sổ thiết kế).
"""
from __future__ import annotations

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import part3d as p3
from ..core import sketch_geo as sk
from .asm_panel import make_plotter
from .design3d_overlay import Overlay
from .viewbar import make_view_bar, view_bg

BODY, FACE_HOVER, FACE_SEL = (176, 190, 205), (255, 196, 110), (92, 160, 255)
EDGE, EDGE_HOVER, EDGE_SEL = "#20262e", "#ff8c1a", "#0a6cff"
LINE, AUX, OPEN = "#1450c8", "#c77700", "#e02020"
ADD, CUT = "#f2c230", "#e0523a"
AXES = {"X": "#e0603a", "Y": "#1d9e75", "Z": "#378add"}
EDGE_PX, SNAP_PX = 7, 10
ON_DARK = {LINE: "#7db4ff", AUX: "#ffb347", EDGE_SEL: "#3d9bff", "#8a5a00": "#ffd766", "#8a1a0a": "#ff8a70"}


def ink(color: str) -> str:
    """Màu nét hợp với nền khung 3D người dùng đang chọn (nền tối thì lấy màu sáng hơn)."""
    return ON_DARK.get(color, color) if QtGui.QColor(view_bg()).lightness() < 128 else color


def rgb(color: str):
    return QtGui.QColor(color).getRgb()[:3]


def lines_mesh(paths):
    """Nhiều đường gấp khúc -> 1 lưới nét."""
    import pyvista as pv
    paths = [np.asarray(p, float) for p in paths if len(p) > 1]
    if not paths:
        return None
    cells, at = [], 0
    for p in paths:
        cells.append(np.concatenate(([len(p)], np.arange(at, at + len(p)))))
        at += len(p)
    return pv.PolyData(np.vstack(paths), lines=np.concatenate(cells))


def dashed(path, size: float) -> list:
    """Đường gấp khúc -> các gạch của nét đứt."""
    p = np.asarray(path, float)
    out = []
    for a, b in zip(p, p[1:]):
        n = max(1, int(np.linalg.norm(b - a) / max(size, 1e-6)))
        n = min(n, 400)
        for k in range(n):
            out.append(np.array([a + (b - a) * (k + 0.15) / n, a + (b - a) * (k + 0.75) / n]))
    return out


class Viewport(QtWidgets.QWidget):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.mesh = None
        self.view: p3.View | None = None
        self.reach = 60.0                                   # nửa cạnh ô vuông vẽ 3 mặt gốc
        self.center = np.zeros(3)
        self._names: set = set()
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.plotter, self.nav = make_plotter(self, lambda: tuple(self.center))
        self.bar = make_view_bar(self.plotter, host.tx, zoom=1.0)
        v.addWidget(self.bar)
        v.addWidget(self.plotter.interactor, 1)
        self.canvas = self.plotter.interactor
        self.canvas.setMouseTracking(True)
        self.canvas.installEventFilter(self)
        self.overlay = Overlay(self)
        self.draw_axes()

    def close_plotter(self):
        try:
            self.plotter.close()
        except Exception:
            pass

    # --- toạ độ
    def _matrix(self) -> np.ndarray:
        ren = self.plotter.renderer
        m = ren.GetActiveCamera().GetCompositeProjectionTransformMatrix(self.canvas.width() / max(self.canvas.height(), 1), -1, 1)
        return np.array([[m.GetElement(i, j) for j in range(4)] for i in range(4)])

    def to_px(self, pts) -> np.ndarray:
        """Điểm 3D -> (x, y) trên khung hình."""
        p = np.atleast_2d(np.asarray(pts, float))
        h = np.column_stack((p, np.ones(len(p)))) @ self._matrix().T
        h = h[:, :2] / np.where(np.abs(h[:, 3:]) < 1e-12, 1e-12, h[:, 3:])
        return np.column_stack(((h[:, 0] + 1) / 2 * self.canvas.width(), (1 - h[:, 1]) / 2 * self.canvas.height()))

    def ray(self, pos):
        """(gốc, hướng đơn vị) của tia đi từ mắt qua điểm trên khung hình."""
        x, y = pos.x() / self.canvas.width() * 2 - 1, 1 - pos.y() / self.canvas.height() * 2
        q = np.linalg.solve(self._matrix(), np.array([[x, x], [y, y], [-1, 1], [1, 1]], float))
        a, b = (q[:3] / q[3]).T
        return a, (b - a) / np.linalg.norm(b - a)

    def on_plane(self, pos, frame: p3.Frame):
        """Điểm (u, v) trên mặt vẽ dưới con trỏ; nhìn sát cạnh mặt thì None."""
        a, d = self.ray(pos)
        k = float(d @ frame.n)
        if abs(k) < 1e-3:
            return None
        return tuple(float(x) for x in frame.to2d(a + d * ((frame.d - float(a @ frame.n)) / k))[0])

    def per_px(self) -> float:
        """1 px ứng với bao nhiêu mm (chiếu vuông góc)."""
        return 2 * self.plotter.camera.parallel_scale / max(self.canvas.height(), 1)

    # --- chọn
    def edge_at(self, pos) -> int | None:
        """Cạnh nhìn thấy gần con trỏ nhất."""
        if self.view is None:
            return None
        p, best = np.array((pos.x(), pos.y())), (EDGE_PX, None, None)
        for k, (path, _) in enumerate(self.view.edges):
            q = self.to_px(path)
            a, d = q[:-1], np.diff(q, axis=0)
            t = np.clip(((p - a) * d).sum(axis=1) / np.maximum((d * d).sum(axis=1), 1e-12), 0, 1)
            dist = np.linalg.norm(a + d * t[:, None] - p, axis=1)
            i = int(np.argmin(dist))
            if dist[i] < best[0] and self._seen(path[i] + (path[i + 1] - path[i]) * t[i]):
                best = (float(dist[i]), k, None)
        return best[1]

    def _seen(self, point) -> bool:
        """Điểm trên khối có bị phần khác của khối che không."""
        px = self.to_px(point)[0]
        a, d = self.ray(QtCore.QPointF(*px))
        hit = self.view.pick(a, d)
        return hit is None or hit[0] > float((np.asarray(point) - a) @ d) - max(0.05, 3 * self.per_px())

    def face_at(self, pos) -> int | None:
        hit = self.view.pick(*self.ray(pos)) if self.view is not None else None
        return None if hit is None else hit[1]

    def base_at(self, pos, shown) -> str | None:
        """Mặt gốc (TOP / FRONT / RIGHT) dưới con trỏ."""
        a, d = self.ray(pos)
        best = None
        for key in shown:
            f = p3.Frame(p3.BASE[key], 0)
            uv = self.on_plane(pos, f)
            if uv is not None and max(map(abs, uv)) <= self.reach:
                t = float((f.to3d(uv)[0] - a) @ d)
                if best is None or t < best[0]:
                    best = (t, key)
        return best and best[1]

    # --- vẽ
    def put(self, name: str, mesh, **k):
        """Thay (hoặc bỏ, mesh = None) 1 lớp hình."""
        if mesh is None or not mesh.n_points:
            if name in self._names:
                self.plotter.remove_actor(name, render=False, reset_camera=False)
                self._names.discard(name)
            return None
        k = {"pickable": False, "reset_camera": False, "render": False, "show_scalar_bar": False, **k}
        self._names.add(name)
        return self.plotter.add_mesh(mesh, name=name, **k)

    def put_lines(self, name: str, paths, color, width=2.0, front=True):
        a = self.put(name, lines_mesh(paths), color=ink(color), line_width=width, lighting=False)
        if a is not None and front:                         # nét nằm ngay trên mặt khối: luôn vẽ đè lên mặt
            m = a.GetMapper()
            m.SetResolveCoincidentTopologyToPolygonOffset()
            m.SetRelativeCoincidentTopologyLineOffsetParameters(0, -66000)
        return a

    def put_points(self, name: str, pts, color, size=9):
        import pyvista as pv
        a = self.put(name, pv.PolyData(np.asarray(pts, float).reshape(-1, 3)) if len(pts) else None, color=color,
                     point_size=size, render_points_as_spheres=True, lighting=False)
        if a is not None:
            m = a.GetMapper()
            m.SetResolveCoincidentTopologyToPolygonOffset()
            m.SetRelativeCoincidentTopologyPointOffsetParameter(-66000)
        return a

    def show_body(self, body: p3.Body | None, faint: bool = False):
        import pyvista as pv
        view = body.view if body is not None else None
        self.view = view
        self.mesh = None
        if view is None:
            self.put("body", None)
            self.put("edges", None)
        else:
            lo, hi = np.array(body.box)
            self.center = (lo + hi) / 2
            self.reach = max(30.0, float(np.abs(np.array(body.box)).max()) * 1.15)
            mesh = pv.PolyData(view.verts, np.column_stack((np.full(len(view.tris), 3), view.tris)).ravel())
            mesh = mesh.compute_normals(cell_normals=False, point_normals=True, split_vertices=False,
                                        consistent_normals=False, auto_orient_normals=False)
            mesh.cell_data["rgb"] = np.tile(np.array(BODY, np.uint8), (len(view.tris), 1))
            self.mesh = mesh
            self.put("body", mesh, scalars="rgb", rgb=True, smooth_shading=True, ambient=0.25,
                     opacity=0.45 if faint else 1.0)
            self.put_lines("edges", [p for p, _ in view.edges], EDGE, 1.6, front=False)
        if view is None:
            self.center = np.zeros(3)

    def paint_faces(self, chosen, hover=None):
        if self.mesh is None:
            return
        color = np.tile(np.array(BODY, np.uint8), (len(self.view.tris), 1))
        for f in chosen:
            color[self.view.owner == f] = FACE_SEL
        if hover is not None and hover not in chosen:
            color[self.view.owner == hover] = FACE_HOVER
        self.mesh.cell_data["rgb"] = color

    def paint_edges(self, name, ks, color):
        self.put_lines(name, [self.view.edges[k][0] for k in ks] if self.view is not None else [], color, 4)

    def show_planes(self, shown, chosen=(), hover=None):
        """3 mặt gốc: ô vuông trong suốt có viền và tên."""
        import pyvista as pv
        r = self.reach
        for key in p3.BASE:
            f = p3.Frame(p3.BASE[key], 0)
            on = key in shown
            q = f.to3d([(-r, -r), (r, -r), (r, r), (-r, r)])
            color = EDGE_SEL if key in chosen else EDGE_HOVER if key == hover else "#7f93ad"
            self.put("plane" + key, pv.PolyData(q, [4, 0, 1, 2, 3]) if on else None, color=color,
                     opacity=0.30 if key in chosen or key == hover else 0.10, lighting=False)
            self.put_lines("planeline" + key, [np.vstack((q, q[:1]))] if on else [], color, 1.5, front=False)
            if on:
                self.plotter.add_point_labels(f.to3d([(-r * 0.97, r * 0.93)]), [key.title()], name="planename" + key,
                                              font_size=12, text_color=color, shape=None, show_points=False,
                                              always_visible=True, pickable=False, reset_camera=False, render=False)
            else:
                self.plotter.remove_actor("planename" + key, render=False, reset_camera=False)

    def draw_axes(self):
        """Gốc toạ độ: 3 mũi tên ngắn X / Y / Z."""
        s = self.reach * 0.28
        for k, (name, color) in enumerate(AXES.items()):
            self.put_lines("axis" + name, [np.array([np.zeros(3), np.eye(3)[k] * s])], color, 3)
        self.put_points("origin", [(0, 0, 0)], "#d01818", 10)

    def look(self, frame: p3.Frame, box=None):
        """Nhìn vuông góc vào mặt vẽ (Normal To)."""
        cam = self.plotter.camera
        if box is None:
            c, half = np.zeros(2), self.reach
        else:
            lo, hi = (np.asarray(x, float) for x in box)
            c = (lo + hi) / 2
            w, h = np.maximum(hi - lo, 1e-3)
            half = max(h, w * self.canvas.height() / max(self.canvas.width(), 1)) / 2 * 1.25
        at = frame.to3d(c)[0]
        cam.focal_point = tuple(at)
        cam.position = tuple(at + frame.n * max(500.0, half * 10))
        cam.up = tuple(frame.y)
        cam.parallel_scale = max(half, 1.0)
        self.render()

    def render(self):
        self.plotter.renderer.ResetCameraClippingRange()
        self.plotter.render()

    # --- sự kiện
    def eventFilter(self, obj, ev):
        t, E, Q = ev.type(), QtCore.QEvent.Type, QtCore.Qt
        if t in (E.MouseButtonPress, E.MouseButtonDblClick) and ev.button() == Q.LeftButton:
            self.host.mouse_press(ev.position(), ev.modifiers(), t == E.MouseButtonDblClick)
            return True
        if t == E.MouseButtonRelease and ev.button() == Q.LeftButton:
            self.host.mouse_release(ev.position(), ev.modifiers())
            return True
        if t == E.MouseMove and not ev.buttons() & Q.MiddleButton:
            self.host.mouse_move(ev.position(), bool(ev.buttons() & Q.LeftButton))
            return True
        if t in (E.MouseButtonPress, E.MouseButtonRelease, E.MouseButtonDblClick) and ev.button() == Q.RightButton:
            if t == E.MouseButtonRelease:
                self.host.right_click(ev.position())
            return True
        if t == E.KeyPress and self.host.key_press(ev):
            return True
        return False


def curve_paths(curves, frame: p3.Frame) -> list:
    return [frame.to3d(sk.points(c)) for c in curves]
