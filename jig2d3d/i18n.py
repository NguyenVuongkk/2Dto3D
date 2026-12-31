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
    # --- thanh công cụ
    "Mở DXF": "打开 DXF",
    "Trợ giúp": "帮助",
    "Hướng dẫn sử dụng, quy tắc đặt tên layer và block (F1)": "使用说明，图层与块的命名规则 (F1)",
    "Hướng dẫn sử dụng": "使用说明",
    "Quy tắc đặt tên layer": "图层命名规则",
    "Quy tắc đặt tên block": "块命名规则",
    "Tìm kiếm…": "搜索…",
    "Đối chiếu tên của bản vẽ đang mở": "对照当前图纸的名称",
    "Đối chiếu tên": "名称对照",
    "Chưa mở bản vẽ.": "尚未打开图纸。",
    "Lỗi vừa xảy ra:": "刚刚发生的错误：",
    "{a} layer và {b} block có tên bất thường (tô màu, xếp trên cùng).":
        "{a} 个图层和 {b} 个块的名称异常（已着色并排在最前）。",
    "Chỉ hiện tên bất thường": "仅显示异常名称",
    "Layer của bản vẽ": "图纸的图层",
    "Block của bản vẽ": "图纸的块",
    "Layer mẫu": "图层示例", "Block mẫu": "块示例", "Ví dụ": "示例",
    "Nhận dạng": "识别结果", "Số nét": "线条数", "Gợi ý": "提示",
    "Block": "块", "Đọc được": "读取结果", "Số lần": "次数", "khe": "间隙", "cao": "高度",
    "KHÔNG NHẬN DẠNG": "无法识别", "KHÔNG ĐỌC ĐƯỢC": "无法读取",
    "(không dùng để lắp ghép)": "（不用于装配）",
    "Thiếu số (chiều dày / độ sâu) ngay sau tên": "名称后缺少数字（厚度 / 深度）",
    "Thiếu cỡ vát: viết VAT C<cỡ> (vd VAT C1)": "缺少倒角尺寸：写成 VAT C<尺寸>（如 VAT C1）",
    "Giống F / B? Thiếu độ sâu ngay sau chữ cái (vd F1.2, B2)": "像 F / B？字母后缺少深度（如 F1.2、B2）",
    "Giống PHOI? Viết PHOI <dày> (vd PHOI 6)": "像 PHOI？写成 PHOI <厚度>（如 PHOI 6）",
    "Giống THR? Viết THR hoặc THONG": "像 THR？写成 THR 或 THONG",
    "Giống lapghep? Viết lapghep": "像 lapghep？写成 lapghep",
    "Giống xuatbanve? Viết xuatbanve": "像 xuatbanve？写成 xuatbanve",
    "Giống DAO? Viết DAO": "像 DAO？写成 DAO",
    "Giống vát? Viết VAT C<cỡ> hoặc V<góc> sau <sâu>": "像倒角？写成 VAT C<尺寸> 或 V<角度> sau <深度>",
    "Không khớp quy tắc nào → bị bỏ qua. Đổi tên theo bảng quy tắc nếu là nét gia công":
        "不符合任何规则 → 被忽略。若是加工线条，请按规则表改名",
    "Viết <Mã>_BASE hoặc <Mã>_Z<cao> / <Mã>_CHOT_<cao>": "写成 <图号>_BASE 或 <图号>_Z<高度> / <图号>_CHOT_<高度>",
    "Thiếu chiều cao ở cuối? Viết _Z5, _Z-10 hoặc _CHOT_5": "末尾缺少高度？写成 _Z5、_Z-10 或 _CHOT_5",
    "Thứ tự phân rã": "分解顺序", "Phân rã:": "分解：",
    "Phân rã lên 1 nấc": "分解上移一级", "Phân rã xuống 1 nấc": "分解下移一级",
    "Trở về thứ tự phân rã tự động": "恢复自动分解顺序", "Cả bộ trở về thứ tự phân rã tự động": "整套恢复自动分解顺序",
    "Đưa lên 1 nấc: đổi chỗ với linh kiện kế trên khi phân rã": "上移一级：分解时与上方相邻零件交换位置",
    "Đưa xuống 1 nấc: đổi chỗ với linh kiện kế dưới khi phân rã": "下移一级：分解时与下方相邻零件交换位置",
    "Linh kiện đã ở ngoài cùng, không còn gì để đổi chỗ.": "该零件已在最外侧，没有可交换的零件。",
    "Hướng tách": "分离方向", "Lên trên": "向上", "Xuống dưới": "向下",
    "Mã: {c} · Cao so với mặt tấm nền: {g} mm": "图号：{c} · 相对底板顶面高度：{g} mm",
    "Cấp lắp phải từ 1 trở lên (Tren1, Duoi1…)":
        "安装层级必须从 1 开始（Tren1、Duoi1…）",
    "Mở file bản vẽ DXF (Ctrl+O)": "打开 DXF 图纸文件 (Ctrl+O)",
    "Mở lại một file DXF đã dùng gần đây": "重新打开最近使用过的 DXF 文件",
    "Nạp lại file DXF hiện tại từ đĩa (F5)": "从磁盘重新加载当前 DXF 文件 (F5)",
    "Dựng mô hình 3D sau gia công từ bản vẽ hiện tại (F6)": "根据当前图纸生成加工后的 3D 模型 (F6)",
    "Gần đây": "最近打开",
    "(Chưa có file gần đây)": "（暂无最近文件）",
    "Xoá danh sách gần đây": "清除最近列表",
    "Tải lại": "重新加载",
    "Bản vẽ không còn linh kiện hay khung 'lapghep'.": "图纸中已没有零件或 'lapghep' 框。",
    "Không nạp lại được DXF mới, đang hiện bản cũ: {e}": "无法重新加载新的 DXF，当前显示旧版本：{e}",
    "Phát hiện bản vẽ đã bị sửa đổi": "检测到图纸已被修改",
    "Cập nhật bản vẽ": "更新图纸",
    "Đọc lại file DXF và dựng lại bản xem trước 3D": "重新读取 DXF 文件并重建 3D 预览",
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
    ", vát C{c} mặt trước": "，正面倒角 C{c}",
    ", vát C{c} mặt sau": "，背面倒角 C{c}",
    ", vát C{c} cả mặt trước và mặt sau": "，正反两面倒角 C{c}",
    "Mặt trước sâu {d}": "正面深 {d}",
    "Mặt sau sâu {d}": "背面深 {d}",
    " (từ {s})": "（自 {s} 起）",
    ", vát mép C{c}": "，边缘倒角 C{c}",
    ", vát mép C{c} mặt sau": "，背面边缘倒角 C{c}",
    ", vát mép C{c} mặt trước": "，正面边缘倒角 C{c}",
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
    "Mở PDF sau khi xuất": "导出后打开 PDF",
    "File STEP thiếu vát hoặc lệch so với hình 3D (kiểm lại trước khi gia công):": "STEP 文件缺少倒角或与 3D 图形不一致（加工前请检查）：",
    "PDF có màu": "彩色 PDF",
    "Bỏ tích: mọi PDF (lắp ráp, chi phí) in đen trắng. Tích: giữ màu linh kiện như trên hình 3D":
        "不勾选：所有 PDF（装配图、成本报告）为黑白。勾选：保留与 3D 视图相同的零件颜色",
    "Thứ tự dòng": "行顺序", "Lên đầu bảng": "移到表首", "Xuống cuối bảng": "移到表尾",
    "Lên 1 dòng": "上移一行", "Xuống 1 dòng": "下移一行", "Trở về thứ tự tự động": "恢复自动顺序",
    "Số thứ tự in trên PDF. Kéo lên / xuống để đổi thứ tự dòng": "PDF 上的序号。上下拖动可调整行顺序",
    "Kéo lên / xuống để đổi thứ tự dòng, chuột phải để chọn thêm": "上下拖动可调整行顺序，右键查看更多选项",
    "Bấm chọn 1 dòng rồi bấm nút này để đổi thứ tự trong bảng và trong PDF (hoặc kéo số thứ tự)":
        "先选中一行再点此按钮，调整表格和 PDF 中的顺序（也可拖动序号）",
    "Hãy bấm chọn 1 dòng trong bảng trước.": "请先在表格中选中一行。",
    "Vật liệu lấy từ thuộc tính Vật-liệu của block trong CAD ({m}); sửa trong CAD rồi cập nhật bản vẽ":
        "材质取自 CAD 中块的 Vật-liệu 属性（{m}）；请在 CAD 中修改后更新图纸",
    "Mức tách các chi tiết: {p}%": "零件分离程度：{p}%",
    "(chưa ghi trong CAD)": "（CAD 中未填写）",
    "Mặc định lấy từ thuộc tính Vật-liệu của block trong CAD ({m}); chọn khác ở đây thì dùng vật liệu đã chọn":
        "默认取自 CAD 中块的 Vật-liệu 属性（{m}）；在此选择其他材质则使用所选材质",
    "Block chưa ghi thuộc tính Vật-liệu trong CAD (lệnh ABH): chọn ở đây hoặc ghi vào block rồi cập nhật bản vẽ":
        "块在 CAD 中未填写 Vật-liệu 属性（命令 ABH）：可在此选择，或填写到块中后更新图纸",
    "Vật liệu mặc định theo loại linh kiện; muốn đổi thì ghi thuộc tính Vật-liệu của block trong CAD":
        "按零件类型的默认材质；如需修改请在 CAD 中填写块的 Vật-liệu 属性",
    "Block chưa ghi thuộc tính Vật-liệu trong CAD (lệnh ABH): ghi vào block rồi cập nhật bản vẽ":
        "块在 CAD 中未填写 Vật-liệu 属性（命令 ABH）：填写后更新图纸",
    "D × R × C (mm)": "长 × 宽 × 高 (mm)",
    "Bản vẽ còn {n} lỗi. Vẫn xuất STEP? (các nét lỗi sẽ bị bỏ qua)":
        "图纸仍有 {n} 个错误。仍要导出 STEP 吗？（有错误的线条将被忽略）",
    "Bản vẽ có đường dao vát V. Chọn kiểu file STEP:": "图纸中含有 V 形倒角刀路。请选择 STEP 类型：",
    "• Đầy đủ vát V: có đủ mọi chi tiết, kể cả vát V; lỗ, góc bo, vát theo cung là mặt cong thật, "
    "vài chỗ giao phức tạp có thể còn mặt phẳng nhỏ.\n• Chính xác: cung tròn thật, đo được bán kính; KHÔNG có phần vát V.":
        "• 含 V 形倒角（完整）：包含全部细节（含 V 形倒角）；孔、圆角、沿圆弧的倒角为真实曲面，个别复杂相交处可能仍有小平面。\n"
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
    "Bản vẽ có {s} bộ lắp ghép. Chọn bộ muốn mở (1 hoặc nhiều):": "图纸中有 {s} 套装配。请选择要打开的套数（1 套或多套）：",
    "Mở các bộ đã chọn": "打开所选套",
    "Mở hết": "全部打开",
    "Lưu trạng thái": "保存状态",
    "Đã lưu trạng thái hiện tại": "已保存当前状态",
    "Lưu mọi thông số đã điền (vật liệu, tên thay thế, bảng phụ, thời gian gia công, lỗi đã bỏ qua…) vào 1 file cạnh bản vẽ. Lần sau mở bản vẽ sẽ được hỏi có khôi phục để làm tiếp.":
        "将已填写的所有参数（材料、替换名称、附加表、加工时间、已忽略的错误…）保存到图纸旁的 1 个文件。下次打开图纸时会询问是否恢复以继续工作。",
    "Không lưu được trạng thái:\n{e}": "无法保存状态：\n{e}",
    "Đã lưu trạng thái ({t}):\n{fn}\n\nLần sau mở bản vẽ này (hoặc mở thẳng file trên) sẽ được hỏi có khôi phục để làm tiếp.":
        "已保存状态（{t}）：\n{fn}\n\n下次打开此图纸（或直接打开上述文件）时会询问是否恢复以继续工作。",
    "Bản vẽ DXF hoặc bản lưu trạng thái": "DXF 图纸或状态存档", "Bản lưu trạng thái": "状态存档",
    "Không đọc được bản lưu trạng thái.": "无法读取状态存档。",
    "Không thấy file DXF của bản lưu:\n{fn}": "找不到存档对应的 DXF 文件：\n{fn}",
    "Có bản lưu trạng thái lúc {t} khác với thông số hiện tại.\nKhôi phục để làm tiếp từ chỗ đã lưu?":
        "存在 {t} 保存的状态存档，与当前参数不同。\n是否恢复并从保存处继续？",
    "Không khôi phục được trạng thái:\n{e}": "无法恢复状态：\n{e}",
    "Kho linh kiện phụ": "附加件库", "Thêm vào bảng phụ": "添加到附加表", "Xoá khỏi kho": "从库中删除",
    "Chọn linh kiện trong kho rồi bấm (hoặc bấm đúp): thêm 1 dòng vào bảng phụ, không cần chèn vào bản vẽ 2D":
        "在库中选择零件后点击（或双击）：向附加表添加一行，无需插入 2D 图纸",
    "Hãy tích chọn ít nhất 1 bộ.": "请至少勾选 1 套。",
    "Chọn file DXF nhiều linh kiện": "选择多零件 DXF 文件",
    "Không tìm thấy viền phôi nào (layer 'PHOI <dày>').": "未找到任何毛坯轮廓（图层 'PHOI <厚度>'）。",
    "Lỗi xuất hàng loạt:\n{e}": "批量导出出错：\n{e}",
    "Đang dựng 3D từng linh kiện...": "正在逐个生成零件 3D...",
    "Đang dựng 3D: {i}/{n}  {name}": "正在生成 3D：{i}/{n}  {name}",
    "Đang vẽ hình xem trước...": "正在绘制预览图...",
    "Đang đọc bản vẽ...": "正在读取图纸...",
    "Đang vẽ bản vẽ...": "正在绘制图纸...",
    "Đang kiểm tra lại bản vẽ...": "正在重新检查图纸...",
    "Đã mở bản vẽ. Bấm XUẤT 3D (F6) để dựng mô hình.": "图纸已打开。点击“生成 3D”(F6) 建立模型。",
    "Đang xuất bản vẽ PDF...": "正在导出PDF图纸...",
    "Đang xuất hình chiếu đứng...": "正在导出主视图...",
    "Đang xuất khung bản vẽ...": "正在导出图框...",
    "Đang xuất PDF khung bản vẽ...": "正在导出图框PDF...",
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
    "File vừa mở (bấm để mở lại):": "最近打开的文件（点击重新打开）：",
    "Bấm đúp vào tên bộ: chỉ mở bộ đó.": "双击组名：只打开该组。",
    "Đóng cửa sổ này, không xuất file. Thông số đã điền vẫn được giữ cho lần mở sau.":
        "关闭此窗口，不导出文件。已填写的参数会保留到下次打开。",
    "{n} linh kiện có cảnh báo.": "{n} 个零件有警告。",
    "{file}: {n} linh kiện. Bấm vào hình nhỏ để phóng to. Viền đỏ: có lỗi, viền vàng: có cảnh báo.":
        "{file}：共 {n} 个零件。点击小图可放大。红框：有错误；黄框：有警告。",
    "{file}: {n} linh kiện. Bấm vào hình nhỏ để phóng to. Linh kiện có vấn đề có viền đỏ.":
        "{file}：共 {n} 个零件。点击小图可放大。有问题的零件显示红框。",
    "Bấm để phóng to": "点击放大",
    "Lắp ghép": "装配",
    "Linh kiện ({n})": "零件（{n}）",
    "Vị trí": "位置",
    "Tấm nền": "底板", "Lắp trên": "装在上方", "Lắp dưới": "装在下方", "Chốt": "销",
    "Nét cạnh": "边线", "Khung dây (nhìn xuyên)": "线框（透视）",
    "PDF xuất đúng mức tách đang chọn": "PDF 按当前分离程度导出",
    "Chiều cao lắp lấy theo hình chiếu đứng (block HC_…) trong bản vẽ; không có thì theo tên block.":
        "装配高度按图中的主视图（HC_… 块）；没有则按块名称。",
    "Xuất hình chiếu đứng": "导出主视图",
    "Xuất BOM Excel": "导出 BOM Excel",
    "Hình chiếu để xem": "参考视图", "Xuất hình chiếu để xem": "导出参考视图", "Đang xuất hình chiếu...": "正在导出视图...",
    "Hình chiếu đứng – trước": "主视图 – 前", "Hình chiếu đứng – sau": "主视图 – 后",
    "Hình chiếu cạnh – trái": "侧视图 – 左", "Hình chiếu cạnh – phải": "侧视图 – 右",
    "Cả 4 hình trong 1 file": "四个视图放在一个文件",
    "DXF hình chiếu trước / sau / trái / phải, mỗi linh kiện 1 block. Chỉ để xem: chép vào bản vẽ hay kéo đi đâu cũng "
    "không đổi chiều cao lắp":
        "前 / 后 / 左 / 右视图 DXF，每个零件一个块。仅供查看：复制到图纸或移动都不会改变装配高度",
    "Tổng thể": "总装", "Đang tách bộ lắp ghép theo hạng mục...": "正在按项目拆分装配组...",
    "BẢN VẼ LẮP TỔNG THỂ {codes}": "总装配图 {codes}", "Sửa ở từng hạng mục (ô Bộ lắp ráp)": "请在各项目中修改（装配组选框）",
    "Tổng thể chỉ để kiểm tra vị trí giữa các hạng mục. BOM, số bộ, ngày giao: chọn từng hạng mục ở ô Bộ lắp ráp.":
        "总装仅用于检查各项目之间的位置。BOM、套数、交期：请在装配组选框中选择各项目。",
    "Góc xoay bộ jig trên PDF": "PDF 中治具的旋转角度", "Tự chọn góc cho hình to nhất": "自动选择使图形最大的角度",
    "Xoay bộ jig (0° = nhìn mặt trước):": "旋转治具（0° = 正对前面）：",
    "Nhìn từ trên xuống (90° = nhìn thẳng đứng):": "俯视角度（90° = 垂直俯视）：",
    "Nghiêng hình (180° = lật ngược trên dưới):": "图形倾斜（180° = 上下颠倒）：",
    "Chú thích trên hình:": "图上标注：", "Bấm để tắt chú thích này": "点击隐藏此标注", "Hoàn tác": "撤销",
    "Bấm vào chữ trên hình hoặc bỏ tích để tắt. Chỉ áp dụng cho lần xuất này.": "点击图上文字或取消勾选即可隐藏，仅对本次导出有效。",
    "Trả lại lần tắt chú thích hoặc sửa chữ ghi thêm vừa rồi (Ctrl+Z)": "撤销上一次隐藏标注或修改附加文字（Ctrl+Z）",
    "In bảng BOM": "打印 BOM 表", "Tắt bảng thì trang quay ngang, hình to ra. Chỉ áp dụng cho lần xuất này.": "关闭后页面改为横向，图形更大。仅对本次导出有效。",
    "Chữ ghi thêm:": "附加文字：", "Thêm chữ…": "添加文字…", "Sửa chữ…": "修改文字…", "Xoá chữ": "删除文字", "Đồng ý": "确定",
    "Kéo chữ trên hình để dời chỗ, bấm đúp để sửa. Được nhớ theo bản vẽ khi xuất.": "拖动图上文字可移动，双击可修改。导出时随图纸保存。",
    "Chữ ghi thêm trên PDF": "PDF 附加文字", "Nội dung (Enter để xuống dòng):": "内容（按 Enter 换行）：",
    "Chiều cao chữ khi in (mm):": "打印字高 (mm)：",
    "Lưu góc nhìn": "保存视角", "Đã lưu góc nhìn": "视角已保存",
    "Nhớ góc này cho các lần xuất PDF sau, kể cả bản vẽ khác chưa chọn góc riêng": "以后导出 PDF 时沿用此视角，包括尚未单独选择视角的其他图纸",
    "Không lưu được góc nhìn: {e}": "无法保存视角：{e}",
    "Lấy góc đang xem trên hình 3D": "使用当前 3D 视角", "Đang dựng bản vẽ PDF...": "正在生成 PDF 图纸...",
    "Chiều cao bộ phụ:": "副装配组高度：", "Theo bản vẽ ({z} mm)": "按图纸（{z} mm）",
    "Mặt trên tấm BASE bộ phụ so với mặt trên tấm BASE bộ chính: dương là cao hơn, âm là thấp hơn. "
    "Cả bộ phụ dời theo, bản vẽ DXF không bị sửa":
        "副组 BASE 底板上表面相对主组 BASE 上表面：正数更高，负数更低。整个副组随之移动，不会修改 DXF 图纸",
    "Ẩn tiêu chuẩn": "隐藏标准件", "Hiện tiêu chuẩn": "显示标准件", "Ẩn tất cả": "全部隐藏",
    "Ẩn va chạm": "隐藏干涉", "Hiện va chạm ({n})": "显示干涉（{n}）",
    "Ẩn / hiện tất cả linh kiện tiêu chuẩn. Linh kiện ẩn cũng không vào PDF, Excel, STEP":
        "隐藏 / 显示所有标准件。隐藏的零件也不会输出到 PDF、Excel、STEP",
    "Ẩn tất cả linh kiện, rồi tích lại trong bảng những cái cần xem. Linh kiện ẩn cũng không vào PDF, Excel, STEP":
        "隐藏所有零件，再在表中勾选需要查看的。隐藏的零件也不会输出到 PDF、Excel、STEP",
    "Ẩn / hiện tất cả kết quả kiểm tra va chạm: vùng đỏ trên hình 3D và các dòng báo chạm nhau":
        "隐藏 / 显示所有干涉检查结果：3D 中的红色区域和干涉提示",
    "Ẩn": "隐藏", "Ẩn cả {n} cái giống nhau": "隐藏全部 {n} 个相同零件",
    "Hiện tất cả": "全部显示", "Hiện tất cả ({n} đang ẩn)": "全部显示（已隐藏 {n} 个）",
    "Hiện lại mọi linh kiện đã ẩn (bấm Ẩn trên hình 3D hoặc bỏ tích trong bảng)": "重新显示所有已隐藏的零件（在 3D 中点“隐藏”或在表中取消勾选的）",
    "Linh kiện ẩn cũng không vào PDF, Excel, STEP. Bấm \"Hiện tất cả\" ở bảng bên phải để hiện lại":
        "隐藏的零件也不会输出到 PDF、Excel、STEP。点右侧表格的“全部显示”可恢复",
    "Mã linh kiện": "零件编号",
    "Số lượng": "数量",
    "File Excel chỉ gồm linh kiện gia công: mã linh kiện, vật liệu, số lượng": "Excel 文件仅含加工件：零件编号、材质、数量",
    "DXF mỗi linh kiện 1 block, kéo lên / xuống trong CAD để đổi chiều cao": "DXF 中每个零件一个块，在 CAD 中上下拖动即可改变高度",
    "Không được ghi đè lên bản vẽ gốc, hãy chọn tên khác.": "不能覆盖原图，请另选文件名。",
    "Chiều cao theo hình chiếu đứng": "高度按主视图",
    "Không lưu được vị trí lắp: {e}": "无法保存装配位置：{e}",
    "Bỏ qua lỗi": "忽略错误",
    "Hiện lại lỗi đã bỏ qua ({n})": "重新显示已忽略的错误（{n}）",
    "Không lưu được danh sách bỏ qua: {e}": "无法保存忽略列表：{e}",
    "Bỏ qua lỗi đã chọn": "忽略所选错误",
    "Ẩn báo lỗi bạn cho là không phải lỗi (phím Delete). Được nhớ theo bản vẽ này.":
        "隐藏您认为不是错误的提示（Delete 键）。按图纸记忆。",
    "Có {n} linh kiện còn lỗi.": "有 {n} 个零件仍有错误。",
    "Không có linh kiện nào còn lỗi.": "没有零件存在错误。",
    "Xuất STEP": "导出 STEP",
    "Tỉ lệ bản vẽ so với khung": "图纸占图框比例", "Vị trí danh sách layer": "图层列表位置",
    "Tự động (linh kiện dài thì lên trên)": "自动（长零件放在上方）", "Bên trái hình chiếu": "主视图左侧",
    "Phía trên hình chiếu đứng": "主视图上方（立面图上方）",
    "Bản vẽ (cả chữ, kích thước) chiếm tối đa tỉ lệ này của vùng vẽ; khung tự chọn mức nhỏ nhất vừa đủ": "图纸（含文字、尺寸）最多占绘图区的此比例；图框自动选择刚好够用的最小档",
    "In": "打印", "Cài đặt khung bản vẽ": "图框设置", "Cài đặt khung…": "图框设置…", "Chọn…": "选择…",
    "Khung mẫu (DXF)": "图框模板 (DXF)", "Chọn khung mẫu": "选择图框模板", "Khung mẫu": "图框模板",
    "Cỡ chữ kích thước (theo bề rộng khung)": "尺寸字高（按图框宽度）",
    "Cỡ chữ danh sách layer (theo chiều cao khung)": "图层列表字高（按图框高度）",
    "Khoảng cách giữa các khung (theo bề rộng khung)": "图框间距（按图框宽度）",
    "Tự xuất lại PDF khi lưu DXF": "保存DXF时自动重新导出PDF",
    "Chữ kích thước = bề rộng khung / số này (1/100 đến 1/50; số nhỏ = chữ to)": "尺寸字高 = 图框宽度 / 此数（1/100 到 1/50；数越小字越大）",
    "Chữ danh sách layer = chiều cao khung / số này (số nhỏ = chữ to)": "图层列表字高 = 图框高度 / 此数（数越小字越大）",
    "Khung bản vẽ": "图框", "Chưa chọn khung mẫu: chọn file DXF khung của công ty.": "尚未选择图框模板：请选择公司图框DXF文件。",
    "Chưa có linh kiện nào để xuất: tích cột 'In' ở các linh kiện có mã KTDxxxxxx-xx.": "没有可导出的零件：请在编号为KTDxxxxxx-xx的零件上勾选“打印”列。",
    "Xuất khung bản vẽ": "导出图框", "Xem trước bản vẽ in": "预览打印图纸", "Xem trước bản vẽ PDF": "预览PDF图纸",
    "In tất cả": "全部打印", "In tất cả bản vẽ": "打印全部图纸", "Xuất lại PDF": "重新导出PDF", "Mở thư mục PDF": "打开PDF文件夹",
    "DXF các khung cho linh kiện đã tích cột 'In' (điền theo bảng BOM), chép về file gốc rồi sửa": "为已勾选“打印”的零件导出图框DXF（按BOM填写），复制回原图后再修改",
    "PDF của các khung đã có bản vẽ linh kiện trong file DXF gốc": "原DXF中已放入零件图的图框PDF",
    "Chưa có file DXF gốc.": "没有原DXF文件。",
    "Chưa có khung nào có bản vẽ linh kiện bên trong DXF gốc.": "原DXF中还没有放入零件图的图框。",
    "Tự động": "自动", "Màu nền khung 3D:": "3D 背景色：", "Mặc định (trắng)": "默认（白色）", "Hiển thị / PDF": "显示 / PDF",
    "Màu nền khung 3D, PDF có màu, mở PDF sau khi xuất": "3D 背景色、彩色 PDF、导出后打开 PDF", "Tên thay thế": "替换名称", "Tên tiếng Trung": "中文名称", "Xử lý bề mặt": "表面处理",
    "Đổi tên vật liệu": "修改材料名称", "Đổi tên vật liệu…": "修改材料名称…",
    "Thêm vật liệu": "添加材料", "Xoá vật liệu đang chọn": "删除所选材料", "Khối lượng riêng (g/cm³)": "密度 (g/cm³)",
    "Khối lượng riêng của '{n}' phải là số lớn hơn 0.": "“{n}”的密度必须是大于 0 的数字。",
    "SL tổng": "总数量", "SL/bộ": "每套数量", "Trọng lượng/bộ": "每套重量", "Tổng số lượng": "总数量",
    "Số bộ jig cần sản xuất:": "治具生产套数：", "Số bộ sản xuất: {n}": "生产套数：{n}", "Nội dung QR: {q}": "二维码内容：{q}",
    "Mã hạng mục trên PDF:": "PDF 上的项目编号：", "Tự động: {code}": "自动：{code}",
    "Mã in ở tiêu đề bản vẽ PDF: chọn trong danh sách hoặc gõ mã khác. Để trống thì tự lấy mã KTD có nhiều mã bản vẽ nhất trong bộ":
        "打印在 PDF 图纸标题中的编号：可从列表选择或输入其他编号。留空则自动取本套中图号最多的 KTD 编号",
    "Ngày khách đặt đơn:": "客户下单日期：", "Ngày giao hàng:": "交货日期：",
    "Ngày khách đặt đơn: {d}": "客户下单日期：{d}", "Ngày giao hàng: {d}": "交货日期：{d}",
    "Tích để điền ngày; ngày đã điền được in ở đầu bản vẽ PDF": "勾选后填写日期；已填日期会打印在 PDF 图纸顶部",
    "Nội dung QR:": "二维码内容：", "Theo CAD: {q}": "按 CAD：{q}", "Chưa có – gõ vào đây": "尚未填写，请在此输入",
    "Nội dung khắc QR, in ngay trên bảng BOM của PDF. Để trống thì lấy thuộc tính QR của block trong CAD":
        "二维码雕刻内容，打印在 PDF 的 BOM 表上方。留空则取 CAD 图块的 QR 属性",
    "Nội dung QR gõ ở đây khác trong CAD ('{q}'): PDF in theo chữ gõ ở đây.":
        "此处输入的二维码内容与 CAD 中的（'{q}'）不同：PDF 按此处输入的内容打印。",
    "Ngày giao hàng đang sớm hơn ngày khách đặt đơn.": "交货日期早于客户下单日期。",
    "Bộ lắp ráp:": "装配组：",
    "Bản vẽ có {n} linh kiện và {s} bộ lắp ghép (mỗi khung 'lapghep' 1 bộ).\nBạn có muốn xuất hàng loạt 3D (gồm cả lắp ghép) không?":
        "图纸中有 {n} 个零件和 {s} 个装配组（每个 'lapghep' 框一组）。\n是否批量导出3D（含装配）？",
    "Linh kiện gia công": "加工件", "Linh kiện tiêu chuẩn": "标准件", "Bảng phụ": "附加表",
    "LINH KIỆN GIA CÔNG": "加工件", "LINH KIỆN TIÊU CHUẨN": "标准件", "BẢNG PHỤ": "附加表",
    "Chuyển sang bảng phụ": "移到附加表", "Xoá": "删除", "Thêm dòng bảng phụ": "附加表添加行", "Trả về": "移回",
    "Chọn 1 dòng ở bảng trên rồi bấm: linh kiện đó rời sang bảng phụ": "先在上面的表中选一行，再点击：该零件移到附加表",
    "Hãy bấm chọn 1 linh kiện trong bảng trước.": "请先在表中选择一个零件。",
    "Tên / mã linh kiện": "零件名称 / 编号",
    "(để trống)": "（留空）", "Thu gọn bảng": "收起面板", "Bấm tiêu đề cột để sắp xếp, bấm lần nữa để đảo chiều": "点击列标题排序，再次点击反向", "Mở bảng": "展开面板",
    "Tên ghi ở bảng BOM và chú thích của bản vẽ PDF; để trống thì ghi mã bản vẽ": "填入装配图 PDF 的 BOM 表和标注；留空时显示图号",
    "Xuất PDF": "导出 PDF",
    "Phóng to": "放大",
    "Tất cả": "全部",
    "Không dựng được hình": "无法生成模型",
    "Chồng thể tích": "体积干涉",
    "Lỗi khác": "其他错误",
    "Cảnh báo khác": "其他警告",
    "Hiện mọi báo lỗi và cảnh báo": "显示所有错误和警告",
    "Chỉ hiện các block không dựng được khối 3D (hoặc phải dựng tạm theo hình 2D)": "仅显示无法生成 3D 模型（或暂按 2D 图形生成）的块",
    "Chỉ hiện các cặp linh kiện chạm nhau, chồng thể tích": "仅显示相互干涉、体积重叠的零件",
    "Chỉ hiện các lỗi còn lại": "仅显示其余错误",
    "Chỉ hiện cảnh báo và thông tin": "仅显示警告和提示信息",
    "Thu nhỏ": "收起",
    "Phóng to phần cảnh báo hết bảng bên phải": "将警告列表放大到整个右侧面板", "Thu nhỏ phần cảnh báo": "收起警告列表",
    "Chọn tất cả": "全选",
    "Xem lỗi": "查看错误",
    "Bấm đúp vào một dòng để mở linh kiện đó, mũi tên đỏ chỉ đúng chỗ lỗi.": "双击某一行打开该零件，红色箭头指向错误位置。",
    "Danh sách lỗi": "错误列表",
    "Vị trí (X, Y) mm": "位置 (X, Y) mm",
    "Lỗi": "错误",
    "Bản lắp ráp": "装配图",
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
    "Linh kiện": "零件", "Khối lượng": "重量",
    "Nhập 3D → block 2D": "导入 3D → 2D 块",
    "Biến file STEP thành block 2D để chép vào bản vẽ lắp ghép; khi dựng 3D vẫn dùng khối gốc":
        "将 STEP 文件转为 2D 块以复制到装配图中；生成 3D 时仍使用原始实体",
    "Chọn file 3D": "选择 3D 文件",
    "3D → bản vẽ 2D": "3D → 2D 图纸",
    "Hình chiếu": "投影视图",
    "Xuất DXF bộ hình chiếu: hình chiếu bằng ở giữa, 4 hình bên và 4 hình trục đo ở 4 góc (bật / tắt từng hình, xem "
    "trước rồi mới xuất). Lấy từ bản vẽ đang mở hoặc file STEP":
        "导出投影视图 DXF：俯视图居中，四侧 4 个视图，四角 4 个轴测图（可逐个开关，预览后再导出）。来源为当前图纸或 STEP 文件",
    "Xuất hình chiếu của:": "导出以下对象的投影视图：",
    "Bản vẽ đang mở": "当前打开的图纸", "Chọn file STEP...": "选择 STEP 文件...",
    "Đang dựng khối 3D từ bản vẽ...": "正在根据图纸生成 3D 实体...",
    "Bản vẽ còn {n} lỗi. Vẫn xuất hình chiếu? (các nét lỗi sẽ bị bỏ qua)":
        "图纸还有 {n} 个错误。仍要导出投影视图吗？（错误的线条将被忽略）",
    "Lỗi xuất hình chiếu:\n{e}": "导出投影视图出错：\n{e}",
    "Đã xuất {n} hình chiếu vào:\n{fn}": "已导出 {n} 个视图到：\n{fn}",
    "Xuất hình chiếu – {name}": "导出投影视图 – {name}",
    "Xuất hình chiếu": "导出投影视图", "Lưu hình chiếu": "保存投影视图",
    "Không ghi đè lên bản vẽ gốc. Chọn tên file khác.": "不能覆盖原图纸，请选择其他文件名。",
    "Xem trước bản vẽ sẽ xuất ra DXF": "将导出到 DXF 的图纸预览",
    "Hình chiếu bằng": "俯视图", "Hình gốc, luôn có trong bản vẽ": "基准视图，始终包含在图纸中",
    "Bên phải": "右侧", "Nhìn từ bên phải sang": "从右侧看",
    "Bên trái": "左侧", "Nhìn từ bên trái sang": "从左侧看",
    "Bên trên": "上方", "Nhìn từ phía trên bản vẽ xuống": "从图纸上方往下看",
    "Bên dưới": "下方", "Nhìn từ phía dưới bản vẽ lên": "从图纸下方往上看",
    "Trục đo ↖": "轴测 ↖", "Trục đo ↗": "轴测 ↗", "Trục đo ↙": "轴测 ↙", "Trục đo ↘": "轴测 ↘",
    "Hình chiếu trục đo, nhìn từ góc trên bên trái": "轴测图，从左上角看",
    "Hình chiếu trục đo, nhìn từ góc trên bên phải": "轴测图，从右上角看",
    "Hình chiếu trục đo, nhìn từ góc dưới bên trái": "轴测图，从左下角看",
    "Hình chiếu trục đo, nhìn từ góc dưới bên phải": "轴测图，从右下角看",
    "Bật hết": "全部打开", "Tắt hết": "全部关闭",
    "Chỉ nét thấy": "仅可见线", "Cả nét khuất (nét đứt)": "含隐藏线（虚线）",
    "Nét khuất nằm ở layer riêng XEM_KHUAT; hình trục đo luôn chỉ vẽ nét thấy":
        "隐藏线放在单独的 XEM_KHUAT 图层；轴测图始终只画可见线",
    "Chọn đủ Z và X để xem": "选好 Z 和 X 后显示",
    "Xong hướng. Bật / tắt các hình bên phải, xem ổn rồi bấm Xuất hình chiếu.":
        "方向已确定。在右侧开关各视图，确认无误后点击“导出投影视图”。",
    "Bước 1/2: bấm vào mặt quay LÊN, tức mặt nhìn thấy ở hình chiếu bằng (hướng Z).":
        "第 1/2 步：点击朝上的面，即俯视图中看到的面（Z 方向）。",
    "Bước 2/2: bấm vào mặt quay sang PHẢI (hướng X).": "第 2/2 步：点击朝右的面（X 方向）。",
    "Mặt X phải vuông góc với mặt Z. Chọn mặt khác.": "X 面必须与 Z 面垂直，请选择其他面。",
    "Đảo chiều Z": "反转 Z",
    "Xuất file STEP thành bản vẽ DXF gia công: cùng độ sâu chung 1 layer, nét kín, cung tròn thật":
        "将 STEP 文件导出为加工 DXF 图纸：相同深度同一图层，轮廓闭合，真实圆弧",
    "Lưu bản vẽ 2D": "保存 2D 图纸",
    "Đã xuất {n} linh kiện vào:\n{fn}\n\nCác layer: {layers}": "已导出 {n} 个零件到：\n{fn}\n\n图层：{layers}",
    "Chữ / mũi tên khắc ({n} nét) nằm ở layer LASER: khắc sâu 0.1 mm, không theo độ sâu trong file 3D.":
        "刻字 / 箭头（{n} 条线）放在 LASER 图层：雕刻深 0.1 mm，不按 3D 文件中的深度。",
    "Góc / khe có sẵn trong file 3D hẹp hơn dao (số chỗ dao Ø2 không vào hết | dao Ø1.5 không vào hết):\n{list}":
        "3D 文件中原有的圆角 / 窄缝小于刀具（Ø2 刀进不去的处数 | Ø1.5 刀进不去的处数）：\n{list}",
    "⚠ Có {n} mặt cong hoặc nghiêng (không phải vát 45°) không thể hiện được trên bản vẽ. Hãy kiểm tra lại các vị trí đó.":
        "⚠ 有 {n} 个曲面或斜面（非 45° 倒角）无法在图纸上表达，请检查这些位置。",
    "Chọn hướng linh kiện ({i}/{n}) – {name}": "选择零件方向（{i}/{n}）– {name}",
    "Xong. Hướng Y đã tự tính. Nhấn Enter để dùng hướng này.": "完成。Y 方向已自动确定。按 Enter 确认。",
    "Bấm vào mặt phẳng. Mặt cong không xác định được hướng.": "请点击平面，曲面无法确定方向。",
    "Hướng Y phải vuông góc với hướng X.": "Y 方向必须与 X 方向垂直。",
    "Linh kiện 3D: bấm để chọn mặt, kéo để xoay": "3D 零件：点击选面，拖动旋转",
    "Hình 2D sẽ xuất ra DXF": "将导出到 DXF 的 2D 图形",
    "Lấy nét:": "提取线条：", "Toàn bộ các nét (cả nét khuất)": "全部线条（含隐藏线）",
    "Chỉ nét mặt trước (nhìn từ Z)": "仅正面线条（从 Z 向看）",
    "Chỉ nét mặt sau (vẫn theo hướng nhìn từ trên)": "仅背面线条（仍按俯视方向绘制）",
    "{x} × {y} mm, cao {z} mm": "{x} × {y} mm，高 {z} mm",
    "Đảo chiều X": "反转 X", "Chọn lại": "重新选择",
    "Giữ hướng gốc của file": "使用文件原方向",
    "Ốc, chốt, trụ tròn: bấm mặt đầu rồi chọn": "螺丝、销钉、圆柱：点击端面后选择",
    "⬆ Mặt đó hướng LÊN": "⬆ 该面朝上", "⬇ Mặt đó hướng XUỐNG": "⬇ 该面朝下",
    "Xoay 90°": "旋转 90°",
    "Dùng hướng này (Enter)": "使用此方向（Enter）",
    "Lưu file block 2D": "保存 2D 块文件",
    "Lỗi nhập file 3D:\n{e}": "导入 3D 文件出错：\n{e}",
    "Không đọc được file STEP.": "无法读取 STEP 文件。",
    "File 3D không có khối nào.": "3D 文件中没有任何实体。",
    "Đã tạo {n} block trong:\n{fn}\n\nMở file này trong CAD, chọn block, Ctrl+C rồi Ctrl+V vào khung 'lapghep' của bản vẽ lắp ghép.":
        "已在以下文件中创建 {n} 个块：\n{fn}\n\n在 CAD 中打开该文件，选中块，按 Ctrl+C 后 Ctrl+V 粘贴到装配图的 'lapghep' 框内。",
    "Quá nhiều linh kiện, không xếp vừa 1 trang A4.": "零件过多，无法排进一页 A4。",
    "STT": "序号", "Mã bản vẽ": "图号", "Tên linh kiện": "零件名称", "Dài (mm)": "长 (mm)", "Rộng (mm)": "宽 (mm)", "Cao (mm)": "高 (mm)",
    "SL": "数量", "Trọng lượng": "重量", 
    "Xuất bản vẽ lắp ráp PDF": "导出装配图 PDF",
    "BẢN VẼ LẮP GHÉP VÀ BOM HẠNG MỤC {code}": "项目 {code} 装配图及 BOM 表",
    "Kích thước tổng: {x} × {y} × {z} mm (dài × rộng × cao)": "总尺寸：{x} × {y} × {z} mm（长 × 宽 × 高）",
    "Vật liệu: {m}": "材料：{m}", "Trọng lượng: {m}": "重量：{m}",
    "Lỗi xuất PDF:\n{e}": "导出 PDF 出错：\n{e}",
    "Không ghi được {fn}: file đang mở ở chương trình khác? Đóng lại rồi xuất lại.":
        "无法写入 {fn}：文件是否已在其他程序中打开？请关闭后重新导出。",
    "Không tự cập nhật được PDF khung bản vẽ: {e}": "无法自动更新图框 PDF：{e}",
    "Không ghi được file (đang mở ở CAD / Excel / trình xem PDF, hoặc thư mục không cho ghi). Đóng file đó rồi làm lại:\n{fn}":
        "无法写入文件（已在 CAD / Excel / PDF 阅读器中打开，或文件夹不可写）。请关闭该文件后重试：\n{fn}",
    "Không còn thấy file hoặc thư mục (đã đổi tên, xoá, hay rút ổ đĩa / mất mạng):\n{fn}":
        "找不到文件或文件夹（已改名、删除，或磁盘 / 网络已断开）：\n{fn}",
    "Ổ đĩa đã đầy, không ghi được:\n{fn}": "磁盘已满，无法写入：\n{fn}",
    "Có lỗi ngoài dự kiến, thao tác vừa rồi có thể chưa làm xong:\n{e}\n\nChi tiết đã ghi ở:\n{fn}":
        "发生意外错误，刚才的操作可能未完成：\n{e}\n\n详细信息已记录在：\n{fn}",
    "Thông số hiện tại (sửa lúc {n}) MỚI HƠN bản lưu trạng thái lúc {t}.\nBỏ phần đã làm sau đó để quay về bản lưu?":
        "当前参数（修改于 {n}）比 {t} 保存的状态更新。\n要放弃之后的修改并恢复到已保存的状态吗？",
    "Bản vẽ này chưa có thông số nào, nhưng '{old}' trong cùng thư mục có sẵn thông số đã điền cho {k} linh kiện trùng tên (bản vẽ này có {n} linh kiện).\nDùng lại cho bản vẽ này?":
        "此图纸还没有任何参数，但同一文件夹中的 '{old}' 已为 {k} 个同名零件填写了参数（此图纸共有 {n} 个零件）。\n要用于此图纸吗？",
    "Lúc mở, file này đang bị chương trình khác giữ nên chưa đọc được. Phần mềm không ghi đè để khỏi mất dữ liệu cũ. Đóng chương trình đó rồi mở lại bản vẽ (hoặc cửa sổ này):\n{fn}":
        "打开时该文件被其他程序占用，未能读取。为避免丢失原有数据，软件不会覆盖它。请关闭该程序后重新打开图纸（或此窗口）：\n{fn}",
    "Không đọc được file (đang bị chương trình khác giữ, hoặc không có quyền đọc). Đóng chương trình đó rồi làm lại:\n{fn}":
        "无法读取文件（被其他程序占用，或没有读取权限）。请关闭该程序后重试：\n{fn}",
    "{name}: z {a} → {b} mm, dày {t} mm": "{name}：z {a} → {b} mm，厚 {t} mm",
    "Đóng": "关闭",
    # --- khung 3D
    "Trên": "俯视", "Dưới": "仰视", "Trước": "前视", "Phải": "右视",
    "Sau": "后视", "Trái": "左视", "Phối cảnh": "透视", "Mặt trước (mặt F)": "正面 (F 面)",
    "Mặt sau (mặt B)": "背面 (B 面)",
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
    "Cắt bộ jig bằng mặt phẳng vuông góc trục X (nhìn từ Trái / Phải). Bấm lại để tắt.": "用垂直于 X 轴的平面剖切治具（从左 / 右看）。再次点击关闭。",
    "Cắt bộ jig bằng mặt phẳng vuông góc trục Y (nhìn từ Trước / Sau). Bấm lại để tắt.": "用垂直于 Y 轴的平面剖切治具（从前 / 后看）。再次点击关闭。",
    "Cắt bộ jig bằng mặt phẳng nằm ngang (nhìn từ Trên / Dưới). Bấm lại để tắt.": "用水平面剖切治具（从上 / 下看）。再次点击关闭。",
    "Khoảng cách từ mép trái / mép trước / đáy bộ jig tới mặt cắt": "从治具左边 / 前边 / 底面到剖面的距离",
    "Mặt cắt {axis}:": "剖面 {axis}：", "Giữ lại nửa bên kia của mặt cắt": "保留剖面的另一半",
    "Đảo chiều": "反向", "Kéo mũi tên đỏ trên hình để dời mặt cắt.": "拖动图上的红色箭头可移动剖面。",
    "Đo mặt": "测量面距",
    "Đo khoảng cách giữa 2 mặt: bấm mặt thứ nhất rồi mặt thứ hai. Bấm tiếp mặt khác để đo lại, Esc để bỏ mặt đang chọn.":
        "测量两个面之间的距离：先点第一个面，再点第二个面。继续点其他面可重新测量，按 Esc 取消已选的面。",
    "Đo mặt: bấm mặt thứ nhất trên hình 3D.": "测量面距：请在 3D 图上点击第一个面。",
    "Mặt 1: {name}. Bấm mặt thứ hai.": "面 1：{name}。请点击第二个面。",
    "mặt phẳng": "平面", "mặt cong": "曲面", "mặt trụ {d}": "圆柱面 {d}",
    "Hai mặt nằm trên cùng một mặt phẳng (0 mm)": "两个面在同一平面上（0 mm）",
    "Hai mặt nghiêng nhau {a}°, chỗ gần nhất: {d} mm": "两个面夹角 {a}°，最近处：{d} mm",
    "Tâm tới mặt: {d} mm, khe hở nhỏ nhất: {g} mm": "中心到面：{d} mm，最小间隙：{g} mm",
    "Tâm tới tâm: {d} mm, khe hở nhỏ nhất: {g} mm": "中心到中心：{d} mm，最小间隙：{g} mm",
    "Chỗ gần nhất: {d} mm": "最近处：{d} mm",
    "Tính theo vị trí lắp khít, không theo mức tách.": "按装配到位的位置计算，不受分离程度影响。",
    "Đã lưu ảnh: {fn}": "已保存图片：{fn}",
    "Khối lượng: {m}  (V = {v} cm³, ρ = {r} g/cm³)": "重量：{m}  （V = {v} cm³，ρ = {r} g/cm³）",
    "X={x} Y={y}: vùng thủng / ngoài phôi": "X={x} Y={y}：穿孔区域 / 毛坯之外",
    "X={x} Y={y}: mặt trước sâu {a}, mặt sau sâu {b} → còn lại {c} mm":
        "X={x} Y={y}：正面深 {a}，背面深 {b} → 剩余 {c} mm",
    # --- cài đặt quy tắc đặt tên (GD18)
    "Cài đặt quy tắc đặt tên layer, tên block và danh sách vật liệu": "设置图层/块命名规则与材质列表",
    "Lên": "上移", "Xuống": "下移",
    "Mặc định": "默认",
    "Chọn màu 3D": "选择 3D 颜色",
    "Tên vật liệu": "材质名称", "Khối lượng riêng (g/cm³)": "密度 (g/cm³)", "Màu 3D": "3D 颜色",
    "Khối lượng riêng tính bằng g/cm³ (nhôm 2.70, thép 7.85). Bấm ô màu để chọn màu 3D. Tích cột Mặc định cho vật liệu dùng khi linh kiện chưa chọn. Xoá vật liệu đang dùng trong bản vẽ lắp ghép cũ thì linh kiện đó tự chuyển về vật liệu mặc định.":
        "密度单位 g/cm³（铝 2.70，钢 7.85）。点击颜色格选择 3D 颜色。勾选“默认”列指定零件未选材质时使用的材质。若删除旧装配图中正在使用的材质，该零件将自动改用默认材质。",
    "Phải có ít nhất 1 vật liệu.": "至少要有 1 种材质。",
    "Dòng {r}: tên vật liệu đang để trống.": "第 {r} 行：材质名称为空。",
    "Dòng {r}: tên '{n}' trùng với dòng {o}.": "第 {r} 行：名称“{n}”与第 {o} 行重复。",
    "Dòng {r}: khối lượng riêng phải lớn hơn 0 và không quá {m} g/cm³.": "第 {r} 行：密度必须大于 0 且不超过 {m} g/cm³。",
    "Dòng {r}: màu phải có dạng #RRGGBB.": "第 {r} 行：颜色格式必须为 #RRGGBB。",
    "Vật liệu mặc định '{n}' không có trong danh sách.": "默认材质“{n}”不在列表中。",
    "Không tìm thấy file vật liệu '{fn}', dùng danh sách mặc định.": "找不到材质文件“{fn}”，使用默认列表。",
    "File vật liệu '{fn}' bị hỏng ({err}), đã dùng lại danh sách mặc định.": "材质文件“{fn}”已损坏（{err}），已恢复默认列表。",
    "Không thể lưu vì còn lỗi trong bảng vật liệu:\n\n{errs}": "表格中仍有错误，无法保存材质：\n\n{errs}",
    "Chưa thể xuất file vì còn lỗi trong bảng vật liệu:\n\n{errs}": "表格中仍有错误，暂无法导出：\n\n{errs}",
    "✓ Danh sách vật liệu hợp lệ ({n} vật liệu).": "✓ 材质列表有效（共 {n} 种材质）。",
    "Khôi phục danh sách vật liệu về mặc định ban đầu?": "将材质列表恢复为初始默认值？",
    "Nạp danh sách vật liệu từ file": "从文件载入材质列表",
    "Xuất danh sách vật liệu ra file": "导出材质列表到文件",
    "Cài đặt": "设置",
    "Cài đặt quy tắc đặt tên layer và tên block": "设置图层与块的命名规则",
    "Cài đặt quy tắc đặt tên": "命名规则设置",
    "Chỉ cần gõ từ khoá nhận dạng (không phân biệt chữ hoa/thường, có dấu hay không dấu). "
    "Cú pháp đọc số độ sâu, cỡ vát C, cấp lắp và số chiều cao được giữ cố định để đảm bảo an toàn.":
        "只需填写识别关键字（不区分大小写及越南语声调）。深度数值、倒角 C、安装级数和高度的写法保持固定以确保安全。",
    "Thêm dòng": "添加行",
    "Xoá dòng": "删除行",
    "Khôi phục mặc định": "恢复默认",
    "Nạp từ file…": "从文件加载…",
    "Xuất ra file…": "导出到文件…",
    "Nạp quy tắc tên từ file": "从文件加载命名规则",
    "Xuất quy tắc tên ra file": "将命名规则导出到文件",
    "Tên layer": "图层名称",
    "Tên block": "块名称",
    "Từ khoá nhận dạng": "识别关键字",
    "Vị trí / Loại": "位置 / 类型",
    "Cách viết mẫu": "写法示例",
    "Ghi chú": "说明",
    "Thử tên:": "测试名称：",
    "Lưu": "保存",
    "Quy tắc đọc số chiều cao (cố định): số mm cuối tên block sau dấu '_' là mặt trên linh kiện so với "
    "mặt trên tấm nền (số âm = chìm xuống; dùng dấu chấm thập phân; Tấm nền không cần ghi).":
        "高度数字读取规则（固定）：块名末尾 '_' 后的毫米数为零件顶面相对底板顶面的高度（负数表示下沉；小数用点号；底板无需填写）。",
    "Ví dụ: PHOI 6, F1.5+1.0--2.5, VAT C1 BOT, THR…": "例如：PHOI 6、F1.5+1.0--2.5、VAT C1 BOT、THR…",
    "Ví dụ: A01_BASE, KTD02_Tren1_5, P1_CHOT_-1.5, lapghep…": "例如：A01_BASE、KTD02_Tren1_5、P1_CHOT_-1.5、lapghep…",
    "Gõ thử 1 tên layer hoặc tên block vào ô bên trái để xem kết quả nhận dạng ngay.":
        "在左侧输入框中试填 1 个图层名或块名，即可立即查看识别结果。",
    "{k} <dày>  (vd: {k} 6)": "{k} <厚度>  （如：{k} 6）",
    "{k}<sâu>  (vd: {k}1.2, {k}3)": "{k}<深度>  （如：{k}1.2、{k}3）",
    "{k}<sâu>  (vd: {k}4.2)": "{k}<深度>  （如：{k}4.2）",
    "{k} C<cỡ> [BOT]  (vd: {k} C1)": "{k} C<尺寸> [BOT]  （如：{k} C1）",
    "{k}<góc> sau <sâu>  (vd: {k}90 sau 1.0)": "{k}<角度> sau <深度>  （如：{k}90 sau 1.0）",
    "{k} [VAT C<cỡ>]  (vd: {k})": "{k} [VAT C<尺寸>]  （如：{k}）",
    "<Mã>_{k}  (vd: A01_{k})": "<图号>_{k}  （如：A01_{k}）",
    "<Mã>_{k}<cấp>_<cao>  (vd: A02_{k}1_5)": "<图号>_{k}<级>_<高度>  （如：A02_{k}1_5）",
    "<Mã>_{k}<cấp>_<cao>  (vd: A05_{k}1_-10)": "<图号>_{k}<级>_<高度>  （如：A05_{k}1_-10）",
    "<Mã>_{k}_<cao>  (vd: P1_{k}_5)": "<图号>_{k}_<高度>  （如：P1_{k}_5）",
    "Layer → Loại: {k}  |  {desc}": "图层 → 类型：{k}  |  {desc}",
    "Layer → Loại: {k} (khớp từ khoá bỏ qua đã khai báo)": "图层 → 类型：{k}（匹配已声明的忽略关键字）",
    "Layer → Loại: {k} (không khớp từ khoá gia công nào)": "图层 → 类型：{k}（未匹配任何加工关键字）",
    "Layer → Bỏ qua  |  Nếu là Block → {b}": "图层 → 忽略  |  若为块名 → {b}",
    "Block → Loại: {k}": "块 → 类型：{k}",
    "Block → {b}": "块 → {b}",
    "Block → Không đọc được vị trí lắp  |  Nếu là Layer → {k} ({desc})":
        "块 → 无法读取安装位置  |  若为图层名 → {k}（{desc}）",
    "Block → Không đọc được (cần dạng <Mã>_BASE, <Mã>_Z<chiều cao> hoặc <Mã>_CHOT_<chiều cao>)":
        "块 → 无法读取（需写成 <图号>_BASE、<图号>_Z<高度> 或 <图号>_CHOT_<高度>）",
    "Mã: {c} · Vị trí: {r}": "图号：{c} · 位置：{r}",
    "Mã: {c} · Vị trí: {r} · Cao so với mặt tấm nền: {g} mm": "图号：{c} · 位置：{r} · 相对底板顶面高度：{g} mm",
    "Mã: {c} · Vị trí: {r} (cấp {lv}) · Cao so với mặt tấm nền: {g} mm": "图号：{c} · 位置：{r}（{lv} 级）· 相对底板顶面高度：{g} mm",
    "✓ Bộ quy tắc hợp lệ ({a} từ khoá layer, {b} từ khoá block).":
        "✓ 规则有效（{a} 个图层关键字，{b} 个块关键字）。",
    "… và {n} lỗi khác.": "… 以及其他 {n} 个错误。",
    "Khôi phục toàn bộ từ khoá layer và block về mặc định ban đầu?":
        "是否将全部图层与块关键字恢复为初始默认设置？",
    "Chưa thể xuất file vì còn lỗi quy tắc:\n\n{errs}": "规则中仍有错误，无法导出文件：\n\n{errs}",
    "Không thể lưu vì còn lỗi trong bảng quy tắc:\n\n{errs}": "规则表中仍有错误，无法保存：\n\n{errs}",
    "Không ghi được file:\n{e}": "无法写入文件：\n{e}",
    "Đã áp dụng quy tắc đặt tên mới và phân tích lại bản vẽ. Bấm XUẤT 3D để dựng lại.":
        "已应用新的命名规则并重新分析图纸。请点击“生成 3D”重新构建模型。",
    "Đã lưu quy tắc đặt tên mới.": "已保存新的命名规则。",
    "Không tìm thấy file quy tắc tên '{fn}', dùng quy tắc mặc định.":
        "找不到命名规则文件 '{fn}'，已使用默认规则。",
    "File quy tắc tên '{fn}' bị hỏng ({err}), đã dùng lại quy tắc mặc định.":
        "命名规则文件 '{fn}' 已损坏（{err}），已恢复使用默认规则。",
    "[Tên layer] Dòng {r}: loại '{k}' không hợp lệ.": "[图层名称] 第 {r} 行：类型 '{k}' 无效。",
    "[Tên layer] Dòng {r}: từ khoá không được để trống.": "[图层名称] 第 {r} 行：关键字不能为空。",
    "[Tên layer] Dòng {r} ('{kw}'): chỉ dùng chữ cái, chữ số, khoảng trắng hoặc gạch nối (không gõ ký hiệu đặc biệt).":
        "[图层名称] 第 {r} 行（'{kw}'）：仅允许使用字母、数字、空格或连字符（请勿输入特殊符号）。",
    "[Tên layer] Dòng {r} ('{kw}'): loại '{kind}' có số đi kèm phía sau nên từ khoá không được kết thúc bằng chữ số.":
        "[图层名称] 第 {r} 行（'{kw}'）：类型“{kind}”后面带数值，关键字不能以数字结尾。",
    "[Tên layer] Dòng {r} ('{kw}'): trùng từ khoá với dòng {r0} ('{kw0}' – {kind0}).":
        "[图层名称] 第 {r} 行（'{kw}'）：与第 {r0} 行（'{kw0}' – {kind0}）关键字重复。",
    "[Tên layer] Dòng {r} ('{kw}'): trùng từ khoá đã khai báo ở dòng {r0}.":
        "[图层名称] 第 {r} 行（'{kw}'）：与第 {r0} 行已声明的关键字重复。",
    "[Tên layer] Dòng {r} ('{kw}'): nằm lọt / gây nhập nhằng với dòng {r0} ('{kw0}' – ví dụ '{ex}' khớp cả hai).":
        "[图层名称] 第 {r} 行（'{kw}'）：与第 {r0} 行（'{kw0}'）包含冲突 / 产生歧义（例如 '{ex}' 同时匹配两者）。",
    "[Tên layer] Dòng {r} ('{kw}'): nằm lọt trong từ khoá dòng {r0} ('{kw0}') gây nhập nhằng.":
        "[图层名称] 第 {r} 行（'{kw}'）：包含于第 {r0} 行关键字（'{kw0}'）中，会产生识别歧义。",
    "[Tên block] Dòng {r}: vị trí '{k}' không hợp lệ.": "[块名称] 第 {r} 行：位置 '{k}' 无效。",
    "[Tên block] Dòng {r}: từ khoá không được để trống.": "[块名称] 第 {r} 行：关键字不能为空。",
    "[Tên block] Dòng {r} ('{kw}'): từ khoá vị trí không được chứa dấu '_' (dấu '_' dùng ngăn cách Mã_VịTrí_KheHở).":
        "[块名称] 第 {r} 行（'{kw}'）：位置关键字不能包含 '_'（'_' 用于分隔 图号_位置_间隙）。",
    "[Tên block] Dòng {r} ('{kw}'): chỉ dùng chữ cái, chữ số hoặc khoảng trắng (không gõ ký hiệu đặc biệt).":
        "[块名称] 第 {r} 行（'{kw}'）：仅允许使用字母、数字或空格（请勿输入特殊符号）。",
    "[Tên block] Dòng {r} ('{kw}'): vị trí '{role}' có số cấp đi kèm nên từ khoá không được kết thúc bằng chữ số.":
        "[块名称] 第 {r} 行（'{kw}'）：位置“{role}”后面带级数，关键字不能以数字结尾。",
    "[Tên block] Dòng {r} ('{kw}'): trùng từ khoá với dòng {r0} ('{kw0}' – {role0}).":
        "[块名称] 第 {r} 行（'{kw}'）：与第 {r0} 行（'{kw0}' – {role0}）关键字重复。",
    "[Tên block] Dòng {r} ('{kw}'): trùng từ khoá đã khai báo ở dòng {r0}.":
        "[块名称] 第 {r} 行（'{kw}'）：与第 {r0} 行已声明的关键字重复。",
    "[Tên block] Dòng {r} ('{kw}'): nằm lọt trong từ khoá dòng {r0} ('{kw0}') gây nhập nhằng.":
        "[块名称] 第 {r} 行（'{kw}'）：包含于第 {r0} 行关键字（'{kw0}'）中，会产生识别歧义。",
    # --- ghi chú mặc định trong bảng Cài đặt quy tắc tên
    "Biên dạng phôi, theo sau là chiều dày mm (vd: PHOI 6, PHOI6)":
        "毛坯外轮廓，后接厚度 mm（如：PHOI 6、PHOI6）",
    "Phay mặt trước, theo sau là độ sâu mm (vd: F1.2, F1.5+1.0--2.5)":
        "正面铣削，后接深度 mm（如：F1.2、F1.5+1.0--2.5）",
    "Phay mặt sau, theo sau là độ sâu mm (vd: B4.2, B2.5)":
        "背面铣削，后接深度 mm（如：B4.2、B2.5）",
    "Phay thủng hết chiều dày": "铣穿整个厚度",
    "Phay thủng (tiếng Việt có/không dấu: Thông, THONG)": "铣穿通孔（越南语有无声调均可：Thông、THONG）",
    "Vát 45° cạnh C, thêm BOT là mặt sau (vd: VAT C1, VAT 0.5+C1 BOT)":
        "45° 倒角 C，加 BOT 表示背面（如：VAT C1、VAT 0.5+C1 BOT）",
    "Đường tâm dao vát V: <từ khoá><góc> sau <sâu> (vd: V90 sau 1.0)":
        "V 型倒角刀中心线：<关键字><角度> sau <深度>（如：V90 sau 1.0）",
    "Đảo / chốt giữ lại, có thể vát đỉnh C (vd: DAO, DAO VAT C0.2, BOT DAO)":
        "保留的岛 / 凸台，可倒顶角 C（如：DAO、DAO VAT C0.2、BOT DAO）",
    "Khắc laser (chỉ hiển thị, kiểm tra chữ trên vùng phay)": "激光刻字（仅显示，检查文字是否落在铣削区）",
    "Khắc chữ / khắc laser (vd: KHAC, KHAC CHU)": "刻字 / 激光刻字（如：KHAC、KHAC CHU）",
    "Khắc chữ (tiếng Trung)": "中文“刻字”关键字",
    "Khắc laser (tiếng Trung)": "中文“激光”关键字",
    "Khung chữ nhật bao các block của bộ lắp ghép": "包住装配各零件块的矩形框",
    "Khung chữ nhật giới hạn vùng bản vẽ cần xuất": "限定需要导出的图纸范围矩形框",
    "Layer mặc định của CAD (bỏ qua, không cảnh báo)": "CAD 默认图层（忽略，不提示异常）",
    "Layer điểm kích thước của CAD (bỏ qua, không cảnh báo)": "CAD 标注定义点图层（忽略，不提示异常）",
    "Tấm nền, đáy ở z = 0, không ghi chiều cao (vd: A01_BASE)": "底板，底面在 z = 0，无需写高度（如：A01_BASE）",
    "Tách lên trên, cấp 1, 2…; số cuối là chiều cao so mặt tấm nền (vd: A02_Tren1_5)": "向上分离，级数 1、2…；末尾数字为相对底板顶面的高度（如：A02_Tren1_5）",
    "Tách xuống dưới, cấp 1, 2…; số cuối là chiều cao so mặt tấm nền (vd: A05_Duoi1_-10)": "向下分离，级数 1、2…；末尾数字为相对底板顶面的高度（如：A05_Duoi1_-10）",
    "Chốt trục đứng, ghi kèm độ nhô so với mặt BASE (vd: P1_CHOT_5)": "垂直销类零件，后接高出底板顶面的距离（如：P1_CHOT_5）",
    "Tên block dùng làm khung bao bộ lắp ghép": "用作装配外框的块名称",
}

