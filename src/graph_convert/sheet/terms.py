"""Formulas in one normal form, so that the same number written two ways is one formula.

A sheet script asks the kernel questions (where is this corner once folded?) and decides by the
answers, so it cannot run against a stand-in: it runs on the real kernel, once per setting, with
numbers that remember the formula they came from. This module is those formulas.

A :class:`Term` is immutable and shared. Sums are kept as ``constant + Σ factor · product`` and
products as powers of factors, so ``x + w + w`` is ``x + 2·w`` however a loop built it.
"""

from __future__ import annotations

import math

#: A formula larger than this is not worth carrying; the number goes on without one.
LARGEST = 1500


class Term:
    __slots__ = ("args", "hash", "op", "reads", "size")

    def __init__(self, op: str, args: tuple):
        self.op, self.args = op, args
        self.hash = hash((op, args))
        self.size = 1 + sum([arg.size for arg in _children(op, args)])
        self.reads = None

    def __hash__(self):
        return self.hash

    def __eq__(self, other):
        return self is other or (isinstance(other, Term) and self.hash == other.hash
                                 and self.op == other.op and self.args == other.args)

    def __repr__(self):
        return f"{self.op}{self.args}"


def _children(op, args):
    if op == "sum":
        return [term for term, _ in args[1]]
    if op == "product":
        return [term for term, _ in args[0]]
    return [arg for arg in args if isinstance(arg, Term)]


def children(term: Term) -> list[Term]:
    return _children(term.op, term.args)


#: Formulas already made: many runs of one script make the same ones over and over.
MADE: dict = {}


def num(value) -> Term:
    value = float(value)
    made = MADE.get(value)
    if made is None or value == 0.0:
        made = Term("num", (value,))
        MADE[value] = made
    return made


ZERO, ONE = num(0.0), num(1.0)


def var(name: str) -> Term:
    """A parameter or a named value of the script."""
    return Term("var", (name,))


def loop(site: str, at: int) -> Term:
    """The counter of one loop of the script, at the turn it had."""
    return Term("loop", (site, at))


def _parts(term: Term) -> tuple[float, dict]:
    if term.op == "num":
        return term.args[0], {}
    if term.op == "sum":
        return term.args[0], dict(term.args[1])
    return 0.0, {term: 1.0}


def _summed(const: float, parts: dict) -> Term:
    kept = tuple(sorted(((t, f) for t, f in parts.items() if f != 0.0), key=lambda e: e[0].hash))
    if not kept:
        return num(const)
    if const == 0.0 and len(kept) == 1 and kept[0][1] == 1.0:
        return kept[0][0]
    return Term("sum", (const, kept))


def add(a: Term, b: Term, sign: float = 1.0) -> Term:
    ca, pa = _parts(a)
    cb, pb = _parts(b)
    for term, factor in pb.items():
        total = pa.get(term, 0.0) + sign * factor
        pa[term] = 0.0 if abs(total) < 1e-12 * abs(factor) else total
    return _summed(ca + sign * cb, pa)


def scale(a: Term, factor: float) -> Term:
    if factor == 1.0:
        return a
    const, parts = _parts(a)
    return _summed(const * factor, {term: f * factor for term, f in parts.items()})


def _powers(term: Term) -> tuple[float, dict]:
    if term.op == "num":
        return term.args[0], {}
    if term.op == "product":
        return 1.0, dict(term.args[0])
    if term.op == "sum" and term.args[0] == 0.0 and len(term.args[1]) == 1:
        inner, factor = term.args[1][0]
        _, powers = _powers(inner)
        return factor, powers
    return 1.0, {term: 1}


def multiply(a: Term, b: Term, power: int = 1) -> Term:
    """a · b, or a / b with power −1."""
    fa, pa = _powers(a)
    fb, pb = _powers(b)
    if power < 0 and fb == 0.0:
        raise ZeroDivisionError
    factor = fa * fb if power > 0 else fa / fb
    if factor == 0.0:
        return ZERO
    # a number times a sum keeps the sum open, so that what cancels is seen to cancel
    if not pa and b.op == "sum" and power > 0:
        return scale(b, fa)
    if not pb and a.op == "sum":
        return scale(a, fb if power > 0 else 1.0 / fb)
    for term, p in pb.items():
        pa[term] = pa.get(term, 0) + p * power
    kept = tuple(sorted(((t, p) for t, p in pa.items() if p), key=lambda e: e[0].hash))
    if not kept:
        return num(factor)
    inner = kept[0][0] if len(kept) == 1 and kept[0][1] == 1 else Term("product", (kept,))
    return scale(inner, factor)


