"""Cấu hình quy tắc đặt tên layer và tên block dạng dữ liệu (thuần Python, không phụ thuộc Qt).

Người dùng có thể thêm/sửa/xoá từ khoá nhận dạng cho từng loại layer (KINDS) và vị trí block lắp ghép
mà không phải gõ biểu thức regex; phần cú pháp số (chiều dày, độ sâu, cỡ vát C, góc V, cấp lắp, khe hở)
được giữ cố định để an toàn. Cấu hình lưu tại `~/.jig2d3d/quy_tac_ten.json`; nếu file thiếu hoặc hỏng
thì tự động dùng bộ quy tắc mặc định (y hệt quy ước gốc) và ghi cảnh báo nhẹ, không bao giờ crash.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
import json
import logging
import os
import re
import unicodedata

from ..i18n import tr
from . import safe_file

LOG = logging.getLogger("jig2d3d")
CONFIG_VERSION = 1

LAYER_KINDS: dict[str, str] = {
    "PHOI": "Phôi",
    "F": "Phay mặt trước",
    "B": "Phay mặt sau",
    "THR": "Phay thủng",
    "VAT": "Vát cạnh",
    "VTOOL": "Dao vát (đường dao)",
    "DAO": "Đảo / chốt",
    "LASER": "Khắc laser",
    "LAPGHEP": "Khung lắp ghép",
    "XUAT": "Khung xuất bản vẽ",
    "IGNORE": "Bỏ qua",
}

BLOCK_ROLES: dict[str, str] = {
    "BASE": "Tấm nền",
    "TREN": "Lắp trên",
    "DUOI": "Lắp dưới",
    "CHOT": "Chốt",
    "LAPGHEP": "Khung lắp ghép",
}

_NUM = r"\d+(?:\.\d+)?|\.\d+"
# ghi chú mặc định của bản cũ còn nằm trong file quy tắc đã lưu -> đổi sang ghi chú hiện hành
_OLD_NOTES = {
    "Tấm nền, đáy ở z = 0, không ghi khe hở (vd: A01_BASE)":
        "Tấm nền, đáy ở z = 0, không ghi chiều cao (vd: A01_BASE)",
    "Lắp lên trên theo cấp 1, 2… và khe hở mm (vd: A02_Tren1_0)":
        "Tách lên trên, cấp 1, 2…; số cuối là chiều cao so mặt tấm nền (vd: A02_Tren1_5)",
    "Lắp xuống dưới theo cấp 1, 2… và khe hở mm (vd: A05_Duoi1_0)":
        "Tách xuống dưới, cấp 1, 2…; số cuối là chiều cao so mặt tấm nền (vd: A05_Duoi1_-10)",
}
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_ALLOWED_KW_RE = re.compile(r"^[\w\s\-]+$")
_DXF_UNICODE = re.compile(r"\\U\+([0-9A-Fa-f]{4})")


def normalize(name: str) -> str:
    """Bỏ dấu tiếng Việt, đổi chữ hoa, cắt khoảng trắng hai đầu (giữ nguyên chữ Trung). DXF 2004 trở về trước ghi chữ
    ngoài bảng mã của máy thành '\\U+00D4': đổi lại thành chữ, không thì 'PHÔI 10' hoá layer lạ."""
    name = _DXF_UNICODE.sub(lambda m: chr(int(m[1], 16)), name)
    s = name.replace("đ", "d").replace("Đ", "D")
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s.upper().strip()


@dataclass
class LayerKeyword:
    keyword: str
    kind: str
    note: str = ""


@dataclass
class BlockKeyword:
    keyword: str
    role: str
    note: str = ""


@dataclass
class NamingConfig:
    version: int = CONFIG_VERSION
    layer_rules: list[LayerKeyword] = field(default_factory=list)
    block_rules: list[BlockKeyword] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "version": int(self.version),
            "layer_rules": [
                {"keyword": r.keyword.strip(), "kind": r.kind, "note": r.note.strip()}
                for r in self.layer_rules
            ],
            "block_rules": [
                {"keyword": r.keyword.strip(), "role": r.role, "note": r.note.strip()}
                for r in self.block_rules
            ],
        }

    @classmethod
    def from_dict(cls, data: dict) -> NamingConfig:
        if not isinstance(data, dict):
            raise ValueError("Cấu hình phải là đối tượng JSON.")
        ver = data.get("version", CONFIG_VERSION)
        if not isinstance(ver, int) or ver < 1:
            raise ValueError("Trường 'version' không hợp lệ.")
        raw_layers = data.get("layer_rules")
        raw_blocks = data.get("block_rules")
        if not isinstance(raw_layers, list) or not isinstance(raw_blocks, list):
            raise ValueError("Thiếu danh sách 'layer_rules' hoặc 'block_rules'.")
        layers: list[LayerKeyword] = []
        for item in raw_layers:
            if not isinstance(item, dict):
                raise ValueError("Dòng quy tắc layer không hợp lệ.")
            kw = item.get("keyword")
            kind = item.get("kind")
            note = item.get("note", "")
            if not isinstance(kw, str) or not isinstance(kind, str) or not isinstance(note, str):
                raise ValueError("Trường quy tắc layer phải là chuỗi.")
            layers.append(LayerKeyword(kw, kind, note))
        blocks: list[BlockKeyword] = []
        for item in raw_blocks:
            if not isinstance(item, dict):
                raise ValueError("Dòng quy tắc block không hợp lệ.")
            kw = item.get("keyword")
            role = item.get("role")
            note = item.get("note", "")
            if not isinstance(kw, str) or not isinstance(role, str) or not isinstance(note, str):
                raise ValueError("Trường quy tắc block phải là chuỗi.")
            blocks.append(BlockKeyword(kw, role, _OLD_NOTES.get(note, note)))
        return cls(version=ver, layer_rules=layers, block_rules=blocks)


@dataclass
class ValidationIssue:
    tab: str        # "layer" | "block"
    row: int        # chỉ số dòng 0-based
    message: str    # thông báo đã dịch theo ngôn ngữ hiện tại
    level: str = "error"


def default_config() -> NamingConfig:
    """Bộ quy tắc mặc định khớp 100% với quy ước gốc trong core/rules.py và core/assembly.py."""
    return NamingConfig(
        version=CONFIG_VERSION,
        layer_rules=[
            LayerKeyword("PHOI", "PHOI", "Biên dạng phôi, theo sau là chiều dày mm (vd: PHOI 6, PHOI6)"),
            LayerKeyword("F", "F", "Phay mặt trước, theo sau là độ sâu mm (vd: F1.2, F1.5+1.0--2.5)"),
            LayerKeyword("B", "B", "Phay mặt sau, theo sau là độ sâu mm (vd: B4.2, B2.5)"),
            LayerKeyword("THR", "THR", "Phay thủng hết chiều dày"),
            LayerKeyword("THONG", "THR", "Phay thủng (tiếng Việt có/không dấu: Thông, THONG)"),
            LayerKeyword("VAT", "VAT", "Vát 45° cạnh C, thêm BOT là mặt sau (vd: VAT C1, VAT 0.5+C1 BOT)"),
            LayerKeyword("V", "VTOOL", "Đường tâm dao vát V: <từ khoá><góc> sau <sâu> (vd: V90 sau 1.0)"),
            LayerKeyword("DAO", "DAO", "Đảo / chốt giữ lại, có thể vát đỉnh C (vd: DAO, DAO VAT C0.2, BOT DAO)"),
            LayerKeyword("LASER", "LASER", "Khắc laser (chỉ hiển thị, kiểm tra chữ trên vùng phay)"),
            LayerKeyword("KHAC", "LASER", "Khắc chữ / khắc laser (vd: KHAC, KHAC CHU)"),
            LayerKeyword("刻字", "LASER", "Khắc chữ (tiếng Trung)"),
            LayerKeyword("激光", "LASER", "Khắc laser (tiếng Trung)"),
            LayerKeyword("lapghep", "LAPGHEP", "Khung chữ nhật bao các block của bộ lắp ghép"),
            LayerKeyword("xuatbanve", "XUAT", "Khung chữ nhật giới hạn vùng bản vẽ cần xuất"),
            LayerKeyword("0", "IGNORE", "Layer mặc định của CAD (bỏ qua, không cảnh báo)"),
            LayerKeyword("Defpoints", "IGNORE", "Layer điểm kích thước của CAD (bỏ qua, không cảnh báo)"),
        ],
        block_rules=[
            BlockKeyword("BASE", "BASE", "Tấm nền, đáy ở z = 0, không ghi chiều cao (vd: A01_BASE)"),
            BlockKeyword("Tren", "TREN", "Tách lên trên, cấp 1, 2…; số cuối là chiều cao so mặt tấm nền (vd: A02_Tren1_5)"),
            BlockKeyword("Duoi", "DUOI", "Tách xuống dưới, cấp 1, 2…; số cuối là chiều cao so mặt tấm nền (vd: A05_Duoi1_-10)"),
            BlockKeyword("CHOT", "CHOT", "Chốt trục đứng, ghi kèm độ nhô so với mặt BASE (vd: P1_CHOT_5)"),
            BlockKeyword("lapghep", "LAPGHEP", "Tên block dùng làm khung bao bộ lắp ghép"),
        ],
    )


def _kw_regex(kw_norm: str) -> str:
    """Biểu thức regex an toàn cho 1 từ khoá đã normalize (nhiều từ cách nhau bằng khoảng trắng bất kỳ)."""
    parts = kw_norm.split()
    return r"\s+".join(re.escape(p) for p in parts)


def _flex_space_regex(kw_norm: str) -> str:
    """Cho phép có hoặc không có khoảng trắng giữa các ký tự (dùng cho lapghep / xuatbanve)."""
    chars = list(kw_norm.replace(" ", ""))
    return r"\s*".join(re.escape(c) for c in chars)


def _alt_sorted(kws: list[str], flex_space: bool = False, cjk_before_c: bool = False) -> str | None:
    if not kws:
        return None
    ordered = sorted(kws, key=lambda s: (-len(s), s))
    fn = _flex_space_regex if flex_space else _kw_regex
    if not cjk_before_c:
        return "|".join(fn(k) for k in ordered)
    parts = []
    for k in ordered:
        end = r"(?:\b|(?=C\s*\d))" if _CJK_RE.search(k[-1:]) else r"\b"
        parts.append(fn(k) + end)
    return "|".join(parts)


@dataclass
class CompiledNaming:
    """Bộ biểu thức đã biên dịch sẵn từ NamingConfig để parse_layer / parse_block_name chạy tức thì."""
    config: NamingConfig
    ignore_re: re.Pattern | None
    laser_cjk: tuple[str, ...]
    laser_long_re: re.Pattern | None
    laser_short_re: re.Pattern | None
    lapghep_re: re.Pattern | None
    xuat_re: re.Pattern | None
    phoi_re: re.Pattern | None
    thr_re: re.Pattern | None
    vtool_angle_re: re.Pattern | None
    vtool_depth_re: re.Pattern
    dao_re: re.Pattern | None
    vat_head_re: re.Pattern | None
    vat_bot_re: re.Pattern | None
    vat_inline_re: re.Pattern | None
    f_re: re.Pattern | None
    b_re: re.Pattern | None
    f_head_re: re.Pattern | None
    b_head_re: re.Pattern | None
    block_base: frozenset[str]
    block_chot: frozenset[str]
    block_tren_re: re.Pattern | None
    block_duoi_re: re.Pattern | None
    block_frame: frozenset[str]


def compile_config(cfg: NamingConfig) -> CompiledNaming:
    """Biên dịch NamingConfig sang các regex dùng cho phân tích bản vẽ."""
    by_kind: dict[str, list[str]] = {k: [] for k in LAYER_KINDS}
    for r in cfg.layer_rules:
        kn = normalize(r.keyword)
        if kn and r.kind in by_kind:
            by_kind[r.kind].append(kn)

    ig_alt = _alt_sorted(by_kind["IGNORE"])
    ignore_re = re.compile(rf"^(?:{ig_alt})(?:[\s_\-]|\b|$)") if ig_alt else None

    laser_cjk = tuple(k for k in by_kind["LASER"] if _CJK_RE.search(k))
    laser_non_cjk = [k for k in by_kind["LASER"] if not _CJK_RE.search(k)]
    laser_long = [k for k in laser_non_cjk if len(k.replace(" ", "")) >= 3]
    laser_short = [k for k in laser_non_cjk if len(k.replace(" ", "")) < 3]
    l_long_alt = _alt_sorted(laser_long)
    l_short_alt = _alt_sorted(laser_short)
    laser_long_re = re.compile(rf"^(?:{l_long_alt})") if l_long_alt else None
    laser_short_re = re.compile(rf"^(?:{l_short_alt})(?:[\s_\-\d]|\b|$)") if l_short_alt else None

    lg_alt = _alt_sorted(by_kind["LAPGHEP"], flex_space=True)
    lapghep_re = re.compile(rf"^(?:{lg_alt})\b") if lg_alt else None

    xu_alt = _alt_sorted(by_kind["XUAT"], flex_space=True)
    xuat_re = re.compile(rf"^(?:{xu_alt})\b") if xu_alt else None

    ph_alt = _alt_sorted(by_kind["PHOI"])
    phoi_re = re.compile(rf"^(?:{ph_alt})(?:[\s_]*({_NUM})|\b)") if ph_alt else None

    th_alt = _alt_sorted(by_kind["THR"])
    thr_re = re.compile(rf"^(?:{th_alt})(?:[\s_\-\d]|$)") if th_alt else None

    vtool_kws = list(by_kind["VTOOL"])
    if vtool_kws:
        angle_kws = list(vtool_kws)
        if "V" in vtool_kws:
            for vk in by_kind["VAT"]:
                if vk not in angle_kws:
                    angle_kws.append(vk)
        vt_alt = _alt_sorted(angle_kws)
        vtool_angle_re = re.compile(rf"\b(?:{vt_alt})\s*({_NUM})") if vt_alt else None
    else:
        vtool_angle_re = None
    vtool_depth_re = re.compile(rf"\bSAU\s*({_NUM})")

    dao_alt = _alt_sorted(by_kind["DAO"], cjk_before_c=True)
    dao_re = re.compile(rf"^(?:(?:BOT|TOP)\s+)?(?:{dao_alt})") if dao_alt else None

    vat_alt = _alt_sorted(by_kind["VAT"], cjk_before_c=True)
    vat_head_re = re.compile(rf"^(?:{vat_alt})") if vat_alt else None
    vat_bot_re = re.compile(rf"^(?:BOT|TOP)\b.*\b(?:{vat_alt})") if vat_alt else None

    # vát ghi chung tên layer phay: 'B0.4 vat C0.3' (có thể kèm độ sâu mép 'VAT 0.1+C0.3', chỉ lấy C)
    vat_inline_re = (re.compile(rf"\b(?:{vat_alt})\s*(?:(?:{_NUM})\s*\+\s*)?C?\s*({_NUM})")
                     if vat_alt else None)

    f_alt = _alt_sorted(by_kind["F"])
    b_alt = _alt_sorted(by_kind["B"])
    tail = rf"\s*({_NUM})((?:\s*\+\s*(?:{_NUM}))*)(?:\s*(--|=|-)\s*({_NUM}))?"
    f_re = re.compile(rf"^(?:{f_alt}){tail}") if f_alt else None
    b_re = re.compile(rf"^(?:{b_alt}){tail}") if b_alt else None
    f_head_re = re.compile(rf"^(?:{f_alt})\s*\d") if f_alt else None
    b_head_re = re.compile(rf"^(?:{b_alt})\s*\d") if b_alt else None

    by_role: dict[str, list[str]] = {k: [] for k in BLOCK_ROLES}
    for br in cfg.block_rules:
        bn = normalize(br.keyword).replace(" ", "")
        if bn and br.role in by_role:
            by_role[br.role].append(bn)

    tr_alt = _alt_sorted(by_role["TREN"])
    du_alt = _alt_sorted(by_role["DUOI"])
    block_tren_re = re.compile(rf"^(?:{tr_alt})(\d+)$") if tr_alt else None
    block_duoi_re = re.compile(rf"^(?:{du_alt})(\d+)$") if du_alt else None

    return CompiledNaming(
        config=copy.deepcopy(cfg),
        ignore_re=ignore_re,
        laser_cjk=laser_cjk,
        laser_long_re=laser_long_re,
        laser_short_re=laser_short_re,
        lapghep_re=lapghep_re,
        xuat_re=xuat_re,
        phoi_re=phoi_re,
        thr_re=thr_re,
        vtool_angle_re=vtool_angle_re,
        vtool_depth_re=vtool_depth_re,
        dao_re=dao_re,
        vat_head_re=vat_head_re,
        vat_bot_re=vat_bot_re,
        vat_inline_re=vat_inline_re,
        f_re=f_re,
        b_re=b_re,
        f_head_re=f_head_re,
        b_head_re=b_head_re,
        block_base=frozenset(by_role["BASE"]),
        block_chot=frozenset(by_role["CHOT"]),
        block_tren_re=block_tren_re,
        block_duoi_re=block_duoi_re,
        block_frame=frozenset(by_role["LAPGHEP"]),
    )


def _layer_samples_for(kw: str, kind: str) -> tuple[str, ...]:
    """Các tên layer mẫu đại diện cho 1 dòng quy tắc để kiểm tra xung đột / nhập nhằng."""
    k = kw.strip()
    if kind == "PHOI":
        return (f"{k} 6", f"{k}6")
    if kind in ("F", "B"):
        return (f"{k}2", f"{k} 1.5")
    if kind == "THR":
        return (k, f"{k}_1")
    if kind == "VAT":
        return (f"{k} C1", f"BOT {k} C1")
    if kind == "VTOOL":
        return (f"{k}90 sau 1.0", f"BOT {k}120 sau 2.0")
    if kind == "DAO":
        return (k, f"{k} C0.2", f"BOT {k}")
    if kind == "LASER":
        return (k, f"{k} 1")
    return (k,)


def _single_layer_matches(row: LayerKeyword, sample: str) -> bool:
    """Kiểm tra 1 dòng quy tắc đơn lẻ có nhận dạng `sample` hay không."""
    single = compile_config(NamingConfig(layer_rules=[row], block_rules=[]))
    n = normalize(sample)
    if row.kind == "IGNORE":
        return bool(single.ignore_re and single.ignore_re.match(n))
    if row.kind == "LASER":
        return (any(ck in n for ck in single.laser_cjk)
                or bool(single.laser_long_re and single.laser_long_re.match(n))
                or bool(single.laser_short_re and single.laser_short_re.match(n)))
    if row.kind == "LAPGHEP":
        return bool(single.lapghep_re and single.lapghep_re.match(n))
    if row.kind == "XUAT":
        return bool(single.xuat_re and single.xuat_re.match(n))
    if row.kind == "PHOI":
        return bool(single.phoi_re and single.phoi_re.match(n))
    if row.kind == "THR":
        return bool(single.thr_re and single.thr_re.match(n))
    if row.kind == "VTOOL":
        return bool(single.vtool_angle_re and single.vtool_angle_re.search(n)
                    and single.vtool_depth_re.search(n))
    if row.kind == "DAO":
        return bool(single.dao_re and single.dao_re.match(n))
    if row.kind == "VAT":
        return bool((single.vat_head_re and single.vat_head_re.match(n))
                    or (single.vat_bot_re and single.vat_bot_re.match(n)))
    if row.kind == "F":
        return bool(single.f_re and single.f_re.match(n))
    if row.kind == "B":
        return bool(single.b_re and single.b_re.match(n))
    return False


def _block_samples_for(kw: str, role: str) -> tuple[str, ...]:
    k = kw.strip().replace(" ", "")
    if role == "BASE":
        return (f"A01_{k}",)
    if role in ("TREN", "DUOI"):
        return (f"A01_{k}1_0", f"A01_{k}2_1.5")
    if role == "CHOT":
        return (f"P1_{k}_5",)
    return (k,)


def _single_block_matches(row: BlockKeyword, sample: str) -> bool:
    single = compile_config(NamingConfig(layer_rules=[], block_rules=[row]))
    if row.role == "LAPGHEP":
        return normalize(sample).replace(" ", "") in single.block_frame
    toks = sample.split("_")
    if row.role == "BASE":
        return len(toks) >= 2 and normalize(toks[-1]).replace(" ", "") in single.block_base
    if len(toks) < 3:
        return False
    tn = normalize(toks[-2]).replace(" ", "")
    if row.role == "CHOT":
        return tn in single.block_chot
    if row.role == "TREN":
        return bool(single.block_tren_re and single.block_tren_re.fullmatch(tn))
    if row.role == "DUOI":
        return bool(single.block_duoi_re and single.block_duoi_re.fullmatch(tn))
    return False


def validate_config(cfg: NamingConfig) -> list[ValidationIssue]:
    """Kiểm tra toàn bộ bảng quy tắc layer và block; trả về danh sách lỗi theo từng dòng."""
    issues: list[ValidationIssue] = []

    # ---- 1. Kiểm tra bảng Layer
    valid_layers: list[tuple[int, LayerKeyword, str, str]] = []
    for i, r in enumerate(cfg.layer_rules):
        if r.kind not in LAYER_KINDS:
            issues.append(ValidationIssue(
                "layer", i,
                tr("[Tên layer] Dòng {r}: loại '{k}' không hợp lệ.", r=i + 1, k=r.kind)))
            continue
        kn = normalize(r.keyword)
        if not kn:
            issues.append(ValidationIssue(
                "layer", i,
                tr("[Tên layer] Dòng {r}: từ khoá không được để trống.", r=i + 1)))
            continue
        if not _ALLOWED_KW_RE.match(kn) or not re.search(r"[\w\u4e00-\u9fff]", kn.replace("_", "")):
            issues.append(ValidationIssue(
                "layer", i,
                tr("[Tên layer] Dòng {r} ('{kw}'): chỉ dùng chữ cái, chữ số, khoảng trắng hoặc gạch nối (không gõ ký hiệu đặc biệt).",
                   r=i + 1, kw=r.keyword.strip())))
            continue
        if r.kind in ("PHOI", "F", "B", "VTOOL") and kn[-1].isdigit():
            issues.append(ValidationIssue(
                "layer", i,
                tr("[Tên layer] Dòng {r} ('{kw}'): loại '{kind}' có số đi kèm phía sau nên từ khoá không được kết thúc bằng chữ số.",
                   r=i + 1, kw=r.keyword.strip(), kind=tr(LAYER_KINDS[r.kind]))))
            continue
        valid_layers.append((i, r, kn, kn.replace(" ", "")))

    reported_layer_pairs: set[tuple[int, int]] = set()
    for idx_a in range(len(valid_layers)):
        i, ra, kna, nsa = valid_layers[idx_a]
        for idx_b in range(idx_a + 1, len(valid_layers)):
            j, rb, knb, nsb = valid_layers[idx_b]
            if kna == knb or nsa == nsb:
                reported_layer_pairs.add((i, j))
                if ra.kind != rb.kind:
                    issues.append(ValidationIssue(
                        "layer", j,
                        tr("[Tên layer] Dòng {r} ('{kw}'): trùng từ khoá với dòng {r0} ('{kw0}' – {kind0}).",
                           r=j + 1, kw=rb.keyword.strip(), r0=i + 1, kw0=ra.keyword.strip(),
                           kind0=tr(LAYER_KINDS[ra.kind]))))
                else:
                    issues.append(ValidationIssue(
                        "layer", j,
                        tr("[Tên layer] Dòng {r} ('{kw}'): trùng từ khoá đã khai báo ở dòng {r0}.",
                           r=j + 1, kw=rb.keyword.strip(), r0=i + 1)))
                continue

            # Kiểm tra nằm lọt trong nhau hoặc ăn lấn tên mẫu của nhau
            conflict = False
            sample_hit = ""
            for s in _layer_samples_for(rb.keyword, rb.kind):
                if _single_layer_matches(ra, s):
                    conflict, sample_hit = True, s
                    break
            if not conflict:
                for s in _layer_samples_for(ra.keyword, ra.kind):
                    if _single_layer_matches(rb, s):
                        conflict, sample_hit = True, s
                        break
            if not conflict and ra.kind != rb.kind:
                short, long_ = (nsa, nsb) if len(nsa) <= len(nsb) else (nsb, nsa)
                if (len(short) >= 2 or _CJK_RE.search(short)) and short in long_:
                    conflict = True
            if conflict and (i, j) not in reported_layer_pairs:
                reported_layer_pairs.add((i, j))
                if sample_hit:
                    issues.append(ValidationIssue(
                        "layer", j,
                        tr("[Tên layer] Dòng {r} ('{kw}'): nằm lọt / gây nhập nhằng với dòng {r0} ('{kw0}' – ví dụ '{ex}' khớp cả hai).",
                           r=j + 1, kw=rb.keyword.strip(), r0=i + 1, kw0=ra.keyword.strip(), ex=sample_hit)))
                else:
                    issues.append(ValidationIssue(
                        "layer", j,
                        tr("[Tên layer] Dòng {r} ('{kw}'): nằm lọt trong từ khoá dòng {r0} ('{kw0}') gây nhập nhằng.",
                           r=j + 1, kw=rb.keyword.strip(), r0=i + 1, kw0=ra.keyword.strip())))

    # ---- 2. Kiểm tra bảng Block
    valid_blocks: list[tuple[int, BlockKeyword, str]] = []
    for i, b in enumerate(cfg.block_rules):
        if b.role not in BLOCK_ROLES:
            issues.append(ValidationIssue(
                "block", i,
                tr("[Tên block] Dòng {r}: vị trí '{k}' không hợp lệ.", r=i + 1, k=b.role)))
            continue
        kn = normalize(b.keyword)
        if not kn:
            issues.append(ValidationIssue(
                "block", i,
                tr("[Tên block] Dòng {r}: từ khoá không được để trống.", r=i + 1)))
            continue
        if b.role != "LAPGHEP" and "_" in kn:
            issues.append(ValidationIssue(
                "block", i,
                tr("[Tên block] Dòng {r} ('{kw}'): từ khoá vị trí không được chứa dấu '_' (dấu '_' dùng ngăn cách Mã_VịTrí_KheHở).",
                   r=i + 1, kw=b.keyword.strip())))
            continue
        if not _ALLOWED_KW_RE.match(kn) or not re.search(r"[\w\u4e00-\u9fff]", kn.replace("_", "")):
            issues.append(ValidationIssue(
                "block", i,
                tr("[Tên block] Dòng {r} ('{kw}'): chỉ dùng chữ cái, chữ số hoặc khoảng trắng (không gõ ký hiệu đặc biệt).",
                   r=i + 1, kw=b.keyword.strip())))
            continue
        ns = kn.replace(" ", "")
        if b.role in ("TREN", "DUOI") and ns[-1].isdigit():
            issues.append(ValidationIssue(
                "block", i,
                tr("[Tên block] Dòng {r} ('{kw}'): vị trí '{role}' có số cấp đi kèm nên từ khoá không được kết thúc bằng chữ số.",
                   r=i + 1, kw=b.keyword.strip(), role=tr(BLOCK_ROLES[b.role]))))
            continue
        valid_blocks.append((i, b, ns))

    for idx_a in range(len(valid_blocks)):
        i, ba, nsa = valid_blocks[idx_a]
        for idx_b in range(idx_a + 1, len(valid_blocks)):
            j, bb, nsb = valid_blocks[idx_b]
            if nsa == nsb:
                if ba.role != bb.role:
                    issues.append(ValidationIssue(
                        "block", j,
                        tr("[Tên block] Dòng {r} ('{kw}'): trùng từ khoá với dòng {r0} ('{kw0}' – {role0}).",
                           r=j + 1, kw=bb.keyword.strip(), r0=i + 1, kw0=ba.keyword.strip(),
                           role0=tr(BLOCK_ROLES[ba.role]))))
                else:
                    issues.append(ValidationIssue(
                        "block", j,
                        tr("[Tên block] Dòng {r} ('{kw}'): trùng từ khoá đã khai báo ở dòng {r0}.",
                           r=j + 1, kw=bb.keyword.strip(), r0=i + 1)))
                continue

            conflict = False
            for s in _block_samples_for(bb.keyword, bb.role):
                if _single_block_matches(ba, s):
                    conflict = True
                    break
            if not conflict:
                for s in _block_samples_for(ba.keyword, ba.role):
                    if _single_block_matches(bb, s):
                        conflict = True
                        break
            if not conflict and ba.role != bb.role:
                short, long_ = (nsa, nsb) if len(nsa) <= len(nsb) else (nsb, nsa)
                if short in long_:
                    conflict = True
            if conflict:
                issues.append(ValidationIssue(
                    "block", j,
                    tr("[Tên block] Dòng {r} ('{kw}'): nằm lọt trong từ khoá dòng {r0} ('{kw0}') gây nhập nhằng.",
                       r=j + 1, kw=bb.keyword.strip(), r0=i + 1, kw0=ba.keyword.strip())))

    return issues


# ------------------------------------------------------------------ lưu / nạp JSON & cache toàn cục
_custom_config_path: str | None = None
_compiled_cache: CompiledNaming | None = None
_last_load_warning: str = ""


def config_path() -> str:
    """Đường dẫn file JSON quy tắc tên của người dùng (`~/.jig2d3d/quy_tac_ten.json`)."""
    if _custom_config_path is not None:
        return _custom_config_path
    return os.path.join(os.path.expanduser("~"), ".jig2d3d", "quy_tac_ten.json")


def set_config_path(path: str | None) -> None:
    """Đổi đường dẫn file cấu hình (dùng cho kiểm thử để không chạm vào `~/.jig2d3d` thật) rồi nạp lại."""
    global _custom_config_path
    _custom_config_path = str(path) if path is not None else None
    reload()


def get_load_warning() -> str:
    """Cảnh báo nhẹ nếu lần nạp gần nhất gặp file hỏng / lỗi (rỗng nếu bình thường)."""
    if _compiled_cache is None:
        get_compiled()
    return _last_load_warning


def load_from_file(path: str, *, warn_if_missing: bool = True) -> tuple[NamingConfig, str]:
    """Đọc NamingConfig từ `path`. File thiếu hoặc hỏng -> trả về `(default_config(), cảnh_báo)` không crash."""
    if not os.path.isfile(path):
        if warn_if_missing:
            msg = tr("Không tìm thấy file quy tắc tên '{fn}', dùng quy tắc mặc định.", fn=path)
            LOG.warning("%s", msg)
            return default_config(), msg
        return default_config(), ""
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        cfg = NamingConfig.from_dict(raw)
        errs = [e for e in validate_config(cfg) if e.level == "error"]
        if errs:
            raise ValueError(errs[0].message)
        safe_file.read_ok(path)
        return cfg, ""
    except (OSError, ValueError, TypeError, KeyError) as exc:
        msg = tr("File quy tắc tên '{fn}' bị hỏng ({err}), đã dùng lại quy tắc mặc định.", fn=path, err=exc)
        LOG.warning("%s", msg)
        if path == config_path():            # file người dùng chọn để nhập thì đừng đụng tới
            safe_file.read_failed(path, exc)
        return default_config(), msg


def export_to_file(cfg: NamingConfig, path: str) -> None:
    """Kiểm tra hợp lệ rồi ghi cấu hình ra `path` (dùng cho Lưu và Xuất ra file)."""
    errs = [e for e in validate_config(cfg) if e.level == "error"]
    if errs:
        raise ValueError("\n".join(e.message for e in errs))
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    safe_file.write_json(path, cfg.to_dict(), indent=2)


def save_config(cfg: NamingConfig) -> None:
    """Lưu cấu hình của người dùng vào `config_path()` và làm mới cache ngay lập tức."""
    export_to_file(cfg, config_path())
    reload()


def reload() -> CompiledNaming:
    """Xoá cache và nạp lại cấu hình từ đĩa (gọi sau khi người dùng Lưu hoặc đổi đường dẫn)."""
    global _compiled_cache, _last_load_warning
    p = config_path()
    cfg, warn = load_from_file(p, warn_if_missing=False)
    _last_load_warning = warn
    _compiled_cache = compile_config(cfg)
    return _compiled_cache


def get_compiled() -> CompiledNaming:
    """Lấy bộ quy tắc đã biên dịch (nạp 1 lần duy nhất rồi dùng từ cache)."""
    global _compiled_cache
    if _compiled_cache is None:
        return reload()
    return _compiled_cache


def get_config() -> NamingConfig:
    """Bản sao NamingConfig đang áp dụng (an toàn để hiển thị / chỉnh sửa trên giao diện)."""
    return copy.deepcopy(get_compiled().config)


def is_explicit_ignore(layer_name: str, cfg: CompiledNaming | NamingConfig | None = None) -> bool:
    """Layer khớp tường minh với từ khoá loại IGNORE (vd '0', 'Defpoints' hoặc từ khoá người dùng thêm)."""
    comp = _ensure_compiled(cfg)
    return bool(comp.ignore_re and comp.ignore_re.match(normalize(layer_name)))


def is_frame_block(block_name: str, cfg: CompiledNaming | NamingConfig | None = None) -> bool:
    """Tên block khớp từ khoá khung lắp ghép trong tab Tên block (mặc định: 'lapghep')."""
    comp = _ensure_compiled(cfg)
    return normalize(block_name).replace(" ", "") in comp.block_frame


def _ensure_compiled(cfg: CompiledNaming | NamingConfig | None) -> CompiledNaming:
    if cfg is None:
        return get_compiled()
    if isinstance(cfg, CompiledNaming):
        return cfg
    return compile_config(cfg)
