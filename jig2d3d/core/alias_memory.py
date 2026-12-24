"""Nhớ tên phụ (tên thay thế) theo linh kiện, dùng chung cho mọi bản vẽ: ~/.jig2d3d/ten_phu.json.

Khoá là mã linh kiện trong tên block (đã bỏ 'lktc_' và phần vị trí / chiều cao), không phân biệt hoa/thường,
nên đổi chiều cao hay sang bản vẽ khác vẫn nhận ra. Giá trị rỗng = người dùng đã xoá tên phụ, không điền lại
từ file lưu cũ của bản vẽ."""
from __future__ import annotations

import json
import logging
import os

from . import safe_file
from .bom import drop_height

_path: str | None = None


def set_memory_path(path: str | None):
    """Đổi file nhớ (test dùng để không đụng file thật); None = mặc định."""
    global _path
    _path = path


def memory_path() -> str:
    return _path or os.path.join(os.path.expanduser("~"), ".jig2d3d", "ten_phu.json")


def _key(code: str) -> str:
    return code.strip().casefold()


def _load() -> dict[str, str] | None:
    """None: file có nhưng đọc không được -> không ghi đè lên."""
    try:
        with open(memory_path(), encoding="utf-8") as f:
            data = json.load(f)
        return {str(k): str(v) for k, v in data.items()}
    except FileNotFoundError:
        return {}
    except (ValueError, AttributeError):          # hỏng: cất '.hong' rồi nhớ lại từ đầu
        safe_file.keep_broken(memory_path())
        return {}
    except OSError:
        logging.getLogger("jig2d3d").warning("Không đọc được %s", memory_path(), exc_info=True)
        return None


def _save(data: dict[str, str]):
    path = memory_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        safe_file.write_json(path, data)
    except OSError:
        logging.getLogger("jig2d3d").warning("Không ghi được %s", path, exc_info=True)


def remember(codes, alias: str):
    """Người dùng vừa gõ / xoá tên phụ cho các mã này."""
    data = _load()
    new = {_key(c): alias for c in codes if c.strip()}
    if data is not None and any(data.get(k) != v for k, v in new.items()):
        _save({**data, **new})


def recall(asm):
    """Điền tên phụ đã nhớ vào bộ lắp ghép; tên đã điền ở bản vẽ mà bộ nhớ chưa có thì nhớ luôn."""
    data = _load()
    if data is None:
        return
    changed = False
    items = [(p, p.bn.code) for p in asm.parts] + [(r, r.code) for r in asm.extra if not r.block]
    for obj, code in sorted(items, key=lambda it: not it[0].alias):     # học từ dòng đã có tên trước
        k = _key(code)
        if not k:
            continue
        if k not in data and drop_height(k) in data:     # mã vừa được gắn thêm đuôi '_h..'
            obj.alias = data[drop_height(k)]
        if k in data:
            obj.alias = data[k]
        elif obj.alias:
            data[k] = obj.alias
            changed = True
    if changed:
        _save(data)
