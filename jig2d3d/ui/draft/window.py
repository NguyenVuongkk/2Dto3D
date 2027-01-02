"""Cửa sổ Thiết kế 2D: mỗi bản vẽ 1 tab, nút lệnh ở trên, dòng lệnh ở dưới.

Nút, chữ gõ và phím tắt đều chạy lệnh qua `Runner` của tab đang xem. Mọi thao tác ở đây kết thúc bằng `_sync`: vẽ lại, cập nhật
lời hỏi, nút đang sáng, dấu * ở tên tab."""
from __future__ import annotations

import logging
import os
import tempfile

from PySide6 import QtCore, QtGui, QtWidgets

from ...core import cad_console, cad_paste
from ...core.draft.clip import Clip
from ...core.draft.command import ERRORS, REGISTRY, Clipboard, Ctx, Runner
from ...core.draft.document import Draft, DraftError
from ...core.draft.space import Space
from ...core.draft.typed import find_typed, parse
from ...core.safe_file import why
from ...core.sketch_geo import SketchError
from ...i18n import Bind, tr
from .. import busy, lazy, theme
from ..dxf_watch import DxfWatcher, file_state
from ..icons import load_icon
from ..widgets import dispose
from . import autosave
from .canvas import Canvas
from .command_line import CommandLine
from .layer_panel import LayerPanel
from .props_panel import PropsPanel

LOG = logging.getLogger("jig2d3d")
Qt = QtCore.Qt
TITLE = "Thiết kế 2D"
KIND = "DXF (*.dxf)"
ICON = 24
LISTED = 10                     # hỏi khôi phục thì kể tên chừng này bản gần nhất
SIDE = 270                      # bề rộng bảng layer, thuộc tính lúc mới mở
BARS = (
    ("Đo", ("DIST", "ANGLE", "RADIUS", "AREA")),            # cùng hàng với nút file, 2 nhóm dưới đủ 1 hàng trên màn hình nhỏ
    ("Vẽ", ("LINE", "PLINE", "CIRCLE", "ARC", "RECTANG", "POLYGON", "ELLIPSE", "TEXT", "MTEXT")),
    ("Sửa", ("ERASE", "MOVE", "COPY", "ROTATE", "MIRROR", "SCALE", "STRETCH", "OFFSET", "TRIM", "EXTEND", "FILLET", "CHAMFER",
             "ARRAY", "JOIN", "EXPLODE", "MATCHPROP", "CHLAYER")),
)
OWN_CLIP = "application/x-jig2d3d-net"     # dấu trên clipboard của Windows: lần Ctrl+C gần nhất là ở đây, không phải ở AutoCAD
CLIP_KEYS = {Qt.Key_C: "COPYCLIP", Qt.Key_X: "CUTCLIP", Qt.Key_V: "PASTECLIP"}


class SharedClipboard(Clipboard):
    """Nét đã chép. Chép ở đây thì thay luôn clipboard của Windows, nên Ctrl+V luôn ra thứ vừa Ctrl+C sau cùng, dù ở AutoCAD hay ở đây."""

    def __init__(self):
        self._clip, self.cad = None, None                   # cad: (file AutoCAD ghi, lúc ghi) của nét đang giữ

    @property
    def clip(self):
        return self._clip

    @clip.setter
    def clip(self, clip):
        self._clip, self.cad = clip, None
        mime = QtCore.QMimeData()
        mime.setData(OWN_CLIP, b"1")
        QtWidgets.QApplication.clipboard().setMimeData(mime)

    def take(self, clip, cad: tuple) -> None:
        self._clip, self.cad = clip, cad


def cad_formats() -> dict:
    """Dữ liệu AutoCAD đang nằm trên clipboard: tên định dạng -> nội dung."""
    mime = QtWidgets.QApplication.clipboard().mimeData()
    return {f: bytes(mime.data(f)) for f in (mime.formats() if mime else ()) if cad_paste.has_clip([f])}


