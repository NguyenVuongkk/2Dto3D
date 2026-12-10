"""Xuất hàng loạt: dựng 3D từng linh kiện, hộp thoại xem trước (không có bản vẽ 2D), xuất STEP tự động."""
from __future__ import annotations

import os
import traceback
from dataclasses import dataclass

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core.batch import Part, export_part_step, part_model, safe_name, unique_names
from ..core.model import JigModel
from ..core.solid import build_solid, mesh_volume
from ..i18n import tr
from .view3d import face_colors, mass_str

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

    def __init__(self, jobs: list[tuple[Built, str, str]], mode: str):
        super().__init__()
        self.jobs, self.mode = jobs, mode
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


def _own(m: JigModel):
    """Cảnh báo gắn với vị trí/layer cụ thể (bỏ cảnh báo chung cả bản vẽ như đơn vị)."""
    return [i for i in m.issues if i.layer or i.where is not None]


class BatchDialog(QtWidgets.QDialog):
    """Lưới ảnh 3D xem trước; bấm 'Xuất STEP' để xuất tất cả, 'Huỷ' để làm lại từ đầu."""

    def __init__(self, parent, title: str, items: list[Built], material: str):
        super().__init__(parent)
        self.items = items
        self.setWindowTitle(tr("Xuất hàng loạt – xem trước 3D"))
        self.resize(1400, 900)
        lay = QtWidgets.QVBoxLayout(self)
        n_err = sum(1 for b in items if b.error or (b.model and b.model.errors))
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
        for k, b in enumerate(items):
            grid.addWidget(self._card(b, material), k // COLS, k % COLS)
        grid.setRowStretch(len(items) // COLS + 1, 1)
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

    def _card(self, b: Built, material: str):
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
        if b.error:
            info = tr("Không dựng được 3D: {e}", e=b.error)
        else:
            x0, y0, x1, y1 = b.model.plate.bounds
            from ..core.rules import fmt
            ne = len(b.model.errors)
            nw = sum(i.level == "warning" for i in _own(b.model))
            info = tr("{w} × {h} × {t} mm · {m} · {ne} lỗi, {nw} cảnh báo",
                      w=f"{x1 - x0:g}", h=f"{y1 - y0:g}", t=fmt(b.model.thickness),
                      m=mass_str(b.volume, material), ne=ne, nw=nw)
        src = tr("tên lấy từ chữ dưới bản vẽ") if b.part.label else tr("tên tự đặt (ngày + số thứ tự)")
        lb = QtWidgets.QLabel(f"#{b.part.index}  {info}\n({src})")
        lb.setWordWrap(True)
        lb.setStyleSheet("color:%s;" % ("#ff6b6b" if bad else "#9fb3c8"))
        v.addWidget(lb)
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
