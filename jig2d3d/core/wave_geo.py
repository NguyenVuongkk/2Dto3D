"""Kiểm tra nhanh khả năng lên thiếc của jig hàn sóng (không chạy CFD).

Đọc STEP jig (đáy jig nằm ở phía Z nhỏ), đổi tấm đáy thành bản đồ độ cao, tìm các cửa hàn, đặt PCB vào hốc rồi tính
mặt thiếc dâng tới đâu trong từng cửa.

Cách tính: mặt thiếc u(x, y) trong cửa hàn theo phương trình mao dẫn tuyến tính `u - a²∇²u = H`, ở vách jig (không
thấm thiếc) `a²·∂u/∂n = a²·cosθ`. Cửa càng hẹp thì thiếc càng bị vách ghìm xuống. H là mức sóng tính từ đáy jig.
Chỉ là cân bằng tĩnh: chưa xét khí kẹt, dòng chảy, nhiệt, flux – các phần đó cần CFD (`wave_cfd`) hoặc hàn thử.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

import numpy as np

GRID = 0.25                 # mm – ô bản đồ độ cao
SIGMA, RHO, G = 0.5, 7400.0, 9.81          # thiếc lỏng: sức căng bề mặt N/m, khối lượng riêng kg/m³
JIG_ANGLE = 135.0           # góc thấm ướt của thiếc trên vật liệu jig (độ), dùng cho CFD
QUICK_ANGLE = 105.0         # riêng kiểm tra nhanh: 135 thì khắt khe hơn CFD nhiều; người dùng chọn 105, chờ ảnh hàn thật để chỉnh
A2 = SIGMA / (RHO * G) * 1e6               # bình phương chiều dài mao dẫn, mm²
MIN_WINDOW = 20.0           # mm² – lỗ nhỏ hơn không phải cửa hàn
RIM = 3.0                   # mm – chỉ chấm dải sát thành cửa: ở đó đạt thì giữa cửa cũng đạt (người dùng yêu cầu)
PCB_THICKNESS = 1.6
PIN_LENGTH = 1.5            # mm – chân nhô khỏi mặt dưới PCB khi không có file PCB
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
    reach: np.ndarray | None = None           # mặt thiếc dâng tới (mm từ đáy jig)
    status: str = BAD
    touch: float = 0.0                        # phần dải sát thành (`rim`) thiếc chạm được PCB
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

    def extent(self, mask):
        j, i = np.nonzero(mask)
        return (self.x0 + i.min() * GRID, self.y0 + j.min() * GRID,
                self.x0 + (i.max() + 1) * GRID, self.y0 + (j.max() + 1) * GRID)


# ------------------------------------------------------------------ bản đồ độ cao
def height_map(verts, tris, x0, y0, nx, ny, step=GRID):
    """(cao nhất, thấp nhất, có vật liệu) tại tâm từng ô: chiếu tia thẳng đứng qua lưới tam giác."""
    top, bot = np.full(nx * ny, -np.inf), np.full(nx * ny, np.inf)
    p = np.asarray(verts, float)[np.asarray(tris)]
    # lệch rất nhỏ khỏi tâm ô để tia không trúng đúng cạnh tam giác
    q = np.stack([(p[:, :, 0] - x0) / step - 0.50013, (p[:, :, 1] - y0) / step - 0.50017], axis=2)
    det = ((q[:, 1, 0] - q[:, 0, 0]) * (q[:, 2, 1] - q[:, 0, 1]) - (q[:, 1, 1] - q[:, 0, 1]) * (q[:, 2, 0] - q[:, 0, 0]))
    lo, hi = np.ceil(q.min(axis=1)).astype(int), np.floor(q.max(axis=1)).astype(int)
    lo, hi = np.maximum(lo, 0), np.minimum(hi, [nx - 1, ny - 1])
    size = hi - lo + 1
    ok = (np.abs(det) > 1e-12) & (size > 0).all(axis=1)
    span = np.where(ok, size.max(axis=1), 0)
    k = 1
    while k < 2 * max(nx, ny):
        ids = np.nonzero((span > k // 2) & (span <= k))[0]
        chunk = max(1, 2_000_000 // (k * k))
        g = np.arange(k)
        for s in range(0, len(ids), chunk):
            t = ids[s:s + chunk]
            I, J = lo[t, 0, None, None] + g[None, None, :], lo[t, 1, None, None] + g[None, :, None]
            a, b, c = (q[t, n][:, None, None, :] for n in range(3))
            d = det[t][:, None, None]
            w0 = ((b[..., 0] - I) * (c[..., 1] - J) - (b[..., 1] - J) * (c[..., 0] - I)) / d
            w1 = ((c[..., 0] - I) * (a[..., 1] - J) - (c[..., 1] - J) * (a[..., 0] - I)) / d
            w2 = 1 - w0 - w1
            hit = (w0 >= 0) & (w1 >= 0) & (w2 >= 0) & (I <= hi[t, 0, None, None]) & (J <= hi[t, 1, None, None])
            z = (w0 * p[t, 0, 2][:, None, None] + w1 * p[t, 1, 2][:, None, None] + w2 * p[t, 2, 2][:, None, None])[hit]
            at = np.broadcast_to(J * nx + I, hit.shape)[hit]
            np.maximum.at(top, at, z)
            np.minimum.at(bot, at, z)
        k *= 2
    top, bot = top.reshape(ny, nx), bot.reshape(ny, nx)
    return top, bot, np.isfinite(top)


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


def _box(shape):
    """(min xyz, max xyz) theo hộp bao nhanh."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from .step import _fn
    b = Bnd_Box()
    _fn(BRepBndLib, "Add")(shape, b, False)
    lo, hi = b.CornerMin(), b.CornerMax()
    return np.array([lo.X(), lo.Y(), lo.Z()]), np.array([hi.X(), hi.Y(), hi.Z()])


