"""Ghi tệp nhỏ (thông số bản vẽ, cài đặt) không bao giờ để lại tệp hỏng.

Ghi thẳng bằng open(path, "w") thì tệp cũ bị xoá trắng ngay lúc mở: mất điện, đĩa đầy, rớt ổ mạng hay gặp chữ không mã
hoá được giữa chừng là mất sạch dữ liệu cũ. Ở đây ghi đủ ra tệp tạm cạnh đó rồi mới đổi tên đè lên.
"""
from __future__ import annotations

import json
import logging
import os
import time


_held: set[str] = set()        # tệp có thật nhưng lúc đọc đang bị chương trình khác giữ: chưa biết trong đó có gì


class NotReadYet(PermissionError):
    """Chặn ghi đè lên tệp mà nội dung cũ chưa đọc được."""

    def __init__(self, path: str):
        super().__init__(13, "chưa đọc được nội dung cũ", path)


def _id(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def read_failed(path: str, e: BaseException):
    """Gọi khi đọc `path` lỗi: đang bị giữ thì cấm ghi đè tới lần đọc được sau (read_ok), hỏng thì cất bản hỏng lại."""
    if not isinstance(e, OSError):
        keep_broken(path)
    elif not isinstance(e, FileNotFoundError):
        _held.add(_id(path))


def held(path: str) -> bool:
    return _id(path) in _held


def read_ok(path: str):
    _held.discard(_id(path))


def write_text(path: str, text: str, force: bool = False):
    """Ghi `text` (UTF-8) thay cho tệp `path`. Không ghi được thì ném OSError, tệp cũ còn nguyên."""
    if _id(path) in _held and not force:
        raise NotReadYet(path)
    data = text.encode("utf-8", "backslashreplace")        # \\udcXX lẻ (DXF ghi sai bảng mã) thành đúng cú pháp JSON
    tmp = f"{path}.{os.getpid()}.tmp"                      # 2 cửa sổ cùng mở không giẫm tệp tạm của nhau
    if len(os.path.abspath(tmp)) >= 260:                   # Windows chặn đường dẫn từ 260 ký tự: tên tạm ngắn hơn tên thật
        tmp = os.path.join(os.path.dirname(path), f"~{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        for wait in (0.05, 0.1, 0.2, None):                # trình diệt virus / đồng bộ đám mây hay giữ tệp trong chốc lát
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise type(e)(e.errno, e.strerror, path) from e     # báo tên file thật, không phải file tạm


def why(e: BaseException, reading: bool = False) -> str:
    """Lý do người dùng hiểu được của lỗi đọc / ghi file (thay cho '[Errno 13] Permission denied: ...').
    reading: lỗi xảy ra lúc đọc (mặc định là lúc ghi)."""
    from ..i18n import tr
    fn = getattr(e, "filename", None) or ""
    if isinstance(e, NotReadYet):
        return tr("Lúc mở, file này đang bị chương trình khác giữ nên chưa đọc được. Phần mềm không ghi đè để khỏi mất "
                  "dữ liệu cũ. Đóng chương trình đó rồi mở lại bản vẽ (hoặc cửa sổ này):\n{fn}", fn=fn)
    if isinstance(e, PermissionError) and reading:
        return tr("Không đọc được file (đang bị chương trình khác giữ, hoặc không có quyền đọc). "
                  "Đóng chương trình đó rồi làm lại:\n{fn}", fn=fn)
    if isinstance(e, PermissionError):
        return tr("Không ghi được file (đang mở ở CAD / Excel / trình xem PDF, hoặc thư mục không cho ghi). "
                  "Đóng file đó rồi làm lại:\n{fn}", fn=fn)
    if isinstance(e, FileNotFoundError):
        return tr("Không còn thấy file hoặc thư mục (đã đổi tên, xoá, hay rút ổ đĩa / mất mạng):\n{fn}", fn=fn)
    if isinstance(e, OSError) and e.errno == 28:
        return tr("Ổ đĩa đã đầy, không ghi được:\n{fn}", fn=fn)
    return str(e) or type(e).__name__


def check_writable(path: str):
    """Ném OSError ngay nếu không ghi được `path` (đang mở ở phần mềm khác…), trước khi tính toán lâu."""
    new = not os.path.exists(path)
    with open(path, "ab"):
        pass
    if new:
        os.remove(path)


def write_json(path: str, data, indent: int = 1):
    write_text(path, json.dumps(data, ensure_ascii=False, indent=indent))


def keep_broken(path: str) -> str:
    """Tệp đọc không được: chép sang '<tệp>.hong' trước khi bị ghi đè, để còn cứu được. -> đường dẫn bản giữ lại."""
    import shutil
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        for n in range(1, 100):
            kept = path + ".hong" + (str(n) if n > 1 else "")
            if not os.path.exists(kept):
                if not data:
                    return ""
                shutil.copy2(path, kept)
                return kept
            with open(kept, "rb") as fh:
                if fh.read() == data:
                    return kept
        return ""
    except OSError:
        logging.getLogger("jig2d3d").warning("Không giữ lại được tệp hỏng %s", path, exc_info=True)
        return ""
