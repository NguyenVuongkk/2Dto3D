"""Xuất PDF từng khung bản vẽ: cửa sổ in = nét chữ nhật ngoài cùng (layer `khungin`) của khung.

Chỉ khung đã có bản vẽ linh kiện bên trong mới xuất (xem core/drawing_sheet.find_frames). Mỗi khung 1 trang PDF,
khổ A3 ngang (khung tỉ lệ A3) – chiều dài lớn nhất 420 mm, giữ tỉ lệ cửa sổ.
"""
from __future__ import annotations

import functools
import os
import re

import ezdxf
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import drawing_sheet as ds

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


def _scene(doc) -> QtWidgets.QGraphicsScene:
    _cache_font_lookup()
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
    from ezdxf.addons.drawing.pyqt import PyQtBackend
    for e in doc.modelspace().query("MTEXT"):          # chỉ sửa bản đọc trong bộ nhớ, không ghi lại DXF
        if e.dxf.char_height > 0:
            e.text = _paragraph_units(e.text, e.dxf.char_height)
        _widen(e)
    scene = QtWidgets.QGraphicsScene()
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK)
    Frontend(RenderContext(doc), PyQtBackend(scene), config=cfg).draw_layout(doc.modelspace())
    return scene


def export_pdfs(dxf_path: str, out_dir: str | None = None, only_filled: bool = True) -> list[str]:
    """Xuất PDF các khung trong `dxf_path`; trả danh sách file đã ghi (theo thứ tự trái -> phải)."""
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    doc = ezdxf.readfile(dxf_path)
    frames = [f for f in ds.find_frames(doc) if f.filled or not only_filled]
    out_dir = out_dir or pdf_dir(dxf_path)
    if not frames:
        return []
    os.makedirs(out_dir, exist_ok=True)
    scene = _scene(doc)
    written, used = [], set()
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
        painter = QtGui.QPainter(pdf)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        # scene của ezdxf để nguyên toạ độ CAD (trục Y hướng lên), khung nhìn của ezdxf lật Y -> lật ở đây
        painter.translate(0, pdf.height())
        painter.scale(1, -1)
        src = QtCore.QRectF(x0, y0, x1 - x0, y1 - y0)
        scene.render(painter, QtCore.QRectF(0, 0, pdf.width(), pdf.height()), src)
        painter.end()
        written.append(path)
    return written
