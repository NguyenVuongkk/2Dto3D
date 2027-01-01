"""Cửa sổ "Jig từ PCB": nạp ODB++ (hoặc Gerber + BOM + pick and place), tự khoét hốc tránh linh kiện, xuất DXF đúng quy tắc layer.

Bên trái là file và thông số, giữa là hình xem trước, dưới là bảng kích thước linh kiện và danh sách báo lỗi. Mỗi lần đổi
thông số thì tính lại ở luồng nền, giao diện không đứng hình. Còn báo lỗi đỏ thì không cho xuất.
"""
from __future__ import annotations

import gc
import json
import logging
import os
import traceback
from dataclasses import asdict, replace

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import pcb_jig as pj
from ..core.part3d_hole import SIZES
from ..core.pcb_board import BOT, OTHER, SIDE_NAMES, TOP
from ..core.pcb_job import PcbJob, Result, export, file_name
from ..core.pcb_match import KINDS, Layout
from ..core.rules import fmt
from ..core.safe_file import why
from ..i18n import tr
from . import busy, theme
from .pcb_sizes import SizePanel
from .pcb_view import JigView, depth_color
from .widgets import NoWheelCombo

LOG = logging.getLogger("jig2d3d")
APP = "Jig 2D → 3D"
WAIT_MS = 350               # gõ / bấm xong bấy lâu mới tính lại
FILES = "ODB++ / Gerber / BOM / Pick and place (*.tgz *.zip *.tar *.gz *.gbr *.ger *.g* *.drl *.xln *.txt *.csv *.xlsx *.xls *.pos *.mnt);;" \
        "(*.*)"
# ô nhập theo từng loại jig: (tên trong Params, nhãn, nhỏ nhất, lớn nhất, bước, gợi ý, các loại jig dùng tới)
ALL, SMT = (pj.PRINT, pj.CARRIER, pj.CORNER), (pj.CARRIER, pj.CORNER)
FIELDS = (
    ("pcb", "Độ dày PCB", 0.0, 6.0, 0.1, "Độ dày thật của PCB, phải nhập cho từng đơn.", SMT),
    ("proud", "PCB nhô cao hơn", 0.0, 2.0, 0.05, "PCB cao hơn mặt jig (hoặc mặt miếng chữ L) bấy nhiêu.", SMT),
    ("gap", "Khe hở ngang", 0.2, 10.0, 0.5, "Từ linh kiện tới thành hốc. Giảm bớt nếu PCB còn ít chỗ đỡ.", ALL),
    ("radius", "Góc bo R", 0.5, 10.0, 0.5, "Bán kính nhỏ nhất của góc hốc, theo dao phay.", ALL),
    ("depth", "Độ sâu hốc", 1.0, 30.0, 0.5, "Jig in thiếc: mọi linh kiện chung 1 độ sâu.", (pj.PRINT,)),
    ("floor_gap", "Khe hở đáy", 0.0, 3.0, 0.1, "Từ đỉnh linh kiện tới đáy hốc.", ALL),
    ("tol", "Chênh cao trong 1 nhóm", 0.1, 5.0, 0.1, "Linh kiện cao lệch nhau không quá mức này thì chung 1 bậc.", SMT),
)
PLATE = ("length", "width", "thick")
STOPS = (("stop_len", "Chữ L: dài cạnh", 8.0, 100.0, 1.0), ("stop_wide", "Chữ L: rộng", 4.0, 30.0, 1.0),
         ("stop_thick", "Chữ L: dày", 1.0, 20.0, 0.5))
HAND = (("dx", "Dời ngang", -2000, 2000, 1, " mm"), ("dy", "Dời dọc", -2000, 2000, 1, " mm"), ("angle", "Xoay", -360, 360, 90, "°"),
        ("nx", "Số bo theo hàng ngang", 1, 50, 1, ""), ("ny", "Số bo theo hàng dọc", 1, 50, 1, ""),
        ("px", "Bước ngang", 0, 1000, 1, " mm"), ("py", "Bước dọc", 0, 1000, 1, " mm"))
