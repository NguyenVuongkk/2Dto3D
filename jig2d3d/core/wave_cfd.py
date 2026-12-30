"""Mô phỏng CFD 1 cửa hàn bằng OpenFOAM (`interFoam`: thiếc + không khí, 3D).

Hệ toạ độ gắn với jig: jig đứng yên, sóng thiếc quét ngược hướng chạy của jig. Lưới ô vuông; trục X của lưới là hướng
chạy, nên sóng tới từ phía X lớn. Sóng được đặt bằng áp suất ở đáy vùng tính (mức thiếc `level(x, t)`), có thêm sức cản
theo vận tốc để thiếc không dao động. PCB coi như phẳng, ép sát jig; "thoát khí" = các lỗ nhỏ rải đều qua PCB.
Chưa xét nhiệt, flux, thiếc đông đặc và lúc jig rời sóng.

Windows: OpenFOAM chạy trong WSL (cài bằng `cai_openfoam.bat`); Linux: gọi thẳng.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

import numpy as np

from .wave_geo import GRID, JIG_ANGLE, RHO, SIGMA, WaveJig, Window

DIRECTIONS = {"+X": 0, "+Y": 1, "-X": 2, "-Y": 3}          # số lần xoay 90° để hướng chạy thành +X
DISTRO = "Ubuntu-24.04"
MARGIN = 8.0                # mm quanh cửa hàn
COLUMN = 5.0                # mm – khe hở cuối vùng tính cho khí thoát
RAMP = 10.0                 # mm – chiều dài dốc đầu sóng
POOL = 5.0                  # mm – chiều sâu thiếc dưới jig
START = -2.5                # mm – mức thiếc trước khi sóng tới (phải >= 4 ô lưới, mỏng hơn thì lớp thiếc chảy hết)
CELL_SIZES = (0.5, 0.625, 0.8, 1.0)
COST = 5e-6                 # giây máy cho 1 ô × 1 bước (đo 3.2–5.6e-6 trên i5-12600KF qua WSL, 6 nhân)
TARGET = 60                 # giây – thời gian chờ mong muốn
FOAM_DIR = "/usr/share/openfoam"


@dataclass
class Setup:
    level: float                    # mức sóng tính từ đáy jig, mm
    speed: float = 1.2              # m/phút
    direction: str = "+X"
    vent: bool = True               # PCB có lỗ thoát khí
    cores: int = 1
    cell: float | None = None       # cỡ ô lưới, None = tự chọn theo thời gian chờ


@dataclass
class Case:
    cell: float
    dz: float
    shape: tuple                    # nz, ny, nx
    fluid: np.ndarray               # ô có thiếc / khí
    window: np.ndarray              # (ny, nx) cột thuộc cửa hàn
    seat_k: int                     # lớp ô nằm ngay dưới PCB
    size: tuple                     # (dài x, rộng y) mm
    z0: float
    z1: float
    end: float
    dt: float
    pins: np.ndarray                # ô bị chân linh kiện chiếm
    under_jig: np.ndarray           # ô nằm dưới mặt PCB (chưa trừ jig)
    index: tuple                    # chỉ số đổi từ lưới CFD sang lưới của WaveJig
    rim: np.ndarray                 # (ny, nx) phần cửa hàn sát thành (`Window.rim`)

    @property
    def cells(self) -> int:
        return int(self.fluid.sum())

    def seconds(self, cores: int) -> float:
        return self.cells * self.end / self.dt * COST / max(cores, 1) ** 0.75


def _case(jig: WaveJig, win: Window, setup: Setup, cell: float) -> Case:
    turn = DIRECTIONS[setup.direction]
    ny, nx = jig.solid.shape
    jj, ii = np.indices((ny, nx))
    # xoay bản đồ cho hướng chạy thành +X (rot90 dương quay ngược chiều kim đồng hồ trên mảng [y, x])
    rot = lambda a: np.rot90(a, turn)                                              # noqa: E731
    allwin = np.zeros((ny, nx), bool)
    pin_low = np.full((ny, nx), np.inf)
    for w in jig.windows:
        allwin |= w.mask
        for p in w.pins:
            pin_low[p.mask] = p.tip
    seat = win.seat
    roof = np.where(allwin, seat, np.where(jig.solid, np.minimum(jig.bot, seat), 0.0))      # lỗ ốc coi như đã lắp ốc
    roof, mask, pin_low, jj, ii = map(rot, (roof, win.mask, pin_low, jj, ii))
    j, i = np.nonzero(mask)
    pad = int(MARGIN / GRID)
    # nới ra ngoài mép jig vẫn được: chỉ số bị chặn lại ở biên, phần đó coi như đáy jig phẳng
    lo_i, hi_i = i.min() - pad - int(COLUMN / GRID), i.max() + 1 + pad
    lo_j, hi_j = j.min() - pad, j.max() + 1 + pad
    n_seat = max(3, round(seat / cell))
    dz = seat / n_seat
    k_pool = int(np.ceil(POOL / dz))
    k_up = max(4, int(np.ceil((setup.level + 3 - seat) / dz)))
    gx, gy = int(np.ceil((hi_i - lo_i) * GRID / cell)), int(np.ceil((hi_j - lo_j) * GRID / cell))
    ci = np.clip((lo_i + (np.arange(gx) + 0.5) * cell / GRID).astype(int), 0, roof.shape[1] - 1)
    cj = np.clip((lo_j + (np.arange(gy) + 0.5) * cell / GRID).astype(int), 0, roof.shape[0] - 1)
    at = np.ix_(cj, ci)
    zc = (np.arange(k_pool + n_seat + k_up) + 0.5 - k_pool) * dz
    column = np.broadcast_to(np.arange(gx) * cell < COLUMN, (gy, gx))
    Z = zc[:, None, None]
    under = (Z < seat) | column[None]
    free = under & ((Z < roof[at][None]) | (Z < 0) | column[None])
    window = mask[at] & ~column
    low = pin_low[at].copy()
    for lab in {id(p): p for p in win.pins}.values():            # chân nhỏ hơn 1 ô lưới vẫn chiếm ít nhất 1 ô
        pj, pi = np.nonzero(rot(lab.mask))
        a = int(np.clip((pj.mean() - lo_j) * GRID / cell, 0, gy - 1))
        b = int(np.clip((pi.mean() - lo_i) * GRID / cell, 0, gx - 1))
        low[a, b] = min(low[a, b], lab.tip)
    pins = free & (Z > low[None]) & (Z < seat) & ~column[None]
    size = (gx * cell, gy * cell)
    speed = setup.speed * 1000 / 60
    end = (size[0] - MARGIN + RAMP) / speed + 0.4            # đầu sóng xuất phát ngay mép cửa hàn, khỏi chờ sóng tới
    return Case(cell, dz, free.shape, free & ~pins, window, k_pool + n_seat - 1, size, -k_pool * dz,
                (n_seat + k_up) * dz, end, 6.4e-4 * (min(cell, dz) / 0.625) ** 1.5, pins, under, (jj[at], ii[at]),
                rot(win.rim)[at] & window)


def plan(jig: WaveJig, win: Window, setup: Setup) -> Case:
    """Chọn lưới mịn nhất có thời gian ước tính không quá TARGET (hoặc đúng cỡ người dùng chọn)."""
    if setup.level <= win.seat - 3 or setup.speed <= 0:
        raise ValueError("Độ ngập hoặc tốc độ không hợp lệ.")
    if setup.cell:
        return _case(jig, win, setup, setup.cell)
    for cell in CELL_SIZES:
        c = _case(jig, win, setup, cell)
        if c.seconds(setup.cores) <= TARGET:
            break
    return c


# ------------------------------------------------------------------ ghi case OpenFOAM
def _put(folder, name, cls, body):
    path = os.path.join(folder, *name.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("FoamFile { version 2.0; format ascii; class %s; object %s; }\n%s\n" % (cls, name.split("/")[-1], body))


def _cell_set(folder, name, ids):
    _put(folder, f"constant/polyMesh/sets/{name}", "cellSet", f"{len(ids)}\n(\n" + "\n".join(map(str, ids)) + "\n)")


def vent_cells(case: Case) -> list:
    """Các cột ô có lỗ thoát khí qua PCB, cách nhau khoảng 3 mm trong cửa hàn."""
    ok = case.window & case.fluid[case.seat_k]
    step = max(2, round(3 / case.cell))
    at = [(j, i) for j, i in np.argwhere(ok) if j % step == 1 and i % step == 1]
    every = np.argwhere(ok)
    return at if len(at) >= 2 else [tuple(every[len(every) * k // 3]) for k in (1, 2)] if len(every) > 3 else []


def write_case(case: Case, setup: Setup, folder: str) -> None:
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    os.makedirs(folder)
    nz, ny, nx = case.shape
    lx, ly = case.size
    z0, z1 = case.z0, case.z1
    c = case.cell
    v = " ".join(f"({x:.6g} {y:.6g} {z:.6g})" for z in (z0, z1) for x, y in ((0, 0), (lx, 0), (lx, ly), (0, ly)))
    empty = " ".join(f"{n} {{ type wall; faces (); }}" for n in ("pcb", "jig", "pin"))
    _put(folder, "system/blockMeshDict", "dictionary", f"""scale 0.001;
