"""Run one part of a cartridge's script along every branch, and join what comes back."""

from __future__ import annotations

import builtins
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from .choices import Choice, Flag, looked_up, negated
from .library import Typed, extend, outcome, surround
from .lists import Lists
from .loops import (
    Leftover,
    Loops,
    Many,
    Range,
    When,
    copied,
    either_list,
    unfolded,
)
from .rewrite import rewrite
from .shapes import Canvas, Shape
from .standin import make_cadquery
from .symbolic import Num, Tracer, Unroll, Unsupported, call, constant_value, expr_of, select_limit


class Restart(BaseException):
    """A branch could not be joined, or a loop not kept whole: run the script again."""


def _spelled(value: Choice):
    """The number a word spells: a formula where every word is one, else this run's word."""
    try:
        return value.amount()
    except ValueError:
        return float(value.word())


def _environment(tracer: Tracer, canvas: Canvas, settings: dict, part: str) -> dict:
    t = tracer

    def symbolic(values):
        return any(isinstance(v, Num) for v in values)

    class _Number(type):
        def __instancecheck__(cls, value):
            return isinstance(value, (cls.real, Num))

    class Float(metaclass=_Number):
        real = float

        def __new__(cls, value=0.0):
            value = _spelled(value) if isinstance(value, Choice) else value
            return value if isinstance(value, Num) else float(value)

    class Int(metaclass=_Number):
        real = int

        def __new__(cls, value=0, *base):
            value = _spelled(value) if isinstance(value, Choice) else value
            if not isinstance(value, Num):
                return int(value, *base)
            if value.is_integer():
                return value
            if (value.e.vals[t.mask] >= 0).all():
                return call(t, "floor", value)
            up = t.table.make("ceil", value.e)
            return Num(t, t.table.make("if", (value >= 0).e, call(t, "floor", value).e, up))

    def extreme(name):
        real = getattr(builtins, name)

        def pick(*args, key=None, default=None):
            if len(args) == 1 and isinstance(args[0], Many) and key is None and default is None:
                return branches.lists.extreme(name, args[0])
            items = list(args[0]) if len(args) == 1 else list(args)
            if key is not None or not symbolic(items):
                extra = {} if default is None else {"default": default}
                return real(items, key=key, **extra)
            return select_limit(t, name, items)
        return pick

    def length(items):
        if isinstance(items, Many):
            return items.length(t)
        return items.each(len) if isinstance(items, Choice) else len(items)

    def total(items, start=0):
        return branches.lists.total(items, start)

    def counted(*args):
        return Range(t, *args)

    def rounded(value, digits=None):
        return round(value, digits) if digits is not None else (
            call(t, "round", value) if isinstance(value, Num) else round(value))

    class Bool(metaclass=_Number):
        real = bool

        def __new__(cls, value=False):
            if isinstance(value, Many):
                value = value.truth(t)
            return value if isinstance(value, Num) else bool(value)

    class _Word(type):
        def __instancecheck__(cls, value):
            return isinstance(value, (str, Choice, Typed))

    class Text(metaclass=_Word):
        def __new__(cls, value=""):
            if isinstance(value, Typed):
                return value
            if isinstance(value, Num) and value.e.op == "var" \
                    and value.e.args[0] in settings["__flags__"]:
                return Flag(t, value.e)
            return value if isinstance(value, Choice) else str(value)

    def wrap(name, spelled=None):
        real = getattr(math, name)

        def run(*args):
            return call(t, spelled or name, *args) if symbolic(args) else real(*args)
        return run

    maths = SimpleNamespace(**{k: getattr(math, k) for k in dir(math) if not k.startswith("_")})
    for name in ("sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "floor", "ceil",
                 "exp", "log", "pow"):
        setattr(maths, name, wrap(name))
    maths.fabs = lambda v: abs(v)
    maths.radians = lambda v: v * (math.pi / 180) if isinstance(v, Num) else math.radians(v)
    maths.degrees = lambda v: v * (180 / math.pi) if isinstance(v, Num) else math.degrees(v)
    maths.isfinite = lambda v: True if isinstance(v, Num) else math.isfinite(v)
    maths.dist = lambda p, q: maths.hypot(*(a - b for a, b in zip(p, q, strict=True)))

    def hypot(*args):
        if not symbolic(args):
            return math.hypot(*args)
        return call(t, "hypot", *args) if len(args) == 2 else call(
            t, "sqrt", total(a * a for a in args))

    maths.hypot = hypot
    cadquery = extend(make_cadquery(canvas), canvas)

    def load(name, *_, **__):
        if name in ("math", "cadquery"):
            return maths if name == "math" else cadquery
        if name == "argparse":
            return cadquery.Missing("argparse")
        if name in ("typing", "functools", "itertools", "collections", "dataclasses",
                    "__future__", "json"):
            return __import__(name, fromlist=["*"])
        raise Unsupported(f"import {name}")

    def named(name, value):
        name = name.strip("_")
        if isinstance(value, Num):
            if value.e.hint is None and value.e.op not in ("num", "var") and not value.e.loops:
                value.e.hint = name
        elif isinstance(value, cadquery.Workplane) and not value.picked:
            shapes = [s for s in value.stack if isinstance(s, Shape)]
            if len(shapes) == 1 and len(value.stack) == 1 and name not in shapes[0].hints:
                shapes[0].hints.append(name)
        return value

    tries = []

    def attempt(step):
        canvas.trying += step
        if step > 0:
            tries.append(len(t.open))
        elif len(t.open) > tries.pop():
            # The script goes on after a failure half way through a branch or a loop.
            apart(t, t.open[tries[-1] if tries else 0:])

    branches = _Branches(t, canvas, cadquery, part)
    canvas.loop = Loops(t, canvas, cadquery)
    canvas.loop.perhaps = lambda *how: _Perhaps(branches, *how)
    branches.lists = Lists(canvas.loop, branches.blend)
    safe = {k: getattr(builtins, k) for k in dir(builtins) if not k.startswith("_")}
    for name in ("open", "eval", "exec", "compile", "input", "breakpoint"):
        safe.pop(name, None)
    safe.update(float=Float, int=Int, min=extreme("min"), max=extreme("max"), sum=total, len=length,
                enumerate=lambda *a, **k: canvas.loop.numbered(*a, **k),
                range=counted, round=rounded, bool=Bool, str=Text, print=lambda *a, **k: None,
                __import__=load, __build_class__=builtins.__build_class__)
    return surround({
            "__builtins__": safe, "__name__": "__cartridge__", "cq": cadquery, "math": maths,
            "target_part": part, "__named__": named, "__try__": attempt,
            "__fork__": branches.fork, "__pick__": branches.pick, "__in__": branches.among,
            "__both__": branches.both, "__either__": branches.either,
            "__not__": branches.negate, "__loop__": canvas.loop,
            "__item__": branches.item, "__get__": branches.get, "__slice__": slice,
            **settings}, settings, part)


