"""Xuất hàng loạt: dựng 3D từng linh kiện, hộp thoại xem trước (không có bản vẽ 2D), xuất STEP tự động."""
from __future__ import annotations

import os
import traceback
from dataclasses import dataclass

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core.assembly import Assembly, build_assembly, explode_offsets, save_assembly_step
from ..core.batch import Part, export_part_step, part_model, safe_name, unique_names
from ..core.model import JigModel
from ..core.solid import DEFAULT_MATERIAL, PART_DENSITY, build_solid, mesh_volume
from ..i18n import tr
from .asm_pdf import DEFAULT_EXPLODE, VIEW, export_assembly_pdf
from .view3d import face_colors, fmt_mass, mass_str

THUMB = (320, 240)      # mỗi góc nhìn; mỗi thẻ có 2 ảnh (mặt trước | mặt sau)
COLS = 2


@dataclass
class Built:
    part: Part
    model: JigModel | None = None
    verts: np.ndarray | None = None
    tris: np.ndarray | None = None
    labels: list | None = None
    error: str = ""
    volume: float = 0.0          # mm³
    image: QtGui.QImage | None = None
    material: str = DEFAULT_MATERIAL

    @property
    def model_colors(self) -> dict:
        from .view3d import aci_rgb
        return {n: aci_rgb(i.color) for n, i in self.model.layers.items()}


class BuildJob(QtCore.QThread):
    """Dựng khối 3D từng linh kiện ở luồng nền."""
    progress = QtCore.Signal(int, str)

    def __init__(self, base: JigModel, parts: list[Part]):
        super().__init__()
        self.base, self.parts = base, parts
        self.result: list[Built] = []

    def run(self):
        for i, p in enumerate(self.parts):
            self.progress.emit(i, p.name)
            b = Built(p)
            try:
                b.model = part_model(self.base, p)
                if b.model.plate is None:
                    raise ValueError(tr("Chưa có biên dạng phôi (layer 'PHOI <dày>')."))
                b.verts, b.tris, b.labels = build_solid(b.model)
                b.volume = mesh_volume(b.verts, b.tris)
            except Exception as e:
                traceback.print_exc()
                b.error = str(e)
            self.result.append(b)


class ExportJob(QtCore.QThread):
    """Xuất STEP từng linh kiện ở luồng nền."""
    progress = QtCore.Signal(int, str)

    def __init__(self, jobs: list[tuple[Built, str, str]], mode: str, asm: Assembly | None = None,
                 asm_path: str = ""):
        super().__init__()
        self.jobs, self.mode = jobs, mode
        self.asm, self.asm_path = asm, asm_path
        self.ok: list[tuple[str, float]] = []
        self.fail: list[tuple[str, str]] = []

    def run(self):
        for i, (b, path, name) in enumerate(self.jobs):
            self.progress.emit(i, name)
            try:
                vol = export_part_step(b.model, path, name, self.mode)
                self.ok.append((path, vol))
            except Exception as e:
                traceback.print_exc()
                self.fail.append((name, str(e)))
        if self.asm is not None:
            name = os.path.splitext(os.path.basename(self.asm_path))[0]
            self.progress.emit(len(self.jobs), name)
            try:
                self.ok.append((self.asm_path, save_assembly_step(self.asm, self.asm_path, name)))
            except Exception as e:
                traceback.print_exc()
                self.fail.append((name, str(e)))


class AsmJob(QtCore.QThread):
    """Dựng bộ lắp ghép (các block trong khung 'lapghep') ở luồng nền."""

    def __init__(self, base: JigModel):
        super().__init__()
        self.base = base
        self.result: Assembly | None = None
        self.error = ""

    def run(self):
        try:
            self.result = build_assembly(self.base)
        except Exception as e:
            traceback.print_exc()
            self.error = str(e)


ROLE_COLORS = {
    "BASE": "#c3c8cf",
    "TREN": ["#6fa8dc", "#8fbc8f", "#b4a7d6", "#76c7c0"],
    "DUOI": ["#e0a060", "#e6b8a2", "#d9c27a", "#c98f8f"],
    "CHOT": "#e06666",
}


def role_color(p) -> str:
    c = ROLE_COLORS[p.bn.pos]
    return c if isinstance(c, str) else c[(p.bn.level - 1) % len(c)]


