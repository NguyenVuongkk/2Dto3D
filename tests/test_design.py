"""Môi trường thiết kế 3D: hình học nét, bộ lệnh kiểu AutoCAD, dựng khối, hình chiếu, nhập / dán từ AutoCAD, xuất file."""
import math
import os
import sys

import ezdxf
import numpy as np
import pytest

from jig2d3d.core import cad_import as ci
from jig2d3d.core import design as ds
from jig2d3d.core import sketch as sk
from jig2d3d.core.design_cmd import ENTER, Engine, Pick
from jig2d3d.core.model import JigModel
from jig2d3d.core.step_part import read_step_shape

PI = math.pi


def near(a, b, tol=1e-6):
    return np.allclose(np.array(a, float), np.array(b, float), atol=tol)


def size(c):
    return sum(sk.length(p) for p in sk.prims(c))


@pytest.fixture
def eng():
    e = Engine(ds.Design())
    e.errors = []
    e.log = e.errors.append
    return e


def cmd(e, *words):
    """Gõ lần lượt như trên bàn phím; '' = Enter."""
    for w in words:
        e.point(w) if isinstance(w, tuple) else e.text(w)


def curves(e):
    return [x.cur for x in e.design.ents]


def pick(e, k, at, shift=False):
    ent = e.design.ents[k]
    e.pick(Pick(ent.id, ent.cur, at, shift))


def choose(e, *ks):
    e.toggle([e.design.ents[k].id for k in ks], True)
    e.enter()


# ------------------------------------------------------------------ hình học
def test_transform_giu_hinh():
    arc = ("A", (3.0, 4.0), 5.0, 0.3, 1.2)
    for m, t in (sk.rotation(0.7, (1, 2)), sk.mirroring((0, 0), (1, 3)), sk.scaling(2, (1, 1))):
        f = lambda p: (m[0][0] * p[0] + m[0][1] * p[1] + t[0], m[1][0] * p[0] + m[1][1] * p[1] + t[1])
        for c in (arc, sk.curve(sk.prims(("W", ((0, 0, 0.5), (4, 0, 0), (4, 4, -0.3)), True)), True)):
            new = sk.transform(c, m, t)
            for p in sk.points(c)[::7]:
                assert sk.nearest(new, f(p))[0] < 1e-6


def test_elip_dung_kich_thuoc():
    e = sk.ellipse((10, 5), (30, 0), 0.5)
    lo, hi = sk.bbox([e])
    assert near(lo, (-20, -10), 0.01) and near(hi, (40, 20), 0.01)
    x, y = sk.points(e).T
    assert np.abs(np.hypot((x - 10) / 30, (y - 5) / 15) - 1).max() < 0.002


def test_offset_da_tuyen():
    r = sk.rectangle((0, 0), (40, 20))
    assert near(sk.bbox([sk.offset(r, 3, (20, 10))]), ((3, 3), (37, 17)))
    assert near(sk.bbox([sk.offset(r, 3, (50, 25))]), ((-3, -3), (43, 23)))
    slot = ("W", ((0, 0, 0), (20, 0, 1), (20, 10, 0), (0, 10, 1)), True)          # rãnh 2 đầu tròn
    inner = sk.offset(slot, 2, (10, 5))
    assert abs(size(inner) - (40 + 2 * PI * 3)) < 1e-6
    with pytest.raises(sk.SketchError):
        sk.offset(r, 11, (20, 10))
    # góc bo R2 thu vào 3: góc bo mất, còn góc vuông
    round_ = sk.poly_corners(r, lambda a, pa, b, pb: sk.fillet(a, pa, b, pb, 2))[0]
    assert abs(size(sk.offset(round_, 3, (20, 10))) - 2 * (34 + 14)) < 1e-6


