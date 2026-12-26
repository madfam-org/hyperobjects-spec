"""``graph-census``: count native graphs across the commons, or gate one commons."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .census import STATUSES, CartridgeRow, census, nested_manifests, summarise
from .gate import gate_problems, waiting_list


def _table(summary: dict) -> str:
    head = ["", "total", *STATUSES]
    rows = [["all", summary["all"]]]
    rows += [[k, v] for k, v in summary["by_kernel"].items()]
    rows += [[f"  {k}", v] for k, v in summary["by_engine"].items()]
    lines = [head] + [[n, *(str(c[h]) for h in head[1:])] for n, c in rows]
    widths = [max(len(line[i]) for line in lines) for i in range(len(head))]
    return "\n".join(
        "  ".join(cell.ljust(w) if i == 0 else cell.rjust(w)
                  for i, (cell, w) in enumerate(zip(line, widths, strict=True)))
        for line in lines
    )


def _describe(row: CartridgeRow) -> str:
    lines = [f"{row.status:<10} {row.kernel}/{row.engine:<20} {row.slug}"]
    lines += [f"             {reason}" for reason in row.reasons]
    if row.status not in ("native", "none"):
        lines += [
            f"             mode {m.id}: {m.status}"
            + (f" ({'; '.join(m.reasons)})" if m.reasons else "")
            for m in row.modes if m.status != "native"
        ]
    return "\n".join(lines)


def _read_list(path: str) -> list[str]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    names = doc["waiting"]
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError(f"{path}: 'waiting' must be a list of cartridge names")
    return names


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="graph-census", description=__doc__)
    parser.add_argument("commons", nargs="+", type=Path, help="a commons checkout")
    parser.add_argument("--json", type=Path, help="also write every row to this file")
    parser.add_argument("--list", action="store_true",
                        help="print every hyperobject, not only the ones that need reading")
    gate = parser.add_argument_group("entry gate (one commons)")
    gate.add_argument("--gate", metavar="FILE", help="the committed waiting list")
    gate.add_argument("--before", metavar="FILE", help="the list on the branch merged into")
    gate.add_argument("--write-waiting", metavar="FILE", help="write today's waiting list")
    args = parser.parse_args(argv)
    if (args.gate or args.write_waiting) and len(args.commons) != 1:
        parser.error("the gate reads one commons at a time")
    if args.before and not args.gate:
        parser.error("--before compares with --gate")

    per_commons: dict[Path, list[CartridgeRow]] = {}
    for root in args.commons:
        per_commons[root] = census(root)
        if not per_commons[root]:
            print(f"graph-census: no hyperobject under {root}", file=sys.stderr)
            return 2
    rows = [r for group in per_commons.values() for r in group]

    for row in rows:
        if args.list or row.reasons or row.status not in ("native", "none"):
            print(_describe(row))
    for root in args.commons:
        for path in nested_manifests(root):
            print(f"not counted  {root}/{path} (a manifest inside another cartridge)")
    print(_table(summarise(rows)))

    if args.json:
        args.json.write_text(json.dumps(
            {"summary": summarise(rows), "hyperobjects": [r.as_dict() for r in rows]},
            indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.write_waiting:
        Path(args.write_waiting).write_text(
            json.dumps({"waiting": waiting_list(rows)}, indent=1) + "\n", encoding="utf-8")
    if args.gate:
        problems = gate_problems(
            rows, _read_list(args.gate), _read_list(args.before) if args.before else None)
        for problem in problems:
            print(f"FAIL {problem}")
        verdict = f"closed, {len(problems)} to fix" if problems else "open"
        print(f"graph-census gate: {verdict}")
        return 1 if problems else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
