"""Tự kéo bản sửa mới từ GitHub trước khi mở phần mềm (run_windows.bat gọi).

Người dùng nhờ Claude sửa trên điện thoại, bản sửa được đẩy lên nhánh chính; mở phần mềm trên máy là có ngay.
Nguyên tắc: có trục trặc gì (mất mạng, sửa dở bị chồng, bản mới hỏng) thì GIỮ NGUYÊN bản đang có, phần mềm vẫn mở.
Chỉ dùng thư viện chuẩn, không import jig2d3d: file này chạy trước khi mã được thay."""
import io
import os
import subprocess
import sys
import tempfile
import zipfile

BRANCH = "claude/optimistic-pascal-uvo81g"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TITLE = "Jig 2D → 3D"
CHECK = "import jig2d3d.main, jig2d3d.ui.main_window"


class GitError(Exception):
    pass


def _git(root, *args, ok=(0,), timeout=60, raw=False):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=root, env=env, capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=timeout, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GitError(str(e)) from e
    if r.returncode not in ok:
        raise GitError(r.stderr.decode("utf-8", "replace").strip())
    return r.stdout if raw else r.stdout.decode("utf-8", "replace").strip()


def app_running(root) -> bool:
    """Phần mềm đang mở từ thư mục này? Thay mã lúc đó thì cửa sổ cũ nạp lẫn mã mới."""
    if os.name != "nt":
        return False
    cmd = ("Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
           "ForEach-Object { \"$($_.ExecutablePath)|$($_.CommandLine)\" }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=20,
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return False
    here = os.path.normcase(os.path.abspath(root))
    # python của .venv là trình gọi: tiến trình con chạy bằng Python của máy nhưng dòng lệnh vẫn ghi đường dẫn .venv
    return any(here in line.lower() and "run.py" in line.lower()
               for line in r.stdout.decode("utf-8", "replace").splitlines())


def _new_code_works(root, new) -> str:
    """Giải nén bản mới ra chỗ tạm rồi nạp thử. Trả chuỗi rỗng nếu chạy được, không thì trả lỗi."""
    data = _git(root, "archive", "--format=zip", new, raw=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        zipfile.ZipFile(io.BytesIO(data)).extractall(tmp)
        env = dict(os.environ, PYTHONPATH=tmp, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        try:
            r = subprocess.run([sys.executable, "-c", CHECK], cwd=tmp, env=env, capture_output=True,
                               stdin=subprocess.DEVNULL, timeout=180, creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired) as e:
            return str(e)
        if r.returncode == 0:
            return ""
        lines = r.stderr.decode("utf-8", "replace").strip().splitlines()
        return lines[-1] if lines else f"mã lỗi {r.returncode}"


def _install(root, new) -> None:
    text = _git(root, "show", f"{new}:requirements.txt", raw=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        path = os.path.join(tmp, "requirements.txt")
        with open(path, "wb") as f:
            f.write(text)
        try:
            r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", path], capture_output=True,
                               stdin=subprocess.DEVNULL, timeout=1800, creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise GitError(str(e)) from e
    if r.returncode:
        raise GitError(r.stderr.decode("utf-8", "replace").strip()[-300:])


def update(root, running=app_running) -> tuple[str, str]:
    """(kết quả, câu báo cho người dùng). Câu báo rỗng = không cần hiện gì."""
    try:
        if _git(root, "branch", "--show-current") != BRANCH:
            return "nhanh_khac", ""
        _git(root, "fetch", "--quiet", "origin", f"+refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}", timeout=25)
    except GitError:
        return "khong_kiem_tra_duoc", ""          # không có git / mất mạng: mở bản đang có
    old_kept = "\n\nPhần mềm vẫn mở bằng bản đang có."
    try:
        old = _git(root, "rev-parse", "HEAD")
        new = _git(root, "rev-parse", f"refs/remotes/origin/{BRANCH}")
        behind = int(_git(root, "rev-list", "--count", f"{old}..{new}"))
        if not behind:
            return "moi_nhat", ""
        if int(_git(root, "rev-list", "--count", f"{new}..{old}")):
            return "re_nhanh", ("Có bản sửa mới trên GitHub nhưng máy này cũng có bản sửa chưa đẩy lên."
                                "\nMở Claude trên máy và nhắn: \"gộp bản mới trên GitHub về\"." + old_kept)
        if running(root):
            return "dang_mo", ("Có bản sửa mới trên GitHub.\nĐóng hết cửa sổ Jig 2D → 3D rồi mở lại để nhận bản mới."
                               + old_kept)
        dirty = _git(root, "stash", "create")     # chụp phần sửa dở thành 1 commit, không đụng file nào
        if dirty:
            try:
                _git(root, "merge-tree", "--write-tree", new, dirty)
            except GitError:
                return "chong_sua_do", ("Có bản sửa mới trên GitHub nhưng trùng chỗ với file đang sửa dở trên máy."
                                        "\nMở Claude trên máy và nhắn: \"cập nhật bản mới, giữ phần sửa dở\"." + old_kept)
        names = _git(root, "diff", "--name-only", old, new).splitlines()
        if "requirements.txt" in names:
            print("Dang cai them thu vien, vui long doi...", flush=True)
            _install(root, new)
        if any(n.endswith(".py") for n in names):
            print("Dang thu ban moi...", flush=True)
            why = _new_code_works(root, new)
            if why:
                return "ban_moi_hong", ("Bản sửa mới trên GitHub chạy bị lỗi nên chưa cập nhật:\n" + why[:300]
                                        + "\nBáo lại cho Claude câu này để sửa." + old_kept)
        subjects = _git(root, "log", "--no-merges", "--format=%s", f"{old}..{new}").splitlines()
        _git(root, "merge", "--ff-only", "--autostash", "--quiet", new)
    except (GitError, OSError, ValueError, zipfile.BadZipFile) as e:
        return "loi", "Chưa cập nhật được bản sửa mới:\n" + str(e)[:300] + old_kept
    shown = [("• " + s if len(s) <= 160 else "• " + s[:157] + "...") for s in subjects[:5]]
    if len(subjects) > 5:
        shown.append(f"... và {len(subjects) - 5} thay đổi khác")
    return "da_cap_nhat", "Đã cập nhật bản sửa mới:\n\n" + "\n".join(shown)


def _show(text, warn):
    try:
        import ctypes
        # 0x40 thông tin / 0x30 cảnh báo, 0x10000 + 0x40000: đưa hộp ra trước mọi cửa sổ
        ctypes.windll.user32.MessageBoxW(None, text, TITLE, (0x30 if warn else 0x40) | 0x10000 | 0x40000)
    except (ImportError, AttributeError, OSError):
        print(text.encode("ascii", "replace").decode())


def main():
    print("Dang kiem tra ban sua moi...", flush=True)
    status, text = update(os.path.dirname(os.path.abspath(__file__)))
    if text:
        _show(text, status != "da_cap_nhat")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                         # không bao giờ chặn việc mở phần mềm
        print("Khong cap nhat duoc:", ascii(e))
