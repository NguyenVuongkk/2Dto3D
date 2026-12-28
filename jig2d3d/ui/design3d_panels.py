"""Bảng thuộc tính bên trái của cửa sổ Thiết kế 3D (như PropertyManager của SolidWorks): 1 bảng cho sketch, 1 bảng cho bước dựng khối."""
from __future__ import annotations

import math
from dataclasses import replace

from PySide6 import QtCore, QtWidgets

from ..core import part3d as p3
from ..core import sketch_geo as sk
from ..i18n import tr
from . import theme
from .icons import load_icon

TITLES = {(p3.EXTRUDE, False): "Extrude – đùn khối", (p3.EXTRUDE, True): "Extrude Cut – đùn cắt",
          (p3.REVOLVE, False): "Revolve – xoay tạo khối", (p3.REVOLVE, True): "Revolve Cut – xoay cắt",
          (p3.FILLET, False): "Fillet – bo góc", (p3.CHAMFER, False): "Chamfer – vát mép"}


def fmt(v: float) -> str:
    return f"{round(v, 4) + 0.0:.10g}"


def number(text: str) -> float | None:
    try:
        v = float(text.strip().replace(",", "."))
        return v if math.isfinite(v) else None
    except ValueError:
        return None


class Panel(QtWidgets.QWidget):
    """Khung chung: tên + nút ✓ ✗ ở trên, nội dung ở dưới, dòng báo lỗi."""
    accepted = QtCore.Signal()
    rejected = QtCore.Signal()

    def __init__(self, title: str, icon: str):
        super().__init__()
        self.box = QtWidgets.QVBoxLayout(self)
        head = QtWidgets.QHBoxLayout()
        pic = QtWidgets.QLabel()
        pic.setPixmap(load_icon(icon, size=20).pixmap(20, 20))
        name = QtWidgets.QLabel(title)
        theme.set_prop(name, role="title")
        name.setWordWrap(True)
        head.addWidget(pic)
        head.addWidget(name, 1)
        self.box.addLayout(head)
        row = QtWidgets.QHBoxLayout()
        self.ok = QtWidgets.QPushButton("✓  " + tr("Xong"))
        theme.set_prop(self.ok, primary="true")
        self.no = QtWidgets.QPushButton("✗  " + tr("Huỷ"))
        self.ok.clicked.connect(self.accepted)
        self.no.clicked.connect(self.rejected)
        row.addWidget(self.ok, 1)
        row.addWidget(self.no, 1)
        self.box.addLayout(row)
        self.hint = QtWidgets.QLabel()
        self.hint.setWordWrap(True)
        self.box.addWidget(self.hint)

    def finish(self):
        self.error = QtWidgets.QLabel()
        self.error.setWordWrap(True)
        theme.set_prop(self.error, tone="error")
        self.box.addWidget(self.error)
        self.box.addStretch(1)

    def group(self, title: str) -> QtWidgets.QFormLayout:
        g = QtWidgets.QGroupBox(title)
        f = QtWidgets.QFormLayout(g)
        self.box.addWidget(g)
        return f


