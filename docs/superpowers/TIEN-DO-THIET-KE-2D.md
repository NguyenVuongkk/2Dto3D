# Tiến độ: màn hình Thiết kế 2D

Cập nhật 2027-01-02. File này để phiên mới làm tiếp mà không cần đọc lại cuộc trò chuyện cũ.

## Làm tiếp ở đâu

- **Đợt 1 xong 12/12 việc, đã gộp và đẩy lên nhánh chính** `claude/optimistic-pascal-uvo81g`. Làm tiếp thì làm trên nhánh chính, không dùng nhánh `claude/focused-bohr-9cab65` nữa.
- Việc tiếp theo: **đợt 2** (layer, gerber, Xuất 3D). Chưa có kế hoạch từng việc: viết `docs/superpowers/plans/…-dot-2.md` theo mục 5 và 6 của bản thiết kế, bắt đầu bằng mục "Đợt 2, làm trước phần nạp gerber" ở dưới.
- Bản thiết kế đã duyệt: `docs/superpowers/specs/2027-01-02-thiet-ke-2d-design.md`. Kế hoạch đợt 1, có test từng việc: `docs/superpowers/plans/2027-01-02-thiet-ke-2d-dot-1.md`. Chỉ đọc mục của việc đang làm.

## Người dùng đã chốt

- Bỏ hẳn AutoCAD, tự viết màn hình vẽ; layer / gerber / block bên trái, vùng vẽ bên phải, dòng lệnh dưới.
- Gerber lấy từ DXF do phần mềm khác xuất. Nạp thì bấm chọn chỗ đặt, phải mượt nhất có thể; BOT lúc đã lật lúc chưa nên cần nút **Lật mạch**.
- Làm nối tiếp các đợt: "xong đợt 1 thì làm tiếp đợt 2 luôn", sau đó "làm hết đi". Claude hiểu là làm cả đợt 3; đợt 4 (lisp) viết bản thiết kế riêng cho người dùng duyệt trước.
- Cho tự do dùng subagent, nhưng **hạn mức hết nhanh** (xem mục cuối).

## Trạng thái từng việc

| Việc | Trạng thái |
|---|---|
| 1. `Draft`: mở, lưu, hoàn tác | xong, đã soát |
| 2. `shapes`: đọc nét DXF, sửa `sketch_geo.ellipse` | xong, đã soát |
| 3. `space`: chọn nét, bắt điểm | xong, đã soát |
| 4. `edits`, `corners`, `parallel`: phép sửa | xong, đã soát |
| 5. `command`, `cmds_*`: các lệnh | xong, đã soát |
| 6. `typed`: đọc chữ gõ, Unikey | xong, đã soát |
| 7. `ui/draft/canvas`, `render`, `overlay`, `grips`: khung vẽ | xong, đã soát |
| 8. Cửa sổ, dòng lệnh, nút, chép dán, bản dịch | xong, đã soát 1 lần (gồm cả commit 1169531) |
| 9. Bảng layer, bảng thuộc tính | xong, đã soát 1 lần trong phiên |
| 10. Lưu dự phòng, theo dõi file | xong, đã soát 1 lần trong phiên |
| 11. Mở file lớn ở luồng nền | xong, đã soát 1 lần trong phiên |
| 12. Kiểm trọn vẹn, README, CLAUDE.md, gộp và đẩy | xong, rà soát trong phiên (không dùng subagent) |

Test sau việc 12, toàn bộ repo: 2.399 test, 2.397 đạt, 1 bỏ qua, 1 hỏng sẵn từ trước đợt 1 (`test_wave_pick::test_pick_jig_pcb_zone_by_mouse`). Chạy mất khoảng 7 phút. `python run.py --selftest` đạt.

## Cách dùng phần đã có

