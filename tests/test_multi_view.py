"""Bộ hình chiếu: hình chiếu bằng ở giữa, 4 hình bên nhìn từ đúng phía, 4 hình trục đo ở góc."""
import os

import ezdxf
import numpy as np
import pytest

from jig2d3d.core import multi_view as mv
from jig2d3d.core.model import JigModel
from jig2d3d.core.step import save_step
from jig2d3d.core.step_part import _curve_points, orientation_code, read_step_shape


@pytest.fixture
def step_file(tmp_path):
    """Tấm 60×40×10 đặt lệch gốc, có trụ Ø4 cao 5 nhô khỏi mặt TRÊN ở góc phải-trên, và 1 lỗ tịt Ø6 sâu 4 ở mặt phải."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    box = BRepPrimAPI_MakeBox(gp_Pnt(100, 200, 30), 60, 40, 10).Shape()
    pin = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(150, 230, 35), gp_Dir(0, 0, 1)), 2, 10).Shape()
    hole = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(160, 210, 35), gp_Dir(-1, 0, 0)), 3, 4).Shape()
    path = str(tmp_path / "TAM-01.step")
    save_step(path, BRepAlgoAPI_Cut(BRepAlgoAPI_Fuse(box, pin).Shape(), hole).Shape(), "TAM-01")
    return path


def _views(path):
    """hình -> (nét thấy, nét khuất) đọc lại từ DXF: danh sách (loại, điểm trên bản vẽ hoặc (tâm, r))."""
    out = {}
    for ins in ezdxf.readfile(path).modelspace().query("INSERT"):
        key = next(v for v, d in mv.VIEWS.items() if ins.dxf.name.startswith(d[0]))
        pair = ([], [])
        for e in ins.virtual_entities():
            pts = {"LINE": lambda: [e.dxf.start, e.dxf.end], "CIRCLE": lambda: [e.dxf.center],
                   "ARC": lambda: [e.dxf.center], "LWPOLYLINE": lambda: list(e.vertices_in_wcs())}[e.dxftype()]()
            pair[e.dxf.layer == mv.HIDDEN_LAYER].append((e.dxftype(), np.array([(p[0], p[1]) for p in pts]), e))
        out[key] = pair
    return out


def _bounds(items):
    p = np.vstack([q for kind, q, _ in items if kind != "CIRCLE"])
    return (*p.min(axis=0), *p.max(axis=0))


def test_moi_hinh_nhin_dung_phia(tmp_path, step_file):
    out = str(tmp_path / "v.dxf")
    assert mv.export_views(step_file, out) == 9
    v = _views(out)
    assert set(v) == set(mv.VIEWS)
    assert np.allclose(_bounds(v["BANG"][0]), (0, 0, 60, 40), atol=0.01)
    circles = {k: [e for kind, _, e in seen if kind == "CIRCLE"] for k, (seen, _) in v.items()}
    assert [round(c.dxf.radius, 3) for c in circles["BANG"]] == [2.0]
    assert np.allclose(tuple(circles["BANG"][0].dxf.center), (50, 30, 0), atol=0.01)
    # lỗ ở mặt phải chỉ thấy ở hình bên phải, đúng độ cao Y = 10 của bản vẽ
    assert {k for k, c in circles.items() if any(np.isclose(t.dxf.radius, 3) for t in c)} == {"PHAI"}
    assert np.isclose(circles["PHAI"][0].dxf.center[1], 10, atol=0.01)

    # hình bên thẳng hàng với hình chiếu bằng, chốt (mặt trên) quay về phía hình chiếu bằng
    R, L, T, B = (_bounds(v[k][0]) for k in ("PHAI", "TRAI", "TREN", "DUOI"))
    assert R[0] > 60 and L[2] < 0 and T[1] > 40 and B[3] < 0
    for b in (R, L):
        assert np.allclose((b[1], b[3], b[2] - b[0]), (0, 40, 15), atol=0.01)
    for b in (T, B):
        assert np.allclose((b[0], b[2], b[3] - b[1]), (0, 60, 15), atol=0.01)
    def pin_side(key, axis, at):          # mép ngoài cùng về phía hình chiếu bằng chỉ dài bằng đường kính chốt
        pts = np.vstack([q for kind, q, _ in v[key][0] if kind == "LINE"])
        near = pts[np.isclose(pts[:, axis], at, atol=0.01)][:, 1 - axis]
        return round(float(near.min()), 2), round(float(near.max()), 2)
    assert pin_side("PHAI", 0, R[0]) == pin_side("TRAI", 0, L[2]) == (28, 32)
    assert pin_side("TREN", 1, T[1]) == pin_side("DUOI", 1, B[3]) == (48, 52)

    # trục đo ở đúng góc, không đè lên hình nào
    for key, (sx, sy) in {"TRUC_TT": (-1, 1), "TRUC_TP": (1, 1), "TRUC_DT": (-1, -1), "TRUC_DP": (1, -1)}.items():
        b = _bounds(v[key][0])
        assert (b[0] > 60 if sx > 0 else b[2] < 0) and (b[1] > 40 if sy > 0 else b[3] < 0)


def test_huong_nhin_la_he_truc_thuan():
    for view in mv.VIEWS:
        m = mv.view_matrix(view)
        assert np.allclose(m @ m.T, np.eye(3)) and np.isclose(np.linalg.det(m), 1)       # không bị soi gương
        if mv.is_iso(view):
            up = m @ (0, 0, 1)
            assert np.isclose(up[0], 0) and up[1] > 0 and up[2] > 0                       # Z đứng, nhìn từ trên


def test_bat_tat_hinh_va_net_khuat(tmp_path, step_file):
    out = str(tmp_path / "v.dxf")
    assert mv.export_views(step_file, out, views=("PHAI", "TRUC_TP")) == 3               # hình chiếu bằng luôn có
    v = _views(out)
    assert set(v) == {"BANG", "PHAI", "TRUC_TP"} and not any(h for _, h in v.values())

    mv.export_views(step_file, out, hidden=True)
    v = _views(out)
    assert all(h for k, (_, h) in v.items() if k in ("BANG", "TREN", "DUOI"))             # lỗ tịt nằm khuất
    assert not any(h for k, (_, h) in v.items() if k.startswith("TRUC"))
    assert any(kind == "CIRCLE" and np.isclose(e.dxf.radius, 3) for kind, _, e in v["TRAI"][1])
    doc = ezdxf.readfile(out)
    assert doc.layers.get(mv.HIDDEN_LAYER).dxf.linetype == mv.HIDDEN_LAYER


def test_chon_huong(tmp_path, step_file):
    """Z bản vẽ = X của file, X bản vẽ = Y của file: hình chiếu bằng là mặt phải của tấm."""
    out = str(tmp_path / "v.dxf")
    mv.export_views(step_file, out, orientation_code((0, 1, 0), (0, 0, 1)), views=())
    assert np.allclose(_bounds(_views(out)["BANG"][0]), (0, 0, 40, 15), atol=0.01)


def _drawing(tmp_path, *extra):
    doc = ezdxf.new("R2018", units=4)
    msp = doc.modelspace()
    for x0, y0, x1, y1, layer in ((10, 10, 70, 50, "PHOI 8"), (20, 20, 40, 40, "F3"), *extra):
        msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})
    path = str(tmp_path / "tam.dxf")
    doc.saveas(path)
    return path


def test_tu_ban_ve_dang_mo_va_chep_nguoc_lai(tmp_path):
    path = _drawing(tmp_path)
    step, out = str(tmp_path / "k.step"), str(tmp_path / "v.dxf")
    mv.model_to_step(JigModel(path), step)
    mv.export_views(step, out, hidden=True, name="tam")
    b = _views(out)["BANG"][0]
    assert np.allclose(_bounds(b), (0, 0, 60, 40), atol=0.01)
    assert any(np.allclose(q.min(axis=0), (10, 10), atol=0.01) for _, q, _ in b)          # hốc F3

    # chép cả bộ hình chiếu vào bản vẽ gia công: đọc lại y như cũ
    from ezdxf.addons import Importer
    before = JigModel(path)
    doc = ezdxf.readfile(path)
    imp = Importer(ezdxf.readfile(out), doc)
    imp.import_modelspace()
    imp.finalize()
    doc.saveas(path)
    after = JigModel(path)
    assert after.plate.equals(before.plate) and set(after.shapes) == set(before.shapes)
    assert [i.message for i in after.issues] == [i.message for i in before.issues]


def test_ban_ve_co_dao_v(tmp_path):
    """Dao vát V không có trong STEP chính xác: phải dựng từ lưới để hình chiếu vẫn thấy rãnh V."""
    model = JigModel(_drawing(tmp_path, (50, 20, 60, 40, "V90 sâu 1.0")))
    assert model.layers_of("VTOOL")
    step = str(tmp_path / "k.step")
    mv.model_to_step(model, step)
    seen, _ = mv.view_curves(read_step_shape(step), "BANG")
    pts = np.vstack([_curve_points(c) for c in seen])
    assert np.allclose(np.ptp(pts, axis=0), (60, 40), atol=0.05)
    right = pts[(pts[:, 0] - pts[:, 0].min() > 35) & (pts[:, 0].max() - pts[:, 0] > 5)]
    inside = right[(right[:, 1] - pts[:, 1].min() > 5) & (pts[:, 1].max() - right[:, 1] > 5)]
    assert len(inside)                                   # có nét của rãnh V quanh ô 10×20


def test_hop_thoai(tmp_path, step_file, monkeypatch):
    """Bấm Z rồi X; tắt bớt hình; huỷ chỗ lưu thì chưa ghi gì, hộp thoại vẫn mở; bấm xuất lại thì ghi đúng hình đang bật."""
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from jig2d3d.ui import orient_dialog, views_dialog
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    class Plotter:
        def __init__(self):
            self.interactor = QtWidgets.QWidget()

        def add_mesh(self, *a, **k):
            return object()

        def __getattr__(self, name):
            return lambda *a, **k: None

    Plotter.camera = property(lambda self: self)
    monkeypatch.setattr(orient_dialog, "make_plotter", lambda *a: (Plotter(), None))
    monkeypatch.setattr(orient_dialog, "make_view_bar", lambda *a, **k: QtWidgets.QWidget())
    dlg = views_dialog.ViewsDialog(None, step_file)

    def pick(n):
        dlg.pick_cell(int(np.flatnonzero(dlg.planar & (dlg.normals @ np.array(n, float) > 0.99))[0]))
    assert not dlg.ok.isEnabled()
    pick((0, 0, 1))
    pick((0, 0, -1))                                    # song song với Z: không nhận
    assert not dlg.done_choosing and dlg.err_lb.text()
    pick((0, 1, 0))
    assert np.allclose(dlg.x, (0, 1, 0)) and np.allclose(np.cross(dlg.x, dlg.y), (0, 0, 1))
    assert set(dlg.preview.segments) == set(mv.VIEWS)
    dlg.flip_z()
    assert np.allclose(np.cross(dlg.x, dlg.y), (0, 0, -1)) and np.allclose(dlg.x, (0, 1, 0))
    dlg.flip_z()
    dlg.flip_x()
    assert np.allclose(np.cross(dlg.x, dlg.y), (0, 0, 1)) and np.allclose(dlg.x, (0, -1, 0))

    dlg.set_all(False)
    assert set(dlg.preview.segments) == {"BANG"}
    dlg.toggles["DUOI"].setChecked(True)
    dlg.rb_hidden.setChecked(True)
    assert set(dlg.preview.segments) == {"BANG", "DUOI"} and len(dlg.preview.segments["DUOI"][1])
    dlg.rb_seen.setChecked(True)
    assert not len(dlg.preview.segments["DUOI"][1])
    dlg.resize(1200, 750)
    dlg.preview.grab()

    out = str(tmp_path / "ra.dxf")
    answers = ["", out]
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (answers.pop(0), ""))
    dlg.accept()
    assert not os.path.exists(out) and dlg.result() == 0
    dlg.accept()
    assert set(_views(out)) == {"BANG", "DUOI"} and dlg.count == 2 and dlg.code
    app.processEvents()
