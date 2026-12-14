"""Hình chiếu đứng: kéo block HC_ trong CAD -> chiều cao 3D theo hình chiếu, XY theo bản vẽ gốc."""
import ezdxf
import pytest

from jig2d3d.core.asm_views import export_front_view
from jig2d3d.core.assembly import build_assembly
from jig2d3d.core.model import JigModel


def _box(doc, name, w, h, t):
    b = doc.blocks.new(name)
    b.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True, dxfattribs={"layer": f"PHOI {t}"})


@pytest.fixture
def drawing(tmp_path):
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    _box(doc, "A_BASE", 100, 80, 10)
    _box(doc, "B_Tren1_5", 30, 20, 5)
    _box(doc, "C_Tren2_8", 10, 10, 3)
    msp.add_lwpolyline([(-10, -10), (210, -10), (210, 110), (-10, 110)], close=True,
                       dxfattribs={"layer": "lapghep"})
    msp.add_blockref("A_BASE", (0, 0))
    msp.add_blockref("B_Tren1_5", (10, 10))
    msp.add_blockref("B_Tren1_5", (60, 10))          # cùng tên, khác X
    msp.add_blockref("C_Tren2_8", (15, 15))
    path = str(tmp_path / "asm.dxf")
    doc.saveas(path)
    asm = build_assembly(JigModel(path))
    views = str(tmp_path / "hc.dxf")
    assert export_front_view(asm, views) == 4
    return tmp_path, path, views


def _merge(tmp_path, source, views, edit):
    """Chép block hình chiếu vào bản vẽ gốc (như làm trong CAD), sửa bằng edit(msp) rồi dựng lại."""
    from ezdxf.addons import Importer
    doc = ezdxf.readfile(source)
    src = ezdxf.readfile(views)
    if "JIG2D3D" not in doc.appids:
        doc.appids.new("JIG2D3D")
    imp = Importer(src, doc)
    imp.import_entities(src.modelspace())
    imp.finalize()
    edit(doc.modelspace())
    out = str(tmp_path / "merged.dxf")
    doc.saveas(out)
    return build_assembly(JigModel(out))


def _views(msp, prefix):
    return [e for e in msp.query("INSERT") if e.dxf.name.startswith("HC_" + prefix)]


def _z(asm, block):
    return [(round(p.x0, 3), round(p.z0, 3)) for p in asm.parts if p.block == block]


def test_untouched_views_keep_heights(drawing):
    asm = _merge(*drawing, lambda msp: None)
    assert len(asm.parts) == 4 and not asm.errors, [i.message for i in asm.issues]
    assert _z(asm, "B_Tren1_5") == [(10, 10), (60, 10)] and _z(asm, "C_Tren2_8") == [(15, 15)]
    assert all(p.view_z is not None for p in asm.parts)


def test_height_from_view_wins_and_x_is_ignored(drawing):
    def edit(msp):
        _views(msp, "B_")[0].translate(500, 7, 0)     # kéo lên 7, dịch ngang lung tung
        for e in msp.query("INSERT"):                  # dời cả cụm hình chiếu: chiều cao tương đối không đổi
            if e.dxf.name.startswith("HC_"):
                e.translate(33, -250, 0)
    asm = _merge(*drawing, edit)
    assert _z(asm, "B_Tren1_5") == [(10, 17), (60, 10)], [i.message for i in asm.issues]
    assert _z(asm, "C_Tren2_8") == [(15, 15)]


def test_part_missing_from_view_keeps_name_height(drawing):
    def edit(msp):
        _views(msp, "B_")[0].translate(0, 7, 0)
        msp.delete_entity(_views(msp, "C_")[0])
    asm = _merge(*drawing, edit)
    assert _z(asm, "C_Tren2_8") == [(15, 15)]          # theo tên block: không chạy theo B đã nâng
    assert any("theo tên block: C_Tren2_8" in i.message for i in asm.issues)


def test_duplicate_view_blocks_conflict(drawing):
    def edit(msp):
        e = _views(msp, "C_")[0]
        copy = e.copy()
        msp.add_entity(copy)
        copy.translate(0, 4, 0)
    asm = _merge(*drawing, edit)
    assert any("độ cao khác nhau" in i.message for i in asm.errors)
    assert _z(asm, "C_Tren2_8") == [(15, 15)]
