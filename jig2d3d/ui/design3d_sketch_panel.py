"""Bảng thuộc tính của sketch đang vẽ trong cửa sổ Thiết kế 3D: lời nhắc và thông số của công cụ, ô nhập số, nét đang chọn, quan hệ."""
from __future__ import annotations

import math

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import sketch_geo as sk
from ..core import sketch_rules as sr
from ..i18n import tr
from . import design3d_sketch_tools as st
from . import theme
from .design3d_dim import NAMES, glyph
from .design3d_panels import CountBox, NumberBox, Panel, fmt, number

# công cụ -> lời nhắc
HINTS = {
    "select": "Bấm để chọn nét hoặc điểm (Ctrl: chọn thêm), kéo khung để chọn nhiều, kéo nét / đầu nét để sửa, bấm đúp để chọn cả chuỗi. "
              "Bấm đúp vào kích thước để sửa số.",
    "line": "Bấm điểm đầu, rồi các điểm tiếp theo. Gõ số để nhập chính xác. Đưa con trỏ về điểm cuối rồi kéo ra (hoặc bấm A) để vẽ cung "
            "tiếp tuyến. Chuột phải hoặc Esc để dừng.",
    "center": "Đường tâm (nét phụ): bấm 2 điểm. Dùng làm trục xoay cho Revolve, trục đối xứng cho Mirror.",
    "rect": "Bấm 2 góc đối nhau của hình chữ nhật.",
    "rect_center": "Bấm tâm, rồi bấm 1 góc. Tâm đặt ở gốc thì hình luôn cân quanh gốc.",
    "rect3": "Bấm 2 đầu của 1 cạnh, rồi bấm để định bề rộng.",
    "circle": "Bấm tâm, rồi bấm 1 điểm trên đường tròn.",
    "circle3": "Bấm 3 điểm trên đường tròn.",
    "arc": "Bấm điểm đầu, điểm cuối, rồi 1 điểm giữa cung.",
    "arc_center": "Bấm tâm, điểm đầu, rồi điểm cuối của cung.",
    "arc_tangent": "Bấm vào đầu 1 nét có sẵn, rồi bấm điểm cuối của cung.",
    "slot": "Bấm tâm của 2 đầu tròn, rồi bấm để định bề rộng.",
    "slot_arc": "Bấm tâm cung, 2 đầu của đường giữa rãnh, rồi bấm để định bề rộng.",
    "polygon": "Bấm tâm, rồi bấm để định cỡ và hướng.",
    "dim": "Bấm 1 nét, hoặc 2 thứ (điểm, đường, đường tròn), rồi bấm chỗ đặt số. Kéo sang ngang / lên trên để đổi kiểu đo.",
    "fillet": "Bấm vào góc, chỗ 2 nét nối nhau.",
    "chamfer": "Bấm vào góc, chỗ 2 nét nối nhau.",
    "trim": "Bấm vào khúc nét cần bỏ, hoặc giữ chuột trái quét qua các khúc cần bỏ.",
    "extend": "Bấm gần đầu nét cần kéo dài.",
    "offset": "Bấm vào nét, đưa con trỏ sang phía cần đặt rồi bấm, hoặc gõ khoảng cách.",
    "mirror": "Bấm vào đường làm trục đối xứng.",
    "linear": "Nhập bước và số lượng, rồi bấm Áp dụng (Enter). Bước âm: chạy ngược lại.",
    "circular": "Bấm tâm xoay (chưa bấm thì lấy gốc toạ độ), nhập số lượng, rồi bấm Áp dụng (Enter).",
    "move": "Bấm điểm gốc, rồi bấm điểm đến hoặc gõ ΔX, ΔY.",
    "copy": "Bấm điểm gốc, rồi bấm các chỗ đặt bản sao hoặc gõ ΔX, ΔY. Esc để dừng.",
    "rotate": "Bấm tâm xoay, rồi bấm hướng mới hoặc gõ góc.",
    "scale": "Bấm điểm đứng yên, rồi gõ tỉ lệ (vd 2 hoặc 0.5).",
    "convert": "Bấm vào cạnh hoặc mặt của khối, hoặc nét của sketch khác, để lấy nét chiếu lên mặt đang vẽ.",
}
PICK = "Chọn các nét cần sửa, rồi bấm Enter hoặc chuột phải."
# công cụ -> [(thuộc tính của Options, tên, kiểu)]
OPTIONS = {
    "polygon": (("sides", "Số cạnh", "n3"), ("flats", "Đo theo 2 cạnh đối diện", "on")),
    "fillet": (("radius", "Bán kính", "mm"),),
    "chamfer": (("chamfer", "Cạnh vát", "mm"),),
    "offset": (("chain", "Lấy cả chuỗi nét", "on"), ("both", "Cả 2 phía", "on")),
    "linear": (("dx", "Bước ngang", "+-"), ("nx", "Số lượng ngang", "n1"), ("dy", "Bước dọc", "+-"), ("ny", "Số lượng dọc", "n1")),
    "circular": (("count", "Số lượng", "n2"), ("total", "Tổng góc", "deg")),
}
APPLY = {"mirror", "linear", "circular", "move", "copy", "rotate", "scale"}
STATUS = {"full": ("Fully Defined – đã đủ kích thước", "success"), "under": ("Under Defined – còn nét chưa đủ kích thước", "info"),
          "over": ("Over Defined – ràng buộc mâu thuẫn, hãy xoá bớt", "error"), "": ("", "")}
