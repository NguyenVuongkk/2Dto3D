"""Rút gọn file DXF / Gerber để mở và lưu nhanh – chỉ dùng thư viện chuẩn Python.

DXF  : đọc thẳng cặp mã–giá trị (không dựng đối tượng nên rất nhanh), bỏ ảnh thu nhỏ, làm tròn toạ độ,
       cắt số 0 thừa, bỏ nét dài 0 / nét trùng nhau, (tuỳ chọn) bỏ XDATA, ghi dạng nhị phân (nhỏ + nạp nhanh nhất).
Gerber: RS-274X – bỏ chú thích G04 / thuộc tính %TF %TA %TO, giảm số chữ số thập phân, bỏ toạ độ lặp, bỏ dòng trống.

Dùng:  python -m jig2d3d.slim [--nhiphan] [--so-le N] file1.dxf file2.gbr ...   (không tham số: mở cửa sổ)
"""
from __future__ import annotations

import argparse
import os
import re
import struct
import sys
from dataclasses import dataclass


@dataclass
class Options:
    decimals: int = 4            # số lẻ giữ lại cho toạ độ DXF (mm); Gerber: mặc định 4 (mm) / 5 (inch)
    binary: bool = False         # DXF: ghi nhị phân
    drop_xdata: bool = False     # DXF: bỏ dữ liệu mở rộng (mã >= 1000, trừ khi cần cho liên kết STEP)
    dedupe: bool = True          # DXF: bỏ nét dài 0 / nét trùng hệt
    gerber_decimals: int | None = None


# ───────────────────────────── DXF ─────────────────────────────

_BIN_SENTINEL = b"AutoCAD Binary DXF\r\n\x1a\x00"


def _is_float_code(c: int) -> bool:
    return (10 <= c <= 59) or (110 <= c <= 149) or (210 <= c <= 239) or (460 <= c <= 469) or (1010 <= c <= 1059)


def _bin_kind(c: int) -> str:
    if _is_float_code(c):
        return "d"
    if 60 <= c <= 79 or 170 <= c <= 179 or 270 <= c <= 289 or 370 <= c <= 389 or 400 <= c <= 409 or 1060 <= c <= 1070:
        return "h"
    if 90 <= c <= 99 or 420 <= c <= 429 or 440 <= c <= 459 or c == 1071:
        return "i"
    if 160 <= c <= 169:
        return "q"
    if 290 <= c <= 299:
        return "b"
    if 310 <= c <= 319 or c == 1004:
        return "x"
    return "s"


def _fmt(v: float, nd: int) -> str:
    s = f"{round(v, nd):.{nd}f}" if nd >= 0 else repr(v)
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


_ZERO_LEN = {"LINE"}
_DEDUPE = {"LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POINT", "TEXT", "MTEXT", "ELLIPSE", "SPLINE"}
_SKIP_KEYS = {5, 105, 330}


def _read_pairs(data: bytes) -> list[tuple[int, str]]:
    lines = data.decode("latin-1").splitlines()
    out = []
    for i in range(0, len(lines) - 1, 2):
        out.append((int(lines[i]), lines[i + 1].strip() if int(lines[i]) not in (1, 3, 7) else lines[i + 1]))
    return out


def slim_dxf(src: str, dst: str, opt: Options) -> None:
    with open(src, "rb") as f:
        data = f.read()
    if data.startswith(b"AutoCAD Binary DXF"):
        raise ValueError("File đã là DXF nhị phân – không cần rút gọn thêm")
    pairs = _read_pairs(data)
    out: list[tuple[int, str]] = []
    n = len(pairs)
    i = 0
    nd = opt.decimals
    while i < n:
        code, val = pairs[i]
        if code == 0 and val == "SECTION" and i + 1 < n:
            name = pairs[i + 1][1]
            j = i
            while j < n and not (pairs[j][0] == 0 and pairs[j][1] == "ENDSEC"):
                j += 1
            j = min(j + 1, n)
            if name == "THUMBNAILIMAGE":
                i = j
                continue
            out.extend(_slim_section(pairs[i:j], name, opt, nd))
            i = j
            continue
        out.append((code, val))
        i += 1
    version = ""
    for k, (c, v) in enumerate(out[:-1]):
        if c == 9 and v == "$ACADVER":
            version = out[k + 1][1]
            break
    binary = opt.binary and version >= "AC1012"
    if binary:
        _write_binary(dst, out)
    else:
        with open(dst, "wb") as f:
            f.write("".join(f"{c}\n{v}\n" for c, v in out).encode("latin-1"))


