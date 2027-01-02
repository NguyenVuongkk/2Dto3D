# Jig 2D → 3D

Phần mềm Windows đọc bản vẽ jig SMT (DXF), tự nhận dạng độ sâu theo tên layer, kiểm tra lỗi bản vẽ và dựng mô hình 3D sau gia công.

## Cài và chạy (Windows)
Cài Python 3.12+ rồi chạy `run_windows.bat`.

**Tự cập nhật:** mỗi lần mở bằng `run_windows.bat`, phần mềm kiểm tra GitHub; có bản sửa mới thì tự kéo về, chạy thử rồi mới dùng và hiện hộp báo đã sửa gì. Mất mạng, bản mới chạy lỗi hoặc trùng chỗ với file đang sửa dở thì giữ nguyên bản đang có và vẫn mở bình thường.

Bản `.exe` không còn được đóng gói tự động: các bản ở mục **Releases** là bản cũ. Cần `.exe` thì chạy tay workflow
**Build Windows exe** trên GitHub (tab **Actions**).

## Ngôn ngữ / 语言
Trên thanh công cụ có ô **Ngôn ngữ / 语言**: Tiếng Việt hoặc 中文 (简体). Đổi là áp dụng ngay cho toàn bộ giao diện,
bảng layer, danh sách cảnh báo và hộp thoại; lựa chọn được nhớ cho lần mở sau. Tên layer trong bản vẽ giữ nguyên.

## Điều khiển 3D (giống SolidWorks)
Chuột giữa kéo = xoay quanh tâm mô hình · Ctrl + chuột giữa = dịch · Shift + chuột giữa = phóng/thu ·
con lăn = phóng/thu tại vị trí con trỏ (lăn ra trước = thu nhỏ; nút "Đảo chiều lăn" để đổi) ·
nhấp đúp chuột giữa hoặc phím F = vừa khít · phím mũi tên = xoay 15° (Shift 90°) · chuột trái = chọn điểm/đo.

Góc nhìn (mọi khung 3D): **Trên** (mặt F), **Dưới** (mặt B), **Trước**, **Sau**, **Trái**, **Phải** nhìn thẳng tuyệt đối,
và **ISO**. Mặc định mở ở **Trên**, chiếu vuông góc; bật nút **Phối cảnh** khi cần.

## Mô phỏng hàn sóng (nút **Hàn sóng**)
Kiểm tra khả năng lên thiếc của jig hàn sóng. **Kết quả chỉ để tham khảo**, chưa đối chiếu với jig hàn thật.

1. **Chọn file STEP bộ jig (có PCB)**: 1 file gồm jig và PCB đã lắp đúng vị trí, đáy jig ở phía Z nhỏ. Phần mềm hiện 3D cả bộ.
2. Chỉ cho phần mềm, theo dòng hướng dẫn phía trên hình:
   - **Jig**: bấm vào tấm đáy (tấm có cửa hàn).
   - **PCB**: bấm vào PCB, phần mềm giữ nguyên vị trí lắp trong file. Bị đồ gá che thì bấm **chuột phải** vào phần che để ẩn cả cụm.
     Không có PCB thì bấm **Không có PCB** (đánh giá theo mặt PCB phẳng).
   - **Cửa hàn**: giữ chuột trái kéo khung quanh từng chỗ, khoanh được nhiều khung. Lỗ thủng từ 20 mm² (lỗ không có gờ đỡ PCB: từ
     40 mm²) nằm trong khung từ một nửa trở lên là cửa hàn, phần mềm bám đúng thành lỗ nên khoanh rộng hơn cũng được.

   Jig nhiều hốc mà file chỉ lắp 1 PCB: hốc trống nào vừa PCB đó (từ 90%) thì được tính như có cùng PCB. Chân linh kiện nhô xuống dưới
   bo được tô màu riêng. Bấm **Chọn lại jig / PCB / cửa hàn** để sửa lựa chọn mà không phải đọc lại file.
3. Sửa **Độ ngập** (tính từ đáy jig; mặc định = mặt dưới PCB + 2/3 bề dày PCB 1.6 mm), màu đổi theo.
4. Bấm từng cửa trong bảng để xem bề rộng, chiều sâu và **lý do** bị hạ mức. Không bắt buộc: **Mô phỏng dòng thiếc cửa đang chọn** (CFD: máy tính
   dòng thiếc và khí chảy trong cửa).

| Màu | Ý nghĩa |
|---|---|
| Xanh | Chắc lên thiếc: vẫn tới PCB cả khi sóng thấp hơn 0.5 mm và vách jig đẩy thiếc mạnh hơn |
| Vàng | Chưa chắc: bình thường thì tới, gặp trường hợp xấu thì không; hoặc góc / khe hẹp hơn chiều sâu |
| Đỏ | Thiếc không tới |

| Đánh giá | Khi nào |
|---|---|
| Đạt | Rộng từ 1.7 lần chiều sâu (đáy jig → mặt dưới PCB) và ít nhất 80% dải 3 mm sát thành xanh |
| Cần xem | Rộng 1.0 – 1.7 lần chiều sâu, mức sóng sát giới hạn, nhiều góc hẹp, PCB kín khí, hoặc chân cách thành dưới 2.5 mm |
| Nguy cơ | Thiếc không vào tới PCB, hoặc cửa hẹp hơn chiều sâu |