def test_fillet_va_chamfer():
    a, b = ("L", (0, 0), (10, 0)), ("L", (0, 0), (0, 10))
    na, nb, arc = sk.fillet(a, (8, 0), b, (0, 8), 2)
    assert near(arc[1], (2, 2)) and abs(arc[4] - PI / 2) < 1e-9
    assert abs(sk.length(na) - 8) < 1e-9 and abs(sk.length(nb) - 8) < 1e-9
    na, nb, mid = sk.fillet(("L", (3, 0), (10, 0)), (8, 0), ("L", (0, 2), (0, 10)), (0, 8), 0)
    assert mid is None and abs(sk.length(na) - 10) < 1e-9 and abs(sk.length(nb) - 10) < 1e-9
    _, _, edge = sk.chamfer(a, (8, 0), b, (0, 8), 1, 3)
    assert abs(sk.length(edge) - math.sqrt(10)) < 1e-9
    # đường thẳng với cung
    _, _, arc = sk.fillet(("L", (0, 0), (20, 0)), (15, 0), ("A", (0, 0), 10, 0, PI), (0, 10), 1)
    assert abs(sk.dist(arc[1], (0, 0)) - 11) < 1e-6 or abs(sk.dist(arc[1], (0, 0)) - 9) < 1e-6


def test_trim_extend():
    c = ("C", (0, 0), 5)
    left = sk.trim(c, (0, 5), [("L", (-9, 0), (9, 0))])
    assert len(left) == 1 and left[0][0] == "A" and near(sk.at(left[0], 0.5), (0, -5))
    # khúc còn lại vắt qua góc 0 vẫn là 1 cung liền
    left = sk.trim(c, (-5, 0), [("L", (0, -9), (0, 9))])
    assert left[0][0] == "A" and near(sk.at(left[0], 0.5), (5, 0))
    two = sk.trim(("L", (0, 0), (10, 0)), (5, 0), [("L", (3, -1), (3, 1)), ("L", (7, -1), (7, 1))])
    assert near([s[1:] for s in two], [((0, 0), (3, 0)), ((7, 0), (10, 0))])
    box = sk.rectangle((0, 0), (10, 10))
    left = sk.trim(box, (5, 0), [("L", (2, -1), (2, 11)), ("L", (8, -1), (8, 11))])
    assert len(left) == 1 and not left[0][2] and abs(size(left[0]) - 34) < 1e-6
    assert sk.trim(c, (0, 5), []) == []
    assert near(sk.extend(("L", (0, 0), (5, 0)), (4, 0), [("C", (20, 0), 3)])[2], (17, 0))
    assert sk.extend(("L", (0, 0), (5, 0)), (1, 0), [("C", (20, 0), 3)]) is None


def test_loops_bao_dung_cho_ho():
    a = [("L", (0, 0), (10, 0)), ("L", (10, 0.005), (10, 10)), ("L", (0, 0), (10, 10))]
    assert len(sk.loops(a)) == 1
    with pytest.raises(sk.SketchError) as e:
        sk.loops([a[0], a[2]])
    assert "chưa kín" in str(e.value) and e.value.at is not None
    with pytest.raises(sk.SketchError, match="chia nhánh"):
        sk.loops([*a, ("L", (0, 0), (-5, 0))])


# ------------------------------------------------------------------ bộ lệnh
def test_line_nhap_toa_do(eng):
    cmd(eng, "l", "0,0", "10,0", "@0,5", "@10<180", "c")          # DYN: điểm sau là tương đối
    ends = [c[2] for c in curves(eng)]
    assert near(ends, [(10, 0), (10, 5), (0, 5), (0, 0)]) and not eng.busy
    eng.enter()                                                    # Enter = nhắc lại LINE
    cmd(eng, "#20,20", "#30,20")
    eng.preview((30, 90))
    cmd(eng, "7", "u", "")                                         # 7 mm theo hướng chuột rồi bỏ
    assert len(curves(eng)) == 5 and near(curves(eng)[-1][1:], [(20, 20), (30, 20)])
    eng.relative = False
    cmd(eng, "l", "1,1", "5,1", "")
    assert near(curves(eng)[-1][2], (5, 1))
    eng.run("u")
    assert len(curves(eng)) == 5
    eng.run("redo")
    assert len(curves(eng)) == 6


