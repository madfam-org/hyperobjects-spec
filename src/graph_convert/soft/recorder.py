"""What one conversion remembers beyond its formulas: lines measured, loops, open branches.

A garment script measures what it has drawn: the neck opening sets the length of the band,
and a sleeve cap is bent until it is as long as the armhole. A measured length is no formula
of the settings, so it enters the formulas as a variable of its own (``@1``) and the recorder
keeps what was measured. The names that only mean something inside one node start with ``#``:
the counter of a repeated mark, and the unknown a curve is fitted by.
"""

from __future__ import annotations

from functools import cache

import numpy as np

from ..symbolic import (
    _BINARY,
    FUNCTIONS,
    Expr,
    Num,
    Tracer,
    Unsupported,
    arithmetic,
    call,
    expr_of,
    negative,
)
from ..trace import Choice

#: How finely a curve is walked to know its length while tracing. Only branches are decided
#: with it; the graph measures with the kernel's own flattening.
STEPS = np.linspace(0.0, 1.0, 33)
FIT_ROUNDS = 40


class Restart(BaseException):
    """The way a branch or a loop was followed does not work; run the script again."""


#: The recorder of the conversion being run. One at a time.
_now: list[Recorder] = []


def use(recorder: Recorder):
    _now[:] = [recorder]


def now() -> Recorder:
    return _now[0]


class Frame:
    """One side of a branch while it is run: what it changed in things others can see."""

    __slots__ = ("site", "serial", "journal")

    def __init__(self, site, serial):
        self.site, self.serial, self.journal = site, serial, {}