MOST = 14                                                   # số quan hệ liệt kê tối đa


class SketchPanel(Panel):
    """Bảng của sketch đang vẽ."""
    typed = QtCore.Signal(list, list)                       # ([x, y], [số thứ 1, thứ 2]) – None = để trống
    edited = QtCore.Signal(object)                          # nét mới của nét đang chọn
    aux_clicked = QtCore.Signal()
    relation_clicked = QtCore.Signal(str)
    rule_deleted = QtCore.Signal(int)
    rule_hovered = QtCore.Signal(int)                       # -1 = thôi rê
    dim_edited = QtCore.Signal(int, float)
    driven_clicked = QtCore.Signal(int, bool)
    option_changed = QtCore.Signal()
    apply_clicked = QtCore.Signal()

    def __init__(self, name: str, opt: st.Options):
        super().__init__(name, "d3_sketch")
        self.cur, self.opt, self.state = None, opt, ""
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.box.insertWidget(2, self.status)
        self.options = self.group(tr("Thông số"))
        self.draw = self.group(tr("Nhập số (Enter để đặt điểm)"))
        self.xy = [self._edit(), self._edit()]
        self.draw.addRow("X", self.xy[0])
        self.draw.addRow("Y", self.xy[1])
        self.nums = [self._edit(), self._edit()]
        self.num_labels = [QtWidgets.QLabel(), QtWidgets.QLabel()]
        for lb, e in zip(self.num_labels, self.nums):
            self.draw.addRow(lb, e)
        self.props = self.group(tr("Đang chọn"))
        self.fields: list = []
        self.rules = self.group(tr("Quan hệ và kích thước"))
        self.adds = self.group(tr("Add Relations – thêm quan hệ"))
        self._shown_rules = self._shown_curve = None
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        self.box.addWidget(self.info)
        self.finish()
        self.set_tool("select")
        self.set_curve(None, 0, False)
        self.set_rules([], None, [])

    def _edit(self):
        e = QtWidgets.QLineEdit()
        e.returnPressed.connect(self._typed)
        return e

    def _typed(self):
        nums = [number(e.text()) if e.isEnabled() else None for e in self.nums]
        self.typed.emit([number(e.text()) for e in self.xy], nums)

    def clear_numbers(self):
        for e in (*self.xy, *self.nums):
            e.clear()

    # --- công cụ
    def set_tool(self, tool: str, ready: bool = True):
        ready = ready or tool not in APPLY
        self.hint.setText(tr(HINTS[tool] if ready else PICK))
        _show(self.draw, tool in st.NEEDS or tool in ("offset", "move", "copy", "rotate", "scale"))
        for e in self.xy:
            self.draw.setRowVisible(e, tool in st.NEEDS)
        self.set_labels(st.labels(tool, 1))
        self.clear_numbers()
        _clear(self.options)
        fields = OPTIONS.get(tool, ()) if ready else ()
        for attr, name, kind in fields:
            self._option(attr, tr(name), kind)
        apply = tool in ("linear", "circular") or not ready
        if apply:
            b = QtWidgets.QPushButton(tr("Áp dụng") if ready else tr("Chọn xong"))
            b.clicked.connect(self.apply_clicked)
            self.options.addRow(b)
        _show(self.options, bool(fields) or apply)

    def _option(self, attr: str, name: str, kind: str):
        def put(v):
            setattr(self.opt, attr, v)
            self.option_changed.emit()
        now = getattr(self.opt, attr)
        if kind == "on":
            w = QtWidgets.QCheckBox(name)
            w.setChecked(now)
            w.toggled.connect(put)
            self.options.addRow(w)
            return
        if kind[0] == "n":
            w = CountBox(now, int(kind[1:]), 500)
        else:
            least, most = {"mm": (0.001, 1e4), "+-": (-1e4, 1e4), "deg": (0.001, 360.0)}[kind]
            w = NumberBox(now, "°" if kind == "deg" else " mm", most, least)
        w.valueChanged.connect(put)
        self.options.addRow(name, w)

    def set_labels(self, labels):
        """Tên các số nhập được ở bước hiện tại (đổi theo số điểm đã bấm)."""
        labels = () if tuple(labels[:1]) == ("X",) else labels
        for k, (lb, e) in enumerate(zip(self.num_labels, self.nums)):
            on = k < len(labels)
            lb.setText(tr(labels[k]) if on else "")
            lb.setVisible(on)
            e.setVisible(on)
            e.setEnabled(on)

    def live(self, p, values):
        """Số tại con trỏ, hiện mờ trong ô còn trống."""
        for e, v in zip(self.xy, p):
            e.setPlaceholderText(fmt(v))
        for e, v in zip(self.nums, values):
            e.setPlaceholderText(fmt(v))

    def set_status(self, state: str):
        self.state = state
        text, tone = STATUS[state]
        self.status.setText(tr(text) if text else "")
        theme.set_prop(self.status, tone=tone)
        self.status.setVisible(bool(text))

    # --- nét đang chọn
    def set_curve(self, cur, count: int, aux: bool):
        """Hiện số của nét đang chọn (đúng 1 nét), hoặc số lượng thứ đang chọn."""
        if self._shown_curve == (cur, count, aux):
            return
        self._shown_curve = (cur, count, aux)
        self.cur = cur
        _clear(self.props)
        self.fields = []
        _show(self.props, count > 0)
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
            self.props.addRow(QtWidgets.QLabel(tr("{n} nét / điểm", n=count)))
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
        self.forget()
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

    # --- quan hệ
    def forget(self):
        """Lần cập nhật sau vẽ lại mọi ô theo hình thật (số vừa gõ không được nhận)."""
        self._shown_rules = self._shown_curve = None

    def set_rules(self, rows: list, chosen: int | None, kinds: list):
        """rows: [(số thứ tự, Rule, số đo hoặc None)] của thứ đang chọn; kinds: các quan hệ thêm được."""
        if self._shown_rules == (rows, chosen, kinds):
            return
        self._shown_rules = (rows, chosen, kinds)
        _clear(self.rules)
        _clear(self.adds)
        _show(self.rules, bool(rows))
        _show(self.adds, bool(kinds))
        for k, r, v in rows[:MOST]:
            self.rules.addRow(_RuleRow(self, k, r, v, k == chosen))
        if len(rows) > MOST:
            self.rules.addRow(QtWidgets.QLabel(tr("… và {n} mục nữa", n=len(rows) - MOST)))
        if kinds:
            self.adds.addRow(self._add_buttons(kinds))

    def _add_buttons(self, kinds: list) -> QtWidgets.QWidget:
        box = QtWidgets.QWidget()
        col = QtWidgets.QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        for kind in kinds:
            b = QtWidgets.QPushButton(QtGui.QIcon(glyph(kind)), tr(NAMES[kind]))
            b.setStyleSheet("text-align: left;")
            b.clicked.connect(lambda _=False, kind=kind: self.relation_clicked.emit(kind))
            col.addWidget(b)
        return box


