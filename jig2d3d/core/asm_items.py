"""Khung 'lapghep' có nhiều hạng mục lắp vào nhau (bộ chính + block to bộ phụ '<tên>_Z<cao>', core/groups.Tier).

Lắp chung chỉ để kiểm tra vị trí tương đối giữa các cụm; mỗi hạng mục là 1 đơn hàng riêng: BOM, số bộ, ngày giao, PDF,
Excel, STEP riêng. `split_items` tách bộ tổng thể đã dựng thành 1 `Assembly` cho mỗi hạng mục (dùng lại khối 3D đã
dựng, không dựng lại). Block to chèn nhiều lần vẫn là 1 hạng mục, BOM tính cho 1 lần chèn.
"""
from __future__ import annotations

import dataclasses
import re

from .assembly import (Assembly, Tier, _check_cad_material, _check_duplicates, finish_assembly, parse_block_name,
                       positions_path, tier_code)
from .batch import safe_name, unique_names
from .bom import part_code_of

_CODE = re.compile(r"KTD[-_ ]?(\d+)", re.IGNORECASE)
_SAME = ("material", "color", "alias")      # thông số sửa ở hạng mục, bộ tổng thể hiện theo


def _name(asm: Assembly, tier: int) -> str:
    """Mã hạng mục 'KTDxxxxxx' trong tên block to; không có thì tên block bỏ chiều cao; bộ chính để rời thì theo tấm BASE."""
    parts = [p for p in asm.parts if p.tier == tier]
    base = next((p for p in parts if p.bn.pos == "BASE"), parts[0])
    if tier:
        text = tier_code(asm.tiers[tier])
    else:
        outer = {p.big[0] for p in parts if p.big}
        text = next(iter(outer))[0] if len(outer) == 1 and all(p.big for p in parts) else part_code_of(base)
        bn = parse_block_name(text)
        text = bn.code if bn else text
    m = _CODE.search(text)
    return safe_name(f"KTD{m[1]}" if m else text, 40) or f"Bo{tier + 1}"


def item_tiers(asm: Assembly) -> list[int]:
    """Bộ đại diện của từng hạng mục (thứ tự trong asm.tiers); chỉ có 1 bộ thì rỗng."""
    if len(asm.tiers) < 2:
        return []
    seen, out = set(), []
    for k, t in enumerate(asm.tiers):
        if any(p.tier == k for p in asm.parts) and t.name.casefold() not in seen:
            seen.add(t.name.casefold())
            out.append(k)
    return out if len(out) > 1 else []


def split_items(asm: Assembly, doc) -> list[Assembly]:
    """Bộ riêng của từng hạng mục; bản vẽ chỉ có 1 hạng mục thì rỗng. Đánh dấu `asm` là bộ tổng thể."""
    tiers = item_tiers(asm)
    if not tiers:
        return []
    names = unique_names([_name(asm, k) for k in tiers])
    out = []
    for k, name in zip(tiers, names):
        src = [p for p in asm.parts if p.tier == k]
        base = next((p for p in src if p.bn.pos == "BASE"), None)
        zero = base.view_z if base is not None and base.view_z is not None else 0.0
        skip = 0
        while all(len(p.big) > skip and p.big[skip] == src[0].big[skip] for p in src):
            skip += 1
        parts = [dataclasses.replace(p, tier=0, big=p.big[skip:], bn=p.named or p.bn, shown=True, color="", alias="",
                                     sheet=False, side="", view_z=None if p.view_z is None else round(p.view_z - zero, 3) + 0.0)
                 for p in src]
        item = Assembly(parts=parts, tag=name, tiers=[Tier()], qr=asm.tier_qr.get(k, ""),
                        shared_from=positions_path(asm), main_item=k == 0)
        item.issues = [i for t, i in asm.tier_issues if t == k]
        _check_duplicates(item, item.issues.append)
        _check_cad_material(item, item.issues.append, doc)
        item.source = asm.source
        finish_assembly(item)
        out.append(item)
    asm.overview = tuple(names)
    asm.item_of = {k: tiers.index(next(j for j in tiers if asm.tiers[j].name.casefold() == t.name.casefold()))
                   for k, t in enumerate(asm.tiers) if any(p.tier == k for p in asm.parts)}
    pull(asm, out)
    return out


def pull(asm: Assembly, items: list[Assembly]):
    """Bộ tổng thể lấy vật liệu, màu, tên đang dùng ở từng hạng mục."""
    for tier, n in asm.item_of.items():
        mine, theirs = [p for p in asm.parts if p.tier == tier], items[n].parts
        same = [p.block for p in mine] == [q.block for q in theirs]
        by_name = {q.block: q for q in reversed(theirs)}
        for k, p in enumerate(mine):
            q = theirs[k] if same else by_name.get(p.block)
            if q is not None:
                for attr in _SAME:
                    setattr(p, attr, getattr(q, attr))
