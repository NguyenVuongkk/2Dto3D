# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Dự án
Phần mềm desktop (PySide6) đọc bản vẽ jig SMT dạng DXF, nhận dạng loại gia công + độ sâu theo **tên layer**, kiểm tra lỗi bản vẽ (nét hở, thành/đế mỏng, vát…) và dựng khối 3D sau gia công; xuất STEP (từng bản vẽ, hàng loạt nhiều linh kiện trong 1 DXF, hoặc bộ lắp ghép kèm bản vẽ lắp ráp PDF). Đích chạy: Windows (.exe đóng gói bằng PyInstaller). Quy ước tên layer và danh sách kiểm tra đầy đủ nằm trong `README.md` — đó là "đặc tả" nghiệp vụ, cập nhật README khi đổi quy tắc.

Mã nguồn, comment, thông báo lỗi và commit message viết bằng **tiếng Việt**.

## Lệnh
```bash
pip install -r requirements.txt pytest      # Python 3.12+ (CI dùng 3.13)
python run.py [file.dxf]                    # chạy GUI (Windows: run_windows.bat)
python run.py --selftest                    # DXF mẫu → 3D, STEP, hàng loạt, lắp ghép; không mở cửa sổ (CI dùng để kiểm .exe)
python -m pytest -q tests                   # toàn bộ test
python -m pytest -q tests/test_core.py::test_rim_contour_mills_outside   # 1 test
```
Trên máy đã chạy `run_windows.bat` thì thư viện nằm trong `.venv` – dùng `.venv\Scripts\python` thay cho `python`. OCP in thống kê ghi STEP rất dài ra stdout, dòng tổng kết `passed/failed` của pytest dễ bị trôi.

Không có linter cấu hình. CI (`.github/workflows/build-windows.yml`) chỉ chạy khi push lên **nhánh chính** `claude/optimistic-pascal-uvo81g` (hoặc chạy tay `workflow_dispatch`): test → PyInstaller → `--selftest` → tự tạo GitHub Release `build-N` (giữ 5 bản mới nhất). Thêm thư viện mới thì phải thêm `--collect-all` tương ứng ở bước PyInstaller nếu cần.

## Quy trình git (người dùng đã cho phép lâu dài – không hỏi lại)
- Nhánh chính (mặc định trên GitHub) là `claude/optimistic-pascal-uvo81g` – repo không có `main`.
- Mọi thay đổi trong một dự án gộp về **một chỗ**: sau mỗi lần sửa xong (test đạt) thì commit, đẩy lên nhánh làm việc của phiên **và** đẩy thẳng (fast-forward) lên nhánh chính, không hỏi người dùng. Không fast-forward được thì merge nhánh chính vào nhánh làm việc trước rồi đẩy.
- Repo công khai: không commit file DXF/bản vẽ của khách; test dùng DXF tự dựng.
- Skill dự án ở `.claude/skills/` (vd `nhan-dang-vung-phay`) – sửa logic nhận dạng thì cập nhật skill cùng lúc.

## Kiến trúc
Mã nằm trong package `jig2d3d/` (`run.py` → `jig2d3d/main.py`: `--selftest` hoặc mở GUI). Luồng dữ liệu: `DXF → rules.parse_layer → JigModel (phân tích + Issue) → solid.build_solid (lưới) / step.build_step_shape (B-rep) → UI`.

