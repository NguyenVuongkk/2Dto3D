"""Điều khiển khung nhìn 3D giống SolidWorks.

  Chuột giữa (kéo)          : xoay mô hình quanh tâm mô hình
  Ctrl + chuột giữa (kéo)   : dịch (pan)
  Shift + chuột giữa (kéo)  : phóng/thu (kéo lên = phóng to)
  Con lăn                   : phóng/thu tại vị trí con trỏ (mặc định giống SolidWorks:
                              lăn ra trước = thu nhỏ, lăn về sau = phóng to; có nút đảo chiều)
  Nhấp đúp chuột giữa / F   : vừa khít mô hình
  Phím mũi tên              : xoay 15° (Shift: 90°); Ctrl + mũi tên: dịch
Mặc định chiếu vuông góc (không phối cảnh); phối cảnh chỉ bật khi người dùng chọn.
Chuột trái dành cho chọn điểm / đo / mặt cắt, không xoay.

Phần tính toán camera là hàm thuần (numpy) để dễ kiểm tra; lớp SWNavigator nối với sự kiện Qt.
"""
from __future__ import annotations

import math

import numpy as np

ROT_DEG_PER_PX = 0.4
WHEEL_STEP = 1.18          # hệ số phóng cho mỗi nấc con lăn
DRAG_ZOOM_PER_PX = 0.008   # Shift + kéo: e^(0.008 * px) cho mỗi px


VIEW_ANGLE = 30.0          # góc mở của camera khi bật phối cảnh (mặc định của VTK)

