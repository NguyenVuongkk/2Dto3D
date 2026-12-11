"""Cửa sổ chính."""
from __future__ import annotations

import copy
import os
import traceback

from PySide6 import QtCore, QtGui, QtWidgets

from .. import i18n
from ..i18n import LANGS, Bind, tr
from ..core.model import JigModel, issue_points_3d
from ..core.rules import KINDS, LayerRule, fmt
from ..core.batch import export_notes, select_parts
from ..core.solid import build_solid, laser_lines, mesh_volume
from ..core.assembly import save_assembly_step  # noqa: F401  (đảm bảo PyInstaller gom module)
from .batch_dialog import AsmJob, BatchDialog, BuildJob, ExportJob, render_thumbs
from .view2d import View2D
from .view3d import MATERIALS, View3D, aci_rgb

APP = "Jig 2D → 3D"
COPYRIGHT = "Bản quyền © 2026 thuộc về Nguyễn Văn Vương. Bảo lưu mọi quyền."
KIND_KEYS = list(KINDS)
COL_ON, COL_COLOR, COL_NAME, COL_KIND, COL_VAL, COL_INFO, COL_N = range(7)
HEAD = ["Hiện", "Màu", "Layer", "Loại", "Giá trị", "Ý nghĩa", "Nét"]


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP)
        self.resize(1500, 900)
        self.setAcceptDrops(True)
        self.settings = QtCore.QSettings("jig2d3d", "jig2d3d")
        self.model: JigModel | None = None
        self.solid = None
        self._filling = False

        # ---------------- thanh công cụ
        i18n.set_lang(self.settings.value("lang", "vi"))
        self.tx = Bind()
        tb = self.addToolBar("main")
        tb.setMovable(False)
        tb.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        st = self.style()
        self.act_open = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_DialogOpenButton), "", self.open_dialog)
        self.tx.add(self.act_open.setText, "Mở DXF")
        self.act_open.setShortcut("Ctrl+O")
        self.act_reload = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_BrowserReload), "", self.reload)
        self.tx.add(self.act_reload.setText, "Tải lại")
        self.act_reload.setShortcut("F5")
        self.act_reset = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_DialogResetButton), "", self.reset)
        self.tx.add(self.act_reset.setText, "Làm mới")
        self.tx.add(self.act_reset.setToolTip,
                    "Đưa phần mềm về trạng thái ban đầu như khi vừa mở (xoá bản vẽ, chỉnh sửa layer, mô hình 3D)")
        self.act_reset.setShortcut("Ctrl+R")
        tb.addSeparator()
        self.act_3d = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_MediaPlay), "", self.make_3d)
        self.tx.add(self.act_3d.setText, "XUẤT 3D")
        self.act_3d.setShortcut("F6")
        f = self.act_3d.font()
        f.setBold(True)
        self.act_3d.setFont(f)
        self.act_step = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_DialogSaveButton), "", self.export_step)
        self.tx.add(self.act_step.setText, "Lưu STEP")
        self.tx.add(self.act_step.setToolTip,
                    "Xuất khối đặc STEP (giữ cung tròn thật) để mở bằng SolidWorks, Inventor, NX, Creo...")
        self.act_batch = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_FileDialogDetailedView), "",
                                      self.batch_open)
        self.tx.add(self.act_batch.setText, "Xuất hàng loạt")
        self.tx.add(self.act_batch.setToolTip,
                    "Chọn 1 file DXF gồm nhiều linh kiện (mỗi viền phôi là 1 linh kiện), xem trước 3D rồi tự động "
                    "xuất STEP từng linh kiện. Tên file lấy từ chữ ngay dưới bản vẽ, không có thì đặt theo "
                    "ngày + số thứ tự.")
        self.act_import3d = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_ArrowDown), "", self.import_3d)
        self.tx.add(self.act_import3d.setText, "Nhập 3D → block 2D")
        self.tx.add(self.act_import3d.setToolTip,
                    "Biến file STEP thành block 2D để chép vào bản vẽ lắp ghép; khi dựng 3D vẫn dùng khối gốc")
        self.act_drawing = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_ArrowBack), "", self.step_to_2d)
        self.tx.add(self.act_drawing.setText, "3D → bản vẽ 2D")
        self.tx.add(self.act_drawing.setToolTip,
                    "Xuất file STEP thành bản vẽ DXF gia công: cùng độ sâu chung 1 layer, nét kín, cung tròn thật")
        self.act_quote = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_FileDialogInfoView), "",
                                      self.quote_open)
        self.tx.add(self.act_quote.setText, "Báo giá pallet")
        self.tx.add(self.act_quote.setToolTip,
                    "Báo giá nhanh pallet hàn sóng từ kích thước PCB và file pick & place (chưa cần bản vẽ jig)")
        tb.addSeparator()
        old = float(self.settings.value("min_wall", 0.6))     # bản cũ dùng 1 giá trị chung
        self.sp_wall = self._spin(tb, " Thành ngang tối thiểu: ", "Thành đứng giữa 2 hốc, hoặc giữa hốc và mép phôi",
                                  float(self.settings.value("min_side", old)))
        self.sp_floor = self._spin(tb, " Đế tối thiểu: ",
                                   "Phần còn lại theo chiều dày (đáy hốc, chỗ mặt trước và mặt sau chồng nhau)",
                                   float(self.settings.value("min_floor", old)))
        self.sp_vat = self._spin(tb, " Hạ bậc–vát tối thiểu: ",
                                 "Chỗ mỏng nhất giữa hạ bậc phay mặt trước và mặt vát (dao V / VAT) mặt sau",
                                 float(self.settings.value("min_step_chamfer", old)))
        for sp in (self.sp_wall, self.sp_floor, self.sp_vat):
            sp.valueChanged.connect(self._wall_changed)
        tb.addSeparator()
        lb = QtWidgets.QLabel()
        self.tx.add(lb.setText, " Ngôn ngữ / 语言: ")
        tb.addWidget(lb)
        self.cb_lang = QtWidgets.QComboBox()
        for code, name in LANGS:
            self.cb_lang.addItem(name, code)
        self.cb_lang.setCurrentIndex(max(0, self.cb_lang.findData(i18n.get_lang())))
        self.cb_lang.currentIndexChanged.connect(self._lang_changed)
        tb.addWidget(self.cb_lang)
        for a in (self.act_reload, self.act_3d, self.act_step):
            a.setEnabled(False)
        self._step_job = None

        # ---------------- bên trái
        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(6, 6, 6, 6)
        self.lbl_file = QtWidgets.QLabel()
        self.tx.add(self.lbl_file.setText, "Chưa mở file")
        self.lbl_file.setWordWrap(True)
        self.lbl_file.setStyleSheet("font-weight:bold; padding:4px;")
        lv.addWidget(self.lbl_file)

        self.table = QtWidgets.QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([tr(x) for x in HEAD])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked
                                   | QtWidgets.QAbstractItemView.EditKeyPressed)
        h = self.table.horizontalHeader()
        for c, mode in [(COL_ON, h.ResizeMode.ResizeToContents), (COL_COLOR, h.ResizeMode.ResizeToContents),
                        (COL_NAME, h.ResizeMode.Interactive), (COL_KIND, h.ResizeMode.ResizeToContents),
                        (COL_VAL, h.ResizeMode.ResizeToContents), (COL_INFO, h.ResizeMode.Stretch),
                        (COL_N, h.ResizeMode.ResizeToContents)]:
            h.setSectionResizeMode(c, mode)
        self.table.setColumnWidth(COL_NAME, 150)
        self.table.itemChanged.connect(self._item_changed)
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
        self.lbl_issues.setStyleSheet("font-weight:bold; padding-top:6px;")
        lv.addWidget(self.lbl_issues)
        self.issues = QtWidgets.QListWidget()
        self.issues.setWordWrap(True)
        self.issues.itemClicked.connect(lambda it: self._issue_clicked(self.issues.row(it), True))
        self.issues.currentRowChanged.connect(self._issue_clicked)
        self._spot = (-1, 0)     # (dòng cảnh báo, vị trí đang xem)
        self._spot_skip = False  # click đầu tiên vào dòng mới: chỉ chọn, chưa sang vị trí kế
        lv.addWidget(self.issues, 2)

        # ---------------- bên phải
        self.tabs = QtWidgets.QTabWidget()
        self.view2d = View2D()
        self.view3d = View3D()
        self.tabs.addTab(self.view2d, "")
        self.tabs.addTab(self.view3d, "")
        self.tx.add(lambda t: self.tabs.setTabText(0, t), "Bản vẽ 2D")
        self.tx.add(lambda t: self.tabs.setTabText(1, t), "Mô hình 3D")
        self.view2d.mouse_at.connect(lambda x, y: self.lbl_xy.setText(f"X {x:.3f}   Y {y:.3f}"))
        self.view2d.picked.connect(self._picked)
        self.view3d.info.connect(lambda s: self.statusBar().showMessage(s))
        mat = self.settings.value("material", "")
        if mat in MATERIALS:
            self.view3d.cb_mat.setCurrentIndex(self.view3d.cb_mat.findData(mat))
        self.view3d.cb_mat.currentIndexChanged.connect(
            lambda _: self.settings.setValue("material", self.view3d.cb_mat.currentData()))

        split = QtWidgets.QSplitter()
        split.addWidget(left)
        split.addWidget(self.tabs)
        split.setStretchFactor(1, 1)
        split.setSizes([520, 980])
        self.setCentralWidget(split)
        self.lbl_xy = QtWidgets.QLabel()
        self.statusBar().addPermanentWidget(self.lbl_xy)
        self.statusBar().addPermanentWidget(self.view3d.lbl_mass)
        self.lbl_copy = QtWidgets.QLabel()
        self.lbl_copy.setStyleSheet("color:#8a94a6; padding:0 6px;")
        self.tx.add(self.lbl_copy.setText, COPYRIGHT)
        self.statusBar().addPermanentWidget(self.lbl_copy)      # góc dưới bên phải
        self.statusBar().showMessage(tr("Mở file DXF để bắt đầu (Ctrl+O hoặc kéo thả)."))

    def _lang_changed(self):
        code = self.cb_lang.currentData()
        self.settings.setValue("lang", code)
        i18n.set_lang(code)
        self.retranslate()

    def retranslate(self):
        self.tx.apply()
        self.view3d.retranslate()
        self.view2d.retranslate()
        self.table.setHorizontalHeaderLabels([tr(x) for x in HEAD])
        for r in range(self.table.rowCount()):
            cb = self.table.cellWidget(r, COL_KIND)
            for i, k in enumerate(KIND_KEYS):
                cb.setItemText(i, tr(KINDS[k]))
        if self.model:
            for r in range(self.table.rowCount()):
                self._update_row(r)
            self._refresh()
        else:
            self.statusBar().showMessage(tr("Mở file DXF để bắt đầu (Ctrl+O hoặc kéo thả)."))

    def _ask(self, text) -> bool:
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(APP)
        box.setIcon(QtWidgets.QMessageBox.Question)
        box.setText(text)
        yes = box.addButton(tr("Có"), QtWidgets.QMessageBox.YesRole)
        box.addButton(tr("Không"), QtWidgets.QMessageBox.NoRole)
        box.exec()
        return box.clickedButton() is yes

    def closeEvent(self, ev):
        if self._step_job is not None:
            self._step_job[0].wait()
        if getattr(self, "_solid_job", None) is not None:
            self._solid_job[0].wait()
        try:
            self.view3d.plotter.close()
        except Exception:
            pass
        super().closeEvent(ev)

    # =============================================================== file
    def dragEnterEvent(self, ev):
        if any(u.toLocalFile().lower().endswith(".dxf") for u in ev.mimeData().urls()):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for u in ev.mimeData().urls():
            if u.toLocalFile().lower().endswith(".dxf"):
                self.open_file(u.toLocalFile())
                break

    def open_dialog(self):
        d = self.settings.value("last_dir", "")
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Mở bản vẽ DXF"), d, "DXF (*.dxf)")
        if fn:
            self.settings.setValue("last_dir", os.path.dirname(fn))
            self.open_file(fn)

    def reload(self):
        if self.model:
            ov = self.model.overrides
            self.open_file(self.model.path, overrides=ov)

    def _busy(self) -> bool:
        """Đang dựng 3D / xuất STEP ở luồng nền -> không cho đổi file."""
        if (self._step_job is not None or getattr(self, "_solid_job", None) is not None
                or getattr(self, "_batch_busy", False)):
            self.statusBar().showMessage(tr("Đang dựng 3D / xuất STEP, chờ xong rồi thử lại."))
            return True
        return False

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
        self.model = None
        self.solid = None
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
        self.view2d.reset()
        self.view3d.clear()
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
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        multi = None
        try:
            m = JigModel(fn)
            m.min_wall = self.sp_wall.value()
            m.min_floor = self.sp_floor.value()
            m.min_step_chamfer = self.sp_vat.value()
            if overrides:
                m.overrides = {k: v for k, v in overrides.items() if k in m.layers}
            m.analyze()
            sel = select_parts(m)
            if m.export_marked or len(sel.parts) > 1 or m.asm_inserts:
                multi = (m, sel)      # nhiều linh kiện / có khung xuất: hỏi xuất hàng loạt, không nạp bản vẽ 2D
                raise _MultiPart
            self.model = m
            self.solid = None
            self.view2d.load(m.doc)
            self.view3d.clear()
            self.tabs.setCurrentIndex(0)
            self._fill_table()
            self._refresh()
            for a in (self.act_reload, self.act_3d, self.act_step):
                a.setEnabled(True)
            self.setWindowTitle(f"{APP} — {os.path.basename(fn)}")
        except _MultiPart:
            pass
        except Exception as e:
            traceback.print_exc()
            self._clear_state()  # không để lại trạng thái nửa cũ nửa mới
            QtWidgets.QMessageBox.critical(self, APP, tr("Không đọc được file:\n{e}", e=e))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if multi:
            self._offer_batch(*multi)

    # ======================================================== xuất hàng loạt
    def _offer_batch(self, base, sel):
        """Nhiều viền phôi hoặc có khung 'xuatbanve': hỏi có xuất không. Không -> về trạng thái ban đầu."""
        parts = sel.parts
        note = "\n".join(export_notes(base, sel))
        if base.export_marked:
            if not parts and not base.asm_inserts:
                self._clear_state()
                QtWidgets.QMessageBox.warning(self, APP, note)
                return
            q = note + "\n\n" + tr("Bạn có muốn xuất 3D không?")
        elif base.asm_inserts:
            q = tr("Bản vẽ có {n} linh kiện và 1 bộ lắp ghép ({k} block trong khung 'lapghep').\n"
                   "Bạn có muốn xuất hàng loạt 3D (gồm cả lắp ghép) không?", n=len(parts), k=len(base.asm_inserts))
        else:
            q = tr("Bản vẽ có {n} linh kiện (mỗi viền phôi là 1 linh kiện).\n"
                   "Bạn có muốn xuất hàng loạt 3D không?", n=len(parts))
        if self._ask(q):
            self._run_batch(base, parts, note)
        else:
            self._clear_state()
            self.statusBar().showMessage(tr("Đã huỷ. Xem lại bản vẽ rồi mở lại file."))

    def import_3d(self):
        """File STEP -> DXF chứa block 2D (mang liên kết tới file 3D)."""
        files, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, tr("Chọn file 3D"), str(self.settings.value("step_dir", "")), "STEP (*.step *.stp)")
        if not files:
            return
        folder = os.path.dirname(files[0])
        self.settings.setValue("step_dir", folder)
        from .orient_dialog import ask_orientations
        orients = ask_orientations(self, files)
        if orients is None:
            return
        stem = os.path.splitext(os.path.basename(files[0]))[0] if len(files) == 1 else "linhkien3d"
        out, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, tr("Lưu file block 2D"), os.path.join(folder, stem + "_khoi.dxf"), "DXF (*.dxf)")
        if not out:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        error = ""
        try:
            from ..core.step_part import make_block_dxf
            names = make_block_dxf(files, out, orients)
        except Exception as e:
            traceback.print_exc()
            error = str(e)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if error:
            QtWidgets.QMessageBox.warning(self, APP, tr("Lỗi nhập file 3D:\n{e}", e=tr(error)))
        else:
            QtWidgets.QMessageBox.information(self, APP, tr(
                "Đã tạo {n} block trong:\n{fn}\n\nMở file này trong CAD, chọn block, Ctrl+C rồi Ctrl+V vào khung "
                "'lapghep' của bản vẽ lắp ghép.", n=len(names), fn=out))

    def step_to_2d(self):
        """File STEP -> bản vẽ DXF gia công (layer PHOI / F / B / THR / VAT)."""
        files, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, tr("Chọn file 3D"), str(self.settings.value("step_dir", "")), "STEP (*.step *.stp)")
        if not files:
            return
        folder = os.path.dirname(files[0])
        self.settings.setValue("step_dir", folder)
        from .orient_dialog import ask_orientations
        orients = ask_orientations(self, files)
        if orients is None:
            return
        stem = os.path.splitext(os.path.basename(files[0]))[0] if len(files) == 1 else "linhkien3d"
        out, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, tr("Lưu bản vẽ 2D"), os.path.join(folder, stem + "_2d.dxf"), "DXF (*.dxf)")
        if not out:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        error = ""
        try:
            from ..core.step_drawing import step_to_drawing
            parts, layers = step_to_drawing(files, out, orients)
        except Exception as e:
            traceback.print_exc()
            error = str(e)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if error:
            QtWidgets.QMessageBox.warning(self, APP, tr("Lỗi nhập file 3D:\n{e}", e=tr(error)))
            return
        text = tr("Đã xuất {n} linh kiện vào:\n{fn}\n\nCác layer: {layers}", n=len(parts), fn=out,
                  layers=", ".join(n for n in layers if n != "TEN"))
        skipped = sum(p.skipped for p in parts)
        if skipped:
            text += "\n\n" + tr("⚠ Có {n} mặt cong hoặc nghiêng (không phải vát 45°) không thể hiện được trên "
                                 "bản vẽ. Hãy kiểm tra lại các vị trí đó.", n=skipped)
        QtWidgets.QMessageBox.information(self, APP, text)

    def quote_open(self):
        from .quote_dialog import QuoteDialog
        QuoteDialog(self, self.settings).exec()

    def batch_open(self):
        """Nút 'Xuất hàng loạt': chọn file DXF nhiều linh kiện và làm thẳng quy trình hàng loạt."""
        if self._busy():
            return
        d = self.settings.value("last_dir", "")
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Chọn file DXF nhiều linh kiện"), d, "DXF (*.dxf)")
        if not fn:
            return
        self.settings.setValue("last_dir", os.path.dirname(fn))
        self._clear_state()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            base = JigModel(fn)
            base.min_wall = self.sp_wall.value()
            base.min_floor = self.sp_floor.value()
            base.min_step_chamfer = self.sp_vat.value()
            base.analyze()
            sel = select_parts(base)
        except Exception as e:
            traceback.print_exc()
            QtWidgets.QMessageBox.critical(self, APP, tr("Không đọc được file:\n{e}", e=e))
            return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        note = "\n".join(export_notes(base, sel))
        if not sel.parts and not base.asm_inserts:
            QtWidgets.QMessageBox.warning(
                self, APP, note or tr("Không tìm thấy viền phôi nào (layer 'PHOI <dày>')."))
            return
        self._run_batch(base, sel.parts, note)

    def _wait(self, job):
        """Chạy luồng nền và chờ xong (giao diện vẫn phản hồi nhờ vòng lặp sự kiện cục bộ)."""
        loop = QtCore.QEventLoop()
        job.finished.connect(loop.quit)
        job.start()
        loop.exec()
        job.wait()

    def _progress(self, text, n):
        dlg = QtWidgets.QProgressDialog(text, None, 0, n, self)
        dlg.setWindowTitle(APP)
        dlg.setWindowModality(QtCore.Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setValue(0)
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
            QtWidgets.QMessageBox.critical(self, APP, tr("Lỗi xuất hàng loạt:\n{e}", e=e))
        finally:
            self._batch_busy = False
            self._clear_state()      # xong (hoặc huỷ) -> về trạng thái ban đầu
        if status:
            self.statusBar().showMessage(status)

    def _run_batch_inner(self, base, parts, note=""):
        n = len(parts)
        dlg = self._progress(tr("Đang dựng 3D từng linh kiện..."), n)
        job = BuildJob(base, parts)
        job.progress.connect(lambda i, name: (dlg.setValue(i), dlg.setLabelText(
            tr("Đang dựng 3D: {i}/{n}  {name}", i=i + 1, n=n, name=name))))
        self._wait(job)
        items = job.result
        asm = None
        if base.asm_inserts:
            dlg.setLabelText(tr("Đang dựng bộ lắp ghép..."))
            dlg.setRange(0, 0)
            aj = AsmJob(base)
            self._wait(aj)
            if aj.error:
                raise RuntimeError(aj.error)
            asm = aj.result
        dlg.setLabelText(tr("Đang vẽ hình xem trước..."))
        dlg.setRange(0, 0)
        QtWidgets.QApplication.processEvents()
        material = self.view3d.cb_mat.currentData()
        render_thumbs(items, material, self.view3d.cb_color.currentIndex() == 0)
        dlg.close()
        stem = os.path.splitext(os.path.basename(base.path))[0]

        title = os.path.basename(base.path)
        while True:
            box = BatchDialog(self, title, items, asm, stem + "_lapghep", note)
            if box.exec() != QtWidgets.QDialog.Accepted:
                return tr("Đã huỷ xuất hàng loạt. Sửa bản vẽ rồi làm lại từ đầu.")
            names = box.names()
            todo = [(b, nm) for b, nm in zip(items, names) if b.model is not None and not b.error]
            bad = sum(1 for b in items if b.error or b.model.errors) + (1 if asm is not None and asm.errors else 0)
            if bad and not self._ask(tr("Có {n} linh kiện còn lỗi (viền đỏ). Vẫn xuất? "
                                        "(các nét lỗi sẽ bị bỏ qua, linh kiện không dựng được sẽ bị bỏ)", n=bad)):
                continue
            mode = "exact"
            if any(b.model.layers_of("VTOOL") for b, _ in todo) and todo:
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
            asm_path = os.path.join(d, stem + "_lapghep.step") if (asm is not None and asm.parts) else ""
            exist = [j for j in jobs if os.path.exists(j[1])] + ([1] if asm_path and os.path.exists(asm_path) else [])
            if exist and not self._ask(tr("Có {n} file đã tồn tại trong thư mục. Ghi đè?", n=len(exist))):
                continue
            break

        total = len(jobs) + (1 if asm_path else 0)
        if not total:
            return tr("Không có gì để xuất.")
        dlg = self._progress(tr("Đang xuất STEP..."), total)
        job = ExportJob(jobs, mode, asm if asm_path else None, asm_path)
        job.progress.connect(lambda i, name: (dlg.setValue(i), dlg.setLabelText(
            tr("Đang xuất STEP: {i}/{n}  {name}", i=i + 1, n=total, name=name))))
        self._wait(job)
        dlg.close()
        msg = tr("Đã xuất {ok}/{n} file STEP vào:\n{d}", ok=len(job.ok), n=total, d=d)
        if asm_path and mode == "mesh":
            msg += "\n\n" + tr("File lắp ghép dùng cung tròn thật, không có phần vát V.")
        if job.fail:
            msg += "\n\n" + tr("Lỗi:") + "\n" + "\n".join(f"• {nm}: {tr(e)}" for nm, e in job.fail)
        (QtWidgets.QMessageBox.warning if job.fail else QtWidgets.QMessageBox.information)(self, APP, msg)
        return msg.splitlines()[0]

    # ============================================================ bảng layer
    def _fill_table(self):
        m = self.model
        self._filling = True
        t = self.table
        t.setRowCount(0)
        order = {k: i for i, k in enumerate(["PHOI", "THR", "F", "B", "DAO", "VAT", "VTOOL", "LASER", "IGNORE"])}
        order.update({k: len(order) for k in KIND_KEYS if k not in order})
        names = sorted(m.layers, key=lambda n: (order[m.rule(n).kind], m.rule(n).depth or 0, n))
        for n in names:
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
            cb = QtWidgets.QComboBox()
            for k in KIND_KEYS:
                cb.addItem(tr(KINDS[k]), k)
            cb.setProperty("layer", n)
            cb.currentIndexChanged.connect(self._kind_changed)
            t.setCellWidget(r, COL_KIND, cb)
            for c in (COL_VAL, COL_INFO, COL_N):
                x = QtWidgets.QTableWidgetItem()
                x.setFlags(QtCore.Qt.ItemIsEnabled | (QtCore.Qt.ItemIsEditable if c == COL_VAL else QtCore.Qt.NoItemFlags))
                t.setItem(r, c, x)
            self._update_row(r)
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
        cb.setCurrentIndex(KIND_KEYS.index(rule.kind))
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
        self.table.item(r, COL_N).setText(f"{info.count}")
        grey = rule.kind == "IGNORE"
        self.table.item(r, COL_NAME).setForeground(QtGui.QColor("#7d8590" if grey else "#e6edf3"))
        self._filling = was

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
            try:
                v = float(item.text().replace(",", "."))
            except ValueError:
                self._update_row(r_)
                return
            r = copy.deepcopy(self.model.rule(n))
            r.notes = []
            if r.kind in ("VAT", "DAO"):
                r.chamfer = v
            else:
                r.depth = v
            self.model.set_rule(n, r)
            self._after_edit(n)

    def _after_edit(self, layer):
        self.model.analyze()
        r = self._row_of(layer)
        if r >= 0:
            self._update_row(r)
        self._refresh()
        self.statusBar().showMessage(tr("Đã cập nhật layer '{n}'. Bấm XUẤT 3D để dựng lại.", n=layer))

    def _show_layers(self, mode):
        if not self.model:
            return
        for r in range(self.table.rowCount()):
            n = self.table.item(r, COL_ON).data(QtCore.Qt.UserRole)
            on = mode is None or self.model.rule(n).kind not in ("IGNORE",)
            self.table.item(r, COL_ON).setCheckState(QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)
        self.view2d.fit()

    def _spin(self, tb, label, tip, value):
        lb = QtWidgets.QLabel()
        self.tx.add(lb.setText, label)
        self.tx.add(lb.setToolTip, tip)
        tb.addWidget(lb)
        sp = QtWidgets.QDoubleSpinBox()
        sp.setDecimals(2)
        sp.setSingleStep(0.05)
        sp.setRange(0.0, 5.0)
        sp.setSuffix(" mm")
        sp.setValue(value)
        self.tx.add(sp.setToolTip, tip)
        tb.addWidget(sp)
        return sp

    def _wall_changed(self, _=None):
        self.settings.setValue("min_side", self.sp_wall.value())
        self.settings.setValue("min_floor", self.sp_floor.value())
        self.settings.setValue("min_step_chamfer", self.sp_vat.value())
        if self.model:
            self.model.min_wall = self.sp_wall.value()
            self.model.min_floor = self.sp_floor.value()
            self.model.min_step_chamfer = self.sp_vat.value()
            self.model.analyze()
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
        self.issues.blockSignals(True)
        self.issues.clear()
        ne = sum(i.level == "error" for i in m.issues)
        nw = sum(i.level == "warning" for i in m.issues)
        colors = {"error": "#ff6b6b", "warning": "#ffc145", "info": "#9fb3c8"}
        for iss in m.issues:
            it = QtWidgets.QListWidgetItem(f"{iss.icon}  {tr(iss.message)}")
            it.setForeground(QtGui.QColor(colors[iss.level]))
            self.issues.addItem(it)
        if not m.issues:
            it = QtWidgets.QListWidgetItem(tr("✔  Không phát hiện lỗi. Có thể XUẤT 3D."))
            it.setForeground(QtGui.QColor("#5ad17a"))
            self.issues.addItem(it)
        self.issues.blockSignals(False)
        self.lbl_issues.setText(tr("Kiểm tra bản vẽ:  {ne} lỗi,  {nw} cảnh báo", ne=ne, nw=nw))
        self.view3d.clear_marks()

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
        m = self.model
        if not m:
            return
        if confirm:
            self._pending_marks = False
        if m.plate is None:
            QtWidgets.QMessageBox.warning(self, APP, tr("Chưa có biên dạng phôi (layer 'PHOI <dày>')."))
            return
        if m.errors and confirm:
            if not self._ask(tr("Bản vẽ còn {n} lỗi (xem danh sách bên trái).\n"
                                "Vẫn dựng 3D? (các nét lỗi sẽ bị bỏ qua)", n=len(m.errors))):
                return
        if getattr(self, "_solid_job", None) is not None:
            return
        dlg = QtWidgets.QProgressDialog(tr("Đang dựng mô hình 3D..."), None, 0, 0, self)
        dlg.setWindowTitle(APP)
        dlg.setWindowModality(QtCore.Qt.WindowModal)
        dlg.setMinimumDuration(300)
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
            return
        (verts, tris, labels), laser = res
        colors = {n: aci_rgb(i.color) for n, i in m.layers.items()}
        self.solid = (verts, tris)
        self.tabs.setCurrentIndex(1)
        self.view3d.set_solid(m, verts, tris, labels, laser, colors)
        self.statusBar().showMessage(tr("Đã dựng 3D: {n} tam giác. Click lên mô hình để xem độ sâu.", n=len(tris)))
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
            "• Đầy đủ vát V: có đủ mọi chi tiết, kể cả vát V; mặt cong được chia thành nhiều mặt phẳng nhỏ, "
            "file lớn hơn.\n• Chính xác: cung tròn thật, đo được bán kính; KHÔNG có phần vát V."))
        b_full = box.addButton(tr("Đầy đủ vát V"), QtWidgets.QMessageBox.AcceptRole)
        b_exact = box.addButton(tr("Chính xác (không vát V)"), QtWidgets.QMessageBox.AcceptRole)
        box.addButton(tr("Huỷ"), QtWidgets.QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is b_full:
            return "mesh"
        return "exact" if box.clickedButton() is b_exact else None

    def export_step(self):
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
                v, t, _ = build_solid(self.model, coarse=0.05)
                name = os.path.splitext(os.path.basename(self.path))[0]
                nf = save_step_mesh(self.path, v, t, name)
                vol = mesh_volume(v, t)
                mb = os.path.getsize(self.path) / 1e6
                self.done.emit(True, tr("Đã lưu STEP (đầy đủ vát V): {p}\n{nf} mặt, {mb} MB, thể tích {v} cm³",
                                        p=self.path, nf=nf, mb=f"{mb:.1f}", v=f"{vol / 1000:.2f}"))
            except Exception as e:
                traceback.print_exc()
                self.done.emit(False, str(e))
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
            self.done.emit(False, str(e))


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
            self.done.emit(False, str(e))
