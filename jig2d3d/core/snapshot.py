"""Bản lưu trạng thái tạm thời: gom mọi thông số người dùng đã điền cho 1 bản vẽ vào 1 file '<tên DXF>.trangthai.json'.

Thông số của bản vẽ vốn nằm ở các file cạnh DXF: '<tên DXF>[.<bộ>].lapghep.json' (vật liệu, màu, tên thay thế, số bộ,
ngày đơn, bảng phụ, cột In…), '<tên DXF>[_<bộ>].chiphi.json' (thời gian gia công), '<tên DXF>.boqua.json' (lỗi đã bỏ qua),
'<tên DXF>.chongbo.json' (các bộ chồng lên nhau, core/asm_stack.py).
Bản lưu chép nguyên văn các file đó (mọi bộ) kèm vài thiết lập đang xem; khôi phục thì ghi trả lại đúng như lúc lưu,
file nào lúc lưu không có thì xoá đi để về đúng trạng thái đã lưu.
"""
from __future__ import annotations

import datetime
import json
import logging
import os

from . import safe_file
from .bom import is_standard

SUFFIXES = (".lapghep.json", ".chiphi.json", ".boqua.json", ".chongbo.json")
SEPS = {".lapghep.json": ".", ".chiphi.json": "_", ".boqua.json": "",
        ".chongbo.json": ""}     # dấu trước tên bộ: xem positions_path, times_path
EXT = ".trangthai.json"
UNDO_EXT = ".truockhoiphuc.json"      # thông số ngay trước lần khôi phục gần nhất, mở thẳng để lấy lại
VERSION = 1


def snapshot_path(dxf: str) -> str:
    return os.path.splitext(dxf)[0] + EXT


def dxf_of(snapshot: str) -> str:
    """File DXF mà bản lưu thuộc về (cùng thư mục, tên theo bản lưu)."""
    with open(snapshot, encoding="utf-8") as f:
        name = str(json.load(f).get("dxf", ""))
    for ext in (EXT, UNDO_EXT):                    # đổi tên / chép cả DXF lẫn bản lưu: theo tên bản lưu
        if snapshot.lower().endswith(ext) and os.path.exists(snapshot[:-len(ext)] + ".dxf"):
            return snapshot[:-len(ext)] + ".dxf"
    return os.path.join(os.path.dirname(snapshot), os.path.basename(name))


def sidecars(dxf: str) -> list[str]:
    """Các file thông số nằm cạnh DXF (mọi bộ): tên file, không kèm thư mục."""
    return owned(dxf, os.listdir(os.path.dirname(os.path.abspath(dxf))))


def owned(dxf: str, names) -> list[str]:
    """Trong `names`, các file thông số thuộc đúng bản vẽ này (không phải của KTD1_v2.dxf nằm cạnh KTD1.dxf)."""
    folder = os.path.dirname(os.path.abspath(dxf))
    stem = os.path.splitext(os.path.basename(dxf))[0]
    out = []
    files = os.listdir(folder)
    longer = [s for s, e in map(os.path.splitext, files) if e.lower() == ".dxf" and len(s) > len(stem) and s.startswith(stem)]
    for fn in names:
        if not fn.startswith(stem) or not fn.endswith(SUFFIXES):
            continue
        if any(fn.startswith(s) and fn[len(s)] in "._" for s in longer):       # của bản vẽ khác: KTD1_v2.dxf cạnh KTD1.dxf
            continue
        suffix = next(s for s in SUFFIXES if fn.endswith(s))
        middle = fn[len(stem):-len(suffix)]
        if middle == "" or middle[0] == SEPS[suffix]:        # bỏ file của bản vẽ khác có tên bắt đầu giống
            out.append(fn)
    return sorted(out)


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="surrogateescape") as f:      # file hỏng vẫn phải khôi phục được
        return f.read()


def current_files(dxf: str) -> dict[str, str]:
    folder = os.path.dirname(os.path.abspath(dxf))
    return {fn: _read(os.path.join(folder, fn)) for fn in sidecars(dxf)}


