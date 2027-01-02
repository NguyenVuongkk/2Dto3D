# Thiết kế 2D – đợt 1 (vẽ, sửa, lưu) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cửa sổ **Thiết kế 2D** mở từ thanh công cụ: vẽ, sửa, bắt điểm, gõ lệnh tắt, hoàn tác và lưu DXF mà không cần AutoCAD.

**Architecture:** Tài liệu ezdxf là nguồn dữ liệu duy nhất, bọc trong `Draft` (mọi thay đổi đi qua `Draft` để hoàn tác được). Mỗi lệnh là một generator Python thuần: `yield` lời hỏi, nhận lại điểm / số / nét chọn; nhờ vậy test không cần Qt và lisp ở đợt 4 gọi chung. Khung vẽ gom nét theo layer và màu thành `QPainterPath`, giữ ảnh nền, phần chạy theo con trỏ vẽ đè lên.

**Tech Stack:** Python 3.12+, ezdxf 1.4.5, numpy, PySide6 6.12; không thêm thư viện.

**Spec:** `docs/superpowers/specs/2027-01-02-thiet-ke-2d-design.md` (mục 4, 5 đợt 1, 7, 8, 9)

## Global Constraints

- Mã, comment, thông báo, commit viết tiếng Việt. Chữ trên giao diện có bản dịch 中文 ở `jig2d3d/i18n_ve_2d.py`, gộp vào `i18n.py` như `i18n_chi_phi.py`.
- `jig2d3d/core/draft/` không import Qt.
- Giữ nguyên mọi thứ trong DXF mà phần mềm không hiểu. Ghi file tạm rồi `os.replace`; lần đầu lưu đè một file thì giữ bản cũ thành `<tên>.dxf.bak`.
- Với 60.000 nét: kéo / phóng dưới 30 ms mỗi khung hình, rê chuột bắt điểm dưới 16 ms.
- Ellipse, spline giữ nguyên loại nét khi move, copy, rotate, mirror, scale.
- Layer đang khoá thì nét không sửa / xoá được; layer tắt hoặc đóng băng thì nét không chọn được.
- Không đọc / ghi DWG, không layout, không xref. Không đổi quy tắc nhận dạng vùng phay.
- Không đưa DXF của khách vào repo; test tự dựng DXF.
- Đợt 1 chỉ thêm nút **Thiết kế 2D**; màn hình mặc định chưa đổi.
- Test: `C:/Users/Administrator/2Dto3D/.venv/Scripts/python.exe -m pytest -q <file>` (dưới đây viết tắt `pytest`).
- Commit trên nhánh đang đứng, không đẩy. Việc đẩy làm một lần ở Task 12.

## Review Focus

1. Gõ lệnh khi Unikey đang bật Telex: `EX` thành `Ẽ`, `AA` thành `Â`, `AR` thành `Ả`. Phải vẫn nhận đúng lệnh (Task 6).
2. File từ CAD có nét lật (`extrusion` z = -1): vẽ đúng chỗ, sửa xong không nhảy sang bên kia (Task 2).
3. Lưu khi file đang bị AutoCAD giữ: báo lý do, bản đang vẽ và file cũ còn nguyên (Task 1).
4. Sửa nét mang dữ liệu kèm (XDATA liên kết STEP): move, rotate xong dữ liệu còn nguyên (Task 4).
5. Bản vẽ trống, hoặc nét nằm rất xa gốc (toạ độ cỡ 1e6): vừa khít và bắt điểm vẫn đúng (Task 7).

## File Structure

| File | Việc |
|---|---|
| `core/draft/document.py` | `Draft`: mở, tạo, lưu, thêm / xoá / sửa nét, hoàn tác, layer hiện hành |
| `core/draft/shapes.py` | nét DXF ↔ nét `sketch_geo`; đường gấp khúc để hiển thị |
| `core/draft/space.py` | tìm nét theo vị trí, chọn khung, bắt điểm |
| `core/draft/edits.py` | phép sửa: move … join |
| `core/draft/command.py` | lời hỏi, bộ chạy lệnh, sổ đăng ký lệnh |
| `core/draft/typing.py` | đọc chữ gõ: toạ độ, số, tên lệnh |
| `core/draft/cmds_draw.py`, `cmds_edit.py`, `cmds_info.py` | các lệnh |
| `ui/draft/canvas.py` | khung vẽ |
| `ui/draft/window.py` | cửa sổ, tab bản vẽ, nút lệnh |
| `ui/draft/command_line.py`, `layer_panel.py`, `props_panel.py` | dòng lệnh, bảng layer, thuộc tính |
| `ui/draft/autosave.py` | lưu dự phòng và khôi phục |