vertices ({v});
blocks (hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading (1 1 1));
boundary (bottom {{ type patch; faces ((0 3 2 1)); }} top {{ type patch; faces ((4 5 6 7)); }}
sides {{ type wall; faces ((0 1 5 4) (3 7 6 2) (0 4 7 3) (1 2 6 5)); }} {empty});""")
    # bỏ dần ô đặc: phần trên PCB -> patch pcb, rồi jig, rồi chân; số thứ tự ô đổi sau mỗi lần
    keep1 = case.under_jig.ravel()
    keep2 = (case.fluid | case.pins).ravel()
    keep3 = case.fluid.ravel()
    _cell_set(folder, "k1", np.flatnonzero(keep1))
    order1 = np.cumsum(keep1) - 1
    order2 = np.cumsum(keep2) - 1
    vents = vent_cells(case) if setup.vent else []
    os.makedirs(os.path.join(folder, "sets"))
    for name, ids in (("k2", order1[keep2]), ("k3", order2[keep3])):
        _cell_set(folder, name, ids)
        os.replace(os.path.join(folder, "constant/polyMesh/sets", name), os.path.join(folder, "sets", name))
    os.replace(os.path.join(folder, "constant/polyMesh/sets/k1"), os.path.join(folder, "sets/k1"))
    shutil.rmtree(os.path.join(folder, "constant/polyMesh"))
    zs = (case.seat_k + 1) * case.dz + z0
    e = 0.1
    acts = "\n".join(
        f"{{ name v; type faceSet; action {'add' if n else 'new'}; source boxToFace; "
        f"box ({(i * c + e * c) * 1e-3:.7g} {(j * c + e * c) * 1e-3:.7g} {(zs - 0.05) * 1e-3:.7g}) "
        f"({((i + 1) * c - e * c) * 1e-3:.7g} {((j + 1) * c - e * c) * 1e-3:.7g} {(zs + 0.05) * 1e-3:.7g}); }}"
        for n, (j, i) in enumerate(vents))
    _put(folder, "system/topoSetDict", "dictionary", f"actions (\n{acts}\n);")
    _put(folder, "system/createPatchDict", "dictionary",
         "pointSync false; patches ({ name vent; patchInfo { type patch; } constructFrom set; set v; });")
    _put(folder, "system/controlDict", "dictionary", f"""application interFoam; startFrom startTime; startTime 0;
