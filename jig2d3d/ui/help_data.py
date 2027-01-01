"""Dữ liệu Trợ giúp: hướng dẫn, quy tắc đặt tên layer / block (MỘT nguồn duy nhất cho tab Trợ giúp, hộp thoại
"Đối chiếu tên" và kiểm tra khớp README) + hàm lập danh sách tên bất thường (thuần Python, không cần Qt).

Mỗi chuỗi hiển thị là cặp (tiếng Việt, 中文); `T(pair)` chọn theo ngôn ngữ đang dùng. Thêm loại layer mới vào
`core/rules.py` mà quên ghi vào LAYER_RULES thì tests/test_help.py báo đỏ.
"""
from __future__ import annotations

from dataclasses import dataclass

from .. import i18n
from ..core.assembly import parse_block_name
from ..core.naming_config import (
    NamingConfig,
    default_config,
    get_config,
    is_explicit_ignore,
    is_frame_block,
    normalize,
)
from ..core.rules import KINDS, is_gerber_layer

Pair = tuple[str, str]


def T(p: Pair | str) -> str:
    if isinstance(p, str):
        return p
    return p[1] if i18n.get_lang() == "zh" else p[0]


# ----------------------------------------------------------------------------- quy tắc đặt tên layer
@dataclass(frozen=True)
class LayerRuleDoc:
    kind: str                 # khoá của core.rules.KINDS
    pattern: Pair | str       # Layer mẫu (hiển thị)
    meaning: Pair
    example: Pair | str
    samples: tuple            # tên layer thật dùng để kiểm tra khớp với parse_layer (test)


