"""Block gom cụm trong khung 'lapghep': tự mở ra lấy từng linh kiện bên trong (không sửa bản vẽ).

Người dùng gom nhiều linh kiện thành 1 block cụm, cụm lại nằm trong cụm lớn hơn để quản lý bản vẽ. Một block
là cụm khi bản thân nó không vẽ viền phôi mà chỉ chứa các block khác, trong đó:
- tên cụm không ghi vị trí lắp: có từ 2 block con có phôi, hoặc có 1 block con ghi vị trí lắp / là cụm;
- tên cụm có ghi vị trí lắp: có từ 2 block con ghi vị trí lắp / là cụm (ít hơn thì coi là 1 linh kiện vẽ lồng);
- tên cụm có đuôi _Z<cao> và bên trong có tấm BASE của riêng nó: BỘ PHỤ ghép vào bộ chính (`Tier`).
"""
from __future__ import annotations

from dataclasses import dataclass

from .model import CURVE_TYPES, LOOK_PREFIXES, VIEW_PREFIX
from .rules import parse_layer

MAX_DEPTH = 8
_VIEWS = (VIEW_PREFIX, *LOOK_PREFIXES)


@dataclass
class Tier:
    """1 bộ trong khung: bộ chính (đứng đầu danh sách) hoặc bộ phụ gom thành block to '<tên>_Z<cao>'."""
    name: str = ""
    parent: int = 0         # thứ tự của bộ chứa nó: chiều cao đo từ tấm BASE của bộ này
    gap: float = 0.0        # mặt trên tấm BASE của bộ này so với mặt trên tấm BASE bộ `parent` (mm)
    # chiều cao chỉnh trên phần mềm (core/assembly.set_tier_height), cùng cách đo với gap
    cad: float = 0.0            # chiều cao theo bản vẽ: tên block, có hình chiếu đứng thì theo hình chiếu (restack tính)
    z: float | None = None      # số người dùng đặt, None = theo bản vẽ
    was: float = 0.0            # `cad` lúc đặt z: bản vẽ đổi khác đi thì bỏ z, theo bản vẽ

    @property
    def height(self) -> float:
        return self.cad if self.z is None else self.z


def _children(insert) -> list:
    """Các block con đã đổi sang toạ độ bản vẽ; layer '0' lấy theo layer của block cha."""
    try:
        out = [e for e in insert.virtual_entities()
               if e.dxftype() == "INSERT" and not e.dxf.name.upper().startswith(_VIEWS)]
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


def _own_base(doc, insert, named, depth: int = 0) -> bool:
    """Trong block có tấm BASE, không kể BASE của bộ phụ nằm lồng bên trong."""
    if depth >= MAX_DEPTH or _direct_plate(doc, insert):
        return False
    for c in _children(insert):
        bn = named(c.dxf.name)
        if bn and bn.pos == "BASE":
            return True
        if not bn and _own_base(doc, c, named, depth + 1):
            return True
    return False


def _is_sub_set(doc, insert, named, depth: int = 0) -> bool:
    """Block to của 1 bộ phụ: tên có đuôi _Z<cao>, bên trong có tấm BASE."""
    bn = named(insert.dxf.name)
    return bool(bn) and bn.pos == "LAP" and _own_base(doc, insert, named, depth)


def _is_group(doc, insert, named, depth: int = 0) -> bool:
    if depth >= MAX_DEPTH or _direct_plate(doc, insert):
        return False
    if _is_sub_set(doc, insert, named, depth):
        return True
    kids = [c for c in _children(insert) if _has_plate(doc, c)]
    parts = sum(1 for c in kids if named(c.dxf.name) or _is_group(doc, c, named, depth + 1))
    if named(insert.dxf.name):
        return parts >= 2
    return len(kids) >= 2 or parts >= 1


def _key(entity) -> str:
    """Handle của đối tượng gốc trong định nghĩa block (bản ảo không có handle riêng)."""
    source = getattr(entity, "source_of_copy", None) or getattr(entity, "origin_of_copy", None)
    return (source.dxf.handle if source is not None else None) or "0"


def expand(doc, inserts: list, named) -> tuple[list, list, list]:
    """(block linh kiện, cụm đã mở, các bộ).

    named(tên) -> BlockName, hoặc None nếu tên block không ghi vị trí lắp.
    block linh kiện: [(insert, mã định danh, thứ tự bộ, các block cụm chứa nó từ ngoài vào: (tên, mã, là bộ phụ))] – trong cụm thì mã là 'handle cụm.handle con' để 2 lần chèn
    cùng cụm vẫn phân biệt được. cụm đã mở: [(tên, số linh kiện bên trong)]. các bộ: [Tier], đầu tiên là mọi thứ
    không nằm trong bộ phụ nào.
    """
    parts, groups, tiers = [], [], [Tier()]

    def walk(ins, handle, depth, tier, inside):
        if not _is_group(doc, ins, named, depth):
            parts.append((ins, handle, tier, inside))
            return
        extra = _is_sub_set(doc, ins, named, depth)
        inside = (*inside, (ins.dxf.name, handle, extra))
        if extra:
            tiers.append(Tier(ins.dxf.name, tier, named(ins.dxf.name).gap))
            tier = len(tiers) - 1
        for c in _children(ins):
            if named(c.dxf.name) or _has_plate(doc, c):
                walk(c, f"{handle}.{_key(c)}", depth + 1, tier, inside)

    for ins in inserts:
        before = len(parts)
        if not _has_plate(doc, ins) and _only_views(doc, ins.dxf.name):
            continue                     # cụm chỉ gồm block hình chiếu: không phải linh kiện
        if _is_group(doc, ins, named):
            walk(ins, ins.dxf.handle, 0, 0, ())
            groups.append((ins.dxf.name, len(parts) - before))
        else:
            parts.append((ins, ins.dxf.handle, 0, ()))
    return parts, groups, tiers


def _only_views(doc, name: str, depth: int = 0) -> bool:
    """Block chỉ chứa (trực tiếp hoặc qua cụm con) các block hình chiếu."""
    items = list(doc.blocks.get(name) or ())
    if not items or depth >= MAX_DEPTH:
        return False
    return all(e.dxftype() == "INSERT" and (e.dxf.name.upper().startswith(_VIEWS)
                                            or _only_views(doc, e.dxf.name, depth + 1)) for e in items)