# ── Branches inside a run ─────────────────────────────────────────────────────

class _Branches:
    """What the rewritten script calls where it had an ``if``, ``and``, ``or`` or ``not``."""

    def __init__(self, tracer: Tracer, canvas: Canvas, cadquery, part):
        self.part = part
        self.t, self.c, self.cq = tracer, canvas, cadquery

    def open(self, site, test):
        """The condition, when both outcomes are possible and this site may be joined."""
        test = self.truth(test)
        if isinstance(test, Num) and site not in self.t.unjoined:
            truth = test.e.vals[self.t.mask] != 0
            mixed = truth.any() and not truth.all()
            if self.t.guards is not None:
                self.t.guards.observe(self.part, site, test.e, self.t, mixed)
            if mixed and not any(seen is test.e for seen, _ in self.t.taken):
                return test
        return None

    def fork(self, site, test):
        found = self.open(site, test)
        return _Fork(self, site, found) if found is not None else _Side(bool(self.truth(test)))

    def truth(self, value):
        if isinstance(value, Typed):
            return value.truth()
        return value.truth(self.t) if isinstance(value, Many) else value

    def pick(self, site, test, yes, no):
        found = self.open(site, test)
        if found is None:
            return yes() if self.truth(test) else no()
        fork = _Fork(self, site, found)
        for side in fork.sides():
            fork.keep(side, "value", yes() if side == "yes" else no())
        return fork.get("joined", "value")

    def both(self, *parts):
        return self._logic(parts, "&&", False)

    def either(self, *parts):
        return self._logic(parts, "||", True)

    def _logic(self, parts, op, stops):
        """Python's own rule: the value that settles it, which need not be True or False."""
        out = last = None
        for part in parts:
            value, settled = part(), None
            if isinstance(value, Typed):
                if op == "||" and value.instead is None:
                    rest = parts[parts.index(part) + 1:]
                    if len(rest) != 1:
                        raise Unsupported("a text setting among several choices")
                    return value.or_else(rest[0]())
                value = value.truth()
            if isinstance(value, Many) and (op == "&&" or not isinstance(
                    value.truth(self.t), Num)):
                value = value.truth(self.t)
            if isinstance(value, Many):
                pass
            elif not isinstance(value, Num):
                settled = bool(value)
            else:
                truth = value.e.vals[self.t.mask] != 0
                if truth.all() or not truth.any():
                    settled = bool(truth.all())
            if out is not None:
                out = self._either_of(out, value, op, stops)
            elif settled is None:
                out = value
            elif settled is stops:
                return value
            else:
                last = value
            if settled is stops:
                return out
        return last if out is None else out

    def _either_of(self, a, b, op, stops):
        if isinstance(a, Many):  # `points or [(0, 0)]`
            if not isinstance(b, (list, Many)):
                return a._unroll()
            rest = b.items if isinstance(b, Many) else b
            none = negated(self.t, a.truth(self.t)).e
            return Many([*a.items, *(When(none, "or", v) for v in rest)])
        if not isinstance(b, (Num, int, float)):
            return a if bool(a) is stops else b
        a, b = a.e, expr_of(self.t, b)
        if np.isin(a.vals, (0, 1)).all() and np.isin(b.vals, (0, 1)).all():
            made = b if b.op == "num" and bool(b.args[0]) is stops else (
                a if b.op == "num" else self.t.table.make(op, a, b))
        else:
            made = self.t.table.make("if", a, *((a, b) if stops else (b, a)))
        return Num(self.t, made)

    def blend(self, test: Num, yes, no):
        """One value for both sides of a branch, or ``LookupError``."""
        fork = _Fork(self, "blend", test)
        joiner = _Joiner(self.c)
        joiner.condition, joiner.memo = test.e, {}
        joiner.am, joiner.bm = (fork.outer & ((test.e.vals != 0) == side)
                                for side in (True, False))
        return fork._value(joiner, yes, no)

    def negate(self, value):
        value = self.truth(value)
        if not isinstance(value, Num):
            return not value
        return negated(self.t, value)

    def item(self, table, key):
        if isinstance(table, Many):
            return self.lists.item(table, key)
        try:
            return looked_up(self.t, table, key)
        except LookupError:
            return table[key]

    def get(self, table, key, default=None):
        try:
            return looked_up(self.t, table, key, default)
        except LookupError:
            return table.get(key, default)

    def among(self, value, options):
        if isinstance(options, Choice):
            return options.each(lambda word: value in word)
        if not isinstance(value, Choice):
            return value in options
        if isinstance(options, str):
            return value.each(lambda word: word in options)
        return self.either(*((lambda o=o: value == o) for o in options))


