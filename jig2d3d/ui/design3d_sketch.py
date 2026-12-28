"""Phần vẽ sketch của cửa sổ Thiết kế 3D (`DesignWindow` kế thừa `SketchMixin`): công cụ vẽ, bắt điểm, chọn / kéo nét, dán từ AutoCAD.

Chia việc: `design3d_sketch_tools.py` hình học từng công cụ; `design3d_sketch_snap.py` bắt điểm, đường gióng;
`design3d_sketch_live.py` thứ chạy theo con trỏ; `design3d_sketch_ops.py` Trim, Offset, Mirror, Move…; `design3d_dim.py`
kích thước và quan hệ; `design3d_sketch_input.py` ô gõ số cạnh con trỏ; `design3d_sketch_panel.py` bảng bên trái.

Nét của sketch vẽ bằng VTK, chỉ dựng lại khi sketch đổi (`_draw_sketch`). Những thứ chạy theo con trỏ (nét đang vẽ, dấu bắt điểm,
đường gióng, số) vẽ đè bằng QPainter (`_paint_live`), nên rê chuột không phải dựng lại hình.
"""
from __future__ import annotations

import logging
import math
import os
from collections import Counter
from dataclasses import replace

import numpy as np
from PySide6 import QtCore, QtWidgets

from ..core import part3d as p3
from ..core import sketch_geo as sk
from ..core import sketch_rules as sr
from ..core.safe_file import why
from ..core.sketch_geo import SketchError
from ..i18n import tr
from . import busy
from . import design3d_dim as dd
from . import design3d_sketch_tools as st
from . import design3d_view as dv
from .design3d_cmd import Cmd
from .design3d_dim import DimMixin
from .design3d_panels import fmt
from .design3d_sketch_input import CursorInput
from .design3d_sketch_live import LiveMixin, points
from .design3d_sketch_ops import BY_NUMBER, PICK_FIRST, OpsMixin
from .design3d_sketch_panel import SketchPanel
from .design3d_sketch_snap import REAL, SnapMixin, snaps_of

LOG = logging.getLogger("jig2d3d")
CTRL, SHIFT = QtCore.Qt.ControlModifier, QtCore.Qt.ShiftModifier
AWAKE = 4                                                   # số điểm vừa rê qua còn được dùng để gióng


def _tool(key: str, icon: str, text: str, tip: str = "") -> Cmd:
    return Cmd("t_" + key, icon, text, tip, lambda w: w.set_tool(key), True)


def _op(key: str, text: str, tip: str) -> Cmd:
    return Cmd("sk_" + key, "d3_sk_" + key, text, tip, lambda w: w.start_op(key))


SKETCH_CMDS = (
    _tool("select", "d3_select", "Chọn", "Chọn, kéo nét (Esc)"),
    _tool("line", "d3_line", "Line", "Đường thẳng nối tiếp (L). Đang vẽ mà đưa con trỏ về điểm cuối rồi kéo ra, hoặc bấm A: vẽ cung tiếp tuyến"),
    _tool("center", "d3_center", "Centerline", "Đường tâm, là nét phụ: làm trục xoay, trục đối xứng (I)"),
    _tool("rect", "d3_rect", "Corner Rectangle", "Chữ nhật theo 2 góc (R)"),
    _tool("rect_center", "d3_sk_rect_center", "Center Rectangle", "Chữ nhật theo tâm và 1 góc"),
    _tool("rect3", "d3_sk_rect3", "3 Point Rectangle", "Chữ nhật xiên: 1 cạnh rồi bề rộng"),
    _tool("circle", "d3_circle", "Circle", "Đường tròn theo tâm (C)"),
    _tool("circle3", "d3_sk_circle3", "Perimeter Circle", "Đường tròn qua 3 điểm"),
    _tool("arc_center", "d3_sk_arc_center", "Centerpoint Arc", "Cung theo tâm, điểm đầu, điểm cuối"),
    _tool("arc_tangent", "d3_sk_arc_tangent", "Tangent Arc", "Cung tiếp tuyến với nét có sẵn, bắt đầu từ đầu nét đó"),
    _tool("arc", "d3_arc", "3 Point Arc", "Cung qua 3 điểm (A)"),
    _tool("slot", "d3_sk_slot", "Straight Slot", "Rãnh thẳng 2 đầu tròn: 2 tâm rồi bề rộng"),
    _tool("slot_arc", "d3_sk_slot_arc", "Arc Slot", "Rãnh cong: tâm, 2 đầu, rồi bề rộng"),
    _tool("polygon", "d3_sk_polygon", "Polygon", "Đa giác đều (P); số cạnh ở bảng bên trái"),
    _tool("dim", "d3_sk_dim", "Smart Dimension", "Kích thước: bấm 1 nét hoặc 2 thứ, bấm chỗ đặt số, nhập số (D)"),
    _tool("fillet", "d3_sk_fillet", "Sketch Fillet", "Bo góc của nét: bấm vào góc"),
    _tool("chamfer", "d3_sk_chamfer", "Sketch Chamfer", "Vát góc của nét: bấm vào góc"),
    _tool("trim", "d3_trim", "Trim", "Cắt bỏ khúc nét: bấm vào khúc đó, hoặc giữ chuột quét qua (T)"),
    _tool("extend", "d3_sk_extend", "Extend", "Kéo dài nét tới nét gần nhất (E)"),
    _tool("offset", "d3_sk_offset", "Offset Entities", "Nét song song cách đều (O)"),
    Cmd("aux", "d3_sk_aux", "Construction", "Đổi nét đang chọn thành nét phụ / nét thường (X)", lambda w: w.toggle_aux()),
    _op("mirror", "Mirror Entities", "Đối xứng nét đang chọn qua 1 đường"),
    _op("linear", "Linear Sketch Pattern", "Nhân bản nét đang chọn theo hàng và cột"),
    _op("circular", "Circular Sketch Pattern", "Nhân bản nét đang chọn quanh 1 tâm"),
    _op("move", "Move Entities", "Dời nét đang chọn (M)"),
    _op("copy", "Copy Entities", "Chép nét đang chọn sang chỗ khác"),
    _op("rotate", "Rotate Entities", "Xoay nét đang chọn quanh 1 điểm"),
    _op("scale", "Scale Entities", "Phóng to / thu nhỏ nét đang chọn"),
    _op("convert", "Convert Entities", "Lấy cạnh hoặc mặt của khối, hoặc nét của sketch khác, chiếu lên mặt đang vẽ"),
    Cmd("sk_relation", "d3_sk_relation", "Add Relation", "Thêm quan hệ (ngang, song song, bằng nhau…) cho thứ đang chọn",
        lambda w: w.relation_menu()),
    Cmd("sk_relations", "d3_sk_shown", "Hiện quan hệ", "Hiện / ẩn các ô ký hiệu quan hệ cạnh nét", lambda w: w.toggle_relations(), True),
    Cmd("sk_chain", "d3_sk_chain", "Select Chain", "Chọn cả chuỗi nét nối nhau (hoặc bấm đúp vào nét)", lambda w: w.select_chain()),
    Cmd("sk_all", "d3_sk_all", "Chọn tất cả", "Ctrl+A", lambda w: w.select_all()),
    Cmd("sk_delete", "d3_sk_delete", "Xoá nét / quan hệ", "Xoá nét, kích thước hoặc quan hệ đang chọn (Delete)", lambda w: w.delete_chosen()),
)
SKETCH_BAR = ("t_select", ("sk_chain", "sk_all"), None, "t_dim", ("sk_relation", "sk_relations"), None,
              ("t_line", "t_center"), ("t_rect", "t_rect_center", "t_rect3"), ("t_circle", "t_circle3"),
              ("t_arc_center", "t_arc_tangent", "t_arc"), ("t_slot", "t_slot_arc"), "t_polygon", None,
              ("t_fillet", "t_chamfer"), ("t_trim", "t_extend"), "t_offset", "sk_convert", None,
              "sk_mirror", ("sk_linear", "sk_circular"), ("sk_move", "sk_copy", "sk_rotate", "sk_scale"), "aux")
