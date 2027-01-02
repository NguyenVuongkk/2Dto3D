"""Lõi bản vẽ Thiết kế 2D: mở, lưu DXF không mất dữ liệu, hoàn tác / làm lại."""
import io
import os
import time

import ezdxf
import pytest
from ezdxf.math import Matrix44

from jig2d3d.core.draft.document import Draft, DraftError


def _line(d, a=(0, 0), b=(10, 0), **attribs):
    return d.add("LINE", {"start": a, "end": b, **attribs})


def _mot_net(d, **kw):
    with d.step("Vẽ"):
        return _line(d, **kw)


def _file(path, ver="R2010"):
    """DXF có những thứ phần mềm không dùng tới nhưng phải giữ."""
    doc = ezdxf.new(ver)
    for app in ("JIG2D3D", "GERBER_X"):
        doc.appids.new(app)
    la = doc.layers.add("PHOI 6 mặt trước 刻字", color=3)
    la.set_xdata("GERBER_X", [(1000, "gerber"), (1070, 5)])
    doc.dimstyles.new("KICH_THUOC", dxfattribs={"dimtxt": 3.5, "dimasz": 1.25})
    blk = doc.blocks.new("KTD000001-01")
    blk.add_circle((0, 0), 2)
    msp = doc.modelspace()
    ins = msp.add_blockref("KTD000001-01", (5, 6), dxfattribs={"rotation": 30, "layer": la.dxf.name})
    ins.set_xdata("JIG2D3D", [(1000, "STEP"), (1000, "D:\\linh kiện\\刻.step"), (1000, "Z+")])
    ins.add_attrib("MA", "số 1", (5, 7))
    msp.add_line((0, 0), (1, 1))
    doc.saveas(path)
    return str(path)


# ------------------------------------------------------------------ hoàn tác

def test_undo_redo_giu_handle():
    d = Draft.new()
    e = _mot_net(d)
    h = e.dxf.handle
    with d.step("Move"):
        d.change(e)
        e.translate(5, 5, 0)
    with d.step("Xoá"):
        d.remove(e)
    after = [(0, None), (1, (0, 0, 0)), (1, (5, 5, 0)), (0, None)]      # sau 0, 1, 2, 3 bước

    def check(n):
        count, start = after[n]
        assert len(d.entities()) == count
        if count:
            got = d.entities()[0]
            assert got is e and got.dxf.handle == h and got.dxf.start == start
            assert d.doc.entitydb[h] is e

    check(3)
    for n, name in ((2, "Xoá"), (1, "Move"), (0, "Vẽ")):
        assert d.undo() == name
        check(n)
    assert d.undo() is None
    for n, name in ((1, "Vẽ"), (2, "Move"), (3, "Xoá")):
        assert d.redo() == name
        check(n)
    assert d.redo() is None


def test_hoan_tac_xoa_tra_dung_thu_tu():
    d = Draft.new()
    with d.step("Vẽ"):
        es = [_line(d, a=(i, 0)) for i in range(6)]
    with d.step("Xoá"):
        for i in (4, 0, 2, 3):
            d.remove(es[i])
    assert d.entities() == [es[1], es[5]]
    with d.step("Vẽ thêm"):
        new = _line(d)
    assert d.entities() == [es[1], es[5], new]
    d.undo()
    d.undo()
    assert d.entities() == es


def test_loi_giua_buoc_tra_lai():
    d = Draft.new()
    with pytest.raises(ZeroDivisionError):
        with d.step("Hỏng"):
            _line(d)
            1 / 0
    assert d.entities() == [] and d.undo() is None and not d.dirty


def test_loi_giua_buoc_giu_duoc_lam_lai():
    d = Draft.new()
    e = _mot_net(d)
    with pytest.raises(ZeroDivisionError):
        with d.step("Hỏng"):
            d.change(e)
            e.dxf.start = (9, 9)
            d.remove(e)
            1 / 0
    assert d.entities() == [e] and e.dxf.start == (0, 0, 0)
    d.undo()
    with pytest.raises(ZeroDivisionError):
        with d.step("Hỏng"):
            _line(d)
            1 / 0
    assert d.redo() == "Vẽ" and d.entities() == [e]


