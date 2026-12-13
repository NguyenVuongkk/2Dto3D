"""Block gom cụm trong khung 'lapghep': tự mở ra lấy từng linh kiện bên trong (không sửa bản vẽ).

Người dùng gom nhiều linh kiện thành 1 block cụm, cụm lại nằm trong cụm lớn hơn để quản lý bản vẽ. Một block
là cụm khi bản thân nó không vẽ viền phôi mà chỉ chứa các block khác, trong đó:
- tên cụm không ghi vị trí lắp: có từ 2 block con có phôi, hoặc có 1 block con ghi vị trí lắp / là cụm;
- tên cụm có ghi vị trí lắp: có từ 2 block con ghi vị trí lắp / là cụm (ít hơn thì coi là 1 linh kiện vẽ lồng).
"""
from __future__ import annotations

from .model import CURVE_TYPES, VIEW_PREFIX
from .rules import parse_layer

MAX_DEPTH = 8


def _children(insert) -> list:
    """Các block con đã đổi sang toạ độ bản vẽ; layer '0' lấy theo layer của block cha."""
    try:
        out = [e for e in insert.virtual_entities()
               if e.dxftype() == "INSERT" and not e.dxf.name.upper().startswith(VIEW_PREFIX)]
    except Exception:            # thiếu định nghĩa / không biến đổi được
        return []
    for e in out:
        if e.dxf.layer == "0":
            e.dxf.layer = insert.dxf.layer
    return out


def _direct_plate(doc, insert) -> bool:
    """Block tự vẽ viền phôi (không tính block con)."""
    for e in doc.blocks.get(insert.dxf.name) or ():
        if e.dxftype() in CURVE_TYPES:
            layer = insert.dxf.layer if e.dxf.layer == "0" else e.dxf.layer
            if parse_layer(layer).kind == "PHOI":
                return True
    return False


def _has_plate(doc, insert, depth: int = 0) -> bool:
    if _direct_plate(doc, insert):
        return True
    return depth < MAX_DEPTH and any(_has_plate(doc, c, depth + 1) for c in _children(insert))


def _is_group(doc, insert, named, depth: int = 0) -> bool:
    if depth >= MAX_DEPTH or _direct_plate(doc, insert):
        return False
    kids = [c for c in _children(insert) if _has_plate(doc, c)]
    parts = sum(1 for c in kids if named(c.dxf.name) or _is_group(doc, c, named, depth + 1))
    if named(insert.dxf.name):
        return parts >= 2
    return len(kids) >= 2 or parts >= 1


def _key(entity) -> str:
    """Handle của đối tượng gốc trong định nghĩa block (bản ảo không có handle riêng)."""
    source = getattr(entity, "source_of_copy", None) or getattr(entity, "origin_of_copy", None)
    return (source.dxf.handle if source is not None else None) or "0"


def expand(doc, inserts: list, named) -> tuple[list, list]:
    """(block linh kiện, cụm đã mở).

    named(tên) -> tên block có ghi vị trí lắp hay không.
    block linh kiện: [(insert, mã định danh)] – trong cụm thì mã là 'handle cụm.handle con' để 2 lần chèn cùng
    cụm vẫn phân biệt được. cụm đã mở: [(tên, số linh kiện bên trong)].
    """
    parts, groups = [], []

    def walk(ins, handle, depth):
        if not _is_group(doc, ins, named, depth):
            parts.append((ins, handle))
            return
        for c in _children(ins):
            if named(c.dxf.name) or _has_plate(doc, c):
                walk(c, f"{handle}.{_key(c)}", depth + 1)

    for ins in inserts:
        before = len(parts)
        if not _has_plate(doc, ins) and _only_views(doc, ins.dxf.name):
            continue                     # cụm chỉ gồm block hình chiếu: không phải linh kiện
        if _is_group(doc, ins, named):
            walk(ins, ins.dxf.handle, 0)
            groups.append((ins.dxf.name, len(parts) - before))
        else:
            parts.append((ins, ins.dxf.handle))
    return parts, groups


def _only_views(doc, name: str, depth: int = 0) -> bool:
    """Block chỉ chứa (trực tiếp hoặc qua cụm con) các block hình chiếu."""
    items = list(doc.blocks.get(name) or ())
    if not items or depth >= MAX_DEPTH:
        return False
    return all(e.dxftype() == "INSERT" and (e.dxf.name.upper().startswith(VIEW_PREFIX)
                                            or _only_views(doc, e.dxf.name, depth + 1)) for e in items)
