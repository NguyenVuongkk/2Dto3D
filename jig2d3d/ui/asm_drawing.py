"""Hình trục đo của bộ lắp ghép cho bản vẽ PDF: dựng nét thấy theo góc nhìn tuỳ chọn, và xếp chú thích 2 bên hình.

- `Scene`: dựng ảnh offscreen. Ảnh mã số (mỗi linh kiện 1 màu) cho biết chỗ nào nhìn thấy được; ảnh in là nét đen trên
  nền trắng, chỉ có nét thấy: cạnh gấp + đường bao mặt cong (nét mảnh), đường ngăn giữa các linh kiện (nét đậm).
- `fit_picture`, `place_labels`: hình được dùng hết bề ngang trang, chú thích nằm vào chỗ trống quanh hình: linh kiện gia
  công ở lề trái, linh kiện tiêu chuẩn ở lề phải, từ trên xuống đúng thứ tự bảng BOM.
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
    """(sang phải, lên trên, hướng về người xem) trên hình, toạ độ 3D. view: (xoay, nhìn từ trên xuống[, nghiêng hình]) –
    độ; nghiêng hình = quay tờ giấy theo chiều kim đồng hồ, 180 = lật ngược trên dưới."""
    a, t, r = (math.radians(v) for v in (*view, 0.0)[:3])
    right = np.array([math.cos(a), math.sin(a), 0.0])
    toward = np.array([math.sin(a) * math.cos(t), -math.cos(a) * math.cos(t), math.sin(t)])
    up = np.cross(toward, right)
    return math.cos(r) * right + math.sin(r) * up, math.cos(r) * up - math.sin(r) * right, toward


def view_of(direction, up) -> tuple[float, float, float]:
    """Góc nhìn ứng với camera đang xem: direction = từ mô hình tới camera, up = hướng lên trên màn hình."""
    d = np.asarray(direction, float) / np.linalg.norm(direction)
    up = np.asarray(up, float)
    tilt = math.degrees(math.asin(max(-1.0, min(1.0, float(d[2])))))
    flat = d if abs(tilt) < 89.5 else up * (-1 if d[2] > 0 else 1)      # nhìn thẳng xuống / lên: theo mép trên màn hình
    turn = math.degrees(math.atan2(flat[0], -flat[1]))
    right0, up0, _ = view_axes((turn, tilt))
    roll = math.degrees(math.atan2(-float(up @ right0), float(up @ up0)))       # khung 3D xoay tự do: có thể đang lật ngược
    return round(turn, 1), round(tilt, 1), round(roll, 1) + 0.0


@dataclass
class Camera:
    view: tuple                # (xoay, nhìn từ trên xuống[, nghiêng hình])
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
class Item:
    """1 chú thích cần đặt. area: khu của nó (0 = gia công, 1 = tiêu chuẩn, 2 = bảng phụ)."""
    width: float
    area: int = 0


@dataclass
class Spot:
    left: bool          # lề trái hay lề phải
    top: float
    elbow: float        # chỗ đường dẫn hết kéo ngang, bẻ vào hình


@dataclass
class Layout:
    scale: float                 # đơn vị giấy trên 1 điểm ảnh
    x: float                     # góc trên-trái của hình trên giấy
    y: float
    spots: list[Spot]            # chỗ của từng chú thích


@dataclass
class Fit:
    scale: float
    x: float
    y: float
    split: int                   # số chú thích đầu danh sách nằm ở lề trái, còn lại ở lề phải
    pitch: float                 # khoảng cách tối thiểu 2 chú thích liền nhau


STEP = 3                         # chỗ đặt dò theo bước 1/3 chiều cao chú thích
COVER, CROSS = 1500, 400         # phạt đường dẫn đè lên chữ, 2 đường dẫn cắt nhau (0,1 mm đường dẫn)
AREA_GAP = 0.8                   # khe giữa 2 khu trong cùng 1 lề, theo chiều cao chú thích


def _rooms(sides, area, scale, x, y, h) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(các mép trên có thể đặt, chỗ trống lề trái, lề phải ở từng chỗ): chú thích rộng nhất không chạm hình."""
    ax, ay, aw, ah = area
    half = aw / 2 - LABEL_GAP                       # chú thích 2 bên không chạm nhau ở giữa trang
    tops = np.arange(ay, ay + ah - h + 1e-6, h / STEP)
    left, right = np.full(len(tops), half), np.full(len(tops), half)
    for k, top in enumerate(tops):
        a = max(int((top - LABEL_GAP / 2 - y) / scale), 0)
        b = min(int(math.ceil((top + h + LABEL_GAP / 2 - y) / scale)), len(sides))
        if a < b:
            left[k] = min(half, x + sides[a:b, 0].min() * scale - LABEL_GAP - ax)
            right[k] = min(half, ax + aw - (x + sides[a:b, 1].max() * scale) - LABEL_GAP)
    return tops, left, right


