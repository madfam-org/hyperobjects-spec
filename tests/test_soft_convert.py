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
    holes = [n for n in graph["nodes"] if n["type"] == "internal_row"]
    assert len(holes) == 1
    end = holes[0]["params"]["stop"]["expr"]
    assert next(d["expr"] for d in graph["derived"] if d["id"] == end) == "(holes - holes % 1)"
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


def test_a_second_label_cannot_invent_a_piece(graph, tmp_path):
    home = tmp_path / STRAP.name
    shutil.copytree(STRAP, home)
    manifest = json.loads((home / "project.json").read_bytes())
    manifest["modes"][0]["pieces"].append("other")
    (home / "project.json").write_text(json.dumps(manifest))
    wrong = json.loads(dump(graph))
    wrong["outputs"]["other"] = wrong["outputs"]["strap"]
    (home / "main.graph.json").write_text(dump(wrong))
    (row,) = census(tmp_path)
    assert row.status == "broken"
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert not prove(home, wrong).equal


def test_the_complete_pattern_is_not_a_piece(graph, tmp_path):
    home = tmp_path / STRAP.name
    shutil.copytree(STRAP, home)
    manifest = json.loads((home / "project.json").read_bytes())
    manifest["modes"][0]["pieces"] = ["pattern"]
    manifest["pieces"][0]["id"] = "pattern"
    (home / "project.json").write_text(json.dumps(manifest))
    (home / "main.graph.json").write_text(dump(graph))
    (row,) = census(tmp_path)
    assert row.status == "partial"
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert not prove(home, graph).equal


@pytest.mark.parametrize("value", [float("inf"), -float("inf"), float("nan")])
def test_the_proof_never_accepts_nonfinite_measurements(value):
    assert difference(value, 4.0)
    assert difference(4.0, value)
    assert difference(value, value)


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
    assert row["source_sha256"] == hashlib.sha256((home / "main.py").read_bytes()).hexdigest()
    manifest_digest = hashlib.sha256((home / "project.json").read_bytes()).hexdigest()
    assert row["manifest_sha256"] == manifest_digest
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


def test_proof_compares_the_program_with_its_actual_bindings(graph, tmp_path):
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    home = tmp_path / "strap"
    shutil.copytree(STRAP, home)
    path = home / "project.json"
    manifest = json.loads(path.read_bytes())
    width = next(p for p in manifest["parameters"] if p["id"] == "width")
    notch = next(n for n in graph["nodes"] if n["type"] == "notch")
    width["binding"] = f"{notch['id']}.at"
    path.write_text(json.dumps(manifest))
    assert not prove(home, graph, count=0).equal
    width["binding"] = "missing.at"
    path.write_text(json.dumps(manifest))
    verdict = prove(home, graph, count=0)
    assert not verdict.equal and verdict.problems


def test_recheck_proves_the_same_bytes_it_hashed(graph, tmp_path, monkeypatch):
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    from soft_convert.cli import _row

    home = tmp_path / "strap"
    shutil.copytree(STRAP, home)
    (home / "main.graph.json").write_text(dump(graph))
    reads = []
    original = Path.read_bytes

    def read_once(path):
        if path.parent == home:
            assert path.name not in reads
            reads.append(path.name)
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read_once)
    row = _row((home, None, 0, 61, 30, True, True))
    assert row["status"] == "equal", row["why"]
    assert sorted(reads) == ["main.graph.json", "main.py", "project.json"]