def _flat_plate(solids, lowest: bool):
    """Tấm phẳng nằm ngang lớn nhất; `lowest`: trong các tấm cỡ gần bằng nhau lấy tấm thấp nhất."""
    boxes = [_box(s) for s in solids]
    size = [(h - l) for l, h in boxes]
    area = np.array([d[0] * d[1] if d[2] < 0.4 * min(d[0], d[1]) else 0.0 for d in size])
    if not len(area) or area.max() <= 0:
        return None
    near = [i for i in range(len(solids)) if area[i] > 0.5 * area.max()]
    return min(near, key=lambda i: boxes[i][0][2]) if lowest else int(area.argmax())


def load_jig(path: str) -> WaveJig:
    """File STEP jig (1 tấm hoặc cả bộ lắp ghép) -> WaveJig."""
    from .step_part import _mesh, read_step_shape
    solids = _solids(read_step_shape(path))
    k = _flat_plate(solids, lowest=True)
    if k is None:
        raise ValueError("Không tìm thấy tấm đáy jig nằm ngang trong file STEP.")
    return jig_from_mesh(*_mesh(solids[k]))


def jig_from_mesh(verts, tris) -> WaveJig:
    verts = np.array(verts, float)
    verts[:, 2] -= verts[:, 2].min()
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    x0, y0 = lo[0] - 2 * GRID, lo[1] - 2 * GRID
    nx, ny = (int(np.ceil((hi[i] - lo[i]) / GRID)) + 4 for i in (0, 1))
    top, bot, solid = height_map(verts, tris, x0, y0, nx, ny)
    jig = WaveJig(verts, np.asarray(tris), top, bot, solid, x0, y0, [])
    jig.windows = _find_windows(jig, hi[2])
    if not jig.windows:
        raise ValueError("Không tìm thấy cửa hàn nào trên tấm đáy jig.")
    return jig


def _find_windows(jig, thick) -> list:
    lab, n = label(~jig.solid)
    found, plain = [], []
    for k in range(1, n + 1):
        j, i = np.nonzero(lab == k)
        area = len(i) * GRID ** 2
        if not i.min() or not j.min() or area < MIN_WINDOW:          # nền ngoài jig, lỗ ốc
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
    out = [Window("", m, z, a, jig.extent(m)) for m, z, a in (found or plain)]
    out.sort(key=lambda w: (-round(w.box[3] / 20), w.box[0]))
    for k, w in enumerate(out, 1):
        w.name = f"C{k}"
    return out


# ------------------------------------------------------------------ PCB
def load_pcb(path: str):
    """File STEP PCB có linh kiện (mặt hàn quay xuống -Z) -> (bản đồ bo, bản đồ phần nhô dưới bo theo mm), lưới GRID."""
    from .step_part import _mesh, read_step_shape
    solids = _solids(read_step_shape(path))
    k = _flat_plate(solids, lowest=False)
    if k is None:
        raise ValueError("Không tìm thấy bo mạch nằm ngang trong file STEP PCB.")
    bv, bt = _mesh(solids[k])
    lo, hi = bv.min(axis=0), bv.max(axis=0)
    under, m = [], 0
    for i, s in enumerate(solids):
        if i == k or _box(s)[0][2] > lo[2] - 0.2:
            continue
        v, t = _mesh(s)
        under.append((v, t + m))
        m += len(v)
    return pcb_from_mesh(bv, bt, *(map(np.concatenate, zip(*under)) if under else (None, None)))


