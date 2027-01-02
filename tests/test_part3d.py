"""Lõi Thiết kế 3D: dựng khối theo cây lệnh, bám mặt / cạnh khi sửa kích thước, dán từ AutoCAD theo UCS, xuất STEP và block."""
import math
import os

import ezdxf
import numpy as np
import pytest

from jig2d3d.core import cad_console as cc
from jig2d3d.core import cad_paste as cp
from jig2d3d.core import part3d as p3
from jig2d3d.core import sketch_geo as sk

PI = math.pi
TOP = p3.Plane(p3.BASE["TOP"])


def rect(x0, y0, x1, y1):
    return tuple((c, False) for c in sk.rectangle((x0, y0), (x1, y1)))


def circle(x, y, r):
    return ((("C", (float(x), float(y)), float(r)), False),)


def sketch(i, curves, plane=TOP):
    return p3.Sketch(i, "S" + i, plane, tuple(curves))


def feat(i, kind, **k):
    return p3.Feature(i, "F" + i, kind, **k)


def plate(depth=10.0, **k):
    return (sketch("1", rect(0, 0, 100, 60)), feat("2", p3.EXTRUDE, sketch="1", depth=depth, **k))


def ok(items):
    b = p3.build(items)
    assert not b.errors, b.errors
    return b


def edge(items, *at):
    """Cạnh có điểm giữa ở `at`."""
    b = ok(items)
    e = next(p for _, p, _ in p3.shape_edges(b.shape) if np.allclose(p[1], at, atol=1e-4))
    return p3.edge_ref(e, b)


def test_extrude_vi_tri_va_vong_trong_la_lo():
    b = ok((sketch("1", rect(10, 20, 40, 50) + circle(25, 35, 5)), feat("2", p3.EXTRUDE, sketch="1", depth=8)))
    assert b.box == ((10, 20, 0), (40, 50, 8))
    assert b.volume == pytest.approx((900 - 25 * PI) * 8, rel=1e-6)


@pytest.mark.parametrize("face,box", [("TOP", ((10, 20, 0), (40, 50, 5))), ("FRONT", ((10, -5, 20), (40, 0, 50))),
                                      ("RIGHT", ((0, 10, 20), (5, 40, 50)))])
def test_ba_mat_goc(face, box):
    items = (sketch("1", rect(10, 20, 40, 50), p3.Plane(p3.BASE[face])), feat("2", p3.EXTRUDE, sketch="1", depth=5))
    assert ok(items).box == box


def test_dao_chieu_va_doi_xung():
    assert ok(plate(flip=True)).box[0][2] == -10
    assert ok(plate(end=p3.MID)).box[0][2] == -5


def test_extrude_cut_sau_va_xuyen():
    b = ok(plate())
    face = p3.link_plane((0, 0, 1), 10.0, b.planes)
    assert face.link == ("2", "end")
    hole = sketch("3", circle(50, 30, 5), face)
    assert ok((*plate(), hole, feat("4", p3.EXTRUDE, cut=True, sketch="3", depth=4))).volume == pytest.approx(60000 - 100 * PI, rel=1e-6)
    cut = (hole, feat("4", p3.EXTRUDE, cut=True, sketch="3", end=p3.THROUGH))
    assert ok((*plate(), *cut)).volume == pytest.approx(60000 - 250 * PI, rel=1e-6)
    # sửa chiều dày tấm: sketch trên mặt trên dời theo
    thick = ok((*plate(25.0), hole, feat("4", p3.EXTRUDE, cut=True, sketch="3", depth=4)))
    assert thick.volume == pytest.approx(150000 - 100 * PI, rel=1e-6) and thick.sketches["3"][1].d == 25


def test_cat_ra_ngoai_thi_bao_loi_va_giu_khoi_cu():
    b = p3.build((*plate(), sketch("3", circle(500, 0, 5)), feat("4", p3.EXTRUDE, cut=True, sketch="3", flip=True)))
    assert "không chạm" in b.errors["4"] and b.volume == pytest.approx(60000)


def test_chon_vung():
    s = sketch("1", rect(0, 0, 100, 60) + circle(50, 30, 10))
    prof = p3.profile(s.curves)
    picks = prof.toggled((), (50, 30))                      # thêm vùng trong lỗ -> tấm đặc
    assert ok((s, feat("2", p3.EXTRUDE, sketch="1", picks=picks))).volume == pytest.approx(60000)
    picks = prof.toggled(picks, (1, 1))                     # bỏ tấm, chỉ còn trụ
    assert ok((s, feat("2", p3.EXTRUDE, sketch="1", picks=picks))).volume == pytest.approx(1000 * PI, rel=1e-6)


