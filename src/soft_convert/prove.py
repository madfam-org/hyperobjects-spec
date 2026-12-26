"""Is a soft graph the same pattern as its script? The real kernel answers.

Script and graph run in the commons sandbox at the defaults, every preset, both ends and
every choice of each parameter, and seeded random settings. They are equal when they hold
the same pieces, edges, curves, marks, allowances, cutting, seams, materials and notes: names
and words exactly, positions and lengths within ``TOLERANCE``. A setting the script refuses,
by an error or by the kernel's own checks, the graph must refuse too. And every parameter
must change something, or the graph is a picture of a design and not the design.
"""

from __future__ import annotations

import json
import math
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import hyperobject_graph as core
from commons_sandbox import build_sandbox_builtins
from fc_spec.soft_pack import PATTERN_OUTPUT, SOFT_PACK

from .convert import ends, read_local, script_name, settings

#: Millimetres. Both sides do the same arithmetic in a slightly different order.
TOLERANCE = 1e-9
RANDOM = 24
SEED = 7


@dataclass
class Verdict:
    settings: int = 0
    refused: int = 0
    #: ``(setting, what differs, the values)`` for every setting that is not equal.
    differ: list = field(default_factory=list)
    idle: list = field(default_factory=list)
    problems: list = field(default_factory=list)

    @property
    def equal(self) -> bool:
        return bool(self.settings) and not (self.differ or self.idle or self.problems)


def _render(code, values: dict, fc):
    """What the platform's runner makes of a script: a pattern, or why it refuses."""
    names = {"__builtins__": build_sandbox_builtins("the proof"), "fc": fc, "math": math,
             "__name__": "__main__", **values}
    try:
        exec(code, names)  # noqa: S102 - in the commons sandbox, as the platform does
        found = [names.get(n) for n in ("result", "pattern", "pattern_set")]
        found += reversed(list(names.values()))
        pattern = next((v for v in found if isinstance(v, fc.PatternSet)), None)
        if pattern is None:
            return None, "no pattern"
        errors = [i for i in pattern.verify() if i.get("level") == "error"]
    except Exception as exc:  # noqa: BLE001 - a refusal, whatever its type
        return None, f"{type(exc).__name__}: {exc}"
    return (None, errors[0]["detail"]) if errors else (describe(pattern), None)


def _point(p):
    return [float(p.x), float(p.y)]


def _curve(segment):
    names = ("p0", "p1") if type(segment).__name__ == "Line" else ("p0", "c0", "c1", "p1")
    return [type(segment).__name__, *(_point(getattr(segment, n)) for n in names)]


def describe(pattern) -> dict:
    """Everything a pattern holds, as plain values."""
    return {
        "name": pattern.name, "units": pattern.units,
        "pieces": [{
            "name": p.name, "label": p.label, "seam_allowance": float(p.seam_allowance),
            "allowances": {k: float(v) for k, v in p.allowances.items()},
            "edges": [[e.name, *map(_curve, e.segments)] for e in p.edges],
            "notches": [[n.edge, float(n.t), n.label] for n in p.notches],
            "grainline": p.grainline and [_point(p.grainline.start), _point(p.grainline.end)],
            "internals": [[i.label, i.kind, *map(_point, i.points)] for i in p.internals],
            "cut": [int(p.cut.quantity), bool(p.cut.on_fold), p.cut.fold_edge or None,
                    bool(p.cut.mirror)],
        } for p in pattern.pieces],
        "seams": [[[list(r) for r in s.side_a], [list(r) for r in s.side_b],
                   float(s.tol_mm), float(s.ease_mm)] for s in pattern.seam_checks],
        "materials": pattern.bom, "notes": pattern.metadata,
    }


def difference(a, b, where="") -> str | None:
    """The first thing that differs, or None."""
    if isinstance(a, dict) and isinstance(b, dict):
        if list(a) != list(b) and set(a) != set(b):
            return f"{where}: keys {sorted(set(a) ^ set(b))[:4]}"
        pairs = [(f"{where}/{k}", a[k], b[k]) for k in a]
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            return f"{where}: {len(a)} against {len(b)}"
        pairs = [(f"{where}/{i}", x, y) for i, (x, y) in enumerate(zip(a, b, strict=True))]
    elif type(a) is not type(b):
        return f"{where}: {type(a).__name__} {a!r} against {type(b).__name__} {b!r}"[:200]
    elif isinstance(a, float):
        if not (math.isfinite(a) and math.isfinite(b)):
            return f"{where}: non-finite measurement {a!r} against {b!r}"
        same = a == b or abs(a - b) <= TOLERANCE * max(1.0, abs(a) * 1e-3)
        return None if same else f"{where}: {a!r} against {b!r}"
    else:
        return None if a == b else f"{where}: {a!r} against {b!r}"[:200]
    return next((d for d in (difference(x, y, w) for w, x, y in pairs) if d), None)


