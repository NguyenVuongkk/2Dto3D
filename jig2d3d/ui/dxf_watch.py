"""Theo dõi 1 file DXF: phát tín hiệu `changed` khi CAD lưu lại file xong.

Chịu được cách CAD lưu: ghi từng đoạn (đợi kích thước/thời gian sửa ổn định mới báo), ghi file tạm rồi
đổi tên đè lên (đường dẫn bị mất khỏi QFileSystemWatcher -> tự thêm lại), ổ mạng không báo sự kiện
(có thêm vòng kiểm tra định kỳ). Không phụ thuộc cửa sổ nào nên dùng được cả khi hộp thoại đang mở."""
from __future__ import annotations

import os

from PySide6 import QtCore

DEBOUNCE_MS = 600      # đợi sau sự kiện cuối rồi mới xét
SETTLE_MS = 400        # file còn đang được ghi: xét lại sau chừng này
POLL_MS = 2000         # kiểm tra định kỳ phòng khi hệ điều hành không báo sự kiện


def file_state(path: str) -> tuple[float, int] | None:
    """(giờ sửa, cỡ) để biết file có đổi không; không có file thì None."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime, st.st_size


class DxfWatcher(QtCore.QObject):
    changed = QtCore.Signal()          # file đã đổi so với lần nạp gần nhất và đã ghi xong

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = ""
        self._seen: tuple[float, int] | None = None     # trạng thái file ở lần nạp gần nhất
        self.loaded: tuple[float, int] | None = None    # như _seen nhưng không đổi khi đã báo `changed`
        self._last: tuple[float, int] | None = None     # lần lấy mẫu trước (đo độ ổn định)
        self._fs = QtCore.QFileSystemWatcher(self)
        self._fs.fileChanged.connect(self._kick)
        self._fs.directoryChanged.connect(self._kick)
        self._debounce = QtCore.QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.timeout.connect(self._settle)
        self._poll = QtCore.QTimer(self)
        self._poll.setInterval(POLL_MS)
        self._poll.timeout.connect(self._kick)

    # ------------------------------------------------------------------ điều khiển
    def watch(self, path: str | None, loaded: tuple[float, int] | None = None):
        """Bắt đầu theo dõi `path` (None = ngừng). loaded: `file_state` lấy trước khi đọc file; không có thì trạng thái hiện tại
        coi như đã nạp."""
        self.stop()
        if not path:
            return
        self.path = os.path.abspath(path)
        self._seen = self.loaded = loaded or file_state(self.path)
        self._last = None
        self._rearm()
        self._poll.start()

    def stop(self):
        self._debounce.stop()
        self._poll.stop()
        if self._fs.files():
            self._fs.removePaths(self._fs.files())
        if self._fs.directories():
            self._fs.removePaths(self._fs.directories())
        self.path = ""
        self._seen = self._last = self.loaded = None

    def stale(self) -> bool:
        """File đã khác lúc nạp; xem thẳng trên đĩa, không đợi `changed`. File đã mất thì không tính."""
        now = file_state(self.path) if self.path else None
        return now is not None and now != self.loaded

    def mark_seen(self):
        """Gọi sau khi đã nạp lại: coi trạng thái file hiện tại là mới nhất."""
        self._seen = self.loaded = file_state(self.path) if self.path else None
        self._last = None
        self._debounce.stop()

    def active(self) -> bool:
        return bool(self.path)

    # ------------------------------------------------------------------ nội bộ
    def _rearm(self):
        """Thêm lại file + thư mục chứa nó (file bị thay bằng bản mới thì mất theo dõi)."""
        if not self.path:
            return
        have = set(self._fs.files()) | set(self._fs.directories())
        parent = os.path.dirname(self.path)
        for p in (self.path, parent):
            if p not in have and os.path.exists(p):
                self._fs.addPath(p)

    def _kick(self, *_):
        if self.path and not self._debounce.isActive():
            self._debounce.start(DEBOUNCE_MS)

    def _settle(self):
        if not self.path:
            return
        self._rearm()
        cur = file_state(self.path)
        if cur is None or cur == self._seen:      # file đang bị thay (tạm biến mất) hoặc không đổi
            self._last = None
            return
        if cur != self._last:                     # còn đang đổi: đợi ổn định
            self._last = cur
            self._debounce.start(SETTLE_MS)
            return
        self._seen, self._last = cur, None
        self.changed.emit()