HEADS = ("1. File của khách", "2. Loại jig", "3. Phôi")
KEEP_OUT = (*PLATE, "down", "pcb", "low_ok", "lost_height")       # của riêng từng đơn: không nhớ sang đơn sau
TEXTS = (*(f[1] for f in FIELDS), *(f[5] for f in FIELDS), *(s[1] for s in STOPS), *(h[1] for h in HAND), *HEADS, *KINDS.values(),
         *pj.KINDS.values(), *pj.MATERIALS, "Dài", "Rộng", "Dày", "kho", "kho, theo vỏ", "tên vỏ IPC")     # chữ dịch qua biến (test soát)


class Num(QtWidgets.QDoubleSpinBox):
    """Ô số trong khung cuộn: bỏ qua con lăn chuột (kẻo cuộn khung mà đổi số), gõ dấu phẩy hay chấm đều được."""

    def __init__(self, lo, hi, step, suffix=" mm"):
        super().__init__()
        self.setLocale(QtCore.QLocale.c())
        self.setDecimals(3)
        self.setRange(lo, hi)
        self.setSingleStep(step)
        self.setSuffix(suffix)
        self.setKeyboardTracking(False)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)

    def wheelEvent(self, ev):
        ev.ignore()

    def textFromValue(self, v):
        return fmt(v)

    def validate(self, text, pos):
        return super().validate(text.replace(",", "."), pos)

    def valueFromText(self, text):
        return super().valueFromText(text.replace(",", "."))


class _Work(QtCore.QThread):
    """Tính 1 lượt ở luồng nền."""
    done = QtCore.Signal(object, object)            # (kết quả, lỗi)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(), None)
        except Exception as e:  # noqa: BLE001 – đưa về luồng giao diện để báo
            LOG.error("Jig từ PCB: %s", traceback.format_exc())
            self.done.emit(None, e)


