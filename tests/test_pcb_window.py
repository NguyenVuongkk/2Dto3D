"""Cửa sổ Jig từ PCB: nạp file, nhập kích thước, tính lại ở luồng nền, chặn xuất khi còn lỗi đỏ, xuất DXF, bản dịch."""
import ast
import os
import sys
import time

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
from PySide6 import QtCore  # noqa: E402

sys.path.insert(0, os.path.dirname(__file__))
import pcb_samples as ps  # noqa: E402

from jig2d3d import i18n  # noqa: E402
from jig2d3d.core import pcb_jig as pj  # noqa: E402
from jig2d3d.core import pcb_store as st  # noqa: E402
from jig2d3d.core.model import JigModel  # noqa: E402
from jig2d3d.ui import pcb_sizes, pcb_window  # noqa: E402
from jig2d3d.ui.pcb_sizes import C_HIGH, C_LONG  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def said(monkeypatch):
    """Câu trong hộp báo (không mở hộp thật)."""
    out = []
    for n in ("warning", "information", "critical"):
        monkeypatch.setattr(QtWidgets.QMessageBox, n, staticmethod(lambda *a: out.append(a[2])))
    return out


@pytest.fixture
def win(app, said, tmp_path):
    w = pcb_window.PcbWindow(None, QtCore.QSettings(str(tmp_path / "s.ini"), QtCore.QSettings.IniFormat))
    w.show()
    yield w
    w.close()
    w.deleteLater()


def settle(w, timeout=60):
    end = time.time() + timeout
    while w.work is not None or w.timer.isActive():
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 20)
        assert time.time() < end, "tính mãi không xong"
    QtWidgets.QApplication.processEvents()


def load(w, path):
    w.load([path])
    settle(w)


def kind(w, k):
    w.kind.setCurrentIndex(w.kind.findData(k))
    settle(w)


def texts(w):
    return " | ".join(w.issues.item(i).text() for i in range(w.issues.count()))


def test_starts_empty_and_locked(win):
    settle(win)
    assert not win.b_dxf.isEnabled() and not win.b_3d.isEnabled() and not win.files.isVisible() and "Chọn file" in win.lbl_state.text()
    assert win.low_ok.isHidden() and win.lost_row.isHidden()


def test_odb_to_dxf(win, tmp_path, said):
    """ODB++ đủ chiều cao: nạp xong là xuất được ngay, không phải gõ gì."""
    load(win, ps.write_odb(tmp_path / "don", "tgz"))
    assert win.step.count() == 2 and "4 bo" in win.step.currentText() and "BOT" in win.down.itemText(0)
    assert win.b_dxf.isEnabled() and win.params().length == 125 and "F5" in win.lbl_sum.text()
    got = []
    win.saved.connect(got.append)
    path = str(tmp_path / "x.dxf")
    assert win.save_to(path, True) and got == [path] and win.isHidden() and said == []
    assert {"PHOI 10", "F5", "F5.3", "THR"} <= set(JigModel(path).layers)
    win.step.setCurrentIndex(win.step.findData("pcb"))                  # chuyển sang bo đơn: cỡ phôi gợi ý theo bo đơn
    settle(win)
    assert win.result.board.boards == 1 and win.params().length == 70


def test_heights_are_typed_once(win, tmp_path, said):
    """Gerber + BOM + pick and place: thiếu chiều cao thì khoá nút xuất; gõ xong thì mở, lần sau khỏi gõ lại."""
    path = ps.write_gerber(tmp_path / "g")
    load(win, path)
    t = win.sizes.table
    assert t.rowCount() == 3 and "3 mã chưa có chiều cao" in texts(win) and not win.b_dxf.isEnabled() and not win.low_ok.isHidden()
    row = {r.key: n for n, r in enumerate(win.sizes.rows)}
    t.item(row["SWPA5040"], C_HIGH).setText("4,8")                      # dấu phẩy cũng được
    settle(win)
    assert [r.key for r in win.sizes.rows] == list(row)                 # đang nhập thì dòng không nhảy chỗ
    t.item(row["CL21A106"], C_HIGH).setText("cao")
    assert said and "không phải là số" in said.pop() and t.item(row["CL21A106"], C_HIGH).text() == ""
    t.item(row["CL21A106"], C_HIGH).setText("135")
    assert "không hợp lý" in said.pop()
    win.sizes.select_keys({"cl21a106", "rc0603-10k"})
    win.sizes.fill.setText("1.35")
    win.sizes.fill_selected()
    settle(win)
    assert win.b_dxf.isEnabled() and [k.depth for k in win.result.jig.pockets] == [5, 5.3]
    win.sizes.select_keys({"rc0603-10k"})                               # bấm vào 1 dòng thì chỉ còn dòng đó được chọn
    t.item(row["RC0603-10K"], C_HIGH).setText("0.55")
    settle(win)
    assert {s.code: s.high for s in st.load().values()} == {"SWPA5040": 4.8, "CL21A106": 1.35, "RC0603-10K": 0.55}
    win.sizes.select_keys(set())
    t.item(row["SWPA5040"], C_LONG).setText("5")
    t.item(row["RC0603-10K"], C_HIGH).setText("")                       # xoá ô = bỏ số đó khỏi kho
    settle(win)
    assert st.load()["swpa5040"].long == 5 and "rc0603-10k" not in st.load() and not win.b_dxf.isEnabled()
    load(win, path)                                                     # đơn sau: kho còn nhớ
    assert "1 mã chưa có chiều cao" in texts(win) and win.sizes.rows[0].key == "RC0603-10K"