---

### Task 1: `Draft` – mở, lưu, hoàn tác

**Files:** Create `jig2d3d/core/draft/__init__.py`, `jig2d3d/core/draft/document.py`; Test `tests/test_draft_document.py`

**Interfaces – Produces:**
```python
class DraftError(ValueError): ...            # nội dung hiện thẳng cho người dùng
class Draft:
    doc; path: str | None; rev: int          # rev tăng sau mỗi thay đổi
    @classmethod
    def new(cls) -> Draft                    # R2010, INSUNITS = 4, có layer "0"
    @classmethod
    def open(cls, path: str) -> Draft
    def save(self, path: str | None = None) -> None
    dirty: bool                              # property; hoàn tác về đúng lúc lưu thì False
    def step(self, name: str)                # context manager: 1 bước hoàn tác; lỗi bên trong thì trả lại như cũ
    def add(self, kind: str, attribs: dict, **data) -> DXFEntity     # layer mặc định = self.layer
    def insert(self, e: DXFEntity) -> DXFEntity                      # đưa nét đã dựng vào modelspace
    def remove(self, e) -> None
    def change(self, e) -> None              # gọi TRƯỚC khi sửa e tại chỗ
    def undo(self) -> str | None; def redo(self) -> str | None       # tên bước
    layer: str                               # layer hiện hành ($CLAYER)
    def add_layer(self, name: str, color: int = 7) -> None
    def set_layer(self, name: str, *, on=None, frozen=None, locked=None, color=None) -> None
    def editable(self, e) -> bool; def visible(self, e) -> bool
    def entities(self) -> list[DXFEntity]
    def changes_since(self, rev: int) -> tuple[set[str], set[str]] | None   # (handle thêm/sửa, handle xoá); None = dựng lại hết
```
Gọi `add` / `remove` / `change` ngoài `step` thì ném `RuntimeError`. `remove` / `change` trên layer khoá ném `DraftError("Layer '<tên>' đang khoá.")`. Sửa layer cũng là một bước hoàn tác.

- [ ] **Step 1: Viết test**
  - `test_undo_redo_giu_handle`: thêm LINE, move bằng `change`, xoá; hoàn tác 3 lần rồi làm lại 3 lần; sau mỗi lần so `dxf.start`, `dxf.handle`, số nét.
  - `test_loi_giua_buoc_tra_lai`: trong `step` thêm 1 nét rồi ném lỗi → số nét như cũ, `undo()` trả None.
  - `test_dirty`: mới mở False → sửa True → hoàn tác False → sửa, lưu False.
  - `test_luu_giu_du_lieu_la`: DXF có layer XDATA (đã đăng ký appid), dimstyle riêng, INSERT có XDATA `JIG2D3D`, layer tên `PHOI 6 mặt trước 刻字`; mở → lưu → mở lại: tất cả như cũ.
  - `test_bak_mot_lan`: lưu đè 2 lần; `.bak` có nội dung bản đầu tiên.
  - `test_file_bi_giu`: monkeypatch `os.replace` ném `PermissionError` → `save` ném `PermissionError`, file cũ nguyên byte, `dirty` vẫn True, không còn file tạm.
  - `test_layer_khoa`: `remove` trên layer khoá ném `DraftError`.
- [ ] **Step 2:** `pytest tests/test_draft_document.py` → FAIL (chưa có module).
- [ ] **Step 3: Viết `document.py`.** Xoá dùng `unlink_entity` (nét còn trong kho nên hoàn tác giữ handle), chèn lại đúng vị trí cũ trong danh sách. `change` giữ bản chép trạng thái nét, hoàn tác đổ trạng thái đó về chính nét ấy, không tạo nét mới. Ghi file theo cách thử lại khi bị giữ của `safe_file.write_text`.
- [ ] **Step 4:** chạy lại → PASS.
- [ ] **Step 5:** Commit `Thiết kế 2D: lõi bản vẽ – mở, lưu DXF an toàn, hoàn tác / làm lại`.

### Task 2: nét DXF ↔ nét tính toán, sửa `ellipse`

**Files:** Create `jig2d3d/core/draft/shapes.py`; Modify `jig2d3d/core/sketch_geo.py` (`ellipse`); Test `tests/test_draft_shapes.py`, `tests/test_sketch_edit.py`

