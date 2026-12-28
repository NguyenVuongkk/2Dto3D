"""Lệnh của cửa sổ Thiết kế 3D. Mỗi lệnh là 1 `Cmd`; cửa sổ chính tạo cho nó 1 QAction ở `window.acts[key]`, mọi nơi gọi lệnh
(thanh lệnh, vòng chuột phải, thanh nổi, phím S, menu chuột phải) đều dùng chung QAction đó.

Bố cục 1 thanh lệnh là tuple: khoá lệnh -> 1 nút; tuple con -> nút có mũi tên thả xuống (lệnh đầu là mặc định); None -> vạch ngăn.
Lệnh vẽ nằm ở `design3d_sketch.SKETCH_CMDS`, lệnh dựng khối ở `design3d_feature.FEATURE_CMDS`; ở đây là các lệnh của khung cửa sổ.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Cmd:
    key: str
    icon: str
    text: str                               # tiếng Việt, có bản dịch
    tip: str
    run: Callable                           # run(window)
    check: bool = False                     # nút giữ trạng thái (công cụ vẽ đang dùng)


def _view(key: str, text: str, n: int) -> Cmd:
    return Cmd("v_" + key, "d3_v_" + key, text, f"Ctrl+{n}", lambda w: w.view.turn(key.upper()))


def _style(key: str, text: str, tip: str) -> Cmd:
    return Cmd("s_" + key, "d3_s_" + key, text, tip, lambda w: w.set_style(key), True)


VIEW_KEYS = ("v_front", "v_back", "v_left", "v_right", "v_top", "v_bottom", "v_iso")       # Ctrl+1 … Ctrl+7
STYLES = ("s_edges", "s_shaded", "s_hlr", "s_hlv", "s_wire")
SHOWS = ("show_planes", "show_sketches", "show_origin")

SHELL_CMDS = (
    Cmd("new", "d3_new", "Mới", "Bắt đầu linh kiện mới (Ctrl+N)", lambda w: w.new_file()),
    Cmd("open", "open", "Mở", "Mở file thiết kế .jpart (Ctrl+O)", lambda w: w.open_dialog()),
    Cmd("save", "d3_save", "Lưu", "Lưu file thiết kế để sửa tiếp sau (Ctrl+S)", lambda w: w.save()),
    Cmd("save_as", "d3_save_as", "Lưu thành file khác", "Ctrl+Shift+S", lambda w: w.save_as()),
    Cmd("undo", "d3_undo", "Hoàn tác", "Ctrl+Z", lambda w: w.undo()),
    Cmd("redo", "d3_redo", "Làm lại", "Ctrl+Y", lambda w: w.redo()),
    Cmd("step", "step", "Xuất STEP", "Lưu khối 3D ra file STEP", lambda w: w.export_step()),
    Cmd("block", "import3d", "Xuất block 2D",
        "Lưu file STEP và file DXF chứa block 2D: chép block vào khung lapghep thì phần mềm dựng lại đúng khối này",
        lambda w: w.export_block()),
    Cmd("sketch", "d3_sketch", "Sketch", "Chọn 1 mặt rồi vẽ sketch trên đó", lambda w: w.start_sketch(), True),
    Cmd("paste", "d3_paste", "Dán từ AutoCAD",
        "Chọn hình trong AutoCAD, Ctrl+C, rồi bấm nút này (Ctrl+V). Vị trí so với gốc UCS được giữ nguyên", lambda w: w.paste()),
    Cmd("import", "open", "Nhập DXF / DWG", "Lấy nét từ file bản vẽ, vị trí theo UCS lưu trong file", lambda w: w.import_file()),
    Cmd("done", "d3_ok", "Thoát sketch", "Xong sketch, về lại khối 3D", lambda w: w.confirm()),
    Cmd("ok", "d3_ok", "Xong", "Nhận sketch hoặc bước đang nhập", lambda w: w.confirm()),
    Cmd("cancel", "d3_cancel", "Huỷ", "Bỏ sketch hoặc bước đang nhập", lambda w: w.discard()),
    # khung nhìn
    Cmd("fit", "d3_fit", "Vừa khít", "Phóng vừa cả hình (F, hoặc bấm đúp chuột giữa)", lambda w: w.view.fit()),
    Cmd("zoom_area", "d3_zoom_area", "Phóng vùng chọn", "Kéo 1 khung chữ nhật để phóng to chỗ đó", lambda w: w.start_zoom_area()),
    Cmd("zoom_in", "d3_zoom_in", "Phóng to", "Shift+Z", lambda w: w.view.zoom(1.25)),
    Cmd("zoom_out", "d3_zoom_out", "Thu nhỏ", "Z", lambda w: w.view.zoom(0.8)),
    Cmd("view_prev", "d3_view_prev", "Hướng nhìn trước", "Trở lại góc nhìn ngay trước đó (Ctrl+Shift+Z)", lambda w: w.view.back()),
    Cmd("normal", "d3_normal", "Nhìn thẳng",
        "Quay hình vuông góc với mặt đang chọn hoặc sketch đang vẽ; bấm lần nữa để nhìn từ mặt sau (Ctrl+8)", lambda w: w.normal_to(flip=True)),
    _view("front", "Front (trước)", 1), _view("back", "Back (sau)", 2), _view("left", "Left (trái)", 3),
    _view("right", "Right (phải)", 4), _view("top", "Top (trên)", 5), _view("bottom", "Bottom (dưới)", 6),
    _view("iso", "Isometric", 7),
    Cmd("persp", "d3_persp", "Phối cảnh", "Vật ở xa nhìn nhỏ hơn, như mắt thường", lambda w: w.toggle_persp(), True),
    _style("edges", "Shaded With Edges", "Tô bóng, có nét cạnh"),
    _style("shaded", "Shaded", "Tô bóng, không vẽ nét cạnh"),
    _style("hlr", "Hidden Lines Removed", "Chỉ vẽ nét thấy, như bản vẽ kỹ thuật"),
    _style("hlv", "Hidden Lines Visible", "Nét thấy, và nét khuất vẽ mờ"),
    _style("wire", "Wireframe", "Khung dây: thấy mọi cạnh"),
    Cmd("show_planes", "d3_plane", "Hiện mặt gốc", "Hiện / ẩn 3 mặt gốc", lambda w: w.toggle_show("planes"), True),
    Cmd("show_sketches", "d3_sketch", "Hiện sketch", "Hiện / ẩn các sketch chưa dùng để dựng khối", lambda w: w.toggle_show("sketches"), True),
    Cmd("show_origin", "d3_origin", "Hiện gốc toạ độ", "Hiện / ẩn gốc và 3 trục X, Y, Z", lambda w: w.toggle_show("origin"), True),
    Cmd("mass", "d3_mass", "Mass Properties", "Thể tích, khối lượng theo vật liệu, trọng tâm, kích thước bao", lambda w: w.show_mass()),
    # thứ đang chọn
    Cmd("edit", "d3_edit", "Sửa", "Mở lại sketch hoặc bảng thông số của bước đang chọn", lambda w: w.edit_chosen()),
    Cmd("hide", "d3_hide", "Ẩn / hiện", "Ẩn / hiện mặt hoặc sketch đang chọn", lambda w: w.hide_chosen()),
    Cmd("suppress", "d3_suppress", "Tạm tắt / bật lại", "Tạm bỏ bước đang chọn ra khỏi khối, bấm lần nữa để bật lại", lambda w: w.suppress_chosen()),
    Cmd("rename", "d3_rename", "Đổi tên", "F2", lambda w: w.rename_chosen()),
    Cmd("delete", "d3_delete", "Xoá", "Delete", lambda w: w.delete_selected()),
    Cmd("roll_before", "d3_rollback", "Lùi về trước bước này", "Tạm xem và làm việc như lúc chưa có bước đang chọn", lambda w: w.roll_chosen(0)),
    Cmd("roll_here", "d3_rollback", "Lùi về ngay sau bước này", "Tạm bỏ các bước nằm sau bước đang chọn", lambda w: w.roll_chosen(1)),
    Cmd("roll_end", "d3_roll_end", "Tới cuối", "Đưa vạch lùi về cuối cây lệnh: hiện lại mọi bước", lambda w: w.roll_to(None)),
    Cmd("repeat", "d3_repeat", "Lặp lại lệnh vừa dùng", "Enter", lambda w: w.repeat_last()),
    Cmd("gesture_setup", "d3_gesture", "Tuỳ chỉnh vòng chuột phải", "Đổi lệnh ở từng hướng khi giữ chuột phải và kéo", lambda w: w.setup_gesture()),
)
EVALUATE_BAR = ("measure", "mass", None, "section_x", "section_y", "section_z")
QUICK_BAR = ("new", "open", ("save", "save_as"), None, "undo", "redo", None, "step", "block")
HEADS_UP = ("fit", "zoom_area", "view_prev", None, (*VIEW_KEYS, None, "normal", "persp"), STYLES, None,
            ("section_x", "section_y", "section_z"), SHOWS)
# phím S: các lệnh hay dùng theo trạng thái (lệnh nào chưa có thì bỏ qua)
SHORTCUTS = {
    "idle": ("sketch", "extrude", "extrude_cut", "hole", "fillet", "chamfer", "revolve", "revolve_cut", "paste", "measure", "normal", "fit"),
    "sketch": ("t_select", "t_line", "t_center", "t_rect", "t_circle", "t_arc", "t_slot", "t_dim", "t_trim", "aux", "paste", "done"),
    "feature": ("ok", "cancel", "normal", "v_iso", "fit", "zoom_area"),
}
NOT_REPEATED = {"t_select", "sk_all", "sk_delete", "sk_relations"}      # lệnh vẽ / dựng khối mà Enter không lặp lại
