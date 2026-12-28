"""Vẽ sketch trong cửa sổ Thiết kế 3D bằng chuột / phím thật: Smart Dimension, quan hệ, công cụ vẽ và sửa nét, bắt điểm, gõ số."""
import math

import numpy as np
import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6 import QtCore, QtGui

from jig2d3d.core import part3d as p3
from jig2d3d.core import sketch_convert as sc
from jig2d3d.core import sketch_geo as sk
from jig2d3d.core import sketch_rules as sr

Q, E = QtCore.Qt, QtCore.QEvent


@pytest.fixture
def win(tmp_path):
    from jig2d3d.ui.design3d_window import DesignWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = DesignWindow(settings=QtCore.QSettings(str(tmp_path / "s.ini"), QtCore.QSettings.IniFormat))
    w.setAttribute(Q.WA_DontShowOnScreen, True)
    w.resize(1300, 850)
    w.show()
    app.processEvents()
    w.sel = [("plane", "TOP")]
    w.start_sketch()
    yield w
    assert w.view.fault is None                             # không có lỗi nào bị nuốt trong lúc xử lý chuột / vẽ
    w.mode = "idle"
    w.part._saved = w.part.items
    w.close()
    w.deleteLater()


def px(w, p):
    return QtCore.QPointF(*w.view.to_px(w.frame.to3d([p]))[0])


def send(w, kind, at, button=Q.LeftButton, held=Q.NoButton, mods=Q.NoModifier):
    c = w.view.canvas
    QtWidgets.QApplication.sendEvent(c, QtGui.QMouseEvent(kind, at, c.mapToGlobal(at), button, held, mods))


def move(w, *p, held=False):
    send(w, E.MouseMove, px(w, p), Q.NoButton, Q.LeftButton if held else Q.NoButton)


def press(w, at, mods=Q.NoModifier):
    send(w, E.MouseMove, at, Q.NoButton)
    send(w, E.MouseButtonPress, at, held=Q.LeftButton, mods=mods)
    send(w, E.MouseButtonRelease, at, mods=mods)


def click(w, *p, mods=Q.NoModifier):
    press(w, px(w, p), mods)


def drag(w, a, b, mods=Q.NoModifier):
    move(w, *a)
    send(w, E.MouseButtonPress, px(w, a), held=Q.LeftButton, mods=mods)
    for k in range(1, 9):
        move(w, a[0] + (b[0] - a[0]) * k / 8, a[1] + (b[1] - a[1]) * k / 8, held=True)
    send(w, E.MouseButtonRelease, px(w, b), mods=mods)


def double(w, at):
    press(w, at)
    send(w, E.MouseButtonDblClick, at, held=Q.LeftButton)
    send(w, E.MouseButtonRelease, at)


def key(w, k, text="", mods=Q.NoModifier, to=None):
    QtWidgets.QApplication.sendEvent(to or w.view.canvas, QtGui.QKeyEvent(E.KeyPress, k, mods, text))


def geo(w):
    return [c for c, _ in w.sketch.curves]


def kinds(w):
    return [r.kind for r in w.sketch.rules]


def put(w, curves, rules=()):
    w.set_curves([(c, False) for c in curves], rules=rules)
    w.set_tool("select")
    w.normal_to()


def rect(w, a=100, b=60):
    """Chữ nhật từ gốc, gõ số cạnh con trỏ."""
    w.set_tool("rect")
    click(w, 0.2, 0.2)
    move(w, 40, 30)
    key(w, Q.Key_1, "1")
    x, y = w.entry.edits
    x.setText(str(a))
    key(w, Q.Key_Tab, to=x)
    assert y.hasFocus() or not w.isActiveWindow()
    y.setText(str(b))
    key(w, Q.Key_Return, to=y)


def size(w):
    lo, hi = sk.bbox(geo(w))
    return tuple(np.round(hi - lo, 6))


def number(w, v):
    assert w.number is not None and w.number.open
    w.number.edit.setText(str(v))
    w.number.accept()


def dims(w):
    return [k for k, r in enumerate(w.sketch.rules) if r.kind in sr.DIMS]


