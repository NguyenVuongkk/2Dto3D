"""[Bản độc lập, chỉ cần Python] Gộp các nét biên dạng (layer Outline/Profile) của Gerber thành nét liền, kín → DXF (LWPOLYLINE) + Gerber.

Dùng:  python -m jig2d3d.gerber_outline file.gko [--dung-sai 0.01] [--lop-ngoai-thoi]
Ra:    <tên>_bien.dxf  (biên ngoài lớn nhất ở layer BIEN_DANG, các biên kín còn lại ở BIEN_TRONG)
       <tên>_bien.gbr  (cùng nội dung, mỗi biên là 1 chuỗi D02 + D01/G02/G03 liền)
Đơn vị xuất: mm. Tâm cung G74 (1/4 vòng) được suy từ dấu I/J cho khớp bán kính.
"""
from __future__ import annotations

import argparse
import math
import os
import re
import sys
from dataclasses import dataclass

Pt = tuple[float, float]
_TOKEN = re.compile(r"%[^%]*%|[^*%]*\*")


@dataclass
class Seg:
    a: Pt
    b: Pt
    c: Pt | None = None      # tâm cung (None = đoạn thẳng)
    ccw: bool = True

    def rev(self) -> "Seg":
        return Seg(self.b, self.a, self.c, not self.ccw)


def _sweep(s: Seg) -> float:
    a0 = math.atan2(s.a[1] - s.c[1], s.a[0] - s.c[0])
    a1 = math.atan2(s.b[1] - s.c[1], s.b[0] - s.c[0])
    d = (a1 - a0) % (2 * math.pi) if s.ccw else (a0 - a1) % (2 * math.pi)
    return 2 * math.pi if d < 1e-9 else d


def parse(path: str) -> list[Seg]:
    text = open(path, "rb").read().decode("latin-1")
    m = re.search(r"%FS([LT])([AI])X(\d)(\d)Y(\d)(\d)", text)
    if not m:
        raise ValueError("Không thấy %FS – không phải Gerber RS-274X")
    trail, absolute = m.group(1) == "T", m.group(2) == "A"
    ni, nd = int(m.group(3)), int(m.group(4))
    k = 25.4 if "%MOIN" in text else 1.0

    def num(s: str) -> float:
        if "." in s:
            return float(s) * k
        neg = s.startswith("-")
        d = s.lstrip("+-")
        if trail:
            d = d.ljust(ni + nd, "0")
        v = int(d or "0") / 10 ** nd
        return (-v if neg else v) * k

    segs: list[Seg] = []
    cur: Pt = (0.0, 0.0)
    mode, quad = 1, 75
    for tok in _TOKEN.finditer(text):
        t = re.sub(r"\s+", "", tok.group(0))
        if not t or t[0] == "%" or t.startswith("G04"):
            continue
        for g in re.findall(r"G(\d+)", t):
            g = int(g)
            if g in (1, 2, 3):
                mode = g
            elif g in (74, 75):
                quad = g
        v = {a: num(b) for a, b in re.findall(r"([XYIJ])([+-]?[\d.]+)", t)}
        dm = re.search(r"D0?([123])\*$", t)
        if not dm:
            continue
        d = int(dm.group(1))
        if not absolute:
            raise ValueError("Toạ độ tương đối (incremental) chưa hỗ trợ")
        new = (v.get("X", cur[0]), v.get("Y", cur[1]))
        if d == 1 and math.dist(cur, new) + abs(v.get("I", 0)) + abs(v.get("J", 0)) > 1e-9:
            if mode == 1:
                if math.dist(cur, new) > 1e-9:
                    segs.append(Seg(cur, new))
            else:
                ccw = mode == 3
                i, j = v.get("I", 0.0), v.get("J", 0.0)
                if quad == 75:
                    c = (cur[0] + i, cur[1] + j)
                else:   # G74: I/J không dấu → thử 4 tổ hợp dấu, lấy cái cho bán kính khớp
                    best = None
                    for si in (1, -1):
                        for sj in (1, -1):
                            c = (cur[0] + si * abs(i), cur[1] + sj * abs(j))
                            err = abs(math.dist(c, cur) - math.dist(c, new))
                            sw = _sweep(Seg(cur, new, c, ccw))
                            if sw <= math.pi / 2 + 1e-6 and (best is None or err < best[0]):
                                best = (err, c)
                    c = best[1] if best else (cur[0] + i, cur[1] + j)
                s = Seg(cur, new, c, ccw)
                if math.dist(cur, new) < 1e-9:      # tròn trọn → 2 nửa
                    opp = (2 * c[0] - cur[0], 2 * c[1] - cur[1])
                    segs += [Seg(cur, opp, c, ccw), Seg(opp, cur, c, ccw)]
                else:
                    segs.append(s)
        cur = new
    return segs


