"""Keep reachable intermediate lengths distinct when a marking loop is unrolled.

A long list is traced on a finite set of settings. If it has lengths 4 and 6
but never 5 there, the guards for entries 5 and 6 look interchangeable. Even
when 5 occurs, a spacing test might have been true every time at that count.
Search only numeric sliders used by the stop and a related comparison.
These rows guide conversion. The independent saved-file proof is unchanged.
"""

from __future__ import annotations

import itertools
import math

import numpy as np

from . import standin
from .symbols import Expr, Num, Tracer

# Bound the additional conversion work per cartridge. Measured values, solvers,
# choices and larger spaces keep the usual trace and independent proof.
_GRID_LIMIT = 300_000
_BATCH = 4096
_MAX_NODES = 64
_MAX_ROWS = 400
_ARITHMETIC = {
    "var", "num", "+", "-", "*", "/", "%", "neg", "abs", "min", "max",
    "float", "floor", "ceil", "round", "trunc", "floordiv",
}


def _terms(stop, *, comparison=False):
    """Collect a small arithmetic DAG without walking shared terms repeatedly."""
    nodes, stack = {}, [stop]
    while stack:
        term = stack.pop()
        if term.uid in nodes:
            continue
        if len(nodes) >= _MAX_NODES or (
                term.op not in _ARITHMETIC and not (comparison and term is stop)):
            return []
        nodes[term.uid] = term
        stack.extend(a for a in term.args if isinstance(a, Expr))
    # The tracer interns operands before their users.
    return [nodes[k] for k in sorted(nodes)]


def _variables(terms):
    return {e.args[0] for e in terms if e.op == "var"}


def _probes(stops, conditions):
    """Keep the original count search first, then cross each count with one test."""
    counts = {}
    for stop in stops:
        conditional = stop.op == "if"
        if conditional:
            # range(count if fits else 0) also needs the count *before* the test.
            _, yes, no = stop.args
            if no.op == "num" and no.args[0] == 0:
                stop = yes
            elif yes.op == "num" and yes.args[0] == 0:
                stop = no
            else:
                continue
        terms = _terms(stop)
        if not conditional:
            yield stop, terms
        if names := _variables(terms):
            counts[stop] = names

    if not counts:
        return
    for test in conditions:
        left, right = test.args
        if (left in counts and right.op == "num") or (right in counts and left.op == "num"):
            # A range exit already depends only on its count.
            continue
        terms = _terms(test, comparison=True)
        names = _variables(terms)
        for count in terms:
            # Require the exact interned expression, not just a shared slider.
            if count in counts and names - counts[count]:
                yield count, terms


def _values(terms, columns, size, count):
    """Evaluate the same operators on a separate tracer, preserving the active trace."""
    tracer = Tracer(size)
    rebuilt = {}
    for node in terms:
        if node.op == "var":
            name = node.args[0]
            item = tracer.variable(name, columns[name], node.kind)
        else:
            args = (rebuilt[a.uid] if isinstance(a, Expr) else a for a in node.args)
            item = tracer.make(node.op, *args, kind=node.kind)
        rebuilt[node.uid] = item
    # The second column records the condition's outcome. For a count-only
    # probe it repeats the first and gives exactly the old partition.
    return np.column_stack((tracer.vals(rebuilt[count.uid]), tracer.vals(rebuilt[terms[-1].uid])))


def _grid(parameters, budget):
    """Match the discrete step and rounding in convert.at_random."""
    axes = []
    total = 1
    for p in parameters:
        if p.get("type") != "slider":
            return None
        lo, hi, step = p["min"], p["max"], p.get("step") or 1
        if not all(math.isfinite(x) for x in (lo, hi, step)) or step <= 0 or hi < lo:
            return None
        span = (hi - lo) / step
        if not math.isfinite(span) or span >= budget:
            return None
        count = 1 + int(span + 1e-9)
        total *= count
        if total > budget:
            return None
        axes.append((lo, hi, step, count))

    # Stream even a single long slider without allocating its whole axis.
    def combinations(j, row):
        if j == len(axes):
            yield row
            return
        lo, hi, step, count = axes[j]
        for i in range(count):
            yield from combinations(j + 1, (*row, min(round(lo + i * step, 9), hi)))

    return total, combinations(0, ())


class Repeats:
    """Observe range(stop) without changing how any loop executes."""

    def __init__(self):
        self.stops = {}

    def counting(self, *args):
        if len(args) == 1 and isinstance(args[0], Num):
            stop = args[0].e
            if not stop.free:
                self.stops[stop.uid] = stop
        return standin.counting(*args)

    def examples(self, tracer, parameters):
        defaults = {p["id"]: p["default"] for p in parameters}
        extra, added = [], set()
        remaining = _GRID_LIMIT
        for stop, terms in _probes(self.stops.values(), tracer.comparisons.values()):
            names = _variables(terms)
            axes = [p for p in parameters if p["id"] in names]
            if not names or len(axes) != len(names):
                continue
            grid = _grid(axes, remaining)
            if grid is None:
                continue
            total, rows = grid
            remaining -= total
            seen = set(zip(tracer.vals(stop), tracer.vals(terms[-1]), strict=True))
            keys = [p["id"] for p in axes]
            while batch := list(itertools.islice(rows, _BATCH)):
                columns = dict(zip(keys, zip(*batch, strict=True), strict=True))
                values = _values(terms, columns, len(batch), stop)
                levels, indices = np.unique(values, axis=0, return_index=True)
                for (level, outcome), i in zip(levels, indices, strict=True):
                    if (level, outcome) in seen or not 0 <= level <= 400 or level % 1:
                        continue
                    seen.add((level, outcome))
                    sampled = dict(zip(keys, batch[i], strict=True))
                    changes = tuple((k, v) for k, v in sampled.items() if defaults[k] != v)
                    if terms[-1] is not stop and changes in added:
                        continue
                    added.add(changes)
                    extra.append({**defaults, **sampled})
                    if len(extra) >= _MAX_ROWS:
                        return extra
        return extra