class Sheet:
    """1 bản vẽ đang mở: dữ liệu, bộ chạy lệnh, khung vẽ."""

    def __init__(self, draft: Draft, name: str, clipboard: Clipboard, say, space: Space | None = None):
        self.draft, self.name = draft, name                 # name: tên tạm khi chưa lưu
        self.ctx = Ctx(draft, space or Space(draft), [], {}, say, clipboard=clipboard)
        self.runner = Runner(self.ctx)
        self.canvas = Canvas(draft, self.runner)
        self.slot = autosave.Slot()                         # bản dự phòng
        self.watcher = DxfWatcher(self.canvas)
        self.noticed = False                                # đã biết file bị sửa từ bên ngoài và chưa bấm bỏ qua

    @property
    def title(self) -> str:
        return os.path.basename(self.draft.path) if self.draft.path else self.name

    @property
    def untouched(self) -> bool:
        """Bản vẽ mới chưa đụng tới: mở file khác thì thay luôn chỗ này."""
        d = self.draft
        return not (d.path or d.dirty or d.entities() or self.runner.running)


def _same_file(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


class DraftWindow(QtWidgets.QMainWindow):
    closed = QtCore.Signal()

    def __init__(self, parent=None, settings=None):
        super().__init__(parent, Qt.Window)
        self.settings = settings or QtCore.QSettings("jig2d3d", "jig2d3d")
        self.tx = Bind()
        self.sheets: list[Sheet] = []                       # theo thứ tự mở, thứ tự tab người dùng kéo được
        self.clipboard = SharedClipboard()
        self._reading = False                               # đang đọc 1 file ở luồng nền
        self._count = 0                                     # số bản vẽ mới đã tạo
        self.resize(1360, 850)
        self.setAcceptDrops(True)

        self.tabs = QtWidgets.QTabWidget(documentMode=True, tabsClosable=True, movable=True)
        self.tabs.setFocusPolicy(Qt.NoFocus)
        self.tabs.tabBar().setFocusPolicy(Qt.NoFocus)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.tabCloseRequested.connect(lambda k: self.close_sheet(self._at(k)))
        self.line = CommandLine(self._line_key)
        self.line.submitted.connect(self._submit)
        right = QtWidgets.QSplitter(Qt.Vertical)
        right.setChildrenCollapsible(False)
        top = QtWidgets.QWidget()
        box = QtWidgets.QVBoxLayout(top)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self._make_notice())
        box.addWidget(self.tabs, 1)
        right.addWidget(top)
        right.addWidget(self.line)
        right.setStretchFactor(0, 1)
        right.setSizes([10_000, 1])                         # lịch sử chỉ cao vài dòng, muốn xem thêm thì kéo lên
        self.side = QtWidgets.QSplitter(Qt.Vertical)
        self.side.setChildrenCollapsible(False)
        self.layers, self.props = LayerPanel(self), PropsPanel(self)
        self.side.addWidget(self.layers)
        self.side.addWidget(self.props)
        self.side.setSizes([500, 330])
        split = QtWidgets.QSplitter()
        split.addWidget(self.side)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([SIDE, self.width() - SIDE])
        self.setCentralWidget(split)

        self.acts: dict[str, QtGui.QAction] = {}
        self._make_file_bar()
        self._make_command_bars()
        self._make_status()
        self.tabs.currentChanged.connect(lambda *_: self._shown())
        self.new_file()
        self.autosave = autosave.AutoSave(self)
        self.apply_lang()

    # ------------------------------------------------------------ nút

    def _act(self, key: str, icon: str, text: str, run, shortcut=None) -> QtGui.QAction:
        a = QtGui.QAction(load_icon(icon, size=ICON), "", self)
        self.tx.add(a.setText, text)
        if shortcut:
            a.setShortcut(shortcut)
        a.triggered.connect(lambda *_: run())
        self.addAction(a)                                   # phím tắt vẫn chạy khi thanh công cụ bị thu gọn
        self.acts[key] = a
        return a

    def _bar(self, name: str) -> QtWidgets.QToolBar:
        bar = self.addToolBar(name)
        bar.setMovable(False)
        bar.setIconSize(QtCore.QSize(ICON, ICON))
        bar.toggleViewAction().setEnabled(False)            # không cho tắt mất thanh bằng chuột phải
        return bar

    def _make_file_bar(self) -> None:
        bar, run = self._bar("file"), self.run
        for group in (
            (("new", "dr_new", "Bản vẽ mới", self.new_file, "Ctrl+N"), ("open", "open", "Mở", self.open_dialog, "Ctrl+O"),
             ("save", "d3_save", "Lưu", self.save, "Ctrl+S"),
             ("save_as", "d3_save_as", "Lưu thành file khác", self.save_as, "Ctrl+Shift+S"),
             ("PLOT", "dr_plot", "In bản vẽ", lambda: run("PLOT"), "Ctrl+P")),
            # Ctrl+Z, Ctrl+Y do khung vẽ và dòng lệnh nhận: đang chạy lệnh thì còn phải dừng lệnh đó
            (("UNDO", "d3_undo", "Hoàn tác", lambda: run("UNDO"), None), ("REDO", "d3_redo", "Làm lại", lambda: run("REDO"), None)),
            (("CUTCLIP", "dr_cut", "Cắt", lambda: run("CUTCLIP"), "Ctrl+X"),
             ("COPYCLIP", "dr_clip", "Chép", lambda: run("COPYCLIP"), "Ctrl+C"),
             ("PASTECLIP", "dr_paste", "Dán", self.paste, "Ctrl+V")),
            (("fit", "d3_fit", "Xem cả bản vẽ", lambda: self.canvas.fit(), None),
             ("PURGE", "dr_purge", "Dọn bản vẽ", lambda: run("PURGE"), None)),
        ):
            for spec in group:
                bar.addAction(self._act(*spec))
            bar.addSeparator()
        self._act("close", "dr_new", "Đóng bản vẽ", lambda: self.close_sheet(self.sheet), "Ctrl+W")
        for key in ("open", "save"):
            bar.widgetForAction(self.acts[key]).setToolButtonStyle(Qt.ToolButtonTextBesideIcon)

    def _make_command_bars(self) -> None:
        for name, keys in BARS:
            if name == "Vẽ":
                self.addToolBarBreak()
            bar = self._bar(name)
            label = QtWidgets.QLabel()
            theme.set_prop(label, tone="muted")
            self.tx.add(label.setText, name)
            bar.addWidget(label)
            for key in keys:
                a = self._act(key, "dr_" + key.lower(), REGISTRY[key].text, lambda key=key: self.run(key))
                a.setCheckable(True)                        # sáng khi lệnh đang chạy
                bar.addAction(a)

    def _make_notice(self) -> QtWidgets.QFrame:
        """Thanh báo file của bản vẽ đang xem vừa bị chương trình khác sửa."""
        bar = self.notice = QtWidgets.QFrame()
        bar.setObjectName("reloadBar")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(8, 4, 8, 4)
        label = QtWidgets.QLabel()
        self.tx.add(label.setText, "File này vừa bị sửa từ bên ngoài")
        row.addWidget(label)
        for text, tip, run in (("Nạp lại", "Đọc lại file từ đĩa", lambda: self.reload(self.sheet)),
                               ("Bỏ qua", "Giữ bản đang vẽ. Lúc lưu phần mềm sẽ hỏi trước khi ghi đè", self._dismiss)):
            b = QtWidgets.QPushButton()
            b.setFocusPolicy(Qt.NoFocus)
            self.tx.add(b.setText, text)
            self.tx.add(b.setToolTip, tip)
            b.clicked.connect(run)
            row.addWidget(b)
        row.addStretch(1)
        bar.hide()
        return bar

    def _make_status(self) -> None:
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        self.where = QtWidgets.QLabel()
        bar.addWidget(self.where, 1)
        for key, text, tip in (("osnap", "Bắt điểm (F3)", "Bật / tắt bắt điểm vào đầu mút, giữa, tâm, giao điểm… (F3)"),
                               ("ortho", "Thẳng góc (F8)", "Chỉ vẽ theo phương ngang và phương đứng (F8)")):
            b = QtWidgets.QToolButton(checkable=True, icon=load_icon("dr_" + key), toolButtonStyle=Qt.ToolButtonTextBesideIcon)
            b.setFocusPolicy(Qt.NoFocus)
            b.setStyleSheet("QToolButton { min-height: 20px; }")
            self.tx.add(b.setText, text)
            self.tx.add(b.setToolTip, tip)
            b.clicked.connect(lambda on, key=key: self._switch(key, on))
            bar.addPermanentWidget(b)
            setattr(self, key + "_button", b)

    def apply_lang(self) -> None:
        self.tx.apply()
        for key, a in self.acts.items():
            short = a.shortcut().toString()
            if key in REGISTRY and not short:
                short = {"UNDO": "Ctrl+Z", "REDO": "Ctrl+Y"}.get(key) or ", ".join(REGISTRY[key].aliases) or key
            a.setToolTip(f"{a.text()} ({short})" if short else a.text())
        self._sync()

    # ------------------------------------------------------------ tab

    def _at(self, k: int) -> Sheet | None:
        page = self.tabs.widget(k)
        return next((s for s in self.sheets if s.canvas is page), None)

    @property
    def sheet(self) -> Sheet:
        return self._at(self.tabs.currentIndex())

    @property
    def draft(self) -> Draft:
        return self.sheet.draft

    @property
    def canvas(self) -> Canvas:
        return self.sheet.canvas

    def _add(self, draft: Draft, name: str = "", at: int | None = None, loaded: tuple | None = None,
             space: Space | None = None) -> Sheet:
        """Mở tab cho bản vẽ. at: chỗ của tab, không có thì cuối hàng. loaded: trạng thái file lúc bắt đầu đọc."""
        s = Sheet(draft, name, self.clipboard, self.say, space)
        s.canvas.typed.connect(self.line.begin)
        s.canvas.changed.connect(self._sync)
        s.canvas.moved.connect(self._moved)
        s.ctx.plot = lambda chosen, area: self._plot(s, chosen, area)
        s.watcher.changed.connect(lambda: self._file_changed(s))
        if draft.path:
            s.watcher.watch(draft.path, loaded)
            s.noticed = s.watcher.stale()
        self.sheets.append(s)
        self.tabs.setCurrentIndex(self.tabs.insertTab(self.tabs.count() if at is None else at, s.canvas, s.title))
        return s

    def _drop(self, s: Sheet) -> None:
        s.watcher.stop()
        s.slot.drop()
        self.sheets.remove(s)
        self.tabs.removeTab(self.tabs.indexOf(s.canvas))
        s.canvas.deleteLater()

    def _shown(self) -> None:
        """Vừa chuyển sang tab khác."""
        if self.sheet is not None:
            self.props.commit()                             # số đang gõ dở là của bản vẽ vừa rời
            self.where.clear()
            self._sync()
            self.canvas.setFocus()

    def _sync(self) -> None:
        """Lời hỏi, nút, tên tab theo đúng trạng thái của bản vẽ đang xem."""
        s = self.sheet
        if s is None:
            return
        cmd = s.runner.running
        self.line.prompt(s.runner.ask)
        for _, keys in BARS:
            for key in keys:
                self.acts[key].setChecked(cmd is not None and cmd.key == key)
        self.layers.refresh()
        self.props.refresh()                                # sau bảng layer: dùng danh sách layer của bảng đó
        self.notice.setVisible(s.noticed)
        self.osnap_button.setChecked(s.canvas.osnap)
        self.ortho_button.setChecked(s.canvas.ortho)
        for x in self.sheets:
            k = self.tabs.indexOf(x.canvas)
            self.tabs.setTabText(k, (x.title + (" *" if x.draft.dirty else "")).replace("&", "&&"))
            self.tabs.setTabToolTip(k, x.draft.path or "")
        self.setWindowTitle(f"{tr(TITLE)} – {s.title}{' *' if s.draft.dirty else ''}")

    def _moved(self, x: float, y: float) -> None:
        self.where.setText(f"{x:.3f}, {y:.3f}")
        self.autosave.touch()

    # ------------------------------------------------------------ lệnh

    def say(self, text: str) -> None:
        self.line.say(tr(text))

    def run(self, name: str) -> None:
        """Chạy 1 lệnh, lệnh đang dở thì dừng."""
        self.props.commit()
        self.sheet.runner.start(name)
        self.after()

    def paste(self) -> None:
        """Ctrl+V: đang hỏi chữ thì dán chữ, không thì dán nét."""
        ask = self.sheet.runner.ask
        if ask is not None and ask.kind == "text":
            self.line.begin("")
            self.line.input.paste()
        elif self._take_cad():
            self.run("PASTECLIP")

    def _take_cad(self) -> bool:
        """Nét vừa Ctrl+C trong AutoCAD: đổi sang đây để dán. Tab đang trống thì thành luôn bản vẽ đó, không mất gì.
        -> còn phải chạy lệnh dán."""
        formats = cad_formats()
        if not formats or self._reading:
            return not self._reading
        before, problem, self._reading = self.sheet, "", True
        fresh = before.untouched

        def load(check):
            path = cad_paste.clip_file(formats)
            stamp = path, os.stat(path).st_mtime_ns
            if stamp == self.clipboard.cad and not fresh:
                return stamp, None, None, None
            with tempfile.TemporaryDirectory(prefix="jig2d3d_") as folder:
                draft = Draft.open(path if path.lower().endswith(".dxf") else cad_paste.dwg_to_dxf(path, folder), check)
            draft.recovered(None)                           # chưa phải file nào, đóng thì hỏi lưu
            space = Space(draft, check)
            es = draft.entities()
            return stamp, draft, space, Clip(draft, space, es) if es and not fresh else None

        try:
            with lazy.long_lived():
                stamp, draft, space, clip = busy.run(self, tr("Đang lấy hình từ AutoCAD..."), load, cancel=True)
            if draft is None:
                return True
            if not draft.entities():
                self.say("Không có nét nào của AutoCAD để dán.")
                return False
            if fresh:
                self._add(draft, before.name, self.tabs.indexOf(before.canvas), space=space)
                self._drop(before)
                self._sync()
                self.say(f"Đã lấy {len(draft.entities())} nét từ AutoCAD, giữ nguyên toạ độ, layer, block và các kiểu.")
                return False
            self.clipboard.take(clip, stamp)
            if clip.lost:
                self.say(f"Có {clip.lost} nét loại đặc biệt (bảng, chú thích…) không dán vào bản vẽ này được. Mở bản vẽ mới (Ctrl+N) rồi "
                         "dán thì giữ đủ.")
            return bool(clip.entities)
        except busy.Cancelled:
            self.say("Đã huỷ dán.")
        except (SketchError, DraftError) as err:
            problem = tr(str(err))
        except OSError as err:
            problem = why(err, reading=True)
        except Exception:
            LOG.exception("Lỗi dán từ AutoCAD")
            problem = tr("Không lấy được hình từ AutoCAD. Hãy bấm Ctrl+C lại trong AutoCAD rồi dán.")
        finally:
            self._reading = False
        if problem:
            self.warn(problem)
        return False

    def _plot(self, s: Sheet, chosen: list, area: tuple | None) -> bool:
        from .plot_dialog import PICK, PlotDialog
        base = os.path.splitext(s.draft.path or os.path.join(self._folder(), s.title))[0]
        dlg = PlotDialog(self, s.draft, s.ctx.space, self.settings, base + ".pdf", chosen, area)
        try:
            got = dlg.exec()
            if got == QtWidgets.QDialog.Accepted:
                self.line.say(dlg.result_text)
            return got == PICK
        finally:
            dispose(dlg)

    def after(self) -> None:
        """Sau khi bộ chạy lệnh vừa làm việc từ bên ngoài khung vẽ."""
        self.canvas.refresh()
        self._sync()
        if not self.line.input.hasFocus():
            self.canvas.setFocus()

    def change(self, title: str, work, *args, sheet: Sheet | None = None, focus: bool = True, **kw) -> bool:
        """work(draft, …) trong 1 bước hoàn tác, gọi từ bảng bên trái; không làm được thì báo ở dòng lệnh."""
        s = sheet or self.sheet
        try:
            with s.draft.step(title):
                work(s.draft, *args, **kw)
        except ERRORS as err:
            self.say(str(err))
            return False
        finally:
            s.canvas.refresh()
            self.after() if focus else self._sync()
        return True

    def _submit(self, text: str) -> None:
        s = self.sheet
        if s.runner.ask is None:
            cmd = find_typed(text)
            if cmd is None:
                self.say(f"Không có lệnh '{text.strip()}'.")
            else:
                self.run(cmd.key)
            return
        try:
            value = parse(text, s.runner.ask, s.canvas.cursor_point, s.canvas.ortho)
        except DraftError as err:
            self.say(str(err))
            return
        s.runner.send(value)
        self.after()

    def _line_key(self, ev: QtGui.QKeyEvent) -> bool:
        """Phím mà dòng lệnh không dùng tới."""
        if ev.modifiers() == Qt.ControlModifier and ev.key() in CLIP_KEYS:
            if self.sheet.runner.ask is not None:           # đang trả lời lệnh: chép dán chữ trong ô gõ
                return False
            self.acts[CLIP_KEYS[ev.key()]].trigger()
            return True
        return self.canvas.handle_key(ev)

    def _switch(self, key: str, on: bool) -> None:
        setattr(self.canvas, key, on)
        self.after()

    # ------------------------------------------------------------ file

    def warn(self, text: str) -> None:
        QtWidgets.QMessageBox.warning(self, tr(TITLE), text)

    def _folder(self) -> str:
        path = self.draft.path
        return os.path.dirname(path) if path else str(self.settings.value("draft_dir", "") or self.settings.value("last_dir", ""))

    def _opened(self, path: str) -> Sheet | None:
        return next((s for s in self.sheets if s.draft.path and _same_file(s.draft.path, path)), None)

    def new_file(self) -> None:
        self._count += 1
        self._add(Draft.new(), f"banve{self._count}.dxf")

    def open_dialog(self) -> None:
        names, _ = QtWidgets.QFileDialog.getOpenFileNames(self, tr("Mở bản vẽ DXF"), self._folder(), KIND)
        for name in names:
            self.open_path(name)

    def open_path(self, path: str) -> bool:
        """Mở file ở 1 tab; đang mở sẵn thì chuyển sang tab đó."""
        path = os.path.abspath(path)
        found = self._opened(path)
        if found:
            self.tabs.setCurrentWidget(found.canvas)
            return True
        before = self.sheet
        if self._read(path) is None:
            return False
        if before.untouched:
            self._drop(before)
        self.settings.setValue("draft_dir", os.path.dirname(path))
        if self.draft.upgraded:
            self.say(f"File này là đời {self.draft.upgraded}, khi lưu sẽ thành đời R2010.")
        return True

    def _read(self, path: str, at: int | None = None, backup: autosave.Backup | None = None) -> Sheet | None:
        """Đọc file vào 1 tab mới; không được thì báo, người dùng huỷ thì thôi, đều trả None. backup: đọc bản dự phòng này của
        `path`. Đọc ở luồng nền: trong lúc chờ cửa sổ vẫn vẽ lại, đồng hồ vẫn chạy, chỉ không bấm được gì ngoài nút Huỷ."""
        if self._reading:
            return None
        s, problem, self._reading = None, "", True

        def load(check):
            draft = Draft.open(backup.path if backup else path, check)
            return draft, Space(draft, check)

        try:
            loaded = backup.state if backup else file_state(path)       # lấy trước khi đọc: đang đọc mà bị sửa thì vẫn biết
            name = os.path.basename(path) or backup.name
            with lazy.long_lived():
                draft, space = busy.run(self, tr("Đang mở {fn}...", fn=name), load, cancel=True)
                if backup:
                    draft.recovered(path or None)
                s = self._add(draft, backup.name if backup else "", at, loaded, space)
        except busy.Cancelled:
            self.say("Đã huỷ mở file.")
        except DraftError as err:
            problem = f"{tr(str(err))}\n{path}"
        except OSError as err:
            problem = why(err, reading=True)
        except Exception:
            LOG.exception("Lỗi mở bản vẽ %s", path)
            problem = f"{tr('Không đọc được file DXF.')}\n{path}"
        finally:
            self._reading = False
        if problem:
            self.warn(problem)
        return s

    def save(self) -> bool:
        return self._save(self.sheet, self.draft.path)

    def save_as(self) -> bool:
        return self._save(self.sheet, None)

    def _save(self, s: Sheet, path: str | None) -> bool:
        self.props.commit()
        path = path or self._ask_path(s)
        if not path:
            return False
        other = self._opened(path)
        if other not in (None, s):
            self.warn(tr("File này đang mở ở tab khác, hãy lưu với tên khác:\n{fn}", fn=path))
            return False
        if s.draft.path and _same_file(path, s.draft.path) and s.watcher.stale():
            got = self._ask(tr("File {fn} đã bị sửa từ bên ngoài sau khi mở ở đây. Lưu đè thì mất bản sửa đó.", fn=path),
                            "Lưu đè", "Lưu thành file khác", "Huỷ")
            if got != "Lưu đè":
                return got != "Huỷ" and self._save(s, None)
        QtWidgets.QApplication.setOverrideCursor(Qt.WaitCursor)
        problem = ""
        try:
            s.draft.save(path)
            s.watcher.watch(path)                           # bản vừa ghi là của mình, không báo
            s.noticed = False
            s.slot.drop()
        except Exception as err:
            LOG.exception("Lỗi lưu bản vẽ %s", path)
            problem = why(err)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._sync()
        if problem:
            self.warn(problem)
            return False
        self.settings.setValue("draft_dir", os.path.dirname(path))
        self.line.say(tr("Đã lưu: {fn}", fn=path))
        return True

    def _ask_path(self, s: Sheet) -> str:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, tr("Lưu bản vẽ DXF"), os.path.join(self._folder(), s.title), KIND)
        if not path or path.lower().endswith(".dxf"):
            return path
        path += ".dxf"                                      # hộp thoại chưa hỏi ghi đè cho tên này
        B = QtWidgets.QMessageBox
        if os.path.exists(path) and B.question(self, tr(TITLE), tr("File {fn} đã có. Ghi đè?", fn=path), B.Yes | B.No, B.No) != B.Yes:
            return ""
        return path

    # ------------------------------------------------------------ đóng

    def _keep(self, s: Sheet) -> bool:
        """Hỏi lưu trước khi bỏ bản vẽ; False: người dùng bấm Huỷ hoặc không lưu được."""
        self.props.commit()
        s.runner.cancel()
        s.canvas.refresh()
        self._sync()
        if not s.draft.dirty:
            return True
        self.tabs.setCurrentWidget(s.canvas)
        got = self._ask(tr("Bản vẽ {fn} chưa lưu. Lưu lại không?", fn=s.title), "Lưu", "Không lưu", "Huỷ")
        return self._save(s, s.draft.path) if got == "Lưu" else got == "Không lưu"

    def _ask(self, text: str, yes: str, no: str, cancel: str) -> str:
        """Hỏi bằng 3 nút -> chữ của nút đã bấm; Esc, nút ✕ là `cancel`."""
        B = QtWidgets.QMessageBox
        box = B(B.Question, tr(TITLE), text, parent=self)
        buttons = [(box.addButton(tr(t), role), t) for t, role in ((yes, B.AcceptRole), (no, B.DestructiveRole), (cancel, B.RejectRole))]
        box.setEscapeButton(buttons[-1][0])
        box.exec()
        got = box.clickedButton()
        box.deleteLater()
        return next((t for b, t in buttons if b is got), cancel)

    # ------------------------------------------------------------ file đổi bên ngoài, bản dự phòng

    def _file_changed(self, s: Sheet) -> None:
        if s in self.sheets and s.watcher.stale():
            s.noticed = True
            self._sync()

    def _dismiss(self) -> None:
        self.sheet.noticed = False
        self._sync()

    def reload(self, s: Sheet) -> bool:
        """Đọc lại file từ đĩa vào đúng tab đó, giữ nguyên chỗ đang nhìn."""
        self.props.commit()
        B, path = QtWidgets.QMessageBox, s.draft.path
        if s.draft.dirty and B.question(self, tr(TITLE), tr("Bản vẽ {fn} có thay đổi chưa lưu, nạp lại thì mất các thay đổi đó. Nạp lại?",
                                                           fn=s.title), B.Yes | B.No, B.No) != B.Yes:
            return False
        new = self._read(path, self.tabs.indexOf(s.canvas))
        if new is None:
            return False
        new.canvas.look_like(s.canvas)
        s.runner.cancel()
        self._drop(s)
        self._sync()
        self.line.say(tr("Đã nạp lại: {fn}", fn=path))
        return True

    def offer_restore(self) -> None:
        """Lần trước bị sập: hỏi mở lại các bản vẽ đang làm dở."""
        found = autosave.pending()
        if not found:
            return
        names = "\n".join(tr("{name}, tự lưu lúc {when}", name=b.source or b.name, when=b.when) for b in found[-LISTED:])
        if len(found) > LISTED:
            names = "…\n" + names
        got = self._ask(tr("Lần trước phần mềm bị tắt đột ngột. Mở lại bản vẽ đang làm dở?") + "\n\n" + names,
                        "Mở lại", "Bỏ, không cần nữa", "Để sau")
        if got == "Mở lại":
            for b in found:
                self._restore(b)
        elif got != "Để sau":
            for b in found:
                autosave.discard(b)

    def _restore(self, b: autosave.Backup) -> None:
        slot, before = autosave.Slot(), self.sheet
        if not slot.adopt(b):                               # cửa sổ khác vừa mở lại bản này
            return
        s = self._read(b.source, backup=b)
        if s is None:
            slot.lock.unlock()                              # không đọc được: bản dự phòng để nguyên
            return
        s.slot, slot.done = slot, (s.draft.rev, s.draft.path)
        if before.untouched:
            self._drop(before)
        self._sync()

    def close_sheet(self, s: Sheet) -> bool:
        if not self._keep(s):
            return False
        if len(self.sheets) == 1:                           # luôn còn 1 bản vẽ
            self.new_file()
        self._drop(s)
        return True

    def closeEvent(self, ev):
        if self._reading or not all(self._keep(s) for s in list(self.sheets)):
            ev.ignore()
            return
        ev.accept()
        self.autosave.stop()
        cad_console.stop(wait=False)
        for s in self.sheets:
            s.watcher.stop()
        self.closed.emit()

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() == QtCore.QEvent.ActivationChange and self.isActiveWindow() and cad_formats():
            cad_paste.warm()                                # vừa từ AutoCAD sang: mở sẵn bộ đổi DWG, lát nữa dán khỏi chờ

    # ------------------------------------------------------------ kéo thả

    def dragEnterEvent(self, ev):
        if _dropped(ev):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        names = _dropped(ev)                                # trả lời phần mềm kéo thả trước rồi mới đọc file, lần lượt từng file
        QtCore.QTimer.singleShot(0, self, lambda: [self.open_path(name) for name in names])


def _dropped(ev) -> list[str]:
    return [u.toLocalFile() for u in ev.mimeData().urls() if u.toLocalFile().lower().endswith(".dxf")]
