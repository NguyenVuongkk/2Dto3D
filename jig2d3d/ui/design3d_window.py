"""Cửa sổ Thiết kế 3D, dùng như SolidWorks: cây lệnh bên trái, 1 khung 3D, chọn mặt -> vẽ sketch -> Extrude / Revolve -> Fillet /
Chamfer. Sketch dán thẳng từ AutoCAD, vị trí theo gốc UCS (`core/cad_paste.py`). Lõi dựng khối ở `core/part3d.py`.

Trạng thái (`self.mode`): 'idle' xem / chọn; 'plane' đang chờ chọn mặt vẽ; 'sketch' đang vẽ; 'feature' đang nhập thông số 1 bước.
`self.pending` = việc làm tiếp sau khi có mặt vẽ / vẽ xong sketch: ('extrude' | 'revolve', cắt?) hoặc ('paste',).

Cửa sổ ghép từ các phần: vẽ sketch (`design3d_sketch`), dựng khối (`design3d_feature`), xem / đo / mặt cắt (`design3d_look`), thanh nổi và
menu (`design3d_menu`), file (`design3d_files`); ở đây là khung, cây lệnh, chọn, chuột / phím.
"""
from __future__ import annotations

import os
from dataclasses import replace

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import cad_console, cad_paste
from ..core import part3d as p3
from ..core import sketch_geo as sk
from ..core.sketch_geo import SketchError
from ..i18n import Bind, tr
from . import design3d_view as dv
from . import theme
from .design3d_bars import Ribbon, two_lines
from .design3d_cmd import EVALUATE_BAR, NOT_REPEATED, QUICK_BAR, SHELL_CMDS, STYLES, VIEW_KEYS
from .design3d_feature import FEATURE_BAR, FEATURE_CMDS, FROM_SKETCH, FeatureMixin
from .design3d_files import FileMixin
from .design3d_gesture import GestureDialog, GestureRing, store
from .design3d_look import LookMixin
from .design3d_menu import MenuMixin
from .design3d_panels import fmt
from .design3d_popup import Floating, NumberPopup
from .design3d_sketch import SKETCH_BAR, SKETCH_CMDS, SketchMixin
from .design3d_tree import FeatureTree
from .icons import load_icon

TITLE = "Thiết kế 3D"
PLANES = {"FRONT": "Mặt trước (Front – XZ)", "TOP": "Mặt bằng (Top – XY)", "RIGHT": "Mặt phải (Right – YZ)"}
TABS = ("Features", "Sketch", "Evaluate")
IDLE_KEYS = ("new", "open", "step", "block", "edit", "hide", "suppress", "rename", "roll_before", "roll_here", "roll_end")
HINTS = {
    "idle": "Bấm vào mặt / cạnh để chọn, bấm đúp để sửa. Giữ chuột phải rồi kéo: chọn nhanh lệnh. S: bảng lệnh. Phím cách: hướng nhìn.",
    "plane": "Bấm vào 1 mặt gốc hoặc 1 mặt phẳng của khối để đặt sketch (Esc để thôi).",
    "sketch": "Đang vẽ sketch. Chuột phải: dừng nét / menu. Giữ chuột phải rồi kéo: đổi công cụ. Bấm ✓ khi xong.",
    "feature": "Nhập số hoặc kéo trên hình. Enter: xong. Esc: bỏ.",
}