class _RuleRow(QtWidgets.QWidget):
    """1 dòng: ký hiệu, tên, số (kích thước thì sửa được), nút xoá. Rê vào thì các nét liên quan sáng lên."""

    def __init__(self, panel: SketchPanel, k: int, r: sr.Rule, value, chosen: bool):
        super().__init__()
        self.panel, self.k = panel, k
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(5)
        dim = r.kind in sr.DIMS
        if not dim:
            pic = QtWidgets.QLabel()
            pic.setPixmap(glyph(r.kind))
            row.addWidget(pic)
        name = QtWidgets.QLabel(tr(NAMES[r.kind]))
        name.setWordWrap(True)
        if chosen:
            theme.set_prop(name, tone="info")
        row.addWidget(name, 1)
        if dim:
            self.edit = QtWidgets.QLineEdit(fmt(value))
            self.edit.setFixedWidth(70)
            self.edit.setEnabled(not r.driven)
            was = self.edit.text()
            self.edit.editingFinished.connect(lambda: self._typed(was))
            row.addWidget(self.edit)
            ref = QtWidgets.QCheckBox(tr("Tham chiếu"))
            ref.setToolTip(tr("Kích thước tham chiếu (driven): số chạy theo hình, không điều khiển hình"))
            ref.setChecked(r.driven)
            ref.clicked.connect(lambda on: panel.driven_clicked.emit(k, on))
            row.addWidget(ref)
        b = QtWidgets.QToolButton()
        b.setText("✕")
        b.setToolTip(tr("Xoá"))
        b.clicked.connect(lambda: panel.rule_deleted.emit(k))
        row.addWidget(b)

    def _typed(self, was: str):
        v = number(self.edit.text())
        if v is None:
            self.edit.setText(was)
        elif self.edit.text() != was:
            self.panel.forget()
            self.panel.dim_edited.emit(self.k, v)

    def enterEvent(self, ev):
        self.panel.rule_hovered.emit(self.k)

    def leaveEvent(self, ev):
        self.panel.rule_hovered.emit(-1)


def _show(form, on: bool):
    """Hiện / ẩn cả nhóm chứa form (tiêu đề và nội dung)."""
    form.parentWidget().parentWidget().setVisible(on)


def _clear(form):
    while form.rowCount():
        form.removeRow(0)
