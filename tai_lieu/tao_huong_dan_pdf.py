"""Sinh file PDF hướng dẫn sử dụng Jig 2D → 3D (Tiếng Việt + 中文) và quy tắc đặt tên block / layer.

Chạy:  python tai_lieu/tao_huong_dan_pdf.py
Cần Microsoft Edge hoặc Chrome (in HTML ra PDF, không cần cài thêm thư viện).
Khi đổi quy tắc trong README.md thì sửa nội dung ở đây rồi chạy lại.
"""
from __future__ import annotations

import html
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "Huong_dan_su_dung_Jig2D3D_VI_ZH.pdf"
HTML = HERE / "_huong_dan.html"

BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]


def e(s: str) -> str:
    """Thoát HTML, `x` -> <code>x</code>."""
    s = html.escape(s, quote=False)
    out, parts = [], s.split("`")
    for i, p in enumerate(parts):
        out.append(f"<code>{p}</code>" if i % 2 else p)
    return "".join(out)


def para(t): return f"<p>{e(t)}</p>"
def bullets(items): return "<ul>" + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>"
def steps(items): return "<ol>" + "".join(f"<li>{e(i)}</li>" for i in items) + "</ol>"
def note(t): return f'<div class="note">{e(t)}</div>'
def warn(t): return f'<div class="warn">{e(t)}</div>'


def table(head, rows, widths=None):
    h = "".join(f"<th>{e(c)}</th>" for c in head)
    r = "".join("<tr>" + "".join(f"<td>{e(c)}</td>" for c in row) + "</tr>" for row in rows)
    cg = ""
    if widths:
        cg = "<colgroup>" + "".join(f'<col style="width:{w}%">' for w in widths) + "</colgroup>"
    return f"<table>{cg}<thead><tr>{h}</tr></thead><tbody>{r}</tbody></table>"


