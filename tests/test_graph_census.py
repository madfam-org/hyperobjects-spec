"""The native-graph census, its entry gate, and the sweep that proves a graph's geometry.

The census decides who may enter a commons, so what matters most here is what it refuses
to call native: a script in a box, one shape standing in for a design, a graph that ignores
a slider, a second mode with nothing in it, and a graph no platform could open.
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

import pytest

from graph_census.census import STATUSES, census, summarise
from graph_census.cli import main
from graph_census.gate import gate_problems, waiting_list
from graph_census.sweep import _exported, _snap, mesh_problem, settings, sweep

FIXTURES = Path(__file__).parent / "fixtures"

#: A plate with a hole: two nodes and a cut, every parameter used.
PLATE = {
    "version": "1.1",
    "units": "mm",
    "parameters": {"width": {"default": 40}, "bore": {"default": 6}},
    "derived": [{"id": "safe_bore", "expr": "bore > width / 2 ? width / 2 : bore"}],
    "nodes": [
        {"id": "blank", "type": "box",
         "params": {"w": {"expr": "width"}, "d": 30, "h": 5}},
        {"id": "drill", "type": "cylinder",
         "params": {"r": {"expr": "safe_bore / 2"}, "h": 20}},
        {"id": "plate", "type": "cut", "inputs": {"a": "blank", "b": "drill"}},
    ],
    "outputs": {"plate": "plate"},
}
MANIFEST = {
    "project": {"name": "Plate", "slug": "plate", "version": "1.0.0", "engine": "cadquery"},
    "parts": [{"id": "plate"}],
    "modes": [{"id": "plate", "cq_file": "main.py", "graph_file": "plate.graph.json",
               "parts": ["plate"]}],
    "parameters": [
        {"id": "width", "type": "slider", "default": 40, "min": 20, "max": 60, "step": 1},
        {"id": "bore", "type": "slider", "default": 6, "min": 2, "max": 30, "step": 0.5},
    ],
}
SCRIPT = """
import cadquery as cq
bore = min(bore, width / 2)
result = (cq.Workplane("XY").box(width, 30, 5)
          .cut(cq.Workplane("XY").cylinder(20, bore / 2)))
