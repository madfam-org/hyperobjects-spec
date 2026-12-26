"""One cartridge's script, to one graph document."""

from __future__ import annotations

import hashlib
import json
import random
import sys
from pathlib import Path

from hyperobject_graph.script_node import is_relative_source

from . import merge, standin
from . import symbols as sym
from .bounded import Loops
from .repeat_settings import Repeats
from .rewrite import rewrite
from .symbols import Num, Unsupported
from .write import write

GENERATOR = {"name": "soft-convert", "version": "1.0.0"}
SAMPLES = 700


def options(parameter: dict) -> list:
    return [o.get("value") if isinstance(o, dict) else o for o in parameter.get("options") or []]


def ends(parameter: dict) -> list:
    """The settings a parameter is tried at on its own."""
    kind = parameter.get("type")
    if kind == "checkbox":
        return [False, True]
    if kind == "select":
        return options(parameter)
    return [parameter["min"], parameter["max"]]


def at_random(parameter: dict, rng: random.Random):
    if parameter.get("type") != "slider":
        return rng.choice(ends(parameter))
    low, high, step = parameter["min"], parameter["max"], parameter.get("step") or 1
    value = low + rng.randint(0, int((high - low) / step + 1e-9)) * step
    return value if isinstance(value, int) else min(round(value, 9), high)


def settings(manifest: dict, count: int, seed: int) -> list[tuple[str, dict]]:
    """Defaults, presets, both ends and every choice of each parameter, then random."""
    parameters = manifest.get("parameters") or []
    base = {p["id"]: p["default"] for p in parameters}
    out = [("defaults", dict(base))]
    for preset in manifest.get("presets") or []:
        values = {k: v for k, v in (preset.get("values") or {}).items() if k in base}
        out.append((f"preset {preset.get('id')}", {**base, **values}))
    for p in parameters:
        out += [(f"{p['id']}={v}", {**base, p["id"]: v}) for v in ends(p)]
    rng = random.Random(seed)
    out += [(f"random {i}", {p["id"]: at_random(p, rng) for p in parameters})
            for i in range(count)]
    return out


def _samples(manifest, extra):
    rows = [s for _, s in settings(manifest, 0, 0)] + list(extra)
    rng = random.Random(20_261_224)
    parameters = manifest["parameters"]
    while len(rows) < SAMPLES:
        if rng.random() < 0.25:
            rows.append({p["id"]: rng.choice(ends(p)) for p in parameters})
        else:
            rows.append({p["id"]: at_random(p, rng) for p in parameters})
    return rows


def _setting(tracer, parameter, rows):
    """How a script sees one parameter, as something read afresh on every branch."""
    pid, choices = parameter["id"], options(parameter)
    values = [r[pid] for r in rows]
    if parameter["type"] == "checkbox":
        number = Num(tracer.variable(pid, [float(v) for v in values], "b"))
        return lambda: number
    if parameter["type"] == "slider":
        number = Num(tracer.variable(pid, values, "m"))
        return lambda: number
    if parameter["type"] != "select":
        raise Unsupported(f"a {parameter['type']} parameter")
    text = any(isinstance(c, str) for c in choices)
    codes = {c: i if text else c for i, c in enumerate(choices)}
    number = Num(tracer.variable(pid, [float(codes[v]) for v in values], "i"))

    def pick():
        for choice in choices[:-1]:
            if number == codes[choice]:
                return choice
        return choices[-1]
    return pick


def _declared(parameter):
    choices = options(parameter)
    if parameter["type"] == "select" and any(isinstance(c, str) for c in choices):
        return {"default": parameter["default"], "map": {str(c): i for i, c in enumerate(choices)}}
    return {"default": parameter["default"]}


def script_name(manifest: dict) -> str:
    """Every mode must use the same local pattern script."""
    sources = {m.get("script_file") for m in manifest["modes"]}
    if len(sources) != 1:
        raise Unsupported("modes with scripts of their own")
    name = sources.pop()
    if not is_relative_source(name):
        raise Unsupported("the script must be inside the cartridge")
    return name


def read_local(directory: Path, name: str) -> bytes:
    """Keep all reads inside the cartridge, including links to other files."""
    if not is_relative_source(name):
        raise Unsupported("a source must be inside the cartridge")
    path = (directory / name).resolve()
    if not path.is_relative_to(directory.resolve()):
        raise Unsupported("a source must be inside the cartridge")
    return path.read_bytes()


def convert(directory: Path, extra=()) -> dict:
    """The graph document. Raises ``Unsupported`` with what stands in the way."""
    directory = Path(directory)
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 40_000))  # a long sum is a deep one
    manifest = json.loads(read_local(directory, "project.json"))
    script = script_name(manifest)
    raw = read_local(directory, script)
    rows = _samples(manifest, extra)
    repeats = Repeats()
    doc, tracer = _trace(manifest, script, raw, rows, repeats)
    missing = repeats.examples(tracer, manifest["parameters"])
    if missing:
        # Keep every original sample, including explicit counterexamples.
        doc, _ = _trace(manifest, script, raw, rows + missing, None)
    return doc


def _trace(manifest, script, raw, rows, repeats):
    source = raw.decode("utf-8")
    tracer = sym.Tracer(len(rows))
    sym.use(tracer)
    readers = {p["id"]: _setting(tracer, p, rows) for p in manifest["parameters"]}
    code = rewrite(source, script, parameters=readers)
    builtins = standin.script_builtins()
    if repeats is not None:
        builtins["range"] = repeats.counting
    loops = Loops(manifest["parameters"])
    builtins.update(_ho_count=loops.count, _ho_table=loops.table)

    def run():
        names = {"__builtins__": builtins, "fc": standin.FC, "math": standin.MATH,
                 "__name__": "__main__"}
        tracer.unknowns = 0
        names.update({k: read() for k, read in readers.items()})
        try:
            exec(code, names)  # noqa: S102 - the script, against the stand-in kernel only
        except (NameError, AttributeError, TypeError) as exc:
            raise Unsupported(f"{type(exc).__name__}: {exc}") from exc
        except Exception as exc:  # noqa: BLE001 - the script refuses this branch
            return None, [(None, str(exc)[:160] or type(exc).__name__)]
        found = [names.get(n) for n in ("result", "pattern", "pattern_set")]
        found += reversed(list(names.values()))
        pattern = next((v for v in found if isinstance(v, standin.PatternSet)), None)
        if pattern is None:
            raise Unsupported("a script without a pattern")
        return merge.pattern_part(pattern), []

    pattern, refusals = merge.whole(tracer.explore(run))
    if pattern is None:
        raise Unsupported(f"the script refuses every setting: {refusals[0][1]}")
    refusals.extend(loops.guards())
    doc = write(pattern, refusals, {p["id"]: _declared(p) for p in manifest["parameters"]})
    doc["provenance"] = {
        "authored": "generated", "generator": GENERATOR,
        "sources": [{"path": script, "role": "oracle",
                     "sha256": hashlib.sha256(raw).hexdigest()}],
    }
    return doc, tracer
