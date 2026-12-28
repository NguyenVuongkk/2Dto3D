"""Bộ hình chiếu của 1 linh kiện 3D ra DXF: hình chiếu bằng ở giữa, 4 hình bên và 4 hình trục đo ở 4 góc.

Quy tắc xếp hình (người dùng chốt): hình nằm phía nào của hình chiếu bằng thì nhìn từ phía đó vào – bên phải là nhìn
từ phải sang, bên trái là nhìn từ trái sang, bên trên là nhìn từ phía trên bản vẽ (+Y) xuống, bên dưới là nhìn từ phía
dưới (−Y) lên. Như lật các mặt bên ra quanh hình chiếu bằng nên mặt trên của linh kiện luôn quay về phía hình chiếu
bằng, và các hình cùng hàng / cùng cột thẳng nhau. Hình trục đo ở góc nào thì nhìn từ góc đó, chếch từ trên, Z đứng.

Mỗi hình là 1 block 'XEM_…' (`model.LOOK_PREFIXES`): chép vào bản vẽ gia công thì phần mềm bỏ qua khi đọc.
"""
from __future__ import annotations

import os

import ezdxf
import numpy as np
import shapely

from .asm_views import LOOK_LAYER
from .batch import safe_name
from .step import _occ
from .step_part import (_add_curve, _curve_points, _merge_curves, _mesh, _move, _project, block_curves, curve_segments,
                        orient_shape, read_step_shape)

HIDDEN_LAYER = "XEM_KHUAT"
TOP = "BANG"
# hình -> (tên block, ô (cột, hàng) so với hình chiếu bằng, hướng TỪ linh kiện TỚI người nhìn, hướng lên của hình)
VIEWS = {
    TOP: ("XEM_BANG_", (0, 0), (0, 0, 1), (0, 1, 0)),
    "PHAI": ("XEM_PHAI_", (1, 0), (1, 0, 0), (0, 1, 0)),
    "TRAI": ("XEM_TRAI_", (-1, 0), (-1, 0, 0), (0, 1, 0)),
    "TREN": ("XEM_TREN_", (0, 1), (0, 1, 0), (0, 0, -1)),
    "DUOI": ("XEM_DUOI_", (0, -1), (0, -1, 0), (0, 0, 1)),
    "TRUC_TT": ("XEM_TRUC_TT_", (-1, 1), (-1, 1, 1), (0, 0, 1)),
    "TRUC_TP": ("XEM_TRUC_TP_", (1, 1), (1, 1, 1), (0, 0, 1)),
    "TRUC_DT": ("XEM_TRUC_DT_", (-1, -1), (-1, -1, 1), (0, 0, 1)),
    "TRUC_DP": ("XEM_TRUC_DP_", (1, -1), (1, -1, 1), (0, 0, 1)),
}


def is_iso(view: str) -> bool:
    return view.startswith("TRUC_")


def view_matrix(view: str) -> np.ndarray:
    """Các hàng là trục (ngang, dọc, về phía người nhìn) của hình, tính trong toạ độ linh kiện."""
    d, up = (np.array(v, float) for v in VIEWS[view][2:])
    d /= np.linalg.norm(d)
    right = np.cross(up, d)
    right /= np.linalg.norm(right)
    return np.array([right, np.cross(d, right), d])


def view_curves(shape, view: str, hidden: bool = False, fast: bool = False) -> tuple[list, list]:
    """(nét thấy, nét khuất) của 1 hình, dạng nét của step_part.block_curves. shape đã xoay theo hướng người dùng chọn.
    Hình trục đo không bao giờ có nét khuất."""
    gp = _occ()["gp"]
    t = gp.gp_Trsf()
    t.SetValues(*(float(v) for row in view_matrix(view) for v in (*row, 0.0)))
    turned = _move(shape, t)
    try:
        seen = _merge_curves(_project(turned, "front", fast))
    except Exception:
        seen = []
    if not seen:                                    # block_curves tự lấy cạnh lưới khi OpenCascade không chiếu được
        seen = block_curves(turned, *_mesh(turned), "front", fast)
    if not hidden or is_iso(view):
        return seen, []
    return seen, _uncovered(_merge_curves(_project(turned, "hidden", fast)), seen)


