"""Tìm nét theo vị trí: nét dưới con trỏ, chọn khung, bắt điểm.

Hộp bao mọi nét nằm trong 1 mảng numpy: lọc bằng hộp bao trước, chỉ tính chính xác vài nét gần con trỏ. Block tính là 1 nét khi
chọn, nhưng bắt điểm vào từng nét bên trong."""
from __future__ import annotations

import math
from itertools import combinations

import numpy as np
from ezdxf.entities import DXFEntity, Insert

from .. import sketch_geo as sk
from . import shapes as sh
from .document import Draft

SNAPS = ("END", "MID", "CEN", "QUA", "INT", "PER", "TAN", "NEA")
ORDER = ("END", "INT", "MID", "CEN", "QUA", "PER", "TAN", "NEA")        # loại đứng trước được chọn trước
NEED_BASE = {"PER", "TAN"}
SIMPLE = {"LINE", "CIRCLE", "ARC", "LWPOLYLINE", "POLYLINE"}            # hình chỉ phụ thuộc vào snap_curves của chính nét
MAX_SMALL = 1000                # thu nhỏ cả bản vẽ: trong các nét bé hơn vòng bắt điểm chỉ xét chừng này nét gần con trỏ nhất
MAX_CROSS = 40                  # chỉ tìm giao điểm của chừng này đoạn gần con trỏ nhất
TOL = 1e-6                      # mm


def _watched(items, check):
    """Như items, cứ 1 quãng lại gọi check()."""
    for k, item in enumerate(items):
        if k % 500 == 0:
            check()
        yield item


