"""``graph-convert``: draft the native node graph of one cartridge or many."""

from __future__ import annotations

import argparse
import json
import re
import signal
import sys
from multiprocessing import get_context
from pathlib import Path

from y4d_spec.graph import graph_engine

from .convert import convert
from .symbolic import Unsupported

#: Seconds one cartridge may take. A script that needs more branches than this follows
#: is better drawn by hand.
LIMIT = 90


def wired(manifest: str, graph: str, bound: dict | None = None) -> str:
    """Wire every mode and any text inputs, preserving existing bindings and metadata."""
    expected = json.loads(manifest)
    for mode in expected["modes"]:
        mode["graph_file"] = graph
    parameters = {p["id"]: p for p in expected.get("parameters", [])}
    for name, targets in (bound or {}).items():
        if name not in parameters:
            raise ValueError(f"unrecognized text parameter {name}")
        spec = parameters[name]
        if "binding" in spec:
            old = spec["binding"]
            if sorted(old if isinstance(old, list) else [old]) != sorted(targets):
                raise ValueError(f"parameter {name} already has a different binding")
        else:
            spec["binding"] = targets[0] if len(targets) == 1 else targets

    # Preserve the original layout when inserting just a graph after a script.
    already = re.sub(r',?\s*"graph_file":\s*"[^"]*"', "", manifest)
    lines, found = re.subn(
        r'^(\s*)("cq_file":\s*"[^"]*")(,?)[ \t]*$',
        lambda m: f'{m[1]}{m[2]},\n{m[1]}"graph_file": "{graph}"{m[3]}', already, flags=re.M)
    if not found:
        lines = re.sub(r'("cq_file":\s*"[^"]*")', lambda m: f'{m[1]}, "graph_file": "{graph}"',
                       already)
    try:
        if json.loads(lines) == expected:
            return lines
    except json.JSONDecodeError:
        # A graph can precede the script in an existing mode.
        pass
    return json.dumps(expected, indent=2, ensure_ascii=False) + "\n"


def written(doc: dict) -> str:
    """Keep the readable layout when it fits the engine's saved-file limit."""
    text = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
    if len(text.encode("utf-8")) > graph_engine.MAX_GRAPH_BYTES:
        text = json.dumps(doc, separators=(",", ":"), ensure_ascii=False) + "\n"
        if len(text.encode("utf-8")) > graph_engine.MAX_GRAPH_BYTES:
            raise Unsupported(f"graph file exceeds {graph_engine.MAX_GRAPH_BYTES} bytes")
    return text


def draft(directory: Path) -> tuple[str, str, dict | None]:
    """(the cartridge, "" or why it has no graph, the graph)."""
    return _prepared(directory)[:3]


def _prepared(directory: Path) -> tuple[str, str, dict | None, str | None]:
    """Verify the graph and its final bindings together before writing either file."""
    def stop(*_):
        raise Unsupported(f"took more than {LIMIT} s")

    previous = signal.signal(signal.SIGALRM, stop)
    signal.alarm(LIMIT)
    try:
        bound = {}
        doc, needs = convert(directory, bound)
        if needs:
            return directory.name, f"needs {', '.join(sorted(needs))}", None, None
        manifest = (directory / "project.json").read_text(encoding="utf-8")
        text = wired(manifest, f"{directory.name}.graph.json", bound)
        written(doc)
        bindings = graph_engine.extract_bindings(json.loads(text).get("parameters", []))
        graph_engine.transpile(doc, bindings)
        return directory.name, "", doc, text
    except Unsupported as exc:
        return directory.name, str(exc), None, None
    except RecursionError:
        return directory.name, "a formula nested too deep", None, None
    except Exception as exc:  # noqa: BLE001 - one cartridge must not stop the others
        return directory.name, f"{type(exc).__name__}: {exc}"[:200], None, None
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="graph-convert", description="Draft native node graphs from CadQuery scripts. "
        "A draft counts for nothing until graph-sweep finds it equal to its script.")
    parser.add_argument("cartridges", nargs="+", type=Path)
    parser.add_argument("--write", action="store_true",
                        help="save each graph and wire it into the manifest")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--waiting", type=Path, help="save the reasons for the rest here")
    args = parser.parse_args(argv)
    # Threads and the CAD kernel do not survive a fork.
    with get_context("spawn").Pool(args.jobs, maxtasksperchild=40) as pool:
        rows = list(pool.imap(_prepared, args.cartridges))
    waiting = {}
    for directory, (slug, why, doc, text) in zip(args.cartridges, rows, strict=True):
        if doc is None:
            waiting[slug] = why
            print(f"waiting  {slug}: {why}")
            continue
        print(f"drafted  {slug}: {len(doc['nodes'])} nodes")
        if args.write:
            name = f"{slug}.graph.json"
            manifest = directory / "project.json"
            (directory / name).write_text(written(doc), encoding="utf-8")
            manifest.write_text(text, encoding="utf-8")
    print(f"{len(rows) - len(waiting)} drafted, {len(waiting)} waiting")
    if args.waiting:
        args.waiting.write_text(json.dumps(waiting, indent=1, sort_keys=True) + "\n",
                                encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
