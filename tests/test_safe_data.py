"""Thông số người dùng đã điền không được mất: ghi dở, chữ hỏng bảng mã, JSON hỏng, khôi phục nhầm, đổi tên bản vẽ."""
import builtins
import json
import os

import pytest

from helpers_do_ben import dung_bo
from jig2d3d.core import assembly, drawing_sheet, ignored, snapshot
from jig2d3d.core import materials as mt
from jig2d3d.core import naming_config as nc
from jig2d3d.core.model import JigModel


def _bo(path, n=3):
    return assembly.build_assembly(JigModel(dung_bo(path, n)))


def _dien(asm):
    asm.parts[2].side, asm.sets, asm.item_code = "up", 12, "KTD000999"
    assembly.save_positions(asm)
    return assembly.positions_path(asm)


GHI = {
    ".lapghep.json": lambda d: _ghi_lapghep(d),
    ".boqua.json": lambda d: (d / "bo.boqua.json", lambda: ignored._save(str(d / "bo.dxf"), {"error|Nét hở", "error|x"})),
    "vat_lieu.json": lambda d: (d / "vl.json", lambda: mt.export_to_file(mt.default_config(), str(d / "vl.json"))),
    "quy_tac_ten.json": lambda d: (d / "qt.json", lambda: nc.export_to_file(nc.default_config(), str(d / "qt.json"))),
    "khung_ban_ve.json": lambda d: (d / "kh.json", lambda: drawing_sheet.save_options(drawing_sheet.SheetOptions(),
                                                                                      str(d / "kh.json"))),
}


def _ghi_lapghep(d):
    asm = _bo(d / "bo.dxf")
    _dien(asm)
    return assembly.positions_path(asm), lambda: assembly.save_positions(asm)


@pytest.mark.parametrize("ten", GHI)
def test_dia_day_giua_chung_khong_mat_file_cu(ten, tmp_path, monkeypatch):
    path, luu = GHI[ten](tmp_path)
    luu()
    before = open(path, encoding="utf-8").read()
    goc = builtins.open

    class Day:                       # ghi được 20 ký tự thì hết chỗ
        def __init__(self, fh):
            self.fh, self.n = fh, 0

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.fh.close()

        def write(self, s):
            self.n += len(s)
            if self.n > 20:
                self.fh.flush()
                raise OSError(28, "No space left on device")
            return self.fh.write(s)

        def __getattr__(self, k):
            return getattr(self.fh, k)

    monkeypatch.setattr(builtins, "open", lambda f, mode="r", *a, **k: Day(goc(f, mode, *a, **k)) if "w" in mode
                        else goc(f, mode, *a, **k))
    with pytest.raises(OSError):
        luu()
    monkeypatch.undo()
    assert open(path, encoding="utf-8").read() == before
    assert not [f for f in os.listdir(tmp_path) if f.endswith(".tmp")]


def test_ten_block_hong_bang_ma(tmp_path):
    """DXF R2000 ghi sai $DWGCODEPAGE: tên block có byte lẻ -> trước đây lưu là văng lỗi và file bị cụt."""
    asm = _bo(tmp_path / "bo.dxf")
    asm.parts[1].block = "KTD000999-02\udc81\udc8d_Z10"
    asm.parts[1].side = "up"
    path = _dien(asm)
    data = json.load(open(path, encoding="utf-8"))
    assert data["_sets"] == 12 and data["KTD000999-02\udc81\udc8d_Z10#0"] == {"side": "up"}


@pytest.mark.parametrize("hong", [b"\0" * 80, b'{"_sets": 12, "KTD', b"[]", b'{"_order": 5}'])
def test_json_hong_van_mo_duoc_va_con_ban_giu(hong, tmp_path):
    path = _dien(_bo(tmp_path / "bo.dxf"))
    open(path, "wb").write(hong)
    asm = assembly.build_assembly(JigModel(str(tmp_path / "bo.dxf")))
    assert any("bị hỏng" in i.message for i in asm.issues)
    asm.parts[1].side = "up"
    assembly.save_positions(asm)                         # sửa 1 ô: file bị ghi đè
    assert open(path + ".hong", "rb").read() == hong     # bản hỏng vẫn còn để cứu


def test_khoi_phuc_nham_van_lay_lai_duoc(tmp_path):
    asm = _bo(tmp_path / "bo.dxf")
    path = _dien(asm)
    dxf = str(tmp_path / "bo.dxf")
    snapshot.save_snapshot(dxf)
    os.utime(snapshot.snapshot_path(dxf), (1, 1))
    asm.sets = 30                                        # làm tiếp sau khi lưu trạng thái
    assembly.save_positions(asm)
    assert snapshot.differs(dxf) and snapshot.newer_than_snapshot(dxf)
    snapshot.restore_snapshot(dxf)
    assert json.load(open(path, encoding="utf-8"))["_sets"] == 12
    kept = json.load(open(snapshot.undo_path(dxf), encoding="utf-8"))["files"]
    assert json.loads(kept[os.path.basename(path)])["_sets"] == 30