LAYER_RULES: list[LayerRuleDoc] = [
    LayerRuleDoc("PHOI", "PHOI 6 · PHOI6 · PHOI_6 · 6T · A6061 20T · PHOI 6 vat C1 [BOT|TOPBOT]",
                 ("Biên dạng phôi, số sau là chiều dày (mm), có thể bỏ chữ PHOI và ghi số liền chữ T (6T = PHOI 6), hoặc ghi vật liệu trước (A6061 20T, Durostone 5T, FR4 8T). Bắt buộc, 1 đường kín. "
                  "Ghi thêm `vat C<cỡ>` để vát 45° quanh mép phôi: mặt trước (mặc định), BOT = mặt sau, TOPBOT = cả hai.",
                  "毛坯轮廓，后面的数字是厚度 (mm)，也可省略 PHOI，直接写数字加 T（6T = PHOI 6），或在前面写材料（A6061 20T、Durostone 5T、FR4 8T）。必须有，且为 1 条封闭线。"
                  "加写 `vat C<尺寸>` 可在毛坯边缘倒 45° 角：默认正面，BOT = 背面，TOPBOT = 正反两面。"),
                 ("PHOI 6 (phôi dày 6 mm) · 6T · PHOI 5 vat C1 TOPBOT", "PHOI 6（毛坯厚 6 mm）· 6T · PHOI 5 vat C1 TOPBOT"),
                 ("PHOI 6", "PHOI6", "PHOI_6", "6T", "A6061 20T", "Durostone 5T", "FR4 8T", "5T vat C1 BOT", "PHOI 5 vat C1 TOPBOT")),
    LayerRuleDoc("F",
                 ("F<sâu> · F<sâu> vat C<cỡ> · F<trước>+<thêm>--<tổng>",
                  "F<深度> · F<深度> vat C<尺寸> · F<前深>+<追加>--<总深>"),
                 ("Phay mặt trước từ mặt phôi xuống sâu <sâu> mm (đường kín). `+` là cộng độ sâu, `--` ghi tổng. "
                  "Ghi thêm `vat C<cỡ>` để vát 45° luôn mép phay (không cần layer VAT riêng).",
                  "从正面向下铣 <深度> mm（封闭线）。`+` 表示深度相加，`--` 后写总深。"
                  "加写 `vat C<尺寸>` 可同时在铣削边缘倒 45° 角（无需单独的 VAT 图层）。"),
                 "F1.2 · F1.2 vat C1 · F1.47+2.53--4.0",
                 ("F1.2", "F1.2 vat C1", "F1.47+2.53--4.0", "F1.2+1.1")),
    LayerRuleDoc("B",
                 ("B<sâu> · B<sâu> vat C<cỡ> · B<trước>+<thêm>--<tổng>", "B<深度> · B<深度> vat C<尺寸> · B<前深>+<追加>--<总深>"),
                 ("Như F nhưng phay từ mặt sau. `B2.0 vat C1.0` = phay mặt sau sâu 2.0 và vát C1 mép phay đó, chung 1 layer.",
                  "与 F 相同，但从背面铣削。`B2.0 vat C1.0` = 背面铣深 2.0，并在该铣削边缘倒 C1，同一图层。"),
                 "B2.0 vat C1.0 · B4.2 · B1.8+0.3--2.1 · B2.5",
                 ("B2.0 vat C1.0", "B4.2", "B1.8+0.3--2.1", "B2.5")),
    LayerRuleDoc("THR", ("THR · THONG · THR vat <sâu mép>+C<cỡ> · … BOT", "THR · THONG · THR vat <边缘深>+C<尺寸> · … BOT"),
                 ("Phay thủng hết chiều dày (đường kín). Thêm `vat C<cỡ>` để vát mép lỗ (BOT = mặt sau); số trước `+` là "
                  "độ sâu mép lỗ, không ghi = 0 (không tự lấy đáy hốc).",
                  "铣穿整个厚度（封闭线）。加 `vat C<尺寸>` 可给孔口倒角（BOT = 背面）；`+` 前的数字是孔边深度，不写 = 0（不会自动取槽底）。"),
                 "THR · THR vat C1 · THR vat 1.0+C1 BOT", ("THR", "THONG", "Thông", "THR vat C1", "THR vat 1.0+C1 BOT")),
    LayerRuleDoc("VAT",
                 ("VAT C<cỡ> · VAT <sâu mép>+C<cỡ> · … BOT", "VAT C<尺寸> · VAT <边缘深>+C<尺寸> · … BOT"),
                 ("Vát 45° cạnh C tại mép phay; nét vát trùng mép phay, hoặc vẽ lệch ra ngoài mép tối đa 1 mm (C tính từ nét vẽ: lệch 0.2 thì C5 còn 4.8 ở mép). Số trước `+C` là độ sâu của mép vát; "
                  "thêm BOT là vát mặt sau. Cỡ C chỉ dùng cho dao 90°; dao 60° / 120° ghi 'VAT V60 sau <sâu>'.",
                  "在铣削边缘倒 45° 角 C；倒角线与铣削边缘重合，或向外偏移最多 1 mm（C 从所画的线算起：偏 0.2 时 C5 在边缘处为 4.8）。`+C` 前的数字是倒角边缘的深度；加 BOT 表示背面倒角；"
                  "C 尺寸仅用于 90° 刀；60° / 120° 刀请写 'VAT V60 sau <深度>'。"),
                 "VAT C1 · VAT 0.5+C1 · VAT C1 BOT",
                 ("VAT C1", "VAT 0.5+C1", "VAT C1 BOT", "BOT VAT C1")),
    LayerRuleDoc("VTOOL",
                 ("V<góc> sau <sâu> · BOT V<góc> sau <sâu>", "V<角度> sau <深度> · BOT V<角度> sau <深度>"),
                 ("Đường tâm dao vát V (góc dao 90° / 120°…), mũi dao sâu <sâu> mm; BOT là mặt sau. "
                  "Layer `CNC khac chu` hoặc `CNC 刻字`: nét và chữ được khắc bằng dao 90° sâu 0.15 mm (thêm BOT là mặt sau).",
                  "V 形倒角刀的刀心线（刀具角度 90° / 120° 等），刀尖深度 <深度> mm；BOT 表示背面。"
                  "图层 `CNC khac chu` 或 `CNC 刻字`：线条和文字用 90° 刀刻深 0.15 mm（加 BOT 表示背面）。"),
                 "V90 sau 1.0 · VAT V60 sau 5 · BOT V120 sau 3.0",
                 ("V90 sau 1.0", "BOT V120 sau 3.0", "VAT120 sau 3", "VAT V60 sau 5", "CNC khac chu", "CNC 刻字")),
    LayerRuleDoc("DAO",
                 ("DAO · DAO VAT C<cỡ> · BOT DAO", "DAO · DAO VAT C<尺寸> · BOT DAO"),
                 ("Đảo / chốt giữ lại (không phay); có thể vát đỉnh đảo; BOT là mặt sau.",
                  "保留的岛 / 凸台（不铣削）；可对岛顶倒角；BOT 表示背面。"),
                 "DAO · DAO VAT C0.2 · DAO VAT C0.2 BOT",
                 ("DAO", "DAO VAT C0.2", "DAO VAT C0.2 BOT")),
    LayerRuleDoc("LASER", "LASER · KHAC… · 刻字 · 激光",
                 ("Khắc laser: chỉ hiển thị, kiểm tra chữ nằm trên vùng phay.",
                  "激光刻字：仅显示，并检查文字是否位于铣削区域上。"),
                 "LASER · KHAC · 刻字", ("LASER", "KHAC CHU", "刻字", "激光")),
    LayerRuleDoc("LAPGHEP", "lapghep",
                 ("Khung chữ nhật bao các block lắp ghép (hoặc cả khung là 1 block tên lapghep).",
                  "包住装配块的矩形框（也可以把整个框做成名为 lapghep 的块）。"),
                 "lapghep", ("lapghep", "LAP GHEP")),
    LayerRuleDoc("XUAT", "xuatbanve",
                 ("Khung chữ nhật: chỉ xuất những gì nằm trong khung.",
                  "矩形框：只导出框内的内容。"),
                 "xuatbanve", ("xuatbanve", "XUAT BAN VE")),
    LayerRuleDoc("IGNORE",
                 ("tên khác", "其他名称"),
                 ("Không phải gia công: khung, kích thước, ghi chú, hình chiếu… Phần mềm bỏ qua.",
                  "非加工内容：图框、标注、说明、视图等。软件会忽略。"),
                 "0 · Defpoints · KICH THUOC", ("0", "Defpoints", "KICH THUOC")),
]


# ----------------------------------------------------------------------------- quy tắc đặt tên block
@dataclass(frozen=True)
class BlockRuleDoc:
    key: str
    pattern: Pair | str
    role: Pair                # Vị trí / loại block (cột 2, đối xứng với cột "Loại" của bảng layer)
    meaning: Pair
    example: Pair | str
    samples: tuple            # (tên block, pos, cấp, khe) hoặc (tên, None) nếu phải KHÔNG đọc được