def save_snapshot(dxf: str, ui: dict | None = None) -> str:
    """Ghi bản lưu, trả về đường dẫn. ui: thiết lập đang xem (tên bộ, mức tách…)."""
    data = {"phien_ban": VERSION, "dxf": os.path.basename(dxf),
            "luu_luc": datetime.datetime.now().isoformat(timespec="seconds"),
            "giao_dien": ui or {}, "files": current_files(dxf)}
    path = snapshot_path(dxf)
    safe_file.write_json(path, data)
    return path


def load_snapshot(dxf: str, path: str = "") -> dict | None:
    """Nội dung bản lưu; None nếu chưa có hoặc hỏng."""
    try:
        with open(path or snapshot_path(dxf), encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data.get("files"), dict):
            return None
        old, new = os.path.splitext(str(data.get("dxf", "")))[0], os.path.splitext(os.path.basename(dxf))[0]
        files = data["files"]
        if old and old != new:                     # bản lưu chép / đổi tên cùng DXF: ghi về tên mới, không đụng bản cũ
            files = {new + fn[len(old):]: t for fn, t in files.items() if fn.startswith(old)}
        data["files"] = {fn: files[fn] for fn in owned(dxf, files)}      # bản lưu cũ có khi kèm file của bản vẽ khác
        return data
    except (OSError, ValueError, AttributeError):
        return None


def differs(dxf: str) -> bool:
    """Thông số hiện tại khác bản lưu (cần hỏi có khôi phục không)."""
    snap = load_snapshot(dxf)
    try:
        return snap is not None and snap["files"] != current_files(dxf)
    except (OSError, ValueError):          # file thông số đang bị giữ / hỏng: vẫn phải mở được bản vẽ
        logging.getLogger("jig2d3d").warning("Không so được bản lưu trạng thái của %s", dxf, exc_info=True)
        return False


def undo_path(dxf: str) -> str:
    return os.path.splitext(dxf)[0] + UNDO_EXT


def newer_than_snapshot(dxf: str, path: str = "") -> str:
    """Giờ sửa cuối của thông số hiện tại nếu MỚI HƠN bản lưu (khôi phục sẽ mất phần làm sau đó), ngược lại rỗng."""
    folder = os.path.dirname(os.path.abspath(dxf))
    try:
        if (load_snapshot(dxf, path) or {}).get("files") == current_files(dxf):
            return ""
        last = max((os.path.getmtime(os.path.join(folder, fn)) for fn in sidecars(dxf)), default=0.0)
        if last > os.path.getmtime(path or snapshot_path(dxf)) + 1:
            return datetime.datetime.fromtimestamp(last).strftime("%H:%M %d/%m/%Y")
    except OSError:
        pass
    return ""


def _block_names(dxf: str) -> set[str]:
    """Tên block chèn trong DXF, đọc lướt (không dựng ezdxf)."""
    import re
    try:
        with open(dxf, "rb") as f:
            data = f.read().replace(b"\r\n", b"\n")
    except OSError:
        return set()
    return {m.decode("utf-8", "replace") for m in re.findall(rb"\nAcDbBlockReference\n(?: *66\n[^\n]*\n)? *2\n([^\n]*)\n", data)}