def fn(name: str, *args: Term) -> Term:
    return Term("fn", (name, *args))


def known(term: Term):
    """The value of a formula that is a plain number, or None."""
    return term.args[0] if term.op == "num" else None


# ── evaluation ───────────────────────────────────────────────────────────────

_CALLS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
          "asin": math.asin, "acos": math.acos, "atan": math.atan, "exp": math.exp,
          "log": math.log, "atan2": math.atan2, "hypot": math.hypot, "pow": math.pow,
          "floor": lambda x: float(math.floor(x)), "ceil": lambda x: float(math.ceil(x)),
          "round": lambda x: float(round(x)), "abs": abs, "min": min, "max": max,
          "quotient": lambda x, y: x / y, "mod": math.fmod}
_COMPARE = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b,
            ">=": lambda a, b: a >= b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b}


def evaluate(term: Term, env, cache: dict | None = None):
    """The value under ``env``: a dict of names, and of ``(site, turn)`` for loop counters."""
    if term.op == "num":
        return term.args[0]
    if term.op == "var":
        return env[term.args[0]]
    if term.op == "loop":
        return float(term.args[1])
    if cache is None:
        cache = {}
    if term.op == "num":
        return term
    if term in cache:
        return cache[term]
    args = term.args
    if term.op == "sum":
        out = args[0] + math.fsum(f * evaluate(t, env, cache) for t, f in args[1])
    elif term.op == "product":
        out = 1.0
        for t, p in args[0]:
            out *= evaluate(t, env, cache) ** p
    elif term.op == "fn":
        out = _CALLS[args[0]](*(evaluate(t, env, cache) for t in args[1:]))
    elif term.op == "cmp":
        out = _COMPARE[args[0]](evaluate(args[1], env, cache), evaluate(args[2], env, cache))
    elif term.op == "and":
        out = all(evaluate(t, env, cache) for t in args)
    elif term.op == "or":
        out = any(evaluate(t, env, cache) for t in args)
    elif term.op == "not":
        out = not evaluate(args[0], env, cache)
    elif term.op == "if":
        out = evaluate(args[1] if evaluate(args[0], env, cache) else args[2], env, cache)
    elif term.op == "pick":
        at = evaluate(args[0], env, cache)
        if at != int(at) or not 0 <= at < len(args) - 1:
            raise ValueError("a pick outside its choices")
        out = evaluate(args[1 + int(at)], env, cache)
    else:
        raise ValueError(term.op)
    cache[term] = out
    return out


def negate(term: Term) -> Term:
    if term.op == "not":
        return term.args[0]
    if term.op == "cmp":
        turned = {"<": ">=", ">=": "<", ">": "<=", "<=": ">", "==": "!=", "!=": "=="}
        return Term("cmp", (turned[term.args[0]], *term.args[1:]))
    return Term("not", (term,))


def replace(term: Term, swap, cache: dict | None = None) -> Term:
    """The formula with every part ``swap(part)`` gives a formula for replaced by it."""
    if cache is None:
        cache = {}
    if term.op == "num":
        return term
    if term in cache:
        return cache[term]
    new = swap(term)
    if new is None:
        args = term.args
        if term.op == "sum":
            new = num(args[0])
            for t, f in args[1]:
                new = add(new, scale(replace(t, swap, cache), f))
        elif term.op == "product":
            new = ONE
            for t, p in args[0]:
                inner = replace(t, swap, cache)
                for _ in range(abs(p)):
                    new = multiply(new, inner, 1 if p > 0 else -1)
        elif term.op in ("num", "var", "loop"):
            new = term
        else:
            new = Term(term.op, tuple(replace(a, swap, cache) if isinstance(a, Term) else a
                                      for a in args))
    cache[term] = new
    return new


def _reads(term: Term) -> frozenset:
    """Every ``var`` and ``loop`` in a formula, worked out once for each part of it."""
    todo = [term]
    while todo:
        one = todo[-1]
        if one.reads is not None:
            todo.pop()
            continue
        inner = children(one)
        waiting = [part for part in inner if part.reads is None]
        if waiting:
            todo.extend(waiting)
            continue
        todo.pop()
        if one.op in ("var", "loop"):
            one.reads = frozenset((one,))
        elif len(inner) == 1:
            one.reads = inner[0].reads
        else:
            one.reads = frozenset().union(*[part.reads for part in inner])
    return term.reads


