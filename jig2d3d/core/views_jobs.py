"""Việc nặng của 'Hình chiếu ghép', chạy trong TIẾN TRÌNH RIÊNG để cửa sổ không bị 'Không phản hồi'.

Phải là tiến trình chứ không phải luồng: OpenCascade giữ khoá Python suốt 1 phép khối (hàng chục giây).
Khối 3D ở lại tiến trình này (_STATE); giao diện chỉ nhận dữ liệu thường (lưới tam giác, chữ, số).
"""
from __future__ import annotations

import os
import sys

from . import views
from .step import save_step
from .step_part import _mesh

_STATE: dict = {"solids": {}, "parts": {}}


def init():
    for name in ("stdout", "stderr"):           # pythonw.exe: không có bảng đen
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))


def export(files: list[str], orients: list[str], out: str):
    solids = views.load_solids(files, orients)
    views.export_views(solids, out)
    _STATE["solids"] = dict(solids)


def forget():
    """DXF khác: không còn biết khối gốc."""
    _STATE["solids"] = {}


def rebuild(path: str) -> list[dict]:
    _STATE["parts"] = {}
    parts = views.rebuild(path)
    _STATE["parts"] = {p.name: p for p in parts}
    return [{"name": p.name, "views": p.views, "size": p.size, "notes": p.notes, "mesh": _mesh(p.shape),
             "has_original": p.name in _STATE["solids"]} for p in parts]


def compare(name: str) -> dict:
    d = views.compare(_STATE["solids"][name], _STATE["parts"][name].shape)
    out = {"same": d.same, "failed": d.failed, "missing": d.missing, "extra": d.extra, "rebuilt": d.rebuilt,
           "original": d.original, "shapes": []}
    if not d.same and not d.failed:
        for shape, volume, color in ((d.missing_shape, d.missing, "#d33"), (d.extra_shape, d.extra, "#f80")):
            if volume >= views.MIN_DIFF:
                out["shapes"].append((_mesh(shape), color))
    return out


def save(folder: str) -> list[str]:
    done = []
    for part in _STATE["parts"].values():
        fn = os.path.join(folder, part.name + "_dunglai.step")
        save_step(fn, part.shape, part.name)
        done.append(fn)
    return done


def sample(out: str):
    views.make_sample(out)
