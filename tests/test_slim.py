import ezdxf

from jig2d3d.slim import Options, slim_file


def _dxf(tmp_path):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for i in range(200):
        msp.add_line((i + 0.123456789, 0.987654321), (i + 10.1234567891, 5.5), dxfattribs={"layer": "F2"})
    msp.add_line((1, 1), (1, 1))                       # nét dài 0
    msp.add_line((0.123456789, 0.987654321), (10.1234567891, 5.5), dxfattribs={"layer": "F2"})  # trùng
    msp.add_lwpolyline([(0, 0), (50, 0), (50, 30), (0, 30)], close=True, dxfattribs={"layer": "PHOI 6"})
    fn = str(tmp_path / "a.dxf")
    doc.saveas(fn)
    return fn


def test_dxf_slim_ascii_and_binary(tmp_path):
    fn = _dxf(tmp_path)
    for binary in (False, True):
        out = str(tmp_path / f"o{binary}.dxf")
        a, b = slim_file(fn, out, Options(binary=binary))
        assert b < a
        doc = ezdxf.readfile(out)
        msp = doc.modelspace()
        assert len(msp.query("LINE")) == 200            # bỏ nét dài 0 và nét trùng
        assert len(msp.query("LWPOLYLINE")) == 1
        ln = msp.query("LINE").first
        assert abs(ln.dxf.start.x - 0.1235) < 1e-9


def test_gerber_slim(tmp_path):
    g = ("G04 comment*\n%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,Copper,L1,Top*%\n%ADD10C,0.5*%\nD10*\n"
         "X1000000Y2000000D02*\nX3123456Y2000000D01*\nX3123456Y4999999D01*\nM02*\n")
    fn = tmp_path / "t.gtl"
    fn.write_text(g)
    out = str(tmp_path / "o.gtl")
    slim_file(str(fn), out, Options())
    t = open(out).read()
    assert "G04" not in t and "%TF" not in t
    assert "%FSLAX44Y44*%" in t
    assert "X31235D01*" in t and "Y50000D01*" in t     # X lặp bị bỏ, làm tròn 4 lẻ
