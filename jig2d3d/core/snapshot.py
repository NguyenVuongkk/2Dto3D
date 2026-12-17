"""Bản lưu trạng thái tạm thời: gom mọi thông số người dùng đã điền cho 1 bản vẽ vào 1 file '<tên DXF>.trangthai.json'.

Thông số của bản vẽ vốn nằm ở các file cạnh DXF: '<tên DXF>[.<bộ>].lapghep.json' (vật liệu, màu, tên thay thế, số bộ,
ngày đơn, bảng phụ, cột In…), '<tên DXF>[_<bộ>].chiphi.json' (thời gian gia công), '<tên DXF>.boqua.json' (lỗi đã bỏ qua).
Bản lưu chép nguyên văn các file đó (mọi bộ) kèm vài thiết lập đang xem; khôi phục thì ghi trả lại đúng như lúc lưu,
file nào lúc lưu không có thì xoá đi để về đúng trạng thái đã lưu.
"""
from __future__ import annotations

import datetime
import json
import os

SUFFIXES = (".lapghep.json", ".chiphi.json", ".boqua.json")
EXT = ".trangthai.json"
VERSION = 1


def snapshot_path(dxf: str) -> str:
    return os.path.splitext(dxf)[0] + EXT


def dxf_of(snapshot: str) -> str:
    """File DXF mà bản lưu thuộc về (cùng thư mục, tên theo bản lưu)."""
    with open(snapshot, encoding="utf-8") as f:
        name = str(json.load(f).get("dxf", ""))
    return os.path.join(os.path.dirname(snapshot), os.path.basename(name))


def sidecars(dxf: str) -> list[str]:
    """Các file thông số nằm cạnh DXF (mọi bộ): tên file, không kèm thư mục."""
    folder = os.path.dirname(os.path.abspath(dxf))
    stem = os.path.splitext(os.path.basename(dxf))[0]
    out = []
    for fn in os.listdir(folder):
        if not fn.startswith(stem) or not fn.endswith(SUFFIXES):
            continue
        suffix = next(s for s in SUFFIXES if fn.endswith(s))
        middle = fn[len(stem):-len(suffix)]
        if middle == "" or middle[0] in "._":        # bỏ file của bản vẽ khác có tên bắt đầu giống
            out.append(fn)
    return sorted(out)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def current_files(dxf: str) -> dict[str, str]:
    folder = os.path.dirname(os.path.abspath(dxf))
    return {fn: _read(os.path.join(folder, fn)) for fn in sidecars(dxf)}


def save_snapshot(dxf: str, ui: dict | None = None) -> str:
    """Ghi bản lưu, trả về đường dẫn. ui: thiết lập đang xem (tên bộ, mức tách…)."""
    data = {"phien_ban": VERSION, "dxf": os.path.basename(dxf),
            "luu_luc": datetime.datetime.now().isoformat(timespec="seconds"),
            "giao_dien": ui or {}, "files": current_files(dxf)}
    path = snapshot_path(dxf)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)
    return path


def load_snapshot(dxf: str) -> dict | None:
    """Nội dung bản lưu; None nếu chưa có hoặc hỏng."""
    try:
        with open(snapshot_path(dxf), encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data.get("files"), dict):
            return None
        return data
    except (OSError, ValueError, AttributeError):
        return None


def differs(dxf: str) -> bool:
    """Thông số hiện tại khác bản lưu (cần hỏi có khôi phục không)."""
    snap = load_snapshot(dxf)
    return snap is not None and snap["files"] != current_files(dxf)


def restore_snapshot(dxf: str) -> dict | None:
    """Ghi trả các file thông số đúng như lúc lưu. Trả về bản lưu (để lấy 'giao_dien'), None nếu không có."""
    snap = load_snapshot(dxf)
    if snap is None:
        return None
    folder = os.path.dirname(os.path.abspath(dxf))
    for fn in sidecars(dxf):
        if fn not in snap["files"]:
            os.remove(os.path.join(folder, fn))
    for fn, text in snap["files"].items():
        fn = os.path.basename(fn)
        if fn.endswith(SUFFIXES):
            with open(os.path.join(folder, fn), "w", encoding="utf-8") as f:
                f.write(text)
    return snap


def saved_at(dxf: str) -> str:
    snap = load_snapshot(dxf)
    if not snap:
        return ""
    try:
        return datetime.datetime.fromisoformat(snap["luu_luc"]).strftime("%H:%M %d/%m/%Y")
    except (KeyError, ValueError):
        return str(snap.get("luu_luc", ""))
