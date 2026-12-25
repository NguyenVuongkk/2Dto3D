"""Xuất hàng loạt: dựng 3D từng linh kiện, hộp thoại xem trước (không có bản vẽ 2D), xuất STEP tự động."""
from __future__ import annotations

import dataclasses
import os
import traceback
from dataclasses import dataclass, field

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core.assembly import Assembly, build_assembly, save_assembly_step
from ..core.batch import (Part, asm_part_files, export_asm_part, export_part_step, link_asm_parts, part_model,
                          safe_name, unique_names)
from ..core.model import JigModel
from ..core.materials import default_name
from ..core.safe_file import why
from ..core.solid import build_solid, mesh_volume
from ..i18n import LANGS, get_lang, tr
from . import theme
from .asm_panel import VIEW_MIN_W, AssemblyEditor, AssemblyView, MaterialBox, make_plotter, poly_and_edges
from .palette import PaletteButton
from .measure_tool import FaceMeasure, Target
from .nav3d import set_perspective, set_view
from .view3d import face_colors, mass_str
from .viewbar import apply_bg, make_view_bar, view_bg
from .widgets import MinimizableDialog, run_dialog

THUMB = (320, 240)      # ảnh dựng cho mỗi linh kiện
CARD = (150, 112)       # ảnh nhỏ trên thẻ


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
    material: str = field(default_factory=default_name)
    mat_cad: str = ""            # vật liệu ghi ở thuộc tính block (theo bộ lắp ghép): giá trị mặc định
    in_asm: bool = False         # linh kiện có trong bộ lắp ghép: vật liệu mặc định lấy từ CAD
    name: str = ""               # tên file người dùng đã sửa (trống = tên tự đặt)
    selected: bool = True        # đánh dấu có xuất STEP hay bỏ qua trong hộp thoại hàng loạt
    color: str = ""              # màu người dùng chọn "#rrggbb", rỗng = tự động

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
        self.notes: list[tuple[str, str]] = []      # (tên, ghi chú khi dựng khối), xem `missed`

    def missed(self) -> list[tuple[str, str]]:
        """Các linh kiện mà file STEP chính xác thiếu vát hoặc lệch với hình 3D: phải báo trước khi đem gia công."""
        return list(dict.fromkeys(n for n in self.notes if n[1].startswith(("Không vát được", "File STEP khác", "Khối chính xác"))))

    def run(self):
        shapes: dict = {}           # khối STEP đã dựng, file lắp ráp dùng lại
        for i, (b, path, name) in enumerate(self.jobs):
            self.progress.emit(i, name)
            try:
                if isinstance(b, Built):
                    vol = export_part_step(b.model, path, name, self.mode, b.color, notes=self.notes)
                else:
                    vol = export_asm_part(b, path, name, self.mode, shapes, self.notes)
                self.ok.append((path, vol))
            except Exception as e:
                traceback.print_exc()
                self.fail.append((name, why(e)))
        if self.asm is not None:
            name = os.path.splitext(os.path.basename(self.asm_path))[0]
            self.progress.emit(len(self.jobs), name)
            try:
                self.ok.append((self.asm_path, save_assembly_step(self.asm, self.asm_path, name, shapes, self.notes)))
            except Exception as e:
                traceback.print_exc()
                self.fail.append((name, why(e)))


class StackJob(QtCore.QThread):
    """Dựng 1 bộ chồng từ 2 bộ đã dựng (core/asm_stack.py) ở luồng nền."""

    def __init__(self, *args):
        super().__init__()
        self.args = args
        self.result: Assembly | None = None
        self.error = ""

    def run(self):
        from ..core.asm_stack import build_stack
        try:
            self.result = build_stack(*self.args)
        except Exception as e:
            traceback.print_exc()
            self.error = str(e)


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


