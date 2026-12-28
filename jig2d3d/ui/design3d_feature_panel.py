"""Bảng thông số từng bước dựng khối của cửa sổ Thiết kế 3D. `make_panel(f, name_of)` chọn đúng bảng; `value()` trả về bước với số đang
nhập. Thứ chọn trên hình đi vào qua `put(tên hộp, giá trị)`; `active` là hộp đang nhận cú bấm (xem `design3d_pick.py`)."""
from __future__ import annotations

import math
from dataclasses import replace

from PySide6 import QtCore, QtWidgets

from ..core import part3d as p3
from ..core import part3d_hole as ph
from ..i18n import tr
from . import theme
from .design3d_panels import CountBox, NumberBox, Panel, PickBox, fmt, number
from .icons import load_icon

TITLES = {(p3.EXTRUDE, False): "Extrude – đùn khối", (p3.EXTRUDE, True): "Extrude Cut – đùn cắt",
          (p3.REVOLVE, False): "Revolve – xoay tạo khối", (p3.REVOLVE, True): "Revolve Cut – xoay cắt",
          (p3.FILLET, False): "Fillet – bo góc", (p3.CHAMFER, False): "Chamfer – vát mép", (p3.HOLE, False): "Hole Wizard – khoan lỗ",
          (p3.LINEAR, False): "Linear Pattern – lặp theo hàng", (p3.CIRCULAR, False): "Circular Pattern – lặp quanh trục",
          (p3.MIRROR, False): "Mirror – đối xứng", (p3.SHELL, False): "Shell – vỏ mỏng", (p3.DRAFT, False): "Draft – vát nghiêng mặt"}
PLANE_NAMES = {(0.0, 0.0, 1.0): "Mặt bằng (Top – XY)", (0.0, -1.0, 0.0): "Mặt trước (Front – XZ)", (1.0, 0.0, 0.0): "Mặt phải (Right – YZ)"}
MANY = {"edges", "faces", "seeds"}                          # hộp chọn được nhiều thứ
HOLES = ((ph.SIMPLE, "d3_hole_simple", "Lỗ thẳng"), (ph.CLEAR, "d3_hole_clear", "Lỗ xỏ vít (Clearance)"), (ph.TAP, "d3_hole_tap", "Lỗ ren (Tapped, Ø khoan mồi)"),
         (ph.CBORE, "d3_hole_cbore", "Counterbore – hốc đầu lục giác chìm"), (ph.CSINK, "d3_hole_csink", "Countersink – vát đầu chìm"))
FIT_NAMES = {"fine": "Khít", "medium": "Vừa", "coarse": "Rộng"}


