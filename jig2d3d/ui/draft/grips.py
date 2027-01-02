"""Nút nắm của nét đang chọn: chỗ nào nắm được, kéo tới đâu thì nét thành hình gì."""
from __future__ import annotations

from typing import NamedTuple

import numpy as np
from ezdxf.entities import DXFEntity

from ...core import sketch_geo as sk
from ...core.draft import edits as ed
from ...core.draft import shapes as sh
from ...core.draft.document import Draft
from ...core.draft.space import Space

MAX_ENTITIES = 200              # chọn nhiều hơn thì không hiện nút nắm (như AutoCAD)


class Grip(NamedTuple):
    entity: DXFEntity
    kind: str                   # "vertex": dời 1 đỉnh | "radius": đổi bán kính | "move": dời cả nét
    point: tuple
    index: int = 0              # đỉnh thứ mấy


def grips_of(e: DXFEntity) -> list[Grip]:
    cur = sh.curve_of(e)
    if cur is None:                                         # điểm chèn của block, chữ; tâm ellipse
        kind = {"ELLIPSE": "CEN", "INSERT": "END", "TEXT": "END", "MTEXT": "END"}.get(e.dxftype())
        return [Grip(e, "move", c[1]) for c in sh.snap_curves(e) if c[0] == kind]
    if cur[0] == "W":
        return [Grip(e, "vertex", v[:2], k) for k, v in enumerate(cur[1])]
    if cur[0] == "C":
        return [Grip(e, "move", cur[1])] + [Grip(e, "radius", sk.polar(cur[1], cur[2], k * sk.TAU / 4)) for k in range(4)]
    return [Grip(e, "vertex", p, k) for k, p in enumerate(sk.ends(cur))] + [Grip(e, "move", sk.at(cur, 0.5))]


def reshaped(grip: Grip, p) -> tuple:
    """Hình của nét khi kéo nút "vertex" hoặc "radius" tới p; không được thì SketchError."""
    cur = sh.curve_of(grip.entity)
    if grip.kind == "radius":
        r = sk.dist(cur[1], p)
        if r < ed.TINY:
            raise sk.SketchError("Bán kính phải lớn hơn 0.")
        return "C", cur[1], r
    count = len(cur[1]) if cur[0] == "W" else 2
    new = ed._stretched(cur, [k == grip.index for k in range(count)], sk.sub(p, grip.point))
    if new[0] != "W" and sk.length(new) < ed.TINY:
        raise sk.SketchError("Hai điểm trùng nhau.")
    return new


def preview(space: Space, grip: Grip, p) -> list:
    """Hình tạm khi đang kéo, cùng dạng với `Ask.preview`."""
    if grip.kind == "move":
        return [pts + np.subtract(p, grip.point) for pts in space.outline(grip.entity.dxf.handle)]
    try:
        return [reshaped(grip, p)]
    except sk.SketchError:
        return []


def drag(draft: Draft, grip: Grip, p) -> None:
    """Kéo nút tới p (gọi trong `draft.step`)."""
    if grip.kind == "move":
        ed.move(draft, [grip.entity], sk.sub(p, grip.point))
        return
    new = reshaped(grip, p)
    draft.change(grip.entity)
    sh.write_curve(grip.entity, new)