class Space:
    """Mỗi nét giữ 1 hàng cố định, kể cả sau khi xoá, nên thứ tự hàng là thứ tự vẽ."""

    def __init__(self, draft: Draft, check=None):
        """check: gọi đều đặn trong lúc dựng lần đầu, ném lỗi thì dừng."""
        self.draft = draft
        self._rev = -1                                      # chưa đọc gì
        self._row: dict[str, int] = {}                      # handle -> hàng
        self._ents: list[DXFEntity] = []
        self._parts: list[list[sh.Part]] = []
        self._curves: list[list[tuple] | None] = []         # chỉ của nét thường
        self._box = np.empty((0, 4))                        # x0, y0, x1, y1 của nét vẽ ra; không có gì để vẽ: NaN
        self._reach = np.empty((0, 4))                      # thêm tâm cung, điểm chèn: chỗ bắt điểm được mà nằm ngoài nét
        self._shown = np.empty(0, bool)
        self._prims: dict[int, _Prims] = {}                 # hàng -> hình để bắt điểm, dựng khi cần
        self._segs: dict[int, np.ndarray] = {}              # hàng -> đoạn thẳng (n, 4), dựng khi cần
        self.sync(check)

    # ------------------------------------------------------------ cập nhật

    def sync(self, check=None) -> None:
        """Theo kịp bản vẽ, chỉ tính lại nét đã đổi. Layer đổi thì nét thường chỉ tính lại màu, block vẽ lại hết."""
        diff, rev = self.draft.changes_since(self._rev), self.draft.rev
        if diff is None:
            live = {e.dxf.handle: e for e in self.draft.entities()}
            changed, gone = live.values(), self._row.keys() - live.keys()
        else:
            db = self.draft.doc.entitydb
            changed, gone = [db[h] for h in sorted(diff[0], key=lambda h: int(h, 16))], diff[1] & self._row.keys()
        for h in gone:
            self._clear(self._row[h])
        self._refresh(_watched(changed, check) if check else changed)
        self._rev = rev                                     # hỏng giữa chừng thì lần sau tính lại đúng các nét đó

    def _clear(self, row: int):
        self._parts[row], self._curves[row] = [], None
        self._box[row] = self._reach[row] = np.nan
        self._prims.pop(row, None)
        self._segs.pop(row, None)

    def _refresh(self, entities):
        rows, simple = [], {}                               # hàng có hình mới; nét của các hàng thường
        for e in entities:
            row = self._row_of(e)
            self._shown[row] = self._is_shown(e)
            old = self._curves[row]
            if old and e.dxftype() in SIMPLE and sh.snap_curves(e) == old:
                self._parts[row] = [(*sh.look_of(self.draft, e), self._parts[row][0][2])]
                continue
            self._clear(row)
            parts, curves = sh.detail(self.draft, e)
            if not parts:
                continue
            self._parts[row] = parts
            if e.dxftype() in SIMPLE:
                simple[row] = curves
            else:
                self._prims[row] = _Prims.of(curves)        # block lớn: bảng số gọn hơn nhiều so với danh sách nét
            rows.append((row, _far_points(curves)))
        if rows:
            self._measure(rows)
        for row, curves in simple.items():                  # có ở đây nghĩa là nét đã tính xong, kể cả hộp bao
            self._curves[row] = curves

    def is_shown(self, e: DXFEntity) -> bool:
        """Người dùng có đang thấy nét này không (gọi sau `sync`). Block trên layer tắt: thấy khi còn nét bên trong hiện."""
        return self._is_shown(e) and (self.draft.visible(e) or bool(self.parts(e.dxf.handle)))

    def _is_shown(self, e: DXFEntity) -> bool:
        """Như AutoCAD: block trên layer tắt vẫn hiện nét ở layer khác (`parts` đã bỏ nét theo layer tắt), đóng băng mới mất."""
        if e.dxf.hasattr("invisible") and e.dxf.invisible:
            return False
        if not isinstance(e, Insert):
            return self.draft.visible(e)
        layers = self.draft.doc.layers
        return not (layers.has_entry(e.dxf.layer) and layers.get(e.dxf.layer).is_frozen())

    def _row_of(self, e: DXFEntity) -> int:
        row = self._row.setdefault(e.dxf.handle, len(self._ents))
        if row < len(self._ents):
            self._ents[row] = e
            return row
        self._ents.append(e)
        self._parts.append([])
        self._curves.append(None)
        if row >= len(self._box):
            more = max(1024, len(self._box))
            self._box, self._reach = (np.concatenate((a, np.full((more, 4), np.nan))) for a in (self._box, self._reach))
            self._shown = np.concatenate((self._shown, np.zeros(more, bool)))
        return row

    def _measure(self, rows: list[tuple[int, list]]):
        """Hộp bao của các hàng; gộp 1 lượt vì gọi numpy cho từng nét thì chậm."""
        lines = [[pts for _, _, pts in self._parts[row]] for row, _ in rows]
        starts = np.cumsum([0] + [sum(map(len, ls)) for ls in lines])[:-1]
        pts = np.concatenate([p for ls in lines for p in ls])
        at = [row for row, _ in rows]
        self._box[at] = self._reach[at] = np.hstack((np.minimum.reduceat(pts, starts), np.maximum.reduceat(pts, starts)))
        for row, extra in rows:
            if extra:
                x, y = zip(*extra)
                b = self._reach[row]
                b[:] = min(b[0], *x), min(b[1], *y), max(b[2], *x), max(b[3], *y)

    # ------------------------------------------------------------ hình

    def parts(self, handle: str) -> list[sh.Part]:
        """(màu, layer, đường gấp khúc) những gì của nét đang hiện trên màn hình. Không được sửa danh sách trả về."""
        row = self._row.get(handle)
        return self._parts[row] if row is not None and self._shown[row] else []

    def outline(self, handle: str) -> list[np.ndarray]:
        return [pts for _, _, pts in self.parts(handle)]

    def extents(self) -> tuple[np.ndarray, np.ndarray] | None:
        """Khung bao mọi nét đang hiện; không có nét nào: None."""
        n = len(self._ents)
        box = self._box[:n][self._shown[:n] & ~np.isnan(self._box[:n, 0])]
        return (box[:, :2].min(axis=0), box[:, 2:].max(axis=0)) if len(box) else None

    def _segments(self, rows, x0, y0, x1, y1) -> tuple[np.ndarray, np.ndarray]:
        """(đoạn thẳng (n, 4), hàng của từng đoạn) của các nét, chỉ lấy đoạn có hộp bao chạm khung."""
        segs = []
        for row in rows:
            s = self._segs.get(row)
            if s is None:
                s = self._segs[row] = np.concatenate([np.hstack((p[:-1], p[1:])) for _, _, p in self._parts[row]])
            segs.append(s[_meets(s, x0, y0, x1, y1)])
        return np.concatenate(segs), np.repeat(rows, [len(s) for s in segs])

    def _close(self, boxes: np.ndarray, p, reach: float) -> tuple[np.ndarray, np.ndarray]:
        """(các hàng đang hiện có hộp bao cách p không quá reach, khoảng cách tới hộp bao)."""
        n, (x, y) = len(self._ents), p
        b = boxes[:n]
        rows = np.flatnonzero((b[:, 0] <= x + reach) & (b[:, 2] >= x - reach) & (b[:, 1] <= y + reach)
                              & (b[:, 3] >= y - reach) & self._shown[:n])
        b = b[rows]
        d = np.hypot(np.maximum(np.maximum(b[:, 0] - x, x - b[:, 2]), 0), np.maximum(np.maximum(b[:, 1] - y, y - b[:, 3]), 0))
        return rows[d <= reach], d[d <= reach]

    # ------------------------------------------------------------ chọn

    def pick(self, p, reach: float) -> DXFEntity | None:
        """Nét thấy được gần p nhất, cách không quá reach; trùng nhau thì lấy nét vẽ sau."""
        rows, near = self._close(self._box, p, reach)
        if not len(rows):
            return None
        b = self._box[rows]
        far = np.hypot(np.maximum(p[0] - b[:, 0], b[:, 2] - p[0]), np.maximum(p[1] - b[:, 1], b[:, 3] - p[1]))
        rows = rows[near <= far.min() + TOL]                # nét nằm gọn sát p thì nét có hộp bao xa hơn không thể gần bằng
        s, owner = self._segments(rows, p[0] - reach, p[1] - reach, p[0] + reach, p[1] + reach)
        if not len(s):
            return None
        d = _dist(_foot(s, p), p)
        if d.min() > reach:
            return None
        return self._ents[owner[d <= d.min() + 1e-9].max()]

    def window(self, a, b) -> list[DXFEntity]:
        """Chọn khung từ a tới b. Kéo sang phải: nét nằm trọn trong khung; kéo sang trái: nét chạm khung là được."""
        (x0, x1), (y0, y1) = sorted((a[0], b[0])), sorted((a[1], b[1]))
        n = len(self._ents)
        box, shown = self._box[:n], self._shown[:n]
        inside = shown & (box[:, 0] >= x0) & (box[:, 1] >= y0) & (box[:, 2] <= x1) & (box[:, 3] <= y1)
        if b[0] < a[0]:
            rows = np.flatnonzero(shown & ~inside & _meets(box, x0, y0, x1, y1))
            if len(rows):
                s, owner = self._segments(rows, x0, y0, x1, y1)
                inside[owner[_cuts(s, x0, y0, x1, y1)]] = True
        return [self._ents[row] for row in np.flatnonzero(inside)]

    # ------------------------------------------------------------ bắt điểm

    def snap(self, p, reach: float, kinds=SNAPS, base=None) -> tuple[tuple[float, float], str] | None:
        """(điểm, loại) bắt được trong vòng reach quanh p. Nhiều loại cùng có thì theo ORDER, cùng loại thì điểm gần nhất.
        PER, TAN tính từ base. Con trỏ nằm trên đường tròn, cung, elip trọn vòng cũng bắt được tâm (CEN), dù tâm ở xa."""
        rows, near = self._close(self._reach, p, reach + sh.SAG)
        if not len(rows):
            return None
        if len(rows) > MAX_SMALL:                           # nét to thì giữ hết: hộp bao không cho biết nét gần hay xa
            big = (self._reach[rows, 2:] - self._reach[rows, :2]).max(axis=1) > 2 * reach
            small = np.flatnonzero(~big)
            rows = np.concatenate((rows[big], rows[small[np.argsort(near[small], kind="stable")[:MAX_SMALL]]]))
        for row in rows:
            if row not in self._prims:
                self._prims[row] = _Prims.of(self._curves[row])
        prims = _Prims(*map(np.concatenate, zip(*(self._prims[row] for row in rows)))).close_to(p, reach)
        rim, limit = None, reach
        for kind in ORDER:
            if kind == "PER" and "CEN" in kinds:
                # trên đường tròn: lấy tâm, trừ khi điểm PER / TAN gần con trỏ hơn (khoảng cách tới đường tròn + nửa reach)
                off, centre = prims.rim(p)
                if off <= reach:
                    rim, limit = centre, min(reach, off + reach / 2)
            if kind == "NEA" and rim:
                return rim, "CEN"
            if kind not in kinds or (kind in NEED_BASE and base is None):
                continue
            pts = prims.crossings(p) if kind == "INT" else prims.nearest(p) if kind == "NEA" else prims.points(kind, base)
            if len(pts):
                d = _dist(pts, p)
                k = int(d.argmin())
                if d[k] <= limit:
                    return (float(pts[k, 0]), float(pts[k, 1])), kind
        return None


