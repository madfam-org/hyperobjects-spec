"""Loops, kept as loops.

``for i in range(n)`` runs its body once, with ``i`` standing for every count at the same
time. What the body added to a shape is then one thing placed by a formula in ``i``, and
that is a row, a ring, or a repeat. When it is anything else (the thing itself changes with
``i``, say) the tracer is told to unroll that loop and the script runs again.
"""

from __future__ import annotations

import math
import zlib

import numpy as np

from y4d_spec.graph.graph_engine import MAX_PATTERN_COUNT

from .choices import negated
from .shapes import Canvas, Shape
from .symbolic import (
    Expr,
    Num,
    Tracer,
    Unroll,
    Unsupported,
    arithmetic,
    call,
    constant_value,
    expr_of,
    negative,
)

_NUMBERS = (Num, int, float)
_MAX_SEPARATE_TURNS = 40
_CARRY = frozenset({"fillet", "chamfer", "shell"})


class Each:
    """One value for every ``index`` from 0 to ``count`` - 1."""

    def __init__(self, count: Expr, index: Expr, value):
        self.count, self.index, self.value = count, index, value


class SpacedSolids(Each):
    """A nonempty row of placed solids that a compound can take as a repeat."""


class When:
    """One value that is only there where ``condition`` holds. ``site`` is what decided it."""

    def __init__(self, condition: Expr, site, value):
        self.condition, self.site, self.value = condition, site, value


def unfolded(items):
    """(value, what it stands in from the outermost) for each item of a list.

    That is a tuple of ``(count, counter)`` for each loop, and of ``(condition, site)`` with
    the site a whole number for each branch.
    """
    for item in items.items if isinstance(items, Many) else items:
        turns = []
        while isinstance(item, (Each, When)):
            turns.append((item.count, item.index) if isinstance(item, Each)
                         else (item.condition, item.site))
            item = item.value
        yield item, tuple(turns)


def is_loop(turn) -> bool:
    return isinstance(turn[1], Expr)


def folded(value, turns):
    for turn in reversed(turns):
        value = Each(*turn, value) if is_loop(turn) else When(*turn, value)
    return value


def unrolled(turns):
    """The error that asks for these loops and branches to be followed one by one."""
    return Unroll((name for turn in turns if is_loop(turn) for name in turn[1].loops),
                  (turn[1] for turn in turns if not is_loop(turn)))


def either_list(condition, site, yes, no):
    """One list for both sides of a branch: what they share, then what each has besides."""
    a = yes.items if isinstance(yes, Many) else yes
    b = no.items if isinstance(no, Many) else no
    same = 0
    while same < min(len(a), len(b)) and a[same] is b[same]:
        same += 1
    out = list(a[:same])
    if len(a) > same:
        out += [When(condition.e, site, v) for v in a[same:]]
    if len(b) > same:
        out += [When(negated(condition.t, condition).e, site, v) for v in b[same:]]
    return Many(out) if len(out) > same or isinstance(yes, Many) else out


class Many:
    """A list some of whose items stand for many. Asking what only a list knows unrolls it."""

    def __init__(self, items):
        self.items = list(items)

    def append(self, item):
        self.items.append(item)

    def extend(self, more):
        self.items += more.items if isinstance(more, Many) else list(more)

    def copy(self):
        return Many(self.items)

    def __add__(self, more):
        out = self.copy()
        out.extend(more)
        return out

    def __radd__(self, before):
        return Many([*before, *self.items])

    def __iadd__(self, more):
        self.extend(more)
        return self

    def _unroll(self, *_, **__):
        raise unrolled([turn for _, turns in unfolded(self) for turn in turns])

    def length(self, tracer):
        """How many items there are, as a formula."""
        total, table = 0, tracer.table
        for _, turns in unfolded(self):
            size = table.num(1)
            for turn in reversed(turns):
                if is_loop(turn):
                    if size.loops & turn[1].loops:
                        self._unroll()
                    many = Num(tracer, turn[0])
                    if (turn[0].vals < 0).any():
                        many = call(tracer, "max", many, 0)
                    size = expr_of(tracer, arithmetic(tracer, "*", many, Num(tracer, size)))
                else:
                    size = table.make("if", turn[0], size, table.num(0))
            total = arithmetic(tracer, "+", total, Num(tracer, size))
        return total

    def truth(self, tracer):
        """Whether there is any item at all: a formula where that depends on a setting."""
        some = None
        for _, turns in unfolded(self):
            here, never = None, False
            for at, sure in turns:
                if isinstance(sure, Expr):
                    at = tracer.table.make(">=", at, tracer.table.num(1))
                if at.loops:
                    self._unroll()
                never = never or tracer.certain(at) is False
                if tracer.certain(at) is None:
                    here = at if here is None else tracer.table.make("&&", here, at)
            if never:
                continue
            if here is None:
                return True
            some = here if some is None else tracer.table.make("||", some, here)
        return False if some is None else Num(tracer, some)

    __iter__ = __len__ = __getitem__ = __contains__ = __bool__ = __eq__ = _unroll
    __hash__ = None

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self._unroll


class Range:
    """``range`` with a setting in it. Outside a loop it can only be counted out."""

    def __init__(self, tracer: Tracer, *args):
        self.t = tracer
        self.start, self.stop, self.step = (0, *args, 1) if len(args) == 1 else (*args, 1)[:3]

    def plain(self):
        return range(*(int(a.concrete()) if isinstance(a, Num) else int(a)
                       for a in (self.start, self.stop, self.step)))

    def __iter__(self):
        return iter(self.plain())

    def __len__(self):
        return len(self.plain())

    def __getitem__(self, at):
        return self.plain()[at]

    def count(self):
        length = arithmetic(self.t, "-", self.stop, self.start)
        if constant_value(expr_of(self.t, self.step)) != 1:
            length = call(self.t, "ceil", arithmetic(self.t, "/", length, self.step))
        return Num(self.t, expr_of(self.t, length))


