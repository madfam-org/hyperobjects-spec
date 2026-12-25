"""``graph-convert-soft``: draw the native node graph of one garment or many, and prove it.

A graph is kept only when the sweep finds that it drafts what the script drafts, and every
setting the garment offers changes something in it. The rest goes on the waiting list with
the reason.
"""

from __future__ import annotations

import argparse
import json
import re
import signal
import sys
from dataclasses import asdict
from multiprocessing import get_context
from pathlib import Path

from graph_census.soft_sweep import SoftReport, sweep, use_platform
from hyperobject_graph import validate

from ..symbolic import Unsupported
from .convert import WAYS, Converted, convert

#: Seconds one garment may take to convert, and then to sweep.
CONVERT_LIMIT, SWEEP_LIMIT = 120, 900


class TooSlow(BaseException):
    pass


def _stop(*_):
    raise TooSlow


def wired(manifest: str, modes: dict[str, str]) -> str:
    """The manifest's text with the graph of each mode after its script."""
    already = re.sub(r',?\s*"graph_file":\s*"[^"]*"', "", manifest)
    before = json.loads(already)
    files = iter([modes[m["id"]] for m in before["modes"]])
    lines, found = re.subn(
        r'^(\s*)("script_file":\s*"[^"]*")(,?)[ \t]*$',
        lambda m: f'{m[1]}{m[2]},\n{m[1]}"graph_file": "{next(files)}"{m[3]}', already,
        flags=re.M)
    if not found:
        lines = re.sub(r'("script_file":\s*"[^"]*")',
                       lambda m: f'{m[1]}, "graph_file": "{next(files)}"', already)
    after = json.loads(lines)
    if [m.pop("graph_file", None) for m in after["modes"]] != [
            modes[m["id"]] for m in before["modes"]] or before != after:
        raise ValueError("the manifest changed in more than its graphs")
    return lines


def written(doc: dict) -> str:
    """One line for each node, so that a change to a graph reads like a change to a script."""
    def short(value):
        return json.dumps(value, ensure_ascii=False)

    parts = []
    for key, value in doc.items():
        if isinstance(value, list) and value:
            rows = ",\n".join(f"  {short(v)}" for v in value)
            parts.append(f" {short(key)}: [\n{rows}\n ]")
        elif isinstance(value, dict) and value and key != "meta":
            rows = ",\n".join(f"  {short(k)}: {short(v)}" for k, v in value.items())
            parts.append(f" {short(key)}: {{\n{rows}\n }}")
        else:
            parts.append(f" {short(key)}: {short(value)}")
    return "{\n" + ",\n".join(parts) + "\n}\n"


def save(directory: Path, made: Converted):
    manifest = directory / "project.json"
    text = wired(manifest.read_text(encoding="utf-8"), made.modes)
    for name, doc in made.graphs.items():
        (directory / name).write_text(written(doc), encoding="utf-8")
    manifest.write_text(text, encoding="utf-8")


def _tried(directory: Path, samples: int, way: str) -> tuple[Converted, SoftReport]:
    from fc_spec.soft_pack import SOFT_PACK

    signal.alarm(CONVERT_LIMIT)
    made = convert(directory, way)
    for doc in made.graphs.values():
        problems = [str(p) for p in validate(doc, SOFT_PACK)]
        if problems:
            raise Unsupported(f"a graph the format refuses: {problems[0]}")
    signal.alarm(SWEEP_LIMIT)
    return made, sweep(directory, samples, graphs={
        mode: made.graphs[name] for mode, name in made.modes.items()})


def idle_text(idle: dict[str, list[str]]) -> str:
    """What is said of settings that change nothing."""
    names = {tuple(v) for v in idle.values()}
    if len(names) == 1:
        return "changes nothing in the pattern: " + ", ".join(next(iter(names)))
    return "changes nothing in the pattern: " + "; ".join(
        f"{', '.join(v)} (mode {m})" for m, v in idle.items())


def attempt(work) -> dict:
    """What came of one garment, as a line of the log."""
    directory, samples, save_it, platform = work
    sys.setrecursionlimit(20_000)
    use_platform(platform)
    signal.signal(signal.SIGALRM, _stop)
    row = {"slug": directory.name, "native": False, "why": ""}
    try:
        for way in WAYS:
            made, report = _tried(directory, samples, way)
            if report.ok or len(made.modes) == len(made.graphs):
                break
        row |= {k: v for k, v in asdict(report).items() if k != "slug"}
        row |= {"nodes": sum(len(d["nodes"]) for d in made.graphs.values()), "idle": made.idle}
        if not report.ok:
            first = report.failures[0] if report.failures else {"label": "", "detail": "nothing "
                                                                "the script drafts passes"}
            row["why"] = f"differs from the script at {first['label']}: {first['detail'][:300]}"
        elif made.idle:
            row["why"] = idle_text(made.idle)
        else:
            row["native"] = True
            if save_it:
                save(directory, made)
    except TooSlow:
        row["why"] = "takes too long to convert or to sweep"
    except Unsupported as exc:
        row["why"] = f"not converted: {exc}"
    except Exception as exc:  # noqa: BLE001 - one garment must not stop the others
        row["why"] = f"not converted: {type(exc).__name__}: {exc}"[:300]
    finally:
        signal.alarm(0)
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="graph-convert-soft", description=__doc__)
    parser.add_argument("cartridges", nargs="+", type=Path)
    parser.add_argument("--platform", type=Path, required=True,
                        help="a checkout of Fashion Cabinet: its kernel judges both drafts")
    parser.add_argument("--samples", type=int, default=24, help="random settings per mode")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--write", action="store_true",
                        help="save each graph that proves the same, and wire it")
    parser.add_argument("--log", type=Path, help="add one JSON line per garment to this file")
    args = parser.parse_args(argv)
    work = [(d, args.samples, args.write, args.platform) for d in args.cartridges]
    native = 0
    with get_context("spawn").Pool(args.jobs, maxtasksperchild=25) as pool:
        for row in pool.imap_unordered(attempt, work):
            native += row["native"]
            if args.log:
                with args.log.open("a", encoding="utf-8") as log:
                    log.write(json.dumps(row, ensure_ascii=False) + "\n")
            said = f"{row['compared']} settings, {row['nodes']} nodes" if row["native"] \
                else row["why"]
            print(f"{'native ' if row['native'] else 'waiting'} {row['slug']}: {said}")
            for failure in row.get("failures") or []:
                print(f"    {failure['label']}: {failure['detail'][:300]}")
    print(f"{native} native, {len(work) - native} waiting, of {len(work)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
