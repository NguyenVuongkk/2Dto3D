---
name: nhan-dang-vung-phay
description: Quy tắc tự động nhận dạng VÙNG PHAY từ các nét kín cùng layer trong bản vẽ DXF jig (SMT, hàn sóng) – 1 nét, 2 nét lồng, 3 nét lồng, 1 nét bao nhiều nét (đảo), nét bao trùm cả phôi, nét viền sát mép phôi (phay viền ngoài), bậc nông trong hốc sâu. Dùng skill này mỗi khi viết/sửa/kiểm tra code hoặc trả lời câu hỏi về việc phần mềm Jig2D3D (DXF → 3D/STEP) phay chỗ nào, chỗ nào giữ lại, báo thủng/thành mỏng sai, đảo bị mất, lỗ không đủ sâu, hoặc người dùng nói "phay trong/phay giữa/phay viền ngoài/lồng nhau/biên dạng hạ bậc/chừa đảo" – kể cả khi họ không nhắc tên quy tắc.
---

# Nhận dạng vùng phay từ các nét kín

Người dùng vẽ jig trong AutoCAD; **layer = độ sâu** (`F2.3`, `B1.8`, `THR`…). Trên một layer có thể có nhiều nét kín, và *cách các nét lồng nhau* quyết định phay chỗ nào. Người dùng không muốn ghi chú thêm, nên phần mềm tự suy ra theo các quy tắc dưới đây (do người dùng đặt ra, không được tự đổi).

## Quy tắc (xét trong từng layer F / B / THR)

Gọi **cấp** của một nét = số nét khác chứa nó. Cấp chẵn (0, 2, …) là **phay**, cấp lẻ (1, 3, …) là **giữ lại**.

1. **1 nét** → phay bên trong nét.
2. **2 nét lồng nhau** → phay phần giữa 2 nét (trong nét trong cùng giữ lại).
3. **3 nét lồng nhau** → phay bên trong vòng trong cùng **và** phần giữa 2 nét ngoài.
4. **1 nét ngoài bao nhiều nét con (cùng cấp)** → phay bên trong nét ngoài; các nét con **không phay**, thành **đảo** (giữ nguyên chiều cao mặt phôi).
5. **Nét bao trùm cả phôi** (vẽ to hơn phôi, thường lệch ra 0.5–1 mm để dao ăn hết mép) → vẫn là nét cấp 0: phay toàn bộ bên trong, các nét con là đảo. Đây là cách người dùng vẽ "phay hết mặt, chừa đảo". **Không được loại nét này vì "nằm ngoài phôi"** – chỉ loại nét không chạm phôi *và* không bao trùm phôi (nét chú thích ngoài bản vẽ).
6. **Nét viền** (nét kín lớn bao gần hết phôi, chạy sát mép *bên trong* phôi, ví dụ `B2.5` ôm quanh jig) → mặc định **phay viền ngoài**: phay dải giữa mép phôi và nét viền. Có nét trong viền thì các nét đó vẫn xử lý theo quy tắc 1–4 (coi mép phôi là nét cấp 0, nét viền cấp 1). Nét nằm *ngoài* viền (trong dải viền) đã bị phay sẵn nên không ảnh hưởng; nét cắt ngang viền thì báo cảnh báo và bỏ qua.
   - Không coi là viền nếu bên trong có nét chiếm ≥ 50% diện tích nét ngoài – đó là cụm nét lồng nhau (quy tắc 2/3).
   - Ghi `VIEN` / `TRONG` vào tên layer để ép phay viền ngoài / phay bên trong (vd `B2.5 TRONG`).
   - **`VIEN` không được áp mù quáng**: nét lớn nhất bao trùm cả phôi → không có dải viền, dùng quy tắc 5 (báo info). Nét lớn nhất < 50% phôi (chỉ vẽ các đảo) → mép phôi là viền: phay hết, các nét là đảo. Không bao giờ lấy một nét nhỏ làm "nét viền".
7. **Bậc nông** nằm gọn trong hốc sâu hơn cùng mặt (vd `B0.9` trong `B1.8`) → giữ lại ở độ sâu nông (`_find_steps`). **Ngoại lệ**: nét nông trùng khít hốc sâu (cùng đường bao vẽ lại ở layer phay tiếp, vd lỗ Ø4 ở `F1.2+1.1--2.3` và `F1.2+1.1+2.1--4.4`) → không phải bậc, phay hết độ sâu lớn.

