"""Vòng chuột phải (mouse gestures) của cửa sổ Thiết kế 3D, như SolidWorks: giữ chuột phải và kéo thì hiện vòng lệnh quanh điểm bấm,
con trỏ chạm vòng ở hướng nào thì chạy lệnh hướng đó; vẩy nhanh thì chạy luôn; quay lại tâm rồi thả thì thôi.

Vẽ ở lớp đè của khung 3D (`overlay`) nên không phải vẽ lại khối. Bộ lệnh nhớ trong settings, khoá `design_gesture`."""
from __future__ import annotations

import json
import math
import time

from PySide6 import QtCore, QtGui, QtWidgets

from ..i18n import tr
from . import theme
from .icons import load_icon

START, INNER, OUTER = 8, 70, 115                            # px: kéo quá START thì hiện vòng; bán kính trong / ngoài
FLICK, FLICK_TIME = 22, 0.25                                # vẩy: thả khi đã kéo quá FLICK px trong chừng này giây
INK, OFF, RIM, FILL, HOT = "#26303c", "#a3abb5", "#8d959f", (255, 255, 255, 236), (196, 202, 210, 245)
WAYS = ("Trên", "Trên phải", "Phải", "Dưới phải", "Dưới", "Dưới trái", "Trái", "Trên trái")      # theo chiều kim đồng hồ
CONTEXTS = {"sketch": "Đang vẽ sketch", "idle": "Đang xem khối", "feature": "Đang nhập thông số"}
DEFAULTS = {
    "sketch": ("t_dim", "t_arc", "t_circle", "t_trim", "t_rect", "t_center", "t_line", "done"),
    "idle": ("normal", "fillet", "extrude_cut", "hole", "sketch", "v_iso", "extrude", "chamfer"),
    "feature": ("normal", "zoom_area", "ok", "view_prev", "v_iso", "fit", "cancel", "v_top"),
}


def load(settings) -> dict:
    """{'on', 'n': 4 | 8, 'sketch' / 'idle' / 'feature': 8 khoá lệnh, '' = để trống}; chế độ 4 hướng dùng các vị trí chẵn."""
    out = {"on": True, "n": 4, **{k: list(v) for k, v in DEFAULTS.items()}}
    try:
        got = json.loads(str(settings.value("design_gesture", "") or "{}"))
        out["on"], out["n"] = bool(got.get("on", True)), 8 if got.get("n") == 8 else 4
        for k in DEFAULTS:
            if isinstance(got.get(k), list) and len(got[k]) == 8:
                out[k] = [str(x) for x in got[k]]
    except (ValueError, AttributeError):
        pass
    return out


def store(settings, conf: dict):
    settings.setValue("design_gesture", json.dumps(conf))


def sector(dx: float, dy: float, n: int) -> int:
    """Hướng kéo (px, y xuống) -> số thứ tự cung, 0 = trên, theo chiều kim đồng hồ."""
    return round(math.atan2(dx, -dy) / (2 * math.pi / n)) % n


def draw_ring(p: QtGui.QPainter, c: QtCore.QPointF, acts, hot: int | None = None):
    """Vẽ vòng khuyên quanh c; acts: QAction (None = để trống) theo chiều kim đồng hồ từ trên."""
    n, step = len(acts), 360 / len(acts)
    box = lambda r: QtCore.QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)  # noqa: E731
    for k, act in enumerate(acts):
        a0 = 90 - step * (k - 0.5)                          # góc của Qt: ngược chiều kim đồng hồ từ 3 giờ
        path = QtGui.QPainterPath()
        path.arcMoveTo(box(OUTER), a0)
        path.arcTo(box(OUTER), a0, -step)
        path.arcTo(box(INNER), a0 - step, step)
        path.closeSubpath()
        p.setPen(QtGui.QPen(QtGui.QColor(RIM), 1))
        p.setBrush(QtGui.QColor(*(HOT if k == hot and act is not None else FILL)))
        p.drawPath(path)
        if act is not None:
            a, r = math.radians(k * step), (INNER + OUTER) / 2
            at = QtCore.QPointF(c.x() + r * math.sin(a) - 13, c.y() - r * math.cos(a) - 13)
            icon = load_icon(act.data(), INK if act.isEnabled() else OFF, 26)
            p.drawPixmap(at, icon.pixmap(26, 26))


