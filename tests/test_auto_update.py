"""Tự cập nhật từ GitHub khi mở phần mềm: dựng kho git giả trong tmp_path, không đụng mạng."""
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tu_cap_nhat as cn  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="máy không có git")


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                          capture_output=True).stdout.decode("utf-8").strip()


def put(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def push(cloud, msg, **files):
    for name, text in files.items():
        put(cloud, name.replace("__", "/") + ".py" if name != "GHICHU" else "GHICHU.md", text)
    git(cloud, "add", "-A")
    git(cloud, "commit", "-m", msg)
    git(cloud, "push", "-q", "origin", "HEAD")


@pytest.fixture
def repos(tmp_path, monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    git(tmp_path, "init", "-q", "--bare", "-b", cn.BRANCH, "hub.git")
    git(tmp_path, "clone", "-q", "hub.git", "cloud")
    cloud, pc = tmp_path / "cloud", tmp_path / "pc"
    git(cloud, "checkout", "-q", "-B", cn.BRANCH)
    push(cloud, "ban dau", jig2d3d____init__="", jig2d3d__main="X = 1\n", jig2d3d__ui____init__="",
         jig2d3d__ui__main_window="", GHICHU="dau\n\n\n\n\ncuoi\n")
    git(tmp_path, "clone", "-q", "hub.git", "pc")
    return cloud, pc


def run(pc, running=False):
    return cn.update(str(pc), running=lambda root: running)


def test_moi_nhat_thi_im_lang(repos):
    assert run(repos[1]) == ("moi_nhat", "")


def test_keo_ban_moi_va_bao_noi_dung(repos):
    cloud, pc = repos
    push(cloud, "Sửa lỗi mặt cong", jig2d3d__main="X = 2\n")
    status, text = run(pc)
    assert status == "da_cap_nhat" and "Sửa lỗi mặt cong" in text
    assert "X = 2" in (pc / "jig2d3d/main.py").read_text(encoding="utf-8")


def test_giu_phan_sua_do_khac_cho(repos):
    cloud, pc = repos
    push(cloud, "sua", jig2d3d__main="X = 2\n", GHICHU="dau\n\n\n\n\ncuoi moi\n")
    put(pc, "GHICHU.md", "dau sua do\n\n\n\n\ncuoi\n")
    assert run(pc)[0] == "da_cap_nhat"
    assert (pc / "GHICHU.md").read_text(encoding="utf-8").split() == ["dau", "sua", "do", "cuoi", "moi"]
    assert git(pc, "stash", "list") == ""


def test_sua_do_trung_cho_thi_khong_dung(repos):
    cloud, pc = repos
    push(cloud, "sua", GHICHU="dam may\n")
    put(pc, "GHICHU.md", "tren may\n")
    old = git(pc, "rev-parse", "HEAD")
    status, text = run(pc)
    assert status == "chong_sua_do" and text
    assert git(pc, "rev-parse", "HEAD") == old
    assert (pc / "GHICHU.md").read_text(encoding="utf-8") == "tren may\n"


def test_ban_moi_hong_thi_giu_ban_cu(repos):
    cloud, pc = repos
    push(cloud, "hong", jig2d3d__main="X = (\n")
    status, text = run(pc)
    assert status == "ban_moi_hong" and "SyntaxError" in text
    assert "X = 1" in (pc / "jig2d3d/main.py").read_text(encoding="utf-8")


def test_dang_mo_thi_doi(repos):
    cloud, pc = repos
    push(cloud, "sua", jig2d3d__main="X = 2\n")
    assert run(pc, running=True)[0] == "dang_mo"
    assert "X = 1" in (pc / "jig2d3d/main.py").read_text(encoding="utf-8")


def test_may_co_commit_rieng(repos):
    cloud, pc = repos
    push(cloud, "sua", jig2d3d__main="X = 2\n")
    put(pc, "rieng.txt", "a")
    git(pc, "add", "-A")
    git(pc, "commit", "-m", "rieng")
    assert run(pc)[0] == "re_nhanh"


def test_mat_mang_van_im_lang(repos):
    cloud, pc = repos
    git(pc, "remote", "set-url", "origin", str(pc / "khong_co"))
    assert run(pc) == ("khong_kiem_tra_duoc", "")


def test_nhanh_khac_thi_bo_qua(repos):
    git(repos[1], "checkout", "-q", "-b", "thu")
    assert run(repos[1]) == ("nhanh_khac", "")
