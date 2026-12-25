"""Chồng bộ lắp ghép này lên bộ kia (bản vẽ có nhiều khung 'lapghep'), không phải sửa DXF.

Quy tắc:
- Bộ DƯỚI đứng yên (có thể là 1 bộ đã chồng sẵn, để chồng tiếp tầng 3, 4…); bộ TRÊN là 1 bộ vẽ trong DXF.
- Mặt bằng: tâm tấm BASE bộ trên trùng tâm tấm BASE của tầng ngay dưới (hoặc trùng góc trái-dưới), xoay bộ trên
  0/90/180/270° rồi mới căn, sau đó dời thêm dx, dy.
- Chiều cao: bộ trên thả thẳng xuống tới khi chạm bộ dưới lần đầu (`contact_z`), rồi cộng dz (âm = lún xuống).
  Chỉ xét mặt nằm ngang, nên chốt chui qua lỗ thì không bị kê lên; mặt cong / dốc cấn nhau do bước kiểm chạm báo đỏ.
- Trong mỗi bộ, chiều cao linh kiện vẫn đo theo tấm BASE của chính nó (`Assembly.tier_z`, `AsmPart.tier`).

Công thức chồng lưu ở '<tên DXF>.chongbo.json', mở lại bản vẽ là tự dựng. Bộ chồng tên '<dưới>+<trên>' và có file thông
số riêng như mọi bộ; chưa sửa gì trên nó thì vật liệu, màu, tên… lấy theo 2 bộ gốc (`inherit`).
"""
from __future__ import annotations

import copy
import dataclasses
import json
import os
from dataclasses import dataclass

import numpy as np
from shapely import affinity

from . import safe_file
from .assembly import Assembly, alias_memory, build_assembly, load_positions, positions_path, restack
from .model import Issue

EXT = ".chongbo.json"
ALIGNS = ("center", "corner")
SHRINK = 0.05         # mm – co mép mặt ngang: chốt vừa khít lỗ, 2 vách kề nhau không tính là chạm
MIN_CONTACT = 0.1     # mm² – phần mặt chạm nhau tối thiểu
_KEPT = ("material", "color", "alias", "sheet", "side")      # thông số người dùng đặt, bộ chồng lấy theo bộ gốc


@dataclass
class StackSpec:
    lower: str
    upper: str
    align: str = "center"
    rot: int = 0
    dx: float = 0.0
    dy: float = 0.0
    dz: float = 0.0

    @property
    def name(self) -> str:
        return f"{self.lower}+{self.upper}"


# ------------------------------------------------------------------------------ lưu / đọc
def stacks_path(dxf: str) -> str:
    return os.path.splitext(dxf)[0] + EXT


def load_stacks(dxf: str) -> list[StackSpec]:
    path = stacks_path(dxf)
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)["bo"]
        out = []
        for r in rows:
            s = StackSpec(str(r["lower"]), str(r["upper"]), str(r.get("align", "center")), int(r.get("rot", 0)) % 360,
                          *(float(r.get(k, 0.0)) for k in ("dx", "dy", "dz")))
            if s.align not in ALIGNS or s.rot % 90 or not np.isfinite([s.dx, s.dy, s.dz]).all():
                raise ValueError(path)
            out.append(s)
    except OSError as e:                              # đang bị giữ: nhớ lại để không ghi đè mất các bộ đã chồng
        safe_file.read_failed(path, e)
        return []
    except (ValueError, KeyError, TypeError, AttributeError):
        safe_file.keep_broken(path)
        return []
    safe_file.read_ok(path)
    return out


def save_stacks(dxf: str, specs: list[StackSpec]):
    path = stacks_path(dxf)
    if specs:
        safe_file.write_json(path, {"phien_ban": 1, "bo": [dataclasses.asdict(s) for s in specs]})
    elif os.path.exists(path):
        os.remove(path)