def test_doi_ten_ban_ve_van_tim_lai_duoc_thong_so(tmp_path):
    _dien(_bo(tmp_path / "KTD999 - 1 .dxf"))
    os.rename(tmp_path / "KTD999 - 1 .dxf", tmp_path / "KTD000999 - 1.dxf")
    dxf = str(tmp_path / "KTD000999 - 1.dxf")
    m = JigModel(dxf)
    assert assembly.build_assembly(m).sets == 1          # thông số nằm lại ở tên cũ
    used = {e.dxf.name for e in m.asm_inserts}
    found = snapshot.find_donor(dxf, used)
    assert found == ("KTD999 - 1 ", 1, 3)
    assert snapshot.adopt(dxf, found[0]) == 1
    assert assembly.build_assembly(JigModel(dxf)).sets == 12
    assert snapshot.find_donor(dxf, used) is None        # đã có thông số riêng: không hỏi nữa
    other = dung_bo(tmp_path / "khac.dxf", 2)
    assert snapshot.find_donor(other, {"BLOCK_KHAC"}) is None


def _hai_bo(path, names=("KTD000999-01_BASE", "KTD000999-02_Z10"), them=()):
    """Bản vẽ 2 khung 'lapghep' dùng chung block (Bo1, Bo2). them: định nghĩa block thừa, không chèn."""
    import ezdxf
    d = ezdxf.new()
    m = d.modelspace()
    for k, n in enumerate((*names, *them)):
        w = 200 if k == 0 else 20
        d.blocks.new(n).add_lwpolyline([(0, 0), (w, 0), (w, w), (0, w)], close=True,
                                       dxfattribs={"layer": "PHOI 10" if k == 0 else "PHOI 5"})
    for x in (0, 1000):
        m.add_lwpolyline([(x, 0), (x + 400, 0), (x + 400, 300), (x, 300)], close=True, dxfattribs={"layer": "lapghep"})
        for k, n in enumerate(names):
            m.add_blockref(n, (x + 10 + 25 * k, 10 + 10 * k))
    d.saveas(path)
    return str(path)


def _cac_bo(dxf):
    from jig2d3d.core import asm_sets
    base = JigModel(dxf)
    sets = asm_sets.asm_sets(base)
    return base, [s.name for s in sets], [assembly.build_assembly(asm_sets.use_set(base, sets, i)) for i in range(len(sets))]


def _tim(dxf):
    """Gợi ý mà cửa sổ chính đưa ra (câu hỏi), và nhận luôn."""
    from PySide6 import QtWidgets
    from jig2d3d.ui.main_window import MainWindow
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w, hoi = MainWindow(), []
    w._ask = lambda text: hoi.append(text) or True
    w._offer_donor(JigModel(dxf))
    w.close()
    return hoi


def test_doi_ten_ban_ve_nhieu_bo_moi_bo_giu_dung_so_cua_no(tmp_path):
    from jig2d3d.core import cost
    _, _, asms = _cac_bo(_hai_bo(tmp_path / "cu.dxf"))
    for a, n in zip(asms, (50, 7)):
        a.sets, a.parts[1].alias = n, "Nắp"
        assembly.save_positions(a)
    cost.save_drawing_times(asms[0], cost.DrawingTimes(manual={"ktd000999-01": 60.0}))
    os.rename(tmp_path / "cu.dxf", tmp_path / "moi.dxf")
    hoi = _tim(str(tmp_path / "moi.dxf"))
    assert len(hoi) == 1 and "'cu'" in hoi[0]
    _, _, moi = _cac_bo(str(tmp_path / "moi.dxf"))
    assert [a.sets for a in moi] == [50, 7]                     # trước đây bộ này nhận số của bộ kia
    assert cost.load_drawing_times(moi[0]).manual == {"ktd000999-01": 60.0}


def test_khong_goi_y_thong_so_cua_ban_ve_khac(tmp_path):
    """Bản vẽ khác vẫn còn trong thư mục, chỉ trùng 1 tấm hoặc trùng tên block thừa chưa PURGE: không hỏi."""
    a = _bo(tmp_path / "jig_a.dxf", 3)
    a.parts[1].alias, a.sets = "Tấm chung", 25
    assembly.save_positions(a)
    chung = a.parts[1].block
    _hai_bo(tmp_path / "jig_b.dxf", ("KTD000777-01_BASE", "KTD000777-02_Z10", "KTD000777-03_Z10", chung))
    assert _tim(str(tmp_path / "jig_b.dxf")) == []
    _hai_bo(tmp_path / "jig_c.dxf", ("KTD000778-01_BASE", "KTD000778-02_Z10"), them=(chung,))
    os.remove(tmp_path / "jig_a.dxf")
    assert _tim(str(tmp_path / "jig_c.dxf")) == []


