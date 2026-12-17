"""Vật liệu ghi trong thuộc tính (ATTRIB) của block linh kiện – quyết định ngay trong CAD, không chọn ở bảng BOM.

Thuộc tính có tag 'Vật-liệu' (không phân biệt dấu, hoa thường, gạch nối / gạch dưới / khoảng trắng: VAT-LIEU,
VAT_LIEU, Vật liệu…). Thứ tự lấy chữ:
1. giá trị thuộc tính của lần chèn (INSERT) – ô Value trong Enhanced Attribute Editor;
2. giá trị mặc định của ATTDEF trong định nghĩa block;
3. dòng Prompt của ATTDEF – chỉ nhận khi trùng tên 1 vật liệu trong danh sách (Prompt thường là câu hỏi).
4. lần chèn KHÁC của cùng block ở bất kỳ đâu trong bản vẽ (khung bản vẽ, block cụm…): thuộc tính trong CAD lưu
   riêng từng lần chèn, người dùng thường chỉ điền ở bản trong khung bản vẽ, còn bản nằm trong block cụm ở khung
   'lapghep' vẫn trống. Các lần chèn ghi khác nhau thì lấy chữ ghi nhiều nhất (`material_conflicts` liệt kê để báo).
Tên đối chiếu với danh sách vật liệu (Cài đặt → Vật liệu) bỏ dấu, hoa thường, khoảng trắng và dấu câu.
"""
from __future__ import annotations

import re
from collections import Counter

from .naming_config import normalize
from .materials import DENSITY_MAP

TAG_KEY = "VATLIEU"


def _key(text: str) -> str:
    return re.sub(r"[^0-9A-Z一-鿿]+", "", normalize(text or ""))


def _attr_text(a) -> str:
    try:
        return a.plain_text().strip()
    except Exception:
        return str(a.dxf.get("text", "") or "").strip()


def match_material(text: str) -> str | None:
    """Tên vật liệu trong danh sách khớp với chữ ghi trong CAD; không khớp -> None."""
    k = _key(text)
    if not k:
        return None
    for name in DENSITY_MAP:
        if _key(name) == k:
            return name
    return None


def material_attr(doc, insert) -> str:
    """Chữ vật liệu ghi trên block (rỗng nếu block không có thuộc tính Vật-liệu)."""
    text = tag_value(doc, insert, TAG_KEY, prompt_ok=match_material)
    if text or doc is None:
        return text
    found = _doc_materials(doc).get(insert.dxf.name)
    return found.most_common(1)[0][0] if found else ""


def material_conflicts(doc) -> dict[str, list[str]]:
    """Block có các lần chèn ghi Vật-liệu khác nhau: {tên block: [các chữ, ghi nhiều nhất trước]}."""
    out = {}
    for name, c in _doc_materials(doc).items():
        keys = {}
        for text, _n in c.most_common():
            keys.setdefault(_key(text), text)
        if len(keys) > 1:
            out[name] = list(keys.values())
    return out


def _doc_materials(doc) -> dict:
    """{tên block: Counter(chữ Vật-liệu)} của mọi INSERT trong bản vẽ (cả trong định nghĩa block); nhớ theo doc."""
    cached = getattr(doc, "_jig_materials", None)
    if cached is not None:
        return cached
    out: dict = {}
    for e in doc.entitydb.values():
        if e.dxftype() != "INSERT" or not e.is_alive:
            continue
        for a in e.attribs:
            if _key(a.dxf.get("tag", "")) == TAG_KEY:
                text = _attr_text(a)
                if text:
                    out.setdefault(e.dxf.name, Counter())[text] += 1
                    break
    try:
        doc._jig_materials = out
    except Exception:
        pass
    return out


def qr_attr(doc, insert) -> str:
    """Nội dung khắc QR ghi ở thuộc tính 'QR' của block (rỗng nếu không có)."""
    return tag_value(doc, insert, "QR")


def tag_value(doc, insert, key: str, prompt_ok=None) -> str:
    """Giá trị thuộc tính có tag `key` (đã qua _key): của lần chèn, rồi mặc định của ATTDEF;
    prompt_ok(prompt) đúng thì nhận cả dòng Prompt."""
    for a in getattr(insert, "attribs", None) or ():
        if _key(a.dxf.get("tag", "")) == key:
            text = _attr_text(a)
            if text:
                return text
    block = doc.blocks.get(insert.dxf.name) if doc is not None else None
    for e in block or ():
        if e.dxftype() == "ATTDEF" and _key(e.dxf.get("tag", "")) == key:
            text = _attr_text(e)
            if text:
                return text
            prompt = str(e.dxf.get("prompt", "") or "").strip()
            if prompt_ok is not None and prompt_ok(prompt):
                return prompt
    return ""