**Interfaces – Consumes:** `Draft`. **Produces:**
```python
def curve_of(e) -> tuple | None      # LINE→L, CIRCLE→C, ARC→A, LWPOLYLINE / POLYLINE 2D→W; loại khác None. Toạ độ WCS
def write_curve(e, cur) -> bool      # ghi cur vào chính e nếu cùng loại; False nếu loại không khớp
def new_from(draft, cur, like=None) -> DXFEntity      # nét mới; like: chép layer, màu, kiểu nét, độ dày
def outline(draft, e) -> list[np.ndarray]             # đường gấp khúc (n,2) để vẽ và chọn, mọi loại nét
def color_of(draft, e) -> tuple[int, int, int]        # đã giải BYLAYER / BYBLOCK
```
- [ ] **Step 1: Viết test**
  - `test_khu_hoi`: LINE, CIRCLE, ARC, LWPOLYLINE có bulge, kín và hở: `write_curve(e, curve_of(e))` không đổi toạ độ quá 1e-9.
  - `test_net_lat`: ARC và LWPOLYLINE `extrusion=(0,0,-1)`; `curve_of` khớp `ezdxf.path.make_path(e)` trong 1e-6, `write_curve` xong vẫn khớp.
  - `test_outline_moi_loai`: TEXT, MTEXT, INSERT, DIMENSION, ELLIPSE, SPLINE, HATCH đều trả ít nhất 1 đường, hộp bao khớp `ezdxf.bbox` trong 0,1 mm (chữ: trong 20% chiều cao chữ).
  - `test_ellipse` (trong `test_sketch_edit.py`): `sk.ellipse((3,4),(10,2),0.5)` kín; 360 điểm của nó cách elip thật dưới 0,01 mm.
  - `test_dan_ellipse`: qua `cad_paste` với ELLIPSE trọn vòng không ném lỗi.
- [ ] **Step 2:** chạy → FAIL (`ellipse`: `NameError: tangent_arc`).
- [ ] **Step 3: Viết.** LINE / CIRCLE / ARC / LWPOLYLINE đi đường nhanh bằng `sketch_geo.points`; loại khác qua `ezdxf.addons.drawing` với backend tự viết chỉ gom đường. Trong `ellipse`: bulge của cung tiếp tuyến với hướng `d` từ `p` tới `m` là `tan(α/2)`, α = góc từ `d` tới `m - p`; phép quay viết thẳng bằng ma trận.
- [ ] **Step 4:** PASS, kèm `tests/test_sketch_edit.py tests/test_design3d_sketch.py`.
- [ ] **Step 5:** Commit `Dán hình bầu dục từ AutoCAD vào Thiết kế 3D không còn báo lỗi; thêm phần đọc nét cho Thiết kế 2D`.

### Task 3: tìm nét, chọn khung, bắt điểm

**Files:** Create `jig2d3d/core/draft/space.py`; Test `tests/test_draft_space.py`

**Interfaces – Consumes:** `Draft.changes_since`, `curve_of`, `outline`. **Produces:**
```python
SNAPS = ("END", "MID", "CEN", "QUA", "INT", "PER", "TAN", "NEA")
class Space:
    def __init__(self, draft: Draft)
    def sync(self) -> None                                   # chỉ cập nhật nét đã đổi
    def outline(self, handle: str) -> list[np.ndarray]
    def pick(self, p, reach: float) -> DXFEntity | None      # nét thấy được gần nhất
    def window(self, a, b) -> list[DXFEntity]                # b.x >= a.x: nằm trọn; ngược lại: chạm là chọn
    def snap(self, p, reach: float, kinds=SNAPS, base=None) -> tuple[tuple[float, float], str] | None
    def extents(self) -> tuple[np.ndarray, np.ndarray] | None     # bản vẽ trống: None
```
Ưu tiên khi bắt điểm: END, INT, MID, CEN, QUA, PER, TAN; `NEA` chỉ khi không có gì khác. PER / TAN cần `base`.

- [ ] **Step 1: Viết test**
  - Mỗi loại bắt điểm 1 test với toạ độ tính tay (INT của 2 LINE chéo, TAN từ `(0,0)` tới tròn tâm `(10,0)` r 5 → `(7.5, ±4.330127)`), sai số 1e-6.
  - `test_chon_khung`: 1 nét nằm trọn, 1 nét vắt ngang; kéo phải được 1, kéo trái được 2. Khung nằm gọn trong lòng hình tròn: không chọn được.
  - `test_bo_layer_tat_dong_bang`: nét ở layer tắt / đóng băng không vào `pick`, `window`, `snap`; layer khoá vẫn bắt điểm.
  - `test_sync_sau_hoan_tac`: move, `sync`, hoàn tác, `sync`; `pick` ở chỗ cũ ra nét.
  - `test_toc_do`: 60.000 LWPOLYLINE, trung vị 50 lần `snap` dưới 16 ms.