def put_stack(specs: list[StackSpec], new: StackSpec) -> list[StackSpec]:
    """Thêm, hoặc thay công thức cũ của cùng cặp bộ (giữ chỗ: bộ chồng dựa trên nó phải đứng sau)."""
    if any(s.name == new.name for s in specs):
        return [new if s.name == new.name else s for s in specs]
    return [*specs, new]


def drop_stack(specs: list[StackSpec], name: str) -> list[StackSpec]:
    """Bỏ 1 bộ chồng và mọi bộ chồng tiếp lên nó."""
    gone, out = {name}, []
    for s in specs:
        if s.name in gone or s.lower in gone:
            gone.add(s.name)
        else:
            out.append(s)
    return out


# ------------------------------------------------------------------------------ hình học
def _levels(p, up: bool, cache: dict) -> list[tuple]:
    """[(z, vùng mặt ngang, hộp bao)] các mặt hướng lên (up) / hướng xuống của linh kiện, toạ độ riêng của lưới."""
    from manifold3d import CrossSection
    key = (id(p.verts), up)
    if key in cache:
        return cache[key]
    v = np.asarray(p.verts, float)
    t = v[np.asarray(p.tris, dtype=np.int64)]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    size = np.linalg.norm(n, axis=1)
    flat = (size > 1e-9) & ((n[:, 2] if up else -n[:, 2]) > 0.999 * size)
    groups: dict[float, list] = {}
    for tri in t[flat]:
        groups.setdefault(round(float(tri[:, 2].mean()), 3), []).append(tri[:, :2] if up else tri[::-1, :2])
    out = []
    for z, polys in groups.items():
        region = CrossSection(polys).offset(-SHRINK)
        if region.area() > MIN_CONTACT:
            out.append((z, region, region.bounds()))
    cache[key] = out
    return out


def contact_z(lower: list, upper: list) -> tuple[float, object, object] | None:
    """(độ dời Z để `upper` vừa chạm `lower` khi thả thẳng từ trên xuống, linh kiện dưới, linh kiện trên);
    None nếu 2 bên không che lên nhau chỗ nào."""
    cache: dict = {}
    best = None
    tops = [(a, a.x0, a.y0, a.z0, _levels(a, True, cache)) for a in lower]
    for b in upper:
        for z, region, box in _levels(b, False, cache):
            bx = (box[0] + b.x0, box[1] + b.y0, box[2] + b.x0, box[3] + b.y0)
            moved = None
            for a, ax, ay, az, levels in tops:
                for za, ra, ba in levels:
                    shift = za + az - z - b.z0
                    if best is not None and shift <= best[0] + 1e-6:
                        continue
                    if (min(bx[2], ba[2] + ax) <= max(bx[0], ba[0] + ax)
                            or min(bx[3], ba[3] + ay) <= max(bx[1], ba[1] + ay)):
                        continue
                    if moved is None:
                        moved = region.translate((b.x0, b.y0))
                    if (moved ^ ra.translate((ax, ay))).area() > MIN_CONTACT:
                        best = (shift, a, b)
    return best


def _base_of(asm: Assembly, tier: int):
    return next((p for p in asm.parts if p.tier == tier and p.bn.pos == "BASE"), None)


def _rotated(base, sets, spec: StackSpec, upper: Assembly) -> Assembly:
    """Dựng lại bộ trên với mọi block xoay `rot` độ; vị trí Z và lỗi lúc đọc lấy theo bản chưa xoay."""
    from ezdxf.math import Matrix44

    from .asm_sets import use_set
    k = next(i for i, s in enumerate(sets) if s.name == spec.upper)
    m = copy.copy(use_set(base, sets, k))
    turn = Matrix44.z_rotate(np.radians(spec.rot))
    inserts = []
    for ins in m.asm_inserts:
        c = ins.copy()
        c.dxf.handle = ins.dxf.handle                 # linh kiện vẫn nhận ra block gốc
        inserts.append(c.transform(turn))
    m.asm_inserts, m.view_inserts = inserts, []       # hình chiếu đứng vẽ theo hướng cũ, đã đọc ở bản chưa xoay
    out = build_assembly(m)
    if [p.block for p in out.parts] != [p.block for p in upper.parts]:
        raise ValueError("Không xoay được bộ trên.")
    for p, q in zip(out.parts, upper.parts):
        p.bn, p.named, p.view_z = q.bn, q.named, q.view_z
    restack(out)
    return out


