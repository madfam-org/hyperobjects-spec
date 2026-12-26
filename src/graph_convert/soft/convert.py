"""From a garment's directory to its graph documents, or the reason there is none."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from fc_spec.soft_pack import RESERVED
from graph_census.soft_sweep import hard_constraints
from graph_census.soft_sweep import settings as sweep_settings
from y4d_spec.constraint_dialect import broken_constraints

from ..symbolic import Unsupported
from .emit import document, piece_names
from .recorder import Recorder, Restart
from .trace import compile_script, settings_of, trace
from .words import Labels

SAMPLES = 400
#: How often a repeated thing may turn out to need taking one at a time.
MOST_TRIES = 40


def samples_of(manifest: dict, mode: str) -> list[dict]:
    hard = hard_constraints(manifest)
    return [v for _, v in sweep_settings(manifest, mode, SAMPLES, "convert")
            if not broken_constraints(hard, v)]


@dataclass
class Converted:
    """What came of one garment."""

    #: File name → graph document.
    graphs: dict[str, dict] = field(default_factory=dict)
    #: Mode → the file its graph is in. Modes that draw some of the same pieces share one.
    modes: dict[str, str] = field(default_factory=dict)
    #: Mode → the settings it offers that change nothing its graph draws.
    idle: dict[str, list[str]] = field(default_factory=dict)


def _traced(code, manifest: dict, mode: str | None, samples: list[dict]):
    """``(finish, pieces)``: what writes the document, and the pieces it will draw."""
    r = Recorder(len(samples))
    settings, declared = settings_of(r, manifest, samples)

    pattern = trace(code, r, settings, mode)

    def finish(title: str, sets=(), sum_all=False, pattern=pattern):
        for _ in range(MOST_TRIES):
            pattern = pattern or trace(code, r, settings, mode)
            try:
                return document(r, pattern, declared, settings["__flags__"], title, RESERVED,
                                Labels(manifest), sets, sum_all)
            except Restart:
                pattern = None
        raise Unsupported("repeated things that depend on each other")
    return finish, piece_names(pattern)


#: How the modes of a garment share a graph, in the order to try: one graph, counting the cloth
#: of the pieces a mode draws; one graph, counting all of it; a graph for each mode.
WAYS = ("drawn", "all", "apart")


def convert(directory: Path, way: str = WAYS[0]) -> Converted:
    """The graphs of one garment, its modes sharing one in one of the ``WAYS``."""
    directory = Path(directory)
    manifest = json.loads((directory / "project.json").read_text(encoding="utf-8"))
    modes = manifest["modes"]
    out, traced = Converted(), {}
    for mode in modes:
        samples = samples_of(manifest, mode["id"])
        if not samples:
            raise Unsupported("no setting the cartridge accepts")
        traced[mode["id"]] = _traced(compile_script(directory / mode["script_file"]), manifest,
                                     mode["id"] if len(modes) > 1 else None, samples)
        if not traced[mode["id"]][1]:
            raise Unsupported(f"mode {mode['id']!r}: the script draws nothing")
    title = manifest["project"]["name"]
    pieces = {m: names for m, (_, names) in traced.items()}
    widest = max(pieces, key=lambda m: len(pieces[m]))
    scripts = {m["script_file"] for m in modes}
    if len(modes) == 1 or way != "apart" and len(scripts) == 1 \
            and all(set(p) <= set(pieces[widest]) for p in pieces.values()):
        name = f"{directory.name}.graph.json"
        sets = [[m, p] for m, p in pieces.items() if m != widest] if len(modes) > 1 else []
        out.graphs[name] = traced[widest][0](title, sets, bool(sets) and way == "all")
        out.modes = dict.fromkeys(pieces, name)
    else:
        for mode in modes:
            name = f"{directory.name}-{mode['id']}.graph.json"
            label = mode.get("label") or mode["id"]
            label = label if isinstance(label, str) else label["en"]
            out.graphs[name] = traced[mode["id"]][0](f"{title}: {label}", (), True)
            out.modes[mode["id"]] = name
    out.idle = _idle(manifest, out)
    return out


def _idle(manifest: dict, made: Converted) -> dict[str, list[str]]:
    """Settings a mode offers and no formula of its graph reads."""
    found = {}
    for mode, name in made.modes.items():
        offered = [p["id"] for p in manifest.get("parameters") or []
                   if p["id"] != "target_piece" and mode in (p.get("modes") or [mode])]
        idle = [p for p in offered if p not in made.graphs[name]["parameters"]]
        if idle:
            found[mode] = idle
    return found


__all__ = ["WAYS", "Converted", "convert", "samples_of"]