- [ ] **Step 2:** FAIL. **Step 3:** Viết: hộp bao mọi nét trong 1 mảng numpy, lọc bằng hộp bao rồi mới tính chính xác. **Step 4:** PASS.
- [ ] **Step 5:** Commit `Thiết kế 2D: chọn nét và bắt điểm nhanh cả khi có hàng chục nghìn nét gerber`.

### Task 4: phép sửa

**Files:** Create `jig2d3d/core/draft/edits.py`; Test `tests/test_draft_edits.py`

**Interfaces – Consumes:** Task 1, 2; `sketch_edit`, `sketch_geo`. **Produces** (mọi hàm gọi trong `draft.step`; không làm được thì ném `SketchError`):
```python
def move(d, es, v); def copy(d, es, v) -> list; def rotate(d, es, c, deg); def scale(d, es, c, k)
def mirror(d, es, a, b, keep=True) -> list
def array_rect(d, es, rows, cols, dx, dy) -> list; def array_polar(d, es, c, n, total=360.0) -> list
def offset(d, e, dist, side) -> list
def trim(d, e, pick, cutters=None) -> list           # cutters None = mọi nét thấy được
def extend(d, e, pick, bounds=None) -> None
def fillet(d, e1, p1, e2, p2, r) -> DXFEntity | None # p: chỗ bấm = phía giữ lại; r = 0: nối nhọn, trả None
def chamfer(d, e1, p1, e2, p2, d1, d2) -> DXFEntity
def explode(d, es) -> list; def join(d, es, tol=0.01) -> DXFEntity
def stretch(d, es, a, b, v)                          # chỉ dời đỉnh nằm trong khung a-b
def match_props(d, src, es)                          # layer, màu, kiểu nét, độ dày
```
- [ ] **Step 1: Viết test**
  - `test_fillet_hai_net_roi`: LINE (0,0)-(8,0) và (10,2)-(10,10), r 2 → cung tâm (8,2); nét 1 hết ở (8,0), nét 2 bắt đầu ở (10,2).
  - `test_fillet_0`: cùng 2 nét, r 0 → cả hai tới (10,0), không thêm nét.
  - `test_fillet_trong_polyline`: bấm 2 cạnh kề của chữ nhật LWPOLYLINE 20×10, r 3 → vẫn 1 LWPOLYLINE kín, cùng handle, diện tích 200 − (4−π)·9/4.
  - `test_fillet_line_cung`, `test_chamfer_2x3` (điểm cắt cách góc 2 và 3), `test_chamfer_polyline`.
  - `test_fillet_qua_lon` ném lỗi, bản vẽ không đổi.
  - `test_trim_*`: LINE giữa 2 nét cắt → 2 mảnh; CIRCLE bị 2 nét cắt → ARC; LWPOLYLINE kín → hở, giữ bulge.
  - `test_extend_*`: LINE, ARC, đầu hở của LWPOLYLINE; không có gì phía trước → lỗi.
  - `test_offset_*`: chữ nhật ra ngoài / vào trong 2 mm ra đúng 24×14 và 16×6 (góc nhọn), CIRCLE, LWPOLYLINE hở có cung.
  - `test_mirror_giu_loai`: ELLIPSE, SPLINE, TEXT, INSERT qua move / rotate / scale / mirror vẫn cùng `dxftype`, hộp bao đúng chỗ.
  - `test_giu_xdata`: INSERT có XDATA `JIG2D3D` qua move, rotate, mirror, copy còn nguyên.
  - `test_explode_insert`, `test_explode_polyline`, `test_join_4_line` (ra LWPOLYLINE kín), `test_join_ho_0_5` (ném lỗi).
  - `test_stretch`: chữ nhật, khung trùm 2 đỉnh phải, dời (5,0) → rộng thêm 5.
  - Mỗi hàm: hoàn tác một lần trả lại đúng toạ độ cũ (test tham số hoá).
