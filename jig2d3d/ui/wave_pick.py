"""Bước chọn của cửa sổ Hàn sóng: trên hình 3D của cả bộ, bấm tấm đáy jig → bấm PCB → kéo khung quanh các cửa hàn.

`WavePicker` là thanh hướng dẫn đặt trên khung 3D, dùng chung khung đó với `WaveWindow`: `start` vẽ bộ jig và nhận chuột trái /
phải, `done` phát (jig, tập PCB, các vùng khoanh); chuột giữa và con lăn vẫn của `SWNavigator`.
"""
from __future__ import annotations

import numpy as np
from PySide6 import QtCore, QtWidgets

from ..i18n import tr
from . import theme
from .nav3d import set_view

JIG, PCB, ZONE = range(3)
PART_COLOR, JIG_COLOR, PCB_COLOR, ZONE_COLOR = "#c3c8cf", "#e8b64c", "#2fa84f", "#3b82f6"
TEXTS = ("Bước 1/3: bấm vào TẤM ĐÁY JIG (tấm có cửa hàn).",
         "Bước 2/3: bấm vào PCB. Bấm lại để bỏ, bấm thêm nếu PCB gồm nhiều linh kiện rời.",
         "Bước 3/3: giữ chuột trái kéo khung quanh từng chỗ có cửa hàn (khoanh được nhiều khung).")


