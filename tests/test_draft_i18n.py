"""Mọi câu của Thiết kế 2D hiện cho người dùng đều có bản dịch 中文: quét thẳng mã nguồn để không sót câu nào."""
import ast
import re
from pathlib import Path

import pytest

from jig2d3d import i18n
from jig2d3d.core.draft.command import REGISTRY
from jig2d3d.i18n_ve_2d import PATTERNS_VE_2D

GOC = Path(__file__).parents[1] / "jig2d3d"
NGAM = {"RuntimeError", "TypeError", "ValueError", "DXFStructureError"}         # lỗi của người viết mã, người dùng không thấy
KHONG_HIEN = {"Thử"}                                                            # tên bước trên bản vẽ nháp
VIET = re.compile(r"[À-ÖÙ-öù-ɏḀ-ỹ]")                     # trừ Ø


def _bo_qua(goi) -> bool:
    f = goi.func
    return isinstance(f, ast.Attribute) and (getattr(f.value, "id", "") == "LOG" or f.attr in NGAM) or getattr(f, "id", "") in NGAM


def _cau(cay):
    """(dòng, câu) – chỗ điền giá trị trong f-string thay bằng '7'."""
    bo, dau = set(), []
    for n in ast.walk(cay):
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):       # docstring
            bo.add(id(n.value))
        elif isinstance(n, ast.Call) and _bo_qua(n):
            bo.update(id(x) for x in ast.walk(n))
        elif isinstance(n, ast.JoinedStr):
            bo.update(id(x) for x in ast.walk(n) if x is not n)
    for n in ast.walk(cay):
        if id(n) in bo:
            continue
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            dau.append((n.lineno, n.value.replace("{:g}", "7")))
        elif isinstance(n, ast.JoinedStr):
            dau.append((n.lineno, "".join(v.value if isinstance(v, ast.Constant) else "7" for v in n.values)))
    return [(d, c) for d, c in dau if VIET.search(c) and len(c) > 1 and not c.startswith("[") and c not in KHONG_HIEN]


@pytest.fixture
def zh():
    i18n.set_lang("zh")
    yield
    i18n.set_lang("vi")


def test_khong_sot_cau_nao(zh):
    thieu = []
    for fn in sorted([*(GOC / "core/draft").glob("*.py"), *(GOC / "ui/draft").glob("*.py")]):
        for dong, cau in _cau(ast.parse(fn.read_text(encoding="utf-8"))):
            if cau == "Bỏ qua 7 nét 7.":                    # lý do ghép vào, kiểm ở test dưới
                continue
            if VIET.search(i18n.tr(cau)):
                thieu.append(f"{fn.name}:{dong} {cau}")
    assert not thieu, "\n".join(thieu)


def test_ten_lenh(zh):
    for cmd in REGISTRY.values():
        assert cmd.text in i18n.ZH and cmd.group in i18n.ZH, cmd
        for dau in ("Hoàn tác", "Làm lại"):
            assert not re.search(r"[A-Za-zÀ-ɏḀ-ỹ]", i18n.tr(f"{dau}: {cmd.text}")), cmd.text


@pytest.mark.parametrize("vi, trung", PATTERNS_VE_2D)
def test_mau_khong_bi_mau_khac_giu_mat(zh, vi, trung):
    def dien(s):
        return re.sub(r"\{(\w+)\}", r"9\1", s)
    assert i18n.tr(dien(vi)) == dien(trung)


@pytest.mark.parametrize("ly_do", ["không còn trong bản vẽ", "đang ẩn", "không dùng được cho lệnh này", "ở layer đang khoá"])
def test_ly_do_bo_qua(zh, ly_do):
    assert i18n.tr(f"Bỏ qua 3 nét {ly_do}.").startswith("已跳过 3 个")
