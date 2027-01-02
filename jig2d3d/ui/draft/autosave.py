"""Lưu dự phòng của Thiết kế 2D: 5 phút 1 lần ghi bản vẽ chưa lưu vào `~/.jig2d3d/du_phong/`, sập máy thì lần sau mở lại được.

File của người dùng không bị đụng tới. Mỗi bản vẽ giữ 1 file khoá: khoá còn chủ là cửa sổ khác đang mở, khoá của chương trình đã
chết là bản bỏ lại. Lưu xong hoặc đóng bình thường thì xoá bản dự phòng."""
from __future__ import annotations

import glob
import itertools
import json
import logging
import os
import time
from typing import NamedTuple

from PySide6 import QtCore, QtWidgets

from ...core.safe_file import write_json
from ..dxf_watch import file_state

LOG = logging.getLogger("jig2d3d")
EVERY = 300.0                   # giây: bản dự phòng cũ hơn bản vẽ tối đa chừng này
TICK = 5.0                      # giây: mỗi lần xem có gì phải ghi không
REST = 2.0                      # giây: chuột đứng yên chừng này mới ghi, file lớn ghi mất 1–2 giây
_folder: str | None = None
_number = itertools.count(1)


def set_folder(path: str | None) -> None:
    """Thư mục bản dự phòng (test dùng thư mục tạm); None = về mặc định."""
    global _folder
    _folder = path


def folder() -> str:
    return _folder or os.path.join(os.path.expanduser("~"), ".jig2d3d", "du_phong")


class Backup(NamedTuple):
    path: str                   # file dự phòng
    source: str                 # file gốc; "" = bản vẽ chưa đặt tên
    when: str
    name: str                   # tên hiện trên tab
    state: tuple | None         # trạng thái file gốc lúc bản vẽ được mở / lưu lần cuối


def _stem(path: str) -> str:
    return os.path.splitext(path)[0]


def _lock(stem: str) -> QtCore.QLockFile | None:
    """Khoá bản dự phòng; cửa sổ khác đang giữ thì None."""
    lock = QtCore.QLockFile(stem + ".lock")
    lock.setStaleLockTime(0)
    return lock if lock.tryLock(0) else None


def _remove(stem: str) -> None:
    for fn in glob.glob(glob.escape(stem) + ".*"):          # cả tệp tạm còn sót khi sập lúc đang ghi
        if not fn.endswith(".lock"):
            try:
                os.remove(fn)
            except OSError:
                LOG.warning("Không xoá được bản dự phòng %s", fn, exc_info=True)


def pending() -> list[Backup]:
    """Các bản bỏ lại của lần chạy bị sập, cũ trước mới sau."""
    out = []
    for fn in sorted(glob.glob(os.path.join(glob.escape(folder()), "*.dxf"))):
        lock = _lock(_stem(fn))
        if lock is None:
            continue
        lock.unlock()
        try:
            with open(_stem(fn) + ".json", encoding="utf-8") as fh:
                d = json.load(fh)
            state = tuple(d["state"]) if d.get("state") else None
            out.append(Backup(fn, str(d["source"]), str(d["when"]), str(d["name"]), state))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):          # sập giữa 2 lần ghi: bản vẽ vẫn còn
            out.append(Backup(fn, "", time.strftime("%H:%M %d/%m/%Y", time.localtime(os.path.getmtime(fn))),
                              os.path.basename(fn), None))
    return out


def discard(backup: Backup) -> None:
    """Xoá hẳn 1 bản dự phòng, trừ khi cửa sổ khác vừa nhận nó."""
    lock = _lock(_stem(backup.path))
    if lock is not None:
        _remove(_stem(backup.path))
        lock.unlock()


class Slot:
    """Bản dự phòng của 1 bản vẽ đang mở."""

    def __init__(self):
        self.stem = ""
        self.lock: QtCore.QLockFile | None = None
        self.done: tuple | None = None                      # trạng thái bản vẽ đã có trong bản dự phòng
        self.since: float | None = None                     # lúc thấy có thay đổi chưa dự phòng

    def write(self, s) -> None:
        if not self.stem:
            os.makedirs(folder(), exist_ok=True)
            stem = os.path.join(folder(), f"{time.strftime('%Y%m%d_%H%M%S')}_{os.getpid()}_{next(_number):04d}")
            self.lock = _lock(stem)
            if self.lock is None:
                raise RuntimeError(f"Không khoá được {stem}")
            self.stem = stem
        s.draft.write_copy(self.stem + ".dxf")
        write_json(self.stem + ".json", {"source": s.draft.path or "", "name": s.title, "when": time.strftime("%H:%M %d/%m/%Y"),
                                         "state": s.watcher.loaded})

    def adopt(self, backup: Backup) -> bool:
        """Nhận luôn bản bỏ lại làm bản dự phòng của bản vẽ vừa khôi phục từ nó. False: cửa sổ khác nhận trước."""
        lock = _lock(_stem(backup.path))
        if lock is None:
            return False
        self.stem, self.lock = _stem(backup.path), lock
        return True

    def drop(self) -> None:
        if self.stem:
            _remove(self.stem)
            self.lock.unlock()
        self.stem, self.lock, self.done, self.since = "", None, None, None


class AutoSave(QtCore.QObject):
    """Xem lần lượt các bản vẽ của cửa sổ (`window.sheets`), mỗi lần ghi tối đa 1 bản."""

    def __init__(self, window):
        super().__init__(window)
        self.window_ = window
        self._moved = -REST
        self.timer = QtCore.QTimer(self, interval=round(TICK * 1000))
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    def touch(self) -> None:
        """Chuột vừa dời trên khung vẽ."""
        self._moved = time.monotonic()

    def _busy(self, s, now: float) -> bool:
        return (s.runner.running is not None or now - self._moved < REST or bool(self.window_.line.input.text())
                or QtWidgets.QApplication.mouseButtons() != QtCore.Qt.NoButton)

    def tick(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        for s in self.window_.sheets:
            slot, key = s.slot, (s.draft.rev, s.draft.path)
            if not s.draft.dirty:
                slot.drop()
                continue
            if key == slot.done:
                slot.since = None
                continue
            if slot.since is None:
                slot.since = now
            late = now - slot.since
            # đang bận thì chờ, nhưng chờ quá 1 kỳ nữa (bỏ máy đi giữa lệnh) thì vẫn ghi: giữa 2 lần bấm bản vẽ luôn trọn vẹn
            if late < EVERY or late < 2 * EVERY and self._busy(s, now):
                continue
            try:
                slot.write(s)
                slot.done, slot.since = key, None
            except Exception:                               # đĩa đầy, mất quyền ghi…: không làm phiền người đang vẽ
                LOG.warning("Không ghi được bản dự phòng", exc_info=True)
                slot.since = now
            return

    def stop(self) -> None:
        """Cửa sổ đóng bình thường."""
        self.timer.stop()
        for s in self.window_.sheets:
            s.slot.drop()
