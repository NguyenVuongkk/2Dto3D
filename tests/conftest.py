"""Cô lập cấu hình người dùng: không test nào được đọc/ghi `~/.jig2d3d/vat_lieu.json` thật."""
import os

import pytest

from jig2d3d.core import alias_memory, extra_store
from jig2d3d.core import cost
from jig2d3d.core import materials as mt
from jig2d3d.core import step_cache


@pytest.fixture(autouse=True)
def _isolated_materials(tmp_path_factory):
    mt.set_materials_path(str(tmp_path_factory.mktemp("vatlieu") / "vat_lieu.json"))
    try:
        yield
    finally:
        mt.set_materials_path(None)


@pytest.fixture(autouse=True)
def _isolated_naming(tmp_path_factory):
    from jig2d3d.core import naming_config
    naming_config.set_config_path(str(tmp_path_factory.mktemp("quytac") / "quy_tac_ten.json"))
    try:
        yield
    finally:
        naming_config.set_config_path(None)


@pytest.fixture(autouse=True)
def _isolated_alias_memory(tmp_path_factory):
    alias_memory.set_memory_path(str(tmp_path_factory.mktemp("tenphu") / "ten_phu.json"))
    try:
        yield
    finally:
        alias_memory.set_memory_path(None)


@pytest.fixture(autouse=True)
def _isolated_extra_store(tmp_path_factory):
    extra_store.set_store_path(str(tmp_path_factory.mktemp("khophu") / "kho.json"))
    try:
        yield
    finally:
        extra_store.set_store_path(None)


@pytest.fixture(autouse=True)
def _isolated_cost(tmp_path_factory):
    """Đơn giá / kho giá (core/cost.py) không chạm `~/.jig2d3d/chi_phi.json`, `kho_gia.json` thật."""
    cost.set_config_dir(str(tmp_path_factory.mktemp("chiphi")))
    try:
        yield
    finally:
        cost.set_config_dir(None)


@pytest.fixture(autouse=True)
def _isolated_part_sizes(tmp_path_factory):
    """Kho kích thước linh kiện (core/pcb_store.py) không chạm `~/.jig2d3d/linh_kien_smt.db` thật."""
    from jig2d3d.core import pcb_store
    pcb_store.set_store_path(str(tmp_path_factory.mktemp("khosmt") / "linh_kien_smt.db"))
    try:
        yield
    finally:
        pcb_store.set_store_path(None)


@pytest.fixture(autouse=True)
def _isolated_draft_backup(tmp_path_factory):
    """Bản dự phòng của Thiết kế 2D không chạm `~/.jig2d3d/du_phong/` thật."""
    try:
        from jig2d3d.ui.draft import autosave
    except ImportError:                     # máy không có PySide6
        yield
        return
    autosave.set_folder(str(tmp_path_factory.mktemp("duphong")))
    try:
        yield
    finally:
        autosave.set_folder(None)


@pytest.fixture(autouse=True)
def _isolated_step_cache(tmp_path_factory):
    step_cache.set_cache_dir(str(tmp_path_factory.mktemp("stepcache")))
    try:
        yield
    finally:
        step_cache.set_cache_dir(None)


@pytest.fixture(autouse=True)
def _no_hidden_autocad(monkeypatch):
    """Mở cửa sổ Thiết kế 3D trong test không được khởi động AutoCAD chạy ngầm."""
    from jig2d3d.core import cad_paste
    monkeypatch.setattr(cad_paste, "warm", lambda: None)


@pytest.fixture(autouse=True)
def _no_3d_render_on_ci(monkeypatch):
    """Máy build của GitHub không có card đồ hoạ: dựng ảnh 3D làm sập cả pytest (access violation).
    Ở đó thay bằng ảnh giả; phần còn lại (dàn trang PDF, hộp thoại) vẫn được kiểm."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    import numpy as np
    import pyvista as pv

    def blank(self, *args, **kwargs):
        w, h = self.window_size
        img = np.zeros((h, w, 3), np.uint8)
        img[h // 4:-h // 4, w // 4:-w // 4, 0] = 1            # 1 khối giữa ảnh (mã linh kiện đầu) để còn cắt được hình
        return img

    monkeypatch.setattr(pv.Plotter, "screenshot", blank)


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path_factory, monkeypatch):
    """Cài đặt giao diện (Registry) của máy không bị test đụng tới."""
    try:
        from PySide6 import QtCore
    except ImportError:
        return
    real, ini = QtCore.QSettings, str(tmp_path_factory.mktemp("caidat") / "s.ini")

    class Settings(real):
        def __init__(self, *_):
            super().__init__(ini, real.IniFormat)
    monkeypatch.setattr(QtCore, "QSettings", Settings)
