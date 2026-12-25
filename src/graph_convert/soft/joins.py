"""One value out of two: what a script leaves behind when a setting decides between them."""

from __future__ import annotations

from difflib import SequenceMatcher

import numpy as np

from ..symbolic import Expr, Num, Unsupported
from ..trace import Choice, _not
from .recorder import Restart, measured_in, now
from .rows import Book, Holder, Many, Only, Rounded, Shelf, Whole
from .standin import (
    Bow,
    CutSpec,
    Edge,
    Grainline,
    Internal,
    Notch,
    PatternSet,
    Piece,
    Recorded,
    SeamCheck,
    Segment,
    Vec2,
)
from .text import Shown, Text, Which, is_condition, is_text, key_of, text

#: How many samples a side needs before "the same at all of them" counts as the same.
ENOUGH = 8
ABSENT = object()


class EitherEdge(Edge):
    """An edge drawn in one of two ways that have nothing in common but the name."""

    __slots__ = ("when", "yes", "no")

    def __init__(self, when: Expr, yes: Edge, no: Edge):
        Recorded.__init__(self)
        self.name, self.when, self.yes, self.no = yes.name, when, yes, no
        self.flat = None

    @property
    def segments(self):
        raise Unsupported("the segments of an edge that has two shapes")

    def parts(self):
        return self.name, self.when, self.yes, self.no

    def _both(self, read):
        return choose([(Num(now().t, self.when), lambda: read(self.yes)),
                       (None, lambda: read(self.no))], run=True)

    @property
    def start(self):
        return self._both(lambda e: e.start)

    @property
    def end(self):
        return self._both(lambda e: e.end)

    def length(self, tol=0.2):
        return self._both(lambda e: e.length(tol))

    def point_at_fraction(self, t, tol=0.2):
        return self._both(lambda e: e.point_at_fraction(t, tol))

    def reversed(self):
        return EitherEdge(self.when, self.yes.reversed(), self.no.reversed())

    def flatten(self, tol=0.2):
        raise Unsupported("the points of an edge that has two shapes")


class EitherPiece(Recorded):
    """A piece with one outline or another. Only at the end: nothing reads it any more."""

    __slots__ = ("name", "when", "yes", "no")

    def __init__(self, when, yes, no):
        super().__init__()
        self.name, self.when, self.yes, self.no = yes.name, when, yes, no

    def parts(self):
        return self.name, self.when, self.yes, self.no


def _look(item) -> tuple:
    """What an entry of a list must share with another to be taken for the same entry."""
    if isinstance(item, Only):
        return _look(item.value)
    if isinstance(item, Many):
        return ("many", item.counter, item.count.uid, _look(item.value))
    if isinstance(item, (Piece, EitherPiece)):
        return "piece", item.name
    if isinstance(item, Edge):
        return "edge", _name(item.name)
    if isinstance(item, Internal):
        return "internal", _name(item.label), _name(item.kind), len(item.points.raw)
    if isinstance(item, Notch):
        return "notch", _name(item.edge), _name(item.label)
    if isinstance(item, SeamCheck):
        return "seam", _look(item.side_a), _look(item.side_b)
    if isinstance(item, Shelf):
        return "list", *(_look(i) for i in item.raw)
    if isinstance(item, Book):
        return "book", _name(item.raw.get("item", "")), *item.raw
    if isinstance(item, tuple):
        return "tuple", *(_look(i) for i in item)
    if is_text(item):
        return "text", _name(item)
    if isinstance(item, (Num, int, float)):
        return ("number",)
    return (type(item).__name__,)


def _name(value) -> str:
    return value.skeleton() if isinstance(value, Text) else \
        "\0" if isinstance(value, Choice) else str(value)


def _optional(item) -> bool:
    """Whether a list may hold this for some settings only."""
    item = item.value if isinstance(item, Only) else item
    item = item.value if isinstance(item, Many) else item
    return not isinstance(item, (Vec2, Segment, Edge))