def apart(tracer, places):
    """Give up on keeping these branches and loops whole, and start over."""
    for place in places:
        place.give_up()
    raise Restart from None


class _Side:
    """A branch only one side of which can be reached."""

    def __init__(self, truth):
        self.side, self.kept = "yes" if truth else "no", {}

    def sides(self):
        yield self.side

    def keep(self, slot, name, value):
        if name == "return":
            self.kept[name] = value

    def has(self, *_):
        return False

    def get(self, _slot, name):
        return self.kept[name]


def _not_met(tracer, condition):
    return negated(tracer, Num(tracer, condition)).e


class _Fork:
    """A branch both sides of which are run, one after the other, and joined."""

    def __init__(self, branches: _Branches, site, test: Num):
        self.b, self.t, self.site, self.condition = branches, branches.t, site, test.e
        self.outer = self.t.mask
        self.kept = {"before": {}, "yes": {}, "no": {}, "now": {}}
        self.masks = {}

    def sides(self):
        self.t.open.append(self)
        for side in ("yes", "no"):
            self.t.mask = self.outer & ((self.condition.vals != 0) == (side == "yes"))
            yield side
            self.masks[side] = self.t.mask
            self.kept["now"] = self.kept["before"]
        self.t.open.pop()
        self.t.mask = self.masks["yes"] | self.masks["no"]
        self._join()

    def give_up(self):
        self.t.unjoined.add(self.site)

    def keep(self, slot, name, value):
        self.kept[slot][name] = copied(value)

    def has(self, slot, name):
        return name in self.kept[slot]

    def get(self, slot, name):
        return copied(self.kept[slot][name])

    def _join(self):
        joiner = _Joiner(self.b.c)
        joiner.condition, joiner.memo = self.condition, {}
        joiner.am, joiner.bm = self.masks["yes"], self.masks["no"]
        yes, no = self.kept["yes"], self.kept["no"]
        try:
            self.kept["joined"] = {
                name: self._value(joiner, yes[name], no[name])
                if name in yes and name in no else (yes if name in yes else no)[name]
                for name in {**yes, **no}}
        except LookupError:
            apart(self.t, [self])

    def _lists(self, joiner, a, b):
        if type(a) is type(b) is list and len(a) == len(b):
            try:
                return [self._value(joiner, x, y) for x, y in zip(a, b, strict=True)]
            except LookupError:
                pass
        return either_list(Num(self.t, self.condition), self.site, a, b)

    def _absent(self, joiner, a, b):
        """One side has a shape and the other has ``None``."""
        there, when = (b, _not_met(self.t, self.condition)) if a is None else (a, self.condition)
        shape = getattr(there, "shape", None) if isinstance(there, self.b.cq.Solid) else (
            there.stack[0] if isinstance(there, self.b.cq.Workplane) and len(there.stack) == 1
            and not (there.picked or there.path or there.wires) else None)
        if not isinstance(shape, Shape):
            raise LookupError
        shape = self.b.c.maybe(shape, when)
        return self.b.cq.Solid(shape) if isinstance(there, self.b.cq.Solid) \
            else there._next()._hold(shape)

    def _value(self, joiner, a, b):
        if a is b:
            return a
        numbers = (Num, int, float)
        if isinstance(a, numbers) and isinstance(b, numbers):
            return Num(self.t, joiner.expr(expr_of(self.t, a), expr_of(self.t, b)))
        if isinstance(a, Leftover) or isinstance(b, Leftover):
            return a if isinstance(a, Leftover) else b
        if isinstance(a, (list, Many)) and isinstance(b, (list, Many)):
            return self._lists(joiner, a, b)
        if a is None or b is None:
            return self._absent(joiner, a, b)
        if type(a) is not type(b):
            raise LookupError
        if isinstance(a, tuple):
            if len(a) != len(b):
                raise LookupError
            return type(a)(self._value(joiner, x, y) for x, y in zip(a, b, strict=True))
        if isinstance(a, dict):
            if a.keys() != b.keys():
                raise LookupError
            return {k: self._value(joiner, a[k], b[k]) for k in a}
        if isinstance(a, self.b.cq.Workplane):
            return self._workplane(joiner, a, b)
        if isinstance(a, self.b.cq.Solid):
            return self.b.cq.Solid(joiner.shape(a.shape, b.shape)[0])
        if isinstance(a, self.b.cq.Vector):
            return self.b.cq.Vector(*(self._value(joiner, x, y) for x, y in zip(a, b, strict=True)))
        if a == b:
            return a
        raise LookupError

    def _workplane(self, joiner, a, b):
        if a.picked or b.picked or a.path or b.path:
            raise LookupError
        if (a.wires or b.wires) and a.solid is b.solid and not any(
                isinstance(s, Shape) for w in (a, b) for s in w.stack) \
                and a.frame.ops == b.frame.ops:
            wires = either_list(Num(self.t, self.condition), self.site, a.wires, b.wires)
            out = a._next(stack=[])
            out.wires = [w.looped(turns) for w, turns in unfolded(wires)]
            return out
        if a.wires or b.wires:
            raise LookupError
        if len(a.stack) != len(b.stack) and a.stack and b.stack and all(
                isinstance(s, Shape) for w in (a, b) for s in w.stack):
            stack = either_list(Num(self.t, self.condition), self.site, a.stack, b.stack)
            out = a._next()
            out.stack = [self.b.c.maybe(s, turns[0][0]) if turns else s
                         for s, turns in unfolded(stack)]
            out.solid = out.stack[0]
            return out
        if len(a.stack) != 1 or len(b.stack) != 1 or not all(
                isinstance(w.stack[0], Shape) for w in (a, b)):
            raise LookupError
        out = a._next()
        out._hold(joiner.shape(a.stack[0], b.stack[0])[0])
        return out


