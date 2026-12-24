"""Đọc nhanh bản vẽ lắp ghép có chèn mạch in (Gerber): hàng chục nghìn nét nằm ở layer phần mềm bỏ qua.

ezdxf dựng 1 đối tượng Python cho từng nét, file 16 MB mất nhiều giây, trong khi các nét đó không thuộc linh kiện nào.
Ở đây chúng được rút khỏi nội dung file trước khi đưa cho ezdxf; toạ độ vẫn giữ lại (LightLines) để đếm, và để dựng
đúng các nét ấy khi có linh kiện cần phân tích (JigModel._load_later).

Chỉ rút LWPOLYLINE toàn đoạn thẳng ở dạng thông thường. Gặp gì khác lạ (cung, xdata, mặt phẳng nghiêng, đỉnh trùng,
không gian giấy…) thì để nguyên cho ezdxf. File không có khung 'lapghep' hoặc ít nét thì không dùng cách này.
Tài liệu trả về THIẾU các nét đã rút: không dùng để vẽ 2D hay ghi lại file.
"""
from __future__ import annotations

import io
import re

import numpy as np

MIN_LINES = 3000              # rút được ít hơn chừng này thì lợi không đáng, đọc bình thường
_SECTION = re.compile(rb"\n *0\nSECTION\n *2\nENTITIES\n")
_ENTITY = re.compile(rb"\n *0\n(?=[A-Z_0-9]*[A-Z])")        # sau giá trị '0' luôn là mã nhóm (số) nên không nhận nhầm
_NAME = b"LWPOLYLINE\n"
# mã nhóm không làm đổi hình của nét thẳng: mã số đối tượng, chủ, lớp con, layer, kiểu nét, màu, ẩn, cỡ, bề rộng, cao độ
_PLAIN = frozenset(b"5 330 100 8 6 62 60 48 370 420 430 440 90 70 43 40 41 91 38 39 10 20 42".split())


class LightLines:
    """Các nét đã rút: layer[i], handle[i], closed[i], đỉnh xy[start[i]:start[i + 1]]."""

    def __init__(self, layer: list[str], handle: list[str], closed: np.ndarray, start: np.ndarray, xy: np.ndarray):
        self.layer, self.handle, self.closed, self.start, self.xy = layer, handle, closed, start, xy
        self.by_layer: dict[str, list[int]] = {}
        for i, n in enumerate(layer):
            self.by_layer.setdefault(n, []).append(i)

    def points(self, i: int) -> np.ndarray:
        """Đỉnh của nét i, nét khép kín thì đỉnh cuối trùng đỉnh đầu."""
        p = self.xy[self.start[i]:self.start[i + 1]]
        if self.closed[i] and (p[0] != p[-1]).any():
            return np.vstack([p, p[:1]])
        return p.copy()

    def centers(self) -> np.ndarray:
        """Tâm hộp bao từng nét."""
        at = self.start[:-1]
        return (np.minimum.reduceat(self.xy, at) + np.maximum.reduceat(self.xy, at)) / 2


def load(path: str, kind_of):
    """(tài liệu ezdxf thiếu các nét đã rút, LightLines); None = không áp dụng được, hãy đọc bình thường.
    kind_of(tên layer) -> loại theo quy tắc tên (core/rules.py)."""
    import ezdxf
    from ezdxf.filemanagement import dxf_file_info
    with open(path, "rb") as fh:
        data = fh.read()
    if data.startswith(b"AutoCAD Binary DXF"):
        return None
    data = data.replace(b"\r\n", b"\n")
    head = _SECTION.search(data)
    end = data.find(b"\nENDSEC\n", head.end()) if head else -1
    if end < 0 or data.count(b"\n" + _NAME, head.end(), end) < MIN_LINES:
        return None
    encoding = dxf_file_info(path).encoding

    kinds: dict[bytes, str] = {}
    layers, handles, closed, sizes, spans = [], [], [], [], []
    xs: list[bytes] = []
    ys: list[bytes] = []
    marks = [(m.start() + 1, m.end()) for m in _ENTITY.finditer(data, head.end() - 1, end + 1)]
    for (at, name), (stop, _) in zip(marks, marks[1:]):          # đối tượng cuối (ENDSEC) là mốc kết thúc
        if not data.startswith(_NAME, name):
            continue
        lines = data[name + len(_NAME):stop].split(b"\n")
        codes, values = [c.strip() for c in lines[0:-1:2]], lines[1::2]
        layer = values[codes.index(b"8")] if b"8" in codes else b"0"
        kind = kinds.get(layer)
        if kind is None:
            # tên có mã '\U+4E2D' (DXF 2004 trở về trước): để ezdxf đọc như thường, khỏi lo khác nhau về cách ghi tên
            kind = kinds[layer] = "" if b"\\" in layer else kind_of(layer.decode(encoding, "surrogateescape"))
        if kind != "IGNORE" or not _PLAIN.issuperset(codes) or codes.count(b"5") != 1:
            continue
        if b"42" in codes and any(float(v) for c, v in zip(codes, values) if c == b"42"):
            continue
        x = [v for c, v in zip(codes, values) if c == b"10"]
        y = [v for c, v in zip(codes, values) if c == b"20"]
        if len(x) != len(y) or len(x) < 2:
            continue
        xs += x
        ys += y
        sizes.append(len(x))
        layers.append(layer)
        handles.append(values[codes.index(b"5")])
        closed.append(int(values[codes.index(b"70")]) & 1 if b"70" in codes else 0)
        spans.append((at, stop))
    if len(spans) < MIN_LINES or "LAPGHEP" not in kinds.values():
        return None

    xy = np.column_stack([np.array(xs).astype(float), np.array(ys).astype(float)])
    n, shut = np.array(sizes), np.array(closed, bool)
    start = np.concatenate([[0], np.cumsum(n)])
    # đỉnh gần trùng nhau: ezdxf bỏ bớt đỉnh, để nó xử lý
    step = np.abs(np.diff(xy, axis=0)).sum(axis=1)
    step[start[1:-1] - 1] = np.inf                               # khe giữa 2 nét liền nhau
    tight = np.minimum.reduceat(np.append(step, np.inf), start[:-1]) <= 1e-6
    last = np.abs(xy[start[1:] - 1] - xy[start[:-1]]).sum(axis=1)
    tight |= shut & (last > 0) & (last <= 1e-6)
    take = np.flatnonzero(~tight)
    if len(take) < MIN_LINES:
        return None
    if tight.any():
        xy = xy[np.repeat(~tight, n)]
        start = np.concatenate([[0], np.cumsum(n[take])])

    kept, pos = [], 0
    for i in take.tolist():
        at, stop = spans[i]
        kept.append(data[pos:at])
        pos = stop
    kept.append(data[pos:])
    doc = ezdxf.read(io.TextIOWrapper(io.BytesIO(b"".join(kept)), encoding=encoding, errors="surrogateescape"))
    doc.filename = path
    names = {b: b.decode(encoding, "surrogateescape") for b in set(layers)}
    return doc, LightLines([names[layers[i]] for i in take], [handles[i].decode() for i in take], shut[take], start, xy)