Nét cắt chéo nhau mà không chứa nhau (cùng cấp) → gộp thành một vùng phay.

## Vì sao làm vậy
Người vẽ không đánh dấu "ngoài/trong" – họ vẽ đường rồi đặt layer theo độ sâu. Quy tắc cấp chẵn/lẻ cho đúng ý họ ở cả bậc 1, 2, 3 nét và đảo; nét viền thì người đọc bản vẽ luôn hiểu là "hạ bậc phần rìa"; nét bao to hơn phôi là thói quen để dao phay sạch mép. Từ khoá trên tên layer chỉ để *gợi ý* khi hình học mơ hồ, không được ghi đè lên hình học rõ ràng.

## Sai lầm đã gặp (đừng lặp lại)
- **Lọc nét theo "giao với phôi"** đã bỏ mất nét bao trùm phôi → 4 đảo chỉ còn 1 (file 10-12, layer `F1.5 VIEN`). Nay `inside()` trong `analyze()` giữ cả nét kín chứa phôi.
- **Ép `VIEN` lấy nét lớn nhất làm viền** dù nét đó chỉ là một đảo → các đảo khác bị phay mất. Nay `_decide_rims()` kiểm tra nét lớn nhất trước.
- **Bậc trùng khít** làm lỗ 4.4 chỉ sâu 2.3 (file test6). Nay `_find_steps()` bỏ qua nét nông trùng khít hốc sâu.

## Cách chẩn đoán khi người dùng báo "phay sai / mất đảo / không đủ sâu"
1. Đếm entity thô trên layer (`doc.modelspace()`, theo `e.dxf.layer`) so với `model.polys[layer]`: thiếu nét = bị lọc sai.
2. In `bounds`/`area` từng polygon, so với `model.plate.bounds` – nét to hơn phôi, nét trùng nét layer khác.
3. Xem `model._rim[layer]`, `model.steps` và các Issue `info` (viền, bao trùm phôi).
4. Kiểm tra bằng `depth_at(x, y, mặt)` tại điểm trên **phần đảo không bị THR khoét** (`poly.difference(regions['THR']).representative_point()`), không dùng tâm (hay trùng lỗ thủng → `inf`).
5. Kiểm tra diện tích: `regions[layer].area` = nét ngoài − tổng đảo.

## Nơi cài đặt (repo Jig2D3D)
- `jig2d3d/core/model.py`: `analyze()` (hàm `inside()` lọc nét), `nest_groups()` (cấp lồng, đảo), `nested_region()` (vùng phay), `_is_rim()` + `_decide_rims()` (nét viền), `_find_steps()` (bậc), `path_rule()` (vát tự lấy độ sâu mép).
- `jig2d3d/core/step.py` `_layer_solids()` dùng chính `nest_groups` để STEP khớp với mô hình lưới – sửa một nơi phải sửa cả hai.

## Khi sửa logic
1. Thêm test trong `tests/test_core.py` bằng DXF tự dựng (`rect()`, `tmp_path`) – mỗi quy tắc một khẳng định `depth_at(...)` và/hoặc thể tích `_vol()`. Xác nhận test **hỏng với code cũ** (`git stash push <file>`), đạt với code mới.
2. `python -m pytest -q tests` phải đạt hết.
3. Đối chiếu thể tích 3D trước/sau sửa trên mọi DXF người dùng đã gửi trong phiên (để trong scratchpad, **không commit vào repo – repo công khai**). Mốc hiện tại: test6 ≈ 54841.8 mm³, 10-12 (vát C2.8) ≈ 879212.0 mm³, 10-12 (đảo F1.5) ≈ 3036.8 mm³. Thể tích đổi ở file không liên quan thì phải nói rõ với người dùng.
4. Mọi thông báo `Issue` mới phải có bản dịch 中文 trong `jig2d3d/i18n.py` (`PATTERNS`).
5. Cập nhật README (quy ước tên layer / quy tắc nét kín) và skill này.
6. Commit + đẩy theo quy trình trong `CLAUDE.md` (tự gộp vào nhánh chính, không hỏi).
