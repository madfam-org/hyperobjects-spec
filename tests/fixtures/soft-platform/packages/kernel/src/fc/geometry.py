from dataclasses import dataclass
from math import hypot

EPS = 1e-9


@dataclass(frozen=True)
class Vec2:
    x: float
    y: float


def P(x, y):  # noqa: N802 - the kernel's own name for it
    return Vec2(float(x), float(y))


@dataclass(frozen=True)
class Line:
    p0: Vec2
    p1: Vec2

    def flatten(self, tol=0.1):
        return [self.p0, self.p1]


@dataclass(frozen=True)
class Bezier:
    p0: Vec2
    c0: Vec2
    c1: Vec2
    p1: Vec2

    def flatten(self, tol=0.1):
        def at(t):
            a, b, c, d = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
            return Vec2(*(a * getattr(self.p0, n) + b * getattr(self.c0, n)
                          + c * getattr(self.c1, n) + d * getattr(self.p1, n) for n in "xy"))
        return [self.p0, *(at(k / 32) for k in range(1, 32)), self.p1]


def curve_through(p0, p1, bulge=0.25, side=1.0):
    dx, dy = p1.x - p0.x, p1.y - p0.y
    if hypot(dx, dy) < EPS:
        raise ValueError("a curve needs two places")
    out = bulge * side * 4 / 3
    return Bezier(p0, *(Vec2(p0.x + dx * t - dy * out, p0.y + dy * t + dx * out)
                        for t in (0.25, 0.75)), p1)
