# Màn hình Thiết kế 2D: vẽ jig ngay trong phần mềm

Ngày 2027-01-02. Trạng thái: người dùng đã duyệt ngày 2027-01-02.

## 1. Mục đích

Hiện nay người dùng vẽ trong AutoCAD, lưu, chuyển sang phần mềm, mở file rồi mới xuất 3D. Mục tiêu là làm trọn việc đó ở một chỗ: mở phần mềm → vẽ → bấm **Xuất 3D**, máy không cần AutoCAD.

**Coi là đạt khi:** vẽ xong một bộ jig thật từ đầu đến file STEP mà không mở AutoCAD; gerber nằm trong bản vẽ không làm chậm và không lọt vào khối 3D.

**Coi là hỏng (dù chạy được) nếu:**
- lưu file làm mất hoặc đổi thứ gì có sẵn trong bản vẽ;
- nét gia công bị bỏ khi xuất mà người dùng không được báo;
- kéo, phóng bị giật khi có gerber.

## 2. Điều người dùng đã quyết

- Bỏ hẳn AutoCAD, tự viết màn hình vẽ.
- Mở phần mềm lên là vào màn hình thiết kế 2D.
- Lệnh cơ bản đủ dùng: đường thẳng, hình tròn, bo góc, chamfer, trim, extend…; phần còn thiếu thì Claude bổ sung.
- Quản lý layer: bật/tắt, đóng băng, khoá. Có quản lý block.
- Bảng layer riêng cho gerber; khi xuất 3D thì loại cả bảng đó, càng nhanh càng tốt, để khỏi đọc nhầm.
- Chỗ cần xuất vẫn đặt trong khung như hiện nay (`xuatbanve`, `lapghep`), có nút Xuất 3D ngay trong màn hình vẽ.
- Ctrl+S lưu file DXF.
- Bố cục: layer / gerber / block bên trái, vùng vẽ bên phải, dòng lệnh ở dưới.
- Gerber lấy từ file DXF do phần mềm khác xuất ra, không dùng bộ đọc Gerber có sẵn.
- Nạp gerber: bấm chọn chỗ đặt. Phải mượt nhất có thể, kể cả mạch phức tạp.
- Mặt BOT trong file lúc đã lật, lúc chưa: giữ nguyên như file, có nút **Lật mạch** ngay lúc nạp.
- Dựng khung phần mềm trước; lisp bắt buộc phải có nhưng làm sau.

## 3. Các cách đã xem xét

| Cách | Được | Mất |
|---|---|---|
| **Tự viết màn hình vẽ (đã chọn)** | Không cần AutoCAD, xuất 3D thẳng từ bản đang vẽ | Nhiều việc nhất; lisp phải làm lại |
| Chạy AutoCAD thật trong cửa sổ phần mềm | Lisp giữ nguyên | Vẫn cần AutoCAD, mở chậm, ghép cửa sổ dễ hỏng |
| Thêm 1 nút trong AutoCAD | Ít việc nhất | Không có màn hình vẽ riêng |

Về khung vẽ: không mở rộng khung 2D đang có. Khung đó tạo một đối tượng Qt cho từng nét, hợp để xem, không hợp để sửa. Khung mới gom nét mỗi layer thành một hình (thử 60.000 nét: 14 ms một lần vẽ).

## 4. Màn hình

```
+--------------------------------------------------+
| Mở  Lưu  | Vẽ  Sửa  Block  Dim  |  [ XUẤT 3D ]   |
+---------------+----------------------------------+
|[Layer][Gerber]|                                  |
| o * - PHOI 10 |                                  |
| o * - F2      |           VÙNG VẼ 2D             |
| o * - THR     |                                  |
+---------------+                                  |
| Block         |                                  |
|  KTD000001-01 |                                  |
+---------------+----------------------------------+
| Lỗi bản vẽ: 0 | Lệnh: _                          |
+---------------+----------------------------------+
  o bật/tắt   * đóng băng   - khoá
```

