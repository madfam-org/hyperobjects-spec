"""One value for the graph from what many runs of the script gave at the same place.

A :class:`Sample` is one of those: the numbers a formula could read there, the value the script
used, and the formula it came from. The answer is a formula that gives every sample its value: the
script's own where one holds for all, the same shape with its numbers fitted where they differ, a
choice by an option or by a test the script made, or a table. Nothing is guessed: what does not
give every sample back is a :class:`Gap`, named, for a person to settle.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from itertools import combinations

from . import terms
from .terms import Term, num, var

COUNTERS = ("n", "s", "i", "j", "k", "p", "u", "v")
_CLOSE = 2e-9


class Gap(Exception):
    """No formula was found; ``samples`` are what it would have to give."""

    def __init__(self, why: str, samples=()):
        super().__init__(why)
        self.samples = list(samples)


@dataclass
class Sample:
    env: dict
    value: float
    term: Term | None = None


def pick(by: Term, choices) -> Term:
    """One of several values, by a number that counts them from 0."""
    choices = tuple(choices)
    if all(one.op == "num" and one.args[0] == at for at, one in enumerate(choices)):
        return by
    return choices[0] if all(one == choices[0] for one in choices) else \
        Term("pick", (by, *choices))


@dataclass
class Hints:
    """What a fit may split by: the tests of the script, and which numbers are options."""

    tests: list[Term] = field(default_factory=list)
    options: dict[str, int] = field(default_factory=dict)


def _same(a: float, b: float) -> bool:
    off = abs(a - b)
    return off <= _CLOSE * (1.0 + abs(b)) or off <= _GRID and _on_grid(b)


def _on_grid(value: float) -> bool:
    """Whether a number was rounded to the kernel's six decimals, and really was cut short."""
    return round(value, 6) == value and round(value, 4) != value


#: How far the kernel's rounding of a corner may move it, and a little.
_GRID = 5.3e-7


def _between(names):
    """Tests that tell one counter from another, such as the line a step folds."""
    for at, a in enumerate(names):
        for b in names[at + 1:]:
            yield a, b


def gives(term: Term, env: dict):
    """The formula's value, or None where it has none."""
    try:
        value = terms.evaluate(term, env)
    except (KeyError, ValueError, ZeroDivisionError, OverflowError, TypeError):
        return None
    if isinstance(value, complex) or not math.isfinite(value):
        return None
    return value


def holds(term: Term, samples) -> bool:
    for one in samples:
        value = gives(term, one.env)
        if value is None or not _same(float(value), one.value):
            return False
    return True


MANY = 260


def number(samples: list[Sample], hints: Hints) -> Term:
    """A formula that gives every sample its value."""
    return _settled(samples, lambda some: _number(some, hints, 0), holds)


