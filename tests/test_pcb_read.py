"""Jig từ PCB – đọc file: ODB++, Gerber, khoan, BOM, pick and place, ghép pick and place vào panel, kho kích thước."""
import collections
import io
import os
import sys
import zipfile

import pytest
from shapely.geometry import box
from shapely.ops import unary_union

sys.path.insert(0, os.path.dirname(__file__))
import pcb_samples as ps  # noqa: E402

from jig2d3d.core import pcb_gerber as gb  # noqa: E402
from jig2d3d.core import pcb_match as mt  # noqa: E402
from jig2d3d.core import pcb_odb as po  # noqa: E402
from jig2d3d.core import pcb_store as st  # noqa: E402
from jig2d3d.core import pcb_table as tab  # noqa: E402
from jig2d3d.core.pcb_job import PcbJob  # noqa: E402

TRUTH = sorted((r, p[0], round(ox + p[1], 2), round(oy + p[2], 2)) for ox, oy in ps.origins() for r, p in ps.PARTS.items())


def places(board):
    return sorted((c.ref, c.side, round(c.x, 2), round(c.y, 2)) for c in board.comps if c.ref != "J1")


# ------------------------------------------------------------------ ODB++
@pytest.mark.parametrize("how", ["dir", "tgz", "zip", "Z"])
def test_odb_panel_every_packing(tmp_path, how):
    path = ps.write_odb(tmp_path / "don", how)
    assert po.looks_odb(path)
    job = po.OdbJob(path)
    assert job.best_step() == "panel" and job.count("panel") == (68, 4)
    b = job.board()
    assert b.boards == 4 and b.outline.bounds == pytest.approx((0, 0, 92, 72)) and places(b) == TRUTH
    assert {c.ref: c.height for c in b.comps if c.ref in ("U1", "L1")} == pytest.approx({"U1": 1.75, "L1": 4.8})


def test_odb_inch_and_single_board(tmp_path):
    job = po.OdbJob(ps.write_odb(tmp_path / "don", units="INCH"))
    assert places(job.board()) == TRUTH
    b = job.board("pcb")
    assert b.boards == 1 and b.outline.bounds == pytest.approx((0, 0, 40, 30), abs=1e-4)
    j1 = next(c for c in b.comps if c.ref == "J1")
    assert [tuple(round(v, 2) for v in p) for p in j1.pins] == [(8.0, 6.0, 1.0), (10.54, 6.0, 1.0)]


def test_odb_bodies_cover_every_pad(tmp_path):
    """Hình vỏ xoay / lật sai hướng thì sẽ hở pad: kiểm cả mặt BOT (ODB++ ghi cờ M)."""
    for c in po.OdbJob(ps.write_odb(tmp_path / "don")).board("pcb").comps:
        if c.ref != "J1":
            for x, y, a, b in ps.pads_of(c.ref):
                assert c.body.buffer(0.01).contains(box(x - a / 2, y - b / 2, x + a / 2, y + b / 2)), c.ref


def test_odb_flipped_boards_swap_sides(tmp_path):
    """Panel âm dương: nửa trên lật mặt thì linh kiện TOP thành BOT và ngược lại, vị trí lật gương."""
    b = po.OdbJob(ps.write_odb(tmp_path / "don", flip=True)).board()
    assert collections.Counter(c.side for c in b.comps) == {"T": 34, "B": 34}
    assert {(c.side, round(float(c.x), 2), round(float(c.y), 2)) for c in b.comps if c.ref == "U1"} == {
        ("T", 17, 23), ("T", 59, 23), ("B", 33, 55), ("B", 75, 55)}


def test_odb_default_height_is_not_trusted(tmp_path):
    """Thư viện để mọi con cùng 1 chiều cao là số mặc định: coi như chưa có, không được khoét theo."""
    files = ps.odb_files()
    for k, v in files.items():
        if k.endswith("components"):
            import re
            files[k] = re.sub(rb";0=[\d.]+", b";0=1", v)
    for n, d in files.items():
        full = tmp_path / n
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(d)
    b = po.OdbJob(str(tmp_path / "job")).board()
    assert all(c.height is None for c in b.comps) and any("số mặc định" in t for _, t in b.notes)


