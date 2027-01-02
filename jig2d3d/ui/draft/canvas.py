"""Khung vẽ của Thiết kế 2D: hiện bản vẽ, nhận chuột và phím, đưa điểm / nét bấm được cho `Runner`.

Nét nằm sẵn trong ảnh (`render`), mỗi lần rê chuột chỉ vẽ lại phần đè lên trên (`overlay`). Chữ gõ không xử lý ở đây mà phát
`typed` cho cửa sổ."""
from __future__ import annotations

import functools
import logging
import traceback

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ...core import sketch_geo as sk
from ...core.draft.command import ENTER, ERRORS, Ask, Picked, Runner
from ...core.draft.document import Draft
from ...core.draft.space import SNAPS
from ...core.draft.typed import ortho
from .. import theme
from ..contrast import display_rgb, hex_to_rgb
from . import grips as gr
from . import overlay as ov
from .render import MANY, Picture, Scene, View

LOG = logging.getLogger("jig2d3d")
Qt = QtCore.Qt
BG = theme.VIEW2D_BG
SNAP_REACH = 10                 # điểm trên màn hình: con trỏ cách chừng này thì bắt điểm
DRAG = 4                        # nhấn rồi dời quá mức này mới thả: là kéo, không phải bấm
WHEEL = 1.2                     # mỗi nấc lăn chuột
SLICE = 0.005                   # giây: vẽ dần chừng này rồi nhường cho chuột, phím
AIR = 1.05                      # vừa khít có chừa mép
BLANK = 400.0, 300.0            # mm: khung nhìn khi bản vẽ trống
TINY = 1e-9
OTHER = {"E", "T"}              # lựa chọn đổi qua lại TRIM / EXTEND


def _guarded(fn=None, *, failed=None, quiet: bool = False):
    """Lỗi trong xử lý sự kiện: ghi log, giữ ở `fault`, bỏ thao tác đang dở, trả về `failed`; khung vẽ vẫn dùng tiếp được.
    quiet: không gọi vẽ lại, vì chính việc vẽ đang hỏng."""
    if fn is None:
        return functools.partial(_guarded, failed=failed, quiet=quiet)

    @functools.wraps(fn)
    def run(self, *args):
        try:
            return fn(self, *args)
        except Exception as err:
            self.fault = err
            where = fn.__name__, [(f.filename, f.lineno) for f in traceback.extract_tb(err.__traceback__)], repr(err)
            if where != self._logged:                       # lỗi lúc vẽ lặp lại mỗi khung hình: ghi 1 lần
                self._logged = where
                LOG.exception("Lỗi ở khung vẽ 2D")
            self._drop_tool()
            if not quiet:
                self.update()
            return failed
    return run