def test_buoc_rong_khong_ghi():
    d = Draft.new()
    _mot_net(d)
    d.undo()
    rev = d.rev
    with d.step("Không làm gì"):
        pass
    assert d.rev == rev and d.undo() is None and d.redo() == "Vẽ"


def test_goi_ngoai_step():
    d = Draft.new()
    e = _mot_net(d)
    for call in (lambda: _line(d), lambda: d.remove(e), lambda: d.change(e), lambda: d.insert(e.copy())):
        with pytest.raises(RuntimeError):
            call()
    with d.step("Ngoài"):
        for call in (d.undo, d.redo, d.save, d.step("Trong").__enter__):
            with pytest.raises(RuntimeError):
                call()


def _them_mau(d):
    """Mỗi loại nét 1 cái kèm cách sửa tại chỗ: {loại: (nét, hàm sửa)}."""
    doc, msp = d.doc, d.doc.modelspace()
    doc.appids.new("JIG2D3D")
    doc.blocks.new("B").add_circle((0, 0), 1)
    ins = msp.add_blockref("B", (1, 2))
    ins.set_xdata("JIG2D3D", [(1000, "STEP")])
    ins.add_attrib("MA", "cũ", (1, 3))
    ins.add_attrib("SO", "2", (1, 4))
    lw = msp.add_lwpolyline([(0, 0, 0.5), (4, 0, 0), (4, 4, 0)], format="xyb", close=True)
    mt = msp.add_mtext("chữ cũ", {"insert": (1, 1)})
    ha = msp.add_hatch(color=2)
    ha.paths.add_polyline_path([(0, 0), (5, 0), (5, 5)])
    edge = ha.paths.add_edge_path()
    edge.add_line((0, 0), (1, 0))
    edge.add_arc((0, 0), 1, 0, 90)
    sp = msp.add_spline([(0, 0), (1, 2), (3, 1), (5, 5)])
    sp.control_points = [(0, 0), (1, 2), (3, 1), (5, 5)]
    pl = msp.add_polyline2d([(0, 0), (1, 0), (1, 1)])
    dim = msp.add_linear_dim(base=(0, 5), p1=(0, 0), p2=(10, 0))
    dim.render()

    def sua_ins(e):
        e.dxf.insert = (9, 9)
        e.attribs[0].dxf.text = "mới"
        e.delete_attrib("SO")
        e.add_attrib("THEM", "x", (0, 0))
        e.set_xdata("JIG2D3D", [(1000, "khác")])
        e.get_xdata("JIG2D3D").append(ezdxf.lldxf.types.dxftag(1070, 1))

    def sua_lw(e):
        e.append((7, 7))
        e[0] = (1, 1, 0, 0, -1)
        e.closed = False

    def sua_mt(e):
        e.text = "chữ mới"
        e.dxf.insert = (3, 3)

    def sua_ha(e):
        e.paths.paths[0].vertices.append((9, 9, 0))
        e.transform(Matrix44.translate(3, 0, 0))

    def sua_sp(e):
        e.control_points[0] = (8, 8, 0)
        e.fit_points.append((1, 1, 1))

    def sua_pl(e):
        e.vertices[0].dxf.location = (6, 6)
        e.append_vertex((8, 8))

    def dich(e):
        e.transform(Matrix44.translate(3, 4, 0))

    return {"INSERT": (ins, sua_ins), "LWPOLYLINE": (lw, sua_lw), "MTEXT": (mt, sua_mt), "HATCH": (ha, sua_ha),
            "SPLINE": (sp, sua_sp), "POLYLINE": (pl, sua_pl), "DIMENSION": (dim.dimension, dich)}


