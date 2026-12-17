"""Nhiều khung 'lapghep' trong 1 bản vẽ: mỗi khung là 1 bộ lắp ráp riêng.

Tên bộ = chữ (TEXT/MTEXT) nằm ngay dưới khung, không có chữ thì 'Bo1', 'Bo2'… theo thứ tự đọc. Các khung chồng
lên nhau (vẽ đè, khung trong khung) tính là 1 bộ. Chỉ có 1 bộ thì mọi thứ như trước (không đặt tên).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

from shapely.ops import unary_union

from .batch import _order, _texts, safe_name, unique_names
from .model import JigModel

MAX_GAP_ABS = 60.0      # chữ cách mép dưới khung tối đa (mm) hoặc 0.15 chiều cao khung, lấy số lớn hơn
MAX_GAP_REL = 0.15


@dataclass
class AsmSet:
    name: str           # rỗng khi bản vẽ chỉ có 1 bộ
    inserts: list       # block ngoài cùng nằm trong khung của bộ


def _merge(frames: list) -> list:
    """Gộp các khung chồng diện tích lên nhau."""
    out: list = []
    for f in frames:
        hit = [g for g in out if g.intersection(f).area > 1.0]
        out = [g for g in out if g not in hit] + [unary_union([f, *hit])]
    return out


def _name_below(frame, texts, frames) -> str:
    from shapely.geometry import Point
    x0, y0, x1, y1 = frame.bounds
    limit = max(MAX_GAP_ABS, MAX_GAP_REL * (y1 - y0))
    best = None
    for text, cx, ytop, cy in texts:
        gap = y0 - ytop
        if not (x0 <= cx <= x1 and -1.0 <= gap <= limit) or any(f.contains(Point(cx, cy)) for f in frames):
            continue
        if best is None or gap < best[0]:
            best = (gap, text)
    return safe_name(best[1], 40) if best else ""


def asm_sets(base: JigModel) -> list[AsmSet]:
    """Các bộ lắp ráp của bản vẽ, xếp từ trên xuống, trái sang phải. Khung không có block thì bỏ qua."""
    if not base.asm_inserts:
        return []
    frames = _merge(base.asm_frames)
    members = [[i for i, c in zip(base.asm_inserts, base.asm_at) if f.contains(c)] for f in frames]
    used = [(f, m) for f, m in zip(frames, members) if m]
    if len(used) < 2:
        return [AsmSet("", list(base.asm_inserts))]
    used = [used[i] for i in _order([f for f, _ in used])]
    texts = _texts(base.doc)
    names = [_name_below(f, texts, frames) or f"Bo{n + 1}" for n, (f, _) in enumerate(used)]
    return [AsmSet(name, m) for name, (_, m) in zip(unique_names(names), used)]


def _parts_of(base: JigModel, inserts: list) -> tuple[set, set]:
    """(handle, tên block chữ thường) của mọi linh kiện trong các block, đã mở cụm."""
    from .assembly import parse_block_name
    from .groups import expand
    items, _ = expand(base.doc, inserts, lambda n: parse_block_name(n) is not None)
    return {h.upper() for _, h in items}, {i.dxf.name.lower() for i, _ in items}


def use_set(base: JigModel, sets: list[AsmSet], index: int) -> JigModel:
    """Bản của base chỉ gồm 1 bộ (dùng chung dữ liệu đã đọc), để đưa vào build_assembly."""
    if len(sets) < 2:
        return base
    from .asm_views import _entry
    m = copy.copy(base)
    m.asm_inserts = sets[index].inserts
    mine_ids = {id(i) for i in m.asm_inserts}
    m.asm_at = [c for i, c in zip(base.asm_inserts, base.asm_at) if id(i) in mine_ids]
    m.asm_set = sets[index].name
    mine, mine_names = _parts_of(base, m.asm_inserts)
    others, other_names = _parts_of(base, [i for k, s in enumerate(sets) if k != index for i in s.inserts])

    def belongs(view) -> bool:
        source, _, handles, _ = _entry(view)
        if handles & mine:
            return True
        return not handles & others and (source in mine_names or source not in other_names)

    # block hình chiếu của bộ khác không được tính (tránh báo "thiếu BASE" / "hình chiếu đã cũ" oan)
    m.view_inserts = [v for v in base.view_inserts if belongs(v)]
    return m
