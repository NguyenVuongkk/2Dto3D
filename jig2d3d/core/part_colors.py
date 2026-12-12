"""9 màu cơ bản của AutoCAD (ACI 1–9) để tô riêng từng linh kiện; 0 = tự động (màu mặc định của phần mềm)."""

PART_COLORS = {
    1: ("Đỏ", (255, 0, 0)),
    2: ("Vàng", (255, 255, 0)),
    3: ("Xanh lá", (0, 255, 0)),
    4: ("Xanh lơ", (0, 255, 255)),
    5: ("Xanh dương", (0, 0, 255)),
    6: ("Hồng tím", (255, 0, 255)),
    7: ("Trắng", (255, 255, 255)),
    8: ("Xám đậm", (128, 128, 128)),
    9: ("Xám nhạt", (192, 192, 192)),
}


def part_rgb(aci: int):
    """(r, g, b) 0–255 của màu đã chọn; None = tự động."""
    c = PART_COLORS.get(aci)
    return c[1] if c else None
