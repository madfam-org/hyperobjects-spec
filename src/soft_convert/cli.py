"""``soft-convert``: write graphs for a soft commons, prove them, and count what is left."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import signal
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from hyperobject_graph import source_digest_problems

from .convert import convert, read_local, script_name
from .prove import RANDOM, SEED, compare, prove
from .symbols import Unsupported

GRAPH = "main.graph.json"


class _TooSlow(BaseException):
    pass


def _late(*_):
    raise _TooSlow


def _saved(directory: Path, row: dict) -> tuple[dict, bytes, dict]:
    """Check the graph the modes actually name. Never replace it with a fresh conversion."""
    manifest_bytes = read_local(directory, "project.json")
    row["manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
    manifest = json.loads(manifest_bytes)
    modes = manifest.get("modes") or []
    if not modes or any(m.get("graph_file") != GRAPH for m in modes):
        raise Unsupported(f"each mode must name {GRAPH}")
    script = script_name(manifest)
    raw = read_local(directory, GRAPH)
    row["sha256"] = hashlib.sha256(raw).hexdigest()
    doc = json.loads(raw)
    sources = doc.get("provenance", {}).get("sources", [])
    oracles = [s for s in sources if s.get("role") == "oracle"]
    if len(oracles) != 1 or oracles[0].get("path") != script:
        raise Unsupported(f"the graph must name {script} as its oracle")
    source = read_local(directory, script)
    problems = source_digest_problems(
        doc, lambda path: source if path == script else read_local(directory, path))
    if problems:
        raise Unsupported(str(problems[0]))
    row["source_sha256"] = oracles[0]["sha256"]
    return manifest, source, doc


def _row(job) -> dict:
    directory, out, count, seed, limit, proving, saved = job
    row = {"slug": directory.name, "status": "refused", "why": "", "nodes": 0,
           "seed": seed if proving else None, "random": count if proving else 0}
    started = time.time()
    signal.signal(signal.SIGALRM, _late)
    signal.alarm(limit)
    try:
        # A setting the proof finds wrong joins the samples, and the script is read again.
        wrong: list[dict] = []
        for _ in range(1 if saved else 3):
            if saved:
                manifest, source, doc = _saved(directory, row)
            else:
                doc = convert(directory, wrong)
            row.update(nodes=len(doc["nodes"]), status="checking" if proving else "written")
            if not proving:
                break
            verdict = (compare(manifest, source, doc, count, seed) if saved
                       else prove(directory, doc, count, seed))
            row.update(settings=verdict.settings, refused=verdict.refused, idle=verdict.idle)
            if verdict.equal:
                row.update(status="equal", why="")
                break
            row["status"] = "differs"
            row["why"] = "; ".join(verdict.problems) or (
                f"idle: {', '.join(verdict.idle)}" if not verdict.differ else
                f"{len(verdict.differ)} of {verdict.settings}: {verdict.differ[0][:2]}")
            if verdict.problems or not verdict.differ:
                break
            wrong += [values for _, _, values in verdict.differ if values]
        if out and row["status"] in ("equal", "written"):
            target = out / f"{directory.name}.graph.json"
            target.write_text(dump(doc), encoding="utf-8")
    except Unsupported as exc:
        row.update(status="refused", why=str(exc))
    except _TooSlow:
        row["why"] = f"more than {limit} seconds, {row['status']}"
        row["status"] = "refused"
    except RecursionError:
        row.update(status="refused", why="a formula too deep to follow")
    except Exception as exc:  # noqa: BLE001 - one bad cartridge must not end the count
        row.update(status="refused", why=f"converter: {type(exc).__name__}: {exc}"[:300])
    finally:
        signal.alarm(0)
    row["seconds"] = round(time.time() - started, 1)
    return row


def dump(doc: dict) -> str:
    """A graph as a file: one node, formula or parameter a line, so a change reads as one."""
    lines = ["{"]
    for i, (key, value) in enumerate(doc.items()):
        comma = "," if i < len(doc) - 1 else ""
        if key in ("derived", "nodes"):
            lines.append(f' "{key}": [')
            lines += [f"  {json.dumps(v, ensure_ascii=False)}{',' if j < len(value) - 1 else ''}"
                      for j, v in enumerate(value)]
            lines.append(f" ]{comma}")
        elif key == "parameters":
            lines.append(f' "{key}": {{')
            lines += [f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}"
                      f"{',' if j < len(value) - 1 else ''}"
                      for j, (k, v) in enumerate(value.items())]
            lines.append(f" }}{comma}")
        else:
            lines.append(f" {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}{comma}")
    return "\n".join([*lines, "}", ""])


def reason(row: dict) -> str:
    """A refusal without the names and numbers that make each one look new."""
    return re.sub(r"'[^']*'|\d+(\.\d+)?", "·", row["why"])[:110]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="soft-convert", description=__doc__)
    parser.add_argument("commons", type=Path)
    parser.add_argument("slugs", nargs="*")
    parser.add_argument("--out", type=Path, help="write the graphs here, as <slug>.graph.json")
    parser.add_argument("--report", type=Path, help="write one JSON row per cartridge here")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--limit", type=int, default=900, help="seconds for one cartridge")
    parser.add_argument("--random", type=int, default=RANDOM, help="random settings to prove")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--no-proof", action="store_true", help="only write; nothing is proven")
    parser.add_argument("--check-saved", action="store_true",
                        help="compare the existing main.graph.json without regenerating it")
    args = parser.parse_args(argv)
    if args.check_saved and (args.no_proof or args.out):
        parser.error("--check-saved cannot be combined with --no-proof or --out")
    if args.random < 0 or args.jobs < 1 or args.limit < 0:
        parser.error("--jobs must be positive and --random and --limit cannot be negative")
    found = sorted(p.parent for p in args.commons.glob("*/project.json"))
    missing = set(args.slugs) - {d.name for d in found}
    if missing:
        parser.error("unknown cartridge(s): " + ", ".join(sorted(missing)))
    found = [d for d in found if not args.slugs or d.name in args.slugs]
    if not found:
        parser.error(f"no cartridge under {args.commons}")
    if args.check_saved and args.report:
        path = args.report.resolve()
        if any(path.is_relative_to(d.resolve()) for d in found):
            parser.error("write the saved-graph report outside the checked cartridges")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
    jobs = [(d, args.out, args.random, args.seed, args.limit, not args.no_proof, args.check_saved)
            for d in found]
    rows = []
    with ProcessPoolExecutor(args.jobs) as pool:
        for done in as_completed([pool.submit(_row, job) for job in jobs]):
            rows.append(done.result())
            if args.report:
                args.report.write_text("\n".join(map(json.dumps, rows)) + "\n", encoding="utf-8")
    rows.sort(key=lambda r: r["slug"])
    print(json.dumps(Counter(r["status"] for r in rows)), f"of {len(rows)}")
    for (status, why), n in Counter(
            (r["status"], reason(r)) for r in rows if r["why"]).most_common(60):
        print(f"{n:5} {status:8} {why}")
    return 0 if all(r["status"] in ("equal", "written") for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
