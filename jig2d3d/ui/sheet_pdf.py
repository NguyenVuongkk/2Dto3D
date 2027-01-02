"""Xuất PDF từng khung bản vẽ: cửa sổ in = nét chữ nhật ngoài cùng (layer `khungin`) của khung.

Chỉ khung đã có bản vẽ linh kiện bên trong mới xuất (xem core/drawing_sheet.find_frames). Mỗi khung 1 trang PDF,
khổ A3 ngang (khung tỉ lệ A3) – chiều dài lớn nhất 420 mm, giữ tỉ lệ cửa sổ.
"""
from __future__ import annotations

import functools
import os
import re
from contextlib import contextmanager

import ezdxf
import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import drawing_sheet as ds
from ..i18n import tr

PAGE_LONG_MM = 420.0


def pdf_dir(dxf_path: str) -> str:
    base = os.path.splitext(os.path.abspath(dxf_path))[0]
    return base + "_banve_pdf"


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_") or "khung"


WRAP_SLACK = 1.15
_PARAGRAPH = re.compile(r"\\p([^;\\{}]*);")


def _paragraph_units(text: str, height: float) -> str:
    """CAD ghi thụt dòng / điểm dừng tab (mã \\p…;) theo đơn vị bản vẽ, ezdxf lại hiểu là số lần chiều cao chữ."""
    def scale(m):
        body = re.sub(r"-?\d+(?:\.\d+)?", lambda n: f"{float(n.group()) / height:.5f}", m.group(1))
        return f"\\p{body};"
    return _PARAGRAPH.sub(scale, text)


def _widen(mtext) -> None:
    """Phông dựng PDF rộng hơn phông CAD đôi chút: nới khung chữ để nhãn vừa khít ô không bị rớt dòng."""
    cols = getattr(mtext, "_columns", None)        # thuộc tính .columns chỉ trả bản sao
    if cols is not None and cols.count == 1:
        cols.width = cols.total_width = cols.width * WRAP_SLACK
    if mtext.dxf.hasattr("width"):
        mtext.dxf.width *= WRAP_SLACK


def _cache_font_lookup() -> None:
    """ezdxf tìm file phông bằng cách lục cả danh sách phông của máy cho TỪNG đoạn chữ; nhớ lại kết quả."""
    from ezdxf.fonts import fonts
    manager = fonts.font_manager
    if not hasattr(manager.find_font_name, "cache_info"):
        manager.find_font_name = functools.lru_cache(maxsize=256)(manager.find_font_name)


@contextmanager
def _mtext_for_pdf(doc):
    """Sửa MTEXT cho hợp phông dựng PDF trong lúc vẽ, xong trả lại: tài liệu có thể là bản người dùng đang vẽ."""
    before = []
    for e in doc.modelspace().query("MTEXT"):
        cols = getattr(e, "_columns", None)
        before.append((e, e.text, e.dxf.get("width"), cols, (cols.width, cols.total_width) if cols is not None else None))
        if e.dxf.char_height > 0:
            e.text = _paragraph_units(e.text, e.dxf.char_height)
        _widen(e)
    try:
        yield
    finally:
        for e, text, width, cols, sizes in before:
            e.text = text
            if width is not None:
                e.dxf.width = width
            if cols is not None:
                cols.width, cols.total_width = sizes


def _plottable(doc):
    """Layer không in, như AutoCAD: layer tắt thuộc tính Plot, và Defpoints."""
    silent = {"defpoints"} | {la.dxf.name.casefold() for la in doc.layers if not la.dxf.get("plot", 1)}

    def hide(layers) -> None:
        for la in layers:
            if la.layer.casefold() in silent:
                la.is_visible = False
    return hide


def draw_scene(doc, windows=None, color: bool = False, plot: bool = False) -> QtWidgets.QGraphicsScene:
    """Bản vẽ trên nền trắng, toạ độ CAD. windows: chỉ cần phần nằm trong các khung này. plot: bỏ layer không in."""
    _cache_font_lookup()
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
    from ezdxf.addons.drawing.pyqt import PyQtBackend
    if windows:
        near = _near_filter(windows)
    scene = QtWidgets.QGraphicsScene()
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.COLOR if color else ColorPolicy.BLACK)
    ctx = RenderContext(doc)
    if plot:
        ctx.set_layer_properties_override(_plottable(doc))
    with _mtext_for_pdf(doc):
        Frontend(ctx, PyQtBackend(scene), config=cfg).draw_layout(doc.modelspace(), filter_func=near if windows else None)
    return scene


