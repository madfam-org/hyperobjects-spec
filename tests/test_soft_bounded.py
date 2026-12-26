"""Compact counts and crossing tables must cover the whole declared range."""

import json
import shutil
from pathlib import Path

import pytest

pytest.importorskip("numpy")

import hyperobject_graph as core  # noqa: E402
from fc_spec.soft_pack import SOFT_PACK  # noqa: E402
from soft_convert import convert, prove  # noqa: E402
from soft_convert.symbols import Unsupported  # noqa: E402

STRAP = Path(__file__).parent / "fixtures" / "soft" / "belt-loop-strap"
COUNT = """
total = sum(1 for i in range(holes) if 10 + i * 20 <= width)
result.metadata = {"left": total, "right": holes - total}
"""
GRID = """
rows = int(width / 20)
cells = []
for r in range(rows):
    for c in range(holes):
        cells.append({"number": [r + 1, c + 1],
                      "side": "under" if (r + c) % 2 else "over",
                      "centre": [r * 10 + width / 2, c * 20 + length / 2]})
result.metadata = {"grid": cells}
"""


def strap(tmp_path, extra):
    path = tmp_path / "strap"
    shutil.copytree(STRAP, path)
    script = path / "main.py"
    script.write_text(script.read_text() + extra)
    return path


def test_count_compares_each_index_including_ties_and_the_empty_range(tmp_path):
    path = strap(tmp_path, COUNT)
    doc = convert(path)
    assert any(n["type"] == "settle" and n["params"]["turns"] == 6 for n in doc["nodes"])
    assert not core.validate(doc, SOFT_PACK)
    pytest.importorskip("fc", reason="comparison needs the private fc kernel")
    assert prove(path, doc, 40, seed=101).equal


def test_grid_has_one_condition_per_cell_in_row_order(tmp_path):
    path = strap(tmp_path, GRID)
    doc = convert(path)
    notes = [n for n in doc["nodes"] if n["type"] == "notes"]
    assert len(notes) == 1
    entries = notes[0]["params"]["entries"]
    grid = next(value for name, value in entries[1:] if name == "grid")
    assert grid[0] == "list" and len(grid[1:]) == 36
    assert all(item[0] == "when" for item in grid[1:])
    pattern = next(n for n in doc["nodes"] if n["type"] == "pattern")
    guards = [why for _, why in pattern["params"]["refuse"] if "outside the declared" in why]
    assert [why.split()[0] for why in guards] == ["holes", "width"]
    assert not core.validate(doc, SOFT_PACK)
    pytest.importorskip("fc", reason="comparison needs the private fc kernel")
    assert prove(path, doc, 40, seed=979).equal


@pytest.mark.parametrize("extra", [
    COUNT.replace("range(holes)", "range(holes + 195)"),
    GRID.replace("width / 20", "width"),
])
def test_unrepresentable_bound_refuses_conversion(tmp_path, extra):
    with pytest.raises(Unsupported, match="count|table"):
        convert(strap(tmp_path, extra))


@pytest.mark.parametrize("extra,controls", [
    (COUNT, {"holes": 7}),
    (GRID, {"holes": 7}),
    (GRID, {"width": 140}),
])
def test_domain_guard_cannot_disappear_during_branch_merging(tmp_path, extra, controls):
    path = strap(tmp_path, extra)
    doc = convert(path)
    manifest = json.loads((path / "project.json").read_text())
    program = core.transpile(doc, SOFT_PACK, parameters=manifest["parameters"])
    fc = pytest.importorskip("fc", reason="comparison needs the private fc kernel")
    from soft_convert.prove import _render
    drawing, error = _render(compile(program, "strap", "exec"), controls, fc)
    assert drawing is None
    assert "outside the declared range" in error


def test_a_count_can_depend_on_the_length_of_a_straight_edge(tmp_path):
    path = strap(tmp_path, """
edge = fc.Edge("seam", [fc.Line(fc.P(0, 0), fc.P(width, 10))])
end = int(round(edge.length(0.2) / 5))
total = sum(1 for j in range(end) if 3.0 + 5.0 * j <= width)
result.metadata = {"total": total}
""")
    doc = convert(path)
    # The endpoints can span at most 120 + 10 mm. Do not infer a limit from samples.
    assert any(n["type"] == "settle" and n["params"]["turns"] == 26 for n in doc["nodes"])
    pytest.importorskip("fc", reason="comparison needs the private fc kernel")
    assert prove(path, doc, 40, seed=149).equal


def test_the_expansion_budget_covers_all_branches(tmp_path, monkeypatch):
    import soft_convert.bounded as bounded
    monkeypatch.setattr(bounded, "MAX_WORK", 35)
    with pytest.raises(Unsupported, match="across branches"):
        convert(strap(tmp_path, GRID))


@pytest.mark.parametrize("definition", [
    "limit = int(100 / (width - 70.5))",
    "limit = int(math.sqrt(width))",
    "limit = float(width)",
])
def test_uncertain_counts_fail_closed(tmp_path, definition):
    source = definition + COUNT.replace("range(holes)", "range(limit)")
    with pytest.raises(Unsupported, match="count"):
        convert(strap(tmp_path, source))


@pytest.mark.parametrize("source", [
    GRID.replace("range(holes)", "range(r)"),
    GRID.replace("result.metadata", "used = c\nresult.metadata"),
    GRID.replace("result.metadata", "copy = cells\nresult.metadata"),
    GRID.replace("cells = []", "cells = previous"),
    GRID.replace("r + 1", "len(cells)"),
    GRID.replace("r + 1", "1 / r"),
    GRID.replace("r + 1", "advance()"),
    GRID.replace("r + 1", "other[r]"),
    GRID + "size = len(result.metadata['grid'])",
    "def previous(): return cells\n" + GRID,
    "range = other\n" + GRID,
    "def replace():\n    global range\n    range = other\nreplace()\n" + GRID,
    "sum = other\n" + COUNT,
    COUNT.replace("i * 20", "observe(i)"),
    COUNT.replace("if 10", "if record(i) if 10"),
    COUNT.replace("1 for", "i for"),
    COUNT.replace("range(holes)", "range(204)"),
    GRID.replace("range(rows)", "range(12)").replace("range(holes)", "range(30)"),
])
def test_observable_or_dependent_iterations_keep_their_original_loop(source):
    from soft_convert.rewrite import rewrite
    code = rewrite(source, "test.py")
    assert "_ho_table" not in code.co_names
    assert "_ho_count" not in code.co_names


@pytest.mark.parametrize("source,setting", [
    (COUNT, "sum"), (COUNT, "range"), (GRID, "range"),
    (COUNT, "_ho_count"), (GRID, "_ho_table"),
])
def test_a_parameter_can_also_shadow_a_builtin(source, setting):
    from soft_convert.rewrite import rewrite
    code = rewrite(source, "test.py", parameters=[setting])
    assert "_ho_table" not in code.co_names
    assert "_ho_count" not in code.co_names
