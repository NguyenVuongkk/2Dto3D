# Yêu cầu nâng cấp cho Antigravity

Claude đề xuất ý tưởng, Antigravity viết mã. Lập ngày 11/12/2026, dựa trên bản v2.1.0 (commit `5a61607`).

## Cách làm
1. Đọc `CLAUDE.md` trước (kiến trúc, lệnh, quy trình git). Mã, comment, commit viết bằng tiếng Việt.
2. Làm **từng mục một, đúng thứ tự**. Mỗi mục là 1 commit, ghi mã mục ở đầu (vd `[GD1] …`).
3. Trước khi commit: `python -m pytest -q tests` và `python run.py --selftest` phải đạt.
4. Chữ mới trên giao diện phải có bản dịch 中文 trong `jig2d3d/i18n.py`; đổi cách dùng thì sửa `README.md`.
5. Chỉ đổi giao diện thì **không sửa `jig2d3d/core/`**.
6. Không thêm thư viện giao diện bên ngoài; dùng PySide6 + QSS. Nếu buộc phải thêm thì cập nhật bước PyInstaller trong CI.
7. Xong mục nào thì đánh dấu `[x]` trong file này, kèm mã commit.

## Giai đoạn 1 – Giao diện

### [ ] GD1. Bộ giao diện chung
Làm trước, các mục sau dùng lại.
- Tạo `jig2d3d/ui/theme.py`: bảng màu và 1 QSS toàn cục, thay `dark_palette` trong `main.py`.
- Màu gợi ý: nền `#1e232b`, khung `#272e38`, viền `#374151`, chữ `#e6edf3`, chữ phụ `#8b98a9`,
  nhấn `#3b82f6`, đạt `#34d399`, cảnh báo `#fbbf24`, lỗi `#f87171`.
- Bo góc 6px, khoảng cách theo bội số 4px, nút cao tối thiểu 30px, có trạng thái rê chuột / bấm / khoá.
- Bỏ các `setStyleSheet` viết màu rải rác trong `ui/`, chuyển về `theme.py`.
- **Đạt khi:** mọi cửa sổ và hộp thoại cùng một kiểu; `ui/` không còn mã màu giao diện ngoài `theme.py`
  (màu layer, màu vật liệu, màu vai trò lắp ghép giữ nguyên chỗ cũ).

### [ ] GD2. Nét tối nhìn rõ trên bản vẽ 2D
- Hiện tại: layer màu xanh dương (ACI 5) gần như vô hình trên nền tối (`ui/view2d.py`).
- Màu nào tương phản với nền dưới 3:1 thì làm sáng lên khi vẽ (chỉ đổi lúc hiển thị, không đổi dữ liệu).
- Rê chuột hoặc chọn 1 dòng trong bảng layer → nét layer đó dày và sáng, layer khác mờ đi.
- **Đạt khi:** cả 7 màu ACI cơ bản và màu 250 đều nhìn rõ.

### [ ] GD3. Thanh công cụ
- Hiện tại: dùng icon hệ thống mỗi cái một kiểu; icon của "Nhập 3D → block 2D" và "3D → bản vẽ 2D" màu đen,
  chìm vào nền (`ui/main_window.py`, đoạn `addToolBar`).
- Làm bộ icon SVG nét đơn màu sáng, đồng bộ, đặt trong `jig2d3d/ui/icons/`
  (thêm vào dữ liệu đóng gói PyInstaller).
- Chia nhóm bằng vạch ngăn: **Tệp** (Mở, Gần đây, Tải lại, Làm mới) · **Xuất** (XUẤT 3D, Lưu STEP, Hàng loạt) ·
  **Công cụ** (Nhập 3D, 3D → 2D, Báo giá).
- "XUẤT 3D" là nút chính, nền màu nhấn.
- **Đạt khi:** rộng 1280px vẫn thấy đủ nút; mỗi nút có tooltip.

