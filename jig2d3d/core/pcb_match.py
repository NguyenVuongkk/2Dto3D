"""Gom file khách gửi, rồi ghép Gerber + BOM + pick and place thành 1 Board (cả panel).

Ba việc dễ sai nhất khi làm tay, ở đây máy tự làm và tự soát:
  * `find_spots`  – gốc toạ độ của pick and place hay khác Gerber, và thường chỉ có 1 bo trong khi Gerber là cả panel:
                    dò mọi chỗ mà tâm linh kiện 2 chân rơi đúng giữa 2 pad.
  * `assign_pads` – pad nào của linh kiện nào. Pad không thuộc linh kiện nào = có linh kiện bị SÓT trong file.
  * `join_bom`    – linh kiện có trong BOM mà không có toạ độ và ngược lại.
Pick and place không có kích thước thân: lấy vùng bao pad, có dài × rộng trong kho (pcb_store.py) thì dùng thêm thân thật.
"""
from __future__ import annotations

import io
import math
import os
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
from shapely import STRtree, affinity, points
from shapely.geometry import MultiPoint, Point, Polygon, box

from ..i18n import tr
from . import pcb_gerber as gb
from . import pcb_table as tab
from .pcb_board import BOT, SIDE_NAMES, TOP, Board, Comp, polygons, union
from .pcb_odb import looks_odb

NEAR = 0.15                 # mm – tâm linh kiện lệch điểm giữa 2 pad tối đa bấy nhiêu thì coi là khớp
PAIR = 8.0                  # mm – 2 pad của linh kiện 2 chân cách nhau tối đa
MAX_FILE = 80_000_000
PACKED = (".rar", ".7z")
ARCHIVE = (".zip", ".tgz", ".tar", ".tar.gz", ".gz")
NOT_PART = re.compile(r"^(?:FID|FD|FM|MARK|H|MH|HOLE|MTG|TP|LOGO)\d*$", re.I)     # điểm định vị, lỗ bắt vít, điểm đo
KINDS = {"odb": "ODB++", gb.OUTLINE: "Viền panel", gb.PASTE[TOP]: "Kem hàn TOP", gb.PASTE[BOT]: "Kem hàn BOT", gb.DRILL: "Khoan",
         "npth": "Khoan không mạ", "place": "Pick and place", "bom": "BOM", "": "Không dùng"}


# ------------------------------------------------------------------ gom file
@dataclass
class Source:
    name: str
    path: str                       # file trên đĩa (file trong .zip thì là đường dẫn của .zip)
    kind: str = ""
    data: bytes = b""

    @property
    def text(self) -> str:
        return self.data.decode("latin-1")


def _kind(name: str, data: bytes) -> str:
    low = name.lower()
    if low.endswith((".csv", ".txt", ".tsv", ".xlsx", ".xlsm", ".xls", ".pos", ".mnt", ".xy")):
        if not low.endswith(".txt") or not gb.guess_kind(name, data[:8000].decode("latin-1")):
            try:
                return tab.table_kind(tab.read_rows(name, data))
            except Exception:  # noqa: BLE001 – file lạ: coi như không dùng, người dùng tự chọn loại được
                return ""
    text = data[:8000].decode("latin-1")
    if b"\0" in data[:2000]:
        return ""
    return gb.guess_kind(name, text) if gb.is_gerber(text) or re.search(r"^\s*(?:M48|T\d+)", text, re.M) else ""


def gather(paths: list[str]) -> tuple[list[Source], list[str]]:
    """(các file nhận ra, câu nhắc). Nhận file lẻ, thư mục, .zip (kể cả .zip lồng nhau); ODB++ giữ nguyên cả cụm."""
    out: list[Source] = []
    notes: list[str] = []
    seen = set()

    def one(name: str, path: str, data: bytes, depth: int):
        if name.lower().endswith(PACKED):
            notes.append(tr("{f}: không mở được file nén .rar / .7z, hãy giải nén rồi chọn lại.", f=os.path.basename(name)))
            return
        mark = (name.replace("\\", "/").rsplit("/", 1)[-1].lower(), hash(data))
        if mark in seen:                                        # chọn cả .zip lẫn thư mục đã giải nén: chỉ tính 1 lần
            return
        seen.add(mark)
        if name.lower().endswith(ARCHIVE):
            if looks_odb(data):
                out.append(Source(name, path, "odb", data))
            elif depth and data[:2] == b"PK":
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    for i in z.infolist():
                        if not i.is_dir() and i.file_size <= MAX_FILE:
                            one(_zip_name(i), path, z.read(i), depth - 1)
            return
        out.append(Source(name, path, _kind(name, data), data))

    def walk(path: str, top: bool = True):
        if os.path.isdir(path):
            if looks_odb(path):
                out.append(Source(os.path.basename(path.rstrip("/\\")), path, "odb"))
                return
            for n in sorted(os.listdir(path)):
                full = os.path.join(path, n)
                if os.path.isfile(full) or top:
                    walk(full, False)
        elif os.path.isfile(path):
            if os.path.getsize(path) > MAX_FILE:
                if path.lower().endswith(ARCHIVE) and looks_odb(path):
                    out.append(Source(os.path.basename(path), path, "odb"))
                return
            with open(path, "rb") as f:
                data = f.read()
            one(os.path.basename(path), path, data, 2)
    for p in paths:
        try:
            walk(p)
        except (zipfile.BadZipFile, EOFError, RuntimeError) as e:       # RuntimeError: .zip có mật khẩu
            raise ValueError(tr("File nén bị hỏng, chép chưa xong hoặc có mật khẩu: {f}", f=os.path.basename(p))) from e
    _one_set(out)
    return out, notes


