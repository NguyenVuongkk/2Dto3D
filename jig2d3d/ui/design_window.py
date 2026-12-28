"""Cửa sổ 'Thiết kế 3D': hình chiếu bằng ở giữa, 4 hình chiếu phụ ở 4 phía, dòng lệnh và bộ lệnh như AutoCAD.

Vẽ biên dạng ở hình nào rồi EXTRUDE / CUT thì khối sinh ra từ hình đó, 4 hình còn lại tự hiện hình chiếu tương ứng. Phần tính
toán nằm ở `core/design.py` (khối), `core/design_cmd.py` (lệnh), `core/sketch.py` (nét); ở đây chỉ nối với giao diện."""
from __future__ import annotations

import logging
import os
from dataclasses import replace

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import design as ds
from ..core import multi_view as mv
from ..core import sketch as sk
from ..core.design_cmd import ALIASES, SHORT, Engine, drag_grip, paste
from ..core.safe_file import check_writable, why
from ..core.sketch import SketchError
from ..i18n import Bind, tr
from . import busy, theme
from .design_canvas import DesignCanvas, Shade

LOG = logging.getLogger("jig2d3d")
Q = QtCore.Qt
TITLES = {mv.TOP: "Hình chiếu bằng", "TREN": "Bên trên", "DUOI": "Bên dưới", "TRAI": "Bên trái", "PHAI": "Bên phải"}
# chữ trên nút, chú thích; tên tắt lấy từ SHORT
GROUPS = (
    ("Vẽ", (("LINE", "Đường thẳng"), ("PLINE", "Đa tuyến"), ("RECTANG", "Chữ nhật"), ("CIRCLE", "Đường tròn"),
            ("ARC", "Cung tròn"), ("ELLIPSE", "Elip"), ("POLYGON", "Đa giác đều"))),
    ("Sửa", (("ERASE", "Xoá"), ("MOVE", "Dời"), ("COPY", "Chép"), ("ROTATE", "Xoay"), ("MIRROR", "Đối xứng"),
             ("SCALE", "Phóng to / thu nhỏ"), ("OFFSET", "Dời song song"), ("TRIM", "Cắt bớt"), ("EXTEND", "Kéo dài"),
             ("FILLET", "Bo góc"), ("CHAMFER", "Vát góc"), ("STRETCH", "Kéo giãn"), ("ARRAY", "Mảng"),
             ("JOIN", "Nối nét"), ("EXPLODE", "Tách đa tuyến"), ("DIST", "Đo khoảng cách"))),
    ("Khối 3D", (("EXTRUDE", "Đùn biên dạng kín thành khối"), ("CUT", "Cắt khối theo biên dạng kín"),
                 ("GOC", "Bắt điểm gốc của linh kiện vào gốc toạ độ"), ("LKMOI", "Thêm linh kiện mới"),
                 ("HETRUC", "Đổi hướng trục X / Y / Z và gốc toạ độ khi lỡ vẽ sai hệ trục"))),
)
CAPTIONS = {"RECTANG": "RECTANG", "GOC": "BẮT GỐC", "LKMOI": "LK MỚI", "HETRUC": "ĐỔI TRỤC", "EXTRUDE": "ĐÙN", "CUT": "CẮT"}
SOLID = {"EXTRUDE", "CUT", "GOC", "LKMOI", "HETRUC"}
MODES = (("snap", "BẮT ĐIỂM", "F3", "Bắt điểm: đầu mút, trung điểm, tâm, giao điểm…"),
         ("ortho", "ORTHO", "F8", "Chỉ vẽ ngang / dọc (giữ Shift để đổi tạm)"),
         ("polar", "POLAR", "F10", "Tự dóng theo góc 45°"),
         ("grid", "LƯỚI", "F7", "Hiện lưới"),
         ("grid_snap", "BƯỚC 1 MM", "F9", "Chuột nhảy theo bước 1 mm"),
         ("dyn", "DYN", "F12", "Bật: toạ độ gõ từ điểm thứ 2 tính từ điểm trước (gõ # để tính từ gốc). Tắt: tính từ gốc "
                              "(gõ @ để tính từ điểm trước)"),
         ("hidden", "NÉT KHUẤT", "", "Hiện nét khuất của khối bằng nét đứt"))
# cỡ ban đầu của 4 hình phụ (rộng với hình trái / phải, cao với hình trên / dưới): nhỏ để hình chiếu bằng to nhất
SIDES = {"TREN": 120, "DUOI": 120, "TRAI": 140, "PHAI": 140}
BESIDE = ("TRAI", "PHAI")
MIDDLE = ("TREN", mv.TOP, "DUOI")                # cột giữa, từ trên xuống
STRIP = 30                                       # bề rộng dải còn lại của hình trái / phải khi thu gọn
ON_FIRST = {"snap", "polar", "grid", "dyn", "hidden"}


class CommandLine(QtWidgets.QLineEdit):
    """Dòng lệnh: phím cách = Enter (trừ lúc nhập tên), Esc = huỷ, phím tắt Ctrl dành cho cửa sổ thiết kế."""

    def __init__(self, win: "DesignWindow"):
        super().__init__()
        self.win = win

    def event(self, ev):
        if ev.type() == QtCore.QEvent.ShortcutOverride and ev.modifiers() & Q.ControlModifier:
            ev.ignore()                          # để Ctrl+Z / C / V / A của cửa sổ chạy
            return False
        return super().event(ev)

    def keyPressEvent(self, ev):
        k = ev.key()
        ask = self.win.engine.ask
        if k in (Q.Key_Return, Q.Key_Enter) or (k == Q.Key_Space and not (ask and ask.kind == "text")):
            text = self.text()
            self.clear()
            self.win.typed_line(text)
        elif k == Q.Key_Escape:
            self.clear()
            self.win.escape()
        elif k == Q.Key_Delete and not self.text():
            self.win.run("ERASE") if self.win.engine.selection and not self.win.engine.busy else None
        else:
            super().keyPressEvent(ev)
            self.win.redraw()


