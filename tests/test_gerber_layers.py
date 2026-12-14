"""Layer Gerber chèn vào bản vẽ jig để tham chiếu: phần mềm lờ đi."""
import ezdxf
import pytest

from jig2d3d.core.model import JigModel
from jig2d3d.core.rules import is_gerber_layer


@pytest.mark.parametrize("name", [
    "BOARD_OUTLINE", "BOT_SILK", "BOT_SOLDERMASK", "DRILL", "Defpoints", "PANEL", "TOP_PASTE", "TOP_SILK",
    "TOP_SOLDER", "F.Cu", "B_Mask", "Edge_Cuts", "GTL", "GKO", "GM1"])
def test_ten_gerber(name):
    assert is_gerber_layer(name)


@pytest.mark.parametrize("name", ["0", "PHOI 6", "F1.2", "B2", "THR", "BOT VAT C1", "LASER", "F 1,5x", "DAO"])
def test_khong_phai_gerber(name):
    assert not is_gerber_layer(name)


def test_khong_bao_layer_gerber(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    for layer, a, b in (("PHOI 6", 0, 100), ("TOP_SILK", 10, 20), ("LA_LA", 30, 40)):
        msp.add_lwpolyline([(a, a), (b, a), (b, b), (a, b)], close=True, dxfattribs={"layer": layer})
    path = tmp_path / "g.dxf"
    doc.saveas(path)
    msgs = " ".join(i.message for i in JigModel(str(path)).issues)
    assert "LA_LA" in msgs and "TOP_SILK" not in msgs