### [ ] GD4. Thanh công cụ 3D không bị cắt
- Hiện tại: rộng 1500px đã bị mất nút bên phải (dấu `»`) trong `ui/view3d.py`.
- Các nút góc nhìn / mặt cắt / trong suốt / cạnh / laser / đo / chụp ảnh thành cột icon nổi ở mép phải khung 3D;
  hàng trên chỉ còn "Màu" và "Vật liệu".
- **Đạt khi:** rộng 1280px không còn nút nào bị ẩn.

### [ ] GD5. Gọn hàng ngưỡng kiểm tra
- Bốn ô ngưỡng đang chiếm nguyên một hàng. Gom vào nút "⚙ Cài đặt kiểm tra" mở bảng nhỏ.
- Ô ngôn ngữ đưa về góc phải thanh công cụ chính.
- **Đạt khi:** chỉ còn 1 hàng công cụ; giá trị ngưỡng vẫn được lưu như cũ (`QSettings`).

### [ ] GD6. Bảng layer dễ đọc
- Màu thành ô tròn nhỏ; cột "Hiện" thành biểu tượng mắt bấm được.
- Cột "Loại" hiện chữ thường, bấm vào mới thành ô thả xuống.
- Layer "Bỏ qua" không có nét (`0`, `Defpoints`) ẩn đi, có nút "Hiện layer bỏ qua".
- Layer người dùng đã sửa tay có chấm màu nhấn.

### [ ] GD7. Danh sách kiểm tra bản vẽ
- Trên đầu là 2 nhãn đếm: số lỗi (đỏ), số cảnh báo (vàng); bấm để lọc.
- Không có lỗi thì hiện dải xanh "Bản vẽ đạt".
- Mỗi dòng có vạch màu bên trái theo mức độ, chữ tự xuống dòng.

### [ ] GD8. Màn hình chào
- Khi chưa mở file: ô kéo thả lớn viền đứt, nút "Mở DXF", danh sách file gần đây dạng thẻ (tên, thư mục, ngày sửa).
- Ẩn bảng layer trống ở bên trái cho đến khi mở file.

### [ ] GD9. Chú giải màu trên 3D
- Khi chọn màu "Theo độ sâu": góc trên trái khung 3D có bảng ô màu + "Mặt trước sâu 2.5", "Thủng"…
- Bấm 1 dòng chú giải thì làm nổi vùng đó. Ảnh chụp màn hình có kèm chú giải.

### [ ] GD10. Cửa sổ báo giá
- Thẻ lớn trên cùng: **giá bán / pallet** cỡ chữ to; dưới là giá vốn, tổng tiền, phút máy.
- Ô nhập chia 3 nhóm: Board · Linh kiện · Pallet.
- Bảng hạng mục thêm cột tỷ trọng (%) dạng thanh ngang.

## Giai đoạn 2 – Tính năng (chỉ làm sau giai đoạn 1)

### [ ] TN1. Nhớ chỉnh sửa layer theo từng bản vẽ
Sửa loại/độ sâu trên bảng layer thì lưu vào `<tên DXF>.layer.json` cạnh bản vẽ (giống `.lapghep.json`),
mở lại tự áp dụng và hiện thông báo; có nút "Bỏ chỉnh sửa đã lưu".

### [ ] TN2. Hoàn tác (Ctrl+Z / Ctrl+Y)
Cho các chỉnh sửa layer và đổi vị trí / vật liệu trong bộ lắp ghép.

### [ ] TN3. Xuất báo giá PDF
Một trang A4 gửi khách: ảnh 3D (nếu có), kích thước, vật liệu, số lượng, đơn giá, tổng tiền.
**Không** in giá vốn và hệ số lợi nhuận.

### [ ] TN4. Danh sách dao cần dùng
Từ bán kính góc trong và bề rộng rãnh, gợi ý đường kính dao cho từng layer; chỗ nào cần dao dưới 1 mm thì cảnh báo.
Cần test trong `tests/`.

### [ ] TN5. Báo có bản mới
Khi mở phần mềm, kiểm tra GitHub Releases ở luồng nền; có bản mới thì hiện 1 dòng kèm link, không tự tải.
Không có mạng thì im lặng. Không gửi thông tin gì của người dùng.
