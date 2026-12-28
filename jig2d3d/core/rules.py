"""Quy tắc đọc tên layer -> ý nghĩa gia công.

Quy ước (không phân biệt hoa/thường, có dấu hay không dấu):
  PHOI 6            : biên dạng phôi, dày 6 mm
  A6061 20T         : vật liệu + chiều dày liền chữ T = PHOI 20 (Durostone 5T, FR4 8T…)
  F1.2              : phay từ mặt trước sâu 1.2
  F1.47+2.53--4.0   : đã phay 1.47, phay tiếp tới tổng sâu 4.0 (lấy số sau "--" hoặc "=")
  B4.2              : phay từ mặt sau (BOT) sâu 4.2
  THR               : phay thủng
  VAT C1            : vát C1 ở mặt trước, phía trong phần phay
  VAT 0.5+C1        : vát C1, mép vát thấp hơn mặt phôi 0.5
  VAT C1 BOT        : vát ở mặt sau
  THR vat 1.0+C1 BOT: phay thủng + vát mép lỗ; mép ở sâu 1.0 từ mặt sau (không ghi = 0, không tự đoán)
  VAT V60 sau 5     : dao vát khác 90° (60°, 120°…) ghi theo đường tâm dao như dưới; chữ C chỉ dành cho dao 90°
  BOT V120 sau 3.0  : đường TÂM dao vát 120° (mũi nhọn), mũi dao sâu 3.0 tính từ mặt sau
  V90 sau 1.0       : như trên, dao 90°, mặt trước
  CNC khac chu / CNC 刻字: nét / chữ khắc bằng dao vát 90° sâu 0.15 mặt trước; thêm BOT là mặt sau; ghi 'V60' / 'sau 0.2' thì theo số ghi
  DAO VAT C0.2      : đảo/chốt giữ lại (đỉnh = mặt phôi), vát đỉnh C0.2
  LASER / 刻字       : khắc laser (chỉ hiển thị)
  lapghep           : khung chữ nhật chứa các block lắp ghép (xem core/assembly.py)
  xuatbanve         : khung chữ nhật chọn bản vẽ cần xuất 3D; có khung thì mọi thứ bên ngoài không xử lý
  Còn lại           : bỏ qua (khung, kích thước, ghi chú...)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from ..i18n import tr
from . import materials
from .naming_config import CompiledNaming, LAYER_KINDS, NamingConfig, _ensure_compiled, normalize

KINDS = dict(LAYER_KINDS)
CUT_KINDS = ("F", "B", "THR")
CLOSED_KINDS = ("PHOI", "F", "B", "THR", "DAO")


@dataclass
class LayerRule:
    kind: str = "IGNORE"
    depth: float | None = None      # F/B: tổng độ sâu; PHOI: chiều dày
    start: float | None = None      # F1.47+... -> 1.47 (đã phay trước)
    chamfer: float | None = None    # VAT/DAO: cạnh vát C; F/B/THR: vát mép phay ghi chung tên ('B0.4 vat C0.3')
    offset: float = 0.0             # VAT/THR: mép vát thấp hơn mặt phôi
    angle: float | None = None      # VTOOL: góc dao (độ)
    side: str = "F"                 # VAT/DAO: mặt F hoặc B
    notes: list[str] = field(default_factory=list)  # cảnh báo khi đọc tên
    fixed_offset: bool = False      # vát của THR: độ sâu mép đúng như tên ghi, không tự lấy theo đáy hốc
    near: float = 0.0               # VAT: nét được vẽ lệch ra ngoài mép tối đa chừng này (0 = phải trùng mép)
    floor: float = float("inf")     # vát ghi chung tên layer phay: đáy của chính layer đó (mép sâu tới đây không phải mép phay)

    def describe(self) -> str:
        k = self.kind
        if k == "PHOI":
            s = tr("Phôi dày {d}", d=fmt(self.depth)) if self.depth else tr("Phôi (chưa có chiều dày)")
            if self.chamfer:
                s += tr(", vát C{c} cả mặt trước và mặt sau" if self.side == "FB"
                        else ", vát C{c} mặt sau" if self.side == "B" else ", vát C{c} mặt trước", c=fmt(self.chamfer))
            return s
        if k in ("F", "B"):
            s = tr("Mặt trước sâu {d}" if k == "F" else "Mặt sau sâu {d}", d=fmt(self.depth))
            if self.start:
                s += tr(" (từ {s})", s=fmt(self.start))
            if self.chamfer:
                s += tr(", vát mép C{c}", c=fmt(self.chamfer))
            return s
        if k == "THR" and self.chamfer:
            s = tr(KINDS[k]) + tr(", vát mép C{c} mặt sau" if self.side == "B" else ", vát mép C{c} mặt trước",
                                  c=fmt(self.chamfer))
            if self.offset:
                s += tr(", thấp hơn mặt {o}", o=fmt(self.offset))
            return s
        if k == "VAT":
            s = tr("Vát C{c} mặt sau" if self.side == "B" else "Vát C{c} mặt trước", c=fmt(self.chamfer))
            if self.offset:
                s += tr(", thấp hơn mặt {o}", o=fmt(self.offset))
            return s
        if k == "VTOOL":
            return tr("Dao vát {a}° mặt sau, mũi sâu {d}" if self.side == "B"
                      else "Dao vát {a}° mặt trước, mũi sâu {d}", a=fmt(self.angle), d=fmt(self.depth))
        if k == "DAO":
            if self.side == "B":
                return tr("Đảo mặt sau, vát đỉnh C{c}", c=fmt(self.chamfer)) if self.chamfer else tr("Đảo mặt sau")
            return tr("Đảo, vát đỉnh C{c}", c=fmt(self.chamfer)) if self.chamfer else tr("Đảo")
        return tr(KINDS[k])


def fmt(v: float | None) -> str:
    if v is None:
        return "?"
    return f"{v:.3f}".rstrip("0").rstrip(".")


_NUM = r"\d+(?:\.\d+)?|\.\d+"
_FB = re.compile(
    rf"^([FB])\s*({_NUM})((?:\s*\+\s*(?:{_NUM}))*)(?:\s*(--|=|-)\s*({_NUM}))?"
)
_PHOI_T = re.compile(rf"^({_NUM})T\b")      # "5T", "6.5T": số chiều dày liền chữ T

# Tên vật liệu hay ghi trước chiều dày ('A6061 20T', 'FR4 8T'), cộng thêm danh sách trong Cài đặt → Vật liệu.
# Chỉ nhận tên vật liệu, không nhận chữ bất kỳ: 'KHUNG 5T', 'GHI CHU 5T' không phải phôi.
_MATERIALS = (
    r"(?:AL?|AA)?(?:2024|5052|5083|6061|6063|7075)", "AL", r"ALU(?:MINI?UM)?", "NHOM",
    r"DURO(?:STONE)?", r"FR-?4", "G10", "BAKELITE", "PHIP", "POM", "PEEK", "PTFE", "TEFLON", "MICA", "ACRYLIC",
    "PMMA", "PVC", "PC", "PP", "PE", "ABS", r"PA\d*(?!\d)", "NHUA", r"SUS(?:\d{3}L?)?(?!\d)", "INOX",
    r"SS\d{3}(?!\d)", r"S\d{2}C", r"SKD\d+(?!\d)", "THEP", "DONG", "铝", "合成石", "电木", "不锈钢", "钢")


@lru_cache(maxsize=8)
def _material_re(names: tuple[str, ...]) -> re.Pattern:
    """names: vật liệu người dùng khai báo; lấy chữ đầu ('Nhôm A6061' -> NHOM) và các mã có số (A6061)."""
    words = set()
    for name in names:
        ws = re.findall(r"[^\s()/,_\-]+", normalize(name))
        words.update(w for i, w in enumerate(ws)
                     if len(w) > 1 and (i == 0 or re.match(r"[A-Z]+\d", w)) and not w.isdigit())
    alt = "|".join([re.escape(w) for w in sorted(words, key=lambda w: (-len(w), w))] + list(_MATERIALS))
    # tên kết thúc bằng chữ thì được viết liền số ('Durostone5T'); còn lại phải có dấu cách
    return re.compile(rf"^(?:PHOI[\s_\-]*)?(?:{alt})(?:(?<=\D)\s*|(?![A-Z0-9]).*?(?<![A-Z0-9.,]))"
                      r"(\d{1,3}(?:[.,]\d+)?)T(?![A-Z0-9])")


def _material_thickness(n: str) -> re.Match | None:
    """'A6061 20T', 'Durostone 5T', 'FR4 8T vat C1': vật liệu + chiều dày liền chữ T."""
    return _material_re(tuple(materials.DENSITY_MAP)).match(n)


_C = re.compile(rf"C\s*({_NUM})")
_OFF_C = re.compile(rf"({_NUM})\s*\+\s*C\s*({_NUM})")
_TOOL = re.compile(rf"\bV\s*({_NUM})")


# Tên layer mạch in (Gerber / khoan) chèn vào bản vẽ jig để tham chiếu – không phải nét gia công
_GERBER = re.compile(
    r"^(?:(?:TOP|BOTTOM|BOT|F|B)[ _.\-]*(?:SILK|SOLD|PASTE|MASK|SMD|OVERLAY|COPPER|CU(?![A-Z])|LAYER|ASSY|ASSEMBLY)"
    r"|BOARD[ _.\-]*(?:OUT|GEOMETRY)|EDGE[ _.\-]*CUTS|(?:NC[ _.\-]*)?DRILL|PANEL"
    r"|SILK|SOLDER[ _.\-]*(?:MASK|PASTE)|PASTE[ _.\-]*MASK"
    r"|(?:G(?:TL|BL|TO|BO|TS|BS|TP|BP|KO)|GM\d+|DEFPOINTS)$)")


# 'CNC khac chu' / 'CNC 刻字': khắc chữ bằng dao vát V, tên không cần ghi góc / độ sâu
_CNC_ENGRAVE = re.compile(r"^(?:(?:BOT|TOP)[\s_\-]+)?CNC[\s_\-]*(?:KHAC[\s_\-]*CHU(?![A-Z])|刻字)")
ENGRAVE_ANGLE = 90.0        # độ
ENGRAVE_V_DEPTH = 0.15      # mm


def is_cnc_engrave_layer(name: str) -> bool:
    """Layer 'CNC khac chu' / 'CNC 刻字': cả chữ TEXT/MTEXT trên layer cũng thành đường dao V, không chỉ nét vẽ."""
    return bool(_CNC_ENGRAVE.match(normalize(name)))


def _cnc_engrave_rule(n: str) -> LayerRule:
    a, d = _TOOL.search(n), re.search(rf"SAU\s*({_NUM})", n)
    return LayerRule("VTOOL", depth=float(d.group(1)) if d else ENGRAVE_V_DEPTH,
                     angle=float(a.group(1)) if a else ENGRAVE_ANGLE,
                     side="B" if re.search(r"(?<![A-Z])BOT(?![A-Z])", n) else "F")


def is_gerber_layer(name: str) -> bool:
    """Layer Gerber (và Defpoints): nếu không khớp quy tắc gia công nào thì phần mềm lờ đi hẳn."""
    return bool(_GERBER.match(normalize(name)))


def _phoi_rule(comp, n: str, m, thickness) -> LayerRule:
    r = LayerRule("PHOI", depth=float(thickness) if thickness else None)
    if comp.vat_inline_re and (mv := comp.vat_inline_re.search(n, m.end())):
        # 'PHOI 5 vat C1' / '5T vat C1' (mặt trước) · '… BOT' (mặt sau) · '… TOPBOT' (cả hai)
        r.chamfer = float(mv.group(1))
        r.side = ("FB" if re.search(r"TOP\s*BOT|BOT\s*TOP", n)
                  else "B" if re.search(r"\bBOT\b", n) else "F")
    return r


def parse_layer(name: str, cfg: CompiledNaming | NamingConfig | None = None) -> LayerRule:
    comp = _ensure_compiled(cfg)
    n = normalize(name)
    if mt := _PHOI_T.match(n):                 # chỉ ghi chiều dày liền chữ T: '5T' = 'PHOI 5' (trước cả luật bỏ qua: '0.8T')
        return _phoi_rule(comp, n, mt, mt.group(1))
    if _CNC_ENGRAVE.match(n):                  # cố định, không phụ thuộc bảng từ khoá người dùng tự đặt
        return _cnc_engrave_rule(n)
    if comp.ignore_re and comp.ignore_re.match(n):
        return LayerRule("IGNORE")
    if mt := _material_thickness(n):
        return _phoi_rule(comp, n, mt, mt.group(1).replace(",", "."))
    if (any(ck in n for ck in comp.laser_cjk)
            or (comp.laser_long_re and comp.laser_long_re.match(n))
            or (comp.laser_short_re and comp.laser_short_re.match(n))):
        return LayerRule("LASER")
    if comp.lapghep_re and comp.lapghep_re.match(n):
        return LayerRule("LAPGHEP")
    if comp.xuat_re and comp.xuat_re.match(n):
        return LayerRule("XUAT")
    m = comp.phoi_re.match(n) if comp.phoi_re else None
    if m:
        return _phoi_rule(comp, n, m, m.group(1))
    if comp.thr_re and comp.thr_re.match(n):
        r = LayerRule("THR")
        if comp.vat_inline_re and (mv := comp.vat_inline_re.search(n)):
            r.chamfer = float(mv.group(1))
            r.offset = float(m2.group(1)) if (m2 := _OFF_C.search(n)) else 0.0
            r.side = "B" if re.search(r"\bBOT\b", n) else "F"
        return r
    if comp.vtool_angle_re:
        mv = comp.vtool_angle_re.search(n)
        md = comp.vtool_depth_re.search(n)
        if (mv and md
                and not (comp.f_head_re and comp.f_head_re.match(n))
                and not (comp.b_head_re and comp.b_head_re.match(n))):
            return LayerRule("VTOOL", depth=float(md.group(1)), angle=float(mv.group(1)),
                             side="B" if re.search(r"\bBOT\b", n) else "F")
    if comp.dao_re and comp.dao_re.match(n):
        c = _C.search(n)
        return LayerRule("DAO", chamfer=float(c.group(1)) if c else None,
                         side="B" if "BOT" in n else "F")
    if ((comp.vat_head_re and comp.vat_head_re.match(n))
            or (comp.vat_bot_re and comp.vat_bot_re.match(n))):
        side = "B" if "BOT" in n else "F"
        m2 = _OFF_C.search(n)
        if m2:
            r = LayerRule("VAT", chamfer=float(m2.group(2)), offset=float(m2.group(1)), side=side)
        else:
            c = _C.search(n)
            r = LayerRule("VAT", chamfer=float(c.group(1)) if c else None, side=side)
        v = _TOOL.search(n)
        if v and float(v.group(1)) != 90:
            a = fmt(float(v.group(1)))
            r.notes.append(f"Layer '{name}': chữ C chỉ dùng cho dao 90°; dao {a}° ghi dạng 'VAT V{a} sau <độ sâu>'")
        return r
    for side, fb_re in (("F", comp.f_re), ("B", comp.b_re)):
        if fb_re and (m := fb_re.match(n)):
            first, rest, sep, total = m.groups()
            terms = [float(first)] + [float(t) for t in re.findall(_NUM, rest or "")]
            r = LayerRule(side)
            s = sum(terms)
            # dấu '-' đơn chỉ hiểu là tổng độ sâu khi đi sau phép cộng (vd F1.5+1.5-3.0); không có '+' thì F2-1 là hậu tố
            if total is not None and (sep != "-" or len(terms) > 1):
                r.depth = float(total)
                if len(terms) > 1 and abs(s - r.depth) > 0.005:
                    r.notes.append(
                        f"Layer '{name}': {' + '.join(fmt(t) for t in terms)} = {fmt(s)}, "
                        f"nhưng ghi {fmt(r.depth)}")
            else:
                r.depth = s
            if len(terms) > 1:
                r.start = terms[0]
            if comp.vat_inline_re and (mv := comp.vat_inline_re.search(n, m.end())):
                r.chamfer = float(mv.group(1))
            return r
    return LayerRule("IGNORE")
