"""The entry gate: a new hyperobject needs a native graph, and the backlog only shrinks.

Each commons commits a **waiting list**: the cartridges that had no native graph on the
day the gate went in. The gate fails when

* a cartridge that is not on the list has no native graph (a new one, or one that lost
  the graph it had);
* a cartridge on the list now has one, so its entry must go. Left in place, the entry
  would let the graph be removed again unnoticed;
* an entry names a cartridge the commons no longer has;
* the list holds a name the list it is compared with does not. Without this a pull
  request could add itself to the list and pass.
"""

from __future__ import annotations

from collections.abc import Iterable

from .census import CartridgeRow


def waiting_list(rows: Iterable[CartridgeRow]) -> list[str]:
    return sorted(r.slug for r in rows if r.status != "native")


def _why(row: CartridgeRow) -> str:
    details = [f"mode '{m.id}': {'; '.join(m.reasons)}" for m in row.modes if m.reasons]
    return " | ".join([row.status, *row.reasons, *details])


def gate_problems(
    rows: Iterable[CartridgeRow],
    waiting: Iterable[str],
    before: Iterable[str] | None = None,
) -> list[str]:
    """Every reason the gate is closed; empty when it is open.

    ``before`` is the waiting list on the branch being merged into.
    """
    by_slug = {r.slug: r for r in rows}
    waiting = set(waiting)
    problems = [
        f"{slug}: needs a native graph ({_why(row)})"
        for slug, row in sorted(by_slug.items())
        if row.status != "native" and slug not in waiting
    ]
    for slug in sorted(waiting):
        if slug not in by_slug:
            problems.append(f"{slug}: on the waiting list, and not in the commons")
        elif by_slug[slug].status == "native":
            problems.append(f"{slug}: has a native graph now; take it off the waiting list")
    if before is not None:
        problems += [
            f"{slug}: added to the waiting list, which only shrinks"
            for slug in sorted(waiting - set(before))
        ]
    return problems