class Pane(QtWidgets.QFrame):
    """Khung hình chiếu + thanh tên có nút phóng to và nút thu gọn."""

    def __init__(self, view: str, win: "DesignWindow"):
        super().__init__()
        self.view = view
        self.canvas = DesignCanvas(view, win.engine, win)
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(1, 1, 1, 1)
        box.setSpacing(0)
        self.head = head = QtWidgets.QWidget()
        head.installEventFilter(self)
        row = QtWidgets.QHBoxLayout(head)
        row.setContentsMargins(8, 0, 2, 0)
        row.setSpacing(2)
        self.title = QtWidgets.QLabel()
        self.title.setMinimumWidth(1)            # khung kéo hẹp thì cắt bớt tên, không chặn lại
        row.addWidget(self.title, 1)
        self.buttons = {}

        def button(key, text, tip, fn):
            b = QtWidgets.QToolButton()
            b.setFocusPolicy(Q.NoFocus)
            win.tx.add(b.setText, text)
            win.tx.add(b.setToolTip, tip)
            b.clicked.connect(lambda _=False: fn())
            row.addWidget(b)
            self.buttons[key] = b
        if self.canvas.can_turn:
            button("flat", "Về hình chiếu bằng", "Thôi xoay, về nhìn thẳng từ trên xuống để vẽ", self.canvas.flat)
            self.buttons["flat"].setVisible(False)
            button("iso", "Xem 3D", "Xoay chéo để xem khối (hoặc giữ Shift + kéo chuột giữa)", self.canvas.iso)
        if view in SIDES:
            self.canvas.setMinimumSize(60, 40)
        button("small", "–", "Thu gọn / mở lại hình này", lambda: win.toggle_small(view))
        button("max", "⤢", "Phóng to / thu về khung này (nhấp đúp vào tên hình)", lambda: win.toggle_max(view))
        box.addWidget(head)
        box.addWidget(self.canvas, 1)
        box.addStretch(0)                        # lúc thu gọn: thanh tên nằm trên cùng
        head.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)
        self.win = win

    def eventFilter(self, _, ev):
        if ev.type() == QtCore.QEvent.MouseButtonDblClick:
            self.win.toggle_max(self.view)
            return True
        return False

    def fold(self, on: bool):
        """Thu gọn: chỉ còn thanh tên (hình trên / dưới) hoặc 1 dải hẹp có nút mở lại (hình trái / phải)."""
        beside = self.view in BESIDE
        self.canvas.setVisible(not on)
        self.title.setVisible(not (on and beside))
        self.buttons["max"].setVisible(not (on and beside))
        if self.canvas.can_turn:
            self.buttons["iso"].setVisible(not on)
            self.buttons["flat"].setVisible(not on and self.canvas.turned)
        self.buttons["small"].setText("+" if on else "–")
        self.head.layout().setContentsMargins(*((0, 0, 0, 0) if on and beside else (8, 0, 2, 0)))
        free = 16777215                          # QWIDGETSIZE_MAX của Qt
        if beside:
            self.setMaximumWidth(STRIP if on else free)
        else:
            self.setMaximumHeight(self.strip() if on else free)

    def strip(self) -> int:
        """Bề dày còn lại khi thu gọn."""
        return STRIP if self.view in BESIDE else self.head.sizeHint().height() + 2

    def mark(self, active: bool):
        color = theme.ACCENT if active else theme.BORDER
        self.setStyleSheet(f"Pane {{ border: 1px solid {color}; }}")


class SidePanel(QtWidgets.QFrame):
    """Bảng ở mép cửa sổ (cột lệnh, danh sách linh kiện) thu gọn được thành 1 dải hẹp."""
    folded = QtCore.Signal()

    def __init__(self, title: str, body: QtWidgets.QWidget, width: int, tx: Bind, fixed: bool = False):
        super().__init__()
        self.body, self.wide, self.fixed, self.small = body, width, fixed, False
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 4, 0, 0)
        self.title = QtWidgets.QLabel()
        self.title.setContentsMargins(6, 0, 0, 0)
        tx.add(self.title.setText, title)
        theme.set_prop(self.title, role="heading")
        self.button = QtWidgets.QToolButton()
        self.button.setFocusPolicy(Q.NoFocus)
        tx.add(self.button.setToolTip, "Thu gọn / mở lại bảng này")
        self.button.clicked.connect(lambda _=False: self.fold(not self.small))
        row.addWidget(self.title, 1)
        row.addWidget(self.button)
        box.addLayout(row)
        box.addWidget(body, 1)
        box.addStretch(0)
        self.fold(False)

    def fold(self, on: bool):
        if on and not self.small and self.isVisible() and not self.fixed:
            self.wide = self.width()             # mở lại đúng bề rộng cũ
        self.small = on
        self.body.setVisible(not on)
        self.title.setVisible(not on)
        self.button.setText("+" if on else "–")
        self.setMinimumWidth(STRIP if on else self.wide if self.fixed else 0)
        self.setMaximumWidth(STRIP if on else self.wide if self.fixed else 16777215)
        self.folded.emit()


class FeatureDialog(QtWidgets.QDialog):
    """Sửa số của 1 bước đùn / cắt, tính theo toạ độ thật trên trục."""

    def __init__(self, parent, f: ds.Feature):
        super().__init__(parent)
        self.setWindowTitle(tr("Sửa khối"))
        self.f = f
        axis, self.sign = ds.axis_of(f.view) if f.view else ("", 1)
        form = QtWidgets.QFormLayout(self)
        lo, hi = (f.lo, f.hi) if self.sign > 0 else (-f.hi, -f.lo)
        self.op = QtWidgets.QComboBox()
        self.op.addItem(tr("Đùn thêm vật liệu"), ds.ADD)
        self.op.addItem(tr("Cắt bỏ vật liệu"), ds.CUT)
        self.op.setCurrentIndex(0 if f.op == ds.ADD else 1)
        form.addRow(tr("Kiểu:"), self.op)
        self.lo, self.hi = self._spin(lo), self._spin(hi)
        form.addRow(tr("Từ toạ độ {k}:", k=axis), self.lo)
        form.addRow(tr("Đến toạ độ {k}:", k=axis), self.hi)
        self.through = QtWidgets.QCheckBox(tr("Cắt xuyên suốt"))
        self.through.setChecked(f.through)
        form.addRow(self.through)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.op.currentIndexChanged.connect(self._sync)
        self.through.toggled.connect(self._sync)
        self._sync()

    @staticmethod
    def _spin(v):
        s = QtWidgets.QDoubleSpinBox()
        s.setDecimals(3)
        s.setRange(-1e5, 1e5)
        s.setValue(v)
        return s

    def _sync(self, *_):
        cut = self.op.currentData() == ds.CUT
        self.through.setEnabled(cut)
        fixed = not (cut and self.through.isChecked())
        self.lo.setEnabled(fixed)
        self.hi.setEnabled(fixed)

    def result_feature(self) -> ds.Feature:
        a, b = sorted((self.lo.value() * self.sign, self.hi.value() * self.sign))
        cut = self.op.currentData() == ds.CUT
        return replace(self.f, op=self.op.currentData(), lo=a, hi=b, through=cut and self.through.isChecked())