def _tags(e):
    """Nội dung nét (cùng nét con, hình của kích thước) đúng như sẽ ghi ra DXF."""
    from ezdxf.lldxf.tagwriter import TagCollector
    out = list(TagCollector.dxftags(e, dxfversion="AC1024"))
    if e.dxftype() == "DIMENSION":
        out += [t for x in e.get_geometry_block() for t in TagCollector.dxftags(x, dxfversion="AC1024")]
    return out


@pytest.mark.parametrize("kind", ["INSERT", "LWPOLYLINE", "MTEXT", "HATCH", "SPLINE", "POLYLINE", "DIMENSION"])
def test_hoan_tac_sua_tai_cho(kind):
    base = Draft.new()
    e, edit = _them_mau(base)[kind]
    d = Draft(base.doc)
    old = _tags(e)
    with d.step("Sửa"):
        d.change(e)
        edit(e)
    new = _tags(e)
    assert new != old
    for _ in range(2):
        assert d.undo() == "Sửa"
        assert _tags(e) == old
        assert d.redo() == "Sửa"
        assert _tags(e) == new
    d.undo()
    with d.step("Sửa lại"):                # trạng thái vừa trả về không dính với bản giữ để hoàn tác
        d.change(e)
        edit(e)
    assert d.undo() == "Sửa lại" and _tags(e) == old
    assert d.doc.entitydb[e.dxf.handle] is e


def test_xoa_insert_co_thuoc_tinh():
    base = Draft.new()
    e, _ = _them_mau(base)["INSERT"]
    d = Draft(base.doc)
    old = _tags(e)
    with d.step("Xoá"):
        d.remove(e)
    assert e not in d.entities()
    d.undo()
    assert d.entities()[0] is e and _tags(e) == old


def test_sua_hai_lan_trong_mot_buoc():
    d = Draft.new()
    e = _mot_net(d)
    with d.step("Sửa"):
        d.change(e)
        e.dxf.end = (20, 0)
        rev = d.rev
        d.change(e)
        e.dxf.end = (30, 0)
    assert d.changes_since(rev) == ({e.dxf.handle}, set())
    d.undo()
    assert e.dxf.end == (10, 0, 0)


# ------------------------------------------------------------------ thêm nét

def test_add():
    d = Draft.new()
    d.add_layer("F2")
    d.layer = "F2"
    with d.step("Vẽ"):
        a = _line(d)
        b = _line(d, layer="0")
        p = d.add("LWPOLYLINE", {}, points=[(0, 0, 1), (5, 0, 0)], format="xyb", closed=True)
        t = d.add("MTEXT", {"insert": (1, 1)}, text="刻字")
        with pytest.raises(TypeError):
            d.add("LINE", {}, sai_ten=1)
    assert (a.dxf.layer, b.dxf.layer) == ("F2", "0")
    assert p.closed and p.get_points("xyb") == [(0, 0, 1), (5, 0, 0)]
    assert t.text == "刻字"
    assert d.entities() == [a, b, p, t]


def test_insert_ban_chep():
    d = Draft.new()
    e = _mot_net(d)
    with d.step("Copy"):
        c = d.insert(e.copy())
        with pytest.raises(RuntimeError):
            d.insert(c)                    # đã nằm trong bản vẽ
    assert c.dxf.handle not in (None, e.dxf.handle) and d.entities() == [e, c]
    d.undo()
    assert d.entities() == [e]


# ------------------------------------------------------------------ dirty, changes_since

def test_dirty(tmp_path):
    d = Draft.open(_file(tmp_path / "a.dxf"))
    assert not d.dirty
    _mot_net(d)
    assert d.dirty
    d.undo()
    assert not d.dirty
    _mot_net(d)
    d.save()
    assert not d.dirty
    d.undo()
    assert d.dirty
    d.redo()
    assert not d.dirty
    d.undo()
    _mot_net(d)                            # rẽ nhánh: không còn đường về bản đã lưu
    assert d.dirty
    d.undo()
    assert d.dirty


