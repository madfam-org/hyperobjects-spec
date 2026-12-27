"""The judge of the sheet commons: is a graph's document its script's document, at every setting?

Both programs run in the sandbox that Pliego runs cartridges in. The two documents are compared
whole: every vertex, edge, fold, cut, score, face, sheet, join, motion, control, step, pose and
text. Saved proofs compare all metadata except the document digest. The exploratory
comparison ignores ``pliego:meta`` and file stamps. In either case, the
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

from .sheet_inputs import parsed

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


def document(run, script: Path, values: dict, mode: str, materials: str,
             *, sheets: list[str] | None = None, slug: str = "") -> tuple:
    """(document, its faults) of a program at one setting; (None, why) where it refuses."""
    # Pliego stamps these request fields over any partial metadata from a sheet builder.
    # Use the original cartridge for both snapshots, including the temporary graph program.
    meta = {"cartridge": slug or script.parent.name, "mode": mode, "params": values}
    try:
        _, doc = run.execute(str(script), values, meta, materials)
    except run.CartridgeError as exc:
        # The graph's require node and the original model signal domain errors this way.
        # Missing stock, policy failures and programming errors cannot count as agreement.
        if sheets is not None and (
                exc.kind != "cartridge" or not exc.detail.startswith("ValueError:")):
            raise ValueError(f"runner error ({exc.kind})") from exc
        return None, exc.detail if sheets is not None else str(exc)
    if sheets is not None:
        issues = doc.verify()
        if any(one.get("level") != "warning" for one in issues):
            raise ValueError("the kernel reports a document error")
        data = parsed(doc.to_json())
        ids = [sheet["id"] for sheet in data.get("pliego:sheets", [])]
        if sorted(ids) != sorted(sheets):
            raise ValueError("rendered sheets differ from the declared mode")
        return data, sorted(json.dumps(one, sort_keys=True, allow_nan=False) for one in issues)
    faults = sorted({str(one.get("kind") if isinstance(one, dict) else one)
                     for one in doc.verify()})
    return json.loads(doc.to_json()), faults


def difference(a, b, where: str = "") -> str | None:
    """The first place two documents differ, or None."""
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None:
        return None if a is b else f"{where}: {a!r} and {b!r}"
    if isinstance(a, int | float) and isinstance(b, int | float):
        if not math.isfinite(a) or not math.isfinite(b):
            return f"{where}: non-finite measurement"
        close = abs(a - b) <= CLOSE * max(1.0, abs(a) / 100.0)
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


def _normalized(doc: dict, strict: bool) -> dict:
    """Ignore production stamps, preserving source order and data in the original object."""
    result = {key: value for key, value in doc.items() if strict or key not in _STAMPS}
    if strict and "pliego:meta" in doc:
        # Digests necessarily differ when two equal physical values differ by rounding.
        result["pliego:meta"] = {k: v for k, v in doc["pliego:meta"].items() if k != "digest"}
    if isinstance(doc.get("pliego:joins"), list):
        result["pliego:joins"] = sorted(doc["pliego:joins"], key=lambda join: join["id"])
    sequence = doc.get("pliego:sequence") or {}
    if sequence.get("steps"):
        steps = []
        for original in sequence["steps"]:
            step = original.copy()
            for name in ("targets", "release"):  # the lines of one step move together
                if isinstance(step.get(name), list):
                    step[name] = sorted(step[name], key=repr)
            steps.append(step)
        result["pliego:sequence"] = {**sequence, "steps": steps}
    return result


def compared(script_doc: dict, graph_doc: dict, *, strict: bool = False) -> str | None:
    """The first difference. Saved proofs also compare the metadata, except the digest."""
    found = difference(_normalized(script_doc, strict), _normalized(graph_doc, strict))
    if found or strict:
        return found
    smallest = [(doc.get("pliego:meta") or {}).get("min_feature_mm")
                for doc in (script_doc, graph_doc)]
    return difference(*smallest, "smallest feature")


def sweep(run, script: Path, program: Path, mode: str, settings, materials: str,
          slug: str = "", stop_at: int = 3, *, sheets: list[str] | None = None) -> Verdict:
    """The verdict over many settings: ``settings`` yields (label, parameters)."""
    verdict = Verdict(slug, mode)
    cartridge = slug or script.parent.name
    for label, values in settings:
        verdict.settings += 1
        want, want_faults = document(run, script, values, mode, materials,
                                     sheets=sheets, slug=cartridge)
        got, got_faults = document(run, program, values, mode, materials,
                                   sheets=sheets, slug=cartridge)
        if want is None and got is None:
            # A generated formula error is not evidence for the source's range check.
            if sheets is not None and want_faults != got_faults:
                verdict.differ.append((label, "refusal reasons differ"))
            else:
                verdict.refused += 1
        elif want is None or got is None:
            which = "graph" if got is None else "script"
            why = got_faults if got is None else want_faults
            verdict.differ.append((label, f"only the {which} refuses: {why}"[:400]))
        else:
            found = compared(want, got, strict=sheets is not None)
            if found is None and sheets is not None and got_faults != want_faults:
                found = "kernel diagnostics differ"
            if found is None and set(got_faults) - set(want_faults):
                found = f"the graph has faults the script has not: {got_faults}"
            if found:
                verdict.differ.append((label, found))
        if len(verdict.differ) >= stop_at:
            break
    return verdict
