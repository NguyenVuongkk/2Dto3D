"""Chép dán nét trong 1 bản vẽ, giữa các bản vẽ và từ AutoCAD sang: COPYCLIP, CUTCLIP, PASTECLIP.

Nét chép nằm trong 1 tài liệu riêng cùng mọi thứ chúng cần (layer, kiểu nét, kiểu chữ, kiểu kích thước, block lồng nhau), nên sửa
hay đóng bản gốc rồi vẫn dán được. Bản nhận có sẵn layer, kiểu cùng tên thì giữ của nó, như AutoCAD. Riêng block cùng tên mà khác
nội dung thì bản dán đổi tên thành '<tên>_2', không âm thầm dùng hình cũ."""
from __future__ import annotations

from contextlib import contextmanager
from itertools import count

import ezdxf
import numpy as np
from ezdxf import xref
from ezdxf.document import Drawing
from ezdxf.entities import Dimension, DXFEntity, Hatch, Insert, MPolygon, SortEntsTable, is_graphic_entity
from ezdxf.lldxf.tagwriter import TagCollector
from ezdxf.render.arrows import ARROWS

from . import edits as ed
from .command import Ask, Ctx, command, moving, need, select
from .document import Draft
from .space import Space

HANDLES = {5, 105, 480, 481, 1005, *range(320, 370), *range(390, 400)}      # mã nhóm chứa handle: mỗi file một khác
SAME = 6                                    # số lẻ khi so nội dung 2 block
ARROW_KEYS = "dimblk", "dimblk1", "dimblk2", "dimldrblk"


class Clip:
    """Nét đã chép. base: góc trái-dưới, là điểm nằm dưới con trỏ lúc dán."""

    def __init__(self, draft: Draft, space: Space, es: list[DXFEntity]):
        source = draft.doc
        self.doc = ezdxf.new(source.dxfversion)
        for table in (self.doc.styles, self.doc.dimstyles):         # để lại thì kiểu 'Standard' của bản gốc không vào được
            table.remove("Standard")
        made = _load(es, self.doc)
        for e in made:
            self.doc.modelspace().add_entity(e)
        self.lost = len(es) - len(made)
        self.entities = made
        self.lines = [space.outline(e.dxf.handle) for e in es]
        pts = [p for lines in self.lines for p in lines]
        self.base = tuple(np.concatenate(pts).min(axis=0).tolist()) if pts else (0.0, 0.0)


# ---------------------------------------------------------------- chép giữa 2 tài liệu

class _Copies(xref.LoadingCommand):
    """Chép nét sang tài liệu khác mà chưa đặt vào đâu."""

    def __init__(self, es: list[DXFEntity]):
        self.es, self.made = es, []

    def register_resources(self, registry) -> None:
        for e in self.es:
            registry.add_entity(e, block_key=e.dxf.owner)

    def execute(self, transfer) -> None:
        self.made = [new for e in self.es if (new := transfer.get_entity_copy(e)) is not None and is_graphic_entity(new)]
        db = transfer.registry.source_doc.entitydb
        for copies in transfer.copied_blocks.values():
            for handle, new in copies.items():
                if isinstance(new, Dimension) and db[handle].dxf.hasattr("insert"):
                    new.dxf.insert = db[handle].dxf.insert          # ezdxf bỏ mất chỗ đặt hình của kích thước


def _load(es: list[DXFEntity], target: Drawing) -> list[DXFEntity]:
    """Bản sao của các nét trong `target`, kèm mọi thứ chúng dùng; nét ezdxf không chép được thì thiếu."""
    before = {b.name for b in target.blocks}
    work = _Copies(es)
    loader = xref.Loader(es[0].doc, target)
    loader.add_command(work)
    loader.execute()
    for new in work.made:
        if isinstance(new, (Hatch, MPolygon)):
            new.remove_association()                        # handle đường bao còn theo file cũ: bám nhầm vào nét khác
    used = {new.dxf.geometry for new in target.entitydb.values() if isinstance(new, Dimension)}
    for name in [b.name for b in target.blocks if b.name not in before and b.name.upper().startswith("*D") and b.name not in used]:
        target.blocks.delete_block(name, safe=False)        # mỗi kích thước ezdxf chép hình 2 lần
    for o in target.objects:
        if isinstance(o, SortEntsTable):
            _reset_order(o, target)
    return work.made


