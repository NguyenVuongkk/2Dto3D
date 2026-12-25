"""Hình chiếu đứng của bộ lắp ghép: chỉnh chiều cao linh kiện bằng cách kéo block trong CAD.

Phần mềm xuất mỗi linh kiện thành 1 block 'HC_<tên block gốc>~<mã hình>~<handle>' đang nằm đúng chiều cao.
Người dùng chép các block này vào bản vẽ gốc (ngoài khung 'lapghep') rồi kéo lên / xuống. Khi dựng lại:

- Chiều cao trên hình chiếu LUÔN thắng chiều cao suy ra từ tên block.
- Chỉ lấy độ cao điểm chèn so với block của tấm BASE; vị trí ngang, góc xoay và nội dung block bị bỏ qua
  (XY luôn theo bản vẽ gốc).
- Linh kiện không có trong hình chiếu thì theo tên block như cũ.

Điểm chèn của block = đáy linh kiện. Đuôi tên ghi handle của (các) block gốc để phân biệt nhiều lần chèn cùng
tên, không phụ thuộc XDATA (CAD nào chép cũng giữ tên block); handle không còn thì khớp theo tên.
"""
from __future__ import annotations

import hashlib

import ezdxf
import numpy as np
from shapely.geometry import LineString
from shapely.ops import linemerge, unary_union

from .bom import drop_height
from .model import VIEW_PREFIX, Issue

LAYER = "HC_NET"
GAP = 30.0            # khoảng cách từ mép dưới mặt bằng xuống hình chiếu (mm)
Z_TOL = 0.01


