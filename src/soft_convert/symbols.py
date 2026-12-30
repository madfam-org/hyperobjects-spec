"""Numbers that remember how they were computed, for reading a pattern script.

A script runs once per branch with its settings replaced by :class:`Num`. Each number is an
interned :class:`Expr`, so what the script computed can be written down afterwards. An
expression also knows its value at a few hundred sample settings, which is how a branch is
judged. A direct refusal seen on another path can also guard an untried combination.

Measured numbers (the length of an edge) and solved ones (the width that gives a length)
are expressions too. Their sample values are worked out here with ordinary geometry and
only ever steer the search; the proof runs the real kernel.
"""

from __future__ import annotations

import math

import numpy as np

np.seterr(all="ignore")
MAX_PATHS = 1200


class Unsupported(BaseException):
    """The converter cannot read this. Not an ``Exception``, so no script swallows it."""


class Expr:
    __slots__ = ("op", "args", "kind", "free", "uid", "size", "hint", "_vals")


#: The kinds a number can have: ``f`` float, ``i`` whole, ``b`` yes or no, ``m`` decided at
#: run time (a raw setting, or the larger of a whole number and a float).
_BINARY = {
    "+": np.add, "-": np.subtract, "*": np.multiply, "/": np.divide, "%": np.mod,
    "<": np.less, "<=": np.less_equal, ">": np.greater, ">=": np.greater_equal,
    "==": np.equal, "!=": np.not_equal,
    "&&": lambda a, b: (a != 0) & (b != 0), "||": lambda a, b: (a != 0) | (b != 0),
}
_FUNCTIONS = {
    "sqrt": np.sqrt, "sin": np.sin, "cos": np.cos, "tan": np.tan, "asin": np.arcsin,
    "acos": np.arccos, "atan": np.arctan, "atan2": np.arctan2, "hypot": np.hypot,
    "floor": np.floor, "ceil": np.ceil, "trunc": np.trunc, "abs": np.abs, "pow": np.power,
    "min": np.minimum, "max": np.maximum, "exp": np.exp, "log": np.log,
    "radians": np.radians, "degrees": np.degrees, "float": lambda a: a,
    "floordiv": np.floor_divide,
}
_PYTHON = {
    "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin,
    "acos": math.acos, "atan": math.atan, "atan2": math.atan2, "hypot": math.hypot,
    "floor": math.floor, "ceil": math.ceil, "trunc": int, "abs": abs, "pow": pow,
    "min": min, "max": max, "exp": math.exp, "log": math.log, "radians": math.radians,
    "degrees": math.degrees, "float": float, "round": round,
    "floordiv": lambda a, b: a // b, "+": lambda a, b: a + b, "-": lambda a, b: a - b,
    "*": lambda a, b: a * b, "/": lambda a, b: a / b, "%": lambda a, b: a % b,
}
CONDITIONS = frozenset({"<", "<=", ">", ">=", "==", "!=", "&&", "||", "!"})
_NEGATED = {"<": ">=", ">=": "<", ">": "<=", "<=": ">", "==": "!=", "!=": "=="}


def _kind(op, args):
    if op in CONDITIONS:
        return "b"
    kinds = [a.kind for a in args if isinstance(a, Expr)]
    whole = all(k in "ib" for k in kinds)
    if op in ("floor", "ceil", "trunc"):
        return "i"
    if op == "round":
        return "i" if len(args) == 1 else ("i" if whole else "f")
    if op in ("+", "-", "*", "%", "neg", "abs", "floordiv"):
        return "i" if whole else "f" if "f" in kinds else "m"
    if op == "pow":
        return "f" if "f" in kinds else "m"
    if op in ("min", "max", "if"):
        kinds = kinds[1:] if op == "if" else kinds
        return kinds[0] if len(set(kinds)) == 1 else "m"
    return "f"


