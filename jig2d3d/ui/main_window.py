"""Cửa sổ chính."""
from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
import traceback

from PySide6 import QtCore, QtGui, QtWidgets

from .. import __version__, i18n
from ..i18n import LANGS, Bind, tr
from ..core.materials import COLOR_MAP as MATERIALS
from ..core.naming_config import get_load_warning
from ..core.rules import KINDS, LayerRule, fmt, is_gerber_layer
from ..core.safe_file import check_writable, why
from . import busy, lazy, theme
from .contrast import aci_rgb
from .issue_actions import ISSUE_ROLE, IssueActions
from .icons import load_icon
from .dxf_watch import DxfWatcher
from .view2d import View2D
from .widgets import NoWheelCombo, dispose, reserve_opengl


# Thư viện nặng (ezdxf, shapely, VTK…) chỉ import khi dùng tới để cửa sổ hiện ra ngay – xem ui/lazy.py.
@lazy.lazy
def JigModel():
    from ..core.model import JigModel
    return JigModel


@lazy.lazy
def issue_points_3d():
    from ..core.model import issue_points_3d
    return issue_points_3d


@lazy.lazy
def export_notes():
    from ..core.batch import export_notes
    return export_notes


@lazy.lazy
def select_parts():
    from ..core.batch import select_parts
    return select_parts


@lazy.lazy
def build_solid():
    from ..core.solid import build_solid
    return build_solid


@lazy.lazy
def laser_lines():
    from ..core.solid import laser_lines
    return laser_lines


@lazy.lazy
def mesh_volume():
    from ..core.solid import mesh_volume
    return mesh_volume


@lazy.lazy
def asm_sets():
    from ..core.asm_sets import asm_sets
    return asm_sets


@lazy.lazy
def use_set():
    from ..core.asm_sets import use_set
    return use_set


@lazy.lazy
def save_positions():
    from ..core.assembly import save_positions
    return save_positions


@lazy.lazy
def sheet_ui():
    from . import sheet_ui
    return sheet_ui


@lazy.lazy
def collect_from_model():
    from .help_data import collect_from_model
    return collect_from_model


@lazy.lazy
def HelpDialog():
    from .help_dialog import HelpDialog
    return HelpDialog


@lazy.lazy
def NameCheckDialog():
    from .help_dialog import NameCheckDialog
    return NameCheckDialog


@lazy.lazy
def NamingSettingsDialog():
    from .settings_dialog import NamingSettingsDialog
    return NamingSettingsDialog


@lazy.lazy
def AsmJob():
    from .batch_dialog import AsmJob
    return AsmJob


@lazy.lazy
def BatchDialog():
    from .batch_dialog import BatchDialog
    return BatchDialog


@lazy.lazy
def BuildJob():
    from .batch_dialog import BuildJob
    return BuildJob


@lazy.lazy
def ExportJob():
    from .batch_dialog import ExportJob
    return ExportJob


@lazy.lazy
def render_thumbs():
    from .batch_dialog import render_thumbs
    return render_thumbs


@lazy.lazy
def View3D():
    from .view3d import View3D
    return View3D


APP = f"Jig 2D → 3D v{__version__}"
COPYRIGHT = "Bản quyền © 2026 thuộc về Nguyễn Văn Vương. Bảo lưu mọi quyền."
KIND_KEYS = list(KINDS)
EDIT_KINDS = [k for k in KIND_KEYS if k not in ("LAPGHEP", "XUAT")]
MAX_RECENT = 10
OPEN_EXT = (".dxf", ".trangthai.json", ".truockhoiphuc.json")      # file mở được bằng nút Mở DXF và kéo thả
HOVER_DELAY_MS = 60        # lướt chuột qua bảng layer không tô sáng từng dòng đi qua
WALL_DELAY_MS = 400        # đợi người dùng gõ / bấm xong ngưỡng rồi mới kiểm tra lại
COL_ON, COL_COLOR, COL_NAME, COL_KIND, COL_VAL, COL_INFO, COL_N = range(7)
HEAD = ["Hiện", "Màu", "Layer", "Loại", "Giá trị", "Ý nghĩa", "Nét"]
LOG = logging.getLogger("jig2d3d")


class LayerRuleDialog(QtWidgets.QDialog):
    """Hộp thoại sửa đầy đủ quy tắc của 1 layer (loại, mặt, độ sâu/vát, offset, góc dao V, viền/trong)."""

    def __init__(self, parent, layer: str, rule: LayerRule, has_override: bool):
        super().__init__(parent)
        self.setWindowTitle(tr("Sửa quy tắc layer: {n}", n=layer))
        self.resize(420, 290)
        self.result_rule: LayerRule | None = None
        self.reset_requested = False
        self._rule = rule

        form = QtWidgets.QFormLayout(self)
        self.cb_kind = QtWidgets.QComboBox()
        for k in EDIT_KINDS:
            self.cb_kind.addItem(tr(KINDS[k]), k)
        idx = self.cb_kind.findData(rule.kind)
        self.cb_kind.setCurrentIndex(max(0, idx))
        form.addRow(tr("Loại"), self.cb_kind)

        def dspin(lo, hi, val, suf=" mm", dec=3):
            sp = QtWidgets.QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(dec)
            sp.setSingleStep(0.1)
            sp.setSuffix(suf)
            sp.setValue(float(val or 0.0))
            return sp

        self.sp_val = dspin(0.0, 500.0, rule.chamfer if rule.kind in ("VAT", "DAO") else rule.depth)
        self.lbl_val = QtWidgets.QLabel(tr("Giá trị"))
        form.addRow(self.lbl_val, self.sp_val)

        self.cb_side = QtWidgets.QComboBox()
        self.cb_side.addItem(tr("Mặt trước"), "F")
        self.cb_side.addItem(tr("Mặt sau"), "B")
        self.cb_side.setCurrentIndex(1 if rule.side == "B" else 0)
        form.addRow(tr("Mặt gia công"), self.cb_side)

        self.sp_offset = dspin(0.0, 500.0, rule.offset)
        form.addRow(tr("Độ sâu mép vát"), self.sp_offset)

        self.sp_angle = dspin(10.0, 179.0, rule.angle or 90.0, "°", 1)
        form.addRow(tr("Góc dao V"), self.sp_angle)

        btns = QtWidgets.QHBoxLayout()
        if has_override:
            b_rst = QtWidgets.QPushButton(tr("Trả về mặc định"))
            b_rst.clicked.connect(self._do_reset)
            btns.addWidget(b_rst)
        btns.addStretch(1)
        b_ok = QtWidgets.QPushButton(tr("Áp dụng"))
        b_ok.setDefault(True)
        b_ok.clicked.connect(self._apply)
        b_cancel = QtWidgets.QPushButton(tr("Huỷ"))
        b_cancel.clicked.connect(self.reject)
        btns.addWidget(b_ok)
        btns.addWidget(b_cancel)
        form.addRow(btns)

        self.cb_kind.currentIndexChanged.connect(self._sync)
        self._sync()

    def _sync(self):
        k = self.cb_kind.currentData()
        val_labels = {"PHOI": "Chiều dày phôi", "F": "Độ sâu", "B": "Độ sâu",
                      "VAT": "Cạnh vát C", "DAO": "Vát đỉnh C", "VTOOL": "Độ sâu mũi dao"}
        has_val = k in val_labels
        self.lbl_val.setText(tr(val_labels.get(k, "Giá trị")))
        self.sp_val.setEnabled(has_val)
        self.cb_side.setEnabled(k in ("VAT", "DAO", "VTOOL"))
        self.sp_offset.setEnabled(k == "VAT")
        self.sp_angle.setEnabled(k == "VTOOL")

    def _do_reset(self):
        self.reset_requested = True
        self.accept()

    def _apply(self):
        k = self.cb_kind.currentData()
        v = self.sp_val.value()
        if k in ("PHOI", "F", "B", "VAT", "VTOOL") and v <= 0:
            QtWidgets.QMessageBox.warning(self, APP, tr("Giá trị phải lớn hơn 0."))
            return
        r = LayerRule(kind=k)
        if k in ("F", "B", "THR") and self._rule.kind == k:      # giữ vát ghi chung trong tên layer
            r.chamfer, r.offset, r.side = self._rule.chamfer, self._rule.offset, self._rule.side
        if k in ("PHOI", "F", "B"):
            r.depth = v
        elif k == "VAT":
            r.chamfer = v
            r.offset = self.sp_offset.value()
            r.side = self.cb_side.currentData()
        elif k == "DAO":
            r.chamfer = v if v > 0 else None
            r.side = self.cb_side.currentData()
        elif k == "VTOOL":
            r.depth = v
            r.angle = self.sp_angle.value()
            r.side = self.cb_side.currentData()
        self.result_rule = r
        self.accept()


def _set_names(sets, asms) -> list[str]:
    """Tên hiện ở ô Bộ lắp ráp: khung, hạng mục, hoặc bộ tổng thể."""
    return [(tr("Tổng thể") + (f" {s.name}" if s.name else "")) if a.overview else s.name for s, a in zip(sets, asms)]


