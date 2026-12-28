"""Phần dựng khối của cửa sổ Thiết kế 3D (`DesignWindow` kế thừa `FeatureMixin`): lệnh, mở bảng thông số, xem trước, chốt bước.
Chuột và tay nắm lúc nhập bước ở `design3d_pick.py`, bảng thông số ở `design3d_feature_panel.py`."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import fields, replace

import numpy as np
from PySide6 import QtCore, QtWidgets

from ..core import part3d as p3
from ..core import part3d_hole as ph
from ..core.sketch_geo import SketchError
from ..i18n import tr
from . import design3d_view as dv
from . import theme
from .design3d_cmd import Cmd
from .design3d_feature_panel import make_panel
from .design3d_pick import PickMixin
from .nav3d import VIEWS

LOG = logging.getLogger("jig2d3d")
REFPLANE = "refplane"


def _make(key: str, text: str, tip: str, kind: str, cut: bool = False) -> Cmd:
    return Cmd(key, "d3_" + kind + ("_cut" if cut else ""), text, tip, lambda w: w.start_feature(kind, cut))


FEATURE_CMDS = (
    _make("extrude", "Extrude", "Đùn biên dạng kín thành khối", p3.EXTRUDE),
    _make("extrude_cut", "Extrude Cut", "Đùn biên dạng kín để cắt khối", p3.EXTRUDE, True),
    _make("revolve", "Revolve", "Xoay biên dạng kín quanh 1 trục thành khối", p3.REVOLVE),
    _make("revolve_cut", "Revolve Cut", "Xoay biên dạng kín quanh 1 trục để cắt khối", p3.REVOLVE, True),
    _make("hole", "Hole Wizard", "Khoan lỗ theo cỡ vít: xỏ vít, ren, hốc đầu lục giác, vát đầu chìm, lỗ thẳng", p3.HOLE),
    _make("fillet", "Fillet", "Bo tròn cạnh", p3.FILLET),
    _make("chamfer", "Chamfer", "Vát mép cạnh", p3.CHAMFER),
    _make("pattern_l", "Linear Pattern", "Lặp lại các bước theo 1 hoặc 2 hướng thẳng", p3.LINEAR),
    _make("pattern_c", "Circular Pattern", "Lặp lại các bước quanh 1 trục", p3.CIRCULAR),
    _make("mirror3d", "Mirror", "Lấy đối xứng các bước hoặc cả khối qua 1 mặt", p3.MIRROR),
    _make("shell", "Shell", "Khoét rỗng khối, để lại thành mỏng", p3.SHELL),
    _make("draft", "Draft", "Vát nghiêng các mặt đứng", p3.DRAFT),
    _make("refplane", "Reference Plane", "Tạo mặt tham chiếu: cách mặt 1 khoảng, nghiêng góc, hoặc nằm giữa 2 mặt", REFPLANE),
    Cmd("feature_flip", "d3_flip", "Đảo chiều", "Đảo chiều của bước đang nhập", lambda w: w.flip_feature()),
)
FEATURE_BAR = ("extrude", "revolve", None, "extrude_cut", "hole", "revolve_cut", None, "fillet", "chamfer", None,
               ("pattern_l", "pattern_c", "mirror3d"), ("shell", "draft"), "refplane")
FROM_SKETCH = {"extrude", "extrude_cut", "revolve", "revolve_cut"}          # bấm được ngay khi đang vẽ sketch
# thông số nhớ lại cho lần sau, theo từng lệnh (khoá cài đặt design_last_<lệnh>)
KEEP = {p3.EXTRUDE: ("depth",), p3.FILLET: ("size",), p3.CHAMFER: ("size", "size2", "slope", "two"), p3.HOLE: ("hole", "depth", "end"),
        p3.LINEAR: ("counts", "steps"), p3.CIRCULAR: ("counts",), p3.SHELL: ("size",), p3.DRAFT: ("slope",), REFPLANE: ("dist",)}
FIRST = {p3.SHELL: {"size": 2.0}, p3.DRAFT: {"slope": 3.0}, p3.HOLE: {"hole": ph.standard(ph.CLEAR), "end": p3.THROUGH},
         p3.LINEAR: {"ways": ("X", None)}, p3.CIRCULAR: {"ways": ("Z", None), "counts": (4, 2)}}
HOLE_NAMES = {ph.SIMPLE: "Hole", ph.CLEAR: "{size} Clearance Hole", ph.TAP: "{size} Tapped Hole", ph.CBORE: "{size} Counterbore",
              ph.CSINK: "{size} Countersink"}


def _key(f) -> str:
    return REFPLANE if isinstance(f, p3.RefPlane) else f.kind


class FeatureMixin(PickMixin):
    # ------------------------------------------------------------------ mở lệnh
    def start_feature(self, kind: str, cut: bool = False):
        if self.mode == "feature":
            return
        if kind not in (p3.EXTRUDE, p3.REVOLVE):
            if self.mode == "sketch":
                self.finish_sketch()
                if self.mode != "idle":
                    return
            if self.body.shape is None and kind != REFPLANE:
                self.say(tr("Chưa có khối để bo / vát.") if kind in (p3.FILLET, p3.CHAMFER) else tr("Chưa có khối 3D."), "warning")
                return
            self.pending = None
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
        free = [x.id for x in self.part.active() if isinstance(x, p3.Sketch) and x.id not in used]
        if chosen or (free and self._picked_plane() is None):
            self._begin(kind, cut, (chosen or free)[-1])
        else:
            self._sketch_for((kind, cut))

    def _begin(self, kind: str, cut: bool, sketch: str):
        """Tạo bước mới từ số nhớ lần trước và thứ đang chọn, rồi mở bảng."""
        i = self.part.new_id()
        if kind == REFPLANE:
            f = p3.RefPlane(i, self.part.new_name("Plane"), base=self._picked_plane())
            edge = [v for k, v in self.sel if k == "edge"]
            if edge and f.base is not None:
                f = replace(f, kind="angle", edge=self._ref(edge[0]))
        else:
            f = p3.Feature(i, self.part.new_name(p3.PREFIX[kind, cut]), kind, cut, sketch, **FIRST.get(kind, {}))
        f = replace(f, **self._recall_step(kind))
        faces = [v for k, v in self.sel if k == "face"]
        if kind in (p3.FILLET, p3.CHAMFER):
            view = self.view.view
            ks = {x for k, v in self.sel if k == "edge" for x in view.chain(v)} | {x for v in faces for x in view.face_edges[v]}
            f = replace(f, edges=tuple(self._ref(k) for k in sorted(ks)))
        elif kind == p3.HOLE:
            f = replace(f, sketch=next((v for k, v in self.sel if k == "sketch"), ""), plane=self._picked_plane() if faces else None)
            f = replace(f, flip=self._better_flip(f)) if f.sketch else f
        elif kind in p3.PATTERNS:
            f = replace(f, seeds=self._chosen_steps(), plane=self._picked_plane() if kind == p3.MIRROR and not faces else None)
        elif kind == p3.SHELL:
            f = replace(f, faces=tuple(self._face_ref(v) for v in faces if self.view.view.planes[v] is not None))
        elif kind == p3.DRAFT:
            f = replace(f, plane=self._picked_plane())
        elif cut:
            f = replace(f, flip=self._better_flip(f))
        self._open_feature(f)

    def _chosen_steps(self) -> tuple:
        """Mã các bước đang chọn trên cây hoặc qua mặt của chúng."""
        out = [v if k == "step" else getattr(self.face_maker(v), "id", None) for k, v in self.sel if k in ("step", "face")]
        ok = {x.id for x in self.part.active() if isinstance(x, p3.Feature)}
        return tuple(dict.fromkeys(i for i in out if i in ok))

    def _face_ref(self, k: int) -> p3.FaceRef:
        v = self.view.view
        return p3.face_ref(*v.planes[k], v.verts[v.tris[int(np.flatnonzero(v.owner == k)[0])]].mean(axis=0), self.body)

    def _better_flip(self, f) -> bool:
        """Chiều cắt / khoan mặc định đi vào phía có khối."""
        body = self.part.body()
        if f.kind == p3.REVOLVE or body.box is None or f.sketch not in body.sketches:
            return False
        frame = body.sketches[f.sketch][1]
        w = p3._corners(body.box) @ frame.n - frame.d
        return float(w.max()) > -float(w.min()) + 1e-6

    def _recall_step(self, kind: str) -> dict:
        try:
            d = json.loads(str(self.settings.value("design_last_" + kind, "") or "{}"))
            return {k: p3._tuple(v) for k, v in d.items() if k in KEEP.get(kind, ())}
        except (ValueError, TypeError, KeyError, AttributeError):       # cài đặt hỏng: dùng số mặc định
            return {}

    def _remember_step(self, f):
        keep = KEEP.get(_key(f), ())
        if keep:
            data = {x.name: p3._plain(getattr(f, x.name)) for x in fields(f) if x.name in keep}
            self.settings.setValue("design_last_" + _key(f), json.dumps(data))

    def _open_feature(self, f):
        fresh = self.part.get(f.id) is None
        self.mode, self.draft, self.sel, self.hover = "feature", f, [], None
        panel = make_panel(f, self._step_name, fresh)
        if f.kind == p3.HOLE:
            self.draft = f = panel.f
        panel.accepted.connect(self.finish_feature)
        panel.rejected.connect(self.cancel_feature)
        panel.changed.connect(self._draft_changed)
        self._show_panel(panel)
        self.rebuild()
        if f.kind == p3.HOLE:
            panel.set_sketches([(s.id, s.name) for s, _ in self.body.sketches.values() if any(c[0] == "C" for c, _ in s.curves)])
        self._preview()
        if f.sketch in self.body.sketches:                  # vừa rời sketch: nghiêng hình để thấy chiều cao
            cam = self.view.plotter.camera
            d = np.array(cam.position) - np.array(cam.focal_point)
            frame = self.body.sketches[f.sketch][1]
            if abs(float(d @ frame.n)) > 0.98 * np.linalg.norm(d):
                self._tilt(frame)
        self.say(tr("Enter để nhận, Esc để bỏ."))
        field = panel.main_field()
        if field is not None:
            field.setFocus()
            field.selectAll()

    def _step_name(self, i: str) -> str:
        x = self.part.get(i)
        return x.name if x is not None else "?"

    def _tilt(self, frame):
        if float(frame.n @ VIEWS["ISO"][0]) > 0.1:
            self.view.turn("ISO")
            return
        pos, at, _, scale = self.view.camera()
        d = frame.n * 1.0 + frame.x * 0.5 - (frame.y if abs(frame.n[2]) > 0.9 else -frame.y) * 0.7
        self.view.fly(at + d / np.linalg.norm(d) * np.linalg.norm(pos - at), at, frame.y if abs(frame.n[2]) > 0.9 else (0, 0, 1), scale)

    # ------------------------------------------------------------------ xem trước
    def _draft_changed(self):
        self.draft = self.panel.value()
        self._timer.start(60)

    def _live(self, change):
        """Đổi số lúc đang kéo tay nắm: xem trước ngay; bước nặng thì dồn lại cho đỡ giật."""
        change()
        self.draft = self.panel.value()
        if self.__dict__.get("_cost", 0.0) < 0.03:
            self._timer.stop()
            self._preview()
        else:
            self._refresh_grips()
            self._timer.start(120)

    def _preview(self):
        """Hình xem trước của bước đang nhập: khối thêm / cắt trong suốt, mặt tham chiếu, hoặc các cạnh mới."""
        if self.mode != "feature":
            return
        began = time.perf_counter()
        f, panel = self.draft, self.panel
        ghost, lines, error = {}, {}, ""
        try:
            error = panel.problem()
            if not error:
                ghost, lines = self._shape_of(f)
        except SketchError as e:
            error = str(e)
        except Exception:
            LOG.exception("Lỗi xem trước")
            error = p3.FAIL
        panel.error.setText(tr(error))                      # còn hộp trống thì đây là lời nhắc, chưa phải lỗi
        theme.set_prop(panel.error, tone="muted" if any(not panel.boxes[k].texts for k in panel.flow()) else "error")
        kinds = sorted(ghost or lines, reverse=True)        # thường chỉ thêm hoặc chỉ cắt; lặp nhiều bước thì có cả hai
        for name, cut in zip(("ghost", "ghost2"), [*kinds, None, None]):
            self.view.put(name, ghost.get(cut), color=dv.CUT if cut else dv.ADD, opacity=0.45)
            self.view.put_lines(name + "_edges", lines.get(cut, []), "#8a1a0a" if cut else "#8a5a00", 2.5)
        self.acts["feature_flip"].setEnabled(panel.flip is not None and panel.flip.isEnabled())
        self._refresh_grips()
        self._show_sketches()
        self._paint()
        self.view.render()
        self._cost = time.perf_counter() - began

    def _shape_of(self, f) -> tuple[dict, dict]:
        """({cắt?: lưới}, {cắt?: các nét}) để vẽ xem trước."""
        import pyvista as pv
        items = self.shown_items()
        if isinstance(f, p3.RefPlane) or f.kind in (p3.FILLET, p3.CHAMFER, p3.SHELL, p3.DRAFT):
            if f.kind in (p3.FILLET, p3.CHAMFER) and not f.edges:
                return {}, {}                               # mới mở lệnh, chưa chọn gì: chưa phải lỗi
            got = p3.build((*items, f))
            if f.id in got.errors:
                raise SketchError(got.errors[f.id])
            if isinstance(f, p3.RefPlane):
                a, r = got.refs[f.id], self.view.reach
                p = np.array(((-r, -r), (r, r))) if self.body.box is None else a.to2d(p3._corners(self.body.box))
                (x0, y0), (x1, y1) = p.min(axis=0) - r / 12, p.max(axis=0) + r / 12     # vừa trùm khối
                q = a.to3d([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
                return {False: pv.PolyData(q, [4, 0, 1, 2, 3])}, {False: [np.vstack((q, q[:1]))]}
            old = {tuple(np.round(e[1], 3)) for _, e in self.body.view.edges}
            return {}, {False: [p for p, e in got.view.edges if tuple(np.round(e[1], 3)) not in old]}
        if f.kind == p3.HOLE and not f.sketch and not f.spots:
            return {}, {}
        mesh, lines = {}, {}
        views = p3.ghosts(items, f)
        for cut in {c for _, c in views}:
            some, at, tris = [v for v, c in views if c == cut], 0, []
            for v in some:
                tris.append(v.tris + at)
                at += len(v.verts)
            t = np.vstack(tris)
            mesh[cut] = pv.PolyData(np.vstack([v.verts for v in some]), np.column_stack((np.full(len(t), 3), t)).ravel())
            lines[cut] = [p for v in some for p, _ in v.edges]
        return mesh, lines

    # ------------------------------------------------------------------ chốt
    def finish_feature(self):
        self._timer.stop()
        f = self.panel.value()
        lack = self.panel.problem()
        if lack:
            self._refuse(lack)
            return
        items = self.shown_items()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            got = p3.build((*items, f))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if f.id in got.errors:                              # giữ bảng mở để sửa số
            self._refuse(got.errors[f.id])
            return
        if self.part.get(f.id) is None:
            self._remember_step(f)
            if f.kind == p3.HOLE:
                f = replace(f, name=self.part.new_name(HOLE_NAMES[f.hole.kind].format(size=f.hole.size)))
        self._leave_feature()
        self.part.put(f)
        self.rebuild()

    def _refuse(self, text: str):
        self.panel.error.setText(tr(text))
        theme.set_prop(self.panel.error, tone="error")
        self.scroll.ensureWidgetVisible(self.panel.error)

    def cancel_feature(self):
        self._leave_feature()
        self.rebuild()

    def _leave_feature(self):
        self._timer.stop()
        for name in ("ghost", "ghost_edges", "ghost2", "ghost2_edges"):
            self.view.put(name, None)
        self.grips.clear()
        self.view.overlay.put("spot", None)
        self.mode, self.draft = "idle", None
        self._show_panel(None)
        self.say("")