def test_revolve_va_revolve_cut():
    axis = (("L", (0.0, 0.0), (0.0, 50.0)), True)
    s = sketch("1", (*rect(5, 0, 15, 20), axis), p3.Plane(p3.BASE["FRONT"]))
    ring = ok((s, feat("2", p3.REVOLVE, sketch="1")))
    assert ring.volume == pytest.approx(PI * 200 * 20, rel=1e-6)
    assert ring.box == ((-15, -15, 0), (15, 15, 20))
    half = ok((s, feat("2", p3.REVOLVE, sketch="1", angle=90)))
    assert half.volume == pytest.approx(PI * 50 * 20, rel=1e-6)
    groove = sketch("3", rect(12, 8, 20, 12), p3.Plane(p3.BASE["FRONT"]))
    b = ok((s, feat("2", p3.REVOLVE, sketch="1"), groove, feat("4", p3.REVOLVE, cut=True, sketch="3", axis=("V",))))
    assert b.volume == pytest.approx(PI * (200 * 20 - (225 - 144) * 4), rel=1e-6)


def test_revolve_bao_loi_ro():
    s = sketch("1", rect(-5, 0, 5, 20), p3.Plane(p3.BASE["FRONT"]))
    assert "trục xoay" in p3.build((s, feat("2", p3.REVOLVE, sketch="1"))).errors["2"]
    assert "2 bên" in p3.build((s, feat("2", p3.REVOLVE, sketch="1", axis=("V",)))).errors["2"]


def test_fillet_chamfer_bam_theo_khi_doi_chieu_cao():
    top, side = edge(plate(), 50, 0, 10), edge(plate(), 0, 0, 5)
    f = feat("3", p3.FILLET, edges=(side,), size=5)
    assert ok((*plate(), f)).volume == pytest.approx(60000 - (25 - 25 * PI / 4) * 10, rel=1e-6)
    assert ok((*plate(30.0), f)).volume == pytest.approx(180000 - (25 - 25 * PI / 4) * 30, rel=1e-6)
    c = feat("3", p3.CHAMFER, edges=(top,), size=2)
    assert ok((*plate(30.0), c)).volume == pytest.approx(180000 - 2 * 100, rel=1e-6)
    slope = feat("3", p3.CHAMFER, edges=(top,), size=2, slope=30)
    assert ok((*plate(), slope)).volume == pytest.approx(60000 - 2 * 2 * math.tan(PI / 6) / 2 * 100, rel=1e-6)


def test_bo_qua_lon_va_mat_canh():
    side = edge(plate(), 0, 0, 5)
    b = p3.build((*plate(), feat("3", p3.FILLET, edges=(side,), size=500)))
    assert "giảm bán kính" in b.errors["3"] and b.volume == pytest.approx(60000)
    moved = (sketch("1", rect(5, 0, 100, 60)), plate()[1])   # dời cạnh trong sketch: cạnh bo đi theo
    assert ok((*moved, feat("3", p3.FILLET, edges=(side,), size=5))).volume == pytest.approx(57000 - (25 - 25 * PI / 4) * 10, rel=1e-6)
    other = (sketch("1", circle(50, 30, 20)), plate()[1])
    assert "chọn lại cạnh" in p3.build((*other, feat("3", p3.FILLET, edges=(side,), size=5))).errors["3"]


def test_net_ho_chi_canh_bao_khong_can_tro():
    s = sketch("1", (*rect(0, 0, 10, 10), (("L", (20.0, 0.0), (30.0, 0.0)), False)))
    assert ok((s, feat("2", p3.EXTRUDE, sketch="1", depth=1))).volume == pytest.approx(100)
    assert len(p3.profile(s.curves).open) == 2
    only = sketch("1", rect(0, 0, 10, 10)[:3])
    assert "chưa kín" in p3.build((only, feat("2", p3.EXTRUDE, sketch="1"))).errors["2"]
    cross = sketch("1", rect(0, 0, 10, 10) + rect(5, 5, 15, 15))
    assert "cắt chéo" in p3.build((cross, feat("2", p3.EXTRUDE, sketch="1"))).errors["2"]


