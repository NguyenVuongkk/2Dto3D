"""Bộ nhớ đệm trên đĩa cho file STEP lớn (vd bảng mạch): khối đã xoay, lưới và hình chiếu.

Lưu ở ~/.jig2d3d/step_cache/<khoá>.brep + .npz. Khoá gồm đường dẫn, cỡ, giờ sửa file, hướng đặt, độ mịn lưới:
file STEP đổi là đọc lại. Mọi lỗi đọc/ghi đệm đều bỏ qua (đọc thẳng file STEP như cũ).
Đổi cách chia lưới / tính hình chiếu trong step_part thì tăng VERSION.
"""
from __future__ import annotations

import hashlib
import logging
import os

import numpy as np
import shapely

LOG = logging.getLogger("jig2d3d")
VERSION = 1
MIN_SIZE = 50_000               # byte – file nhỏ hơn đọc đã nhanh, không cần đệm
MAX_TOTAL = 800_000_000         # byte – quá thì xoá mục lâu không dùng nhất
_dir_override: str | None = None


def cache_dir() -> str:
    return _dir_override or os.path.join(os.path.expanduser("~"), ".jig2d3d", "step_cache")


def set_cache_dir(path: str | None):
    """Đổi thư mục đệm (kiểm thử: không chạm ~/.jig2d3d thật)."""
    global _dir_override
    _dir_override = path


def _stem(path: str, orient: str, tol: float) -> str | None:
    """Đường dẫn (không đuôi) của mục đệm; None nếu file không cần đệm."""
    st = os.stat(path)
    if st.st_size < MIN_SIZE:
        return None
    key = f"{VERSION}|{os.path.normcase(os.path.abspath(path))}|{st.st_size}|{st.st_mtime_ns}|{orient}|{tol}"
    return os.path.join(cache_dir(), hashlib.sha1(key.encode("utf-8")).hexdigest())


def load(path: str, orient: str, tol: float):
    """(khối, đỉnh, tam giác, hình chiếu) đã lưu, hoặc None."""
    try:
        stem = _stem(path, orient, tol)
        if stem is None or not os.path.isfile(stem + ".npz"):
            return None
        from OCP.BinTools import BinTools
        from OCP.TopoDS import TopoDS_Shape
        with np.load(stem + ".npz") as z:
            verts, tris, outline = z["verts"], z["tris"], shapely.from_wkb(z["outline"].tobytes())
        shape = TopoDS_Shape()
        BinTools.Read_s(shape, stem + ".brep")
        if shape.IsNull():
            return None
        os.utime(stem + ".npz")             # đánh dấu vừa dùng, để dọn đệm giữ lại
        return shape, verts, tris, outline
    except Exception:
        LOG.warning("Không đọc được bộ nhớ đệm của %s.", path, exc_info=True)
        return None


def key_of(path: str, orient: str, tol: float) -> str | None:
    """Khoá của mục đệm, lấy TRƯỚC khi đọc file (xem `save`)."""
    try:
        return _stem(path, orient, tol)
    except OSError:
        return None


def save(path: str, orient: str, tol: float, stem: str | None, shape, verts, tris, outline):
    """stem: `key_of` lúc chưa đọc. File bị ghi đè trong lúc đọc thì khối này là của bản cũ (hoặc nửa vời): không lưu."""
    try:
        if stem is None or stem != _stem(path, orient, tol):
            return
        from OCP.BinTools import BinTools
        os.makedirs(cache_dir(), exist_ok=True)
        tmp = f"{stem}.{os.getpid()}.tmp"
        BinTools.Write_s(shape, tmp)
        os.replace(tmp, stem + ".brep")
        with open(tmp, "wb") as fh:          # .npz ghi sau cùng: có nó nghĩa là mục đệm đủ
            np.savez(fh, verts=verts, tris=tris, outline=np.frombuffer(shapely.to_wkb(outline), np.uint8))
        os.replace(tmp, stem + ".npz")
        _prune()
    except Exception:
        LOG.warning("Không ghi được bộ nhớ đệm của %s.", path, exc_info=True)


def _prune():
    """Giữ tổng cỡ đệm dưới MAX_TOTAL, bỏ mục lâu không dùng trước."""
    d = cache_dir()
    entries = []
    for name in os.listdir(d):
        if name.endswith(".npz"):
            stem = os.path.join(d, name[:-4])
            files = [stem + ext for ext in (".npz", ".brep") if os.path.isfile(stem + ext)]
            entries.append((os.path.getmtime(stem + ".npz"), sum(map(os.path.getsize, files)), files))
    total = 0
    for _, size, files in sorted(entries, reverse=True):
        total += size
        if total > MAX_TOTAL:
            for f in files:
                os.remove(f)
