"""Nét vẽ 2D (đoạn thẳng, cung, đường tròn) dùng khi đổi file 3D thành bản vẽ – xem step_drawing.py.

Có 2 việc: gộp đoạn thẳng vụn thành cung / tròn thật (fit_loop), và vẽ lại trọn nét của hốc, nét vát bị chỗ khác
cắt ngang (close_loops, close_edges) để dao chạy được 1 vòng liền mà khối sau gia công không đổi.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely import make_valid
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

FIT_TOL = 0.02              # sai lệch cho phép khi gộp đoạn thẳng vụn thành cung (mm)
MAX_STEP = math.radians(31)  # 1 đoạn thẳng chắn góc lớn hơn thế này thì là cạnh thật, không phải cung
MAX_SAG = 0.05              # cung được phình xa đoạn thẳng nó thay thế tối đa bấy nhiêu (mm)
SAG = 0.005                 # cung đổi thành đa giác lệch tối đa bấy nhiêu (mm)
EDGE_OVER = 2.0             # nét hốc hở ở mép phôi vẽ vượt ra ngoài phôi bấy nhiêu để dao ăn hết mép (mm)
SLACK = 0.03                # nới vùng cho phép bấy nhiêu khi kiểm nét nối (mm)
TOOLS = (1.0, 0.75)         # nét vẽ thêm phải cho dao đi vào được: ưu tiên dao phi 2, không được mới tới phi 1.5
FLARE_R = 2.0               # góc lượn chuyển tiếp ở chỗ hốc giao với lỗ: bán kính tối đa (mm) …
FLARE_LEN = 3.0             # … cách chỗ giao tối đa (mm) …
FLARE_AREA = 0.6            # … và phần vật liệu để lại khi vẽ thẳng qua, mỗi chỗ (mm²)
ACUTE = math.radians(110)   # nối 2 cạnh mà phải ngoặt gắt hơn thế thì ra mũi nhọn, không ai vẽ vậy
POOR = 5.0                  # cách nối có giá từ mức này trở lên là nối gượng (gạch chéo, mũi nhọn)
JOG = 0.8                   # 2 góc lượn cách nhau dưới mức này là chỗ 2 lỗ chồng lên nhau (mm)
MET_OFF = 0.25              # nét thủng cách chỗ hốc 2 mặt gặp nhau dưới mức này là chạy theo thành hốc (mm)
MIN_CHAIN = 0.15            # cạnh thật ngắn hơn thế là vụn do phép khối, không dùng để dựng nét (mm)


@dataclass
class Loop:
    """Một nét kín: danh sách ('L', p0, p1) / ('A', tâm, r, góc đầu, góc quét) hoặc [('C', tâm, r)].

    raw: các cạnh gốc trước khi gộp – cần khi phải biết cạnh nào là thành thật (close_loops)."""
    segs: list
    raw: list | None = field(default=None, repr=False, compare=False)

    def points(self, deg: float = 3.0) -> np.ndarray:
        out = []
        for s in self.segs:
            if s[0] == "L":
                out.append(s[1])
            elif s[0] == "A":
                _, c, r, a0, sweep = s
                step = min(math.radians(deg), 2 * math.acos(1 - min(1.0, SAG / r)))     # cung lớn: chia mịn hơn
                n = max(2, int(abs(sweep) / step) + 1)
                out += [(c[0] + r * math.cos(a), c[1] + r * math.sin(a))
                        for a in a0 + sweep * np.arange(n) / n]
            else:
                _, c, r = s
                out += [(c[0] + r * math.cos(a), c[1] + r * math.sin(a))
                        for a in np.linspace(0, 2 * math.pi, 120, endpoint=False)]
        return np.array(out, float)

    def valid(self) -> bool:
        pts = self.points(0.25)         # chia mịn: cung lấn qua đoạn bên cạnh vài phần trăm mm cũng phải thấy
        return len(pts) >= 3 and Polygon(pts).is_valid

    def polygon(self) -> Polygon:
        """Luôn trả về đa giác hợp lệ (nét tự chạm rất nhỏ làm phép gộp hình của shapely báo lỗi)."""
        p = Polygon(self.points())
        if p.is_valid:
            return p
        parts = [g for g in getattr(make_valid(p), "geoms", [make_valid(p)]) if g.geom_type.endswith("Polygon")]
        parts = [q for g in parts for q in getattr(g, "geoms", [g])]
        return max(parts, key=lambda q: q.area) if parts else Polygon()


# ------------------------------------------------------------------ đoạn hình học
def _end(s):
    if s[0] == "L":
        return s[2]
    _, c, r, a0, sweep = s
    return (c[0] + r * math.cos(a0 + sweep), c[1] + r * math.sin(a0 + sweep))


def _start(s):
    if s[0] == "L":
        return s[1]
    _, c, r, a0, _ = s
    return (c[0] + r * math.cos(a0), c[1] + r * math.sin(a0))


def _reverse(s):
    if s[0] == "L":
        return ("L", s[2], s[1])
    if s[0] == "A":
        return ("A", s[1], s[2], s[3] + s[4], -s[4])
    return s


def _circle3(p, q, r):
    """Đường tròn qua 3 điểm -> (tâm, bán kính) hoặc None nếu thẳng hàng."""
    ax, ay = q[0] - p[0], q[1] - p[1]
    bx, by = r[0] - p[0], r[1] - p[1]
    d = 2 * (ax * by - ay * bx)
    if abs(d) < 1e-9:
        return None
    ux = (by * (ax * ax + ay * ay) - ay * (bx * bx + by * by)) / d
    uy = (ax * (bx * bx + by * by) - bx * (ax * ax + ay * ay)) / d
    return (p[0] + ux, p[1] + uy), math.hypot(ux, uy)


def _fit(pts, tol):
    """Các điểm liên tiếp có nằm trên 1 cung không -> ('A', tâm, r, góc đầu, góc quét) hoặc None."""
    got = _circle3(pts[0], pts[len(pts) // 2], pts[-1] if math.dist(pts[0], pts[-1]) > FIT_TOL
                   else pts[2 * len(pts) // 3])
    if got is None:
        return None
    c, r = got
    if r > 1e4 or any(abs(math.dist(c, p) - r) > tol for p in pts):
        return None
    angles = [math.atan2(p[1] - c[1], p[0] - c[0]) for p in pts]
    steps = [(b - a + math.pi) % (2 * math.pi) - math.pi for a, b in zip(angles, angles[1:])]
    if not (all(s > 0 for s in steps) or all(s < 0 for s in steps)):
        return None
    if max(abs(s) for s in steps) > MAX_STEP or abs(sum(steps)) > 2 * math.pi + 1e-6:
        return None
    # đầu mút nằm trên cung chưa đủ: cạnh thẳng dài cạnh góc bo sẽ bị uốn cong theo cung rất lớn
    if r * (1 - math.cos(max(abs(s) for s in steps) / 2)) > MAX_SAG:
        return None
    return ("A", c, r, angles[0], sum(steps))


def _same_circle(a, b) -> bool:
    return math.dist(a[1], b[1]) < FIT_TOL and abs(a[2] - b[2]) < FIT_TOL


def simplify_loop(segs: list, closed: bool = True, tol: float = FIT_TOL) -> list:
    """Gộp đoạn thẳng vụn thành cung, nối các cung cùng tâm, nối đoạn thẳng hàng; đủ 360° -> đường tròn."""
    if len(segs) == 1 and segs[0][0] == "C":
        return segs
    segs = list(segs)
    # xoay danh sách để điểm bắt đầu không nằm giữa 1 cung
    if closed:
        for k in range(len(segs)):
            a, b = segs[k - 1], segs[k]
            if a[0] == "L" and b[0] == "L":
                u, v = np.subtract(a[2], a[1]), np.subtract(b[2], b[1])
                turn = abs(math.atan2(u[0] * v[1] - u[1] * v[0], u @ v))
                if turn > MAX_STEP:
                    segs = segs[k:] + segs[:k]
                    break
            elif a[0] != b[0]:
                segs = segs[k:] + segs[:k]
                break
    out, i = [], 0
    while i < len(segs):
        if segs[i][0] != "L":
            out.append(segs[i])
            i += 1
            continue
        best, j = None, i + 3                       # cần ít nhất 3 đoạn liên tiếp mới coi là cung
        while j <= len(segs) and all(s[0] == "L" for s in segs[i:j]):
            arc = _fit([segs[i][1]] + [s[2] for s in segs[i:j]], tol)
            if arc is None:
                break
            best, j = (arc, j), j + 1
        if best:
            out.append(best[0])
            i = best[1]
        else:
            out.append(segs[i])
            i += 1
    merged: list = []
    for s in out:
        if merged:
            m = _merge(merged[-1], s)
            if m:
                merged[-1] = m
                continue
        merged.append(s)
    if closed and len(merged) > 1:
        m = _merge(merged[-1], merged[0])
        if m:
            merged = [m] + merged[1:-1]
    if closed and len(merged) == 1 and merged[0][0] == "A" and abs(abs(merged[0][4]) - 2 * math.pi) < 0.01:
        return [("C", merged[0][1], merged[0][2])]
    return merged


def fit_loop(segs: list) -> Loop:
    """Gộp cung nhưng không để nét tự cắt: cung nội suy phình qua đoạn bên cạnh thì nội suy chặt hơn,
    vẫn không được thì giữ nguyên các đoạn gốc."""
    for tol in (FIT_TOL, FIT_TOL / 4):
        loop = Loop(simplify_loop(segs, tol=tol))
        if loop.valid():
            return loop
    return Loop(list(segs))


def _merge(a, b):
    if a[0] == "A" and b[0] == "A" and _same_circle(a, b) and a[4] * b[4] > 0 \
            and math.dist(_end(a), _start(b)) < FIT_TOL and abs(a[4] + b[4]) <= 2 * math.pi + 0.01:
        return ("A", a[1], a[2], a[3], a[4] + b[4])
    if a[0] == "L" and b[0] == "L":
        u, v = np.subtract(a[2], a[1]), np.subtract(b[2], b[1])
        if u @ v > 0 and abs(u[0] * v[1] - u[1] * v[0]) < 1e-6 * np.linalg.norm(u) * np.linalg.norm(v):
            return ("L", a[1], b[2])
    return None


# ------------------------------------------------------------------ dựng lại biên phay được
def _mid(s):
    if s[0] == "L":
        return ((s[1][0] + s[2][0]) / 2, (s[1][1] + s[2][1]) / 2)
    _, c, r, a0, sweep = s
    return (c[0] + r * math.cos(a0 + sweep / 2), c[1] + r * math.sin(a0 + sweep / 2))


def _line_cross(a, b):
    """Giao điểm 2 đường thẳng kéo dài của 2 đoạn ('L', p0, p1); song song -> None."""
    u, v = np.subtract(a[2], a[1]), np.subtract(b[2], b[1])
    d = u[0] * v[1] - u[1] * v[0]
    if abs(d) < 1e-6 * np.linalg.norm(u) * np.linalg.norm(v):
        return None
    w = np.subtract(b[1], a[1])
    t = (w[0] * v[1] - w[1] * v[0]) / d
    return (a[1][0] + t * u[0], a[1][1] + t * u[1])


def complete_loop(loop: Loop, deeper) -> list:
    """Biên hốc nông bị hốc sâu hơn cắt ngang -> vẽ lại trọn vẹn để dao phay được.

    deeper: vùng (shapely) đằng nào cũng bị phay sâu hơn. Biên mới chỉ được khác biên cũ ở trong vùng đó,
    nên khối sau phay không đổi. Trả về danh sách nét (1 hốc có thể tách thành nhiều đường tròn).
    """
    if deeper.is_empty or loop.segs[0][0] == "C":
        return [loop]
    old = loop.polygon()
    allowed = deeper.buffer(0.03)
    edge = deeper.boundary
    # đoạn "thật" là đoạn không chạy dọc theo mép hốc sâu
    real = [edge.distance(Point(_mid(s))) > FIT_TOL for s in loop.segs]
    if all(real) or not any(real):
        return [loop]

    def same_cut(new) -> bool:
        return new.is_valid and new.symmetric_difference(old).difference(allowed).area < 0.05

    # 1) các cung thật đều là 1 phần của đường tròn trọn vẹn
    circles: list = []
    for s, keep in zip(loop.segs, real):
        if keep and s[0] == "A" and not any(_same_circle(s, c) for c in circles):
            if Point(s[1]).buffer(s[2], 64).difference(old).difference(allowed).area < 0.05:
                circles.append(s)
    if circles:
        loops = [Loop([("C", s[1], s[2])]) for s in circles]
        if same_cut(unary_union([lp.polygon() for lp in loops])):
            return loops

    # 2) thay từng đoạn chạy dọc hốc sâu bằng góc kéo dài (khôi phục góc vuông) hoặc 1 đoạn thẳng
    k = real.index(True)
    segs, flags = loop.segs[k:] + loop.segs[:k], real[k:] + real[:k]
    i = 0
    while i < len(segs):
        if flags[i]:
            i += 1
            continue
        j = i
        while j < len(segs) and not flags[j]:
            j += 1
        a, b = segs[i - 1], segs[j % len(segs)]
        p, q = _end(a), _start(b)
        options = []
        if a[0] == "L" and b[0] == "L":
            x = _line_cross(a, b)
            if x is not None:
                options.append([("L", p, x), ("L", x, q)])
        options.append([("L", p, q)])
        for new in options:
            trial = Loop(segs[:i] + new + segs[j:])
            if len(trial.points()) >= 3 and same_cut(trial.polygon()):
                segs, flags = trial.segs, flags[:i] + [True] * len(new) + flags[j:]
                j = i + len(new)
                break
        i = j
    return [fit_loop(segs)]


# ------------------------------------------------------------------ nối các mảnh thành nét trọn
def _length(s) -> float:
    return math.dist(s[1], s[2]) if s[0] == "L" else s[2] * abs(s[4])


def _heading(s, at_end: bool) -> tuple[float, float]:
    """Hướng chạy của nét tại đầu / cuối đoạn."""
    if s[0] == "L":
        d = math.dist(s[1], s[2]) or 1.0
        return (s[2][0] - s[1][0]) / d, (s[2][1] - s[1][1]) / d
    a, k = s[3] + (s[4] if at_end else 0.0), 1.0 if s[4] > 0 else -1.0
    return -math.sin(a) * k, math.cos(a) * k


def _trace(segs) -> list:
    """Các điểm trên chuỗi đoạn, kể cả 2 đầu."""
    pts = []
    for s in segs:
        if s[0] == "L":
            pts += [s[1], s[2]]
        else:
            _, c, r, a0, sweep = s
            n = max(2, int(abs(sweep) / math.radians(5)) + 1)
            pts += [(c[0] + r * math.cos(a), c[1] + r * math.sin(a)) for a in a0 + sweep * np.linspace(0, 1, n + 1)]
    return pts


def _straight(p, q) -> list:
    return [("L", p, q)] if math.dist(p, q) > 1e-6 else []


def _corner(p, x, q, r: float) -> list:
    """p -> x -> q, góc tại x bo bán kính r (0 = góc nhọn). Không đủ chỗ bo -> []."""
    if not r:
        return _straight(p, x) + _straight(x, q)
    u, v = np.subtract(x, p), np.subtract(q, x)
    lu, lv = np.linalg.norm(u), np.linalg.norm(v)
    if lu < 1e-6 or lv < 1e-6:
        return []
    u, v = u / lu, v / lv
    turn = math.atan2(u[0] * v[1] - u[1] * v[0], u @ v)
    back = r * math.tan(abs(turn) / 2)
    if abs(turn) < 0.01 or back > min(lu, lv) + 1e-6:
        return []
    side = 1.0 if turn > 0 else -1.0
    a = np.asarray(x, float) - u * back
    c = a + side * r * np.array([-u[1], u[0]])
    arc = ("A", (float(c[0]), float(c[1])), r, math.atan2(a[1] - c[1], a[0] - c[0]), turn)
    return _straight(p, _start(arc)) + [arc] + _straight(_end(arc), q)


def _on_ray(p, u, q) -> float | None:
    """Khoảng cách từ p tới q dọc theo hướng u; None nếu q không nằm trên tia."""
    w = (q[0] - p[0], q[1] - p[1])
    s = w[0] * u[0] + w[1] * u[1]
    return s if s > -FIT_TOL and abs(w[0] * u[1] - w[1] * u[0]) < FIT_TOL else None


def _sizes(r: float) -> list[float]:
    """Các bán kính bo để thử, từ góc bo của chính hốc xuống dao nhỏ nhất."""
    return sorted({t for t in (r, *TOOLS, *(k / 2 for k in range(2, int(2 * r) + 1))) if t <= r}, reverse=True)


def _is_flare(s) -> bool:
    """Góc lượn lồi của vật liệu (nét chạy ngược chiều kim đồng hồ quanh hốc / lỗ mà cung quay phải), bán kính nhỏ."""
    return s[0] == "A" and s[4] < 0 and s[2] <= FLARE_R + FIT_TOL


def _trim(chain: list) -> tuple[list, list, list]:
    """Bỏ góc lượn chuyển tiếp ở 2 đầu chuỗi cạnh thật (chỗ mép hốc lượn ra để gặp lỗ).

    Trả về (chuỗi còn lại, phần bỏ ở đầu, phần bỏ ở cuối). Góc lượn này là góc lồi của vật liệu (cung quay phải khi
    hốc nằm bên trái nét); góc bo của chính hốc quay trái nên không bị đụng tới."""
    def flare(segs) -> int:                     # số đoạn phải bỏ tính từ đầu danh sách
        far, count = 0.0, 0
        for k, q in enumerate(segs[:-1]):
            if far > FLARE_LEN:
                break
            if _is_flare(q) and q[2] ** 2 * (math.sin(-q[4]) * (1 - math.cos(q[4]) / 2) + q[4] / 2) < FLARE_AREA:
                count = k + 1               # vật liệu để lại giữa cung và cạnh kéo thẳng không đáng kể
            far += _length(q)
        return count

    head = flare(chain)
    rest = chain[head:]
    tail = flare(rest[::-1])
    cut = len(rest) - tail
    return rest[:cut], chain[:head], rest[cut:]


def _links(a, b, r: float):
    """Các cách nối cuối đoạn a với đầu đoạn b: [(giá, các đoạn nối)], giá thấp = giống nét người vẽ hơn."""
    p, q, u, v = _end(a), _start(b), _heading(a, True), _heading(b, False)
    gap = math.dist(p, q) / 50
    if gap < FIT_TOL / 50:
        yield 0.0, []
        return
    if a[0] == b[0] == "A" and _same_circle(a, b) and a[4] * b[4] > 0:        # 2 mẩu của cùng 1 cung
        t0, t1 = (math.atan2(z[1] - a[1][1], z[0] - a[1][0]) for z in (p, q))
        yield gap, [("A", a[1], a[2], t0, (t1 - t0) % (2 * math.pi) if a[4] > 0 else -((t0 - t1) % (2 * math.pi)))]
    dot, cross = u[0] * v[0] + u[1] * v[1], u[0] * v[1] - u[1] * v[0]
    if dot > 0.99999 and _on_ray(p, u, q) is not None:                        # 2 mẩu của cùng 1 cạnh thẳng
        yield gap, [("L", p, q)]
    # góc bo bị cắt dở: cho cung chạy tiếp tới khi thẳng hướng với cạnh kia
    if a[0] == "A" and a[4] * cross > 0:
        arc = ("A", a[1], a[2], a[3] + a[4], math.atan2(cross, dot))
        s = _on_ray(_end(arc), v, q)
        if s is not None:
            yield 0.5 + gap, [arc] + _straight(_end(arc), q)
    if b[0] == "A" and b[4] * cross > 0:
        t = math.atan2(cross, dot)
        arc = ("A", b[1], b[2], b[3] - t, t)
        if _on_ray(p, u, _start(arc)) is not None:
            yield 0.5 + gap, _straight(p, _start(arc)) + [arc]
    if a[0] == b[0] == "A" and abs(a[2] - b[2]) < FIT_TOL and a[4] * b[4] > 0 and math.dist(a[1], b[1]) > FIT_TOL:
        d = _heading(("L", a[1], b[1]), True)                                 # 2 góc bo cùng cỡ, cạnh giữa mất hẳn
        t0 = math.atan2(u[0] * d[1] - u[1] * d[0], u[0] * d[0] + u[1] * d[1])
        t1 = math.atan2(d[0] * v[1] - d[1] * v[0], d[0] * v[0] + d[1] * v[1])
        if t0 * a[4] > -1e-6 and t1 * a[4] > -1e-6:
            a2, b2 = ("A", a[1], a[2], a[3] + a[4], t0), ("A", b[1], b[2], b[3] - t1, t1)
            yield 0.8 + gap, [x for x in (a2,) if abs(t0) > 1e-6] + _straight(_end(a2), _start(b2)) \
                + [x for x in (b2,) if abs(t1) > 1e-6]
    if abs(cross) > 0.02:                                                     # kéo dài 2 cạnh tới góc
        w = (q[0] - p[0], q[1] - p[1])
        s = (w[0] * v[1] - w[1] * v[0]) / cross
        x = (p[0] + s * u[0], p[1] + s * u[1])
        ahead = (q[0] - x[0]) * v[0] + (q[1] - x[1]) * v[1]
        if s > -FIT_TOL and ahead > -FIT_TOL:
            cost = 1.0 + (s + ahead) / 50 + (2.0 if "A" in (a[0], b[0]) else 0.0)
            if abs(math.atan2(cross, dot)) > ACUTE:
                cost += 2 * POOR
            for k, size in enumerate(_sizes(r) if cross > 0 else ()):
                rounded = _corner(p, x, q, size)    # góc của hốc: dao tròn nên phải bo
                if rounded:
                    yield cost + 0.02 * k, rounded
            yield cost + (0.4 if cross > 0 else 1.4), _corner(p, x, q, 0.0)      # góc lõm: hay là 2 hốc khác nhau
    high = u[0] * (q[1] - p[1]) - u[1] * (q[0] - p[0])
    if dot < -0.99999 and high > 2 * TOOLS[-1] - FIT_TOL:                     # 2 cạnh song song: quay đầu ở chỗ trống
        ahead = max(0.0, (q[0] - p[0]) * u[0] + (q[1] - p[1]) * u[1])
        for k, size in enumerate(sorted({min(t, high / 2) for t in _sizes(r)}, reverse=True)):
            far = ahead + size
            a1 = (p[0] + far * u[0], p[1] + far * u[1])
            b1 = (a1[0] - u[1] * high, a1[1] + u[0] * high)
            m = ((a1[0] + b1[0]) / 2, (a1[1] + b1[1]) / 2)
            one, two = _corner(p, a1, m, size), _corner(m, b1, q, size)
            if one and two:
                yield 2.0 + 0.05 * k + far / 50, one + two
    yield POOR + 2 * gap, [("L", p, q)]


def _assign(cost: np.ndarray) -> list[int]:
    """Ghép cặp tổng giá nhỏ nhất (thuật toán Hungary): hàng i ghép với cột nào."""
    n = len(cost)
    u, v, match, way = np.zeros(n + 1), np.zeros(n + 1), np.zeros(n + 1, int), np.zeros(n + 1, int)
    for i in range(1, n + 1):
        match[0], j0 = i, 0
        low, used = np.full(n + 1, np.inf), np.zeros(n + 1, bool)
        while match[j0]:
            used[j0] = True
            i0 = match[j0]
            cur = np.r_[np.inf, cost[i0 - 1] - u[i0] - v[1:]]
            better = ~used & (cur < low)
            low[better], way[better] = cur[better], j0
            j1 = int(np.where(used, np.inf, low).argmin())
            delta = low[j1]
            u[match[used]] += delta
            v[used] -= delta
            low[~used] -= delta
            j0 = j1
        while j0:
            j1 = way[j0]
            match[j0], j0 = match[j1], j1
    out = [0] * n
    for j in range(1, n + 1):
        out[match[j] - 1] = j - 1
    return out


@dataclass
class Frame:
    """Vùng ngoài phôi: hốc hở ở mép phôi được vẽ tràn ra đây."""
    plate: Polygon
    rect: tuple = ()
    ring: object = None

    def __post_init__(self):
        x0, y0, x1, y1 = self.plate.bounds
        self.rect = (x0 - EDGE_OVER, y0 - EDGE_OVER, x1 + EDGE_OVER, y1 + EDGE_OVER)
        self.ring = box(x0 - 2 * EDGE_OVER, y0 - 2 * EDGE_OVER, x1 + 2 * EDGE_OVER,
                        y1 + 2 * EDGE_OVER).difference(self.plate)

    def loop(self) -> Loop:
        x0, y0, x1, y1 = self.rect
        c = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        return Loop([("L", p, q) for p, q in zip(c, c[1:] + c[:1])])

    def _hit(self, p, u):
        """Điểm tia p + t.u chạm khung, kèm vị trí dọc khung (0..4, ngược chiều kim đồng hồ từ góc trái-dưới)."""
        x0, y0, x1, y1 = self.rect
        ts = [((x1 if u[0] > 0 else x0) - p[0]) / u[0]] if abs(u[0]) > 1e-9 else []
        ts += [((y1 if u[1] > 0 else y0) - p[1]) / u[1]] if abs(u[1]) > 1e-9 else []
        t = min(ts)
        x, y = p[0] + t * u[0], p[1] + t * u[1]
        if abs(y - y0) < 1e-6:
            return (x, y), (x - x0) / (x1 - x0)
        if abs(x - x1) < 1e-6:
            return (x, y), 1 + (y - y0) / (y1 - y0)
        if abs(y - y1) < 1e-6:
            return (x, y), 2 + (x1 - x) / (x1 - x0)
        return (x, y), 3 + (y1 - y) / (y1 - y0)

    def link(self, a, b) -> list:
        """Nối vòng ra ngoài phôi. Hốc nằm bên trái nét nên luôn đi ngược chiều kim đồng hồ."""
        p, q, u, v = _end(a), _start(b), _heading(a, True), _heading(b, False)
        (e, ke), (s, ks) = self._hit(p, u), self._hit(q, (-v[0], -v[1]))
        x0, y0, x1, y1 = self.rect
        corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if ks <= ke:
            ks += 4
        pts = [p, e] + [corners[k % 4] for k in range(int(ke) + 1, math.ceil(ks))] + [s, q]
        return [x for i, j in zip(pts, pts[1:]) for x in _straight(i, j)]


def _ccw(lp: Loop) -> list:
    segs = lp.raw or lp.segs
    x, y = np.array([_start(s) for s in segs] if segs[0][0] != "C" else lp.points()).T
    area = float(x @ np.roll(y, -1) - y @ np.roll(x, -1))
    if len(segs) < 3 or abs(area) < 1e-9:
        x, y = Loop(segs).points().T
        area = float(x @ np.roll(y, -1) - y @ np.roll(x, -1))
    return segs if area > 0 else [_reverse(s) for s in reversed(segs)]


def _on_edge(segs, edge) -> np.ndarray:
    """Đoạn nào chạy dọc theo `edge` (đã shapely.prepare): cả 2 đầu lẫn điểm giữa đều nằm trên đó (mẩu góc bo ngắn
    vừa chạm mép lỗ thì điểm giữa cũng đã sát mép)."""
    near = [shapely.dwithin(edge, shapely.points([f(s) for s in segs]), FIT_TOL) for f in (_start, _mid, _end)]
    return near[0] & near[1] & near[2]


def _pieces(segs, cut) -> list[tuple[list, list]]:
    """Tách nét kín thành các chuỗi cạnh thật: [(chuỗi, các đoạn men theo chỗ khác ở ngay sau nó)]."""
    k = next(i for i in range(len(segs)) if not cut[i] and cut[i - 1])
    segs, cut = segs[k:] + segs[:k], np.r_[cut[k:], cut[:k]]
    out: list = []
    for s, c in zip(segs, cut):
        if not c and (not out or out[-1][1]):
            out.append(([], []))
        out[-1][1 if c else 0].append(s)
    merged: list = []
    for chain, tail in out:                     # mẩu cạnh quá ngắn: coi như thuộc chỗ bị cắt
        if sum(map(_length, chain)) < MIN_CHAIN and (merged or len(out) > 1):
            if merged:
                merged[-1][1].extend(chain + tail)
            else:
                out[-1][1].extend(chain + tail)
            continue
        merged.append((chain, tail))
    return merged


def _solve(chains: list, tails: list, room, r: float, frame: Frame | None, owner: list | None = None,
           most: float = math.inf) -> tuple[list[list], dict[int, int], bool]:
    """Nối các chuỗi cạnh thật thành nét kín, đường nối chỉ đi trong vùng `room`.

    Trả về (các nét, những chỗ nối gượng {chuỗi trước: chuỗi sau}, có chỗ phải đi đường cũ men theo chỗ bị cắt –
    `tails` – không).

    owner: mảnh hốc của từng chuỗi – có thì chỉ nối trong cùng 1 mảnh. most: góc vẽ thêm bo tối đa bấy nhiêu."""
    n = len(chains)
    cost, how = np.full((n, n), 1e4), {}
    shapely.prepare(room)
    ring = None if frame is None else frame.ring.buffer(SLACK)
    for i in range(n):
        a = chains[i][-1]
        for j in range(n):
            if owner and owner[i] != owner[j]:
                continue
            b = chains[j][0]
            options = list(_links(a, b, min(most, _fillet([chains[i], chains[j]] if i != j else [chains[i]], r))))
            if ring is not None and shapely.dwithin(ring, Point(_end(a)), FIT_TOL) \
                    and shapely.dwithin(ring, Point(_start(b)), FIT_TOL):
                options.append((3.0, frame.link(a, b)))
            for c, segs in sorted(options, key=lambda o: o[0]):
                if c >= cost[i, j]:
                    break
                if not segs or room.covers(LineString(_trace(segs))):
                    cost[i, j], how[i, j] = c, segs
                    break
    along = set()
    for i, (tail, j) in enumerate(tails):       # đường cũ men theo chỗ bị cắt: luôn dùng được, nhưng xấu
        if j is not None and cost[i, j] > 12:
            cost[i, j], how[i, j] = 12, tail
            along.add((i, j))
    nxt = _assign(cost)
    if any((i, j) not in how for i, j in enumerate(nxt)):
        return [], {}, False
    left, out = set(range(n)), []
    while left:
        i = start = min(left)
        segs: list = []
        while True:
            left.discard(i)
            segs += chains[i] + how[i, nxt[i]]
            i = nxt[i]
            if i == start:
                break
        out.append(segs)
    return out, {i: j for i, j in enumerate(nxt) if cost[i, j] >= POOR}, any((i, j) in along for i, j in enumerate(nxt))


def _fillet(chains, default: float = TOOLS[0]) -> float:
    """Bán kính góc bo hay gặp nhất của các hốc. Nhỏ tới mức dao phi 1.5 cũng không vào thì không theo."""
    found = Counter(round(s[2], 2) for ch in chains for s in ch
                    if s[0] == "A" and math.radians(20) < s[4] < math.radians(120))
    r = found.most_common(1)[0][0] if found else 0.0
    return r if r >= TOOLS[-1] else default


def narrow_spots(region, r: float) -> list[Polygon]:
    """Những chỗ của vùng phay mà dao bán kính r không vào được: khe hẹp, góc bo nhỏ hơn dao."""
    reach = region.buffer(0.02 - r, quad_segs=16).buffer(r, quad_segs=16)
    return [g for g in shapely.get_parts(region.difference(reach)) if g.area > 0.02]


def _even_corners(segs: list, old, room, plate=None, most: float = math.inf) -> list:
    """Bo lại các góc vẽ thêm cho đều với góc bo của chính hốc.

    Lúc nối chỉ bo được trong khoảng từ đầu cạnh thật tới góc nên góc có khi nhỏ hơn hoặc còn nhọn; ở đây cho cung lẹm
    vào cạnh thật một chút. Phần vật liệu để lại tính ngoài `room` (chỗ đằng nào cũng bị cắt): góc đã bo thì không
    đáng kể, góc nhọn thì tối đa bằng 1 góc bo R1 vì để nhọn dao không vào được. Góc nhọn có sẵn (nằm trên biên `old`)
    giữ nguyên, góc nằm ngoài phôi (`plate`) cũng vậy: dao không cắt gì ở đó. most: bo tối đa bấy nhiêu."""
    r, rim = min(most, _fillet([segs])), old.boundary
    k = 0
    while k < len(segs) and len(segs) > 3:
        n = len(segs)
        a, b, c = segs[k - 1], segs[k], segs[(k + 1) % n]
        k += 1
        if a[0] != "L":
            continue
        if b[0] == "A" and c[0] == "L" and 0 < b[4] < math.radians(170) and b[2] < r - 0.01 \
                and max(Point(p).distance(rim) for p in _trace([b])) > FIT_TOL:     # góc có thật thì để nguyên
            x, now, limit, last = _line_cross(a, c), b[2], 0.05, c
        elif b[0] == "L":
            u, v = _heading(a, True), _heading(b, False)
            x, now, limit, last = b[1], 0.0, 0.25, b
            if u[0] * v[1] - u[1] * v[0] < 0.3 or Point(x).distance(rim) < 0.05 \
                    or plate is not None and not plate.covers(Point(x)):
                continue
        else:
            continue
        for size in (t for t in _sizes(r) if x is not None and t > now + 0.01):
            new = _corner(a[1], x, last[2], size)
            if len(new) != 3:
                continue
            gone = make_valid(Polygon([*_trace([new[1]]), *(_trace([b])[::-1] if now else [x])]))
            if gone.difference(room).area < limit:
                i, j = (k - 2) % n, (k if now else k - 1) % n
                drop = {i, (k - 1) % n, j}
                rest = [segs[(j + 1 + m) % n] for m in range(n - len(drop))]
                segs, k = [*new, *rest], 0      # góc vừa bo không còn nhọn, cũng không nới tiếp được nữa
                break
    return segs


def _close_group(loops: list[Loop], cuts: list, free, frame: Frame | None) -> list[Loop] | None:
    """Dựng lại nét cho 1 nhóm mảnh hốc nằm quanh cùng 1 chỗ bị cắt; None nếu không dựng được."""
    old = unary_union([lp.polygon() for lp in loops])
    room = free.buffer(SLACK)
    allowed = unary_union([old, room])

    def good(new: list[Loop], spots: int) -> bool:
        """spots: số góc lượn đã bỏ – mỗi chỗ được để lại 1 mẩu vật liệu nhỏ."""
        if not new or not all(lp.valid() for lp in new):
            return False
        got = unary_union([lp.polygon() for lp in new])
        lost = [g.area for g in shapely.get_parts(old.difference(got.buffer(0.01)).difference(room)) if g.area > 1e-4]
        return got.difference(allowed).area < 0.05 and max(lost, default=0.0) < (FLARE_AREA if spots else 0.05) \
            and sum(lost) < 0.05 + FLARE_AREA * spots

    chains, tails, counts = [], [], []
    for lp, cut in zip(loops, cuts):
        segs = _ccw(lp)
        found = _pieces(segs, cut if segs is (lp.raw or lp.segs) else cut[::-1])
        first = len(chains)
        counts.append(len(found))
        for k, (chain, tail) in enumerate(found):
            chains.append(simplify_loop(chain, closed=False))
            tails.append((tail, first + (k + 1) % len(found)))
    r = _fillet(chains)
    owner = [k for k, cut in enumerate(counts) for _ in range(cut)]
    trimmed = [_trim(ch) for ch in chains]
    tips = [(_start(ch[0]), _end(ch[-1])) for ch in chains]

    circles: list = []                          # phần còn lại của 1 đường tròn -> vẽ đủ đường tròn
    for ch in chains:
        if len(ch) == 1 and ch[0][0] == "A" and not any(_same_circle(ch[0], c) for c in circles) \
                and Point(ch[0][1]).buffer(ch[0][2], 64).difference(allowed).area < 0.05:
            circles.append(ch[0])

    def link(keep: list, mine, trim: bool) -> tuple[list, int, tuple]:
        """Nối các chuỗi `keep`: (các nét, số góc lượn đã bỏ, (còn đoạn men theo chỗ cắt không, số chỗ nối gượng)).

        trim: bỏ góc lượn ở mọi đầu chuỗi; đầu nào bỏ xong mà không nối được, hoặc phải nối gượng (2 góc lượn ấy là
        đầu lưỡi vật liệu mỏng giữa 2 ô, bỏ đi thì 2 cạnh gần song song kéo dài thành mũi nhọn), thì trả góc lượn lại."""
        back = {i: k for k, i in enumerate(keep)}
        cut = {(i, end) for i in keep for end in (0, 1) if trim and trimmed[i][1 + end]}
        while True:
            part, t = [], []
            for i in keep:
                body, head, tail = trimmed[i]
                part.append(([] if (i, 0) in cut else head) + body + ([] if (i, 1) in cut else tail))
                seg, j = tails[i]
                # chuỗi đứng sau trong nét cũ có thể đã thành đường tròn: khi đó không còn đường cũ để đi
                t.append(((tail if (i, 1) in cut else []) + seg + (trimmed[j][1] if (j, 0) in cut else []), back.get(j)))
            # đã bỏ góc lượn thì đường nối đi qua cả chỗ góc lượn đó
            found, poor, along = _solve(part, t, allowed if cut else room, r, frame, mine and [mine[i] for i in keep])
            undo = {(keep[k], 1) for k in poor} | {(keep[j], 0) for j in poor.values()}
            for i, end in list(undo):           # nối nhầm chỗ: đầu đáng lẽ nối vào đây cũng phải có lại góc lượn
                at = tips[i][end]
                near = min(keep, key=lambda k: math.dist(at, tips[k][1 - end]))
                if math.dist(at, tips[near][1 - end]) < FLARE_LEN:
                    undo.add((near, 1 - end))
            if not cut & undo:
                return found, len(cut), (along, len(poor))
            cut -= undo

    def tries():
        some = any(t[1] or t[2] for t in trimmed)
        for rounds, mine, trim in [(c, m, t) for m in ((None, owner) if len(loops) > 1 else (None,))
                                   for t in ((True, False) if some else (False,))
                                   for c in ((circles, []) if circles else ([],))]:
            keep = [i for i, ch in enumerate(chains)
                    if not (len(ch) == 1 and any(ch[0][0] == "A" and _same_circle(ch[0], c) for c in rounds))]
            found, spots, ugly = link(keep, mine, trim) if keep else ([], 0, (False, 0))
            if keep and not found:
                continue
            new = [Loop(simplify_loop(segs)) for segs in found]
            circ = [Loop([("C", c[1], c[2])]) for c in rounds]
            plate = None if frame is None else frame.plate
            even = [Loop(_even_corners(lp.segs, old, room, plate)) if lp.segs[0][0] != "C" else lp for lp in new]
            for made in (even + circ, new + circ):
                if good(made, spots):
                    yield made, ugly
                    break

    def fits(new, tool) -> bool:                # dao có lọt hết các chỗ vẽ thêm không
        added = unary_union([lp.polygon() for lp in new]).difference(old.buffer(SLACK))
        return not any(g.intersection(added).area > 0.05 for lp in new for g in narrow_spots(lp.polygon(), tool))

    best = None                                 # nét đẹp trước (không men, không gượng), rồi tới cỡ dao vào được
    for new, ugly in tries():
        tool = next((k for k, t in enumerate(TOOLS) if fits(new, t)), len(TOOLS))
        if best is None or (*ugly, tool) < best[0]:
            best = (*ugly, tool), new
        if best[0] == (False, 0, 0):
            break
    return best and best[1]


def close_loops(loops: list[Loop], deeper, islands=(), frame: Frame | None = None) -> list[Loop]:
    """Nét ngoài của các mảnh hốc cùng độ sâu -> nét trọn để dao phay được.

    Hốc bị lỗ thủng / hốc sâu hơn (vùng `deeper`) hoặc mép phôi (`frame`) cắt thành nhiều mảnh méo mó. Chỉ những
    cạnh không men theo các chỗ đó là thành thật; kéo dài chúng qua vùng đằng nào cũng bị cắt (`_links`) và nối lại
    thành ít nét nhất. Nét mới chỉ được khác nét cũ ở trong vùng đó nên khối sau phay không đổi; không dựng được thì
    vá riêng từng nét như cũ (complete_loop).

    islands: phần cao bằng mặt phôi (đảo) – nét nằm trong đảo không bao giờ bị coi là thừa."""
    free = unary_union([deeper, frame.ring]) if frame is not None else deeper
    if free.is_empty or not loops:
        return list(loops)
    edge = free.boundary
    shapely.prepare(edge)
    done, broken, cuts = [], [], []
    for lp in loops:
        if (lp.raw or lp.segs)[0][0] == "C":
            done.append(lp)
            continue
        cut = _on_edge(lp.raw or lp.segs, edge)
        if not cut.any():
            done.append(lp)
        elif cut.all():                         # không có thành nào: phủ cả tấm thì vẽ nét bao trùm phôi
            whole = frame is not None and lp.polygon().symmetric_difference(frame.plate).area < 0.05
            done.append(frame.loop() if whole else lp)
        else:
            broken.append(lp)
            cuts.append(cut)
    # các mảnh chạm cùng 1 chỗ bị cắt mới có thể là 1 hốc
    room = [g for g in shapely.get_parts(free.buffer(SLACK))]
    tree = shapely.STRtree(room)
    group = list(range(len(broken)))

    def root(i):
        while group[i] != i:
            i = group[i]
        return i

    owner: dict = {}
    for i, lp in enumerate(broken):
        for k in tree.query(lp.polygon(), predicate="intersects"):
            group[root(i)] = root(owner.setdefault(int(k), i))
    new: list[Loop] = []
    for g in sorted({root(i) for i in range(len(broken))}):
        ids = [i for i in range(len(broken)) if root(i) == g]
        part = [broken[i] for i in ids]
        area = box(*unary_union([lp.polygon() for lp in part]).buffer(20 + 2 * EDGE_OVER).bounds)
        got = _close_group(part, [cuts[i] for i in ids], free.intersection(area) if frame is None else free, frame)
        new += got if got else [n for lp in part for n in complete_loop(lp, deeper)]
    # nét cũ nằm gọn trong nét mới cùng độ sâu là phần đã được phay: để lại thì bị hiểu là đảo
    fresh = [(lp.polygon().buffer(FIT_TOL), i) for i, lp in enumerate(new)]
    out: list[Loop] = []
    for k, lp in enumerate(new + done):
        poly = lp.polygon()
        at = poly.representative_point()
        inside = any(i != k and p.area > poly.area and p.covers(poly) for p, i in fresh)
        if inside and not any(g.contains(at) for g in islands):
            continue
        if not any(lp.segs[0][0] == "C" == o.segs[0][0] and _same_circle(lp.segs[0], o.segs[0]) for o in out):
            out.append(lp)
    return out


def _open_at(segs: list, p) -> list | None:
    """Nét kín xoay lại cho bắt đầu đúng ở điểm p nằm trên nó (cắt đôi đoạn chứa p); p không nằm trên nét -> None."""
    for k, q in enumerate(segs):
        if q[0] == "C" or LineString(_trace([q])).distance(Point(p)) > FIT_TOL:
            continue
        if q[0] == "L":
            head, tail = _straight(q[1], p), _straight(p, q[2])
        else:
            t = (math.atan2(p[1] - q[1][1], p[0] - q[1][0]) - q[3]) % (2 * math.pi)
            t = min((t, t - 2 * math.pi), key=lambda x: abs(x - q[4] / 2))
            head = [("A", q[1], q[2], q[3], t)] if abs(t) > 1e-6 else []
            tail = [("A", q[1], q[2], q[3] + t, q[4] - t)] if abs(q[4] - t) > 1e-6 else []
        return tail + segs[k + 1:] + segs[:k] + head
    return None


def _bulb(a, b, r: float) -> list:
    """Nối 2 góc lượn vuông góc nhau bằng 1 ô vuông bo r nằm phía trước (vòng trái 270°); không hợp hướng -> []."""
    p, q, u, v = _end(a), _start(b), _heading(a, True), _heading(b, False)
    if u[0] * v[1] - u[1] * v[0] > -0.99:
        return []
    n = (-v[0], -v[1])
    far = max(r, (q[0] - p[0]) * u[0] + (q[1] - p[1]) * u[1] + 2 * r)
    up = (q[0] - p[0]) * n[0] + (q[1] - p[1]) * n[1]
    back = (q[0] - p[0]) * u[0] + (q[1] - p[1]) * u[1]
    top = max(up + r, 2 * r)

    def at(x, y):
        return p[0] + x * u[0] + y * n[0], p[1] + x * u[1] + y * n[1]

    side, roof = at(far, top / 2), at((far + back) / 2, top)
    turns = [_corner(p, at(far, 0), side, r), _corner(side, at(far, top), roof, r), _corner(roof, at(back, top), q, r)]
    return sum(turns, []) if all(turns) else []


def _past_gap(ring: list, a, b) -> list[Loop]:
    """Nét hốc `ring` thò qua khe có 2 thành là góc lượn a (rời thành hốc) và b (quay về): các cách vẽ, dao to trước."""
    body = _open_at(ring, _end(b))
    body = body and _open_at(body, _start(a))
    # giữ nét hốc từ cuối b vòng tới đầu a, bỏ khúc còn lại (góc hốc nằm giữa khe)
    k = next((i for i, q in enumerate(body or ()) if math.dist(_start(q), _end(b)) < FIT_TOL), None)
    turns = [_bulb(a, b, size) for size in TOOLS] if k is not None else []
    return [Loop(simplify_loop([*body[k:], a, *turn, b])) for turn in turns if turn]


def reach_out(loops: list[Loop], holes: list[Loop], short: list) -> list[Loop]:
    """Hốc ăn thông sang lỗ thủng bên cạnh qua 1 khe hẹp -> vẽ hốc thò qua khe vào hẳn trong lỗ, như người vẽ tay.

    short: các mảnh mà tách lỗ ra thì còn sót (split_overlaps). 2 thành của khe là 2 góc lượn trong nét lỗ thủng gốc
    (`holes`). Phần vẽ thêm phải nằm trọn trong lỗ thủng gốc và phủ hết các mảnh sót."""
    out = []
    for lp in loops:
        for hole in holes if lp.segs[0][0] != "C" else ():
            pocket, whole = lp.polygon(), hole.polygon().buffer(SLACK)
            gaps = [g for g in short if whole.covers(g) and pocket.distance(g) < MET_OFF]
            if not gaps:
                continue

            def good(new: Loop) -> bool:
                grown = new.polygon()
                return new.valid() and pocket.difference(grown).area < 0.05 \
                    and grown.difference(pocket).difference(whole).area < 0.05 \
                    and all(g.difference(grown).area < 0.1 * g.area for g in gaps)

            flares = [q for q in _ccw(Loop(hole.segs)) if _is_flare(q)]
            lp = next((new for a in flares for b in flares if a is not b
                       for new in _past_gap(_ccw(Loop(lp.segs)), a, b) if good(new)), lp)
        out.append(lp)
    return out


def split_overlaps(loops: list[Loop], met, short: list | None = None) -> list[Loop]:
    """Lỗ thủng gồm 2 lỗ chồng lên nhau, hoặc dính vào chỗ hốc 2 mặt gặp nhau -> vẽ thành các nét trọn riêng.

    Chỗ 2 lỗ giáp nhau lộ ra bằng các góc lượn lồi dính liền nhau (cách dưới JOG); 1 góc lượn đơn giữa 2 cạnh dài là
    chỗ nối bình thường, giữ nguyên. Góc vẽ thêm bo không quá R1: bo to hơn thì để lại mẩu vật liệu mỏng giữa 2 lỗ.
    met: chỗ hốc mặt trước gặp hốc mặt sau, đã tự thủng nên không cần cắt: khúc nằm giữa 2 góc lượn mà chạy theo chỗ
    đó là thành của 2 hốc chứ không phải của lỗ, bỏ luôn.
    short: nhận những mảnh lớn còn sót làm cho không tách được (reach_out dùng)."""
    out = []
    near = met.buffer(MET_OFF)                  # góc bo của hốc có thể đã được vẽ lại nên cho lệch một chút

    def bridge(run) -> bool:
        """Khúc nét chạy theo chỗ hốc 2 mặt gặp nhau."""
        path = LineString(_trace(run))
        return path.intersection(near).length > 0.6 * path.length

    for lp in loops:
        segs = _ccw(Loop(lp.segs)) if lp.segs[0][0] != "C" else lp.segs
        bend = [_is_flare(q) for q in segs]
        if sum(bend) < 2 or all(bend):
            out.append(lp)
            continue
        k = next((i for i in range(len(segs)) if not bend[i] and _length(segs[i]) > JOG and not bridge([segs[i]])), None)
        if k is None:
            out.append(lp)
            continue
        segs, bend = segs[k:] + segs[:k], bend[k:] + bend[:k]
        marks = [i for i, x in enumerate(bend) if x]
        jogs = [(i, j) for i, j in zip(marks, marks[1:])
                if sum(map(_length, segs[i + 1:j])) < JOG or bridge(segs[i + 1:j])]
        runs: list = []                         # các cụm góc lượn dính liền: (đoạn đầu, đoạn cuối)
        for i, j in jogs:
            if runs and runs[-1][1] == i:
                runs[-1] = (runs[-1][0], j)
            else:
                runs.append((i, j))
        chains, tails = [], []
        for n, (i, j) in enumerate(runs):
            stop = runs[n + 1][0] if n + 1 < len(runs) else len(segs) + runs[0][0]
            chains.append([segs[m % len(segs)] for m in range(j + 1, stop)])
            i2, j2 = runs[(n + 1) % len(runs)]
            tails.append((segs[i2:j2 + 1], (n + 1) % len(runs)))
        old = lp.polygon()
        room = met.buffer(SLACK)
        allowed = unary_union([old.buffer(SLACK), room])
        new = [Loop(_even_corners(simplify_loop(c), old, room, most=TOOLS[0])) for c in
               _solve(chains, tails, allowed, TOOLS[0], None, most=TOOLS[0])[0]] if chains and all(chains) else []
        got = unary_union([n.polygon() for n in new]) if new and all(n.valid() for n in new) else Polygon()
        lost = [g for g in shapely.get_parts(old.difference(got.buffer(0.01)).difference(room)) if g.area >= FLARE_AREA]
        good = new and got.difference(allowed).area < 0.05
        out += new if good and not lost else [lp]
        if good and short is not None:
            short += lost
    return out


@dataclass
class Edge:
    """1 đường vát: các đoạn (cạnh phía thành đứng), kín hay hở, cỡ C, độ sâu mép.

    whole: mọi đoạn đều nằm trên cạnh được vát thật (không có đoạn vẽ thêm qua khoảng trống)."""
    segs: list
    closed: bool
    c: float
    offset: float
    whole: bool = True


def _split(segs: list, points) -> list:
    """Chèn đỉnh vào các đoạn thẳng của nét tại những điểm nằm trên nó."""
    out = []
    for q in segs:
        if q[0] == "L":
            u, size = _heading(q, True), _length(q)
            at = sorted(t for t in (_on_ray(q[1], u, p) for p in points) if t is not None and 0.05 < t < size - 0.05)
            marks = [q[1], *((q[1][0] + t * u[0], q[1][1] + t * u[1]) for t in at), q[2]]
            out += [("L", i, j) for i, j in zip(marks, marks[1:]) if math.dist(i, j) > 0.01]
        else:
            out.append(q)
    return out


def close_edges(edges: list[Edge], void, loops: list[Loop] = ()) -> list[Edge]:
    """Nét vát bị lỗ / hốc cắt đứt -> vẽ liền 1 vòng (dao chạy qua khoảng trống `void`).

    loops: các nét hốc cùng mặt – vát mép hốc thì đi đúng theo nét hốc đó. Đoạn vẽ thêm phải nằm trong khoảng trống và
    hầu như không chạm vật liệu trong tầm vát, nếu không sẽ vát nhầm cạnh ở gần. Không nối được thì để hở như cũ."""
    loose = [e for e in edges if not e.closed]
    if not loose or void.is_empty:
        return list(edges)
    out = [e for e in edges if e.closed]
    room = void.buffer(SLACK)
    shapely.prepare(room)
    paths = [LineString(_trace(e.segs)) for e in loose]

    def clear(segs, c: float, ends) -> bool:
        """Dao vát cỡ c chạy theo `segs` có cắt thêm vào vật liệu không (không kể chỗ sát đầu nét vát thật)."""
        near = LineString(_trace(segs)).buffer(c, quad_segs=4).difference(room)
        return max((g.area for g in shapely.get_parts(near.difference(ends))), default=0.0) < FLARE_AREA

    def merged(parts, segs) -> Edge:
        offset, tip = min(e.offset for e in parts), max(e.offset + e.c for e in parts)
        return Edge(segs, True, round(tip - offset, 2), offset, whole=False)

    left = set(range(len(loose)))
    for lp in loops:
        ring = lp.polygon().boundary
        band = ring.buffer(0.3)
        # nét vát đi theo nét hốc đã vẽ lại: 2 đầu có thể lượn ra gặp lỗ, góc bo có thể đã nới (_even_corners)
        mine = [i for i in sorted(left) if (short := _trim(loose[i].segs)[0])
                and band.covers(LineString(_trace(short)))]
        if not mine or sum(paths[i].length for i in mine) < 0.4 * ring.length:
            continue
        real = unary_union([paths[i] for i in mine])
        rest = ring.difference(real.buffer(2 * SLACK))
        c = max(loose[i].c for i in mine)
        if not room.covers(rest) or rest.buffer(c, quad_segs=4).difference(room).difference(real.buffer(c + 0.1)).area \
                >= FLARE_AREA * max(1, len(shapely.get_parts(rest))):
            continue
        marks = [f(_trim(loose[i].segs)[0][k]) for i in mine for f, k in ((_start, 0), (_end, -1))]
        out.append(merged([loose[i] for i in mine], _split(lp.segs, marks)))
        left.difference_update(mine)
    loose = [loose[i] for i in sorted(left)]
    if not loose:
        return out

    def solve(chains) -> list:
        """[([số thứ tự nét], các đoạn của vòng kín)] nối được."""
        n = len(chains)
        cost, how = np.full((n, n), 1e4), {}
        r = _fillet(chains)
        for i, a in enumerate(chains):
            for j, b in enumerate(chains):
                c = max(loose[i].c, loose[j].c)
                ends = unary_union([Point(_end(a[-1])).buffer(c + 0.5), Point(_start(b[0])).buffer(c + 0.5)])
                for price, segs in sorted(_links(a[-1], b[0], r), key=lambda o: o[0]):
                    if price >= 5.0 or price >= cost[i, j]:
                        break
                    if not segs or (room.covers(LineString(_trace(segs))) and clear(segs, c, ends)):
                        cost[i, j], how[i, j] = price, segs
                        break
        nxt = _assign(cost)
        todo, found = set(range(n)), []
        while todo:
            ring, i = [], min(todo)
            while i in todo:
                todo.discard(i)
                ring.append(i)
                i = nxt[i]
            if all((k, nxt[k]) in how for k in ring):
                segs = [q for k in ring for q in chains[k] + how[k, nxt[k]]]
                if Loop(segs).valid():
                    found.append((ring, segs))
        return found

    # bỏ góc lượn ở 2 đầu cho gọn trước, không được thì nối nguyên nét
    for trim in (True, False):
        found = solve([trim and _trim(e.segs)[0] or e.segs for e in loose])
        out += [merged([loose[k] for k in ring], segs) for ring, segs in found]
        used = {k for ring, _ in found for k in ring}
        loose = [e for k, e in enumerate(loose) if k not in used]
        if not loose:
            break
    return out + loose