def test_changes_since():
    d = Draft.new()
    r0 = d.rev
    a = _mot_net(d)
    r1 = d.rev
    b = _mot_net(d)
    ha, hb = a.dxf.handle, b.dxf.handle
    assert d.changes_since(d.rev) == (set(), set())
    assert d.changes_since(r0) == ({ha, hb}, set())
    assert d.changes_since(r1) == ({hb}, set())
    r2 = d.rev
    with d.step("Sửa"):
        d.change(a)
        a.dxf.end = (3, 3)
        d.remove(b)
    assert r0 < r1 < r2 < d.rev
    assert d.changes_since(r2) == ({ha}, {hb})
    r3 = d.rev
    d.undo()
    assert d.rev > r3 and d.changes_since(r3) == ({ha, hb}, set())
    d.redo()
    assert d.changes_since(r3) == ({ha}, {hb})


def test_changes_since_sau_khi_sua_layer():
    d = Draft.new()
    _mot_net(d)
    for act in (lambda: d.add_layer("F2"), lambda: d.set_layer("0", on=False), d.undo, d.redo):
        rev = d.rev
        act()
        assert d.rev > rev and d.changes_since(rev) is None
        assert d.changes_since(d.rev) == (set(), set())
    rev = d.rev
    e = _mot_net(d)
    assert d.changes_since(rev) == ({e.dxf.handle}, set())


def test_ban_ve_lon_van_nhanh():
    doc = ezdxf.new()
    msp = doc.modelspace()
    for i in range(60_000):
        msp.add_line((i, 0), (i, 1))
    d = Draft(doc)
    es = d.entities()
    t = time.perf_counter()
    for e in es[20_000:21_000]:            # 1000 bước nhỏ: mỗi bước không được duyệt lại cả bản vẽ
        rev = d.rev
        with d.step("Sửa"):
            d.change(e)
            e.dxf.end = (0, 0)
            d.remove(e)
        d.undo()
        d.changes_since(rev)
    assert time.perf_counter() - t < 2
    assert d.entities() == es


# ------------------------------------------------------------------ layer

def test_layer_khoa():
    d = Draft.new()
    d.add_layer("KHOA")
    with d.step("Vẽ"):
        e = _line(d, layer="khoa")         # CAD không phân biệt hoa thường
    d.set_layer("KHOA", locked=True)
    assert not d.editable(e) and d.visible(e)
    for call in (d.remove, d.change):
        with pytest.raises(DraftError, match="Layer 'khoa' đang khoá."):
            with d.step("Sửa"):
                call(e)
    assert d.entities() == [e]
    d.undo()
    assert d.editable(e)


def test_set_layer_hoan_tac():
    d = Draft.new()
    d.add_layer("F2", color=3)
    with d.step("Vẽ"):
        e = _line(d, layer="F2")
    la = d.doc.layers.get("F2")
    la.rgb = (1, 2, 3)
    d.set_layer("F2", on=False, color=5)
    assert la.is_off() and la.color == 5 and la.rgb is None and not d.visible(e)
    d.set_layer("F2", frozen=True, on=True)
    assert la.is_on() and la.is_frozen() and not d.visible(e)
    d.undo()
    assert la.is_off() and not la.is_frozen()
    d.undo()
    assert la.is_on() and la.color == 3 and la.rgb == (1, 2, 3) and d.visible(e)
    d.redo()
    assert la.is_off() and la.color == 5


def test_add_layer_hoan_tac(tmp_path):
    d = Draft.new()
    assert d.layer == "0" and d.doc.header["$INSUNITS"] == 4 and d.doc.dxfversion == "AC1024"
    d.add_layer("F2 mặt 刻", color=3)
    la = d.doc.layers.get("F2 mặt 刻")
    d.layer = "f2 MẶT 刻"
    assert d.layer == "F2 mặt 刻" and d.doc.header["$CLAYER"] == "F2 mặt 刻"
    d.undo()
    assert "F2 mặt 刻" not in d.doc.layers and d.layer == "0" and d.doc.header["$CLAYER"] == "0"
    d.redo()
    assert d.doc.layers.get("F2 mặt 刻") is la and la.color == 3
    d.save(str(tmp_path / "a.dxf"))
    assert "F2 mặt 刻" in ezdxf.readfile(tmp_path / "a.dxf").layers