class OneOf:
    """A fact that is one thing or another. Only at the end: nothing reads it any more."""

    __slots__ = ("when", "yes", "no")

    def __init__(self, when, yes, no):
        self.when, self.yes, self.no = when, yes, no

    def parts(self):
        return self.when, self.yes, self.no


class Join:
    def __init__(self, when: Expr, yes_mask, no_mask, final=False):
        self.r, self.t = now(), now().t
        self.when, self.ym, self.nm, self.final = when, yes_mask, no_mask, final
        self.memo: dict = {}

    # ── numbers and text ──────────────────────────────────────────────────────
    def expr(self, a: Expr, b: Expr) -> Expr:
        if a is b:
            return a
        # What only one side measures may be impossible to draw on the other.
        ours, theirs = {*measured_in(a)}, {*measured_in(b)}
        if ours <= theirs and self.nm.sum() >= ENOUGH \
                and np.array_equal(a.vals[self.nm], b.vals[self.nm]):
            return a
        if theirs <= ours and self.ym.sum() >= ENOUGH \
                and np.array_equal(a.vals[self.ym], b.vals[self.ym]):
            return b
        if a.op == "num" and b.op == "num" and {a.args[0], b.args[0]} == {0.0, 1.0}:
            flag = Num(self.t, self.when)
            return (flag if a.args[0] else _not(self.t, flag)).e
        return self.t.table.make("if", self.when, a, b)

    def number(self, a, b):
        if type(a) is type(b) is Rounded and a.digits == b.digits:
            from .rows import rounded

            return rounded(Num(self.t, self.expr(a.source, b.source)), a.digits)
        if not isinstance(a, Num) and not isinstance(b, Num) and a == b \
                and type(a) is type(b):
            return a
        truth = self._truth(a, b)
        if truth is not None:
            return truth
        kind = Whole if all(isinstance(v, (Whole, int)) and not isinstance(v, bool)
                            for v in (a, b)) else Num
        return kind(self.t, self.expr(self.r.e(a), self.r.e(b)))

    def _truth(self, a, b):
        """Yes, no, or a question on either side: the question they come down to."""
        sides = [v if isinstance(v, bool) else v.e if type(v) is Num and is_condition(
            v.e, self.r.flags) else None for v in (a, b)]
        if None in sides or all(isinstance(v, Expr) for v in sides):
            return None
        here = Num(self.t, self.when)
        if isinstance(sides[0], bool) and isinstance(sides[1], bool):
            return here if sides[0] else _not(self.t, here)
        at = 0 if isinstance(sides[0], bool) else 1
        fixed, other = sides[at], sides[1 - at]
        # True on this side: here or the other. False on this side: not here, and the other.
        if fixed == bool(at):
            here = _not(self.t, here)
        return Num(self.t, self.t.table.make("||" if fixed else "&&", here.e, other))

    def both(self, a: Expr, side: bool) -> Expr:
        """``a`` holds, on this side."""
        here = Num(self.t, self.when) if side else _not(self.t, Num(self.t, self.when))
        if a is None or a.op == "num" and a.args[0]:
            return here.e
        return self.t.table.make("&&", here.e, a)

    # ── anything ──────────────────────────────────────────────────────────────
    def __call__(self, a, b):
        if a is b:
            return a
        key = (id(a), id(b))
        if key not in self.memo:
            self.memo[key] = (self._join(a, b), a, b)
        return self.memo[key][0]

    def _join(self, a, b):
        if a is ABSENT or b is ABSENT:
            there, side = (b, False) if a is ABSENT else (a, True)
            if isinstance(there, Only):
                return Only(self.both(there.when, side), there.value)
            return Only(self.both(None, side), there)
        if isinstance(a, Only) or isinstance(b, Only):
            one = self.t.table.num(1)
            (wa, va), (wb, vb) = ((v.when, v.value) if isinstance(v, Only) else (one, v)
                                  for v in (a, b))
            when, value = self.expr(wa, wb), self(va, vb)
            return value if when is one else Only(when, value)
        numbers = (Num, int, float)
        if isinstance(a, numbers) and isinstance(b, numbers):
            return self.number(a, b)
        if is_text(a) and is_text(b):
            if key_of(a) == key_of(b):
                return a
            return self._text(a, b)
        if (a is None and is_text(b)) or (b is None and is_text(a)):
            return Text(self.t, [Which(self.when, a, b)])
        if isinstance(a, Many) and isinstance(b, Many) and a.counter == b.counter \
                and a.count is b.count:
            return Many(a.counter, a.count, self(a.value, b.value))
        if isinstance(a, Shelf) and isinstance(b, Shelf):
            return Shelf(self.items(a.raw, b.raw))
        if isinstance(a, Book) and isinstance(b, Book):
            return Book(self.entries(a.raw, b.raw))
        if isinstance(a, Edge) and isinstance(b, Edge):
            return self._edge(a, b)
        if self.final and isinstance(a, (Piece, EitherPiece)) and \
                isinstance(b, (Piece, EitherPiece)) and a.name == b.name:
            try:
                return self._recorded(a, b)
            except LookupError:
                return EitherPiece(self.when, a, b)
        said = (Num, int, float, str, Text, Choice, type(None), OneOf)
        if self.final and isinstance(a, said) and isinstance(b, said):
            return a if a is None and b is None else OneOf(self.when, a, b)
        if type(a) is not type(b):
            raise LookupError(f"{type(a).__name__} or {type(b).__name__}")
        if isinstance(a, tuple):
            if len(a) != len(b):
                raise LookupError("tuples of two lengths")
            return tuple(self(x, y) for x, y in zip(a, b, strict=True))
        if isinstance(a, Recorded):
            return self._recorded(a, b)
        if a == b:
            return a
        raise LookupError(type(a).__name__)

    def _text(self, a, b):
        bits = [v.bits if isinstance(v, Text) else [v] for v in (a, b)]
        if len(bits[0]) == len(bits[1]) > 1 and all(
                isinstance(x, Shown) and isinstance(y, Shown) and x.how == y.how or x == y
                for x, y in zip(*bits, strict=True) if isinstance(x, (str, Shown))
                or isinstance(y, (str, Shown))):
            out = []
            for x, y in zip(*bits, strict=True):
                if isinstance(x, Shown) and isinstance(y, Shown):
                    out.append(Shown(self.expr(x.e, y.e), x.how))
                elif isinstance(x, str):
                    out.append(x)
                else:
                    out.append(x if x.key() == y.key() else Which(self.when, Text(self.t, [x]),
                                                                  Text(self.t, [y])))
            return text(self.t, out)
        return Text(self.t, [Which(self.when, a, b)])

    def _edge(self, a, b):
        if key_of(a.name) != key_of(b.name):
            raise LookupError("two edges")
        if type(a) is type(b) is Edge and a.flat == b.flat \
                and len(a.segments.raw) == len(b.segments.raw):
            try:
                return Edge(a.name, self(a.segments, b.segments), a.flat)
            except LookupError:
                pass
        return EitherEdge(self.when, a, b)

    def _recorded(self, a, b):
        if type(a) is not type(b):
            raise LookupError("two kinds of thing")
        if isinstance(a, EitherPiece):
            raise LookupError("two pieces")
        if isinstance(a, Bow):
            out = Bow(self(a.p0, b.p0), self(a.p1, b.p1), self.number(a.bulge, b.bulge),
                      self.number(a.side, b.side))
        elif isinstance(a, Segment):
            out = type(a)(*(self(p, q) for p, q in zip(a.points, b.points, strict=True)))
        elif isinstance(a, (Vec2, Notch, Grainline, CutSpec)):
            out = type(a)(*(self(p, q) for p, q in zip(a.parts(), b.parts(), strict=True)))
        elif isinstance(a, Internal):
            if len(a.points.raw) != len(b.points.raw):
                raise LookupError("lines of two lengths")
            out = Internal(self(a.label, b.label), self(a.points, b.points), self(a.kind, b.kind))
        elif isinstance(a, SeamCheck):
            out = SeamCheck(*(self(p, q) for p, q in zip(a.parts(), b.parts(), strict=True)))
        elif isinstance(a, Piece):
            out = object.__new__(Piece)
            object.__setattr__(out, "sealed", False)
            out.serial = self.r.tick()
            for name, value in self.fields(a.state(), b.state()).items():
                object.__setattr__(out, name, value)
        elif isinstance(a, PatternSet):
            out = PatternSet(self(a.name, b.name))
            out.restore(self.fields(a.state(), b.state()))
        else:
            raise LookupError(type(a).__name__)
        out.names = [*a.names, *(n for n in b.names if n not in a.names)]
        return out

    # ── lists, dictionaries, and things changed in place ──────────────────────
    def fields(self, a: dict, b: dict) -> dict:
        out = {}
        for name in a:
            if name == "edges":
                if [_look(e) for e in a[name].raw] != [_look(e) for e in b[name].raw]:
                    raise LookupError("two outlines")
            if name == "refusals":
                out[name] = self.refusals(a[name], b[name])
            elif name == "grainline" and (a[name] is None) != (b[name] is None):
                out[name] = self(*(ABSENT if v[name] is None else v[name] for v in (a, b)))
            elif name == "extra":
                out[name] = self.entries(a[name], b[name])
            else:
                out[name] = self(a[name], b[name])
        return out

    def refusals(self, a, b):
        shared = {(e.uid, key_of(s)) for e, s in a} & {(e.uid, key_of(s)) for e, s in b}
        return [*((e if (e.uid, key_of(s)) in shared else self.both(e, True), s) for e, s in a),
                *((self.both(e, False), s) for e, s in b if (e.uid, key_of(s)) not in shared)]

    def state(self, a, b):
        if isinstance(a, list):
            return self.items(a, b)
        return self.entries(a, b) if "edges" not in a and "bom" not in a else self.fields(a, b)

    def entries(self, a: dict, b: dict) -> dict:
        return {k: self(a.get(k, ABSENT), b.get(k, ABSENT)) for k in {**a, **b}}

    def items(self, a: list, b: list) -> list:
        looks = [[_look(i) for i in side] for side in (a, b)]
        if looks[0] == looks[1]:
            return [self(x, y) for x, y in zip(a, b, strict=True)]
        out = []
        for tag, i1, i2, j1, j2 in SequenceMatcher(None, *looks, autojunk=False).get_opcodes():
            if tag == "equal":
                out += [self(x, y) for x, y in zip(a[i1:i2], b[j1:j2], strict=True)]
                continue
            odd = [*a[i1:i2], *b[j1:j2]]
            if not all(_optional(i) for i in odd):
                raise LookupError("outlines with another number of points")
            if any(isinstance(i, Many) for i in odd):
                odd = [i for i in odd if isinstance(i, Many)]
            out += [self._one_side(x, True) for x in a[i1:i2]]
            out += [self._one_side(y, False) for y in b[j1:j2]]
        return out

    def _one_side(self, item, side):
        if isinstance(item, Many):
            inner = item.value
            when = self.both(inner.when if isinstance(inner, Only) else None, side)
            return Many(item.counter, item.count,
                        Only(when, inner.value if isinstance(inner, Only) else inner))
        return self(item, ABSENT) if side else self(ABSENT, item)