def test_khoi_phuc_khong_dung_toi_ban_ve_ten_dai_hon(tmp_path):
    a, b = _bo(tmp_path / "KTD1.dxf"), _bo(tmp_path / "KTD1_v2.dxf")
    a.sets, b.sets = 5, 30
    snapshot.save_snapshot(a.source)
    assembly.save_positions(a)
    assembly.save_positions(b)
    assert snapshot.sidecars(a.source) == ["KTD1.lapghep.json"]
    snapshot.restore_snapshot(a.source)
    assert _bo_doc(b.source).sets == 30 and _bo_doc(a.source).sets == 1


def _bo_doc(dxf):
    return assembly.build_assembly(JigModel(dxf))


def test_mo_ban_luu_nao_thi_khoi_phuc_dung_ban_do(tmp_path):
    """Khôi phục nhầm: mở thẳng '.truockhoiphuc.json' là lấy lại được; bản lưu chép sang tên khác cũng đúng nội dung."""
    from PySide6 import QtWidgets
    from jig2d3d.ui.main_window import MainWindow
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    asm = _bo(tmp_path / "bo.dxf")
    _dien(asm)                                                   # 12 bộ
    luu = snapshot.save_snapshot(asm.source)
    asm.sets = 30
    assembly.save_positions(asm)
    snapshot.restore_snapshot(asm.source)
    assert _bo_doc(asm.source).sets == 12
    w = MainWindow()
    w._ask = lambda text: True
    assert w._offer_snapshot(snapshot.undo_path(asm.source), None) == asm.source.replace("/", os.sep)
    assert _bo_doc(asm.source).sets == 30
    os.rename(luu, tmp_path / "bo-cu.trangthai.json")
    w._offer_snapshot(str(tmp_path / "bo-cu.trangthai.json"), None)
    w.close()
    assert _bo_doc(asm.source).sets == 12


def test_file_thong_so_hong_bang_ma_van_khoi_phuc_duoc(tmp_path):
    asm = _bo(tmp_path / "bo.dxf")
    path = _dien(asm)
    snapshot.save_snapshot(asm.source)
    open(path, "wb").write(b'{"_sets": 3, "x": "\xff\xfe')
    assert snapshot.differs(asm.source)
    snapshot.restore_snapshot(asm.source)
    assert _bo_doc(asm.source).sets == 12


def test_file_dang_bi_giu_luc_mo_thi_khong_ghi_de(tmp_path):
    from helpers_do_ben import Khoa
    from jig2d3d.core import cost, safe_file
    asm = _bo(tmp_path / "bo.dxf")
    path = _dien(asm)
    cost.PriceBook({"oc": cost.PriceItem("oc", 100.0), "vit": cost.PriceItem("vit", 5.0)}).save()
    with Khoa(path, kin=True), Khoa(cost.PriceBook.path(), kin=True):
        asm, book = _bo_doc(asm.source), cost.PriceBook.load()
    assert asm.sets == 1 and any("Chưa đọc được" in i.message and i.level == "error" for i in asm.issues)
    asm.parts[1].side = "down"
    with pytest.raises(safe_file.NotReadYet) as e:
        assembly.save_positions(asm)
    assert "không ghi đè" in safe_file.why(e.value) and os.path.basename(path) in safe_file.why(e.value)
    book.set("moi", 1.0)
    with pytest.raises(OSError):
        book.save()
    assert _bo_doc(asm.source).sets == 12 and len(cost.PriceBook.load().items) == 2       # dữ liệu cũ còn nguyên
    cost.PriceBook.load().save()                                 # đọc lại được rồi thì ghi bình thường


def test_moi_file_hong_deu_giu_ban_hong(tmp_path):
    from jig2d3d.core import cost
    asm = _bo(tmp_path / "bo.dxf")
    p = cost.times_path(asm)
    for k, hong in enumerate(("{cụt 1", "{cụt 2")):
        open(p, "w", encoding="utf-8").write(hong)
        cost.save_drawing_times(asm, cost.load_drawing_times(asm))
        assert open(p + ".hong" + ("2" if k else ""), encoding="utf-8").read() == hong