# =========================================================================== TIẾNG VIỆT
def vi() -> list[tuple[str, str]]:
    S = []
    S.append(("1. Giới thiệu", para(
        "Jig 2D → 3D là phần mềm Windows đọc bản vẽ jig SMT / hàn sóng dạng DXF, tự nhận dạng loại gia công và độ sâu "
        "theo TÊN LAYER, kiểm tra lỗi bản vẽ (nét hở, thành / đế mỏng, vát…), dựng khối 3D sau gia công và xuất STEP. "
        "Với bản vẽ lắp ghép, phần mềm đọc TÊN BLOCK để biết linh kiện nằm ở độ cao nào, rồi dựng bộ lắp ráp, kiểm tra "
        "va chạm, xuất STEP lắp ráp, bản vẽ lắp ráp PDF và bảng BOM.")
        + note("Điều quan trọng nhất: phần mềm không đọc ý người vẽ mà đọc TÊN. Đặt tên layer / block đúng quy tắc "
               "(mục 5 – 7) thì mọi thứ tự động; đặt sai thì phần mềm báo lỗi hoặc bỏ qua.")))

    S.append(("2. Cài đặt và chạy", steps([
        "Cài Python 3.12 trở lên (tick “Add Python to PATH”).",
        "Bấm đúp `run_windows.bat` trong thư mục phần mềm: lần đầu tự cài thư viện, các lần sau mở thẳng.",
        "Hoặc chạy dòng lệnh: `python run.py [file.dxf]`. Kiểm tra nhanh không mở cửa sổ: `python run.py --selftest`.",
        "Đổi ngôn ngữ ở ô “Ngôn ngữ / 语言” trên thanh công cụ (Tiếng Việt hoặc 中文). Áp dụng ngay, được nhớ cho lần sau; "
        "tên layer trong bản vẽ giữ nguyên.",
    ]) + para("Phím F1 hoặc nút Trợ giúp mở hướng dẫn, bảng quy tắc đặt tên layer / block (có ô tìm kiếm) và hộp thoại "
              "“Đối chiếu tên” để so tên của bản vẽ đang mở với quy tắc.")))

    S.append(("3. Quy trình làm việc cơ bản (1 linh kiện)", steps([
        "Mở DXF: Ctrl+O, kéo thả file vào cửa sổ, chọn từ mục Gần đây, hoặc bấm tên file trong danh sách File vừa mở ở màn hình đầu.",
        "Xem bảng layer bên trái: mỗi layer hiện loại và độ sâu đã nhận dạng. Có thể đổi loại / giá trị trực tiếp, hoặc nhấp "
        "đúp / chuột phải để sửa đầy đủ.",
        "Xem danh sách lỗi: bấm một dòng thì chuyển sang 3D và mũi tên đỏ chỉ đúng vị trí lỗi.",
        "Bấm XUẤT 3D (F6) để dựng mô hình. Bấm lên mô hình để xem độ sâu mặt trước, mặt sau và độ dày còn lại; có mặt cắt, "
        "xuyên suốt, đo khoảng cách, đổi màu, chụp ảnh. Khối lượng hiện ở thanh trạng thái.",
        "Bấm Lưu STEP. Bản vẽ không có dao vát V: STEP chính xác (cung tròn thật). Có dao vát V thì chọn “Đầy đủ vát V” "
        "(đủ chi tiết, file lớn) hoặc “Chính xác” (cung thật, không có vát V).",
        "Sửa bản vẽ trong CAD rồi lưu: phần mềm không tự nạp lại mà hiện thanh “Phát hiện bản vẽ đã bị sửa đổi”; bấm "
        "Cập nhật bản vẽ để đọc lại và dựng lại 3D. CAD phải lưu ra chính file DXF đó (file .dwg thì “Save as” DXF đè lên).",
        "Nút Làm mới (Ctrl+R) đưa phần mềm về trạng thái như lúc mới mở.",
    ]) + para("Mỗi bản vẽ phải có đúng 1 layer PHOI (biên dạng phôi). Bảng layer chỉ hiện layer phôi và các layer gia công "
              "có nét nằm trong phạm vi phôi.")))

    S.append(("4. Điều khiển 3D (giống SolidWorks)", table(
        ["Thao tác", "Tác dụng"],
        [["Chuột giữa kéo", "Xoay quanh tâm mô hình"],
         ["Ctrl + chuột giữa kéo", "Dịch (pan)"],
         ["Shift + chuột giữa kéo", "Phóng / thu"],
         ["Con lăn", "Phóng / thu tại vị trí con trỏ (nút “Đảo chiều lăn” để đổi hướng)"],
         ["Nhấp đúp chuột giữa, hoặc phím F", "Vừa khít khung nhìn"],
         ["Phím mũi tên", "Xoay 15° (giữ Shift: 90°)"],
         ["Chuột trái", "Chọn điểm / đo"],
         ["Nút góc nhìn", "Trên (mặt F), Dưới (mặt B), Trước, Sau, Trái, Phải, ISO; mặc định Trên, chiếu vuông góc; "
                          "bật “Phối cảnh” khi cần"]],
        [34, 66])))

    S.append(("5. Quy tắc đặt tên LAYER", para(
        "Không phân biệt chữ hoa / thường, có dấu hay không dấu (Phôi, Vát, Đảo, Thông đều được). Số thập phân dùng dấu "
        "chấm. Mỗi layer chỉ mang 1 ý nghĩa: phần mềm đọc từ đầu tên, gặp loại nào thì dừng ở đó (vd `B2.0 - C1.5` chỉ "
        "hiểu là B2.0). Ngoại lệ: layer phay F / B được ghi thêm `vat C…` để vát luôn mép phay của chính nó.")
        + table(["Loại", "Mẫu tên", "Ý nghĩa"], [
            ["Phôi (bắt buộc)", "`PHOI 6`, `PHOI6`, `PHOI_6`", "Biên dạng phôi, dày 6 mm. 1 đường kín."],
            ["Phay mặt trước", "`F1.2`", "Phay từ mặt trước xuống sâu 1.2 mm (đường kín)."],
            ["", "`F1.47+2.53--4.0`", "Đã phay 1.47, phay tiếp tới tổng sâu 4.0 (số sau `--`). Cộng sai sẽ bị cảnh báo."],
            ["", "`F1.2+1.1`", "Không ghi tổng thì tự cộng = 2.3."],
            ["", "`F3 VIEN` / `F3 TRONG`", "Ép nét kín lớn sát mép phôi là phay viền ngoài / phay bên trong."],
            ["Phay mặt sau", "`B4.2`, `B1.8+0.3--2.1`, `B2.5 TRONG`", "Như mặt trước nhưng tính từ mặt sau."],
            ["Phay + vát cùng layer", "`B2.0 vat C1.0`, `F1.2 VAT C1`",
             "Phay sâu như thường và vát 45° cạnh C ở mép phay; mọi nét kín của layer đều được vát, kể cả đảo."],
            ["Phay thủng", "`THR` hoặc `THONG`", "Thủng hết chiều dày."],
            ["Phay thủng + vát mép lỗ", "`THR vat C1`, `THR vat C1 BOT`, `THR vat 1.0+C1 BOT`",
             "Số trước `+` là độ sâu mép lỗ tính từ mặt được vát; không ghi = 0. BOT = mặt sau."],
            ["Vát cạnh mặt trước", "`VAT C1`, `VAT 0.5+C1`", "Vát 45° cạnh C tại mép phay; nét vát trùng mép phay hoặc lệch ra ngoài tối đa 1 mm (C tính từ nét vẽ)."],
            ["Vát cạnh mặt sau", "`VAT C1 BOT`, `BOT VAT C1`", "Như trên, ở mặt sau."],
            ["Đảo / chốt giữ lại", "`DAO`, `DAO VAT C0.2`, `DAO VAT C0.2 BOT`", "Đảo giữ lại (không phay); có thể vát đỉnh."],
            ["Dao vát V", "`V90 sau 1.0`, `VAT V60 sau 5`, `BOT V120 sau 3.0`",
             "Vẽ ĐƯỜNG TÂM dao, `sau` là độ sâu mũi dao. Cỡ C chỉ dùng cho dao 90°."],
            ["Khắc laser", "`LASER`, `KHAC…`, `刻字`, `激光`", "Khắc chìm 0.1 mm (chữ TEXT/MTEXT khắc đặc, nét vẽ thành rãnh rộng 0.15)."],
            ["Khung lắp ghép", "`lapghep`", "Hình chữ nhật bao các block lắp ghép."],
            ["Khung xuất bản vẽ", "`xuatbanve`", "Chỉ xuất những gì nằm trong khung."],
            ["Bỏ qua", "tên khác", "Khung, kích thước, ghi chú, hình chiếu… phần mềm bỏ qua."],
        ], [20, 32, 48])
        + note("Layer mạch in Gerber (TOP_…, BOT_…, BOARD_OUTLINE, DRILL, GTL, GKO…) và Defpoints bị bỏ qua hẳn. Muốn "
               "gia công theo layer nào trong số đó thì khai từ khoá ở nút Cài đặt hoặc đổi tên layer.")
        + "<h3>Lưu ý khi đặt tên vát</h3>"
        + bullets([
            "Số trước `+C` là độ sâu của MÉP vát (= độ sâu bậc / hốc nơi có mép), không phải độ sâu lỗ.",
            "Không ghi số trước `+C` mà nét vát nằm trong hốc cùng mặt thì phần mềm tự lấy đáy hốc làm mép vát.",
            "Mỗi cỡ vát / mỗi độ sâu mép khác nhau dùng một layer riêng.",
            "Muốn vát đỉnh đảo đã bị hạ thấp: dùng `VAT <độ sâu>+C…` vẽ trùng biên đảo thay cho `DAO`.",
        ])
        + "<h3>Quy tắc nét kín cùng layer</h3>"
        + bullets([
            "1 đường kín → phay bên trong. 2 lồng nhau → phay giữa. 3 lồng nhau → phay trong cùng và giữa 2 nét ngoài.",
            "1 nét bao nhiều nét con → phay trong nét ngoài, các nét con là ĐẢO giữ lại.",
            "Nét viền (đường kín lớn sát mép phôi, layer F/B) → mặc định phay viền ngoài; ghi `VIEN` / `TRONG` để chỉ định.",
            "Nét kín bao trùm cả phôi (vẽ to hơn phôi) → phay toàn bộ bên trong, các nét con là đảo. Cách vẽ “phay hết mặt, chừa đảo”.",
            "Nét nông nằm gọn trong vùng phay sâu hơn cùng mặt (vd `B0.9` trong `B1.8`) → bậc giữ lại ở độ sâu nông.",
            "Nét trùng khít ở layer nông và layer phay sâu hơn → phay hết độ sâu lớn, không tính là bậc.",
            "Chỉ xét nét nằm trong biên phôi; nét chú thích ở ngoài bị bỏ qua.",
        ])))

    S.append(("6. Quy tắc đặt tên BLOCK (bản vẽ lắp ghép)", para(
        "Vẽ một khung chữ nhật trên layer `lapghep` (hoặc đặt cả khung thành 1 block tên `lapghep`). Trong khung đặt các "
        "BLOCK; mỗi block là 1 linh kiện (nội dung block = bản vẽ linh kiện, có layer `PHOI <dày>` và các layer gia công "
        "như bình thường). Vị trí XY và góc xoay lấy từ chỗ đặt block trong khung; úp / ngửa chỉnh ngay trong nội dung block.")
        + "<h3>Dạng tên chuẩn</h3>"
        + table(["Tên block", "Ý nghĩa", "Ví dụ"], [
            ["`<Mã>_Z<cao>`", "Linh kiện lắp. `<cao>` = mặt trên của block so với mặt trên của jig (mm). 0 = ngang mặt, "
                              "số dương = nhô lên, số ÂM = chìm xuống. Số thập phân dùng dấu chấm.",
             "`KTD002122_Z0`, `KTD002123_Z-10`, `A02_Z5`"],
            ["`<Mã>_BASE`", "Tấm nền, đáy ở z = 0, không ghi chiều cao. Mỗi bộ có đúng 1 BASE.", "`A01_BASE`"],
            ["`<Mã>_CHOT_<cao>`", "Linh kiện dạng trục thẳng đứng; `PHOI <dài>` là chiều dài, `<cao>` là chiều cao đầu chốt "
                                 "so với mặt trên tấm nền.", "`P1_CHOT_5`"],
            ["`lapghep`", "Cả khung lắp ghép đặt thành 1 block.", "`lapghep`"],
            ["`lktc_<tên>_Z<cao>`", "Linh kiện tiêu chuẩn (vít, đai ốc, chốt mua ngoài…): tiền tố `lktc_`. Vào bảng BOM "
                                    "tiêu chuẩn; tiền tố không hiện trong tên.", "`lktc_LOXO_Z-10`"],
            ["`HC_<tên>~<mã hình>~<handle>`", "Block hình chiếu đứng do phần mềm sinh ra (xem mục 8). Không tự đặt, không sửa nội dung.",
             "—"],
        ], [24, 52, 24])
        + "<h3>Quy tắc chi tiết</h3>"
        + bullets([
            "Phần mã bản vẽ được phép chứa dấu `_`; phần mềm đọc từ phải sang trái (chiều cao, rồi vị trí, phần còn lại là mã).",
            "Chiều cao là mặt trên của block so với mặt trên của jig (tấm BASE, điểm cao nhất mặt trước, hốc đã phay không tính). "
            "Linh kiện nằm trên mặt tấm nền thì ghi số bằng chiều dày của nó.",
            "Tên cũ `Mã_Tren1_5`, `Mã_Duoi1_-10`, `A07_Tren1_-0.5` vẫn đọc được; chỉ lấy số chiều cao, số sau Tren / Duoi không còn dùng.",
            "Đuôi tuỳ chọn `_H<cao>` ghi chiều cao của chính linh kiện, vd `lktc_bochotep_Z21_H48`. Chỉ là ghi chú "
            "(hiện kèm tên ở bảng BOM), không đổi vị trí lắp; chiều cao dựng 3D vẫn lấy từ layer PHOI.",
            "Block chỉ khác chiều cao (`GA_Z2`, `GA_Z5`) là CÙNG 1 linh kiện: gộp 1 dòng ở bảng lắp ghép và BOM.",
            "Mã bản vẽ in ra BOM / PDF = tên block bỏ phần đuôi vị trí. Mã dạng `KTDxxxxxx-xx` (KTD + 6 số + -2 số) được sắp "
            "trước và là điều kiện để dùng khung bản vẽ tự động.",
            "Block chèn nhiều lần (vd 4 chốt) chỉ dựng 1 lần.",
            "Block có tự vẽ viền PHOI luôn là 1 linh kiện; block không có viền phôi bị báo lỗi.",
            "Block 3D tạo bằng nút Nhập 3D → block 2D: tên = tên file STEP, có thể thêm đuôi vị trí (vd `_Z-5`); mang đường dẫn "
            "STEP trong XDATA; chỉ dùng được trong khung `lapghep`.",
        ])
        + "<h3>Ví dụ</h3>"
        + para("Base dày 10: `T1_Z5` dày 5 nằm ở z 10→15; `T2_Z0` dày 5 nằm ở 5→10 (mặt trên ngang mặt jig); "
               "`D1_Z-10` dày 4 nằm ở -4→0 (dưới đáy tấm nền).")
        + warn("Tên sai quy tắc (vd `A09`, `A09_Tren`, `A09_Tren0_0`): phần mềm báo lỗi và tạm đặt linh kiện nằm trên mặt tấm "
               "nền. Sửa tên block hoặc chỉnh bằng hình chiếu đứng.")))

    S.append(("7. Các lỗi phần mềm bắt khi lắp ghép", bullets([
        "Thiếu / thừa tấm BASE; block không có viền phôi; đối tượng trong khung không phải block.",
        "Chi tiết LƠ LỬNG (không chạm chi tiết nào) – thường do gõ sai số chiều cao.",
        "Hai chi tiết CHẠM NHAU (thể tích chồng > 2 mm³; chốt xuyên lỗ THR không tính). Bấm dòng lỗi để thu về 0%, bật nhìn xuyên và tô đỏ vùng giao cắt.",
        "Block vắt ngang mép khung `lapghep`: tâm ngoài khung = LỖI (block đó không được tính vào bộ); tâm trong khung nhưng thân lòi ra = cảnh báo (khung quá nhỏ).",
        "Block chèn trùng cùng một chỗ = LỖI (BOM sẽ đếm thừa).",
        "Linh kiện mã `KTD…` chưa ghi thuộc tính `Vật-liệu` trong CAD: cảnh báo.",
        "Hai tấm lắp sát có lỗ tròn lệch tâm > 0,05 mm (lỗ ≤ Ø16): cảnh báo, ghi độ lệch và vị trí.",
    ])))

    S.append(("8. Lắp ghép: nhiều bộ, cụm, chỉnh cao độ, PDF, BOM",
        "<h3>Nhiều bộ trong 1 bản vẽ</h3>"
        + para("Vẽ nhiều khung `lapghep` không chồng nhau thì mỗi khung là 1 bộ riêng, mỗi bộ cần 1 tấm BASE. Ghi chữ ngay "
               "DƯỚI khung để đặt tên bộ (không ghi thì `Bo1`, `Bo2`… theo thứ tự trên → dưới, trái → phải). Cửa sổ xem trước có ô "
               "“Bộ lắp ráp” để chuyển bộ; STEP / PDF xuất cho bộ đang xem. Thiết lập lưu riêng ở `<tên DXF>.<tên bộ>.lapghep.json`.")
        + "<h3>Gom cụm thành block</h3>"
        + para("Trong khung `lapghep` có thể gom nhiều linh kiện thành 1 block cụm, cụm lại nằm trong cụm lớn hơn. Phần mềm tự "
               "mở ra, không cần explode. Tên block cụm đặt tuỳ ý (đừng ghi vị trí lắp); vị trí lắp vẫn ghi ở tên từng block linh kiện.")
        + "<h3>Chỉnh chiều cao bằng hình chiếu đứng</h3>"
        + para("Chiều cao trong tên block chỉ là sơ bộ. Muốn chỉnh bằng mắt:")
        + steps([
            "Trong cửa sổ xem trước bấm Xuất hình chiếu đứng → file DXF, mỗi linh kiện 1 block `HC_<tên>~…`.",
            "Trong CAD chép các block đó vào bản vẽ gốc, NGOÀI khung `lapghep`, rồi kéo linh kiện lên / xuống.",
            "Lưu và bấm Cập nhật bản vẽ (hoặc mở lại bản vẽ gốc).",
        ])
        + bullets([
            "Chiều cao trên hình chiếu LUÔN thắng tên block (đo so với block BASE trong hình chiếu). Vị trí XY và góc xoay luôn theo bản vẽ gốc.",
            "Không sửa nội dung block `HC_`; linh kiện đổi hình thì xuất lại và xoá block cũ.",
        ])
        + "<h3>Cửa sổ xem trước bộ lắp ghép</h3>"
        + bullets([
            "Thanh Mức tách (nổ) theo trục Z; hướng và nấc tự tính theo thứ tự xếp chồng, chốt rút lên trên cùng. Hướng chưa "
            "đúng: chuột phải vào dòng trong bảng → Hướng tách. Mỗi lần mở luôn ở 0%.",
            "Ô Nét cạnh, Khung dây (nhìn xuyên); bỏ tích linh kiện thì ẩn khỏi 3D, khối lượng, PDF và STEP.",
            "Mỗi linh kiện chọn Vật liệu riêng (màu chọn ở thẻ trong tab Linh kiện); cột Tên thay thế được nhớ theo mã linh kiện (`~/.jig2d3d/ten_phu.json`).",
            "Số bộ jig cần sản xuất → cột SL tổng = SL 1 bộ × số bộ. Ba bảng BOM: gia công / tiêu chuẩn (`lktc_`) / bảng phụ (tự thêm tay).",
            "Xuất PDF (góc phải bên dưới): đúng 1 trang A4 dọc, hình trục đo theo mức tách đang chọn, chú thích kèm mã bản vẽ + tên, "
            "bảng thông số (mã, tên, dài × rộng × cao, vật liệu, SL, khối lượng). Xuất STEP không tự xuất kèm PDF.",
            "Xuất BOM Excel: file .xlsx chỉ gồm linh kiện gia công (Mã linh kiện, Vật liệu, Số lượng).",
            "Lưu trạng thái (Ctrl+S): chép mọi thông số đã điền vào `<tên DXF>.trangthai.json`; lần sau mở được hỏi có khôi phục không.",
            "Đổi tên file DXF: mở bản vẽ tên mới thì phần mềm hỏi có dùng lại thông số đã điền ở tên cũ không (cùng thư mục, linh kiện trùng tên).",
            "Mã hạng mục trên PDF: chọn mã KTD trong danh sách hoặc gõ mã khác để in ở tiêu đề PDF. Để trống thì tự lấy mã KTD "
            "có nhiều mã bản vẽ nhất trong bộ.",
            "Đổi thứ tự dòng BOM: nhấn giữ số thứ tự của dòng rồi kéo lên / xuống (hoặc chọn dòng, bấm ▲ Lên / ▼ Xuống). PDF và "
            "Excel in theo thứ tự này. Chuột phải → Trở về thứ tự tự động để bỏ.",
            "Cảnh báo hiện 3 dòng dưới bảng; bấm Phóng to để danh sách chiếm hết bảng bên phải, Thu nhỏ để trở lại.",
            "PDF mặc định in đen trắng; tích ô PDF có màu nếu muốn giữ màu linh kiện.",
            "Thông tin đơn hàng: ngày đặt, ngày giao (in ở đầu PDF).",
        ])))

    S.append(("9. Xuất hàng loạt và khung xuatbanve",
        para("Gộp nhiều linh kiện vào 1 file DXF: mỗi viền phôi ngoài cùng (layer `PHOI <dày>`) là 1 linh kiện. Mở file có >1 "
             "linh kiện, có khung `lapghep` hoặc `xuatbanve` thì phần mềm hỏi có xuất hàng loạt không; hoặc bấm nút Xuất hàng loạt.")
        + bullets([
            "Cửa sổ xem trước: mỗi linh kiện 1 thẻ (hình + ô tích + tên). Viền đỏ = còn lỗi, viền cam = cảnh báo. Có thể Bỏ chọn lỗi để xuất riêng các linh kiện đạt.",
            "Tên file = chữ TEXT/MTEXT ngay DƯỚI viền phôi (tối đa 60 mm hoặc 0.75 chiều cao phôi). Không có chữ thì lấy tên block, "
            "không phải block thì `năm tháng ngày_số thứ tự` (vd `20261210_02`). Tên trùng tự thêm `_2`, `_3`.",
            "Bấm Xuất STEP, chọn thư mục: có khung `lapghep` thì ra 1 file lắp ráp; không có thì mỗi linh kiện đang tích ra 1 file.",
        ])
        + "<h3>Khung `xuatbanve`: chỉ xuất bản vẽ cần</h3>"
        + para("Vẽ 1 hình chữ nhật trên layer `xuatbanve` (hoặc đặt cả khung thành block tên `xuatbanve`) rồi kéo các bản vẽ cần xuất vào trong.")
        + table(["Trường hợp", "Phần mềm xử lý"], [
            ["File có khung", "Chỉ xử lý những gì nằm trong khung; bên ngoài bỏ qua hoàn toàn, kể cả lỗi."],
            ["File không có khung", "Xử lý cả bản vẽ như bình thường."],
            ["Linh kiện vắt ngang mép khung", "Không xuất, có cảnh báo ghi tên để kéo vào hẳn."],
            ["Khung trống", "Báo cho biết, không xuất gì."],
            ["Nhiều khung `xuatbanve`", "Gộp tất cả."],
            ["Bộ lắp ghép", "Kéo cả khung `lapghep` vào trong `xuatbanve`; nằm ngoài thì không dựng (có cảnh báo)."],
        ], [34, 66])))

    S.append(("10. Nhập 3D (STEP) và 3D → bản vẽ 2D",
        "<h3>Nhập 3D → block 2D (linh kiện mua ngoài, có mặt cong)</h3>"
        + steps([
            "Bấm Nhập 3D → block 2D, chọn một hoặc nhiều file .step / .stp.",
            "Cửa sổ chọn hướng: bấm mặt quay sang phải (hướng X), rồi mặt quay ra sau (hướng Y); mặt trên Z tự tính. Linh kiện tròn "
            "(ốc, chốt): bấm một mặt phẳng ở đầu rồi chọn “Mặt đó hướng LÊN / XUỐNG”. Enter sang file tiếp theo; hướng được nhớ.",
            "Lưu file `..._khoi.dxf`, mở trong CAD, chép block vào khung `lapghep`. Tên block = tên file STEP, có thể thêm đuôi vị trí (`_Z-5`).",
            "Dời / xoay / lật block trong CAD thì khối 3D dời theo. Khối 3D lấy ĐÚNG từ file STEP gốc; hình 2D chỉ để đặt vị trí. "
            "Nếu chuyển file STEP đi nơi khác, đặt file cùng tên cạnh bản vẽ lắp ghép.",
        ])
        + "<h3>3D → bản vẽ 2D gia công</h3>"
        + para("Bấm 3D → bản vẽ 2D, chọn file STEP, chọn hướng (mặt trên = mặt trước khi gia công), lưu `..._2d.dxf`. File này mở lại "
               "bằng phần mềm là dựng được 3D.")
        + table(["Trên khối 3D", "Trên bản vẽ"], [
            ["Biên ngoài, chiều dày", "layer `PHOI <dày>`"],
            ["Hốc mặt trước / mặt sau", "`F<sâu>` / `B<sâu>`; cùng độ sâu chung 1 layer"],
            ["Lỗ thủng", "`THR`"],
            ["Vát 45°", "Ghi chung layer phay (`B2 vat C1`); lỗ thủng: `THR vat C1`; trường hợp riêng: `VAT C…`"],
        ], [40, 60])
        + para("Không khôi phục được: tên layer gốc, chữ, kích thước, ghi chú, nét laser, đường dao V; mặt cong và mặt nghiêng khác 45° bị bỏ qua (phần mềm báo số mặt).")))

    S.append(("11. Khung bản vẽ tự động và chi phí 1 bộ",
        para("Các nút Cài đặt khung…, Xuất khung bản vẽ, Xem trước bản vẽ in, Nhập thời gian gia công, Kiểm tra chi phí và cột In hiện đã được bỏ "
             "khỏi cửa sổ xem trước cho gọn.")
        + "<h3>Khung bản vẽ tự động</h3>"
        + steps([
            "Cài đặt khung…: chọn DXF khung mẫu công ty (nét kín layer `khungin` = cửa sổ in; chữ giữ chỗ `mã bản vẽ`, `mã hạng mục`, "
            "`vật liệu`, `phương pháp xử lý`, `số lượng`, `ngày tháng` được thay bằng giá trị).",
            "Tích cột In (chỉ linh kiện có mã `KTDxxxxxx-xx` trong tên block).",
            "Bấm Xuất khung bản vẽ: mỗi dòng BOM 1 khung, xếp 1 hàng theo 2 số cuối của mã; hình 2D tỉ lệ 1:1, scale khung theo các mức. "
            "Chép nội dung vào DXF gốc rồi sửa tiếp.",
            "Xem trước bản vẽ in: xuất PDF cho từng khung có bản vẽ trong DXF gốc vào thư mục `<tên DXF>_banve_pdf`.",
        ])
        + "<h3>Chi phí 1 bộ jig</h3>"
        + bullets([
            "Nhập thời gian gia công: chọn file JSON thời gian do phần mềm gia công xuất; mã khớp mã bản vẽ của block (vd `KTD002200-01`).",
            "Kiểm tra chi phí: bảng từng linh kiện + tổng 1 bộ, nút Xuất báo cáo PDF.",
            "Gia công: Vật liệu = (dài + dư) × (rộng + dư) × dày × khối lượng riêng × đơn giá đ/kg; Gia công = thời gian × đơn giá giờ máy. "
            "Linh kiện tiêu chuẩn `lktc_` / STEP = giá mua trong kho giá. Đơn giá nhập ở Cài đặt → Vật liệu / Chi phí.",
            "Giao diện tiếng Trung: tiền đổi sang CNY theo tỷ giá bán Vietcombank.",
        ])))

    S.append(("12. Bỏ qua báo lỗi, Cài đặt, vật liệu", bullets([
        "Bỏ qua lỗi: chọn dòng (Ctrl / Shift chọn nhiều) rồi bấm Bỏ qua lỗi đã chọn, phím Delete hoặc chuột phải. Lưu ở `<tên DXF>.boqua.json`; bấm Hiện lại lỗi đã bỏ qua để trả lại. Chỉ ẩn báo lỗi, không đổi khối 3D.",
        "Cài đặt → Tên layer / Tên block: tự thêm, sửa, xoá từ khoá nhận dạng (nhiều từ khoá Việt / Trung / Anh cho cùng 1 loại, không cần regex). "
        "Ô Thử tên kiểm tra trực tiếp; khi Lưu, phần mềm chặn từ khoá trùng / rỗng / nằm lọt trong từ khoá khác. Có Khôi phục mặc định, "
        "Xuất ra file…, Nạp từ file… để chép sang máy khác (`~/.jig2d3d/quy_tac_ten.json`).",
        "Cài đặt → Vật liệu: thêm / sửa / xoá vật liệu (tên, khối lượng riêng g/cm³, màu, ghi chú, xử lý bề mặt). Mặc định: nhôm 2.70 · "
        "durostone 1.90 · FR4 1.85 · bakelite 1.40 · thép 7.85 · SUS304 7.93 g/cm³.",
        "Vật liệu mặc định của linh kiện lắp ghép lấy từ thuộc tính `Vật-liệu` của block trong CAD; chọn khác trên bảng thì lưu ở `.lapghep.json`.",
        "Kiểm tra tự động: nét không kín (mũi tên chỉ chỗ hở), nét trùng / tự cắt, đế mỏng (mặc định < 0.6 mm), thành ngang mỏng, hạ bậc–vát mỏng, "
        "bán kính góc trong nhỏ (tuỳ chọn), độ sâu vượt chiều dày phôi, tên layer cộng sai, chữ laser nằm trên vùng phay, nét vát không nằm trên mép phay.",
    ])))
    return S


