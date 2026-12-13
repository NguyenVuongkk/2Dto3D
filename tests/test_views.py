"""Hình chiếu ghép: STEP -> DXF 3 hình -> STEP phải ra đúng khối ban đầu."""
import ezdxf
import pytest

from jig2d3d.core import views
from jig2d3d.core.views import compare, export_views, load_solids, make_sample, rebuild


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    d = tmp_path_factory.mktemp("views")
    step = str(d / "ke_L.step")
    make_sample(step)
    solids = load_solids([step])
    dxf = str(d / "ke_L.dxf")
    export_views(solids, dxf)
    return d, solids, dxf


def test_round_trip(sample):
    _, solids, dxf = sample
    (part,) = rebuild(dxf)
    assert part.name == "ke_L" and sorted(part.views) == ["CANH", "DUNG", "TREN"]
    assert part.size == pytest.approx((30, 45, 35), abs=0.01)
    d = compare(solids[0][1], part.shape)
    assert d.same, (d.missing, d.extra)


def test_position_on_sheet_is_free(sample):
    """Dời 1 hình đi chỗ khác (kèm chữ tên) không làm đổi khối."""
    d, solids, dxf = sample
    doc = ezdxf.readfile(dxf)
    for e in doc.modelspace():
        x = e.dxf.center.x if e.dxftype() == "CIRCLE" else (
            e.dxf.insert.x if e.dxftype() == "TEXT" else e.get_points()[0][0])
        if x > 50:                      # cụm hình @CANH nằm bên phải
            e.translate(200, 0, 0)
    moved = str(d / "moved.dxf")
    doc.saveas(moved)
    assert compare(solids[0][1], rebuild(moved)[0].shape).same


def test_size_mismatch(sample):
    d, _, dxf = sample
    doc = ezdxf.readfile(dxf)
    for e in doc.modelspace().query('*[layer=="PHOI 45"]'):
        e.dxf.layer = "PHOI 44"
    bad = str(d / "bad.dxf")
    doc.saveas(bad)
    with pytest.raises(ValueError, match="không khớp"):
        rebuild(bad)


def test_projected_silhouette_matches_sample(tmp_path, monkeypatch):
    """Khối nhiều cao độ: viền/lỗ lấy bằng chiếu lưới (cắt lát mất hàng giờ) vẫn dựng lại đúng khối."""
    from jig2d3d.core import step_drawing
    monkeypatch.setattr(step_drawing, "MAX_SLICES", 0)
    step, out = str(tmp_path / "ke.step"), str(tmp_path / "ke.dxf")
    views.make_sample(step)
    solids = views.load_solids([step])
    views.export_views(solids, out)
    d = views.compare(solids[0][1], views.rebuild(out)[0].shape)
    assert d.same, (d.missing, d.extra)


def test_failed_boolean_is_not_reported_as_mismatch():
    """Phép khối hỏng trả về rỗng: thiếu = cả khối gốc, thừa = cả khối dựng lại."""
    d = views.Difference(1000.0, 1001.0, 1000.0, 1001.0)
    assert d.failed and not d.same
    assert not views.Difference(1000.0, 900.0, 100.0, 0.0).failed
