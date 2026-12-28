"""Phần file của cửa sổ Thiết kế 3D (`DesignWindow` kế thừa `FileMixin`): mở, lưu, xuất, file gần đây, bản phòng hờ khi sập.

Bản phòng hờ: vài giây 1 lần, nếu bản thiết kế (kể cả sketch đang vẽ dở) có đổi mà chưa lưu thì ghi vào `~/.jig2d3d/thiet_ke_tam/`.
Mỗi cửa sổ giữ 1 file khoá (QLockFile): khoá của chương trình đã chết thì bản đó là bản bỏ lại do sập, lần mở sau hỏi khôi phục."""
from __future__ import annotations

import copy
import glob
import json
import logging
import os
import time

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import part3d as p3
from ..core.safe_file import why, write_json
from ..core.sketch_geo import SketchError
from ..i18n import tr
from . import busy

LOG = logging.getLogger("jig2d3d")
RECENT = 10
EVERY_MS = 5000
_dir: str | None = None


def set_draft_dir(path: str | None):
    """Thư mục bản phòng hờ (test dùng thư mục tạm); None = về mặc định."""
    global _dir
    _dir = path


def draft_dir() -> str:
    """'' = không ghi bản phòng hờ (đang chạy test mà chưa chỉ thư mục riêng)."""
    if _dir is None and "PYTEST_CURRENT_TEST" in os.environ:
        return ""
    return _dir or os.path.join(os.path.expanduser("~"), ".jig2d3d", "thiet_ke_tam")


class Drafts:
    """Bản phòng hờ của 1 cửa sổ."""

    def __init__(self):
        self.stem = ""
        self.lock = None
        self.last = None                                    # nội dung đã ghi lần cuối

    def write(self, part, items):
        if (items, part.path) == self.last or not draft_dir():
            return
        if not self.stem:
            os.makedirs(draft_dir(), exist_ok=True)
            self.stem = os.path.join(draft_dir(), f"{time.strftime('%Y%m%d_%H%M%S')}_{os.getpid()}_{id(self) % 9973}")
            self.lock = QtCore.QLockFile(self.stem + ".lock")
            self.lock.setStaleLockTime(0)
            self.lock.tryLock(0)
        now = copy.copy(part)
        now.items = items
        now.save(self.stem + p3.SUFFIX)
        write_json(self.stem + ".json", {"path": part.path or "", "time": time.strftime("%H:%M %d/%m/%Y")})
        self.last = items, part.path

    def drop(self):
        """Đã lưu / đóng bình thường: bỏ bản phòng hờ."""
        if self.stem:
            _remove(self.stem)
            self.lock.unlock()
        self.stem, self.last = "", None


def _remove(stem: str):
    for tail in (p3.SUFFIX, ".json"):
        try:
            os.remove(stem + tail)
        except OSError:
            pass


