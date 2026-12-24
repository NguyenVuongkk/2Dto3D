"""Mở phần mềm phải nhanh: cửa sổ chính không kéo theo thư viện nặng (ui/lazy.py); đường tắt đọc đoạn thẳng
phải cho đúng kết quả như khi để ezdxf dựng Path."""
import os
import subprocess
import sys

import ezdxf
import pytest

from jig2d3d.core import model as M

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
