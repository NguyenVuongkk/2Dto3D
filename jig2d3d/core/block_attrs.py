"""Vật liệu ghi trong thuộc tính (ATTRIB) của block linh kiện – quyết định ngay trong CAD, không chọn ở bảng BOM.

Thuộc tính có tag 'Vật-liệu' (không phân biệt dấu, hoa thường, gạch nối / gạch dưới / khoảng trắng: VAT-LIEU,
VAT_LIEU, Vật liệu…). Thứ tự lấy chữ:
1. giá trị thuộc tính của lần chèn (INSERT) – ô Value trong Enhanced Attribute Editor;
2. giá trị mặc định của ATTDEF trong định nghĩa block;
3. dòng Prompt của ATTDEF – chỉ nhận khi trùng tên 1 vật liệu trong danh sách (Prompt thường là câu hỏi).
Tên đối chiếu với danh sách vật liệu (Cài đặt → Vật liệu) bỏ dấu, hoa thường, khoảng trắng và dấu câu.
"""
from __future__ import annotations

import re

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
    return tag_value(doc, insert, TAG_KEY, prompt_ok=match_material)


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
