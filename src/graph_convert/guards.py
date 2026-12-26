"""Find missing settings for a condition tested on separate paths through a part."""

from __future__ import annotations

from itertools import product

import numpy as np

from graph_census import sweep
from y4d_spec.constraint_dialect import broken_constraints

from .symbolic import _variables


class GuardReplay:
    """Remember both outcomes at one site, even if some paths reach only one.

    For example, a bin without dividers might be sampled only with rounded corners.
    Other bins reach the same test with both sharp and rounded corners. Try a sharp
    corner on the undivided bin before deciding that its fillet is unconditional.
    """

    def __init__(self, budget):
        self.budget = budget
        self.mixed = {}
        self.fixed = {}

    def observe(self, part, site, condition, tracer, mixed):
        if not tracer.taken or condition.loops or len(self.fixed) + len(self.mixed) >= self.budget:
            return
        test = (part, site, condition)
        if mixed:
            if test not in self.mixed:
                passed = condition.vals != 0
                self.mixed[test] = {
                    side: np.flatnonzero(tracer.mask & (passed == side))[:16].tolist()
                    for side in (True, False)
                }
        else:
            path = (test, tuple(tracer.taken))
            if path not in self.fixed:
                self.fixed[path] = np.flatnonzero(tracer.mask)[:8].tolist()

    def supplement(self, hard, samples, extra, limit):
        """Cross independent sliders and flags. Never force the script down a branch."""
        params = {p["id"]: p for p in hard.get("parameters") or [] if "default" in p}
        remaining = self.budget
        for ((part, site, test), path), active in self.fixed.items():
            other = self.mixed.get((part, site, test))
            if not other or not active:
                continue
            fields = _variables(test)
            prior = frozenset().union(*(_variables(expr) for expr, _ in path))
            if not fields or not fields.isdisjoint(prior):
                continue
            controls = fields | prior
            if not controls <= params.keys() or any(
                params[n].get("type") not in ("slider", "checkbox") for n in controls
            ):
                continue
            opposite = other[not bool(test.vals[active[0]])]
            for i, j in product(active, opposite):
                if not remaining or len(extra) >= limit:
                    return
                remaining -= 1
                point = {**samples[i], **{name: samples[j][name] for name in fields}}
                if not _available(hard, part, params, controls, point):
                    continue
                if point in samples or broken_constraints(hard, point):
                    continue
                if point not in extra:
                    extra.append(point)
                break


def _available(manifest, part, params, controls, values):
    """A preset value need not be reachable by a slider in another combination."""
    modes = {m["id"] for m in manifest["modes"] if part in m["parts"]}
    for name, p in params.items():
        value = values[name]
        if name in controls or value != p["default"]:
            modes.intersection_update(p.get("modes") or p.get("visible_in_modes") or modes)
        if value == p["default"]:
            continue
        if p.get("type") == "checkbox":
            if type(value) is not bool:
                return False
        elif sweep._choices(p):
            if value not in sweep._choices(p):
                return False
        elif sweep._numeric(p):
            if value not in (p["min"], p["max"]) and value != sweep._snap(p, value):
                return False
        else:
            return False
    return bool(modes)