stopAt endTime; endTime {case.end:.4f}; deltaT 1e-5; writeControl adjustableRunTime; writeInterval {case.end / 12:.5f};
purgeWrite 0; writeFormat ascii; writePrecision 5; timeFormat general; timePrecision 6; runTimeModifiable no;
adjustTimeStep yes; maxCo 0.5; maxAlphaCo 0.5; maxDeltaT {case.dt:.3g};""")
    _put(folder, "system/fvSchemes", "dictionary", """ddtSchemes { default Euler; } gradSchemes { default Gauss linear; }
divSchemes { default none; div(rhoPhi,U) Gauss linearUpwind grad(U); div(phi,alpha) Gauss vanLeer;
div(phirb,alpha) Gauss linear; div(((rho*nuEff)*dev2(T(grad(U))))) Gauss linear; }
laplacianSchemes { default Gauss linear corrected; } interpolationSchemes { default linear; }
snGradSchemes { default corrected; }""")
    _put(folder, "system/fvSolution", "dictionary", """solvers {
"alpha.solder.*" { nAlphaCorr 2; nAlphaSubCycles 1; cAlpha 1; MULESCorr no; }
"pcorr.*" { solver PCG; preconditioner DIC; tolerance 1e-5; relTol 0; }
p_rgh { solver PCG; preconditioner DIC; tolerance 1e-6; relTol 0.02; }
p_rghFinal { solver PCG; preconditioner DIC; tolerance 1e-5; relTol 0; }
U { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-7; relTol 0; } }
PIMPLE { momentumPredictor no; nOuterCorrectors 1; nCorrectors 2; nNonOrthogonalCorrectors 0; }""")
    _put(folder, "system/decomposeParDict", "dictionary",
         f"numberOfSubdomains {setup.cores}; method simple; simpleCoeffs {{ n ({setup.cores} 1 1); delta 0.001; }}")
    _put(folder, "system/setFieldsDict", "dictionary", f"""defaultFieldValues (volScalarFieldValue alpha.solder 0);
