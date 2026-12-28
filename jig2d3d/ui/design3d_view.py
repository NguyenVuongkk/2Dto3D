"""Khung 3D của cửa sổ Thiết kế 3D: vẽ khối, mặt gốc, sketch, hình xem trước; đổi qua lại giữa điểm trên màn hình và điểm 3D.

Chọn mặt / cạnh tính bằng tia và phép chiếu (numpy), không dùng bộ chọn của VTK, nên chạy được cả khi không có card đồ hoạ (test).
Chuột giữa, con lăn do `nav3d.SWNavigator` lo; các sự kiện còn lại chuyển cho `host` (cửa sổ thiết kế).
Đổi hướng nhìn đi qua `fly` (chuyển động ngắn, nhớ góc nhìn trước để `back` quay lại). Mặt cắt chỉ là mặt phẳng cắt của card màn hình:
`clip` cho phép chọn biết phần nào đang bị cắt bỏ.
"""
from __future__ import annotations

import logging
import math

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import part3d as p3
from ..core import sketch_geo as sk
from .asm_panel import make_plotter
from .design3d_overlay import Overlay
from .nav3d import VIEWS, set_perspective
from .viewbar import _OPEN, view_bg

LOG = logging.getLogger("jig2d3d")
BODY, FACE_HOVER, FACE_SEL = (176, 190, 205), (255, 196, 110), (92, 160, 255)
EDGE, EDGE_HOVER, EDGE_SEL = "#20262e", "#ff8c1a", "#0a6cff"
LINE, AUX, OPEN = "#1450c8", "#c77700", "#e02020"
ADD, CUT = "#f2c230", "#e0523a"
AXES = {"X": "#e0603a", "Y": "#1d9e75", "Z": "#378add"}
EDGE_PX, SNAP_PX = 7, 10
FLY_MS = 250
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