class _Perhaps(_Fork):
    """A pass of a counted-out loop that only some settings reach."""

    whole = False

    def __init__(self, branches: _Branches, site, reached: Num, value):
        super().__init__(branches, site, reached)
        self.value = value
        self.t.mask = self.outer & (self.condition.vals != 0)
        self.t.open.append(self)

    def keep(self, slot, name, value):
        super().keep({"before": "no", "after": "yes"}[slot], name, value)

    def has(self, slot, name):
        return name in self.kept.get(slot, ())

    def leave(self):
        self.t.open.pop()
        self.masks = {"yes": self.t.mask, "no": self.outer & (self.condition.vals == 0)}
        self.t.mask = self.masks["yes"] | self.masks["no"]
        self._join()


# ── Joining branches ──────────────────────────────────────────────────────────

class _Joiner:
    def __init__(self, canvas: Canvas):
        self.c = canvas

    def tree(self, tree):
        if tree[0] == "leaf":
            return tree[1], tree[2]
        _, condition, yes, no = tree
        (a, am), (b, bm) = self.tree(yes), self.tree(no)
        mask = am | bm
        if a is None or b is None:
            # The script refuses one side: the graph refuses the same settings.
            return self._refusing(condition, b if a is None else a, a is None), mask
        self.condition, self.am, self.bm, self.memo = condition, am, bm, {}
        return self.shape(a, b)[0], mask

    def _refusing(self, condition, kept, when_true):
        if kept is None:
            return None
        if kept.type == "maybe":
            kept = self.c.node("require", dict(kept.params), kept.inputs)
        allowed = Num(self.c.t, condition)
        if when_true:
            allowed = negated(self.c.t, allowed)
        if kept.type == "require":
            both = self.c.t.table.make("&&", allowed.e, kept.params["when"])
            return self.c.node("require", {"when": both}, kept.inputs)
        return self.c.node("require", {"when": allowed.e}, {"shape": kept})

    def expr(self, a, b):
        if a is b or np.array_equal(a.vals[self.bm], b.vals[self.bm]):
            return a
        if np.array_equal(a.vals[self.am], b.vals[self.am]):
            return b
        return self.c.t.table.make("if", self.condition, a, b)

    def value(self, a, b):
        if hasattr(a, "vals") and hasattr(b, "vals"):
            return self.expr(a, b)
        if isinstance(a, dict) and isinstance(b, dict) and a.keys() == b.keys():
            return {k: self.value(a[k], b[k]) for k in a}
        if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
            return [self.value(x, y) for x, y in zip(a, b, strict=True)]
        if a == b and type(a) is type(b):
            return a
        raise LookupError

    def shape(self, a, b):
        """(the joined node, how many ``select`` nodes it took)."""
        if a is b:
            return a, 0
        key = (a.uid, b.uid)
        if key in self.memo:
            return self.memo[key]
        whole = (self.c.node("select", {"when": self.condition},
                             {"if_true": a, "if_false": b}), 1)
        self.memo[key] = whole
        solid = not a.type.startswith("profile_")
        if a.type != b.type or a.inputs.keys() != b.inputs.keys() \
                or (solid and (_under(a, b) or _under(b, a))):
            if not solid or b.type.startswith("profile_"):
                raise LookupError
            return whole
        try:
            params = self.value(a.params, b.params)
            inputs, cost = {}, 0
            for name in a.inputs:
                inputs[name], more = self.shape(a.inputs[name], b.inputs[name])
                cost += more
        except LookupError:
            if solid:
                return whole
            raise
        if cost <= 1 or not solid:
            joined = self.c.node(a.type, params, inputs)
            joined.hints = joined.hints or list(a.hints or b.hints)
            self.memo[key] = (joined, cost)
        return self.memo[key]