def _segments(verts, tris) -> list[tuple]:
    """Nét của linh kiện nhìn từ phía trước (-Y): cạnh gấp từ 30° và đường bao mặt cong. Toạ độ (x, z)."""
    n = np.cross(verts[tris[:, 1]] - verts[tris[:, 0]], verts[tris[:, 2]] - verts[tris[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    front = n[:, 1] < -1e-6
    owner: dict[tuple, list] = {}
    for k, t in enumerate(tris):
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            owner.setdefault((min(a, b), max(a, b)), []).append(k)
    out = set()
    for (a, b), ks in owner.items():
        if len(ks) == 2 and float(n[ks[0]] @ n[ks[1]]) > 0.866 and front[ks[0]] == front[ks[1]]:
            continue
        p = tuple(round(float(v), 3) for v in verts[a, [0, 2]])
        q = tuple(round(float(v), 3) for v in verts[b, [0, 2]])
        if p != q:
            out.add((min(p, q), max(p, q)))
    return sorted(out)


def signature(part) -> str:
    """Mã hình của linh kiện: hình dạng đổi thì mã đổi (CAD không dùng lại định nghĩa block cũ)."""
    size = np.round(part.verts.max(axis=0) - part.verts.min(axis=0), 1) + 0.0
    xz = sorted({tuple(v) for v in (np.round(part.verts[:, [0, 2]], 1) + 0.0).tolist()})
    return hashlib.sha1(repr((size.tolist(), xz)).encode()).hexdigest()[:4]


def _lines(segs) -> list:
    """Gộp đoạn trùng / nối đuôi nhau thành đường gấp khúc cho gọn."""
    u = unary_union([LineString(s) for s in segs])
    if u.geom_type == "MultiLineString":
        u = linemerge(u)
    return [list(g.simplify(0.005).coords) for g in getattr(u, "geoms", [u])]


def export_front_view(asm, path: str) -> int:
    """Ghi DXF hình chiếu đứng của cả bộ. Trả về số block đã chèn."""
    if not asm.parts:
        raise ValueError("Bộ lắp ghép không có linh kiện nào.")
    doc = ezdxf.new("R2018", units=4)
    doc.layers.new(LAYER, dxfattribs={"color": 8})
    msp = doc.modelspace()
    # cùng toạ độ X với bản vẽ gốc, nằm dưới mặt bằng: dán "đúng toạ độ gốc" trong CAD là thẳng cột
    base_y = min(p.plate.bounds[1] for p in asm.parts) - GAP - max(p.z1 for p in asm.parts)

    groups: dict[tuple, tuple] = {}      # các lần chèn che khít nhau trên hình đứng -> 1 block, kéo là đi cùng
    for p in asm.parts:
        key = (p.block, signature(p), round(float(p.x0), 2), round(float(p.z0), 3))
        groups.setdefault(key, (p, []))[1].append(p.handle)

    for (block, sig, x, z), (part, handles) in groups.items():
        name = f"{VIEW_PREFIX}{block}~{sig}~{'-'.join(handles)}"
        blk = doc.blocks.new(name)
        for line in _lines(_segments(part.verts, part.tris)):
            blk.add_lwpolyline(line, dxfattribs={"layer": LAYER})
        msp.add_blockref(name, (float(part.x0), base_y + z), dxfattribs={"layer": LAYER})
    doc.saveas(path)
    return len(groups)


def _entry(ins) -> tuple[str, str, set, float]:
    """(tên block gốc, mã hình, handle các block gốc, độ cao điểm chèn) của 1 block hình chiếu."""
    fields = ins.dxf.name[len(VIEW_PREFIX):].rsplit("~", 2)
    source, sig, handles = fields if len(fields) == 3 else (fields[0], "", "")
    return source.lower(), sig.lower(), set(handles.upper().split("-")) - {""}, float(ins.ocs().to_wcs(ins.dxf.insert).y)


def _heights(entries) -> list[float]:
    out: list[float] = []
    for *_, y in sorted(entries, key=lambda e: e[3]):
        if not out or y - out[-1] > Z_TOL:
            out.append(y)
    return out


def read_view_heights(asm, view_inserts: list):
    """Gán AsmPart.view_z (đáy linh kiện so với đáy BASE) theo các block hình chiếu trong bản vẽ."""
    for p in asm.parts:
        p.view_z = None
    if not view_inserts:
        return
    add = asm.read_issues.append
    entries = [_entry(i) for i in view_inserts]

    def matching(p):
        name = p.block.lower()
        same = ([e for e in entries if e[0] == name]     # hình chiếu xuất trước khi gắn đuôi '_H..' vẫn dùng được
                or [e for e in entries if drop_height(e[0]) == drop_height(name)])
        return [e for e in same if p.handle.upper() in e[2]] or same

    base = next((p for p in asm.parts if p.tier == 0 and p.bn.pos == "BASE"), None)      # BASE của bộ chính
    zero = _heights(matching(base)) if base is not None else []
    if len(zero) != 1:
        add(Issue("error", "Hình chiếu đứng thiếu block của tấm BASE (hoặc có 2 block BASE khác độ cao) nên "
                           "không đo được chiều cao, đang dùng chiều cao theo tên block."))
        return

    missing, stale = [], set()
    for p in asm.parts:
        hit = matching(p)
        if not hit:
            missing.append(p.block)
            continue
        ys = _heights(hit)
        if len(ys) > 1:
            add(Issue("error", f"Hình chiếu đứng có nhiều block '{p.block}' ở độ cao khác nhau, không biết lấy "
                               "block nào: đang dùng chiều cao theo tên block."))
            continue
        p.view_z = round(ys[0] - zero[0], 3) + 0.0
        sig = signature(p)
        if all(e[1] and e[1] != sig for e in hit):
            stale.add(p.block)
    gone = {drop_height(e[0]) for e in entries} - {drop_height(p.block.lower()) for p in asm.parts}
    if missing:
        add(Issue("warning", f"Không có trong hình chiếu đứng, lấy chiều cao theo tên block: "
                             f"{', '.join(sorted(set(missing)))}."))
    if stale or gone:
        names = ", ".join(sorted(stale | gone))
        add(Issue("warning", f"Hình chiếu đứng đã cũ so với bản vẽ ({names}): nên xuất lại và thay block."))
    used = sum(p.view_z is not None for p in asm.parts)
    add(Issue("info", f"Chiều cao {used}/{len(asm.parts)} linh kiện lấy theo hình chiếu đứng."))
