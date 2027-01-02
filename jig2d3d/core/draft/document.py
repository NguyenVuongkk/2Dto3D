"""Bản vẽ đang mở ở Thiết kế 2D: bọc tài liệu ezdxf để mọi thay đổi đều hoàn tác được và lưu không mất dữ liệu.

Nét luôn là chính đối tượng trong tài liệu ezdxf: hoàn tác đổ trạng thái cũ về đúng nét ấy, không tạo nét mới, nên handle
và mọi liên kết tới nét còn nguyên. Mỗi bước là danh sách việc đã làm (`_flip` đổi 1 việc thành việc ngược lại), công bỏ ra
chỉ theo số nét bị đụng tới chứ không theo cỡ bản vẽ."""
from __future__ import annotations

import io
import os
import pickle
import shutil
import time
import unicodedata
from bisect import bisect_left
from contextlib import contextmanager

import ezdxf
from ezdxf.document import Drawing
from ezdxf.entities import DXFEntity, factory, is_graphic_entity
from ezdxf.lldxf.validator import is_valid_layer_name

from . import old_dxf

LOG_MAX = 200_000               # nhật ký thay đổi dài hơn mức này thì bỏ, nơi dùng dựng lại hết

BAD_IN_NAME = {"Cc", "Cs", "Zl", "Zp"}  # loại ký tự không được có trong tên layer: có dấu xuống dòng thì không lưu được file


class DraftError(ValueError):
    """Không làm được; nội dung hiện thẳng cho người dùng."""


# ---------------------------------------------------------------- chép trạng thái nét

class _Pickler(pickle.Pickler):
    """Chép sâu dữ liệu của 1 nét nhưng nét khác và tài liệu mà nó trỏ tới thì giữ nguyên, không chép theo."""

    def __init__(self, fh, refs: list):
        super().__init__(fh, pickle.HIGHEST_PROTOCOL)
        self.refs = refs

    def persistent_id(self, obj):
        if isinstance(obj, (DXFEntity, Drawing)):
            self.refs.append(obj)
            return len(self.refs) - 1
        return None


class _Unpickler(pickle.Unpickler):
    def __init__(self, fh, refs: list):
        super().__init__(fh)
        self.refs = refs

    def persistent_load(self, pid):
        return self.refs[pid]


def _clone(value):
    if value is None or isinstance(value, (str, int, float, bytes, DXFEntity, Drawing)):
        return value
    fh, refs = io.BytesIO(), []
    _Pickler(fh, refs).dump(value)
    fh.seek(0)
    return _Unpickler(fh, refs).load()


def _parts(e: DXFEntity) -> list[DXFEntity]:
    """Nét và những nét con đổi theo nó: ATTRIB, VERTEX, cột MTEXT, hình của kích thước."""
    out = [e]
    if hasattr(e, "process_sub_entities"):
        e.process_sub_entities(lambda sub: out.extend(_parts(sub)))
    if hasattr(e, "get_geometry_block"):
        for sub in e.get_geometry_block() or ():
            out.extend(_parts(sub))
    return out


def _snapshot(e: DXFEntity) -> list[tuple[DXFEntity, dict]]:
    # dxf chỉ chứa giá trị không đổi được nên chép nông là đủ
    return [(x, {k: v.copy(x) if k == "dxf" else _clone(v) for k, v in vars(x).items()}) for x in _parts(e)]


def _swap(saved: list[tuple[DXFEntity, dict]]) -> list[tuple[DXFEntity, dict]]:
    """Đổ trạng thái đã chép về nét -> trạng thái vừa bị thay."""
    now = []
    for e, state in saved:
        now.append((e, vars(e)))
        e.__dict__ = state
        if e.is_alive:                          # nét con bị lệnh sửa huỷ thì có thể đã ra khỏi kho
            e.doc.entitydb[e.dxf.handle] = e
    return now


# ---------------------------------------------------------------- ghi file

