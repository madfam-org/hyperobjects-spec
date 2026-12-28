"""Classify every hyperobject of a commons by the node graph it has.

The unit is the cartridge (a top-level directory with a ``project.json``), and the
verdict is the worst its modes allow: a visitor who opens the second mode of a cartridge
must find a graph there too, so one mode out of six is ``partial``, never ``native``.

A mode is native when all of these hold:

1. it names a graph (``graph_file``, or a source that is itself a ``.graph.json``);
2. the graph **loads**: the shared core finds no problem in it and the kernel's node pack
   transpiles it, which is what the platform does before it shows or renders one;
3. it outputs every part the mode renders;
4. no ``script`` node feeds those parts;
5. every such part is built by at least two nodes, so a single box standing in for a
   design does not count;
6. every parameter the mode lists drives something in the graph, so a frozen picture of
   the defaults does not count either. ``fn``, OpenSCAD's segments per circle, is the one
   exception: a graph's circles are exact and have none.

This is static and takes seconds for a whole commons. Whether a graph makes the **same
geometry** as the script it stands beside is a render, and stays with
``y4d-spec check --render --parity``.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

import hyperobject_graph as core
from hyperobject_graph.expression import expression_names, is_expression, parse_expression
from hyperobject_graph.script_node import SCRIPT_NODE_TYPE

GRAPH_SUFFIX = ".graph.json"

#: Worst news last. ``unmeasured`` is its own row: it is never folded into another.
STATUSES = ("native", "partial", "wrapper", "none", "broken", "unmeasured")

#: ``project.engine`` → the kernel whose node pack reads the graph.
_KERNEL_BY_ENGINE = {"fc": "soft", "pliego": "sheet"}
_ENGINE_BY_SUFFIX = {".py": "cadquery", ".cq": "cadquery", ".scad": "openscad"}
#: Parameters no graph can use. ``target_part`` is the runner's part picker; ``fn`` is the
#: house name for OpenSCAD's segments per circle, and a graph's circles are exact.
_NOT_GEOMETRY = frozenset({"target_part", "fn"})
#: Where a mode lists what it renders, per kernel.
_PART_KEYS = {"solid": "parts", "soft": "pieces", "sheet": "sheets", "sound": "voices"}
_SOURCE_KEYS = ("graph_file", "cq_file", "scad_file", "script_file")


@dataclass
class ModeRow:
    id: str
    status: str
    graph: str | None = None
    #: ``graph`` when the graph is what the platform renders, ``script`` when it stands
    #: beside a script that still does.
    renders: str = "script"
    nodes: int = 0
    reasons: list[str] = field(default_factory=list)


@dataclass
class CartridgeRow:
    slug: str
    kernel: str
    engine: str
    status: str
    modes: list[ModeRow] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def default_packs() -> dict[str, object]:
    """The node packs that exist today, by kernel. A kernel without one has no entry."""
    from fc_spec.soft_pack import SOFT_PACK
    from hyperobjects_sound.graph import SOUND_PACK
    from y4d_spec.solid_pack import SOLID_PACK

    return {"solid": SOLID_PACK, "soft": SOFT_PACK, "sound": SOUND_PACK}


def census(root: Path | str, packs: Mapping[str, object] | None = None) -> list[CartridgeRow]:
    """One row per hyperobject under ``root``, sorted by slug. Nothing is left out:
    a manifest that cannot be read is an ``unmeasured`` row."""
    packs = default_packs() if packs is None else packs
    root = Path(root)
    return [
        classify_cartridge(manifest.parent, packs)
        for manifest in sorted(root.glob("*/project.json"))
    ]


def nested_manifests(root: Path | str) -> list[str]:
    """Manifests deeper than a cartridge's own: vendored copies, reported and not counted."""
    root = Path(root)
    return sorted(
        str(p.relative_to(root)) for p in root.glob("*/**/project.json")
        if len(p.relative_to(root).parts) > 2 and ".git" not in p.parts
    )


