"""Numbers that remember how they were computed, and the search over a script's branches.

An :class:`Expr` is one interned node of a formula. It carries its value at a few hundred
sample settings, which is how a branch is judged: a comparison that comes out the same at
every sample that reaches it is not a branch at all.
"""

from __future__ import annotations

import math

import numpy as np

MAX_PATHS = 96


class Unsupported(BaseException):  # past a script's own `except Exception`
    """The graph has no way to say this yet. The message names what is missing."""


#: Stands in a text for a number it cannot hold. A script may print it; no shape may show it.
UNWRITTEN = "\ue000"


class Unroll(BaseException):
    """A loop this formula counts has to be followed one step at a time.

    ``places`` are branches: a list whose length they decide has to have one length.
    """

    def __init__(self, loops, places=()):
        super().__init__(loops)
        self.loops, self.places = frozenset(loops), frozenset(places)


class Expr:
    __slots__ = ("op", "args", "vals", "hint", "uid", "size", "loops")


class Table:
    """The interned expressions of one conversion, and the samples they are evaluated at."""

    def __init__(self, samples: int):
        self.samples = samples
        self.known: dict = {}

    def make(self, op, *args) -> Expr:
        key = (op, *(a.uid if isinstance(a, Expr) else ("=", a) for a in args))
        found = self.known.get(key)
        if found is None:
            found = Expr()
            found.op, found.args, found.hint, found.uid = op, args, None, len(self.known)
            found.size = 1 + sum(a.size for a in args if isinstance(a, Expr))
            found.loops = frozenset().union(*(a.loops for a in args if isinstance(a, Expr)))
            with np.errstate(all="ignore"):
                found.vals = _evaluate(op, args, self.samples)
            self.known[key] = found
        return found

    def num(self, value) -> Expr:
        value = float(value)
        if not math.isfinite(value):
            raise Unsupported("a number that is not finite")
        return self.make("num", value + 0.0)

    def variable(self, name, vals) -> Expr:
        found = self.make("var", name)
        found.vals = np.asarray(vals, dtype=float)
        if name.startswith("#"):
            found.loops = frozenset([name])
        return found


_BINARY = {
    "+": np.add, "-": np.subtract, "*": np.multiply, "/": np.divide, "%": np.fmod,
    "<": np.less, "<=": np.less_equal, ">": np.greater, ">=": np.greater_equal,
    "==": np.equal, "!=": np.not_equal,
    "&&": lambda a, b: (a != 0) & (b != 0), "||": lambda a, b: (a != 0) | (b != 0),
}
FUNCTIONS = {
    "sqrt": np.sqrt, "sin": np.sin, "cos": np.cos, "tan": np.tan, "asin": np.arcsin,
    "acos": np.arccos, "atan": np.arctan, "atan2": np.arctan2, "hypot": np.hypot,
    "floor": np.floor, "ceil": np.ceil, "round": np.round, "abs": np.abs, "pow": np.power,
    "min": np.minimum, "max": np.maximum, "exp": np.exp, "log": np.log,
}
COMPARISONS = frozenset({"<", "<=", ">", ">=", "==", "!=", "&&", "||", "!"})


def _evaluate(op, args, samples):
    if op == "num":
        return np.full(samples, args[0])
    if op == "var":
        return None
    vals = [a.vals for a in args]
    if op in _BINARY:
        return np.asarray(_BINARY[op](*vals), dtype=float)
    if op == "neg":
        return -vals[0]
    if op == "!":
        return (vals[0] == 0).astype(float)
    if op == "if":
        return np.where(vals[0] != 0, vals[1], vals[2])
    return np.asarray(FUNCTIONS[op](*vals), dtype=float)


class Tracer:
    """One conversion: its expression table and the branch being followed."""

    def __init__(self, samples: int, keep_limit=None, initial_samples=None, guards=None):
        self.guards = guards
        self.keep_limit = keep_limit
        self.initial_samples = samples if initial_samples is None else initial_samples
        self.table = Table(samples)
        #: The branch sites whose two sides could not be joined, so each is run apart.
        self.unjoined: set[int] = set()
        #: The loops that must be followed step by step, and which loop each counter is of.
        self.unrolled: set[int] = set()
        self.sites: dict[str, int] = {}
        self.begin([])

    def begin(self, decisions):
        self.decisions = list(decisions)
        self.taken: list[tuple[Expr, bool]] = []
        self.mask = np.ones(self.table.samples, dtype=bool)
        self.live: list[Expr] = []
        #: The branches and loops the script is inside of.
        self.open: list = []

    def certain(self, condition: Expr) -> bool | None:
        """What a condition always is here, or None when it can be either."""
        truth = condition.vals[self.mask] != 0
        return True if truth.all() else (None if truth.any() else False)

    def decide(self, condition: Expr) -> bool:
        truth = condition.vals[self.mask] != 0
        if truth.all():
            return True
        if not truth.any():
            return False
        if condition.loops:
            raise Unroll(condition.loops)
        for seen, outcome in self.taken:
            if seen is condition:
                # A joined branch may have let the other settings back in since.
                self.mask = self.mask & ((condition.vals != 0) == outcome)
                return outcome
        at = len(self.taken)
        outcome = self.decisions[at] if at < len(self.decisions) else bool(truth[0])
        self.taken.append((condition, outcome))
        self.mask = self.mask & ((condition.vals != 0) == outcome)
        return outcome

    def explore(self, run):
        """``run()`` along every reachable branch, as a tree of (condition, yes, no)."""
        budget = [MAX_PATHS]

        def follow(prefix):
            budget[0] -= 1
            if budget[0] < 0:
                raise Unsupported("more branches than the converter follows")
            self.begin(prefix)
            leaf = run()
            taken, mask = list(self.taken), self.mask
            tree = ("leaf", leaf, mask)
            for at in range(len(taken) - 1, len(prefix) - 1, -1):
                condition, outcome = taken[at]
                other = follow([o for _, o in taken[:at]] + [not outcome])
                tree = ("fork", condition, *((tree, other) if outcome else (other, tree)))
            return tree

        return follow([])


