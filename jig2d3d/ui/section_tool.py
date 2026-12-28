"""Mặt cắt X / Y / Z của khung xem trước bộ lắp ghép: cắt bỏ nửa bộ ở 1 vị trí và tô kín chỗ bị cắt.

Khối 3D không bị sửa: card màn hình chỉ thôi vẽ nửa bị bỏ (mặt phẳng cắt gắn vào từng mapper) nên kéo mặt cắt vẫn
mượt. Phần tô kín (`cut_faces`) tính riêng cho những linh kiện mặt cắt đi qua, gộp thành 1 vật thể."""
from __future__ import annotations

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..i18n import tr
from . import theme
from .drag_arrow import DragArrow

AXES = ("X", "Y", "Z")
TIPS = {"X": "Cắt bộ jig bằng mặt phẳng vuông góc trục X (nhìn từ Trái / Phải). Bấm lại để tắt.",
        "Y": "Cắt bộ jig bằng mặt phẳng vuông góc trục Y (nhìn từ Trước / Sau). Bấm lại để tắt.",
        "Z": "Cắt bộ jig bằng mặt phẳng nằm ngang (nhìn từ Trên / Dưới). Bấm lại để tắt."}
NUDGE = 3.7e-4         # mặt cắt trùng khít 1 mặt phẳng của khối thì tiết diện không xác định: luôn lệch đi 1 chút
LINE = "#0b0d10"


def cut_loops(verts, tris, axis: int, at: float) -> tuple[list, np.ndarray]:
    """Các vòng kín (n, 2) của tiết diện và mọi đoạn nét (m, 2, 2), theo 2 trục còn lại.
    Nối theo cạnh lưới chung của 2 tam giác kề nhau nên không phải dò điểm trùng bằng dung sai."""
    side = verts[:, axis] > at
    up = side[tris]
    hit = up.any(1) & ~up.all(1)
    t, up = tris[hit], up[hit]
    if not len(t):
        return [], np.zeros((0, 2, 2))
    # xoay mỗi tam giác để đỉnh nằm riêng 1 phía đứng đầu: mặt cắt đi qua cạnh 0-1 và 0-2
    alone = np.where(up.sum(1) == 1, up.argmax(1), up.argmin(1))
    rows = np.arange(len(t))
    a, b, c = (t[rows, (alone + k) % 3] for k in range(3))
    flip = ~side[a]                            # mọi đoạn cùng 1 chiều quanh khối
    b, c = np.where(flip, c, b), np.where(flip, b, c)
    uv = [k for k in range(3) if k != axis]
    n = len(verts)

    def cross(p, q):
        p, q = np.minimum(p, q), np.maximum(p, q)        # 2 tam giác kề nhau phải ra đúng 1 điểm
        k = (at - verts[p, axis]) / (verts[q, axis] - verts[p, axis])
        return p.astype(np.int64) * n + q, verts[p][:, uv] + k[:, None] * (verts[q][:, uv] - verts[p][:, uv])
    (ka, pa), (kb, pb) = cross(a, b), cross(a, c)
    after: dict[int, list[int]] = {}
    for i, key in enumerate(ka.tolist()):
        after.setdefault(key, []).append(i)
    ends, used, loops = kb.tolist(), np.zeros(len(t), bool), []
    for i in range(len(t)):
        if used[i]:
            continue
        chain, j = [], i
        while j is not None:
            used[j] = True
            chain.append(j)
            j = next((x for x in after.get(ends[j], ()) if not used[x]), None)
        if len(chain) > 2:                     # lưới hở (STEP mua ngoài) thì nối thẳng 2 đầu
            loops.append(pa[chain])
    return loops, np.stack([pa, pb], axis=1)


def welded(mesh) -> tuple[np.ndarray, np.ndarray]:
    """Đỉnh và tam giác của lưới, gộp các đỉnh trùng chỗ (khối STEP: mỗi mặt có đỉnh riêng)."""
    v = np.asarray(mesh.points, float)
    _, first, same = np.unique(np.round(v, 5), axis=0, return_index=True, return_inverse=True)
    t = same.reshape(-1)[mesh.faces.reshape(-1, 4)[:, 1:]]
    return v[first], t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 2] != t[:, 0])]


def _signed_area(p) -> float:
    q = np.roll(p, -1, axis=0)
    return float((p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]).sum()) / 2


