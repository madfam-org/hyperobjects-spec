"""Does a garment's graph draft the same pattern as the script it replaces, at any setting?

The soft counterpart of ``sweep.py``, over the same settings: the defaults and every preset,
each slider at both ends, every option, every checkbox flipped, and a seeded set of random
mixes. Settings the cartridge's own ``error`` constraints refuse are dropped and counted.

A pattern is not a solid, so nothing is rendered: both programs run in the sandbox Fashion
Cabinet runs a cartridge in, and what they hand the exporters is compared as it is. That is

* the pieces, in order, with their names, labels, seam allowances and cutting instructions;
* every edge of every piece, segment by segment: a line against a line and a curve against a
  curve, each of its points within ``TOLERANCE`` millimetres;
* every notch, grain line and internal marking, with its text and each of its points, in
  whatever order they were put on the piece, which is nothing a cutter could see;
* every seam declared, the materials, and everything the pattern says about itself;
* what the kernel's own verification answers, so a broken outline is broken on both sides.

A setting where one side drafts and the other refuses is a failure. So is a graph that never
drafted a pattern the kernel accepts. The kernel is not part of this package: name a checkout
of Fashion Cabinet with ``--platform``, and without one the sweep refuses to judge.
"""

from __future__ import annotations

import json
import math
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from commons_sandbox.core import build_sandbox_builtins
from y4d_spec.constraint_dialect import (
    broken_constraints,
    constraint_dialect_notes,
    expression_problems,
)

from . import quick_kernel
from .sweep import settings

#: Millimetres. A curve bent to a length stops where two halving searches agree, not at an
#: exact number; a thousandth of a stitch is far above that and far below anything cut.
TOLERANCE = 1e-4
MOST_FAILURES = 5


@dataclass
class SoftReport:
    slug: str
    compared: int = 0
    accepted: int = 0
    refused: int = 0
    both_fail: int = 0
    failures: list[dict] = field(default_factory=list)
    unread_constraints: list[str] = field(default_factory=list)
    worst: float = 0.0
    lines: int = 0
    curves: int = 0
    modes: list[str] = field(default_factory=list)
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return self.accepted > 0 and not self.failures


# ── The sandbox ───────────────────────────────────────────────────────────────

def use_platform(checkout: Path):
    """Make a Fashion Cabinet checkout's drafting kernel importable."""
    place = Path(checkout) / "packages/kernel/src"
    if not place.is_dir():
        raise FileNotFoundError(f"{place}: not a Fashion Cabinet checkout")
    sys.path.insert(0, str(place))
    quick_kernel.install()


def _builtins() -> dict:
    """The builtins of the platform's runner, which lets a cartridge import three names."""
    out = build_sandbox_builtins("garment graphs")
    guarded = out["__import__"]

    def load(name, *args, **kwargs):
        if name not in ("fc", "math", "__future__"):
            raise ImportError(f"Import of '{name}' is not allowed")
        return guarded(name, *args, **kwargs)
    return {**out, "__import__": load}


def _program(source: str, name: str):
    return compile(source, name, "exec", dont_inherit=True)


def draft(program, params: dict):
    """(the pattern, what verification says), or (None, why there is none)."""
    import fc

    space = {"__builtins__": _builtins(), "fc": fc, "math": math, "__name__": "__main__",
             **params}
    try:
        exec(program, space)  # noqa: S102 - the runner's own restricted builtins
        found = space.get("result")
        if not isinstance(found, fc.PatternSet):
            return None, "no pattern"
        return found, sorted((i.get("level"), i.get("kind")) for i in found.verify())
    except Exception as exc:  # noqa: BLE001 - a script refusing a setting
        return None, f"{type(exc).__name__}: {exc}"[:200]


# ── The comparison ────────────────────────────────────────────────────────────

class Different(Exception):
    pass


