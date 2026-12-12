"""Tự động chuyển DWG -> DXF bằng AutoCAD (accoreconsole).

Bên trái: các thư mục đầu vào (thêm bằng +, bỏ bằng −). Bên phải: thư mục đầu ra.
Mọi file .dwg trong thư mục đầu vào được xuất .dxf sang thư mục đầu ra,
thư mục con giữ nguyên cấu trúc, tên thêm " DXF".
Xóa file .dwg gốc thì file .dxf tương ứng được đưa vào Thùng rác.
File gốc không bao giờ bị sửa.

Chạy thành tiến trình riêng (giao diện tkinter): Jig2D3D tự mở ở chế độ thu nhỏ khi khởi động và có nút
"DWG → DXF" để đưa cửa sổ lên. Cấu hình, danh sách đã chuyển và bản cũ vẫn nằm ở thư mục 'dwg-dxf' của
người dùng (nếu đã dùng bản rời trước đây) nên không chuyển lại từ đầu.
"""
import ctypes
from ctypes import wintypes
import glob
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

TITLE = "Tự động chuyển DWG → DXF"


def data_dir():
    """Thư mục dữ liệu: 'dwg-dxf' của bản chạy rời nếu có, không thì ~/.jig2d3d/dwgdxf."""
    home = os.path.expanduser("~")
    old = os.path.join(home, "dwg-dxf")
    return old if os.path.isdir(old) else os.path.join(home, ".jig2d3d", "dwgdxf")


BASE = data_dir()
BACKUP = os.path.join(BASE, "Ban_cu")
CONFIG_FILE = os.path.join(BASE, "cau_hinh.json")
STATE_FILE = os.path.join(BASE, "trang_thai_dxf.json")
OLD_STATE_FILE = os.path.join(BASE, "trang_thai_don_moi.json")  # của bản trước
DEFAULT_INPUT = os.path.join(os.path.expanduser("~"), "Desktop", "DON MOI")
DEFAULT_OUTPUT = os.path.join(DEFAULT_INPUT, "DONMOI-DXF")
FOLDER_SUFFIX = " DXF"
VERSIONS = ["R12", "2000", "2004", "2007", "2010", "2013", "2018"]
# File gốc phải vắng mặt chừng này giây mới coi là đã xóa (AutoCAD lúc lưu có đổi tên tạm).
DELETE_DELAY_SECONDS = 5
SCAN_SECONDS = 1.5
TIMEOUT_SECONDS = 300


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def norm(path):
    return os.path.normcase(os.path.abspath(path))


def inside(path, folder):
    """path nằm trong folder (hoặc chính là folder)."""
    path, folder = norm(path), norm(folder)
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


class Config:
    """inputs = [{"path": thư mục đầu vào, "sub": thư mục con trong đầu ra}]."""

    def __init__(self):
        data = load_json(CONFIG_FILE, {})
        self.lock = threading.Lock()
        self.version = data.get("dxf", "2010")
        self.output = data.get("output", DEFAULT_OUTPUT)
        self.inputs = data.get("inputs", [{"path": DEFAULT_INPUT, "sub": ""}])
        # Các thư mục từng làm đầu ra: không quét vào đó.
        self.old_outputs = data.get("old_outputs", [])
        self.change = 0

    def save(self):
        with self.lock:
            self.change += 1
            save_json(CONFIG_FILE, {"dxf": self.version, "output": self.output,
                                    "inputs": self.inputs, "old_outputs": self.old_outputs})

    def snapshot(self):
        with self.lock:
            return (self.change, self.version, self.output,
                    [dict(i) for i in self.inputs], list(self.old_outputs))

    def add_input(self, path):
        """Trả về câu báo lỗi, hoặc None nếu thêm được."""
        path = os.path.abspath(path)
        for item in self.inputs:
            if inside(path, item["path"]) or inside(item["path"], path):
                return "Thư mục này trùng hoặc lồng nhau với:\n%s" % item["path"]
        if inside(path, self.output):
            return "Không thể chọn thư mục đầu ra (hoặc thư mục bên trong nó) làm đầu vào."
        sub = ""
        # Đầu ra nằm ngay trong đầu vào thì ghi thẳng vào đó, còn lại mỗi đầu vào một thư mục riêng.
        if not inside(self.output, path) or any(i["sub"] == "" for i in self.inputs):
            base = (os.path.basename(path) or path[0]) + FOLDER_SUFFIX
            used = {i["sub"].lower() for i in self.inputs}
            sub, n = base, 2
            while sub.lower() in used:
                sub, n = "%s (%d)" % (base, n), n + 1
        with self.lock:
            self.inputs.append({"path": path, "sub": sub})
        self.save()
        return None

    def remove_input(self, index):
        with self.lock:
            del self.inputs[index]
        self.save()

    def set_output(self, path):
        path = os.path.abspath(path)
        for item in self.inputs:
            if inside(item["path"], path):
                return "Thư mục đầu ra không được trùng hoặc chứa thư mục đầu vào:\n%s" % item["path"]
        with self.lock:
            if norm(path) != norm(self.output):
                self.old_outputs.append(self.output)
                self.old_outputs = [p for p in self.old_outputs if norm(p) != norm(path)]
                self.output = path
        self.save()
        return None