def test_luu_mo_hoan_tac(tmp_path):
    part = p3.Part()
    for x in plate():
        part.put(x)
    part.put(feat("3", p3.FILLET, edges=(edge(plate(), 0, 0, 5),), size=5))
    want = part.body().volume
    f = str(tmp_path / "a.jpart")
    part.save(f)
    again = p3.Part.load(f)
    assert again.items == part.items and not again.dirty and again.body().volume == pytest.approx(want)
    again.remove("1")                                       # xoá sketch thì xoá cả bước dùng nó
    assert [x.id for x in again.items] == ["3"] and again.undo() and again.items == part.items
    (tmp_path / "b.jpart").write_text('{"jpart": 1, "items": [{"type": "sketch"}]}', encoding="utf-8")
    with pytest.raises(sk.SketchError):
        p3.Part.load(str(tmp_path / "b.jpart"))


def test_sua_net_keo_theo_net_noi():
    r = [c for c, _ in rect(0, 0, 10, 10)]
    got = sk.replace_curve(r, 1, ("L", (20.0, 0.0), (20.0, 10.0)))
    rings, bad = sk.loops(got)
    assert not bad and sk.bbox(got)[1].tolist() == [20, 10] and len(rings) == 1


def test_tia_chon_mat():
    v = p3.tessellate(ok(plate()).shape)
    t, face = v.pick((50, 30, 100), (0, 0, -1))
    assert t == pytest.approx(90) and v.planes[face][0] == pytest.approx((0, 0, 1)) and v.planes[face][1] == pytest.approx(10)
    assert len(v.edges) == 12 and all(len(x) == 4 for x in v.face_edges)
    assert v.pick((500, 0, 100), (0, 0, -1)) is None


# ------------------------------------------------------------------ AutoCAD
def _cad(tmp_path, w=lambda x, y: (x, y)):
    """Bản vẽ có tấm ở (10, 20)–(30, 30), lỗ, cung, đường tâm, chữ; w: đổi toạ độ UCS -> toạ độ ghi trong file."""
    doc = ezdxf.new("R2018", setup=True)
    m = doc.modelspace()
    m.add_lwpolyline([w(*p) for p in ((10, 20), (30, 20), (30, 30), (10, 30))], close=True)
    m.add_circle(w(50, 0), 5)
    m.add_arc(w(0, 0), 4, 30, 120)
    m.add_line(w(0, -5), w(0, 5), dxfattribs={"linetype": "CENTER"})
    m.add_text("x")
    f = str(tmp_path / "clip.dxf")
    doc.saveas(f)
    return f


def test_dan_autocad_lay_nguyen_toa_do_trong_clipboard(tmp_path):
    """AutoCAD ghi clipboard theo UCS sẵn rồi: trừ gốc UCS thêm lần nữa thì hình văng ra xa gốc."""
    f = _cad(tmp_path)
    got = cp.read_clip({'application/x-qt-windows-mime;value="AutoCAD.r22"': f.encode("utf-16-le") + b"\0" * 40})
    assert got.ucs is None and got.skipped == {"TEXT": 1}
    lines = [c for c, aux in got.curves if c[0] == "L" and not aux]
    assert np.allclose(sk.bbox(lines), ((10, 20), (30, 30)))
    assert ("C", (50, 0), 5) in [(c[0], pytest.approx(c[1]), pytest.approx(c[2])) for c, _ in got.curves]
    assert [aux for _, aux in got.curves].count(True) == 1               # đường tâm thành nét phụ
    assert cp.read_clip({"text/plain": b"x"}) is None


def test_nhap_file_quy_doi_theo_ucs(tmp_path):
    """File bản vẽ thì ghi theo WCS: phải quy đổi sang UCS dời và xoay."""
    a = math.radians(30)
    u = cp.Ucs((100, 50, 0), (math.cos(a), math.sin(a), 0), (-math.sin(a), math.cos(a), 0))
    f = _cad(tmp_path, lambda x, y: (100 + x * math.cos(a) - y * math.sin(a), 50 + x * math.sin(a) + y * math.cos(a)))
    got = cp.read_file(f, u)
    assert got.ucs == u and np.allclose(sk.bbox([c for c, aux in got.curves if c[0] == "L" and not aux]), ((10, 20), (30, 30)))
    arc = next(c for c, _ in got.curves if c[0] == "A")
    assert arc[3] % sk.TAU == pytest.approx(0, abs=1e-9) and arc[4] == pytest.approx(PI / 2)


class _FakeConsole:
    def __init__(self, good=True):
        self.good, self.closed, self.seen = good, False, []

    def alive(self):
        return not self.closed

    def convert(self, src, out):
        self.seen.append(src)
        if self.good:
            with open(out, "w") as f:
                f.write("dxf")
        return self.good

    def close(self):
        self.closed = True