def test_bad_archives_explain_themselves(tmp_path):
    (tmp_path / "hong.tgz").write_bytes(b"\x1f\x8b" + b"x" * 50)
    with pytest.raises(ValueError, match="Không nhận ra file nào|bị hỏng"):
        PcbJob([str(tmp_path / "hong.tgz")])
    with zipfile.ZipFile(tmp_path / "khac.zip", "w") as z:
        z.writestr("doc.txt", "xin chao")
        z.writestr("goc.rar", "Rar!")
    with pytest.raises(ValueError, match="giải nén"):
        PcbJob([str(tmp_path / "khac.zip")])


def test_unlzw_reads_real_compress_output():
    """Mẫu do lệnh compress thật tạo ra (chuỗi 'TOBEORNOTTOBEORTOBEORNOT')."""
    assert po.unlzw(bytes.fromhex("1f9d90549e0829f2448a932754020e2ca890a04184")) == b"TOBEORNOTTOBEORTOBEORNOT"
    assert po.unlzw(ps.compress(b"TOBEORNOTTOBEORTOBEORNOT" * 90)) == b"TOBEORNOTTOBEORTOBEORNOT" * 90


# ------------------------------------------------------------------ gom file
def test_odb_inside_zip_and_duplicates(tmp_path):
    odb = ps.write_odb(tmp_path / "odb", "tgz")
    with zipfile.ZipFile(tmp_path / "khach.zip", "w") as z:
        z.write(odb, "don hang/odb.tgz")
        z.writestr("ghi chu.txt", "xin chao")
    job = PcbJob([str(tmp_path / "khach.zip")])
    job.read()
    assert job.name == "khach" and job.board.kind == "odb" and places(job.board) == TRUTH
    g = ps.write_gerber(tmp_path / "g")
    with zipfile.ZipFile(tmp_path / "g.zip", "w") as z:
        for n in os.listdir(g):
            z.write(os.path.join(g, n), n)
    files, _ = mt.gather([g, str(tmp_path / "g.zip")])              # chọn cả thư mục lẫn file .zip của nó
    assert len(files) == 6


def test_panel_set_wins_over_single_board(tmp_path):
    """Khách gửi cả Gerber bo đơn lẫn panel: lấy bộ có viền to hơn."""
    ps.write_gerber(tmp_path / "don" / "panel")
    one = tmp_path / "don" / "bo don"
    one.mkdir()
    (one / "pcb.GKO").write_text(ps.outline_gerber(40, 30))
    (one / "pcb.GTP").write_text(ps.paste_gerber("T"))
    with zipfile.ZipFile(tmp_path / "x.zip", "w") as z:
        for root, _, fs in os.walk(tmp_path / "don"):
            for f in fs:
                z.write(os.path.join(root, f), os.path.relpath(os.path.join(root, f), tmp_path / "don"))
    job = PcbJob([str(tmp_path / "x.zip")])
    job.read()
    assert job.board.outline.bounds == pytest.approx((0, 0, 92, 72)) and places(job.board) == TRUTH
    assert {f.name: f.kind for f in job.files if "don" in f.name} == {"bo don/pcb.GKO": "", "bo don/pcb.GTP": ""}


def test_missing_outline_is_explained(tmp_path):
    job = PcbJob([ps.write_gerber(tmp_path / "g", gko=None)])
    with pytest.raises(ValueError, match="viền panel"):
        job.read()


# ------------------------------------------------------------------ Gerber + pick and place
def test_single_board_placement_is_spread_over_the_panel(tmp_path):
    """Pick and place chỉ có 1 bo và khác gốc toạ độ: máy tự tìm đủ 4 bo, đúng vị trí."""
    job = PcbJob([ps.write_gerber(tmp_path / "g", shift=(137.2, -41.7))])
    job.read()
    assert job.fit.auto and job.board.boards == 4 and places(job.board) == TRUTH
    assert {c.code for c in job.board.comps if c.ref == "L1"} == {"SWPA5040"}


