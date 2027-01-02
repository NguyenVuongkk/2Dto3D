"""Bộ chạy lệnh của Thiết kế 2D.

Mỗi lệnh là 1 generator: `yield Ask(...)` để hỏi, nhận lại điểm / số / nét đã chọn. Khung vẽ, dòng lệnh, test và lisp đều chạy
lệnh qua `Runner`. Mỗi lần bấm trong 1 lệnh là 1 bước riêng của `Draft` (không để bước nào mở qua 1 lần `yield`), nên bấm hỏng 1
lần không mất các lần trước; lệnh xong thì `Runner` gộp tất cả thành 1 bước hoàn tác."""
from __future__ import annotations

import logging
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np
from ezdxf.entities import DXFEntity

from .. import sketch_geo as sk
from ..sketch_geo import SketchError, sub
from .document import Draft, DraftError
from .space import Space

LOG = logging.getLogger("jig2d3d")
ERRORS = (SketchError, DraftError)          # lỗi của người dùng: báo nguyên văn rồi hỏi lại
MAX_GHOST = 200                             # hình đang kéo có nhiều đường hơn mức này thì chỉ vẽ khung bao
YES_NO = ("C", "K")                         # Có / Không


class _Enter:
    def __repr__(self):
        return "ENTER"


ENTER = _Enter()                            # Enter mà không có default


class Finish(Exception):
    """Lệnh dừng ở đây, phần đã làm giữ lại."""


class Picked(NamedTuple):
    """Nét bấm trúng (None: bấm trượt) và chỗ bấm."""
    entity: DXFEntity | None
    point: tuple


@dataclass(frozen=True)
class Ask:
    """1 lời hỏi.

    preview(điểm) trả về mọi thứ phải vẽ tạm theo con trỏ, gồm cả dây chun: nét của `sketch_geo` ("L", "C", "A", "W") hoặc đường
    gấp khúc numpy (n, 2). Không bao giờ ném lỗi: chưa vẽ được thì danh sách rỗng."""
    kind: str                               # "point" | "number" | "text" | "pick" | "select" | "word"
    text: str                               # lời hỏi, chữ cố định để dịch được
    words: tuple[str, ...] = ()             # lựa chọn gõ được
    default: object = None                  # Enter lấy giá trị này
    base: tuple | None = None               # điểm gốc để gõ @dx,dy, gõ chiều dài, vẽ thẳng góc
    preview: Callable | None = None
    points: bool = False                    # hỏi số nhưng bấm điểm cũng được, lệnh tự đo ra số
    corner: bool = False                    # góc đối diện của 1 khung: có base nhưng không vẽ thẳng góc

    def __post_init__(self):
        if self.preview:
            object.__setattr__(self, "preview", _quiet(self.preview))


def _quiet(preview: Callable) -> Callable:
    def show(p) -> list:
        try:
            return preview(p)
        except ERRORS:                      # vd 2 điểm đang trùng nhau
            return []
        except Exception:                   # gọi mỗi lần rê chuột: lỗi không được làm hỏng khung vẽ
            LOG.exception("Không vẽ được hình xem trước")
            return []
    return show


# ---------------------------------------------------------------- sổ lệnh

@dataclass(frozen=True)
class Command:
    key: str
    aliases: tuple[str, ...]
    text: str                               # tên hiện trên nút và trong hoàn tác
    group: str
    run: Callable                           # run(ctx) -> generator
    merge: bool = True                      # False: lệnh đi lại trên danh sách hoàn tác, không gộp bước


REGISTRY: dict[str, Command] = {}


def command(key: str, *aliases: str, text: str, group: str, merge: bool = True):
    def register(fn):
        for name in (key, *aliases):
            if find(name):
                raise ValueError(f"Tên lệnh '{name}' đã có.")
        REGISTRY[key] = Command(key, aliases, text, group, fn, merge)
        return fn
    return register


def find(name: str) -> Command | None:
    name = name.strip().upper()
    return next((c for c in REGISTRY.values() if name in (c.key, *c.aliases)), None)


# ---------------------------------------------------------------- chạy lệnh