class FeaturePanel(Panel):
    changed = QtCore.Signal()

    def __init__(self, f, name_of=str, fresh: bool = False):
        plane = isinstance(f, p3.RefPlane)
        super().__init__(tr("Mặt tham chiếu (Reference Plane)") if plane else tr(TITLES[f.kind, f.cut]), f.icon)
        self.f, self.name_of, self.fresh = f, name_of, fresh
        self.end = self.axis = self.angle = self.flip = self.depth = self.size = None
        self.boxes: dict[str, PickBox] = {}
        self.active = ""
        self.make(f)
        self.finish()
        self._sync()
        self._next_box()

    def make(self, f):
        """Tạo các ô (lớp con)."""

    def read(self) -> dict:
        """Số trong các ô (lớp con)."""
        return {}

    def refresh(self):
        """Ẩn / hiện ô và ghi lại danh sách chọn theo thông số hiện tại (lớp con)."""

    def value(self):
        return replace(self.f, **self.read())

    def main_field(self):
        """Ô số chính: con trỏ đứng sẵn ở đây để gõ ngay."""
        return self.depth or self.size or self.angle

    def put(self, name: str, value):
        """Thứ vừa chọn trên hình vào hộp `name`."""
        self.f = replace(self.value(), **{name: value})
        self._emit()

    def flow(self) -> tuple:
        """Các hộp cần chọn, theo thứ tự nên bấm (lớp con)."""
        return tuple(self.boxes)

    def _next_box(self):
        """Hộp chỉ nhận 1 thứ mà đã có rồi thì chuyển sang hộp còn trống tiếp theo."""
        flow = self.flow()
        if not flow:
            self.set_active("")
        elif self.active not in flow or (self.active not in MANY and self.boxes[self.active].texts):
            left = [k for k in flow if not self.boxes[k].texts]
            self.set_active(left[0] if left else self.active if self.active in flow else flow[0])

    def problem(self) -> str:
        """Còn thiếu gì trước khi dựng được (lớp con)."""
        return ""

    def set_active(self, name: str):
        self.active = name
        for k, b in self.boxes.items():
            b.set_active(k == name)

    def _emit(self, *_):
        self._sync()
        self._next_box()
        self.changed.emit()

    def _sync(self):
        self.f = self.value()
        self.refresh()

    # --- các ô dùng chung
    def _spin(self, v, unit=" mm", most=100000.0, least=0.0) -> NumberBox:
        s = NumberBox(v, unit, most, least)
        s.valueChanged.connect(self._emit)
        return s

    def _count(self, v, least=1) -> CountBox:
        s = CountBox(v, least)
        s.valueChanged.connect(self._emit)
        return s

    def _combo(self, items, now) -> QtWidgets.QComboBox:
        c = QtWidgets.QComboBox()
        for key, text in items:
            c.addItem(tr(text), key)
        c.setCurrentIndex(max(0, c.findData(now)))
        c.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        c.setMinimumHeight(30)
        c.setMinimumWidth(60)
        c.currentIndexChanged.connect(self._emit)
        return c

    def _flip(self, on: bool) -> QtWidgets.QToolButton:
        """Nút đảo chiều đặt cạnh ô chọn."""
        b = QtWidgets.QToolButton()
        b.setIcon(load_icon("d3_flip", size=20))
        b.setIconSize(QtCore.QSize(20, 20))
        b.setCheckable(True)
        b.setChecked(on)
        b.setFocusPolicy(QtCore.Qt.NoFocus)
        b.setToolTip(tr("Đảo chiều"))
        b.toggled.connect(self._emit)
        return b

    def _check(self, text: str, on: bool) -> QtWidgets.QCheckBox:
        c = QtWidgets.QCheckBox(tr(text))
        c.setChecked(on)
        c.toggled.connect(self._emit)
        return c

    def _pick(self, form, name: str, takes, empty: str, icon: str, label: str = "") -> PickBox:
        b = PickBox(name, takes, tr(empty), icon)
        b.activated.connect(self.set_active)
        b.removed.connect(lambda k: self._drop(name, k))
        self.boxes[name] = b
        if label:
            form.addRow(QtWidgets.QLabel(tr(label)))
        form.addRow(b)
        return b

    def _drop(self, name: str, k: int):
        """Bấm ✕ ở dòng k của hộp."""
        old = getattr(self.f, name)
        self.put(name, tuple(x for i, x in enumerate(old) if i != k) if isinstance(old, tuple) else None)

    def _way(self, form, name: str, k: int, now) -> PickBox:
        """Hộp chọn hướng / trục (phần tử k của `ways`, hoặc `edge` của mặt tham chiếu) kèm 3 nút X Y Z."""
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(3)
        b = PickBox(name, {"edge", "round"}, tr("Bấm cạnh thẳng hoặc cạnh tròn"), "d3_pick_axis")
        b.activated.connect(self.set_active)
        b.removed.connect(lambda _: self.put_way(name, None))
        self.boxes[name] = b
        row.addWidget(b, 1)
        for a in "XYZ":
            x = QtWidgets.QToolButton()
            x.setText(a)
            x.setToolTip(tr("Trục {a} của linh kiện", a=a))
            x.setFocusPolicy(QtCore.Qt.NoFocus)
            x.clicked.connect(lambda *_, a=a: self.put_way(name, a))
            row.addWidget(x)
        form.addRow(row)
        return b

    def put_way(self, name: str, way):
        ways = list(self.f.ways)
        ways[int(name[-1])] = way
        self.put("ways", tuple(ways))

    # --- tên của thứ đã chọn
    def plane_text(self, p: p3.Plane) -> str:
        if p.link:
            return self.name_of(p.link[0]) if p.link[1] == "plane" else tr("Mặt của {name}", name=self.name_of(p.link[0]))
        return tr(PLANE_NAMES.get(tuple(v + 0.0 for v in p.n), "Mặt phẳng")) if not p.d else tr("Mặt phẳng")

    def way_text(self, way) -> str:
        if isinstance(way, str):
            return tr("Trục {a}", a=way)
        return edge_text(way)

    def _seed_rows(self) -> list:
        return [self.name_of(i) for i in self.f.seeds]


