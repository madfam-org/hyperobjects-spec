"""``graph-convert``: draft the native node graph of one cartridge or many."""

from __future__ import annotations

import argparse
import json
import re
import signal
import sys
from multiprocessing import get_context
from pathlib import Path

from .convert import convert
from .symbolic import Unsupported

#: Seconds one cartridge may take. A script that needs more branches than this follows
#: is better drawn by hand.
LIMIT = 90


def wired(manifest: str, graph: str) -> str:
    """The manifest's text with every mode's script followed by its graph."""
    already = re.sub(r',?\s*"graph_file":\s*"[^"]*"', "", manifest)
    lines, found = re.subn(
        r'^(\s*)("cq_file":\s*"[^"]*")(,?)[ \t]*$',
        lambda m: f'{m[1]}{m[2]},\n{m[1]}"graph_file": "{graph}"{m[3]}', already, flags=re.M)
    if not found:
        lines = re.sub(r'("cq_file":\s*"[^"]*")', lambda m: f'{m[1]}, "graph_file": "{graph}"',
                       already)
    before, after = json.loads(manifest), json.loads(lines)
    for mode in after["modes"]:
        mode.pop("graph_file", None)
    for mode in before["modes"]:
        mode.pop("graph_file", None)
    if before != after:
        raise ValueError("the manifest changed in more than its graph")
    return lines


def written(doc: dict) -> str:
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def draft(directory: Path) -> tuple[str, str, dict | None]:
    """(the cartridge, "" or why it has no graph, the graph)."""
    def stop(*_):
        raise Unsupported(f"took more than {LIMIT} s")

    signal.signal(signal.SIGALRM, stop)
    signal.alarm(LIMIT)
    try:
        doc, needs = convert(directory)
        why = f"needs {', '.join(sorted(needs))}" if needs else ""
        return directory.name, why, None if needs else doc
    except Unsupported as exc:
        return directory.name, str(exc), None
    except RecursionError:
        return directory.name, "a formula nested too deep", None
    except Exception as exc:  # noqa: BLE001 - one cartridge must not stop the others
        return directory.name, f"{type(exc).__name__}: {exc}"[:200], None
    finally:
        signal.alarm(0)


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
        rows = list(pool.imap(draft, args.cartridges))
    waiting = {}
    for directory, (slug, why, doc) in zip(args.cartridges, rows, strict=True):
        if doc is None:
            waiting[slug] = why
            print(f"waiting  {slug}: {why}")
            continue
        print(f"drafted  {slug}: {len(doc['nodes'])} nodes")
        if args.write:
            name = f"{slug}.graph.json"
            manifest = directory / "project.json"
            text = wired(manifest.read_text(encoding="utf-8"), name)
            (directory / name).write_text(written(doc), encoding="utf-8")
            manifest.write_text(text, encoding="utf-8")
    print(f"{len(rows) - len(waiting)} drafted, {len(waiting)} waiting")
    if args.waiting:
        args.waiting.write_text(json.dumps(waiting, indent=1, sort_keys=True) + "\n",
                                encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
