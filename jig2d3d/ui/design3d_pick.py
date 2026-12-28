"""Chuột ở khung 3D lúc nhập 1 bước (`FeatureMixin` kế thừa `PickMixin`): chọn cạnh / mặt / bước vào hộp đang sáng của bảng thông số,
chọn vùng kín, đặt và dời tâm lỗ, kéo mũi tên. Luật chọn: hộp đang sáng (`panel.active`) nhận những thứ ghi trong `PickBox.takes`."""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
from PySide6 import QtCore, QtGui

from ..core import part3d as p3
from ..core import sketch_geo as sk
from ..core.sketch_geo import SketchError
from ..i18n import tr
from . import design3d_view as dv
from .design3d_drag import Arrow, Dot, Grips, rounded, signed, step_for
from .design3d_panels import fmt

SNAP = 10                                                   # px


class PickMixin:
    @property
    def grips(self) -> Grips:
        if self.__dict__.get("_grips") is None:
            self._grips = Grips(self.view)
        return self._grips

    # ------------------------------------------------------------------ chuột
    def feature_press(self, pos, more: bool):
        if self.grips.press(pos):
            return
        f = self.draft
        if f.kind == p3.HOLE and not f.sketch:
            self._press_hole(pos)
            return
        box = self.panel.boxes.get(self.panel.active)
        what, point = self._aim_pick(pos)
        if what is not None:
            self._take_pick(box, what, point)
        elif f.kind in (p3.EXTRUDE, p3.REVOLVE):
            self._press_region(pos)

    def feature_move(self, pos, held: bool):
        if self.grips.move(pos) or held:
            return
        if self.grips.track(pos):
            self.view.overlay.put("spot", None)
            self._set_hover(None)
            return
        if self.draft.kind == p3.HOLE and not self.draft.sketch:
            self._hover_hole(pos)
            return
        self._set_hover(self._aim_pick(pos)[0])

    def feature_release(self, pos):
        self.grips.release(pos)

    def feature_tree(self, i: str) -> bool:
        """Bấm 1 dòng trên cây lệnh lúc bảng đang mở: bước cần lặp, mặt gốc / mặt tham chiếu, sketch."""
        if self.mode != "feature" or i == self.draft.id:
            return False
        x, box = self.part.get(i), self.panel.boxes.get(self.panel.active)
        if i in p3.BASE or isinstance(x, p3.RefPlane):
            if (i in p3.BASE or i in self.body.refs) and box is not None and "plane" in box.takes:
                self._take_pick(box, ("plane", i))
                return True
            return False
        if isinstance(x, p3.Sketch):
            if self.draft.kind == p3.HOLE:
                return self.panel.set_sketch(i)
            if self.draft.kind in (p3.EXTRUDE, p3.REVOLVE) and i in self.body.sketches:
                self.draft = self.panel.f = replace(self.panel.value(), sketch=i, picks=(), axis=None)
                self.panel.put("sketch", i)
                return True
            return False
        if "seeds" in self.panel.boxes and isinstance(x, p3.Feature) and x in self.shown_items():
            self.panel.set_active("seeds")
            self._take_pick(self.panel.boxes["seeds"], ("step", i))
            return True
        return False

    def feature_menu(self) -> list:
        """Menu chuột phải lúc đang nhập bước."""
        flip = self.panel.flip
        return ["ok", "cancel", *([None, "feature_flip"] if flip is not None and flip.isEnabled() else [])]

    def flip_feature(self):
        if self.mode == "feature" and self.panel.flip is not None and self.panel.flip.isEnabled():
            self.panel.flip.toggle()

    # ------------------------------------------------------------------ dưới con trỏ là gì
    def _aim_pick(self, pos) -> tuple:
        """(thứ hộp đang sáng nhận được dưới con trỏ, điểm 3D trên khối)."""
        box = self.panel.boxes.get(self.panel.active)
        if box is None:
            return None, None
        takes, v = box.takes, self.view
        if "point" in takes and v.view is not None:
            p = self._vertex_at(pos)
            if p is not None:
                return ("point", p), None
        if "edge" in takes:
            e = v.edge_at(pos)
            if e is not None:
                return ("edge", e), None
        hit = v.face_hit(pos)
        if hit is not None:
            f, point = hit
            flat = v.view.planes[f] is not None
            if "step" in takes or (flat and "flat" in takes) or (not flat and "round" in takes and (v.view.rounds[f] or box.name == "edges")):
                return ("face", f), point
        if "plane" in takes:
            p = v.base_at(pos, self.feature_planes())
            if p:
                return ("plane", p), None
        return None, None

    def _vertex_at(self, pos):
        """Đỉnh nhìn thấy được gần con trỏ."""
        pts = np.array([p for _, e in self.view.view.edges for p in (e[0], e[2])]).reshape(-1, 3)
        if not len(pts):
            return None
        d = np.hypot(*(self.view.to_px(pts) - (pos.x(), pos.y())).T)
        for k in np.argsort(d)[:4]:
            if d[k] <= SNAP and self.view._seen(pts[k]):
                return tuple(float(x) for x in pts[k])
        return None

    # ------------------------------------------------------------------ đưa vào hộp
    def _take_pick(self, box, what, point=None):
        kind, v = what
        name, view = box.name, self.view.view
        if name == "edges":
            self._toggle_edges(view.chain(v) if kind == "edge" else view.face_edges[v])
        elif name == "seeds":
            i = v if kind == "step" else getattr(self.face_maker(v, point), "id", None)
            if i is None:
                self.say(tr("Không rõ bước nào tạo ra mặt này, hãy chọn trên cây lệnh."), "warning")
                return
            old = self.panel.f.seeds
            self.panel.put("seeds", tuple(x for x in old if x != i) if i in old else (*old, i))
        elif name == "faces":
            have = self._draft_faces()
            refs = self.panel.f.faces
            if v in have:
                self.panel.put("faces", tuple(r for r, k in zip(refs, have) if k != v))
            else:
                self.panel.put("faces", (*refs, p3.face_ref(*view.planes[v], point, self.body)))
        elif name in ("way0", "way1", "edge"):
            if kind == "face":                              # mặt trụ: lấy trục qua 1 cạnh tròn của nó
                v = next((k for k in view.face_edges[v] if view.circles[k] is not None), None)
                if v is None:
                    self.say(tr("Mặt này không có cạnh tròn để lấy trục, hãy bấm vào 1 cạnh."), "warning")
                    return
            self.panel.put_way(name, self._ref(v))
        elif kind == "point":
            self.panel.put(name, p3.spot(v, self.body))
        else:
            self.panel.put(name, p3.plane_of(self.body, v) if kind == "plane" else p3.link_plane(*view.planes[v], self.body.planes))

    def _ref(self, k: int) -> p3.EdgeRef:
        return p3.edge_ref(self.view.view.edges[k][1], self.body)

    def _toggle_edges(self, ks):
        have = self._draft_edges()
        add = [k for k in ks if k not in have]
        now = have + add if add else [k for k in have if k not in ks]
        self.panel.put("edges", tuple(self._ref(k) for k in now))

    def _press_region(self, pos):
        """Extrude / Revolve: chọn trục xoay, chọn / bỏ vùng kín."""
        f = self.draft
        if f.sketch not in self.body.sketches:
            return
        s, frame = self.body.sketches[f.sketch]
        p = self.view.on_plane(pos, frame)
        if p is None:
            return
        if f.kind == p3.REVOLVE:
            near = [(sk.nearest(c, p)[0], c) for c, _ in s.curves if c[0] == "L"]
            best = min(near, default=(math.inf, None), key=lambda x: x[0])
            if best[0] < self.view.per_px() * dv.EDGE_PX:
                self.panel.set_axis(best[1])
                self._draft_changed()
                return
        picks = p3.profile(s.curves).toggled(f.picks, p)
        if picks != f.picks:
            self.panel.put("picks", picks)

    # ------------------------------------------------------------------ thứ đang chọn (cửa sổ tô màu)
    def feature_marks(self) -> tuple:
        """(số thứ tự mặt, số thứ tự cạnh) của những thứ đang nằm trong các hộp chọn."""
        v, f = self.view.view, self.draft
        if v is None or f is None:
            return [], []
        old = self.__dict__.get("_marked")                  # được hỏi lại mỗi lần rê chuột: chỉ tìm khi bước đang nhập đổi
        if old is None or old[0] is not v or old[1] is not f:
            self._marked = old = v, f, self._find_marks(v, f)
        return old[2]

    def _find_marks(self, v, f) -> tuple:
        faces, edges = [], self._edges_now(f.edges) if isinstance(f, p3.Feature) else []
        if isinstance(f, p3.RefPlane):
            planes, ways = [f.base, *([f.other] if f.kind == "mid" else [])], [f.edge] if f.kind == "angle" else []
        else:
            planes, ways = [f.plane if f.kind != p3.HOLE else None, f.upto if f.end == p3.UPTO else None], f.ways if f.kind in p3.PATTERNS else ()
            faces += [k for k in self._draft_faces() if k is not None]
            if len(v.planes) <= 200:
                for i in f.seeds:
                    faces += self.faces_of(i)
        edges += self._edges_now([w for w in ways if isinstance(w, p3.EdgeRef)])
        for p in planes:
            if isinstance(p, p3.Plane) and p.link[1:] != ("plane",):
                a = p3.resolve(p, self.body.planes)
                faces += [k for k, q in enumerate(v.planes) if q is not None and q[0] @ a.n > 1 - 1e-9 and abs(q[1] - a.d) < 1e-4]
        return faces, edges

    def feature_planes(self) -> set:
        """Các mặt gốc / mặt tham chiếu cần hiện để bấm."""
        box = self.panel.boxes.get(self.panel.active) if self.panel is not None else None
        out = set(p3.BASE) | set(self.body.refs) if box is not None and "plane" in box.takes and not box.texts else set()
        f = self.draft
        for p in (f.base, f.other) if isinstance(f, p3.RefPlane) else (f.plane, f.upto):
            if isinstance(p, p3.Plane) and p.link[1:] == ("plane",):
                out.add(p.link[0])
            elif isinstance(p, p3.Plane) and not p.link and not p.d:
                out |= {k for k, n in p3.BASE.items() if n == p.n}
        return out

    def _edges_now(self, refs) -> list:
        """Số thứ tự (trên khối đang hiện) của các cạnh đã ghi nhớ."""
        if self.view.view is None or not refs:
            return []
        try:
            got = p3.find_edges(self.body.shape, refs, self.body)
        except SketchError:                                 # có cạnh không còn: tìm từng cạnh, bỏ cạnh mất
            got = []
            for r in refs if len(refs) > 1 else ():
                try:
                    got += p3.find_edges(self.body.shape, (r,), self.body)
                except SketchError:
                    pass
        mid = np.array([e[1] for _, e in self.view.view.edges])
        return [k for _, e, _ in got for k in np.flatnonzero(np.abs(mid - e[1]).max(axis=1) < 1e-4).tolist()]

    def _draft_edges(self) -> list:
        return self._edges_now(self.draft.edges)

    def _draft_faces(self) -> list:
        """Số thứ tự mặt ứng với từng FaceRef đang chọn (None = không còn)."""
        v, out = self.view.view, []
        for r in getattr(self.draft, "faces", ()):
            a = p3.resolve(r.plane, self.body.planes)
            hit = v.pick(p3.spot_at(r.at, self.body) + a.n * 0.01, -a.n)
            flat = v.planes[hit[1]] if hit is not None and hit[0] < 0.02 else None
            out.append(hit[1] if flat is not None and flat[0] @ a.n > 1 - 1e-9 else None)
        return out

    # ------------------------------------------------------------------ đặt lỗ
    def _hole_target(self, pos):
        """(mặt đặt, (u, v), tên chỗ bắt) dưới con trỏ; None nếu không phải mặt phẳng."""
        hit = self.view.face_hit(pos)
        if hit is None or self.view.view.planes[hit[0]] is None:
            return None
        plane = p3.link_plane(*self.view.view.planes[hit[0]], self.body.planes)
        frame = p3.resolve(plane, self.body.planes)
        uv, name = self._snap_hole(pos, frame)
        return plane, uv, name, hit[0]

    def _snap_hole(self, pos, frame, skip: int = -1) -> tuple:
        """((u, v), tên) – bắt vào tâm cạnh tròn, đỉnh, trung điểm, gốc; ngang / dọc theo lỗ khác; không thì bắt tròn."""
        v, m = self.view, np.array((pos.x(), pos.y()))
        pts, names = self._snap_points(frame)
        d = np.hypot(*(v.to_px(frame.to3d(pts)) - m).T)
        k = int(np.argmin(np.round(d) - [3.0 * (n == names[0]) for n in names]))
        if d[k] <= SNAP:
            return tuple(float(x) for x in np.round(pts[k], 6) + 0.0), names[k]
        p = v.on_plane(pos, frame) or (0.0, 0.0)
        step = step_for(v.per_px())
        out, name = [rounded(x, step) for x in p], ""
        near = [s for i, s in enumerate(self.draft.spots) if i != skip] + [(0.0, 0.0)]
        for j in (0, 1):                                    # thẳng hàng với lỗ đã đặt hoặc với gốc
            line = min(near, key=lambda s: abs(s[j] - p[j]))
            if abs(line[j] - p[j]) <= 6 * v.per_px():
                out[j], name = float(line[j]), tr("thẳng hàng")
        return tuple(out), name

    def _snap_points(self, frame) -> tuple:
        """(các điểm (u, v) bắt được trên mặt này, tên từng điểm); điểm đầu là gốc."""
        view, key = self.view.view, (tuple(np.round(frame.n, 6)), round(frame.d, 5))
        old = self.__dict__.get("_snaps")
        if old is not None and old[0] is view and old[1] == key:
            return old[2]
        pts, names = [np.zeros(2)], [tr("gốc")]
        for (_, e), c in zip(view.edges, view.circles) if view is not None else ():
            if c is not None:
                if abs(abs(c[1] @ frame.n) - 1) < 1e-6 and abs(c[0] @ frame.n - frame.d) < 1e-4:
                    pts.append(frame.to2d(c[0])[0])
                    names.append(tr("tâm"))
            elif np.abs(np.array(e) @ frame.n - frame.d).max() < 1e-4:
                pts += list(frame.to2d(e))
                names += [tr("đỉnh"), tr("trung điểm"), tr("đỉnh")]
        self._snaps = view, key, (np.array(pts), names)
        return self._snaps[2]

    def _press_hole(self, pos):
        got = self._hole_target(pos)
        if got is None:
            self.say(tr("Bấm lên 1 mặt phẳng của khối để đặt lỗ."), "warning")
            return
        plane, uv, _, _ = got
        f = self.panel.value()
        if f.plane is not None and f.spots:
            a, b = p3.resolve(f.plane, self.body.planes), p3.resolve(plane, self.body.planes)
            if a.n @ b.n < 1 - 1e-9 or abs(a.d - b.d) > 1e-4:
                self.say(tr("Các lỗ của 1 bước nằm trên cùng 1 mặt. Xong bước này rồi thêm bước khác cho mặt kia."), "warning")
                return
            plane = f.plane
        if any(sk.dist(uv, s) < 1e-4 for s in f.spots):
            return
        self.panel.f = replace(f, plane=plane)
        self.panel.put("spots", (*f.spots, uv))

    def _hover_hole(self, pos):
        got = self._hole_target(pos)
        self._set_hover(None if got is None else ("face", got[3]))
        if got is None:
            self.view.overlay.put("spot", None)
            return
        at = p3.resolve(got[0], self.body.planes).to3d(got[1])[0]
        text = f"{fmt(round(got[1][0], 3))}, {fmt(round(got[1][1], 3))}" + (f"  {got[2]}" if got[2] else "")

        def draw(p, view):
            q = view.to_px(at)[0]
            p.setPen(QtGui.QPen(QtGui.QColor(dv.EDGE_HOVER), 2))
            r = max(6.0, self.draft.hole.dia / 2 / view.per_px())
            p.drawEllipse(QtCore.QPointF(*q), min(r, 400.0), min(r, 400.0))
            p.drawLine(QtCore.QPointF(q[0] - 6, q[1]), QtCore.QPointF(q[0] + 6, q[1]))
            p.drawLine(QtCore.QPointF(q[0], q[1] - 6), QtCore.QPointF(q[0], q[1] + 6))
            Grips._label(p, (q[0] + 10, q[1] + 26), text)
        self.view.overlay.put("spot", draw)

    # ------------------------------------------------------------------ mũi tên và chấm
    def _refresh_grips(self):
        """Tay nắm hợp với bước đang nhập (gọi sau mỗi lần xem trước)."""
        f, arrows, dots = self.draft, [], []
        try:
            if isinstance(f, p3.RefPlane):
                arrows = self._plane_arrows(f)
            elif f.kind == p3.EXTRUDE:
                arrows = self._extrude_arrows(f)
            elif f.kind == p3.HOLE:
                arrows, dots = self._hole_grips(f)
            elif f.kind in (p3.LINEAR, p3.CIRCULAR) and not self.panel.problem():
                arrows, dots = self._pattern_grips(f)
        except SketchError:
            pass                                            # còn thiếu thông số: chưa có tay nắm
        self.grips.set(arrows, dots)

    def _ask_number(self, box, title: str):
        """Bấm vào mũi tên: ô nhập số ngay tại con trỏ."""
        return lambda pos: self.popup_number(pos, box.value(), "mm", box.setValue, None, tr(title))

    def _levels(self, frame) -> list:
        """Cao độ các đỉnh của khối so với mặt vẽ, để kéo tới là bắt vào."""
        v = self.view.view
        if v is None or not v.edges:
            return []
        w = np.array([p for _, e in v.edges for p in (e[0], e[2])]) @ frame.n - frame.d
        return [x for x in np.unique(np.round(w, 4)).tolist() if abs(x) > 1e-3][:400]

    def _extrude_arrows(self, f) -> list:
        if f.sketch not in self.body.sketches or f.end not in (p3.BLIND, p3.MID) and f.end2 != p3.BLIND:
            return []
        s, frame = self.body.sketches[f.sketch]
        prof, panel = p3.profile(s.curves), self.panel
        some = prof.chosen(f.picks)
        if not some:
            return []
        at = frame.to3d(np.mean([prof.regions[k].poly.centroid.coords[0] for k in some], axis=0))[0]
        way = (-1 if f.cut else 1) * (-1 if f.flip else 1)
        out, levels = [], self._levels(frame)
        k = 0.5 if f.end == p3.MID else 1.0

        def drag(v):
            v = signed(v, step_for(self.view.per_px()))
            if f.end == p3.BLIND:                           # kéo qua mặt vẽ thì đảo chiều
                flip = (v < 0) != f.cut
                if flip != panel.flip.isChecked():
                    panel.flip.blockSignals(True)
                    panel.flip.setChecked(flip)
                    panel.flip.blockSignals(False)
            self._live(lambda: panel.depth.setValue(abs(v) / k))
        if f.end in (p3.BLIND, p3.MID):
            out.append(Arrow(at, frame.n, way * f.depth * k, drag, self._ask_number(panel.depth, "Chiều sâu"),
                             lambda v: fmt(abs(v) / k) + " mm", levels))
        if f.end2 == p3.BLIND:
            def drag2(v):
                least = step_for(self.view.per_px())
                self._live(lambda: panel.depth2.setValue(max(-v * way, least)))
            out.append(Arrow(at, frame.n, -way * f.depth2, drag2, self._ask_number(panel.depth2, "Chiều sâu"),
                             lambda v: fmt(abs(v)) + " mm", levels))
        return out

    def _hole_grips(self, f) -> tuple:
        frame = p3.ops.hole_frame(f, self.body)
        spots = p3.ops.hole_spots(f, self.body)
        s = 1.0 if f.flip else -1.0
        arrows = []
        if f.end == p3.BLIND and spots:
            def deep(v):
                self._live(lambda: self.panel.depth.setValue(max(v, step_for(self.view.per_px()))))
            arrows.append(Arrow(frame.to3d(spots[0])[0], frame.n * s, f.depth, deep, self._ask_number(self.panel.depth, "Chiều sâu"),
                                lambda v: fmt(v) + " mm", [x * s for x in self._levels(frame) if x * s > 0]))

        def mover(i):
            def go(pos):
                now = list(self.panel.f.spots)
                now[i] = self._snap_hole(pos, frame, i)[0]
                self._live(lambda: self.panel.put("spots", tuple(now)))
            return go
        dots = [Dot(p, drag=None if f.sketch else mover(i)) for i, p in enumerate(frame.to3d(spots))] if spots else []
        return arrows, dots

    def _pattern_grips(self, f) -> tuple:
        c = p3.seed_center(self.shown_items(), f)
        dots = [Dot(m[:3, :3] @ c + m[:3, 3], lambda key=key: self._toggle_skip(key), on=key not in f.skip)
                for key, m in p3.ops.copies(f, self.body)]
        arrows = []
        for k in (0, 1) if f.kind == p3.LINEAR else ():
            if f.ways[k] is None:
                continue
            way, (back, step, _) = p3.ops.way_of(f.ways[k], self.body)[1], self.panel.rows[k]

            def drag(v, back=back, step=step):
                v = signed(v, step_for(self.view.per_px()))
                if (v < 0) != back.isChecked():
                    back.blockSignals(True)
                    back.setChecked(v < 0)
                    back.blockSignals(False)
                self._live(lambda: step.setValue(abs(v)))
            arrows.append(Arrow(c, way, f.steps[k] * (-1 if f.backs[k] else 1), drag, self._ask_number(step, "Khoảng cách"),
                                lambda v: fmt(abs(v)) + " mm"))
        return arrows, dots if len(dots) <= 400 else []

    def _toggle_skip(self, key):
        old = self.panel.f.skip
        self.panel.put("skip", tuple(k for k in old if k != key) if key in old else (*old, key))

    def _plane_arrows(self, f) -> list:
        if f.kind != "offset" or f.base is None:
            return []
        a = p3.resolve(f.base, self.body.planes)
        at = a.o if self.body.box is None else a.to3d(a.to2d(np.mean(self.body.box, axis=0)))[0]
        panel = self.panel

        def drag(v):
            v = signed(v, step_for(self.view.per_px()))
            if (v < 0) != panel.flip.isChecked():
                panel.flip.blockSignals(True)
                panel.flip.setChecked(v < 0)
                panel.flip.blockSignals(False)
            self._live(lambda: panel.size.setValue(abs(v)))
        return [Arrow(at, a.n, -f.dist if f.flip else f.dist, drag, self._ask_number(panel.size, "Khoảng cách"), lambda v: fmt(abs(v)) + " mm",
                      self._levels(a))]