# ── The numbers a script sees ─────────────────────────────────────────────────

class Num:
    """A setting, or anything computed from one."""

    __slots__ = ("t", "e")

    def __init__(self, tracer: Tracer, expr: Expr):
        self.t, self.e = tracer, expr

    # A number is only ever turned concrete by a branch, so the branch is recorded.
    def __bool__(self):
        return self.t.decide(self.e)

    def _refuse(self, why):
        if self.e.loops:
            raise Unroll(self.e.loops)
        raise Unsupported(why)

    def __float__(self):
        self._refuse("a setting used where only a plain number works")

    def __index__(self):
        return self.concrete()

    __int__ = __index__

    def concrete(self) -> int:
        """The whole number this is, one branch for each it can be."""
        if self.e.loops:
            raise Unroll(self.e.loops)
        while True:
            values = np.unique(self.e.vals[self.t.mask])
            if len(values) == 1:
                return int(values[0])
            if len(values) > 40:
                raise Unsupported("a count with more than 40 values")
            if self.t.decide(self.t.table.make("==", self.e, self.t.table.num(values[0]))):
                return int(values[0])

    def __hash__(self):
        # A setting that picks an entry of a table is followed value by value.
        return hash(self.concrete()) if self.is_integer() else hash(("Num", self.e.uid))

    def __format__(self, spec):
        """A whole number that takes few values is written out, one branch for each."""
        if self.is_integer() and (self.e.loops or len(np.unique(self.e.vals[self.t.mask])) <= 40):
            return format(self.concrete(), spec)
        return UNWRITTEN

    def __str__(self):
        return format(self, "")

    def __repr__(self):
        return f"<Num {self.e.op}#{self.e.uid}>"

    def is_integer(self):
        return bool(np.all(self.e.vals[self.t.mask] == np.round(self.e.vals[self.t.mask])))


def expr_of(tracer: Tracer, value) -> Expr:
    if isinstance(value, Num):
        return value.e
    if isinstance(value, (bool, int, float, np.floating, np.integer)):
        return tracer.table.num(value)
    counted_out = getattr(type(value), "_unroll", None)
    if counted_out:
        counted_out(value)
    raise Unsupported(f"a {type(value).__name__} where a number belongs")


def constant_value(expr: Expr):
    return expr.args[0] if expr.op == "num" else None


def arithmetic(t: Tracer, op: str, a, b) -> Num | float:
    a, b = expr_of(t, a), expr_of(t, b)
    ca, cb = constant_value(a), constant_value(b)
    if op == "+":
        if ca == 0:
            return Num(t, b)
        if cb == 0:
            return Num(t, a)
        if b.op == "neg":
            return arithmetic(t, "-", Num(t, a), Num(t, b.args[0]))
    elif op == "-":
        if cb == 0:
            return Num(t, a)
        if ca == 0:
            return negative(t, Num(t, b))
        if a is b:
            return Num(t, t.table.num(0))
        if b.op == "neg":
            return arithmetic(t, "+", Num(t, a), Num(t, b.args[0]))
    elif op == "*":
        if ca == 0 or cb == 0:
            return Num(t, t.table.num(0))
        if ca == 1:
            return Num(t, b)
        if cb == 1:
            return Num(t, a)
        if ca == -1:
            return negative(t, Num(t, b))
        if cb == -1:
            return negative(t, Num(t, a))
    elif op == "/":
        if cb == 0:
            raise ZeroDivisionError("division by zero")
        if cb == 1:
            return Num(t, a)
        if ca == 0:
            return Num(t, t.table.num(0))
    if ca is not None and cb is not None:
        with np.errstate(all="ignore"):
            return Num(t, t.table.num(float(_BINARY[op](ca, cb))))
    return Num(t, t.table.make(op, a, b))


def negative(t: Tracer, a) -> Num:
    e = expr_of(t, a)
    if e.op == "num":
        return Num(t, t.table.num(-e.args[0]))
    if e.op == "neg":
        return Num(t, e.args[0])
    if e.op == "-":
        return Num(t, t.table.make("-", e.args[1], e.args[0]))
    return Num(t, t.table.make("neg", e))


