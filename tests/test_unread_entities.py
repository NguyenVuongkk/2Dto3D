"""Hốc vẽ bằng đối tượng không phải nét (REGION, SOLID, MLINE…) trước đây mất hẳn trên 3D mà không báo gì."""
import pytest

from helpers_do_ben import dung_don
from jig2d3d.core.model import JigModel

VE = {"SOLID": lambda m, lay: m.add_solid([(60, 20), (80, 20), (60, 40), (80, 40)], dxfattribs={"layer": lay}),
      "MLINE": lambda m, lay: m.add_mline([(60, 20), (80, 20), (80, 40)], dxfattribs={"layer": lay}),
      "3DFACE": lambda m, lay: m.add_3dface([(60, 20), (80, 20), (80, 40), (60, 40)], dxfattribs={"layer": lay})}


@pytest.mark.parametrize("loai", VE)
def test_bao_khi_co_doi_tuong_khong_doc_duoc(loai, tmp_path):
    m = JigModel(dung_don(tmp_path / "a.dxf", lambda ms: VE[loai](ms, "F3")))
    assert [i for i in m.issues if i.layer == "F3" and loai in i.message and i.level == "warning"]
    m = JigModel(dung_don(tmp_path / "b.dxf", lambda ms: VE[loai](ms, "GHI_CHU")))
    assert not [i for i in m.issues if loai in i.message]          # layer không gia công thì im lặng


def test_chu_khac_khong_dung_duoc_phai_bao(tmp_path, monkeypatch):
    from ezdxf.addons import text2path

    def hong(*a, **k):
        raise RuntimeError("font hỏng")
    monkeypatch.setattr(text2path, "make_paths_from_entity", hong)
    m = JigModel(dung_don(tmp_path / "a.dxf", lambda ms: ms.add_text(
        "ABC", height=5, dxfattribs={"layer": "LASER", "insert": (50, 50)})))
    assert [i for i in m.errors if i.layer == "LASER" and "font hỏng" in i.message]


def test_chi_bao_o_tam_co_doi_tuong_do(tmp_path):
    """3 tấm, 1 tấm có SOLID: chỉ tấm đó báo. SOLID nằm trong block chèn trên tấm cũng phải báo."""
    import ezdxf
    from jig2d3d.core.batch import part_model, select_parts
    d = ezdxf.new()
    m = d.modelspace()
    for k in range(3):
        x = 200 * k
        m.add_lwpolyline([(x, 0), (x + 100, 0), (x + 100, 80), (x, 80)], close=True, dxfattribs={"layer": "PHOI 6"})
        m.add_circle((x + 20, 20), 5, dxfattribs={"layer": "F2"})
    m.add_solid([(260, 20), (280, 20), (260, 40), (280, 40)], dxfattribs={"layer": "F2"})
    d.blocks.new("HOC").add_solid([(0, 0), (9, 0), (0, 9), (9, 9)], dxfattribs={"layer": "F2"})
    m.add_blockref("HOC", (450, 40))
    d.saveas(tmp_path / "a.dxf")
    base = JigModel(str(tmp_path / "a.dxf"), auto_analyze=False)
    parts = sorted(select_parts(base).parts, key=lambda p: p.plate.bounds[0])
    bao = [any("SOLID" in i.message for i in part_model(base, p).issues) for p in parts]
    assert bao == [False, True, True]