class Leftover:
    """What a loop left in a name of its own: the last value, which has no formula."""

    def __init__(self, loops):
        self.__dict__["_loops"] = loops

    def _unroll(self, *_, **__):
        raise Unroll(self._loops)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self._unroll()


for _name in ("add radd sub rsub mul rmul truediv rtruediv floordiv rfloordiv mod rmod pow rpow "
              "neg pos abs lt le gt ge eq ne bool int float index iter len getitem contains call "
              "str format hash").split():
    setattr(Leftover, f"__{_name}__", Leftover._unroll)


# ── A step of a loop ──────────────────────────────────────────────────────────

def copied(value):
    """A list is kept as it is now: what runs next may go on to change it."""
    return value.copy() if type(value) is list or isinstance(value, Many) else value


class Step:
    """One pass through a loop's body, for a single value."""

    whole, condition = False, None

    def __init__(self, value):
        self.value = value

    def keep(self, *_):
        """Nothing to join after a single pass."""

    def has(self, *_):
        return False

    def leave(self):
        """Nothing to join after a single pass."""


class WholeStep(Step):
    """One pass that stands for all of them."""

    whole = True

    def __init__(self, loops, site, turns, value, running, known=None):
        super().__init__(value)
        self.l, self.site, self.turns, self.running = loops, site, turns, running or ()
        #: How each running total grows, once the first pass has shown it.
        self.known, self.markers = known, {}
        self.grown: dict = {}
        self.kept = {"before": {}, "start": {}, "after": {}, "joined": {}}
        self.counters = frozenset().union(*(i.loops for _, i in turns))
        t = loops.t
        self.outer = t.mask
        for count, _ in turns:
            t.mask = t.mask & (count.vals >= 1)
        t.live += [i for _, i in turns]
        t.open.append(self)

    def give_up(self):
        self.l.t.unrolled.add(self.site)

    def fail(self):
        raise Unroll(self.counters)

    def keep(self, slot, name, value):
        self.kept[slot][name] = copied(value)
        if slot != "before" or name not in self.running or not isinstance(value, _NUMBERS):
            return
        t, expr = self.l.t, expr_of(self.l.t, value)
        growth = self.known and self.known.get(name)
        if growth is not None:
            self.kept["start"][name] = Num(t, expr) + Num(t, self.turns[0][1]) * growth
            return
        marker = t.table.variable(f"#was.{self.site}.{name}.{expr.uid}", expr.vals)
        t.sites[marker.args[0]] = self.site
        self.markers[name] = marker
        self.kept["start"][name] = Num(t, marker)

    def has(self, slot, name):
        return name in self.kept[slot]

    def get(self, slot, name):
        return copied(self.kept[slot][name])

    def may_be_empty(self) -> bool:
        return any((count.vals[self.outer] < 1).any() for count, _ in self.turns)

    @property
    def again(self) -> bool:
        return self.known is None and bool(self.markers)

    def leave(self):
        t = self.l.t
        t.open.pop()
        del t.live[-len(self.turns):]
        before, after = self.kept["before"], self.kept["after"]
        for name, marker in self.markers.items():
            self.grown[name] = self._growth(marker, after.get(name))
        for name in self.running:
            self._handed_on(before.get(name), after.get(name))
        if self.again:
            joined = before
        else:
            joined = {name: self._join(name, before.get(name), value)
                      if name in before and not isinstance(before[name], Leftover)
                      else self._new(value) for name, value in after.items()}
        self.kept["joined"] = joined
        for count, _ in self.turns:
            t.mask = t.mask | (self.outer & (count.vals < 1))

    def _handed_on(self, a, b):
        """A point, a list or a table that the next pass reads must not have changed."""
        cq = self.l.cq
        if isinstance(a, (*_NUMBERS, cq.Workplane, cq.Solid, Leftover, type(None))):
            return
        if isinstance(a, (list, tuple, dict)) and type(a) is type(b) and len(a) == len(b):
            pairs = zip(a.values(), b.values(), strict=True) if isinstance(a, dict) \
                else zip(a, b, strict=True)
            if all(p is q or (isinstance(p, _NUMBERS) and isinstance(q, _NUMBERS) and expr_of(
                    self.l.t, p) is expr_of(self.l.t, q)) for p, q in pairs):
                return
        if isinstance(a, Many) and isinstance(b, Many) and len(a.items) == len(b.items) \
                and all(p is q for p, q in zip(a.items, b.items, strict=True)):
            return
        if a is not b and not (isinstance(a, str) and a == b):
            self.fail()

    def _growth(self, marker, last):
        """What a running total gains each time round, or None when it is set afresh."""
        t = self.l.t
        if not isinstance(last, _NUMBERS):
            self.fail()
        last = expr_of(t, last)
        if not marker.loops & last.loops:
            return None
        found = self.l.linear(last, marker)
        if found is None or constant_value(found[0].e) != 1 or found[1].e.loops \
                or len(self.turns) > 1:
            self.fail()
        return found[1]

    def _live(self, value) -> bool:
        if isinstance(value, Num):
            return bool(value.e.loops & self.counters) or self._marked(value.e.loops)
        return not isinstance(value, (int, float, str, bool, type(None)))

    def _marked(self, loops) -> bool:
        return any(m.loops & loops for m in self.markers.values())

    def _new(self, value):
        return Leftover(self.counters) if self._live(value) else value

    def _join(self, name, a, b):  # noqa: C901 - one case for each kind of value
        own, t = self.l, self.l.t
        if a is b:
            return a
        if isinstance(a, _NUMBERS) and isinstance(b, _NUMBERS):
            growth = self.known and self.known.get(name)
            if growth is not None:
                most = call(t, "max", Num(t, self.turns[0][0]), 0)
                return Num(t, expr_of(t, a)) + most * growth
            if self._live(b) or (self.may_be_empty() and expr_of(t, a) is not expr_of(t, b)):
                return Leftover(self.counters)
            return b
        if isinstance(b, (list, Many)) and isinstance(a, (list, Many)):
            old = a.items if isinstance(a, Many) else a
            new = b.items if isinstance(b, Many) else b
            if len(new) < len(old) or any(p is not q for p, q in zip(old, new, strict=False)):
                self.fail()
            if len(new) == len(old):
                return a
            if any(self._marked(_loops_of(v)) for v in new[len(old):]):
                self.fail()
            return Many([*old, *own.collected(new[len(old):], self.turns)])
        try:
            if isinstance(b, own.cq.Workplane) and (a is None or isinstance(a, own.cq.Workplane)):
                return self._workplane(a, b)
            if isinstance(b, own.cq.Solid) and (a is None or isinstance(a, own.cq.Solid)):
                return own.cq.Solid(self._shape(a and a.shape, b.shape))
        except Unroll:  # which only matters if the script goes on to use it
            return Leftover(self.counters)
        if type(a) is type(b) and isinstance(a, tuple) and len(a) == len(b):
            return tuple(self._join(name, p, q) for p, q in zip(a, b, strict=True))
        if type(a) is type(b) and isinstance(a, (str, bool)) and a == b:
            return a
        return Leftover(self.counters)

    def _workplane(self, a, b):
        if a is None:
            if b.wires or b.path or b.picked or len(b.stack) != 1 \
                    or not isinstance(b.stack[0], Shape):
                self.fail()
            return self._framed(b._next()._hold(self._shape(None, b.stack[0])), None, b)
        if b.path is not a.path or b.picked:
            self.fail()
        fresh = b.wires[len(a.wires):]
        if len(b.wires) < len(a.wires) or any(p is not q for p, q in
                                              zip(a.wires, b.wires, strict=False)):
            self.fail()
        if fresh:
            if a.solid is not b.solid:
                self.fail()
            out = a._next()
            out.wires = [*a.wires, *(w.looped(self.turns) for w in fresh)]
            return self._framed(out, a, b)
        if not all(isinstance(s, Shape) for s in (*a.stack, *b.stack)) or not a.stack:
            self.fail()
        if len(a.stack) == len(b.stack) == 1:
            return self._framed(a._next()._hold(self._shape(a.stack[0], b.stack[0])), a, b)
        if len(b.stack) > len(a.stack) and all(p is q for p, q in
                                               zip(a.stack, b.stack, strict=False)):
            out = a._next()
            out.stack = [*a.stack, *(self._sometimes(self.repeated(s))
                                     for s in b.stack[len(a.stack):])]
            out.solid = out.stack[0]
            return self._framed(out, a, b)
        return self.fail()

    def _framed(self, out, a, b):
        here = None if a is None else a.frame
        same = here is b.frame or (here is not None and not isinstance(here, Leftover)
                                   and not isinstance(b.frame, Leftover)
                                   and here.ops == b.frame.ops)
        out.frame = b.frame if same else Leftover(self.counters)
        return out

    def repeated(self, shape):
        if self._marked(shape.loops):
            self.fail()
        for count, index in reversed(self.turns):
            shape = self.l.repeat(shape, count, index)
        return shape

    def _shape(self, a, b):
        own = self.l
        joined = self._peel(a, b)
        if a is None:
            return self._sometimes(joined)
        if joined is not a and self.may_be_empty():
            joined = own.c.node("select", {"when": self._some()},
                                {"if_true": joined, "if_false": a})
        return joined

    def _some(self) -> Expr:
        """That there is a first pass at all."""
        some, table = None, self.l.t.table
        for count, _ in self.turns:
            if (count.vals[self.outer] < 1).any():
                one = table.make(">=", count, table.num(1))
                some = one if some is None else table.make("&&", some, one)
        return some

    def _sometimes(self, shape):
        return self.l.c.maybe(shape, self._some()) if self.may_be_empty() else shape

    def _join_in_order(self, member: Shape, row: Shape) -> bool:
        """Keep short direct joins whose intermediate union changes the geometry."""
        if len(self.turns) != 1 or row.type not in ("pattern_linear", "pattern_polar"):
            return False
        if not (row.params["count"].vals[self.outer] <= _MAX_SEPARATE_TURNS).all():
            return False
        if row.type == "pattern_linear":
            # Copying a joined post and arc can invalidate both copies during
            # their union. Rebuild each at its own position as the script does.
            # Translating a finished assembly already shares the same shape.
            return member.type == "union" and any(
                _cut_torus(part) for part in member.inputs.values())

        # Fusing inclined spokes before joining the hub intersects their
        # overlapping roots and can change the hub's boundary on cleanup.
        first = row.inputs["shape"]
        while first.type == "rotate" and first.params["axis"] == "z":
            first = first.inputs["shape"]
        return first.type == "rotate"

    def _ordered_radial(self, operation: str, base: Shape, row: Shape) -> Shape | None:
        """Apply a short ring to the body without unrolling other calls to this loop."""
        z = None
        if row.type == "translate":
            if any(constant_value(row.params[k]) != 0 for k in "xy"):
                return None
            z = row.params["z"]
            row = row.inputs["shape"]
        if row.type != "pattern_polar" or len(self.turns) != 1:
            return None
        count = row.params["count"]
        limits = _positive_bounds(count)
        if count is not self.turns[0][0] or count.loops or not limits:
            return None
        if limits[1] > _MAX_SEPARATE_TURNS:
            return None
        values = count.vals[self.outer]
        if not values.size or (values.min(), values.max()) != limits:
            return None
        if not (values == np.floor(values)).all():
            return None

        c, t = self.l.c, self.l.t
        first = row.inputs["shape"]
        start = c.num(0)
        if first.type == "rotate" and first.params["axis"] == "z":
            start = Num(t, first.params["angle"])
            first = first.inputs["shape"]
        if not _overlapping_tool(c, operation, first):
            return None

        step = Num(t, row.params["angle"])
        low, high = map(int, limits)
        for at in range(high):
            tool = c.rotate(first, "z", step * at + start)
            if z is not None:
                tool = c.translate(tool, 0, 0, Num(t, z))
            made = c.node(operation, {}, {"a": base, "b": tool})
            if at >= low:
                # Like the pattern's int(count), even if a computed value
                # is fractional only at a setting absent from the samples.
                when = t.table.make(">=", count, t.table.num(at + 1))
                made = c.node("select", {"when": when}, {"if_true": made, "if_false": base})
            base = made
        return base

    def _peel(self, a, b, outer_op=None):
        own = self.l
        if b is a:
            return a
        if a is None:
            return self.repeated(b)
        if b.type in ("union", "cut"):
            if outer_op is not None and b.type != outer_op:
                # A cut on the next pass may remove material just added, or a
                # join may fill a previous cut. Follow the passes in order.
                if any((count.vals[self.outer] > _MAX_SEPARATE_TURNS).any()
                       for count, _ in self.turns):
                    raise Unsupported(f"mixed cuts and joins over {_MAX_SEPARATE_TURNS} passes")
                self.fail()
            for base, tool in (("a", "b"), ("b", "a")):
                if own.under(a, b.inputs[base]) and not own.under(a, b.inputs[tool]):
                    if b.type == "cut" and base == "b":
                        break
                    kept = self._peel(a, b.inputs[base], b.type)
                    member = b.inputs[tool]
                    added = self.repeated(member)
                    if (b.type == "union" and added is not member
                            and self._join_in_order(member, added)):
                        self.fail()
                    if base == "a" and kept is a and outer_op is None and added is not member:
                        ordered = self._ordered_radial(b.type, a, added)
                        if ordered is not None:
                            return ordered
                    return own.c.node(b.type, {}, {"a": kept, "b": added})
        if b.type == "select" and not b.params["when"].loops:
            return own.c.node("select", b.params, {
                k: self._peel(a, v, outer_op) for k, v in b.inputs.items()})
        return self.fail()


