"""1 đơn làm jig từ PCB: bộ file khách gửi -> mạch -> jig -> DXF. Cửa sổ `ui/pcb_window.py` chỉ hiển thị, việc nằm ở đây.

    job = PcbJob([đường dẫn…])          # nhận dạng file; job.files[i].kind đổi tay được
    job.read()                          # đọc thành mạch (chậm nhất, chỉ làm lại khi đổi file / bước ODB++ / cách đặt bo)
    res = job.make(params, kho)         # dựng hốc, gọi lại mỗi khi đổi thông số hoặc nhập thêm chiều cao
    left = export(res.jig, "jig.dxf")   # ghi rồi đọc lại chính file đó để soát; rỗng = không con nào cấn
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace

from ..i18n import tr
from . import pcb_jig as pj
from . import pcb_store as st
from .pcb_board import Board
from .pcb_match import ARCHIVE, Fit, Layout, from_gerber, gather
from .pcb_odb import OdbJob


@dataclass
class Result:
    jig: pj.Jig
    board: Board                        # mạch đã điền kích thước, toạ độ gốc
    rows: list[st.Row]                  # bảng mã linh kiện của mặt úp xuống jig


class PcbJob:
    def __init__(self, paths: list[str]):
        self.paths = list(paths)
        self.files, self.notes = gather(paths)
        if not any(f.kind for f in self.files):
            raise ValueError(" ".join([tr("Không nhận ra file nào dùng được. Cần ODB++ (.tgz, .zip, thư mục), hoặc Gerber + BOM + pick "
                                          "and place."), *self.notes]))
        self.odb: OdbJob | None = None
        self.step = ""
        self.layout: Layout | None = None
        self.board: Board | None = None
        self.fit: Fit | None = None

    @property
    def name(self) -> str:
        """Tên đơn lấy theo file ODB++, không có thì theo file viền, rồi tới file đầu tiên."""
        from .pcb_gerber import OUTLINE
        src = next((f for k in ("odb", OUTLINE) for f in self.files if f.kind == k), self.files[0])
        base = os.path.basename(src.path.rstrip("/\\"))
        for ext in sorted(ARCHIVE, key=len, reverse=True):
            if base.lower().endswith(ext):
                return base[:-len(ext)]
        return base if os.path.isdir(src.path) else os.path.splitext(base)[0]

    @property
    def folder(self) -> str:
        return os.path.dirname(os.path.abspath(self.paths[0]))

    def read(self):
        src = next((f for f in self.files if f.kind == "odb"), None)
        if src is not None:
            if self.odb is None or self.odb.path != src.path:
                self.odb = OdbJob(src.path, src.data)
                self.step = self.odb.best_step()
            self.board, self.fit = self.odb.board(self.step), None
        else:
            self.odb = None
            self.board, self.fit = from_gerber([f for f in self.files if f.kind], self.layout)
        self.board.notes = [("warning", n) for n in self.notes] + self.board.notes

    def steps(self) -> list[tuple[str, int, int]]:
        """[(tên bước ODB++, số linh kiện, số bo)]."""
        return [(n, *self.odb.count(n)) for n in self.odb.steps] if self.odb else []

    def make(self, params: pj.Params, store: dict[str, st.Size], sure=frozenset()) -> Result:
        raw, name = self.board, self.name               # chạy ở luồng nền: giữ đúng mạch lúc bắt đầu
        params = replace(params, down=params.down or pj.choose_down(raw))
        board, lost = st.apply(raw, store, sure)
        jig = pj.build(board, params, lost, name)
        return Result(jig, board, st.rows(board, store, jig.down))


def file_name(jig: pj.Jig) -> str:
    """Tên file DXF gợi ý."""
    tail = {pj.PRINT: "JIG_IN", pj.CARRIER: "JIG_SMT", pj.CORNER: "JIG_SMT_L"}[jig.params.kind]
    return re.sub(r'[\\/:*?"<>|]+', "_", jig.name or "PCB") + f"_{tail}.dxf"


def export(jig: pj.Jig, path: str) -> list[str]:
    """Ghi DXF rồi đọc lại bằng chính phần đọc bản vẽ của phần mềm. Trả về ký hiệu linh kiện còn cấn (rỗng = đạt)."""
    pj.write_dxf(jig, path)
    return pj.check_dxf(path, jig)
