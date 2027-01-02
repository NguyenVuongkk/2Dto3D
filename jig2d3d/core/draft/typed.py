"""Đọc chữ gõ ở dòng lệnh: toạ độ, chiều dài, lựa chọn, tên lệnh.

Người dùng thường để Unikey (Telex) bật khi gõ lệnh, nên `EX` tới đây thành `Ẽ`, `AA` thành `Â`: tên lệnh và lựa chọn đều được
trả về các phím đã gõ trước khi so. Chữ nội dung (TEXT) giữ nguyên."""
from __future__ import annotations

import math
import re
import unicodedata

from .command import ENTER, REGISTRY, Ask, Command, find
from .document import DraftError

# dấu -> phím Telex. Dấu mũ, trăng, móc thuộc về chữ cái nên đứng trước dấu thanh.
MARKS = {"\u0306": "W", "\u031b": "W"}                          # ă; ơ, ư
TONES = {"\u0301": "S", "\u0300": "F", "\u0309": "R", "\u0303": "X", "\u0323": "J"}
CIRCUMFLEX = "\u0302"                                           # â, ê, ô: gõ lại chính chữ đó
EATEN = str.maketrans("", "", "SFRXJWZ")                        # phím Telex có thể nuốt làm dấu
MIN_NAME = 4                                                    # tên ngắn hơn thì không đoán

_NUMBER = re.compile(r"([+-]?)(?:(\d+)\+(\d+)/(\d+)|(\d+)/(\d+)|(\d+(?:\.\d*)?|\.\d+))", re.ASCII)
_POINT = re.compile(r"(@?)\s*([^@,;<\s]+)\s*(?:<\s*([^@,;<\s]+)|[,;]\s*([^@,;<\s]+)(?:\s*[,;]\s*([^@,;<\s]+))?)")

NOT_NUMBER = "Hãy gõ 1 số (dấu thập phân là dấu chấm)."
NOT_POINT = "Hãy gõ toạ độ x,y, @dx,dy hoặc chiều dài."


def untelex(s: str) -> str:
    """Các phím đã gõ khi Telex đổi chúng thành chữ có dấu, viết hoa: "Ẽ" -> "EX"."""
    out = []
    for ch in unicodedata.normalize("NFC", s).upper():
        base, *marks = unicodedata.normalize("NFD", ch)
        if base == "Đ":
            base = "DD"
        shape = "".join(base if m == CIRCUMFLEX else MARKS.get(m, "") for m in marks)
        out.append(base + shape + "".join(TONES.get(m, "") for m in marks))
    return "".join(out)


def _squeeze(name: str) -> str:
    """Bỏ các phím dấu, gộp chữ lặp: phần còn lại của tên khi gõ qua Telex."""
    return re.sub(r"(.)\1+", r"\1", name.translate(EATEN))


def find_typed(name: str) -> Command | None:
    """Lệnh ứng với tên vừa gõ, kể cả khi Unikey đang bật; không rõ là lệnh nào thì None."""
    typed = untelex(name.strip())
    cmd = find(name) or find(typed)
    if cmd:
        return cmd
    # tên dài có thể mất hẳn vài phím (ERASE thành "ÉAE"): so phần còn lại, chỉ nhận khi đúng 1 lệnh khớp
    key = _squeeze(typed)
    close = [c for c in REGISTRY.values() if len(c.key) >= MIN_NAME and _squeeze(c.key) == key]
    return close[0] if len(close) == 1 else None


def ortho(base, p) -> tuple[float, float]:
    """Điểm thẳng ngang hoặc thẳng đứng với base gần p nhất (bằng nhau thì lấy ngang)."""
    if abs(p[0] - base[0]) >= abs(p[1] - base[1]):
        return float(p[0]), float(base[1])
    return float(base[0]), float(p[1])


_ortho = ortho                                                  # trong `parse`, tên `ortho` là cờ bật vẽ thẳng góc


def parse(text: str, ask: Ask, cursor=None, ortho=False) -> object:
    """Giá trị cho `Runner.send` từ chữ gõ ở lời hỏi `ask`; không đọc được thì DraftError.

    cursor: chỗ con trỏ, cho hướng khi chỉ gõ chiều dài."""
    empty = ENTER if ask.default is None else ask.default
    if ask.kind == "text":
        return text if text else empty
    s = text.strip()
    if not s:
        return empty
    word = untelex(s)
    if word in ask.words:
        return word
    if ask.kind == "word":
        raise DraftError(f"Hãy gõ 1 trong: {', '.join(ask.words)}.")
    if ask.kind in ("pick", "select"):
        raise DraftError("Hãy bấm vào nét để chọn.")
    if ask.kind == "number":
        point = _point(s, ask.base) if ask.points else None
        if point:
            return point
        value = _number(s)
        if value is None:
            raise DraftError(NOT_NUMBER)
        return value
    point = _point(s, ask.base)
    if point:
        return point
    length = _number(s)
    if length is None:
        raise DraftError(NOT_POINT)
    return _along(length, ask, cursor, ortho)


def _number(s: str) -> float | None:
    """Số thập phân hoặc phân số "1/2", "3+1/2" (dấu trừ áp cho cả hỗn số). Không phải số hữu hạn thì None."""
    m = _NUMBER.fullmatch(s)
    if not m:
        return None
    sign, whole, top, bottom, num, den, plain = m.groups()
    try:
        if plain:
            value = float(plain)
        else:
            value = float(whole or 0) + float(top or num) / float(bottom or den)
    except ZeroDivisionError:
        return None
    if not math.isfinite(value):
        return None
    return -value if sign == "-" else value


def _point(s: str, base) -> tuple[float, float] | None:
    """"x,y[,z]", "d<góc", có @ thì tính từ base. Không có dạng toạ độ thì None."""
    m = _POINT.fullmatch(s)
    if not m:
        return None
    at, first, angle, second, z = m.groups()
    values = [_number(v) for v in (first, angle or second, z) if v is not None]
    if None in values:
        raise DraftError(NOT_POINT)
    if at and base is None:
        raise DraftError("Chưa có điểm gốc nên chưa gõ @ được.")
    x, y = values[:2]
    if angle is not None:
        x, y = x * math.cos(math.radians(y)), x * math.sin(math.radians(y))
    if at:
        x, y = base[0] + x, base[1] + y
    return _finite(x, y)


def _along(length: float, ask: Ask, cursor, square: bool) -> tuple[float, float]:
    """Điểm cách base 1 đoạn `length` theo hướng con trỏ."""
    if ask.corner:
        raise DraftError("Góc đối diện của khung: hãy gõ @dx,dy hoặc toạ độ x,y.")
    base = ask.base
    if base is None:
        raise DraftError("Hãy gõ toạ độ x,y.")
    if cursor is not None:
        to = _ortho(base, cursor) if square else cursor
        dx, dy = to[0] - base[0], to[1] - base[1]
        size = math.hypot(dx, dy)
        if size > 0:
            return _finite(base[0] + dx / size * length, base[1] + dy / size * length)
    raise DraftError("Hãy rê chuột về hướng cần đi rồi gõ chiều dài.")


def _finite(x: float, y: float) -> tuple[float, float]:
    if not (math.isfinite(x) and math.isfinite(y)):
        raise DraftError("Số lớn quá.")
    return float(x), float(y)
