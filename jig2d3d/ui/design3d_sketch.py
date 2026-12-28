"""Phần vẽ sketch của cửa sổ Thiết kế 3D (`DesignWindow` kế thừa `SketchMixin`): công cụ vẽ, bắt điểm, chọn / kéo nét, dán từ AutoCAD."""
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
from .design3d_panels import fmt
from .design3d_sketch_panel import SketchPanel

LOG = logging.getLogger("jig2d3d")


def _tool(key: str, icon: str, text: str, tip: str = "") -> Cmd:
    return Cmd("t_" + key, icon, text, tip, lambda w: w.set_tool(key), True)


SKETCH_CMDS = (
    _tool("select", "d3_select", "Chọn"), _tool("line", "d3_line", "Đường thẳng"), _tool("center", "d3_center", "Đường tâm"),
    _tool("rect", "d3_rect", "Chữ nhật"), _tool("circle", "d3_circle", "Đường tròn"), _tool("arc", "d3_arc", "Cung 3 điểm"),
    _tool("trim", "d3_trim", "Trim"),
    Cmd("aux", "d3_center", "Nét phụ", "Đổi nét đang chọn thành nét phụ / nét thường", lambda w: w.toggle_aux()),
)
SKETCH_BAR = ("t_select", ("t_line", "t_center"), "t_rect", "t_circle", "t_arc", None, "t_trim", "aux")


