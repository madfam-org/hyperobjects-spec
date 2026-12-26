"""Lists whose items stand for many, or are only there sometimes: reading one item, the
rest, the smallest, the sum. Each comes back as a formula, or asks for the loop to be
followed step by step (``Unroll``).
"""

from __future__ import annotations

from .loops import Each, Loops, Many, When, folded, is_loop, unfolded, unrolled
from .shapes import Shape
from .symbolic import (
    COMPARISONS,
    FUNCTIONS,
    Expr,
    Num,
    Unroll,
    arithmetic,
    call,
    constant_value,
    expr_of,
    negative,
)

_NUMBERS = (Num, int, float)


class Lists:
    def __init__(self, loops: Loops, blend):
        #: ``blend(condition, a, b)`` is one value for both sides of a branch.
        self.l, self.t, self.c, self.blend = loops, loops.t, loops.c, blend

    # ── one item, and the rest ────────────────────────────────────────────────
    def item(self, many: Many, at):
        if isinstance(at, slice):
            return self._slice(many, at)
        if not isinstance(at, int):
            return many._unroll()
        items = list(unfolded(many))
        if at < 0:
            for _ in range(-1 - at):
                items = self._without_first(items[::-1], last=True)[::-1]
            return self._first(many, items[::-1], last=True)
        for _ in range(at):
            items = self._without_first(items)
        return self._first(many, items)

    def _slice(self, many, at):
        start, stop = at.start or 0, at.stop
        if isinstance(stop, Num) and start == 0 and at.step is None:
            return self._up_to(many, stop)
        if at.step not in (None, 1) or not isinstance(start, int) or start < 0 \
                or not (stop is None or (isinstance(stop, int) and stop < 0)):
            return many._unroll()
        items = list(unfolded(many))
        for _ in range(start):
            items = self._without_first(items)
        for _ in range(-(stop or 0)):
            items = self._without_first(items[::-1], last=True)[::-1]
        return Many([folded(v, turns) for v, turns in items])

    def _up_to(self, many, stop: Num):
        """``items[:n]``: what has fewer than n items before it."""
        if (stop.e.vals[self.t.mask] < 0).any():
            return many._unroll()
        out, place = [], 0
        for item in many.items:
            value, turns = next(unfolded([item]))
            if any(is_loop(turn) for turn in turns):
                if len(turns) > 1 or len(many.items) > 1:
                    return many._unroll()
                (count, i), = turns
                fewer = call(self.t, "min", Num(self.t, count), stop).e
                index = self.l.index(self.t.sites[i.args[0]], fewer)
                return Many([Each(fewer, index, self.moved(value, i, index))])
            early = Num(self.t, expr_of(self.t, place)) < stop
            known = self.t.certain(early.e)
            if known is None:
                out.append(When(early.e, "up to", item))
            elif known:
                out.append(item)
            place = arithmetic(self.t, "+", place, Many([item]).length(self.t))
        return Many(out)

    def _some(self, turns) -> Expr | None:
        """The condition an item is there under; None where it always is."""
        table, out = self.t.table, None
        for at, sure in turns:
            when = table.make(">=", at, table.num(1)) if isinstance(sure, Expr) else at
            if when.loops:
                raise unrolled(turns)
            if not self.t.certain(when):
                out = when if out is None else table.make("&&", out, when)
        return out

    def _implies(self, a: Expr, b: Expr) -> bool:
        return bool(((a.vals == 0) | (b.vals != 0))[self.t.mask].all())

    def _without_first(self, items, last=False):
        out, before, gone = [], None, False
        for value, turns in items:
            if gone:
                out.append((value, turns))
                continue
            some = self._some(turns)
            loops = [turn for turn in turns if is_loop(turn)]
            if loops and (len(turns) > 1 or before is not None):
                raise unrolled(turns)
            if loops:
                (count, i), one = turns[0], self.t.table.num(1)
                fewer = arithmetic(self.t, "-", Num(self.t, count), 1).e
                index = self.l.index(self.t.sites[i.args[0]], fewer)
                moved = value if last else self.moved(
                    value, i, arithmetic(self.t, "+", Num(self.t, index), Num(self.t, one)).e)
                moved = self.moved(value, i, index) if last else moved
                out.append((moved, ((fewer, index),)))
            elif before is not None:
                if some is not None and self._implies(some, before):
                    out.append((value, turns))
                else:
                    out.append((value, ((before, "rest"), *turns)))
            gone = some is None
            before = some if before is None or some is None else (
                before if self._implies(some, before)
                else self.t.table.make("||", before, some))
        return out

    def _first(self, many, items, last=False):
        found, before = [], None
        for value, turns in items:
            some = self._some(turns)
            if some is not None and before is not None and self._implies(some, before):
                continue
            for count, i in (turn for turn in reversed(turns) if is_loop(turn)):
                value = self.moved(value, i, arithmetic(self.t, "-", Num(self.t, count), 1).e
                                   if last else self.t.table.num(0))
            found.append((some, value))
            if some is None:
                break
            before = some if before is None else self.t.table.make("||", before, some)
        if not found:
            raise IndexError("list index out of range")
        some, out = found[-1]
        if some is not None:
            out = self._there(out, some if len(found) == 1 else before)
        for some, value in reversed(found[:-1]):
            try:
                out = self.blend(Num(self.t, some), value, out)
            except LookupError:
                many._unroll()
        return out

    def _there(self, value, when):
        """A shape that is only there sometimes. A number has no way to be absent."""
        shape = getattr(value, "shape", None) if type(value).__name__ != "Workplane" else (
            value.stack[0] if len(value.stack) == 1 and not value.wires else None)
        if not isinstance(shape, Shape):
            return value
        shape = self.c.maybe(shape, when)
        return value._next()._hold(shape) if hasattr(value, "stack") else type(value)(shape)

    # ── a formula at another count ────────────────────────────────────────────
    def moved(self, value, i: Expr, by: Expr):
        """``value`` with the counter ``i`` replaced."""
        if isinstance(value, Num):
            return Num(self.t, self._put(value.e, i, by))
        if isinstance(value, (tuple, list)):
            return type(value)(self.moved(v, i, by) for v in value)
        if isinstance(value, (Each, When, Many)):
            raise Unroll(i.loops)
        if isinstance(value, Shape):
            return self._shape(value, i, by, {})
        if hasattr(value, "stack"):
            if value.wires or value.path or value.picked or any(
                    not isinstance(s, Shape) for s in value.stack):
                raise Unroll(i.loops)
            out = value._next()
            out.stack = [self._shape(s, i, by, {}) for s in value.stack]
            out.solid = out.stack[0] if out.stack else None
            return out
        if hasattr(value, "shape") and isinstance(value.shape, Shape):
            return type(value)(self._shape(value.shape, i, by, {}))
        if isinstance(value, (int, float, str, bool, type(None))):
            return value
        raise Unroll(i.loops)

    def _put(self, e: Expr, i: Expr, by: Expr) -> Expr:
        t = self.t
        if e is i:
            return by
        if not e.loops & i.loops:
            return e
        args = [self._put(a, i, by) for a in e.args]
        if all(constant_value(a) is not None for a in args):
            made = t.table.make(e.op, *args)
            return t.table.num(made.vals[0])
        if e.op == "if" and constant_value(args[0]) is not None:
            return args[1] if constant_value(args[0]) else args[2]
        if e.op == "neg":
            return negative(t, Num(t, args[0])).e
        if e.op in FUNCTIONS:
            return expr_of(t, call(t, e.op, *(Num(t, a) for a in args)))
        if e.op in COMPARISONS or e.op == "if":
            return t.table.make(e.op, *args)
        return expr_of(t, arithmetic(t, e.op, *(Num(t, a) for a in args)))

    def _shape(self, shape: Shape, i, by, done) -> Shape:
        if not shape.loops & i.loops:
            return shape
        if shape.uid not in done:
            def put(value):
                if isinstance(value, Expr):
                    return self._put(value, i, by)
                if isinstance(value, dict):
                    return {k: put(v) for k, v in value.items()}
                return [put(v) for v in value] if isinstance(value, list) else value

            made = self.c.node(shape.type, put(shape.params), {
                k: self._shape(v, i, by, done) for k, v in shape.inputs.items()}, shape.turns)
            made.hints = made.hints or list(shape.hints)
            done[shape.uid] = made
        return done[shape.uid]

    # ── all of them at once ───────────────────────────────────────────────────
    def extreme(self, name: str, many: Many):
        """The smallest or the largest. A row's lies at one of its ends."""
        t, table = self.t, self.t.table
        out = have = None
        for value, turns in unfolded(many):
            if not isinstance(value, _NUMBERS):
                many._unroll()
            some = self._some(turns)
            for count, i in (turn for turn in reversed(turns) if is_loop(turn)):
                if self.l.linear(expr_of(t, value), i) is None:
                    raise Unroll(i.loops)
                far = self.moved(Num(t, expr_of(t, value)), i,
                                 arithmetic(t, "-", Num(t, count), 1).e)
                value = call(t, name, self.moved(Num(t, expr_of(t, value)), i, table.num(0)), far)
            value = Num(t, expr_of(t, value))
            if out is None:
                out, have = value, some
                continue
            both = call(t, name, out, value)
            if some is not None:
                both = Num(t, table.make("if", some, both.e, out.e))
            if have is not None:
                apart = some is not None and not (
                    (have.vals != 0) & (some.vals != 0))[t.mask].any()
                both = Num(t, table.make("if", have, out.e if apart else both.e, value.e))
            out = both
            have = None if have is None or some is None else table.make("||", have, some)
            if have is not None and t.certain(have):
                have = None
        if out is None:
            raise ValueError(f"{name}() of an empty list")
        return out

    def total(self, items, start=0):
        """``sum``. A row of a + b i adds up to a n + b n (n - 1) / 2."""
        t = self.t
        for value, turns in unfolded(items):
            for at, sure in reversed(turns):
                if isinstance(sure, Expr):
                    found = self.l.linear(expr_of(t, value), sure)
                    if found is None:
                        raise Unroll(sure.loops)
                    grows, base = found
                    n = call(t, "max", Num(t, at), 0)
                    value = base * n + grows * n * (n - 1) / 2
                else:
                    value = Num(t, t.table.make("if", at, expr_of(t, value), t.table.num(0)))
            start = start + value
        return start


__all__ = ["Lists"]