"""


def commons(root: Path, slug: str = "plate", graph=PLATE, edit=None) -> Path:
    """One cartridge in a commons at ``root``; ``edit(manifest)`` changes its manifest."""
    manifest = copy.deepcopy(MANIFEST)
    if edit:
        edit(manifest)
    directory = root / slug
    directory.mkdir(parents=True)
    (directory / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    (directory / "main.py").write_text(SCRIPT, encoding="utf-8")
    if graph is not None:
        (directory / "plate.graph.json").write_text(json.dumps(graph), encoding="utf-8")
    return directory


def only(root: Path):
    (row,) = census(root)
    return row


def changed(edit) -> dict:
    graph = copy.deepcopy(PLATE)
    edit(graph)
    return graph


# ── What is native ────────────────────────────────────────────────────────────


def test_a_graph_that_builds_every_part_from_every_parameter_is_native(tmp_path):
    commons(tmp_path)
    row = only(tmp_path)
    assert (row.status, row.kernel, row.engine) == ("native", "solid", "cadquery")
    assert (row.modes[0].nodes, row.modes[0].renders) == (3, "script")


def test_a_graph_named_as_the_source_is_what_renders(tmp_path):
    def graph_first(manifest):
        manifest["modes"][0] = {"id": "plate", "scad_file": "plate.graph.json", "parts": ["plate"]}

    commons(tmp_path, edit=graph_first)
    row = only(tmp_path)
    assert (row.status, row.engine, row.modes[0].renders) == ("native", "graph", "graph")


def test_segments_per_circle_need_no_node(tmp_path):
    commons(tmp_path, edit=lambda m: m["parameters"].append(
        {"id": "fn", "type": "slider", "default": 0, "min": 0, "max": 128}))
    assert only(tmp_path).status == "native"


# ── What is not ───────────────────────────────────────────────────────────────


def test_no_graph(tmp_path):
    commons(tmp_path, graph=None, edit=lambda m: m["modes"][0].pop("graph_file"))
    assert only(tmp_path).status == "none"


def test_a_slider_that_drives_nothing_is_partial(tmp_path):
    commons(tmp_path, edit=lambda m: m["parameters"].append(
        {"id": "lip", "type": "slider", "default": 2, "min": 0, "max": 5}))
    row = only(tmp_path)
    assert row.status == "partial"
    assert row.modes[0].reasons == ["parameters that drive nothing: lip"]


def test_a_single_shape_standing_in_for_the_design_is_partial(tmp_path):
    def one_box(graph):
        graph["nodes"] = graph["nodes"][:1]
        graph["outputs"] = {"plate": "blank"}
        graph["derived"] = []
        del graph["parameters"]["bore"]

    commons(tmp_path, graph=changed(one_box))
    row = only(tmp_path)
    assert row.status == "partial"
    assert "plate: one node on its own" in row.modes[0].reasons


def test_a_part_the_graph_does_not_make_is_partial(tmp_path):
    commons(tmp_path, edit=lambda m: m["modes"][0]["parts"].append("lid"))
    assert only(tmp_path).modes[0].reasons == ["does not output lid"]


def test_one_mode_out_of_two_is_partial(tmp_path):
    commons(tmp_path, edit=lambda m: m["modes"].append(
        {"id": "bare", "cq_file": "main.py", "parts": ["plate"]}))
    row = only(tmp_path)
    assert (row.status, [m.status for m in row.modes]) == ("partial", ["native", "none"])


def test_a_script_in_a_box_is_a_wrapper(tmp_path):
    shutil.copytree(FIXTURES / "y4d" / "graph-wrapper", tmp_path / "graph-wrapper")
    row = only(tmp_path)
    assert {m.status for m in row.modes if m.graph} == {"wrapper"}
    assert row.status != "native"


@pytest.mark.parametrize("graph, said", [
    ("{", "JSONDecodeError"),
    (changed(lambda g: g["nodes"][2]["inputs"].update(b="nobody")), "nobody"),
    (changed(lambda g: g["nodes"][0].update(type="teapot")), "teapot"),
], ids=["not JSON", "a wire to nothing", "an unknown node"])
def test_a_graph_no_platform_could_open_is_broken(tmp_path, graph, said):
    directory = commons(tmp_path)
    (directory / "plate.graph.json").write_text(
        graph if isinstance(graph, str) else json.dumps(graph), encoding="utf-8")
    row = only(tmp_path)
    assert row.status == "broken"
    assert said in " ".join(row.modes[0].reasons)


def test_a_graph_file_that_is_missing_is_broken(tmp_path):
    commons(tmp_path, graph=None)
    assert only(tmp_path).status == "broken"


def test_a_kernel_without_a_node_pack_cannot_open_a_graph(tmp_path):
    commons(tmp_path, edit=lambda m: m["project"].update(engine="pliego"))
    row = only(tmp_path)
    assert (row.kernel, row.status) == ("sheet", "broken")
    assert row.modes[0].reasons == ["no node pack reads sheet graphs yet"]


def test_a_manifest_nobody_can_read_is_its_own_row(tmp_path):
    commons(tmp_path)
    (tmp_path / "torn").mkdir()
    (tmp_path / "torn" / "project.json").write_text("{", encoding="utf-8")
    rows = census(tmp_path)
    assert [(r.slug, r.status) for r in rows] == [("plate", "native"), ("torn", "unmeasured")]
    totals = summarise(rows)["all"]
    assert totals["total"] == sum(totals[s] for s in STATUSES) == 2


def test_a_graph_no_mode_names_is_pointed_out(tmp_path):
    commons(tmp_path, edit=lambda m: m["modes"][0].pop("graph_file"))
    assert only(tmp_path).reasons == ["plate.graph.json: no mode names this graph"]


def test_the_commons_graphs_kept_as_fixtures_all_load():
    rows = census(FIXTURES / "graph-core" / "solid-commons")
    assert rows
    assert {m.status for r in rows for m in r.modes if m.graph} <= {"native", "partial"}


# ── The entry gate ────────────────────────────────────────────────────────────


@pytest.fixture
def two(tmp_path):
    """``done`` has a native graph; ``later`` has none and waits."""
    commons(tmp_path, "done")
    commons(tmp_path, "later", graph=None, edit=lambda m: m["modes"][0].pop("graph_file"))
    return tmp_path


def test_the_gate_opens_when_the_list_is_what_is_left(two):
    rows = census(two)
    assert waiting_list(rows) == ["later"]
    assert gate_problems(rows, ["later"], before=["later", "done"]) == []


@pytest.mark.parametrize("waiting, before, said", [
    ([], None, "later: needs a native graph"),
    (["later", "done"], None, "done: has a native graph now"),
    (["later", "gone"], None, "gone: on the waiting list, and not in the commons"),
    (["later"], [], "later: added to the waiting list, which only shrinks"),
], ids=["a newcomer without one", "one that got its graph", "a stale name", "a list that grew"])
def test_the_gate_closes(two, waiting, before, said):
    (problem,) = gate_problems(census(two), waiting, before)
    assert problem.startswith(said)


def test_the_command_writes_a_list_it_then_accepts(two, capsys):
    waiting = two / "waiting.json"
    assert main([str(two), "--write-waiting", str(waiting)]) == 0
    assert main([str(two), "--gate", str(waiting), "--before", str(waiting)]) == 0
    commons(two, "newcomer", graph=None, edit=lambda m: m["modes"][0].pop("graph_file"))
    assert main([str(two), "--gate", str(waiting)]) == 1
    assert "FAIL newcomer: needs a native graph" in capsys.readouterr().out


def test_an_empty_folder_is_an_error_and_not_a_pass(tmp_path, capsys):
    assert main([str(tmp_path)]) == 2
    assert "no hyperobject" in capsys.readouterr().err


# ── The settings a sweep tries ────────────────────────────────────────────────


def test_a_sweep_visits_every_preset_and_every_end_of_every_slider():
    manifest = {**MANIFEST, "presets": [{"id": "wide", "values": {"width": 55}}]}
    tried = dict(settings(manifest, "plate", samples=5, seed="plate"))
    assert {"defaults", "preset wide", "width=20", "width=60", "bore=2", "bore=30"} <= set(tried)
    assert sum(label.startswith("random") for label in tried) == 5
    assert tried == dict(settings(manifest, "plate", samples=5, seed="plate"))
    for values in tried.values():
        assert 20 <= values["width"] <= 60 and isinstance(values["width"], int)
        assert (values["bore"] * 2) % 1 == 0


def test_an_integer_endpoint_keeps_its_saved_json_type():
    # The stepped result lands just above 56. Existing sweep receipts record
    # the integer bound, and 56.0 would change the key of a verified sample.
    slider = {"min": 0.1, "max": 56, "step": 0.1, "default": 14}
    assert json.dumps(_snap(slider, 56)) == "56"
    assert _snap(slider, 55.9) == 55.9


def test_rounding_random_settings_stays_inside_the_declared_interval():
    # A script may enforce the same bounds by arithmetic, before drawing anything.
    low, high = 12 * 0.8, 12 * 1.2
    manifest = {"parameters": [
        {"id": "span", "type": "slider", "min": low, "max": high, "default": 12, "step": 0.1},
    ]}
    tried = list(settings(manifest, "cap", 200, "cap/20261225"))
    assert all(low <= row["span"] <= high for _, row in tried)


# ── Same geometry, or not ─────────────────────────────────────────────────────


def test_sweep_cli_can_repeat_and_vary_the_random_settings(tmp_path, monkeypatch):
    import graph_census.sweep as sweep_cli

    directory = commons(tmp_path)
    visits = {}

    def record(report, mode, part, label, values, *_):
        visits[label] = values
        report.compared += 1

    monkeypatch.setattr(sweep_cli, "_one", record)

    def run(*args):
        visits.clear()
        assert sweep_cli.main([str(directory), "--samples", "8", *args]) == 0
        return visits.copy()

    original = dict(settings(MANIFEST, "plate", samples=8, seed=directory.name))
    assert run() == original
    second = run("--seed", "second")
    assert run("--seed", "second") == second
    assert second != original
    assert run("--seed", "third") != second
    fixed = {k: v for k, v in original.items() if not k.startswith("random")}
    assert fixed and all(second[k] == value for k, value in fixed.items())


def test_parallel_sweep_logs_each_seed_and_keeps_read_failures(tmp_path, monkeypatch):
    import graph_census.sweep as sweep_cli

    plate = commons(tmp_path)
    missing = tmp_path / "missing"
    log = tmp_path / "checks.jsonl"
    visits = {}
    pools = []

    class ReversePool:
        """Finish out of order without relying on the host scheduler."""

        def Pool(self, jobs, maxtasksperchild):
            pools.append((jobs, maxtasksperchild))
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def imap_unordered(self, compare, work):
            return map(compare, reversed(work))

    def spawn(method):
        assert method == "spawn"
        return ReversePool()

    def record(report, mode, part, label, values, *_):
        visits[label] = values
        report.compared += 1

    monkeypatch.setattr(sweep_cli, "get_context", spawn)
    monkeypatch.setattr(sweep_cli, "_one", record)
    args = [str(plate), str(missing), "--mode", "plate", "--samples", "4",
            "--jobs", "2", "--log", str(log)]
    for seed in ("first", "second"):
        visits.clear()
        assert sweep_cli.main([*args, "--seed", seed]) == 1
        assert visits == dict(settings(MANIFEST, "plate", samples=4, seed=f"plate/{seed}"))

    assert pools == [(2, 1), (2, 1)]
    rows = list(map(json.loads, log.read_text(encoding="utf-8").splitlines()))
    assert [(r["slug"], r["ok"], r["seed"], r["samples"]) for r in rows] == [
        (slug, ok, seed, 4)
        for seed in ("first", "second")
        for slug, ok in [("missing", False), ("plate", True)]
    ]
    assert rows[0]["failures"][0]["label"] == "reading"
    assert rows[-1]["modes"] == ["plate"]


@pytest.mark.parametrize("option", [["--jobs", "0"], ["--samples", "-1"]])
def test_sweep_rejects_invalid_counts(tmp_path, option):
    import graph_census.sweep as sweep_cli

    with pytest.raises(SystemExit) as error:
        sweep_cli.main([str(tmp_path), *option])
    assert error.value.code == 2


@pytest.mark.geometry
def test_thin_plate_shift_cannot_be_excused_as_boundary_roundoff():
    import cadquery as cq

    from graph_census.sweep import compare_solids

    plate = cq.Workplane("XY").box(100, 100, 1).val()
    moved = plate.translate((0, 0, 0.00005))
    gap, problems = compare_solids(plate, moved)
    assert gap == pytest.approx(0.0001)
    assert any("belongs to one side only" in reason for reason in problems)


@pytest.mark.geometry
def test_whole_body_subtraction_artifact_allows_only_roundoff(monkeypatch):
    import cadquery as cq

    from graph_census.sweep import compare_solids

    plate = cq.Workplane("XY").box(100, 100, 1).val()
    monkeypatch.setattr(cq.Shape, "cut", lambda shape, other: shape)
    gap, problems = compare_solids(plate, plate.translate((0, 0, 1e-13)))
    assert gap < 1e-12 and not problems


@pytest.mark.geometry
def test_invalid_boolean_volume_fails_a_sweep(monkeypatch):
    import cadquery as cq

    from graph_census.sweep import compare_solids

    class InvalidCut:
        def Volume(self):
            return float("nan")

    plate = cq.Workplane("XY").box(100, 100, 1).val()
    monkeypatch.setattr(cq.Shape, "cut", lambda shape, other: InvalidCut())
    assert compare_solids(plate, plate)[1]


def test_the_same_plate_is_the_same_everywhere(tmp_path):
    pytest.importorskip("cadquery")
    report = sweep(commons(tmp_path), samples=3)
    assert report.ok, report.failures
    assert report.compared == 8 and report.worst < 1e-9


@pytest.mark.geometry
@pytest.mark.parametrize("empty", ["graph", "script", "graph and script"])
def test_sweep_verdict_rejects_empty_compounds(tmp_path, monkeypatch, empty):
    import cadquery as cq

    import graph_census.sweep as runner

    plate = cq.Workplane().box(4, 3, 2).val()

    def shape(path, values, part):
        side = "script" if Path(path).name == "main.py" else "graph"
        if values["width"] == 20 and side in empty:
            return cq.Compound.makeCompound([])
        return plate

    monkeypatch.setattr(runner, "_shape", shape)
    report = sweep(commons(tmp_path), samples=0)
    assert not report.ok and (report.compared, report.both_fail) == (5, 0)
    problem, = report.failures
    assert (problem.mode, problem.part, problem.label) == ("plate", "plate", "width=20")
    assert problem.params == {"width": 20, "bore": 6}
    assert problem.detail == f"empty solid from {empty}"


@pytest.mark.parametrize("where", ["cut", "export", "no verdict"])
def test_sweep_verdict_keeps_the_failed_setting_and_continues(tmp_path, monkeypatch, where):
    import graph_census.sweep as runner

    measured = []

    def compare(script, graph):
        measured.append(script)
        if script == 20:
            if where == "cut":
                raise ValueError("Null TopoDS_Shape object")
            if where == "no verdict":
                return None
        return 0.0, []

    def export(shape, path):
        if where == "export" and shape == 20:
            raise ValueError("empty export")
        return path

    monkeypatch.setattr(runner, "_shape", lambda path, values, part: values["width"])
    monkeypatch.setattr(runner, "compare_solids", compare)
    monkeypatch.setattr(runner, "_exported", export)
    monkeypatch.setattr(runner, "mesh_problem", lambda stl: None)
    report = sweep(commons(tmp_path), samples=0)
    assert not report.ok and (report.compared, report.both_fail) == (5, 0)
    assert measured == [40, 20, 60, 40, 40]
    problem, = report.failures
    assert (problem.label, problem.params) == ("width=20", {"width": 20, "bore": 6})
    reason = {"cut": "ValueError: Null TopoDS_Shape object", "export": "ValueError: empty export",
              "no verdict": "no verdict"}[where]
    assert reason in problem.detail


@pytest.mark.parametrize("source", ["main.py", "main.scad"])
def test_sweep_verdict_counts_two_build_exceptions_separately(tmp_path, monkeypatch, source):
    import graph_census.sweep as runner

    def broken(*args):
        raise ValueError("cannot build")

    monkeypatch.setattr(runner, "_shape", broken)
    monkeypatch.setattr(runner, "_openscad", broken)
    report = runner.SweepReport("plate")
    runner._one(report, "plate", "plate", "defaults", {}, Path(source), Path("graph.py"),
                0, tmp_path, [])
    assert not report.ok and not report.failures
    assert (report.compared, report.both_fail) == (0, 1)


def test_sweep_verdict_does_not_unpack_facets_for_an_empty_graph(tmp_path, monkeypatch):
    import graph_census.sweep as runner

    monkeypatch.setattr(runner, "_shape", lambda *args: None)
    monkeypatch.setattr(runner, "_openscad", lambda *args: object())
    report = runner.SweepReport("plate")
    runner._one(report, "plate", "plate", "defaults", {}, Path("main.scad"), Path("graph.py"),
                0, tmp_path, [])
    assert not report.ok and (report.compared, report.both_fail) == (1, 0)
    problem, = report.failures
    assert problem.detail == "empty solid from graph"


def test_a_forgotten_clamp_passes_at_the_defaults_and_fails_the_sweep(tmp_path):
    """Why a sweep exists: this graph agrees at the defaults, where a parity check looks."""
    pytest.importorskip("cadquery")
    graph = changed(lambda g: g["derived"][0].update(expr="bore"))
    report = sweep(commons(tmp_path, graph=graph), samples=0)
    assert [f.label for f in report.failures] == ["bore=30"]
    assert "volume differs" in report.failures[0].detail


def test_settings_the_cartridge_refuses_are_counted_and_not_compared(tmp_path):
    pytest.importorskip("cadquery")
    report = sweep(commons(tmp_path, edit=lambda m: m.update(constraints=[
        {"rule": "bore < 20", "severity": "error", "message": {"en": "Too wide"}}])), samples=0)
    assert report.ok, report.failures
    assert (report.compared, report.refused) == (4, 1)


def test_two_bodies_that_touch_along_a_line_are_not_printable(tmp_path):
    cq = pytest.importorskip("cadquery")
    box = cq.Workplane().box(10, 10, 10)
    corner = box.union(box.translate((10, 10, 0)))
    assert "non-manifold" in mesh_problem(_exported(corner, tmp_path / "corner.stl"))
    assert mesh_problem(_exported(box, tmp_path / "box.stl")) is None


@pytest.mark.parametrize("script_too", [False, True])
def test_a_mesh_only_the_graph_breaks_fails_the_sweep(tmp_path, monkeypatch, script_too):
    """Equal solids with an open mesh: the graph's fault, unless the script's is open as well."""
    pytest.importorskip("cadquery")
    broken = {"graph.stl", "script.stl"} if script_too else {"graph.stl"}
    monkeypatch.setattr("graph_census.sweep.mesh_problem",
                        lambda stl: "not watertight" if stl.name in broken else None)
    report = sweep(commons(tmp_path), samples=0)
    assert report.ok is script_too
    assert all("only the graph's mesh is unprintable" in f.detail for f in report.failures)


def test_no_graph_beside_a_script_is_not_a_pass(tmp_path):
    report = sweep(commons(tmp_path, edit=lambda m: m["modes"][0].pop("graph_file")), samples=0)
    assert report.compared == 0 and not report.ok


def test_census_obeys_the_saved_solid_graph_byte_limit(tmp_path):
    from y4d_spec.graph.graph_engine import MAX_GRAPH_BYTES

    folder = commons(tmp_path)
    graph = folder / "plate.graph.json"
    graph.write_bytes(graph.read_bytes().ljust(MAX_GRAPH_BYTES, b" "))
    assert only(tmp_path).status == "native"
    graph.write_bytes(graph.read_bytes() + b" ")
    row = only(tmp_path)
    assert row.status == "broken"
    assert "bytes" in " ".join(row.modes[0].reasons)
