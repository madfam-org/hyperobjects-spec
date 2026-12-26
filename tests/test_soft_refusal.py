"""An independent size check must survive a sparse branch of a pattern."""

from __future__ import annotations

import json
import shutil
from importlib import import_module
from pathlib import Path

import pytest

import hyperobject_graph as core
from fc_spec.soft_pack import SOFT_PACK

pytest.importorskip("numpy")

from soft_convert import convert  # noqa: E402
from soft_convert.prove import _render, difference  # noqa: E402

STRAP = Path(__file__).parent / "fixtures" / "soft" / "belt-loop-strap"
CHECK = """if length <= 2.5 * width:
    raise ValueError(f"strap too short: {length:.1f} mm")"""


def make_strap(tmp_path, monkeypatch, check):
    home = tmp_path / "strap"
    shutil.copytree(STRAP, home)
    script = home / "main.py"
    original = script.read_text(encoding="utf-8")
    start = original.index("if length <")
    end = original.index("\n\n", start)
    source = original[:start] + """tags = []
if not lined:
    tags.append("unlined")
elif holes >= 2:
    tags.append("some")
""" + check + original[end:]
    script.write_text(source, encoding="utf-8")
    manifest = json.loads((home / "project.json").read_bytes())
    defaults = {p["id"]: p["default"] for p in manifest["parameters"]}
    # The only sampled refusal at 0 holes is unlined. The size check is independent.
    monkeypatch.setattr(import_module("soft_convert.convert"), "SAMPLES", 0)
    doc = convert(home, [{**defaults, "holes": 0, "lined": False, "width": 120}])
    assert core.validate(doc, SOFT_PACK, parameters=manifest["parameters"]) == []
    return source, doc, defaults


@pytest.fixture
def strap(tmp_path, monkeypatch):
    return make_strap(tmp_path, monkeypatch, CHECK)


def test_an_independent_guard_is_not_conditioned_on_a_mark_count(strap):
    _, doc, _ = strap
    refusals = doc["nodes"][-1]["params"]["refuse"]
    assert len(refusals) == 1
    assert "holes" not in str(refusals[0][0])
    assert refusals[0][1] == "strap too short: … mm"


def test_a_caught_exception_is_not_a_refusal(tmp_path, monkeypatch):
    check = """try:
    if length <= 2.5 * width:
        raise ValueError("optional check")
except ValueError:
    pass"""
    _, doc, _ = make_strap(tmp_path, monkeypatch, check)
    assert not doc["nodes"][-1]["params"].get("refuse")


def test_a_guard_inside_a_choice_stays_inside_it(tmp_path, monkeypatch):
    check = """if lined:
    if length <= 2.5 * width:
        raise ValueError("lined strap too short")"""
    _, doc, _ = make_strap(tmp_path, monkeypatch, check)
    (condition,) = doc["nodes"][-1]["params"]["refuse"]
    assert "lined" in str(condition[0])


def test_unsampled_boundary_and_both_sides_match_the_script(strap):
    fc = pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    source, doc, defaults = strap
    script = compile(source, "main.py", "exec")
    graph = compile(core.transpile(doc, SOFT_PACK), "main.graph.json", "exec")
    for holes in (0, 3, 6):
        for length in (290, 300, 310):
            values = {**defaults, "holes": holes, "width": 120, "length": length}
            expected, _ = _render(script, values, fc)
            actual, _ = _render(graph, values, fc)
            assert (expected is None) == (length <= 300)
            assert difference(expected, actual) is None, (holes, length)
