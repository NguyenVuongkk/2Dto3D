"""Bảng 30 màu để tô riêng từng linh kiện và nền khung 3D. Lưu dạng "#rrggbb"; chuỗi rỗng = tự động."""

COLUMNS = 6                  # số ô màu trên 1 hàng của bảng chọn
PART_COLORS = (
    "#ffffff", "#d9d9d9", "#a6a6a6", "#737373", "#404040", "#1a1a1a",
    "#c00000", "#ff0000", "#ff7f7f", "#ff66cc", "#ff00ff", "#7030a0",
    "#833c0b", "#c55a11", "#ff8c00", "#ffc000", "#ffff00", "#fff2a8",
    "#375623", "#00804d", "#00b050", "#00ff00", "#92d050", "#c6efce",
    "#002060", "#0000ff", "#0070c0", "#00b0f0", "#00ffff", "#bdd7ee",
)


def part_rgb(color: str):
    """(r, g, b) 0–255 của màu đã chọn; None = tự động."""
    if color not in PART_COLORS:
        return None
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
