"""Bộ chạy lệnh và các lệnh của Thiết kế 2D, chạy không cần giao diện."""
import math
import subprocess
import sys
import time

import numpy as np
import pytest

from jig2d3d.core import sketch_geo as sk
from jig2d3d.core.draft import command as cm
from jig2d3d.core.draft import shapes as sh
from jig2d3d.core.draft.command import ENTER, REGISTRY, Ask, Ctx, Picked, Runner, find
from jig2d3d.core.draft.document import Draft
from jig2d3d.core.draft.space import Space


@pytest.fixture
def d():
    return Draft.new()


class May:
    """Runner kèm những câu đã nói với người dùng."""

    def __init__(self, draft, **kw):
        self.said = []
        self.ctx = Ctx(draft, Space(draft), [], {}, self.said.append, **kw)
        self.runner = Runner(self.ctx)

    @property
    def ask(self):
        return self.runner.ask

    def __call__(self, name, *values, chon=()):
        self.ctx.selection[:] = chon
        self.runner.start(name)
        return self.gui(*values)

    def gui(self, *values):
        for v in values:
            assert self.ask is not None, f"lệnh đã xong trước khi nhận {v}; đã nói: {self.said}"
            self.runner.send(v)
        return self


def run(draft, name, *values, chon=(), **kw):
    return May(draft, **kw)(name, *values, chon=chon)


def them(d, kind, attribs, **data):
    with d.step("Có sẵn"):
        return d.add(kind, attribs, **data)


def line(d, p, q, **a):
    return them(d, "LINE", {"start": p, "end": q, **a})


def tron(d, c, r, **a):
    return them(d, "CIRCLE", {"center": c, "radius": r, **a})


def vuong(d, x=0, y=0, size=10, **a):
    pts = [(x, y), (x + size, y), (x + size, y + size), (x, y + size)]
    return them(d, "LWPOLYLINE", a, points=pts, format="xy", closed=True)


def khoa(d):
    """Layer KHOA, chưa khoá: vẽ nét vào đó rồi mới khoá."""
    d.add_layer("KHOA")
    return "KHOA"


def bam(e, x, y):
    return Picked(e, (x, y))


def net(d):
    return [sh.curve_of(e) for e in d.entities()]


def la(cur, mong):
    assert cur[0] == mong[0]
    phang = lambda c: [v for x in c[1:] for v in np.ravel(np.array(x, float))]  # noqa: E731
    assert phang(cur) == pytest.approx(phang(mong), abs=1e-9)


def mot_buoc(d, truoc, ten=None):
    """Cả lệnh là đúng 1 bước hoàn tác, hoàn tác xong còn `truoc` nét."""
    name = d.undo()
    assert name and (ten is None or name == ten)
    assert len(d.entities()) == truoc
    d.redo()


# ------------------------------------------------------------------ sổ lệnh

LENH = {
    "LINE": "L", "PLINE": "PL", "CIRCLE": "C", "ARC": "A", "RECTANG": "REC", "POLYGON": "POL", "ELLIPSE": "EL", "TEXT": "DT",
    "MTEXT": "T MT", "ERASE": "E", "MOVE": "M", "COPY": "CO CP", "ROTATE": "RO", "MIRROR": "MI", "SCALE": "SC", "OFFSET": "O",
    "TRIM": "TR", "EXTEND": "EX", "FILLET": "F", "CHAMFER": "CHA", "EXPLODE": "X", "JOIN": "J", "STRETCH": "S", "ARRAY": "AR",
    "MATCHPROP": "MA", "CHLAYER": "CH", "DIST": "DI", "ANGLE": "DAN", "RADIUS": "DRA", "AREA": "", "UNDO": "U", "REDO": "",
    "ZOOM": "Z", "LAYER": "LA", "COPYCLIP": "", "CUTCLIP": "", "PASTECLIP": "",
    "PURGE": "PU", "PLOT": "PRINT IN INHL"}


def test_so_lenh():
    assert {k: " ".join(c.aliases) for k, c in REGISTRY.items()} == LENH
    assert all(c.text and c.group in ("Vẽ", "Sửa", "Khác") for c in REGISTRY.values())
    assert find("tr") is REGISTRY["TRIM"] and find("Line").key == "LINE" and find("XYZ") is None


def test_khong_trung_ten_tat():
    names = [n for c in REGISTRY.values() for n in (c.key, *c.aliases)]
    assert len(names) == len(set(names))
    with pytest.raises(ValueError):
        cm.command("MOI", "L", text="Trùng", group="Vẽ")(lambda ctx: iter(()))
    assert "MOI" not in REGISTRY and find("MOI") is None


@pytest.mark.parametrize("module", ["command", "clip", "cmds_draw", "cmds_edit", "cmds_info", "props"])
def test_khong_can_qt(module):
    code = (f"import sys; from jig2d3d.core.draft import {module}; from jig2d3d.core.draft.command import REGISTRY; "
            f"assert len(REGISTRY) == {len(LENH)}; assert not any(m.startswith('PySide6') for m in sys.modules)")
    subprocess.run([sys.executable, "-c", code], check=True)


# ------------------------------------------------------------------ Runner

def test_ten_lenh_sai(d):
    m = run(d, "KHONGCO")
    assert m.ask is None and "KHONGCO" in m.said[0]
    m.runner.send((0, 0))                   # rảnh: không làm gì
    m.runner.cancel()
    m.runner.repeat()
    assert m.ask is None and not d.entities()


def test_gia_tri_sai_hoi_lai(d):
    m = run(d, "CIRCLE")
    for sai in ("X", 5.0, (1, 2, 3), (math.nan, 0), Picked(None, (0, 0))):
        ask = m.ask
        m.gui(sai)
        assert m.ask is ask
    assert len(m.said) == 5
    m.gui((0, 0))
    for sai in (math.inf, 0, -3):
        m.gui(sai)
    assert m.ask.kind == "number" and len(m.said) == 8 and not d.entities()
    m.gui(4)
    la(net(d)[0], ("C", (0, 0), 4))


def test_tu_khoa_khong_phan_biet_hoa_thuong(d):
    run(d, "CIRCLE", (0, 0), "d", 10)
    la(net(d)[0], ("C", (0, 0), 5))


def test_enter_lay_mac_dinh(d):
    m = run(d, "POLYGON")
    assert m.ask.default == 4
    m.gui(ENTER, (0, 0), ENTER, (5, 0))
    assert len(net(d)[0][1]) == 4


def test_cancel_khong_doi_gi(d):
    e = line(d, (0, 0), (10, 0))
    rev = d.rev
    m = run(d, "MOVE", (0, 0), chon=[e])
    m.runner.cancel()
    assert m.ask is None and d.rev == rev
    la(net(d)[0], ("L", (0, 0), (10, 0)))
    assert d.undo() == "Có sẵn"


def test_cancel_giu_doan_da_ve(d):
    m = run(d, "LINE", (0, 0), (10, 0), (10, 5))
    m.runner.cancel()
    assert len(net(d)) == 2
    mot_buoc(d, 0, REGISTRY["LINE"].text)


def test_lenh_moi_huy_lenh_cu(d):
    m = run(d, "LINE", (0, 0), (10, 0))
    m("CIRCLE", (0, 0), 3)
    assert d.undo() == REGISTRY["CIRCLE"].text and d.undo() == REGISTRY["LINE"].text and not d.entities()


def test_repeat(d):
    m = run(d, "RECTANG", (0, 0), (5, 5))
    m.runner.repeat()
    m.gui((10, 0), (15, 5))
    assert len(net(d)) == 2


