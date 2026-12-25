"""An ``fc`` that records what a garment script drafts instead of drafting it.

Every class has the names and the behaviour of the kernel's own (``fashion-cabinet``,
``packages/kernel/src/fc``), with coordinates that may be formulas. What a script could read
back from the real one and this one cannot answer raises :class:`Unsupported` by name.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from ..symbolic import Expr, Num, Unsupported, call
from .recorder import Values, now, signed_areas, slots, walk
from .rows import Book, Many, Only, Shelf, backwards, neighbours, raw_items


def hypotenuse(a, b):
    """The length of a straight line, without the root when it is level or upright."""
    for one, other in ((a, b), (b, a)):
        if not isinstance(one, Num) and one == 0 or isinstance(one, Num) and one.e.op == "num" \
                and one.e.args[0] == 0:
            if isinstance(other, Num):
                vals = other.e.vals
                return other if (vals >= 0).all() else -other if (vals <= 0).all() else abs(other)
            return abs(other)
    if isinstance(a, Num) or isinstance(b, Num):
        return call(now().t, "hypot", a, b)
    return float(np.hypot(a, b))


class Recorded:
    """Anything a script builds. ``parts()`` is what makes two of them the same."""

    __slots__ = ("serial", "names")

    def __init__(self):
        self.serial = now().tick()
        self.names = []

    def __getattr__(self, name):
        if name.startswith("__") or name in slots(type(self)):
            raise AttributeError(name)
        raise Unsupported(f"{type(self).__name__}.{name}")

    def parts(self) -> tuple:
        return ()


class Distance(Num):
    """From one point to another. A sum of them is one length, measured along the line."""

    __slots__ = ("ends",)

    def __init__(self, t, e, *ends):
        super().__init__(t, e)
        self.ends = ends


class Vec2(Recorded):
    __slots__ = ("x", "y")

    def __init__(self, x, y):
        super().__init__()
        self.x, self.y = x, y

    def parts(self):
        return self.x, self.y

    def pair(self) -> tuple[Expr, Expr]:
        r = now()
        return r.e(self.x), r.e(self.y)

    def __add__(self, o):
        return Vec2(self.x + o.x, self.y + o.y)

    def __sub__(self, o):
        return Vec2(self.x - o.x, self.y - o.y)

    def __mul__(self, k):
        return Vec2(self.x * k, self.y * k)

    __rmul__ = __mul__

    def dot(self, o):
        return self.x * o.x + self.y * o.y

    def cross(self, o):
        return self.x * o.y - self.y * o.x

    def length(self):
        return hypotenuse(self.x, self.y)

    def distance(self, o):
        out = hypotenuse(self.x - o.x, self.y - o.y)
        return Distance(out.t, out.e, self, o) if isinstance(out, Num) else out

    def normalized(self):
        n = self.length()
        return Vec2(self.x / n, self.y / n)

    def lerp(self, o, t):
        return Vec2(self.x + (o.x - self.x) * t, self.y + (o.y - self.y) * t)

    def rotated(self, angle_deg, about=None):
        o = about or Vec2(0.0, 0.0)
        r = now()
        a = r.num(angle_deg) * (np.pi / 180)
        c, s = call(r.t, "cos", a), call(r.t, "sin", a)
        dx, dy = self.x - o.x, self.y - o.y
        return Vec2(o.x + dx * c - dy * s, o.y + dx * s + dy * c)

    def mirrored_x(self, axis_x=0.0):
        return Vec2(2.0 * axis_x - self.x, self.y)

    def mirrored_y(self, axis_y=0.0):
        return Vec2(self.x, 2.0 * axis_y - self.y)


def P(x, y):  # noqa: N802 - the kernel's own name
    return Vec2(x if isinstance(x, Num) else float(x), y if isinstance(y, Num) else float(y))


class Segment(Recorded):
    __slots__ = ("p0", "p1")

    @property
    def points(self):
        return (self.p0, self.p1)

    def parts(self):
        return self.points

    def pairs(self):
        return tuple(p.pair() for p in self.points)

    def length(self, tol=0.1):
        return length_of([self], tol)

    def flatten(self, tol=0.1):
        return Walk([self], tol)

    def _like(self, move):
        return type(self)(*(move(p) for p in self.points))

    def translated(self, d):
        return self._like(lambda p: p + d)

    def mirrored_x(self, axis_x=0.0):
        return self._like(lambda p: p.mirrored_x(axis_x))


class Line(Segment):
    __slots__ = ()

    def __new__(cls, p0, p1):
        if isinstance(p0, OnWalk) and isinstance(p1, OnWalk):
            return Straightened(p0.walk)
        return object.__new__(cls)

    def __init__(self, p0, p1):
        super().__init__()
        self.p0, self.p1 = p0, p1

    def point_at(self, t):
        return self.p0.lerp(self.p1, t)

    def reversed(self):
        return Line(self.p1, self.p0)

    def length(self, tol=0.1):
        return self.p0.distance(self.p1)

    def flatten(self, tol=0.1):
        return [self.p0, self.p1]


class Bezier(Segment):
    __slots__ = ("c0", "c1")

    def __init__(self, p0, c0, c1, p1):
        super().__init__()
        self.p0, self.c0, self.c1, self.p1 = p0, c0, c1, p1

    @property
    def points(self):
        return (self.p0, self.c0, self.c1, self.p1)

    def point_at(self, t):
        a, b, c = self.p0.lerp(self.c0, t), self.c0.lerp(self.c1, t), self.c1.lerp(self.p1, t)
        return a.lerp(b, t).lerp(b.lerp(c, t), t)

    def reversed(self):
        return Bezier(self.p1, self.c1, self.c0, self.p0)


class Bow(Bezier):
    """``curve_through``: a curve that remembers how far it bows, and to which side."""

    __slots__ = ("bulge", "side")

    def __init__(self, p0, p1, bulge=0.25, side=1.0):
        # The kernel takes the unit normal times the chord's length, which is the normal.
        chord = p1 - p0
        n = Vec2(-chord.y, chord.x) * (bulge * side)
        super().__init__(p0, p0.lerp(p1, 1.0 / 3.0) + n, p0.lerp(p1, 2.0 / 3.0) + n, p1)
        self.bulge, self.side = bulge, side

    def reversed(self):
        return Bow(self.p1, self.p0, self.bulge, -self.side)

    def translated(self, d):
        return Bow(self.p0 + d, self.p1 + d, self.bulge, self.side)

    def mirrored_x(self, axis_x=0.0):
        return Bow(self.p0.mirrored_x(axis_x), self.p1.mirrored_x(axis_x), self.bulge, -self.side)


def curve_through(p0, p1, bulge=0.25, side=1.0):
    return Bow(p0, p1, bulge, side)


class Walk(Recorded):
    """A curve flattened to points. How many there are depends on the curve, so a script may
    measure them, draw all of them or ask for the first and the last, and nothing else."""

    __slots__ = ("segments", "tol", "tail")

    def __init__(self, segments, tol, tail=False):
        super().__init__()
        self.segments, self.tol, self.tail = list(segments), tol, tail

    def parts(self):
        return (*self.segments, self.tol)

    def __iter__(self, *_):
        raise Unsupported("the points of a flattened curve")

    __len__ = __iter__

    def __getitem__(self, at):
        if at == slice(1, None) and not self.tail:
            return Walk(self.segments, self.tol, tail=True)
        if at in (0, -1) and not self.tail:
            return self.segments[at].p1 if at else self.segments[0].p0
        raise Unsupported("the points of a flattened curve")

    def __add__(self, other):
        if isinstance(other, Walk) and other.tol == self.tol and other.tail and not self.tail:
            return Walk([*self.segments, *other.segments], self.tol)
        raise Unsupported("the points of a flattened curve")


class OnWalk(Recorded):
    """Any point of a flattened curve, or the one after it, for a loop over all of them."""

    __slots__ = ("walk",)

    def __init__(self, walk):
        super().__init__()
        self.walk = walk

    def parts(self):
        return (self.walk,)

    def distance(self, other):
        if not isinstance(other, OnWalk):
            raise Unsupported("the points of a flattened curve")
        return length_of(self.walk.segments, self.walk.tol)


class Straightened(Recorded):
    """The short straight lines between the points of a flattened curve, all of them."""

    __slots__ = ("walk",)

    def __init__(self, walk):
        super().__init__()
        self.walk = walk

    def parts(self):
        return (self.walk,)


def _settled(items) -> list:
    """The entries of a list, once every "is it there?" has been answered."""
    out = []
    for item in raw_items(items):
        if isinstance(item, Only):
            if not Num(now().t, item.when):
                continue
            item = item.value
        if isinstance(item, Many) and not isinstance(item.value, Segment):
            now().spread_out(item.counter)
        out.append(item)
    return out


def _shapes(segments):
    return tuple(Many(s.counter, s.count, s.value.pairs()) if isinstance(s, Many) else s.pairs()
                 for s in _settled(segments))


def _straight(segment) -> bool:
    return isinstance(segment.value if isinstance(segment, Many) else segment, Line)


def length_of(segments, tol):
    segments = _settled(segments)
    if len(segments) == 1 and isinstance(segments[0], Line):
        return segments[0].length()
    if all(_straight(s) for s in segments):
        tol = 0.1  # a straight run measures the same at any
    return now().measure("length", {"segments": _shapes(segments), "tol": tol, "of": segments})


def polyline_length(points):
    if isinstance(points, Walk):
        return length_of(points.segments, points.tol)
    return length_of(neighbours(points, "line").each(lambda ends: Line(*ends)), 0.1)


def polygon_area(points):
    if isinstance(points, Walk):
        raise Unsupported("the area of a flattened curve")
    points = list(points)
    total = 0.0
    for a, b in zip(points, points[1:] + points[:1], strict=True):
        total = total + (a.x * b.y - b.x * a.y)
    return total / 2.0


class Edge(Recorded):
    #: ``flat``: how close to its curves it stays, when it is drawn as short straight lines.
    __slots__ = ("name", "segments", "flat")

    def __init__(self, name, segments, flat=None):
        super().__init__()
        drawn = raw_items(segments)
        if len(drawn) == 1 and isinstance(drawn[0], Straightened):
            segments, flat = drawn[0].walk.segments, drawn[0].walk.tol
        self.name, self.segments, self.flat = name, Shelf(segments), flat
        if not self.segments.raw:
            raise ValueError("an edge has no segments")

    def parts(self):
        return self.name, self.segments

    @property
    def start(self):
        return self.segments[0].p0

    @property
    def end(self):
        return self.segments[-1].p1

    def flatten(self, tol=0.2):
        segments, tol = Shelf(_settled(self.segments)), self.flat or tol
        if all(_straight(s) for s in segments.raw):
            return Shelf([segments[0].p0]) + segments.each(lambda s: s.p1)
        return Walk(segments.raw, tol)

    def length(self, tol=0.2):
        return length_of(self.segments, self.flat or tol)

    def point_at_fraction(self, t, tol=0.2):
        if len(self.segments.raw) == 1 and isinstance(self.segments.raw[0], Line):
            a, b = self.start, self.end
            return a.lerp(b, t), (b - a).normalized()
        shapes = _shapes(self.segments)
        r = now()
        found = {}
        for what in ("x", "y", "dx", "dy"):
            found[what] = r.measure("along", {
                "segments": shapes, "tol": self.flat or tol, "t": r.e(t), "what": what,
                "of": _settled(self.segments)})
        return Vec2(found["x"], found["y"]), Vec2(found["dx"], found["dy"])

    def reversed(self):
        return Edge(self.name, backwards(self.segments).each(lambda s: s.reversed()),
                    self.flat)


class Notch(Recorded):
    any_order = True
    __slots__ = ("edge", "t", "label")

    def __init__(self, edge, t, label=""):
        super().__init__()
        self.edge, self.t, self.label = edge, t, label

    def parts(self):
        return self.edge, self.t, self.label


class Grainline(Recorded):
    __slots__ = ("start", "end")

    def __init__(self, start, end):
        super().__init__()
        self.start, self.end = start, end

    def parts(self):
        return self.start, self.end


class CutSpec(Recorded):
    __slots__ = ("quantity", "on_fold", "fold_edge", "mirror")

    def __init__(self, quantity=1, on_fold=False, fold_edge=None, mirror=False):
        super().__init__()
        self.quantity, self.on_fold = quantity, on_fold
        self.fold_edge, self.mirror = fold_edge, mirror

    def parts(self):
        return self.quantity, self.on_fold, self.fold_edge, self.mirror


class Internal(Recorded):
    any_order = True
    __slots__ = ("label", "points", "kind")

    def __init__(self, label, points, kind="marking"):
        super().__init__()
        if isinstance(points, Walk):
            raise Unsupported("the points of a flattened curve")
        self.label, self.points, self.kind = label, Shelf(points), kind

    def parts(self):
        return self.label, self.kind, self.points


class Piece(Recorded):
    __slots__ = ("name", "label", "edges", "seam_allowance", "allowances", "notches",
                 "grainline", "internals", "cut", "sealed", "extra")

    def __init__(self, name, edges, seam_allowance=10.0, allowances=None, notches=None,
                 grainline=None, internals=None, cut=None, label=None):
        super().__init__()
        self.sealed, self.extra = False, {}
        self.name, self.edges = name, Shelf(edges)
        self.seam_allowance, self.allowances = seam_allowance, Book(allowances or {})
        self.notches, self.grainline = Shelf(notches or []), grainline
        self.internals, self.cut = Shelf(internals or []), cut or CutSpec()
        self.label = label or name
        self._settle()
        self.sealed = True

    def __setattr__(self, name, value):
        if name not in ("serial", "names", "sealed") and self.sealed:
            now().changing(self)
            if name not in Piece.__slots__:  # a script may keep a note of its own on a piece
                name, value = "extra", {**self.extra, name: value}
        object.__setattr__(self, name, value)

    def __getattr__(self, name):
        if name != "extra" and name in self.extra:
            return self.extra[name]
        return super().__getattr__(name)

    def state(self):
        return {n: getattr(self, n) for n in Piece.__slots__}

    def restore(self, state):
        for name, value in state.items():
            object.__setattr__(self, name, value)

    def _settle(self):
        """What the kernel does to a new piece: refuse an open one, turn it anticlockwise."""
        r = now()
        names = [e.name for e in self.edges]
        if len(set(names)) != len(names):
            raise ValueError("duplicate edge names")
        mask = r.t.mask
        for a, b in zip(self.edges, [*self.edges[1:], *self.edges[:1]], strict=True):
            (ax, ay), (bx, by) = a.end.pair(), b.start.pair()
            gap = np.hypot(ax.vals - bx.vals, ay.vals - by.vals)[mask]
            if (gap > 1e-3).any():
                if (gap > 1e-3).all():
                    raise ValueError("the outline is not closed")
                raise Unsupported("an outline that closes at some settings only")
        with np.errstate(all="ignore"):
            area = signed_areas(Values(r), self.segments())[mask]
        if (area < 0).all():
            self.edges = Shelf(e.reversed() for e in reversed(self.edges))
            self.notches = self.notches.each(lambda n: Notch(n.edge, 1.0 - n.t, n.label))
        # A piece that turns over at some settings only is left as it was drawn: the kernel
        # turns the finished one, in the graph's program as in the script's.
        known = {e.name for e in self.edges}
        wanted = [*self.allowances.raw]
        self.notches.each(lambda n: wanted.append(n.edge))
        if self.cut.fold_edge is not None:
            wanted.append(self.cut.fold_edge)
        if not known.issuperset(wanted):
            raise KeyError("a piece has no such edge")

    def segments(self):
        return tuple(s for e in self.edges for s in _shapes(e.segments))

    def parts(self):
        return (self.name, self.label, self.seam_allowance, self.allowances, self.grainline,
                self.cut, self.notches, self.internals, self.edges)

    def edge(self, name):
        for e in self.edges:
            if e.name == name:
                return e
        raise KeyError(name)

    def allowance_for(self, name):
        if self.cut.on_fold and self.cut.fold_edge == name:
            return 0.0
        return self.allowances.get(name, self.seam_allowance)

    def area(self, tol=0.2):
        shapes = self.segments()
        if any(e.flat not in (None, tol) for e in self.edges):
            raise Unsupported("the area of a piece with an edge straightened another way")
        return now().measure("area", {"segments": shapes, "tol": tol, "of": self})

    def edge_lengths(self, tol=0.2):
        return {e.name: e.length(tol) for e in self.edges}


class SeamCheck(Recorded):
    __slots__ = ("side_a", "side_b", "tol_mm", "ease_mm")

    def __init__(self, side_a, side_b, tol_mm=1.5, ease_mm=0.0):
        super().__init__()
        self.side_a, self.side_b = side_a, side_b
        self.tol_mm, self.ease_mm = tol_mm, ease_mm

    def parts(self):
        return self.side_a, self.side_b, self.tol_mm, self.ease_mm


class PatternSet(Recorded):
    __slots__ = ("name", "units", "pieces", "seam_checks", "metadata", "bom", "refusals")

    def __init__(self, name, units="mm"):
        super().__init__()
        self.name, self.units, self.refusals = name, units, []
        self.pieces, self.seam_checks = Shelf(), Shelf()
        self.metadata, self.bom = Book(), Shelf()

    def __setattr__(self, name, value):
        if name in ("pieces", "seam_checks", "metadata", "bom") and hasattr(self, "bom"):
            now().changing(self)
        object.__setattr__(self, name, value)

    restore = Piece.restore

    def state(self):
        return {n: getattr(self, n) for n in PatternSet.__slots__}

    def parts(self):
        return (self.name, self.pieces, self.seam_checks, self.metadata, self.bom,
                self.refusals)

    def add(self, piece):
        if any(p.name == piece.name for p in self.pieces):
            raise ValueError("duplicate piece name")
        self.pieces.append(piece)
        return piece

    def piece(self, name):
        for piece in self.pieces:
            if piece.name == name:
                return piece
        raise KeyError(name)

    def declare_seam(self, a, b, tol=1.5, ease=0.0):
        a, b = ([side] if isinstance(side, tuple) else list(side) for side in (a, b))
        if not a or not b:
            raise ValueError("a seam needs both sides")
        self.seam_checks.append(SeamCheck(Shelf(a), Shelf(b), tol, ease))

    def verify(self, tol=0.2):
        """No complaints: a setting the kernel refuses is refused for the graph as well."""
        return []


def make_fc():
    return SimpleNamespace(
        Bezier=Bezier, CutSpec=CutSpec, Edge=Edge, Grainline=Grainline, Internal=Internal,
        Line=Line, Notch=Notch, P=P, PatternSet=PatternSet, Piece=Piece, SeamCheck=SeamCheck,
        Vec2=Vec2, curve_through=curve_through, polygon_area=polygon_area,
        polyline_length=polyline_length)


__all__ = ["Bezier", "Bow", "CutSpec", "Edge", "Grainline", "Internal", "Line", "Notch",
           "PatternSet", "Piece", "Recorded", "SeamCheck", "Segment", "Vec2", "Walk", "make_fc",
           "walk"]
