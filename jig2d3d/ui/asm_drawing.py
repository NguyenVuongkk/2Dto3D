"""Hình trục đo của bộ lắp ghép cho bản vẽ PDF: dựng nét thấy theo góc nhìn tuỳ chọn, và xếp chú thích 2 bên hình.

- `Scene`: dựng ảnh offscreen. Ảnh mã số (mỗi linh kiện 1 màu) cho biết chỗ nào nhìn thấy được; ảnh in là nét đen trên
  nền trắng, chỉ có nét thấy: cạnh gấp + đường bao mặt cong (nét mảnh), đường ngăn giữa các linh kiện (nét đậm).
- `fit_picture`, `place_labels`: hình được dùng hết bề ngang trang, chú thích nằm vào chỗ trống quanh hình,
  gom theo khu (gia công / tiêu chuẩn); trong khu xếp theo vị trí linh kiện cho mũi tên không cắt nhau, không sát nhau.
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
    columns: tuple[list[int], list[int]]      # chú thích ở lề trái, lề phải, từ trên xuống
    pitch: float                 # khoảng cách tối thiểu 2 chú thích liền nhau


STEP = 3                         # chỗ đặt dò theo bước 1/3 chiều cao chú thích
COVER, CROSS = 2500, 2000        # phạt đường dẫn đè lên chữ, 2 đường dẫn cắt nhau (0,1 mm đường dẫn)
NEAR, CLOSE = 60, 700            # 2 đường dẫn cách nhau dưới NEAR (0,1 mm) thì phạt dần tới CLOSE
SHORT = 80                       # đường dẫn chéo ngắn hơn chừng này thì phạt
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


def _apart(a: Item, b: Item, h: float, pitch: float) -> int:
    """2 chú thích liền nhau trong 1 lề cách nhau ít nhất mấy bước dò; khác khu thì cách xa hơn."""
    return math.ceil((pitch + (AREA_GAP * h if a.area != b.area else 0)) / (h / STEP) - 1e-6)


def _stack(items: list[Item], room: np.ndarray, h: float, pitch: float) -> bool:
    """Các chú thích xếp từ trên xuống theo thứ tự này có vừa cột không."""
    k = 0
    for n, it in enumerate(items):
        k += _apart(items[n - 1], it, h, pitch) if n else 0
        while k < len(room) and room[k] < it.width + ELBOW:
            k += 1
        if k >= len(room):
            return False
    return True


def column_choices(areas: list[int], tips=None) -> list[tuple[list[int], list[int]]]:
    """Các cách chia chú thích ra 2 lề đáng thử: gia công (khu 0) bên trái, tiêu chuẩn / bảng phụ bên phải; bên nào đông hơn
    hẳn thì nhường bớt sang bên kia. Trong 1 lề mỗi khu nằm liền 1 khối, trên xuống theo độ cao linh kiện trên hình.
    tips: các đầu mũi tên được phép của từng chú thích, None = chưa biết."""
    n = len(areas)
    lean = [min(p[0] for p in t) + max(p[0] for p in t) for t in tips] if tips else [0.0] * n      # nhỏ = linh kiện ở nửa trái
    high = [sum(p[1] for p in t) / len(t) for t in tips] if tips else [float(i) for i in range(n)]

    def column(ids):
        blocks = [[i for i in ids if areas[i] == a] for a in sorted({areas[i] for i in ids})]
        blocks.sort(key=lambda b: sum(high[i] for i in b) / len(b))
        return [i for b in blocks for i in sorted(b, key=lambda i: high[i])]

    mine, rest = [i for i in range(n) if areas[i] == 0], [i for i in range(n) if areas[i] != 0]
    if not mine or not rest:
        ids = sorted(range(n), key=lambda i: (areas[i], lean[i]))
        return [(column(ids[:k]), column(ids[k:])) for k in dict.fromkeys((n - n // 2, n // 2))]
    out = [(mine, rest)]
    spare = (len(rest) - len(mine)) // 2
    for k in dict.fromkeys((spare, (spare + 1) // 2)):
        if k > 0:
            area = areas[rest[0]]                                   # chỉ 1 khu được nằm 2 bên
            move = sorted((i for i in rest if areas[i] == area), key=lambda i: lean[i])[:k]
            out.append((mine + move, [i for i in rest if i not in move]))
    spare = (len(mine) - len(rest)) // 2
    if spare > 0:
        move = sorted(mine, key=lambda i: -lean[i])[:spare]
        out.append(([i for i in mine if i not in move], move + rest))
    return [(column(a), column(b)) for a, b in out]


def fit_picture(sides, width: float, area, items: list[Item], h: float, columns: tuple[list[int], list[int]], least: float = 0.4,
                most: float = 1.0) -> Fit | None:
    """Hình to nhất trong vùng (x, y, rộng, cao) mà mọi chú thích (cao h) vẫn xếp được quanh hình theo `columns`
    (từ `column_choices`). sides, width: từ `profile`. most: hình không lớn hơn chừng này so với cỡ to nhất. Không được thì None."""
    ax, ay, aw, ah = area
    full = min(aw / width, ah / len(sides)) * most
    stacks = [[items[i] for i in c] for c in columns]

    def place(s, pitch):
        x, spare = ax + (aw - width * s) / 2, ah - len(sides) * s
        for t in (0.5, 0.25, 0.75, 0.0, 1.0):
            y = ay + spare * t
            _, *rooms = _rooms(sides, area, s, x, y, h)
            if all(_stack(c, room, h, pitch) for c, room in zip(stacks, rooms)):
                return Fit(s, x, y, columns, pitch)
        return None

    out = place(full, h)
    if out is None:
        low, high = full * least, full
        out = place(low, h)
        for _ in range(7 if out is not None else 0):
            mid = (low + high) / 2
            hit = place(mid, h)
            low, high, out = (mid, high, hit) if hit is not None else (low, mid, out)
    if out is None:
        return None
    return next((f for k in (1.4, 1.2) if (f := place(out.scale, h * k)) is not None), out)      # còn chỗ thì giãn ra


# Điểm trên giấy ở phần này là số phức x + yj: tính cả loạt phương án một lượt cho nhanh
def _side(p, pq, r):
    d = r - p
    return pq.real * d.imag - pq.imag * d.real


def _cross(a, b, c, d):
    """Đoạn ab và cd cắt nhau (không tính chạm đầu mút)."""
    ab, cd = b - a, d - c
    return (_side(a, ab, c) * _side(a, ab, d) < 0) & (_side(c, cd, a) * _side(c, cd, b) < 0)


def _to_line(p, a, ab):
    """Bình phương khoảng cách từ điểm p tới đoạn bắt đầu ở a, dài ab."""
    ap = p - a
    t = (ap.real * ab.real + ap.imag * ab.imag) / np.maximum(ab.real ** 2 + ab.imag ** 2, 1e-9)
    rest = ap - np.minimum(np.maximum(t, 0), 1) * ab
    return rest.real ** 2 + rest.imag ** 2


def clearance(a, b, c, d):
    """Khoảng cách 2 đoạn ab, cd; cắt nhau thì 0."""
    ab, cd = b - a, d - c
    low = np.minimum(np.minimum(_to_line(a, c, cd), _to_line(b, c, cd)), np.minimum(_to_line(c, a, ab), _to_line(d, a, ab)))
    return np.where(_cross(a, b, c, d), 0.0, np.sqrt(low))


def place_labels(tips, items: list[Item], fit: Fit, sides, area, h: float, line: float,
                 rounds: int = 6) -> tuple[list[Spot], list[tuple], float]:
    """(chỗ từng chú thích, đầu mũi tên đã chọn, điểm trừ vì đường dẫn đè chữ / cắt nhau / sát nhau). Bắt đầu từ fit.columns
    rồi dời, đổi chỗ các chú thích cùng khu (kể cả sang lề kia nếu khu đó có ở cả 2 lề) và đổi linh kiện được trỏ tới, cho đường dẫn
    không cắt nhau, cách xa nhau, ngắn.
    tips: mỗi chú thích 1 danh sách (x, y, phạt) các đầu mũi tên được phép; line: đường dẫn nằm dưới mép trên bao nhiêu; rounds: số lượt dời tối đa."""
    ax, _, aw, _ = area
    tops, *rooms = _rooms(sides, area, fit.scale, fit.x, fit.y, h)
    n, slots = len(items), len(tops)
    if not n:
        return [], [], 0.0
    pts = [np.array([complex(q[0], q[1]) for q in t]) for t in tips]
    fee = [np.array([float(q[2]) for q in t]) for t in tips]
    w = np.array([it.width for it in items])
    ok = [[room >= it.width + ELBOW for room in rooms] for it in items]
    gap = [[_apart(a, b, h, fit.pitch) for b in items] for a in items]
    both = {a for a in {it.area for it in items} if all(any(items[i].area == a for i in c) for c in fit.columns)}      # khu có ở 2 lề
    col, at, tip, full = np.zeros(n, int), np.zeros(n, int), np.zeros(n, int), np.ones(n, bool)     # lề, bước, đầu mũi tên thứ mấy, kéo ngang dài
    for side, ids in enumerate(fit.columns):
        col[ids] = side

    def leads(i, side, k, long, widest):
        """(đầu gấp khúc, đầu ngoài lề, khung chữ: x0, y0, x1, y1) – nhận mảng. Kéo ngang tới hết chữ dài nhất của cột (long)
        hoặc hết chữ của chính nó."""
        left, wi, y0 = side == 0, w[i], tops[k]
        out = np.where(long, widest[side], wi) + ELBOW
        y = (y0 + line) * 1j
        x0 = np.where(left, ax, ax + aw - wi)
        return np.where(left, ax + out, ax + aw - out) + y, np.where(left, ax, ax + aw) + y, (x0, y0, x0 + wi, y0 + h)

    def widest():
        return np.array([max((w[i] for i in range(n) if col[i] == c), default=0.0) for c in (0, 1)])

    def through(e, p, box):
        x0, y0, x1, y1 = box
        return _cross(e, p, x0 + 1j * y0, x1 + 1j * y1) | _cross(e, p, x0 + 1j * y1, x1 + 1j * y0)

    def own(e, box, side, p, extra):
        """Phần phạt của riêng 1 chú thích: độ dài, quay ngược ra lề, `fault`."""
        back = np.where(side == 0, e.real - p.real, p.real - e.real)
        return np.abs(e - p) + extra + 3 * np.maximum(0, back) + fault(e, box, p)

    def fault(e, box, p):
        """Chạy qua chữ của chính nó, hoặc ngắn quá không ra hình mũi tên."""
        return COVER * through(e, p, box) + 15 * np.maximum(0, SHORT - np.abs(e - p))

    def clash(e, s, box, p, f, t, other, q):
        """Phạt giữa 2 chú thích."""
        out = COVER * (through(e, p, other).astype(float) + through(f, q, box))
        for a, b, c, d in ((e, p, f, q), (e, p, t, f), (s, e, f, q)):
            d = clearance(a, b, c, d)
            out = out + CROSS * (d <= 0) + CLOSE * np.maximum(1 - d / NEAR, 0)
        return out

    def ends():
        return np.array([v[m] for v, m in zip(pts, tip)])

    def around(i, side, k, long, m):
        """Phạt của chú thích i ở từng phương án (mảng) khi các chú thích khác đứng yên."""
        wide = widest()
        if (side != col[i]).any():
            wide = np.maximum(wide, w[i])
        e, s, box = leads(i, side, k, long, wide)
        p = pts[i][m]
        cost = own(e, box, side, p, fee[i][m])
        if n > 1:
            j = np.delete(np.arange(n), i)
            f, t, other = leads(j, col[j], at[j], full[j], wide)
            cost = cost + clash(e[:, None], s[:, None], [np.asarray(v)[:, None] for v in box], p[:, None], f, t, other, ends()[j]).sum(1)
        return cost

    def total():
        """(tổng phạt, va chạm của từng cặp chú thích; đường chéo = lỗi của riêng nó, gấp đôi)."""
        i, p = np.arange(n), ends()
        e, s, box = leads(i, col, at, full, widest())
        m = clash(e[:, None], s[:, None], [v[:, None] for v in box], p[:, None], e, s, box, p)
        np.fill_diagonal(m, 0.0)
        cost = own(e, box, col, p, np.array([v[m] for v, m in zip(fee, tip)])).sum() + m.sum() / 2
        np.fill_diagonal(m, 2 * fault(e, box, p))
        return cost, m

    def spread(ids, side):
        """Độ cao cả cột cho tổng đường dẫn ngắn nhất, giữ thứ tự (quy hoạch động). Không vừa thì None."""
        best, came = None, []
        wide = widest()
        for m, i in enumerate(ids):
            e, _, box = leads(i, np.full(slots, side), np.arange(slots), full[i], wide)
            cost = np.where(ok[i][side], own(e, box, np.full(slots, side), pts[i][tip[i]], 0.0), np.inf)
            if m:
                g = gap[ids[m - 1]][i]
                low = np.minimum.accumulate(best)
                where = np.maximum.accumulate(np.where(best <= low, np.arange(slots), 0))
                prev, src = np.full(slots, np.inf), np.zeros(slots, int)
                prev[g:], src[g:] = low[:slots - g], where[:slots - g]
                cost = cost + prev
                came.append(src)
            best = cost
        k = int(np.argmin(best))
        if not np.isfinite(best[k]):
            return None
        out = [k]
        for src in reversed(came):
            out.append(int(src[out[-1]]))
        return out[::-1]

    def free(i):
        """Các chỗ i dời tới được: [(lề, bước)], không đè ai, khu vẫn liền khối."""
        out = []
        for side in ((0, 1) if items[i].area in both else (col[i],)):
            near = sorted((j for j in range(n) if j != i and col[j] == side), key=lambda j: at[j])
            has = any(items[j].area == items[i].area for j in near)
            for a, b in zip([None, *near], [*near, None]):
                same = [items[j].area == items[i].area for j in (a, b) if j is not None]
                split = len(same) == 2 and not any(same) and items[a].area == items[b].area
                if split or (has and not any(same)):
                    continue
                lo = 0 if a is None else at[a] + gap[a][i]
                hi = slots - 1 if b is None else at[b] - gap[i][b]
                out += [(side, k) for k in range(lo, hi + 1) if ok[i][side][k]]
        return out

    def improve(i, deep: bool) -> bool:
        """Dời i / đổi đầu mũi tên của i tới phương án ít phạt nhất. deep: thử mọi cặp (chỗ, đầu mũi tên)."""
        now = float(around(i, col[[i]], at[[i]], full[[i]], tip[[i]])[0])
        places = free(i)
        if not places:
            return False
        few = np.arange(len(pts[i])) if deep else tip[[i]]
        sets = [(places, few)] + ([] if deep else [([(col[i], at[i])], np.arange(len(pts[i])))])
        done = False
        for spots, which in sets:
            sk = np.array(spots, int).reshape(-1, 2)
            a, b, c = (v.ravel() for v in np.meshgrid(np.arange(len(sk)), np.arange(len(which)), [True, False], indexing="ij"))
            cost = around(i, sk[a, 0], sk[a, 1], c, which[b])
            m = int(np.argmin(cost))
            if cost[m] < now - 1e-6:
                now, done = float(cost[m]), True
                col[i], at[i], full[i], tip[i] = sk[a[m], 0], sk[a[m], 1], c[m], which[b[m]]
        return done

    def keep():
        return col.copy(), at.copy(), full.copy(), tip.copy()

    def restore(s):
        col[:], at[:], full[:], tip[:] = s

    def respread() -> None:
        """Dàn lại độ cao từng cột theo thứ tự hiện có, nếu đỡ rối hơn."""
        for side in (0, 1):
            ids = sorted((i for i in range(n) if col[i] == side), key=lambda i: at[i])
            if ids:
                was, old = total()[0], keep()
                new = spread(ids, side)
                if new is not None:
                    at[ids] = new
                    if total()[0] > was:
                        restore(old)

    def nearest(i):
        side = np.full(len(pts[i]), col[i])
        e, _, box = leads(i, side, np.full(len(pts[i]), at[i]), True, widest())
        return int(np.argmin(own(e, box, side, pts[i], fee[i])))

    for i in range(n):                                    # đầu tiên: trỏ vào linh kiện gần lề của nó nhất
        tip[i] = int(np.argmin(pts[i].real * (1 if col[i] == 0 else -1)))
    for _ in range(2):
        for side, ids in enumerate(fit.columns):
            if ids:
                at[ids] = spread(ids, side)
        for i in range(n):
            tip[i] = nearest(i)
    for _ in range(rounds):
        moved = False
        for i in range(n):
            moved |= improve(i, False)
        best, hits = total()
        for i in np.argsort(-hits.sum(1), kind="stable"):         # còn vướng: thử kỹ hơn, rồi thử đổi chỗ
            if not hits[i].any():
                break
            if improve(i, True):
                moved = True
                best = total()[0]
            for j in range(n):
                if j == i or items[j].area != items[i].area or not (ok[i][col[j]][at[j]] and ok[j][col[i]][at[i]]):
                    continue
                old = keep()
                col[[i, j]], at[[i, j]] = col[[j, i]], at[[j, i]]
                tip[i], tip[j] = nearest(i), nearest(j)
                cost = total()[0]
                if best <= cost < best + CROSS:           # suýt soát thì chỉnh lại cả hai rồi mới so
                    improve(i, False), improve(j, False)
                    cost = total()[0]
                if cost < best - 1e-6:
                    best, moved = cost, True
                else:
                    restore(old)
        respread()
        if not moved:
            break
    e, *_ = leads(np.arange(n), col, at, full, widest())
    return ([Spot(col[i] == 0, float(tops[at[i]]), float(e[i].real)) for i in range(n)], [(float(p.real), float(p.imag)) for p in ends()],
            float(total()[1].sum() / 2))