def _uncovered(curves: list, seen: list) -> list:
    """Bỏ phần nét khuất nằm đúng dưới nét thấy."""
    if not curves or not seen:
        return curves
    cover = shapely.union_all([shapely.LineString(_curve_points(c)) for c in seen]).buffer(0.02)
    shapely.prepare(cover)
    out = []
    for c in curves:
        line = shapely.LineString(_curve_points(c))
        if cover.covers(line):
            continue
        if c[0] == "L" and cover.intersects(line):
            left = shapely.LineString(c[1:]).difference(cover)
            out += [("L", g.coords[0], g.coords[-1]) for g in getattr(left, "geoms", [left]) if g.length > 0.1]
        else:
            out.append(c)
    return out


def _box(curves: list) -> tuple[np.ndarray, np.ndarray]:
    pts = np.vstack([_curve_points(c) for c in curves])
    return pts.min(axis=0), pts.max(axis=0)


def arrange(drawn: dict) -> dict:
    """drawn: hình -> (nét thấy, nét khuất), phải có hình chiếu bằng. Trả về hình -> điểm đặt (x, y) của gốc hình;
    góc trái-dưới của hình chiếu bằng tại (0, 0)."""
    boxes = {v: _box(seen) for v, (seen, _) in drawn.items()}
    lo, hi = boxes[TOP]
    size = hi - lo
    gap = max(15.0, 0.15 * float(max((b - a).max() for a, b in boxes.values())))
    out = {}
    for view, (a, b) in boxes.items():
        at = []
        for k, cell in enumerate(VIEWS[view][1]):
            if cell == 0:                            # cùng cột / cùng hàng: chung toạ độ với hình chiếu bằng
                at.append(-lo[k])
            else:
                at.append(size[k] + gap - a[k] if cell > 0 else -gap - b[k])
        out[view] = np.array(at, float)
    return out


def layout_segments(drawn: dict) -> dict:
    """hình -> (đoạn nét thấy, đoạn nét khuất) đã đặt đúng chỗ, mảng (n, 2, 2) – cho khung xem trước."""
    at = arrange(drawn)
    return {v: tuple(np.array(curve_segments(cs), float).reshape(-1, 2, 2) + at[v] for cs in pair)
            for v, pair in drawn.items()}


def write_views(path: str, name: str, drawn: dict):
    """Ghi DXF, mỗi hình 1 block."""
    name = (safe_name(name).translate(str.maketrans(";,=`", "  -'")).strip()) or "linhkien"
    doc = ezdxf.new("R2018", units=4)
    doc.linetypes.add(HIDDEN_LAYER, [4.5, 3.0, -1.5], description="Net khuat _ _ _ _")
    doc.layers.new(LOOK_LAYER, dxfattribs={"color": 7})
    if any(hidden for _, hidden in drawn.values()):
        doc.layers.new(HIDDEN_LAYER, dxfattribs={"color": 8, "linetype": HIDDEN_LAYER})
    msp = doc.modelspace()
    for view, at in arrange(drawn).items():
        blk = doc.blocks.new(VIEWS[view][0] + name)
        for curves, layer in zip(drawn[view], (LOOK_LAYER, HIDDEN_LAYER)):
            for c in curves:
                _add_curve(blk, c, layer)
        msp.add_blockref(blk.name, tuple(at), dxfattribs={"layer": LOOK_LAYER})
    doc.saveas(path)


def export_views(step_path: str, out_path: str, orient: str = "Z+", views=tuple(VIEWS), hidden: bool = False,
                 name: str | None = None) -> int:
    """File STEP -> DXF bộ hình chiếu (hình chiếu bằng luôn có). Trả về số hình."""
    shape = orient_shape(read_step_shape(step_path), orient)
    drawn = {v: view_curves(shape, v, hidden) for v in VIEWS if v == TOP or v in views}
    write_views(out_path, name or os.path.splitext(os.path.basename(step_path))[0], drawn)
    return len(drawn)


def model_to_step(model, path: str) -> list[str]:
    """Dựng khối của bản vẽ đang mở ra file STEP tạm; có dao vát V thì dựng từ lưới để không mất phần vát V.
    Trả về ghi chú khi dựng khối."""
    notes: list[str] = []
    if model.layers_of("VTOOL"):
        from .solid import build_solid
        from .step_mesh import save_step_mesh
        from .step_surfaces import arc_centers
        v, t, _ = build_solid(model, coarse=0.05)
        save_step_mesh(path, v, t, "JIG", centers=arc_centers(model))
    else:
        from .step import build_step_shape, save_step
        save_step(path, build_step_shape(model, notes.append), "JIG")
    return notes