# ------------------------------------------------------------------ kích thước và quan hệ
def test_go_so_canh_con_tro_ra_du_kich_thuoc(win):
    rect(win)
    assert size(win) == (100, 60)
    assert kinds(win).count("DIST") == 2 and {"H", "V", "COIN"} <= set(kinds(win))
    assert win.panel.state == "full" and win.entry is None
    win.undo()
    assert not win.sketch.curves and not win.sketch.rules
    win.redo()
    assert size(win) == (100, 60) and len(dims(win)) == 2


def test_bam_dup_kich_thuoc_sua_so_hinh_doi_theo(win):
    rect(win)
    k = next(k for k in dims(win) if win.sketch.rules[k].value == 100)
    win.set_tool("line")                                    # đang ở công cụ vẽ vẫn sửa được
    double(win, win._scene().dims[k].at)
    number(win, "240/2")
    assert size(win) == (120, 60) and len(geo(win)) == 4 and not win.pts
    win.undo()
    assert size(win) == (100, 60)


def test_smart_dimension(win, monkeypatch):
    rect(win)
    win.set_tool("circle")
    click(win, 50, 30)
    click(win, 60, 30)
    win.set_tool("dim")
    click(win, 60, 30)                                      # đường tròn -> Ø
    move(win, 75, 45)
    assert win.dim_live.kind == "DIA" and win.dim_live.value == pytest.approx(20, abs=0.01)
    before = len(win._hist)
    click(win, 75, 45)
    number(win, 24)
    assert geo(win)[4][2] == pytest.approx(12) and len(win._hist) == before + 1      # đặt + sửa số là 1 bước hoàn tác
    click(win, 50, 30)                                      # tâm lỗ -> cạnh trái
    click(win, 0, 45)
    click(win, 25, 72)
    number(win, 40)
    assert geo(win)[4][1] == pytest.approx((40, 30))
    click(win, *geo(win)[4][1])
    click(win, 70, 0)
    click(win, 60, 12)
    number(win, 20)
    assert geo(win)[4][1] == pytest.approx((40, 20)) and win.panel.state == "full"
    asked = []
    monkeypatch.setattr(type(win), "_ask_driven", lambda self: asked.append(1) or True)      # thêm nữa là thừa: để tham chiếu
    click(win, *geo(win)[4][1])
    click(win, 100, 45)
    click(win, 70, 72)
    assert asked and win.sketch.rules[-1].driven and sr.measure(win.geo, win.sketch.rules[-1]) == pytest.approx(60)
    assert "(" in win._scene().dims[len(win.sketch.rules) - 1].label


def test_keo_chu_chon_xoa_kich_thuoc(win):
    rect(win)
    win.set_tool("select")
    k = dims(win)[0]
    at = win._scene().dims[k].at
    send(win, E.MouseButtonPress, at, held=Q.LeftButton)
    send(win, E.MouseMove, at + QtCore.QPointF(0, 30), Q.NoButton, Q.LeftButton)
    n = len(win._hist)
    send(win, E.MouseButtonRelease, at + QtCore.QPointF(0, 30))
    assert len(win._hist) == n + 1 and win.rule == k and size(win) == (100, 60)
    assert win._scene().dims[k].at.y() == pytest.approx(at.y() + 30, abs=1.5)
    key(win, Q.Key_Delete)
    assert len(dims(win)) == 1 and len(geo(win)) == 4 and win.panel.state == "under"


def test_ky_hieu_quan_he_bam_chon_roi_xoa(win):
    rect(win)
    win.set_tool("select")
    k, box = next((k, b) for k, b in win._scene().marks if win.sketch.rules[k].kind == "H")
    press(win, box.center())
    assert win.rule == k
    n = len(win.sketch.rules)
    key(win, Q.Key_Delete)
    assert len(win.sketch.rules) == n - 1
    win.toggle_relations()
    assert not win._scene().marks and win._scene().dims
    win.toggle_relations()


def test_them_quan_he_tu_bang(win):
    put(win, [("L", (0.0, 0.0), (30.0, 2.0)), ("L", (0.0, 20.0), (30.0, 26.0)), ("C", (60.0, 0.0), 5.0), ("C", (60.0, 30.0), 9.0)])
    click(win, 20, 20 / 15)
    assert win.panel.state == "under" and "H" in win.relation_kinds()
    win.add_relation("H")
    assert abs(geo(win)[0][1][1] - geo(win)[0][2][1]) < 1e-6
    click(win, 20, 24, mods=Q.ControlModifier)
    win.add_relation("PAR")
    a = geo(win)[1]
    assert abs(a[1][1] - a[2][1]) < 1e-6
    click(win, 65, 0)
    click(win, 69, 30, mods=Q.ControlModifier)
    win.add_relation("EQ")
    assert geo(win)[2][2] == pytest.approx(geo(win)[3][2])
    assert win.panel._shown_rules[0]                        # bảng liệt kê quan hệ của nét đang chọn
    k = win.panel._shown_rules[0][0][0]
    win.drop_rule(k)
    assert "EQ" not in kinds(win)


