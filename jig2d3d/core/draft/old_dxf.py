"""Mở DXF trước R2007 (chữ ghi theo bảng mã, ngoài bảng mã thì thành \\U+XXXX) và nâng lên R2010 để lưu bằng UTF-8.

ezdxf để nguyên các mã \\U+XXXX, còn chữ mới thêm mà bảng mã không có thì ghi sai hẳn ("ô" trong bảng mã 936 thành \\xf4).
Ở đây giải mã trên nội dung file trước khi ezdxf đọc: tên layer, block ở mọi chỗ đổi như nhau nên không đứt liên kết, và
không phải duyệt từng nét."""
from __future__ import annotations

import io
import re
import unicodedata

import ezdxf
from ezdxf.document import Drawing
from ezdxf.filemanagement import dxf_file_info
from ezdxf.lldxf.encoding import decode_mif_to_unicode
from ezdxf.lldxf.tagger import binary_tags_loader
from ezdxf.lldxf.types import DXFTag
from ezdxf.lldxf.validator import binary_dxf_info, is_binary_dxf_file, is_dxf_file

UTF8_FROM = "AC1021"            # từ R2007 DXF luôn là UTF-8
_CODE = re.compile(r"\\U\+([Dd][89ABab][0-9A-Fa-f]{2})\\U\+([Dd][C-Fc-f][0-9A-Fa-f]{2})"       # 1 chữ ghi thành 2 nửa
                   r"|\\U\+([0-9A-Fa-f]{4})|\\M\+[1-5][0-9A-Fa-f]{4}")
_LOST = re.compile("[\udc80-\udcff]")       # byte không có trong bảng mã (surrogateescape)


def read(path: str) -> tuple[Drawing, str | None]:
    """(tài liệu, đời của file nếu đã phải nâng lên R2010). Lỗi như ezdxf.readfile."""
    binary = is_binary_dxf_file(path)
    if not binary and not is_dxf_file(path):
        raise ezdxf.DXFStructureError(f"{path} không phải DXF")
    if binary:
        with open(path, "rb") as fh:
            data = fh.read()
        info = binary_dxf_info(data)
    else:
        info = dxf_file_info(path)
    if info.version >= UTF8_FROM:
        return ezdxf.readfile(path), None
    if binary:
        doc = Drawing.load(_decoded(binary_tags_loader(data), info.encoding))
    else:
        with open(path, "rt", encoding=info.encoding, errors="surrogateescape") as fh:
            doc = ezdxf.read(io.StringIO(_decode(fh.read(), info.encoding)))
    doc.filename = path
    if doc.dxfversion == "AC1009":
        doc.create_all_arrow_blocks()       # ezdxf chỉ tự làm khi nâng R13 / R14
    doc.dxfversion = "AC1024"
    return doc, info.release


def _decoded(tags, encoding: str):
    for tag in tags:
        if isinstance(tag.value, str) and ("\\" in tag.value or not tag.value.isascii()):
            tag = DXFTag(tag.code, _decode(tag.value, encoding))
        yield tag


def _decode(text: str, encoding: str) -> str:
    text = _LOST.sub(lambda m: chr(ord(m[0]) - 0xDC00), text)       # để nguyên thì file UTF-8 ghi ra bị hỏng
    if encoding == "cp1258":
        text = unicodedata.normalize("NFC", text)                   # bảng mã tiếng Việt ghi dấu thanh rời
    return _CODE.sub(_char, text)


def _char(m: re.Match) -> str:
    if m[1]:
        return chr(0x10000 + ((int(m[1], 16) - 0xD800) << 10) + int(m[2], 16) - 0xDC00)
    c = chr(int(m[3], 16)) if m[3] else decode_mif_to_unicode(m[0])
    # chữ ASCII viết bằng mã (\U+005C là '\', \U+000A là xuống dòng) mà giải ra thì thành lệnh của MTEXT hoặc vỡ file
    return c if len(c) == 1 and c >= "\xa0" and not "\ud800" <= c <= "\udfff" else m[0]