BLOCK_RULES: list[BlockRuleDoc] = [
    BlockRuleDoc("BASE", ("<Mã>_BASE", "<图号>_BASE"),
                 ("Tấm nền", "底板"),
                 ("Tấm nền, đáy ở z = 0; không cần ghi khoảng cách. Mỗi bộ có đúng 1 BASE.",
                  "底板，底面在 z = 0；无需写高度。每套只能有 1 个 BASE。"),
                 "A01_BASE", (("A01_BASE", "BASE", 0, 0.0),)),
    BlockRuleDoc("CAO", ("<Mã>_Z<cao>", "<图号>_Z<高度>"),
                 ("Linh kiện lắp", "装配零件"),
                 ("Cách đặt tên nên dùng: <cao> = mặt trên linh kiện so với mặt trên tấm nền (mm). Khi mô phỏng tách, "
                  "hướng và nấc tự tính theo thứ tự xếp chồng.",
                  "推荐命名：<高度> = 零件顶面相对底板顶面的高度 (mm)。模拟分离时方向和层级按叠放顺序自动计算。"),
                 "A02_Z5 · A05_Z-10", (("A02_Z5", "LAP", 0, 5.0), ("A05_Z-10", "LAP", 0, -10.0))),
    BlockRuleDoc("TREN", ("<Mã>_Tren<cấp>_<cao>", "<图号>_Tren<级>_<高度>"),
                 ("Tách lên trên", "向上分离"),
                 ("Cách đặt tên cũ, vẫn đọc được: chỉ lấy <cao>; hướng và nấc tách tự tính.",
                  "旧命名方式，仍可读取：只使用 <高度>；分离方向和层级自动计算。"),
                 "A02_Tren1_5 · A03_Tren1_7 · A04_Tren2_8",
                 (("A02_Tren1_5", "TREN", 1, 5.0), ("A03_Tren1_7", "TREN", 1, 7.0), ("A04_Tren2_8", "TREN", 2, 8.0))),
    BlockRuleDoc("DUOI", ("<Mã>_Duoi<cấp>_<cao>", "<图号>_Duoi<级>_<高度>"),
                 ("Tách xuống dưới", "向下分离"),
                 ("Cách đặt tên cũ, giống Tren.", "旧命名方式，与 Tren 相同。"),
                 "A05_Duoi1_-10 · A06_Duoi2_-14",
                 (("A05_Duoi1_-10", "DUOI", 1, -10.0), ("A06_Duoi2_-14", "DUOI", 2, -14.0))),
    BlockRuleDoc("CHOT", ("<Mã>_CHOT_<cao>", "<图号>_CHOT_<高度>"),
                 ("Chốt", "销"),
                 ("Linh kiện dạng trục, thẳng đứng: PHOI <dài> là chiều dài. Đầu chốt so với mặt trên tấm nền "
                  "đúng <cao> mm.",
                  "轴类零件，垂直放置：PHOI <长度> 为长度。销头相对底板顶面的高度为 <高度> mm。"),
                 "P1_CHOT_5", (("P1_CHOT_5", "CHOT", 0, 5.0),)),
    BlockRuleDoc("CAO_AM", ("<Mã>_Tren1_-0.5", "<图号>_Tren1_-0.5"),
                 ("Chiều cao âm", "负高度"),
                 ("Số ÂM: mặt trên linh kiện chìm xuống dưới mặt tấm nền. Số thập phân dùng dấu chấm.",
                  "负数：零件顶面低于底板顶面。小数用点号。"),
                 "A07_Tren1_-0.5 · P2_CHOT_-1", (("A07_Tren1_-0.5", "TREN", 1, -0.5), ("P2_CHOT_-1", "CHOT", 0, -1.0))),
    BlockRuleDoc("MA_DAI", ("<Mã_có_dấu>_Tren1_0", "<含_图号>_Tren1_0"),
                 ("Mã có dấu _", "含 _ 的图号"),
                 ("Phần mã bản vẽ được phép có dấu `_` (phần mềm đọc từ phải sang trái: chiều cao, vị trí, còn lại là mã).",
                  "图号中允许包含 `_`（软件从右向左读取：高度、位置，其余为图号）。"),
                 "KTD00215_A_Tren1_0", (("KTD00215_A_Tren1_0", "TREN", 1, 0.0),)),
    BlockRuleDoc("FRAME", "lapghep",
                 ("Khung lắp ghép", "装配框"),
                 ("Khung lắp ghép đặt thành 1 block tên `lapghep` (nét bên trong layer nào cũng được).",
                  "也可把装配框做成 1 个名为 `lapghep` 的块（块内线条在任何图层都可以）。"),
                 "lapghep", ()),
    BlockRuleDoc("STEP3D", ("<Mã>_<VịTrí>_<cao> (XDATA)", "<图号>_<位置>_<高度> (XDATA)"),
                 ("Block 3D", "3D 块"),
                 ("Block 3D: tạo bằng nút Nhập 3D → block 2D; mang đường dẫn file STEP trong XDATA nên khi dựng "
                  "lắp ghép dùng đúng khối 3D gốc. Vẫn đặt tên theo quy tắc trên để chọn vị trí.",
                  "3D 块：由“导入 3D → 2D 块”按钮生成；XDATA 中保存 STEP 文件路径，装配时使用原始 3D 实体。"
                  "仍按上述规则命名以确定位置。"),
                 "KTD00215_Tren1_0", ()),
    BlockRuleDoc("SAI", ("tên sai quy tắc", "不符合规则的名称"),
                 ("Sai quy tắc", "命名不合规则"),
                 ("Không đọc được vị trí → phần mềm báo lỗi và tạm đặt Tren1 nằm trên mặt tấm nền; sửa tên block hoặc chỉnh trên hình chiếu đứng.",
                  "无法识别位置 → 软件报错并暂按 Tren1 放在底板顶面上；请修改块名称或在正视图上调整。"),
                 "A09 · A09_Tren · A09_Tren0_0", (("A09", None), ("A09_Tren", None), ("A09_Tren0_0", None))),
]