def test_go_sai_khong_mat_lenh(eng):
    cmd(eng, "l", "0,0", "abc")
    assert eng.busy and any("abc" in x for x in eng.errors)
    eng.cancel()
    assert not eng.run("khongco")


def test_ve_co_ban(eng):
    cmd(eng, "rec", "0,0", "@20,10")
    cmd(eng, "c", "5,5", "3")
    cmd(eng, "c", "5,5", "d", "3")
    cmd(eng, "a", "0,0", "#5,5", "#10,0")
    cmd(eng, "pol", "6", "50,50", "c", "10")
    cmd(eng, "el", "0,0", "@20,0", "5")
    cmd(eng, "pl", "0,0", "@10,0", "a", "@0,10", "l", "@-10,0", "c")
    c = curves(eng)
    assert near(sk.bbox([c[0]]), ((0, 0), (20, 10)))
    assert c[1] == ("C", (5, 5), 3) and c[2] == ("C", (5, 5), 1.5)
    assert near(c[3][1], (5, 0)) and abs(c[3][2] - 5) < 1e-9
    lo, hi = sk.bbox([c[4]])
    assert near((lo[1], hi[1]), (40, 60))                          # lục giác ngoại tiếp, cạnh nằm ngang
    assert abs(size(c[6]) - (30 + 5 * PI)) < 1e-6 and c[6][2]


def test_sua_hinh(eng):
    cmd(eng, "rec", "0,0", "@10,10")
    eng.run("m")
    choose(eng, 0)
    cmd(eng, "0,0", "@5,0")
    assert near(sk.bbox(curves(eng)), ((5, 0), (15, 10)))
    eng.selection = {eng.design.ents[0].id}                        # chọn trước, gọi lệnh sau
    cmd(eng, "co", "0,0", "@20,0", "@40,0", "")
    assert len(curves(eng)) == 3
    eng.run("ro")
    choose(eng, 0)
    cmd(eng, "5,0", "90")
    assert near(sk.bbox([curves(eng)[0]]), ((-5, 0), (5, 10)))
    eng.run("mi")
    choose(eng, 1)
    cmd(eng, "0,0", "0,10", "y")
    assert near(sk.bbox([curves(eng)[1]]), ((-35, 0), (-25, 10)))
    eng.run("x")
    choose(eng, 0)
    assert [c[0] for c in curves(eng)][:4] == ["L"] * 4
    eng.run("j")
    choose(eng, 0, 1, 2, 3)
    assert len(curves(eng)) == 3 and curves(eng)[-1][2]
    eng.run("ar")
    choose(eng, 2)
    cmd(eng, "r", "2", "3", "15", "20")
    assert len(curves(eng)) == 8
    n = len(eng.design._undo)
    eng.run("e")
    cmd(eng, "all", "")
    assert not curves(eng) and len(eng.design._undo) == n + 1


def test_trim_fillet_offset_bang_lenh(eng):
    cmd(eng, "l", "0,0", "@20,0", "", "l", "10,-5", "@0,10", "")
    eng.run("tr")
    pick(eng, 0, (15, 0))
    pick(eng, 0, (10, 0), shift=True)                              # Shift = kéo dài, không còn nét nào phía trước
    eng.enter()
    assert near(curves(eng)[0][2], (10, 0))
    cmd(eng, "f", "r", "2")
    pick(eng, 0, (1, 0))
    pick(eng, 1, (10, 4))
    assert len(curves(eng)) == 3 and curves(eng)[2][0] == "A" and near(curves(eng)[2][1], (8, 2))
    cmd(eng, "rec", "100,0", "@20,20", "f", "p")
    pick(eng, 3, (105, 0))
    assert abs(size(curves(eng)[3]) - (80 - 16 + 4 * PI)) < 1e-6
    cmd(eng, "o", "1")
    pick(eng, 3, (105, 0))
    cmd(eng, (110.0, 10.0), "")
    assert near(sk.bbox([curves(eng)[4]]), ((101, 1), (119, 19)))
    eng.run("s")
    cmd(eng, (110.0, -5.0), (130.0, 30.0), "0,0", "@10,0")
    assert near(sk.bbox([curves(eng)[3]])[1], (130, 20))


