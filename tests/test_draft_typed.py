"""Đọc chữ gõ ở dòng lệnh của Thiết kế 2D: toạ độ, chiều dài, lựa chọn, tên lệnh (kể cả khi Unikey đang bật Telex)."""
import unicodedata

import pytest

from jig2d3d.core.draft.command import ENTER, REGISTRY, Ask, Ctx, Runner
from jig2d3d.core.draft.document import Draft, DraftError
from jig2d3d.core.draft.space import Space
from jig2d3d.core.draft.typed import find_typed, ortho, parse, untelex

POINT = Ask("point", "Điểm")


def diem(base=None, **kw):
    return Ask("point", "Điểm", base=base, **kw)


SO = Ask("number", "Số")


# ------------------------------------------------------------------ Unikey

@pytest.mark.parametrize("go, ra", [
    ("Ẽ", "EX"), ("ẽ", "EX"), ("Ả", "AR"), ("Â", "AA"), ("Đ", "DD"), ("đ", "DD"), ("Ê", "EE"), ("Ô", "OO"), ("Ó", "OS"),
    ("Ò", "OF"), ("Ọ", "OJ"), ("Ư", "UW"), ("Ơ", "OW"), ("Ă", "AW"), ("Ấ", "AAS"), ("Ậ", "AAJ"), ("Ợ", "OWJ"),
    ("ẼTEND", "EXTEND"), ("co", "CO"), ("3P", "3P"), ("", "")])
def test_untelex(go, ra):
    assert untelex(go) == ra
    assert untelex(unicodedata.normalize("NFD", go)) == ra          # Unikey gõ Unicode tổ hợp


def test_ten_lenh_qua_untelex_van_nhu_cu():
    for cmd in REGISTRY.values():
        for ten in (cmd.key, *cmd.aliases):
            assert untelex(ten) == ten and find_typed(ten) is cmd


@pytest.mark.parametrize("go, lenh", [
    ("l", "LINE"), (" ex ", "EXTEND"), ("Ẽ", "EXTEND"), ("Ả", "ARRAY"),
    # tên dài bị Telex nuốt chữ
    ("ẺASE", "ERASE"), ("ÉAE", "ERASE"), ("ÒFSET", "OFFSET"), ("OFSET", "OFFSET")])
def test_find_typed(go, lenh):
    assert find_typed(go).key == lenh


@pytest.mark.parametrize("ten", ["MIRROR", "CHAMFER", "EXPLODE", "CIRCLE"])
def test_find_typed_ten_mat_chu_dau_thanh(ten):
    # gõ qua Telex mất 1 chữ dấu thanh
    mat = next(ten[:i] + ten[i + 1:] for i, ch in enumerate(ten) if ch in "SFRXJWZ")
    assert find_typed(mat).key == ten


@pytest.mark.parametrize("go", ["abcd", "", "   ", "S S S", "ssff", "10,5"])
def test_find_typed_sai_thi_none(go):
    assert find_typed(go) is None


def test_find_typed_trung_nhieu_lenh_thi_none(monkeypatch):
    from jig2d3d.core.draft.command import Command
    for ten in ("TASTE", "TAXTE"):
        monkeypatch.setitem(REGISTRY, ten, Command(ten, (), ten, "Thử", None))
    assert find_typed("TATE") is None and find_typed("TASTE").key == "TASTE"


# ------------------------------------------------------------------ toạ độ, chiều dài

@pytest.mark.parametrize("go, base, ra", [
    ("10,5", None, (10, 5)), ("10;5", None, (10, 5)), (" 10 , 5 ", None, (10, 5)), ("10,5,7", None, (10, 5)),
    ("-3.2,.5", None, (-3.2, .5)), ("1/2,3+1/2", None, (.5, 3.5)), ("-3+1/2,0", None, (-3.5, 0)),
    ("10,5", (1, 1), (10, 5)), ("@3,-2", (1, 1), (4, -1)), ("@ 3; -2", (1, 1), (4, -1)),
    ("@10<90", (0, 0), (0, 10)), ("@10<-90", (1, 1), (1, -9)), ("10<90", (5, 5), (0, 10)), ("10<180", None, (-10, 0))])
def test_toa_do(go, base, ra):
    assert parse(go, diem(base)) == pytest.approx(ra, abs=1e-9)


def test_chieu_dai_theo_huong_chuot():
    assert parse("25", diem((0, 0)), cursor=(3, 4)) == pytest.approx((15, 20))
    assert parse("25", diem((0, 0)), cursor=(3, 4), ortho=True) == pytest.approx((0, 25))
    assert parse("25", diem((1, 1)), cursor=(-4, 2), ortho=True) == pytest.approx((-24, 1))
    assert parse("-5", diem((0, 0)), cursor=(3, 4)) == pytest.approx((-3, -4))
    # toạ độ gõ tay không bị ép vuông góc
    assert parse("@3,4", diem((0, 0)), cursor=(9, 0), ortho=True) == (3, 4)