def build_stack(base, sets, spec: StackSpec, lower: Assembly, upper: Assembly) -> Assembly:
    """Bộ mới gồm mọi linh kiện của 2 bộ (chép riêng, 2 bộ gốc không đổi), bộ `upper` nằm trên bộ `lower`."""
    top = len(lower.tier_z) - 1
    under, over = _base_of(lower, top), _base_of(upper, 0)
    for asm, b in ((lower, under), (upper, over)):
        if b is None:
            raise ValueError(f"Bộ '{asm.tag}' thiếu tấm BASE nên không chồng được.")
    turned = _rotated(base, sets, spec, upper) if spec.rot else upper
    over = _base_of(turned, 0)
    a, b = under.plate.bounds, over.plate.bounds
    if spec.align == "corner":
        dx, dy = a[0] - b[0], a[1] - b[1]
    else:
        dx, dy = (a[0] + a[2] - b[0] - b[2]) / 2, (a[1] + a[3] - b[1] - b[3]) / 2
    dx, dy = dx + spec.dx, dy + spec.dy

    lows = [dataclasses.replace(p) for p in lower.parts]
    ups = [dataclasses.replace(p, x0=p.x0 + dx, y0=p.y0 + dy, plate=affinity.translate(p.plate, dx, dy), tier=top + 1)
           for p in turned.parts]
    hit = contact_z(lows, ups)
    z = (hit[0] if hit else max(p.z1 for p in lows)) + spec.dz

    asm = Assembly(parts=lows + ups, source=lower.source, tag=spec.name, tier_z=[*lower.tier_z, z], spec=spec,
                   members=(*(lower.members or (lower.tag,)), upper.tag),
                   unread=lower.unread or upper.unread,
                   qr=" | ".join(dict.fromkeys(q for q in (lower.qr, upper.qr) if q)))
    seen = set()
    for i in [*lower.read_issues, *upper.read_issues]:
        if (i.level, i.message) not in seen:
            seen.add((i.level, i.message))
            asm.read_issues.append(i)
    if hit:
        asm.read_issues.append(Issue("info", f"Bộ '{spec.upper}' chồng lên '{spec.lower}': đáy tấm BASE bộ trên ở "
                                             f"Z = {z:.2f} mm, '{hit[2].block}' tựa lên '{hit[1].block}'."))
    else:
        asm.read_issues.append(Issue("warning", f"Bộ '{spec.upper}' không nằm trên phần nào của '{spec.lower}': "
                                                "kiểm tra lại cách căn và số dời X, Y."))
    inherit(asm, lower, upper)
    if os.path.exists(positions_path(asm)):
        for p in asm.parts:                           # file riêng của bộ chồng ghi đủ các chỗ khác mặc định
            p.material, p.color, p.alias, p.sheet, p.side = p.mat_default, "", "", False, ""
        load_positions(asm)
        alias_memory.recall(asm)
    restack(asm)
    return asm


def has_own_settings(asm: Assembly) -> bool:
    return bool(asm.source) and os.path.exists(positions_path(asm))


def inherit(asm: Assembly, lower: Assembly, upper: Assembly):
    """Lấy lại thông số của 2 bộ gốc (có thể vừa sửa). Bộ chồng đã có file riêng thì giữ của nó."""
    if has_own_settings(asm):
        return
    from .assembly import _assign_layers
    before = [p.side for p in asm.parts]
    for p, q in zip(asm.parts, [*lower.parts, *upper.parts]):
        for k in _KEPT:
            setattr(p, k, getattr(q, k))
    asm.sets, asm.ordered, asm.delivery = lower.sets, lower.ordered, lower.delivery
    asm.extra = [copy.copy(r) for r in [*lower.extra, *upper.extra]]
    if before != [p.side for p in asm.parts]:
        _assign_layers(asm)
