"""Draft a native graph for each mode of a sheet cartridge from its own script.

    python -m graph_convert.sheet.convert CARTRIDGE --pliego CHECKOUT --out DIR [--strict]
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from itertools import chain
from pathlib import Path

import hyperobject_graph as core
from graph_census import sheet_sweep
from graph_census.sheet_inputs import Project
from graph_census.sheet_proof import platform
from graph_census.sweep import _scoped, _snap, settings

from . import fit, model_gaps, tagged, terms, tracing


class UnsupportedModel(fit.Gap):
    """The first successful trace that the draft cannot represent."""

    def __init__(self, gaps: list[str]):
        super().__init__("; ".join(gaps))
        self.gaps = gaps


def _mixed_pose(model) -> bool:
    """A per-sheet pose may leave some sheets flat, but the pack shapes all or none."""
    targets = getattr(model, "targets", None) or {}
    for pose in (getattr(model, "initial", None), *targets.values()):
        if not isinstance(pose, dict) or "angles" in pose or "root" in pose:
            continue
        shaped = [callable(pose.get(sheet.id)) for sheet in model.sheets]
        if any(shaped) and not all(shaped):
            return True
    return False


def traces_of(recorder, folder: Path, manifest: dict, mode: dict,
              samples: int, seconds: float, *, source: bytes | None = None,
              strict: bool = False) -> tuple:
    """Runs of the script at many settings, as many as fit in the time given."""
    from . import record

    script = folder / mode.get("script_file", "main.py")
    if source is None:
        source = script.read_bytes()
    code = tracing.changed(source.decode("utf-8"), str(script))
    out, refused, started = [], [], time.monotonic()
    least = 4 + sum(len(record.options_of(spec)) or 2 for spec in manifest["parameters"])
    sample = drafting(manifest, mode, samples, f"draft/{folder.name}")
    for _, values in chain(sample, _count_corners(manifest, mode, out)):
        trace = recorder.run(code, str(script), values, manifest, mode["id"])
        if trace.error is None and isinstance(trace.model, record.pliego.Sheet):
            trace.model = record.pliego.Assembly([trace.model])
        if trace.error is None and _mixed_pose(trace.model):
            raise UnsupportedModel(["a pose must give a shape to every sheet or none"])
        if strict and trace.error is None:
            gaps = model_gaps([trace.model])
            if gaps:
                raise UnsupportedModel(gaps)
            # The saved comparison requires the mode's exact sheet IDs. A successful
            # trace with different IDs cannot pass, even if the graph copies it.
            if sorted(s.id for s in trace.model.sheets) != sorted(mode["sheets"]):
                raise UnsupportedModel(["traced sheet IDs differ from the declared mode"])
        (out if trace.error is None else refused).append(trace)
        spent = time.monotonic() - started
        if spent > seconds and (len(out) + len(refused) >= least or spent > 4 * seconds):
            break
    if not out:
        raise fit.Gap(f"the script refuses every setting: {trace.error}")
    return out, refused


def _count_corners(manifest, mode, traces):
    """Cross a requested count with the length used to cap it in a traced comparison."""
    sliders = [p for p in _scoped(manifest, mode["id"]) if p.get("type") == "slider"]
    counts = {p["id"]: p for p in sliders if p.get("unit") == "count"}
    lengths = {p["id"]: p for p in sliders if p.get("unit") == "mm" and p.get("step")}
    if not counts or not lengths:
        return
    pairs = set()
    for trace in traces:
        for test in trace.run.tests:
            if test.op != "cmp" or test.args[0] in ("==", "!="):
                continue
            count, limit = test.args[1:]
            if count.op != "var" or count.args[0] not in counts:
                count, limit = limit, count
            if count.op != "var" or count.args[0] not in counts:
                continue
            if limit.op == "var" and limit.args[0] in trace.run.named:
                _, limit = trace.run.named[limit.args[0]]
            read = {v.args[0] for v in terms.leaves(limit, "var")}
            if len(read) == 1 and read <= lengths.keys() and not terms.leaves(limit, "loop"):
                pairs.add((count.args[0], read.pop()))
    # An endpoint alone can make a varying cap appear constant. Include a neighbouring
    # step and an interior point. These extra training runs share the trace time limit.
    base = {p["id"]: p["default"] for p in manifest["parameters"]}
    for count, name in sorted(pairs)[:4]:
        size = lengths[name]
        low = size["min"]
        quarter = low + (size["default"] - low) / 4
        for length in dict.fromkeys((low, _snap(size, low + size["step"]), _snap(size, quarter))):
            values = {**base, count: counts[count]["max"], name: length}
            if not any(t.params == values for t in traces):
                yield "count limit", values


def drafting(manifest: dict, mode: dict, samples: int, seed: str):
    """The sweep's settings, each choice first, then every pair of choices.

    A slow script is run as often as there is time for, so what a table cannot do without
    comes before what only confirms a formula."""
    from . import record

    words = {spec["id"] for spec in manifest["parameters"]
             if isinstance(spec["default"], str | bool)}

    def turn(label: str) -> int:
        name = label.split("=")[0].removesuffix(" flipped")
        return 0 if label == "defaults" else 1 if name in words else 2 if "=" in label else \
            4 if label.startswith("random") and int(label.split()[1]) > 4 else 3
    yield from sorted(settings(manifest, mode["id"], samples, seed), key=lambda e: turn(e[0]))
    base = {spec["id"]: spec["default"] for spec in manifest["parameters"]}
    words = [(spec["id"], record.options_of(spec) or [False, True])
             for spec in manifest["parameters"] if isinstance(spec["default"], str | bool)
             and (record.options_of(spec) or isinstance(spec["default"], bool))]
    pairs = [{a: x, b: y} for at, (a, some) in enumerate(words) for b, more in words[at + 1:]
             for x in some for y in more if x != base[a] and y != base[b]]
    for pair in pairs[:: max(1, len(pairs) // 40)]:
        yield "pair", {**base, **pair}


def draft(folder: Path, mode_id: str, samples: int = 24, seconds: float = 60.0,
          *, project: Project | None = None, strict: bool = False) -> tuple:
    """(graph, gaps) for one mode."""
    from . import record
    from .build import Plan

    project = project or Project.read(folder, validate=False)
    manifest = project.manifest
    mode = next(one for one in manifest["modes"] if one["id"] == mode_id)
    for kept in (tracing.BOOLEANS, tracing._WORKED, terms.MADE, tagged.OPTIONS,
                 tagged.BOUNDS.of, tagged.BOUNDS.whole):
        kept.clear()
    with record.recording() as recorder:
        traces, refused = traces_of(
            recorder, folder, manifest, mode, samples, seconds,
            source=project.scripts[mode.get("script_file", "main.py")], strict=strict)
        plan = Plan(traces, manifest, mode_id, refused)
        graph = plan.build()
    project.stamp(graph, mode, plan.gaps)
    return graph, plan.gaps


def _compare(runtime, project, mode, graph, args):
    if args.strict:
        project.validate_graph(graph, mode)
        code = core.transpile(graph, runtime, source_name=project.filename(mode),
                              parameters=project.manifest["parameters"])
    else:
        code = runtime.engine.transpile(graph, None, project.folder.name)
    with tempfile.TemporaryDirectory() as temp:
        original, program = Path(temp) / "oracle.py", Path(temp) / "graph.py"
        original.write_bytes(project.scripts[mode.get("script_file", "main.py")])
        program.write_text(code, encoding="utf-8")
        return sheet_sweep.sweep(
            runtime.runner, original, program, mode["id"],
            settings(project.manifest, mode["id"], args.check, "draft check"),
            str(runtime.materials), project.folder.name,
            sheets=mode["sheets"] if args.strict else None)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cartridges", nargs="+", type=Path)
    parser.add_argument("--pliego", type=Path, required=True, help="a checkout of the platform")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--check", type=int, default=4,
                        help="random settings to compare at; -1 only drafts")
    parser.add_argument("--samples", type=int, default=24)
    parser.add_argument("--seconds", type=float, default=40.0)
    parser.add_argument("--strict", action="store_true",
                        help="fail if any mode is incomplete, unverified or differs")
    args = parser.parse_args(argv)
    if args.strict and args.check < 0:
        parser.error("--strict requires a comparison (--check >= 0)")
    failed = False
    sys.setrecursionlimit(20000)
    if len({folder.name for folder in args.cartridges}) != len(args.cartridges):
        parser.error("duplicate cartridge slug")
    if any(args.out.resolve().is_relative_to(p.resolve()) for p in args.cartridges):
        parser.error("write drafts outside the cartridges")
    runtime = None
    for folder in args.cartridges:
        try:
            project = Project.read(folder, validate=args.strict)
            runtime = runtime or platform(args.pliego)
        except (ImportError, OSError, ValueError, KeyError, TypeError) as exc:
            print(json.dumps({"slug": folder.name, "error": str(exc)[:300]}), flush=True)
            failed = True
            continue
        drafts = {}
        for mode in project.manifest["modes"]:
            line = {"slug": folder.name, "mode": mode["id"]}
            started = time.monotonic()
            name = args.out / project.filename(mode)
            try:
                graph, gaps = draft(folder, mode["id"], args.samples, args.seconds,
                                    project=project, strict=args.strict)
                line.update(nodes=len(graph["nodes"]), gaps=gaps)
                data = json.dumps(graph, indent=1, ensure_ascii=False, allow_nan=False) + "\n"
                if not args.strict:
                    drafts[name] = data
                if args.check >= 0 and not (args.strict and gaps):
                    verdict = _compare(runtime, project, mode, graph, args)
                    line.update(same=verdict.same, settings=verdict.settings,
                                refused=verdict.refused, differ=verdict.differ)
                if not gaps and line.get("same"):
                    drafts[name] = data
                else:
                    failed = True
            except UnsupportedModel as exc:
                failed = True
                line.update(nodes=0, gaps=exc.gaps)
            except Exception as exc:  # noqa: BLE001 - one cartridge must not stop the others
                failed = True
                import traceback
                line["error"] = f"{type(exc).__name__}: {exc}"[:300]
                line["at"] = [f"{Path(f.filename).name}:{f.lineno}" for f in
                              traceback.extract_tb(exc.__traceback__)[-4:]]
            line["seconds"] = round(time.monotonic() - started, 1)
            print(json.dumps(line, ensure_ascii=False), flush=True)
        # A failed mode cannot publish a partial strict draft for this cartridge.
        if drafts and (not args.strict or len(drafts) == len(project.manifest["modes"])):
            args.out.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=args.out) as temp:
                for name, data in drafts.items():
                    temporary = Path(temp) / name.name
                    temporary.write_text(data, encoding="utf-8")
                    temporary.replace(name)
    return int(args.strict and failed)


if __name__ == "__main__":
    raise SystemExit(main())