def test_recheck_requires_the_named_oracle_and_its_exact_bytes(tmp_path):
    home = tmp_path / "strap"
    shutil.copytree(STRAP, home)
    source = home / "main.py"
    source.write_bytes(source.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    doc = convert(home)
    oracle, = doc["provenance"]["sources"]
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    assert oracle["sha256"] == digest
    path = home / "main.graph.json"
    report = tmp_path / "report.jsonl"
    args = [str(tmp_path), "--check-saved", "--jobs", "1", "--report", str(report)]
    path.write_text(dump(doc))
    source.write_bytes(source.read_bytes() + b"\n")
    assert main(args) == 1
    row = json.loads(report.read_text())
    assert row["status"] == "refused" and "changed" in row["why"]
    oracle["role"] = "reference"
    path.write_text(dump(doc))
    assert main(args) == 1
    assert "oracle" in json.loads(report.read_text())["why"]


def test_refuse_an_oracle_outside_the_cartridge(tmp_path):
    home = tmp_path / "strap"
    shutil.copytree(STRAP, home)
    source = home / "main.py"
    source.rename(tmp_path / "external.py")
    source.symlink_to(tmp_path / "external.py")
    with pytest.raises(Unsupported, match="inside"):
        convert(home)
    manifest = json.loads((home / "project.json").read_text())
    for mode in manifest["modes"]:
        mode["script_file"] = "../external.py"
    (home / "project.json").write_text(json.dumps(manifest))
    with pytest.raises(Unsupported, match="inside"):
        convert(home)


@pytest.mark.parametrize("options", [
    ["--no-proof", "--check-saved"], ["--check-saved", "--out", "out"],
    ["--random", "-1"], ["--jobs", "0"], ["--limit", "-1"], ["missing", "strap"],
])
def test_the_command_refuses_ambiguous_or_incomplete_checks(tmp_path, options):
    shutil.copytree(STRAP, tmp_path / "strap")
    with pytest.raises(SystemExit) as error:
        main([str(tmp_path), *options])
    assert error.value.code == 2


def row_script(tmp_path, body: str) -> Path:
    directory = tmp_path / "strap"
    shutil.copytree(STRAP, directory)
    path = directory / "main.py"
    source = path.read_text()
    start = source.index("    marks = [")
    end = source.index("    marks.append", start)
    path.write_text(source[:start] + "    marks = []\n" + body + source[end:])
    return directory


@pytest.mark.parametrize(("fraction", "end"), [
    ("0.08 + (0.92 - 0.08) * i / 12", 0.92),
    ("0.35 * i / 12", 0.35),
    ("0.04 + (0.96 - 0.04) * i / 12", 0.96),
    ("i / 12 + (1e-14 if i == 5 else 0)", None),
    ("i / 12 + (width * 1e-16 if i == 5 else 0)", None),
])
def test_a_trace_must_replay_every_fraction(tmp_path, fraction, end):
    # At t=0.85 the tangent is horizontal. One step past it the guide turns
    # vertical, shifting the entire offset. Using the last sample as the end
    # of the first trace moves sample 11 just across that corner.
    directory = row_script(tmp_path, f"""
    a, b, c = fc.P(0, 0), fc.P(85, 0), fc.P(85, 15)
    guide = fc.Edge("guide", [fc.Line(a, b), fc.Line(b, c)])
    points = []
    for i in range(13):
        p, t = guide.point_at_fraction({fraction})
        points.append(fc.P(p.x - t.y * 2, p.y + t.x * 2))
    marks.append(fc.Internal("guide mark", points))
""")
    doc = convert(directory)
    traces = [n["params"] for n in doc["nodes"] if n["type"] == "trace"]
    if end is None:
        assert not traces
    else:
        assert [t.get("end", 1) for t in traces] == [end]
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert prove(directory, doc, 5, seed=53).equal
    if end == 0.92:
        traces[0]["end"] = 0.08 + (0.92 - 0.08) * 12 / 12
        assert prove(directory, doc, 0).differ


@pytest.mark.parametrize(("measurement", "span"), [
    ("guide.reversed()", "5.0"),
    ('gauge.edge("guide")', "5.0"),
    ('gauge.edge("guide")', "(holes - 2.5) * 10.0"),
])
def test_seam_measurements_follow_the_kernel_direction(tmp_path, measurement, span):
    directory = tmp_path / "strap"
    shutil.copytree(STRAP, directory)
    path = directory / "main.py"
    # The last bit matters. In drawing order this adds to 7.1049999999999995
    # on Python 3.11. The piece turns the clockwise outline and reads 7.105.
    path.write_text(path.read_text().replace('around = strap.edge("tip").length()', f"""
    span = {span}
    a, b, c, d = fc.P(0.0, 0.0), fc.P(0.0, 1.1), fc.P(span, 1.1), fc.P(span, 0.095)
    guide = fc.Edge("guide", [fc.Line(a, b), fc.Line(b, c), fc.Line(c, d)])
    gauge = fc.Piece("gauge", [guide, fc.Edge("join", [fc.Line(d, a)])])
    around = {measurement}.length()
""").replace("round(around, 1)", "round(around, 2)"))
    doc = convert(directory)
    lengths = [n["inputs"] for n in doc["nodes"] if n["type"] == "measure_length"]
    assert any("edge_1" in inputs for inputs in lengths) == measurement.startswith("gauge")
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert prove(directory, doc, 5, seed=62).equal


def producer_script(tmp_path, observer=""):
    directory = tmp_path / "strap"
    shutil.copytree(STRAP, directory)
    path = directory / "main.py"
    source = path.read_text()
    start, end = source.index("    marks = ["), source.index("    strap = fc.Piece(")
    producer = ("def _drills():\n" + source[start:end] + "    return marks\n\n"
                + observer + "\n")
    unmarked = source[:start] + source[end:]
    path.write_text(unmarked.replace("internals=marks", "internals=_drills()")
                    .replace("def build():", producer + "def build():"))
    return directory


def test_a_list_returned_only_to_pieces_can_be_drawn_as_a_row(tmp_path):
    directory = producer_script(tmp_path)
    doc = convert(directory)
    assert kinds(doc).count("internal_row") == 1
    assert core.validate(doc, SOFT_PACK) == []
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert prove(directory, doc, 20, seed=63).equal


@pytest.mark.parametrize(("wrapper", "draw"), [
    ("list(marks or [])", True),
    ("list(marks[:1] or [])", False),
    ("list(marks or [fc.Internal('extra', [fc.P(1, 1)])])", False),
])
def test_a_copied_list_must_preserve_every_mark(tmp_path, wrapper, draw):
    directory = row_script(tmp_path, """
    for k in range(holes):
        marks.append(fc.Internal(f"hole {k}", [fc.P(length - 20 - 10 * k, width / 2)]))
""")
    path = directory / "main.py"
    path.write_text(path.read_text().replace("internals=marks", f"internals={wrapper}"))
    doc = convert(directory)
    assert ("internal_row" in kinds(doc)) == draw
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert prove(directory, doc, 5, seed=82).equal


@pytest.mark.parametrize("read", ["", "len(piece.internals)", "len(strap.internals)"])
def test_a_piece_can_receive_a_row_unless_its_marks_are_read_back(tmp_path, read):
    directory = row_script(tmp_path, "")
    path = directory / "main.py"
    path.write_text(path.read_text().replace("pattern.add(strap)", f"""
    piece = pattern.add(strap)
    for k in range(holes):
        y = width / 2.0
        piece.internals.append(fc.Internal(f"hole {{k}}", [fc.P(length - 20 - 10 * k, y)]))
    {read}
"""))
    doc = convert(directory)
    assert ("internal_row" in kinds(doc)) == (not read)
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert prove(directory, doc, 10, seed=83).equal


@pytest.mark.parametrize("observer", [
    "capture = _drills",
    "def count():\n    return len(_drills())",
    "def shadow(_drills):\n    return _drills()",
    "def other():\n    return _drills()[:2]",
    "def other():\n    try:\n        pass\n    except Exception as _drills:\n        pass",
])
def test_a_shared_or_shadowed_mark_producer_stays_sequential(tmp_path, observer):
    directory = producer_script(tmp_path, observer)
    doc = convert(directory)
    assert "internal_row" not in kinds(doc)
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert prove(directory, doc, 5, seed=64).equal


def test_repeat_marks_keep_the_index_and_the_exclusive_end(tmp_path):
    directory = row_script(tmp_path, """
    for k in range(1, holes + 1):
        distance = k * 25.0
        marks.append(fc.Internal(f"hole {k}", [fc.P(length - distance, width / 2.0)],
                                 kind="drill"))
""")
    doc = convert(directory)
    rows = [n for n in doc["nodes"] if n["type"] == "internal_row"]
    assert len(rows) == 1
    assert rows[0]["params"]["first"] == 1
    assert core.validate(doc, SOFT_PACK) == []
    compile(core.transpile(doc, SOFT_PACK), "rows", "exec")
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert prove(directory, doc, 40, seed=42).equal


def test_a_loop_that_reads_its_previous_value_stays_sequential(tmp_path):
    directory = row_script(tmp_path, """
    position = length
    for k in range(holes):
        position = position - 25.0
        marks.append(fc.Internal(f"hole {k}", [fc.P(position, width / 2.0)], kind="drill"))
""")
    doc = convert(directory)
    assert all(n["type"] != "internal_row" for n in doc["nodes"])
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert prove(directory, doc).equal


@pytest.mark.parametrize("loop", [
    """
    for k in range(holes):
        x = length - 20 - 10 * k
        if x > 40:
            marks.append(fc.Internal(f"hole {k}", [fc.P(x, width / 2)]))
""", """
    marks = [fc.Internal(f"hole {k}", [fc.P(length - 20 - 10 * k, width / 2)])
             for k in range(holes) if length - 20 - 10 * k > 40]
""",
])
def test_a_filtered_row_decides_at_each_index(tmp_path, loop):
    directory = row_script(tmp_path, loop)
    doc = convert(directory)
    rows = [n for n in doc["nodes"] if n["type"] == "internal_row"]
    assert len(rows) == 1 and "keep" in rows[0]["params"]
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert prove(directory, doc, 40, seed=314).equal


def test_a_collection_that_is_read_back_stays_sequential(tmp_path):
    directory = row_script(tmp_path, """
    for k in range(holes):
        marks.append(fc.Internal(f"hole {k}", [fc.P(length - 20 - 10 * k, width / 2)]))
    marks = marks[:2]
""")
    assert "internal_row" not in kinds(convert(directory))


@pytest.mark.parametrize(("capture", "count"), [
    ("captured = marks", "len(captured)"),
    ("def captured():\n        return len(marks)", "captured()"),
    ("captured = []\n    marks = captured", "len(captured)"),
    ("captured = marks = []", "len(captured)"),
])
def test_a_list_that_escaped_before_the_loop_stays_sequential(tmp_path, capture, count):
    directory = row_script(tmp_path, f"""
    {capture}
    if holes >= 0:
        for k in range(holes):
            marks.append(fc.Internal(f"hole {{k}}", [fc.P(length - 20 - 10 * k, width / 2)]))
    marks.append(fc.Internal("count", [fc.P({count} + 2.0, 10.0)]))
""")
    graph = convert(directory)
    assert "internal_row" not in kinds(graph)
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert prove(directory, graph, count=3, seed=61).equal


def test_match_notches_stop_at_the_strict_boundary(tmp_path):
    directory = tmp_path / "strap"
    shutil.copytree(STRAP, directory)
    script = directory / "main.py"
    body = """
def matches():
    row = [fc.Notch("top", 0.5, "centre")]
    k = 1
    while k * 25.0 < length - 10.0:
        row.append(fc.Notch("top", k * 25.0 / length, f"match {k}"))
        k += 1
    return row


"""
    source = script.read_text().replace("def build():", body + "def build():")
    source = source.replace('notches=[fc.Notch("top", 0.5, "centre")]', 'notches=[*matches()]')
    script.write_text(source)
    doc = convert(directory)
    assert kinds(doc).count("notch_row") == 1
    pytest.importorskip("fc", reason="the proof needs the private fc kernel")
    assert prove(directory, doc, 40, seed=45).equal


def test_an_independent_choice_survives_a_branch_with_only_one_sample(monkeypatch):
    from soft_convert import standin, symbols

    tracer = symbols.Tracer(2)
    monkeypatch.setattr(symbols, "TRACER", tracer, raising=False)
    pocket = tracer.variable("pocket", [1, 0], "b")
    assert tracer.decide(tracer.variable("long", [1, 0], "b"))
    assert tracer.settled(pocket) is True
    assert tracer.settled(pocket, all_samples=True) is None
    note = standin.if_expression(symbols.Num(pocket), lambda: "drawn", lambda: "omitted")
    assert isinstance(note, standin.Text)
    assert "omitted" in repr(note.value())
