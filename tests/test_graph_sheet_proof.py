"""Saved sheet proof boundaries. Exercise the runner interface without a platform checkout."""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from graph_census import sheet_sweep as sweep

FIXTURE = Path(__file__).parent / "fixtures/sheet/valley-fold"


def test_comparison_is_finite_and_does_not_reorder_inputs():
    original = {"pliego:sequence": {"steps": [{"release": ["b", "a"]}]}}
    copy_of_original = copy.deepcopy(original)
    other = {"pliego:sequence": {"steps": [{"release": ["a", "b"]}]}}
    assert sweep.compared(original, other) is None
    assert original == copy_of_original
    for bad in (float("nan"), float("inf"), -float("inf")):
        assert sweep.difference([bad], [bad])
    assert sweep.difference([True], [1])
    assert sweep.difference([[1]], [[1.000001]]) is None
    assert sweep.difference([[1]], [[1.01]])


@pytest.fixture
def proof():
    from graph_census import sheet_proof
    return sheet_proof


@pytest.fixture
def cartridge(tmp_path):
    return shutil.copytree(FIXTURE, tmp_path / FIXTURE.name)


class Refusal(Exception):
    def __init__(self, kind, detail):
        super().__init__(detail)
        self.kind, self.detail = kind, detail


class Render:
    """A paired result from the Pliego runner, including its verification diagnostics."""

    def __init__(self, doc, faults):
        self.doc, self.faults = doc, faults

    def to_json(self):
        return json.dumps(self.doc)

    def verify(self):
        return self.faults


