---
name: lam-tren-nhanh-chinh
description: Quy tắc git của người dùng dự án Jig2D3D – luôn làm việc và commit thẳng trên nhánh chính `claude/optimistic-pascal-uvo81g`, không tự tạo nhánh mới, worktree mới hay phiên tách nhánh khi người dùng chưa yêu cầu. Dùng skill này ở MỌI cuộc trò chuyện có sửa mã, commit, đẩy lên GitHub, tạo nhánh, worktree, PR hoặc khi người dùng hỏi về nhánh / gộp nhánh, kể cả khi họ không nhắc đến git.
---

# Làm trên nhánh chính, không tự chia nhánh

Người dùng chưa quen với việc chia nhánh và đã bị rối vì có quá nhiều nhánh. Mỗi cuộc trò chuyện của họ chỉ bàn một chủ đề riêng, và họ không muốn mỗi cuộc trò chuyện mới lại đẻ ra một nhánh mới. Vì vậy mặc định mọi thứ đều nằm ở một chỗ duy nhất.

Nhánh chính (mặc định trên GitHub): `claude/optimistic-pascal-uvo81g`. Repo không có nhánh `main`.

## Việc cần làm
- Bắt đầu cuộc trò chuyện mới: chạy `git branch --show-current`. Nếu không phải nhánh chính, hỏi lại người dùng trước khi sửa gì (có thể phiên được app tự tạo nhánh riêng); không âm thầm làm tiếp trên nhánh lạ.
- Sửa xong và test đạt: commit thẳng trên nhánh chính rồi `git push origin HEAD`. Người dùng đã cho phép lâu dài, không hỏi lại.
- Nếu đẩy bị từ chối vì nhánh chính trên GitHub có commit mới (do phiên khác đẩy lên): `git pull --no-rebase` rồi đẩy lại. Có xung đột thì giải quyết, giữ cả hai bên.

## Việc không làm khi người dùng chưa yêu cầu
- Không `git checkout -b`, `git switch -c`, `git branch <tên>`.
- Không tạo worktree (`git worktree add`, `EnterWorktree`) hay `isolation: "worktree"` khi gọi subagent.
- Không tự mở phiên mới tách nhánh (`start_session` với worktree), không mở PR.
- Không xoá nhánh hay worktree của người dùng; chỉ đề nghị dọn khi họ muốn.

## Khi người dùng hỏi về nhánh
Giải thích bằng lời đơn giản: nhánh giống như một bản sao để thử nghiệm riêng, sau đó phải gộp về nhánh chính; dự án này làm một mình nên không cần. Chỉ tạo nhánh khi họ nói rõ muốn.