- [ ] **Step 2:** FAIL. **Step 3:** Viết. Di chuyển dùng `e.transform` của ezdxf nên giữ loại nét. Polyline: tách bằng `sk.prims`, tính, ghép lại bằng `sk.curve`, ghi bằng `write_curve` vào chính nét cũ. Hai nét chưa chạm: kéo hoặc cắt tới giao điểm (chọn phía theo `p1`, `p2`) rồi gọi `fillet_corner` / `chamfer_corner`.
- [ ] **Step 4:** PASS. **Step 5:** Commit `Thiết kế 2D: bo góc, chamfer, trim, extend, offset, mirror, mảng, stretch, explode, join`.

### Task 5: bộ chạy lệnh và các lệnh

**Files:** Create `jig2d3d/core/draft/command.py`, `cmds_draw.py`, `cmds_edit.py`, `cmds_info.py`; Test `tests/test_draft_commands.py`

**Interfaces – Consumes:** Task 1, 3, 4. **Produces:**
```python
@dataclass(frozen=True)
class Ask:
    kind: str                 # "point" | "number" | "text" | "pick" | "select" | "word"
    text: str                 # lời hỏi, tiếng Việt, có bản dịch
    words: tuple[str, ...] = ()      # lựa chọn gõ được, vd ("C", "U")
    default: object = None           # Enter lấy giá trị này
    base: tuple | None = None        # điểm gốc: dây chun, gõ chiều dài, thẳng góc
    preview: Callable | None = None  # preview(điểm) -> list nét sketch_geo vẽ tạm
ENTER = object()                     # Enter mà không có default
class Picked(NamedTuple): entity: object; point: tuple
def command(key: str, *aliases: str, text: str, group: str)   # decorator cho generator fn(ctx)
REGISTRY: dict[str, Command]         # key -> Command(key, aliases, text, group, run)
def find(name: str) -> Command | None        # không phân biệt hoa thường
@dataclass
class Ctx: draft: Draft; space: Space; selection: list; last: dict; say: Callable[[str], None]
class Runner:
    def __init__(self, ctx: Ctx)
    ask: Ask | None                  # đang chờ gì; None = rảnh
    def start(self, name: str) -> None; def send(self, value) -> None
    def cancel(self) -> None; def repeat(self) -> None
```
Giá trị `send` theo `kind`: point → (x, y); number → float; pick → `Picked`; select → list nét; word / text → str; từ khoá trong `words` → str viết hoa. Có nét chọn sẵn thì lệnh sửa bỏ qua bước chọn. `SketchError` / `DraftError` → `say(nội dung)`, hỏi lại đúng bước đó. Huỷ giữa chừng: các đoạn đã vẽ xong của LINE giữ lại, phần khác không đổi.

**Lệnh** (khoá: tên tắt):
- Vẽ: LINE: L · PLINE: PL (A cung, L thẳng, C khép, U lùi) · CIRCLE: C (bán kính, D đường kính, 2P, 3P) · ARC: A (3 điểm, C tâm) · RECTANG: REC · POLYGON: POL · ELLIPSE: EL · TEXT: DT · MTEXT: T, MT
- Sửa: ERASE: E · MOVE: M · COPY: CO, CP · ROTATE: RO · MIRROR: MI · SCALE: SC · OFFSET: O · TRIM: TR · EXTEND: EX · FILLET: F (R bán kính) · CHAMFER: CHA (D khoảng) · EXPLODE: X · JOIN: J · STRETCH: S · ARRAY: AR (R hàng cột, P tròn) · MATCHPROP: MA · CHLAYER: CH (chuyển nét sang layer)
- Khác: DIST: DI · ANGLE: DAN · RADIUS: DRA · AREA: AREA · UNDO: U · REDO: REDO · ZOOM: Z (E tất cả, W khung) · LAYER: LA

`last` nhớ trong phiên: bán kính bo, khoảng vát, khoảng offset, chiều cao chữ. DAN, DRA đợt này chỉ đọc số; đợt 3 thành lệnh DIM.

- [ ] **Step 1: Viết test** qua helper `run(draft, "LINE", (0,0), (10,0), (10,5), "C")`:
  - LINE 3 điểm + `C` → 3 nét khép kín; PLINE có đoạn cung → 1 LWPOLYLINE, bulge khác 0; CIRCLE `D` 10 → r 5; RECTANG → LWPOLYLINE kín.
  - MOVE với nét chọn sẵn không hỏi chọn; FILLET `R` 3 rồi lệnh FILLET sau lấy 3.
  - TRIM bấm liên tiếp 3 nét: cả lệnh là 1 bước hoàn tác.
  - `cancel` giữa MOVE: bản vẽ không đổi, `rev` không đổi. `repeat` chạy lại lệnh trước.
  - FILLET bán kính quá lớn: `say` được gọi, `ask` vẫn là bước chọn nét.
  - `test_khong_trung_ten_tat`: mọi tên và tên tắt là duy nhất.