@contextmanager
def _flattened_once(fc):
    """The kernel's own ``Bezier.flatten``, not asked twice about one curve. It is a pure
    function of four points and a tolerance and takes most of a proof's time: script and
    graph, solving for the same length, flatten the same curves."""
    flatten, held = fc.Bezier.flatten, {}

    def once(self, tol=0.1, _depth=0):
        if _depth:
            return flatten(self, tol, _depth)
        key = (*(c for p in (self.p0, self.c0, self.c1, self.p1) for c in (p.x, p.y)), tol)
        if key not in held:
            if len(held) > 20_000:
                held.clear()
            held[key] = tuple(flatten(self, tol))
        return list(held[key])
    fc.Bezier.flatten = once
    try:
        yield
    finally:
        fc.Bezier.flatten = flatten


def prove(directory: Path, doc: dict, count: int = RANDOM, seed: int = SEED) -> Verdict:
    directory = Path(directory)
    manifest = json.loads(read_local(directory, "project.json"))
    source = read_local(directory, script_name(manifest))
    return compare(manifest, source, doc, count, seed)


def compare(manifest: dict, source: bytes, doc: dict, count: int, seed: int) -> Verdict:
    """Compare one fixed set of inputs, even if the checkout changes mid-run."""
    import fc  # the private kernel: a proof needs it, the converter does not

    with _flattened_once(fc):
        return _prove(manifest, source, doc, count, seed, fc)


def _prove(manifest: dict, source: bytes, doc: dict, count: int, seed: int, fc) -> Verdict:
    verdict = Verdict()
    parameters = manifest.get("parameters") or []
    verdict.problems = [
        str(p) for p in core.validate(doc, SOFT_PACK, parameters=parameters)
    ][:5]
    if verdict.problems:
        return verdict
    try:
        program = core.transpile(
            doc, SOFT_PACK, parameters=parameters, source_name="main.graph.json")
        graph = compile(program, "main.graph.json", "exec")
    except Exception as exc:  # noqa: BLE001 - a graph that does not load is not a graph
        verdict.problems = [f"{type(exc).__name__}: {exc}"]
        return verdict
    pieces = set(doc["outputs"]) - {PATTERN_OUTPUT}
    for mode in manifest["modes"]:
        missing = [p for p in mode.get("pieces") or [] if p not in pieces]
        if missing:
            verdict.problems.append(f"mode {mode['id']} does not output {', '.join(missing)}")
    name = script_name(manifest)
    script = compile(source.decode("utf-8"), name, "exec")

    seen = {}
    for name, values in [("nothing set", {}), *settings(manifest, count, seed)]:
        verdict.settings += 1
        (one, why), (two, why_too) = _render(script, values, fc), _render(graph, values, fc)
        seen[name] = two
        if one is None:
            verdict.refused += 1
        if (one is None) != (two is None):
            found = f"the script refuses ({why})" if one is None else (
                f"the graph refuses ({why_too})")
        else:
            found = difference(one, two)
        if found:
            verdict.differ.append((name, found[:240], values))
    if verdict.refused == verdict.settings:
        verdict.problems.append("the script refuses every setting")
    verdict.idle = [
        p["id"] for p in manifest["parameters"]
        if not p.get("intentionally_unused")
        and all(seen[f"{p['id']}={v}"] == seen[f"{p['id']}={ends(p)[0]}"] for v in ends(p))
        and not _moves(graph, p, manifest, fc)]
    return verdict


def _moves(graph, parameter, manifest, fc) -> bool:
    """Whether some setting of a parameter the defaults hide changes the pattern. Its ends
    are compared with a setting between them too, where both ends may be refused."""
    pid = parameter["id"]
    for _, base in settings(manifest, 16, SEED + 1):
        drawn = [_render(graph, {**base, pid: v}, fc)[0] for v in (base[pid], *ends(parameter))]
        if any(d != drawn[0] for d in drawn[1:]):
            return True
    return False