_DEFAULT_CFG = default_config()
_DEFAULT_LAYER_KWS = {
    k: [r.keyword.strip() for r in _DEFAULT_CFG.layer_rules if r.kind == k]
    for k in KINDS
}
_DEFAULT_LAYER_NOTES = {r.note.strip() for r in _DEFAULT_CFG.layer_rules if r.note.strip()}
_DEFAULT_BLOCK_KWS = {
    role: [r.keyword.strip() for r in _DEFAULT_CFG.block_rules if r.role == role]
    for role in ("BASE", "TREN", "DUOI", "CHOT", "LAPGHEP")
}
_DEFAULT_BLOCK_NOTES = {r.note.strip() for r in _DEFAULT_CFG.block_rules if r.note.strip()}


def _append_notes(meaning: Pair, notes: list[tuple[str, str]]) -> Pair:
    if not notes:
        return meaning
    extra = " (" + "; ".join(f"{kw}: {nt}" for kw, nt in notes) + ")"
    return (meaning[0] + extra, meaning[1] + extra)


def layer_rules(cfg: NamingConfig | None = None) -> list[LayerRuleDoc]:
    """Bảng quy tắc layer phản ánh cấu hình đang áp dụng (dùng chung cho Trợ giúp và Đối chiếu tên)."""
    cfg = cfg if cfg is not None else get_config()
    by_kind: dict[str, list[str]] = {k: [] for k in KINDS}
    notes_by_kind: dict[str, list[tuple[str, str]]] = {k: [] for k in KINDS}
    for r in cfg.layer_rules:
        kw = r.keyword.strip()
        if kw and r.kind in by_kind:
            by_kind[r.kind].append(kw)
            nt = r.note.strip()
            if nt and nt not in _DEFAULT_LAYER_NOTES:
                notes_by_kind[r.kind].append((kw, nt))

    out: list[LayerRuleDoc] = []
    for doc in LAYER_RULES:
        k = doc.kind
        kws = by_kind.get(k, [])
        custom_notes = notes_by_kind.get(k, [])
        if kws == _DEFAULT_LAYER_KWS.get(k, []) and not custom_notes:
            out.append(doc)
            continue
        meaning = _append_notes(doc.meaning, custom_notes)
        if not kws:
            if k == "IGNORE":
                out.append(doc)
            else:
                out.append(LayerRuleDoc(
                    k, ("(chưa đặt từ khoá)", "（未设置关键字）"), meaning, "—", ()))
            continue
        k0 = kws[0]
        if k == "PHOI":
            pat: Pair | str = " · ".join([f"{k0} 6 · {k0}6 · {k0}_6"] + [f"{x} 6" for x in kws[1:]])
            ex: Pair | str = " · ".join(f"{x} 6" for x in kws)
        elif k == "F":
            pat = (" · ".join([f"{x}<sâu>" for x in kws] + [f"{k0}<trước>+<thêm>--<tổng>"]),
                   " · ".join([f"{x}<深度>" for x in kws] + [f"{k0}<前深>+<追加>--<总深>"]))
            ex = " · ".join([f"{x}1.2" for x in kws])
        elif k == "B":
            pat = (" · ".join([f"{x}<sâu>" for x in kws] + [f"{k0}<trước>+<thêm>--<tổng>"]),
                   " · ".join([f"{x}<深度>" for x in kws] + [f"{k0}<前深>+<追加>--<总深>"]))
            ex = " · ".join([f"{x}4.2" for x in kws] + [f"{k0}2.5"])
        elif k == "THR":
            pat = " · ".join(kws)
            ex = " · ".join(kws)
        elif k == "VAT":
            pat = (" · ".join([f"{x} C<cỡ>" for x in kws] + [f"{k0} <sâu mép>+C<cỡ>", "… BOT"]),
                   " · ".join([f"{x} C<尺寸>" for x in kws] + [f"{k0} <边缘深>+C<尺寸>", "… BOT"]))
            ex = " · ".join([f"{x} C1" for x in kws] + [f"{k0} 0.5+C1", f"{k0} C1 BOT"])
        elif k == "VTOOL":
            pat = (" · ".join([f"{x}<góc> sau <sâu>" for x in kws] + [f"BOT {k0}<góc> sau <sâu>"]),
                   " · ".join([f"{x}<角度> sau <深度>" for x in kws] + [f"BOT {k0}<角度> sau <深度>"]))
            ex = " · ".join([f"{x}90 sau 1.0" for x in kws] + [f"BOT {k0}120 sau 3.0"])
        elif k == "DAO":
            pat = (" · ".join(kws + [f"{k0} VAT C<cỡ>", f"BOT {k0}"]),
                   " · ".join(kws + [f"{k0} VAT C<尺寸>", f"BOT {k0}"]))
            ex = " · ".join(kws + [f"{k0} VAT C0.2"])
        elif k == "LASER":
            pat = " · ".join(f"{x}…" if normalize(x) == "KHAC" else x for x in kws)
            ex = " · ".join(kws)
        elif k in ("LAPGHEP", "XUAT"):
            pat = " · ".join(kws)
            ex = " · ".join(kws)
        else:  # IGNORE
            pat = ("tên khác · " + " · ".join(kws), "其他名称 · " + " · ".join(kws))
            ex = " · ".join(kws)
        out.append(LayerRuleDoc(k, pat, meaning, ex, ()))
    return out