# ------------------------------------------------------------------ khối
def box(e, w=100, d=60, h=10):
    cmd(e, "rec", "0,0", f"@{w},{d}", "ext")
    e.toggle(e.all_ids(e.ask), True)
    cmd(e, "", "0", str(h))


def test_dun_cat_va_hinh_chieu(eng):
    d = eng.design
    box(eng)
    assert len(d.parts) == 1 and not d.ents and ds.solid(d.parts[0]).box == ((0, 0, 0), (100, 60, 10))
    cmd(eng, "c", "30,30", "5", "cut")
    choose(eng, 0)
    cmd(eng, "", "")                                               # từ mặt trên, xuyên suốt
    vol = 60000 - PI * 25 * 10
    assert abs(ds.solid(d.parts[0]).volume - vol) < 0.1
    # cắt rãnh từ hình bên phải: trục ngang của hình là -Z, dọc là Y
    eng.view = "PHAI"
    cmd(eng, "rec", "-10,20", "@4,10", "cut")
    choose(eng, 0)
    cmd(eng, "", "15")
    assert abs(ds.solid(d.parts[0]).volume - (vol - 4 * 10 * 15)) < 0.1
    got = ds.project_all(d.parts)
    pid = d.parts[0].id
    spans = {v: np.ptp(np.array(sk.bbox(g[pid][0])), axis=0) for v, g in got.items()}
    assert near(spans["BANG"], (100, 60), 0.01) and near(spans["PHAI"], (10, 60), 0.01)
    assert near(spans["TRAI"], (10, 60), 0.01) and near(spans["TREN"], (100, 10), 0.01)
    assert ("C", 5.0) in [(c[0], round(c[2], 4)) for c in got["BANG"][pid][0] if c[0] == "C"]
    # rãnh thấy được ở hình phải, khuất ở hình trái
    at = lambda v, k: any(c[0] == "L" and near(np.abs(np.subtract(c[1], c[2])), (0, 10), 0.01) for c in got[v][pid][k])
    assert at("PHAI", 0) and not at("TRAI", 0)
    eng.run("u")
    assert abs(ds.solid(d.parts[0]).volume - vol) < 0.1 and len(d.ents) == 1


@pytest.mark.parametrize("view, lo, hi", [
    ("BANG", (1, 2, 0), (11, 22, 7)), ("DUOI", (1, -7, 2), (11, 0, 22)), ("TREN", (1, 0, -22), (11, 7, -2)),
    ("PHAI", (0, 2, -11), (7, 22, -1)), ("TRAI", (-7, 2, 1), (0, 22, 11))])
def test_dun_tu_moi_hinh_ve_phia_nguoi_nhin(eng, view, lo, hi):
    eng.view = view
    cmd(eng, "rec", "1,2", "@10,20", "ext")
    choose(eng, 0)
    cmd(eng, "", "7")
    assert near(ds.solid(eng.design.parts[0]).box, (lo, hi))


def test_bien_dang_long_nhau_va_loi(eng):
    cmd(eng, "rec", "0,0", "@50,50", "rec", "10,10", "@30,30", "c", "25,25", "5", "ext")
    choose(eng, 0, 1, 2)
    cmd(eng, "", "2")
    assert abs(ds.solid(eng.design.parts[0]).volume - 2 * (2500 - 900 + 25 * PI)) < 0.05
    cmd(eng, "l", "0,0", "@10,0", "", "ext")
    choose(eng, 0)
    assert not eng.busy and "chưa kín" in eng.errors[-1] and len(eng.design.ents) == 1
    # cắt không chạm khối: báo lỗi, giữ nét
    cmd(eng, "c", "500,500", "5", "cut")
    choose(eng, 1)
    cmd(eng, "", "")
    assert "không chạm" in eng.errors[-1] and len(eng.design.ents) == 2 and len(eng.design.parts[0].features) == 1


