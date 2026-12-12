"""Điểm khởi động phần mềm Jig 2D -> 3D."""
import logging
from logging.handlers import RotatingFileHandler
import os
import sys


LOG_PATH = os.path.join(os.path.expanduser("~"), ".jig2d3d", "jig2d3d.log")


def setup_logging():
    """Ghi log xoay vòng vào ~/.jig2d3d/jig2d3d.log (quan trọng với bản .exe --windowed không có console)."""
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        handler = RotatingFileHandler(LOG_PATH, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
            root.addHandler(handler)
    except OSError:
        pass


def app_icon_path() -> str | None:
    """Tìm file icon run_windows.ico khi chạy từ mã nguồn hoặc bản đóng gói PyInstaller."""
    bases = [getattr(sys, "_MEIPASS", ""), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
    for base in bases:
        if base:
            p = os.path.join(base, "run_windows.ico")
            if os.path.isfile(p):
                return p
    return None


def selftest() -> int:
    """Kiểm tra nhanh (dùng khi build .exe): đọc DXF mẫu và dựng 3D, không mở cửa sổ."""
    import tempfile
    import ezdxf
    from jig2d3d.core.model import JigModel
    from jig2d3d.core.solid import build_solid, laser_lines
    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 80), (0, 80)], close=True, dxfattribs={"layer": "PHOI 6"})
    msp.add_circle((30, 30), 10, dxfattribs={"layer": "F2"})
    msp.add_text("TEST", height=5, dxfattribs={"layer": "LASER", "insert": (60, 60)})
    fn = os.path.join(tempfile.mkdtemp(), "selftest.dxf")
    doc.saveas(fn)
    m = JigModel(fn)
    v, t, _ = build_solid(m)
    laser_lines(m)
    from jig2d3d.core.step import build_step_shape, save_step, shape_volume
    sh = build_step_shape(m)
    save_step(os.path.join(os.path.dirname(fn), "selftest.step"), sh)
    print("STEP volume", round(shape_volume(sh), 1))
    # xuất hàng loạt: 2 viền phôi, tên lấy từ chữ dưới bản vẽ
    from jig2d3d.core.batch import export_part_step, find_parts, part_model
    msp.add_lwpolyline([(150, 0), (250, 0), (250, 80), (150, 80)], close=True, dxfattribs={"layer": "PHOI 5"})
    msp.add_text("SELFTEST-B", height=5, dxfattribs={"insert": (160, -12)})
    fn2 = os.path.join(os.path.dirname(fn), "batch.dxf")
    doc.saveas(fn2)
    mb = JigModel(fn2)
    parts = find_parts(mb)
    assert len(parts) == 2 and parts[1].name == "SELFTEST-B", parts
    for pt in parts:
        export_part_step(part_model(mb, pt), os.path.join(os.path.dirname(fn), pt.name + ".step"), pt.name)
    print("BATCH OK", [pt.name for pt in parts])
    # lắp ghép: 2 block trong khung 'lapghep'
    from jig2d3d.core.assembly import build_assembly, save_assembly_step
    d2 = ezdxf.new()
    for nm, th in (("T_BASE", 10), ("T_Tren1_0", 5)):
        b = d2.blocks.new(nm)
        b.add_lwpolyline([(0, 0), (50, 0), (50, 50), (0, 50)], close=True, dxfattribs={"layer": f"PHOI {th}"})
    m2 = d2.modelspace()
    m2.add_lwpolyline([(0, 0), (200, 0), (200, 100), (0, 100)], close=True, dxfattribs={"layer": "lapghep"})
    m2.add_blockref("T_BASE", (10, 10))
    m2.add_blockref("T_Tren1_0", (20, 20))
    fn3 = os.path.join(os.path.dirname(fn), "asm.dxf")
    d2.saveas(fn3)
    asm = build_assembly(JigModel(fn3))
    assert len(asm.parts) == 2 and not asm.errors and abs(asm.parts[1].z0 - 10) < 1e-9, asm.issues
    save_assembly_step(asm, os.path.join(os.path.dirname(fn), "asm.step"))
    print("ASSEMBLY OK")
    import pyvista  # noqa: F401  (kiểm tra VTK đóng gói đủ)
    import pyvistaqt  # noqa: F401
    ok = len(t) > 0 and m.thickness == 6
    print("SELFTEST", "OK" if ok else "FAIL", len(t))
    return 0 if ok else 1


def main():
    os.environ.setdefault("QT_API", "pyside6")
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--dwgdxf" in sys.argv:                  # tiến trình riêng của công cụ DWG -> DXF
        from jig2d3d import dwgdxf
        dwgdxf.main("--minimized" in sys.argv)
        return
    setup_logging()
    # pythonw.exe (chạy không bảng đen) để stdout/stderr là None → gán tạm để thư viện in chữ không bị lỗi
    for nm in ("stdout", "stderr"):
        if getattr(sys, nm) is None:
            setattr(sys, nm, open(os.devnull, "w"))
    from PySide6 import QtGui, QtWidgets
    from jig2d3d.ui.main_window import MainWindow
    from jig2d3d.ui.theme import apply_theme
    app = QtWidgets.QApplication(sys.argv)
    apply_theme(app)
    ico = app_icon_path()
    if ico:
        app.setWindowIcon(QtGui.QIcon(ico))

    def _excepthook(exc_type, exc_value, exc_tb):
        logging.getLogger("jig2d3d").error("Lỗi không mong muốn", exc_info=(exc_type, exc_value, exc_tb))
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = _excepthook
    w = MainWindow()
    w.show()
    if sys.platform == "win32":                 # DWG -> DXF tự chạy (thu nhỏ) cùng phần mềm
        try:
            from jig2d3d import dwgdxf
            dwgdxf.launch(minimized=True)
        except Exception:
            logging.getLogger("jig2d3d").exception("Không mở được công cụ DWG → DXF")
    for a in sys.argv[1:]:
        if a.lower().endswith(".dxf") and os.path.exists(a):
            w.open_file(a)
            break
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