def circle_of(path):
    """(tâm, bán kính) nếu đường gấp khúc là cung tròn, không thì None."""
    q = np.array([path[0], path[len(path) // 3], path[2 * len(path) // 3]])
    u, v = q[1] - q[0], q[2] - q[0]
    n = np.cross(u, v)
    if n @ n < 1e-9:
        return None
    c = q[0] + (np.cross(n, u) * (v @ v) + np.cross(v, n) * (u @ u)) / (2 * n @ n)
    r = np.linalg.norm(path - c, axis=1)
    return (c, float(r[0])) if np.ptp(r) < 0.05 else None


class Picker:
    """Tìm mặt đầu tiên mà tia nhìn gặp. Chiếu vuông góc thì mọi tia cùng hướng: nhớ hộp bao của các tam giác theo hướng đó, mỗi lần
    rê chuột chỉ còn tính kỹ vài tam giác (khối 60 nghìn tam giác vẫn dưới 1 ms)."""

    def __init__(self, view: p3.View):
        self.view = view
        self.way = None

    def _look(self, way):
        e1 = np.cross(way, np.eye(3)[int(np.argmin(np.abs(way)))])
        e1 /= np.linalg.norm(e1)
        self.way, self.base = way, np.stack((e1, np.cross(way, e1)), axis=1)
        q = (self.view.verts @ self.base)[self.view.tris]   # (tam giác, 3 đỉnh, 2)
        self.lo, self.hi = q.min(axis=1).T - 1e-7, q.max(axis=1).T + 1e-7

    def hit(self, at, way, keep=None):
        """(khoảng cách, mặt) hoặc None. keep = (pháp tuyến, d): chỉ tính phần khối ở phía n·x >= d (đang bật mặt cắt); bấm vào chỗ bị
        cắt (tia gặp mặt trong của vỏ khối trước) thì None."""
        if self.way is None or np.abs(self.way - way).max() > 1e-12:
            self._look(way)
        x, y = at @ self.base
        ids = np.flatnonzero((self.lo[0] <= x) & (x <= self.hi[0]) & (self.lo[1] <= y) & (y <= self.hi[1]))
        if not len(ids):
            return None
        a, b, c = np.moveaxis(self.view.verts[self.view.tris[ids]], 1, 0)
        u, v, s = b - a, c - a, at - a
        h, q = np.cross(way, v), np.cross(s, u)
        det = (u * h).sum(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            f, g, t = (s * h).sum(axis=1) / det, q @ way / det, (v * q).sum(axis=1) / det
            ok = (np.abs(det) > 1e-14) & (f >= -1e-9) & (g >= -1e-9) & (f + g <= 1 + 1e-9)
            if keep is not None:
                ok &= (at @ keep[0] - keep[1]) + t * (way @ keep[0]) >= -1e-6
        if not ok.any():
            return None
        k = int(np.argmin(np.where(ok, t, np.inf)))
        if keep is not None and det[k] < 0:
            return None
        return float(t[k]), int(self.view.owner[ids[k]])


class Viewport(QtWidgets.QWidget):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.mesh = None
        self.view: p3.View | None = None
        self.reach = 60.0                                   # nửa cạnh ô vuông vẽ 3 mặt gốc
        self.center = np.zeros(3)
        self._names: set = set()
        self.fault: Exception | None = None                 # lỗi gần nhất khi xử lý chuột / phím
        self.style = "edges"                                # kiểu hiển thị, xem STYLES trong design3d_cmd.py
        self.clip = None                                    # (pháp tuyến, d) của phần giữ lại khi bật mặt cắt
        self.zooming = False                                # đang chờ kéo khung để phóng
        self._area = None                                   # (góc bấm, góc kéo) của khung phóng
        self._past: list = []                               # các góc nhìn trước
        self._fly: QtCore.QVariantAnimation | None = None
        self._tags: list = []                               # (điểm 3D, tên, màu) của các mặt gốc đang hiện
        self._seg = self._seg_owner = np.zeros(0)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.plotter, self.nav = make_plotter(self, lambda: tuple(self.center))
        _OPEN[self] = self.plotter                          # đổi màu nền trong Cài đặt thì khung này đổi theo
        self.plotter.set_background(view_bg())
        v.addWidget(self.plotter.interactor, 1)
        self.canvas = self.plotter.interactor
        self.canvas.setMouseTracking(True)
        self.nav.fit = self.fit                             # F và bấm đúp chuột giữa
        self.overlay = Overlay(self)
        self.overlay.put("plane_names", self._draw_plane_names)
        self.draw_axes()
        self.canvas.installEventFilter(self)                # gắn sau nav nên được xem sự kiện trước nó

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
        if self.view is None or not len(self._seg):
            return None
        q = self.to_px(self._seg.reshape(-1, 3)).reshape(-1, 2, 2)
        a, d = q[:, 0], q[:, 1] - q[:, 0]
        p = np.array((pos.x(), pos.y()))
        t = np.clip(((p - a) * d).sum(axis=1) / np.maximum((d * d).sum(axis=1), 1e-12), 0, 1)
        dist = np.hypot(*(a + d * t[:, None] - p).T)
        done = set()
        for i in np.argsort(dist)[:60]:
            if dist[i] >= EDGE_PX or len(done) > 12:
                break
            k = int(self._seg_owner[i])
            if k not in done and self._seen(self._seg[i, 0] + (self._seg[i, 1] - self._seg[i, 0]) * t[i]):
                return k
            done.add(k)
        return None

    def _seen(self, point) -> bool:
        """Điểm trên khối có bị phần khác của khối che (hoặc bị mặt cắt bỏ đi) không."""
        if self.clip is not None and float(self.clip[0] @ point) < self.clip[1] - 1e-6:
            return False
        if self.style in ("hlv", "wire"):
            return True
        px = self.to_px(point)[0]
        a, d = self.ray(QtCore.QPointF(*px))
        hit = self.picker.hit(a, d, self.clip)
        return hit is None or hit[0] > float((np.asarray(point) - a) @ d) - max(0.05, 3 * self.per_px())

    def face_hit(self, pos):
        """(mặt, điểm 3D) dưới con trỏ, hoặc None."""
        if self.view is None:
            return None
        a, d = self.ray(pos)
        hit = self.picker.hit(a, d, self.clip)
        return None if hit is None else (hit[1], a + d * hit[0])

    def face_at(self, pos) -> int | None:
        hit = self.face_hit(pos)
        return hit and hit[0]

    def plane_frame(self, key: str) -> p3.Frame | None:
        """Hệ trục của mặt gốc hoặc mặt tham chiếu."""
        return p3.Frame(p3.BASE[key], 0) if key in p3.BASE else self.host.body.refs.get(key)

    def _plane_box(self, key: str, f: p3.Frame) -> tuple:
        """(góc nhỏ, góc lớn) của ô vẽ mặt: mặt gốc là ô vuông quanh gốc, mặt tham chiếu ôm vừa khối."""
        if key in p3.BASE or self.host.body.box is None:
            return np.full(2, -self.reach), np.full(2, self.reach)
        q = f.to2d(p3._corners(self.host.body.box))
        lo, hi = q.min(axis=0), q.max(axis=0)
        rim = max(5.0, 0.08 * float((hi - lo).max()))
        return lo - rim, hi + rim

    def base_at(self, pos, shown) -> str | None:
        """Mặt gốc (TOP / FRONT / RIGHT) hoặc mặt tham chiếu dưới con trỏ."""
        a, d = self.ray(pos)
        best = None
        for key in shown:
            f = self.plane_frame(key)
            uv = self.on_plane(pos, f) if f is not None else None
            if uv is None:
                continue
            lo, hi = self._plane_box(key, f)
            if (lo <= uv).all() and (uv <= hi).all():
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
        self.picker = Picker(view) if view is not None else None
        self.mesh = None
        if view is None:
            self._seg = np.zeros((0, 2, 3))
        else:
            lo, hi = np.array(body.box)
            self.center = (lo + hi) / 2
            self.reach = max(30.0, float(np.abs(np.array(body.box)).max()) * 1.15)
            mesh = pv.PolyData(view.verts, np.column_stack((np.full(len(view.tris), 3), view.tris)).ravel())
            mesh = mesh.compute_normals(cell_normals=False, point_normals=True, split_vertices=False,
                                        consistent_normals=False, auto_orient_normals=False)
            mesh.cell_data["rgb"] = self._plain()
            self.mesh = mesh
            self._seg = np.vstack([np.stack((p[:-1], p[1:]), axis=1) for p, _ in view.edges]) if view.edges else np.zeros((0, 2, 3))
            self._seg_owner = np.repeat(np.arange(len(view.edges)), [len(p) - 1 for p, _ in view.edges])
        if view is None:
            self.center = np.zeros(3)
        self._faint = faint
        self.dress()

    def _plain(self) -> np.ndarray:
        """Màu từng tam giác khi không chọn gì: màu khối, hoặc màu nền ở các kiểu chỉ vẽ nét."""
        color = rgb(view_bg()) if self.style in ("hlr", "hlv") else BODY
        return np.tile(np.array(color, np.uint8), (len(self.view.tris), 1))

    def dress(self):
        """Vẽ khối theo kiểu hiển thị đang chọn. Kiểu chỉ có nét thì thêm đường bao của mặt cong (đổi theo hướng nhìn)."""
        style, view = self.style, self.view
        lines = [p for p, _ in view.edges] if view is not None else []
        dark = QtGui.QColor(view_bg()).lightness() < 128
        ink_now = "#dfe6ee" if dark and style in ("hlr", "hlv", "wire") else EDGE
        flat = style in ("hlr", "hlv")
        body = self.put("body", self.mesh if style != "wire" else None, scalars="rgb", rgb=True, smooth_shading=not flat,
                        lighting=not flat, ambient=0.25, opacity=0.45 if self._faint and not flat else 1.0)
        edge = self.put_lines("edges", lines if style != "shaded" else [], ink_now, 1.6, front=False)
        self.body_actors = (body, edge)
        self._ink = ink_now
        self._thin_lines()

    def _thin_lines(self):
        """Nét khuất và đường bao của mặt cong, tuỳ kiểu hiển thị."""
        style, on = self.style, self.clip is None and self.view is not None
        hid = self.put_lines("edges_hid", [p for p, _ in self.view.edges] if on and style == "hlv" else [], self._ink, 1.2)
        if hid is not None:
            hid.GetProperty().SetOpacity(0.28)
        self._outline(self._ink if on and style in ("hlr", "hlv", "wire") else None)

    def set_clip(self, keep):
        """Mặt cắt đổi: nhớ phần giữ lại để chọn cho đúng; đang cắt thì bỏ nét khuất và đường bao (chúng không cắt theo được)."""
        was, self.clip = self.clip is not None, keep
        if was != (keep is not None) and self.style in ("hlr", "hlv", "wire"):
            self._thin_lines()

    def _outline(self, color):
        if "outline" in self._names:
            self.plotter.remove_actor("outline", render=False, reset_camera=False)
            self._names.discard("outline")
        if color is None or self.mesh is None:
            return
        from vtkmodules.vtkFiltersHybrid import vtkPolyDataSilhouette
        from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
        f = vtkPolyDataSilhouette()
        f.SetInputData(self.mesh)
        f.SetCamera(self.plotter.renderer.GetActiveCamera())
        f.SetEnableFeatureAngle(0)
        m = vtkPolyDataMapper()
        m.SetInputConnection(f.GetOutputPort())
        m.ScalarVisibilityOff()
        m.SetResolveCoincidentTopologyToPolygonOffset()
        a = vtkActor()
        a.SetMapper(m)
        a.GetProperty().SetColor(*(x / 255 for x in rgb(color)))
        a.GetProperty().SetLineWidth(1.6)
        a.GetProperty().LightingOff()
        a.PickableOff()
        self.plotter.add_actor(a, name="outline", reset_camera=False, render=False)
        self._names.add("outline")

    def paint_faces(self, chosen, hover=()):
        """Tô mặt đang chọn / đang rê chuột (số thứ tự mặt)."""
        if self.mesh is None:
            return
        color, owner = self._plain(), self.view.owner
        lit = np.isin(owner, [f for f in hover if f not in chosen])
        color[lit] = FACE_HOVER
        on = np.isin(owner, list(chosen))
        color[on] = FACE_SEL
        self.mesh.cell_data["rgb"] = color
        patch = None
        if self.style == "wire" and (on | lit).any():       # khung dây không vẽ mặt: tô riêng các mặt này
            patch = self.mesh.extract_cells(np.flatnonzero(on | lit)).extract_surface(algorithm="dataset_surface")
        self.put("wire_faces", patch, scalars="rgb", rgb=True, opacity=0.4, lighting=False)

    def paint_edges(self, name, ks, color):
        self.put_lines(name, [self.view.edges[k][0] for k in ks] if self.view is not None else [], color, 4)

    def show_planes(self, shown, chosen=(), hover=None):
        """Mặt gốc và mặt tham chiếu: ô vuông trong suốt có viền và tên."""
        import pyvista as pv
        self._tags = []
        old = {n[5:] for n in self._names if n.startswith("plane")} - set(shown)
        for key in (*shown, *old):
            f = self.plane_frame(key) if key in shown else None
            if f is None:
                self.put("plane" + key, None)
                self.put("line_plane" + key, None)
                continue
            (x0, y0), (x1, y1) = self._plane_box(key, f)
            q = f.to3d([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
            base = "#7f93ad" if key in p3.BASE else "#b08a2e"
            color = EDGE_SEL if key in chosen else EDGE_HOVER if key == hover else base
            self.put("plane" + key, pv.PolyData(q, [4, 0, 1, 2, 3]), color=color,
                     opacity=0.30 if key in chosen or key == hover else 0.10, lighting=False)
            self.put_lines("line_plane" + key, [np.vstack((q, q[:1]))], color, 1.5, front=False)
            self._tags.append((q[3], self.host.plane_name(key) if key not in p3.BASE else key.title(), color))
        self.overlay.update()

    def _draw_plane_names(self, p, _):
        """Tên mặt ở góc ô vuông (vẽ bằng Qt vì chữ của VTK mất dấu)."""
        if not self._tags:
            return
        font = p.font()
        font.setPixelSize(13)
        p.setFont(font)
        for (x, y), (_, name, color) in zip(self.to_px([t[0] for t in self._tags]), self._tags):
            p.setPen(QtGui.QColor(color))
            p.drawText(QtCore.QPointF(x + 6, y + 17), name)

    def draw_axes(self, on: bool = True):
        """Gốc toạ độ: 3 mũi tên ngắn X / Y / Z."""
        s = self.reach * 0.28
        for k, (name, color) in enumerate(AXES.items()):
            self.put_lines("axis" + name, [np.array([np.zeros(3), np.eye(3)[k] * s])] if on else [], color, 3)
        self.put_points("origin", [(0, 0, 0)] if on else [], "#d01818", 10)

    # --- hướng nhìn
    def camera(self) -> tuple:
        c = self.plotter.camera
        return np.array(c.position), np.array(c.focal_point), np.array(c.up), float(c.parallel_scale)

    def _set_camera(self, pos, at, up, scale):
        c = self.plotter.camera
        c.position, c.focal_point, c.up, c.parallel_scale = tuple(pos), tuple(at), tuple(up), scale

    def remember(self):
        """Nhớ góc nhìn hiện tại để `back` quay lại."""
        now = self.camera()
        if not self._past or any(not np.allclose(a, b, rtol=1e-6, atol=1e-6) for a, b in zip(now, self._past[-1])):
            self._past.append(now)
            del self._past[:-40]

    def back(self):
        if self._past:
            self.fly(*self._past.pop(), remember=False)

    def fly(self, pos, at, up, scale, remember: bool = True):
        """Chuyển camera tới góc nhìn mới, có chuyển động ngắn khi cửa sổ đang hiện thật."""
        self.stop_flying()
        if remember:
            self.remember()
        if not self.isVisible() or self.window().testAttribute(QtCore.Qt.WA_DontShowOnScreen) \
                or QtGui.QGuiApplication.platformName() == "offscreen":
            self._set_camera(pos, at, up, scale)
            self.render()
            return
        p0, a0, u0, s0 = self.camera()
        r0, r1 = _axes(p0 - a0, u0), _axes(np.asarray(pos) - at, up)
        axis, angle = _turn(r1 @ r0.T)
        d0, d1 = np.linalg.norm(p0 - a0), np.linalg.norm(np.asarray(pos) - at)

        def step(t):
            r = _spin(axis, angle * t) @ r0
            c = a0 + (np.asarray(at) - a0) * t
            self._set_camera(c + r[:, 2] * (d0 + (d1 - d0) * t), c, r[:, 1], s0 * (scale / s0) ** t)
            self.render()
        a = QtCore.QVariantAnimation(self, duration=FLY_MS, startValue=0.0, endValue=1.0)
        a.setEasingCurve(QtCore.QEasingCurve.InOutCubic)
        a.valueChanged.connect(step)
        a.finished.connect(self._landed)
        self._fly, self._goal = a, (pos, at, up, scale)
        a.start()

    def _landed(self):
        self._fly = None
        self._set_camera(*self._goal)
        self.render()
        self.host.view_settled()

    def stop_flying(self):
        """Đang chuyển hướng nhìn mà có việc khác cần camera đứng yên: tới đích ngay."""
        if self._fly is not None:
            a, self._fly = self._fly, None
            a.finished.disconnect()
            a.stop()
            a.deleteLater()
            self._set_camera(*self._goal)

    def _frame_all(self, way, up, tight: float = 1.12, pts=None) -> tuple:
        """Góc nhìn theo hướng `way` (từ hình tới mắt) thấy vừa hết các điểm (mặc định: mọi thứ đang hiện)."""
        if pts is None:
            b = self.plotter.renderer.ComputeVisiblePropBounds()
            box = ((b[0], b[2], b[4]), (b[1], b[3], b[5])) if b[0] <= b[1] else ((-self.reach,) * 3, (self.reach,) * 3)
            pts = p3._corners(box)
        r = _axes(way, up)
        q = np.asarray(pts) @ r
        lo, hi = q.min(axis=0), q.max(axis=0)
        half = max(hi[1] - lo[1], (hi[0] - lo[0]) * self.canvas.height() / max(self.canvas.width(), 1), 1.0) / 2 * tight
        at = r @ ((lo + hi) / 2)
        far = max(500.0, half * 10) if self.plotter.camera.parallel_projection else half / math.tan(math.radians(15))
        return at + r[:, 2] * far, at, r[:, 1], half

    def turn(self, key: str):
        """1 trong các hướng nhìn chuẩn (`nav3d.VIEWS`), phóng vừa hình."""
        self.fly(*self._frame_all(*VIEWS[key]))

    def fit(self):
        pos, at, up, _ = self.camera()
        self.fly(*self._frame_all(pos - at, up))

    def zoom(self, k: float):
        self.remember()
        self.nav.do_zoom(k)

    def zoom_to(self, a, b):
        """Phóng vừa khung chữ nhật có 2 góc a, b (px)."""
        w, h = abs(a.x() - b.x()), abs(a.y() - b.y())
        if w < 6 or h < 6:
            return
        pos, at, up, scale = self.camera()
        r = _axes(pos - at, up)
        mid, k = (a + b) / 2, self.per_px()
        move = r[:, 0] * (mid.x() - self.canvas.width() / 2) * k - r[:, 1] * (mid.y() - self.canvas.height() / 2) * k
        s = max(h / self.canvas.height(), w / self.canvas.width())
        way = (pos - at) * (1 if self.plotter.camera.parallel_projection else s)
        self.fly(at + move + way, at + move, up, scale * s)

    def set_persp(self, on: bool):
        self.stop_flying()
        set_perspective(self.plotter.renderer.GetActiveCamera(), on)
        self.render()

    def looks_at(self, frame: p3.Frame) -> int:
        """1 = đang nhìn thẳng vào mặt, -1 = từ mặt sau, 0 = nghiêng."""
        self.stop_flying()
        pos, at, up, _ = self.camera()
        d = float((pos - at) @ frame.n) / np.linalg.norm(pos - at)
        return 0 if abs(d) < 0.99999 or float(up @ frame.y) < 0.9999 else 1 if d > 0 else -1

    def look(self, frame: p3.Frame, box=None, back: bool = False):
        """Nhìn vuông góc vào mặt vẽ (Normal To); back: từ mặt sau."""
        lo, hi = ((-self.reach,) * 2, (self.reach,) * 2) if box is None else box
        pts = frame.to3d([(x, y) for x in (lo[0], hi[0]) for y in (lo[1], hi[1])])
        self.fly(*self._frame_all(frame.n * (-1 if back else 1), frame.y, 1.25, pts))

    def render(self):
        self.plotter.renderer.ResetCameraClippingRange()
        self.plotter.render()

    # --- phóng vùng chọn
    def _zoom_event(self, t, ev) -> bool:
        """Kéo khung phóng bằng chuột trái; trả True nếu đã dùng sự kiện."""
        E, left = QtCore.QEvent.Type, QtCore.Qt.LeftButton
        if t == E.MouseButtonPress and ev.button() == left:
            self._area = (ev.position(), ev.position())
            self.overlay.put("zoom_area", self._draw_area)
        elif t == E.MouseMove and self._area:
            self._area = (self._area[0], ev.position())
            self.overlay.update()
        elif t == E.MouseButtonRelease and ev.button() == left and self._area:
            a, _ = self._area
            self.host.end_zoom_area()
            self.zoom_to(a, ev.position())
        else:
            return False
        return True

    def end_zoom(self):
        self.zooming, self._area = False, None
        self.overlay.put("zoom_area", None)

    def _draw_area(self, p, _):
        p.setPen(QtGui.QPen(QtGui.QColor(EDGE_SEL), 1.2, QtCore.Qt.DashLine))
        p.setBrush(QtGui.QColor(10, 108, 255, 28))
        p.drawRect(QtCore.QRectF(*self._area).normalized())

    # --- sự kiện
    def eventFilter(self, obj, ev):
        """Lỗi trong lúc xử lý chuột / phím thì ghi log rồi bỏ qua sự kiện đó: để lọt ra ngoài Qt có khi sập cả chương trình."""
        try:
            return self._event(ev)
        except Exception as e:
            LOG.exception("Lỗi xử lý chuột / phím ở khung Thiết kế 3D")
            self.fault = e
            return True

    def _event(self, ev) -> bool:
        t, E, Q = ev.type(), QtCore.QEvent.Type, QtCore.Qt
        if t in (E.MouseButtonPress, E.MouseButtonDblClick, E.Wheel):
            self.stop_flying()
            if t == E.Wheel or ev.button() == Q.MiddleButton:
                self.host.camera_moving(t == E.Wheel)
        if self.zooming and self._zoom_event(t, ev):
            return True
        if t in (E.MouseButtonPress, E.MouseButtonDblClick) and ev.button() == Q.LeftButton:
            self.host.mouse_press(ev.position(), ev.modifiers(), t == E.MouseButtonDblClick)
            return True
        if t == E.MouseButtonRelease and ev.button() == Q.LeftButton:
            self.host.mouse_release(ev.position(), ev.modifiers())
            return True
        if t in (E.MouseButtonPress, E.MouseButtonDblClick) and ev.button() == Q.RightButton:
            self.host.ring.press(ev.position())
            return True
        if t == E.MouseMove and ev.buttons() & Q.RightButton:
            self.host.ring.move(ev.position())
            return True
        if t == E.MouseButtonRelease and ev.button() == Q.RightButton:
            if not self.host.ring.release(ev.position()):
                self.host.right_click(ev.position())
            return True
        if t == E.MouseMove and not ev.buttons() & Q.MiddleButton:
            self.host.mouse_move(ev.position(), bool(ev.buttons() & Q.LeftButton))
            return True
        if t == E.Leave:
            self.host.mouse_leave()
        elif t == E.Resize:
            QtCore.QTimer.singleShot(0, self.host, self.host.place_floats)
        if t == E.KeyPress and self.host.key_press(ev):
            return True
        return False


def _axes(way, up) -> np.ndarray:
    """Ma trận cột (phải, lên, về phía mắt) của camera."""
    z = np.asarray(way, float) / np.linalg.norm(way)
    y = np.asarray(up, float) - z * float(np.dot(up, z))
    y /= np.linalg.norm(y)
    return np.column_stack((np.cross(y, z), y, z))


def _turn(r: np.ndarray) -> tuple:
    """(trục, góc) của phép quay r."""
    angle = math.acos(min(max((np.trace(r) - 1) / 2, -1.0), 1.0))
    if angle < 1e-9:
        return np.array((0.0, 0.0, 1.0)), 0.0
    if math.pi - angle < 1e-4:                              # quay nửa vòng: lấy trục từ phần đối xứng
        m = (r + np.eye(3)) / 2
        v = m[:, int(np.argmax(np.diag(m)))]
    else:
        v = np.array((r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]))
    return v / np.linalg.norm(v), angle


def _spin(k: np.ndarray, a: float) -> np.ndarray:
    m = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(a) * m + (1 - math.cos(a)) * (m @ m)


def curve_paths(curves, frame: p3.Frame) -> list:
    return [frame.to3d(sk.points(c)) for c in curves]