def block_rules(cfg: NamingConfig | None = None) -> list[BlockRuleDoc]:
    """Bảng quy tắc block phản ánh cấu hình đang áp dụng (dùng chung cho Trợ giúp và Đối chiếu tên)."""
    cfg = cfg if cfg is not None else get_config()
    roles = ("BASE", "TREN", "DUOI", "CHOT", "LAPGHEP")
    by_role: dict[str, list[str]] = {r: [] for r in roles}
    notes_by_role: dict[str, list[tuple[str, str]]] = {r: [] for r in roles}
    for br in cfg.block_rules:
        kw = br.keyword.strip()
        if kw and br.role in by_role:
            by_role[br.role].append(kw)
            nt = br.note.strip()
            if nt and nt not in _DEFAULT_BLOCK_NOTES:
                notes_by_role[br.role].append((kw, nt))

    role_of_key = {"BASE": "BASE", "TREN": "TREN", "DUOI": "DUOI", "CHOT": "CHOT", "FRAME": "LAPGHEP"}
    tren0 = (by_role["TREN"] or ["Tren"])[0].replace(" ", "")
    chot0 = (by_role["CHOT"] or ["CHOT"])[0].replace(" ", "")
    tren_changed = by_role["TREN"] != _DEFAULT_BLOCK_KWS["TREN"]
    chot_changed = by_role["CHOT"] != _DEFAULT_BLOCK_KWS["CHOT"]

    out: list[BlockRuleDoc] = []
    for doc in BLOCK_RULES:
        role = role_of_key.get(doc.key)
        if role is not None:
            kws = by_role[role]
            cnotes = notes_by_role[role]
            if kws == _DEFAULT_BLOCK_KWS[role] and not cnotes:
                out.append(doc)
                continue
            meaning = _append_notes(doc.meaning, cnotes)
            if not kws:
                out.append(BlockRuleDoc(
                    doc.key, ("(chưa đặt từ khoá)", "（未设置关键字）"), doc.role, meaning, "—", ()))
                continue
            clean = [x.replace(" ", "") for x in kws]
            if role == "BASE":
                pat: Pair | str = (" · ".join(f"<Mã>_{x}" for x in clean),
                                   " · ".join(f"<图号>_{x}" for x in clean))
                ex: Pair | str = " · ".join(f"A01_{x}" for x in clean)
            elif role == "TREN":
                pat = (" · ".join(f"<Mã>_{x}<cấp>_<cao>" for x in clean),
                       " · ".join(f"<图号>_{x}<级>_<高度>" for x in clean))
                ex = " · ".join(f"A02_{x}1_5" for x in clean)
            elif role == "DUOI":
                pat = (" · ".join(f"<Mã>_{x}<cấp>_<cao>" for x in clean),
                       " · ".join(f"<图号>_{x}<级>_<高度>" for x in clean))
                ex = " · ".join(f"A05_{x}1_-10" for x in clean)
            elif role == "CHOT":
                pat = (" · ".join(f"<Mã>_{x}_<cao>" for x in clean),
                       " · ".join(f"<图号>_{x}_<高度>" for x in clean))
                ex = " · ".join(f"P1_{x}_5" for x in clean)
            else:  # LAPGHEP
                pat = " · ".join(kws)
                ex = " · ".join(kws)
            out.append(BlockRuleDoc(doc.key, pat, doc.role, meaning, ex, ()))
        elif doc.key == "KHE_AM" and (tren_changed or chot_changed):
            out.append(BlockRuleDoc(
                doc.key,
                (f"<Mã>_{tren0}1_-0.5", f"<图号>_{tren0}1_-0.5"),
                doc.role, doc.meaning,
                f"A07_{tren0}1_-0.5 · P2_{chot0}_-1", ()))
        elif doc.key == "MA_DAI" and tren_changed:
            out.append(BlockRuleDoc(
                doc.key,
                (f"<Mã_có_dấu>_{tren0}1_0", f"<含_图号>_{tren0}1_0"),
                doc.role, doc.meaning,
                f"KTD00215_A_{tren0}1_0", ()))
        else:
            out.append(doc)
    return out