def _steps(items: list[Item], h: float, pitch: float) -> list[int]:
    """Cách chú thích liền trước ít nhất mấy bước dò; đổi khu thì cách xa hơn."""
    return [0] + [math.ceil((pitch + (AREA_GAP * h if a.area != b.area else 0)) / (h / STEP) - 1e-6)
                  for a, b in zip(items, items[1:])]


def _stack(items: list[Item], room: np.ndarray, steps: list[int]) -> bool:
    """Các chú thích xếp từ trên xuống đúng thứ tự có vừa cột này không."""
    k = 0
    for it, step in zip(items, steps):
        k += step
        while k < len(room) and room[k] < it.width + ELBOW:
            k += 1
        if k >= len(room):
            return False
    return True


def fit_picture(sides, width: float, area, items: list[Item], h: float, least: float = 0.4,
                most: float = 1.0) -> Fit | None:
    """Hình to nhất trong vùng (x, y, rộng, cao) mà mọi chú thích (cao h) vẫn xếp được quanh hình, đúng thứ tự đã cho:
    khu gia công ở lề trái, các khu khác ở lề phải. Khu gia công dài quá làm hình nhỏ đi nhiều thì phần cuối của nó nối
    sang đầu lề phải. sides, width: từ `profile`. most: hình không lớn hơn chừng này so với cỡ to nhất. Không được thì None."""
    ax, ay, aw, ah = area
    full = min(aw / width, ah / len(sides)) * most

    def place(s, split, pitch):
        x, spare = ax + (aw - width * s) / 2, ah - len(sides) * s
        for t in (0.5, 0.25, 0.75, 0.0, 1.0):
            y = ay + spare * t
            _, left, right = _rooms(sides, area, s, x, y, h)
            if _stack(items[:split], left, _steps(items[:split], h, pitch)) and _stack(items[split:], right, _steps(items[split:], h, pitch)):
                return Fit(s, x, y, split, pitch)
        return None

    def biggest(split):
        best = place(full, split, h)
        if best is not None:
            return best
        low, high = full * least, full
        best = place(low, split, h)
        for _ in range(7 if best is not None else 0):
            mid = (low + high) / 2
            hit = place(mid, split, h)
            low, high, best = (mid, high, hit) if hit is not None else (low, mid, best)
        return best

    first = sum(it.area == 0 for it in items)
    out = biggest(first)
    even = (len(items) + 1) // 2
    if even < first and (out is None or out.scale < 0.97 * full):
        other = biggest(even)
        if other is not None and (out is None or other.scale > 1.1 * out.scale):
            out = other
    if out is None:
        return None
    return next((f for k in (1.4, 1.2) if (f := place(out.scale, out.split, h * k)) is not None), out)      # còn chỗ thì giãn ra


