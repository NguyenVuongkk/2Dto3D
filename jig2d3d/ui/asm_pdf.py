"""Xuất bản vẽ lắp ráp PDF: hình chiếu trục đo đã nổ, mũi tên chỉ vào từng linh kiện (ghi mã bản vẽ),
bảng kích thước – vật liệu – trọng lượng (đơn vị mm). Đầu trang ghi mã hạng mục, kích thước tổng, 2 vật liệu
chính, khối lượng cả bộ, ngày khách đặt đơn và ngày giao hàng (nếu đã điền).

Luôn gọn trong ĐÚNG 1 trang A4 dọc: hình ở trên, bảng ở dưới (choose_page). Chữ cao 3,5 mm khi in; nhiều
linh kiện quá thì thu nhỏ dần chữ, rồi thu nhỏ bảng. Ô và nhãn dài thì xuống dòng, không cắt.

Dựng ảnh offscreen 2 lượt cùng góc nhìn: lượt 1 mỗi linh kiện 1 màu mã số (để biết chỗ nào nhìn thấy được,
đầu mũi tên đặt đúng lên linh kiện đó), lượt 2 là hình đẹp nền trắng có cạnh. Chữ và mũi tên vẽ bằng Qt
nên giữ được tiếng Việt / 中文 và sắc nét khi phóng to.

Chốt đã tách ra có nét đứt mờ dọc trục nối về đúng chỗ lắp (pin_axes), vẽ đè lên hình để không bị tấm che đứt.
Lỗ ren và vị trí bắt ốc giữa các linh kiện khác cũng nối bằng nét đứt đó (core/hole_axes.py), chỉ vẽ phần
không bị linh kiện che.
"""
from __future__ import annotations

import datetime
import math
import re
from dataclasses import dataclass

import numpy as np
from PySide6 import QtCore, QtGui

from ..core.assembly import Assembly, explode_offsets, manual_ranks
from ..core.bom import machined_parts, part_code_of, row_parts, standard_parts
from ..core.hole_axes import hole_axes, visible_spans
from ..core.materials import material_finish_label, material_label
from ..i18n import tr
from . import pdf_style
from .view3d import fmt_mass

RENDER = (2000, 1600)       # khung dựng ảnh mã số linh kiện
QUALITY = 2                 # hình trong PDF nét gấp mấy lần khung trên (~500 dpi trên giấy A4)
EDGE_WIDTH = 2              # bề dày nét cạnh, tính theo khung RENDER
VIEW = (0.9, -1.0, 0.85)    # hướng nhìn trục đo
DEFAULT_EXPLODE = 0.0       # mức tách đặt sẵn mỗi lần mở: chưa phân tách (lắp khít)
PRIORITY_CODE = "KTD"       # linh kiện có chữ này trong tên đứng trước trong bảng
ANCHOR_INSET = 20           # đầu mũi tên cách mép phần nhìn thấy ít nhất chừng này (theo khung RENDER)
ANCHOR_GAP = 140            # 2 đầu mũi tên cố cách nhau ít nhất chừng này (theo khung RENDER)
DPMM = 10                   # đơn vị vẽ trên 1 mm giấy (254 dpi)
CAPS_MM = (3.5, 3.1, 2.7, 2.4, 2.1, 1.8)     # chiều cao chữ (chữ hoa / số) khi in, thử từ to xuống nhỏ
A4 = (210 * DPMM, 297 * DPMM)               # khổ dọc
FRAME = 50                  # khung bản vẽ cách mép giấy
M = 70                      # nội dung cách mép giấy
PAD_X, PAD_Y = 14, 4        # lề trong ô bảng
LEAD = 40                   # đoạn dẫn ngắn nhất giữa cột nhãn và hình
LABEL_W = 360               # nhãn rộng hơn thì xuống dòng
LABEL_K = 0.85              # chữ chú thích linh kiện nhỏ hơn chữ bảng chừng này
SPREAD = 1.5                # khoảng cách 2 nhãn liền nhau, theo chiều cao 1 nhãn (hết chỗ thì co lại)
MIN_PIC_H = 1200            # vùng hình 3D cao ít nhất chừng này, bảng dài hơn thì phải thu nhỏ
MIN_PIC_W = 940             # vùng hình hẹp hơn thì giảm cỡ chữ để cột nhãn bớt rộng
# tiêu đề cột; bảng gọn gộp Dài/Rộng/Cao thành 1 cột (khổ dọc, hoặc bảng đặt bên phải)
COLUMNS = ("STT", "Mã bản vẽ", "Tên linh kiện", "Dài (mm)", "Rộng (mm)", "Cao (mm)", "Vật liệu", "SL/bộ",
           "SL tổng", "Trọng lượng/bộ")
COLUMNS_COMPACT = ("STT", "Mã bản vẽ", "Tên linh kiện", "D × R × C (mm)", "Vật liệu", "SL/bộ", "SL tổng",
                   "Trọng lượng/bộ")
HEAD_COLOR = "#e8ecf0"      # nền dòng tiêu đề bảng
TITLES = ("LINH KIỆN GIA CÔNG", "LINH KIỆN TIÊU CHUẨN", "BẢNG PHỤ")


def pin_axes(asm: Assembly, offsets: list[float]) -> list[tuple[tuple, tuple]]:
    """Đường trục của từng chốt đã tách: (đáy chốt đang ở trên, đáy chốt lúc lắp), toạ độ 3D."""
    out = []
    for p, dz in zip(asm.parts, offsets):
        if p.bn.pos != "CHOT" or dz <= 1e-6:
            continue
        x0, y0, x1, y1 = p.plate.bounds
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        out.append(((x, y, p.z0 + dz), (x, y, p.z0)))
    return out