def orphans() -> list:
    """[(gốc tên, đường dẫn file gốc, giờ)] các bản bỏ lại của lần chạy bị sập, mới nhất trước."""
    out = []
    for fn in sorted(glob.glob(os.path.join(draft_dir(), "*" + p3.SUFFIX)), reverse=True) if draft_dir() else ():
        stem = fn.removesuffix(p3.SUFFIX)
        lock = QtCore.QLockFile(stem + ".lock")
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):                             # cửa sổ khác đang mở bản này
            continue
        lock.unlock()
        try:
            with open(stem + ".json", encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            d = {}
        out.append((stem, str(d.get("path", "")), str(d.get("time", ""))))
    return out


class FileMixin:
    def _start_drafts(self):
        self.drafts = Drafts()
        self._draft_timer = QtCore.QTimer(self, interval=EVERY_MS)
        self._draft_timer.timeout.connect(self.save_draft)
        self._draft_timer.start()

    def save_draft(self):
        """Ghi bản phòng hờ nếu có thay đổi chưa lưu."""
        items = self.part.items
        if self.mode == "sketch" and self.sketch.curves:
            s = self.sketch
            items = tuple(s if x.id == s.id else x for x in items) if self.part.get(s.id) else (*items, s)
        if items == self.part.items and not self.part.dirty:
            self.drafts.drop()
            return
        try:
            self.drafts.write(self.part, items)
        except Exception:                                   # đĩa đầy, bị giữ file…: không làm phiền người đang vẽ
            LOG.warning("Không ghi được bản phòng hờ", exc_info=True)

    def offer_restore(self):
        """Lần chạy trước bị sập: hỏi mở lại bản đang làm dở."""
        got = orphans()
        if not got:
            return
        stem, path, when = got[0]
        B = QtWidgets.QMessageBox
        name = os.path.basename(path) or tr("Chưa đặt tên")
        box = B(B.Question, tr("Thiết kế 3D"), tr(
            "Lần trước phần mềm bị tắt đột ngột. Mở lại bản thiết kế đang làm dở?\n\n{name}, tự lưu lúc {when}", name=name, when=when), parent=self)
        yes = box.addButton(tr("Mở lại"), B.AcceptRole)
        no = box.addButton(tr("Bỏ bản này"), B.DestructiveRole)
        box.addButton(tr("Để sau"), B.RejectRole)
        box.exec()
        ans = box.clickedButton()
        box.deleteLater()
        if ans is yes:
            self.restore(stem, path)
        elif ans is no:
            _remove(stem)

    def restore(self, stem: str, path: str):
        try:
            part = p3.Part.load(stem + p3.SUFFIX)
        except (SketchError, OSError) as e:
            self.warn(tr(str(e)) if isinstance(e, SketchError) else why(e, reading=True))
            return
        part.path = path or None
        part._saved = None                                  # chưa lưu vào file thật
        self._load(part)
        self.save_draft()
        _remove(stem)

    # --- file gần đây
    def recent(self) -> list:
        got = self.settings.value("design_recent", [])
        return [str(x) for x in (got if isinstance(got, (list, tuple)) else [got]) if x]

    def _remember_file(self, fn: str):
        fn = os.path.abspath(fn)
        self.settings.setValue("design_recent", [fn, *(x for x in self.recent() if os.path.normcase(x) != os.path.normcase(fn))][:RECENT])
        self.settings.setValue("design_dir", os.path.dirname(fn))

    def _fill_recent(self):
        """Danh sách trong nút Mở, dựng lại mỗi lần bấm."""
        m = self.recent_menu
        m.clear()
        for fn in self.recent():
            a = m.addAction(os.path.basename(fn), lambda fn=fn: self.keep_changes() and self.open_file(fn))
            a.setToolTip(fn)
            a.setEnabled(os.path.exists(fn))
        if m.isEmpty():
            m.addAction(tr("(chưa có file nào)")).setEnabled(False)

    # --- mở / lưu
    def _ready(self) -> bool:
        """Đang vẽ / nhập dở thì chốt lại trước khi lưu, xuất."""
        self.close_number()
        if self.mode == "sketch":
            self.pending = None
            self.finish_sketch()
        elif self.mode == "feature":
            self.finish_feature()
        elif self.mode == "plane":
            self.escape()
        return self.mode == "idle"

    def keep_changes(self) -> bool:
        """Hỏi lưu trước khi bỏ bản đang mở. False = người dùng bấm Huỷ."""
        if self.mode == "feature":
            self.cancel_feature()
        if not self._ready():
            return False
        if not self.part.dirty:
            return True
        B = QtWidgets.QMessageBox
        box = B(B.Question, tr("Thiết kế 3D"), tr("Bản thiết kế chưa lưu. Lưu lại không?"), parent=self)
        yes = box.addButton(tr("Lưu"), B.AcceptRole)
        no = box.addButton(tr("Không lưu"), B.DestructiveRole)
        box.addButton(tr("Huỷ"), B.RejectRole)
        box.exec()
        got = box.clickedButton()
        box.deleteLater()
        return self.save() if got is yes else got is no

    def _load(self, part: p3.Part):
        self.drafts.drop()
        self.part, self.sel = part, []
        self.planes_on = None
        self.rebuild(fit=True)
        self._report()

    def new_file(self):
        if self.keep_changes():
            self._load(p3.Part())

    def open_dialog(self):
        if not self.keep_changes():
            return
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Mở file thiết kế"), self._folder(), f"JPART (*{p3.SUFFIX})")
        if fn:
            self.open_file(fn)

    def open_file(self, fn: str):
        try:
            part = p3.Part.load(fn)
        except SketchError as e:
            self.warn(tr(str(e)))
            return
        except OSError as e:
            self.warn(why(e, reading=True))
            return
        self._remember_file(fn)
        self._load(part)

    def _folder(self) -> str:
        return os.path.dirname(self.part.path) if self.part.path else str(self.settings.value("design_dir", ""))

    def _ask_path(self, title: str, tail: str, kind: str) -> str:
        stem = os.path.splitext(os.path.basename(self.part.path))[0] if self.part.path else "linhkien"
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, title, os.path.join(self._folder(), stem + tail), kind)
        if fn:
            self.settings.setValue("design_dir", os.path.dirname(fn))
        return fn

    def save(self) -> bool:
        return self._save(self.part.path)

    def save_as(self) -> bool:
        return self._save(None)

    def _save(self, fn: str | None) -> bool:
        if not self._ready():
            return False
        fn = fn or self._ask_path(tr("Lưu file thiết kế"), p3.SUFFIX, f"JPART (*{p3.SUFFIX})")
        if not fn:
            return False
        try:
            self.part.save(fn)
        except Exception as e:
            LOG.exception("Lỗi lưu file thiết kế")
            self.warn(why(e))
            return False
        self.drafts.drop()
        self._remember_file(fn)
        self._title()
        self.say(tr("Đã lưu: {fn}", fn=fn), "success")
        return True

    # --- xuất
    def _can_export(self) -> bool:
        if not self._ready():
            return False
        b = self.part.body()
        if b.shape is None:
            self.warn(tr("Chưa có khối 3D để xuất."))
            return False
        bad = [x.name for x in self.part.items if x.id in b.errors]
        if not bad:
            return True
        B = QtWidgets.QMessageBox
        return B.question(self, tr("Thiết kế 3D"), tr("Các bước đang lỗi nên không có trong khối: {list}.\nVẫn xuất?", list=", ".join(bad)),
                          B.Yes | B.No, B.No) == B.Yes

    def _export(self, work) -> bool:
        try:
            busy.run(self, tr("Đang xuất file..."), work)
        except Exception as e:
            LOG.exception("Lỗi xuất bản thiết kế")
            self.warn(tr(str(e)) if isinstance(e, SketchError) else why(e))
            return False
        return True

    def export_step(self):
        fn = self._can_export() and self._ask_path(tr("Lưu file STEP"), ".step", "STEP (*.step *.stp)")
        if fn and self._export(lambda: self.part.export_step(fn, os.path.splitext(os.path.basename(fn))[0])):
            self.say(tr("Đã lưu: {fn}", fn=fn), "success")

    def export_block(self):
        fn = self._can_export() and self._ask_path(tr("Lưu file block 2D"), "_khoi.dxf", "DXF (*.dxf)")
        if not fn:
            return
        name = os.path.splitext(os.path.basename(fn))[0].removesuffix("_khoi") or "linhkien"
        step = os.path.join(os.path.dirname(fn), name + ".step")
        B = QtWidgets.QMessageBox
        if os.path.exists(step) and B.question(self, tr("Thiết kế 3D"), tr("File {fn} đã có. Ghi đè?", fn=step), B.Yes | B.No, B.No) != B.Yes:
            return
        if self._export(lambda: self.part.export_block(fn, step, name)):
            B.information(self, tr("Thiết kế 3D"), tr(
                "Đã tạo block trong:\n{fn}\nvà khối 3D:\n{step}\n\nMở file DXF trong CAD, chép block vào khung 'lapghep'. Khi dựng 3D, phần "
                "mềm lấy đúng khối trong file STEP, nên giữ file STEP lại (để cạnh bản vẽ lắp ghép cũng được).", fn=fn, step=step))

    # --- kéo thả file vào cửa sổ
    def dragEnterEvent(self, ev: QtGui.QDragEnterEvent):
        if any(u.toLocalFile().lower().endswith((".dxf", ".dwg", p3.SUFFIX)) for u in ev.mimeData().urls()):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for u in ev.mimeData().urls():
            fn = u.toLocalFile()
            if fn.lower().endswith(p3.SUFFIX):
                QtCore.QTimer.singleShot(0, self, lambda: self.keep_changes() and self.open_file(fn))
                return
            if fn.lower().endswith((".dxf", ".dwg")) and self.mode != "feature":
                QtCore.QTimer.singleShot(0, self, lambda: self.import_file(fn))
                return
