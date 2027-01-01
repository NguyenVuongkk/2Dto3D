"""Mạch tự dựng cho test Jig từ PCB: cùng 1 mạch ghi ra ODB++ và ra Gerber + BOM + pick and place, không dùng file của khách.

Bo 40 × 30, panel 2 × 2 (bước 42 × 32, gốc bo đầu ở 5, 5; viền panel 92 × 72). Mặt BOT ít linh kiện hơn nên úp xuống jig.
"""
from __future__ import annotations

import csv
import io
import math
import os
import tarfile
import zipfile

import numpy as np

W, H, DX, DY, X0, Y0 = 40.0, 30.0, 42.0, 32.0, 5.0, 5.0
PANEL = (92.0, 72.0)
# vỏ: (dài, rộng, [(x, y, dài pad, rộng pad)])
PACKS = {
    "R0603": (1.6, 0.8, [(-0.8, 0, 0.8, 0.9), (0.8, 0, 0.8, 0.9)]),
    "C0805": (2.0, 1.25, [(-0.95, 0, 1.0, 1.3), (0.95, 0, 1.0, 1.3)]),
    "SOIC8": (4.9, 3.9, [(s * 2.7, 1.905 - 1.27 * k, 1.55, 0.6) for s in (-1, 1) for k in range(4)]),
    "SOT23": (2.9, 1.3, [(-0.95, -1.0, 0.9, 0.8), (0.95, -1.0, 0.9, 0.8), (0, 1.0, 0.9, 0.8)]),
    "IND5050": (5.0, 5.0, [(-1.9, 0, 1.5, 4.5), (1.9, 0, 1.5, 4.5)]),
}
# ký hiệu: (mặt, x, y, góc nhìn từ TOP, vỏ, mã, cao)
PARTS = {
    "U1": ("T", 12, 18, 0, "SOIC8", "LM358DR", 1.75), "Q1": ("T", 20, 8, 0, "SOT23", "AO3400A", 1.1),
    "R1": ("T", 25, 22, 0, "R0603", "RC0603-10K", 0.55), "R2": ("T", 25, 18, 90, "R0603", "RC0603-10K", 0.55),
    "R3": ("T", 25, 14, 0, "R0603", "RC0603-1K", 0.55), "R4": ("T", 30, 14, 90, "R0603", "RC0603-1K", 0.55),
    "C1": ("T", 32, 22, 0, "C0805", "CL21A106", 1.35), "C2": ("T", 32, 18, 0, "C0805", "CL21A106", 1.35),
    "C3": ("T", 18, 25, 90, "C0805", "CL21A106", 1.35), "R8": ("T", 14, 10, 0, "R0603", "RC0603-1K", 0.55),
    "R5": ("B", 30, 8, 0, "R0603", "RC0603-10K", 0.55), "R6": ("B", 34, 8, 90, "R0603", "RC0603-10K", 0.55),
    "R7": ("B", 34, 12, 90, "R0603", "RC0603-10K", 0.55), "C5": ("B", 20, 18, 0, "C0805", "CL21A106", 1.35),
    "C6": ("B", 24, 18, 0, "C0805", "CL21A106", 1.35), "L1": ("B", 10, 24, 0, "IND5050", "SWPA5040", 4.8),
}
PINS = ((8.0, 6.0), (10.54, 6.0))           # J1: đầu cắm ở mặt TOP, chân lỗ Ø1.0 thò xuống mặt BOT
HEIGHTS = {p[5]: p[6] for p in PARTS.values()}


def turn(angle: float, flip: bool) -> np.ndarray:
    a = math.radians(angle)
    m = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    return m @ np.diag([-1.0, 1.0]) if flip else m


def pads_of(ref: str) -> list[tuple[float, float, float, float]]:
    """(x, y, rộng theo X, rộng theo Y) của từng pad trên bo đơn."""
    side, x, y, angle, pack, *_ = PARTS[ref]
    m, swap = turn(angle, side == "B"), angle % 180 == 90
    return [(*(m @ (px, py) + (x, y)), *((b, a) if swap else (a, b))) for px, py, a, b in PACKS[pack][2]]


def origins() -> list[tuple[float, float]]:
    return [(X0 + i * DX, Y0 + j * DY) for j in range(2) for i in range(2)]