def choose(ways, run=False):
    """The value of the first condition that holds; the last is what is left."""
    r = now()
    outer, values, masks = r.t.mask, [], []
    left = outer.copy()
    for when, value in ways:
        here = left if when is None else left & (when.e.vals != 0) if isinstance(when, Num) \
            else left & bool(when)
        if run:
            r.t.mask = here
            value = value() if here.any() else None
        values.append(value)
        masks.append(here)
        left = left & ~here
    r.t.mask = outer
    live = [(w, v, m) for (w, _), v, m in zip(ways, values, masks, strict=True) if m.any()]
    if not live:
        raise Unsupported("a choice nothing leads to")
    _, out, rest = live[-1]
    for when, value, mask in reversed(live[:-1]):
        try:
            out = Join(when.e, mask, rest)(value, out)
        except LookupError:
            for w, v, _ in live[:-1]:
                if w:
                    return v
            return live[-1][1]
        rest = rest | mask
    return out


# ── A branch run both ways ────────────────────────────────────────────────────

class Fork:
    both = go = True

    def __init__(self, site, test: Num):
        from .recorder import Frame

        self.Frame = Frame
        self.r, self.t, self.site, self.when = now(), now().t, site, test.e
        self.outer, self.opened = self.t.mask, self.r.tick()
        self.kept = {"before": {}, "yes": {}, "no": {}, "now": {}}
        self.masks, self.changed = {}, {}

    def sides(self):
        """Both sides in turn, each starting from what there was before."""
        for side in ("yes", "no"):
            self.enter(side)
            yield side
            self.leave()
            self.kept["now"] = self.kept["before"]

    def enter(self, side):
        self.side = side
        self.t.mask = self.outer & ((self.when.vals != 0) == (side == "yes"))
        self.r.sides.append(self.Frame(self.site, self.r.tick()))
        here = Num(self.t, self.when)
        self.r.conditions.append((here if side == "yes" else _not(self.t, here)).e)

    def leave(self):
        self.masks[self.side] = self.t.mask
        self.t.mask = self.outer
        self.r.conditions.pop()
        journal = self.r.sides.pop().journal
        self.changed[self.side] = {k: (h, h.state()) for k, (h, _) in journal.items()}
        for holder, state in journal.values():
            holder.restore(state)
        if self.side == "no":
            self.t.mask = self.masks["yes"] | self.masks["no"]
            self._join()

    def keep(self, slot, name, value):
        self.kept[slot][name] = value

    def has(self, slot, name):
        return name in self.kept[slot]

    def get(self, slot, name):
        return self.kept[slot][name]

    def _one(self, join, yes, no):
        out = join(yes, no)
        if isinstance(out, Holder) and yes is not no \
                and max(yes.serial, no.serial) < self.opened:
            # One of two lists the script goes on using: changing it here would not show there.
            out.fork = self.site
        return out

    def _join(self):
        join = Join(self.when, self.masks["yes"], self.masks["no"])
        yes, no = self.changed["yes"], self.changed["no"]
        try:
            for key in {**yes, **no}:
                holder = (yes.get(key) or no.get(key))[0]
                state = join.state(*(side[key][1] if key in side else holder.state()
                                     for side in (yes, no)))
                self.r.changing(holder)
                holder.restore(state)
            yes, no = self.kept["yes"], self.kept["no"]
            joined = self.kept["joined"] = {
                name: self._one(join, yes[name], no[name]) if name in yes and name in no
                else (yes if name in yes else no)[name] for name in {**yes, **no}}
        except LookupError:
            self.t.unjoined.add(self.site)
            raise Restart from None
        for name, value in joined.items():
            if isinstance(value, Num) and value.e.hint is None and value.e.op == "if":
                value.e.hint = name.strip("_")


class NoFork:
    """A branch that is no branch: one side, with nothing to put back."""

    both = False

    def __init__(self, truth):
        self.go, self.result = truth, None

    def sides(self):
        yield "yes" if self.go else "no"

    def keep(self, _slot, name, value):
        if name == "return":
            self.result = value

    def get(self, *_):
        return self.result

    def has(self, *_):
        return False

    def enter(self, side):
        pass

    def leave(self):
        pass


__all__ = ["ABSENT", "EitherEdge", "EitherPiece", "Fork", "Join", "NoFork", "OneOf", "choose"]

