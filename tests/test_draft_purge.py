"""Lệnh PU: bỏ đúng thứ không dùng, hoàn tác được, không đụng thứ đang dùng gián tiếp."""
import ezdxf
import pytest

from jig2d3d.core.draft import purge as pg
from jig2d3d.core.draft import sheets
from jig2d3d.core.draft.command import Ctx, Runner
from jig2d3d.core.draft.document import Draft
from jig2d3d.core.draft.space import Space


@pytest.fixture
def d(tmp_path):
    doc = ezdxf.new("R2010")
    for n in ("PHOI 6", "F2", "trong block", "chi ten chu", "thua"):
        doc.layers.add(n)
    doc.layers.add("net dut", linetype="DUT")
    doc.linetypes.add("DUT", [1, .5, -.5])
    doc.linetypes.add("THUA", [1, .5, -.5])
    doc.styles.add("VN", font="arial.ttf")
    doc.styles.add("CHU THUA", font="arial.ttf")
    doc.dimstyles.new("DIM DUNG", dxfattribs={"dimtxsty": "VN"})
    doc.dimstyles.new("DIM THUA")
    con, cha = doc.blocks.new("CON"), doc.blocks.new("CHA")
    con.add_line((0, 0), (1, 0), {"layer": "trong block"})
    cha.add_blockref("CON", (0, 0))
    thua, thua2 = doc.blocks.new("THUA"), doc.blocks.new("THUA TRONG")
    thua.add_blockref("THUA TRONG", (0, 0))
    thua2.add_circle((0, 0), 1, {"layer": "thua"})
    m = doc.modelspace()
    m.add_blockref("CHA", (5, 5), {"layer": "F2"})
    m.add_line((0, 0), (9, 0), {"layer": "net dut"})
    m.add_text("chi ten chu", dxfattribs={"layer": "PHOI 6"})
    m.add_linear_dim(base=(0, 5), p1=(0, 0), p2=(10, 0), dimstyle="DIM DUNG").render()
    doc.saveas(tmp_path / "a.dxf")
    return Draft.open(str(tmp_path / "a.dxf"))


def chay(d, *tra_loi):
    noi = []
    r = Runner(Ctx(d, Space(d), [], {}, noi.append))
    r.start("PU")
    for v in tra_loi:
        r.send(v)
    return noi


def ten(bang):
    return {x.dxf.name for x in bang}


def test_tim_dung_thu_thua(d):
    u = pg.unused(d)
    assert u.blocks == ["THUA", "THUA TRONG"]
    assert u.layers == ["chi ten chu", "thua"]          # chữ trùng tên layer không tính là dùng
    assert u.linetypes == ["THUA"] and u.styles == ["CHU THUA"] and u.dimstyles == ["DIM THUA"]


def test_bo_luu_hoan_tac(d, tmp_path):
    truoc = [ten(t) for t in (d.doc.block_records, d.doc.layers, d.doc.styles)]
    chay(d, "C")
    assert not pg.unused(d) and d.dirty
    d.save(str(tmp_path / "b.dxf"))
    doc = ezdxf.readfile(tmp_path / "b.dxf")
    assert not doc.audit().errors
    assert "THUA" not in doc.blocks and "CON" in doc.blocks and "thua" not in doc.layers and "trong block" in doc.layers
    assert d.undo() == "Dọn bản vẽ"
    assert [ten(t) for t in (d.doc.block_records, d.doc.layers, d.doc.styles)] == truoc
    d.redo()
    assert not pg.unused(d)
    d.undo()
    d.save(str(tmp_path / "c.dxf"))
    assert not ezdxf.readfile(tmp_path / "c.dxf").audit().errors


def test_chi_bo_block_roi_bo_layer(d):
    chay(d, "B")
    assert pg.unused(d).blocks == [] and "thua" in d.doc.layers
    chay(d, "L")
    assert "thua" not in d.doc.layers and "THUA" in d.doc.linetypes


def test_khong_bo(d):
    chay(d, "K")
    assert pg.unused(d).blocks and not d.dirty


def test_xoa_net_cuoi_thi_block_thanh_thua(d):
    with d.step("Xoá"):
        d.remove(next(e for e in d.entities() if e.dxftype() == "INSERT"))
    assert {"CHA", "CON"} <= set(pg.unused(d).blocks)
    chay(d, "C")
    d.undo()
    d.undo()
    assert len([e for e in d.entities() if e.dxftype() == "INSERT"]) == 1 and "CHA" in d.doc.blocks


def test_giu_layer_hien_hanh(d):
    d.layer = "thua"
    assert "thua" not in pg.unused(d).layers


def test_block_co_tu_dien_rieng(d, tmp_path):
    """Dữ liệu phụ của block (từ điển mở rộng) phải đi theo block, không thì AutoCAD báo lỗi."""
    rec = d.doc.blocks.get("THUA").block_record
    rec.new_extension_dict().add_dictionary("DU LIEU").add_dict_var("X", "1")
    so = len(d.doc.objects)
    chay(d, "C")
    assert len(d.doc.objects) == so - 3
    d.save(str(tmp_path / "b.dxf"))
    assert not ezdxf.readfile(tmp_path / "b.dxf").audit().errors
    d.undo()
    assert len(d.doc.objects) == so


def test_khung_in_xep_hang_va_trong_block():
    doc = Draft.new()
    hcn = lambda x, y, w=420, h=297: [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]       # noqa: E731
    b = doc.doc.blocks.new("KHUNG")
    b.add_lwpolyline(hcn(0, 0), close=True, dxfattribs={"layer": "KHUNGIN"})
    with doc.step("Vẽ"):
        for x, y in ((500, 0), (0, 10), (500, 400)):
            doc.add("LWPOLYLINE", {"layer": "banvein"}, points=[(*p, 0, 0, 0) for p in hcn(x, y)], closed=True)
        e = doc.add("INSERT", {"name": "KHUNG", "insert": (0, 400)})
        doc.add("LWPOLYLINE", {"layer": "0"}, points=[(*p, 0, 0, 0) for p in hcn(0, 0)], closed=True)
    assert [f[:2] for f in sheets.frames(doc)] == [(0, 400), (500, 400), (0, 10), (500, 0)]
    assert sheets.frames(doc, [e]) == [(0, 400, 420, 697)]