def test_loi_bat_ngo(d, caplog):
    def hong(ctx):
        ctx.do(sh.new_from, ("L", (0, 0), (1, 0)))
        yield Ask("point", "?")
        ctx.do(lambda _: 1 / 0)
    cm.command("HONG", text="Hỏng", group="Khác")(hong)
    try:
        m = run(d, "HONG", (0, 0))
        assert m.ask is None and len(m.said) == 1 and "ZeroDivisionError" in caplog.text
        mot_buoc(d, 0)
        m("LINE", (0, 0), (5, 5), ENTER)
        assert len(net(d)) == 2
    finally:
        del REGISTRY["HONG"]


def test_preview_khong_nem_loi():
    def hong(p):
        raise sk.SketchError("x")
    assert Ask("point", "?", preview=hong).preview((0, 0)) == []
    assert Ask("point", "?", preview=lambda p: 1 / 0).preview((0, 0)) == []


# ------------------------------------------------------------------ vẽ

def test_line_khep(d):
    m = run(d, "LINE", (0, 0), (10, 0))
    assert "C" not in m.ask.words and m.ask.base == (10, 0)
    assert m.ask.preview((3, 4)) == [("L", (10, 0), (3, 4))]
    m.gui((10, 5), "C")
    assert m.ask is None
    for got, mong in zip(net(d), [((0, 0), (10, 0)), ((10, 0), (10, 5)), ((10, 5), (0, 0))], strict=True):
        la(got, ("L", *mong))
    mot_buoc(d, 0)


def test_line_lui(d):
    line(d, (50, 50), (60, 60))
    m = run(d, "LINE", (0, 0), (10, 0), (10, 5), "U", "U", "U")
    assert len(net(d)) == 1 and m.ask.base == (0, 0) and len(m.said) == 1
    m.gui((0, 7), ENTER)
    la(net(d)[1], ("L", (0, 0), (0, 7)))
    mot_buoc(d, 1)


def test_line_diem_trung(d):
    m = run(d, "LINE", (0, 0), (0, 0))
    assert m.said and m.ask.base == (0, 0) and not d.entities()
    m.gui((5, 0), (5, 5), (0, 0), "C")          # đã về điểm đầu: không thêm nét dài 0
    assert m.ask is None and len(net(d)) == 3


def test_pline_cung(d):
    m = run(d, "PLINE", (0, 0), (10, 0), "A")
    cung = m.ask.preview((10, 10))
    m.gui((10, 10), "L", (0, 10), "C")
    assert len(net(d)) == 1
    la(net(d)[0], ("W", ((0, 0, 0), (10, 0, 1), (10, 10, 0), (0, 10, 0)), True))      # nửa vòng, nối trơn
    assert sk.length(sk.prims(cung[0])[-1]) == pytest.approx(5 * math.pi)
    mot_buoc(d, 0)


def test_pline_khep_bang_cung(d):
    run(d, "PLINE", (0, 0), (10, 0), "A", (10, 4), "L", (0, 4), "A", "C")
    la(net(d)[0], ("W", ((0, 0, 0), (10, 0, 1), (10, 4, 0), (0, 4, 1)), True))


def test_pline_lui(d):
    m = run(d, "PLINE", (0, 0), (10, 0), (10, 5), "U")
    la(net(d)[0], ("W", ((0, 0, 0), (10, 0, 0)), False))
    m.gui("U")
    assert not d.entities()
    m.gui("U", (3, 0), (3, 3), ENTER)
    la(net(d)[0], ("W", ((0, 0, 0), (3, 0, 0), (3, 3, 0)), False))
    mot_buoc(d, 0)


def test_pline_cung_nguoc_lai(d):
    m = run(d, "PLINE", (0, 0), (10, 0), "A", (5, 0))       # thẳng ra sau: không có cung tiếp tuyến
    assert m.said and len(net(d)[0][1]) == 2


def test_ve_tren_layer_khoa(d):
    """Như AutoCAD: layer khoá chỉ cấm sửa, vẫn vẽ thêm được."""
    d.layer = khoa(d)
    d.set_layer("KHOA", locked=True)
    m = run(d, "PLINE", (0, 0), (10, 0), (10, 5), (0, 5), "U", "C")
    assert not m.said
    la(net(d)[0], ("W", ((0, 0, 0), (10, 0, 0), (10, 5, 0)), True))
    mot_buoc(d, 0)


def test_pline_ve_diem_dau_roi_khep(d):
    run(d, "PLINE", (0, 0), (10, 0), (10, 5), (0, 0), "C")
    la(net(d)[0], ("W", ((0, 0, 0), (10, 0, 0), (10, 5, 0)), True))


@pytest.mark.parametrize("values, c, r", [
    (((1, 2), 7), (1, 2), 7), (((0, 0), (3, 4)), (0, 0), 5), (((0, 0), "D", 10), (0, 0), 5), (((0, 0), "D", (3, 4)), (0, 0), 2.5),
    (("2P", (0, 0), (10, 0)), (5, 0), 5), (("3P", (5, 0), (0, 5), (-5, 0)), (0, 0), 5)])
def test_circle(d, values, c, r):
    assert run(d, "CIRCLE", *values).ask is None
    la(net(d)[0], ("C", c, r))


def test_circle_preview(d):
    m = run(d, "CIRCLE", (0, 0))
    assert m.ask.points and ("C", (0, 0), 5.0) in m.ask.preview((3, 4))
    m.gui("D")
    assert ("C", (0, 0), 2.5) in m.ask.preview((3, 4))


def test_arc(d):
    run(d, "ARC", (5, 0), (0, 5), (-5, 0))
    m = run(d, "ARC", "C", (0, 0), (5, 0))
    assert m.ask.preview((0, 9))[-1][0] == "A"
    m.gui((0, 9))
    la(net(d)[0], ("A", (0, 0), 5, 0, math.pi))
    la(net(d)[1], ("A", (0, 0), 5, 0, math.pi / 2))


def test_arc_thang_hang(d):
    m = run(d, "ARC", (0, 0), (1, 0), (2, 0))
    assert m.said and m.ask.kind == "point"
    m.gui((1, 1))
    assert len(net(d)) == 1


def test_rectang(d):
    m = run(d, "RECTANG", (0, 0))
    assert m.ask.corner and m.ask.base == (0, 0) and len(sk.prims(m.ask.preview((4, 3))[0])) == 4
    m.gui((20, 0))
    assert m.said and m.ask
    m.gui((20, 10))
    la(net(d)[0], ("W", ((0, 0, 0), (20, 0, 0), (20, 10, 0), (0, 10, 0)), True))


def test_polygon(d):
    m = run(d, "POLYGON", 2)
    assert m.said and m.ask.kind == "number"
    m.gui(6, (0, 0), "I", (10, 0))
    run(d, "POLYGON", 6, (0, 0), "C", (10, 0))
    run(d, "POLYGON", 4, (0, 0), "C", 5)
    noi, ngoai, go = net(d)
    assert noi[0] == "W" and noi[2] and len(noi[1]) == 6 and (10, 0, 0) in noi[1]
    assert min(sk.dist((0, 0), sk.at(p, 0.5)) for p in sk.prims(ngoai)) == pytest.approx(10)
    assert sk.nearest(ngoai, (10, 0))[0] < 1e-9
    lo, hi = sk.bbox([go])                                  # gõ số: cạnh đáy nằm ngang
    assert (*lo, *hi) == pytest.approx((-5, -5, 5, 5))


@pytest.mark.parametrize("values, c, major, ratio", [
    (((-10, 0), (10, 0), 4), (0, 0), (10, 0), 0.4), (("C", (1, 1), (11, 1), (1, 6)), (1, 1), (10, 0), 0.5),
    (("C", (0, 0), (4, 0), 8), (0, 0), (0, 8), 0.5)])
