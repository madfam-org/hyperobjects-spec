"""Does a graph make the same solids as the script it replaces, at any setting?

``y4d-spec check --render --parity`` compares the two as meshes, at the defaults and the
presets. A graph can pass that and still be wrong the first time somebody moves a slider:
a clamp left out, a loop unrolled for one count, a branch forgotten. This sweep looks
there. For every mode with both a script and a graph it takes

* the defaults and every preset,
* each parameter on its own at each end of its range, at each option, or flipped,
* and a seeded set of random settings, so a rerun asks the same questions,

drops the settings the cartridge's own ``error`` constraints refuse (counted, never
silent), builds both sides through the keystone's sandbox and compares **exact solids**:
volume, area, centre of mass, bounding box, number of bodies, and the volume that belongs
to one side only. A setting where one side builds and the other does not is a failure.

A script that is OpenSCAD makes facets, not exact solids, so its circles are polygons and
equality is out of reach by construction. There the sweep builds the facets twice, at
``COARSE`` and ``FINE`` segments, and asks that the gap to the graph be small and shrink
as the square of the facet count, which is what a circle's polygon error does and what a
wrong dimension does not.

The same solid can still be unprintable. Where two bodies only touch along a line, OpenSCAD
writes two closed meshes and the exact solid writes one that is not closed. So each graph's
STL also has to pass the keystone's mesh bar wherever its script's STL does.
"""

from __future__ import annotations

import json
import math
import os
import random
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from multiprocessing import get_context
from pathlib import Path

from y4d_spec import geometry
from y4d_spec.constraint_dialect import broken_constraints, constraint_dialect_notes
from y4d_spec.graph.graph_engine import MAX_TEXT_LENGTH

GRAPH_SUFFIX = ".graph.json"
#: Relative tolerance on exact quantities: float noise, not a design tolerance.
EXACT_TOL = 1e-6
#: The fallback for failed Boolean subtraction only covers floating-point noise.
BOUNDARY_ROUNDOFF = 1e-12
#: Facet counts for an OpenSCAD oracle.
COARSE, FINE = 64, 128


@dataclass
class Outcome:
    mode: str
    part: str
    label: str
    ok: bool
    detail: str
    params: dict


@dataclass
class SweepReport:
    slug: str
    compared: int = 0
    refused: int = 0
    both_fail: int = 0
    failures: list[Outcome] = field(default_factory=list)
    unread_constraints: list[str] = field(default_factory=list)
    worst: float = 0.0
    modes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.compared > 0 and not self.failures


# ── Which settings ────────────────────────────────────────────────────────────

def _scoped(manifest: dict, mode_id: str) -> list[dict]:
    out = []
    for parameter in manifest.get("parameters") or []:
        scope = parameter.get("modes") or parameter.get("visible_in_modes")
        if parameter["id"] != "target_part" and (not scope or mode_id in scope):
            out.append(parameter)
    return out


def _numeric(parameter: dict) -> bool:
    return isinstance(parameter.get("min"), (int, float)) \
        and isinstance(parameter.get("max"), (int, float))


def _snap(parameter: dict, value: float):
    """The nearest setting the control can reach, an int where the manifest speaks ints."""
    low, high, step = parameter["min"], parameter["max"], parameter.get("step") or 0
    if step:
        value = low + round((value - low) / step) * step
    # Clamp before rounding to preserve the JSON type of an integer bound
    # when the stepped value lands just beyond it.
    value = min(max(value, low), high)
    whole = all(isinstance(v, int) for v in (low, high, parameter["default"])) \
        and float(step or 1).is_integer()
    # Decimal rounding can escape a bound computed as e.g. 12 * 1.2.
    snapped = round(value) if whole else round(value, 6)
    return min(max(snapped, low), high)


def _choices(parameter: dict) -> list:
    return [o["value"] if isinstance(o, dict) else o
            for o in parameter.get("options") or parameter.get("enum") or []]