# ------------------------------------------------------------------ ODB++
def odb_files(heights: bool = True, units: str = "MM", flip: bool = False, skip=()) -> dict[str, bytes]:
    """{đường dẫn: nội dung}. flip: hàng trên của panel lật mặt (panel âm dương)."""
    k = 1.0 if units == "MM" else 1 / 25.4
    n = lambda *v: " ".join(f"{x * k:.7g}" for x in v)  # noqa: E731
    head = f"UNITS={units}\n"

    def profile(w, h):
        return head + f"S P 0\nOB {n(0, 0)} I\nOS {n(w, 0)}\nOS {n(w, h)}\nOS {n(0, h)}\nOS {n(0, 0)}\nOE\nSE\n"
    names = [*PACKS, "HDR1X2"]
    eda = head + "HDR tu dung\nLYR top bot\n@0 .comp_height\n"
    for p, (w, h, pads) in PACKS.items():
        eda += f"PKG {p} 1.27 {n(-w / 2, -h / 2, w / 2, h / 2)};\nRC {n(-w / 2, -h / 2, w, h)}\n"
        for i, (x, y, a, b) in enumerate(pads):
            eda += f"PIN {i + 1} S {n(x, y)} 0 E S\nRC {n(x - a / 2, y - b / 2, a, b)}\n"
    eda += f"PKG HDR1X2 2.54 {n(-1.3, -1.3, 3.84, 1.3)};\nRC {n(-1.3, -1.3, 5.14, 2.6)}\n"
    for i, x in enumerate((0.0, 2.54)):
        eda += f"PIN {i + 1} T {n(x, 0)} 0 E T\nCR {n(x, 0, 0.5)}\n"

    def comps(side):
        out, k2 = head + "@0 .comp_height\n@1 .comp_mount_type\n", 0
        for ref, (s, x, y, angle, pack, code, high) in PARTS.items():
            if s != side or ref in skip:
                continue
            prop = f"0={high * k:.7g},1=1" if heights else "1=1"
            out += f"CMP {names.index(pack)} {n(x, y)} {(360 - angle) % 360} {'M' if s == 'B' else 'N'} {ref} {code} ;{prop}\n"
            out += "".join(f"TOP {i} {n(px, py)} 0 N {i} 0 {i + 1}\n" for i, (px, py, _, _) in enumerate(pads_of(ref)))
            k2 += 1
        if side == "T":
            out += f"CMP {names.index('HDR1X2')} {n(*PINS[0])} 0 N J1 HDR-2 ;0={8.5 * k:.7g},1=2\n"
            out += "".join(f"TOP {i} {n(*p)} 0 N {i} 0 {i + 1}\n" for i, p in enumerate(PINS))
        return out
    rows = [(Y0, "NO", 2)] if not flip else [(Y0, "NO", 1), (Y0 + DY, "YES", 1)]
    rep = "".join(f"STEP-REPEAT {{\n   NAME=PCB\n   X={(X0 + (W if f == 'YES' else 0)) * k:.7g}\n   Y={y * k:.7g}\n   DX={DX * k:.7g}\n   DY={DY * k:.7g}\n"
                  f"   NX=2\n   NY={ny}\n   ANGLE=0\n   FLIP={f}\n   MIRROR=NO\n}}\n" for y, f, ny in rows)
    files = {
        "matrix/matrix": "STEP {\n COL=1\n NAME=PCB\n}\n", "misc/info": head,
        "steps/pcb/stephdr": head + "X_DATUM=0\nY_DATUM=0\n", "steps/pcb/profile": profile(W, H), "steps/pcb/eda/data": eda,
        "steps/pcb/layers/comp_+_top/components": comps("T"), "steps/pcb/layers/comp_+_bot/components": comps("B"),
        "steps/panel/stephdr": head + "X_DATUM=0\nY_DATUM=0\n" + rep, "steps/panel/profile": profile(*PANEL),
    }
    return {f"job/{f}": t.encode() for f, t in files.items()}


def compress(data: bytes) -> bytes:
    """Nén kiểu .Z của UNIX (chỉ dùng mã 9 bit rồi xoá bảng): đủ để thử phần giải nén của pcb_odb."""
    codes, table, free, cur = [], {bytes((i,)): i for i in range(256)}, 257, b""
    for b in data:
        nxt = cur + bytes((b,))
        if nxt in table:
            cur = nxt
            continue
        codes.append(table[cur])
        table[nxt], free, cur = free, free + 1, bytes((b,))
        if free == 511:
            codes.append(256)
            table, free = {bytes((i,)): i for i in range(256)}, 257
    codes.append(table[cur])
    out = bytearray(b"\x1f\x9d\x90")
    k = 0
    while k < len(codes):                                   # 8 mã 1 cụm; sau mã xoá bảng thì bỏ phần còn lại của cụm
        part = codes[k:k + 8]
        if 256 in part:
            part = part[:part.index(256) + 1]
        word = sum(c << (9 * i) for i, c in enumerate(part))
        size = 9 if len(part) == 8 or 256 in part else math.ceil(9 * len(part) / 8)
        out += word.to_bytes(size, "little")
        k += len(part)
    return bytes(out)


