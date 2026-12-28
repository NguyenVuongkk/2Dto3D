"""Các lối gọi lệnh tại chỗ của cửa sổ Thiết kế 3D (`DesignWindow` kế thừa `MenuMixin`): thanh nổi khi bấm vào mặt / cạnh / sketch, phím S,
phím cách, menu chuột phải, lặp lại lệnh vừa dùng; và các lệnh làm trên thứ đang chọn (sửa, ẩn, tạm tắt, xoá, lùi)."""
from __future__ import annotations

import time
from dataclasses import replace

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import part3d as p3
from ..i18n import tr
from .design3d_cmd import SHORTCUTS, VIEW_KEYS
from .design3d_popup import ContextBar, KeyBar
from .icons import load_icon

FACES_NOW = 30                                              # còn từng này mặt chưa rõ thì dò luôn 1 lần
ON_FLAT = ("extrude_cut", "hole", "refplane", "normal", "suppress")     # nút icon của thanh nổi theo thứ vừa bấm
ON_CURVED = ("fillet", "chamfer", "suppress")
ON_EDGE = ("fillet", "chamfer")
ON_PLANE = ("refplane", "normal", "hide")
ON_SKETCH = ("extrude", "extrude_cut", "revolve", "revolve_cut", "normal", "hide", "delete")
ON_STEP = ("suppress", "roll_before", "roll_end", "delete")