- `Draft`: mọi sửa đổi nằm trong `with draft.step("tên"):`, gọi `draft.change(e)` trước **mỗi** lần sửa tại chỗ. Trong `step` không được `save` / `undo`. Không giữ `e.dxf` qua hoàn tác. `changes_since` trả None sau khi đổi layer (dựng lại hết). `write_copy(path)` ghi bản phụ, không đổi `path` / `dirty`.
- `Draft.upgraded`: đời cũ của file (trước R2007 thì nâng lên R2010 khi lưu) để cửa sổ báo một lần. `.dxf.bak` chỉ giữ bản đầu tiên.
- Hỏi `Space.is_shown(e)`, không hỏi `Draft.visible`, để biết block có đang hiện không.
- `Ask.preview` đã gồm dây chun. `Ask.points`: số, nhận cả điểm bấm. `Ask.corner`: góc đối diện, không thẳng góc.
- Từ ngoài khung vẽ: sau mỗi `runner.start / send / cancel` gọi `canvas.refresh()` (không phát `changed`). Ctrl+Z giữa lệnh = `runner.cancel()` rồi `runner.start("UNDO")`. Đưa `canvas.cursor_point` vào `typed.parse`.
- Canvas phát `typed(chữ đầu)`; `canvas.handle_key(event)` nhận phím chuyển tiếp từ dòng lệnh.
- `core/draft/` không import Qt. `shapes` kéo theo phần vẽ của ezdxf (~0,4 giây) nên nạp cửa sổ 2D muộn.

## Việc 8: đã làm gì, việc sau cần biết gì

- `ui/draft/window.py`: `DraftWindow` (mỗi tab 1 `Sheet`: `draft`, `ctx`, `runner`, `canvas`). Luôn còn ít nhất 1 tab. Chạy lệnh từ bên ngoài khung vẽ qua `run(tên)`; đổi gì khác thì gọi `after()` (vẽ lại + `_sync`). `_sync` cập nhật lời hỏi, nút sáng, dấu `*`.
- `ui/draft/command_line.py`: ô gõ thật (Unikey), lịch sử, mũi tên gọi lại. Phím của khung vẽ chuyển qua `canvas.handle_key`.
- `core/draft/clip.py`: COPYCLIP / CUTCLIP / PASTECLIP chép qua 1 tài liệu riêng bằng `ezdxf.xref`. Block trùng tên khác nội dung thành `<tên>_2`, dán lại thì dùng lại `_2`. Layer mới ghi vào bước hoàn tác bằng `Draft.adopt_layers`. Nạp gerber ở đợt 2 có thể dùng lại `_load` và `_Names`.
- `i18n_ve_2d.py`: thêm câu mới trong `core/draft/` hoặc `ui/draft/` mà quên dịch thì `tests/test_draft_i18n.py` báo đúng dòng. Câu trùng với cửa sổ khác thì bản dịch có trước được dùng.
- Nút **Thiết kế 2D** ở màn hình chính: `main_window.open_draft`; đang mở bản vẽ nào thì mở luôn bản đó, bấm lại thì ở nguyên tab đang vẽ.

## Việc 9: đã làm gì, việc sau cần biết gì

- `core/draft/props.py` (không Qt): `LayerCount.rows()` (danh sách layer + số nét, chỉ đếm lại nét vừa đổi), `common_look` / `set_look` (layer, màu chung của nhóm nét; lệnh CHLAYER cũng dùng), `props_of` / `set_prop` (số đo sửa được của 1 nét). Thêm số đo mới thì thêm ở 2 hàm này, bảng tự có ô.
- `ui/draft/layer_panel.py`, `props_panel.py`, `color_pick.py` (bảng 255 màu). Cả hai bảng làm mới trong `window._sync`, tự bỏ qua khi bản vẽ và nhóm chọn không đổi. Bảng layer phải làm mới trước bảng thuộc tính.
- Bảng bên trái sửa bản vẽ qua `window.change(tên bước, hàm, …)`: 1 bước hoàn tác, lỗi báo ở dòng lệnh.
- Số đang gõ dở chưa ghi vào nét: chỗ nào lưu, chạy lệnh, đóng, chuyển tab thì gọi `props.commit()` trước. Lưu dự phòng thì không gọi, kẻo ghi số người dùng đang gõ nửa chừng.
- Đang chạy lệnh thì bảng thuộc tính mờ đi; bảng layer vẫn bấm được.
- Bấm bông tuyết của layer đóng băng là rã băng và bật lên (đợt 2 mới có nút đóng băng, khoá, đổi tên, xoá).
- Test: ô vừa tạo phải `processEvents` mới nhận tiêu điểm; `QTest.keyClicks` gõ chữ có dấu làm sập cả tiến trình, dùng `insert`.