def test_ellipse(d, values, c, major, ratio):
    run(d, "ELLIPSE", *values)
    e, = d.entities()
    assert e.dxftype() == "ELLIPSE" and e.dxf.ratio == pytest.approx(ratio)
    assert (*e.dxf.center.vec2, *e.dxf.major_axis.vec2) == pytest.approx((*c, *major))


def test_ellipse_preview(d):
    m = run(d, "ELLIPSE", "C", (0, 0), (10, 0))
    assert m.ask.preview((0, 0)) == []
    lo, hi = sk.bbox(m.ask.preview((0, 5))[-1:])
    assert (*lo, *hi) == pytest.approx((-10, -5, 10, 5), abs=0.01)


def test_text(d):
    noi_dung = "Lỗ Ø5 %%c \\P 刻字  "
    m = run(d, "TEXT", (1, 2), 0)
    assert m.said and m.ask.kind == "number"
    m.gui(4, 90, "   ")
    assert len(m.said) == 2 and m.ask.kind == "text"
    m.gui(noi_dung)
    e, = d.entities()
    assert (e.dxftype(), e.dxf.text, e.dxf.height, e.dxf.rotation) == ("TEXT", noi_dung, 4, 90)
    assert e.dxf.insert == (1, 2, 0)
    m("TEXT", (0, 0))
    assert m.ask.default == 4


def test_mtext(d):
    m = run(d, "MTEXT", (0, 0), (50, 20), 3, "dòng 1", "c", "{\\C1;đỏ}", ENTER)
    e, = d.entities()
    assert m.ask is None and e.dxftype() == "MTEXT" and e.text == "dòng 1\\Pc\\P{\\C1;đỏ}"
    assert e.dxf.insert == (0, 20, 0) and e.dxf.width == 50 and e.dxf.char_height == 3 and e.dxf.attachment_point == 1
    m("MTEXT", (0, 0), (50, 20), ENTER)
    assert m.ask.kind == "text"
    m.gui(ENTER)
    assert len(d.entities()) == 1


# ------------------------------------------------------------------ chọn nét

def test_erase(d):
    a, b, c = (line(d, (i, 0), (i, 5)) for i in range(3))
    m = run(d, "ERASE", chon=[a, b])
    assert m.ask is None and d.entities() == [c] and m.ctx.selection == []
    mot_buoc(d, 3)
    m("ERASE")
    assert m.ask.kind == "select"
    m.gui([c])
    assert d.entities() == []


def test_enter_khi_chon_la_thoi(d):
    e = line(d, (0, 0), (1, 0))
    m = run(d, "ERASE", 5.0, bam(e, 0, 0))
    assert len(m.said) == 2 and m.ask.kind == "select"
    assert run(d, "ERASE", ENTER).ask is None
    assert run(d, "ERASE", []).ask is None
    assert len(d.entities()) == 1


def test_bo_net_khoa_va_bao(d):
    a, b = line(d, (0, 0), (1, 0), layer=khoa(d)), line(d, (0, 1), (1, 1))
    d.set_layer("KHOA", locked=True)
    m = run(d, "ERASE", chon=[a, b])
    assert d.entities() == [a] and len(m.said) == 1 and "1" in m.said[0]
    m = run(d, "ERASE", chon=[a])
    assert m.ask.kind == "select" and len(m.said) == 1


def test_chon_san_da_mat(d):
    """Chọn xong rồi hoàn tác làm mất nét."""
    a = line(d, (0, 0), (1, 0))
    d.undo()
    assert run(d, "ERASE", chon=[a]).ask.kind == "select"


# ------------------------------------------------------------------ move, copy, rotate, scale, mirror, mảng, stretch

def test_move(d):
    e = line(d, (0, 0), (10, 0))
    m = run(d, "MOVE", chon=[e])
    assert m.ask.kind == "point"
    m.gui((1, 1))
    assert np.allclose(m.ask.preview((4, 5))[-1], [(3, 4), (13, 4)])
    m.gui((4, 5))
    assert m.ask is None
    la(net(d)[0], ("L", (3, 4), (13, 4)))
    run(d, "MOVE", [e], (1, 2), ENTER)              # Enter: điểm đầu là độ dời
    la(net(d)[0], ("L", (4, 6), (14, 6)))


def test_copy_nhieu_ban(d):
    e = line(d, (0, 0), (10, 0))
    m = run(d, "COPY", (0, 0), (0, 5), (0, 9), ENTER, chon=[e])
    assert m.ask is None and [c[1][1] for c in net(d)] == [0, 5, 9]
    mot_buoc(d, 1)
    assert run(d, "COPY", (0, 20), ENTER, chon=[e]).ask is None
    la(net(d)[-1], ("L", (0, 20), (10, 20)))


def test_copy_tu_layer_khoa(d):
    e = line(d, (0, 0), (10, 0), layer=khoa(d))
    d.set_layer("KHOA", locked=True)
    m = run(d, "COPY", (0, 0), (0, 5), ENTER, chon=[e])
    assert not m.said and d.entities()[-1].dxf.layer == "0"


@pytest.mark.parametrize("values, mong", [
    ((90,), (0, 10)), (((-5, 0),), (-10, 0)), (("R", 30, 120), (0, 10)), (("R", (5, 5), (6, 6), (0, 9)), None)])
def test_rotate(d, values, mong):
    e = line(d, (0, 0), (10, 0))
    assert run(d, "ROTATE", (0, 0), *values, chon=[e]).ask is None
    la(net(d)[0], ("L", (0, 0), mong or (10 * math.sqrt(0.5), 10 * math.sqrt(0.5))))
    mot_buoc(d, 1)


def test_rotate_copy(d):
    e = line(d, (0, 0), (10, 0))
    m = run(d, "ROTATE", (0, 0), "C", chon=[e])
    assert np.allclose(m.ask.preview((0, 3))[-1], [(0, 0), (0, 10)])
    m.gui(90)
    la(net(d)[0], ("L", (0, 0), (10, 0)))
    la(net(d)[1], ("L", (0, 0), (0, 10)))
    mot_buoc(d, 1)


@pytest.mark.parametrize("values, r", [((2,), 10), (((3, 0),), 15), (("R", 5, 20), 20), (("R", (1, 1), (1, 3), (6, 0)), 15)])
def test_scale(d, values, r):
    e = tron(d, (0, 0), 5)
    assert run(d, "SCALE", (0, 0), *values, chon=[e]).ask is None
    la(net(d)[0], ("C", (0, 0), r))


def test_scale_copy_va_so_sai(d):
    e = tron(d, (0, 0), 5)
    m = run(d, "SCALE", (0, 0), "C", 0, chon=[e])
    assert m.said and m.ask.kind == "number"
    m.gui(2)
    assert [c[2] for c in net(d)] == [5, 10]


def test_mirror(d):
    e = line(d, (1, 0), (5, 0))
    m = run(d, "MIRROR", (0, 0), chon=[e])
    assert np.allclose(m.ask.preview((0, 1))[-1], [(-1, 0), (-5, 0)])
    m.gui((0, 1))
    assert m.ask.kind == "word" and m.ask.default == "K"
    m.gui(ENTER)
    assert len(net(d)) == 2
    la(net(d)[1], ("L", (-1, 0), (-5, 0)))
    run(d, "MIRROR", (0, 0), (0, 1), "C", chon=[e])
    assert len(net(d)) == 2
    la(net(d)[0], ("L", (-1, 0), (-5, 0)))