"Rộng" = đường kính vòng tròn lớn nhất lọt trong cửa. Cách tính: hình cân bằng của thiếc lỏng (sức căng mặt ngoài + trọng lượng)
trong khối 3D của cửa, có trần PCB và mặt vát đáy jig. Nguồn các ngưỡng (thiếc không chì):
- Bề rộng / chiều sâu 1.0 và 1.7: quy tắc của nhà làm jig ([Macaos/Elprint](https://manuals.macaos.com/modules/pallet/guidelines)).
- Chân cách thành 2.5 mm: cùng nhà trên; thí nghiệm của
  [Celestica](https://www.electronics.org/system/files/technical_resource/E5%26S17_02.pdf) cho thấy càng gần thành càng nhiều lỗi.
- Góc thấm của thiếc trên vật liệu jig (135°, xấu 150°): **giả định**, không tìm được số đo công bố. Cần ảnh hàn thật để chỉnh.

Kiểm tra nhanh chưa tính khí kẹt (chỉ cảnh báo khi bỏ tích "PCB có lỗ thoát khí"), nhiệt, flux, lực đẩy của sóng.
Hình mô phỏng dòng thiếc: đỏ = thiếc không chạm, vàng = chạm rồi tuột hoặc vệt chỉ dày 1 ô lưới (chưa chắc).
Số % của CFD cũng chỉ tính dải 3 mm sát thành. CFD không phải chuẩn: kết quả đổi nhiều theo cỡ lưới và hướng vách.
CFD coi PCB phẳng ép sát jig; chưa xét nhiệt, flux, thiếc đông đặc, bắc cầu và lúc jig rời sóng.

CFD cần **OpenFOAM** (miễn phí): chạy `cai_openfoam.bat` 1 lần (cài WSL + Ubuntu 24.04, có thể phải khởi động lại máy). Cỡ lưới
(0.5 – 1 mm) tự chọn để thời gian ước tính không quá 1 phút 1 cửa; cửa lớn dùng lưới thô nhất mà vẫn lâu hơn. Đo trên
i5-12600KF với jig thật: cửa 50 – 120 mm² dưới 1 phút, 350 mm² khoảng 1 phút, 900 mm² gần 3 phút. Lưới thô thường cho kết quả
**lạc quan hơn** khoảng 10 – 20 điểm % so với lưới 0.625 mm: dùng để so các cửa với nhau, không lấy làm con số chính xác.

## Jig từ PCB (nút **Jig từ PCB**)
Nạp file mạch của khách, phần mềm tự khoét hốc tránh linh kiện cho jig in thiếc và jig SMT, xuất DXF đúng quy ước layer bên dưới và dựng luôn 3D.

1. **Chọn file** (hoặc kéo thả vào cửa sổ):
   - **ODB++** (.tgz, .zip, thư mục): có sẵn viền, vị trí, chiều cao linh kiện. Nhiều bước thì mặc định lấy panel.
   - Không có ODB++: chọn cùng lúc Gerber **viền panel**, Gerber **kem hàn TOP / BOT**, file **khoan**, **BOM**, **pick and place** (để chung
     trong 1 file .zip cũng được). Pick and place chỉ có 1 bo, khác gốc toạ độ với Gerber: phần mềm tự tìm đủ các bo trong panel.
     File bị nhận sai loại thì đổi ở cột **Loại**.
2. Chọn **loại jig**. Mặt úp xuống jig mặc định là mặt ít linh kiện; úp mặt TOP thì hình tự lật gương.
3. Nhập **chiều cao** cho các mã còn đỏ trong bảng (số lớn nhất trong datasheet). Gõ 1 lần là nhớ vào kho cho các đơn sau. Chọn nhiều dòng rồi gõ
   1 số, hoặc **Nhập từ Excel** (cột mã, dài, rộng, cao).
4. Bấm **Xuất DXF**, hoặc **Xuất DXF và dựng 3D**. Còn dòng lỗi đỏ thì chưa cho xuất; bấm vào dòng lỗi để thấy chỗ bị.

| | Jig in thiếc | Jig SMT – hạ PCB | Jig SMT – chặn góc chữ L |
|---|---|---|---|
| PCB | Nằm trên mặt jig | Chìm xuống, nhô 0.1 | Nằm trên mặt jig, 4 miếng chữ L rời bắt ốc |
| Sâu hốc | 5 cho mọi linh kiện; con cao quá 4.5 thì hốc riêng = cao + 0.5 | (dày PCB − 0.1) + cao nhất nhóm + 0.5 | cao nhất nhóm + 0.5 |
| Khe hở ngang | 3 | 2 | 2 |

- Góc bo R2. Mọi số trên đều chỉnh được; thông số nhớ riêng từng loại jig, còn độ dày PCB và cỡ phôi thì nhập theo từng đơn.
- Linh kiện cao lệch nhau không quá 0.5 chung 1 bậc; thấp dưới 0.1 thì bỏ qua; cao trên 3 thì liệt kê, trên 4 thì cảnh báo.
- Không để thành mỏng hơn 2 × R (nhôm) hoặc 2.5 × R (Durostone, Bakelite, FR4), không để đảo nhỏ và mảng jig bị cắt rời.
- Chân cắm của linh kiện mặt kia: khoét thủng (`THR`) cách chân 2. Gerber không ghi lỗ nào có chân nên mọi lỗ mạ từ Ø0.55 đều coi là lỗ
  chân cắm; lúc đặt lên jig chưa cắm linh kiện chân thì bỏ tích ô này.
- Miếng chữ L mặc định dày 2, rộng 8, mỗi cạnh 20, ốc M2 đầu chìm. Tấm jig khoét chỗ ngồi cho miếng này và khoan mồi để ta rô; DXF có thêm bản vẽ
  miếng chữ L và khung `lapghep` để xem cả bộ trên 3D.

**Chống sót linh kiện.** Phần mềm so lớp kem hàn với pick and place: pad có kem hàn mà không có linh kiện nào thì báo và khoét tránh luôn (jig SMT bắt
nhập chiều cao cho chỗ đó). Có trong BOM mà không có toạ độ cũng báo. Xuất xong, phần mềm đọc lại chính file DXF đó và đo độ sâu tại từng linh kiện.

Không bao giờ đoán chiều cao. Số chỉ tra được theo loại vỏ, hoặc đọc từ tên vỏ IPC (`CAPC2012X135N` = cao 1.35), được tô vàng và nhắc kiểm:
cùng 1 vỏ vẫn có con cao hơn. Kho nằm ở `~/.jig2d3d/linh_kien_smt.db`, xem và sửa được bằng DB Browser for SQLite.

Chưa vẽ: ray mặt sau, hốc lấy tay, lỗ hút, chữ khắc. Chưa đọc được: .rar, .7z (giải nén trước), Excel đời cũ .xls (lưu lại thành .xlsx).

## Chỉ xuất những bản vẽ cần (khung `xuatbanve`)
Giữ một bản vẽ tổng, không cần tách file: vẽ một **hình chữ nhật** trên layer `xuatbanve` (không phân biệt hoa/thường,
dấu; đặt cả khung thành block tên `xuatbanve` cũng được) rồi kéo các bản vẽ cần xuất vào trong.

| Trường hợp | Phần mềm xử lý |
|---|---|
| File **có** khung | Chỉ xử lý những gì nằm trong khung; bên ngoài bỏ qua hoàn toàn, kể cả lỗi bản vẽ |
| File **không có** khung | Xử lý cả bản vẽ như bình thường |
| Linh kiện **vắt ngang** mép khung | Không xuất, có cảnh báo ghi tên để kéo vào hẳn |
| Khung trống / khung vẽ hở | Báo cho biết, không xuất gì |
| Nhiều khung `xuatbanve` | Gộp tất cả |
| Bộ lắp ghép | Kéo cả khung `lapghep` vào trong `xuatbanve`; nằm ngoài thì không dựng (có cảnh báo) |

Trước khi xuất, phần mềm ghi rõ trong khung có bao nhiêu linh kiện và bỏ qua bao nhiêu cái bên ngoài. Có khung thì dù
chỉ 1 linh kiện cũng vào cửa sổ xem trước của xuất hàng loạt. Tên file vẫn lấy theo chữ dưới bản vẽ, kể cả khi dòng
chữ còn nằm ngoài mép khung.

## Xuất hàng loạt (nhiều linh kiện trong 1 file DXF)
Gộp các linh kiện vào 1 file DXF, **mỗi viền phôi (layer `PHOI <dày>`) là 1 linh kiện** (viền nằm trong viền khác
hoặc trùng nhau không tính). Mỗi linh kiện tự có layer gia công, vát, laser… nằm trong viền của nó.
- Mở file bình thường: nếu đếm được **1 linh kiện** thì làm như cũ; **nhiều linh kiện** thì phần mềm hỏi có xuất hàng
  loạt không. Chọn **Không** → về trạng thái ban đầu để bạn xem lại bản vẽ.
- Chọn **Có** → hiện cửa sổ xem trước: mỗi linh kiện là 1 thẻ nhỏ (hình + ô tích chọn + tên), bấm vào để phóng to; không hiện bản
  vẽ 2D. Thẻ viền đỏ = còn lỗi, viền cam = có cảnh báo. Có thể bỏ tích những linh kiện lỗi (nút **Bỏ chọn lỗi**) để xuất riêng các linh kiện đạt, hoặc **Đóng** để sửa bản vẽ rồi làm lại (thông số đã điền
  vẫn được giữ). Phím Esc chỉ rời ô đang gõ, không đóng cửa sổ này.
- **Màu từng linh kiện**: nút màu trên mỗi thẻ ở tab Linh kiện (cả trong cửa sổ phóng to) mở
  bảng **30 màu** kèm mục **Tự động**. Màu đã chọn dùng cho hình 3D, bản vẽ PDF và file STEP.
- **Vật liệu và màu đi theo nhau**: đổi ở thẻ linh kiện thì bộ lắp ghép (và PDF) đổi theo; vật liệu đổi ở bảng lắp ghép thì thẻ cũng đổi theo. Thẻ
  được ghép với linh kiện lắp ghép theo tên block / mã bản vẽ, tên không khớp thì so hình.
- **Màu nền 3D**: **Cài đặt → Hiển thị / PDF** (mặc định trắng, hoặc 1 trong 30 màu), áp dụng cho mọi khung 3D. Trong cửa sổ xem trước bấm nút **Cài đặt** cạnh **Đo mặt**.
- **Thứ tự linh kiện**: mặc định mã có chữ **KTD** đứng trước (theo số -01, -02…), các linh kiện khác ở cuối;
  bấm tiêu đề cột để sắp lại. Bảng trong PDF đi đúng thứ tự đang hiện, thứ tự đã sắp được nhớ theo file DXF.
- **Tự xếp thứ tự dòng BOM**: nhấn giữ **số thứ tự** (hoặc ô chữ) của dòng rồi kéo lên / xuống, vạch xanh chỉ chỗ sẽ
  thả, Esc để thôi. Cách khác: bấm chọn dòng rồi bấm **▲ Lên** / **▼ Xuống** (hoặc Ctrl + ↑ / ↓), hoặc chuột phải →
  *Lên đầu bảng*, *Xuống cuối bảng*. Dùng được cho cả 3 bảng (gia công, tiêu chuẩn, bảng phụ); PDF và Excel đi theo.
  Thứ tự nhớ trong `<tên DXF>.lapghep.json` theo mã bản vẽ: sửa chiều cao trong CAD không mất, linh kiện vẽ thêm nằm
  cuối bảng. Bấm tiêu đề cột hoặc chuột phải → *Trở về thứ tự tự động* là bỏ thứ tự tự xếp. Cột số bên trái đúng
  bằng **STT** in trên PDF, dòng bỏ tích ghi `–`.
- **Tên thay thế** (cột thứ 2 bảng lắp ghép): bảng BOM và chú thích trên hình của bản vẽ PDF ghi tên thay thế; để trống
  thì ghi mã bản vẽ (theo tên block). Mỗi bảng chỉ có 1 cột tên: bảng gia công là **Mã bản vẽ**, bảng tiêu chuẩn và
  bảng phụ là **Tên linh kiện**.
- **Ngôn ngữ**: đổi Tiếng Việt / 中文 ngay ở góc trên bên phải bảng lắp ghép, không mất lựa chọn đang làm.
- **Để trống vật liệu**: chọn **(để trống)** ở ô Vật liệu; PDF không ghi vật liệu và khối lượng của linh kiện đó,
  tổng khối lượng cả bộ ghi **≥** (chưa gồm phần để trống).
- **Đổi tên vật liệu…** (hàng tiêu đề Linh kiện gia công, hoặc Cài đặt → Vật liệu): sửa tên và tên tiếng Trung hiện khi giao diện 中文.
- **Sắp xếp bảng lắp ghép**: bấm tiêu đề cột, bấm lần nữa để đảo chiều.
- **Số bộ và 3 bảng BOM** (tab Lắp ghép): điền **Số bộ jig cần sản xuất**; cột **SL tổng** = SL 1 bộ × số bộ.
  - **Linh kiện gia công** và **Linh kiện tiêu chuẩn** (tên block bắt đầu bằng `lktc_`, vd `lktc_LOXO_Duoi1_-10`;
    tiền tố không hiện trong tên linh kiện).
  - **Bảng phụ** (chỉ hiện khi có dòng): chọn 1 dòng rồi bấm **Chuyển sang bảng phụ** (mọi linh kiện cùng tên block
    rời bảng cũ, bấm **Trả về** để quay lại), hoặc **Thêm dòng bảng phụ** để gõ linh kiện không có trong bản vẽ.
    Dòng gõ tay có mã được tự nhớ vào **Kho linh kiện phụ** (bên dưới bảng phụ, dùng chung mọi bản vẽ,
    `~/.jig2d3d/kho_linh_kien_phu.json`); chọn linh kiện trong kho rồi bấm **Thêm vào bảng phụ** (hoặc bấm đúp) để thêm
    lại mà không cần chèn block vào bản vẽ 2D. **Xoá khỏi kho** chỉ xoá trong kho, không đụng bảng phụ.
    Bảng này chỉ có **Tổng số lượng** do bạn điền, không nhân theo số bộ (khi chuyển sang được điền sẵn SL tổng).
  - **Lưu trạng thái** (cạnh nút Xuất STEP): chép mọi thông số đã điền của bản vẽ (mọi bộ: vật liệu, màu, tên thay thế, bảng phụ,
    thời gian gia công, lỗi đã bỏ qua…) vào `<tên DXF>.trangthai.json` (phím tắt Ctrl+S). Lần sau mở DXF mà thông số khác bản lưu thì được hỏi
    có khôi phục không; mở thẳng file `.trangthai.json` (Ctrl+O hoặc kéo thả) thì khôi phục luôn rồi làm tiếp. Nếu thông số hiện
    tại **mới hơn** bản lưu thì phần mềm nói rõ và hỏi trước; bản ngay trước khi khôi phục được cất ở `<tên DXF>.truockhoiphuc.json`
    (mở thẳng file đó là lấy lại được).
  - **Đổi tên file DXF**: thông số nằm lại ở tên cũ. Mở bản vẽ tên mới chưa có thông số thì phần mềm tìm trong cùng thư mục
    bộ thông số có từ 80% linh kiện đã điền trùng tên block (không kể linh kiện tiêu chuẩn) rồi hỏi có dùng lại không; đồng ý là chép
    sang cho từng bộ, file cũ giữ nguyên. DXF cũ vẫn còn trong thư mục (chép ra thành bản khác) thì phải trùng cả 80% linh kiện của
    bản vẽ mới, để không nhận nhầm jig khác dùng chung vài tấm. Bản cũ chỉ điền số bộ / ngày mà chưa đụng tới linh kiện nào thì
    không nhận ra được.
  - **Xuất BOM Excel** (cạnh chữ Linh kiện gia công): file `.xlsx` chỉ gồm **linh kiện gia công**, 3 cột **Mã linh kiện**,
    **Vật liệu**, **Số lượng** (tổng = SL 1 bộ × số bộ). Cùng mã và vật liệu gộp 1 dòng.
    Không gồm linh kiện tiêu chuẩn, bảng phụ và linh kiện đã bỏ tích.
  - PDF lắp ráp in đủ các bảng tách riêng, ghi số bộ. Số bộ và bảng phụ được nhớ trong `<tên DXF>.lapghep.json`.
- **Thu gọn bảng bên phải** bằng dải nút ▶ / ◀ cao hết khung.
- **Cảnh báo** nằm dưới bảng, hiện 3 dòng (cuộn để xem tiếp); nút **Phóng to** cho danh sách chiếm hết bảng bên phải,
  bấm **Thu nhỏ** để trở lại.
- Ổn thì bấm **Xuất STEP**, chọn thư mục:
  - Bản vẽ có khung `lapghep`: ra 1 file STEP lắp ráp, gồm các linh kiện đang tích trong bảng lắp ghép.
  - Bản vẽ không có khung `lapghep`: mỗi linh kiện đang tích trên thẻ ra 1 file `.step` riêng.
- **Tên file** = chữ (TEXT/MTEXT) nằm ngay bên dưới viền phôi (chữ thuộc viền phôi nằm ngay phía trên nó, cách tối
  đa 60 mm hoặc 0.75 chiều cao phôi). Không có chữ thì lấy **tên block** (nếu linh kiện vẽ thành block), không phải
  block thì đặt `năm tháng ngày_số thứ tự`, vd `20261210_02`. Số thứ tự xếp từ trên xuống dưới, trái sang phải. Sửa tên
  được trong cửa sổ phóng to của linh kiện; tên trùng tự thêm `_2`, `_3`.
- Chữ nằm trong viền phôi (vd chữ khắc laser) không dùng làm tên.

## Nhập linh kiện 3D (STEP) vào bản vẽ lắp ghép
Dùng cho linh kiện chỉ có file 3D (mua ngoài, có mặt cong…).

1. Bấm **Nhập 3D → block 2D**, chọn một hoặc nhiều file `.step`/`.stp`.
   Với từng file, cửa sổ **chọn hướng** hiện ra: bấm vào mặt quay lên (hướng **Z**), rồi mặt quay sang phải (hướng
   **X**); hướng Y tự tính, hình 2D xem trước ngay. Kéo chuột để xoay, có nút đảo chiều Z/X, **Xoay 90°** và **Giữ hướng gốc**.
   Linh kiện tròn (ốc, chốt, bạc…) không có hai mặt bên vuông góc: bấm một mặt phẳng ở đầu (vd mặt trên đầu ốc) rồi bấm
   **⬆ Mặt đó hướng LÊN** hoặc **⬇ Mặt đó hướng XUỐNG** – X, Y tự tính, muốn xoay hình chiếu thì dùng **Xoay 90°**.
   Nhấn `Enter` sang file tiếp theo. Phần mềm nhớ hướng của từng file, lần sau chỉ cần `Enter`. Sau cùng lưu file
   `..._khoi.dxf`.
   Ô **Lấy nét** dưới hình 2D: **Toàn bộ các nét (cả nét khuất)** (mặc định), **Chỉ nét mặt trước** (những nét nhìn thấy từ phía Z) hoặc
   **Chỉ nét mặt sau** (nét nhìn thấy từ phía đáy, vẫn vẽ theo hướng nhìn từ trên, không lật, để khớp vị trí). Viền
   ngoài và lỗ thủng luôn có. Phần mềm nhớ lựa chọn lần trước.
   Nét được chiếu từ chính mặt và cạnh của khối (như lệnh tạo hình chiếu trong CAD): gồm cả đường ranh ở góc bo / mặt
   lượn, đường bao mặt cong; cung tròn giữ là cung thật (cả viền ngoài và lỗ thủng, nên bắt được tâm lỗ; không có nét
   trong vẽ đè lên viền). File lớn (hàng nghìn mặt) xuất mất vài chục giây.
2. Mở file đó trong CAD, chọn block, `Ctrl+C` rồi `Ctrl+V` vào khung `lapghep`. Tên block = tên file STEP; có thể đổi
   tên (vd thêm `_Z-5`).
3. Dời / xoay / lật block trong CAD thì linh kiện 3D dời theo. Khối 3D lấy **đúng từ file STEP gốc**; hình 2D chỉ để
   đặt vị trí (sửa nét trong block không đổi khối 3D; phóng to block không phóng khối).

Block nhớ đường dẫn file STEP; nếu chuyển file đi, hãy đặt file STEP cùng tên cạnh bản vẽ lắp ghép. Block từ file 3D chỉ
dùng được trong khung `lapghep`.

File STEP lớn (từ 1 MB, vd bảng mạch) được nhớ đệm ở `~/.jig2d3d/step_cache`: lần đọc đầu như bình thường, các lần sau gần như tức thì. Sửa hoặc thay file STEP thì phần mềm tự đọc lại; xoá thư mục này bất cứ lúc nào cũng được.

## Xuất file 3D thành bản vẽ 2D gia công
Bấm **3D → bản vẽ 2D**, chọn file `.step`/`.stp`, chọn hướng (mặt trên = mặt trước khi gia công), lưu `..._2d.dxf`.
File này mở lại bằng phần mềm là dựng được 3D.

| Trên khối 3D | Trên bản vẽ |
|---|---|
| Biên ngoài, chiều dày | layer `PHOI <dày>` |
| Hốc mặt trước / mặt sau | `F<sâu>` / `B<sâu>`; mọi vị trí cùng độ sâu chung 1 layer |
| Lỗ thủng | `THR` (màu số 6) |
| Vát 45° | layer `VAT C1`, `VAT 3+C0.5 BOT`… Ghi chung tên layer phay (`B2 vat C1`, `THR vat C1`) khi nhờ vậy khỏi cần layer `VAT` riêng |
| Vát quanh mép phôi | ghi vào layer phôi: `PHOI 5 vat C0.2` (mặt sau `BOT`, hai mặt `TOPBOT`) |
| Chữ khắc, mũi tên chỉ hướng ở mặt trước | layer `LASER` (viền chữ) |

**Ít layer nhất có thể**: cách ghi vát được chọn cho cả file sao cho tổng số layer nhỏ nhất. Vát C1 chạy qua bậc nông 0.2
(file 3D tách thành mặt C1 và mặt C0.8) vẫn là 1 đường dao `VAT C1`. Độ sâu chỉ lệch 0.01 mm do làm tròn được gộp chung;
khác độ sâu hoặc khác mặt thì luôn để layer riêng. Tên linh kiện nằm ở layer `0`.

**Nét dao chạy được**: hốc bị lỗ thủng, hốc sâu hơn, mặt vát cắt thành nhiều mảnh được vẽ lại thành **1 nét trọn** (trọn hình
tròn, trọn góc bo); nét vát bị lỗ cắt đứt được nối liền 1 vòng khi không vát nhầm cạnh khác. Hốc hở ở mép phôi được kéo
**vượt ra ngoài phôi 2 mm** để dao ăn hết mép. Phần vẽ thêm chỉ nằm ở chỗ đằng nào cũng bị cắt nên khối sau gia công không
đổi. Góc vẽ thêm lấy bán kính bo của chính hốc đó cho đều; hốc không có góc bo nào dùng được thì R1 cho **dao Ø2**, không đủ chỗ
mới xuống **Ø1.5** (R0.75), hết cách mới để nhọn.

Ở chỗ hốc giao với lỗ, file 3D thường lượn góc R0.5–R2: bản vẽ **đi thẳng qua lỗ**, bỏ góc lượn đó (để lại mỗi chỗ dưới 0.6 mm²
vật liệu). Nét vát quanh hốc đi trùng đúng nét hốc. **Hai lỗ thủng chồng góc lên nhau** (chỗ giáp gãy khúc) vẽ thành 2 nét riêng; nối
nhau bằng góc lượn đơn như tay cầm + cửa sổ thì vẫn là 1 nét. Lưỡi vật liệu mỏng giữa 2 ô bị lỗ cắt mất đầu thì giữ góc lượn, vẽ lại đầu
lưỡi như file 3D (không kéo dài thành mũi nhọn). Góc bo có thật trong file 3D luôn giữ nguyên bán kính.

Chỗ hốc mặt trước gặp hốc mặt sau **tự thủng** (vd `F2.2` + `B3` trên phôi 5) không vẽ vào `THR`: ô thủng bên cạnh vẫn là 1 ô vuông trọn.
Hốc còn thông sang cửa sổ qua khe hẹp thì nét hốc **thò qua khe vào hẳn trong cửa sổ**. Mở lại phần mềm sẽ nhắc "Thủng xuyên do mặt
trước… + mặt sau…" – đúng ý thiết kế thì bỏ qua.

Sau khi xuất, phần mềm báo mỗi layer có bao nhiêu góc / khe **có sẵn trong file 3D** mà dao Ø2 và Ø1.5 không vào hết (không tự sửa).

**Chữ khắc**: hốc nông (≤ 0.5) có nét mảnh hơn 1 mm và góc nhọn, cùng các chữ cùng hàng với nó. Layer `LASER` luôn khắc sâu
0.1 mm nên 3D dựng lại sẽ khác file gốc ở độ sâu chữ. Muốn sửa nội dung thì xoá viền chữ và gõ lại bằng MTEXT.

Mỗi biên dạng là 1 nét kín. Cung và đường tròn là cung/tròn thật, kể cả khi file 3D chia chúng thành nhiều đoạn
thẳng. Hốc lớn sát mép phôi vẫn là phay bên trong nét (không tự hiểu là phay viền ngoài).

**Không khôi phục được** (file 3D không lưu): tên layer gốc, nội dung chữ, kích thước, ghi chú, đường dao V. Mặt cong
3D và mặt nghiêng khác 45° bị bỏ qua, phần mềm báo số mặt đó sau khi xuất.

## Xuất bộ hình chiếu
Bấm **Hình chiếu**. Đang mở bản vẽ thì chọn lấy khối từ **bản vẽ đang mở** hay từ **file STEP**; chưa mở gì thì chọn file STEP.

1. Bấm mặt quay **lên** (hướng Z), rồi bấm mặt quay sang **phải** (hướng X). Bản vẽ đang mở đã đặt sẵn hướng như lúc gia công.
2. Bật / tắt từng hình; chọn **Chỉ nét thấy** hay **Cả nét khuất**. Khung xem trước đổi theo ngay.
3. Xem ổn rồi bấm **Xuất hình chiếu**, chọn chỗ lưu `..._hinhchieu.dxf`.

| | | |
|---|---|---|
| trục đo từ góc trên trái | **bên trên**: nhìn từ trên xuống | trục đo từ góc trên phải |
| **bên trái**: nhìn từ trái sang | **hình chiếu bằng** (luôn có) | **bên phải**: nhìn từ phải sang |
| trục đo từ góc dưới trái | **bên dưới**: nhìn từ dưới lên | trục đo từ góc dưới phải |

4 hình bên thẳng hàng với hình chiếu bằng và quay mặt trên của linh kiện về phía nó. Hình trục đo có Z đứng, luôn chỉ vẽ nét
thấy. Tỷ lệ 1:1. Mỗi hình là 1 block `XEM_…` để kéo đi cả hình; nét thấy ở layer `XEM_NET`, nét khuất ở `XEM_KHUAT` (nét đứt).
Chép các block này vào bản vẽ gia công thì phần mềm bỏ qua khi đọc. Bản vẽ có dao vát V thì hình chiếu có đủ phần vát V.

## Thiết kế 2D
Bấm **Thiết kế 2D** để vẽ, sửa và lưu bản vẽ DXF ngay trong phần mềm, không cần AutoCAD. Đang mở bản vẽ nào ở màn hình chính thì bản đó được mở luôn
để sửa. Mỗi bản vẽ là 1 tab, chép nét giữa các tab bằng `Ctrl+C` / `Ctrl+V`. File lưu ra là DXF thường, mở được bằng AutoCAD.

**Gõ lệnh**: gõ tên tắt rồi `Enter` hoặc `phím cách`, chữ tự vào dòng lệnh ở dưới. Đang bật Unikey vẫn nhận đúng lệnh. `Enter` khi rảnh lặp lại lệnh
vừa dùng, `Esc` huỷ. Chữ trong ngoặc vuông ở lời hỏi, vd `[R/M]`, là lựa chọn: gõ chữ đó rồi `Enter`.

| Nhóm | Lệnh tắt |
|---|---|
| Vẽ | `L` đường thẳng, `PL` đa tuyến (`A` chuyển sang cung, `L` về đường thẳng, `C` khép kín), `C` đường tròn (`D` nhập đường kính), `A` cung, `REC` chữ nhật, `POL` đa giác đều, `EL` ellipse, `DT` chữ 1 dòng, `T` chữ nhiều dòng |
| Sửa | `E` xoá, `M` move, `CO` copy, `RO` rotate, `MI` mirror, `SC` scale, `S` stretch, `O` offset, `TR` trim, `EX` extend, `F` bo góc (`R` bán kính, `M` bo nhiều góc), `CHA` chamfer (`D` khoảng vát, `M` nhiều góc), `AR` mảng hàng cột / tròn, `J` join, `X` explode, `MA` chép thuộc tính, `CH` chuyển sang layer khác |
| Đo | `DI` khoảng cách, `DAN` góc, `DRA` bán kính, `AREA` diện tích và chu vi |
| Khác | `LA` chọn layer đang vẽ (tên chưa có thì hỏi để tạo), `Z` phóng (`E` xem cả bản vẽ), `U` hoàn tác, `PU` dọn bản vẽ, `IN` in |

**Nhập điểm**: `x,y` là toạ độ, `@dx,dy` tính từ điểm trước, `@dài<góc` theo góc, hoặc rê chuột về hướng cần đi rồi gõ chiều dài. Dấu thập phân là
dấu chấm.

**Phím**: `F3` bật / tắt bắt điểm, `F8` vẽ thẳng góc, `Delete` xoá nét đang chọn, `Ctrl+A` chọn hết, `Ctrl+Z` / `Ctrl+Y` hoàn tác / làm lại, `Ctrl+N`
bản vẽ mới, `Ctrl+O` mở, `Ctrl+S` lưu, `Ctrl+Shift+S` lưu thành file khác, `Ctrl+W` đóng tab, `Ctrl+P` in.

**Chép từ AutoCAD sang**: chọn hình trong AutoCAD, `Ctrl+C`, sang đây bấm `Ctrl+V`. Tab đang trống thì thành luôn bản vẽ đó, đúng toạ độ cũ. Tab
đang có nét thì bấm điểm đặt, hoặc gõ `O` để giữ toạ độ. Layer, màu, kiểu nét, block, attribute, kích thước, hatch, liên kết STEP đều đi theo. Dán vào
bản vẽ đã có layer hay kiểu cùng tên thì theo thiết lập của bản vẽ đó, như AutoCAD; kích thước dán kiểu này không còn tự chạy theo nét gốc. Máy phải
cài AutoCAD (để đọc dữ liệu AutoCAD vừa chép).

**Dọn bản vẽ** (`PU`): liệt kê block, layer, kiểu nét, kiểu chữ, kiểu dim không nét nào dùng; Enter bỏ hết, `B` chỉ block, `L` chỉ layer, `K` thôi.

**In** (`IN`, `PLOT`, `INHL` hoặc `Ctrl+P`): mỗi khung trên layer `banvein` hoặc `khungin` là 1 tờ, kể cả khung nằm trong block. Tích các tờ cần in, xem
trước bên phải, chọn máy in hoặc **File PDF** (mọi tờ vào chung 1 file). Chọn sẵn vài khung rồi mới gõ lệnh thì chỉ các khung đó được tích. Không có khung
thì in cả bản vẽ hoặc bấm **Chọn vùng**. Layer đang tắt, layer không cho in và `Defpoints` không in.

**Chọn nét**: bấm từng nét; kéo khung trái → phải chỉ lấy nét nằm trọn, phải → trái thì chạm là lấy. Giữ `Shift` để bỏ bớt. Chọn rồi kéo ô vuông trên
nét để sửa tại chỗ. Lăn chuột để phóng, giữ con lăn để dịch.

**Bảng bên trái**: danh sách layer (bấm con mắt để bật / tắt, bấm ô màu để đổi màu, bấm đúp tên để vẽ trên layer đó), dưới là layer, màu và số đo của nét
đang chọn, sửa số thì nét đổi theo. Đặt tên layer theo mục "Quy ước tên layer" thì bản vẽ dựng 3D được ngay. Layer tắt **vẫn được dựng 3D**.

**Lưu an toàn**
- Lần đầu lưu đè lên 1 file, bản cũ được giữ thành `<tên>.dxf.bak`. File đời trước R2007 khi lưu sẽ lên đời R2010.
- Đang vẽ thì 5 phút tự ghi 1 bản dự phòng; phần mềm bị tắt đột ngột thì lần mở sau hỏi khôi phục.
- File bị chương trình khác sửa thì có thanh báo để nạp lại; lưu đè thì hỏi trước.
- Lưu xong, màn hình chính hiện **Cập nhật bản vẽ** nếu đang mở cùng file: bấm vào để dựng lại 3D theo bản vừa sửa.

Chưa làm được: đọc / ghi DWG, layout, xref, vẽ kích thước và hatch (có sẵn trong file thì vẫn giữ nguyên).

## Thiết kế 3D
Bấm **Thiết kế 3D** để mở cửa sổ dựng khối kiểu SolidWorks: cây lệnh bên trái, 1 khung 3D, chuột giữa xoay / Ctrl + chuột giữa dịch /
con lăn phóng như các khung 3D khác.

**Chuột và phím**
- **Giữ chuột phải rồi kéo**: hiện vòng lệnh, đưa con trỏ tới hướng nào thì chạy lệnh hướng đó (vẩy nhanh cũng được; về tâm rồi thả thì thôi).
  Khi vẽ sketch: trên Smart Dimension, phải Circle, dưới Rectangle, trái Line. Đổi lệnh, chọn 4 / 8 hướng: chuột phải → **Tuỳ chỉnh vòng chuột phải**.
- **Bấm vào mặt / cạnh / mặt gốc**: hiện thanh nút ngay tại chỗ: **Sửa Sketch…** (sketch nằm trên mặt đó), sửa bước tạo ra mặt, **Vẽ sketch mới**,
  Extrude Cut, Hole, Fillet, Nhìn thẳng… Bấm đúp vào mặt = sửa bước tạo ra nó, bấm đúp nét sketch = sửa sketch. Chuột phải (không kéo) = menu đầy đủ.
- `S` bảng lệnh tại con trỏ, `phím cách` bảng hướng nhìn, `Enter` lặp lệnh vừa dùng, `F` vừa khít, `Z` / `Shift+Z` thu / phóng, `Ctrl+1`…`Ctrl+7`
  hướng nhìn, `Ctrl+8` nhìn thẳng (bấm lần nữa: mặt sau), `Ctrl+Shift+Z` hướng nhìn trước, `F2` đổi tên, `Ctrl+Z` / `Ctrl+Y` hoàn tác.
- Khi vẽ: `L` Line, `R` chữ nhật, `C` tròn, `A` cung, `P` Polygon, `D` Smart Dimension, `T` Trim, `E` Extend, `O` Offset, `M` Move.

**Các bước**
1. Bấm **Sketch** rồi chọn 1 mặt gốc (Top / Front / Right) hoặc 1 mặt phẳng của khối. Có thể bấm thẳng **Extrude**…, phần mềm tự hỏi mặt vẽ.
2. Dán hình từ AutoCAD (xem dưới), hoặc vẽ: Line, Centerline, 3 kiểu chữ nhật, tròn, cung, Slot, Polygon; sửa bằng Trim (giữ chuột quét qua), Extend,
   Fillet, Chamfer, Offset, Mirror, Pattern, Move / Copy / Rotate / Scale; **Convert Entities** lấy cạnh của khối thành nét. Đang vẽ mà gõ số thì hiện ô
   nhập cạnh con trỏ (Tab sang ô kế, Enter đặt điểm).
3. **Smart Dimension**: bấm 1 nét hoặc 2 thứ, bấm chỗ đặt, nhập số thì hình đổi theo. Bấm đúp vào số để sửa, kéo để dời, Delete để xoá. Quan hệ (ngang,
   dọc, trùng điểm, tiếp tuyến…) tự sinh khi vẽ, giữ Ctrl thì không; thêm bằng **Add Relation**, xoá bằng cách bấm ô xanh rồi Delete. Nét xanh dương: chưa
   đủ kích thước; đen (nền tối: trắng): đủ; đỏ: mâu thuẫn. Nét dán từ AutoCAD giữ nguyên vị trí, chỉ các đường tròn đồng tâm được gắn với nhau.
4. **Extrude / Extrude Cut** (Blind, Mid Plane, Up To Surface, Through All, Hướng 2; kéo mũi tên trên hình để đổi chiều sâu), **Revolve / Revolve Cut**
   (trục là đường tâm của sketch, 1 đường thẳng bấm trên hình, hoặc trục ngang / dọc qua gốc). Vòng kín nằm trong vòng khác là lỗ; bấm vào vùng để chọn / bỏ.
5. **Hole Wizard**: lỗ thẳng, xỏ vít, khoan mồi ren, Counterbore, Countersink cỡ M2–M12. Bấm lên mặt để đặt nhiều lỗ, sửa X / Y trong bảng, hoặc lấy tâm mọi
   đường tròn của 1 sketch. Cỡ lỗ điền sẵn sửa được; hãy so với tiêu chuẩn của xưởng trước khi gia công. Lỗ ren chỉ là lỗ khoan mồi, không vẽ ren.
6. **Fillet / Chamfer** (bấm cạnh, hoặc bấm mặt để lấy mọi cạnh), **Linear / Circular Pattern**, **Mirror**, **Shell**, **Draft**, **Reference Plane** (cách
   mặt, nghiêng quanh cạnh, giữa 2 mặt).
7. Thẻ **Evaluate**: đo mặt, Mass Properties theo vật liệu, mặt cắt X / Y / Z. Kiểu hiển thị và ẩn / hiện ở thanh nhỏ giữa mép trên khung 3D.

Ở cây lệnh: nhấp đúp để sửa, kéo để đổi thứ tự, kéo vạch xanh để lùi về bước trước, chuột phải để tạm tắt, đổi tên, xoá. Đổi kích thước thì sketch, lỗ, cạnh
bo / vát nằm trên khối dời theo. Bước không dựng được hiện màu đỏ kèm lý do, khối giữ như trước bước đó; mất cạnh đã chọn thì sửa bước bo / vát và chọn lại.
Bản chưa lưu được ghi phòng hờ vài giây 1 lần; phần mềm bị tắt đột ngột thì lần mở sau hỏi khôi phục.

**Lấy sketch từ AutoCAD**
- Trong AutoCAD đặt UCS như ý, chọn hình, `Ctrl+C`; sang cửa sổ này bấm `Ctrl+V`. **Gốc UCS thành gốc sketch, trục X / Y của UCS thành trục
  ngang / dọc**, nên không phải đặt lại vị trí. Tính theo UCS lúc bấm `Ctrl+C`; chép xong đổi UCS, sang bản vẽ khác hay đóng AutoCAD đều không ảnh hưởng.
- Máy phải có cài AutoCAD. Phần mềm mở sẵn 1 AutoCAD chạy ngầm (không hiện cửa sổ) khi mở Thiết kế 3D nên dán gần như tức thì; chỉ khi dán
  ngay lúc cửa sổ vừa mở mới phải chờ khoảng 2 giây.
- **Nhập DXF / DWG** hoặc kéo thả file: vị trí theo UCS đang dùng lúc lưu file.
- Lấy đường thẳng, cung, tròn, elip, đa tuyến, spline, kể cả trong block. Nét kiểu CENTER thành nét phụ (đường tâm). Chữ, kích thước, hatch
  không lấy. Chỗ nét hở hoặc chia nhánh hiện chấm đỏ.

**Lưu / xuất**: `.jpart` để mở lại sửa tiếp. **Xuất STEP**. **Xuất block 2D** ghi `<tên>_khoi.dxf` và `<tên>.step`: chép block vào khung
`lapghep` thì phần mềm dựng lại đúng khối đó từ file STEP (như mục "Nhập linh kiện 3D"), nên giữ file STEP.

## Lắp ghép các linh kiện (khung `lapghep`)
Gộp thêm vào cùng file DXF một **khung chữ nhật** vẽ trên layer `lapghep` (không phân biệt hoa/thường, dấu). Cũng được nếu đặt cả khung thành **1 block tên `lapghep`** (nét bên trong layer nào cũng được). Trong
khung đặt các **block**, mỗi block là 1 linh kiện (nội dung block = bản vẽ linh kiện, có layer `PHOI <dày>` và
các layer gia công như bình thường). Úp/ngửa linh kiện thì bạn chỉnh ngay trong nội dung block. Vị trí XY và góc xoay lấy
từ chỗ block được đặt trong khung (không cần quy ước điểm gốc). Phần trong khung không bị đếm là linh kiện riêng khi xuất hàng loạt.

**Tên block**: `MãBảnVẽ_Z<ChiềuCao>`, vd `KTD002122_Z0`, `KTD002123_Z-10` (dùng dấu chấm cho số thập phân; mã có dấu `_`
vẫn được). Hai dạng đặc biệt:

| Tên | Ý nghĩa |
|---|---|
| `A01_BASE` | tấm nền, đáy ở z = 0, không ghi chiều cao |
| `P1_CHOT_5` | linh kiện dạng trục thẳng đứng, `PHOI <dài>` là chiều dài, 5 = chiều cao đầu chốt |

- **Chiều cao**: mặt trên của block so với mặt trên của jig (tấm `BASE`, điểm cao nhất mặt trước, hốc đã phay không
  tính). `0` = ngang mặt, số dương = nhô lên, số âm = chìm xuống. Linh kiện nằm trên mặt tấm nền thì ghi số bằng
  chiều dày của nó.
- **Khi tách (mô phỏng), không phải ghi gì thêm**: hướng lên / xuống tự xác định (rút theo phía không vướng tấm nền);
  nấc theo **thứ tự xếp chồng** chứ không theo khoảng cách: chi tiết che lên nhau (nhìn từ trên) thì cái ở ngoài đi xa
  hơn 1 nấc, nằm cạnh nhau thì cùng nấc; chốt rút lên trên cùng. Thêm 1 tấm vào giữa thì các nấc ngoài tự đẩy ra.
  Hướng chưa đúng ý: **chuột phải** vào dòng trong bảng lắp ghép → `Hướng tách` (được nhớ theo bản vẽ).
- **Đổi thứ tự phân rã**: bấm linh kiện trên hình 3D rồi bấm **▲ / ▼** ở ô nút cạnh chuột (hoặc chuột phải vào dòng
  trong bảng → `Phân rã lên / xuống 1 nấc`). Mỗi lần bấm, linh kiện đổi chỗ với cái kế bên trên cùng trục rút; đã sát
  tấm nền thì chuyển sang phía bên kia. Vd vít đang nằm giữa thanh đỡ và đệm: bấm ▼ thì vít ra dưới đệm. Thứ tự nhớ
  theo **cặp mã linh kiện**, nên mọi chỗ khác có đúng cặp đó đổi theo cùng lúc. Chuột phải trong bảng đổi cho mọi
  cái của dòng. Nút **Tự động** trả về thứ tự tự tính; chuột phải có mục trả cả bộ về tự động. Chốt cũng đổi được.
  PDF lắp ráp theo đúng thứ tự này; lưu cùng `.lapghep.json`, không sửa bản vẽ.
- Phần mềm cảnh báo chi tiết **lơ lửng** (không chạm chi tiết nào), thường là do gõ sai số chiều cao.
- Tên cũ `Mã_Tren1_5`, `Mã_Duoi1_-10`, `A07_Tren1_-0.5` vẫn đọc được, số sau `Tren` / `Duoi` không còn dùng.
- **Tên phụ được nhớ theo linh kiện**: đã gõ tên ở cột **Tên thay thế** thì lần sau gặp block cùng tên (chiều cao,
  bản vẽ nào cũng được) tự điền lại; xoá tên thì cũng nhớ là đã xoá. Lưu ở `~/.jig2d3d/ten_phu.json`; tên gõ từ
  trước được học khi mở lại bản vẽ đó.
- **Chiều cao của chính linh kiện** (không bắt buộc): có thể ghi thêm đuôi `_H<cao>` ở cuối, vd `lktc_bochotep_Z21_H48`.
  Số sau `H` chỉ để ghi chú (hiện kèm trong tên ở bảng BOM), **không đổi vị trí lắp**; chiều cao dựng 3D vẫn lấy từ layer `PHOI`.
- Block chỉ khác chiều cao (`GA_Z2`, `GA_Z5`) là **cùng 1 linh kiện**: gộp 1 dòng trong bảng lắp ghép và bảng BOM.

Ví dụ: base dày 10; `T1_Z5` dày 5 nằm ở z 10→15; `T2_Z0` dày 5 nằm ở 5→10 (mặt trên ngang mặt jig);
`D1_Z-10` dày 4 nằm ở -4→0 (dưới đáy tấm nền).

Block chèn nhiều lần (vd 4 chốt) chỉ dựng 1 lần. Phần mềm báo: thiếu/thừa `BASE`, tên block sai quy tắc (tạm đặt nằm trên mặt tấm nền), block không có viền phôi, đối tượng không phải block trong khung, và các cặp chi tiết **chạm nhau** (thể tích chồng
> 2 mm³; chốt qua lỗ thông `THR` thì không tính).

Ngoài ra phần mềm tự bắt các lỗi hay sót khi vẽ lắp (đối chiếu danh sách kiểm tra của lệnh `CL` trong AutoCAD):
- **block vắt ngang mép khung `lapghep`**: tâm block nằm ngoài khung thì *lỗi* (block đó KHÔNG được tính vào bộ – dễ sót
  linh kiện); tâm trong khung nhưng thân lòi ra ngoài thì *cảnh báo* (khung quá nhỏ);
- **block chèn trùng** cùng một chỗ (chép đè nhầm): *lỗi*, vì BOM sẽ đếm thừa số lượng;
- **linh kiện mã `KTD…` chưa ghi thuộc tính `Vật-liệu`** trong CAD (lệnh ABH): *cảnh báo*, liệt kê tên block;

### Nhiều bộ lắp ráp trong 1 bản vẽ

Vẽ nhiều khung `lapghep` (không chồng lên nhau) thì **mỗi khung là 1 bộ riêng**, mỗi bộ cần 1 tấm `BASE` của nó. Ghi chữ ngay **dưới khung** để đặt tên bộ (không ghi thì `Bo1`, `Bo2`… theo thứ tự trên → dưới, trái → phải).

- Mở file là hiện ngay danh sách bộ: tích các bộ muốn mở, hoặc **bấm đúp** 1 bộ để chỉ mở bộ đó; **Huỷ** thì về màn hình đầu.
- Cửa sổ xem trước có ô **Bộ lắp ráp** để chuyển bộ. STEP lắp ráp và PDF xuất cho bộ đang xem, tên file kèm tên bộ; xuất STEP xong cửa sổ mở lại để làm bộ tiếp theo.
- Vật liệu, màu, số bộ, bảng phụ nhớ riêng trong `<tên DXF>.<tên bộ>.lapghep.json` (đổi tên bộ thì thiết lập của bộ đó trở về mặc định).
- Có khung `xuatbanve` thì chỉ lấy các khung `lapghep` nằm hẳn trong nó.

### Gom cụm thành block

Trong khung `lapghep` có thể gom nhiều linh kiện thành 1 block cụm, cụm lại nằm trong cụm lớn hơn. Phần mềm tự mở ra lấy từng linh kiện, không sửa bản vẽ, không cần explode. Tên block cụm đặt tuỳ ý (đừng ghi vị trí lắp); vị trí lắp vẫn ghi ở tên từng block linh kiện. Block hình chiếu `HC_…` cũng gom cụm được.

- Block tự vẽ viền phôi (`PHOI`) luôn là 1 linh kiện, không bị mở.

### Ghép bộ phụ vào bộ chính

Hai bộ có 2 tấm `BASE` khác nhau lắp chung: gom **mỗi bộ thành 1 block to**, đặt cả hai trong **cùng 1 khung** `lapghep`, đúng vị trí X, Y và góc xoay thật.

- **Bộ chính**: tên block to không ghi chiều cao, vd `BOCHINH` (để rời, không gom cũng được).
- **Bộ phụ**: tên block to có đuôi `_Z<cao>`, vd `BOPHU_Z25`. Số này là **mặt trên BASE bộ phụ so với mặt trên BASE bộ chính** (mm): dương là cao hơn, âm là thấp hơn, 0 là ngang nhau.
- Trong mỗi bộ, chiều cao linh kiện vẫn đo theo tấm `BASE` của chính nó: đổi chiều cao cả bộ phụ chỉ cần sửa tên block to.
- **Chỉnh ngay trên phần mềm**: cửa sổ xem trước có hàng **Chiều cao bộ phụ** (chỉ hiện khi bộ có bộ phụ): chọn bộ phụ (hoặc bấm 1 linh kiện của nó trên hình 3D), gõ số mới, cả bộ phụ dời theo và phần mềm kiểm lại chạm nhau. Cách đo như số `_Z`. Bản vẽ DXF không bị sửa; số này lưu cạnh bản vẽ (`.lapghep.json`), dùng cho cả PDF, STEP, hình chiếu đứng và **thắng** tên block, hình chiếu đứng. Nút **Theo bản vẽ** trả về số trong bản vẽ. Sau đó sửa chiều cao bộ phụ trong CAD thì phần mềm bỏ số chỉnh tay, theo bản vẽ và báo *cảnh báo*.
- Ghép được nhiều bộ phụ; bộ phụ nằm lồng trong block của bộ phụ khác thì đo theo BASE của bộ chứa nó.
- **Mỗi hạng mục 1 BOM riêng**: ô **Bộ lắp ráp** ở cửa sổ xem trước có từng hạng mục (tên lấy mã `KTDxxxxxx` trong tên block to) rồi tới **Tổng thể**. Mỗi hạng mục có hình 3D, BOM, số bộ sản xuất, ngày giao, QR, PDF, Excel, STEP riêng, lưu ở `<tên DXF>.<hạng mục>.lapghep.json`. Block to chèn nhiều lần (vd 2 cụm ép giống nhau) vẫn là 1 hạng mục, **BOM tính cho 1 cụm**.
- **Tổng thể** chỉ để kiểm tra vị trí tương đối, chạm nhau và chỉnh **Chiều cao bộ phụ**: không có BOM, số bộ, ngày giao; vật liệu, tên, màu hiện theo từng hạng mục (sửa ở hạng mục). PDF của nó là **bản vẽ lắp tổng thể** khổ A4 ngang: hình to hết trang kèm chú thích, không có bảng. STEP gồm mọi cụm.
- Trong bộ tổng thể, khi tách (nổ), bộ phụ cao hơn đi lên phía ngoài bộ chính, thấp hơn thì đi xuống.
- **File STEP** mở bằng SolidWorks: mỗi block to là 1 **cụm lắp ráp con** (subassembly) mang tên block to, bên trong là từng linh kiện của nó. Block to chèn nhiều lần giống nhau thì dùng chung 1 cụm con. Linh kiện để rời trong khung nằm thẳng ở bộ ngoài cùng; block cụm nhỏ nằm trong block to không tách thành cụm riêng. Khung chỉ có 1 block to thì block đó chính là bộ lắp ráp, không thêm tầng.
- Tên block to nào cũng ghi chiều cao thì bộ ghi `_Z0` là bộ chính; không có `_Z0` thì báo *lỗi*.
- Có hình chiếu đứng `HC_…` thì hình chiếu thắng tên block, mọi block đo theo BASE của bộ chính.

### Chỉnh chiều cao bằng hình chiếu đứng
Khoảng cách trong tên block chỉ là **chiều cao sơ bộ**. Muốn chỉnh bằng mắt:

1. Trong cửa sổ xem trước bấm **Xuất hình chiếu đứng** → file DXF, mỗi linh kiện 1 block `HC_<tên block>~…` đang nằm
   đúng chiều cao hiện tại (nhìn từ phía trước, cùng toạ độ X với mặt bằng).
2. Trong CAD chép các block đó vào bản vẽ gốc (**ngoài** khung `lapghep`), kéo linh kiện lên / xuống.
3. Mở lại bản vẽ gốc.

- Chiều cao trên hình chiếu **luôn thắng** tên block. Đo tương đối so với block của tấm **BASE** trong hình chiếu.
- Vị trí XY và góc xoay **luôn theo bản vẽ gốc**: block hình chiếu dời ngang thế nào cũng không sao.
- Nút **Hình chiếu để xem** (cạnh **Xuất hình chiếu đứng**) là loại khác, **không ràng buộc chiều cao**: xuất DXF hình chiếu đứng trước / sau, hình chiếu cạnh trái / phải, hoặc cả 4 hình trong 1 file. Mỗi linh kiện đang hiện là 1 block `XEM_TRUOC_…` / `XEM_SAU_…` / `XEM_TRAI_…` / `XEM_PHAI_…`; chép vào bản vẽ hay kéo đi đâu phần mềm cũng bỏ qua. Mỗi block vẽ đủ nét của linh kiện đó, không cắt phần bị linh kiện khác che.
- Nội dung block hình chiếu do phần mềm sinh ra, sửa trong CAD không có tác dụng; linh kiện đổi hình thì xuất lại
  (tên block đổi theo nên CAD không dùng lại hình cũ) và xoá block cũ.
- Tên block **không** có tiền tố `HC_` là block gốc (mặt bằng) như trước.
- Linh kiện không có trong hình chiếu thì theo tên block. Phần mềm cảnh báo: thiếu BASE, 2 block cùng linh kiện khác
  độ cao, hình chiếu đã cũ. Chiều dày vẫn theo `PHOI`.
- Các linh kiện cùng tên che khít nhau trên hình đứng được gộp 1 block (kéo là đi cùng).

Mở file có khung `lapghep` → phần mềm hỏi có xuất hàng loạt không. Cửa sổ xem trước hiện **bộ lắp ghép cỡ lớn** (xoay,
phóng bằng chuột) với:

- thanh **mức tách** (nổ) theo trục Z: nấc N đi xa đúng N lần nấc 1 (xem ở trên); chốt rút lên trên cùng. Mỗi lần mở luôn ở **0% (chưa phân tách)**;
- ô **Nét cạnh** và **Khung dây (nhìn xuyên)**;
- 3 nút **X / Y / Z** cạnh **Phối cảnh**: xem **mặt cắt** của bộ lắp ghép. Bấm 1 nút là cắt giữa bộ, nửa phía người xem được bỏ đi, chỗ bị cắt tô kín theo màu từng linh kiện; trên hình hiện **mũi tên đỏ 2 đầu**: bấm giữ rồi kéo về hướng nào thì mặt cắt chạy về hướng đó (đang nhìn thẳng vào mặt cắt thì kéo **lên** = ra xa, **xuống** = lại gần). Hàng **Mặt cắt** để gõ đúng số mm (tính từ mép trái / mép trước / đáy bộ), **Đảo chiều** để giữ nửa bên kia. Bấm lại nút đó để tắt, bấm nút khác để đổi trục. Chỉ để xem: PDF, STEP, BOM không bị cắt;
- nút **Đo mặt** (có cả ở cửa sổ phóng to từng linh kiện và khung 3D chính): bấm mặt thứ nhất rồi mặt thứ hai, 2 mặt được tô màu, số đo hiện trên hình và ở dòng chữ cạnh hình. Hai mặt phẳng song song: khoảng cách vuông góc (bấm chỗ nào trên mặt cũng ra 1 số). Bấm vào thành lỗ / góc bo: đo từ **tâm** (tâm lỗ tới mặt, tâm tới tâm), kèm đường kính và khe hở nhỏ nhất. Hai mặt nghiêng nhau: góc và chỗ gần nhất. Mặt côn / cong khác: chỗ gần nhất. Bấm tiếp mặt khác để đo lại, **Esc** bỏ mặt đang chọn. Bộ lắp ghép đang tách xa thì số đo vẫn tính theo vị trí **lắp khít**;
- bảng linh kiện có ô tích ở cột tên: bỏ tích thì linh kiện (cả nhóm giống nhau) ẩn khỏi hình 3D, khối lượng và kích thước tổng, và không vào PDF / STEP lắp ráp
- **bấm 1 linh kiện trên hình 3D**: linh kiện đổi màu vàng, dòng của nó trong bảng bên phải sáng lên (tự cuộn tới), cạnh chuột hiện nút **Ẩn** (chỉ cái vừa bấm) và **Ẩn cả N cái giống nhau** (cả dòng). Bấm ra ngoài hoặc **Esc** thì bỏ chọn. Ẩn ở đây giống bỏ tích trong bảng: không vào PDF, Excel, STEP lắp ráp; dòng chỉ ẩn bớt vài cái thì ô tích ở trạng thái nửa chừng, cột **SL** đếm số cái còn hiện. Đang bật **Đo mặt** thì bấm là chọn mặt để đo
- nút **Hiện tất cả** ở đầu bảng linh kiện: hiện lại mọi linh kiện đã ẩn, trên nút ghi số cái đang ẩn
- cạnh đó có 3 nút: **Ẩn tiêu chuẩn** (ẩn / hiện mọi linh kiện `lktc_`), **Ẩn tất cả** (rồi tích lại trong bảng những cái cần xem), **Ẩn va chạm** (tắt / bật vùng đỏ trên hình 3D và các dòng báo chạm nhau; nút ghi số báo lỗi đang ẩn). Linh kiện ẩn không vào PDF, Excel, STEP; ẩn va chạm chỉ là cách xem, mở lại bản vẽ thì hiện đủ
- **hình trong PDF là bản vẽ nét**: chỉ có nét thấy, không tô màu; đường bao từng linh kiện đậm (0,3 mm), cạnh bên trong mảnh (0,2 mm), độ nét 600 dpi. Hình dùng hết bề ngang trang; chú thích nằm ở **cả 2 lề**, vào chỗ trống quanh hình, **linh kiện ở nửa nào của hình thì chú thích kéo ra lề đó**, hạn chế đường dẫn gạch ngang qua hình (cần thì hình thu nhỏ lại chút cho đủ chỗ); lề nào đông quá thì nhường bớt cái gần giữa sang lề kia. Trong 1 lề, cố **gom theo khu** (gia công / tiêu chuẩn / bảng phụ), chỉ xen kẽ khi nhờ vậy đường dẫn khỏi gạch qua hình. Trong khu **không theo thứ tự BOM** mà xếp theo vị trí linh kiện trên hình để mũi tên không cắt nhau, không sát nhau, không chạy qua chữ; nhóm giống nhau thì chỉ vào cái dễ chỉ nhất. Đường dẫn có viền trắng nên tách hẳn khỏi nét của hình
- **góc xoay bộ jig trên PDF**: bấm **Xuất PDF** hiện hộp xem trước nguyên trang. Mặc định **tự chọn góc cho hình to nhất**; hoặc kéo 3 thanh **Xoay** / **Nhìn từ trên xuống** / **Nghiêng hình** (180° = lật ngược), hoặc **Lấy góc đang xem trên hình 3D** (đúng y góc trên màn hình, kể cả khi đang lật úp bộ jig). Góc đã chọn nhớ theo bản vẽ (`.lapghep.json`). Nút **Lưu góc nhìn**: nhớ góc đang chỉnh để dùng luôn cho các lần xuất sau, cả hạng mục / bản vẽ khác chưa chọn góc riêng (đang tích tự chọn góc mà bấm lưu thì trở lại tự chọn)
- **tắt tạm chú thích trên PDF**: ở hộp xem trước, **bấm vào chữ chú thích trên hình** (rê chuột tới thì chữ sáng đỏ) hoặc bỏ tích trong danh sách **Chú thích trên hình**: mất cả chữ lẫn mũi tên, các chú thích khác giữ nguyên chỗ, bảng BOM không đổi. Bấm nhầm thì **Hoàn tác** (Ctrl+Z, lùi được nhiều bước) hoặc **Hiện tất cả**. Chỉ áp dụng cho lần xuất đó, lần sau mở lại hiện đủ
- **bật / tắt bảng BOM trên PDF**: ô **In bảng BOM** ở hộp xem trước. Tắt thì trang quay ngang cho hình to nhất, tiêu đề, ngày và nội dung QR vẫn in. Chỉ áp dụng cho lần xuất đó, lần sau mở lại có bảng
- **ghi thêm chữ vào PDF**: ở hộp xem trước bấm **Thêm chữ…**, gõ nội dung (nhiều dòng được) và chiều cao chữ khi in (mm), rồi **kéo chữ trên hình** tới chỗ cần. Bấm đúp hoặc **Sửa chữ…** để sửa, **Xoá chữ** (phím Delete) để xoá, **Hoàn tác** dùng chung với chú thích. Bấm **Xuất PDF** thì chữ được nhớ theo bản vẽ (`.lapghep.json`, khoá `_pdf_notes`), bấm **Huỷ** thì bỏ
- linh kiện giống nhau (cùng mã, kích thước, vật liệu) chỉ chú thích 1 lần trên hình, ghi kèm số lượng `(×N)`; bảng linh kiện bên cạnh hình 3D cũng gộp thành 1 dòng có cột **SL** (đổi vật liệu áp cho cả nhóm)
- nút **Xuất PDF** (góc phải bên dưới, cạnh **Xuất hình chiếu đứng** và **Xuất STEP**): bản vẽ lắp ráp **đúng 1 trang A4 dọc**, hình trục đo tách đúng mức đang chọn, mỗi chốt có nét đứt mờ dọc trục nối về đúng chỗ lắp, lỗ ren và chỗ bắt ốc cũng được nối bằng nét đứt (2 linh kiện lắp sát nhau có tâm lỗ tròn trùng nhau, hoặc ốc / đệm tròn nằm đúng tâm lỗ; lỗ Ø ≤ 16 mm; phần bị che không vẽ), mũi tên chỉ vào từng linh
  kiện kèm **tên thay thế**; chưa đặt tên thì ghi **mã bản vẽ** (tên block bỏ phần đuôi vị trí/khoảng cách). Tiêu đề **BẢN VẼ LẮP GHÉP
  VÀ BOM HẠNG MỤC KTDxxxxxx** (mã ghi ở ô **Mã hạng mục trên PDF**, để trống thì lấy số KTD có nhiều mã bản vẽ nhất trong bộ); dòng dưới ghi kích thước tổng, 2 vật liệu
  chiếm khối lượng nhiều nhất (vật liệu thứ 2 = 100% trừ vật liệu đầu) và khối lượng cả bộ (kg). **Bảng thông số**
  gồm mã bản vẽ, tên, dài × rộng × cao theo mm, vật liệu, số lượng, trọng lượng. Linh kiện giống
  nhau gộp 1 dòng. Hình nằm trên, các bảng nằm dưới; chữ cao **3,5 mm** khi in, chữ dài xuống dòng chứ không bị
  cắt. Nhiều linh kiện thì phần mềm thu nhỏ dần chữ (và bảng) để vẫn vừa 1 trang – bộ càng nhiều linh kiện chữ
  càng nhỏ. PDF in **đen trắng, chỉ có nét**; tích ô **PDF có màu** ở **Cài đặt → Hiển thị / PDF** thì tô màu linh kiện như trên hình 3D –
  lựa chọn này được nhớ, áp dụng cho mọi PDF. Ô **Mở PDF sau khi xuất** (cùng chỗ, mặc định bật) tự mở file vừa tạo. **Xuất STEP** chỉ ra file STEP,
  không tự xuất kèm PDF;
- **Mã hạng mục trên PDF** (tab Lắp ghép, cạnh số bộ jig): chọn mã KTD có trong bộ hoặc gõ mã bất kỳ để in ở tiêu đề
  PDF – dùng khi linh kiện của hạng mục khác nhiều mã hơn làm mã tự lấy bị sai. Để trống (bấm ✕ trong ô) thì tự lấy như
  trên, mã đang được lấy hiện chữ mờ trong ô. Nhớ trong `<tên DXF>.lapghep.json`, bản vẽ nhiều bộ thì mỗi bộ ghi riêng.
  Mã hạng mục trong khung bản vẽ từng linh kiện không đổi theo ô này;
- **Thông tin đơn hàng** (tab Lắp ghép): tích **Ngày khách đặt đơn** / **Ngày giao hàng** rồi chọn ngày
  (dd/mm/yyyy, có lịch). Ngày đã điền được in ở đầu bản vẽ PDF và nhớ trong `<tên DXF>.lapghep.json`; ngày giao
  sớm hơn ngày đặt thì có cảnh báo;
- **Nội dung QR** (tab Lắp ghép, cạnh ngày giao hàng): gõ nội dung khắc QR, in ngay trên bảng BOM của PDF, không cần ghi
  trong CAD. Để trống (bấm ✕) thì lấy thuộc tính `QR` của block trong CAD, đang lấy chữ nào hiện mờ trong ô; cả 2 chỗ
  đều không có thì ô ghi "Chưa có – gõ vào đây". Gõ khác với CAD thì **chữ gõ thắng** và có cảnh báo. Nhớ trong
  `<tên DXF>.lapghep.json` (khoá `_qr`), bản vẽ nhiều bộ thì mỗi bộ ghi riêng;
- tab **Lắp ghép**: bảng tên thay thế, số lượng, **vật liệu**, khối lượng. Bảng không đổi vị trí lắp: chỉnh chiều
  cao bằng hình chiếu đứng (mục trên) hoặc tên block (tên không ghi vị trí thì tạm đặt lên trên tấm nền). Bấm vào dòng
  lỗi **chạm nhau** để thu về 0%, bật nhìn xuyên và tô đỏ đúng vùng giao cắt trên 3D. Vật liệu, màu, tên thay thế lưu ở
  file `<tên DXF>.lapghep.json` cạnh bản vẽ;
- tab **Linh kiện**: thẻ nhỏ gồm hình và tên từng linh kiện, **bấm vào để phóng to** (xoay 3D, đổi tên file, vật liệu,
  xem lỗi). Tên lấy theo chữ ghi dưới bản vẽ; không có chữ thì lấy tên block; không phải block thì `ngày_số`.

Bấm
**Xuất STEP** sẽ ra file `<tên file DXF>_lapghep.step`: mỗi linh kiện là 1 chi tiết riêng có tên, đúng vị trí (dùng cung
tròn thật, không có phần vát V).

## Khung bản vẽ tự động (in bản vẽ linh kiện)
> Các nút của phần này (**Cài đặt khung…, Xuất khung bản vẽ, Xem trước bản vẽ in**) và cột **In** đã được bỏ khỏi cửa sổ xem trước cho gọn; mã xử lý vẫn còn.

Trong cửa sổ xem trước bộ lắp ghép:
1. **Cài đặt khung…**: chọn DXF khung mẫu của công ty (nét kín layer `khungin` = cửa sổ in; chữ giữ chỗ
   `mã bản vẽ`, `mã hạng mục`, `vật liệu`, `phương pháp xử lý`, `số lượng`, `ngày tháng` được thay bằng giá trị),
   cỡ chữ kích thước (tỉ lệ bề rộng khung, 1/100–1/50), cỡ chữ danh sách layer (tỉ lệ chiều cao khung), khoảng
   cách khung, bật/tắt tự xuất lại PDF.
2. Cột **In** của bảng linh kiện (chỉ linh kiện có mã `KTDxxxxxx-xx` trong tên block mới tích được; lưu cùng `.lapghep.json`).
3. **Xuất khung bản vẽ**: mỗi dòng BOM (linh kiện giống nhau gộp 1 dòng) 1 khung, xếp 1 hàng theo 2 số cuối của mã
   (-01, -02…), thẳng hàng theo đáy khung, cách nhau đủ để không đè. Mã bản vẽ = `KTDxxxxxx-xx`, mã hạng mục =
   `KTDxxxxxx`, số lượng = cột SL tổng, vật liệu và xử lý bề mặt theo vật liệu trong BOM (Cài đặt → Vật liệu →
   cột Xử lý bề mặt, hiển thị `vật liệu / xử lý bề mặt`), ngày = ngày xuất. Hình 2D giữ tỉ lệ 1:1, chỉ scale khung
   theo các mức cách nhau 4% (0.25×–32×): chọn mức nhỏ nhất để bản vẽ chiếm không quá "Tỉ lệ bản vẽ so với khung" (mặc định 70%) của vùng vẽ; chênh nhau ít thì dùng chung 1 mức. Linh kiện dài (dài ≥ 2,5 × rộng) thì danh sách layer xếp cột phía trên hình chiếu đứng, chữ to hơn (đổi được trong Cài đặt khung). Mỗi dòng của danh sách layer là 1 chữ nằm trên chính layer đó (cùng màu; layer khắc laser thì để layer `0`). Giá trị điền chính giữa ô, số lượng ghi kèm `pcs`. Trong khung: hình chiếu chính,
   hình chiếu đứng phía trên (nét đứt cho hốc / lỗ), kích thước dài (dưới) và rộng (phải), chiều dày, danh sách layer
   bên trái, căn lề trái (PHOI, phay trước, vát trước, phay sau, vát sau, còn lại; bỏ `98`, `centerline`, `center`, `DIM`, `0`).
   Chép nội dung file xuất về DXF gốc rồi sửa tiếp ở đó.
4. **Xem trước bản vẽ in**: xuất PDF cho từng khung trong **DXF gốc** đã có bản vẽ linh kiện bên trong (khung trống bị
   bỏ qua), vào thư mục `<tên DXF>_banve_pdf`; có nút In tất cả. Lưu lại DXF thì PDF tự cập nhật.

## Chi phí 1 bộ jig
> Các nút của phần này (**Nhập thời gian gia công, Kiểm tra chi phí**) đã được bỏ khỏi cửa sổ xem trước cho gọn; mã xử lý vẫn còn.

2 chức năng:

- **Nhập thời gian gia công**: chọn file JSON thời gian do phần mềm gia công xuất ra (khoá `linh_kien`: mã linh kiện →
  `thoi_gian_1_cai_s`; không có thì lấy `thoi_gian_1_cai_phut`, hoặc cộng `chuong_trinh[].thoi_gian_s`). Mã khớp với mã
  bản vẽ của block (vd `KTD002200-01` cho block `KTD002200-01_Base`). Thời gian lưu ở `<tên DXF>.chiphi.json` cạnh bản vẽ.
- **Kiểm tra chi phí**: bảng từng linh kiện + tổng 1 bộ (không nhân số bộ, chỉ linh kiện đang tích), nút **Xuất báo cáo PDF**.

Cách tính:

| Linh kiện | Chi phí 1 cái |
|---|---|
| Gia công (có viền phôi) | **Vật liệu** = (dài + dư dài) × (rộng + dư rộng) × dày × khối lượng riêng × đơn giá đ/kg; dài × rộng là hình chữ nhật nhỏ nhất bao viền phôi.<br>**Gia công** = thời gian 1 cái × đơn giá giờ máy |
| Tiêu chuẩn (`lktc_`) / nhập từ STEP | Giá mua trong **kho giá** |

- Đơn giá (đ/kg), lượng dư dài / rộng nhập ở **Cài đặt → Vật liệu** (mặc định: nhôm, durostone +10 mm; FR4, bakelite
  +20 mm; còn lại 0). Đơn giá giờ máy và kho giá ở **Cài đặt → Chi phí**; kho giá import thêm được từ Excel (.xlsx) /
  CSV (cột 1 tên block, cột 2 giá đ/cái, cột 3 ghi chú).
- Kho giá nhận theo tên block bỏ tiền tố `lktc_` và đuôi chiều cao: `daioc-M4` dùng cho mọi `lktc_daioc-M4_Z..`.
- Linh kiện chưa có thời gian / chưa có giá: bấm đúp ô trong bảng chi phí để nhập tay (thời gian theo phút hoặc
  phút:giây). Giá mua nhập tay tự lưu vào kho, lần sau gặp block đó tự điền. Để trống = bỏ qua (cột Ghi chú báo đỏ).
- Giao diện tiếng Trung: tiền đổi sang Nhân dân tệ theo **tỷ giá bán CNY của Vietcombank** (lấy mới mỗi lần mở bảng,
  mất mạng thì dùng tỷ giá lần trước; chưa từng lấy được thì vẫn hiện VNĐ).
- Cấu hình lưu ở `~/.jig2d3d/chi_phi.json` (đơn giá, lượng dư, tỷ giá) và `~/.jig2d3d/kho_gia.json` (kho giá).

## Phân loại báo lỗi lắp ghép

Phía trên danh sách báo lỗi của cửa sổ lắp ghép có 5 nút, số trong ngoặc là số dòng của loại đó. Bấm nút nào thì danh sách chỉ hiện loại đó:

- **Tất cả**;
- **Không dựng được hình**: block thiếu / thừa viền phôi, không đọc được file 3D (kể cả khi dựng tạm theo hình 2D), bộ phụ không dựng được tấm BASE;
- **Chồng thể tích**: các cặp linh kiện chạm nhau;
- **Lỗi khác**: các dòng ❌ còn lại;
- **Cảnh báo khác**: mọi dòng ⚠ và ℹ.

Loại không có dòng nào thì nút mờ đi. Đang lọc mà bấm Ctrl+A rồi **Bỏ qua lỗi đã chọn** thì chỉ bỏ qua các dòng đang hiện.

## Bỏ qua báo lỗi

Báo lỗi nào bạn thấy không phải lỗi thì chọn dòng đó (giữ Ctrl / Shift để chọn nhiều) rồi bấm **Bỏ qua lỗi đã chọn**, phím Delete hoặc chuột phải. Dùng được ở danh sách của cửa sổ chính và của cửa sổ lắp ghép.

- Các dòng trùng nguyên văn được bỏ cùng một lượt.
- Được nhớ theo bản vẽ trong `<tên DXF>.boqua.json`; bấm **Hiện lại lỗi đã bỏ qua** để trả lại.
- Chỉ ẩn báo lỗi, không đổi khối 3D. Nội dung báo lỗi đổi (vd thể tích chạm nhau khác đi) thì hiện lại.

## Xem lỗi trên 3D, khối lượng
- Bản vẽ 2D giữ nguyên như file DXF, không vẽ thêm gì.
- Bấm một dòng cảnh báo → chuyển sang tab 3D, **mũi tên đỏ** gắn cố định trên mô hình chỉ vào vị trí lỗi
  (xoay mô hình thì mũi tên xoay theo). Chưa dựng 3D thì phần mềm tự dựng. Nhiều vị trí: mũi tên đậm là vị trí
  đang xem, bấm lại dòng đó để sang vị trí kế. Lỗi ở mặt sau thì mũi tên chỉ từ dưới lên.
- **Khối lượng** chi tiết (góc dưới, thanh trạng thái) = thể tích sau phay × khối lượng riêng vật liệu đang chọn:
  nhôm 2.70 · durostone 1.90 · FR4 1.85 · bakelite 1.40 · thép 7.85 g/cm³.
- **Vật liệu mặc định lấy từ CAD** (bộ lắp ghép): block linh kiện có thuộc tính (ATTDEF/ATTRIB) tag **`Vật-liệu`** (không
  phân biệt dấu, hoa thường, `-`/`_`/khoảng trắng: `VAT-LIEU`, `VAT_LIEU`…) thì vật liệu mặc định lấy theo thuộc tính đó. Ô
  Vật liệu trên bảng BOM vẫn chọn được: chọn khác thì dùng vật liệu đã chọn, lưu vào `.lapghep.json` kèm chữ CAD lúc
  chọn – sau đó sửa chữ Vật-liệu trong CAD thì lựa chọn cũ bị bỏ, lại theo CAD. Thứ tự lấy chữ: giá trị thuộc tính của lần chèn → giá trị mặc định của ATTDEF → dòng
  **Prompt** của ATTDEF (chỉ khi trùng tên 1 vật liệu) → **lần chèn khác cùng tên block** ở bất kỳ đâu trong bản vẽ
  (vd bản trong khung bản vẽ, khi bản nằm trong block cụm ở khung `lapghep` để trống; các bản ghi khác nhau thì lấy
  chữ ghi nhiều nhất và có cảnh báo). Tên đối chiếu với danh sách Cài đặt → Vật liệu bỏ dấu, hoa thường
  (`nhom anode den` = `Nhôm anode đen`); chưa có trong danh sách thì BOM ghi nguyên chữ, khối lượng tính tạm
  2.70 g/cm³ và có cảnh báo. Linh kiện mã `KTD…` và khối STEP chưa ghi thì ô hiện *(chưa ghi trong CAD)*, BOM để
  trống, khối lượng ghi "≥"; block khác (tiêu chuẩn `lktc_`…) chưa ghi giữ vật liệu mặc định theo loại.
- Trong hộp thoại xuất hàng loạt và bộ lắp ghép, **mỗi linh kiện chọn vật liệu riêng** (mặc định nhôm; còn lại:
  bakelite 1.40 · FR4 1.85 · durostone 1.90 · SUS304 7.93 g/cm³), khối lượng tự tính lại ngay. Linh kiện thuộc bộ lắp ghép mặc định theo CAD (xem trên), chọn khác thì lưu vào `<tên DXF>.lapghep.json`.

## Trợ giúp & Tuỳ chỉnh quy tắc đặt tên

- Nút **Trợ giúp** (phím **F1**) trên thanh công cụ mở hộp thoại không chặn gồm: *Hướng dẫn sử dụng*, *Quy tắc đặt tên layer*, *Quy tắc đặt tên block* (có ô tìm kiếm, đủ tiếng Việt / 中文). Nội dung lấy từ cùng cấu hình quy tắc đang áp dụng nên luôn khớp với phần mềm; `tests/test_help.py` so khớp bộ mặc định với `core/rules.py` và README.
- Khi **xuất bản vẽ báo lỗi** (STEP, hàng loạt, lắp ghép PDF, 3D → 2D), ngoài thông báo lỗi, hộp thoại **Đối chiếu tên** tự hiện: bên trái là tên layer / block của bản vẽ đang mở (loại phần mềm nhận ra hoặc *KHÔNG NHẬN DẠNG* / *KHÔNG ĐỌC ĐƯỢC*, tên bất thường tô màu và xếp trên cùng, có nút *Chỉ hiện tên bất thường*), bên phải là bảng quy tắc để đối chiếu. Mở lại bất cứ lúc nào từ Trợ giúp → *Đối chiếu tên của bản vẽ đang mở*.
- Nút **Cài đặt** trên thanh công cụ cho phép tự thêm, sửa hoặc xoá từ khoá nhận dạng **Tên layer** và **Tên block** ngay trên bảng bấm-sửa (không cần sửa mã hay gõ biểu thức regex):
  - **Mặc định**: giữ nguyên toàn bộ quy ước tên layer và tên block bên dưới.
  - **Tuỳ chỉnh từ khoá**: chỉ sửa **Từ khoá nhận dạng** và **Loại** (cho phép nhiều từ khoá đồng nghĩa Việt / Trung / Anh cho cùng một loại, không phân biệt chữ hoa/thường hay dấu; vd thêm `KHOAN` → `Phay thủng`, `毛坯` → `Phôi`, `NEN` → `Tấm nền`). Cú pháp đọc số chiều dày, độ sâu, cỡ vát `C`, góc dao `V… sau …`, số cấp lắp và số khe hở được giữ cố định để an toàn.
  - **Kiểm tra & Thử tên**: ô **Thử tên** kiểm tra trực tiếp một tên layer hoặc block bằng hàm phân tích thật ngay khi đang gõ. Khi bấm **Lưu**, phần mềm chặn các lỗi trùng từ khoá, từ khoá rỗng hoặc từ khoá nằm lọt trong từ khoá khác gây nhập nhằng (báo rõ từng dòng bằng tiếng Việt / 中文); lưu xong tự động phân tích lại bản vẽ đang mở và cập nhật bảng Trợ giúp / Đối chiếu tên.
  - **Lưu trữ & Chép sang máy khác**: cấu hình lưu ngoài `.exe` tại `~/.jig2d3d/quy_tac_ten.json` (nếu file thiếu hoặc hỏng, phần mềm tự dùng lại mặc định và báo nhẹ, không crash). Trong hộp thoại có nút **Khôi phục mặc định**, **Xuất ra file…** và **Nạp từ file…** để sao chép bộ quy tắc giữa nhiều máy.

- Tab **Vật liệu** trong **Cài đặt** cho phép tự **thêm / sửa / xoá vật liệu** (tên, khối lượng riêng g/cm³, màu 3D, ghi chú), đổi thứ tự bằng nút *Lên/Xuống*, chọn **vật liệu mặc định** bằng cột *Mặc định*, có *Khôi phục mặc định*, *Xuất ra file…*, *Nạp từ file…*:
  - Một danh sách duy nhất (`core/materials.py`) dùng cho khung 3D chính, bảng lắp ghép, hộp thoại xuất hàng loạt, tính khối lượng và bảng BOM trong PDF lắp ráp; lưu xong áp dụng ngay (khung 3D chính đổi ngay; hộp thoại đang mở sẵn thì mở lại để thấy danh sách mới).
  - Khi lưu, phần mềm chặn tên rỗng/trùng (không phân biệt chữ hoa/thường), khối lượng riêng ≤ 0 hoặc > 25 g/cm³, màu sai dạng `#RRGGBB`, hoặc danh sách rỗng.
  - Xoá một vật liệu đang được dùng trong bản vẽ lắp ghép cũ (`<tên DXF>.lapghep.json`) không làm hỏng bản vẽ: linh kiện đó tự chuyển về vật liệu mặc định và có cảnh báo trong danh sách Issue.
  - Lưu ngoài `.exe` tại `~/.jig2d3d/vat_lieu.json`; file thiếu hoặc hỏng thì dùng danh sách mặc định (Nhôm, Nhôm anode cafe/đen, Durostone, FR4, Bakelite, Thép, SUS304…).

## Quy ước tên layer (mặc định)

Không phân biệt chữ hoa/thường, có dấu hay không dấu (`Phôi`, `Vát`, `Đảo`, `Thông` đều được). Số thập phân dùng dấu chấm.
**Mỗi layer chỉ mang 1 ý nghĩa**: phần mềm đọc từ đầu tên, gặp loại nào thì dừng ở đó
(vd `B2.0 - C1.5` chỉ hiểu là B2.0). Ngoại lệ duy nhất: layer phay `F`/`B` được ghi thêm `VAT C…` để vát luôn mép phay của chính nó (vd `B0.4 vat C0.3`, xem bảng dưới).

**Layer mạch in (Gerber)** chèn vào để tham chiếu – `TOP_…` / `BOT_…` (silk, solder, paste, mask, copper), `BOARD_OUTLINE`,
`DRILL`, `PANEL`, `GTL`/`GTS`/`GKO`/`GM1`…, cùng `Defpoints` – được bỏ qua hẳn: không hiện ở bảng layer, không báo
"không nhận dạng" (vẫn vẽ trên bản vẽ 2D). Muốn gia công theo layer nào trong số này thì khai từ khoá ở nút **Cài đặt**
hoặc đổi tên layer theo quy ước dưới đây.
Bản vẽ lắp ghép chèn hàng chục nghìn nét mạch in ở layer phần mềm bỏ qua thì các nét đó được đọc lướt nên mở nhanh hơn
nhiều; số nét đếm được và mọi cảnh báo vẫn như cũ.

Ở bảng layer, lăn chuột trên cột **Loại** chỉ cuộn bảng; muốn đổi loại phải bấm vào ô và chọn.

| Loại | Mẫu tên | Ý nghĩa | Vẽ nét |
|---|---|---|---|
| Phôi (bắt buộc) | `PHOI 6`, `PHOI6`, `PHOI_6`, `6T` | Biên dạng phôi, dày 6 mm (chỉ ghi số chiều dày liền chữ `T`, bỏ chữ PHOI: `6T` = `PHOI 6`) | 1 đường kín |
| Phôi ghi kèm vật liệu | `A6061 20T`, `Durostone 5T`, `FR4 8T`, `FR4 8T vat C1` | Vật liệu + chiều dày liền chữ `T`, bằng `PHOI 20`, `PHOI 5`… Nhận các vật liệu thông dụng (nhôm A6061 / A5052 / A7075, Durostone, FR4, Bakelite, POM, SUS304, SKD11, S45C…) và mọi vật liệu trong Cài đặt → Vật liệu; tên khác (vd `KHUNG 5T`) thì không coi là phôi. Tên layer chỉ dùng để lấy chiều dày, không tự chọn vật liệu tính khối lượng | 1 đường kín |
| Phôi + vát biên dạng | `PHOI 5 vat C1`, `5T vat C1 BOT`, `PHOI 5 vat C1 TOPBOT` | Vát 45° cạnh C quanh mép phôi: mặt trên / mặt dưới / cả hai mặt. Không cần vẽ thêm layer VAT trùng nét phôi | 1 đường kín |
| Phay mặt trước | `F1.2` | Phay từ mặt trước sâu 1.2 | Đường kín |
| | `F1.47+2.53--4.0` | Đã phay 1.47, phay tiếp tới tổng sâu **4.0** (lấy số sau `--`, `=` hoặc `-`). Tổng cộng sai sẽ bị cảnh báo | |
| | `F1.2+1.1` | Không ghi tổng → tự cộng = 2.3 | |
| Phay mặt sau | `B4.2`, `B1.8+0.3--2.1`, `B2.5` | Như mặt trước, tính từ mặt sau | Đường kín |
| Phay + vát cùng layer | `B2.0 vat C1.0`, `B0.4 vat C0.3`, `F1.2 VAT C1` | Phay sâu như thường **và** vát 45° cạnh C ở mép phay (mặt F hoặc B theo chữ đầu), không cần vẽ thêm nét vát. Mọi nét kín của layer đều được vát, kể cả đảo | Đường kín |
| Phay thủng + vát mép lỗ | `THR vat C1`, `THR vat C1 BOT`, `THR vat 1.0+C1`, `THR vat 1.0+C1 BOT` | Số trước `+` là độ sâu mép lỗ tính từ mặt được vát; không ghi = 0 (phần mềm **không** tự lấy đáy hốc). Ghi lệch mép thật thì có cảnh báo (vát chém vào khối phía trên, vát không trọn cạnh, hoặc không chạm tới). Mọi lỗ trong layer đều được vát | Đường kín |
| Phay thủng | `THR` hoặc `THONG` | Thủng hết chiều dày | Đường kín |
| Vát cạnh mặt trước | `VAT C1` | Vát 45° cạnh C1 tại mép phay ở mặt phôi | Trùng mép phay, hoặc lệch ra ngoài ≤ 1 mm (hở hoặc kín) |
| | `VAT 0.5+C1` | Mép vát nằm sâu 0.5 (vd vát mép lỗ trong bậc 0.5) | |
| Vát cạnh mặt sau | `VAT C1 BOT` hoặc `BOT VAT C1` | Như trên, ở mặt sau | |
| Dao vát 60° / 90° / 120° | `VAT V60 sau 5`, `VAT V90 sau 5`, `BOT VAT V120 sau 5` | Vẽ **đường tâm dao**, `sau` là độ sâu mũi dao. Cỡ `C` chỉ dùng cho dao 90°: ghi `VAT V60 C1` thì vẫn vát 45° và có cảnh báo | Đường tâm dao |
| | `VAT 2.0+C1 BOT` hoặc `BOT VAT 2.0+C1` | Mép vát sâu 2.0 tính từ mặt sau | |
| Đảo / chốt | `DAO` | Đảo giữ lại (không vát) | Trùng biên đảo |
| | `DAO VAT C0.2` / `DAO VAT C0.2 BOT` | Vát đỉnh đảo C0.2, mặt trước / mặt sau | |
| Dao vát V | `V90 sau 1.0` | Đường **tâm dao** vát 90° mặt trước, mũi dao sâu 1.0 | Đường tâm dao, không cần trùng mép |
| | `BOT V120 sau 3.0` | Dao 120° mặt sau, mũi sâu 3.0 tính từ mặt sau. `VAT120 sau 3`, `V90 sau 1.0`… đều được | |
| Khắc chữ CNC | `CNC khac chu`, `CNC 刻字` | Nét vẽ và chữ TEXT/MTEXT được khắc bằng **dao vát 90°, sâu 0.15 mm** ở mặt trước (rãnh rộng 0.3 mm trên mặt phôi); dao chạy đúng theo nét, chữ font TrueType thì chạy theo viền chữ. Thêm `BOT` là mặt sau. Muốn khác mặc định thì ghi thêm, vd `CNC khac chu V60 sau 0.2`. Phải có chữ `CNC` ở đầu: chỉ ghi `刻字` thì vẫn là khắc laser. Quy tắc cố định, không phụ thuộc bảng từ khoá trong Cài đặt | Chữ / nét |
| Khắc laser | `LASER`, `KHAC…`, `刻字`, `激光` | Khắc chìm 0.1 mm (chữ TEXT/MTEXT khắc đặc ruột, nét vẽ thành rãnh rộng 0.15; chữ Trung dùng font bigfont của CAD như `fangsongII.shx`, `gbcbig.shx` thì khắc theo nét đơn, giữ cỡ như trên CAD và cùng đường đáy với chữ Latin), kiểm tra chữ nằm trên vùng phay. Font bigfont được tìm cạnh bản vẽ, trong `~/.jig2d3d/fonts`, `Documents/FontCAD` và thư mục `Fonts` của AutoCAD. Font chữ Latin SHX tự chế (vd `romans_vn.shx` có chữ Việt) cũng được đọc nét đơn từ các thư mục đó | Chữ / nét |
| Khung xuất bản vẽ | `xuatbanve` | Chỉ xuất những gì nằm trong khung (xem mục trên) | Hình chữ nhật |
| Bỏ qua | tên khác | Khung, kích thước, ghi chú, hình chiếu… | |

Lưu ý khi đặt tên vát:
- Số trước `+C` là **độ sâu của mép vát** (= độ sâu bậc/hốc nơi có mép), không phải độ sâu lỗ.
- Không ghi số trước `+C` mà nét vát nằm trong hốc cùng mặt → phần mềm tự lấy đáy hốc làm mép vát.
- Nét vát (layer `VAT C…`) vẽ trùng mép phay, hoặc **lệch ra ngoài mép (về phía khoảng trống) tối đa 1 mm** để mũi dao tù không để lại phần bằng ở đáy vát. Cỡ C tính từ chính nét vẽ: `vat C5` lệch 0.2 mm thì ở mép còn C4.8. Lệch quá 1 mm, lệch vào phía vật liệu, lệch từ cỡ C trở lên, hoặc nằm chính giữa 2 mép → không vát và có cảnh báo. Vát ghi chung tên layer phay / phôi / `THR` / `DAO` vẫn theo đúng biên dạng của layer đó.
- Một nét vát chạy qua cả mặt phôi lẫn bậc nông (vd `VAT C1` quanh lỗ, một cạnh nằm trên bậc `F0.2`): vát liền cả nét, dao đi 1 lượt
  cùng độ sâu nên cạnh thấp hơn 0.2 còn vát C0.8. Không cần vẽ thêm nét `VAT 0.2+C0.8` (đã vẽ cũng không sao). Bậc sâu từ cỡ C
  trở lên thì dao không chạm tới, cạnh đó không vát.
- Một đoạn nét vát chỉ trùng mép ở một khúc, khúc còn lại chạy ra lỗ thủng / cửa sổ (vẽ nét vát trọn vòng quanh hốc bị cửa sổ
  cắt ngang): vát hết đúng phần có mép, tới sát thành lỗ kể cả thành nghiêng hoặc góc bo. Không cần cắt nét vát theo mép.
  Ở đầu mép dao còn chạm vật liệu thì vát kéo thêm tối đa 3 lần cỡ C; mép khác chạy song song gần đó muốn vát thì vẽ nét riêng.
- Mỗi cỡ vát khác nhau thì dùng layer riêng. Muốn cạnh trên bậc vát đủ C1 thì tách cạnh đó ra layer `VAT 0.2+C1`.
- Muốn vát đỉnh đảo đã bị hạ thấp: dùng `VAT <độ sâu>+C…` vẽ trùng biên đảo thay cho `DAO`.

Quy tắc nét kín cùng layer:
- 1 đường kín → phay bên trong. 2 lồng nhau → phay giữa. 3 lồng nhau → phay trong cùng và giữa 2 nét ngoài. 1 nét bao nhiều nét con → phay trong nét ngoài, các nét con là **đảo** giữ lại.
- Không có quy tắc "nét viền" riêng: nét kín lớn sát mép phôi vẫn theo quy tắc nét kín bình thường (1 nét → phay bên trong). Muốn hạ bậc phần rìa thì vẽ nét ngoài bao trùm cả phôi + nét trong là đảo (xem dòng dưới).
- Nét kín **bao trùm cả phôi** (vẽ to hơn phôi) → phay toàn bộ bên trong, các nét con là **đảo** giữ lại. Đây là cách vẽ "phay hết mặt, chừa đảo".
- Nét nông nằm gọn trong vùng phay sâu hơn cùng mặt (vd `B0.9` trong `B1.8`) → **bậc giữ lại** ở độ sâu nông.
- Nét trùng khít nhau ở layer nông và layer phay tiếp sâu hơn (vd cùng lỗ Ø4 ở `F1.2+1.1--2.3` và `F1.2+1.1+2.1--4.4`) → phay hết độ sâu lớn, không tính là bậc.
- Chỉ xét nét nằm trong biên phôi, nên nét mẫu chú thích ở ngoài bị bỏ qua.

## Kiểm tra tự động
- Nét không kín (mũi tên chỉ chỗ hở trên 3D). Nét rời khít nhau được tự nối.
- Nét trùng/thừa, đường bao tự cắt.
- **Đế mỏng**: phần còn lại theo chiều dày (đáy hốc, chỗ mặt trước và mặt sau chồng nhau) < **Đế tối thiểu** (mặc định 0.6 mm), hoặc bị thủng.
- **Thành ngang mỏng**: thành đứng giữa 2 hốc, hoặc giữa hốc và mép phôi, < **Thành ngang tối thiểu** (xét ở mọi độ sâu, cả mặt trước lẫn mặt sau).
- **Hạ bậc–vát mỏng**: chỗ mỏng nhất giữa hạ bậc phay mặt trước và mặt vát mặt sau (dao V `BOT V90/V120 sau …`, `VAT BOT C…` coi như mặt vát 45° theo đúng khoảng cao độ của mép vát), và ngược lại, < **Hạ bậc–vát tối thiểu**. Tính theo mặt nón dao; dao ăn vào hốc -> báo thủng.
- **Bán kính góc trong tối thiểu** (tuỳ chọn, mặc định `0` = tắt): khi nhập bán kính dao phay tối thiểu (vd `1.0 mm`), phần mềm cảnh báo các góc lõm sắc hoặc cung lõm có bán kính nhỏ hơn ngưỡng này.
- Cảnh báo nằm cạnh nét hở sẽ ghi thêm "có thể do nét hở".
- Độ sâu vượt chiều dày phôi.
- Tên layer cộng sai (vd `F1.47+1.53=4.0`).
- Chữ laser / chữ khắc CNC nằm trên vùng phay.
- Nét vát không nằm trên mép phay nào.

## Khi có lỗi
- File thông số (`.lapghep.json`, `.chiphi.json`, cài đặt trong `~/.jig2d3d`) luôn được ghi ra file tạm rồi mới thay file cũ: mất
  điện hay đầy ổ đĩa giữa chừng không làm mất dữ liệu đã có. File hỏng thì bản hỏng được giữ ở `<file>.hong` (lần sau là
  `.hong2`…). File đang bị chương trình khác giữ lúc mở thì phần mềm báo và **không ghi đè**, mở lại bản vẽ rồi hãy sửa.
- Lưu hoặc xuất đè lên file đang mở ở CAD / Excel / trình xem PDF: phần mềm báo đúng file cần đóng.
- Nhật ký: `~/.jig2d3d/jig2d3d.log`; phần mềm bị tắt đột ngột thì xem thêm `sap.log` cùng thư mục.
- Đối tượng không phải nét (SOLID, MLINE, 3DFACE, REGION…) vẽ trên layer gia công không đọc được: có cảnh báo, dùng lệnh
  EXPLODE trong CAD rồi lưu lại. Chữ khắc không dựng được thì báo lỗi ở đúng layer.
- **Không kiểm được chạm nhau cho N linh kiện vì khối 3D bị hở**: hay gặp ở file STEP mua ngoài (kẹp, bảng mạch). Phần mềm
  không tính được chỗ chồng của các linh kiện ghi tên trong cảnh báo, hãy tự xem trên hình 3D.
- STEP kiểu **Chính xác** được tự soi từng lát cắt với hình 3D (dựng bằng cách khác): thiếu hốc / mặt vát ở đâu thì tự cắt lại ở
  đó. Vẫn sai thì linh kiện đó được **thay bằng khối dựng từ hình 3D** (đủ mặt vát, mặt cong chia thành nhiều mặt phẳng nhỏ) và
  thông báo sau khi xuất ghi rõ linh kiện nào, chỗ sai ở đâu tính từ góc phôi.

## Sử dụng
1. **Mở DXF** (Ctrl+O, kéo thả vào bất cứ đâu trong cửa sổ, chọn từ **Gần đây**, hoặc bấm tên file trong danh sách **File vừa mở** giữa màn hình đầu). Khi lưu sửa file DXF từ CAD bên ngoài, phần mềm **không tự nạp lại** mà hiện thông báo **Phát hiện bản vẽ đã bị sửa đổi** kèm nút **Cập nhật bản vẽ**: bấm vào thì đọc lại DXF và dựng lại bản xem trước 3D. Cửa sổ xem trước hàng loạt / lắp ghép cũng có thông báo này ở đầu cửa sổ; bấm cập nhật thì giữ nguyên bộ, mức tách, vật liệu đang xem (DXF đang lưu dở hoặc lỗi thì giữ bản cũ, báo cảnh báo và bấm lại được). Luồng chỉnh cao độ: vẽ xong hình chiếu chính → xuất hình chiếu đứng chép vào bản vẽ → kéo block lên/xuống trong CAD rồi lưu và bấm **Cập nhật bản vẽ**, không cần xuất DXF / mở lại thủ công. Lưu ý: CAD phải lưu ra chính file DXF đó (bản vẽ gốc .dwg thì phải "Save as" DXF đè lên cùng file). Mở file mới đè lên file đang làm thì phần mềm tự xoá sạch trạng thái cũ. Nút **Làm mới** (Ctrl+R) đưa phần mềm về trạng thái như lúc vừa mở. Bảng layer bên trái chỉ hiện layer phôi và các layer gia công có nét hoặc chữ nằm trong phạm vi phôi, kèm loại và độ sâu đã nhận dạng; layer **Bỏ qua** bị ẩn (cần đổi loại thì bấm dòng báo về layer đó ở danh sách kiểm tra để hiện lại; chưa có phôi thì hiện tất cả); có thể đổi loại, sửa giá trị trực tiếp hoặc nhấp đúp / chuột phải để mở bảng sửa đầy đủ quy tắc layer.
2. Xem danh sách lỗi; click vào một dòng để chuyển sang 3D và chỉ mũi tên đỏ vào vị trí lỗi.
3. **XUẤT 3D** (F6) để dựng mô hình. Trong khung 3D:
   - Click lên mô hình để xem độ sâu mặt trước, mặt sau (tính cả vát) và độ dày còn lại tại điểm đó.
   - Có các nút góc nhìn, mặt cắt (trục X/Y/Z), chế độ trong suốt nhìn xuyên, đo khoảng cách giữa 2 điểm (**Đo**) hoặc giữa 2 mặt (**Đo mặt**), đổi màu vật liệu và chụp ảnh.
4. **Lưu STEP**: khối đặc mở được bằng SolidWorks, Inventor, NX, Creo, Fusion... Chữ / nét laser khắc chìm 0.1 mm vào khối.
   - Bản vẽ không có dao vát V: STEP chính xác, cung tròn thật.
   - Có dao vát V thì chọn 1 trong 2:
     - **Đầy đủ vát V**: có đủ mọi chi tiết; lỗ, góc bo, vát theo cung là mặt cong thật (vài chỗ giao phức tạp có thể còn mặt phẳng nhỏ).
     - **Chính xác**: cung tròn thật nhưng không có vát V.
   - Elip và spline được ghi thành chuỗi cung tròn nối trơn, lệch nét gốc không quá 0.003 mm.
5. **Xuất hàng loạt**: mở file có nhiều linh kiện là phần mềm tự hỏi, xem mục dưới.