class Recorder:
    def __init__(self, samples: int, seed: int = 7):
        self.t = Tracer(samples)
        self.samples, self.seed = samples, seed
        #: ``@n`` → what was measured; ``#n`` → what the local name counts or stands for.
        self.measured: dict[str, dict] = {}
        self.locals: dict[str, dict] = {}
        self._known: dict = {}
        self._free: dict[int, frozenset] = {}
        #: Loops that are run round by round, because once for all rounds did not work.
        self.spread: set = set()
        #: The settings that are yes or no.
        self.flags: frozenset = frozenset()
        self.begin()

    def begin(self):
        self.sides: list[Frame] = []
        #: What holds where the script is now: the branch sides it is in.
        self.conditions: list[Expr] = []
        self.loops: list[str] = []
        self.refusals: list[tuple[Expr, object]] = []
        self.serial = 0
        self._serials: dict[int, int] = {}

    def begin_again(self):
        self.t.__dict__.pop("decide", None)

    def finish(self):
        """Every run is done: from here on nothing may ask which way a setting goes."""
        def decide(condition):
            truth = condition.vals != 0
            if truth.all() or not truth.any():
                return bool(truth.all())
            raise Unsupported("a question about a setting once the script has run")
        self.t.mask = np.ones(self.samples, dtype=bool)
        self.t.decide = decide

    def tick(self) -> int:
        self.serial += 1
        return self.serial

    def serial_of(self, thing) -> int:
        return self._serials.setdefault(id(thing), len(self._serials))

    # ── numbers ───────────────────────────────────────────────────────────────
    def e(self, value) -> Expr:
        return expr_of(self.t, value)

    def num(self, value) -> Num:
        return value if isinstance(value, Num) else Num(self.t, self.e(value))

    def variable_named(self, name: str) -> Num:
        return Num(self.t, self.t.table.make("var", name))

    def _variable(self, store, mark, key, vals, about) -> Num:
        found = self._known.get(key)
        if found is None:
            name = f"{mark}{len(store) + 1}"
            store[name] = about
            found = self._known[key] = Num(self.t, self.t.table.variable(name, vals()))
        return found

    def measure(self, kind: str, about: dict) -> Num:
        """The number ``kind`` of measurement gives, the same variable for the same thing."""
        about = {"kind": kind, **about}
        key = _signature({k: v for k, v in about.items() if k != "of"})
        found = self._variable(self.measured, "@", key,
                               lambda: self._value_of(about, Values(self)), about)
        if "of" in about:  # the thing as this run of the script drew it
            self.measured[found.e.args[0]]["of"] = about["of"]
        return found

    def _random(self):
        return np.random.default_rng([self.seed, len(self.locals)]).random(self.samples)

    def counter(self, count: Num, site) -> Num:
        """The number of one copy, for a loop run once on behalf of all its rounds."""
        count = self.num(count)
        return self._variable(
            self.locals, "#", ("counter", site, count.e.uid),
            lambda: np.floor(self._random() * np.maximum(count.e.vals, 1)),
            {"kind": "counter", "count": count.e, "site": site})

    def unknown(self, low, high) -> Num:
        a, b = self.e(low), self.e(high)
        return self._variable(
            self.locals, "#", ("unknown", a.uid, b.uid, self.tick()),
            lambda: a.vals + (b.vals - a.vals) * self._random(), {"kind": "unknown"})

    def fitted(self, unknown: Num, low, high, miss, within=0.0, narrowed=0.0) -> Num:
        """The value of ``unknown`` between ``low`` and ``high`` where ``miss`` is nothing."""
        return self.measure("fit", {"unknown": unknown.e, "low": self.e(low), "high": self.e(high),
                                    "miss": self.e(miss), "within": within,
                                    "narrowed": narrowed})

    def spread_out(self, counter: str):
        """Run the loop this counter counts round by round, from the start."""
        about = self.locals[counter]
        if about["kind"] != "counter" or about["site"] in self.spread:
            raise Unsupported("a repeated thing that cannot be taken one at a time")
        self.spread.add(about["site"])
        raise Restart

    def free(self, expr: Expr) -> frozenset:
        """The local names (``#n``) an expression depends on, through what it measures too."""
        todo = [expr]
        while todo:
            node = todo[-1]
            if node.uid in self._free:
                todo.pop()
                continue
            children = [a for a in node.args if isinstance(a, Expr)]
            waiting = [c for c in children if c.uid not in self._free]
            if waiting:
                todo += waiting
                continue
            todo.pop()
            names = frozenset().union(*(self._free[c.uid] for c in children))
            if node.op == "var" and node.args[0][0] == "#":
                names = frozenset((node.args[0],))
            elif node.op == "var" and node.args[0][0] == "@":
                about = self.measured[node.args[0]]
                names = self.free_in([v for k, v in about.items() if k != "of"])
                if about["kind"] == "fit":
                    names -= {about["unknown"].args[0]}
            self._free[node.uid] = names
        return self._free[expr.uid]

    def free_in(self, value) -> frozenset:
        """The same for anything recorded; a counter is not free inside what it counts."""
        if isinstance(value, Expr):
            return self.free(value)
        if isinstance(value, Num):
            return self.free(value.e)
        if type(value).__name__ == "Many":
            return self.free(value.count) | (self.free_in(value.value) - {value.counter})
        return frozenset().union(*(self.free_in(v) for v in _inside(value)))

    # ── the same thing with another number in it ──────────────────────────────
    def swap(self, value, given: dict[str, Expr]):
        """``value`` with some local names replaced, everywhere inside it."""
        memo: dict = {}

        def expr(e: Expr) -> Expr:
            if not self.free(e) & given.keys():
                return e
            if e.uid not in memo:
                if e.op == "var":
                    name = e.args[0]
                    if name in given:
                        memo[e.uid] = given[name]
                    else:
                        about = {k: thing(v) for k, v in self.measured[name].items()
                                 if k != "kind"}
                        memo[e.uid] = self.measure(self.measured[name]["kind"], about).e
                else:
                    memo[e.uid] = build(self.t, e.op, [expr(a) for a in e.args])
                if memo[e.uid].hint is None and memo[e.uid].op not in ("num", "var"):
                    memo[e.uid].hint = e.hint
            return memo[e.uid]

        def thing(v):
            if isinstance(v, Expr):
                return expr(v)
            if v is None or isinstance(v, (str, int, float)):
                return v
            if not self.free_in(v) & given.keys():
                return v
            if id(v) in memo:
                return memo[id(v)][1]
            if type(v).__name__ == "Many":
                out = self._swap_many(v, given)
            elif isinstance(v, (list, tuple)):
                out = type(v)(thing(x) for x in v)
            elif isinstance(v, dict):
                out = {k: thing(x) for k, x in v.items()}
            else:
                out = object.__new__(type(v))
                for name in slots(type(v)):
                    if name == "t":
                        out.t = v.t
                    elif hasattr(v, name):
                        object.__setattr__(out, name, thing(getattr(v, name)))
            memo[id(v)] = (v, out)
            return out

        return thing(value)

    def _swap_many(self, many, given):
        """Inside a repeated thing its own counter is its own, whatever is replaced outside."""
        inner = {k: v for k, v in given.items() if k != many.counter}
        counter, value = many.counter, many.value
        if any(counter in self.free(v) for v in inner.values()):
            fresh = self.counter(Num(self.t, many.count), ("fresh", counter, len(self.locals)))
            value = self.swap(value, {counter: fresh.e})
            counter = fresh.e.args[0]
        return type(many)(counter, self.swap(many.count, given), self.swap(value, inner))

    def _value_of(self, about: dict, values: Values) -> np.ndarray:
        kind = about["kind"]
        if kind == "length":
            return lengths(values, about["segments"])
        if kind == "area":
            return areas(values, about["segments"])
        if kind == "along":
            return along(values, about["segments"], values(about["t"]))[about["what"]]
        if kind == "fit":
            return self._fit(about, values)
        raise Unsupported(f"measuring {kind}")

    def _fit(self, about, values):
        name = about["unknown"].args[0]

        def miss(at):
            return Values(self, {**values.given, name: at})(about["miss"])

        low, high = values(about["low"]).copy(), values(about["high"]).copy()
        at_low, at_high = miss(low), miss(high)
        out_of_reach = at_low * at_high > 0
        nearer = np.where(np.abs(at_low) < np.abs(at_high), low, high)
        for _ in range(FIT_ROUNDS):
            middle = (low + high) / 2
            found = miss(middle)
            below = at_low * found > 0
            low, high = np.where(below, middle, low), np.where(below, high, middle)
        return np.where(out_of_reach, nearer, (low + high) / 2)

    # ── changing something in place ───────────────────────────────────────────
    def changing(self, holder):
        """Called before a thing changes, so that each side of a branch changes its own."""
        for frame in self.sides:
            if holder.serial < frame.serial and id(holder) not in frame.journal:
                frame.journal[id(holder)] = (holder, holder.state())