class MenuMixin:
    def _make_popups(self):
        self.context_bar = ContextBar(self.view.canvas)
        self.key_bar = KeyBar(self.view.canvas)
        self._maker_timer = QtCore.QTimer(self, interval=0)
        self._maker_timer.timeout.connect(self._find_makers)

    def hide_floats(self):
        self.context_bar.hide()
        self.key_bar.hide()

    # --- thứ đang chọn thuộc bước nào
    def face_maker(self, k: int, point=None):
        """Bước đã tạo ra mặt thứ k của khối đang hiện (None = không rõ)."""
        v = self.view.view
        if self._makers is None or self._makers[0] is not v:
            self._makers = v, {}
        memo = self._makers[1]
        if k not in memo:
            tri = v.verts[v.tris[int(np.flatnonzero(v.owner == k)[0])]]
            flat = v.planes[k]
            i = p3.maker(self.shown_items(), tuple(point if point is not None else tri.mean(axis=0) if flat is not None else tri[0]),
                         None if flat is None else tuple(flat[0]))
            memo[k] = self.part.get(i) if i else None
        return memo[k]

    def faces_of(self, i: str) -> list:
        """Các mặt của khối đang hiện do bước i tạo ra. Khối nhiều mặt thì dò dần ở `_find_makers`, trả trước những mặt đã biết."""
        v = self.view.view
        if v is None:
            return []
        known = self._makers[1] if self._makers is not None and self._makers[0] is v else {}
        left = [k for k in range(len(v.planes)) if k not in known]
        if len(left) > FACES_NOW:
            if not self._maker_timer.isActive():
                self._maker_timer.start()
            return [k for k, x in known.items() if x is not None and x.id == i]
        return [k for k in range(len(v.planes)) if getattr(self.face_maker(k), "id", None) == i]

    def _find_makers(self):
        """Dò tiếp vài mặt mỗi lượt rảnh để không khựng chuột; xong thì tô lại các mặt của bước đang rê / đang chọn."""
        v, end = self.view.view, time.perf_counter() + 0.008
        for k in range(len(v.planes) if v is not None else 0):
            self.face_maker(k)
            if time.perf_counter() > end:
                return
        self._maker_timer.stop()
        self._paint()
        self.view.render()

    def _plane_of_sel(self, what):
        """Hệ trục của mặt phẳng đang chọn; None nếu là mặt cong / thứ khác."""
        kind, v = what
        if kind == "plane":
            return self.view.plane_frame(v)
        flat = self.view.view.planes[v] if kind == "face" else None
        return p3.Frame(*flat) if flat is not None else None

    def sketches_on(self, frame) -> list:
        """Mọi sketch nằm trên cùng mặt phẳng, mới nhất trước."""
        out = []
        for s, f in self.body.sketches.values():
            c = float(f.n @ frame.n)
            if abs(c) > 1 - 1e-9 and abs(f.d - frame.d * c) < 1e-4:
                out.append(self.part.get(s.id) or s)
        return out[::-1]

    def edit_choices(self, what, point=None) -> list:
        """[bước hoặc sketch] sửa được khi bấm vào `what`: sketch nằm ngay trên mặt đó trước, rồi sketch và bước tạo ra mặt."""
        kind, v = what
        if kind in ("sketch", "step"):
            x = self.part.get(v)
            if x is None:
                return []
            return [x, self.part.get(x.sketch)] if isinstance(x, p3.Feature) and x.sketch else [x]
        if kind == "edge":
            return []
        frame = self._plane_of_sel(what)
        out = self.sketches_on(frame)[:4] if frame is not None else []
        if kind == "plane":
            return [*out, *([self.part.get(v)] if v not in p3.BASE else [])]
        f = self.face_maker(v, point)
        if f is not None:
            s = self.part.get(getattr(f, "sketch", "") or "")
            out += [s] if s is not None and s not in out else []
            out.append(f)
        return out

    def _named(self, what, point=None) -> list:
        """Nút có chữ cho thanh nổi / menu: (icon, chữ, chú thích, hàm)."""
        out = []
        for x in self.edit_choices(what, point):
            sketch = isinstance(x, p3.Sketch)
            out.append(("d3_edit_sketch" if sketch else x.icon, tr("Sửa {name}", name=x.name),
                        tr("Mở lại sketch này để sửa nét") if sketch else tr("Mở lại bảng thông số của bước này"), lambda i=x.id: self.edit_item(i)))
        return out

    def _keys_for(self, what) -> tuple:
        kind, v = what
        if kind == "face":
            return ON_FLAT if self.view.view.planes[v] is not None else ON_CURVED
        return {"edge": ON_EDGE, "plane": ON_PLANE, "sketch": ON_SKETCH, "step": ON_STEP}[kind]

    def _acts(self, keys) -> list:
        """QAction theo khoá, bỏ lệnh không có."""
        return [self.acts[k] for k in keys if k in self.acts]

    def show_context(self, pos, what, point=None):
        """Hiện thanh nổi cạnh con trỏ cho thứ vừa bấm."""
        keys, named = self._keys_for(what), self._named(what, point)
        if keys in (ON_FLAT, ON_PLANE):
            named.append(("d3_sketch", tr("Vẽ sketch mới"), tr("Vẽ sketch trên mặt này"), self.acts["sketch"].trigger))
        self.context_bar.open_at(pos, named, self._acts(keys))

    def cursor_px(self) -> QtCore.QPointF:
        """Con trỏ trong khung 3D (ở ngoài thì lấy giữa khung)."""
        c = self.view.canvas
        p = c.mapFromGlobal(QtCore.QPointF(QtGui.QCursor.pos()))
        return p if QtCore.QRectF(c.rect()).contains(p) else QtCore.QPointF(c.rect().center())

    def toggle_key_bar(self, kind: str, pos=None):
        """Phím S / phím cách: mở bảng nút tại con trỏ, bấm lần nữa thì đóng."""
        was = not self.key_bar.isHidden() and self.key_bar.kind == kind
        self.hide_floats()
        if was:
            return
        pos = pos or self.cursor_px()
        if kind == "views":
            self.key_bar.open_at(pos, kind, self._acts((*VIEW_KEYS, "normal")), 4, True)
        else:
            self.key_bar.open_at(pos, kind, self._acts(SHORTCUTS[self.context()]), 4, False)

    # --- lặp lại
    def repeat_last(self):
        a = self._last_act()
        if a is not None:
            a.trigger()

    def _last_act(self):
        a = self.acts.get(self._last.get(self.context(), ""))
        return a if a is not None and a.isEnabled() else None

    # --- menu chuột phải
    def _fill_menu(self, m: QtWidgets.QMenu, keys):
        """Thêm lệnh theo danh sách khoá (None = vạch ngăn)."""
        for k in keys:
            if k is None:
                m.addSeparator()
            elif k in self.acts:
                m.addAction(self.acts[k])

    def build_menu(self, what=None, point=None, pos=None) -> QtWidgets.QMenu:
        """Menu theo trạng thái và thứ đang chọn."""
        m = QtWidgets.QMenu(self)
        m.setToolTipsVisible(True)
        last = self._last_act()
        if last is not None:
            a = m.addAction(last.icon(), tr("Lặp lại {name}", name=last.text()), last.trigger)
            a.setToolTip("Enter")
            m.addSeparator()
        if self.mode == "sketch":
            keys = self.sketch_menu(pos) if pos is not None else []
            self._fill_menu(m, keys)
            if "done" not in keys:
                self._fill_menu(m, (None, "done"))
            self._fill_menu(m, ("cancel", None, "normal", "fit", "zoom_area"))
        elif self.mode == "feature":
            keys = self.feature_menu()
            self._fill_menu(m, keys)
            if "ok" not in keys:
                self._fill_menu(m, (None, "ok", "cancel"))
            self._fill_menu(m, (None, "normal", "fit", "zoom_area", "view_prev"))
        elif what is None:
            self._fill_menu(m, ("sketch", "paste", None, "fit", "zoom_area", "view_prev", "v_iso", None, "show_planes", "show_sketches",
                                "show_origin", None, "measure", "mass", None, "roll_end", "gesture_setup"))
        else:
            for icon, text, tip, fn in self._named(what, point):
                m.addAction(load_icon(icon), text, fn).setToolTip(tip)
            m.addSeparator()
            keys = self._keys_for(what)
            self._fill_menu(m, ("sketch", *keys) if keys in (ON_FLAT, ON_PLANE) else keys)
            own = what[0] in ("sketch", "step") or (what[0] == "plane" and what[1] not in p3.BASE)
            if own:
                self._fill_menu(m, (None, "rename", *(k for k in ("roll_before", "roll_here", "delete") if k not in keys)))
            self._fill_menu(m, (None, "fit", "zoom_area", "gesture_setup"))
        return m

    def _open_menu(self, m, at):
        m.aboutToHide.connect(m.deleteLater)
        m.popup(at)

    def right_click(self, pos):
        """Bấm chuột phải (không kéo) ở khung 3D."""
        self.hide_floats()
        what = point = None
        if self.mode == "sketch":
            if self.sketch_right(pos):
                return
        elif self.mode != "feature":
            what, point = self._under(pos)
            if what is not None and what not in self.sel:
                self._pick(what, False)
        self._open_menu(self.build_menu(what, point, pos), self.view.canvas.mapToGlobal(pos.toPoint()))

    def tree_menu(self, what, at):
        what = self._from_tree(what)
        if what not in self.sel:
            self._pick(what, False)
        self._open_menu(self.build_menu(what), at)

    # --- lệnh trên thứ đang chọn
    def _chosen_items(self) -> list:
        """Các bước / sketch / mặt tham chiếu đang chọn; chọn mặt khối thì là bước tạo ra mặt đó."""
        out = []
        for kind, v in self.sel:
            x = self.part.get(v) if kind in ("sketch", "step", "plane") else self.face_maker(v) if kind == "face" else None
            if x is not None and x not in out:
                out.append(x)
        return out

    def _need_items(self) -> list:
        got = self._chosen_items()
        if not got:
            self.say(tr("Chọn 1 bước, sketch hoặc mặt trước."), "warning")
        return got

    def edit_chosen(self):
        got = self._need_items()
        if got:
            self.edit_item(got[-1].id)

    def rename_chosen(self):
        got = self._need_items()
        if got:
            x = got[-1]
            self.tree.rename(("item" if isinstance(x, (p3.Sketch, p3.Feature)) else "plane", x.id))

    def suppress_chosen(self):
        got = [x for x in self._need_items() if isinstance(x, p3.Feature)]
        if got:
            off = not got[0].off
            ids = {x.id for x in got}
            self.sel = []
            self.part.set(replace(x, off=off) if x.id in ids else x for x in self.part.items)
            self.rebuild()

    def hide_chosen(self):
        """Ẩn / hiện mặt gốc, mặt tham chiếu, sketch đang chọn."""
        planes = {v for k, v in self.sel if k == "plane"}
        items = {v for k, v in self.sel if k == "sketch"} | (planes - set(p3.BASE))
        base = planes & set(p3.BASE)
        self.sel = []
        if base:
            now = self._base_shown()
            self.planes_on = now - base if base <= now else now | base
        if items:
            self.part.set(replace(x, visible=not x.visible) if x.id in items else x for x in self.part.items)
        if planes or items:
            self.rebuild()

    def delete_selected(self):
        """Xoá các bước đang chọn. Bấm mặt khối thì không xoá: dễ xoá nhầm cả bước."""
        if self.mode == "sketch":
            self.delete_chosen()
            return
        ids = [v for k, v in self.sel if k in ("sketch", "step") or (k == "plane" and v not in p3.BASE)]
        if not ids:
            self.say(tr("Chọn bước hoặc sketch cần xoá trên cây lệnh."), "warning")
            return
        names = [x.name for x in self.part.items if x.id in ids]
        lost = {x.id for i in ids for x in self.part.users(i)} - set(ids)
        self.sel = []
        self.part.set(x for x in self.part.items if x.id not in ids and x.id not in lost)
        self.rebuild()
        text = tr("Đã xoá {list}.", list=", ".join(names))
        self.say(text + (" " + tr("Xoá kèm {n} bước dùng nó.", n=len(lost)) if lost else "") + " " + tr("Ctrl+Z để lấy lại."))

    # --- vạch lùi
    def roll_to(self, k: int | None):
        """Đặt vạch lùi: chỉ k bước đầu còn hiệu lực (None = tất cả)."""
        self.part.roll = None if k is None or k >= len(self.part.items) else k
        self.sel = []
        self.rebuild()
        if self.part.roll is not None:
            self.say(tr("Đang lùi: {n} bước phía sau tạm không tính. Kéo vạch xanh xuống cuối (hoặc Tới cuối) để hiện lại.",
                        n=len(self.part.items) - self.part.roll))

    def roll_chosen(self, after: int):
        got = self._need_items()
        if got:
            x = got[-1]
            k = self.part.index(x.id)
            if not after and isinstance(x, p3.Feature) and x.sketch:      # giữ lại sketch của bước để sửa tiếp được
                k = max(k, self.part.index(x.sketch) + 1)
            self.roll_to(k + after)