KEYS = {"L": "t_line", "I": "t_center", "R": "t_rect", "C": "t_circle", "A": "t_arc", "P": "t_polygon", "D": "t_dim", "T": "t_trim",
        "E": "t_extend", "O": "t_offset", "M": "sk_move", "X": "aux"}


class SketchMixin(SnapMixin, LiveMixin, DimMixin, OpsMixin):
    def _reset_draw(self):
        self.tool = "select"
        self.pts: list = []                                 # các điểm đã bấm của nét đang vẽ
        self.caught: list = []                              # loại bắt điểm của từng điểm trong `pts`
        self.given: list = []                               # số đã gõ cho điểm vừa đặt (None = theo con trỏ)
        self.chosen: set = set()                            # số thứ tự các nét đang chọn
        self.refs: list = []                                # các điểm đang chọn: (số thứ tự nét, 's' | 'e' | 'c') hoặc gốc
        self.at = None                                      # điểm đã bắt dưới con trỏ
        self.kind = ""                                      # loại bắt điểm
        self.hot: int | None = None                         # nét dưới con trỏ
        self.guides: list = []                              # đường gióng đang hiện: (điểm, điểm)
        self.awake: list = []                               # điểm vừa rê qua, dùng để gióng
        self.live: list = []                                # nét xem trước
        self.gone = None                                    # nét sắp bị Trim (phần còn lại nằm trong `live`)
        self.bend = False                                   # Line đang vẽ cung tiếp tuyến
        self.way = 0.0                                      # góc đã rê quanh tâm cung (rad, âm = theo chiều kim đồng hồ)
        self._left = False                                  # con trỏ đã rời xa điểm vừa đặt
        self.ready = False                                  # phép sửa đã có đủ nét, đang chờ điểm / số
        self._mouse = QtCore.QPointF()
        self._press = None                                  # (điểm màn hình, đầu nét đang kéo, sketch trước khi kéo, điểm trên mặt vẽ)
        self._box = None                                    # khung chọn: 2 góc px
        self._swept = None                                  # Power Trim: điểm trước đó của vệt chuột
        self.entry: CursorInput | None = None               # ô gõ số cạnh con trỏ
        self.geo: tuple = ()                                # các nét, không kèm cờ nét phụ
        self.bad: set = set()                               # ràng buộc đang mâu thuẫn
        self._hist: list = []                               # (nét, ràng buộc) trước mỗi bước
        self._future: list = []
        self._reset_dims()
        if not hasattr(self, "opt"):
            self.opt = st.Options()
            self.show_relations = self.settings.value("design_relations", "1") != "0"

    def _open_sketch(self, s: p3.Sketch):
        self._reset_draw()
        self.mode, self.sketch, self._was = "sketch", s, self.part.items
        self.sel = []
        panel = SketchPanel(s.name, self.opt)
        queued = QtCore.Qt.QueuedConnection
        panel.accepted.connect(self.finish_sketch)
        panel.rejected.connect(self.cancel_sketch)
        panel.typed.connect(self._typed)
        panel.edited.connect(self._edited, queued)
        panel.aux_clicked.connect(self.toggle_aux, queued)
        panel.relation_clicked.connect(self.add_relation, queued)
        panel.rule_deleted.connect(self.drop_rule, queued)
        panel.rule_hovered.connect(self._hover_rule)
        panel.dim_edited.connect(self._panel_dim, queued)
        panel.driven_clicked.connect(self.set_driven, queued)
        panel.option_changed.connect(self._option_changed)
        panel.apply_clicked.connect(self._confirm_op, queued)
        self._show_panel(panel)
        self.rebuild()
        self.frame = p3.resolve(s.plane, self.body.planes)
        self._model_snaps = self._find_model_snaps()
        self.view.overlay.put("sk_rules", self._paint_rules)
        self.view.overlay.put("sk_live", self._paint_live)
        self.acts["sk_relations"].setChecked(self.show_relations)
        self.set_tool("select" if s.curves else "line")
        self.normal_to()

    # ------------------------------------------------------------------ đổi sketch, hoàn tác
    def _remember(self, before: p3.Sketch):
        self._hist.append((before.curves, before.rules))
        self._future.clear()

    def set_curves(self, curves, keep: bool = False, rules=None, live: bool = False):
        """Đổi nét của sketch đang vẽ. rules: ràng buộc đi kèm (None: dò lại theo nét). keep: không ghi thêm 1 bước hoàn tác.
        live: đang kéo chuột, chỉ vẽ lại phần cần thiết."""
        curves, old = tuple(curves), self.sketch
        if rules is None:
            rules = old.rules and sr.carry(tuple(c for c, _ in old.curves), tuple(c for c, _ in curves), old.rules)
        if curves == old.curves and tuple(rules) == old.rules:
            return
        if not keep:
            self._remember(old)
        if len(rules) != len(old.rules):
            self.rule = self.hot_rule = None
        self.sketch = replace(old, curves=curves, rules=tuple(rules))
        self.chosen = {i for i in self.chosen if i < len(curves)}
        self.refs = [r for r in self.refs if r[0] < len(curves)]
        self.hot = None
        self._draw_sketch(live)

    def sketch_step(self, src: list, dst: list):
        """Hoàn tác / làm lại 1 bước khi đang vẽ: nét và ràng buộc đi cùng nhau."""
        if src:
            dst.append((self.sketch.curves, self.sketch.rules))
            curves, rules = src.pop()
            self.sketch = replace(self.sketch, curves=curves, rules=rules)
            self._drop_pick()
            self._stop()
            self._draw_sketch()
            self.view.render()

    def _flagged(self, geo) -> tuple:
        """Gắn lại cờ nét phụ cho hình vừa giải (cùng số nét)."""
        return tuple((c, a) for c, (_, a) in zip(geo, self.sketch.curves))

    def _drop_pick(self):
        self.chosen, self.refs, self.rule = set(), [], None

    # ------------------------------------------------------------------ vẽ
    def _draw_sketch(self, live: bool = False):
        """Vẽ lại sketch đang vẽ và tính sẵn dữ liệu để bắt điểm / chọn. live: bỏ phần tính vùng kín và bảng bên trái."""
        f, curves, n = self.frame, self.sketch.curves, len(self.sketch.curves)
        self.geo = geo = tuple(c for c, _ in curves)
        paths = [points(c) for c in geo]
        self._segs = np.vstack([np.column_stack((p[:-1], p[1:])) for p in paths]) if paths else np.zeros((0, 4))
        self._owner = np.repeat(np.arange(n), [len(p) - 1 for p in paths]) if paths else np.zeros(0, int)
        self._boxes = np.array([(*p.min(axis=0), *p.max(axis=0)) for p in paths]).reshape(-1, 4)
        for k, c in enumerate(geo):                         # cung phình ra ngoài đường gấp khúc 1 chút
            if c[0] != "L":
                self._boxes[k] += np.array((-1, -1, 1, 1)) * c[2] * 0.001
        self._snaps = [s for c in geo for s in snaps_of(c)]
        self._snap_xy = np.array([p for _, p in self._snaps]).reshape(-1, 2)
        ends = [(p, (k, "se"[j])) for k, c in enumerate(geo) for j, p in enumerate(sk.ends(c))]
        self._end_xy = np.array([p for p, _ in ends]).reshape(-1, 2)
        dots = ends + [(c[1], (k, "c")) for k, c in enumerate(geo) if c[0] != "L"]
        self._dot_xy, self._dot_refs = np.array([p for p, _ in dots]).reshape(-1, 2), [r for _, r in dots]
        if not live:
            self.bad = set()
            try:
                self._full = sr.status(geo, self.sketch.rules) if geo else (set(), False)
            except SketchError as e:
                self._full, self.bad = (set(), False), set(getattr(e, "bad", ()))
        hurt = {i for k in self.bad for i, _ in self.sketch.rules[k].at}
        groups = {"line": [], "full": [], "bad": [], "aux": [], "chosen": []}
        dash = self.view.per_px() * 9
        done = self._full[0]
        for i, ((_, aux), p) in enumerate(zip(curves, paths)):
            q = f.to3d(p)
            name = "chosen" if i in self.chosen else "bad" if i in hurt else "aux" if aux else "full" if i in done else "line"
            groups[name] += dv.dashed(q, dash) if aux else [q]
        for name, color, width in (("line", dv.LINE, 2.2), ("full", dd.full_color(), 2.2), ("bad", dd.BAD, 2.4), ("aux", dv.AUX, 1.6),
                                   ("chosen", dv.EDGE_HOVER, 3.5)):
            self.view.put_lines("cur_" + name, groups[name], color, width)
        self.view.overlay.update()
        if live:
            return
        r = self.view.reach * 0.35
        self.view.put_lines("cur_axis", [f.to3d([(0, 0), (r, 0)]), f.to3d([(0, 0), (0, r)])], "#d01818", 1.5)
        prof = p3.profile(curves)
        self.view.put_points("cur_open", f.to3d(prof.open) if prof.open else [], dv.OPEN, 9)
        self._fill_panel(prof)
        self._rubber()

    def _fill_panel(self, prof):
        curves, rules, one = self.sketch.curves, self.sketch.rules, None
        if len(self.chosen) == 1 and not self.refs:
            one = curves[next(iter(self.chosen))][0]
        picked = set(self._picked_refs())
        whole = {i for i, part in picked if not part and i >= 0}
        near = [(k, r) for k, r in enumerate(rules)
                if k == self.rule or any(ref in picked or ref[0] in whole for ref in r.at)] if picked or self.rule is not None else []
        self.panel.set_curve(one, len(self.chosen) + len(self.refs), bool(self.chosen) and all(curves[i][1] for i in self.chosen))
        self.panel.set_rules([(k, r, sr.measure(self.geo, r) if r.kind in sr.DIMS else None) for k, r in near], self.rule, self.relation_kinds())
        text = tr("{n} nét, {k} vùng kín.", n=len(curves), k=len(prof.regions))
        if prof.open:
            text += "\n" + tr("Chấm đỏ: {n} chỗ nét chưa nối kín hoặc chia nhánh.", n=len(prof.open))
        self.panel.info.setText(text)
        self.panel.set_status("over" if self.bad else "full" if self._full[1] and curves else "under" if curves else "")
        self._tell()

    def _tell(self):
        """Góc phải dòng trạng thái: toạ độ con trỏ, loại bắt điểm, sketch đã đủ kích thước chưa."""
        state = {"full": "Fully Defined", "under": "Under Defined", "over": "Over Defined"}.get(self.panel.state, "")
        x, y = self.at or (0.0, 0.0)
        text = f"X {fmt(round(x, 3))}", f"Y {fmt(round(y, 3))}", self.kind and tr(self.kind), state and tr(state)
        self.where.setText("   ".join(filter(None, text)))

    def _clear_sketch_layers(self):
        for name in ("cur_line", "cur_full", "cur_bad", "cur_aux", "cur_chosen", "cur_axis", "cur_open"):
            self.view.put(name, None)
        for name in ("sk_rules", "sk_live"):
            self.view.overlay.put(name, None)

    def toggle_relations(self):
        self.show_relations = not self.show_relations
        self.settings.setValue("design_relations", "1" if self.show_relations else "0")
        self.acts["sk_relations"].setChecked(self.show_relations)
        self.view.overlay.update()

    # ------------------------------------------------------------------ mở / đóng công cụ
    def set_tool(self, tool: str):
        self._stop()
        self.tool, self.ready = tool, tool in PICK_FIRST and bool(self.chosen)
        self.acts["t_" + tool if "t_" + tool in self.acts else "t_select"].setChecked(True)
        if tool not in ("select", "offset") and tool not in PICK_FIRST:
            self._drop_pick()
        self.refs = []
        if tool == "convert":
            self._convert_ready()
        self.hot = self.hot_rule = None
        self.panel.set_tool(tool, self.ready)
        self._draw_sketch()
        self.view.render()
        self.view.canvas.setFocus()

    def start_op(self, key: str):
        if self.mode != "sketch":
            return
        self.start_mirror() if key == "mirror" else self.set_tool(key)

    def _stop(self):
        """Bỏ nét / kích thước đang làm dở, vẫn giữ công cụ."""
        self.pts, self.caught, self.bend, self.given = [], [], False, []
        self.dim_refs, self.dim_live = [], None
        self.guides = []
        self._press = self._rule_press = self._box = self._swept = None
        self._close_entry()

    def _busy(self) -> bool:
        return bool(self.pts or self.dim_refs or self.entry is not None)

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
        self._stop()
        self.close_number()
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
        """Delete: xoá quan hệ / kích thước đang chọn, hoặc các nét đang chọn."""
        if self.rule is not None:
            self.drop_rule(self.rule)
            return
        gone = self.chosen
        self._drop_pick()
        if gone:
            self.set_curves(x for i, x in enumerate(self.sketch.curves) if i not in gone)
        self.view.render()

    def select_all(self):
        self._pick_only(set(range(len(self.geo))))

    def _pick_only(self, ids: set):
        if self.tool not in PICK_FIRST or self.ready:
            self.set_tool("select")
        self._drop_pick()
        self.chosen = ids
        self._draw_sketch()
        self.view.render()

    def select_chain(self):
        """Select Chain: thêm mọi nét nối tiếp với nét đang chọn."""
        if not self.chosen:
            self.say(tr("Chọn 1 nét trước."), "warning")
            return
        self._pick_only(self._chain(self.chosen))

    def _chain(self, start, fork: bool = False) -> set:
        """Các nét nối nhau qua đầu nét, bắt đầu từ `start`; tới chỗ chia nhánh thì dừng (fork = True: đi qua cả chỗ chia nhánh)."""
        at = Counter()
        node = [[_cell(p) for p in sk.ends(c)] for c in self.geo]
        meet: dict = {}
        for i, ks in enumerate(node):
            for k in ks:
                meet.setdefault(k, []).append(i)
                at[k] += 1
        todo, got = list(start), set()
        while todo:
            i = todo.pop()
            if i not in got:
                got.add(i)
                todo += [j for k in node[i] if fork or at[k] == 2 for j in meet[k]]
        return got

    # ------------------------------------------------------------------ sửa số ở bảng bên trái
    def _edited(self, new):
        """Sửa số của nét đang chọn ở bảng bên trái."""
        if self.mode != "sketch" or len(self.chosen) != 1:
            return
        i, rules = next(iter(self.chosen)), self.sketch.rules
        try:
            geo = sk.replace_curve(self.geo, i, new)
            if rules:                                       # nét có sẵn kích thước thì chính kích thước đó đổi theo
                own = {k for k, r in enumerate(rules) if r.kind in sr.DIMS and not r.driven and all(ref[0] == i for ref in r.at)}
                rules = tuple(replace(r, value=sr.measure(geo, r)) if k in own else r for k, r in enumerate(rules))
                geo = sr.solve(geo, rules)
            self.set_curves(self._flagged(geo), rules=rules)
        except SketchError as e:
            self.panel.error.setText(tr(str(e)))
            return
        self.panel.error.clear()
        self.view.render()

    def _panel_dim(self, k: int, v: float):
        if self.mode == "sketch" and k < len(self.sketch.rules):
            self.set_dim(k, self.sketch.rules[k], v)

    def _hover_rule(self, k: int):
        self.hot_rule = k if k >= 0 else None
        self.view.overlay.update()

    def _option_changed(self):
        self._rubber()

    # ------------------------------------------------------------------ số và điểm
    def _labels(self) -> tuple:
        """Tên các số nhập được lúc này."""
        t = self.tool
        if t in st.NEEDS:
            return st.labels(t, len(self.pts), self.bend)
        if t == "offset" and self.chosen:
            return ("Khoảng cách",)
        if t in PICK_FIRST and self.pts:
            return {"move": ("ΔX", "ΔY"), "copy": ("ΔX", "ΔY"), "rotate": ("Góc",), "scale": ("Tỉ lệ",)}.get(t, ())
        return ()

    def _numbers(self, p) -> list:
        if p is None:
            return []
        if self.tool in st.NEEDS:
            return st.numbers(self.tool, self.pts, p, self.bend, self.way < 0)
        return [self._offset_gap(p)] if self.tool == "offset" else self._op_values(p)

    def _locked(self, live: list) -> list:
        """Số đang chạy, thay bằng số người dùng đang gõ ở ô cạnh con trỏ."""
        typed = self.entry.values() if self.entry is not None and not self.entry.delta else []
        return [typed[k] if k < len(typed) and typed[k] is not None else v for k, v in enumerate(live)]

    def _aim(self, p):
        """Điểm sẽ đặt: theo con trỏ, hoặc theo số đang gõ dở."""
        if self.entry is None or not self.pts:
            return p
        v = self.entry.values()
        if self.entry.delta:
            a = self.pts[-1]
            return tuple(a[k] + v[k] if v[k] is not None else p[k] for k in (0, 1))
        return st.target(self.tool, self.pts, self._locked(self._numbers(p)), p, self.way < 0) if any(x is not None for x in v) else p

    def _point(self, p):
        """Bấm 1 điểm bằng công cụ vẽ hiện tại."""
        t, p = self.tool, sk.P(*p)
        final = len(self.pts) + 1 == st.NEEDS[t]
        kind = self.kind if self.at is not None and sk.dist(p, self.at) < 1e-9 else ""
        if not self.pts:
            self.pts, self.caught = [p], [kind]
        elif not final:
            if sk.dist(self.pts[-1], p) > 1e-6:
                self.pts.append(p)
                self.caught.append(kind)
                self.way = 0.0 if len(self.pts) == 2 else self.way
                self._last_spin = sk.angle(self.pts[0], p)
        else:
            try:
                got = st.build_shape(t, self.pts, p, self.opt, self.geo, self.bend, self.way < 0)
            except SketchError as e:
                self.say(tr(str(e)), "warning")
                got = []
            if not got:
                self.given = []
                return
            closing = t == "line" and len(self._end_xy) and bool((np.hypot(*(self._end_xy - p).T) < 1e-6).any())
            pts, bend, snaps = self.pts, self.bend, [*zip(self.caught, self.pts), (kind, p)]
            self.bend = self._left = False
            self.pts, self.caught = ([p], [kind]) if t == "line" and not closing else ([], [])
            self._add_shape(t, pts, got, snaps)
        self.given = []
        self.panel.clear_numbers()
        self.panel.set_labels(self._labels())
        self._rubber()

    def _track_spin(self, p):
        """Cung theo tâm, rãnh cong: cộng dồn góc con trỏ đã rê, nên quét quá 180° vẫn đúng chiều người dùng rê."""
        if self.tool in ("arc_center", "slot_arc") and len(self.pts) == 2:
            now = sk.angle(self.pts[0], p)
            self.way = min(max(self.way + math.remainder(now - self._last_spin, sk.TAU), -sk.TAU), sk.TAU)
            self._last_spin = now

    def _add_shape(self, t: str, pts: list, got: list, snaps: list):
        """Ghi hình vừa vẽ vào sketch, kèm quan hệ tự nhận và kích thước cho số đã gõ."""
        n, given = len(self.geo), [v is not None for v in self.given] + [False, False]
        more = st.helpers(t, pts, got)
        geo = (*self.geo, *got, *more)
        free = bool(QtWidgets.QApplication.keyboardModifiers() & CTRL)          # giữ Ctrl: vẽ tự do, không tự gắn quan hệ
        rules = self.sketch.rules
        if not free:
            centre = None
            if t == "rect_center":
                d = [k for k, q in enumerate(self._dot_xy) if sk.dist(q, pts[0]) < 1e-6]
                centre = sr.ORIGIN if math.hypot(*pts[0]) < 1e-6 else self._dot_refs[d[0]] if d else None
            new = [*sr.auto(geo, range(n, n + len(got)), snaps), *st.links(t, n, got, centre)]
            rules = self.safe_rules(geo, rules, new)
        for refs, at in st.typed_dims(t, len(pts), given, n, got):
            r = sr.make_dim(geo, list(refs), at)
            if r is not None:
                rules = self.safe_rules(geo, rules, [r])
        aux = t == "center"
        self.set_curves((*self.sketch.curves, *((c, aux) for c in got), *((c, True) for c in more)), rules=rules)

    def _typed(self, xy, nums):
        """Enter ở ô số (bảng trái hoặc cạnh con trỏ): ô trống lấy theo con trỏ."""
        p, t = self.at or (0.0, 0.0), self.tool
        have = any(v is not None for v in nums)
        if t == "offset":
            if have and nums[0] > 0:
                self._place_offset(nums[0], p)
        elif t in PICK_FIRST:
            if have and self.pts:
                live = self._op_values(p)
                self._op_apply([n if n is not None else live[k] if k < len(live) else 0.0 for k, n in enumerate(nums)][:max(len(live), 1)])
        elif t in st.NEEDS:
            try:
                if any(v is not None for v in xy):
                    p = tuple(v if v is not None else p[k] for k, v in enumerate(xy))
                elif self.pts and have:
                    live = self._numbers(p)
                    p = st.target(t, self.pts, [n if n is not None else live[k] if k < len(live) else 0.0 for k, n in enumerate(nums)], p,
                                  self.way < 0)
                    self.given = list(nums)
                elif self.at is None:
                    return
                self._point(tuple(round(v, 9) for v in p))
            except SketchError as e:
                self.given = []
                self.say(tr(str(e)), "warning")
        self.view.render()
        self.view.canvas.setFocus()

    def _open_entry(self, text: str) -> bool:
        """Gõ số khi đang ở khung hình: mở ô nhập ngay cạnh con trỏ."""
        names = self._labels()
        if not names:
            return False
        self._close_entry()
        self.entry = CursorInput(self.view.canvas, self._mouse, names, self._numbers(self.at), text,
                                 can_delta=bool(self.pts) and self.tool in ("line", "center"))
        self.entry.accepted.connect(self._entry_done)
        self.entry.closed.connect(self._close_entry)
        self.entry.changed.connect(self._rubber)
        self._rubber()
        return True

    def _entry_done(self, v: list, delta: bool):
        self._close_entry()
        if self.tool in st.NEEDS and not self.pts:
            self._typed(v, [None, None])
        elif delta:
            a, p = self.pts[-1], self.at or self.pts[-1]
            self._typed([a[k] + v[k] if v[k] is not None else p[k] for k in (0, 1)], [None, None])
        else:
            self._typed([None, None], v)

    def _close_entry(self):
        if self.entry is not None:
            e, self.entry = self.entry, None
            e.shut()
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
        """Đọc nét ở luồng nền rồi đưa vào sketch, đúng toạ độ UCS. Quan hệ duy nhất tự gắn là đồng tâm (lỗ bậc)."""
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
        self.set_curves((*self.sketch.curves, *got.curves), rules=(*self.sketch.rules, *st.concentric([c for c, _ in got.curves], n)))
        self._drop_pick()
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

    # ------------------------------------------------------------------ chuột (cửa sổ chính chuyển sang khi đang vẽ sketch)
    def sketch_press(self, pos, more: bool, double: bool):
        self._mouse = QtCore.QPointF(pos)
        if double and self.sketch_double(pos):
            return
        t = self.tool
        if t == "dim":
            self._dim_pick(pos)
            return
        if not self._busy() and self._rule_down(pos):       # chữ kích thước, ký hiệu quan hệ: bấm được ở mọi công cụ
            return
        p, kind = self._snap(pos)
        if p is None:
            return
        self.at, self.kind = p, kind
        self._track_spin(p)
        if t in st.NEEDS:
            self._point(self._aim(p) if self.entry is not None else p)
            self._close_entry()
        elif t == "select" or (t in PICK_FIRST and not self.ready):
            self._press_select(pos, more or t != "select")
            return
        else:
            self._press_step(t, pos, p)
        self.view.render()

    def _press_step(self, t: str, pos, p):
        """Bấm chuột trong các công cụ sửa nét."""
        raw = self.view.on_plane(pos, self.frame)
        i = self._curve_at(raw, self.view.per_px() * dv.SNAP_PX)
        if t == "trim":
            self._press, self._swept = (pos, None, self.sketch, raw), raw
            if i is not None:
                self.trim_at(i, raw, keep=True)
        elif t == "extend" and i is not None:
            got = self._extended(i, raw)
            if isinstance(got, str):
                self.say(tr(got), "warning")
            else:
                self.say("")
                self._swap_geo((*self.geo[:i], got, *self.geo[i + 1:]))
        elif t in ("fillet", "chamfer"):
            q = self._corner_at(pos)
            if q is None:
                self.say(tr("Bấm vào góc, chỗ 2 nét nối nhau."), "warning")
            else:
                self._cut_corner(q)
        elif t == "offset":
            if not self.chosen:
                if i is not None:
                    self.chosen = self._chain({i}) if self.opt.chain else {i}
                    self._draw_sketch()
                    self.panel.set_labels(self._labels())
            else:
                self._place_offset(self._locked([self._offset_gap(p)])[0], p)
                self._close_entry()
        elif t == "convert":
            self._convert(pos)
        elif t == "mirror":
            if i is None or self.geo[i][0] != "L":
                self.say(tr("Bấm vào 1 đường thẳng để làm trục đối xứng."), "warning")
            else:
                self._mirror(i)
        elif t in PICK_FIRST:                               # Move, Copy, Rotate, Scale, Pattern
            if not self.pts or t in BY_NUMBER:
                self.pts = [sk.P(*p)]
                self.panel.set_labels(self._labels())
                self._rubber()
            else:
                self._op_apply(self._locked(self._op_values(p)))
                self._close_entry()

    def _press_select(self, pos, more: bool):
        raw = self.view.on_plane(pos, self.frame)
        dot = self._dot_at(raw)
        hit = self._curve_at(raw, self.view.per_px() * dv.SNAP_PX)
        grip = None
        if self.tool == "select" and dot is not None and (dot != sr.ORIGIN or hit is None):
            grip = dot if dot != sr.ORIGIN and not more else None
            self.refs = [r for r in self.refs if r != dot] if more and dot in self.refs else [*(self.refs if more else ()), dot]
            self.chosen = self.chosen if more else set()
        elif hit is not None:
            if more:
                self.chosen = self.chosen ^ {hit}
            elif hit not in self.chosen:                    # đã chọn sẵn cả nhóm: giữ nhóm để kéo cùng lúc
                self.chosen, self.refs = {hit}, []
            grip = (hit, "") if not more else None
        elif not more:
            self.chosen, self.refs = set(), []
        self.rule = None
        self._press = (pos, grip, self.sketch, raw)
        self._draw_sketch()
        self.view.render()

    def sketch_move(self, pos, held: bool):
        self._mouse = QtCore.QPointF(pos)
        if held and self._rule_press is not None:
            self._rule_drag(pos)
            return
        p, kind = self._snap(pos)
        if p is None:
            return
        self.at, self.kind = p, kind
        self._track_spin(p)
        if held and self._press is not None:
            if self.tool == "trim":
                self._sweep(self.view.on_plane(pos, self.frame))
                self.view.render()
            else:
                self._drag(pos, p)
            return
        if kind in REAL and p not in self.awake:
            self.awake = [*self.awake, p][-AWAKE:]
        t = self.tool
        self.hot_rule = self._rule_at(pos) if not self._busy() else None
        raw = self.view.on_plane(pos, self.frame)
        self.hot = None
        if self.hot_rule is None and (t not in st.NEEDS and t not in ("fillet", "chamfer", "convert")):
            self.hot = self._curve_at(raw, self.view.per_px() * dv.SNAP_PX)
        if t == "line" and self.pts and self.geo:
            self._maybe_bend(raw)
        if t == "dim":
            self._dim_move(pos)
        self._tell()
        self.panel.live(p, self._numbers(p))
        if self.entry is not None:
            self.entry.live(self._numbers(p))
        self._rubber()

    def _maybe_bend(self, p):
        """Line: đưa con trỏ về lại điểm vừa đặt rồi kéo ra thì đổi qua lại giữa đường thẳng và cung tiếp tuyến."""
        d = sk.dist(p, self.pts[-1]) / self.view.per_px()
        if d > 24:
            self._left = True
        elif d < 7 and self._left:
            self._left = False
            self._toggle_bend()

    def _toggle_bend(self):
        if any(sk.dist(self.pts[-1], q) < 1e-6 for q in self._end_xy):          # phải có nét để tiếp tuyến theo
            self.bend = not self.bend
            self._close_entry()
            self.panel.set_labels(self._labels())

    def _drag(self, pos, p):
        """Kéo điểm / nét (các nét nối nhau và ràng buộc đi theo) hoặc kéo khung chọn."""
        start, grip, before, raw = self._press
        if (pos - start).manhattanLength() < 5:
            return
        if grip is None:
            self._box = (start, QtCore.QPointF(pos))
            self.view.overlay.update()
            return
        try:
            new = self._dragged(grip, before, raw, p)
        except SketchError:
            return
        self.set_curves(tuple((c, a) for c, (_, a) in zip(new, before.curves)), keep=True, rules=before.rules, live=True)
        self.view.render()

    def _dragged(self, grip, before, raw, p) -> tuple:
        """Hình khi điểm / nét `grip` bị kéo tới p."""
        old, (i, part) = tuple(c for c, _ in before.curves), grip
        many = not part and len(self.chosen) > 1
        if before.rules and not many:
            near = self._chain([i], fork=True)
            if any(j in near for r in before.rules for j, _ in r.at):
                return tuple(sr.solve(old, before.rules, (grip, sk.P(*p))))
        if not part:
            c, d = old[i], sk.sub(p, raw)
            if c[0] == "C" and not many:                    # kéo đường tròn: đổi bán kính, như SolidWorks
                r = sk.dist(c[1], p)
                if r < 1e-3:
                    raise SketchError("Bán kính phải lớn hơn 0.")
                return (*old[:i], ("C", c[1], r), *old[i + 1:])
            ids = self.chosen if many else {i}
            new = list(old)
            for q in {_cell(e): e for j in ids for e in sk.ends(old[j])}.values():
                new = sk.move_vertex(new, q, sk.add(q, d), skip=ids)
            for j in ids:
                new[j] = sk.move(old[j], d)
            return tuple(sr.solve(new, before.rules)) if before.rules else tuple(new)
        if part == "c":
            c = old[i]
            q = sk.P(*p) if c[0] == "C" else sk.add(c[1], sk.sub(p, raw))
            new = sk.move(c, sk.sub(q, c[1]))
            return (*old[:i], new, *old[i + 1:]) if c[0] == "C" else tuple(sk.replace_curve(old, i, new))
        return tuple(sk.move_vertex(old, sk.at(old[i], 0 if part == "s" else 1), p))

    def sketch_release(self, pos, mods):
        if self._rule_press is not None:
            self._rule_up()
            return
        if self._press is None:
            return
        start, grip, before, raw = self._press
        self._press = self._swept = self._box = None
        if self.sketch is not before and (grip is not None or self.tool == "trim"):
            if self.sketch.curves != before.curves:         # cả lần kéo / quét là 1 bước hoàn tác
                self._remember(before)
        elif (pos - start).manhattanLength() >= 5 and self.tool != "trim":
            self._pick_box(start, pos, raw, bool(mods & (CTRL | SHIFT)))
        elif grip is not None and not grip[1] and not mods & (CTRL | SHIFT) and len(self.chosen) > 1:
            self.chosen = {grip[0]}                         # bấm (không kéo) vào 1 nét của nhóm: chỉ còn nét đó
        self._draw_sketch()
        self.view.render()

    def _pick_box(self, start, pos, raw, more: bool):
        now = self.view.on_plane(pos, self.frame)
        if now is None:
            return
        lo, hi = np.minimum(raw, now), np.maximum(raw, now)
        cross = pos.x() < start.x()                         # kéo phải -> trái: chạm khung là chọn
        b = self._boxes
        got = set(np.flatnonzero((b[:, :2] >= lo).all(axis=1) & (b[:, 2:] <= hi).all(axis=1)).tolist())
        if cross:
            for i in np.flatnonzero((b[:, :2] <= hi).all(axis=1) & (b[:, 2:] >= lo).all(axis=1)):
                if int(i) not in got and _crosses(points(self.geo[i]), lo, hi):
                    got.add(int(i))
        self.chosen = self.chosen | got if more else got

    def sketch_double(self, pos) -> bool:
        """Bấm đúp: sửa kích thước, dừng Line, hoặc chọn cả chuỗi nét."""
        self._mouse = QtCore.QPointF(pos)
        if not self.pts:
            k = self._rule_at(pos)
            if k is not None and self.sketch.rules[k].kind in sr.DIMS:
                self._rule_press = None
                self.dim_refs, self.dim_live = [], None
                self.edit_dim(k)
                return True
        if self.tool == "line" and self.pts:
            self._stop()
            self._rubber()
            return True
        if self.tool == "select":
            i = self._curve_at(self.view.on_plane(pos, self.frame), self.view.per_px() * dv.SNAP_PX)
            if i is not None:
                self._press = None
                self._pick_only(self._chain({i}))
                return True
        return False

    def sketch_right(self, pos) -> bool:
        """Chuột phải: dừng nét đang vẽ, hoặc xong bước chọn nét của Mirror / Move…; không có gì dở thì False (hiện menu)."""
        if self._busy():
            self._stop()
            self.panel.set_labels(self._labels())
            self._rubber()
            return True
        if self.tool in PICK_FIRST:
            self._confirm_op()
            return True
        if self.tool == "offset" and self.chosen:
            self.chosen = set()
            self._draw_sketch()
            self.view.render()
            return True
        return False

    def _confirm_op(self):
        """Enter / chuột phải / nút Áp dụng của các phép sửa cần chọn nét trước."""
        t = self.tool
        if t not in PICK_FIRST:
            return
        if not self.ready:
            if not self.chosen:
                self.say(tr("Chưa chọn nét nào."), "warning")
                return
            self.ready = True
            self.panel.set_tool(t, True)
            self._rubber()
        elif t in BY_NUMBER:
            self._op_apply([])
            self.view.render()

    def sketch_menu(self, pos) -> list:
        """Mục của menu chuột phải, hợp với thứ dưới con trỏ / đang chọn."""
        if pos is not None and self.tool == "select":
            k = self._rule_at(pos)
            p = self.view.on_plane(pos, self.frame)
            i = self._curve_at(p, self.view.per_px() * dv.SNAP_PX) if k is None else None
            if k is not None:
                self._drop_pick()
                self.rule = k
            elif i is not None and i not in self.chosen:
                self._drop_pick()
                self.chosen = {i}
            self._draw_sketch()
            self.view.render()
        if self.rule is not None:
            return ["sk_delete", "sk_relations", None, "t_dim", None, "done"]
        if self.chosen or self.refs:
            out = ["t_dim", "sk_relation", None]
            if self.chosen:
                out += ["sk_chain", "aux", "t_offset", "sk_mirror", "sk_linear", "sk_circular", None,
                        "sk_move", "sk_copy", "sk_rotate", "sk_scale", None, "sk_delete"]
            return [*out, None, "done"]
        head = ["t_select", None] if self.tool != "select" else []
        return [*head, "t_line", "t_center", "t_rect", "t_circle", "t_arc", "t_slot", None, "t_dim", "t_trim", "sk_convert", None, "paste",
                "sk_all", "sk_relations", None, "done"]

    def sketch_key(self, ev) -> bool:
        """Phím ở khung hình khi đang vẽ; True = đã dùng."""
        k, Q, text = ev.key(), QtCore.Qt, ev.text()
        if ev.modifiers() & CTRL:
            if k == Q.Key_A:
                self.select_all()
                return True
            return False
        if k == Q.Key_Escape:
            return self._escape_sketch()
        if k in (Q.Key_Return, Q.Key_Enter):
            if self.tool in PICK_FIRST and not self.pts or self.tool in BY_NUMBER:
                self._confirm_op()
                return True
            return self.sketch_right(None) if self._busy() else False
        if k == Q.Key_Delete:
            self.delete_chosen()
            return True
        if k == Q.Key_Tab:
            return self._open_entry("")
        if text and text in "0123456789.-":
            return self._open_entry(text)
        if k == Q.Key_A and self.tool == "line" and self.pts:                    # như SolidWorks: A đổi thẳng <-> cung khi đang vẽ
            self._toggle_bend()
            self._rubber()
            return True
        key = KEYS.get(chr(k)) if 65 <= k <= 90 and not ev.modifiers() & (SHIFT | Q.AltModifier) else None
        if key:
            self.acts[key].trigger()
        return bool(key)

    def _escape_sketch(self) -> bool:
        """Esc lùi 1 nấc: bỏ số đang gõ -> thôi nét đang vẽ -> công cụ Chọn -> bỏ chọn."""
        if self.entry is not None:
            self._close_entry()
            self._rubber()
        elif self._busy():
            self.sketch_right(None)
        elif self.tool != "select":
            self.chosen = set()
            self.set_tool("select")
        else:
            self._drop_pick()
            self._draw_sketch()
            self.view.render()
            self.view.canvas.setFocus()
        return True


def _cell(p) -> tuple:
    return round(p[0], 3) + 0.0, round(p[1], 3) + 0.0


def _crosses(q, lo, hi) -> bool:
    """Đường gấp khúc có chạm khung chữ nhật không."""
    import shapely
    return bool(shapely.LineString(q).intersects(shapely.box(*lo, *hi))) if len(q) > 1 else False