def settings(manifest: dict, mode_id: str, samples: int, seed: str):
    """(label, parameters) for one mode, without repeats."""
    base = {p["id"]: p["default"] for p in manifest.get("parameters") or [] if "default" in p}
    scoped = _scoped(manifest, mode_id)
    seen: set[str] = set()
    texts: dict[str, tuple[int, random.Random]] = {}

    def fresh(label, values):
        key = json.dumps(values, sort_keys=True)
        if key not in seen:
            seen.add(key)
            yield label, values

    yield from fresh("defaults", dict(base))
    for preset in manifest.get("presets") or []:
        yield from fresh(f"preset {preset.get('id')}", {**base, **(preset.get("values") or {})})
    for p in scoped:
        if p.get("type") == "checkbox":
            yield from fresh(f"{p['id']} flipped", {**base, p["id"]: not p["default"]})
        elif _choices(p):
            for value in _choices(p):
                yield from fresh(f"{p['id']}={value}", {**base, p["id"]: value})
        elif _numeric(p):
            for value in (p["min"], p["max"]):
                yield from fresh(f"{p['id']}={value}", {**base, p["id"]: value})
        elif p.get("type") == "text" or isinstance(p.get("default"), str):
            name = p["id"]
            limit = p.get("maxlength", MAX_TEXT_LENGTH)
            if type(limit) is not int or limit < 0:
                raise ValueError(f"{name} needs a non-negative integer maxlength")
            limit = min(limit, MAX_TEXT_LENGTH)
            # A separate stream keeps every existing slider and choice sequence intact.
            texts[name] = limit, random.Random(f"{seed}/{mode_id}/text/{name}")
            for example in ("", " ", "A", " A ", "Ñu 7", " Taller 12 ", "W" * limit):
                value = example[:limit]
                yield from fresh(f"{name}={value!r}", {**base, name: value})
    rng = random.Random(f"{seed}/{mode_id}")
    for index in range(samples):
        values = dict(base)
        for p in scoped:
            if p.get("type") == "checkbox":
                values[p["id"]] = rng.random() < 0.5
            elif _choices(p):
                values[p["id"]] = rng.choice(_choices(p))
            elif _numeric(p):
                values[p["id"]] = _snap(p, rng.uniform(p["min"], p["max"]))
        for name, (limit, words) in texts.items():
            length = words.randint(0, limit)
            values[name] = "".join(words.choices("ABCxyz 012", k=length))
        yield from fresh(f"random {index + 1}", values)


# ── Exact solids ──────────────────────────────────────────────────────────────

def _shape(script: str, values: dict, part: str):
    import cadquery as cq

    result = geometry._exec_cartridge(script, {**values, "target_part": part})
    if result is None:
        raise ValueError("no result")
    if isinstance(result, cq.Assembly):
        return result.toCompound()
    if isinstance(result, cq.Workplane):
        shapes = [s for s in result.vals() if isinstance(s, cq.Shape)]
        return shapes[0] if len(shapes) == 1 else cq.Compound.makeCompound(shapes)
    return result