def classify_cartridge(directory: Path, packs: Mapping[str, object]) -> CartridgeRow:
    slug = directory.name
    try:
        manifest = json.loads((directory / "project.json").read_text(encoding="utf-8"))
        if manifest.get("contract") == "sound.complex.v1":
            return _sound_cartridge(directory, manifest, packs.get("sound"))
        engine = (manifest.get("project") or {}).get("engine")
        modes = [m for m in manifest["modes"] if isinstance(m, dict)]
        if not modes:
            raise ValueError("the manifest lists no modes")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return CartridgeRow(slug, "unknown", "unknown", "unmeasured",
                            reasons=[f"manifest: {type(exc).__name__}: {exc}"])

    kernel = _KERNEL_BY_ENGINE.get(engine, "solid")
    listings = _parameters_by_mode(manifest)
    loaded: dict[str, _Loaded] = {}
    rows = [
        _classify_mode(directory, manifest, mode, kernel, packs.get(kernel), listings, loaded)
        for mode in modes
    ]
    row = CartridgeRow(slug, kernel, _engine_label(modes, engine), _verdict(rows), modes=rows)
    named = {r.graph for r in rows}
    row.reasons = [
        f"{p.name}: no mode names this graph"
        for p in sorted(directory.glob(f"*{GRAPH_SUFFIX}")) if p.name not in named
    ]
    return row


def _verdict(rows: list[ModeRow]) -> str:
    statuses = {r.status for r in rows}
    if len(statuses) == 1:
        return statuses.pop()
    for worst in ("unmeasured", "broken"):
        if worst in statuses:
            return worst
    # A wrapper beside modes with nothing is still only a wrapper's worth of progress.
    return "partial" if statuses & {"native", "partial"} else "wrapper"


def _engine_label(modes: list[dict], engine: object) -> str:
    """The engines the cartridge's own sources need, e.g. ``cadquery+openscad``."""
    if engine in ("fc", "pliego", "implicit"):
        return str(engine)
    found = set()
    for mode in modes:
        for key in ("cq_file", "scad_file"):
            name = mode.get(key)
            if isinstance(name, str) and not name.endswith(GRAPH_SUFFIX):
                found.add(_ENGINE_BY_SUFFIX.get(Path(name).suffix, "unknown"))
    return "+".join(sorted(found)) or "graph"


@dataclass
class _Loaded:
    doc: dict | None
    problems: list[str]
    driven: set[str] = field(default_factory=set)


def _sound_cartridge(directory: Path, manifest: dict, pack: object | None) -> CartridgeRow:
    """A sound cartridge renders one voice. Its partials are not separate render modes."""
    from hyperobjects_sound import read_complex
    from hyperobjects_sound.graph import SOUND_PACK

    name = manifest.get("graph_file")
    mode = {"id": "voice", "graph_file": name, "voices": ["voice"]}
    loaded = {}
    if isinstance(name, str) and name.endswith(GRAPH_SUFFIX):
        try:
            if pack is None:
                raise ValueError("no node pack reads sound graphs")
            # The service's reader also checks the authored values and forbids dead branches.
            doc = read_complex(directory / "project.json")["graph"]
            if pack is not SOUND_PACK:
                core.transpile(doc, pack, source_name=name)
            loaded[name] = _Loaded(doc, [])
        except (OSError, ValueError, OverflowError, RecursionError) as exc:
            loaded[name] = _Loaded(None, [str(exc)])
    row = _classify_mode(directory, manifest, mode, "sound", pack, {}, loaded)
    return CartridgeRow(directory.name, "sound", "graph", row.status, modes=[row])


def _load(path: Path, manifest: dict, pack: object | None, kernel: str) -> _Loaded:
    """Read, validate and transpile a graph: the checks a platform makes to open it."""
    try:
        if kernel == "solid":
            from y4d_spec.graph.graph_engine import MAX_GRAPH_BYTES

            if path.stat().st_size > MAX_GRAPH_BYTES:
                return _Loaded(None, [f"graph file exceeds {MAX_GRAPH_BYTES} bytes"])
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _Loaded(None, [f"{type(exc).__name__}: {exc}"])
    if pack is None:
        return _Loaded(None, [f"no node pack reads {kernel} graphs yet"])
    parameters = manifest.get("parameters") or []
    try:
        problems = [str(p) for p in core.validate(doc, pack, parameters=parameters)]
        if not problems and core.wrapper_plan(doc, pack) is None:
            core.transpile(doc, pack, parameters=parameters, source_name=path.name)
    except Exception as exc:  # noqa: BLE001 - any refusal means the graph does not load
        problems = [f"{type(exc).__name__}: {exc}"]
    if problems:
        return _Loaded(None, problems)
    return _Loaded(doc, [], _driving_parameters(doc, parameters))


