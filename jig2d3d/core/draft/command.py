"""Bộ chạy lệnh của Thiết kế 2D.

Mỗi lệnh là 1 generator: `yield Ask(...)` để hỏi, nhận lại điểm / số / nét đã chọn. Khung vẽ, dòng lệnh, test và lisp đều chạy
lệnh qua `Runner`. Mỗi lần bấm trong 1 lệnh là 1 bước riêng của `Draft` (không để bước nào mở qua 1 lần `yield`), nên bấm hỏng 1
lần không mất các lần trước; lệnh xong thì `Runner` gộp tất cả thành 1 bước hoàn tác."""
from __future__ import annotations

import logging
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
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

class Clipboard:
    """Nét đã chép (`clip.Clip`), mọi bản vẽ đang mở dùng chung 1 cái."""
    clip = None


@dataclass
class Ctx:
    draft: Draft
    space: Space
    selection: list                         # nét chọn sẵn; lệnh dùng tới thì xoá trống tại chỗ
    last: dict                              # nhớ trong phiên: "fillet", "chamfer" (2 khoảng), "offset", "text_height"
    say: Callable[[str], None]
    zoom_all: Callable[[], None] | None = None                  # None: không có khung nhìn
    zoom_window: Callable[[tuple, tuple], None] | None = None
    clipboard: Clipboard = field(default_factory=Clipboard)
    plot: Callable[[list, tuple | None], bool] | None = None     # plot(nét chọn sẵn, vùng) mở hộp thoại in -> cần bấm chọn vùng in

    title: str = field(default="Sửa", init=False)                # tên các bước hoàn tác, Runner đặt theo lệnh
    own: list = field(default_factory=list, init=False)          # (mốc trước, mốc sau) từng bước lệnh đang chạy đã làm
    held: list = field(default_factory=list, init=False)         # nét đã chọn hoặc bấm, lệnh còn dùng ở các lần hỏi sau

    def do(self, work: Callable, *args, **kw):
        """work(draft, …) trong 1 bước hoàn tác."""
        before = self.draft.mark()
        try:
            with self.draft.step(self.title):
                got = work(self.draft, *args, **kw)
        finally:
            self.space.sync()
        after = self.draft.mark()
        if after != before:
            self.own.append((before, after))
        return got

    def attempt(self, work: Callable, *args, **kw) -> bool:
        """Như `do`, nhưng không làm được thì báo và trả False."""
        try:
            self.do(work, *args, **kw)
        except ERRORS as err:
            self.say(str(err))
            return False
        return True

    def take_back(self) -> bool:
        """Lựa chọn U trong lệnh: bỏ hẳn bước cuối cùng của lệnh. Bước cuối của bản vẽ không phải của lệnh thì không lùi."""
        if not self.own:
            self.say("Không còn gì để lùi trong lệnh này.")
            return False
        if self.draft.mark() != self.own[-1][1]:
            self.say("Bản vẽ vừa có thay đổi khác (vd bật tắt layer), không lùi qua đó được.")
            return False
        self.own.pop()
        self.draft.drop()
        self.space.sync()
        return True


