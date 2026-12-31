"""Đọc file STEP bộ jig hàn sóng theo từng linh kiện (đúng cây lắp ráp trong file) để người dùng tự chỉ jig và PCB.

`load` -> `Scene`: mỗi `Part` là 1 chi tiết có tên, giữ nguyên vị trí lắp, kèm lưới của từng khối con (PCB thường là 1 chi
tiết gồm hàng nghìn khối). Đọc không vá hình cho nhanh; tấm được chọn làm jig mà lưới hở thì `Scene.plate` vá riêng tấm đó.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .wave_geo import _closed, _flat_index, _solids, join


@dataclass
class Part:
    name: str
    groups: tuple                             # số thứ tự các cụm chứa nó, cụm ngoài cùng trước
    solids: list                              # [(đỉnh, tam giác)] từng khối, toạ độ của file
    shapes: list = field(default_factory=list, repr=False)      # khối OpenCascade tương ứng, chưa đặt vào vị trí
    place: np.ndarray | None = None           # ma trận 3×4 đặt chi tiết vào vị trí lắp

    def put(self, mesh):
        v, t = mesh
        return v @ self.place[:, :3].T + self.place[:, 3], t

    def mesh(self):
        return join(self.solids)


@dataclass
class Scene:
    parts: list = field(default_factory=list)

    def plate(self, k: int):
        """Lưới tấm phẳng của linh kiện thứ k (dùng làm jig)."""
        p = self.parts[k]
        n = _flat_index([(v.min(axis=0), v.max(axis=0)) for v, _ in p.solids], lowest=True)
        if n is None:
            raise ValueError("Linh kiện chọn làm jig không phải tấm phẳng nằm ngang.")
        if not _closed(p.solids[n][1]) and p.shapes:
            p.solids[n] = p.put(_mended(p.shapes[n]))
            p.shapes = []
        return p.solids[n]

    def unit(self, k: int, apart: int) -> set:
        """Các linh kiện đi cùng linh kiện k: cụm to nhất chứa k mà không chứa `apart` (PCB có khi là 1 cụm nhiều chi tiết)."""
        for g in self.parts[k].groups:
            if g not in self.parts[apart].groups:
                return {i for i, p in enumerate(self.parts) if g in p.groups}
        return {k}


def _mended(shape):
    """Lưới của khối sau khi OpenCascade vá hình (đọc nhanh bỏ qua bước này, mặt có khi bị chia lưới sai)."""
    from OCP.BRepTools import BRepTools
    from OCP.ShapeFix import ShapeFix_Shape
    from .step import _fn
    from .step_part import _mesh
    fix = ShapeFix_Shape(shape)
    fix.Perform()
    good = fix.Shape()
    _fn(BRepTools, "Clean")(good, False)
    return _mesh(good)


def _sequence():
    try:
        from OCP.collections import Sequence_TDF_Label as Seq
    except ImportError:                                          # OCP bản cũ
        from OCP.TDF import TDF_LabelSequence as Seq
    return Seq()


def _meshes(shape) -> list:
    """[(khối, lưới)] của 1 chi tiết. Chia lưới cả chi tiết 1 lượt (chạy nhiều nhân) rồi mới lấy từng khối."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from .step_part import MESH_TOL, _mesh
    BRepMesh_IncrementalMesh(shape, MESH_TOL, False, 0.3, True)
    out = []
    for s in _solids(shape) or [shape]:
        try:
            out.append((s, _mesh(s)))
        except ValueError:                                       # khối rỗng / chỉ có nét
            continue
    return out


def load(path: str) -> Scene:
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool as Tool
    from .step import _fn
    from .step_part import _no_healing
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(False)
    if reader.ReadFile(path) != IFSelect_RetDone:
        raise ValueError("Không đọc được file STEP.")
    _no_healing(reader)
    doc = TDocStd_Document(TCollection_ExtendedString("jig2d3d"))
    reader.Transfer(doc)
    scene, seen, count = Scene(), [], [0]

    def name(label):
        att = TDataStd_Name()
        return att.Get().ToExtString() if label.FindAttribute(_fn(TDataStd_Name, "GetID")(), att) else ""

    def meshes(shape):
        for old, got in seen:                                    # chi tiết lặp lại (ốc): chia lưới 1 lần
            if old.IsSame(shape):
                return got
        seen.append((shape, _meshes(shape)))
        return seen[-1][1]

    def walk(label, loc, groups):
        own = label
        if _fn(Tool, "IsReference")(label):
            loc = loc.Multiplied(_fn(Tool, "GetLocation")(label))
            own = TDF_Label()
            _fn(Tool, "GetReferredShape")(label, own)
        if _fn(Tool, "IsAssembly")(own):
            count[0] += 1
            groups = (*groups, count[0])
            seq = _sequence()
            _fn(Tool, "GetComponents")(own, seq, False)
            for i in range(1, seq.Length() + 1):
                walk(seq.Value(i), loc, groups)
            return
        got = meshes(_fn(Tool, "GetShape")(own))
        if got:
            t = loc.Transformation()
            m = np.array([[t.Value(r, c) for c in range(1, 5)] for r in range(1, 4)])
            part = Part(name(own) or name(label), groups, [], [s for s, _ in got], m)
            part.solids = [part.put(mesh) for _, mesh in got]
            scene.parts.append(part)

    seq = _sequence()
    _fn(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main()).GetFreeShapes(seq)
    for i in range(1, seq.Length() + 1):
        walk(seq.Value(i), TopLoc_Location(), ())
    if len(scene.parts) == 1 and len(scene.parts[0].solids) > 1:           # file không chia chi tiết: mỗi khối là 1 linh kiện
        only = scene.parts[0]
        scene.parts = [Part(f"{only.name} {i}".strip(), only.groups, [m], [s], only.place)
                       for i, (m, s) in enumerate(zip(only.solids, only.shapes), 1)]
    if not scene.parts:
        raise ValueError("File 3D không có khối nào.")
    return scene