def test_duong_dan_dai_van_luu_duoc_va_bao_dung_ten_file(tmp_path):
    from helpers_do_ben import Khoa
    from jig2d3d.core import safe_file
    folder = tmp_path / ("d" * max(1, 200 - len(str(tmp_path))))
    folder.mkdir()
    path = str(folder / ("f" * (257 - len(str(folder)) - 5) + ".json"))
    safe_file.write_json(path, {"a": 1})
    assert json.load(open(path)) == {"a": 1} and len(os.listdir(folder)) == 1
    p = str(tmp_path / "x.json")
    safe_file.write_json(p, 1)
    with Khoa(p), pytest.raises(OSError) as e:
        safe_file.write_json(p, 2)
    assert e.value.filename == p


def test_chep_ca_dxf_lan_ban_luu_sang_ten_moi(tmp_path):
    """Khôi phục cho bản vẽ mới không được ghi đè thông số của bản vẽ cũ."""
    import shutil
    asm = _bo(tmp_path / "cu.dxf")
    _dien(asm)                                                   # 12 bộ
    snapshot.save_snapshot(asm.source)
    asm.sets = 77
    assembly.save_positions(asm)
    moi = str(tmp_path / "moi.dxf")
    shutil.copy(asm.source, moi)
    shutil.copy(snapshot.snapshot_path(asm.source), snapshot.snapshot_path(moi))
    assert snapshot.dxf_of(snapshot.snapshot_path(moi)) == moi
    snapshot.restore_snapshot(moi)
    assert _bo_doc(moi).sets == 12 and _bo_doc(asm.source).sets == 77


def test_ban_luu_cu_kem_file_cua_ban_ve_khac(tmp_path):
    a, b = _bo(tmp_path / "KTD1.dxf"), _bo(tmp_path / "KTD1_v2.dxf")
    a.sets, b.sets = 5, 30
    assembly.save_positions(a)
    assembly.save_positions(b)
    luu = snapshot.save_snapshot(a.source)
    data = json.load(open(luu, encoding="utf-8"))
    data["files"]["KTD1_v2.lapghep.json"] = '{"_sets": 2}'         # bản cũ của phần mềm từng ghi kèm như vậy
    json.dump(data, open(luu, "w", encoding="utf-8"))
    assert not snapshot.differs(a.source)
    snapshot.restore_snapshot(a.source)
    assert _bo_doc(b.source).sets == 30


def test_doi_ten_bo_duoi_va_doi_ten_bo(tmp_path):
    a = _bo(tmp_path / "KTD1_v2.dxf")
    _dien(a)
    os.rename(a.source, tmp_path / "KTD1.dxf")
    assert len(_tim(str(tmp_path / "KTD1.dxf"))) == 1 and _bo_doc(str(tmp_path / "KTD1.dxf")).sets == 12
    # đổi cả tên bộ: không ghép được bộ nào với bộ nào thì không áp số của 1 bộ cho cả bản vẽ
    d = tmp_path / "x"
    d.mkdir()
    _, _, asms = _cac_bo(_hai_bo(d / "cu.dxf"))
    for m, n in zip(asms, (50, 7)):
        m.sets, m.parts[1].alias = n, "Nắp"
        assembly.save_positions(m)
    os.remove(d / "cu.dxf")
    import ezdxf
    moi = _hai_bo(d / "moi.dxf")
    doc = ezdxf.readfile(moi)
    for x, t in ((100, "S10"), (1100, "S13")):
        doc.modelspace().add_text(t, height=10, dxfattribs={"insert": (x, -20)})
    doc.saveas(moi)
    assert _cac_bo(moi)[1] == ["S10", "S13"] and _tim(moi) == []


def test_cai_dat_dang_bi_giu_thi_khong_luu_bang_trong_de_len(tmp_path):
    from PySide6 import QtWidgets
    from helpers_do_ben import Khoa
    from jig2d3d.core import cost, materials as mt
    from jig2d3d.ui.settings_dialog import NamingSettingsDialog
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cost.save_config(cost.CostConfig(hour_rate=250000.0))
    mt.save_config(mt.get_config())
    path = os.path.join(cost.config_dir(), "chi_phi.json")
    with Khoa(path, kin=True):
        dlg = NamingSettingsDialog()
    assert not dlg.try_save(interactive=False) and cost.load_config().hour_rate == 250000.0
    dlg = NamingSettingsDialog()                                  # mở lại sau khi file được nhả: lưu bình thường
    assert dlg.try_save(interactive=False) and cost.load_config().hour_rate == 250000.0


def test_ten_phu_hong_thi_cat_ban_hong_roi_nho_lai():
    from jig2d3d.core import alias_memory
    p = alias_memory.memory_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write('{"a": "Tên')
    alias_memory.remember(["KTD1"], "Nắp")
    assert json.load(open(p, encoding="utf-8")) == {"ktd1": "Nắp"} and os.path.exists(p + ".hong")
