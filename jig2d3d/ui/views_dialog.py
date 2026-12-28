"""Hộp thoại 'Hình chiếu': chọn hướng Z rồi hướng X trên khối 3D, bật / tắt từng hình, xem trước cả bộ rồi mới xuất DXF.

Hình xem trước chính là các nét sẽ ghi ra file (`multi_view.view_curves`), nên bấm xuất không phải tính lại."""
from __future__ import annotations

import json
import os
import traceback

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import multi_view as mv
from ..core.safe_file import check_writable, why
from ..core.step_part import orient_shape, orientation_code
from ..i18n import tr
from . import theme
from .orient_dialog import X_COLOR, Z_COLOR, OrientDialog

# hình -> (chữ trên nút, chú thích); nút xếp thành ô 3×3 đúng như chỗ của hình trên bản vẽ
BUTTONS = {
    mv.TOP: ("Hình chiếu bằng", "Hình gốc, luôn có trong bản vẽ"),
    "PHAI": ("Bên phải", "Nhìn từ bên phải sang"),
    "TRAI": ("Bên trái", "Nhìn từ bên trái sang"),
    "TREN": ("Bên trên", "Nhìn từ phía trên bản vẽ xuống"),
    "DUOI": ("Bên dưới", "Nhìn từ phía dưới bản vẽ lên"),
    "TRUC_TT": ("Trục đo ↖", "Hình chiếu trục đo, nhìn từ góc trên bên trái"),
    "TRUC_TP": ("Trục đo ↗", "Hình chiếu trục đo, nhìn từ góc trên bên phải"),
    "TRUC_DT": ("Trục đo ↙", "Hình chiếu trục đo, nhìn từ góc dưới bên trái"),
    "TRUC_DP": ("Trục đo ↘", "Hình chiếu trục đo, nhìn từ góc dưới bên phải"),
}


class SheetPreview(QtWidgets.QWidget):
    """Cả bộ hình chiếu, đặt đúng chỗ như trong file DXF."""

    def __init__(self):
        super().__init__()
        self.mode = "views"
        self.segments: dict = {}            # hình -> (đoạn nét thấy, đoạn nét khuất)
        self.message = ""
        self.setMinimumSize(420, 380)

    def show_views(self, drawn: dict | None, message: str = ""):
        self.segments = mv.layout_segments(drawn) if drawn else {}
        self.message = message
        self.update()

    def paintEvent(self, _):
        pt = QtGui.QPainter(self)
        pt.setRenderHint(QtGui.QPainter.Antialiasing)
        pt.fillRect(self.rect(), QtGui.QColor(theme.VIEW3D_BG))
        ink = QtGui.QColor(theme.TEXT)
        pt.setPen(ink)
        if not self.segments:
            pt.drawText(self.rect(), QtCore.Qt.AlignCenter, self.message)
            return
        pts = np.vstack([s.reshape(-1, 2) for pair in self.segments.values() for s in pair])
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        span = np.maximum(hi - lo, 1e-6)
        m = 16
        k = min((self.width() - 2 * m) / span[0], (self.height() - 2 * m) / span[1])
        ox, oy = (self.width() - span[0] * k) / 2, (self.height() + span[1] * k) / 2
        faint = QtGui.QColor(ink)
        faint.setAlpha(120)
        dashed = QtGui.QPen(faint, 1)
        dashed.setDashPattern([4, 3])
        for n, pen in ((1, dashed), (0, QtGui.QPen(ink, 1))):          # nét khuất trước, nét thấy đè lên
            pt.setPen(pen)
            for pair in self.segments.values():
                pt.drawLines([QtCore.QLineF(ox + (a[0] - lo[0]) * k, oy - (a[1] - lo[1]) * k,
                                            ox + (b[0] - lo[0]) * k, oy - (b[1] - lo[1]) * k) for a, b in pair[n]])


