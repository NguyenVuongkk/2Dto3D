"""PDF không ghi được phải báo; đóng phần mềm khi đang tự xuất PDF không được sập."""
import os
import subprocess
import sys

import pytest

from helpers_do_ben import Khoa, app, dung_bo  # noqa: F401
from test_drawing_sheet import make_source, make_template

from jig2d3d.core import assembly, cost
from jig2d3d.core import drawing_sheet as ds
from jig2d3d.core.model import JigModel


def _khung(d, n=2):
    make_template(d / "t.dxf")
    names = [f"KTD123456-{i + 1:02d}" for i in range(n)]
    make_source(d / "s.dxf", names)
    items = [ds.SheetItem(x, x, "KTD123456", "POM", "", 1) for x in names]
    ds.build_sheets(items, JigModel(str(d / "s.dxf")), ds.SheetOptions(template=str(d / "t.dxf")), str(d / "o.dxf"))
    return str(d / "o.dxf")


def test_pdf_chi_phi_dang_mo(app, tmp_path):
    from jig2d3d.ui.cost_dialog import write_cost_pdf
    asm = assembly.build_assembly(JigModel(dung_bo(tmp_path / "bo.dxf", 2)))
    cfg, times = cost.CostConfig(), cost.DrawingTimes()
    out = tmp_path / "chiphi.pdf"
    out.write_bytes(b"BAN CU")
    with Khoa(out), pytest.raises(OSError):              # trước đây: không báo gì rồi mở bản PDF CŨ lên
        write_cost_pdf(str(out), "T", cost.compute(asm, cfg, cost.PriceBook(), times), cfg, times, False)


def test_pdf_khung_ban_ve_dang_mo(app, tmp_path):
    from jig2d3d.ui import sheet_pdf
    o = _khung(tmp_path)
    files = sheet_pdf.export_pdfs(o)
    os.remove(files[1])
    with Khoa(files[0]), pytest.raises(OSError, match="KTD123456-01.pdf"):
        sheet_pdf.export_pdfs(o)
    assert os.path.isfile(files[1])                      # tờ khác vẫn được xuất


DONG = """
import sys, os
sys.path[:0] = sys.argv[1].split(os.pathsep)
from PySide6 import QtCore, QtWidgets
real = QtCore.QSettings
QtCore.QSettings = lambda *_: real(sys.argv[2] + '.ini', real.IniFormat)
app = QtWidgets.QApplication([])
from jig2d3d.ui import sheet_pdf, sheet_ui, lazy
from jig2d3d.ui.main_window import MainWindow
o = sys.argv[2]
os.makedirs(sheet_pdf.pdf_dir(o), exist_ok=True)
w = MainWindow(); w.show()
def di():
    sheet_ui.auto_update(w, o); assert sheet_ui._jobs[0].isRunning(); w.close()
QtCore.QTimer.singleShot(200, di)
rc = app.exec(); lazy.wait(); sys.exit(rc)
"""


def test_dong_phan_mem_khi_dang_tu_xuat_pdf(tmp_path):
    o = _khung(tmp_path, 12)
    env = dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path), QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-c", DONG, os.pathsep.join(p for p in sys.path if p), o], env=env,
                       capture_output=True, timeout=120)
    assert r.returncode == 0, hex(r.returncode & 0xFFFFFFFF)      # trước đây 0xC0000409 (QThread bị huỷ khi đang chạy)


def test_dong_xem_truoc_thi_tra_file_pdf(app, tmp_path):
    from PySide6 import QtCore, QtWidgets

    from jig2d3d.ui import sheet_ui
    host = QtWidgets.QWidget()
    dlg = sheet_ui.SheetPreviewDialog(host, _khung(tmp_path))
    QtCore.QTimer.singleShot(200, dlg.accept)
    dlg.exec()
    os.remove(dlg.files[0])                              # trước đây WinError 32: file vẫn bị phần mềm giữ