def find_donor(dxf: str, blocks: set[str], tags=(), min_match: float = 0.8) -> tuple[str, int, int] | None:
    """Bản vẽ chưa có thông số nào (thường do vừa đổi tên / lưu thành tên khác): tìm trong cùng thư mục bộ thông số
    của bản vẽ khác mà hầu hết linh kiện trùng tên block. Không tính linh kiện tiêu chuẩn (ốc, chốt bản vẽ nào cũng có).
    File thông số chỉ ghi linh kiện đã điền, nên DXF cũ không còn (đúng là đổi tên) thì chỉ cần các linh kiện đó có mặt;
    DXF cũ vẫn còn (chép ra bản khác) thì phải trùng cả với linh kiện của bản vẽ này, kẻo nhận nhầm jig khác dùng chung
    vài tấm. blocks: tên block đang dùng; tags: tên các bộ của bản vẽ này.
    -> (tên bản vẽ cũ, số linh kiện trùng, số linh kiện của bản vẽ này) hoặc None."""
    folder = os.path.dirname(os.path.abspath(dxf))
    mine = {b for b in blocks if not is_standard(b)}
    if not mine or any(fn.endswith(".lapghep.json") for fn in sidecars(dxf)):
        return None
    found: dict[str, set[str]] = {}
    when: dict[str, float] = {}
    for fn in os.listdir(folder):
        if not fn.endswith(".lapghep.json"):
            continue
        path = os.path.join(folder, fn)
        try:
            data = json.loads(_read(path))
            names = {b for k in [*data, *data.get("_rows", [])]
                     if not k.startswith("_") and not is_standard(b := k.rpartition("#")[0])}
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        stem = fn[:-len(".lapghep.json")]
        for tag in tags:                                      # '<tên DXF>.<bộ>': gom các bộ của 1 bản vẽ
            if tag and stem.endswith("." + tag):
                stem = stem[:-len(tag) - 1]
                break
        else:                                                 # file của 1 bộ tên khác: chép sang sẽ thành file chung mọi bộ
            head, dot, _ = stem.rpartition(".")
            if tags and dot and head and not os.path.exists(path[:-len(".lapghep.json")] + ".dxf"):
                continue
        if stem and names:
            found.setdefault(stem, set()).update(names)
            when[stem] = max(when.get(stem, 0.0), os.path.getmtime(path))
    best = None
    for stem, names in found.items():
        hit = len(names & mine)
        need = len(names)
        if os.path.exists(os.path.join(folder, stem + ".dxf")):
            if len(_block_names(os.path.join(folder, stem + ".dxf")) & mine) < min_match * len(mine):
                need = max(need, len(mine))            # DXF cũ là jig khác
        if hit and hit >= min_match * need:
            rank = (hit, when[stem], stem)
            best = max(best, rank) if best else rank
    return (best[2], best[0], len(mine)) if best else None


def adopt(dxf: str, stem: str) -> int:
    """Chép bộ thông số của bản vẽ `stem` (cùng thư mục) cho bản vẽ này. -> số file đã chép."""
    folder = os.path.dirname(os.path.abspath(dxf))
    mine = os.path.splitext(os.path.basename(dxf))[0]
    n = 0
    for fn in sidecars(os.path.join(folder, stem + ".dxf")):
        target = os.path.join(folder, mine + fn[len(stem):])
        if not os.path.exists(target):
            safe_file.write_text(target, _read(os.path.join(folder, fn)))
            n += 1
    return n


def restore_snapshot(dxf: str, path: str = "") -> dict | None:
    """Ghi trả các file thông số đúng như lúc lưu. Trả về bản lưu (để lấy 'giao_dien'), None nếu không có.
    path: file bản lưu người dùng mở thẳng (rỗng = '<tên DXF>.trangthai.json').
    Thông số ngay trước khi khôi phục giữ ở '<tên DXF>.truockhoiphuc.json' (mở thẳng file đó để lấy lại)."""
    snap = load_snapshot(dxf, path)
    if snap is None:
        return None
    folder = os.path.dirname(os.path.abspath(dxf))
    now = current_files(dxf)
    if now and now != snap["files"]:
        undo = undo_path(dxf)
        if len(os.path.abspath(undo)) >= 260:      # đuôi này dài hơn .trangthai.json: khỏi vì nó mà không khôi phục được
            undo = os.path.join(folder, os.path.basename(undo)[:20] + UNDO_EXT)
        safe_file.write_json(undo, {
            "phien_ban": VERSION, "dxf": os.path.basename(dxf), "giao_dien": {}, "files": now,
            "luu_luc": datetime.datetime.now().isoformat(timespec="seconds")})
    for fn in sidecars(dxf):
        if fn not in snap["files"]:
            os.remove(os.path.join(folder, fn))
    for fn, text in snap["files"].items():
        fn = os.path.basename(fn)
        if fn.endswith(SUFFIXES):
            safe_file.write_text(os.path.join(folder, fn), text, force=True)     # nội dung cũ vừa đọc được, đã cất ở trên
            safe_file.read_ok(os.path.join(folder, fn))
    return snap


def saved_at(dxf: str, path: str = "") -> str:
    snap = load_snapshot(dxf, path)
    if not snap:
        return ""
    try:
        return datetime.datetime.fromisoformat(snap["luu_luc"]).strftime("%H:%M %d/%m/%Y")
    except (KeyError, ValueError):
        return str(snap.get("luu_luc", ""))
