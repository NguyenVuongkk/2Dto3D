"""Hình chiếu ghép: file STEP <-> DXF gồm 3 hình chiếu của cùng 1 linh kiện.

Dành cho linh kiện có lỗ / hốc ở nhiều phương (ke chữ L, gá chữ U…) mà 1 bản vẽ 2D không mô tả đủ.

Tên hình: <Mã linh kiện>@<Hình>, ghi bằng chữ ngay dưới hình.
  @DUNG : nhìn từ phía trước  (ngang = X, dọc = Z, chiều dày PHOI = bề sâu Y)
  @TREN : nhìn từ trên xuống  (ngang = X, dọc = Y, chiều dày PHOI = chiều cao Z), đặt PHÍA TRÊN hình đứng
  @CANH : nhìn từ bên phải    (ngang = Y, dọc = Z, chiều dày PHOI = bề ngang X), đặt BÊN PHẢI hình đứng
Trong mỗi hình, layer giữ nguyên quy ước cũ: PHOI <dày>, F<sâu> (mặt đang nhìn), B<sâu> (mặt sau), THR, VAT.

Dựng lại: mỗi hình đùn thành 1 khối theo đúng hướng nhìn của nó, linh kiện = PHẦN CHUNG của các khối.
Góc trái-dưới viền phôi của mỗi hình ứng với góc nhỏ nhất của linh kiện theo 2 trục của hình đó, nên chỗ đặt
các hình trên bản vẽ không ảnh hưởng tới khối (vị trí chỉ để người đọc dễ so).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import numpy as np

from .batch import find_parts, part_model, safe_name, unique_names
from .model import JigModel
from .step import _bool, _fn, _occ, _unify, build_step_shape, shape_volume
from .step_drawing import _each, read_drawing, write_drawing
from .step_part import _move, orient_shape, read_step_shape

GAP = 30.0          # khoảng cách giữa các hình chiếu trên bản vẽ (mm)
DIM_TOL = 0.05      # kích thước chung giữa 2 hình được lệch tối đa (mm)
MIN_DIFF = 0.5      # mm³ – lệch thể tích nhỏ hơn thế này coi là trùng khớp

# hình -> các hàng là trục (ngang, dọc, hướng về người nhìn) của hình, tính trong toạ độ linh kiện
VIEWS = {"DUNG": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
         "TREN": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
         "CANH": ((0, 1, 0), (0, 0, 1), (1, 0, 0))}
AXES = {"DUNG": (0, 2, 1), "TREN": (0, 1, 2), "CANH": (1, 2, 0)}   # trục linh kiện của (ngang, dọc, dày)


@dataclass
class Rebuilt:
    name: str
    shape: object                                    # TopoDS_Shape, góc nhỏ nhất tại (0, 0, 0)
    size: tuple                                      # (X, Y, Z)
    views: list                                      # các hình đã dùng
    notes: list = field(default_factory=list)        # lỗi / cảnh báo khi đọc từng hình


@dataclass
class Difference:
    original: float
    rebuilt: float
    missing: float           # phần linh kiện gốc mà khối dựng lại không có
    extra: float             # phần khối dựng lại thừa ra
    missing_shape: object = None
    extra_shape: object = None

    @property
    def same(self) -> bool:
        return not self.failed and self.missing < MIN_DIFF and self.extra < MIN_DIFF

    @property
    def failed(self) -> bool:
        """Phép khối của OpenCascade hỏng (hay gặp với file nhiều mặt): trả về rỗng mà không báo lỗi.

        Phần chung tính từ 2 phía phải bằng nhau, và khối dựng từ chính linh kiện thì không thể không chung gì."""
        a, b = self.original - self.missing, self.rebuilt - self.extra
        small = min(self.original, self.rebuilt)
        return a < 0.01 * small or abs(a - b) > max(MIN_DIFF, 0.01 * small)


def _transform(shape, rows, move=(0.0, 0.0, 0.0)):
    t = _occ()["gp"].gp_Trsf()
    t.SetValues(*(float(v) for row, d in zip(rows, move) for v in (*row, d)))
    return _move(shape, t)


def _bounds(shape) -> tuple[np.ndarray, np.ndarray]:
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    box = Bnd_Box()
    _fn(BRepBndLib, "AddOptimal")(shape, box, False, False)
    lo, hi = box.CornerMin(), box.CornerMax()
    return np.array([lo.X(), lo.Y(), lo.Z()]), np.array([hi.X(), hi.Y(), hi.Z()])


def _to_origin(shape):
    lo, _ = _bounds(shape)
    return _transform(shape, np.eye(3), -lo)


def load_solids(step_paths: list[str], orients: list[str] | str = "Z+") -> list[tuple[str, object]]:
    """[(mã linh kiện, khối đã đặt đúng hướng, góc nhỏ nhất tại gốc)] của mọi khối trong các file STEP."""
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopoDS import TopoDS
    codes = [orients] * len(step_paths) if isinstance(orients, str) else list(orients)
    names, solids = [], []
    for path, code in zip(step_paths, codes):
        shape = orient_shape(read_step_shape(path), code)
        found = [_fn(TopoDS, "Solid")(s) for s in _each(shape, TopAbs_SOLID)]
        if not found:
            raise ValueError("File 3D không có khối nào.")
        stem = safe_name(os.path.splitext(os.path.basename(path))[0]).replace("@", "-") or "linhkien"
        names += [stem] * len(found)
        solids += [_to_origin(s) for s in found]
    return list(zip(unique_names(names), solids))


def export_views(solids: list[tuple[str, object]], out_path: str) -> list:
    """Ghi 1 DXF, mỗi linh kiện 1 cụm 3 hình chiếu (xếp từ trái sang phải). Trả về các PartDrawing."""
    drawings, places = [], []
    left = 0.0
    for name, solid in solids:
        _, size = _bounds(solid)
        x, y, z = (float(v) for v in size)
        at = {"DUNG": (left, 0.0), "TREN": (left, z + GAP), "CANH": (left + x + GAP, 0.0)}
        for view, rows in VIEWS.items():
            turned = _to_origin(_transform(solid, rows))
            drawings.append(read_drawing(turned, f"{name}@{view}", visible_only=True))
            places.append(at[view])
        left += x + y + 3 * GAP
    write_drawing(drawings, out_path, places)
    return drawings


def rebuild(dxf_path: str) -> list[Rebuilt]:
    """Đọc DXF hình chiếu (kể cả đã sửa trong CAD) và dựng lại từng linh kiện."""
    model = JigModel(dxf_path)
    groups: dict[str, dict] = {}
    for part in find_parts(model):
        code, at, view = part.name.rpartition("@")
        view = view.strip().upper()
        if not at or view not in VIEWS:
            continue
        if view in groups.setdefault(code.strip(), {}):
            raise ValueError(f"'{code}' có 2 hình @{view}.")
        groups[code.strip()][view] = part
    if not groups:
        raise ValueError("Không thấy hình chiếu nào: cần chữ 'Mã@DUNG', 'Mã@TREN', 'Mã@CANH' ngay dưới viền PHOI.")

    out = []
    for name, views in groups.items():
        if len(views) < 2:
            raise ValueError(f"'{name}' chỉ có 1 hình, cần ít nhất 2 trong @DUNG / @TREN / @CANH.")
        size: dict[int, tuple[float, str]] = {}
        blocks, notes = [], []
        for view, part in views.items():
            m = part_model(model, part)
            if not m.thickness:
                raise ValueError(f"'{name}@{view}': layer phôi chưa ghi chiều dày (vd 'PHOI 6').")
            notes += [f"@{view}: {i.message}" for i in m.issues if i.level in ("error", "warning")]
            x0, y0, x1, y1 = m.plate.bounds
            dims = (x1 - x0, y1 - y0, float(m.thickness))
            for axis, value in zip(AXES[view], dims):
                if axis in size and abs(size[axis][0] - value) > DIM_TOL:
                    raise ValueError(f"'{name}': kích thước {'XYZ'[axis]} không khớp – @{size[axis][1]} là "
                                     f"{size[axis][0]:g}, @{view} là {value:g}.")
                size.setdefault(axis, (value, view))
            blocks.append((view, build_step_shape(m), dims[2]))

        o = _occ()
        solid = None
        for view, block, depth in blocks:
            right, up, toward = (np.array(r, float) for r in VIEWS[view])
            rows = np.column_stack([right, up, toward])          # ngược lại của phép xoay lúc xuất
            # hướng nhìn ngược chiều trục (hình đứng) thì khối đùn ra phía âm, phải dời về
            move = -np.minimum(toward, 0.0) * depth
            block = _transform(block, rows, move)
            solid = block if solid is None else _bool(o, "BRepAlgoAPI_Common", [solid], [block])
        solid = _unify(solid)
        if shape_volume(solid) < 1e-6:
            raise ValueError(f"'{name}': các hình chiếu không có phần chung.")
        out.append(Rebuilt(name, solid, tuple(size.get(a, (0.0, ""))[0] for a in range(3)), list(views), notes))
    return out


def compare(original, rebuilt) -> Difference:
    """So khối gốc với khối dựng lại (cùng đặt góc nhỏ nhất tại gốc toạ độ)."""
    o = _occ()
    missing = _bool(o, "BRepAlgoAPI_Cut", [original], [rebuilt])
    extra = _bool(o, "BRepAlgoAPI_Cut", [rebuilt], [original])
    return Difference(shape_volume(original), shape_volume(rebuilt),
                      shape_volume(missing), shape_volume(extra), missing, extra)


def make_sample(path: str):
    """STEP mẫu: ke chữ L có góc bo, góc lượn trong, lỗ trên thành đứng và lỗ bậc trên đế."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec

    from .step import save_step

    def prism(start, path_, vec):
        """start = điểm đầu; path_ = [điểm cuối] hoặc [(điểm giữa, điểm cuối)] cho cung."""
        wire, p = BRepBuilderAPI_MakeWire(), gp_Pnt(*start)
        for step in path_ + [start]:
            if isinstance(step[0], tuple):
                q = gp_Pnt(*step[1])
                wire.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(p, gp_Pnt(*step[0]), q).Value()).Edge())
            else:
                q = gp_Pnt(*step)
                if p.Distance(q) < 1e-7:
                    continue
                wire.Add(BRepBuilderAPI_MakeEdge(p, q).Edge())
            p = q
        face = BRepBuilderAPI_MakeFace(wire.Wire(), True).Face()
        return BRepPrimAPI_MakePrism(face, gp_Vec(*vec)).Shape()

    W, D, H, T, R, f = 30.0, 45.0, 35.0, 6.0, 5.0, 3.0
    k = 1 - 0.5 ** 0.5
    # biên chữ L (mặt YZ), thành đứng ở phía Y lớn
    shape = prism((0, 0, 0), [(0, D, 0), (0, D, H), (0, D - T, H), (0, D - T, T + f),
                              ((0, D - T - f * k, T + f * k), (0, D - T - f, T)), (0, 0, T)], (W, 0, 0))
    # bỏ 2 góc trên của thành đứng (bo R5)
    for x0, sx in ((0.0, 1.0), (W, -1.0)):
        corner = prism((x0, 0, H), [(x0 + sx * R, 0, H),
                                    ((x0 + sx * R * k, 0, H - R * k), (x0, 0, H - R))], (0, D, 0))
        shape = BRepAlgoAPI_Cut(shape, corner).Shape()

    def cyl(p, direction, r, length):
        return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*p), gp_Dir(*direction)), r, length).Shape()

    wall = cyl((W / 2, D - T - 1, 23), (0, 1, 0), 5.0, T + 2)
    base = BRepAlgoAPI_Fuse(cyl((W / 2, 13, -1), (0, 0, 1), 3.5, T + 2),
                            cyl((W / 2, 13, T - 2), (0, 0, 1), 5.0, 3)).Shape()
    for tool in (wall, base):
        shape = BRepAlgoAPI_Cut(shape, tool).Shape()
    save_step(path, shape, "ke_L")
