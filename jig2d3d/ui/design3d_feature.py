"""Phần dựng khối của cửa sổ Thiết kế 3D (`DesignWindow` kế thừa `FeatureMixin`): mở bảng thông số, xem trước, chốt bước."""
from __future__ import annotations

import logging
import math
import os
from dataclasses import replace

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import part3d as p3
from ..core import sketch_geo as sk
from ..core.safe_file import why
from ..core.sketch_geo import SketchError
from ..i18n import tr
from . import busy, theme
from . import design3d_view as dv
from .design3d_cmd import Cmd
from .design3d_panels import FeaturePanel
from .nav3d import VIEWS, set_view

LOG = logging.getLogger("jig2d3d")


def _make(key: str, text: str, tip: str, kind: str, cut: bool = False) -> Cmd:
    return Cmd(key, "d3_" + key, text, tip, lambda w: w.start_feature(kind, cut))


FEATURE_CMDS = (
    _make("extrude", "Extrude", "Đùn biên dạng kín thành khối", p3.EXTRUDE),
    _make("extrude_cut", "Extrude Cut", "Đùn biên dạng kín để cắt khối", p3.EXTRUDE, True),
    _make("revolve", "Revolve", "Xoay biên dạng kín quanh 1 trục thành khối", p3.REVOLVE),
    _make("revolve_cut", "Revolve Cut", "Xoay biên dạng kín quanh 1 trục để cắt khối", p3.REVOLVE, True),
    _make("fillet", "Fillet", "Bo tròn cạnh", p3.FILLET),
    _make("chamfer", "Chamfer", "Vát mép cạnh", p3.CHAMFER),
)
FEATURE_BAR = ("extrude", "revolve", None, "extrude_cut", "revolve_cut", None, "fillet", "chamfer")
FROM_SKETCH = {"extrude", "extrude_cut", "revolve", "revolve_cut"}          # bấm được ngay khi đang vẽ sketch


