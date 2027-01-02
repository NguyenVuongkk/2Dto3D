"""Chép dán nét trong Thiết kế 2D (core/draft/clip.py)."""
import ezdxf
import numpy as np
import pytest

from jig2d3d.core.draft.command import Clipboard, Ctx, Runner
from jig2d3d.core.draft.document import Draft
from jig2d3d.core.draft.space import Space


class May:
    def __init__(self, bang=None, draft=None):
        self.d, self.noi = draft or Draft.new(), []
        self.ctx = Ctx(self.d, Space(self.d), [], {}, self.noi.append, clipboard=bang or Clipboard())
        self.r = Runner(self.ctx)

    def chep(self, *es, lenh="COPYCLIP"):
        self.ctx.space.sync()
        self.ctx.selection[:] = es or self.d.entities()
        self.r.start(lenh)

    def dan(self, cho="O"):
        self.r.start("PASTECLIP")
        self.r.send(cho)
        return self.d.entities()

    def khung(self):
        self.ctx.space.sync()
        return np.round(np.concatenate(self.ctx.space.extents()), 3).tolist()


def hai():
    bang = Clipboard()
    return May(bang), May(bang)


def block(may, ten, r=2.0, con=None):
    b = may.d.doc.blocks.new(ten)
    b.add_circle((0, 0), r, dxfattribs={"layer": "THR"})
    if con:
        b.add_blockref(con, (5, 0))
    return b


def chen(may, ten, p=(10, 10), **kw):
    with may.d.step("t"):
        return may.d.add("INSERT", {"name": ten, "insert": p, **kw})


def net(may, a=(10, 20), b=(30, 50), **kw):
    with may.d.step("t"):
        return may.d.add("LINE", {"start": a, "end": b, **kw})


def test_dan_theo_goc_trai_duoi():
    a, b = hai()
    net(a)
    a.chep()
    e, = b.dan((100.0, 200.0))
    assert e.dxf.start.isclose((100, 200)) and e.dxf.end.isclose((120, 230))
    assert e.doc is b.d.doc and e.dxf.handle in b.d.doc.entitydb


def test_dan_dung_toa_do_cu():
    a, b = hai()
    net(a)
    a.chep()
    e, = b.dan()
    assert e.dxf.start.isclose((10, 20))


def test_mot_buoc_hoan_tac_ca_layer():
    a, b = hai()
    a.d.add_layer("F2", 3)
    net(a, layer="F2")
    a.chep()
    buoc = len(b.d._undo)
    b.dan()
    assert b.d.find_layer("F2") and b.d.doc.layers.get("F2").color == 3
    assert len(b.d._undo) == buoc + 1
    b.d.undo()
    assert not b.d.entities() and not b.d.find_layer("F2")
    b.d.redo()
    assert len(b.d.entities()) == 1 and b.d.find_layer("F2")


def test_layer_co_san_giu_mau_cua_ban_nhan():
    a, b = hai()
    a.d.add_layer("F2", 3)
    b.d.add_layer("F2", 5)
    net(a, layer="F2")
    a.chep()
    b.dan()
    assert b.d.doc.layers.get("F2").color == 5


def test_sua_ban_goc_sau_khi_chep():
    a, b = hai()
    e = net(a)
    a.chep()
    with a.d.step("x"):
        a.d.remove(e)
    assert len(b.dan()) == 1


def test_dan_nhieu_lan_cung_ban_ve():
    a = May()
    net(a)
    a.chep()
    a.dan((0.0, 0.0))
    a.dan((5.0, 5.0))
    assert len(a.d.entities()) == 3
    assert len({e.dxf.handle for e in a.d.entities()}) == 3


def test_cat():
    a, b = hai()
    net(a)
    a.chep(lenh="CUTCLIP")
    assert not a.d.entities()
    assert len(b.dan()) == 1
    a.d.undo()
    assert len(a.d.entities()) == 1


def test_chua_chep_gi():
    a = May()
    a.r.start("PASTECLIP")
    assert a.r.ask is None and a.noi == ["Chưa chép nét nào."]


