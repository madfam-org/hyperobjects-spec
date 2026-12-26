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