def edge_text(e: p3.EdgeRef) -> str:
    a, m, b = e.pts
    if math.dist(a, b) < 1e-6:
        return tr("Cạnh tròn Ø{d}", d=fmt(round(math.dist(a, m), 3)))
    bent = math.dist(a, m) + math.dist(m, b) - math.dist(a, b) > 1e-6
    return tr("Cung tròn") if bent else tr("Cạnh dài {n} mm", n=fmt(round(math.dist(a, b), 3)))


class ExtrudePanel(FeaturePanel):
    def make(self, f):
        s = self.section(tr("Hướng 1"))
        ends = [(p3.BLIND, "Blind – theo chiều sâu"), (p3.MID, "Mid Plane – đều 2 phía"), (p3.UPTO, "Up To Surface – tới mặt / điểm")]
        if f.cut:
            ends[1:1] = [(p3.THROUGH, "Through All – xuyên hết"), (p3.BOTH, "Through All – Both – xuyên cả 2 phía")]
        self.end = self._combo(ends, f.end)
        self.flip = self._flip(f.flip)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.flip)
        row.addWidget(self.end, 1)
        s.form.addRow(row)
        self.depth = self._spin(f.depth)
        s.form.addRow(tr("Chiều sâu"), self.depth)
        self.target = self._pick(s.form, "upto", {"flat", "plane", "point"}, "Bấm mặt phẳng hoặc đỉnh cần đùn tới", "d3_pick_face")
        self.first = s.form
        self.side = self.section(tr("Hướng 2"), True, bool(f.end2))
        self.side.toggled.connect(self._emit)
        self.end2 = self._combo([(p3.BLIND, "Blind – theo chiều sâu")] + ([(p3.THROUGH, "Through All – xuyên hết")] if f.cut else []), f.end2)
        self.depth2 = self._spin(f.depth2)
        self.side.form.addRow(self.end2)
        self.side.form.addRow(tr("Chiều sâu"), self.depth2)
        g = self.section(tr("Vùng kín cần làm")).form
        self.zones = QtWidgets.QLabel()
        self.zones.setWordWrap(True)
        self.auto = QtWidgets.QPushButton(tr("Chọn lại tự động"))
        self.auto.clicked.connect(lambda: self.put("picks", ()))
        g.addRow(self.zones)
        g.addRow(self.auto)
        self.hint.setText(tr("Kéo mũi tên trên hình để đổi chiều sâu, bấm vào mũi tên để gõ số. Bấm vào vùng kín để chọn / bỏ vùng."))

    def read(self):
        return dict(end=self.end.currentData(), depth=self.depth.value(), flip=self.flip.isChecked(),
                    end2=self.end2.currentData() if self.side.isChecked() else "", depth2=self.depth2.value())

    def refresh(self):
        f = self.f
        self.first.setRowVisible(self.depth, f.end in (p3.BLIND, p3.MID))
        self.first.setRowVisible(self.target, f.end == p3.UPTO)
        self.flip.setEnabled(f.end not in (p3.UPTO, p3.BOTH, p3.MID))
        self.side.setVisible(f.end not in (p3.MID, p3.BOTH))
        self.side.form.setRowVisible(self.depth2, f.end2 != p3.THROUGH)
        self.target.show_items([] if f.upto is None else [self.plane_text(f.upto) if isinstance(f.upto, p3.Plane) else tr("Điểm {p}", p=point_text(f.upto.p))])
        self.zones.setText(tr("Tự động: vòng ngoài là khối, vòng trong là lỗ.") if not f.picks else tr("{n} vùng đã chọn", n=len(f.picks)))
        self.auto.setVisible(bool(f.picks))

    def value(self):
        f = super().value()
        return replace(f, end2="") if f.end in (p3.MID, p3.BOTH) else f

    def flow(self):
        return ("upto",) if self.end.currentData() == p3.UPTO else ()


def point_text(p) -> str:
    return "(" + ", ".join(fmt(round(v, 3)) for v in p) + ")"