class WavePicker(QtWidgets.QWidget):
    done = QtCore.Signal()
    cancelled = QtCore.Signal()

    def __init__(self, parent, plotter):
        super().__init__(parent)
        self.plotter = plotter
        self.scene = None
        self.step = JIG
        self.jig: int | None = None
        self.pcb: set[int] = set()
        self.zones: list[np.ndarray] = []           # mỗi vùng 4 điểm XY, toạ độ của file
        self.actors: list[tuple] = []               # (khối, nét cạnh) của từng linh kiện
        self.hidden: set[int] = set()
        self._ids: dict[str, int] = {}
        self._press = self._drag = None
        self._base = 0.0                            # cao độ đáy jig: khung khoanh nằm trên mặt này

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.lbl_step = QtWidgets.QLabel()
        theme.set_prop(self.lbl_step, role="title")
        self.lbl_step.setWordWrap(True)
        self.lbl_pick = QtWidgets.QLabel()
        self.lbl_pick.setWordWrap(True)
        lay.addWidget(self.lbl_step)
        lay.addWidget(self.lbl_pick)
        row = QtWidgets.QHBoxLayout()
        self.b_next = self._button(row, "Tiếp tục", self.next)
        self.b_skip = self._button(row, "Không có PCB", self.skip_pcb)
        self.b_undo = self._button(row, "Xoá khung vừa khoanh", self.undo_zone)
        self.b_back = self._button(row, "Quay lại bước trước", self.back)
        self.b_show = self._button(row, "Hiện lại linh kiện đã ẩn", self.show_hidden)
        row.addStretch(1)
        self.b_cancel = self._button(row, "Huỷ", self.cancel)
        lay.addLayout(row)
        self.hide()

    def _button(self, row, text, slot):
        b = QtWidgets.QPushButton(tr(text))
        b.clicked.connect(lambda *_: slot())
        row.addWidget(b)
        return b

    # ------------------------------------------------------------------ vào / ra
    def start(self, scene, again: bool = False):
        """Hiện cả bộ và bắt đầu chọn. again: giữ các lựa chọn lần trước, mở ở bước khoanh cửa hàn."""
        from .asm_panel import poly_and_edges
        self.stop()
        if not again:
            self.jig, self.pcb, self.zones = None, set(), []
        self.scene, self.hidden, self.actors, self._ids = scene, set(), [], {}
        pl = self.plotter
        pl.clear_actors()
        for i, p in enumerate(scene.parts):
            mesh, edges = poly_and_edges(*p.mesh())
            a = pl.add_mesh(mesh, color=PART_COLOR, ambient=0.15, render=False, reset_camera=False)
            e = pl.add_mesh(edges, color="#222222", line_width=1, render=False, reset_camera=False,
                            pickable=False) if edges.n_points else None
            self.actors.append((a, e))
            self._ids[a.GetAddressAsString("")] = i
        pl.interactor.installEventFilter(self)
        self.show()
        self._go(ZONE if again else JIG)

    def stop(self):
        """Trả khung 3D cho cửa sổ chính (cửa sổ tự vẽ lại hình của nó)."""
        self.plotter.interactor.removeEventFilter(self)
        self.plotter.interactor.unsetCursor()
        self.actors, self._ids = [], {}
        self._press = self._drag = None
        self.hide()

    @property
    def active(self) -> bool:
        return bool(self.actors)

    def cancel(self):
        self.stop()
        self.cancelled.emit()

    def _go(self, step):
        self.step = step
        if step == ZONE:
            self._base = float(self.scene.parts[self.jig].mesh()[0][:, 2].min())
        self._paint()
        set_view(self.plotter, "BOTTOM" if step == ZONE else "ISO")
        if step == JIG:                             # nhìn chếch từ dưới lên: tấm đáy không bị đồ gá phía trên che
            self.plotter.view_vector((0.45, -1.0, -1.1), viewup=(0, 0, 1))
            self.plotter.render()

    def next(self):
        if self.step == ZONE:
            self.done.emit()
        else:
            self._go(self.step + 1)

    def back(self):
        self._go(self.step - 1)

    def skip_pcb(self):
        self.pcb = set()
        self._go(ZONE)

    # ------------------------------------------------------------------ chọn
    def pick(self, k: int):
        """Người dùng bấm linh kiện thứ k."""
        if self.step == JIG:
            self.jig, self.pcb = k, set()
        elif self.step == PCB and k != self.jig:
            unit = self.scene.unit(k, self.jig)
            self.pcb = self.pcb - unit if k in self.pcb else self.pcb | unit
        self._paint()

    def hide_part(self, k: int):
        """Ẩn linh kiện che khuất; đã biết jig thì ẩn luôn cả cụm (đồ gá ép phía trên) không chứa jig."""
        if self.step != ZONE and k != self.jig:
            self.hidden |= {k} if self.jig is None else self.scene.unit(k, self.jig)
            self._paint()

    def show_hidden(self):
        self.hidden = set()
        self._paint()

    def add_zone(self, a, b):
        """Khung kéo từ điểm a tới điểm b trên màn hình (điểm Qt)."""
        z = self._quad(a, b)
        if z is None:
            self.lbl_pick.setText(tr("Đang nhìn ngang tấm jig nên không khoanh được. Bấm góc nhìn Dưới rồi khoanh lại."))
            return
        self.zones.append(z)
        self._paint()

    def undo_zone(self):
        self.zones = self.zones[:-1]
        self._paint()

    def _paint(self):
        """Màu, ẩn hiện, chữ và nút theo bước hiện tại."""
        for i, (a, e) in enumerate(self.actors):
            mine = i == self.jig or i in self.pcb
            on = mine if self.step == ZONE else i not in self.hidden
            a.prop.color = JIG_COLOR if i == self.jig else PCB_COLOR if i in self.pcb else PART_COLOR
            for x in (a, e):
                if x is not None:
                    x.SetVisibility(on)
        self._draw_zones()
        names = [self.scene.parts[i].name or "?" for i in sorted(self.pcb)]
        jig = "–" if self.jig is None else self.scene.parts[self.jig].name or "?"
        pcb = "–" if not names else names[0] if len(names) == 1 else tr("{a} và {n} linh kiện khác", a=names[0], n=len(names) - 1)
        self.lbl_step.setText(tr(TEXTS[self.step]))
        text = tr("Jig: {j}   |   PCB: {p}   |   Đã khoanh: {n} khung.", j=jig, p=pcb, n=len(self.zones))
        if self.step != ZONE:
            text += "  " + tr("Bị che thì bấm chuột phải vào phần che để ẩn, giữ chuột giữa để xoay.")
        self.lbl_pick.setText(text)
        self.b_next.setText(tr("Xong, đánh giá") if self.step == ZONE else tr("Tiếp tục"))
        self.b_next.setEnabled((self.jig is not None, bool(self.pcb), bool(self.zones))[self.step])
        self.b_skip.setVisible(self.step == PCB)
        self.b_undo.setVisible(self.step == ZONE)
        self.b_undo.setEnabled(bool(self.zones))
        self.b_back.setVisible(self.step != JIG)
        self.b_show.setVisible(bool(self.hidden) and self.step != ZONE)
        self.plotter.interactor.setCursor(QtCore.Qt.CrossCursor if self.step == ZONE else QtCore.Qt.PointingHandCursor)
        self.plotter.render()

    def _draw_zones(self):
        import pyvista as pv
        pl = self.plotter
        drag = [] if self._drag is None else [self._drag]
        rings = [] if self.step != ZONE else self.zones + drag
        if not rings:
            pl.remove_actor("khoanh", render=False)
            return
        m = pv.MultiBlock([pv.lines_from_points(np.column_stack([z, np.full(4, self._base - 0.5)]), close=True) for z in rings]).combine()
        pl.add_mesh(m, name="khoanh", color=ZONE_COLOR, line_width=4, pickable=False, render=False, reset_camera=False)

    # ------------------------------------------------------------------ chuột
    def _part_at(self, pos):
        from vtkmodules.vtkRenderingCore import vtkCellPicker
        w = self.plotter.interactor
        r = w.devicePixelRatioF()
        p = vtkCellPicker()
        p.SetTolerance(0.0005)
        p.Pick(pos.x() * r, (w.height() - pos.y()) * r, 0, self.plotter.renderer)
        a = p.GetActor()
        return None if a is None else self._ids.get(a.GetAddressAsString(""))

    def _on_base(self, x, y):
        """Điểm XY trên mặt đáy jig nằm dưới con trỏ; None = tia nhìn gần song song mặt đáy."""
        w, ren = self.plotter.interactor, self.plotter.renderer
        r = w.devicePixelRatioF()
        ends = []
        for depth in (0.0, 1.0):
            ren.SetDisplayPoint(x * r, (w.height() - y) * r, depth)
            ren.DisplayToWorld()
            q = np.array(ren.GetWorldPoint())
            ends.append(q[:3] / q[3])
        d = ends[1] - ends[0]
        if abs(d[2]) < 0.3 * np.linalg.norm(d):
            return None
        return (ends[0] + d * (self._base - ends[0][2]) / d[2])[:2]

    def _quad(self, a, b):
        pts = [self._on_base(x, y) for x, y in ((a.x(), a.y()), (b.x(), a.y()), (b.x(), b.y()), (a.x(), b.y()))]
        return None if any(p is None for p in pts) else np.array(pts)

    def eventFilter(self, obj, ev):
        E, Q = QtCore.QEvent.Type, QtCore.Qt
        t = ev.type()
        if t in (E.MouseButtonPress, E.MouseButtonDblClick) and ev.button() in (Q.LeftButton, Q.RightButton):
            self._press = (ev.button(), ev.position())
            return True
        if t == E.MouseMove and self._press is not None and ev.buttons() & Q.LeftButton:
            if self.step == ZONE:
                self._drag = self._quad(self._press[1], ev.position())
                self._draw_zones()
                self.plotter.render()
            return True
        if t == E.MouseButtonRelease and self._press is not None and ev.button() == self._press[0]:
            (button, a), b = self._press, ev.position()
            self._press = self._drag = None
            moved = (b - a).manhattanLength() > 6
            if self.step == ZONE:
                if button == Q.LeftButton:
                    if abs(b.x() - a.x()) > 6 and abs(b.y() - a.y()) > 6:
                        self.add_zone(a, b)
                    else:
                        self._paint()                       # bấm nhầm, chưa kéo thành khung
            elif not moved:
                k = self._part_at(b)
                if k is not None:
                    (self.pick if button == Q.LeftButton else self.hide_part)(k)
            return True
        return False