regions (boxToCell {{ box (-1 -1 -1) (1 1 {START * 1e-3}); fieldValues (volScalarFieldValue alpha.solder 1); }});""")
    _put(folder, "constant/transportProperties", "dictionary", f"""phases (solder air);
solder {{ transportModel Newtonian; nu 2.7e-7; rho {RHO:g}; }}
air {{ transportModel Newtonian; nu 1e-4; rho 7.4; }} sigma {SIGMA:g};""")
    _put(folder, "constant/turbulenceProperties", "dictionary", "simulationType laminar;")
    _put(folder, "constant/g", "uniformDimensionedVectorField", "dimensions [0 1 -2 0 0 0 0]; value (0 0 -9.81);")
    wet = lambda a: f"{{ type constantAlphaContactAngle; theta0 {a:g}; limit gradient; value uniform 0; }}"   # noqa: E731
    vent = (lambda s: f"vent {{ {s} }}" if vents else "")
    _put(folder, "0/alpha.solder", "volScalarField", f"""dimensions [0 0 0 0 0 0 0]; internalField uniform 0;
boundaryField {{ bottom {{ type inletOutlet; inletValue uniform 1; value uniform 1; }}
top {{ type inletOutlet; inletValue uniform 0; value uniform 0; }} sides {{ type zeroGradient; }}
jig {wet(JIG_ANGLE)} pcb {wet(120)} pin {wet(30)}
{vent("type inletOutlet; inletValue uniform 0; value uniform 0;")} }}""")
    _put(folder, "0/U", "volVectorField", f"""dimensions [0 1 -1 0 0 0 0]; internalField uniform (0 0 0);
boundaryField {{ "bottom|top" {{ type pressureInletOutletVelocity; value uniform (0 0 0); }} sides {{ type slip; }}
"jig|pcb|pin" {{ type noSlip; }}
{vent("type pressureInletOutletVelocity; value uniform (0 0 0);")} }}""")
    w = RHO * 9.81e-3
    speed = setup.speed * 1000 / 60
    # lỗ thoát khí: áp suất THẬT bằng 0 (prghPressure). Đặt p_rgh = 0 thì thiếc chạm lỗ sẽ bị hút lên giả tạo
    # mức thiếc theo vị trí và thời gian; -3000·Uz… là sức cản để thiếc không vọt quá mức sóng
    wave = (f"{w:.5f}*({START}+{setup.level - START:.5g}*min(1,max(0,({speed:.6g}*time()-{lx - MARGIN:.6g}"
            f"+1000*pos().x())/{RAMP:g})))-3000*U.z()-{RHO / 2:g}*sqr(max(0,U.z()))")
    _put(folder, "0/p_rgh", "volScalarField", f"""dimensions [1 -1 -2 0 0 0 0]; internalField uniform 0;
