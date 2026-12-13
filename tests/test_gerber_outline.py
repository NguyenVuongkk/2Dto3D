import math

import ezdxf

from jig2d3d.gerber_outline import merge_outline


def test_rounded_rect_one_closed_polyline(tmp_path):
    # 100x60, bo góc R5, vẽ lộn xộn có khe hở 0.003; kèm 1 lỗ tròn trọn
    g = """%FSLAX34Y34*%
%MOMM*%
%ADD10C,0.1*%
G75*
D10*
X50000Y0D02*
G01*X950000Y0D01*
G03*X1000000Y50000I0J50000D01*
G01*X1000000Y550000D01*
G03*X950000Y600000I-50000J0D01*
G01*X50000Y600030D01*
G03*X0Y550000I0J-50000D01*
G01*X0Y50000D01*
G03*X50000Y0I50000J0D01*
X300000Y300000D02*
G03*X300000Y300000I100000J0D01*
M02*
"""
    f = tmp_path / "o.gko"
    f.write_text(g)
    r = merge_outline(str(f), 0.01)
    assert r["closed"] == 2 and not r["open"]
    msp = ezdxf.readfile(r["dxf"]).modelspace()
    polys = list(msp.query("LWPOLYLINE"))
    assert len(polys) == 2 and all(p.closed for p in polys)
    outer = [p for p in polys if p.dxf.layer == "BIEN_DANG"][0]
    assert len(outer) == 8
    xs = [v[0] for v in outer.get_points("xy")]
    assert min(xs) == 0 and max(xs) == 100