def test_layer_sai():
    d = Draft.new()
    d.add_layer("F2")
    for call in (lambda: d.add_layer("f2"), lambda: d.add_layer("a*b"), lambda: d.add_layer(""),
                 lambda: d.add_layer("F3", color=0), lambda: d.set_layer("F2", color=256),
                 lambda: d.set_layer("KHONG_CO", on=True), lambda: setattr(d, "layer", "KHONG_CO")):
        with pytest.raises(DraftError):
            call()
    assert d.undo() == "Thêm layer" and d.undo() is None


def test_layer_trong_step_la_mot_buoc():
    d = Draft.new()
    with d.step("Chuyển layer"):
        d.add_layer("F2")
        _line(d, layer="F2")
    assert d.undo() == "Chuyển layer" and d.undo() is None
    assert d.entities() == [] and "F2" not in d.doc.layers


# ------------------------------------------------------------------ mở, lưu

def _noi_dung(path):
    """Những thứ phải còn y nguyên sau khi lưu."""
    doc = ezdxf.readfile(path)
    ins = doc.modelspace().query("INSERT").first
    return {"đời": doc.acad_release,
            "appid": {a.dxf.name for a in doc.appids},
            "layer": [(la.dxf.name, la.color, la.xdata and la.xdata.data) for la in doc.layers],
            "dim": {ds.dxf.name: ds.dxfattribs() for ds in doc.dimstyles},
            "insert": _tags(ins),
            "block": {b.name: [_tags(e) for e in b] for b in doc.blocks if not b.is_any_layout}}


@pytest.mark.parametrize("ver", ["R2007", "R2010"])
def test_luu_giu_du_lieu_la(tmp_path, ver):
    path = _file(tmp_path / "a.dxf", ver)
    old = _noi_dung(path)
    d = Draft.open(path)
    _mot_net(d)
    d.save()
    assert _noi_dung(path) == old
    assert len(ezdxf.readfile(path).modelspace().query("LINE")) == 2


def test_luu_giu_dung_gia_tri(tmp_path):
    path = _file(tmp_path / "a.dxf")
    Draft.open(path).save()
    doc = ezdxf.readfile(path)
    la = doc.layers.get("PHOI 6 mặt trước 刻字")
    assert la.color == 3 and [t.value for t in la.get_xdata("GERBER_X")] == ["gerber", 5]
    assert doc.dimstyles.get("KICH_THUOC").dxf.dimtxt == 3.5
    ins = doc.modelspace().query("INSERT").first
    assert ins.dxf.layer == la.dxf.name and ins.get_attrib_text("MA") == "số 1"
    assert [t.value for t in ins.get_xdata("JIG2D3D")] == ["STEP", "D:\\linh kiện\\刻.step", "Z+"]


def test_loai_net_la(tmp_path):
    """Nét của phần mềm khác, ezdxf không hiểu: vẫn theo layer, xoá và hoàn tác được, lưu còn nguyên."""
    doc = ezdxf.new("R2010")
    doc.layers.add("LA")
    doc.modelspace().add_line((0, 0), (1, 1), {"layer": "LA"})
    src, path = str(tmp_path / "goc.dxf"), str(tmp_path / "a.dxf")
    doc.saveas(src)
    text = open(src, encoding="utf-8").read()
    assert text.count("\nLINE\n") == text.count("\nAcDbLine\n") == 1
    with open(src, "w", encoding="utf-8") as fh:
        fh.write(text.replace("\nLINE\n", "\nNET_LA\n").replace("\nAcDbLine\n", "\nAcDbNetLa\n"))
    d = Draft.open(src)
    e, = d.entities()
    old = _tags(e)
    d.set_layer("LA", locked=True, on=False)
    assert not d.editable(e) and not d.visible(e)
    d.undo()
    with d.step("Xoá"):
        d.change(e)
        d.remove(e)
    d.undo()
    d.save(path)
    e, = ezdxf.readfile(path).modelspace()
    assert e.dxftype() == "NET_LA" and _tags(e) == old