class _Prims(tuple):
    """Hình để bắt điểm, dạng mảng: đoạn thẳng (x0, y0, x1, y1), cung (tâm x, tâm y, r, góc đầu, góc quét > 0, 1 nếu là đường
    tròn), các điểm END, MID, CEN riêng lẻ, và đường elip trọn vòng (đoạn thẳng x0, y0, x1, y1, tâm x, tâm y)."""

    def __new__(cls, lines, arcs, ends, mids, cens, rims):
        return super().__new__(cls, (lines, arcs, ends, mids, cens, rims))

    @classmethod
    def of(cls, curves) -> _Prims:
        lines, arcs, rims, marks = [], [], [], {"END": [], "MID": [], "CEN": []}
        for cur in curves or ():
            if cur[0] in marks:
                marks[cur[0]].append(cur[1])
                continue
            if cur[0] == "RIM":
                rims += [(*a, *b, *cur[1]) for a, b in zip(cur[2], cur[2][1:])]
                continue
            for pr in sk.prims(cur):
                if pr[0] == "L":
                    lines.append((*pr[1], *pr[2]))
                elif pr[0] == "C":
                    arcs.append((*pr[1], pr[2], 0.0, sk.TAU, 1.0))
                else:
                    a, span = pr[3:]
                    arcs.append((*pr[1], pr[2], a + min(span, 0.0), abs(span), 0.0))
        table = lambda rows, n: np.array(rows, float).reshape(-1, n)  # noqa: E731
        return cls(table(lines, 4), table(arcs, 6), *(table(m, 2) for m in marks.values()), table(rims, 6))

    def close_to(self, p, reach: float) -> _Prims:
        """Bỏ đoạn chắc chắn không có điểm nào để bắt trong vòng reach quanh p."""
        lines, arcs, *marks, rims = self
        d = _dist(arcs, p)
        box = p[0] - reach, p[1] - reach, p[0] + reach, p[1] + reach
        return _Prims(lines[_meets(lines, *box)], arcs[(np.abs(d - arcs[:, 2]) <= reach + TOL) | (d <= reach)], *marks,
                      rims[_meets(rims, *box)])

    def points(self, kind: str, base) -> np.ndarray:
        lines, arcs, ends, mids, cens, _ = self
        c, r, a, span = arcs[:, :2], arcs[:, 2], arcs[:, 3], arcs[:, 4]
        if kind == "CEN":
            return np.concatenate((c, cens))
        if kind == "QUA":
            return np.concatenate([self._on_arcs(np.full(len(arcs), k * math.pi / 2)) for k in range(4)])
        if kind in ("END", "MID"):
            bow = arcs[:, 5] == 0                           # đường tròn không có đầu mút, điểm giữa
            at = lambda t: _polar(c, r, a + span * t)[bow]  # noqa: E731
            if kind == "END":
                return np.concatenate((lines[:, :2], lines[:, 2:], at(0), at(1), ends))
            return np.concatenate(((lines[:, :2] + lines[:, 2:]) / 2, at(0.5), mids))
        v = np.asarray(base, float) - c
        d, to_base = np.hypot(v[:, 0], v[:, 1]), np.arctan2(v[:, 1], v[:, 0])
        if kind == "TAN":
            out = d > r + TOL
            turn = np.arccos(np.divide(r, d, out=np.ones_like(d), where=out))
            return np.concatenate([self._on_arcs(to_base + turn * s, out) for s in (1, -1)])
        out = d > TOL                                       # PER từ đúng tâm: hướng nào cũng vuông góc
        pts = np.concatenate([_foot(lines, base, inside=True)] + [self._on_arcs(to_base + k, out) for k in (0, math.pi)])
        return pts[_dist(pts, base) > TOL]                  # base nằm ngay trên nét

    def _on_arcs(self, angles, use=True) -> np.ndarray:
        """Điểm ở góc cho trước trên từng cung, bỏ điểm không nằm trong cung."""
        arcs = self[1]
        slack = TOL / np.maximum(arcs[:, 2], TOL)
        turn = (angles - arcs[:, 3] + slack) % sk.TAU
        return _polar(arcs[:, :2], arcs[:, 2], angles)[use & (turn <= arcs[:, 4] + 2 * slack)]

    def _feet(self, p) -> tuple[np.ndarray, np.ndarray]:
        """Điểm gần p nhất trên từng đoạn thẳng và từng cung."""
        lines, arcs = self[:2]
        c, r, a, span = arcs[:, :2], arcs[:, 2], arcs[:, 3], arcs[:, 4]
        angle = np.arctan2(p[1] - c[:, 1], p[0] - c[:, 0])
        turn = (angle - a) % sk.TAU
        past = turn > span                                  # ngoài cung: lấy đầu mút gần hơn
        angle = np.where(past, np.where(turn - span < sk.TAU - turn, a + span, a), angle)
        return _foot(lines, p), _polar(c, r, angle)

    def nearest(self, p) -> np.ndarray:
        return np.concatenate(self._feet(p))

    def rim(self, p) -> tuple[float, tuple[float, float] | None]:
        """(khoảng cách, tâm) của đường tròn, cung hoặc elip trọn vòng có đường gần p nhất."""
        arcs, rims = self[1], self[5]
        d = np.concatenate((_dist(self._feet(p)[1], p), _dist(_foot(rims, p), p)))
        if not len(d):
            return math.inf, None
        k = int(d.argmin())
        x, y = np.concatenate((arcs[:, :2], rims[:, 4:]))[k]
        return float(d[k]), (float(x), float(y))

    def crossings(self, p) -> np.ndarray:
        """Giao điểm của các đoạn gần p nhất với nhau."""
        lines, arcs = self[:2]
        near = np.argsort(_dist(self.nearest(p), p), kind="stable")[:MAX_CROSS]
        some = [("L", tuple(s[:2]), tuple(s[2:])) for s in lines[near[near < len(lines)]].tolist()]
        some += [("A", tuple(s[:2]), *s[2:5]) for s in arcs[near[near >= len(lines)] - len(lines)].tolist()]
        return np.array([q for a, b in combinations(some, 2) for q in sk.meet(a, b)], float).reshape(-1, 2)


