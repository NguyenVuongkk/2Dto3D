# Jig 2D → 3D

Phần mềm Windows đọc bản vẽ jig SMT (DXF), tự nhận dạng độ sâu theo tên layer, kiểm tra lỗi bản vẽ và dựng mô hình 3D sau gia công.

## Tải về (không cần cài Python)
Bản mới nhất (link cố định, không cần đăng nhập):
https://github.com/NguyenVuongkk/2Dto3D/releases/latest/download/Jig2D3D-windows.zip

Giải nén → chạy `Jig2D3D.exe`. Các bản cũ (giữ 5 bản gần nhất) ở mục **Releases**.

Chạy từ mã nguồn: cài Python 3.12+ rồi chạy `run_windows.bat`.

## Ngôn ngữ / 语言
Trên thanh công cụ có ô **Ngôn ngữ / 语言**: Tiếng Việt hoặc 中文 (简体). Đổi là áp dụng ngay cho toàn bộ giao diện,
bảng layer, danh sách cảnh báo và hộp thoại; lựa chọn được nhớ cho lần mở sau. Tên layer trong bản vẽ giữ nguyên.

## Điều khiển 3D (giống SolidWorks)
Chuột giữa kéo = xoay quanh tâm mô hình · Ctrl + chuột giữa = dịch · Shift + chuột giữa = phóng/thu ·
con lăn = phóng/thu tại vị trí con trỏ (lăn ra trước = thu nhỏ; nút "Đảo chiều lăn" để đổi) ·
nhấp đúp chuột giữa hoặc phím F = vừa khít · phím mũi tên = xoay 15° (Shift 90°) · chuột trái = chọn điểm/đo.

## Quy ước tên layer

| Tên layer | Ý nghĩa |
|---|---|
| `PHOI 6` | Biên dạng phôi, dày 6 mm (bắt buộc) |
| `F1.2` | Phay mặt trước sâu 1.2 |
| `F1.47+2.53--4.0` | Đã phay 1.47, phay tiếp tới tổng sâu 4.0 (lấy số sau `--` hoặc `=`) |
| `B4.2` | Phay mặt sau sâu 4.2 |
| `THR` | Phay thủng |
| `VAT C1` | Vát C1 mặt trước, phía trong phần phay thủng / hạ bậc |
| `VAT 0.5+C1` | Vát C1, mép vát thấp hơn mặt phôi 0.5 |
| `VAT C1 BOT` | Vát mặt sau (`BOT VAT C1` cũng được). Nét vát nằm trong hốc cùng mặt mà không ghi độ sâu mép thì tự lấy độ sâu hốc làm mép vát |
| `BOT V120 sau 3.0` | Đường **tâm dao vát** 120° (mũi nhọn), mũi dao sâu 3.0 tính từ mặt sau. Dao chạy theo đường, không cần trùng mép lỗ. `V90`, `VAT120` cũng được; không ghi `BOT` = mặt trước |
| `DAO VAT C0.2` | Đảo / chốt giữ lại, đỉnh vát C0.2 |
| `LASER`, `刻字` | Khắc laser (chỉ hiển thị) |
| Layer khác | Bỏ qua (khung, kích thước, ghi chú, hình chiếu...) |

- Hai đường kín lồng nhau trên cùng layer → phay phần ở giữa.
- 1 đường kín → phay bên trong. 2 lồng nhau → phay giữa. 3 lồng nhau → phay trong cùng và giữa 2 nét ngoài. 1 nét bao nhiều nét con → phay trong nét ngoài, các nét con là **đảo** giữ lại.
- **Nét viền** (đường kín lớn sát mép phôi, layer F/B) → mặc định **phay viền ngoài** (dải giữa mép phôi và nét viền); nét trong viền vẫn theo các quy tắc trên, nét ngoài viền không ảnh hưởng. Nếu bên trong có nét chiếm ≥ 50% diện tích thì coi là cụm nét lồng nhau, không phải viền. Ghi `VIEN` / `TRONG` vào tên layer (vd `B2.5 TRONG`) để chỉ định.
- Nét nông nằm gọn trong vùng phay sâu hơn cùng mặt (vd `B0.9` trong `B1.8`) → **bậc giữ lại** ở độ sâu nông.
- Nét trùng khít nhau ở layer nông và layer phay tiếp sâu hơn (vd cùng lỗ Ø4 ở `F1.2+1.1--2.3` và `F1.2+1.1+2.1--4.4`) → phay hết độ sâu lớn, không tính là bậc.
- Chỉ xét nét nằm trong biên phôi, nên nét mẫu chú thích ở ngoài bị bỏ qua.
- Không phân biệt chữ hoa/thường, có dấu hay không dấu.

## Kiểm tra tự động
- Nét không kín (tô đỏ, đánh dấu 2 đầu hở). Nét rời khít nhau được tự nối.
- Nét trùng/thừa, đường bao tự cắt.
- **Đế mỏng**: phần còn lại theo chiều dày (đáy hốc, chỗ mặt trước và mặt sau chồng nhau) < **Đế tối thiểu** (mặc định 0.6 mm), hoặc bị thủng.
- **Thành ngang mỏng**: thành đứng giữa 2 hốc, hoặc giữa hốc và mép phôi, < **Thành ngang tối thiểu** (xét ở mọi độ sâu, cả mặt trước lẫn mặt sau).
- **Hạ bậc–vát mỏng**: chỗ mỏng nhất giữa hạ bậc phay mặt trước và mặt vát mặt sau (dao V `BOT V90/V120 sau …`, `VAT BOT C…` coi như dao V90), và ngược lại, < **Hạ bậc–vát tối thiểu**. Tính theo mặt nón dao; dao ăn vào hốc -> báo thủng.
- Cảnh báo nằm cạnh nét hở sẽ ghi thêm "có thể do nét hở".
- Độ sâu vượt chiều dày phôi.
- Tên layer cộng sai (vd `F1.47+1.53=4.0`).
- Chữ laser nằm trên vùng phay.
- Nét vát không nằm trên mép phay nào.

## Sử dụng
1. **Mở DXF** (Ctrl+O hoặc kéo thả). Mở file mới đè lên file đang làm thì phần mềm tự xoá sạch trạng thái cũ. Nút **Làm mới** (Ctrl+R) đưa phần mềm về trạng thái như lúc vừa mở. Bảng layer bên trái hiện loại và độ sâu đã nhận dạng. Có thể đổi loại hoặc sửa giá trị trực tiếp.
2. Xem danh sách lỗi; click vào một dòng để phóng tới vị trí lỗi trên bản vẽ.
3. **XUẤT 3D** (F6) để dựng mô hình. Trong khung 3D:
   - Click lên mô hình để xem độ sâu mặt trước, mặt sau và độ dày còn lại tại điểm đó.
   - Có các nút góc nhìn, mặt cắt, đo khoảng cách, đổi màu vật liệu và chụp ảnh.
4. **Lưu STEP**: khối đặc mở được bằng SolidWorks, Inventor, NX, Creo, Fusion... Chữ laser không đưa vào STEP.
   - Bản vẽ không có dao vát V: STEP chính xác, cung tròn thật.
   - Có dao vát V thì chọn 1 trong 2:
     - **Đầy đủ vát V**: có đủ mọi chi tiết; mặt cong chia thành nhiều mặt phẳng nhỏ, file lớn hơn.
     - **Chính xác**: cung tròn thật nhưng không có vát V.
5. **Lưu STL**: để gửi khách duyệt hoặc in 3D.