def test_keo_net_co_rang_buoc(win):
    rect(win)
    win.set_tool("select")
    win.drop_rule(next(k for k in dims(win) if win.sketch.rules[k].value == 100))
    n = len(win._hist)
    drag(win, (100, 40), (130, 47))                         # kéo cạnh phải: chỉ rộng ra, chiều cao và góc vuông còn nguyên
    assert size(win)[1] == 60 and size(win)[0] == pytest.approx(130, abs=1) and len(win._hist) == n + 1
    win.undo()
    assert size(win) == (100, 60)


def test_net_dan_khong_tu_gan_rang_buoc(win):
    curves = sk.rectangle((10, 10), (50, 40))
    put(win, curves)
    assert not win.sketch.rules
    drag(win, (50, 40), (56, 46))
    assert not win.sketch.rules and geo(win)[0] == curves[0]        # góc đối diện không nhúc nhích
    assert sk.dist(geo(win)[2][1], (56, 46)) < 0.8


# ------------------------------------------------------------------ vẽ
def test_line_bat_ngang_doc_vuong_goc(win):
    win.set_tool("line")
    click(win, 0, 0)
    move(win, 30, 0.4)
    assert win.kind == "NGANG" and win.guides
    click(win, 30, 0.4)
    click(win, 30.3, 25)
    assert geo(win)[1] == ("L", (30.0, 0.0), (30.0, pytest.approx(25, abs=0.1)))
    assert kinds(win).count("H") == 1 and kinds(win).count("V") == 1
    move(win, 0.3, 25.2)                                    # gióng thẳng đứng với gốc (vừa rê qua) và ngang với điểm trước
    assert win.at[0] == 0 and win.at[1] == geo(win)[1][2][1]
    key(win, Q.Key_Escape)
    assert not win.pts and win.tool == "line"
    key(win, Q.Key_Escape)
    assert win.tool == "select"


def test_go_delta_nhu_autocad(win):
    win.set_tool("line")
    click(win, 0, 0)
    move(win, 20, 10)
    key(win, Q.Key_3, "3")
    a, b = win.entry.edits
    a.setText("30")
    key(win, Q.Key_Comma, ",", to=a)
    b.setText("-12")
    key(win, Q.Key_Return, to=b)
    assert geo(win) == [("L", (0.0, 0.0), (30.0, -12.0))]


def test_giu_ctrl_ve_tu_do(win, monkeypatch):
    monkeypatch.setattr(QtWidgets.QApplication, "keyboardModifiers", staticmethod(lambda: Q.ControlModifier))
    win.set_tool("line")
    click(win, 0.3, 0.3)
    click(win, 30, 0.6)
    assert not win.sketch.rules and geo(win)[0][1] != (0, 0)


def test_chon_khung_chuoi_tat_ca(win):
    put(win, [*sk.rectangle((0, 0), (20, 20)), ("C", (50.0, 10.0), 5.0)])
    drag(win, (-3, -3), (23, 12))                           # trái -> phải: nằm trọn
    assert win.chosen == {0}
    drag(win, (23, 12), (17, -3))                           # phải -> trái: chạm
    assert win.chosen == {0, 1}
    double(win, px(win, (10, 0)))
    assert win.chosen == {0, 1, 2, 3}
    key(win, Q.Key_A, "\x01", Q.ControlModifier)
    assert win.chosen == set(range(5))
    key(win, Q.Key_Escape)
    assert not win.chosen


def test_power_trim(win):
    put(win, [("L", (0.0, 0.0), (60.0, 0.0)), *(("L", (float(x), -10.0), (float(x), 10.0)) for x in (10, 20, 30, 40))])
    win.set_tool("trim")
    n = len(win._hist)
    drag(win, (5, 5), (45, 5))
    assert len(win._hist) == n + 1
    assert [round(max(c[1][1], c[2][1]), 6) for c in geo(win)[1:]] == [0, 0, 0, 0]
    win.undo()
    assert max(c[2][1] for c in geo(win)[1:]) == 10