def test_block_cung_noi_dung_dung_chung():
    a, b = hai()
    for m in (a, b):
        block(m, "P1")
    chen(a, "P1")
    a.chep()
    b.dan()
    b.dan()
    assert {e.dxf.name for e in b.d.entities()} == {"P1"} and "P1_2" not in b.d.doc.blocks


def test_block_khac_noi_dung_doi_ten():
    a, b = hai()
    block(a, "P1", 2)
    block(b, "P1", 3)
    chen(a, "P1")
    a.chep()
    assert [e.dxf.name for e in b.dan()] == ["P1_2"]
    assert any("'P1_2'" in s for s in b.noi)
    assert b.d.doc.blocks.get("P1")[0].dxf.radius == 3 and b.d.doc.blocks.get("P1_2")[0].dxf.radius == 2
    assert [e.dxf.name for e in b.dan()] == ["P1_2", "P1_2"]        # dán lần nữa: dùng lại, không sinh P1_3
    assert "P1_3" not in b.d.doc.blocks
    c = May(a.ctx.clipboard)
    assert [e.dxf.name for e in c.dan()] == ["P1"]                  # bản chép không bị đổi tên theo


def test_block_long_nhau():
    """Block con khác nội dung: con và cha đều phải đổi tên, không thì cha dùng nhầm con cũ."""
    a, b = hai()
    for m, r in ((a, 2), (b, 3)):
        block(m, "CON", r)
        block(m, "CHA", 9, "CON")
    chen(a, "CHA")
    a.chep()
    e, = b.dan()
    cha = b.d.doc.blocks.get(e.dxf.name)
    assert e.dxf.name == "CHA_2" and cha[1].dxf.name == "CON_2"
    assert b.d.doc.blocks.get("CON_2")[0].dxf.radius == 2
    b.dan()
    assert "CHA_3" not in b.d.doc.blocks and "CON_3" not in b.d.doc.blocks


def test_giu_kieu_net_kieu_chu_xdata_attrib(tmp_path):
    a, b = hai()
    doc = a.d.doc
    doc.linetypes.add("DUT", [3.0, 2.0, -1.0])
    doc.styles.add("CHU", font="arial.ttf")
    doc.appids.add("JIG2D3D")
    block(a, "P1")
    e = net(a, linetype="DUT")
    e.set_xdata("JIG2D3D", [(1000, "STEP"), (1000, "C:/a.step")])
    with a.d.step("t"):
        a.d.add("TEXT", {"insert": (0, 0), "height": 3, "text": "Tiếng Việt", "style": "CHU"})
    ins = chen(a, "P1")
    ins.add_attrib("TEN", "A1", (10, 10))
    a.chep()
    b.dan((50.0, 60.0))
    fn = str(tmp_path / "b.dxf")
    b.d.save(fn)
    got = ezdxf.readfile(fn)
    assert not got.audit().errors
    line, chu, ins = got.modelspace()
    assert line.dxf.linetype == "DUT" and "DUT" in got.linetypes
    assert [t.value for t in line.get_xdata("JIG2D3D")][-1] == "C:/a.step"
    assert chu.dxf.text == "Tiếng Việt" and got.styles.get("CHU").dxf.font == "arial.ttf"
    assert ins.get_attrib_text("TEN") == "A1"
    assert ins.attribs[0].dxf.insert.isclose(ins.dxf.insert)


