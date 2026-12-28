"""Công cụ "Đo mặt" dùng chung cho các khung xem 3D: bấm 2 mặt, tô màu, vẽ đường kích thước (tính ở core/measure.py)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core.measure import Face, Result, Surfaces, measure
from ..i18n import tr
from . import theme

COLORS = ("#00b0ff", "#ff9100")      # mặt 1, mặt 2
LINE = "#ff1744"
TIP = ("Đo khoảng cách giữa 2 mặt: bấm mặt thứ nhất rồi mặt thứ hai. Bấm tiếp mặt khác để đo lại, "
       "Esc để bỏ mặt đang chọn.")


@dataclass
class Target:
    """1 khối bấm chọn được. verts/tris: lưới gốc (toạ độ riêng của khối); offset: vị trí thật – khác vị trí đang vẽ
    khi bộ lắp ghép đang tách xa; clipped: lưới đang vẽ đã bị mặt cắt cắt bớt nên số thứ tự tam giác không còn khớp."""
    actor: object
    verts: np.ndarray
    tris: np.ndarray
    offset: tuple = (0.0, 0.0, 0.0)
    clipped: bool = False


@dataclass
class Picked:
    key: int               # vị trí trong danh sách targets()
    face: Face             # toạ độ riêng của khối
    at: np.ndarray         # điểm đã bấm, toạ độ riêng của khối


def mm(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".")


def face_name(f: Face) -> str:
    if f.kind == "cylinder":
        # đỉnh lưới lệch cung thật cỡ 0,001 mm: đường kính chỉ ghi 2 số lẻ
        d = f"Ø{round(2 * f.radius, 2):g}" if f.full else f"R{round(f.radius, 2):g}"
        return tr("mặt trụ {d}", d=d)
    return tr("mặt phẳng") if f.kind == "plane" else tr("mặt cong")


def result_text(r: Result, a: Face, b: Face) -> str:
    v = mm(r.value)
    if r.kind == "parallel":
        text = tr("Khoảng cách: {d} mm", d=v) if r.value > 5e-4 else tr("Hai mặt nằm trên cùng một mặt phẳng (0 mm)")
    elif r.kind == "angle":
        text = tr("Hai mặt nghiêng nhau {a}°, chỗ gần nhất: {d} mm", a=mm(r.angle), d=v)
    elif r.kind == "axis_plane":
        text = tr("Tâm tới mặt: {d} mm, khe hở nhỏ nhất: {g} mm", d=v, g=mm(r.gap))
    elif r.kind == "axis_axis":
        text = tr("Tâm tới tâm: {d} mm, khe hở nhỏ nhất: {g} mm", d=v, g=mm(r.gap))
    else:
        text = tr("Chỗ gần nhất: {d} mm", d=v)
    return f"{text}   ({face_name(a)} – {face_name(b)})"


def pick_actor(plotter, actors, x: float, y: float):
    """(vật thể, số tam giác, điểm 3D) nằm dưới chuột trong số `actors`; bấm ra ngoài thì None. x, y: toạ độ chuột
    trong khung hình."""
    from vtkmodules.vtkRenderingCore import vtkCellPicker
    w = plotter.interactor
    dpr = w.devicePixelRatioF()
    picker = vtkCellPicker()
    picker.SetTolerance(0.0005)
    picker.PickFromListOn()
    for a in actors:
        picker.AddPickList(a)
    picker.Pick(x * dpr, (w.height() - y) * dpr, 0, plotter.renderer)
    if picker.GetCellId() < 0 or picker.GetActor() is None:
        return None
    return picker.GetActor(), picker.GetCellId(), np.array(picker.GetPickPosition())


class FaceMeasure(QtCore.QObject):
    """targets(): các khối đang có trong khung hình, thứ tự cố định. `action` để đặt lên thanh nút;
    `label` là dòng kết quả (chỉ hiện khi đang đo), người gọi tự đặt vào bố cục.
    blockers(): vật thể che khối nhưng không đo được (mặt tô kín của mặt cắt): bấm trúng thì bỏ qua, không chọn nhầm mặt
    khuất phía sau."""

    def __init__(self, plotter, targets, blockers=lambda: []):
        super().__init__(plotter.interactor)
        self.plotter, self.targets, self.blockers = plotter, targets, blockers
        self.picks: list[Picked] = []
        self.result: Result | None = None
        self._surfaces: dict[int, Surfaces] = {}       # theo id của lưới: ốc, chốt lặp lại dùng chung 1 lưới
        self._names: list[str] = []
        self._press = None
        self.action = QtGui.QAction(self)
        self.action.setCheckable(True)
        self.action.toggled.connect(self._toggled)
        self.label = QtWidgets.QLabel()
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        theme.set_prop(self.label, role="metric")
        self.label.hide()
        self.retranslate()
        plotter.interactor.installEventFilter(self)

    def retranslate(self):
        self.action.setText(tr("Đo mặt"))
        self.action.setToolTip(tr(TIP))
        self._show_text()

    @property
    def on(self) -> bool:
        return self.action.isChecked()

    def _toggled(self, on: bool):
        self.picks = []
        self.label.setVisible(on)
        if on:
            self.plotter.interactor.setCursor(QtCore.Qt.CrossCursor)
        else:
            self.plotter.interactor.unsetCursor()
        self.refresh()
        self.plotter.render()

    def reset(self):
        """Khối 3D đã thay bằng khối khác: bỏ mặt đang chọn và lưới đã nhớ."""
        self._surfaces.clear()
        self.picks = []
        self.refresh()

    # ------------------------------------------------------------------ chọn mặt
    def eventFilter(self, obj, ev):
        t, E, Q = ev.type(), QtCore.QEvent.Type, QtCore.Qt
        if not self.on:
            return False
        if t in (E.MouseButtonPress, E.MouseButtonDblClick) and ev.button() == Q.LeftButton:
            self._press = ev.position()
        elif t == E.MouseButtonRelease and ev.button() == Q.LeftButton and self._press is not None:
            moved = (ev.position() - self._press).manhattanLength()
            self._press = None
            if moved <= 4:                     # kéo chuột là đang dời mặt cắt, không phải chọn mặt
                self.click(ev.position().x(), ev.position().y())
        elif t == E.KeyPress and ev.key() == Q.Key_Escape and self.picks:
            self.picks = []
            self.refresh()
            self.plotter.render()
            return True
        return False

    def click(self, x: float, y: float):
        """x, y: toạ độ chuột trong khung hình."""
        targets = self.targets()
        shown = {t.actor: k for k, t in enumerate(targets) if t.actor is not None and t.actor.GetVisibility()}
        hit = pick_actor(self.plotter, [*shown, *self.blockers()], x, y)
        key = shown.get(hit[0]) if hit else None
        if key is None:
            return
        t, cell = targets[key], hit[1]
        at = hit[2] - np.array(t.actor.GetPosition())
        if t.clipped:
            import pyvista as pv
            faces = np.hstack([np.full((len(t.tris), 1), 3), t.tris]).ravel()
            cell = int(pv.PolyData(np.asarray(t.verts, float), faces).find_closest_cell(at))
        self.pick(key, cell, at)

    def pick(self, key: int, cell: int, at):
        t = self.targets()[key]
        s = self._surfaces.get(id(t.verts))
        if s is None:
            s = self._surfaces[id(t.verts)] = Surfaces(t.verts, t.tris)
        new = Picked(key, s.face_at(cell), np.asarray(at, float))
        if len(self.picks) == 2:
            self.picks = []
        elif self.picks and self.picks[0].key == key and cell in self.picks[0].face.ids:
            return                             # bấm lại đúng mặt vừa chọn
        self.picks.append(new)
        self.refresh()
        self.plotter.render()

    # ------------------------------------------------------------------ hiển thị
    def refresh(self):
        """Tính lại và vẽ lại theo vị trí hiện tại của các khối (đổi mức tách, ẩn linh kiện…). Không tự render."""
        for n in self._names:
            self.plotter.remove_actor(n, render=False)
        self._names = []
        targets = self.targets() if self.picks else []
        if any(targets[p.key].actor is None or not targets[p.key].actor.GetVisibility() for p in self.picks):
            self.picks = []                    # linh kiện vừa bị ẩn
        if len(self.picks) < 2:
            self.result = None
        drawn = [np.array(targets[p.key].actor.GetPosition()) for p in self.picks]
        for k, p in enumerate(self.picks):
            self._draw_face(k, p.face.pts + drawn[k])
        if len(self.picks) == 2:
            a, b = self.picks
            oa, ob = (np.asarray(targets[p.key].offset, float) for p in self.picks)
            if self.result is None:            # kéo mức tách, đổi màu… gọi liên tục: chỉ tính 1 lần
                self.result = measure(a.face.moved(oa), b.face.moved(ob), a.at + oa)
            r = self.result
            # đang tách xa: 2 đầu đường đo đi theo linh kiện của nó, số đo vẫn là khi lắp khít
            self._draw_line(r.p - oa + drawn[0], r.q - ob + drawn[1], b.at + drawn[1] if r.kind == "parallel" else None)
        self._show_text()

    def _exploded(self) -> bool:
        ts = self.targets()
        d = [np.array(ts[p.key].actor.GetPosition()) - np.asarray(ts[p.key].offset, float) for p in self.picks]
        return len(d) == 2 and not np.allclose(d[0], d[1], atol=1e-6)

    def _show_text(self):
        if self.result is not None:
            text = result_text(self.result, self.picks[0].face, self.picks[1].face)
            if self._exploded():
                text += "   " + tr("Tính theo vị trí lắp khít, không theo mức tách.")
        elif self.picks:
            text = tr("Mặt 1: {name}. Bấm mặt thứ hai.", name=face_name(self.picks[0].face))
        else:
            text = tr("Đo mặt: bấm mặt thứ nhất trên hình 3D.")
        self.label.setText(text)

    def _add(self, name: str, mesh, **kw):
        a = self.plotter.add_mesh(mesh, name=name, pickable=False, render=False, reset_camera=False, lighting=False, **kw)
        m = a.GetMapper()                      # nằm đè lên mặt khối, không bị nhấp nháy lẫn vào
        m.SetResolveCoincidentTopologyToPolygonOffset()
        m.SetRelativeCoincidentTopologyPolygonOffsetParameters(-2, -2)
        self._names.append(name)
        return a

    def _draw_face(self, k: int, pts):
        import pyvista as pv
        n = len(pts)
        faces = np.column_stack([np.full(n, 3), np.arange(3 * n).reshape(-1, 3)]).ravel()
        self._add(f"_face{k}", pv.PolyData(pts.reshape(-1, 3), faces), color=COLORS[k])

    def _draw_line(self, p, q, foot):
        """Đường kích thước p–q luôn nhìn thấy (vẽ đè lên khối); foot: chỗ bấm trên mặt 2, nối bằng nét mảnh."""
        import pyvista as pv
        parts = [("_dim", p, q, 4)] if np.linalg.norm(q - p) > 1e-6 else []
        if foot is not None and np.linalg.norm(foot - q) > 1e-6:
            parts.append(("_dim_ext", q, foot, 1.5))
        for name, a, b, width in parts:
            m = self._add(name, pv.Line(a, b), color=LINE, line_width=width).GetMapper()
            m.SetRelativeCoincidentTopologyLineOffsetParameters(0, -66000)
        self.plotter.add_point_labels(
            np.array([(p + q) / 2]), [mm(self.result.value)], name="_dim_text", always_visible=True, show_points=False,
            justification_horizontal="left", justification_vertical="bottom",      # không che đường kích thước ngắn
            font_size=20, bold=True, text_color="white", shape_color=LINE, shape_opacity=0.9, margin=5, pickable=False,
            render=False, reset_camera=False)
        self._names.append("_dim_text")
