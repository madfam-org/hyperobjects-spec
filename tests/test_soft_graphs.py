"""Garments as node graphs: the pack, the converter, the names it gives and the sweep.

The drafting kernel is not part of this package. These tests use a small stand-in for it
(``fixtures/soft-platform``) and one made-up garment (``fixtures/soft-graphs/short-sleeve``)
with the things garments have: a sleeve bent to its armhole, a fold, a seam, a row of buttons,
a tick box and a choice. Set ``FASHION_CABINET`` to a checkout to run them on the real kernel.
"""

from __future__ import annotations

import copy
import importlib
import importlib.util
import json
import os
import re
import shutil
from pathlib import Path

import pytest

pytest.importorskip("numpy")

from fc_spec.soft_pack import SOFT_PACK
from graph_census import soft_sweep
from graph_convert.soft.cli import idle_text, main, wired, written
from graph_convert.soft.convert import convert, samples_of
from graph_convert.symbolic import Unsupported
from hyperobject_graph import validate

HERE = Path(__file__).parent
SLEEVE = HERE / "fixtures/soft-graphs/short-sleeve"
PLATFORM = Path(os.environ.get("FASHION_CABINET") or HERE / "fixtures/soft-platform")
GRAPH = "short-sleeve.graph.json"

census_module = importlib.import_module("graph_census.census")


@pytest.fixture(scope="module", autouse=True)
def kernel():
    soft_sweep.use_platform(PLATFORM)


@pytest.fixture(scope="module")
def drawn():
    return convert(SLEEVE).graphs[GRAPH]


def garment(root: Path, script=None, manifest=None) -> Path:
    """A copy of the made-up garment, with its script or its manifest changed."""
    place = root / "short-sleeve"
    shutil.copytree(SLEEVE, place)
    if script:
        old, new = script
        text = (place / "main.py").read_text(encoding="utf-8")
        assert text.count(old) == 1
        (place / "main.py").write_text(text.replace(old, new), encoding="utf-8")
    if manifest:
        doc = json.loads((place / "project.json").read_text(encoding="utf-8"))
        manifest(doc)
        (place / "project.json").write_text(json.dumps(doc), encoding="utf-8")
    return place


def swept(graph, samples=4, place=SLEEVE):
    return soft_sweep.sweep(place, samples, graphs={"set": graph})


def node(graph, name):
    return next(n for n in graph["nodes"] if n["id"] == name)


# ── The converter ─────────────────────────────────────────────────────────────

def test_the_graph_drafts_what_the_script_drafts(drawn):
    assert [str(p) for p in validate(drawn, SOFT_PACK)] == []
    report = swept(drawn, samples=12)
    assert report.ok and report.failures == []
    assert report.compared == report.accepted > 30
    assert report.worst < 1e-9 and report.lines and report.curves


def test_no_node_holds_a_script(drawn):
    assert {n["type"] for n in drawn["nodes"]} <= set(SOFT_PACK.catalogue())
    assert "script" not in {n["type"] for n in drawn["nodes"]}


def test_a_loop_stays_one_node_and_a_search_becomes_a_fit(drawn):
    buttons = [n for n in drawn["nodes"] if n["type"] == "marking"
               and n["params"]["kind"] == "drill"]
    assert len(buttons) == 1 and "buttons" in buttons[0]["params"]["copies"]["expr"]
    fits = [n for n in drawn["nodes"] if n["type"] == "fit"]
    assert len(fits) == 1
    measured = node(drawn, fits[0]["inputs"]["a"])
    assert measured["type"] == "measure" and measured["inputs"] == {"edge": "front_armhole"}


def test_every_node_has_a_name_in_both_languages(drawn):
    labels = [n["meta"]["label"] for n in drawn["nodes"]]
    assert all(label["en"] and label["es"] for label in labels)
    for language in ("en", "es"):
        said = [label[language] for label in labels]
        assert len(set(said)) == len(said)
    assert node(drawn, "front_side")["meta"]["label"] == {
        "en": "Front: side edge", "es": "Delantero: borde lateral"}


def test_a_setting_the_script_never_uses_is_named(tmp_path):
    place = garment(tmp_path, manifest=lambda m: m["parameters"].append(
        {"id": "waist", "type": "slider", "default": 800, "min": 500, "max": 1200}))
    assert convert(place).idle == {"set": ["waist"]}
    assert idle_text({"set": ["waist"]}) == "changes nothing in the pattern: waist"
    assert idle_text({"a": ["x"], "b": ["y"]}) == \
        "changes nothing in the pattern: x (mode a); y (mode b)"


