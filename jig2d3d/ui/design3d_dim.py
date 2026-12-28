"""Kích thước (Smart Dimension) và quan hệ hình học của sketch trong cửa sổ Thiết kế 3D: vẽ đè lên khung 3D, chọn, kéo, sửa, xoá.
`SketchMixin` kế thừa `DimMixin`. Bộ giải ở `core/sketch_rules.py`.

Từ toạ độ sketch ra px là 1 ma trận 3 × 3 (`_map`, đúng cả khi bật phối cảnh); hình vẽ sẵn được giữ lại (`_scene`) tới khi đổi góc
nhìn hoặc đổi sketch, nên rê chuột chỉ vẽ lại chứ không tính lại.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import sketch_geo as sk
from ..core import sketch_rules as sr
from ..core.sketch_geo import SketchError
from ..i18n import tr
from . import design3d_view as dv
from .viewbar import view_bg

NAMES = {"H": "Horizontal – ngang", "V": "Vertical – dọc", "COIN": "Coincident – trùng điểm", "PAR": "Parallel – song song",
         "PERP": "Perpendicular – vuông góc", "TAN": "Tangent – tiếp tuyến", "EQ": "Equal – bằng nhau", "CONC": "Concentric – đồng tâm",
         "COLL": "Collinear – thẳng hàng", "MID": "Midpoint – điểm giữa", "SYM": "Symmetric – đối xứng", "FIX": "Fix – cố định",
         "DIST": "Khoảng cách", "DX": "Khoảng cách ngang", "DY": "Khoảng cách dọc", "DIA": "Đường kính", "RAD": "Bán kính", "ANG": "Góc"}
DOTS = {"s", "e", "c", "o"}                                 # phần của Ref là 1 điểm
GLYPH = 15                                                  # cạnh ô ký hiệu quan hệ, px
ARROW = 11.0
GREEN, YELLOW, BAD = ("#dff5df", "#1f7a33"), ("#ffe88a", "#7a5a00"), "#e02020"


def is_dark() -> bool:
    return QtGui.QColor(view_bg()).lightness() < 128


def full_color() -> str:
    """Màu nét đã xác định đủ: đen trên nền sáng, trắng trên nền tối."""
    return "#f4f6f8" if is_dark() else "#101010"


_glyphs: dict = {}


def glyph(kind: str, colors=GREEN) -> QtGui.QPixmap:
    """Ô ký hiệu nhỏ của 1 quan hệ."""
    pm = _glyphs.get((kind, colors))
    if pm is not None:
        return pm
    pm = QtGui.QPixmap(GLYPH * 3, GLYPH * 3)
    pm.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.scale(3, 3)
    fill, ink = map(QtGui.QColor, colors)
    p.setPen(QtGui.QPen(ink, 0.8))
    p.setBrush(fill)
    p.drawRoundedRect(QtCore.QRectF(0.6, 0.6, GLYPH - 1.2, GLYPH - 1.2), 2.5, 2.5)
    p.setPen(QtGui.QPen(ink, 1.5, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
    p.setBrush(QtCore.Qt.NoBrush)
    line = lambda *v: p.drawLine(QtCore.QLineF(*v))  # noqa: E731
    ring = lambda x, y, r: p.drawEllipse(QtCore.QPointF(x, y), r, r)  # noqa: E731

    def dot(x, y, r=1.7):
        p.setBrush(ink)
        ring(x, y, r * 0.6)
        p.setBrush(QtCore.Qt.NoBrush)
    if kind == "H":
        line(3.5, 7.5, 11.5, 7.5)
    elif kind == "V":
        line(7.5, 3.5, 7.5, 11.5)
    elif kind == "COIN":
        line(3.5, 11, 11.5, 6.5)
        dot(7.3, 8.8, 2.6)
    elif kind == "PAR":
        line(4, 11, 8, 4)
        line(7.5, 11, 11.5, 4)
    elif kind == "PERP":
        line(3.5, 11, 11.5, 11)
        line(7.5, 11, 7.5, 4)
    elif kind == "TAN":
        ring(7.5, 6.2, 2.9)
        line(3.5, 11, 11.5, 11)
    elif kind == "EQ":
        line(4, 6, 11, 6)
        line(4, 9.3, 11, 9.3)
    elif kind == "CONC":
        ring(7.5, 7.5, 4)
        ring(7.5, 7.5, 1.6)
    elif kind == "COLL":
        line(3.5, 11, 6.3, 8.4)
        line(8.7, 6.4, 11.5, 4)
    elif kind == "MID":
        line(3.5, 7.5, 11.5, 7.5)
        dot(7.5, 7.5, 3)
    elif kind == "SYM":
        line(7.5, 3.5, 7.5, 11.5)
        dot(4.3, 7.5, 2)
        dot(10.7, 7.5, 2)
    else:                                                   # FIX
        line(7.5, 3.5, 7.5, 8.5)
        line(4, 8.5, 11, 8.5)
        for x in (4.5, 7.5, 10.5):
            line(x, 8.7, x - 1.2, 11.3)
    p.end()
    pm.setDevicePixelRatio(3)
    _glyphs[kind, colors] = pm
    return pm


@dataclass
class _Dim:
    """1 kích thước đã tính sẵn ra px."""
    path: QtGui.QPainterPath
    heads: list
    at: QtCore.QPointF
    turn: float
    label: str
    box: QtGui.QPolygonF


@dataclass
class _Scene:
    key: tuple = ()
    dims: dict = field(default_factory=dict)                # số thứ tự rule -> _Dim
    marks: list = field(default_factory=list)               # (số thứ tự rule, QRectF)


def dim_font() -> QtGui.QFont:
    f = QtGui.QFont("Segoe UI")
    f.setPixelSize(14)
    return f


class DimMixin:
    def _reset_dims(self):
        self.rule: int | None = None                        # ràng buộc / kích thước đang chọn
        self.hot_rule: int | None = None                    # đang rê chuột
        self.dim_refs: list = []                            # Smart Dimension: các thứ đã bấm
        self.dim_live: sr.Rule | None = None                # kích thước đang chạy theo con trỏ
        self._scene_now = _Scene()
        self._rule_press = None                             # (điểm màn hình, số thứ tự, sketch trước khi kéo)

    # --- toạ độ
    def _map(self) -> np.ndarray:
        """Ma trận 3 × 3 (toạ độ thuần nhất): toạ độ sketch -> px."""
        f, c = self.frame, self.view.canvas
        on = np.vstack((np.column_stack((f.x, f.y, f.o)), (0, 0, 1)))
        h = (self.view._matrix() @ on)[[0, 1, 3]]
        w, t = c.width() / 2, c.height() / 2
        return np.array(((w, 0, w), (0, -t, t), (0, 0, 1))) @ h

    @staticmethod
    def _px(m, pts) -> np.ndarray:
        p = np.atleast_2d(np.asarray(pts, float))
        q = p @ m[:, :2].T + m[:, 2]
        return q[:, :2] / np.where(np.abs(q[:, 2:]) < 1e-12, 1e-12, q[:, 2:])

    def _way(self, m, at, way) -> np.ndarray:
        """Hướng (đơn vị) trên màn hình của vector `way` đặt ở điểm `at`."""
        k = self.view.per_px()
        a, b = self._px(m, [at, sk.add(at, sk.mul(way, k))])
        return (b - a) / max(np.hypot(*(b - a)), 1e-9)

    # --- hình vẽ sẵn
    def _lay_dim(self, rule: sr.Rule, m) -> _Dim:
        lay = sr.layout(self.geo, rule, self.view.per_px())
        path = QtGui.QPainterPath()
        for line in (*(np.array(x) for x in lay.lines), *(sk.points(a) for a in lay.arcs)):
            q = self._px(m, line)
            path.moveTo(*q[0])
            for x in q[1:]:
                path.lineTo(*x)
        heads = []
        for tip, way in lay.arrows:
            t, d = self._px(m, tip)[0], self._way(m, tip, way)
            n = np.array((-d[1], d[0]))
            heads.append(QtGui.QPolygonF([QtCore.QPointF(*x) for x in (t, t - d * ARROW + n * 2.6, t - d * ARROW - n * 2.6)]))
        a = math.radians(lay.angle)
        d = self._way(m, lay.text, (math.cos(a), math.sin(a)))
        turn = math.degrees(math.atan2(d[1], d[0]))
        turn = (turn + 90) % 180 - 90                       # chữ không bao giờ lộn ngược
        at = QtCore.QPointF(*self._px(m, lay.text)[0])
        size = QtGui.QFontMetricsF(dim_font()).boundingRect(lay.label)
        w, h = size.width() / 2 + 4, size.height() / 2 + 1
        t = QtGui.QTransform().translate(at.x(), at.y()).rotate(turn)
        return _Dim(path, heads, at, turn, lay.label, t.map(QtGui.QPolygonF(QtCore.QRectF(-w, -h, 2 * w, 2 * h))))

    def _anchor(self, ref, m):
        """Chỗ đặt ký hiệu của 1 Ref (px), lệch khỏi nét; trục / gốc thì None."""
        i, part = ref
        if i < 0 or i >= len(self.geo):
            return None
        c = self.geo[i]
        if part:
            p = c[1] if part == "c" else sk.at(c, 0 if part == "s" else 1)
            return self._px(m, p)[0] + (12, -12)
        if np.hypot(*np.ptp(self._px(m, sk.points(c)), axis=0)) < 1.8 * GLYPH:           # nét quá ngắn trên màn hình: ký hiệu chỉ che hình
            return None
        if c[0] == "C":
            return self._px(m, sk.polar(c[1], c[2], math.pi / 4))[0] + (10, -10)
        a, b, mid = self._px(m, [sk.at(c, 0.48), sk.at(c, 0.52), sk.at(c, 0.5)])
        d = (b - a) / max(np.hypot(*(b - a)), 1e-9)
        n = np.array((d[1], -d[0]))
        return mid + n * (12 if n[1] < -1e-6 or (abs(n[1]) < 1e-6 and n[0] > 0) else -12)

    def _scene(self) -> _Scene:
        m = self._map()
        key = (m.tobytes(), self.sketch, self.show_relations)
        now = self._scene_now
        if now.key and now.key[0] == key[0] and now.key[1] is key[1] and now.key[2] == key[2]:
            return now
        new = _Scene(key)
        used: dict = {}
        for k, r in enumerate(self.sketch.rules):
            try:
                if r.kind in sr.DIMS:
                    new.dims[k] = self._lay_dim(r, m)
                    continue
                if not self.show_relations:
                    continue
                for ref in r.at:
                    q = self._anchor(ref, m)
                    if q is None:
                        continue
                    cell = (round(q[0] / 8), round(q[1] / 8))
                    here = used.setdefault(cell, [])        # nhiều ký hiệu ở 1 chỗ: xếp hàng ngang, cùng loại chỉ vẽ 1 ô
                    if r.kind in here:
                        continue
                    n = len(here)
                    here.append(r.kind)
                    new.marks.append((k, QtCore.QRectF(q[0] - GLYPH / 2 + n * (GLYPH + 2), q[1] - GLYPH / 2, GLYPH, GLYPH)))
            except (SketchError, IndexError, ValueError, ZeroDivisionError):
                continue                                    # ràng buộc không còn đo được thì không vẽ
        self._scene_now = new
        return new

    # --- vẽ
    def _paint_dim(self, p, d: _Dim, color: str):
        pen = QtGui.QPen(QtGui.QColor(color), 1.2)
        p.setPen(pen)
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawPath(d.path)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(color))
        for h in d.heads:
            p.drawPolygon(h)
        p.setBrush(QtGui.QColor(view_bg()))                 # chữ nằm trên đường kích thước: xoá nền bên dưới
        p.drawPolygon(d.box)
        p.setPen(QtGui.QColor(color))
        p.save()
        p.translate(d.at)
        p.rotate(d.turn)
        p.drawText(QtCore.QRectF(-200, -20, 400, 40), QtCore.Qt.AlignCenter, d.label)
        p.restore()

    def _paint_rules(self, p, view):
        """Lớp vẽ đè: mọi kích thước và ký hiệu quan hệ."""
        if self.mode != "sketch" or self.frame is None:
            return
        scene = self._scene()
        p.setFont(dim_font())
        usual, grey = full_color(), "#a9b4c0" if is_dark() else "#6b7785"
        for k, d in scene.dims.items():
            r = self.sketch.rules[k]
            self._paint_dim(p, d, dv.ink(dv.EDGE_SEL) if k == self.rule else dv.EDGE_HOVER if k == self.hot_rule
                            else BAD if k in self.bad else grey if r.driven else usual)
        for k, box in scene.marks:
            colors = (("#ffd0d0", BAD) if k in self.bad else ("#cfe3ff", dv.EDGE_SEL) if k == self.rule
                      else ("#ffe2c2", "#c45a00") if k == self.hot_rule else GREEN)
            p.drawPixmap(box.topLeft(), glyph(self.sketch.rules[k].kind, colors))
        if self.dim_live is not None:
            try:
                self._paint_dim(p, self._lay_dim(self.dim_live, self._map()), dv.EDGE_HOVER)
            except (SketchError, ValueError, ZeroDivisionError):
                pass

    def _rule_at(self, pos) -> int | None:
        """Kích thước (chữ) hoặc ký hiệu quan hệ dưới con trỏ."""
        if not self.sketch.rules:
            return None
        s, q = self._scene(), QtCore.QPointF(pos)
        for k, d in s.dims.items():
            if d.box.containsPoint(q, QtCore.Qt.OddEvenFill):
                return k
        return next((k for k, box in s.marks if box.adjusted(-1, -1, 1, 1).contains(q)), None)

    # --- chọn, kéo, sửa, xoá
    def _rule_down(self, pos) -> bool:
        """Bấm vào kích thước / ký hiệu: chọn nó, và chuẩn bị kéo chữ đi chỗ khác."""
        k = self._rule_at(pos)
        if k is None:
            return False
        self.rule, self.chosen, self.refs = k, set(), []
        self._rule_press = (pos, k, self.sketch)
        self._draw_sketch()
        self.view.render()
        return True

    def _rule_drag(self, pos):
        start, k, before = self._rule_press
        r = self.sketch.rules[k]
        if r.kind in sr.DIMS and (pos - start).manhattanLength() >= 4:
            p = self.view.on_plane(pos, self.frame)
            if p is not None:
                rules = self.sketch.rules
                self.sketch = replace(self.sketch, rules=(*rules[:k], replace(r, pos=sk.P(*p)), *rules[k + 1:]))
                self.view.overlay.update()

    def _rule_up(self):
        _, k, before = self._rule_press
        self._rule_press = None
        if self.sketch.rules != before.rules:               # cả lần kéo chữ là 1 bước hoàn tác
            self._remember(before)

    def edit_dim(self, k: int, pos=None, keep: bool = False):
        """Mở ô Modify của kích thước k. keep: vừa đặt xong, sửa số không tính thêm 1 bước hoàn tác."""
        r = self.sketch.rules[k]
        if r.driven:
            self.say(tr("Đây là kích thước tham chiếu: số chạy theo hình, không sửa được."), "warning")
            return
        at = pos if pos is not None else self._scene().dims[k].at
        self.popup_number(at, sr.measure(self.geo, r), "°" if r.kind == "ANG" else "mm",
                          lambda v: self.set_dim(k, r, v, keep), title=tr(NAMES[r.kind]))

    def set_dim(self, k: int, rule: sr.Rule, v: float, keep: bool = False) -> bool:
        """Đổi số của kích thước k rồi giải lại hình; không được thì giữ hình cũ và báo."""
        rules = self.sketch.rules if self.mode == "sketch" else ()
        if k >= len(rules) or replace(rules[k], pos=None) != replace(rule, pos=None):      # sketch đã đổi trong lúc ô nhập còn mở
            return False
        if v <= 0 and rule.kind in ("DIA", "RAD") or (v < 0):
            self.say(tr("Kích thước phải lớn hơn 0."), "warning")
            return False
        rules = (*rules[:k], replace(rules[k], value=float(v)), *rules[k + 1:])
        try:
            geo = sr.solve(self.geo, rules)
        except SketchError as e:
            self.say(tr("Không đổi được số này: {e}", e=tr(str(e))), "warning")
            return False
        self.set_curves(self._flagged(geo), keep=keep, rules=rules)
        self.say("")
        self.view.render()
        return True

    def drop_rule(self, k: int):
        """Xoá 1 quan hệ / kích thước (hình giữ nguyên)."""
        rules = self.sketch.rules
        self.rule = self.hot_rule = None
        self.set_curves(self.sketch.curves, rules=(*rules[:k], *rules[k + 1:]))
        self.view.render()

    def set_driven(self, k: int, on: bool):
        """Đổi kích thước giữa điều khiển hình và chỉ tham chiếu."""
        rules = self.sketch.rules
        r = replace(rules[k], driven=on, value=sr.measure(self.geo, rules[k]))
        if not on and sr.redundant(self.geo, (*rules[:k], *rules[k + 1:]), r):
            self.say(tr("Hình đã đủ kích thước, số này chỉ để tham chiếu được."), "warning")
            self.panel.forget()
        else:
            self.set_curves(self.sketch.curves, rules=(*rules[:k], r, *rules[k + 1:]))
        self._draw_sketch()
        self.view.render()

    # --- Smart Dimension
    def _dim_pick(self, pos):
        """Bấm chuột khi đang dùng Smart Dimension."""
        k = self._rule_at(pos)
        if k is not None and not self.dim_refs:
            self._rule_down(pos)
            return
        p = self.view.on_plane(pos, self.frame)
        ref = self._ref_at(pos)
        if ref is not None and ref not in self.dim_refs and len(self.dim_refs) < 2:
            if sr.make_dim(self.geo, [*self.dim_refs, ref], p) is not None or not self.dim_refs:
                self.dim_refs.append(ref)
                self._dim_move(pos)
                return
        rule = sr.make_dim(self.geo, self.dim_refs, p) if self.dim_refs else None
        if rule is None:
            self.dim_refs = []
            self._dim_move(pos)
            return
        self.dim_refs, self.dim_live = [], None
        self.add_dim(rule, pos)

    def _dim_move(self, pos):
        p = self.view.on_plane(pos, self.frame)
        self.dim_live = sr.make_dim(self.geo, self.dim_refs, p) if self.dim_refs and p is not None else None
        self.view.overlay.update()

    def add_dim(self, rule: sr.Rule, pos=None):
        """Ghi 1 kích thước mới; thừa thì hỏi để làm tham chiếu hay bỏ. pos khác None: mở ngay ô Modify."""
        if sr.redundant(self.geo, self.sketch.rules, rule):
            if not self._ask_driven():
                self.view.overlay.update()
                return
            rule = replace(rule, driven=True)
        rules = (*self.sketch.rules, rule)
        self.set_curves(self.sketch.curves, rules=rules)
        self.view.render()
        if pos is not None and not rules[-1].driven:
            self.edit_dim(len(rules) - 1, pos, keep=True)

    def _ask_driven(self) -> bool:
        B = QtWidgets.QMessageBox
        box = B(B.Question, tr("Kích thước thừa"),
                tr("Hình đã đủ kích thước, thêm kích thước này thì bị thừa.\nĐể nó làm kích thước tham chiếu (số trong ngoặc, chạy theo hình)?"),
                parent=self)
        yes = box.addButton(tr("Để tham chiếu"), B.AcceptRole)
        box.addButton(tr("Bỏ"), B.RejectRole)
        box.exec()
        got = box.clickedButton() is yes
        box.deleteLater()
        return got

    # --- quan hệ
    def _picked_refs(self) -> list:
        return [*((i, "") for i in sorted(self.chosen)), *self.refs]

    def relation_kinds(self) -> list:
        """Các quan hệ thêm được cho thứ đang chọn."""
        refs = self._picked_refs()
        return [k for k in sr.relations_for(self.geo, refs) if k in NAMES] if 0 < len(refs) <= 30 else []

    def _mirror_links(self, i: int, j: int, axis, seen: list | None = None) -> list:
        """Quan hệ đối xứng giữa nét i và nét j qua trục; seen: các đầu nét đã ghép (đầu chung của 2 nét chỉ ghép 1 lần)."""
        a, b, R, out = self.geo[i], self.geo[j], sr.Rule, []
        seen = [] if seen is None else seen
        if a[0] != b[0]:
            return []
        ln = (0.0, 0.0), ((1.0, 0.0) if axis[1] == "u" else (0.0, 1.0))
        if axis[0] >= 0:
            ln = self.geo[axis[0]][1:3]
        u = sk.unit(sk.sub(ln[1], ln[0]))

        def flip(p):
            d = sk.sub(p, ln[0])
            return sk.add(ln[0], sk.sub(sk.mul(u, 2 * sk.dot(d, u)), d))
        if a[0] != "C":
            for part, p in zip("se", sk.ends(a)):
                if sk.dist(p, flip(p)) < 1e-6 or any(sk.dist(p, q) < 1e-6 for q in seen):
                    continue
                seen.append(p)
                q = min(zip("se", sk.ends(b)), key=lambda x: sk.dist(x[1], flip(p)))[0]
                out.append(R("SYM", ((i, part), (j, q), axis)))
        elif sk.dist(a[1], flip(a[1])) > 1e-6:
            out.append(R("SYM", ((i, "c"), (j, "c"), axis)))
        if a[0] != "L":
            out.append(R("EQ", ((i, ""), (j, ""))))
        return out

    def add_relation(self, kind: str) -> bool:
        """Thêm quan hệ cho thứ đang chọn; hình tự dời cho đúng."""
        try:
            return self.add_rules(sr.make_relation(kind, self.geo, self._picked_refs()))
        except SketchError as e:
            self.say(tr(str(e)), "warning")
            return False

    def add_rules(self, new) -> bool:
        new = [r for r in new if r not in self.sketch.rules]
        if not new:
            return False
        rules = (*self.sketch.rules, *new)
        try:
            geo = sr.solve(self.geo, rules)
        except SketchError as e:
            self.say(tr("Không thêm được quan hệ này: {e}", e=tr(str(e))), "warning")
            return False
        self.set_curves(self._flagged(geo), rules=rules)
        self.say("")
        self.view.render()
        return True

    def relation_menu(self):
        """Bảng chọn nhanh quan hệ ngay tại con trỏ."""
        if self.mode != "sketch":
            return
        kinds = self.relation_kinds()
        if not kinds:
            self.say(tr("Chọn 1 hay nhiều nét / điểm trước (giữ Ctrl để chọn thêm), rồi thêm quan hệ."), "warning")
            return
        m = QtWidgets.QMenu(self)
        for k in kinds:
            m.addAction(QtGui.QIcon(glyph(k)), tr(NAMES[k]), lambda k=k: self.add_relation(k))
        m.exec(QtGui.QCursor.pos())
        m.deleteLater()
