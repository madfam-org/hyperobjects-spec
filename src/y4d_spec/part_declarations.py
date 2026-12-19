"""What every part-declaration vocabulary of the solid commons shares.

A manifest can declare what some of its parts ARE, beyond their shape: which part of a
handheld is a button (``y4d_spec.device``), which part of an instrument is a string or a
key (``y4d_spec.instrument``). Each vocabulary owns its block, its roles and its rules.
They read the manifest the same way, and that way lives here once:

* the modes, the parts a mode lists, and every parameter point a render run visits (each
  mode at its defaults, each preset in its mode);
* ``{"expr": ...}`` numbers and ``present_when``, in the graph core's expression dialect,
  over the parameters whose default is a number or a boolean;
* the graph a mode names, read without ever leaving the cartridge's directory;
* the distance between two bounding boxes, which is all a render records of where a part
  is.

Nothing here knows a role, and nothing here reports a finding.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import hyperobject_graph as core

__all__ = [
    "GRAPH_FILE_SUFFIX",
    "axis",
    "env",
    "gap",
    "graph_names",
    "is_expr",
    "mode_parts",
    "modes",
    "number",
    "overlap",
    "parse",
    "points",
    "present",
    "preset_values",
    "read_graph",
    "scope",
    "structure_entries",
    "value",
    "where",
]

GRAPH_FILE_SUFFIX = ".graph.json"
_AXES = {"x": 0, "y": 1, "z": 2}


def axis(spec: object) -> tuple[int, int] | None:
    """``"+z"`` → ``(2, +1)``; None for anything that is not one of the six directions
    (the schema has already refused it; no pass may crash on it)."""
    if not isinstance(spec, str) or len(spec) != 2 or spec[0] not in "+-" or spec[1] not in _AXES:
        return None
    return _AXES[spec[1]], (1 if spec[0] == "+" else -1)


def structure_entries(block: dict) -> list[dict]:
    """Every structure entry as ``{"part": id, ...}``: a bare id, or an object that can
    carry ``present_when``."""
    structure = block.get("structure")
    entries: list[dict] = []
    for item in structure if isinstance(structure, list) else []:
        if isinstance(item, str):
            entries.append({"part": item})
        elif isinstance(item, dict) and isinstance(item.get("part"), str):
            entries.append(item)
    return entries


def modes(doc: dict) -> list[dict]:
    return [
        m for m in doc.get("modes") or []
        if isinstance(m, dict) and isinstance(m.get("id"), str)
    ]


def mode_parts(mode: dict) -> list[str]:
    return [p for p in mode.get("parts") or [] if isinstance(p, str)]


def scope(doc: dict) -> dict[str, float | bool]:
    """Parameter id → default, for the parameters an expression can read.

    The dialect has numbers and booleans and nothing else, so a select or a text
    parameter is not in scope. Numbers become floats: the dialect's ``==`` is strict, and
    a slider declared ``2`` must equal a preset's ``2.0``.
    """
    found: dict[str, float | bool] = {}
    for p in doc.get("parameters") or []:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str):
            continue
        default = value(p.get("default"))
        if default is not None:
            found[p["id"]] = default
    return found


def value(raw: object) -> float | bool | None:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, int | float) and math.isfinite(raw):
        return float(raw)
    return None


def points(doc: dict) -> list[tuple[str, str | None, dict]]:
    """Every ``(mode id, preset id or None, values)`` a render run visits."""
    from .rules import preset_targets

    found: list[tuple[str, str | None, dict]] = [(m["id"], None, {}) for m in modes(doc)]
    seen: set[tuple[str, str]] = set()
    for preset_id, mode_id, _part, values in preset_targets(doc):
        if (mode_id, preset_id) not in seen:
            seen.add((mode_id, preset_id))
            found.append((mode_id, preset_id, values))
    return found


def env(defaults: dict, values: dict) -> dict[str, float | bool]:
    """The values an expression reads at a point: ``values`` over the scope's defaults."""
    merged = dict(defaults)
    for key, raw in values.items():
        given = value(raw)
        if key in merged and given is not None:
            merged[key] = given
    return merged


def where(mode: str, preset: str | None) -> str:
    return f"mode '{mode}', preset '{preset}'" if preset else f"mode '{mode}' at its defaults"


def is_expr(raw: object) -> bool:
    return isinstance(raw, dict) and "expr" in raw


def parse(source: object, label: str):
    """``(tree, None)`` or ``(None, message)``."""
    try:
        return core.parse_expression(source, label), None
    except core.GraphCoreError as exc:
        return None, str(exc)


def number(raw: object, values: dict) -> float:
    """A declared number at a parameter point. Raises GraphCoreError or ValueError."""
    if is_expr(raw):
        result = core.evaluate(core.parse_expression(raw), values)
    else:
        result = raw
    if isinstance(result, bool) or not isinstance(result, int | float):
        raise ValueError("is not a number")
    if not math.isfinite(result):
        raise ValueError("is not finite")
    return float(result)


def present(entry: dict, values: dict) -> bool:
    """Whether an entry's part exists at a point: its ``present_when``, or always."""
    if "present_when" not in entry:
        return True
    return core.truthy(core.evaluate(core.parse_expression(entry["present_when"]), values))


def graph_names(mode: dict) -> list[str]:
    names: list[str] = []
    for key in ("cq_file", "scad_file", "graph_file"):
        name = mode.get(key)
        if isinstance(name, str) and name.endswith(GRAPH_FILE_SUFFIX) and name not in names:
            names.append(name)
    return names


def read_graph(cartridge_dir: Path, name: str) -> dict | None:
    root = cartridge_dir.resolve()
    path = (cartridge_dir / name).resolve()
    if root not in path.parents or not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def gap(a, b) -> float:
    """The distance between two axis-aligned boxes (0 when they touch or overlap)."""
    per_axis = [max(a[0][i] - b[1][i], b[0][i] - a[1][i], 0.0) for i in range(3)]
    return math.sqrt(sum(d * d for d in per_axis))


def overlap(a, b) -> float:
    """The volume two axis-aligned boxes share (0 when they only touch or are apart)."""
    volume = 1.0
    for i in range(3):
        volume *= max(min(a[1][i], b[1][i]) - max(a[0][i], b[0][i]), 0.0)
    return volume


def preset_values(doc: dict) -> dict[str, dict]:
    """Preset label → values, labelled exactly as the render lane labels a preset render
    (``rules.preset_targets``: the id, else the slug, else ``presets[i]``)."""
    from .rules import preset_targets

    return {label: values for label, _mode, _part, values in preset_targets(doc)}