def test_xoa_luu_hoan_tac_giu_nhom(tmp_path):
    """Xoá 1 nét trong GROUP, lưu, rồi hoàn tác: nét về lại đúng nhóm."""
    d = Draft.new()
    with d.step("Vẽ"):
        a, b = _line(d), _line(d)
    with d.doc.groups.new("N").edit_data() as data:
        data += [a, b]
    with d.step("Xoá"):
        d.remove(a)
    d.save(str(tmp_path / "a.dxf"))
    assert len(ezdxf.readfile(tmp_path / "a.dxf").groups.get("N")) == 1
    d.undo()
    d.save()
    assert len(ezdxf.readfile(tmp_path / "a.dxf").groups.get("N")) == 2


def test_bak_mot_lan(tmp_path):
    path = _file(tmp_path / "a.dxf")
    first = open(path, "rb").read()
    d = Draft.open(path)
    for _ in range(2):
        _mot_net(d)
        d.save()
    assert open(path + ".bak", "rb").read() == first
    assert sorted(os.listdir(tmp_path)) == ["a.dxf", "a.dxf.bak"]


def test_luu_ten_moi(tmp_path):
    d = Draft.new()
    with pytest.raises(DraftError):
        d.save()
    _mot_net(d)
    p = str(tmp_path / "moi.dxf")
    d.save(p)
    assert d.path == p and not d.dirty and os.listdir(tmp_path) == ["moi.dxf"]


def test_file_bi_giu(tmp_path, monkeypatch):
    path = _file(tmp_path / "a.dxf")
    first = open(path, "rb").read()
    d = Draft.open(path)
    _mot_net(d)
    real, seen = os.replace, []

    def held(src, dst):
        seen.append(dst)
        if dst == path:                    # AutoCAD chỉ giữ file chính, bản .bak vẫn ghi được
            raise PermissionError(13, "đang bị giữ", src)
        real(src, dst)

    monkeypatch.setattr(os, "replace", held)
    with pytest.raises(PermissionError) as e:
        d.save()
    assert e.value.filename == path and seen.count(path) == 4
    assert open(path, "rb").read() == first and d.dirty and d.path == path
    assert os.listdir(tmp_path) == ["a.dxf"]
    monkeypatch.setattr(os, "replace", real)
    d.save()
    assert not d.dirty and open(path + ".bak", "rb").read() == first