def paint_window(painter: QtGui.QPainter, scene: QtWidgets.QGraphicsScene, window: tuple, target: QtCore.QRectF) -> None:
    """Vẽ phần `window` (x0, y0, x1, y1 của bản vẽ) vào ô `target` của trang."""
    x0, y0, x1, y1 = window
    painter.save()
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    # scene của ezdxf để nguyên toạ độ CAD (trục Y hướng lên), khung nhìn của ezdxf lật Y -> lật ở đây
    painter.translate(target.left(), target.bottom())
    painter.scale(1, -1)
    scene.render(painter, QtCore.QRectF(0, 0, target.width(), target.height()), QtCore.QRectF(x0, y0, x1 - x0, y1 - y0))
    painter.restore()


def _near_filter(windows):
    """Hàm lọc cho ezdxf: bỏ các nét thẳng nằm hẳn ngoài mọi khung in (bản vẽ gốc có hàng chục nghìn nét mạch in)."""
    def near(e) -> bool:
        t = e.dxftype()
        if t not in ("LINE", "LWPOLYLINE") or tuple(e.dxf.get("extrusion", (0, 0, 1))) != (0, 0, 1):
            return True
        if t == "LWPOLYLINE":
            v = np.asarray(e.lwpoints.values)         # mỗi đỉnh: x, y, rộng đầu, rộng cuối, bulge
            if not len(v) or v[:, 2:].any() or e.dxf.get("const_width", 0):
                return True                      # có cung / có bề rộng nét: vẽ như cũ
            xs, ys = v[:, 0].tolist(), v[:, 1].tolist()
        else:
            a, b = e.dxf.start, e.dxf.end
            xs, ys = (a.x, b.x), (a.y, b.y)
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        return any(x0 <= w[2] + w[2] - w[0] and x1 >= w[0] - (w[2] - w[0])
                   and y0 <= w[3] + w[3] - w[1] and y1 >= w[1] - (w[3] - w[1]) for w in windows)
    return near


def export_pdfs(dxf_path: str, out_dir: str | None = None, only_filled: bool = True) -> list[str]:
    """Xuất PDF các khung trong `dxf_path`; trả danh sách file đã ghi (theo thứ tự trái -> phải)."""
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    with open(dxf_path, "rb") as f:                # bản vẽ chưa có khung nào: biết ngay, khỏi đọc cả file vài giây
        if ds.FRAME_LAYER.encode() not in f.read().lower():
            return []
    doc = ezdxf.readfile(dxf_path)
    frames = [f for f in ds.find_frames(doc) if f.filled or not only_filled]
    out_dir = out_dir or pdf_dir(dxf_path)
    if not frames:
        return []
    os.makedirs(out_dir, exist_ok=True)
    scene = draw_scene(doc, [f.bounds for f in frames])
    written, used, locked = [], set(), []
    for n, f in enumerate(frames, start=1):
        x0, y0, x1, y1 = f.bounds
        name = _safe(f.code) if f.code else f"khung_{n:02d}"
        if name in used:
            name += f"_{n:02d}"
        used.add(name)
        path = os.path.join(out_dir, name + ".pdf")
        w_mm = PAGE_LONG_MM if (x1 - x0) >= (y1 - y0) else PAGE_LONG_MM * (x1 - x0) / (y1 - y0)
        h_mm = w_mm * (y1 - y0) / (x1 - x0)
        pdf = QtGui.QPdfWriter(path)
        pdf.setResolution(300)
        pdf.setPageSize(QtGui.QPageSize(QtCore.QSizeF(w_mm, h_mm), QtGui.QPageSize.Millimeter))
        pdf.setPageMargins(QtCore.QMarginsF(0, 0, 0, 0))
        pdf.setCreator("2Dto3D")
        painter = QtGui.QPainter()
        if not painter.begin(pdf):               # đang mở ở trình xem PDF: bản cũ còn nguyên, phải báo kẻo in nhầm
            locked.append(name + ".pdf")
            continue
        paint_window(painter, scene, f.bounds, QtCore.QRectF(0, 0, pdf.width(), pdf.height()))
        painter.end()
        written.append(path)
    if locked:
        raise OSError(tr("Không ghi được {fn}: file đang mở ở chương trình khác? Đóng lại rồi xuất lại.",
                         fn=", ".join(locked)))
    return written
