"""Mở phần mềm phải nhanh: cửa sổ chính không kéo theo thư viện nặng (ui/lazy.py); đường tắt đọc đoạn thẳng
phải cho đúng kết quả như khi để ezdxf dựng Path."""
import os
import subprocess
import sys

import ezdxf
import pytest

from jig2d3d.core import model as M
from jig2d3d.main import app_icon_path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCRIPT = """
import sys
from PySide6 import QtCore, QtWidgets
real = QtCore.QSettings                       # đừng ghi vào cài đặt thật (Registry) của máy
QtCore.QSettings = lambda *_: real("cai_dat_thu.ini", real.IniFormat)
from jig2d3d.ui.main_window import MainWindow
app = QtWidgets.QApplication([])
w = MainWindow()
w.show()
app.processEvents()
heavy = ("ezdxf", "shapely", "numpy", "manifold3d", "pyvista", "pyvistaqt", "vtkmodules", "matplotlib", "OCP")
print("HEAVY", [m for m in heavy if m in sys.modules], w._view3d is None)
"""


def test_window_opens_without_heavy_libraries(tmp_path):
    pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(tmp_path), USERPROFILE=str(tmp_path))
    env["PYTHONPATH"] = ROOT
    r = subprocess.run([sys.executable, "-c", SCRIPT], cwd=tmp_path, env=env, capture_output=True, text=True,
                       timeout=120)
    assert "HEAVY [] True" in r.stdout, r.stdout + r.stderr


def test_straight_shortcut_matches_ezdxf_path(monkeypatch):
    msp = ezdxf.new().modelspace()
    msp.add_line((0, 0), (10, 5))
    msp.add_line((1, 1), (1, 1))                                            # dài 0
    msp.add_lwpolyline([(0, 0), (10, 0), (10, 8)], close=True)
    msp.add_lwpolyline([(0, 0), (10, 0), (10, 8), (0, 0)], close=True)      # đỉnh cuối trùng đỉnh đầu
    msp.add_lwpolyline([(0, 0), (10, 0), (10, 0), (10, 8)])                 # đỉnh lặp
    msp.add_lwpolyline([(0, 0), (10, 0)], dxfattribs={"elevation": 2.5})
    msp.add_lwpolyline([(5, 5)])

    def shapes():
        return [(s.pts.tolist(), s.closed, repr(s.segs)) for e in msp for s in M._entity_shapes(e)]

    fast = shapes()
    monkeypatch.setattr(M, "_straight_points", lambda e: None)
    assert fast == shapes()


GBK = """
import logging, sys, traceback
from jig2d3d import main
sys.stdout, sys.stderr = OUT
main.safe_streams()
main.setup_logging()
try:
    raise ValueError("Đ – không đọc được 文")
except ValueError:
    traceback.print_exc()                      # trên Windows tiếng Trung từng văng UnicodeEncodeError tại đây
print("Đã xong")
logging.getLogger("ezdxf").info("skipped entity")
open("ok.txt", "w").write("ok")
"""


@pytest.mark.parametrize("no_console", (True, False))
def test_errors_in_vietnamese_do_not_break_on_chinese_windows(tmp_path, no_console):
    """Mở bằng pythonw.exe (không bảng đen) hay --debug đều không văng lỗi bảng mã, lỗi đã bắt vào nhật ký."""
    streams = "None, None" if no_console else "sys.__stdout__, sys.__stderr__"
    env = dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path), PYTHONPATH=ROOT, PYTHONUTF8="0",
               PYTHONIOENCODING="gbk")
    r = subprocess.run([sys.executable, "-c", GBK.replace("OUT", streams)], cwd=tmp_path, env=env,
                       capture_output=True, timeout=60)
    assert (tmp_path / "ok.txt").exists(), r.stderr
    log = (tmp_path / ".jig2d3d" / "jig2d3d.log").read_text(encoding="utf-8")
    assert "skipped entity" not in log                                      # nhật ký không bị rác của ezdxf lấp đầy
    assert ("ValueError: Đ – không đọc được 文" in log) == no_console


FLASH = """
import sys
from PySide6 import QtCore, QtWidgets
real = QtCore.QSettings
QtCore.QSettings = lambda *_: real("cai_dat_thu.ini", real.IniFormat)
from jig2d3d.ui.main_window import MainWindow
app = QtWidgets.QApplication([])
w = MainWindow()
w.show()
app.processEvents()
seen = []


class Watch(QtCore.QObject):
    def eventFilter(self, obj, e):
        if obj is w and e.type() in (QtCore.QEvent.Hide, QtCore.QEvent.WinIdChange):
            seen.append(e.type().name)
        return False


watch = Watch()
app.installEventFilter(watch)
before = int(w.winId())
w.view3d                                      # việc phần mềm tự làm hơn 1 giây sau khi cửa sổ hiện
app.processEvents()
print("FLASH", seen, before == int(w.winId()), w.isVisible(), flush=True)
app.removeEventFilter(watch)
w.view3d.plotter.close()
"""


def test_window_does_not_flash_when_3d_view_is_created(tmp_path):
    """Tạo khung 3D sau khi cửa sổ đã hiện: Qt không được huỷ cửa sổ rồi tạo lại (người dùng thấy nháy 1 phát)."""
    pytest.importorskip("pyvistaqt", exc_type=ImportError)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(tmp_path), USERPROFILE=str(tmp_path),
               QT_API="pyside6", PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", FLASH], cwd=tmp_path, env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    assert "FLASH [] True True" in r.stdout, r.stdout + r.stderr


def test_issue_buttons_do_not_pop_up_as_their_own_window():
    """Hàng nút báo lỗi tạo khi bộ lắp ghép đã có báo lỗi: không được loé lên thành 1 cửa sổ riêng trước khi vào khung."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    from types import SimpleNamespace
    from PySide6 import QtCore
    from jig2d3d.ui.issue_actions import IssueActions
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    popped = []

    class Watch(QtCore.QObject):
        def eventFilter(self, obj, e):
            if e.type() == QtCore.QEvent.Show and isinstance(obj, IssueActions) and obj.isWindow():
                popped.append(obj)
            return False

    watch = Watch()
    app.installEventFilter(watch)
    try:
        box = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(box)
        lst = QtWidgets.QListWidget()
        lay.addWidget(lst)
        owner = SimpleNamespace(issues=[object()], ignored=[object()])
        bar = IssueActions(lst, lambda: (owner, "a.dxf"))
        lay.addWidget(bar)
        box.show()
        assert not popped
        assert bar.parentWidget() is box and bar.isVisible() and bar.btn_restore.isVisible()
    finally:
        app.removeEventFilter(watch)
        box.close()


@pytest.mark.skipif(sys.platform != "win32", reason="taskbar Windows")
def test_taskbar_co_ma_rieng():
    """Không có mã riêng thì Windows lấy nhầm icon của phần mềm khác cũng chạy bằng pythonw.exe."""
    code = ("import ctypes; from jig2d3d.main import set_taskbar_id; set_taskbar_id(); p = ctypes.c_wchar_p();"
            "ctypes.windll.shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(p)); print(p.value)")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert out.stdout.strip() == "Jig2D3D.Main"


def test_icon_du_co():
    """Icon có đủ cỡ nhỏ vẽ riêng cho taskbar, không để Windows tự thu nhỏ làm nhoè chữ 2D / 3D."""
    with open(app_icon_path(), "rb") as f:
        data = f.read()
    sizes = {data[6 + 16 * i] or 256 for i in range(int.from_bytes(data[4:6], "little"))}
    assert {16, 24, 32, 48, 256} <= sizes