# ----------------------------------------------------------------------------- hướng dẫn sử dụng
GUIDE: list[tuple[Pair, Pair]] = [
    (("1. Mở bản vẽ DXF", "1. 打开 DXF 图纸"),
     ("Bấm Mở DXF (Ctrl+O), kéo thả file vào cửa sổ, hoặc chọn từ Gần đây. Phần mềm đọc tên layer để biết nét nào là "
      "phôi, phay mặt trước / sau, thủng, vát… Sửa file DXF bên ngoài thì phần mềm báo “Phát hiện bản vẽ đã bị sửa đổi”: bấm Cập nhật bản vẽ để đọc lại và dựng lại 3D.",
      "点击“打开 DXF”(Ctrl+O)、把文件拖进窗口，或从“最近打开”选择。软件根据图层名判断哪些线是毛坯、正面 / 背面铣削、"
      "铣穿、倒角等。若在外部修改了 DXF，软件会提示“检测到图纸已被修改”：点“更新图纸”即可重新读取并重建 3D。")),
    (("2. Đọc bảng layer", "2. 阅读图层表"),
     ("Mỗi dòng là 1 layer: Hiện / ẩn, Màu, Tên, Loại (nhận dạng từ tên, đổi được trong ô thả xuống), Giá trị (độ sâu) "
      "và Ý nghĩa. Layer \"Bỏ qua\" không gia công. Rê chuột hoặc chọn dòng để làm nổi nét layer đó trên bản vẽ 2D. "
      "Danh sách Kiểm tra bản vẽ bên dưới báo nét hở, đế mỏng, thành mỏng… bấm vào để xem vị trí.",
      "每一行是 1 个图层：显示 / 隐藏、颜色、名称、类型（由名称识别，可在下拉框中修改）、数值（深度）和含义。"
      "“忽略”图层不参与加工。鼠标悬停或选中某行，可在 2D 图上突出该图层。下方“图纸检查”列表会提示线条不封闭、"
      "底厚过薄、壁厚过薄等，点击可查看位置。")),
    (("3. Xem 2D / 3D", "3. 查看 2D / 3D"),
     ("Tab Bản vẽ 2D giữ nguyên như file DXF. Bấm XUẤT 3D (F6) để dựng mô hình sau gia công, xem ở tab Mô hình 3D: "
      "chuột giữa xoay, lăn để phóng, có mặt cắt, trong suốt, đo, đổi màu và vật liệu (khối lượng tự tính).",
      "“2D 图纸”页保持与 DXF 文件一致。点击“生成 3D”(F6) 生成加工后的模型，在“3D 模型”页查看："
      "中键旋转、滚轮缩放，支持剖切、透明、测量、更换颜色和材料（自动计算重量）。")),
    (("4. Xuất STEP", "4. 导出 STEP"),
     ("Bấm Lưu STEP để xuất khối đặc (giữ cung tròn thật) mở bằng SolidWorks, Inventor, NX, Creo…. Bản vẽ còn lỗi "
      "nghiêm trọng thì phải sửa trước.",
      "点击“保存 STEP”导出实体（保留真圆弧），可用 SolidWorks、Inventor、NX、Creo 等打开。图纸仍有严重错误时需先修正。")),
    (("5. Xuất hàng loạt", "5. 批量导出"),
     ("Một file DXF gồm nhiều linh kiện (mỗi viền phôi là 1 linh kiện): bấm Mở DXF rồi chọn Có khi được hỏi, xem trước 3D từng "
      "linh kiện, chọn vật liệu rồi xuất STEP. Tên file lấy từ chữ ngay dưới bản vẽ, không có thì đặt theo ngày + số "
      "thứ tự. Khung xuatbanve giới hạn phần được xuất.",
      "1 个 DXF 含多个零件（每个毛坯轮廓为 1 个零件）：点击“打开 DXF”，提示时选“是”，预览每个零件的 3D，选择材料后导出 STEP。"
      "文件名取自图纸下方的文字，没有则按日期 + 序号命名。xuatbanve 框用于限定导出范围。")),
    (("6. Lắp ghép + PDF", "6. 装配 + PDF"),
     ("Vẽ khung layer lapghep và đặt các block đặt tên theo quy tắc block (BASE / Tren / Duoi / CHOT). Cửa sổ xem trước "
      "hiện bộ lắp ghép: kéo thanh mức tách, chọn vật liệu trong bảng, bấm dòng lỗi chạm nhau "
      "để thấy vùng giao. Chỉnh chiều cao: bấm Xuất hình chiếu đứng, chép các block HC_… vào bản vẽ gốc, kéo lên / "
      "xuống rồi mở lại (chiều cao trên hình chiếu thắng tên block). Nút Xuất PDF ra 1 trang A4 dọc "
      "có mã bản vẽ, bảng thông số, ngày khách đặt đơn, ngày giao hàng và nội dung QR (điền ở bảng bên phải).",
      "绘制 lapghep 图层的框，并按块命名规则（BASE / Tren / Duoi / CHOT）放置块。预览窗口显示装配体："
      "拖动分离程度滑块，在表中选择材料，点击“相互接触”的错误行可看到干涉区域。"
      "调整高度：点击“导出主视图”，把 HC_… 块复制到原图，上下拖动后重新打开（主视图高度优先于块名称）。"
      "“导出 PDF”生成带图号和参数表的 A4 纵向单页（含右侧填写的下单日期、交货日期和二维码内容）。")),
    (("7. Nhập STEP 3D, 3D → 2D", "7. 导入 STEP 3D，3D → 2D"),
     ("Nhập 3D → block 2D: biến file STEP thành block 2D để chép vào bản vẽ lắp ghép (khi dựng 3D vẫn dùng khối "
      "gốc). 3D → bản vẽ 2D: xuất STEP thành DXF gia công (cùng độ sâu chung 1 layer, nét kín, cung tròn thật). "
      "Hình chiếu: chọn hướng Z rồi X, bật / tắt từng hình, xem trước rồi xuất DXF (hình chiếu bằng ở giữa, 4 hình "
      "bên, 4 hình trục đo ở góc). "
      "Thiết kế 3D: dựng khối như SolidWorks – chọn mặt, vẽ sketch hoặc Ctrl+V hình vừa chép trong AutoCAD (gốc UCS thành gốc "
      "sketch), đặt kích thước, rồi Extrude, Revolve, Hole, Fillet, Chamfer; xuất STEP và block 2D. Giữ chuột phải rồi kéo để chọn nhanh "
      "lệnh, bấm vào mặt để hiện nút sửa sketch, phím S mở bảng lệnh.",
      "导入 3D → 2D 块：把 STEP 文件变成 2D 块，复制到装配图中（生成 3D 时仍使用原始实体）。"
      "3D → 2D 图纸：把 STEP 导出为加工用 DXF（同深度同图层、封闭线、真圆弧）。"
      "投影视图：先选 Z 再选 X，逐个开关视图，预览后导出 DXF（俯视图居中、四侧视图、四角轴测图）。"
      "3D 设计：像 SolidWorks 一样建模——选择面，绘制草图或按 Ctrl+V 粘贴 AutoCAD 中复制的图形（UCS 原点即草图原点），"
      "标注尺寸，再拉伸、旋转、打孔、圆角、倒角；导出 STEP 和 2D 块。按住右键拖动可快速选择命令，点击面会显示编辑草图按钮，S 键打开命令面板。")),
    (("8. Khung lapghep / xuatbanve", "8. lapghep / xuatbanve 框"),
     ("lapghep: khung chữ nhật chứa các block lắp ghép. xuatbanve: khung chữ nhật chọn phần cần xuất, phần "
      "ngoài khung bị bỏ qua. Cả hai không phân biệt hoa thường, có dấu hay không. Khi xuất báo lỗi, hộp thoại "
      "Đối chiếu tên tự hiện để so tên layer / block của bản vẽ với bảng quy tắc.",
      "lapghep：包住装配块的矩形框。xuatbanve：选择导出范围的矩形框，框外内容被忽略。两者都不区分大小写和重音。"
      "导出报错时会自动弹出“名称对照”对话框，用于将图纸的图层 / 块名称与规则表对照。")),
    (("9. Tuỳ chỉnh quy tắc đặt tên (Cài đặt)", "9. 自定义命名规则（设置）"),
     ("Bấm nút Cài đặt trên thanh công cụ để tự thêm / sửa / xoá từ khoá nhận dạng cho tên layer và tên block "
      "(không cần gõ biểu thức lập trình; phần số độ sâu, cỡ vát, cấp lắp, chiều cao giữ cố định). Có ô Thử tên để "
      "kiểm tra ngay, Khôi phục mặc định và Xuất / Nạp file JSON để chép quy tắc sang máy khác. Khi bấm Lưu, bản vẽ "
      "đang mở và bảng quy tắc trong Trợ giúp tự cập nhật ngay.",
      "点击工具栏上的“设置”按钮，可自行添加 / 修改 / 删除图层与块的识别关键字（无需输入正则表达式；深度、倒角、级数、"
      "高度等数字写法保持固定）。内置“测试名称”输入框可即时验证，并支持“恢复默认”及导出 / 加载 JSON 文件以复制到其他电脑。"
      "点击“保存”后，当前打开的图纸和“帮助”中的规则表会立即自动更新。")),
    (("10. Jig từ PCB", "10. PCB 治具"),
     ("Nạp ODB++, hoặc Gerber (viền panel, kem hàn, khoan) + BOM + pick and place: phần mềm tự khoét hốc tránh linh kiện cho jig in thiếc / jig "
      "SMT. Mã nào còn đỏ thì nhập chiều cao 1 lần, lần sau tự nhớ. Pad có kem hàn mà không có linh kiện trong file được báo ra để khỏi sót. "
      "Hết lỗi đỏ thì xuất DXF và dựng 3D; xuất xong phần mềm tự đọc lại bản vẽ để soát từng linh kiện.",
      "导入 ODB++，或 Gerber（拼板外形、锡膏层、钻孔）+ BOM + 坐标文件：软件自动为印刷治具 / SMT 载具开元件避位槽。仍为红色的料号只需输入一次高度，"
      "以后自动记住。有锡膏但文件中没有元件的焊盘会被提示，避免遗漏。没有红色错误后即可导出 DXF 并生成 3D；导出后软件会重新读取图纸逐个检查元件。")),
]


