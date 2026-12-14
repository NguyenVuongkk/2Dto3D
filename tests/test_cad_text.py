"""Chữ Trung dùng font bigfont của CAD: phải khắc được, đúng cỡ CAD, cùng đường đáy với chữ Latin."""
import struct

import ezdxf
import numpy as np
import pytest

from jig2d3d.core.bigfont import BigFont
from jig2d3d.core.model import JigModel

SIZE = 128


def bigfont_bytes(chars="国全") -> bytes:
    """Font bigfont tối thiểu: mỗi chữ là 1 hình vuông 100x100 trong ô 128, bước 148."""
    square = b"\0" + bytes([2, 8, 10, 10, 1, 8, 100, 0, 8, 0, 100, 8, 156, 0, 8, 0, 156, 2, 8, 118, 246, 8, 20, 0, 0])
    shapes = {0: b"test\0" + bytes([SIZE, 0, 2, SIZE, 0])}
    for c in chars:
        raw = c.encode("gbk")
        shapes[raw[1] << 8 | raw[0]] = square
    head = b"AutoCAD-86 bigfont 1.0\r\n\x1a" + struct.pack("<HHH", 8, len(shapes), 1) + struct.pack("<HH", 0xB0, 0xF7)
    off = len(head) + 8 * len(shapes)
    index, body = b"", b""
    for code, rec in shapes.items():
        index += struct.pack("<HHI", code, len(rec), off + len(body))
        body += rec
    return head + index + body


def drawing(tmp_path, add_text) -> JigModel:
    (tmp_path / "thu_bigfont.shx").write_bytes(bigfont_bytes())
    d = ezdxf.new("R2018")
    d.header["$INSUNITS"] = 4
    st = d.styles.add("cad", font="txt.shx")
    st.dxf.bigfont = "thu_bigfont.shx"
    msp = d.modelspace()
    d.layers.add("PHOI 5")
    d.layers.add("KHAC")
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
    add_text(msp, {"layer": "KHAC", "style": "cad"})
    path = tmp_path / "chu.dxf"
    d.saveas(path)
    return JigModel(str(path))


def test_bigfont_strokes():
    f = BigFont(bigfont_bytes())
    assert f.ref == (10, 110)
    (square,) = f.strokes("全")
    assert square[0] == square[-1] == (10, 10)
    assert f.advance("全") == 148
    assert f.strokes("A") is None


@pytest.mark.parametrize("add_text, cjk_height, baseline", [
    (lambda m, a: m.add_mtext("AE {\\H1.4x;全国}", dxfattribs={**a, "char_height": 5, "insert": (10, 25)}), 7, 18),
    (lambda m, a: m.add_text("AE 全国", height=5, dxfattribs={**a, "insert": (10, 20)}), 5, 20),
])
def test_chinese_keeps_cad_size_on_latin_baseline(tmp_path, add_text, cjk_height, baseline):
    model = drawing(tmp_path, add_text)
    groups, strokes, missing = model._laser_texts("KHAC")
    assert not missing and len(strokes) == 2
    latin = np.vstack([v for g in groups for v in g])
    for s in strokes:
        # ô vuông của font thử: từ 10 đến 110 trong ô chữ cao 128
        assert s[:, 1].min() == pytest.approx(baseline + cjk_height * 10 / SIZE, abs=0.02)
        assert s[:, 1].max() == pytest.approx(baseline + cjk_height * 110 / SIZE, abs=0.02)
        assert s[:, 0].min() > latin[:, 0].max() + 1      # còn dấu cách giữa Latin và chữ Trung
    assert latin[:, 1].min() == pytest.approx(baseline, abs=0.15)
    step = strokes[1][:, 0].min() - strokes[0][:, 0].min()
    assert step == pytest.approx(cjk_height * 148 / SIZE, abs=0.02)
    assert model.engrave_region("F").area > 0


def test_missing_glyph_reported(tmp_path, monkeypatch):
    from jig2d3d.core import cad_text
    monkeypatch.setattr(cad_text, "_ttf_glyph", lambda *a: None)
    model = drawing(tmp_path, lambda m, a: m.add_text("A 龘", height=5, dxfattribs={**a, "insert": (10, 20)}))
    assert any("龘" in i.message for i in model.issues)


def test_custom_latin_shx_is_read_directly(tmp_path):
    """Font SHX tự chế (chữ Việt) không có TTF tương ứng -> khắc nét đơn đúng theo font."""
    bar = b"\x02\x08\x00\x00\x01\x08\x00\x15\x02\x08\x0a\xeb\x00"     # 1 vạch đứng cao 21, bước 10
    info = b"thu\0" + bytes([21, 7, 0, 0, 0, 0])
    data = b"AutoCAD-86 unifont 1.0\r\n\x1a" + struct.pack("<HHH", 2, 0, len(info)) + info
    data += struct.pack("<HH", ord("ệ"), len(bar) + 1) + b"\0" + bar
    (tmp_path / "thu_latin_vn.shx").write_bytes(data)
    d = ezdxf.new("R2018")
    d.header["$INSUNITS"] = 4
    d.styles.add("vn", font="thu_latin_vn.shx")
    msp = d.modelspace()
    d.layers.add("PHOI 5")
    d.layers.add("KHAC")
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 40), (0, 40)], close=True, dxfattribs={"layer": "PHOI 5"})
    msp.add_text("ệệ", height=4.2, dxfattribs={"layer": "KHAC", "style": "vn", "insert": (10, 20)})
    d.saveas(tmp_path / "vn.dxf")
    model = JigModel(str(tmp_path / "vn.dxf"))
    groups, strokes, missing = model._laser_texts("KHAC")
    assert not groups and not missing and len(strokes) == 2
    assert strokes[0] == pytest.approx(np.array([(10, 20), (10, 24.2)]))
    assert strokes[1][0, 0] == pytest.approx(12)