class Tracer:
    """One conversion: the interned expressions, the samples, and the branch followed."""

    def __init__(self, samples: int):
        self.samples = samples
        self.known: dict = {}
        self.unknowns = 0
        #: Truth at every sample -> the shortest condition with it (see ``merge``).
        self.conditions: dict[bytes, Expr] = {}
        #: A count-dependent comparison may never have split the first trace.
        self.comparisons: dict[tuple, Expr] = {}
        #: The true branch observed at the same raise site with the same expression.
        self.guards: dict[tuple[str, Expr], tuple] = {}
        self.begin([])

    # ── Expressions ──────────────────────────────────────────────────────────
    def make(self, op, *args, kind=None) -> Expr:
        key = (op, *(a.uid if isinstance(a, Expr) else ("=", type(a).__name__, a) for a in args))
        found = self.known.get(key)
        if found is None:
            found = Expr()
            found.op, found.args, found.uid, found.hint = op, args, len(self.known), None
            found.kind = kind or _kind(op, args)
            free = frozenset().union(*(a.free for a in args if isinstance(a, Expr)))
            # A solved number no longer depends on the unknown it was solved for.
            own = args[:1] if op == "solve" else args[3:3 + args[1]] if op == "loop" else ()
            found.free = free.difference(*(u.free for u in own))
            found.size = 1 + sum(a.size for a in args if isinstance(a, Expr))
            found._vals = None
            self.known[key] = found
        return found

    def number(self, value) -> Expr:
        if isinstance(value, float) and not math.isfinite(value):
            raise Unsupported("a number that is not finite")
        kind = "b" if isinstance(value, bool) else "i" if isinstance(value, int) else "f"
        return self.make("num", value, kind=kind)

    def variable(self, name, vals, kind) -> Expr:
        found = self.make("var", name, kind=kind)
        found._vals = np.asarray(vals, dtype=float)
        return found

    def unknown(self) -> Expr:
        self.unknowns += 1
        found = self.make("unknown", self.unknowns, kind="f")
        found.free = frozenset({self.unknowns})
        return found

    def row_index(self) -> Expr:
        # A solved curve in one branch must not renumber the rows that follow it.
        self.rows += 1
        found = self.make("unknown", -self.rows, kind="i")
        found.free = frozenset({-self.rows})
        return found

    def vals(self, e: Expr, env=None, cache=None):
        """The value at every sample; ``env`` gives the unknowns their trial values."""
        if not e.free:
            if e._vals is None:
                e._vals = self._evaluate(e, None, None)
            return e._vals
        if env is None:
            raise Unsupported("a branch on the unknown inside a solver")
        if e.uid not in cache:
            cache[e.uid] = env[e.args[0]] if e.op == "unknown" else self._evaluate(e, env, cache)
        return cache[e.uid]

    def _evaluate(self, e, env, cache):
        op, args = e.op, e.args
        if op == "num":
            return np.full(self.samples, float(args[0]))
        if op in ("length", "area", "point"):
            return _measure(self, e, env, cache)
        if op == "solve":
            return self._solve(e, env, cache)
        if op == "state":
            return self._loop(args[0], env, cache)[args[2]][args[1]]
        values = [self.vals(a, env, cache) for a in args if isinstance(a, Expr)]
        if op in _BINARY:
            return np.asarray(_BINARY[op](*values), dtype=float)
        if op == "neg":
            return -values[0]
        if op == "!":
            return (values[0] == 0).astype(float)
        if op == "if":
            return np.where(values[0] != 0, values[1], values[2])
        if op == "round":
            scale = 10.0 ** values[1] if len(values) > 1 else 1.0
            return np.round(values[0] * scale) / scale
        return np.asarray(_FUNCTIONS[op](*values), dtype=float)

    def _solve(self, e, env, cache):
        unknown, low, high, test, steps, take = e.args
        key = ("solve", unknown.uid, low.uid, high.uid, test.uid, steps)
        store = self.known if not e.free else cache
        if key not in store:
            lo, hi = self.vals(low, env, cache), self.vals(high, env, cache)
            mid = (lo + hi) / 2
            for _ in range(steps):
                mid = (lo + hi) / 2
                inner = {**(env or {}), unknown.args[0]: mid}
                raise_it = self.vals(test, inner, {}) != 0
                lo, hi = np.where(raise_it, mid, lo), np.where(raise_it, hi, mid)
            store[key] = {"low": lo, "high": hi, "middle": (lo + hi) / 2, "last": mid}
        return store[key][take]

    def _loop(self, e, env, cache):
        key = ("loop", e.uid)
        store = self.known if not e.free else cache
        if key not in store:
            turns, count, stop = e.args[:3]
            unknowns, begin, after = (e.args[3 + i * count:][:count] for i in range(3))
            states = [self.vals(b, env, cache) for b in begin]
            before = states
            going = np.ones(self.samples, dtype=bool)
            for _ in range(turns):
                inner = {**(env or {}), **{u.args[0]: s for u, s in
                                           zip(unknowns, states, strict=True)}}
                held: dict = {}
                before = [np.where(going, s, b) for s, b in zip(states, before, strict=True)]
                states = [np.where(going, self.vals(a, inner, held), s)
                          for a, s in zip(after, states, strict=True)]
                going = going & (self.vals(stop, inner, held) == 0)
                if not going.any():
                    break
            store[key] = {"before": before, "after": states}
        return store[key]

    # ── Branches ─────────────────────────────────────────────────────────────
    def begin(self, decisions):
        self.rows = 0
        self.decisions = list(decisions)
        self.taken: list[tuple[Expr, bool | None, str | None]] = []
        self.reached: set[tuple[str, Expr]] = set()
        self.mask = np.ones(self.samples, dtype=bool)

    def _observe(self, condition):
        if condition.op in _NEGATED:
            # The two complementary comparisons partition a finite grid alike.
            key = (min(condition.op, _NEGATED[condition.op]), *condition.args)
            self.comparisons.setdefault(key, condition)

    def decide(self, condition: Expr, *, guard: str | None = None) -> bool:
        self._observe(condition)
        values = self.vals(condition)
        if guard is not None:
            self.reached.add((guard, condition))
        truth = values[self.mask] != 0
        if truth.all():
            return True
        if not truth.any():
            # An independent "if ...: raise" may fail only on another path.
            # Leave a place for a witnessed refusal. Never run an empty branch.
            if guard is not None and values.any():
                self.taken.append((condition, None, guard))
            return False
        at = len(self.taken)
        outcome = self.decisions[at] if at < len(self.decisions) else bool(truth[0])
        self.taken.append((condition, outcome, guard))
        self.mask = self.mask & ((values != 0) == outcome)
        return outcome

    def settled(self, condition: Expr, *, all_samples=False):
        """Branch coverage alone cannot establish a constant in an independent expression."""
        if condition.free:
            return None
        self._observe(condition)
        values = self.vals(condition)
        truth = (values if all_samples else values[self.mask]) != 0
        return True if truth.all() else False if not truth.any() else None

    def explore(self, run):
        """``run()`` along every reachable branch: a tree of (condition, yes, no)."""
        budget = [MAX_PATHS]
        common = None
        witnessed = {}

        def follow(prefix):
            nonlocal common
            budget[0] -= 1
            if budget[0] < 0:
                raise Unsupported(f"more than {MAX_PATHS} branches")
            self.begin(prefix)
            result = run()
            tree = ("leaf", result)
            # A check made only for one variant must stay inside that choice.
            if result[0] is not None:
                common = self.reached if common is None else common & self.reached
            taken = self.taken
            for condition, outcome, _ in taken[len(prefix):]:
                if outcome is None:
                    continue
                for c in (condition, negate(condition)):
                    self.conditions.setdefault((self.vals(c) != 0).tobytes(), c)
            for at in range(len(taken) - 1, len(prefix) - 1, -1):
                condition, outcome, site = taken[at]
                if outcome is None:
                    tree = ("guard", condition, site, tree)
                    continue
                other = follow([o for _, o, _ in taken[:at]] + [not outcome])
                yes, no = (tree, other) if outcome else (other, tree)
                if site is not None:
                    # A caught exception or disagreeing outcomes cannot supply a refusal.
                    key = (site, condition)
                    refusal = yes if yes[0] == "leaf" and yes[1][0] is None else None
                    if witnessed.setdefault(key, refusal) != refusal:
                        witnessed[key] = None
                tree = ("fork", condition, yes, no)
            return tree

        tree = follow([])
        self.guards = {k: witnessed[k] for k in common or () if witnessed.get(k)}
        return tree