@dataclass
class Ctx:
    draft: Draft
    space: Space
    selection: list                         # nét chọn sẵn; lệnh dùng tới thì xoá trống tại chỗ
    last: dict                              # nhớ trong phiên: "fillet", "chamfer" (2 khoảng), "offset", "text_height"
    say: Callable[[str], None]
    zoom_all: Callable[[], None] | None = None                  # None: không có khung nhìn
    zoom_window: Callable[[tuple, tuple], None] | None = None

    def do(self, work: Callable, *args, **kw):
        """work(draft, …) trong 1 bước hoàn tác."""
        try:
            with self.draft.step("Lệnh"):
                return work(self.draft, *args, **kw)
        finally:
            self.space.sync()

    def attempt(self, done: list, work: Callable, *args, **kw) -> bool:
        """Như `do`, ghi mốc vào `done` để `take_back` lùi được. Không làm được thì báo và trả False."""
        mark = self.draft.mark()
        try:
            self.do(work, *args, **kw)
        except ERRORS as err:
            self.say(str(err))
            return False
        done.append(mark)
        return True

    def take_back(self, done: list) -> bool:
        """Lựa chọn U trong lệnh: lùi lần làm cuối cùng, không lùi quá lúc bắt đầu lệnh."""
        if not done:
            self.say("Không còn gì để lùi trong lệnh này.")
            return False
        if self.draft.mark() != done.pop():
            self.draft.undo()
            self.space.sync()
        return True


class Runner:
    def __init__(self, ctx: Ctx):
        self.ctx = ctx
        self.ask: Ask | None = None         # đang chờ gì; None = rảnh
        self._cmd: Command | None = None    # lệnh đang chạy, hoặc vừa chạy xong
        self._gen = None
        self._mark = None

    def start(self, name: str) -> None:
        self.cancel()
        cmd = find(name)
        if cmd is None:
            self.ctx.say(f"Không có lệnh '{name}'.")
            return
        self.ctx.space.sync()
        self._cmd, self._mark, self._gen = cmd, self.ctx.draft.mark(), cmd.run(self.ctx)
        self._go(None)

    def send(self, value) -> None:
        if self.ask is None:
            return
        try:
            value = _read(self.ask, value)
        except DraftError as err:
            self.ctx.say(str(err))
            return
        self._go(value)

    def cancel(self) -> None:
        if self._gen:
            self._gen.close()
            self._end()

    def repeat(self) -> None:
        if self._cmd:
            self.start(self._cmd.key)

    def _go(self, value):
        try:
            self.ask = self._gen.send(value)
            return
        except (StopIteration, Finish):
            pass
        except ERRORS as err:
            self.ctx.say(str(err))
        except Exception:
            LOG.exception("Lệnh %s bị lỗi", self._cmd.key)
            self.ctx.say(f"Lệnh {self._cmd.key} bị lỗi nên đã dừng. Bản vẽ vẫn dùng tiếp được.")
        self._end()

    def _end(self):
        self.ask = self._gen = None
        if self._cmd.merge:
            self.ctx.draft.merge(self._mark, self._cmd.text)


def _read(ask: Ask, value):
    """Giá trị gửi vào -> đúng dạng mà lời hỏi cần; không hợp thì DraftError."""
    if value is ENTER or isinstance(value, str) and not value:
        return ENTER if ask.default is None else ask.default
    if ask.kind == "text":
        if isinstance(value, str):
            return value
        raise DraftError("Hãy gõ chữ.")
    if isinstance(value, str):
        if value.upper() in ask.words:
            return value.upper()
        raise DraftError(f"Không có lựa chọn '{value}'.")
    if ask.kind == "pick":
        if not isinstance(value, Picked):
            raise DraftError("Hãy bấm vào 1 nét.")
        if value.entity is None:
            raise DraftError("Không trúng nét nào.")
        return value
    if ask.kind == "select":
        if isinstance(value, Picked) or not isinstance(value, (list, tuple, set)):
            raise DraftError("Hãy chọn nét.")
        return list(value) or ENTER
    if ask.kind == "point" or ask.kind == "number" and ask.points and isinstance(value, (tuple, list, np.ndarray)):
        got = _floats(value)
        if len(got) != 2:
            raise DraftError("Hãy bấm hoặc gõ 1 điểm.")
        return got
    got = _floats((value,)) if ask.kind == "number" else ()
    if not got:
        raise DraftError("Hãy gõ 1 số." if ask.kind == "number" else "Hãy gõ 1 trong các lựa chọn.")
    return got[0]


def _floats(values) -> tuple[float, ...]:
    """Các số hữu hạn; có giá trị không phải số thì rỗng."""
    try:
        out = tuple(float(v) for v in values)
    except (TypeError, ValueError):
        return ()
    return out if all(map(math.isfinite, out)) else ()


# ---------------------------------------------------------------- phần hỏi dùng chung, gọi bằng `yield from`

def need(ctx: Ctx, ask: Ask, use: Callable | None = None):
    """Hỏi tới khi use(giá trị) không báo lỗi -> kết quả của use. Gõ 1 lựa chọn thì trả chính chữ đó. Enter: dừng lệnh."""
    while True:
        got = yield ask
        if got is ENTER:
            raise Finish
        if use is None or isinstance(got, str) and got in ask.words:
            return got
        try:
            return use(got)
        except ERRORS as err:
            ctx.say(str(err))