def leaves(term: Term, op: str) -> set:
    """Every ``var`` or ``loop`` a formula reads."""
    return {one for one in _reads(term) if one.op == op}


# ── the dialect's text ───────────────────────────────────────────────────────


def figure(value: float) -> str:
    """A number as a person would write it, without losing any of it."""
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    for digits in (6, 9, 12, 15, 16):
        text = f"{value:.{digits}g}"
        if float(text) == value:
            break
    else:
        text = repr(value)
    if "e" in text or "E" in text:
        text = f"{value:.20f}".rstrip("0")
    return text


#: How tightly each kind of formula holds together; a looser one inside needs parentheses.
_TIGHT = {"if": 0, "or": 1, "and": 2, "cmp": 3, "sum": 4, "product": 5, "not": 6}


def text(term: Term, names) -> str:
    """The formula in the graph dialect. ``names`` spells a ``var`` or ``loop``."""
    return _spell(term, names)[0]


def _in(term, names, least) -> str:
    words, tight = _spell(term, names)
    return f"({words})" if tight < least else words


def _spell(term: Term, names) -> tuple[str, int]:
    op, args = term.op, term.args
    if op == "num":
        words = figure(args[0])
        return words, (7 if args[0] >= 0 else 4)
    if op in ("var", "loop"):
        return names(term), 7
    if op == "sum":
        const, parts = args
        out = ""
        # what is taken away is written after what is there
        for t, f in sorted(parts, key=lambda e: (e[1] < 0, _spell(e[0], names)[0])):
            words = _scaled(t, abs(f), names)
            out += (f" - {words}" if f < 0 else f" + {words}") if out else \
                (f"-{words}" if f < 0 else words)
        if const:
            if out.startswith("-") and const > 0:
                return figure(const) + " - " + out[1:], 4
            out += f" - {figure(-const)}" if const < 0 else f" + {figure(const)}"
        return out, 4 if len(parts) > 1 or const or parts[0][1] < 0 else 5
    if op == "product":
        return _fraction(term, 1.0, names), 5
    if op == "fn":
        if args[0] == "quotient":
            return f"{_in(args[1], names, 5)} / {_in(args[2], names, 6)}", 5
        if args[0] == "mod":
            return f"{_in(args[1], names, 6)} % {_in(args[2], names, 6)}", 5
        return f"{args[0]}({', '.join(text(a, names) for a in args[1:])})", 7
    if op == "cmp":
        return f"{_in(args[1], names, 4)} {args[0]} {_in(args[2], names, 4)}", 3
    if op == "not":
        return f"!{_in(args[0], names, 7)}", 6
    if op in ("and", "or"):
        joint = " && " if op == "and" else " || "
        return joint.join(_in(a, names, _TIGHT[op] + 1) for a in args), _TIGHT[op]
    if op == "if":
        return (f"{_in(args[0], names, 1)} ? {_in(args[1], names, 1)} : "
                f"{_in(args[2], names, 0)}"), 0
    raise ValueError(op)


def _scaled(term: Term, factor: float, names) -> str:
    if factor == 1.0:
        return _in(term, names, 5)
    if term.op == "product":
        return _fraction(term, factor, names)
    whole = 1.0 / factor
    if abs(factor) < 1.0 and abs(whole - round(whole)) < 1e-12 * whole and round(whole) <= 360:
        if 1.0 / round(whole) == factor:
            return f"{_in(term, names, 6)} / {round(whole)}"
    return f"{figure(factor)} * {_in(term, names, 6)}"


def _fraction(term: Term, factor: float, names) -> str:
    over, under = [], []
    for t, p in term.args[0]:
        (over if p > 0 else under).extend([_in(t, names, 6)] * abs(p))
    over.sort()
    if factor != 1.0 or not over:
        whole = 1.0 / factor
        if over and abs(whole) > 1 and whole == round(whole) and 1.0 / whole == factor:
            under.append(str(int(whole)))
        else:
            over.insert(0, figure(factor))
    out = " * ".join(over)
    if len(under) == 1:
        return f"{out} / {under[0]}"
    return f"{out} / ({' * '.join(sorted(under))})" if under else out