def _under(root: Shape, wanted: Shape) -> bool:
    stack, seen = [root], set()
    while stack:
        node = stack.pop()
        if node is wanted:
            return True
        if node.uid not in seen:
            seen.add(node.uid)
            stack.extend(node.inputs.values())
    return False


# ── One part ──────────────────────────────────────────────────────────────────

def settings_of(tracer: Tracer, manifest: dict, samples: list[dict]) -> tuple[dict, dict]:
    """The script's globals as symbols, and what the graph must declare for each."""
    out, declared = {"__flags__": set()}, {}
    for p in manifest.get("parameters") or []:
        name = p["id"]
        if name == "target_part" or "default" not in p:
            continue
        values = [s[name] for s in samples]
        if any(isinstance(v, str) for v in values):
            words = [o["value"] if isinstance(o, dict) else o
                     for o in p.get("options") or p.get("enum") or []]
            if not words:
                trim = [float(len(str(v).strip())) for v in values]
                out[name] = Typed(tracer, name, p["default"], trim)
                declared[name] = {"default": p["default"], "measure": "length"}
                continue
            # An old preset may still give the place of the word in the list; so may a graph.
            values = [words[int(v)] if isinstance(v, (int, float)) and not isinstance(v, bool)
                      and 0 <= v < len(words) and v == int(v) and v not in words else v
                      for v in values]
            words += [w for w in dict.fromkeys(values) if w not in words]
            if not all(isinstance(w, str) for w in words):
                raise Unsupported(f"a {p.get('type')} setting of words and numbers")
            expr = tracer.table.variable(name, [words.index(v) for v in values])
            out[name] = Choice(tracer, expr, words)
            declared[name] = {"default": p["default"], "map": {w: i for i, w in enumerate(words)}}
        else:
            if p.get("type") == "checkbox" or all(isinstance(v, bool) for v in values):
                out["__flags__"].add(name)
            out[name] = Num(tracer, tracer.table.variable(name, values))
            declared[name] = {"default": p["default"]}
    return out, declared


