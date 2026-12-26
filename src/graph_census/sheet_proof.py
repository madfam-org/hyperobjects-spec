"""Compare saved sheet graphs with their scripts on two independent sweeps.

Run from a trusted, offline environment. The only output is JSON Lines on stdout.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import tempfile
from pathlib import Path

import hyperobject_graph as core

from . import sheet_sweep
from .sheet_inputs import Project, digest, local_bytes, parsed
from .sweep import settings


def _encode(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


class Platform:
    """Read the supplied Pliego node pack. The shared core validates before transpiling."""

    kernel = "sheet"
    name = "pliego-sheet"
    output_types = frozenset({"model"})
    socket_types = frozenset({"sheet", "model"})
    fan_out = {}
    script = None
    embedded_scripts = False

    def __init__(self, engine, runner, materials: Path):
        self.engine = engine
        self.runner = runner
        self.materials = materials
        catalog = engine.graph_catalogue.catalogue()
        if catalog["kernel"] != self.kernel:
            raise ValueError("expected the Pliego sheet catalogue")
        self.version = catalog["version"]
        self.catalogue_sha256 = digest(_encode(catalog))
        self.nodes, self.kinds = core.catalogue_from_json(catalog)
        self.reserved_identifiers = engine.graph_values.RESERVED

    def catalogue(self):
        return self.nodes

    def param_kinds(self):
        return self.kinds

    def transpile(self, pack_doc, bindings, source_name):
        return self.engine.transpile(pack_doc, bindings, source_name)


def platform(root: Path) -> Platform:
    """Use the indicated kernel, runner, engine and stock directory together."""
    root = root.resolve()
    kernel = root / "packages/kernel/src"
    engine = root / "apps/api/services/engine"
    materials = root / "materials"
    if not (kernel / "pliego").is_dir() or not engine.is_dir() or not materials.is_dir():
        raise ValueError("incomplete Pliego checkout")
    sys.path.insert(0, str(kernel))
    run = sheet_sweep.runner(root)
    import graph_engine
    import pliego

    sources = [(pliego, kernel), (graph_engine, engine), (run, engine),
               (graph_engine.graph_catalogue, engine), (graph_engine.graph_values, engine)]
    for module, parent in sources:
        if not Path(module.__file__).resolve().is_relative_to(parent):
            raise ValueError("mixing Pliego checkouts is not supported")
    return Platform(graph_engine, run, materials)


def _load(runtime: Platform, project: Project, mode: dict, graphs: Path):
    name = project.filename(mode)
    raw = local_bytes(graphs, name)
    doc = parsed(raw)
    project.validate_graph(doc, mode)
    program = core.transpile(doc, runtime, source_name=name,
                             parameters=project.manifest["parameters"])
    return mode, digest(raw), program.encode()


def _prove(runtime, project, loaded, seeds, samples):
    mode, graph_digest, program = loaded
    script = project.scripts[mode.get("script_file", "main.py")]
    row = {
        "slug": project.folder.name, "mode": mode["id"],
        "scope": "proof" if samples >= 200 else "smoke",
        "manifest_sha256": digest(project.raw), "source_sha256": digest(script),
        "graph_sha256": graph_digest, "program_sha256": digest(program),
        "catalogue_sha256": runtime.catalogue_sha256, "core": core.CORE_VERSION,
        "engine": runtime.engine.ENGINE_VERSION, "pack": runtime.version, "sweeps": [],
    }
    # Compare snapshots. A modified checkout between seeds cannot change either operand.
    with tempfile.TemporaryDirectory() as temp, open(os.devnull, "w") as sink:
        original, generated = Path(temp) / "oracle.py", Path(temp) / "generated.py"
        original.write_bytes(script)
        generated.write_bytes(program)
        for seed in seeds:
            cases = list(settings(project.manifest, mode["id"], samples, str(seed)))
            drawn = sum(label.startswith("random ") for label, _ in cases)
            if not drawn:
                raise ValueError(f"{mode['id']}: no distinct seeded settings")
            with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                verdict = sheet_sweep.sweep(
                    runtime.runner, original, generated, mode["id"], cases, str(runtime.materials),
                    project.folder.name, stop_at=1, sheets=mode["sheets"])
            if not verdict.same or verdict.settings != len(cases):
                reason = verdict.differ[0][0] if verdict.differ else "incomplete or all refused"
                raise ValueError(f"{mode['id']}, seed {seed}: {reason}")
            row["sweeps"].append({
                "seed": seed, "requested": samples, "random": drawn,
                "settings": verdict.settings, "settings_sha256": digest(_encode(cases)),
                "refused": verdict.refused, "rendered": verdict.settings - verdict.refused,
            })
    return {**row, "status": "equal"}


def _sampling(seeds, samples):
    if len(seeds) != 2 or len(set(seeds)) != 2 or samples < 1:
        raise ValueError("supply two different seeds and a positive sample count")


def check(runtime: Platform, folder: Path, graphs: Path, seeds, samples: int = 200) -> list[dict]:
    """Return a receipt only after all modes and both seeds succeed for a cartridge."""
    _sampling(seeds, samples)
    project = Project.read(folder)
    loaded = [_load(runtime, project, mode, graphs) for mode in project.manifest["modes"]]
    return [_prove(runtime, project, item, seeds, samples) for item in loaded]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cartridges", nargs="+", type=Path)
    parser.add_argument("--pliego", type=Path, required=True)
    parser.add_argument("--graphs", type=Path, required=True, help="saved <slug>.<mode>.json")
    parser.add_argument("--seed", action="append", type=int, required=True, help="give twice")
    parser.add_argument("--samples", type=int, default=200,
                        help="draws per seed, before de-duplication")
    args = parser.parse_args(argv)
    try:
        _sampling(args.seed, args.samples)
        if len({p.name for p in args.cartridges}) != len(args.cartridges):
            raise ValueError("duplicate cartridge slug")
        runtime = platform(args.pliego)
    except (ValueError, ImportError, OSError) as exc:
        parser.error(str(exc))
    failed = False
    for folder in args.cartridges:
        try:
            rows = check(runtime, folder, args.graphs, args.seed, args.samples)
        except Exception as exc:  # noqa: BLE001 - keep checking the rest of the batch
            rows = [{"slug": folder.name, "status": "failed", "error": str(exc)[:300]}]
            failed = True
        for row in rows:
            print(_encode(row).decode(), flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
