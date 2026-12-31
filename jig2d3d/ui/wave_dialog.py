"""Cửa sổ "Mô phỏng hàn sóng": đọc STEP bộ jig, người dùng chỉ jig / PCB / cửa hàn (`wave_pick`), tô màu khả năng lên thiếc trên hình 3D, chạy CFD từng cửa hàn."""
from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import wave_cfd as cfd
from ..core import wave_geo as geo
from ..core import wave_step
from ..core.safe_file import why
from ..i18n import tr
from . import busy
from .nav3d import set_view
from .viewbar import make_view_bar
from .wave_pick import WavePicker
from .widgets import NoWheelCombo

LOG = logging.getLogger("jig2d3d")
APP = "Jig 2D → 3D"
COLORS = {1: "#e5484d", 2: "#f5b700", 3: "#2fa84f"}              # đỏ, vàng, xanh
STATUS = {geo.GOOD: ("Đạt", COLORS[3]), geo.WARN: ("Cần xem", COLORS[2]), geo.BAD: ("Nguy cơ", COLORS[1])}
JIG_COLOR, PICK_COLOR = "#b9a27a", "#3b82f6"
MAX_GAP = 5.0               # mm – "PCB" cách gờ đỡ xa hơn thì chắc là bấm nhầm linh kiện khác
HEAD = ("Cửa hàn", "Diện tích", "Đánh giá", "Chắc lên thiếc", "Chân", "Mô phỏng")


def cells_mesh(jig, state, z):
    """Các ô cùng trạng thái -> lưới phẳng ở cao độ z; ô liền nhau trên 1 hàng gộp thành 1 hình chữ nhật."""
    import pyvista as pv
    pts, colors = [], []
    for j in np.nonzero(state.any(axis=1))[0]:
        row = state[j]
        cut = np.nonzero(np.diff(np.concatenate([[0], row, [0]])))[0]
        for a, b in zip(cut, cut[1:]):
            if row[a]:
                xa, xb = jig.x0 + a * geo.GRID, jig.x0 + b * geo.GRID
                ya = jig.y0 + j * geo.GRID
                pts += [(xa, ya, z), (xb, ya, z), (xb, ya + geo.GRID, z), (xa, ya + geo.GRID, z)]
                colors.append(QtGui.QColor(COLORS[int(row[a])]).getRgb()[:3])
    n = len(colors)
    faces = np.hstack([np.full((n, 1), 4), np.arange(4 * n).reshape(n, 4)]).ravel()
    m = pv.PolyData(np.array(pts, float), faces)
    m.cell_data["mau"] = np.array(colors, np.uint8)
    return m