class RevolvePanel(FeaturePanel):
    def make(self, f):
        g = self.group(tr("Trục xoay"))
        self.axis = QtWidgets.QComboBox()
        self.axis.setMinimumHeight(30)
        self.axis.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        g.addRow(self.axis)
        self.set_axis(f.axis)
        self.axis.currentIndexChanged.connect(self._emit)
        g = self.group(tr("Hướng 1"))
        self.flip = self._flip(f.flip)
        self.angle = self._spin(f.angle, "°", 360)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.flip)
        row.addWidget(self.angle, 1)
        g.addRow(tr("Góc xoay"), row)
        self.hint.setText(tr("Bấm vào 1 đường thẳng của sketch để làm trục; bấm vào vùng kín để chọn / bỏ vùng."))

    def set_axis(self, axis):
        self.axis.blockSignals(True)
        self.axis.clear()
        self.axis.addItem(tr("Đường tâm của sketch"), None)
        self.axis.addItem(tr("Trục ngang qua gốc"), ("U",))
        self.axis.addItem(tr("Trục dọc qua gốc"), ("V",))
        if axis and axis not in (("U",), ("V",)):
            self.axis.addItem(tr("Đường vừa bấm"), axis)
        self.axis.setCurrentIndex({None: 0, ("U",): 1, ("V",): 2}.get(axis, self.axis.count() - 1))
        self.axis.blockSignals(False)
        self.f = replace(self.f, axis=axis)

    def read(self):
        a = self.axis.currentData()
        return dict(axis=p3._tuple(a) if a else None, angle=self.angle.value(), flip=self.flip.isChecked())


class DressPanel(FeaturePanel):
    """Fillet / Chamfer."""

    def make(self, f):
        s = self.section(tr("Cạnh đã chọn"))
        self._pick(s.form, "edges", {"edge", "flat", "round"}, "Bấm vào cạnh, hoặc bấm mặt để lấy mọi cạnh của mặt", "d3_pick_edge")
        self.clear = QtWidgets.QPushButton(tr("Bỏ chọn hết"))
        self.clear.clicked.connect(lambda: self.put("edges", ()))
        s.form.addRow(self.clear)
        g = self.sizes = self.group(tr("Kích thước"))
        self.mode = None
        if f.kind == p3.CHAMFER:
            self.mode = self._combo([(False, "Góc – khoảng cách"), (True, "2 khoảng cách")], f.two)
            self.flip = self._flip(f.flip)
            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.flip)
            row.addWidget(self.mode, 1)
            g.addRow(row)
        self.size = self._spin(f.size)
        g.addRow(tr("Bán kính") if f.kind == p3.FILLET else tr("Khoảng cách"), self.size)
        if self.mode is not None:
            self.size2 = self._spin(f.size2)
            g.addRow(tr("Khoảng cách 2"), self.size2)
            self.angle = self._spin(f.slope, "°", 89)
            g.addRow(tr("Góc vát"), self.angle)
        self.hint.setText(tr("Cạnh nối tiếp tuyến với cạnh vừa bấm được lấy luôn cả chuỗi."))

    def read(self):
        k = dict(size=self.size.value())
        if self.mode is not None:
            k.update(two=self.mode.currentData(), size2=self.size2.value(), slope=self.angle.value(), flip=self.flip.isChecked())
        return k

    def refresh(self):
        f = self.f
        self.boxes["edges"].show_items([edge_text(e) for e in f.edges])
        self.clear.setVisible(len(f.edges) > 1)
        if self.mode is not None:
            self.sizes.setRowVisible(self.size2, f.two)
            self.sizes.setRowVisible(self.angle, not f.two)
            self.flip.setEnabled(f.size != f.size2 if f.two else abs(f.slope - 45) > 1e-9)