def _slim_section(sec: list[tuple[int, str]], name: str, opt: Options, nd: int) -> list[tuple[int, str]]:
    geom = name in ("ENTITIES", "BLOCKS")
    out: list[tuple[int, str]] = []
    # tách thành các đối tượng (bắt đầu bằng mã 0)
    chunks: list[list[tuple[int, str]]] = []
    for p in sec:
        if p[0] == 0 or not chunks:
            chunks.append([p])
        else:
            chunks[-1].append(p)
    seen: set = set()
    for ch in chunks:
        kind = ch[0][1]
        if kind == "BLOCK":
            seen = set()
        body = []
        in_xd = False
        keep_xdata = False
        for c, v in ch:
            if c >= 1000 and geom and opt.drop_xdata:
                if c == 1001:
                    keep_xdata = v == "JIG2D3D"
                if not keep_xdata:
                    continue
            if _is_float_code(c):
                try:
                    x = float(v)
                    if geom and 10 <= c <= 59 and nd >= 0 and not (210 <= c <= 239):
                        d = max(nd, 8) if c == 42 else nd
                        v = _fmt(x, d)
                    else:
                        v = _fmt(x, 12)
                except ValueError:
                    pass
            body.append((c, v))
        if geom and opt.dedupe and kind in _DEDUPE:
            if kind in _ZERO_LEN:
                d = dict((c, v) for c, v in body if c in (10, 20, 11, 21))
                if d.get(10) == d.get(11) and d.get(20) == d.get(21) and d.get(10) is not None:
                    continue
            key = (kind, tuple(p for p in body[1:] if p[0] not in _SKIP_KEYS))
            if key in seen:
                continue
            seen.add(key)
        out.extend(body)
    return out


def _write_binary(dst: str, pairs: list[tuple[int, str]]) -> None:
    buf = bytearray(_BIN_SENTINEL)
    for c, v in pairs:
        buf += struct.pack("<h", c)
        k = _bin_kind(c)
        try:
            if k == "d":
                buf += struct.pack("<d", float(v))
            elif k == "h":
                buf += struct.pack("<h", int(v))
            elif k == "i":
                buf += struct.pack("<i", int(v))
            elif k == "q":
                buf += struct.pack("<q", int(v))
            elif k == "b":
                buf += struct.pack("<B", int(v))
            elif k == "x":
                raw = bytes.fromhex(v)
                buf += struct.pack("<B", len(raw)) + raw
            else:
                buf += v.encode("latin-1") + b"\x00"
        except (ValueError, struct.error):
            raise ValueError(f"Không ghi nhị phân được mã {c}: {v!r}")
    with open(dst, "wb") as f:
        f.write(buf)


# ───────────────────────────── Gerber ─────────────────────────────

_TOKEN = re.compile(r"%[^%]*%|[^*%]*\*")
_COORD = re.compile(r"([XYIJ])([+-]?\d+(?:\.\d*)?)")
_DROP_EXT = ("TF", "TA", "TO", "TD")


def _is_gerber_text(head: str) -> bool:
    return "%FS" in head or "G04" in head or "%MO" in head