def select(ctx: Ctx, text: str, use: Callable | None = None, *, fits: Callable | None = None, locked: bool = False):
    """Nét chọn sẵn, không có thì hỏi -> use(các nét) (không có use: chính các nét đó). fits(nét): loại nét lệnh dùng được.
    locked: lấy cả nét ở layer khoá. Nét bị bỏ qua thì báo số lượng."""
    es = _usable(ctx, ctx.selection, fits, locked)
    ctx.selection.clear()
    while True:
        if not es:
            got = yield from need(ctx, Ask("select", text))
            es = _usable(ctx, got, fits, locked)
            continue
        if use is None:
            return es
        try:
            return use(es)
        except ERRORS as err:
            ctx.say(str(err))
            es = []


def _usable(ctx: Ctx, es: Iterable, fits, locked: bool) -> list[DXFEntity]:
    es = [e for e in dict.fromkeys(es) if e.is_alive and e.dxf.owner is not None]      # owner None: đã ra khỏi bản vẽ
    kind = [e for e in es if fits is None or fits(e)]
    if len(kind) < len(es):
        ctx.say(f"Bỏ qua {len(es) - len(kind)} nét không dùng được cho lệnh này.")
    return kind if locked else unlocked(ctx, kind)


def unlocked(ctx: Ctx, es: list) -> list[DXFEntity]:
    """Bỏ nét ở layer khoá và báo số lượng."""
    free = [e for e in es if ctx.draft.editable(e)]
    if len(free) < len(es):
        ctx.say(f"Bỏ qua {len(es) - len(free)} nét ở layer đang khoá.")
    return free


def measured(ctx: Ctx, ask: Ask, measure: Callable, check: Callable = lambda v: None):
    """Số gõ vào, hoặc measure(a, b) của 2 điểm bấm. check(số) ném lỗi thì hỏi lại."""
    def use(a, b=None):
        v = measure(a, b) if b else a
        check(v)
        return v

    got = yield from need(ctx, ask, lambda v: v if isinstance(v, tuple) else use(v))
    if isinstance(got, tuple):
        got = yield from need(ctx, Ask("point", "Điểm thứ hai", base=got, preview=rubber(got)), lambda p: use(got, p))
    return got


def heading(a, b) -> float:
    """Góc (độ) của hướng a -> b."""
    return math.degrees(sk.angle(sk.unit(sub(b, a))))


def layer_name(ctx: Ctx, text: str, default: str | None = None):
    """Tên 1 layer, đúng như trong bảng layer; chưa có thì hỏi để tạo."""
    while True:
        name = yield from need(ctx, Ask("text", text, default=default))
        layers = ctx.draft.doc.layers
        if layers.has_entry(name):
            return layers.get(name).dxf.name
        ctx.say(f"Không có layer '{name}'.")
        if (yield Ask("word", "Tạo layer mới?", YES_NO, default="K")) == "C" and ctx.attempt([], Draft.add_layer, name):
            return name


# ---------------------------------------------------------------- hình xem trước

def rubber(a) -> Callable:
    """Dây chun từ a tới con trỏ."""
    return lambda p: [("L", a, p)]


def frame(a) -> Callable:
    """Khung chữ nhật từ góc a tới con trỏ."""
    return lambda p: [rectangle(a, p)]


def rectangle(a, b) -> tuple:
    return sk.curve(sk.rectangle(a, b), True)


def ghost(ctx: Ctx, es: list) -> Callable:
    """(ma trận 2×2, độ dời) -> hình các nét sau khi dời / xoay / lật. Nhiều đường quá thì chỉ còn khung bao từng nét, nhiều nét
    quá thì 1 khung cho tất cả."""
    shapes = [lines for lines in (ctx.space.outline(e.dxf.handle) for e in es) if lines]
    if sum(map(len, shapes)) > MAX_GHOST:
        boxes = [box(np.concatenate(lines)) for lines in shapes]
        lines = boxes if len(boxes) <= MAX_GHOST else [box(np.concatenate(boxes))]
    else:
        lines = [pts for some in shapes for pts in some]

    def show(m=((1, 0), (0, 1)), t=(0.0, 0.0)) -> list[np.ndarray]:
        turn = np.array(m, float).T
        return [pts @ turn + t for pts in lines]
    return show


def box(pts: np.ndarray) -> np.ndarray:
    """Khung bao khép kín của các điểm."""
    (x0, y0), (x1, y1) = pts.min(axis=0), pts.max(axis=0)
    return np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])


from . import cmds_draw, cmds_edit, cmds_info  # noqa: E402,F401  (ghi các lệnh vào REGISTRY; các file này cần mọi thứ ở trên)
