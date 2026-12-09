"""Cửa sổ chính."""
from __future__ import annotations

import copy
import os
import traceback

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.model import JigModel
from ..core.rules import KINDS, LayerRule, fmt
from ..core.solid import build_solid, laser_lines, save_stl
from .view2d import View2D
from .view3d import MATERIALS, View3D, aci_rgb

APP = "Jig 2D → 3D"
KIND_KEYS = list(KINDS)
COL_ON, COL_COLOR, COL_NAME, COL_KIND, COL_VAL, COL_INFO, COL_N = range(7)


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
        tb = self.addToolBar("Chính")
        tb.setMovable(False)
        tb.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        st = self.style()
        self.act_open = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_DialogOpenButton), "Mở DXF", self.open_dialog)
        self.act_open.setShortcut("Ctrl+O")
        self.act_reload = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_BrowserReload), "Tải lại", self.reload)
        self.act_reload.setShortcut("F5")
        tb.addSeparator()
        self.act_3d = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_MediaPlay), "XUẤT 3D", self.make_3d)
        self.act_3d.setShortcut("F6")
        f = self.act_3d.font()
        f.setBold(True)
        self.act_3d.setFont(f)
        self.act_step = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_DialogSaveButton), "Lưu STEP", self.export_step)
        self.act_step.setToolTip("Xuất khối đặc STEP (giữ cung tròn thật) để mở bằng SolidWorks, Inventor, NX, Creo...")
        self.act_stl = tb.addAction(st.standardIcon(QtWidgets.QStyle.SP_DialogSaveButton), "Lưu STL", self.export_stl)
        tb.addSeparator()
        tb.addWidget(QtWidgets.QLabel(" Thành tối thiểu: "))
        self.sp_wall = QtWidgets.QDoubleSpinBox()
        self.sp_wall.setDecimals(2)
        self.sp_wall.setSingleStep(0.05)
        self.sp_wall.setRange(0.0, 5.0)
        self.sp_wall.setSuffix(" mm")
        self.sp_wall.setValue(float(self.settings.value("min_wall", 0.6)))
        self.sp_wall.valueChanged.connect(self._wall_changed)
        tb.addWidget(self.sp_wall)
        for a in (self.act_reload, self.act_3d, self.act_stl, self.act_step):
            a.setEnabled(False)
        self._step_job = None

        # ---------------- bên trái
        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(6, 6, 6, 6)
        self.lbl_file = QtWidgets.QLabel("Chưa mở file")
        self.lbl_file.setWordWrap(True)
        self.lbl_file.setStyleSheet("font-weight:bold; padding:4px;")
        lv.addWidget(self.lbl_file)

        self.table = QtWidgets.QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Hiện", "Màu", "Layer", "Loại", "Giá trị", "Ý nghĩa", "Nét"])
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
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lv.addLayout(row)

        self.lbl_issues = QtWidgets.QLabel("Kiểm tra bản vẽ")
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
        self.tabs.addTab(self.view2d, "Bản vẽ 2D")
        self.tabs.addTab(self.view3d, "Mô hình 3D")
        self.view2d.mouse_at.connect(lambda x, y: self.lbl_xy.setText(f"X {x:.3f}   Y {y:.3f}"))
        self.view2d.picked.connect(self._picked)
        self.view3d.info.connect(lambda s: self.statusBar().showMessage(s))
        mat = self.settings.value("material", "")
        if mat in MATERIALS:
            self.view3d.cb_mat.setCurrentText(mat)
        self.view3d.cb_mat.currentTextChanged.connect(lambda t: self.settings.setValue("material", t))

        split = QtWidgets.QSplitter()
        split.addWidget(left)
        split.addWidget(self.tabs)
        split.setStretchFactor(1, 1)
        split.setSizes([520, 980])
        self.setCentralWidget(split)
        self.lbl_xy = QtWidgets.QLabel()
        self.statusBar().addPermanentWidget(self.lbl_xy)
        self.statusBar().showMessage("Mở file DXF để bắt đầu (Ctrl+O hoặc kéo thả).")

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
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Mở bản vẽ DXF", d, "DXF (*.dxf)")
        if fn:
            self.settings.setValue("last_dir", os.path.dirname(fn))
            self.open_file(fn)

    def reload(self):
        if self.model:
            ov = self.model.overrides
            self.open_file(self.model.path, overrides=ov)

    def open_file(self, fn, overrides=None):
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            m = JigModel(fn)
            m.min_wall = self.sp_wall.value()
            if overrides:
                m.overrides = {k: v for k, v in overrides.items() if k in m.layers}
            m.analyze()
            self.model = m
            self.solid = None
            self.view2d.load(m.doc)
            self.view3d.clear()
            self.tabs.setCurrentIndex(0)
            self._fill_table()
            self._refresh()
            for a in (self.act_reload, self.act_3d, self.act_step):
                a.setEnabled(True)
            self.act_stl.setEnabled(False)
            self.setWindowTitle(f"{APP} — {os.path.basename(fn)}")
        except Exception as e:
            traceback.print_exc()
            QtWidgets.QMessageBox.critical(self, APP, f"Không đọc được file:\n{e}")
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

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
                cb.addItem(KINDS[k], k)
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
        vi.setToolTip({"PHOI": "Chiều dày phôi", "F": "Độ sâu", "B": "Độ sâu",
                       "VAT": "Cạnh vát C", "DAO": "Vát đỉnh C",
                       "VTOOL": "Độ sâu mũi dao"}.get(rule.kind, ""))
        desc = rule.describe() + ("   (đã sửa tay)" if n in m.overrides else "")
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
        self.statusBar().showMessage(f"Đã cập nhật layer '{layer}'. Bấm XUẤT 3D để dựng lại.")

    def _show_layers(self, mode):
        if not self.model:
            return
        for r in range(self.table.rowCount()):
            n = self.table.item(r, COL_ON).data(QtCore.Qt.UserRole)
            on = mode is None or self.model.rule(n).kind not in ("IGNORE",)
            self.table.item(r, COL_ON).setCheckState(QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)
        self.view2d.fit()

    def _wall_changed(self, v):
        self.settings.setValue("min_wall", v)
        if self.model:
            self.model.min_wall = v
            self.model.analyze()
            self._refresh()

    # ============================================================== lỗi
    def _refresh(self):
        m = self.model
        self._spot = (-1, 0)
        if m.plate is not None:
            x0, y0, x1, y1 = m.plate.bounds
            size = f"Phôi {x1 - x0:g} × {y1 - y0:g} × {fmt(m.thickness)} mm"
        else:
            size = "Chưa có phôi"
        self.lbl_file.setText(f"{os.path.basename(m.path)}\n{size}")
        self.issues.blockSignals(True)
        self.issues.clear()
        ne = sum(i.level == "error" for i in m.issues)
        nw = sum(i.level == "warning" for i in m.issues)
        colors = {"error": "#ff6b6b", "warning": "#ffc145", "info": "#9fb3c8"}
        for iss in m.issues:
            it = QtWidgets.QListWidgetItem(f"{iss.icon}  {iss.message}")
            it.setForeground(QtGui.QColor(colors[iss.level]))
            self.issues.addItem(it)
        if not m.issues:
            it = QtWidgets.QListWidgetItem("✔  Không phát hiện lỗi. Có thể XUẤT 3D.")
            it.setForeground(QtGui.QColor("#5ad17a"))
            self.issues.addItem(it)
        self.issues.blockSignals(False)
        self.lbl_issues.setText(f"Kiểm tra bản vẽ:  {ne} lỗi,  {nw} cảnh báo")
        self.view2d.add_marks(m.issues)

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
        self.tabs.setCurrentIndex(0)
        n = self.view2d.focus_issue(iss, idx)
        self._spot = (row, idx % n if n else 0)
        if n > 1:
            self.statusBar().showMessage(f"Vị trí {self._spot[1] + 1}/{n} (mũi tên đỏ đậm). "
                                         "Bấm lại vào dòng cảnh báo để sang vị trí tiếp theo.")
        if iss.layer:
            r = self._row_of(iss.layer)
            if r >= 0:
                self.table.selectRow(r)

    def _picked(self, e):
        try:
            lay = e.dxf.layer
            rule = self.model.rule(lay) if self.model and lay in self.model.layers else None
            closed = ""
            if e.dxftype() in ("LWPOLYLINE", "POLYLINE"):
                c = getattr(e, "closed", False) or getattr(e, "is_closed", False)
                closed = " — kín" if c else " — HỞ"
            self.statusBar().showMessage(f"{e.dxftype()}  |  layer '{lay}'{closed}"
                                         + (f"  |  {rule.describe()}" if rule else ""))
            r = self._row_of(lay)
            if r >= 0:
                self.table.selectRow(r)
        except Exception:
            pass

    # ================================================================ 3D
    def make_3d(self):
        m = self.model
        if not m:
            return
        if m.plate is None:
            QtWidgets.QMessageBox.warning(self, APP, "Chưa có biên dạng phôi (layer 'PHOI <dày>').")
            return
        if m.errors:
            r = QtWidgets.QMessageBox.question(
                self, APP, f"Bản vẽ còn {len(m.errors)} lỗi (xem danh sách bên trái).\n"
                           "Vẫn dựng 3D? (các nét lỗi sẽ bị bỏ qua)")
            if r != QtWidgets.QMessageBox.Yes:
                return
        if getattr(self, "_solid_job", None) is not None:
            return
        dlg = QtWidgets.QProgressDialog("Đang dựng mô hình 3D...", None, 0, 0, self)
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
        if not ok:
            QtWidgets.QMessageBox.critical(self, APP, f"Lỗi dựng 3D:\n{res}")
            return
        (verts, tris, labels), laser = res
        colors = {n: aci_rgb(i.color) for n, i in m.layers.items()}
        self.solid = (verts, tris)
        self.tabs.setCurrentIndex(1)
        self.view3d.set_solid(m, verts, tris, labels, laser, colors)
        self.act_stl.setEnabled(True)
        self.statusBar().showMessage(f"Đã dựng 3D: {len(tris)} tam giác. Click lên mô hình để xem độ sâu.")

    def export_stl(self):
        if not self.solid:
            return
        base = os.path.splitext(self.model.path)[0] + ".stl"
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Lưu STL", base, "STL (*.stl)")
        if fn:
            save_stl(fn, *self.solid)
            self.statusBar().showMessage(f"Đã lưu: {fn}")

    def export_step(self):
        m = self.model
        if not m or m.plate is None or self._step_job is not None:
            return
        if m.errors:
            r = QtWidgets.QMessageBox.question(
                self, APP, f"Bản vẽ còn {len(m.errors)} lỗi. Vẫn xuất STEP? (các nét lỗi sẽ bị bỏ qua)")
            if r != QtWidgets.QMessageBox.Yes:
                return
        mode = "exact"
        if m.layers_of("VTOOL"):
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle(APP)
            box.setIcon(QtWidgets.QMessageBox.Question)
            box.setText("Bản vẽ có đường dao vát V. Chọn kiểu file STEP:")
            box.setInformativeText(
                "• Đầy đủ vát V: có đủ mọi chi tiết, kể cả vát V; mặt cong được chia thành nhiều mặt phẳng nhỏ, "
                "file lớn hơn.\n"
                "• Chính xác: cung tròn thật, đo được bán kính; KHÔNG có phần vát V.")
            b_full = box.addButton("Đầy đủ vát V", QtWidgets.QMessageBox.AcceptRole)
            b_exact = box.addButton("Chính xác (không vát V)", QtWidgets.QMessageBox.AcceptRole)
            box.addButton("Huỷ", QtWidgets.QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is b_full:
                mode = "mesh"
            elif box.clickedButton() is not b_exact:
                return
        base = os.path.splitext(m.path)[0] + ".step"
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Lưu STEP", base, "STEP (*.step *.stp)")
        if not fn:
            return
        dlg = QtWidgets.QProgressDialog("Đang dựng khối STEP (vài giây đến vài chục giây)...", None, 0, 0, self)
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
            QtWidgets.QMessageBox.critical(self, APP, f"Lỗi xuất STEP:\n{msg}")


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
                p = v[t]
                vol = abs((p[:, 0] * __import__("numpy").cross(p[:, 1], p[:, 2])).sum()) / 6
                mb = os.path.getsize(self.path) / 1e6
                self.done.emit(True, f"Đã lưu STEP (đầy đủ vát V): {self.path}\n"
                                     f"{nf} mặt, {mb:.1f} MB, thể tích {vol / 1000:.2f} cm³")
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
            extra = ("\n" + "\n".join(notes)) if notes else ""
            self.done.emit(True, f"Đã lưu STEP: {self.path}\nThể tích: {vol / 1000:.2f} cm³{extra}")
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
