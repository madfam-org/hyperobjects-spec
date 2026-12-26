"""The judge of the sheet commons: is a graph's document its script's document, at every setting?

Both programs run in the sandbox that Pliego runs cartridges in. The two documents are compared
whole: every vertex, edge, fold, cut, score, face, sheet, join, motion, control, step, pose and
text. Only ``pliego:meta`` differs by design (it names the program that ran), and of that the
smallest intended feature still has to agree. A setting the script refuses must be refused by the
graph too.
"""

from __future__ import annotations

import json
import math
import sys
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

#: mm and degrees. The kernel writes six decimals, so two ways to the same number differ by one.
CLOSE = 2.5e-6
_STAMPS = ("pliego:meta", "file_creator", "file_author", "file_description")


@dataclass
class Verdict:
    slug: str
    mode: str
    settings: int = 0
    refused: int = 0
    differ: list[tuple[str, str]] = field(default_factory=list)

    @property
    def same(self) -> bool:
        return not self.differ and self.settings > self.refused


def runner(pliego_repo: Path):
    """Pliego's own sandbox runner, from a checkout of the platform."""
    engine = str(pliego_repo / "apps/api/services/engine")
    if engine not in sys.path:
        sys.path.insert(0, engine)
    import pliego_runner
    from pliego import linalg
    if not hasattr(linalg.svd, "kept"):
        linalg.svd = _once(linalg.svd)
    return pliego_runner


def _once(svd):
    """The kernel's own answer for the very same matrix, given again without working it out.

    A folding motion is solved twice at each setting, for the script and for the graph, and the
    kernel's routine gives the same digits for the same digits."""
    kept: OrderedDict = OrderedDict()

    def once(a, n, sweeps=80):
        key = (n, sweeps, tuple(map(tuple, a)))
        if key in kept:
            kept.move_to_end(key)
        else:
            kept[key] = svd(a, n, sweeps)
            if len(kept) > 400:
                kept.popitem(last=False)
        sigma, u, v = kept[key]
        return list(sigma), [list(row) for row in u], [list(row) for row in v]
    once.kept = kept
    return once


def document(run, script: Path, values: dict, mode: str, materials: str) -> tuple:
    """(document, its faults) of a program at one setting; (None, why) where it refuses."""
    try:
        _, doc = run.execute(str(script), values, {"mode": mode}, materials)
    except run.CartridgeError as exc:
        return None, f"{exc}"
    faults = sorted({str(one.get("kind") if isinstance(one, dict) else one)
                     for one in doc.verify()})
    return json.loads(doc.to_json()), faults


def difference(a, b, where: str = "") -> str | None:
    """The first place two documents differ, or None."""
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None:
        return None if a is b else f"{where}: {a!r} and {b!r}"
    if isinstance(a, int | float) and isinstance(b, int | float):
        close = abs(a - b) <= CLOSE * max(1.0, abs(a) / 100.0) or math.isnan(a) and math.isnan(b)
        return None if close else f"{where}: {a!r} and {b!r}"
    if type(a) is not type(b):
        return f"{where}: {a!r} and {b!r}"[:300]
    if isinstance(a, dict):
        if set(a) != set(b):
            return f"{where}: keys {sorted(set(a) ^ set(b))} are in one only"
        for key in a:
            found = difference(a[key], b[key], f"{where}/{key}")
            if found:
                return found
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{where}: {len(a)} and {len(b)} entries"
        for at, (one, other) in enumerate(zip(a, b, strict=True)):
            found = difference(one, other, f"{where}/{at}")
            if found:
                return found
        return None
    if a == b:
        return None
    if isinstance(a, str) and len(a) > 60:
        at = next((at for at, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), 0)
        a, b = f"…{a[max(0, at - 30):at + 40]}", f"…{b[max(0, at - 30):at + 40]}"
    return f"{where}: {a!r} and {b!r}"[:300]


def compared(script_doc: dict, graph_doc: dict) -> str | None:
    """What differs between a script's document and a graph's, or None."""
    a = {key: value for key, value in script_doc.items() if key not in _STAMPS}
    b = {key: value for key, value in graph_doc.items() if key not in _STAMPS}
    smallest = [(doc.get("pliego:meta") or {}).get("min_feature_mm")
                for doc in (script_doc, graph_doc)]
    for one in (a, b):  # joins hold at once, so their order says nothing
        if isinstance(one.get("pliego:joins"), list):
            one["pliego:joins"] = sorted(one["pliego:joins"], key=lambda join: join["id"])
        for step in (one.get("pliego:sequence") or {}).get("steps") or []:
            for name in ("targets", "release"):  # the lines of one step move together
                if isinstance(step.get(name), list):
                    step[name] = sorted(step[name], key=repr)
    return difference(a, b) or difference(*smallest, "smallest feature")


def sweep(run, script: Path, program: Path, mode: str, settings, materials: str,
          slug: str = "", stop_at: int = 3) -> Verdict:
    """The verdict over many settings: ``settings`` yields (label, parameters)."""
    verdict = Verdict(slug, mode)
    for label, values in settings:
        verdict.settings += 1
        want, want_faults = document(run, script, values, mode, materials)
        got, got_faults = document(run, program, values, mode, materials)
        if want is None or got is None:
            if want is None and got is None:
                verdict.refused += 1
                continue
            which = "graph" if got is None else "script"
            why = got_faults if got is None else want_faults
            verdict.differ.append((label, f"only the {which} refuses: {why}"[:400]))
        else:
            found = compared(want, got)
            if found is None and set(got_faults) - set(want_faults):
                found = f"the graph has faults the script has not: {got_faults}"
            if found:
                verdict.differ.append((label, found))
        if len(verdict.differ) >= stop_at:
            break
    return verdict
