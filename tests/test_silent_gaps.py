"""Những chỗ phần mềm từng bỏ qua mà không báo: khối 3D hở không kiểm được chạm nhau, cạnh vát không dựng được."""
from PySide6 import QtWidgets
from test_row_order import app, draw, read  # noqa: F401


def test_open_mesh_is_reported_instead_of_silently_skipped(tmp_path):
    from jig2d3d.core.assembly import restack
    asm = read(draw(tmp_path / "a.dxf", ("KTD000001-02_Base", "KTD000001-03_Z5", "lktc_KEP_Z5", "lktc_KEPB_Z5")))
    assert not any("Không kiểm được" in i.message for i in asm.issues)
    for p in asm.parts[2:]:
        p.x0, p.y0, p.plate, p.tris = asm.parts[0].x0, asm.parts[0].y0, asm.parts[0].plate, p.tris[:-1]
    restack(asm)
    got = [i for i in asm.issues if "Không kiểm được" in i.message]
    assert len(got) == 1 and got[0].level == "warning" and "2 linh kiện" in got[0].message
    assert "KEP_Z5, KEPB_Z5" in got[0].message


def test_batch_export_tells_which_step_misses_chamfers(app, tmp_path, monkeypatch):  # noqa: F811
    """Xuất từng bản vẽ có báo 'Không vát được…', xuất hàng loạt / lắp ghép trước đây im lặng."""
    from jig2d3d.core import step
    from jig2d3d.core.batch import asm_part_files
    from jig2d3d.ui.batch_dialog import ExportJob
    from jig2d3d.ui.main_window import MainWindow
    monkeypatch.setattr(step, "_chamfer_specs", lambda model: [None])
    monkeypatch.setattr(step, "_apply_chamfers", lambda o, m, shape, *a, **k: (shape, 0, 7))

    def broken(model):
        raise RuntimeError("không dựng được khối lưới")
    monkeypatch.setattr(step, "Reference", broken)                      # không soi được với hình 3D thì vẫn phải báo
    asm = read(draw(tmp_path / "a.dxf", ("KTD000001-02_Base", "KTD000001-03_Z5")))
    files = [(p, str(tmp_path / (n + ".step")), n) for p, n in asm_part_files(asm.parts)]
    job = ExportJob(files[:1], "exact", asm, str(tmp_path / "bo.step"))     # chỉ 1 file riêng, tấm kia dựng lúc lắp ráp
    job.run()
    assert not job.fail and [n for n, _ in job.missed()] == ["KTD000001-02", asm.parts[1].name]
    said = []
    for k in ("information", "warning"):
        monkeypatch.setattr(QtWidgets.QMessageBox, k, staticmethod(lambda *a, k=k: said.append((k, a[2]))))
    w = MainWindow()
    w._export_step_files(None, files, "exact", asm, str(tmp_path / "bo.step"), str(tmp_path))
    w.close()
    assert said[0][0] == "warning" and "KTD000001-02: Không vát được 7 nhóm cạnh" in said[0][1]
