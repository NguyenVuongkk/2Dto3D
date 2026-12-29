"""Hình trục đo của bộ lắp ghép cho bản vẽ PDF: dựng nét thấy theo góc nhìn tuỳ chọn, và xếp chú thích 2 bên hình.

- `Scene`: dựng ảnh offscreen. Ảnh mã số (mỗi linh kiện 1 màu) cho biết chỗ nào nhìn thấy được; ảnh in là nét đen trên
  nền trắng, chỉ có nét thấy: cạnh gấp + đường bao mặt cong (nét mảnh), đường ngăn giữa các linh kiện (nét đậm).
- `fit_picture`, `place_labels`: hình được dùng hết bề ngang trang, chú thích nằm vào chỗ trống quanh hình,
  linh kiện ở nửa nào thì ở lề đó, gom theo khu (gia công / tiêu chuẩn); trong khu xếp theo vị trí linh kiện cho mũi tên không cắt nhau, không sát nhau.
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
OVER = 4.0                       # phạt thêm cho mỗi 0,1 mm đường dẫn gạch qua hình
SAMPLES = (np.arange(40) + 0.5) / 40      # các điểm dò trên đường dẫn xem có đè lên hình không
SPLIT = 500                      # phạt mỗi lần 1 khu bị khu khác chen vào giữa
SQUEEZE = 4                      # mỗi lượt chen lại nhiều nhất chừng này chú thích
LONGER = 70                      # đường dẫn được kéo ngang thêm chừng này để tránh chữ của chú thích khác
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


def column_choices(areas: list[int], tips=None, span=None) -> list[tuple[list[int], list[int]]]:
    """Các cách chia chú thích ra 2 lề đáng thử: linh kiện ở nửa nào của hình thì chú thích ở lề đó, cho đường dẫn khỏi gạch
    ngang bản vẽ; lề nào đông hơn hẳn thì các cách sau nhường bớt những cái ở gần giữa sang lề kia. Có ở cả 2 nửa như nhau thì
    gia công (khu 0) bên trái, còn lại bên phải. Trong 1 lề mỗi khu nằm liền 1 khối, trên xuống theo độ cao linh kiện trên hình.
    tips: các đầu mũi tên được phép của từng chú thích, None = chưa biết; span: (mép trái, mép phải) của hình."""
    n, known = len(areas), bool(tips)
    tips = tips or [[(0.0, float(i))] for i in range(n)]
    high = [sum(p[1] for p in t) / len(t) for t in tips]
    x0, x1 = span or (min((p[0] for t in tips for p in t), default=0.0), max((p[0] for t in tips for p in t), default=0.0))
    # cái gần mép trái nhất cách mép trái bao xa, so với cái gần mép phải nhất cách mép phải: nhỏ = nên ở lề trái
    lean = [(min(p[0] for p in t) - x0) - (x1 - max(p[0] for p in t)) for t in tips]
    lean = [v + (-1 if a == 0 else 1) * 0.05 * max(x1 - x0, 1.0) for v, a in zip(lean, areas)]

    def column(ids):
        blocks = [[i for i in ids if areas[i] == a] for a in sorted({areas[i] for i in ids})]
        blocks.sort(key=lambda b: sum(high[i] for i in b) / len(b))
        return [i for b in blocks for i in sorted(b, key=lambda i: high[i])]

    order = sorted(range(n), key=lambda i: lean[i])
    k = sum(v < 0 for v in lean) if known else n // 2
    half = n // 2 if k <= n // 2 else n - n // 2
    return [(column(order[:m]), column(order[m:])) for m in dict.fromkeys((k, round((k + half) / 2), half))]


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
                 rounds: int = 6, mask: np.ndarray | None = None) -> tuple[list[Spot], list[tuple], float]:
    """(chỗ từng chú thích, đầu mũi tên đã chọn, điểm trừ vì đường dẫn đè chữ / cắt nhau / sát nhau / gạch qua hình
    dài hơn mức phải chịu). Bắt đầu từ fit.columns
    rồi dời, đổi chỗ các chú thích (kể cả sang lề kia; hạn chế khu này chen giữa khu kia) và đổi linh kiện được trỏ tới, cho đường dẫn
    không cắt nhau, cách xa nhau, ngắn, ít đè lên hình.
    tips: mỗi chú thích 1 danh sách (x, y, phạt) các đầu mũi tên được phép; line: đường dẫn nằm dưới mép trên bao nhiêu; rounds: số lượt dời tối đa;
    mask: chỗ nào trên ảnh có hình (cùng khung với sides), None = không xét việc đè lên hình."""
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
    col, at, tip, full = np.zeros(n, int), np.zeros(n, int), np.zeros(n, int), np.ones(n, int)     # lề, bước, đầu mũi tên thứ mấy, mức kéo ngang
    for side, ids in enumerate(fit.columns):
        col[ids] = side

    def leads(i, side, k, long, widest):
        """(đầu gấp khúc, đầu ngoài lề, khung chữ: x0, y0, x1, y1) – nhận mảng. Kéo ngang (long): 0 = hết chữ của
        chính nó, 1 = hết chữ dài nhất của cột, 2 = thêm LONGER nữa."""
        left, wi, y0 = side == 0, w[i], tops[k]
        out = np.where(np.equal(long, 0), wi, widest[side]) + ELBOW + LONGER * np.equal(long, 2)
        y = (y0 + line) * 1j
        x0 = np.where(left, ax, ax + aw - wi)
        return np.where(left, ax + out, ax + aw - out) + y, np.where(left, ax, ax + aw) + y, (x0, y0, x0 + wi, y0 + h)

    def widest():
        return np.array([max((w[i] for i in range(n) if col[i] == c), default=0.0) for c in (0, 1)])

    def through(e, p, box):
        x0, y0, x1, y1 = box
        return _cross(e, p, x0 + 1j * y0, x1 + 1j * y1) | _cross(e, p, x0 + 1j * y1, x1 + 1j * y0)

    def over(e, p):
        """Đoạn đường dẫn nằm đè lên hình dài bao nhiêu."""
        if mask is None:
            return np.zeros(np.shape(e))
        at_ = e[..., None] + (p - e)[..., None] * SAMPLES
        u, v = ((at_.real - fit.x) / fit.scale).astype(int), ((at_.imag - fit.y) / fit.scale).astype(int)
        inside = (u >= 0) & (v >= 0) & (u < mask.shape[1]) & (v < mask.shape[0])
        return (inside & mask[np.where(inside, v, 0), np.where(inside, u, 0)]).mean(-1) * np.abs(e - p)

    def poke(e, side):
        """Đoạn kéo ngang lấn vào hình bao nhiêu."""
        if mask is None:
            return 0.0
        row = ((e.imag - fit.y) / fit.scale).astype(int)
        inside = (row >= 0) & (row < len(sides))
        edge = fit.x + sides[np.where(inside, row, 0)] * fit.scale
        return inside * np.maximum(0, np.where(side == 0, e.real - edge[..., 0], edge[..., 1] - e.real))

    def own(e, box, side, p, extra):
        """Phần phạt của riêng 1 chú thích: độ dài, gạch qua hình, quay ngược ra lề, `fault`."""
        back = np.where(side == 0, e.real - p.real, p.real - e.real)
        return np.abs(e - p) + extra + OVER * (over(e, p) + poke(e, side)) + 3 * np.maximum(0, back) + fault(e, box, p)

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

    def breaks(sides, steps) -> int:
        """Số lần 1 khu bị khu khác chen vào giữa, cả 2 lề."""
        out = 0
        for c in (0, 1):
            seq = [items[j].area for j in sorted((j for j in range(n) if sides[j] == c), key=lambda j: steps[j])]
            out += sum(a != b for a, b in zip(seq, seq[1:])) - max(len(set(seq)) - 1, 0)
        return out

    def valid() -> bool:
        """Mọi chú thích đang nằm vừa chỗ trống và không đè nhau."""
        for c in (0, 1):
            ids = sorted((j for j in range(n) if col[j] == c), key=lambda j: at[j])
            if not all(ok[j][c][at[j]] for j in ids) or any(at[b] - at[a] < gap[a][b] for a, b in zip(ids, ids[1:])):
                return False
        return True

    def total():
        """(tổng phạt, va chạm của từng cặp chú thích; đường chéo = lỗi của riêng nó, gấp đôi)."""
        i, p = np.arange(n), ends()
        e, s, box = leads(i, col, at, full, widest())
        m = clash(e[:, None], s[:, None], [v[:, None] for v in box], p[:, None], e, s, box, p)
        np.fill_diagonal(m, 0.0)
        cost = own(e, box, col, p, np.array([v[m] for v, m in zip(fee, tip)])).sum() + m.sum() / 2 + SPLIT * breaks(col, at)
        np.fill_diagonal(m, 2 * fault(e, box, p))
        return cost, m

    def column_cost(i, side, wide):
        """Phạt riêng của i ở mọi bước của 1 lề, nhớ lại vì `spread` hỏi đi hỏi lại."""
        key = i, side, tip[i], full[i], wide[side]
        if key not in known:
            where = np.full(slots, side)
            e, _, box = leads(i, where, np.arange(slots), full[i], wide)
            known[key] = np.where(ok[i][side], own(e, box, where, pts[i][tip[i]], 0.0), np.inf)
        return known[key]

    def spread(ids, side):
        """Độ cao cả cột cho tổng đường dẫn ngắn nhất, giữ thứ tự (quy hoạch động). Không vừa thì None."""
        best, came = None, []
        wide = widest()
        for m, i in enumerate(ids):
            cost = column_cost(i, side, wide)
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
        """Các chỗ i dời tới được mà không đè ai: [(lề, bước)], và phạt chia cắt khu ở từng chỗ."""
        out, cost, sides, steps = [], [], col.copy(), at.astype(float)
        for side in (0, 1):
            near = sorted((j for j in range(n) if j != i and col[j] == side), key=lambda j: at[j])
            for a, b in zip([None, *near], [*near, None]):
                lo = 0 if a is None else at[a] + gap[a][i]
                hi = slots - 1 if b is None else at[b] - gap[i][b]
                here = [(side, k) for k in range(lo, hi + 1) if ok[i][side][k]]
                if here:
                    sides[i], steps[i] = here[0]
                    out += here
                    cost += [SPLIT * breaks(sides, steps)] * len(here)
        return out, cost

    def improve(i, deep: bool) -> bool:
        """Dời i / đổi đầu mũi tên của i tới phương án ít phạt nhất. deep: thử mọi cặp (chỗ, đầu mũi tên)."""
        now = float(around(i, col[[i]], at[[i]], full[[i]], tip[[i]])[0]) + SPLIT * breaks(col, at)
        places, fees = free(i)
        if not places:
            return False
        few = np.arange(len(pts[i])) if deep else tip[[i]]
        sets = [(places, fees, few)]
        if not deep:
            sets.append(([(col[i], at[i])], None, np.arange(len(pts[i]))))
        done = False
        for spots, split, which in sets:
            if split is None:                             # chỉ đổi đầu mũi tên, đứng ở chỗ vừa chọn
                spots, split = [(col[i], at[i])], [SPLIT * breaks(col, at)]
            sk = np.array(spots, int).reshape(-1, 2)
            a, b, c = (v.ravel() for v in np.meshgrid(np.arange(len(sk)), np.arange(len(which)), [1, 0, 2], indexing="ij"))
            cost = around(i, sk[a, 0], sk[a, 1], c, which[b]) + np.array(split)[a]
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

    def needless() -> np.ndarray:
        """Đoạn gạch qua hình của từng chú thích, phần dài hơn mức ngắn nhất có thể."""
        if mask is None:
            return np.zeros(n)
        e, *_ = leads(np.arange(n), col, at, full, widest())
        out = over(e, ends())
        return np.maximum(out - least, 0)

    def nearest(i):
        wide = widest()
        key = i, col[i], at[i], wide[col[i]]
        if key not in closest:
            side = np.full(len(pts[i]), col[i])
            e, _, box = leads(i, side, np.full(len(pts[i]), at[i]), True, wide)
            closest[key] = int(np.argmin(own(e, box, side, pts[i], fee[i])))
        return closest[key]

    known, closest = {}, {}
    least = np.zeros(n)
    for i in range(n if mask is not None else 0):
        sk = np.array([(c, k) for c in (0, 1) for k in np.flatnonzero(ok[i][c])], int).reshape(-1, 2)
        f, *_ = leads(i, sk[:, :1], sk[:, 1:], 0, widest())
        least[i] = over(*np.broadcast_arrays(f, pts[i][None])).min(initial=1e9)
    for i in range(n):                                    # đầu tiên: trỏ vào linh kiện gần lề của nó nhất
        tip[i] = int(np.argmin(pts[i].real * (1 if col[i] == 0 else -1)))
    for _ in range(2):
        for side, ids in enumerate(fit.columns):
            if ids:
                at[ids] = spread(ids, side)
        for i in range(n):
            tip[i] = nearest(i)
    def squeeze(i) -> bool:
        """Chen i vào từng chỗ của 2 lề, các chú thích khác nhích ra nhường (free chỉ biết các chỗ đang trống)."""
        best, start = total()[0], keep()
        found = None
        rest = [sorted((j for j in range(n) if j != i and start[0][j] == c), key=lambda j: start[1][j]) for c in (0, 1)]
        for side in (0, 1):
            for m in range(len(rest[side]) + 1):
                restore(start)
                col[i] = side
                ids = rest[side][:m] + [i] + rest[side][m:]
                lo, hi = (at[ids[m - 1]] if m else 0), (at[ids[m + 1]] if m + 1 < len(ids) else slots - 1)
                at[i] = (lo + hi) // 2
                tip[i] = nearest(i)
                for _ in range(2):                       # đầu mũi tên theo chỗ đứng, rồi dàn lại theo đầu mũi tên mới
                    new = spread(ids, side)
                    if new is None:
                        break
                    at[ids] = new
                    tip[i] = nearest(i)
                else:
                    cost = total()[0]
                    if cost < best - 1e-6:
                        best, found = cost, keep()
        restore(found or start)
        return found is not None

    for _ in range(rounds):
        moved = False
        for i in range(n):
            moved |= improve(i, False)
        best, hits = total()
        waste = needless()
        for i in np.argsort(-hits.sum(1) - OVER * waste, kind="stable"):         # còn vướng: thử kỹ hơn, rồi thử đổi chỗ
            if not hits[i].any() and waste[i] <= 0:
                break
            if improve(i, True):
                moved = True
                best = total()[0]
            for j in range(n) if hits[i].any() or waste[i] > SHORT else ():
                if j == i:
                    continue
                old = keep()
                col[[i, j]], at[[i, j]] = col[[j, i]], at[[j, i]]
                if not valid():
                    restore(old)
                    continue
                tip[i], tip[j] = nearest(i), nearest(j)
                cost = total()[0]
                if best <= cost < best + CROSS:           # suýt soát thì chỉnh lại cả hai rồi mới so
                    improve(i, False), improve(j, False)
                    cost = total()[0]
                if cost < best - 1e-6:
                    best, moved = cost, True
                else:
                    restore(old)
        if rounds > 1:
            waste = needless()
            for i in np.argsort(-waste, kind="stable")[:SQUEEZE]:       # chỉ những cái gạch qua hình dài nhất: phép này chậm
                if waste[i] > SHORT:
                    moved |= squeeze(i)
        respread()
        if not moved:
            break
    e, *_ = leads(np.arange(n), col, at, full, widest())
    return ([Spot(col[i] == 0, float(tops[at[i]]), float(e[i].real)) for i in range(n)], [(float(p.real), float(p.imag)) for p in ends()],
            float(total()[1].sum() / 2 + 2 * OVER * needless().sum()) + SPLIT * breaks(col, at))       # gạch qua hình: đáng thu hình nhỏ lại để tránh
