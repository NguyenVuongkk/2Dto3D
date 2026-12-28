"""Cửa sổ Thiết kế 3D, dùng như SolidWorks: cây lệnh bên trái, 1 khung 3D, chọn mặt -> vẽ sketch -> Extrude / Revolve -> Fillet /
Chamfer. Sketch dán thẳng từ AutoCAD, vị trí theo gốc UCS (`core/cad_paste.py`). Lõi dựng khối ở `core/part3d.py`.

Trạng thái (`self.mode`): 'idle' xem / chọn; 'plane' đang chờ chọn mặt vẽ; 'sketch' đang vẽ; 'feature' đang nhập thông số 1 bước.
`self.pending` = việc làm tiếp sau khi có mặt vẽ / vẽ xong sketch: ('extrude' | 'revolve', cắt?) hoặc ('paste',).
"""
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
from ..i18n import Bind, tr
from . import busy, theme
from . import design3d_view as dv
from .design3d_feature import FEATURE_BAR, FEATURE_CMDS, FROM_SKETCH, FeatureMixin
from .design3d_panels import fmt
from .design3d_sketch import SKETCH_BAR, SKETCH_CMDS, SketchMixin
from .icons import load_icon
from .nav3d import VIEWS, set_view

LOG = logging.getLogger("jig2d3d")
TITLE = "Thiết kế 3D"
PLANES = {"TOP": "Mặt bằng (Top – XY)", "FRONT": "Mặt trước (Front – XZ)", "RIGHT": "Mặt phải (Right – YZ)"}
HOME = QtCore.Qt.UserRole