def _put(path: str, write):
    """write(tệp tạm) rồi đổi tên đè lên `path` (như safe_file.write_text). Lỗi thì `path` còn nguyên, không để lại tệp tạm."""
    tmp = f"{path}.{os.getpid()}.tmp"
    if len(os.path.abspath(tmp)) >= 260:
        tmp = os.path.join(os.path.dirname(path), f"~{os.getpid()}.tmp")
    try:
        write(tmp)
        for wait in (0.05, 0.1, 0.2, None):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)
    except BaseException as e:
        _discard(tmp)
        if isinstance(e, OSError):
            raise type(e)(e.errno, e.strerror, path) from e     # báo tên file thật, không phải file tạm
        raise


def _discard(path: str):
    try:
        os.remove(path)
    except OSError:
        pass


def _check_color(color: int):
    if not 1 <= color <= 255:
        raise DraftError("Màu layer phải từ 1 đến 255.")


class _Step:
    """1 bước hoàn tác. Mỗi việc trong `ops` là 1 trong các dạng:
    ("add" | "del", nét, số thứ tự), ("edit", nét hoặc layer, trạng thái cũ), ("layer+", layer), ("layer-", layer, có
    đang là layer hiện hành)."""

    def __init__(self, name: str):
        self.name = name
        self.ops: list[tuple] = []
        self.saved: set[DXFEntity] = set()      # nét đã chép trạng thái trong bước này