def chain(segs: list[Seg], tol: float) -> tuple[list[list[Seg]], list[list[Seg]]]:
    """Nối đoạn thành chuỗi (khớp đầu–cuối trong dung sai). Trả (chuỗi kín, chuỗi hở)."""
    left = list(segs)
    closed, opened = [], []
    while left:
        ch = [left.pop(0)]
        grown = True
        while grown:
            grown = False
            for end in (True, False):
                while True:
                    p = ch[-1].b if end else ch[0].a
                    hit = None
                    for idx, s in enumerate(left):
                        if math.dist(s.a, p) <= tol:
                            hit = (idx, s if end else s.rev())
                        elif math.dist(s.b, p) <= tol:
                            hit = (idx, s.rev() if end else s)
                        if hit:
                            break
                    if not hit:
                        break
                    left.pop(hit[0])
                    n = hit[1]
                    if end:
                        n = Seg(p, n.b, n.c, n.ccw)
                        ch.append(n)
                    else:
                        n = Seg(n.a, p, n.c, n.ccw)
                        ch.insert(0, n)
                    grown = True
                    if math.dist(ch[0].a, ch[-1].b) <= tol:
                        break
                if math.dist(ch[0].a, ch[-1].b) <= tol:
                    break
            if math.dist(ch[0].a, ch[-1].b) <= tol:
                break
        if math.dist(ch[0].a, ch[-1].b) <= tol:
            ch[-1] = Seg(ch[-1].a, ch[0].a, ch[-1].c, ch[-1].ccw)
            closed.append(ch)
        else:
            opened.append(ch)
    return closed, opened


def _bbox_area(ch: list[Seg]) -> float:
    xs = [p for s in ch for p in (s.a[0], s.b[0])]
    ys = [p for s in ch for p in (s.a[1], s.b[1])]
    return (max(xs) - min(xs)) * (max(ys) - min(ys))


def to_vertices(ch: list[Seg]) -> list[tuple[float, float, float]]:
    out = []
    for s in ch:
        bulge = 0.0
        if s.c is not None:
            bulge = math.tan(_sweep(s) / 4) * (1 if s.ccw else -1)
        out.append((s.a[0], s.a[1], bulge))
    return out


def write_dxf(path: str, loops: list[list[Seg]]) -> None:
    """DXF R12 (POLYLINE + VERTEX có bulge, kín) – không cần thư viện ngoài, CAD nào cũng mở được."""
    o = ["0", "SECTION", "2", "ENTITIES"]
    for n, ch in enumerate(loops):
        o += ["0", "POLYLINE", "8", "BIEN_DANG" if n == 0 else "BIEN_TRONG", "66", "1", "70", "1"]
        for x, y, bl in to_vertices(ch):
            o += ["0", "VERTEX", "8", "BIEN_DANG" if n == 0 else "BIEN_TRONG", "10", f"{x:.5f}", "20", f"{y:.5f}", "42", f"{bl:.8f}"]
        o += ["0", "SEQEND"]
    o += ["0", "ENDSEC", "0", "EOF"]
    open(path, "w").write("\n".join(o) + "\n")


def write_gerber(path: str, loops: list[list[Seg]]) -> None:
    f = lambda v: str(round(v * 1e5))
    o = ["%FSLAX35Y35*%", "%MOMM*%", "%ADD10C,0.1*%", "G75*", "D10*"]
    for ch in loops:
        o.append(f"X{f(ch[0].a[0])}Y{f(ch[0].a[1])}D02*")
        for s in ch:
            if s.c is None:
                o.append(f"G01*X{f(s.b[0])}Y{f(s.b[1])}D01*")
            else:
                o.append(f"G0{3 if s.ccw else 2}*X{f(s.b[0])}Y{f(s.b[1])}"
                         f"I{f(s.c[0] - s.a[0])}J{f(s.c[1] - s.a[1])}D01*")
    o.append("M02*")
    open(path, "w").write("\n".join(o) + "\n")