- Màn hình hiện tại (bảng quy tắc layer, danh sách lỗi, mô hình 3D) **giữ nguyên**, thành tab bên cạnh. Các nút Thiết kế 3D, Hàn sóng, Jig từ PCB… không đổi.
- Mở nhiều bản vẽ cùng lúc bằng tab, chép nét giữa các bản bằng Ctrl+C / Ctrl+V (cần để chép từ bản cũ sang).

## 5. Bốn đợt

Mỗi đợt là một phần dùng được, có kế hoạch riêng. Đẩy lên nhánh chính là người dùng nhận ngay, nên đợt 1 chỉ thêm nút **Thiết kế 2D**. Xong đợt 2 mới đổi thành màn hình mặc định.

### Đợt 1: vẽ, sửa, lưu
- Vẽ: đường thẳng, polyline, hình tròn, cung, chữ nhật, đa giác, ellipse, chữ (TEXT / MTEXT).
- Sửa: xoá, move, copy, rotate, mirror, scale, offset, trim, extend, bo góc, chamfer, explode, join, stretch, mảng thẳng / tròn.
- Gõ lệnh tắt như AutoCAD (L, C, PL, TR, EX, F, CHA, O…); Enter / Space lặp lệnh, Esc huỷ. Gõ toạ độ `x,y`, `@dx,dy`, `@dài<góc`, hoặc gõ chiều dài theo hướng chuột.
- Bắt điểm: đầu mút, giữa, tâm, góc phần tư, giao điểm, vuông góc, tiếp tuyến, gần nhất. F3 bật/tắt bắt điểm, F8 vẽ thẳng góc.
- Chọn: bấm từng nét, kéo trái→phải (nằm trọn), phải→trái (chạm là chọn), nút nắm để kéo sửa.
- Đo khoảng cách, góc, bán kính, diện tích. Bảng thuộc tính của nét đang chọn. Chép thuộc tính (MA).
- Hoàn tác / làm lại không giới hạn trong phiên.
- Layer tối thiểu: danh sách, chọn layer hiện hành, tạo mới, bật/tắt.
- Ctrl+S ghi DXF; Ctrl+Shift+S lưu thành file khác; tự lưu dự phòng 5 phút một lần ra file riêng, mở lại sau khi sập thì hỏi khôi phục.

### Đợt 2: layer, gerber, xuất 3D
- Bảng layer: bật/tắt, đóng băng, khoá, màu, kiểu nét, đổi tên, xoá, gộp, lọc theo tên, chỉ hiện layer đang chọn, nhớ / trả lại trạng thái bật tắt.
- Cột **Ý nghĩa** ghi phần mềm hiểu layer đó là gì (phay trước 2 mm, lỗ thủng…), lấy từ quy tắc đang có; tên sai thấy ngay lúc vẽ.
- Nút **Nạp gerber**: chọn file DXF → chèn vào bản vẽ, mọi layer của file vào thẳng bảng Gerber, không đoán theo tên. Layer hoặc block trùng tên với bản vẽ jig thì thêm `GBR_` phía trước.
- Lúc đặt, mạch bám theo con trỏ bằng **ảnh chụp sẵn** (kèm khung bao và điểm bắt), không vẽ lại từng nét; đọc file ở luồng nền, có thanh tiến trình, huỷ được. Nạp vào là nét rời, không gom thành block. Cả lần nạp là một bước hoàn tác.
- Chuyển layer qua lại giữa hai bảng bằng kéo thả hoặc chuột phải. Ẩn / hiện / khoá / làm mờ cả bảng Gerber bằng một nút; nạp vào thì mặc định khoá (vẫn bắt điểm được).
- Mở bản vẽ cũ chưa có bảng Gerber: xếp sẵn theo quy tắc tên hiện có, báo đã xếp những layer nào để người dùng sửa.
- **Xuất 3D** (F6): xem mục 6. Bấm vào một lỗi thì vùng vẽ phóng tới chỗ đó.
- Đổi thành màn hình mặc định khi mở phần mềm.