# hướng nhìn: (vector từ tâm mô hình tới camera, hướng lên trên màn hình)
VIEWS = {
    "TOP": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "BOTTOM": ((0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
    "FRONT": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "BACK": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    "LEFT": ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "RIGHT": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "ISO": ((0.45, -1.0, 1.1), (0.0, 0.0, 1.0)),
}
DEFAULT_VIEW = "TOP"


def set_view(plotter, key: str = DEFAULT_VIEW, zoom: float = 1.3):
    """Quay camera về 1 hướng nhìn trong VIEWS và phóng vừa mô hình (giữ nguyên phép chiếu đang chọn)."""
    vector, up = VIEWS[key]
    cam = plotter.renderer.GetActiveCamera()
    cam.SetViewAngle(VIEW_ANGLE)        # zoom ở chế độ phối cảnh làm hẹp góc mở, không để cộng dồn
    plotter.view_vector(vector, viewup=up)
    plotter.reset_camera()
    cam.Zoom(zoom)
    plotter.render()


def set_perspective(cam, on: bool):
    """Đổi giữa chiếu vuông góc và phối cảnh, giữ nguyên cỡ mô hình trên màn hình."""
    if bool(on) != bool(cam.GetParallelProjection()):
        return                          # đang đúng chế độ rồi
    half = math.tan(math.radians(cam.GetViewAngle()) / 2)
    if on:
        fp = np.array(cam.GetFocalPoint())
        back = _unit(np.array(cam.GetPosition()) - fp)
        cam.SetPosition(*(fp + back * cam.GetParallelScale() / half))
    else:
        cam.SetParallelScale(cam.GetDistance() * half)
    cam.SetParallelProjection(not on)


def _unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def _rot(v, axis, deg):
    """Quay vector v quanh trục (qua gốc) theo quy tắc bàn tay phải (công thức Rodrigues)."""
    k = _unit(axis)
    a = math.radians(deg)
    return v * math.cos(a) + np.cross(k, v) * math.sin(a) + k * np.dot(k, v) * (1 - math.cos(a))


def rotate(pos, fp, up, pivot, dx, dy, deg_per_px=ROT_DEG_PER_PX):
    """Kéo chuột (dx sang phải, dy xuống, đơn vị px) -> (pos, fp, up) mới. Mô hình xoay quanh pivot:
    kéo phải thì mặt gần người xem chạy sang phải, kéo xuống thì mặt trên xoay về phía người xem."""
    pos, fp, up, pivot = (np.asarray(x, float) for x in (pos, fp, up, pivot))
    dop = _unit(fp - pos)
    upn = _unit(up)
    right = _unit(np.cross(dop, upn))
    # camera đi ngược chiều mô hình: azimuth quanh view-up, elevation quanh trục phải
    def turn(p):
        v = p - pivot
        v = _rot(v, upn, -dx * deg_per_px)
        v = _rot(v, right, -dy * deg_per_px)
        return pivot + v
    new_pos, new_fp = turn(pos), turn(fp)
    new_up = _rot(_rot(upn, upn, -dx * deg_per_px), right, -dy * deg_per_px)
    # giữ view-up vuông góc hướng nhìn
    d2 = _unit(new_fp - new_pos)
    new_up = _unit(new_up - d2 * np.dot(new_up, d2))
    return new_pos, new_fp, new_up


def pan(pos, fp, up, dx, dy, dist, view_angle_deg, height_px):
    """Dịch khung nhìn để mô hình bám theo con trỏ. dist = khoảng cách tới mặt phẳng mô hình."""
    pos, fp, up = (np.asarray(x, float) for x in (pos, fp, up))
    dop = _unit(fp - pos)
    upn = _unit(up)
    right = _unit(np.cross(dop, upn))
    per_px = 2 * dist * math.tan(math.radians(view_angle_deg) / 2) / max(height_px, 1)
    move = (-dx * right + dy * upn) * per_px
    return pos + move, fp + move


def zoom_about(pos, fp, point, factor):
    """Phóng to factor lần (>1 = lại gần) sao cho điểm `point` giữ nguyên vị trí trên màn hình."""
    pos, fp, point = (np.asarray(x, float) for x in (pos, fp, point))
    s = 1.0 / factor
    return point + (pos - point) * s, point + (fp - point) * s


def zoom_parallel(pos, fp, point, factor):
    """Như zoom_about cho chiếu vuông góc: camera chỉ trượt ngang, giữ nguyên khoảng cách tới mô hình
    (cỡ hình do parallel scale quyết định, người gọi chia nó cho factor)."""
    pos, fp = np.asarray(pos, float), np.asarray(fp, float)
    _, new_fp = zoom_about(pos, fp, point, factor)
    dop = _unit(fp - pos)
    new_fp = new_fp - dop * np.dot(new_fp - fp, dop)
    return new_fp - (fp - pos), new_fp


def wheel_factor(delta, reverse=False):
    """delta = angleDelta().y() của Qt. Mặc định kiểu SolidWorks: lăn ra trước (delta>0) = thu nhỏ."""
    steps = delta / 120.0
    f = WHEEL_STEP ** (-steps if not reverse else steps)
    return f


# ======================================================================== phần nối Qt / VTK
try:
    from PySide6 import QtCore
except Exception:       # pragma: no cover - cho phép import khi không có Qt
    QtCore = None


class SWNavigator(QtCore.QObject if QtCore else object):
    def __init__(self, plotter, widget, pivot_fn, reverse_fn=lambda: False):
        super().__init__(widget)
        self.plotter, self.widget = plotter, widget
        self.pivot_fn, self.reverse_fn = pivot_fn, reverse_fn
        self._last = None
        self._mode = None
        widget.installEventFilter(self)
        widget.setFocusPolicy(QtCore.Qt.StrongFocus)

    # --- tiện ích camera
    @property
    def cam(self):
        return self.plotter.renderer.GetActiveCamera()

    def _state(self):
        c = self.cam
        return np.array(c.GetPosition()), np.array(c.GetFocalPoint()), np.array(c.GetViewUp())

    def _apply(self, pos, fp, up=None):
        c = self.cam
        c.SetPosition(*pos)
        c.SetFocalPoint(*fp)
        if up is not None:
            c.SetViewUp(*up)
        c.OrthogonalizeViewUp()
        self.plotter.renderer.ResetCameraClippingRange()
        self.plotter.render()

    def _pivot(self):
        p = self.pivot_fn()
        return np.array(p if p is not None else self.cam.GetFocalPoint(), float)

    def _world_under(self, x, y, depth_point):
        """Điểm 3D nằm dưới con trỏ (x, y logic) trên mặt phẳng đi qua depth_point, vuông góc hướng nhìn."""
        ren = self.plotter.renderer
        dpr = self.widget.devicePixelRatioF()
        ren.SetWorldPoint(*depth_point, 1.0)
        ren.WorldToDisplay()
        z = ren.GetDisplayPoint()[2]
        ren.SetDisplayPoint(x * dpr, (self.widget.height() - y) * dpr, z)
        ren.DisplayToWorld()
        w = ren.GetWorldPoint()
        return np.array(w[:3]) / (w[3] if abs(w[3]) > 1e-12 else 1.0)

    # --- thao tác
    def fit(self):
        self.plotter.reset_camera()
        self.cam.Zoom(1.3)
        self.plotter.render()

    def do_rotate(self, dx, dy):
        pos, fp, up = self._state()
        self._apply(*rotate(pos, fp, up, self._pivot(), dx, dy))

    def do_pan(self, dx, dy):
        pos, fp, up = self._state()
        dist = abs(np.dot(self._pivot() - pos, _unit(fp - pos))) or float(np.linalg.norm(fp - pos))
        angle = self.cam.GetViewAngle()
        if self.cam.GetParallelProjection():        # bề cao khung nhìn = 2 x parallel scale, không theo khoảng cách
            dist = self.cam.GetParallelScale() / math.tan(math.radians(angle) / 2)
        npos, nfp = pan(pos, fp, up, dx, dy, dist, angle, self.widget.height())
        self._apply(npos, nfp)

    def do_zoom(self, factor, at=None):
        pos, fp, up = self._state()
        point = self._pivot() if at is None else self._world_under(at[0], at[1], self._pivot())
        if self.cam.GetParallelProjection():
            npos, nfp = zoom_parallel(pos, fp, point, factor)
            self.cam.SetParallelScale(self.cam.GetParallelScale() / factor)
        else:
            npos, nfp = zoom_about(pos, fp, point, factor)
        self._apply(npos, nfp)

    # --- sự kiện Qt
    def eventFilter(self, obj, ev):
        if obj is not self.widget:
            return False
        t, E = ev.type(), QtCore.QEvent.Type
        Q = QtCore.Qt
        if t == E.MouseButtonPress and ev.button() == Q.MiddleButton:
            m = ev.modifiers()
            self._mode = "pan" if m & Q.ControlModifier else "zoom" if m & Q.ShiftModifier else "rot"
            self._last = ev.position()
            self.widget.setCursor(Q.ClosedHandCursor if self._mode != "zoom" else Q.SizeVerCursor)
            return True
        if t == E.MouseMove and self._mode and (ev.buttons() & Q.MiddleButton):
            p = ev.position()
            dx, dy = p.x() - self._last.x(), p.y() - self._last.y()
            self._last = p
            if self._mode == "rot":
                self.do_rotate(dx, dy)
            elif self._mode == "pan":
                self.do_pan(dx, dy)
            else:
                self.do_zoom(math.exp(-dy * DRAG_ZOOM_PER_PX))
            return True
        if t == E.MouseButtonRelease and ev.button() == Q.MiddleButton:
            self._mode = None
            self.widget.unsetCursor()
            return True
        if t == E.MouseButtonDblClick and ev.button() == Q.MiddleButton:
            self.fit()
            return True
        if t == E.Wheel:
            d = ev.angleDelta().y()
            if d:
                self.do_zoom(wheel_factor(d, self.reverse_fn()), at=(ev.position().x(), ev.position().y()))
            return True
        if t == E.KeyPress:
            k, m = ev.key(), ev.modifiers()
            arrows = {Q.Key_Left: (-1, 0), Q.Key_Right: (1, 0), Q.Key_Up: (0, -1), Q.Key_Down: (0, 1)}
            if k in arrows:
                ax, ay = arrows[k]
                if m & Q.ControlModifier:
                    self.do_pan(ax * 30, ay * 30)
                else:
                    step = 90.0 if m & Q.ShiftModifier else 15.0
                    self.do_rotate(ax * step / ROT_DEG_PER_PX, ay * step / ROT_DEG_PER_PX)
                return True
            if k == Q.Key_F:
                self.fit()
                return True
        return False