## Việc 10: đã làm gì, việc sau cần biết gì

- `ui/draft/autosave.py`: mỗi tab có 1 `Slot` (`<giờ>_<pid>_<số>.dxf` + `.json` + `.lock` trong `~/.jig2d3d/du_phong/`). `AutoSave.tick` chạy 5 giây một lần: có thay đổi quá 5 phút thì ghi, nhưng đang giữa lệnh, đang rê chuột hoặc gõ dở thì chờ, chờ tới 10 phút thì vẫn ghi. Ghi 60.000 nét mất 1,4 giây trên luồng giao diện.
- Hỏi khôi phục: `window.offer_restore`, `main_window.open_draft` gọi sau khi hiện cửa sổ và trước khi mở file. Bản vừa khôi phục nhận luôn bản dự phòng cũ (`Slot.adopt`), `Draft.recovered` đánh dấu chưa lưu.
- File đổi bên ngoài: mỗi tab 1 `DxfWatcher`. `watcher.stale()` xem thẳng trên đĩa, lúc lưu đè hỏi theo cái này chứ không đợi thanh báo. Trạng thái file phải lấy **trước** khi đọc (`file_state`).
- Lưu ở Thiết kế 2D mà màn hình chính đang mở cùng file thì màn hình chính vẫn hiện nút **Cập nhật bản vẽ**: đúng ý, vì khối 3D ở đó còn theo bản cũ.
- Test: `conftest` đưa bản dự phòng sang thư mục tạm; `win.autosave.tick(giờ)` để khỏi đợi thật.

## Việc 11: đã làm gì, việc sau cần biết gì

- `window._read` (mở, nạp lại, khôi phục) đọc file và dựng `Space` ở luồng nền qua `busy.run(..., cancel=True)`; chỉ `Canvas` và các bảng dựng ở luồng giao diện. Bản 60.000 nét: mở khoảng 3 giây, cửa sổ đứng lâu nhất 0,25 giây.
- Huỷ: `check()` được gọi giữa các khúc đọc (`old_dxf._lines`) và trong `Space`. ezdxf dựng nét xong mới dừng được, nên bấm Huỷ giữa chừng có lúc phải chờ "Đang huỷ..." 1–2 giây.
- `lazy.long_lived`: không có nó thì bộ dọn rác quét cả bản vẽ vừa đọc ngay lúc bật lại, cửa sổ đứng thêm 0,4 giây. Nạp gerber ở đợt 2 nên dùng lại.
- Đang đọc thì không mở chồng file khác, không đóng cửa sổ (`window._reading`). Thả nhiều file thì mở lần lượt.
- `QProgressDialog` phát `canceled` cả khi tự đóng: xem điều kiện trong `busy.run`.

## Việc 12: đã làm gì, việc sau cần biết gì

- `tests/test_draft_end_to_end.py`: vẽ trong cửa sổ (1 test chỉ gõ chữ, 1 test bo góc bằng chuột) → Ctrl+S → `JigModel` không lỗi → thể tích đúng dưới 0,1%. Đợt 2 thêm Xuất 3D thì nối vào đây.
- `--selftest` có thêm bước vẽ và lưu 1 bản 2D.
- Hai bẫy khi viết test giao diện: `QTest.mouseDClick` để lại trạng thái đang giữ chuột trái (phải `mouseRelease`), test tự lưu chạy sau đó sẽ không ghi; `deleteLater` trong test không được xử lý bởi `processEvents`, cửa sổ cũ bị xoá dồn ở vòng lặp kế tiếp nên phép đo thời gian sai.
- File DXF bị cụt giữa chừng (đã thử 8 kiểu cắt, R12 và R2010) bị từ chối mở, không mở thiếu nét.

