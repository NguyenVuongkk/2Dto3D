"""Phần mềm riêng 'Hình chiếu ghép': STEP -> DXF 3 hình chiếu -> dựng lại 3D để đối chiếu."""
from __future__ import annotations

import logging
import os
import sys

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import views
from ..core.step import save_step
from ..core.step_part import _mesh, orientation_code
from .theme import apply_theme
from .view2d import View2D

APP = "Hình chiếu ghép (thử nghiệm)"
LOG = logging.getLogger("jig2d3d.hinhchieu")

RULES = """<b>Quy tắc bố trí hình chiếu</b>
<pre>
  [Mã@TREN]
  nhìn từ trên

  [Mã@DUNG]        [Mã@CANH]
  nhìn từ trước    nhìn từ bên phải
</pre>
<ul>
<li>Chữ <b>Mã@DUNG / Mã@TREN / Mã@CANH</b> ghi ngay dưới viền của hình. Cần ít nhất 2 hình.</li>
<li>Mỗi hình: viền <b>PHOI &lt;dày&gt;</b> (dày = bề sâu theo hướng nhìn), <b>F</b> phay từ mặt đang nhìn,
<b>B</b> phay từ mặt sau, <b>THR</b> lỗ thủng, <b>VAT</b> vát.</li>
<li>Kích thước chung phải khớp: DUNG–TREN cùng bề ngang X; DUNG–CANH cùng chiều cao Z; TREN–CANH: dọc của
TREN bằng ngang của CANH (Y).</li>
<li>Khối 3D = <b>phần chung</b> của các khối đùn từ từng hình. Lỗ / hốc chỉ cần vẽ ở hình nhìn thẳng vào nó.</li>
<li>Góc trái-dưới của mỗi viền là gốc: dời hình trên bản vẽ không làm đổi khối.</li>
</ul>
<p>Không làm được: lỗ xiên, mặt cong tự do, hốc kín bên trong.</p>"""