CODES = sorted({p[5] for p in ps.PARTS.values()})


@pytest.mark.parametrize("skip", [*((r,) for r in sorted(ps.PARTS)), *(tuple(r for r, p in ps.PARTS.items() if p[5] == c) for c in CODES)],
                         ids=lambda s: "+".join(s))
def test_every_missing_part_is_exposed(tmp_path, skip):
    """Gốc rễ của lỗi cấn: sót 1 linh kiện, hoặc sót cả 1 dòng BOM. Pad có kem hàn mà không ai nhận thì phải lộ ra, và vùng khoanh
    phải trùm được thân con bị sót."""
    job = PcbJob([ps.write_gerber(tmp_path / "g", skip=skip)])
    job.read()
    lost = st.apply(job.board, {})[1]
    for side in "TB":
        spots = mt.clusters(lost[side])
        gone = [ps.PARTS[r] for r in skip if ps.PARTS[r][0] == side]
        assert len(spots) <= 4 * len(gone) and bool(spots) == bool(gone)
        zone = unary_union(spots).buffer(0.01)
        for p in gone:
            long, wide = ps.PACKS[p[4]][:2] if p[3] % 180 == 0 else ps.PACKS[p[4]][1::-1]
            for ox, oy in ps.origins():
                body = box(ox + p[1] - long / 2, oy + p[2] - wide / 2, ox + p[1] + long / 2, oy + p[2] + wide / 2)
                assert body.difference(zone).area < 0.25 * body.area, (p, body.bounds)


def test_no_false_alarm_when_nothing_is_missing(tmp_path):
    job = PcbJob([ps.write_gerber(tmp_path / "g")])
    job.read()
    assert st.apply(job.board, {})[1] == {"T": [], "B": []}


def test_manual_layout_and_misfit_warning(tmp_path):
    """Không khớp được mà linh kiện rơi ra ngoài panel thì báo đỏ; gõ tay cách đặt bo thì đúng lại."""
    job = PcbJob([ps.write_gerber(tmp_path / "g", shift=(500, 500), gtp=None, gbp=None)])
    job.read()
    assert any(lv == "error" and "bằng tay" in t for lv, t in job.board.notes)
    job.layout = mt.Layout(ps.X0 - 500, ps.Y0 - 500, 0, 2, 2, ps.DX, ps.DY)
    job.read()
    assert places(job.board) == TRUTH and not any(lv == "error" for lv, _ in job.board.notes)


def test_gerber_shapes_arcs_regions_repeat():
    text = ("%FSLAX25Y25*%\n%MOIN*%\n%ADD10C,0.05*%\n%ADD11R,0.1X0.2*%\n%AMBOX*21,1,$1,$2,0,0,$3*%\n%ADD12BOX,0.1X0.04X90*%\n%LPD*%\n"
            "G75*\nD11*\nX100000Y100000D03*\nD12*\nX300000Y100000D03*\n"
            "G36*\nG01*\nX500000Y0D02*\nX600000Y0D01*\nG03*\nX500000Y100000I-100000J0D01*\nG01*\nX500000Y0D01*\nG37*\n"
            "%SRX2Y1I10.0J0*%\nD10*\nX0Y500000D03*\n%SR*%\nM02*\n")
    got = sorted(gb.read_gerber(text).shapes, key=lambda p: (round(p.centroid.x), p.area))
    assert len(got) == 5
    assert sorted(round(p.area, 1) for p in got) == pytest.approx([1.3, 1.3, 2.6, 12.9, 5.1 * 0 + 506.7], abs=0.1)
    assert max(p.bounds[2] for p in got) == pytest.approx(254.6, abs=0.1)


@pytest.mark.parametrize("head,a,b", [
    ("M48\nMETRIC,LZ,000.000\nT1C0.8\n%\nT1\n", "X0015Y002", "X015Y0205"), ("M48\nINCH,TZ\nT1C0.0315\n%\nT1\n", "X5906Y7874", "X5906Y8071"),
    ("M48\nMETRIC\nT1C0.800\n%\nG90\nT1\n", "X1.5Y2.0", "X15.0Y20.5"), ("M48\nINCH\nT01C0.0315\n%\nT01\n", "X.05906Y.07874", "X.5906Y.8071")])
