"""Mũi tên 2 đầu vẽ đè lên khung 3D: bấm giữ rồi kéo để dời 1 vật (mặt cắt) dọc theo 1 trục toạ độ.

Mũi tên là hình phẳng tính lại theo camera trước mỗi lần vẽ, nên luôn cùng cỡ trên màn hình và không bị khối che."""
from __future__ import annotations

import math

import numpy as np
from PySide6 import QtCore

HALF, HEAD, SHAFT, HUB = 62.0, 20.0, 2.5, 7.0      # nửa chiều dài, đầu mũi tên, nửa bề dày thân, chấm tròn giữa (px)
GRAB = 11.0            # bấm cách thân mũi tên chừng này vẫn ăn (px)
MARGIN = 80.0          # phóng to làm mũi tên ra ngoài khung thì giữ nó cách mép chừng này
END_ON = 0.3           # trục gần như chĩa thẳng vào mắt: hình chiếu ngắn hơn tỉ lệ này thì đổi sang kéo lên / xuống
RED, HOT, RIM = (229, 28, 46), (255, 140, 0), (255, 255, 255)


class DragArrow(QtCore.QObject):
    moved = QtCore.Signal(float)           # toạ độ mới trên trục

    def __init__(self, plotter):
        super().__init__(plotter.interactor)
        import vtkmodules.vtkRenderingOpenGL2  # noqa: F401 (đăng ký mapper 2D)
        from vtkmodules.vtkRenderingCore import vtkActor2D, vtkPolyDataMapper2D
        self.plotter, self.w = plotter, plotter.interactor
        self.axis: int | None = None
        self.point = np.zeros(3)               # điểm đặt mũi tên (toạ độ thật)
        self.hot = False                       # chuột đang ở trên mũi tên
        self._drag = None                      # (chuột lúc bấm, toạ độ lúc bấm, hướng trên màn hình, px mỗi mm)
        self._cursor = None                    # con trỏ của công cụ khác, trả lại khi rời mũi tên
        self._mapper = vtkPolyDataMapper2D()
        self.actor = vtkActor2D()
        self.actor.SetMapper(self._mapper)
        self.actor.VisibilityOff()
        plotter.renderer.AddActor2D(self.actor)
        self._tag = plotter.renderer.AddObserver("StartEvent", lambda *_: self._draw())

    def watch(self):
        """Gọi sau khi mọi công cụ khác đã gắn vào khung 3D: gắn sau cùng thì được xem chuột trước nhất."""
        self.w.installEventFilter(self)

    def show_at(self, axis: int, point):
        self.axis, self.point = axis, np.asarray(point, float)
        self.actor.VisibilityOn()

    def hide(self):
        self.axis = self._drag = None
        self.actor.VisibilityOff()
        self._heat(False)

    # ------------------------------------------------------------------ hình học trên màn hình (px, y hướng lên)
    def _display(self, p) -> np.ndarray:
        ren = self.plotter.renderer
        ren.SetWorldPoint(*p, 1.0)
        ren.WorldToDisplay()
        return np.array(ren.GetDisplayPoint()[:2])

    def layout(self) -> tuple[np.ndarray, np.ndarray, float]:
        """(tâm mũi tên, hướng trên màn hình ứng với chiều tăng của trục, số px mỗi mm khi kéo)."""
        cam = self.plotter.renderer.GetActiveCamera()
        look = np.subtract(cam.GetFocalPoint(), cam.GetPosition())
        look = look / (np.linalg.norm(look) or 1.0)
        up = np.array(cam.GetViewUp(), float)
        c = self._display(self.point)
        full = float(np.linalg.norm(self._display(self.point + up / (np.linalg.norm(up) or 1.0)) - c)) or 1.0
        v = self._display(self.point + np.eye(3)[self.axis]) - c
        size = float(np.linalg.norm(v))
        if size >= END_ON * full:
            u, rate = v / size, size
        else:                                  # nhìn dọc theo trục: kéo lên = đẩy mặt cắt ra xa người xem
            u, rate = np.array((0.0, 1.0 if look[self.axis] >= 0 else -1.0)), full
        area = np.array(self.plotter.renderer.GetSize(), float)
        m = np.minimum(MARGIN * self._dpr(), area / 2)
        return np.clip(c, m, area - m), u, rate

    def _dpr(self) -> float:
        return self.w.devicePixelRatioF()

    def _draw(self):
        if self.axis is None:
            return
        from vtkmodules.util.numpy_support import numpy_to_vtk
        from vtkmodules.vtkCommonCore import vtkPoints
        from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
        c, u, _ = self.layout()
        side, k = np.array((-u[1], u[0])), self._dpr()
        pts, polys, colors = [], vtkCellArray(), []
        ring = [(math.cos(a), math.sin(a)) for a in np.linspace(0, 2 * math.pi, 25)[:-1]]
        for rim, color in ((2.0, RIM), (0.0, HOT if self.hot or self._drag else RED)):      # viền trắng nằm dưới
            tip, base, wide, thick, hub = HALF + 2.2 * rim, HALF - HEAD - rim, HEAD * 0.5 + 1.8 * rim, SHAFT + rim, HUB + rim
            shapes = [[(-base, -thick), (base, -thick), (base, thick), (-base, thick)],
                      [(base, -wide), (tip, 0), (base, wide)], [(-base, wide), (-tip, 0), (-base, -wide)],
                      [(hub * x, hub * y) for x, y in ring]]
            for shape in shapes:
                polys.InsertNextCell(len(shape))
                for a, b in shape:
                    polys.InsertCellPoint(len(pts))
                    pts.append((*(c + (a * u + b * side) * k), 0.0))
                colors.append(color)
        points = vtkPoints()
        points.SetData(numpy_to_vtk(np.array(pts), deep=True))
        data = vtkPolyData()
        data.SetPoints(points)
        data.SetPolys(polys)
        data.GetCellData().SetScalars(numpy_to_vtk(np.array(colors, np.uint8), deep=True))
        self._mapper.SetInputData(data)

    # ------------------------------------------------------------------ chuột
    def _mouse(self, ev) -> np.ndarray:
        p = ev.position()
        return np.array((p.x(), self.w.height() - p.y())) * self._dpr()

    def hit(self, at: np.ndarray) -> bool:
        if self.axis is None:
            return False
        c, u, _ = self.layout()
        d, k = at - c, self._dpr()
        return abs(d @ u) <= (HALF + 6) * k and abs(d @ (-u[1], u[0])) <= GRAB * k

    def _heat(self, on: bool):
        if on == self.hot:
            return
        self.hot = on
        if on:
            self._cursor = self.w.cursor() if self.w.testAttribute(QtCore.Qt.WA_SetCursor) else None
            self.w.setCursor(QtCore.Qt.SizeAllCursor)
        elif self._cursor is not None:
            self.w.setCursor(self._cursor)
        else:
            self.w.unsetCursor()

    def eventFilter(self, obj, ev):
        if self.axis is None or obj is not self.w:
            return False
        t, E, left = ev.type(), QtCore.QEvent.Type, QtCore.Qt.LeftButton
        if t in (E.MouseButtonPress, E.MouseButtonDblClick) and ev.button() == left:
            at = self._mouse(ev)
            if not self.hit(at):
                return False
            _, u, rate = self.layout()
            self._drag = (at, float(self.point[self.axis]), u, rate)
            self._heat(True)
            self.plotter.render()
            return True                        # không để chọn linh kiện / chọn mặt đo
        if t == E.MouseMove and self._drag:
            start, value, u, rate = self._drag
            self.moved.emit(value + float((self._mouse(ev) - start) @ u) / rate)
            return True
        if t == E.MouseMove and not ev.buttons():
            hot = self.hit(self._mouse(ev))
            if hot != self.hot:
                self._heat(hot)
                self.plotter.render()
        elif t == E.Leave and self.hot and not self._drag:
            self._heat(False)
            self.plotter.render()
        elif t == E.MouseButtonRelease and ev.button() == left and self._drag:
            self._drag = None
            self._heat(self.hit(self._mouse(ev)))
            self.plotter.render()
            return True
        return False
