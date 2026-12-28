"""Lệnh của cửa sổ Thiết kế 3D. Mỗi lệnh là 1 `Cmd`; cửa sổ chính tạo cho nó 1 QAction ở `window.acts[key]`, mọi nơi gọi lệnh
(thanh lệnh, vòng chuột phải, thanh nổi, phím S, menu chuột phải) đều dùng chung QAction đó.

Bố cục 1 thanh lệnh là tuple: khoá lệnh -> 1 nút; tuple con -> nút có mũi tên thả xuống (lệnh đầu là mặc định); None -> vạch ngăn.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Cmd:
    key: str
    icon: str
    text: str                               # tiếng Việt, có bản dịch
    tip: str
    run: Callable                           # run(window)
    check: bool = False                     # nút giữ trạng thái (công cụ vẽ đang dùng)
