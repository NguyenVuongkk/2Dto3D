"""Đa ngôn ngữ giao diện: Tiếng Việt (gốc) và 中文 (giản thể).

Mã nguồn viết bằng tiếng Việt; tr(chuỗi_việt) trả về bản dịch khi đang chọn tiếng Trung.
  tr("Mở DXF")                      -> khớp nguyên chuỗi
  tr("Đã lưu: {fn}", fn=path)       -> mẫu có tham số
  tr("Layer 'F2': nét không kín…")  -> thông báo đã định dạng sẵn (khớp theo mẫu ở PATTERNS)
"""
from __future__ import annotations

import re

LANGS = [("vi", "Tiếng Việt"), ("zh", "中文")]
_lang = "vi"


def set_lang(code: str):
    global _lang
    _lang = code if code in dict(LANGS) else "vi"


def get_lang() -> str:
    return _lang


# --------------------------------------------------------------------------- chuỗi cố định / mẫu
ZH = {
    # ---- báo giá pallet hàn sóng
    "{f}: {n} linh kiện ({t} THT, {b} SMD mặt dưới)": "{f}：{n} 个元件（{t} 插件，{b} 底面贴片）",
    "Giá vốn {v} – Đơn giá bán {d} {c}/pallet – Tổng {n} pallet: {t} {c} (máy ≈ {m} phút/pallet)":
        "成本 {v} – 售价 {d} {c}/治具 – 共 {n} 个：{t} {c}（机加工 ≈ {m} 分钟/治具）",
    "Lỗi tính giá: {e}": "报价计算错误：{e}",
    "File đơn giá bị lỗi:\n{e}": "单价文件有误：\n{e}",
    "Báo giá pallet": "过炉治具报价",
    "Báo giá nhanh pallet hàn sóng từ kích thước PCB và file pick & place (chưa cần bản vẽ jig)":
        "根据 PCB 尺寸和贴片坐标文件快速报价过炉治具（无需治具图纸）",
    "Báo giá nhanh pallet hàn sóng": "过炉治具快速报价",
    "Chưa chọn file (nhập tay số linh kiện)": "未选择文件（手动输入元件数量）",
    "Chọn file pick & place…": "选择贴片坐标文件…",
    "Chọn file pick & place": "选择贴片坐标文件",
    "Bỏ file": "移除文件",
    "Tọa độ linh kiện:": "元件坐标：",
    "Dài": "长", "Rộng": "宽", "Dày": "厚",
    "Kích thước PCB/panel:": "PCB/拼板尺寸：",
    "Số board/pallet": "每治具板数", "Số lượng pallet": "治具数量", "Vật liệu": "材料",
    "theo file": "按文件", "mặc định": "默认",
    "Số linh kiện THT": "插件元件数", "Số SMD mặt dưới": "底面贴片数", "Cao SMD dưới": "底面贴片高度",
    "Vát dòng thiếc mặt dưới": "底面导锡倒角", "Có nắp đè linh kiện": "带压盖",
    "Hạng mục": "项目", "Số lượng": "数量", "Đơn vị": "单位", "Đơn giá": "单价", "Thành tiền": "金额",
    "Sửa đơn giá…": "修改单价…",
    "Mở file đơn giá (JSON) của công ty, sửa xong bấm 'Nạp lại đơn giá'": "打开公司单价文件（JSON），修改后点击“重新载入单价”",
    "Nạp lại đơn giá": "重新载入单价", "Xuất CSV (Excel)…": "导出 CSV（Excel）…", "Đóng": "关闭",
    "Giả định / cảnh báo:": "假设 / 警告：", "Lưu báo giá": "保存报价",
    "kg": "kg", "phút": "分钟", "cái": "个",
    "Phay thô (hốc board, cửa sổ, hốc SMD, viền)": "粗铣（放板槽、开窗、避让槽、外形）",
    "Phay tinh biên dạng": "精铣轮廓", "Vát dòng thiếc mặt dưới (dao V)": "底面导锡倒角（V 刀）",
    "Kẹp giữ board": "压板扣", "Lắp ráp, QC, đóng gói": "装配、质检、包装",
    "Vát cạnh / dao V": "倒角 / V 刀",
    "Giá vốn / pallet": "成本 / 治具",
    "Đơn giá bán / pallet": "售价 / 治具",
    "Tổng {n} pallet": "合计 {n} 个治具",
    "Giả định": "假设",
    "Số kẹp giữ board": "压板扣数量",
    "Tính trực tiếp từ bản vẽ DXF đang mở ({f})": "按当前打开的 DXF 图纸直接报价（{f}）",
    "Không ghi được file:\n{e}": "无法写入文件：\n{e}",
    "Đã tự dời gốc tọa độ linh kiện về trong kích thước PCB.": "已自动将元件坐标原点平移至 PCB 尺寸范围内。",
    "Có nắp đè": "带压盖", "Không có nắp đè": "无压盖",
    "Cửa sổ chiếm >60 % diện tích board – pallet yếu, cân nhắc gân tăng cứng": "开窗占板面积 >60% – 治具强度弱，考虑加强筋",
    "File pick & place không có linh kiện THT (thường chỉ xuất SMD) – nhập tay số THT":
        "贴片坐标文件中没有插件元件（通常只导出贴片）– 请手动输入插件数量",
    "Tọa độ linh kiện vượt ngoài kích thước PCB – kiểm tra lại gốc tọa độ / đơn vị": "元件坐标超出 PCB 尺寸 – 请检查坐标原点 / 单位",
    "Không tìm thấy dòng tiêu đề có cột X, Y trong file pick & place": "贴片坐标文件中找不到含 X、Y 列的表头",
    # --- thanh công cụ
    "Mở DXF": "打开 DXF",
    "Gần đây": "最近打开",
    "(Chưa có file gần đây)": "（暂无最近文件）",
    "Xoá danh sách gần đây": "清除最近列表",
    "Tải lại": "重新加载",
    "File DXF vừa thay đổi trên đĩa.": "磁盘上的 DXF 文件已更新。",
    "Tự động": "自动",
    "Làm mới": "重置",
    "Đưa phần mềm về trạng thái ban đầu như khi vừa mở (xoá bản vẽ, chỉnh sửa layer, mô hình 3D)":
        "将软件恢复到刚打开时的初始状态（清除图纸、图层修改和 3D 模型）",
    "Đưa phần mềm về trạng thái ban đầu?\nBản vẽ, các chỉnh sửa layer và mô hình 3D hiện tại sẽ bị xoá.":
        "将软件恢复到初始状态？\n当前图纸、图层修改和 3D 模型将被清除。",
    "Đang dựng 3D / xuất STEP, chờ xong rồi thử lại.": "正在生成 3D / 导出 STEP，请等待完成后再试。",
    "XUẤT 3D": "生成 3D",
    "Lưu STEP": "保存 STEP",
    "Xuất khối đặc STEP (giữ cung tròn thật) để mở bằng SolidWorks, Inventor, NX, Creo...":
        "导出 STEP 实体（保留真圆弧），可用 SolidWorks、Inventor、NX、Creo 等软件打开",
    " Thành ngang tối thiểu: ": " 最小侧壁厚： ",
    " Đế tối thiểu: ": " 最小底厚： ",
    " Hạ bậc–vát tối thiểu: ": " 最小台阶-倒角厚： ",
    "Chỗ mỏng nhất giữa hạ bậc phay mặt trước và mặt vát (dao V / VAT) mặt sau":
        "正面下沉台阶与背面倒角面（V 刀 / VAT）之间的最薄处",
    " R góc trong tối thiểu: ": " 最小内角半径 R： ",
    "Kiểm tra góc lõm sắc hoặc cung lõm nhỏ hơn bán kính dao phay (0 = tắt)":
        "检查凹角尖角或内圆弧半径小于铣刀半径（0 = 关闭）",
    "Thành đứng giữa 2 hốc, hoặc giữa hốc và mép phôi": "两个凹槽之间、或凹槽与毛坯边缘之间的竖壁",
    "Phần còn lại theo chiều dày (đáy hốc, chỗ mặt trước và mặt sau chồng nhau)": "厚度方向剩余部分（槽底、正背面重叠处）",
    " Ngôn ngữ / 语言: ": " Ngôn ngữ / 语言： ",
    # --- bảng layer
    "Chưa mở file": "尚未打开文件",
    "Hiện": "显示", "Màu": "颜色", "Layer": "图层", "Loại": "类型", "Giá trị": "数值",
    "Ý nghĩa": "含义", "Nét": "线数",
    "Hiện tất cả": "全部显示",
    "Chỉ layer gia công": "仅加工图层",
    "Thu vừa màn hình": "适应窗口",
    "Chiều dày phôi": "毛坯厚度",
    "Độ sâu": "深度",
    "Cạnh vát C": "倒角边长 C",
    "Vát đỉnh C": "顶部倒角 C",
    "Độ sâu mũi dao": "刀尖深度",
    "   (đã sửa tay)": "   （已手动修改）",
    "Sửa quy tắc layer: {n}": "编辑图层规则：{n}",
    "Sửa chi tiết quy tắc…": "编辑详细规则…",
    "Nhấp đúp hoặc bấm chuột phải để sửa chi tiết quy tắc layer": "双击或右键编辑图层详细规则",
    "Mặt gia công": "加工面",
    "Mặt trước": "正面",
    "Mặt sau": "背面",
    "Độ sâu mép vát": "倒角边深度",
    "Góc dao V": "V 刀角度",
    "Kiểu nét viền": "轮廓类型",
    "Phay viền ngoài (VIEN)": "铣外缘 (VIEN)",
    "Phay bên trong (TRONG)": "铣内侧 (TRONG)",
    "Trả về mặc định": "恢复默认",
    "Áp dụng": "应用",
    "Giá trị phải lớn hơn 0.": "数值必须大于 0。",
    "Chiều dày phôi phải lớn hơn 0.": "毛坯厚度必须大于 0。",
    # --- loại layer (KINDS)
    "Phôi": "毛坯",
    "Phay mặt trước": "铣正面",
    "Phay mặt sau": "铣背面",
    "Phay thủng": "铣穿",
    "Vát cạnh": "倒角",
    "Dao vát (đường dao)": "倒角刀（刀路）",
    "Đảo / chốt": "保留岛 / 定位销",
    "Khắc laser": "激光刻字",
    "Bỏ qua": "忽略",
    # --- mô tả quy tắc (LayerRule.describe)
    "Phôi dày {d}": "毛坯厚 {d}",
    "Phôi (chưa có chiều dày)": "毛坯（未标注厚度）",
    "Mặt trước sâu {d}": "正面深 {d}",
    "Mặt sau sâu {d}": "背面深 {d}",
    " (từ {s})": "（自 {s} 起）",
    ", phay viền ngoài": "，铣外缘",
    "Vát C{c} mặt trước": "正面倒角 C{c}",
    "Vát C{c} mặt sau": "背面倒角 C{c}",
    ", thấp hơn mặt {o}": "，低于表面 {o}",
    "Dao vát {a}° mặt trước, mũi sâu {d}": "倒角刀 {a}°，正面，刀尖深 {d}",
    "Dao vát {a}° mặt sau, mũi sâu {d}": "倒角刀 {a}°，背面，刀尖深 {d}",
    "Đảo, vát đỉnh C{c}": "保留岛，顶部倒角 C{c}",
    "Đảo": "保留岛",
    "Đảo mặt sau, vát đỉnh C{c}": "背面保留岛，顶部倒角 C{c}",
    "Đảo mặt sau": "背面保留岛",
    # --- khung bên trái / thanh trạng thái
    "Kiểm tra bản vẽ": "图纸检查",
    "Bản vẽ 2D": "2D 图纸",
    "Mô hình 3D": "3D 模型",
    "Mở file DXF để bắt đầu (Ctrl+O hoặc kéo thả).": "打开 DXF 文件开始（Ctrl+O 或拖放）。",
    "Kéo thả file DXF vào đây hoặc bấm  Mở DXF": "将 DXF 文件拖放到此处，或点击“打开 DXF”",
    "Mở bản vẽ DXF": "打开 DXF 图纸",
    "Không đọc được file:\n{e}": "无法读取文件：\n{e}",
    "Đã cập nhật layer '{n}'. Bấm XUẤT 3D để dựng lại.": "已更新图层 '{n}'。请点击“生成 3D”重新生成。",
    "Phôi {w} × {h} × {t} mm": "毛坯 {w} × {h} × {t} mm",
    "Chưa có phôi": "无毛坯",
    "✔  Không phát hiện lỗi. Có thể XUẤT 3D.": "✔  未发现问题，可以生成 3D。",
    "Kiểm tra bản vẽ:  {ne} lỗi,  {nw} cảnh báo": "图纸检查：  {ne} 个错误，  {nw} 个警告",
    "Vị trí {i}/{n} (mũi tên đỏ đậm trên 3D). Bấm lại vào dòng cảnh báo để sang vị trí tiếp theo.":
        "位置 {i}/{n}（3D 模型上的深红色箭头）。再次点击该警告行可跳到下一个位置。",
    "Cảnh báo này không có vị trí cụ thể.": "此警告没有具体位置。",
    "Bản quyền © 2026 thuộc về Nguyễn Văn Vương. Bảo lưu mọi quyền.": "版权所有 © 2026 阮文王。保留所有权利。",
    " — kín": " — 封闭",
    " — HỞ": " — 未闭合",
    # --- hộp thoại
    "Có": "是", "Không": "否", "Huỷ": "取消",
    "Chưa có biên dạng phôi (layer 'PHOI <dày>').": "没有毛坯轮廓（图层 'PHOI <厚度>'）。",
    "Bản vẽ còn {n} lỗi (xem danh sách bên trái).\nVẫn dựng 3D? (các nét lỗi sẽ bị bỏ qua)":
        "图纸仍有 {n} 个错误（见左侧列表）。\n仍要生成 3D 吗？（有错误的线条将被忽略）",
    "Đang dựng mô hình 3D...": "正在生成 3D 模型...",
    "Lỗi dựng 3D:\n{r}": "生成 3D 出错：\n{r}",
    "Đã dựng 3D: {n} tam giác. Click lên mô hình để xem độ sâu.":
        "已生成 3D：{n} 个三角面。点击模型可查看深度。",
    "Đã lưu: {fn}": "已保存：{fn}",
    "Bản vẽ còn {n} lỗi. Vẫn xuất STEP? (các nét lỗi sẽ bị bỏ qua)":
        "图纸仍有 {n} 个错误。仍要导出 STEP 吗？（有错误的线条将被忽略）",
    "Bản vẽ có đường dao vát V. Chọn kiểu file STEP:": "图纸中含有 V 形倒角刀路。请选择 STEP 类型：",
    "• Đầy đủ vát V: có đủ mọi chi tiết, kể cả vát V; mặt cong được chia thành nhiều mặt phẳng nhỏ, "
    "file lớn hơn.\n• Chính xác: cung tròn thật, đo được bán kính; KHÔNG có phần vát V.":
        "• 含 V 形倒角（完整）：包含全部细节（含 V 形倒角）；曲面被分割成许多小平面，文件较大。\n"
        "• 精确：真圆弧，可测半径；但不含 V 形倒角。",
    "Đầy đủ vát V": "含 V 形倒角（完整）",
    "Chính xác (không vát V)": "精确（不含 V 形倒角）",
    "Đang dựng khối STEP (vài giây đến vài chục giây)...": "正在生成 STEP 实体（几秒到几十秒）...",
    "Lỗi xuất STEP:\n{m}": "导出 STEP 出错：\n{m}",
    "Đã lưu STEP (đầy đủ vát V): {p}\n{nf} mặt, {mb} MB, thể tích {v} cm³":
        "已保存 STEP（含 V 形倒角）：{p}\n{nf} 个面，{mb} MB，体积 {v} cm³",
    "Đã lưu STEP: {p}\nThể tích: {v} cm³{extra}": "已保存 STEP：{p}\n体积：{v} cm³{extra}",
    "Dao vát V chưa có trong STEP chính xác (dùng kiểu 'đầy đủ vát V')":
        "精确 STEP 中暂不含 V 形倒角刀（请使用“含 V 形倒角”类型）",
    "Ghi file STEP thất bại": "写入 STEP 文件失败",
    # --- xuất hàng loạt
    "Xuất hàng loạt": "批量导出",
    "Chọn 1 file DXF gồm nhiều linh kiện (mỗi viền phôi là 1 linh kiện), xem trước 3D rồi tự động xuất STEP từng "
    "linh kiện. Tên file lấy từ chữ ngay dưới bản vẽ, không có thì đặt theo ngày + số thứ tự.":
        "选择包含多个零件的 DXF 文件（每个毛坯轮廓为 1 个零件），预览 3D 后自动逐个导出 STEP。"
        "文件名取自图纸正下方的文字，没有文字则按 日期 + 序号 命名。",
    "Bản vẽ có {n} linh kiện (mỗi viền phôi là 1 linh kiện).\nBạn có muốn xuất hàng loạt 3D không?":
        "图纸中有 {n} 个零件（每个毛坯轮廓为 1 个零件）。\n是否要批量导出 3D？",
    "Đã huỷ. Xem lại bản vẽ rồi mở lại file.": "已取消。请检查图纸后重新打开文件。",
    "Chọn file DXF nhiều linh kiện": "选择多零件 DXF 文件",
    "Không tìm thấy viền phôi nào (layer 'PHOI <dày>').": "未找到任何毛坯轮廓（图层 'PHOI <厚度>'）。",
    "Lỗi xuất hàng loạt:\n{e}": "批量导出出错：\n{e}",
    "Đang dựng 3D từng linh kiện...": "正在逐个生成零件 3D...",
    "Đang dựng 3D: {i}/{n}  {name}": "正在生成 3D：{i}/{n}  {name}",
    "Đang vẽ hình xem trước...": "正在绘制预览图...",
    "Đã huỷ xuất hàng loạt. Sửa bản vẽ rồi làm lại từ đầu.": "已取消批量导出。请修改图纸后从头再来。",
    "Có {n} linh kiện còn lỗi (viền đỏ). Vẫn xuất? (các nét lỗi sẽ bị bỏ qua, linh kiện không dựng được sẽ bị bỏ)":
        "有 {n} 个零件仍有错误（红框）。仍要导出吗？（有错误的线条将被忽略，无法生成的零件将被跳过）",
    "Chọn thư mục lưu các file STEP": "选择保存 STEP 文件的文件夹",
    "Có {n} file đã tồn tại trong thư mục. Ghi đè?": "文件夹中已有 {n} 个同名文件。是否覆盖？",
    "Đang xuất STEP...": "正在导出 STEP...",
    "Đang xuất STEP: {i}/{n}  {name}": "正在导出 STEP：{i}/{n}  {name}",
    "Đã xuất {ok}/{n} file STEP vào:\n{d}": "已导出 {ok}/{n} 个 STEP 文件到：\n{d}",
    "Lỗi:": "错误：",
    "Xuất hàng loạt – xem trước 3D": "批量导出 – 3D 预览",
    "{file}: {n} linh kiện. Bấm vào hình nhỏ để phóng to. Linh kiện có vấn đề có viền đỏ.":
        "{file}：共 {n} 个零件。点击小图可放大。有问题的零件显示红框。",
    "Bấm để phóng to": "点击放大",
    "Lắp ghép": "装配",
    "Linh kiện ({n})": "零件（{n}）",
    "Vị trí": "位置", "Cấp": "层级", "Khe (mm)": "间隙 (mm)",
    "Tấm nền": "底板", "Lắp trên": "装在上方", "Lắp dưới": "装在下方", "Chốt": "销",
    "Nét cạnh": "边线", "Khung dây (nhìn xuyên)": "线框（透视）",
    "PDF xuất đúng mức tách đang chọn": "PDF 按当前分离程度导出",
    "Đổi vị trí lắp ngay tại bảng này, không cần sửa bản vẽ. Phần mềm tự nhớ cho file DXF này.":
        "直接在此表中修改装配位置，无需改图纸。软件会为此 DXF 文件记住设置。",
    "Trả vị trí về như tên block": "按块名称恢复位置",
    "Không lưu được vị trí lắp: {e}": "无法保存装配位置：{e}",
    "Có {n} linh kiện còn lỗi.": "有 {n} 个零件仍有错误。",
    "Không có linh kiện nào còn lỗi.": "没有零件存在错误。",
    "Xuất STEP tất cả": "全部导出 STEP",
    "Xuất STEP đã chọn": "导出已选 STEP",
    "Chọn tất cả": "全选",
    "Bỏ chọn lỗi": "取消选中错误项",
    "Đã chọn {k}/{n} linh kiện": "已选 {k}/{n} 个零件",
    "Chưa chọn linh kiện nào để xuất.": "尚未选择要导出的零件。",
    "Đang chuyển đổi file 3D sang block 2D...": "正在将 3D 文件转换为 2D 块...",
    "Đang trích xuất bản vẽ 2D từ file 3D...": "正在从 3D 文件提取 2D 图纸...",
    "Bấm để xem vùng chạm nhau màu đỏ trên 3D": "点击在 3D 模型中以红色高亮查看干涉区域",
    "Tên file STEP (không gồm .step)": "STEP 文件名（不含 .step）",
    "Không dựng được 3D: {e}": "无法生成 3D：{e}",
    "{w} × {h} × {t} mm · {m} · {ne} lỗi, {nw} cảnh báo": "{w} × {h} × {t} mm · {m} · {ne} 个错误，{nw} 个警告",
    # --- lắp ghép
    "Khung lắp ghép": "装配框",
    # ---- khung xuất bản vẽ
    "Khung xuất bản vẽ": "导出图纸框",
    "Bạn có muốn xuất 3D không?": "是否要导出 3D？",
    "Khung 'xuatbanve' chưa khép kín nên không biết cần xuất bản vẽ nào.":
        "'xuatbanve' 框未闭合，无法确定要导出哪些图纸。",
    "Khung 'xuatbanve' chưa có bản vẽ nào.": "'xuatbanve' 框内还没有任何图纸。",
    "Trong khung 'xuatbanve' có {n} linh kiện, bỏ qua {k} linh kiện ngoài khung.":
        "'xuatbanve' 框内有 {n} 个零件，忽略框外的 {k} 个零件。",
    "Có bộ lắp ghép trong khung ({k} block).": "框内有一套装配（{k} 个块）。",
    "⚠ {n} linh kiện nằm vắt ngang mép khung nên KHÔNG xuất: {names}. Kéo hẳn vào trong khung.":
        "⚠ {n} 个零件跨在框边上，不会导出：{names}。请将其完全移入框内。",
    "⚠ Khung 'lapghep' không nằm hẳn trong khung 'xuatbanve' nên không dựng lắp ghép.":
        "⚠ 'lapghep' 框未完全位于 'xuatbanve' 框内，因此不生成装配。",
    "Bản vẽ có {n} linh kiện và 1 bộ lắp ghép ({k} block trong khung 'lapghep').\n"
    "Bạn có muốn xuất hàng loạt 3D (gồm cả lắp ghép) không?":
        "图纸中有 {n} 个零件和 1 套装配（'lapghep' 框内有 {k} 个块）。\n是否要批量导出 3D（包含装配）？",
    "Đang dựng bộ lắp ghép...": "正在生成装配体...",
    "Không có gì để xuất.": "没有可导出的内容。",
    "File lắp ghép dùng cung tròn thật, không có phần vát V.": "装配文件使用真圆弧，不含 V 形倒角。",
    "Khối lượng cả bộ: {m}": "整套重量：{m}",
    "Kích thước tổng thể: {x} × {y} × {z} mm (dài × rộng × cao)": "总体尺寸：{x} × {y} × {z} mm（长 × 宽 × 高）",
    "Linh kiện": "零件", "Khối lượng": "重量",
    "Nhập 3D → block 2D": "导入 3D → 2D 块",
    "Biến file STEP thành block 2D để chép vào bản vẽ lắp ghép; khi dựng 3D vẫn dùng khối gốc":
        "将 STEP 文件转为 2D 块以复制到装配图中；生成 3D 时仍使用原始实体",
    "Chọn file 3D": "选择 3D 文件",
    "3D → bản vẽ 2D": "3D → 2D 图纸",
    "Xuất file STEP thành bản vẽ DXF gia công: cùng độ sâu chung 1 layer, nét kín, cung tròn thật":
        "将 STEP 文件导出为加工 DXF 图纸：相同深度同一图层，轮廓闭合，真实圆弧",
    "Lưu bản vẽ 2D": "保存 2D 图纸",
    "Đã xuất {n} linh kiện vào:\n{fn}\n\nCác layer: {layers}": "已导出 {n} 个零件到：\n{fn}\n\n图层：{layers}",
    "⚠ Có {n} mặt cong hoặc nghiêng (không phải vát 45°) không thể hiện được trên bản vẽ. Hãy kiểm tra lại các vị trí đó.":
        "⚠ 有 {n} 个曲面或斜面（非 45° 倒角）无法在图纸上表达，请检查这些位置。",
    "Chọn hướng linh kiện ({i}/{n}) – {name}": "选择零件方向（{i}/{n}）– {name}",
    "Bước 1/2: bấm vào mặt quay sang PHẢI (hướng X).": "第 1/2 步：点击朝右的面（X 方向）。",
    "Bước 2/2: bấm vào mặt quay ra SAU, tức phía trên bản vẽ (hướng Y).": "第 2/2 步：点击朝后（图纸上方）的面（Y 方向）。",
    "Xong. Mặt trên (Z) đã tự tính. Nhấn Enter để dùng hướng này.": "完成。顶面（Z）已自动确定。按 Enter 确认。",
    "Mặt Y phải vuông góc với mặt X. Chọn mặt khác.": "Y 面必须与 X 面垂直，请选择其他面。",
    "Bấm vào mặt phẳng. Mặt cong không xác định được hướng.": "请点击平面，曲面无法确定方向。",
    "Hướng Y phải vuông góc với hướng X.": "Y 方向必须与 X 方向垂直。",
    "Linh kiện 3D: bấm để chọn mặt, kéo để xoay": "3D 零件：点击选面，拖动旋转",
    "Hình 2D sẽ xuất ra DXF": "将导出到 DXF 的 2D 图形",
    "Chọn đủ X và Y để xem": "选好 X 和 Y 后显示",
    "{x} × {y} mm, cao {z} mm": "{x} × {y} mm，高 {z} mm",
    "Đảo chiều X": "反转 X", "Đảo chiều Y": "反转 Y", "Chọn lại": "重新选择",
    "Giữ hướng gốc của file": "使用文件原方向",
    "Dùng hướng này (Enter)": "使用此方向（Enter）",
    "Lưu file block 2D": "保存 2D 块文件",
    "Lỗi nhập file 3D:\n{e}": "导入 3D 文件出错：\n{e}",
    "Không đọc được file STEP.": "无法读取 STEP 文件。",
    "File 3D không có khối nào.": "3D 文件中没有任何实体。",
    "Đã tạo {n} block trong:\n{fn}\n\nMở file này trong CAD, chọn block, Ctrl+C rồi Ctrl+V vào khung 'lapghep' của bản vẽ lắp ghép.":
        "已在以下文件中创建 {n} 个块：\n{fn}\n\n在 CAD 中打开该文件，选中块，按 Ctrl+C 后 Ctrl+V 粘贴到装配图的 'lapghep' 框内。",
    "STT": "序号", "Mã bản vẽ": "图号", "Dài (mm)": "长 (mm)", "Rộng (mm)": "宽 (mm)", "Cao (mm)": "高 (mm)",
    "SL": "数量", "Trọng lượng": "重量", "Tổng thể cả bộ": "整套总体",
    "Xuất bản vẽ lắp ráp PDF": "导出装配图 PDF",
    "BẢN VẼ LẮP RÁP – {name}": "装配图 – {name}",
    "Lỗi xuất PDF:\n{e}": "导出 PDF 出错：\n{e}",
    "Không ghi được file PDF (file đang mở ở chương trình khác?).": "无法写入 PDF 文件（文件是否已在其他程序中打开？）",
    "{name}: z {a} → {b} mm, dày {t} mm": "{name}：z {a} → {b} mm，厚 {t} mm",
    "Đóng": "关闭",
    # --- khung 3D
    "Trên": "俯视", "Dưới": "仰视", "Trước": "前视", "Phải": "右视",
    "Mặt cắt": "剖面", "Trục mặt cắt": "剖面轴", "Trong suốt": "半透明",
    "Cạnh": "边线", "Laser": "激光", "Đo": "测量",
    " Màu: ": " 颜色： ", "Theo độ sâu": "按深度", "Vật liệu": "材质",
    "  Vật liệu: ": "  材质： ",
    "Chụp ảnh": "截图", "Lưu ảnh": "保存图片",
    "Nhôm": "铝", "Nhôm anode cafe": "铝（阳极咖啡色）", "Nhôm anode đen": "铝（阳极黑色）",
    "Durostone (xanh)": "合成石（蓝）", "Durostone (đen)": "合成石（黑）",
    "FR4": "FR4", "Bakelite": "电木", "Thép": "钢",
    "Durostone": "合成石", "SUS304": "SUS304 不锈钢",
    "Đảo chiều lăn": "反转滚轮方向",
    "Mặc định như SolidWorks: lăn ra trước = thu nhỏ, lăn về sau = phóng to. Bấm để đảo lại.":
        "默认与 SolidWorks 相同：向前滚动 = 缩小，向后滚动 = 放大。点击可反转。",
    "Chuột 3D": "3D 鼠标操作",
    "Điều khiển giống SolidWorks:\n• Chuột giữa (kéo): xoay mô hình\n• Ctrl + chuột giữa (kéo): dịch\n"
    "• Shift + chuột giữa (kéo): phóng to / thu nhỏ\n• Con lăn: phóng / thu tại vị trí con trỏ\n"
    "• Nhấp đúp chuột giữa hoặc phím F: vừa khít\n• Phím mũi tên: xoay 15° (Shift: 90°); Ctrl + mũi tên: dịch\n"
    "• Chuột trái: chọn điểm xem độ sâu / đo":
        "操作方式与 SolidWorks 相同：\n• 鼠标中键拖动：旋转模型\n• Ctrl + 中键拖动：平移\n"
        "• Shift + 中键拖动：放大 / 缩小\n• 滚轮：以光标位置为中心缩放\n• 双击中键或按 F：适应窗口\n"
        "• 方向键：旋转 15°（Shift：90°）；Ctrl + 方向键：平移\n• 鼠标左键：点选查看深度 / 测量",
    "Khoảng cách: {d} mm": "距离：{d} mm",
    "Đo: click 2 điểm trên mô hình": "测量：在模型上点击两个点",
    "Đã lưu ảnh: {fn}": "已保存图片：{fn}",
    "Khối lượng: {m}  (V = {v} cm³, ρ = {r} g/cm³)": "重量：{m}  （V = {v} cm³，ρ = {r} g/cm³）",
    "X={x} Y={y}: vùng thủng / ngoài phôi": "X={x} Y={y}：穿孔区域 / 毛坯之外",
    "X={x} Y={y}: mặt trước sâu {a}, mặt sau sâu {b} → còn lại {c} mm":
        "X={x} Y={y}：正面深 {a}，背面深 {b} → 剩余 {c} mm",
}

