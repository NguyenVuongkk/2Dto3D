"""Bản dịch 中文 cho phần chi phí (core/cost.py, ui/cost_dialog.py, ui/cost_settings.py, cột chi phí ở Cài đặt).

Tách file để i18n.py không quá dài; i18n.py gộp dict này vào ZH khi nạp."""

ZH_CHI_PHI = {
    "Chỉ nhận file Excel (.xlsx) hoặc CSV.": "仅支持 Excel (.xlsx) 或 CSV 文件。",
    "File không có thời gian gia công của linh kiện nào (cần khoá 'linh_kien').":
        "文件中没有任何零件的加工时间（需要 'linh_kien' 键）。",
    "Bảng tỷ giá Vietcombank không có CNY.": "Vietcombank 汇率表中没有人民币 (CNY)。",
    "Không đọc được file thời gian: {e}": "无法读取时间文件：{e}",
    "Thiếu thư viện openpyxl để đọc Excel – chạy lại run_windows.bat để cài.":
        "缺少读取 Excel 的 openpyxl 库 – 请重新运行 run_windows.bat 安装。",
    "Vật liệu '{m}' chưa có đơn giá (Cài đặt → Vật liệu).": "材料 '{m}' 尚未设置单价（设置 → 材料）。",
    "Chưa có thời gian gia công.": "尚无加工时间。",
    "Chưa có giá trong kho – bỏ qua.": "价格库中没有价格 – 已忽略。",
    "Dòng {r}: {t}": "第 {r} 行：{t}",
    "Đã nạp {n} linh kiện. Bấm Lưu để ghi vào kho.": "已导入 {n} 个零件。点击“保存”写入价格库。",
    "Đơn giá gia công (giờ máy):": "加工单价（机时）：",
    "Tiền gia công 1 linh kiện = thời gian gia công 1 cái × đơn giá này. Đơn giá vật liệu (đ/kg) và lượng "
    "dư phôi của từng vật liệu nhập ở tab 'Vật liệu'.":
        "单件加工费 = 单件加工时间 × 此单价。各材料的单价（越南盾/kg）和毛坯余量在“材料”页填写。",
    "Kho giá linh kiện mua": "外购零件价格库",
    "Linh kiện tiêu chuẩn (block 'lktc_') và linh kiện nhập từ STEP chỉ tính giá mua 1 cái. Tên block "
    "không cần tiền tố 'lktc_' và đuôi chiều cao (_Z13, _H5): 'daioc-M4' dùng cho mọi 'lktc_daioc-M4_Z..'. "
    "Import nhận Excel (.xlsx) hoặc CSV: cột 1 tên block, cột 2 giá (đ/cái), cột 3 ghi chú.":
        "标准件（块 'lktc_'）和从 STEP 导入的零件只计单件采购价。块名不需要前缀 'lktc_' 和高度后缀"
        "（_Z13、_H5）：'daioc-M4' 适用于所有 'lktc_daioc-M4_Z..'。导入支持 Excel (.xlsx) 或 CSV："
        "第 1 列块名，第 2 列价格（越南盾/件），第 3 列备注。",
    "Nạp từ Excel / CSV…": "导入 Excel / CSV…",
    "Tìm theo tên…": "按名称查找…",
    "Import kho giá linh kiện": "导入零件价格库",
    "Giá (đ/cái)": "价格（越南盾/件）",
    "Tên block": "块名",
    "Lỗi đọc file:\n{e}": "读取文件出错：\n{e}",
    "Kho giá, dòng {r}: giá '{v}' không phải số hợp lệ.": "价格库第 {r} 行：价格 '{v}' 不是有效数字。",
    "Bỏ qua {k} dòng không đọc được giá:": "忽略了 {k} 行无法读取价格的数据：",
    "Đã nhập thời gian cho {n} linh kiện gia công.": "已导入 {n} 个加工零件的时间。",
    "Gia công": "加工",
    "Mua": "外购",
    "Nhập thời gian gia công": "导入加工时间",
    "Nhập thời gian gia công…": "导入加工时间…",
    "Báo cáo chi phí – {n}": "成本报告 – {n}",
    "Chi phí bộ jig – {n}": "治具成本 – {n}",
    "Chi phí 1 bộ (không nhân số bộ). Bấm đúp ô 'Thời gian / cái' để nhập tay thời gian gia công (phút, "
    "hoặc phút:giây), ô 'Giá mua / cái' để nhập giá linh kiện mua – giá tự lưu vào kho, lần sau tự điền. "
    "Để trống = bỏ qua.":
        "单套成本（不乘套数）。双击“时间 / 件”单元格手动输入加工时间（分钟，或 分:秒），双击“采购价 / 件”"
        "输入外购零件价格 – 价格自动存入价格库，下次自动填写。留空 = 忽略。",
    "Cài đặt giá…": "价格设置…",
    "Xuất báo cáo PDF…": "导出 PDF 报告…",
    "Đang lấy tỷ giá Vietcombank…": "正在获取 Vietcombank 汇率…",
    "Không lấy được tỷ giá mới ({e}), dùng tỷ giá lần trước.": "无法获取最新汇率（{e}），使用上次的汇率。",
    "Đơn giá giờ máy: {m}/h": "机时单价：{m}/h",
    "Phôi thô (mm)": "毛坯 (mm)",
    "kg": "kg",
    "Tiền VL / cái": "材料费 / 件",
    "T.gian / cái": "时间 / 件",
    "Tiền GC / cái": "加工费 / 件",
    "Giá mua / cái": "采购价 / 件",
    "Thành tiền": "金额",
    "TỔNG 1 BỘ": "单套合计",
    "(tay)": "（手动）",
    "File thời gian: {f} (nhập lúc {t})": "时间文件：{f}（导入于 {t}）",
    "Chưa nhập file thời gian gia công.": "尚未导入加工时间文件。",
    "Vật liệu: <b>{a}</b> &nbsp;&nbsp; Gia công: <b>{b}</b> &nbsp;&nbsp; Linh kiện mua: <b>{c}</b> "
    "&nbsp;&nbsp;&nbsp; TỔNG 1 BỘ: <b>{t}</b>":
        "材料：<b>{a}</b> &nbsp;&nbsp; 加工：<b>{b}</b> &nbsp;&nbsp; 外购零件：<b>{c}</b> "
        "&nbsp;&nbsp;&nbsp; 单套合计：<b>{t}</b>",
    "BÁO CÁO CHI PHÍ BỘ JIG – {n}": "治具成本报告 – {n}",
    "Ngày lập: {d}": "制表日期：{d}",
    "Linh kiện mua": "外购零件",
    "{n} dòng thiếu dữ liệu (xem cột Ghi chú) – tổng chưa đủ.": "{n} 行缺少数据（见备注列）– 合计不完整。",
    "Tỷ giá bán CNY Vietcombank: 1 ¥ = {r} đ ({t})": "Vietcombank 人民币卖出汇率：1 ¥ = {r} 越南盾（{t}）",
    "Chưa có tỷ giá – đang hiện bằng VNĐ.": "尚无汇率 – 暂以越南盾显示。",
    "Chi phí": "成本",
    "'{v}' không phải số hợp lệ.": "'{v}' 不是有效数字。",
    "Không lưu được: {e}": "无法保存：{e}",
    "Chưa có trong file ({k}) – nhập tay trong 'Kiểm tra chi phí':": "文件中没有（{k} 个）– 请在“成本核算”中手动输入：",
    "Bấm đúp để nhập tay": "双击手动输入",
    "Đơn giá (đ/kg) và lượng dư dùng để tính chi phí: phôi thô = (dài + dư dài) × (rộng + dư rộng) × dày.":
        "单价（越南盾/kg）和余量用于计算成本：毛坯 = (长 + 长余量) × (宽 + 宽余量) × 厚。",
    "Đơn giá (đ/kg)": "单价（越南盾/kg）",
    "Dư dài (mm)": "长余量 (mm)",
    "Dư rộng (mm)": "宽余量 (mm)",
    "Không thể lưu vì còn lỗi ở phần chi phí:\n\n{errs}": "成本部分仍有错误，无法保存：\n\n{errs}",
    "Vật liệu '{n}': '{v}' không phải số hợp lệ (≥ 0).": "材料 '{n}'：'{v}' 不是有效数字（≥ 0）。",
    "File JSON thời gian gia công từng linh kiện (xuất từ phần mềm gia công)": "各零件加工时间的 JSON 文件（由加工软件导出）",
    "Kiểm tra chi phí": "成本核算",
    "Chi phí 1 bộ: vật liệu + gia công + linh kiện mua; xuất báo cáo PDF": "单套成本：材料 + 加工 + 外购零件；导出 PDF 报告",
    "Linh kiện": "零件",
    "Loại": "类型",
    "SL / bộ": "每套数量",
    "Vật liệu": "材料",
    "Khối lượng phôi (kg)": "毛坯重量 (kg)",
    "Tiền vật liệu / cái": "材料费 / 件",
    "Thời gian / cái": "时间 / 件",
    "Tiền gia công / cái": "加工费 / 件",
    "Ghi chú": "备注",
    "STT": "序号",
    "SL": "数量",
    "Đóng": "关闭",
}
