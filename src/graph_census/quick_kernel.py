"""The drafting kernel's curve flattening, done with bare numbers. Same points, sooner.

A sleeve bent to its armhole measures a curve a hundred times, and the kernel walks a curve
with a new point object at every halving. A sweep drafts each garment a hundred times over,
so nearly all of its time goes there. This does the kernel's own arithmetic, operation for
operation, without the objects. ``install`` first checks that the two agree to the last bit
and refuses to take over when they do not, so it can never decide what a sweep finds.
"""

from __future__ import annotations

import random
from math import hypot


def _apart(px, py, ax, ay, bx, by, least):
    """Distance from a point to a straight piece, as the kernel works it out."""
    dx, dy = bx - ax, by - ay
    size = dx * dx + dy * dy
    if size < least:
        return hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / size))
    return hypot(px - (ax + (bx - ax) * t), py - (ay + (by - ay) * t))


def _walk(out, tol, least, depth, x0, y0, x1, y1, x2, y2, x3, y3):
    if depth >= 16 or max(_apart(x1, y1, x0, y0, x3, y3, least),
                          _apart(x2, y2, x0, y0, x3, y3, least)) <= tol:
        out.append((x3, y3))
        return
    ax, ay = x0 + (x1 - x0) * 0.5, y0 + (y1 - y0) * 0.5
    bx, by = x1 + (x2 - x1) * 0.5, y1 + (y2 - y1) * 0.5
    cx, cy = x2 + (x3 - x2) * 0.5, y2 + (y3 - y2) * 0.5
    dx, dy = ax + (bx - ax) * 0.5, ay + (by - ay) * 0.5
    ex, ey = bx + (cx - bx) * 0.5, by + (cy - by) * 0.5
    mx, my = dx + (ex - dx) * 0.5, dy + (ey - dy) * 0.5
    _walk(out, tol, least, depth + 1, x0, y0, ax, ay, dx, dy, mx, my)
    _walk(out, tol, least, depth + 1, mx, my, ex, ey, cx, cy, x3, y3)


def install() -> bool:
    """Take over the kernel's flattening, if it gives the very same points."""
    from fc import geometry, piece

    slow, slow_length = geometry.Bezier.flatten, piece.Edge.length
    if getattr(slow, "quick", False):
        return True
    least, near = geometry.EPS * geometry.EPS, geometry.EPS
    vec, bezier = geometry.Vec2, geometry.Bezier

    def points(curve, tol):
        out = [(curve.p0.x, curve.p0.y)]
        _walk(out, tol, least, 0, curve.p0.x, curve.p0.y, curve.c0.x, curve.c0.y,
              curve.c1.x, curve.c1.y, curve.p1.x, curve.p1.y)
        return out

    def flatten(self, tol=0.1, _depth=0):
        return [vec(x, y) for x, y in points(self, tol)]

    def length(self, tol=piece.FLATTEN_TOL):
        run = []
        for segment in self.segments:
            found = points(segment, tol) if isinstance(segment, bezier) else \
                [(p.x, p.y) for p in segment.flatten(tol)]
            for x, y in found:
                if not run or hypot(run[-1][0] - x, run[-1][1] - y) >= near:
                    run.append((x, y))
        return sum(hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(run, run[1:]))  # noqa: B905

    rng = random.Random("flatten")
    for _ in range(60):
        size = rng.choice((0.0, 1e-3, 5.0, 300.0))
        p, q, r, s = (vec(rng.uniform(-size, size), rng.uniform(-size, size)) for _ in range(4))
        edge = piece.Edge("tried", [bezier(p, q, r, s), geometry.Line(s, p), bezier(p, s, q, p)])
        for tol in (0.01, 0.1, 0.2, 1.0):
            if any(slow(c, tol) != flatten(c, tol) for c in (edge.segments[0], edge.segments[2])) \
                    or slow_length(edge, tol) != length(edge, tol):
                return False
    flatten.quick = True
    bezier.flatten, piece.Edge.length = flatten, length
    return True


__all__ = ["install"]
