"""Giữ giao diện không đứng hình khi làm việc nặng.

`run` chạy 1 hàm ở luồng nền: xong nhanh thì như gọi thẳng (không hiện gì, không xử lý sự kiện xen vào), lâu hơn
`QUICK_MS` thì hiện hộp "đang làm…" và giao diện vẫn vẽ lại được. Hàm chạy nền KHÔNG được đụng tới widget.
`notice` dùng cho việc bắt buộc ở luồng giao diện (vẽ OpenGL, dựng cảnh Qt): báo trước rồi mới làm.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager

from PySide6 import QtCore, QtWidgets

from ..i18n import tr
from . import lazy

QUICK_MS = 250


class WaitDialog(QtWidgets.QProgressDialog):
    """Hộp tiến trình không tắt được bằng Esc / nút ✕: tắt giữa chừng là bấm được vào dữ liệu đang tính dở.
    Chỉ đóng khi phần mềm gọi close(). cancel: chữ của nút huỷ; có nút này thì Esc, ✕ cũng là huỷ (tín hiệu `canceled`)."""

    def __init__(self, parent, text: str, n: int = 0, cancel: str | None = None):
        super().__init__(text, cancel, 0, n, parent)
        self._finished = False
        self._can_cancel = cancel is not None
        self.setWindowTitle("Jig 2D → 3D")
        self.setWindowModality(QtCore.Qt.ApplicationModal)
        self.setMinimumDuration(0)
        self.setAutoClose(False)
        self.setAutoReset(False)
        self.setValue(0)

    def reject(self):
        if self._finished:
            super().reject()

    def closeEvent(self, ev):
        if self._finished:
            super().closeEvent(ev)
        else:
            ev.ignore()
            if self._can_cancel:
                self.canceled.emit()

    def close(self):
        self._finished = True
        return super().close()


class Cancelled(Exception):
    """Người dùng bấm Huỷ."""


class _Call(QtCore.QThread):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.value = self.error = None

    def run(self):
        try:
            self.value = self.fn()
        except BaseException as e:      # ném lại ở luồng giao diện, kèm nguyên vết lỗi
            self.error = e


def run(parent, text: str, fn, cancel: bool = False):
    """Chạy `fn()` ở luồng nền, chờ xong rồi trả kết quả (lỗi thì ném ra ở đây).

    cancel: hộp chờ có nút Huỷ, chạy `fn(check)`; fn gọi check() thường xuyên, người dùng đã bấm Huỷ thì check ném `Cancelled`
    và hàm này cũng ném `Cancelled`. Luôn chờ luồng nền dừng hẳn rồi mới trả về: bỏ nó chạy tiếp thì nó tranh máy với việc sau."""
    stop = threading.Event()

    def check():
        if stop.is_set():
            raise Cancelled

    job = _Call((lambda: fn(check)) if cancel else fn)
    loop = QtCore.QEventLoop()
    job.finished.connect(loop.quit)
    # tắt bộ dọn rác vòng trong lúc chờ: nó mà chạy ở luồng nền thì có thể huỷ đối tượng Qt sai luồng
    with lazy.no_gc():
        job.start()
        if not job.wait(QUICK_MS):
            boxes = [WaitDialog(parent, text, cancel=tr("Huỷ") if cancel else None)]

            def give_up():
                if not (stop.is_set() or job.isFinished()):     # xong rồi: Qt cũng phát `canceled` khi hộp tự đóng
                    stop.set()
                    boxes.append(WaitDialog(parent, tr("Đang huỷ...")))
                    boxes[1].show()
                    boxes[0].close()

            if cancel:
                boxes[0].canceled.connect(give_up)
            boxes[0].show()
            loop.exec()
            job.wait()
            for dlg in boxes:
                dlg.close()
                dlg.deleteLater()
    if stop.is_set():
        raise Cancelled
    if job.error is not None:
        raise job.error
    return job.value


@contextmanager
def notice(parent, text: str):
    """Hiện hộp `text` (đã vẽ xong) trong lúc làm việc nặng ngay ở luồng giao diện."""
    dlg = WaitDialog(parent, text)
    dlg.show()
    QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)
    try:
        yield dlg
    finally:
        dlg.close()
        dlg.deleteLater()