class Runner:
    CartridgeError = Refusal

    def __init__(self):
        self.calls = []
        self.mutate = lambda generated, n, doc, faults: None

    def execute(self, path, values, meta, materials):
        program = Path(path).read_bytes()
        generated = program == b"generated"
        if not generated:
            assert program == (FIXTURE / "main.py").read_bytes()
        self.calls.append((generated, meta["mode"], values))
        doc = {"pliego:sheets": [{"id": "square"}], "vertices_coords": [[1.0, 0]],
               "pliego:meta": {"min_feature_mm": 1, "digest": str(generated)}}
        faults = []
        self.mutate(generated, (len(self.calls) - 1) // 2, doc, faults)
        return None, Render(doc, faults)


@pytest.fixture
def runtime(proof, tmp_path):
    # A public sheet catalogue with one model-producing operation.
    def catalogue():
        scale = {"kind": "float", "default": 1.0, "expr": True}
        node = {"output": "model", "inputs": {}, "params": {"scale": scale}}
        return {"version": "1.0", "kernel": "sheet", "param_kinds": {"float": {"expr": True}},
                "nodes": {"assemble": node}}

    engine = SimpleNamespace(graph_catalogue=SimpleNamespace(catalogue=catalogue),
                             graph_values=SimpleNamespace(RESERVED=frozenset()),
                             ENGINE_VERSION="1.0", transpile=lambda *args: "generated")
    return proof.Platform(engine, Runner(), tmp_path)


@pytest.fixture
def saved(tmp_path, cartridge, proof):
    from graph_census.sheet_inputs import Project

    folder = tmp_path / "saved"
    folder.mkdir()
    project = Project.read(cartridge)
    mode = project.manifest["modes"][0]
    graph = {"version": "1.2", "kernel": "sheet", "units": "mm",
             "nodes": [{"id": "model", "type": "assemble"}], "outputs": {"square": "model"}}
    project.stamp(graph, mode, [])
    path = folder / "valley-fold.default.json"
    path.write_text(json.dumps(graph))
    return path


def test_replays_the_same_bytes_twice_without_drafting(proof, runtime, cartridge, saved):
    before = saved.read_bytes()
    first, = proof.check(runtime, cartridge, saved.parent, (123, 456), 200)
    again, = proof.check(runtime, cartridge, saved.parent, (123, 456), 200)
    assert first == again
    assert saved.read_bytes() == before
    assert list(saved.parent.iterdir()) == [saved]
    assert first["status"] == "equal" and first["scope"] == "proof"
    assert first["graph_sha256"] == hashlib.sha256(before).hexdigest()
    assert first["program_sha256"] == hashlib.sha256(b"generated").hexdigest()
    source = (cartridge / "main.py").read_bytes()
    manifest = (cartridge / "project.json").read_bytes()
    assert first["source_sha256"] == hashlib.sha256(source).hexdigest()
    assert first["manifest_sha256"] == hashlib.sha256(manifest).hexdigest()
    a, b = first["sweeps"]
    assert [a["seed"], b["seed"]] == [123, 456]
    assert a["settings_sha256"] != b["settings_sha256"]
    # The shared sampler de-duplicates reachable settings. Never count a draw twice.
    for row in (a, b):
        assert row["requested"] == 200 and 0 < row["random"] < 200
        assert row["refused"] == 0 and row["settings"] > row["random"]
    assert len(runtime.runner.calls) == 4 * (a["settings"] + b["settings"])


@pytest.mark.parametrize("kind", ["missing", "link", "duplicate-key", "invalid-json", "extra-mode",
                                   "wrong-mode", "wrong-output", "wrong-kernel", "invalid-node",
                                   "script", "script-link", "manifest", "incomplete", "no-origin"])
def test_rejects_unbound_or_invalid_inputs_before_rendering(proof, runtime, cartridge, saved, kind):
    graph = json.loads(saved.read_bytes())
    if kind == "missing":
        saved.unlink()
    elif kind == "link":
        saved.symlink_to(saved.rename(saved.with_suffix(".other")))
    elif kind == "duplicate-key":
        saved.write_text('{"kernel":"sheet",' + json.dumps(graph)[1:])
    elif kind == "invalid-json":
        saved.write_text('{"v": NaN}')
    elif kind == "script-link":
        script = cartridge / "main.py"
        script.symlink_to(script.rename(cartridge / "other.py"))
    elif kind in ("script", "manifest"):
        f = cartridge / ("main.py" if kind == "script" else "project.json")
        f.write_bytes(f.read_bytes() + b"\n")
    elif kind == "extra-mode":
        f = cartridge / "project.json"
        m = json.loads(f.read_bytes())
        m["modes"].append(m["modes"][0])
        f.write_text(json.dumps(m))
    else:
        if kind == "wrong-mode":
            graph["meta"]["sheet"]["mode"] = "other"
        elif kind == "wrong-output":
            graph["outputs"] = {"extra": "model"}
        elif kind == "wrong-kernel":
            graph["kernel"] = "soft"
        elif kind == "invalid-node":
            graph["nodes"][0]["type"] = "missing_operation"
        elif kind == "incomplete":
            graph["meta"]["sheet"]["gaps"] = 1
        elif kind == "no-origin":
            del graph["provenance"]
        saved.write_text(json.dumps(graph))
    with pytest.raises((ValueError, OSError)):
        proof.check(runtime, cartridge, saved.parent, (11, 12), 4)
    assert not runtime.runner.calls


@pytest.mark.parametrize("case", ["one-sided", "new-fault", "lost-fault", "stock", "all-refused",
                                  "assembly", "unknown-sheet", "non-finite", "control"])
def test_rejects_mismatches_and_runtime_failures(proof, runtime, cartridge, saved, case):
    def change(generated, n, doc, faults):
        if case == "stock":
            raise Refusal("stock", "missing material")
        if case == "all-refused" or case == "one-sided" and generated:
            raise Refusal("cartridge", "ValueError: unavailable")
        if case == "new-fault" and generated or case == "lost-fault" and not generated:
            faults.append({"kind": "drift", "level": "warning"})
        if case == "assembly" and generated:
            doc["pliego:joins"] = [{"id": "new-join"}]
        if case == "unknown-sheet":
            doc["pliego:sheets"] = [{"id": "elsewhere"}]
        if case == "non-finite":
            doc["vertices_coords"][0][0] = float("nan")
        if case == "control" and generated:
            doc["pliego:meta"]["min_feature_mm"] = 2

    runtime.runner.mutate = change
    with pytest.raises(ValueError):
        proof.check(runtime, cartridge, saved.parent, (11, 12), 3)


def test_distinguishes_a_joint_value_refusal_from_a_render(proof, runtime, cartridge, saved):
    def reject_default(_generated, n, _doc, _faults):
        if n == 0:
            raise Refusal("cartridge", "ValueError: out of range")

    runtime.runner.mutate = reject_default
    row, = proof.check(runtime, cartridge, saved.parent, (11, 12), 3)
    assert row["scope"] == "smoke"
    assert [s["refused"] for s in row["sweeps"]] == [1, 0]


@pytest.mark.parametrize("seeds,count", [((7,), 4), ((7, 7), 4), ((7, 8, 9), 4), ((7, 8), 0)])
def test_two_independent_nonempty_sweeps_required(proof, runtime, cartridge, saved, seeds, count):
    with pytest.raises(ValueError):
        proof.check(runtime, cartridge, saved.parent, seeds, count)
    assert not runtime.runner.calls


def test_cli_requires_every_mode(proof, runtime, cartridge, saved, monkeypatch, capsys):
    from graph_census.sheet_inputs import Project

    p = cartridge / "project.json"
    m = json.loads(p.read_bytes())
    m["modes"].append({**m["modes"][0], "id": "other"})
    p.write_text(json.dumps(m))
    graph = json.loads(saved.read_bytes())
    Project.read(cartridge).stamp(graph, m["modes"][0], [])
    saved.write_text(json.dumps(graph))
    monkeypatch.setattr(proof, "platform", lambda root: runtime)
    args = [str(cartridge), "--pliego", ".", "--graphs", str(saved.parent),
            "--samples", "3", "--seed", "1", "--seed", "2"]
    assert proof.main(args) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"
    assert not runtime.runner.calls
    graph = json.loads(saved.read_bytes())
    Project.read(cartridge).stamp(graph, m["modes"][1], [])
    (saved.parent / "valley-fold.other.json").write_text(json.dumps(graph))
    assert proof.main(args) == 0
    rows = list(map(json.loads, capsys.readouterr().out.splitlines()))
    assert [row["mode"] for row in rows] == ["default", "other"]
    assert {mode for _, mode, _ in runtime.runner.calls} == {"default", "other"}


def test_rejects_graph_default_drift_before_the_sampler_overrides_it(
    proof, runtime, cartridge, saved,
):
    graph = json.loads(saved.read_bytes())
    graph["parameters"] = {"size": {"default": 111.0}}
    graph["nodes"][0]["params"] = {"scale": {"expr": "size"}}
    saved.write_text(json.dumps(graph))
    with pytest.raises(ValueError, match="default"):
        proof.check(runtime, cartridge, saved.parent, (17, 23), 2)
    assert not runtime.runner.calls


def test_a_sampling_run_cannot_count_only_fixed_cases(
    proof, runtime, cartridge, saved, monkeypatch,
):
    monkeypatch.setattr(proof, "settings", lambda *_: iter([("defaults", {})]))
    with pytest.raises(ValueError, match="seeded"):
        proof.check(runtime, cartridge, saved.parent, (17, 23), 2)
    assert not runtime.runner.calls


def test_early_success_cannot_hide_a_difference_on_the_second_seed(
    proof, runtime, cartridge, saved,
):
    manifest = json.loads((cartridge / "project.json").read_bytes())
    first_size = len(list(proof.settings(manifest, "default", 2, "17")))

    def last_failure(generated, n, doc, _faults):
        if generated and n == first_size:
            doc["pliego:artwork"] = [{"id": "extra"}]

    runtime.runner.mutate = last_failure
    with pytest.raises(ValueError, match="seed 23"):
        proof.check(runtime, cartridge, saved.parent, (17, 23), 2)


def test_changed_binding_requires_fresh_proof(
    proof, runtime, cartridge, saved,
):
    graph = json.loads(saved.read_bytes())
    graph["provenance"]["sources"][0]["path"] = "other.py"
    saved.write_text(json.dumps(graph))
    with pytest.raises(ValueError, match="oracle"):
        proof.check(runtime, cartridge, saved.parent, (17, 23), 2)
    assert not runtime.runner.calls


def test_both_programs_receive_the_platforms_cartridge_mode_and_params(
    proof, runtime, cartridge, saved, monkeypatch,
):
    """The Pliego runner stamps the request over any partial metadata a builder supplied."""
    execute = runtime.runner.execute
    stamps = []

    def run(path, values, meta, materials):
        stamps.append(meta)
        _, rendered = execute(path, values, meta, materials)
        if Path(path).name == "oracle.py":
            rendered.doc["pliego:meta"].update(cartridge="built-in", params={"size": 0})
        rendered.doc["pliego:meta"].update(meta)
        return None, rendered

    monkeypatch.setattr(runtime.runner, "execute", run)
    row, = proof.check(runtime, cartridge, saved.parent, (17, 23), 3)
    assert row["status"] == "equal"
    assert len(stamps) == 2 * sum(s["settings"] for s in row["sweeps"])
    for stamp, (_, mode, values) in zip(stamps, runtime.runner.calls, strict=True):
        assert stamp == {"cartridge": cartridge.name, "mode": mode, "params": values}


def test_an_unrelated_graph_value_error_cannot_match_a_script_refusal(
    proof, runtime, cartridge, saved,
):
    def reject_default(generated, n, _doc, _faults):
        if n == 0:
            reason = "the formula is not a finite number" if generated else "outside fold range"
            raise Refusal("cartridge", f"ValueError: {reason}")

    runtime.runner.mutate = reject_default
    with pytest.raises(ValueError, match="seed 11: defaults"):
        proof.check(runtime, cartridge, saved.parent, (11, 12), 3)
    assert len(runtime.runner.calls) == 2

    # The exploratory judge retains its historical paired-refusal count.
    runtime.runner.calls.clear()
    program = saved.parent / "program.py"
    program.write_bytes(b"generated")
    result = sweep.sweep(runtime.runner, cartridge / "main.py", program, "default",
                         [("refusal", {}), ("success", {})], "")
    assert result.same and result.refused == 1 and result.settings == 2