def _reset_order(table: SortEntsTable, target: Drawing) -> None:
    """Bảng thứ tự trước / sau của nét trong 1 block: ezdxf chép nguyên handle của file cũ, AutoCAD coi là lỗi."""
    extra = target.entitydb.get(table.dxf.owner)
    record = target.entitydb.get(extra.dxf.owner) if extra is not None else None
    if record is not None and table.dxf.get("block_record_handle") != record.dxf.handle:
        table.clear()                                       # trong block thì vẽ theo thứ tự nét nằm trong file
        table.dxf.block_record_handle = record.dxf.handle


# ---------------------------------------------------------------- block trùng tên

def _anonymous(name: str) -> bool:
    return name.startswith("*")


def _nested(e: DXFEntity) -> str | None:
    """Tên block mà nét dùng."""
    if isinstance(e, Insert):
        return e.dxf.name
    return e.dxf.get("geometry") if isinstance(e, Dimension) else None


def _tags(e: DXFEntity) -> list[tuple]:
    """Nội dung của nét không kể handle và tên block nó dùng."""
    out, skip, named = [], False, _nested(e) is not None
    for tag in TagCollector.dxftags(e):
        code, value = tag.code, tag.value
        if code == 102:                                     # {ACAD_REACTORS … }: chỉ toàn handle
            skip = str(value).startswith("{")
        elif not (skip or code in HANDLES or code == 2 and named):
            out.append((code, _rounded(value)))
    if hasattr(e, "process_sub_entities"):
        e.process_sub_entities(lambda sub: sub.dxftype() != "SEQEND" and out.extend(_tags(sub)))
    return out


def _rounded(value):
    if isinstance(value, float):
        return round(value, SAME) + 0.0
    return tuple(round(v, SAME) + 0.0 for v in value) if hasattr(value, "__iter__") and not isinstance(value, (str, bytes)) else value


class _Names:
    """Tên mà mỗi block của bản chép sẽ mang trong bản vẽ nhận."""

    def __init__(self, src: Drawing, dst: Drawing):
        self.src, self.dst = src.blocks, dst.blocks
        self._final: dict[str, str] = {}

    def renamed(self) -> dict[str, str]:
        """Tên cũ -> tên mới của các block phải đổi tên."""
        names = [b.name for b in self.src if not (b.is_any_layout or _anonymous(b.name))]
        return {name: new for name in names if (new := self.final(name)) != name}

    def final(self, name: str) -> str:
        if name in self._final:
            return self._final[name]
        if name not in self.src or ARROWS.is_acad_arrow(ARROWS.arrow_name(name)):
            return name
        self._final[name] = name                            # block chứa chính nó: không lặp mãi
        self._final[name] = next(new for new in self._tries(name) if self._fits(name, new))
        return self._final[name]

    def _tries(self, name: str):
        yield name
        for n in count(2):
            if f"{name}_{n}" not in self.src:
                yield f"{name}_{n}"

    def _fits(self, name: str, new: str) -> bool:
        return new not in self.dst or self._same(name, new)

    def _same(self, a: str, b: str) -> bool:
        a, b = self.src.get(a), self.dst.get(b)
        if a is None or b is None:
            return a is b
        if len(a) != len(b) or _rounded(a.block.dxf.base_point) != _rounded(b.block.dxf.base_point):
            return False
        return all(_tags(x) == _tags(y) and self._same_nested(_nested(x), _nested(y)) for x, y in zip(a, b))

    def _same_nested(self, a: str | None, b: str | None) -> bool:
        if not a or not b:
            return a == b
        if _anonymous(a) and _anonymous(b):
            return self._same(a, b)
        return self.final(a).lower() == b.lower()


