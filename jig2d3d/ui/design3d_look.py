"""Phần xem của cửa sổ Thiết kế 3D (`DesignWindow` kế thừa `LookMixin`): thanh nổi giữa mép trên, kiểu hiển thị, mặt cắt, đo, khối lượng."""
from __future__ import annotations

import time

import numpy as np
from PySide6 import QtCore, QtWidgets

from ..core import part3d as p3
from ..core import sketch_geo as sk
from ..core.materials import DENSITY_MAP, default_name, density_of, material_label
from ..core.measure import Surfaces, measure
from ..core.solid import mass_g
from ..i18n import tr
from . import design3d_view as dv
from . import theme
from .design3d_bars import Corner, HeadsUp, Strip
from .design3d_cmd import HEADS_UP
from .design3d_panels import fmt
from .icons import load_icon
from .measure_tool import FaceMeasure, Target, face_name, mm, result_text
from .section_tool import AXES, SectionTool

CAP = "#86a9d1"                                             # màu tô chỗ bị mặt cắt đi qua


class BodySection(SectionTool):
    """Mặt cắt của khung lắp ghép dùng cho 1 khối duy nhất, khối được dựng lại liên tục."""

    def __init__(self, view):
        self.view = view
        super().__init__(view.plotter, self._items)
        for act, name in zip(self.actions, AXES):
            act.setIcon(load_icon("d3_section", size=24))
            act.setData("d3_section")

    def _items(self):
        body, edge = self.view.body_actors
        return [(self.view.mesh, body or edge, edge or body, CAP, True)] if self.view.mesh is not None else []

    def reset(self):
        """Khối (hoặc kiểu hiển thị) vừa đổi: actor là cái mới nên phải gắn lại mặt cắt."""
        self._clipped = False
        self._cuts, self._welded = {}, {}
        if self.axis is not None and self.view.mesh is None:
            self.actions[self.axis].setChecked(False)
        else:
            self.refresh()

    def kept(self):
        """(pháp tuyến, d) của nửa giữ lại; None = không cắt."""
        if self.axis is None:
            return None
        s = -1.0 if self.keep_low else 1.0
        return np.eye(3)[self.axis] * s, self.at * s


