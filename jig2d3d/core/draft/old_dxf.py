"""Mở DXF trước R2007 (chữ ghi theo bảng mã, ngoài bảng mã thì thành \\U+XXXX) và nâng lên R2010 để lưu bằng UTF-8.

ezdxf để nguyên các mã \\U+XXXX, còn chữ mới thêm mà bảng mã không có thì ghi sai hẳn ("ô" trong bảng mã 936 thành \\xf4).
Ở đây giải mã trên nội dung file trước khi ezdxf đọc: tên layer, block ở mọi chỗ đổi như nhau nên không đứt liên kết, và
không phải duyệt từng nét."""
from __future__ import annotations

import io
import locale
import re
import unicodedata
from collections.abc import Callable
from functools import partial
from itertools import chain
from types import SimpleNamespace

import ezdxf
from ezdxf.document import Drawing
from ezdxf.entities import Dimension
from ezdxf.filemanagement import dxf_file_info
from ezdxf.lldxf.encoding import decode_mif_to_unicode
from ezdxf.lldxf.tagger import binary_tags_loader
from ezdxf.lldxf.types import DXFTag
from ezdxf.lldxf.validator import binary_dxf_info, is_binary_dxf_file, is_dxf_file
from ezdxf.render.arrows import ARROWS
from ezdxf.tools.codepage import toencoding

UTF8_FROM = "AC1021"            # từ R2007 DXF luôn là UTF-8
BATCH = 1 << 20                 # đọc chừng này chữ 1 lượt
_CODE = re.compile(r"\\U\+([Dd][89ABab][0-9A-Fa-f]{2})\\U\+([Dd][C-Fc-f][0-9A-Fa-f]{2})"       # 1 chữ ghi thành 2 nửa
                   r"|\\U\+([0-9A-Fa-f]{4})|\\M\+[1-5][0-9A-Fa-f]{4}")
_LOST = re.compile("[\udc80-\udcff]")       # byte không có trong bảng mã (surrogateescape)
_CODEPAGE = re.compile(rb"\$DWGCODEPAGE(?:\s+3\s+|\0\x03\0?)([^\s\0]+)")      # file chữ | file nhị phân


def read(path: str, check: Callable[[], None] = lambda: None) -> tuple[Drawing, str | None]:
    """(tài liệu, đời của file nếu đã phải nâng lên R2010). Lỗi như ezdxf.readfile.
    check: gọi đều đặn trong lúc đọc, ném lỗi thì dừng đọc."""
    binary = is_binary_dxf_file(path)
    if not binary and not is_dxf_file(path):
        raise ezdxf.DXFStructureError(f"{path} không phải DXF")
    with open(path, "rb") as fh:
        data = fh.read()
    info = binary_dxf_info(data) if binary else dxf_file_info(path)
    if info.version >= UTF8_FROM:
        if binary:
            return ezdxf.readfile(path), None
        with open(path, encoding=info.encoding, errors="surrogateescape") as fh:
            doc = ezdxf.read(_lines(fh, check))
        doc.filename = path
        return doc, None
    if binary:
        doc = Drawing.load(_binary_tags(data))
    else:
        encoding = _declared(data) or _guess(data)
        text = data.decode(encoding, "surrogateescape").replace("\r\n", "\n").replace("\r", "\n")
        doc = ezdxf.read(_lines(io.StringIO(_decode(text, encoding)), check))
    doc.filename = path
    r12 = doc.dxfversion == "AC1009"
    doc.dxfversion = "AC1024"
    if r12:
        _add_arrows(doc)
    return doc, info.release


def _lines(fh, check: Callable[[], None]) -> SimpleNamespace:
    """Chỗ để ezdxf đọc từng dòng của fh, giữa các lượt có gọi check; không chậm hơn đọc thẳng vì không thêm hàm Python mỗi dòng."""
    def batches():
        while got := fh.readlines(BATCH):
            check()
            yield got
    return SimpleNamespace(readline=partial(next, chain.from_iterable(batches()), ""))


def _declared(data: bytes) -> str | None:
    """Bảng mã file tự khai; không khai hoặc khai thứ không biết: None."""
    m = _CODEPAGE.search(data)
    name = m[1].decode("ascii", "replace") if m else ""
    encoding = toencoding(name)             # không biết thì ezdxf cũng trả về cp1252
    return encoding if encoding != "cp1252" or name.endswith("1252") else None


def _guess(data: bytes) -> str:
    """File không khai bảng mã (phần mềm gerber hay ghi vậy): UTF-8 nếu đúng cú pháp, rồi tới bảng mã của máy này."""
    for encoding in ("utf-8", _ansi()):
        try:
            data.decode(encoding)
            return encoding
        except (UnicodeDecodeError, LookupError):
            pass
    return "cp1252"


def _ansi() -> str:
    return locale.getencoding()


def _binary_tags(data: bytes):
    tags = list(binary_tags_loader(data))
    encoding = _declared(data)
    if encoding is None:                    # ezdxf đã đọc theo cp1252: lấy lại byte gốc để đoán
        raw = [t.value.encode("cp1252", "surrogateescape") if isinstance(t.value, str) else None for t in tags]
        encoding = _guess(b"\n".join(r for r in raw if r is not None))
        tags = [t if r is None or r.isascii() else DXFTag(t.code, r.decode(encoding, "surrogateescape"))
                for t, r in zip(tags, raw)]
    for tag in tags:
        if isinstance(tag.value, str) and ("\\" in tag.value or not tag.value.isascii()):
            tag = DXFTag(tag.code, _decode(tag.value, encoding))
        yield tag


def _add_arrows(doc: Drawing):
    """R12 chỉ ghi tên mũi tên, từ R2000 phải có block: thêm block cho những mũi tên kiểu kích thước hoặc kích thước đang
    dùng. Làm sau khi nâng đời, nếu không block mang nét đời R12 và AutoCAD AUDIT báo lỗi."""
    styles = [(ds, key) for ds in doc.dimstyles for key in ("dimblk", "dimblk1", "dimblk2")]
    names = {ds.dxf.get(key) for ds, key in styles}
    for e in doc.entitydb.values():
        if isinstance(e, Dimension) and e.has_xdata_list("ACAD", "DSTYLE"):
            tags = e.get_xdata_list("ACAD", "DSTYLE")
            names.update(v.value for k, v in zip(tags, tags[1:]) if k.code == 1070 and k.value in (5, 6, 7) and v.code == 1000)
    for name in sorted(filter(None, names)):            # tên rỗng: mũi tên đặc mặc định, không cần block
        arrow = ARROWS.arrow_name(name)
        if arrow and ARROWS.is_acad_arrow(arrow):
            ARROWS.create_block(doc.blocks, arrow)
    for ds, key in styles:
        name = ds.dxf.get(key)
        if name and not ARROWS.is_acad_arrow(name) and name not in doc.blocks:
            ds.dxf.set(key, "")             # trỏ tới block không có: về mũi tên mặc định, để nguyên thì không lưu được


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