@contextmanager
def _renaming(doc: Drawing, names: dict[str, str]):
    """Đổi tên block trong lúc chép, xong trả lại: bản chép còn dán sang bản vẽ khác."""
    uses = []
    if names:
        new = {old.lower(): name for old, name in names.items()}
        for e, key in [*((e, "name") for e in doc.entitydb.values() if isinstance(e, Insert)),
                       *((style, key) for style in doc.dimstyles for key in ARROW_KEYS)]:
            old = e.dxf.get(key)
            if old and old.lower() in new:
                uses.append((e, key, old))
                e.dxf.set(key, new[old.lower()])
    try:
        for old, name in names.items():
            doc.blocks.rename_block(old, name)
        yield
    finally:
        for old, name in names.items():
            if name in doc.blocks:
                doc.blocks.rename_block(name, old)
        for e, key, old in uses:
            e.dxf.set(key, old)


# ---------------------------------------------------------------- dán

def paste(d: Draft, clip: Clip, shift) -> tuple[list[DXFEntity], dict[str, str]]:
    """Dán các nét, dời đi `shift` -> (nét mới, block phải đổi tên: tên cũ -> tên mới)."""
    layers, names = set(d.doc.layers.entries), _Names(clip.doc, d.doc).renamed()
    with _renaming(clip.doc, names):
        made = _load(clip.entities, d.doc)
    d.adopt_layers(layers)
    for e in made:
        if shift[0] or shift[1]:
            ed._transform(e, ed._matrix(t=shift))
        d.insert(e)
    return made, names


def _take(ctx: Ctx, es: list[DXFEntity]) -> None:
    clip = Clip(ctx.draft, ctx.space, es)
    if clip.lost:
        ctx.say(f"Không chép được {clip.lost} nét thuộc loại phần mềm chưa hiểu.")
    if clip.entities:
        ctx.clipboard.clip = clip
        ctx.say(f"Đã chép {len(clip.entities)} nét.")


@command("COPYCLIP", text="Chép", group="Khác")
def copyclip(ctx: Ctx):
    _take(ctx, (yield from select(ctx, "Chọn nét cần chép", locked=True)))


@command("CUTCLIP", text="Cắt", group="Khác")
def cutclip(ctx: Ctx):
    es = yield from select(ctx, "Chọn nét cần cắt")
    clip = Clip(ctx.draft, ctx.space, es)
    if clip.lost:                                           # cắt đi mà không dán lại được là mất nét
        ctx.say(f"Không chép được {clip.lost} nét thuộc loại phần mềm chưa hiểu.")
        ctx.say("Chưa cắt nét nào.")
        return
    ctx.clipboard.clip = clip

    def remove(d: Draft):
        for e in es:
            d.remove(e)
    ctx.do(remove)
    ctx.say(f"Đã cắt {len(es)} nét.")


@command("PASTECLIP", text="Dán", group="Khác")
def pasteclip(ctx: Ctx):
    clip = ctx.clipboard.clip
    if clip is None:
        ctx.say("Chưa chép nét nào.")
        return
    (x, y), shape = clip.base, moving(clip.lines)

    def place(p) -> None:
        made, names = ctx.do(paste, clip, (p[0] - x, p[1] - y))
        for old, new in names.items():
            ctx.say(f"Block '{old}' khác với block cùng tên trong bản vẽ này, bản dán đổi tên thành '{new}'.")
        hidden = sum(not ctx.space.is_shown(e) for e in made)
        if hidden:
            ctx.say(f"{hidden} nét vừa dán nằm trên layer đang tắt hoặc đóng băng.")

    got = yield from need(ctx, Ask("point", "Điểm đặt góc trái-dưới, hoặc O để dán đúng toạ độ cũ", ("O",),
                                   preview=lambda p: shape(t=(p[0] - x, p[1] - y))), place)
    if got == "O":
        place(clip.base)