def _cross(a, b, c, d) -> bool:
    """Đoạn ab và cd cắt nhau (không tính chạm đầu mút)."""
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def place_labels(tips, items: list[Item], fit: Fit, sides, area, h: float, line: float) -> tuple[list[Spot], list[tuple], float]:
    """(chỗ từng chú thích, đầu mũi tên đã chọn, điểm trừ vì đường dẫn đè chữ / cắt nhau). Thứ tự trên xuống trong mỗi lề giữ nguyên; trong khuôn đó chọn độ cao và
    đầu mũi tên cho đường dẫn ngắn, ít cắt nhau, không chạy qua chữ.
    tips: mỗi chú thích 1 danh sách (x, y, phạt) các đầu mũi tên được phép; line: đường dẫn nằm dưới mép trên bao nhiêu."""
    ax, _, aw, _ = area
    tops, *rooms = _rooms(sides, area, fit.scale, fit.x, fit.y, h)
    n = len(items)
    col = [0 if i < fit.split else 1 for i in range(n)]
    steps = _steps(items[:fit.split], h, fit.pitch) + _steps(items[fit.split:], h, fit.pitch)
    steps = steps[:n] if fit.split else [0, *steps[1:]][-n:]
    ok = [rooms[c] >= it.width + ELBOW for c, it in zip(col, items)]
    at = [0] * n
    tip = [t[0] for t in tips]
    # kéo ngang tới hết chữ dài nhất của cột rồi mới bẻ: đường dẫn không chạy qua chữ của chú thích trên / dưới. Đầu mũi tên
    # nằm gần lề quá thì chỉ kéo hết chữ của chính nó
    widest = [max((it.width for it, c in zip(items, col) if c == side), default=0.0) for side in (0, 1)]
    full = [True] * n

    def lead(i, k):
        """(đầu gấp khúc, khung chữ)."""
        w, top = items[i].width, tops[k]
        out = (widest[col[i]] if full[i] else w) + ELBOW
        if col[i] == 0:
            return (ax + out, top + line), (ax, top, ax + w, top + h)
        return (ax + aw - out, top + line), (ax + aw - w, top, ax + aw, top + h)

    def back(i, p) -> float:
        """Phạt đường dẫn quay ngược ra lề."""
        x = lead(i, at[i])[0][0]
        return 3 * max(0.0, (x - p[0]) if col[i] == 0 else (p[0] - x))

    def length(i, k, p):
        e = lead(i, k)[0]
        return math.hypot(e[0] - p[0], e[1] - p[1]) + p[2]

    def order_column(ids):
        """Độ cao cả cột cho tổng đường dẫn ngắn nhất, đúng thứ tự (quy hoạch động)."""
        best, came = None, []
        for i in ids:
            own = np.array([length(i, k, tip[i]) if ok[i][k] else math.inf for k in range(len(tops))])
            if best is not None:
                low, where = np.minimum.accumulate(best), np.zeros(len(best), int)
                for k in range(1, len(best)):
                    where[k] = k if best[k] < low[k - 1] else where[k - 1]
                prev = np.full(len(tops), math.inf)
                src = np.zeros(len(tops), int)
                prev[steps[i]:], src[steps[i]:] = low[:len(tops) - steps[i]], where[:len(tops) - steps[i]]
                own = own + prev
                came.append(src)
            best = own
        k = int(np.argmin(best))
        for i, src in zip(reversed(ids), [*reversed(came), None]):
            at[i] = k
            if src is not None:
                k = int(src[k])

    def through(i, k, p, box) -> bool:
        e, (x0, y0, x1, y1) = lead(i, k)[0], box
        return _cross(e, p, (x0, y0), (x1, y1)) or _cross(e, p, (x0, y1), (x1, y0))

    def cost(i, k, p) -> float:
        e, box = lead(i, k)
        hits = COVER * through(i, k, p, box)
        near = 0.0
        for j in range(n):
            if j == i:
                continue
            f, other = lead(j, at[j])
            hits += CROSS * _cross(e, p, f, tip[j]) + COVER * (through(i, k, p, other) + through(j, at[j], tip[j], box))
            near += max(0.0, 60 - math.hypot(p[0] - tip[j][0], p[1] - tip[j][1])) * 3      # đầu mũi tên không chụm vào nhau
        return length(i, k, p) + hits + near + back(i, p)

    columns = [[i for i in range(n) if col[i] == c] for c in (0, 1)]
    for ids in columns:
        if ids:
            order_column(ids)
    for i in range(n):                                   # lần đầu: chọn đầu mũi tên hợp với chỗ vừa đặt
        tip[i] = min(tips[i], key=lambda p: length(i, at[i], p))
    for ids in columns:
        if ids:
            order_column(ids)
    for _ in range(12):
        moved = False
        for ids in columns:
            for m, i in enumerate(ids):
                low = at[ids[m - 1]] + steps[i] if m else 0
                high = at[ids[m + 1]] - steps[ids[m + 1]] if m + 1 < len(ids) else len(tops) - 1
                now = cost(i, at[i], tip[i])
                full[i] = not full[i]
                c = cost(i, at[i], tip[i])
                if c < now - 1e-6:
                    now, moved = c, True
                else:
                    full[i] = not full[i]
                c, p = min(((cost(i, at[i], p), p) for p in tips[i]), key=lambda v: v[0])
                if c < now - 1e-6:
                    tip[i], now, moved = p, c, True
                c, k = min(((cost(i, k, tip[i]), k) for k in range(low, high + 1) if ok[i][k]), default=(math.inf, 0))
                if c < now - 1e-6:
                    at[i], moved = k, True
        if not moved:
            break
    where = [lead(i, at[i]) for i in range(n)]
    messy = sum(COVER * through(i, at[i], tip[i], where[j][1]) for i in range(n) for j in range(n))
    messy += sum(CROSS * _cross(where[i][0], tip[i], where[j][0], tip[j]) for i in range(n) for j in range(i))
    return [Spot(col[i] == 0, float(tops[at[i]]), float(lead(i, at[i])[0][0])) for i in range(n)], [(p[0], p[1]) for p in tip], messy