def build(t: Tracer, op: str, args: list[Expr]) -> Expr:
    """An operation on formulas, simplified the way the script's own would be."""
    if op in ("+", "-", "*", "/", "%"):
        return arithmetic(t, op, *args_as_nums(t, args)).e
    if op == "neg":
        return negative(t, Num(t, args[0])).e
    if op in FUNCTIONS:
        return call(t, op, *args_as_nums(t, args)).e
    if op == "if" and args[0].op == "num":
        return args[1] if args[0].args[0] else args[2]
    if all(a.op == "num" for a in args):
        return t.table.num(t.table.make(op, *args).vals[0])
    return t.table.make(op, *args)


def args_as_nums(t, args):
    return [Num(t, a) for a in args]


@cache
def slots(kind) -> list[str]:
    """Every field of a recorded thing, its own and those it inherits."""
    return [n for c in kind.__mro__ for n in getattr(c, "__slots__", ())]


def _inside(value):
    if isinstance(value, dict):
        return value.values()
    if isinstance(value, (list, tuple)):
        return value
    if isinstance(value, Choice):
        return (value.e,)
    return value.parts() if hasattr(value, "parts") else ()


def _signature(value):
    if isinstance(value, Expr):
        return ("e", value.uid)
    if isinstance(value, dict):
        return tuple((k, _signature(v)) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return tuple(_signature(v) for v in value)
    if type(value).__name__ == "Many":
        return ("many", value.counter, value.count.uid, _signature(value.value))
    return value


def exprs_in(value):
    """Every formula inside a record, a list or a recorded shape."""
    if isinstance(value, Expr):
        yield value
    elif isinstance(value, (Num, Choice)):
        yield value.e
    elif isinstance(value, dict):
        for child in value.values():
            yield from exprs_in(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from exprs_in(child)
    elif hasattr(value, "parts"):
        yield from exprs_in(value.parts())


def measured_in(expr: Expr) -> list[str]:
    """The measured numbers a formula reads itself, in the order they were measured."""
    out, seen, todo = [], set(), [expr]
    while todo:
        node = todo.pop()
        if node.uid in seen:
            continue
        seen.add(node.uid)
        if node.op == "var" and node.args[0][0] == "@":
            out.append(node.args[0])
        todo += [a for a in node.args if isinstance(a, Expr)]
    return sorted(out, key=lambda n: int(n[1:]))


class Values:
    """The value of a formula at every sample, with some variables given other values."""

    def __init__(self, recorder: Recorder, given: dict | None = None):
        self.r, self.given, self.memo = recorder, given or {}, {}

    def __call__(self, expr: Expr) -> np.ndarray:
        if not self.given or not (self.r.free(expr) & self.given.keys()):
            return expr.vals
        found = self.memo.get(expr.uid)
        if found is None:
            found = self.memo[expr.uid] = self._work_out(expr)
        return found

    def _work_out(self, expr):
        if expr.op == "var":
            name = expr.args[0]
            return self.given[name] if name in self.given \
                else self.r._value_of(self.r.measured[name], self)
        vals = [self(a) for a in expr.args]
        with np.errstate(all="ignore"):
            if expr.op in _BINARY:
                return np.asarray(_BINARY[expr.op](*vals), dtype=float)
            if expr.op == "neg":
                return -vals[0]
            if expr.op == "!":
                return (vals[0] == 0).astype(float)
            if expr.op == "if":
                return np.where(vals[0] != 0, vals[1], vals[2])
            return np.asarray(FUNCTIONS[expr.op](*vals), dtype=float)


# ── Measuring, at every sample at once ────────────────────────────────────────

def walk(values: Values, segments) -> np.ndarray:
    """Points along a run of segments: an array of (sample, point, x or y)."""
    runs = []

    def add(values, segment):
        ends = [np.stack([values(x), values(y)], axis=-1) for x, y in segment]
        if len(ends) == 2:
            run = np.stack(ends, axis=1)
        else:
            t = STEPS[None, :, None]
            p, a, b, q = (e[:, None, :] for e in ends)
            run = p * (1 - t) ** 3 + 3 * a * t * (1 - t) ** 2 + 3 * b * t * t * (1 - t) + q * t ** 3
        runs.append(run if not runs else run[:, 1:])

    for segment in segments:
        if type(segment).__name__ != "Many":
            add(values, segment)
            continue
        count = np.maximum(values(segment.count), 1)
        for i in range(int(min(count.max(), 400))):
            # A sample with fewer copies stays at its last one, which adds no length.
            at = np.minimum(i, count - 1)
            copy = Values(values.r, {**values.given, segment.counter: at})
            before = len(runs)
            add(copy, segment.value)
            if before and (at != i).any():
                late = at != i
                runs[-1][late] = runs[-1][late][:, -1:]
    return np.concatenate(runs, axis=1)


def _steps(points):
    return np.linalg.norm(np.diff(points, axis=1), axis=-1)


def lengths(values, segments) -> np.ndarray:
    return _steps(walk(values, segments)).sum(axis=1)


def signed_areas(values, segments) -> np.ndarray:
    p = walk(values, segments)
    q = np.roll(p, -1, axis=1)
    return (p[..., 0] * q[..., 1] - q[..., 0] * p[..., 1]).sum(axis=1) / 2


def areas(values, segments) -> np.ndarray:
    return np.abs(signed_areas(values, segments))


def along(values, segments, t) -> dict[str, np.ndarray]:
    """The point a share ``t`` of the way along, and the direction there."""
    points = walk(values, segments)
    steps = _steps(points)
    run = np.concatenate([np.zeros((len(points), 1)), np.cumsum(steps, axis=1)], axis=1)
    target = np.clip(t, 0, 1) * run[:, -1]
    at = np.clip((run < target[:, None]).sum(axis=1) - 1, 0, steps.shape[1] - 1)
    rows = np.arange(len(points))
    a, b = points[rows, at], points[rows, at + 1]
    step = np.maximum(steps[rows, at], 1e-12)
    share = np.clip((target - run[rows, at]) / step, 0, 1)[:, None]
    place, way = a + (b - a) * share, (b - a) / step[:, None]
    return {"x": place[:, 0], "y": place[:, 1], "dx": way[:, 0], "dy": way[:, 1]}


__all__ = ["Frame", "Recorder", "Restart", "Values", "build", "exprs_in", "measured_in", "now",
           "signed_areas", "slots", "use", "walk"]
