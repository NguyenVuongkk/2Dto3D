"""Dựng khối 3D từ JigModel bằng phép trừ khối (manifold3d)."""
from __future__ import annotations

import math

import numpy as np
from manifold3d import CrossSection, Manifold, OpType
from shapely.geometry.polygon import orient

from .materials import DENSITY_MAP
from .model import ENGRAVE_DEPTH, JigModel, _polys, chamfer_sides, half_angle, path_rule
from .rules import LayerRule

EPS = 0.02


def _cross_section(geom) -> CrossSection:
    contours = []
    for p in _polys(geom):
        p = orient(p, 1.0)  # ngoài CCW, lỗ CW
        contours.append(np.array(p.exterior.coords)[:-1])
        contours += [np.array(i.coords)[:-1] for i in p.interiors]
    return CrossSection(contours) if contours else CrossSection()


def _prism(geom, z0, z1, coarse: float = 0.0) -> Manifold:
    if z1 <= z0:
        return Manifold()
    if coarse > 0:
        geom = geom.simplify(coarse, preserve_topology=True)
    cs = _cross_section(geom)
    if cs.is_empty():
        return Manifold()
    return Manifold.extrude(cs, z1 - z0).translate((0, 0, z0))


def chamfer_profile(rule: LayerRule, z0: float, dz: float, d: float = EPS):
    """Tam giác cắt vát theo (khoảng ngang tính từ mép vào vật liệu, z): sâu C, rộng C·tan(nửa góc dao),
    nhô ra ngoài mép và mặt phôi một chút (d)."""
    c = rule.chamfer
    w = c * math.tan(half_angle(rule))
    return [(-d, z0 - dz * d), (w * (1 + d / c), z0 - dz * d), (-d, z0 + dz * c * (1 + d / w))]


def _chamfer_solids(model: JigModel, pts: np.ndarray, rule: LayerRule, T: float):
    c = rule.chamfer or 0
    if c <= 0:
        return []
    rule = path_rule(model, pts, rule)
    if rule is None:
        return []
    normals = chamfer_sides(model, pts, rule)
    if normals is None:
        return []
    if rule.side == "F":
        z0, dz = T - rule.offset, -1.0
    else:
        z0, dz = rule.offset, 1.0
    prof = chamfer_profile(rule, z0, dz)
    out = []
    for (a, b), n in zip(zip(pts[:-1], pts[1:]), normals):
        if n is None:
            continue
        cloud = [(*(p + n * s), z) for p in (a, b) for s, z in prof]
        out.append(Manifold.hull_points(np.array(cloud)))
    # lấp khe hình nêm giữa 2 đoạn liền nhau (cung tròn chia đoạn, C lớn so với bán kính
    # thì khe lớn, để lại các nêm vật liệu chưa vát): quạt pháp tuyến quanh đỉnh chung
    closed = len(pts) > 2 and np.allclose(pts[0], pts[-1])
    nseg = len(normals)
    for i in range(nseg if closed else nseg - 1):
        n1, n2 = normals[i], normals[(i + 1) % nseg]
        if n1 is None or n2 is None:
            continue
        ang = np.arctan2(n1[0] * n2[1] - n1[1] * n2[0], float(n1 @ n2))
        if abs(ang) < 1e-6:
            continue
        p = pts[i + 1]
        k = max(1, int(np.ceil(abs(ang) / np.radians(10))))
        cloud = []
        for t in np.linspace(0, ang, k + 1):
            c_, s_ = np.cos(t), np.sin(t)
            nn = np.array([c_ * n1[0] - s_ * n1[1], s_ * n1[0] + c_ * n1[1]])
            cloud += [(*(p + nn * s), z) for s, z in prof]
        out.append(Manifold.hull_points(np.array(cloud)))
    return out


def tool_cone_params(rule: LayerRule, T: float):
    """(z mũi dao, hướng mở (+1 lên / -1 xuống), chiều cao nón, bán kính đáy nón)."""
    d = rule.depth
    ext = 1.0                                   # nón nhô ra ngoài mặt phôi 1 mm
    h = d + ext
    R = h * np.tan(np.radians(rule.angle / 2))
    if rule.side == "B":
        return d, -1.0, h, R
    return T - d, 1.0, h, R


def _tool_sweeps(model: JigModel, T: float, segs: int = 32, tol: float = 0.02):
    """Khối vật liệu bị dao vát lấy đi: nón quét dọc đường tâm dao."""
    from shapely.geometry import LineString
    out = []
    for n in model.layers_of("VTOOL"):
        r = model.rule(n)
        if not r.angle or not r.depth or not 10 <= r.angle < 180:
            continue
        zt, up, h, R = tool_cone_params(r, T)
        cone = Manifold.cylinder(h, 0.0 if up > 0 else R, R if up > 0 else 0.0, segs)
        z0 = zt if up > 0 else zt - h
        for pts, _ in model.tool_paths.get(n, []):
            q = np.array(LineString(pts).simplify(tol).coords)
            cones = [cone.translate((float(x), float(y), z0)) for x, y in q]
            hulls = [Manifold.batch_hull([a, b]) for a, b in zip(cones[:-1], cones[1:])] or cones
            out.append(Manifold.batch_boolean(hulls, OpType.Add))
    return out


def build_solid(model: JigModel, coarse: float = 0.0):
    """coarse > 0: làm thô cung tròn (mm) để giảm số mặt, dùng khi xuất STEP dạng lưới."""
    return _build_solid(model, coarse)


