"""Ràng buộc và kích thước của sketch kiểu SolidWorks: dữ liệu, bộ giải, đo và bố trí kích thước. Không phụ thuộc Qt.

`Rule(kind, at, value, pos, driven)`; mỗi phần tử của `at` là 1 Ref (số thứ tự nét, phần): '' cả nét, 's' / 'e' đầu / cuối, 'c' tâm;
(-1, 'o') gốc, (-1, 'u') / (-1, 'v') trục ngang / dọc. Riêng 'ANG' dùng phần 'r' cho đường tính theo chiều ngược (cuối -> đầu), nhờ
vậy phân biệt được góc nhọn với góc bù. Giá trị kích thước luôn dương, nằm về phía nào thì theo hình đang vẽ.

Bộ giải (`solve`): ẩn số là các điểm (đầu nét chạm nhau là 1 điểm), tâm và bán kính. Xếp các phương trình theo thứ tự ưu tiên –
ràng buộc cứng, chỗ đang kéo, rồi các điều muốn giữ (ngang / dọc, tiếp tuyến, bán kính, hướng, chỗ cũ) – và nhận lần lượt phương trình
nào còn độc lập (khử Gauss trên hàng thưa) cho tới khi đủ số ẩn. Nhờ vậy phần không liên quan đứng yên tuyệt đối thay vì mỗi thứ xê
dịch một ít như bình phương tối thiểu. Hệ vuông có được giải bằng Newton; không hội tụ thì đi dần từng nấc, rồi tới
Levenberg–Marquardt; chỗ dừng mà vẫn còn sai số chính là các ràng buộc mâu thuẫn nhau.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field, replace
from functools import lru_cache

import numpy as np

from . import sketch_geo as sk
from .sketch_geo import TAU, SketchError, dist

RELATIONS = ("H", "V", "COIN", "PAR", "PERP", "TAN", "EQ", "CONC", "COLL", "MID", "SYM", "FIX")
DIMS = frozenset(("DIST", "DX", "DY", "DIA", "RAD", "ANG"))
ORIGIN, U, V = (-1, "o"), (-1, "u"), (-1, "v")
STICK = 1e-4                    # 2 đầu nét gần hơn mức này là dính nhau
OK = 1e-7                       # sai số còn lại dưới mức này là thoả ràng buộc
HARD, SOFT, FIRM = 1e-6, 1e-3, 0.1         # hệ số lớn nhất sau khi khử nhỏ hơn mức này thì coi là phụ thuộc (hàng cứng, hàng muốn
                                # giữ, hàng giữ vị trí: gần phụ thuộc mà cố giữ thì chỗ khác phải dời rất xa)
TINY = 1e-3                     # nét ngắn hơn / cung nhỏ hơn mức này coi như biến mất
PUSH, DRIFT = 3, 4
WAYS = (0, PUSH, DRIFT, 1, 2)          # các cách giữ hình, thử lần lượt (`_Job.soft`)
ONE, STEP = -1, -2              # 2 cột hằng số khi giải: phần cố định, phần nhân với nấc t

CLASH = "Ràng buộc này mâu thuẫn với các ràng buộc đã có."
FLIP = "Kích thước này làm nét bị lật ngược hoặc biến mất."


@dataclass(frozen=True)
class Rule:
    """1 quan hệ hoặc 1 kích thước. pos: chỗ đặt chữ (toạ độ sketch); driven: chỉ hiện số đo, không điều khiển hình."""
    kind: str
    at: tuple
    value: float | None = None
    pos: tuple | None = None
    driven: bool = False


@dataclass
class Layout:
    """Hình vẽ của 1 kích thước. arrows: (đỉnh, hướng mũi tên chỉ tới); angle: độ nghiêng của chữ."""
    lines: list = field(default_factory=list)
    arcs: list = field(default_factory=list)
    arrows: list = field(default_factory=list)
    text: tuple = (0.0, 0.0)
    angle: float = 0.0
    label: str = ""


# ------------------------------------------------------------------ ghi / đọc file
def to_plain(rules) -> list:
    return [{"kind": r.kind, "at": [list(a) for a in r.at], "value": r.value, "pos": None if r.pos is None else list(r.pos),
             "driven": r.driven} for r in rules]


def from_plain(data) -> tuple:
    def number(x):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            raise ValueError(x)
        return float(x)

    out = []
    try:
        for d in data:
            at = tuple((i, part) for i, part in d["at"])
            ok = all(isinstance(i, int) and not isinstance(i, bool) and
                     (part in ("o", "u", "v") if i == -1 else i >= 0 and part in ("", "s", "e", "c", "r")) for i, part in at)
            if not at or not ok or d["kind"] not in (*RELATIONS, *DIMS):
                raise ValueError(d)
            value, pos = d.get("value"), d.get("pos")
            if d["kind"] in DIMS or value is not None:
                value = number(value)
            if pos is not None:
                x, y = pos
                pos = (number(x), number(y))
            out.append(Rule(d["kind"], at, value, pos, bool(d.get("driven", False))))
    except (TypeError, ValueError, KeyError, AttributeError) as e:
        raise SketchError("File thiết kế bị hỏng hoặc không đúng định dạng.") from e
    return tuple(out)


# ------------------------------------------------------------------ các phương trình: X -> (sai số, [(ẩn, đạo hàm), …])
def _vec(X, a, b):
    dx, dy = X[b] - X[a], X[b + 1] - X[a + 1]
    n = math.hypot(dx, dy)
    return (dx / n, dy / n, n) if n > 1e-12 else (1.0, 0.0, n)


def _linear(terms, value):
    def f(X):
        return sum(X[k] * c for k, c in terms) - value, terms
    return f


def _length(p, q, value):
    def f(X):
        ux, uy, n = _vec(X, p, q)
        return n - value, ((p, -ux), (p + 1, -uy), (q, ux), (q + 1, uy))
    f.gap = p, q, (), value
    return f


def _same_length(p, q, a, b):
    def f(X):
        ux, uy, n = _vec(X, p, q)
        vx, vy, m = _vec(X, a, b)
        return n - m, ((p, -ux), (p + 1, -uy), (q, ux), (q + 1, uy), (a, vx), (a + 1, vy), (b, -vx), (b + 1, -vy))
    return f


def _off_line(p, a, b, value, r=None, s=1.0):
    """s × khoảng cách có dấu từ p tới đường a->b, trừ value (và trừ bán kính r nếu có)."""
    def f(X):
        ux, uy, n = _vec(X, a, b)
        wx, wy = X[p] - X[a], X[p + 1] - X[a + 1]
        t = (wx * ux + wy * uy) / max(n, 1e-9)
        nx, ny = -uy * s, ux * s
        g = [(p, nx), (p + 1, ny), (a, (t - 1) * nx), (a + 1, (t - 1) * ny), (b, -t * nx), (b + 1, -t * ny)]
        if r is not None:
            g.append((r, -1.0))
        return wx * nx + wy * ny - value - (X[r] if r is not None else 0.0), g
    return f


def _round_gap(p, q, r1, s1, r2=None, s2=0.0):
    """|q - p| - s1·r1 - s2·r2"""
    def f(X):
        ux, uy, n = _vec(X, p, q)
        g = [(p, -ux), (p + 1, -uy), (q, ux), (q + 1, uy), (r1, -s1)]
        if r2 is not None:
            g.append((r2, -s2))
        return n - s1 * X[r1] - (s2 * X[r2] if r2 is not None else 0.0), g
    f.gap = p, q, ((r1, -s1),) if r2 is None else ((r1, -s1), (r2, -s2)), 0.0
    return f


def _through(c, r, at):
    """Đường tròn đi qua điểm cố định `at`."""
    def f(X):
        dx, dy = X[c] - at[0], X[c + 1] - at[1]
        n = max(math.hypot(dx, dy), 1e-12)
        return n - X[r], ((c, dx / n), (c + 1, dy / n), (r, -1.0))
    return f


def _bulge(p, q, c, k):
    """Giữ góc quét: tâm cách dây cung p->q một đoạn k × chiều dài dây."""
    side, size = _off_line(c, p, q, 0.0), _length(p, q, 0.0)

    def f(X):
        (r, x), (n, y) = side(X), size(X)
        return r - k * n, [*x, *((v, -k * w) for v, w in y)]
    return f


def _turn(a, b, c, d, value, scale):
    """Góc quay từ a->b sang c->d bằng value (radian), nhân scale để sai số ra cỡ mm."""
    def f(X):
        ux, uy, n = _vec(X, a, b)
        vx, vy, m = _vec(X, c, d)
        res = (math.atan2(ux * vy - uy * vx, ux * vx + uy * vy) - value + math.pi) % TAU - math.pi
        n, m = scale / max(n, 1e-9), scale / max(m, 1e-9)
        return res * scale, ((a, -uy * n), (a + 1, ux * n), (b, uy * n), (b + 1, -ux * n),
                             (c, vy * m), (c + 1, -vx * m), (d, -vy * m), (d + 1, vx * m))
    f.turn = (a, b), (c, d), value
    return f


def _straighten(row, el, X):
    """Phương trình cong trở thành thẳng khi 1 phương đã bị khoá (đường ngang / dọc, cung tiếp tuyến với chúng): bản vẽ jig hầu hết
    là vậy nên đổi được thì hệ còn lại rất nhỏ. Trả về (các hệ số, giá trị) hoặc None."""
    def flat(p, q):
        """0: p, q cùng x; 1: cùng y; None: chưa chắc."""
        for o in (0, 1):
            if abs(X[p + o] - X[q + o]) < 1e-12 and all(abs(c) < 1e-12 for c in el.reduce(((q + o, 1.0), (p + o, -1.0))).values()):
                return o
        return None

    if gap := getattr(row.fn, "gap", None):
        p, q, rest, value = gap
        o = flat(p, q)
        if o is None or abs(X[q + 1 - o] - X[p + 1 - o]) < 1e-9:
            return None
        s = 1.0 if X[q + 1 - o] > X[p + 1 - o] else -1.0
        return ((q + 1 - o, s), (p + 1 - o, -s), *rest), value
    if turn := getattr(row.fn, "turn", None):
        a, b, value = turn
        square = abs(math.cos(value)) < 1e-12
        if not square and abs(math.sin(value)) > 1e-12:
            return None
        for one, two in ((a, b), (b, a)):
            o = flat(*one)
            if o is not None:
                o = 1 - o if square else o
                return ((two[1] + o, 1.0), (two[0] + o, -1.0)), 0.0
    return None


class _Row:
    __slots__ = ("fn", "linear", "rule", "var", "value", "weight")

    def __init__(self, fn, linear=False, rule=None):
        self.fn, self.linear, self.rule, self.var, self.weight = fn, linear, rule, None, 1.0


class _Keep(_Row):
    """Giữ 1 ẩn ở giá trị cho trước."""
    __slots__ = ()

    def __init__(self, var, value, rule=None):
        self.var, self.value, self.linear, self.rule, self.weight = var, value, True, rule, 1.0
        self.fn = None

    def at(self, X):
        return X[self.var] - self.value, ((self.var, 1.0),)


def _eval(row, X):
    return row.fn(X) if row.var is None else row.at(X)


class _Elim:
    """Khử Gauss–Jordan trên hàng thưa: đã nhận hàng nào thì ẩn trục của nó viết theo các ẩn còn tự do."""

    def __init__(self):
        self.expr: dict[int, dict] = {}
        self.users: dict[int, set] = {}

    def reduce(self, terms) -> dict:
        out: dict = {}
        expr = self.expr
        for k, c in terms:
            e = expr.get(k)
            if e is None:
                out[k] = out.get(k, 0.0) + c
            else:
                for j, a in e.items():
                    out[j] = out.get(j, 0.0) + c * a
        return out

    def take(self, row: dict, tol: float) -> bool:
        """Nhận hàng đã khử nếu còn độc lập."""
        best, pivot = tol, None
        for k, c in row.items():
            if k >= 0 and abs(c) > best:
                best, pivot = abs(c), k
        if pivot is None:
            return False
        s = -1.0 / row[pivot]
        e = {k: c * s for k, c in row.items() if k != pivot and abs(c) > 1e-13}
        for u in self.users.pop(pivot, ()):
            x = self.expr[u]
            c = x.pop(pivot)
            for k, a in e.items():
                v = x.get(k, 0.0) + c * a
                if abs(v) > 1e-13:
                    if k not in x and k >= 0:
                        self.users.setdefault(k, set()).add(u)
                    x[k] = v
                elif k in x:
                    del x[k]
                    if k >= 0:
                        self.users[k].discard(u)
        self.expr[pivot] = e
        for k in e:
            if k >= 0:
                self.users.setdefault(k, set()).add(pivot)
        return True


# ------------------------------------------------------------------ hình -> ẩn số
AXES = (0.0, 0.0, 1.0, 0.0, 0.0, 1.0)            # ẩn 0..5 là hằng số: gốc, 1 điểm trên trục ngang, 1 điểm trên trục dọc


class _Geo:
    """Ẩn số của 1 bộ nét. ends[i] = (đầu, cuối), mid[i] = tâm, rad[i] = bán kính (chỉ số trong X)."""

    def __init__(self, curves):
        self.curves = curves
        X = list(AXES)
        self.ends, self.mid, self.rad = [], [], []
        grid: dict = {}
        self.touch: dict[int, list] = {}                   # điểm -> [(nét, đầu nào)]

        def node(p):
            gx, gy = math.floor(p[0] / STICK), math.floor(p[1] / STICK)
            for x in (gx, gx - 1, gx + 1):
                for y in (gy, gy - 1, gy + 1):
                    for k in grid.get((x, y), ()):
                        if math.hypot(X[k] - p[0], X[k + 1] - p[1]) <= STICK:
                            return k
            X.extend(p)
            grid.setdefault((gx, gy), []).append(len(X) - 2)
            return len(X) - 2

        for i, c in enumerate(curves):
            if c[0] == "C":
                self.ends.append(None)
            else:
                pts = (c[1], c[2]) if c[0] == "L" else (sk.at(c, 0), sk.at(c, 1))
                e = tuple(node(p) for p in pts)
                self.ends.append(e)
                for k in (0, 1):
                    self.touch.setdefault(e[k], []).append((i, k))
            if c[0] == "L":
                self.mid.append(None)
                self.rad.append(None)
            else:
                self.mid.append(len(X))
                self.rad.append(len(X) + 2)
                X += [c[1][0], c[1][1], c[2]]
        self.X = X
        self.comp = [-1] * len(curves)                      # cụm nét nối nhau
        self.groups: list[list[int]] = []
        for i in range(len(curves)):
            if self.comp[i] < 0:
                todo, g = [i], []
                self.comp[i] = len(self.groups)
                while todo:
                    j = todo.pop()
                    g.append(j)
                    for p in self.ends[j] or ():
                        for k, _ in self.touch[p]:
                            if self.comp[k] < 0:
                                self.comp[k] = self.comp[i]
                                todo.append(k)
                self.groups.append(sorted(g))

    # --- đọc Ref
    def kind(self, ref) -> str:
        """'P' điểm, 'L' đường thẳng, 'R' đường tròn / cung."""
        i, part = ref
        if i == -1:
            return "P" if part == "o" else "L"
        if not 0 <= i < len(self.curves):
            raise SketchError("Nét của ràng buộc này không còn.")
        c = self.curves[i][0]
        if part in ("", "r"):
            return "L" if c == "L" else "R"
        if part not in ("s", "e", "c") or c == ("L" if part == "c" else "C"):
            raise SketchError("Nét của ràng buộc này không còn.")
        return "P"

    def point(self, ref) -> int:
        """Điểm của Ref; cả đường tròn / cung thì lấy tâm."""
        i, part = ref
        if i == -1:
            return 0
        return self.mid[i] if self.curves[i][0] != "L" and part in ("", "c") else self.ends[i][part == "e"]

    def line(self, ref) -> tuple:
        i, part = ref
        if i == -1:
            return (0, 2) if part == "u" else (0, 4)
        return self.ends[i][::-1] if part == "r" else self.ends[i]

    def vars(self, i) -> list:
        out = [v for p in self.ends[i] or () for v in (p, p + 1)]
        return out if self.mid[i] is None else out + [self.mid[i], self.mid[i] + 1, self.rad[i]]

    def inner(self, i) -> list:
        """2 đầu cung nằm trên đường tròn của nó."""
        if self.curves[i][0] != "A":
            return []
        return [_Row(_round_gap(self.mid[i], p, self.rad[i], 1.0)) for p in dict.fromkeys(self.ends[i])]


@lru_cache(maxsize=8)
def _geo(curves: tuple) -> _Geo:
    return _Geo(curves)


def _tuples(curves) -> tuple:
    return curves if isinstance(curves, tuple) else tuple(curves)


def _near(angle, *targets):
    return min(targets, key=lambda t: abs((angle - t + math.pi) % TAU - math.pi))


def _between(X, a, b, c, d):
    """Góc quay từ a->b sang c->d."""
    ux, uy, _ = _vec(X, a, b)
    vx, vy, _ = _vec(X, c, d)
    return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)


def _angle_scale(X, a, b, c, d):
    return max(min(_vec(X, a, b)[2], _vec(X, c, d)[2]), 1e-3)


def _direct(X, a, b, c, d, *targets):
    """Phương trình đưa góc giữa a->b và c->d về giá trị gần nhất trong targets."""
    return _turn(a, b, c, d, _near(_between(X, a, b, c, d), *targets), _angle_scale(X, a, b, c, d))


def _ordered(g: _Geo, at) -> tuple:
    """Điểm đứng trước, đường / cung đứng sau."""
    return tuple(sorted(at, key=lambda r: g.kind(r) != "P"))


def _equations(g: _Geo, X, rule: Rule, job=None) -> list:
    """Các phương trình của 1 ràng buộc: [(hàm, tuyến tính?)]. job: để biết các điểm bị buộc trùng nhau / nằm trên đường tròn."""
    k, at, v = rule.kind, rule.at, rule.value
    kinds = [g.kind(r) for r in at]
    HALF = math.pi / 2
    wrong = SketchError("Ràng buộc không hợp với các nét đã chọn.")

    def equal(p, q):
        return [(_linear(((p, 1.0), (q, -1.0)), 0.0), True), (_linear(((p + 1, 1.0), (q + 1, -1.0)), 0.0), True)]

    if k in DIMS:
        if v is None or not math.isfinite(v) or v < 0 or (v < 1e-6 and k in ("DIA", "RAD")):
            raise SketchError("Kích thước phải lớn hơn 0.")
    if k in ("DIA", "RAD") and kinds == ["R"]:
        return [(_linear(((g.rad[at[0][0]], 1.0),), v / 2 if k == "DIA" else v), True)]
    if k in ("DIST", "DX", "DY"):
        if kinds == ["L"] and at[0][0] >= 0:
            p, q = g.line(at[0])
        elif len(at) == 2 and "L" not in kinds:
            p, q = g.point(at[0]), g.point(at[1])
        elif len(at) == 2 and k == "DIST":
            if kinds == ["L", "L"]:
                (a, b), (c, d) = g.line(at[0]), g.line(at[1])
                if at[0][0] < 0 and at[1][0] < 0:
                    raise wrong
                if at[1][0] < 0:                                    # trục toạ độ luôn làm đường gốc
                    a, b, c, d = c, d, a, b
                s = 1.0 if _off_line(c, a, b, 0.0)(X)[0] + _off_line(d, a, b, 0.0)(X)[0] >= 0 else -1.0
                return [(_direct(X, a, b, c, d, 0.0, math.pi), False), (_off_line(c, a, b, v, s=s), False)]
            pt, ln = _ordered(g, at) if "P" in kinds else sorted(at, key=lambda r: g.kind(r) != "R")
            a, b = g.line(ln)
            p = g.point(pt)
            return [(_off_line(p, a, b, v, s=1.0 if _off_line(p, a, b, 0.0)(X)[0] >= 0 else -1.0), False)]
        else:
            raise wrong
        if p == q:
            raise wrong
        if k == "DIST":
            if v < 1e-6:
                raise SketchError("Kích thước phải lớn hơn 0.")
            return [(_length(p, q, v), False)]
        o = k == "DY"
        s = 1.0 if X[q + o] - X[p + o] >= -1e-9 else -1.0
        return [(_linear(((q + o, s), (p + o, -s)), v), True)]
    if k == "ANG" and kinds == ["L", "L"]:
        a, b, c, d = *g.line(at[0]), *g.line(at[1])
        now, want = _between(X, a, b, c, d), math.radians(v)
        return [(_turn(a, b, c, d, want if now >= 0 else -want, _angle_scale(X, a, b, c, d)), False)]
    if k in "HV":
        o = 1 if k == "H" else 0
        if kinds == ["L"] and at[0][0] >= 0:
            p, q = g.line(at[0])
        elif kinds == ["P", "P"]:
            p, q = g.point(at[0]), g.point(at[1])
        else:
            raise wrong
        return [(_linear(((q + o, 1.0), (p + o, -1.0)), 0.0), True)]
    if k == "COIN" and len(at) == 2 and "P" in kinds:
        p, o = _ordered(g, at)
        p = g.point(p)
        kind = g.kind(o)
        if kind == "P":
            return equal(p, g.point(o))
        if o in (U, V):
            return [(_linear(((p + (o == U), 1.0),), 0.0), True)]
        if kind == "L":
            return [(_off_line(p, *g.line(o), 0.0), False)]
        return [(_round_gap(g.mid[o[0]], p, g.rad[o[0]], 1.0), False)]
    if k == "CONC" and len(at) == 2 and "L" not in kinds:
        return equal(g.point(at[0]), g.point(at[1]))
    if k in ("PAR", "PERP") and kinds == ["L", "L"]:
        a, b, c, d = *g.line(at[0]), *g.line(at[1])
        return [(_direct(X, a, b, c, d, *((0.0, math.pi) if k == "PAR" else (HALF, -HALF))), False)]
    if k == "COLL" and kinds == ["L", "L"]:
        a, b = at if at[1][0] >= 0 else at[::-1]
        return [(_off_line(p, *g.line(a), 0.0), False) for p in g.line(b)]
    if k == "EQ" and kinds == ["R", "R"]:
        return [(_linear(((g.rad[at[0][0]], 1.0), (g.rad[at[1][0]], -1.0)), 0.0), True)]
    if k == "EQ" and kinds == ["L", "L"] and min(at)[0] >= 0:
        return [(_same_length(*g.line(at[0]), *g.line(at[1])), False)]
    if k == "TAN" and len(at) == 2 and "R" in kinds and "P" not in kinds:
        a, b = sorted(at, key=lambda r: g.kind(r) != "L")
        c, r = g.mid[b[0]], g.rad[b[0]]

        def joint_of(pts, i):
            """Điểm trong pts là chỗ tiếp xúc với đường tròn / cung i: khi đó phải buộc theo góc, buộc theo khoảng cách thì suy biến."""
            for e in pts:
                for t in g.ends[i] or ():
                    if t == e or (job and job.same(t, e)):
                        return t
                if job and (job._root(e), i) in job.on:
                    return e
            return None

        if g.kind(a) == "L":
            p, q = g.line(a)
            joint = joint_of((p, q), b[0]) if a[0] >= 0 else None
            if joint is not None:
                return [(_direct(X, c, joint, p, q, HALF, -HALF), False)]
            return [(_off_line(c, p, q, 0.0, r, 1.0 if _off_line(c, p, q, 0.0)(X)[0] >= 0 else -1.0), False)]
        c2, r2 = g.mid[a[0]], g.rad[a[0]]
        joint = joint_of(g.ends[a[0]] or (), b[0])
        if joint is None:
            joint = joint_of(g.ends[b[0]] or (), a[0])
        if joint is not None:
            return [(_direct(X, c, joint, c2, joint, 0.0, math.pi), False)]
        d = _vec(X, c, c2)[2]
        if abs(d - X[r] - X[r2]) <= abs(d - abs(X[r] - X[r2])):
            return [(_round_gap(c, c2, r, 1.0, r2, 1.0), False)]
        s = 1.0 if X[r] >= X[r2] else -1.0
        return [(_round_gap(c, c2, r, s, r2, -s), False)]
    if k == "MID" and sorted(kinds) == ["L", "P"]:
        p, ln = _ordered(g, at)
        if ln[0] < 0:
            raise wrong
        p, (a, b) = g.point(p), g.line(ln)
        return [(_linear(((p + o, 1.0), (a + o, -0.5), (b + o, -0.5)), 0.0), True) for o in (0, 1)]
    if k == "SYM" and len(at) == 3 and kinds[2] == "L" and kinds[0] == kinds[1]:
        a, b = g.line(at[2])

        def pair(p, q):
            mid = _off_line_mid(p, q, a, b)
            return [(mid, False), (_along(p, q, a, b), False)]

        if kinds[0] == "P":
            return pair(g.point(at[0]), g.point(at[1]))
        i, j = at[0][0], at[1][0]
        if min(i, j) < 0:
            raise wrong
        if kinds[0] == "R":
            out = pair(g.mid[i], g.mid[j]) + [(_linear(((g.rad[i], 1.0), (g.rad[j], -1.0)), 0.0), True)]
            if g.ends[i] and g.ends[j]:                              # lật thì đầu cung này ứng với cuối cung kia
                for p, q in ((g.ends[i][0], g.ends[j][1]), (g.ends[i][1], g.ends[j][0])):
                    steep = abs(math.cos(_between(X, g.mid[i], p, a, b))) > 0.8      # tâm và bán kính đã đối xứng: mỗi đầu thêm 1
                    out.append((_off_line_mid(p, q, a, b) if steep else _along(p, q, a, b), False))
            return out
        p, q = g.ends[i]
        c, d = g.ends[j]
        err = lambda s, t: abs(_off_line_mid(s, t, a, b)(X)[0]) + abs(_along(s, t, a, b)(X)[0])  # noqa: E731
        if err(p, c) + err(q, d) > err(p, d) + err(q, c):
            c, d = d, c
        return pair(p, c) + pair(q, d)
    if k == "FIX" and len(at) == 1 and at[0][0] >= 0:
        i, part = at[0]
        pts = (g.point(at[0]),) if part else None
        vs = [x for p in pts for x in (p, p + 1)] if pts else g.vars(i)
        return [(_linear(((x, 1.0),), X[x]), True) for x in vs]
    raise wrong


def _off_line_mid(p, q, a, b):
    """Điểm giữa của p, q nằm trên đường a->b."""
    f, h = _off_line(p, a, b, 0.0), _off_line(q, a, b, 0.0)

    def mid(X):
        (r, x), (s, y) = f(X), h(X)
        return (r + s) / 2, [(k, c / 2) for k, c in (*x, *y)]
    return mid


def _along(p, q, a, b):
    """(q - p) vuông góc với a->b."""
    def f(X):
        ux, uy, n = _vec(X, a, b)
        wx, wy = X[q] - X[p], X[q + 1] - X[p + 1]
        n = max(n, 1e-9)
        off = (ux * wy - uy * wx) / n                               # đạo hàm theo hướng của trục
        gx, gy = -uy * off, ux * off
        return wx * ux + wy * uy, ((q, ux), (q + 1, uy), (p, -ux), (p + 1, -uy), (a, -gx), (a + 1, -gy), (b, gx), (b + 1, gy))
    return f


# ------------------------------------------------------------------ 1 lần giải
class _Fail(Exception):
    pass


class _Job:
    """Các nét và ràng buộc dính tới nhau, giải cùng 1 lượt."""

    def __init__(self, curves, rules, grab=None, everything=False):
        """everything: lấy mọi nét có ràng buộc; không thì chỉ lấy phần dính tới ràng buộc chưa thoả và chỗ đang kéo."""
        g = self.g = _geo(curves)
        self.X0 = g.X
        self.rules = rules
        self.live = [k for k, r in enumerate(rules) if not r.driven]
        for k in self.live:                                          # Ref hỏng thì báo đúng ràng buộc nào
            try:
                for ref in rules[k].at:
                    g.kind(ref)
            except SketchError as e:
                raise SketchError(str(e), bad={k}) from None
        self.root = list(range(len(g.X)))
        for k in self.live:
            r = rules[k]
            if r.kind == "COIN" and len(r.at) == 2 and all(g.kind(a) == "P" for a in r.at):
                self._join(g.point(r.at[0]), g.point(r.at[1]))
        self.on = {(self._root(g.point(p)), o[0]) for k in self.live if rules[k].kind == "COIN" and len(rules[k].at) == 2
                   for p, o in [_ordered(g, rules[k].at)] if g.kind(p) == "P" and g.kind(o) == "R"}
        self.eqs = {}
        for k in self.live:
            try:
                self.eqs[k] = [_Row(f, lin, k) for f, lin in _equations(g, g.X, rules[k], self)]
            except SketchError as e:
                raise SketchError(str(e), bad={k}) from None
        self.broken = [k for k in self.live if any(abs(_eval(r, g.X)[0]) > OK / 10 for r in self.eqs[k])]
        # cụm nét bị ràng buộc nối với nhau
        parent = list(range(len(g.groups)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        self.of = {k: [g.comp[i] for i, _ in rules[k].at if i >= 0] for k in self.live}
        for cs in self.of.values():
            for c in cs[1:]:
                parent[find(c)] = find(cs[0])
        want = {find(c) for k in self.broken for c in self.of[k]}
        if grab and grab[0][0] >= 0:
            want.add(find(g.comp[grab[0][0]]))
        if everything:
            want = {find(cs[0]) for cs in self.of.values() if cs}
        self.comps = [c for c in range(len(g.groups)) if find(c) in want]
        inside = set(self.comps)
        self.live = [k for k in self.live if self.of[k] and self.of[k][0] in inside]
        self.curves = [i for c in self.comps for i in g.groups[c]]

    def _root(self, p):
        while self.root[p] != p:
            p = self.root[p]
        return p

    def _join(self, p, q):
        self.root[self._root(p)] = self._root(q)

    def same(self, p, q):
        return self._root(p) == self._root(q)

    def hard(self) -> list:
        """Hàng cứng: cung, ràng buộc đang thoả, rồi ràng buộc vừa đổi."""
        rows = [r for i in self.curves for r in self.g.inner(i)]
        broken = set(self.broken)
        for k in sorted(self.live, key=lambda k: k in broken):
            rows += self.eqs[k]
        return rows

    # --- thứ tự ưu tiên của các điều muốn giữ
    def _plan(self, grab):
        """(cụm nét theo thứ tự ưu tiên đứng yên, điểm phải dời, nét phải dời, cụm dời nguyên khối, cụm được xoay)"""
        g, X = self.g, self.X0
        box = {}
        for c in self.comps:
            lo, hi = sk.bbox([g.curves[i] for i in g.groups[c]])
            box[c] = (*lo, *hi)
        size = {c: math.hypot(b[2] - b[0], b[3] - b[1]) for c, b in box.items()}
        order = sorted(self.comps, key=lambda c: (-size[c], c))
        pts, lines, rigid, spin = set(), set(), set(), set()

        def move(ref):
            i, part = ref
            if i < 0:
                return
            if part in ("", "r"):
                lines.add(i)
                pts.update(p for p in (*(g.ends[i] or ()), g.mid[i]) if p is not None)
            else:
                pts.add(g.point(ref))

        for k in self.broken:
            r = self.rules[k]
            refs = [a for a in r.at if a[0] >= 0]
            if len(refs) == 1:
                if g.kind(refs[0]) == "L" and len(r.at) == 1 and r.kind in DIMS:
                    p, q = g.line(refs[0])                           # dài 1 đường: đầu bên phải / bên trên dời
                    o = abs(X[q + 1] - X[p + 1]) > abs(X[q] - X[p])
                    pts.add(q if X[q + o] >= X[p + o] else p)
                else:
                    move(refs[0])
                    if len(r.at) == 2:
                        rigid.add(g.comp[refs[0][0]])
                        if r.kind in ("ANG", "PAR", "PERP", "COLL"):
                            spin.add(g.comp[refs[0][0]])
                continue
            stay, go = refs[0], refs[1]
            if r.kind in ("COIN", "MID") and g.kind(go) != "P" and g.kind(stay) == "P":
                stay, go = go, stay                                  # điểm chạy tới đường
            a, b = g.comp[stay[0]], g.comp[go[0]]
            if a != b:
                holds = lambda p, q: all(box[p][n] <= box[q][n] + 1e-6 for n in (0, 1)) and all(  # noqa: E731
                    box[p][n] >= box[q][n] - 1e-6 for n in (2, 3))
                if (holds(b, a) and not holds(a, b)) or size[b] > 3 * size[a]:
                    stay, go, a, b = go, stay, b, a
                if order.index(b) < order.index(a):
                    order.remove(b)
                    order.insert(order.index(a) + 1, b)
                rigid.add(b)
                if r.kind in ("ANG", "PAR", "PERP", "COLL") or (r.kind == "DIST" and g.kind(stay) == g.kind(go) == "L"
                                                               and abs(_eval(self.eqs[k][0], X)[0]) > OK):
                    spin.add(b)
            move(go)
        if grab:
            i, part = grab[0]
            move((i, "" if part == "m" else part))
            c = g.comp[i]
            order.remove(c)
            order.append(c)
        return order, pts, lines, rigid, spin

    def _far(self, pts) -> dict:
        """Số nét phải đi qua để tới điểm đang dời."""
        g = self.g
        d = dict.fromkeys(pts, 0)
        todo = deque()
        for i in self.curves:
            if g.mid[i] in d:
                for p in g.ends[i] or ():
                    d.setdefault(p, 0)
        todo.extend(d)
        while todo:
            p = todo.popleft()
            for i, _ in g.touch.get(p, ()):
                for q in g.ends[i]:
                    if q not in d:
                        d[q] = d[p] + 1
                        todo.append(q)
        return d

    def soft(self, grab, loose=0, base=None):
        """Các điều muốn giữ, theo thứ tự ưu tiên. loose = PUSH: giữ chiều dài mọi đường (đẩy cả dãy nét
        đi thay vì ép đường kế bên); 1: nới bán kính và chiều dài; 2: chỉ giữ chỗ cũ. base: hình có các vị trí
        cần giữ (mặc định là hình cũ)."""
        g, X = self.g, self.X0
        B = base or X
        order, pts, lines, rigid, spin = self._plan(grab)
        far = self._far(pts)
        BIG = 1 << 30
        loop = lambda i: min((far.get(p, BIG) for p in g.ends[i] or ()), default=BIG)  # noqa: E731
        last = lambda i: (i in lines, -loop(i), i)  # noqa: E731
        corner = bool(grab) and grab[0][1] in ("s", "e")             # kéo 1 đỉnh: nét nối với nó được đổi hướng như SolidWorks
        rows = []
        straight = [i for i in self.curves if g.curves[i][0] == "L"]
        arcs = [i for i in self.curves if g.curves[i][0] == "A"]
        rounds = sorted((i for i in self.curves if g.rad[i] is not None), key=last)
        u = {}
        for i in straight:
            p, q = g.ends[i]
            u[i] = _vec(X, p, q)
        flat = {i for i in straight if min(abs(u[i][0]), abs(u[i][1])) * max(u[i][2], 1.0) < 1e-5}

        # đường chéo nối 2 góc của hình khác (chữ nhật vẽ từ tâm): chạy theo hình, không giữ hướng và chiều dài
        loose_ends = {i for i in straight if i not in flat and all(len(g.touch[p]) > 2 for p in g.ends[i])}

        def heading(i):
            p, q = g.ends[i]
            ux, uy, _ = u[i]
            if i in flat:
                ux, uy = (1.0, 0.0) if abs(ux) > abs(uy) else (0.0, 1.0)
            return _Row(_linear(((p, uy), (p + 1, -ux), (q, -uy), (q + 1, ux)), 0.0), True)

        def size(i):
            p, q = g.ends[i]
            ux, uy, n = u[i]
            if (i in lines and not grab) or g.comp[i] in spin:
                return _Row(_length(p, q, n))
            return _Row(_linear(((p, -ux), (p + 1, -uy), (q, ux), (q + 1, uy)), n), True)

        def bulge(i):
            p, q = g.ends[i]
            c = g.mid[i]
            dx, dy = X[q] - X[p], X[q + 1] - X[p + 1]
            k = ((X[c + 1] - (X[p + 1] + X[q + 1]) / 2) * dx - (X[c] - (X[p] + X[q]) / 2) * dy) / max(dx * dx + dy * dy, 1e-12)
            return _Row(_bulge(p, q, c, k))

        def joints(which):
            """Chỗ 2 nét đang nối tiếp tuyến ('TAN') hoặc 2 đường nối nhau ('ANG')."""
            out, smooth = [], set()
            seen = set()
            for i in (self.curves if which == "ANG" else arcs):
                for t in g.ends[i] or ():
                    for j, _ in g.touch[t]:
                        if j == i or (min(i, j), max(i, j), t) in seen:
                            continue
                        seen.add((min(i, j), max(i, j), t))
                        a, b = g.curves[i][0], g.curves[j][0]
                        if which == "ANG":
                            if a == b == "L" and (g.comp[i] in spin or i not in flat or j not in flat):
                                now = _between(X, *g.ends[i], *g.ends[j])
                                if g.comp[i] in spin or abs(abs(now) - math.pi / 2) < 1e-6:
                                    out.append((max(last(i), last(j)), _Row(_turn(*g.ends[i], *g.ends[j], now,
                                                                                  _angle_scale(X, *g.ends[i], *g.ends[j])))))
                            continue
                        way = g.ends[j] if b == "L" else (g.mid[j], t)
                        want = (math.pi / 2, -math.pi / 2) if b == "L" else (0.0, math.pi)
                        now = _between(X, g.mid[i], t, *way)
                        aim = _near(now, *want)
                        if abs((now - aim + math.pi) % TAU - math.pi) < 2e-4:
                            smooth |= {(i, t), (j, t)}
                            if b == "L" and j in flat and g.comp[j] not in spin:
                                ux, uy = (1.0, 0.0) if abs(u[j][0]) > abs(u[j][1]) else (0.0, 1.0)
                                row = _Row(_linear(((t, ux), (t + 1, uy), (g.mid[i], -ux), (g.mid[i] + 1, -uy)), 0.0), True)
                            else:
                                row = _Row(_turn(g.mid[i], t, *way, aim, _angle_scale(X, g.mid[i], t, *way)))
                            out.append((max(last(i), last(j)), row))
            return [r for _, r in sorted(out, key=lambda x: x[0])], smooth

        tangent, smooth = joints("TAN") if arcs else ([], set())
        radius = [_Keep(g.rad[i], X[g.rad[i]]) for i in rounds]
        pulled = g.rad[grab[0][0]] if grab and grab[0][1] == "" else None      # kéo thân đường tròn là đổi bán kính
        bend = [bulge(i) for i in sorted(arcs, key=last) if any((i, t) not in smooth for t in g.ends[i])]
        if not corner and loose != 2:
            turning = lambda i: g.comp[i] in spin  # noqa: E731
            rows += [heading(i) for i in sorted(flat, key=last) if not turning(i)]
            rows += tangent
            rows += joints("ANG")[0]
            if loose != 1:
                rows += [r for r in radius if r.var != pulled]
            rows += bend
            rows += [heading(i) for i in sorted(straight, key=last) if i not in loose_ends and (i not in flat or turning(i))]
        elif corner:
            rows += [_Keep(g.rad[i], X[g.rad[i]]) for i in rounds if g.curves[i][0] == "C"]
        at = lambda p: math.hypot(X[p], X[p + 1]) <= STICK  # noqa: E731
        zero = {p for i in self.curves for p in (*(g.ends[i] or ()), g.mid[i]) if p is not None and at(p)}
        if grab:
            zero -= pts
        rows += [_Keep(p + o, 0.0) for p in sorted(zero) for o in (0, 1)]
        alone = grab[0][0] if grab and grab[0][1] == "m" and len(g.groups[g.comp[grab[0][0]]]) == 1 else None
        for r in rows:
            r.weight = 0.1
        for c in order:
            first = len(rows)
            mine = g.groups[c]
            strokes = sorted((i for i in mine if g.curves[i][0] == "L"), key=last)
            if not corner and loose in (0, PUSH):
                keep = strokes if c in rigid or loose == PUSH else [i for i in strokes if i not in flat or i == alone]
                if c in spin or any(i in lines for i in strokes):    # đường bị xoay: giữ đầu gần chỗ giao và chiều dài
                    for i in strokes:
                        if i in lines and (c not in rigid or c in spin):
                            p = self._pivot(i)
                            if p is not None:
                                rows += [_Keep(p, B[p]), _Keep(p + 1, B[p + 1])]
                                keep = [*(k for k in keep if k != i), i]
                rows += [size(i) for i in sorted((i for i in keep if i not in loose_ends), key=lambda i: (i in lines, u[i][2]))]
                for r in rows[first:]:
                    r.weight = 0.1
                first = len(rows)
            for i in strokes:                                        # đường thẳng không trượt ngang
                ux, uy, _ = u[i]
                if i in flat:
                    o = abs(ux) > abs(uy)
                    rows += [_Keep(p + o, B[p + o]) for p in g.ends[i]]
                else:
                    rows += [_Row(_linear(((p, -uy), (p + 1, ux)), B[p + 1] * ux - B[p] * uy), True) for p in g.ends[i]]
            ends = sorted({p for i in mine for p in g.ends[i] or ()}, key=lambda p: (p in pts, -far.get(p, BIG), p))
            rows += [_Keep(p + o, B[p + o]) for p in ends for o in (0, 1)]
            if not corner:
                rows += [_Keep(g.mid[i] + o, B[g.mid[i] + o]) for i in sorted(mine, key=last) if g.mid[i] is not None for o in (0, 1)]
            for r in rows[first:]:
                r.weight = max(1e-2 * 0.3 ** order.index(c), 2e-4)
        if corner:
            rows += tangent + bend
        rest = [_Keep(p + o, B[p + o]) for i in self.curves for p in (*(g.ends[i] or ()), g.mid[i]) if p is not None for o in (0, 1)]
        for r in rest:
            r.weight = 1e-4
        return rows + rest + radius

    def _pivot(self, i):
        """Đường i sẽ xoay (góc / song song / vuông góc): đầu nào đứng yên."""
        g, X = self.g, self.X0
        for k in self.broken:
            r = self.rules[k]
            if r.kind in ("ANG", "PAR", "PERP") and any(a[0] == i for a in r.at):
                other = next((a for a in r.at if a[0] != i), None)
                if other is None:
                    return None
                a, b = g.line(other)
                near = lambda p: min(math.hypot(X[p] - X[q], X[p + 1] - X[q + 1]) for q in (a, b))  # noqa: E731, B023
                p, q = g.ends[i]
                return q if near(q) < near(p) - 1e-9 else p
        return None

    # --- giải
    def choose(self, X, hard, grab, soft):
        """Chọn các hàng độc lập theo thứ tự ưu tiên. Trả về (hàng dùng để giải, kéo được hay không)."""
        el = _Elim()
        for k in range(6):
            el.expr[k] = {}
        used = []
        for row in hard:
            if el.take(el.reduce(_eval(row, X)[1]), HARD):
                used.append(row)
        moved = True
        if grab:
            extra = self._pull(X, el, grab)
            moved = bool(extra)
            used += extra
        free = {v for i in self.curves for v in self.g.vars(i)}
        left = len(free) - sum(1 for v in free if v in el.expr)
        for row in soft:
            if not left:
                break
            if row.var is not None:
                e = el.expr.get(row.var)
                if e is not None and not e:
                    continue
                terms = dict(e) if e is not None else {row.var: 1.0}
            else:
                terms = el.reduce(_eval(row, X)[1])
            if el.take(terms, FIRM if 1e-4 < row.weight < 0.1 else SOFT):
                used.append(row)
                left -= 1
        return used, moved

    def _pull(self, X, el, grab):
        """Hàng kéo điểm tới con trỏ; điểm chỉ chạy được theo 1 phương thì tới chỗ gần con trỏ nhất trên phương đó."""
        g = self.g
        (i, part), to = grab
        c = g.curves[i]
        if part == "" and c[0] != "L":
            rows = [_Row(_through(g.mid[i], g.rad[i], to))]
            return [r for r in rows if el.take(el.reduce(_eval(r, X)[1]), SOFT)]
        if c[0] == "L" and part in ("", "m"):
            p, q = g.ends[i]
            if part == "" or len(g.touch[p]) > 1 or len(g.touch[q]) > 1:      # đường nối với nét khác: chỉ dời ngang thân nó
                ux, uy, _ = _vec(self.X0, p, q)
                rows = [_Row(_linear(((p, -uy / 2), (p + 1, ux / 2), (q, -uy / 2), (q + 1, ux / 2)), to[1] * ux - to[0] * uy), True)]
                return [r for r in rows if el.take(el.reduce(_eval(r, X)[1]), SOFT)]
            terms = [((p + o, 0.5), (q + o, 0.5)) for o in (0, 1)]
        else:
            p = g.point((i, part))
            terms = [((p + o, 1.0),) for o in (0, 1)]
        a, b = (el.reduce(t) for t in terms)
        big = lambda r: max((abs(v) for v in r.values()), default=0.0)  # noqa: E731
        if max(big(a), big(b)) < SOFT:
            return []
        k = max({**a, **b}, key=lambda v: abs(a.get(v, 0.0)) + abs(b.get(v, 0.0)))
        tx, ty = a.get(k, 0.0), b.get(k, 0.0)
        n = math.hypot(tx, ty)
        tx, ty = tx / n, ty / n
        side = {v: a.get(v, 0.0) * ty - b.get(v, 0.0) * tx for v in {**a, **b}}
        if big(side) > SOFT:
            for r in (a, b):
                el.take(el.reduce(r.items()), SOFT / 10)
            return [_Row(_linear(t, to[o]), True) for o, t in enumerate(terms)]
        row = tuple((v, w * f) for t, f in zip(terms, (tx, ty)) for v, w in t)
        el.take(el.reduce(row), 0.0)
        return [_Row(_linear(row, to[0] * tx + to[1] * ty), True)]

    def newton(self, X, rows, steps=1):
        """Giải hệ vuông; steps > 1: đi từ hình cũ tới hình mới theo từng nấc."""
        el = _Elim()
        for k in range(6):
            el.expr[k] = {ONE: AXES[k]} if AXES[k] else {}
        curved = []

        def add(terms, res):
            r = el.reduce(terms)
            r[ONE] = r.get(ONE, 0.0) - sum(X[k] * c for k, c in terms)
            r[STEP] = r.get(STEP, 0.0) + res
            if not el.take(r, 1e-9):
                raise _Fail

        for row in sorted(rows, key=lambda r: r.var is None):
            if row.linear:
                res, terms = _eval(row, X)
                add(terms, res)
            else:
                curved.append(row)
        again = True
        while again:
            again, left = False, []
            for row in curved:
                got = _straighten(row, el, X)
                if got:
                    add(got[0], sum(X[k] * c for k, c in got[0]) - got[1])
                    again = True
                else:
                    left.append(row)
            curved = left
        todo = {v for i in self.curves for v in self.g.vars(i)}
        need = {k for row in curved for k, _ in _eval(row, X)[1]}
        free = sorted({k for v in todo | need for k in el.expr.get(v, {v: 1.0}) if k >= 0})
        col = {k: n for n, k in enumerate(free)}
        if len(curved) < len(free):
            raise _Fail
        Y = list(X)
        parts = {v: [(col[k], c) for k, c in el.expr.get(v, {v: 1.0}).items() if k >= 0] for v in todo | need}
        const = {v: (el.expr[v].get(ONE, 0.0), el.expr[v].get(STEP, 0.0)) if v in el.expr else (0.0, 0.0) for v in todo | need}
        z = np.array([X[k] for k in free])
        start = [_eval(r, X)[0] for r in curved]

        def put(z, t, which):
            vals = z.tolist()
            for v in which:
                a, b = const[v]
                Y[v] = a + b * t + sum(vals[k] * c for k, c in parts[v])

        def error(t):
            got = [_eval(r, Y) for r in curved]
            return np.array([e - (1 - t) * s for (e, _), s in zip(got, start)]), got

        for n in range(1, steps + 1):
            t = n / steps
            put(z, t, need)
            res, got = error(t)
            for turn in range(40):
                worst = float(np.abs(res).max(initial=0.0))
                if not math.isfinite(worst) or worst > 1e9:
                    raise _Fail
                if worst < 1e-12 or not free:
                    break
                J = np.zeros((len(curved), len(free)))
                for m, (_, terms) in enumerate(got):
                    for v, c in terms:
                        for k, a in parts[v]:
                            J[m, k] += c * a
                try:
                    dz = np.linalg.solve(J, -res) if len(curved) == len(free) else np.linalg.lstsq(J, -res, rcond=1e-11)[0]
                except np.linalg.LinAlgError:
                    dz = np.linalg.lstsq(J, -res, rcond=1e-11)[0]
                was, size = z, float(res @ res)
                for cut in range(12):
                    z = was + dz * 0.5 ** cut
                    put(z, t, need)
                    res, got = error(t)
                    if float(res @ res) < size or worst < 1e-10:
                        break
                else:
                    raise _Fail
                if worst < 1e-10:
                    break
            if float(np.abs(res).max(initial=0.0)) > OK / 100:
                raise _Fail
        put(z, 1.0, todo)
        return Y

    def flipped(self, Y) -> bool:
        """Nét mất chiều dài, cung lộn vòng, hoặc đường nối tiếp tuyến với cung bị quay ngược."""
        g, X = self.g, self.X0
        bent = set()
        for i in self.curves:
            c = g.curves[i]
            if c[0] == "L":
                if _vec(Y, *g.ends[i])[2] < min(TINY, _vec(X, *g.ends[i])[2] / 2):
                    return True
                continue
            if Y[g.rad[i]] < min(TINY, X[g.rad[i]] / 2):
                return True
            if c[0] == "A" and g.ends[i][0] != g.ends[i][1]:
                p, q = g.ends[i]
                sweep = _between(Y, g.mid[i], p, g.mid[i], q) % TAU
                if sweep < 1e-9 or abs(sweep - c[4]) > math.pi * 1.2:
                    return True
                bent |= {p, q}
        for i in self.curves:                                        # chỗ nối tiếp tuyến không được gập ngược lại
            if g.curves[i][0] != "A":
                continue
            for t in g.ends[i]:
                for j, _ in g.touch[t]:
                    if j != i and _smooth(g, i, j, t, 2e-4):
                        way = g.ends[j] if g.curves[j][0] == "L" else (g.mid[j], t)
                        turn = _between(Y, g.mid[i], t, *way) - _between(X, g.mid[i], t, *way)
                        if math.cos(turn) < 0:
                            return True
        for i in self.curves:
            if g.curves[i][0] == "L" and (g.ends[i][0] in bent or g.ends[i][1] in bent):
                ux, uy, _ = _vec(X, *g.ends[i])
                vx, vy, _ = _vec(Y, *g.ends[i])
                if ux * vx + uy * vy < -0.99:
                    return True
        return False

    def turned(self, Y) -> bool:
        """Có đường nào bị lật ngược chiều không."""
        for i in self.curves:
            if self.g.curves[i][0] == "L":
                ux, uy, _ = _vec(self.X0, *self.g.ends[i])
                vx, vy, _ = _vec(Y, *self.g.ends[i])
                if ux * vx + uy * vy < -0.99:
                    return True
        return False

    def _spoiled(self, Y) -> bool:
        """Cung không ai đụng tới mà đổi bán kính quá 3 lần hoặc cuộn lại: đúng số nhưng không phải hình người dùng muốn."""
        g = self.g
        asked = {i for k in self.broken for i, _ in self.rules[k].at}
        for i in self.curves:
            if g.rad[i] is None or i in asked:
                continue
            if not 1 / 3 < Y[g.rad[i]] / self.X0[g.rad[i]] < 3:
                return True
            if g.ends[i] and g.ends[i][0] != g.ends[i][1]:
                p, q = g.ends[i]
                if abs(_between(Y, g.mid[i], p, g.mid[i], q) % TAU - g.curves[i][4]) > math.pi / 2 + 0.01:
                    return True
        return False

    def least(self, X, hard, tries=4):
        """Levenberg–Marquardt trên các hàng (có trọng số). Trả về (X mới, sai số từng hàng)."""
        got = [_eval(r, X) for r in hard]
        vs = sorted({k for _, terms in got for k, _ in terms if k > 5})
        col = {k: n for n, k in enumerate(vs)}
        best = None
        rng = np.random.default_rng(7)
        scale = max((abs(X[v]) for v in vs), default=1.0)
        weight = np.array([r.weight for r in hard])
        for turn in range(tries):
            Y = list(X)
            z = np.array([X[v] for v in vs])
            if turn:
                z = z + rng.normal(size=len(z)) * scale * 0.02 * turn

            def fill(z, Y=Y):
                for v, x in zip(vs, z.tolist()):
                    Y[v] = x
                got = [_eval(r, Y) for r in hard]
                J = np.zeros((len(hard), len(vs)))
                for m, (_, terms) in enumerate(got):
                    for v, c in terms:
                        if v > 5:
                            J[m, col[v]] += c
                return np.array([e for e, _ in got]) * weight, J * weight[:, None]

            res, J = fill(z)
            mu, still = 1e-3, 0
            for _ in range(200):
                size = float(res @ res)
                if size < 1e-24 or still > 5:
                    break
                A = J.T @ J
                try:
                    dz = np.linalg.solve(A + mu * np.eye(len(vs)), -J.T @ res)
                except np.linalg.LinAlgError:
                    mu *= 10
                    continue
                r2, J2 = fill(z + dz)
                new = float(r2 @ r2)
                if new < size:
                    still = still + 1 if size - new < 1e-10 * size else 0
                    z, res, J, mu = z + dz, r2, J2, max(mu / 5, 1e-12)
                else:
                    mu *= 4
                    if mu > 1e12:
                        break
            fill(z)
            if best is None or np.abs(res).max(initial=0) < np.abs(best[1]).max(initial=0):
                best = (Y, res)
            if np.abs(best[1]).max(initial=0) < OK / 100:
                break
        return best

    def fits(self, Y, hard) -> bool:
        return all(abs(_eval(r, Y)[0]) < OK for r in hard)

    def attempt(self, X, hard, grab, soft):
        """Hình thoả mọi hàng cứng, hoặc None. X là hình bắt đầu."""
        rows, moved = self.choose(X, hard, grab, soft)
        if grab and not moved:
            grab = None
            rows = self.choose(X, hard, None, soft)[0]
        for steps in (1, 6) if grab else (1, 6, 40):
            try:
                Y = self.newton(X, rows, steps)
            except _Fail:
                continue
            if not self.fits(Y, hard):
                continue
            if not self.flipped(Y):
                return Y
            if steps > 1:
                break
        return None

    def run(self, grab):
        hard = self.hard()
        X = self.X0
        if grab:
            return self.drag(hard, grab)
        spare = None
        for loose in WAYS:
            if loose == DRIFT:                                       # chia đều phần phải dời, nhẹ nhất cho cụm nét nhỏ
                if len(self.curves) > 250:
                    continue
                Z = self.least(X, [*hard, *self.soft(None)], 1)[0]
                Z = self.least(Z, hard, 1)[0]
                most = list(Z)                                       # cụm nét lớn nhất vẫn cố đứng yên
                for i in self.g.groups[self._plan(None)[0][0]]:
                    for v in self.g.vars(i):
                        most[v] = X[v]
                for base in (None, most, Z):
                    Y = self.attempt(Z, hard, None, self.soft(None, 0, base))
                    if Y is not None and not self._spoiled(Y):
                        break
            else:
                Y = self.attempt(X, hard, None, self.soft(None, loose))
            if Y is None or (loose and self._spoiled(Y)):
                continue
            if not self.turned(Y):
                return Y
            spare = spare or Y                                       # có đường bị lật: chỉ dùng khi không còn cách nào khác
        if spare:
            return spare
        # hình ban đầu suy biến, hoặc ràng buộc mâu thuẫn
        Z, res = self.least(X, hard)
        if np.abs(res).max(initial=0) < OK / 10:
            for loose in (0, PUSH, 1, 2):
                Y = self.attempt(Z, hard, None, self.soft(None, loose))
                if Y is not None and not self._spoiled(Y):
                    return Y
            if not self.flipped(Z) and not self._spoiled(Z):
                return Z
            raise SketchError(FLIP, bad=self.broken)
        top = float(np.abs(res).max())
        bad = {r.rule for r, e in zip(hard, res) if r.rule is not None and abs(e) > 1e-3 * top}
        raise SketchError(CLASH, bad=bad | set(self.broken[:1]))

    def drag(self, hard, grab):
        soft = self.soft(grab)
        X = self.X0
        if self.broken:                                               # chưa thoả sẵn thì đưa về thoả đã
            X = self.run(None)
        ref, to = grab

        def closer(aim):
            Y = self.attempt(X, hard, (ref, aim), soft)
            return Y if Y and dist(self._where(Y, ref, to), to) <= dist(self._where(X, ref, to), to) + 1e-9 else None

        for _ in range(8):
            start = self._where(X, ref, to)
            for _ in range(6):                                        # phương chạy được đổi theo chỗ đứng: lặp tới khi yên
                Y = closer(to)
                if Y is None:
                    break
                still = max(abs(a - b) for a, b in zip(X, Y)) < 1e-9
                X = Y
                if still or self._reached(Y, ref, to):
                    return X
            else:
                return X
            here = self._where(X, ref, to)                            # con trỏ ở ngoài tầm với: đi về phía nó xa nhất có thể
            lo, hi = 0.0, 1.0
            for _ in range(6):
                t = (lo + hi) / 2
                Y = closer((here[0] + (to[0] - here[0]) * t, here[1] + (to[1] - here[1]) * t))
                if Y is None:
                    hi = t
                else:
                    lo, X = t, Y
            if dist(self._where(X, ref, to), start) < 1e-3:
                break
        return X

    def _where(self, X, ref, to):
        g = self.g
        i, part = ref
        if g.curves[i][0] == "L" and part in ("", "m"):
            p, q = g.ends[i]
            return (X[p] + X[q]) / 2, (X[p + 1] + X[q + 1]) / 2
        if part == "":
            c = (X[g.mid[i]], X[g.mid[i] + 1])
            return sk.polar(c, X[g.rad[i]], sk.angle(c, to))
        p = g.point(ref)
        return X[p], X[p + 1]

    def _reached(self, X, ref, to) -> bool:
        if ref[1] in ("", "m"):
            return True
        return dist(self._where(X, ref, to), to) < 1e-9

    def result(self, Y) -> tuple:
        """X mới -> các nét, số làm tròn sạch; nét không đổi thì giữ nguyên bản cũ."""
        g, X = self.g, self.X0
        out = list(g.curves)
        clean = lambda v: round(v, 10) + 0.0  # noqa: E731
        for i in self.curves:
            if all(abs(Y[v] - X[v]) < 1e-9 for v in g.vars(i)):
                continue
            c = g.curves[i]
            if c[0] == "L":
                out[i] = ("L", *((clean(Y[p]), clean(Y[p + 1])) for p in g.ends[i]))
                continue
            m, r = (clean(Y[g.mid[i]]), clean(Y[g.mid[i] + 1])), clean(Y[g.rad[i]])
            if c[0] == "C":
                out[i] = ("C", m, r)
                continue
            p, q = g.ends[i]
            a0 = _neat(math.atan2(Y[p + 1] - Y[g.mid[i] + 1], Y[p] - Y[g.mid[i]]) % TAU, r)
            a1 = _neat(math.atan2(Y[q + 1] - Y[g.mid[i] + 1], Y[q] - Y[g.mid[i]]) % TAU, r)
            out[i] = ("A", m, r, a0 % TAU, c[4] if p == q else _neat((a1 - a0) % TAU, r))
        return tuple(out)


def _neat(a, r):
    """Góc sát bội số của 15° thì lấy đúng bội số đó."""
    k = round(a / (math.pi / 12)) * (math.pi / 12)
    return k if abs(a - k) * max(r, 1.0) < 1e-9 else a


def solve(curves, rules, grab=None) -> tuple:
    """Sửa các nét cho thoả ràng buộc, đổi ít nhất có thể. grab = (Ref, (x, y)): đang kéo điểm / nét đó tới (x, y); phần 'm' = điểm
    giữa đường, '' = đường chạy ngang thân nó (cung, đường tròn: đi qua con trỏ)."""
    curves, rules = _tuples(curves), _tuples(rules)
    job = _Job(curves, rules, grab)
    if not grab and not job.broken:
        return curves
    return job.result(job.run(grab))


# ------------------------------------------------------------------ đủ / thừa ràng buộc
def _spans(job, skip=None) -> _Elim:
    """Khử các hàng cứng: ẩn nào không còn phụ thuộc ẩn tự do là đã xác định."""
    el = _Elim()
    for k in range(6):
        el.expr[k] = {}
    for row in job.hard():
        if row.rule is None or row.rule != skip:
            el.take(el.reduce(_eval(row, job.X0)[1]), HARD)
    return el


@lru_cache(maxsize=32)
def _status(curves: tuple, rules: tuple):
    job = _Job(curves, rules, everything=True)
    el = _spans(job)
    fixed = lambda v: v in el.expr and all(abs(c) < HARD for c in el.expr[v].values())  # noqa: E731
    done = frozenset(i for i in job.curves if all(map(fixed, job.g.vars(i))))
    return done, bool(curves) and len(done) == len(curves)


def status(curves, rules) -> tuple:
    """(số thứ tự các nét đã xác định đủ vị trí và cỡ, tất cả đã đủ chưa)"""
    done, full = _status(_tuples(curves), _tuples(rules))
    return set(done), full


def redundant(curves, rules, rule: Rule) -> bool:
    """Các ràng buộc sẵn có đã quyết định luôn rule này: thêm kích thước thì nên để driven (như SolidWorks hỏi)."""
    curves, rules = _tuples(curves), (*rules, replace(rule, driven=False))
    job = _Job(curves, rules, everything=True)
    k = len(rules) - 1
    el = _spans(job, k)
    return all(max((abs(c) for c in el.reduce(_eval(r, job.X0)[1]).values()), default=0.0) <= HARD for r in job.eqs[k])


def _error(g: _Geo, rule: Rule) -> float:
    return max(abs(f(g.X)[0]) for f, _ in _equations(g, g.X, rule))


def _satisfied(g: _Geo, rule: Rule, tol=1e-5) -> bool:
    try:
        return _error(g, rule) <= tol
    except SketchError:
        return False


# ------------------------------------------------------------------ đổi số thứ tự nét
def _overlap(a, b) -> bool:
    """b nằm trên cùng đường mang a và phủ lên a (bị cắt ngắn, hoặc được kéo dài)."""
    if (a[0] == "L") != (b[0] == "L"):
        return False
    if a[0] == "L":
        n = dist(a[1], a[2])
        if n < 1e-9:
            return False
        u = sk.unit(sk.sub(a[2], a[1]))
        if any(abs(sk.cross(u, sk.sub(p, a[1]))) > 1e-6 for p in b[1:]):
            return False
        s, t = sorted(sk.dot(u, sk.sub(p, a[1])) for p in b[1:])
        return min(t, n) - max(s, 0.0) > 1e-6
    if dist(a[1], b[1]) > 1e-6 or abs(a[2] - b[2]) > 1e-6:
        return False
    return a[0] == "C" or b[0] == "C" or any(dist(sk.at(a, sk.param(a, p)), p) < 1e-6
                                             for p in (sk.at(b, 0.5), sk.at(b, 0.01), sk.at(b, 0.99)))


def carry(old, new, rules) -> tuple:
    """Ràng buộc sau khi thêm / xoá / trim / bo góc / đổi thứ tự nét. Kích thước tới 1 góc vừa bị bo hay vát thì chuyển thành đo tới
    cạnh đi qua góc đó, nên số đo vẫn còn như góc ảo (virtual sharp) của SolidWorks."""
    old, new, rules = _tuples(old), _tuples(new), _tuples(rules)
    if old == new or not rules:
        return rules
    where: dict[int, list] = {}
    free: dict = {}
    for j, c in enumerate(new):
        if j < len(old) and old[j] == c:
            where[j] = [j]
        else:
            free.setdefault(c, []).append(j)
    for i, c in enumerate(old):
        if i not in where and free.get(c):
            where[i] = [free[c].pop(0)]
    exact = set(where)
    left = {j for js in free.values() for j in js}
    paired = len(old) == len(new) and all(a[0] == b[0] for a, b in zip(old, new))
    alone = paired and len(old) - len(where) == 1           # chỉ 1 nét đổi: trim / extend, không phải vừa giải ràng buộc
    cut = set()                                             # nét bị cắt / kéo dài: 2 đầu không còn chỗ cũ
    for i, c in enumerate(old):
        if i in where:
            continue
        if paired and i in left:
            where[i] = [i]
            left.discard(i)
            if alone and _overlap(c, new[i]):
                cut.add(i)
            continue
        got = sorted((j for j in left if _overlap(c, new[j])), key=lambda j: sk.param(c, sk.at(new[j], 0.5)))
        if got:
            where[i] = got
            left -= set(got)
            cut.add(i)
    g, h = _geo(old), _geo(new)

    def spots(ref):
        """Ref tới 1 điểm -> [Ref mới], hoặc [] và các đường còn lại đi qua điểm đó."""
        i, part = ref
        if i < 0:
            return ref, []
        if part == "c":
            return ((where[i][0], "c"), []) if i in where else (None, [])
        p = g.ends[i][part == "e"]
        if i in where and i not in cut:
            return (where[i][0], part), []
        at = (g.X[p], g.X[p + 1])
        near = sorted(g.touch[p], key=lambda t: t[0] != i)
        for j, _ in near:
            for n in where.get(j, ()):
                if n < len(new) and new[n][0] != "C":
                    for name, q in zip("se", sk.ends(new[n])):
                        if dist(q, at) <= STICK:
                            return (n, name), []
        return None, [where[j][0] for j, _ in near if j in where and old[j][0] == "L"]

    def whole(ref):
        i, part = ref
        if i < 0:
            return ref
        if i not in where:
            return None
        return max(where[i], key=lambda j: sk.length(new[j])), part

    def slope(a, line):
        """Hướng a có vuông góc với đường `line` của bộ nét mới không."""
        u = sk.unit(sk.sub(new[line][2], new[line][1]))
        return abs(sk.dot(u, a)) < 1e-6

    def turn(r):
        k = r.kind
        if k == "DIST" and len(r.at) == 1 and r.at[0][0] in cut:
            i = r.at[0][0]
            r = replace(r, at=((i, "s"), (i, "e")))
        kinds = [g.kind(a) for a in r.at]
        if k in ("H", "V", "FIX") and kinds == ["L"]:
            return [replace(r, at=((j, ""),)) for j in where.get(r.at[0][0], ())]
        out, lost = [], {}
        for n, a in enumerate(r.at):
            if kinds[n] != "P":
                got = whole(a)
            else:
                got, lines = spots(a)
                if got is None:
                    lost[n] = lines
                    out.append(None)
                    continue
            if got is None:
                return []
            out.append(got)
        if not lost:
            return [replace(r, at=tuple(out))] if len(set(out)) == len(out) else []
        if len(r.at) != 2:
            return []
        if k == "COIN" and len(lost) == 1 and kinds == ["P", "P"]:
            n = next(iter(lost))
            return [replace(r, at=(out[1 - n], (j, ""))) for j in lost[n][:2]]
        if k not in ("DIST", "DX", "DY"):
            return []
        if "L" in kinds:                                    # góc bị bo tới 1 đường: đo từ cạnh song song với đường đó
            way = sk.perp(sk.sub(*((new[ln][2], new[ln][1]) if (ln := out[kinds.index("L")][0]) >= 0 else
                                   ((1, 0), (0, 0)) if out[kinds.index("L")][1] == "u" else ((0, 1), (0, 0)))))
        elif k != "DIST":
            way = (1.0, 0.0) if k == "DX" else (0.0, 1.0)
        else:
            a, b = (g.point(x) for x in r.at)
            way = (g.X[b] - g.X[a], g.X[b + 1] - g.X[a + 1])
        way = sk.unit(way)
        for n, lines in lost.items():
            j = next((j for j in lines if slope(way, j)), None)
            if j is None:
                return []
            out[n] = (j, "")
        return [replace(r, kind="DIST", at=tuple(out))] if out[0] != out[1] else []

    out = []
    for r in rules:
        ids = {i for i, _ in r.at if i >= 0}
        try:
            if ids <= set(where) and not ids & cut:
                out.append(replace(r, at=tuple((where[i][0], p) if i >= 0 else (i, p) for i, p in r.at)))
                continue
            if ids <= set(where) and all(len(where[i]) == 1 and new[where[i][0]][0] == old[i][0] for i in ids):
                same = replace(r, at=tuple((where[i][0], p) if i >= 0 else (i, p) for i, p in r.at))
                if _satisfied(h, same) or not _satisfied(g, r):
                    out.append(same)
                    continue
            out += [x for x in turn(r) if x.driven or _satisfied(h, x)]
        except SketchError:
            continue
    return tuple(dict.fromkeys(out))


# ------------------------------------------------------------------ ràng buộc tự sinh và bảng Add Relations
def _on_curve(c, p, tol=1e-6) -> bool:
    return dist(sk.at(c, sk.param(c, p)), p) <= tol


def _smooth(g, i, j, t, tol=1e-5) -> bool:
    """Nét i, j gặp nhau ở điểm t có tiếp tuyến với nhau không (ít nhất 1 nét là cung)."""
    X = g.X
    if g.curves[i][0] == "L":
        i, j = j, i
    if g.curves[i][0] == "L":
        return False
    line = g.curves[j][0] == "L"
    now = _between(X, g.mid[i], t, *(g.ends[j] if line else (g.mid[j], t)))
    return abs(math.cos(now) if line else math.sin(now)) < tol


def auto(curves, new, snaps=()) -> tuple:
    """Ràng buộc tự sinh cho các nét vừa vẽ: ngang / dọc, vuông góc, tiếp tuyến, trùng gốc / nằm trên nét khác. snaps: các
    (loại, điểm) đã bắt lúc vẽ; bắt 'MID' thì thành quan hệ điểm giữa. Đầu nét chạm nhau vốn đã dính, không cần ràng buộc."""
    curves = _tuples(curves)
    g = _geo(curves)
    new = [i for i in dict.fromkeys(new) if 0 <= i < len(curves)]
    fresh = set(new)
    mids = [p for kind, p in snaps if kind == "MID"]
    lo, hi = np.empty((len(curves), 2)), np.empty((len(curves), 2))      # khung bao (kể cả tâm) để lọc nhanh
    for i, c in enumerate(curves):
        if c[0] == "L":
            lo[i], hi[i] = np.minimum(c[1], c[2]), np.maximum(c[1], c[2])
        else:
            lo[i], hi[i] = np.subtract(c[1], c[2]), np.add(c[1], c[2])
    lo -= 1e-6
    hi += 1e-6
    out = []
    flat = {}
    for i in new:
        c = curves[i]
        if c[0] == "L":
            dx, dy = abs(c[2][0] - c[1][0]), abs(c[2][1] - c[1][1])
            flat[i] = "H" if dy <= 1e-6 < dx else "V" if dx <= 1e-6 < dy else ""
            if flat[i]:
                out.append(Rule(flat[i], ((i, ""),)))
    done = set()
    for i in new:                                            # chỗ nối với nét khác
        for t in dict.fromkeys(g.ends[i] or ()):
            for j, _ in g.touch[t]:
                if j == i or (min(i, j), max(i, j)) in done:
                    continue
                if _smooth(g, i, j, t):
                    done.add((min(i, j), max(i, j)))
                    a, b = sorted((i, j), key=lambda k: curves[k][0] != "L")
                    out.append(Rule("TAN", ((a, ""), (b, ""))))
                elif curves[i][0] == curves[j][0] == "L" and j in fresh and not flat[i] and not flat[j]:
                    if abs(abs(_between(g.X, *g.ends[i], *g.ends[j])) - math.pi / 2) < 1e-6:
                        done.add((min(i, j), max(i, j)))
                        out.append(Rule("PERP", ((min(i, j), ""), (max(i, j), ""))))
    seen = set()
    for i in new:
        spots = [((i, part), g.point((i, part)), part == "c") for part in ("s", "e", "c") if (part == "c") != (curves[i][0] == "L")
                 and not (curves[i][0] == "C" and part != "c") or (curves[i][0] == "A" and part != "c")]
        for ref, k, centre in spots:
            if k in seen:
                continue
            seen.add(k)
            p = (g.X[k], g.X[k + 1])
            if math.hypot(*p) <= 1e-6:
                out.append(Rule("COIN", (ref, ORIGIN)))
                continue
            if not centre and any(j != i for j, _ in g.touch[k]):
                continue
            hits = []
            near = np.flatnonzero(((lo <= p) & (p <= hi)).all(axis=1)).tolist()
            for j in sorted(near, key=lambda j: g.mid[j] is None or dist(curves[j][1], p) > 1e-6):      # trùng tâm được ưu tiên
                c = curves[j]
                if j == i or (j in fresh and j > i and centre):
                    continue
                if g.mid[j] is not None and dist(c[1], p) <= 1e-6:
                    hits = [Rule("CONC", ((j, ""), (i, ""))) if centre else Rule("COIN", (ref, (j, "c")))]
                    break
                end = next((n for n, q in zip("se", g.ends[j] or ()) if dist((g.X[q], g.X[q + 1]), p) <= 1e-6), None)
                if end:
                    hits = [Rule("COIN", (ref, (j, end)))]
                    break
                if len(hits) < 2 and _on_curve(c, p):
                    if c[0] == "L" and any(dist(m, p) < 1e-6 for m in mids) and dist(sk.at(c, 0.5), p) < 1e-6:
                        hits = [Rule("MID", (ref, (j, "")))]
                        break
                    hits.append(Rule("COIN", (ref, (j, ""))))
                    if not centre and c[0] != "L":
                        a = sk.sub(p, c[1])
                        way = sk.sub(curves[i][2], curves[i][1]) if curves[i][0] == "L" else sk.perp(sk.sub(p, curves[i][1]))
                        if abs(sk.dot(sk.unit(a), sk.unit(way))) < 1e-5:
                            hits.append(Rule("TAN", ((i, ""), (j, ""))))
            out += hits
    return _independent(curves, out)


def _independent(curves, rules) -> tuple:
    """Bỏ các ràng buộc suy ra được từ những cái đứng trước."""
    if not rules:
        return ()
    job = _Job(curves, tuple(rules), everything=True)
    el = _Elim()
    for k in range(6):
        el.expr[k] = {}
    for i in job.curves:
        for row in job.g.inner(i):
            el.take(el.reduce(_eval(row, job.X0)[1]), HARD)
    return tuple(r for k, r in enumerate(rules)
                 if any([el.take(el.reduce(_eval(row, job.X0)[1]), HARD) for row in job.eqs[k]]))


def polygon_rules(lines, circle: int) -> tuple:
    """Ràng buộc của đa giác đều gồm các đường `lines` nối tiếp nhau, nội tiếp đường tròn phụ `circle`."""
    lines = list(lines)
    return (*(Rule("COIN", ((i, "s"), (circle, ""))) for i in lines),
            *(Rule("EQ", ((lines[0], ""), (i, ""))) for i in lines[1:]))


def relations_for(curves, refs) -> list:
    """Các quan hệ thêm được cho thứ đang chọn, theo thứ tự hay dùng."""
    g = _geo(_tuples(curves))
    refs = list(dict.fromkeys(refs))
    try:
        kinds = "".join(sorted(g.kind(r) for r in refs))
    except SketchError:
        return []
    n = len(refs)
    real = all(r[0] >= 0 for r in refs)                      # không có gốc / trục toạ độ
    some = any(r[0] >= 0 for r in refs)
    if not n or not some:
        return []
    if kinds == "L" * n:
        if n == 1:
            return ["H", "V", "FIX"]
        lines = ["H", "V"] if real else []
        last = g.kind(refs[-1]) == "L" and n == 3
        return [*lines, "PAR", *(["PERP"] if n == 2 else []), "COLL", *(["EQ"] if real else []), *(["SYM"] if last and _sym(refs) else []),
                *(["FIX"] if real else [])]
    if kinds == "P" * n:
        return ["FIX"] if n == 1 else [*(["H", "V", "COIN"] if n == 2 else ["H", "V"]), *(["FIX"] if real else [])]
    if kinds == "R" * n:
        return ["FIX"] if n == 1 else [*(["TAN"] if n == 2 else []), "CONC", "EQ", "FIX"]
    if kinds == "LP":
        line = next(r for r in refs if g.kind(r) == "L")
        point = next(r for r in refs if r != line)
        if line[0] == point[0]:
            return []
        return ["COIN", *(["MID"] if line[0] >= 0 else [])]
    if kinds == "LR":
        return ["TAN"]
    if kinds == "PR":
        a, b = refs
        return [] if a[0] == b[0] else ["COIN", "CONC"]
    if kinds in ("LPP", "LRR"):
        return ["SYM"]
    return []


def _sym(refs) -> bool:
    return refs[0][0] >= 0 and refs[1][0] >= 0


def make_relation(kind: str, curves, refs) -> tuple:
    """Quan hệ người dùng vừa bấm -> các Rule (nhiều hơn 2 thứ thì ghép từng cặp với thứ đầu tiên), điểm đứng trước đường."""
    g = _geo(_tuples(curves))
    refs = list(dict.fromkeys(refs))
    if kind not in relations_for(curves, refs):
        raise SketchError("Ràng buộc không hợp với các nét đã chọn.")
    if kind == "FIX":
        return tuple(Rule(kind, (r,)) for r in refs)
    if kind == "SYM":
        line = next((r for r in reversed(refs) if g.kind(r) == "L"))
        return (Rule(kind, (*(r for r in refs if r != line), line)),)
    if kind in "HV" and g.kind(refs[0]) == "L":
        return tuple(Rule(kind, (r,)) for r in refs)
    if kind in ("COIN", "MID", "CONC"):
        refs = list(_ordered(g, refs)) if len(refs) == 2 else refs
    elif any(r[0] < 0 for r in refs):                       # so với trục toạ độ
        refs.sort(key=lambda r: r[0] >= 0)
    return tuple(Rule(kind, (refs[0], r)) for r in refs[1:])


# ------------------------------------------------------------------ kích thước: đo, tạo, bố trí
def _spot(g, p):
    return (g.X[p], g.X[p + 1])


def _pair(g, at):
    """2 điểm mà DIST / DX / DY đo giữa chúng."""
    if len(at) == 1:
        p, q = g.line(at[0])
        return _spot(g, p), _spot(g, q)
    return _spot(g, g.point(at[0])), _spot(g, g.point(at[1]))


def _foot(p, a, b):
    u = sk.unit(sk.sub(b, a))
    return sk.add(a, sk.mul(u, sk.dot(sk.sub(p, a), u)))


def _measure(g, rule) -> float:
    k, at = rule.kind, rule.at
    kinds = [g.kind(r) for r in at]
    if k in ("DIA", "RAD") and kinds == ["R"]:
        return g.X[g.rad[at[0][0]]] * (2 if k == "DIA" else 1)
    if k == "ANG" and kinds == ["L", "L"]:
        return math.degrees(abs(_between(g.X, *g.line(at[0]), *g.line(at[1]))))
    if k in ("DIST", "DX", "DY") and len(at) in (1, 2):
        if len(at) == 2 and "L" in kinds and k == "DIST":
            pt, ln = at if kinds[1] == "L" else at[::-1]
            if ln[0] < 0 or kinds != ["L", "L"]:
                a = _spot(g, g.line(pt)[0]) if g.kind(pt) == "L" else _spot(g, g.point(pt))
                a, b = a, [_spot(g, x) for x in g.line(ln)]
            else:
                a, b = _spot(g, g.line(ln)[0]), [_spot(g, x) for x in g.line(pt)]
            return dist(a, _foot(a, *b))
        if (len(at) == 1) == (kinds == ["L"]) and not (len(at) == 2 and "L" in kinds):
            a, b = _pair(g, at)
            return dist(a, b) if k == "DIST" else abs(b[k == "DY"] - a[k == "DY"])
    raise SketchError("Ràng buộc không hợp với các nét đã chọn.")


def measure(curves, rule: Rule) -> float:
    """Số đo hiện tại (mm hoặc độ), làm tròn sạch."""
    return round(_measure(_geo(_tuples(curves)), rule), 8) + 0.0


def make_dim(curves, refs, cursor) -> Rule | None:
    """Kích thước hợp với thứ đã chọn và chỗ con trỏ, như Smart Dimension. Không đo được thì None."""
    curves = _tuples(curves)
    g = _geo(curves)
    refs = list(dict.fromkeys(refs))
    cursor = sk.P(*cursor)
    try:
        kinds = [g.kind(r) for r in refs]
    except SketchError:
        return None
    if all(r[0] < 0 for r in refs) or len(refs) > 2:
        return None

    def done(kind, at):
        v = measure(curves, Rule(kind, tuple(at)))
        return Rule(kind, tuple(at), v, cursor) if v > 1e-6 else None

    def linear(at):
        """Chỗ kéo quyết định: trên / dưới 2 điểm thì đo ngang, 2 bên thì đo dọc, còn lại đo thẳng."""
        a, b = _pair(g, at)
        dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
        if len(at) == 1 and min(dx, dy) < 1e-6:
            return done("DIST", at)
        if dy < 1e-6 or dx < 1e-6:
            return done("DX" if dy < 1e-6 else "DY", at)
        inx = min(a[0], b[0]) <= cursor[0] <= max(a[0], b[0])
        iny = min(a[1], b[1]) <= cursor[1] <= max(a[1], b[1])
        return done("DIST" if inx == iny else "DX" if inx else "DY", at)

    if kinds == ["L"]:
        return linear(refs)
    if kinds == ["R"]:
        return done("DIA" if curves[refs[0][0]][0] == "C" else "RAD", refs)
    if len(refs) != 2:
        return None
    if "L" not in kinds:
        return linear(refs)
    if kinds != ["L", "L"]:
        return done("DIST", refs)
    la, lb = ([_spot(g, p) for p in g.line(r)] for r in refs)
    ua, ub = sk.unit(sk.sub(la[1], la[0])), sk.unit(sk.sub(lb[1], lb[0]))
    if abs(sk.cross(ua, ub)) < 1e-6:
        return done("DIST", refs)
    x = sk.meet(("L", *la), ("L", *lb), True, True)[0]
    w = sk.sub(cursor, x)
    side = [sk.cross(w, ub) / sk.cross(ua, ub) < 0, sk.cross(ua, w) / sk.cross(ua, ub) < 0]     # con trỏ ở góc nào trong 4 góc
    if any(s and r[0] < 0 for s, r in zip(side, refs)):      # trục toạ độ không đảo chiều được: lấy góc đối đỉnh, bằng nhau
        side = [not s for s in side]
    return done("ANG", [(r[0], "r") if s else (r if r[0] < 0 else (r[0], "")) for r, s in zip(refs, side)])


def _text(rule, value) -> str:
    s = f"{value:.3f}".rstrip("0").rstrip(".")
    s = {"DIA": "Ø", "RAD": "R"}.get(rule.kind, "") + s + ("°" if rule.kind == "ANG" else "")
    return f"({s})" if rule.driven else s


def _upright(u) -> float:
    """Độ nghiêng của chữ dọc theo hướng u, luôn đọc được từ dưới hoặc từ bên phải."""
    a = math.degrees(math.atan2(u[1], u[0]))
    while a > 90 + 1e-6:
        a -= 180
    while a <= -90 + 1e-6:
        a += 180
    return a


def layout(curves, rule: Rule, px: float) -> Layout:
    """Đường gióng, đường kích thước, mũi tên và chữ. px: số mm ứng với 1 điểm ảnh."""
    g = _geo(_tuples(curves))
    label = _text(rule, _measure(g, rule))
    if rule.kind == "ANG":
        return _layout_angle(g, rule, px, label)
    if rule.kind in ("DIA", "RAD"):
        return _layout_round(g, rule, px, label)
    kinds = [g.kind(r) for r in rule.at]
    if len(rule.at) == 2 and "L" in kinds:
        spans = [[_spot(g, p) for p in g.line(r)] if t == "L" else [_spot(g, g.point(r))] for r, t in zip(rule.at, kinds)]
        base = spans[1] if kinds[1] == "L" and not (rule.at[1][0] < 0 and kinds[0] == "L") else spans[0]
        n = sk.perp(sk.unit(sk.sub(base[1], base[0])))
        for k, r in enumerate(rule.at):                       # trục toạ độ coi như chỉ có gốc
            if r[0] < 0 and kinds[k] == "L":
                spans[k] = [(0.0, 0.0)]
    else:
        a, b = _pair(g, rule.at)
        spans = [[a], [b]]
        n = {"DX": (1.0, 0.0), "DY": (0.0, 1.0)}.get(rule.kind) or sk.unit(sk.sub(b, a))
    if sk.dot(sk.sub(spans[1][0], spans[0][0]), n) < 0:
        n = sk.mul(n, -1)
    side = sk.perp(n)
    pos = rule.pos or sk.add(sk.mul(sk.add(spans[0][0], spans[1][0]), 0.5), sk.mul(side, 25 * px))
    out = Layout(text=pos, angle=_upright(n), label=label)
    tips = []
    for pts in spans:
        tip = sk.add(pos, sk.mul(n, sk.dot(sk.sub(pts[0], pos), n)))
        tips.append(tip)
        along = sorted(sk.dot(sk.sub(p, tip), side) for p in pts)
        if along[0] > 0 or along[-1] < 0:                     # đường kích thước nằm ngoài vật: kẻ đường gióng
            near = along[0] if along[0] > 0 else along[-1]
            s = 1 if near > 0 else -1
            if abs(near) > 3 * px:
                out.lines.append((sk.add(tip, sk.mul(side, near - s * 2 * px)), sk.add(tip, sk.mul(side, -s * 5 * px))))
    _dim_line(out, tips, n, pos, px, label)
    return out


def _room(label) -> float:
    return 7 * len(label) + 8                                 # bề rộng chữ, điểm ảnh


def _dim_line(out, tips, n, pos, px, label):
    """Đường kích thước nối 2 đỉnh mũi tên và vươn tới chữ; hẹp quá thì mũi tên lật ra ngoài."""
    a, b = (sk.dot(sk.sub(t, tips[0]), n) for t in tips)
    t = sk.dot(sk.sub(pos, tips[0]), n)
    inside = a - 1e-9 <= t <= b + 1e-9
    tight = (b - a) / px < 26 + (_room(label) if inside else 0)
    tail = 16 * px if tight else 0.0
    lo, hi = min(a - tail, t), max(b + tail, t)
    out.lines.append((sk.add(tips[0], sk.mul(n, lo)), sk.add(tips[0], sk.mul(n, hi))))
    s = -1 if tight else 1
    out.arrows += [(tips[0], sk.mul(n, -s)), (tips[1], sk.mul(n, s))]


def _layout_round(g, rule, px, label) -> Layout:
    i = rule.at[0][0]
    c = g.curves[i]
    m, r = c[1], c[2]
    pos = rule.pos or sk.polar(m, r + 25 * px, math.pi / 4 if c[0] == "C" else c[3] + c[4] / 2)
    d = dist(m, pos)
    u = sk.unit(sk.sub(pos, m)) if d > 1e-9 else (1.0, 0.0)
    out = Layout(text=pos, angle=_upright(u), label=label)
    tip = sk.add(m, sk.mul(u, r))
    back = 0.0
    if c[0] == "A" and rule.kind == "RAD" and not _on_curve(c, tip) and _on_curve(c, sk.sub(sk.mul(m, 2), tip)):
        u, tip, back = sk.mul(u, -1), sk.sub(sk.mul(m, 2), tip), -d      # chữ ở phía bên kia tâm: đường dẫn đi xuyên qua tâm
    if c[0] == "A" and rule.kind == "RAD":
        q = sk.at(c, sk.param(c, tip))
        if dist(q, tip) > 1e-6:                                # chữ nằm ngoài góc quét: vẽ nối dài cung tới đó
            a, b = sk.angle(m, q), sk.angle(m, tip)
            turn = (b - a + math.pi) % TAU - math.pi
            out.arcs.append(("A", m, r, (a if turn > 0 else b) % TAU, abs(turn)))
    if rule.kind == "DIA":
        far = sk.add(m, sk.mul(u, -r))
        _dim_line(out, [far, tip], u, pos, px, label)
        return out
    far = r if back else max(r, d)
    out.lines.append((sk.add(m, sk.mul(u, back)), sk.add(m, sk.mul(u, far))))
    out.arrows.append((tip, u if r / px >= 14 or far <= r else sk.mul(u, -1)))
    return out


def _layout_angle(g, rule, px, label) -> Layout:
    la, lb = ([_spot(g, p) for p in g.line(r)] for r in rule.at)
    ua, ub = sk.unit(sk.sub(la[1], la[0])), sk.unit(sk.sub(lb[1], lb[0]))
    if abs(sk.cross(ua, ub)) < 1e-9:                           # 2 đường song song (0° / 180°): chỉ ghi số
        return Layout(text=rule.pos or la[1], label=label)
    x = sk.meet(("L", *la), ("L", *lb), True, True)[0]
    if sk.cross(ua, ub) < 0:
        la, lb, ua, ub = lb, la, ub, ua
    a0 = sk.angle(ua)
    size = (sk.angle(ub) - a0) % TAU
    pos = rule.pos or sk.polar(x, max(40 * px, min(dist(*la), dist(*lb)) / 2), a0 + size / 2)
    if sk.dot(sk.sub(pos, x), sk.add(ua, ub)) < 0 and size < math.pi - 1e-6:       # chữ ở phía đối đỉnh: vẽ góc đối đỉnh
        a0 += math.pi
        ua, ub = sk.mul(ua, -1), sk.mul(ub, -1)
    r = max(dist(pos, x), 6 * px)
    t = sk.angle(x, pos)
    out = Layout(text=pos, angle=_upright((-math.sin(t), math.cos(t))), label=label)
    for u, ln in ((ua, la), (ub, lb)):                         # nét gióng từ đầu đường tới cung kích thước
        s = sorted(sk.dot(sk.sub(p, x), u) for p in ln)
        if r > s[1] + 3 * px:
            out.lines.append((sk.add(x, sk.mul(u, max(s[1], 0.0) + 2 * px)), sk.add(x, sk.mul(u, r + 5 * px))))
        elif r < s[0] - 3 * px:
            out.lines.append((sk.add(x, sk.mul(u, s[0] - 2 * px)), sk.add(x, sk.mul(u, r - 5 * px))))
    off = (t - a0) % TAU
    inside = off <= size
    tight = size * r / px < 26 + (_room(label) if inside else 0)
    tail = min(16 * px / r, 0.5) if tight else 0.0
    lo, hi = -tail, size + tail
    if not inside:
        if off - size <= TAU - off:
            hi = max(hi, off)
        else:
            lo = min(lo, off - TAU)
    out.arcs.append(("A", x, r, (a0 + lo) % TAU, hi - lo))
    s = -1 if tight else 1
    out.arrows += [(sk.polar(x, r, a0), sk.mul(sk.perp(ua), -s)), (sk.polar(x, r, a0 + size), sk.mul(sk.perp(ub), s))]
    return out