def _overlapping_tool(canvas: Canvas, operation: str, first: Shape) -> bool:
    if operation == "union":
        # Spokes from a vertical sketch meet at the axis before reaching
        # the rim. Fusing them there first changes the hub.
        if first.type != "extrude":
            return False
        profile = first.inputs["profile"]
        return (profile.type == "profile_circle" and profile.params["plane"] in ("XZ", "YZ")
                and all(constant_value(profile.params[k]) == 0 for k in "xy"))

    # Opposite passes of a centred transverse drill can revisit the same
    # trimmed edges. Require equal depths on the two sides of one sketch.
    if first.type != "rotate" or first.params["axis"] not in ("x", "y"):
        return False
    shape = first.inputs["shape"]
    if shape.type != "union":
        return False
    a, b = shape.inputs["a"], shape.inputs["b"]
    return (a.type == b.type == "extrude"
            and a.inputs["profile"] is b.inputs["profile"]
            and canvas.is_round(a)
            and (-Num(canvas.t, a.params["height"])).e is b.params["height"])


def _cut_torus(shape: Shape) -> bool:
    if shape.type != "cut":
        return False
    base = shape.inputs["a"]
    while base.type in ("rotate", "translate"):
        base = base.inputs["shape"]
    return base.type == "torus"


def _loops_of(value) -> frozenset:
    if isinstance(value, Num):
        return value.e.loops
    if isinstance(value, (list, tuple)):
        return frozenset().union(*map(_loops_of, value))
    for name in ("shape", "solid"):
        found = getattr(value, "__dict__", {}).get(name)
        if isinstance(found, Shape):
            return found.loops
    return frozenset()