def test_mirror_xoa_goc_tren_layer_khoa(d):
    """Nét gốc bị khoá thì ở lại, bản lật nằm ở layer hiện hành."""
    a, b = line(d, (1, 0), (5, 0), layer=khoa(d)), line(d, (1, 1), (5, 1))
    d.set_layer("KHOA", locked=True)
    m = run(d, "MIRROR", (0, 0), (0, 1), "C", chon=[a, b])
    assert len(m.said) == 1 and "1 nét gốc" in m.said[0] and len(net(d)) == 3
    la(sh.curve_of(a), ("L", (1, 0), (5, 0)))
    la(sh.curve_of(b), ("L", (-1, 1), (-5, 1)))
    moi = d.entities()[-1]
    la(sh.curve_of(moi), ("L", (-1, 0), (-5, 0)))
    assert moi.dxf.layer == "0"
    mot_buoc(d, 2)


def test_array_rect(d):
    e = tron(d, (0, 0), 1)
    run(d, "ARRAY", ENTER, 2, 3, 10, 20, chon=[e])
    assert sorted(c[1] for c in net(d)) == [(x, y) for x in (0, 20, 40) for y in (0, 10)]
    mot_buoc(d, 1)


def test_array_mot_hang_va_so_sai(d):
    e = tron(d, (0, 0), 1)
    m = run(d, "ARRAY", "R", 1.5, 1, 1, chon=[e])
    assert len(m.said) == 2 and m.ask.kind == "number"
    m.gui(3, 0, 5)
    assert len(m.said) == 3 and [c[1] for c in net(d)] == [(0, 0), (5, 0), (10, 0)]


def test_array_polar(d):
    e = tron(d, (10, 0), 1)
    run(d, "ARRAY", "P", (0, 0), 4, ENTER, chon=[e])
    assert np.allclose(sorted(c[1] for c in net(d)), [(-10, 0), (0, -10), (0, 10), (10, 0)])


def test_stretch(d):
    vuong(d)
    xa = vuong(d, 100, 100)
    m = run(d, "STRETCH", (15, 15))
    assert m.ask.corner
    m.gui((5, -5), (0, 0))
    assert max(p[0] for p in m.ask.preview((3, 0))[-1][1]) == 13
    m.gui((3, 0))
    la(net(d)[0], ("W", ((0, 0, 0), (13, 0, 0), (13, 10, 0), (0, 10, 0)), True))
    la(sh.curve_of(xa), ("W", ((100, 100, 0), (110, 100, 0), (110, 110, 0), (100, 110, 0)), True))
    for khung in (((50, 50), (60, 60)), ((4, -1), (6, 1))):      # trống; chỉ cắt ngang cạnh, không trùm đỉnh nào
        m("STRETCH", *khung)
        assert "đỉnh" in m.said[-1] and m.ask.kind == "point" and m.ask.base is None


def test_stretch_net_chon_san(d):
    a, b = line(d, (0, 0), (10, 0)), line(d, (0, 1), (10, 1))
    run(d, "STRETCH", (8, -5), (15, 5), (0, 0), (2, 0), chon=[a])
    la(sh.curve_of(a), ("L", (0, 0), (12, 0)))
    la(sh.curve_of(b), ("L", (0, 1), (10, 1)))


def test_stretch_nhieu_net_xem_truoc_khung(d):
    with d.step("Vẽ"):
        for y in range(300):
            d.add("LINE", {"start": (0, y), "end": (10, y)})
    m = run(d, "STRETCH", (20, -5), (5, 400), (0, 0))
    hinh = m.ask.preview((3, 0))
    assert len(hinh) < 5 and hinh[-1][1][1][:2] == (13, 0)
    m.gui((3, 0))
    assert all(c[2][0] == 13 for c in net(d))


# ------------------------------------------------------------------ offset, trim, extend, bo góc, chamfer

def test_offset_lien_tiep(d):
    e = tron(d, (0, 0), 10)
    m = run(d, "OFFSET", 0)
    assert m.said and m.ask.kind == "number"
    m.gui(2, bam(e, 10, 0))
    assert m.ask.preview((0, 0))[0][2] == 8 and m.ask.preview((50, 0))[0][2] == 12
    m.gui((0, 0), bam(e, 10, 0), (50, 0), bam(e, 10, 0), (50, 0), "U", ENTER)
    assert [c[2] for c in net(d)] == [10, 8, 12]
    mot_buoc(d, 1)
    m("OFFSET")
    assert m.ask.default == 2
    m("OFFSET", (0, 0), (0, 3), bam(e, 10, 0), (0, 0), ENTER)       # khoảng đo bằng 2 điểm
    assert net(d)[-1][2] == 7


def test_offset_qua_lon(d):
    e = tron(d, (0, 0), 10)
    m = run(d, "OFFSET", 20, bam(e, 10, 0), (0, 0))
    assert m.said and m.ask.kind == "point" and len(net(d)) == 1
    m.gui((50, 0))
    assert m.ask.kind == "pick" and net(d)[-1][2] == 30


def test_offset_chu_thi_bao(d):
    e = them(d, "TEXT", {"text": "a", "insert": (0, 0), "height": 3})
    m = run(d, "OFFSET", 2, bam(e, 0, 0))
    assert m.said and m.ask.kind == "pick"


def _thang(d):
    """1 đường ngang bị 4 đường đứng cắt"""
    for x in (10, 20, 30, 40):
        line(d, (x, -5), (x, 5))
    return line(d, (0, 0), (50, 0))


def test_trim_lien_tiep_mot_buoc(d):
    ngang = _thang(d)
    dung = d.entities()[:3]
    m = run(d, "TRIM", *(bam(e, x, 3) for e, x in zip(dung, (10, 20, 30))))
    assert m.ask.kind == "pick" and not m.said
    m.gui(ENTER)
    for c, x in zip(net(d), (10, 20, 30)):
        la(c, ("L", (x, -5), (x, 0)))
    assert d.undo() == REGISTRY["TRIM"].text
    assert all(c[2][1] == 5 for c in net(d)[:4]) and len(d.entities()) == 5
    assert ngang in d.entities()


def test_trim_lui_va_trat(d):
    ngang = _thang(d)
    roi = line(d, (0, 50), (5, 50))
    a, b = d.entities()[:2]
    m = run(d, "TRIM", bam(a, 10, 3), bam(roi, 1, 50), Picked(None, (70, 70)), bam(b, 20, 3), "U")
    assert len(m.said) == 2 and m.ask.kind == "pick"            # 1 lần không có gì cắt, 1 lần trượt
    la(sh.curve_of(a), ("L", (10, -5), (10, 0)))
    la(sh.curve_of(b), ("L", (20, -5), (20, 5)))
    m.gui("U", "U", ENTER)
    assert len(m.said) == 3 and len(d.entities()) == 6 and ngang in d.entities()
    la(sh.curve_of(a), ("L", (10, -5), (10, 5)))


def test_trim_layer_khoa(d):
    _thang(d)
    a = d.entities()[0]
    with d.step("x"):
        d.change(a)
        a.dxf.layer = khoa(d)
    d.set_layer("KHOA", locked=True)
    m = run(d, "TRIM", bam(a, 10, 3))
    assert "khoá" in m.said[0] and m.ask.kind == "pick"


def test_trim_roi_extend_mot_lan(d):
    _thang(d)
    a = d.entities()[0]
    ngan = line(d, (0, 2), (4, 2))
    m = run(d, "TRIM", "E")
    m.gui(bam(ngan, 4, 2), bam(a, 10, 4), ENTER)
    la(sh.curve_of(ngan), ("L", (0, 2), (10, 2)))
    la(sh.curve_of(a), ("L", (10, -5), (10, 2)))