class HolePanel(FeaturePanel):
    def make(self, f):
        h = f.hole
        g = self.group(tr("Kiểu lỗ"))
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(3)
        self.kinds = QtWidgets.QButtonGroup(self)
        for k, (kind, icon, text) in enumerate(HOLES):
            b = QtWidgets.QToolButton()
            b.setIcon(load_icon(icon, size=26))
            b.setIconSize(QtCore.QSize(26, 26))
            b.setToolTip(tr(text))
            b.setCheckable(True)
            b.setChecked(kind == h.kind)
            b.setFocusPolicy(QtCore.Qt.NoFocus)
            self.kinds.addButton(b, k)
            row.addWidget(b)
        row.addStretch(1)
        self.kinds.idClicked.connect(self._standard)
        g.addRow(row)
        self.kind_name = QtWidgets.QLabel()
        self.kind_name.setWordWrap(True)
        g.addRow(self.kind_name)
        g = self.nums = self.group(tr("Cỡ lỗ"))
        self.size_box = QtWidgets.QComboBox()
        self.size_box.addItems(list(ph.SIZES))
        self.size_box.setCurrentText(h.size)
        self.fit = QtWidgets.QComboBox()
        for k in ph.FITS:
            self.fit.addItem(tr(FIT_NAMES[k]), k)
        self.fit.setCurrentIndex(ph.FITS.index(h.fit))
        for b in (self.size_box, self.fit):
            b.setMinimumHeight(30)
            b.setMinimumWidth(40)
            b.currentIndexChanged.connect(self._standard)
        self.dia, self.head_dia, self.head_depth = (self._spin(v) for v in (h.dia, h.head_dia, h.head_depth))
        self.sink = self._spin(h.angle, "°", 179)
        self.standard = QtWidgets.QWidget()                 # cỡ vít + độ khít trên 1 dòng
        row = QtWidgets.QHBoxLayout(self.standard)
        row.setContentsMargins(0, 0, 0, 0)
        self.size_box.setToolTip(tr("Cỡ vít"))
        self.fit.setToolTip(tr("Độ khít"))
        row.addWidget(self.size_box, 1)
        row.addWidget(self.fit, 1)
        for text, w in (("Cỡ vít", self.standard), ("Đường kính lỗ", self.dia), ("Đường kính miệng", self.head_dia),
                        ("Sâu hốc", self.head_depth), ("Góc vát", self.sink)):
            g.addRow(tr(text), w)
        g = self.deep = self.group(tr("Chiều sâu"))
        self.end = self._combo([(p3.THROUGH, "Through All – xuyên hết"), (p3.BLIND, "Blind – theo chiều sâu")], f.end)
        self.flip = self._flip(f.flip)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.flip)
        row.addWidget(self.end, 1)
        g.addRow(row)
        self.depth = self._spin(f.depth)
        self.tip = self._check("Đáy côn mũi khoan 118°", h.tip)
        g.addRow(tr("Chiều sâu"), self.depth)
        g.addRow(self.tip)
        g = self.places = self.group(tr("Vị trí"))
        self.source = QtWidgets.QComboBox()
        self.source.setMinimumHeight(30)
        self.source.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.source.currentIndexChanged.connect(self._emit)
        g.addRow(self.source)
        self._pick(g, "plane", {"hole"}, "Bấm lên mặt phẳng để đặt lỗ", "d3_pick_face")
        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
        self.table.setHorizontalHeaderLabels(["X", "Y", ""])
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.Fixed)
        self.table.setColumnWidth(2, 30)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.verticalHeader().setMinimumWidth(24)
        self.table.cellChanged.connect(self._typed)
        g.addRow(self.table)
        self.found = QtWidgets.QLabel()
        g.addRow(self.found)
        self.hint.setText(tr("Bấm lên mặt để đặt lỗ, bấm tiếp để thêm lỗ. Kéo chấm để dời, sửa số X / Y trong bảng (tính từ gốc toạ độ)."))
        self._full: list = []

    def main_field(self):
        return self.dia

    def flow(self):
        return () if self.f.sketch else ("plane",)

    def set_sketches(self, sketches):
        """[(mã, tên)] các sketch có đường tròn."""
        self.source.blockSignals(True)
        self.source.clear()
        self.source.addItem(tr("Bấm trên mặt"), "")
        for i, name in sketches:
            self.source.addItem(tr("Tâm đường tròn của {name}", name=name), i)
        self.source.setCurrentIndex(max(0, self.source.findData(self.f.sketch)))
        self.source.blockSignals(False)
        self._sync()

    def set_sketch(self, i: str) -> bool:
        k = self.source.findData(i)
        if k > 0:
            self.source.setCurrentIndex(k)
        return k > 0

    def _standard(self, *_):
        """Đổi kiểu / cỡ vít / độ khít: lấy lại số theo tiêu chuẩn."""
        h = ph.standard(HOLES[self.kinds.checkedId()][0], self.size_box.currentText(), self.fit.currentData(), self.f.hole)
        for w, v in ((self.dia, h.dia), (self.head_dia, h.head_dia), (self.head_depth, h.head_depth), (self.sink, h.angle)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        self._emit()

    def read(self):
        h = ph.Hole(HOLES[self.kinds.checkedId()][0], self.size_box.currentText(), self.fit.currentData(), self.dia.value(),
                    self.head_dia.value(), self.head_depth.value(), self.sink.value(), self.tip.isChecked())
        return dict(hole=h, end=self.end.currentData(), depth=self.depth.value(), flip=self.flip.isChecked(),
                    sketch=self.source.currentData() if self.source.count() else self.f.sketch)

    def refresh(self):
        f, k = self.f, self.f.hole.kind
        self.kind_name.setText(tr(HOLES[self.kinds.checkedId()][2]))
        for w, on in ((self.standard, k != ph.SIMPLE), (self.head_dia, k in (ph.CBORE, ph.CSINK)),
                      (self.head_depth, k == ph.CBORE), (self.sink, k == ph.CSINK)):
            self.nums.setRowVisible(w, on)
        self.fit.setVisible(k != ph.TAP)
        blind = f.end != p3.THROUGH
        self.deep.setRowVisible(self.depth, blind)
        self.deep.setRowVisible(self.tip, blind)
        self.places.setRowVisible(self.boxes["plane"], not f.sketch)
        self.places.setRowVisible(self.table, not f.sketch and bool(f.spots))
        self.places.setRowVisible(self.found, bool(f.sketch))
        self.boxes["plane"].show_items([] if f.plane is None else [self.plane_text(f.plane)])
        if self._full != list(f.spots):
            self._fill()

    def _fill(self):
        self._full = list(self.f.spots)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._full))
        for i, p in enumerate(self._full):
            for j in (0, 1):
                self.table.setItem(i, j, QtWidgets.QTableWidgetItem(fmt(p[j])))
            x = QtWidgets.QToolButton()
            x.setIcon(load_icon("d3_cancel", theme.TEXT_MUTED, 14))
            x.setStyleSheet("border: none; min-height: 20px; min-width: 20px; padding: 0;")
            x.setToolTip(tr("Bỏ lỗ này"))
            x.clicked.connect(lambda *_, i=i: QtCore.QTimer.singleShot(0, self, lambda: self._drop("spots", i)))
            self.table.setCellWidget(i, 2, x)
        self.table.blockSignals(False)
        self.table.setFixedHeight(min(len(self._full), 7) * 28 + 32)

    def _typed(self, i: int, j: int):
        v = number(self.table.item(i, j).text())
        spots = [list(p) for p in self.f.spots]
        if v is not None:
            spots[i][j] = v
        self._full = []                                     # ghi lại bảng (cả khi gõ sai: trả về số cũ)
        self.put("spots", tuple(map(tuple, spots)))

    def _drop(self, name: str, k: int):
        if name == "plane":                                 # bỏ mặt thì các tâm lỗ trên mặt đó cũng bỏ
            self.f = replace(self.f, spots=())
            self.put("plane", None)
        else:
            super()._drop(name, k)


