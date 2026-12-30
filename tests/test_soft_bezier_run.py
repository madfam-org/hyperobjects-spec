"""A tab whose outline consists of the lines of a flattened curve."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import hyperobject_graph as core
from fc_spec.soft_pack import SOFT_PACK

pytest.importorskip("numpy")

from soft_convert import convert, prove  # noqa: E402
from soft_convert.symbols import Unsupported  # noqa: E402

STRAP = Path(__file__).parent / "fixtures" / "soft" / "belt-loop-strap"

TAB = """
def profile(depth):
    corner = fc.P(length + depth, width * 0.4)
    first = fc.Bezier(fc.P(length, 0), fc.P(length + depth / 2, 0),
                      fc.P(length + depth, width / 4), corner)
    second = fc.Bezier(corner, fc.P(length + depth, width * 0.8),
                       fc.P(length + depth / 3, width), fc.P(length, width))
    return first.flatten(0.2) + second.flatten(0.2)[1:]


def distance(path):
    return sum(path[j].distance(path[j + 1]) for j in range(len(path) - 1))


def tab():
    low, high = 0.0, width
    for _ in range(48):
        mid = (low + high) / 2.0
        if distance(profile(mid)) < width * 1.3:
            low = mid
        else:
            high = mid
    points = profile((low + high) / 2.0)
    return fc.Edge("tip", [fc.Line(points[k], points[k + 1]) for k in range(len(points) - 1)])
"""


def tab_script(tmp_path, body=TAB):
    directory = tmp_path / "strap"
    shutil.copytree(STRAP, directory)
    path = directory / "main.py"
    source = path.read_text()
    build = source[source.index("def build"):].replace("tip_edge(bow_for(width * 1.2))", "tab()")
    path.write_text(source[:source.index("def tip_edge")] + body + "\n" + build)
    return directory


@pytest.mark.parametrize("named", [False, True])
def test_solve_and_draw_the_same_segments(tmp_path, named):
    body = TAB
    if named:
        body = body.replace("return first", "joined = first")
        body = body.replace("[1:]", "[1:]\n    return joined")
        body = body.replace("if distance(profile(mid))",
                            "total = distance(profile(mid))\n        if total")
    directory = tab_script(tmp_path, body)
    doc = convert(directory)
    assert not core.validate(doc, SOFT_PACK)
    nodes = {n["id"]: n for n in doc["nodes"]}
    runs = {key for key, node in nodes.items() if node["type"] == "bezier_run"}
    paired = [len(runs.intersection(n["inputs"].values())) for n in nodes.values()
              if n["type"] == "edge" and runs.intersection(n["inputs"].values())]
    assert len(paired) >= 2 and all(count == 2 for count in paired)
    solves = [n for n in doc["nodes"] if n["type"] == "solve"]
    assert len(solves) == 1 and solves[0]["params"].get("steps", 48) == 48
    compile(core.transpile(doc, SOFT_PACK), "graph", "exec")
    pytest.importorskip("fc", reason="the proof needs the optional drafting kernel")
    proof = prove(directory, doc, 10, seed=109)
    assert proof.equal and proof.settings > proof.refused
    # A cubic follows the same outline but has different defining segments.
    for node in doc["nodes"]:
        if node["type"] == "bezier_run":
            node["type"] = "bezier"
            node["params"].pop("flatness", None)
    assert prove(directory, doc, 0).differ


@pytest.mark.parametrize(("before", "after"), [
    ("[1:]", ""),
    ("[1:]", "[2:]"),
    ("(corner, fc.P", "(fc.P(length, width), fc.P"),
    ("second.flatten(0.2)", "second.flatten(0.1)"),
    (".flatten(0.2)", ".flatten(0.001)"),
    (".flatten(0.2)", ".flatten(width / 400)"),
    ("path[j + 1]", "path[j]"),
    ("points[k + 1]", "points[k]"),
    ("len(points) - 1)", "len(points) - 1) if k != 1"),
    ("len(path) - 1", "len(path) - 2"),
    ("return fc.Edge", "range = list\n    return fc.Edge"),
    ("around = strap.edge", "n = len(end.segments)\n    around = strap.edge"),
])
def test_unsupported_joins_and_consumers_stay_unsupported(tmp_path, before, after):
    directory = tab_script(tmp_path)
    path = directory / "main.py"
    assert before in path.read_text()
    path.write_text(path.read_text().replace(before, after))
    with pytest.raises(Unsupported):
        convert(directory)


def test_an_ordinary_list_still_uses_the_original_walk(tmp_path):
    body = TAB.replace("first.flatten(0.2)", "fc.Line(first.p0, corner).flatten(0.2)")
    body = body.replace("second.flatten(0.2)", "fc.Line(corner, second.p1).flatten(0.2)")
    directory = tab_script(tmp_path, body)
    doc = convert(directory)
    assert not any(n["type"] == "bezier_run" for n in doc["nodes"])
    pytest.importorskip("fc", reason="the proof needs the optional drafting kernel")
    assert prove(directory, doc, 4, seed=708).equal