TRACER: Tracer | None = None


def use(tracer: Tracer) -> None:
    global TRACER
    TRACER = tracer


# ── Arithmetic ────────────────────────────────────────────────────────────────

class Num:
    """A setting, or anything computed from one."""

    __slots__ = ("e",)

    def __init__(self, expr: Expr):
        self.e = expr

    def __bool__(self):
        return TRACER.decide(as_condition(self.e))

    def __float__(self):
        raise Unsupported("a setting used where only a plain number works")

    def concrete(self) -> int:
        """The whole number this is, one branch for each it can be."""
        while True:
            values = np.unique(TRACER.vals(self.e)[TRACER.mask])
            if len(values) == 1:
                return int(values[0])
            if len(values) > 60:
                raise Unsupported("a count with more than 60 values")
            if TRACER.decide(TRACER.make("==", self.e, TRACER.number(int(values[0])))):
                return int(values[0])

    __index__ = __int__ = concrete

    def __hash__(self):
        return hash(("Num", self.e.uid))

    def __format__(self, spec):
        raise Unsupported("a setting written into text by format()")

    __str__ = __repr__ = lambda self: f"<Num {self.e.op}#{self.e.uid}>"


NUMBERS = (Num, int, float)


def expr_of(value) -> Expr:
    if isinstance(value, Num):
        return value.e
    if isinstance(value, (bool, int, float)):
        return TRACER.number(value)
    raise Unsupported(f"a {type(value).__name__} where a number belongs")