class PatternPanel(FeaturePanel):
    """Phần chung của Linear / Circular Pattern và Mirror: các bước cần lặp."""

    def seeds(self, f):
        s = self.section(tr("Bước cần lặp lại"))
        self._pick(s.form, "seeds", {"step"}, "Bấm vào mặt của bước, hoặc bấm bước trên cây lệnh", "d3_pick_step")
        self.whole = QtWidgets.QCheckBox(tr("Cả khối"))
        self.whole.setChecked(not f.seeds and not self.fresh)
        self.whole.toggled.connect(self._all)
        s.form.addRow(self.whole)

    def _all(self, on: bool):
        if on:
            self.f = replace(self.f, seeds=())
        self._emit()

    def _seed_sync(self):
        """Có bước được chọn thì bỏ dấu Cả khối."""
        self.boxes["seeds"].show_items(self._seed_rows())
        if self.f.seeds:
            self.whole.blockSignals(True)
            self.whole.setChecked(False)
            self.whole.blockSignals(False)

    def problem(self) -> str:
        return "" if self.f.seeds or self.whole.isChecked() else "Chọn bước cần lặp lại, hoặc đánh dấu Cả khối."

    def skips(self, f):
        s = self.section(tr("Bản sao bỏ qua"), on=bool(f.skip))
        self.skipped = QtWidgets.QLabel()
        self.skipped.setWordWrap(True)
        self.unskip = QtWidgets.QPushButton(tr("Lấy lại tất cả"))
        self.unskip.clicked.connect(lambda: self.put("skip", ()))
        s.form.addRow(self.skipped)
        s.form.addRow(self.unskip)

    def _skip_sync(self):
        n = len(self.f.skip)
        self.skipped.setText(tr("Đang bỏ {n} bản sao.", n=n) if n else tr("Bấm vào chấm tròn trên hình để bỏ / lấy lại 1 bản sao."))
        self.unskip.setVisible(bool(n))