class WaveWindow(QtWidgets.QWidget):
    closed = QtCore.Signal()

    def __init__(self, parent, settings):
        super().__init__(parent, QtCore.Qt.Window)
        self.settings = settings
        self.jig = None
        self.scene = None                   # cả bộ jig đọc từ file (wave_step.Scene)
        self.name = ""
        self.results: dict[str, object] = {}
        self.run = None
        self.run_window = None
        self.folder = None
        self.setWindowTitle(tr("Mô phỏng hàn sóng"))
        self.resize(1240, 780)
        self._build()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------ giao diện
    def _build(self):
        from .asm_panel import make_plotter
        side = QtWidgets.QWidget()
        side.setFixedWidth(430)
        lay = QtWidgets.QVBoxLayout(side)
        self.b_open = QtWidgets.QPushButton(tr("Chọn file STEP bộ jig (có PCB)..."))
        self.b_open.setToolTip(tr("File 3D cả bộ: jig và PCB đã lắp đúng vị trí, đáy jig ở phía dưới (Z nhỏ)."))
        self.b_open.clicked.connect(self.pick_file)
        self.b_again = QtWidgets.QPushButton(tr("Chọn lại jig / PCB / cửa hàn"))
        self.b_again.setEnabled(False)
        self.b_again.clicked.connect(self.pick_again)
        self.lbl_file = QtWidgets.QLabel(tr("Mở file 3D cả bộ, sau đó bấm chọn jig, chọn PCB và khoanh chỗ có cửa hàn."))
        self.lbl_file.setWordWrap(True)
        for w in (self.b_open, self.b_again, self.lbl_file):
            lay.addWidget(w)

        form = QtWidgets.QFormLayout()
        self.sp_level = self._spin(0.5, 30, 4.8, " mm", 1)
        self.sp_level.setToolTip(tr("Mức thiếc tính từ đáy jig. Mặc định = mặt dưới PCB + 2/3 chiều dày PCB 1.6 mm."))
        self.sp_speed = self._spin(0.3, 3.0, 1.2, tr(" m/phút"), 2)
        self.sp_speed.setToolTip(tr("Chỉ dùng cho mô phỏng dòng thiếc. Thường dùng 0.8 – 1.5 m/phút."))
        self.cb_dir = NoWheelCombo()
        self.cb_dir.addItems(list(cfd.DIRECTIONS))
        self.cb_dir.setToolTip(tr("Hướng jig chạy qua sóng theo trục của file STEP. Chỉ dùng cho mô phỏng dòng thiếc."))
        form.addRow(tr("Độ ngập (từ đáy jig)"), self.sp_level)
        form.addRow(tr("Tốc độ băng tải"), self.sp_speed)
        form.addRow(tr("Hướng jig chạy"), self.cb_dir)
        lay.addLayout(form)
        self.sp_level.valueChanged.connect(lambda *_: self.recheck())
        self.cb_dir.currentTextChanged.connect(lambda *_: self.redraw(False))

        self.table = QtWidgets.QTableWidget(0, len(HEAD))
        self.table.setHorizontalHeaderLabels([tr(h) for h in HEAD])
        self.table.horizontalHeaderItem(3).setToolTip(tr("Phần dải 3 mm sát thành cửa mà thiếc vẫn tới được cả khi sóng thấp hơn 0.5 mm và vách jig đẩy thiếc mạnh hơn."))
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._selected)
        lay.addWidget(self.table, 1)
        self.lbl_why = QtWidgets.QLabel()                  # vì sao cửa đang chọn bị hạ mức
        self.lbl_why.setWordWrap(True)
        lay.addWidget(self.lbl_why)

        self.ck_vent = QtWidgets.QCheckBox(tr("PCB có lỗ thoát khí trong cửa hàn"))
        self.ck_vent.setChecked(True)
        self.ck_vent.setToolTip(tr("Lỗ chân linh kiện cho khí thoát lên. Bỏ tích = PCB kín, khí bị nhốt trong cửa (trường hợp xấu nhất)."))
        self.ck_vent.toggled.connect(lambda *_: self.recheck())
        lay.addWidget(self.ck_vent)
        row = QtWidgets.QHBoxLayout()
        self.b_run = QtWidgets.QPushButton(tr("Mô phỏng dòng thiếc cửa đang chọn"))
        self.b_run.setEnabled(False)
        self.b_run.clicked.connect(self.start_cfd)
        self.b_stop = QtWidgets.QPushButton(tr("Dừng"))
        self.b_stop.setEnabled(False)
        self.b_stop.clicked.connect(self.stop_cfd)
        row.addWidget(self.b_run, 1)
        row.addWidget(self.b_stop)
        lay.addLayout(row)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        lay.addWidget(self.bar)
        self.lbl_info = QtWidgets.QLabel()
        self.lbl_info.setWordWrap(True)
        lay.addWidget(self.lbl_info)
        legend = QtWidgets.QLabel("  ".join(f'<span style="color:{COLORS[k]}">■</span> {tr(t)}' for k, t in (
            (3, "chắc lên thiếc"), (2, "chưa chắc"), (1, "thiếc không tới"))))
        lay.addWidget(legend)
        note = QtWidgets.QLabel(tr("Kết quả để tham khảo, chưa đối chiếu với jig hàn thật. Không dùng thay cho hàn thử."))
        note.setWordWrap(True)
        note.setObjectName("muted")
        lay.addWidget(note)

        self.view_box = QtWidgets.QWidget()
        box = QtWidgets.QVBoxLayout(self.view_box)
        box.setContentsMargins(0, 0, 0, 0)
        self.center = np.zeros(3)
        self.plotter, self.nav = make_plotter(self.view_box, lambda: self.center)
        self.cb_show = NoWheelCombo()
        self.cb_show.addItem(tr("Hiện kết quả đánh giá ngay"), "quick")
        self.cb_show.addItem(tr("Hiện kết quả mô phỏng dòng thiếc (cửa đã chạy)"), "cfd")
        self.cb_show.currentIndexChanged.connect(lambda *_: self.redraw(False))
        top = QtWidgets.QHBoxLayout()
        top.addWidget(make_view_bar(self.plotter), 1)
        top.addWidget(self.cb_show)
        box.addLayout(top)
        self.picker = WavePicker(self.view_box, self.plotter)
        self.picker.done.connect(self.picked)
        self.picker.cancelled.connect(self._pick_cancelled)
        box.addWidget(self.picker)
        box.addWidget(self.plotter.interactor, 1)
        main = QtWidgets.QHBoxLayout(self)
        main.addWidget(side)
        main.addWidget(self.view_box, 1)

    def _spin(self, lo, hi, val, suffix, dec):
        s = QtWidgets.QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(dec)
        s.setSingleStep(0.1)
        s.setValue(val)
        s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        return s

    def _error(self, e):
        LOG.error("Mô phỏng hàn sóng: %s", e, exc_info=e if isinstance(e, BaseException) else None)
        QtWidgets.QMessageBox.warning(self, APP, tr(why(e)) if isinstance(e, BaseException) else e)

    def _ask_file(self, title):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, title, str(self.settings.value("step_dir", "")),
                                                        "STEP (*.step *.stp)")
        if path:
            self.settings.setValue("step_dir", os.path.dirname(path))
        return path

    # ------------------------------------------------------------------ nạp file
    def pick_file(self):
        path = self._ask_file(tr("Chọn file STEP bộ jig"))
        if path:
            self.load_file(path)

    def load_file(self, path):
        try:
            scene = busy.run(self, tr("Đang đọc file 3D..."), lambda: wave_step.load(path))
        except Exception as e:
            self._error(e)
            return
        self.scene, self.name = scene, os.path.basename(path)
        self.jig, self.results = None, {}
        self.table.setRowCount(0)
        self.lbl_why.clear()
        self.lbl_info.clear()
        self.lbl_file.setText(tr("{n}: {k} linh kiện.", n=self.name, k=len(scene.parts)))
        self._start_pick(False)

    def pick_again(self):
        self._start_pick(True)

    def _start_pick(self, again):
        pts = np.array([f(v) for p in self.scene.parts for v, _ in p.solids for f in (lambda v: v.min(axis=0), lambda v: v.max(axis=0))])
        self.center = (pts.min(axis=0) + pts.max(axis=0)) / 2
        self._lock(True)
        self.b_stop.setEnabled(False)
        self.b_open.setEnabled(True)
        self.cb_show.setEnabled(False)
        with busy.notice(self, tr("Đang vẽ hình 3D...")):
            self.picker.start(self.scene, again)

    def _end_pick(self):
        self._lock(False)
        self.cb_show.setEnabled(True)
        self.b_run.setEnabled(self.jig is not None)

    def _pick_cancelled(self):
        self._end_pick()
        if self.jig is not None:
            self._center_jig()
            self.redraw(True)
        else:
            self.plotter.clear_actors()
            self.plotter.render()

    def picked(self):
        """Người dùng đã chỉ xong jig, PCB và khoanh cửa hàn."""
        p, scene = self.picker, self.scene

        def work():
            jig = geo.jig_from_mesh(*scene.plate(p.jig), p.zones)
            return jig, geo.seat_pcb(jig, [s for i in sorted(p.pcb) for s in scene.parts[i].solids]) if p.pcb else None
        try:
            jig, gap = busy.run(self, tr("Đang tìm cửa hàn và chân linh kiện..."), work)
        except Exception as e:
            self._error(e)                              # còn ở bước khoanh: người dùng sửa rồi bấm lại
            return
        if gap is not None and abs(gap) > MAX_GAP:
            self._error(tr("PCB đã chọn nằm cách gờ đỡ của jig {g} mm: có thể bấm nhầm linh kiện. Quay lại bước trước để chọn lại.",
                           g=f"{gap:.1f}"))
            return
        p.stop()
        self._end_pick()
        self.set_jig(jig, gap)

    def set_jig(self, jig, gap=None):
        """gap: khe giữa mặt dưới PCB và gờ đỡ; None = không có PCB."""
        self.jig, self.results = jig, {}
        k, n = len(jig.windows), sum(len(w.pins) for w in jig.windows)
        text = (tr("{n}: {k} cửa hàn. Không có PCB: đánh giá theo mặt PCB phẳng.", n=self.name, k=k) if gap is None else
                tr("{n}: {k} cửa hàn, {c} chân linh kiện nằm trong cửa.", n=self.name, k=k, c=n))
        if jig.pcb_fit and min(jig.pcb_fit) < 0.9:
            text += " " + tr("Có hốc trống không vừa PCB đã chọn nên không có chân linh kiện.")
        elif jig.pcb_fit:
            text += " " + tr("Hốc trống được tính như có cùng PCB.")
        if gap is not None and abs(gap) > 0.3:
            text += " " + tr("Lưu ý: trong file, mặt dưới PCB lệch gờ đỡ của jig {g} mm; phần mềm tính theo gờ đỡ.", g=f"{gap:.1f}")
        self.lbl_file.setText(text)
        self.b_run.setEnabled(True)
        self.sp_level.blockSignals(True)
        self.sp_level.setValue(geo.default_level(jig))
        self.sp_level.blockSignals(False)
        self._center_jig()
        self.recheck(True)

    def _center_jig(self):
        self.center = (self.jig.verts.min(axis=0) + self.jig.verts.max(axis=0)) / 2

    # ------------------------------------------------------------------ kết quả
    def recheck(self, reset=False):
        if self.jig is None or self.picker.active:
            return
        level, vent = self.sp_level.value(), self.ck_vent.isChecked()
        busy.run(self, tr("Đang tính..."), lambda: geo.check(self.jig, level, vent))
        self.fill_table()
        self.redraw(reset)

    def fill_table(self):
        old = self.table.currentRow()
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.jig.windows))
        for r, w in enumerate(self.jig.windows):
            text, color = STATUS[w.status]
            ok = sum(p.status == geo.GOOD for p in w.pins)
            res = self.results.get(w.name)
            cells = (w.name, f"{w.area:.0f} mm²", tr(text), f"{w.touch:.0%}", f"{ok}/{len(w.pins)}" if w.pins else "–",
                     f"{res.touch[-1]:.0%}" if res else "–")
            for c, t in enumerate(cells):
                it = QtWidgets.QTableWidgetItem(t)
                it.setTextAlignment(QtCore.Qt.AlignCenter)
                if c == 2:
                    it.setForeground(QtGui.QColor(color))
                self.table.setItem(r, c, it)
        self.table.blockSignals(False)
        self.table.selectRow(old if 0 <= old < len(self.jig.windows) else 0)
        self._show_why()

    def current(self):
        r = self.table.currentRow()
        return self.jig.windows[r] if self.jig is not None and 0 <= r < len(self.jig.windows) else None

    def _show_why(self):
        w = self.current()
        if w is None:
            return
        text = tr("{w}: rộng {a} mm, sâu {b} mm tới PCB.", w=w.name, a=f"{w.width:.1f}", b=f"{w.seat:.1f}")
        self.lbl_why.setText(" ".join([text] + [tr(t) for t in w.why or [geo.EASY]]))

    def _selected(self):
        self._show_why()
        self.redraw(False)

    def redraw(self, reset=False):
        if self.jig is None or self.picker.active:
            return
        import pyvista as pv
        from .asm_panel import poly_and_edges
        pl, jig = self.plotter, self.jig
        cam = None if reset else pl.camera_position
        pl.clear_actors()
        mesh, edges = poly_and_edges(jig.verts, jig.tris)
        pl.add_mesh(mesh, color=JIG_COLOR, render=False, reset_camera=False)
        if edges.n_points:
            pl.add_mesh(edges, color="#4a3f2b", line_width=1, render=False, reset_camera=False)
        show_cfd = self.cb_show.currentData() == "cfd"
        for w in jig.windows:
            res = self.results.get(w.name) if show_cfd else None
            state = res.on_grid(jig, w) if res else w.state
            pl.add_mesh(cells_mesh(jig, state, w.seat), scalars="mau", rgb=True, lighting=False, render=False,
                        opacity=0.35 if show_cfd and not res else 1.0, reset_camera=False)
            for p in w.pins:
                pl.add_mesh(pv.Cylinder(center=(p.x, p.y, (p.tip + w.seat) / 2), direction=(0, 0, 1),
                                        radius=max(0.4, float(np.sqrt(p.mask.sum() * geo.GRID ** 2 / np.pi))),
                                        height=w.seat - p.tip),
                            color=STATUS[p.status][1], render=False, reset_camera=False)
        w = self.current()
        if w is not None:
            x0, y0, x1, y1 = w.box
            z = -0.3
            pl.add_mesh(pv.lines_from_points(np.array([(x0 - 2, y0 - 2, z), (x1 + 2, y0 - 2, z), (x1 + 2, y1 + 2, z),
                                                       (x0 - 2, y1 + 2, z), (x0 - 2, y0 - 2, z)])),
                        color=PICK_COLOR, line_width=4, render=False, reset_camera=False)
        lo, hi = jig.verts.min(axis=0), jig.verts.max(axis=0)
        d = {"+X": (1, 0, 0), "-X": (-1, 0, 0), "+Y": (0, 1, 0), "-Y": (0, -1, 0)}[self.cb_dir.currentText()]
        side = np.array((0, -1, 0) if d[0] else (-1, 0, 0))
        half = (hi - lo) / 2
        start = (lo + hi) / 2 + side * (np.abs(side) @ half + 15) - np.array(d) * 30
        pl.add_mesh(pv.Arrow(start=start, direction=d, scale=60, tip_length=0.3, tip_radius=0.08, shaft_radius=0.03), color="#e5484d",
                    render=False, reset_camera=False)
        if reset or cam is None:
            set_view(pl, "BOTTOM")
        else:
            pl.camera_position = cam
        pl.render()

    # ------------------------------------------------------------------ CFD
    def setup(self):
        cores = max(1, min(6, (os.cpu_count() or 2) // 2))
        return cfd.Setup(self.sp_level.value(), self.sp_speed.value(), self.cb_dir.currentText(),
                         self.ck_vent.isChecked(), cores)

    def start_cfd(self):
        w = self.current()
        if w is None or self.run is not None:
            return
        if not busy.run(self, tr("Đang kiểm tra OpenFOAM..."), cfd.solver_ready):
            self._error(tr("Chưa cài OpenFOAM. Đóng phần mềm, chạy file cai_openfoam.bat trong thư mục phần mềm rồi mở lại.")
                        if sys.platform == "win32" else tr("Chưa cài OpenFOAM (không tìm thấy lệnh interFoam)."))
            return
        setup = self.setup()
        try:
            self._clean()
            self.folder = tempfile.mkdtemp(prefix="songthiec_")

            def begin():
                case = cfd.plan(self.jig, w, setup)
                return cfd.Run(case, setup, os.path.join(self.folder, "case"))
            self.run = busy.run(self, tr("Đang tạo lưới mô phỏng..."), begin)
        except Exception as e:
            self._error(e)
            return
        self.run_window = w.name
        self.clock = QtCore.QElapsedTimer()
        self.clock.start()
        c = self.run.case
        self.est = tr("{w}: lưới {c} mm, {n} ô, ước tính {m} phút.", w=w.name, c=f"{c.cell:g}", n=c.cells,
                      m=max(1, round(c.seconds(setup.cores) / 60)))
        self.lbl_info.setText(self.est)
        self._lock(True)
        self.timer.start()

    def _lock(self, on):
        for b in (self.b_open, self.b_again, self.b_run, self.sp_level, self.sp_speed, self.cb_dir, self.ck_vent):
            b.setEnabled(not on)
        self.b_stop.setEnabled(on)

    def _tick(self):
        if self.run is None:
            return
        p = self.run.progress()
        self.bar.setValue(round(p * 100))
        if p > 0.03:
            self.lbl_info.setText(self.est + " " + tr("Còn khoảng {m} phút.",
                                                      m=max(1, round(self.clock.elapsed() / 60000 * (1 - p) / p))))
        if self.run.running():
            return
        run, self.run = self.run, None
        self.timer.stop()
        self._lock(False)
        try:
            res = run.result()
        except Exception as e:
            self.bar.setValue(0)
            self.lbl_info.clear()
            LOG.error("CFD lỗi: %s", run.error())
            self._error(tr("Mô phỏng không chạy xong: {e}", e=(run.error() or tr(str(e)))[:400]))
            return
        self.bar.setValue(100)
        self.show_result(res)
        self._clean()

    def show_result(self, res):
        self.results[self.run_window] = res
        self.lbl_info.setText(tr("{w}: mô phỏng xong. Thiếc chạm {t}% dải PCB 3 mm sát thành, lấp đầy {f}% cửa hàn.", w=self.run_window,
                                 t=round(res.touch[-1] * 100), f=round(res.fill[-1] * 100)))
        self.fill_table()
        i = self.cb_show.findData("cfd")
        if self.cb_show.currentIndex() == i:
            self.redraw(False)
        else:
            self.cb_show.setCurrentIndex(i)

    def stop_cfd(self):
        if self.run is None:
            return
        run, self.run = self.run, None
        self.timer.stop()
        busy.run(self, tr("Đang dừng mô phỏng..."), run.stop)
        self._lock(False)
        self.bar.setValue(0)
        self.lbl_info.setText(tr("Đã dừng mô phỏng."))
        self._clean()

    def _clean(self):
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = None

    def closeEvent(self, ev):
        if self.run is not None:
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, APP, tr("Mô phỏng đang chạy. Dừng và đóng cửa sổ?"),
                                        parent=self)
            yes = box.addButton(tr("Có"), QtWidgets.QMessageBox.YesRole)
            box.addButton(tr("Không"), QtWidgets.QMessageBox.NoRole)
            box.exec()
            if box.clickedButton() is not yes:
                ev.ignore()
                return
            self.stop_cfd()
        self._clean()
        try:
            self.plotter.close()
        except Exception:
            pass
        super().closeEvent(ev)
        self.closed.emit()
