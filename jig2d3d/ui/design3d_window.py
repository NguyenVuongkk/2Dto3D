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
from .design3d_panels import FeaturePanel, SketchPanel, fmt
from .icons import load_icon
from .nav3d import VIEWS, set_view

LOG = logging.getLogger("jig2d3d")
TITLE = "Thiết kế 3D"
PLANES = {"TOP": "Mặt bằng (Top – XY)", "FRONT": "Mặt trước (Front – XZ)", "RIGHT": "Mặt phải (Right – YZ)"}
HOME = QtCore.Qt.UserRole
CMD = {  # nút lệnh dựng khối: tên -> (icon, chữ, chú thích, kind, cut)
    "extrude": ("d3_extrude", "Extrude", "Đùn biên dạng kín thành khối", p3.EXTRUDE, False),
    "extrude_cut": ("d3_extrude_cut", "Extrude Cut", "Đùn biên dạng kín để cắt khối", p3.EXTRUDE, True),
    "revolve": ("d3_revolve", "Revolve", "Xoay biên dạng kín quanh 1 trục thành khối", p3.REVOLVE, False),
    "revolve_cut": ("d3_revolve_cut", "Revolve Cut", "Xoay biên dạng kín quanh 1 trục để cắt khối", p3.REVOLVE, True),
    "fillet": ("d3_fillet", "Fillet", "Bo tròn cạnh", p3.FILLET, False),
    "chamfer": ("d3_chamfer", "Chamfer", "Vát mép cạnh", p3.CHAMFER, False),
}
DRAW = {"select": ("d3_select", "Chọn"), "line": ("d3_line", "Đường thẳng"), "center": ("d3_center", "Đường tâm"),
        "rect": ("d3_rect", "Chữ nhật"), "circle": ("d3_circle", "Đường tròn"), "arc": ("d3_arc", "Cung 3 điểm"),
        "trim": ("d3_trim", "Trim")}


class DesignWindow(QtWidgets.QMainWindow):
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
        for key, (icon, text, tip, kind, cut) in CMD.items():
            add(c, key, icon, text, tip, lambda kind=kind, cut=cut: self.start_feature(kind, cut))
        self.addToolBar(c)
        self.addToolBarBreak()
        self.draw_bar = d = bar(20)
        group = QtGui.QActionGroup(self)
        for key, (icon, text) in DRAW.items():
            add(d, "t_" + key, icon, text, "", lambda key=key: self.set_tool(key), True)
            group.addAction(self.acts["t_" + key])
        d.addSeparator()
        add(d, "aux", "d3_center", "Nét phụ", "Đổi nét đang chọn thành nét phụ / nét thường", self.toggle_aux)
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
        for k in CMD:
            a[k].setEnabled(m in ("idle", "plane") or (m == "sketch" and CMD[k][3] in (p3.EXTRUDE, p3.REVOLVE)))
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

    # ------------------------------------------------------------------ sketch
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

    # ------------------------------------------------------------------ Extrude / Revolve / Fillet / Chamfer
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
            return
        if self.mode == "feature" and self.draft.sketch in self.body.sketches:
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
            return
        self._pick(self._under(pos), more)

    def mouse_move(self, pos, held: bool):
        if self.mode == "sketch":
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
            return
        if held:
            return
        what = self._under(pos)
        if what != self.hover:
            self.hover = what
            self._paint()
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

    def mouse_release(self, pos, mods):
        if self.mode != "sketch" or self._press is None:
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

    def right_click(self, pos):
        if self.mode == "sketch" and self.pts:
            self.pts = []
            self._rubber()
            self.view.render()
        elif self.mode == "sketch" and self.tool != "select":
            self.set_tool("select")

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


def _crosses(q, lo, hi) -> bool:
    """Đường gấp khúc có đi ngang qua khung chữ nhật không (các đỉnh đều nằm ngoài)."""
    import shapely
    return bool(shapely.LineString(q).intersects(shapely.box(*lo, *hi))) if len(q) > 1 else False
