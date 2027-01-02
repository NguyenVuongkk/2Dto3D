"""Điểm khởi động phần mềm Jig 2D -> 3D."""
import faulthandler
import io
import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import threading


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
        # ezdxf ghi 1 dòng INFO cho MỖI nét ẩn bị bỏ qua: 1 lần mở bản vẽ lớn đẩy trôi sạch lỗi thật khỏi nhật ký
        logging.getLogger("ezdxf").setLevel(logging.WARNING)
    except OSError:
        pass
    try:                       # sập ở thư viện C++ (VTK, OpenCascade): Python không kịp báo gì, ghi lại đang chạy tới đâu
        global _crash_file
        path = os.path.join(os.path.dirname(LOG_PATH), "sap.log")
        big = os.path.exists(path) and os.path.getsize(path) > 500_000
        _crash_file = open(path, "w" if big else "a", encoding="utf-8")
        faulthandler.enable(_crash_file)
    except (OSError, RuntimeError):
        pass


_crash_file = None


class LogStream(io.TextIOBase):
    """Thay stdout / stderr khi chạy bằng pythonw (không có bảng đen): chữ in ra đi thẳng vào nhật ký.

    Không dùng open(os.devnull, "w"): file đó theo bảng mã của Windows (gbk trên máy tiếng Trung), gặp chữ Việt là
    văng UnicodeEncodeError ngay trong khối except -> hộp báo lỗi không hiện, luồng nền không báo xong, treo máy."""

    encoding, errors = "utf-8", "backslashreplace"

    def __init__(self, level: int):
        super().__init__()
        self._level, self._mine = level, threading.local()

    def writable(self) -> bool:
        return True

    def write(self, text) -> int:
        if text.strip() and not getattr(self._mine, "on", False):      # chính logging báo lỗi ghi: không gọi vòng lại
            self._mine.on = True
            try:
                logging.getLogger("jig2d3d.in_ra").log(self._level, "%s", text.rstrip().encode(
                    "utf-8", "backslashreplace").decode("utf-8"))
            finally:
                self._mine.on = False
        return len(text)


def safe_streams():
    """In chữ Việt / Trung không bao giờ làm văng lỗi, dù chạy bằng pythonw hay bảng đen bảng mã gbk."""
    for name, level in (("stdout", logging.INFO), ("stderr", logging.ERROR)):
        stream = getattr(sys, name)
        if stream is None:
            setattr(sys, name, LogStream(level))
        elif hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


