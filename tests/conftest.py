"""Cô lập cấu hình người dùng: không test nào được đọc/ghi `~/.jig2d3d/vat_lieu.json` thật."""
import pytest

from jig2d3d.core import materials as mt


@pytest.fixture(autouse=True)
def _isolated_materials(tmp_path_factory):
    mt.set_materials_path(str(tmp_path_factory.mktemp("vatlieu") / "vat_lieu.json"))
    try:
        yield
    finally:
        mt.set_materials_path(None)