def pcb_from_mesh(bv, bt, pv=None, pt=None):
    lo, hi = bv.min(axis=0), bv.max(axis=0)
    nx, ny = (int(np.ceil((hi[i] - lo[i]) / GRID)) for i in (0, 1))
    board = height_map(bv, bt, lo[0], lo[1], nx, ny)[2]
    drop = np.zeros(board.shape)
    if pv is not None:
        _, low, hit = height_map(pv, pt, lo[0], lo[1], nx, ny)
        drop = np.where(hit & (low < lo[2] - 0.2), lo[2] - np.where(hit, low, 0), 0.0)
    return board, drop


def place_pcb(jig: WaveJig, board, drop) -> None:
    """Đặt PCB vào từng hốc (thử 4 góc xoay, khớp bằng tương quan) rồi gán chân linh kiện cho cửa hàn."""
    thick = float(jig.top[jig.solid].max())
    allwin = np.zeros(jig.solid.shape, bool)
    for w in jig.windows:
        allwin |= w.mask
        w.pins = []
    pocket = allwin | (jig.solid & (jig.top < thick - 0.3))
    lab, _ = label(pocket)
    drop = _only_pins(drop)
    jig.pcb_fit = []
    for k in np.unique(lab[allwin]):
        own = lab == k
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
def solder_surface(mask, level, angle=QUICK_ANGLE, step=GRID):
    """Mặt thiếc cân bằng (mm) trong vùng `mask`, xa vách bằng `level`."""
    r = A2 / step ** 2
    pull = r * step * np.cos(np.radians(angle))        # < 0: vách không thấm, ghìm thiếc xuống
    m = np.pad(mask, 1)
    nb = [np.roll(m, s, ax) & m for s, ax in ((1, 0), (-1, 0), (1, 1), (-1, 1))]
    walls = m * (4 - sum(n.astype(int) for n in nb))
    diag = 1 + r * sum(n.astype(float) for n in nb)
    rhs = np.where(m, level + pull * walls, 0.0)
    u = np.where(m, float(level), 0.0)
    red = (np.indices(m.shape).sum(axis=0) % 2 == 0) & m
    black = m & ~red
    for _ in range(4000):                                   # lặp đỏ–đen có gia tốc (SOR)
        worst = 0.0
        for part in (red, black):
            s = sum(np.where(n, np.roll(u, sh, ax), 0.0) for n, (sh, ax) in zip(nb, ((1, 0), (-1, 0), (1, 1), (-1, 1))))
            d = np.where(part, (rhs + r * s) / diag - u, 0.0)
            u += 1.8 * d
            worst = max(worst, float(np.abs(d).max()))
        if worst < 1e-4:
            break
    return u[1:-1, 1:-1]


def default_level(jig: WaveJig) -> float:
    """Mức sóng cao nhất nên dùng: 2/3 chiều dày PCB, tính từ đáy jig."""
    return round(max(w.seat for w in jig.windows) + PCB_THICKNESS * 2 / 3, 1)


def check(jig: WaveJig, level: float) -> None:
    """Tính `reach`, `touch`, `status` cho mọi cửa hàn và chân linh kiện."""
    for w in jig.windows:
        j, i = np.nonzero(w.mask)
        s = np.s_[j.min():j.max() + 1, i.min():i.max() + 1]
        u = np.full(w.mask.shape, np.nan)
        u[s] = np.where(w.mask[s], solder_surface(w.mask[s], level), np.nan)
        w.reach = u
        rim = u[w.rim]
        w.touch = float((rim >= w.seat).mean())
        for p in w.pins:
            z = float(np.nanmax(np.where(p.mask & w.mask, u, np.nan)))
            p.status = GOOD if z >= w.seat else WARN if z >= p.tip else BAD
        if w.pins:
            seen = {p.status for p in w.pins}
            w.status = BAD if BAD in seen else WARN if WARN in seen else GOOD
        else:
            w.status = GOOD if w.touch >= 0.8 else WARN if (rim >= w.seat - PIN_LENGTH).mean() >= 0.5 else BAD


def cell_status(w: Window) -> np.ndarray:
    """0 = ngoài cửa, 1 = đỏ, 2 = vàng (tới tầm chân linh kiện), 3 = xanh (chạm PCB)."""
    r = np.nan_to_num(w.reach, nan=-1e9)
    return np.where(~w.mask, 0, np.where(r >= w.seat, 3, np.where(r >= w.seat - PIN_LENGTH, 2, 1)))