boundaryField {{ bottom {{ type exprFixedValue; value uniform {w * START:.3f}; valueExpr "{wave}"; }}
top {{ type fixedValue; value uniform 0; }} "sides|jig|pcb|pin" {{ type fixedFluxPressure; value uniform 0; }}
{vent("type prghPressure; p uniform 0; value uniform 0;")} }}""")
    # trường ban đầu chỉ được đặt vào 0/ sau khi lưới xong (subsetMesh / createPatch không phải sửa theo)
    os.replace(os.path.join(folder, "0"), os.path.join(folder, "0.orig"))
    steps = ["blockMesh", "mkdir -p constant/polyMesh/sets"]
    for name, patch in (("k1", "pcb"), ("k2", "jig")) + ((("k3", "pin"),) if case.pins.any() else ()):
        steps += [f"mkdir -p constant/polyMesh/sets && cp sets/{name} constant/polyMesh/sets/{name}",
                  f"subsetMesh -overwrite {name} -patch {patch}"]
    if vents:
        steps += ["topoSet", "createPatch -overwrite"]
    steps += ["cp -r 0.orig 0", "setFields"]
    solve = "interFoam"
    if setup.cores > 1:
        steps.append("decomposePar")
        # ghim mỗi tiến trình vào 1 nhân thật: để trôi thì chậm hơn khoảng 1/4
        solve = f"mpirun --allow-run-as-root --bind-to core --map-by core -np {setup.cores} interFoam -parallel"
    done = "reconstructPar -fields '(alpha.solder)'\n" if setup.cores > 1 else ":\n"
    script = f"""#!/bin/bash
# tham số: thư mục nhận kết quả (Windows); tính trong thư mục tạm của Linux cho nhanh
set -e
export WM_PROJECT_DIR={FOAM_DIR} FOAM_SIGFPE=false OMP_NUM_THREADS=1
SRC="$(cd "$(dirname "$0")" && pwd)"
echo $$ > "$SRC/pid"
WORK="$(mktemp -d /tmp/songthiec.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
cp -r "$SRC"/. "$WORK"; cd "$WORK"
{{
{chr(10).join(steps)}
}} > "$SRC/log.mesh" 2>&1
{solve} > "$SRC/log.run" 2>&1
{{
{done}}} > "$SRC/log.post" 2>&1
for t in [0-9]*; do
  if [ -f "$t/alpha.solder" ]; then mkdir -p "$SRC/ketqua/$t"; cp "$t/alpha.solder" "$SRC/ketqua/$t/"; fi
