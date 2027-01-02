"""Các tờ cần in: khung vẽ trên layer `banvein` hoặc `khungin` (như lệnh INHL của người dùng), kể cả khung nằm trong block."""
from __future__ import annotations

from .document import Draft
from .shapes import curve_of
from .. import sketch_geo as sk

FRAME_LAYERS = {"banvein", "khungin"}
SAME = 0.5                      # mm – 2 khung trùng nhau tới mức này là 1 tờ
Box = tuple[float, float, float, float]


def _is_frame(e) -> bool:
    return e.dxftype() in ("LWPOLYLINE", "POLYLINE") and e.dxf.layer.casefold() in FRAME_LAYERS


def _holding(doc) -> set[str]:
    """Tên các block có khung bên trong, kể cả ở block lồng."""
    inside, found = {}, set()
    for b in doc.blocks:
        if b.is_any_layout:
            continue
        inside[b.name.casefold()] = {e.dxf.name.casefold() for e in b if e.dxftype() == "INSERT" and e.dxf.hasattr("name")}
        if any(map(_is_frame, b)):
            found.add(b.name.casefold())
    while more := {n for n, kids in inside.items() if n not in found and kids & found}:
        found |= more
    return found


def _boxes(e, holding: set[str], depth: int = 0):
    if _is_frame(e):
        cur = curve_of(e)
        if cur and sk.prims(cur):
            (x0, y0), (x1, y1) = sk.bbox([cur])
            if min(x1 - x0, y1 - y0) > 1:
                yield float(x0), float(y0), float(x1), float(y1)
    elif e.dxftype() == "INSERT" and depth < 8 and e.dxf.get("name", "").casefold() in holding:
        for copy in e.multi_insert() if e.mcount > 1 else (e,):
            for child in copy.virtual_entities():
                yield from _boxes(child, holding, depth + 1)


def frames(draft: Draft, among: list | None = None) -> list[Box]:
    """(x0, y0, x1, y1) từng khung, xếp từng hàng từ trên xuống, trong hàng từ trái sang. among: chỉ xét các nét này."""
    holding = _holding(draft.doc)
    out: list[Box] = []
    for e in draft.entities() if among is None else among:
        for b in _boxes(e, holding):
            if not any(max(abs(p - q) for p, q in zip(a, b)) < SAME for a in out):
                out.append(b)
    return _in_rows(out)


def _in_rows(left: list[Box]) -> list[Box]:
    middle = lambda b: (b[1] + b[3]) / 2                    # noqa: E731
    left, out = sorted(left, key=middle, reverse=True), []
    while left:
        first = left[0]
        row = [b for b in left if abs(middle(b) - middle(first)) <= (first[3] - first[1]) / 2]
        out += sorted(row)
        left = [b for b in left if b not in row]
    return out
