"""Tìm thứ không còn nét nào dùng trong bản vẽ: block, layer, kiểu nét, kiểu chữ, kiểu dim (lệnh PURGE).

Đi từ các nét đang có (mọi layout), qua block chúng chèn, tới bảng thông số. Không đếm trên kho đối tượng của ezdxf: nét vừa xoá còn nằm
ở đó để hoàn tác. Gặp loại đối tượng ezdxf không hiểu thì mọi tên, mọi mã nó nhắc tới đều coi là đang dùng: thà sót còn hơn xoá nhầm."""
from __future__ import annotations

from dataclasses import dataclass, field

from ezdxf.blkrefs import all_pointer_handles, generic_handles
from ezdxf.entities import DXFTagStorage, XRecord
from ezdxf.protocols import referenced_blocks

from .document import Draft

NAMED = ("layer", "linetype", "style", "dimstyle", "dimtxsty", "dimltype", "dimltex1", "dimltex2", "style_name")
ALWAYS = {"0", "defpoints", "bylayer", "byblock", "continuous", "standard", "annotative"}
HEADER = ("$CLAYER", "$CELTYPE", "$TEXTSTYLE", "$DIMSTYLE", "$DIMTXSTY", "$DIMLTYPE", "$DIMLTEX1", "$DIMLTEX2")
TEXT_CODES = {1, 2, 3, 300, 301, 302, 303, 304}     # nội dung chữ: trùng tên layer không có nghĩa là dùng layer đó


@dataclass
class Unused:
    blocks: list[str] = field(default_factory=list)
    layers: list[str] = field(default_factory=list)
    linetypes: list[str] = field(default_factory=list)
    styles: list[str] = field(default_factory=list)
    dimstyles: list[str] = field(default_factory=list)

    def only(self, *kinds: str) -> Unused:
        return Unused(**{k: getattr(self, k) for k in kinds})

    def __bool__(self):
        return any(vars(self).values())


class _Used:
    def __init__(self, doc):
        self.doc = doc
        self.names: set[str] = set()
        self.handles: set[str] = set()

    def see(self, e) -> None:
        dxf = e.dxf
        for key, value in dxf.all_existing_dxf_attribs().items():
            if isinstance(value, str):
                if key in NAMED:
                    self.names.add(value.casefold())
                elif key.endswith("_handle") or key.endswith("_record"):
                    self.handles.add(value)
        self.handles.update(generic_handles(e))
        self.handles.update(h for h in referenced_blocks(e) if h)
        if isinstance(e, XRecord):
            self.handles.update(all_pointer_handles(e.tags))
        elif isinstance(e, DXFTagStorage):
            for tags in e.xtags.subclasses:
                for code, value in tags:
                    if isinstance(value, str) and code not in TEXT_CODES:
                        self.names.add(value.casefold())
                        self.handles.add(value)
        for lt in getattr(e, "elements", None) or () if e.dxftype() == "MLINESTYLE" else ():
            self.names.add(str(lt.linetype).casefold())
        if e.dxftype() == "VIEWPORT":
            self.names.update(n.casefold() for n in e.frozen_layers)
        if e.dxftype() == "LTYPE":
            self.handles.update(str(v) for c, v in e.pattern_tags.tags if c == 340)
        if hasattr(e, "process_sub_entities"):              # ATTRIB, VERTEX, SEQEND
            e.process_sub_entities(self.see)

    def has(self, entry) -> bool:
        return entry.dxf.name.casefold() in self.names or entry.dxf.handle in self.handles


def unused(draft: Draft) -> Unused:
    doc = draft.doc
    used = _Used(doc)
    for name in HEADER:
        used.names.add(str(doc.header.get(name, "")).casefold())
    for name in ("$DIMBLK", "$DIMBLK1", "$DIMBLK2", "$DIMLDRBLK"):
        block = doc.blocks.get(str(doc.header.get(name, "") or ""))
        if block is not None:
            used.handles.add(block.block_record_handle)

    # block: đi từ các layout, mở dần những block được nhắc tới
    left = {b.block_record_handle: b for b in doc.blocks}
    roots = [h for h, b in left.items() if b.is_any_layout]
    for o in doc.objects:
        used.see(o)
    for table in (doc.dimstyles, doc.block_records):
        for entry in table:
            used.handles.update(generic_handles(entry))
            used.handles.update(h for h in referenced_blocks(entry) if h)
    todo = [left.pop(h) for h in roots]
    while todo:
        for b in todo:
            for e in (b.block, b.endblk, *b):
                if e is not None:
                    used.see(e)
        todo = [left.pop(h) for h in list(left) if h in used.handles]
    out = Unused(blocks=sorted(b.name for b in left.values()))

    def spare(table) -> list:
        return [x for x in table if x.dxf.name and x.dxf.name.casefold() not in ALWAYS and not used.has(x)]

    gone = spare(doc.dimstyles)
    for entry in set(doc.dimstyles) - set(gone):
        used.see(entry)
    out.dimstyles = sorted(x.dxf.name for x in gone)
    gone = spare(doc.layers)
    for entry in set(doc.layers) - set(gone):
        used.see(entry)
    out.layers = sorted(x.dxf.name for x in gone)
    gone = spare(doc.linetypes)
    for entry in set(doc.linetypes) - set(gone):
        used.see(entry)
    out.linetypes = sorted(x.dxf.name for x in gone)
    out.styles = sorted(x.dxf.name for x in spare(doc.styles))
    return out


def purge(draft: Draft, what: Unused) -> None:
    """Bỏ các thứ trong `what`; gọi trong Draft.step()."""
    doc = draft.doc
    for table, names in ((doc.block_records, what.blocks), (doc.layers, what.layers), (doc.linetypes, what.linetypes),
                         (doc.styles, what.styles), (doc.dimstyles, what.dimstyles)):
        draft.drop_entries(table, names)