# --------------------------------------------------------------------------- thông báo kiểm tra bản vẽ
# (mẫu tiếng Việt -> mẫu tiếng Trung); {tên} khớp phần thay đổi. Nhóm 'w' = cụm "N vị trí…", 'why' = lý do.
PATTERNS = [
    ("Block '{b}': không tìm thấy file 3D '{f}', dựng tạm theo hình 2D.",
     "块 '{b}'：找不到 3D 文件 '{f}'，暂按 2D 图形生成。"),
    ("Block '{b}': không đọc được file 3D ({e}), dựng tạm theo hình 2D.",
     "块 '{b}'：无法读取 3D 文件（{e}），暂按 2D 图形生成。"),
    ("Block '{b}': bị phóng to/thu nhỏ trong CAD, khối 3D vẫn giữ kích thước thật.",
     "块 '{b}'：在 CAD 中被缩放，3D 实体仍保持实际尺寸。"),
    # ---- báo giá pallet hàn sóng
    ("Phôi {m} {s} mm", "毛坯 {m} {s} mm"),
    ("Tính trực tiếp từ DXF: phôi {s} mm, thể tích phay bỏ {v} cm³",
     "按 DXF 直接计算：毛坯 {s} mm，切除体积 {v} cm³"),
    ("{a} lỗ thủng THR, {b} vùng phay F/B, dài vát {l} mm, gá {m} mặt",
     "{a} 个通孔 THR，{b} 个正/背面铣削区，倒角长 {l} mm，装夹 {m} 面"),
    ("Gá phôi ({n} mặt)", "装夹（{n} 面）"),
    ("Lập trình CAM (chia cho {n} pallet)", "CAM 编程（分摊到 {n} 个治具）"),
    ("{n} cửa sổ hở chân THT (tổng {a} cm²)", "{n} 个插件引脚开窗（合计 {a} cm²）"),
    ("{n} hốc tránh SMD mặt dưới sâu {d} mm", "{n} 个底面贴片避让槽，深 {d} mm"),
    ("{n} board/pallet, phôi dày {t} mm, {k} kẹp", "每治具 {n} 板，毛坯厚 {t} mm，{k} 个压扣"),
    ("Rủi ro +{r} %, lợi nhuận +{p} %, hệ số lô ×{k}", "风险 +{r}%，利润 +{p}%，批量系数 ×{k}"),
    ("Linh kiện mặt dưới cao, cần phôi dày ≥ {t} mm", "底面元件较高，毛坯厚度需 ≥ {t} mm"),
    ("Mức tách các chi tiết: {p}%", "零件分离程度：{p}%"),
    ("File lưu vị trí lắp bị hỏng, dùng vị trí theo tên block.", "装配位置文件已损坏，按块名称确定位置。"),
    ("Khung 'lapghep' có {n} đối tượng không phải block, đã bỏ qua.", "'lapghep' 框内有 {n} 个非块对象，已忽略。"),
    ("Khung 'lapghep' trống: không có block nào.", "'lapghep' 框内为空：没有任何块。"),
    ("Khung 'lapghep' chưa khép kín nên không nhận được bộ lắp ghép.",
     "'lapghep' 框未闭合，无法识别装配体。"),
    ("Block '{b}': tên không ghi vị trí lắp, tạm đặt lên trên tấm nền (chọn lại trong bảng lắp ghép).",
     "块 '{b}'：名称未注明装配位置，暂放在底板上方（请在装配表中重新选择）。"),
    ("Block '{b}': không có viền phôi (layer 'PHOI <dày>') nên không dựng được.",
     "块 '{b}'：没有毛坯轮廓（图层 'PHOI <厚度>'），无法生成。"),
    ("Block '{b}': có nhiều viền phôi, mỗi block chỉ được 1 linh kiện.", "块 '{b}'：有多个毛坯轮廓，每个块只能是 1 个零件。"),
    ("Block '{b}': bản vẽ còn {n} lỗi (xem khi xuất hàng loạt linh kiện), các nét lỗi bị bỏ qua.",
     "块 '{b}'：图纸仍有 {n} 个错误（可在批量导出零件时查看），有错误的线条已忽略。"),
    ("Thiếu tấm BASE trong khung lắp ghép.", "装配框内缺少 BASE 底板。"),
    ("Có {n} block BASE, chỉ cần đúng 1 (lấy '{b}').", "有 {n} 个 BASE 块，只需 1 个（取 '{b}'）。"),
    ("Có {a} nhưng thiếu {c}: xếp tạm lên cấp thấp nhất hiện có.",
     "有 {a} 但缺少 {c}：暂时放在现有最低一级上。"),
    ("'{b}' ({a}) không chồng lên linh kiện nào ở cấp dưới -> lơ lửng, xếp tạm lên cấp đó.",
     "'{b}'（{a}）与下一级的任何零件都不重叠 -> 悬空，暂时放在该级上。"),
    ("'{a}' và '{b}' chạm nhau (thể tích chồng {v} mm³).", "'{a}' 与 '{b}' 相互干涉（重叠体积 {v} mm³）。"),
    ("Đơn vị bản vẽ không phải mm ($INSUNITS={u}). Phần mềm vẫn hiểu là mm.",
     "图纸单位不是毫米 ($INSUNITS={u})。软件仍按毫米处理。"),
    ("Layer '{n}': {t} = {s}, nhưng ghi {d}", "图层 '{n}'：{t} = {s}，但标注为 {d}"),
    ("Không tìm thấy biên dạng phôi kín (layer tên 'PHOI <dày>', vd 'PHOI 6').",
     "未找到封闭的毛坯轮廓（图层名 'PHOI <厚度>'，如 'PHOI 6'）。"),
    ("Có {n} biên dạng phôi, lấy biên lớn nhất.", "有 {n} 个毛坯轮廓，取最大的一个。"),
    ("Layer '{n}' chưa ghi chiều dày (vd 'PHOI 6'). Tạm lấy 6 mm, sửa ở bảng layer.",
     "图层 '{n}' 未标注厚度（如 'PHOI 6'）。暂按 6 mm 处理，请在图层表中修改。"),
    ("Layer '{n}': 2 biên dạng cắt chéo nhau -> đã gộp thành 1 vùng phay.",
     "图层 '{n}'：2 个轮廓相互交叉 -> 已合并为 1 个铣削区域。"),
    ("Layer '{n}': thiếu góc dao hoặc độ sâu (vd 'BOT V120 sau 3.0').",
     "图层 '{n}'：缺少刀具角度或深度（如 'BOT V120 sau 3.0'）。"),
    ("Layer '{n}': góc dao {a}° không hợp lệ.", "图层 '{n}'：刀具角度 {a}° 无效。"),
    ("Layer '{n}': mũi dao sâu {d} ≥ phôi {t}.", "图层 '{n}'：刀尖深度 {d} ≥ 毛坯厚度 {t}。"),
    ("Layer '{n}' có {c} nét trong phôi nhưng không nhận dạng -> bỏ qua. Đổi loại ở bảng layer nếu cần.",
     "图层 '{n}' 在毛坯范围内有 {c} 条线但无法识别 -> 已忽略。如需处理请在图层表中更改类型。"),
    ("Layer '{n}': nét kín lớn sát mép phôi -> hiểu là phay viền ngoài (giữa mép phôi và nét) vì {why}. "
     "Muốn phay bên trong thì thêm chữ TRONG vào tên layer.",
     "图层 '{n}'：靠近毛坯边缘的大封闭线 -> 按“铣外缘”处理（毛坯边缘与该线之间），原因：{why}。"
     "如需铣内侧，请在图层名中加上 TRONG。"),
    ("Layer '{n}': nét ngoài cùng bao trùm cả phôi -> phay toàn bộ bên trong, các nét con là đảo giữ lại "
     "(bỏ qua chữ VIEN).",
     "图层 '{n}'：最外侧封闭线包住整个毛坯 -> 铣削其内部全部区域，内部的小封闭线为保留的凸台（忽略 VIEN）。"),
    ("Layer '{n}': tự nối {a} nét rời thành {b} đường kín.", "图层 '{n}'：已将 {a} 条分散线自动连接成 {b} 条封闭线。"),
    ("Layer '{n}': nét không kín, hở {g} mm.", "图层 '{n}'：线条未闭合，缺口 {g} mm。"),
    ("Layer '{n}': đường bao tự cắt nhau.", "图层 '{n}'：轮廓自相交。"),
    ("Layer '{n}': nét cắt qua nét viền -> bỏ qua nét này.", "图层 '{n}'：有线条穿过边缘轮廓 -> 已忽略该线。"),
    ("Layer '{n}': có nét trùng/thừa.", "图层 '{n}'：有重复/多余的线。"),
    ("Layer '{n}': sâu {d} > phôi dày {t}. Nếu muốn thủng hãy dùng layer THR.",
     "图层 '{n}'：深度 {d} > 毛坯厚度 {t}。如需铣穿请使用 THR 图层。"),
    ("Layer '{n}': sâu {d}, đáy còn {r} mm < {m}.", "图层 '{n}'：深度 {d}，底部仅剩 {r} mm < {m}。"),
    ("Thủng xuyên do mặt trước sâu {a} + mặt sau sâu {b} ≥ phôi {t} ({w}). Kiểm tra có đúng ý không.",
     "正面深 {a} + 背面深 {b} ≥ 毛坯厚 {t}，导致穿透（{w}）。请确认是否为设计意图。"),
    ("Đế mỏng {x} mm < {m}: mặt trước sâu {a} + mặt sau sâu {b} ({w}).",
     "底部过薄 {x} mm < {m}：正面深 {a} + 背面深 {b}（{w}）。"),
    ("Thành ngang mỏng {x} mm < {m}: thành đứng giữa 2 hốc hoặc hốc với mép phôi ({w}).",
     "侧壁过薄 {x} mm < {m}：两个凹槽之间或凹槽与毛坯边缘之间的竖壁（{w}）。"),
    ("Hạ bậc–vát mỏng {x} mm < {m}: hạ bậc {s} sâu {d} – vát {o} ({n}) ({w}).",
     "台阶-倒角过薄 {x} mm < {m}：{s}下沉台阶深 {d} – {o}倒角（{n}）（{w}）。"),
    ("Thủng xuyên: hạ bậc {s} sâu {d} chạm mặt vát {o} ({n}) ({w}).",
     "穿透：{s}下沉台阶深 {d} 碰到{o}倒角面（{n}）（{w}）。"),
    ("Layer '{n}': góc trong sắc hoặc bán kính < {r} mm ({w}).",
     "图层 '{n}'：内角过尖或圆弧半径 < {r} mm（{w}）。"),
    ("Layer '{n}': không đọc được cạnh vát (vd 'VAT C1').", "图层 '{n}'：无法识别倒角尺寸（如 'VAT C1'）。"),
    ("Layer '{n}': nét vát không nằm trên mép phay nào -> bỏ qua khi dựng 3D.",
     "图层 '{n}'：倒角线不在任何铣削边缘上 -> 生成 3D 时忽略。"),
    ("Vát {n} cạnh", "已倒角 {n} 条边"),
    ("Không vát được {n} nhóm cạnh", "有 {n} 组边无法倒角"),
    ("Lỗi phép {c}", "布尔运算 {c} 出错"),
    ("Nét/chữ laser nằm trên vùng phay ({n}): {c} nét.", "激光线条/文字位于铣削区域上（{n}）：{c} 条。"),
]