def _zip_name(i: zipfile.ZipInfo) -> str:
    """Tên file trong .zip nén bằng máy tiếng Trung: Python đọc theo cp437 nên ra chữ lạ."""
    if not i.flag_bits & 0x800:
        try:
            return i.filename.encode("cp437").decode("gbk")
        except UnicodeError:
            pass
    return i.filename


def _one_set(files: list[Source]):
    """Khách hay gửi cả Gerber bo đơn lẫn panel, hoặc 2 file viền: chỉ giữ 1 bộ, số còn lại chuyển thành 'Không dùng'."""
    def rank(f: Source) -> int:
        low = f.name.lower()
        return 0 if re.search(r"TF\.FileFunction,Profile", f.text[:6000]) else 1 if low.endswith(".gko") else \
            3 if low.endswith((".gm1", ".gml")) else 2

    def folder(f: Source) -> str:
        return f.path + "|" + f.name.replace("\\", "/").rpartition("/")[0] if f.path.lower().endswith(".zip") \
            else os.path.dirname(f.path)
    best: dict[str, Source] = {}
    for f in files:
        if f.kind == gb.OUTLINE and (folder(f) not in best or rank(f) < rank(best[folder(f)])):
            best[folder(f)] = f
    if not best:
        return
    keep = next(iter(best))
    if len(best) > 1:                                           # nhiều bộ: bộ có viền to nhất là panel
        def size(d):
            try:
                x0, y0, x1, y1 = MultiPoint([p for ln in gb.read_gerber(best[d].text, want_shapes=False).lines for p in ln.coords]).bounds
                return (x1 - x0) * (y1 - y0)
            except ValueError:
                return 0.0
        keep = max(best, key=size)
    gerber = (gb.OUTLINE, gb.PASTE[TOP], gb.PASTE[BOT], gb.DRILL, "npth")
    for f in files:
        if f.kind == gb.OUTLINE and f is not best[keep] or f.kind in gerber and len(best) > 1 and folder(f) in best and folder(f) != keep:
            f.kind = ""


# ------------------------------------------------------------------ khớp pick and place vào panel
@dataclass
class Layout:
    """Cách đặt pick and place lên panel, gõ tay khi máy không tự khớp được."""
    dx: float = 0.0
    dy: float = 0.0
    angle: float = 0.0
    nx: int = 1
    ny: int = 1
    px: float = 0.0
    py: float = 0.0

    def matrices(self) -> list[np.ndarray]:
        return [_rigid(self.angle, False, self.dx + i * self.px, self.dy + j * self.py)
                for j in range(self.ny) for i in range(self.nx)]


@dataclass
class Fit:
    spots: dict[str, list[np.ndarray]]      # mặt -> ma trận 2×3 của từng bo
    share: float = 0.0                      # bao nhiêu phần linh kiện 2 chân rơi đúng giữa 2 pad
    auto: bool = True


def _rigid(angle: float, flip: bool, dx: float, dy: float) -> np.ndarray:
    a = math.radians(angle)
    m = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    if flip:
        m = m @ np.diag([-1.0, 1.0])
    return np.column_stack([np.round(m, 12), (dx, dy)])