- [ ] **Step 2–4:** FAIL → viết → PASS.
- [ ] **Step 5:** Commit `Thiết kế 2D: các lệnh vẽ và sửa, tên tắt như AutoCAD`.

### Task 6: đọc chữ gõ

**Files:** Create `jig2d3d/core/draft/typing.py`; Test `tests/test_draft_typing.py`

**Interfaces – Produces:**
```python
def untelex(s: str) -> str                     # "Ẽ" -> "EX"; viết hoa
def parse(text: str, ask: Ask, cursor=None, ortho=False) -> object   # giá trị cho Runner.send; sai thì ném DraftError
def ortho(base, p) -> tuple[float, float]
```
- [ ] **Step 1: Viết test**
  - `10,5` → (10,5); `@3,-2` với base (1,1) → (4,-1); `@10<90` với base (0,0) → (0,10) trong 1e-9; `25` khi hỏi điểm, base (0,0), chuột (3,4) → (15,20); thêm ortho → (0,25).
  - `1/2`, `.5`, `-3.2` là số; chữ trống → `default`, không có thì `ENTER`; `abc` khi hỏi số → `DraftError`.
  - Từ khoá `c` khi `words=("C",)` → `"C"`. TEXT nhận nguyên văn tiếng Việt, không qua `untelex`.
  - `untelex`: Ẽ→EX, Ả→AR, Â→AA, Đ→DD, Ê→EE, Ô→OO, Ó→OS, Ò→OF, Ọ→OJ, Ư→UW, Ơ→OW, Ă→AW. Mọi tên trong `REGISTRY` đi qua `untelex` vẫn như cũ.
- [ ] **Step 2–4:** FAIL → viết (`unicodedata` tách dấu) → PASS. **Step 5:** Commit `Thiết kế 2D: gõ toạ độ, chiều dài, lệnh tắt; bật Unikey vẫn nhận đúng lệnh`.

### Task 7: khung vẽ

**Files:** Create `jig2d3d/ui/draft/__init__.py`, `canvas.py`; Test `tests/test_draft_canvas.py` (`QT_QPA_PLATFORM=offscreen` như `test_view2d.py`)

**Interfaces – Consumes:** `Draft`, `Space`, `Runner`, `typing.ortho`; `contrast.display_rgb`, `theme.VIEW2D_BG`. **Produces:**
```python
class Canvas(QtWidgets.QWidget):
    moved = Signal(float, float); typed = Signal(str); changed = Signal()
    def __init__(self, draft, runner, parent=None)
    osnap: bool; ortho: bool; selection: list; fault: BaseException | None
    def to_screen(self, p) -> QPointF; def to_world(self, pos) -> tuple[float, float]
    def fit(self) -> None; def zoom_to(self, a, b) -> None
    def refresh(self) -> None                # sau khi bản vẽ đổi
```
Chuột: lăn = phóng quanh con trỏ; giữ nút giữa = kéo, bấm đúp = vừa khít; chuột phải = Enter; trái = chọn / cho điểm. Rảnh tay: bấm nét để thêm vào nhóm chọn, Shift để bỏ, kéo khung (xanh: trọn, lục: chạm), kéo nút nắm để dời đỉnh. Phím: Esc, Enter, Space, Delete, F3, F8, Ctrl+A / Z / Y; chữ khác phát `typed`.

- [ ] **Step 1: Viết test**
  - `test_toa_do_khu_hoi` kể cả quanh (1e6, 1e6): sai số dưới 1e-6.
  - `test_trong`: bản vẽ trống `fit()` không lỗi, `fault` None.
  - `test_ve_line_bang_chuot`: bấm 2 điểm gần đầu mút có sẵn → nét mới trúng đúng đầu mút đó.
  - `test_keo_khung`, `test_keo_nut_nam` (1 bước hoàn tác), `test_delete`, `test_f8`.
  - `test_toc_do_60000`: 1600×900, trung vị vẽ lại sau khi kéo dưới 30 ms; rê chuột không dựng lại ảnh nền (đếm số lần dựng = 0).