def test_extend(d):
    line(d, (20, -5), (20, 5))
    e, f = line(d, (0, 0), (10, 0)), line(d, (0, 3), (30, 3))
    m = run(d, "EXTEND", bam(e, 9, 0), bam(e, 1, 0), "T", bam(f, 29, 3), ENTER)
    assert len(m.said) == 1                                     # phía trái không có gì
    la(sh.curve_of(e), ("L", (0, 0), (20, 0)))
    la(sh.curve_of(f), ("L", (0, 3), (20, 3)))
    mot_buoc(d, 3)


def _goc(d, y=0):
    return line(d, (0, y), (20, y)), line(d, (20, y), (20, y + 20))


def test_fillet_nho_ban_kinh(d):
    a, b = _goc(d)
    m = run(d, "FILLET", "R", 3, bam(a, 5, 0), bam(b, 20, 10))
    assert m.ask is None
    la(net(d)[2], ("A", (17, 3), 3, 1.5 * math.pi, math.pi / 2))
    mot_buoc(d, 2)
    a, b = _goc(d, 50)
    m("FILLET", bam(a, 5, 50), bam(b, 20, 60))
    assert net(d)[-1][2] == 3


def test_fillet_qua_lon(d):
    a, b = _goc(d)
    m = run(d, "FILLET", "R", 300, bam(a, 5, 0), bam(b, 20, 10))
    assert len(net(d)) == 2 and m.ask.kind == "pick" and "quá lớn" in m.said[-1]
    m.gui("R", 3, bam(b, 20, 10))
    assert m.ask is None and net(d)[2][2] == 3


def test_fillet_nhieu_goc(d):
    a, b = _goc(d)
    c, e = _goc(d, 50)
    m = run(d, "FILLET", "R", 2, "M", bam(a, 5, 0), bam(b, 20, 10), bam(c, 5, 50), bam(e, 20, 60))
    assert len(net(d)) == 6 and m.ask.kind == "pick"
    m.gui("U")
    assert len(net(d)) == 5
    m.gui(ENTER)
    mot_buoc(d, 4)


def test_fillet_bam_chu(d):
    e = them(d, "TEXT", {"text": "a", "insert": (0, 0), "height": 3})
    m = run(d, "FILLET", bam(e, 0, 0))
    assert "TEXT" in m.said[-1] and m.ask.kind == "pick"


def test_chamfer(d):
    a, b = _goc(d)
    m = run(d, "CHAMFER", "D", 2, 3, bam(a, 5, 0), bam(b, 20, 10))
    assert m.ask is None
    la(net(d)[2], ("L", (18, 0), (20, 3)))
    m("CHAMFER", "D")
    assert m.ask.default == 2
    m.gui(5)
    assert m.ask.default == 5


# ------------------------------------------------------------------ explode, join, thuộc tính, layer

def test_explode(d):
    e, don = vuong(d), line(d, (50, 0), (60, 0))
    m = run(d, "EXPLODE", chon=[e, don])
    assert m.ask is None and len(m.said) == 1 and [c[0] for c in net(d)] == ["L"] * 5
    mot_buoc(d, 2)


def _khoi_mat_net(d):
    """INSERT phóng lệch 2 trục, có 1 đường tròn bán kính 0 không đổi ra ellipse được."""
    blk = d.doc.blocks.new("B")
    blk.add_line((0, 0), (5, 0))
    blk.add_circle((0, 0), 0)
    return them(d, "INSERT", {"name": "B", "insert": (0, 0), "xscale": 2})


def test_explode_mat_net_thi_hoi(d):
    e = _khoi_mat_net(d)
    m = run(d, "EXPLODE", chon=[e])
    assert "CIRCLE" in m.said[0] and (m.ask.kind, m.ask.words, m.ask.default) == ("word", ("C", "K"), "K")
    m.gui(ENTER)
    assert m.ask is None and d.entities() == [e]
    m("EXPLODE", "C", chon=[e])
    assert [x.dxftype() for x in d.entities()] == ["LINE"]


def test_join(d):
    a, b = _goc(d)
    kin = tron(d, (0, 0), 3)
    m = run(d, "JOIN", chon=[a])
    assert m.said and m.ask.kind == "select"
    m.gui([a, b, kin])
    assert m.ask is None and len(m.said) == 2
    assert sorted(c[0] for c in net(d)) == ["C", "W"]


def test_matchprop(d):
    d.add_layer("F2")
    nguon, a, b = line(d, (0, 0), (1, 0), layer="F2", color=3), line(d, (0, 1), (1, 1)), line(d, (0, 2), (1, 2))
    m = run(d, "MATCHPROP", bam(nguon, 0, 0), [a, b])
    assert m.ask is None and all((e.dxf.layer, e.dxf.color) == ("F2", 3) for e in (a, b))
    mot_buoc(d, 3)
    c = line(d, (0, 3), (1, 3))
    m = run(d, "MATCHPROP", chon=[nguon])               # nét chọn sẵn là nét mẫu
    assert m.ask.kind == "select"
    m.gui([c])
    assert c.dxf.layer == "F2"


def test_chlayer(d):
    d.add_layer("F2 Mặt trước")
    a, b = line(d, (0, 0), (1, 0)), line(d, (0, 1), (1, 1))
    m = run(d, "CHLAYER", "f2 mặt TRƯỚC", chon=[a, b])
    assert m.ask is None and a.dxf.layer == b.dxf.layer == "F2 Mặt trước"
    assert d.undo() == REGISTRY["CHLAYER"].text and a.dxf.layer == b.dxf.layer == "0"


def test_chlayer_layer_moi(d):
    a = line(d, (0, 0), (1, 0))
    m = run(d, "CHLAYER", "THR", chon=[a])
    assert m.ask.words == ("C", "K")
    m.gui("K")
    assert m.ask.kind == "text" and not d.doc.layers.has_entry("THR")
    m.gui("a<b", "C")
    assert m.said and m.ask.kind == "text"
    m.gui("THR", "C")
    assert m.ask is None and a.dxf.layer == "THR"
    d.undo()
    assert a.dxf.layer == "0" and not d.doc.layers.has_entry("THR")


def test_layer(d):
    d.add_layer("F2")
    m = run(d, "LAYER")
    assert m.ask.default == "0"
    m.gui("f2")
    assert m.ask is None and d.layer == "F2"
    m("LAYER", "THR", "C")
    assert d.layer == "THR"
    assert m("LAYER", ENTER).ask is None and d.layer == "THR"


# ------------------------------------------------------------------ đo, hoàn tác, phóng

def test_dist(d):
    m = run(d, "DIST", (1, 1), (4, 5))
    assert m.ask is None and "5" in m.said[0] and "3" in m.said[0] and "53.13" in m.said[0]


@pytest.mark.parametrize("p, goc", [((9, 9), "45"), ((-9, -9), "135")])
def test_angle(d, p, goc):
    a, b = line(d, (-10, 0), (10, 0)), line(d, (-10, -10), (10, 10))
    m = run(d, "ANGLE", bam(a, 9, 0), bam(b, *p))
    assert m.ask is None and m.said[0].startswith(f"Góc: {goc}°")


def test_angle_cung_va_song_song(d):
    cung = them(d, "ARC", {"center": (0, 0), "radius": 5, "start_angle": 10, "end_angle": 70})
    m = run(d, "ANGLE", bam(cung, 5, 1))
    assert "60°" in m.said[0]
    a, b, o = line(d, (0, 0), (10, 0)), line(d, (0, 5), (10, 5)), tron(d, (0, 0), 3)
    m = run(d, "ANGLE", bam(o, 3, 0))
    assert m.said and m.ask.kind == "pick"
    m.gui(bam(a, 1, 0), bam(b, 1, 5))
    assert "song song" in m.said[-1]