def _centers(pads: list[Polygon]) -> np.ndarray:
    """Tâm hộp bao (không dùng trọng tâm: pad khuyết góc đánh dấu chân 1 thì trọng tâm lệch)."""
    return np.array([((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in (p.bounds for p in pads)], float).reshape(-1, 2)


def _midpoints(pads: list[Polygon]) -> np.ndarray:
    """Điểm giữa của các cặp pad giống nhau ở gần nhau: chỗ có thể là tâm 1 linh kiện 2 chân."""
    if len(pads) < 2:
        return np.empty((0, 2))
    c, area = _centers(pads), np.array([p.area for p in pads])
    pts = points(c)
    i, j = STRtree(pts).query(pts, predicate="dwithin", distance=PAIR)
    ok = (i != j) & (np.abs(area[i] - area[j]) <= 0.06 * np.maximum(area[i], area[j]))
    i, j = i[ok], j[ok]
    d = np.hypot(*(c[i] - c[j]).T)
    order = np.lexsort((d, i))
    i, j = i[order], j[order]
    first = np.searchsorted(i, i, side="left")
    near = np.arange(len(i)) - first < 6                # mỗi pad chỉ xét 6 pad giống nó gần nhất
    i, j = i[near], j[near]
    one = i < j
    back = set(zip(j[~one].tolist(), i[~one].tolist()))
    pairs = set(zip(i[one].tolist(), j[one].tolist())) | back
    return np.array([(c[a] + c[b]) / 2 for a, b in pairs]).reshape(-1, 2)


def _votes(mids: np.ndarray, pts: np.ndarray, flip: bool) -> list[tuple[int, np.ndarray, np.ndarray]]:
    """[(số tâm khớp, ma trận, điểm giữa đã dùng)]: từng cách đặt bo, cách khớp nhiều nhất đứng trước."""
    if len(mids) < 3 or len(pts) < 3:
        return []
    tree = STRtree(points(mids))
    rng = np.random.default_rng(1)
    few = pts if len(pts) <= 220 else pts[rng.choice(len(pts), 220, replace=False)]
    found = []
    for angle in (0, 90, 180, 270):
        m = _rigid(angle, flip, 0, 0)[:, :2]
        d = (mids[:, None, :] - (few @ m.T)[None, :, :]).reshape(-1, 2)
        for shift in (0.0, 0.5):                        # 2 lưới lệch nửa ô: đỉnh nằm đúng mép ô không bị chia đôi
            cell = np.floor(d / 0.3 + shift).astype(np.int64)
            keys, n = np.unique(cell[:, 0] * 10_000_000 + cell[:, 1], return_counts=True)
            good = np.argsort(-n)[:400]
            good = good[n[good] >= max(3, 0.35 * n[good[0]])]
            for k in keys[good]:
                cy = (k + 5_000_000) % 10_000_000 - 5_000_000
                cx = (k - cy) // 10_000_000
                found.append((angle, ((cx + 0.5 - shift) * 0.3, (cy + 0.5 - shift) * 0.3)))
    out, seen = [], set()
    for angle, go in found:
        at = pts @ _rigid(angle, flip, 0, 0)[:, :2].T
        for reach in (0.4, NEAR):                       # chỉnh tinh: lấy trung vị độ lệch của các tâm đã khớp
            a, b = tree.query(points(at + go), predicate="dwithin", distance=reach)
            if len(a) < 3:
                break
            go = tuple(np.median(mids[b] - at[a], axis=0))
        else:
            a, b = tree.query(points(at + go), predicate="dwithin", distance=NEAR)
            key = (angle, round(go[0], 1), round(go[1], 1))
            if len(a) >= 3 and key not in seen:
                seen.add(key)
                out.append((len(set(a.tolist())), _rigid(angle, flip, *go), np.unique(b)))
    return sorted(out, key=lambda t: -t[0])


def _explained(m: np.ndarray, pts: np.ndarray, c: np.ndarray, tree: STRtree) -> int:
    """Đặt bo như m thì bao nhiêu linh kiện (kể cả IC, cổng nối) có pad đối xứng quanh tâm."""
    at = pts @ m[:, :2].T + m[:, 2]
    i, j = tree.query(points(at), predicate="dwithin", distance=10.0)
    a, _ = tree.query(points(2 * at[i] - c[j]), predicate="dwithin", distance=0.1)
    return len(np.unique(i[a]))


def _take(votes, count: int, every: np.ndarray, pads: list[Polygon]) -> tuple[list[np.ndarray], float]:
    """Nhận lần lượt các chỗ đặt bo, cách giải thích được nhiều linh kiện nhất trước. 2 bo không thể nằm đè lên nhau: mạch có
    hoa văn lặp (dải LED, dãy tụ) trượt đi 1 nấc vẫn khớp nhiều tâm nhưng không phải bo thứ hai."""
    if not votes:
        return [], 0.0
    c = _centers(pads)
    tree = STRtree(points(c))
    ranked = []
    for n, m, mids in votes[:400]:
        if n >= 0.7 * votes[0][0]:
            home = m[0, 0] == 1 and math.hypot(m[0, 2], m[1, 2]) < 0.05       # cùng gốc toạ độ: khả năng cao nhất
            ranked.append((n + _explained(m, every, c, tree) + 0.5 * home, n, m))
    ranked.sort(key=lambda t: -t[0])
    hull = MultiPoint(every).convex_hull.buffer(0.5)
    out, taken = [], []
    for score, n, m in ranked:
        if score < 0.75 * ranked[0][0]:
            break
        here = affinity.affine_transform(hull, (m[0, 0], m[0, 1], m[1, 0], m[1, 1], m[0, 2], m[1, 2]))
        if all(here.intersection(t).area < 0.4 * hull.area for t in taken):
            taken.append(here)
            out.append(m)
    return sorted(out, key=lambda m: (-round(m[1, 2], 0), round(m[0, 2], 0))), ranked[0][1] / max(1, count)


def _two_pins(spots: list[tab.Spot]) -> np.ndarray:
    """Tâm các linh kiện chắc là 2 chân (R, C, L, D…); ít quá thì lấy tất cả."""
    two = [(s.x, s.y) for s in spots if re.match(r"(?:R|C|L|D|FB|LED|TC|BC|CB|Z|F)\d", s.ref, re.I)]
    return np.array(two if len(two) >= 6 else [(s.x, s.y) for s in spots], float).reshape(-1, 2)


def find_spots(spots: list[tab.Spot], pads: dict[str, list[Polygon]], outline: Polygon) -> Fit:
    """Tìm mọi chỗ đặt bo trong panel. Không đủ căn cứ thì coi toạ độ đã cùng gốc với Gerber (auto = False)."""
    got: dict[str, tuple[list, float]] = {}
    for side in (TOP, BOT):
        mine = [s for s in spots if s.side == side]
        mids = _midpoints(pads.get(side, []))
        pts = _two_pins(mine)
        every = np.array([(s.x, s.y) for s in mine], float).reshape(-1, 2)
        tries = [_take(_votes(mids, pts, False), len(pts), every, pads.get(side, []))]
        if side == BOT:                                 # có phần mềm ghi toạ độ mặt BOT theo kiểu nhìn từ dưới lên
            tries.append(_take(_votes(mids, pts, True), len(pts), every, pads.get(side, [])))
        got[side] = max(tries, key=lambda t: t[1])
    good = {s: v for s, v in got.items() if v[0] and v[1] >= 0.4}
    if good:
        lead = max(good, key=lambda s: good[s][1] * min(20, sum(p.side == s for p in spots)))
        out = {}
        for side in (TOP, BOT):
            same = good.get(side)
            # mặt kia ít linh kiện 2 chân nên tự nó không chắc: dùng chỗ đặt của mặt chắc hơn
            out[side] = same[0] if same and len(same[0]) == len(good[lead][0]) else good[lead][0]
        return Fit(out, good[lead][1])
    return Fit({TOP: [_rigid(0, False, 0, 0)], BOT: [_rigid(0, False, 0, 0)]}, max(v[1] for v in got.values()), False)


# ------------------------------------------------------------------ pad nào của linh kiện nào
def assign_pads(comps: list[Comp], pads: list[Polygon]) -> tuple[list[list[int]], list[int]]:
    """(các pad của từng linh kiện, các pad không thuộc linh kiện nào). Mọi thứ cùng 1 mặt.

    Sai kiểu nào cũng hại: nhận vơ pad của con bị sót thì không ai biết là sót (jig cấn), nhận thiếu thì báo nhầm.
      lượt 1 – hầu hết vỏ có pad đối xứng qua tâm: pad về con gần nhất mà nó đối xứng (`_symmetric`);
      lượt 2 – vỏ thiếu vài pad đối xứng (SOT-23-5, SOT-223) hoặc chỉ đối xứng gương (SOT-23, DPAK, cổng nối) (`_rest`);
      lượt 3 – con nào vẫn chưa có pad nào thì nhận cụm pad lạc trùm lên tâm nó (`_rescue`)."""
    own: list[list[int]] = [[] for _ in comps]
    if not pads:
        return own, []
    if not comps:
        return own, list(range(len(pads)))
    c, area = _centers(pads), np.array([p.area for p in pads])
    at = np.array([(k.x, k.y) for k in comps], float)
    who = _symmetric(comps, at, c, area, pads)
    _rest(comps, at, c, area, who)
    _rescue(comps, at, pads, who)
    for p, k in enumerate(who):
        if k >= 0:
            own[k].append(p)
    return own, np.nonzero(who < 0)[0].tolist()


def _symmetric(comps, at, c, area, pads) -> np.ndarray:
    """Số thứ tự linh kiện của từng pad (-1 = chưa có). Nhiều con cùng đòi 1 pad thì về con gần nhất; con đó bị loại (`dead`) thì
    pad về con gần kế tiếp, lặp tới khi không còn gì đổi."""
    none = np.full(len(c), -1)
    tree = STRtree(points(c))
    k, p = tree.query(points(at), predicate="dwithin", distance=40.0)
    a, b = tree.query(points(2 * at[k] - c[p]), predicate="dwithin", distance=0.1)          # pad ở vị trí đối xứng
    same = np.abs(area[p[a]] - area[b]) <= 0.35 * np.maximum(area[p[a]], area[b])
    hit, first = np.unique(a[same], return_index=True)
    if not len(hit):
        return none
    k, p, q = k[hit], p[hit], b[same][first]
    d = np.hypot(*(at[k] - c[p]).T)
    half = np.array([math.hypot(g[2] - g[0], g[3] - g[1]) / 2 for g in (g.bounds for g in pads)])[p]
    most = np.array([_pin_count(x.package, x.ref) for x in comps])[k]
    pair = (most == 0) & np.array([bool(_TWO.match(x.ref)) for x in comps])[k]
    reach = np.array([_reach(x.package, x.ref) for x in comps])[k]
    ok = (most != 3) & (d <= reach)                         # vỏ 3 chân không có 2 pad nào đối xứng tâm
    k, p, q, d, half, most, pair = (v[ok] for v in (k, p, q, d, half, most, pair))
    key = k.astype(np.int64) * len(c)
    row = np.argsort(key + p, kind="stable")
    k, p, q, d, half, most, pair, key = (v[row] for v in (k, p, q, d, half, most, pair, key))      # xếp theo (linh kiện, pad)
    if not len(k):
        return none
    spot = np.searchsorted(key + p, key + q)
    spot = np.minimum(spot, len(k) - 1)
    twin = np.where((key + p)[spot] == key + q, spot, -1)                                   # dòng của pad đối xứng
    dead = twin < 0
    far_first = np.argsort(-d, kind="stable")

    def owners():
        who = none.copy()
        live = far_first[~dead[far_first]]
        who[p[live]] = live                                 # ghi sau cùng = gần nhất
        got = np.zeros(len(k), bool)
        got[who[who >= 0]] = True
        return who, got

    def too_far(got):
        """Con đã đủ số chân, hoặc pad cách phần pad phía trong quá xa: là của con khác tình cờ nằm đối xứng (dải LED cách đều, 2
        con trở 2 bên IC, bo lặp lại trong panel)."""
        i = np.nonzero(got)[0]
        i = i[np.lexsort((d[i], k[i]))]
        start = np.r_[True, k[i][1:] != k[i][:-1]]
        nth = np.arange(len(i)) - np.maximum.accumulate(np.where(start, np.arange(len(i)), 0))      # pad thứ mấy của con đó
        edge = np.where(d[i] < 0.05, 0.0, d[i] + half[i])   # pad giữa bụng không nói lên vỏ to cỡ nào
        seen = np.maximum.accumulate(edge + k[i] * 1e4) - k[i] * 1e4
        inner = np.where(start, 0.0, np.r_[0.0, seen[:-1]])
        bad = (most[i] > 0) & (nth >= most[i]) | (inner > 1e-6) & (d[i] - half[i] > 2.0 * inner + 1.0)
        head = np.maximum.accumulate(np.where(start, np.arange(len(i)), 0))
        ring = d[i] <= 1.05 * d[i][head] + 0.02             # vòng pad trong cùng của từng con
        ring2 = np.add.reduceat(ring, np.nonzero(start)[0])[np.cumsum(start) - 1] == 2
        bad |= pair[i] & ring2 & ~ring & (d[i][head] > 0.05)                                # R, C, L… vỏ lạ: 2 pad là đủ
        return i[np.maximum.accumulate(bad * (k[i] + 1)) == k[i] + 1]                       # từ chỗ hở trở ra đều bỏ

    for _ in range(60):
        who, got = owners()
        out = too_far(got)
        if not len(out):
            out = _copies(k, p, d, half, c, area, got)
        if not len(out):                                    # pad đối xứng đã về con khác: 1 trong 2 bên đòi nhầm, bỏ bên đòi xa hơn
            bad = got & ~got[twin]
            if not bad.any():
                break
            near = np.full(len(at), np.inf)
            np.minimum.at(near, k[got], np.maximum(d, 0.2)[got])
            strain = d / near[k]
            rival = who[q]                                  # dòng đang giữ pad đối xứng
            lose = bad & ((rival < 0) | ~bad[rival] | (strain >= strain[rival] - 1e-9))
            out = np.nonzero(lose)[0]
        dead[out] = True
    who, _ = owners()
    return np.where(who >= 0, k[who], -1)


def _copies(k, p, d, half, c, area, got) -> np.ndarray:
    """Phần pad phía ngoài là bản sao y hệt của phần phía trong: đó là con khác cùng loại nằm 2 bên, không phải của con này."""
    out = []
    i = np.nonzero(got)[0]
    i = i[np.lexsort((d[i], k[i]))]
    for g in np.split(i, np.nonzero(np.diff(k[i]))[0] + 1) if len(i) else []:
        if len(g) < 6:
            continue
        edge = np.maximum.accumulate(d[g] + half[g])
        cut = np.nonzero(d[g][1:] - half[g][1:] > edge[:-1] + 1.0 + 0.5 * edge[:-1])[0]
        if not len(cut) or cut[0] < 1:
            continue
        inner, outer = g[:cut[0] + 1], g[cut[0] + 1:]
        if len(outer) < 2 * len(inner) or len(inner) > 40:
            continue
        far = STRtree(points(c[p[outer]]))
        for o in outer[:len(inner) * 2]:
            move = c[p[o]] - c[p[inner[0]]]
            x, y = far.query(points(c[p[inner]] + move), predicate="dwithin", distance=0.06)
            if len(np.unique(x)) == len(inner) and (np.abs(area[p[outer[y]]] / area[p[inner[x]]] - 1) < 0.06).all():
                out.append(outer)
                break
    return np.concatenate(out) if out else np.empty(0, int)


def _rest(comps, at, c, area, who):
    """Không nhận bừa pad ở gần: pad dư ra chính là dấu hiệu có linh kiện bị sót."""
    held: dict[int, list[int]] = defaultdict(list)
    for p, k in enumerate(who):
        if k >= 0:
            held[int(k)].append(p)
    free = np.nonzero(who < 0)[0]
    if not len(free):
        return
    i, j = STRtree(points(c[free])).query(points(at), predicate="dwithin", distance=16.0)
    near: dict[int, list[int]] = defaultdict(list)
    for k, f in zip(i.tolist(), j.tolist()):
        near[k].append(int(free[f]))
    claims: dict[int, tuple[float, int]] = {}
    for k, ps in near.items():
        cos, sin = math.cos(math.radians(comps[k].rot)), math.sin(math.radians(comps[k].rot))
        turn = np.array([[cos, -sin], [sin, cos]])              # cột = trục ngang, trục dọc của linh kiện
        local = (c[ps] - at[k]) @ turn
        mine, most = held.get(k, []), _pin_count(comps[k].package, comps[k].ref)
        if len(mine) > 1:                                       # chân lẻ không có bạn đối xứng: phải cùng cỡ pad, đúng hàng, đúng bước chân
            base = (c[mine] - at[k]) @ turn
            gaps = np.hypot(*(base[:, None] - base[None]).transpose(2, 0, 1)) + np.eye(len(base)) * 1e9
            pitch, many = float(np.median(gaps.min(axis=1))), len(mine) >= 12
            x0, y0, x1, y1 = *(base.min(axis=0) - 0.1), *(base.max(axis=0) + 0.1)
            take = []
            for n, q in enumerate(local):
                step = np.hypot(*(base - q).T).min()
                # vỏ nhiều chân (BGA thiếu bi A1): phải đúng ô lưới, nếu không nó ăn cả pad của chip nhỏ sát bên
                fits = abs(step - pitch) < 0.05 and x0 < q[0] < x1 and y0 < q[1] < y1 if many else step <= 1.3 * pitch
                if fits and np.abs(base - q).min() < 0.08 and np.abs(area[mine] / area[ps[n]] - 1).min() < (0.03 if many else 0.15):
                    take.append(n)
            if most:
                take = sorted(take, key=lambda n: math.hypot(*local[n]))[:max(0, most - len(mine))]
        elif mine:                                              # điểm đo, chốt 1 pad
            continue
        else:
            take = [n for n in _mirrored(local, area[ps]) if math.hypot(*local[n]) <= _reach(comps[k].package, comps[k].ref)][:most or None]
            if take and not MultiPoint(local[take]).convex_hull.buffer(0.3).contains(Point(0, 0)):
                take = []                                       # cả cụm nằm lệch 1 bên: là con khác ở cạnh
        for n in take:
            r = math.hypot(*local[n])
            if ps[n] not in claims or r < claims[ps[n]][0]:
                claims[ps[n]] = (r, k)
    for p, (_, k) in claims.items():
        who[p] = k


def _rescue(comps, at, pads, who):
    """Linh kiện dán nào cũng phải có pad: con chưa có pad nào thì nhận cụm pad lạc nằm cân quanh tâm nó (cổng nối không đối xứng).
    Cụm chỉ liếm qua tâm là của con khác: nhận bừa thì 1 con BGA bị sót cũng biến mất."""
    empty = np.setdiff1d(np.arange(len(at)), who)
    free = np.nonzero(who < 0)[0]
    if not len(empty) or not len(free):
        return
    groups = clusters([pads[i] for i in free])
    tree = STRtree(groups)
    a, b = tree.query(points(at[empty]), predicate="dwithin", distance=0.3)
    inside, which = tree.query([pads[i].representative_point() for i in free], predicate="intersects")
    for e, g in zip(a.tolist(), b.tolist()):
        x0, y0, x1, y1 = groups[g].bounds
        off, size = math.dist(at[empty[e]], ((x0 + x1) / 2, (y0 + y1) / 2)), max(x1 - x0, y1 - y0)
        k = comps[empty[e]]
        if off <= 0.25 * size + 0.1 and size / 2 <= _reach(k.package, k.ref) + 1.0:
            who[free[inside[which == g]]] = empty[e]


def _mirrored(local: np.ndarray, area: np.ndarray) -> list[int]:
    """Pad đối xứng gương qua trục ngang hoặc trục dọc của linh kiện, gần tâm trước; dừng ở chỗ hở quá xa."""
    best: list[int] = []
    for axis in (0, 1):
        flip = local * ([1, -1] if axis == 0 else [-1, 1])
        gap = np.hypot(*(flip[:, None, :] - local[None, :, :]).transpose(2, 0, 1))
        twin = (gap < 0.1) & (np.abs(area[:, None] / area[None, :] - 1) < 0.1)
        ok = np.nonzero(twin.any(axis=1))[0]
        ok = ok[np.argsort(np.hypot(*local[ok].T))]
        got: list[int] = []
        reach = 0.0
        for n in ok:
            r = math.hypot(*local[n])
            if r > (2.2 * reach + 1.0 if got else 5.0):
                break
            got.append(int(n))
            reach = max(reach, r)
        if len(got) > len(best) or len(got) == len(best) and got and \
                np.hypot(*local[got].T).sum() < np.hypot(*local[best].T).sum():
            best = got
    return best if len(best) >= 2 else []


# cỡ chip: mã inch -> dài (mm)
_CHIPS = {"01005": 0.4, "0201": 0.6, "0402": 1.0, "0603": 1.6, "0805": 2.0, "1008": 2.5, "1206": 3.2, "1210": 3.2, "1218": 3.2, "1806": 4.5,
          "1808": 4.5, "1812": 4.5, "1825": 4.5, "2010": 5.0, "2220": 5.7, "2225": 5.7, "2512": 6.4, "2920": 7.4}
_CHIP = re.compile(r"(?<!\d)(" + "|".join(_CHIPS) + r")(?!\d)")
_TWO = re.compile(r"(?:R|C|L|D|FB|F|TC|BC|CB|LED|Z|ZD|B)\d", re.I)             # RP, RN, CN… là trở dãy / cổng nối, không phải 2 chân
# (mẫu tên vỏ, số pad – 0 = lấy theo số trong tên, tâm pad xa nhất cách tâm vỏ)
_PINS = ((r"SOT-?223|TO-?261", 4, 4.6), (r"SOT-?89", 4, 2.8), (r"SOT-?(?:23|323|523|723|346)(?![-_]?[4-9])|SC-?(?:59|75)(?![-_]?[4-9])", 3, 2.4),
         (r"SC-?70", 0, 2.4),
         (r"D2PAK|TO-?263", 0, 11.0), (r"DPAK|TO-?252", 3, 8.0), (r"SOT-?23-?([4-9])", 0, 2.6),
         (r"SOD|DO-?21[34]|MELF|(?<![A-Z])SM[ABC](?![A-Z])", 2, 4.8))


def _pin_count(package: str, ref: str = "") -> int:
    """Số pad tối đa của vỏ quen; 0 = không biết. File không ghi vỏ thì con tên R…, C… coi là 2 chân."""
    for pat, n, _ in _PINS:
        m = re.search(pat, package, re.I)
        if m:
            return n or (int(m.group(1)) if m.groups() else 0)
    if _TWO.match(ref) and _CHIP.search(package):
        return 2
    return 2 if not package and re.match(r"[RC]\d", ref, re.I) else 0


def _reach(package: str, ref: str = "") -> float:
    """Tâm pad xa nhất có thể cách tâm vỏ bao nhiêu (mm), đoán theo tên vỏ; 40 = không biết."""
    for pat, _, far in _PINS:
        if re.search(pat, package, re.I):
            return far
    m = _CHIP.search(package) if _TWO.match(ref) else None
    if m:
        return _CHIPS[m.group(1)] / 2 + 1.2
    # '5.0x5.0mm', '4.4x6.5mm', 'L2.9-W1.3': thân vỏ. '2x20_P2.54mm' là số hàng × số chân nên không tính
    m = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)\s*mm", package, re.I) or \
        re.search(r"L(\d+(?:\.\d+)?)-W(\d+(?:\.\d+)?)", package, re.I)
    if m:
        return math.hypot(float(m.group(1)), float(m.group(2))) / 2 + 2.5
    return 40.0


def shape_from_pads(comp: Comp, pads: list[Polygon]) -> Polygon:
    """Vùng bao pad: hình chữ nhật theo hướng linh kiện."""
    hull = union(pads).convex_hull
    a = math.radians(comp.rot)
    cos, sin = math.cos(a), math.sin(a)
    pts = np.array(hull.exterior.coords) - (comp.x, comp.y)
    u, v = pts @ (cos, sin), pts @ (-sin, cos)
    ring = [(u.min(), v.min()), (u.max(), v.min()), (u.max(), v.max()), (u.min(), v.max())]
    return Polygon([(comp.x + p * cos - q * sin, comp.y + p * sin + q * cos) for p, q in ring])


def body_box(comp: Comp, long: float, wide: float, pads: list[Polygon]) -> Polygon:
    """Thân dài × rộng đặt tại tâm linh kiện. Thư viện mỗi nơi để góc 0 một kiểu: chọn hướng trùm pad nhiều hơn."""
    def at(l, w):
        a = math.radians(comp.rot)
        cos, sin = math.cos(a), math.sin(a)
        return Polygon([(comp.x + p * cos - q * sin, comp.y + p * sin + q * cos)
                        for p, q in ((-l / 2, -w / 2), (l / 2, -w / 2), (l / 2, w / 2), (-l / 2, w / 2))])
    one, two = at(long, wide), at(wide, long)
    if not pads or abs(long - wide) < 0.05:
        return one if pads or abs(long - wide) < 0.05 else union([one, two]).convex_hull
    mine = union(pads)
    p, q = one.buffer(0.3).intersection(mine).area, two.buffer(0.3).intersection(mine).area
    if abs(p - q) > 0.02 * mine.area:
        return one if p > q else two
    # 2 hướng trùm pad như nhau: thân nằm dọc theo phía vùng pad dài hơn
    x0, y0, x1, y1 = _local_bounds(comp, mine)
    return one if (x1 - x0) >= (y1 - y0) else two


def _local_bounds(comp: Comp, geom):
    a = math.radians(comp.rot)
    pts = np.array([c for g in polygons(geom) for c in g.exterior.coords]) - (comp.x, comp.y)
    u, v = pts @ (math.cos(a), math.sin(a)), pts @ (-math.sin(a), math.cos(a))
    return u.min(), v.min(), u.max(), v.max()


# ------------------------------------------------------------------ dựng Board
def _clean(package: str) -> str:
    """'ThuVien:C_0805_2012Metric' -> bỏ tên thư viện."""
    return package.rsplit(":", 1)[-1].strip()


def join_bom(spots: list[tab.Spot], bom: list[tab.BomLine]) -> tuple[list[tab.Spot], list[tuple[str, str]]]:
    """Gắn mã / vỏ từ BOM vào từng vị trí, bỏ linh kiện không gắn; báo các ký hiệu không khớp."""
    notes: list[tuple[str, str]] = []
    if not bom:
        return spots, notes
    line = {r.upper(): b for b in bom for r in b.refs}
    out, alone = [], []
    for s in spots:
        b = line.get(s.ref.upper())
        if b is None:
            alone.append(s.ref)
        elif b.skip:
            continue
        else:
            s.code, s.package, s.value = b.code or s.code, b.package or s.package, b.value or s.value
        out.append(s)
    known = {s.ref.upper() for s in spots}
    lost = [r for b in bom if not b.skip for r in b.refs if r.upper() not in known and not NOT_PART.match(r)]
    short = lambda v: ", ".join(v[:12]) + (f" … (+{len(v) - 12})" if len(v) > 12 else "")  # noqa: E731
    if lost:
        notes.append(("warning", tr("Có trong BOM nhưng không có toạ độ: {list}. Kiểm xem có phải linh kiện dán ở mặt úp "
                                    "xuống jig không.", list=short(lost))))
    if alone:
        notes.append(("info", tr("Có toạ độ nhưng không có trong BOM: {list}. Vẫn tính là có gắn.", list=short(alone))))
    return out, notes


def from_gerber(files: list[Source], layout: Layout | None = None) -> tuple[Board, Fit]:
    by = defaultdict(list)
    for f in files:
        by[f.kind].append(f)
    if not by[gb.OUTLINE]:
        raise ValueError(tr("Chưa có Gerber lớp viền panel (Outline / Profile / .GKO / .GM1). BOM và pick and place không có "
                            "viền panel nên bắt buộc phải có file này."))
    lines = [ln for f in by[gb.OUTLINE] for ln in gb.read_gerber(f.text, want_shapes=False).lines]
    outline = gb.outline_from(lines)
    notes: list[tuple[str, str]] = []
    if outline.is_empty:
        if not lines:
            raise ValueError(tr("File viền {f} không có nét nào.", f=by[gb.OUTLINE][0].name))
        outline = MultiPoint([p for ln in lines for p in ln.coords]).envelope
        notes.append(("warning", tr("Viền panel trong Gerber bị hở: tạm lấy hình chữ nhật bao ngoài. Hãy kiểm lại kích thước.")))
    pads = {}
    for side in (TOP, BOT):
        if by[gb.PASTE[side]]:
            read = [gb.read_gerber(f.text) for f in by[gb.PASTE[side]]]
            notes += [("warning", f"{by[gb.PASTE[side]][0].name}: {w}") for g in read for w in g.warnings]
            zone = outline.buffer(1)
            pads[side] = [p for g in read for p in g.shapes if p.area > 0.005 and zone.contains(p.representative_point())]
    holes = [h for kind, mạ in ((gb.DRILL, True), ("npth", False)) for f in by[kind] for h in gb.read_drill(f.text, mạ)]
    spots: list[tab.Spot] = []
    seen = set()
    for f in by["place"]:                                       # có khi gửi cả file chung 2 mặt lẫn file từng mặt: bỏ dòng trùng
        for s in tab.read_place(tab.read_rows(f.name, f.data)):
            mark = (s.ref, s.side, round(s.x, 1), round(s.y, 1))
            if mark not in seen:
                seen.add(mark)
                spots.append(s)
    bom = [b for f in by["bom"] for b in tab.read_bom(tab.read_rows(f.name, f.data))]
    spots, more = join_bom(spots, bom)
    notes += more
    spots = [s for s in spots if not NOT_PART.match(s.ref)]
    if layout:
        fit = Fit({TOP: layout.matrices(), BOT: layout.matrices()}, 0.0, False)
    else:
        fit = find_spots(spots, pads, outline) if spots else Fit({TOP: [], BOT: []}, 0.0, False)
    comps = []
    for side in (TOP, BOT):
        for n, m in enumerate(fit.spots[side]):
            at = (m[0, 0], m[0, 1], m[1, 0], m[1, 1], m[0, 2], m[1, 2])
            comps += [Comp(s.ref, s.side, s.x, s.y, s.rot, s.code, _clean(s.package), s.value).moved(at, board=n)
                      for s in spots if s.side == side]
    boards = max(len(v) for v in fit.spots.values()) if spots else 1
    board = Board(outline, comps, pads, holes, max(1, boards), os.path.basename(files[0].path), "gerber", notes)
    if spots:
        _report_fit(board, fit, bool(layout))
    else:
        notes.append(("warning", tr("Chưa có file pick and place: chỉ khoét theo pad có kem hàn, không biết từng linh kiện.")))
    return board, fit


def _report_fit(board: Board, fit: Fit, manual: bool):
    zone = board.outline.buffer(2)
    out = [c.ref for c in board.comps if not zone.contains(Point(c.x, c.y))]
    if len(out) > 0.1 * len(board.comps):
        board.notes.append(("error", tr("{n} linh kiện nằm ngoài viền panel: toạ độ pick and place chưa khớp Gerber. Hãy nhập cách "
                                        "đặt bo bằng tay.", n=len(out))))
    elif not fit.auto and not manual and board.pads:
        board.notes.append(("warning", tr("Không đủ linh kiện 2 chân để tự khớp pick and place với Gerber: đang coi 2 file cùng gốc "
                                          "toạ độ. Xem hình: khung linh kiện phải nằm trên pad.")))
    if fit.auto:
        board.notes.append(("info", tr("Đã khớp pick and place vào Gerber: {b} bo, {p} linh kiện 2 chân nằm đúng giữa 2 pad.",
                                       b=board.boards, p=f"{fit.share:.0%}")))


def fill_bodies(board: Board, sizes) -> dict[str, list[Polygon]]:
    """Điền hình chiếu cho linh kiện đọc từ pick and place. sizes(comp) -> (dài, rộng) hoặc None (lấy từ kho).
    Trả về pad không thuộc linh kiện nào của từng mặt."""
    lost = {}
    for side, pads in board.pads.items():
        mine = [c for c in board.comps if c.side == side]
        known = [(c, sizes(c)) for c in mine]
        own, free = assign_pads(mine, pads)
        for (c, size), idx in zip(known, own):
            got = [pads[i] for i in idx]
            parts = [shape_from_pads(c, got)] if got else []
            if size:
                parts.append(body_box(c, max(size), min(size), got))
            c.body, c.by_pads = union(parts) if parts else None, not size
        cover = union([c.body.buffer(0.05) for c in mine if c.body is not None]) if mine else Polygon()
        lost[side] = [pads[i] for i in free if not cover.contains(pads[i].centroid)]
    for c in board.comps:
        if c.side not in board.pads:
            size = sizes(c)
            c.body, c.by_pads = body_box(c, max(size), min(size), []) if size else None, False
    return lost


def clusters(pads: list[Polygon], gap: float = 1.3) -> list[Polygon]:
    """Gom pad lạc thành từng cụm (mỗi cụm chắc là 1 linh kiện) -> vùng bao.

    2 dãy pad giống hệt nhau nằm đối diện (SOIC, QFP, cuộn cảm to) là của cùng 1 con: thân nó nằm ở giữa nên phải bao cả giữa."""
    if not pads:
        return []
    groups = polygons(union([box(*p.bounds).buffer(gap / 2, join_style=2) for p in pads]))
    mine: list[list[Polygon]] = [[] for _ in groups]
    who, which = STRtree(groups).query([p.representative_point() for p in pads], predicate="within")
    for p, g in zip(who.tolist(), which.tolist()):
        mine[g].append(pads[p])
    hulls = [union(ps).convex_hull for ps in mine]
    out = list(hulls)
    size = [(b[2] - b[0], b[3] - b[1]) for b in (h.bounds for h in hulls)]
    mid = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in (h.bounds for h in hulls)]
    near = STRtree(hulls)
    for i, h in enumerate(hulls):
        big = max(size[i])
        for k in near.query(h, predicate="dwithin", distance=min(40.0, 3 * big + 2)).tolist():
            if k <= i or len(mine[i]) != len(mine[k]) or max(abs(a - b) for a, b in zip(size[i], size[k])) > 0.05:
                continue
            d = [abs(a - b) for a, b in zip(mid[i], mid[k])]
            along = 1 if d[0] < d[1] else 0                     # 2 dãy cách nhau theo X (0) hay Y (1)
            facing = size[i][1 - along] >= 0.9 * size[i][along] if len(mine[i]) > 1 else h.area >= 3.0
            if d[1 - along] < 0.1 and facing:
                both = union([h, hulls[k]]).convex_hull
                if not any(n not in (i, k) and len(mine[n]) >= len(mine[i]) for n in near.query(both.buffer(-0.05), predicate="intersects")):
                    out.append(both)
    return polygons(union(out))


def side_name(side: str) -> str:
    return SIDE_NAMES[side]
