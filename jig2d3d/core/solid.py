"""Dựng khối 3D từ JigModel bằng phép trừ khối (manifold3d)."""
from __future__ import annotations

import numpy as np
from manifold3d import CrossSection, Manifold, OpType
from shapely.geometry.polygon import orient

from .model import JigModel, _polys, chamfer_sides
from .rules import LayerRule

EPS = 0.02


def _cross_section(geom) -> CrossSection:
    contours = []
    for p in _polys(geom):
        p = orient(p, 1.0)  # ngoài CCW, lỗ CW
        contours.append(np.array(p.exterior.coords)[:-1])
        contours += [np.array(i.coords)[:-1] for i in p.interiors]
    return CrossSection(contours) if contours else CrossSection()


def _prism(geom, z0, z1) -> Manifold:
    cs = _cross_section(geom)
    if cs.is_empty():
        return Manifold()
    return Manifold.extrude(cs, z1 - z0).translate((0, 0, z0))


def _chamfer_solids(model: JigModel, pts: np.ndarray, rule: LayerRule, T: float):
    c = rule.chamfer or 0
    if c <= 0:
        return []
    normals = chamfer_sides(model, pts, rule)
    if normals is None:
        return []
    if rule.side == "F":
        z0, dz = T - rule.offset, -1.0
    else:
        z0, dz = rule.offset, 1.0
    d = EPS
    # tam giác cắt (n, z): ngoài mép, phía trên mặt -> vát 45°
    prof = [(-d, z0 - dz * d), (c + d, z0 - dz * d), (-d, z0 + dz * (c + d))]
    out = []
    for (a, b), n in zip(zip(pts[:-1], pts[1:]), normals):
        if n is None:
            continue
        cloud = [(*(p + n * s), z) for p in (a, b) for s, z in prof]
        out.append(Manifold.hull_points(np.array(cloud)))
    return out


def build_solid(model: JigModel):
    """Trả về (verts (N,3), tris (M,3), nhãn mặt list[str]) đã dời gốc về góc phôi."""
    T = model.thickness
    plate = _prism(model.plate, 0, T)
    cuts = []
    for n in model.layers_of("F"):
        if n in model.regions:
            d = model.rule(n).depth or 0
            cuts.append(_prism(model.regions[n], T - d, T + 1))
    for n in model.layers_of("B"):
        if n in model.regions:
            d = model.rule(n).depth or 0
            cuts.append(_prism(model.regions[n], -1, d))
    for n in model.layers_of("THR"):
        if n in model.regions:
            cuts.append(_prism(model.regions[n], -1, T + 1))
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
        rr = LayerRule("VAT", chamfer=r.chamfer, side=r.side)
        for p in model.polys.get(n, []):
            chams += _chamfer_solids(model, np.array(p.exterior.coords), rr, T)
    if chams:
        plate = plate - Manifold.batch_boolean(chams, OpType.Add)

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
    labels = []
    for z, k in zip(zc, nz):
        if k > 0.99:
            if abs(z - T) < 1e-3:
                labels.append("@TOP")
                continue
            lab = next((n for n, d in fdep.items() if abs(T - d - z) < 1e-3), "@STEP")
        elif k < -0.99:
            if abs(z) < 1e-3:
                labels.append("@BOTTOM")
                continue
            lab = next((n for n, d in bdep.items() if abs(d - z) < 1e-3), "@STEP")
        elif abs(abs(k) - 0.7071) < 0.05:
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


def save_stl(path, verts, tris):
    import struct
    with open(path, "wb") as f:
        f.write(b"jig2d3d".ljust(80, b" "))
        f.write(struct.pack("<I", len(tris)))
        for t in tris:
            a, b, c = verts[t]
            n = np.cross(b - a, c - a)
            ln = np.linalg.norm(n)
            n = n / ln if ln else n
            f.write(struct.pack("<12fH", *n, *a, *b, *c, 0))
