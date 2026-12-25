"""Hình trục đo của bộ lắp ghép cho bản vẽ PDF: dựng nét thấy theo góc nhìn tuỳ chọn, và xếp chú thích 2 bên hình.

- `Scene`: dựng ảnh offscreen. Ảnh mã số (mỗi linh kiện 1 màu) cho biết chỗ nào nhìn thấy được; ảnh in là nét đen trên
  nền trắng, chỉ có nét thấy: cạnh gấp + đường bao mặt cong (nét mảnh), đường ngăn giữa các linh kiện (nét đậm).
- `place_labels`: hình được dùng hết bề ngang trang, nhãn nằm vào chỗ trống quanh hình ở lề trái và lề phải.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..core.assembly import Assembly, explode_offsets

RENDER = (2000, 1600)       # khung dựng ảnh mã số linh kiện
VIEW = (42.0, 32.0)         # góc nhìn (độ): xoay quanh trục đứng (0 = nhìn thẳng mặt trước), nhìn từ trên xuống
AUTO_VIEWS = [(a, t) for t in (35.0, 45.0) for a in (42.0, 30.0, 20.0, -42.0, -30.0, -20.0)]    # các góc thử khi tự chọn
THIN, BOLD = 0.2, 0.3     # bề dày nét (mm giấy): cạnh trong linh kiện, đường bao từng linh kiện
MAX_SIDE = 4600             # ảnh in không lớn hơn chừng này (điểm ảnh)
SHARP = math.cos(math.radians(30))

LABEL_GAP = 45              # nhãn cách hình ít nhất chừng này (0,1 mm)
ELBOW = 14                  # đường dẫn kéo ngang qua hết chữ thêm chừng này rồi mới bẻ


# ------------------------------------------------------------------------------ góc nhìn
def view_axes(view) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(sang phải, lên trên, hướng về người xem) trên hình, toạ độ 3D."""
    a, t = (math.radians(v) for v in view)
    right = np.array([math.cos(a), math.sin(a), 0.0])
    toward = np.array([math.sin(a) * math.cos(t), -math.cos(a) * math.cos(t), math.sin(t)])
    return right, np.cross(toward, right), toward


def view_of(direction, up) -> tuple[float, float]:
    """Góc nhìn ứng với camera đang xem: direction = từ mô hình tới camera, up = hướng lên trên màn hình."""
    d = np.asarray(direction, float) / np.linalg.norm(direction)
    tilt = math.degrees(math.asin(max(-1.0, min(1.0, float(d[2])))))
    flat = d if abs(tilt) < 80 else np.asarray(up, float) * (-1 if d[2] > 0 else 1)      # nhìn thẳng xuống: theo mép trên
    return round(math.degrees(math.atan2(flat[0], -flat[1])), 1), round(tilt, 1)


@dataclass
class Camera:
    view: tuple[float, float]
    focus: np.ndarray
    size: tuple[int, int]      # khung ảnh (điểm)
    unit: float                # mm mô hình trên 1 điểm ảnh

    def on_image(self, point) -> tuple[float, float]:
        right, up, _ = view_axes(self.view)
        d = np.asarray(point, float) - self.focus
        return self.size[0] / 2 + float(d @ right) / self.unit, self.size[1] / 2 - float(d @ up) / self.unit