def compare_solids(script_side, graph_side) -> tuple[float, list[str]]:
    """(the worst relative difference, what differs). Empty means the same solids."""
    va, vb = script_side.Volume(), graph_side.Volume()
    a, b = script_side.BoundingBox(), graph_side.BoundingBox()
    size = max(a.DiagonalLength, 1e-9)
    ca, cb = script_side.Center(), graph_side.Center()
    gaps = {
        "volume": abs(va - vb) / max(abs(va), 1e-9),
        "area": abs(script_side.Area() - graph_side.Area()) / max(script_side.Area(), 1e-9),
        "centre": (ca - cb).Length / size,
        "bounding box": max(abs(getattr(a, k) - getattr(b, k)) for k in
                            ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")) / size,
    }
    invalid = [name for name, gap in gaps.items() if not math.isfinite(gap)]
    if invalid:
        return 0.0, [f"non-finite {name}" for name in invalid]
    problems = [f"{name} differs by {gap:.2e}" for name, gap in gaps.items() if gap > EXACT_TOL]
    na, nb = len(script_side.Solids()), len(graph_side.Solids())
    if na != nb:
        problems.append(f"{na} bodies against {nb}")
    if not problems:
        only = sum(abs(x.cut(y).Volume()) for x, y in
                   ((script_side, graph_side), (graph_side, script_side)))
        if not math.isfinite(only):
            return max(gaps.values()), ["non-finite one-sided volume"]
        gaps["one-sided volume"] = only / max(abs(va), 1e-9)
        if gaps["one-sided volume"] > EXACT_TOL:
            # Two equal solids 1e-13 apart can defeat the kernel's subtraction, which then
            # returns a whole body. Use a tighter limit for matching boundaries.
            # A shift tiny against the diagonal can still move a thin plate by a
            # significant fraction of its thickness.
            apart = _unmatched(script_side, graph_side) / size
            if apart > BOUNDARY_ROUNDOFF:
                problems.append(f"{only:.4g} mm3 belongs to one side only")
            else:
                gaps["one-sided volume"] = apart
    return max(gaps.values()), problems


# ── An OpenSCAD oracle ────────────────────────────────────────────────────────

def _unmatched(a, b) -> float:
    """How far the worst face, edge or corner of ``a`` is from the one of ``b`` most like it."""
    import numpy as np

    worst = 0.0
    for parts, measure in ((lambda s: s.Faces(), lambda f: math.sqrt(abs(f.Area()))),
                           (lambda s: s.Edges(), lambda e: e.Length()),
                           (lambda s: s.Vertices(), lambda _: 0.0)):
        ours, theirs = (np.array([[measure(p), *p.Center().toTuple()] for p in parts(s)])
                        for s in (a, b))
        if len(ours) != len(theirs) or not np.isfinite(ours).all() or not np.isfinite(theirs).all():
            return math.inf
        if not len(ours):
            continue
        left = np.ones(len(theirs), bool)
        for row in ours:
            gaps = np.where(left, np.abs(theirs - row).max(axis=1), np.inf)
            best = int(gaps.argmin())
            left[best] = False
            worst = max(worst, float(gaps[best]))
    return worst


def _openscad(source: Path, values: dict, render_mode: int, out: Path, libraries: list[Path]):
    """The mesh OpenSCAD makes of ``source``."""
    import trimesh

    from y4d_spec.openscad import openscad_env

    binary = geometry.openscad_binary()
    if binary is None:
        raise RuntimeError("no OpenSCAD on this machine")
    out.unlink(missing_ok=True)
    run = subprocess.run(
        geometry.build_openscad_command(binary, str(out), str(source), values, render_mode),
        capture_output=True, text=True, timeout=300, check=False,
        env=openscad_env(source, libraries))
    if run.returncode or not out.exists():
        said = run.stderr.strip().splitlines()
        loud = [line for line in said if line.startswith(("ERROR", "WARNING"))]
        raise ValueError((loud or said or ["OpenSCAD made nothing"])[0])
    return trimesh.load(out, force="mesh")


def _one_sided(scratch: Path, libraries: list[Path]) -> float:
    """The volume in ``script.stl`` or ``graph.stl`` but not in both."""
    source = scratch / "one-sided.scad"
    source.write_text(
        'module a() { import("script.stl"); }\nmodule b() { import("graph.stl"); }\n'
        # A far-off unit cube keeps the export from being empty when nothing is left.
        "translate([1e4, 0, 0]) cube(1);\n"
        "difference() { a(); b(); }\ndifference() { b(); a(); }\n", encoding="utf-8")
    return abs(float(_openscad(source, {}, 0, scratch / "one-sided.stl", libraries).volume) - 1.0)


def compare_facets(script: Path, values: dict, render_mode: int, shape, scratch: Path,
                   libraries: list[Path]) -> tuple[float, list[str]]:
    """Gaps to an OpenSCAD source, which must close as its circles gain segments.

    Surface area is not compared: where two bodies touch face to face OpenSCAD may keep the
    wall between them, so its area can be too large for a solid that is otherwise the same.
    """
    import cadquery as cq

    box = shape.BoundingBox()
    size, volume = max(box.DiagonalLength, 1e-9), shape.Volume()
    exact = [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax]
    # On a sphere this mesh is within 6e-5 of the solid's volume, against 4e-4 for the finer
    # OpenSCAD one. Both limits matter: with a loose linear one OpenCASCADE drops facets near
    # small bodies, and halving them takes seven times as long on a sphere.
    cq.exporters.export(cq.Workplane(obj=shape), str(scratch / "graph.stl"),
                        tolerance=size * 4e-5, angularTolerance=0.03)
    gaps: dict[str, list[float]] = {"volume": [], "bounding box": [], "one-sided volume": []}
    for segments in (COARSE, FINE):
        mesh = _openscad(script, {**values, "fn": segments}, render_mode,
                         scratch / "script.stl", libraries)
        gaps["volume"].append(abs(float(mesh.volume) - volume) / volume)
        gaps["bounding box"].append(max(
            abs(x - y) for x, y in zip(mesh.bounds.ravel().tolist(), exact, strict=True)) / size)
        gaps["one-sided volume"].append(_one_sided(scratch, libraries) / volume)
    # A polygon's error falls to a quarter when its sides double. Allow a third, and ignore
    # what is already at the float32 noise of an STL file.
    problems = [
        f"{name} gap {close:.2e} at {FINE} segments, {rough:.2e} at {COARSE}"
        for name, (rough, close) in gaps.items()
        if close > 1e-5 and (close > rough / 3 or close > 0.01)
    ]
    return max(close for _, close in gaps.values()), problems


# ── The mesh somebody prints ──────────────────────────────────────────────────

def mesh_problem(stl: Path) -> str | None:
    """What the keystone's mesh bar says against an STL, or None when it passes."""
    check = geometry._judge_stl(str(stl), mode="", part="", preset=None, printability=False)
    return None if check.ok else check.problems[0]


def _exported(shape, stl: Path) -> Path:
    stl.unlink(missing_ok=True)
    geometry._export_stl(shape, str(stl))
    return stl


# ── One cartridge ─────────────────────────────────────────────────────────────

def _sources(directory: Path, mode: dict) -> tuple[Path | None, Path | None]:
    names = [mode.get(k) for k in ("graph_file", "cq_file", "scad_file")]
    names = [n for n in names if isinstance(n, str)]
    graph = next((n for n in names if n.endswith(GRAPH_SUFFIX)), None)
    script = next((n for n in names if n.endswith((".py", ".cq"))), None) \
        or next((n for n in names if n.endswith(".scad")), None)
    return (directory / graph if graph else None, directory / script if script else None)


def sweep(directory: Path, samples: int = 12, modes: set[str] | None = None,
          *, seed: str | None = None) -> SweepReport:
    from y4d_spec.graph_render import graph_script_path

    directory = Path(directory)
    manifest = json.loads((directory / "project.json").read_text(encoding="utf-8"))
    # Preserve the original sequence when no extra seed is requested.
    sampling_seed = directory.name if seed is None else f"{directory.name}/{seed}"
    report = SweepReport(directory.name)
    report.unread_constraints = constraint_dialect_notes(manifest)
    hard = {**manifest, "constraints": [
        c for c in manifest.get("constraints") or [] if c.get("severity", "error") == "error"]}
    libraries = [Path(p) for p in os.environ.get("OPENSCADPATH", "").split(os.pathsep) if p]
    render_modes = {p["id"]: p.get("render_mode", 0) for p in manifest.get("parts") or []}
    with tempfile.TemporaryDirectory() as scratch:
        for mode in manifest["modes"]:
            graph, script = _sources(directory, mode)
            if graph is None or script is None or (modes and mode["id"] not in modes):
                continue
            report.modes.append(mode["id"])
            compiled = graph_script_path(str(graph), manifest)
            for label, values in settings(manifest, mode["id"], samples, sampling_seed):
                if broken_constraints(hard, values):
                    report.refused += 1
                    continue
                for part in mode["parts"]:
                    _one(report, mode["id"], part, label, values, script, compiled,
                         render_modes.get(part, 0), Path(scratch), libraries)
    return report


def _one(report, mode, part, label, values, script, compiled, render_mode, scratch,
         libraries) -> None:
    def attempt(work):
        try:
            return work(), None
        except Exception as exc:  # noqa: BLE001 - keep the failure with this setting
            return None, f"{type(exc).__name__}: {exc}"[:200]

    facets = script.suffix == ".scad"
    graph, graph_error = attempt(lambda: _shape(str(compiled), values, part))
    solid, script_error = None, None
    if not facets:
        solid, script_error = attempt(lambda: _shape(str(script), values, part))
    elif graph_error:
        # With no graph to compare, build the script alone to tell which side failed.
        _, script_error = attempt(
            lambda: _openscad(script, values, render_mode, scratch / "script.stl", libraries))
    if graph_error and script_error:
        report.both_fail += 1
        return

    def compare():
        # An empty CadQuery compound is false even when the build returned normally.
        sides = [("graph", graph)] if facets else [("graph", graph), ("script", solid)]
        empty = [name for name, shape in sides if not shape]
        if empty:
            return [f"empty solid from {' and '.join(empty)}"]
        verdict = (compare_facets(script, values, render_mode, graph, scratch, libraries)
                   if facets else compare_solids(solid, graph))
        if verdict is None:
            return ["comparison returned no verdict"]
        worst, problems = verdict
        report.worst = max(report.worst, worst)
        said = mesh_problem(_exported(graph, scratch / "graph.stl"))
        # A CadQuery script's solid is exported the same way; OpenSCAD's STL is already there.
        if said and not mesh_problem(scratch / "script.stl" if facets
                                     else _exported(solid, scratch / "script.stl")):
            return [*problems, f"only the graph's mesh is unprintable: {said}"]
        return problems

    if graph_error or script_error:
        side = "graph" if graph_error else "script"
        problems = [f"only the {side} fails: {graph_error or script_error}"]
    else:
        problems, error = attempt(compare)
        if error:
            problems = [f"comparison failed: {error}"]
    report.compared += 1
    if problems:
        report.failures.append(Outcome(mode, part, label, False, "; ".join(problems), values))


def _guarded(work) -> SweepReport:
    """A graph that cannot even be read is one more difference, not the end of the run."""
    directory, samples, modes, seed = work
    try:
        return sweep(directory, samples, modes, seed=seed)
    except Exception as exc:  # noqa: BLE001 - reported, and it fails the sweep
        report = SweepReport(directory.name)
        report.failures.append(Outcome("", "", "reading", False,
                                       f"{type(exc).__name__}: {exc}"[:300], {}))
        return report


def _reports(work, jobs: int):
    if jobs < 2 or len(work) < 2:
        yield from map(_guarded, work)
        return
    # A fresh process for each: the CAD kernel does not give its memory back.
    with get_context("spawn").Pool(jobs, maxtasksperchild=1) as pool:
        yield from pool.imap_unordered(_guarded, work)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="graph-sweep", description="Compare graphs with their scripts across settings.")
    parser.add_argument("cartridges", nargs="+", type=Path)
    parser.add_argument("--samples", type=int, default=12, help="random settings per mode")
    parser.add_argument("--seed", help="vary the random settings reproducibly for each cartridge")
    parser.add_argument("--mode", action="append", help="only this mode (repeatable)")
    parser.add_argument("--jobs", type=int, default=1, help="cartridges to sweep at once")
    parser.add_argument("--log", type=Path, help="add one JSON line per cartridge to this file")
    args = parser.parse_args(argv)
    if args.jobs < 1 or args.samples < 0:
        parser.error("--jobs must be positive and --samples cannot be negative")
    modes = set(args.mode) if args.mode else None
    work = [(d, args.samples, modes, args.seed) for d in args.cartridges]
    bad = 0
    for r in _reports(work, args.jobs):
        if args.log:
            row = {**asdict(r), "ok": r.ok, "seed": args.seed, "samples": args.samples}
            with args.log.open("a", encoding="utf-8") as log:
                log.write(json.dumps(row) + "\n")
        verdict = "SAME" if r.ok else ("NOTHING TO COMPARE" if not r.compared else "DIFFERENT")
        print(f"{verdict:<10} {r.slug}: {r.compared} compared in {len(r.modes)} modes, "
              f"{len(r.failures)} differ, {r.refused} refused by the cartridge's own rules, "
              f"{r.both_fail} where neither builds; worst gap {r.worst:.1e}")
        for text in r.unread_constraints:
            print(f"    constraint not read: {text}")
        for f in r.failures[:12]:
            print(f"    {f.mode}/{f.part} at {f.label}: {f.detail}")
        bad += not r.ok
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
