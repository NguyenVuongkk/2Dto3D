"""Bảng thuộc tính của sketch đang vẽ trong cửa sổ Thiết kế 3D."""
from __future__ import annotations

import math

from PySide6 import QtCore, QtWidgets

from ..core import sketch_geo as sk
from ..i18n import tr
from .design3d_panels import Panel, fmt, number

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