class DesignWindow(SketchMixin, FeatureMixin, LookMixin, MenuMixin, FileMixin, QtWidgets.QMainWindow):
    closed = QtCore.Signal()

    def __init__(self, parent=None, settings=None):
        super().__init__(parent, QtCore.Qt.Window)
        self.settings = settings or QtCore.QSettings("jig2d3d", "jig2d3d")
        self.tx = Bind()
        self.part = p3.Part()
        self.body = p3.Body()
        self.mode, self.pending = "idle", None
        self.sel: list = []                                 # [('face' | 'edge', số) | ('plane', khoá) | ('sketch' | 'step', mã)]
        self.hover = None
        self.planes_on: set | None = None                   # mặt gốc người dùng bật; None = tự động (chưa có khối thì hiện)
        self.shows = {k: bool(int(self.settings.value("design_show_" + k, 1))) for k in ("sketches", "origin")}
        self.panel = None
        self.number: NumberPopup | None = None              # ô nhập số nổi đang mở
        self.sketch: p3.Sketch | None = None                # sketch đang vẽ
        self.frame: p3.Frame | None = None
        self._was: tuple = ()                               # cây lệnh trước khi vào sketch, để Huỷ
        self.draft: p3.Feature | None = None
        self._makers = self._surfaces = None                # (lưới, …): nhớ bước tạo ra từng mặt / mặt để đo
        self._sketch_hits: list = []                        # (mã sketch, đường 3D) đang hiện, để bấm chọn
        self._last: dict = {}                               # trạng thái -> lệnh vừa dùng
        self._wheel = 0.0
        self._tab_mode = "idle"
        self._opened = False
        self._reset_draw()
        self.resize(1360, 850)
        self.setAcceptDrops(True)
        self.view = dv.Viewport(self)
        style = str(self.settings.value("design_style", "edges"))
        self.view.style = style if "s_" + style in STYLES else "edges"
        self._make_tools()
        self._make_acts()
        self._make_floats()
        self._make_popups()
        self.ring = GestureRing(self)
        self._make_side()
        split = QtWidgets.QSplitter()
        split.addWidget(self.side)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        split.setSizes([300, 1060])
        self.setCentralWidget(split)
        self.msg = QtWidgets.QLabel()
        self.msg.setMinimumWidth(50)
        self.where = QtWidgets.QLabel()
        self.statusBar().addWidget(self.msg, 1)
        self.statusBar().addPermanentWidget(self.where)
        self._timer = QtCore.QTimer(self, singleShot=True, interval=120)
        self._timer.timeout.connect(self._preview)
        K = QtGui.QKeySequence
        for keys, key in ((K.Save, "save"), (K("Ctrl+Shift+S"), "save_as"), (K.Open, "open"), (K.New, "new"), (K.Undo, "undo"),
                          (K.Redo, "redo"), (K.Paste, "paste"), (K("Ctrl+8"), "normal"), (K("Ctrl+Shift+Z"), "view_prev"),
                          *((K(f"Ctrl+{n}"), k) for n, k in enumerate(VIEW_KEYS, 1))):
            QtGui.QShortcut(keys, self, self.acts[key].trigger)
        self._start_drafts()
        self.apply_lang()
        self.rebuild(fit=True)

    # ------------------------------------------------------------------ khung cửa sổ
    def _make_acts(self):
        """1 QAction cho mỗi lệnh, rồi dải thẻ lệnh ở trên."""
        self.acts: dict = {}
        for c in (*SHELL_CMDS, *SKETCH_CMDS, *FEATURE_CMDS):
            a = QtGui.QAction(load_icon(c.icon, size=24), "", self)
            a.setData(c.icon)
            a.setCheckable(c.check)
            self.tx.add(a.setText, c.text)
            if c.tip:
                self.tx.add(a.setToolTip, c.tip)
            a.triggered.connect(lambda *_, c=c: self._run(c))
            self.acts[c.key] = a
        for k, a in zip("xyz", self.section.actions):
            self.tx.add(a.setText, f"Mặt cắt {k.upper()}")
            self.tx.add(a.setToolTip, "Cắt khối bằng mặt phẳng vuông góc trục này để xem bên trong. Bấm lại để tắt.")
            self.acts["section_" + k] = a
        self.acts["measure"] = self.ruler.action
        for name, one in (("t_", True), ("s_", True)):
            group = QtGui.QActionGroup(self)
            group.setExclusive(one)
            for key, a in self.acts.items():
                if key.startswith(name):
                    group.addAction(a)
        start = ("sketch", ("paste", "import"), None)
        self.ribbon = Ribbon(((tr("Features"), (*start, *FEATURE_BAR)), (tr("Sketch"), (*start, *SKETCH_BAR)), (tr("Evaluate"), EVALUATE_BAR)),
                             QUICK_BAR, self.acts)
        self.recent_menu = QtWidgets.QMenu(self)
        self.recent_menu.setToolTipsVisible(True)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        b = self.ribbon.quick_button(self.acts["open"])
        b.setMenu(self.recent_menu)
        b.setPopupMode(b.ToolButtonPopupMode.MenuButtonPopup)
        self.setMenuWidget(self.ribbon)

    def _run(self, c):
        """Mọi lối gọi lệnh đều qua đây."""
        self.hide_floats()
        if c in SKETCH_CMDS and c.key not in NOT_REPEATED:
            self._last["sketch"] = c.key
        elif c in FEATURE_CMDS or c.key == "sketch":
            self._last["idle"] = c.key
        if self.view.zooming and c.key != "zoom_area":
            self.end_zoom_area()
        c.run(self)
        self._sync_checks()

    def _make_side(self):
        self.tree = FeatureTree(self)
        self.tree.picked.connect(self._tree_pick)
        self.tree.opened.connect(self._tree_open)
        self.tree.hovered.connect(self._tree_hover)
        self.tree.renamed.connect(self.rename)
        self.tree.dropped.connect(self._tree_drop)
        self.tree.menu_at.connect(self.tree_menu)
        self.side = QtWidgets.QStackedWidget()
        self.side.addWidget(self.tree)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.side.addWidget(self.scroll)
        self.side.setMinimumWidth(270)
        self.side.setObjectName("design3dSide")
        tree = f"QTreeWidget {{ background: {theme.INPUT_BG}; border: none; }}" \
               f"QTreeWidget::item:selected {{ background: {theme.ACCENT_SOFT}; color: {theme.TEXT}; }}"
        self.side.setStyleSheet(
            f"#design3dSide, #design3dSide QScrollArea, #design3dSide QScrollArea > QWidget > QWidget {{ background: {theme.BG}; border: none; }}"
            f"#design3dSide QGroupBox {{ border: 1px solid {theme.BORDER}; border-radius: 6px; margin-top: 8px; padding-top: 6px; }}"
            f"#design3dSide QGroupBox::title {{ subcontrol-origin: margin; left: 8px; color: {theme.TEXT_MUTED}; }}"
            f"{tree} QTreeWidget::item {{ padding: 3px 0; }}")
        # lúc nhập thông số, bảng che mất cây lệnh: cây thu nhỏ nổi ở góc trái khung 3D để bấm chọn bước (Mirror, Pattern…)
        self.fly_tree = Floating(self.view.canvas)
        box = QtWidgets.QVBoxLayout(self.fly_tree)
        box.setContentsMargins(3, 3, 3, 3)
        box.setSpacing(2)
        self.fly_button = QtWidgets.QToolButton()
        self.fly_button.setIcon(load_icon("d3_v_iso", size=20))
        self.fly_button.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.fly_button.setCheckable(True)
        self.fly_button.setFocusPolicy(QtCore.Qt.NoFocus)
        self.fly_button.toggled.connect(self._place_fly_tree)
        self.tx.add(self.fly_button.setText, "Cây lệnh")
        box.addWidget(self.fly_button)
        self.fly_rows = FeatureTree(self, fixed=True)
        self.fly_rows.setStyleSheet(tree)
        self.fly_rows.picked.connect(lambda what, _: self.feature_tree(what[1]))
        self.fly_rows.hovered.connect(self._tree_hover)
        box.addWidget(self.fly_rows)

    def _place_fly_tree(self, *_):
        on = self.fly_button.isChecked()
        self.fly_rows.setVisible(on)
        rows = sum(1 for it in self.fly_rows.rows) + 1
        h = min(rows * 26 + 8, self.view.canvas.height() - 90)
        self.fly_tree.setVisible(self.mode == "feature")
        self.fly_tree.setGeometry(8, 8, 250 if on else self.fly_button.sizeHint().width() + 8, 40 + (max(h, 60) if on else 0))
        self.fly_tree.raise_()

    def plane_name(self, key: str) -> str:
        x = self.part.get(key)
        return x.name if x is not None else tr(PLANES[key])

    def apply_lang(self):
        self.hide_floats()
        self.ruler.retranslate()
        self.tx.apply()
        self.heads.apply_lang()
        for k, name in enumerate(TABS):
            self.ribbon.tabs.setTabText(k, tr(name))
        self.ribbon.fit_text()
        self._title()
        self.say("")
        self._report()
        self._fill_tree()

    def _title(self):
        name = os.path.basename(self.part.path) if self.part.path else tr("Chưa đặt tên")
        self.setWindowTitle(f"{tr(TITLE)} – {name}{' *' if self.part.dirty else ''}")

    def say(self, text: str, tone: str = ""):
        """Dòng nhắc bên dưới; rỗng thì nhắc việc làm được ở trạng thái hiện tại."""
        self.msg.setText(text or tr(HINTS[self.mode]))
        self.msg.setToolTip(text)
        theme.set_prop(self.msg, tone=tone if text else "muted")

    def warn(self, text: str):
        QtWidgets.QMessageBox.warning(self, tr(TITLE), text)

    def popup_number(self, pos_px, value: float, unit: str, done, cancel=None, title: str = "") -> NumberPopup:
        """Ô nhập số nổi ở điểm `pos_px` của khung 3D; nhận thì gọi done(số), bỏ thì gọi cancel()."""
        self.close_number()
        self.hide_floats()
        self.number = NumberPopup(self.view.canvas, pos_px, value, unit, done, cancel, title)
        return self.number

    def close_number(self):
        """Bỏ ô nhập số đang mở (nếu có)."""
        now, self.number = self.number, None
        if now is not None and now.open:
            now.reject()

    def _show_panel(self, panel):
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self.panel = panel
        if panel is not None:
            self.scroll.setWidget(panel)
        self.side.setCurrentIndex(0 if panel is None else 1)

    # ------------------------------------------------------------------ dựng lại hình
    def shown_items(self) -> tuple:
        """Các bước đang hiện: sửa bước nào thì lùi về ngay trước bước đó."""
        items = self.part.active()
        edit = self.sketch if self.mode == "sketch" else self.draft if self.mode == "feature" else None
        if edit is None:
            return items
        return next((items[:k] for k, x in enumerate(items) if x.id == edit.id), items)

    def rebuild(self, fit: bool = False):
        self.hide_floats()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.body = p3.build(self.shown_items())
            self.view.show_body(self.body, faint=self.mode == "sketch" or (self.mode == "feature" and getattr(self.draft, "cut", False)))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.section.reset()
        self.view.set_clip(self.section.kept())
        self.ruler.reset()
        self.sel = [s for s in self.sel if s[0] not in ("face", "edge")]
        self.hover = None
        self.view.draw_axes(self.shows["origin"])
        self._show_sketches()
        self._paint()
        self._fill_tree()
        self._title()
        self._enable()
        self._report()
        if fit:
            self.view.turn("ISO")
        self.view.render()

    def _enable(self):
        a, m = self.acts, self.mode
        free = m in ("idle", "plane")
        for k in IDLE_KEYS:
            a[k].setEnabled(free)
        for x in FEATURE_CMDS:
            a[x.key].setEnabled(free or (m == "sketch" and x.key in FROM_SKETCH))
        a["feature_flip"].setEnabled(m == "feature")
        for x in SKETCH_CMDS:
            a[x.key].setEnabled(m == "sketch")
        for k in ("sketch", "paste", "import", "undo", "redo"):
            a[k].setEnabled(m != "feature")
        a["delete"].setEnabled(m != "feature")
        a["done"].setEnabled(m == "sketch")
        for k in ("ok", "cancel"):
            a[k].setEnabled(m in ("sketch", "feature"))
        a["roll_end"].setEnabled(free and self.part.roll is not None)
        for k in ("mass", "section_x", "section_y", "section_z", "measure"):
            a[k].setEnabled(self.body.shape is not None)
        if self.body.shape is None and self.ruler.on:
            self.ruler.action.setChecked(False)
        if m != self._tab_mode:
            if (m == "sketch") != (self._tab_mode == "sketch"):
                self.ribbon.tabs.setCurrentIndex(1 if m == "sketch" else 0)
            self._tab_mode = m
            self.say("")
        self._sync_checks()
        self.place_floats()
        self._place_fly_tree()
        self._set_cursor()

    def _sync_checks(self):
        """Các nút bật / tắt đúng với trạng thái thật."""
        a = self.acts
        a["sketch"].setChecked(self.mode == "sketch")
        name = tr("Thoát sketch") if self.mode == "sketch" else tr("Sketch")
        if a["sketch"].text() != name:
            a["sketch"].setText(name)
            a["sketch"].setIconText(two_lines(name))
        a["s_" + self.view.style].setChecked(True)
        a["show_planes"].setChecked(bool(self._planes_shown() & set(p3.BASE)))
        for k, on in self.shows.items():
            a["show_" + k].setChecked(on)

    def _base_shown(self) -> set:
        return self.planes_on if self.planes_on is not None else set(p3.BASE) if self.body.shape is None else set()

    def _planes_shown(self) -> set:
        refs = {i for i in self.body.refs if getattr(self.part.get(i), "visible", True)}
        if self.mode == "sketch":
            return set()
        if self.mode == "feature":
            return self.feature_planes() & {*p3.BASE, *self.body.refs}
        if self.mode == "plane":
            return set(p3.BASE) | refs
        return self._base_shown() | refs | {v for k, v in self.sel if k == "plane" and (v in p3.BASE or v in self.body.refs)}

    def _show_sketches(self):
        """Sketch ngoài sketch đang vẽ: hiện các sketch bật mắt và chưa dùng; sketch của bước đang nhập thì luôn hiện."""
        used = {x.sketch for x in self.part.items if isinstance(x, p3.Feature)}
        lines, aux, chosen, lit, self._sketch_hits = [], [], [], [], []
        over = self.hover[1] if self.hover and self.hover[0] == "sketch" else None
        for i, (s, frame) in self.body.sketches.items():
            now = self.mode == "feature" and getattr(self.draft, "sketch", "") == i
            if self.mode == "sketch" and i == self.sketch.id:
                continue
            on = ("sketch", i) in self.sel
            free = s.visible and i not in used and self.mode != "feature" and (self.shows["sketches"] or self.mode == "plane")
            if not (now or on or free or i == over):
                continue
            for c, is_aux in s.curves:
                path = frame.to3d(sk.points(c))
                self._sketch_hits.append((i, path))
                if on or i == over:
                    (chosen if on else lit).append(path)
                elif is_aux:
                    aux += dv.dashed(path, self.view.reach / 25)
                else:
                    lines.append(path)
        self.view.put_lines("sk_lines", lines, dv.LINE, 2)
        self.view.put_lines("sk_aux", aux, dv.AUX, 1.5)
        self.view.put_lines("sk_chosen", chosen, dv.EDGE_SEL, 3.5)
        self.view.put_lines("sk_hover", lit, dv.EDGE_HOVER, 3)
        axis = []
        if self.mode == "feature" and getattr(self.draft, "kind", "") == p3.REVOLVE and self.draft.sketch in self.body.sketches:
            s, frame = self.body.sketches[self.draft.sketch]
            try:
                p, q = p3.axis_line(self.draft, s)
                d = sk.unit(sk.sub(q, p))
                r = self.view.reach
                axis = dv.dashed(frame.to3d([sk.add(p, sk.mul(d, -r)), sk.add(p, sk.mul(d, r))]), r / 12)
            except SketchError:
                pass
        self.view.put_lines("axisline", axis, "#c2185b", 3)

    def _paint(self):
        """Tô mặt / cạnh / mặt gốc đang chọn và đang rê chuột."""
        kinds = lambda k: [v for t, v in self.sel if t == k]  # noqa: E731
        faces, edges = kinds("face"), kinds("edge")
        for i in kinds("step"):
            faces += self.faces_of(i)
        if self.mode == "feature":
            faces, edges = self.feature_marks()
        h, hv = self.hover or (None, None)
        self.view.paint_faces(faces, [hv] if h == "face" else self.faces_of(hv) if h == "step" else ())
        self.view.paint_edges("edge_sel", edges, dv.EDGE_SEL)
        self.view.paint_edges("edge_hover", [hv] if h == "edge" and hv not in edges else [], dv.EDGE_HOVER)
        self.view.show_planes(self._planes_shown() | ({hv} if h == "plane" else set()), kinds("plane"), hv if h == "plane" else None)

    # ------------------------------------------------------------------ cây lệnh
    def item_tip(self, x) -> str:
        """Chú thích 1 dòng của cây: tên, loại và số chính của bước."""
        if isinstance(x, p3.Sketch):
            return f"{x.name}: " + tr("{n} nét", n=len(x.curves))
        n = fmt
        text = {
            p3.EXTRUDE: lambda: tr("xuyên hết") if x.end == p3.THROUGH else tr("sâu {n} mm", n=n(x.depth)) if x.end in (p3.BLIND, p3.MID) else "",
            p3.REVOLVE: lambda: f"{n(x.angle)}°", p3.FILLET: lambda: f"R{n(x.size)}, " + tr("{n} cạnh", n=len(x.edges)),
            p3.CHAMFER: lambda: f"C{n(x.size)}, " + tr("{n} cạnh", n=len(x.edges)), p3.SHELL: lambda: tr("thành dày {n} mm", n=n(x.size)),
        }.get(x.kind, str)()
        return f"{x.name}: {text}" if text else x.name

    def _fill_tree(self):
        planes = [(k, self.plane_name(k)) for k in PLANES]
        body = self.part.body()
        n = len(self.part.active())
        self.tree.fill(self.part, body, planes, n)
        if self.mode == "feature":
            self.fly_rows.fill(self.part, body, planes, len(self.shown_items()))
        self._mark_tree()

    def _to_tree(self, what):
        """('sketch' | 'step', mã) <-> ('item', mã) của cây; mặt khối thì là bước tạo ra nó."""
        if what is None:
            return None
        kind, v = what
        if kind == "face":
            f = self.face_maker(v)
            return ("item", f.id) if f is not None else None
        return ("item", v) if kind in ("sketch", "step") else what

    def _from_tree(self, what):
        if what and what[0] == "item":
            return ("sketch" if isinstance(self.part.get(what[1]), p3.Sketch) else "step"), what[1]
        return what

    def _mark_tree(self):
        lit = {self._to_tree(self.hover), *(self._to_tree(s) for s in self.sel if s[0] == "face")}
        self.tree.mark(lit, {self._to_tree(s) for s in self.sel if s[0] in ("sketch", "step", "plane")})

    def _tree_pick(self, what, more: bool):
        rows = [self._from_tree(w) for w in self.tree.chosen()]
        if more and len(rows) > 1 and self.mode == "idle":  # Ctrl / Shift: lấy đúng các dòng đang bôi
            self.sel = rows
            self._selected()
            return
        self._pick(self._from_tree(what), False)
        if self.mode == "idle" and self.sel:
            row = self.tree.rows.get(what)
            y = self.tree.visualItemRect(row).center().y() if row is not None else 60
            self.show_context(QtCore.QPointF(4, y + self.tree.mapTo(self, QtCore.QPoint()).y() - self.view.canvas.mapTo(self, QtCore.QPoint()).y()),
                              self.sel[-1])

    def _tree_open(self, what):
        if what[0] == "item" or what[1] in self.body.refs:
            self.edit_item(what[1])
        elif what[0] == "plane":
            self.sel = [what]
            self.start_sketch()

    def _tree_hover(self, what):
        self._set_hover(self._from_tree(what) if what and what[0] in ("item", "plane") else None)

    def _tree_drop(self, what, before):
        """Kéo thả trong cây: dời vạch lùi, hoặc dời 1 bước tới ngay trước bước `before` (None = cuối)."""
        items = self.part.items
        at = self.part.index(before) if before else len(items)
        if before and isinstance(items[at], p3.Feature) and items[at].sketch:
            own = self.part.index(items[at].sketch)         # sketch nằm trong bước đó, đứng trước nó
            if ("item", before) in self.tree.rows and self.tree.rows["item", items[at].sketch].parent() is self.tree.rows["item", before]:
                at = min(at, own)
        if what[0] == "roll":
            self.roll_to(at)
        elif what[1] in {x.id for x in items}:
            k = self.part.index(what[1])
            if at in (k, k + 1):                            # thả lại đúng chỗ cũ
                return
            if not self.part.can_move(what[1], at):
                self.say(tr("Không dời tới đó được: bước này dùng (hoặc đang được dùng bởi) bước nằm giữa."), "warning")
                return
            self.part.move(what[1], at)
            self.sel = []
            self.rebuild()

    def rename(self, i: str, name: str):
        x = self.part.get(i)
        if x is not None and name.strip() and name.strip() != x.name:
            self.part.put(replace(x, name=name.strip()))
            self._title()
        self._fill_tree()
        self._paint()
        self.view.render()

    def edit_item(self, i: str):
        """Mở lại sketch để sửa nét, hoặc bảng thông số của 1 bước."""
        if self.mode in ("sketch", "feature"):
            return
        k = self.part.index(i)
        if self.part.roll is not None and k >= self.part.roll:       # bước nằm sau vạch lùi: đưa vạch xuống đủ để sửa
            self.part.roll = k + 1 if k + 1 < len(self.part.items) else None
        x = self.part.get(i)
        self.sel, self.pending = [], None
        self._open_sketch(x) if isinstance(x, p3.Sketch) else self._open_feature(x)

    # ------------------------------------------------------------------ chọn mặt vẽ
    def _picked_plane(self) -> p3.Plane | None:
        """Mặt vẽ ứng với thứ đang chọn (mặt gốc, mặt tham chiếu hoặc mặt phẳng của khối)."""
        for kind, v in reversed(self.sel):
            if kind == "plane":
                return p3.plane_of(self.body, v)
            if kind == "face":
                flat = self.view.view.planes[v]
                if flat is not None:
                    return p3.link_plane(*flat, self.body.planes)
        return None

    def _ask_plane(self, pending):
        self.mode, self.pending, self.sel = "plane", pending, []
        self.rebuild()

    def start_sketch(self):
        if self.mode == "sketch":
            self.finish_sketch()
            return
        chosen = [v for k, v in self.sel if k == "sketch"]
        plane = self._picked_plane()
        if chosen:
            self.edit_item(chosen[-1])
        elif plane is None:
            self._ask_plane(None)
        else:
            self.pending = None
            self._new_sketch(plane)

    def _new_sketch(self, plane: p3.Plane):
        self._open_sketch(p3.Sketch(self.part.new_id(), self.part.new_name("Sketch"), plane))
        if self.pending == ("paste",):
            self.pending = None
            self.paste()

    # ------------------------------------------------------------------ chuột / phím ở khung 3D
    def context(self) -> str:
        """Bộ lệnh đang dùng: 'idle' | 'sketch' | 'feature'."""
        return "idle" if self.mode == "plane" else self.mode

    def _sketch_at(self, pos) -> str | None:
        """Sketch đang hiện có nét dưới con trỏ."""
        if not self._sketch_hits:
            return None
        n = [len(p) for _, p in self._sketch_hits]
        q = self.view.to_px(np.vstack([p for _, p in self._sketch_hits]))
        a, d = q[:-1], np.diff(q, axis=0)
        d[np.cumsum(n)[:-1] - 1] = 0                        # chỗ nối giữa 2 đường khác nhau không phải nét
        p = np.array((pos.x(), pos.y()))
        t = np.clip(((p - a) * d).sum(axis=1) / np.maximum((d * d).sum(axis=1), 1e-12), 0, 1)
        dist = np.hypot(*(a + d * t[:, None] - p).T)
        k = int(np.argmin(dist))
        return self._sketch_hits[int(np.searchsorted(np.cumsum(n), k, side="right"))][0] if dist[k] < dv.EDGE_PX else None

    def _under(self, pos) -> tuple:
        """(thứ nằm dưới con trỏ, điểm 3D trên mặt khối nếu có) lúc xem khối / chờ chọn mặt."""
        s = self._sketch_at(pos)
        if s is not None:
            return ("sketch", s), None
        if self.mode != "plane":
            e = self.view.edge_at(pos)
            if e is not None:
                return ("edge", e), None
        f = self.view.face_hit(pos)
        if f is not None:
            return ("face", f[0]), f[1]
        p = self.view.base_at(pos, self._planes_shown())
        return (("plane", p) if p else None), None

    def _pick(self, what, more: bool):
        """Chọn 1 thứ trên hình hoặc trên cây lệnh."""
        if self.mode == "feature":
            return
        if self.mode == "plane" and what and what[0] == "sketch" and self.pending and self.pending != ("paste",):
            (kind, cut), self.pending, self.mode = self.pending, None, "idle"
            self._begin(kind, cut, what[1])
            return
        if what is None:
            self.sel = []
        elif more:
            self.sel = [s for s in self.sel if s != what] if what in self.sel else [*self.sel, what]
        else:
            self.sel = [what]
        if self.mode == "plane" and what:
            plane = self._picked_plane()
            if plane is not None:
                self.mode = "idle"
                self._new_sketch(plane)
                return
            self.sel = []
            self.say(tr("Mặt cong không đặt sketch được, hãy chọn mặt phẳng.") if what[0] == "face" else tr("Hãy bấm vào 1 mặt phẳng."), "warning")
        self._selected()

    def _selected(self):
        """Danh sách chọn vừa đổi: tô lại hình, cây lệnh và dòng số đo."""
        self._show_sketches()
        self._paint()
        self._mark_tree()
        self._report()
        self.view.render()

    def mouse_press(self, pos, mods, double):
        self.hide_floats()
        if self.number is not None and self.number.open:    # bấm ra ngoài ô số = nhận số đó, như SolidWorks
            self.number.accept()
            return
        self.view.canvas.setFocus()
        more = bool(mods & (QtCore.Qt.ControlModifier | QtCore.Qt.ShiftModifier))
        if self.mode == "sketch":
            self.sketch_press(pos, more, double)
        elif self.mode == "feature":
            self.feature_press(pos, more)
        elif not self.ruler.on:
            what, point = self._under(pos)
            if double and self.mode == "idle" and what and self._edit_double(what, point):
                return
            self._pick(what, more)
            if self.mode == "idle" and what and what in self.sel:
                self.show_context(pos, what, point)

    def _edit_double(self, what, point) -> bool:
        """Bấm đúp: nét sketch -> sửa sketch đó; mặt khối -> sửa bước tạo ra mặt; mặt tham chiếu -> sửa nó."""
        i = what[1] if what[0] == "sketch" or what[1] in self.body.refs else None
        if what[0] == "face":
            f = self.face_maker(what[1], point)
            i = f and f.id
        if not i:
            return False
        self.edit_item(i)
        return True

    def mouse_move(self, pos, held: bool):
        self.context_bar.follow(pos)
        if self.mode == "sketch":
            self.sketch_move(pos, held)
        elif self.mode == "feature":
            self.feature_move(pos, held)
        elif not held and not self.ruler.on:
            self._set_hover(self._under(pos)[0])

    def mouse_leave(self):
        if self.mode in ("idle", "plane"):
            self._set_hover(None)

    def _set_hover(self, what):
        if what == self.hover:
            return
        redo = "sketch" in (what and what[0], self.hover and self.hover[0])
        self.hover = what
        if redo:
            self._show_sketches()
        self._paint()
        self._mark_tree()
        self._set_cursor()
        self.view.render()

    def _set_cursor(self):
        """Con trỏ nói lên việc bấm chuột sẽ làm gì."""
        Q = QtCore.Qt
        if self.view.zooming or self.ruler.on or (self.mode == "sketch" and self.tool != "select"):
            shape = Q.CrossCursor
        elif self.mode == "plane" and self.hover:
            shape = Q.PointingHandCursor
        else:
            shape = Q.ArrowCursor
        if self.view.canvas.cursor().shape() != shape:
            self.view.canvas.setCursor(shape)

    def mouse_release(self, pos, mods):
        if self.mode == "sketch":
            self.sketch_release(pos, mods)
        elif self.mode == "feature":
            self.feature_release(pos)

    def key_press(self, ev) -> bool:
        """Phím bấm khi khung 3D hoặc cây lệnh đang giữ focus."""
        k, Q = ev.key(), QtCore.Qt
        if k == Q.Key_Escape and (self.ring.start is not None or self._floats_open() or self.view.zooming or self.ruler.on):
            self.escape()
            return True
        if self.mode == "sketch" and self.sketch_key(ev):
            return True
        if k == Q.Key_Escape:
            self.escape()
            return True
        if k in (Q.Key_Return, Q.Key_Enter):
            self.finish_feature() if self.mode == "feature" else self.repeat_last()
            return True
        if k == Q.Key_Delete:
            self.delete_selected() if self.mode != "feature" else None
            return True
        if k == Q.Key_F2 and self.mode == "idle":
            self.rename_chosen()
            return True
        if ev.modifiers() & (Q.ControlModifier | Q.AltModifier):
            return False
        if k == Q.Key_S:
            self.toggle_key_bar("keys")
        elif k == Q.Key_Space:
            self.toggle_key_bar("views")
        elif k == Q.Key_Z:
            self.view.zoom(1.25 if ev.modifiers() & Q.ShiftModifier else 0.8)
        elif k == Q.Key_F:
            self.view.fit()
        else:
            return False
        return True

    def keyPressEvent(self, ev):
        if ev.key() == QtCore.Qt.Key_Escape:
            self.escape()
        elif ev.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) and self.mode == "feature":
            self.finish_feature()
        else:
            super().keyPressEvent(ev)

    def _floats_open(self) -> bool:
        return not (self.context_bar.isHidden() and self.key_bar.isHidden())

    def escape(self):
        """Esc lùi từng nấc: vòng lệnh / bảng nổi -> phóng vùng, đo -> thôi nét đang vẽ -> công cụ Chọn -> bỏ chọn."""
        if self.ring.start is not None:
            self.ring.cancel()
        elif self._floats_open():
            self.hide_floats()
        elif self.view.zooming:
            self.end_zoom_area()
        elif self.ruler.on:
            self.ruler.action.setChecked(False)
        elif self.mode == "sketch":
            self._escape_sketch()
        elif self.mode == "feature":
            self.cancel_feature()
        elif self.mode == "plane":
            self.mode, self.pending, self.sel = "idle", None, []
            self.rebuild()
        else:
            self._pick(None, False)
            self.say("")

    def confirm(self):
        """✓: xong sketch / nhận bước đang nhập."""
        self.close_number()
        if self.mode == "sketch":
            self.finish_sketch()
        elif self.mode == "feature":
            self.finish_feature()

    def discard(self):
        """✗: bỏ thay đổi của sketch (có sửa thì hỏi lại) / bỏ bước đang nhập."""
        self.close_number()
        if self.mode == "feature":
            self.cancel_feature()
        elif self.mode == "sketch":
            B = QtWidgets.QMessageBox
            if self._hist and B.question(self, tr(TITLE), tr("Bỏ mọi thay đổi vừa làm trong {name}?", name=self.sketch.name),
                                         B.Yes | B.No, B.No) != B.Yes:
                return
            self.cancel_sketch()

    def setup_gesture(self):
        dlg = GestureDialog(self, self.ring.conf)
        if dlg.exec() == dlg.DialogCode.Accepted:
            self.ring.conf = dlg.result_conf()
            store(self.settings, self.ring.conf)
        dlg.deleteLater()

    # ------------------------------------------------------------------ hoàn tác
    def undo(self):
        self._step(self._hist, self._future, self.part.undo)

    def redo(self):
        self._step(self._future, self._hist, self.part.redo)

    def _step(self, src, dst, whole):
        if self.mode == "sketch":                           # đang vẽ: hoàn tác từng nét của sketch
            self.sketch_step(src, dst)
        elif self.mode != "feature" and whole():
            self.sel = []
            self.rebuild()

    # ------------------------------------------------------------------ mở / đóng cửa sổ
    def showEvent(self, ev):
        super().showEvent(ev)
        if not self._opened:
            self._opened = True
            QtCore.QTimer.singleShot(0, self, self.place_floats)
            QtCore.QTimer.singleShot(300, self, self.offer_restore)
            cad_paste.warm()

    def closeEvent(self, ev):
        if not self.keep_changes():
            ev.ignore()
            return
        self._draft_timer.stop()
        self._timer.stop()
        self._maker_timer.stop()
        self.drafts.drop()
        self.view.stop_flying()
        self.view.close_plotter()
        cad_console.stop(wait=False)
        super().closeEvent(ev)
        self.closed.emit()