class Window(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP)
        self.resize(1200, 760)
        self.settings = QtCore.QSettings("jig2d3d", "hinhchieu")
        self.solids: list = []          # [(mã, khối gốc)] của file STEP đang mở, để đối chiếu
        self.parts: list = []           # khối dựng lại
        self.dxf = ""

        side = QtWidgets.QVBoxLayout()
        self.buttons = {}
        for key, text, slot in (("open", "1. Mở STEP → xuất DXF 3 hình chiếu", self.export),
                                ("check", "2. Dựng lại 3D từ DXF (đối chiếu)", self.check),
                                ("cad", "Mở DXF đang xem bằng CAD", self.open_cad),
                                ("reload", "Dựng lại DXF đang xem (sau khi sửa)", self.reload),
                                ("save", "Lưu STEP khối dựng lại", self.save),
                                ("sample", "Tạo STEP mẫu ke chữ L…", self.sample)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(slot)
            side.addWidget(b)
            self.buttons[key] = b
        rules = QtWidgets.QTextBrowser()
        rules.setHtml(RULES)
        side.addWidget(rules, 3)
        self.log = QtWidgets.QPlainTextEdit(readOnly=True)
        side.addWidget(self.log, 2)
        left = QtWidgets.QWidget()
        left.setLayout(side)
        left.setFixedWidth(390)

        self.tabs = QtWidgets.QTabWidget()
        self.view2d = View2D()
        self.tabs.addTab(self.view2d, "Bản vẽ 2D")
        from pyvistaqt import QtInteractor
        self.plotter = QtInteractor(self)
        self.plotter.set_background("#f4f5f7")
        self.tabs.addTab(self.plotter.interactor, "Khối 3D dựng lại")

        central = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(central)
        row.addWidget(left)
        row.addWidget(self.tabs, 1)
        self.setCentralWidget(central)
        self._enable()

    def closeEvent(self, ev):
        self.plotter.close()
        super().closeEvent(ev)

    def _enable(self):
        for key in ("cad", "reload"):
            self.buttons[key].setEnabled(bool(self.dxf))
        self.buttons["save"].setEnabled(bool(self.parts))

    def say(self, text: str):
        self.log.appendPlainText(text)

    def run(self, what: str, fn):
        """Chạy 1 việc nặng, lỗi thì báo hộp thoại."""
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        self.say(what + "…")
        QtWidgets.QApplication.processEvents()
        try:
            fn()
            error = None
        except Exception as e:
            LOG.exception(what)
            error = str(e)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
            self._enable()
        if error:
            self.say("LỖI: " + error)
            QtWidgets.QMessageBox.warning(self, APP, error)

    def _folder(self) -> str:
        return str(self.settings.value("folder", ""))

    def _remember(self, path: str):
        self.settings.setValue("folder", os.path.dirname(path))

    # ------------------------------------------------------------ 3D -> 2D
    def export(self):
        files, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "Chọn file 3D", self._folder(),
                                                          "STEP (*.step *.stp)")
        if not files:
            return
        self._remember(files[0])
        keep = QtWidgets.QMessageBox.question(
            self, APP, "Giữ hướng gốc của file STEP (trục Z hướng lên)?\n\nChọn No để tự chọn mặt đặt linh kiện.")
        if keep == QtWidgets.QMessageBox.Yes:
            orients = [orientation_code((1, 0, 0), (0, 1, 0))] * len(files)
        else:
            from .orient_dialog import ask_orientations
            orients = ask_orientations(self, files)
            if orients is None:
                return
        stem = os.path.splitext(files[0])[0]
        out, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Lưu bản vẽ hình chiếu",
                                                       stem + "_hinhchieu.dxf", "DXF (*.dxf)")
        if out:
            self.run("Xuất hình chiếu", lambda: self.do_export(files, orients, out))

    def do_export(self, files, orients, out):
        self.solids = views.load_solids(files, orients)
        views.export_views(self.solids, out)
        self.say("Đã ghi " + out)
        self.do_rebuild(out)                    # đối chiếu ngay để biết bản vẽ có đủ thông tin không
        self.tabs.setCurrentIndex(0)

    # ------------------------------------------------------------ 2D -> 3D
    def check(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Chọn DXF hình chiếu", self._folder(),
                                                        "DXF (*.dxf)")
        if path:
            self._remember(path)
            if path != self.dxf:
                self.solids = []                # DXF khác: không còn biết khối gốc
            self.run("Dựng lại 3D", lambda: self.do_rebuild(path))
            self.tabs.setCurrentIndex(1)

    def reload(self):
        self.run("Dựng lại 3D", lambda: self.do_rebuild(self.dxf))

    def do_rebuild(self, path: str):
        import ezdxf
        self.dxf, self.parts = path, []
        self.plotter.clear()
        self.view2d.load(ezdxf.readfile(path))
        self.parts = views.rebuild(path)
        originals = dict(self.solids)
        x = 0.0
        for part in self.parts:
            self.say(f"• {part.name}: {' + '.join('@' + v for v in part.views)}, "
                     f"{part.size[0]:g} × {part.size[1]:g} × {part.size[2]:g} mm")
            for note in part.notes:
                self.say("    " + note)
            shown = [(part.shape, "#b8bec6", 1.0)]
            if part.name in originals:
                d = views.compare(originals[part.name], part.shape)
                if d.same:
                    self.say(f"    KHỚP với file STEP (thể tích {d.rebuilt:.1f} mm³)")
                else:
                    self.say(f"    LỆCH: thiếu {d.missing:.1f} mm³ (đỏ), thừa {d.extra:.1f} mm³ (cam)")
                    shown = [(part.shape, "#b8bec6", 0.45)]
                    if d.missing >= views.MIN_DIFF:
                        shown.append((d.missing_shape, "#d33", 1.0))
                    if d.extra >= views.MIN_DIFF:
                        shown.append((d.extra_shape, "#f80", 1.0))
            for shape, color, opacity in shown:
                self._draw(shape, color, opacity, x)
            x += part.size[0] + 20
        self.plotter.view_vector((0.6, -1.0, 0.7), viewup=(0, 0, 1))
        self.plotter.reset_camera()

    def _draw(self, shape, color, opacity, x):
        import pyvista as pv
        verts, tris = _mesh(shape)
        mesh = pv.PolyData(verts + np.array([x, 0.0, 0.0]),
                           np.hstack([np.full((len(tris), 1), 3), tris]).ravel())
        self.plotter.add_mesh(mesh, color=color, opacity=opacity, ambient=0.2, smooth_shading=False)
        edges = mesh.extract_feature_edges(30, boundary_edges=False, non_manifold_edges=False,
                                           manifold_edges=False)
        if edges.n_points:
            self.plotter.add_mesh(edges, color="#111111", line_width=1.5)

    # ------------------------------------------------------------ khác
    def open_cad(self):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(self.dxf))

    def save(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Thư mục lưu STEP", os.path.dirname(self.dxf))
        if not folder:
            return

        def write():
            for part in self.parts:
                fn = os.path.join(folder, part.name + "_dunglai.step")
                save_step(fn, part.shape, part.name)
                self.say("Đã ghi " + fn)

        self.run("Lưu STEP", write)

    def sample(self):
        out, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Lưu STEP mẫu", os.path.join(self._folder(), "ke_L.step"), "STEP (*.step)")
        if out:
            self._remember(out)
            self.run("Tạo mẫu", lambda: (views.make_sample(out), self.say("Đã ghi " + out)))


def main():
    os.environ.setdefault("QT_API", "pyside6")
    for name in ("stdout", "stderr"):           # pythonw.exe: không có bảng đen
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))
    from ..main import app_icon_path, setup_logging
    setup_logging()
    app = QtWidgets.QApplication(sys.argv)
    apply_theme(app)
    ico = app_icon_path()
    if ico:
        app.setWindowIcon(QtGui.QIcon(ico))
    w = Window()
    w.show()
    sys.exit(app.exec())