def slim_gerber(src: str, dst: str, opt: Options) -> None:
    with open(src, "rb") as f:
        text = f.read().decode("latin-1")
    inch = "%MOIN" in text
    m = re.search(r"%FS([LT])([AI])X(\d)(\d)Y(\d)(\d)", text)
    fmt_nd = int(m.group(4)) if m else None
    can_round = bool(m) and m.group(1) == "L" and m.group(2) == "A"
    target = opt.gerber_decimals if opt.gerber_decimals is not None else (5 if inch else 4)
    new_nd = min(fmt_nd, target) if fmt_nd is not None else None
    div = 10 ** (fmt_nd - new_nd) if can_round and new_nd is not None else 1
    out: list[str] = []
    line_len = 0
    last = {"X": None, "Y": None}
    skipping = can_round or (m is not None and m.group(2) == "A")
    for tok in _TOKEN.finditer(text):
        t = re.sub(r"\s+", "", tok.group(0))
        if not t:
            continue
        if t[0] == "%":
            if t[1:3] in _DROP_EXT or t[1:3] == "LN":
                continue
            if t.startswith("%FS") and can_round and div > 1:
                t = re.sub(r"X(\d)\d", lambda mm: f"X{mm.group(1)}{new_nd}", t, count=1)
                t = re.sub(r"Y(\d)\d", lambda mm: f"Y{mm.group(1)}{new_nd}", t, count=1)
            out.append(t + "\n")
            line_len = 0
            continue
        if t.startswith("G04"):
            continue
        if skipping and "." not in t:
            def cvt(mm):
                ax, num = mm.group(1), int(mm.group(2))
                if div > 1:
                    num = (abs(num) + div // 2) // div * (1 if num >= 0 else -1)
                if ax in "XY":
                    if last[ax] == num:
                        return ""
                    last[ax] = num
                return f"{ax}{num}"
            t = _COORD.sub(cvt, t)
        if t == "*":
            continue
        if line_len + len(t) > 250:
            out.append("\n")
            line_len = 0
        out.append(t)
        line_len += len(t)
    with open(dst, "wb") as f:
        f.write("".join(out).encode("latin-1"))


# ───────────────────────────── chung ─────────────────────────────

GERBER_EXT = {".gbr", ".ger", ".gtl", ".gbl", ".gts", ".gbs", ".gto", ".gbo", ".gtp", ".gbp", ".gko", ".gm1", ".gml",
              ".gtx", ".gbx", ".g1", ".g2", ".pho", ".art"}


def slim_file(src: str, dst: str | None = None, opt: Options | None = None) -> tuple[int, int]:
    """Rút gọn 1 file, trả (kích thước cũ, kích thước mới). dst None → <tên>_slim<đuôi>."""
    opt = opt or Options()
    base, ext = os.path.splitext(src)
    dst = dst or f"{base}_slim{ext}"
    e = ext.lower()
    if e == ".dxf":
        slim_dxf(src, dst, opt)
    elif e in GERBER_EXT:
        slim_gerber(src, dst, opt)
    else:
        with open(src, "rb") as f:
            head = f.read(4096).decode("latin-1")
        if not _is_gerber_text(head):
            raise ValueError("Chỉ hỗ trợ .dxf và Gerber (.gbr, .gtl, .gbl, .gto, .gko…)")
        slim_gerber(src, dst, opt)
    return os.path.getsize(src), os.path.getsize(dst)


def _gui() -> None:
    import threading
    import tkinter as tk
    from tkinter import filedialog, ttk

    root = tk.Tk()
    root.title("Rút gọn DXF / Gerber")
    root.geometry("640x420")
    nhiphan = tk.BooleanVar(value=True)
    xdata = tk.BooleanVar(value=False)
    sole = tk.IntVar(value=4)
    fr = ttk.Frame(root, padding=8)
    fr.pack(fill="x")
    ttk.Checkbutton(fr, text="DXF nhị phân (nhỏ + nạp nhanh nhất)", variable=nhiphan).grid(row=0, column=0, sticky="w")
    ttk.Checkbutton(fr, text="Bỏ XDATA", variable=xdata).grid(row=0, column=1, sticky="w", padx=12)
    ttk.Label(fr, text="Số lẻ:").grid(row=0, column=2)
    ttk.Spinbox(fr, from_=0, to=8, textvariable=sole, width=4).grid(row=0, column=3)
    log = tk.Text(root, height=18)
    log.pack(fill="both", expand=True, padx=8, pady=8)

    def run(files):
        opt = Options(decimals=sole.get(), binary=nhiphan.get(), drop_xdata=xdata.get(),
                      gerber_decimals=sole.get())
        for f in files:
            try:
                a, b = slim_file(f, None, opt)
                msg = f"{os.path.basename(f)}: {a/1e6:.2f} MB → {b/1e6:.2f} MB ({100 - 100*b/max(a,1):.0f}% nhỏ hơn)\n"
            except Exception as ex:
                msg = f"{os.path.basename(f)}: LỖI {ex}\n"
            root.after(0, lambda m=msg: log.insert("end", m))
        root.after(0, lambda: log.insert("end", "Xong. File mới có hậu tố _slim cạnh file gốc.\n"))

    def pick():
        files = filedialog.askopenfilenames(filetypes=[("DXF / Gerber", "*.dxf *.gbr *.ger *.gtl *.gbl *.gts *.gbs *.gto *.gbo *.gko *.gm1"), ("Tất cả", "*.*")])
        if files:
            threading.Thread(target=run, args=(files,), daemon=True).start()

    ttk.Button(fr, text="Chọn file…", command=pick).grid(row=0, column=4, padx=12)
    root.mainloop()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Rút gọn DXF / Gerber")
    ap.add_argument("files", nargs="*")
    ap.add_argument("--nhiphan", action="store_true", help="DXF ghi nhị phân")
    ap.add_argument("--so-le", type=int, default=4, help="số lẻ giữ lại (mặc định 4)")
    ap.add_argument("--bo-xdata", action="store_true", help="DXF: bỏ XDATA")
    ap.add_argument("--ghi-de", action="store_true", help="ghi đè file gốc (mặc định tạo _slim)")
    a = ap.parse_args(argv)
    if not a.files:
        _gui()
        return 0
    opt = Options(decimals=a.so_le, binary=a.nhiphan, drop_xdata=a.bo_xdata, gerber_decimals=a.so_le)
    rc = 0
    for f in a.files:
        try:
            if a.ghi_de:
                tmp = f + ".tmp"
                x, y = slim_file(f, tmp, opt)
                os.replace(tmp, f)
            else:
                x, y = slim_file(f, None, opt)
            print(f"{f}: {x} → {y} byte ({100 - 100*y/max(x,1):.0f}% nhỏ hơn)")
        except Exception as ex:
            print(f"{f}: LỖI {ex}")
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