def _settled(samples, solve, right):
    """Solve on some of many samples, check on all, and take in those that came out wrong."""
    if len(samples) <= MANY:
        return solve(samples)
    step = len(samples) / (MANY - 60)
    some = {int(at * step) for at in range(MANY - 60)} | set(range(30)) | \
        set(range(len(samples) - 30, len(samples)))
    for _ in range(4):
        found = solve([samples[at] for at in sorted(some)])
        wrong = [at for at, one in enumerate(samples) if not right(found, [one])]
        if not wrong:
            return found
        some |= set(wrong[:: max(1, len(wrong) // 60)])
    raise Gap("a formula that fits most of these values and not all", samples)


def _number(samples: list[Sample], hints: Hints, depth: int) -> Term:
    found = _whole(samples, hints)
    if found is not None:
        return found
    if depth < 4:
        found = _split(samples, hints, depth)
        if found is not None:
            return found
    raise Gap("no formula gives these values", samples)


def _whole(samples, hints):
    """One formula for all of the samples, without a choice of formulas."""
    seen: dict[Term, int] = {}
    for one in samples:
        term = one.term if one.term is not None else num(one.value)
        seen[term] = seen.get(term, 0) + 1
    ranked = sorted(seen, key=lambda t: (-seen[t], t.size))
    for term in ranked[:12]:
        if holds(term, samples):
            return term
    if all(term.op == "num" for term in seen):
        return law(samples, hints)
    joined = unify([one.term if one.term is not None else num(one.value) for one in samples],
                   [one.env for one in samples], hints)
    if joined is not None and holds(joined, samples):
        return joined
    return None


# ── the same shape with other numbers ────────────────────────────────────────


def unify(found: list[Term], envs: list[dict], hints: Hints):
    """One formula of the shape these share, its numbers fitted, or None."""
    first = found[0]
    if all(term == first for term in found):
        return first
    ops = {term.op for term in found}
    if ops <= {"num"}:
        return _numbers([term.args[0] for term in found], envs, hints)
    if ops <= {"num", "sum", "var", "loop", "product", "fn"} and ("sum" in ops or len(ops) > 1
                                                                 or "product" not in ops
                                                                 and "fn" not in ops):
        parts = [terms._parts(term) for term in found]
        keys = {key for _, inner in parts for key in inner}
        if len(keys) <= 10:
            total = _numbers([const for const, _ in parts], envs, hints)
            for key in sorted(keys, key=lambda t: t.hash):
                if total is None:
                    break
                factor = _numbers([inner.get(key, 0.0) for _, inner in parts], envs, hints)
                total = None if factor is None else \
                    terms.add(total, terms.multiply(factor, key))
            if total is not None:
                return total
        return _by_shape(parts, envs, hints)
    if ops == {"product"}:
        return _products(found, envs, hints)
    if ops == {"fn"}:
        heads = {(term.args[0], len(term.args)) for term in found}
        if len(heads) == 1:
            inner = [unify([term.args[at] for term in found], envs, hints)
                     for at in range(1, len(first.args))]
            if all(one is not None for one in inner):
                return terms.fn(first.args[0], *inner)
    if len(ops) == 1 and ops <= {"cmp", "and", "or", "not", "if"} \
            and len({len(term.args) for term in found}) == 1:
        inner = []
        for at, arg in enumerate(first.args):
            if isinstance(arg, Term):
                inner.append(unify([term.args[at] for term in found], envs, hints))
            else:
                inner.append(arg if all(term.args[at] == arg for term in found) else None)
        if all(one is not None for one in inner):
            return Term(first.op, tuple(inner))
    return None


def _by_shape(parts, envs, hints):
    """Sums whose parts differ inside: matched by their shape, one part of each shape."""
    def shape(term):
        if term.op == "fn":
            return ("fn", term.args[0])
        if term.op == "product":
            return ("product", tuple(sorted((shape(t), p) for t, p in term.args[0])))
        return (term.op, term.args if term.op in ("var", "loop") else ())
    sorted_parts = []
    for _, inner in parts:
        by = {}
        for key, factor in inner.items():
            if repr(shape(key)) in by:
                return None
            by[repr(shape(key))] = (key, factor)
        sorted_parts.append(by)
    names = {name for by in sorted_parts for name in by}
    if len(names) > 6:
        return None
    total = _numbers([const for const, _ in parts], envs, hints)
    for name in sorted(names):
        there = [(by[name], env) for by, env in zip(sorted_parts, envs, strict=True)
                 if name in by]
        inner = unify([key for (key, _), _ in there], [env for _, env in there], hints)
        factor = _numbers([by[name][1] if name in by else 0.0 for by in sorted_parts], envs,
                          hints)
        if total is None or inner is None or factor is None:
            return None
        total = terms.add(total, terms.multiply(factor, inner))
    return total


def _products(found, envs, hints):
    common = dict(found[0].args[0])
    for term in found[1:]:
        inner = dict(term.args[0])
        common = {key: min(p, inner[key], key=abs) for key, p in common.items()
                  if key in inner and inner[key] * p > 0}
    rest = []
    for term in found:
        left = {key: p - common.get(key, 0) for key, p in term.args[0]}
        left = tuple((key, p) for key, p in left.items() if p)
        if len(left) > 1 or left and left[0][1] not in (1, -1):
            return None
        rest.append(left[0] if left else (terms.ONE, 1))
    powers = {p for key, p in rest if key is not terms.ONE}
    if len(powers) > 1:
        return None
    inner = unify([key for key, _ in rest], envs, hints)
    if inner is None:
        return None
    out = terms.multiply(terms.ONE, inner, powers.pop() if powers else 1)
    for key, p in common.items():
        for _ in range(abs(p)):
            out = terms.multiply(out, key, 1 if p > 0 else -1)
    return out


def _numbers(values, envs, hints):
    return law([Sample(env, value) for env, value in zip(envs, values, strict=True)], hints)


# ── plain numbers ────────────────────────────────────────────────────────────


def law(samples: list[Sample], hints: Hints, deep: bool = True):
    """A constant, a straight line in one or two things, or a table by a counter; and, where a
    longer look is worth it, a sum of products."""
    first = samples[0].value
    if all(_same(one.value, first) for one in samples):
        return num(first)
    names = [name for name in COUNTERS if all(name in one.env for one in samples)
             and len({one.env[name] for one in samples}) > 1]
    line = _line(samples, names)
    if line is not None:
        return line
    for name in names:
        table = _table(samples, var(name), lambda env, at=name: env[at])
        if table is not None:
            return table
    for at, name in enumerate(names):
        for other in names[at + 1:]:
            wide = 1 + max(int(one.env[other]) for one in samples)
            table = _table(samples, terms.add(terms.scale(var(name), wide), var(other)),
                           lambda env, a=name, b=other, w=wide: env[a] * w + env[b])
            if table is not None:
                return table
    others = [name for name in samples[0].env if name not in COUNTERS
              and all(name in one.env for one in samples)
              and len({one.env[name] for one in samples}) > 1 and name not in hints.options]
    if len({one.value for one in samples}) >= 4 or len(names) == 0:
        return _line(samples, others) or _line(samples, [*names, *others], most=3) or deep and (
            _products_of(samples, others) or _products_of(samples, [*names, *others])) or None
    return None


def _table(samples, by: Term, at):
    rows: dict[int, float] = {}
    for one in samples:
        index = at(one.env)
        if index != int(index) or index < 0 or index > 400:
            return None
        if not _same(rows.setdefault(int(index), one.value), one.value):
            return None
    if len(rows) != max(rows) + 1 or len(rows) * 1.5 > len(samples) and len(rows) > 12:
        return None
    for turn in range(2, min(7, len(rows) // 2 + 1)):  # the same few again and again
        if all(_same(rows[index], rows[index % turn]) for index in range(len(rows))):
            return pick(terms.fn("mod", by, num(turn)), (num(rows[at]) for at in range(turn)))
    return pick(by, (num(rows[index]) for index in range(len(rows))))


def _line(samples, names, most: int = 2):
    """value = a + Σ b·x over the fewest names that give every sample back."""
    if len(samples) < 3 or not names:
        return None
    return _greedy(samples, [(var(name), lambda env, x=name: env[x]) for name in names], most)


def _greedy(samples, parts, most: int):
    chosen: list = []
    few = _few(samples)
    for _ in range(min(most, len(parts))):
        best = None
        for part in parts:
            if part in chosen:
                continue
            found = _solved(few, [*chosen, part])
            if found is not None and (best is None or found[0] < best[0]):
                best = (*found, part)
        if best is None:
            return None
        chosen.append(best[2])
        out = _written(samples, chosen, best[0])
        if out is not None:
            return out
    return None


def _few(samples, most: int = 24):
    """Some of the samples, from all over, to try a formula on before all of them."""
    return samples if len(samples) <= most else \
        [samples[int(at * len(samples) / most)] for at in range(most)]


def _solved(samples, parts):
    """(how far off the worst sample is, the factors) of the best sum of these parts."""
    rows = [[at(one.env) for _, at in parts] for one in samples]
    values = [one.value for one in samples]
    found = _least(rows, values)
    if found is None:
        return None
    return max(abs(sum(b * x for b, x in zip(found[1:], row, strict=True)) + found[0] - value)
               for row, value in zip(rows, values, strict=True)), found


def _written(samples, parts, off: float):
    """The sum as a formula, where it gives every sample back and there are samples to spare."""
    if off > 1e-6:
        return None
    rough = any(_on_grid(one.value) for one in samples)
    solved = _solved(samples, parts)
    if solved is None:
        return None
    off, found = solved
    if not (off < 1e-9 and len(samples) > len(parts) or len(samples) >= len(parts) + 2
            and off < (_GRID if rough else 1e-7)):
        return None
    close = 3e-8 if rough else 1e-11
    out = _constant(found[0], close * 60 if rough else close)
    for (term, _), factor in zip(parts, found[1:], strict=True):
        out = terms.add(out, terms.multiply(_constant(factor, close), term))
    limit = _GRID * 1.2 if rough else 1e-7
    exact = all((value := gives(out, one.env)) is not None
                and abs(value - one.value) < limit * (1 if rough else 1 + abs(one.value))
                for one in samples)
    return out if exact else None


def _products_of(samples, names):
    """Sums of the settings and of products of two of them, which is what lengths that grow
    with the model and also with a share of it are."""
    parts = [(var(name), lambda env, x=name: env[x]) for name in names]
    for at, a in enumerate(names):
        for b in names[at:]:
            parts.append((terms.multiply(var(a), var(b)),
                          lambda env, x=a, y=b: env[x] * env[y]))
    if len(samples) < 6:
        return None
    found = _greedy(samples, parts, 3)
    if found is not None or len(parts) > 21:
        return found
    few = _few(samples)
    for at, one in enumerate(parts):
        for other in parts[at + 1:]:
            solved = _solved(few, [one, other])
            if solved is not None:
                out = _written(samples, [one, other], solved[0])
                if out is not None:
                    return out
    return None


_ROOTS = {2: math.sqrt(2.0), 3: math.sqrt(3.0), 5: math.sqrt(5.0)}


def _constant(value: float, close: float) -> Term:
    """A number, as the roots it is made of where it plainly is."""
    neat = _neat(value)
    if neat != value or abs(value) < 1e-12:
        return num(neat)
    if abs(value - round(value, 4)) < close:
        return num(round(value, 4) + 0.0)
    for under in (1, 2, 3, 4, 6, 8, 12, 16):
        for root, size in _ROOTS.items():
            for b in range(-8, 9):
                a = value * under - b * size
                if b and abs(a - round(a)) < close * under and abs(a) < 13:
                    return terms.scale(terms.add(num(round(a)), terms.scale(
                        terms.fn("sqrt", num(root)), float(b))), 1.0 / under)
    return num(value)


def _neat(value: float) -> float:
    for digits in (0, 1, 2, 3, 4, 5, 6):
        if abs(value - round(value, digits)) < 1e-11 * (1 + abs(value)):
            return round(value, digits) + 0.0
    for part in (3, 6, 7, 9, 11, 12):
        if abs(value * part - round(value * part)) < 1e-10 * (1 + abs(value)):
            return round(value * part) / part
    return value


def _least(rows, values):
    """Least squares by the normal equations, centred so that size does not matter."""
    size = len(rows[0]) + 1
    mean = [sum(column) / len(rows) for column in zip(*rows, strict=True)]
    wide = [max(abs(x - m) for x in column) or 1.0
            for column, m in zip(zip(*rows, strict=True), mean, strict=True)]
    table = [[0.0] * (size + 1) for _ in range(size)]
    for given, value in zip(rows, values, strict=True):
        row = [1.0, *((x - m) / w for x, m, w in zip(given, mean, wide, strict=True)), value]
        for a in range(size):
            for b in range(size + 1):
                table[a][b] += row[a] * row[b]
    for at in range(size):
        pivot = max(range(at, size), key=lambda r: abs(table[r][at]))
        if abs(table[pivot][at]) < 1e-9:
            return None
        table[at], table[pivot] = table[pivot], table[at]
        for r in range(size):
            if r != at:
                f = table[r][at] / table[at][at]
                table[r] = [a - f * b for a, b in zip(table[r], table[at], strict=True)]
    solved = [table[at][size] / table[at][at] for at in range(size)]
    solved[1:] = [b / w for b, w in zip(solved[1:], wide, strict=True)]
    solved[0] -= sum(b * m for b, m in zip(solved[1:], mean, strict=True))
    return solved


# ── a choice ─────────────────────────────────────────────────────────────────


def _split(samples, hints, depth):
    """Different formulas for the options of one setting, or for the two sides of a test."""
    best = None
    kinds = [one.term if one.term is not None else num(one.value) for one in samples]
    for name, many in hints.options.items():
        groups = _groups(samples, lambda env, x=name: env.get(x))
        if groups is None or len(groups) < 2:
            continue
        found = _each(groups, hints, depth)
        if found is not None:
            blank = next(iter(found.values()))
            choices = tuple(found.get(float(at), blank) for at in range(many))
            cost = sum(one.size for one in choices)
            if best is None or cost < best[0]:
                best = (cost, pick(var(name), choices))
    if best is None:
        best = _by_turn(samples, hints, depth)
    if best is not None:
        return best[1]
    tried = []
    for test in hints.tests:
        groups = _groups(samples, lambda env, t=test: _truth(t, env))
        if groups is None or len(groups) != 2:
            continue
        inner = sum(len({kinds[at] for at, one in enumerate(samples)
                         if _truth(test, one.env) == side}) for side in (0.0, 1.0))
        tried.append((inner, test.size, test, groups))
    for _, _, test, groups in sorted(tried, key=lambda e: e[:2])[:6 if depth == 0 else 3]:
        found = _each(groups, hints, depth)
        if found is not None:
            return either(test, found[1.0], found[0.0])
    return None


def _by_turn(samples, hints, depth):
    """A formula for each turn of a counter that turns only a few times."""
    for name in COUNTERS:
        if any(name not in one.env for one in samples):
            continue
        groups = _groups(samples, lambda env, x=name: env[x])
        if not 1 < len(groups) <= 12 or sorted(groups) != list(range(len(groups))) \
                or min(map(len, groups.values())) < 2:
            continue
        found = _each(groups, hints, depth + 1)
        if found is not None:
            return 0, pick(var(name), (found[at] for at in sorted(found)))
    return None


def _truth(test, env):
    value = gives(test, env)
    return None if value is None else 1.0 if value else 0.0


def _groups(samples, key):
    out: dict[float, list[Sample]] = {}
    for one in samples:
        at = key(one.env)
        if at is None:
            return None
        out.setdefault(float(at), []).append(one)
    return out


def _each(groups, hints, depth):
    out = {}
    for at, some in groups.items():
        try:
            out[at] = _number(some, hints, depth + 1)
        except Gap:
            return None
    return out


def either(test: Term, yes, no):
    """One of two values by a test; a formula when both are formulas."""
    if yes == no:
        return yes
    return Term("if", (test, yes, no))


def truth(samples: list[Sample], hints: Hints):
    """A test that is true for the samples of value 1 and false for the others, or None."""
    if all(one.value for one in samples):
        return None

    def solve(some):
        found = _tree(some, hints, 0) or _listed(some, hints)
        if found is None:
            raise Gap("no test tells when this is there", samples)
        return found

    def right(test, some):
        return all(_truth(test, one.env) == bool(one.value) for one in some)
    return _settled(samples, solve, right)


def _tree(samples, hints, depth):
    values = {bool(one.value) for one in samples}
    if len(values) == 1:
        return num(1.0) if values.pop() else num(0.0)
    names = [name for name in COUNTERS if name in samples[0].env]
    tests = list(hints.tests)
    tests += [Term("cmp", ("==", var(name), num(at))) for name, many in hints.options.items()
              for at in range(many)]
    for name in names:
        seen = sorted({one.env[name] for one in samples})
        tests += [Term("cmp", ("==", var(name), num(at))) for at in seen[:12]]
        tests += [Term("cmp", ("<", var(name), num(at))) for at in seen[1:12]]
    for by in (*map(var, names), *(terms.add(var(a), var(b)) for a, b in _between(names))):
        tests += [Term("cmp", ("==", terms.fn("mod", by, num(2)), num(at))) for at in (0, 1)]
    for a, b in _between(names):
        apart = {one.env[b] - one.env[a] for one in samples if one.value}
        tests += [Term("cmp", ("==", var(b), terms.add(var(a), num(gap))))
                  for gap in sorted(apart, key=abs)[:4]]
    ranked = []
    for test in tests:
        groups = _groups(samples, lambda env, t=test: _truth(t, env))
        if groups is None or len(groups) != 2:
            continue
        mixed = sum(min(sum(bool(o.value) for o in some), sum(not o.value for o in some))
                    for some in groups.values())
        ranked.append((mixed, test.size, len(ranked), test, groups))
        if mixed == 0:
            break
    ranked.sort(key=lambda e: e[:3])
    for mixed, _, _, test, groups in ranked[:1 if depth > 1 else 4]:
        if mixed and depth >= 3:
            continue
        yes, no = _tree(groups[1.0], hints, depth + 1), _tree(groups[0.0], hints, depth + 1)
        if yes is not None and no is not None:
            return _joined(test, yes, no)
    return None


def _listed(samples, hints):
    """Which turns of one, two or three counters or options there are, one by one."""
    names = [name for name in (*hints.options, *COUNTERS)
             if all(name in one.env and one.env[name] == int(one.env[name]) >= 0
                    for one in samples) and len({one.env[name] for one in samples}) > 1]
    for many in (1, 2, 3):
        for some in combinations(names, many):
            rows: dict = {}
            for one in samples:
                key = tuple(int(one.env[name]) for name in some)
                if rows.setdefault(key, bool(one.value)) != bool(one.value):
                    break
            else:
                wide = [1 + max(key[at] for key in rows) for at in range(many)]
                if math.prod(wide) <= 160:
                    return _rows(rows, some, wide, ())
    return None


def _rows(rows, names, wide, known):
    if len(known) == len(names):
        return num(float(rows.get(known, False)))
    return pick(var(names[len(known)]), (_rows(rows, names, wide, (*known, at))
                                         for at in range(wide[len(known)])))


def _joined(test, yes, no):
    a, b = terms.known(yes), terms.known(no)
    if a is not None and b is not None:
        return test if a else terms.negate(test)
    if a is not None:
        return Term("or", (test, no)) if a else Term("and", (terms.negate(test), no))
    if b is not None:
        return Term("or", (terms.negate(test), yes)) if b else Term("and", (test, yes))
    return Term("if", (test, yes, no))
