"""Kiểm tra nhanh khả năng lên thiếc của jig hàn sóng (không chạy CFD).

Nhận lưới tấm đáy jig và PCB người dùng đã chỉ (`wave_step`; đáy jig ở phía Z nhỏ), đổi tấm đáy thành bản đồ độ cao, lấy
các lỗ thủng trong vùng đã khoanh làm cửa hàn, gán chân linh kiện rồi tính mặt thiếc dâng tới đâu trong từng cửa.

Cách tính: hình cân bằng của thiếc trong từng cửa (`solder_reach`: sức căng mặt ngoài + trọng lượng, có trần PCB và vát đáy
jig), tính 2 lần: trường hợp thường và trường hợp xấu (sóng thấp hơn, vách đẩy thiếc mạnh hơn). Cả 2 đều tới = chắc tới.
Thêm quy tắc của nhà làm jig: bề rộng cửa so với chiều sâu, khoảng cách chân tới thành (nguồn ghi trong README).
Chỉ là cân bằng tĩnh: chưa xét khí kẹt, dòng chảy, nhiệt, flux – hàn thử mới biết chắc.
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import cached_property

import numpy as np

GRID = 0.25                 # mm – ô bản đồ độ cao
SIGMA, RHO, G = 0.5, 7400.0, 9.81          # thiếc lỏng: sức căng bề mặt N/m, khối lượng riêng kg/m³
JIG_ANGLE = 135.0           # góc thấm ướt của thiếc trên vật liệu jig (độ) – không tìm được số đo công bố
BAD_ANGLE, LEVEL_DROP = 150.0, 0.5         # trường hợp xấu: vách đẩy thiếc mạnh hơn, sóng thấp hơn (mm)
PCB_ANGLE = 120.0           # góc thấm trên lớp phủ xanh của PCB
NARROW, WIDE = 1.0, 1.7     # bề rộng cửa / chiều sâu tới PCB: dưới 1 là khe hẹp, từ 1.7 là đủ rộng cho thiếc không chì
PIN_WALL = 2.5              # mm – chân gần thành hơn thì lỗi hàn tăng rõ (có đo, thiếc không chì)
# lý do hạ mức đánh giá (hiện cho người dùng, phải có bản dịch)
NO_REACH = "Thiếc không vào tới PCB."
EDGE = "Mức sóng sát giới hạn: sóng thấp đi một chút là thiếc không tới."
SLIM = "Cửa hẹp so với chiều sâu: nên mở rộng cửa."
CORNER = "Có góc / khe hẹp thiếc khó vào."
GAS = "PCB kín, khí dễ bị kẹt trong cửa."
EASY = "Dễ lên thiếc."
PIN_NEAR = "Có chân cách thành cửa dưới 2.5 mm."
A2 = SIGMA / (RHO * G) * 1e6               # bình phương chiều dài mao dẫn, mm²
MIN_WINDOW = 20.0           # mm² – lỗ nhỏ hơn không phải cửa hàn
RIM = 3.0                   # mm – chỉ chấm dải sát thành cửa: ở đó đạt thì giữa cửa cũng đạt (người dùng yêu cầu)
PCB_THICKNESS = 1.6
MAX_PIN_AREA = 40.0         # mm² – phần nhô dưới PCB lớn hơn là linh kiện dán, không phải chân
GOOD, WARN, BAD = "dat", "canh_bao", "loi"


@dataclass
class Window:
    """1 cửa hàn. `mask` theo lưới của WaveJig."""
    name: str
    mask: np.ndarray
    seat: float                               # cao độ mặt dưới PCB tính từ đáy jig
    area: float
    box: tuple                                # xmin, ymin, xmax, ymax
    state: np.ndarray | None = None           # 0 ngoài cửa, 1 thiếc không tới, 2 chưa chắc, 3 chắc tới
    width: float = 0.0                        # đường kính vòng tròn lớn nhất lọt trong cửa, mm
    why: list = field(default_factory=list)   # lý do hạ mức đánh giá
    status: str = BAD
    touch: float = 0.0                        # phần dải sát thành (`rim`) chắc có thiếc
    pins: list = field(default_factory=list)

    @cached_property
    def rim(self) -> np.ndarray:
        """Phần cửa cách thành không quá RIM."""
        return near_wall(self.mask, RIM / GRID)


@dataclass
class Pin:
    mask: np.ndarray
    x: float
    y: float
    tip: float                                # cao độ đầu chân tính từ đáy jig
    status: str = BAD


@dataclass
class WaveJig:
    verts: np.ndarray                         # tấm đáy, dời đáy về z = 0
    tris: np.ndarray
    top: np.ndarray
    bot: np.ndarray
    solid: np.ndarray
    x0: float
    y0: float
    windows: list
    pcb_fit: list = field(default_factory=list)        # độ khớp PCB với từng hốc (0..1)
    lift: float = 0.0                         # cao độ đáy jig trong file STEP

    def extent(self, mask):
        j, i = np.nonzero(mask)
        return (self.x0 + i.min() * GRID, self.y0 + j.min() * GRID,
                self.x0 + (i.max() + 1) * GRID, self.y0 + (j.max() + 1) * GRID)


# ------------------------------------------------------------------ bản đồ độ cao
def height_map(verts, tris, x0, y0, nx, ny, step=GRID):
    """(cao nhất, thấp nhất, có vật liệu) tại tâm từng ô: chiếu tia thẳng đứng, quét từng tam giác theo hàng ô."""
    top, bot = np.full(nx * ny, -np.inf), np.full(nx * ny, np.inf)
    p = np.asarray(verts, float)[np.asarray(tris)]
    # lệch rất nhỏ khỏi tâm ô để tia không trúng đúng cạnh tam giác
    X, Y, Z = (p[:, :, 0] - x0) / step - 0.50013, (p[:, :, 1] - y0) / step - 0.50017, p[:, :, 2]
    det = (X[:, 1] - X[:, 0]) * (Y[:, 2] - Y[:, 0]) - (Y[:, 1] - Y[:, 0]) * (X[:, 2] - X[:, 0])
    lo = np.maximum(np.ceil(Y.min(axis=1)).astype(int), 0)
    hi = np.minimum(np.floor(Y.max(axis=1)).astype(int), ny - 1)
    ok = (np.abs(det) > 1e-12) & (hi >= lo)
    X, Y, Z, det, lo, hi = (a[ok] for a in (X, Y, Z, det, lo, hi))
    gx = ((Z[:, 1] - Z[:, 0]) * (Y[:, 2] - Y[:, 0]) - (Z[:, 2] - Z[:, 0]) * (Y[:, 1] - Y[:, 0])) / det
    gy = ((Z[:, 2] - Z[:, 0]) * (X[:, 1] - X[:, 0]) - (Z[:, 1] - Z[:, 0]) * (X[:, 2] - X[:, 0])) / det
    for tri, k in _spans(hi - lo + 1, 1_000_000):
        row = lo[tri] + k
        a, b = np.full(len(tri), np.inf), np.full(len(tri), -np.inf)
        for u, v in ((0, 1), (1, 2), (2, 0)):
            y1, y2 = Y[tri, u], Y[tri, v]
            on = (np.minimum(y1, y2) <= row) & (np.maximum(y1, y2) >= row) & (y1 != y2)
            x = X[tri, u] + (row - y1) * (X[tri, v] - X[tri, u]) / np.where(on, y2 - y1, 1.0)
            a, b = np.where(on, np.minimum(a, x), a), np.where(on, np.maximum(b, x), b)
        good = b >= a
        tri, row = tri[good], row[good]
        i0 = np.maximum(np.ceil(a[good]).astype(int), 0)
        count = np.maximum(np.minimum(np.floor(b[good]).astype(int), nx - 1) - i0 + 1, 0)
        for r, k in _spans(count, 4_000_000):
            i, t = i0[r] + k, tri[r]
            z = Z[t, 0] + gx[t] * (i - X[t, 0]) + gy[t] * (row[r] - Y[t, 0])
            np.maximum.at(top, row[r] * nx + i, z)
            np.minimum.at(bot, row[r] * nx + i, z)
    top, bot = top.reshape(ny, nx), bot.reshape(ny, nx)
    return top, bot, np.isfinite(top)


def _spans(count, most):
    """Mỗi mục n có count[n] phần tử: trả từng mẻ (số thứ tự mục, thứ tự trong mục), mỗi mẻ khoảng `most` phần tử."""
    total = np.concatenate([[0], np.cumsum(count)])
    s = 0
    while s < len(count):
        e = max(s + 1, int(np.searchsorted(total, total[s] + most, "right")) - 1)
        n = np.repeat(np.arange(s, e), count[s:e])
        yield n, np.arange(len(n)) - (total[n] - total[s])
        s = e


def label(mask):
    """Đánh số các vùng liền nhau (4 hướng). Trả về (mảng số, số vùng); 0 = nền."""
    parent: list[int] = []

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    out, prev = np.zeros(mask.shape, np.int32), []
    for j, row in enumerate(mask):
        d = np.diff(np.concatenate([[0], row.astype(np.int8), [0]]))
        runs = []
        k = 0
        for a, b in zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]):
            n = len(parent)
            parent.append(n)
            while k < len(prev) and prev[k][1] <= a:
                k += 1
            m = k
            while m < len(prev) and prev[m][0] < b:
                parent[find(prev[m][2])] = find(n)
                m += 1
            runs.append((a, b, n))
            out[j, a:b] = n + 1
        prev = runs
    if not parent:
        return out, 0
    roots = np.array([find(i) for i in range(len(parent))])
    _, num = np.unique(roots, return_inverse=True)
    return np.concatenate([[0], num + 1])[out], int(num.max()) + 1


def grow(mask, n):
    """Nở vùng ra n ô."""
    m = mask.copy()
    for _ in range(n):
        g = m.copy()
        g[1:] |= m[:-1]
        g[:-1] |= m[1:]
        g[:, 1:] |= m[:, :-1]
        g[:, :-1] |= m[:, 1:]
        m = g
    return m


def near_wall(mask, r):
    """Các ô của `mask` có ô ngoài `mask` trong bán kính r ô (khoảng cách thẳng, không theo ô vuông)."""
    out = np.zeros(mask.shape, bool)
    j, i = np.nonzero(mask)
    if not len(j):
        return out
    n = int(r) + 1
    s = np.s_[j.min():j.max() + 1, i.min():i.max() + 1]
    m = np.pad(mask[s], n)
    count = np.pad(np.cumsum(~m, axis=1), ((0, 0), (1, 0)))              # số ô ngoài cửa cộng dồn theo hàng
    h, w = mask[s].shape
    hit = np.zeros((h, w), bool)
    for dy in range(-int(r), int(r) + 1):
        k = int((r * r - dy * dy) ** 0.5)
        rows = count[n + dy:n + dy + h]
        hit |= rows[:, n + k + 1:n + k + 1 + w] > rows[:, n - k:n - k + w]
    out[s] = hit & mask[s]
    return out


# ------------------------------------------------------------------ đọc jig
def _solids(shape):
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    ex, out = TopExp_Explorer(shape, TopAbs_SOLID), []
    while ex.More():
        out.append(ex.Current())
        ex.Next()
    return out


def _flat_index(boxes, lowest: bool):
    """Số thứ tự tấm phẳng nằm ngang lớn nhất; `lowest`: trong các tấm cỡ gần bằng nhau lấy tấm thấp nhất."""
    size = [(h - l) for l, h in boxes]
    area = np.array([d[0] * d[1] if d[2] < 0.4 * min(d[0], d[1]) else 0.0 for d in size])
    if not len(area) or area.max() <= 0:
        return None
    near = [i for i in range(len(boxes)) if area[i] > 0.5 * area.max()]
    return min(near, key=lambda i: boxes[i][0][2]) if lowest else int(area.argmax())


def _closed(tris) -> bool:
    """Lưới kín: mỗi cạnh có đúng 2 tam giác, ngược chiều nhau."""
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]).astype(np.int64)
    n = int(e.max()) + 1
    return np.array_equal(np.sort(e[:, 0] * n + e[:, 1]), np.sort(e[:, 1] * n + e[:, 0]))


def jig_from_mesh(verts, tris, zones=None) -> WaveJig:
    """zones: các vùng người dùng khoanh (mỗi vùng 1 dãy điểm XY) – chỉ lấy lỗ thủng nằm trong đó; None = tự tìm."""
    verts = np.array(verts, float)
    lift = float(verts[:, 2].min())
    verts[:, 2] -= lift
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    x0, y0 = lo[0] - 2 * GRID, lo[1] - 2 * GRID
    nx, ny = (int(np.ceil((hi[i] - lo[i]) / GRID)) + 4 for i in (0, 1))
    top, bot, solid = height_map(verts, tris, x0, y0, nx, ny)
    jig = WaveJig(verts, np.asarray(tris), top, bot, solid, x0, y0, [], lift=lift)
    jig.windows = _find_windows(jig, hi[2], zones)
    if not jig.windows and zones:
        raise ValueError("Không có lỗ thủng nào nằm trong vùng đã khoanh.")
    if not jig.windows:
        raise ValueError("Không tìm thấy cửa hàn nào trên tấm đáy jig.")
    return jig


def _in_zones(jig, zones):
    """Ô lưới có tâm nằm trong ít nhất 1 vùng khoanh."""
    import shapely
    ny, nx = jig.solid.shape
    x, y = np.meshgrid(jig.x0 + (np.arange(nx) + 0.5) * GRID, jig.y0 + (np.arange(ny) + 0.5) * GRID)
    out = np.zeros(jig.solid.shape, bool)
    for z in zones:
        out |= shapely.contains_xy(shapely.Polygon(z).buffer(0), x, y)
    return out


def _find_windows(jig, thick, zones=None) -> list:
    lab, n = label(~jig.solid)
    inside = _in_zones(jig, zones) if zones else None
    found, plain = [], []
    for k in range(1, n + 1):
        j, i = np.nonzero(lab == k)
        area = len(i) * GRID ** 2
        if not i.min() or not j.min() or area < MIN_WINDOW:          # nền ngoài jig, lỗ ốc
            continue
        if inside is not None and inside[j, i].mean() < 0.5:         # khoanh lệch một chút vẫn nhận, chỉ chạm mép thì không
            continue
        s = np.s_[max(j.min() - 6, 0):j.max() + 7, max(i.min() - 6, 0):i.max() + 7]
        own = lab[s] == k
        rim = jig.top[s][grow(own, 5) & jig.solid[s]]
        low = rim[rim < thick - 0.3]
        if len(low) < 0.3 * len(rim):              # vành ngang mặt jig: lỗ ốc / khoét tay, hoặc jig không hạ hốc PCB
            if area >= 2 * MIN_WINDOW:
                plain.append((lab == k, thick, area))
            continue
        v, c = np.unique(np.round(low, 1), return_counts=True)
        big = v[c >= 0.25 * c.max()].max()                            # gờ đỡ PCB là bậc cao nhất đáng kể quanh cửa
        found.append((lab == k, float(np.median(low[np.abs(low - big) < 0.11])), area))
    out = [Window("", m, z, a, jig.extent(m)) for m, z, a in (found + plain if zones else found or plain)]
    out.sort(key=lambda w: (-round(w.box[3] / 20), w.box[0]))
    for k, w in enumerate(out, 1):
        w.name = f"C{k}"
    return out


# ------------------------------------------------------------------ PCB
def pcb_from_mesh(bv, bt, pv=None, pt=None, grid=None):
    """(bản đồ bo, bản đồ phần nhô dưới bo theo mm). bv, bt: lưới bo; pv, pt: lưới các khối thò xuống dưới bo.
    grid: (x0, y0, nx, ny) của lưới cần chiếu lên; None = vừa khít bo."""
    lo, hi = bv.min(axis=0), bv.max(axis=0)
    grid = grid or (lo[0], lo[1], *(int(np.ceil((hi[i] - lo[i]) / GRID)) for i in (0, 1)))
    board = height_map(bv, bt, *grid)[2]
    drop = np.zeros(board.shape)
    if pv is not None:
        _, low, hit = height_map(pv, pt, *grid)
        drop = np.where(hit & (low < lo[2] - 0.2), lo[2] - np.where(hit, low, 0), 0.0)
    return board, drop


def join(solids):
    """Gộp nhiều lưới (đỉnh, tam giác) thành 1."""
    shift = np.cumsum([0] + [len(v) for v, _ in solids])
    return np.concatenate([v for v, _ in solids]), np.concatenate([t + n for (_, t), n in zip(solids, shift)])


def seat_pcb(jig: WaveJig, solids) -> float:
    """PCB đã lắp sẵn trong file: giữ nguyên vị trí, gán chân linh kiện cho cửa hàn nằm dưới nó. Jig nhiều hốc mà file chỉ
    lắp 1 PCB thì các hốc còn trống dùng cùng PCB đó (`place_pcb`).

    solids: [(đỉnh, tam giác)] các khối của PCB, toạ độ của file. Trả về khe hở (mm) giữa mặt dưới PCB và gờ đỡ của jig."""
    boxes = [(v.min(axis=0), v.max(axis=0)) for v, _ in solids]
    k = _flat_index(boxes, lowest=False)
    if k is None:
        raise ValueError("Linh kiện chọn làm PCB không có bo mạch nằm ngang.")
    low = boxes[k][0][2]
    under = [s for s, (lo, _) in zip(solids, boxes) if lo[2] < low - 0.2]
    ny, nx = jig.solid.shape
    board, drop = pcb_from_mesh(*solids[k], *(join(under) if under else (None, None)), (jig.x0, jig.y0, nx, ny))
    held = [w for w in jig.windows if board[w.mask].mean() > 0.5]
    if not held:
        raise ValueError("PCB đã chọn không nằm trên cửa hàn nào.")
    for w in jig.windows:
        w.pins = []
    _assign_pins(jig, _only_pins(drop))
    j, i = np.nonzero(board)
    s = np.s_[j.min():j.max() + 1, i.min():i.max() + 1]
    place_pcb(jig, board[s], drop[s], board)
    return float(low - jig.lift - np.median([w.seat for w in held]))


def place_pcb(jig: WaveJig, board, drop, placed=None) -> None:
    """Đặt PCB vào từng hốc (thử 4 góc xoay, khớp bằng tương quan) rồi gán chân linh kiện cho cửa hàn.
    placed: vùng đã có PCB lắp sẵn – hốc chứa vùng đó giữ nguyên."""
    thick = float(jig.top[jig.solid].max())
    allwin = np.zeros(jig.solid.shape, bool)
    for w in jig.windows:
        allwin |= w.mask
        if placed is None:
            w.pins = []
    pocket = allwin | (jig.solid & (jig.top < thick - 0.3))
    lab, _ = label(pocket)
    drop = _only_pins(drop)
    jig.pcb_fit = []
    for k in np.unique(lab[allwin]):
        own = lab == k
        if placed is not None and (placed & own & allwin).any():
            continue
        x0, y0, x1, y1 = jig.extent(own)
        i0, j0 = round((x0 - jig.x0) / GRID), round((y0 - jig.y0) / GRID)
        i1, j1 = round((x1 - jig.x0) / GRID), round((y1 - jig.y0) / GRID)
        best = None
        for r in range(4):
            b, d = np.rot90(board, r), np.rot90(drop, r)
            pad = max(b.shape) // 4 + 8                # PCB có thể dài hơn hốc một chút nếu sai file: vẫn cho điểm thấp
            shape = (max(j1 - j0, b.shape[0]) + 2 * pad, max(i1 - i0, b.shape[1]) + 2 * pad)
            P, W = np.zeros(shape), np.zeros(shape)
            P[pad:pad + j1 - j0, pad:pad + i1 - i0] = own[j0:j1, i0:i1]
            W[pad:pad + j1 - j0, pad:pad + i1 - i0] = (allwin & own)[j0:j1, i0:i1]
            pin = (d > 0).astype(float)
            corr = lambda A, B: np.fft.irfft2(np.fft.rfft2(A) * np.conj(np.fft.rfft2(B, shape)), shape)   # noqa: E731
            score = corr(P, b.astype(float)) / b.sum()
            if pin.any():
                score = score + 0.3 * corr(W, pin) / pin.sum()
            score = score[:shape[0] - b.shape[0] + 1, :shape[1] - b.shape[1] + 1]
            top = score.max()
            if best is None or top > best[0] + 1e-3:
                jj, ii = np.nonzero(score > top - 2e-3)          # khe hở quanh bo: lấy vị trí giữa
                c = np.argmin((jj - jj.mean()) ** 2 + (ii - ii.mean()) ** 2)
                fit = corr(P, b.astype(float))[jj[c], ii[c]] / b.sum()
                best = (top, fit, d, j0 - pad + jj[c], i0 - pad + ii[c])
        _, fit, d, j, i = best
        jig.pcb_fit.append(float(fit))
        if fit < 0.9:
            continue
        full = np.zeros(jig.solid.shape)
        a, c = max(j, 0), max(i, 0)
        e, f = min(j + d.shape[0], full.shape[0]), min(i + d.shape[1], full.shape[1])
        full[a:e, c:f] = d[a - j:e - j, c - i:f - i]
        _assign_pins(jig, full)


def _only_pins(drop):
    """Bỏ phần nhô lớn dưới bo (linh kiện dán): không phải chân, không được kéo lệch vị trí PCB."""
    lab, n = label(drop > 0)
    size = np.bincount(lab.ravel(), minlength=n + 1) * GRID ** 2
    return np.where(size[lab] <= MAX_PIN_AREA, drop, 0.0)


def _assign_pins(jig, drop):
    lab, n = label(drop > 0)
    for k in range(1, n + 1):
        m = lab == k
        j, i = np.nonzero(m)
        for w in jig.windows:
            if w.mask[m].mean() > 0.5:
                w.pins.append(Pin(m, jig.x0 + (i.mean() + 0.5) * GRID, jig.y0 + (j.mean() + 0.5) * GRID,
                                  w.seat - float(drop[m].max())))
                break


# ------------------------------------------------------------------ tính mặt thiếc
VOXEL = 2                   # ô GRID cho 1 ô khối (0.5 mm)
POOL = 1.5                  # mm thiếc dưới đáy jig đưa vào khối tính


def _block(jig: WaveJig, win: Window):
    """Khối ô quanh 1 cửa: (ô chất lỏng [z, y, x], cao độ tâm ô, cột thuộc cửa, trần từng cột, ô gốc trên lưới GRID)."""
    n, h = VOXEL, VOXEL * GRID
    J, I = np.nonzero(win.mask)
    pad = int(4 / GRID)
    a, b = J.min() - pad, I.min() - pad
    ny, nx = int(np.ceil((J.max() + 1 + pad - a) / n)), int(np.ceil((I.max() + 1 + pad - b) / n))
    at = np.ix_(np.clip(a + np.arange(ny * n), 0, jig.solid.shape[0] - 1),
                np.clip(b + np.arange(nx * n), 0, jig.solid.shape[1] - 1))
    allwin = np.zeros(jig.solid.shape, bool)
    for w in jig.windows:
        allwin |= w.mask
    # đáy jig kể cả vát / hốc hạ bậc quanh cửa; lỗ ốc coi như đã lắp ốc
    roof = np.where(allwin, win.seat, np.where(jig.solid, np.minimum(jig.bot, win.seat), 0.0))[at]
    split = lambda m: m.reshape(ny, n, nx, n).transpose(0, 2, 1, 3).reshape(ny, nx, -1)       # noqa: E731
    part = split(win.mask[at].astype(float)).mean(axis=2)
    own = part >= 0.5
    top = np.where(own, win.seat, np.median(split(roof), axis=2))
    top = np.where(~own & (part > 0), np.minimum(top, win.seat - 0.05), top)
    nz = max(4, round((win.seat + POOL) / h))
    z = (np.arange(nz) + 0.5) * (win.seat + POOL) / nz - POOL
    return z[:, None, None] < np.maximum(top, 0)[None], z, own, top, (a, b)


def _wall_area(own):
    """Vách xiên bị cắt thành bậc thang có diện tích lớn hơn thật: hệ số sửa 1/(|nx|+|ny|) theo hướng vách."""
    a = np.pad(own.astype(float), 3, mode="edge")
    for _ in range(3):
        a = (np.roll(a, 1, 0) + np.roll(a, -1, 0) + 2 * a) / 4
        a = (np.roll(a, 1, 1) + np.roll(a, -1, 1) + 2 * a) / 4
    y, x = (g[3:-3, 3:-3] for g in np.gradient(a))
    size = np.hypot(x, y)
    return np.where(size > 1e-6, size / np.maximum(np.abs(x) + np.abs(y), 1e-9), 1.0)


def solder_reach(block, level, angle, seat):
    """Cột nào của cửa có thiếc chạm PCB khi cân bằng ở mức sóng `level` (mm), góc thấm vách jig `angle` (độ).

    Cực tiểu năng lượng mặt ngoài + thế năng của khối thiếc X (0..1 mỗi ô), có trần PCB và vát đáy jig:
    Σ|∇X| + Σ_vách(-cosθ)·X + Σ(z - level)·h/a²·X. Bài toán lồi, giải bằng lặp primal–dual (Chambolle–Pock).
    Phép tính tìm trạng thái bền nhất, coi như sóng đủ động để thiếc tới được trạng thái đó. Sóng thấp hơn PCB thì trạng
    thái "chạm" vẫn có thể bền nhưng thiếc không tự tới được: phải chặn riêng."""
    if level < seat:
        return np.zeros(block[2].shape, bool)
    fl, z, own, top, _ = block
    h, one = VOXEL * GRID, np.float32
    cj, cp = -np.cos(np.radians(angle)), -np.cos(np.radians(PCB_ANGLE))
    gx, gy, gz = ((fl[:, :, 1:] & fl[:, :, :-1]).astype(one), (fl[:, 1:] & fl[:, :-1]).astype(one),
                  (fl[1:] & fl[:-1]).astype(one))
    side = np.zeros(fl.shape, one)
    side[:, :, :-1] += fl[:, :, :-1] & ~fl[:, :, 1:]
    side[:, :, 1:] += fl[:, :, 1:] & ~fl[:, :, :-1]
    side[:, :-1] += fl[:, :-1] & ~fl[:, 1:]
    side[:, 1:] += fl[:, 1:] & ~fl[:, :-1]
    side *= np.where(own, _wall_area(own), 1.0)[None]
    up = fl.copy()
    up[:-1] &= ~fl[1:]
    sy, sx = np.gradient(top, h)
    slope = np.hypot(sx, sy)
    bevel = np.where((slope < 2.5) & ~own, np.sqrt(1 + slope ** 2) - np.abs(sx) - np.abs(sy), 1.0)    # mặt vát, như trên
    F = ((cj * side + up * np.where(own, cp, cj * bevel)[None] + ((z - level) * h / A2)[:, None, None]) * fl).astype(one)
    X = (fl & (z[:, None, None] < 0)).astype(one)
    bar, px, py, pz = X.copy(), np.zeros_like(gx), np.zeros_like(gy), np.zeros_like(gz)
    f, step = fl.astype(one), one(0.28)
    for _ in range(3000):
        px += step * gx * (bar[:, :, 1:] - bar[:, :, :-1])
        py += step * gy * (bar[:, 1:] - bar[:, :-1])
        pz += step * gz * (bar[1:] - bar[:-1])
        q = np.zeros_like(X)
        q[:, :, :-1] += px ** 2
        q[:, :-1] += py ** 2
        q[:-1] += pz ** 2
        q = 1 / np.maximum(1, np.sqrt(q))
        px *= q[:, :, :-1]
        py *= q[:, :-1]
        pz *= q[:-1]
        d = np.zeros_like(X)
        d[:, :, :-1] += px
        d[:, :, 1:] -= px
        d[:, :-1] += py
        d[:, 1:] -= py
        d[:-1] += pz
        d[1:] -= pz
        new = np.clip(X + step * (d - F), 0, 1) * f
        new[0] = f[0]
        bar, move, X = 2 * new - X, float(np.abs(new - X).max()), new
        if move < 1e-3:
            break
    return (X[-1] > 0.5) & own


def _to_grid(jig, win, block, hit):
    """Kết quả theo cột ô khối -> lưới GRID (ô mép không đủ nửa cột thì lấy theo cột bên cạnh)."""
    own, (a, b) = block[2], block[4]
    hit = hit | (grow(hit, 1) & ~own)
    out = np.zeros(win.mask.shape, bool)
    J, I = np.nonzero(win.mask)
    out[J, I] = hit[(J - a) // VOXEL, (I - b) // VOXEL]
    return out


def _widths(win: Window):
    """(đường kính vòng tròn lớn nhất lọt trong cửa, phần cửa mà vòng tròn đường kính `seat` không lọt tới)."""
    J, I = np.nonzero(win.mask)
    s = np.s_[J.min():J.max() + 1, I.min():I.max() + 1]
    m = np.pad(win.mask[s], 2)
    r = 1
    while (m & ~near_wall(m, r)).any():
        r += 1
    k = NARROW * win.seat / 2 / GRID
    core = m & ~near_wall(m, k)
    tight = np.zeros(win.mask.shape, bool)
    tight[s] = (m & ~core & ~near_wall(~core, k + 1))[2:-2, 2:-2]
    return 2 * r * GRID, tight


def default_level(jig: WaveJig) -> float:
    """Mức sóng cao nhất nên dùng: 2/3 chiều dày PCB, tính từ đáy jig."""
    return round(max(w.seat for w in jig.windows) + PCB_THICKNESS * 2 / 3, 1)


def check(jig: WaveJig, level: float, vent: bool = True) -> None:
    """Đánh giá mọi cửa hàn: `state` (0 ngoài cửa, 1 không tới, 2 chưa chắc, 3 chắc tới), `touch`, `status`, `why`."""
    blocks = [_block(jig, w) for w in jig.windows]
    keys = [(b[0].shape, b[0].tobytes(), b[2].tobytes(), round(w.seat, 3)) for b, w in zip(blocks, jig.windows)]
    todo = {k: (b, w.seat) for k, b, w in zip(keys, blocks, jig.windows)}           # jig nhiều ổ: cửa giống nhau tính 1 lần
    with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:                   # numpy nhả khoá nên chạy song song được
        jobs = {k: (pool.submit(solder_reach, b, level, JIG_ANGLE, seat),
                    pool.submit(solder_reach, b, level - LEVEL_DROP, BAD_ANGLE, seat)) for k, (b, seat) in todo.items()}
        done = {k: (u.result(), u.result() & s.result()) for k, (u, s) in jobs.items()}
    for w, block, key in zip(jig.windows, blocks, keys):
        usual, sure = (_to_grid(jig, w, block, hit) for hit in done[key])
        w.width, tight = _widths(w)
        w.state = np.where(w.mask, np.where(sure & ~tight, 3, np.where(usual, 2, 1)), 0).astype(np.int8)
        rim = w.state[w.rim]
        w.touch = float((rim == 3).mean())
        w.why = [name for name, on in (
            (NO_REACH, (rim >= 2).mean() < 0.5), (EDGE, (rim >= 2).mean() >= 0.5 and (w.mask & usual & ~sure).sum() > 0.2 * w.mask.sum()),
            (SLIM, w.width < WIDE * w.seat), (CORNER, (tight & w.rim).sum() > 0.2 * w.rim.sum()), (GAS, not vent)) if on]
        w.status = BAD if NO_REACH in w.why or w.width < NARROW * w.seat else WARN if w.why or w.touch < 0.8 else GOOD
        near = near_wall(w.mask, PIN_WALL / GRID) if w.pins else None
        for p in w.pins:
            s = w.state[p.mask & w.mask]
            best = int(s.max()) if len(s) else 1
            p.status = BAD if best == 1 else GOOD if best == 3 and vent and not near[p.mask].any() else WARN
        if w.pins:
            seen = {p.status for p in w.pins}
            if WARN in seen and any(near[p.mask].any() for p in w.pins):
                w.why.append(PIN_NEAR)
            w.status = BAD if BAD in seen else WARN if WARN in seen or w.status != GOOD else GOOD
