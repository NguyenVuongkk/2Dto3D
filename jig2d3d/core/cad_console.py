"""Giữ sẵn 1 AutoCAD chạy ngầm (`accoreconsole.exe`) để đổi DWG sang DXF gần như tức thì.

Mở AutoCAD chạy ngầm mất khoảng 2 giây, còn đổi 1 file chỉ vài chục mili giây. Vì vậy cửa sổ Thiết kế 3D gọi `warm` lúc mở,
mỗi lần dán chỉ đưa thêm lệnh vào đúng bản đang chờ đó, đóng cửa sổ thì gọi `stop`. Lúc nghỉ nó tốn khoảng 35 MB, không dùng CPU.
Nó KHÔNG tự thoát khi đường ống đóng, nên được gắn vào 1 Job Object của Windows: phần mềm tắt kiểu gì (kể cả sập) nó cũng tắt theo."""
from __future__ import annotations

import atexit
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time

LOG = logging.getLogger("jig2d3d")
START_SECONDS = 30
CONVERT_SECONDS = 20                           # quá giờ thì bỏ bản này, người gọi tự đổi bằng 1 bản mới
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# ghi tên bản vẽ đang mở ra file: vừa báo đã làm xong, vừa để biết OPEN có mở đúng file không
_MARK = '(progn (setq zf (open "{f}" "w")) (princ (getvar "DWGNAME") zf) (princ "|" zf) (close zf) (princ))\r\n'


class Console:
    """1 tiến trình accoreconsole đang chờ lệnh, làm việc trong thư mục tạm riêng."""

    def __init__(self, exe: str):
        self.folder = tempfile.mkdtemp(prefix="jig2d3d_cad_")
        self.count = 0
        self.proc = self.job = None
        try:
            self.proc = subprocess.Popen([exe], cwd=self.folder, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
            self.job = _tie(self.proc)
            self._send(_MARK.format(f="san.txt"))
            if self._answer("san.txt", START_SECONDS) is None:
                raise OSError("accoreconsole không trả lời")
        except OSError:
            self.close()
            raise

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _send(self, text: str):
        self.proc.stdin.write(text.encode("ascii"))
        self.proc.stdin.flush()

    def _answer(self, name: str, seconds: float) -> str | None:
        path, end = os.path.join(self.folder, name), time.monotonic() + seconds
        while time.monotonic() < end and self.alive():
            try:
                with open(path, encoding="ascii", errors="ignore") as f:
                    text = f.read()
                if text.endswith("|"):
                    return text[:-1]
            except OSError:
                pass
            time.sleep(0.005)
        return None

    def convert(self, src: str, out: str) -> bool:
        """Đổi file DWG `src` thành DXF `out`. False: không đổi được (nên bỏ bản này)."""
        self.count += 1
        dwg, dxf, mark = (f"{k}{self.count}.{e}" for k, e in (("n", "dwg"), ("r", "dxf"), ("x", "txt")))
        shutil.copyfile(src, os.path.join(self.folder, dwg))
        # không đụng FILEDIA: biến đó lưu chung với AutoCAD của người dùng
        self._send(f"_.OPEN\r\n{dwg}\r\n_.DXFOUT\r\n{dxf}\r\n16\r\n" + _MARK.format(f=mark))
        name = self._answer(mark, CONVERT_SECONDS)
        made = os.path.join(self.folder, dxf)
        # OPEN hỏng thì bản vẽ của lần trước vẫn đang mở: lấy nhầm là dán ra hình cũ
        if name is None or name.lower() != dwg or not os.path.isfile(made):
            return False
        shutil.move(made, out)
        return True

    def close(self):
        if self.proc is not None:
            if self.alive():
                self.proc.kill()
            try:
                self.proc.wait(5)
                self.proc.stdin.close()
            except (OSError, subprocess.SubprocessError):
                pass
        if self.job:
            _kernel().CloseHandle(self.job)
            self.job = None
        shutil.rmtree(self.folder, ignore_errors=True)


_lock = threading.Lock()
_ready: Console | None = None


def _get(find) -> Console | None:
    """Bản đang chờ (chưa có thì mở). Chỉ gọi khi đang giữ `_lock`."""
    global _ready
    if _ready is None or not _ready.alive():
        _drop()
        exe = find()
        _ready = Console(exe) if exe else None
    return _ready


def _drop():
    global _ready
    if _ready is not None:
        _ready.close()
        _ready = None


def warm(find):
    """Mở sẵn ở luồng nền, không chờ. find() -> đường dẫn accoreconsole.exe hoặc None."""
    def work():
        try:
            with _lock:
                _get(find)
        except OSError:
            LOG.warning("Không mở sẵn được AutoCAD chạy ngầm", exc_info=True)
    threading.Thread(target=work, daemon=True, name="cad-warm").start()


def convert(src: str, out: str, find) -> bool:
    """Đổi bằng bản đang chờ. False: không được, người gọi phải tự đổi cách khác."""
    with _lock:
        try:
            one = _get(find)
            if one is not None and one.convert(src, out):
                return True
        except OSError:
            LOG.warning("AutoCAD chạy ngầm mở sẵn bị lỗi", exc_info=True)
        _drop()
        return False


def stop(wait: bool = True):
    """Tắt bản đang chờ. wait=False: làm ở luồng nền để giao diện không phải đợi."""
    def work():
        with _lock:
            _drop()
    if wait:
        work()
    else:
        threading.Thread(target=work, daemon=True, name="cad-stop").start()


atexit.register(stop)


# ------------------------------------------------------------------ Job Object
def _kernel():
    import ctypes
    from ctypes import wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = (ctypes.c_void_p, w.LPCWSTR)
    k.SetInformationJobObject.argtypes = (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD)
    k.AssignProcessToJobObject.argtypes = (w.HANDLE, w.HANDLE)
    k.CloseHandle.argtypes = (w.HANDLE,)
    return k


def _tie(proc):
    """Buộc tiến trình tắt theo phần mềm (Windows đóng handle khi phần mềm tắt). Trả handle phải giữ; None: không buộc được."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("t1", ctypes.c_int64), ("t2", ctypes.c_int64), ("flags", w.DWORD), ("min_ws", ctypes.c_size_t),
                    ("max_ws", ctypes.c_size_t), ("n", w.DWORD), ("affinity", ctypes.c_size_t), ("prio", w.DWORD), ("sched", w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("mem", ctypes.c_size_t * 4)]
    k = _kernel()
    job = k.CreateJobObjectW(None, None)
    if not job:
        return None
    info = Extended()
    info.basic.flags = 0x2000                                      # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) and \
            k.AssignProcessToJobObject(job, int(proc._handle)):
        return job
    LOG.warning("Không buộc được AutoCAD chạy ngầm tắt theo phần mềm (lỗi %s)", ctypes.get_last_error())
    k.CloseHandle(job)
    return None