def render_thumbs(items: list[Built], material: str, by_depth: bool, progress=None):
    """Vẽ ảnh nhỏ xem trước (offscreen, có nét cạnh) cho từng linh kiện; lỗi thì để image=None.
    progress(i, n): gọi trước khi vẽ ảnh thứ i."""
    if not any(b.verts is not None for b in items):
        return
    import pyvista as pv
    try:
        pl = pv.Plotter(off_screen=True, window_size=list(THUMB))
    except Exception:
        traceback.print_exc()
        return
    try:
        apply_bg(pl)
        set_perspective(pl.renderer.GetActiveCamera(), False)
        for i, b in enumerate(items, 1):
            if b.verts is None:
                continue
            if progress is not None:
                progress(i, len(items))
            try:
                pl.clear()
                mesh, edges = poly_and_edges(b.verts, b.tris)
                mesh.cell_data["rgb"] = face_colors(b.labels, b.model_colors, material, by_depth, b.color)
                pl.add_mesh(mesh, scalars="rgb", rgb=True, smooth_shading=False, specular=0.25, ambient=0.15,
                            show_scalar_bar=False)
                pl.add_mesh(edges, color="#111111", line_width=2)
                set_view(pl)
                img = np.ascontiguousarray(pl.screenshot(return_img=True)[..., :3])
                h, w = img.shape[:2]
                b.image = QtGui.QImage(img.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()
            except Exception:
                traceback.print_exc()
    finally:
        pl.close()


def _own(m: JigModel):
    """Cảnh báo gắn với vị trí/layer cụ thể (bỏ cảnh báo chung cả bản vẽ như đơn vị)."""
    return [i for i in m.issues if i.layer or i.where is not None]


def _info(b: Built) -> str:
    if b.error:
        return tr("Không dựng được 3D: {e}", e=b.error)
    from ..core.rules import fmt
    x0, y0, x1, y1 = b.model.plate.bounds
    return tr("{w} × {h} × {t} mm · {m} · {ne} lỗi, {nw} cảnh báo",
              w=f"{x1 - x0:g}", h=f"{y1 - y0:g}", t=fmt(b.model.thickness),
              m=mass_str(b.volume, b.material) or "—", ne=len(b.model.errors),
              nw=sum(i.level == "warning" for i in _own(b.model)))


def _state_name(b: Built) -> str:
    if not b.selected:
        return "muted"
    if b.error or (b.model and b.model.errors):
        return "error"
    if b.model and any(i.level == "warning" for i in _own(b.model)):
        return "warning"
    return "ok"


STRIP = 34                   # bề rộng dải nút thu / mở bảng bên phải
PANEL_MIN_W = 578            # bảng bên phải kéo hẹp tới đây (bảng linh kiện tự cuộn ngang)


def two_lines(text: str, font: QtGui.QFont, width: int) -> str:
    """Tên cắt còn tối đa 2 dòng rộng `width` (dư thì thêm …)."""
    lay = QtGui.QTextLayout(text, font)
    opt = QtGui.QTextOption()
    opt.setWrapMode(QtGui.QTextOption.WrapAtWordBoundaryOrAnywhere)
    lay.setTextOption(opt)
    lay.beginLayout()
    first = lay.createLine()
    first.setLineWidth(width)
    second = lay.createLine()
    lay.endLayout()
    n = first.textLength()
    if not second.isValid():
        return text
    return text[:n].rstrip() + "\n" + QtGui.QFontMetrics(font).elidedText(text[n:], QtCore.Qt.ElideRight, width)


class PartCard(QtWidgets.QFrame):
    """Thẻ nhỏ: ô chọn xuất + ảnh xem trước + tên linh kiện. Bấm vào để phóng to."""
    clicked = QtCore.Signal()
    toggled = QtCore.Signal()

    def __init__(self, b: Built):
        super().__init__()
        self.b = b
        self.setObjectName("partCard")
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setFixedWidth(CARD[0] + 16)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        v.setSpacing(4)
        img = QtWidgets.QLabel()
        img.setFixedSize(*CARD)
        img.setAlignment(QtCore.Qt.AlignCenter)
        if b.image is not None:
            img.setPixmap(QtGui.QPixmap.fromImage(b.image).scaled(
                *CARD, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
        else:
            img.setText("—")
        v.addWidget(img, 0, QtCore.Qt.AlignHCenter)
        self.img = img
        self.thumb_style = (default_name(), True)     # (vật liệu, tô theo độ sâu) để vẽ lại ảnh khi đổi màu
        self.color = PaletteButton(b.color)
        self.color.setEnabled(not b.error)
        self.color.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.color.changed.connect(self._paint)
        v.addWidget(self.color)
        foot = QtWidgets.QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        foot.setSpacing(4)
        self.chk = QtWidgets.QCheckBox()
        self.chk.setChecked(b.selected and not b.error)
        self.chk.setEnabled(not b.error)
        self.b.selected = self.chk.isChecked()
        self.chk.toggled.connect(self._on_check)
        foot.addWidget(self.chk, 0, QtCore.Qt.AlignTop)
        self.title = QtWidgets.QLabel()
        self.title.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop)
        self.title.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)     # xuống dòng ở two_lines
        self.title.setFixedHeight(2 * self.title.fontMetrics().lineSpacing() + 2)     # tên dài không đẩy nút màu đè lên ảnh
        foot.addWidget(self.title, 1)
        v.addLayout(foot)
        self.refresh()

    def _paint(self, _=None):
        self.b.color = self.color.color
        self.repaint_thumb()

    def repaint_thumb(self):
        repaint_cards([self])

    def show_image(self):
        if self.b.image is not None:
            self.img.setPixmap(QtGui.QPixmap.fromImage(self.b.image).scaled(
                *CARD, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))

    def _on_check(self, on: bool):
        self.b.selected = on
        self._apply_border()
        self.toggled.emit()

    def _apply_border(self):
        theme.set_prop(self, state=_state_name(self.b))

    def set_selected(self, on: bool):
        if self.chk.isEnabled():
            self.chk.setChecked(on)

    def refresh(self):
        name = self.b.name or self.b.part.name
        self.title.setText(two_lines(name, self.title.font(), CARD[0] - 24))
        self._apply_border()
        msgs = [i for i in _own(self.b.model) if i.level in ("error", "warning")] if self.b.model else []
        tip = [name, _info(self.b)] + [f"{i.icon} {tr(i.message)}" for i in msgs[:5]]
        self.setToolTip("\n".join(tip + [tr("Bấm để phóng to")]))

    def mouseReleaseEvent(self, e):
        if e.button() == QtCore.Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            if not self.chk.geometry().contains(e.position().toPoint()):
                self.clicked.emit()


def repaint_cards(cards: list["PartCard"]):
    """Vẽ lại ảnh nhiều thẻ 1 lượt: tạo khung vẽ offscreen rất tốn, tạo 1 lần cho cả nhóm cùng kiểu."""
    groups: dict[tuple, list] = {}
    for card in cards:
        groups.setdefault(card.thumb_style, []).append(card)
    for style, group in groups.items():
        render_thumbs([c.b for c in group], *style)
        for card in group:
            card.show_image()


class PartDialog(MinimizableDialog):
    """Phóng to 1 linh kiện: hình 3D xoay được, đổi tên file, vật liệu, xem lỗi."""

    def __init__(self, parent, b: Built, issue=None):
        super().__init__(parent)
        self.b = b
        self.setWindowTitle(b.name or b.part.name)
        self.resize(1100, 750)
        v = QtWidgets.QVBoxLayout(self)
        self.plotter = None
        if b.verts is not None:
            center = (b.verts.min(axis=0) + b.verts.max(axis=0)) / 2
            self.plotter, self.nav = make_plotter(self, lambda: tuple(center))
            mesh, edges = poly_and_edges(b.verts, b.tris)
            mesh.cell_data["rgb"] = face_colors(b.labels, b.model_colors, b.material, True, b.color)
            self.mesh = mesh
            actor = self.plotter.add_mesh(mesh, scalars="rgb", rgb=True, smooth_shading=False, specular=0.25,
                                          ambient=0.15, show_scalar_bar=False)
            self.plotter.add_mesh(edges, color="#111111", line_width=1.5)
            bar = make_view_bar(self.plotter)
            self.faces = FaceMeasure(self.plotter, lambda: [Target(actor, b.verts, b.tris)])      # đo giữa 2 mặt
            bar.addSeparator()
            bar.addAction(self.faces.action)
            v.addWidget(bar)
            v.addWidget(self.faces.label)
            v.addWidget(self.plotter.interactor, 1)
            set_view(self.plotter, zoom=1.2)
            if issue is not None and b.model is not None:
                self._mark_issue(issue)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(tr("Tên file STEP (không gồm .step)")))
        self.edit = QtWidgets.QLineEdit(b.name or b.part.name)
        row.addWidget(self.edit, 1)
        info = QtWidgets.QLabel()
        if not b.error:
            row.addWidget(QtWidgets.QLabel(tr("Vật liệu")))
            box = MaterialBox(b.material, b.mat_cad, locked=b.in_asm)

            def pick(_):
                b.material = box.currentData()
                info.setText(_info(b))
            box.currentIndexChanged.connect(pick)
            row.addWidget(box)
            row.addWidget(QtWidgets.QLabel(tr("Màu")))
            colors = PaletteButton(b.color)

            def paint(_):
                b.color = colors.color
                if self.plotter is not None:
                    self.mesh.cell_data["rgb"] = face_colors(b.labels, b.model_colors, b.material, True, b.color)
                    self.plotter.render()
            colors.changed.connect(paint)
            row.addWidget(colors)
        v.addLayout(row)
        info.setText(_info(b))
        info.setWordWrap(True)
        v.addWidget(info)
        if b.model:
            for i in [i for i in _own(b.model) if i.level in ("error", "warning")][:5]:
                m = QtWidgets.QLabel(f"{i.icon} {tr(i.message)}")
                m.setWordWrap(True)
                theme.set_prop(m, tone="error" if i.level == "error" else "warning")
                v.addWidget(m)
        close = QtWidgets.QPushButton(tr("Đóng"))
        close.clicked.connect(self.accept)
        v.addWidget(close, 0, QtCore.Qt.AlignRight)

    def _mark_issue(self, issue):
        """Mũi tên đỏ tại từng vị trí của lỗi, dời camera tới vị trí đầu tiên."""
        import pyvista as pv
        from ..core.model import issue_points_3d
        pts = issue_points_3d(self.b.model, issue)
        if not pts:
            return
        bd = self.mesh.bounds
        L = float(np.clip(0.08 * max(bd[1] - bd[0], bd[3] - bd[2]), 8.0, 40.0))
        o = np.array((-0.45, -0.6, 1.2))
        for k, (x, y, z, back) in enumerate(pts):
            d = o * np.array((1, 1, -1 if back else 1)) / np.linalg.norm(o)
            arrow = pv.Arrow(start=np.array((x, y, z)) + d * L, direction=-d, scale=L, tip_length=0.35,
                             tip_radius=0.13, shaft_radius=0.045)
            self.plotter.add_mesh(arrow, color="#ff2020", name=f"_mark{k}", pickable=False,
                                  smooth_shading=True, render=False, reset_camera=False)
        x, y, z, _ = pts[0]
        cam = self.plotter.camera
        cam.position = tuple(np.array(cam.position) + (np.array((x, y, z)) - np.array(cam.focal_point)))
        cam.focal_point = (x, y, z)
        self.plotter.render()

    def done(self, r):
        self.b.name = self.edit.text().strip()
        if self.plotter is not None:
            try:
                self.plotter.close()
            except Exception:
                pass
        super().done(r)