# ── Rows, rings and repeats ───────────────────────────────────────────────────

def _matches(expr: Expr, form) -> bool:
    """Match an expression by its operators, constants and shared subexpressions."""
    if isinstance(form, Expr):
        return expr is form
    if not isinstance(form, tuple):
        return constant_value(expr) == form
    op, *args = form
    return (expr.op == op and len(expr.args) == len(args)
            and all(_matches(a, b) for a, b in zip(expr.args, args, strict=True)))


def _positive_bounds(term: Expr):
    """Positive limits written in the script, independent of the sampled settings."""
    if term.op == "num" and term.args[0] > 0:
        return term.args[0], term.args[0]
    if (term.op == "max" and len(term.args) == 2 and term.args[1].op == "min"
            and len(term.args[1].args) == 2):
        low = constant_value(term.args[0])
        high = constant_value(term.args[1].args[1])
        if low is not None and high is not None and 0 < low <= high:
            return low, high
    return None


def _last_position(count: Expr, index: Expr, keep: Expr, width: int):
    """For a row centered on zero, prove that only its endpoints can be omitted."""
    if count.loops or count.op != "+" or constant_value(count.args[1]) != 1:
        return None
    last = count.args[0]
    if last.op != "floor" or last.args[0].op != "/":
        return None
    span, pitch = last.args[0].args
    lengths, steps = _positive_bounds(span), _positive_bounds(pitch)
    if not lengths or not steps or keep.op != "<=" or keep.args[1].op != "-":
        return None
    margin = constant_value(keep.args[1].args[1])
    shortest, longest = lengths
    small, large = steps
    # The margin must survive subtraction at the largest span. Leave a
    # factor of two for rounding: position one always fits, and every
    # interior position clears both ends by at least one pitch.
    if (margin is None or not math.ulp(longest) < margin <= min(small, shortest - large) / 2
            or width * longest / small > MAX_PATTERN_COUNT):
        return None
    position = ("+", ("/", ("neg", span), 2), ("*", pitch, index))
    if _matches(keep, ("<=", ("abs", position), ("-", ("/", span, 2), margin))):
        return last
    return None