# ------------------------------------------------------------------------------ nét của 1 lưới
class _Edges:
    def __init__(self, verts, tris):
        # lưới đọc từ STEP không dùng chung đỉnh giữa các mặt: gộp đỉnh trùng trước
        self.pts, index = np.unique(np.round(np.asarray(verts, float), 3), axis=0, return_inverse=True)
        t = index.reshape(-1)[np.asarray(tris, dtype=np.int64)]
        n = np.cross(self.pts[t[:, 1]] - self.pts[t[:, 0]], self.pts[t[:, 2]] - self.pts[t[:, 0]])
        size = np.linalg.norm(n, axis=1)
        t, n = t[size > 1e-9], n[size > 1e-9] / size[size > 1e-9, None]
        e = np.sort(np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
        face = np.tile(np.arange(len(t)), 3)
        order = np.lexsort((e[:, 1], e[:, 0]))
        e, face = e[order], face[order]
        first = np.flatnonzero(np.r_[True, (e[1:] != e[:-1]).any(axis=1)]) if len(e) else np.zeros(0, int)
        count = np.diff(np.r_[first, len(e)])
        self.pairs = e[first]
        self.a = n[face[first]]
        self.b = n[face[np.minimum(first + 1, max(len(face) - 1, 0))]] if len(face) else self.a
        self.two = count == 2
        self.sharp = ~self.two | (np.einsum("ij,ij->i", self.a, self.b) < SHARP)

    def visible(self, toward) -> np.ndarray:
        """Cạnh gấp + đường bao mặt cong khi nhìn theo hướng này: (N, 2) chỉ số đỉnh."""
        outline = self.two & ((self.a @ toward > 1e-6) != (self.b @ toward > 1e-6))
        return self.pairs[self.sharp | outline]


class Scene:
    """Bộ lắp ghép đã nổ, dựng ảnh theo nhiều góc nhìn (giữ khung dựng để đổi góc cho nhanh). Dùng xong gọi close()."""

    def __init__(self, asm: Assembly, explode: float):
        import pyvista as pv
        self.asm, self.offsets = asm, explode_offsets(asm, explode)
        self.at = [np.array([p.x0, p.y0, p.z0 + dz]) for p, dz in zip(asm.parts, self.offsets)]
        self.meshes = [pv.PolyData(np.asarray(p.verts, float) + at, np.hstack([np.full((len(p.tris), 1), 3), p.tris]).ravel())
                       for p, at in zip(asm.parts, self.at)]
        self.corners = np.vstack([np.array(np.meshgrid(*np.array(m.bounds).reshape(3, 2))).reshape(3, -1).T for m in self.meshes])
        self._edges: dict[int, _Edges] = {}
        self._pl = None

    def close(self):
        if self._pl is not None:
            self._pl.close()
            self._pl = None

    def camera(self, view, size=RENDER, points=()) -> Camera:
        """Góc nhìn thấy trọn bộ (và các điểm thêm), chừa lề mỏng quanh hình."""
        right, up, _ = view_axes(view)
        pts = np.vstack([self.corners, *(np.asarray(p, float)[None] for p in points)])
        u, v = pts @ right, pts @ up
        unit = max((u.max() - u.min()) / (size[0] - 24), (v.max() - v.min()) / (size[1] - 24), 1e-6)
        center = self.corners.mean(axis=0)
        focus = center + right * ((u.max() + u.min()) / 2 - center @ right) + up * ((v.max() + v.min()) / 2 - center @ up)
        return Camera(tuple(view), focus, tuple(size), unit)

    def _aim(self, pl, cam: Camera):
        _, up, toward = view_axes(cam.view)
        reach = float(np.linalg.norm(self.corners.max(axis=0) - self.corners.min(axis=0))) * 2 + 100
        c = pl.renderer.GetActiveCamera()
        c.SetParallelProjection(True)
        c.SetFocalPoint(*cam.focus)
        c.SetPosition(*(cam.focus + toward * reach))
        c.SetViewUp(*up)
        c.SetParallelScale(cam.size[1] / 2 * cam.unit)
        pl.renderer.camera_set = True               # kẻo lúc chụp pyvista tự đặt lại góc nhìn
        pl.renderer.ResetCameraClippingRange()

    def ids(self, cam: Camera) -> np.ndarray:
        """Bản đồ linh kiện: 0 = nền, i+1 = linh kiện thứ i."""
        import pyvista as pv
        if self._pl is None:
            pl = self._pl = pv.Plotter(off_screen=True, window_size=list(cam.size))
            pl.disable_anti_aliasing()              # màu mã số không được pha trộn
            pl.set_background("black")
            for n, m in enumerate(self.meshes, start=1):
                pl.add_mesh(m, color=(n % 256 / 255, n // 256 / 255, 0.0), lighting=False)
        pl = self._pl
        pl.window_size = list(cam.size)
        self._aim(pl, cam)
        pl.render()
        raw = pl.screenshot(return_img=True)
        return raw[..., 0].astype(np.int32) + raw[..., 1].astype(np.int32) * 256

    def _lines(self, toward):
        """Nét của mọi linh kiện gộp thành 1 lưới đường."""
        import pyvista as pv
        pts, cells, n = [], [], 0
        for p, at in zip(self.asm.parts, self.at):
            e = self._edges.get(id(p.verts))
            if e is None:
                e = self._edges[id(p.verts)] = _Edges(p.verts, p.tris)
            pairs = e.visible(toward)
            if len(pairs):
                pts.append(e.pts + at)
                cells.append(np.column_stack([np.full(len(pairs), 2), pairs + n]))
                n += len(e.pts)
        if not pts:
            return None
        mesh = pv.PolyData(np.vstack(pts))
        mesh.lines = np.vstack(cells).ravel()
        return mesh

    def picture(self, cam: Camera, mm: float, colors: list[str] | None) -> np.ndarray:
        """Ảnh in (RGB). mm: số điểm ảnh trên 1 mm giấy, để nét in ra đúng bề dày; colors None = chỉ có nét, không tô."""
        import pyvista as pv
        pl = pv.Plotter(off_screen=True, window_size=list(cam.size))
        try:
            pl.set_background("white")
            for k, m in enumerate(self.meshes):
                look = (dict(color="white", lighting=False) if colors is None else
                        dict(color=colors[k], smooth_shading=False, ambient=0.42, diffuse=0.7, specular=0.05))
                pl.add_mesh(m, **look).mapper.SetResolveCoincidentTopologyToPolygonOffset()     # mặt không đè đứt nét cạnh
            lines = self._lines(view_axes(cam.view)[2])
            if lines is not None:
                pl.add_mesh(lines, color="black", lighting=False, line_width=max(1.0, 2 * THIN * mm))      # khử răng cưa vẽ ở ảnh gấp đôi
            self._aim(pl, cam)
            pl.enable_anti_aliasing("ssaa")
            img = np.array(pl.screenshot(return_img=True)[..., :3])
        finally:
            pl.close()
        ink = outline(self.ids(cam), max(1, round(BOLD * mm)))
        return (img * (1.0 - ink[..., None])).astype(np.uint8)


def outline(ids: np.ndarray, width: int) -> np.ndarray:
    """Đường ngăn giữa các linh kiện (và với nền), dày `width` điểm: độ đậm 0..1."""
    edge = np.zeros(ids.shape, bool)
    edge[:, 1:] |= ids[:, 1:] != ids[:, :-1]
    edge[1:, :] |= ids[1:, :] != ids[:-1, :]
    ys, xs = np.nonzero(edge)
    out = np.zeros(ids.shape, np.float32)
    h, w = ids.shape
    r = width / 2
    n = math.ceil(r + 0.5)
    for dy in range(-n, n + 1):                    # chấm tròn mép mờ dần: nét nghiêng không bị răng cưa
        for dx in range(-n, n + 1):
            v = min(1.0, r + 0.5 - math.hypot(dx, dy))
            if v <= 0:
                continue
            y, x = ys + dy, xs + dx
            ok = (y >= 0) & (y < h) & (x >= 0) & (x < w)
            y, x = y[ok], x[ok]
            out[y, x] = np.maximum(out[y, x], v)
    return out


# ------------------------------------------------------------------------------ xếp chú thích
def profile(ids: np.ndarray, extra=()) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """((cao, 2) mép trái / mép phải của hình ở từng dòng ảnh, khung cắt x0, y0, x1, y1). extra: điểm phải nằm trong hình."""
    ys, xs = np.nonzero(ids)
    if len(extra):
        e = np.asarray(extra, float)
        xs, ys = np.r_[xs, np.clip(e[:, 0], 0, ids.shape[1] - 1).astype(int)], np.r_[ys, np.clip(e[:, 1], 0, ids.shape[0] - 1).astype(int)]
    pad = 4 if ids.shape[1] > 1000 else 1                   # chừa chỗ cho nét bao đậm ở mép
    x0, y0 = max(int(xs.min()) - pad, 0), max(int(ys.min()) - pad, 0)
    x1, y1 = min(int(xs.max()) + 1 + pad, ids.shape[1]), min(int(ys.max()) + 1 + pad, ids.shape[0])
    sides = np.empty((y1 - y0, 2))
    sides[:, 0], sides[:, 1] = x1 - x0, 0
    np.minimum.at(sides[:, 0], ys - y0, xs - x0)
    np.maximum.at(sides[:, 1], ys - y0, xs - x0 + 1)
    return sides, (x0, y0, x1, y1)


@dataclass
class Slot:
    left: bool          # lề trái hay lề phải
    top: float
    room: float         # nhãn rộng nhất đặt được mà không chạm hình


@dataclass
class Layout:
    scale: float                 # đơn vị giấy trên 1 điểm ảnh
    x: float                     # góc trên-trái của hình trên giấy
    y: float
    slots: list[Slot]
    order: list[int]             # slot của từng nhãn


def _slots(sides, area, scale, x, y, h, pitch) -> list[Slot]:
    ax, ay, aw, ah = area
    half = aw / 2 - LABEL_GAP                       # nhãn 2 bên không chạm nhau ở giữa trang
    n = int((ah - h) // pitch) + 1 if ah >= h else 0
    out = []
    for k in range(n):
        top = ay + k * pitch
        a = max(int((top - LABEL_GAP / 2 - y) / scale), 0)
        b = min(int(math.ceil((top + h + LABEL_GAP / 2 - y) / scale)), len(sides))
        left = right = half
        if a < b:
            left = min(half, x + sides[a:b, 0].min() * scale - LABEL_GAP - ax)
            right = min(half, ax + aw - (x + sides[a:b, 1].max() * scale) - LABEL_GAP)
        out += [Slot(True, top, left), Slot(False, top, right)]
    return out


def _enough(widths_desc: list[float], slots: list[Slot]) -> bool:
    rooms = sorted((s.room for s in slots), reverse=True)
    return len(rooms) >= len(widths_desc) and all(r >= w for r, w in zip(rooms, widths_desc))


def fit_picture(sides, width: float, area, widths: list[float], h: float, least: float = 0.4):
    """Hình to nhất trong vùng (x, y, rộng, cao) mà mọi nhãn (rộng widths, cao h) vẫn có chỗ quanh hình:
    (tỉ lệ, x, y, các chỗ đặt nhãn); không được thì None. sides, width: từ `profile`."""
    ax, ay, aw, ah = area
    want = sorted((w + ELBOW for w in widths), reverse=True)
    full = min(aw / width, ah / len(sides))
    s = full
    while s >= full * least:
        spare = ah - len(sides) * s
        for t in (0.5, 0.3, 0.7, 0.1, 0.9, 0.0, 1.0):
            x, y = ax + (aw - width * s) / 2, ay + spare * t
            for pitch in (1.5, 1.25, 1.0):              # còn chỗ thì giãn nhãn ra cho dễ đọc
                slots = _slots(sides, area, s, x, y, h, h * pitch)
                if _enough(want, slots):
                    return s, x, y, slots
        s *= 0.97
    return None


def _cross(a, b, c, d) -> bool:
    """Đoạn ab và cd cắt nhau (không tính chạm đầu mút)."""
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def place_labels(anchors, widths, slots: list[Slot], area, h: float, line: float) -> list[int]:
    """Chọn chỗ cho từng nhãn: đường dẫn ngắn, không cắt nhau, không chạy qua chữ của nhãn khác.
    line: đường dẫn nằm dưới mép trên của nhãn bao nhiêu. Gọi sau khi fit_picture báo đủ chỗ."""
    ax, _, aw, _ = area
    n = len(anchors)

    def lead(i, s):
        """(đầu gấp khúc, khung chữ) của nhãn i đặt ở chỗ s."""
        w, slot = widths[i], slots[s]
        if slot.left:
            return (ax + w + ELBOW, slot.top + line), (ax, slot.top, ax + w, slot.top + h)
        return (ax + aw - w - ELBOW, slot.top + line), (ax + aw - w, slot.top, ax + aw, slot.top + h)

    memo: dict[tuple, tuple] = {}

    def at(i, s):
        if (i, s) not in memo:
            memo[i, s] = lead(i, s)
        return memo[i, s]

    def length(i, s):
        e = at(i, s)[0]
        return math.hypot(e[0] - anchors[i][0], e[1] - anchors[i][1])

    def through(i, s, box) -> bool:
        """Đường dẫn của nhãn i chạy qua khung chữ."""
        e, (x0, y0, x1, y1) = at(i, s)[0], box
        return _cross(e, anchors[i], (x0, y0), (x1, y1)) or _cross(e, anchors[i], (x0, y1), (x1, y0))

    def clash(i, s, j, t) -> int:
        (e, box), (f, other) = at(i, s), at(j, t)
        return _cross(e, anchors[i], f, anchors[j]) + through(i, s, other) + through(j, t, box)

    order = [-1] * n
    free = set(range(len(slots)))
    for i in sorted(range(n), key=lambda i: -widths[i]):            # nhãn rộng chọn trước: luôn đủ chỗ cho mọi nhãn
        s = min((s for s in free if slots[s].room >= widths[i] + ELBOW), key=lambda s: (length(i, s), s))
        order[i] = s
        free.discard(s)

    def cost(i, s, skip=()):
        return length(i, s) + 800 * through(i, s, at(i, s)[1]) + 800 * sum(clash(i, s, j, order[j]) for j in range(n) if j != i and j not in skip)

    def push(i) -> bool:
        """Nhãn i còn vướng: giành chỗ của nhãn j, đẩy j sang 1 chỗ trống, nếu tính chung tốt hơn."""
        for j in range(n):
            a, b = order[i], order[j]
            if j == i or slots[b].room < widths[i] + ELBOW:
                continue
            old = cost(i, a, (j,)) + cost(j, b, (i,)) + 800 * clash(i, a, j, b)
            part = cost(i, b, (j,))
            for s in free:
                if (slots[s].room >= widths[j] + ELBOW and part + length(j, s) < old
                        and part + cost(j, s, (i,)) + 800 * clash(i, b, j, s) < old - 1e-6):
                    order[i], order[j] = b, s
                    free.discard(s)
                    free.add(a)
                    return True
        return False

    for _ in range(40):
        moved = False
        for i in range(n):
            now = cost(i, order[i])
            tries = [(cost(i, s), s) for s in free if slots[s].room >= widths[i] + ELBOW]
            best = min(tries, default=(math.inf, -1))
            if best[0] < now - 1e-6:
                free.add(order[i])
                free.discard(best[1])
                order[i] = best[1]
                moved = True
            for j in range(i + 1, n):
                a, b = order[i], order[j]
                if slots[b].room < widths[i] + ELBOW or slots[a].room < widths[j] + ELBOW:
                    continue
                old = cost(i, a, (j,)) + cost(j, b, (i,)) + 800 * clash(i, a, j, b)
                new = cost(i, b, (j,)) + cost(j, a, (i,)) + 800 * clash(i, b, j, a)
                if new < old - 1e-6:
                    order[i], order[j] = b, a
                    moved = True
        if not moved and not any(push(i) for i in range(n) if cost(i, order[i]) - length(i, order[i]) > 1):
            break
    return order
