"""Đổi TEXT/MTEXT có chữ Trung (hoặc dùng font SHX tự chế có chữ Việt) thành nét khắc.

Chữ Latin giữ cách vẽ của ezdxf; chữ Trung lấy nét từ font bigfont của bản vẽ (không có thì dùng font TTF).
Cỡ từng loại chữ giữ đúng như trên CAD (kể cả mã \\H), cả dòng nằm chung một đường đáy.
"""
from __future__ import annotations

import re

import numpy as np
from ezdxf.addons import MTextExplode, text2path
from ezdxf.fonts import fonts
from ezdxf.math import Matrix44, Vec3

from .bigfont import BigFont, UniFont

_CJK = re.compile(r"([⺀-鿿豈-﫿＀-￯]+)")
_FALLBACK_TTF = ("simfang.ttf", "simsun.ttc", "msyh.ttc", "ARIALUNI.TTF")
LINE_PITCH = 5 / 3      # khoảng cách dòng MTEXT theo chiều cao chữ


def has_cjk(text: str) -> bool:
    return bool(_CJK.search(text))


def _xy(path) -> list[np.ndarray]:
    out = []
    for sp in path.sub_paths():
        v = np.array([(p.x, p.y) for p in sp.flattening(distance=0.02, segments=3)])
        if len(v) > 1:
            out.append(v)
    return out


def _ttf_glyph(char: str, size: float, style_face) -> tuple[list[np.ndarray], float] | None:
    """Đường bao 1 chữ Hán bằng font TTF, co theo ô chữ '国' cho vừa đúng chiều cao `size`."""
    for face in [style_face] + [fonts.get_font_face(n) for n in _FALLBACK_TTF]:
        try:
            ref = _xy(text2path.make_path_from_str("国", face, size=1.0))
            glyph = _xy(text2path.make_path_from_str(char, face, size=1.0))
        except Exception:
            continue
        if not ref or not glyph:
            continue
        pts = np.vstack(ref)
        lo, hi = pts.min(0), pts.max(0)
        if len(ref) < 3:            # font không có chữ Hán chỉ vẽ ra ô vuông
            continue
        k = size / (hi[1] - lo[1])
        return [(v - (lo[0], lo[1])) * k for v in glyph], (hi[0] - lo[0]) * k * 1.08
    return None


def _line(text: str, latin_face, cap: float, cjk_height: float, big: BigFont | None, missing: set,
          shx: UniFont | None = None):
    """1 dòng chữ, gốc (0, 0) ở mép dưới bên trái -> (đường bao, nét đơn, bề rộng)."""
    outlines, strokes, x = [], [], 0.0
    latin = fonts.make_font(latin_face.filename, cap)
    space = latin.text_width("x x") - latin.text_width("xx")   # bề rộng dấu cách đứng riêng bị tính 0
    for part in _CJK.split(text):
        if not part:
            continue
        if not has_cjk(part) and shx:
            k = cap / shx.height
            for char in part:
                glyph = shx.strokes(char)
                if glyph is None:
                    missing.add(char)
                    x += cap
                    continue
                strokes += [np.array([(px * k + x, py * k) for px, py in s]) for s in glyph]
                x += shx.advance(char) * k
            continue
        if not has_cjk(part):
            word = part.strip(" ")
            lead = len(part) - len(part.lstrip(" "))
            if word:
                x += lead * space
                outlines.append([v + (x, 0) for v in _xy(text2path.make_path_from_str(word, latin_face, size=cap))])
                x += latin.text_width(word) + (len(part) - lead - len(word)) * space
            else:
                x += len(part) * space
            continue
        for char in part:
            glyph = big.strokes(char) if big else None
            if glyph:
                k = cjk_height / big.height
                strokes += [np.array([(px * k + x, py * k) for px, py in s]) for s in glyph]
                x += big.advance(char) * k
                continue
            found = _ttf_glyph(char, cjk_height, latin_face)
            if found:
                outlines.append([v + (x, 0) for v in found[0]])
                x += found[1]
            else:
                missing.add(char)
                x += cjk_height
    return outlines, strokes, x


def _place(groups, m: Matrix44):
    return [np.array([(p.x, p.y) for p in m.transform_vertices(Vec3(px, py) for px, py in v)]) for v in groups]


def _mtext_heights(doc, e) -> tuple[float, float]:
    """(cao chữ Latin, cao chữ Trung) theo các mã đổi cỡ \\H trong MTEXT."""
    latin, cjk = [], []
    name = f"JIG_TMP_H_{e.dxf.get('handle', '0')}"
    if name in doc.blocks:
        doc.blocks.delete_block(name, safe=False)
    blk = doc.blocks.new(name=name)
    try:
        with MTextExplode(blk) as xpl:
            xpl.explode(e, destroy=False)
        for t in blk:
            if t.dxftype() == "TEXT" and t.dxf.text.strip():
                (cjk if has_cjk(t.dxf.text) else latin).append(t.dxf.height)
    finally:
        doc.blocks.delete_block(name, safe=False)
    h = e.dxf.char_height
    return min(latin, default=h), max(cjk, default=h)


def cjk_text_paths(doc, e, big: BigFont | None,
                   shx: UniFont | None = None) -> tuple[list[list[np.ndarray]], list[np.ndarray], set]:
    """TEXT/MTEXT có chữ Trung hoặc dùng font `shx` -> (các nhóm đường bao, các nét đơn, chữ không vẽ được)."""
    try:
        font = doc.styles.get(e.dxf.get("style", "Standard")).dxf.font
    except Exception:
        font = "txt.shx"
    face = fonts.get_font_face(font or "txt.shx")
    missing: set = set()
    outlines, strokes = [], []

    if e.dxftype() == "TEXT":
        h = e.dxf.height
        o, s, width = _line(e.plain_text(), face, h, h, big, missing, shx)
        halign, valign = e.dxf.get("halign", 0), e.dxf.get("valign", 0)
        dx = {1: -width / 2, 2: -width, 4: -width / 2}.get(halign, 0.0)
        dy = -h / 2 if halign == 4 else {2: -h / 2, 3: -h}.get(valign, 0.0)
        m = e.wcs_transformation_matrix()
        outlines = [_place([v + (dx, dy) for v in g], m) for g in o]
        strokes = _place([v + (dx, dy) for v in s], m)
        return outlines, strokes, missing

    cap, cjk_h = _mtext_heights(doc, e)
    lines = e.plain_text(split=True)
    tall = max(cap, cjk_h)      # như CAD: chữ cao nhất quyết định vị trí đường đáy của dòng
    pitch = tall * LINE_PITCH * e.dxf.get("line_spacing_factor", 1.0)
    ap = e.dxf.get("attachment_point", 1) - 1
    total = tall + pitch * (len(lines) - 1)
    first = {0: -tall, 1: total / 2 - tall, 2: total - tall}[ap // 3]
    insert = Vec3(e.dxf.insert)
    m = Matrix44.z_rotate(np.radians(e.get_rotation())) @ Matrix44.translate(insert.x, insert.y, 0)
    for i, text in enumerate(lines):
        o, s, width = _line(text, face, cap, cjk_h, big, missing, shx)
        offset = (-width * (ap % 3) / 2, first - pitch * i)
        outlines += [_place([v + offset for v in g], m) for g in o]
        strokes += _place([v + offset for v in s], m)
    return outlines, strokes, missing