def test_drill_formats(head, a, b):
    holes = gb.read_drill(head + a + "\n" + b + "\nM30\n")
    assert len(holes) == 2 and all(h.d == pytest.approx(0.8, abs=0.01) for h in holes)
    assert holes[1].shape.centroid.x == pytest.approx(15.0, abs=0.01) and holes[1].shape.centroid.y == pytest.approx(20.5, abs=0.01)


# ------------------------------------------------------------------ bảng
def test_tables_in_many_dialects(tmp_path):
    import openpyxl
    mil = ("Altium Designer Pick and Place Locations\n\nDesignator Footprint  Mid X     Mid Y     TB  Rotation Comment\n\n"
           "R1         R0603      1000mil   -500mil   T   90.00    10K 1%\nU2         SOIC 8     2000mil   0mil      B   0.00     LM358\n")
    vn = "Ký hiệu;Tọa độ X (mm);Tọa độ Y (mm);Góc xoay;Mặt;Vỏ\nR1;25,4;-12,7;90;TOP;R0603\nU2;50,8;0;0;BOT;SOIC 8\n".encode("utf-8")
    cn = "位号,封装,中心X,中心Y,角度,层\nR1,R0603,25.4mm,-12.7mm,90,顶层\nU2,SOIC 8,50.8mm,0mm,0,底层\n".encode("gbk")
    ut = "Designator\tFootprint\tMid X\tMid Y\tLayer\tRotation\nR1\tR0603\t25.4mm\t-12.7mm\tT\t90\nU2\tSOIC 8\t50.8mm\t0mm\tB\t0\n".encode("utf-16")
    wb = openpyxl.Workbook()
    for row in (["Bảng toạ độ"], [], ["RefDes", "PACKAGE", "SYM_X", "SYM_Y", "SYM_ROTATE", "SYM_MIRROR"], ["R1", "R0603", 25.4, -12.7, 90, "NO"], ["U2", "SOIC 8", 50.8, 0, 0, "YES"]):
        wb.active.append(row)
    xl = io.BytesIO()
    wb.save(xl)
    for data in (mil.encode(), vn, cn, ut, xl.getvalue()):
        rows = tab.read_rows("x", data)
        assert tab.table_kind(rows) == "place"
        got = [(s.ref, round(s.x, 2), round(s.y, 2), s.rot, s.side, s.package) for s in tab.read_place(rows)]
        assert got == [("R1", 25.4, -12.7, 90, "T", "R0603"), ("U2", 50.8, 0, 0, "B", "SOIC 8")], data[:60]


def test_bom_ranges_and_not_fitted():
    rows = tab.read_rows("bom.csv", "Comment,Designator,Footprint,MPN\n10K,\"R1-R3, R7\",R0603,ABC\nDNP,R9,R0603,ABC\n,,,\n1uF,C1 C2,C0603,XYZ\n".encode())
    got = tab.read_bom(rows)
    assert [(b.refs, b.code, b.skip) for b in got] == [(["R1", "R2", "R3", "R7"], "ABC", False), (["R9"], "ABC", True), (["C1", "C2"], "XYZ", False)]
    spots, notes = mt.join_bom([tab.Spot("R1", 0, 0), tab.Spot("R9", 1, 1), tab.Spot("Q5", 2, 2)], got)
    assert [s.ref for s in spots] == ["R1", "Q5"]                       # R9 không gắn thì bỏ
    assert any("R2, R3, R7, C1, C2" in t for _, t in notes) and any("Q5" in t for _, t in notes)


def test_old_excel_is_explained():
    with pytest.raises(ValueError, match="xlsx"):
        tab.read_rows("bom.xls", b"\xd0\xcf\x11\xe0" + b"\0" * 600)


# ------------------------------------------------------------------ kho kích thước
def comp(ref="R1", code="", package="", value=""):
    return mt.Comp(ref, "B", 0, 0, 0, code, package, value)


