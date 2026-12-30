"""Bản dịch 中文 cho phần mô phỏng hàn sóng (core/wave_geo.py, core/wave_cfd.py, ui/wave_dialog.py)."""

ZH_HAN_SONG = {
    "Hàn sóng":
        "波峰焊",
    "Mô phỏng khả năng lên thiếc của jig hàn sóng: đánh giá ngay cả jig, mô phỏng dòng thiếc từng cửa hàn":
        "模拟波峰焊治具的上锡能力：快速检查整个治具，并模拟单个焊接窗口的锡流",
    "Mô phỏng hàn sóng":
        "波峰焊模拟",
    "1. Chọn STEP jig...":
        "1. 选择治具 STEP...",
    "2. Chọn STEP PCB có linh kiện...":
        "2. 选择带元件的 PCB STEP...",
    "Không bắt buộc. PCB nằm ngang, mặt hàn quay xuống (-Z); phần mềm tự đặt vào hốc jig.":
        "可选。PCB 水平放置，焊接面朝下 (-Z)；软件自动放入治具槽。",
    "Jig: đáy jig phải nằm ở phía dưới (Z nhỏ).":
        "治具：底面必须在下方（Z 较小）。",
    "Mức thiếc tính từ đáy jig. Mặc định = mặt dưới PCB + 2/3 chiều dày PCB 1.6 mm.":
        "从治具底面算起的锡面高度。默认 = PCB 底面 + 1.6 mm 板厚的 2/3。",
    " m/phút":
        " m/min",
    "Chỉ dùng cho mô phỏng dòng thiếc. Thường dùng 0.8 – 1.5 m/phút.":
        "仅用于锡流模拟。常用 0.8 – 1.5 m/min。",
    "Hướng jig chạy qua sóng theo trục của file STEP. Chỉ dùng cho mô phỏng dòng thiếc.":
        "治具过波峰的方向（按 STEP 文件坐标轴）。仅用于锡流模拟。",
    "Độ ngập (từ đáy jig)":
        "浸锡高度（从治具底面）",
    "Tốc độ băng tải":
        "传送带速度",
    "Hướng jig chạy":
        "治具运行方向",
    "Cửa hàn":
        "焊接窗口",
    "Diện tích":
        "面积",
    "Đánh giá":
        "评估",
    "Chắc lên thiếc":
        "确定上锡率",
    "Mô phỏng":
        "模拟",
    "Chân":
        "引脚",
    "Đạt":
        "合格",
    "Cần xem":
        "需检查",
    "Nguy cơ":
        "有风险",
    "PCB có lỗ thoát khí trong cửa hàn":
        "焊接窗口内 PCB 有排气孔",
    "Lỗ chân linh kiện cho khí thoát lên. Bỏ tích = PCB kín, khí bị nhốt trong cửa (trường hợp xấu nhất).":
        "元件引脚孔可排气。取消勾选 = PCB 密封，气体困在窗口内（最坏情况）。",
    "Mô phỏng dòng thiếc cửa đang chọn":
        "模拟所选窗口的锡流",
    "Dừng":
        "停止",
    "Kết quả để tham khảo, chưa đối chiếu với jig hàn thật. Không dùng thay cho hàn thử.":
        "结果仅供参考，尚未与实际焊接对照，不能代替试焊。",
    "Hiện kết quả đánh giá ngay":
        "显示快速检查结果",
    "Hiện kết quả mô phỏng dòng thiếc (cửa đã chạy)":
        "显示锡流模拟结果（已运行的窗口）",
    "Chọn STEP jig":
        "选择治具 STEP",
    "Chọn STEP PCB":
        "选择 PCB STEP",
    "Đang đọc jig và tìm cửa hàn...":
        "正在读取治具并查找焊接窗口...",
    "Jig: {n} – {k} cửa hàn. Chưa có PCB: đánh giá theo mặt PCB phẳng.":
        "治具：{n} – {k} 个焊接窗口。尚无 PCB：按平板评估。",
    "Đang đọc PCB và đặt vào jig...":
        "正在读取 PCB 并放入治具...",
    "PCB: {n} – khớp hốc {f}%, {k} chân nằm trong cửa hàn.":
        "PCB：{n} – 与槽吻合 {f}%，{k} 个引脚在焊接窗口内。",
    "PCB chỉ khớp hốc jig {f}%: có thể sai file hoặc PCB đang lật mặt. Các hốc không khớp thì không gán chân linh kiện.":
        "PCB 与治具槽仅吻合 {f}%：可能文件错误或 PCB 反面。不吻合的槽不分配引脚。",
    "Đang tính...":
        "正在计算...",
    "Đang kiểm tra OpenFOAM...":
        "正在检查 OpenFOAM...",
    "Chưa cài OpenFOAM. Đóng phần mềm, chạy file cai_openfoam.bat trong thư mục phần mềm rồi mở lại.":
        "尚未安装 OpenFOAM。请关闭软件，运行软件目录中的 cai_openfoam.bat 后重新打开。",
    "Chưa cài OpenFOAM (không tìm thấy lệnh interFoam).":
        "尚未安装 OpenFOAM（找不到 interFoam 命令）。",
    "Đang tạo lưới mô phỏng...":
        "正在生成模拟网格...",
    "{w}: lưới {c} mm, {n} ô, ước tính {m} phút.":
        "{w}：网格 {c} mm，{n} 个单元，预计 {m} 分钟。",
    "Còn khoảng {m} phút.":
        "约剩 {m} 分钟。",
    "Mô phỏng không chạy xong: {e}":
        "模拟未完成：{e}",
    "{w}: mô phỏng xong. Thiếc chạm {t}% dải PCB 3 mm sát thành, lấp đầy {f}% cửa hàn.":
        "{w}：模拟完成。锡接触靠壁 3 mm 带状 PCB 面的 {t}%，填充 {f}% 的窗口。",
    "Đang dừng mô phỏng...":
        "正在停止模拟...",
    "Đã dừng mô phỏng.":
        "模拟已停止。",
    "Mô phỏng đang chạy. Dừng và đóng cửa sổ?":
        "模拟正在运行。停止并关闭窗口？",
    "Không tìm thấy tấm đáy jig nằm ngang trong file STEP.":
        "STEP 文件中找不到水平的治具底板。",
    "Không tìm thấy cửa hàn nào trên tấm đáy jig.":
        "治具底板上找不到焊接窗口。",
    "Không tìm thấy bo mạch nằm ngang trong file STEP PCB.":
        "PCB STEP 文件中找不到水平的电路板。",
    "Độ ngập hoặc tốc độ không hợp lệ.":
        "浸锡高度或速度无效。",
    "Mô phỏng dừng giữa chừng.":
        "模拟中途停止。",
    "Mô phỏng không có kết quả.":
        "模拟没有结果。",
    "Kết quả mô phỏng không khớp lưới.":
        "模拟结果与网格不匹配。",
    "Phần dải 3 mm sát thành cửa mà thiếc vẫn tới được cả khi sóng thấp hơn 0.5 mm và vách jig đẩy thiếc mạnh hơn.":
        "窗口靠壁 3 mm 带状区域中，即使波峰低 0.5 mm 且治具壁排斥锡更强，锡仍能到达的比例。",
    "{w}: rộng {a} mm, sâu {b} mm tới PCB.":
        "{w}：宽 {a} mm，到 PCB 深 {b} mm。",
    "Dễ lên thiếc.":
        "容易上锡。",
    "Thiếc không vào tới PCB.":
        "锡到不了 PCB。",
    "Mức sóng sát giới hạn: sóng thấp đi một chút là thiếc không tới.":
        "波峰高度接近极限：波峰稍低锡就到不了。",
    "Cửa hẹp so với chiều sâu: nên mở rộng cửa.":
        "窗口相对深度太窄：建议加宽窗口。",
    "Có góc / khe hẹp thiếc khó vào.":
        "有锡难以进入的窄角 / 窄缝。",
    "PCB kín, khí dễ bị kẹt trong cửa.":
        "PCB 密封，气体容易困在窗口内。",
    "Có chân cách thành cửa dưới 2.5 mm.":
        "有引脚距窗口壁不足 2.5 mm。",
    "chắc lên thiếc":
        "确定上锡",
    "chưa chắc":
        "不确定",
    "thiếc không tới":
        "锡不到",
}
