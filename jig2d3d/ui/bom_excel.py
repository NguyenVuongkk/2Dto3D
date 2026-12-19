"""Xuất Excel bảng linh kiện gia công theo mẫu BOM của người dùng: sheet 'BOM', 3 cột Mã linh kiện, Vật liệu,
Số lượng (tổng), không tô màu / kẻ khung."""
from __future__ import annotations

from ..core.assembly import Assembly
from ..core.bom import machined_parts
from ..core.materials import material_label
from ..i18n import tr
from .asm_pdf import drawing_code, table_order

HEADERS = ("Mã linh kiện", "Vật liệu", "Số lượng")
WIDTHS = (20, 22, 12)


def machined_summary(asm: Assembly) -> list[tuple[str, str, int]]:
    """[(mã linh kiện, vật liệu, tổng số lượng)] của bảng 'Linh kiện gia công', thứ tự như bảng đó.
    Cùng mã và vật liệu thì cộng làm 1 dòng; linh kiện bỏ tích không tính (như bản vẽ PDF)."""
    shown = asm.only_shown()
    total: dict[tuple[str, str], int] = {}
    for p in table_order(shown, machined_parts(shown)):
        key = (drawing_code(p), material_label(p.material) if p.material else "")
        total[key] = total.get(key, 0) + asm.sets
    return [(code, material, qty) for (code, material), qty in total.items()]


def export_bom_excel(asm: Assembly, path: str):
    import openpyxl

    rows = machined_summary(asm)
    if not rows:
        raise ValueError(tr("Không có gì để xuất."))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BOM"
    ws.append([tr(h) for h in HEADERS])
    for row in rows:
        ws.append(list(row))
        for cell in ws[ws.max_row][:2]:
            cell.data_type = "s"                  # tên bắt đầu bằng '=' vẫn là chữ, không thành công thức
    for col, width in zip("ABC", WIDTHS):         # độ rộng như mẫu, chữ dài hơn thì nới ra
        # chữ Hán rộng gấp đôi chữ Latin
        longest = max(sum(2 if ord(ch) > 0x2E7F else 1 for ch in str(c.value or "")) for c in ws[col])
        ws.column_dimensions[col].width = max(width, longest + 2)
    wb.save(path)