class LinearPanel(PatternPanel):
    def make(self, f):
        self.rows = []
        for k in (0, 1):
            s = self.section(tr("Hướng 1") if not k else tr("Hướng 2"), bool(k), not k or f.ways[1] is not None)
            self._way(s.form, f"way{k}", k, f.ways[k])
            back = self._flip(f.backs[k])
            step, count = self._spin(f.steps[k]), self._count(f.counts[k])
            row = QtWidgets.QHBoxLayout()
            row.addWidget(back)
            row.addWidget(step, 1)
            s.form.addRow(tr("Khoảng cách"), row)
            s.form.addRow(tr("Số lượng"), count)
            self.rows.append((back, step, count))
        self.side = s
        self.side.toggled.connect(self._second)
        self.size, self.flip = self.rows[0][1], self.rows[0][0]
        self.seeds(f)
        self.skips(f)
        self.hint.setText(tr("Chọn hướng (cạnh thẳng hoặc trục X / Y / Z) và bước cần lặp. Số lượng tính cả bản gốc."))

    def flow(self):
        return ("way0", "way1", "seeds") if self.side.isChecked() else ("way0", "seeds")

    def _second(self, on: bool):
        if on and self.f.ways[1] is None:
            self.put_way("way1", "Y" if self.f.ways[0] == "X" else "X")
            self.set_active("way1")
        else:
            self._emit()

    def read(self):
        a, b = self.rows
        return dict(steps=(a[1].value(), b[1].value()), counts=(a[2].value(), b[2].value()), backs=(a[0].isChecked(), b[0].isChecked()),
                    ways=self.f.ways if self.side.isChecked() else (self.f.ways[0], None))

    def refresh(self):
        for k in (0, 1):
            w = self.f.ways[k]
            self.boxes[f"way{k}"].show_items([] if w is None else [self.way_text(w)])
        self._seed_sync()
        self._skip_sync()


class CircularPanel(PatternPanel):
    def make(self, f):
        s = self.section(tr("Trục"))
        self._way(s.form, "way0", 0, f.ways[0])
        self.flip = self._flip(f.flip)
        self.angle, self.count = self._spin(f.angle, "°", 360), self._count(f.counts[0])
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.flip)
        row.addWidget(self.angle, 1)
        s.form.addRow(tr("Góc"), row)
        s.form.addRow(tr("Số lượng"), self.count)
        self.even = self._check("Chia đều trong góc này", f.even)
        s.form.addRow(self.even)
        self.seeds(f)
        self.skips(f)
        self.hint.setText(tr("Trục: bấm cạnh tròn, mặt trụ, cạnh thẳng hoặc chọn X / Y / Z qua gốc. Số lượng tính cả bản gốc."))

    def main_field(self):
        return self.count

    def read(self):
        return dict(angle=self.angle.value(), counts=(self.count.value(), self.f.counts[1]), even=self.even.isChecked(), flip=self.flip.isChecked())

    def refresh(self):
        w = self.f.ways[0]
        self.boxes["way0"].show_items([] if w is None else [self.way_text(w)])
        self._seed_sync()
        self._skip_sync()


class MirrorPanel(PatternPanel):
    def make(self, f):
        s = self.section(tr("Mặt đối xứng"))
        self._pick(s.form, "plane", {"flat", "plane"}, "Bấm mặt gốc, mặt tham chiếu hoặc mặt phẳng của khối", "d3_pick_face")
        self.seeds(f)
        self.hint.setText(tr("Chọn mặt đối xứng, rồi chọn bước cần lấy đối xứng (hoặc cả khối)."))

    def main_field(self):
        return None

    def refresh(self):
        self.boxes["plane"].show_items([] if self.f.plane is None else [self.plane_text(self.f.plane)])
        self._seed_sync()