def test_radius(d):
    o, a = tron(d, (0, 0), 2.5), line(d, (0, 0), (10, 0))
    m = run(d, "RADIUS", bam(a, 1, 0))
    assert m.said and m.ask.kind == "pick"
    m.gui(bam(o, 2.5, 0))
    assert m.ask is None and "2.5" in m.said[-1] and "Ø5" in m.said[-1]
    bo = them(d, "LWPOLYLINE", {}, points=[(0, 0, 0), (10, 0, 1), (10, 8, 0)], format="xyb")
    assert "R4" in run(d, "RADIUS", bam(bo, 14, 4)).said[0]


def test_area(d):
    m = run(d, "AREA", (0, 0), (10, 0), (10, 4))
    assert m.ask.preview((0, 4))[0][2] is True
    m.gui((0, 4), ENTER)
    assert "40 mm²" in m.said[0] and "28 mm" in m.said[0]
    nua = them(d, "LWPOLYLINE", {}, points=[(0, 0, 1), (10, 0, 0)], format="xyb", closed=True)
    assert "39.27 mm²" in run(d, "AREA", "O", bam(nua, 0, 0)).said[0]
    elip = them(d, "ELLIPSE", {"center": (0, 0), "major_axis": (10, 0), "ratio": 0.5})
    assert "157.08" in run(d, "AREA", chon=[elip]).said[0]
    ho = line(d, (0, 0), (10, 0))
    m = run(d, "AREA", "O", bam(ho, 0, 0))
    assert m.said and m.ask.kind == "pick"
    m = run(d, "AREA", chon=[vuong(d), tron(d, (0, 0), 1)])
    assert f"{100 + math.pi:.3f}" in m.said[-1]


def test_undo_redo(d):
    m = run(d, "LINE", (0, 0), (5, 0), (5, 5), ENTER)
    m("U")
    assert m.ask is None and not d.entities()
    m("REDO")
    assert len(d.entities()) == 2
    assert d.undo() == REGISTRY["LINE"].text                    # bước vẫn mang tên cũ
    m("UNDO")
    assert "Không" in m.said[-1]


def test_zoom(d):
    nhin = []
    m = run(d, "ZOOM", "E", zoom_all=lambda: nhin.append("E"), zoom_window=lambda a, b: nhin.append((a, b)))
    m("ZOOM", "W", (0, 0), (5, 5))
    m("ZOOM", (1, 1))
    assert m.ask.corner
    m.gui((2, 2))
    assert nhin == ["E", ((0, 0), (5, 5)), ((1, 1), (2, 2))]
    m = run(d, "ZOOM")
    assert m.ask is None and len(m.said) == 1


# ------------------------------------------------------------------ hình xem trước

def test_preview_chu_va_block(d):
    d.doc.blocks.new("B").add_circle((0, 0), 2)
    chen = them(d, "INSERT", {"name": "B", "insert": (0, 0)})
    chu = them(d, "TEXT", {"text": "abc", "insert": (0, 0), "height": 3})
    m = run(d, "MOVE", (0, 0), chon=[chen, chu])
    hinh = [p for p in m.ask.preview((100, 0)) if isinstance(p, np.ndarray)]
    assert len(hinh) > 1 and all(p[:, 0].min() > 90 for p in hinh)