_SIDE = {"mặt trước": "正面", "mặt sau": "背面"}

_WHY = {
    "quy tắc mặc định": "默认规则",
    "tên layer có chữ VIEN": "图层名含 VIEN",
}


def _compile(vi: str):
    parts = re.split(r"\{(\w+)\}", vi)       # [văn bản, tên, văn bản, tên, ...]
    rx = ""
    for i, p in enumerate(parts):
        rx += (f"(?P<{p}>.+?)" if i % 2 else re.escape(p))
    return re.compile(rx, re.S)


_COMPILED = [(_compile(v), z) for v, z in PATTERNS]


def _where(s: str) -> str:
    m = re.fullmatch(r"(\d+) vị trí(?:; gần nét hở ở layer (.+?) - có thể do nét hở)?", s)
    if not m:
        return s
    out = f"{m.group(1)} 处"
    if m.group(2):
        out += f"；靠近图层 {m.group(2)} 的未闭合线，可能由此造成"
    return out


def _by_pattern(s: str) -> str | None:
    for rx, z in _COMPILED:
        m = rx.fullmatch(s)
        if m:
            d = m.groupdict()
            if "w" in d:
                d["w"] = _where(d["w"])
            for k in ("s", "o"):
                if k in d:
                    d[k] = _SIDE.get(d[k], d[k])
            if "why" in d:
                d["why"] = _WHY.get(d["why"], d["why"])
            return z.format(**d)
    return None


def tr(s: str, /, **kw) -> str:
    """Dịch chuỗi tiếng Việt sang ngôn ngữ đang chọn (không có bản dịch -> giữ nguyên)."""
    if _lang == "zh":
        t = ZH.get(s)
        if t is None and not kw:
            t = _by_pattern(s)
        s = t if t is not None else s
    return s.format(**kw) if kw else s


class Bind:
    """Gắn text cho widget và áp lại khi đổi ngôn ngữ: Bind.add(widget.setText, "Mở DXF")."""

    def __init__(self):
        self.items = []

    def add(self, setter, key: str):
        self.items.append((setter, key))
        setter(tr(key))

    def apply(self):
        for setter, key in self.items:
            setter(tr(key))