def test_a_script_it_cannot_read_is_refused_and_not_guessed(tmp_path):
    place = garment(tmp_path, script=("result = pattern", "result = pattern\nopen('x')"))
    with pytest.raises(Unsupported):
        convert(place)


# ── The sweep ─────────────────────────────────────────────────────────────────

def _set(name, *path, to):
    def change(graph):
        place = node(graph, name)
        for key in path[:-1]:
            place = place[key]
        place[path[-1]] = to
    return change


@pytest.mark.parametrize("change, said", [
    (_set("front_corner_3", "params", "x", to={"expr": "W + 0.001"}), "edge side segment 1"),
    (_set("front_armhole", "params", "handle_2", 0, to=150), "edge armhole segment 1 c1"),
    (_set("front_side", "params", "name", to="flank"), "its edges"),
    (_set("front_allowance", "params", "width", to=11), "allowance at side"),
    (_set("front_notches", "params", "marks", 0, 1, to=0.51), "notch"),
    (_set("front_grain", "params", "start", 1, to=61), "grain line start"),
    (_set("front_pocket", "params", "when", to=True), "marking"),
    (_set("front_drill", "params", "copies", to=5), "marking"),
    (_set("sleeve_cut", "params", "quantity", to=1), "cut quantity"),
    (_set("sew_sleeve_cap", "params", "tolerance", to=3), "its tolerance"),
    (_set("sew_sleeve_cap", "inputs", "that_1", to="front_side"), "the seams"),
    (_set("fitted", "params", "target", to={"expr": "a + 0.01"}), "sleeve"),
    (_set("materials", "params", "lines", 0, 0, to="snap"), "material"),
    (_set("facts", "params", "entries", 2, 1, to="turned"), "fact solved hem"),
])
def test_the_sweep_notices(drawn, change, said):
    graph = copy.deepcopy(drawn)
    change(graph)
    assert graph != drawn and [str(p) for p in validate(graph, SOFT_PACK)] == []
    report = swept(graph)
    assert not report.ok
    assert said in report.failures[0]["detail"]


def test_a_graph_that_refuses_where_the_script_drafts_is_different(drawn):
    graph = copy.deepcopy(drawn)
    graph["nodes"].append({"id": "short", "type": "refuse", "params": {
        "when": {"expr": "sleeve > 500"}, "say": "too long"}})
    report = swept(graph)
    assert "only the graph refuses" in report.failures[0]["detail"]
    assert report.failures[0]["label"].endswith("preset long")


def test_settings_the_cartridge_refuses_are_not_compared(tmp_path, drawn):
    place = garment(tmp_path, manifest=lambda m: m.update(constraints=[
        {"expression": "sleeve < length", "message": "x", "severity": "error"},
        {"expression": "chest < 600", "message": "x", "severity": "warning"}]))
    report = swept(drawn, samples=12, place=place)
    assert report.ok and report.refused > 0


def test_the_mixes_reach_the_ends_of_several_sliders_at_once():
    manifest = json.loads((SLEEVE / "project.json").read_text(encoding="utf-8"))
    found = list(soft_sweep.settings(manifest, "set", 40, "x"))
    assert len({json.dumps(v, sort_keys=True) for _, v in found}) == len(found)
    ends = {p["id"]: (p["min"], p["max"]) for p in manifest["parameters"] if "min" in p}
    most = max(sum(v[k] in ends[k] for k in ends) for label, v in found
               if label.startswith("ends"))
    assert most == len(ends)
    assert found == list(soft_sweep.settings(manifest, "set", 40, "x"))


def test_converter_explores_the_same_slider_edges_as_the_soft_sweep(monkeypatch):
    manifest = json.loads((SLEEVE / "project.json").read_text(encoding="utf-8"))
    manifest["constraints"] = [
        {"expression": "sleeve < length", "severity": "error"},
        {"expression": "chest < 600", "severity": "warning"},
    ]
    monkeypatch.setattr("graph_convert.soft.convert.SAMPLES", 40)
    cases = list(soft_sweep.settings(manifest, "set", 40, "convert"))
    allowed = [values for _, values in cases if values["sleeve"] < values["length"]]
    assert len(allowed) < len(cases)
    assert any(label.startswith("ends") and values in allowed for label, values in cases)
    assert samples_of(manifest, "set") == allowed


