"""Cập nhật bản vẽ nhiều lần không được giữ lại cửa sổ xem trước cũ (mỗi cái giữ cả bản vẽ + lưới 3D + khung VTK)."""
import gc

from helpers_do_ben import app, dung_bo  # noqa: F401


def _so_model():
    gc.collect()
    return sum(type(o).__name__ == "JigModel" for o in gc.get_objects())


def test_cap_nhat_ban_ve_khong_ro_bo_nho(app, tmp_path, monkeypatch):
    from jig2d3d.ui import batch_dialog as bd
    from jig2d3d.ui.main_window import MainWindow
    alive, before = [], _so_model()                      # test khác có thể còn giữ model của nó
    w = MainWindow()
    monkeypatch.setattr(w, "_ask", lambda *a: True)

    def fake_exec(self):
        alive.append(sum(isinstance(c, bd.BatchDialog) for c in w.children()))
        r = self.RELOAD if len(alive) < 5 else 0
        self.done(r)
        return r
    monkeypatch.setattr(bd.BatchDialog, "exec", fake_exec)
    w.open_file(dung_bo(tmp_path / "bo.dxf", 3))
    assert alive == [1] * 5                              # trước đây 1, 2, 3, 4, 5
    assert not [c for c in w.children() if isinstance(c, bd.BatchDialog)]
    assert _so_model() <= before
    w.close()