def merge_outline(src: str, tol: float = 0.01, outer_only: bool = False) -> dict:
    segs = parse(src)
    closed, opened = chain(segs, tol)
    closed.sort(key=_bbox_area, reverse=True)
    if outer_only:
        closed = closed[:1]
    base = os.path.splitext(src)[0]
    if closed:
        write_dxf(base + "_bien.dxf", closed)
        write_gerber(base + "_bien.gbr", closed)
    return {"segs": len(segs), "closed": len(closed), "open": opened,
            "dxf": base + "_bien.dxf" if closed else None}



def draw(canvas, loops, w=560, h=360):
    canvas.delete("all")
    pts = []
    for ch in loops:
        for s in ch:
            pts += [s.a, s.b]
            if s.c is not None:
                r = math.dist(s.c, s.a)
                pts += [(s.c[0] - r, s.c[1] - r), (s.c[0] + r, s.c[1] + r)]
    if not pts:
        return
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    k = 0.92 * min(w / max(x1 - x0, 1e-6), h / max(y1 - y0, 1e-6))
    T = lambda p: ((p[0] - x0) * k + 10, h - ((p[1] - y0) * k) - 10 + 0)
    for n, ch in enumerate(loops):
        col = "#d33" if n == 0 else "#27a"
        for s in ch:
            if s.c is None:
                canvas.create_line(*T(s.a), *T(s.b), fill=col, width=2)
            else:
                sw = _sweep(s)
                a0 = math.atan2(s.a[1] - s.c[1], s.a[0] - s.c[0])
                r = math.dist(s.c, s.a)
                m = max(4, int(sw * 12))
                q = [(s.c[0] + r * math.cos(a0 + (1 if s.ccw else -1) * sw * i / m),
                      s.c[1] + r * math.sin(a0 + (1 if s.ccw else -1) * sw * i / m)) for i in range(m + 1)]
                canvas.create_line(*[v for p in q for v in T(p)], fill=col, width=2)


def gui():
    import tkinter as tk
    from tkinter import filedialog, ttk
    root = tk.Tk()
    root.title("Gerber → biên dạng liền kín")
    tol = tk.DoubleVar(value=0.01)
    outer = tk.BooleanVar(value=False)
    top = ttk.Frame(root, padding=8)
    top.pack(fill="x")
    ttk.Label(top, text="Dung sai khe hở (mm):").pack(side="left")
    ttk.Spinbox(top, from_=0, to=5, increment=0.01, textvariable=tol, width=6).pack(side="left", padx=4)
    ttk.Checkbutton(top, text="Chỉ biên ngoài", variable=outer).pack(side="left", padx=10)
    cv = tk.Canvas(root, width=560, height=360, bg="white")
    cv.pack(padx=8)
    log = tk.Text(root, height=8, width=70)
    log.pack(padx=8, pady=8)

    def pick():
        fs = filedialog.askopenfilenames(title="Chọn file Gerber lớp Outline/Profile")
        for f in fs:
            try:
                segs = parse(f)
                closed, opened = chain(segs, tol.get())
                closed.sort(key=_bbox_area, reverse=True)
                if outer.get():
                    closed = closed[:1]
                msg = f"{os.path.basename(f)}: {len(segs)} đoạn → {len(closed)} biên kín"
                if opened:
                    msg += f", {len(opened)} chuỗi HỞ (thử tăng dung sai)"
                    loops = closed + opened
                else:
                    loops = closed
                if closed:
                    base = os.path.splitext(f)[0]
                    write_dxf(base + "_bien.dxf", closed)
                    write_gerber(base + "_bien.gbr", closed)
                    msg += f"\n   → {base}_bien.dxf / _bien.gbr"
                draw(cv, loops)
            except Exception as ex:
                msg = f"{os.path.basename(f)}: LỖI {ex}"
            log.insert("end", msg + "\n")
            log.see("end")

    ttk.Button(top, text="Chọn file Gerber…", command=pick).pack(side="right")
    root.mainloop()


if __name__ == "__main__":
    gui()
