# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Tổng quan

Phần mềm desktop Windows (PySide6 + PyVista) đọc bản vẽ jig SMT dạng DXF, nhận dạng loại gia công/độ sâu từ **tên layer**, kiểm tra lỗi bản vẽ, rồi dựng khối 3D sau gia công (xuất STL). Toàn bộ chú thích, thông báo lỗi và giao diện viết bằng tiếng Việt — giữ nguyên quy ước này. Đơn vị luôn là mm.

## Lệnh

```bash
pip install -r requirements.txt          # đủ cả GUI
python run.py [file.dxf]                 # chạy app (Windows: run_windows.bat tự tạo .venv)
python run.py --selftest                 # dựng DXF mẫu + 3D không mở cửa sổ, exit code 0 = OK
python -m pytest -q tests                # test
python -m pytest -q tests/test_core.py::test_solid   # một test
```

Test chỉ cần `ezdxf shapely manifold3d numpy pytest` — không cần PySide6/PyVista (chạy được trên Linux headless). Phiên bản thư viện được pin trong `requirements.txt`; CI dùng Python 3.13.

CI (`.github/workflows/build-windows.yml`) chạy trên **mọi nhánh**: pytest → PyInstaller (`--collect-all` cho vtkmodules, pyvista, pyvistaqt, manifold3d, ezdxf, shapely) → chạy `Jig2D3D.exe --selftest` → upload artifact `Jig2D3D-windows`. Thêm thư viện mới thì phải cân nhắc thêm `--collect-all`/`--hidden-import` và import nó trong `selftest()` (`jig2d3d/main.py`) để CI bắt lỗi đóng gói thiếu.

## Kiến trúc

Luồng dữ liệu: `rules.parse_layer` → `model.JigModel` (2D + kiểm tra) → `solid.build_solid` (3D) → `ui`.

- **`core/rules.py`** — Phân tích tên layer thành `LayerRule` (`kind` ∈ `PHOI, F, B, THR, VAT, DAO, LASER, IGNORE`, cùng `depth/start/chamfer/offset/side`). Tên được `normalize()` (bỏ dấu, `đ→d`, viết hoa) trước khi so regex. Bảng quy ước tên layer đầy đủ nằm trong docstring file này và README. Sai lệch phép cộng (vd `F1.47+1.53=4.0`) không làm hỏng parse mà ghi vào `rule.notes` → thành cảnh báo.
- **`core/model.py`** — `JigModel(path)` đọc DXF bằng ezdxf, làm phẳng mọi đường cong thành polyline (`FLATTEN=0.01`), nối các nét rời có khe hở ≤ `JOIN_TOL=0.02` (`_chain`), rồi `analyze()`:
  - Phôi = đa giác kín lớn nhất trên layer `PHOI`; chiều dày `T` lấy từ tên layer.
  - Chỉ xét nét **giao với biên phôi** (nét chú thích bên ngoài bị bỏ qua).
  - Vùng gia công mỗi layer ghép theo **chẵn–lẻ** (`symmetric_difference`): hai đường kín lồng nhau → chỉ phay phần ở giữa.
  - Layer `DAO` (đảo) được trừ khỏi vùng phay `F`/`B` cùng mặt.
  - Sinh `self.issues: list[Issue]` (error/warning/info, kèm `where`/`marks` để UI tô đỏ và phóng tới), sắp theo mức độ.
  - `overrides` (người dùng đổi loại/độ sâu trong bảng layer) được ưu tiên hơn rule parse từ tên — luôn đi qua `model.rule(layer)`, không đọc `layers[n].rule` trực tiếp. Sau khi đổi override hay `min_wall` phải gọi lại `analyze()`.
- **`core/solid.py`** — Dựng khối bằng phép trừ manifold3d: lăng trụ phôi `[0, T]` trừ hợp các lăng trụ F (`[T-d, T+1]`), B (`[-1, d]`), THR (xuyên). Vát (`VAT`, và đỉnh `DAO` có `chamfer`) dựng bằng `hull_points` tam giác 45° dọc từng đoạn, phía cắt do `model.chamfer_sides` xác định. Đầu ra dời gốc về góc phôi; `_label_faces` gán nhãn mỗi tam giác theo layer hoặc `@TOP/@BOTTOM/@STEP/@WALL/@CHAMFER` (UI dùng để tô màu và tra độ sâu). `save_stl` tự ghi STL nhị phân.
- **`ui/`** — `main_window.MainWindow` điều phối: mở file → `JigModel` → bảng layer (sửa loại/độ sâu → override) + danh sách lỗi; `make_3d` gọi `build_solid` và đưa sang `view3d.View3D` (pyvistaqt). `view2d.View2D` là `QGraphicsView` vẽ trực tiếp từ `ezdxf` doc, hiển thị dấu lỗi. Logic hình học phải nằm trong `core/` để test được không cần Qt.

## Quy ước

- Nét không kín, trùng, tự cắt… là **lỗi bản vẽ cần báo cho người dùng**, không được âm thầm sửa trong core (ngoại lệ duy nhất: tự nối khe ≤ `JOIN_TOL`).
- `*.dxf` và `*.stl` bị gitignore — test tạo DXF bằng ezdxf trong `tmp_path` (xem fixture `dxf` trong `tests/test_core.py`).