class Draft:
    def __init__(self, doc: Drawing, path: str | None = None):
        self.doc = doc
        self.path = path
        self.upgraded: str | None = None        # đời cũ của file ("R12", "R2000"…) nếu lúc mở đã nâng lên R2010
        self._msp = doc.modelspace()
        self._msp.purge()
        # nét trong modelspace luôn xếp tăng theo số này: tìm chỗ 1 nét không phải dò cả danh sách
        self._order = {e: n for n, e in enumerate(self._msp)}
        self._next = len(self._order)
        self._undo: list[_Step] = []
        self._redo: list[_Step] = []
        self._open: _Step | None = None
        self._at_save: _Step | None = None      # bước cuối cùng lúc lưu
        self._log: list[tuple[str, bool]] = []  # (handle, còn trong bản vẽ) kể từ rev = _log_from
        self._log_from = 0

    @classmethod
    def new(cls) -> Draft:
        doc = ezdxf.new("R2010")
        doc.units = ezdxf.units.MM
        doc.styles.get("Standard").dxf.font = "arial.ttf"       # font mặc định 'txt' của CAD không có chữ Việt
        return cls(doc)

    @classmethod
    def open(cls, path: str, check=lambda: None) -> Draft:
        """File không đọc được thì ném OSError; đọc được mà nội dung sai thì DraftError. check: xem `old_dxf.read`."""
        with open(path, "rb"):                  # ezdxf báo 'không phải DXF' cũng bằng OSError
            pass
        try:
            doc, upgraded = old_dxf.read(path, check)
        except (OSError, ezdxf.DXFError, ValueError, LookupError, StopIteration) as e:     # file cụt, thiếu dòng
            if isinstance(e, OSError) and e.errno is not None:
                raise
            raise DraftError("Không đọc được file DXF.") from e
        check()
        _add_missing_layers(doc)
        draft = cls(doc, path)
        draft.upgraded = upgraded
        return draft

    # ------------------------------------------------------------ lưu

    def save(self, path: str | None = None) -> None:
        """Lần đầu đè lên 1 file thì giữ bản cũ thành '<tên>.dxf.bak'. Không ghi được: ném OSError, file cũ còn nguyên."""
        self._idle()
        path = path or self.path
        if not path:
            raise DraftError("Bản vẽ chưa có tên file.")
        bak = path + ".bak"
        keep = os.path.exists(path) and not os.path.exists(bak)
        try:
            if keep:
                _put(bak, lambda tmp: shutil.copy2(path, tmp))
            self.write_copy(path)
        except BaseException as e:
            if keep:
                _discard(bak)
            if isinstance(e, OSError):
                raise type(e)(e.errno, e.strerror, path) from e
            raise
        self.path = self.doc.filename = path
        self._at_save = self._undo[-1] if self._undo else None

    def write_copy(self, path: str) -> None:
        """Ghi bản vẽ ra `path`; bản đang mở vẫn là file cũ, vẫn tính là chưa lưu."""
        groups = [(g, g._data) for _, g in self.doc.groups]
        try:
            _put(path, self._write)
        finally:
            for g, data in groups:              # lúc ghi ezdxf bỏ nét đã xoá khỏi nhóm: trả lại để còn hoàn tác
                g._data = data

    def _write(self, tmp: str):
        with open(tmp, "wt", encoding=self.doc.output_encoding, errors="dxfreplace") as fh:
            self.doc.write(fh)
            fh.flush()
            os.fsync(fh.fileno())

    @property
    def dirty(self) -> bool:
        if self._open and self._open.ops:
            return True
        return (self._undo[-1] if self._undo else None) is not self._at_save

    def recovered(self, path: str | None) -> None:
        """Bản này đọc từ bản dự phòng của `path`: tính là bản vẽ của `path`, còn thay đổi chưa lưu."""
        self.path = self.doc.filename = path
        self._at_save = _Step("")                           # không trùng bước nào: hoàn tác về đầu vẫn là chưa lưu

    # ------------------------------------------------------------ bước, hoàn tác

    @contextmanager
    def step(self, name: str):
        """1 bước hoàn tác. Lỗi bên trong thì bản vẽ trở lại như trước bước."""
        self._idle()
        step = self._open = _Step(name)
        try:
            yield
        except BaseException:
            self._turn(step)
            raise
        else:
            if step.ops:
                step.saved.clear()
                self._undo.append(step)
                self._redo.clear()
        finally:
            self._open = None

    @contextmanager
    def _joined(self, name: str):
        """Trong `step` đang mở thì nhập vào đó, không thì là 1 bước riêng."""
        if self._open:
            yield
        else:
            with self.step(name):
                yield

    def mark(self) -> object:
        """Mốc hiện tại của danh sách hoàn tác, cho `merge`."""
        return len(self._undo), self._undo[-1] if self._undo else None

    def reached(self, mark: object) -> bool:
        """Mọi bước làm trước `mark` vẫn còn nguyên, chưa bị hoàn tác."""
        count, last = mark
        return len(self._undo) >= count and (self._undo[count - 1] if count else None) is last

    def merge(self, mark: object, name: str, own: list | None = None) -> None:
        """Gộp các bước làm từ `mark` thành 1 bước tên `name`. own: mốc ngay sau từng bước được gộp; bước khác xen vào giữa (vd
        người dùng tắt 1 layer) giữ riêng, đúng chỗ của nó. Giữa chừng có lưu file thì cũng tách ở đó, để hoàn tác về đúng chỗ
        đã lưu vẫn biết là đã lưu. Đã hoàn tác lùi qua mốc thì không gộp gì."""
        self._idle()
        if not self.reached(mark):
            return
        steps = self._undo[mark[0]:]
        mine = set(steps) if own is None else {last for _, last in own}
        del self._undo[mark[0]:]
        one = None
        for step in steps:
            if step not in mine:
                one = None
                self._undo.append(step)
                continue
            if one is None:
                one = _Step(name)
                self._undo.append(one)
            one.ops += step.ops
            if self._at_save is step:
                self._at_save, one = one, None

    def drop(self) -> None:
        """Bỏ hẳn bước cuối cùng: như `undo` nhưng không làm lại được. Bước đó đã lưu ra file thì bản vẽ tính là chưa lưu."""
        self._idle()
        if self._undo:
            self._turn(self._undo.pop())
            self._redo.clear()                  # các bước đó đứng trên bước vừa bỏ

    def undo(self) -> str | None:
        return self._move(self._undo, self._redo)

    def redo(self) -> str | None:
        return self._move(self._redo, self._undo)

    def _move(self, src: list[_Step], dst: list[_Step]) -> str | None:
        self._idle()
        if not src:
            return None
        step = src.pop()
        self._turn(step)
        dst.append(step)
        return step.name

    def _turn(self, step: _Step):
        step.ops = [self._flip(op) for op in reversed(step.ops)]

    def _flip(self, op: tuple) -> tuple:
        """Làm ngược 1 việc -> việc để làm ngược lại lần nữa."""
        kind, e, *data = op
        if kind == "add":
            self._take(e)
            return "del", e, *data
        if kind == "del":
            e.dxf.owner = self._msp.layout_key
            self._order[e] = data[0]
            self._msp.entity_space.insert(self._index(e), e)
            self._note(e, True)
            return "add", e, *data
        if kind == "edit":
            back = _swap(data[0])
            self._note(e, True)
            return "edit", e, back
        if kind in ("entry-", "entry+"):        # mục của bảng khác layer: block, kiểu nét, kiểu chữ, kiểu dim
            table, = data
            if kind == "entry-":
                table.entries[table.key(e.dxf.name)] = e
            else:
                del table.entries[table.key(e.dxf.name)]
            self._forget_log()
            return "entry+" if kind == "entry-" else "entry-", e, table
        if kind == "objects":                   # đổi cả danh sách đối tượng phụ
            space = self.doc.objects.get_entity_space()
            back = list(space.entities)
            space.entities[:] = data[0]
            return "objects", None, back
        entries = self.doc.layers.entries
        key = self.doc.layers.key(e.dxf.name)
        if kind == "layer+":
            current = self.layer == e.dxf.name
            if current:
                self.layer = "0"
            del entries[key]
            back = "layer-", e, current
        else:
            entries[key] = e
            if data[0] and self.layer == "0":   # người dùng chưa chọn layer khác trong lúc đó
                self.layer = e.dxf.name
            back = "layer+", e
        self._note(e, True)
        return back

    def _idle(self):
        if self._open:
            raise RuntimeError("Đang ở giữa 1 bước.")

    def _step_ops(self) -> list[tuple]:
        if self._open is None:
            raise RuntimeError("Phải gọi trong Draft.step().")
        return self._open.ops

    # ------------------------------------------------------------ thay đổi cho nơi hiển thị

    @property
    def rev(self) -> int:
        return self._log_from + len(self._log)

    def _note(self, e: DXFEntity, alive: bool):
        if e.dxftype() == "LAYER" or len(self._log) >= LOG_MAX:
            self._forget_log()                  # đổi layer là đổi mọi nét trên đó
        else:
            self._log.append((e.dxf.handle, alive))

    def _forget_log(self):
        self._log_from = self.rev + 1
        self._log.clear()

    def changes_since(self, rev: int) -> tuple[set[str], set[str]] | None:
        """(handle thêm / sửa, handle xoá) từ lúc `rev`; None = phải dựng lại hết. Nét vừa thêm vừa xoá cũng nằm ở phần xoá."""
        if not self._log_from <= rev <= self.rev:
            return None
        last = dict(self._log[rev - self._log_from:])
        return {h for h, alive in last.items() if alive}, {h for h, alive in last.items() if not alive}

    # ------------------------------------------------------------ nét

    def __contains__(self, e: DXFEntity) -> bool:
        return e in self._order

    def entities(self) -> list[DXFEntity]:
        return list(self._msp)

    def add(self, kind: str, attribs: dict, **data) -> DXFEntity:
        """data: dữ liệu không phải thuộc tính DXF, theo tên của ezdxf (points + format của LWPOLYLINE, text của MTEXT,
        control_points của SPLINE, closed…)."""
        self._step_ops()
        e = factory.new(kind, {"layer": self.layer, **attribs})
        if "points" in data:
            e.set_points(data.pop("points"), format=data.pop("format", "xyseb"))
        for name, value in data.items():
            if not hasattr(e, name):
                raise TypeError(f"{kind} không có '{name}'")
            setattr(e, name, value)
        return self.insert(e)

    def insert(self, e: DXFEntity) -> DXFEntity:
        ops = self._step_ops()
        if e in self._order:
            raise RuntimeError("Nét đã nằm trong bản vẽ.")
        self._msp.add_entity(e)
        self._order[e] = self._next
        ops.append(("add", e, self._next))
        self._next += 1
        self._note(e, True)
        return e

    def remove(self, e: DXFEntity) -> None:
        ops = self._step_ops()
        self.check_editable(e)
        ops.append(("del", e, self._take(e)))

    def change(self, e: DXFEntity, *, locked: bool = False) -> None:
        """Gọi TRƯỚC khi sửa e tại chỗ, mỗi lần sửa. locked: sửa được cả khi layer khoá, cho nét mà lệnh đang vẽ dở."""
        ops = self._step_ops()
        if not locked:
            self.check_editable(e)
        self._index(e)
        self._keep(ops, e)

    def _keep(self, ops: list[tuple], e: DXFEntity):
        if e not in self._open.saved:
            self._open.saved.add(e)
            ops.append(("edit", e, _snapshot(e)))
        self._note(e, True)

    def _index(self, e: DXFEntity) -> int:
        """Chỗ của e trong modelspace (nét đang chờ chèn: chỗ phải chèn vào)."""
        order = self._order
        if e not in order:
            raise RuntimeError("Nét không nằm trong bản vẽ.")
        return bisect_left(self._msp.entity_space.entities, order[e], key=order.__getitem__)

    def _take(self, e: DXFEntity) -> int:
        """Gỡ nét khỏi modelspace -> số thứ tự. Như unlink_entity (nét còn trong kho, giữ handle) nhưng không dò cả danh sách."""
        self._msp.entity_space.pop(self._index(e))
        e.dxf.owner = None
        self._note(e, False)
        return self._order.pop(e)

    # ------------------------------------------------------------ layer

    @property
    def layer(self) -> str:
        """Layer hiện hành. Đổi layer hiện hành không phải là 1 bước hoàn tác."""
        la = self._find_layer(self.doc.header.get("$CLAYER", "0"))
        return la.dxf.name if la else "0"

    @layer.setter
    def layer(self, name: str):
        self.doc.header["$CLAYER"] = self._need_layer(name).dxf.name

    def add_layer(self, name: str, color: int = 7) -> None:
        name = name.strip()
        if not name or not is_valid_layer_name(name) or any(unicodedata.category(c) in BAD_IN_NAME for c in name):
            raise DraftError(f"Tên layer '{name}' không hợp lệ.")
        if self.find_layer(name):
            raise DraftError(f"Layer '{name}' đã có.")
        _check_color(color)
        with self._joined("Thêm layer"):
            la = self.doc.layers.add(name, color=color)
            self._step_ops().append(("layer+", la))
            self._note(la, True)

    def adopt_layers(self, known: set[str]) -> None:
        """Ghi vào bước đang mở các layer vừa được thêm thẳng vào tài liệu. known: khoá của bảng layer trước khi thêm."""
        ops = self._step_ops()
        for key, la in self.doc.layers.entries.items():
            if key not in known:
                ops.append(("layer+", la))
                self._note(la, True)

    def drop_entries(self, table, names: list[str]) -> None:
        """Bỏ các mục khỏi 1 bảng (layer, block, kiểu nét…), kèm đối tượng phụ thuộc về chúng. Nơi gọi đã chắc không nét nào dùng."""
        ops = self._step_ops()
        gone = [table.get(n) for n in names]
        if not gone:
            return
        owners = {e.dxf.handle for e in gone}
        if table is self.doc.block_records:
            owners |= {e.dxf.handle for rec in gone for e in rec.block_layout}
        space, kept = self.doc.objects.get_entity_space(), None
        while kept is None or len(kept) < before:          # từ điển lồng nhau: cha bỏ thì con cũng bỏ
            before = len(space.entities if kept is None else kept)
            kept = [o for o in (space.entities if kept is None else kept) if o.dxf.owner not in owners]
            owners |= {o.dxf.handle for o in space.entities} - {o.dxf.handle for o in kept}
        if len(kept) < len(space.entities):
            ops.append(("objects", None, list(space.entities)))
            space.entities[:] = kept
        for e in gone:
            del table.entries[table.key(e.dxf.name)]
            ops.append(("layer-", e, False) if table is self.doc.layers else ("entry-", e, table))
        self._forget_log()

    def set_layer(self, name: str, *, on=None, frozen=None, locked=None, color=None) -> None:
        la = self._need_layer(name)
        if color is not None:
            _check_color(color)
        if ((on is None or bool(on) == la.is_on()) and (frozen is None or bool(frozen) == la.is_frozen())
                and (locked is None or bool(locked) == la.is_locked())
                and (color is None or (color == la.color and la.rgb is None))):
            return
        with self._joined("Sửa layer"):
            self._keep(self._step_ops(), la)
            if on is not None:
                la.on() if on else la.off()
            if frozen is not None:
                la.freeze() if frozen else la.thaw()
            if locked is not None:
                la.lock() if locked else la.unlock()
            if color is not None:
                la.color = color
                la.dxf.discard("true_color")    # còn màu RGB thì CAD không dùng tới màu vừa chọn

    def editable(self, e: DXFEntity) -> bool:
        la = self._find_layer(_layer_name(e))
        return la is None or not la.is_locked()

    def visible(self, e: DXFEntity) -> bool:
        la = self._find_layer(_layer_name(e))
        return la is None or not (la.is_off() or la.is_frozen())

    def check_editable(self, e: DXFEntity) -> None:
        """Nét ở layer khoá thì ném DraftError."""
        if not self.editable(e):
            raise DraftError(f"Layer '{_layer_name(e)}' đang khoá.")

    def find_layer(self, name: str) -> str | None:
        """Tên đúng như trong bảng layer, không phân biệt hoa thường và khoảng trắng ở 2 đầu; không có thì None."""
        key = self.doc.layers.key
        la = self._find_layer(name) or next((x for x in self.doc.layers if key(x.dxf.name).strip() == key(name).strip()), None)
        return la.dxf.name if la else None

    def _find_layer(self, name: str):
        return self.doc.layers.entries.get(self.doc.layers.key(name))

    def _need_layer(self, name: str):
        la = self._find_layer(name)
        if la is None:
            raise DraftError(f"Không có layer '{name}'.")
        return la


def _layer_name(e: DXFEntity) -> str:
    if e.dxf.is_supported("layer"):
        return e.dxf.layer
    return e.graphic_properties().get("layer", "0")     # loại nét ezdxf không hiểu, chỉ giữ nguyên tag


def _add_missing_layers(doc: Drawing):
    """Layer có nét dùng mà bảng layer không có (DXF chỉ có nét): thêm vào bảng để còn tắt, khoá, chọn được."""
    layers = doc.layers
    for name in dict.fromkeys(_layer_name(e) for e in doc.entitydb.values() if is_graphic_entity(e)):
        if name and not layers.has_entry(name):
            la = factory.create_db_entry("LAYER", {"color": 7, "linetype": "Continuous"}, doc)
            la.set_required_attributes()
            la.dxf.unprotected_set("name", name)        # tên có ký tự CAD cấm vẫn phải khớp với nét
            layers.add_entry(la)