def _render(asm: Assembly, explode: float, colors: list[str]):
    """Trả về (ảnh RGB cỡ RENDER×QUALITY, bản đồ mã linh kiện cỡ RENDER: 0 = nền, i+1 = linh kiện thứ i,
    vị trí các linh kiện bị che, các đoạn nét đứt (trục chốt, lỗ ren - ốc) trên bản đồ mã)."""
    import pyvista as pv
    meshes = []
    offsets = explode_offsets(asm, explode)
    for p, dz in zip(asm.parts, offsets):
        faces = np.hstack([np.full((len(p.tris), 1), 3), p.tris]).ravel()
        meshes.append(pv.PolyData(p.world_verts() + np.array([0.0, 0.0, dz]), faces))
    pl = pv.Plotter(off_screen=True, window_size=list(RENDER))
    try:
        pl.disable_anti_aliasing()              # màu mã số không được pha trộn
        pl.set_background("black")
        for i, m in enumerate(meshes):
            n = i + 1
            pl.add_mesh(m, color=(n % 256 / 255, n // 256 / 255, 0.0), lighting=False)
        pl.enable_parallel_projection()
        pl.view_vector(VIEW, viewup=(0, 0, 1))
        pl.reset_camera()
        raw = pl.screenshot(return_img=True)
        ids = raw[..., 0].astype(np.int32) + raw[..., 1].astype(np.int32) * 256
        camera = pl.camera_position
        scale = pl.camera.parallel_scale

        def on_image(point) -> tuple[float, float]:
            r = pl.renderer
            r.SetWorldPoint(*point, 1.0)
            r.WorldToDisplay()
            x, y, _ = r.GetDisplayPoint()
            return float(x), float(ids.shape[0] - y)

        # linh kiện bị che hoàn toàn: lấy tâm của nó chiếu lên ảnh
        seen = np.bincount(ids.ravel(), minlength=len(meshes) + 1)
        hidden = {i: on_image(m.center) for i, m in enumerate(meshes) if not seen[i + 1]}
        links = hole_axes(asm, offsets)
        if links:
            links = visible_spans(links, np.concatenate([m.points[m.faces.reshape(-1, 4)[:, 1:]] for m in meshes]),
                                  VIEW)
        axes = [(on_image(a), on_image(b)) for a, b in pin_axes(asm, offsets) + links]
    finally:
        pl.close()

    pl = pv.Plotter(off_screen=True, window_size=[v * QUALITY for v in RENDER])
    try:
        pl.set_background("white")
        outlines: dict[int, tuple] = {}         # lưới dùng chung -> (nét cạnh, chỗ đặt lúc trích)
        for p, m, c, dz in zip(asm.parts, meshes, colors, offsets):
            face = pl.add_mesh(m, color=c, smooth_shading=False, ambient=0.42, diffuse=0.7, specular=0.05)
            face.mapper.SetResolveCoincidentTopologyToPolygonOffset()      # mặt không đè đứt nét cạnh
            at = np.array([p.x0, p.y0, p.z0 + dz])
            if id(p.verts) not in outlines:
                outlines[id(p.verts)] = (m.extract_feature_edges(
                    feature_angle=30, boundary_edges=False, non_manifold_edges=False, manifold_edges=False), at)
                edges = outlines[id(p.verts)][0]
            else:                               # ốc, chốt lặp lại: chép nét cạnh sang chỗ mới
                first, was = outlines[id(p.verts)]
                edges = first.copy()
                edges.points = np.asarray(first.points) + (at - was)
            pl.add_mesh(edges, color="#1a1a1a", line_width=EDGE_WIDTH * QUALITY)
        pl.enable_parallel_projection()
        pl.camera_position = camera
        pl.camera.parallel_scale = scale
        pl.enable_anti_aliasing("ssaa")
        img = np.ascontiguousarray(pl.screenshot(return_img=True)[..., :3])
    finally:
        pl.close()
    return img, ids, hidden, axes


def _pixels_by_part(ids: np.ndarray, n: int) -> list[tuple[np.ndarray, np.ndarray]]:
    """[(ys, xs)] các điểm nhìn thấy của từng linh kiện. Quét ảnh đúng 1 lượt (quét riêng cho mỗi linh kiện thì
    bộ vài chục chi tiết mất phần lớn thời gian xuất PDF ở đây)."""
    ys, xs = np.nonzero(ids)
    labels = ids[ys, xs]
    keep = labels <= n
    ys, xs, labels = ys[keep], xs[keep], labels[keep].astype(np.uint16)
    order = np.argsort(labels, kind="stable")           # giữ thứ tự dòng -> cột trong từng linh kiện
    ys, xs = ys[order], xs[order]
    ends = np.cumsum(np.bincount(labels, minlength=n + 1))
    return [(ys[a:b], xs[a:b]) for a, b in zip(ends[:n], ends[1:n + 1])]


def anchor_points(ids: np.ndarray, n: int, hidden: dict) -> list[tuple[float, float]]:
    """Điểm đặt đầu mũi tên của từng linh kiện: điểm NHÌN THẤY ĐƯỢC gần trọng tâm phần nhìn thấy nhất,
    lùi vào cách mép ANCHOR_INSET (phần hẹp hơn thì lấy chỗ sâu nhất) để không nhầm sang linh kiện che nó."""
    out = []
    for i, c in enumerate(_candidates(ids, n)):
        if c is None:
            out.append(hidden.get(i, (ids.shape[1] / 2, ids.shape[0] / 2)))
            continue
        xs, ys, cx, cy, _ = c
        k = np.argmin((xs - cx) ** 2 + (ys - cy) ** 2)
        out.append((float(xs[k]), float(ys[k])))
    return out


def _candidates(ids: np.ndarray, n: int, keep: int = 600):
    """Từng linh kiện: (xs, ys, cx, cy, r) – các điểm có thể đặt đầu mũi tên (đã lùi vào cách mép ANCHOR_INSET,
    lấy thưa tối đa keep điểm), trọng tâm phần nhìn thấy và bán kính cỡ của nó; không nhìn thấy thì None."""
    out = []
    for i, (ys, xs) in enumerate(_pixels_by_part(ids, n)):
        if not len(xs):
            out.append(None)
            continue
        cx, cy = xs.mean(), ys.mean()
        r = max(np.sqrt(len(xs) / np.pi), 1.0)
        left, top = xs.min(), ys.min()
        inner = np.pad(ids[top:ys.max() + 1, left:xs.max() + 1] == i + 1, 1)
        for _ in range(ANCHOR_INSET):                    # gọt dần mép phần nhìn thấy
            e = (inner[1:-1, 1:-1] & inner[:-2, 1:-1] & inner[2:, 1:-1]
                 & inner[1:-1, :-2] & inner[1:-1, 2:])
            if not e.any():
                break
            inner = np.pad(e, 1)
        ys, xs = np.nonzero(inner)
        ys, xs = ys + top - 1, xs + left - 1
        k = np.argmin((xs - cx) ** 2 + (ys - cy) ** 2)  # luôn giữ điểm gần trọng tâm nhất
        pick = np.unique(np.r_[np.linspace(0, len(xs) - 1, min(keep, len(xs))).astype(int), k])
        out.append((xs[pick].astype(float), ys[pick].astype(float), cx, cy, r))
    return out


def spread_anchors(ids: np.ndarray, n: int, groups: list[list[int]], hidden: dict,
                   gap: float = ANCHOR_GAP) -> list[tuple[float, float]]:
    """Đầu mũi tên của từng nhóm nhãn (groups: chỉ số các linh kiện cùng 1 nhãn) – vẫn ưu tiên gần trọng tâm
    phần nhìn thấy, nhưng dời đi (trong linh kiện đó, hoặc sang linh kiện khác cùng nhóm) cho cách các đầu
    mũi tên khác ít nhất gap điểm ảnh khung RENDER khi được."""
    cand = _candidates(ids, n)
    default = []
    for i, c in enumerate(cand):
        if c is None:
            default.append(hidden.get(i, (ids.shape[1] / 2, ids.shape[0] / 2)))
        else:
            k = np.argmin((c[0] - c[2]) ** 2 + (c[1] - c[3]) ** 2)
            default.append((float(c[0][k]), float(c[1][k])))
    opts = []                                             # mỗi nhóm: (xs, ys, phạt xa trọng tâm)
    for g in groups:
        seen = [cand[i] for i in g if cand[i] is not None]
        if not seen:
            opts.append(None)
            continue
        opts.append((np.concatenate([c[0] for c in seen]), np.concatenate([c[1] for c in seen]),
                     np.concatenate([np.hypot(c[0] - c[2], c[1] - c[3]) / c[4] for c in seen])))
    pts = [default[next((i for i in g if cand[i] is not None), g[0])] for g in groups]
    for _ in range(4):
        moved = False
        for k, o in enumerate(opts):
            if o is None or len(pts) < 2:
                continue
            others = np.array([p for j, p in enumerate(pts) if j != k])
            xs, ys, far = o
            d = np.sqrt(((xs[:, None] - others[None, :, 0]) ** 2
                         + (ys[:, None] - others[None, :, 1]) ** 2).min(axis=1))
            score = np.minimum(d, gap) / gap - 0.25 * far
            best = int(np.argmax(score))
            cur = (pts[k][0] - xs) ** 2 + (pts[k][1] - ys) ** 2
            if score[best] > score[int(np.argmin(cur))] + 1e-9:
                pts[k] = (float(xs[best]), float(ys[best]))
                moved = True
        if not moved:
            break
    return pts


def _spread(desired: list[float], top: float, bottom: float, gap: float) -> list[float]:
    """y các nhãn theo thứ tự đã chọn: gần y mong muốn nhất, cách nhau ít nhất gap, nằm trong top..bottom."""
    gap = min(gap, (bottom - top) / max(len(desired) - 1, 1))
    ys: list[float] = []
    for d in desired:
        ys.append(max(d, ys[-1] + gap if ys else top))
    limit = bottom
    for k in range(len(ys) - 1, -1, -1):          # đẩy ngược lên nếu tràn đáy
        ys[k] = min(ys[k], limit)
        limit = ys[k] - gap
    return ys


def _cross(a, b, c, d) -> bool:
    """Đoạn ab và cd cắt nhau (không tính chạm đầu mút)."""
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def layout_right(anchors, top: float, bottom: float, row_h: float, elbow: float) -> list[float]:
    """Tất cả nhãn ở 1 cột bên phải: y của từng nhãn (theo thứ tự anchors).

    Đường dẫn đi từ (elbow, y nhãn) tới đầu mũi tên. Bắt đầu xếp theo chiều cao linh kiện, rồi thử đổi chỗ
    từng cặp nhãn gần nhau, giữ cách nào ít đường dẫn cắt nhau nhất (hoà thì lấy tổng đường dẫn ngắn hơn)."""
    n = len(anchors)
    if not n:
        return []

    gap = row_h * SPREAD                           # còn chỗ thì giãn nhãn ra cho dễ đọc

    def cost(order):
        want = [anchors[i][1] for i in order]
        span = gap * (n - 1)                        # cả cột nhãn đặt quanh giữa các linh kiện, không dồn 1 phía
        first = min(max(sum(want) / n - span / 2, top), max(bottom - span, top))
        ys = _spread([max(w, first + k * gap * 0.5) for k, w in enumerate(want)], top, bottom, gap)
        seg = [((elbow, y), anchors[i]) for i, y in zip(order, ys)]
        hits = sum(_cross(*seg[a], *seg[b]) for a in range(n) for b in range(a + 1, n))
        length = sum(math.hypot(e[0] - t[0], e[1] - t[1]) for e, t in seg)
        return (hits, length), ys

    order = sorted(range(n), key=lambda i: (anchors[i][1], -anchors[i][0]))
    best, ys = cost(order)
    better = True
    while better:
        better = False
        for a in range(n - 1):
            for b in range(a + 1, min(a + 4, n)):
                trial = order[:]
                trial[a], trial[b] = trial[b], trial[a]
                c, t_ys = cost(trial)
                if c < best:
                    order, best, ys, better = trial, c, t_ys, True
    out = [0.0] * n
    for i, y in zip(order, ys):
        out[i] = y
    return out


def drawing_code(p) -> str:
    """Mã bản vẽ = tên block bỏ phần đuôi vị trí lắp và khoảng cách."""
    return part_code_of(p)


def natural(text: str) -> list:
    """Khoá so sánh chữ lẫn số: '-2' đứng trước '-10', không phân biệt hoa/thường."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", text.casefold())]


def is_priority(p) -> bool:
    return PRIORITY_CODE.casefold() in p.block.casefold()


def default_key(p) -> tuple:
    """Thứ tự mặc định của bảng: mã KTD trước (theo số), rồi tới các linh kiện còn lại."""
    return (not is_priority(p), natural(drawing_code(p)), natural(p.block), natural(p.alias))


def part_code(p) -> str:
    """Chữ ghi ở chú thích trên hình: tên thay thế người dùng đặt; không có thì mã bản vẽ."""
    return p.alias or drawing_code(p)


def _mm(v: float) -> str:
    return f"{round(float(v), 2):g}"


def group_key(p) -> tuple:
    """Khoá gộp linh kiện giống nhau (cùng mã, tên, hình, vật liệu), không kể chiều cao lắp hay góc xoay."""
    return (drawing_code(p).casefold(), p.alias, _mm(p.T), p.material, round(p.plate.area), round(p.mass_g))


def part_cells(p) -> tuple:
    """(mã, tên, dài, rộng, dày, vật liệu) ghi vào bảng BOM."""
    x0, y0, x1, y1 = p.plate.bounds
    return drawing_code(p), p.alias, _mm(x1 - x0), _mm(y1 - y0), _mm(p.T), p.material


def label_groups(asm: Assembly, hidden: dict) -> list[tuple[int, int]]:
    """[(chỉ số linh kiện đại diện, số lượng)] – mỗi nhóm giống nhau chỉ chú thích 1 lần.
    Đại diện ưu tiên linh kiện nhìn thấy được (không bị che)."""
    groups: dict[tuple, list[int]] = {}
    for i, p in enumerate(asm.parts):
        groups.setdefault(group_key(p), []).append(i)
    out = []
    for idx in groups.values():
        rep = next((i for i in idx if i not in hidden), idx[0])
        out.append((rep, len(idx)))
    return out


def total_mass_text(parts) -> str:
    """Khối lượng cả bộ; có linh kiện để trống vật liệu thì ghi '≥' (phần đó chưa được cộng)."""
    text = fmt_mass(sum(p.mass_g for p in parts))
    return "≥ " + text if text and any(not p.material for p in parts) else text


def project_codes(parts) -> list[str]:
    """Các mã hạng mục 'KTDxxxxxx' có trong bộ, mã có nhiều mã bản vẽ nhất đứng đầu (linh kiện dùng chung lấy từ
    hạng mục khác không lấn át); bằng nhau thì theo tấm BASE, rồi theo số chi tiết."""
    codes: dict[str, set] = {}
    count: dict[str, int] = {}
    base = set()
    for p in parts:
        code = drawing_code(p)
        m = re.search(PRIORITY_CODE + r"[-_ ]?(\d+)", code, re.IGNORECASE)
        if not m:
            continue
        key = PRIORITY_CODE + m[1]
        codes.setdefault(key, set()).add(code.casefold())
        count[key] = count.get(key, 0) + 1
        if p.bn.pos == "BASE":
            base.add(key)
    return sorted(codes, key=lambda k: (len(codes[k]), k in base, count[k]), reverse=True)


def project_code(parts) -> str:
    """Mã hạng mục tự lấy khi người dùng không ghi (Assembly.item_code). Không có mã KTD nào thì ''."""
    return next(iter(project_codes(parts)), "")


def material_share(parts) -> str:
    """2 vật liệu nặng nhất: 'A (x%) + B (100-x%)'; vật liệu khác không tính, linh kiện để trống bỏ qua."""
    mass: dict[str, float] = {}
    for p in parts:
        if p.material and p.mass_g > 0:
            mass[p.material] = mass.get(p.material, 0.0) + p.mass_g
    if not mass:
        return "—"
    top = sorted(mass, key=lambda m: -mass[m])
    if len(top) == 1:
        return f"{material_label(top[0])} (100%)"
    first = min(99, round(100 * mass[top[0]] / sum(mass.values())))
    return f"{material_label(top[0])} ({first}%) + {material_label(top[1])} ({100 - first}%)"


def heading_text(asm: Assembly, title: str) -> tuple[str, list[str]]:
    """(tiêu đề trang, các mục của dòng thông tin chung)."""
    code = asm.item_code or project_code(asm.parts)
    head = tr("BẢN VẼ LẮP GHÉP VÀ BOM HẠNG MỤC {code}", code=code or title)
    x, y, z = (f"{round(v, 2):g}" for v in asm.size)
    kg = f"{sum(p.mass_g for p in asm.parts) / 1000:.3f} kg"
    if any(not p.material for p in asm.parts):
        kg = "≥ " + kg                  # phần để trống vật liệu chưa được cộng
    return head, [tr("Kích thước tổng: {x} × {y} × {z} mm (dài × rộng × cao)", x=x, y=y, z=z),
                  tr("Vật liệu: {m}", m=material_share(asm.parts)), tr("Trọng lượng: {m}", m=kg),
                  tr("Số bộ sản xuất: {n}", n=asm.sets)]


def date_text(iso: str) -> str:
    """'2026-12-13' -> '13/12/2026'."""
    return datetime.date.fromisoformat(iso).strftime("%d/%m/%Y")


def order_info(asm: Assembly) -> list[str]:
    """Các mục thông tin đơn hàng ở đầu trang; ngày nào chưa điền thì không in."""
    out = []
    if asm.ordered:
        out.append(tr("Ngày khách đặt đơn: {d}", d=date_text(asm.ordered)))
    if asm.delivery:
        out.append(tr("Ngày giao hàng: {d}", d=date_text(asm.delivery)))
    return out


def label_lines(fm: QtGui.QFontMetricsF, p, qty: int) -> tuple[list[str], list[str]]:
    """Chú thích 1 linh kiện: (dòng trên đường dẫn = mã bản vẽ, dòng dưới = tên linh kiện nếu đã đặt);
    số lượng ghi sau tên, chưa có tên thì sau mã."""
    times = f" (×{qty})" if qty > 1 else ""
    if not p.alias:
        return wrap_text(fm, drawing_code(p) + times, LABEL_W), []
    return wrap_text(fm, drawing_code(p), LABEL_W), wrap_text(fm, p.alias + times, LABEL_W)


def table_order(asm: Assembly, parts: list) -> list:
    """Thứ tự trong bảng BOM: theo bảng trên màn hình nếu đã có; không thì theo thứ tự người dùng đã xếp, phần
    chưa xếp theo default_key."""
    rank = {id(p): i for i, p in enumerate(asm.order)} or manual_ranks(asm)
    return sorted(sorted(parts, key=default_key), key=lambda p: rank.get(id(p), math.inf))


def bom_rows(asm: Assembly, parts: list | None = None) -> list[list[str]]:
    """Dòng bảng thông số theo COLUMNS (mặc định: bảng linh kiện gia công); linh kiện giống nhau (mã, tên,
    kích thước, vật liệu) gộp lại, trọng lượng là của 1 bộ."""
    if parts is None:
        parts = machined_parts(asm)
    groups: dict[tuple, list] = {}
    for p in table_order(asm, parts):
        groups.setdefault(group_key(p), []).append(p)
    rows = []
    for n, same in enumerate(groups.values(), start=1):
        code, name, x, y, z, material = part_cells(same[0])
        rows.append([str(n), code, name, x, y, z, material_finish_label(material), str(len(same)),
                     str(len(same) * asm.sets), fmt_mass(sum(p.mass_g for p in same))])
    return rows


def extra_rows(asm: Assembly) -> list[list[str]]:
    """Dòng bảng phụ theo COLUMNS: chỉ có tổng số lượng (ô 'SL/bộ' để trống, khi vẽ gộp với 'SL tổng'),
    trọng lượng là của cả số lượng."""
    rows = []
    for row in asm.extra:
        parts = row_parts(asm, row)
        if row.block and not parts:            # linh kiện đã bỏ tích
            continue
        n = str(len(rows) + 1)
        if parts:
            p = parts[0]
            code, name, x, y, z, material = part_cells(p)
            rows.append([n, code, name, x, y, z, material_finish_label(material), "", str(row.qty),
                         fmt_mass(p.mass_g * row.qty)])
        else:
            rows.append([n, row.code, row.alias, "", "", "",
                         material_finish_label(row.material), "", str(row.qty), ""])
    return rows


@dataclass
class Section:
    """1 bảng con: tiêu đề, các dòng và có gộp 2 cột số lượng thành 'Tổng số lượng' hay không."""
    title: str
    rows: list[list[str]]
    merge_qty: bool = False


def bom_sections(asm: Assembly) -> list[Section]:
    """Các bảng in ra PDF, bảng nào trống thì bỏ. Chỉ có bảng gia công thì không ghi tiêu đề bảng (đỡ tốn chỗ)."""
    out = [Section(TITLES[0], bom_rows(asm)),
           Section(TITLES[1], bom_rows(asm, standard_parts(asm))),
           Section(TITLES[2], extra_rows(asm), merge_qty=True)]
    out = [s for s in out if s.rows]
    if len(out) == 1 and out[0].title == TITLES[0]:
        out[0].title = ""
    return out


def as_sections(rows) -> list[Section]:
    """Nhận danh sách Section, hoặc danh sách dòng (1 bảng không tiêu đề)."""
    return rows if rows and isinstance(rows[0], Section) else [Section("", rows)]


_TOKEN = re.compile("[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]"                     # chữ Hán: ngắt đâu cũng được
                    "|[^\\s\\-_/\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]*[\\s\\-_/]"
                    "|[^\\s\\-_/\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]+")


def wrap_text(fm: QtGui.QFontMetricsF, text: str, width: float) -> list[str]:
    """Ngắt `text` thành các dòng vừa `width` (ở dấu cách, - _ / hoặc giữa 2 chữ Hán; một từ dài hơn cả
    dòng thì ngắt giữa từ). Không bao giờ bỏ chữ."""
    lines, cur = [], ""
    for tok in _TOKEN.findall(text):
        if cur and fm.horizontalAdvance((cur + tok).rstrip()) > width:
            lines.append(cur.rstrip())
            cur = ""
        cur += tok
        while len(cur) > 1 and fm.horizontalAdvance(cur.rstrip()) > width:
            n = len(cur) - 1
            while n > 1 and fm.horizontalAdvance(cur[:n]) > width:
                n -= 1
            lines.append(cur[:n])
            cur = cur[n:]
    if cur.rstrip() or not lines:
        lines.append(cur.rstrip())
    return lines


def text_px(device, cap_mm: float = CAPS_MM[0]) -> int:
    """Cỡ chữ (đơn vị vẽ) để chữ hoa / số cao đúng cap_mm khi in."""
    f = QtGui.QFont("Segoe UI")
    f.setPixelSize(1000)
    return math.ceil(cap_mm * DPMM * 1000 / QtGui.QFontMetricsF(f, device).capHeight())


def _font(px: int, bold: bool = False) -> QtGui.QFont:
    f = QtGui.QFont("Segoe UI")
    f.setPixelSize(px)
    f.setBold(bold)
    return f


def compact_rows(rows):
    """Gộp 3 cột kích thước của bom_rows thành 'D × R × C' (nhận cả danh sách Section)."""
    if rows and isinstance(rows[0], Section):
        return [Section(s.title, compact_rows(s.rows), s.merge_qty) for s in rows]
    return [[r[0], r[1], r[2], f"{r[3]} × {r[4]} × {r[5]}" if r[3] else "", *r[6:]] for r in rows]


@dataclass
class Table:
    """Bảng đã tính bố cục. spans[r][c] = số cột ô thứ c của dòng r chiếm; heads[r] = các dòng tiêu đề phải
    in lại khi dòng r sang trang mới."""
    widths: list[float]
    cells: list[list[list[str]]]     # [dòng][ô] -> các dòng chữ
    heights: list[float]
    spans: list[list[int]]
    bold: list[bool]

    @property
    def width(self) -> float:
        return sum(self.widths)

    @property
    def height(self) -> float:
        return sum(self.heights)


def layout_table(device, px: int, header, rows, max_w: float) -> Table | None:
    """Cột rộng vừa đủ chữ; quá `max_w` thì bóp dần cột rộng nhất (chữ xuống dòng). Không nổi -> None.
    rows: danh sách dòng, hoặc danh sách Section (các bảng con dùng chung độ rộng cột)."""
    q = len(header) - 3                          # cột 'SL/bộ'; 'SL tổng' ngay sau nó
    lines, kinds = [], []                        # kinds: (loại dòng, gộp 2 cột số lượng?, số thứ tự bảng con)
    for k, sec in enumerate(as_sections(rows)):
        if sec.title:
            lines.append([tr(sec.title)])
            kinds.append(("title", False, k))
        head = [tr(h) for h in header]
        if sec.merge_qty:
            head[q:q + 2] = [tr("Tổng số lượng"), ""]
            head[-1] = tr("Trọng lượng")
        lines.append(head)
        kinds.append(("head", sec.merge_qty, k))
        for row in sec.rows:
            lines.append(row)
            kinds.append(("row", sec.merge_qty, k))

    fms = [QtGui.QFontMetricsF(_font(px, b), device) for b in (False, True)]
    want, soft, least = [], [], []     # soft: đủ cho các dòng linh kiện không phải ngắt
    for c in range(len(header)):
        w = m = 0.0
        own = 0.0
        for row, (kind, merged, _) in zip(lines, kinds):
            if kind == "title" or (merged and c in (q, q + 1)):
                continue
            fm = fms[kind == "head"]
            w = max(w, fm.horizontalAdvance(row[c]))
            if kind == "row":
                own = max(own, fm.horizontalAdvance(row[c]))
            m = max([m] + [fm.horizontalAdvance(t.rstrip()) for t in _TOKEN.findall(row[c])])
        want.append(math.ceil(w) + 2 * PAD_X + 2)
        least.append(math.ceil(min(m, w)) + 2 * PAD_X + 2)
        soft.append(max(least[-1], math.ceil(own) + 2 * PAD_X + 2))
    # ô gộp 'Tổng số lượng' phải đủ chỗ cho số dài nhất của nó
    for row, (kind, merged, _) in zip(lines, kinds):
        if merged and kind != "title":
            text = row[q] if kind == "head" else row[q + 1]
            short = math.ceil(fms[kind == "head"].horizontalAdvance(text)) + 2 * PAD_X + 2
            for widths in (want, soft, least):
                widths[q + 1] = max(widths[q + 1], short - widths[q])
    for floor in (soft, least):              # ngắt tiêu đề trước, dòng linh kiện sau cùng
        while sum(want) > max_w:
            c = max(range(len(want)), key=lambda i: want[i] - floor[i])
            if want[c] <= floor[c]:
                break
            want[c] = max(floor[c], want[c] - 10)
    if sum(want) > max_w:
        return None

    cells, heights, spans, bold = [], [], [], []
    for row, (kind, merged, _) in zip(lines, kinds):
        if kind == "title":
            texts, span = row, [len(header)]
        elif merged:
            qty = row[q] if kind == "head" else row[q + 1]
            texts = [*row[:q], qty, *row[q + 2:]]
            span = [1] * q + [2] + [1] * (len(header) - q - 2)
        else:
            texts, span = row, [1] * len(header)
        fm = fms[kind != "row"]
        wrapped, c = [], 0
        for text, n in zip(texts, span):
            wrapped.append(wrap_text(fm, text, sum(want[c:c + n]) - 2 * PAD_X))
            c += n
        cells.append(wrapped)
        spans.append(span)
        bold.append(kind != "row")
        heights.append(max(len(x) for x in wrapped) * math.ceil(fm.lineSpacing()) + 2 * PAD_Y)
    return Table(want, cells, heights, spans, bold)


def best_table(device, px: int, rows, max_w: float) -> Table | None:
    """Bảng đủ cột nếu vừa mà không tốn chiều cao hơn bảng gọn; không thì bảng gọn (ít dòng phải ngắt)."""
    full = layout_table(device, px, COLUMNS, rows, max_w)
    compact = layout_table(device, px, COLUMNS_COMPACT, compact_rows(rows), max_w)
    if full is None or (compact is not None and compact.height < full.height):
        return compact
    return full


@dataclass
class Page:
    """Bố cục trang A4 dọc: tiêu đề ở trên, hình ở giữa, bảng ở dưới."""
    px: int                      # cỡ chữ
    size: tuple[int, int]
    area: QtCore.QRectF          # vùng đặt hình 3D
    right: float                 # mép phải của vùng hình + nhãn
    head: list[tuple[int, bool, list[str]]]      # tiêu đề: (cỡ chữ, đậm, các dòng)
    table: Table
    table_scale: float           # < 1: bảng phải thu nhỏ thêm cho vừa trang
    scale: float                 # hệ số phóng hình
    fits: bool                   # nhãn mỗi bên đủ chỗ, hình đủ rộng
    qr: str = ""                 # nội dung khắc QR, in 1 dòng ngay trên bảng ('' = không in)


def plan_page(device, px: int, pic: tuple[int, int], rows, heading, labels: tuple[float, float, float, int],
              table_scale: float = 1.0) -> Page | None:
    """Tính 1 phương án. pic: cỡ ảnh đã cắt; heading: (tiêu đề, các mục thông tin chung, các mục đơn hàng);
    labels: (rộng cột trái, rộng cột phải, cao 1 nhãn, số nhãn nhiều nhất 1 bên).
    None = bảng không đặt vừa hoặc không còn đủ chỗ cho hình."""
    W, H = A4
    right = W - M
    table = best_table(device, px, rows, (W - 2 * M) / table_scale)
    if table is None:
        return None
    bottom = H - M - table.height * table_scale - 30
    qr = heading[3] if len(heading) > 3 and heading[3] else ""
    if qr:                                       # dòng 'Nội dung QR' nằm ngay trên bảng
        bottom -= math.ceil(QtGui.QFontMetricsF(_font(px, True), device).lineSpacing()) + 10
    head, top = [], float(M)
    groups = [([heading[0]], round(px * 1.3), True), (heading[1], px, False), (heading[2], px, True)]
    for segments, size, bold in groups:
        fm = QtGui.QFontMetricsF(_font(size, bold), device)
        parts: list[str] = []
        for seg in segments:            # các mục nằm chung dòng nếu vừa, không thì xuống dòng cả mục
            joined = f"{parts[-1]}      {seg}" if parts else seg
            if parts and fm.horizontalAdvance(joined) <= right - M:
                parts[-1] = joined
            else:
                parts += wrap_text(fm, seg, right - M)
        head.append((size, bold, parts))
        top += len(parts) * math.ceil(fm.lineSpacing())
    top += 20
    left_w, right_w, label_h, n_side = labels
    lead_l = left_w + LEAD if left_w else 0          # không có cột nhãn trái: hình sát lề trái
    area = QtCore.QRectF(M + lead_l, top, right - M - lead_l - right_w - LEAD, bottom - top)
    if area.width() < 200 or area.height() < MIN_PIC_H:
        return None
    scale = min(area.width() / pic[0], area.height() / pic[1])
    fits = n_side * label_h <= area.height() and area.width() >= MIN_PIC_W
    return Page(px, A4, area, right, head, table, table_scale, scale, fits, qr)


def choose_page(device, pic, rows, heading, measure) -> Page:
    """Trang A4 dọc duy nhất: lấy cỡ chữ to nhất mà bảng, nhãn và hình cùng vừa; hết cỡ chữ thì thu nhỏ
    bảng. measure(px) -> labels của plan_page ở cỡ chữ đó."""
    for cap in CAPS_MM:
        px = text_px(device, cap)
        labels = measure(px)
        page = plan_page(device, px, pic, rows, heading, labels)
        if page is not None and page.fits:
            return page
    k = 1.0
    while page is None and k > 0.05:
        k *= 0.92
        page = plan_page(device, px, pic, rows, heading, labels, k)
    if page is None:
        raise ValueError(tr("Quá nhiều linh kiện, không xếp vừa 1 trang A4."))
    return page


def _draw_table(pt: QtGui.QPainter, table: Table, px: int, left: float, top: float, mono: bool = True):
    black = QtGui.QColor("#111111")
    shade = QtGui.QColor(pdf_style.gray(HEAD_COLOR) if mono else HEAD_COLOR)
    y = top
    for r in range(len(table.cells)):
        bold = table.bold[r]
        h = table.heights[r]
        if bold:
            pt.fillRect(QtCore.QRectF(left, y, table.width, h), shade)
        pt.setFont(_font(px, bold))
        x, c = left, 0
        for parts, n in zip(table.cells[r], table.spans[r]):
            w = sum(table.widths[c:c + n])
            c += n
            cell = QtCore.QRectF(x, y, w, h)
            pt.setPen(QtGui.QPen(black, 2))
            pt.drawRect(cell)
            pt.drawText(cell, QtCore.Qt.AlignCenter, "\n".join(parts))
            x += w
        y += h


def export_assembly_pdf(asm: Assembly, path: str, title: str, colors: list[str],
                        explode: float = DEFAULT_EXPLODE, mono: bool = True):
    """Ghi bản vẽ lắp ráp ra PDF 1 trang A4 dọc. colors: màu từng linh kiện theo thứ tự asm.parts;
    explode: mức tách 0..1 người dùng đã chọn; mono: đen trắng, màu linh kiện đổi thành xám cùng độ sáng."""
    if mono:
        colors = [pdf_style.gray(c, pdf_style.DARKEST) for c in colors]
    asm = asm.only_shown()                      # linh kiện bỏ tích không vào bản vẽ
    if not asm.parts:
        raise ValueError(tr("Không có gì để xuất."))
    img, ids, hidden, axes = _render(asm, explode, colors)
    lbl = label_groups(asm, hidden)                       # mỗi nhóm giống nhau chỉ 1 nhãn, kèm số lượng
    members: dict[tuple, list[int]] = {}
    for i, p in enumerate(asm.parts):
        members.setdefault(group_key(p), []).append(i)
    anchors = spread_anchors(ids, len(asm.parts),         # đầu mũi tên không chụm vào nhau
                             [members[group_key(asm.parts[i])] for i, _ in lbl], hidden)

    # cắt bỏ viền trắng quanh hình
    ys, xs = np.nonzero(ids)
    pad = 10
    ends = [pt_ for axis in axes for pt_ in axis]              # đầu nét đứt cũng phải nằm trong hình
    xs = np.concatenate([xs, [x for x, _ in ends]])
    ys = np.concatenate([ys, [y for _, y in ends]])
    x0, y0 = max(int(xs.min()) - pad, 0), max(int(ys.min()) - pad, 0)
    x1, y1 = min(int(xs.max()) + pad, ids.shape[1]), min(int(ys.max()) + pad, ids.shape[0])
    zoom = img.shape[1] / ids.shape[1]          # ảnh đẹp lớn hơn ảnh mã số bấy nhiêu lần
    crop = np.ascontiguousarray(img[round(y0 * zoom):round(y1 * zoom), round(x0 * zoom):round(x1 * zoom)])
    ch, cw = crop.shape[:2]
    qimg = QtGui.QImage(crop.data, cw, ch, 3 * cw, QtGui.QImage.Format_RGB888).copy()
    if mono:
        qimg = qimg.convertToFormat(QtGui.QImage.Format_Grayscale8)      # không còn chút màu nào, file cũng nhẹ hơn

    pdf = QtGui.QPdfWriter(path)
    pdf.setPageSize(QtGui.QPageSize(QtGui.QPageSize.A4))
    pdf.setPageMargins(QtCore.QMarginsF(0, 0, 0, 0))
    pdf.setResolution(25 * DPMM + 4)            # 254 dpi: 10 đơn vị = 1 mm
    pdf.setTitle(title)

    pdf.setPageOrientation(QtGui.QPageLayout.Portrait)
    # mọi nhãn dồn về 1 cột bên phải hình (layout_right xếp thứ tự cho đường dẫn ít cắt nhau)
    def labels_at(px: int):
        """(font metrics, chữ từng nhãn, độ rộng cột nhãn, số dòng nhiều nhất trên / dưới đường dẫn, cao 1 nhãn)."""
        fm = QtGui.QFontMetricsF(_font(round(px * LABEL_K), True), pdf)
        texts = [label_lines(fm, asm.parts[i], qty) for i, qty in lbl]
        width = max((fm.horizontalAdvance(t) for t2 in texts for half_ in t2 for t in half_), default=0) + 12
        n_above, n_below = (max(len(t[k]) for t in texts) for k in (0, 1))
        label_h = (n_above + n_below + 0.4) * fm.lineSpacing() + 12          # chừa khe giữa 2 nhãn
        return fm, texts, width, n_above, n_below, label_h

    def measure(px: int):
        _, _, width, _, _, label_h = labels_at(px)
        return 0, width, label_h, len(anchors)

    heading = (*heading_text(asm, title), order_info(asm), asm.qr)
    page = choose_page(pdf, (cw, ch), bom_sections(asm), heading, measure)
    px = page.px
    fm, texts, width, n_above, n_below, label_h = labels_at(px)
    line_h = fm.lineSpacing()
    W, H = page.size

    pt = QtGui.QPainter()
    if not pt.begin(pdf):
        raise OSError(tr("Không ghi được {fn}: file đang mở ở chương trình khác? Đóng lại rồi xuất lại.",
                         fn=path))
    try:
        pt.setRenderHint(QtGui.QPainter.LosslessImageRendering)      # không nén JPEG làm nhoè nét
        black = QtGui.QColor("#111111")

        def frame():
            pt.setPen(QtGui.QPen(black, 4))
            pt.drawRect(QtCore.QRectF(FRAME, FRAME, W - 2 * FRAME, H - 2 * FRAME))

        frame()
        y = M
        for size, bold, parts in page.head:
            f = _font(size, bold)
            pt.setFont(f)
            h = math.ceil(QtGui.QFontMetricsF(f, pdf).lineSpacing())
            for t in parts:
                pt.drawText(QtCore.QRectF(M, y, page.right - M, h), QtCore.Qt.AlignCenter, t)
                y += h

        area, k = page.area, page.scale
        pic = QtCore.QRectF(area.center().x() - cw * k / 2, area.center().y() - ch * k / 2, cw * k, ch * k)
        pt.drawImage(pic, qimg)

        def on_page(x, y) -> tuple[float, float]:
            return pic.left() + (x - x0) * zoom * k, pic.top() + (y - y0) * zoom * k

        if axes:
            pen = QtGui.QPen(QtGui.QColor(70, 70, 70, 150), 3, QtCore.Qt.CustomDashLine, QtCore.Qt.FlatCap)
            pen.setDashPattern([6, 4])                         # tính theo bề dày nét: gạch 1,8 mm, hở 1,2 mm
            pt.setPen(pen)
            for a, b in axes:
                pt.drawLine(QtCore.QPointF(*on_page(*a)), QtCore.QPointF(*on_page(*b)))

        pts = [on_page(x, y) for x, y in anchors]
        elbow = page.right - width - 20
        places = layout_right(pts, area.top() + n_above * line_h + 10,
                              area.bottom() - n_below * line_h - 6, label_h, elbow)
        pt.setFont(_font(round(px * LABEL_K), True))
        for (above, below), (ax, ay), ly in zip(texts, pts, places):
            tw = max(fm.horizontalAdvance(t) for t in above + below)
            tx = page.right - 4 - tw
            pt.setPen(QtGui.QPen(black, 3))
            # mã bản vẽ nằm trên đường dẫn, tên linh kiện nằm dưới, đều canh giữa
            y_top = ly - 10 - fm.descent() - (len(above) - 1) * line_h
            y_bottom = ly + 6 + fm.ascent()
            for lines, y0_ in ((above, y_top), (below, y_bottom)):
                for j, t in enumerate(lines):
                    pt.drawText(QtCore.QPointF(tx + (tw - fm.horizontalAdvance(t)) / 2, y0_ + j * line_h), t)
            start = tx + tw
            pt.drawPolyline([QtCore.QPointF(start, ly), QtCore.QPointF(elbow, ly), QtCore.QPointF(ax, ay)])
            _arrow_head(pt, (elbow, ly), (ax, ay), black)

        k = page.table_scale
        if page.qr:
            f = _font(px, True)
            pt.setFont(f)
            pt.setPen(QtGui.QPen(black, 3))
            qh = math.ceil(QtGui.QFontMetricsF(f, pdf).lineSpacing())
            qy = H - M - page.table.height * k - qh - 8
            pt.drawText(QtCore.QRectF(M, qy, page.right - M, qh), QtCore.Qt.AlignCenter,
                        tr("Nội dung QR: {q}", q=page.qr))
        pt.save()
        pt.translate((W - page.table.width * k) / 2, H - M - page.table.height * k)
        pt.scale(k, k)
        _draw_table(pt, page.table, px, 0, 0, mono)
        pt.restore()
    finally:
        pt.end()


def _arrow_head(pt: QtGui.QPainter, start, tip, color, size: float = 32):
    a = math.atan2(tip[1] - start[1], tip[0] - start[0])
    poly = [QtCore.QPointF(*tip)]
    for da in (0.33, -0.33):
        poly.append(QtCore.QPointF(tip[0] - size * math.cos(a + da), tip[1] - size * math.sin(a + da)))
    pt.save()
    pt.setBrush(color)
    pt.setPen(QtGui.QPen(color, 1))
    pt.drawPolygon(poly)
    pt.restore()
