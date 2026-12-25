from dataclasses import dataclass
from math import hypot

from .geometry import Vec2

FLATTEN_TOL = 0.2


class Edge:
    def __init__(self, name, segments):
        self.name = name
        self.segments = list(segments)

    @property
    def start(self):
        return self.segments[0].p0

    @property
    def end(self):
        return self.segments[-1].p1

    def flatten(self, tol=FLATTEN_TOL):
        points = [self.start]
        for segment in self.segments:
            points += segment.flatten(tol)[1:]
        return points

    def length(self, tol=FLATTEN_TOL):
        points = self.flatten(tol)
        return sum(hypot(b.x - a.x, b.y - a.y) for a, b in zip(points, points[1:], strict=False))

    def point_at_fraction(self, t, tol=FLATTEN_TOL):
        points, left = self.flatten(tol), t * self.length(tol)
        for a, b in zip(points, points[1:], strict=False):
            step = hypot(b.x - a.x, b.y - a.y)
            if step >= left or b is points[-1]:
                way = Vec2((b.x - a.x) / step, (b.y - a.y) / step)
                return Vec2(a.x + way.x * left, a.y + way.y * left), way
            left -= step


@dataclass
class Notch:
    edge: str
    t: float
    label: str = ""


@dataclass
class Grainline:
    start: Vec2
    end: Vec2


@dataclass
class Internal:
    label: str
    points: list
    kind: str = "marking"


@dataclass
class CutSpec:
    quantity: int = 1
    on_fold: bool = False
    fold_edge: str | None = None
    mirror: bool = False


class Piece:
    def __init__(self, name, edges, seam_allowance=10.0, allowances=None, notches=None,
                 grainline=None, internals=None, cut=None, label=None):
        self.name, self.label, self.edges = name, label or name, list(edges)
        self.seam_allowance, self.allowances = seam_allowance, dict(allowances or {})
        self.notches, self.internals = list(notches or []), list(internals or [])
        self.grainline, self.cut = grainline, cut or CutSpec()
        for a, b in zip(self.edges, [*self.edges[1:], self.edges[0]], strict=True):
            if hypot(a.end.x - b.start.x, a.end.y - b.start.y) > 0.01:
                raise ValueError(f"piece '{self.name}' is open after '{a.name}'")

    def edge(self, name):
        return next(e for e in self.edges if e.name == name)

    def allowance_for(self, name):
        return self.allowances.get(name, self.seam_allowance)

    def area(self, tol=FLATTEN_TOL):
        points = [p for e in self.edges for p in e.flatten(tol)[:-1]]
        return abs(sum(a.x * b.y - b.x * a.y for a, b in zip(
            points, [*points[1:], points[0]], strict=True))) / 2