def render_assembly_thumb(asm: Assembly):
    """Ảnh xem trước cả bộ lắp ghép (2 góc nhìn, mỗi vai trò 1 màu); lỗi thì trả về None."""
    import pyvista as pv
    try:
        pl = pv.Plotter(off_screen=True, window_size=list(THUMB))
    except Exception:
        traceback.print_exc()
        return None
    try:
        pl.set_background("#1b2027", top="#39424f")
        for p in asm.parts:
            faces = np.hstack([np.full((len(p.tris), 1), 3), p.tris]).ravel()
            pl.add_mesh(pv.PolyData(p.world_verts(), faces), color=role_color(p), smooth_shading=False,
                        specular=0.25, ambient=0.15, show_edges=False)
        shots = []
        for vec in ((0.45, -1.0, 1.1), (0.45, -1.0, -1.1)):
            pl.view_vector(vec, viewup=(0, 0, 1))
            pl.reset_camera()
            pl.camera.zoom(1.25)
            shots.append(pl.screenshot(return_img=True))
        img = np.ascontiguousarray(np.hstack(shots))
        h, w = img.shape[:2]
        return QtGui.QImage(img.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()
    except Exception:
        traceback.print_exc()
        return None
    finally:
        pl.close()


def render_thumbs(items: list[Built], material: str, by_depth: bool):
    """Vẽ ảnh xem trước 3D (offscreen) cho từng linh kiện; lỗi thì để image=None."""
    import pyvista as pv
    try:
        pl = pv.Plotter(off_screen=True, window_size=list(THUMB))
    except Exception:
        traceback.print_exc()
        return
    try:
        pl.set_background("#1b2027", top="#39424f")
        for b in items:
            if b.verts is None:
                continue
            try:
                pl.clear()
                faces = np.hstack([np.full((len(b.tris), 1), 3), b.tris]).ravel()
                mesh = pv.PolyData(b.verts, faces)
                mesh.cell_data["rgb"] = face_colors(b.labels, b.model_colors, material, by_depth)
                pl.add_mesh(mesh, scalars="rgb", rgb=True, smooth_shading=False, specular=0.25, ambient=0.15,
                            show_scalar_bar=False)
                edges = mesh.extract_feature_edges(feature_angle=30, boundary_edges=False,
                                                   non_manifold_edges=False, manifold_edges=False)
                pl.add_mesh(edges, color="#111111", line_width=1)
                shots = []
                for vec in ((0.45, -1.0, 1.1), (0.45, -1.0, -1.1)):      # mặt trước, mặt sau
                    pl.view_vector(vec, viewup=(0, 0, 1))
                    pl.reset_camera()
                    pl.camera.zoom(1.25)
                    shots.append(pl.screenshot(return_img=True))
                img = np.ascontiguousarray(np.hstack(shots))
                h, w = img.shape[:2]
                qi = QtGui.QImage(img.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()
                pt = QtGui.QPainter(qi)
                pt.setPen(QtGui.QColor("#e6edf3"))
                f = pt.font()
                f.setBold(True)
                pt.setFont(f)
                pt.drawText(8, 18, tr("Mặt trước"))
                pt.drawText(THUMB[0] + 8, 18, tr("Mặt sau"))
                pt.end()
                b.image = qi
            except Exception:
                traceback.print_exc()
    finally:
        pl.close()


class MaterialBox(QtWidgets.QComboBox):
    """Ô chọn vật liệu của 1 linh kiện; bỏ qua con lăn để cuộn trang không đổi nhầm vật liệu."""

    def __init__(self, current: str):
        super().__init__()
        for name in PART_DENSITY:
            self.addItem(tr(name), name)
        self.setCurrentIndex(self.findData(current))

    def wheelEvent(self, e):
        e.ignore()


class PartTable(QtWidgets.QTableWidget):
    """Bảng linh kiện trong bộ lắp ghép: chọn vật liệu từng dòng, khối lượng tính lại ngay."""
    changed = QtCore.Signal()

    def __init__(self, asm: Assembly):
        super().__init__(len(asm.parts), 3)
        self.parts = sorted(asm.parts, key=lambda q: -q.z1)      # trên xuống dưới
        self.boxes: list[MaterialBox] = []
        self.setHorizontalHeaderLabels([tr("Linh kiện"), tr("Vật liệu"), tr("Khối lượng")])
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        hh = self.horizontalHeader()
        hh.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        for row, p in enumerate(self.parts):
            it = QtWidgets.QTableWidgetItem(p.name)
            it.setForeground(QtGui.QColor(role_color(p)))
            it.setToolTip(tr("{name}: z {a} → {b} mm, dày {t} mm", name=p.name,
                             a=f"{p.z0:g}", b=f"{p.z1:g}", t=f"{p.T:g}"))
            self.setItem(row, 0, it)
            box = MaterialBox(p.material)
            box.currentIndexChanged.connect(lambda _, r=row: self._pick(r))
            self.boxes.append(box)
            self.setCellWidget(row, 1, box)
            self.setItem(row, 2, QtWidgets.QTableWidgetItem(fmt_mass(p.mass_g)))
        self.resizeRowsToContents()

    def _pick(self, row: int):
        p = self.parts[row]
        p.material = self.boxes[row].currentData()
        self.item(row, 2).setText(fmt_mass(p.mass_g))
        self.changed.emit()

    def sync(self):
        """Cập nhật lại theo vật liệu đã đổi ở cửa sổ khác."""
        for box, p in zip(self.boxes, self.parts):
            box.setCurrentIndex(box.findData(p.material))

    def fit_height(self, max_rows: int = 8):
        h = self.horizontalHeader().sizeHint().height() + 2 * self.frameWidth() + 2
        h += sum(self.rowHeight(r) for r in range(min(self.rowCount(), max_rows)))
        self.setFixedHeight(h)


def ask_export_pdf(parent, asm: Assembly, name: str, explode: float):
    """Hỏi nơi lưu rồi xuất bản vẽ lắp ráp PDF."""
    settings = QtCore.QSettings("jig2d3d", "jig2d3d")
    start = os.path.join(str(settings.value("pdf_dir", "")), name + ".pdf")
    path, _ = QtWidgets.QFileDialog.getSaveFileName(parent, tr("Xuất bản vẽ lắp ráp PDF"), start, "PDF (*.pdf)")
    if not path:
        return
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    error = ""
    try:
        export_assembly_pdf(asm, path, name, [role_color(p) for p in asm.parts], explode)
    except Exception as e:
        traceback.print_exc()
        error = str(e)
    finally:
        QtWidgets.QApplication.restoreOverrideCursor()
    if error:
        QtWidgets.QMessageBox.warning(parent, "PDF", tr("Lỗi xuất PDF:\n{e}", e=error))
    else:
        settings.setValue("pdf_dir", os.path.dirname(path))
        settings.setValue("pdf_explode", round(explode * 100))
        QtWidgets.QMessageBox.information(parent, "PDF", tr("Đã lưu: {fn}", fn=path))


def size_text(asm: Assembly) -> str:
    x, y, z = (f"{round(v, 2):g}" for v in asm.size)
    return tr("Kích thước tổng thể: {x} × {y} × {z} mm (dài × rộng × cao)", x=x, y=y, z=z)


def _own(m: JigModel):
    """Cảnh báo gắn với vị trí/layer cụ thể (bỏ cảnh báo chung cả bản vẽ như đơn vị)."""
    return [i for i in m.issues if i.layer or i.where is not None]


class BatchDialog(QtWidgets.QDialog):
    """Lưới ảnh 3D xem trước; bấm 'Xuất STEP' để xuất tất cả, 'Huỷ' để làm lại từ đầu."""

    def __init__(self, parent, title: str, items: list[Built],
                 asm: Assembly | None = None, asm_image: QtGui.QImage | None = None, asm_name: str = "lapghep"):
        super().__init__(parent)
        self.items = items
        self.asm, self.asm_name = asm, asm_name
        self.setWindowTitle(tr("Xuất hàng loạt – xem trước 3D"))
        self.resize(1400, 900)
        lay = QtWidgets.QVBoxLayout(self)
        n_err = sum(1 for b in items if b.error or (b.model and b.model.errors))
        n_err += 1 if (asm is not None and asm.errors) else 0
        head = QtWidgets.QLabel(tr(
            "{file}: {n} linh kiện. Kiểm tra từng hình 3D. Hình nào có vấn đề (viền đỏ) thì bấm Huỷ, "
            "sửa lại bản vẽ rồi làm lại từ đầu.", file=title, n=len(items)))
        head.setWordWrap(True)
        head.setStyleSheet("font-weight:bold; padding:4px;")
        lay.addWidget(head)

        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        host = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(host)
        grid.setSpacing(10)
        self.edits: list[QtWidgets.QLineEdit] = []
        r0 = 0
        if asm is not None:
            grid.addWidget(self._asm_card(asm, asm_image), 0, 0, 1, COLS)
            r0 = 1
        for k, b in enumerate(items):
            grid.addWidget(self._card(b), r0 + k // COLS, k % COLS)
        grid.setRowStretch(r0 + len(items) // COLS + 1, 1)
        area.setWidget(host)
        lay.addWidget(area, 1)

        row = QtWidgets.QHBoxLayout()
        self.lbl = QtWidgets.QLabel(
            tr("Có {n} linh kiện còn lỗi.", n=n_err) if n_err else tr("Không có linh kiện nào còn lỗi."))
        self.lbl.setStyleSheet("color:%s; font-weight:bold;" % ("#ff6b6b" if n_err else "#5ad17a"))
        row.addWidget(self.lbl, 1)
        ok = QtWidgets.QPushButton(tr("Xuất STEP tất cả"))
        f = ok.font()
        f.setBold(True)
        ok.setFont(f)
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel = QtWidgets.QPushButton(tr("Huỷ"))
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        lay.addLayout(row)

    def _asm_card(self, asm: Assembly, image):
        bad = bool(asm.errors)
        warn = any(i.level == "warning" for i in asm.issues)
        col = "#ff4d4d" if bad else ("#ffb020" if warn else "#3b4552")
        fr = QtWidgets.QFrame()
        fr.setObjectName("card")
        fr.setStyleSheet(f"QFrame#card {{ border:2px solid {col}; border-radius:6px; }}")
        h = QtWidgets.QHBoxLayout(fr)
        img = QtWidgets.QLabel()
        img.setFixedSize(THUMB[0] * 2, THUMB[1])
        img.setAlignment(QtCore.Qt.AlignCenter)
        if image is not None:
            img.setPixmap(QtGui.QPixmap.fromImage(image))
        else:
            img.setText(tr("(không vẽ được hình xem trước)"))
        h.addWidget(img)
        v = QtWidgets.QVBoxLayout()
        t = QtWidgets.QLabel(tr("BỘ LẮP GHÉP"))
        t.setStyleSheet("font-weight:bold; font-size:14px;")
        v.addWidget(t)
        lb = QtWidgets.QLabel()
        lb.setWordWrap(True)
        lb.setStyleSheet("color:%s;" % ("#ff6b6b" if bad else "#9fb3c8"))
        v.addWidget(lb)

        def refresh():
            lb.setText(tr("{n} chi tiết · {m} · {ne} lỗi, {nw} cảnh báo · file: {f}.step",
                          n=len(asm.parts), m=fmt_mass(asm.mass_g), ne=len(asm.errors),
                          nw=sum(i.level == "warning" for i in asm.issues), f=self.asm_name))
        refresh()
        table = PartTable(asm)
        if asm.parts:
            size = QtWidgets.QLabel(size_text(asm))
            size.setStyleSheet("font-weight:bold;")
            size.setWordWrap(True)
            v.addWidget(size)
            table.fit_height()
            table.changed.connect(refresh)
            v.addWidget(table)
        for i in asm.issues[:6]:
            m = QtWidgets.QLabel(f"{i.icon} {tr(i.message)}")
            m.setWordWrap(True)
            m.setStyleSheet("color:%s; font-size:11px;" % ("#ff6b6b" if i.level == "error" else "#ffc145"))
            v.addWidget(m)
        v.addStretch(1)
        btn = QtWidgets.QPushButton(tr("Xem 3D cả bộ (có chế độ nổ)"))

        def view_3d(for_pdf=False):
            AssemblyDialog(self, asm, self.asm_name, for_pdf).exec()
            table.sync()
            refresh()
        btn.clicked.connect(lambda: view_3d())
        btn.setEnabled(bool(asm.parts))
        v.addWidget(btn)
        pdf = QtWidgets.QPushButton(tr("Xuất bản vẽ lắp ráp PDF"))
        pdf.setToolTip(tr("Mở hình 3D để chọn mức tách, rồi xuất PDF"))
        pdf.clicked.connect(lambda: view_3d(True))
        pdf.setEnabled(bool(asm.parts))
        v.addWidget(pdf)
        h.addLayout(v, 1)
        return fr

    def _card(self, b: Built):
        bad = bool(b.error or (b.model and b.model.errors))
        warn = bool(b.model and any(i.level == "warning" for i in _own(b.model)))
        col = "#ff4d4d" if bad else ("#ffb020" if warn else "#3b4552")
        fr = QtWidgets.QFrame()
        fr.setStyleSheet(f"QFrame#card {{ border:2px solid {col}; border-radius:6px; }}")
        fr.setObjectName("card")
        v = QtWidgets.QVBoxLayout(fr)
        img = QtWidgets.QLabel()
        img.setFixedSize(THUMB[0] * 2, THUMB[1])
        img.setAlignment(QtCore.Qt.AlignCenter)
        if b.image is not None:
            img.setPixmap(QtGui.QPixmap.fromImage(b.image))
        else:
            img.setText(tr("(không vẽ được hình xem trước)"))
        v.addWidget(img, 0, QtCore.Qt.AlignHCenter)
        ed = QtWidgets.QLineEdit(b.part.name)
        ed.setToolTip(tr("Tên file STEP (không gồm .step)"))
        self.edits.append(ed)
        v.addWidget(ed)
        src = tr("tên lấy từ chữ dưới bản vẽ") if b.part.label else tr("tên tự đặt (ngày + số thứ tự)")
        lb = QtWidgets.QLabel()
        lb.setWordWrap(True)
        lb.setStyleSheet("color:%s;" % ("#ff6b6b" if bad else "#9fb3c8"))

        def refresh():
            if b.error:
                info = tr("Không dựng được 3D: {e}", e=b.error)
            else:
                x0, y0, x1, y1 = b.model.plate.bounds
                from ..core.rules import fmt
                info = tr("{w} × {h} × {t} mm · {m} · {ne} lỗi, {nw} cảnh báo",
                          w=f"{x1 - x0:g}", h=f"{y1 - y0:g}", t=fmt(b.model.thickness),
                          m=mass_str(b.volume, b.material), ne=len(b.model.errors),
                          nw=sum(i.level == "warning" for i in _own(b.model)))
            lb.setText(f"#{b.part.index}  {info}\n({src})")
        refresh()
        v.addWidget(lb)
        if not b.error:
            row = QtWidgets.QHBoxLayout()
            row.addWidget(QtWidgets.QLabel(tr("Vật liệu")))
            box = MaterialBox(b.material)

            def pick(_):
                b.material = box.currentData()
                refresh()
            box.currentIndexChanged.connect(pick)
            row.addWidget(box)
            row.addStretch(1)
            v.addLayout(row)
        if b.model:
            msgs = [i for i in _own(b.model) if i.level in ("error", "warning")][:3]
            if msgs:
                t = QtWidgets.QLabel("\n".join(f"{i.icon} {tr(i.message)}" for i in msgs))
                t.setWordWrap(True)
                t.setStyleSheet("color:#ffc145; font-size:11px;")
                v.addWidget(t)
        return fr

    def names(self) -> list[str]:
        """Tên file cuối cùng (đã làm sạch, không trùng), theo thứ tự linh kiện."""
        raw = [safe_name(e.text()) or b.part.default for e, b in zip(self.edits, self.items)]
        return unique_names(raw)


class AssemblyDialog(QtWidgets.QDialog):
    """Xem 3D cả bộ lắp ghép, kéo thanh để tách các chi tiết theo trục Z; PDF xuất đúng mức tách đang chọn.

    for_pdf: mở để xuất PDF -> đặt sẵn mức tách đã dùng lần trước và góc nhìn giống bản PDF.
    """

    def __init__(self, parent, asm: Assembly, name: str = "lapghep", for_pdf: bool = False):
        super().__init__(parent)
        import pyvista as pv
        from pyvistaqt import QtInteractor
        from vtkmodules.vtkInteractionStyle import vtkInteractorStyleUser
        from .nav3d import SWNavigator
        self.asm = asm
        self.setWindowTitle(tr("Bộ lắp ghép – xem 3D"))
        self.resize(1300, 800)
        row = QtWidgets.QHBoxLayout(self)
        self.plotter = QtInteractor(self)
        self.plotter.set_background("#1b2027", top="#39424f")
        self.plotter.add_axes(line_width=2)
        row.addWidget(self.plotter.interactor, 1)
        self.actors = []
        for p in asm.parts:
            faces = np.hstack([np.full((len(p.tris), 1), 3), p.tris]).ravel()
            self.actors.append(self.plotter.add_mesh(
                pv.PolyData(p.world_verts(), faces), color=role_color(p), smooth_shading=False,
                specular=0.25, ambient=0.15))
        self.plotter.iren.interactor.SetInteractorStyle(vtkInteractorStyleUser())
        self.nav = SWNavigator(self.plotter, self.plotter.interactor, self._center, lambda: False)
        self.plotter.view_vector(VIEW if for_pdf else (0.45, -1.0, 1.1), viewup=(0, 0, 1))
        self.plotter.reset_camera()

        side = QtWidgets.QVBoxLayout()
        if for_pdf:
            hint = QtWidgets.QLabel(tr("Kéo thanh chọn mức tách, xem hình, rồi bấm nút xuất PDF bên dưới."))
            hint.setWordWrap(True)
            hint.setStyleSheet("color:#ffc145;")
            side.addWidget(hint)
        level = QtWidgets.QLabel()
        side.addWidget(level)
        self.sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl.setRange(0, 100)

        def show_level(v):
            level.setText(tr("Mức tách các chi tiết: {p}%", p=v))
        show_level(0)
        self.sl.valueChanged.connect(show_level)
        self.sl.valueChanged.connect(self._explode)
        side.addWidget(self.sl)
        if for_pdf:
            saved = QtCore.QSettings("jig2d3d", "jig2d3d").value("pdf_explode", round(DEFAULT_EXPLODE * 100))
            self.sl.setValue(int(saved))
        size = QtWidgets.QLabel(size_text(asm))
        size.setWordWrap(True)
        size.setStyleSheet("font-weight:bold;")
        side.addWidget(size)
        lb = QtWidgets.QLabel()
        lb.setStyleSheet("font-weight:bold; color:#5ad17a;")
        side.addWidget(lb)

        def refresh():
            lb.setText(tr("Khối lượng cả bộ: {m}", m=fmt_mass(asm.mass_g)))
        refresh()
        table = PartTable(asm)
        table.changed.connect(refresh)
        side.addWidget(table, 1)
        for i in asm.issues:
            m = QtWidgets.QLabel(f"{i.icon} {tr(i.message)}")
            m.setWordWrap(True)
            m.setStyleSheet("color:%s; font-size:11px;" % ("#ff6b6b" if i.level == "error" else "#ffc145"))
            side.addWidget(m)
        pdf = QtWidgets.QPushButton(tr("Xuất bản vẽ lắp ráp PDF"))
        pdf.clicked.connect(lambda: ask_export_pdf(self, asm, name, self.sl.value() / 100))
        side.addWidget(pdf)
        close = QtWidgets.QPushButton(tr("Đóng"))
        close.clicked.connect(self.accept)
        side.addWidget(close)
        w = QtWidgets.QWidget()
        w.setLayout(side)
        w.setFixedWidth(420)
        row.addWidget(w)

    def _center(self):
        zs = [p.z0 for p in self.asm.parts] + [p.z1 for p in self.asm.parts]
        b = np.array([p.plate.bounds for p in self.asm.parts])
        return ((b[:, 0].min() + b[:, 2].max()) / 2, (b[:, 1].min() + b[:, 3].max()) / 2, (min(zs) + max(zs)) / 2)

    def _explode(self, v):
        for a, dz in zip(self.actors, explode_offsets(self.asm, v / 100)):
            a.SetPosition(0, 0, dz)
        self.plotter.reset_camera()      # giữ góc nhìn, thu/phóng cho vừa các tấm đã tách xa
        self.plotter.render()

    def done(self, r):
        try:
            self.plotter.close()
        except Exception:
            pass
        super().done(r)