class FeatureMixin:
    def start_feature(self, kind: str, cut: bool = False):
        if kind in (p3.FILLET, p3.CHAMFER):
            if self.body.shape is None:
                self.say(tr("Chưa có khối để bo / vát."), "warning")
                return
            self._begin(kind, cut, "")
            return
        if self.mode == "sketch":
            self.pending = (kind, cut)
            self.finish_sketch()
            return
        if cut and self.body.shape is None:
            self.say(tr("Chưa có khối để cắt."), "warning")
            return
        chosen = [v for k, v in self.sel if k == "sketch"]
        used = {x.sketch for x in self.part.items if isinstance(x, p3.Feature)}
        free = [x.id for x in self.part.items if isinstance(x, p3.Sketch) and x.id not in used]
        if chosen or (free and self._picked_plane() is None):
            self._begin(kind, cut, (chosen or free)[-1])
        else:
            self._sketch_for((kind, cut))

    def _begin(self, kind: str, cut: bool, sketch: str):
        f = p3.Feature(self.part.new_id(), self.part.new_name(p3.PREFIX[kind, cut]), kind, cut, sketch)
        if kind in (p3.FILLET, p3.CHAMFER):
            ks = {v for k, v in self.sel if k == "edge"}
            for k, v in self.sel:
                if k == "face":
                    ks |= set(self.view.view.face_edges[v])
            f = replace(f, edges=tuple(self._ref(k) for k in sorted(ks)))
        elif cut:
            f = replace(f, flip=self._better_flip(f))
        self._open_feature(f)

    def _better_flip(self, f) -> bool:
        """Chiều cắt mặc định đi vào phía có khối."""
        body = self.part.body()
        if f.kind != p3.EXTRUDE or body.box is None or f.sketch not in body.sketches:
            return False
        frame = body.sketches[f.sketch][1]
        w = p3._corners(body.box) @ frame.n - frame.d
        return float(w.max()) > -float(w.min()) + 1e-6

    def _ref(self, k: int) -> p3.EdgeRef:
        return p3.edge_ref(self.view.view.edges[k][1], self.body.planes)

    def _open_feature(self, f: p3.Feature):
        self.mode, self.draft, self.sel = "feature", f, []
        panel = FeaturePanel(f)
        panel.accepted.connect(self.finish_feature)
        panel.rejected.connect(self.cancel_feature)
        panel.changed.connect(self._draft_changed)
        self._show_panel(panel)
        self.rebuild()
        if f.sketch:
            cam = self.view.plotter.camera                  # vừa rời sketch: nghiêng hình để thấy chiều cao
            d = np.array(cam.position) - np.array(cam.focal_point)
            n = self.body.sketches[f.sketch][1].n if f.sketch in self.body.sketches else None
            self._preview()
            if n is not None and abs(float(d @ n)) > 0.98 * np.linalg.norm(d):
                self._tilt(f)
        else:
            self._preview()
        field = panel.main_field()
        field.setFocus()
        field.selectAll()

    def _tilt(self, f):
        s, frame = self.body.sketches[f.sketch]
        if float(frame.n @ VIEWS["ISO"][0]) > 0.1:
            set_view(self.view.plotter, "ISO", 1.0)
            return
        cam = self.view.plotter.camera
        d = frame.n * 1.0 + frame.x * 0.5 - (frame.y if abs(frame.n[2]) > 0.9 else -frame.y) * 0.7
        cam.position = tuple(np.array(cam.focal_point) + d / np.linalg.norm(d) * cam.distance)
        self.view.render()

    def _draft_changed(self):
        self.draft = self.panel.value()
        self._timer.start()

    def _preview(self):
        """Hình xem trước của bước đang nhập: khối thêm / cắt trong suốt, hoặc các cạnh mới sau khi bo / vát."""
        if self.mode != "feature":
            return
        f, view = self.draft, self.view
        self.panel.error.clear()
        ghost, new = [], []
        try:
            if f.kind in (p3.EXTRUDE, p3.REVOLVE):
                if f.sketch not in self.body.sketches:
                    raise SketchError("Không tìm thấy sketch của bước này.")
                s, frame = self.body.sketches[f.sketch]
                ghost = [p3.tessellate(t) for t in p3.tools(f, s, frame, self.body.box)]
            elif f.edges:
                got = p3.build((*self.shown_items(), f))
                if f.id in got.errors:
                    raise SketchError(got.errors[f.id])
                old = {tuple(np.round(e[1], 3)) for _, e in self.body.view.edges}
                new = [p for p, e in got.view.edges if tuple(np.round(e[1], 3)) not in old]
        except SketchError as e:
            self.panel.error.setText(tr(str(e)))
        except Exception:
            LOG.exception("Lỗi xem trước")
            self.panel.error.setText(tr("Không dựng được khối này (biên dạng quá sát hoặc trùng mép khối có sẵn)."))
        color = dv.CUT if f.cut else dv.ADD
        mesh = None
        if ghost:
            import pyvista as pv
            mesh = pv.merge([pv.PolyData(g.verts, np.column_stack((np.full(len(g.tris), 3), g.tris)).ravel()) for g in ghost])
        view.put("ghost", mesh, color=color, opacity=0.45)
        view.put_lines("ghost_edges", [p for g in ghost for p, _ in g.edges] + new, "#8a5a00" if not f.cut else "#8a1a0a", 2.5)
        self._show_sketches()
        self._paint()
        view.render()

    def _draft_edges(self) -> list:
        """Số thứ tự (trên khối đang hiện) của các cạnh đang chọn trong bước bo / vát."""
        if self.view.view is None:
            return []
        out = []
        for ref in self.draft.edges:
            try:
                m = np.array(p3.find_edges(self.body.shape, (ref,), self.body.planes)[0][1][1])
            except SketchError:
                continue
            out += [k for k, (_, e) in enumerate(self.view.view.edges) if np.abs(np.array(e[1]) - m).max() < 1e-4]
        return out

    def _toggle_edges(self, ks):
        have = self._draft_edges()
        add = [k for k in ks if k not in have]
        now = have + add if add else [k for k in have if k not in ks]
        self.panel.set_edges([self._ref(k) for k in now])
        self._draft_changed()
        self._paint()
        self.view.render()

    def finish_feature(self):
        self._timer.stop()
        f = self.panel.value()
        items = self.shown_items()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            got = p3.build((*items, f))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if f.id in got.errors:                              # giữ bảng mở để sửa số
            self.panel.error.setText(tr(got.errors[f.id]))
            return
        self._leave_feature()
        self.part.put(f)
        self.rebuild()

    def cancel_feature(self):
        self._leave_feature()
        self.rebuild()

    def _leave_feature(self):
        self._timer.stop()
        self.view.put("ghost", None)
        self.view.put("ghost_edges", None)
        self.mode, self.draft = "idle", None
        self._show_panel(None)
        self.say("")

    def feature_press(self, pos, more: bool):
        """Bấm trên hình khi đang nhập Extrude / Revolve: chọn trục xoay, chọn / bỏ vùng kín."""
        s, frame = self.body.sketches[self.draft.sketch]
        p = self.view.on_plane(pos, frame)
        if p is None:
            return
        if self.draft.kind == p3.REVOLVE:
            near = [(sk.nearest(c, p)[0], c) for c, _ in s.curves if c[0] == "L"]
            best = min(near, default=(math.inf, None), key=lambda x: x[0])
            if best[0] < self.view.per_px() * dv.EDGE_PX:
                self.panel.set_axis(best[1])
                self._draft_changed()
                return
        self.panel.set_picks(p3.profile(s.curves).toggled(self.draft.picks, p))
        self._draft_changed()