def write_odb(path, how: str = "dir", **kw) -> str:
    """how: dir / tgz / zip / Z (thư mục, các file to nén .Z)."""
    files, path = odb_files(**kw), str(path)
    if how == "tgz":
        with tarfile.open(path + ".tgz", "w:gz") as t:
            for n, d in files.items():
                i = tarfile.TarInfo(n)
                i.size = len(d)
                t.addfile(i, io.BytesIO(d))
        return path + ".tgz"
    if how == "zip":
        with zipfile.ZipFile(path + ".zip", "w", zipfile.ZIP_DEFLATED) as z:
            for n, d in files.items():
                z.writestr(n, d)
        return path + ".zip"
    for n, d in files.items():
        if how == "Z" and n.endswith(("components", "eda/data")):
            n, d = n + ".Z", compress(d)
        full = os.path.join(path, *n.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(d)
    return path


# ------------------------------------------------------------------ Gerber + khoan + BOM + pick and place
def _xy(x, y) -> str:
    return f"X{round(x * 1e6)}Y{round(y * 1e6)}"


def gerber(kind: str, body: str, apertures: str = "") -> str:
    return f"%TF.FileFunction,{kind}*%\n%FSLAX46Y46*%\n%MOMM*%\n%LPD*%\n{apertures}G01*\n{body}M02*\n"


def outline_gerber(w: float = PANEL[0], h: float = PANEL[1]) -> str:
    pts = [(0, 0), (w, 0), (w, h), (0, h), (0, 0)]
    return gerber("Profile,NP", "D10*\n" + "".join(f"{_xy(*p)}D0{1 if n else 2}*\n" for n, p in enumerate(pts)), "%ADD10C,0.1*%\n")


def paste_gerber(side: str) -> str:
    """Mọi pad của mọi bo; con nào sót trong pick and place thì ở đây vẫn có pad."""
    sizes, body = {}, ""
    for ox, oy in origins():
        for ref, p in PARTS.items():
            if p[0] == side:
                for x, y, a, b in pads_of(ref):
                    d = sizes.setdefault((a, b), 10 + len(sizes))
                    body += f"D{d}*\n{_xy(ox + x, oy + y)}D03*\n"
    return gerber(f"Paste,{'Top' if side == 'T' else 'Bot'}", body, "".join(f"%ADD{d}R,{a}X{b}*%\n" for (a, b), d in sizes.items()))


def drill() -> str:
    out = "M48\nMETRIC\n; #@! TF.FileFunction,Plated,1,2,PTH\nT1C0.300\nT2C1.000\n%\nG90\nG05\nT1\n"
    out += "".join(f"X{ox + x:.3f}Y{oy + y:.3f}\n" for ox, oy in origins() for x, y in ((5, 15), (36, 26)))
    return out + "T2\n" + "".join(f"X{ox + x:.3f}Y{oy + y:.3f}\n" for ox, oy in origins() for x, y in PINS) + "M30\n"


def place_csv(shift=(0.0, 0.0), skip=(), package: bool = True) -> str:
    """Chỉ 1 bo, gốc toạ độ lệch `shift` so với Gerber như file thật hay gặp."""
    s = io.StringIO()
    w = csv.writer(s)
    w.writerow(["Designator", *(["Footprint"] if package else []), "Mid X", "Mid Y", "Rotation", "Layer"])
    for ref, (side, x, y, angle, pack, *_) in PARTS.items():
        if ref not in skip:
            w.writerow([ref, *([pack] if package else []), f"{x + shift[0]:.3f}mm", f"{y + shift[1]:.3f}mm", angle, "TopLayer" if side == "T" else "BottomLayer"])
    return s.getvalue()


def bom_csv(skip=()) -> str:
    lines: dict[str, list[str]] = {}
    for ref, p in PARTS.items():
        if ref not in skip:
            lines.setdefault(p[5], []).append(ref)
    s = io.StringIO()
    w = csv.writer(s)
    w.writerow(["Comment", "Designator", "Footprint", "Manufacturer Part Number"])
    for code, refs in lines.items():
        w.writerow(["x", ",".join(refs), PARTS[refs[0]][4], code])
    return s.getvalue()


def write_gerber(folder, shift=(100.0, -20.0), skip=(), **names) -> str:
    """Thư mục file khách gửi khi không có ODB++. names: bỏ bớt file bằng <tên>=None."""
    files = {"panel.GKO": outline_gerber(), "panel.GTP": paste_gerber("T"), "panel.GBP": paste_gerber("B"), "panel.DRL": drill(),
             "pick place.csv": place_csv(shift, skip), "bom.csv": bom_csv(skip)}
    os.makedirs(folder, exist_ok=True)
    for n, text in files.items():
        if names.get(n.split(".")[-1].lower() if n.startswith("panel") else n.split()[0].split(".")[0], "") is not None:
            with open(os.path.join(folder, n), "w", encoding="utf-8") as f:
                f.write(text)
    return str(folder)