class Loops:
    def __init__(self, tracer: Tracer, canvas: Canvas, cadquery):
        self.t, self.c, self.cq = tracer, canvas, cadquery

    # ── running a loop ────────────────────────────────────────────────────────
    def index(self, site, count: Expr) -> Expr:
        """The counter of one loop: it takes every value it can among the samples."""
        name = f"#{site}.{count.uid}"
        while any(i.args[0] == name for i in self.t.live):
            name += "'"
        found = self.t.table.known.get(("var", ("=", name)))
        if found is None:
            rng = np.random.default_rng(zlib.crc32(name.encode()))
            most = np.maximum(count.vals, 1) - 1
            some = np.floor(rng.random(len(most)) * (most + 1))
            found = self.t.table.variable(name, np.choose(
                rng.integers(0, 4, len(most)), [np.zeros(len(most)), most, some, some]))
            self.t.sites[name] = site
        return found

    def counted(self, site, count):
        """(count, counter), or None when the steps are few and fixed, or must be apart."""
        count = expr_of(self.t, count)
        values = count.vals[self.t.mask]
        if site in self.t.unrolled or not len(values) or (
                values.max() == values.min() and values.max() <= 2):
            return None
        return count, self.index(site, count)

    def spread(self, site, count) -> list:
        """The counters 0, 1, 2 … as (value, the loops it stands in)."""
        found = self.counted(site, count)
        if found is None and isinstance(count, Num) and not count.e.loops \
                and site not in self.t.unjoined:
            values = count.e.vals[self.t.mask]
            if values.min() < values.max() <= _MAX_SEPARATE_TURNS:
                table = self.t.table
                return [(i, () if i < values.min() else (
                    (table.make(">", count.e, table.num(i)), site),))
                        for i in range(int(values.max()))]
        if found is None:
            steps = count.concrete() if isinstance(count, Num) else int(count)
            return [(i, ()) for i in range(steps)]
        return [(Num(self.t, found[1]), (found,))]

    def steps(self, site, items, running=()):
        """The passes a ``for`` makes over ``items``, whole ones wherever that is possible.

        ``running`` names its running totals; None means a list, whose length has to be known.
        """
        if isinstance(items, Range):
            found = self.counted(site, items.count())
            if found is not None:
                value = arithmetic(self.t, "+", items.start, arithmetic(
                    self.t, "*", Num(self.t, found[1]), items.step))
                yield from self._whole(site, (found,), value, running)
                return
            yield from self._apart(site, items) if running is not None else map(
                Step, items.plain())
            return
        if isinstance(items, Many):
            for value, turns in unfolded(items):
                if not turns:
                    yield Step(value)
                    continue
                loops = [turn for turn in turns if is_loop(turn)]
                if loops and (site in self.t.unrolled or len(loops) < len(turns)):
                    raise unrolled(turns)
                if loops:
                    yield from self._whole(site, turns, value, running)
                    continue
                test = self.all_of(turns)
                if self.t.certain(test.e) is False:
                    continue
                if self.t.certain(test.e) or site in self.t.unjoined:
                    if test:
                        yield Step(value)
                    continue
                yield self.perhaps(site, test, value)
            return
        for item in items:
            yield Step(item)

    def all_of(self, turns) -> Num:
        """That every one of the branches an item stands in was taken."""
        out = None
        for when, _ in turns:
            out = when if out is None else self.t.table.make("&&", out, when)
        return Num(self.t, out)

    def only(self, site, test, make):
        """One item of a filtered list, or none: a list of what there is."""
        test = test()
        if isinstance(test, Many):
            test = test.truth(self.t)
        if not isinstance(test, Num) or site in self.t.unjoined \
                or self.t.certain(test.e) is not None:
            return [make()] if test else []
        outer = self.t.mask
        self.t.mask = outer & (test.e.vals != 0)
        made = make()
        self.t.mask = self.t.mask | (outer & (test.e.vals == 0))
        return [When(test.e, site, made)]

    def numbered(self, items, start=0):
        """``enumerate``: an item's place is the number of items there are before it."""
        if not isinstance(items, Many):
            return enumerate(items, start)
        out, place = [], start
        for item in items.items:
            value, turns = next(unfolded([item]))
            if any(is_loop(turn) for turn in turns):
                items._unroll()
            out.append(folded((place, value), turns))
            place = place + Many([item]).length(self.t)
        return Many(out)

    def _apart(self, site, items: Range):
        """One pass after another. Those that only some settings reach are joined in."""
        count = expr_of(self.t, items.count())
        values = count.vals[self.t.mask]
        if count.loops or site in self.t.unjoined or not len(values) \
                or values.max() == values.min() or values.max() > _MAX_SEPARATE_TURNS:
            yield from map(Step, items.plain())
            return
        for at in range(int(values.max())):
            value = arithmetic(self.t, "+", items.start, arithmetic(self.t, "*", at, items.step))
            known = constant_value(expr_of(self.t, value))
            value = value if known is None else int(known)
            if at < values.min():
                yield Step(value)
            else:
                yield self.perhaps(site, Num(self.t, self.t.table.make(
                    ">", count, self.t.table.num(at))), value)

    def _whole(self, site, turns, value, running):
        step = WholeStep(self, site, turns, value, running)
        yield step
        if step.again:
            yield WholeStep(self, site, turns, value, running, step.grown)

    def plain(self, items):
        """A loop that can end early is counted out."""
        return items.plain() if isinstance(items, Range) else items

    def _spaced(self, values, turns):
        """Keep a row of identical solids with a clearance at each end as a repeat."""
        if len(turns) != 1 or not is_loop(turns[0]) or not all(
                isinstance(v, When) and v.condition is values[0].condition
                and type(v.value) is self.cq.Solid for v in values):
            return None
        (count, old), = turns
        keep = values[0].condition
        last = _last_position(count, old, keep, len(values))
        if last is None:
            return None
        position = keep.args[0].args[0]
        shapes = [v.value.shape for v in values]
        if not all(s.type == "translate" and s.inputs["shape"] is shapes[0].inputs["shape"]
                   and position in s.params.values()
                   and all(p is position or not p.loops for p in s.params.values())
                   for s in shapes):
            return None
        base = shapes[0].inputs["shape"]
        if base.loops:
            return None

        # Evaluate the source's exact comparison at the last position. Move
        # index zero to position one and interleave the centers in source order.
        table = self.t.table
        one = table.num(1)
        limit = table.make("if", self.c.swapped(keep, old, last), last, table.make("-", last, one))
        index = self.index(self.t.sites[old.args[0]], limit)
        start = table.make("+", index, one)
        centers = [tuple(Num(self.t, self.c.swapped(s.params[k], old, start))
                         for k in "xyz") for s in shapes]
        row, = self.collected(centers, ((limit, index),))
        placed = self.c.translate(base, *row.value)
        return [SpacedSolids(row.count, row.index, self.cq.Solid(placed))]

    def collected(self, values, turns):
        """Keep several points added by one pass in the order the script visits them.

        A loop that appends a crest and a root draws alternating vertices. Recording
        independent rows would put every crest before the first root. One counter
        can name both the pass (quotient) and the vertex within it (remainder).
        """
        width = len(values)
        if width and isinstance(values[0], When):
            spaced = self._spaced(values, turns)
            if spaced is not None:
                return spaced
        if width < 2 or len(turns) != 1 or not is_loop(turns[0]) or not all(
                type(v) in (tuple, list) and type(v) is type(values[0])
                and len(v) in (2, 3) and len(v) == len(values[0])
                and all(isinstance(x, _NUMBERS) for x in v) for v in values):
            return [folded(v, turns) for v in values]

        (count, old), = turns
        table = self.t.table
        passes = Num(self.t, count)
        if (count.vals < 0).any():
            passes = call(self.t, "max", passes, 0)
        total = self.c.e(passes * width)
        index = self.index(self.t.sites[old.args[0]], total)
        step = self.c.e(Num(self.t, index) // width)
        slot = table.make("%", index, table.num(width))
        point = None
        for i in reversed(range(width)):
            here = [self.c.swapped(self.c.e(v), old, step) for v in values[i]]
            if point is None:
                point = here
                continue
            test = table.make("==", slot, table.num(i))
            point = [a if a is b else table.make("if", test, a, b)
                     for a, b in zip(here, point, strict=True)]
        result = type(values[0])(Num(self.t, x) for x in point)
        return [Each(total, index, result)]

    def listed(self, site, items, make, nested):
        """A list comprehension. ``make`` gives a list of what each value adds."""
        out, many = [], False
        for step in self.steps(site, items, running=None):
            made = [x for part in make(step.value) for x in part]
            if nested:
                made = [folded(x, turns) for part, turns in unfolded(made)
                        for x in (part.items if isinstance(part, Many) else part)]
            step.leave()
            if step.whole:
                made = self.collected(made, step.turns)
            elif step.condition is not None:
                made = [When(step.condition, site, x) for x in made]
            many = many or any(isinstance(x, (Each, When)) for x in made)
            out += made
        return Many(out) if many else out

    def under(self, wanted: Shape, root: Shape) -> bool:
        stack, seen = [root], set()
        while stack:
            node = stack.pop()
            if node is wanted:
                return True
            if node.uid not in seen:
                seen.add(node.uid)
                stack.extend(node.inputs.values())
        return False

    # ── what a formula in `i` amounts to ──────────────────────────────────────
    def linear(self, expr: Expr, i: Expr):
        """(a, b) when the expression is ``a * i + b``."""
        t = self.t
        if not expr.loops & i.loops:
            return Num(t, t.table.num(0)), Num(t, expr)
        if expr is i:
            return Num(t, t.table.num(1)), Num(t, t.table.num(0))
        if expr.op == "neg":
            found = self.linear(expr.args[0], i)
            return found and tuple(negative(t, v) for v in found)
        if expr.op in ("+", "-"):
            a, b = (self.linear(arg, i) for arg in expr.args)
            return a and b and tuple(Num(t, expr_of(t, arithmetic(t, expr.op, p, q)))
                                     for p, q in zip(a, b, strict=True))
        if expr.op in ("*", "/"):
            left, right = expr.args
            if right.loops & i.loops:
                if expr.op == "/" or left.loops & i.loops:
                    return None
                left, right = right, left
            found = self.linear(left, i)
            return found and tuple(Num(t, expr_of(t, arithmetic(t, expr.op, v, Num(t, right))))
                                   for v in found)
        return None

    def split(self, expr: Expr, loops: frozenset):
        """(the part that reads one of ``loops``, the part that does not): they add up to it."""
        t = self.t
        zero = Num(t, t.table.num(0))
        if not expr.loops & loops:
            return zero, Num(t, expr)
        if expr.op in ("+", "-"):
            a, b = (self.split(arg, loops) for arg in expr.args)
            return tuple(Num(t, expr_of(t, arithmetic(t, expr.op, p, q)))
                         for p, q in zip(a, b, strict=True))
        return Num(t, expr), zero

    def degrees(self, expr: Expr) -> Num:
        """Radians as degrees, with 2 * pi / n written 360 / n."""
        t = self.t

        def scaled(e, k):
            value = constant_value(e)
            if value is not None:
                out = value * k
                return t.table.num(round(out) if abs(out - round(out)) < 1e-9 else out)
            if e.op == "neg":
                return negative(t, Num(t, scaled(e.args[0], k))).e
            if e.op in ("+", "-"):
                return expr_of(t, arithmetic(t, e.op, *(Num(t, scaled(a, k)) for a in e.args)))
            if e.op == "*":
                a, b = e.args
                if constant_value(b) is not None:
                    a, b = b, a
                known = constant_value(a)
                if known is None and any(_constant_in(b)) and not any(_constant_in(a)):
                    a, b = b, a
                return expr_of(t, arithmetic(t, "*", Num(t, scaled(a, k)), Num(t, b)))
            if e.op == "/":
                return expr_of(t, arithmetic(t, "/", Num(t, scaled(e.args[0], k)),
                                             Num(t, e.args[1])))
            return t.table.make("*", e, t.table.num(k))

        return Num(t, scaled(expr, 180 / math.pi))

    # ── placing ───────────────────────────────────────────────────────────────
    def place(self, shape: Shape, i: Expr):
        """``shape`` as (what stays the same, (axis, angle) or None, (x, y, z))."""
        c, t = self.c, self.t
        zero = (c.num(0),) * 3
        if not shape.loops & i.loops:
            return shape, None, zero

        def stop():
            raise Unroll(i.loops)

        def fixed(values):
            return not any(v.loops & i.loops for v in values)

        p = shape.params
        if shape.type in ("extrude", "extrude_taper") and \
                not any(v.loops for v in p.values() if isinstance(v, Expr)):
            drawn, at = self._drawn(shape.inputs["profile"], i, stop)
            return c.node(shape.type, p, {"profile": drawn}), None, at
        if shape.type == "translate":
            inner, spin, at = self.place(shape.inputs["shape"], i)
            return inner, spin, tuple(a + Num(t, p[k]) for a, k in zip(at, "xyz", strict=True))
        if shape.type == "rotate":
            inner, spin, at = self.place(shape.inputs["shape"], i)
            axis, angle = p["axis"], Num(t, p["angle"])
            moved = not all(c.is_zero(v) for v in at)
            at = self._turned(at, axis, angle) if moved else at
            if fixed([angle.e]) and spin is None:
                return c.rotate(inner, axis, angle), None, at
            if spin is None or spin[0] == axis:
                return inner, (axis, angle + (spin[1] if spin else 0)), at
            return stop()
        if shape.type in _CARRY:
            inner, spin, at = self.place(shape.inputs["shape"], i)
            sizes = [v for v in p.values() if isinstance(v, Expr)]
            if spin is not None or not fixed(sizes):
                stop()
            return c.node(shape.type, p, {"shape": inner}), None, at
        if shape.type in ("union", "group", "cut", "intersect", "select"):
            if shape.type == "select" and not fixed([p["when"]]):
                stop()
            names = list(shape.inputs)
            (a, spin_a, at_a), (b, spin_b, at_b) = (self.place(shape.inputs[k], i)
                                                    for k in names)
            if spin_a is None and spin_b is None:
                # Only what moves has to agree; the rest belongs to each shape.
                (go_a, a), (go_b, b) = self._settled(a, at_a, i), self._settled(b, at_b, i)
                at_a, at_b = go_a, go_b
            elif (spin_a is None) != (spin_b is None) or spin_a[0] != spin_b[0] \
                    or spin_a[1].e is not spin_b[1].e:
                stop()
            if any(x.e is not y.e for x, y in zip(at_a, at_b, strict=True)):
                stop()
            return c.node(shape.type, p, dict(zip(names, (a, b), strict=True))), spin_a, at_a
        if shape.type in ("pattern_linear", "pattern_polar", "repeat"):
            inner, spin, at = self.place(shape.inputs["shape"], i)
            sizes = [v for v in p.values() if isinstance(v, Expr)]
            level = c.is_zero(at[0]) and c.is_zero(at[1])
            turns = shape.type == "pattern_polar" or (
                shape.type == "repeat" and not c.is_zero(Num(t, p["angle"])))
            if not fixed(sizes) or spin is not None or (turns and not level):
                stop()
            return c.node(shape.type, p, {"shape": inner}), None, at
        return stop()

    def _drawn(self, profile, i, stop):
        """An outline drawn at a place that depends on ``i``, as one drawn once and moved."""
        params, plane = dict(profile.params), profile.params.get("plane")
        if "points" in params:
            spots = params["points"]
        elif "segments" in params:
            spots = [spot for segment in params["segments"] for spot in segment.values()]
        elif "x" in params:
            spots = [[params["x"], params["y"]]]
        else:
            stop()
        parts = [[self.split(v, i.loops) for v in spot] for spot in spots]
        (gx, _), (gy, _) = parts[0]
        if any(px[0].e is not gx.e or py[0].e is not gy.e for px, py in parts):
            stop()
        rest = iter([[px[1].e, py[1].e] for px, py in parts])
        if "points" in params:
            params["points"] = list(rest)
        elif "segments" in params:
            params["segments"] = [{k: next(rest) for k in s} for s in params["segments"]]
        else:
            params["x"], params["y"] = next(rest)
        drawn = self.c.node(profile.type, params, profile.inputs)
        if drawn.loops & i.loops:
            stop()
        drawn.hints = drawn.hints or list(profile.hints)
        zero = self.c.num(0)
        return drawn, {"XY": (gx, gy, zero), "XZ": (gx, zero, gy), "YZ": (zero, gx, gy)}[plane]

    def _settled(self, shape, at, i):
        parts = [self.split(v.e, i.loops) for v in at]
        return tuple(m for m, _ in parts), self.c.translate(shape, *(f for _, f in parts))

    def _turned(self, at, axis, angle):
        """A point carried round an axis."""
        turn = "xyz".index(axis)
        one, two = (turn + 1) % 3, (turn + 2) % 3
        plain = constant_value(angle.e)
        if plain is not None and plain % 90 == 0:
            cos, sin = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(plain // 90) % 4]
        else:
            around = angle * (math.pi / 180)
            cos, sin = call(self.t, "cos", around), call(self.t, "sin", around)
        out = list(at)
        out[one] = at[one] * cos - at[two] * sin
        out[two] = at[one] * sin + at[two] * cos
        return tuple(self.c.num(v) for v in out)

    def _on_a_ring(self, x: Expr, y: Expr, i: Expr):
        """(radius, angle in radians) when x and y are ``r cos a`` and ``r sin a``."""
        def factors(e, name):
            if e.op == name:
                return self.t.table.num(1), e.args[0]
            if e.op == "*":
                for a, b in (e.args, e.args[::-1]):
                    if b.op == name and not a.loops & i.loops:
                        return a, b.args[0]
            return None
        a, b = factors(x, "cos"), factors(y, "sin")
        if a and b and a[0] is b[0] and a[1] is b[1]:
            return Num(self.t, a[0]), a[1]
        return None

    def repeat(self, shape: Shape, count: Expr, i: Expr) -> Shape:  # noqa: C901
        """``shape`` once for every ``i``, joined."""
        c = self.c
        if (count.vals[self.t.mask] < 1).any():
            some = self.t.table.make(">=", count, self.t.table.num(1))
            outer, self.t.mask = self.t.mask, self.t.mask & (some.vals != 0)
            made = self.repeat(shape, count, i)
            self.t.mask = outer
            return c.maybe(made, some)
        if not shape.loops & i.loops:
            return shape
        if shape.type == "maybe" and not shape.params["when"].loops & i.loops:
            return c.maybe(self.repeat(shape.inputs["shape"], count, i), shape.params["when"])
        if shape.type in ("union", "group"):
            a, b = shape.inputs["a"], shape.inputs["b"]
            try:
                placed = self.place(shape, i)
            except Unroll:
                return c.node(shape.type, {}, {"a": self.repeat(a, count, i),
                                            "b": self.repeat(b, count, i)})
        else:
            placed = self.place(shape, i)
        inner, spin, at = placed
        moving, still = zip(*(self.split(v.e, i.loops) for v in at), strict=True)

        if c.is_zero(moving[2]):
            ring = self._on_a_ring(moving[0].e, moving[1].e, i)
            if ring:
                # r cos a, r sin a: the thing stands at r and goes round.
                radius, around = ring
                angle = self.degrees(around)
                own = self._rounded(inner, spin, angle, i)
                if own is not None:
                    first = c.translate(own, radius, 0, 0)
                    return c.translate(self._ring(first, "z", angle, count, i), *still)
        if spin is None:
            rows = [self.linear(v.e, i) for v in moving]
            if all(rows):
                first = c.translate(inner, *(s + b for s, (_, b) in zip(still, rows, strict=True)))
                steps = {f"d{k}": a.e for k, (a, _) in zip("xyz", rows, strict=True)}
                if inner.hints and not first.hints:
                    first.hints = list(inner.hints)
                return c.node("pattern_linear", {"count": count, **steps}, {"shape": first},
                              i.loops)
        if spin is not None and all(c.is_zero(v) for v in moving):
            return c.translate(self._ring(inner, *spin, count, i), *still)
        axis, angle = spin or ("z", c.num(0))
        placed = {k: v.e for k, v in zip("xyz", moving, strict=True)}
        return c.translate(c.node("repeat", {"count": count, **placed, "angle": angle.e,
                                             "axis": axis}, {"shape": inner}, i.loops), *still)

    def apart(self, shape: Shape, count: Expr, i: Expr) -> Shape:
        """``shape`` once for every ``i``, each a body of its own."""
        made = self.repeat(shape, count, i)
        return self._unjoined(made, i) if shape.loops & i.loops else made

    def _unjoined(self, shape: Shape, i: Expr) -> Shape:
        p, inner = shape.params, dict(shape.inputs)
        if shape.type in ("translate", "rotate", "maybe"):
            return self.c.node(shape.type, p, {"shape": self._unjoined(inner["shape"], i)},
                               shape.turns)
        if shape.type == "group":
            return self.c.node("group", {}, {k: self._unjoined(v, i) for k, v in inner.items()})
        if shape.type == "union":  # its two halves went their own ways
            raise Unroll(i.loops)
        if i.loops != shape.turns:
            return shape
        still, turn = self.c.e(0), Num(self.t, i)
        if shape.type == "repeat":
            placed = p
        elif shape.type == "pattern_linear":
            placed = {**{k: (turn * Num(self.t, p[f"d{k}"])).e for k in "xyz"}, "angle": still,
                      "axis": "z"}
        elif shape.type == "pattern_polar":
            placed = {**dict.fromkeys("xyz", still),
                      "angle": (turn * Num(self.t, p["angle"])).e, "axis": "z"}
        else:
            return shape
        return self.c.node("repeat", {**placed, "count": p["count"], "joined": False}, inner,
                           shape.turns)

    def _rounded(self, inner, spin, angle, i):
        """The thing as it stands before it goes round, or None when it does not go round."""
        c = self.c
        if spin is None:
            return inner if c.is_round(inner) else None
        if spin[0] != "z":
            return None
        ahead = self.linear(arithmetic(self.t, "-", spin[1], angle).e, i)
        if ahead is None:
            return None
        grows, own = ahead
        return c.rotate(inner, "z", own) if np.abs(grows.e.vals).max() < 1e-9 else None

    def _ring(self, first, axis, angle, count, i):
        c = self.c
        turn = self.linear(angle.e, i)
        if turn is None:
            return c.node("repeat", {"count": count, "x": c.e(0), "y": c.e(0), "z": c.e(0),
                                     "angle": angle.e, "axis": axis}, {"shape": first}, i.loops)
        step, start = turn
        first = c.rotate(first, axis, start)
        if axis == "z":
            return c.node("pattern_polar", {"count": count, "angle": step.e},
                          {"shape": first}, i.loops)
        return c.node("repeat", {"count": count, "x": c.e(0), "y": c.e(0), "z": c.e(0),
                                 "angle": (Num(self.t, i) * step).e, "axis": axis},
                      {"shape": first}, i.loops)


def _constant_in(expr):
    yield expr.op == "num"
    if expr.op in ("*", "/"):
        yield from _constant_in(expr.args[0])


__all__ = ["Each", "Leftover", "Loops", "Many", "Range", "When", "copied", "either_list",
           "is_loop", "unfolded", "unrolled"]