class Canvas(QtWidgets.QWidget):
    moved = QtCore.Signal(float, float)                     # toạ độ bản vẽ dưới con trỏ
    typed = QtCore.Signal(str)                              # chữ gõ khi khung vẽ đang giữ bàn phím
    changed = QtCore.Signal()                               # thao tác ở đây vừa đổi bản vẽ, lời hỏi, nhóm chọn, F3 / F8

    def __init__(self, draft: Draft, runner: Runner, parent=None):
        super().__init__(parent)
        self.draft, self.runner = draft, runner
        self.space = runner.ctx.space
        self.osnap, self.ortho = True, False
        self.snaps: tuple[str, ...] = tuple(k for k in SNAPS if k != "NEA")
        self.fault: BaseException | None = None
        self._logged = None                                 # lỗi vừa ghi log
        runner.ctx.zoom_all, runner.ctx.zoom_window = self.fit, self.zoom_to

        ground = hex_to_rgb(BG)
        self._scene = Scene(self.space, lambda rgb: display_rgb(rgb, ground))
        self._marked = Scene(self.space, lambda rgb: _brighter(display_rgb(rgb, ground)))
        self._back, self._front = Picture(self._scene, BG), Picture(self._marked, BG, dashed=True)
        self._rev = -1                                      # bản vẽ mà ảnh nền đang theo
        self._mark_key = None                               # nhóm chọn mà lớp nét đứt đang theo
        self._grips: list[gr.Grip] = []
        self._grip_at = np.empty((0, 2))

        self._pos: QtCore.QPointF | None = None             # con trỏ; None: ở ngoài khung
        self._pressed: QtCore.QPointF | None = None         # chỗ nhấn nút trái, chờ xem là bấm hay kéo
        self._corner: tuple | None = None                   # góc thứ nhất của khung chọn
        self._hot: gr.Grip | None = None                    # nút nắm đang kéo
        self._pan: QtCore.QPointF | None = None             # con trỏ lúc kéo bằng nút giữa
        self._ask: Ask | None = None                        # lời hỏi lúc bắt đầu thao tác đang dở

        self._idle = QtCore.QTimer(self, interval=0)        # chạy khi rảnh, lúc còn ảnh phải vẽ dần
        self._idle.timeout.connect(self._work)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setCursor(Qt.BlankCursor)
        self.setMinimumSize(80, 60)
        self._view = View(w=self.width(), h=self.height())
        self._fit_again = True                              # chưa hiện lần nào: cỡ khung chưa phải cỡ thật
        self.refresh()
        self.fit()

    # ------------------------------------------------------------ khung nhìn

    def to_screen(self, p) -> QtCore.QPointF:
        return QtCore.QPointF(*self._view.screen(p))

    def to_world(self, pos) -> tuple[float, float]:
        return self._view.world(pos.x(), pos.y())

    def fit(self) -> None:
        """Vừa khít mọi nét đang hiện."""
        self.space.sync()
        got = self.space.extents()
        if got is None or max(got[1] - got[0]) <= TINY:     # trống, hoặc chỉ có 1 điểm
            mid = np.zeros(2) if got is None else got[0]
            got = mid - np.array(BLANK) / 2, mid + np.array(BLANK) / 2
        self._view.show(*got, AIR)
        self._redraw()

    def zoom_to(self, a, b) -> None:
        self._fit_again = False
        self._view.show((min(a[0], b[0]), min(a[1], b[1])), (max(a[0], b[0]), max(a[1], b[1])))
        self._redraw()

    def look_like(self, other: Canvas) -> None:
        """Nhìn đúng chỗ khung kia đang nhìn, cùng bật tắt bắt điểm và thẳng góc."""
        v = other._view
        self.osnap, self.ortho, self._fit_again = other.osnap, other.ortho, other._fit_again
        self._view.place(v.cx, v.cy, v.scale)
        self._redraw()

    @_guarded
    def _redraw(self) -> None:
        """Bỏ ảnh đang có, vẽ lại hết ở khung hình sau."""
        self._back.drop()
        self._front.drop()
        self.update()

    @_guarded(quiet=True)
    def _work(self) -> None:
        """Vẽ dần 1 chút ảnh ở tỉ lệ mới: ảnh nền xong mới tới nhóm chọn."""
        pic = next((pic for pic in (self._back, self._front) if pic.working), None)
        if pic is None:
            self._idle.stop()
        elif pic.work(SLICE):
            self.update()

    # ------------------------------------------------------------ theo bản vẽ

    @property
    def selection(self) -> list:
        """Nét đang chọn: chính là danh sách mà lệnh nhận."""
        return self.runner.ctx.selection

    @_guarded
    def refresh(self) -> None:
        """Gọi sau khi bản vẽ, lời hỏi hoặc `selection` đổi từ bên ngoài."""
        self.space.sync()
        diff, self._rev = self.draft.changes_since(self._rev), -1       # hỏng giữa chừng thì lần sau dựng lại hết
        if diff is None or sum(map(len, diff)) > MANY:
            self._scene.load(e.dxf.handle for e in self.draft.entities())
            self._back.drop()
        elif diff[0] or diff[1]:
            self._back.touch(self._scene.update(diff[0] | diff[1]))
        self._rev = self.draft.rev
        if diff is None or diff[0] or diff[1]:              # nét vừa mất hoặc vừa ẩn
            self.selection[:] = [e for e in self.selection if e in self.draft and self.space.is_shown(e)]
        if self._ask is not self.runner.ask or self._hot and self._hot.entity not in self.selection:
            self._drop_tool()
        self._mark()
        self.update()

    def _mark(self) -> None:
        """Lớp nét đứt và nút nắm theo nhóm chọn; lệnh đang chạy thì theo cả các nét lệnh đang giữ."""
        ctx, idle = self.runner.ctx, self.runner.ask is None
        es = self.selection if idle else [*self.selection, *ctx.held]
        handles = [e.dxf.handle for e in es]
        key = handles, self._rev, idle
        if key == self._mark_key:
            return
        self._mark_key = None
        self._marked.load(dict.fromkeys(handles))
        self._front.drop()
        show = idle and len(es) <= gr.MAX_ENTITIES
        self._grips = [g for e in es if self.draft.editable(e) for g in gr.grips_of(e)] if show else []
        self._grip_at = np.array([g.point for g in self._grips], float).reshape(-1, 2)
        self._mark_key = key

    def _done(self) -> None:
        """Sau mỗi thao tác ở đây."""
        self.refresh()
        self.changed.emit()

    def _send(self, value) -> None:
        self.runner.send(value)
        self._done()

    def _start(self, name: str) -> None:
        self.runner.start(name)
        self._done()

    # ------------------------------------------------------------ điểm dưới con trỏ

    @property
    def cursor_point(self) -> tuple[float, float] | None:
        """Điểm sẽ nhận nếu bấm ngay lúc này (đã bắt điểm, vẽ thẳng góc); con trỏ ở ngoài khung thì None."""
        return None if self._pos is None else self._aim(self._pos)[0]

    def _wants_point(self) -> bool:
        ask = self.runner.ask
        return ask is not None and (ask.kind == "point" or ask.kind == "number" and ask.points)

    def _aim(self, pos) -> tuple[tuple[float, float], str | None]:
        """(điểm, loại bắt điểm) ở chỗ con trỏ."""
        p, ask = self.to_world(pos), self.runner.ask
        if self._hot:
            base, corner = self._hot.point, False
        elif self._wants_point():
            base, corner = ask.base, ask.corner
        else:
            return p, None
        if self.osnap:
            got = self.space.snap(p, SNAP_REACH / self._view.scale, self.snaps, base)
            if got:
                return got
        return (ortho(base, p) if self.ortho and base is not None and not corner else p), None

    def _pick(self, pos):
        return self.space.pick(self.to_world(pos), ov.PICK_BOX / self._view.scale)

    # ------------------------------------------------------------ nút trái

    def _press(self, pos, shift: bool) -> None:
        ask = self._ask = self.runner.ask
        if self._hot:
            self._drop_grip(pos)
        elif self._corner:
            self._close_frame(pos, shift)
        elif self._wants_point():
            self._send(self._aim(pos)[0])
        elif ask is not None and ask.kind == "pick":
            self._send_pick(Picked(self._pick(pos), self.to_world(pos)), shift)
        elif ask is None or ask.kind == "select":
            self._hot = None if shift else self._grip_near(pos)
            if self._hot:
                self._pressed = pos
                return
            e = self._pick(pos)
            if e is None:
                self._corner, self._pressed = self.to_world(pos), pos
            else:
                self._choose([e], shift)

    def _release(self, pos, shift: bool) -> None:
        """Thả xa chỗ nhấn: kéo, xong luôn. Thả tại chỗ: chờ bấm lần nữa."""
        start, self._pressed = self._pressed, None
        if start is None or (pos - start).manhattanLength() <= DRAG:
            return
        if self._hot:
            self._drop_grip(pos)
        elif self._corner:
            self._close_frame(pos, shift)

    def _choose(self, es: list, remove: bool) -> None:
        if remove:
            gone = set(es)
            self.selection[:] = [e for e in self.selection if e not in gone]
        else:
            self.selection[:] = dict.fromkeys((*self.selection, *es))
        self._done()

    def _close_frame(self, pos, shift: bool) -> None:
        a, self._corner = self._corner, None
        self._choose(self.space.window(a, self.to_world(pos)), shift)

    def _send_pick(self, got: Picked, shift: bool) -> None:
        """Shift ở TRIM / EXTEND: riêng lần bấm này dùng phép còn lại."""
        ask = self.runner.ask
        other = next((w for w in ask.words if w in OTHER), None) if shift and got.entity is not None else None
        if other is None:
            self._send(got)
            return
        self.runner.send(other)
        self.runner.send(got)
        now = self.runner.ask
        if now is not None and now.text != ask.text:        # không cắt được thì lệnh còn chờ phép kia: trả lại như cũ
            self.runner.send(other)
        self._done()

    # ------------------------------------------------------------ nút nắm

    def _grip_near(self, pos) -> gr.Grip | None:
        if not self._grips:
            return None
        d = np.abs(self._grip_at - self.to_world(pos)).max(axis=1)
        k = int(d.argmin())
        return self._grips[k] if d[k] * self._view.scale <= ov.GRIP / 2 + 1 else None

    def _drop_grip(self, pos) -> None:
        p, hot = self._aim(pos)[0], self._hot
        self._hot = self._pressed = None
        if sk.dist(p, hot.point) > TINY:
            try:
                with self.draft.step("Kéo nút nắm"):
                    gr.drag(self.draft, hot, p)
            except ERRORS as err:
                self.runner.ctx.say(str(err))
        self._done()

    def _drop_tool(self) -> bool:
        """Bỏ nút nắm, khung chọn đang dở; trả về có gì để bỏ không."""
        busy = bool(self._hot or self._corner)
        self._hot = self._corner = self._pressed = None
        self._ask = self.runner.ask
        return busy

    def _end_pan(self) -> None:
        self._pan = None
        self.setCursor(Qt.BlankCursor)

    def _lost_buttons(self) -> None:
        """Không nhận được lần thả nút (mở hộp thoại, chuyển cửa sổ…): thôi kéo, bỏ nút nắm / khung chọn còn đang nhấn. Nút nắm,
        khung chọn đã bấm xong lần thứ nhất thì giữ."""
        if self._pan is not None:
            self._end_pan()
        if self._pressed is not None:
            self._drop_tool()
        self.update()

    # ------------------------------------------------------------ phím

    @_guarded(failed=True)                                  # chỉ phím của khung vẽ mới lỗi được: không phát thành chữ gõ
    def handle_key(self, ev: QtGui.QKeyEvent) -> bool:
        """Phím lệnh của khung vẽ; False: không phải việc ở đây. Dòng lệnh chuyển phím của nó vào đây được."""
        key, ask = ev.key(), self.runner.ask
        mods = ev.modifiers() & ~Qt.KeypadModifier
        if mods == Qt.ControlModifier:
            if key == Qt.Key_A:
                return self._choose_all()
            if key not in (Qt.Key_Z, Qt.Key_Y):
                return False
            self._drop_tool()
            self.runner.cancel()
            self._start("UNDO" if key == Qt.Key_Z else "REDO")
        elif mods & ~Qt.ShiftModifier:
            return False
        elif key == Qt.Key_Escape:
            self._escape()
        elif key in (Qt.Key_Return, Qt.Key_Enter) or key == Qt.Key_Space and not (ask and ask.kind == "text"):
            self._enter()
        elif key == Qt.Key_Delete and ask is None and self.selection:
            self._drop_tool()
            self._start("ERASE")
        elif key == Qt.Key_F3:
            self.osnap = not self.osnap
            self._done()
        elif key == Qt.Key_F8:
            self.ortho = not self.ortho
            self._done()
        else:
            return False
        return True

    def _escape(self) -> None:
        if not self._drop_tool():
            self.runner.cancel()
            self.selection.clear()
        self._done()

    def _enter(self) -> None:
        """Enter, Space, chuột phải: trả lời xong; rảnh thì chạy lại lệnh vừa rồi."""
        ask, busy = self.runner.ask, self._drop_tool()
        if ask is None:
            if not busy:
                self.runner.repeat()
            self._done()
        elif ask.kind == "select":
            es = list(self.selection)
            self.selection.clear()
            self._send(es or ENTER)
        else:
            self._send(ENTER)

    def _choose_all(self) -> bool:
        """Mọi nét đang hiện, trừ nét ở layer khoá (như AutoCAD)."""
        ask = self.runner.ask
        if ask is not None and ask.kind != "select":
            return False
        self._drop_tool()
        self.space.sync()
        self._choose([e for e in self.draft.entities() if self.space.is_shown(e) and self.draft.editable(e)], False)
        return True

    @_guarded
    def keyPressEvent(self, ev):
        if self.handle_key(ev):
            return
        text = ev.text()
        if text and text.isprintable() and not ev.modifiers() & Qt.ControlModifier:
            self.typed.emit(text)
        else:
            super().keyPressEvent(ev)

    # ------------------------------------------------------------ chuột

    @_guarded
    def mousePressEvent(self, ev):
        self._pos = pos = ev.position()
        if ev.button() == Qt.MiddleButton:
            self._pan = pos
            self.setCursor(Qt.ClosedHandCursor)
        elif ev.button() == Qt.LeftButton:
            self._press(pos, bool(ev.modifiers() & Qt.ShiftModifier))
        elif ev.button() == Qt.RightButton:
            self._enter()
        self.update()

    @_guarded
    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.MiddleButton:
            self._end_pan()
            self.fit()
        else:                                               # 2 lần bấm nhanh vẫn là 2 lần bấm
            self.mousePressEvent(ev)

    @_guarded
    def mouseReleaseEvent(self, ev):
        self._pos = pos = ev.position()
        if ev.button() == Qt.MiddleButton:
            self._end_pan()
        elif ev.button() == Qt.LeftButton:
            self._release(pos, bool(ev.modifiers() & Qt.ShiftModifier))
        self.update()

    @_guarded
    def mouseMoveEvent(self, ev):
        pos, v, held = ev.position(), self._view, ev.buttons()
        if self._pan is not None and not held & Qt.MiddleButton or self._pressed is not None and not held & Qt.LeftButton:
            self._lost_buttons()
        if self._pan is not None:
            step, self._pan = pos - self._pan, pos
            v.place(v.cx - step.x() / v.scale, v.cy + step.y() / v.scale, v.scale)
        self._pos = pos
        self.moved.emit(*self.to_world(pos))
        self.update()

    @_guarded
    def wheelEvent(self, ev):
        turn = ev.angleDelta().y() / 120
        if not turn:
            return
        self._pos = ev.position()
        self._view.zoom(WHEEL ** turn, self._pos.x(), self._pos.y())
        self.update()

    @_guarded
    def leaveEvent(self, ev):
        self._pos = None
        self.update()

    @_guarded
    def focusOutEvent(self, ev):
        # sang dòng lệnh của cùng cửa sổ thì nút đang nhấn vẫn báo thả về đây
        if ev.reason() in (Qt.ActiveWindowFocusReason, Qt.PopupFocusReason):
            self._lost_buttons()

    @_guarded
    def hideEvent(self, ev):
        self._lost_buttons()

    # ------------------------------------------------------------ cỡ khung, vẽ

    @_guarded
    def resizeEvent(self, ev):
        self._view.w, self._view.h = self.width(), self.height()
        if self._fit_again:
            self.fit()

    @_guarded
    def showEvent(self, ev):
        if self._fit_again:
            self.fit()

    @_guarded(quiet=True)
    def paintEvent(self, ev):
        self._fit_again = False
        with QtGui.QPainter(self) as p:
            p.fillRect(self.rect(), QtGui.QColor(BG))
            for pic in (self._back, self._front):
                pic.draw(p, self._view, self.devicePixelRatioF())
                if pic.working:
                    self._idle.start()
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            self._paint_over(p)

    def _paint_over(self, p):
        v, ask, pos = self._view, self.runner.ask, self._pos
        if len(self._grip_at):
            ov.draw_grips(p, v, self._grip_at, self._hot and self._hot.point)
        if pos is None or self._pan is not None:
            return
        if self._corner:
            ov.draw_frame(p, v, self._corner, self.to_world(pos))
        point, kind = self._aim(pos)
        base = self._hot.point if self._hot else ask.base if self._wants_point() else None
        if self._hot:
            ov.draw_shapes(p, v, [("L", base, point), *gr.preview(self.space, self._hot, point)])
        elif ask is not None and ask.preview:
            ov.draw_shapes(p, v, ask.preview(point))
        picking = ask is not None and ask.kind in ("pick", "select")
        ov.draw_cursor(p, pos.x(), pos.y(), cross=not picking, box=not self._hot and (ask is None or picking))
        if kind:
            ov.draw_snap(p, v, point, kind)
        if base is not None:
            ov.draw_label(p, v, pos.x() + 14, pos.y() + 14, ov.reading(base, point))


def _brighter(rgb: tuple) -> tuple:
    """Màu nét đang chọn: pha nửa phần trắng."""
    return tuple((c + 255) // 2 for c in rgb)