def test_phim_tat_va_menu(win):
    put(win, sk.rectangle((0, 0), (30, 20)))
    for k, tool in (("C", "circle"), ("L", "line"), ("D", "dim"), ("T", "trim"), ("O", "offset"), ("R", "rect"), ("E", "extend"), ("A", "arc")):
        key(win, getattr(Q, "Key_" + k), k.lower())
        assert win.tool == tool
    win.set_tool("select")
    menu = win.sketch_menu(px(win, (15, 0)))
    assert win.chosen == {0} and "t_dim" in menu and "sk_mirror" in menu
    win._drop_pick()
    assert "t_line" in win.sketch_menu(px(win, (15, 10)))
    for keys in (menu, win.sketch_menu(None)):
        assert all(k is None or k in win.acts for k in keys)
    win.chosen = {0}
    key(win, Q.Key_X, "x")
    assert win.sketch.curves[0][1]


# ------------------------------------------------------------------ Convert Entities
def _plate():
    items = (p3.Sketch("s1", "Sketch1", p3.Plane(p3.BASE["TOP"]),
                       tuple((c, False) for c in [*sk.rectangle((0, 0), (40, 30)), ("C", (15.0, 15.0), 6.0)])),
             p3.Feature("f1", "Extrude1", p3.EXTRUDE, sketch="s1", depth=10.0))
    return p3.build(items)


def test_convert_canh_song_song_dung_nghieng():
    body = _plate()
    every = range(len(body.view.edges))
    top = sc.convert(body.shape, every, p3.Frame((0, 0, 1), 10))
    assert sorted(c[0] for c in top) == ["C", "L", "L", "L", "L"]           # cạnh trên và dưới trùng nhau, cạnh đứng bỏ
    assert next(c for c in top if c[0] == "C") == ("C", (15.0, 15.0), 6.0)
    side = sc.convert(body.shape, every, p3.Frame((0, -1, 0), 0))           # lỗ nhìn ngang: 2 đường
    assert all(c[0] == "L" for c in side) and ("L", (9.0, 10.0), (21.0, 10.0)) in [("L", *sorted(c[1:])) for c in side]
    f = p3.Frame((0, 1, 1), 0)                                              # mặt nghiêng 45°: đường tròn thành elip
    ring = [k for k in every if len(body.view.edges[k][0]) > 2]
    got = sc.convert(body.shape, ring[:1], f)
    lo, hi = sk.bbox(got)
    assert hi - lo == pytest.approx((12, 12 * math.sqrt(0.5)), abs=0.02)
    c = (lo + hi) / 2
    q = np.vstack([sk.points(x) for x in got]) - c
    assert np.abs(np.hypot(q[:, 0] / 6, q[:, 1] / (6 * math.sqrt(0.5))) - 1).max() < 0.003
    assert len(p3.profile(tuple((x, False) for x in got)).regions) == 1     # nối kín


def test_convert_bang_chuot(win):
    win.cancel_sketch()
    body = _plate()
    for x in (body.sketches["s1"][0], p3.Feature("f1", "Extrude1", p3.EXTRUDE, sketch="s1", depth=10.0)):
        win.part.put(x)
    win.rebuild()
    top = next(k for k, pl in enumerate(win.view.view.planes) if pl and pl[0][2] > 0.9)
    win.sel = [("face", top)]
    win.start_sketch()
    win.start_op("convert")
    move(win, 30, 20)
    assert len(win.live) == 5
    click(win, 30, 20)                                      # bấm vào mặt: lấy cả viền và lỗ
    assert sorted(c[0] for c in geo(win)) == ["C", "L", "L", "L", "L"] and win.panel.state == "full"
    click(win, 30, 20)
    assert len(geo(win)) == 5                               # bấm lần nữa không ra nét trùng


# ------------------------------------------------------------------ công cụ vẽ và sửa nét
def regions(w):
    prof = p3.profile(w.sketch.curves)
    assert not prof.open
    return prof.regions