def cut_faces(verts, tris, axis: int, at: float):
    """Tiết diện của lưới tại toạ độ `at` trên trục (0, 1, 2): (đỉnh, tam giác tô kín, đoạn nét viền), điểm đều 3D;
    mặt cắt không đi qua thì None."""
    from manifold3d import CrossSection, triangulate
    loops, segs = cut_loops(verts, tris, axis, at)
    if not len(segs):
        return None
    if sum(_signed_area(p) for p in loops) < 0:          # CrossSection chỉ tô vòng ngược chiều kim đồng hồ
        loops = [p[::-1] for p in loops]
    polys = CrossSection(loops).to_polygons() if loops else []
    fill = np.asarray(triangulate(polys), int).reshape(-1, 3) if polys else np.zeros((0, 3), int)
    flat = np.vstack(polys) if polys else np.zeros((0, 2))
    return np.insert(flat, axis, at, axis=1), fill, np.insert(segs, axis, at, axis=2)


class SectionTool(QtCore.QObject):
    """items(): [(lưới riêng, actor khối, actor nét cạnh, màu, đang hiện)] theo thứ tự cố định.
    `actions` đặt lên thanh góc nhìn; `row` là hàng chỉnh vị trí cắt, chỉ hiện khi đang cắt."""
    changed = QtCore.Signal()

    def __init__(self, plotter, items):
        super().__init__(plotter.interactor)
        from vtkmodules.vtkCommonDataModel import vtkPlane
        self.plotter, self.items = plotter, items
        self.axis: int | None = None
        self.at = 0.0                          # toạ độ thật của mặt cắt trên trục đang chọn
        self.keep_low = True                   # giữ phía toạ độ nhỏ hơn mặt cắt
        self._at: dict[int, float] = {}        # vị trí đã chỉnh của từng trục
        self._range = (0.0, 0.0)
        self._plane = vtkPlane()
        self._clipped = False
        self._cuts: dict[tuple, tuple | None] = {}
        self._welded: dict[int, tuple] = {}    # theo id của lưới: ốc, chốt lặp lại dùng chung 1 lưới
        self.cap = self._outline = None        # actor mặt tô kín / nét viền
        self._cap_part = np.zeros(0, int)      # tam giác tô kín thứ i thuộc linh kiện nào

        self.actions: list[QtGui.QAction] = []
        for k, name in enumerate(AXES):
            act = QtGui.QAction(name, self)
            act.setCheckable(True)
            act.setToolTip(tr(TIPS[name]))
            act.toggled.connect(lambda on, k=k: self._toggled(k, on))
            self.actions.append(act)

        self.row = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(self.row)
        h.setContentsMargins(0, 0, 0, 0)
        self.label = QtWidgets.QLabel()
        h.addWidget(self.label)
        self.spin = QtWidgets.QDoubleSpinBox()
        self.spin.setDecimals(1)
        self.spin.setSuffix(" mm")
        self.spin.setKeyboardTracking(False)
        self.spin.setToolTip(tr("Khoảng cách từ mép trái / mép trước / đáy bộ jig tới mặt cắt"))
        h.addWidget(self.spin)
        self.btn_flip = QtWidgets.QPushButton(tr("Đảo chiều"))
        self.btn_flip.setToolTip(tr("Giữ lại nửa bên kia của mặt cắt"))
        self.btn_flip.setAutoDefault(False)
        self.btn_flip.clicked.connect(self.flip)
        h.addWidget(self.btn_flip)
        hint = QtWidgets.QLabel(tr("Kéo mũi tên đỏ trên hình để dời mặt cắt."))
        theme.set_prop(hint, role="muted")
        h.addWidget(hint)
        h.addStretch(1)
        self.row.hide()
        self.arrow = DragArrow(plotter)        # mũi tên kéo mặt cắt ngay trên hình
        self.arrow.moved.connect(self.move_to)
        self.spin.valueChanged.connect(lambda v: self.move_to(self._range[0] + v))

    # ------------------------------------------------------------------ thao tác
    def _toggled(self, k: int, on: bool):
        if on:
            for j, act in enumerate(self.actions):       # mỗi lúc 1 mặt cắt
                if j != k and act.isChecked():
                    act.blockSignals(True)
                    act.setChecked(False)
                    act.blockSignals(False)
            self.axis = k
            self._measure_range()
            lo, hi = self._range
            self.at = min(max(self._at.get(k, (lo + hi) / 2), lo), hi)
            cam = self.plotter.renderer.GetActiveCamera()
            look = cam.GetFocalPoint()[k] - cam.GetPosition()[k]
            self.keep_low = look <= 1e-9       # bỏ nửa phía người xem để thấy ngay mặt cắt
            self.label.setText(tr("Mặt cắt {axis}:", axis=AXES[k]))
        else:
            self.axis = None
        self.row.setVisible(on)
        self.changed.emit()

    def move_to(self, at: float):
        if self.axis is None:
            return
        lo, hi = self._range
        self.at = self._at[self.axis] = min(max(at, lo), hi)
        self.changed.emit()

    def flip(self):
        self.keep_low = not self.keep_low
        self.changed.emit()

    # ------------------------------------------------------------------ hiển thị
    def clip(self, actor):
        """Vật thể vẽ thêm (vùng chạm nhau) cũng bị cắt theo; dời mặt cắt thì tự theo, không phải gọi lại."""
        if self.axis is not None:
            actor.GetMapper().AddClippingPlane(self._plane)

    def _measure_range(self):
        """Bộ dài / rộng / cao tới đâu trên trục đang cắt, theo vị trí đang vẽ (kể cả mức tách); tâm bộ để đặt mũi tên."""
        b = np.array([np.reshape(m.bounds, (3, 2)) + np.reshape(a.GetPosition(), (3, 1)) for m, a, *_ in self.items()])
        lo, hi = (b[:, :, 0].min(axis=0), b[:, :, 1].max(axis=0)) if len(b) else (np.zeros(3), np.zeros(3))
        self._range = float(lo[self.axis]), float(hi[self.axis])
        self._middle = (lo + hi) / 2

    def _show_position(self):
        lo, hi = self._range
        self.spin.blockSignals(True)
        self.spin.setRange(0, hi - lo)
        self.spin.setValue(self.at - lo)
        self.spin.blockSignals(False)
        at = self._middle.copy()
        at[self.axis] = self.at
        self.arrow.show_at(self.axis, at)

    def refresh(self):
        """Áp mặt cắt theo vị trí, màu, trạng thái ẩn / hiện hiện tại của các khối. Không tự render."""
        for a in (self.cap, self._outline):
            if a is not None:
                self.plotter.remove_actor(a, render=False)
        self.cap = self._outline = None
        items, on = self.items(), self.axis is not None
        if on != self._clipped:
            for _, *actors, _, _ in items:
                for a in actors:
                    m = a.GetMapper()
                    m.AddClippingPlane(self._plane) if on else m.RemoveAllClippingPlanes()
            self._clipped = on
        if not on:
            self._cuts = {}
            self.arrow.hide()
            return
        k = self.axis
        self._measure_range()
        self.at = min(max(self.at, self._range[0]), self._range[1])
        self._show_position()
        at = self.at + NUDGE
        self._plane.SetOrigin(*(at if j == k else 0.0 for j in range(3)))
        self._plane.SetNormal(*((-1.0 if self.keep_low else 1.0) if j == k else 0.0 for j in range(3)))
        self._draw_cut(items, at)

    def _cut(self, mesh, axis: int, at: float):
        if not mesh.bounds[2 * axis] < at < mesh.bounds[2 * axis + 1]:
            return None
        if id(mesh) not in self._welded:
            self._welded[id(mesh)] = welded(mesh)
        return cut_faces(*self._welded[id(mesh)], axis, at)

    def _draw_cut(self, items, at: float):
        import pyvista as pv
        k, cuts = self.axis, {}
        pts, tris, rgb, part, segs, n = [], [], [], [], [], 0
        for i, (mesh, actor, _, color, shown) in enumerate(items):
            if not shown:
                continue
            pos = np.array(actor.GetPosition())
            key = (i, k, at - pos[k])          # chọn linh kiện, đổi màu: vị trí cắt không đổi, khỏi tính lại
            cuts[key] = cut = self._cuts[key] if key in self._cuts else self._cut(mesh, *key[1:])
            if cut is None:
                continue
            v, f, seg = cut
            if len(f):
                pts.append(v + pos)
                tris.append(f + n)
                rgb.append(np.tile(pv.Color(color).int_rgb, (len(f), 1)))
                part.append(np.full(len(f), i))
                n += len(v)
            segs.append(seg + pos)
        self._cuts = cuts
        kw = dict(render=False, reset_camera=False, lighting=False)
        if pts:
            f = np.vstack(tris)
            cap = pv.PolyData(np.vstack(pts), np.column_stack([np.full(len(f), 3), f]).ravel())
            cap.cell_data["rgb"] = np.vstack(rgb).astype(np.uint8)
            self._cap_part = np.concatenate(part)
            self.cap = self.plotter.add_mesh(cap, scalars="rgb", rgb=True, show_scalar_bar=False, pickable=True, **kw)
        if segs:
            p = np.vstack(segs).reshape(-1, 3)
            m = len(p) // 2
            wire = pv.PolyData(p, lines=np.column_stack([np.full(m, 2), np.arange(2 * m).reshape(-1, 2)]).ravel())
            self._outline = self.plotter.add_mesh(wire, color=LINE, line_width=2, pickable=False, **kw)
            m = self._outline.GetMapper()      # nét viền nằm đè lên mặt tô, không nhấp nháy
            m.SetResolveCoincidentTopologyToPolygonOffset()
            m.SetRelativeCoincidentTopologyLineOffsetParameters(-2, -2)

    def part_at(self, cell: int) -> int:
        """Bấm trúng tam giác thứ `cell` của mặt tô kín: số thứ tự linh kiện trong items()."""
        return int(self._cap_part[cell])
