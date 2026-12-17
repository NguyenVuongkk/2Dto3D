"""Kho linh kiện phụ: nhớ các dòng người dùng gõ ở bảng phụ (mã, tên thay thế, vật liệu) để dùng lại cho bản vẽ khác.

Lưu ở ~/.jig2d3d/kho_linh_kien_phu.json, dùng chung mọi bản vẽ. Khoá là mã không phân biệt hoa/thường.
Gặp mã mới thì thêm; mã đã có thì chỉ cập nhật tên thay thế / vật liệu khi người dùng sửa (không bao giờ tự xoá).
"""
from __future__ import annotations

import json
import logging
import os

_path: str | None = None


def set_store_path(path: str | None):
    """Đổi file kho (test dùng để không đụng file thật); None = mặc định."""
    global _path
    _path = path


def store_path() -> str:
    return _path or os.path.join(os.path.expanduser("~"), ".jig2d3d", "kho_linh_kien_phu.json")


def _key(code: str) -> str:
    return code.strip().casefold()


def _load() -> list[dict] | None:
    """None: file có nhưng đọc không được -> không ghi đè lên."""
    try:
        with open(store_path(), encoding="utf-8") as f:
            data = json.load(f)
        return [{"code": str(d["code"]), "alias": str(d.get("alias", "")), "material": str(d.get("material", ""))}
                for d in data if str(d.get("code", "")).strip()]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        logging.getLogger("jig2d3d").warning("Không đọc được %s", store_path(), exc_info=True)
        return None


def _save(items: list[dict]):
    path = store_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)
    except OSError:
        logging.getLogger("jig2d3d").warning("Không ghi được %s", path, exc_info=True)


def entries() -> list[dict]:
    """Các linh kiện trong kho, xếp theo mã."""
    return sorted(_load() or [], key=lambda d: _key(d["code"]))


def remember(code: str, alias: str = "", material: str = "") -> bool:
    """Dòng bảng phụ vừa gõ. Trả về True nếu kho có thay đổi (mã mới hoặc tên / vật liệu khác)."""
    code = code.strip()
    items = _load()
    if not code or items is None:
        return False
    for d in items:
        if _key(d["code"]) == _key(code):
            if (d["alias"], d["material"]) == (alias, material):
                return False
            d["alias"], d["material"] = alias, material
            _save(items)
            return True
    items.append({"code": code, "alias": alias, "material": material})
    _save(items)
    return True


def forget(code: str) -> bool:
    """Xoá khỏi kho (người dùng bấm xoá)."""
    items = _load()
    if items is None:
        return False
    kept = [d for d in items if _key(d["code"]) != _key(code)]
    if len(kept) == len(items):
        return False
    _save(kept)
    return True
