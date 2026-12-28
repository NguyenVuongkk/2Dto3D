"""1 khung hình chiếu của môi trường thiết kế 3D: vẽ nét, bắt điểm, chọn, dịch / phóng như AutoCAD.

Chuột trái: chọn / chấm điểm; chuột phải: Enter; chuột giữa kéo: dịch; con lăn: phóng tại con trỏ; nhấp đúp chuột giữa: thu vừa.
Riêng hình chiếu bằng: Shift + chuột giữa kéo để xoay xem 3D (như 3DORBIT). Đang xoay chỉ để xem, gọi lệnh vẽ là về lại
hình chiếu bằng."""
from __future__ import annotations

import logging
import math

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import design as ds
from ..core import sketch as sk
from ..core.multi_view import view_matrix
from ..core.design_cmd import Ask, Engine, Pick
from ..i18n import tr
from . import theme
from .nav3d import rotate

LOG = logging.getLogger("jig2d3d")
Q = QtCore.Qt
SNAP_PX, PICK_PX, GRIP_PX = 11, 7, 6
ZOOM = 1.18
AXIS_COLORS = {"X": "#ef5350", "Y": "#66bb6a", "Z": "#42a5f5"}
SKETCH, FAINT, CHOSEN = "#ffffff", "#7b8794", "#60a5fa"
SNAP_NAMES = {"END": "Đầu mút", "MID": "Trung điểm", "CEN": "Tâm", "QUA": "Điểm góc phần tư", "INT": "Giao điểm",
              "PER": "Vuông góc", "TAN": "Tiếp tuyến", "ORG": "Gốc toạ độ"}


def path_of(curves) -> QtGui.QPainterPath:
    """Nét -> QPainterPath trong toạ độ bản vẽ (trục dọc hướng lên, khung vẽ tự lật)."""
    path = QtGui.QPainterPath()
    for c in curves:
        first = True
        for p in sk.prims(c):
            if first:
                path.moveTo(*sk.at(p, 0))
                first = False
            if p[0] == "L":
                path.lineTo(*p[2])
                continue
            (x, y), r = p[1], p[2]
            box = QtCore.QRectF(x - r, y - r, 2 * r, 2 * r)
            if p[0] == "C":
                path.addEllipse(box)
            else:
                path.arcTo(box, -math.degrees(p[3]), -math.degrees(p[4]))
    return path


class Shade:
    """Ảnh khối tô bóng cho lúc xoay 3D, chụp ngoài màn hình đúng tỉ lệ của khung vẽ."""

    def __init__(self):
        self._pl = None
        self._parts = None
        self._failed = False

    def image(self, parts, rot, focus, scale, w: int, h: int) -> QtGui.QImage | None:
        """rot: 3 hàng (ngang, dọc, về phía người nhìn); focus: điểm giữa khung; scale: px / mm. Không dựng được -> None."""
        if self._failed or not parts or w < 8 or h < 8:
            return None
        try:
            return self._render(parts, rot, focus, scale, w, h)
        except Exception:
            LOG.exception("Không tô bóng được khối 3D, chỉ vẽ nét")
            self._failed = True
            return None

    def _render(self, parts, rot, focus, scale, w, h):
        import pyvista as pv
        if self._pl is None:
            self._pl = pv.Plotter(off_screen=True, window_size=[w, h])
        pl = self._pl
        if parts != self._parts:
            pl.clear_actors()
            for p in parts:
                v, t = ds.mesh(p)
                m = pv.PolyData(np.asarray(v, float), np.hstack([np.full((len(t), 1), 3), t]).ravel())
                pl.add_mesh(m, color=p.color, smooth_shading=False, ambient=0.25, diffuse=0.75, specular=0.1)
                edges = m.extract_feature_edges(30, boundary_edges=False, manifold_edges=False)
                if edges.n_points:
                    pl.add_mesh(edges, color="#10141a", line_width=1.5)
            self._parts = parts
        pl.set_background(theme.VIEW2D_BG)
        if list(pl.window_size) != [w, h]:
            pl.window_size = [w, h]
        box = np.array([b for p in parts for b in ds.solid(p).box])
        reach = float(np.linalg.norm(np.abs(box).max(axis=0))) * 4 + float(np.linalg.norm(focus)) + 100
        c = pl.renderer.GetActiveCamera()
        c.SetParallelProjection(True)
        c.SetFocalPoint(*focus)
        c.SetPosition(*(np.asarray(focus) + rot[2] * reach))
        c.SetViewUp(*rot[1])
        c.SetParallelScale(h / 2 / scale)
        pl.renderer.camera_set = True
        pl.renderer.ResetCameraClippingRange()
        pl.render()                                  # screenshot() chỉ tự vẽ ở lần đầu, sau đó trả lại ảnh cũ
        a = np.ascontiguousarray(pl.screenshot(None, return_img=True)[:, :, :3])
        return QtGui.QImage(a.data, a.shape[1], a.shape[0], 3 * a.shape[1], QtGui.QImage.Format_RGB888).copy()

    def close(self):
        if self._pl is not None:
            self._pl.close()
            self._pl = None