# ----------------------------------------------------------------------------- kiểm tra tên bất thường
@dataclass
class LayerCheck:
    name: str
    kind: str          # khoá KINDS
    n: int             # số nét
    ok: bool
    reading: str       # kết quả đọc (tiếng Việt, đi qua tr khi hiển thị)
    hint: str = ""     # gợi ý ngắn


@dataclass
class BlockCheck:
    name: str
    count: int
    ok: bool
    reading: str
    hint: str = ""


UNRECOGNIZED = "KHÔNG NHẬN DẠNG"
UNREADABLE = "KHÔNG ĐỌC ĐƯỢC"
_QUIET_LAYERS = {"0", "DEFPOINTS"}


def suggest_layer(name: str) -> str:
    """Gợi ý ngắn cho layer không nhận dạng được (đơn giản, theo đầu tên)."""
    n = normalize(name)
    if n[:1] in ("F", "B") and len(n) > 1 and not n[1:2].isdigit():
        return "Giống F / B? Thiếu độ sâu ngay sau chữ cái (vd F1.2, B2)"
    if n in ("F", "B"):
        return "Giống F / B? Thiếu độ sâu ngay sau chữ cái (vd F1.2, B2)"
    if n.startswith("PHO"):
        return "Giống PHOI? Viết PHOI <dày> (vd PHOI 6)"
    if n.startswith("TH"):
        return "Giống THR? Viết THR hoặc THONG"
    if n.startswith("LAP"):
        return "Giống lapghep? Viết lapghep"
    if n.startswith("XUAT"):
        return "Giống xuatbanve? Viết xuatbanve"
    if n.startswith("DA"):
        return "Giống DAO? Viết DAO"
    if n.startswith("VA") or n.startswith("V9") or n.startswith("V1"):
        return "Giống vát? Viết VAT C<cỡ> hoặc V<góc> sau <sâu>"
    return "Không khớp quy tắc nào → bị bỏ qua. Đổi tên theo bảng quy tắc nếu là nét gia công"