def test_bat_goc_linh_kien(eng):
    cmd(eng, "rec", "35,45", "@10,10", "ext")
    choose(eng, 0)
    cmd(eng, "3", "5")
    pid = eng.design.parts[0].id
    eng.run("goc")
    eng.toggle([pid], True)
    cmd(eng, "", "35,45", "", "")
    assert near(ds.solid(eng.design.parts[0]).box, ((0, 0, 0), (10, 10, 5)))
    # bắt vào điểm khác, mặt trên về Z = 0
    eng.run("goc")
    eng.toggle([pid], True)
    cmd(eng, "", "0,0", "#20,0", "x")
    assert near(ds.solid(eng.design.parts[0]).box, ((20, 0, -5), (30, 10, 0)))


def test_xoay_lat_linh_kien(eng):
    d = eng.design
    box(eng, 40, 20, 10)
    cmd(eng, "c", "5,5", "2", "cut")
    choose(eng, 0)
    cmd(eng, "", "4")
    pid, vol = d.parts[0].id, ds.solid(d.parts[0]).volume
    for name, words, want in (("ro", ("0,0", "90"), ((-20, 0, 0), (0, 40, 10))),
                              ("mi", ("0,0", "0,10", "y"), ((0, 0, 0), (20, 40, 10)))):
        eng.run(name)
        eng.toggle([pid], True)
        cmd(eng, "", *words)
        assert near(ds.solid(d.parts[0]).box, want) and abs(ds.solid(d.parts[0]).volume - vol) < 1e-3
        assert all(f.view == "BANG" for f in d.parts[0].features)
    eng.view = "PHAI"
    eng.run("ro")
    eng.toggle([pid], True)
    cmd(eng, "", "0,0", "90")
    assert ds.solid(d.parts[0]).errors == {} and all(f.view in ds.PLANES for f in d.parts[0].features)
    eng.run("ro")
    eng.toggle([pid], True)
    cmd(eng, "", "0,0", "30")
    assert abs(ds.solid(d.parts[0]).volume - vol) < 1e-3
    eng.run("co")
    eng.toggle([pid], True)
    cmd(eng, "", "0,0", "@50,0", "")
    assert len(d.parts) == 2 and d.parts[1].name != d.parts[0].name


def test_linh_kien_tren_che_linh_kien_duoi(eng):
    d = eng.design
    box(eng, 50, 50, 5)
    cmd(eng, "rec", "10,10", "@30,30", "ext")
    choose(eng, 0)
    cmd(eng, "x", "m", "5")
    assert len(d.parts) == 2 and ds.solid(d.parts[1]).box[0][2] == 5
    lone = replace_part(d.parts[1], "DUOI")
    assert lone
    below = ds.project(d.parts, "BANG")
    assert all(below[p.id][0] for p in d.parts)


def replace_part(p, view):
    return ds.project([p], view)[p.id][0]


# ------------------------------------------------------------------ lưu / xuất
def test_luu_mo_xuat(eng, tmp_path):
    d = eng.design
    box(eng)
    cmd(eng, "rec", "10,10", "@20,20", "ext")
    choose(eng, 0)
    cmd(eng, "10", "m", "8")
    cmd(eng, "c", "0,0", "3")
    fn = str(tmp_path / "bộ jig.jig3d")
    assert d.dirty
    d.save(fn)
    assert not d.dirty
    back = ds.Design.load(fn)
    assert back.state == d.state and back.new_id() > max(e.id for e in d.ents)
    step, dxf = str(tmp_path / "a.step"), str(tmp_path / "a.dxf")
    d.export_step(step, "Bộ jig")
    from jig2d3d.core.step import shape_volume
    assert abs(shape_volume(read_step_shape(step)) - (60000 + 3200)) < 0.1
    d.export_dxf(dxf, "Bộ jig", True)
    doc = ezdxf.readfile(dxf)
    assert len([b for b in doc.blocks if b.name.startswith("XEM_")]) == 5
    assert not JigModel(dxf).shapes                                 # bản vẽ gia công bỏ qua hình chiếu
    with open(fn, "w") as fh:
        fh.write('{"jig3d": 1}')
    with pytest.raises(sk.SketchError):
        ds.Design.load(fn)