def _build_solid(model: JigModel, coarse: float):
    """Trả về (verts (N,3), tris (M,3), nhãn mặt list[str]) đã dời gốc về góc phôi."""
    T = model.thickness
    if not T or T <= 0:
        raise ValueError("Chiều dày phôi phải lớn hơn 0.")
    plate = _prism(model.plate, 0, T, coarse)
    cuts = []
    for side in ("F", "B"):
        for n in model.layers_of(side):
            if n not in model.regions:
                continue
            d = model.rule(n).depth or 0
            if d <= 0:
                continue
            c = (_prism(model.regions[n], T - d, T + 1, coarse) if side == "F"
                 else _prism(model.regions[n], -1, d, coarse))
            for dm, m, j in model.steps.get(n, []):   # bậc nông nằm trong: giữ lại phần dưới độ sâu nông
                sh = model.step_shell(m, j)
                c = c - (_prism(sh, T - d - 1, T - dm, coarse) if side == "F"
                         else _prism(sh, dm, d + 1, coarse))
            cuts.append(c)
    for n in model.layers_of("THR"):
        if n in model.regions:
            cuts.append(_prism(model.regions[n], -1, T + 1, coarse))
    if cuts:
        plate = plate - Manifold.batch_boolean(cuts, OpType.Add)

    chams = []
    for n in model.layers_of("VAT"):
        r = model.rule(n)
        for pts in model.open_paths.get(n, []):
            chams += _chamfer_solids(model, pts, r, T)
    for n in model.layers_of("DAO"):
        r = model.rule(n)
        if not r.chamfer:
            continue
        rr = LayerRule("VAT", chamfer=r.chamfer, side=r.side, angle=r.angle)
        for p in model.polys.get(n, []):
            chams += _chamfer_solids(model, np.array(p.exterior.coords), rr, T)
    chams += _tool_sweeps(model, T, 24 if coarse else 32, max(coarse, 0.02))
    if chams:
        plate = plate - Manifold.batch_boolean(chams, OpType.Add)

    # khắc laser chìm nông; không làm thô theo coarse để chữ nhỏ không méo
    for side, z0, z1 in (("F", T - ENGRAVE_DEPTH, T + 1), ("B", -1, ENGRAVE_DEPTH)):
        region = model.engrave_region(side)
        if not region.is_empty:
            plate = plate - _prism(region, z0, z1)

    mesh = plate.to_mesh()
    verts = np.array(mesh.vert_properties, dtype=float)[:, :3]
    tris = np.array(mesh.tri_verts, dtype=np.int64)
    x0, y0, _, _ = model.plate.bounds
    verts[:, 0] -= x0
    verts[:, 1] -= y0
    return verts, tris, _label_faces(model, verts, tris)


def _label_faces(model: JigModel, verts, tris):
    T = model.thickness
    p = verts[tris]
    nrm = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    ln = np.linalg.norm(nrm, axis=1)
    ln[ln == 0] = 1
    nz = nrm[:, 2] / ln
    zc = p[:, :, 2].mean(axis=1)
    fdep = {n: model.rule(n).depth for n in model.layers_of("F") if n in model.regions}
    bdep = {n: model.rule(n).depth for n in model.layers_of("B") if n in model.regions}
    fz = T - ENGRAVE_DEPTH if not model.engrave_region("F").is_empty else None     # đáy nét khắc
    bz = ENGRAVE_DEPTH if not model.engrave_region("B").is_empty else None
    labels = []
    for z, k in zip(zc, nz):
        if k > 0.99:
            if abs(z - T) < 1e-3:
                labels.append("@TOP")
                continue
            lab = next((n for n, d in fdep.items() if abs(T - d - z) < 1e-3),
                       "@LASER" if fz is not None and abs(z - fz) < 1e-3 else "@STEP")
        elif k < -0.99:
            if abs(z) < 1e-3:
                labels.append("@BOTTOM")
                continue
            lab = next((n for n, d in bdep.items() if abs(d - z) < 1e-3),
                       "@LASER" if bz is not None and abs(z - bz) < 1e-3 else "@STEP")
        elif 0.05 < abs(k) < 0.99:
            lab = "@CHAMFER"
        else:
            lab = "@WALL"
        labels.append(lab)
    return labels


def laser_lines(model: JigModel):
    """Nét khắc laser (đường + chữ) dạng polyline 3D trên mặt phôi."""
    T = model.thickness
    x0, y0, _, _ = model.plate.bounds
    zone = model.plate.buffer(0.01)
    out = []

    def add(pts2, z):
        from shapely.geometry import LineString
        if len(pts2) > 1 and LineString(pts2).intersects(zone):
            arr = np.column_stack([pts2[:, 0] - x0, pts2[:, 1] - y0, np.full(len(pts2), z)])
            out.append(arr)

    for n in model.layers_of("LASER"):
        for pts in model.laser_paths(n):
            add(pts, T + 0.01)
    return out


def mesh_volume(verts, tris) -> float:
    """Thể tích khối lưới kín (mm³)."""
    if len(tris) == 0:
        return 0.0
    p = np.asarray(verts, float)[np.asarray(tris)]
    return float(abs(np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum()) / 6)


# vật liệu chọn được -> khối lượng riêng (g/cm³): lấy từ core/materials.py (người dùng tự thêm/bớt trong Cài đặt)
PART_DENSITY = DENSITY_MAP


def mass_g(volume_mm3: float, density: float) -> float:
    """Khối lượng (g) từ thể tích mm³ và khối lượng riêng g/cm³."""
    return volume_mm3 / 1000.0 * density
