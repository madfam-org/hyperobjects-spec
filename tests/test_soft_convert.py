"""The soft converter, on a script that does what the garments do.

The proof itself needs the private ``fc`` kernel and is skipped, by name, without it.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

import hyperobject_graph as core
from fc_spec.soft_pack import SOFT_PACK
from graph_census import census

pytest.importorskip("numpy")

from soft_convert import convert, prove  # noqa: E402
from soft_convert.cli import dump, main  # noqa: E402
from soft_convert.prove import difference  # noqa: E402
from soft_convert.symbols import Unsupported  # noqa: E402

STRAP = Path(__file__).parent / "fixtures" / "soft" / "belt-loop-strap"


@pytest.fixture(scope="module")
def graph():
    return convert(STRAP)


def kinds(doc):
    return [n["type"] for n in doc["nodes"]]


def test_the_graph_loads_and_says_where_it_came_from(graph):
    assert core.validate(graph, SOFT_PACK) == []
    compile(core.transpile(graph, SOFT_PACK), "strap", "exec")
    assert set(graph["parameters"]) == {"width", "length", "holes", "lined", "tip"}
    assert graph["parameters"]["tip"]["map"] == {"round": 0, "point": 1}
    assert graph["provenance"]["sources"][0]["path"] == "main.py"
    assert json.loads(dump(graph)) == graph


def test_each_habit_has_its_node(graph):
    found = kinds(graph)
    assert found.count("solve") == 1  # forty turns of a loop are one node
    assert found.count("piece") == 1  # both tips are one piece
    assert {"curve_through", "polyline", "measure_length", "measure_area"} <= set(found)
    holes = [n for n in graph["nodes"] if n["id"].startswith("strap_hole")]
    assert len(holes) == 6
    assert all("when" in n["params"] for n in holes)
    pattern = graph["nodes"][-1]
    assert pattern["params"]["refuse"][0][1].startswith("a strap is at least twice")


def test_a_sum_that_is_multiplied_keeps_its_brackets(graph):
    points = next(n for n in graph["nodes"] if n["type"] == "internal"
                  and n["params"]["label"] == "wave")["params"]["points"]
    formulas = [str(p[1][1]) for p in points if isinstance(p[1], list)]
    assert any("(sin(" in f and "+ 0.5)" in f for f in formulas), formulas


def test_the_census_counts_it_native(graph, tmp_path):
    home = tmp_path / STRAP.name
    shutil.copytree(STRAP, home)
    (home / "main.graph.json").write_text(dump(graph), encoding="utf-8")
    (row,) = census(tmp_path)
    assert (row.status, row.reasons, row.modes[0].reasons) == ("native", [], [])


@pytest.mark.parametrize(("change", "why"), [
    ("import os\n", "ImportError|refuses every setting"),
    ("fc.to_svg(result)\n", "fc.to_svg"),
    ("fc.P(f'{width}', 0)\n", "Text|ValueError|TypeError|refuses"),
])
def test_what_it_cannot_read_it_refuses(tmp_path, change, why):
    home = tmp_path / "strap"
    shutil.copytree(STRAP, home)
    with (home / "main.py").open("a", encoding="utf-8") as script:
        script.write(change)
    with pytest.raises(Unsupported, match=why):
        convert(home)


def test_a_list_that_grows_on_one_side_only_grows_there(tmp_path):
    home = tmp_path / "strap"
    shutil.copytree(STRAP, home)
    script = home / "main.py"
    old = "    strap = fc.Piece("
    text = script.read_text(encoding="utf-8")
    assert old in text
    script.write_text(text.replace(old, """    if lined:
        marks += [fc.Internal("lining", [fc.P(5.0, 5.0)], kind="drill")]
""" + old), encoding="utf-8")
    lining = [n for n in convert(home)["nodes"] if n["params"].get("label") == "lining"]
    assert [n["params"]["when"] for n in lining] == [{"expr": "lined"}]


def test_a_difference_is_named():
    a = {"pieces": [{"edges": [1.0, 2.0]}], "notes": {"n": 1}}
    assert difference(a, a) is None
    assert difference(a, {"pieces": [{"edges": [1.0, 2.0 + 5e-10]}], "notes": {"n": 1}}) is None
    assert "/pieces/0/edges/1" in difference(
        a, {"pieces": [{"edges": [1.0, 2.0 + 1e-6]}], "notes": {"n": 1}})
    assert "int 1 against float 1.0" in difference(a, {**a, "notes": {"n": 1.0}})
    assert "keys" in difference(a, {**a, "notes": {}})


def test_the_graph_is_the_script(graph):
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    verdict = prove(STRAP, graph)
    assert verdict.equal, (verdict.problems, verdict.idle, verdict.differ[:3])
    assert verdict.refused  # some settings are refused, by both


def test_the_proof_catches_a_wrong_graph(graph):
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    wrong = json.loads(json.dumps(graph))
    notch = next(n for n in wrong["nodes"] if n["type"] == "notch")
    notch["params"]["at"] = 0.501
    assert prove(STRAP, wrong).differ


def test_the_command_reports_and_fails_on_a_refusal(tmp_path, capsys):
    shutil.copytree(STRAP, tmp_path / "commons" / "strap")
    out = tmp_path / "out"
    args = [str(tmp_path / "commons"), "--no-proof", "--jobs", "1", "--out", str(out)]
    assert main(args) == 0
    assert (out / "strap.graph.json").is_file()
    (tmp_path / "commons" / "strap" / "main.py").write_text("result = 1\n", encoding="utf-8")
    assert main(args) == 1
    assert "a script without a pattern" in capsys.readouterr().out


def test_recheck_compares_the_saved_bytes_without_rewriting(graph, tmp_path):
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    home = tmp_path / "commons" / "strap"
    shutil.copytree(STRAP, home)
    path = home / "main.graph.json"
    report = tmp_path / "result.jsonl"
    args = [str(home.parent), "strap", "--check-saved", "--seed", "20261225",
            "--random", "2", "--jobs", "1", "--report", str(report)]
    path.write_text(dump(graph), encoding="utf-8")
    assert main(args) == 0
    row = json.loads(report.read_text())
    assert row["status"] == "equal" and row["seed"] == 20261225 and row["settings"] > 2
    assert row["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(SystemExit):
        main([*args[:-1], str(path)])
    wrong = json.loads(path.read_text())
    next(n for n in wrong["nodes"] if n["type"] == "notch")["params"]["at"] = 0.501
    path.write_text(dump(wrong), encoding="utf-8")
    before = path.read_bytes()
    assert main(args) == 1
    assert path.read_bytes() == before
    assert json.loads(report.read_text())["status"] == "differs"
    path.unlink()
    assert main(args) == 1
    assert json.loads(report.read_text())["status"] == "refused"


@pytest.mark.parametrize("options", [
    ["--no-proof", "--check-saved"], ["--check-saved", "--out", "out"],
    ["--random", "-1"], ["--jobs", "0"], ["--limit", "-1"], ["missing", "strap"],
])
def test_the_command_refuses_ambiguous_or_incomplete_checks(tmp_path, options):
    shutil.copytree(STRAP, tmp_path / "strap")
    with pytest.raises(SystemExit) as error:
        main([str(tmp_path), *options])
    assert error.value.code == 2
