"""Bản dịch 中文 cho phần mô phỏng hàn sóng (core/wave_geo.py, core/wave_cfd.py, ui/wave_dialog.py, ui/wave_pick.py)."""

ZH_HAN_SONG = {
    "Hàn sóng":
        "波峰焊",
    "Mô phỏng khả năng lên thiếc của jig hàn sóng: đánh giá ngay cả jig, mô phỏng dòng thiếc từng cửa hàn":
        "模拟波峰焊治具的上锡能力：快速检查整个治具，并模拟单个焊接窗口的锡流",
    "Mô phỏng hàn sóng":
        "波峰焊模拟",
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
    "Không tìm thấy cửa hàn nào trên tấm đáy jig.":
        "治具底板上找不到焊接窗口。",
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
    "Chọn file STEP bộ jig (có PCB)...":
        "选择整套治具 STEP 文件（含 PCB）...",
    "File 3D cả bộ: jig và PCB đã lắp đúng vị trí, đáy jig ở phía dưới (Z nhỏ).":
        "整套 3D 文件：治具和 PCB 已装配到位，治具底面朝下（Z 较小）。",
    "Chọn lại jig / PCB / cửa hàn":
        "重新选择治具 / PCB / 焊接窗口",
    "Mở file 3D cả bộ, sau đó bấm chọn jig, chọn PCB và khoanh chỗ có cửa hàn.":
        "打开整套 3D 文件，然后点选治具、PCB，并框选焊接窗口位置。",
    "Chọn file STEP bộ jig":
        "选择整套治具 STEP 文件",
    "Đang đọc file 3D...":
        "正在读取 3D 文件...",
    "Đang vẽ hình 3D...":
        "正在绘制 3D...",
    "{n}: {k} linh kiện.":
        "{n}：{k} 个零件。",
    "Đang tìm cửa hàn và chân linh kiện...":
        "正在查找焊接窗口和元件引脚...",
    "PCB đã chọn nằm cách gờ đỡ của jig {g} mm: có thể bấm nhầm linh kiện. Quay lại bước trước để chọn lại.":
        "所选 PCB 距治具支撑台阶 {g} mm：可能点错零件。请返回上一步重新选择。",
    "{n}: {k} cửa hàn. Không có PCB: đánh giá theo mặt PCB phẳng.":
        "{n}：{k} 个焊接窗口。无 PCB：按平板评估。",
    "{n}: {k} cửa hàn, {c} chân linh kiện nằm trong cửa.":
        "{n}：{k} 个焊接窗口，窗口内有 {c} 个元件引脚。",
    "Có hốc trống không vừa PCB đã chọn nên không có chân linh kiện.":
        "有空槽与所选 PCB 不吻合，因此没有元件引脚。",
    "Hốc trống được tính như có cùng PCB.":
        "空槽按装有相同 PCB 计算。",
    "Lưu ý: trong file, mặt dưới PCB lệch gờ đỡ của jig {g} mm; phần mềm tính theo gờ đỡ.":
        "注意：文件中 PCB 底面与治具支撑台阶相差 {g} mm；软件按台阶计算。",
    "Bước 1/3: bấm vào TẤM ĐÁY JIG (tấm có cửa hàn).":
        "步骤 1/3：点击治具底板（有焊接窗口的板）。",
    "Bước 2/3: bấm vào PCB. Bấm lại để bỏ, bấm thêm nếu PCB gồm nhiều linh kiện rời.":
        "步骤 2/3：点击 PCB。再次点击可取消；PCB 由多个零件组成时可继续点选。",
    "Bước 3/3: giữ chuột trái kéo khung quanh từng chỗ có cửa hàn (khoanh được nhiều khung).":
        "步骤 3/3：按住左键在焊接窗口周围拖出方框（可框多处）。",
    "Tiếp tục":
        "继续",
    "Không có PCB":
        "没有 PCB",
    "Xoá khung vừa khoanh":
        "删除刚才的方框",
    "Quay lại bước trước":
        "返回上一步",
    "Hiện lại linh kiện đã ẩn":
        "重新显示已隐藏的零件",
    "Xong, đánh giá":
        "完成并评估",
    "Đang nhìn ngang tấm jig nên không khoanh được. Bấm góc nhìn Dưới rồi khoanh lại.":
        "当前视角与治具平行，无法框选。请点击“下”视图后重试。",
    "{a} và {n} linh kiện khác":
        "{a} 及其他 {n} 个零件",
    "Jig: {j}   |   PCB: {p}   |   Đã khoanh: {n} khung.":
        "治具：{j}   |   PCB：{p}   |   已框选：{n} 处。",
    "Bị che thì bấm chuột phải vào phần che để ẩn, giữ chuột giữa để xoay.":
        "被遮挡时右键点击遮挡零件可隐藏，按住中键可旋转。",
    "Linh kiện chọn làm jig không phải tấm phẳng nằm ngang.":
        "选作治具的零件不是水平平板。",
    "Linh kiện chọn làm PCB không có bo mạch nằm ngang.":
        "选作 PCB 的零件中没有水平的电路板。",
    "PCB đã chọn không nằm trên cửa hàn nào.":
        "所选 PCB 不在任何焊接窗口上方。",
    "Không có lỗ thủng nào nằm trong vùng đã khoanh.":
        "框选区域内没有通孔。",
}
