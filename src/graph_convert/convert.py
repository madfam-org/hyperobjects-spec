"""From a cartridge directory to a graph document, or the reason there is none."""

from __future__ import annotations

import json
from pathlib import Path

from graph_census.sweep import settings as sweep_settings
from y4d_spec.constraint_dialect import broken_constraints
from y4d_spec.solid_pack import RESERVED, SOLID_PACK

from .emit import document
from .shapes import Canvas
from .symbolic import Tracer, Unsupported
from .trace import compile_script, settings_of, trace_part

SAMPLES = 400


def samples_of(manifest: dict) -> list[dict]:
    hard = {**manifest, "constraints": [
        c for c in manifest.get("constraints") or [] if c.get("severity", "error") == "error"]}
    out = []
    for mode in manifest["modes"]:
        out += [v for _, v in sweep_settings(manifest, mode["id"], SAMPLES, "convert")
                if not broken_constraints(hard, v)]
    return out


def convert(directory: Path) -> tuple[dict, set[str]]:
    """(the graph document, what it needs that the solid pack does not have yet)."""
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
    doc, functions = document(outputs, declared, title, RESERVED, label)
    return doc, {f"function {f}" for f in functions} | _missing(doc)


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


def label(node, stem: str, kind: str) -> dict:
    words = stem.replace("_", " ").strip()
    return {"en": words[:1].upper() + words[1:]}
