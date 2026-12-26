"""Draft a native graph for each mode of a sheet cartridge from its own script.

    python -m graph_convert.sheet.convert CARTRIDGE --pliego CHECKOUT [--out DIR] [--check N]
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from graph_census import sheet_sweep
from graph_census.sweep import settings

from . import fit, record, tagged, terms, tracing
from .build import Plan


def traces_of(recorder, folder: Path, manifest: dict, mode: dict,
              samples: int, seconds: float) -> tuple:
    """Runs of the script at many settings, as many as fit in the time given."""
    script = folder / mode.get("script_file", "main.py")
    code = tracing.changed(script.read_text(encoding="utf-8"), str(script))
    out, refused, started = [], [], time.monotonic()
    least = 4 + sum(len(record.options_of(spec)) or 2 for spec in manifest["parameters"])
    for _, values in drafting(manifest, mode, samples, f"draft/{folder.name}"):
        trace = recorder.run(code, str(script), values, manifest, mode["id"])
        if trace.error is None and isinstance(trace.model, record.pliego.Sheet):
            trace.model = record.pliego.Assembly([trace.model])
        (out if trace.error is None else refused).append(trace)
        spent = time.monotonic() - started
        if spent > seconds and (len(out) + len(refused) >= least or spent > 4 * seconds):
            break
    if not out:
        raise fit.Gap(f"the script refuses every setting: {trace.error}")
    return out, refused


def drafting(manifest: dict, mode: dict, samples: int, seed: str):
    """The sweep's settings, each choice first, then every pair of choices.

    A slow script is run as often as there is time for, so what a table cannot do without
    comes before what only confirms a formula."""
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


def draft(folder: Path, mode_id: str, samples: int = 24, seconds: float = 60.0) -> tuple:
    """(graph, gaps) for one mode."""
    manifest = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    mode = next(one for one in manifest["modes"] if one["id"] == mode_id)
    for kept in (tracing.BOOLEANS, tracing._WORKED, terms.MADE, tagged.OPTIONS,
                 tagged.BOUNDS.of, tagged.BOUNDS.whole):
        kept.clear()
    with record.recording() as recorder:
        traces, refused = traces_of(recorder, folder, manifest, mode, samples, seconds)
        plan = Plan(traces, manifest, mode_id, refused)
        graph = plan.build()
    return graph, plan.gaps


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
    run = sheet_sweep.runner(args.pliego)
    import graph_engine
    args.out.mkdir(parents=True, exist_ok=True)
    for folder in args.cartridges:
        manifest = json.loads((folder / "project.json").read_text(encoding="utf-8"))
        for mode in manifest["modes"]:
            line = {"slug": folder.name, "mode": mode["id"]}
            started = time.monotonic()
            name = args.out / f"{folder.name}.{mode['id']}.json"
            try:
                graph, gaps = draft(folder, mode["id"], args.samples, args.seconds)
                name.write_text(json.dumps(graph, indent=1, ensure_ascii=False) + "\n",
                                encoding="utf-8")
                line.update(nodes=len(graph["nodes"]), gaps=gaps)
                if args.check < 0:
                    line["seconds"] = round(time.monotonic() - started, 1)
                    print(json.dumps(line, ensure_ascii=False), flush=True)
                    continue
                with tempfile.TemporaryDirectory() as temp:
                    program = Path(temp) / "graph.py"
                    program.write_text(graph_engine.transpile(graph, None, folder.name),
                                       encoding="utf-8")
                    verdict = sheet_sweep.sweep(
                        run, folder / mode.get("script_file", "main.py"), program, mode["id"],
                        settings(manifest, mode["id"], args.check, "draft check"),
                        str(args.pliego / "materials"), folder.name)
                line.update(same=verdict.same, settings=verdict.settings, differ=verdict.differ)
                if gaps or not verdict.same:
                    failed = True
            except Exception as exc:  # noqa: BLE001 - one cartridge must not stop the others
                failed = True
                import traceback
                line["error"] = f"{type(exc).__name__}: {exc}"[:300]
                line["at"] = [f"{Path(f.filename).name}:{f.lineno}" for f in
                              traceback.extract_tb(exc.__traceback__)[-4:]]
            line["seconds"] = round(time.monotonic() - started, 1)
            print(json.dumps(line, ensure_ascii=False), flush=True)
    return int(args.strict and failed)


if __name__ == "__main__":
    raise SystemExit(main())