def wrap(expr: Expr):
    return expr.args[0] if expr.op == "num" else Num(expr)


def as_condition(e: Expr) -> Expr:
    return e if e.kind == "b" else TRACER.make("!=", e, TRACER.number(0))


def negate(e: Expr) -> Expr:
    e = as_condition(e)
    if e.op == "num":
        return TRACER.number(not e.args[0])
    if e.op == "!":
        return e.args[0]
    if e.op in _NEGATED:
        return TRACER.make(_NEGATED[e.op], *e.args)
    return TRACER.make("!", e)


def both(a: Expr, b: Expr) -> Expr:
    for x, y in ((a, b), (b, a)):
        if x.op == "num":
            return as_condition(y) if x.args[0] else TRACER.number(False)
    if a is b:
        return a
    return TRACER.make("&&", as_condition(a), as_condition(b))


def either(a: Expr, b: Expr) -> Expr:
    for x, y in ((a, b), (b, a)):
        if x.op == "num":
            return TRACER.number(True) if x.args[0] else as_condition(y)
    if a is b:
        return a
    return TRACER.make("||", as_condition(a), as_condition(b))


def operate(op: str, *values):
    """``op`` on numbers: worked out when all are plain, written down otherwise."""
    if not any(isinstance(v, Num) for v in values):
        return _PYTHON[op](*values)
    a = expr_of(values[0])
    b = expr_of(values[1]) if len(values) > 1 else None
    plain_a = a.args[0] if a.op == "num" else None
    plain_b = b.args[0] if b is not None and b.op == "num" else None
    # Only steps that change neither the value nor its kind are dropped.
    if op == "+" and plain_a == 0 and b.kind == "f":
        return Num(b)
    if op in ("+", "-") and plain_b == 0 and a.kind == "f":
        return Num(a)
    if op == "+" and b.op == "neg":
        return operate("-", Num(a), wrap(b.args[0]))
    if op == "-" and b.op == "neg":
        return operate("+", Num(a), wrap(b.args[0]))
    if op == "*" and plain_a == 1 and b.kind == "f":
        return Num(b)
    if op in ("*", "/") and plain_b == 1 and a.kind == "f":
        return Num(a)
    if op == "*" and plain_a == -1 and b.kind == "f":
        return negative(Num(b))
    if op == "/" and plain_b == 0:
        raise ZeroDivisionError("division by zero")
    if op == "float" and a.kind == "f":
        return Num(a)
    if op in ("floor", "ceil", "trunc") and a.kind == "i":
        return Num(a)
    if op == "round" and a.kind == "i":
        return Num(a)
    if op in ("min", "max") and not (a.free or b.free):
        # Dropped when one side always wins: a guard that never bites leaves no trace.
        x, y = TRACER.vals(a), TRACER.vals(b)
        x, y = (x, y) if op == "min" else (-x, -y)
        # On a tie Python keeps the first, and a whole number is not a float in the notes.
        first, second = (x <= y, y <= x) if a.kind == b.kind else (x <= y, y < x)
        if first.all() and a.op != "num":
            return Num(a)
        if second.all() and b.op != "num":
            return Num(b)
    if op == "+" and a.op == b.op == "solve" and a.args[:5] == b.args[:5] \
            and {a.args[5], b.args[5]} == {"low", "high"}:
        return Num(TRACER.make("*", TRACER.make("solve", *a.args[:5], "middle", kind="f"),
                               TRACER.number(2.0)))
    if op in ("/", "*") and a.op == "*" and a.args[0].op == "solve" and plain_b in (2, 0.5) \
            and (plain_b == 2) == (op == "/") and a.args[1].op == "num" and a.args[1].args[0] == 2:
        return Num(a.args[0])
    return Num(TRACER.make(op, *(expr_of(v) for v in values)))