def app_icon_path() -> str | None:
    """Tìm file icon run_windows.ico khi chạy từ mã nguồn hoặc bản đóng gói PyInstaller."""
    bases = [getattr(sys, "_MEIPASS", ""), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
    for base in bases:
        if base:
            p = os.path.join(base, "run_windows.ico")
            if os.path.isfile(p):
                return p
    return None


def set_taskbar_id(name: str = "Jig2D3D.Main") -> None:
    """Mã riêng trên taskbar, phải gọi trước khi tạo cửa sổ. Không có thì Windows coi mọi phần mềm chạy bằng
    pythonw.exe là một, có khi lấy icon của lối tắt phần mềm khác (đã gặp: hiện icon DWG-DXF)."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(name)
    except (AttributeError, OSError):
        pass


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
    for nm, th in (("T_BASE", 10), ("T_Tren1_5", 5)):
        b = d2.blocks.new(nm)
        b.add_lwpolyline([(0, 0), (50, 0), (50, 50), (0, 50)], close=True, dxfattribs={"layer": f"PHOI {th}"})
    m2 = d2.modelspace()
    m2.add_lwpolyline([(0, 0), (200, 0), (200, 100), (0, 100)], close=True, dxfattribs={"layer": "lapghep"})
    m2.add_blockref("T_BASE", (10, 10))
    m2.add_blockref("T_Tren1_5", (20, 20))
    fn3 = os.path.join(os.path.dirname(fn), "asm.dxf")
    d2.saveas(fn3)
    asm = build_assembly(JigModel(fn3))
    assert len(asm.parts) == 2 and not asm.errors and abs(asm.parts[1].z0 - 10) < 1e-9, asm.issues
    save_assembly_step(asm, os.path.join(os.path.dirname(fn), "asm.step"))
    print("ASSEMBLY OK")
    # Thiết kế 2D: vẽ phôi có 1 lỗ thủng, lưu, đọc lại
    from jig2d3d.core.draft.document import Draft
    from jig2d3d.core.draft.shapes import new_from
    from jig2d3d.core.draft.command import rectangle
    from jig2d3d.ui.draft import window as draft_window  # noqa: F401  (kiểm tra đóng gói đủ)
    draft = Draft.new()
    with draft.step("Vẽ thử"):
        for name, shape in (("PHOI 6", rectangle((0, 0), (100, 60))), ("THR", ("C", (50, 30), 5))):
            draft.add_layer(name)
            draft.layer = name
            new_from(draft, shape)
    fn4 = os.path.join(os.path.dirname(fn), "draft.dxf")
    draft.save(fn4)
    drawn = JigModel(fn4)
    assert drawn.thickness == 6 and not drawn.issues and drawn.layers_of("THR"), drawn.issues
    print("DRAFT OK")
    import pyvista  # noqa: F401  (kiểm tra VTK đóng gói đủ)
    import pyvistaqt  # noqa: F401
    ok = len(t) > 0 and m.thickness == 6
    print("SELFTEST", "OK" if ok else "FAIL", len(t))
    return 0 if ok else 1


def install_excepthook():
    """Lỗi lọt ra ngoài mọi try: ghi nhật ký và BÁO cho người dùng (chỉ ghi nhật ký thì bấm nút không thấy gì xảy ra,
    người dùng tưởng đã xong). Cùng 1 chỗ lỗi lặp lại (vd trong lúc vẽ lại) chỉ báo 1 lần."""
    from PySide6 import QtCore, QtWidgets
    seen: set[tuple] = set()
    shown: list = []

    def hook(exc_type, exc_value, exc_tb):
        logging.getLogger("jig2d3d").error("Lỗi không mong muốn", exc_info=(exc_type, exc_value, exc_tb))
        if not isinstance(sys.stderr, LogStream):          # chạy --debug có bảng đen: vẫn in ra đó
            sys.__excepthook__(exc_type, exc_value, exc_tb)
        tb = exc_tb
        while tb is not None and tb.tb_next is not None:
            tb = tb.tb_next
        where = (exc_type, tb.tb_frame.f_code.co_filename, tb.tb_lineno) if tb is not None else (exc_type,)
        app = QtWidgets.QApplication.instance()
        if where in seen or app is None or threading.current_thread() is not threading.main_thread():
            return
        seen.add(where)

        def show():
            from jig2d3d.i18n import tr
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Warning, "Jig 2D → 3D", tr(
                "Có lỗi ngoài dự kiến, thao tác vừa rồi có thể chưa làm xong:\n{e}\n\nChi tiết đã ghi ở:\n{fn}",
                e=f"{exc_type.__name__}: {exc_value}", fn=LOG_PATH), parent=app.activeWindow())
            shown.append(box)                       # không có cửa sổ cha: phải giữ lại kẻo hộp bị huỷ ngay
            box.finished.connect(lambda *_: (shown.remove(box), box.deleteLater()))
            box.open()
        QtCore.QTimer.singleShot(0, show)
    sys.excepthook = hook


def main():
    os.environ.setdefault("QT_API", "pyside6")
    safe_streams()
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    setup_logging()
    from PySide6 import QtCore, QtGui, QtWidgets
    from jig2d3d.ui import lazy
    from jig2d3d.ui.main_window import MainWindow
    from jig2d3d.ui.theme import apply_theme
    set_taskbar_id()
    app = QtWidgets.QApplication(sys.argv)
    apply_theme(app)
    ico = app_icon_path()
    if ico:
        app.setWindowIcon(QtGui.QIcon(ico))

    install_excepthook()
    w = MainWindow()
    w.show()
    app.processEvents()
    w.repaint()                # vẽ cửa sổ ngay, rồi mới đọc bản vẽ / nạp thư viện nặng
    w.warm_up()
    for a in sys.argv[1:]:
        if a.lower().endswith(".dxf") and os.path.exists(a):
            # mở sau khi luồng nạp trước đã khởi động: file đọc ở luồng nền, không được import chen ngang
            QtCore.QTimer.singleShot(0, lambda fn=a: w.open_file(fn))
            break
    rc = app.exec()
    lazy.wait()                # đóng ngay khi vừa mở: đợi luồng nạp trước xong rồi mới thoát
    for job in list(getattr(sys.modules.get("jig2d3d.ui.cost_dialog"), "_rate_jobs", [])):
        job.wait(10000)        # đang lấy tỷ giá dở: cửa sổ đã đóng rồi, đợi thêm không ai thấy
    sys.exit(rc)


if __name__ == "__main__":
    main()