def test_low_parts_can_be_confirmed_for_print_jigs(win, tmp_path):
    load(win, ps.write_gerber(tmp_path / "g"))
    win.low_ok.setChecked(True)
    settle(win)
    assert win.b_dxf.isEnabled()
    kind(win, pj.CARRIER)                                               # jig SMT cần số thật, không nhận lời xác nhận này
    assert win.low_ok.isHidden() and not win.b_dxf.isEnabled() and "độ dày PCB" in texts(win)


def test_package_heights_need_a_click(win, tmp_path):
    st.save([st.Size("C0805", high=0.85), st.Size("RC0603-10K", high=0.55), st.Size("SWPA5040", high=4.8)])
    load(win, ps.write_gerber(tmp_path / "g"))
    assert "theo loại vỏ" in texts(win)
    win.sizes.select_keys({"cl21a106"})
    win.sizes.confirm_selected()
    settle(win)
    assert "theo loại vỏ" not in texts(win) and st.load()["cl21a106"].high == 0.85


def test_missing_part_needs_a_height_on_smt_jigs(win, tmp_path):
    for code, h in ps.HEIGHTS.items():
        st.save([st.Size(code, high=h)])
    load(win, ps.write_gerber(tmp_path / "g", skip=("L1",)))
    assert "SÓT" in texts(win) and win.b_dxf.isEnabled() and not win.lost_row.isHidden()
    kind(win, pj.CARRIER)
    win.f["pcb"].setValue(1.6)
    win.f["thick"].setValue(12)
    settle(win)
    assert not win.b_dxf.isEnabled()
    win.lost_height.setValue(4.8)
    settle(win)
    assert win.b_dxf.isEnabled() and max(k.depth for k in win.result.jig.pockets) == pytest.approx(6.8)
    item = next(win.issues.item(i) for i in range(win.issues.count()) if "không rõ linh kiện" in win.issues.item(i).text())
    win.issues.setCurrentItem(item)
    assert len(win.view._marks) == 2                                    # tô vùng + khoanh vòng


def test_settings_are_remembered_per_jig_kind(win, tmp_path):
    load(win, ps.write_odb(tmp_path / "don"))
    win.f["gap"].setValue(2.5)
    kind(win, pj.CORNER)
    assert win.f["gap"].value() == 2 and not win.f["stop_len"].isHidden() and win.f["depth"].isHidden()
    win.f["pcb"].setValue(1.0)
    kind(win, pj.PRINT)
    assert win.f["gap"].value() == 2.5 and win.f["stop_len"].isHidden() and not win.f["depth"].isHidden()
    kind(win, pj.CORNER)
    assert win.f["pcb"].value() == 1.0                                  # cùng 1 đơn thì giữ độ dày PCB
    load(win, ps.write_odb(tmp_path / "don2"))
    assert win.f["pcb"].value() == 0 and "độ dày PCB" in texts(win)     # đơn mới phải nhập lại


def test_own_plate_size_is_kept_until_reset(win, tmp_path):
    load(win, ps.write_odb(tmp_path / "don"))
    win.f["length"].setValue(180)
    settle(win)
    assert win.result.jig.params.length == 180
    win.suggest()
    settle(win)
    assert win.result.jig.params.length == 125


def test_wrong_file_type_can_be_corrected(win, tmp_path):
    load(win, ps.write_gerber(tmp_path / "g"))
    n = next(i for i, f in enumerate(win.job.files) if f.kind == "outline")
    combo = win.files.cellWidget(n, 1)
    combo.setCurrentIndex(combo.findData(""))
    settle(win)
    assert "viền panel" in texts(win) and win.result is None and not win.b_dxf.isEnabled() and win.sizes.table.rowCount() == 0
    combo.setCurrentIndex(combo.findData("outline"))
    settle(win)
    assert win.result is not None and win.sizes.table.rowCount() == 3


