"""Bỏ qua báo lỗi người dùng thấy không phải lỗi, nhớ theo bản vẽ."""
import os

import ezdxf

from jig2d3d.core import ignored
from jig2d3d.core.assembly import build_assembly, restack
from jig2d3d.core.model import JigModel


def _rect(msp, layer, x, y, w, h):
    msp.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True, dxfattribs={"layer": layer})


def _part(doc, name, w, h):
    _rect(doc.blocks.new(name), "PHOI 5", 0, 0, w, h)


def _save(tmp_path, doc):
    p = tmp_path / "t.dxf"
    doc.saveas(p)
    return str(p)


def test_dismissed_drawing_issue_stays_hidden_until_restored(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    _rect(msp, "PHOI 6", 0, 0, 100, 80)
    _rect(msp, "F9.0", 10, 10, 30, 30)              # sâu hơn phôi -> lỗi
    path = _save(tmp_path, doc)

    m = JigModel(path)
    error = next(i for i in m.issues if i.level == "error")
    ignored.dismiss(m, m.path, [error])
    assert not m.errors and m.ignored == [error]

    again = JigModel(path)                          # mở lại vẫn ẩn
    assert not again.errors and [i.message for i in again.ignored] == [error.message]
    again.analyze()
    assert not again.errors and len(again.ignored) == 1

    ignored.restore(again, again.path)
    assert again.errors and not again.ignored
    assert not os.path.exists(ignored.path_for(path))
    assert JigModel(path).errors


def test_dismissed_assembly_issue_hides_every_identical_line(tmp_path):
    doc = ezdxf.new()
    _part(doc, "A01_BASE", 40, 40)
    _part(doc, "A02_Duoi1_0", 10, 10)               # mặt trên ngang mặt tấm nền -> chạm nhau
    msp = doc.modelspace()
    _rect(msp, "lapghep", -20, -20, 300, 200)
    msp.add_blockref("A01_BASE", (0, 0))
    msp.add_blockref("A02_Duoi1_0", (5, 5))
    msp.add_blockref("A02_Duoi1_0", (25, 5))
    path = _save(tmp_path, doc)

    a = build_assembly(JigModel(path))
    hits = [i for i in a.issues if "chạm nhau" in i.message]
    assert len(hits) == 2 and hits[0].message == hits[1].message
    ignored.dismiss(a, a.source, hits[:1])
    assert not a.errors and len(a.ignored) == 2

    restack(a)
    assert not a.errors and len(a.ignored) == 2
    b = build_assembly(JigModel(path))
    assert not b.errors and len(b.ignored) == 2

    ignored.restore(b, b.source)
    assert len(b.errors) == 2 and not os.path.exists(ignored.path_for(path))