### Đợt 3: block, kích thước
- Danh sách block có hình nhỏ; tạo, chèn, đổi tên, sửa tại chỗ, explode, chọn tất cả block cùng tên, thuộc tính (attribute), dọn block không dùng.
- DIM: dài, nghiêng, đường kính, bán kính, góc; kiểu dim có sẵn trong file được giữ.
- Hatch: hiện và giữ hatch có sẵn, tô vùng kín.

### Đợt 4: lisp
- 48 lệnh trong `LENHCHUNG.lsp` làm sẵn trong phần mềm, **đúng tên gõ cũ**. Trùng với lệnh tắt AutoCAD (`AA`, `DO`, `DS`…) thì lệnh của người dùng được ưu tiên.
- In hàng loạt ra PDF (INHL) và khung bản vẽ (CK, TKB, QK) nằm trong số này.
- Bộ chạy lisp cho các file khác: chạy được phần AutoLISP thông thường; lệnh gọi riêng vào AutoCAD (ActiveX, DLL, hộp thoại DCL phức tạp) thì báo rõ hàm nào chưa có, không im lặng bỏ qua.
- Đợt này viết bản thiết kế riêng trước khi làm.

## 6. Xuất 3D và gerber

1. Lấy **bản đang vẽ trong bộ nhớ**, không ghi file rồi đọc lại. Chưa Ctrl+S vẫn xuất được, và xuất không tự ghi đè DXF.
2. Bỏ mọi nét thuộc bảng Gerber **trước** khi nhận dạng, kể cả nét nằm trong block. Layer trong bảng này không được xét tên, không lên danh sách lỗi; chữ trên đó không được dùng đặt tên linh kiện; nét đó không lên khung bản vẽ PDF.
   Xét theo layer thật của **từng nét** (nét layer `0` trong block theo layer của block). Block đặt trên layer gerber mà bên trong có nét gia công thì nét gia công vẫn được xuất, kèm cảnh báo.
3. Phần còn lại đi đúng đường hiện nay: khung `xuatbanve`, `lapghep`, xuất hàng loạt, BOM, STEP.
4. Cửa sổ kết quả ghi: "Đã bỏ N layer gerber". Layer trong bảng Gerber mà tên đọc được thành nét gia công (vd `PHOI 6`) thì **cảnh báo rõ tên**, vì nhiều khả năng xếp nhầm.
5. Layer tắt hoặc đóng băng **vẫn được xuất** như hiện nay; chỉ bảng Gerber mới bị loại. Tắt một layer để nhìn cho dễ mà mất luôn hốc trên jig thì nguy hiểm.
6. Bản vẽ mới chưa có tên: hỏi chỗ lưu một lần trước khi xuất, vì vật liệu, BOM, chiều cao lắp được lưu cạnh file DXF.
7. PDF khung bản vẽ cũng lấy từ bản đang vẽ, không đọc lại file trên đĩa.

## 7. Ràng buộc

- Giữ nguyên mọi thứ trong DXF mà phần mềm không hiểu. Ghi ra file tạm, xong mới thay file thật; lần đầu lưu đè một file thì giữ bản cũ thành `.bak`.
- File đang mở bị chương trình khác sửa: hiện thanh báo, không tự nạp lại; lưu đè thì hỏi. Chính phần mềm vừa lưu thì không báo.
- Ellipse và spline giữ nguyên loại nét khi move, copy, rotate, mirror, scale; lệnh nào buộc phải đổi thành cung thì báo cho người dùng.
- Dán block trùng tên nhưng khác hình: tự đổi tên bản dán và báo, không âm thầm dùng hình cũ.
- File DXF đời R14 trở về trước khi lưu sẽ lên đời 2000: báo một lần.
- File DXF vẫn mở được bằng AutoCAD, nên trong lúc chuyển dần người dùng dùng song song được. Bảng Gerber ghi ngay trong DXF (dữ liệu kèm theo layer), đổi tên hay chép file không mất.
- Mốc tốc độ với 60.000 nét gerber: kéo / phóng dưới 30 ms mỗi khung hình, rê chuột bắt điểm và rê mạch lúc đặt dưới 16 ms, đọc file gerber không làm đứng cửa sổ, lọc gerber khi xuất dưới 1 giây.
- Chữ trên giao diện có đủ tiếng Việt và 中文. Quy tắc nhận dạng vùng phay không đổi.