def suggest_block(name: str) -> str:
    """Gợi ý ngắn cho tên block lắp ghép không đọc được."""
    n = normalize(name).replace(" ", "")
    toks = [t for t in n.split("_") if t]
    if len(toks) >= 2 and (toks[-1].startswith("TREN") or toks[-1].startswith("DUOI") or toks[-1] == "CHOT"):
        return "Thiếu chiều cao ở cuối? Viết _Z5, _Z-10 hoặc _CHOT_5"
    if any(t in ("TREN0", "DUOI0") for t in toks):
        return "Cấp lắp phải từ 1 trở lên (Tren1, Duoi1…)"
    return "Viết <Mã>_BASE hoặc <Mã>_Z<cao> / <Mã>_CHOT_<cao>"


def check_layers(layers) -> list[LayerCheck]:
    """layers: dict[tên -> LayerInfo] (cần .rule, .count, .total). Bất thường xếp lên đầu."""
    out = []
    for name, li in layers.items():
        r, total = li.rule, li.total
        k = r.kind
        n = li.count or total
        if total == 0 and k == "IGNORE":
            continue
        ok, reading, hint = True, k, ""
        if k == "IGNORE":
            if not is_explicit_ignore(name) and not is_gerber_layer(name) and total > 0:
                ok, reading, hint = False, UNRECOGNIZED, suggest_layer(name)
        elif k in ("PHOI", "F", "B", "VTOOL") and not r.depth:
            ok, hint = False, "Thiếu số (chiều dày / độ sâu) ngay sau tên"
        elif k == "VAT" and r.chamfer is None:
            ok, hint = False, "Thiếu cỡ vát: viết VAT C<cỡ> (vd VAT C1)"
        elif r.notes:
            ok, hint = False, r.notes[0]
        out.append(LayerCheck(name, k, n, ok, reading, hint))
    out.sort(key=lambda c: (c.ok, c.name.lower()))
    return out


def check_blocks(counts: dict[str, int], has_asm: bool, step_blocks=()) -> list[BlockCheck]:
    """counts: tên block -> số lần chèn. has_asm: bản vẽ có khung lapghep. step_blocks: block 3D (XDATA)."""
    out = []
    for name, cnt in counts.items():
        if name.startswith("*") or name.upper().startswith("JIG_TMP_"):
            continue
        bn = parse_block_name(name)
        if is_frame_block(name):
            out.append(BlockCheck(name, cnt, True, "Khung lắp ghép"))
        elif bn is not None:
            lab = bn.label
            gap = "" if bn.pos == "BASE" else f", cao {bn.gap:g}"
            out.append(BlockCheck(name, cnt, True, lab + gap + (" · 3D" if name in step_blocks else "")))
        elif has_asm:
            out.append(BlockCheck(name, cnt, False, UNREADABLE, suggest_block(name)))
        else:
            out.append(BlockCheck(name, cnt, True, "(không dùng để lắp ghép)"))
    out.sort(key=lambda c: (c.ok, c.name.lower()))
    return out


def collect_from_model(model):
    """(danh sách LayerCheck, danh sách BlockCheck) của bản vẽ đang mở."""
    from ..core.step_part import APPID
    doc = model.doc
    counts: dict[str, int] = {}
    for e in doc.modelspace().query("INSERT"):
        counts[e.dxf.name] = counts.get(e.dxf.name, 0) + 1
    step_blocks = set()
    for name in counts:
        try:
            if any(e.has_xdata(APPID) for e in doc.blocks.get(name)):
                step_blocks.add(name)
        except Exception:
            pass
    has_asm = bool(getattr(model, "asm_inserts", None)) or any(
        li.rule.kind == "LAPGHEP" and li.total > 0 for li in model.layers.values()
    ) or any(is_frame_block(n) for n in counts)
    return check_layers(model.layers), check_blocks(counts, has_asm, step_blocks)


def kind_label(kind: str) -> str:
    return KINDS.get(kind, kind)