def test_loi_giua_chung_khi_ghi(tmp_path, monkeypatch):
    path = _file(tmp_path / "a.dxf")
    first = open(path, "rb").read()
    d = Draft.open(path)
    monkeypatch.setattr(d.doc, "write", lambda fh: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        d.save()
    assert open(path, "rb").read() == first and os.listdir(tmp_path) == ["a.dxf"]


def test_write_copy(tmp_path):
    path = _file(tmp_path / "a.dxf")
    first = open(path, "rb").read()
    d = Draft.open(path)
    _mot_net(d)
    copy = str(tmp_path / "du_phong.dxf")
    for _ in range(2):
        d.write_copy(copy)
    assert d.path == path and d.dirty and open(path, "rb").read() == first
    assert sorted(os.listdir(tmp_path)) == ["a.dxf", "du_phong.dxf"]
    assert len(ezdxf.readfile(copy).modelspace()) == len(d.entities())


def test_mo_file_sai(tmp_path):
    bad = tmp_path / "x.dxf"
    bad.write_text("không phải dxf", encoding="utf-8")
    with pytest.raises(DraftError):
        Draft.open(str(bad))
    good = _file(tmp_path / "a.dxf")
    text = open(good, encoding="utf-8").read()
    bad.write_text(text[:len(text) // 2] + "\nhỏng\n", encoding="utf-8")
    with pytest.raises(DraftError):
        Draft.open(str(bad))
    for head in ("0\nSECTION\n2\nHEADER\n", "0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1015\n"):
        bad.write_text(head, encoding="utf-8")
        with pytest.raises(DraftError):
            Draft.open(str(bad))
    with pytest.raises(FileNotFoundError):
        Draft.open(str(tmp_path / "khong_co.dxf"))


# ------------------------------------------------------------------ DXF trước R2007: chữ ghi theo bảng mã

LAYER, BLOCK = "PHOI 6 mặt 刻", "KHỐI 刻-01"
CHU = ["lỗ thủng ô đ", "刻字", "Ø5 ±"]


def _file_cu(path, ver, codepage="1252", sua=lambda text: text):
    """DXF như CAD đời cũ ghi: chữ ngoài bảng mã thành \\U+XXXX. sua: đổi nội dung file trước khi mã hoá."""
    doc = ezdxf.new(ver)
    doc.encoding = {"1252": "cp1252", "936": "gbk", "1258": "cp1258"}[codepage]
    doc.appids.new("JIG2D3D")
    doc.layers.add(LAYER, color=3)
    doc.dimstyles.new("KÍCH 刻", dxfattribs={"dimtxt": 3.5})
    doc.styles.new("CHỮ", dxfattribs={"font": "romans.shx"})
    doc.blocks.new(BLOCK).add_circle((0, 0), 2, dxfattribs={"layer": LAYER})
    msp = doc.modelspace()
    for t in CHU:
        msp.add_text(t, dxfattribs={"layer": LAYER, "style": "CHỮ"})
    ins = msp.add_blockref(BLOCK, (5, 6), dxfattribs={"layer": LAYER})
    ins.set_xdata("JIG2D3D", [(1000, "D:\\lỗ\\刻.step")])
    ins.add_attrib("MA", "số ỗ", (5, 7))
    msp.add_line((0, 0), (1, 1), dxfattribs={"layer": LAYER})
    if ver != "R12":
        msp.add_mtext("ô ỗ\\P刻", {"layer": LAYER})
    out = io.StringIO()
    doc.write(out)
    text = out.getvalue().replace("\nLINE\n", "\nNET_LA\n").replace("\nAcDbLine\n", "\nAcDbNetLa\n")
    raw = b"".join(_ma_hoa(c, doc.encoding) for c in sua(text))
    with open(path, "wb") as fh:
        fh.write(raw.replace(b"\n", b"\r\n"))
    return str(path)


def _ma_hoa(c, encoding):
    try:
        return c.encode(encoding)
    except UnicodeEncodeError:
        return b"\\U+%04X" % ord(c)


def _kiem_chu(doc, them=()):
    msp = doc.modelspace()
    assert [e.dxf.text for e in msp.query("TEXT")] == CHU + list(them)
    assert doc.layers.get(LAYER).color == 3
    assert {e.dxf.layer for e in msp.query("TEXT INSERT MTEXT")} == {LAYER}
    assert doc.styles.get(msp.query("TEXT").first.dxf.style).dxf.name == "CHỮ"
    assert doc.dimstyles.get("KÍCH 刻").dxf.dimtxt == 3.5
    ins = msp.query("INSERT").first
    assert ins.dxf.name == BLOCK and ins.block()[0].dxf.layer == LAYER
    assert [t.value for t in ins.get_xdata("JIG2D3D")] == ["D:\\lỗ\\刻.step"]
    assert ins.get_attrib_text("MA") == "số ỗ"
    assert [e.text for e in msp.query("MTEXT")] in ([], ["ô ỗ\\P刻"])
    assert sum(e.dxftype() == "NET_LA" for e in msp) == 1


@pytest.mark.parametrize("codepage", ["1252", "936", "1258"])
@pytest.mark.parametrize("ver", ["R12", "R2000", "R2004"])
def test_chu_trong_dxf_cu(tmp_path, ver, codepage):
    path = _file_cu(tmp_path / "a.dxf", ver, codepage)
    raw = open(path, "rb").read()
    d = Draft.open(path)
    assert d.upgraded == ver and not d.dirty and d.undo() is None
    assert open(path, "rb").read() == raw
    _kiem_chu(d.doc)
    d.layer = LAYER
    with d.step("Chữ"):
        new = d.add("TEXT", {"text": "ô ỗ 刻", "style": "CHỮ"})
    assert new.dxf.layer == LAYER and d.visible(new)
    d.save()
    assert open(path + ".bak", "rb").read() == raw
    doc = ezdxf.readfile(path)
    assert doc.acad_release == "R2010"
    _kiem_chu(doc, ["ô ỗ 刻"])
    assert not doc.audit().has_errors
    d = Draft.open(path)
    assert d.upgraded is None and d.layer == LAYER


def test_ky_hieu_dac_biet_trong_dxf_cu(tmp_path):
    def sua(text):
        return text.replace("刻字", r"\M+5BFCC \U+D83D\U+DE00 \U+005CP \U+1EZ \U+1ed7")
    d = Draft.open(_file_cu(tmp_path / "a.dxf", "R2000", sua=sua))
    assert d.entities()[1].dxf.text == r"刻 😀 \U+005CP \U+1EZ ỗ"     # mã của chữ ASCII để yên: \ có nghĩa riêng


def test_dau_roi_va_byte_la_trong_dxf_cu(tmp_path):
    """Bảng mã 1258 ghi dấu rời; byte không có trong bảng mã không được làm hỏng file UTF-8 lúc lưu."""
    path = _file_cu(tmp_path / "a.dxf", "R2000", "1258", lambda t: t.replace("ặ", "ă\u0323"))
    with open(path, "rb") as fh:
        raw = fh.read()
    assert b"m\xe3\xf2t" in raw
    with open(path, "wb") as fh:
        fh.write(raw.replace(b"\xd85 \xb1", b"\xd85 \xd2"))      # 0xD2 (dấu hỏi rời) vẫn đọc được
    d = Draft.open(path)
    assert LAYER in d.doc.layers and d.entities()[0].dxf.layer == LAYER
    path = _file_cu(tmp_path / "b.dxf", "R2000")
    with open(path, "rb") as fh:
        raw = fh.read()
    with open(path, "wb") as fh:
        fh.write(raw.replace(b"\xd85 \xb1", b"\xd85 \x81"))
    d = Draft.open(path)
    d.save()
    with open(path, "rb") as fh:
        fh.read().decode("utf-8")
    assert ezdxf.readfile(path).modelspace()[2].dxf.text == "Ø5 \x81"


def test_dxf_nhi_phan_cu(tmp_path):
    src = ezdxf.new("R2000")
    src.layers.add(LAYER)
    src.modelspace().add_text("lỗ 刻", dxfattribs={"layer": LAYER})
    path = str(tmp_path / "a.dxf")
    src.saveas(path, fmt="bin")
    d = Draft.open(path)
    assert d.upgraded == "R2000" and d.entities()[0].dxf.text == "lỗ 刻"
    assert d.entities()[0].dxf.layer == LAYER and LAYER in d.doc.layers


def test_dxf_moi_de_nguyen(tmp_path):
    path = str(tmp_path / "a.dxf")
    for ver in ("R2007", "R2010"):
        doc = ezdxf.new(ver)
        doc.modelspace().add_text(r"lỗ \U+1ED7")
        doc.saveas(path)
        d = Draft.open(path)
        assert d.upgraded is None and d.doc.acad_release == ver
        assert d.entities()[0].dxf.text == r"lỗ \U+1ED7"
    assert Draft.new().upgraded is None