class Comparison:
    def __init__(self):
        self.worst, self.lines, self.curves = 0.0, 0, 0

    def same(self, where, a, b):
        if a != b:
            raise Different(f"{where}: script {a!r}, graph {b!r}"[:900])

    def number(self, where, a, b):
        gap = abs(a - b)
        if not gap <= TOLERANCE:
            raise Different(f"{where}: script {a!r}, graph {b!r}")
        self.worst = max(self.worst, gap)

    def point(self, where, a, b):
        self.number(f"{where} x", a.x, b.x)
        self.number(f"{where} y", a.y, b.y)

    def points(self, where, a, b):
        self.same(f"{where}, how many points", len(a), len(b))
        for n, (p, q) in enumerate(zip(a, b, strict=True), 1):
            self.point(f"{where} point {n}", p, q)

    def value(self, where, a, b):
        """Anything the pattern says: numbers by value, the rest exactly."""
        plain = (int, float)
        if isinstance(a, plain) and isinstance(b, plain) \
                and not isinstance(a, bool) and not isinstance(b, bool):
            self.number(where, a, b)
        elif isinstance(a, dict) and isinstance(b, dict):
            self.same(f"{where}, its entries", sorted(map(str, a)), sorted(map(str, b)))
            theirs = {str(k): v for k, v in b.items()}
            for key, value in a.items():
                self.value(f"{where} {key}", value, theirs[str(key)])
        elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
            self.same(f"{where}, how many", len(a), len(b))
            for n, (x, y) in enumerate(zip(a, b, strict=True), 1):
                self.value(f"{where} {n}", x, y)
        else:
            self.same(where, (type(a).__name__, a), (type(b).__name__, b))

    def any_order(self, where, a, b, look, match):
        """Each of ``a`` with one of ``b`` that says the same and sits in the same place."""
        self.same(f"{where}s", sorted(map(look, a)), sorted(map(look, b)))
        left = list(b)
        for item in a:
            near = [other for other in left if look(other) == look(item)]
            for at, other in enumerate(near):
                worst = self.worst
                try:
                    match(f"{where} {look(item)}", item, other)
                except Different:
                    self.worst = worst
                    if at == len(near) - 1:
                        raise
                else:
                    left = [x for x in left if x is not other]
                    break

    def edge(self, where, a, b):
        self.same(f"{where}, its name", a.name, b.name)
        self.same(f"{where}, its segments", [type(s).__name__ for s in a.segments],
                  [type(s).__name__ for s in b.segments])
        for n, (s, t) in enumerate(zip(a.segments, b.segments, strict=True), 1):
            curved = hasattr(s, "c0")
            for end in ("p0", "c0", "c1", "p1") if curved else ("p0", "p1"):
                self.point(f"{where} segment {n} {end}", getattr(s, end), getattr(t, end))
            self.curves, self.lines = self.curves + curved, self.lines + (not curved)

    def piece(self, a, b):
        where = f"piece {a.name}"
        self.same(f"{where}, its label", a.label, b.label)
        self.same(f"{where}, its edges", [e.name for e in a.edges], [e.name for e in b.edges])
        for e, f in zip(a.edges, b.edges, strict=True):
            self.edge(f"{where} edge {e.name}", e, f)
            self.number(f"{where} allowance at {e.name}", a.allowance_for(e.name),
                        b.allowance_for(e.name))
        self.any_order(f"{where} notch", a.notches, b.notches, lambda n: (n.edge, n.label),
                       lambda at, n, m: self.number(at, n.t, m.t))
        self.same(f"{where}, a grain line", a.grainline is None, b.grainline is None)
        if a.grainline is not None:
            self.point(f"{where} grain line start", a.grainline.start, b.grainline.start)
            self.point(f"{where} grain line end", a.grainline.end, b.grainline.end)
        self.any_order(f"{where} marking", a.internals, b.internals, lambda i: (i.label, i.kind),
                       lambda at, i, j: self.points(at, i.points, j.points))
        for name in ("quantity", "on_fold", "fold_edge", "mirror"):
            self.same(f"{where}, cut {name}", getattr(a.cut, name), getattr(b.cut, name))

    def pattern(self, a, b):
        self.same("the pattern's name", (a.name, a.units), (b.name, b.units))
        self.same("the pieces", [p.name for p in a.pieces], [p.name for p in b.pieces])
        for p, q in zip(a.pieces, b.pieces, strict=True):
            self.piece(p, q)
        self.same("the seams", [(list(map(tuple, s.side_a)), list(map(tuple, s.side_b)))
                                for s in a.seam_checks],
                  [(list(map(tuple, s.side_a)), list(map(tuple, s.side_b)))
                   for s in b.seam_checks])
        for s, t in zip(a.seam_checks, b.seam_checks, strict=True):
            self.number(f"seam {s.side_a}, its tolerance", s.tol_mm, t.tol_mm)
            self.number(f"seam {s.side_a}, its ease", s.ease_mm, t.ease_mm)
        self.value("material", a.bom, b.bom)
        self.value("fact", a.metadata, b.metadata)


