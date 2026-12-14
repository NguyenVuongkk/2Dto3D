"""Xuất PDF từng khung bản vẽ: cửa sổ in = nét chữ nhật ngoài cùng (layer `khungin`) của khung.

Chỉ khung đã có bản vẽ linh kiện bên trong mới xuất (xem core/drawing_sheet.find_frames). Mỗi khung 1 trang PDF,
khổ A3 ngang (khung tỉ lệ A3) – chiều dài lớn nhất 420 mm, giữ tỉ lệ cửa sổ.
"""
from __future__ import annotations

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


def _scene(doc) -> QtWidgets.QGraphicsScene:
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
    from ezdxf.addons.drawing.pyqt import PyQtBackend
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