- [ ] **Step 2–4:** FAIL → viết → PASS. Hình mỗi nhóm (layer, màu) là `QPainterPath` gốc tại góc hộp bao để không mất số lẻ ở toạ độ lớn, vẽ bằng bút 1 px cosmetic; ảnh nền giữ trong `QPixmap`, dựng lại khi đổi khung nhìn hoặc bản vẽ; con trỏ, dây chun, dấu bắt điểm, nhóm chọn vẽ đè. Một nét đổi chỉ dựng lại nhóm của nó. Lỗi trong xử lý chuột ghi log và giữ ở `fault`.
- [ ] **Step 5:** Commit `Thiết kế 2D: khung vẽ, kéo phóng mượt với 60.000 nét`.

### Task 8: cửa sổ, dòng lệnh, nút trên màn hình chính

**Files:** Create `ui/draft/window.py`, `ui/draft/command_line.py`, `jig2d3d/i18n_ve_2d.py`, biểu tượng `ui/icons/dr_*.svg`; Modify `ui/main_window.py` (nút cạnh `act_design`, `open_draft` theo mẫu `open_design`, `closeEvent`, `retranslate`), `i18n.py`; Test `tests/test_draft_window.py`

**Interfaces – Consumes:** Task 1–7. **Produces:**
```python
class DraftWindow(QtWidgets.QMainWindow):
    closed = Signal()
    def __init__(self, parent, settings)
    def new_file(self); def open_path(self, path: str) -> bool; def save(self) -> bool; def save_as(self) -> bool
    canvas: Canvas; draft: Draft              # của tab đang xem
    def run(self, name: str) -> None
class CommandLine(QtWidgets.QWidget):         # lịch sử + ô gõ; Enter và Space đều nhận, trừ lúc hỏi chữ
    submitted = Signal(str); def say(self, text: str); def prompt(self, ask: Ask | None)
```
Bố cục đúng mục 4 của spec: bảng bên trái, vùng vẽ bên phải, dòng lệnh ở dưới. Đợt 1 chưa có tab Gerber, danh sách Block, nút Xuất 3D: **không** để nút giả. Mỗi bản vẽ một tab, tiêu đề có `*` khi chưa lưu. Ctrl+N / O / S / Shift+S / W. Ctrl+C / X / V chép nét giữa các tab (V: bấm điểm đặt); block trùng tên khác nội dung thì bản dán đổi tên `<tên>_2` và báo.

- [ ] **Step 1: Viết test**
  - `test_go_lenh`: gõ `L`, `0,0`, `10,0`, Enter → 1 LINE; gõ `Ẽ` → lệnh EXTEND.
  - `test_ctrl_s`: bản mới hỏi tên (monkeypatch hộp thoại), lần sau không hỏi; file mở được bằng `ezdxf.readfile`.
  - `test_dong_chua_luu`: hỏi Lưu / Không lưu / Huỷ; Huỷ thì cửa sổ còn.
  - `test_luu_loi`: `save` ném `PermissionError` → hộp báo từ `safe_file.why`, tab vẫn `*`.
  - `test_chep_giua_tab`, `test_dan_block_trung_ten`.
  - `test_nut_mo`: `MainWindow.open_draft()` 2 lần chỉ 1 cửa sổ.
  - `test_ban_dich`: mọi `Command.text`, `Ask.text`, nhãn nút có trong `ZH`.
- [ ] **Step 2–4:** FAIL → viết → PASS. Chạy thêm `tests/test_startup.py tests/test_slim.py`.
- [ ] **Step 5:** Commit `Thêm nút Thiết kế 2D: vẽ và lưu DXF ngay trong phần mềm, gõ lệnh như AutoCAD`.

### Task 9: bảng layer và thuộc tính

**Files:** Create `ui/draft/layer_panel.py`, `props_panel.py`; Modify `window.py`; Test `tests/test_draft_panels.py`

**Interfaces – Produces:** `LayerPanel(window)`, `PropsPanel(window)`, cả hai có `refresh()`. Bảng layer: dấu hiện hành, bật/tắt, màu, tên, số nét; bấm đúp = hiện hành; nút Thêm; gõ để lọc. Đóng băng, khoá, đổi tên, xoá để đợt 2 (file có sẵn trạng thái đó thì vẫn tuân theo). Thuộc tính: layer, màu, và số đo sửa được của 1 nét (bán kính, đầu mút, chiều cao và nội dung chữ); nhiều nét thì chỉ layer, màu.

- [ ] **Step 1: Viết test:** tắt layer → nét không còn chọn được, hoàn tác thì có lại; tắt layer hiện hành thì hỏi trước; thêm layer tên trùng hoặc có ký tự `<>/\":;?*|=` → báo; đổi layer 5 nét = 1 bước hoàn tác; sửa bán kính 5 → 6; gõ chữ vào ô số thì trả lại số cũ; nét ở layer khoá thì ô bị mờ.
- [ ] **Step 2–4:** FAIL → viết → PASS. **Step 5:** Commit `Thiết kế 2D: bảng layer và bảng thuộc tính nét`.

