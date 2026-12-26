"""A count between two observed counts needs its own loop exit."""

import importlib
import json

import pytest

pytest.importorskip("numpy")

from soft_convert import convert, prove  # noqa: E402

PATTERN = """
import fc

def PARAM(getter, default):
    try:
        return getter()
    except NameError:
        return default

length = float(PARAM(lambda: length, 12))
pitch = float(PARAM(lambda: pitch, 4))
marks = []
for i in range(round(length / pitch) + 1):
    marks.append(fc.Internal(f"top {i}", [fc.P(i * pitch, 1.0)], kind="drill"))
    marks.append(fc.Internal(f"bottom {i}", [fc.P(i * pitch, 5.0)], kind="drill"))
piece = fc.Piece("guide", [
    fc.Edge("base", [fc.Line(fc.P(0, 0), fc.P(30, 0))]),
    fc.Edge("right", [fc.Line(fc.P(30, 0), fc.P(30, 6))]),
    fc.Edge("top", [fc.Line(fc.P(30, 6), fc.P(0, 6))]),
    fc.Edge("left", [fc.Line(fc.P(0, 6), fc.P(0, 0))]),
], internals=marks, seam_allowance=0.0)
result = fc.PatternSet("guide")
result.add(piece)
"""


@pytest.fixture
def guide(tmp_path, monkeypatch):
    # Only defaults and endpoints during the first trace. They miss 2, 4 and 5.
    monkeypatch.setattr(importlib.import_module("soft_convert.convert"), "SAMPLES", 1)
    manifest = {
        "project": {"slug": "guide", "engine": "fc"},
        "parameters": [
            {"id": "length", "type": "slider", "default": 12, "min": 4, "max": 24, "step": 4},
            {"id": "pitch", "type": "slider", "default": 4, "min": 4, "max": 4, "step": 1},
        ],
        "modes": [{"id": "guide", "script_file": "main.py", "pieces": ["guide"]}],
    }
    (tmp_path / "project.json").write_text(json.dumps(manifest))
    (tmp_path / "main.py").write_text(PATTERN)
    return tmp_path


def test_adjacent_repeats_do_not_share_a_predicate_just_because_the_samples_agree(guide):
    doc = convert(guide)
    marks = [n for n in doc["nodes"] if n["type"] == "internal"]
    assert len(marks) == 14
    guards = [json.dumps(n["params"].get("when"), sort_keys=True) for n in marks]
    # Both marks per iteration, first two iterations unconditional, then five exits.
    assert guards[::2] == guards[1::2]
    assert len(set(guards)) == 6
    assert doc == convert(guide)


def test_paired_marks_match_throughout_the_range(guide):
    pytest.importorskip("fc", reason="the independent proof needs the private fc kernel")
    verdict = prove(guide, convert(guide), count=40, seed=13)
    assert not verdict.problems
    assert verdict.refused == 0
    assert not verdict.differ


def test_two_sliders_and_a_half_step_rounding_tie_are_traced(guide):
    path = guide / "project.json"
    m = json.loads(path.read_text())
    m["parameters"][1].update(min=2, max=6, step=0.5)
    path.write_text(json.dumps(m))
    doc = convert(guide)
    # The independent maximum (24 / 2) is absent from the first trace.
    marks = [n for n in doc["nodes"] if n["type"] == "internal"]
    assert len(marks) == 2 * (12 + 1)
    assert doc == convert(guide, [{"length": 24, "pitch": 2}])


def test_outsize_grid_never_expands_into_cartesian_product():
    from soft_convert.repeat_settings import _grid

    branch = {"type": "slider", "min": 1, "max": 1000, "step": 1}
    assert _grid([branch, branch], 300_000) is None
    assert _grid([{**branch, "step": 1e-12}], 300_000) is None
    assert _grid([{"type": "select", "options": [1, 2]}], 300_000) is None
    assert _grid([{**branch, "step": -1}], 300_000) is None
    assert _grid([{**branch, "step": float("inf")}], 300_000) is None


def test_grid_respects_discrete_steps_and_budget():
    from soft_convert.repeat_settings import _grid

    p = {"type": "slider", "min": 0.1, "max": 0.39, "step": 0.1}
    assert _grid([p], 2) is None
    total, rows = _grid([p], 3)
    assert total == 3
    assert list(rows) == [(0.1,), (0.2,), (0.3,)]