def negative(value):
    if not isinstance(value, Num):
        return -value
    e = value.e
    if e.op == "neg":
        return Num(e.args[0])
    if e.op == "-":
        return Num(TRACER.make("-", e.args[1], e.args[0]))
    return Num(TRACER.make("neg", e))


def compare(op, a, b):
    if not isinstance(a, NUMBERS) or not isinstance(b, NUMBERS):
        return op == "!="
    a, b = expr_of(a), expr_of(b)
    if a is b:
        return op in ("<=", ">=", "==")
    return Num(TRACER.make(op, a, b))


def select(condition: Expr, yes, no):
    """``yes if condition else no`` for two numbers."""
    a, b = expr_of(yes), expr_of(no)
    if a is b:
        return yes
    if a.op == "num" and b.op == "num" and a.kind == b.kind == "b":
        return Num(condition if a.args[0] else negate(condition))
    return Num(TRACER.make("if", as_condition(condition), a, b))


def _install():
    def binary(op, swap=False):
        def method(self, other):
            if not isinstance(other, NUMBERS):
                return NotImplemented
            return operate(op, *((other, self) if swap else (self, other)))
        return method

    for name, op in (("add", "+"), ("sub", "-"), ("mul", "*"), ("truediv", "/"), ("mod", "%"),
                     ("floordiv", "floordiv"), ("pow", "pow")):
        setattr(Num, f"__{name}__", binary(op))
        setattr(Num, f"__r{name}__", binary(op, swap=True))
    for name, op in (("lt", "<"), ("le", "<="), ("gt", ">"), ("ge", ">="),
                     ("eq", "=="), ("ne", "!=")):
        setattr(Num, f"__{name}__", lambda self, other, op=op: compare(op, self, other))
    Num.__neg__ = negative
    Num.__pos__ = lambda self: self
    Num.__abs__ = lambda self: operate("abs", self)
    Num.__round__ = lambda self, digits=None: (
        operate("round", self) if digits is None else operate("round", self, digits))