def test_store_remembers_code_then_package():
    st.save([st.Size("RC0603-10K", high=0.55), st.Size("C0805", 2.0, 1.25, 0.85)])
    kho = st.load()
    assert st.find(kho, comp(code="rc0603-10k"))[0].high == 0.55 and st.find(kho, comp(code="RC0603-10K"))[1] == st.BY_CODE
    s, by = st.find(kho, comp(code="CL21A106", package="Lib:C0805"))
    assert (s.high, by) == (0.85, st.BY_PACKAGE)                        # mã lạ, chỉ khớp vỏ: dùng được nhưng phải nhắc
    st.save([st.Size("CL21A106", high=1.45)], exact=True)
    s, by = st.find(st.load(), comp(code="CL21A106", package="C0805"))
    assert (s.high, s.long, by) == (1.45, 2.0, st.BY_CODE)              # cao theo đúng mã, dài × rộng lấy của vỏ


@pytest.mark.parametrize("name,size", [
    ("CAPC2012X135N", (2.0, 1.2, 1.35)), ("RESC1005X40N", (1.0, 0.5, 0.4)), ("SOIC127P600X175-8N", (None, None, 1.75)),
    ("QFP50P900X900X160-48N", (None, None, 1.6)), ("Lib:SOT95P237X112-3N", (None, None, 1.12)), ("C0805", None), ("PinHeader_1x04_P2.54mm", None),
    ("SOT-23-5", None), ("TSSOP-20_4.4x6.5mm_P0.65mm", None), ("QFN-32", None), ("TO-252-2", None)])
def test_height_written_in_ipc_package_names(name, size):
    s = st.from_name(name)
    assert (s and (s.long, s.wide, s.high)) == size
    if size:
        assert st.find({}, comp(code="X", package=name))[1] == st.BY_NAME   # vẫn phải nhắc người dùng kiểm


def test_store_never_keys_on_designator_or_value():
    """U1, 100nF ở đơn khác là con khác: không được nhớ lâu dài."""
    assert not st.lasting(comp("U1")) and not st.lasting(comp("C1", value="100nF")) and st.lasting(comp(package="C0805"))


def test_store_keeps_or_clears_numbers():
    st.save([st.Size("A", 1, 2, 3)])
    st.save([st.Size("a", high=4)])
    assert (st.load()["a"].long, st.load()["a"].high) == (1, 4)
    st.save([st.Size("A", 1, 2, None)], exact=True)
    assert st.load()["a"].high is None
    st.save([st.Size("A")], exact=True)
    assert st.load() == {}


def test_store_imports_excel(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    for row in (["Kho linh kiện"], ["Mã linh kiện", "Dài (mm)", "Rộng (mm)", "Cao max (mm)"], ["SWPA5040", 5, 5, "4,8"], ["LM358DR", 6.2, 4.9, 1.75], ["trống", None, None, None]):
        wb.active.append(row)
    wb.save(tmp_path / "kho.xlsx")
    assert st.import_file(str(tmp_path / "kho.xlsx")) == 2
    s = st.load()["swpa5040"]
    assert (s.long, s.wide, s.high) == (5, 5, 4.8)
    (tmp_path / "sai.csv").write_text("a,b\n1,2\n")
    with pytest.raises(ValueError, match="cột mã"):
        st.import_file(str(tmp_path / "sai.csv"))


def test_store_beats_odb_and_says_so(tmp_path):
    job = PcbJob([ps.write_odb(tmp_path / "don", "tgz")])
    job.read()
    b, _ = st.apply(job.board, {st.norm("SWPA5040"): st.Size("SWPA5040", high=5.6)})
    assert {c.height for c in b.comps if c.ref == "L1"} == {5.6} and {c.height for c in job.board.comps if c.ref == "L1"} == {4.8}
    assert any("khác ODB++" in t and "L1 (4.80 / 5.60)" in t for _, t in b.notes)
    rows = {r.key: r for r in st.rows(b, {}, "B")}
    assert rows["SWPA5040"].count == 4 and rows["SWPA5040"].source == st.BY_CODE and rows["CL21A106"].source == st.BY_ODB