class CardGrid(QtWidgets.QScrollArea):
    """Lưới thẻ nhỏ, số cột tự theo bề rộng."""

    def __init__(self, cards: list[PartCard]):
        super().__init__()
        self.cards, self.cols = cards, 0
        self.setWidgetResizable(True)
        host = QtWidgets.QWidget()
        self.grid = QtWidgets.QGridLayout(host)
        self.grid.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        self.setWidget(host)
        self._arrange()

    def _arrange(self):
        cols = max(1, (self.viewport().width() - 10) // (CARD[0] + 22))
        if cols == self.cols:
            return
        self.cols = cols
        for k, card in enumerate(self.cards):
            self.grid.addWidget(card, k // cols, k % cols)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._arrange()


class BatchDialog(MinimizableDialog):
    """Xem trước: bộ lắp ghép hiện lớn, linh kiện là các thẻ nhỏ. 'Xuất STEP' theo phạm vi đã chọn:
    chỉ bản lắp ráp (mặc định), chỉ linh kiện đã tích chọn, hoặc toàn bộ."""

    RELANG = 2          # mã đóng: người dùng đổi ngôn ngữ, cửa sổ chính mở lại hộp thoại bằng ngôn ngữ mới
    SWITCH = 3          # mã đóng: chọn bộ lắp ráp khác (chosen_set), mở lại hộp thoại với bộ đó
    STACK = 5           # mã đóng: chồng bộ này lên bộ kia / xoá bộ chồng (stack_request), cửa sổ chính dựng rồi mở lại
    RELOAD = 4          # mã đóng: người dùng bấm cập nhật sau khi CAD lưu DXF, cửa sổ chính đọc lại và mở lại hộp thoại

    def __init__(self, parent, title: str, items: list[Built],
                 asm: Assembly | None = None, asm_name: str = "lapghep", note: str = "", base=None,
                 sets: list[str] | None = None, current: int = 0, stacks: list | None = None):
        super().__init__(parent)
        self.stacks = stacks or []           # công thức các bộ chồng đang có trong `sets`
        self.stack_request = None            # StackDialog đã bấm Dựng / Xoá
        self.base_model = base
        self.items = items
        self.asm = asm if asm is not None and asm.parts else None
        self.view = None
        self._sized = False
        self.renames: list[dict] = []        # đổi tên vật liệu trong lúc xem, cửa sổ chính cập nhật theo
        self.setWindowTitle(tr("Xuất hàng loạt – xem trước 3D"))
        self.resize(1500, 900)
        self.setWindowState(QtCore.Qt.WindowMaximized)
        lay = QtWidgets.QVBoxLayout(self)
        if items or self.asm is None:
            text = tr("{file}: {n} linh kiện. Bấm vào hình nhỏ để phóng to. Viền đỏ: có lỗi, viền vàng: có cảnh báo.",
                      file=title, n=len(items))
        else:                                # chỉ có bộ lắp ghép: không có hình nhỏ nào để bấm
            text = tr("{file}: bộ lắp ghép có {n} linh kiện.", file=title, n=len(self.asm.parts))
        head = QtWidgets.QLabel(text)
        theme.set_prop(head, role="heading")
        top = QtWidgets.QHBoxLayout()
        top.addWidget(head, 1)
        self.chosen_set = current
        self.cb_set = None
        if sets and len(sets) > 1:           # bản vẽ có nhiều khung 'lapghep'
            top.addWidget(QtWidgets.QLabel(tr("Bộ lắp ráp:")))
            self.cb_set = QtWidgets.QComboBox()
            self.cb_set.addItems(sets)
            self.cb_set.setCurrentIndex(current)
            self.cb_set.setMinimumWidth(180)
            self.cb_set.currentIndexChanged.connect(self._switch_set)
            top.addWidget(self.cb_set)
            made = {s.name for s in self.stacks}
            self.drawn_sets = [n for n in sets if n not in made]
            self.b_stack = QtWidgets.QPushButton(tr("Chồng bộ…"))
            self.b_stack.setToolTip(tr("Chồng bộ này lên bộ kia thành 1 bộ mới (hoặc sửa / xoá bộ chồng đang xem)"))
            self.b_stack.setEnabled(len(self.drawn_sets) > 1)
            self.b_stack.clicked.connect(self._stack)
            top.addWidget(self.b_stack)
        top.addWidget(QtWidgets.QLabel(tr(" Ngôn ngữ / 语言: ")))
        self.cb_lang = QtWidgets.QComboBox()
        for code, name in LANGS:
            self.cb_lang.addItem(name, code)
        self.cb_lang.setCurrentIndex(max(0, self.cb_lang.findData(get_lang())))
        self.cb_lang.currentIndexChanged.connect(lambda _: self.done(self.RELANG))
        top.addWidget(self.cb_lang)
        lay.addLayout(top)
        self.banner = QtWidgets.QFrame()          # DXF vừa được CAD lưu: chờ người dùng bấm cập nhật
        self.banner.setObjectName("reloadBar")
        brow = QtWidgets.QHBoxLayout(self.banner)
        brow.setContentsMargins(8, 4, 8, 4)
        brow.setSpacing(8)
        brow.addWidget(QtWidgets.QLabel(tr("Phát hiện bản vẽ đã bị sửa đổi")))
        self.btn_update = QtWidgets.QPushButton(tr("Cập nhật bản vẽ"))
        self.btn_update.setToolTip(tr("Đọc lại file DXF và dựng lại bản xem trước 3D"))
        self.btn_update.clicked.connect(lambda: self.done(self.RELOAD))
        brow.addWidget(self.btn_update)
        brow.addStretch(1)                        # nút nằm sát ngay cạnh thông báo
        self.banner.setVisible(False)
        lay.addWidget(self.banner)
        if note:                         # khung 'xuatbanve' đã chọn / bỏ những gì
            info = QtWidgets.QLabel(note)
            info.setWordWrap(True)
            theme.set_prop(info, tone="warning" if "⚠" in note else "info", weight="bold")
            lay.addWidget(info)

        self.tabs = None
        self.editor = None
        # thẻ linh kiện nào cũng nằm trong bộ lắp ghép thì dùng chung vật liệu + màu (lấy theo bộ lắp ghép)
        self.links = link_asm_parts(items, self.asm.parts) if self.asm else [[] for _ in items]
        for b, linked in zip(items, self.links):
            if linked:
                b.material = linked[0].material
                b.mat_cad = linked[0].mat_cad
                b.in_asm = True
        self.cards = [PartCard(b) for b in items]
        recolored = []
        for card, linked in zip(self.cards, self.links):
            card.clicked.connect(lambda c=card: self._enlarge(c))
            card.color.changed.connect(lambda _, c=card: self._push(c, "color"))
            if linked and linked[0].color != card.b.color:
                card.b.color = linked[0].color
                card.color.set_color(card.b.color)
                recolored.append(card)
        repaint_cards(recolored)
        if asm is not None and asm.parts:
            split = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
            self.view = AssemblyView(asm, asm_name)
            split.addWidget(self.view)
            editor = AssemblyEditor(asm, self.view)
            need = editor.needed_width() + 40                 # + lề hộp thoại -> bảng không bị cắt, không cuộn ngang
            # màn hình nhỏ (1366 px, hoặc 1920 px phóng 125%): bảng hẹp lại và cuộn ngang, cửa sổ không tràn ra ngoài
            room = self.screen().availableGeometry().width() - VIEW_MIN_W - STRIP - 40
            need = max(min(need, room), PANEL_MIN_W)
            editor.setMinimumWidth(min(need, PANEL_MIN_W))
            if items:
                tabs = QtWidgets.QTabWidget()
                tabs.addTab(editor, tr("Lắp ghép"))
                tabs.addTab(CardGrid(self.cards), tr("Linh kiện ({n})", n=len(items)))
                panel = self.tabs = tabs
            else:
                panel = editor
            split.addWidget(self._side_panel(panel, need))
            split.setStretchFactor(0, 1)
            split.setSizes([1900 - need, need])
            split.setCollapsible(1, False)
            self.split, self.editor = split, editor
            editor.materials_renamed.connect(self._materials_renamed)
            editor.edited.connect(self._pull)
            self.view.bar.bg.changed.connect(lambda _: self._repaint_thumbs())
            hidden = str(QtCore.QSettings("jig2d3d", "jig2d3d").value("panel_hidden", "false")).lower() == "true"
            self.set_panel_visible(not hidden)
            lay.addWidget(split, 1)
        else:
            lay.addWidget(CardGrid(self.cards), 1)

        row = QtWidgets.QHBoxLayout()
        self.lbl = QtWidgets.QLabel()
        self.lbl.setWordWrap(True)                    # màn hình 1366 px: chữ xuống dòng, hàng nút không tràn ra ngoài
        row.addWidget(self.lbl, 1)

        def show_errors():
            sel_items = [b for b in items if b.selected]
            n_sel = len(sel_items)
            n = sum(1 for b in sel_items if b.error or (b.model and b.model.errors)) + (
                1 if asm is not None and asm.errors else 0)
            prefix = tr("Đã chọn {k}/{n} linh kiện", k=n_sel, n=len(items)) + " · " if items else ""
            tail = tr("Có {n} linh kiện còn lỗi.", n=n) if n else tr("Không có linh kiện nào còn lỗi.")
            warn = sum(_state_name(b) == "warning" for b in items)
            if warn:
                tail += " " + tr("{n} linh kiện có cảnh báo.", n=warn)
            self.lbl.setText(prefix + tail)
            theme.set_prop(self.lbl, tone="error" if n else "success", weight="bold")

        def list_errors():
            rows, src = [], []                         # rows: (linh kiện, layer, vị trí, nội dung); src: (Built, Issue)
            for b in items:
                nm = b.name or b.part.name
                if b.error:
                    rows.append((nm, "", "", tr("Không dựng được 3D: {e}", e=b.error)))
                    src.append((b, None))
                for i in (b.model.errors if b.model else []):
                    pos = f"({i.where[0]:.1f}, {i.where[1]:.1f})" if i.where is not None else ""
                    rows.append((nm, i.layer, pos, tr(i.message)))
                    src.append((b, i))
            if asm is not None:
                for i in asm.errors:
                    pos = f"({i.where[0]:.1f}, {i.where[1]:.1f})" if i.where is not None else ""
                    rows.append((tr("Bản lắp ráp"), i.layer, pos, tr(i.message)))
                    src.append((None, None))
            dlg = QtWidgets.QDialog(self)
            dlg.setWindowTitle(tr("Danh sách lỗi"))
            dlg.resize(900, 420)
            v = QtWidgets.QVBoxLayout(dlg)
            tbl = QtWidgets.QTableWidget(len(rows), 4)
            tbl.setHorizontalHeaderLabels([tr("Linh kiện"), tr("Layer"), tr("Vị trí (X, Y) mm"), tr("Lỗi")])
            for r, row in enumerate(rows):
                for c, txt in enumerate(row):
                    tbl.setItem(r, c, QtWidgets.QTableWidgetItem(str(txt)))
            tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
            tbl.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
            tbl.horizontalHeader().setStretchLastSection(True)
            tbl.resizeColumnsToContents()
            tbl.setWordWrap(True)
            v.addWidget(tbl)
            v.addWidget(QtWidgets.QLabel(tr("Bấm đúp vào một dòng để mở linh kiện đó, mũi tên đỏ chỉ đúng chỗ lỗi.")))

            def open_row(r, _c):
                b, iss = src[r]
                if b is not None:
                    run_dialog(PartDialog(dlg, b, iss))
            tbl.cellDoubleClicked.connect(open_row)
            dlg.exec()

        for card in self.cards:
            card.toggled.connect(show_errors)
        show_errors()
        if self.editor is not None:
            self.editor.issues_changed.connect(show_errors)
        b_err = QtWidgets.QPushButton(tr("Xem lỗi"))
        b_err.clicked.connect(list_errors)
        row.addWidget(b_err)
        if items:
            b_all = QtWidgets.QPushButton(tr("Chọn tất cả"))
            b_all.clicked.connect(lambda: [c.set_selected(True) for c in self.cards])
            b_ok = QtWidgets.QPushButton(tr("Bỏ chọn lỗi"))
            b_ok.clicked.connect(lambda: [c.set_selected(not (c.b.error or (c.b.model and c.b.model.errors)))
                                          for c in self.cards])
            row.addWidget(b_all)
            row.addWidget(b_ok)
        row.addWidget(QtWidgets.QLabel(tr("Phạm vi STEP:")))
        self.cb_scope = QtWidgets.QComboBox()
        if self.asm is not None:                      # mục đầu là mặc định, không nhớ lựa chọn lần trước
            self.cb_scope.addItem(tr("Chỉ bản lắp ráp"), "asm")
        self.cb_scope.addItem(tr("Chỉ linh kiện đã tích chọn"), "parts")
        self.cb_scope.addItem(tr("Toàn bộ"), "all")
        self.cb_scope.setMinimumWidth(max(self.cb_scope.fontMetrics().horizontalAdvance(self.cb_scope.itemText(i))
                                          for i in range(self.cb_scope.count())) + 70)
        row.addWidget(self.cb_scope)
        if self.base_model is not None and getattr(self.base_model, "path", ""):
            b_save = QtWidgets.QPushButton(tr("Lưu trạng thái"))
            b_save.setToolTip(tr("Lưu mọi thông số đã điền (vật liệu, tên thay thế, bảng phụ, thời gian gia công, lỗi đã bỏ qua…) "
                                 "vào 1 file cạnh bản vẽ. Lần sau mở bản vẽ sẽ được hỏi có khôi phục để làm tiếp."))
            b_save.clicked.connect(self._save_state)
            b_save.setShortcut(QtGui.QKeySequence("Ctrl+S"))
            b_save.setToolTip(b_save.toolTip() + "  (Ctrl+S)")
            row.addWidget(b_save)
        ok = QtWidgets.QPushButton(tr("Xuất STEP"))
        theme.set_prop(ok, primary=True)
        ok.setAutoDefault(False)
        ok.clicked.connect(self.accept)
        cancel = QtWidgets.QPushButton(tr("Đóng"))
        cancel.setToolTip(tr("Đóng cửa sổ này, không xuất file. Thông số đã điền vẫn được giữ cho lần mở sau."))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        if self.view is not None:                     # 3 nút xuất riêng nhau: STEP không kèm PDF
            self.btn_views = QtWidgets.QPushButton(tr("Xuất hình chiếu đứng"))
            self.btn_views.setToolTip(tr("DXF mỗi linh kiện 1 block, kéo lên / xuống trong CAD để đổi chiều cao"))
            self.btn_views.clicked.connect(self.view.export_views)
            self.btn_pdf = QtWidgets.QPushButton(tr("Xuất PDF"))
            self.btn_pdf.setToolTip(tr("PDF xuất đúng mức tách đang chọn"))
            self.btn_pdf.clicked.connect(self.view.export_pdf)
            row.addWidget(self.btn_views)
            row.addWidget(self.btn_pdf)
        self.btn_step = ok
        row.addWidget(ok)
        row.addWidget(cancel)
        lay.addLayout(row)
        # Enter trong ô khoảng cách không được vô tình bấm nút nào
        for btn in self.findChildren(QtWidgets.QPushButton):
            btn.setAutoDefault(False)

    def showEvent(self, e):
        super().showEvent(e)
        if self.view is not None and not self._sized:      # chia lại theo bề rộng thật: đủ chỗ thì bảng không cuộn ngang
            self._sized = True
            QtCore.QTimer.singleShot(0, self, lambda: self.set_panel_visible(not self.panel.isHidden()))

    def keyPressEvent(self, e):
        """Esc chỉ thoát ô đang gõ: đóng nhầm cả cửa sổ thì phải đọc và dựng lại từ đầu (hàng chục giây)."""
        if e.key() == QtCore.Qt.Key_Escape:
            w = self.focusWidget()
            if isinstance(w, (QtWidgets.QLineEdit, QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)):
                w.clearFocus()
            e.accept()
            return
        super().keyPressEvent(e)

    def _side_panel(self, panel: QtWidgets.QWidget, need: int) -> QtWidgets.QWidget:
        """Bảng bên phải kèm dải nút cao hết khung: ▶ thu bảng vào, ◀ mở ra."""
        self.panel, self.panel_need = panel, need
        self.side = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.side)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.btn_panel = QtWidgets.QPushButton()
        self.btn_panel.setFixedWidth(STRIP)
        self.btn_panel.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Expanding)
        self.btn_panel.setStyleSheet("padding: 0; font-size: 22px;")
        self.btn_panel.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_panel.clicked.connect(lambda: self.set_panel_visible(self.panel.isHidden(), remember=True))
        row.addWidget(self.btn_panel)
        row.addWidget(panel, 1)
        return self.side

    def set_panel_visible(self, on: bool, remember: bool = False):
        self.panel.setVisible(on)
        self.btn_panel.setText("▶" if on else "◀")
        self.btn_panel.setToolTip(tr("Thu gọn bảng") if on else tr("Mở bảng"))
        if on:
            want = self.panel_need + STRIP + 4
            self.side.setMaximumWidth(16777215)          # QWIDGETSIZE_MAX
            self.side.setMinimumWidth(min(self.panel_need, PANEL_MIN_W) + STRIP + 4)
            total = sum(self.split.sizes())
            if total > want:
                self.split.setSizes([total - want, want])
        else:
            self.side.setMinimumWidth(STRIP)
            self.side.setMaximumWidth(STRIP)
            total = sum(self.split.sizes()) or 1900      # trả chỗ trống cho hình 3D
            self.split.setSizes([total - STRIP, STRIP])
        if remember:
            QtCore.QSettings("jig2d3d", "jig2d3d").setValue("panel_hidden", not on)

    def _materials_renamed(self, renames: dict):
        for b in self.items:
            b.material = renames.get(b.material, b.material)
        for card in self.cards:
            card.thumb_style = (renames.get(card.thumb_style[0], card.thumb_style[0]), card.thumb_style[1])
            card.refresh()
        self.renames.append(renames)

    def _repaint_thumbs(self):
        repaint_cards(self.cards)

    def _push(self, card: PartCard, attr: str):
        """Vật liệu / màu đổi ở thẻ -> áp cho linh kiện tương ứng trong bộ lắp ghép (bảng, 3D, PDF)."""
        linked = self.links[self.cards.index(card)]
        if linked and self.editor is not None:
            self.editor.set_values(linked, **{attr: getattr(card.b, attr)})
            self._pull()                     # thẻ khác cùng chi tiết đó cũng đổi theo

    def _pull(self):
        """Vật liệu / màu đổi ở bảng lắp ghép -> thẻ linh kiện tương ứng đổi theo."""
        recolored = []
        for card, linked in zip(self.cards, self.links):
            if not linked:
                continue
            for attr in ("material", "color"):
                values = {getattr(p, attr) for p in linked}
                if len(values) != 1 or getattr(card.b, attr) in values:
                    continue                 # các lần chèn đang khác nhau thì thẻ giữ nguyên
                setattr(card.b, attr, values.pop())
                if attr == "color":
                    card.color.set_color(card.b.color)
                    recolored.append(card)
                card.refresh()
        repaint_cards(recolored)

    def _enlarge(self, card: PartCard):
        before, material, bg = card.b.color, card.b.material, view_bg()
        run_dialog(PartDialog(self, card.b))
        if view_bg() != bg:
            self._repaint_thumbs()
        if card.b.color != before:
            card.color.set_color(card.b.color)
            card.repaint_thumb()
            self._push(card, "color")
        if card.b.material != material:
            self._push(card, "material")
        card.refresh()

    def names(self) -> list[str]:
        """Tên file cuối cùng (đã làm sạch, không trùng), theo thứ tự linh kiện."""
        raw = [safe_name(b.name or b.part.name) or b.part.default for b in self.items]
        return unique_names(raw)

    def export_plan(self) -> tuple[list, Assembly | None]:
        """([(linh kiện, tên file)], bộ lắp ghép cần ghi hoặc None) theo phạm vi đang chọn.

        'Linh kiện' là các thẻ nhỏ; bản vẽ không có thẻ nào (chỉ có khung lắp ghép) thì là các dòng trong
        bảng lắp ghép. 'Toàn bộ' bỏ qua mọi ô tích."""
        scope = self.cb_scope.currentData()
        everything = scope == "all"
        asm = self.asm
        if asm is not None and everything:
            asm = dataclasses.replace(asm, parts=[dataclasses.replace(p, shown=True) for p in asm.parts])
        if scope == "asm":
            return [], asm if any(p.shown for p in asm.parts) else None
        if self.items:
            files = [(b, nm) for b, nm in zip(self.items, self.names())
                     if (b.selected or everything) and b.model is not None and not b.error]
        else:
            files = asm_part_files([p for p in asm.parts if p.shown]) if asm is not None else []
        return files, asm if everything else None

    def view_state(self) -> tuple:
        """(phạm vi xuất, mức tách, thẻ đang mở) để mở lại y như cũ sau khi đổi ngôn ngữ."""
        return (self.cb_scope.currentData(), self.view.sl.value() if self.view else None,
                self.tabs.currentIndex() if self.tabs else None)

    def _save_state(self):
        """Lưu bản trạng thái tạm thời cạnh file DXF (core/snapshot.py)."""
        from ..core import snapshot
        ui = {"bo": self.cb_set.currentText() if self.cb_set is not None else "",
              "muc_tach": self.view.sl.value() if self.view else None,
              "pham_vi": self.cb_scope.currentData()}
        try:
            path = snapshot.save_snapshot(self.base_model.path, ui)
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), tr("Không lưu được trạng thái:\n{e}", e=why(e)))
            return
        msg = tr("Đã lưu trạng thái hiện tại")
        if self.editor is not None:                 # hiện ở danh sách thông báo, tự mất sau 3 giây
            self.editor.flash(msg)
        else:
            QtWidgets.QToolTip.showText(self.mapToGlobal(self.rect().center()), msg, self, QtCore.QRect(), 3000)

    def restore_state(self, state: tuple):
        scope, explode, tab = state
        self.cb_scope.setCurrentIndex(max(0, self.cb_scope.findData(scope)))
        if self.view is not None and explode is not None:
            self.view.sl.setValue(explode)
        if self.tabs is not None and tab is not None:
            self.tabs.setCurrentIndex(tab)

    def show_changed(self):
        """Cửa sổ chính báo DXF vừa được lưu xong: hiện thông báo kèm nút cập nhật."""
        self.banner.setVisible(True)

    def _switch_set(self, index: int):
        self.chosen_set = index
        self.done(self.SWITCH)

    def _stack(self):
        from .stack_dialog import StackDialog
        dlg = StackDialog(self, self.drawn_sets, self.stacks, self.cb_set.currentText())
        if dlg.exec() == QtWidgets.QDialog.Accepted:
            self.stack_request = dlg
            self.done(self.STACK)

    def done(self, r):
        if self.view is not None:
            self.view.close_plotter()
        super().done(r)