def find_autocad():
    """Trả về accoreconsole.exe của bản AutoCAD mới nhất."""
    found = glob.glob(r"C:\Program Files\Autodesk\AutoCAD *\accoreconsole.exe")
    return sorted(found)[-1] if found else None


def signature(path):
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns]


def convert(acad, src, dst, version):
    """Xuất DXF. Làm trong thư mục tạm để tên có dấu không gây lỗi."""
    with tempfile.TemporaryDirectory(prefix="dwgdxf_", ignore_cleanup_errors=True) as work:
        tmp_in = os.path.join(work, "in.dwg")
        tmp_out = os.path.join(work, "out.dxf")
        script = os.path.join(work, "run.scr")
        shutil.copyfile(src, tmp_in)
        with open(script, "w", encoding="mbcs") as f:
            f.write('_.FILEDIA\n0\n_.SAVEAS\n_DXF\n_V\n%s\n16\n"%s"\n_.QUIT\n_Y\n' % (version, tmp_out))
        subprocess.run(
            [acad, "/i", tmp_in, "/s", script],
            cwd=work,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not os.path.exists(tmp_out) or os.path.getsize(tmp_out) == 0:
            raise RuntimeError("AutoCAD không đọc được file này (file hỏng hoặc không đúng định dạng).")
        # Chép sang file .part rồi đổi tên, để không ai lấy phải file đang ghi dở.
        part = dst + ".part"
        shutil.copyfile(tmp_out, part)
        try:
            if os.path.exists(dst):
                backup_file(dst)
            os.replace(part, dst)
        finally:
            if os.path.exists(part):
                os.remove(part)


def backup_file(path):
    os.makedirs(BACKUP, exist_ok=True)
    name, ext = os.path.splitext(os.path.basename(path))
    stamp = time.strftime("%Y%m%d_%H%M%S")
    shutil.copy2(path, os.path.join(BACKUP, "%s_%s%s" % (name, stamp, ext)))


def recycle(path):
    """Đưa file vào Thùng rác để còn lấy lại được."""

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
            ("fFlags", wintypes.WORD), ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    # FO_DELETE; ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
    op = SHFILEOPSTRUCTW(None, 3, os.path.abspath(path) + "\0", None, 0x40 | 0x10 | 0x4 | 0x400)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code or os.path.exists(path):
        raise OSError("không xóa được (mã %d), file có thể đang mở" % code)


def is_gone(path):
    """Chỉ đúng khi chắc chắn không còn; lỗi quyền truy cập thì không tính."""
    try:
        os.stat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def mirror_dir(root, parts):
    return os.path.join(root, *[p + FOLDER_SUFFIX for p in parts])


def upgrade_state():
    """Đổi danh sách đã chuyển của bản trước sang dạng mới, để không chuyển lại từ đầu."""
    state = {}
    for rel, done in load_json(OLD_STATE_FILE, {}).items():
        src = os.path.join(DEFAULT_INPUT, rel)
        parts = rel.split(os.sep)
        out = os.path.join(mirror_dir(DEFAULT_OUTPUT, parts[:-1]), os.path.splitext(parts[-1])[0] + ".dxf")
        state[norm(src)] = {"src": src, "out": out, "sig": done["sig"], "ok": done["ok"]}
    return state


class Watcher(threading.Thread):
    def __init__(self, acad, config, log):
        super().__init__(daemon=True)
        self.acad = acad
        self.config = config
        self.log = log
        # state[file DWG] = {"src", "out": file DXF, "sig": chữ ký DWG, "ok"}
        self.state = load_json(STATE_FILE, None)
        if self.state is None:
            self.state = upgrade_state()
        self.pending = {}  # file đang chờ chép xong
        self.missing = {}  # file gốc vừa biến mất -> thời điểm phát hiện
        self.warned = set()

    def save(self):
        save_json(STATE_FILE, self.state)

    def warn_once(self, key, msg):
        if key not in self.warned:
            self.warned.add(key)
            self.log(msg)

    def forget_removed_inputs(self, inputs):
        """Thư mục đã bỏ khỏi danh sách: ngừng theo dõi, giữ nguyên file DXF đã tạo."""
        gone = [k for k, v in self.state.items()
                if not any(inside(v["src"], i["path"]) for i in inputs)]
        for key in gone:
            del self.state[key]
        if gone:
            self.save()

    def remove_deleted(self, item, output):
        """File DWG gốc đã bị xóa (hoặc đổi tên, chuyển đi) thì bỏ file DXF tương ứng."""
        root = item["path"]
        for key, done in list(self.state.items()):
            if not inside(done["src"], root):
                continue
            if not is_gone(done["src"]):
                self.missing.pop(key, None)
                continue
            if time.time() - self.missing.setdefault(key, time.time()) < DELETE_DELAY_SECONDS:
                continue
            if os.path.exists(done["out"]):
                try:
                    recycle(done["out"])
                except OSError as e:
                    self.warn_once(done["out"], "Chưa xóa được %s: %s" % (os.path.basename(done["out"]), e))
                    continue
                self.log("Đã xóa %s → đưa file DXF vào Thùng rác" % os.path.relpath(done["src"], root))
            del self.state[key]
            self.missing.pop(key, None)
            self.save()
            # Dọn thư mục DXF rỗng khi thư mục gốc của nó cũng không còn.
            rel = os.path.relpath(os.path.dirname(done["src"]), root)
            parts = [] if rel == "." else rel.split(os.sep)
            while parts and is_gone(os.path.join(root, *parts)):
                try:
                    os.rmdir(mirror_dir(os.path.join(output, item["sub"]), parts))  # chỉ xóa được khi rỗng
                except OSError:
                    pass
                parts.pop()

    def scan(self):
        change, version, output, inputs, old_outputs = self.config.snapshot()
        self.forget_removed_inputs(inputs)
        skip = {norm(p) for p in [output] + old_outputs}
        for item in inputs:
            root = item["path"]
            if not os.path.isdir(root):
                # Không thấy thư mục gốc (rút USB, mất mạng...) thì không xóa gì cả.
                self.warn_once(root, "Không thấy thư mục đầu vào: %s" % root)
                continue
            self.warned.discard(root)
            self.remove_deleted(item, output)
            target = os.path.join(output, item["sub"])
            for folder, subdirs, files in os.walk(root):
                # Không quét vào thư mục kết quả.
                subdirs[:] = [d for d in subdirs if norm(os.path.join(folder, d)) not in skip]
                rel = os.path.relpath(folder, root)
                out_dir = mirror_dir(target, [] if rel == "." else rel.split(os.sep))
                try:
                    os.makedirs(out_dir, exist_ok=True)
                except OSError as e:
                    self.warn_once(out_dir, "Không tạo được thư mục %s: %s" % (out_dir, e))
                    continue
                for name in files:
                    if name.lower().endswith(".dwg") and not name.startswith("~"):
                        self.check(os.path.join(folder, name), out_dir, root, version)
                        if self.config.change != change:
                            return  # danh sách thư mục vừa đổi, quét lại từ đầu

    def check(self, path, out_dir, root, version):
        key = norm(path)
        out_path = os.path.join(out_dir, os.path.splitext(os.path.basename(path))[0] + ".dxf")
        try:
            sig = signature(path)
        except OSError:
            return
        done = self.state.get(key)
        # Bỏ qua nếu đã chuyển và file DXF vẫn còn, hoặc lần trước bị lỗi.
        if (done and done["sig"] == sig and norm(done["out"]) == norm(out_path)
                and (not done["ok"] or os.path.exists(out_path))):
            return
        if self.pending.get(key) != sig or sig[0] == 0:
            self.pending[key] = sig
            return
        rel = os.path.relpath(path, root)
        self.log("Đang chuyển: %s ..." % rel)
        ok = False
        start = time.time()
        try:
            convert(self.acad, path, out_path, version)
            ok = True
            self.log("  Xong (%.0f giây): %s" % (time.time() - start, out_path))
        except PermissionError:
            self.log("  Chưa đọc/ghi được (file đang mở?). Sẽ thử lại.")
            time.sleep(3)
            return
        except subprocess.TimeoutExpired:
            self.log("  LỖI: quá %d giây, bỏ qua %s" % (TIMEOUT_SECONDS, rel))
        except Exception as e:
            self.log("  LỖI với %s: %s" % (rel, e))
        self.pending.pop(key, None)
        self.state[key] = {"src": path, "out": out_path, "sig": sig, "ok": ok}
        self.save()

    def run(self):
        while True:
            try:
                self.scan()
            except Exception as e:
                self.log("LỖI: %s" % e)
                time.sleep(5)
            time.sleep(SCAN_SECONDS)


def open_folder(path):
    try:
        os.makedirs(path, exist_ok=True)
        os.startfile(path)
    except OSError as e:
        messagebox.showwarning("DWG → DXF", "Không mở được thư mục:\n%s\n%s" % (path, e))


def build_ui(root, config):
    """Dựng cửa sổ, trả về hàm ghi nhật ký."""
    panels = ttk.Frame(root, padding=10)
    panels.pack(fill="x")
    panels.columnconfigure(0, weight=3, uniform="col")
    panels.columnconfigure(1, weight=2, uniform="col")

    # Bên trái: đầu vào
    left = ttk.LabelFrame(panels, text=" Thư mục đầu vào (DWG) ", padding=10)
    left.grid(row=0, column=0, sticky="nsew", padx=5)
    frame = ttk.Frame(left)
    frame.pack(fill="both", expand=True)
    listbox = tk.Listbox(frame, height=6, font=("Segoe UI", 9), activestyle="none")
    xbar = ttk.Scrollbar(frame, orient="horizontal", command=listbox.xview)
    ybar = ttk.Scrollbar(frame, orient="vertical", command=listbox.yview)
    listbox.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
    ybar.pack(side="right", fill="y")
    xbar.pack(side="bottom", fill="x")
    listbox.pack(side="left", fill="both", expand=True)

    def refresh():
        listbox.delete(0, "end")
        for item in config.inputs:
            listbox.insert("end", item["path"])

    def add():
        path = filedialog.askdirectory(title="Chọn thư mục chứa file DWG", mustexist=True)
        if not path:
            return
        error = config.add_input(path)
        if error:
            messagebox.showwarning("DWG → DXF", error)
        refresh()

    def remove():
        picked = listbox.curselection()
        if not picked:
            messagebox.showinfo("DWG → DXF", "Hãy bấm chọn một thư mục trong danh sách trước.")
            return
        item = config.inputs[picked[0]]
        if messagebox.askyesno("DWG → DXF", "Bỏ thư mục này khỏi danh sách?\n%s\n\n"
                               "File DWG và file DXF đã tạo vẫn được giữ nguyên." % item["path"]):
            config.remove_input(picked[0])
            refresh()

    buttons = ttk.Frame(left)
    buttons.pack(fill="x", pady=(8, 0))
    ttk.Button(buttons, text="+", width=5, command=add).pack(side="left")
    ttk.Button(buttons, text="−", width=5, command=remove).pack(side="left", padx=6)
    ttk.Label(buttons, text="Nháy đúp để mở").pack(side="right")
    listbox.bind("<Double-Button-1>", lambda _e: [open_folder(config.inputs[i]["path"])
                                                 for i in listbox.curselection()])
    refresh()

    # Bên phải: đầu ra
    right = ttk.LabelFrame(panels, text=" Thư mục đầu ra (DXF) ", padding=10)
    right.grid(row=0, column=1, sticky="nsew", padx=5)
    shown = tk.StringVar(value=config.output)
    label = ttk.Label(right, textvariable=shown, justify="left")
    label.pack(fill="x")
    label.bind("<Configure>", lambda e: label.configure(wraplength=e.width))

    def choose():
        path = filedialog.askdirectory(title="Chọn thư mục lưu file DXF")
        if not path:
            return
        error = config.set_output(path)
        if error:
            messagebox.showwarning("DWG → DXF", error)
        shown.set(config.output)

    ttk.Button(right, text="Chọn thư mục đầu ra...", command=choose).pack(fill="x", pady=(8, 4), ipady=3)
    ttk.Button(right, text="📂  Mở thư mục đầu ra",
               command=lambda: open_folder(config.output)).pack(fill="x", ipady=3)
    row = ttk.Frame(right)
    row.pack(pady=(8, 0))
    ttk.Label(row, text="Phiên bản DXF:").pack(side="left")
    combo = ttk.Combobox(row, values=VERSIONS, state="readonly", width=7)
    combo.set(config.version)
    combo.pack(side="left", padx=5)

    def on_pick(_event):
        config.version = combo.get()
        config.save()

    combo.bind("<<ComboboxSelected>>", on_pick)

    text = scrolledtext.ScrolledText(root, state="disabled", wrap="word", font=("Segoe UI", 9))
    text.pack(fill="both", expand=True, padx=15, pady=(0, 15))
    messages = queue.Queue()

    def pump():
        while not messages.empty():
            text.configure(state="normal")
            text.insert("end", messages.get() + "\n")
            text.see("end")
            text.configure(state="disabled")
        root.after(200, pump)

    pump()
    return lambda msg: messages.put("[%s] %s" % (time.strftime("%H:%M:%S"), msg))


def command(minimized=False):
    """(lệnh, thư mục chạy) để mở công cụ thành tiến trình riêng, cả khi chạy mã nguồn lẫn bản .exe."""
    if getattr(sys, "frozen", False):
        args, cwd = [sys.executable, "--dwgdxf"], None
    else:
        args = [sys.executable, "-m", "jig2d3d.dwgdxf"]
        cwd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return args + (["--minimized"] if minimized else []), cwd


def launch(minimized=False):
    args, cwd = command(minimized)
    subprocess.Popen(args, cwd=cwd, close_fds=True)


def show_window():
    """Đưa cửa sổ đang chạy lên trước; False nếu chưa chạy."""
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = wintypes.HWND
    hwnd = user32.FindWindowW(None, TITLE)
    if not hwnd:
        return False
    user32.ShowWindow(wintypes.HWND(hwnd), 9)        # SW_RESTORE
    user32.SetForegroundWindow(wintypes.HWND(hwnd))
    return True


def main(minimized=False):
    """minimized: được Jig2D3D tự mở khi khởi động – thu nhỏ, không hỏi/báo gì nếu không chạy được."""
    # Chỉ cho chạy một cửa sổ, tránh hai bản cùng chuyển một file.
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\DwgDxfAutoConvert")
    already_running = ctypes.windll.kernel32.GetLastError() == 183

    # Mã riêng để Windows hiện đúng icon trên taskbar và gộp với icon đã ghim.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DwgDxf.AutoConvert")

    os.makedirs(BASE, exist_ok=True)
    root = tk.Tk()
    icon = os.path.join(BASE, "icon.ico")
    if os.path.exists(icon):
        root.iconbitmap(default=icon)
    root.title(TITLE)
    root.geometry("820x520")
    root.minsize(640, 420)

    acad = find_autocad()
    if already_running or not acad:
        if minimized:
            sys.exit()
        root.withdraw()
        messagebox.showinfo(
            "DWG → DXF",
            "Phần mềm đang chạy rồi." if already_running else "Không tìm thấy AutoCAD trên máy này.",
        )
        sys.exit()

    config = Config()
    log = build_ui(root, config)
    log("Đang theo dõi. Giữ cửa sổ này mở (có thể thu nhỏ).")
    Watcher(acad, config, log).start()
    if minimized:
        root.iconify()
    root.mainloop()


if __name__ == "__main__":
    main("--minimized" in sys.argv)
