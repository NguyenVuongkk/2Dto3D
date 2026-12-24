"""Danh sách vật liệu (tên, khối lượng riêng, màu 3D) – MỘT nguồn duy nhất cho toàn phần mềm (GD19).

Người dùng thêm / sửa / xoá vật liệu trong Cài đặt → Vật liệu; lưu ở `~/.jig2d3d/vat_lieu.json`.
File thiếu hoặc hỏng thì dùng danh sách mặc định (không crash).

`DENSITY_MAP` và `COLOR_MAP` là hai dict DÙNG CHUNG (thứ tự = thứ tự hiển thị) và được cập nhật TẠI CHỖ khi nạp lại,
nên `solid.PART_DENSITY`, `view3d.DENSITY`, `view3d.MATERIALS` trỏ vào cùng đối tượng vẫn thấy dữ liệu mới.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
from dataclasses import dataclass, field

from ..i18n import get_lang, tr
from . import safe_file

LOG = logging.getLogger("jig2d3d")
CONFIG_VERSION = 2                 # 2: thêm vật liệu "Nhựa" (file cũ hơn được tự bổ sung khi nạp)
FALLBACK_DENSITY = 2.70            # vật liệu không còn trong danh sách -> tính tạm như nhôm
FALLBACK_COLOR = "#c3c8cf"
PLASTIC = "Nhựa"                   # vật liệu mặc định của linh kiện tiêu chuẩn (trừ ốc / lò xo / đai ốc: SUS304)
MAX_DENSITY = 25.0                 # g/cm³ (vàng 19.3, vonfram 19.3, osmi 22.6) – trên mức này coi là gõ nhầm
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


@dataclass
class Material:
    name: str
    density: float          # g/cm³
    color: str = FALLBACK_COLOR   # #RRGGBB
    note: str = ""
    zh: str = ""            # tên hiển thị khi giao diện tiếng Trung; rỗng = dịch sẵn / giữ tên gốc
    finish: str = ""        # phương pháp xử lý bề mặt đi kèm vật liệu (vd 'Anod đen'); rỗng = không ghi


@dataclass
class MaterialConfig:
    materials: list[Material] = field(default_factory=list)
    default: str = "Nhôm"

    def to_dict(self) -> dict:
        return {
            "version": CONFIG_VERSION,
            "default": self.default,
            "materials": [{"name": m.name, "density": m.density, "color": m.color, "note": m.note,
                           "zh": m.zh, "finish": m.finish}
                          for m in self.materials],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "MaterialConfig":
        if not isinstance(data, dict) or not isinstance(data.get("materials"), list):
            raise ValueError("thiếu danh sách 'materials'")
        mats = []
        for d in data["materials"]:
            mats.append(Material(str(d["name"]).strip(), float(d["density"]),
                                 str(d.get("color", FALLBACK_COLOR)).strip(), str(d.get("note", "")),
                                 str(d.get("zh", "")).strip(), str(d.get("finish", "")).strip()))
        default = str(data.get("default", mats[0].name if mats else ""))
        return cls(mats, default)


def default_config() -> MaterialConfig:
    """Danh sách mặc định (đúng các vật liệu và số liệu cũ trước khi cho tuỳ chỉnh)."""
    rows = [
        ("Nhôm", 2.70, "#c3c8cf"),
        ("Nhôm anode cafe", 2.70, "#6b4a32"),
        ("Nhôm anode đen", 2.70, "#3a3d42"),
        ("Durostone (xanh)", 1.90, "#2f4a66"),
        ("Durostone (đen)", 1.90, "#2b2b2b"),
        ("Durostone", 1.90, "#3d5a73"),
        ("FR4", 1.85, "#c9b45a"),
        ("Bakelite", 1.40, "#b5652b"),
        ("Thép", 7.85, "#8f969e"),
        ("SUS304", 7.93, "#a9b0b8"),
        (PLASTIC, 1.20, "#e4dfcf"),
    ]
    return MaterialConfig([Material(n, d, c) for n, d, c in rows], "Nhôm")


def validate_config(cfg: MaterialConfig) -> list[tuple[int, str]]:
    """Danh sách lỗi `(số dòng hoặc -1, thông báo)`; rỗng là hợp lệ."""
    errs: list[tuple[int, str]] = []
    if not cfg.materials:
        return [(-1, tr("Phải có ít nhất 1 vật liệu."))]
    seen: dict[str, int] = {}
    for i, m in enumerate(cfg.materials):
        row = i + 1
        name = m.name.strip()
        if not name:
            errs.append((i, tr("Dòng {r}: tên vật liệu đang để trống.", r=row)))
        else:
            key = name.casefold()
            if key in seen:
                errs.append((i, tr("Dòng {r}: tên '{n}' trùng với dòng {o}.", r=row, n=name, o=seen[key] + 1)))
            else:
                seen[key] = i
        if not (0 < m.density <= MAX_DENSITY):
            errs.append((i, tr("Dòng {r}: khối lượng riêng phải lớn hơn 0 và không quá {m} g/cm³.",
                               r=row, m=f"{MAX_DENSITY:g}")))
        if not _COLOR_RE.match(m.color):
            errs.append((i, tr("Dòng {r}: màu phải có dạng #RRGGBB.", r=row)))
    if cfg.default.strip().casefold() not in seen:
        errs.append((-1, tr("Vật liệu mặc định '{n}' không có trong danh sách.", n=cfg.default)))
    return errs


# ---------------------------------------------------------------- bộ nhớ đệm dùng chung
DENSITY_MAP: dict[str, float] = {}
COLOR_MAP: dict[str, str] = {}
ZH_MAP: dict[str, str] = {}
FINISH_MAP: dict[str, str] = {}
_default_name = "Nhôm"
_config: MaterialConfig | None = None
_custom_path: str | None = None
_last_warning = ""


def config_path() -> str:
    if _custom_path is not None:
        return _custom_path
    return os.path.join(os.path.expanduser("~"), ".jig2d3d", "vat_lieu.json")


def set_materials_path(path: str | None) -> None:
    """Đổi đường dẫn file (dùng cho kiểm thử để không chạm `~/.jig2d3d` thật) rồi nạp lại."""
    global _custom_path
    _custom_path = str(path) if path is not None else None
    reload()


def load_from_file(path: str, *, warn_if_missing: bool = True) -> tuple[MaterialConfig, str]:
    """Đọc cấu hình; file thiếu/hỏng -> `(mặc định, cảnh báo)`."""
    if not os.path.isfile(path):
        if warn_if_missing:
            return default_config(), tr("Không tìm thấy file vật liệu '{fn}', dùng danh sách mặc định.", fn=path)
        return default_config(), ""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        cfg = MaterialConfig.from_dict(data)
        if int(data.get("version", 1)) < CONFIG_VERSION and not any(
                m.name.casefold() == PLASTIC.casefold() for m in cfg.materials):
            cfg.materials.append(Material(PLASTIC, 1.20, "#e4dfcf"))       # file cũ: bổ sung 1 lần
        errs = validate_config(cfg)
        if errs:
            raise ValueError(errs[0][1])
        safe_file.read_ok(path)
        return cfg, ""
    except (OSError, ValueError, TypeError, KeyError) as exc:
        msg = tr("File vật liệu '{fn}' bị hỏng ({err}), đã dùng lại danh sách mặc định.", fn=path, err=exc)
        LOG.warning("%s", msg)
        if path == config_path():            # file người dùng chọn để nhập thì đừng đụng tới
            safe_file.read_failed(path, exc)
        return default_config(), msg


def export_to_file(cfg: MaterialConfig, path: str) -> None:
    errs = validate_config(cfg)
    if errs:
        raise ValueError("\n".join(m for _, m in errs))
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    safe_file.write_json(path, cfg.to_dict(), indent=2)


def save_config(cfg: MaterialConfig) -> None:
    """Lưu vào file của người dùng và áp dụng ngay."""
    export_to_file(cfg, config_path())
    reload()


def _apply(cfg: MaterialConfig):
    global _config, _default_name
    _config = copy.deepcopy(cfg)
    DENSITY_MAP.clear()
    COLOR_MAP.clear()
    ZH_MAP.clear()
    FINISH_MAP.clear()
    for m in cfg.materials:
        if m.finish.strip():
            FINISH_MAP[m.name.strip()] = m.finish.strip()
        DENSITY_MAP[m.name.strip()] = float(m.density)
        COLOR_MAP[m.name.strip()] = m.color
        if m.zh.strip():
            ZH_MAP[m.name.strip()] = m.zh.strip()
    by_cf = {n.casefold(): n for n in DENSITY_MAP}
    _default_name = by_cf.get(cfg.default.strip().casefold(), next(iter(DENSITY_MAP)))


def reload() -> MaterialConfig:
    global _last_warning
    cfg, warn = load_from_file(config_path(), warn_if_missing=False)
    _last_warning = warn
    _apply(cfg)
    return get_config()


def get_config() -> MaterialConfig:
    """Bản sao danh sách đang áp dụng (an toàn để chỉnh trên giao diện)."""
    if _config is None:
        reload()
    return copy.deepcopy(_config)


def get_load_warning() -> str:
    if _config is None:
        reload()
    return _last_warning


def default_name() -> str:
    """Vật liệu mặc định hiện hành (luôn có trong danh sách)."""
    if _config is None:
        reload()
    return _default_name


def material_label(name: str) -> str:
    """Tên vật liệu để hiển thị theo ngôn ngữ giao diện (dữ liệu lưu vẫn là tên gốc)."""
    return (get_lang() == "zh" and ZH_MAP.get(name)) or tr(name)


def finish_of(name: str) -> str:
    """Phương pháp xử lý bề mặt gắn với vật liệu (rỗng nếu không có)."""
    return FINISH_MAP.get(name, "")


def material_finish_label(name: str) -> str:
    """'vật liệu / xử lý bề mặt' – dùng cho bảng BOM và khung bản vẽ; không có xử lý bề mặt thì chỉ tên vật liệu."""
    if not name:
        return ""
    f = finish_of(name)
    return f"{material_label(name)} / {f}" if f else material_label(name)


def density_of(name: str) -> float:
    """Tên rỗng = người dùng để trống vật liệu -> không tính khối lượng."""
    if not name:
        return 0.0
    return DENSITY_MAP.get(name, FALLBACK_DENSITY)


def color_of(name: str) -> str:
    return COLOR_MAP.get(name, FALLBACK_COLOR)


reload()