def test_kich_thuoc(tmp_path):
    a, b = hai()
    a.d.doc.dimstyles.add("KT", dxfattribs={"dimtxt": 5})
    for lat in (False, True):
        dim = a.d._msp.add_linear_dim(base=(0, 10), p1=(0, 0), p2=(40, 0), dimstyle="KT",
                                      dxfattribs={"extrusion": (0, 0, -1)} if lat else {})
        dim.render()
    a = May(a.ctx.clipboard, Draft(a.d.doc))
    dai = [np.round(np.concatenate(a.ctx.space.outline(e.dxf.handle)), 3) for e in a.d.entities()]
    a.chep()
    b.dan()
    b.ctx.space.sync()
    for cu, e in zip(dai, b.d.entities()):
        assert np.allclose(cu, np.concatenate(b.ctx.space.outline(e.dxf.handle)), atol=0.01)
        assert e.dxf.dimstyle == "KT"
    hinh = [x.name for x in b.d.doc.blocks if x.name.startswith("*D")]
    assert sorted(hinh) == sorted(e.dxf.geometry for e in b.d.entities())       # không để lại hình thừa
    a.chep()
    b.dan((500.0, 0.0))
    fn = str(tmp_path / "k.dxf")
    b.d.save(fn)
    assert not ezdxf.readfile(fn).audit().errors


def test_kich_thuoc_dung_chung_hinh():
    """Kích thước chép trong CAD có `insert`: hình đặt lệch khỏi chỗ gốc."""
    a, b = hai()
    a.d._msp.add_linear_dim(base=(0, 10), p1=(0, 0), p2=(40, 0)).render()
    e = a.d._msp[0]
    e.dxf.insert = (100, 0)
    a = May(a.ctx.clipboard, Draft(a.d.doc))
    khung = a.khung()
    a.chep()
    b.dan()
    assert b.khung() == khung


def test_mui_ten_rieng_cua_kieu_kich_thuoc():
    a, b = hai()
    for m, r in ((a, 1), (b, 2)):
        block(m, "MUI", r)
    a.d.doc.dimstyles.add("KT", dxfattribs={"dimblk": "MUI"})
    a.d._msp.add_linear_dim(base=(0, 10), p1=(0, 0), p2=(40, 0), dimstyle="KT").render()
    a = May(a.ctx.clipboard, Draft(a.d.doc))
    a.chep()
    b.dan()
    ten = b.d.doc.dimstyles.get("KT").dxf.dimblk
    assert ten == "MUI_2" and b.d.doc.blocks.get(ten)[0].dxf.radius == 1
    assert a.ctx.clipboard.clip.doc.dimstyles.get("KT").dxf.dimblk == "MUI"


def test_dan_vao_layer_dang_tat_thi_bao():
    a, b = hai()
    for m in (a, b):
        m.d.add_layer("F2")
    b.d.set_layer("F2", on=False)
    net(a, layer="F2")
    a.chep()
    b.dan()
    assert "1 nét vừa dán nằm trên layer đang tắt hoặc đóng băng." in b.noi


def test_xem_truoc_theo_con_tro():
    a = May()
    net(a)
    a.chep()
    a.r.start("PASTECLIP")
    line, = a.r.ask.preview((0.0, 0.0))
    assert np.allclose(line, [(0, 0), (20, 30)])


@pytest.mark.parametrize("so", [3000])
def test_chep_nhieu_net_van_nhanh(so):
    import time
    a, b = hai()
    with a.d.step("t"):
        for i in range(so):
            a.d.add("LWPOLYLINE", {"layer": "0"}, points=[(i, 0), (i, 5), (i + 1, 5)], format="xy")
    t = time.perf_counter()
    a.chep()
    b.dan((0.0, 0.0))
    assert len(b.d.entities()) == so and time.perf_counter() - t < 6


def test_hatch_khong_bam_vao_net_khac(tmp_path):
    a, b = hai()
    msp = a.d.doc.modelspace()
    vien = msp.add_lwpolyline([(0, 0), (10, 0), (10, 10)], close=True)
    hatch = msp.add_hatch(color=1)
    hatch.associate(hatch.paths.add_polyline_path([(0, 0), (10, 0), (10, 10)], is_closed=True), [vien])
    a = May(a.ctx.clipboard, Draft(a.d.doc))
    a.chep(hatch)
    e, = b.dan()
    assert not e.dxf.associative and not any(p.source_boundary_objects for p in e.paths)
    assert hatch.dxf.associative                            # bản gốc không đổi