def compile_script(path: Path):
    return rewrite(path.read_text(encoding="utf-8"), str(path))


def trace_part(code, tracer: Tracer, canvas: Canvas, settings: dict, part: str) -> Shape:
    errors = []

    def run():
        canvas.trying = 0
        environment = _environment(tracer, canvas, settings, part)
        try:
            exec(code, environment)  # noqa: S102 - the commons' own source, with no I/O
            found = outcome(environment)
            if found is None:
                errors.append("no result")
                return None
            shape = environment["cq"].shape_of(found)
        except RecursionError as exc:
            raise Unsupported("a formula nested too deep") from exc
        except Unsupported:
            loops = [place for place in tracer.open if hasattr(place, "turns")]
            if loops:
                apart(tracer, loops)
            raise
        except Unroll as exc:
            again(exc.loops, exc.places)
        except Exception as exc:  # noqa: BLE001 - the script refusing a setting
            if tracer.open:
                apart(tracer, tracer.open)
            errors.append(f"{type(exc).__name__}: {exc}"[:160])
            return None
        if shape.loops:
            again(shape.loops)
        if shape.type == "maybe":  # nothing at all is not a part
            shape = canvas.node("require", dict(shape.params), shape.inputs)
        return shape

    def again(loops, places=()):
        sites = {tracer.sites[name] for name in loops}
        if not sites - tracer.unrolled and not set(places) - tracer.unjoined:
            raise Unsupported("a loop that cannot be followed")
        tracer.unrolled |= sites
        tracer.unjoined |= set(places)
        raise Restart from None

    for _ in range(400):
        try:
            shape, _ = _Joiner(canvas).tree(tracer.explore(run))
            break
        except Restart:
            continue
    else:
        raise Unsupported("branches that cannot be joined")
    if shape is None:
        raise Unsupported(f"the script failed on every branch ({errors[0]})")
    return shape


__all__ = ["compile_script", "constant_value", "expr_of", "settings_of", "trace_part"]
