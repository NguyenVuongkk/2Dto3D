"""Hình chiếu đứng của bộ lắp ghép: chỉnh chiều cao linh kiện bằng cách kéo block trong CAD.

Phần mềm xuất mỗi linh kiện thành 1 block 'HC_<tên block gốc>~<mã hình>~<handle>' đang nằm đúng chiều cao.
Người dùng chép các block này vào bản vẽ gốc (ngoài khung 'lapghep') rồi kéo lên / xuống. Khi dựng lại:

- Chiều cao trên hình chiếu LUÔN thắng chiều cao suy ra từ tên block.
- Chỉ lấy độ cao điểm chèn so với block của tấm BASE; vị trí ngang, góc xoay và nội dung block bị bỏ qua
  (XY luôn theo bản vẽ gốc).
- Linh kiện không có trong hình chiếu thì theo tên block như cũ.

Điểm chèn của block = đáy linh kiện. Đuôi tên ghi handle của (các) block gốc để phân biệt nhiều lần chèn cùng
tên, không phụ thuộc XDATA (CAD nào chép cũng giữ tên block); handle không còn thì khớp theo tên.

Hình chiếu CHỈ ĐỂ XEM (`export_side_views`: trước / sau / trái / phải) dùng block 'XEM_…': bộ đọc bản vẽ bỏ qua hoàn
toàn các block này nên chép vào bản vẽ hay kéo lên xuống không đổi chiều cao lắp.
"""
from __future__ import annotations

import hashlib

import ezdxf
import numpy as np
from ezdxf.enums import TextEntityAlignment
from shapely.geometry import LineString
from shapely.ops import linemerge, unary_union

from .bom import drop_height
from .model import LOOK_PREFIXES, VIEW_PREFIX, Issue

LAYER = "HC_NET"
LOOK_LAYER, TEXT_LAYER = "XEM_NET", "XEM_CHU"      # hình chiếu chỉ để xem
GAP = 30.0            # khoảng cách từ mép dưới mặt bằng xuống hình chiếu (mm)
Z_TOL = 0.01


def _segments(verts, tris, near: bool = False) -> list[tuple]:
    """Nét của linh kiện nhìn từ phía trước (-Y): cạnh gấp từ 30° và đường bao mặt cong. Toạ độ (x, z).
    near: bỏ cạnh chỉ thuộc các mặt quay lưng lại (nét khuất phía sau linh kiện)."""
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
        if near and not front[ks].any():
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


# hướng nhìn -> (tên block, chữ dưới hình, phép xoay đưa hướng đó về nhìn từ phía trước)
SIDES = {
    "FRONT": (LOOK_PREFIXES[0], "HÌNH CHIẾU ĐỨNG - TRƯỚC", ((1, 0, 0), (0, 1, 0), (0, 0, 1))),
    "BACK": (LOOK_PREFIXES[1], "HÌNH CHIẾU ĐỨNG - SAU", ((-1, 0, 0), (0, -1, 0), (0, 0, 1))),
    "LEFT": (LOOK_PREFIXES[2], "HÌNH CHIẾU CẠNH - TRÁI", ((0, -1, 0), (1, 0, 0), (0, 0, 1))),
    "RIGHT": (LOOK_PREFIXES[3], "HÌNH CHIẾU CẠNH - PHẢI", ((0, 1, 0), (-1, 0, 0), (0, 0, 1))),
}


def export_side_views(asm, path: str, sides=tuple(SIDES)) -> int:
    """Ghi DXF hình chiếu chỉ để xem, mỗi linh kiện đang hiện 1 block; các hình xếp thành hàng ngang, cùng cao độ.
    Trả về số block đã chèn."""
    parts = [p for p in asm.parts if p.shown]
    if not parts:
        raise ValueError("Bộ lắp ghép không có linh kiện nào.")
    doc = ezdxf.new("R2018", units=4)
    doc.layers.new(LOOK_LAYER, dxfattribs={"color": 7})
    doc.layers.new(TEXT_LAYER, dxfattribs={"color": 3})
    doc.styles.new("XEM_CHU", dxfattribs={"font": "arial.ttf"})
    msp = doc.modelspace()
    x, n = 0.0, 0
    bottom = min(p.z0 for p in parts)
    for side in sides:
        prefix, title, turn = SIDES[side]
        m = np.array(turn, float)
        names: dict[tuple, str] = {}            # linh kiện giống nhau dùng chung 1 định nghĩa block
        placed = []
        for p in parts:
            verts = np.asarray(p.verts, float) @ m.T
            lo, hi = verts.min(axis=0), verts.max(axis=0)
            at = m @ np.array([p.x0, p.y0, p.z0]) + lo
            key = (p.block, id(p.verts))
            if key not in names:
                k = sum(b == p.block for b, _ in names)
                names[key] = f"{prefix}{p.block}" + (f"~{k + 1}" if k else "")      # cùng tên nhưng xoay khác
                blk = doc.blocks.new(names[key])
                for line in _lines(_segments(verts - lo, np.asarray(p.tris), near=True)):
                    blk.add_lwpolyline(line, dxfattribs={"layer": LOOK_LAYER})
            placed.append((names[key], at[0], at[2], at[0] + hi[0] - lo[0]))
        left, right = min(q[1] for q in placed), max(q[3] for q in placed)
        for name, u, z, _ in placed:
            msp.add_blockref(name, (x + u - left, z), dxfattribs={"layer": LOOK_LAYER})
        size = max(3.5, (right - left) / 40)
        msp.add_text(title, height=size, dxfattribs={"layer": TEXT_LAYER, "style": "XEM_CHU"}).set_placement(
            (x + (right - left) / 2, bottom - 2.5 * size), align=TextEntityAlignment.MIDDLE_CENTER)
        x += (right - left) * 1.15 + 2 * GAP
        n += len(placed)
    doc.saveas(path)
    return n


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
