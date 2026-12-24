"""Máy Windows tiếng Trung (gbk) chạy bằng pythonw: in vết lỗi có chữ Việt không được làm treo phần mềm."""
import io
import logging
import os
import sys
from contextlib import contextmanager

from PySide6 import QtCore, QtWidgets

from helpers_do_ben import Khoa, app, dung_bo, dung_don, vong  # noqa: F401


@contextmanager
def gbk():
    """Đúng tình trạng máy người dùng: pythonw để stdout / stderr = None rồi main.py gán lại lúc khởi động.
    (Đặt trong thân test: pytest gán lại sys.stdout giữa các giai đoạn nên không làm bằng fixture được.)"""
    import jig2d3d.main as M
    old = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = None
    if hasattr(M, "safe_streams"):
        M.safe_streams()
    else:                                   # bản cũ: open(os.devnull, "w") theo bảng mã của máy
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="gbk")
    try:
        yield
    finally:
        sys.stdout, sys.stderr = old


def test_luong_nen_loi_chu_viet_van_bao_xong(app):
    from jig2d3d.ui.main_window import _Job

    def loi():
        raise ValueError("Không đọc được phôi")
    got = []
    j = _Job(loi)
    j.done.connect(lambda ok, v: got.append((ok, v)))
    with gbk():
        j.start()
        vong(app, lambda: got, 5)
        j.wait()
    assert got == [(False, "Không đọc được phôi")]          # trước đây: không bao giờ phát -> hộp chờ treo mãi


def test_xuat_step_de_len_file_dang_mo(app, tmp_path, monkeypatch):
    from jig2d3d.ui.main_window import MainWindow
    out = tmp_path / "mau.step"
    out.write_text("CU")
    msgs = []
    for k in ("information", "warning", "critical"):
        monkeypatch.setattr(QtWidgets.QMessageBox, k, staticmethod(lambda *a, **kw: msgs.append(a[2])))
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **kw: (str(out), "")))
    w = MainWindow()
    monkeypatch.setattr(w, "show_name_check", lambda *a, **k: None)
    w.open_file(dung_don(tmp_path / "mau.dxf"))
    with gbk(), Khoa(out):
        w.export_step()
        vong(app, lambda: w._step_job is None, 20)
        treo = w._step_job is not None
    if treo:                                # dọn để test sau không kẹt
        w._step_job[1].close()
        w._step_job = None
    w.close()
    assert not treo and msgs and "STEP" in msgs[0]
    assert out.read_text() == "CU"


def test_cap_nhat_khi_dxf_vua_doi_ten(app, tmp_path, monkeypatch):
    """Lỗi có thật trong nhật ký ngày 22/12: bấm Cập nhật khi DXF đã đổi tên -> cửa sổ xem trước biến mất, không báo."""
    from jig2d3d.ui import batch_dialog as bd
    from jig2d3d.ui.main_window import MainWindow
    fn = dung_bo(tmp_path / "bo.dxf", 3)
    opened = []

    def fake_exec(self):
        opened.append(self)
        if len(opened) == 1:
            os.rename(fn, tmp_path / "bo-V2.dxf")
            return self.RELOAD
        texts = [x.text() for x in self.findChildren(QtWidgets.QLabel)]
        opened.append(any("Không nạp lại được" in t for t in texts))
        return 0
    monkeypatch.setattr(bd.BatchDialog, "exec", fake_exec)
    for k in ("warning", "critical"):
        monkeypatch.setattr(QtWidgets.QMessageBox, k, staticmethod(lambda *a, **kw: opened.append(a[2])))
    w = MainWindow()
    monkeypatch.setattr(w, "_ask", lambda *a: True)
    monkeypatch.setattr(w, "show_name_check", lambda *a, **k: None)
    with gbk():
        w.open_file(fn)
    w.close()
    assert opened[-1] is True               # mở lại bản cũ kèm dòng cảnh báo


def test_chu_in_ra_vao_nhat_ky(tmp_path, monkeypatch):
    import jig2d3d.main as M
    monkeypatch.setattr(M, "LOG_PATH", str(tmp_path / "jig2d3d.log"))
    root = logging.getLogger()
    old = root.handlers[:]
    root.handlers[:] = []
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    try:
        M.setup_logging()
        M.safe_streams()
        try:
            raise ValueError("Đường dẫn 中文 \udc81")
        except ValueError:
            import traceback
            traceback.print_exc()
        logging.getLogger("ezdxf").info('skipped entity LWPOLYLINE(#1). Reason: "invisible"')
        log = (tmp_path / "jig2d3d.log").read_text(encoding="utf-8")
    finally:
        for h in root.handlers:
            h.close()
        root.handlers[:] = old
    assert "Đường dẫn 中文" in log
    assert "skipped entity" not in log      # 1 lần mở bản vẽ lớn đẩy trôi hết lỗi thật khỏi nhật ký 2 MB


def test_loi_lot_ra_ngoai_phai_bao_nguoi_dung(app, tmp_path, monkeypatch):
    """Bấm nút gặp lỗi không ai bắt: trước đây chỉ ghi nhật ký, màn hình im lặng."""
    import jig2d3d.main as M
    monkeypatch.setattr(M, "LOG_PATH", str(tmp_path / "jig2d3d.log"))
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    M.install_excepthook()

    def hong():
        raise KeyError("thiếu mã")
    try:
        hong()
    except KeyError:
        for _ in range(3):                       # lặp lại thì chỉ báo 1 lần
            sys.excepthook(*sys.exc_info())
    vong(app, lambda: False, 0.3)
    boxes = [w for w in app.topLevelWidgets() if isinstance(w, QtWidgets.QMessageBox) and "thiếu mã" in w.text()]
    assert len(boxes) == 1
    boxes[0].close()