# ------------------------------------------------------------------ AutoCAD
def cad_doc():
    doc = ezdxf.new("R2018")
    b = doc.blocks.new("LO")
    b.add_circle((0, 0), 2)
    b.add_text("x")
    m = doc.modelspace()
    m.add_lwpolyline([(100, 100, 0), (150, 100, 1), (150, 120, 0), (100, 120, 0)], format="xyb", close=True)
    m.add_blockref("LO", (110, 110), dxfattribs={"xscale": 2, "yscale": 2})
    m.add_arc((130, 110), 5, 270, 90)
    m.add_ellipse((120, 110), (4, 0), 0.5)
    m.add_spline([(100, 130), (110, 140), (120, 130)])
    m.add_arc((0, 0), 5, 0, 90, dxfattribs={"extrusion": (0, 0, -1)}).translate(120, 105, 0)
    return doc


def test_nhap_dxf(tmp_path):
    fn = str(tmp_path / "a.dxf")
    cad_doc().saveas(fn)
    got = ci.read_file(fn)
    kinds = [c[0] for c in got.curves]
    assert kinds == ["W", "C", "A", "W", "W", "A"] and got.skipped == {"TEXT": 1}
    assert got.curves[1] == ("C", (110, 110), 4) and got.curves[0][2]
    assert near(got.base, (100, 100))
    assert abs(got.curves[2][4] - PI) < 1e-9
    flipped = got.curves[5]
    want = [tuple(p)[:2] for p in cad_doc().modelspace().query("ARC")[1].flattening(0.01)]
    assert all(sk.nearest(flipped, p)[0] < 0.02 for p in want)


def test_dan_tu_autocad(eng, tmp_path, monkeypatch):
    """AutoCAD không có trên máy test: thay accoreconsole bằng kịch bản giả đọc đúng file .scr như thật."""
    dwg = tmp_path / "A$C123.DWG"
    cad_doc().saveas(str(dwg))
    tool = tmp_path / "gia.py"
    tool.write_text("import re,shutil,sys\na=sys.argv\ns=open(a[a.index('/s')+1],encoding='utf-8').read()\n"
                    "shutil.copy(a[a.index('/i')+1], re.search(r'DXFOUT\" \"(.+?)\"', s)[1])\n")
    real = ci.subprocess.run
    monkeypatch.setattr(ci, "find_console", lambda: "acc")
    monkeypatch.setattr(ci.subprocess, "run", lambda a, **k: real([sys.executable, str(tool), *a[1:]], **k))
    data = str(dwg).encode("utf-16-le").ljust(520, b"\0") + b"\1" * 700
    got = ci.read_clip({'application/x-qt-windows-mime;value="AutoCAD.r24"': data, "text/plain": b"x"})
    assert len(got.curves) == 6
    from jig2d3d.core.design_cmd import paste
    eng.start("PASTECLIP", paste, got.curves, got.base)
    cmd(eng, "0,0")
    assert near(sk.bbox([curves(eng)[0]])[0], (0, 0))
    assert ci.read_clip({"text/plain": b"x"}) is None
    os.remove(dwg)
    with pytest.raises(sk.SketchError, match="Ctrl"):
        ci.read_clip({"AutoCAD.r24": data})


def test_khong_co_autocad(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "find_console", lambda: None)
    (tmp_path / "a.dwg").write_bytes(b"AC1032")
    with pytest.raises(sk.SketchError, match="Nhập DXF"):
        ci.read_file(str(tmp_path / "a.dwg"))