class ShellPanel(FeaturePanel):
    def make(self, f):
        g = self.group(tr("Bề dày thành"))
        self.flip = self._flip(f.flip)
        self.flip.setToolTip(tr("Thành dày ra phía ngoài khối"))
        self.size = self._spin(f.size)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.flip)
        row.addWidget(self.size, 1)
        g.addRow(row)
        s = self.section(tr("Mặt bỏ đi (để hở)"))
        self._pick(s.form, "faces", {"flat"}, "Bấm vào mặt cần bỏ", "d3_pick_face")

    def read(self):
        return dict(size=self.size.value(), flip=self.flip.isChecked())

    def refresh(self):
        self.boxes["faces"].show_items([self.plane_text(x.plane) for x in self.f.faces])


class DraftPanel(FeaturePanel):
    def make(self, f):
        g = self.group(tr("Góc nghiêng"))
        self.flip = self._flip(f.flip)
        self.angle = self._spin(f.slope, "°", 44.9)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.flip)
        row.addWidget(self.angle, 1)
        g.addRow(row)
        s = self.section(tr("Mặt chuẩn (giữ kích thước)"))
        self._pick(s.form, "plane", {"flat", "plane"}, "Bấm mặt gốc, mặt tham chiếu hoặc mặt phẳng của khối", "d3_pick_face")
        s = self.section(tr("Mặt cần nghiêng"))
        self._pick(s.form, "faces", {"flat"}, "Bấm vào các mặt đứng", "d3_pick_face")

    def read(self):
        return dict(slope=self.angle.value(), flip=self.flip.isChecked())

    def refresh(self):
        self.boxes["plane"].show_items([] if self.f.plane is None else [self.plane_text(self.f.plane)])
        self.boxes["faces"].show_items([self.plane_text(x.plane) for x in self.f.faces])


class PlanePanel(FeaturePanel):
    def make(self, f):
        s = self.section(tr("Mặt gốc"))
        self._pick(s.form, "base", {"flat", "plane"}, "Bấm mặt gốc, mặt tham chiếu hoặc mặt phẳng của khối", "d3_pick_face")
        g = self.nums = self.group(tr("Cách đặt"))
        self.mode = self._combo([("offset", "Song song, cách 1 khoảng"), ("angle", "Nghiêng góc quanh 1 cạnh"), ("mid", "Nằm giữa 2 mặt")], f.kind)
        self.flip = self._flip(f.flip)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.flip)
        row.addWidget(self.mode, 1)
        g.addRow(row)
        self.size, self.angle = self._spin(f.dist), self._spin(f.angle, "°", 180)
        g.addRow(tr("Khoảng cách"), self.size)
        g.addRow(tr("Góc"), self.angle)
        self.turn = self.section(tr("Cạnh làm trục"))
        self._way(self.turn.form, "edge", 0, f.edge)
        self.second = self.section(tr("Mặt thứ hai"))
        self._pick(self.second.form, "other", {"flat", "plane"}, "Bấm mặt phẳng thứ hai", "d3_pick_face")

    def put_way(self, name: str, way):
        self.put("edge", way)

    def read(self):
        return dict(kind=self.mode.currentData(), dist=self.size.value(), angle=self.angle.value(), flip=self.flip.isChecked())

    def main_field(self):
        return {"offset": self.size, "angle": self.angle}.get(self.f.kind)

    def refresh(self):
        f = self.f
        self.nums.setRowVisible(self.size, f.kind == "offset")
        self.nums.setRowVisible(self.angle, f.kind == "angle")
        self.flip.setEnabled(f.kind != "mid")
        self.turn.setVisible(f.kind == "angle")
        self.second.setVisible(f.kind == "mid")
        for name, v in (("base", f.base), ("other", f.other)):
            self.boxes[name].show_items([] if v is None else [self.plane_text(v)])
        self.boxes["edge"].show_items([] if f.edge is None else [self.way_text(f.edge)])

    def flow(self):
        return {"angle": ("base", "edge"), "mid": ("base", "other")}.get(self.f.kind, ("base",))


PANELS = {p3.EXTRUDE: ExtrudePanel, p3.REVOLVE: RevolvePanel, p3.FILLET: DressPanel, p3.CHAMFER: DressPanel, p3.HOLE: HolePanel,
          p3.LINEAR: LinearPanel, p3.CIRCULAR: CircularPanel, p3.MIRROR: MirrorPanel, p3.SHELL: ShellPanel, p3.DRAFT: DraftPanel}


def make_panel(f, name_of, fresh: bool = False) -> FeaturePanel:
    """fresh: bước mới, chưa có trên cây lệnh."""
    return (PlanePanel if isinstance(f, p3.RefPlane) else PANELS[f.kind])(f, name_of, fresh)
