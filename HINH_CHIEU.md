# Hình chiếu ghép (phần mềm thử nghiệm, chạy riêng)

Mở bằng `chay_hinh_chieu.bat` (hoặc `python hinhchieu.py`). Chưa ghép vào phần mềm Jig2D3D chính.

## Dùng thử
1. **Tạo STEP mẫu ke chữ L** (hoặc dùng file STEP của bạn).
2. **Mở STEP → xuất DXF 3 hình chiếu**: ghi DXF, tự dựng ngược lại và báo KHỚP / LỆCH (thiếu tô đỏ, thừa tô cam).
3. Sửa DXF trong CAD, lưu, bấm **Dựng lại DXF đang xem** để thấy tác động của từng nét.

## Quy tắc bố trí
```
[Mã@TREN]
[Mã@DUNG]   [Mã@CANH]
```
| Hình | Nhìn từ | Ngang / dọc | Số sau PHOI |
|---|---|---|---|
| `@DUNG` | trước | X / Z | bề sâu Y |
| `@TREN` | trên | X / Y | chiều cao Z |
| `@CANH` | phải | Y / Z | bề ngang X |

- Chữ tên hình ghi ngay dưới viền `PHOI`. Cần ít nhất 2 hình.
- Trong mỗi hình: `F` phay từ mặt đang nhìn, `B` mặt sau, `THR` lỗ thủng, `VAT` vát – như bản vẽ thường.
- Khối 3D = phần chung của các khối đùn từ từng hình. Kích thước chung giữa các hình phải khớp.
- Góc trái-dưới của viền mỗi hình là gốc, nên vị trí hình trên bản vẽ không ảnh hưởng.

Không làm được: lỗ xiên, mặt cong tự do, hốc kín bên trong.
