"""Kiểm thử màu hiển thị 2D (GD2) và tự thu vừa khung (GD11)."""
from __future__ import annotations

import colorsys

import ezdxf
import pytest
from ezdxf import colors as dxf_colors

from jig2d3d.ui.contrast import contrast_ratio, display_rgb, hex_to_rgb

BG = hex_to_rgb("#1b2028")


def _aci_rgb(aci: int):
    c = dxf_colors.int2rgb(dxf_colors.DXF_DEFAULT_COLORS[aci])
    return int(c[0]), int(c[1]), int(c[2])


@pytest.mark.parametrize("aci", [1, 2, 3, 4, 5, 6, 7, 250])
def test_display_color_contrast_at_least_3(aci):
    out = display_rgb(_aci_rgb(aci), BG, 3.0)
    assert contrast_ratio(out, BG) >= 3.0
    hl = display_rgb(_aci_rgb(aci), BG, 7.0)
    assert contrast_ratio(hl, BG) >= 7.0


def test_display_color_keeps_hue_and_bright_colors_unchanged():
    assert display_rgb((255, 255, 0), BG) == (255, 255, 0)        # ACI 2 đã đủ sáng
    blue = display_rgb((0, 0, 255), BG)                          # ACI 5: được làm sáng
    assert blue != (0, 0, 255) and blue[2] >= blue[0] and blue[2] >= blue[1]
    h0 = colorsys.rgb_to_hls(0, 0, 1)[0]
    h1 = colorsys.rgb_to_hls(*[c / 255 for c in blue])[0]
    assert abs(h0 - h1) < 0.02
    gray = display_rgb((0, 0, 0), BG)                            # đen -> xám sáng, không ra màu
    assert gray[0] == gray[1] == gray[2] and contrast_ratio(gray, BG) >= 3.0


def test_view2d_recolor_highlight_and_autofit(tmp_path):
    from PySide6 import QtWidgets
    from jig2d3d.ui.view2d import View2D

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    doc = ezdxf.new()
    doc.layers.add("B2", color=5)
    doc.layers.add("F1", color=2)
    msp = doc.modelspace()
    msp.add_line((0, 0), (200, 0), dxfattribs={"layer": "B2"})
    msp.add_line((0, 50), (200, 50), dxfattribs={"layer": "F1"})
    v = View2D()
    v.resize(600, 400)
    v.show()
    v.load(doc)
    app.processEvents()
    b2 = v._layer_items["B2"][0]
    f1 = v._layer_items["F1"][0]
    pen_rgb = (b2.pen().color().red(), b2.pen().color().green(), b2.pen().color().blue())
    assert contrast_ratio(pen_rgb, BG) >= 3.0                    # nét xanh dương đã được làm sáng
    assert v._base[b2][0].color().name() == "#0000ff"            # dữ liệu gốc không đổi
    w0 = b2.pen().widthF()
    v.set_highlight("B2")
    assert b2.pen().widthF() > w0 and b2.opacity() == 1.0 and f1.opacity() < 1.0
    v.set_highlight(None)
    assert b2.pen().widthF() == pytest.approx(w0) and f1.opacity() == 1.0

    # GD11: đổi cỡ -> tự thu vừa; người dùng đã phóng thì giữ nguyên
    v.resize(900, 500)
    app.processEvents()
    s_fit = v.transform().m11()
    v.resize(450, 300)
    app.processEvents()
    assert v.transform().m11() < s_fit
    v.scale(2, 2)
    v._user_view = True
    s_user = v.transform().m11()
    v.resize(800, 500)
    app.processEvents()
    assert v.transform().m11() == pytest.approx(s_user)
    v.fit()
    assert v._user_view is False
    v.close()