# =========================================================================== 中文
def zh() -> list[tuple[str, str]]:
    S = []
    S.append(("1. 简介", para(
        "Jig 2D → 3D 是一款 Windows 软件，读取 SMT / 波峰焊治具的 DXF 图纸，按【图层名称】自动识别加工类型和深度，"
        "检查图纸错误（线条未闭合、壁 / 底过薄、倒角等），生成加工后的 3D 实体并导出 STEP。对于装配图，软件按【块名称】"
        "判断零件所处的高度，生成装配体、检查干涉、导出装配 STEP、装配图 PDF 和 BOM 表。")
        + note("最重要的一点：软件读取的是“名称”，而不是人的意图。图层 / 块名称按规则命名（第 5 – 7 节）则一切自动完成；"
               "命名错误则软件报错或忽略。")))

    S.append(("2. 安装与运行", steps([
        "安装 Python 3.12 或更高版本（勾选 “Add Python to PATH”）。",
        "双击软件目录中的 `run_windows.bat`：首次运行自动安装依赖库，之后直接启动。",
        "或使用命令行：`python run.py [file.dxf]`。不开窗口的快速自检：`python run.py --selftest`。",
        "在工具栏的“Ngôn ngữ / 语言”下拉框切换 Tiếng Việt 或 中文。立即生效并记住；图纸中的图层名称保持不变。",
    ]) + para("按 F1 或点击“帮助”按钮，可打开使用说明、图层 / 块命名规则（带搜索框）以及“名称对照”对话框，"
              "用于把当前图纸的名称与规则对照。")))

    S.append(("3. 基本工作流程（单个零件）", steps([
        "打开 DXF：Ctrl+O、把文件拖入窗口，从“最近打开”中选择，或点击起始界面上的“最近打开的文件”。",
        "查看左侧图层表：每个图层显示已识别的类型和深度。可直接修改类型 / 数值，或双击 / 右键打开完整编辑窗口。",
        "查看错误列表：点击某一行即切换到 3D，红色箭头指向错误位置。",
        "点击“生成 3D”（F6）生成模型。点击模型可查看正面深度、背面深度和剩余厚度；还有剖面、透视穿透、测距、换色、截图。"
        "质量显示在状态栏。",
        "点击“保存 STEP”。图纸没有 V 形倒角刀：导出精确 STEP（真圆弧）。有 V 形刀时可选“完整 V 倒角”（细节齐全，文件较大）"
        "或“精确”（真圆弧，但没有 V 倒角）。",
        "在 CAD 中修改并保存图纸：软件不会自动重新读取，而是显示“检测到图纸已被修改”提示条；点击“更新图纸”即重新读取并重建 3D。"
        "CAD 必须保存到同一个 DXF 文件（.dwg 请另存为 DXF 覆盖该文件）。",
        "“重置”（Ctrl+R）使软件恢复到刚打开时的状态。",
    ]) + para("每张图纸必须有且仅有 1 个 PHOI 图层（毛坯轮廓）。图层表只显示毛坯图层，以及在毛坯范围内有线条的加工图层。")))

    S.append(("4. 3D 操作（类似 SolidWorks）", table(
        ["操作", "作用"],
        [["按住鼠标中键拖动", "绕模型中心旋转"],
         ["Ctrl + 中键拖动", "平移"],
         ["Shift + 中键拖动", "缩放"],
         ["滚轮", "以光标位置为中心缩放（“反转滚轮”按钮可改变方向）"],
         ["双击中键，或按 F 键", "适应窗口"],
         ["方向键", "旋转 15°（按住 Shift：90°）"],
         ["鼠标左键", "选点 / 测量"],
         ["视角按钮", "顶（F 面）、底（B 面）、前、后、左、右、ISO；默认“顶”，正交投影；需要时开启“透视”"]],
        [34, 66])))

    S.append(("5. 图层（LAYER）命名规则", para(
        "不区分大小写，也不区分是否带重音符号（Phôi、Vát、Đảo、Thông 均可）。小数用点号。每个图层只表示 1 种含义：软件从名称开头读取，"
        "识别到一种类型即停止（如 `B2.0 - C1.5` 只识别为 B2.0）。例外：F / B 铣削图层可追加 `vat C…`，对自身铣削边缘一并倒角。")
        + table(["类型", "名称示例", "含义"], [
            ["毛坯（必需）", "`PHOI 6`、`PHOI6`、`PHOI_6`", "毛坯轮廓，厚 6 mm。1 条封闭线。"],
            ["正面铣削", "`F1.2`", "从正面向下铣 1.2 mm（封闭线）。"],
            ["", "`F1.47+2.53--4.0`", "已铣 1.47，继续铣到总深 4.0（取 `--` 后的数字）。合计错误会给出警告。"],
            ["", "`F1.2+1.1`", "不写总深则自动相加 = 2.3。"],
            ["", "`F3 VIEN` / `F3 TRONG`", "强制把贴近毛坯边缘的大封闭线视为铣外缘 / 铣内部。"],
            ["背面铣削", "`B4.2`、`B1.8+0.3--2.1`、`B2.5 TRONG`", "与正面相同，从背面算起。"],
            ["铣削 + 倒角同层", "`B2.0 vat C1.0`、`F1.2 VAT C1`",
             "正常铣深，并在铣削边缘倒 45° 角 C；该图层所有封闭线（含岛）都会倒角。"],
            ["铣穿", "`THR` 或 `THONG`", "铣穿整个厚度。"],
            ["铣穿 + 孔口倒角", "`THR vat C1`、`THR vat C1 BOT`、`THR vat 1.0+C1 BOT`",
             "`+` 前的数字是孔边深度（从被倒角的面算起），不写 = 0。BOT = 背面。"],
            ["正面边缘倒角", "`VAT C1`、`VAT 0.5+C1`", "在铣削边缘倒 45° 角 C；倒角线与铣削边缘重合，或向外偏移最多 1 mm（C 从所画的线算起）。"],
            ["背面边缘倒角", "`VAT C1 BOT`、`BOT VAT C1`", "同上，在背面。"],
            ["保留的岛 / 凸台", "`DAO`、`DAO VAT C0.2`、`DAO VAT C0.2 BOT`", "保留的岛（不铣削）；可对岛顶倒角。"],
            ["V 形倒角刀", "`V90 sau 1.0`、`VAT V60 sau 5`、`BOT V120 sau 3.0`",
             "绘制刀心线，`sau` 为刀尖深度。尺寸 C 仅用于 90° 刀。"],
            ["激光刻字", "`LASER`、`KHAC…`、`刻字`、`激光`", "刻深 0.1 mm（TEXT/MTEXT 文字实心刻，线条为宽 0.15 的沟槽）。"],
            ["装配框", "`lapghep`", "包住装配块的矩形框。"],
            ["导出图纸框", "`xuatbanve`", "只导出框内的内容。"],
            ["忽略", "其他名称", "图框、标注、说明、视图等，软件会忽略。"],
        ], [20, 32, 48])
        + note("PCB Gerber 图层（TOP_…、BOT_…、BOARD_OUTLINE、DRILL、GTL、GKO…）以及 Defpoints 会被完全忽略。若要按其中某个图层加工，"
               "请在“设置”按钮中添加关键字，或按规则重命名图层。")
        + "<h3>倒角命名注意事项</h3>"
        + bullets([
            "`+C` 前的数字是倒角【边缘】的深度（= 该边缘所在台阶 / 槽的深度），不是孔的深度。",
            "不写 `+C` 前的数字，且倒角线位于同一面的槽内时，软件自动取槽底作为倒角边缘。",
            "每种倒角尺寸 / 每种边缘深度使用单独的图层。",
            "要对已被降低的岛顶倒角：用与岛边界重合的 `VAT <深度>+C…` 代替 `DAO`。",
        ])
        + "<h3>同一图层内封闭线的规则</h3>"
        + bullets([
            "1 条封闭线 → 铣内部。2 条嵌套 → 铣两线之间。3 条嵌套 → 铣最内部和外两线之间。",
            "1 条线包含多条小线 → 铣外线内部，小线为保留的“岛”。",
            "边缘线（F/B 图层上贴近毛坯边缘的大封闭线）→ 默认铣外缘；写 `VIEN` / `TRONG` 可指定。",
            "封闭线包住整个毛坯（画得比毛坯大）→ 铣内部全部，其中的小线为岛。即“整面铣掉、留岛”的画法。",
            "较浅的线完全位于同一面更深的铣削区内（如 `B1.8` 内的 `B0.9`）→ 在浅深度保留台阶。",
            "浅层与更深铣削层上完全重合的线 → 按较大深度铣穿，不算台阶。",
            "只处理毛坯范围内的线条；毛坯外的注释线条被忽略。",
        ])))

    S.append(("6. 块（BLOCK）命名规则（装配图）", para(
        "在图层 `lapghep` 上画一个矩形框（或把整个框做成名为 `lapghep` 的块）。框内放置【块】；每个块是 1 个零件"
        "（块内容 = 零件图，含 `PHOI <厚度>` 图层和各加工图层）。XY 位置和旋转角取自块在框内的放置位置；翻面直接在块内部调整。")
        + "<h3>标准名称格式</h3>"
        + table(["块名称", "含义", "示例"], [
            ["`<图号>_Z<高度>`", "装配零件。`<高度>` = 块顶面相对治具顶面的高度 (mm)。0 = 齐平，正数 = 凸出，负数 = 下沉。小数用点号。",
             "`KTD002122_Z0`、`KTD002123_Z-10`、`A02_Z5`"],
            ["`<图号>_BASE`", "底板，底面在 z = 0，无需写高度。每套只能有 1 个 BASE。", "`A01_BASE`"],
            ["`<图号>_CHOT_<高度>`", "垂直放置的轴类零件；`PHOI <长度>` 为长度，`<高度>` 为销头相对底板顶面的高度。", "`P1_CHOT_5`"],
            ["`lapghep`", "把整个装配框做成 1 个块。", "`lapghep`"],
            ["`lktc_<名称>_Z<高度>`", "标准件（外购螺钉、螺母、销等）：前缀 `lktc_`。进入标准件 BOM；名称中不显示前缀。", "`lktc_LOXO_Z-10`"],
            ["`HC_<名称>~<图形码>~<handle>`", "由软件生成的主视图块（见第 8 节）。不要自己命名，也不要修改内容。", "—"],
        ], [24, 52, 24])
        + "<h3>详细规则</h3>"
        + bullets([
            "图号中允许包含 `_`；软件从右向左读取（先高度，再位置，其余为图号）。",
            "高度是块顶面相对治具顶面（BASE 底板，正面最高点，已铣的槽不计）。零件放在底板表面上时，写其自身厚度。",
            "旧名称 `图号_Tren1_5`、`图号_Duoi1_-10`、`A07_Tren1_-0.5` 仍可读取；只取高度数字，Tren / Duoi 后的数字不再使用。",
            "可选后缀 `_H<高度>` 表示零件自身高度，如 `lktc_bochotep_Z21_H48`。仅作备注（显示在 BOM 名称中），不改变装配位置；"
            "3D 高度仍取自 PHOI 图层。",
            "仅高度不同的块（`GA_Z2`、`GA_Z5`）是【同一个】零件：在装配表和 BOM 中合并为 1 行。",
            "BOM / PDF 中的图号 = 块名称去掉位置后缀。`KTDxxxxxx-xx` 形式（KTD + 6 位数字 + - + 2 位数字）排在前面，也是使用自动图框的条件。",
            "多次插入的块（如 4 个销）只生成 1 次。",
            "自带 PHOI 轮廓的块始终是 1 个零件；没有毛坯轮廓的块会报错。",
            "“导入 3D → 2D 块”生成的 3D 块：名称 = STEP 文件名，可加位置后缀（如 `_Z-5`）；XDATA 中保存 STEP 路径；只能用于 `lapghep` 框内。",
        ])
        + "<h3>示例</h3>"
        + para("底板厚 10：`T1_Z5` 厚 5，位于 z 10→15；`T2_Z0` 厚 5，位于 5→10（顶面与治具面齐平）；`D1_Z-10` 厚 4，位于 -4→0（底板下方）。")
        + warn("名称不合规则（如 `A09`、`A09_Tren`、`A09_Tren0_0`）：软件报错，并暂时把零件放在底板表面上。请修改块名称，或用主视图调整。")))

    S.append(("7. 装配时软件会检查的错误", bullets([
        "缺少 / 多出 BASE 底板；块没有毛坯轮廓；框内对象不是块。",
        "零件“悬空”（不接触任何零件）——通常是高度数字输错。",
        "两个零件【相互接触】（重叠体积 > 2 mm³；销穿过 THR 通孔不计）。点击错误行可收拢到 0%，开启透视并把相交区域标红。",
        "块跨越 `lapghep` 框边缘：中心在框外 = 错误（该块不计入本套）；中心在框内但块体伸出 = 警告（框太小）。",
        "同一位置重复插入块 = 错误（BOM 会多算）。",
        "`KTD…` 编号的零件在 CAD 中未填写 `Vật-liệu`（材料）属性：警告。",
        "两块紧贴的板，圆孔（≤ Ø16）中心偏差 > 0.05 mm：警告，并给出偏差和位置。",
    ])))

    S.append(("8. 装配：多套、成组、调整高度、PDF、BOM",
        "<h3>一张图纸多套装配</h3>"
        + para("画多个互不重叠的 `lapghep` 框，则每个框是 1 套独立装配，每套都要有 1 个 BASE。在框【下方】写文字作为该套名称"
               "（不写则按从上到下、从左到右命名 `Bo1`、`Bo2`…）。预览窗口的“装配套”下拉框用于切换；STEP / PDF 针对当前查看的套导出。"
               "设置单独保存在 `<DXF 名>.<套名>.lapghep.json`。")
        + "<h3>把零件成组为块</h3>"
        + para("在 `lapghep` 框内可把多个零件组成 1 个“组块”，组块还可以嵌套在更大的组块中。软件自动展开，无需 explode。"
               "组块名称随意（不要写装配位置）；装配位置仍写在各零件块的名称上。")
        + "<h3>用主视图调整高度</h3>"
        + para("块名称中的高度只是初步值。若想目测调整：")
        + steps([
            "在预览窗口点击“导出主视图”→ 得到 DXF 文件，每个零件 1 个块 `HC_<名称>~…`。",
            "在 CAD 中把这些块复制到原图纸的 `lapghep` 框【之外】，上下拖动零件。",
            "保存并点击“更新图纸”（或重新打开原图纸）。",
        ])
        + bullets([
            "主视图上的高度【始终优先】于块名称（相对主视图中 BASE 块测量）。XY 位置和旋转角始终以原图纸为准。",
            "不要修改 `HC_` 块的内容；零件外形变化后请重新导出并删除旧块。",
        ])
        + "<h3>装配预览窗口</h3>"
        + bullets([
            "“分离程度”滑块沿 Z 轴爆炸；方向和层级按叠放顺序自动计算，销向上抽出。方向不对：右键点击表中该行 → 分离方向。每次打开都是 0%。",
            "“边线”、“线框（透视）”选项；取消勾选的零件从 3D、质量、PDF 和 STEP 中隐藏。",
            "每个零件可单独选择材料（颜色在“零件”选项卡的卡片上选择）；“替换名称”列按零件图号记忆（`~/.jig2d3d/ten_phu.json`）。",
            "“需生产套数”→ 总数量列 = 单套数量 × 套数。三个 BOM 表：加工件 / 标准件（`lktc_`）/ 附加表（手动添加）。",
            "导出 PDF（右下角）：恰好 1 页 A4 竖版，轴测图按所选分离程度，标注含图号 + 名称，参数表（图号、名称、长 × 宽 × 高、材料、数量、重量）。"
            "导出 STEP 时不再自动导出 PDF。",
            "导出 BOM Excel：.xlsx 文件，仅含加工件（零件编号、材料、数量）。",
            "保存状态（Ctrl+S）：把已填写的全部参数保存到 `<DXF 名>.trangthai.json`；下次打开时询问是否恢复。",
            "DXF 改名后：打开新文件名的图纸时，软件会询问是否沿用旧文件名下已填写的参数（同一文件夹，零件名称相同）。",
            "PDF 上的项目编号：从列表选择 KTD 编号或输入其他编号，打印在 PDF 标题中。留空则自动取本套中图号最多的 KTD 编号。",
            "调整 BOM 行顺序：按住行序号上下拖动（或选中行后点 ▲ 上移 / ▼ 下移）。PDF 和 Excel 按此顺序输出。右键 → 恢复自动顺序 可取消。",
            "警告在表格下方显示 3 行；点击“放大”可占满右侧面板，“收起”恢复。",
            "PDF 默认黑白；如需保留零件颜色，请勾选“彩色 PDF”。",
            "订单信息：下单日期、交货日期（打印在 PDF 页头）。",
        ])))

    S.append(("9. 批量导出与 xuatbanve 框",
        para("把多个零件合并在 1 个 DXF 中：每个最外层毛坯轮廓（图层 `PHOI <厚度>`）算 1 个零件。打开含多个零件、`lapghep` 框或 `xuatbanve` 框的文件时，"
             "软件询问是否批量导出；也可直接点击“批量导出”按钮。")
        + bullets([
            "预览窗口：每个零件一张卡片（图 + 勾选框 + 名称）。红框 = 仍有错误，橙框 = 有警告。可“取消选择有错误者”，只导出合格零件。",
            "文件名 = 毛坯轮廓正【下方】的 TEXT/MTEXT 文字（最远 60 mm 或毛坯高度的 0.75）。没有文字则取块名称；不是块则用 `年月日_序号`（如 `20261210_02`）。重名自动加 `_2`、`_3`。",
            "点击“导出 STEP”，选择文件夹：有 `lapghep` 框时导出 1 个装配文件；没有时每个已勾选零件导出 1 个文件。",
        ])
        + "<h3>`xuatbanve` 框：只导出需要的图纸</h3>"
        + para("在图层 `xuatbanve` 上画 1 个矩形（或把整个框做成名为 `xuatbanve` 的块），再把需要导出的图纸拖入框内。")
        + table(["情况", "软件处理"], [
            ["文件有框", "只处理框内内容；框外完全忽略，包括错误。"],
            ["文件没有框", "按正常方式处理整张图纸。"],
            ["零件跨越框边缘", "不导出，并警告（写出名称），请完全拖入框内。"],
            ["框内为空", "提示后不导出任何内容。"],
            ["多个 `xuatbanve` 框", "全部合并。"],
            ["装配套", "把整个 `lapghep` 框拖入 `xuatbanve` 内；在框外则不生成（有警告）。"],
        ], [34, 66])))

    S.append(("10. 导入 3D (STEP) 与 3D → 2D 图纸",
        "<h3>导入 3D → 2D 块（外购、带曲面的零件）</h3>"
        + steps([
            "点击“导入 3D → 2D 块”，选择一个或多个 .step / .stp 文件。",
            "方向选择窗口：先点击朝右的面（X 方向），再点击朝后的面（Y 方向）；顶面 Z 自动计算。圆形零件（螺钉、销）："
            "点击端部的一个平面，再选“该面朝上 / 朝下”。按 Enter 切换到下一个文件；方向会被记住。",
            "保存为 `..._khoi.dxf`，在 CAD 中打开，把块复制到 `lapghep` 框内。块名称 = STEP 文件名，可加位置后缀（`_Z-5`）。",
            "在 CAD 中移动 / 旋转 / 翻转块，3D 实体随之移动。3D 实体【严格取自】原 STEP 文件；2D 图形只用于定位。"
            "若 STEP 文件移动了位置，请把同名文件放在装配图旁边。",
        ])
        + "<h3>3D → 加工 2D 图纸</h3>"
        + para("点击“3D → 2D 图纸”，选择 STEP 文件，选择方向（顶面 = 加工时的正面），保存 `..._2d.dxf`。该文件用本软件重新打开即可生成 3D。")
        + table(["3D 实体上", "图纸上"], [
            ["外轮廓、厚度", "图层 `PHOI <厚度>`"],
            ["正面 / 背面槽", "`F<深度>` / `B<深度>`；相同深度共用 1 个图层"],
            ["通孔", "`THR`"],
            ["45° 倒角", "写在铣削图层中（`B2 vat C1`）；通孔：`THR vat C1`；特殊情况：`VAT C…`"],
        ], [40, 60])
        + para("无法恢复：原图层名称、文字、标注、说明、激光线条、V 刀路径；曲面和非 45° 斜面被忽略（软件会报告面数）。")))

    S.append(("11. 自动图框与单套成本",
        para("为简化界面，“图框设置…”“导出图框”“预览打印图纸”“导入加工时间”“成本核算”按钮和“打印”列已从预览窗口移除。")
        + "<h3>自动图框</h3>"
        + steps([
            "图框设置…：选择公司的图框模板 DXF（图层 `khungin` 的封闭线 = 打印窗口；占位文字 `mã bản vẽ`、`mã hạng mục`、"
            "`vật liệu`、`phương pháp xử lý`、`số lượng`、`ngày tháng` 会被替换为实际值）。",
            "勾选“打印”列（仅块名称含 `KTDxxxxxx-xx` 编号的零件可勾选）。",
            "点击“导出图框”：每个 BOM 行 1 个图框，按图号末两位排成 1 行；2D 图形 1:1，图框按档位缩放。把内容复制回原 DXF 再继续修改。",
            "打印预览：为原 DXF 中已有零件图的每个图框导出 PDF，放入文件夹 `<DXF 名>_banve_pdf`。",
        ])
        + "<h3>单套治具成本</h3>"
        + bullets([
            "导入加工时间：选择加工软件导出的时间 JSON；编号需与块的图号一致（如 `KTD002200-01`）。",
            "成本核算：逐个零件列表 + 单套合计，可“导出 PDF 报告”。",
            "加工件：材料费 = (长 + 余量) × (宽 + 余量) × 厚 × 密度 × 单价(đ/kg)；加工费 = 时间 × 机时单价。标准件 `lktc_` / STEP = 价格库中的采购价。"
            "单价在 设置 → 材料 / 成本 中输入。",
            "中文界面：金额按 Vietcombank 的 CNY 卖出汇率折算为人民币。",
        ])))

    S.append(("12. 忽略错误、设置、材料", bullets([
        "忽略错误：选择行（Ctrl / Shift 多选），点击“忽略所选错误”、按 Delete 键或右键。保存在 `<DXF 名>.boqua.json`；“重新显示已忽略的错误”可恢复。只隐藏提示，不改变 3D 实体。",
        "设置 → 图层名称 / 块名称：自行添加、修改、删除识别关键字（同一类型可有多个越 / 中 / 英同义词，无需正则）。“试名称”框实时检验；保存时软件会拦截重复 / 空 / "
        "被其他关键字包含的关键字。有“恢复默认”、“导出到文件…”、“从文件导入…”，便于复制到其他电脑（`~/.jig2d3d/quy_tac_ten.json`）。",
        "设置 → 材料：添加 / 修改 / 删除材料（名称、密度 g/cm³、颜色、备注、表面处理）。默认：铝 2.70 · durostone 1.90 · FR4 1.85 · 电木 1.40 · 钢 7.85 · SUS304 7.93 g/cm³。",
        "装配零件的默认材料取自 CAD 中块的 `Vật-liệu` 属性；在表中另选则保存在 `.lapghep.json`。",
        "自动检查：线条未闭合（箭头指出缺口）、线条重复 / 自相交、底过薄（默认 < 0.6 mm）、横向壁过薄、台阶–倒角过薄、内角半径过小（可选）、"
        "深度超过毛坯厚度、图层名称合计错误、激光文字落在铣削区、倒角线不在铣削边缘上。",
    ])))
    return S


