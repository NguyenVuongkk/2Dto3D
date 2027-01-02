"""Nạp muộn thư viện nặng để cửa sổ chính hiện ra ngay.

Cửa sổ chính chỉ import Qt; ezdxf, shapely, VTK/pyvista, các hộp thoại… được nạp khi dùng tới. Sau khi cửa sổ
đã hiện, `Warmup` nạp trước ở luồng nền để lần bấm đầu tiên không phải chờ.

Lệnh import luôn viết thẳng trong thân hàm (không dùng importlib theo chuỗi) để PyInstaller vẫn gom đủ module.
"""
from __future__ import annotations

from contextlib import contextmanager
import gc
import logging
import threading

from PySide6 import QtCore

_thread: threading.Thread | None = None


def wait():
    """Chờ luồng nạp trước xong. Gọi trước khi import thư viện nặng ở luồng khác: 2 luồng cùng import
    1 gói có import vòng có thể nhận module mới nạp dở."""
    t = _thread
    if t is not None and t is not threading.current_thread():
        t.join()


@contextmanager
def no_gc():
    """Tạm tắt bộ dọn rác vòng khi đọc / vẽ bản vẽ: hàng chục nghìn đối tượng mới khiến nó quét đi quét lại
    mà không thu được gì."""
    was = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was:
            gc.enable()


@contextmanager
def long_lived():
    """Như `no_gc`, và mọi đối tượng vừa tạo được xếp thẳng vào nhóm sống lâu: không thì bộ dọn rác quét hết chúng ngay lúc bật
    lại, bản vẽ 60.000 nét đứng cửa sổ 0,4 giây. Rác vòng trong đó đợi tới lần quét toàn bộ mới được dọn."""
    with no_gc():
        try:
            yield
        finally:
            gc.freeze()
            gc.unfreeze()                   # trả về nhóm già nhất, không quét gì


class lazy:
    """Đại diện cho 1 hàm / lớp chỉ được import ở lần dùng đầu. Dùng làm decorator cho hàm trả về đối tượng đó."""

    def __init__(self, load):
        self._load = load

    def _target(self):
        wait()
        return self._load()

    def __call__(self, *args, **kwargs):
        return self._target()(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._target(), name)


def _import_libraries():
    """Chạy ở luồng nền: chỉ các module không tạo đối tượng Qt."""
    try:
        import ezdxf.addons.drawing  # noqa: F401
        from ..core import asm_sets, assembly, batch, drawing_sheet, model  # noqa: F401
        import pyvista.plotting  # noqa: F401  (phần nặng nhất, "import pyvista" chưa kéo theo)
        from vtkmodules import vtkInteractionStyle  # noqa: F401
    except Exception:      # lỗi thật sẽ hiện ra khi phần mềm import lại ở luồng giao diện
        logging.getLogger("jig2d3d").exception("Không nạp trước được thư viện")


class Warmup(QtCore.QObject):
    """Nạp thư viện ở luồng nền, rồi chạy lần lượt `steps` ở luồng giao diện (mỗi bước 1 vòng sự kiện)."""

    def __init__(self, steps, parent=None):
        super().__init__(parent)
        self._steps = list(steps)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)
        QtCore.QTimer.singleShot(0, self._start)

    def _start(self):
        global _thread
        _thread = threading.Thread(target=_import_libraries, name="nap-truoc")
        _thread.start()
        self._timer.start()

    def _tick(self):
        if _thread.is_alive():
            return
        if not self._steps:
            self._timer.stop()
            return
        try:
            self._steps.pop(0)()
        except Exception:
            logging.getLogger("jig2d3d").exception("Không chuẩn bị trước được giao diện")