### Task 10: lưu dự phòng, file đổi bên ngoài

**Files:** Create `ui/draft/autosave.py`; Modify `window.py`, `tests/conftest.py` (cô lập thư mục); Test `tests/test_draft_autosave.py`

**Interfaces – Produces:** `AutoSave(window, folder=None)`; `set_folder(path | None)`; `pending() -> list[Backup(path, source, when)]`. Thư mục `~/.jig2d3d/du_phong/`, mỗi 5 phút, chỉ bản có thay đổi, bỏ qua khi đang giữa một lệnh; lưu xong hoặc đóng bình thường thì xoá bản dự phòng. Mở cửa sổ mà còn bản sót thì hỏi khôi phục (bản khôi phục mang đường dẫn gốc và đánh dấu chưa lưu). Theo dõi file bằng `DxfWatcher`; tự lưu xong thì gọi lại `watch()` để không tự báo mình; file bị đổi bên ngoài thì hiện thanh báo có nút nạp lại, và lưu đè phải hỏi.

- [ ] **Step 1: Viết test:** có thay đổi → có bản dự phòng; lưu → hết; khôi phục ra đúng nét, `dirty` True, file gốc không đổi; 2 cửa sổ phần mềm không lấy bản của nhau; chính mình lưu không hiện thanh báo; ghi dự phòng lỗi (đĩa đầy) không làm phiền người đang vẽ, chỉ ghi log.
- [ ] **Step 2–4:** FAIL → viết → PASS. **Step 5:** Commit `Thiết kế 2D: tự lưu dự phòng 5 phút một lần, sập máy mở lại còn bản đang vẽ`.

### Task 11: mở bản vẽ lớn không đứng cửa sổ

**Files:** Modify `window.py` (`open_path`), `canvas.py`; Test `tests/test_draft_big.py`

Đọc DXF và dựng `Space` ở luồng nền qua `ui/busy.py`, huỷ được; huỷ thì không để lại tab.

- [ ] **Step 1: Viết test:** file 60.000 nét: trong lúc đọc, `QTimer` 50 ms của luồng giao diện không bị trễ quá 300 ms; huỷ giữa chừng → số tab như cũ; file hỏng → báo lỗi, không tab mới; mở lại file đang mở → chuyển sang tab đó.
- [ ] **Step 2–4:** FAIL → viết → PASS. **Step 5:** Commit `Thiết kế 2D: mở bản vẽ có gerber lớn không bị đứng cửa sổ`.

### Task 12: kiểm trọn vẹn, tài liệu, phát hành

**Files:** Create `tests/test_draft_end_to_end.py`; Modify `README.md` (mục "Thiết kế 2D": cách dùng, bảng lệnh tắt), `CLAUDE.md` (mục kiến trúc), `jig2d3d/main.py` (`--selftest` tạo và lưu 1 bản vẽ)

- [ ] **Step 1: Viết test:** chỉ bằng chữ gõ vào `DraftWindow`, vẽ phôi 100×60 trên `PHOI 6`, hốc 40×20 bo R3 trên `F2`, lỗ Ø5 trên `THR`; lưu; `JigModel` đọc file không có lỗi, thể tích `solid` = 36000 − 2·(800 − (4−π)·9) − 6·π·6,25, sai số dưới 0,1%.
- [ ] **Step 2:** PASS, rồi chạy toàn bộ `pytest tests` và `python run.py --selftest`; ghi lại số đạt / hỏng, so với trước đợt 1.
- [ ] **Step 3:** Mở phần mềm thật, vẽ thử, chụp màn hình để soi bố cục tiếng Việt và 中文.
- [ ] **Step 4:** Viết README, CLAUDE.md; commit `Thiết kế 2D: hướng dẫn sử dụng và bảng lệnh tắt`.
- [ ] **Step 5:** Rà soát cả nhánh; sửa xong và test đạt thì gộp vào nhánh chính `claude/optimistic-pascal-uvo81g` và đẩy, theo mục "Quy trình git" trong CLAUDE.md.

## Để lại cho đợt sau

Đóng băng / khoá / đổi tên / xoá layer, bảng Gerber, nạp gerber, Xuất 3D, màn hình mặc định (đợt 2); block, DIM, hatch (đợt 3); lisp (đợt 4).