def test_dung_lai_autocad_chay_ngam(tmp_path, monkeypatch):
    """Lần sau dùng lại bản đang chờ; bản đó hỏng thì bỏ đi và đổi bằng bản mới."""
    made = []
    monkeypatch.setattr(cc, "_ready", None)
    monkeypatch.setattr(cc, "Console", lambda exe: made.append(_FakeConsole()) or made[-1])
    monkeypatch.setattr(cp, "find_console", lambda: "x.exe")
    once = []
    monkeypatch.setattr(cp.subprocess, "run", lambda *a, **k: once.append(a) or (tmp_path / "ra.dxf").write_text("moi"))
    src = tmp_path / "a.dwg"
    src.write_bytes(b"x")
    for _ in range(2):
        cp.dwg_to_dxf(str(src), str(tmp_path))
    assert len(made) == 1 and len(made[0].seen) == 2 and not once
    made[0].good = False
    (tmp_path / "ra.dxf").unlink()
    assert cp.dwg_to_dxf(str(src), str(tmp_path)) and made[0].closed and len(once) == 1
    cp.dwg_to_dxf(str(src), str(tmp_path))
    assert len(made) == 2
    cc.stop()
    assert made[1].closed


@pytest.mark.skipif(not cp.find_console(), reason="máy không có AutoCAD")
def test_autocad_chay_ngam_that(tmp_path):
    """File hỏng không được trả về hình của lần trước; tắt thì không còn tiến trình và thư mục tạm."""
    dwg = str(tmp_path / "a.dwg")
    exe = cp.find_console()
    try:
        one = cc.Console(exe)
    except OSError:
        pytest.skip("AutoCAD chạy ngầm không mở được (vd thư mục người dùng tạm, thiếu bản vẽ mẫu)")
    try:
        assert one.job
        one._send("_.LINE\r\n1,2\r\n11,2\r\n\r\n_.SAVEAS\r\n2018\r\nsan.dwg\r\n" + cc._MARK.format(f="luu.txt"))
        assert one._answer("luu.txt", 10)
        cc.shutil.copyfile(os.path.join(one.folder, "san.dwg"), dwg)
        out = str(tmp_path / "1.dxf")
        for _ in range(2):
            assert one.convert(dwg, out)
            assert [c for c, _ in cp.read_dxf(out).curves] == [("L", (1, 2), (11, 2))]
        (tmp_path / "hong.dwg").write_bytes(b"khong phai dwg")
        cc_seconds, cc.CONVERT_SECONDS = cc.CONVERT_SECONDS, 4
        try:
            assert not one.convert(str(tmp_path / "hong.dwg"), str(tmp_path / "2.dxf"))
        finally:
            cc.CONVERT_SECONDS = cc_seconds
    finally:
        one.close()
    assert not one.alive() and not os.path.exists(one.folder)


# ------------------------------------------------------------------ xuất
def test_xuat_block_roi_lap_ghep_dung_lai_dung_khoi(tmp_path):
    from jig2d3d.core.assembly import build_assembly
    from jig2d3d.core.model import JigModel
    from jig2d3d.core.step_part import read_step_shape
    part = p3.Part()
    base = (sketch("1", rect(20, 10, 60, 40), p3.Plane(p3.BASE["TOP"])), feat("2", p3.EXTRUDE, sketch="1", depth=12))
    for x in (*base, feat("3", p3.FILLET, edges=(edge(base, 20, 10, 6),), size=6)):
        part.put(x)
    name = "tấm đỡ"
    step, dxf = str(tmp_path / f"{name}.step"), str(tmp_path / f"{name}_khoi.dxf")
    block = part.export_block(dxf, step, name)
    assert p3._volume(read_step_shape(step)) == pytest.approx(part.body().volume, rel=1e-6)
    doc = ezdxf.readfile(dxf)
    m = doc.modelspace()
    ref = next(iter(m.query("INSERT")))
    assert ref.dxf.name == block
    doc.layers.new("lapghep")
    m.add_lwpolyline([(-50, -50), (200, -50), (200, 200), (-50, 200)], close=True, dxfattribs={"layer": "lapghep"})
    doc.saveas(dxf)
    asm = build_assembly(JigModel(dxf))
    got = [p for p in asm.parts if p.shape is not None]
    assert len(got) == 1 and p3._volume(got[0].shape) == pytest.approx(part.body().volume, rel=1e-6)