from .i18n_chi_phi import ZH_CHI_PHI  # noqa: E402  – phần chi phí (core/cost.py)

from .i18n_thiet_ke import PATTERNS_THIET_KE, ZH_THIET_KE  # noqa: E402  – cửa sổ Thiết kế 3D
from .i18n_han_song import ZH_HAN_SONG  # noqa: E402  – mô phỏng hàn sóng

for _k, _v in (*ZH_CHI_PHI.items(), *ZH_THIET_KE.items(), *ZH_HAN_SONG.items()):
    ZH.setdefault(_k, _v)

# --------------------------------------------------------------------------- thông báo kiểm tra bản vẽ
# (mẫu tiếng Việt -> mẫu tiếng Trung); {tên} khớp phần thay đổi. Nhóm 'w' = cụm "N vị trí…", 'why' = lý do.
PATTERNS = [
    ("Chưa đọc được file thông số '{fn}' (đang bị chương trình khác giữ): mở lại bản vẽ rồi hãy sửa, thông số sửa lúc này không được lưu.",
     "未能读取参数文件 '{fn}'（被其他程序占用）：请重新打开图纸后再修改，此时的修改不会保存。"),
    ("Không kiểm được chạm nhau cho {n} linh kiện vì khối 3D bị hở: {names}. Hãy tự xem trên hình 3D.",
     "{n} 个零件的 3D 实体不封闭，无法检查干涉：{names}。请在 3D 视图中自行确认。"),
    ("Layer '{n}': không dựng được chữ khắc ({e}), 3D và STEP sẽ THIẾU chữ trên layer này.",
     "图层 '{n}'：无法生成雕刻文字（{e}），3D 和 STEP 中将缺少该图层的文字。"),
    ("Layer '{n}' có {what} không đọc được thành nét nên KHÔNG được gia công. Dùng lệnh EXPLODE (X) trong CAD rồi lưu lại.",
     "图层 '{n}' 有 {what} 无法读取为线条，因此不会加工。请在 CAD 中用 EXPLODE (X) 分解后重新保存。"),
    ("Đã xuất {n} khung: {fn}", "已导出 {n} 个图框：{fn}"),
    ("{n} linh kiện không đọc được hình dạng nên bị bỏ qua.", "{n} 个零件无法读取形状，已跳过。"),
    ("Lỗi xuất khung:\n{e}", "导出图框出错：\n{e}"),
    ("{n} bản vẽ", "{n} 张图纸"),
    ("Nội dung QR '{q}' gõ từ lúc bản vẽ chưa chia nhiều bộ, kiểm tra lại có đúng của bộ này không.",
     "二维码内容 '{q}' 是在图纸尚未分为多套时输入的，请确认是否属于本套。"),
    ("Bảng phụ: bản vẽ không còn block '{b}', đã bỏ dòng này.", "附加表：图纸中已没有图块 '{b}'，该行已删除。"),
    ("Block '{b}': không tìm thấy file 3D '{f}', dựng tạm theo hình 2D.",
     "块 '{b}'：找不到 3D 文件 '{f}'，暂按 2D 图形生成。"),
    ("Block '{b}': không đọc được file 3D ({e}), dựng tạm theo hình 2D.",
     "块 '{b}'：无法读取 3D 文件（{e}），暂按 2D 图形生成。"),
    ("Block '{b}': bị phóng to/thu nhỏ trong CAD, khối 3D vẫn giữ kích thước thật.",
     "块 '{b}'：在 CAD 中被缩放，3D 实体仍保持实际尺寸。"),
    ("Mức tách các chi tiết: {p}%", "零件分离程度：{p}%"),
    ("File lưu vị trí lắp bị hỏng, dùng vị trí theo tên block.", "装配位置文件已损坏，按块名称确定位置。"),
    ("Khung 'lapghep' có {n} đối tượng không phải block, đã bỏ qua.", "'lapghep' 框内有 {n} 个非块对象，已忽略。"),
    ("Vật liệu '{m}' của {b} không còn trong danh sách (Cài đặt → Vật liệu), dùng vật liệu mặc định '{d}'.",
     "{b} 的材质“{m}”已不在列表中（设置 → 材质），改用默认材质“{d}”。"),
    ("Block '{b}' lòi ra ngoài mép khung 'lapghep' (quanh {x}, {y}): kiểm tra khung có đủ rộng không.",
     "块 '{b}' 超出 'lapghep' 框边缘（约 {x}, {y}）：请检查框是否足够大。"),
    ("Block '{b}' vắt ngang mép khung 'lapghep' nhưng tâm nằm ngoài khung (quanh {x}, {y}): "
     "KHÔNG được tính vào bộ lắp ghép.",
     "块 '{b}' 跨在 'lapghep' 框边缘，但中心在框外（约 {x}, {y}）：不计入装配体。"),
    ("Block '{b}' bị chèn trùng {n} lần cùng một chỗ (quanh {x}, {y}): xoá bản thừa, nếu không BOM đếm thừa số lượng.",
     "块 '{b}' 在同一位置重复插入 {n} 次（约 {x}, {y}）：请删除多余的，否则 BOM 数量会多算。"),
    ("{n} linh kiện KTD chưa ghi thuộc tính Vật-liệu trong CAD (lệnh ABH): {ds}.",
     "{n} 个 KTD 零件在 CAD 中未填写 Vật-liệu 属性（命令 ABH）：{ds}。"),
    ("Block '{b}': các lần chèn ghi Vật-liệu khác nhau ({ds}), tạm lấy '{m}' – sửa cho giống nhau trong CAD.",
     "块 '{b}'：各次插入填写的 Vật-liệu 不同（{ds}），暂取 '{m}' —— 请在 CAD 中改为一致。"),
    ("Vật liệu '{m}' (thuộc tính Vật-liệu của {b}) chưa có trong danh sách (Cài đặt → Vật liệu): "
     "BOM ghi nguyên chữ, khối lượng tính tạm {d} g/cm³.",
     "材质“{m}”（{b} 的 Vật-liệu 属性）不在列表中（设置 → 材质）：BOM 照原文填写，重量暂按 {d} g/cm³ 计算。"),
    ("Khung 'lapghep' trống: không có block nào.", "'lapghep' 框内为空：没有任何块。"),
    ("Khung 'lapghep' chưa khép kín nên không nhận được bộ lắp ghép.",
     "'lapghep' 框未闭合，无法识别装配体。"),
    ("Lỗi xuất Excel:\n{e}", "导出 Excel 出错：\n{e}"),
    ("Lỗi xuất hình chiếu:\n{e}", "导出视图出错：\n{e}"),
    ("Đã lưu: {fn}\n\nMở trong CAD, chép các block HC_… vào bản vẽ gốc (ngoài khung 'lapghep'), kéo lên / "
     "xuống để đổi chiều cao, rồi mở lại bản vẽ gốc trong phần mềm.",
     "已保存：{fn}\n\n在 CAD 中打开，把 HC_… 块复制到原图（'lapghep' 框外），上下拖动改变高度，然后在本软件中重新打开原图。"),
    ("Hình chiếu đứng thiếu block của tấm BASE (hoặc có 2 block BASE khác độ cao) nên không đo được chiều cao, "
     "đang dùng chiều cao theo tên block.", "主视图缺少 BASE 底板的块（或有两个高度不同的 BASE 块），无法量高度，暂按块名称。"),
    ("Hình chiếu đứng có nhiều block '{b}' ở độ cao khác nhau, không biết lấy block nào: đang dùng chiều cao "
     "theo tên block.", "主视图中有多个高度不同的 '{b}' 块，无法确定用哪一个：暂按块名称。"),
    ("Không có trong hình chiếu đứng, lấy chiều cao theo tên block: {names}.", "主视图中没有，按块名称取高度：{names}。"),
    ("Hình chiếu đứng đã cũ so với bản vẽ ({names}): nên xuất lại và thay block.",
     "主视图已过期（{names}）：请重新导出并替换块。"),
    ("Chiều cao {n}/{m} linh kiện lấy theo hình chiếu đứng.", "{n}/{m} 个零件的高度按主视图。"),
    ("Block cụm '{b}': tự mở lấy {n} linh kiện bên trong.", "组合块 '{b}'：已自动展开，读取其中 {n} 个零件。"),
    ("Vị trí từng đổi trong bảng lắp ghép không còn dùng ({names}): chỉnh trên hình chiếu đứng hoặc sửa tên block.",
     "以前在装配表中改过的位置已不再使用（{names}）：请在主视图中调整或修改块名称。"),
    ("Block '{b}': tên không ghi vị trí lắp, tạm đặt lên trên tấm nền (chỉnh trên hình chiếu đứng hoặc sửa tên block).",
     "块 '{b}'：名称未注明装配位置，暂放在底板上方（请在装配表中重新选择）。"),
    ("Block '{b}': không có viền phôi (layer 'PHOI <dày>') nên không dựng được.",
     "块 '{b}'：没有毛坯轮廓（图层 'PHOI <厚度>'），无法生成。"),
    ("Block '{b}': có nhiều viền phôi, mỗi block chỉ được 1 linh kiện.", "块 '{b}'：有多个毛坯轮廓，每个块只能是 1 个零件。"),
    ("Block '{b}': bản vẽ còn {n} lỗi (xem khi xuất hàng loạt linh kiện), các nét lỗi bị bỏ qua.",
     "块 '{b}'：图纸仍有 {n} 个错误（可在批量导出零件时查看），有错误的线条已忽略。"),
    ("Thiếu tấm BASE trong khung lắp ghép.", "装配框内缺少 BASE 底板。"),
    ("Có {n} block BASE, chỉ cần đúng 1 (lấy '{b}').", "有 {n} 个 BASE 块，只需 1 个（取 '{b}'）。"),
    ("Muốn ghép bộ phụ vào bộ chính: gom cả bộ phụ (gồm tấm BASE của nó) thành 1 block to, tên có đuôi _Z<cao>.",
     "如需将副装配组装到主装配组：请把整个副组（含其 BASE 底板）合成一个大块，块名以 _Z<高度> 结尾。"),
    ("Bộ phụ '{b}' không dựng được tấm BASE nên không xếp được chiều cao.", "副装配组 '{b}' 的 BASE 底板无法生成，无法确定高度。"),
    ("Không rõ bộ nào là bộ chính, tạm lấy '{b}': bộ chính không ghi đuôi _Z<cao> ở tên block to.",
     "无法确定哪个是主装配组，暂取 '{b}'：主组的大块名称不要写 _Z<高度> 后缀。"),
    ("Bộ phụ '{b}': chiều cao trong bản vẽ đã đổi ({x} → {y} mm), bỏ số đã chỉnh trên phần mềm ({z} mm).",
     "副装配组 '{b}'：图纸中的高度已更改（{x} → {y} mm），已取消软件中设置的数值（{z} mm）。"),
    ("Bộ phụ '{b}': mặt trên tấm BASE ở {g} mm so với mặt trên tấm BASE bộ chính (chỉnh trên phần mềm, bản vẽ ghi {d} mm).",
     "副装配组 '{b}'：其 BASE 底板上表面相对主组 BASE 上表面为 {g} mm（在软件中设置，图纸为 {d} mm）。"),
    ("Bộ phụ '{b}': mặt trên tấm BASE ở {g} mm so với mặt trên tấm BASE '{c}' (chỉnh trên phần mềm, bản vẽ ghi {d} mm).",
     "副装配组 '{b}'：其 BASE 底板上表面相对 '{c}' 的 BASE 上表面为 {g} mm（在软件中设置，图纸为 {d} mm）。"),
    ("Bộ phụ '{b}': mặt trên tấm BASE ở {g} mm so với mặt trên tấm BASE bộ chính.",
     "副装配组 '{b}'：其 BASE 底板上表面相对主组 BASE 上表面为 {g} mm。"),
    ("Bộ phụ '{b}': mặt trên tấm BASE ở {g} mm so với mặt trên tấm BASE '{c}'.",
     "副装配组 '{b}'：其 BASE 底板上表面相对 '{c}' 的 BASE 上表面为 {g} mm。"),
    ("'{b}' lơ lửng: không chạm chi tiết nào (kiểm tra số chiều cao trong tên block).",
     "'{b}' 悬空：未接触任何零件（请检查块名称中的高度数值）。"),
    ("'{a}' và '{b}' chạm nhau (thể tích chồng {v} mm³).", "'{a}' 与 '{b}' 相互干涉（重叠体积 {v} mm³）。"),
    ("Đơn vị bản vẽ không phải mm ($INSUNITS={u}). Phần mềm vẫn hiểu là mm.",
     "图纸单位不是毫米 ($INSUNITS={u})。软件仍按毫米处理。"),
    ("Layer '{n}': {t} = {s}, nhưng ghi {d}", "图层 '{n}'：{t} = {s}，但标注为 {d}"),
    ("Layer '{n}': chữ C chỉ dùng cho dao 90°; dao {a}° ghi dạng 'VAT V{b} sau <độ sâu>'",
     "图层 '{n}'：C 尺寸仅用于 90° 刀；{a}° 刀请写成 'VAT V{b} sau <深度>'"),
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
    ("Layer '{n}' có {c} nét trong phôi nhưng không nhận dạng -> bỏ qua. Cần gia công thì bấm dòng này để hiện layer rồi đổi loại.",
     "图层 '{n}' 在毛坯范围内有 {c} 条线但无法识别 -> 已忽略。如需加工，请点击此行显示该图层后更改类型。"),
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
    ("Layer '{n}': vát chém vào khối phía trên mép vát (mép lỗ ở sâu {d}, tên ghi {o}).",
     "图层 '{n}'：倒角会切入倒角边上方的实体（孔边深度 {d}，名称写的是 {o}）。"),
    ("Layer '{n}': mép lỗ ở sâu {d}, tên ghi {o} -> vát không trọn cạnh C{c}.",
     "图层 '{n}'：孔边深度 {d}，名称写的是 {o} -> 倒角 C{c} 不完整。"),
    ("Layer '{n}': mép lỗ ở sâu {d}, vát C{c} từ sâu {o} không chạm tới -> không có vát.",
     "图层 '{n}'：孔边深度 {d}，从深度 {o} 起的 C{c} 倒角碰不到 -> 无倒角。"),
    ("Layer '{n}': nét vát không nằm trên mép phay nào -> bỏ qua khi dựng 3D.",
     "图层 '{n}'：倒角线不在任何铣削边缘上 -> 生成 3D 时忽略。"),
    ("Layer '{n}': nét vát lệch ra ngoài mép phôi {g} mm, quá {m} mm -> bỏ qua khi dựng 3D.",
     "图层 '{n}'：倒角线偏出毛坯边缘 {g} mm，超过 {m} mm -> 生成 3D 时忽略。"),
    ("Vát {n} cạnh", "已倒角 {n} 条边"),
    ("Không vát được {n} nhóm cạnh", "有 {n} 组边无法倒角"),
    ("Khối chính xác bị sai ở quanh X {x}, Y {y} mm tính từ góc phôi: đã thay bằng khối dựng từ hình 3D",
     "精确实体在 X {x}, Y {y} mm 附近（从毛坯角点算起）有误：已改用由 3D 图形生成的实体"),
    ("File STEP khác hình 3D ở quanh X {x}, Y {y} mm tính từ góc phôi", "STEP 文件与 3D 图形在 X {x}, Y {y} mm 附近不一致（从毛坯角点算起）"),
    ("Lỗi phép {c}", "布尔运算 {c} 出错"),
    ("Nét/chữ khắc CNC nằm trên vùng phay ({n}): {c} nét.", "CNC 刻字线条/文字位于铣削区域上（{n}）：{c} 条。"),
    ("Nét/chữ laser nằm trên vùng phay ({n}): {c} nét.", "激光线条/文字位于铣削区域上（{n}）：{c} 条。"),
    ("Layer '{n}': thiếu font, không khắc được chữ '{c}'.", "图层 '{n}'：缺少字体，无法雕刻文字 '{c}'。"),
]

_SIDE = {"mặt trước": "正面", "mặt sau": "背面"}

_WHY = {
    "quy tắc mặc định": "默认规则",
}


def _compile(vi: str):
    parts = re.split(r"\{(\w+)\}", vi)       # [văn bản, tên, văn bản, tên, ...]
    rx = ""
    for i, p in enumerate(parts):
        rx += (f"(?P<{p}>.+?)" if i % 2 else re.escape(p))
    return re.compile(rx, re.S)


_COMPILED = [(_compile(v), z) for v, z in [*PATTERNS, *PATTERNS_THIET_KE]]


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