@pytest.mark.parametrize("tool, pts, area", [
    ("rect_center", [(0, 0), (30, 20)], 60 * 40),
    ("rect3", [(0, 0), (30, 30), (20, 40)], 600),
    ("circle3", [(10, 0), (0, 10), (-10, 0)], math.pi * 100),
    ("slot", [(0, 0), (40, 0), (40, 6)], 480 + math.pi * 36),
    ("slot_arc", [(0, 0), (30, 0), (0, 30), (0, 35)], math.pi / 4 * (35 ** 2 - 25 ** 2) + math.pi * 25),
    ("polygon", [(0, 0), (20, 0)], 6 * math.sqrt(3) / 4 * 400),
])
def test_cong_cu_ve_ra_vung_kin(win, tool, pts, area):
    win.set_tool(tool)
    win.view.look(win.frame, ((-50, -50), (50, 50)))
    for p in pts:
        move(win, *p)
        click(win, *p)
    assert not win.pts and sum(r.poly.area for r in regions(win)) == pytest.approx(area, rel=0.02)
    assert np.allclose([st for c, s in zip(win.geo, sr.solve(win.geo, win.sketch.rules)) for st in np.subtract(sk.points(c), sk.points(s)).ravel()], 0,
                       atol=1e-5)                           # quan hệ tự gắn không làm hình xê dịch


def test_chu_nhat_theo_tam_luon_can_quanh_goc(win):
    win.set_tool("rect_center")
    click(win, 0.1, 0.1)
    win._typed([None, None], [80.0, 50.0])
    k = next(k for k in dims(win) if win.sketch.rules[k].value == 80)
    win.set_dim(k, win.sketch.rules[k], 120)
    lo, hi = sk.bbox([c for c, aux in win.sketch.curves if not aux])
    assert lo.tolist() == pytest.approx([-60, -25]) and hi.tolist() == pytest.approx([60, 25]) and win.panel.state == "full"


def test_da_giac_do_theo_2_canh(win):
    win.set_tool("polygon")
    assert win.panel.options.rowCount() == 2                # số cạnh, cách đo nằm ở bảng trái
    win.panel.options.itemAt(1, QtWidgets.QFormLayout.SpanningRole).widget().setChecked(True)
    assert win.opt.flats and win.opt.sides == 6
    click(win, 0.1, 0.1)
    win._typed([None, None], [17.0, 90.0])                  # đai ốc M10: 17 mm giữa 2 cạnh
    ys = [p[1] for c, aux in win.sketch.curves if not aux for p in sk.ends(c)]
    assert max(ys) - min(ys) == pytest.approx(17)
    win.opt.flats = False


def test_cung_noi_tiep(win):
    win.set_tool("line")
    click(win, 0, 0)
    click(win, 30, 0)
    move(win, 45, 5)
    move(win, 30, 0)                                        # về lại điểm cuối rồi kéo ra: cung tiếp tuyến
    move(win, 40, 10)
    assert win.bend and win.live[0][0] == "A"
    click(win, 40, 10)
    assert not win.bend and geo(win)[1][0] == "A" and "TAN" in kinds(win)
    key(win, Q.Key_A, "a")
    assert win.bend
    win.set_tool("arc_center")
    click(win, 0, 40)
    click(win, 10, 40)
    win._typed([None, None], [90.0, None])
    assert geo(win)[2][2] == pytest.approx(10, abs=0.1) and geo(win)[2][4] == pytest.approx(math.pi / 2)


@pytest.mark.parametrize("way", [1, -1])
def test_cung_re_qua_180_do(win, way):
    win.view.look(win.frame, ((-50, -50), (50, 50)))
    for tool in ("arc_center", "slot_arc"):
        win.set_curves([], rules=())
        win.set_tool(tool)
        click(win, 0, 0)
        click(win, 30, 0)
        for a in range(0, 271, 15):                         # rê vòng quanh tâm 270°
            move(win, *sk.polar((0, 0), 30, math.radians(a * way)))
        assert win._numbers(win.at) == [pytest.approx(270, abs=0.5)]
        click(win, *sk.polar((0, 0), 30, math.radians(270 * way)))
        if tool == "slot_arc":
            click(win, 0, -35 * way)
            big = max(geo(win), key=lambda c: c[2])
            assert big[2] == pytest.approx(35, abs=0.2) and big[4] == pytest.approx(1.5 * math.pi, abs=0.02)
        else:
            assert geo(win)[0][4] == pytest.approx(1.5 * math.pi, abs=0.01)


