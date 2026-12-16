"""BOM của bộ lắp ghép: số bộ cần sản xuất và 3 bảng.

  1. Linh kiện gia công   : SL tổng = SL 1 bộ × số bộ
  2. Linh kiện tiêu chuẩn : tên block bắt đầu bằng 'lktc_' (tự nhận dạng), SL tổng như trên
  3. Bảng phụ             : dòng chuyển từ bảng 1, 2 sang (không còn ở bảng cũ) hoặc gõ thêm; chỉ có tổng
                            số lượng do người dùng điền, không nhân theo số bộ

Block khác tên chỉ vì chiều cao (GA_Z2, GA_Z5) là CÙNG 1 linh kiện (shape_key): gộp 1 dòng và chuyển bảng cùng
nhau. Số lượng cần gia công của một linh kiện là tổng số lượng của nó, dù nằm ở bảng nào.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

STANDARD_PREFIX = "lktc_"


def is_standard(name: str) -> bool:
    return name.casefold().startswith(STANDARD_PREFIX) and len(name) > len(STANDARD_PREFIX)


_OWN_HEIGHT = re.compile(r"_[Hh]\s*\d+(?:[.,]\d+)?$")


def drop_height(name: str) -> str:
    """Bỏ đuôi '_H<cao>' (chiều cao của chính linh kiện, chỉ để ghi chú): 'kep_Z-10_H41' -> 'kep_Z-10'."""
    return _OWN_HEIGHT.sub("", name)


def own_height_tag(name: str) -> str:
    """Đuôi '_H<cao>' của tên block, không có thì rỗng."""
    m = _OWN_HEIGHT.search(name)
    return m.group(0) if m else ""


def strip_standard(name: str) -> str:
    """Tên để hiển thị: bỏ tiền tố đánh dấu linh kiện tiêu chuẩn."""
    return name[len(STANDARD_PREFIX):] if is_standard(name) else name


@dataclass
class ExtraRow:
    """1 dòng bảng phụ. block != '': chuyển từ bảng chính; block == '': dòng gõ thêm (code, alias, material)."""
    qty: int = 0
    block: str = ""
    code: str = ""
    alias: str = ""
    material: str = ""


def part_code_of(p) -> str:
    """Mã bản vẽ = tên block bỏ phần đuôi vị trí lắp và chiều cao."""
    return (p.named or p.bn).code or strip_standard(p.block)


def shape_key(p) -> tuple:
    """Nhận ra cùng 1 linh kiện đặt ở nhiều chiều cao: cùng mã, loại, chiều dày, diện tích viền và thể tích."""
    return (part_code_of(p).casefold(), is_standard(p.block), round(p.T, 2), round(p.plate.area),
            round(p.volume / 100))


def moved_blocks(asm) -> set[str]:
    return {p.block for r in asm.extra for p in row_parts(asm, r)}


def machined_parts(asm) -> list:
    """Linh kiện của bảng 'Linh kiện gia công'."""
    moved = moved_blocks(asm)
    return [p for p in asm.parts if p.block not in moved and not is_standard(p.block)]


def standard_parts(asm) -> list:
    """Linh kiện của bảng 'Linh kiện tiêu chuẩn'."""
    moved = moved_blocks(asm)
    return [p for p in asm.parts if p.block not in moved and is_standard(p.block)]


def row_parts(asm, row: ExtraRow) -> list:
    if not row.block:
        return []
    keys = {shape_key(p) for p in asm.parts if p.block == row.block}
    return [p for p in asm.parts if shape_key(p) in keys]


def move_to_extra(asm, block: str) -> ExtraRow | None:
    """Chuyển linh kiện sang bảng phụ; số lượng điền sẵn bằng SL tổng lúc chuyển (sau đó người dùng tự sửa)."""
    row = ExtraRow(block=block)
    count = len(row_parts(asm, row))
    if not count or block in moved_blocks(asm):
        return None
    row.qty = count * asm.sets
    asm.extra.append(row)
    return row


def remove_row(asm, row: ExtraRow):
    """Dòng chuyển sang thì trở về bảng cũ; dòng gõ thêm thì mất."""
    asm.extra[:] = [r for r in asm.extra if r is not row]


def extra_to_json(asm) -> list[dict]:
    out = []
    for r in asm.extra:
        if r.block:
            out.append({"block": r.block, "qty": r.qty})
        else:
            out.append({"code": r.code, "alias": r.alias, "material": r.material, "qty": r.qty})
    return out


def extra_from_json(data, blocks: set[str]) -> tuple[list[ExtraRow], list[str]]:
    """(các dòng bảng phụ, tên block đã lưu mà bản vẽ không còn). Dữ liệu sai kiểu -> ValueError/TypeError."""
    rows: list[ExtraRow] = []
    missing: list[str] = []
    for d in data:
        row = ExtraRow(qty=max(0, int(d["qty"])), block=str(d.get("block", "")), code=str(d.get("code", "")),
                       alias=str(d.get("alias", "")), material=str(d.get("material", "")))
        if row.block and row.block not in blocks:       # block vừa được gắn thêm đuôi '_H..'
            row.block = next((b for b in sorted(blocks) if drop_height(b) == row.block), row.block)
        if row.block and row.block not in blocks:
            missing.append(row.block)
        else:
            rows.append(row)
    return rows, missing