class Runner:
    """Chạy 1 lệnh: `start`, rồi `send` giá trị cho từng lời hỏi.

    Giao diện muốn hoàn tác lúc lệnh đang chạy thì gọi `cancel` rồi `start("UNDO")`. Gọi thẳng `draft.undo()` mà làm mất bước
    của lệnh đang chạy, hoặc nét lệnh đang giữ bị mất hay bị ẩn, thì lần `send` sau lệnh tự dừng và báo."""

    def __init__(self, ctx: Ctx):
        self.ctx = ctx
        self.ask: Ask | None = None         # đang chờ gì; None = rảnh
        self._cmd: Command | None = None    # lệnh đang chạy, hoặc vừa chạy xong
        self._gen = None

    @property
    def running(self) -> Command | None:
        """Lệnh đang chờ trả lời; rảnh thì None."""
        return self._cmd if self._gen else None

    def start(self, name: str) -> None:
        self.cancel()
        cmd = find(name)
        if cmd is None:
            self.ctx.say(f"Không có lệnh '{name}'.")
            return
        ctx = self.ctx
        ctx.space.sync()
        ctx.title, ctx.own, ctx.held = cmd.text, [], []
        self._cmd, self._gen = cmd, cmd.run(ctx)
        self._go(None)

    def send(self, value) -> None:
        if self.ask is None:
            return
        self.ctx.space.sync()
        broken = self._broken()
        if broken:
            self.ctx.say(broken)
            self.cancel()
            return
        try:
            value = _read(self.ctx, self.ask, value)
        except DraftError as err:
            self.ctx.say(str(err))
            return
        self._go(value)

    def _broken(self) -> str | None:
        """Lý do lệnh không chạy tiếp được vì bản vẽ bị đổi từ bên ngoài."""
        ctx = self.ctx
        if ctx.own and not ctx.draft.reached(ctx.own[-1][1]):
            return "Phần lệnh này vừa làm đã bị hoàn tác từ bên ngoài, lệnh dừng ở đây."
        if not all(e in ctx.draft and ctx.space.is_shown(e) for e in ctx.held):
            return "Nét đã chọn không còn trong bản vẽ hoặc vừa bị ẩn, lệnh dừng ở đây."
        return None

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
        own = self.ctx.own
        if self._cmd.merge and own:
            self.ctx.draft.merge(own[0][0], self._cmd.text, [after for _, after in own])


def _read(ctx: Ctx, ask: Ask, value):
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
        if value.entity not in ctx.draft:
            raise DraftError("Nét này không còn trong bản vẽ.")
        if not ctx.space.is_shown(value.entity):
            raise DraftError("Nét này đang ẩn.")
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
    es = usable(ctx, ctx.selection, fits, locked)
    ctx.selection.clear()
    while True:
        if not es:
            got = yield from need(ctx, Ask("select", text))
            es = usable(ctx, got, fits, locked)
            continue
        if use is None:
            ctx.held = es
            return es
        try:
            return use(es)
        except ERRORS as err:
            ctx.say(str(err))
            es = []


def usable(ctx: Ctx, es: Iterable, fits: Callable | None = None, locked: bool = False) -> list[DXFEntity]:
    """Bỏ nét không còn trong bản vẽ, nét đang ẩn, nét sai loại, nét ở layer khoá (trừ khi `locked`) và báo số lượng."""
    es = _keep(ctx, list(dict.fromkeys(es)), lambda e: e in ctx.draft, "không còn trong bản vẽ")
    es = _keep(ctx, es, ctx.space.is_shown, "đang ẩn")
    if fits:
        es = _keep(ctx, es, fits, "không dùng được cho lệnh này")
    return es if locked else _keep(ctx, es, ctx.draft.editable, "ở layer đang khoá")


def _keep(ctx: Ctx, es: list, good: Callable, why: str) -> list:
    out = [e for e in es if good(e)]
    if len(out) < len(es):
        ctx.say(f"Bỏ qua {len(es) - len(out)} nét {why}.")
    return out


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
    def clean(name: str) -> str:
        if not name.strip():
            raise DraftError("Hãy gõ tên layer.")
        return name.strip()

    while True:
        name = yield from need(ctx, Ask("text", text, default=default), clean)
        found = ctx.draft.find_layer(name)
        if found:
            return found
        ctx.say(f"Không có layer '{name}'.")
        if (yield Ask("word", "Tạo layer mới?", YES_NO, default="K")) == "C" and ctx.attempt(Draft.add_layer, name):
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
    return moving([ctx.space.outline(e.dxf.handle) for e in es])


def moving(shapes: list[list[np.ndarray]]) -> Callable:
    """Như `ghost`, từ các đường gấp khúc của từng nét."""
    shapes = [lines for lines in shapes if lines]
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


from . import clip, cmds_draw, cmds_edit, cmds_info  # noqa: E402,F401  (ghi các lệnh vào REGISTRY; các file này cần mọi thứ ở trên)
