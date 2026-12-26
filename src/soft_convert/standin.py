"""A stand-in for the ``fc`` drafting kernel that writes down what a script draws.

It has the names a pattern script uses and none of the kernel's code: a point is a pair of
symbolic numbers, a curve the points it was given, a measurement the thing it measures.
What it does not know it refuses by name, so a refusal is always countable.
"""

from __future__ import annotations

import builtins
import math
import re
import types

from commons_sandbox import SAFE_BUILTINS

from . import symbols as sym
from .symbols import NUMBERS, Num, Unsupported, expr_of, operate, wrap


class _Strict:
    """Anything a script asks of these objects that they do not offer is a refusal."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise Unsupported(f"{type(self).__name__}.{name}")


# ── Geometry ──────────────────────────────────────────────────────────────────

class Vec2(_Strict):
    __slots__ = ("x", "y")

    def __init__(self, x, y):
        self.x, self.y = x, y

    def __add__(self, o):
        return Vec2(self.x + o.x, self.y + o.y)

    def __sub__(self, o):
        return Vec2(self.x - o.x, self.y - o.y)

    def __mul__(self, k):
        return Vec2(self.x * k, self.y * k)

    __rmul__ = __mul__

    def __iter__(self):
        raise TypeError("a point is not iterable")

    def __eq__(self, o):
        if not isinstance(o, Vec2):
            return False
        return both_of(lambda: self.x == o.x, lambda: self.y == o.y)

    def __hash__(self):
        return hash((self.x, self.y))

    def dot(self, o):
        return self.x * o.x + self.y * o.y

    def cross(self, o):
        return self.x * o.y - self.y * o.x

    def length(self):
        return operate("hypot", self.x, self.y)

    def distance(self, o):
        return operate("hypot", self.x - o.x, self.y - o.y)

    def normalized(self):
        n = self.length()
        return Vec2(self.x / n, self.y / n)

    def lerp(self, o, t):
        return Vec2(self.x + (o.x - self.x) * t, self.y + (o.y - self.y) * t)

    def rotated(self, angle, about=None):
        o = about or Vec2(0.0, 0.0)
        a = operate("radians", angle)
        c, s = operate("cos", a), operate("sin", a)
        dx, dy = self.x - o.x, self.y - o.y
        return Vec2(o.x + dx * c - dy * s, o.y + dx * s + dy * c)

    def mirrored_x(self, axis_x=0.0):
        return Vec2(2.0 * axis_x - self.x, self.y)

    def mirrored_y(self, axis_y=0.0):
        return Vec2(self.x, 2.0 * axis_y - self.y)


def P(x, y):
    return Vec2(to_float(x), to_float(y))


class _Curve(_Strict):
    def measured(self):
        return Edge("curve", [self])

    def length(self, tol=0.1):
        return self.measured().length(tol)

    def expr(self):
        return sym.TRACER.make(self.op, *(expr_of(c) for p in self.corners() for c in (p.x, p.y)))


class Line(_Curve):
    op = "line"

    def __init__(self, p0, p1):
        self.p0, self.p1 = p0, p1

    def corners(self):
        return self.p0, self.p1

    def point_at(self, t):
        return self.p0.lerp(self.p1, t)

    def flatten(self, tol=0.1):
        return [self.p0, self.p1]

    def reversed(self):
        return Line(self.p1, self.p0)

    def translated(self, d):
        return Line(self.p0 + d, self.p1 + d)

    def mirrored_x(self, axis_x=0.0):
        return Line(self.p0.mirrored_x(axis_x), self.p1.mirrored_x(axis_x))


class Bezier(_Curve):
    op = "bezier"

    def __init__(self, p0, c0, c1, p1):
        self.p0, self.c0, self.c1, self.p1 = p0, c0, c1, p1

    def corners(self):
        return self.p0, self.c0, self.c1, self.p1

    def point_at(self, t):
        a, b, c = self.p0.lerp(self.c0, t), self.c0.lerp(self.c1, t), self.c1.lerp(self.p1, t)
        return a.lerp(b, t).lerp(b.lerp(c, t), t)

    def flatten(self, tol=0.1):
        return Flat([self], tol)

    def reversed(self):
        return Bezier(self.p1, self.c1, self.c0, self.p0)

    def translated(self, d):
        return Bezier(*(p + d for p in self.corners()))

    def mirrored_x(self, axis_x=0.0):
        return Bezier(*(p.mirrored_x(axis_x) for p in self.corners()))


class Through(Bezier):
    """What ``curve_through`` makes: two ends and a bow, until a script asks for more."""

    def __init__(self, p0, p1, bulge, side):
        self.p0, self.p1, self.bulge, self.side = p0, p1, bulge, side

    def __getattr__(self, name):
        if name not in ("c0", "c1"):
            return super().__getattr__(name)
        chord = self.p1 - self.p0
        n = Vec2(-chord.y, chord.x).normalized() * (chord.length() * self.bulge * self.side)
        return self.p0.lerp(self.p1, 1.0 / 3.0 if name == "c0" else 2.0 / 3.0) + n

    def expr(self):
        return sym.TRACER.make("through", *(expr_of(v) for v in (
            self.p0.x, self.p0.y, self.p1.x, self.p1.y, self.bulge, self.side)))


def curve_through(p0, p1, bulge=0.25, side=1.0):
    return Through(p0, p1, bulge, side)


class Flat(_Strict):
    """A run of points, with a deferred [1:] at a join."""

    def __init__(self, segments, tol, *, skip=False):
        self.segments, self.tol, self.skip = segments, tol, skip

    def __add__(self, other):
        if (not isinstance(other, Flat) or self.skip or not other.skip
                or expr_of(other.tol) is not expr_of(self.tol)):
            raise Unsupported("the points of a flattened curve, joined to others")
        self.join(self.segments[-1], other.segments[0])
        return Flat(self.segments + other.segments, self.tol)

    @staticmethod
    def join(left, right):
        # Matching a few settings is insufficient, especially inside a solve.
        if (expr_of(left.p1.x) is not expr_of(right.p0.x)
                or expr_of(left.p1.y) is not expr_of(right.p0.y)):
            raise Unsupported("a flattened curve without a shared endpoint")

    def __getitem__(self, at):
        if not self.skip and at == slice(1, None):
            return Flat(self.segments, self.tol, skip=True)
        if not self.skip and at in (0, -1):
            return self.segments[at].p0 if at == 0 else self.segments[at].p1
        raise Unsupported("the points of a flattened curve, one by one")

    def __iter__(self):
        raise Unsupported("the points of a flattened curve, one by one")

    __len__ = __iter__


def polyline_length(points):
    if isinstance(points, Flat):
        if points.skip:
            raise Unsupported("a flattened curve missing its start")
        return Edge("run", points.segments).length(points.tol)
    points = list(points)
    if len(points) < 2:
        return 0
    return Edge("points", [Line(a, b) for a, b in zip(points, points[1:], strict=False)]).length()


class Edge(_Strict):
    def __init__(self, name, segments):
        if not segments:
            raise ValueError(f"edge '{name}' has no segments")
        self.name, self.segments = name, list(segments)

    @property
    def start(self):
        return self.segments[0].p0

    @property
    def end(self):
        return self.segments[-1].p1

    def _curves(self):
        return (s.expr() for s in self.segments)

    def expr(self):
        return sym.TRACER.make("edge", self.name if isinstance(self.name, str) else "edge",
                               *self._curves())

    def length(self, tol=0.2):
        # Flatten and add segments in the same order as the script. A one-ulp
        # difference in a reversed seam can change a rounded cutting note.
        return Num(sym.TRACER.make("length", self.expr(), expr_of(tol)))

    def point_at_fraction(self, t, tol=0.2):
        edge, at, flat = self.expr(), expr_of(t), expr_of(tol)
        read = [Num(sym.TRACER.make("point", edge, at, part, flat))
                for part in ("x", "y", "tangent_x", "tangent_y")]
        return Vec2(read[0], read[1]), Vec2(read[2], read[3])

    def flatten(self, tol=0.2):
        if not all(isinstance(s, Line) for s in self.segments):
            return Flat(self.segments, tol)
        out = []
        for segment in self.segments:
            points = segment.flatten(tol)
            out += points[1:] if out else points
        return out

    def reversed(self):
        return Edge(self.name, [s.reversed() for s in reversed(self.segments)])


class RunEdge(Edge):
    """One line per adjacent point. The segment list is known only at render time."""

    def __init__(self, name, points):
        if (points.skip or any(type(s) is not Bezier for s in points.segments)
                or type(points.tol) not in (int, float) or not 0.01 <= points.tol <= 1):
            raise Unsupported("a run needs complete cubic curves at a supported flatness")
        for a, b in zip(points.segments, points.segments[1:], strict=False):
            points.join(a, b)
        self.name = name
        self._parts = [sym.TRACER.make("bezier_run", *s.expr().args, expr_of(points.tol))
                       for s in points.segments]

    def _curves(self):
        return self._parts


class PieceEdge(Edge):
    """An edge read back in the orientation used by the piece."""

    def __init__(self, piece, drawn):
        self.piece, self.forward, self.name = piece, drawn, drawn.name

    def length(self, tol=0.2):
        # Let the kernel choose the direction for each outline at run time.
        # The same piece may change orientation between two valid settings.
        return Num(sym.TRACER.make("length", self.forward.expr(), expr_of(tol),
                                   *(edge.expr() for edge in self.piece.drawn)))

    @property
    def segments(self):
        return (self.forward.reversed() if self.piece.turned() else self.forward).segments


# ── What a piece carries ──────────────────────────────────────────────────────

class Notch(_Strict):
    def __init__(self, edge, t, label=""):
        self.edge, self.t, self.label = edge, t, label


class NotchRow(_Strict):
    def __init__(self, first, make):
        self.first = sym.expr_of(first)
        self.index = sym.TRACER.row_index()
        condition, self.mark = make(Num(self.index))
        self.condition = sym.expr_of(condition)


class Grainline(_Strict):
    def __init__(self, start, end):
        self.start, self.end = start, end


class CutSpec(_Strict):
    def __init__(self, quantity=1, on_fold=False, fold_edge=None, mirror=False):
        self.quantity, self.on_fold = quantity, on_fold
        self.fold_edge, self.mirror = fold_edge, mirror


class Internal(_Strict):
    def __init__(self, label, points, kind="marking"):
        self.label, self.points, self.kind = label, points, kind


class InternalRow(_Strict):
    """One marking described in terms of a loop index, with an exclusive stop."""

    def __init__(self, first, stop, make):
        self.first, self.stop = sym.expr_of(first), sym.expr_of(stop)
        self.index = sym.TRACER.row_index()
        self.mark, keep = make(Num(self.index))
        self.keep = sym.expr_of(keep)


class Piece(_Strict):
    def __init__(self, name, edges, seam_allowance=10.0, allowances=None, notches=None,
                 grainline=None, internals=None, cut=None, label=None):
        self.name, self.drawn = name, list(edges)
        self.seam_allowance = to_float(seam_allowance)
        self.allowances = dict(allowances or {})
        self.notches, self.grainline = list(notches or []), grainline
        self.given = [id(n) for n in self.notches]
        self.internals, self.cut = list(internals or []), cut or CutSpec()
        self.label = label or name
        names = [e.name for e in self.drawn]
        if all(isinstance(n, str) for n in names) and len(set(names)) != len(names):
            raise ValueError(f"piece '{name}': duplicate edge names")

    def turned(self) -> bool:
        """Whether the kernel turns this outline around, as it does one drawn clockwise."""
        exprs = [e.expr() for e in self.drawn]
        if any(e.free for e in exprs):
            raise Unsupported("a piece drawn with an unknown")
        area = sym.signed_area(sym.TRACER, exprs)[sym.TRACER.mask]
        if (area >= 0).all() or (area < 0).all():
            return bool(area[0] < 0)
        raise Unsupported("a piece that turns around between settings")

    @property
    def edges(self):
        found = [PieceEdge(self, e) for e in self.drawn]
        return found[::-1] if len(found) > 1 and self.turned() else found

    def edge(self, name):
        for e in self.drawn:
            if e.name == name:
                return PieceEdge(self, e)
        raise KeyError(f"piece '{self.name}' has no edge '{name}'")

    def area(self, tol=0.2):
        return Num(sym.TRACER.make("area", expr_of(tol), *(e.expr() for e in self.drawn)))

    def edge_lengths(self, tol=0.2):
        return {e.name: e.length(tol) for e in self.edges}


class SeamCheck(_Strict):
    def __init__(self, side_a, side_b, tol_mm=1.5, ease_mm=0.0):
        self.side_a, self.side_b, self.tol_mm, self.ease_mm = side_a, side_b, tol_mm, ease_mm


class PatternSet(_Strict):
    def __init__(self, name, units="mm"):
        self.name, self.units = name, units
        self.pieces, self.seam_checks, self.metadata, self.bom = [], [], {}, []

    def add(self, piece):
        if any(p.name == piece.name for p in self.pieces):
            raise ValueError(f"duplicate piece name '{piece.name}'")
        self.pieces.append(piece)
        return piece

    def piece(self, name):
        for p in self.pieces:
            if p.name == name:
                return p
        raise KeyError(f"no piece '{name}'")

    def declare_seam(self, a, b, tol=1.5, ease=0.0):
        side_a = [a] if isinstance(a, tuple) else list(a)
        side_b = [b] if isinstance(b, tuple) else list(b)
        if not side_a or not side_b:
            raise ValueError("declare_seam: both sides need an edge")
        self.seam_checks.append(SeamCheck(side_a, side_b, tol, ease))

    def verify(self, tol=0.2):
        # A pattern is verified by whoever renders it. A script that asks first gets the
        # answer every setting of a sound cartridge gives, and the proof tests the rest.
        return []


# ── Text ──────────────────────────────────────────────────────────────────────

class Text(_Strict):
    """Words with a number in them."""

    def __init__(self, parts):
        flat = []
        for part in parts:
            for p in part.parts if isinstance(part, Text) else [part]:
                if isinstance(p, str) and flat and isinstance(flat[-1], str):
                    flat[-1] += p
                elif p != "":
                    flat.append(p)
        self.parts = tuple(flat)

    def __add__(self, other):
        return Text([self, other])

    def __radd__(self, other):
        return Text([other, self])

    def __format__(self, spec):
        raise Unsupported("a setting written into text by format()")

    def __hash__(self):
        return hash(self.parts)

    def __eq__(self, other):
        if isinstance(other, Text) and other.parts == self.parts:
            return True
        raise Unsupported("text with a setting in it, compared")

    def __bool__(self):
        return True

    def __str__(self):
        # Refusal messages are static. Never embed the address of a symbolic value.
        return "".join(p if isinstance(p, str) else "…" for p in self.parts)

    def value(self):
        return ("text", *self.parts)


def text_of(value, spec=""):
    if isinstance(value, Text):
        if spec:
            raise Unsupported("text with a setting in it, padded")
        return value
    e = value.e
    if e.kind == "b" and not spec:
        return Text([("choose", e, "True", "False")])
    if e.kind == "i":
        return Text([("integer", e, spec)])
    if e.kind == "f" or spec[-1:] in ("f", "%", "e"):
        return Text([("number", e, spec)])
    return Text([("value", e, spec)])


def join_text(*parts):
    out = []
    for part in parts:
        if isinstance(part, str):
            out.append(part)
            continue
        value, conversion, spec = part
        if isinstance(value, (Num, Text)):
            if not isinstance(spec, str):
                raise Unsupported("a text format that depends on a setting")
            out.append(text_of(value, spec))
        else:
            value = {-1: lambda v: v, 115: str, 114: repr, 97: ascii}[conversion](value)
            out.append(format(value, spec))
    return Text(out) if any(isinstance(p, Text) for p in out) else "".join(out)


_PERCENT = re.compile(r"%([-+ 0#]*\d*(?:\.\d+)?)([sdfge%])")


def percent(words, values):
    """``"... %.1f ..." % value``."""
    given = list(values) if isinstance(values, tuple) else [values]
    if not any(isinstance(v, (Num, Text)) for v in given):
        return words % values
    out, at = [], 0
    for match in _PERCENT.finditer(words):
        out.append(words[at:match.start()])
        at = match.end()
        shape, kind = match.groups()
        if kind == "%":
            out.append("%")
            continue
        value = given.pop(0)
        if not isinstance(value, (Num, Text)):
            out.append(match.group() % value)
        elif kind == "s" and not shape:
            out.append(text_of(value))
        elif kind == "s" or "-" in shape or "#" in shape:
            raise Unsupported(f"the text format {match.group()}")
        else:
            out.append(text_of(to_int(value) if kind == "d" else value, shape + kind))
    return Text([*out, words[at:]])


# ── Choices read both ways ────────────────────────────────────────────────────

class _Split(Exception):
    """The two sides cannot be written as one value."""


UNDEFINED = object()


def held(read):
    """What a name holds before a loop, or that it holds nothing yet."""
    try:
        return read()
    except NameError:
        return UNDEFINED


def one_value(condition, yes, no):
    if yes is no or no is UNDEFINED:
        return yes
    if yes is UNDEFINED:
        return no
    if isinstance(yes, NUMBERS) and isinstance(no, NUMBERS):
        return wrap(sym.select(condition, yes, no).e) if isinstance(
            sym.select(condition, yes, no), Num) else yes
    if isinstance(yes, Vec2) and isinstance(no, Vec2):
        return Vec2(one_value(condition, yes.x, no.x), one_value(condition, yes.y, no.y))
    if isinstance(yes, (str, Text)) and isinstance(no, (str, Text)):
        if isinstance(yes, str) and isinstance(no, str) and yes == no:
            return yes
        a, b = (v.value() if isinstance(v, Text) else v for v in (yes, no))
        return Text([("choose", condition, a, b)])
    if isinstance(yes, tuple) and isinstance(no, tuple) and len(yes) == len(no):
        return tuple(one_value(condition, a, b) for a, b in zip(yes, no, strict=True))
    raise _Split


def if_expression(test, yes, no):
    if not isinstance(test, Num):
        return yes() if test else no()
    condition = sym.as_condition(test.e)
    # A long run of channels may have only one sampled pocket choice. The
    # expression still needs both choices when the pocket switch is flipped.
    settled = sym.TRACER.settled(condition, all_samples=True)
    if settled is not None:
        return yes() if settled else no()
    try:
        return one_value(condition, yes(), no())
    except Exception:  # noqa: BLE001 - one side cannot be worked out here: follow each
        return yes() if sym.TRACER.decide(condition) else no()


def if_statement(test, yes, no, current):
    """Both sides of an ``if`` that only assigns, or None to follow them one by one."""
    if not isinstance(test, Num):
        return None
    condition = sym.as_condition(test.e)
    if sym.TRACER.settled(condition) is not None:
        return None
    try:
        before = current()
        sides = yes(*before), no(*before)
        return tuple(one_value(condition, a, b) for a, b in zip(*sides, strict=True))
    except Exception:  # noqa: BLE001 - as above
        return None


def _joined(stop_at, join, thunks):
    held = None
    for i, thunk in enumerate(thunks):
        try:
            value = thunk()
        except Exception:
            if held is not None and sym.TRACER.decide(held) is stop_at:
                return stop_at
            raise
        last = i == len(thunks) - 1
        if isinstance(value, Num) and (value.e.kind == "b"):
            settled = sym.TRACER.settled(value.e, all_samples=True)
            if settled is None:
                held = value.e if held is None else join(held, value.e)
                continue
            value = settled
        if held is not None and not isinstance(value, bool):
            if sym.TRACER.decide(held) is stop_at:
                return stop_at
            held = None
        if held is None:
            if last or bool(value) is stop_at:
                return value
        elif value is stop_at:
            return stop_at
    return wrap(held) if held is not None else not stop_at


def both_of(*thunks):
    return _joined(False, sym.both, thunks)


def either_of(*thunks):
    return _joined(True, sym.either, thunks)


def not_(value):
    return wrap(sym.negate(value.e)) if isinstance(value, Num) else not value


def guard(test, site):
    if isinstance(test, Num):
        return sym.TRACER.decide(sym.as_condition(test.e), guard=site)
    return test


def named(name, value):
    if isinstance(value, Num) and value.e.hint is None and value.e.op not in ("var", "num"):
        value.e.hint = name
    return value


def halve(test, low, high, steps, raises):
    """The halving loop, as one solved number for each of its three names."""
    plain = not isinstance(low, Num) and not isinstance(high, Num)
    if not plain or isinstance(test((low + high) / 2.0), Num):
        unknown = Num(sym.TRACER.unknown())
        verdict = test(unknown)
        if isinstance(verdict, Num):
            condition = sym.as_condition(verdict.e)
            condition = condition if raises else sym.negate(condition)
            args = (unknown.e, expr_of(low), expr_of(high), condition, steps)
            return tuple(
                Num(sym.TRACER.make("solve", *args, take, kind="f"))
                for take in ("low", "high", "last"))
    middle = (low + high) / 2.0
    for _ in range(steps):
        middle = (low + high) / 2.0
        if bool(test(middle)) is raises:
            low = middle
        else:
            high = middle
    return low, high, middle


def settle(step, turns, start):
    """A loop that refines numbers until they settle, as the numbers it ends with."""
    try:
        found = _settled(step, turns, start)
    except Unsupported:
        found = None  # A turn that branches on what it refines is followed turn by turn.
    if found is not None:
        return found
    states = start
    out = (False, 0.0, *states)
    for _ in range(turns):
        stop, out = step(*states)
        states = out[2:]
        if stop:
            break
    return out


def _settled(step, turns, start):
    if not all(isinstance(v, NUMBERS) or v is UNDEFINED for v in start):
        return None
    if not any(isinstance(v, Num) for v in start):
        stop, first = step(*start)
        if not isinstance(stop, Num) and not any(isinstance(v, Num) for v in first):
            return None
    unknowns = [Num(sym.TRACER.unknown()) for _ in range(len(start) + 2)]
    stop, after = step(*(v if v is UNDEFINED else u
                         for v, u in zip(start, unknowns[2:], strict=True)))
    begin = [False, 0.0, *(0.0 if v is UNDEFINED else v for v in start)]
    # A state no turn changes is not a state.
    still = [i for i, v in enumerate(after) if not isinstance(v, Num)
             and type(v) is type(begin[i]) and v == begin[i]]
    numbers = [i for i, v in enumerate(after) if isinstance(v, NUMBERS) and i not in still]
    loop = sym.TRACER.make(
        "loop", turns, len(numbers), sym.as_condition(expr_of(stop)),
        *(unknowns[i].e for i in numbers), *(expr_of(begin[i]) for i in numbers),
        *(expr_of(after[i]) for i in numbers), kind="f")

    def state(i, when):
        kinds = {expr_of(begin[i]).kind if i < 2 or start[i - 2] is not UNDEFINED
                 else expr_of(after[i]).kind, expr_of(after[i]).kind}
        kind = kinds.pop() if len(kinds) == 1 else "m"
        return Num(sym.TRACER.make("state", loop, numbers.index(i), when, kind=kind))
    out = [state(i, "after") if i in numbers else begin[i] if i in still else UNDEFINED
           for i in range(len(after))]
    if len(numbers) + len(still) < len(after):
        # What is not a number (an edge drawn on the way) is drawn once more, from what
        # the last turn started with.
        _, last = step(*(v if v is UNDEFINED or i in still else state(i, "before")
                         for i, v in enumerate(start, 2)))
        out = [last[i] if v is UNDEFINED else v for i, v in enumerate(out)]
    return tuple(out)


# ── The names a script is given ───────────────────────────────────────────────

def to_float(value=0.0):
    return operate("float", value) if isinstance(value, Num) else float(value)


def to_int(value=0, *rest):
    return operate("trunc", value) if isinstance(value, Num) else int(value, *rest)


def to_str(value=""):
    return text_of(value) if isinstance(value, (Num, Text)) else str(value)


def to_bool(value=False):
    return wrap(sym.as_condition(value.e)) if isinstance(value, Num) else bool(value)


def _extreme(op):
    plain = getattr(builtins, op)

    def pick(*args, key=None, **rest):
        items = list(args[0]) if len(args) == 1 else list(args)
        if not items and rest:
            return rest["default"]
        ranks = [key(i) for i in items] if key else items
        if not any(isinstance(r, Num) for r in ranks):
            return plain(items, key=key) if key else plain(items)
        if key is None:
            best = items[0]
            for item in items[1:]:
                best = operate(op, best, item)
            return best
        best = 0
        for i in range(1, len(items)):
            if (ranks[i] < ranks[best]) if op == "min" else (ranks[i] > ranks[best]):
                best = i
        return items[best]
    return pick


def counting(*args):
    if not any(isinstance(a, Num) for a in args):
        return range(*args)
    start, stop, step = (0, args[0], 1) if len(args) == 1 else (*args, 1)[:3]
    if isinstance(step, Num):
        raise Unsupported("a loop whose step depends on a setting")

    def run():
        at, turns = start, 0
        while (at < stop) if step > 0 else (at > stop):
            yield at
            at, turns = at + step, turns + 1
            if turns > 400:
                raise Unsupported("a loop of more than 400 turns")
    return list(run())


def is_instance(value, kinds):
    plain = {to_float: float, to_int: int, to_str: str, to_bool: bool}
    kinds = tuple(plain.get(k, k) for k in (kinds if isinstance(kinds, tuple) else (kinds,)))
    if isinstance(value, Text):
        return str in kinds
    if not isinstance(value, Num):
        return isinstance(value, kinds)
    return bool({"f": {float}, "i": {int}, "b": {bool, int}, "m": {int, float}}[value.e.kind]
                & set(kinds))


def _module(name, **names):
    module = types.ModuleType(name)
    module.__dict__.update(names)

    def missing(attribute):
        raise Unsupported(f"{name}.{attribute}")
    module.__getattr__ = missing
    return module


def _math():
    names = {n: (lambda *a, n=n: operate(n, *a)) for n in (
        "sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "hypot", "floor", "ceil",
        "trunc", "radians", "degrees", "exp", "log", "pow")}
    names["fabs"] = lambda v: abs(to_float(v))
    names["isfinite"] = lambda v: True if isinstance(v, Num) else math.isfinite(v)
    names["isnan"] = lambda v: False if isinstance(v, Num) else math.isnan(v)
    return _module("math", pi=math.pi, tau=math.tau, e=math.e, inf=math.inf, **names)


FC = _module("fc", **{c.__name__: c for c in (
    P, Vec2, Line, Bezier, Edge, Notch, Grainline, CutSpec, Internal, Piece, PatternSet,
    SeamCheck, curve_through, polyline_length)}, EPS=1e-4, FLATTEN_TOL=0.2)
MATH = _math()


def script_builtins() -> dict:
    def importing(name, *_):
        found = {"fc": FC, "math": MATH, "__future__": __import__("__future__")}.get(name)
        if found is None:
            raise ImportError(f"import of '{name}' is not allowed")
        return found

    def folded(read):
        return lambda items: read(*((lambda i=i: i) for i in items)) if (
            items := [to_bool(i) for i in items]) else read is both_of

    return {
        **SAFE_BUILTINS, "__import__": importing, "float": to_float, "int": to_int,
        "str": to_str, "bool": to_bool, "min": _extreme("min"), "max": _extreme("max"),
        "range": counting, "isinstance": is_instance, "any": folded(either_of),
        "all": folded(both_of), "_ho_text": join_text, "_ho_percent": percent,
        "_ho_ifexp": if_expression, "_ho_guard": guard,
        "_ho_both": if_statement, "_ho_and": both_of, "_ho_or": either_of, "_ho_not": not_,
        "_ho_named": named, "_ho_halve": halve, "_ho_settle": settle,
        "_ho_held": held, "_ho_row": InternalRow,
        "_ho_notches": NotchRow,
        "_ho_flat": lambda points: isinstance(points, Flat), "_ho_run": RunEdge,
        "_ho_distance": lambda points: RunEdge("run", points).length(),
    }