def test_manual_layout(win, tmp_path):
    load(win, ps.write_gerber(tmp_path / "g", shift=(500, 500), gtp=None, gbp=None))
    assert "bằng tay" in texts(win) and not win.by_hand.isHidden()
    win.by_hand.setChecked(True)
    for n, v in (("dx", ps.X0 - 500), ("dy", ps.Y0 - 500), ("nx", 2), ("ny", 2), ("px", ps.DX), ("py", ps.DY)):
        win.h[n].setValue(v)
    settle(win)
    assert win.result.board.boards == 4 and "ngoài viền" not in texts(win)


def test_bad_file_keeps_the_current_job(win, tmp_path, said):
    load(win, ps.write_odb(tmp_path / "don"))
    (tmp_path / "ghi.docx").write_bytes(b"abc")
    win.load([str(tmp_path / "ghi.docx")])
    assert "Không nhận ra file nào" in said.pop() and win.job.name == "don" and win.b_dxf.isEnabled()


def test_changes_while_computing_are_not_lost(win, tmp_path):
    """Đổi số liên tiếp lúc đang tính: kết quả cuối phải theo số sau cùng, và chưa khớp thì nút xuất phải khoá."""
    load(win, ps.write_odb(tmp_path / "don"))
    for v in (2.0, 2.5, 3.5, 4.0):
        win.f["gap"].setValue(v)
        win.refresh()
        assert not win.b_dxf.isEnabled()
    settle(win)
    assert win.result.jig.params.gap == 4.0 and win.b_dxf.isEnabled()


def test_view_answers_the_mouse(win, tmp_path):
    load(win, ps.write_odb(tmp_path / "don"))
    c = next(c for _, _, c in win.result.jig.items if c.ref == "L1")
    got = win.view.item_at(QtCore.QPointF(c.x, c.y))
    assert got[2] is c and "SWPA5040" in win.view.describe(got) and win.view.item_at(QtCore.QPointF(1, 1)) is None
    win.view.picked.emit(st.norm(c.key))
    assert win.sizes.selected_keys() == {"swpa5040"} and win.view._chosen is not None


def test_close_while_computing(app, said, tmp_path):
    w = pcb_window.PcbWindow(None, QtCore.QSettings(str(tmp_path / "s.ini"), QtCore.QSettings.IniFormat))
    gone = []
    w.closed.connect(lambda: gone.append(1))
    w.load([ps.write_odb(tmp_path / "don")])
    assert w.work is not None
    w.close()
    assert gone and w.work is None
    import gc
    assert gc.isenabled()
    w.deleteLater()


def test_all_texts_have_chinese():
    """Mọi chữ tr("…") của phần Jig từ PCB, kể cả chữ dịch qua biến, đều có bản dịch."""
    core, ui = os.path.dirname(pj.__file__), os.path.dirname(pcb_window.__file__)
    files = [os.path.join(d, f) for d in (core, ui) for f in os.listdir(d) if f.startswith("pcb_") and f.endswith(".py")]
    found = [*pcb_window.TEXTS, *pcb_sizes.HEAD, "Jig từ PCB"]
    for f in files:
        with open(f, encoding="utf-8") as h:
            found += [n.args[0].value for n in ast.walk(ast.parse(h.read())) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "tr"
                      and n.args and isinstance(n.args[0], ast.Constant)]
    assert len(found) > 150 and [t for t in found if t not in i18n.ZH] == []


def test_window_in_chinese(app, said, tmp_path):
    i18n.set_lang("zh")
    try:
        w = pcb_window.PcbWindow(None, QtCore.QSettings(str(tmp_path / "s.ini"), QtCore.QSettings.IniFormat))
        load(w, ps.write_gerber(tmp_path / "g", skip=("L1",)))
        import re
        seen = " ".join([texts(w), w.lbl_state.text(), w.lbl_sum.text(), w.sizes.title.text(), *(w.kind.itemText(i) for i in range(3))])
        assert not re.search(r"[ăâđêôơưàáảãạèéẻẽẹìíỉĩịòóỏõọùúủũụỳýỷỹỵấầẩẫậắằẳẵặếềểễệốồổỗộớờởỡợứừửữự]", seen), seen
        w.close()
        w.deleteLater()
    finally:
        i18n.set_lang("vi")