@pytest.mark.parametrize("base, p, ra", [
    ((0, 0), (3, 4), (0, 4)), ((0, 0), (-5, 4), (-5, 0)), ((1, 2), (4, 5), (4, 2))])
def test_ortho(base, p, ra):
    assert ortho(base, p) == ra


def test_goc_khung():
    goc = diem((1, 1), corner=True)
    assert parse("@3,4", goc, ortho=True) == (4, 5)
    assert parse("7,8", goc) == (7, 8)
    with pytest.raises(DraftError, match="@"):
        parse("25", goc, cursor=(3, 4))


@pytest.mark.parametrize("go, ask, cursor", [
    ("@3,2", POINT, None), ("@10<90", POINT, None),             # chưa có điểm gốc
    ("25", POINT, (3, 4)),
    ("25", diem((0, 0)), None), ("25", diem((1, 1)), (1, 1)),   # chưa rõ hướng
    ("abc", POINT, None), ("10,", POINT, None), ("1,2,3,4", POINT, None), ("10,5,x", POINT, None),
    ("inf,1", POINT, None), ("nan,1", POINT, None), ("1e999,1", POINT, None), ("9" * 400 + ",1", POINT, None),
    ("10<" + "9" * 400, POINT, None), ("@" + "9" * 308 + ",0", diem((1.7e308, 0)), None)])
def test_diem_sai(go, ask, cursor):
    with pytest.raises(DraftError):
        parse(go, ask, cursor=cursor)


# ------------------------------------------------------------------ số

@pytest.mark.parametrize("go, ra", [
    ("1/2", .5), (".5", .5), ("5.", 5), ("-3.2", -3.2), ("+4", 4), (" 12 ", 12), ("3+1/2", 3.5), ("-3+1/2", -3.5)])
def test_so(go, ra):
    assert parse(go, SO) == ra


@pytest.mark.parametrize("go", [
    "abc", "inf", "nan", "-inf", "1/0", "3+1/0", "10,5", "2*3", "1_000", "__import__('os')", "9" * 400,
    "9" * 400 + "/" + "9" * 400])
def test_so_sai(go):
    with pytest.raises(DraftError, match="1 số"):
        parse(go, SO)


def test_hoi_so_nhan_ca_diem():
    ask = Ask("number", "Bán kính", base=(1, 1), points=True)
    assert parse("25", ask, cursor=(3, 4)) == 25
    assert parse("10,5", ask) == (10, 5)
    assert parse("@3,4", ask) == (4, 5)
    with pytest.raises(DraftError, match="1 số"):
        parse("abc", ask)


# ------------------------------------------------------------------ Enter, lựa chọn, chữ, bấm chọn

@pytest.mark.parametrize("kind", ["point", "number", "text", "pick", "select", "word"])
def test_chu_trong(kind):
    assert parse("", Ask(kind, "?")) is ENTER
    assert parse("", Ask(kind, "?", default=4.0)) == 4.0
    if kind != "text":
        assert parse("  ", Ask(kind, "?")) is ENTER


@pytest.mark.parametrize("kind", ["point", "number", "pick", "select", "word"])
def test_lua_chon(kind):
    ask = Ask(kind, "?", ("C", "3P", "AA"), base=(0, 0))
    assert parse(" c ", ask) == "C"
    assert parse("3p", ask) == "3P"
    assert parse("â", ask) == "AA"


def test_lua_chon_sai():
    with pytest.raises(DraftError, match="C, K"):
        parse("x", Ask("word", "?", ("C", "K")))


def test_chu_giu_nguyen():
    ask = Ask("text", "?")
    for go in ("  Lỗ ẽ đặt Â ", "10,5", "c", "   "):
        assert parse(go, ask) == go
    assert parse("c", Ask("text", "?", ("C",))) == "c"


@pytest.mark.parametrize("kind", ["pick", "select"])
@pytest.mark.parametrize("go", ["10,5", "25", "abc"])
def test_bam_chon_thi_khong_go_duoc(kind, go):
    with pytest.raises(DraftError, match="bấm"):
        parse(go, Ask(kind, "?", ("U",)))


# ------------------------------------------------------------------ cùng Runner

def test_go_ca_lenh():
    d, said = Draft.new(), []
    r = Runner(Ctx(d, Space(d), [], {}, said.append))
    r.start(find_typed("l").key)
    for go in ("1,1", "@3,-2", "@10<90", "5", "c"):
        r.send(parse(go, r.ask, cursor=(0, 9), ortho=True))
    ends = [(e.dxf.end.x, e.dxf.end.y) for e in d.entities()]
    assert r.ask is None and not said
    assert ends == [pytest.approx(p) for p in ((4, -1), (4, 9), (-1, 9), (1, 1))]