class SketchMixin:
    def _reset_draw(self):
        self.tool = "select"
        self.pts: list = []                                 # các điểm đã bấm của nét đang vẽ
        self.chosen: set = set()                            # số thứ tự các nét đang chọn
        self.at = None                                      # điểm đã bắt dưới con trỏ
        self._press = None                                  # (điểm màn hình, đầu nét đang kéo, nét trước khi kéo)
        self._hist: list = []
        self._future: list = []

    def _open_sketch(self, s: p3.Sketch):
        self._reset_draw()
        self.mode, self.sketch, self._was = "sketch", s, self.part.items
        self.sel = []
        panel = SketchPanel(s.name)
        panel.accepted.connect(self.finish_sketch)
        panel.rejected.connect(self.cancel_sketch)
        panel.typed.connect(self._typed)
        panel.edited.connect(self._edited, QtCore.Qt.QueuedConnection)
        panel.aux_clicked.connect(self.toggle_aux, QtCore.Qt.QueuedConnection)
        self._show_panel(panel)
        self.rebuild()
        self.frame = p3.resolve(s.plane, self.body.planes)
        self._model_snaps = self._find_model_snaps()
        self.set_tool("select" if s.curves else "line")
        self.normal_to()

    def _find_model_snaps(self) -> np.ndarray:
        """Đỉnh và tâm lỗ của khối, chiếu lên mặt vẽ: bắt điểm được như nét của sketch."""
        if self.view.view is None:
            return np.zeros((0, 2))
        pts = []
        for path, (a, m, b) in self.view.view.edges:
            pts += [a, b]
            if len(path) > 2:                               # cạnh cong: thử tâm của cung
                q = np.array([path[0], path[len(path) // 3], path[2 * len(path) // 3]])
                u, v = q[1] - q[0], q[2] - q[0]
                n = np.cross(u, v)
                if n @ n > 1e-9:
                    c = q[0] + (np.cross(n, u) * (v @ v) + np.cross(v, n) * (u @ u)) / (2 * n @ n)
                    r = np.linalg.norm(path - c, axis=1)
                    if np.ptp(r) < 0.05:
                        pts.append(c)
            else:
                pts.append(m)
        return np.unique(np.round(self.frame.to2d(pts), 6), axis=0)

    def set_curves(self, curves, keep: bool = False):
        """Đổi nét của sketch đang vẽ; keep: không ghi thêm 1 bước hoàn tác (đang kéo chuột)."""
        curves = tuple(curves)
        if curves == self.sketch.curves:
            return
        if not keep:
            self._hist.append(self.sketch.curves)
            self._future.clear()
        self.sketch = replace(self.sketch, curves=curves)
        self.chosen = {i for i in self.chosen if i < len(curves)}
        self._draw_sketch()

    def _draw_sketch(self):
        """Vẽ lại sketch đang vẽ và tính sẵn dữ liệu để bắt điểm / chọn."""
        f, curves = self.frame, self.sketch.curves
        paths = [sk.points(c) for c, _ in curves]
        self._segs = np.vstack([np.column_stack((p[:-1], p[1:])) for p in paths]) if paths else np.zeros((0, 4))
        self._owner = np.repeat(np.arange(len(paths)), [len(p) - 1 for p in paths]) if paths else np.zeros(0, int)
        self._snaps = [(k, p) for c, _ in curves for k, p in sk.snaps(c)]
        self._snap_xy = np.array([p for _, p in self._snaps]).reshape(-1, 2)
        dash = self.view.per_px() * 9
        groups = {"line": [], "aux": [], "chosen": []}
        for i, ((_, aux), p) in enumerate(zip(curves, paths)):
            q = f.to3d(p)
            groups["chosen" if i in self.chosen else "aux" if aux else "line"] += dv.dashed(q, dash) if aux else [q]
        self.view.put_lines("cur_line", groups["line"], dv.LINE, 2.2)
        self.view.put_lines("cur_aux", groups["aux"], dv.AUX, 1.6)
        self.view.put_lines("cur_chosen", groups["chosen"], dv.EDGE_HOVER, 3.5)
        r = self.view.reach * 0.35
        self.view.put_lines("cur_axis", [f.to3d([(0, 0), (r, 0)]), f.to3d([(0, 0), (0, r)])], "#d01818", 1.5)
        prof = p3.profile(curves)
        self.view.put_points("cur_open", f.to3d(prof.open) if prof.open else [], dv.OPEN, 9)
        one = next(iter(self.chosen)) if len(self.chosen) == 1 else None
        self.panel.set_curve(curves[one][0] if one is not None else None, len(self.chosen),
                             bool(self.chosen) and all(curves[i][1] for i in self.chosen))
        text = tr("{n} nét, {k} vùng kín.", n=len(curves), k=len(prof.regions))
        if prof.open:
            text += "\n" + tr("Chấm đỏ: {n} chỗ nét chưa nối kín hoặc chia nhánh.", n=len(prof.open))
        self.panel.info.setText(text)
        self._rubber()

    def _clear_sketch_layers(self):
        for name in ("cur_line", "cur_aux", "cur_chosen", "cur_axis", "cur_open", "rubber", "snap", "box"):
            self.view.put(name, None)

    def set_tool(self, tool: str):
        self.tool, self.pts = tool, []
        self.acts["t_" + tool].setChecked(True)
        if tool != "select":
            self.chosen = set()
        self.panel.set_tool(tool)
        self._draw_sketch()
        self.view.render()
        self.view.canvas.setFocus()

    def finish_sketch(self):
        """Xong sketch: ghi vào cây lệnh, rồi làm tiếp bước đang chờ (nếu có)."""
        s, pending = self.sketch, self.pending
        if not s.curves:
            if pending:
                self.say(tr("Sketch chưa có nét nào."), "warning")
                return
            self.cancel_sketch()
            return
        self._leave_sketch()
        self.part.put(s)
        if pending:
            self.pending = None
            self._begin(pending[0], pending[1], s.id)
        else:
            self.sel = [("sketch", s.id)]
            self.rebuild()

    def cancel_sketch(self):
        self.pending = None
        self._leave_sketch()
        self.rebuild()

    def _leave_sketch(self):
        self._clear_sketch_layers()
        self._show_panel(None)
        self.mode, self.sketch, self.frame = "idle", None, None
        self._reset_draw()
        self.where.clear()
        self.say("")

    def toggle_aux(self):
        if self.mode == "sketch" and self.chosen:
            c = self.sketch.curves
            to = not all(c[i][1] for i in self.chosen)
            self.set_curves((x, to if i in self.chosen else a) for i, (x, a) in enumerate(c))
            self.view.render()

    def delete_chosen(self):
        gone, self.chosen = self.chosen, set()
        self.set_curves(x for i, x in enumerate(self.sketch.curves) if i not in gone)
        self.view.render()

    def _replaced(self, curves):
        """Ghép lại cờ nét phụ cho danh sách nét đã sửa."""
        return tuple((c, a) for c, (_, a) in zip(curves, self.sketch.curves))

    def _edited(self, new):
        """Sửa số của nét đang chọn ở bảng bên trái."""
        if self.mode != "sketch" or len(self.chosen) != 1:
            return
        try:
            self.set_curves(self._replaced(sk.replace_curve([c for c, _ in self.sketch.curves], next(iter(self.chosen)), new)))
        except SketchError as e:
            self.panel.error.setText(tr(str(e)))
            return
        self.panel.error.clear()
        self.view.render()

    # --- bắt điểm và vẽ
    def _snap(self, pos):
        """(điểm, loại bắt điểm) dưới con trỏ."""
        p = self.view.on_plane(pos, self.frame)
        if p is None:
            return None, ""
        reach = self.view.per_px() * dv.SNAP_PX
        best = (reach, None, "")
        if math.hypot(*p) < reach:
            best = (math.hypot(*p) * 0.5, (0.0, 0.0), "GỐC")
        for xy, name in ((self._snap_xy, None), (self._model_snaps, "KHỐI")):
            if len(xy):
                d = np.hypot(*(xy - p).T)
                k = int(np.argmin(d))
                if d[k] < best[0]:
                    best = (float(d[k]), sk.P(*xy[k]), name or self._snaps[k][0])
        if best[1] is not None:
            return best[1], best[2]
        if self.pts and self.tool in ("line", "center"):    # tự bắt ngang / dọc
            a = self.pts[-1]
            if abs(p[1] - a[1]) < reach * 0.6:
                return (p[0], a[1]), "NGANG"
            if abs(p[0] - a[0]) < reach * 0.6:
                return (a[0], p[1]), "DỌC"
        near = self._curve_at(p, reach * 0.7)
        if near is not None and self.tool not in ("trim", "select"):
            return sk.nearest(self.sketch.curves[near][0], p)[1], "NÉT"
        return p, ""

    def _curve_at(self, p, reach: float) -> int | None:
        if not len(self._segs):
            return None
        a, d = self._segs[:, :2], self._segs[:, 2:] - self._segs[:, :2]
        t = np.clip(((np.array(p) - a) * d).sum(axis=1) / np.maximum((d * d).sum(axis=1), 1e-18), 0, 1)
        dist = np.hypot(*(a + d * t[:, None] - p).T)
        k = int(np.argmin(dist))
        return int(self._owner[k]) if dist[k] <= reach else None

    def _shape_to(self, p) -> list:
        """Nét đang vẽ nếu bấm điểm p lúc này."""
        a = self.pts
        if not a or p is None or sk.dist(a[-1], p) < 1e-6:
            return []
        try:
            if self.tool in ("line", "center"):
                return [("L", a[-1], sk.P(*p))]
            if self.tool == "rect":
                return sk.rectangle(a[0], p)
            if self.tool == "circle":
                return [("C", a[0], sk.dist(a[0], p))]
            if self.tool == "arc":
                return [("L", a[0], sk.P(*p))] if len(a) == 1 else [sk.arc3(a[0], p, a[1])]
        except SketchError:
            pass
        return []

    def _numbers(self, p) -> list:
        if not self.pts or p is None:
            return []
        a = self.pts[-1]
        if self.tool in ("line", "center"):
            return [sk.dist(a, p), math.degrees(sk.angle(a, p))]
        if self.tool == "rect":
            return [abs(p[0] - a[0]), abs(p[1] - a[1])]
        return [2 * sk.dist(a, p)] if self.tool == "circle" else []

    def _rubber(self):
        """Nét đang vẽ dở đi theo con trỏ + dấu bắt điểm."""
        self.view.put_lines("rubber", dv.curve_paths(self._shape_to(self.at), self.frame), dv.EDGE_HOVER, 2)

    def _point(self, p):
        """Bấm 1 điểm bằng công cụ vẽ hiện tại."""
        if self.tool == "trim":
            i = self._curve_at(p, self.view.per_px() * dv.SNAP_PX)
            if i is not None:
                c = self.sketch.curves
                left = sk.trim(c[i][0], p, [x for j, (x, _) in enumerate(c) if j != i])
                new = [(y, c[i][1]) for x in left for y in sk.split(x)]
                self.set_curves((*c[:i], *new, *c[i + 1:]))
            return
        got = self._shape_to(p)
        if self.tool == "arc" and len(self.pts) < 2:
            if not self.pts or sk.dist(self.pts[0], p) > 1e-6:
                self.pts.append(sk.P(*p))
        elif not self.pts:
            self.pts = [sk.P(*p)]
        elif got:
            closing = self.tool == "line" and any(sk.dist(p, e) < 1e-6 for c, _ in self.sketch.curves for e in sk.ends(c))
            self.pts = [sk.P(*p)] if self.tool == "line" and not closing else []
            self.set_curves((*self.sketch.curves, *((c, self.tool == "center") for c in got)))
        self.panel.clear_numbers()
        self._rubber()

    def _typed(self, xy, nums):
        """Enter ở ô số: ô trống lấy theo con trỏ."""
        p = self.at or (0.0, 0.0)
        if any(v is not None for v in xy):
            p = tuple(v if v is not None else p[k] for k, v in enumerate(xy))
        elif self.pts and any(v is not None for v in nums):
            a, live = self.pts[-1], self._numbers(p)
            v = [n if n is not None else live[k] if k < len(live) else 0.0 for k, n in enumerate(nums)]
            if self.tool in ("line", "center"):
                p = sk.polar(a, v[0], math.radians(v[1]))
            elif self.tool == "rect":
                p = (a[0] + math.copysign(v[0], p[0] - a[0] or 1), a[1] + math.copysign(v[1], p[1] - a[1] or 1))
            elif self.tool == "circle":
                p = (a[0] + v[0] / 2, a[1])
        elif self.at is None:
            return
        self._point(tuple(round(v, 9) for v in p))
        self.view.render()
        self.view.canvas.setFocus()

    # ------------------------------------------------------------------ dán từ AutoCAD
    def paste(self):
        """Ctrl+V: nét vừa Ctrl+C trong AutoCAD vào sketch đang vẽ; chưa mở sketch thì hỏi mặt trước."""
        from ..core import cad_paste as cp
        if self.mode == "feature":
            return
        mime = QtWidgets.QApplication.clipboard().mimeData()
        names = [f for f in (mime.formats() if mime else ()) if cp.has_clip([f])]
        if not names:
            self.say(tr("Chưa có hình AutoCAD để dán. Chọn hình trong AutoCAD, bấm Ctrl+C rồi quay lại đây bấm Ctrl+V."), "warning")
            return
        if self.mode != "sketch":
            self._sketch_for(("paste",))
            return
        self._take(tr("Đang lấy hình từ AutoCAD..."), lambda data={f: bytes(mime.data(f)) for f in names}: cp.read_clip(data))

    def _sketch_for(self, pending):
        plane = self._picked_plane()
        if plane is None:
            self._ask_plane(pending)
        else:
            self.pending = pending
            self._new_sketch(plane)

    def import_file(self, path: str = ""):
        from ..core import cad_paste as cp
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Nhập DXF / DWG"), str(self.settings.value("design_dxf", "")),
                                                            "CAD (*.dxf *.dwg)")
        if not path:
            return
        self.settings.setValue("design_dxf", os.path.dirname(path))
        if self.mode != "sketch":
            plane = self._picked_plane() or p3.Plane(p3.BASE["TOP"])
            self.pending = None
            self._new_sketch(plane)
        self._take(tr("Đang đọc bản vẽ..."), lambda: cp.read_file(path))

    def _take(self, text: str, read):
        """Đọc nét ở luồng nền rồi đưa vào sketch, đúng toạ độ UCS."""
        try:
            got = busy.run(self, text, read)
        except SketchError as e:
            self.warn(tr(str(e)))
            return
        except Exception as e:
            LOG.exception("Lỗi lấy nét từ AutoCAD")
            self.warn(why(e))
            return
        if not got.curves:
            self.warn(tr("Không có nét vẽ nào để đưa vào."))
            return
        self.set_tool("select")
        n = len(self.sketch.curves)
        self.set_curves((*self.sketch.curves, *got.curves))
        self.chosen = set(range(n, len(self.sketch.curves)))
        self._draw_sketch()
        self.normal_to()
        lost = ", ".join(f"{k} {t}" for t, k in sorted(got.skipped.items()))
        note = " " + tr("Không lấy: {list}.", list=lost) if lost else ""
        if got.ucs is None:
            self.warn(tr("Không hỏi được UCS từ AutoCAD (AutoCAD đã đóng bản vẽ, hoặc chạy bằng quyền khác), nên nét được đặt theo gốc "
                         "World (WCS). Hãy kiểm tra lại vị trí."))
            self.say(tr("Đã dán {n} nét theo gốc World.", n=len(got.curves)) + note, "warning")
            return
        o, a = got.ucs.org, math.degrees(math.atan2(got.ucs.x[1], got.ucs.x[0]))
        self.say(tr("Đã đưa vào {n} nét, giữ vị trí theo UCS (gốc UCS ở X {x}, Y {y} của World, xoay {a}°).", n=len(got.curves),
                    x=fmt(o[0]), y=fmt(o[1]), a=fmt(round(a, 3))) + note)

    # --- chuột (cửa sổ chính chuyển sang khi đang vẽ sketch)
    def sketch_press(self, pos, more: bool, double: bool):
        p, _ = self._snap(pos)
        if p is None:
            return
        if self.tool != "select":
            if double and self.tool == "line":
                self.pts = []
            else:
                self.at = p
                self._point(p)
            self.view.render()
            return
        raw = self.view.on_plane(pos, self.frame)
        hit = self._curve_at(raw, self.view.per_px() * dv.SNAP_PX)
        grip = next((e for c, _ in self.sketch.curves for e in (*sk.ends(c), *((c[1],) if c[0] == "C" else ()))
                     if sk.dist(e, p) < 1e-9), None) if not more else None
        self._press = (pos, grip, self.sketch.curves, raw)
        if hit is not None:
            self.chosen = self.chosen ^ {hit} if more else {hit}
        elif not more and grip is None:
            self.chosen = set()
        self._draw_sketch()
        self.view.render()

    def sketch_move(self, pos, held: bool):
        p, kind = self._snap(pos)
        if p is None:
            return
        self.at = p
        if held and self._press is not None:
            self._drag(pos, p)
            return
        self.where.setText(f"X {fmt(round(p[0], 3))}   Y {fmt(round(p[1], 3))}   {tr(kind) if kind else ''}")
        self.panel.live(p, self._numbers(p))
        show = kind and self.tool not in ("trim",)
        self.view.put_points("snap", self.frame.to3d([p]) if show else [], "#e91e63", 12)
        self._rubber()
        self.view.render()

    def _drag(self, pos, p):
        """Kéo đầu nét (các nét nối nhau đi theo) hoặc kéo khung chọn."""
        start, grip, before, raw = self._press
        if (pos - start).manhattanLength() < 5:
            return
        if grip is None:
            now = self.view.on_plane(pos, self.frame)
            box = [raw, (now[0], raw[1]), now, (raw[0], now[1]), raw]
            self.view.put_lines("box", [self.frame.to3d(box)], dv.EDGE_SEL if pos.x() > start.x() else dv.ADD, 1.5)
            self.view.render()
            return
        old = [c for c, _ in before]
        try:
            new = sk.move_vertex(old, grip, p)
        except SketchError:
            return
        new = [("C", sk.P(*p), c[2]) if c[0] == "C" and sk.dist(c[1], grip) < 1e-9 else c for c in new]
        self.set_curves(tuple((c, a) for c, (_, a) in zip(new, before)), keep=True)
        self.view.render()

    def sketch_release(self, pos, mods):
        if self._press is None:
            return
        start, grip, before, raw = self._press
        self._press = None
        self.view.put("box", None)
        if grip is not None:
            if self.sketch.curves != before:                # cả lần kéo là 1 bước hoàn tác
                self._hist.append(before)
                self._future.clear()
        elif (pos - start).manhattanLength() >= 5:
            now = self.view.on_plane(pos, self.frame)
            lo, hi = np.minimum(raw, now), np.maximum(raw, now)
            cross = pos.x() < start.x()                     # kéo phải -> trái: chạm khung là chọn
            got = set()
            for i, (c, _) in enumerate(self.sketch.curves):
                q = sk.points(c)
                inside = ((q >= lo) & (q <= hi)).all(axis=1)
                if inside.all() or (cross and (inside.any() or _crosses(q, lo, hi))):
                    got.add(i)
            more = bool(mods & (QtCore.Qt.ControlModifier | QtCore.Qt.ShiftModifier))
            self.chosen = self.chosen | got if more else got
        self._draw_sketch()
        self.view.render()


def _crosses(q, lo, hi) -> bool:
    """Đường gấp khúc có đi ngang qua khung chữ nhật không (các đỉnh đều nằm ngoài)."""
    import shapely
    return bool(shapely.LineString(q).intersects(shapely.box(*lo, *hi))) if len(q) > 1 else False