def mass_props(shape) -> tuple:
    """(thể tích mm³, trọng tâm, diện tích bề mặt mm²)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    from ..core.step import _fn
    v, a = GProp_GProps(), GProp_GProps()
    _fn(BRepGProp, "VolumeProperties")(shape, v)
    _fn(BRepGProp, "SurfaceProperties")(shape, a)
    c = v.CentreOfMass()
    return v.Mass(), (c.X(), c.Y(), c.Z()), a.Mass()


class MassDialog(QtWidgets.QDialog):
    """Mass Properties: chọn vật liệu (nhớ cho lần sau), chép được kết quả."""

    def __init__(self, host, body):
        super().__init__(host)
        self.settings = host.settings
        self.setWindowTitle("Mass Properties")
        self.volume, self.centre, self.area = mass_props(body.shape)
        self.box = body.box
        v = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.pick = QtWidgets.QComboBox()
        for name in DENSITY_MAP:
            self.pick.addItem(material_label(name), name)
        self.pick.setCurrentIndex(max(0, self.pick.findData(str(self.settings.value("design_material", "") or default_name()))))
        self.pick.currentIndexChanged.connect(self._show)
        form.addRow(tr("Vật liệu"), self.pick)
        v.addLayout(form)
        self.text = QtWidgets.QLabel()
        self.text.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.text.setMinimumWidth(330)
        v.addWidget(self.text)
        B = QtWidgets.QDialogButtonBox
        buttons = B()
        copy = buttons.addButton(tr("Chép kết quả"), B.ActionRole)
        copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(self.plain))
        buttons.addButton(tr("Đóng"), B.RejectRole)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        self._show()

    def _show(self):
        name = self.pick.currentData()
        self.settings.setValue("design_material", name)
        rho = density_of(name)
        self.mass = mass_g(self.volume, rho)
        r = lambda x, n: fmt(round(x, n))  # noqa: E731
        size = " × ".join(r(b - a, 3) for a, b in zip(*self.box))
        mass = f"{r(self.mass, 2)} g" if self.mass < 1000 else f"{r(self.mass / 1000, 4)} kg"
        rows = ((tr("Khối lượng"), mass), (tr("Khối lượng riêng"), f"{fmt(rho)} g/cm³"), (tr("Thể tích"), f"{r(self.volume, 2)} mm³"),
                (tr("Diện tích bề mặt"), f"{r(self.area, 2)} mm²"), (tr("Kích thước bao"), size + " mm"),
                (tr("Trọng tâm"), "   ".join(f"{a} {r(c, 3)}" for a, c in zip("XYZ", self.centre))))
        self.plain = "\n".join(f"{a}: {b}" for a, b in rows)
        self.text.setText("<table cellspacing='0' cellpadding='4'>" + "".join(
            f"<tr><td style='color:{theme.TEXT_MUTED}'>{a}</td><td><b>{b.replace('   ', '&nbsp;' * 3)}</b></td></tr>"
            for a, b in rows) + "</table>")


class LookMixin:
    def _make_tools(self):
        """Mặt cắt và Đo: tạo trước thanh lệnh vì chúng tự có QAction."""
        self.section = BodySection(self.view)
        self.section.changed.connect(self._section_changed)
        self.ruler = FaceMeasure(self.view.plotter, self._ruler_targets, lambda: [self.section.cap] if self.section.cap else [])
        self.ruler.action.setIcon(load_icon("d3_measure", size=24))
        self.ruler.action.setData("d3_measure")
        self.ruler.action.toggled.connect(lambda _: self.place_floats())
        self.section.arrow.watch()

    def _make_floats(self):
        c = self.view.canvas
        self.heads = HeadsUp(c, HEADS_UP, self.acts)
        self.strip = Strip(c, self.section.row, self.ruler.label)
        self.corner = Corner(c, self.confirm, self.discard)
        self.heads.show()

    def place_floats(self):
        self.heads.place()
        self.strip.place(self.heads.y() + self.heads.height() + 5)
        self.corner.place(self.mode)

    # --- hướng nhìn, kiểu hiển thị
    def camera_moving(self, wheel: bool):
        """Sắp xoay / phóng bằng chuột: nhớ góc nhìn cũ (lăn liên tiếp chỉ nhớ 1 lần)."""
        now = time.monotonic()
        if not wheel or now - self._wheel > 0.8:
            self.view.remember()
        if wheel:
            self._wheel = now
        self.hide_floats()

    def view_settled(self):
        """Camera vừa bay tới nơi: nét đứt của sketch chia theo cỡ phóng mới."""
        if self.mode == "sketch":
            self._draw_sketch()
            self.view.render()

    def set_style(self, style: str):
        self.view.style = style
        self.settings.setValue("design_style", style)
        self.view.dress()
        self.section.reset()
        self.view.set_clip(self.section.kept())
        self._paint()
        self._sync_checks()
        self.view.render()

    def toggle_persp(self):
        self.view.set_persp(self.acts["persp"].isChecked())

    def toggle_show(self, what: str):
        if what == "planes":
            self.planes_on = set() if self._planes_shown() & set(p3.BASE) else set(p3.BASE)
            self.sel = [s for s in self.sel if s[0] != "plane"]
        else:
            on = self.shows[what] = not self.shows[what]
            self.settings.setValue("design_show_" + what, int(on))
        self.view.draw_axes(self.shows["origin"])
        self._show_sketches()
        self._paint()
        self._sync_checks()
        self.view.render()

    def start_zoom_area(self):
        self.hide_floats()
        self.view.zooming = True
        self.say(tr("Kéo 1 khung chữ nhật quanh chỗ cần phóng to (Esc để thôi)."))
        self._set_cursor()

    def end_zoom_area(self):
        self.view.end_zoom()
        self.say("")
        self._set_cursor()

    # --- mặt cắt
    def _section_changed(self):
        self._apply_section()
        self.place_floats()
        self.view.render()

    def _apply_section(self):
        self.section.refresh()
        self.view.set_clip(self.section.kept())

    # --- đo
    def _ruler_targets(self):
        v = self.view
        return [Target(v.body_actors[0], v.view.verts, v.view.tris)] if v.view is not None else []

    # --- khối lượng
    def show_mass(self):
        if self.body.shape is None:
            self.say(tr("Chưa có khối 3D."), "warning")
            return
        dlg = MassDialog(self, self.body)
        dlg.exec()
        dlg.deleteLater()

    # --- dòng số đo ở góc dưới
    def _face_of(self, k: int):
        """Mặt thứ k của khối dưới dạng `core.measure.Face`."""
        if self._surfaces is None or self._surfaces[0] is not self.view.view:
            v = self.view.view
            self._surfaces = v, Surfaces(v.verts, v.tris)
        return self._surfaces[1].face_at(int(np.flatnonzero(self.view.view.owner == k)[0]))

    def _edge_info(self, k: int) -> tuple:
        """(chữ, hướng nếu là cạnh thẳng, điểm trên cạnh)."""
        path, _ = self.view.view.edges[k]
        path = np.asarray(path)
        long = float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum())
        if len(path) == 2:
            return tr("Cạnh dài {n} mm", n=fmt(round(long, 3))), (path[1] - path[0]) / max(long, 1e-12), path[0]
        got = dv.circle_of(path)
        if got is None:
            return tr("Cạnh dài {n} mm", n=fmt(round(long, 2))), None, path[0]
        r = got[1]
        full = np.linalg.norm(path[0] - path[-1]) < 1e-6
        at = "  ".join(f"{a} {fmt(round(c, 3))}" for a, c in zip("XYZ", got[0]))
        return (f"Ø{fmt(round(2 * r, 2))}" if full else f"R{fmt(round(r, 2))}") + "   " + tr("tâm {p}", p=at), None, got[0]

    def _selection_text(self) -> str:
        """Số đo của thứ đang chọn, như góc dưới của SolidWorks: 1 cạnh / 1 mặt, hoặc khoảng cách giữa 2 thứ."""
        kinds = [k for k, _ in self.sel]
        if kinds == ["edge"]:
            return self._edge_info(self.sel[0][1])[0]
        if kinds == ["face"]:
            f = self._face_of(self.sel[0][1])
            p = f.pts
            area = float(np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1).sum()) / 2
            return tr("{name}, diện tích {a} mm²", name=face_name(f), a=fmt(round(area, 2)))
        if kinds == ["face", "face"]:
            a, b = (self._face_of(v) for _, v in self.sel)
            return result_text(measure(a, b), a, b)
        if kinds == ["edge", "edge"]:
            (ta, u, p), (tb, v, q) = (self._edge_info(k) for _, k in self.sel)
            if u is not None and v is not None:
                c = min(abs(float(u @ v)), 1.0)
                if c > 0.9999995:
                    return tr("Khoảng cách: {d} mm", d=mm(float(np.linalg.norm((q - p) - u * float((q - p) @ u)))))
                return tr("Góc giữa 2 cạnh: {a}°", a=mm(float(np.degrees(np.arccos(c)))))
            if u is None and v is None:
                return tr("Tâm tới tâm: {d} mm", d=mm(float(np.linalg.norm(q - p))))
        return ""

    def _report(self):
        """Góc dưới bên phải: số đo của thứ đang chọn, không thì kích thước khối."""
        text = self._selection_text() if self.view.view is not None else ""
        if not text and self.body.box is not None:
            x, y, z = (fmt(round(b - a, 3)) for a, b in zip(*self.body.box))
            text = tr("Khối {x} × {y} × {z} mm, thể tích {v} cm³", x=x, y=y, z=z, v=fmt(round(self.body.volume / 1000, 3)))
        self.where.setText(text)

    # --- quay hình vuông góc với mặt
    def normal_to(self, flip: bool = False):
        """Nhìn vuông góc vào sketch đang vẽ, mặt đang chọn hoặc sketch của bước đang nhập; flip: đang nhìn thẳng rồi thì lật ra mặt sau."""
        pts = []
        if self.mode == "sketch":
            frame = self.frame
            pts = [q for c, _ in self.sketch.curves for q in sk.bbox([c])] + [r.pos for r in self.sketch.rules if r.pos]
        else:
            plane = self._picked_plane()
            chosen = [v for k, v in self.sel if k == "sketch"]
            if self.mode == "feature" and self.draft.kind in (p3.EXTRUDE, p3.REVOLVE) and self.draft.sketch in self.body.sketches:
                chosen = [self.draft.sketch]
            if plane is not None:
                frame = p3.resolve(plane, self.body.planes)
            elif chosen:
                s, frame = self.body.sketches[chosen[-1]]
                pts = [q for c, _ in s.curves for q in sk.bbox([c])]
            else:
                self.say(tr("Chọn 1 mặt phẳng trước."), "warning")
                return
        if self.body.box is not None:
            pts += list(frame.to2d(p3._corners(self.body.box)))
        box = (np.min([*pts, (0, 0)], axis=0), np.max([*pts, (0, 0)], axis=0)) if pts else None
        self.view.look(frame, box, back=flip and self.view.looks_at(frame) == 1)
        if self.mode == "sketch":
            self._draw_sketch()
            self.view.render()