class PcbWindow(QtWidgets.QWidget):
    closed = QtCore.Signal()
    saved = QtCore.Signal(str)                      # vừa xuất DXF và muốn mở bằng cửa sổ chính để dựng 3D

    def __init__(self, parent, settings):
        super().__init__(parent, QtCore.Qt.Window)
        self.settings = settings
        self.job: PcbJob | None = None
        self.result: Result | None = None
        self.work: _Work | None = None
        self._again = self._filling = False
        self._own_plate = False                     # người dùng đã tự gõ cỡ phôi
        self.setWindowTitle(tr("Jig từ PCB"))
        self.resize(1320, 820)
        self.setAcceptDrops(True)
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(WAIT_MS)
        self.timer.timeout.connect(self._start)
        self._build()
        self._kind_changed()
        self._state()

    # ------------------------------------------------------------------ giao diện
    def _build(self):
        self.setStyleSheet(f"PcbWindow {{ background-color: {theme.BG}; }}")
        self.setAttribute(QtCore.Qt.WA_StyledBackground)
        inner = QtWidgets.QWidget()
        side = QtWidgets.QVBoxLayout(inner)
        side.setContentsMargins(0, 0, 8, 0)
        self._build_files(side)
        self._build_params(side)
        self._build_layout(side)
        side.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidget(inner)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        scroll.setFixedWidth(390)

        self.view = JigView()
        self.sizes = SizePanel(self, self.settings)
        self.sizes.changed.connect(self.refresh)
        self.sizes.chosen.connect(self.view.choose)
        self.view.picked.connect(lambda k: self.sizes.select_keys({k}, show=True))
        self.issues = QtWidgets.QListWidget()
        self.issues.setWordWrap(True)
        self.issues.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.issues.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
        self.issues.setTextElideMode(QtCore.Qt.ElideNone)
        self.issues.setResizeMode(QtWidgets.QListView.Adjust)
        self.issues.itemClicked.connect(self._show_issue)
        self.issues.currentItemChanged.connect(lambda it, _: self._show_issue(it))
        self.lbl_issues = QtWidgets.QLabel()
        theme.set_prop(self.lbl_issues, role="heading")
        right = QtWidgets.QWidget()
        r = QtWidgets.QVBoxLayout(right)
        r.setContentsMargins(0, 0, 0, 0)
        r.addWidget(self.lbl_issues)
        r.addWidget(self.issues, 1)

        self.low_ok = QtWidgets.QCheckBox()
        self.low_ok.toggled.connect(self._changed)
        self.lost_row = QtWidgets.QWidget()
        lost = QtWidgets.QHBoxLayout(self.lost_row)
        lost.setContentsMargins(0, 0, 0, 0)
        lost.addWidget(QtWidgets.QLabel(tr("Chiều cao cho pad không rõ linh kiện:")))
        self.lost_height = Num(0, 60, 0.5)
        self.lost_height.setSpecialValueText(tr("chưa nhập"))
        self.lost_height.valueChanged.connect(self._changed)
        lost.addWidget(self.lost_height)
        lost.addStretch(1)
        r.addWidget(self.low_ok)
        r.addWidget(self.lost_row)
        self.low_ok.hide()
        self.lost_row.hide()

        low = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        low.addWidget(self.sizes)
        low.addWidget(right)
        low.setSizes([600, 340])
        top = QtWidgets.QWidget()
        box = QtWidgets.QVBoxLayout(top)
        box.setContentsMargins(0, 0, 0, 0)
        self.lbl_sum = QtWidgets.QLabel()
        self.lbl_sum.setWordWrap(True)
        self.lbl_sum.setTextFormat(QtCore.Qt.RichText)
        box.addWidget(self.lbl_sum)
        box.addWidget(self.view, 1)
        main = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        main.addWidget(top)
        main.addWidget(low)
        main.setSizes([450, 310])
        main.setChildrenCollapsible(False)

        foot = QtWidgets.QHBoxLayout()
        self.lbl_state = QtWidgets.QLabel()
        self.lbl_state.setWordWrap(True)
        foot.addWidget(self.lbl_state, 1)
        self.b_dxf = QtWidgets.QPushButton(tr("Xuất DXF..."))
        self.b_dxf.clicked.connect(lambda: self.save(False))
        self.b_3d = QtWidgets.QPushButton(tr("Xuất DXF và dựng 3D"))
        theme.set_prop(self.b_3d, primary="true")
        self.b_3d.clicked.connect(lambda: self.save(True))
        foot.addWidget(self.b_dxf)
        foot.addWidget(self.b_3d)
        body = QtWidgets.QVBoxLayout()
        body.addWidget(main, 1)
        body.addLayout(foot)
        lay = QtWidgets.QHBoxLayout(self)
        lay.addWidget(scroll)
        lay.addLayout(body, 1)

    def _heading(self, lay, text):
        lb = QtWidgets.QLabel(tr(text))
        theme.set_prop(lb, role="heading")
        lay.addWidget(lb)
        return lb

    def _build_files(self, lay):
        self._heading(lay, HEADS[0])
        row = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton(tr("Chọn file..."))
        b.setToolTip(tr("ODB++ (.tgz, .zip), hoặc chọn cùng lúc Gerber viền panel + Gerber kem hàn + file khoan + BOM + pick and place."))
        b.clicked.connect(self.pick_files)
        theme.set_prop(b, primary="true")
        d = QtWidgets.QPushButton(tr("Chọn thư mục..."))
        d.clicked.connect(self.pick_folder)
        row.addWidget(b, 1)
        row.addWidget(d, 1)
        lay.addLayout(row)
        self.files = QtWidgets.QTableWidget(0, 2)
        self.files.setHorizontalHeaderLabels([tr("File"), tr("Loại")])
        self.files.verticalHeader().hide()
        self.files.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.files.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.files.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.files.setColumnWidth(1, 150)
        self.files.hide()
        lay.addWidget(self.files)
        self.hint = QtWidgets.QLabel(tr("Kéo thả file vào cửa sổ này cũng được. Không có ODB++ thì cần Gerber (viền panel, kem hàn), BOM và pick "
                                        "and place."))
        self.hint.setWordWrap(True)
        theme.set_prop(self.hint, role="muted")
        lay.addWidget(self.hint)
        self.step = NoWheelCombo()
        self.step.setToolTip(tr("Bước trong ODB++: chọn panel (nhiều bo) hay bo đơn."))
        self.step.currentIndexChanged.connect(self._step_changed)
        self.step.hide()
        lay.addWidget(self.step)

    def _build_params(self, lay):
        self._heading(lay, HEADS[1])
        self.kind = NoWheelCombo()
        for k, text in pj.KINDS.items():
            self.kind.addItem(tr(text), k)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.down = NoWheelCombo()
        for data in ("", TOP, BOT):
            self.down.addItem("", data)
        self._name_sides()
        self.down.currentIndexChanged.connect(self._changed)
        self.form = form = QtWidgets.QFormLayout()
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        form.addRow(tr("Loại"), self.kind)
        form.addRow(tr("Mặt úp xuống jig"), self.down)
        self.f: dict[str, Num] = {}
        for name, label, lo, hi, step, tip, _ in FIELDS:
            s = self.f[name] = Num(lo, hi, step)
            s.setToolTip(tr(tip))
            s.valueChanged.connect(self._changed)
            form.addRow(tr(label), s)
        self.f["pcb"].setSpecialValueText(tr("chưa nhập"))
        self.pins = QtWidgets.QCheckBox(tr("Khoét thủng tránh chân cắm mặt kia"))
        self.pins.setToolTip(tr("Bỏ tích nếu lúc đặt lên jig này chưa cắm linh kiện chân. Gerber không ghi lỗ nào có chân nên phần mềm coi mọi "
                                "lỗ mạ đủ to là lỗ chân cắm."))
        self.pins.toggled.connect(self._changed)
        form.addRow(self.pins)
        self.f["pin_gap"] = Num(0.5, 10, 0.5)
        self.f["pin_min"] = Num(0.1, 5, 0.05)
        self.f["pin_min"].setToolTip(tr("Lỗ mạ nhỏ hơn mức này là lỗ via, không phải lỗ chân cắm."))
        form.addRow(tr("Cách chân cắm"), self.f["pin_gap"])
        form.addRow(tr("Lỗ chân cắm từ Ø"), self.f["pin_min"])
        for n in ("pin_gap", "pin_min"):
            self.f[n].valueChanged.connect(self._changed)
        for name, label, lo, hi, step in STOPS:
            s = self.f[name] = Num(lo, hi, step)
            s.valueChanged.connect(self._changed)
            form.addRow(tr(label), s)
        self.screw = NoWheelCombo()
        self.screw.addItems(list(SIZES))
        self.screw.currentIndexChanged.connect(self._changed)
        form.addRow(tr("Chữ L: ốc"), self.screw)
        lay.addLayout(form)

        self._heading(lay, HEADS[2])
        grid = QtWidgets.QGridLayout()
        for c, (name, label, hi) in enumerate((("length", "Dài", 2000), ("width", "Rộng", 2000), ("thick", "Dày", 100))):
            s = self.f[name] = Num(0, hi, 5 if c < 2 else 1, "")
            s.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
            s.setSpecialValueText("–")                  # chưa nạp file, hoặc xoá trống = lấy cỡ gợi ý
            s.valueChanged.connect(self._plate_typed)
            grid.addWidget(QtWidgets.QLabel(tr(label) + " (mm)"), 0, c)
            grid.addWidget(s, 1, c)
        lay.addLayout(grid)
        row = QtWidgets.QHBoxLayout()
        self.material = NoWheelCombo()
        for m in pj.MATERIALS:
            self.material.addItem(tr(m), m)
        self.material.setToolTip(tr("Vật liệu quyết định thành mỏng nhất được để lại giữa 2 hốc."))
        self.material.currentIndexChanged.connect(self._changed)
        self.b_plate = QtWidgets.QPushButton(tr("Cỡ gợi ý"))
        self.b_plate.setToolTip(tr("Lấy lại cỡ phôi theo panel: chừa quanh panel vừa đủ, chẵn 5 mm."))
        self.b_plate.clicked.connect(self.suggest)
        row.addWidget(self.material, 1)
        row.addWidget(self.b_plate)
        lay.addLayout(row)

    def _build_layout(self, lay):
        """Cách đặt pick and place lên panel, chỉ cần khi máy không tự khớp được."""
        self.by_hand = QtWidgets.QCheckBox(tr("Tự đặt bo trong panel bằng tay"))
        self.by_hand.setToolTip(tr("Dùng khi khung linh kiện không nằm trên pad: pick and place khác gốc toạ độ với Gerber mà máy không tự khớp được."))
        self.by_hand.toggled.connect(self._hand_toggled)
        lay.addWidget(self.by_hand)
        self.hand = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(self.hand)
        form.setContentsMargins(0, 0, 0, 0)
        self.h: dict[str, QtWidgets.QAbstractSpinBox] = {}
        for name, label, lo, hi, step, suffix in HAND:
            s = self.h[name] = Num(lo, hi, step, suffix)
            s.valueChanged.connect(self._hand_changed)
            form.addRow(tr(label), s)
        for n in ("nx", "ny"):
            self.h[n].setDecimals(0)
        lay.addWidget(self.hand)
        self.by_hand.hide()
        self.hand.hide()

    # ------------------------------------------------------------------ thông số
    def _name_sides(self, auto: str = ""):
        text = tr("Tự chọn: mặt ít linh kiện") + (f" ({SIDE_NAMES[auto]})" if auto else "")
        for i, t in enumerate((text, SIDE_NAMES[TOP], SIDE_NAMES[BOT])):
            self.down.setItemText(i, t)

    def params(self) -> pj.Params:
        vals = {n: s.value() for n, s in self.f.items()}
        return pj.Params(kind=self.kind.currentData(), down=self.down.currentData(), material=self.material.currentData(), pins=self.pins.isChecked(),
                         low_ok=self.low_ok.isChecked() and not self.low_ok.isHidden(),
                         lost_height=0.0 if self.lost_row.isHidden() else self.lost_height.value(), screw=self.screw.currentText(), **vals)

    def _fill(self, p: pj.Params):
        self._filling = True
        for n, s in self.f.items():
            s.setValue(getattr(p, n))
        self.pins.setChecked(p.pins)
        self.material.setCurrentIndex(max(0, self.material.findData(p.material)))
        self.screw.setCurrentText(p.screw)
        self._filling = False

    def _kind_changed(self, *_):
        """Đổi loại jig: nạp thông số đã nhớ của loại đó, giữ độ dày PCB đang nhập; hiện đúng các ô cần dùng."""
        kind, pcb = self.kind.currentData(), self.f["pcb"].value()
        old = getattr(self, "_kind", None)
        if old and old != kind:
            self._remember(old)
        self._kind = kind
        try:
            data = json.loads(str(self.settings.value(f"pcb_params_{kind}", "") or "{}"))
        except ValueError:
            data = {}
        self._fill(replace(pj.Params.load({**(data if isinstance(data, dict) else {}), "kind": kind}), pcb=pcb))
        self._show_fields()
        self._own_plate = False
        self._suggest_quiet()
        self._changed()

    def _show_fields(self):
        kind = self._kind
        for name, *_, kinds in FIELDS:
            self.form.setRowVisible(self.f[name], kind in kinds)
        for name, *_ in STOPS:
            self.form.setRowVisible(self.f[name], kind == pj.CORNER)
        self.form.setRowVisible(self.screw, kind == pj.CORNER)
        gerber = self.job is not None and self.job.board is not None and self.job.board.kind == "gerber"
        self.form.setRowVisible(self.f["pin_min"], gerber)

    def _remember(self, kind: str | None = None):
        kind = kind or self._kind
        data = {k: v for k, v in asdict(replace(self.params(), kind=kind)).items() if k not in KEEP_OUT}
        self.settings.setValue(f"pcb_params_{kind}", json.dumps(data, ensure_ascii=False))
        self.settings.setValue("pcb_kind", kind)

    def _changed(self, *_):
        if not self._filling:
            self._state()
            self.timer.start()

    def _plate_typed(self, *_):
        if not self._filling:
            self._own_plate = True
            self._changed()

    def suggest(self):
        self._own_plate = False
        self._suggest_quiet()
        self._changed()

    def _suggest_quiet(self):
        if self._own_plate or self.job is None or self.job.board is None:
            return
        self._filling = True
        for n, v in zip(PLATE, pj.suggest_plate(self.job.board, self.params())):
            self.f[n].setValue(v)
        self._filling = False

    # ------------------------------------------------------------------ nạp file
    def _start_dir(self) -> str:
        return str(self.settings.value("pcb_dir", "") or self.settings.value("last_dir", ""))

    def pick_files(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, tr("Chọn ODB++, hoặc chọn cùng lúc Gerber + BOM + pick and place"), self._start_dir(), FILES)
        if paths:
            self.load(paths)

    def pick_folder(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, tr("Chọn thư mục file của khách"), self._start_dir())
        if path:
            self.load([path])

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        paths = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        if paths:
            QtCore.QTimer.singleShot(0, lambda: self.load(paths))       # trả lời phần mềm kéo thả trước đã

    def load(self, paths: list[str]):
        try:
            job = busy.run(self, tr("Đang đọc file của khách..."), lambda: PcbJob(paths))
        except Exception as e:  # noqa: BLE001 – file khách gửi đủ kiểu: báo lý do, không tắt phần mềm
            self._error(e)
            return
        self.settings.setValue("pcb_dir", os.path.dirname(os.path.abspath(paths[0])))
        self.job, self._own_plate = job, False
        self.sizes.new_job()
        self._filling = True                    # thứ của riêng đơn trước: bỏ
        self.down.setCurrentIndex(0)
        self.low_ok.setChecked(False)
        self.lost_height.setValue(0)
        self.f["pcb"].setValue(0)
        self.by_hand.setChecked(False)
        self._filling = False
        self.setWindowTitle(f"{tr('Jig từ PCB')} — {job.name}")
        self._fill_files()
        self.reread()

    def _fill_files(self):
        t, files = self.files, self.job.files
        t.setRowCount(0)
        t.setRowCount(len(files))
        for n, f in enumerate(files):
            it = QtWidgets.QTableWidgetItem(f.name.replace("\\", "/").rsplit("/", 1)[-1])
            it.setToolTip(f.name)
            t.setItem(n, 0, it)
            cb = NoWheelCombo()
            for k, text in KINDS.items():
                if k != "odb" or f.kind == "odb":
                    cb.addItem(tr(text), k)
            cb.setCurrentIndex(cb.findData(f.kind))
            cb.currentIndexChanged.connect(lambda _, n=n, cb=cb: self._kind_of(n, cb.currentData()))
            t.setCellWidget(n, 1, cb)
        t.show()
        t.setFixedHeight(min(210, t.horizontalHeader().sizeHint().height() + 6 + sum(t.rowHeight(r) for r in range(len(files)))))
        self.hint.hide()

    def _kind_of(self, n: int, kind: str):
        self.job.files[n].kind = kind
        self.reread()

    def _step_changed(self, *_):
        if not self._filling and self.job is not None and self.step.currentData():
            self.job.step = self.step.currentData()
            self._own_plate = False
            self.reread()

    def _hand_toggled(self, on: bool):
        self.hand.setVisible(on)
        if self._filling or self.job is None:
            return
        if on and self.job.fit is not None:             # bắt đầu từ chỗ máy đã khớp được
            spots = next((v for v in self.job.fit.spots.values() if v), [])
            self._filling = True
            if spots:
                self.h["dx"].setValue(float(spots[0][0, 2]))
                self.h["dy"].setValue(float(spots[0][1, 2]))
            self._filling = False
        self._hand_changed()

    def _hand_changed(self, *_):
        if self._filling or self.job is None:
            return
        v = {n: s.value() for n, s in self.h.items()}
        self.job.layout = Layout(v["dx"], v["dy"], v["angle"], int(v["nx"]), int(v["ny"]), v["px"], v["py"]) if self.by_hand.isChecked() else None
        self.reread()

    def reread(self):
        """Đọc lại mạch: sau khi chọn file, đổi loại file, đổi bước ODB++ hoặc cách đặt bo."""
        job = self.job
        try:
            busy.run(self, tr("Đang đọc mạch..."), job.read)
        except Exception as e:  # noqa: BLE001
            job.board = self.result = None
            self.view.clear()
            self.sizes.set_rows([])
            self._show_issues([pj.Issue(pj.ERROR, tr(why(e, reading=True)))])
            self.lbl_sum.clear()
            LOG.error("Jig từ PCB: %s", traceback.format_exc())
            self._state()
            return
        self._filling = True
        self.step.clear()
        for n, comps, boards in job.steps():
            self.step.addItem(tr("{s}: {b} bo, {n} linh kiện", s=n, b=boards, n=comps), n)
        self.step.setCurrentIndex(max(0, self.step.findData(job.step)))
        self.step.setVisible(self.step.count() > 1)
        self._filling = False
        gerber = job.board.kind == "gerber"
        self.by_hand.setVisible(gerber and bool(job.board.comps))
        self.hand.setVisible(gerber and self.by_hand.isChecked())
        self._show_fields()
        self._suggest_quiet()
        self.refresh()

    # ------------------------------------------------------------------ tính lại ở luồng nền
    def refresh(self):
        self.timer.stop()
        self._start()

    def _start(self):
        job = self.job
        if job is None or job.board is None:
            return
        if self.work is not None:                       # đang tính: xong lượt này thì tính lại với số mới
            self._again = True
            return
        params, store, sure = self.params(), self.sizes.lookup(), frozenset(self.sizes.sure)
        self.work = _Work(lambda: (job, job.make(params, store, sure)))
        self.work.done.connect(self._made)
        gc.disable()                                    # bộ dọn rác chạy ở luồng nền có thể huỷ nhầm đối tượng Qt
        self.work.start()
        self._state()

    def _made(self, res, err):
        self.work.wait()
        self.work = None
        gc.enable()
        again, self._again = self._again, False
        if res is not None and res[0] is self.job and self.job.board is not None:
            self._show(res[1])
        elif err is not None:
            self.result = None
            self._error(err)
        if again:
            self._start()
        else:
            self._state()

    def _show(self, res: Result):
        self.result, jig = res, res.jig
        self._name_sides(jig.down if not self.down.currentData() else "")
        self.view.show_jig(jig)
        self.sizes.set_rows(res.rows, SIDE_NAMES[jig.down])
        self.view.choose(self.sizes.selected_keys())
        self.low_ok.setText(tr("Đã kiểm: các mã chưa có chiều cao đều không cao quá {h} mm", h=fmt(jig.params.high_limit)))
        self.low_ok.setVisible(jig.params.kind == pj.PRINT and any(c.height is None for _, _, c in jig.items if c is not None))
        self.lost_row.setVisible(bool(jig.lost))
        self._show_issues(jig.issues)
        n = {s: sum(c.side == s for c in res.board.comps) for s in (TOP, BOT)}
        parts = [tr("Mặt {s} úp xuống jig ({a} linh kiện, mặt kia {b})", s=SIDE_NAMES[jig.down], a=n[jig.down], b=n[OTHER[jig.down]]),
                 tr("{n} bo", n=res.board.boards), "<b>" + tr("jig đỡ {p} diện tích PCB", p=f"{jig.support:.0%}") + "</b>"]
        steps = [f'<span style="color:{depth_color(i, len(jig.pockets))}">■</span> F{fmt(k.depth)} ({k.count})' for i, k in enumerate(jig.pockets)]
        if not jig.windows.is_empty:
            steps.append("□ " + tr("khoét thủng"))
        self.lbl_sum.setText(" · ".join(parts) + ("<br>" + tr("Độ sâu hốc (số linh kiện):") + " " + "&nbsp; ".join(steps) if steps else ""))

    def _show_issues(self, issues: list[pj.Issue]):
        self.issues.blockSignals(True)
        self.issues.clear()
        for i in issues:
            it = QtWidgets.QListWidgetItem(i.text)
            it.setForeground(QtGui.QColor(theme.LEVEL_COLORS[i.level]))
            it.setData(QtCore.Qt.UserRole, i)
            self.issues.addItem(it)
        self.issues.setCurrentRow(-1)
        self.issues.blockSignals(False)
        red, yellow = (sum(i.level == lv for i in issues) for lv in (pj.ERROR, pj.WARNING))
        self.lbl_issues.setText(tr("Báo lỗi: {a} đỏ, {b} vàng", a=red, b=yellow) if red or yellow else tr("Không có lỗi"))
        theme.set_prop(self.lbl_issues, tone="error" if red else "warning" if yellow else "success")

    def _show_issue(self, it):
        if it is not None:
            i = it.data(QtCore.Qt.UserRole)
            self.view.mark(i.spots, i.level)

    def _state(self):
        """Nút xuất và dòng trạng thái: chỉ xuất được khi hình đang xem đúng với thông số và không còn lỗi đỏ."""
        waiting = self.work is not None or self.timer.isActive()
        ready = self.result is not None and not waiting and not self.result.jig.errors
        for b in (self.b_dxf, self.b_3d):
            b.setEnabled(ready)
        if self.job is None:
            text, tone = tr("Chọn file của khách để bắt đầu."), "muted"
        elif waiting:
            text, tone = tr("Đang tính..."), "info"
        elif self.result is None:
            text, tone = tr("Chưa đọc được mạch, xem dòng báo lỗi."), "error"
        elif not ready:
            text, tone = tr("Còn {n} lỗi đỏ nên chưa xuất được. Bấm vào dòng lỗi để thấy chỗ bị.", n=len(self.result.jig.errors)), "error"
        else:
            text, tone = tr("Mọi linh kiện đều nằm trong hốc đủ sâu. Xuất được."), "success"
        self.lbl_state.setText(text)
        theme.set_prop(self.lbl_state, tone=tone)

    # ------------------------------------------------------------------ xuất
    def _error(self, e):
        LOG.error("Jig từ PCB: %s", e, exc_info=e if isinstance(e, BaseException) else None)
        QtWidgets.QMessageBox.warning(self, APP, tr(why(e)) if isinstance(e, BaseException) else e)

    def save(self, then_3d: bool):
        if self.result is None or self.result.jig.errors:
            return
        jig = self.result.jig
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, tr("Lưu bản vẽ jig"), os.path.join(self.job.folder, file_name(jig)), "DXF (*.dxf)")
        if path:
            self.save_to(path if path.lower().endswith(".dxf") else path + ".dxf", then_3d)

    def save_to(self, path: str, then_3d: bool = False) -> bool:
        jig = self.result.jig
        try:
            left = busy.run(self, tr("Đang ghi bản vẽ và đọc lại để soát..."), lambda: export(jig, path))
        except Exception as e:  # noqa: BLE001
            self._error(e)
            return False
        self._remember()
        if left:
            self._error(tr("KHÔNG DÙNG bản vẽ này: đọc lại file thấy {n} linh kiện còn cấn ({list}). Hãy báo lại kèm file của đơn này.", n=len(left),
                           list=", ".join(left[:10])))
            return False
        self.lbl_state.setText(tr("Đã lưu và đọc lại để soát: không linh kiện nào cấn. {f}", f=path))
        theme.set_prop(self.lbl_state, tone="success")
        if then_3d:
            self.hide()                                 # cửa sổ này luôn nằm trên cửa sổ chính: ẩn đi cho thấy hình 3D
            self.saved.emit(path)
        return True

    def closeEvent(self, ev):
        self.timer.stop()
        if self.work is not None:
            self.work.done.disconnect(self._made)
            self.work.wait()
            self.work = None
            gc.enable()
        self._remember()
        super().closeEvent(ev)
        self.closed.emit()