def test_the_quick_arithmetic_only_takes_over_a_kernel_it_agrees_with():
    from fc import geometry

    from graph_census import quick_kernel
    # The stand-in walks a curve its own way, so it keeps its own arithmetic.
    real = "FASHION_CABINET" in os.environ
    assert quick_kernel.install() is real
    assert getattr(geometry.Bezier.flatten, "quick", False) is real


# ── From a commons to a commons ───────────────────────────────────────────────

def test_the_command_writes_what_it_proves_and_says_why_not(tmp_path, capsys):
    good = garment(tmp_path / "good")
    idle = garment(tmp_path / "idle", manifest=lambda m: m["parameters"].append(
        {"id": "waist", "type": "slider", "default": 800, "min": 500, "max": 1200}))
    before = (good / "project.json").read_text(encoding="utf-8")
    log = tmp_path / "log.jsonl"
    main([str(good), str(idle), "--platform", str(PLATFORM), "--samples", "3", "--write",
          "--log", str(log)])
    said = capsys.readouterr().out
    assert "1 native, 1 waiting, of 2" in said
    assert "changes nothing in the pattern: waist" in said
    assert sorted(json.loads(row)["native"] for row in log.read_text().splitlines()) == [
        False, True]
    assert not list(idle.glob("*.graph.json"))
    after = (good / "project.json").read_text(encoding="utf-8")
    assert re.sub(r', "graph_file": "short-sleeve.graph.json"', "", after) == before
    assert soft_sweep.main([str(good), "--platform", str(PLATFORM), "--samples", "3",
                            "--seed", "another"]) == 0

    (row,) = census_module.census(good.parent, {"soft": SOFT_PACK})
    assert (row.status, row.kernel) == ("native", "soft")


def test_wiring_changes_nothing_else_and_can_be_done_again():
    text = json.dumps({"modes": [{"id": "a", "script_file": "main.py", "pieces": ["p"]},
                                 {"id": "b", "script_file": "main.py", "pieces": ["q"]}]},
                      indent=2)
    once = wired(text, {"a": "a.graph.json", "b": "b.graph.json"})
    assert [m["graph_file"] for m in json.loads(once)["modes"]] == ["a.graph.json",
                                                                    "b.graph.json"]
    assert [line for line in once.splitlines() if "graph_file" not in line] == [
        line.replace('"main.py"', '"main.py"') for line in text.splitlines()]
    assert wired(once, {"a": "a.graph.json", "b": "b.graph.json"}) == once


def test_a_graph_is_written_one_node_to_a_line(drawn):
    text = written(drawn)
    assert json.loads(text) == drawn
    assert sum(line.startswith('  {"id"') for line in text.splitlines()) == \
        len(drawn["nodes"]) + len(drawn["derived"])


# ── The vendored engine ───────────────────────────────────────────────────────

def test_the_vendored_engine_is_the_locked_one(tmp_path):
    path = HERE.parent / "scripts/qa/check_soft_graph_sync.py"
    spec = importlib.util.spec_from_file_location("check_soft_graph_sync", path)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    assert guard.problems() == []

    package = tmp_path / "graph"
    shutil.copytree(guard.PACKAGE, package, ignore=shutil.ignore_patterns("__pycache__"))
    platform = tmp_path / "platform"
    for name, place in guard.CANONICAL.items():
        (platform / place).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(package / name, platform / place)
    assert guard.problems(package, platform) == []
    (package / "graph_engine.py").write_text("# edited\n", encoding="utf-8")
    assert len(guard.problems(package)) == 1 and len(guard.problems(package, platform)) == 2
    (package / "graph-node-catalog.json").unlink()
    assert len(guard.problems(package)) == 2
    (package / guard.LOCK).unlink()
    assert "missing" in guard.problems(package)[0]


def test_the_catalogue_beside_the_engine_is_the_engines():
    from fc_spec.graph import graph_engine

    beside = Path(graph_engine.__file__).with_name("graph-node-catalog.json")
    assert json.loads(beside.read_text(encoding="utf-8")) == json.loads(
        json.dumps(graph_engine.catalogue()))