def test_nhap_file_chi_gan_dong_tam(win, tmp_path):
    import ezdxf
    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True)
    for r in (3, 5.5):
        m.add_circle((20, 20), r)
    m.add_circle((45, 20), 4)
    doc.saveas(tmp_path / "a.dxf")
    win.import_file(str(tmp_path / "a.dxf"))
    was = win.geo
    assert kinds(win) == ["CONC"] and sk.bbox(was)[0].tolist() == [0, 0]
    ring = [i for i, c in enumerate(was) if c[0] == "C" and c[1] == (20, 20)]
    win.set_tool("select")
    win.chosen = {ring[0]}
    win._edited(("C", (25.0, 22.0), was[ring[0]][2]))
    assert [win.geo[i][1] for i in ring] == [(25, 22)] * 2 and [c for i, c in enumerate(win.geo) if i not in ring] == \
        [c for i, c in enumerate(was) if i not in ring]


def test_bo_vat_goc_giu_kich_thuoc(win):
    rect(win)
    win.opt.radius, win.opt.chamfer = 8.0, 5.0
    win.set_tool("fillet")
    move(win, 100, 60)
    assert win.live
    click(win, 100, 60)
    click(win, 0, 0)                                        # góc nằm ở gốc
    win.set_tool("chamfer")
    click(win, 100, 0)
    assert regions(win)[0].poly.area == pytest.approx(6000 - 2 * 64 * (1 - math.pi / 4) - 12.5, rel=1e-3)
    assert size(win) == (100, 60) and win.panel.state == "full"
    k = next(k for k in dims(win) if win.sketch.rules[k].value == 100)
    win.set_dim(k, win.sketch.rules[k], 130)
    assert size(win) == (130, 60) and [c[2] for c in geo(win) if c[0] == "A"] == pytest.approx([8, 8])


def test_offset(win):
    put(win, sk.rectangle((0, 0), (40, 30)))
    win.set_tool("offset")
    click(win, 20, 0)
    assert len(win.chosen) == 4                             # cả chuỗi
    move(win, 20, 6)
    assert len(win.live) == 4
    key(win, Q.Key_5, "5")
    key(win, Q.Key_Return, to=win.entry.edits[0])
    assert len(geo(win)) == 8 and [sorted(np.ptp(np.array([p for c in geo(win)[4:] for p in sk.ends(c)]), axis=0))] == [[20, 30]]


def test_extend(win):
    put(win, [("L", (0.0, 0.0), (20.0, 0.0)), ("L", (40.0, -10.0), (40.0, 10.0))])
    win.set_tool("extend")
    move(win, 17, 0)
    assert win.live
    click(win, 17, 0)
    assert geo(win)[0][2] == pytest.approx((40, 0))


def test_mirror_giu_doi_xung(win):
    win.set_curves([(("L", (0.0, -20.0), (0.0, 20.0)), True), (("C", (20.0, 5.0), 4.0), False)])
    win.set_tool("select")
    win.normal_to()
    win.chosen = {0, 1}
    win.start_op("mirror")
    assert geo(win)[2] == ("C", pytest.approx((-20, 5)), 4.0) and win.tool == "select"
    win.chosen = {1}
    win._edited(("C", (25.0, 9.0), 4.0))
    assert geo(win)[2][1] == pytest.approx((-25, 9))        # sửa 1 bên thì bên kia đổi theo
    win.undo()
    win.undo()
    assert len(geo(win)) == 2