def _classify_mode(directory, manifest, mode, kernel, pack, listings, loaded) -> ModeRow:
    mode_id = str(mode.get("id"))
    name = next(
        (mode[k] for k in _SOURCE_KEYS
         if isinstance(mode.get(k), str) and mode[k].endswith(GRAPH_SUFFIX)), None)
    if name is None:
        return ModeRow(mode_id, "none")
    direct = kernel == "sound" or name in (mode.get("scad_file"), mode.get("script_file"))
    renders = "graph" if direct else "script"
    if name not in loaded:
        loaded[name] = _load(directory / name, manifest, pack, kernel)
    graph = loaded[name]
    row = ModeRow(mode_id, "native", name, renders)
    if graph.doc is None:
        row.status, row.reasons = "broken", graph.problems
        return row

    nodes = {n["id"]: n for n in graph.doc["nodes"]}
    row.nodes = len(nodes)
    parts = [p for p in mode.get(_PART_KEYS[kernel]) or [] if isinstance(p, str)]
    outputs = graph.doc.get("outputs") or {}
    if kernel == "soft":
        from fc_spec.soft_pack import PATTERN_OUTPUT

        outputs = {name: node for name, node in outputs.items() if name != PATTERN_OUTPUT}
    missing = [p for p in parts if p not in outputs]
    if missing:
        row.reasons.append(f"does not output {', '.join(missing)}")
    scripted = 0
    for part in [p for p in parts if p in outputs]:
        upstream = _upstream(nodes, outputs[part])
        if any(nodes[n]["type"] == SCRIPT_NODE_TYPE for n in upstream):
            scripted += 1
            row.reasons.append(f"{part}: a script node makes it")
        elif len(upstream) < 2:
            row.reasons.append(f"{part}: one node on its own")
    idle = sorted(listings.get(mode_id, set()) - graph.driven)
    if scripted and all(n["type"] == SCRIPT_NODE_TYPE for n in nodes.values()):
        row.status = "wrapper"
        return row
    if idle:
        row.reasons.append(f"parameters that drive nothing: {', '.join(idle)}")
    if row.reasons:
        row.status = "partial"
    return row


def _upstream(nodes: dict[str, dict], start: str) -> set[str]:
    seen: set[str] = set()
    todo = [start]
    while todo:
        node_id = todo.pop()
        if node_id not in seen:
            seen.add(node_id)
            todo.extend((nodes[node_id].get("inputs") or {}).values())
    return seen


def _expressions(value: object):
    if is_expression(value):
        yield value["expr"]
    elif isinstance(value, dict):
        for child in value.values():
            yield from _expressions(child)
    elif isinstance(value, list):
        for child in value:
            yield from _expressions(child)


def _driving_parameters(doc: dict, manifest_parameters: list) -> set[str]:
    """The manifest parameters that reach a node, by binding or through an expression."""
    reads: dict[str, set[str]] = {p: {p} for p in doc.get("parameters") or {}}
    for entry in doc.get("derived") or []:
        names = expression_names(parse_expression(entry["expr"]))
        reads[entry["id"]] = set().union(*(reads.get(n, set()) for n in names))
    driven: set[str] = set()
    for node in doc["nodes"]:
        for text in _expressions(node.get("params") or {}):
            for name in expression_names(parse_expression(text)):
                driven |= reads.get(name, set())
    declared = (doc.get("declarations") or {}).get("parameters") or []
    for entry in [*manifest_parameters, *declared]:
        if isinstance(entry, dict) and entry.get("binding"):
            driven.add(entry.get("id"))
    return driven


def _parameters_by_mode(manifest: dict) -> dict[str, set[str]]:
    """mode id → the parameters it lists. A parameter naming no mode belongs to all of
    them; one the manifest marks ``intentionally_unused`` is not expected to drive."""
    out: dict[str, set[str]] = {}
    for parameter in manifest.get("parameters") or []:
        if not isinstance(parameter, dict) or parameter.get("intentionally_unused") \
                or parameter.get("id") in _NOT_GEOMETRY:
            continue
        scoped = parameter.get("modes") or parameter.get("visible_in_modes")
        for mode in manifest["modes"]:
            if isinstance(mode, dict) and (not scoped or mode.get("id") in scoped):
                out.setdefault(str(mode.get("id")), set()).add(str(parameter.get("id")))
    return out


def summarise(rows: list[CartridgeRow]) -> dict:
    """Counts by kernel and by engine, with every status present so a zero is visible."""
    def counts(group: list[CartridgeRow]) -> dict:
        tally = Counter(r.status for r in group)
        return {"total": len(group), **{s: tally[s] for s in STATUSES}}

    kernels = sorted({r.kernel for r in rows})
    engines = sorted({(r.kernel, r.engine) for r in rows})
    return {
        "all": counts(rows),
        "by_kernel": {k: counts([r for r in rows if r.kernel == k]) for k in kernels},
        "by_engine": {
            f"{k}/{e}": counts([r for r in rows if (r.kernel, r.engine) == (k, e)])
            for k, e in engines
        },
    }