class MainWindow(QtWidgets.QMainWindow):
    _name_check_sig = QtCore.Signal(str, object)

    def __init__(self):
        super().__init__()
        self._name_check_sig.connect(self._show_name_check_ui)
        self.setWindowTitle(APP)
        self.resize(1500, 900)
        self.setAcceptDrops(True)
        self.settings = QtCore.QSettings("jig2d3d", "jig2d3d")
        self.model: JigModel | None = None
        self.solid = None
        self._status3d = None
        self._filling = False
        self._working = 0                # đang đọc / phân tích bản vẽ ở luồng nền
        self._wall_timer = QtCore.QTimer(self)
        self._wall_timer.setSingleShot(True)
        self._wall_timer.setInterval(WALL_DELAY_MS)
        self._wall_timer.timeout.connect(self._apply_walls)

        # ---------------- thanh công cụ (2 hàng gọn để không tràn màn hình 1366px)
        i18n.set_lang(self.settings.value("lang", "vi"))
        self.tx = Bind()
        tb = self.addToolBar("main")
        tb.setMovable(False)
        tb.setIconSize(QtCore.QSize(16, 16))
        tb.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.act_open = tb.addAction(load_icon("open"), "", self.open_dialog)
        self.tx.add(self.act_open.setText, "Mở DXF")
        self.act_open.setShortcut("Ctrl+O")
        self.tx.add(self.act_open.setToolTip, "Mở file bản vẽ DXF (Ctrl+O)")

        self.recent_menu = QtWidgets.QMenu(self)
        self.btn_recent = QtWidgets.QToolButton()
        self.btn_recent.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.btn_recent.setMenu(self.recent_menu)
        self.btn_recent.setIcon(load_icon("recent"))
        self.btn_recent.setIconSize(QtCore.QSize(16, 16))
        self.btn_recent.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.tx.add(self.btn_recent.setText, "Gần đây")
        self.tx.add(self.btn_recent.setToolTip, "Mở lại một file DXF đã dùng gần đây")
        tb.addWidget(self.btn_recent)
        self._rebuild_recent_menu()

        self.act_reload = tb.addAction(load_icon("reload"), "", self.reload)
        self.tx.add(self.act_reload.setText, "Tải lại")
        self.act_reload.setShortcut("F5")
        self.tx.add(self.act_reload.setToolTip, "Nạp lại file DXF hiện tại từ đĩa (F5)")
        self.act_reset = tb.addAction(load_icon("reset"), "", self.reset)
        self.tx.add(self.act_reset.setText, "Làm mới")
        self.tx.add(self.act_reset.setToolTip,
                    "Đưa phần mềm về trạng thái ban đầu như khi vừa mở (xoá bản vẽ, chỉnh sửa layer, mô hình 3D)")
        self.act_reset.setShortcut("Ctrl+R")
        tb.addSeparator()
        self.act_3d = tb.addAction(load_icon("make3d", "#ffffff"), "", self.make_3d)
        self.tx.add(self.act_3d.setText, "XUẤT 3D")
        self.act_3d.setShortcut("F6")
        self.tx.add(self.act_3d.setToolTip, "Dựng mô hình 3D sau gia công từ bản vẽ hiện tại (F6)")
        theme.set_prop(tb.widgetForAction(self.act_3d), primary="true")       # nút chính nền màu nhấn
        self.act_step = tb.addAction(load_icon("step"), "", self.export_step)
        self.tx.add(self.act_step.setText, "Lưu STEP")
        self.tx.add(self.act_step.setToolTip,
                    "Xuất khối đặc STEP (giữ cung tròn thật) để mở bằng SolidWorks, Inventor, NX, Creo...")
        tb.addSeparator()
        self.act_import3d = tb.addAction(load_icon("import3d"), "", self.import_3d)
        self.tx.add(self.act_import3d.setText, "Nhập 3D → block 2D")
        self.tx.add(self.act_import3d.setToolTip,
                    "Biến file STEP thành block 2D để chép vào bản vẽ lắp ghép; khi dựng 3D vẫn dùng khối gốc")
        self.act_views = tb.addAction(load_icon("views"), "", self.export_views)
        self.tx.add(self.act_views.setText, "Hình chiếu")
        self.tx.add(self.act_views.setToolTip,
                    "Xuất DXF bộ hình chiếu: hình chiếu bằng ở giữa, 4 hình bên và 4 hình trục đo ở 4 góc (bật / tắt "
                    "từng hình, xem trước rồi mới xuất). Lấy từ bản vẽ đang mở hoặc file STEP")
        self.act_drawing = tb.addAction(load_icon("drawing"), "", self.step_to_2d)
        self.tx.add(self.act_drawing.setText, "3D → bản vẽ 2D")
        self.tx.add(self.act_drawing.setToolTip,
                    "Xuất file STEP thành bản vẽ DXF gia công: cùng độ sâu chung 1 layer, nét kín, cung tròn thật")
        self.act_design = tb.addAction(load_icon("design"), "", self.open_design)
        self.tx.add(self.act_design.setText, "Thiết kế 3D")
        self.tx.add(self.act_design.setToolTip,
                    "Thiết kế linh kiện 3D như SolidWorks: sketch dán từ AutoCAD, Extrude, Revolve, Fillet, Chamfer; xuất STEP và block 2D")
        self._design = None
        self.act_draft = tb.addAction(load_icon("draft"), "", self.open_draft)
        self.tx.add(self.act_draft.setText, "Thiết kế 2D")
        self.tx.add(self.act_draft.setToolTip,
                    "Vẽ, sửa và lưu bản vẽ DXF ngay trong phần mềm, gõ lệnh tắt như AutoCAD (L, C, TR, O, F…)")
        self._draft = None
        self._draft_seen = None                        # bản vẽ đã mở sang Thiết kế 2D lần bấm trước
        self.act_wave = tb.addAction(load_icon("wave"), "", self.open_wave)
        self.tx.add(self.act_wave.setText, "Hàn sóng")
        self.tx.add(self.act_wave.setToolTip,
                    "Mô phỏng khả năng lên thiếc của jig hàn sóng: đánh giá ngay cả jig, mô phỏng dòng thiếc từng cửa hàn")
        self._wave = None
        self.act_pcb = tb.addAction(load_icon("pcb"), "", self.open_pcb)
        self.tx.add(self.act_pcb.setText, "Jig từ PCB")
        self.tx.add(self.act_pcb.setToolTip,
                    "Nạp ODB++ (hoặc Gerber + BOM + pick and place), tự khoét hốc tránh linh kiện cho jig in thiếc / jig SMT, xuất DXF và 3D")
        self._pcb = None
        tb.addSeparator()
        self.act_settings = tb.addAction(load_icon("settings"), "", self.open_settings)
        self.tx.add(self.act_settings.setText, "Cài đặt")
        self.tx.add(self.act_settings.setToolTip, "Cài đặt quy tắc đặt tên layer, tên block và danh sách vật liệu")
        self.act_help = tb.addAction(load_icon("help"), "", self.open_help)
        self.tx.add(self.act_help.setText, "Trợ giúp")
        self.tx.add(self.act_help.setToolTip, "Hướng dẫn sử dụng, quy tắc đặt tên layer và block (F1)")
        self.act_help.setShortcut("F1")

        self.addToolBarBreak()
        tb2 = self.addToolBar("dfm")
        tb2.setMovable(False)
        old = float(self.settings.value("min_wall", 0.6))     # bản cũ dùng 1 giá trị chung
        self.sp_wall = self._spin(tb2, " Thành ngang tối thiểu: ", "Thành đứng giữa 2 hốc, hoặc giữa hốc và mép phôi",
                                  float(self.settings.value("min_side", old)))
        self.sp_floor = self._spin(tb2, " Đế tối thiểu: ",
                                   "Phần còn lại theo chiều dày (đáy hốc, chỗ mặt trước và mặt sau chồng nhau)",
                                   float(self.settings.value("min_floor", old)))
        self.sp_vat = self._spin(tb2, " Hạ bậc–vát tối thiểu: ",
                                 "Chỗ mỏng nhất giữa hạ bậc phay mặt trước và mặt vát (dao V / VAT) mặt sau",
                                 float(self.settings.value("min_step_chamfer", old)))
        self.sp_corner = self._spin(tb2, " R góc trong tối thiểu: ",
                                    "Kiểm tra góc lõm sắc hoặc cung lõm nhỏ hơn bán kính dao phay (0 = tắt)",
                                    float(self.settings.value("min_corner_r", 0.0)), hi=20.0)
        for sp in (self.sp_wall, self.sp_floor, self.sp_vat, self.sp_corner):
            sp.valueChanged.connect(self._wall_changed)
        tb2.addSeparator()
        lb = QtWidgets.QLabel()
        self.tx.add(lb.setText, " Ngôn ngữ / 语言: ")
        tb2.addWidget(lb)
        self.cb_lang = QtWidgets.QComboBox()
        for code, name in LANGS:
            self.cb_lang.addItem(name, code)
        self.cb_lang.setCurrentIndex(max(0, self.cb_lang.findData(i18n.get_lang())))
        self.cb_lang.currentIndexChanged.connect(self._lang_changed)
        tb2.addWidget(self.cb_lang)
        for a in (self.act_reload, self.act_3d, self.act_step):
            a.setEnabled(False)
        self._step_job = None

        # theo dõi thay đổi file DXF bên ngoài (vd kỹ sư vừa Ctrl+S trong AutoCAD)
        self._watcher = DxfWatcher(self)               # bản vẽ 1 linh kiện đang mở
        self._watcher.changed.connect(self._on_file_changed)
        self._batch_watch = DxfWatcher(self)           # bản vẽ nhiều linh kiện / lắp ghép đang xem trước
        self._batch_watch.changed.connect(self._on_batch_file_changed)
        self._batch_box = None                         # hộp thoại xem trước đang mở (nếu có)
        self._old_box = None                           # hộp thoại xem trước vừa đóng, chờ huỷ (_drop_box)
        self._batch_stale = False                      # DXF đã đổi lúc không có hộp thoại nào mở
        self._revealed: set[str] = set()               # layer ẩn đã bấm xem từ danh sách kiểm tra

        # ---------------- bên trái
        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(8, 8, 8, 8)
        lv.setSpacing(8)
        self.lbl_file = QtWidgets.QLabel()
        self.tx.add(self.lbl_file.setText, "Chưa mở file")
        self.lbl_file.setWordWrap(True)
        theme.set_prop(self.lbl_file, role="heading")
        lv.addWidget(self.lbl_file)

        # thanh báo khi file DXF vừa được lưu lại từ phần mềm CAD: chỉ nạp lại khi người dùng bấm nút
        self.reload_bar = QtWidgets.QFrame()
        self.reload_bar.setObjectName("reloadBar")
        rb = QtWidgets.QHBoxLayout(self.reload_bar)
        rb.setContentsMargins(8, 4, 8, 4)
        rb.setSpacing(8)
        self.lbl_changed = QtWidgets.QLabel()
        self.lbl_changed.setWordWrap(True)
        self.tx.add(self.lbl_changed.setText, "Phát hiện bản vẽ đã bị sửa đổi")
        rb.addWidget(self.lbl_changed, 1)
        self.btn_update = QtWidgets.QPushButton()
        self.tx.add(self.btn_update.setText, "Cập nhật bản vẽ")
        self.tx.add(self.btn_update.setToolTip, "Đọc lại file DXF và dựng lại bản xem trước 3D")
        self.btn_update.clicked.connect(self.update_drawing)
        rb.addWidget(self.btn_update)
        self.reload_bar.setVisible(False)
        lv.addWidget(self.reload_bar)

        self.table = QtWidgets.QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([tr(x) for x in HEAD])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked
                                   | QtWidgets.QAbstractItemView.EditKeyPressed)
        self.table.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.cellDoubleClicked.connect(self._cell_double_clicked)
        h = self.table.horizontalHeader()
        h.setMinimumSectionSize(30)
        for c, mode in [(COL_ON, h.ResizeMode.Fixed), (COL_COLOR, h.ResizeMode.Fixed),
                        (COL_NAME, h.ResizeMode.Interactive), (COL_KIND, h.ResizeMode.Interactive),
                        (COL_VAL, h.ResizeMode.Fixed), (COL_INFO, h.ResizeMode.Stretch),
                        (COL_N, h.ResizeMode.Fixed)]:
            h.setSectionResizeMode(c, mode)
        self.table.setColumnWidth(COL_ON, 42)
        self.table.setColumnWidth(COL_COLOR, 38)
        self.table.setColumnWidth(COL_NAME, 82)
        self._fit_kind_column()
        self.table.setColumnWidth(COL_VAL, 50)
        self.table.setColumnWidth(COL_N, 40)
        self.table.itemChanged.connect(self._item_changed)
        # rê chuột / chọn dòng layer -> nét layer đó dày + sáng trên bản vẽ 2D, layer khác mờ
        self.table.setMouseTracking(True)
        self.table.viewport().setMouseTracking(True)
        self._hover_row = -1
        self._hover_timer = QtCore.QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(HOVER_DELAY_MS)
        self._hover_timer.timeout.connect(lambda: self.view2d.set_highlight(self._layer_of_row(self._hover_row)))
        self.table.cellEntered.connect(self._hover)
        self.table.itemSelectionChanged.connect(self._sync_highlight)
        self.table.viewport().installEventFilter(self)
        QtGui.QShortcut(QtGui.QKeySequence("Esc"), self.table, self.table.clearSelection,
                        context=QtCore.Qt.WidgetShortcut)
        lv.addWidget(self.table, 3)

        row = QtWidgets.QHBoxLayout()
        for text, fn in [("Hiện tất cả", lambda: self._show_layers(None)),
                         ("Chỉ layer gia công", lambda: self._show_layers("cut")),
                         ("Thu vừa màn hình", lambda: self.view2d.fit())]:
            b = QtWidgets.QPushButton()
            self.tx.add(b.setText, text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lv.addLayout(row)

        self.lbl_issues = QtWidgets.QLabel()
        self.tx.add(self.lbl_issues.setText, "Kiểm tra bản vẽ")
        theme.set_prop(self.lbl_issues, role="section")
        lv.addWidget(self.lbl_issues)
        self.issues = QtWidgets.QListWidget()
        self.issues.setWordWrap(True)
        self.issues.itemClicked.connect(lambda it: self._issue_clicked(self.issues.row(it), True))
        self.issues.currentRowChanged.connect(self._issue_clicked)
        self._spot = (-1, 0)     # (dòng cảnh báo, vị trí đang xem)
        self._spot_skip = False  # click đầu tiên vào dòng mới: chỉ chọn, chưa sang vị trí kế
        lv.addWidget(self.issues, 2)
        self.issue_actions = IssueActions(
            self.issues, lambda: (self.model, self.model.path) if self.model else None)
        self.issue_actions.changed.connect(self._fill_issues)
        lv.addWidget(self.issue_actions)

        # ---------------- bên phải
        self.tabs = QtWidgets.QTabWidget()
        self.view2d = View2D()
        # khung 3D (VTK) tạo sau: khi mở tab / cần tới, hoặc lúc rảnh sau khi cửa sổ đã hiện
        self._view3d = None
        self._view3d_host = QtWidgets.QWidget()
        QtWidgets.QVBoxLayout(self._view3d_host).setContentsMargins(0, 0, 0, 0)
        reserve_opengl(self._view3d_host)          # không có thì lúc tạo khung 3D cả cửa sổ nháy 1 phát
        self.tabs.addTab(self.view2d, "")
        self.tabs.addTab(self._view3d_host, "")
        self.tabs.currentChanged.connect(lambda i: i == 1 and self.view3d)
        self.tx.add(lambda t: self.tabs.setTabText(0, t), "Bản vẽ 2D")
        self.tx.add(lambda t: self.tabs.setTabText(1, t), "Mô hình 3D")
        self.view2d.mouse_at.connect(lambda x, y: self.lbl_xy.setText(f"X {x:.3f}   Y {y:.3f}"))
        self.view2d.picked.connect(self._picked)
        self.view2d.start.opened.connect(self.open_file)
        self._rebuild_recent_menu()
        self.split = QtWidgets.QSplitter()
        left.setMinimumWidth(510)
        self.split.addWidget(left)
        self.split.addWidget(self.tabs)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([530, 750])
        self.setCentralWidget(self.split)
        geom = self.settings.value("window_geometry")
        if isinstance(geom, QtCore.QByteArray):
            self.restoreGeometry(geom)
        sstate = self.settings.value("splitter_state")
        if isinstance(sstate, QtCore.QByteArray):
            self.split.restoreState(sstate)
        if not self.settings.value("left_wide"):      # 1 lần: màn hình rộng thì bảng layer rộng hơn, đọc được cột Ý nghĩa
            self.settings.setValue("left_wide", "1")
            self._widen_left = True
        self.lbl_xy = QtWidgets.QLabel()
        self.statusBar().addPermanentWidget(self.lbl_xy)
        self.lbl_copy = QtWidgets.QLabel()
        theme.set_prop(self.lbl_copy, role="muted")
        self.tx.add(self.lbl_copy.setText, COPYRIGHT)
        self.statusBar().addPermanentWidget(self.lbl_copy)      # góc dưới bên phải
        warn = get_load_warning()
        self.statusBar().showMessage(warn or tr("Mở file DXF để bắt đầu (Ctrl+O hoặc kéo thả)."))

    @property
    def view3d(self):
        if self._view3d is None:
            self._make_view3d()
        return self._view3d

    def _make_view3d(self):
        v = View3D(self._view3d_host)
        self._view3d = v
        self._view3d_host.layout().addWidget(v)
        v.info.connect(lambda s: self.statusBar().showMessage(s))
        mat = self.settings.value("material", "")
        if mat in MATERIALS:
            v.cb_mat.setCurrentIndex(v.cb_mat.findData(mat))
        v.cb_mat.currentIndexChanged.connect(lambda _: self.settings.setValue("material", v.cb_mat.currentData()))
        self.statusBar().insertPermanentWidget(1, v.lbl_mass)      # giữa toạ độ con trỏ và dòng bản quyền

    def warm_up(self):
        """Gọi sau khi cửa sổ đã hiện: nạp trước thư viện ở luồng nền rồi dựng sẵn khung 3D."""
        def dialogs():
            for proxy in (BatchDialog, HelpDialog, NamingSettingsDialog, sheet_ui):
                proxy._target()

        self._warmup = lazy.Warmup([lambda: self.view3d, dialogs], self)

    def _layer_of_row(self, r: int):
        it = self.table.item(r, COL_ON) if 0 <= r < self.table.rowCount() else None
        return it.data(QtCore.Qt.UserRole) if it is not None else None

    def _clear_3d(self):
        if self._view3d is not None:       # chưa tạo khung 3D thì không có gì để xoá
            self._view3d.clear()

    def _hover(self, row: int, _col: int = 0):
        self._hover_row = row
        self._hover_timer.start()

    def _sync_highlight(self):
        """Nét nổi bật theo dòng đang chọn (không chọn dòng nào -> bình thường)."""
        self._hover_timer.stop()
        sm = self.table.selectionModel()
        rows = sm.selectedRows() if sm else []
        self.view2d.set_highlight(self._layer_of_row(rows[0].row()) if rows else None)

    def eventFilter(self, obj, ev):
        if (hasattr(self, "table") and obj is self.table.viewport()
                and ev.type() == QtCore.QEvent.Leave):
            vp = self.table.viewport()
            if not vp.rect().contains(vp.mapFromGlobal(QtGui.QCursor.pos())):
                self._sync_highlight()       # rời bảng -> về dòng đang chọn (hoặc bình thường)
        return super().eventFilter(obj, ev)

    # ----------------------------------------------------------- cài đặt, trợ giúp, đối chiếu tên
    def open_settings(self):
        """Mở hộp thoại Cài đặt quy tắc đặt tên (không chặn để đổi ngôn ngữ / xem bản vẽ song song)."""
        dlg = getattr(self, "_settings_dlg", None)
        alive = False
        if dlg is not None:
            try:
                alive = dlg.isVisible()
            except RuntimeError:
                alive = False
        if not alive:
            dlg = NamingSettingsDialog(self, on_saved=self._on_naming_rules_saved)
            dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose)
            dlg.destroyed.connect(lambda *_: setattr(self, "_settings_dlg", None))
            self._settings_dlg = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_naming_rules_saved(self):
        """Áp dụng ngay cài đặt mới (quy tắc tên, vật liệu) cho bản vẽ đang mở, Trợ giúp và hộp thoại Đối chiếu tên."""
        if self._view3d is not None:
            self.view3d.refresh_materials()
        if self.model is not None:
            vis = {}
            for r in range(self.table.rowCount()):
                n = self._layer_of_row(r)
                if n is not None:
                    vis[n] = self.table.item(r, COL_ON).checkState()
            self._run_busy(tr("Đang kiểm tra lại bản vẽ..."), self.model.reparse_rules)
            self.solid = None
            self._status3d = None
            self._clear_3d()
            self._fill_table()
            self._filling = True
            for r in range(self.table.rowCount()):
                n = self._layer_of_row(r)
                if n in vis:
                    self.table.item(r, COL_ON).setCheckState(vis[n])
            self._filling = False
            self._refresh()
            self.statusBar().showMessage(
                tr("Đã áp dụng quy tắc đặt tên mới và phân tích lại bản vẽ. Bấm XUẤT 3D để dựng lại."))
        else:
            self.statusBar().showMessage(tr("Đã lưu quy tắc đặt tên mới."))

        help_dlg = getattr(self, "_help_dlg", None)
        if help_dlg is not None:
            try:
                if help_dlg.isVisible():
                    help_dlg.retranslate()
            except RuntimeError:
                pass

        name_dlg = getattr(self, "_name_dlg", None)
        if name_dlg is not None:
            try:
                if name_dlg.isVisible():
                    if self.model is not None:
                        layers, blocks = collect_from_model(self.model)
                        name_dlg.layers = layers
                        name_dlg.blocks = blocks
                    name_dlg.retranslate()
            except RuntimeError:
                pass

    def open_help(self):
        """Mở Trợ giúp (không chặn); bấm lại khi đã mở thì đưa lên trước."""
        dlg = getattr(self, "_help_dlg", None)
        alive = False
        if dlg is not None:
            try:
                alive = dlg.isVisible()
            except RuntimeError:
                alive = False
        if not alive:
            dlg = HelpDialog(self, lambda: self.show_name_check(""))
            dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose)
            dlg.destroyed.connect(lambda *_: setattr(self, "_help_dlg", None))
            self._help_dlg = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def show_name_check(self, error: str = "", model=None):
        """Hộp thoại Đối chiếu tên layer / block với bảng quy tắc. Gọi từ luồng nền thì tự chuyển về luồng UI;
        chưa mở bản vẽ thì mở hộp thoại không chặn báo 'Chưa mở bản vẽ.' kèm bảng quy tắc."""
        if QtCore.QThread.currentThread() is not self.thread():
            self._name_check_sig.emit(error, model)
            return
        self._show_name_check_ui(error, model)

    def _show_name_check_ui(self, error: str = "", model=None):
        m = model if model is not None else self.model
        old = getattr(self, "_name_dlg", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass
        if m is None:
            dlg = NameCheckDialog(self, error, None, None)
        else:
            try:
                layers, blocks = collect_from_model(m)
            except Exception:
                LOG.exception("Không lập được danh sách tên layer / block")
                return
            dlg = NameCheckDialog(self, error, layers, blocks, os.path.basename(m.path))
        dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        dlg.destroyed.connect(lambda *_: setattr(self, "_name_dlg", None))
        self._name_dlg = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _fit_kind_column(self):
        """Cột "Loại" đủ rộng cho tên loại dài nhất (vd "Phay mặt trước") ở ngôn ngữ đang chọn."""
        f = QtGui.QFont("Segoe UI")
        f.setPixelSize(13)
        fm = QtGui.QFontMetrics(f)
        w = max(fm.horizontalAdvance(tr(t)) for t in KINDS.values())
        self.table.setColumnWidth(COL_KIND, w + 52)

    def _fit_name_column(self):
        """Cột "Layer" vừa tên dài nhất đang hiện (có chặn trên), khỏi phải kéo tay."""
        fm = self.table.fontMetrics()
        w = max((fm.horizontalAdvance(self.table.item(r, COL_NAME).text()) for r in range(self.table.rowCount())), default=0)
        self.table.setColumnWidth(COL_NAME, min(max(w + 16, 82), 150))

    def _lang_changed(self):
        code = self.cb_lang.currentData()
        self.settings.setValue("lang", code)
        i18n.set_lang(code)
        self.retranslate()

    def retranslate(self):
        self.tx.apply()
        if self._view3d is not None:
            self.view3d.retranslate()
        self.view2d.retranslate()
        if self._design is not None:
            self._design.apply_lang()
        if self._draft is not None:
            self._draft.apply_lang()
        self._rebuild_recent_menu()
        self.table.setHorizontalHeaderLabels([tr(x) for x in HEAD])
        self._fit_kind_column()
        for r in range(self.table.rowCount()):
            cb = self.table.cellWidget(r, COL_KIND)
            for i in range(cb.count()):
                cb.setItemText(i, tr(KINDS[cb.itemData(i)]))
        if self.model:
            for r in range(self.table.rowCount()):
                self._update_row(r)
            self._refresh()
        else:
            self.statusBar().showMessage(tr("Mở file DXF để bắt đầu (Ctrl+O hoặc kéo thả)."))
        if self.model is not None and self.solid is None:
            self.statusBar().showMessage(tr("Đã mở bản vẽ. Bấm XUẤT 3D (F6) để dựng mô hình."))
        if self.model is not None and self.solid is not None and getattr(self, "_status3d", None) is not None:
            self.statusBar().showMessage(          # dòng "Đã dựng 3D" đổi ngôn ngữ theo
                tr("Đã dựng 3D: {n} tam giác. Click lên mô hình để xem độ sâu.", n=self._status3d))
        for attr in ("_help_dlg", "_name_dlg", "_settings_dlg"):
            dlg = getattr(self, attr, None)
            if dlg is not None:
                try:
                    if dlg.isVisible():
                        dlg.retranslate()
                except RuntimeError:
                    pass

    def showEvent(self, ev):
        super().showEvent(ev)
        if getattr(self, "_widen_left", False):
            self._widen_left = False
            total, left = sum(self.split.sizes()), self.split.sizes()[0]
            want = min(max(round(total * 0.33), 590), round(total * 0.42))
            if left < want:
                self.split.setSizes([want, total - want])

    def _ask(self, text) -> bool:
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(APP)
        box.setIcon(QtWidgets.QMessageBox.Question)
        box.setText(text)
        yes = box.addButton(tr("Có"), QtWidgets.QMessageBox.YesRole)
        box.addButton(tr("Không"), QtWidgets.QMessageBox.NoRole)
        box.exec()
        return box.clickedButton() is yes

    def open_design(self):
        """Cửa sổ Thiết kế 3D: mở 1 cái, bấm lại thì đưa lên trước."""
        if self._design is None:
            lazy.wait()
            from .design3d_window import DesignWindow
            win = DesignWindow(self, self.settings)
            win.closed.connect(self._design_closed)
            self._design = win
            win.showMaximized()
        if self._design.isMinimized():
            self._design.showNormal()
        self._design.raise_()
        self._design.activateWindow()

    def _design_closed(self):
        win, self._design = self._design, None
        if win is not None:
            win.deleteLater()

    def open_draft(self):
        """Cửa sổ Thiết kế 2D: mở 1 cái, bấm lại thì đưa lên trước. Đang mở bản vẽ nào thì mở luôn bản đó để sửa."""
        path = self.model.path if self.model else None
        new = self._draft is None
        if new:
            lazy.wait()
            from .draft.window import DraftWindow
            win = DraftWindow(self, self.settings)
            win.closed.connect(self._draft_closed)
            self._draft = win
            win.showMaximized()
            win.offer_restore()
        if self._draft.isMinimized():
            self._draft.showNormal()
        self._draft.raise_()
        self._draft.activateWindow()
        if path and (new or path != self._draft_seen):      # bấm lại thì ở nguyên tab đang vẽ
            self._draft.open_path(path)
        self._draft_seen = path

    def _draft_closed(self):
        win, self._draft = self._draft, None
        if win is not None:
            win.deleteLater()

    def open_wave(self):
        """Cửa sổ Mô phỏng hàn sóng: mở 1 cái, bấm lại thì đưa lên trước."""
        if self._wave is None:
            lazy.wait()
            from .wave_dialog import WaveWindow
            win = WaveWindow(self, self.settings)
            win.closed.connect(self._wave_closed)
            self._wave = win
            win.show()
        if self._wave.isMinimized():
            self._wave.showNormal()
        self._wave.raise_()
        self._wave.activateWindow()

    def _wave_closed(self):
        win, self._wave = self._wave, None
        if win is not None:
            win.deleteLater()

    def open_pcb(self):
        """Cửa sổ Jig từ PCB: mở 1 cái, bấm lại thì về đúng đơn đang làm."""
        if self._pcb is None:
            lazy.wait()
            from .pcb_window import PcbWindow
            win = PcbWindow(self, self.settings)
            win.closed.connect(self._pcb_closed)
            win.saved.connect(self._pcb_saved)
            self._pcb = win
        self._pcb.show()
        if self._pcb.isMinimized():
            self._pcb.showNormal()
        self._pcb.raise_()
        self._pcb.activateWindow()

    def _pcb_closed(self):
        win, self._pcb = self._pcb, None
        if win is not None:
            win.deleteLater()

    def _pcb_saved(self, path):
        """Bản vẽ jig vừa xuất: mở như mọi DXF khác rồi dựng 3D (jig có miếng chữ L thì open_file tự hỏi dựng cả bộ)."""
        self.open_file(path)
        if self.model:
            self.make_3d()
            self.statusBar().showMessage(tr("Muốn chỉnh tiếp jig này thì bấm lại nút Jig từ PCB."))

    def closeEvent(self, ev):
        if self._wave is not None and not self._wave.close():          # CFD đang chạy, người dùng chọn không dừng
            ev.ignore()
            return
        if self._design is not None and not self._design.close():      # còn bản thiết kế chưa lưu, người dùng bấm Huỷ
            ev.ignore()
            return
        if self._draft is not None and not self._draft.close():        # còn bản vẽ 2D chưa lưu, người dùng bấm Huỷ
            ev.ignore()
            return
        if self._pcb is not None:
            self._pcb.close()
        self.settings.setValue("window_geometry", self.saveGeometry())
        self.settings.setValue("splitter_state", self.split.saveState())
        if self._step_job is not None:
            self._step_job[0].wait()
        if getattr(self, "_solid_job", None) is not None:
            self._solid_job[0].wait()
        self.hide()
        sheet_ui.wait_jobs()
        try:
            if self._view3d is not None:
                self.view3d.plotter.close()
        except Exception:
            pass
        super().closeEvent(ev)

    # =============================================================== file & recent
    def _recent_list(self) -> list[str]:
        try:
            raw = json.loads(str(self.settings.value("recent_files", "[]")))
            return [p for p in raw if isinstance(p, str)]
        except ValueError:
            return []

    def _add_recent(self, path: str):
        ap = os.path.abspath(path)
        items = [p for p in self._recent_list() if os.path.normcase(p) != os.path.normcase(ap)]
        items.insert(0, ap)
        self.settings.setValue("recent_files", json.dumps(items[:MAX_RECENT], ensure_ascii=False))
        self._rebuild_recent_menu()

    def _rebuild_recent_menu(self):
        self.recent_menu.clear()
        items = [p for p in self._recent_list() if os.path.isfile(p)]
        if getattr(self, "view2d", None) is not None:
            self.view2d.start.set_files(items)
        if not items:
            a = self.recent_menu.addAction(tr("(Chưa có file gần đây)"))
            a.setEnabled(False)
            return
        for p in items:
            act = self.recent_menu.addAction(f"{os.path.basename(p)}   —   {os.path.dirname(p)}")
            act.triggered.connect(lambda _, fn=p: self.open_file(fn))
        self.recent_menu.addSeparator()
        clr = self.recent_menu.addAction(tr("Xoá danh sách gần đây"))
        clr.triggered.connect(self._clear_recent)

    def _clear_recent(self):
        self.settings.setValue("recent_files", "[]")
        self._rebuild_recent_menu()

    def _watch_file(self, path: str | None):
        self.reload_bar.setVisible(False)
        self._watcher.watch(path if path and os.path.isfile(path) else None)

    def _on_file_changed(self):
        """CAD vừa lưu xong file đang mở (bản vẽ 1 linh kiện)."""
        if not self.model or not os.path.isfile(self.model.path):
            return
        sheet_ui.auto_update(self, self.model.path)           # PDF khung bản vẽ đi theo DXF
        self.reload_bar.setVisible(True)

    def _on_batch_file_changed(self):
        """CAD vừa lưu xong DXF đang xem trước hàng loạt / lắp ghép."""
        sheet_ui.auto_update(self, self._batch_watch.path)
        self._batch_stale = True              # còn đó cho tới khi đọc lại (mở lại hộp thoại vẫn phải báo)
        if self._batch_box is not None:       # đang dựng / xuất thì hộp thoại mở sau sẽ báo
            self._batch_box.show_changed()

    def dragEnterEvent(self, ev):
        if any(u.toLocalFile().lower().endswith(OPEN_EXT) for u in ev.mimeData().urls()):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for u in ev.mimeData().urls():
            if u.toLocalFile().lower().endswith(OPEN_EXT):
                # trả lời phần mềm kéo thả trước rồi mới đọc file, kẻo cửa sổ nguồn bị treo theo
                QtCore.QTimer.singleShot(0, lambda fn=u.toLocalFile(): self.open_file(fn))
                break

    def open_dialog(self):
        d = self.settings.value("last_dir", "")
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, tr("Mở bản vẽ DXF"), d,
            tr("Bản vẽ DXF hoặc bản lưu trạng thái") + " (*.dxf *.trangthai.json *.truockhoiphuc.json);;DXF (*.dxf);;"
            + tr("Bản lưu trạng thái") + " (*.trangthai.json *.truockhoiphuc.json)")
        if fn:
            self.settings.setValue("last_dir", os.path.dirname(fn))
            self.open_file(fn)

    def reload(self):
        if self.model:
            ov = self.model.overrides
            self.open_file(self.model.path, overrides=ov)

    def update_drawing(self):
        """Nút trên thanh báo DXF đã sửa: đọc lại bản vẽ rồi dựng lại bản xem trước 3D."""
        if not self.model or self._busy():
            return
        self.reload()      # thành bản vẽ nhiều linh kiện / lắp ghép thì open_file tự dựng cửa sổ xem trước
        if self.model:
            self.make_3d(confirm=False)      # lỗi bản vẽ đã hiện ở danh sách, không hỏi thêm

    def _busy(self) -> bool:
        """Đang đọc bản vẽ / dựng 3D / xuất STEP ở luồng nền -> không cho đổi file."""
        if self._working:
            return True
        if (self._step_job is not None or getattr(self, "_solid_job", None) is not None
                or getattr(self, "_batch_busy", False)):
            self.statusBar().showMessage(tr("Đang dựng 3D / xuất STEP, chờ xong rồi thử lại."))
            return True
        return False

    def _run_busy(self, text, fn):
        """Chạy `fn` (không đụng tới giao diện) ở luồng nền, xem ui/busy.py."""
        self._working += 1
        try:
            return busy.run(self, text, fn)
        finally:
            self._working -= 1

    def _read_drawing(self, fn, overrides=None):
        """Đọc + phân tích DXF ở luồng nền với ngưỡng đang đặt. -> (model, select_parts)."""
        opts = dict(min_wall=self.sp_wall.value(), min_floor=self.sp_floor.value(),
                    min_step_chamfer=self.sp_vat.value(), min_corner_r=self.sp_corner.value(),
                    overrides=overrides)

        def read():
            def load(light):
                m = JigModel(fn, **opts, auto_analyze=False, light=light)
                sel = select_parts(m)
                return m, sel, m.export_marked or len(sel.parts) > 1 or bool(m.asm_inserts)
            m, sel, many = load(True)
            if not many and m.partial:
                m, sel, many = load(False)      # hoá ra chỉ 1 linh kiện: khung 2D cần đủ mọi nét
            if not many:
                m.analyze()         # nhiều linh kiện / lắp ghép: từng linh kiện phân tích riêng, khỏi phân tích cả bản vẽ
            return m, sel
        return self._run_busy(tr("Đang đọc bản vẽ..."), read)

    def reset(self):
        """Nút Làm mới: về trạng thái như khi vừa mở phần mềm."""
        if self._busy():
            return
        if self.model and not self._ask(tr("Đưa phần mềm về trạng thái ban đầu?\n"
                                            "Bản vẽ, các chỉnh sửa layer và mô hình 3D hiện tại sẽ bị xoá.")):
            return
        self._clear_state()

    def _clear_state(self):
        """Xoá sạch file đang mở (bảng layer, cảnh báo, 2D, 3D) -> như lúc vừa khởi động."""
        self._watch_file(None)
        self._wall_timer.stop()
        self._revealed = set()
        self.model = None
        self.solid = None
        self._status3d = None
        self._spot = (-1, 0)
        self._spot_skip = False
        self._pending_marks = False
        self._filling = True
        self.table.clearSelection()
        self.table.setRowCount(0)
        self._filling = False
        self.issues.blockSignals(True)
        self.issues.clear()
        self.issues.blockSignals(False)
        self.issue_actions.update_state()
        self.view2d.reset()
        self._clear_3d()
        self.tabs.setCurrentIndex(0)
        for a in (self.act_reload, self.act_3d, self.act_step):
            a.setEnabled(False)
        self.setWindowTitle(APP)
        self.tx.apply()      # trả lại chữ mặc định ("Chưa mở file", "Kiểm tra bản vẽ")
        self.statusBar().showMessage(tr("Mở file DXF để bắt đầu (Ctrl+O hoặc kéo thả)."))

    def open_file(self, fn, overrides=None):
        if self._busy():
            return
        self._clear_state()      # mở đè lên file cũ: dọn sạch trạng thái cũ trước
        fn = self._offer_snapshot(fn, overrides)
        if not fn:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        multi = None
        try:
            m, sel = self._read_drawing(fn, overrides)
            self._add_recent(fn)
            if m.export_marked or len(sel.parts) > 1 or m.asm_inserts:
                multi = (m, sel)      # nhiều linh kiện / có khung xuất: hỏi xuất hàng loạt, không nạp bản vẽ 2D
                raise _MultiPart
            self.model = m
            self.solid = None
            self.statusBar().showMessage(tr("Đang vẽ bản vẽ..."))
            self.statusBar().repaint()
            with lazy.no_gc():
                self.view2d.load(m.doc)
            self._clear_3d()
            self.tabs.setCurrentIndex(0)
            self._fill_table()
            self._refresh()
            self._watch_file(fn)
            for a in (self.act_reload, self.act_3d, self.act_step):
                a.setEnabled(True)
            self.setWindowTitle(f"{APP} — {os.path.basename(fn)}")
            self.statusBar().showMessage(get_load_warning() or tr("Đã mở bản vẽ. Bấm XUẤT 3D (F6) để dựng mô hình."))
        except _MultiPart:
            pass
        except Exception as e:
            LOG.exception("Không đọc được file DXF: %s", fn)
            traceback.print_exc()
            self._clear_state()  # không để lại trạng thái nửa cũ nửa mới
            QtWidgets.QMessageBox.critical(self, APP, tr("Không đọc được file:\n{e}", e=why(e, reading=True)))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if multi:
            self._offer_batch(*multi)

    def _offer_snapshot(self, fn, overrides):
        """Mở file '.trangthai.json' thì khôi phục luôn; mở DXF có bản lưu khác thông số hiện tại thì hỏi.
        Trả về đường dẫn DXF cần mở (None = không mở)."""
        from ..core import snapshot
        self._snap_ui = None
        src, direct = "", fn.lower().endswith((snapshot.EXT, snapshot.UNDO_EXT))
        if direct:
            try:
                src, fn = fn, snapshot.dxf_of(fn)
            except (OSError, ValueError, AttributeError):
                src = ""
            if not src or snapshot.load_snapshot(fn, src) is None:
                QtWidgets.QMessageBox.warning(self, APP, tr("Không đọc được bản lưu trạng thái."))
                return None
            if not os.path.exists(fn):
                QtWidgets.QMessageBox.warning(self, APP, tr("Không thấy file DXF của bản lưu:\n{fn}", fn=fn))
                return None
        elif overrides is not None or not snapshot.differs(fn):
            return fn
        # mở file .truockhoiphuc.json là chủ ý lấy lại bản đó: không cần hỏi "mới hơn"
        newer = "" if src.lower().endswith(snapshot.UNDO_EXT) else snapshot.newer_than_snapshot(fn, src)
        if newer:
            ask = tr("Thông số hiện tại (sửa lúc {n}) MỚI HƠN bản lưu trạng thái lúc {t}.\n"
                     "Bỏ phần đã làm sau đó để quay về bản lưu?", n=newer, t=snapshot.saved_at(fn, src))
        else:
            ask = tr("Có bản lưu trạng thái lúc {t} khác với thông số hiện tại.\n"
                     "Khôi phục để làm tiếp từ chỗ đã lưu?", t=snapshot.saved_at(fn))
        if (direct and not newer) or self._ask(ask):
            try:
                snap = snapshot.restore_snapshot(fn, src)
                self._snap_ui = (snap or {}).get("giao_dien")
            except (OSError, ValueError) as e:
                QtWidgets.QMessageBox.warning(self, APP, tr("Không khôi phục được trạng thái:\n{e}", e=why(e)))
        return fn

    # ======================================================== xuất hàng loạt
    def _offer_batch(self, base, sel):
        """Nhiều viền phôi hoặc có khung 'xuatbanve': hỏi có xuất không. Không -> về trạng thái ban đầu."""
        self._offer_donor(base)
        parts = sel.parts
        note = "\n".join(export_notes(base, sel))
        if base.export_marked:
            if not parts and not base.asm_inserts:
                self._clear_state()
                QtWidgets.QMessageBox.warning(self, APP, note)
                self.show_name_check(note, model=base)
                return
            q = note + "\n\n" + tr("Bạn có muốn xuất 3D không?")
        elif len(asm_sets(base)) > 1:
            q = tr("Bản vẽ có {n} linh kiện và {s} bộ lắp ghép (mỗi khung 'lapghep' 1 bộ).\n"
                   "Bạn có muốn xuất hàng loạt 3D (gồm cả lắp ghép) không?", n=len(parts), s=len(asm_sets(base)))
        elif base.asm_inserts:
            q = tr("Bản vẽ có {n} linh kiện và 1 bộ lắp ghép ({k} block trong khung 'lapghep').\n"
                   "Bạn có muốn xuất hàng loạt 3D (gồm cả lắp ghép) không?", n=len(parts), k=len(base.asm_inserts))
        else:
            q = tr("Bản vẽ có {n} linh kiện (mỗi viền phôi là 1 linh kiện).\n"
                   "Bạn có muốn xuất hàng loạt 3D không?", n=len(parts))
        names = [s.name for s in asm_sets(base)]
        if len(names) > 1 or self._ask(q):            # nhiều bộ: hộp thoại chọn bộ đã là câu hỏi, không hỏi Có / Không trước
            self._set_pick = None
            if len(names) > 1:
                self._set_pick = self._pick_sets(names, note)
                if self._set_pick is None:
                    self._clear_state()
                    self.statusBar().showMessage(tr("Đã huỷ. Xem lại bản vẽ rồi mở lại file."))
                    return
            self._run_batch(base, parts, note)
        else:
            self._clear_state()
            self.statusBar().showMessage(tr("Đã huỷ. Xem lại bản vẽ rồi mở lại file."))

    def _offer_donor(self, base):
        """Bản vẽ vừa đổi tên: thông số đã điền nằm lại ở tên cũ -> hỏi có dùng tiếp không. Trả lời Không thì nhớ,
        lần sau không hỏi lại cho bản vẽ đó."""
        from ..core import snapshot
        me = os.path.normcase(os.path.abspath(base.path))
        try:
            declined = json.loads(str(self.settings.value("donor_declined", "[]")))
        except ValueError:
            declined = []
        if not base.asm_inserts or me in declined:
            return
        try:
            sets = asm_sets(base)
            from ..core.asm_sets import _parts_of
            used = _parts_of(base, base.asm_inserts)[1]        # chỉ block đang chèn, không kể block thừa chưa PURGE
            found = snapshot.find_donor(base.path, {b.name for b in base.doc.blocks if b.name.lower() in used},
                                        [s.name for s in sets if s.name])
            if not found:
                return
            if self._ask(tr(
                    "Bản vẽ này chưa có thông số nào, nhưng '{old}' trong cùng thư mục có sẵn thông số đã điền cho {k} "
                    "linh kiện trùng tên (bản vẽ này có {n} linh kiện).\nDùng lại cho bản vẽ này?",
                    old=found[0], k=found[1], n=found[2])):
                snapshot.adopt(base.path, found[0])
            else:
                self.settings.setValue("donor_declined", json.dumps([*declined, me][-200:], ensure_ascii=False))
        except (OSError, ValueError) as e:
            LOG.warning("Không chép được thông số của bản vẽ cũ: %s", e)

    def _pick_sets(self, names: list[str], note: str = ""):
        """Bản vẽ có nhiều bộ lắp ghép: chọn 1 hoặc nhiều bộ để mở, hoặc mở hết. -> danh sách tên, None nếu huỷ."""
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(APP)
        lay = QtWidgets.QVBoxLayout(dlg)
        if note:
            info = QtWidgets.QLabel(note)
            info.setWordWrap(True)
            info.setMinimumWidth(520)
            theme.set_prop(info, tone="warning" if "⚠" in note else "info")
            lay.addWidget(info)
        lay.addWidget(QtWidgets.QLabel(tr("Bản vẽ có {s} bộ lắp ghép. Chọn bộ muốn mở (1 hoặc nhiều):", s=len(names))))
        lst = QtWidgets.QListWidget()
        for n in names:
            it = QtWidgets.QListWidgetItem(n)
            it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.Checked)
            lst.addItem(it)
        lay.addWidget(lst)
        tip = QtWidgets.QLabel(tr("Bấm đúp vào tên bộ: chỉ mở bộ đó."))
        theme.set_prop(tip, role="muted")
        lay.addWidget(tip)
        row = QtWidgets.QHBoxLayout()
        b_sel = QtWidgets.QPushButton(tr("Mở các bộ đã chọn"))
        b_all = QtWidgets.QPushButton(tr("Mở hết"))
        b_no = QtWidgets.QPushButton(tr("Huỷ"))
        for b in (b_sel, b_all, b_no):
            row.addWidget(b)
        lay.addLayout(row)
        out: list = [None]

        def chosen():
            return [lst.item(i).text() for i in range(lst.count()) if lst.item(i).checkState() == QtCore.Qt.Checked]

        def pick_sel():
            c = chosen()
            if not c:
                QtWidgets.QMessageBox.information(dlg, APP, tr("Hãy tích chọn ít nhất 1 bộ."))
                return
            out[0] = c
            dlg.accept()

        def pick_all():
            out[0] = list(names)
            dlg.accept()

        def pick_one(it):
            out[0] = [it.text()]
            dlg.accept()
        lst.itemDoubleClicked.connect(pick_one)
        b_sel.clicked.connect(pick_sel)
        b_all.clicked.connect(pick_all)
        b_no.clicked.connect(dlg.reject)
        b_sel.setDefault(True)
        dlg.exec()
        return out[0]

    def import_3d(self):
        """File STEP -> DXF chứa block 2D (mang liên kết tới file 3D)."""
        files, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, tr("Chọn file 3D"), str(self.settings.value("step_dir", "")), "STEP (*.step *.stp)")
        if not files:
            return
        folder = os.path.dirname(files[0])
        self.settings.setValue("step_dir", folder)
        lazy.wait()
        from .orient_dialog import ask_orientations
        edges: list[str] = []
        orients = ask_orientations(self, files, edges)
        if orients is None:
            return
        stem = os.path.splitext(os.path.basename(files[0]))[0] if len(files) == 1 else "linhkien3d"
        out, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, tr("Lưu file block 2D"), os.path.join(folder, stem + "_khoi.dxf"), "DXF (*.dxf)")
        if not out:
            return
        dlg = self._progress(tr("Đang chuyển đổi file 3D sang block 2D..."), 0)
        res = []
        job = _Job(lambda: __import__("jig2d3d.core.step_part", fromlist=["make_block_dxf"]).make_block_dxf(
            files, out, orients, edges))
        job.done.connect(lambda ok, val: res.append((ok, val)))
        self._wait(job)
        dlg.close()
        ok, val = res[0] if res else (False, "Huỷ")
        if not ok:
            LOG.error("Lỗi nhập file 3D: %s", val)
            err = tr("Lỗi nhập file 3D:\n{e}", e=tr(str(val)))
            QtWidgets.QMessageBox.warning(self, APP, err)
            self.show_name_check(err)
        else:
            QtWidgets.QMessageBox.information(self, APP, tr(
                "Đã tạo {n} block trong:\n{fn}\n\nMở file này trong CAD, chọn block, Ctrl+C rồi Ctrl+V vào khung "
                "'lapghep' của bản vẽ lắp ghép.", n=len(val), fn=out))

    def _ask_views_source(self) -> str | None:
        """Đang mở bản vẽ: hỏi lấy khối từ đâu. Trả về 'drawing' | 'step' | None (huỷ)."""
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(APP)
        box.setIcon(QtWidgets.QMessageBox.Question)
        box.setText(tr("Xuất hình chiếu của:"))
        b_draw = box.addButton(tr("Bản vẽ đang mở"), QtWidgets.QMessageBox.AcceptRole)
        b_step = box.addButton(tr("Chọn file STEP..."), QtWidgets.QMessageBox.AcceptRole)
        box.addButton(tr("Huỷ"), QtWidgets.QMessageBox.RejectRole)
        box.exec()
        return {b_draw: "drawing", b_step: "step"}.get(box.clickedButton())

    def export_views(self):
        """Khối 3D (bản vẽ đang mở hoặc file STEP) -> DXF hình chiếu bằng + 4 hình bên + 4 hình trục đo."""
        if self._busy():
            return
        self._flush_walls()
        m = self.model
        source = self._ask_views_source() if m and m.plate is not None else "step"
        if source is None:
            return
        if source == "step":
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, tr("Chọn file 3D"), str(self.settings.value("step_dir", "")), "STEP (*.step *.stp)")
            if path:
                self.settings.setValue("step_dir", os.path.dirname(path))
                self._views_dialog(path, path)
            return
        if m.errors and not self._ask(
                tr("Bản vẽ còn {n} lỗi. Vẫn xuất hình chiếu? (các nét lỗi sẽ bị bỏ qua)", n=len(m.errors))):
            return
        with tempfile.TemporaryDirectory(prefix="jig2d3d_") as folder:
            path = os.path.join(folder, "khoi.step")
            dlg = self._progress(tr("Đang dựng khối 3D từ bản vẽ..."), 0)
            res = []
            job = _Job(lambda: __import__("jig2d3d.core.multi_view", fromlist=["model_to_step"]).model_to_step(m, path))
            job.done.connect(lambda ok, val: res.append((ok, val)))
            self._batch_busy = True            # luồng nền đang đọc model: không cho đổi file / phân tích lại
            try:
                self._wait(job)
            finally:
                self._batch_busy = False
                dlg.close()
            ok, val = res[0] if res else (False, "Huỷ")
            if not ok:
                LOG.error("Lỗi dựng khối để xuất hình chiếu: %s", val)
                QtWidgets.QMessageBox.warning(self, APP, tr("Lỗi xuất hình chiếu:\n{e}", e=tr(str(val))))
                return
            self._views_dialog(path, m.path, "XY:1,0,0,0,1,0", [tr(n) for n in val])

    def _views_dialog(self, step_path: str, source: str, orient: str | None = None, notes=()):
        lazy.wait()
        from .views_dialog import ViewsDialog, remember_orient, saved_orient
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            dlg = ViewsDialog(self, step_path, source, saved_orient(source) or orient)
        except Exception as e:
            LOG.exception("Lỗi mở khối để xuất hình chiếu: %s", source)
            QtWidgets.QMessageBox.warning(self, APP, tr("Lỗi nhập file 3D:\n{e}", e=tr(str(e))))
            return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        try:
            if dlg.exec() != QtWidgets.QDialog.Accepted:
                return
            remember_orient(source, dlg.code)
            text = tr("Đã xuất {n} hình chiếu vào:\n{fn}", n=dlg.count, fn=dlg.out)
        finally:
            dispose(dlg)
        QtWidgets.QMessageBox.information(self, APP, "\n\n".join([text, *notes]))

    def step_to_2d(self):
        """File STEP -> bản vẽ DXF gia công (layer PHOI / F / B / THR / VAT)."""
        files, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, tr("Chọn file 3D"), str(self.settings.value("step_dir", "")), "STEP (*.step *.stp)")
        if not files:
            return
        folder = os.path.dirname(files[0])
        self.settings.setValue("step_dir", folder)
        lazy.wait()
        from .orient_dialog import ask_orientations
        orients = ask_orientations(self, files)
        if orients is None:
            return
        stem = os.path.splitext(os.path.basename(files[0]))[0] if len(files) == 1 else "linhkien3d"
        out, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, tr("Lưu bản vẽ 2D"), os.path.join(folder, stem + "_2d.dxf"), "DXF (*.dxf)")
        if not out:
            return
        dlg = self._progress(tr("Đang trích xuất bản vẽ 2D từ file 3D..."), 0)
        res = []
        job = _Job(lambda: __import__("jig2d3d.core.step_drawing", fromlist=["step_to_drawing"]).step_to_drawing(
            files, out, orients))
        job.done.connect(lambda ok, val: res.append((ok, val)))
        self._wait(job)
        dlg.close()
        ok, val = res[0] if res else (False, "Huỷ")
        if not ok:
            LOG.error("Lỗi xuất 3D -> 2D: %s", val)
            QtWidgets.QMessageBox.warning(self, APP, tr("Lỗi nhập file 3D:\n{e}", e=tr(str(val))))
            self.show_name_check(tr("Lỗi nhập file 3D:\n{e}", e=tr(str(val))))
            return
        parts, layers = val
        text = tr("Đã xuất {n} linh kiện vào:\n{fn}\n\nCác layer: {layers}", n=len(parts), fn=out,
                  layers=", ".join(layers))
        letters = sum(len(p.engraved) for p in parts)
        if letters:
            text += "\n\n" + tr("Chữ / mũi tên khắc ({n} nét) nằm ở layer LASER: khắc sâu 0.1 mm, không theo độ sâu "
                               "trong file 3D.", n=letters)
        tight: dict = {}
        for p in parts:
            for name, counts in p.tight.items():
                tight[name] = [a + b for a, b in zip(tight.get(name, (0, 0)), counts)]
        if tight:
            text += "\n\n" + tr("Góc / khe có sẵn trong file 3D hẹp hơn dao (số chỗ dao Ø2 không vào hết | dao Ø1.5 "
                               "không vào hết):\n{list}",
                               list="\n".join(f"{n}: {a} | {b}" for n, (a, b) in sorted(tight.items())))
        skipped = sum(p.skipped for p in parts)
        if skipped:
            text += "\n\n" + tr("⚠ Có {n} mặt cong hoặc nghiêng (không phải vát 45°) không thể hiện được trên "
                                 "bản vẽ. Hãy kiểm tra lại các vị trí đó.", n=skipped)
        QtWidgets.QMessageBox.information(self, APP, text)

    def _wait(self, job):
        """Chạy luồng nền và chờ xong (giao diện vẫn phản hồi nhờ vòng lặp sự kiện cục bộ)."""
        loop = QtCore.QEventLoop()
        job.finished.connect(loop.quit)
        job.start()
        loop.exec()
        job.wait()

    def _progress(self, text, n):
        dlg = busy.WaitDialog(self, text, n)
        dlg.show()
        QtWidgets.QApplication.processEvents()
        return dlg

    def _run_batch(self, base, parts, note=""):
        self._batch_busy = True
        status = ""
        try:
            status = self._run_batch_inner(base, parts, note) or ""
        except Exception as e:
            traceback.print_exc()
            err = tr("Lỗi xuất hàng loạt:\n{e}", e=e)
            QtWidgets.QMessageBox.critical(self, APP, err)
            self.show_name_check(err, model=base)
        finally:
            self._batch_busy = False
            self._clear_state()      # xong (hoặc huỷ) -> về trạng thái ban đầu
        if status:
            self.statusBar().showMessage(status)

    def _reread_batch(self, base):
        """Đọc lại DXF đang xem trước (CAD vừa lưu) với cùng ngưỡng và chỉnh sửa layer. -> (model, select_parts)."""
        return self._read_drawing(base.path, base.overrides)

    def _build_batch(self, base, parts):
        """Dựng 3D từng linh kiện + từng bộ lắp ghép + ảnh xem trước. -> (items, sets, asms)."""
        n = len(parts)
        dlg = self._progress(tr("Đang dựng 3D từng linh kiện..."), n)
        try:
            job = BuildJob(base, parts)
            job.progress.connect(lambda i, name: (dlg.setValue(i), dlg.setLabelText(
                tr("Đang dựng 3D: {i}/{n}  {name}", i=i + 1, n=n, name=name))))
            self._wait(job)
            items = job.result
            sets_all = asm_sets(base)
            pick = getattr(self, "_set_pick", None)
            keep = [k for k, s in enumerate(sets_all) if pick is None or s.name in pick] or list(range(len(sets_all)))
            sets = [sets_all[k] for k in keep]   # chỉ các bộ người dùng chọn mở
            from ..core.asm_items import split_items
            from ..core.asm_sets import AsmSet
            shown = []                           # mỗi khung 'lapghep' 1 bộ; có bộ phụ thì từng hạng mục rồi tới tổng thể
            for k, s in zip(keep, sets):
                dlg.setLabelText(tr("Đang dựng bộ lắp ghép...") + (f"  {s.name}" if s.name else ""))
                dlg.setRange(0, 0)
                aj = AsmJob(use_set(base, sets_all, k))
                self._wait(aj)
                if aj.error:
                    raise RuntimeError(aj.error)
                own = []
                if aj.result.parts:
                    dlg.setLabelText(tr("Đang tách bộ lắp ghép theo hạng mục..."))
                    split = _Job(lambda a=aj.result: split_items(a, base.doc))
                    split.done.connect(lambda ok, val: own.append((ok, val)))
                    self._wait(split)
                    ok, val = own[0] if own else (False, "")
                    if not ok:
                        raise RuntimeError(str(val))
                    own = val
                shown += [(AsmSet(a.tag, s.inserts), a) for a in own] + [(s, aj.result)]
            sets, asms = [s for s, _ in shown], [a for _, a in shown]
            dlg.setLabelText(tr("Đang vẽ hình xem trước..."))
            dlg.setRange(0, 0)
            QtWidgets.QApplication.processEvents()

            def drawn(i, total):            # ảnh vẽ ở luồng giao diện: chỉ vẽ lại riêng hộp tiến trình
                dlg.setLabelText(tr("Đang vẽ hình xem trước...") + f"  {i}/{total}")
                dlg.repaint()               # KHÔNG processEvents: khung 3D khác vẽ chen giữa làm sập (access violation)
            material = self.view3d.cb_mat.currentData()
            render_thumbs(items, material, self.view3d.cb_color.currentIndex() == 0, drawn)
        finally:
            dlg.close()
        return items, sets, asms

    def _run_batch_inner(self, base, parts, note=""):
        state = None
        current, exported = 0, ""            # bộ đang xem; thông báo của lần xuất gần nhất
        warn = ""                            # cảnh báo nạp lại DXF không thành (hiện kèm ghi chú)
        reload_now = False
        self._batch_stale = False
        self._batch_watch.watch(base.path)   # CAD lưu lại DXF (kể cả lúc đang dựng) -> cửa sổ xem trước báo
        try:
            items, sets, asms = self._build_batch(base, parts)
            ui, self._snap_ui = getattr(self, "_snap_ui", None), None     # thiết lập đang xem lúc lưu trạng thái
            if ui:
                names = _set_names(sets, asms)
                if ui.get("bo") in names:
                    current = names.index(ui["bo"])
                state = (ui.get("muc_tach"), None)
            return self._batch_loop(base, items, sets, asms, note, state, current, exported, warn, reload_now)
        finally:
            self._batch_watch.stop()
            self._batch_box = None
            self._drop_box()

    def _drop_box(self, collect: bool = True):
        """Huỷ cửa sổ xem trước đã đóng. Nó là con của cửa sổ chính nên không tự mất: giữ nguyên cả bản vẽ, lưới 3D
        và khung VTK của lần xem đó, mỗi lần cập nhật bản vẽ tốn thêm hàng trăm MB."""
        box, self._old_box = self._old_box, None
        if box is not None:
            dispose(box, collect)

    def _batch_loop(self, base, items, sets, asms, note, state, current, exported, warn, reload_now):
        while True:
            box = None                               # biến còn trỏ tới hộp cũ thì dọn rác không thu được bản vẽ của nó
            self._drop_box(collect=reload_now)       # chỉ đổi bộ / ngôn ngữ thì khỏi dọn rác (0,2-0,8 giây)
            if reload_now:      # người dùng bấm cập nhật: đọc lại, dựng lại, giữ bộ + mức tách đang xem
                reload_now = self._batch_stale = False
                try:
                    nb, nsel = self._reread_batch(base)
                    if not nsel.parts and not nb.asm_inserts:
                        raise ValueError(tr("Bản vẽ không còn linh kiện hay khung 'lapghep'."))
                    items, sets, asms = self._build_batch(nb, nsel.parts)
                except Exception as e:
                    traceback.print_exc()
                    warn = "⚠ " + tr("Không nạp lại được DXF mới, đang hiện bản cũ: {e}", e=why(e, reading=True))
                    self._batch_stale = True             # vẫn còn bản mới chưa nạp: giữ nút để thử lại
                else:
                    base, warn = nb, ""
                    note = "\n".join(export_notes(nb, nsel)) if nb.export_marked else ""
                    current = min(current, max(0, len(sets) - 1))
            stem = os.path.splitext(os.path.basename(base.path))[0]
            title = os.path.basename(base.path)
            asm = asms[current] if asms else None
            if asm is not None and asm.overview:       # vật liệu, màu, tên vừa sửa ở từng hạng mục
                from ..core.asm_items import pull
                own = len(asm.overview)
                pull(asm, asms[current - own:current])
            tag = f"_{asm.tag}" if asm is not None and asm.tag else ""
            shown = (note + "\n" + warn).strip() if warn else note
            box = BatchDialog(self, title, items, asm, stem + tag + "_lapghep", shown, base=base,
                              sets=_set_names(sets, asms), current=current)
            box.finished.connect(lambda _, b=box: self._follow_renames(b.renames))
            if state is not None:
                box.restore_state(state)
                state = None
            self._batch_box = self._old_box = box
            if self._batch_stale:
                box.show_changed()
            try:
                code = box.exec()
            finally:
                self._batch_box = None
            for renames in box.renames:      # đổi tên vật liệu: các bộ chưa hiện cũng theo
                for other in asms:
                    if other is not asm:
                        for q in (*other.parts, *other.extra):
                            q.material = renames.get(q.material, q.material)
                        try:
                            save_positions(other)
                        except OSError as e:              # 1 bộ không ghi được thì các bộ sau vẫn phải lưu
                            QtWidgets.QMessageBox.warning(self, APP, tr("Không lưu được: {e}", e=why(e)))
            if code == BatchDialog.RELOAD:           # CAD vừa lưu DXF
                state = box.view_state()
                current = box.chosen_set
                reload_now = True
                continue
            if code == BatchDialog.SWITCH:
                state = box.view_state()
                current = box.chosen_set
                continue
            if code == BatchDialog.RELANG:          # đổi ngôn ngữ ngay trong cửa sổ xem trước
                state = box.view_state()
                self.cb_lang.setCurrentIndex(self.cb_lang.findData(box.cb_lang.currentData()))
                if note:
                    note = "\n".join(export_notes(base, select_parts(base)))
                continue
            if code != QtWidgets.QDialog.Accepted:
                return exported or tr("Đã huỷ xuất hàng loạt. Sửa bản vẽ rồi làm lại từ đầu.")
            todo, asm_out = box.export_plan()
            models = [b.model for b, _ in todo if b.model is not None]
            bad = sum(1 for m in models if m.errors) + (1 if asm_out is not None and asm_out.errors else 0)
            if not todo and asm_out is None:
                QtWidgets.QMessageBox.warning(self, APP, tr("Chưa chọn linh kiện nào để xuất."))
                continue
            if bad and not self._ask(tr("Có {n} linh kiện còn lỗi (viền đỏ). Vẫn xuất? "
                                        "(các nét lỗi sẽ bị bỏ qua, linh kiện không dựng được sẽ bị bỏ)", n=bad)):
                continue
            mode = "exact"
            if any(m.layers_of("VTOOL") for m in models):
                mode = self._ask_step_mode()
                if mode is None:
                    continue
            d = QtWidgets.QFileDialog.getExistingDirectory(
                self, tr("Chọn thư mục lưu các file STEP"),
                self.settings.value("last_out_dir", os.path.dirname(base.path)))
            if not d:
                continue
            self.settings.setValue("last_out_dir", d)
            jobs = [(b, os.path.join(d, nm + ".step"), nm) for b, nm in todo]
            asm_path = os.path.join(d, stem + tag + "_lapghep.step") if asm_out is not None else ""
            exist = [j for j in jobs if os.path.exists(j[1])] + [f for f in [asm_path] if f and os.path.exists(f)]
            if exist and not self._ask(tr("Có {n} file đã tồn tại trong thư mục. Ghi đè?", n=len(exist))):
                continue
            exported = self._export_step_files(base, jobs, mode, asm_out, asm_path, d)
            if len(sets) < 2:
                return exported
            state = box.view_state()         # nhiều bộ: quay lại để chọn bộ khác, đóng cửa sổ khi xong

    def _export_step_files(self, base, jobs, mode, asm_out, asm_path, d) -> str:
        total = len(jobs) + (1 if asm_path else 0)
        if not total:
            return tr("Không có gì để xuất.")
        dlg = self._progress(tr("Đang xuất STEP..."), total)
        job = ExportJob(jobs, mode, asm_out, asm_path)
        job.progress.connect(lambda i, name: (dlg.setValue(i), dlg.setLabelText(
            tr("Đang xuất STEP: {i}/{n}  {name}", i=i + 1, n=total, name=name))))
        self._wait(job)
        dlg.close()
        msg = tr("Đã xuất {ok}/{n} file STEP vào:\n{d}", ok=len(job.ok), n=total, d=d)
        if asm_path and mode == "mesh":
            msg += "\n\n" + tr("File lắp ghép dùng cung tròn thật, không có phần vát V.")
        if job.fail:
            msg += "\n\n" + tr("Lỗi:") + "\n" + "\n".join(f"• {nm}: {tr(e)}" for nm, e in job.fail)
        missed = job.missed()
        if missed:
            msg += "\n\n⚠ " + tr("File STEP thiếu vát hoặc lệch so với hình 3D (kiểm lại trước khi gia công):") + "\n"
            msg += "\n".join(f"• {nm}: {tr(t)}" for nm, t in missed[:12]) + ("\n…" if len(missed) > 12 else "")
        bad = bool(job.fail) or bool(missed)
        (QtWidgets.QMessageBox.warning if bad else QtWidgets.QMessageBox.information)(self, APP, msg)
        if job.fail:
            self.show_name_check(msg, model=base)
        return msg.splitlines()[0]

    def _follow_renames(self, renames_list: list):
        """Vật liệu bị đổi tên trong cửa sổ xem trước: ô vật liệu ở khung 3D chính giữ đúng lựa chọn."""
        if not renames_list:
            return
        name = self.view3d.cb_mat.currentData()
        for renames in renames_list:
            name = renames.get(name, name)
        self.view3d.refresh_materials()
        i = self.view3d.cb_mat.findData(name)
        if i >= 0:
            self.view3d.cb_mat.setCurrentIndex(i)
        self.settings.setValue("material", self.view3d.cb_mat.currentData())

    # ============================================================ bảng layer
    def _fill_table(self):
        m = self.model
        self._filling = True
        t = self.table
        t.setRowCount(0)
        order = {k: i for i, k in enumerate(["PHOI", "THR", "F", "B", "DAO", "VAT", "VTOOL", "LASER", "IGNORE"])}
        order.update({k: len(order) for k in KIND_KEYS if k not in order})
        # layer phôi không có nét nào trong phôi (phôi của linh kiện khác) xuống cuối, đừng chiếm mấy dòng đầu
        names = sorted(m.layers, key=lambda n: (m.rule(n).kind == "PHOI" and not m.layers[n].count,
                                                order[m.rule(n).kind], m.rule(n).depth or 0, n))
        hidden = self._hidden_layers()
        for n in names:
            if n in hidden:
                continue
            info = m.layers[n]
            r = t.rowCount()
            t.insertRow(r)
            on = QtWidgets.QTableWidgetItem()
            on.setFlags(QtCore.Qt.ItemIsUserCheckable | QtCore.Qt.ItemIsEnabled)
            on.setCheckState(QtCore.Qt.Checked)
            on.setData(QtCore.Qt.UserRole, n)
            t.setItem(r, COL_ON, on)
            col = QtWidgets.QTableWidgetItem()
            col.setBackground(QtGui.QColor(*aci_rgb(info.color)))
            col.setFlags(QtCore.Qt.ItemIsEnabled)
            t.setItem(r, COL_COLOR, col)
            it = QtWidgets.QTableWidgetItem(n)
            it.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
            t.setItem(r, COL_NAME, it)
            cb = NoWheelCombo()      # lăn chuột chỉ cuộn bảng, đổi loại phải bấm chọn
            row_kinds = KIND_KEYS if m.rule(n).kind in ("LAPGHEP", "XUAT") else EDIT_KINDS
            for k in row_kinds:
                cb.addItem(tr(KINDS[k]), k)
            cb.setProperty("layer", n)
            cb.currentIndexChanged.connect(self._kind_changed)
            t.setCellWidget(r, COL_KIND, cb)
            for c in (COL_VAL, COL_INFO, COL_N):
                x = QtWidgets.QTableWidgetItem()
                x.setFlags(QtCore.Qt.ItemIsEnabled | (QtCore.Qt.ItemIsEditable if c == COL_VAL else QtCore.Qt.NoItemFlags))
                t.setItem(r, c, x)
            self._update_row(r)
        self._fit_name_column()
        self._filling = False

    def _hidden_layers(self) -> set[str]:
        """Layer không đưa vào bảng: không có nét / chữ nào trong phôi, hoặc "Bỏ qua" (chưa có phôi thì chỉ
        ẩn layer Gerber). Vẫn hiện: layer người dùng tự gán loại, layer vừa bấm xem từ danh sách kiểm tra."""
        m = self.model
        inside = m.layers_in_plate()

        def hidden(n):
            if m.rule(n).kind == "IGNORE" and n not in m.overrides:
                return m.plate is not None or is_gerber_layer(n)
            return n not in inside

        return {n for n in m.layers if n not in self._revealed and hidden(n)}

    def _refill_table(self):
        """Lập lại bảng layer, giữ ô Hiện đang tích."""
        vis = {self._layer_of_row(r): self.table.item(r, COL_ON).checkState() for r in range(self.table.rowCount())}
        self._fill_table()
        self._filling = True
        for r in range(self.table.rowCount()):
            n = self._layer_of_row(r)
            if n in vis:
                self.table.item(r, COL_ON).setCheckState(vis[n])
        self._filling = False

    def _row_of(self, layer):
        for r in range(self.table.rowCount()):
            if self.table.item(r, COL_ON).data(QtCore.Qt.UserRole) == layer:
                return r
        return -1

    def _update_row(self, r):
        m = self.model
        n = self.table.item(r, COL_ON).data(QtCore.Qt.UserRole)
        rule = m.rule(n)
        info = m.layers[n]
        was = self._filling
        self._filling = True
        cb = self.table.cellWidget(r, COL_KIND)
        cb.blockSignals(True)
        idx = cb.findData(rule.kind)
        if idx >= 0:
            cb.setCurrentIndex(idx)
        cb.blockSignals(False)
        val = {"PHOI": rule.depth, "F": rule.depth, "B": rule.depth,
               "VAT": rule.chamfer, "DAO": rule.chamfer, "VTOOL": rule.depth}.get(rule.kind)
        vi = self.table.item(r, COL_VAL)
        vi.setText(fmt(val) if val is not None else "")
        editable = rule.kind in ("PHOI", "F", "B", "VAT", "DAO", "VTOOL")
        vi.setFlags(QtCore.Qt.ItemIsEnabled | (QtCore.Qt.ItemIsEditable if editable else QtCore.Qt.NoItemFlags))
        vi.setToolTip(tr({"PHOI": "Chiều dày phôi", "F": "Độ sâu", "B": "Độ sâu",
                          "VAT": "Cạnh vát C", "DAO": "Vát đỉnh C",
                          "VTOOL": "Độ sâu mũi dao"}.get(rule.kind, "")))
        desc = rule.describe() + (tr("   (đã sửa tay)") if n in m.overrides else "")
        self.table.item(r, COL_INFO).setText(desc)
        tip = f"{n}: {desc}\n" + tr("Nhấp đúp hoặc bấm chuột phải để sửa chi tiết quy tắc layer")
        self.table.item(r, COL_INFO).setToolTip(tip)
        self.table.item(r, COL_NAME).setToolTip(tip)
        self.table.item(r, COL_N).setText(f"{info.count}")
        grey = rule.kind == "IGNORE"
        self.table.item(r, COL_NAME).setForeground(QtGui.QColor(theme.TEXT_MUTED if grey else theme.TEXT))
        self._filling = was

    def _edit_layer_detail(self, row: int):
        if not self.model or row < 0 or row >= self.table.rowCount():
            return
        n = self.table.item(row, COL_ON).data(QtCore.Qt.UserRole)
        dlg = LayerRuleDialog(self, n, self.model.rule(n), n in self.model.overrides)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        if dlg.reset_requested:
            self.model.overrides.pop(n, None)
        elif dlg.result_rule is not None:
            self.model.set_rule(n, dlg.result_rule)
        self._after_edit(n)

    def _cell_double_clicked(self, row: int, col: int):
        if col in (COL_NAME, COL_INFO):
            self._edit_layer_detail(row)

    def _table_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0 or not self.model:
            return
        n = self.table.item(row, COL_ON).data(QtCore.Qt.UserRole)
        menu = QtWidgets.QMenu(self)
        a_edit = menu.addAction(tr("Sửa chi tiết quy tắc…"))
        a_edit.triggered.connect(lambda: self._edit_layer_detail(row))
        if n in self.model.overrides:
            a_rst = menu.addAction(tr("Trả về mặc định"))
            a_rst.triggered.connect(lambda: (self.model.overrides.pop(n, None), self._after_edit(n)))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _kind_changed(self):
        if self._filling or not self.model:
            return
        cb = self.sender()
        n = cb.property("layer")
        r = copy.deepcopy(self.model.rule(n))
        r.kind = cb.currentData()
        r.notes = []
        self.model.set_rule(n, r)
        self._after_edit(n)

    def _item_changed(self, item):
        if self._filling or not self.model:
            return
        r_ = item.row()
        n = self.table.item(r_, COL_ON).data(QtCore.Qt.UserRole)
        if item.column() == COL_ON:
            self.view2d.set_layer_visible(n, item.checkState() == QtCore.Qt.Checked)
            return
        if item.column() == COL_VAL:
            txt = item.text().strip().replace(",", ".")
            r = copy.deepcopy(self.model.rule(n))
            if r.kind == "DAO" and txt in ("", "0", "0.0"):
                r.chamfer = None
                r.notes = []
                self.model.set_rule(n, r)
                self._after_edit(n)
                return
            try:
                v = float(txt)
            except ValueError:
                self._update_row(r_)
                return
            if v <= 0:
                self._update_row(r_)
                self.statusBar().showMessage(tr("Giá trị phải lớn hơn 0."))
                return
            r.notes = []
            if r.kind in ("VAT", "DAO"):
                r.chamfer = v
            else:
                r.depth = v
            self.model.set_rule(n, r)
            self._after_edit(n)

    def _after_edit(self, layer):
        self._run_busy(tr("Đang kiểm tra lại bản vẽ..."), self.model.analyze)
        r = self._row_of(layer)
        if r >= 0:
            self._update_row(r)
        shown = {self._layer_of_row(i) for i in range(self.table.rowCount())}
        if shown != set(self.model.layers) - self._hidden_layers():     # đổi layer phôi -> đổi danh sách
            QtCore.QTimer.singleShot(0, self._refill_table_if_open)     # sau khi ô vừa sửa xử lý xong
        self._refresh()
        self.statusBar().showMessage(tr("Đã cập nhật layer '{n}'. Bấm XUẤT 3D để dựng lại.", n=layer))

    def _refill_table_if_open(self):
        if self.model:
            self._refill_table()

    def _show_layers(self, mode):
        if not self.model:
            return
        for r in range(self.table.rowCount()):
            n = self.table.item(r, COL_ON).data(QtCore.Qt.UserRole)
            on = mode is None or self.model.rule(n).kind not in ("IGNORE",)
            self.table.item(r, COL_ON).setCheckState(QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)
        for n in self._hidden_layers():      # layer không có dòng trong bảng vẫn ẩn/hiện theo nút
            self.view2d.set_layer_visible(n, mode is None or self.model.rule(n).kind != "IGNORE")
        self.view2d.fit()

    def _spin(self, tb, label, tip, value, hi: float = 5.0):
        lb = QtWidgets.QLabel()
        self.tx.add(lb.setText, label)
        self.tx.add(lb.setToolTip, tip)
        tb.addWidget(lb)
        sp = QtWidgets.QDoubleSpinBox()
        sp.setDecimals(2)
        sp.setSingleStep(0.05)
        sp.setRange(0.0, hi)
        sp.setSuffix(" mm")
        sp.setValue(value)
        sp.setFixedWidth(86)
        self.tx.add(sp.setToolTip, tip)
        tb.addWidget(sp)
        return sp

    def _wall_changed(self, _=None):
        self.settings.setValue("min_side", self.sp_wall.value())
        self.settings.setValue("min_floor", self.sp_floor.value())
        self.settings.setValue("min_step_chamfer", self.sp_vat.value())
        self.settings.setValue("min_corner_r", self.sp_corner.value())
        if self.model:
            self._wall_timer.start()          # gõ "0.75" hay giữ nút mũi tên chỉ kiểm tra lại 1 lần

    def _flush_walls(self):
        """Ngưỡng vừa đổi mà chưa kiểm tra lại -> làm ngay, trước khi dùng kết quả kiểm tra."""
        if self._wall_timer.isActive():
            self._apply_walls()

    def _apply_walls(self):
        self._wall_timer.stop()
        if self._working or self._step_job is not None or getattr(self, "_solid_job", None) is not None:
            self._wall_timer.start()          # không phân tích lại khi luồng khác đang đọc model
            return
        if self.model:
            self.model.min_wall = self.sp_wall.value()
            self.model.min_floor = self.sp_floor.value()
            self.model.min_step_chamfer = self.sp_vat.value()
            self.model.min_corner_r = self.sp_corner.value()
            self._run_busy(tr("Đang kiểm tra lại bản vẽ..."), self.model.analyze)
            self._refresh()

    # ============================================================== lỗi
    def _refresh(self):
        m = self.model
        self._spot = (-1, 0)
        if m.plate is not None:
            x0, y0, x1, y1 = m.plate.bounds
            size = tr("Phôi {w} × {h} × {t} mm", w=f"{x1 - x0:g}", h=f"{y1 - y0:g}", t=fmt(m.thickness))
        else:
            size = tr("Chưa có phôi")
        self.lbl_file.setText(f"{os.path.basename(m.path)}\n{size}")
        self._fill_issues()

    def _fill_issues(self):
        m = self.model
        self._spot = (-1, 0)
        self.issues.blockSignals(True)
        self.issues.clear()
        ne = sum(i.level == "error" for i in m.issues)
        nw = sum(i.level == "warning" for i in m.issues)
        for row, iss in enumerate(m.issues):
            it = QtWidgets.QListWidgetItem(f"{iss.icon}  {tr(iss.message)}")
            it.setData(ISSUE_ROLE, row)
            it.setForeground(QtGui.QColor(theme.LEVEL_COLORS[iss.level]))
            self.issues.addItem(it)
        if not m.issues:
            it = QtWidgets.QListWidgetItem(tr("✔  Không phát hiện lỗi. Có thể XUẤT 3D."))
            it.setForeground(QtGui.QColor(theme.SUCCESS))
            self.issues.addItem(it)
        self.issues.blockSignals(False)
        self.lbl_issues.setText(tr("Kiểm tra bản vẽ:  {ne} lỗi,  {nw} cảnh báo", ne=ne, nw=nw))
        if self._view3d is not None:
            self.view3d.clear_marks()
        self.issue_actions.update_state()

    def _issue_clicked(self, row, click=False):
        if not self.model or row < 0 or row >= len(self.model.issues):
            return
        if click and self._spot[0] != row:
            return          # lần click đầu đã được currentRowChanged xử lý
        idx = self._spot[1] + 1 if (click and self._spot[0] == row) else 0
        if click and self._spot[0] == row and self._spot_skip:
            idx, self._spot_skip = self._spot[1], False
        else:
            self._spot_skip = not click
        iss = self.model.issues[row]
        pts = issue_points_3d(self.model, iss)
        n = len(pts)
        self._spot = (row, idx % n if n else 0)
        if self.solid is None:
            # chưa có 3D: dựng luôn (không hỏi lại vì người dùng đang xem chính các lỗi này), xong sẽ hiện mũi tên
            self._pending_marks = True
            self.make_3d(confirm=False)
        else:
            self._show_marks()
        if iss.layer:
            if iss.layer in self.model.layers and self._row_of(iss.layer) < 0:
                self._revealed.add(iss.layer)          # layer đang ẩn: hiện ra để đổi loại được
                self._refill_table()
            r = self._row_of(iss.layer)
            if r >= 0:
                self.table.selectRow(r)

    def _show_marks(self):
        """Hiện mũi tên 3D cho cảnh báo đang chọn."""
        row, i = self._spot
        if not self.model or self.solid is None or row < 0 or row >= len(self.model.issues):
            return
        pts = issue_points_3d(self.model, self.model.issues[row])
        self.tabs.setCurrentIndex(1)
        if not pts:
            self.view3d.clear_marks()
            self.statusBar().showMessage(tr("Cảnh báo này không có vị trí cụ thể."))
            return
        self.view3d.show_marks(pts, i)
        if len(pts) > 1:
            self.statusBar().showMessage(tr(
                "Vị trí {i}/{n} (mũi tên đỏ đậm trên 3D). Bấm lại vào dòng cảnh báo để sang vị trí tiếp theo.",
                i=i + 1, n=len(pts)))

    def _picked(self, e):
        try:
            lay = e.dxf.layer
            rule = self.model.rule(lay) if self.model and lay in self.model.layers else None
            closed = ""
            if e.dxftype() in ("LWPOLYLINE", "POLYLINE"):
                c = getattr(e, "closed", False) or getattr(e, "is_closed", False)
                closed = tr(" — kín") if c else tr(" — HỞ")
            self.statusBar().showMessage(f"{e.dxftype()}  |  layer '{lay}'{closed}"
                                         + (f"  |  {rule.describe()}" if rule else ""))
            r = self._row_of(lay)
            if r >= 0:
                self.table.selectRow(r)
        except Exception:
            pass

    # ================================================================ 3D
    def make_3d(self, confirm=True):
        self._flush_walls()
        m = self.model
        if not m:
            return
        if confirm:
            self._pending_marks = False
        if m.plate is None:
            err = tr("Chưa có biên dạng phôi (layer 'PHOI <dày>').")
            QtWidgets.QMessageBox.warning(self, APP, err)
            self.show_name_check(err)
            return
        if m.errors and confirm:
            if not self._ask(tr("Bản vẽ còn {n} lỗi (xem danh sách bên trái).\n"
                                "Vẫn dựng 3D? (các nét lỗi sẽ bị bỏ qua)", n=len(m.errors))):
                return
        if getattr(self, "_solid_job", None) is not None:
            return
        dlg = busy.WaitDialog(self, tr("Đang dựng mô hình 3D..."))
        dlg.setMinimumDuration(300)
        # khối phức tạp (dao V quét, nhiều biên dạng): thư viện dựng khối giữ luôn luồng giao diện vài giây,
        # hộp tiến trình phải được vẽ xong TRƯỚC khi bắt đầu
        if m.layers_of("VTOOL") or sum(map(len, m.polys.values())) > 200:
            dlg.show()
            dlg.repaint()
            QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)
        job = _Job(lambda: (build_solid(m), laser_lines(m)))
        self._solid_job = (job, dlg, m)
        job.done.connect(self._solid_done)
        job.start()

    def _solid_done(self, ok, res):
        job, dlg, m = self._solid_job
        dlg.close()
        job.wait()
        self._solid_job = None
        if m is not self.model:      # file đã đổi / đã làm mới trong lúc dựng
            return
        if not ok:
            QtWidgets.QMessageBox.critical(self, APP, tr("Lỗi dựng 3D:\n{r}", r=tr(str(res))))
            self.show_name_check(tr("Lỗi dựng 3D:\n{r}", r=tr(str(res))))
            return
        (verts, tris, labels), laser = res
        colors = {n: aci_rgb(i.color) for n, i in m.layers.items()}
        self.solid = (verts, tris)
        self.tabs.setCurrentIndex(1)
        self.view3d.set_solid(m, verts, tris, labels, laser, colors)
        self._status3d = len(tris)
        self.statusBar().showMessage(tr("Đã dựng 3D: {n} tam giác. Click lên mô hình để xem độ sâu.", n=self._status3d))
        if getattr(self, "_pending_marks", False):
            self._pending_marks = False
            self._show_marks()

    def _ask_step_mode(self):
        """Bản vẽ có dao vát V: hỏi kiểu STEP. Trả về 'exact' | 'mesh' | None (huỷ)."""
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(APP)
        box.setIcon(QtWidgets.QMessageBox.Question)
        box.setText(tr("Bản vẽ có đường dao vát V. Chọn kiểu file STEP:"))
        box.setInformativeText(tr(
            "• Đầy đủ vát V: có đủ mọi chi tiết, kể cả vát V; lỗ, góc bo, vát theo cung là mặt cong thật, "
            "vài chỗ giao phức tạp có thể còn mặt phẳng nhỏ.\n• Chính xác: cung tròn thật, đo được bán kính; KHÔNG có phần vát V."))
        b_full = box.addButton(tr("Đầy đủ vát V"), QtWidgets.QMessageBox.AcceptRole)
        b_exact = box.addButton(tr("Chính xác (không vát V)"), QtWidgets.QMessageBox.AcceptRole)
        box.addButton(tr("Huỷ"), QtWidgets.QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is b_full:
            return "mesh"
        return "exact" if box.clickedButton() is b_exact else None

    def export_step(self):
        self._flush_walls()
        m = self.model
        if not m or m.plate is None or self._step_job is not None:
            return
        if m.errors:
            if not self._ask(tr("Bản vẽ còn {n} lỗi. Vẫn xuất STEP? (các nét lỗi sẽ bị bỏ qua)", n=len(m.errors))):
                return
        mode = "exact"
        if m.layers_of("VTOOL"):
            mode = self._ask_step_mode()
            if mode is None:
                return
        base = os.path.splitext(m.path)[0] + ".step"
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, tr("Lưu STEP"), base, "STEP (*.step *.stp)")
        if not fn:
            return
        try:
            check_writable(fn)            # đang mở ở CAD thì báo ngay, khỏi dựng khối vài chục giây rồi mới biết
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, APP, tr("Lỗi xuất STEP:\n{m}", m=why(e)))
            return
        dlg = QtWidgets.QProgressDialog(tr("Đang dựng khối STEP (vài giây đến vài chục giây)..."), None, 0, 0, self)
        dlg.setWindowTitle(APP)
        dlg.setWindowModality(QtCore.Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.show()
        job = _StepJob(m, fn, mode)
        self._step_job = (job, dlg)
        job.done.connect(self._step_done)
        job.start()

    def _step_done(self, ok, msg):
        job, dlg = self._step_job
        dlg.close()
        job.wait()
        self._step_job = None
        if ok:
            self.statusBar().showMessage(msg)
            QtWidgets.QMessageBox.information(self, APP, msg)
        else:
            QtWidgets.QMessageBox.critical(self, APP, tr("Lỗi xuất STEP:\n{m}", m=tr(msg)))
            self.show_name_check(tr("Lỗi xuất STEP:\n{m}", m=tr(msg)))


class _MultiPart(Exception):
    """Báo hiệu: file có nhiều linh kiện (thoát khỏi nhánh nạp 1 linh kiện)."""


class _StepJob(QtCore.QThread):
    done = QtCore.Signal(bool, str)

    def __init__(self, model, path, mode="exact"):
        super().__init__()
        self.model, self.path, self.mode = model, path, mode

    def run(self):
        if self.mode == "mesh":
            try:
                from ..core.step_mesh import save_step_mesh
                from ..core.step_surfaces import arc_centers
                v, t, _ = build_solid(self.model, coarse=0.05)
                name = os.path.splitext(os.path.basename(self.path))[0]
                nf = save_step_mesh(self.path, v, t, name, centers=arc_centers(self.model))
                vol = mesh_volume(v, t)
                mb = os.path.getsize(self.path) / 1e6
                self.done.emit(True, tr("Đã lưu STEP (đầy đủ vát V): {p}\n{nf} mặt, {mb} MB, thể tích {v} cm³",
                                        p=self.path, nf=nf, mb=f"{mb:.1f}", v=f"{vol / 1000:.2f}"))
            except Exception as e:
                traceback.print_exc()
                self.done.emit(False, why(e))
            return
        try:
            from ..core.step import build_step_shape, save_step, shape_volume
            notes = []
            shape = build_step_shape(self.model, notes.append)
            name = os.path.splitext(os.path.basename(self.path))[0]
            save_step(self.path, shape, name)
            vol = shape_volume(shape)
            extra = ("\n" + "\n".join(tr(n) for n in notes)) if notes else ""
            self.done.emit(True, tr("Đã lưu STEP: {p}\nThể tích: {v} cm³{extra}",
                                    p=self.path, v=f"{vol / 1000:.2f}", extra=extra))
        except Exception as e:
            traceback.print_exc()
            self.done.emit(False, why(e))


class _Job(QtCore.QThread):
    """Chạy 1 hàm nặng ở luồng nền."""
    done = QtCore.Signal(bool, object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(True, self.fn())
        except Exception as e:
            traceback.print_exc()
            self.done.emit(False, why(e))