# ---------------------------------------------------------------- phép tính trên mảng

def _far_points(curves) -> list[tuple]:
    """Điểm bắt được mà có thể nằm ngoài nét vẽ: tâm cung, điểm riêng lẻ."""
    out = []
    for cur in curves:
        if cur[0] == "W":
            v = cur[1]
            for (x, y, b), (x2, y2, _) in zip(v, v[1:] + v[:1]):
                if abs(b) > sk.EPS:
                    k = (1 - b * b) / (4 * b)               # như sk.bulge_arc, chỉ lấy tâm
                    out.append(((x + x2) / 2 - (y2 - y) * k, (y + y2) / 2 + (x2 - x) * k))
        elif cur[0] != "L":
            out.append(cur[1])
    return out


def _polar(c: np.ndarray, r: np.ndarray, a: np.ndarray) -> np.ndarray:
    return c + np.column_stack((r * np.cos(a), r * np.sin(a)))


def _dist(pts: np.ndarray, p) -> np.ndarray:
    return np.hypot(pts[:, 0] - p[0], pts[:, 1] - p[1])


def _foot(s: np.ndarray, p, inside: bool = False) -> np.ndarray:
    """Điểm gần p nhất trên từng đoạn thẳng. inside: chỉ lấy chân vuông góc nằm trong đoạn."""
    d = s[:, 2:4] - s[:, :2]
    size = (d * d).sum(axis=1)
    t = ((np.asarray(p, float) - s[:, :2]) * d).sum(axis=1) / np.where(size > 0, size, 1)
    foot = s[:, :2] + d * np.clip(t, 0, 1)[:, None]
    if not inside:
        return foot
    slack = TOL / np.sqrt(np.maximum(size, TOL * TOL))
    return foot[(size > 0) & (t >= -slack) & (t <= 1 + slack)]


def _meets(s: np.ndarray, x0, y0, x1, y1) -> np.ndarray:
    """Hộp bao của từng đoạn (hoặc hộp) x, y, x, y có chạm khung không."""
    return ((np.minimum(s[:, 0], s[:, 2]) <= x1) & (np.maximum(s[:, 0], s[:, 2]) >= x0)
            & (np.minimum(s[:, 1], s[:, 3]) <= y1) & (np.maximum(s[:, 1], s[:, 3]) >= y0))


def _cuts(s: np.ndarray, x0, y0, x1, y1) -> np.ndarray:
    """Đoạn có hộp bao chạm khung thì đoạn có chạm khung không: 4 góc khung không nằm hết về 1 phía của đoạn."""
    d = s[:, 2:] - s[:, :2]
    side = [d[:, 0] * (y - s[:, 1]) - d[:, 1] * (x - s[:, 0]) for x in (x0, x1) for y in (y0, y1)]
    return (np.min(side, axis=0) <= 0) & (np.max(side, axis=0) >= 0)
