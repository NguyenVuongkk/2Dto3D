"""Báo lỗi người dùng chủ động bỏ qua (họ thấy không phải lỗi), nhớ theo từng bản vẽ.

Lưu ở '<tên DXF>.boqua.json' cạnh bản vẽ. Nhận ra báo lỗi theo mức + nguyên văn: số liệu trong câu đổi
(vd thể tích chạm nhau) thì coi là lỗi mới và hiện lại.

Đối tượng dùng chung: JigModel và Assembly – cả hai có 'issues' (đang hiện) và 'ignored' (đã bỏ qua).
"""
from __future__ import annotations

import json
import os

from . import safe_file

ORDER = {"error": 0, "warning": 1, "info": 2}


def path_for(source: str) -> str:
    return os.path.splitext(source)[0] + ".boqua.json"


def key(issue) -> str:
    return f"{issue.level}|{issue.message}"


def load(source: str) -> set[str]:
    if not source:
        return set()
    path = path_for(source)
    try:
        with open(path, encoding="utf-8") as f:
            keys = {str(k) for k in json.load(f)}
        safe_file.read_ok(path)
        return keys
    except (OSError, ValueError, TypeError) as e:
        safe_file.read_failed(path, e)
        return set()


def _save(source: str, keys: set[str]):
    """Không ghi được (thư mục chỉ đọc) thì ném OSError."""
    if not source:
        return
    path = path_for(source)
    if keys:
        safe_file.write_json(path, sorted(keys))
    elif os.path.exists(path):
        os.remove(path)


def apply(owner, source: str):
    """Chuyển các báo lỗi đã bỏ qua từ owner.issues sang owner.ignored (gọi sau khi phân tích xong)."""
    keys = load(source)
    owner.ignored = [i for i in owner.issues if key(i) in keys]
    owner.issues = [i for i in owner.issues if key(i) not in keys]


def dismiss(owner, source: str, issues: list):
    """Bỏ qua các báo lỗi đã chọn (kể cả những dòng trùng nguyên văn)."""
    keys = {key(i) for i in issues}
    owner.ignored += [i for i in owner.issues if key(i) in keys]
    owner.issues = [i for i in owner.issues if key(i) not in keys]
    _save(source, load(source) | keys)


def restore(owner, source: str):
    """Hiện lại mọi báo lỗi đã bỏ qua của owner."""
    keys = {key(i) for i in owner.ignored}
    owner.issues = sorted(owner.issues + owner.ignored, key=lambda i: ORDER[i.level])
    owner.ignored = []
    _save(source, load(source) - keys)