class FeaturePanel(Panel):
    """Thông số 1 bước dựng khối. `value()` trả về Feature với số đang nhập."""
    changed = QtCore.Signal()

    def __init__(self, f: p3.Feature):
        super().__init__(tr(TITLES[f.kind, f.cut]), "d3_" + f.kind + ("_cut" if f.cut else ""))
        self.f = f
        self.end = self.axis = self.angle = self.flip = self.depth = self.size = self.count = None
        if f.kind == p3.EXTRUDE:
            g = self.group(tr("Hướng"))
            self.end = QtWidgets.QComboBox()
            for key, text in ((p3.BLIND, "Blind – theo chiều sâu"), (p3.MID, "Mid Plane – đều 2 phía"),
                              (p3.THROUGH, "Through All – xuyên hết")):
                if key != p3.THROUGH or f.cut:
                    self.end.addItem(tr(text), key)
            self.end.setCurrentIndex(max(0, self.end.findData(f.end)))
            self.end.currentIndexChanged.connect(self._emit)
            g.addRow(self.end)
            self.depth = self._spin(f.depth, " mm")
            g.addRow(tr("Chiều sâu"), self.depth)
            self._flip(g)
            self.hint.setText(tr("Bấm vào vùng kín trên hình để chọn / bỏ vùng cần làm."))
        elif f.kind == p3.REVOLVE:
            g = self.group(tr("Trục xoay"))
            self.axis = QtWidgets.QComboBox()
            g.addRow(self.axis)
            self.set_axis(f.axis)
            self.axis.currentIndexChanged.connect(self._emit)
            self.angle = self._spin(f.angle, "°", 360)
            g.addRow(tr("Góc xoay"), self.angle)
            self._flip(g)
            self.hint.setText(tr("Bấm vào 1 đường thẳng của sketch để làm trục; bấm vào vùng kín để chọn / bỏ vùng."))
        else:
            g = self.group(tr("Cạnh đã chọn"))
            self.count = QtWidgets.QLabel()
            clear = QtWidgets.QPushButton(tr("Bỏ chọn hết"))
            clear.clicked.connect(lambda: (self.set_edges(()), self._emit()))
            g.addRow(self.count)
            g.addRow(clear)
            g = self.group(tr("Kích thước"))
            self.size = self._spin(f.size, " mm")
            g.addRow(tr("Bán kính") if f.kind == p3.FILLET else tr("Khoảng cách"), self.size)
            if f.kind == p3.CHAMFER:
                self.angle = self._spin(f.slope, "°", 89)
                g.addRow(tr("Góc vát"), self.angle)
                self._flip(g)
            self.hint.setText(tr("Bấm vào cạnh để chọn / bỏ; bấm vào mặt để lấy mọi cạnh của mặt đó."))
            self.set_edges(f.edges)
        self.finish()
        self._sync()

    def _spin(self, v, unit, most=100000.0):
        s = QtWidgets.QDoubleSpinBox()
        s.setLocale(QtCore.QLocale.c())
        s.setGroupSeparatorShown(False)
        s.setDecimals(3)
        s.setRange(0.0, most)
        s.setValue(v)
        s.setSuffix(unit)
        s.valueChanged.connect(self._emit)
        return s

    def _flip(self, form):
        self.flip = QtWidgets.QCheckBox(tr("Đảo chiều"))
        self.flip.setChecked(self.f.flip)
        self.flip.toggled.connect(self._emit)
        form.addRow(self.flip)

    def _sync(self):
        if self.end is not None:
            self.depth.setEnabled(self.end.currentData() != p3.THROUGH)
        if self.f.kind == p3.CHAMFER:
            self.flip.setEnabled(abs(self.angle.value() - 45) > 1e-9)

    def _emit(self, *_):
        self._sync()
        self.changed.emit()

    def main_field(self):
        """Ô số chính: con trỏ đứng sẵn ở đây để gõ ngay."""
        return self.depth or self.size or self.angle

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

    def set_edges(self, edges):
        self.f = replace(self.f, edges=tuple(edges))
        self.count.setText(tr("{n} cạnh", n=len(edges)))

    def set_picks(self, picks):
        self.f = replace(self.f, picks=tuple(picks))

    def value(self) -> p3.Feature:
        k = {}
        if self.end is not None:
            k.update(end=self.end.currentData(), depth=self.depth.value())
        if self.axis is not None:
            a = self.axis.currentData()
            k.update(axis=p3._tuple(a) if a else None, angle=self.angle.value())
        if self.size is not None:
            k.update(size=self.size.value())
            if self.angle is not None:
                k.update(slope=self.angle.value())
        if self.flip is not None:
            k.update(flip=self.flip.isChecked())
        return replace(self.f, **k)


# công cụ vẽ -> (lời nhắc, các ô số của điểm sau)
TOOLS = {
    "select": ("Bấm để chọn nét, kéo khung để chọn nhiều, kéo đầu nét để sửa. Delete để xoá.", ()),
    "line": ("Bấm điểm đầu, rồi các điểm tiếp theo. Chuột phải hoặc Esc để dừng.", ("Dài", "Góc")),
    "center": ("Đường tâm (nét phụ): bấm 2 điểm. Dùng làm trục xoay cho Revolve.", ("Dài", "Góc")),
    "rect": ("Bấm 2 góc đối nhau của hình chữ nhật.", ("Rộng", "Cao")),
    "circle": ("Bấm tâm, rồi bấm 1 điểm trên đường tròn.", ("Đường kính",)),
    "arc": ("Bấm điểm đầu, điểm cuối, rồi 1 điểm giữa cung.", ()),
    "trim": ("Bấm vào khúc nét cần cắt bỏ (tới chỗ giao gần nhất).", ()),
}