class ViewsDialog(OrientDialog):
    """Sau khi OK: self.out = file DXF đã ghi, self.count = số hình."""
    TITLE = "Xuất hình chiếu – {name}"
    OK_TEXT = "Xuất hình chiếu"
    PREVIEW_TEXT = "Xem trước bản vẽ sẽ xuất ra DXF"
    BUTTONS = (("Đảo chiều Z", "flip_z"), ("Đảo chiều X", "flip_x"), ("Xoay 90°", "rotate_90"),
               ("Chọn lại", "clear"), ("Giữ hướng gốc của file", "keep_file_axes"))

    def __init__(self, parent, step_path: str, source: str | None = None, saved: str | None = None):
        """source: file người dùng đang xuất (bản vẽ DXF đang mở thì step_path chỉ là file tạm)."""
        self.source = source or step_path
        self.z = None                       # hướng Z đã bấm, đang chờ hướng X
        self.out, self.count = "", 0
        self._drawn: dict = {}              # (hình, có nét khuất) -> nét, chỉ của hướng đang chọn
        self._drawn_code = ""
        super().__init__(parent, step_path, saved=saved)
        self.setWindowTitle(tr(self.TITLE, name=os.path.basename(self.source)))

    # --- lựa chọn
    def _make_preview(self):
        return SheetPreview()

    def _add_options(self, column):
        settings = QtCore.QSettings("jig2d3d", "jig2d3d")
        off = str(settings.value("views_off", "")).split(",")
        grid = QtWidgets.QGridLayout()
        self.toggles: dict[str, QtWidgets.QCheckBox] = {}
        for view, (text, tip) in BUTTONS.items():
            cb = QtWidgets.QCheckBox(tr(text))
            cb.setToolTip(tr(tip))
            cb.setChecked(view == mv.TOP or view not in off)
            cb.setEnabled(view != mv.TOP)
            cb.toggled.connect(self._options_changed)
            col, row = mv.VIEWS[view][1]
            grid.addWidget(cb, 1 - row, col + 1)
            self.toggles[view] = cb
        column.addLayout(grid)
        line = QtWidgets.QHBoxLayout()
        for text, on in (("Bật hết", True), ("Tắt hết", False)):
            b = QtWidgets.QPushButton(tr(text))
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, on=on: self.set_all(on))
            line.addWidget(b)
        line.addStretch(1)
        self.rb_seen = QtWidgets.QRadioButton(tr("Chỉ nét thấy"))
        self.rb_hidden = QtWidgets.QRadioButton(tr("Cả nét khuất (nét đứt)"))
        self.rb_hidden.setToolTip(tr("Nét khuất nằm ở layer riêng XEM_KHUAT; hình trục đo luôn chỉ vẽ nét thấy"))
        hidden = str(settings.value("views_hidden", "0")) == "1"
        (self.rb_hidden if hidden else self.rb_seen).setChecked(True)
        self.rb_hidden.toggled.connect(self._options_changed)
        line.addWidget(self.rb_seen)
        line.addWidget(self.rb_hidden)
        column.addLayout(line)

    def set_all(self, on: bool):
        for view, cb in self.toggles.items():
            if view != mv.TOP:
                cb.blockSignals(True)
                cb.setChecked(on)
                cb.blockSignals(False)
        self._options_changed()

    def _options_changed(self, _=None):
        settings = QtCore.QSettings("jig2d3d", "jig2d3d")
        settings.setValue("views_off", ",".join(v for v, cb in self.toggles.items() if not cb.isChecked()))
        settings.setValue("views_hidden", "1" if self.rb_hidden.isChecked() else "0")
        self.refresh()

    def drawn(self) -> dict:
        """Nét của các hình đang bật theo hướng đang chọn; hình đã tính rồi thì dùng lại."""
        code = orientation_code(self.x, self.y)
        if code != self._drawn_code:
            self._drawn, self._drawn_code = {}, code
        todo = [(v, self.rb_hidden.isChecked() and not mv.is_iso(v))
                for v, cb in self.toggles.items() if cb.isChecked()]
        shape = None
        for key in todo:
            if key not in self._drawn:
                shape = shape or orient_shape(self.shape, code)
                self._drawn[key] = mv.view_curves(shape, *key)
        return {key[0]: self._drawn[key] for key in todo}

    def _show_preview(self):
        if not self.done_choosing:
            self.preview.show_views(None, tr("Chọn đủ Z và X để xem"))
            return
        try:
            self.preview.show_views(self.drawn())
        except Exception as e:
            traceback.print_exc()
            self.preview.show_views(None, tr("Lỗi xuất hình chiếu:\n{e}", e=tr(str(e))))

    # --- chọn hướng: Z trước, X sau, Y = Z × X
    def _step_text(self) -> str:
        if self.done_choosing:
            return "Xong hướng. Bật / tắt các hình bên phải, xem ổn rồi bấm Xuất hình chiếu."
        return ("Bước 1/2: bấm vào mặt quay LÊN, tức mặt nhìn thấy ở hình chiếu bằng (hướng Z)." if self.z is None else
                "Bước 2/2: bấm vào mặt quay sang PHẢI (hướng X).")

    def _axes(self):
        return super()._axes() if self.done_choosing else [(self.z, Z_COLOR), (self.x, X_COLOR)]

    def _set(self, z, x):
        self.x, self.y, self.z = x, np.cross(z, x), None
        self.x_cells = self.y_cells = self.z_cells = None

    def pick_cell(self, cell: int):
        self.err_lb.clear()
        if not self.planar[cell]:
            self.err_lb.setText(tr("Bấm vào mặt phẳng. Mặt cong không xác định được hướng."))
            return
        n = self.normals[cell]
        offset = (self.verts[self.tris[:, 0]] - self.verts[self.tris[cell, 0]]) @ n
        face = self.planar & (self.normals @ n > 0.9999) & (np.abs(offset) < 0.02)
        self.picked = (n, face)
        if not self.done_choosing:
            if self.z is None:
                self.z, self.z_cells = n, face
            elif abs(float(self.z @ n)) > 0.1:            # lệch quá ~6° so với vuông góc
                self.err_lb.setText(tr("Mặt X phải vuông góc với mặt Z. Chọn mặt khác."))
            else:
                x, z_cells = n - self.z * float(self.z @ n), self.z_cells
                self._set(self.z, x / np.linalg.norm(x))
                self.x_cells, self.z_cells = face, z_cells
        self.refresh()

    def set_vertical(self, up: bool):
        self.z = None
        super().set_vertical(up)

    def flip_x(self):
        """Quay ngược X, giữ Z (Y đổi theo)."""
        if self.done_choosing:
            self._set(np.cross(self.x, self.y), -self.x)
            self.refresh()

    def flip_z(self):
        """Quay ngược Z, giữ X: hình chiếu bằng nhìn mặt đối diện."""
        if self.done_choosing:
            self._set(-np.cross(self.x, self.y), self.x)
        elif self.z is not None:
            self.z, self.z_cells = -self.z, None
        self.refresh()

    def clear(self):
        self.z = None
        super().clear()

    def keep_file_axes(self):
        self.z = None
        super().keep_file_axes()

    # --- xuất
    def accept(self):
        """Hỏi chỗ lưu rồi ghi file; huỷ hoặc lỗi thì hộp thoại vẫn mở để sửa tiếp."""
        if not self.done_choosing:
            return
        stem = os.path.splitext(self.source)[0]
        out, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, tr("Lưu hình chiếu"), stem + "_hinhchieu.dxf", "DXF (*.dxf)")
        if not out:
            return
        if os.path.normcase(os.path.abspath(out)) == os.path.normcase(os.path.abspath(self.source)):
            QtWidgets.QMessageBox.warning(self, tr("Lưu hình chiếu"),
                                          tr("Không ghi đè lên bản vẽ gốc. Chọn tên file khác."))
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            check_writable(out)
            drawn = self.drawn()
            mv.write_views(out, os.path.basename(stem), drawn)
        except Exception as e:
            traceback.print_exc()
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, tr("Lưu hình chiếu"), tr("Lỗi xuất hình chiếu:\n{e}", e=why(e)))
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        self.out, self.count = out, len(drawn)
        super().accept()


def saved_orient(source: str) -> str | None:
    """Hướng đã dùng lần trước cho file này (chung chỗ nhớ với orient_dialog.ask_orientations)."""
    return _read_saved().get(os.path.normcase(os.path.abspath(source)))


def remember_orient(source: str, code: str):
    saved = _read_saved()
    saved[os.path.normcase(os.path.abspath(source))] = code
    QtCore.QSettings("jig2d3d", "jig2d3d").setValue("step_orient", json.dumps(saved, ensure_ascii=False))


def _read_saved() -> dict:
    try:
        got = json.loads(str(QtCore.QSettings("jig2d3d", "jig2d3d").value("step_orient", "{}")))
        return got if isinstance(got, dict) else {}
    except ValueError:
        return {}