done
touch "$SRC/xong"
"""
    with open(os.path.join(folder, "chay.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write(script)


# ------------------------------------------------------------------ chạy
def _hidden() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def linux_path(path: str) -> str:
    """Đường dẫn Windows -> đường dẫn trong WSL."""
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", path)
    return f"/mnt/{m[1].lower()}/" + m[2].replace("\\", "/") if m else path


def _shell(*args) -> list:
    """Lệnh chạy trong Linux: qua WSL trên Windows, gọi thẳng trên Linux. `setsid -w` để dừng được cả nhóm tiến trình."""
    head = ["wsl", "-d", DISTRO, "-u", "root", "--"] if sys.platform == "win32" else []
    return head + list(args)


def solver_ready() -> bool:
    """Đã cài OpenFOAM (và WSL trên Windows) chưa."""
    try:
        return subprocess.run(_shell("which", "interFoam"), capture_output=True, timeout=60, **_hidden()).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class Run:
    """1 lần chạy CFD. Gọi `progress()` định kỳ; xong thì `result()`."""

    def __init__(self, case: Case, setup: Setup, folder: str):
        self.case, self.folder = case, folder
        write_case(case, setup, folder)
        self.proc = subprocess.Popen(_shell("setsid", "-w", "bash", linux_path(os.path.join(folder, "chay.sh"))),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_hidden())

    def progress(self) -> float:
        """Phần đã chạy 0..1."""
        try:
            with open(os.path.join(self.folder, "log.run"), "rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 6000))
                t = re.findall(rb"^Time = ([\d.e+-]+)", f.read(), re.M)
            return min(1.0, float(t[-1]) / self.case.end) if t else 0.0
        except OSError:
            return 0.0

    def running(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> None:
        """Dừng đúng nhóm tiến trình của lần chạy này."""
        if not self.running():
            return
        try:
            with open(os.path.join(self.folder, "pid"), encoding="ascii") as f:
                pid = int(f.read())
            subprocess.run(_shell("kill", "--", f"-{pid}"), capture_output=True, timeout=30, **_hidden())
            self.proc.wait(20)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            self.proc.kill()

    def error(self) -> str:
        """Đoạn lỗi trong nhật ký OpenFOAM."""
        for name in ("log.run", "log.mesh", "log.post"):
            try:
                with open(os.path.join(self.folder, name), encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            k = text.find("FATAL")
            if k >= 0:
                return text[k:k + 600]
        return ""

    def result(self) -> "Result":
        if not os.path.isfile(os.path.join(self.folder, "xong")):
            raise RuntimeError("Mô phỏng dừng giữa chừng.")
        return read_result(self.case, os.path.join(self.folder, "ketqua"))


# ------------------------------------------------------------------ kết quả
@dataclass
class Result:
    times: list
    touch: list                     # phần dải PCB sát thành cửa chạm thiếc theo thời gian
    fill: list                      # phần thể tích cửa hàn có thiếc
    state: np.ndarray               # (ny, nx): 1 không chạm, 2 chưa chắc (chạm rồi tuột, hoặc vệt chỉ dày 1 ô), 3 chạm ở cuối
    case: Case

    def on_grid(self, jig: WaveJig, win: Window) -> np.ndarray:
        """Trạng thái theo lưới của WaveJig (0 = ngoài cửa)."""
        out = np.zeros(win.mask.shape, np.int8)
        near = np.full(win.mask.shape, np.inf)
        jj, ii = self.case.index
        n = int(np.ceil(self.case.cell / GRID)) + 1
        ny, nx = out.shape
        for j, i, s in zip(jj[self.case.window], ii[self.case.window], self.state[self.case.window]):
            a, b, c, d = max(j - n, 0), min(j + n + 1, ny), max(i - n, 0), min(i + n + 1, nx)
            y, x = np.ogrid[a:b, c:d]
            r = (y - j) ** 2 + (x - i) ** 2
            m = r < near[a:b, c:d]
            near[a:b, c:d][m] = r[m]
            out[a:b, c:d][m] = s
        return np.where(win.mask, np.maximum(out, 1), 0)


def _read_alpha(path, n):
    with open(path, encoding="ascii", errors="replace") as f:
        text = f.read()
    m = re.search(r"internalField\s+nonuniform\s+List<scalar>\s+(\d+)\s*\(", text)
    if not m:
        return np.full(n, float(re.search(r"internalField\s+uniform\s+([\d.e+-]+)", text)[1]))
    v = np.array(text[m.end():text.index(")", m.end())].split(), float)
    if len(v) != n:
        raise RuntimeError("Kết quả mô phỏng không khớp lưới.")
    return v


def _thick(mask):
    """Các ô thuộc 1 khối 2×2 trong `mask`. Vệt chỉ dày 1 ô thì đổi chỗ theo lưới và lỗ thoát khí giả định: không tin được."""
    m = np.pad(mask, 1)
    full = m[:-1, :-1] & m[1:, :-1] & m[:-1, 1:] & m[1:, 1:]
    return (full[:-1, :-1] | full[1:, :-1] | full[:-1, 1:] | full[1:, 1:]) & mask


def read_result(case: Case, folder: str) -> Result:
    times = sorted((d for d in os.listdir(folder) if re.fullmatch(r"[\d.e+-]+", d) and float(d) > 0), key=float)
    if not times:
        raise RuntimeError("Mô phỏng không có kết quả.")
    at_pcb = case.window & case.fluid[case.seat_k]
    rim = at_pcb & case.rim
    k0 = round(-case.z0 / case.dz)
    inside = case.fluid.copy()
    inside[:k0] = False
    inside[case.seat_k + 1:] = False
    inside &= case.window[None]
    ever = np.zeros(at_pcb.shape, bool)
    touch, fill = [], []
    for t in times:
        full = np.zeros(case.shape)
        full[case.fluid] = _read_alpha(os.path.join(folder, t, "alpha.solder"), case.cells)
        now = at_pcb & (full[case.seat_k] > 0.5)
        ever |= now
        touch.append(float((now & rim).sum() / max(rim.sum(), 1)))
        fill.append(float(np.clip(full[inside], 0, 1).mean()))
    miss = at_pcb & ~ever
    state = np.where(now, 3, np.where(ever | (miss & ~_thick(miss)), 2, 1)).astype(np.int8)
    return Result([float(t) for t in times], touch, fill, state, case)