**Không làm:** đọc / ghi DWG (DWG cũ cần đổi sang DXF trước khi bỏ AutoCAD), vẽ 3D trong màn hình này, không gian giấy (layout), xref, ràng buộc tham số.

## 8. Cách ghép vào mã hiện có

- `core/draft/`: bản vẽ (bọc tài liệu ezdxf, là nguồn dữ liệu duy nhất), nhật ký hoàn tác, lệnh sửa, bắt điểm, chọn, bảng gerber. Không phụ thuộc Qt, có test riêng.
- `ui/draft/`: khung vẽ, dòng lệnh, bảng layer / gerber / block, thanh công cụ.
- Phép tính bo góc, vát, offset, trim, extend, mirror, mảng dùng lại `core/sketch_geo.py` và `core/sketch_edit.py`; thiếu gì thì thêm vào đó. Phần phải viết thêm: bo / vát / offset / extend / mirror trên polyline (tách ra rồi nối lại, giữ đúng nét gốc), bo và vát hai đường chưa chạm nhau, bo R0, stretch, explode, join.
- Lệnh đăng ký một chỗ theo tên gõ; nút, phím tắt và bộ lisp ở đợt 4 đều gọi qua đó.
- `JigModel` nhận thêm tài liệu có sẵn và danh sách layer phải bỏ. Đường đọc từ file giữ nguyên. Bộ lọc gerber đặt ở một hàm chung, mọi chỗ mở block hoặc duyệt `doc.blocks` đều đi qua: `model._entity_shapes`, `_nested_views`, `note_unread`, `_has_area`, `_all_texts`; `assembly.block_model`; `batch._block_plates`, `_texts`; `groups._children`, `_direct_plate`, `_only_views`; `drawing_sheet.block_layers`, `build_sheets`.
- Các chỗ đang đọc lại DXF từ đĩa phải nhận được bản trong bộ nhớ: `main_window._read_drawing`, `_reread_batch`, `sheet_pdf.export_pdfs`.
- Dấu gerber ghi bằng XDATA trên layer: phải đăng ký APPID, và ghi lại khi chép layer sang bản vẽ khác (`Importer` của ezdxf bỏ mất XDATA của layer).
- Khoá vùng vẽ, lưu và tự lưu dự phòng trong lúc dựng 3D: phần đọc chữ có tạo block tạm trong bản vẽ.

## 9. Kiểm tra

- Mỗi lệnh sửa: test hình học + hoàn tác trả lại đúng như cũ.
- Mở → lưu → mở lại: số nét, block, kiểu dim, dữ liệu kèm (liên kết STEP) không đổi.
- Cùng một bản vẽ, xuất từ màn hình vẽ và xuất từ file phải ra cùng thể tích, cùng danh sách lỗi.
- Có gerber và không có gerber phải ra cùng khối 3D, kể cả khi layer gerber tên giống layer gia công.
- Test chỉ dùng bản vẽ tự dựng, không đưa file khách vào kho mã.

## 10. Để người làm tự quyết

Cách lưu nhật ký hoàn tác, cách chia nhỏ hình để vẽ nhanh, hình nút, màu con trỏ, thứ tự làm các lệnh trong một đợt.