CSS = """
@page { size: A4; margin: 16mm 14mm 16mm 14mm; }
* { box-sizing: border-box; }
body { font-family: 'Segoe UI','Microsoft YaHei','Arial',sans-serif; font-size: 10pt; line-height: 1.5; color: #1d2733; }
body.zh { font-family: 'Microsoft YaHei','Segoe UI',sans-serif; font-size: 9.8pt; }
h1 { font-size: 24pt; margin: 0 0 4pt; color: #0b3d6e; }
h2 { font-size: 14pt; color: #fff; background: #0b3d6e; padding: 4pt 8pt; margin: 18pt 0 8pt; border-radius: 3pt; page-break-after: avoid; }
h3 { font-size: 11pt; color: #0b3d6e; margin: 12pt 0 4pt; border-bottom: 1px solid #b8c7d9; padding-bottom: 2pt; page-break-after: avoid; }
p { margin: 4pt 0 6pt; }
ul, ol { margin: 4pt 0 8pt; padding-left: 18pt; }
li { margin: 2pt 0; }
code { font-family: Consolas,'Courier New',monospace; font-size: 9pt; background: #eef2f7; border: 1px solid #d5dde8; border-radius: 2pt; padding: 0 2pt; color: #8a2b00; }
table { width: 100%; border-collapse: collapse; margin: 6pt 0 10pt; font-size: 9pt; }
th { background: #dce7f3; text-align: left; padding: 3pt 5pt; border: 1px solid #a9bbd0; }
td { padding: 3pt 5pt; border: 1px solid #c4d0de; vertical-align: top; }
tr { page-break-inside: avoid; }
tbody tr:nth-child(even) td { background: #f6f9fc; }
.note { background: #eaf5ea; border-left: 4px solid #3a9a4a; padding: 5pt 8pt; margin: 6pt 0; }
.warn { background: #fff3e0; border-left: 4px solid #e08a00; padding: 5pt 8pt; margin: 6pt 0; }
.cover { text-align: center; padding-top: 70mm; page-break-after: always; }
.cover .sub { font-size: 14pt; color: #44566c; margin-top: 6pt; }
.cover .ver { margin-top: 40pt; color: #6b7a8c; font-size: 10pt; }
.part { page-break-before: always; }
.part-title { font-size: 20pt; color: #0b3d6e; border-bottom: 3px solid #0b3d6e; padding-bottom: 4pt; margin-bottom: 10pt; }
.toc { page-break-after: always; }
.toc li { margin: 3pt 0; }
"""