def test_pattern_move_copy_rotate_scale(win):
    put(win, [("C", (10.0, 0.0), 2.0)])
    win.chosen = {0}
    win.opt.dx, win.opt.nx, win.opt.dy, win.opt.ny = 10.0, 3, 8.0, 2
    win.start_op("linear")
    assert len(win.live) == 5
    key(win, Q.Key_Return)
    assert len(geo(win)) == 6 and {c[1] for c in geo(win)} == {(float(x), float(y)) for x in (10, 20, 30) for y in (0, 8)}
    put(win, [("C", (10.0, 0.0), 2.0)])
    win._drop_pick()
    win.start_op("circular")                                # chưa chọn gì: hỏi chọn nét trước
    assert not win.ready
    click(win, 12, 0)
    key(win, Q.Key_Return)
    assert win.ready
    key(win, Q.Key_Return)
    assert len(geo(win)) == 4 and sum(np.array([c[1] for c in geo(win)])).tolist() == pytest.approx([0, 0], abs=1e-6)
    put(win, sk.rectangle((0, 0), (10, 10)))
    win.chosen = {0, 1, 2, 3}
    win.start_op("move")
    click(win, 0, 0)
    move(win, 12, 3)
    assert win.live
    win._typed([None, None], [15.0, 5.0])
    assert sk.bbox(geo(win))[0].tolist() == [15, 5] and win.tool == "select" and len(win.chosen) == 4
    win.start_op("rotate")
    click(win, 15, 5)
    win._typed([None, None], [90.0, None])
    assert np.allclose(sk.bbox(geo(win)), ((5, 5), (15, 15)))
    win.start_op("scale")
    click(win, 5, 5)
    win._typed([None, None], [2.0, None])
    assert np.allclose(sk.bbox(geo(win)), ((5, 5), (25, 25)))
    win.start_op("copy")
    click(win, 5, 5)
    click(win, 40, 5)
    click(win, 5, 40)
    assert len(geo(win)) == 12 and win.tool == "copy"


def test_luu_mo_lai_va_dun_khoi(win, tmp_path):
    rect(win)
    win.set_tool("line")
    click(win, 20, 30)                                      # đang vẽ dở mà bấm Xong: nét dở bị bỏ
    rules = win.sketch.rules
    win.finish_sketch()
    assert win.mode == "idle" and not win.view.overlay.layers.keys() & {"sk_rules", "sk_live"}
    fn = str(tmp_path / "a.jpart")
    win.part.save(fn)
    s = p3.Part.load(fn).items[0]
    assert s.rules == rules
    win.edit_item(win.part.items[0].id)
    k = next(k for k in dims(win) if win.sketch.rules[k].value == 60)
    win.panel.set_rules([(k, win.sketch.rules[k], 60.0)], k, [])
    win._panel_dim(k, 45.0)                                 # sửa số ở bảng trái
    assert size(win) == (100, 45)
    win.start_feature(p3.EXTRUDE)
    win.panel.depth.setValue(5)
    win.finish_feature()
    assert win.body.box == ((0, 0, 0), (100, 45, 5))


def test_so_sai_giu_nguyen_hinh(win):
    rect(win)
    k = dims(win)[0]
    before = win.sketch
    win.edit_dim(k)
    number(win, 0)
    assert win.sketch is before and win.msg.text()
    win.edit_dim(k)
    win.number.reject()
    assert win.sketch is before
    win.set_tool("select")
    win.chosen = {0}
    assert not win.add_relation("V") and win.sketch is before         # đang ngang mà bắt dọc: từ chối


def test_esc_enter_chuot_phai_lui_tung_nac(win):
    win.set_tool("line")
    click(win, 0, 0)
    move(win, 20, 5)
    key(win, Q.Key_7, "7")
    key(win, Q.Key_Escape, to=win.entry.edits[0])
    assert win.entry is None and win.pts                    # chỉ bỏ số đang gõ
    click(win, 20, 5)
    assert win.sketch_right(px(win, (0, 0))) and not win.pts and win.tool == "line"
    assert not win.sketch_right(px(win, (0, 0)))            # không còn gì dở: để cửa sổ hiện menu
    win.undo()
    assert not geo(win)


def test_dich_du_tieng_trung():
    from jig2d3d import i18n
    from jig2d3d.ui.design3d_dim import NAMES
    from jig2d3d.ui.design3d_sketch import SKETCH_BAR, SKETCH_CMDS
    from jig2d3d.ui.design3d_sketch_panel import HINTS, OPTIONS, PICK, STATUS
    said = {x for c in SKETCH_CMDS for x in (c.text, c.tip)} | {*HINTS.values(), PICK, *NAMES.values()}
    said |= {o[1] for v in OPTIONS.values() for o in v} | {t for t, _ in STATUS.values()}
    assert not {s for s in said if s and s not in i18n.ZH}
    flat = [k for part in SKETCH_BAR for k in (part if isinstance(part, tuple) else (part,)) if k]
    assert sorted(flat) == sorted(c.key for c in SKETCH_CMDS if c.key != "sk_delete")
