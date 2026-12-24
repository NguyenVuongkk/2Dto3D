"""Hàm chung cho các test độ bền: giả file đang mở ở chương trình khác, dựng bản vẽ nhỏ."""
import ctypes
import os
import time
from ctypes import wintypes

import ezdxf
import pytest
from PySide6 import QtCore, QtWidgets

_k = ctypes.WinDLL("kernel32", use_last_error=True)
_k.CreateFileW.restype = wintypes.HANDLE
_k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                           wintypes.DWORD, wintypes.HANDLE]
_k.CloseHandle.argtypes = [wintypes.HANDLE]


class Khoa:
    """Giữ file như CAD / Excel / Acrobat: chương trình khác đọc được nhưng không ghi được (kin: đọc cũng không được)."""

    def __init__(self, path, kin=False):
        self.path, self.share = str(path), 0 if kin else 1

    def __enter__(self):
        self.h = _k.CreateFileW(self.path, 0x80000000, self.share, None, 3, 0x80, None)
        assert self.h not in (None, wintypes.HANDLE(-1).value), ctypes.get_last_error()

    def __exit__(self, *a):
        _k.CloseHandle(self.h)


@pytest.fixture()
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def vong(app, xong, giay):
    t = time.monotonic()
    while not xong() and time.monotonic() - t < giay:
        app.processEvents(QtCore.QEventLoop.AllEvents, 50)
        time.sleep(0.01)


def dung_don(path, them=None):
    d = ezdxf.new()
    m = d.modelspace()
    m.add_lwpolyline([(0, 0), (100, 0), (100, 80), (0, 80)], close=True, dxfattribs={"layer": "PHOI 6"})
    m.add_circle((30, 30), 10, dxfattribs={"layer": "F2"})
    if them:
        them(m)
    d.saveas(path)
    return str(path)


def dung_bo(path, n=3):
    d = ezdxf.new()
    m = d.modelspace()
    m.add_lwpolyline([(0, 0), (400, 0), (400, 300), (0, 300)], close=True, dxfattribs={"layer": "lapghep"})
    for k in range(n):
        name = "KTD000999-01_BASE" if k == 0 else f"KTD000999-{k + 1:02d}_Z10"
        w = 200 if k == 0 else 20
        b = d.blocks.new(name)
        b.add_lwpolyline([(0, 0), (w, 0), (w, w), (0, w)], close=True, dxfattribs={"layer": "PHOI 10" if k == 0 else "PHOI 5"})
        m.add_blockref(name, (10, 10) if k == 0 else (20 + (k - 1) * 25, 20))
    d.saveas(path)
    return str(path)