- `jig2d3d/core/naming_config.py` & `jig2d3d/core/rules.py` — cấu hình từ khoá tên layer / block dạng dữ liệu (`~/.jig2d3d/quy_tac_ten.json`, không phụ thuộc Qt, biên dịch cache 1 lần, `reload()` khi lưu) và `parse_layer(name) -> LayerRule` (kind: `PHOI/F/B/THR/VAT/DAO/VTOOL…/LASER/LAPGHEP/XUAT/IGNORE`, depth, start, chamfer, side, notes). `normalize()` bỏ dấu/hoa thường. Hộp thoại tuỳ chỉnh ở `ui/settings_dialog.py`, đồng bộ trực tiếp với Trợ giúp / Đối chiếu tên (`ui/help_data.py`).
- `jig2d3d/core/model.py` — `JigModel` là lõi: đọc entity (ezdxf) thành `Shape`, nối nét rời (`_chain_shapes` giữ cung tròn gốc, `JOIN_TOL`), tìm phôi + chiều dày, dựng vùng phay bằng **shapely** theo quy tắc lồng nhau (`nested_region`, `nest_groups`), phát hiện nét viền (`_decide_rims`), bậc nông trong hốc sâu (`_find_steps`), rồi chạy các `_check_*` sinh `Issue`. Kết quả lưu ở `regions`, `polys`, `segs` (đoạn gốc giữ cung tròn cho STEP), `steps`, `open_paths`. `overrides` (người dùng sửa loại/độ sâu/mặt/offset/góc dao/viền trên bảng layer hoặc `LayerRuleDialog`) được ưu tiên qua `model.rule(layer)`; sửa xong phải gọi lại `analyze()`. Ngưỡng `min_wall`, `min_floor`, `min_step_chamfer`, `min_corner_r` (mặc định 0 = tắt) truyền thẳng qua `JigModel(...)` để tránh `analyze()` 2 lần.
- `jig2d3d/core/cad_text.py` + `bigfont.py` — TEXT/MTEXT có chữ Trung khi khắc: đọc font SHX bigfont của CAD (ezdxf không đọc được) ra nét đơn, giữ cỡ như CAD và cùng đường đáy với chữ Latin; chữ thuần Latin vẫn đi đường cũ trong `model._laser_texts`.
- `jig2d3d/core/solid.py` — dựng khối lưới bằng **manifold3d**: lăng trụ phôi trừ các hốc F/B/THR, trừ bậc giữ lại, trừ khối vát và quét dao V (`_tool_sweeps`). Tọa độ dời về góc phôi. Dùng cho hiển thị 3D, tính thể tích/khối lượng và STEP dạng lưới.
- `jig2d3d/core/batch.py` — xuất hàng loạt: `find_parts` coi mỗi viền phôi ngoài cùng (layer PHOI) là 1 linh kiện, đặt tên theo chữ TEXT/MTEXT ngay dưới viền (không có thì `YYYYMMDD_NN`); `part_model` tạo `JigModel` riêng cho từng linh kiện bằng `plate_hint` (dùng chung dữ liệu đã đọc, `analyze()` chọn đúng viền phôi đó thay vì viền lớn nhất). `ui/batch_dialog.py` dựng 3D/ xuất STEP ở luồng nền, vẽ ảnh xem trước offscreen và hộp thoại xem trước; `main_window.open_file` hỏi xuất hàng loạt khi thấy >1 linh kiện, có khung `lapghep` hoặc khung `xuatbanve` (không nạp 2D).
- Khung `xuatbanve` (kind `XUAT`): `JigModel._read` ghi `export_frames` nhưng **không lọc nét**; việc lọc nằm ở `batch.select_parts` (linh kiện phải nằm hẳn trong khung; đặt tên trên mọi linh kiện rồi mới lọc) và ở `asm_inserts` (khung `lapghep` phải nằm hẳn trong khung). Chỗ nào lấy danh sách linh kiện để xuất thì đi qua `select_parts`/`find_parts`, không dùng `outer_plates`.
- `jig2d3d/core/assembly.py` — lắp ghép: `JigModel._read` tách các INSERT nằm trong khung (nét kín hoặc nét rời nối kín layer `lapghep`, kind `LAPGHEP`; hoặc cả khung đặt thành block tên `lapghep` – `_is_frame_insert`) ra `asm_inserts` và **không đưa vào `shapes`** (nên không bị đếm là linh kiện). `build_assembly` đọc tên block (`parse_block_name`, hỗ trợ cả khe hở âm), dựng `block_model` (JigModel riêng từ `virtual_entities` của INSERT, cô lập `_laser_entities`, tọa độ thế giới; dùng lại theo khóa tên+xoay+tỉ lệ), xếp Z theo cấp (Tren/Duoi/CHOT), kiểm chạm bằng giao Manifold (lưu cả lưới giao cắt `asm.interferences` để tô đỏ trên 3D); `save_assembly_step` ghi STEP lắp ráp có tên từng chi tiết dùng XCAF instancing (`TopLoc_Location`, lỗi thì rơi về compound). Quy tắc khoảng cách ghi trong docstring đầu file và README. Mỗi `AsmPart` có `named` (theo tên block) và `bn` (đang dùng): người dùng đổi vị trí hoặc vật liệu trên giao diện, phần khác mặc định lưu ở `<tên DXF>.lapghep.json` cạnh bản vẽ.
- `jig2d3d/core/asm_sets.py` — nhiều khung `lapghep` = nhiều bộ: `asm_sets` chia `asm_inserts` theo khung và đặt tên theo chữ dưới khung, `use_set` tạo bản model của 1 bộ (lọc cả `view_inserts`) để `build_assembly`; `Assembly.tag` đi vào tên file `.lapghep.json` / STEP / PDF. Chỉ 1 bộ thì `tag` rỗng, hành vi như cũ.
- `jig2d3d/core/groups.py` — block cụm trong khung `lapghep` (không tự vẽ viền phôi, chỉ chứa block linh kiện / cụm con): `assembly.build_assembly` mở ra bằng `expand`; mã `handle` của linh kiện trong cụm là 'cụm.con'. `JigModel.asm_inserts` vẫn là block ngoài cùng.
- `jig2d3d/core/asm_views.py` — chỉnh chiều cao bằng hình chiếu đứng: xuất mỗi linh kiện 1 block `HC_<tên>~<mã hình>~<handle>`; `JigModel._read` tách các INSERT `HC_` ra `view_inserts` (không đọc như nét gia công); `AsmPart.view_z` (đo so với block BASE trong hình chiếu) **luôn thắng** chiều cao theo tên block trong `restack`. XY/góc xoay luôn theo bản vẽ gốc. Bảng lắp ghép không còn đổi vị trí; `pos/level/gap` trong `.lapghep.json` cũ bị bỏ qua.
- `jig2d3d/core/ignored.py` — báo lỗi người dùng bỏ qua, lưu `<tên DXF>.boqua.json`. `JigModel.analyze()` và `assembly._sort_issues` chuyển chúng từ `issues` sang `ignored`, nên mọi nơi đếm lỗi đều không tính. Nút ở `ui/issue_actions.py`.
- `jig2d3d/core/bom.py` — số bộ cần sản xuất và 3 bảng BOM (gia công / tiêu chuẩn – tiền tố block `lktc_` / bảng phụ), lưu cùng `.lapghep.json`. Tên hiển thị của block tiêu chuẩn phải đi qua `strip_standard`. Màn hình (`asm_panel.AssemblyEditor`) và PDF (`asm_pdf.bom_sections`) dùng chung cách chia bảng này.
- `jig2d3d/core/step_part.py` — chiều ngược: file STEP → block 2D (xem mục **Chức năng 3D về 2D**); `read_step_planar` gắn cờ mặt phẳng theo `GeomAbs_Plane` của OCC cho `OrientDialog`.
- `jig2d3d/core/step.py` — STEP chính xác bằng **OpenCascade (OCP, `cadquery-ocp`)**, dựng lại từ `segs` để giữ cung thật; không có vát V. OCP import muộn trong `_occ()`; `_fn()` xử lý khác biệt hậu tố `_s` giữa các bản OCP.
  Mọi STEP ghi bằng OpenCascade đặt tên chi tiết qua `step.StepNames` (tên giữ chỗ ASCII, ghi xong thay bằng `\X2\`): đưa thẳng tên tiếng Trung/Việt cho OCCT thì bị vỡ.
- `jig2d3d/core/step_mesh.py` — ghi STEP "đầy đủ vát V" từ lưới của `solid.py` (gộp tam giác đồng phẳng thành mặt). STEP lắp ráp mà mọi linh kiện đều là lưới thì `save_step_assembly` ghi thẳng file (không qua OpenCascade, tên tiếng Việt/Trung mã hoá `\X2\`); có linh kiện dựng B-rep (không VTOOL, hoặc từ STEP) hay lưới không kín thì đi đường OpenCascade (`assembly._write_named`), `step_surfaces.build_body` đổi các mảnh phẳng thành mặt trụ / côn trục đứng (tâm phải trùng cung gốc – `arc_centers`); `build_solid(coarse>0)` lấy điểm mọi cung theo cùng bộ góc (`_resample`, `_mitred_sweep`) để tường và vát khớp đỉnh – đổi cách dựng vát/cung phải chạy `tests/test_step_surfaces.py`. Đường OpenCascade dùng `mesh_shape`: dựng thẳng khối OCC trong bộ nhớ (mỗi khối rời 1 solid), chỉ ghi–đọc lại STEP tạm khi lưới không kín (chậm hơn nhiều lần).
- `jig2d3d/ui/` — `main_window.py` (bảng layer, danh sách Issue, chạy dựng 3D/STEP trong `QThread`), `view2d.py` (QGraphicsView vẽ DXF nguyên bản, không vẽ thêm), `view3d.py` (pyvista/pyvistaqt; mũi tên lỗi là actor 3D từ `model.issue_points_3d`, khối lượng = `solid.mesh_volume` × `DENSITY`), `nav3d.py` (điều khiển camera kiểu SolidWorks, hàm thuần có test; dùng chung cho các khung 3D trong hộp thoại), `asm_panel.py` (xem bộ lắp ghép, bảng đổi vị trí + vật liệu), `asm_pdf.py` (bản vẽ lắp ráp PDF: ảnh 3D offscreen, chữ, mũi tên và bảng BOM vẽ bằng Qt; dữ liệu bảng ở `bom_rows` – gộp linh kiện giống nhau, mã bản vẽ lấy từ `part_code` theo tên block gốc nên không đổi khi người dùng đổi vị trí lắp). Mức tách (nổ) trên màn hình và trong PDF cùng lấy từ `assembly.explode_offsets`. Tuỳ chọn người dùng lưu bằng `QSettings("jig2d3d", "jig2d3d")`.
- `jig2d3d/dwgdxf.py` — công cụ chuyển DWG → DXF (tkinter, gọi `accoreconsole`), độc lập với phần còn lại và chạy thành tiến trình riêng (`--dwgdxf`); `main.py` tự mở thu nhỏ cùng GUI. Dữ liệu ở `~/dwg-dxf` (bản rời cũ) hoặc `~/.jig2d3d/dwgdxf`.
- `jig2d3d/i18n.py` — chuỗi gốc là tiếng Việt; `tr()` tra `ZH` (khớp nguyên chuỗi) rồi `PATTERNS` (mẫu `{tham_số}` khớp regex cho thông báo đã định dạng). **Thêm/sửa thông báo `Issue` hoặc chữ trên giao diện thì phải thêm bản dịch 中文 tương ứng** vào `ZH`/`PATTERNS`; widget gắn chữ qua `Bind.add()` để đổi ngôn ngữ tức thì.

## Chức năng 3D về 2D
Dành cho linh kiện chỉ có file 3D (mua ngoài, có mặt cong): đưa vào bản vẽ lắp ghép dưới dạng block 2D, khi dựng lại vẫn dùng đúng khối STEP gốc. Thao tác của người dùng ghi trong README, mục "Nhập linh kiện 3D (STEP)".

Luồng: `main_window.import_3d` → `orient_dialog.ask_orientations` (hỏi hướng từng file) → `step_part.make_block_dxf` (ghi `*_khoi.dxf`) → người dùng chép block vào khung `lapghep` trong CAD → `assembly.build_assembly` → `assembly._step_part`.

- **Hướng đặt**: người dùng bấm mặt X rồi mặt Y, Z = X × Y; lưu thành chuỗi `XY:x1,x2,x3,y1,y2,y3` (`orientation_code`). Mã cũ `Z+`, `Y-`… (`UP_AXES`) nằm trong DXF đã xuất nên vẫn phải đọc được. Hướng đã chọn của từng file nhớ ở `QSettings`, khóa `step_orient`.
- **Block xuất ra**: tên theo tên file STEP; góc trái-dưới của hình chiếu tại (0, 0), đáy linh kiện tại z = 0. Viền lớn nhất nằm trên layer `PHOI <cao>` và mang XDATA `JIG2D3D` (`"STEP"`, đường dẫn tuyệt đối, mã hướng); lỗ trong viền đó ở layer `THR`; các nét còn lại ở `STEP_NET`, chỉ để nhìn.
- **Lắp ghép**: chỉ nhận block 3D theo XDATA (`step_link`), không đoán theo tên file (STEP do chính phần mềm xuất ra hay nằm cạnh DXF). Hình 2D chỉ cho vị trí/xoay/lật (lấy từ INSERT); phóng to/thu nhỏ block bị bỏ qua và báo cảnh báo.
- `AsmPart` loại này có `shape` và **`model=None`** – code duyệt `asm.parts` phải xử lý được cả hai loại.
- Không thấy file ở đường dẫn đã lưu thì `find_step_file` tìm file cùng tên cạnh bản vẽ; vẫn không có hoặc đọc lỗi thì báo `Issue` lỗi và dựng tạm theo hình 2D.

Test: `tests/test_step_part.py` (tự dựng file STEP có mặt cong bằng OCP).

**Bản vẽ gia công từ STEP** (`core/step_drawing.py`, nút "3D → bản vẽ 2D" → `main_window.step_to_2d`) là chức năng khác với block ở trên: sinh DXF theo đúng quy ước layer để `JigModel` đọc lại được. Viền phôi + `THR` lấy bằng cách lấy tấm phẳng trừ **lần lượt** từng lát cắt ngang (hợp/trừ các lát chồng nhau một lượt thì OpenCascade cho kết quả sai trên file thật); `F`/`B` lấy từ mặt phẳng ngang (lỗ trong đáy hốc được lấp trừ khi chứa đảo cao bằng mặt phôi, bậc thấp để `_find_steps` nhận); `complete_loop` vẽ lại trọn tròn/góc cho biên nông bị hốc sâu cắt (chỉ được khác biên cũ bên trong vùng sâu hơn); mặt 45° thành `VAT`; `simplify_loop` gộp đoạn thẳng vụn thành cung. Đổi quy tắc đọc layer/lồng nhau thì kiểm cả chiều này: `tests/test_step_drawing.py` so thể tích DXF → STEP → DXF → STEP.

## Ràng buộc giữa nhiều file
- Mô hình lưới (`solid.py`) và STEP chính xác (`step.py`) dựng khối **độc lập** từ cùng một `JigModel` – đổi cách hiểu vùng phay/bậc/vát phải kiểm cả hai (`step._layer_solids` dùng chung `nest_groups`).
- `part_model` và `block_model` tạo model con bằng `copy.copy` rồi gọi `analyze()`: mọi kết quả phân tích mới phải được khởi tạo lại trong `analyze()`, nếu không các linh kiện sẽ dùng chung dữ liệu.
- Khối lượng riêng nằm ở `solid.PART_DENSITY` (chọn riêng từng linh kiện: hàng loạt, lắp ghép) và `view3d.DENSITY` (mở rộng từ bảng trên, cho khung 3D chính).

## Test
`tests/test_core.py` tự tạo DXF bằng ezdxf trong `tmp_path` (helper `rect()`, fixture `dxf`) rồi kiểm `JigModel.issues`, vùng phay, thể tích khối. Khi thêm quy tắc/kiểm tra mới, viết test theo cùng kiểu: dựng DXF tối thiểu → assert Issue/thể tích. Khung `xuatbanve` có file test riêng `tests/test_export_frame.py`.
