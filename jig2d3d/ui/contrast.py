"""Tính màu hiển thị đủ tương phản với nền (hàm thuần, không phụ thuộc Qt – dùng cho khung 2D)."""
from __future__ import annotations

import colorsys

RGB = tuple[int, int, int]


def hex_to_rgb(h: str) -> RGB:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _lin(c: int) -> float:
    x = c / 255.0
    return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4


def luminance(rgb: RGB) -> float:
    """Độ sáng tương đối theo WCAG (0 = đen, 1 = trắng)."""
    r, g, b = rgb
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast_ratio(a: RGB, b: RGB) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = (la, lb) if la >= lb else (lb, la)
    return (hi + 0.05) / (lo + 0.05)


def _from_hls(h: float, l: float, s: float) -> RGB:
    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return round(r * 255), round(g * 255), round(b * 255)


def display_rgb(rgb: RGB, bg: RGB, min_ratio: float = 3.0) -> RGB:
    """Màu dùng để VẼ: giữ nguyên nếu đã đủ tương phản với nền, nếu không thì làm sáng
    (nền tối) hoặc làm tối (nền sáng) tới mức vừa đủ, giữ nguyên sắc màu và độ bão hoà."""
    rgb = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
    if contrast_ratio(rgb, bg) >= min_ratio:
        return rgb
    h, l, s = colorsys.rgb_to_hls(rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0)
    target = 1.0 if luminance(bg) < 0.5 else 0.0
    lo, hi = l, target
    if contrast_ratio(_from_hls(h, hi, s), bg) < min_ratio:
        return _from_hls(h, hi, s)           # không thể đạt hơn nữa
    for _ in range(28):
        mid = (lo + hi) / 2.0
        if contrast_ratio(_from_hls(h, mid, s), bg) >= min_ratio:
            hi = mid
        else:
            lo = mid
    return _from_hls(h, hi, s)


def aci_rgb(aci: int):
    """Màu ACI của layer -> (r, g, b) hiển thị; 7 / theo khối / theo layer hiện màu sáng trên nền tối."""
    if aci in (7, 0, 256):
        return (235, 235, 235)
    from ezdxf.colors import aci2rgb    # import muộn: ezdxf nặng
    r = aci2rgb(aci)
    return (r.r, r.g, r.b)