class SketchPanel(Panel):
    """Bảng của sketch đang vẽ: ô nhập số khi vẽ và sửa số của nét đang chọn."""
    typed = QtCore.Signal(list, list)                       # ([x, y], [số thứ 1, thứ 2]) – None = để trống
    edited = QtCore.Signal(object)                          # nét mới của nét đang chọn
    aux_clicked = QtCore.Signal()

    def __init__(self, name: str):
        super().__init__(name, "d3_sketch")
        self.cur = None
        self.draw = self.group(tr("Nhập số (Enter để đặt điểm)"))
        self.xy = [self._edit(), self._edit()]
        self.draw.addRow("X", self.xy[0])
        self.draw.addRow("Y", self.xy[1])
        self.nums = [self._edit(), self._edit()]
        self.num_labels = [QtWidgets.QLabel(), QtWidgets.QLabel()]
        for lb, e in zip(self.num_labels, self.nums):
            self.draw.addRow(lb, e)
        self.props = self.group(tr("Nét đang chọn"))
        self.fields: list = []
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        self.box.addWidget(self.info)
        self.finish()
        self.set_tool("select")
        self.set_curve(None, 0, False)

    def _edit(self):
        e = QtWidgets.QLineEdit()
        e.returnPressed.connect(self._typed)
        return e

    def _typed(self):
        self.typed.emit([number(e.text()) for e in self.xy], [number(e.text()) for e in self.nums])

    def clear_numbers(self):
        for e in (*self.xy, *self.nums):
            e.clear()

    def set_tool(self, tool: str):
        text, labels = TOOLS[tool]
        self.hint.setText(tr(text))
        self.draw.parentWidget().setVisible(tool not in ("select", "trim"))
        for k, (lb, e) in enumerate(zip(self.num_labels, self.nums)):
            on = k < len(labels)
            lb.setText(tr(labels[k]) if on else "")
            lb.setVisible(on)
            e.setVisible(on)
        self.clear_numbers()

    def live(self, p, values):
        """Số tại con trỏ, hiện mờ trong ô còn trống."""
        for e, v in zip(self.xy, p):
            e.setPlaceholderText(fmt(v))
        for e, v in zip(self.nums, values):
            e.setPlaceholderText(fmt(v))

    def start_typing(self, text: str, second: bool) -> bool:
        """Gõ số khi đang ở khung hình: nhảy vào ô số phù hợp."""
        if self.draw.parentWidget().isHidden():
            return False
        e = self.nums[0] if second and not self.nums[0].isHidden() else self.xy[0]
        e.setFocus()
        e.setText(text)
        return True

    def set_curve(self, cur, count: int, aux: bool):
        """Hiện số của nét đang chọn (đúng 1 nét), hoặc số lượng nét."""
        self.cur = cur
        while self.props.rowCount():
            self.props.removeRow(0)
        self.fields = []
        self.props.parentWidget().setVisible(count > 0)
        if not count:
            return
        if cur is not None:
            if cur[0] == "L":
                rows = (("X1", cur[1][0]), ("Y1", cur[1][1]), ("X2", cur[2][0]), ("Y2", cur[2][1]),
                        (tr("Dài"), sk.length(cur)), (tr("Góc"), math.degrees(sk.angle(cur[1], cur[2]))))
            else:
                rows = ((tr("Tâm X"), cur[1][0]), (tr("Tâm Y"), cur[1][1]),
                        (tr("Đường kính"), cur[2] * 2) if cur[0] == "C" else (tr("Bán kính"), cur[2]))
            for name, v in rows:
                e = QtWidgets.QLineEdit(fmt(v))
                e.setProperty("was", fmt(v))
                e.editingFinished.connect(lambda e=e: self._changed(e))
                self.props.addRow(name, e)
                self.fields.append(e)
        else:
            self.props.addRow(QtWidgets.QLabel(tr("{n} nét", n=count)))
        b = QtWidgets.QCheckBox(tr("Nét phụ (đường tâm, không tạo khối)"))
        b.setChecked(aux)
        b.clicked.connect(self.aux_clicked)
        self.props.addRow(b)

    def _changed(self, e):
        if e.text() == e.property("was"):
            return
        k, v = self.fields.index(e), number(e.text())
        c = self.cur
        if v is None or (c[0] == "L" and k == 4 and v <= 0) or (c[0] != "L" and k == 2 and v <= 0):
            e.setText(e.property("was"))
            return
        e.setProperty("was", e.text())
        if c[0] == "L":
            if k < 4:
                q = [*c[1], *c[2]]
                q[k] = v
                new = ("L", sk.P(*q[:2]), sk.P(*q[2:]))
            else:
                n = v if k == 4 else sk.length(c)
                a = math.radians(v) if k == 5 else sk.angle(c[1], c[2])
                new = ("L", c[1], sk.P(*sk.polar(c[1], n, a)))
        else:
            ctr = list(c[1])
            r = c[2]
            if k < 2:
                ctr[k] = v
            else:
                r = v / 2 if c[0] == "C" else v
            new = (c[0], sk.P(*ctr), float(r), *c[3:])
        self.edited.emit(new)
