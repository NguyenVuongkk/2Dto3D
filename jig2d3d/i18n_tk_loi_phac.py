"""Bản dịch 中文 các báo lỗi của lõi sketch (`core/sketch_rules.py`, `core/sketch_edit.py`)."""

ZH: dict = {
    "Ràng buộc này mâu thuẫn với các ràng buộc đã có.": "该约束与已有的约束冲突。",
    "Kích thước này làm nét bị lật ngược hoặc biến mất.": "该尺寸会使线条翻转或消失。",
    "Ràng buộc không hợp với các nét đã chọn.": "该约束不适用于所选线条。",
    "Nét của ràng buộc này không còn.": "该约束所引用的线条已不存在。",
    "Khoảng offset quá lớn, không còn nét nào.": "偏移距离过大，没有剩余线条。",
    "Các nét đã chọn chia nhánh, hãy chọn 1 đường liên tục.": "所选线条有分叉，请选择一条连续的线。",
    "Hãy chọn góc giữa 2 nét nối nhau.": "请选择两条相连线条之间的角。",
    "Chỗ này có nhiều hơn 2 nét gặp nhau.": "此处有两条以上的线条相交。",
    "Hai nét ở đây đã nối trơn, không cần bo.": "此处两条线已相切，无需倒圆角。",
    "Bán kính quá lớn so với 2 nét ở góc này.": "半径相对于此角的两条线过大。",
    "Chỉ vát được góc giữa 2 đường thẳng.": "只能对两条直线之间的角倒角。",
    "Hai đường ở đây thẳng hàng, không có góc để vát.": "此处两条直线共线，没有可倒角的角。",
    "Cạnh vát quá lớn so với 2 đường ở góc này.": "倒角尺寸相对于此角的两条直线过大。",
    "Đường tròn không kéo dài được.": "圆不能延伸。",
    "Phía trước không có nét nào để kéo dài tới.": "前方没有可延伸到的线条。",
    "Số lượng phải là số nguyên từ 1 trở lên.": "数量必须是不小于 1 的整数。",
    "Khoảng cách phải khác 0.": "间距不能为 0。",
    "Góc phải khác 0 và không quá 360°.": "角度不能为 0，且不超过 360°。",
    "Tỉ lệ phải lớn hơn 0.": "比例必须大于 0。",
    "Góc quét phải khác 0.": "圆弧角度不能为 0。",
    "Bề rộng rãnh quá lớn so với bán kính cong.": "槽宽相对于弯曲半径过大。",
    "Hai đầu rãnh chồng lên nhau.": "槽的两端重叠。",
    "Số cạnh phải từ 3 tới 100.": "边数必须在 3 到 100 之间。",
    "Không có cung tiếp tuyến đi tới điểm này.": "没有可到达该点的相切圆弧。",
    "Hãy bắt đầu từ đầu 1 nét có sẵn.": "请从已有线条的端点开始。",
}

PATTERNS: list = []