def test_preview_nhieu_net_van_nhanh(d):
    with d.step("Vẽ"):
        es = [d.add("LINE", {"start": (i % 200, i // 200), "end": (i % 200 + 1, i // 200)}) for i in range(20000)]
    m = run(d, "ROTATE", (0, 0), chon=es)
    t = time.perf_counter()
    for i in range(20):
        hinh = m.ask.preview((10, i + 1))
    assert len(hinh) == 2 and [len(x) for x in hinh if isinstance(x, np.ndarray)] == [5]        # dây chun và 1 khung bao
    assert time.perf_counter() - t < 2
    lo = min(p[:, 0].min() for p in m.ask.preview((10, 0)) if isinstance(p, np.ndarray))
    assert lo == 0


def test_preview_block_lon_ra_khung(d):
    b = d.doc.blocks.new("B")
    for i in range(500):
        b.add_line((i, 0), (i, 5))
    es = [them(d, "INSERT", {"name": "B", "insert": (0, y)}) for y in (0, 100)]
    m = run(d, "MOVE", (0, 0), chon=es)
    hinh = [p for p in m.ask.preview((0, 0)) if isinstance(p, np.ndarray)]
    assert [(p[:, 1].min(), p[:, 1].max()) for p in hinh] == [(0, 5), (100, 105)]


# ------------------------------------------------------------------ nét đang ẩn, nét đã mất

AN = [{"on": False}, {"frozen": True}]


def _net_an(d, an, ve=line, *args):
    """1 nét trên layer AN rồi tắt / đóng băng layer đó."""
    d.add_layer("AN")
    e = ve(d, *(args or ((0, 0), (10, 0))), layer="AN")
    d.set_layer("AN", **an)
    return e


@pytest.mark.parametrize("an", AN)
@pytest.mark.parametrize("lenh", ["ERASE", "MOVE"])
def test_net_an_chon_san_bi_bo_qua(d, an, lenh):
    e, rev = _net_an(d, an), d.rev
    thay = line(d, (0, 5), (10, 5))
    m = run(d, lenh, chon=[e])
    assert m.ask.kind == "select" and "1 nét đang ẩn" in m.said[0]
    m.runner.cancel()
    m = run(d, lenh, chon=[e, thay])
    if lenh == "MOVE":
        m.gui((0, 0), (0, 3))
    assert m.ask is None and "1 nét đang ẩn" in m.said[0]
    assert d.entities() == ([e] if lenh == "ERASE" else [e, thay])
    assert e.dxf.handle not in d.changes_since(rev)[0]
    la(sh.curve_of(e), ("L", (0, 0), (10, 0)))


@pytest.mark.parametrize("an", AN)
@pytest.mark.parametrize("lenh", ["TRIM", "EXTEND", "FILLET", "OFFSET", "MATCHPROP"])
def test_bam_net_an_bi_tu_choi(d, an, lenh):
    e = _net_an(d, an)
    line(d, (5, -5), (5, 5))
    m = run(d, lenh, *([2] if lenh == "OFFSET" else []))
    ask, rev = m.ask, d.rev
    m.gui(bam(e, 8, 0))
    assert m.ask is ask and "ẩn" in m.said[-1] and d.rev == rev


@pytest.mark.parametrize("an", AN)
def test_area_khong_tinh_net_an(d, an):
    e = _net_an(d, an, tron, (0, 0), 5)
    m = run(d, "AREA", chon=[e])
    assert m.ask and "ẩn" in m.said[0] and "Diện tích" not in "".join(m.said)
    m.gui("O", bam(e, 5, 0))
    assert m.ask.kind == "pick" and "ẩn" in m.said[-1]
    m = run(d, "AREA", chon=[e, vuong(d)])
    assert "100 mm²" in m.said[-1]


def _khoi_tren_layer(d, layer_con):
    """Block trên layer AN, nét bên trong ở layer_con."""
    d.add_layer("AN")
    d.add_layer("THAY")
    d.doc.blocks.new("B").add_line((0, 0), (5, 0), dxfattribs={"layer": layer_con})
    return them(d, "INSERT", {"name": "B", "insert": (0, 0), "layer": "AN"})


def test_block_tren_layer_tat_van_thay(d):
    e = _khoi_tren_layer(d, "THAY")
    d.set_layer("AN", on=False)
    m = run(d, "MOVE", (0, 0), (3, 0), chon=[e])
    assert not m.said and e.dxf.insert == (3, 0, 0)
    run(d, "ERASE", chon=[e])
    assert not d.entities()


@pytest.mark.parametrize("con, an", [("THAY", {"frozen": True}), ("0", {"on": False})])
def test_block_khong_con_thay(d, con, an):
    """Đóng băng thì mất cả block; layer tắt mà nét con ở layer 0 thì cũng không còn gì để thấy."""
    e = _khoi_tren_layer(d, con)
    d.set_layer("AN", **an)
    m = run(d, "ERASE", chon=[e])
    assert d.entities() == [e] and "ẩn" in m.said[0]


def test_bam_net_da_mat(d):
    e = line(d, (0, 0), (10, 0))
    m = run(d, "FILLET", "R", 2)
    d.undo()
    ask = m.ask
    m.gui(bam(e, 1, 0))
    assert m.ask is ask and "không còn" in m.said[-1]


@pytest.mark.parametrize("an", AN)
def test_stretch_chon_san_co_net_an(d, an):
    e = _net_an(d, an)
    thay = line(d, (0, 1), (10, 1))
    m = run(d, "STRETCH", chon=[e, thay])
    assert "1 nét đang ẩn" in m.said[0]
    m.gui((8, -5), (15, 5), (0, 0), (2, 0))
    la(sh.curve_of(thay), ("L", (0, 1), (12, 1)))
    la(sh.curve_of(e), ("L", (0, 0), (10, 0)))


@pytest.mark.parametrize("an", AN)
def test_stretch_chon_san_toan_net_an_thi_chon_bang_khung(d, an):
    e = _net_an(d, an)
    thay = line(d, (0, 1), (10, 1))
    m = run(d, "STRETCH", chon=[e])
    assert "1 nét đang ẩn" in m.said[0]
    m.gui((8, -5), (15, 5), (0, 0), (2, 0))
    la(sh.curve_of(thay), ("L", (0, 1), (12, 1)))
    la(sh.curve_of(e), ("L", (0, 0), (10, 0)))


def test_stretch_chon_san_toan_net_khoa_thi_bao_va_dung(d):
    khoa(d)
    e = line(d, (0, 0), (10, 0), layer="KHOA")
    line(d, (0, 1), (10, 1))
    d.set_layer("KHOA", locked=True)
    m = run(d, "STRETCH", chon=[e])
    assert m.ask is None and "khoá" in m.said[-1]


# ------------------------------------------------------------------ U, làm lại và danh sách hoàn tác

def test_line_lui_khong_de_lai_trong_lam_lai(d):
    m = run(d, "LINE", (0, 0), (10, 0), (10, 5), "U", ENTER)
    m("REDO")
    assert len(d.entities()) == 1 and "Không có gì" in m.said[-1]
    m("UNDO")
    m("REDO")
    assert len(d.entities()) == 1 and m.said[-2:] == ["Hoàn tác: Đường thẳng", "Làm lại: Đường thẳng"]


def test_pline_lui_khong_de_lai_trong_lam_lai(d):
    m = run(d, "PLINE", (0, 0), (10, 0), (10, 5), "U", ENTER)
    m("REDO")
    assert len(net(d)[0][1]) == 2 and "Không có gì" in m.said[-1]


def test_trim_lui_khong_de_lai_trong_lam_lai(d):
    _thang(d)
    a, b = d.entities()[:2]
    m = run(d, "TRIM", bam(a, 10, 3), bam(b, 20, 3), "U", ENTER)
    m("REDO")
    la(sh.curve_of(b), ("L", (20, -5), (20, 5)))
    assert "Không có gì" in m.said[-1]


def test_dang_ve_hoan_tac_van_co_ten(d):
    """Hoàn tác từ bên ngoài lúc lệnh chưa xong: tên bước là tên lệnh, không phải tên tạm."""
    run(d, "LINE", (0, 0), (10, 0))
    assert d.undo() == "Đường thẳng"


def _bat_tat(d):
    d.set_layer("KHAC", on=False)


def test_buoc_la_giua_line(d):
    d.add_layer("KHAC")
    m = run(d, "LINE", (0, 0), (10, 0))
    _bat_tat(d)
    m.gui("U")
    assert len(d.entities()) == 1 and m.ask.base == (10, 0) and not d.doc.layers.get("KHAC").is_on() and m.said
    m.gui((10, 5), (0, 5), "U", "U")
    assert len(d.entities()) == 1 and m.ask.base == (10, 0)
    m.gui("U", (20, 0), (20, 5), ENTER)
    assert len(d.entities()) == 3
    assert [d.undo() for _ in range(3)] == ["Đường thẳng", "Sửa layer", "Đường thẳng"] and not d.entities()
    assert [d.redo() for _ in range(3)] == ["Đường thẳng", "Sửa layer", "Đường thẳng"] and len(d.entities()) == 3


def test_buoc_la_giua_pline(d):
    d.add_layer("KHAC")
    m = run(d, "PLINE", (0, 0), (10, 0))
    _bat_tat(d)
    m.gui("U")
    assert m.ask.base == (10, 0) and m.said and len(net(d)[0][1]) == 2
    m.gui((10, 5), "U", (10, 7), ENTER)
    la(net(d)[0], ("W", ((0, 0, 0), (10, 0, 0), (10, 7, 0)), False))
    assert [d.undo() for _ in range(3)] == ["Đa tuyến", "Sửa layer", "Đa tuyến"] and not d.entities()


def test_buoc_la_giua_trim(d):
    _thang(d)
    d.add_layer("KHAC")
    a, b = d.entities()[:2]
    m = run(d, "TRIM", bam(a, 10, 3))
    _bat_tat(d)
    m.gui("U")
    la(sh.curve_of(a), ("L", (10, -5), (10, 0)))
    m.gui(bam(b, 20, 3), ENTER)
    assert [d.undo() for _ in range(3)] == ["Trim", "Sửa layer", "Trim"]


def test_buoc_la_giua_move(d):
    d.add_layer("KHAC")
    e = line(d, (0, 0), (10, 0))
    m = run(d, "MOVE", (0, 0), chon=[e])
    _bat_tat(d)
    m.gui((0, 5))
    assert m.ask is None and not m.said and [d.undo(), d.undo()] == ["Move", "Sửa layer"]


@pytest.mark.parametrize("lenh, dau", [("LINE", ((0, 0), (10, 0), (10, 5))), ("PLINE", ((0, 0), (10, 0), (10, 5)))])
@pytest.mark.parametrize("lan", [1, 2])
@pytest.mark.parametrize("tiep", [(20, 20), "U", "C", ENTER])
def test_hoan_tac_ngoai_giua_lenh_ve(d, lenh, dau, lan, tiep):
    co_san = line(d, (50, 50), (60, 60))
    m = run(d, lenh, *dau)
    for _ in range(lan):
        d.undo()
    con = net(d)
    m.gui(tiep)
    assert m.ask is None and "bên ngoài" in m.said[-1] and net(d) == con and co_san in d.entities()
    while d.undo():
        pass
    assert not d.entities()
    while d.redo():
        pass
    assert len(d.entities()) == (3 if lenh == "LINE" else 2)


def test_hoan_tac_ngoai_giua_trim(d):
    _thang(d)
    a, b = d.entities()[:2]
    m = run(d, "TRIM", bam(a, 10, 3))
    d.undo()
    m.gui(bam(b, 20, 3))
    assert m.ask is None and "bên ngoài" in m.said[-1] and len(d.entities()) == 5
    la(sh.curve_of(b), ("L", (20, -5), (20, 5)))
    m("TRIM", bam(b, 20, 3), ENTER)
    la(sh.curve_of(b), ("L", (20, -5), (20, 0)))


def test_hoan_tac_ngoai_truoc_khi_lenh_lam_gi(d):
    """Chưa mất bước nào của lệnh thì lệnh chạy tiếp, xong vẫn là 1 bước."""
    line(d, (50, 50), (60, 60))
    m = run(d, "LINE", (0, 0))
    d.undo()
    m.gui((10, 0), (10, 5), "U", "U", (0, 5), (5, 5), ENTER)
    assert len(m.said) == 0 and len(d.entities()) == 2
    mot_buoc(d, 0)


@pytest.mark.parametrize("lenh, truoc", [
    ("MOVE", [(0, 0)]), ("COPY", [(0, 0)]), ("ROTATE", [(0, 0)]), ("MIRROR", [(0, 0), (0, 1)]), ("ARRAY", ["P", (0, 0)]),
    ("CHLAYER", []), ("STRETCH", None)])
def test_net_da_chon_bi_mat(d, lenh, truoc, caplog):
    e = line(d, (1, 0), (10, 0))
    m = run(d, lenh, chon=[e]).gui(*((15, -5), (5, 5), (0, 0)) if truoc is None else truoc)
    d.undo()
    m.gui("0" if lenh == "CHLAYER" else ENTER if lenh == "MIRROR" else 4 if lenh == "ARRAY" else (5, 5))
    assert m.ask is None and "không còn" in m.said[-1] and "bị lỗi" not in m.said[-1]
    assert not d.entities() and not caplog.records


def test_net_da_chon_vua_bi_an(d):
    e = line(d, (1, 0), (10, 0), layer=khoa(d))
    m = run(d, "MOVE", (0, 0), chon=[e])
    d.set_layer("KHOA", on=False)
    m.gui((5, 5))
    assert m.ask is None and "ẩn" in m.said[-1]
    la(sh.curve_of(e), ("L", (1, 0), (10, 0)))


def test_fillet_net_dau_bi_mat(d):
    b = line(d, (20, 0), (20, 20))
    a = line(d, (0, 0), (20, 0))
    m = run(d, "FILLET", "R", 2, bam(a, 5, 0))
    d.undo()
    m.gui(bam(b, 20, 10))
    assert m.ask is None and "không còn" in m.said[-1] and d.entities() == [b]


def test_pline_net_dang_ve_bi_xoa(d):
    m = run(d, "PLINE", (0, 0), (10, 0))
    with d.step("Xoá ở nơi khác"):
        d.remove(d.entities()[0])
    m.gui((10, 5))
    assert m.ask is None and "không còn" in m.said[-1] and not d.entities()
    assert d.undo() == "Xoá ở nơi khác" and d.undo() == "Đa tuyến" and d.undo() is None


# ------------------------------------------------------------------ tên layer, chữ lạ

def test_ten_layer_thua_khoang_trang(d):
    d.add_layer("F2")
    e = line(d, (0, 0), (1, 0))
    assert run(d, "CHLAYER", "  f2 ", chon=[e]).ask is None
    assert e.dxf.layer == "F2"
    m = run(d, "LAYER", "   ")
    assert m.said and m.ask.kind == "text"
    m.gui(" THR ", "C")
    assert d.layer == "THR"


@pytest.mark.parametrize("chu", ["a\nb", "a\rb", "a\r\nb", "a\x00b", "a\x1ab", "a\u2028b", "a\x85b", "a\ud800b", "\\", "^", "{",
                                 "刻😀"])
def test_chu_la_van_luu_duoc(d, tmp_path, chu):
    path = str(tmp_path / "a.dxf")
    for lenh in (("TEXT", (0, 0), 3, 0, chu), ("MTEXT", (0, 0), (9, 9), 3, chu, ENTER), ("LAYER", chu, "C")):
        m = run(d, lenh[0])
        for v in lenh[1:]:
            if m.ask and not (v == "C" and m.ask.kind != "word"):
                m.gui(v)
        d.save(path)
        assert len(Draft.open(path).entities()) == len(d.entities())
    assert len(d.entities()) == 2


# ------------------------------------------------------------------ mirror layer khoá, khép đa tuyến, xem trước offset

def test_mirror_xoa_goc_layer_khoa_hien_hanh_cung_khoa(d):
    e = line(d, (1, 0), (5, 0), layer=khoa(d))
    d.layer = "KHOA"
    d.set_layer("KHOA", locked=True)
    m = run(d, "MIRROR", (0, 0), (0, 1), "C", chon=[e])
    assert "khoá" in m.said[-1] and d.entities() == [e]


@pytest.mark.parametrize("pts", [((0, 0), (10, 0), (0, 0)), ((0, 0), (10, 0), (5, 0)), ((0, 0), (10, 10), (20, 20), (5, 5))])
def test_pline_khong_khep_khi_khong_co_dien_tich(d, pts):
    m = run(d, "PLINE", *pts)
    rev = d.rev
    m.gui("C")
    assert "diện tích" in m.said[-1] and m.ask.base == pts[-1] and d.rev == rev and not net(d)[0][2]
    m.gui((5, 9), (-3, 9), "C")
    assert m.ask is None and net(d)[0][2]


def test_pline_khep_hinh_so_8(d):
    run(d, "PLINE", (0, 0), (10, 10), (10, 0), (0, 10), "C")            # 2 nửa ngược chiều, tổng diện tích có dấu bằng 0
    assert net(d)[0][2]


def _bam_hinh_hoa(d, n, kin):
    pts = [sk.polar((0, 0), 50 + 4 * math.cos(6 * a), a) for a in np.arange(n) / n * 2 * math.pi]
    e = them(d, "LWPOLYLINE", {}, points=pts, format="xy", closed=kin)
    return run(d, "OFFSET", 1, bam(e, 50, 0))


@pytest.mark.parametrize("kin", [True, False])
@pytest.mark.parametrize("n", [20, 290, 5000])
def test_offset_xem_truoc_nhanh(d, n, kin):
    m = _bam_hinh_hoa(d, n, kin)
    lau = 0
    for p, xa in (((0, 0), False), ((200, 3), True), ((1, 1), False)):
        t = time.perf_counter()
        hinh = m.ask.preview(p)
        lau = max(lau, time.perf_counter() - t)
        pts = np.concatenate([x if isinstance(x, np.ndarray) else sk.points(x) for x in hinh])
        r = np.hypot(*pts.T)
        assert r.max() > 54.5 if xa else r.max() < 53.5         # đúng phía
    assert lau < 0.1                                            # tính đủ 290 đỉnh mất 140 ms, 5.000 đỉnh thì nhiều giây


def test_offset_xem_truoc_cung_phia_voi_ket_qua(d):
    """Đa tuyến nhiều đỉnh, con trỏ ở gần góc nhọn: hình xem trước nằm cùng phía với nét sẽ được vẽ."""
    pts = [(i, 0) for i in range(50)] + [(25, 3)]
    e = them(d, "LWPOLYLINE", {}, points=pts, format="xy")
    for p in ((60, -1), (60, 1), (49.5, 0.2), (10, 5), (10, -5), (20, 5)):
        m = run(d, "OFFSET", 0.5, bam(e, 5, 0))
        xem = m.ask.preview(p)[0]
        m.gui(p)
        that = sk.points(net(d)[-1])
        assert np.sign(xem[5, 1]) == np.sign(that[5, 1])
        d.undo()
