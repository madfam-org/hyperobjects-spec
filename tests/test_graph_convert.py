"""The converter must preserve separate bodies until a script asks to fuse them."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("numpy")

from graph_census.sweep import _shape, compare_solids
from graph_convert.convert import convert
from hyperobject_graph import validate
from y4d_spec.graph.graph_engine import transpile
from y4d_spec.solid_pack import SOLID_PACK


def _draft(folder, script, parameters=()):
    manifest = {"modes": [{"id": "row", "parts": ["body"], "cq_file": "main.py"}],
                "parameters": parameters}
    (folder / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "main.py").write_text(script, encoding="utf-8")
    doc, missing = convert(folder)
    assert not missing
    assert validate(doc, SOLID_PACK) == []
    compile(transpile(doc), "row.graph.json", "exec")
    return doc


_UNIT = 'import cadquery as cq\nunit = cq.Workplane("XY").box(2, 2, 2)\n'
_COUNT = [{"id": "n", "type": "slider", "default": 3, "min": 2, "max": 5, "step": 1}]


@pytest.mark.parametrize(("finish", "kind"), [("", "group"), (".combine()", "union"),
                                              (".union()", "union")])
def test_add_extends_the_workplane_even_if_its_return_value_is_unused(tmp_path, finish, kind):
    doc = _draft(tmp_path, _UNIT + "unit.add(unit.translate((1, 0, 0)))\nresult = unit" + finish)
    assert doc["nodes"][-1]["type"] == kind


def test_repeated_reference_keeps_both_entries_on_the_stack(tmp_path):
    doc = _draft(tmp_path, _UNIT + "result = unit.newObject([unit.val(), unit.val()])")
    group = doc["nodes"][-1]
    assert group["type"] == "group"
    assert group["inputs"]["a"] == group["inputs"]["b"]


def _row(finish):
    return (_UNIT + "items = [unit.translate((i, 0, 0)).val() for i in range(n)]\n"
            + "result = unit.newObject(items)" + finish)


@pytest.mark.parametrize("finish", ["", ".combine()"])
def test_a_row_preserves_the_count_and_the_join_choice(tmp_path, finish):
    doc = _draft(tmp_path, _row(finish), _COUNT)
    row = doc["nodes"][-1]
    assert row["type"] == "repeat"
    assert row["params"].get("joined", True) is bool(finish)
    assert row["params"]["count"] == {"expr": "n"}


@pytest.mark.geometry
@pytest.mark.parametrize("finish", ["", ".combine()"])
def test_overlapping_copies_have_the_original_body_count_and_volume(tmp_path, finish):
    graph = transpile(_draft(tmp_path, _row(finish), _COUNT))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for count in (2, 5):
        original, converted = (_shape(str(tmp_path / s), {"n": count}, "body")
                               for s in ("main.py", "graph.py"))
        assert len(converted.Solids()) == (1 if finish else count)
        assert compare_solids(original, converted)[1] == []


def test_vertical_repeat_keeps_the_zero_horizontal_step(tmp_path):
    script = _UNIT + (
        "items = [unit.translate((0, i*i, 0)).val() for i in range(n)]\n"
        "result = unit.newObject(items)"
    )
    repeat = next(node for node in _draft(tmp_path, script, _COUNT)["nodes"]
                  if node["type"] == "repeat")
    # Omitting x would ask the engine to move every copy by another 20 mm.
    assert repeat["params"]["x"] == 0


def test_symmetric_extrusion_uses_both_sides_of_the_profile(tmp_path):
    script = 'import cadquery as cq\nresult = cq.Workplane("YZ").circle(2).extrude(4, both=True)'
    doc = _draft(tmp_path, script)
    heights = [node["params"]["height"] for node in doc["nodes"] if node["type"] == "extrude"]
    assert sorted(heights) == [-4, 4]
    assert doc["nodes"][-1]["type"] == "union"


@pytest.mark.geometry
def test_symmetric_crossbar_matches_the_posts_at_both_joints(tmp_path):
    script = """import cadquery as cq

def post(y):
    return cq.Workplane("XY").center(3.9, y).circle(0.8).extrude(4.75).translate((0, 0, -0.4))

bar = cq.Workplane("XZ").center(3.9, 4.35).circle(0.8).extrude(2.3, both=True)
result = post(-1.9).union(post(1.9)).union(bar)
"""
    graph = transpile(_draft(tmp_path, script))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    source, converted = (_shape(str(tmp_path / name), {}, "body")
                         for name in ("main.py", "graph.py"))
    assert source.isValid() and converted.isValid()
    assert len(source.Solids()) == len(converted.Solids()) == 1
    assert compare_solids(source, converted)[1] == []


@pytest.mark.geometry
def test_double_ended_lead_keeps_two_watertight_connections(tmp_path):
    script = """import cadquery as cq

def rod(radius, reach):
    return (cq.Workplane("YZ").transformed(offset=cq.Vector(0, 110.5, 0))
            .circle(radius).extrude(reach, both=True))

result = rod(65, 133.25).union(rod(5.525, 296.14))
for x in (-290.615, 290.615):
    pin = (cq.Workplane("XY").transformed(offset=cq.Vector(x, 0, -0.01))
           .circle(5.525).extrude(110.52))
    result = result.union(pin)
"""
    graph = transpile(_draft(tmp_path, script))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    source, converted = (_shape(str(tmp_path / name), {}, "body")
                         for name in ("main.py", "graph.py"))
    assert source.isValid() and converted.isValid()
    assert len(source.Solids()) == len(converted.Solids()) == 1
    assert compare_solids(source, converted)[1] == []