_install()


# ── What a measurement comes to, at every sample ──────────────────────────────

def _curves(tracer, edge: Expr, env, cache):
    for curve in edge.args[1:]:
        # A bezier_run also stores the kernel's flatness after its four points.
        coords = curve.args[:-1] if curve.op == "bezier_run" else curve.args
        v = [tracer.vals(a, env, cache) for a in coords]
        if curve.op == "through":
            x0, y0, x1, y1, bulge, side = v
            dx, dy, bow = x1 - x0, y1 - y0, bulge * side
            v = [x0, y0, x0 + dx / 3 - dy * bow, y0 + dy / 3 + dx * bow,
                 x0 + dx * 2 / 3 - dy * bow, y0 + dy * 2 / 3 + dx * bow, x1, y1]
        points = np.stack([np.stack([v[i], v[i + 1]], -1) for i in range(0, len(v), 2)], 1)
        yield points  # (samples, 2 or 4, 2)


_AT, _WEIGHT = np.polynomial.legendre.leggauss(16)
_AT, _WEIGHT = (_AT + 1) / 2, _WEIGHT / 2


def _arc_lengths(p):
    """The length of each cubic. The kernel's is that of a polyline a little shorter."""
    steps = 3 * np.diff(p, axis=1)
    speed = (steps[:, 0, :, None] * (1 - _AT) ** 2 + steps[:, 1, :, None] * 2 * _AT * (1 - _AT)
             + steps[:, 2, :, None] * _AT ** 2)
    return (np.sqrt((speed ** 2).sum(1)) * _WEIGHT).sum(1)


def _outline(tracer, edges, env, cache, steps=48):
    """(samples, points, 2): the edges as one run of points."""
    out = []
    t = np.linspace(0, 1, steps + 1)[None, :, None]
    for edge in edges:
        for p in _curves(tracer, edge, env, cache):
            if p.shape[1] == 2:
                out.append(p)
            else:
                a, c, d, b = (p[:, None, i] for i in range(4))
                out.append(a * (1 - t) ** 3 + 3 * c * t * (1 - t) ** 2
                           + 3 * d * t * t * (1 - t) + b * t ** 3)
    return np.concatenate(out, 1)


def signed_area(tracer, edges, env=None, cache=None):
    p = _outline(tracer, edges, env, cache)
    q = np.roll(p, -1, 1)
    return (p[..., 0] * q[..., 1] - q[..., 0] * p[..., 1]).sum(1) / 2


def _measure(tracer, e, env, cache):
    if e.op == "area":
        return np.abs(signed_area(tracer, e.args[1:], env, cache))
    edge = e.args[0]
    if e.op == "length":
        total = 0
        for p in _curves(tracer, edge, env, cache):
            total = total + (np.linalg.norm(p[:, 1] - p[:, 0], axis=-1) if p.shape[1] == 2
                             else _arc_lengths(p))
        return total
    p = _outline(tracer, [edge], env, cache)
    steps = np.linalg.norm(np.diff(p, axis=1), axis=-1)
    run = np.concatenate([np.zeros((len(p), 1)), np.cumsum(steps, 1)], 1)
    target = np.clip(tracer.vals(e.args[1], env, cache), 0, 1) * run[:, -1]
    at = np.clip((run <= target[:, None]).sum(1) - 1, 0, p.shape[1] - 2)
    rows = np.arange(len(p))
    a, b, size = p[rows, at], p[rows, at + 1], np.maximum(steps[rows, at], 1e-12)
    along = (b - a) / size[:, None]
    if e.args[2] in ("x", "y"):
        spot = a + along * (target - run[rows, at])[:, None]
        return spot[:, "xy".index(e.args[2])]
    return along[:, ("tangent_x", "tangent_y").index(e.args[2])]