def compare(t: Tracer, op: str, a, b) -> Num:
    if isinstance(b, (str, type(None), tuple, list)):
        return op == "!="
    return Num(t, t.table.make(op, expr_of(t, a), expr_of(t, b)))


def _variables(expr: Expr) -> frozenset[str]:
    variables, seen, stack = set(), set(), [expr]
    while stack:
        current = stack.pop()
        if current not in seen:
            seen.add(current)
            if current.op == "var":
                variables.add(current.args[0])
            else:
                stack.extend(a for a in current.args if isinstance(a, Expr))
    return frozenset(variables)


def _ordered(t: Tracer, low: Expr, high: Expr) -> bool:
    """Check the sampled rows, then the overlap of independently adjustable inputs."""
    if not (low.vals <= high.vals).all():
        return False
    if t.keep_limit is None or low.loops or high.loops:
        return True
    if low.vals.max() <= high.vals.min():
        return True
    # A narrow opening and a wide rim may never occur in the same sample.
    # If either uses the other's input we cannot recombine them freely.
    a, b = _variables(low), _variables(high)
    return not a.isdisjoint(b) or not t.keep_limit(low, high, a, b)


def select_limit(t: Tracer, name: str, items: list):
    """Fold a minimum or maximum, keeping the full call if a new setting changes the winner."""
    out = items[0]
    for item in items[1:]:
        out = call(t, name, out, item)
    split = t.initial_samples
    if len(items) < 3 or split == t.table.samples or not isinstance(out, Num):
        return out

    # A corner radius can be limited by either dimension of a rectangle.
    # A new setting may reveal just one side, and turning the part swaps them.
    terms = [expr_of(t, item) for item in items]
    if any(term.loops for term in terms):
        return out
    selected = out.e.vals
    if not any(np.array_equal(term.vals[:split], selected[:split]) and
               not np.array_equal(term.vals[split:], selected[split:]) for term in terms):
        return out
    result = terms[0]
    for term in terms[1:]:
        if term is not result:
            result = t.table.make(name, result, term)
    return Num(t, result)


def call(t: Tracer, name: str, *args):
    exprs = [expr_of(t, a) for a in args]
    if all(e.op == "num" for e in exprs):
        with np.errstate(all="ignore"):
            return Num(t, t.table.num(float(FUNCTIONS[name](*(e.args[0] for e in exprs)))))
    if name in ("min", "max"):
        a, b = exprs
        if a is b:
            return Num(t, a)
        low, high = (a, b) if name == "min" else (b, a)
        with np.errstate(all="ignore"):
            if b.op != "num" and _ordered(t, low, high):
                return Num(t, a)
            if a.op != "num" and _ordered(t, high, low):
                return Num(t, b)
    return Num(t, t.table.make(name, *exprs))


def _install():
    def binary(op, swap=False):
        def method(self, other):
            if not isinstance(other, (Num, int, float, np.floating, np.integer)):
                return NotImplemented
            return arithmetic(self.t, op, *((other, self) if swap else (self, other)))
        return method

    for name, op in (("add", "+"), ("sub", "-"), ("mul", "*"), ("truediv", "/")):
        setattr(Num, f"__{name}__", binary(op))
        setattr(Num, f"__r{name}__", binary(op, swap=True))
    for name, op in (("lt", "<"), ("le", "<="), ("gt", ">"), ("ge", ">="),
                     ("eq", "=="), ("ne", "!=")):
        setattr(Num, f"__{name}__", lambda self, other, op=op: compare(self.t, op, self, other))
    Num.__neg__ = lambda self: negative(self.t, self)
    Num.__pos__ = lambda self: self
    Num.__abs__ = lambda self: call(self.t, "abs", self)
    Num.__round__ = lambda self, digits=None: _round(self.t, self, digits)
    Num.__floordiv__ = lambda self, other: call(self.t, "floor", self / other)
    Num.__rfloordiv__ = lambda self, other: call(self.t, "floor", other / self)
    Num.__mod__ = lambda self, other: _modulo(self.t, self, other)
    Num.__rmod__ = lambda self, other: _modulo(self.t, other, self)
    Num.__pow__ = lambda self, other: _power(self.t, self, other)
    Num.__rpow__ = lambda self, other: _power(self.t, other, self)


def _round(t, value, digits):
    if not digits:
        return call(t, "round", value)
    scale = 10.0 ** digits
    return call(t, "round", value * scale) / scale


def _modulo(t, a, b):
    ea, eb = expr_of(t, a), expr_of(t, b)
    if (ea.vals >= 0).all() and (eb.vals > 0).all():
        return arithmetic(t, "%", a, b)
    return a - b * call(t, "floor", a / b)


def _power(t, a, b):
    exponent = constant_value(expr_of(t, b))
    if exponent == 2:
        return a * a
    if exponent == 0.5:
        return call(t, "sqrt", a)
    return call(t, "pow", a, b)


_install()