def build_html() -> str:
    v, z = vi(), zh()
    toc_v = "".join(f"<li>{e(t)}</li>" for t, _ in v)
    toc_z = "".join(f"<li>{e(t)}</li>" for t, _ in z)
    parts = [f"<html><head><meta charset='utf-8'><style>{CSS}</style></head><body>"]
    parts.append(
        "<div class='cover'><h1>Jig 2D → 3D</h1>"
        "<div class='sub'>Hướng dẫn sử dụng &amp; Quy tắc đặt tên block / layer</div>"
        "<div class='sub' style='font-family:Microsoft YaHei'>使用说明 &amp; 块 / 图层命名规则</div>"
        "<div class='ver'>Tiếng Việt (phần 1) · 中文 (第 2 部分)</div></div>")
    parts.append(f"<div class='toc'><h1 style='font-size:18pt'>Mục lục / 目录</h1>"
                 f"<h3>Phần 1 – Tiếng Việt</h3><ul>{toc_v}</ul>"
                 f"<h3 style='font-family:Microsoft YaHei'>第 2 部分 – 中文</h3><ul style='font-family:Microsoft YaHei'>{toc_z}</ul></div>")
    parts.append("<div class='vi'><div class='part-title'>Phần 1 – Hướng dẫn sử dụng (Tiếng Việt)</div>")
    for t, b in v:
        parts.append(f"<h2>{e(t)}</h2>{b}")
    parts.append("</div><div class='part zh'><div class='part-title' style='font-family:Microsoft YaHei'>第 2 部分 – 使用说明（中文）</div>")
    for t, b in z:
        parts.append(f"<h2>{e(t)}</h2>{b}")
    parts.append("</div></body></html>")
    return "\n".join(parts).replace("<div class='part zh'>", "<div class='part zh' style=\"font-family:'Microsoft YaHei','Segoe UI',sans-serif\">")


def main() -> int:
    HTML.write_text(build_html(), encoding="utf-8")
    exe = next((b for b in BROWSERS if Path(b).exists()), None)
    if not exe:
        print("Không tìm thấy Edge / Chrome để in PDF.")
        return 1
    if OUT.exists():
        OUT.unlink()
    subprocess.run([exe, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={OUT}", HTML.as_uri()], check=False, timeout=180)
    if not OUT.exists():
        print("Không tạo được PDF.")
        return 1
    HTML.unlink(missing_ok=True)
    print("Đã tạo:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