def test_enter_trong_moi_lenh(eng):
    """Gọi mọi lệnh rồi chỉ bấm Enter / Esc: không lệnh nào văng lỗi lạ hay treo."""
    from jig2d3d.core.design_cmd import COMMANDS
    box(eng)
    cmd(eng, "rec", "0,0", "@5,5")
    before = eng.design.state
    for name in COMMANDS:
        for keep in range(3):
            eng.design.state = before
            eng.selection = {eng.design.ents[0].id} if keep else set()
            eng.run(name)
            for _ in range(keep * 6 + 2):
                if eng.busy:
                    eng.enter()
            eng.cancel()
            assert not eng.busy, name
    assert ENTER is not None


# ------------------------------------------------------------------ đổi hệ trục
def test_quarter_xoay_theo_ban_tay_phai():
    assert near(ds.quarter("Z") @ (1, 0, 0), (0, 1, 0)) and near(ds.quarter("X") @ (0, 1, 0), (0, 0, 1))
    assert near(ds.quarter("Y") @ (0, 0, 1), (1, 0, 0)) and near(ds.quarter("Y", -1) @ ds.quarter("Y"), np.eye(3))


def test_doi_truc_ca_khoi_lan_net_dang_ve(eng):
    cmd(eng, "rec", (0, 0), (100, 60), "ext")
    choose(eng, 0)
    cmd(eng, "", "10")
    cmd(eng, "c", (30, 20), "5")
    d, before = eng.design, eng.design.state
    cmd(eng, "hetruc", "", "x")                                    # tấm nằm -> tấm đứng: Y thành Z
    assert near(ds.solid(d.parts[0]).box, ((0, -10, 0), (100, 0, 60)))
    c = d.ents[0]
    assert c.view in ("TREN", "DUOI") and near(ds.to_world(*c.cur[1], c.view), (30, 0, 20))
    cmd(eng, "n", "")
    assert not eng.busy and near(ds.solid(d.parts[0]).box, ((0, 0, 0), (100, 10, 60)))
    assert d.parts[0].features[0].view and abs(ds.solid(d.parts[0]).volume - 60000) < 1e-3
    d.undo()                                                       # cả lệnh là 1 bước quay lại
    assert d.state == before
    cmd(eng, "ht", "", "x", "-x", "")                              # xoay đi xoay lại: đúng chỗ cũ
    assert near(ds.solid(d.parts[0]).box, ((0, 0, 0), (100, 60, 10))) and near(
        ds.to_world(*d.ents[0].cur[1], d.ents[0].view), (30, 20, 0))


def test_doi_goc_toa_do_va_chi_1_linh_kien(eng):
    for x in (0, 50):
        cmd(eng, "rec", (x, 0), (x + 20, 10), "ext")
        choose(eng, 0)
        cmd(eng, *(("", "5") if x == 0 else ("", "m", "5")))
    d = eng.design
    assert len(d.parts) == 2
    cmd(eng, "ht", "", "g", (20, 10), "x", "")
    assert near(ds.solid(d.parts[0]).box, ((-20, -10, -5), (0, 0, 0)))
    assert near(ds.solid(d.parts[1]).box, ((30, -10, -5), (50, 0, 0)))
    first = d.parts[0]
    eng.selection = {d.parts[1].id}
    cmd(eng, "ht", "z", "n", "")
    assert d.parts[0] == first and near(ds.solid(d.parts[1]).box, ((0, 0, 0), (10, 20, 5)))


def test_doi_truc_khi_chua_co_gi(eng):
    cmd(eng, "ht", "")
    assert not eng.busy and any("Chưa có gì" in s for s in eng.errors)
    cmd(eng, "l", (0, 0), (10, 5), "")
    cmd(eng, "ht", "", "z", "")                                    # mới có nét, chưa có khối
    e = eng.design.ents[0]
    assert e.view == "BANG" and near(e.cur[2], (-5, 10))
