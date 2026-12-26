"""From a cartridge directory to a graph document, or the reason there is none."""

from __future__ import annotations

import json
from pathlib import Path

from graph_census.sweep import settings as sweep_settings
from hyperobject_graph.expression import FUNCTIONS
from y4d_spec.constraint_dialect import broken_constraints
from y4d_spec.solid_pack import RESERVED, SOLID_PACK

from .emit import document
from .shapes import Canvas
from .symbolic import Tracer, Unsupported
from .trace import compile_script, settings_of, trace_part
from .words import Labels, part_names

SAMPLES = 400


def samples_of(manifest: dict) -> list[dict]:
    hard = {**manifest, "constraints": [
        c for c in manifest.get("constraints") or [] if c.get("severity", "error") == "error"]}
    out = []
    for mode in manifest["modes"]:
        out += [v for _, v in sweep_settings(manifest, mode["id"], SAMPLES, "convert")
                if not broken_constraints(hard, v)]
    return _worded(manifest, out)


#: What a visitor may type, so a script that reads a text's length is seen to branch on it.
_TYPED = ("", " ", "A", "Ñu 7", " Taller 12 ", "A longer line of words", "W" * 30)


def _worded(manifest, samples):
    names = [p["id"] for p in manifest.get("parameters") or [] if isinstance(
        p.get("default"), str) and not (p.get("options") or p.get("enum"))
        and p["id"] != "target_part"]
    return [{**s, **{n: _TYPED[(at + k) % len(_TYPED)] for k, n in enumerate(names)}}
            if at % 2 and names else s for at, s in enumerate(samples)]


def convert(directory: Path, bound: dict | None = None) -> tuple[dict, set[str]]:
    """(the graph document, what it needs that the solid pack does not have yet).

    ``bound`` receives the settings the manifest must bind to a node by name: a text a
    visitor types reaches its node through the manifest and never through a formula.
    """
    directory = Path(directory)
    manifest = json.loads((directory / "project.json").read_text(encoding="utf-8"))
    samples = samples_of(manifest)
    if not samples:
        raise Unsupported("no setting the cartridge accepts")
    tracer = Tracer(len(samples))
    canvas = Canvas(tracer)
    values, declared = settings_of(tracer, manifest, samples)
    outputs, code = {}, {}
    for mode in manifest["modes"]:
        source = mode.get("cq_file") or ""
        if not source.endswith((".py", ".cq")):
            raise Unsupported("no CadQuery script")
        if source not in code:
            code[source] = compile_script(directory / source)
        for part in mode["parts"]:
            if part not in outputs:
                outputs[part] = trace_part(code[source], tracer, canvas, values, part)
    title = f"{(manifest.get('project') or {}).get('name') or directory.name}"
    labels = Labels(part_names(manifest))
    doc, functions, words = document(outputs, declared, title, RESERVED, labels)
    if bound is not None:
        bound.update(words)
    lost = _lost(manifest, doc) - set(words)
    if lost:
        raise Unsupported(f"a setting the graph lost: {', '.join(sorted(lost))}")
    return doc, {f"function {f}" for f in functions - set(FUNCTIONS)} | _missing(doc)


def _lost(manifest: dict, doc: dict) -> set[str]:
    """Settings a mode offers that no formula reads: a dead control, or a branch missed."""
    out = set()
    for mode in manifest["modes"]:
        for p in manifest.get("parameters") or []:
            scope = p.get("modes") or p.get("visible_in_modes")
            if p["id"] not in ("target_part", "fn") and not p.get("intentionally_unused") \
                    and (not scope or mode["id"] in scope):
                out.add(p["id"])
    return out - set(doc["parameters"])


def _missing(doc: dict) -> set[str]:
    catalogue, out = SOLID_PACK.catalogue(), set()
    for node in doc["nodes"]:
        spec = catalogue.get(node["type"])
        if spec is None:
            out.add(f"node {node['type']}")
            continue
        out |= {f"{node['type']}.{name}" for name in node.get("params", {})
                if name not in spec.params}
    return out