class DesignWindow(SketchMixin, FeatureMixin, QtWidgets.QMainWindow):
    closed = QtCore.Signal()

    def __init__(self, parent=None, settings=None):
        super().__init__(parent, QtCore.Qt.Window)
        self.settings = settings or QtCore.QSettings("jig2d3d", "jig2d3d")
        self.tx = Bind()
        self.part = p3.Part()
        self.mode, self.pending = "idle", None
        self.sel: list = []                                 # [('face' | 'edge', số) | ('plane', khoá) | ('sketch', mã)]
        self.hover = None
        self.planes_on: set | None = None                   # mặt gốc người dùng bật; None = tự động (chưa có khối thì hiện)
        self.panel = None
        self.sketch: p3.Sketch | None = None                # sketch đang vẽ
        self.frame: p3.Frame | None = None
        self._was: tuple = ()                               # cây lệnh trước khi vào sketch, để Huỷ
        self.draft: p3.Feature | None = None
        self._reset_draw()
        self.resize(1360, 850)
        self.setAcceptDrops(True)
        self._make_bars()
        self.view = dv.Viewport(self)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.itemClicked.connect(self._tree_click)
        self.tree.itemDoubleClicked.connect(self._tree_double)
        self.side = QtWidgets.QStackedWidget()
        self.side.addWidget(self.tree)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.side.addWidget(self.scroll)
        self.side.setMinimumWidth(270)
        self.side.setObjectName("design3dSide")
        self.side.setStyleSheet(
            f"#design3dSide, #design3dSide QScrollArea, #design3dSide QScrollArea > QWidget > QWidget {{ background: {theme.BG}; border: none; }}"
            f"#design3dSide QGroupBox {{ border: 1px solid {theme.BORDER}; border-radius: 6px; margin-top: 8px; padding-top: 6px; }}"
            f"#design3dSide QGroupBox::title {{ subcontrol-origin: margin; left: 8px; color: {theme.TEXT_MUTED}; }}"
            f"#design3dSide QTreeWidget {{ background: {theme.INPUT_BG}; border: none; }}"
            f"#design3dSide QTreeWidget::item {{ padding: 3px 0; }}"
            f"#design3dSide QTreeWidget::item:selected {{ background: {theme.ACCENT_SOFT}; color: {theme.TEXT}; }}")
        split = QtWidgets.QSplitter()
        split.addWidget(self.side)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        split.setSizes([300, 1060])
        self.setCentralWidget(split)
        self.msg = QtWidgets.QLabel()
        self.where = QtWidgets.QLabel()
        self.statusBar().addWidget(self.msg, 1)
        self.statusBar().addPermanentWidget(self.where)
        self._timer = QtCore.QTimer(self, singleShot=True, interval=120)
        self._timer.timeout.connect(self._preview)
        for keys, fn in ((QtGui.QKeySequence.Save, self.save), (QtGui.QKeySequence.Open, self.open_dialog),
                         (QtGui.QKeySequence.New, self.new_file), (QtGui.QKeySequence.Undo, self.undo),
                         (QtGui.QKeySequence.Redo, self.redo), (QtGui.QKeySequence.Paste, self.paste),
                         (QtGui.QKeySequence("Ctrl+8"), self.normal_to)):
            QtGui.QShortcut(keys, self, fn)
        self.apply_lang()
        self.rebuild(fit=True)

    # ------------------------------------------------------------------ khung cửa sổ
    def _make_bars(self):
        self.acts: dict = {}

        def bar(size=18, style=QtCore.Qt.ToolButtonTextBesideIcon):
            b = QtWidgets.QToolBar()
            b.setMovable(False)
            b.setIconSize(QtCore.QSize(size, size))
            b.setToolButtonStyle(style)
            return b

        def add(b, key, icon, text, tip, fn, check=False):
            a = b.addAction(load_icon(icon, size=24), "", fn)
            self.tx.add(a.setText, text)
            if tip:
                self.tx.add(a.setToolTip, tip)
            a.setCheckable(check)
            self.acts[key] = a
        f = bar()
        add(f, "new", "d3_new", "Mới", "Bắt đầu linh kiện mới (Ctrl+N)", self.new_file)
        add(f, "open", "open", "Mở", "Mở file thiết kế .jpart (Ctrl+O)", self.open_dialog)
        add(f, "save", "d3_save", "Lưu", "Lưu file thiết kế để sửa tiếp sau (Ctrl+S)", self.save)
        f.addSeparator()
        add(f, "undo", "d3_undo", "Hoàn tác", "Ctrl+Z", self.undo)
        add(f, "redo", "d3_redo", "Làm lại", "Ctrl+Y", self.redo)
        f.addSeparator()
        add(f, "step", "step", "Xuất STEP", "Lưu khối 3D ra file STEP", self.export_step)
        add(f, "block", "import3d", "Xuất block 2D",
            "Lưu file STEP và file DXF chứa block 2D: chép block vào khung lapghep thì phần mềm dựng lại đúng khối này", self.export_block)
        f.addSeparator()
        add(f, "normal", "d3_normal", "Nhìn thẳng", "Quay hình vuông góc với mặt đang chọn hoặc sketch đang vẽ (Ctrl+8)", self.normal_to)
        self.addToolBar(f)
        self.addToolBarBreak()
        big = QtCore.Qt.ToolButtonTextUnderIcon
        c = bar(24, big)
        add(c, "sketch", "d3_sketch", "Sketch", "Chọn 1 mặt rồi vẽ sketch trên đó", self.start_sketch)
        add(c, "paste", "d3_paste", "Dán từ AutoCAD",
            "Chọn hình trong AutoCAD, Ctrl+C, rồi bấm nút này (Ctrl+V). Vị trí so với gốc UCS được giữ nguyên", self.paste)
        add(c, "import", "open", "Nhập DXF / DWG", "Lấy nét từ file bản vẽ, vị trí theo UCS lưu trong file", self.import_file)
        c.addSeparator()
        def fill(b, layout, cmds):
            cmds = {x.key: x for x in cmds}
            for part in layout:
                if part is None:
                    b.addSeparator()
                    continue
                for key in part if isinstance(part, tuple) else (part,):
                    x = cmds[key]
                    add(b, key, x.icon, x.text, x.tip, lambda x=x: x.run(self), x.check)
        fill(c, FEATURE_BAR, FEATURE_CMDS)
        self.addToolBar(c)
        self.addToolBarBreak()
        self.draw_bar = d = bar(20)
        fill(d, SKETCH_BAR, SKETCH_CMDS)
        group = QtGui.QActionGroup(self)
        for key, a in self.acts.items():
            if key.startswith("t_"):
                group.addAction(a)
        d.addSeparator()
        add(d, "done", "d3_sketch", "Thoát sketch", "Xong sketch, về lại khối 3D", self.finish_sketch)
        self.addToolBar(d)

    def plane_name(self, key: str) -> str:
        return tr(PLANES[key])

    def apply_lang(self):
        self.tx.apply()
        self._title()
        if hasattr(self, "tree"):
            self._fill_tree()

    def _title(self):
        name = os.path.basename(self.part.path) if self.part.path else tr("Chưa đặt tên")
        self.setWindowTitle(f"{tr(TITLE)} – {name}{' *' if self.part.dirty else ''}")

    def say(self, text: str, tone: str = ""):
        self.msg.setText(text)
        theme.set_prop(self.msg, tone=tone)

    def warn(self, text: str):
        QtWidgets.QMessageBox.warning(self, tr(TITLE), text)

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
        edit = self.sketch if self.mode == "sketch" else self.draft if self.mode == "feature" else None
        if edit is None or self.part.get(edit.id) is None:
            return self.part.items
        return self.part.items[:self.part.index(edit.id)]

    def rebuild(self, fit: bool = False):
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.body = p3.build(self.shown_items())
            self.view.show_body(self.body, faint=self.mode == "sketch" or (self.mode == "feature" and self.draft.cut))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.sel = [s for s in self.sel if s[0] in ("plane", "sketch")]
        self.hover = None
        self.view.draw_axes()
        self._show_sketches()
        self._paint()
        self._fill_tree()
        self._title()
        self._enable()
        if fit:
            set_view(self.view.plotter, "ISO", 1.0)
        self.view.render()

    def _enable(self):
        a, m = self.acts, self.mode
        self.draw_bar.setVisible(m == "sketch")
        for k in ("new", "open", "step", "block"):
            a[k].setEnabled(m in ("idle", "plane"))
        for x in FEATURE_CMDS:
            a[x.key].setEnabled(m in ("idle", "plane") or (m == "sketch" and x.key in FROM_SKETCH))
        for k in ("sketch", "paste", "import"):
            a[k].setEnabled(m != "feature")
        a["undo"].setEnabled(m != "feature")
        a["redo"].setEnabled(m != "feature")
        a["sketch"].setCheckable(True)
        a["sketch"].setChecked(m == "sketch")
        self.tree.setEnabled(m in ("idle", "plane"))

    def _planes_shown(self) -> set:
        if self.mode in ("sketch", "feature"):
            return set()
        if self.mode == "plane":
            return set(p3.BASE)
        on = self.planes_on if self.planes_on is not None else set(p3.BASE) if self.body.shape is None else set()
        return on | {v for k, v in self.sel if k == "plane"}

    def _toggle_plane(self, key: str):
        self.sel = []
        self.planes_on = self._planes_shown() ^ {key}
        self.rebuild()

    def _show_sketches(self):
        """Sketch ngoài sketch đang vẽ: hiện các sketch bật mắt và chưa dùng; sketch của bước đang nhập thì luôn hiện."""
        used = {x.sketch for x in self.part.items if isinstance(x, p3.Feature)}
        lines, aux, chosen = [], [], []
        for i, (s, frame) in self.body.sketches.items():
            now = self.mode == "feature" and self.draft.sketch == i
            if self.mode == "sketch" and i == self.sketch.id:
                continue
            on = ("sketch", i) in self.sel
            if not (now or on or (s.visible and i not in used and self.mode != "feature")):
                continue
            for c, is_aux in s.curves:
                path = frame.to3d(sk.points(c))
                if is_aux:
                    aux += dv.dashed(path, self.view.reach / 25)
                else:
                    (chosen if on else lines).append(path)
        self.view.put_lines("sk_lines", lines, dv.LINE, 2)
        self.view.put_lines("sk_aux", aux, dv.AUX, 1.5)
        self.view.put_lines("sk_chosen", chosen, dv.EDGE_SEL, 3.5)
        axis = []
        if self.mode == "feature" and self.draft.kind == p3.REVOLVE and self.draft.sketch in self.body.sketches:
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
        edges = kinds("edge")
        if self.mode == "feature" and self.draft.kind in (p3.FILLET, p3.CHAMFER):
            edges = self._draft_edges()
        h, hv = self.hover or (None, None)
        self.view.paint_faces(kinds("face"), hv if h == "face" else None)
        self.view.paint_edges("edge_sel", edges, dv.EDGE_SEL)
        self.view.paint_edges("edge_hover", [hv] if h == "edge" else [], dv.EDGE_HOVER)
        self.view.show_planes(self._planes_shown(), kinds("plane"), hv if h == "plane" else None)

    # ------------------------------------------------------------------ cây lệnh
    def _fill_tree(self):
        self.tree.clear()
        root = QtWidgets.QTreeWidgetItem(self.tree, [tr("Linh kiện")])
        for key in p3.BASE:
            it = QtWidgets.QTreeWidgetItem(root, [self.plane_name(key)])
            it.setData(0, HOME, ("plane", key))
            it.setIcon(0, load_icon("d3_normal"))
        QtWidgets.QTreeWidgetItem(root, [tr("Gốc toạ độ")])
        errors = self.part.body().errors
        owner = {}
        for x in self.part.items:
            if isinstance(x, p3.Feature) and x.sketch:
                owner.setdefault(x.sketch, x.id)

        def add(parent, x):
            it = QtWidgets.QTreeWidgetItem(parent, [x.name])
            it.setData(0, HOME, ("item", x.id))
            it.setIcon(0, load_icon("d3_sketch" if isinstance(x, p3.Sketch) else "d3_" + x.kind + ("_cut" if x.cut else "")))
            if x.id in errors:
                it.setText(0, "⚠ " + x.name)
                it.setForeground(0, QtGui.QColor(theme.ERROR))
                it.setToolTip(0, tr(errors[x.id]))
            elif getattr(x, "off", False):
                it.setForeground(0, QtGui.QColor(theme.TEXT_DISABLED))
            return it
        for x in self.part.items:
            if isinstance(x, p3.Sketch):
                if x.id not in owner:
                    add(root, x)
                continue
            it = add(root, x)
            for s in self.part.items:                       # sketch nằm trong bước dùng nó đầu tiên
                if isinstance(s, p3.Sketch) and owner.get(s.id) == x.id:
                    add(it, s)
        self.tree.expandAll()

    def _tree_click(self, it, _=0):
        what = it.data(0, HOME)
        if not what:
            return
        kind, i = what
        if kind == "plane":
            self._pick(("plane", i), False)
        elif isinstance(self.part.get(i), p3.Sketch):
            self._pick(("sketch", i), False)

    def _tree_double(self, it, _=0):
        what = it.data(0, HOME)
        if what and what[0] == "item":
            self.edit_item(what[1])
        elif what:
            self.sel = [what]
            self.start_sketch()

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        what = it.data(0, HOME) if it is not None else None
        if not what:
            return
        m = QtWidgets.QMenu(self)
        kind, i = what
        if kind == "plane":
            m.addAction(tr("Vẽ sketch trên mặt này"), lambda: self._tree_double(it))
            m.addAction(tr("Ẩn / hiện"), lambda: self._toggle_plane(i))
        else:
            x = self.part.get(i)
            is_sketch = isinstance(x, p3.Sketch)
            m.addAction(tr("Sửa sketch") if is_sketch else tr("Sửa thông số"), lambda: self.edit_item(i))
            if not is_sketch and x.sketch:
                m.addAction(tr("Sửa sketch"), lambda: self.edit_item(x.sketch))
            if is_sketch:
                m.addAction(tr("Ẩn / hiện"), lambda: self.change(replace(x, visible=not x.visible)))
            else:
                m.addAction(tr("Bật lại") if x.off else tr("Tạm tắt"), lambda: self.change(replace(x, off=not x.off)))
            m.addAction(tr("Đổi tên"), lambda: self.rename(i))
            m.addSeparator()
            m.addAction(tr("Xoá"), lambda: self.delete_item(i))
        m.exec(self.tree.viewport().mapToGlobal(pos))
        m.deleteLater()

    def change(self, item):
        self.part.put(item)
        self.rebuild()

    def rename(self, i: str):
        x = self.part.get(i)
        name, ok = QtWidgets.QInputDialog.getText(self, tr("Đổi tên"), tr("Tên mới:"), text=x.name)
        if ok and name.strip():
            self.change(replace(x, name=name.strip()))

    def delete_item(self, i: str):
        self.part.remove(i)
        self.sel = []
        self.rebuild()

    def edit_item(self, i: str):
        x = self.part.get(i)
        self.sel, self.pending = [], None
        if isinstance(x, p3.Sketch):
            self._open_sketch(x)
        else:
            self._open_feature(x)

    # ------------------------------------------------------------------ chọn mặt vẽ
    def _picked_plane(self) -> p3.Plane | None:
        """Mặt vẽ ứng với thứ đang chọn (mặt gốc hoặc mặt phẳng của khối)."""
        for kind, v in reversed(self.sel):
            if kind == "plane":
                return p3.Plane(p3.BASE[v])
            if kind == "face":
                flat = self.view.view.planes[v]
                if flat is not None:
                    return p3.link_plane(*flat, self.body.planes)
        return None

    def _ask_plane(self, pending):
        self.mode, self.pending, self.sel = "plane", pending, []
        self.rebuild()
        self.say(tr("Bấm vào 1 mặt gốc hoặc 1 mặt phẳng của khối để đặt sketch (Esc để thôi)."))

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
    def _under(self, pos):
        """Thứ nằm dưới con trỏ ở khung 3D (không phải lúc vẽ sketch)."""
        if self.mode == "feature" and self.draft.kind in (p3.EXTRUDE, p3.REVOLVE):
            return None
        if self.mode != "plane":
            e = self.view.edge_at(pos)
            if e is not None:
                return "edge", e
        f = self.view.face_at(pos)
        if f is not None:
            return "face", f
        if self.mode != "feature":
            p = self.view.base_at(pos, self._planes_shown())
            if p:
                return "plane", p
        return None

    def _pick(self, what, more: bool):
        """Chọn 1 thứ trên hình hoặc trên cây lệnh."""
        if self.mode == "feature":
            if self.draft.kind in (p3.FILLET, p3.CHAMFER) and what:
                self._toggle_edges([what[1]] if what[0] == "edge" else self.view.view.face_edges[what[1]])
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
                self.say("")
                self.mode = "idle"
                self._new_sketch(plane)
                return
            self.say(tr("Mặt cong không đặt sketch được, hãy chọn mặt phẳng."), "warning")
            self.sel = []
        self._show_sketches()
        self._paint()
        self._report()
        self.view.render()

    def _report(self):
        """Dòng dưới cùng: kích thước khối hoặc thứ đang chọn."""
        text = ""
        if len(self.sel) == 1 and self.sel[0][0] == "edge":
            e = self.view.view.edges[self.sel[0][1]][0]
            text = tr("Cạnh dài {n} mm", n=fmt(round(float(np.linalg.norm(np.diff(e, axis=0), axis=1).sum()), 2)))
        elif self.body.box is not None:
            x, y, z = (fmt(round(b - a, 3)) for a, b in zip(*self.body.box))
            text = tr("Khối {x} × {y} × {z} mm, thể tích {v} cm³", x=x, y=y, z=z, v=fmt(round(self.body.volume / 1000, 3)))
        self.where.setText(text)

    def mouse_press(self, pos, mods, double):
        more = bool(mods & (QtCore.Qt.ControlModifier | QtCore.Qt.ShiftModifier))
        if self.mode == "sketch":
            self.sketch_press(pos, more, double)
            return
        if self.mode == "feature" and self.draft.sketch in self.body.sketches:
            self.feature_press(pos, more)
            return
        self._pick(self._under(pos), more)

    def mouse_move(self, pos, held: bool):
        if self.mode == "sketch":
            self.sketch_move(pos, held)
            return
        if held:
            return
        what = self._under(pos)
        if what != self.hover:
            self.hover = what
            self._paint()
            self.view.render()

    def key_press(self, ev) -> bool:
        k, Q = ev.key(), QtCore.Qt
        if k == Q.Key_Escape:
            self.escape()
            return True
        if k in (Q.Key_Return, Q.Key_Enter):
            if self.mode == "feature":
                self.finish_feature()
            elif self.mode == "sketch" and self.pts:
                self.right_click(None)
            return True
        if k == Q.Key_Delete:
            if self.mode == "sketch":
                self.delete_chosen()
            elif self.mode == "idle":
                for i in [v for t, v in self.sel if t == "sketch"]:
                    self.delete_item(i)
            return True
        if self.mode == "sketch" and ev.text() and ev.text() in "0123456789.-" and not ev.modifiers() & Q.ControlModifier:
            return self.panel.start_typing(ev.text(), bool(self.pts))
        return False

    def keyPressEvent(self, ev):
        if ev.key() == QtCore.Qt.Key_Escape:
            self.escape()
        elif ev.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) and self.mode == "feature":
            self.finish_feature()
        else:
            super().keyPressEvent(ev)

    def escape(self):
        """Esc lùi từng nấc: thôi nét đang vẽ -> công cụ Chọn -> bỏ chọn; bảng thông số thì huỷ."""
        if self.mode == "sketch":
            if self.pts or self.tool != "select":
                self.set_tool("select") if not self.pts else self.right_click(None)
            else:
                self.chosen = set()
                self._draw_sketch()
                self.view.render()
                self.view.canvas.setFocus()
        elif self.mode == "feature":
            self.cancel_feature()
        else:
            self.mode, self.pending, self.sel = "idle", None, []
            self.say("")
            self.rebuild()

    def normal_to(self):
        """Nhìn vuông góc vào sketch đang vẽ hoặc mặt đang chọn."""
        if self.mode == "sketch":
            frame = self.frame
            pts = [q for c, _ in self.sketch.curves for q in sk.bbox([c])]
            if self.body.box is not None:
                pts += list(frame.to2d(p3._corners(self.body.box)))
            box = (np.min([*pts, (0, 0)], axis=0), np.max([*pts, (0, 0)], axis=0)) if pts else None
            self.view.look(frame, box)
            self._draw_sketch()
            self.view.render()
            return
        plane = self._picked_plane()
        if plane is None:
            self.say(tr("Chọn 1 mặt phẳng trước."), "warning")
            return
        frame = p3.Frame(plane.n, plane.d)
        box = None
        if self.body.box is not None:
            q = frame.to2d(p3._corners(self.body.box))
            box = (q.min(axis=0), q.max(axis=0))
        self.view.look(frame, box)
    def mouse_release(self, pos, mods):
        if self.mode == "sketch":
            self.sketch_release(pos, mods)

    def right_click(self, pos):
        if self.mode == "sketch" and self.pts:
            self.pts = []
            self._rubber()
            self.view.render()
        elif self.mode == "sketch" and self.tool != "select":
            self.set_tool("select")

    # ------------------------------------------------------------------ hoàn tác / file
    def undo(self):
        self._step(self._hist, self._future, self.part.undo)

    def redo(self):
        self._step(self._future, self._hist, self.part.redo)

    def _step(self, src, dst, whole):
        if self.mode == "sketch":                           # đang vẽ: hoàn tác từng nét của sketch
            if src:
                dst.append(self.sketch.curves)
                self.sketch = replace(self.sketch, curves=src.pop())
                self.chosen, self.pts = set(), []
                self._draw_sketch()
                self.view.render()
        elif self.mode != "feature" and whole():
            self.sel = []
            self.rebuild()

    def _ready(self) -> bool:
        """Đang vẽ / nhập dở thì chốt lại trước khi lưu, xuất."""
        if self.mode == "sketch":
            self.pending = None
            self.finish_sketch()
        elif self.mode == "feature":
            self.finish_feature()
        elif self.mode == "plane":
            self.escape()
        return self.mode == "idle"

    def keep_changes(self) -> bool:
        """Hỏi lưu trước khi bỏ bản đang mở. False = người dùng bấm Huỷ."""
        if self.mode == "feature":
            self.cancel_feature()
        if not self._ready():
            return False
        if not self.part.dirty:
            return True
        B = QtWidgets.QMessageBox
        box = B(B.Question, tr(TITLE), tr("Bản thiết kế chưa lưu. Lưu lại không?"), parent=self)
        yes = box.addButton(tr("Lưu"), B.AcceptRole)
        no = box.addButton(tr("Không lưu"), B.DestructiveRole)
        box.addButton(tr("Huỷ"), B.RejectRole)
        box.exec()
        got = box.clickedButton()
        box.deleteLater()
        return self.save() if got is yes else got is no

    def _load(self, part: p3.Part):
        self.part, self.sel = part, []
        self.rebuild(fit=True)
        self._report()

    def new_file(self):
        if self.keep_changes():
            self._load(p3.Part())

    def open_dialog(self):
        if not self.keep_changes():
            return
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Mở file thiết kế"), self._folder(), f"JPART (*{p3.SUFFIX})")
        if fn:
            self.open_file(fn)

    def open_file(self, fn: str):
        try:
            part = p3.Part.load(fn)
        except SketchError as e:
            self.warn(tr(str(e)))
            return
        except OSError as e:
            self.warn(why(e))
            return
        self.settings.setValue("design_dir", os.path.dirname(fn))
        self._load(part)

    def _folder(self) -> str:
        return os.path.dirname(self.part.path) if self.part.path else str(self.settings.value("design_dir", ""))

    def _ask_path(self, title: str, tail: str, kind: str) -> str:
        stem = os.path.splitext(os.path.basename(self.part.path))[0] if self.part.path else "linhkien"
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, title, os.path.join(self._folder(), stem + tail), kind)
        if fn:
            self.settings.setValue("design_dir", os.path.dirname(fn))
        return fn

    def save(self) -> bool:
        if not self._ready():
            return False
        fn = self.part.path or self._ask_path(tr("Lưu file thiết kế"), p3.SUFFIX, f"JPART (*{p3.SUFFIX})")
        if not fn:
            return False
        try:
            self.part.save(fn)
        except Exception as e:
            LOG.exception("Lỗi lưu file thiết kế")
            self.warn(why(e))
            return False
        self._title()
        self.say(tr("Đã lưu: {fn}", fn=fn))
        return True

    def _can_export(self) -> bool:
        if not self._ready():
            return False
        b = self.part.body()
        if b.shape is None:
            self.warn(tr("Chưa có khối 3D để xuất."))
            return False
        bad = [x.name for x in self.part.items if x.id in b.errors]
        if not bad:
            return True
        B = QtWidgets.QMessageBox
        return B.question(self, tr(TITLE), tr("Các bước đang lỗi nên không có trong khối: {list}.\nVẫn xuất?", list=", ".join(bad)),
                          B.Yes | B.No, B.No) == B.Yes

    def _export(self, work) -> bool:
        try:
            busy.run(self, tr("Đang xuất file..."), work)
        except Exception as e:
            LOG.exception("Lỗi xuất bản thiết kế")
            self.warn(tr(str(e)) if isinstance(e, SketchError) else why(e))
            return False
        return True

    def export_step(self):
        fn = self._can_export() and self._ask_path(tr("Lưu file STEP"), ".step", "STEP (*.step *.stp)")
        if fn and self._export(lambda: self.part.export_step(fn, os.path.splitext(os.path.basename(fn))[0])):
            self.say(tr("Đã lưu: {fn}", fn=fn))

    def export_block(self):
        fn = self._can_export() and self._ask_path(tr("Lưu file block 2D"), "_khoi.dxf", "DXF (*.dxf)")
        if not fn:
            return
        name = os.path.splitext(os.path.basename(fn))[0].removesuffix("_khoi") or "linhkien"
        step = os.path.join(os.path.dirname(fn), name + ".step")
        B = QtWidgets.QMessageBox
        if os.path.exists(step) and B.question(self, tr(TITLE), tr("File {fn} đã có. Ghi đè?", fn=step), B.Yes | B.No, B.No) != B.Yes:
            return
        if self._export(lambda: self.part.export_block(fn, step, name)):
            B.information(self, tr(TITLE), tr(
                "Đã tạo block trong:\n{fn}\nvà khối 3D:\n{step}\n\nMở file DXF trong CAD, chép block vào khung 'lapghep'. Khi dựng 3D, phần "
                "mềm lấy đúng khối trong file STEP, nên giữ file STEP lại (để cạnh bản vẽ lắp ghép cũng được).", fn=fn, step=step))

    # --- kéo thả file
    def dragEnterEvent(self, ev):
        if any(u.toLocalFile().lower().endswith((".dxf", ".dwg", p3.SUFFIX)) for u in ev.mimeData().urls()):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for u in ev.mimeData().urls():
            fn = u.toLocalFile()
            if fn.lower().endswith(p3.SUFFIX):
                QtCore.QTimer.singleShot(0, lambda: self.keep_changes() and self.open_file(fn))
                return
            if fn.lower().endswith((".dxf", ".dwg")) and self.mode != "feature":
                QtCore.QTimer.singleShot(0, lambda: self.import_file(fn))
                return

    def closeEvent(self, ev):
        if not self.keep_changes():
            ev.ignore()
            return
        self.view.close_plotter()
        super().closeEvent(ev)
        self.closed.emit()