class DesignWindow(QtWidgets.QMainWindow):
    closed = QtCore.Signal()

    def __init__(self, parent=None, settings=None):
        super().__init__(parent)
        self.settings = settings or QtCore.QSettings("jig2d3d", "jig2d3d")
        self.tx = Bind()
        self.engine = Engine(ds.Design())
        self.engine.log = self.say
        self.engine.changed = self.design_changed
        self.engine.refs = self.refs
        self.engine.refit = lambda: setattr(self, "_want_fit", True)
        self._want_fit = False                   # tính xong hình chiếu thì canh lại các khung
        saved = str(self.settings.value("design_modes", ",".join(sorted(ON_FIRST)))).split(",")
        self.modes = {key: key in saved for key, *_ in MODES}
        self.engine.relative = self.modes["dyn"]
        self.snap_kinds = {"END", "MID", "CEN", "QUA", "INT", "PER", "TAN"}
        self.shade = Shade()
        self._proj: dict = {}                    # hình -> kết quả ds.project
        self._stale = set(ds.PLANES)
        self._parts = self.engine.design.parts
        self._sides: dict = {}
        self.big: str | None = None              # hình đang phóng to
        self.sides, self.small = self._load_sides()   # cỡ 4 hình phụ, các hình đang thu gọn
        self._home: dict = {}                    # hình -> (tỉ lệ, tâm) lúc vừa khung: còn nguyên thì đổi cỡ khung mới canh lại
        self._refit = QtCore.QTimer(self)
        self._refit.setSingleShot(True)
        self._refit.setInterval(0)
        self._refit.timeout.connect(lambda: self.fit_all(keep=True))
        self.editing = None                      # đang sửa biên dạng: (mã linh kiện, số bước, State trước đó, số bước undo)
        self._timer = QtCore.QTimer(self)        # tính các hình còn lại sau khi hình đang vẽ đã hiện
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._work)
        self._build_ui()
        self.setAcceptDrops(True)
        self._title()
        self._tree()
        self.activate(mv.TOP)
        self.resize(1360, 860)

    # ================================================================ giao diện
    def _build_ui(self):
        tb = self.addToolBar("file")
        tb.setMovable(False)
        for item in (
                ("Mới", "Bản thiết kế mới (Ctrl+N)", "Ctrl+N", self.new_file),
                ("Mở", "Mở bản thiết kế .jig3d (Ctrl+O)", "Ctrl+O", self.open_dialog),
                ("Lưu", "Lưu bản thiết kế (Ctrl+S)", "Ctrl+S", self.save),
                ("Lưu ra file khác", "Lưu bản thiết kế ra file khác (Ctrl+Shift+S)", "Ctrl+Shift+S", self.save_as),
                None,
                ("Nhập DXF / DWG", "Đưa nét vẽ của file AutoCAD vào hình đang vẽ (DWG cần máy có AutoCAD)", "",
                 self.import_cad),
                ("Dán từ AutoCAD", "Dán hình vừa Ctrl+C trong AutoCAD vào hình đang vẽ (Ctrl+V)", "Ctrl+V", self.paste),
                None,
                ("Quay lại", "Bỏ bước vừa làm (Ctrl+Z)", "Ctrl+Z", lambda: self.run("UNDO")),
                ("Làm lại", "Làm lại bước vừa bỏ (Ctrl+Y)", "Ctrl+Y", lambda: self.run("REDO")),
                ("Thu vừa", "Đưa cả 5 hình về vừa khung (Ctrl+0)", "Ctrl+0", self.fit_all),
                None,
                ("Xuất STEP", "Ghi các linh kiện đang hiện ra file STEP", "", self.export_step),
                ("Xuất DXF hình chiếu", "Ghi 5 hình chiếu ra file DXF", "", self.export_dxf)):
            if item is None:
                tb.addSeparator()
                continue
            text, tip, key, fn = item
            a = tb.addAction("")
            a.triggered.connect(lambda _=False, fn=fn: fn())
            self.tx.add(a.setText, text)
            self.tx.add(a.setToolTip, tip)
            if key:
                a.setShortcut(key)
            tb.widgetForAction(a).setFocusPolicy(Q.NoFocus)
        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(6, 6, 6, 6)
        lv.setSpacing(4)
        for title, cmds in GROUPS:
            lb = QtWidgets.QLabel()
            self.tx.add(lb.setText, title)
            theme.set_prop(lb, role="heading")
            lv.addWidget(lb)
            grid = QtWidgets.QGridLayout()
            grid.setSpacing(3)
            for k, (name, tip) in enumerate(cmds):
                b = QtWidgets.QPushButton()
                b.setFocusPolicy(Q.NoFocus)
                self.tx.add(b.setText, CAPTIONS.get(name, name))
                keys = " / ".join(SHORT.get(name, name).split())
                self.tx.add(lambda t, b=b, keys=keys: b.setToolTip(f"{t}  –  {keys}"), tip)
                b.clicked.connect(lambda _=False, n=name: self.run(n))
                grid.addWidget(b, k // 2, k % 2)
            lv.addLayout(grid)
        lv.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Q.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.tools = SidePanel("Lệnh", scroll, 214, self.tx, fixed=True)

        # ---- 5 khung hình
        self.panes = {v: Pane(v, self) for v in ds.PLANES}
        for v, p in self.panes.items():
            self.tx.add(p.title.setText, TITLES[v])
            p.canvas.activated.connect(self.activate)
            p.canvas.moved.connect(self._moved)
            p.canvas.touched.connect(self.refresh_prompt)
            p.canvas.part_clicked.connect(self._part_clicked)
        # hình trái / phải cao hết khung, hình trên / dưới nằm trong cột giữa: không bỏ trống 4 góc
        self.cols, self.rows = QtWidgets.QSplitter(Q.Horizontal), QtWidgets.QSplitter(Q.Vertical)
        for box, items in ((self.rows, MIDDLE), (self.cols, ("TRAI", None, "PHAI"))):
            for v in items:
                box.addWidget(self.panes[v] if v else self.rows)
            box.setChildrenCollapsible(False)
            box.setHandleWidth(6)
            box.setStretchFactor(0, 0)
            box.setStretchFactor(1, 1)           # cửa sổ to ra thì chỉ hình chiếu bằng to theo
            box.setStretchFactor(2, 0)
            box.splitterMoved.connect(self._dragged)

        # ---- dòng lệnh
        self.history = QtWidgets.QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setMaximumBlockCount(500)
        self.history.setFixedHeight(64)
        self.history.setFocusPolicy(Q.NoFocus)
        self.lb_prompt = QtWidgets.QLabel()
        self.line = CommandLine(self)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.lb_prompt)
        self.choice_row, self.choices = QtWidgets.QHBoxLayout(), ()      # nút của câu hỏi, vd xoay trục X / Y / Z
        self.choice_row.setSpacing(3)
        row.addLayout(self.choice_row)
        row.addWidget(self.line, 1)

        # ---- thanh báo đang sửa biên dạng
        self.bar = QtWidgets.QFrame()
        self.bar.setObjectName("reloadBar")
        br = QtWidgets.QHBoxLayout(self.bar)
        br.setContentsMargins(8, 4, 8, 4)
        self.lb_bar = QtWidgets.QLabel()
        br.addWidget(self.lb_bar, 1)
        for text, fn in (("Xong biên dạng", self.finish_profile), ("Bỏ sửa", self.drop_profile)):
            b = QtWidgets.QPushButton()
            b.setFocusPolicy(Q.NoFocus)
            self.tx.add(b.setText, text)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            br.addWidget(b)
        self.bar.setVisible(False)

        mid = QtWidgets.QWidget()
        mvb = QtWidgets.QVBoxLayout(mid)
        mvb.setContentsMargins(4, 4, 4, 4)
        mvb.setSpacing(4)
        mvb.addWidget(self.bar)
        mvb.addWidget(self.cols, 1)
        mvb.addWidget(self.history)
        mvb.addLayout(row)

        # ---- danh sách linh kiện
        right = QtWidgets.QWidget()
        rv = QtWidgets.QVBoxLayout(right)
        rv.setContentsMargins(6, 6, 6, 6)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(Q.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.itemClicked.connect(self._tree_clicked)
        self.tree.itemDoubleClicked.connect(self._tree_double)
        self.tree.itemChanged.connect(self._tree_checked)
        rv.addWidget(self.tree, 1)
        tip = QtWidgets.QLabel()
        tip.setWordWrap(True)
        self.tx.add(tip.setText, "Dòng in đậm là linh kiện đang vẽ. Nhấp đúp vào bước đùn / cắt để sửa số, chuột phải để sửa "
                                 "biên dạng, đổi tên, đổi màu, xoá.")
        theme.set_prop(tip, role="muted")
        rv.addWidget(tip)

        self.parts_panel = SidePanel("Linh kiện", right, 240, self.tx)
        self.split = split = QtWidgets.QSplitter()
        for w in (self.tools, mid, self.parts_panel):
            split.addWidget(w)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setCollapsible(0, False)
        split.setCollapsible(2, False)
        split.setSizes([214, 900, 240])
        split.splitterMoved.connect(lambda *_: self._refit.start())
        self.setCentralWidget(split)
        shut = str(self.settings.value("design_panels", "")).split(",")
        for name, panel in (("lenh", self.tools), ("linhkien", self.parts_panel)):
            panel.fold(name in shut)
            panel.folded.connect(self._panels_changed)

        # ---- thanh trạng thái
        bar = self.statusBar()
        self.lb_at = QtWidgets.QLabel()
        bar.addWidget(self.lb_at, 1)
        self.mode_buttons = {}
        for key, text, short, tip in MODES:
            b = QtWidgets.QToolButton()
            b.setCheckable(True)
            b.setStyleSheet("QToolButton { min-height: 20px; }")
            b.setChecked(self.modes[key])
            b.setFocusPolicy(Q.NoFocus)
            self.tx.add(b.setText, text)
            self.tx.add(lambda t, b=b, s=short: b.setToolTip(f"{t} ({s})" if s else t), tip)
            b.toggled.connect(lambda on, k=key: self.set_mode(k, on))
            bar.addPermanentWidget(b)
            self.mode_buttons[key] = b
            if short:
                QtGui.QShortcut(QtGui.QKeySequence(short), self, b.toggle)
        for key, fn in (("Ctrl+C", lambda: self.run("COPYCLIP")), ("Ctrl+A", self.select_all),
                        ("F2", self._grow_history)):
            QtGui.QShortcut(QtGui.QKeySequence(key), self, fn)
        for k, v in enumerate(ds.PLANES, 1):
            QtGui.QShortcut(QtGui.QKeySequence(f"Ctrl+{k}"), self, lambda v=v: self.toggle_max(v))

    def apply_lang(self):
        self.tx.apply()
        self._title()
        self._tree()
        self.refresh_prompt()

    def _title(self):
        name = os.path.basename(self.design.path) if self.design.path else tr("Chưa đặt tên")
        self.setWindowTitle(f"{'*' if self.design.dirty else ''}{name} – {tr('Thiết kế 3D')}")

    def _grow_history(self):
        self.history.setFixedHeight(64 if self.history.height() > 64 else 260)

    @property
    def design(self) -> ds.Design:
        return self.engine.design

    @property
    def canvas(self) -> DesignCanvas:
        return self.panes[self.engine.view].canvas

    def showEvent(self, ev):
        super().showEvent(ev)
        self._arrange()
        QtCore.QTimer.singleShot(0, self.fit_all)
        self.line.setFocus()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._refit.start()

    # ================================================================ khung hình
    def activate(self, view: str):
        """Khung đang vẽ. Lệnh đang dở thì vẫn ở khung cũ, trừ khi chưa chấm điểm nào."""
        e = self.engine
        if view != e.view and e.busy:
            started = e.ask.kind != "key" and (e.ask.base is not None or e._picked or e.design.state is not e._before)
            if started:
                self.say(tr("Lệnh đang dở ở {v}. Bấm Esc để huỷ rồi mới sang hình khác.", v=tr(TITLES[e.view]).lower()))
                return
        if view != e.view:
            self.panes[e.view].canvas.drop_box()
            e.view = view
        if view in self.small and self.big is None:          # sửa biên dạng ở hình đang thu gọn: mở ra mới thấy
            self.toggle_small(view)
        for v, p in self.panes.items():
            p.mark(v == view)
        self.refresh_prompt()

    def toggle_max(self, view: str):
        """Phóng to 1 hình để vẽ, hoặc thu về đủ 5 hình."""
        self.big = None if self.big == view else view
        self._arrange()
        if self.big is not None:
            self.activate(view)
        QtCore.QTimer.singleShot(0, self.fit_all)

    def toggle_small(self, view: str):
        """Thu gọn 1 hình thành dải hẹp (các hình còn lại to ra lấp chỗ), hoặc mở lại đúng cỡ cũ."""
        if view not in self.small:
            others = [v for v in ds.PLANES if v != view and v not in self.small]
            if not others:
                self.say(tr("Phải còn ít nhất 1 hình đang mở."))
                return
            if view == self.engine.view:
                self.activate(others[0])
                if self.engine.view == view:                 # lệnh đang dở ở chính hình này
                    return
        self.small ^= {view}
        if self.big == view:
            self.big = None
        self._arrange()
        self._save_sides()
        self._refit.start()

    def _panels_changed(self):
        """Cột lệnh / bảng linh kiện vừa thu gọn hoặc mở lại: vùng vẽ lấp chỗ trống."""
        a, b = (STRIP if p.small else p.wide for p in (self.tools, self.parts_panel))
        self.split.setSizes([a, max(self.split.width() - 2 * self.split.handleWidth() - a - b, 1), b])
        self.settings.setValue("design_panels", ",".join(
            n for n, p in (("lenh", self.tools), ("linhkien", self.parts_panel)) if p.small))
        self._refit.start()

    def default_sides(self):
        """4 hình phụ về cỡ ban đầu."""
        self.sides, self.small, self.big = dict(SIDES), set(), None
        self._arrange()
        self._save_sides()
        QtCore.QTimer.singleShot(0, self.fit_all)

    def _arrange(self):
        """Xếp 5 khung theo hình đang phóng to (`big`), hình đang thu gọn (`small`) và cỡ 4 hình phụ (`sides`)."""
        for v, p in self.panes.items():
            p.setVisible(self.big in (None, v))
            p.buttons["max"].setText("⤢" if self.big is None else "⤡")
            p.fold(v in self.small and self.big != v)
        self.rows.setVisible(self.big not in BESIDE)
        shut = self.big is None and self.small.issuperset(MIDDLE)     # cả cột giữa thu gọn: nhường chỗ cho hình trái / phải
        self.rows.setMaximumWidth(SIDES["TRAI"] if shut else 16777215)
        if shut:                                 # 3 thanh tên không được ghìm chiều cao của cả vùng vẽ
            self.panes["DUOI"].setMaximumHeight(16777215)
        if self.big is not None:
            return
        mid = SIDES["TRAI"] if shut else None
        top = self.panes[mv.TOP].strip() if mv.TOP in self.small else None
        for box, pair, full, fixed in ((self.cols, BESIDE, self.cols.width(), mid),
                                       (self.rows, MIDDLE[::2], self.cols.height(), top)):
            full -= 2 * box.handleWidth()
            size = {v: self.panes[v].strip() if v in self.small else min(self.sides[v], full * 2 // 5) for v in pair}
            wide = [v for v in pair if v not in self.small]
            if fixed is not None and wide:                   # khung giữa thu gọn: 2 hình hai bên chia nhau chỗ trống
                spare = full - fixed - sum(size[v] for v in pair if v in self.small)
                total = sum(self.sides[v] for v in wide)
                size.update({v: spare * self.sides[v] // total for v in wide})
            n, m = (size[v] for v in pair)
            box.setSizes([n, max(full - n - m, 1), m])

    def _dragged(self, *_):
        """Người dùng vừa kéo ranh giới giữa 2 khung."""
        for box, names, shut in ((self.cols, BESIDE, self.small.issuperset(MIDDLE)),
                                 (self.rows, MIDDLE[::2], mv.TOP in self.small)):
            if shut:                                         # đang chia nhau chỗ trống, không phải cỡ người dùng chọn
                continue
            for v, n in zip(names, box.sizes()[::2]):
                if v not in self.small and n > 0:
                    self.sides[v] = n
        self._save_sides()
        self._refit.start()

    def _load_sides(self) -> tuple[dict, set]:
        sides, small = dict(SIDES), set()
        for item in str(self.settings.value("design_sides", "")).split(";"):
            v, _, rest = item.partition(":")
            n, _, fold = rest.partition(":")
            if v in SIDES and n.isdigit() and int(n) > 0:
                sides[v] = int(n)
                if fold == "1":
                    small.add(v)
        return sides, small

    def _save_sides(self):
        self.settings.setValue("design_sides", ";".join(f"{v}:{n}:{int(v in self.small)}" for v, n in self.sides.items()))

    def fit_all(self, keep: bool = False):
        """Mọi hình đang hiện vừa khung. Hình chiếu bằng to hết cỡ; hình phụ cùng tỉ lệ và gióng thẳng với nó, chỗ nào hẹp quá
        thì tự nhỏ lại cho vừa. keep: chừa các hình người dùng đang phóng / dịch riêng."""
        top = self.panes[mv.TOP].canvas
        lead = top.isVisible() and not top.turned
        k = top.fit_scale(self.extent(mv.TOP)) if lead else None
        for v, p in self.panes.items():
            c = p.canvas
            if not c.isVisible() or keep and v in self._home and self._home[v] != (c.scale, c.center):
                continue
            box = c.turned_extent() if c.turned else self.extent(v)
            own = c.fit_scale(self.extent(v, bare=True) if lead and v in SIDES else box)     # khung hẹp: bớt lề để giữ tỉ lệ
            c.fit(box, own if k is None else min(k, own))
            if lead and v in SIDES and k <= own:             # cùng tỉ lệ: gióng thẳng hàng với hình chiếu bằng
                (x0, y0), (x1, y1) = self.extent(mv.TOP)
                off = c.mapToGlobal(QtCore.QPointF(c.width() / 2, c.height() / 2)) - top.mapToGlobal(
                    QtCore.QPointF(top.width() / 2, top.height() / 2))
                c.center = ((c.center[0], (y0 + y1) / 2 - off.y() / k) if v in BESIDE else
                            ((x0 + x1) / 2 + off.x() / k, c.center[1]))
            self._home[v] = (c.scale, c.center)

    def extent(self, view: str, bare: bool = False):
        """Khung bao mọi thứ của 1 hình, gồm cả gốc toạ độ. bare: không chừa lề."""
        got = [c for seen, _ in self.projection(view).values() for c in seen]
        got += [e.cur for e in self.design.ents if e.view == view] + self.side_lines(view)
        box = sk.bbox(got)
        if box is None:
            return (-60.0, -40.0), (60.0, 40.0)
        lo, hi = np.minimum(box[0], 0), np.maximum(box[1], 0)
        pad = 0.0 if bare else max(float((hi - lo).max()) * 0.05, 1.0)
        return tuple(lo - pad), tuple(hi + pad)

    def corners(self) -> list:
        """Góc hộp bao các khối và đầu các nét, trong không gian."""
        out = [(0.0, 0.0, 0.0)]
        for p in self.design.parts:
            box = ds.solid(p).box
            if p.visible and box:
                out += [(box[i][0], box[j][1], box[k][2]) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
        for e in self.design.ents:
            lo, hi = sk.bbox([e.cur])
            out += [ds.to_world(*q, e.view) for q in (lo, hi)]
        return out if len(out) > 1 else [(-60.0, -40.0, 0.0), (60.0, 40.0, 0.0)]

    def middle(self):
        c = np.array(self.corners())
        return (c.min(axis=0) + c.max(axis=0)) / 2

    def turn_changed(self):
        self.panes[mv.TOP].buttons["flat"].setVisible(self.panes[mv.TOP].canvas.turned)

    def redraw(self):
        for p in self.panes.values():
            if p.isVisible():
                p.canvas.update()

    # ================================================================ hình chiếu
    def projection(self, view: str) -> dict:
        """mã linh kiện -> (nét thấy, nét khuất). Hình chưa kịp tính lại thì trả bản cũ."""
        return self._proj.get(view, {})

    def refs(self, view: str, parts=None) -> list:
        got = self.projection(view)
        return [c for pid, (seen, hidden) in got.items() if parts is None or pid in parts
                for c in (seen + hidden if parts is None and self.modes["hidden"] else seen)]

    def side_lines(self, view: str) -> list:
        """Nét vẽ (chưa thành khối) của các hình khác nhìn từ hình này: chỉ là 1 vạch trên trục, hoặc soi gương nếu 2 hình
        đối diện nhau."""
        if view not in self._sides:
            out = []
            g = np.array(ds.frame(view))
            for e in self.design.ents:
                if e.view == view:
                    continue
                f = np.array(ds.frame(e.view))
                m = (g @ f.T)[:2, :2]
                if abs(abs(np.linalg.det(m)) - 1) < 1e-9:
                    out.append(sk.transform(e.cur, ((m[0, 0], m[0, 1]), (m[1, 0], m[1, 1]))))
                    continue
                p = sk.points(e.cur) @ m.T
                lo, hi = p.min(axis=0), p.max(axis=0)
                if np.abs(hi - lo).max() > 1e-9:
                    out.append(("L", tuple(map(float, lo)), tuple(map(float, hi))))
            self._sides[view] = out
        return self._sides[view]

    def design_changed(self):
        """Bản thiết kế vừa đổi (sau mỗi bước của lệnh)."""
        self._sides.clear()
        if self.design.parts is not self._parts:
            self._parts = self.design.parts
            self._stale = set(ds.PLANES)
            alive = {p.id for p in self._parts if p.visible}
            self._proj = {v: {i: c for i, c in g.items() if i in alive} for v, g in self._proj.items()}
            self._project(self.engine.view)
            self._timer.start()
        if self._want_fit:
            self._timer.start()
        for p in self.panes.values():
            p.canvas.forget()
        self._tree()
        self._title()
        self.refresh_prompt()

    def _project(self, view: str):
        QtWidgets.QApplication.setOverrideCursor(Q.WaitCursor)
        try:
            self._proj[view] = ds.project(self.design.parts, view)
        except Exception:
            LOG.exception("Không chiếu được hình %s", view)
            self._proj[view] = {}
            self.say(tr("Không chiếu được hình này, xem nhật ký để biết lý do."))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._stale.discard(view)
        self.panes[view].canvas.forget()

    def _work(self):
        """Mỗi vòng sự kiện tính 1 hình để giao diện không đứng lâu."""
        if not self._stale:
            self._timer.stop()
            if self._want_fit:
                self._want_fit = False
                self.fit_all()
            return
        self._project(next(v for v in ds.PLANES if v in self._stale))

    def settle(self):
        """Tính xong ngay mọi hình."""
        while self._stale:
            self._work()

    # ================================================================ lệnh
    def say(self, text: str):
        self.history.appendPlainText(text)

    def focus_command(self):
        self.activateWindow()
        self.line.setFocus()

    def typed(self) -> str:
        return self.line.text()

    def run(self, name: str):
        """Gọi lệnh từ nút hoặc bàn phím."""
        key = ALIASES.get(name.upper(), name.upper())
        if key == "PASTECLIP":
            self.paste()
            return
        if self.editing and key in SOLID:
            self.say(tr("Đang sửa biên dạng. Bấm \"Xong biên dạng\" trước."))
            return
        for p in self.panes.values():
            p.canvas.drop_box()
        self.canvas.flat()
        self.engine.run(name)
        if key == "COPYCLIP" and self.engine.clip:           # để lần dán sau biết đây là bản chép mới nhất
            data = QtCore.QMimeData()
            data.setData("application/x-jig3d", b"1")
            QtWidgets.QApplication.clipboard().setMimeData(data)
        self.focus_command()
        self.refresh_prompt()

    def typed_line(self, text: str):
        e = self.engine
        if e.ask is None and text.strip():
            self.run(text.strip())
            return
        if e.ask is None and e.last_command and not text.strip():
            self.run(e.last_command)
            return
        if text.strip():
            self.say(f"{tr(e.ask.text)} {text.strip()}")
        e.text(text)
        self.refresh_prompt()

    def escape(self):
        for p in self.panes.values():
            p.canvas.drop_box()
        self.engine.cancel()
        self.refresh_prompt()

    def select_all(self):
        self.engine.toggle(self.engine.all_ids(self.engine.ask), True)
        self.refresh_prompt()

    def drag_grip(self, i: int, k: int):
        self.engine.start("GRIP", drag_grip, i, k)

    def refresh_prompt(self):
        a = self.engine.ask
        if a is None:
            text = tr("Gõ lệnh:")
        else:
            keys = [k for k in a.keys if f"[{k}" not in a.text and f" {k} =" not in a.text]
            text = tr(a.text) + (f" [{'/'.join(keys)}]" if keys and not a.choices else "")
        self.lb_prompt.setText(text)
        self._show_choices(a.choices if a else ())
        self.redraw()

    def _show_choices(self, choices: tuple):
        if choices == self.choices:
            return
        self.choices = choices
        while self.choice_row.count():
            b = self.choice_row.takeAt(0).widget()
            b.hide()
            b.deleteLater()
        for key, text in choices:
            b = QtWidgets.QPushButton(tr(text), self.centralWidget())
            b.setFocusPolicy(Q.NoFocus)
            b.setToolTip(tr("Gõ {k}", k=key or "Enter"))
            b.clicked.connect(lambda _=False, k=key: self.typed_line(k))
            self.choice_row.addWidget(b)

    def _moved(self, view: str, u: float, v: float):
        p = ds.to_world(u, v, view)
        off = ds.axis_of(view)[0]
        self.lb_at.setText("   ".join(f"{n} {c + 0.0:.3f}" for n, c in zip("XYZ", p) if n != off))

    def set_mode(self, key: str, on: bool):
        self.modes[key] = on
        if key == "dyn":
            self.engine.relative = on
        if key in ("ortho", "polar") and on:                 # như AutoCAD: 2 chế độ loại trừ nhau
            self.mode_buttons["polar" if key == "ortho" else "ortho"].setChecked(False)
        self.settings.setValue("design_modes", ",".join(k for k, v in self.modes.items() if v))
        for p in self.panes.values():
            p.canvas.forget()

    def context_menu(self, canvas, at):
        m = QtWidgets.QMenu(self)
        if self.engine.last_command:
            m.addAction(tr("Nhắc lại {c}", c=self.engine.last_command), lambda: self.run(self.engine.last_command))
            m.addSeparator()
        if self.engine.selection:
            for name in ("ERASE", "MOVE", "COPY", "ROTATE", "MIRROR"):
                m.addAction(name, lambda n=name: self.run(n))
            m.addSeparator()
        m.addAction(tr("Dán từ AutoCAD"), self.paste)
        m.addAction(tr("Thu vừa"), self.fit_all)
        m.addAction(tr("Phóng to / thu về khung này (nhấp đúp vào tên hình)"), lambda: self.toggle_max(canvas.view))
        m.addAction(tr("Thu gọn / mở lại hình này"), lambda: self.toggle_small(canvas.view))
        m.addAction(tr("4 hình phụ về cỡ ban đầu"), self.default_sides)
        m.exec(at)
        m.deleteLater()

    # ================================================================ danh sách linh kiện
    def _tree(self):
        t = self.tree
        t.blockSignals(True)
        t.clear()
        active = self.design.active_part()
        for p in self.design.parts:
            it = QtWidgets.QTreeWidgetItem([p.name])
            it.setData(0, Q.UserRole, (p.id, None))
            it.setFlags(it.flags() | Q.ItemIsUserCheckable)
            it.setCheckState(0, Q.Checked if p.visible else Q.Unchecked)
            pm = QtGui.QPixmap(12, 12)
            pm.fill(QtGui.QColor(p.color))
            it.setIcon(0, QtGui.QIcon(pm))
            if active and p.id == active.id:
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
            if p.id in self.engine.selection:
                it.setBackground(0, QtGui.QColor(theme.ACCENT_SOFT))
            errors = ds.solid(p).errors
            for k, f in enumerate(p.features):
                kid = QtWidgets.QTreeWidgetItem([self._feature_text(f)])
                kid.setData(0, Q.UserRole, (p.id, k))
                if k in errors:
                    kid.setText(0, "⚠ " + kid.text(0))
                    kid.setForeground(0, QtGui.QColor(theme.ERROR))
                    kid.setToolTip(0, tr(errors[k]))
                it.addChild(kid)
            t.addTopLevelItem(it)
            it.setExpanded(True)
        t.blockSignals(False)

    def _feature_text(self, f: ds.Feature) -> str:
        name = tr("Đùn") if f.op == ds.ADD else tr("Cắt")
        if f.view is None:
            return f"{name}  {tr('(mặt nghiêng)')}  {f.hi - f.lo:g} mm"
        axis, s = ds.axis_of(f.view)
        lo, hi = (f.lo, f.hi) if s > 0 else (-f.hi, -f.lo)
        size = tr("xuyên suốt") if f.through else f"{lo + 0.0:g} → {hi + 0.0:g}"
        return f"{name}  {axis}: {size}"

    def _at(self, item):
        pid, k = item.data(0, Q.UserRole)
        return self.design.part(pid), k

    def _part_clicked(self, pid: str):
        self.design.active = pid
        self._tree()

    def _tree_clicked(self, item, _):
        p, _k = self._at(item)
        if p is None:
            return
        self.design.active = p.id
        if self.engine.ask is not None and self.engine.ask.kind == "select":
            self.engine.toggle([p.id], True)
        elif not self.engine.busy:
            self.engine.selection = {p.id}
        QtCore.QTimer.singleShot(0, self._tree)
        self.refresh_prompt()

    def _tree_checked(self, item, _):
        p, k = self._at(item)
        on = item.checkState(0) == Q.Checked
        if p is not None and k is None and p.visible != on:
            QtCore.QTimer.singleShot(0, lambda: self._edit(lambda: self.design.update_part(replace(p, visible=on))))

    def _tree_double(self, item, _):
        p, k = self._at(item)
        if p is not None:
            QtCore.QTimer.singleShot(0, lambda: self.rename_part(p) if k is None else self.edit_feature(p, k))

    def _tree_menu(self, pos):
        item = self.tree.itemAt(pos)
        m = QtWidgets.QMenu(self)
        if item is None:
            m.addAction(tr("Thêm linh kiện mới"), lambda: self.run("LKMOI"))
        else:
            p, k = self._at(item)
            if p is None:
                return
            if k is None:
                m.addAction(tr("Đổi tên"), lambda: self.rename_part(p))
                m.addAction(tr("Đổi màu"), lambda: self.recolor_part(p))
                m.addAction(tr("Bắt điểm gốc của linh kiện vào gốc toạ độ"), lambda: self._run_on(p, "GOC"))
                m.addAction(tr("Đổi hướng trục X / Y / Z và gốc toạ độ khi lỡ vẽ sai hệ trục"),
                            lambda: self._run_on(p, "HETRUC"))
                m.addAction(tr("Xoá linh kiện"), lambda: self._edit(lambda: self.design.remove([p.id])))
            else:
                m.addAction(tr("Sửa số"), lambda: self.edit_feature(p, k))
                a = m.addAction(tr("Sửa biên dạng"), lambda: self.edit_profile(p, k))
                a.setEnabled(p.features[k].view is not None)
                m.addAction(tr("Xoá bước này"), lambda: self._change(p, p.features[:k] + p.features[k + 1:]))
        m.exec(self.tree.viewport().mapToGlobal(pos))
        m.deleteLater()

    def _run_on(self, p, name):
        self.engine.cancel(quiet=True)
        self.engine.selection = {p.id}
        self.run(name)

    def _edit(self, fn):
        """1 thay đổi ngoài dòng lệnh, có quay lại được."""
        if self.editing:
            self.say(tr("Đang sửa biên dạng. Bấm \"Xong biên dạng\" trước."))
            self._tree()
            return
        self.engine.cancel(quiet=True)
        before = self.design.state
        fn()
        self.design.commit(before)
        self.engine.selection &= {p.id for p in self.design.parts} | {e.id for e in self.design.ents}
        self.design_changed()

    def _change(self, p, features):
        self._edit(lambda: self.design.update_part(replace(p, features=tuple(features))))

    def rename_part(self, p):
        name, ok = QtWidgets.QInputDialog.getText(self, tr("Đổi tên"), tr("Tên linh kiện:"), text=p.name)
        name = name.strip()
        if ok and name and name != p.name:
            if any(q.name == name for q in self.design.parts):
                QtWidgets.QMessageBox.warning(self, tr("Đổi tên"), tr("Đã có linh kiện tên này."))
                return
            self._edit(lambda: self.design.update_part(replace(p, name=name)))

    def recolor_part(self, p):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(p.color), self, tr("Đổi màu"))
        if c.isValid():
            self._edit(lambda: self.design.update_part(replace(p, color=c.name())))

    def edit_feature(self, p, k: int):
        dlg = FeatureDialog(self, p.features[k])
        ok = dlg.exec() == QtWidgets.QDialog.Accepted
        f = dlg.result_feature()
        dlg.deleteLater()
        if ok and f != p.features[k]:
            self._change(p, (*p.features[:k], f, *p.features[k + 1:]))

    # --- sửa biên dạng: đưa nét của bước đó ra hình chiếu, sửa bằng lệnh vẽ, xong thì trả lại
    def edit_profile(self, p, k: int):
        if self.editing:
            return
        self.engine.cancel(quiet=True)
        d, f = self.design, p.features[k]
        self.editing = (p.id, k, d.state, len(d._undo))
        d.set_ents(())
        d.add(f.view, *f.curves)
        self.engine.selection = set()
        self.lb_bar.setText(tr("Đang sửa biên dạng của {n}: {f}", n=p.name, f=self._feature_text(f)))
        self.bar.setVisible(True)
        self.activate(f.view)
        self.design_changed()

    def finish_profile(self) -> bool:
        if not self.editing:
            return True
        self.engine.cancel(quiet=True)
        pid, k, before, depth = self.editing
        d = self.design
        p = next(q for q in before.parts if q.id == pid)
        view = p.features[k].view
        curves = tuple(e.cur for e in d.ents if e.view == view)
        features = (*p.features[:k], replace(p.features[k], curves=curves), *p.features[k + 1:])
        err = ds._build(features[:k + 1]).errors.get(k)
        if err:
            self.say(tr("Lỗi: {e}", e=tr(err)))
            QtWidgets.QMessageBox.warning(self, tr("Sửa biên dạng"), tr(err))
            return False
        self._leave_profile(before, depth)
        now = d.state
        d.update_part(replace(p, features=features))
        d.commit(now)
        self.design_changed()
        return True

    def drop_profile(self):
        if self.editing:
            self.engine.cancel(quiet=True)
            self._leave_profile(*self.editing[2:])
            self.design_changed()

    def _leave_profile(self, before, depth: int):
        d = self.design
        d.state = before
        del d._undo[depth:]
        d._redo.clear()
        self.editing = None
        self.engine.selection = set()
        self.bar.setVisible(False)

    # ================================================================ AutoCAD
    def paste(self):
        """Ctrl+V: hình vừa chép trong AutoCAD, hoặc nét vừa Ctrl+C trong chính cửa sổ này."""
        from ..core import cad_import as ci
        mime = QtWidgets.QApplication.clipboard().mimeData()
        formats = {f: bytes(mime.data(f)) for f in (mime.formats() if mime else ()) if ci.CLIP_NAME.search(f)}
        try:
            got = busy.run(self, tr("Đang lấy hình từ AutoCAD..."), lambda: ci.read_clip(formats)) if formats else None
        except SketchError as e:
            QtWidgets.QMessageBox.warning(self, tr("Dán từ AutoCAD"), tr(str(e)))
            return
        except Exception as e:
            LOG.exception("Lỗi dán từ AutoCAD")
            QtWidgets.QMessageBox.warning(self, tr("Dán từ AutoCAD"), why(e))
            return
        if got is None:
            if self.engine.clip is None:
                self.say(tr("Chưa có gì để dán. Chọn hình trong AutoCAD, bấm Ctrl+C rồi quay lại đây bấm Ctrl+V."))
                return
        elif not self._take(got):
            return
        self.canvas.flat()
        self.engine.start("PASTECLIP", paste, *self.engine.clip)
        self.focus_command()
        self.refresh_prompt()

    def _take(self, got) -> bool:
        """Nét vừa đọc từ AutoCAD: báo những thứ không lấy được, để sẵn cho lệnh dán."""
        if got.skipped:
            self.say(tr("Không lấy được: {list}.", list=", ".join(f"{n} {k}" for k, n in sorted(got.skipped.items()))))
        if not got.curves:
            QtWidgets.QMessageBox.information(self, tr("Thiết kế 3D"), tr("Không có nét vẽ nào để đưa vào."))
            return False
        self.say(tr("Lấy được {n} nét.", n=len(got.curves)))
        self.engine.clip = (got.curves, got.base)
        return True

    def import_cad(self, path: str = ""):
        from ..core import cad_import as ci
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Nhập DXF / DWG"),
                                                            str(self.settings.value("last_dir", "")), "CAD (*.dxf *.dwg)")
        if not path:
            return
        self.settings.setValue("last_dir", os.path.dirname(path))
        try:
            got = busy.run(self, tr("Đang đọc bản vẽ..."), lambda: ci.read_file(path))
        except SketchError as e:
            QtWidgets.QMessageBox.warning(self, tr("Nhập DXF / DWG"), tr(str(e)))
            return
        except Exception as e:
            LOG.exception("Lỗi nhập bản vẽ %s", path)
            QtWidgets.QMessageBox.warning(self, tr("Nhập DXF / DWG"), why(e))
            return
        if self._take(got):
            self.canvas.flat()
            self.engine.start("PASTECLIP", paste, *self.engine.clip)
            self.focus_command()
            self.refresh_prompt()

    def dragEnterEvent(self, ev):
        if any(u.toLocalFile().lower().endswith((".dxf", ".dwg", ds.SUFFIX)) for u in ev.mimeData().urls()):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for u in ev.mimeData().urls():
            fn = u.toLocalFile()
            if fn.lower().endswith(ds.SUFFIX):
                QtCore.QTimer.singleShot(0, lambda: self.keep_changes() and self.open_file(fn))
                return
            if fn.lower().endswith((".dxf", ".dwg")):
                QtCore.QTimer.singleShot(0, lambda: self.import_cad(fn))
                return

    # ================================================================ file
    def _reset(self, d: ds.Design):
        self.engine.cancel(quiet=True)
        self.engine.design = d
        self.engine.selection = set()
        self.editing = None
        self.bar.setVisible(False)
        self._parts = None
        self._proj = {}
        self.panes[mv.TOP].canvas.flat()
        self.design_changed()
        self.settle()
        self.fit_all()

    def keep_changes(self) -> bool:
        """Hỏi lưu trước khi bỏ bản đang mở. False = người dùng bấm Huỷ."""
        if self.editing and not self.finish_profile():
            return False
        if not self.design.dirty:
            return True
        B = QtWidgets.QMessageBox
        box = B(B.Question, tr("Thiết kế 3D"), tr("Bản thiết kế chưa lưu. Lưu lại không?"), parent=self)
        yes = box.addButton(tr("Lưu"), B.AcceptRole)
        no = box.addButton(tr("Không lưu"), B.DestructiveRole)
        box.addButton(tr("Huỷ"), B.RejectRole)
        box.exec()
        got = box.clickedButton()
        box.deleteLater()
        return self.save() if got is yes else got is no

    def new_file(self):
        if self.keep_changes():
            self._reset(ds.Design())

    def open_dialog(self):
        if not self.keep_changes():
            return
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Mở bản thiết kế"), str(self.settings.value("last_dir", "")),
                                                      f"Jig 3D (*{ds.SUFFIX})")
        if fn:
            self.open_file(fn)

    def open_file(self, fn: str):
        try:
            d = ds.Design.load(fn)
        except (SketchError, OSError) as e:
            QtWidgets.QMessageBox.warning(self, tr("Mở bản thiết kế"), tr(str(e)) if isinstance(e, SketchError) else why(e))
            return
        self.settings.setValue("last_dir", os.path.dirname(fn))
        self._reset(d)

    def save(self) -> bool:
        return self._save(self.design.path) if self.design.path else self.save_as()

    def save_as(self) -> bool:
        fn = self._ask_path(tr("Lưu bản thiết kế"), ds.SUFFIX, "Jig 3D")
        return bool(fn) and self._save(fn)

    def _save(self, fn: str) -> bool:
        if not self.finish_profile():
            return False
        try:
            self.design.save(fn)
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, tr("Lưu bản thiết kế"), why(e))
            return False
        self._title()
        self.say(tr("Đã lưu {fn}", fn=fn))
        return True

    def _ask_path(self, title: str, suffix: str, kind: str) -> str:
        stem = os.path.splitext(self.design.path)[0] if self.design.path else os.path.join(
            str(self.settings.value("last_dir", "")), "thietke")
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, title, stem + suffix, f"{kind} (*{suffix})")
        if fn and not fn.lower().endswith(suffix):
            fn += suffix
        if fn:
            self.settings.setValue("last_dir", os.path.dirname(fn))
        return fn

    def _export(self, title: str, suffix: str, kind: str, write):
        """Phần chung của 2 nút xuất: kiểm khối, hỏi chỗ lưu, ghi, báo kết quả."""
        if not self.finish_profile():
            return
        try:
            self.design.live()
        except SketchError as e:
            QtWidgets.QMessageBox.information(self, title, tr(str(e)))
            return
        bad = self.design.broken()
        if bad:
            text = "\n".join(f"{p.name}: {self._feature_text(p.features[k])} – {tr(e)}" for p, k, e in bad)
            if QtWidgets.QMessageBox.question(self, title, tr("Có bước chưa dựng được, khối xuất ra sẽ thiếu:\n{list}\n\nVẫn xuất?",
                                                              list=text)) != QtWidgets.QMessageBox.Yes:
                return
        fn = self._ask_path(title, suffix, kind)
        if not fn:
            return
        try:
            check_writable(fn)
            name = os.path.splitext(os.path.basename(fn))[0]
            with busy.notice(self, tr("Đang ghi file...")):
                write(fn, name)
        except Exception as e:
            LOG.exception("Lỗi xuất %s", fn)
            QtWidgets.QMessageBox.warning(self, title, tr(str(e)) if isinstance(e, SketchError) else why(e))
            return
        self.say(tr("Đã lưu {fn}", fn=fn))
        QtWidgets.QMessageBox.information(self, title, tr("Đã lưu {fn}", fn=fn))

    def export_step(self):
        self._export(tr("Xuất STEP"), ".step", "STEP", self.design.export_step)

    def export_dxf(self):
        self._export(tr("Xuất DXF hình chiếu"), ".dxf", "DXF",
                     lambda fn, name: self.design.export_dxf(fn, name, self.modes["hidden"]))

    def closeEvent(self, ev):
        if not self.keep_changes():
            ev.ignore()
            return
        self._timer.stop()
        self.shade.close()
        super().closeEvent(ev)
        self.closed.emit()