def draw_name(p: QtGui.QPainter, c: QtCore.QPointF, act, height: float, width: float):
    """Tên lệnh đang chỉ tới: nhãn dưới vòng, sát đáy khung thì đưa lên trên."""
    text = act.text() if act.isEnabled() else tr("{name} (chưa dùng được lúc này)", name=act.text())
    font = p.font()
    font.setPixelSize(14)
    font.setBold(True)
    p.setFont(font)
    w = QtGui.QFontMetricsF(font).horizontalAdvance(text) + 24
    y = c.y() + OUTER + 10 if c.y() + OUTER + 42 < height else c.y() - OUTER - 40
    r = QtCore.QRectF(min(max(c.x() - w / 2, 4), width - w - 4), y, w, 30)
    p.setPen(QtGui.QPen(QtGui.QColor(theme.BORDER_LIGHT), 1))
    p.setBrush(QtGui.QColor(theme.SURFACE))
    p.drawRoundedRect(r, 6, 6)
    p.setPen(QtGui.QColor(theme.TEXT if act.isEnabled() else theme.TEXT_MUTED))
    p.drawText(r, QtCore.Qt.AlignCenter, text)


class GestureRing:
    """Theo dõi 1 lần giữ chuột phải. `press` / `move` / `release` do khung 3D gọi; `release` trả True nếu đó là kéo, không phải bấm."""

    def __init__(self, host):
        self.host = host
        self.conf = load(host.settings)
        self.start = None                                   # điểm bấm; None = không giữ chuột phải
        self.shown = self.fired = False
        self.hot: int | None = None
        self.acts: list = []

    def press(self, pos):
        self.start, self.shown, self.fired, self.hot = pos, False, False, None
        self._time = time.monotonic()

    def move(self, pos):
        if self.start is None or self.fired:
            return
        d = pos - self.start
        far = math.hypot(d.x(), d.y())
        if not self.shown:
            if far < START:
                return
            self.shown = True
            self.host.hide_floats()
            n, keys = self.conf["n"], self.conf[self.host.context()]
            self.acts = [self.host.acts.get(k) for k in keys[::8 // n]] if self.conf["on"] else []
            if self.acts:
                self.host.view.overlay.put("gesture", self._paint)
        if not self.acts:
            return
        hot = sector(d.x(), d.y(), len(self.acts)) if far >= START else None
        if hot != self.hot:
            self.hot = hot
            self.host.view.overlay.update()
        if far >= INNER:
            self._fire()

    def release(self, pos) -> bool:
        if self.start is None:
            return True
        self.move(pos)
        d = pos - self.start
        if self.shown and not self.fired and self.acts and math.hypot(d.x(), d.y()) >= FLICK \
                and time.monotonic() - self._time < FLICK_TIME:
            self._fire()
        dragged, self.start = self.shown, None
        self.host.view.overlay.put("gesture", None)
        return dragged

    def cancel(self):
        """Bỏ vòng đang hiện (Esc); phần kéo còn lại không làm gì nữa."""
        self.fired = True
        self.host.view.overlay.put("gesture", None)

    def _fire(self):
        act = self.acts[self.hot] if self.hot is not None else None
        if act is None or not act.isEnabled():
            return
        self.fired = True
        self.host.view.overlay.put("gesture", None)
        QtCore.QTimer.singleShot(0, self.host, act.trigger)   # ra khỏi sự kiện chuột rồi mới chạy: lệnh có thể mở hộp thoại

    def _paint(self, p, view):
        draw_ring(p, self.start, self.acts, self.hot)
        act = self.acts[self.hot] if self.hot is not None else None
        if act is not None:
            draw_name(p, self.start, act, view.canvas.height(), view.canvas.width())


class _Preview(QtWidgets.QWidget):
    """Hình vòng trong hộp thoại tuỳ chỉnh; bấm vào 1 cung thì mở ô chọn lệnh của hướng đó."""
    picked = QtCore.Signal(int)

    def __init__(self):
        super().__init__()
        self.setFixedSize(2 * OUTER + 24, 2 * OUTER + 24)
        self.setMouseTracking(True)
        self.acts, self.hot = [None] * 4, None

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        draw_ring(p, QtCore.QPointF(self.rect().center()), self.acts, self.hot)
        p.end()

    def _at(self, pos):
        d = pos - QtCore.QPointF(self.rect().center())
        return sector(d.x(), d.y(), len(self.acts)) if INNER <= math.hypot(d.x(), d.y()) <= OUTER else None

    def mouseMoveEvent(self, ev):
        self.hot = self._at(ev.position())
        self.update()

    def leaveEvent(self, _):
        self.hot = None
        self.update()

    def mousePressEvent(self, ev):
        k = self._at(ev.position())
        if k is not None:
            self.picked.emit(k)


class GestureDialog(QtWidgets.QDialog):
    """Tuỳ chỉnh vòng chuột phải: 4 / 8 hướng, lệnh từng hướng cho từng trạng thái."""

    def __init__(self, host, conf: dict):
        super().__init__(host)
        self.setWindowTitle(tr("Tuỳ chỉnh vòng chuột phải"))
        self.acts = host.acts
        self.conf = json.loads(json.dumps(conf))
        box = QtWidgets.QVBoxLayout(self)
        self.on = QtWidgets.QCheckBox(tr("Hiện vòng lệnh khi giữ chuột phải và kéo"))
        self.on.setChecked(self.conf["on"])
        box.addWidget(self.on)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(tr("Số hướng:")))
        self.count = QtWidgets.QButtonGroup(self)
        for n in (4, 8):
            b = QtWidgets.QRadioButton(tr("{n} hướng", n=n))
            b.setChecked(self.conf["n"] == n)
            self.count.addButton(b, n)
            row.addWidget(b)
        row.addStretch(1)
        box.addLayout(row)
        self.tabs = QtWidgets.QTabBar()
        for key, name in CONTEXTS.items():
            self.tabs.setTabData(self.tabs.addTab(tr(name)), key)
        self.tabs.setCurrentIndex(list(CONTEXTS).index(host.context()))
        box.addWidget(self.tabs)
        body = QtWidgets.QHBoxLayout()
        self.ring = _Preview()
        body.addWidget(self.ring, 0, QtCore.Qt.AlignTop)
        form = QtWidgets.QFormLayout()
        self.rows = []
        for k, way in enumerate(WAYS):
            c = QtWidgets.QComboBox()
            c.setMinimumWidth(250)
            c.setMaxVisibleItems(18)
            c.addItem(tr("(để trống)"), "")
            for key, a in self.acts.items():
                c.addItem(a.icon(), a.text(), key)
            c.activated.connect(lambda _, k=k: self._changed(k))
            name = QtWidgets.QLabel(tr(way))
            form.addRow(name, c)
            self.rows.append((name, c))
        body.addLayout(form, 1)
        box.addLayout(body)
        hint = QtWidgets.QLabel(tr("Bấm vào 1 cung trên hình để chọn lệnh cho hướng đó."))
        theme.set_prop(hint, role="muted")
        box.addWidget(hint)
        B = QtWidgets.QDialogButtonBox
        buttons = B()
        reset = buttons.addButton(tr("Về mặc định"), B.ResetRole)
        ok = buttons.addButton(tr("Lưu"), B.AcceptRole)
        theme.set_prop(ok, primary="true")
        buttons.addButton(tr("Huỷ"), B.RejectRole)
        reset.clicked.connect(self._reset)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.tabs.currentChanged.connect(self._show)
        self.count.idToggled.connect(self._show)
        self.ring.picked.connect(self._open)
        self._show()

    def _keys(self) -> list:
        return self.conf[self.tabs.tabData(self.tabs.currentIndex())]

    def _show(self, *_):
        n = self.conf["n"] = self.count.checkedId()
        for k, (name, c) in enumerate(self.rows):
            for w in (name, c):
                w.setVisible(n == 8 or k % 2 == 0)
            c.setCurrentIndex(max(0, c.findData(self._keys()[k])))
        self.ring.acts = [self.acts.get(k) for k in self._keys()[::8 // n]]
        self.ring.update()

    def _changed(self, k: int):
        self._keys()[k] = self.rows[k][1].currentData()
        self._show()

    def _open(self, k: int):
        c = self.rows[k * 8 // self.conf["n"]][1]
        c.setFocus()
        c.showPopup()

    def _reset(self):
        for k, v in DEFAULTS.items():
            self.conf[k] = list(v)
        self._show()

    def result_conf(self) -> dict:
        return {**self.conf, "on": self.on.isChecked()}