def compare(script, graph, params: dict, report: SoftReport, label: str):
    a, said_a = draft(script, params)
    b, said_b = draft(graph, params)
    if a is None and b is None:
        report.both_fail += 1
        return
    report.compared += 1
    seen = Comparison()
    try:
        if a is None or b is None:
            who, why = ("script", said_a) if a is None else ("graph", said_b)
            raise Different(f"only the {who} refuses: {why}")
        seen.pattern(a, b)
        seen.same("the kernel's verification", said_a, said_b)
    except Different as exc:
        report.failures.append({"label": label, "detail": str(exc), "params": params})
    else:
        report.accepted += not any(level == "error" for level, _ in said_a)
        report.worst = max(report.worst, seen.worst)
        report.lines += seen.lines
        report.curves += seen.curves


def _single_pieces(script, graph, params, report):
    """Asked for one piece, both draft that piece and the same one."""
    whole, _ = draft(graph, params)
    for piece in whole.pieces if whole else ():
        asked = {**params, "target_piece": piece.name}
        a, _ = draft(script, asked)
        b, why = draft(graph, asked)
        # Some scripts only know their modes' names. Asked for a piece, they draft what they
        # always do or nothing, and there is nothing to compare.
        if a is None or [p.name for p in a.pieces] != [piece.name]:
            continue
        try:
            if b is None:
                raise Different(f"only the graph refuses: {why}")
            seen = Comparison()
            seen.same("the pieces", [p.name for p in a.pieces], [p.name for p in b.pieces])
            seen.piece(a.pieces[0], b.pieces[0])
        except Different as exc:
            report.failures.append({"label": f"only {piece.name}", "detail": str(exc),
                                    "params": asked})


def hard_constraints(manifest: dict) -> dict:
    """The manifest with only the constraints that stop a visitor.

    One the Studio cannot read never fires there, so what it would refuse is a setting a
    visitor reaches, and the sweep has to go there too.
    """
    values = {p["id"]: p.get("default") for p in manifest.get("parameters") or []}
    return {**manifest, "constraints": [
        c for c in manifest.get("constraints") or [] if c.get("severity", "error") == "error"
        and not expression_problems(c.get("expression") or c.get("rule") or "", values)]}


def graph_program(doc: dict, name: str):
    from fc_spec.soft_pack import SOFT_PACK
    from hyperobject_graph import transpile

    return _program(transpile(doc, SOFT_PACK, source_name=name), name)


def sweep(directory: Path, samples: int = 24, seed: str = "sweep",
          graphs: dict[str, dict] | None = None) -> SoftReport:
    """Every mode of one cartridge. ``graphs`` stands in for the files the manifest names."""
    directory, began = Path(directory), time.monotonic()
    manifest = json.loads((directory / "project.json").read_text(encoding="utf-8"))
    report = SoftReport(directory.name)
    hard = hard_constraints(manifest)
    report.unread_constraints = [
        str(n) for n in constraint_dialect_notes(manifest) if "severity error" in str(n)]
    several = len(manifest["modes"]) > 1
    for mode in manifest["modes"]:
        if graphs is not None:
            from graph_convert.soft.convert import graph_name

            doc = graphs.get(name := graph_name(directory.name, manifest, mode["id"]))
        else:
            name = mode.get("graph_file")
            doc = json.loads((directory / name).read_text(encoding="utf-8")) if name else None
        if doc is None:
            continue
        report.modes.append(mode["id"])
        source = directory / mode["script_file"]
        script = _program(source.read_text(encoding="utf-8"), str(source))
        graph = graph_program(doc, name)
        for label, values in settings(manifest, mode["id"], samples, seed):
            if broken_constraints(hard, values):
                report.refused += 1
                continue
            values = {k: v for k, v in values.items() if k != "target_piece"}
            if label == "defaults":
                _single_pieces(script, graph, values, report)
            if several:
                values["target_piece"] = mode["id"]
            compare(script, graph, values, report, f"{mode['id']}: {label}")
            if len(report.failures) >= MOST_FAILURES:
                break
    report.seconds = time.monotonic() - began
    return report


__all__ = ["TOLERANCE", "Comparison", "Different", "SoftReport", "draft", "graph_program", "hard_constraints",
           "sweep", "use_platform"]