## Làm thêm sau đợt 1 (người dùng yêu cầu)

- Lệnh `PU` (dọn), lệnh in `IN` / `PLOT` / `INHL` / Ctrl+P (đã thay phần in hàng loạt của đợt 4), dán từ AutoCAD bằng Ctrl+V.
- Dán vào bản vẽ có sẵn thì kích thước mất liên kết với nét (ezdxf không chép DIMASSOC); dán vào tab trống thì giữ đủ.
- Chưa thử: in ra máy in thật; Ctrl+C trong AutoCAD đang mở rồi Ctrl+V (mới thử với file DWG thật đi qua cùng đường đó).

## Việc nhỏ còn nợ

Cuối đợt 1 (đã phát hành, chưa sửa):
- Chưa thử bằng tay trên máy thật: gõ với Unikey, chép dán bản vẽ jig thật, mở bằng AutoCAD file vừa dán.
- Hoàn tác lần dán thì nét và layer mất, nhưng block, kiểu chữ, kiểu nét vừa chép sang vẫn nằm trong file (không hiện, không xuất; gõ PU là sạch).
- Lựa chọn trong lời hỏi chỉ hiện chữ cái (`[C/U]`), chưa ghi nghĩa.
- File không cụt nhưng có nét sai cấu trúc bị ezdxf lặng lẽ bỏ: nên báo cho người dùng khi mở.
- Offset ra ngoài một biên dạng rất rối có cửa sổ trong có thể thừa một gai (`parallel.py`; cách sửa: offset riêng từng vòng).
- Bo góc đoạn đầu với đoạn cuối của polyline hở; trim hai đoạn kề nhau cắt nhau trong cùng polyline.
- TEXT có xuống dòng bị nối liền; MATCHPROP bỏ nhóm chọn sẵn mà không báo; đoán tên lệnh ngắn hơi rộng (`EAE` → ERASE).
- Hơn 1.000 nét nhỏ chồng nhau thì có thể bắt nhầm điểm xa hơn; polyline 1 điểm trong block không hiện; file R13/R14 bị ezdxf thêm block mũi tên.
- Vài test đo giờ có thể hỏng khi máy bận; một số hàm riêng (`space._meets`, `edits._stretched`) dùng chéo file.

Đợt 2, **làm trước phần nạp gerber**:
- `Draft` báo layer nào đổi và đổi gì. Hiện đổi bất kỳ layer nào cũng vẽ lại hết: 0,5–0,8 giây với 60.000 nét, 3,2 giây với một block 20.000 nét.
- Vẽ bề rộng thật của đường mạch (hiện chỉ có nét tim) và tô vùng đồng.
- Trim cạnh một block 60.000 nét mất 0,3 giây; bấm chọn block 20.000 nét mất tới 0,12 giây, nên không tô sáng theo chuột.

Đợt 3: kéo điểm đo của DIM khi stretch; báo cho `Space` khi sửa nội dung block; block rỗng chưa chọn được.

## Cách làm cho đỡ tốn hạn mức

Đợt vừa rồi mỗi việc dùng 2–5 lượt subagent, mỗi lượt khoảng 120.000–530.000 token. Đề nghị cho phiên mới:

- **Mỗi việc một phiên**, xong thì cập nhật bảng trạng thái ở file này rồi mở phiên khác. Cuộc trò chuyện càng dài, mỗi lần nhắn càng tốn.
- Viết mã thẳng trong phiên, không giao subagent. Soát một lần bằng subagent ở cuối việc 8 và cuối đợt, không soát từng vòng.
- Không hẹn giờ để nhắn "vẫn đang chạy"; chỉ báo khi xong việc hoặc cần người dùng quyết.
- Chạy test theo nhóm song song, chỉ các file liên quan; toàn bộ test (gần 5 phút) để dành cho việc 12.

Lưu khi chưa cài tên người ghi: `git -c user.name="Claude" -c user.email="noreply@anthropic.com" commit …`. Không đổi cài đặt git.