class DesignCanvas(QtWidgets.QWidget):
    activated = QtCore.Signal(str)               # bấm vào khung này
    moved = QtCore.Signal(str, float, float)     # chuột đang ở (ngang, dọc)
    touched = QtCore.Signal()                    # vừa thao tác xong: cập nhật dòng nhắc
    part_clicked = QtCore.Signal(str)

    def __init__(self, view: str, engine: Engine, host):
        """host: cửa sổ thiết kế (modes: các nút bật / tắt, projection(view), side_lines(view), shade)."""
        super().__init__()
        self.view, self.engine, self.host = view, engine, host
        self.scale, self.center = 3.0, (0.0, 0.0)
        self.rot = np.array(ds.frame(view))
        self.turned = False
        self.mouse = (0.0, 0.0)
        self.inside = False
        self.snapped = None                      # (loại, điểm)
        self.track = None                        # điểm gốc của đường dóng góc
        self._pan = self._orbit = None
        self._box = None                         # góc đầu của khung chọn (toạ độ bản vẽ)
        self._press = None
        self._cache: dict = {}
        self._paths: dict = {}
        self.setMouseTracking(True)
        self.setMinimumSize(120, 90)
        self.setCursor(Q.BlankCursor)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)

    # ---------------------------------------------------------------- toạ độ
    def to_px(self, p) -> QtCore.QPointF:
        return QtCore.QPointF(self.width() / 2 + (p[0] - self.center[0]) * self.scale,
                              self.height() / 2 - (p[1] - self.center[1]) * self.scale)

    def from_px(self, pos) -> tuple:
        return (self.center[0] + (pos.x() - self.width() / 2) / self.scale,
                self.center[1] - (pos.y() - self.height() / 2) / self.scale)

    def fit(self, box=None, scale=None):
        """Đưa khung (thấp, cao) vào giữa; scale: tỉ lệ chung cho cả 5 hình."""
        box = box or self.host.extent(self.view)
        (x0, y0), (x1, y1) = box
        self.center = ((x0 + x1) / 2, (y0 + y1) / 2)
        self.scale = scale or self.fit_scale(box)
        self.update()

    def fit_scale(self, box) -> float:
        (x0, y0), (x1, y1) = box
        w, h = (max(n - min(40, n // 4), 30) for n in (self.width(), self.height()))      # khung nhỏ thì chừa lề ít
        return min(w / max(x1 - x0, 1e-3), h / max(y1 - y0, 1e-3), 500.0)

    def zoom(self, k: float, pos=None):
        pos = pos or QtCore.QPointF(self.width() / 2, self.height() / 2)
        a = self.from_px(pos)
        self.scale = min(max(self.scale * k, 1e-3), 5e4)
        b = self.from_px(pos)
        self.center = (self.center[0] + a[0] - b[0], self.center[1] + a[1] - b[1])
        self.update()

    # ---------------------------------------------------------------- xoay 3D (chỉ hình chiếu bằng)
    @property
    def can_turn(self) -> bool:
        return self.view == ds.PLANES[0]

    def orbit(self, dx_deg: float, dy_deg: float):
        """Xoay quanh giữa các khối; các hình khác không xoay được."""
        if not self.can_turn:
            return
        pivot = np.array(self.host.middle())
        before = self.rot @ pivot
        pos, focus, up = rotate(self.rot[2], (0, 0, 0), self.rot[1], (0, 0, 0), dx_deg, dy_deg, 1.0)
        out = (pos - focus) / np.linalg.norm(pos - focus)
        self.rot = np.array([np.cross(up, out), up, out])
        after = self.rot @ pivot
        self.center = (self.center[0] + after[0] - before[0], self.center[1] + after[1] - before[1])
        self.turned = not np.allclose(self.rot, np.array(ds.frame(self.view)), atol=1e-9)
        self.host.turn_changed()
        self.update()

    def iso(self):
        if not self.can_turn:
            return
        self.rot, self.turned = view_matrix("TRUC_DP"), True       # nhìn chếch từ phía trước bên phải, Z đứng
        self.host.turn_changed()
        self.fit(self.turned_extent())

    def turned_extent(self):
        c = np.array(self.host.corners()) @ self.rot.T
        return tuple(c[:, :2].min(axis=0)), tuple(c[:, :2].max(axis=0))

    def flat(self):
        """Về lại hình chiếu bằng."""
        if self.turned:
            pivot = np.array(self.host.middle())
            before = self.rot @ pivot
            self.rot = np.array(ds.frame(self.view))
            after = self.rot @ pivot
            self.center = (self.center[0] + after[0] - before[0], self.center[1] + after[1] - before[1])
            self.turned = False
            self.host.turn_changed()
            self.update()

    # ---------------------------------------------------------------- dữ liệu của hình
    def forget(self):
        """Bản thiết kế hoặc hình chiếu đổi: bỏ dữ liệu nhớ tạm."""
        self._cache.clear()
        self._paths.clear()
        self.update()

    def ents(self) -> list:
        return [e for e in self.engine.design.ents if e.view == self.view]

    def _table(self):
        """[(mã, nét)] và hộp bao của chúng, để tìm nhanh nét gần chuột. Mã: số = nét vẽ, 'p…' = linh kiện, None = đường dóng."""
        if "table" not in self._cache:
            rows = [(e.id, e.cur) for e in self.ents()]
            for pid, (seen, hidden) in self.host.projection(self.view).items():
                rows += [(pid, c) for c in seen] + ([(pid, c) for c in hidden] if self.host.modes["hidden"] else [])
            rows += [(None, c) for c in self.host.side_lines(self.view)]
            boxes = []
            for _, c in rows:
                if c[0] in "CA":                             # cả vòng: còn bắt được tâm
                    (x, y), r = c[1], c[2]
                    boxes.append((x - r, y - r, x + r, y + r))
                else:
                    lo, hi = sk.bbox([c])
                    boxes.append((*lo, *hi))
            self._cache["table"] = rows, np.array(boxes, float).reshape(-1, 4)
        return self._cache["table"]

    def near(self, p, px: float) -> list:
        rows, b = self._table()
        r = px / self.scale
        hit = (b[:, 0] <= p[0] + r) & (b[:, 2] >= p[0] - r) & (b[:, 1] <= p[1] + r) & (b[:, 3] >= p[1] - r)
        return [rows[k] for k in np.flatnonzero(hit)]

    def hit(self, p, ents=True, parts=True):
        """(mã, nét) gần chuột nhất; nét vẽ được ưu tiên hơn nét chiếu nằm chồng lên."""
        r = PICK_PX / self.scale
        best = None
        for i, c in self.near(p, PICK_PX):
            if i is None or not (ents if isinstance(i, int) else parts):
                continue
            d = sk.nearest(c, p)[0]
            key = (not isinstance(i, int), d)
            if d <= r and (best is None or key < best[0]):
                best = (key, i, c)
        return best and best[1:]

    def snap(self, p):
        """Điểm bắt gần chuột nhất -> (loại, điểm) hoặc None."""
        a = self.engine.ask
        base = a.base if a else None
        r = SNAP_PX / self.scale
        kinds = self.host.snap_kinds
        found = []
        if "END" in kinds and sk.dist(p, (0, 0)) <= r:
            found.append((sk.dist(p, (0, 0)), "ORG", (0.0, 0.0)))
        close = self.near(p, SNAP_PX)[:400]
        on = [c for _, c in close if sk.nearest(c, p)[0] <= r]
        for _, c in close:
            for kind, q in sk.snaps(c, kinds, base):
                d = sk.dist(p, q)
                if d <= r:
                    found.append((d, kind, q))
        if "INT" in kinds:
            for i, c in enumerate(on[:12]):
                for o in on[i + 1:12]:
                    for x in sk.prims(c):
                        for y in sk.prims(o):
                            found += [(sk.dist(p, q), "INT", q) for q in sk.meet(x, y, tol=1e-4) if sk.dist(p, q) <= r]
        if found:
            rank = {"ORG": 0, "END": 0, "INT": 1, "CEN": 1}
            return min(((d + rank.get(k, 2) * 0.15 * r, k, q) for d, k, q in found), key=lambda f: f[0])[1:]
        if "CEN" in kinds:                                   # rê lên đường tròn thì bắt tâm của nó
            for c in on:
                for pr in sk.prims(c):
                    if pr[0] != "L" and sk.dist(p, sk.at(pr, sk.param(pr, p))) <= r and c[0] != "P":
                        return "CEN", pr[1]
        return None

    def resolve(self, p, shift=False):
        """Điểm chuột -> điểm thật sau khi bắt điểm / khoá góc / bước lưới. Ghi lại dấu để vẽ."""
        self.snapped = self.track = None
        a = self.engine.ask
        if a is None or a.kind != "point":
            return p
        m = self.host.modes
        if m["snap"]:
            self.snapped = self.snap(p)
            if self.snapped:
                return self.snapped[1]
        if m["grid_snap"]:
            p = (round(p[0]), round(p[1]))
        b = a.base
        if b is None or not a.ortho or sk.dist(p, b) < 1e-9:
            return p
        if m["ortho"] != shift:
            return (p[0], b[1]) if abs(p[0] - b[0]) >= abs(p[1] - b[1]) else (b[0], p[1])
        if m["polar"]:
            step = math.pi / 4
            ang = sk.angle(b, p)
            k = round(ang / step)
            if abs(ang - k * step) * sk.dist(b, p) * self.scale < 8:
                self.track = b
                u = (math.cos(k * step), math.sin(k * step))
                return sk.add(b, sk.mul(u, sk.dot(sk.sub(p, b), u)))
        return p

    # ---------------------------------------------------------------- chuột
    def _shift(self, ev) -> bool:
        return bool(ev.modifiers() & Q.ShiftModifier)

    def mousePressEvent(self, ev):
        self.host.focus_command()
        pos, b = ev.position(), ev.button()
        if b == Q.MiddleButton:
            if self._shift(ev) and self.can_turn:
                self._orbit = pos
            else:
                self._pan = pos
            return
        self.activated.emit(self.view)
        if b == Q.RightButton:
            self._box = None
            if self.engine.busy:
                self.engine.enter()
                self.touched.emit()
            else:
                self.host.context_menu(self, ev.globalPosition().toPoint())
            return
        if b != Q.LeftButton or self.engine.view != self.view:
            return
        if self.turned:                                      # đang xem 3D: kéo chuột trái cũng xoay, không chọn gì
            self._orbit = pos
            return
        p = self.from_px(pos)
        a = self.engine.ask
        if a is not None and a.kind == "point":
            self.engine.point(self.resolve(p, self._shift(ev)))
        elif a is not None and a.kind == "corner":
            self.engine.point(p)
        elif a is not None and a.kind == "pick":
            got = self.hit(p, a.ents, True)
            if got:
                self.engine.pick(Pick(got[0], got[1], p, self._shift(ev)))
        elif a is None or a.kind == "select":
            self._select_press(p, pos, a, self._shift(ev))
        self.touched.emit()

    def _select_press(self, p, pos, a: Ask | None, shift: bool):
        if self._box is not None:                            # bấm lần 2: xong khung chọn
            self._select_box(p, shift)
            return
        if a is None:
            g = self._grip_at(p)
            if g:
                self.host.drag_grip(*g)
                return
        got = self.hit(p, a is None or a.ents, a is None or a.parts)
        if got:
            i = got[0]
            self.engine.toggle([i], not shift)
            if isinstance(i, str):
                self.part_clicked.emit(i)
        else:
            self._box, self._press = p, pos

    def _select_box(self, p, shift: bool):
        a, start = self.engine.ask, self._box
        self._box = self._press = None
        if sk.dist(start, p) * self.scale < 3:
            return
        lo, hi = np.minimum(start, p), np.maximum(start, p)
        crossing = p[0] < start[0]                           # kéo từ phải sang trái
        ids: dict = {}
        for e in self.ents():
            if (a is None or a.ents) and sk.in_box(e.cur, lo, hi, crossing):
                ids[e.id] = None
        if a is None or a.parts:
            for pid, (seen, _) in self.host.projection(self.view).items():
                if seen and (any if crossing else all)(sk.in_box(c, lo, hi, crossing) for c in seen):
                    ids[pid] = None
        self.engine.toggle(list(ids), not shift)

    def _grip_at(self, p):
        for i in self.engine.selection:
            cur = self.engine.curve_of(i) if isinstance(i, int) else None
            if cur and self.engine.design.ent(i).view == self.view:
                for k, g in enumerate(sk.grips(cur)):
                    if sk.dist(g, p) * self.scale <= GRIP_PX + 2:
                        return i, k
        return None

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self._orbit is not None:
            d = pos - self._orbit
            self._orbit = pos
            self.orbit(d.x() * 0.4, d.y() * 0.4)
        elif self._pan is not None:
            d = pos - self._pan
            self._pan = pos
            self.center = (self.center[0] - d.x() / self.scale, self.center[1] + d.y() / self.scale)
        self.inside = True
        p = self.from_px(pos)
        self.mouse = p if self.turned else self.resolve(p, self._shift(ev)) if self.engine.view == self.view else p
        if self.engine.view == self.view and not self.turned:
            self.engine.cursor = self.mouse
        if not self.turned:
            self.moved.emit(self.view, *self.mouse)
        self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Q.MiddleButton:
            self._pan = self._orbit = None
        elif ev.button() == Q.LeftButton:
            self._orbit = None
            if self._box is not None and self._press is not None and (ev.position() - self._press).manhattanLength() > 6:
                self._select_box(self.from_px(ev.position()), self._shift(ev))    # kéo–thả
                self.touched.emit()
            self._press = None
        self.update()

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Q.MiddleButton:
            self.fit(self.turned_extent() if self.turned else None)
        else:
            self.mousePressEvent(ev)                         # bấm nhanh 2 điểm liên tiếp khi đang vẽ

    def wheelEvent(self, ev):
        d = ev.angleDelta().y()
        if d:
            self.zoom(ZOOM ** (d / 120.0), ev.position())

    def leaveEvent(self, _):
        self.inside = False
        self.update()

    def drop_box(self):
        self._box = self._press = None
        self.update()

    # ---------------------------------------------------------------- vẽ
    def _pen(self, color, width=1.0, style=Q.SolidLine):
        pen = QtGui.QPen(QtGui.QColor(color), width, style)
        pen.setCosmetic(True)
        return pen

    def paintEvent(self, _):
        pt = QtGui.QPainter(self)
        pt.fillRect(self.rect(), QtGui.QColor(theme.VIEW2D_BG))
        pt.setRenderHint(QtGui.QPainter.Antialiasing)
        if self.turned:
            self._paint_turned(pt)
        else:
            self._paint_flat(pt)
        pt.end()

    def _paint_flat(self, pt):
        if self.host.modes["grid"]:
            self._paint_grid(pt)
        self._paint_axes(pt)
        chosen = self.engine.chosen
        pt.save()
        pt.translate(self.width() / 2, self.height() / 2)
        pt.scale(self.scale, -self.scale)
        pt.translate(-self.center[0], -self.center[1])
        if "side" not in self._paths:
            self._paths["side"] = path_of(self.host.side_lines(self.view))
        pt.setPen(self._pen(FAINT, 1, Q.DotLine))
        pt.drawPath(self._paths["side"])
        for pid, (seen, hidden) in self.host.projection(self.view).items():
            part = self.engine.design.part(pid)
            if part is None:
                continue
            if pid not in self._paths:
                self._paths[pid] = path_of(seen), path_of(hidden)
            a, b = self._paths[pid]
            on = pid in chosen
            if self.host.modes["hidden"]:
                faint = QtGui.QColor(part.color)
                faint.setAlpha(110)
                pt.setPen(self._pen(faint, 1, Q.DashLine))
                pt.drawPath(b)
            pt.setPen(self._pen(CHOSEN if on else part.color, 2.6 if on else 1.4))
            pt.drawPath(a)
        if "ents" not in self._paths:
            self._paths["ents"] = path_of([e.cur for e in self.ents()])
        pt.setPen(self._pen(SKETCH, 1.2))
        pt.drawPath(self._paths["ents"])
        picked = [e.cur for e in self.ents() if e.id in chosen]
        if picked:
            pt.setPen(self._pen(CHOSEN, 2.6))
            pt.drawPath(path_of(picked))
        mine = self.engine.view == self.view
        if mine and self.engine.ask and self.engine.ask.ghost:
            pt.setPen(self._pen("#fbbf24", 1.2))
            pt.drawPath(path_of(self.engine.preview(self.mouse)))
        pt.restore()
        if mine:
            self._paint_marks(pt)
        self._paint_origin(pt)
        if mine and self.inside:
            self._paint_cursor(pt)

    def _paint_grid(self, pt):
        step = 10 ** math.ceil(math.log10(9 / self.scale))
        (x0, y1), (x1, y0) = self.from_px(QtCore.QPointF(0, 0)), self.from_px(QtCore.QPointF(self.width(), self.height()))
        for s, color in ((step, "#232a34"), (step * 10, "#303947")):
            lines = [QtCore.QLineF(self.to_px((k * s, y0)), self.to_px((k * s, y1)))
                     for k in range(math.ceil(x0 / s), math.floor(x1 / s) + 1)]
            lines += [QtCore.QLineF(self.to_px((x0, k * s)), self.to_px((x1, k * s)))
                      for k in range(math.ceil(y0 / s), math.floor(y1 / s) + 1)]
            pt.setPen(self._pen(color))
            pt.drawLines(lines)

    def _axes(self):
        """(tên trục, hướng trên màn hình) của các trục nhìn thấy trong khung này."""
        for k, name in enumerate("XYZ"):
            d = (self.rot[0][k], self.rot[1][k])
            if math.hypot(*d) > 0.08:
                yield name, d

    def _paint_axes(self, pt):
        o = self.to_px((0, 0))
        reach = 2 * (self.width() + self.height()) + abs(o.x()) + abs(o.y())
        for name, d in self._axes():
            c = QtGui.QColor(AXIS_COLORS[name])
            c.setAlpha(90)
            pt.setPen(self._pen(c))
            v = QtCore.QPointF(d[0], -d[1]) * reach
            pt.drawLine(o - v, o + v)

    def _paint_origin(self, pt):
        """Gốc toạ độ: vòng tròn ở (0, 0) và mũi tên chiều dương của từng trục."""
        o = self.to_px((0, 0))
        for name, d in self._axes():
            v = QtCore.QPointF(d[0], -d[1]) * 46
            n = QtCore.QPointF(-v.y(), v.x()) * 0.09
            tip = o + v
            pt.setPen(self._pen(AXIS_COLORS[name], 2))
            pt.setBrush(QtGui.QColor(AXIS_COLORS[name]))
            pt.drawLine(o, tip)
            pt.drawPolygon(QtGui.QPolygonF([tip + v * 0.18, tip + n, tip - n]))
            pt.drawText(tip + v * 0.38 + QtCore.QPointF(-4, 5), name)
        pt.setPen(self._pen("#ffffff", 1.6))
        pt.setBrush(QtGui.QColor(theme.VIEW2D_BG))
        pt.drawEllipse(o, 5, 5)
        pt.drawLine(o - QtCore.QPointF(9, 0), o + QtCore.QPointF(9, 0))
        pt.drawLine(o - QtCore.QPointF(0, 9), o + QtCore.QPointF(0, 9))
        pt.setBrush(Q.NoBrush)

    def _paint_marks(self, pt):
        for i in self.engine.selection if self.engine.ask is None else ():
            e = self.engine.design.ent(i) if isinstance(i, int) else None
            if e and e.view == self.view:
                pt.setPen(self._pen("#1e3a8a"))
                pt.setBrush(QtGui.QColor(CHOSEN))
                for g in sk.grips(e.cur)[:200]:
                    c = self.to_px(g)
                    pt.drawRect(QtCore.QRectF(c.x() - 4, c.y() - 4, 8, 8))
        pt.setBrush(Q.NoBrush)
        corner = self._box
        a = self.engine.ask
        if corner is None and a is not None and a.kind == "corner" and a.base:
            corner = a.base
        if corner is not None:
            p, q = self.to_px(corner), self.to_px(self.mouse)
            crossing = q.x() < p.x()
            c = QtGui.QColor("#22c55e" if crossing else "#3b82f6")
            pt.setPen(self._pen(c, 1, Q.DashLine if crossing else Q.SolidLine))
            c.setAlpha(45)
            pt.setBrush(c)
            pt.drawRect(QtCore.QRectF(p, q).normalized())
            pt.setBrush(Q.NoBrush)
        if self.track:
            pt.setPen(self._pen("#34d399", 1, Q.DotLine))
            pt.drawLine(self.to_px(self.track), self.to_px(self.mouse))
        if self.snapped and self.inside:
            self._paint_snap(pt)

    def _paint_snap(self, pt):
        kind, p = self.snapped
        c = self.to_px(p)
        x, y, r = c.x(), c.y(), 7
        pt.setPen(self._pen("#34d399", 2))
        if kind in ("END", "ORG"):
            pt.drawRect(QtCore.QRectF(x - r, y - r, 2 * r, 2 * r))
        elif kind == "MID":
            pt.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y - r), QtCore.QPointF(x + r, y + r), QtCore.QPointF(x - r, y + r)]))
        elif kind == "QUA":
            pt.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y - r), QtCore.QPointF(x + r, y), QtCore.QPointF(x, y + r),
                                            QtCore.QPointF(x - r, y)]))
        elif kind == "INT":
            pt.drawLine(QtCore.QPointF(x - r, y - r), QtCore.QPointF(x + r, y + r))
            pt.drawLine(QtCore.QPointF(x - r, y + r), QtCore.QPointF(x + r, y - r))
        elif kind == "PER":
            pt.drawPolyline([QtCore.QPointF(x - r, y - r), QtCore.QPointF(x - r, y + r), QtCore.QPointF(x + r, y + r)])
            pt.drawPolyline([QtCore.QPointF(x - r, y), QtCore.QPointF(x, y), QtCore.QPointF(x, y + r)])
        else:
            pt.drawEllipse(c, r, r)
        pt.drawText(QtCore.QPointF(x + 12, y + 20), tr(SNAP_NAMES[kind]))

    def _paint_cursor(self, pt):
        c = self.to_px(self.mouse)
        a = self.engine.ask
        pt.setPen(self._pen("#aab4c0"))
        arm = 34
        if a is None or a.kind in ("point", "corner"):
            pt.drawLine(QtCore.QPointF(c.x() - arm, c.y()), QtCore.QPointF(c.x() + arm, c.y()))
            pt.drawLine(QtCore.QPointF(c.x(), c.y() - arm), QtCore.QPointF(c.x(), c.y() + arm))
        if a is None or a.kind in ("select", "pick"):
            pt.drawRect(QtCore.QRectF(c.x() - 5, c.y() - 5, 10, 10))
        typed = self.host.typed()
        text = typed
        if not typed and a is not None and a.kind == "point" and a.base:
            d = sk.sub(self.mouse, a.base)
            text = f"{math.hypot(*d):.3f} < {math.degrees(math.atan2(d[1], d[0])) % 360:.1f}°"
        if text:
            box = QtGui.QFontMetricsF(pt.font()).boundingRect(text).adjusted(-6, -3, 6, 3)
            box.moveTopLeft(c + QtCore.QPointF(16, -34))
            pt.fillRect(box, QtGui.QColor(theme.ACCENT_SOFT if typed else theme.SURFACE))
            pt.setPen(QtGui.QColor(theme.TEXT))
            pt.drawText(box, Q.AlignCenter, text)

    def _paint_turned(self, pt):
        c = self.rot.T @ np.array([*self.center, 0.0])
        parts = tuple(p for p in self.engine.design.parts if p.visible and ds.solid(p).shape is not None)
        dpr = self.devicePixelRatioF()
        img = self.host.shade.image(parts, self.rot, c, self.scale * dpr, round(self.width() * dpr), round(self.height() * dpr))
        if img is not None:
            pt.drawImage(self.rect(), img)
        self._paint_axes(pt)
        pt.setPen(self._pen(SKETCH, 1.2))
        for e in self.engine.design.ents:
            f = np.array(ds.frame(e.view))
            pts = (sk.points(e.cur) @ f[:2]) @ self.rot.T
            pt.drawPolyline([self.to_px(p) for p in pts])
        if img is None:                                      # máy không dựng được ảnh 3D: vẽ cạnh khối
            for p in parts:
                self._paint_wire(pt, p)
        self._paint_origin(pt)
        pt.setPen(QtGui.QColor(theme.TEXT_MUTED))
        pt.drawText(self.rect().adjusted(8, 6, -8, -6), Q.AlignBottom | Q.AlignLeft,
                    tr("Đang xem 3D. Gọi lệnh vẽ là tự về hình chiếu bằng."))

    def _paint_wire(self, pt, part):
        from ..core.step_part import _sharp_pairs
        v, t = ds.mesh(part)
        key = ("wire", part.id)
        if key not in self._cache:
            self._cache[key] = np.array(_sharp_pairs(v, t), int).reshape(-1, 2)
        p = v @ self.rot.T
        pt.setPen(self._pen(part.color, 1.2))
        pt.drawLines([QtCore.QLineF(self.to_px(p[a]), self.to_px(p[b])) for a, b in self._cache[key]])
