"""Các phép sửa nét trong cửa sổ Thiết kế 3D: Trim, Extend, Sketch Fillet / Chamfer, Offset, Mirror, Pattern, Move / Copy / Rotate /
Scale, Convert Entities. `SketchMixin` kế thừa `OpsMixin`; hình học ở `core/sketch_edit.py`, `core/sketch_convert.py`.

Nhóm `PICK_FIRST` cần có nét đang chọn: chưa chọn gì thì công cụ cho chọn trước (Enter để xong), rồi mới tới bước đặt điểm / nhập số.
"""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from ..core import sketch_convert as sc
from ..core import sketch_edit as se
from ..core import sketch_geo as sk
from ..core import sketch_rules as sr
from ..core.sketch_geo import SketchError
from ..i18n import tr
from . import design3d_sketch_tools as st
from . import design3d_view as dv

PICK_FIRST = {"mirror", "linear", "circular", "move", "copy", "rotate", "scale"}
BY_NUMBER = {"linear", "circular"}                          # nhập số ở bảng trái rồi Enter, không cần bấm điểm
MANY = 40                                                   # quá số nét này thì không tự gắn quan hệ cho bản sao


class OpsMixin:
    # --- ghi kết quả
    def _swap_geo(self, geo, extra=(), rules=None):
        """Thay hình sau 1 phép sửa: giữ cờ nét phụ, giữ ràng buộc còn đúng, thêm quan hệ `extra` nếu hợp."""
        geo, have = tuple(geo), self.sketch.rules
        if rules is None:
            rules = have and sr.carry(self.geo, geo, have)
        lost = sum(r.kind in sr.DIMS for r in have) - sum(r.kind in sr.DIMS for r in rules)
        self.set_curves(st.flags(self.sketch.curves, geo), rules=self.safe_rules(geo, rules, extra))
        if lost > 0:
            self.say(tr("Đã bỏ {n} kích thước không còn đúng với hình mới.", n=lost), "warning")

    def safe_rules(self, geo, rules, extra) -> tuple:
        """rules + những quan hệ trong extra mà không làm thừa / mâu thuẫn và không làm hình xê dịch."""
        def ok(rs):
            try:
                got = sr.solve(geo, rs)
            except SketchError:
                return False
            return all(a == b or max(abs(x - y) for x, y in zip(st.nums(a), st.nums(b))) < 1e-4 for a, b in zip(geo, got))
        rules, extra = tuple(rules), [r for r in extra if r not in rules]
        extra = [r for r in extra if r.kind not in sr.DIMS or not sr.redundant(geo, (*rules, *(x for x in extra if x is not r)), r)]
        if not extra or ok((*rules, *extra)):
            return (*rules, *extra)
        if len(extra) <= MANY:
            for r in extra:
                if ok((*rules, r)):
                    rules = (*rules, r)
        return rules

    # --- Trim / Extend
    def _near(self, box, but: int) -> list:
        """Các nét có hộp bao chạm hộp box = (x0, y0, x1, y1), trừ nét `but`."""
        b, e = self._boxes, 1e-3
        on = (b[:, 0] <= box[2] + e) & (b[:, 2] >= box[0] - e) & (b[:, 1] <= box[3] + e) & (b[:, 3] >= box[1] - e)
        return [self.geo[k] for k in np.flatnonzero(on) if k != but]

    def _trimmed(self, i: int, p) -> list:
        left = sk.trim(self.geo[i], p, self._near(self._boxes[i], i))
        return [y for x in left for y in sk.split(x)]

    def trim_at(self, i: int, p, keep: bool = False):
        """Bỏ khúc của nét i chứa điểm p, tới 2 chỗ giao gần nhất."""
        c, new = self.sketch.curves, self._trimmed(i, p)
        self.set_curves((*c[:i], *((y, c[i][1]) for y in new), *c[i + 1:]), keep=keep)

    def _sweep(self, p):
        """Power Trim: cắt mọi khúc nét mà vệt chuột vừa quét qua."""
        a, self._swept = self._swept, p
        for _ in range(20):                                 # mỗi vòng cắt 1 khúc, hình đổi nên tìm lại
            if sk.dist(a, p) < 1e-9 or not self.geo:
                return
            path = ("L", a, p)
            lo, hi = np.minimum(a, p), np.maximum(a, p)
            b = self._boxes
            on = np.flatnonzero((b[:, 0] <= hi[0]) & (b[:, 2] >= lo[0]) & (b[:, 1] <= hi[1]) & (b[:, 3] >= lo[1]))
            hit = next(((int(k), q) for k in on for q in sk.meet(path, self.geo[k])), None)
            if hit is None:
                return
            self.trim_at(*hit, keep=True)

    def _extended(self, i: int, p):
        try:
            return se.extend(self.geo, i, p)
        except SketchError as e:
            return str(e)

    # --- Sketch Fillet / Chamfer
    def _corner_at(self, pos):
        """Góc (chỗ 2 nét nối nhau) gần con trỏ nhất."""
        p = self.view.on_plane(pos, self.frame)
        if p is None or not len(self._end_xy):
            return None
        d = np.hypot(*(self._end_xy - p).T)
        for k in np.argsort(d)[:4]:
            if d[k] > self.view.per_px() * 22:
                return None
            q = self._end_xy[k]
            if (np.hypot(*(self._end_xy - q).T) < 1e-4).sum() == 2:
                return sk.P(*q)
        return None

    def _cornered(self, p):
        """Hình sau khi bo / vát góc p; không được thì trả lời báo lỗi."""
        try:
            return se.fillet_corner(self.geo, p, self.opt.radius) if self.tool == "fillet" else \
                se.chamfer_corner(self.geo, p, self.opt.chamfer)
        except SketchError as e:
            return str(e)

    def _cut_corner(self, p):
        got = self._cornered(p)
        if isinstance(got, str):
            self.say(tr(got), "warning")
            return
        extra, n = [], len(self.geo)
        if self.sketch.rules and len(got) == n + 1:
            extra = list(sr.auto(got, [n]))
            c, gap = got[n], 34 * self.view.per_px()
            if c[0] == "A":
                extra.append(sr.Rule("RAD", ((n, ""),), c[2], sk.polar(c[1], c[2] + 1.7 * gap, c[3] + c[4] / 2)))
            else:                                           # vát: ghi 2 cạnh vát, đặt chữ phía ngoài góc
                w, m = sk.sub(p, sk.at(c, 0.5)), sk.at(c, 0.5)
                out = [math.copysign(gap, x) for x in w]
                for k, kind in enumerate(("DX", "DY")):
                    if abs(c[1][k] - c[2][k]) > 1e-6:
                        extra.append(sr.Rule(kind, ((n, "s"), (n, "e")), abs(c[1][k] - c[2][k]),
                                             (m[0], p[1] + out[1]) if k == 0 else (p[0] + out[0], m[1])))
        self.say("")
        self._swap_geo(got, extra)

    # --- Offset
    def _offset_gap(self, p) -> float:
        return min((sk.nearest(self.geo[i], p)[0] for i in self.chosen), default=0.0)

    def _offset_new(self, d: float, p) -> list:
        if not self.chosen or d < 1e-6 or p is None:
            return []
        return list(se.offset(self.geo, sorted(self.chosen), d, p, self.opt.both))

    def _place_offset(self, d: float, p):
        try:
            new = self._offset_new(d, p)
        except SketchError as e:
            self.say(tr(str(e)), "warning")
            return
        if new:
            self.say("")
            self.chosen = set()
            self.set_curves((*self.sketch.curves, *((c, False) for c in new)))

    # --- Mirror, Pattern, Move, Copy, Rotate, Scale
    def _op_values(self, p) -> list:
        """Số đang hiện cạnh con trỏ của phép sửa."""
        if not self.pts or p is None:
            return []
        a = self.pts[0]
        if self.tool in ("move", "copy"):
            return [p[0] - a[0], p[1] - a[1]]
        if self.tool == "rotate":
            return [math.degrees(sk.angle(a, p))]
        if self.tool == "scale":
            lo, hi = sk.bbox([self.geo[i] for i in self.chosen])
            far = max(sk.dist(a, q) for q in (lo, hi, (lo[0], hi[1]), (hi[0], lo[1])))
            return [round(sk.dist(a, p) / max(far, 1e-9), 3)]
        return []

    def _op_geo(self, v: list):
        """(nét của cả sketch sau phép sửa, là bản sao thêm vào cuối?)."""
        ids, g, t = sorted(self.chosen), self.geo, self.tool
        if t == "move":
            return se.transform_ids(g, ids, move=(v[0], v[1])), False
        if t == "copy":
            return (*g, *se.linear_copy(g, ids, (v[0], v[1]), 2)), True
        if t == "rotate":
            return se.transform_ids(g, ids, rotate=v[0], about=self.pts[0]), False
        if t == "scale":
            if v[0] <= 1e-6:
                raise SketchError("Tỉ lệ phải lớn hơn 0.")
            return se.transform_ids(g, ids, scale=v[0], about=self.pts[0]), False
        o = self.opt
        if t == "linear":
            return (*g, *se.linear_copy(g, ids, (o.dx, 0.0), o.nx, (0.0, o.dy), o.ny)), True
        return (*g, *se.circular_copy(g, ids, self.pts[0] if self.pts else (0.0, 0.0), o.count, o.total)), True

    def _op_shown(self, p) -> list:
        """Nét xem trước của phép sửa khi con trỏ ở p."""
        n = len(self.geo)
        if self.tool == "mirror":
            k = self.hot
            if k is None or self.geo[k][0] != "L" or k in self.chosen:
                return []
            return list(se.mirror(self.geo, sorted(self.chosen), self.geo[k]))
        if self.tool not in BY_NUMBER and not self.pts:
            return []
        got, more = self._op_geo(self._locked(self._op_values(p)))
        return list(got[n:]) if more else [got[i] for i in sorted(self.chosen)]

    def _op_apply(self, v: list):
        """Chốt phép sửa với các số v."""
        ids = sorted(self.chosen)
        try:
            geo, more = self._op_geo(v)
        except SketchError as e:
            self.say(tr(str(e)), "warning")
            return
        self.say("")
        if more:
            self._add_copies(ids, geo[len(self.geo):])
        else:
            rules = self.sketch.rules
            if rules:
                rules = tuple(r for r in (self._carried(r, set(ids), v) for r in rules)
                              if all(i < 0 or i not in ids for i, _ in r.at) or st.holds(geo, r))
            self._swap_geo(geo, rules=rules)
        if self.tool != "copy":                             # Copy: bấm tiếp để đặt thêm bản nữa
            self.set_tool("select")
            self.chosen = set(ids)
            self._draw_sketch()

    def _carried(self, r, ids: set, v: list):
        """Kích thước nằm trọn trong nhóm đang dời: chữ đi theo; phóng to thì số cũng đổi theo tỉ lệ."""
        if r.kind not in sr.DIMS or r.pos is None or not all(i in ids for i, _ in r.at):
            return r
        if self.tool == "move":
            return replace(r, pos=sk.add(r.pos, (v[0], v[1])))
        k, a = (v[0], 0.0) if self.tool == "scale" else (1.0, math.radians(v[0]))
        d = sk.mul(sk.sub(r.pos, self.pts[0]), k)
        c, s = math.cos(a), math.sin(a)
        pos = sk.add(self.pts[0], (c * d[0] - s * d[1], s * d[0] + c * d[1]))
        return replace(r, pos=pos, value=r.value * k if r.kind != "ANG" and r.value is not None else r.value)

    def _add_copies(self, ids: list, new):
        """Thêm các bản sao, kèm quan hệ nội bộ của nhóm gốc (không chép kích thước)."""
        geo, n, extra = (*self.geo, *new), len(self.geo), []
        if self.sketch.rules and len(new) <= MANY and len(new) % len(ids) == 0:
            skip = {"FIX"} | ({"H", "V"} if self.tool == "circular" else set())
            inner = [r for r in self.sketch.rules if r.kind not in sr.DIMS and r.kind not in skip and all(i in ids for i, _ in r.at)]
            same = {i for r in inner if r.kind == "EQ" for i, _ in r.at}
            for k in range(0, len(new), len(ids)):
                to = {i: n + k + j for j, i in enumerate(ids)}
                extra += [sr.Rule(r.kind, tuple((to[i], part) for i, part in r.at)) for r in inner]
                extra += [sr.Rule("EQ", ((i, ""), (to[i], ""))) for i in ids if self.geo[i][0] == "C" and i not in same]
        aux = [self.sketch.curves[i][1] for i in ids]
        rules = self.safe_rules(geo, self.sketch.rules, extra) if extra else self.sketch.rules
        self.set_curves((*self.sketch.curves, *((c, aux[k % len(ids)]) for k, c in enumerate(new))), rules=rules)

    def _mirror(self, axis: int):
        """Mirror các nét đang chọn qua đường `axis`; 2 bên giữ quan hệ đối xứng nên sửa 1 bên thì bên kia đổi theo."""
        ids, n = sorted(self.chosen - {axis}), len(self.geo)
        new = se.mirror(self.geo, ids, self.geo[axis])
        aux = [self.sketch.curves[i][1] for i in ids]
        old = self.sketch
        self.set_curves((*old.curves, *zip(new, aux)))
        if len(ids) <= MANY and len(new) == len(ids):
            seen, extra = [], []
            for k, i in enumerate(ids):
                extra += self._mirror_links(i, n + k, (axis, ""), seen)
            rules = self.safe_rules(self.geo, self.sketch.rules, extra)
            self.set_curves(self.sketch.curves, keep=True, rules=rules)
        self.set_tool("select")

    def start_mirror(self):
        """Mirror: đã chọn sẵn đúng 1 đường tâm cùng các nét thì đối xứng luôn, không thì hỏi trục."""
        c = self.sketch.curves
        axes = [i for i in self.chosen if c[i][1] and c[i][0][0] == "L"]
        if len(axes) == 1 and len(self.chosen) > 1:
            self._mirror(axes[0])
        else:
            self.set_tool("mirror")

    # --- Convert Entities
    def _convert_ready(self):
        """Tính sẵn hình chiếu của các sketch đang hiện; cạnh khối thì tính khi rê tới."""
        self._cast: dict = {}
        self._edges = None
        used = {getattr(x, "sketch", "") for x in self.part.items}
        for i, (s, frame) in self.body.sketches.items():
            if i != self.sketch.id and s.visible and i not in used:
                self._cast["sketch", i] = sc.from_sketch(s.curves, frame, self.frame)

    def _cast_edge(self, k: int) -> list:
        if ("edge", k) not in self._cast:
            from ..core.part3d import shape_edges
            if self._edges is None:
                self._edges = shape_edges(self.body.shape)
            self._cast["edge", k] = sc.edge_curves(self._edges[k][0], self.frame)
        return self._cast["edge", k]

    def _convert_under(self, pos) -> list:
        """Nét sẽ lấy được từ thứ dưới con trỏ: cạnh, cả mặt, hoặc nét của sketch khác."""
        k = self.view.edge_at(pos)
        if k is not None:
            return self._cast_edge(k)
        p, reach = self.view.on_plane(pos, self.frame), self.view.per_px() * dv.SNAP_PX
        for (kind, _), curves in self._cast.items():
            if kind == "sketch" and p is not None:
                for c in curves:
                    if sk.nearest(c, p)[0] < reach:
                        return [c]
        f = self.view.face_at(pos)
        return sc.fresh([c for e in self.view.view.face_edges[f] for c in self._cast_edge(e)]) if f is not None else []

    def _convert(self, pos):
        new = sc.fresh(self._convert_under(pos), self.geo)
        if not new:
            self.say(tr("Bấm vào cạnh hoặc mặt của khối (hoặc nét của sketch khác) chưa lấy."), "warning")
            return
        n = len(self.geo)
        fixed = [sr.Rule("FIX", ((n + k, ""),)) for k in range(len(new))]      # như SolidWorks: nét lấy từ khối không xê dịch được
        geo = (*self.geo, *new)
        self.set_curves((*self.sketch.curves, *((c, False) for c in new)), rules=self.safe_rules(geo, self.sketch.rules, fixed))
        self.say(tr("Đã lấy {n} nét từ khối.", n=len(new)))

