"""From a garment's directory to its graph documents, or the reason there is none."""

from __future__ import annotations

import json
from pathlib import Path

from fc_spec.soft_pack import RESERVED
from graph_census.sweep import settings as sweep_settings
from y4d_spec.constraint_dialect import broken_constraints

from ..symbolic import Unsupported
from .emit import document
from .recorder import Recorder, Restart
from .trace import compile_script, settings_of, trace
from .words import Labels

SAMPLES = 400
#: How often a repeated thing may turn out to need taking one at a time.
MOST_TRIES = 40


def samples_of(manifest: dict, mode: str) -> list[dict]:
    hard = {**manifest, "constraints": [
        c for c in manifest.get("constraints") or [] if c.get("severity", "error") == "error"]}
    return [v for _, v in sweep_settings(manifest, mode, SAMPLES, "convert")
            if not broken_constraints(hard, v)]


def graph_name(slug: str, manifest: dict, mode: str) -> str:
    """One graph for each way a garment is cut; most garments have only one."""
    return f"{slug}.graph.json" if len(manifest["modes"]) == 1 else f"{slug}-{mode}.graph.json"


def convert(directory: Path) -> dict[str, dict]:
    """The graph document of each mode, by the name its file should have."""
    directory = Path(directory)
    manifest = json.loads((directory / "project.json").read_text(encoding="utf-8"))
    modes = [m["id"] for m in manifest["modes"]]
    out = {}
    for mode in manifest["modes"]:
        code = compile_script(directory / mode["script_file"])
        samples = samples_of(manifest, mode["id"])
        if not samples:
            raise Unsupported("no setting the cartridge accepts")
        r = Recorder(len(samples))
        settings, declared = settings_of(r, manifest, samples)
        for _ in range(MOST_TRIES):
            pattern = trace(code, r, settings, mode["id"] if len(modes) > 1 else None)
            try:
                doc = document(r, pattern, declared, settings["__flags__"], _title(manifest, mode),
                               RESERVED, Labels(manifest))
                break
            except Restart:
                continue
        else:
            raise Unsupported("repeated things that depend on each other")
        out[graph_name(directory.name, manifest, mode["id"])] = doc
    lost = _lost(manifest, out.values())
    if lost:
        raise Unsupported(f"a setting the graph lost: {', '.join(sorted(lost))}")
    return out


def _title(manifest, mode) -> str:
    title = manifest["project"]["name"]
    if len(manifest["modes"]) == 1:
        return title
    label = mode.get("label") or mode["id"]
    return f"{title}: {label if isinstance(label, str) else label['en']}"


def _lost(manifest: dict, docs) -> set[str]:
    """Settings no formula reads: a dead control, or a branch missed."""
    offered = {p["id"] for p in manifest.get("parameters") or [] if p["id"] != "target_piece"}
    return offered - {name for doc in docs for name in doc["parameters"]}


__all__ = ["convert", "graph_name", "samples_of"]
