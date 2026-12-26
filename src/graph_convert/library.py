"""What a script does that the engine's library nodes say in one node.

The stand-in ``cadquery`` in ``standin.py`` records the plain calls: outlines, extrusions,
booleans. This adds the calls that end up as a library node (lettering, a sweep along a
bent path, a body given by its faces, parts kept side by side in one print) and the edge
pickers that are objects and not text. It is a layer over the stand-in, so each can grow
without the other.
"""

from __future__ import annotations

import json
import math
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np

from .loops import Many, unfolded
from .shapes import Canvas, Frame, Shape, Wire
from .symbolic import UNWRITTEN, Expr, Num, Unroll, Unsupported, call, constant_value, expr_of

#: Fonts the engine may be asked for, by the family a script names.
FONTS = {"Liberation Sans", "Arial", "DejaVu Sans"}


# ── Lettering a visitor types ─────────────────────────────────────────────────

class Station(NamedTuple):
    """Where a bent bar passes, and its size there."""

    at: tuple
    size: tuple


class Typed:
    """A free-text setting. What a script reads off it is its length, and the text itself."""

    def __init__(self, tracer, name, default, lengths, trim=False, limit=None, instead=None):
        self.t, self.name, self.default, self.lengths = tracer, name, default, lengths
        self.trim, self.limit, self.instead = trim, limit, instead

    def _with(self, **changes):
        out = Typed(self.t, self.name, self.default, self.lengths, self.trim, self.limit,
                    self.instead)
        for key, value in changes.items():
            setattr(out, key, value)
        return out

    def strip(self):
        if self.limit is not None:
            raise Unsupported("trimming a sliced text setting")
        return self._with(trim=True)

    def __getitem__(self, piece):
        if not isinstance(piece, slice) or piece.start not in (None, 0) or piece.step or \
                not isinstance(piece.stop, int) or piece.stop <= 0:
            raise Unsupported("a text slice other than a positive prefix")
        limit = piece.stop if self.limit is None else min(piece.stop, self.limit)
        return self._with(limit=limit)

    def or_else(self, instead):
        if not isinstance(instead, str):
            raise Unsupported("a text setting or something that is not text")
        if not instead or self.instead is not None:
            return self
        if not self.trim or instead != instead.strip() or (
                self.limit is not None and len(instead) > self.limit):
            raise Unsupported("a text fallback with different whitespace or slicing rules")
        return self._with(instead=instead)

    def length(self):
        """How many characters, the blanks at both ends left out."""
        if not self.trim:
            raise Unsupported("a raw text length counts surrounding whitespace")
        count = Num(self.t, self.t.table.variable(self.name, self.lengths))
        if self.instead is not None:
            count = Num(self.t, self.t.table.make(
                "if", (count > 0).e, count.e, self.t.table.num(len(self.instead.strip()))))
        return count if self.limit is None else call(self.t, "min", count, self.limit)

    def truth(self):
        if self.instead is not None:
            return True
        return self.length() > 0

    def __bool__(self):
        return bool(self.truth())

    def __eq__(self, other):
        if other == "":
            return self.length() == 0
        return isinstance(other, Typed) and self.__dict__ == other.__dict__

    def __hash__(self):
        return hash((self.name, self.trim, self.limit, self.instead))

    def __getattr__(self, name):
        raise Unsupported(f"a text setting's {name}")


class Words:
    """The mark in a recorded node where a setting's own text goes."""

    def __init__(self, typed: Typed):
        self.name, self.default = typed.name, typed.default

    def __eq__(self, other):
        return isinstance(other, Words) and self.name == other.name

    def __hash__(self):
        return hash(("Words", self.name))

    def __lt__(self, other):
        return str(self) < str(other)


# ── Points in space ───────────────────────────────────────────────────────────

class Line3:
    """One edge of a wire in space: straight, through one point, or a smooth curve."""

    def __init__(self, kind, points):
        self.kind, self.points = kind, points


class Wire3:
    """Edges in space, end to end."""

    def __init__(self, edges):
        self.edges = edges

    def corners(self):
        if any(e.kind != "line" for e in self.edges):
            raise Unsupported("a face with a curved edge")
        return [e.points[0] for e in self.edges]


def extend(cq: SimpleNamespace, canvas: Canvas) -> SimpleNamespace:  # noqa: C901 - one layer
    c, t = canvas, canvas.t
    Workplane, Solid, Vector = cq.Workplane, cq.Solid, cq.Vector  # noqa: N806
    shape_of = cq.shape_of

    def value(number, at):
        return float(expr_of(t, number).vals[at])

    def here():
        return int(np.argmax(t.mask))

    # ── parts side by side ────────────────────────────────────────────────────
    def group(shapes):
        out = None
        for shape in shapes:
            out = shape if out is None else c.node("group", {}, {"a": out, "b": shape})
        if out is None:
            raise Unsupported("nothing put together")
        return out

    class Assembly(Solid):
        def __init__(self, obj=None, loc=None, name=None, color=None, metadata=None):
            self.members, self.name = [], name
            if obj is not None:
                self.add(obj, loc)

        def add(self, obj, loc=None, name=None, color=None, metadata=None):
            shape = shape_of(obj)
            if loc is not None:
                shape = c.move(shape, loc.frame.ops)
            self.members.append(shape)
            return self

        @property
        def shape(self):
            return group(self.members)

        def toCompound(self):  # noqa: N802 - CadQuery's own names, here and below
            return Solid(self.shape)

    def make_compound(shapes):
        return Solid(group([shape_of(s) for s in shapes]))

    # ── lettering ─────────────────────────────────────────────────────────────
    def text(self, txt, fontsize, distance, cut=True, combine=False, clean=True, font=None,
             fontPath=None, kind="regular", halign="center", valign="center",  # noqa: N803
             **more):
        if (halign, valign) != ("center", "center") or more:
            raise Unsupported("lettering that is not centred")
        name = font or ("Liberation Sans" if fontPath else "Arial")
        if name not in FONTS:
            raise Unsupported(f"the font {name}")
        params = {"size": c.e(fontsize), "depth": c.e(distance), "font": name, "style": str(kind)}
        if isinstance(txt, Typed):
            params["text"] = Words(txt)
            params["trim"] = txt.trim
            if txt.limit is not None:
                params["limit"] = txt.limit
            if txt.instead is not None:
                params["instead"] = txt.instead
        else:
            params["text"], params["trim"] = str(txt), False
            if UNWRITTEN in params["text"]:
                raise Unsupported("a setting written into text")
        return self._solids(c.node("text", params), combine)

    # ── edges and paths ───────────────────────────────────────────────────────
    def points_of(items):
        return [Vector(p) for p in items]

    class Edge:
        makeLine = staticmethod(lambda a, b: Line3("line", points_of((a, b))))  # noqa: N815
        makeThreePointArc = staticmethod(  # noqa: N815
            lambda a, b, d: Line3("arc", points_of((a, b, d))))

        @staticmethod
        def makeSpline(points, tangents=None, periodic=False, parameters=None,  # noqa: N802
                       scale=True, tol=1e-6):
            if tangents or periodic or parameters:
                raise Unsupported("a spline with its own tangents or parameters")
            return Line3("curve", points_of(points))

    class Wires:
        makeHelix = cq.Wire.makeHelix  # noqa: N815

        @staticmethod
        def assembleEdges(edges):  # noqa: N802
            edges = list(edges)
            if not all(isinstance(e, Line3) for e in edges):
                raise Unsupported("a path of something other than edges")
            return Wire3(edges)

        @staticmethod
        def makePolygon(points, forConstruction=False, close=False):  # noqa: N802, N803
            points = points_of(points)
            if same(points[0], points[-1]):
                points = points[:-1]
            elif not close:
                raise Unsupported("an open polygon")
            return Wire3([Line3("line", [a, b]) for a, b in
                          zip(points, [*points[1:], points[0]], strict=True)])

        @staticmethod
        def makeCircle(radius, center, normal):  # noqa: N802
            if [constant_value(c.e(v)) for v in Vector(normal)] != [0, 0, 1]:
                raise Unsupported("a tilted circle")
            x, y, z = Vector(center)
            return Wire("circle", {"r": radius}, x, y).on(Frame(c).shift(0, 0, z))

    def same(a, b):
        return all(c.is_zero(c.num(p) - q) or bool(np.allclose(
            expr_of(t, p).vals[t.mask], expr_of(t, q).vals[t.mask], rtol=0, atol=1e-9))
            for p, q in zip(a, b, strict=True))

    #: For each named plane: which coordinates it draws with, and the one it leaves alone.
    axes = {"XY": (0, 1, 2), "XZ": (0, 2, 1), "YZ": (1, 2, 0)}

    def flat(points):
        """(plane, the coordinate they share, the points drawn on it)."""
        points = [list(p) for p in points]
        for plane, (u, v, off) in axes.items():
            if all(same((p[off],), (points[0][off],)) for p in points):
                return plane, points[0][off], [(p[u], p[v]) for p in points]
        raise Unsupported("a path that bends in two directions")

    def pathed(path):
        """(plane, the shift off it, the first point, the segments) of a path to sweep."""
        if isinstance(path, Wire3):
            plane, off, drawn = flat([p for e in path.edges for p in e.points])
            at, segments = 0, []
            for edge in path.edges:
                pts, at = drawn[at:at + len(edge.points)], at + len(edge.points)
                step = {"to": pts[-1]}
                if edge.kind == "arc":
                    step["via"] = pts[1]
                elif edge.kind == "curve":
                    step["through"] = pts[1:-1]
                segments.append(step)
            shift = [0, 0, 0]
            shift[axes[plane][2]] = off
            return plane, [("t", tuple(shift))], drawn[0], segments
        if isinstance(path, Workplane) and path.path and not isinstance(path.path, Wire3):
            return (path.frame.plane, path.frame.outer, path.path["start"],
                    path.path["segments"])
        raise Unsupported("a sweep along this path")

    def matrix(ops, at):
        """The 4 × 4 matrix of a frame's operations, at one sample setting."""
        out = np.eye(4)
        for op in ops:
            step = np.eye(4)
            if op[0] == "t":
                step[:3, 3] = [value(v, at) for v in op[1]]
            elif op[0] == "p":
                step[:3, :3] = {"XZ": [[1, 0, 0], [0, 0, -1], [0, 1, 0]],
                                "YZ": [[0, 0, 1], [1, 0, 0], [0, 1, 0]]}[op[1]]
            else:
                a, k = math.radians(value(op[2], at)), "xyz".index(op[1])
                i, j = (k + 1) % 3, (k + 2) % 3
                step[i, i] = step[j, j] = math.cos(a)
                step[j, i], step[i, j] = math.sin(a), -math.sin(a)
            out = out @ step
        return out

    plain_start = Workplane.__init__

    def start(self, inPlane="XY", origin=(0, 0, 0), obj=None):  # noqa: N803
        """A workplane may be made round a path, to be swept along."""
        given = obj if obj is not None else inPlane
        if not isinstance(given, Wire3):
            return plain_start(self, inPlane, origin, obj)
        plain_start(self, inPlane if isinstance(inPlane, str) else "XY", origin)
        self.path = given
        return None

    Workplane.__init__ = start
    plain_sweep = Workplane.sweep

    def square_to(self, helix):
        """Round outlines swept along a helix from a plane square to it, or None."""
        wires, size = self.wires, getattr(helix, "size", None)
        if not size or not any(op[0] == "r" for op in self.frame.ops) or len(wires) != 1 \
                or wires[0].kind != "circle" or not c.is_zero(wires[0].x) \
                or not c.is_zero(wires[0].y):
            return None
        for at in np.flatnonzero(t.mask)[:12]:
            radius, pitch = size["radius"].vals[at], size["pitch"].vals[at]
            stands, ahead = matrix(self.frame.ops, at), np.array([0, 2 * math.pi * radius, pitch])
            if not np.allclose(stands[:3, 3], [radius, 0, 0], atol=1e-9) or not np.allclose(
                    stands[:3, 2], ahead / np.linalg.norm(ahead), atol=1e-9):
                return None
        drawn = c.node("profile_circle", {
            "r": c.e(wires[0].data["r"]), "x": size["radius"], "y": c.e(0), "plane": "XZ"})
        return c.node("sweep_helix", {**size, "square": True}, {"profile": drawn})

    def sweep(self, path, multisection=False, sweepAlongWires=None, makeSolid=True,  # noqa: N803
              isFrenet=False, combine=True, clean=True, transition="right",  # noqa: N803
              normal=None, auxSpine=None, **more):  # noqa: N803
        inner = path.path if isinstance(path, Workplane) else path
        if not isinstance(inner, (Wire3, dict)):
            square = None if multisection or not isFrenet else square_to(self, inner)
            if square is not None:
                return self._combine(square, combine)
            return plain_sweep(self, path, multisection, sweepAlongWires, makeSolid, isFrenet,
                               combine, clean)
        if multisection or normal or auxSpine or more or not makeSolid:
            raise Unsupported("a sweep with a second path")
        plane, owed, start, segments = pathed(inner if isinstance(inner, Wire3) else path)
        turned = None
        for at in np.flatnonzero(t.mask)[:12]:
            stands = matrix(self.frame.ops, at)
            base = matrix([*owed, *(() if plane == "XY" else (("p", plane),))], at)
            u, v = value(start[0], at), value(start[1], at)
            after = segments[0]
            du, dv = heading((u, v), after, at)
            ahead = base[:3, 0] * du + base[:3, 1] * dv
            up = base[:3, 2]
            section = np.c_[np.cross(up, ahead), up]
            begin = (base @ [u, v, 0, 1])[:3]
            # The kernel slides a section drawn further along a straight start back to it.
            gap = stands[:3, 3] - begin
            along = gap @ ahead
            straight = 0 if set(after) != {"to"} else math.hypot(
                value(after["to"][0], at) - u, value(after["to"][1], at) - v)
            if not np.allclose(gap, along * ahead, atol=1e-7) or not \
                    -1e-7 <= along <= straight + 1e-7:
                raise Unsupported("a section that is not drawn about the path's start")
            how = section.T @ stands[:3, :2]
            if not np.allclose(np.abs(stands[:3, 2] @ ahead), 1, atol=1e-7):
                raise Unsupported("a section that leans on its path")
            if turned is not None and not np.allclose(turned, how, atol=1e-7):
                raise Unsupported("a section that turns with a setting")
            turned = how
        params = {"path": [{"to": start}, *segments], "plane": plane, "corners": transition,
                  "frenet": bool(isFrenet)}

        def build(profile):
            return c.node("sweep_path", written(params), {"profile": profile})

        out = None
        for outer, holes in self._wires():
            made = [build(respun(w, turned).profile(c, "XY")[0]) for w in (outer, *holes)]
            body = made[0]
            for hole in made[1:]:
                body = c.cut(body, hole)
            out = c.union(out, body)
        return self._combine(c.move(out, owed), combine)

    def heading(start, segment, at):
        def there(p):
            return np.array([value(p[0], at), value(p[1], at)])
        start, to = np.array(start), there(segment["to"])
        if "via" in segment:
            # The tangent at the start of the circle through three points.
            a, b = there(segment["via"]) - start, to - start
            cross = a[0] * b[1] - a[1] * b[0]
            centre = np.array([b[1] * a.dot(a) - a[1] * b.dot(b),
                               a[0] * b.dot(b) - b[0] * a.dot(a)]) / (2 * cross)
            along = np.array([-centre[1], centre[0]])
            along = along if along.dot(a) > 0 else -along
        elif "through" in segment:
            raise Unsupported("a path that starts with a smooth curve")
        else:
            along = to - start
        return along / np.linalg.norm(along)

    def respun(wire, how):
        """The outline in the section's own axes: across the path, and along its normal."""
        if wire.kind == "circle" and c.is_zero(wire.x) and c.is_zero(wire.y):
            return wire
        for turn in range(4):
            a = math.radians(90 * turn)
            if np.allclose(how, [[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]],
                           atol=1e-7):
                quarter = [(1, 0), (0, 1), (-1, 0), (0, -1)][turn]
                break
        else:
            quarter = None
        def turned(p):
            return tuple(c.num(p[0]) * float(round(how[k][0])) +
                         c.num(p[1]) * float(round(how[k][1])) for k in (0, 1))
        if not np.allclose(how, np.round(how), atol=1e-7):
            raise Unsupported("a section turned on its path")
        x, y = turned((wire.x, wire.y))
        if wire.kind == "circle":
            return Wire("circle", wire.data, x, y)
        if wire.kind == "rect" and c.is_zero(wire.angle):
            w, d = wire.data["w"], wire.data["d"]
            w, d = (w, d) if quarter in ((1, 0), (-1, 0)) or abs(how[0][0]) > 0.5 else (d, w)
            return Wire("rect", {"w": w, "d": d}, x, y)
        if wire.kind == "polyline" and c.is_zero(wire.angle):
            return Wire("polyline", {"points": [turned(p) for p in wire.data["points"]]}, x, y)
        if wire.kind == "path" and c.is_zero(wire.angle):
            return Wire("path", {"segments": [
                {k: [turned(q) for q in p] if k == "through" else turned(p)
                 for k, p in s.items()} for s in wire.data["segments"]]}, x, y)
        raise Unsupported(f"a {wire.kind} swept along a path")

    def written(item):
        if isinstance(item, dict):
            return {k: written(v) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [written(v) for v in item]
        return item if isinstance(item, (str, bool)) else c.e(item)

    # ── bodies given by their faces ───────────────────────────────────────────
    class Face3:
        def __init__(self, points):
            self.points = points

        @staticmethod
        def makeFromWires(outer, inner=()):  # noqa: N802
            if isinstance(outer, Wire) and not inner:
                return outer
            if inner or not isinstance(outer, Wire3):
                raise Unsupported("a face with a hole")
            return Face3(outer.corners())

    class Shell3:
        def __init__(self, faces):
            self.faces = faces

        @staticmethod
        def makeShell(faces):  # noqa: N802
            faces = list(faces)
            if not all(isinstance(f, Face3) for f in faces):
                raise Unsupported("a shell of curved faces")
            return Shell3(faces)

    def make_solid(shell):
        if not isinstance(shell, Shell3):
            raise Unsupported("a solid from something other than flat faces")
        return Solid(faceted([f.points for f in shell.faces]))

    def faceted(faces):
        points, keys, out = [], {}, []
        at = np.flatnonzero(t.mask)[:12]

        def number(p):
            spot = np.array([[value(v, k) for v in p] for k in at])
            key = tuple(np.round(spot, 6).ravel() + 0.0)
            if key not in keys:
                keys[key] = len(points)
                points.append([c.e(v) for v in p])
            return keys[key]

        for face in faces:
            out.append([number(p) for p in face])
        return c.node("polyhedron", {"points": points, "faces": out})

    def make_loft(wires, ruled=False):
        """A blend through sections, each flat on a plane of its own height."""
        wires = list(wires)
        if all(isinstance(w, Wire3) and all(e.kind == "line" for e in w.edges) for w in wires) \
                and ruled:
            return Solid(prismatic([w.corners() for w in wires]))
        drawn = [on_plane(w) if isinstance(w, Wire3) else w for w in wires]
        out = Workplane()
        out.wires = drawn
        return Solid(shape_of(out.loft(ruled=ruled)))

    def prismatic(rings):
        """Flat faces between polygons with the same number of corners."""
        closed = same(rings[0][0], rings[-1][0]) and len(rings) > 2 and all(
            same(a, b) for a, b in zip(rings[0], rings[-1], strict=True))
        rings = rings[:-1] if closed else rings
        faces, n = [], len(rings[0])
        if any(len(r) != n for r in rings):
            raise Unsupported("a blend between polygons with different corners")
        for at, near in enumerate(rings):
            if at + 1 == len(rings) and not closed:
                break
            far = rings[(at + 1) % len(rings)]
            for i in range(n):
                k = (i + 1) % n
                corners = [near[i], near[k], far[k], far[i]]
                if level(corners):
                    faces.append(corners)
                else:
                    raise Unsupported("a blend with twisted faces")
        if not closed:
            faces += [list(reversed(rings[0])), rings[-1]]
        return faceted(faces)

    def level(corners):
        for at in np.flatnonzero(t.mask)[:12]:
            p = np.array([[value(v, at) for v in q] for q in corners])
            if abs(np.linalg.det(p[1:] - p[0])) > 1e-6:
                return False
        return True

    def on_plane(wire):
        plane, off, drawn = flat([p for e in wire.edges for p in e.points])
        shift = [0, 0, 0]
        shift[axes[plane][2]] = off
        frame = Frame(c).shift(*shift)
        frame = frame if plane == "XY" else frame.then(("p", plane))
        at, segments, first = 0, [], drawn[0]
        for edge in wire.edges:
            pts, at = drawn[at:at + len(edge.points)], at + len(edge.points)
            segments.append({"to": pts[-1]} if edge.kind == "line" else {
                "via" if edge.kind == "arc" else "through":
                pts[1] if edge.kind == "arc" else pts[1:-1], "to": pts[-1]})
        if all(set(s) == {"to"} for s in segments):
            return Wire("polyline", {"points": [first, *(s["to"] for s in segments[:-1])]}
                        ).on(frame)
        return Wire("path", {"segments": segments}).on(frame)

    def extrude_linear(face, *rest, **more):
        if not isinstance(face, (Wire, Wire3)) or not rest or (len(rest) > 1 and rest[0]) \
                or more:
            raise Unsupported("Solid.extrudeLinear")
        wire = on_plane(face) if isinstance(face, Wire3) else face
        along = Vector(rest[-1])
        if not (c.is_zero(along.x) and c.is_zero(along.y)) or wire.frame.plane != "XY":
            raise Unsupported("an extrusion that is not upright")
        out = Workplane()
        out.frame, out.wires = wire.frame, [wire]
        return Solid(shape_of(out.extrude(along.z, combine=False)))

    # ── twists and scales ─────────────────────────────────────────────────────
    def twist(self, distance, angleDegrees, combine=True, clean=True):  # noqa: N803
        return self._combine(self._sweep(lambda p: c.node(
            "extrude_twist", {"height": c.e(distance), "angle": c.e(angleDegrees)},
            {"profile": p})), combine)

    # ── turning about an axis that moves with a setting ───────────────────────
    def rotated(shape, a, b, angle):
        a, d = Vector(a), Vector(b) - Vector(a)
        if all(constant_value(c.e(v)) is not None for v in d) or \
                sum(not c.is_zero(v) for v in d) == 1:
            return None
        swing = call(t, "atan2", d.y, d.x) * (180 / math.pi)
        lean = call(t, "atan2", call(t, "hypot", d.x, d.y), d.z) * (180 / math.pi)
        frame = (Frame(c).turn("z", swing).turn("y", lean).turn("z", angle)
                 .turn("y", -lean).turn("z", -swing))
        shape = c.translate(shape, *(-c.num(v) for v in a))
        return c.translate(c.move(shape, frame.ops), *a)

    plain_turn, plain_solid_turn = Workplane.rotate, Solid.rotate

    def rotate(self, axisStartPoint, axisEndPoint, angleDegrees):  # noqa: N803
        found = rotated(shape_of(self), axisStartPoint, axisEndPoint, angleDegrees)
        return self._with(found) if found is not None else plain_turn(
            self, axisStartPoint, axisEndPoint, angleDegrees)

    def rotate_solid(self, a, b, angle):
        found = rotated(self.shape, a, b, angle)
        return Solid(found) if found is not None else plain_solid_turn(self, a, b, angle)

    # ── drawing ───────────────────────────────────────────────────────────────
    def radius_arc(self, endPoint, radius, forConstruction=False):  # noqa: N803
        r = c.num(radius)
        x0, y0 = self._at()
        x1, y1 = (c.num(v) for v in tuple(endPoint)[:2])
        half = call(t, "hypot", x1 - x0, y1 - y0) / 2
        rise = abs(r) - call(t, "sqrt", r * r - half * half)
        signs = np.sign(r.e.vals[t.mask])
        if (signs > 0).all() or (signs < 0).all():
            return self.sagittaArc(endPoint, rise if signs[0] > 0 else -rise, forConstruction)
        side = Num(t, t.table.make("if", (r > 0).e, t.table.num(1), t.table.num(-1)))
        return self.sagittaArc(endPoint, rise * side, forConstruction)

    def spline(self, listOfXYTuple, tangents=None, periodic=False,  # noqa: N803
               forConstruction=False, includeCurrent=False, makeWire=False, **more):  # noqa: N803
        points = [tuple(c.num(v) for v in tuple(p)[:2]) for p in listOfXYTuple]
        if tangents or forConstruction or more:
            raise Unsupported("a spline with its own tangents")
        if periodic:
            raise Unsupported("a closed spline")
        start = self._at() if includeCurrent else points.pop(0)
        path = self.path or {"start": start, "segments": []}
        step = {"through": points[:-1], "to": points[-1]}
        return self._next(pen=points[-1], stack=[], picked=None, path={
            "start": path["start"], "segments": [*path["segments"], step]})

    def ellipse_arc(self, x_radius, y_radius, angle1=360, angle2=360, rotation_angle=0, sense=1,
                    forConstruction=False, startAtCurrent=True, makeWire=False):  # noqa: N803
        ends = [constant_value(c.e(v)) for v in (angle1, angle2)]
        if None in ends or rotation_angle or sense != 1 or forConstruction or not startAtCurrent \
                or makeWire or not 0 < ends[1] - ends[0] <= 360:
            raise Unsupported("an ellipse's arc that is not a plain one")
        start = self._at()
        reach = [(c.num(x_radius) * round(math.cos(math.radians(a)), 15),
                  c.num(y_radius) * round(math.sin(math.radians(a)), 15)) for a in ends]
        centre = tuple(c.num(p - q) for p, q in zip(start, reach[0], strict=True))
        to = tuple(c.num(p + q) for p, q in zip(centre, reach[1], strict=True))
        path = self.path or {"start": start, "segments": []}
        step = {"centre": centre, "radii": (c.num(x_radius), c.num(y_radius)), "to": to}
        return self._next(pen=to, stack=[], picked=None, path={
            "start": path["start"], "segments": [*path["segments"], step]})

    def _ahead(self):
        """Which way the pen points at the end of the last segment drawn, as (dx, dy)."""
        segments = (self.path or {}).get("segments") or []
        if not segments:
            raise Unsupported("a tangent arc from nothing")
        last = segments[-1]
        start = segments[-2]["to"] if len(segments) > 1 else self.path["start"]
        x1, y1 = last["to"]
        if "via" not in last and "through" not in last:
            return x1 - start[0], y1 - start[1]
        if "through" in last:
            raise Unsupported("a tangent arc from a smooth curve")
        # The chord's direction turned by the arc's half angle, by reflecting about it.
        ax, ay = start[0] - x1, start[1] - y1
        bx, by = last["via"][0] - x1, last["via"][1] - y1
        cross = ax * by - ay * bx
        cx = (by * (ax * ax + ay * ay) - ay * (bx * bx + by * by)) / (2 * cross)
        cy = (ax * (bx * bx + by * by) - bx * (ax * ax + ay * ay)) / (2 * cross)
        side = 1 if (expr_of(t, cx * by - cy * bx).vals[t.mask] > 0).all() else -1
        return -cy * side, cx * side

    def tangent_arc(self, endpoint, forConstruction=False, relative=True):  # noqa: N803
        x0, y0 = self._at()
        x1, y1 = (c.num(v) for v in tuple(endpoint)[:2])
        dx, dy = (x1, y1) if relative else (x1 - x0, y1 - y0)
        tx, ty = _ahead(self)
        length = call(t, "hypot", tx, ty)
        tx, ty = tx / length, ty / length
        # Centre on the normal at the start, as far from both ends.
        nx, ny = -ty, tx
        reach = (dx * dx + dy * dy) / (2 * (dx * nx + dy * ny))
        cx, cy = nx * reach, ny * reach
        # The middle of the arc: from the centre, along the start's tangent side.
        mx, my = (dx / 2) - cx, (dy / 2) - cy
        away = call(t, "hypot", mx, my)
        r = abs(reach)
        ahead = (tx * mx + ty * my)
        flip = Num(t, t.table.make("if", (ahead >= 0).e, t.table.num(1), t.table.num(-1)))
        via = (x0 + cx + mx / away * r * flip, y0 + cy + my / away * r * flip)
        return self.threePointArc(via, (x0 + dx, y0 + dy), forConstruction)

    # ── picking edges by where they are ───────────────────────────────────────
    class Picker:
        def __init__(self, **params):
            self.params = params

    def by_radius(n, directionMax=True, tolerance=1e-4):  # noqa: N803
        n = n if directionMax else -1 - n
        return Picker(pick="by_radius", rank=c.e(n))

    def nearest(pnt):
        return Picker(pick="nearest", point=[c.e(v) for v in Vector(pnt)])

    def inside(point0, point1, boundingbox=False):
        if boundingbox:
            raise Unsupported("edges wholly inside a box")
        return Picker(pick="inside", point=[c.e(v) for v in Vector(point0)],
                      corner=[c.e(v) for v in Vector(point1)])

    plain_pick, plain_finish = Workplane._pick, Workplane._finish

    def pick(self, kind, selector, tag):
        if not isinstance(selector, Picker):
            out = plain_pick(self, kind, selector, tag)
            if self.__dict__.get("picker"):
                raise Unsupported("picking among edges picked by where they are")
            return out
        if kind != "edges" or tag:
            raise Unsupported(f"{kind} picked by where they are")
        if self.picked and self.picked[0] == "edges":
            out = self._next(picked=self.picked, stack=self.stack)
        else:
            out = plain_pick(self, kind, None, tag)
        out.picker = selector
        return out

    def finish(self, kind, key, size):
        picker = self.__dict__.get("picker")
        if picker is None:
            return plain_finish(self, kind, key, size)
        what, selector, shape, *faces = self.picked
        params = {"edges": selector, key: c.e(size), **picker.params}
        if faces:
            params["faces"] = faces[0]
        if c.trying:
            params["if_possible"] = True
        return self._with(c.node(kind, params, {"shape": shape}))

    # ── a list of points as long as a setting says ────────────────────────────
    def swapped(expr, old, new):
        """``expr`` with ``new`` wherever it reads ``old``."""
        if expr is old:
            return new
        if not expr.loops & old.loops:
            return expr
        return t.table.make(expr.op, *(swapped(a, old, new) if isinstance(a, Expr) else a
                                       for a in expr.args))

    def as_row(items):
        """(count, counter, the numbers of one item as formulas in it) for a whole list."""
        pieces = list(unfolded(items))
        loops = frozenset().union(*(i.loops for _, turns in pieces for _, i in turns))
        if any(len(turns) > 1 for _, turns in pieces) or loops & {
                name for i in t.live for name in i.loops}:
            raise Unroll(loops)
        if len(pieces) == 1:
            (value, ((count, index),)), = pieces
            return count, index, [expr_of(t, v) for v in value]
        one = t.table.num(1)
        ends, total = [], c.num(0)
        for _, turns in pieces:
            total = total + Num(t, turns[0][0] if turns else one)
            ends.append(total)
        site = "row." + ".".join(sorted(loops))
        if site in t.unrolled:
            raise Unroll(loops)
        index = c.loop.index(site, total.e)
        out = None
        for (value, turns), end in reversed(list(zip(pieces, ends, strict=True))):
            here = [expr_of(t, v) for v in value]
            if turns:
                (count, old), = turns
                own = expr_of(t, Num(t, index) - (end - Num(t, count)))
                here = [swapped(v, old, own) for v in here]
            out = here if out is None else [
                t.table.make("if", t.table.make("<", index, end.e), a, b)
                for a, b in zip(here, out, strict=True)]
        return total.e, index, out

    class RowPath(dict):
        """An outline given by a formula, waiting to be closed."""

        def __init__(self, loops, wire):
            super().__init__(row=wire)
            self.loops = loops

        def __missing__(self, _):
            raise Unroll(self.loops)

    def row_wire(self, items, smooth):
        count, index, spot = as_row(items)
        first = [swapped(v, index, t.table.num(0)) for v in spot]
        last = [swapped(v, index, expr_of(t, Num(t, count) - 1)) for v in spot]
        gap = max(np.abs(a.vals - b.vals)[t.mask].max() for a, b in zip(first, last, strict=True))
        if gap < 1e-9:
            count = expr_of(t, Num(t, count) - 1)
        wire = Wire("series", {"count": count, "index": index, "spot": spot, "smooth": smooth})
        return self._next(path=RowPath(index.loops, wire), pen=None, stack=[], picked=None)

    plain_polyline, plain_close = Workplane.polyline, Workplane.close

    def polyline(self, points, forConstruction=False, includeCurrent=False):  # noqa: N803
        if isinstance(points, Many) and not forConstruction and not includeCurrent:
            return row_wire(self, points, False)
        return plain_polyline(self, points, forConstruction, includeCurrent)

    def close(self):
        if isinstance(self.path, RowPath):
            return self._next(wires=[*self.wires, self.path["row"]], path=None, pen=None,
                              stack=[])
        return plain_close(self)

    plain_profile, plain_points = Wire.profile, Wire.points

    def series_profile(self, canvas, plane):
        if self.kind != "series":
            return plain_profile(self, canvas, plane)
        d, turned = self.data, not c.is_zero(self.angle)
        x, y = (0, 0) if turned else (self.x, self.y)
        if turned and plane != "XY":
            raise Unsupported("a turned outline on an upright plane")
        drawn = c.node("profile_series", {
            "count": d["count"], "x": expr_of(t, Num(t, d["spot"][0]) + x),
            "y": expr_of(t, Num(t, d["spot"][1]) + y), "smooth": d["smooth"], "plane": plane},
            turns=d["index"].loops)
        return drawn, [("t", (self.x, self.y, 0)), ("r", "z", self.angle)] if turned else []

    def series_points(self, canvas, at):
        if self.kind != "series":
            return plain_points(self, canvas, at)
        d = self.data
        many = int(d["count"].vals[at])
        spots = [[swapped(v, d["index"], t.table.num(k)).vals[at] for v in d["spot"]]
                 for k in range(0, many, max(1, many // 48))]
        turn = math.radians(value(self.angle, at))
        x, y = np.array(spots, dtype=float).T
        return np.c_[x * math.cos(turn) - y * math.sin(turn) + value(self.x, at),
                     x * math.sin(turn) + y * math.cos(turn) + value(self.y, at)]

    Wire.profile, Wire.points = series_profile, series_points

    # ── a flat bar bent round Z, as the commons' clock springs are drawn ──────
    def bar_corners(radius, degrees, z, wide, high):
        return Station((radius, degrees, z), (wide, high))

    def bent_bar(stations):
        if not isinstance(stations, Many):
            raise Unsupported("a bent bar with few stations")
        pieces = list(unfolded(stations))
        if len(pieces) != 1 or not isinstance(pieces[0][0], Station):
            raise Unsupported("a bent bar of several pieces")
        station, turns = pieces[0]
        if len(turns) != 1:
            raise Unroll(i.loops for _, i in turns)
        (count, index), = turns
        size = [expr_of(t, v) for v in station.size]
        if any(v.loops & index.loops for v in size):
            raise Unsupported("a bent bar that gets thicker")
        radius, angle, z = (expr_of(t, v) for v in station.at)
        return Workplane(obj=Solid(c.node("bent_bar", {
            "count": count, "radius": radius, "angle": angle, "z": z, "wide": size[0],
            "high": size[1]}, turns=index.loops)))

    # ── outlines ──────────────────────────────────────────────────────────────
    class Outlines(list):
        """The outlines waiting on a workplane, which a script also calls as ``wires()``."""

        owner = None

        def __call__(self, selector=None, tag=None):
            if selector or tag:
                raise Unsupported("picking one outline of several")
            return self.owner

    def outlines(self):
        out = Outlines(self.__dict__.get("drawn", ()))
        out.owner = self
        return out

    def keep_outlines(self, wires):
        self.__dict__["drawn"] = wires

    plain_val = Workplane.val

    def val(self):
        if len(self.wires) == 1 and not self.picked and not any(
                isinstance(s, Shape) for s in self.stack):
            wire = self.wires[0]
            return wire if wire.frame is not None else wire.on(self.frame)
        return plain_val(self)

    plain_add = Workplane.add

    def add(self, obj):
        if isinstance(obj, Workplane) and obj.wires and not obj.stack:
            return self._next(wires=[*self.wires, *obj.wires])
        return plain_add(self, obj)

    def mitred(points, d):
        """The corners of a straight-sided outline, each side moved out by ``d``."""
        spots = np.array([[expr_of(t, v).vals[t.mask] for v in p] for p in points])
        x, y = spots[:, 0], spots[:, 1]
        turn = np.sign((x * np.roll(y, -1, 0) - y * np.roll(x, -1, 0)).sum(0))
        if len(set(turn)) != 1:
            raise Unsupported("an offset outline that turns over")
        out, sides = [], []
        for a, b in zip(points, [*points[1:], points[0]], strict=True):
            dx, dy = c.num(b[0]) - a[0], c.num(b[1]) - a[1]
            long = call(t, "hypot", dx, dy)
            sides.append((dy / long * float(turn[0]), dx / long * -float(turn[0])))
        for at, (px, py) in enumerate(points):
            (ax, ay), (bx, by) = sides[at - 1], sides[at]
            reach = d / (ax * bx + ay * by + 1)
            out.append((c.num(px) + (ax + bx) * reach, c.num(py) + (ay + by) * reach))
        return out

    def offset2d(self, d, kind="arc", forConstruction=False):  # noqa: N803
        d, out = c.num(d), []
        inward = (d.e.vals[t.mask] <= 0).all()
        for wire in self.wires:
            data = dict(wire.data)
            if wire.kind == "circle":
                data["r"] = c.num(data["r"]) + d
            elif wire.kind == "rect" and (inward or kind == "intersection"):
                data = {k: c.num(v) + d * 2 for k, v in data.items()}
            elif wire.kind == "polygon" and (inward or kind == "intersection"):
                data["diameter"] = c.num(data["diameter"]) + d * (
                    2 / math.cos(math.pi / data["sides"]))
            elif wire.kind == "polyline" and kind == "intersection":
                data["points"] = mitred(data["points"], d)
            else:
                raise Unsupported(f"an offset {wire.kind}")
            out.append(Wire(wire.kind, data, wire.x, wire.y, wire.angle).on(wire.frame))
        return self._next(wires=out)

    class Sketch:
        """One plain outline, its corners rounded or not."""

        def __init__(self, kind=None, data=None, rounded=0, at=(0, 0, 0)):
            self.kind, self.data, self.rounded, self.at = kind, data, rounded, at

        def rect(self, w, h, angle=0, mode="a", tag=None):
            if self.kind or angle or mode != "a":
                raise Unsupported("a sketch of several outlines")
            return Sketch("rect", {"w": w, "d": h})

        def circle(self, r, mode="a", tag=None):
            if self.kind or mode != "a":
                raise Unsupported("a sketch of several outlines")
            return Sketch("circle", {"r": r})

        def vertices(self, s=None, tag=None):
            if s:
                raise Unsupported("one corner of a sketch")
            return self

        def fillet(self, d):
            if self.kind != "rect":
                raise Unsupported("a rounded sketch that is not a rectangle")
            return Sketch(self.kind, self.data, d, self.at)

        def moved(self, *where):
            return Sketch(self.kind, self.data, self.rounded, placed(self.at, *where))

        @property
        def _faces(self):
            return OneFace(self)

        def reset(self):
            return self

        clean = reset

        def __getattr__(self, name):
            raise Unsupported(f"Sketch.{name}")

        def wire(self):
            if self.kind != "rect" or c.is_zero(self.rounded):
                return Wire(self.kind, self.data)
            return rounded_rect(self.data["w"], self.data["d"], self.rounded)

        def outline(self):
            return self.wire().on(Frame(c).shift(*self.at))

    def placed(at, where, *more):
        if more or any(op[0] != "t" for op in where.frame.ops):
            raise Unsupported("a turned sketch")
        for op in where.frame.ops:
            at = [c.num(a) + b for a, b in zip(at, op[1], strict=True)]
        return at

    def shifted(self, vec):
        """An outline carried along in space, as a script does before a blend."""
        if self.frame is None or any(op[0] != "t" for op in self.frame.ops):
            raise Unsupported("moving an outline on a turned plane")
        return self.on(self.frame.shift(*Vector(vec)))

    Wire.translate = shifted

    class OneFace:
        """The one face of a sketch, asked for its outline."""

        def __init__(self, sketch):
            self.sketch = sketch

        def Faces(self):  # noqa: N802
            return [self]

        def Wires(self):  # noqa: N802
            return [self.outerWire()]

        def outerWire(self):  # noqa: N802
            return self.sketch.outline()

    def rounded_rect(w, d, r):
        x, y, r = c.num(w) / 2, c.num(d) / 2, c.num(r)
        k = r * (1 - math.sqrt(0.5))
        segments = []
        for sx, sy, flip in ((1, -1, 0), (1, 1, 1), (-1, 1, 0), (-1, -1, 1)):
            a, b = ((x - r) * sx, y * sy), (x * sx, (y - r) * sy)
            a, b = (b, a) if flip else (a, b)
            segments += [{"to": a}, {"via": ((x - k) * sx, (y - k) * sy), "to": b}]
        return Wire("path", {"segments": segments})

    def place_sketch(self, *sketches):
        if len(sketches) > 1:
            return self._next(wires=[s.wire().on(self.frame.shift(*s.at)) for s in sketches],
                              stack=[], picked=None)
        wires = [s.wire().on(self.frame.shift(*s.at)) for s in sketches]
        return self._next(wires=[*self.wires, *wires], stack=[], picked=None)

    # ── how far a shape reaches, whatever way it leans ────────────────────────
    def support(shape, way):
        """How far the shape goes in direction ``way``: the largest of point · way."""
        kind, p = shape.type, {k: (Num(t, v) if hasattr(v, "vals") else v)
                               for k, v in shape.params.items()}
        x, y, z = way
        inputs = shape.inputs

        def flat_length():
            if c.is_zero(x):
                return abs(c.num(y))
            return abs(c.num(x)) if c.is_zero(y) else call(t, "hypot", x, y)

        if kind == "box":
            return abs(x * p["w"]) / 2 + abs(y * p["d"]) / 2 + abs(z * p["h"]) / 2
        if kind == "sphere":
            return p["r"]
        if kind == "cylinder":
            return flat_length() * p["r"] + abs(z * p["h"]) / 2
        if kind == "cone":
            up = z * p["h"] / 2
            return call(t, "max", flat_length() * p["r1"] - up, flat_length() * p["r2"] + up)
        if kind == "torus":
            return flat_length() * p["major"] + p["minor"]
        if kind == "translate":
            return support(inputs["shape"], way) + x * p["x"] + y * p["y"] + z * p["z"]
        if kind == "reflect":
            off = {"XY": 2, "XZ": 1, "YZ": 0}[p["plane"]]
            return support(inputs["shape"], tuple(-v if k == off else v
                                                  for k, v in enumerate(way)))
        if kind == "rotate":
            k = "xyz".index(p["axis"])
            i, j = (k + 1) % 3, (k + 2) % 3
            angle = constant_value(shape.params["angle"])
            if angle is None:
                rad = p["angle"] * (math.pi / 180)
                cos, sin = call(t, "cos", rad), call(t, "sin", rad)
            else:
                cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
                cos, sin = (round(v) if abs(v - round(v)) < 1e-12 else v for v in (cos, sin))
            turned = list(way)
            turned[i] = c.num(way[i]) * cos + c.num(way[j]) * sin
            turned[j] = c.num(way[j]) * cos - c.num(way[i]) * sin
            return support(inputs["shape"], turned)
        if kind == "scale":
            return support(inputs["shape"], way) * p["factor"]
        if kind in ("union", "group"):
            return call(t, "max", support(inputs["a"], way), support(inputs["b"], way))
        if kind in ("cut", "intersect"):
            return support(inputs["a"], way)
        if kind in ("fillet", "chamfer", "require", "shell"):
            return support(inputs["shape"], way)
        if kind == "select":
            return Num(t, t.table.make("if", shape.params["when"], *(
                c.e(support(inputs[k], way)) for k in ("if_true", "if_false"))))
        if kind in ("extrude", "extrude_twist"):
            drawn = inputs["profile"]
            plane = drawn.params["plane"]
            u, v, off = axes[plane]
            along = c.num(way[off]) * p["height"] * (-1 if plane == "XZ" else 1)
            if kind == "extrude_twist":
                raise Unsupported("the extent of a twisted shape")
            return outline_support(drawn, way[u], way[v]) + call(t, "max", along, 0)
        if kind == "loft":
            best, up, drawn = None, c.num(0), inputs["profile"]
            stack = []
            while drawn.type == "profile_stack":
                stack.append((drawn.inputs["upper"], Num(t, drawn.params["height"])))
                drawn = drawn.inputs["lower"]
            plane = drawn.params["plane"]
            u, v, off = axes[plane]
            for outline, step in [(drawn, 0), *reversed(stack)]:
                up = up if c.is_zero(step) else c.num(step)
                here_up = way[off] * up * (-1 if plane == "XZ" else 1)
                far = outline_support(outline, way[u], way[v]) + here_up
                best = far if best is None else call(t, "max", best, far)
            return best
        if kind == "revolve" and constant_value(shape.params["angle"]) == 360:
            drawn = inputs["profile"]
            u, v, _ = axes[drawn.params["plane"]]
            k = "xyz".index(shape.params["axis"])
            i, j = (n for n in range(3) if n != k)
            out = call(t, "hypot", way[i], way[j]) if not c.is_zero(way[i]) and \
                not c.is_zero(way[j]) else abs(c.num(way[j] if c.is_zero(way[i]) else way[i]))
            pair = (way[k], out) if k == u else (out, way[k])
            other = (way[k], -out) if k == u else (-out, way[k])
            return call(t, "max", outline_support(drawn, *pair), outline_support(drawn, *other))
        if kind == "polyhedron":
            best = None
            for q in shape.params["points"]:
                far = sum((Num(t, a) * b for a, b in zip(q, way, strict=True)), c.num(0))
                best = far if best is None else call(t, "max", best, far)
            return best
        raise Unsupported(f"the extent of a {kind}")

    def outline_support(drawn, u, v):
        kind, p = drawn.type, {k: (Num(t, q) if hasattr(q, "vals") else q)
                               for k, q in drawn.params.items()}
        off = c.num(0) if kind in ("profile_polyline", "profile_path") else (
            p.get("x", 0) * c.num(u) + p.get("y", 0) * c.num(v))
        if c.is_zero(u) and c.is_zero(v):
            return c.num(0)

        def length(a, b):
            if c.is_zero(a):
                return abs(c.num(b))
            return abs(c.num(a)) if c.is_zero(b) else call(t, "hypot", a, b)

        def turned():
            angle = constant_value(drawn.params["angle"])
            if angle is None:
                rad = p["angle"] * (math.pi / 180)
                cos, sin = call(t, "cos", rad), call(t, "sin", rad)
            else:
                cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
                cos, sin = (round(q) if abs(q - round(q)) < 1e-12 else q for q in (cos, sin))
            return c.num(u) * cos + c.num(v) * sin, c.num(v) * cos - c.num(u) * sin

        if kind == "profile_circle":
            return off + length(u, v) * p["r"]
        if kind == "profile_rect":
            return off + abs(c.num(u) * p["w"]) / 2 + abs(c.num(v) * p["d"]) / 2
        if kind == "profile_ellipse":
            a, b = turned()
            return off + length(a * p["rx"], b * p["ry"])
        if kind == "profile_slot":
            a, _ = turned()
            return off + abs(a) * (p["length"] - p["width"]) / 2 + length(u, v) * p["width"] / 2
        if kind == "profile_polygon":
            sides = constant_value(drawn.params["sides"])
            if sides is None:
                raise Unsupported("the extent of a polygon whose sides are a setting")
            best = None
            for k in range(int(sides)):
                a = 2 * math.pi * k / sides
                cos, sin = (round(q, 15) for q in (math.cos(a), math.sin(a)))
                far = (c.num(u) * cos + c.num(v) * sin) * p["diameter"] / 2
                best = far if best is None else call(t, "max", best, far)
            return off + best
        points = drawn.params.get("points")
        if points is None:
            points, last = [], None
            segments = drawn.params["segments"]
            last = segments[-1]["to"]
            for s in segments:
                if "through" in s:
                    raise Unsupported("the extent of a smooth curve")
                points.append(s["to"])
                if "via" in s:
                    points += arc_extreme(last, s["via"], s["to"], u, v)
                last = s["to"]
        best = None
        for q in points:
            far = Num(t, q[0]) * u + Num(t, q[1]) * v if hasattr(q[0], "vals") else \
                q[0] * u + q[1] * v
            best = far if best is None else call(t, "max", best, far)
        return best

    def arc_extreme(a, b, d, u, v):
        """The point of an arc that lies furthest along (u, v), when that is not an end."""
        (ax, ay), (bx, by), (dx, dy) = ((Num(t, q[0]), Num(t, q[1])) for q in (a, b, d))
        bx, by, dx, dy = bx - ax, by - ay, dx - ax, dy - ay
        cross = (bx * dy - by * dx) * 2
        bb, dd = bx * bx + by * by, dx * dx + dy * dy
        cx, cy = (dy * bb - by * dd) / cross, (bx * dd - dx * bb) / cross
        r, long = call(t, "hypot", cx, cy), call(t, "hypot", u, v)
        px, py = cx + r * u / long, cy + r * v / long
        # On the arc exactly when it lies on the same side of the chord as the middle point.
        side = ((dx * py - dy * px) * (dx * by - dy * bx)).e.vals[t.mask]
        if (side <= 1e-12).all():
            return []
        if (side >= -1e-12).all():
            return [(px + ax, py + ay)]
        raise Unsupported("the extent of an arc that changes sides")

    plain_reach = c.reach

    def reach(shape, axis):
        try:
            return plain_reach(shape, axis)
        except Unsupported:
            way = [0, 0, 0]
            way[axis] = 1
            high = support(shape, [c.num(v) for v in way])
            way[axis] = -1
            return -support(shape, [c.num(v) for v in way]), high

    c.reach = reach

    # ── planes that lean with a setting ───────────────────────────────────────
    BasePlane, plain_plane = cq.Plane, cq.Plane.__init__  # noqa: N806

    def leaning(self, origin=(0, 0, 0), xDir=None, normal=(0, 0, 1)):  # noqa: N803
        z = [c.num(v) for v in Vector(normal)]
        x = None if xDir is None else [c.num(v) for v in Vector(xDir)]
        steady = [direction(v) for v in (z, x) if v is not None]
        if all(d is not None for d in steady):
            return plain_plane(self, origin, tuple(steady[1]) if x else None, tuple(steady[0]))
        if x is None:
            raise Unsupported("a leaning plane with no x direction")
        zl = call(t, "sqrt", sum((v * v for v in z), c.num(0)))
        z = [v / zl for v in z]
        dot = sum((a * b for a, b in zip(x, z, strict=True)), c.num(0))
        x = [a - b * dot for a, b in zip(x, z, strict=True)]
        y = (z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0])
        level_z = np.hypot(z[0].e.vals, z[1].e.vals)[t.mask]
        if (level_z < 1e-9).any():
            raise Unsupported("a plane that leans only at some settings")
        deg = 180 / math.pi
        first = call(t, "atan2", z[1], z[0]) * deg
        lean = call(t, "atan2", call(t, "hypot", z[0], z[1]), z[2]) * deg
        last = call(t, "atan2", y[2], -x[2]) * deg
        self.frame = Frame(c).shift(*Vector(origin)).turn("z", first).turn("y", lean).turn(
            "z", last)

    def direction(v):
        """The one direction a vector points in at every setting, or None."""
        found = [constant_value(c.e(q)) for q in v]
        if None not in found:
            return found
        rows = np.array([expr_of(t, q).vals[t.mask] for q in v]).T
        rows = rows / np.linalg.norm(rows, axis=1, keepdims=True)
        if not np.allclose(rows, rows[0], rtol=0, atol=1e-12):
            return None
        return [0.0 if abs(q) < 1e-13 else float(q) for q in rows[0]]

    BasePlane.__init__ = leaning

    def carried(ops, spot, shifts=True):
        """A point (or, without ``shifts``, a direction) of a frame as it stands in the world."""
        x, y, z = (c.num(v) for v in spot)
        for op in reversed(ops):
            if op[0] == "t":
                if shifts:
                    x, y, z = (c.num(a) + b for a, b in zip((x, y, z), op[1], strict=True))
            elif op[0] == "p":
                x, y, z = (x, -z, y) if op[1] == "XZ" else (z, x, y)
            else:
                turn = "xyz".index(op[1])
                spun = [x, y, z]
                one, two = (turn + 1) % 3, (turn + 2) % 3
                plain = constant_value(c.e(op[2]))
                if plain is not None and plain % 90 == 0:
                    cos, sin = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(plain // 90) % 4]
                else:
                    around = c.num(op[2]) * (math.pi / 180)
                    cos, sin = call(t, "cos", around), call(t, "sin", around)
                p, q = spun[one], spun[two]
                spun[one], spun[two] = p * cos - q * sin, p * sin + q * cos
                x, y, z = (c.num(v) for v in spun)
        return Vector(x, y, z)

    BasePlane.toWorldCoords = lambda self, spot: carried(
        self.frame.ops, (*tuple(spot), 0)[:3])
    for _name, _way in (("xDir", (1, 0, 0)), ("yDir", (0, 1, 0)), ("zDir", (0, 0, 1))):
        setattr(BasePlane, _name, property(
            lambda self, _way=_way: carried(self.frame.ops, _way, shifts=False)))

    # ── putting it together ───────────────────────────────────────────────────
    for name, made in {"text": text, "sweep": sweep, "twistExtrude": twist, "rotate": rotate,
                       "radiusArc": radius_arc, "spline": spline, "_pick": pick,
                       "ellipseArc": ellipse_arc,
                       "tangentArcPoint": tangent_arc, "_finish": finish}.items():
        setattr(Workplane, name, made)
    Workplane.wires = property(outlines, keep_outlines)
    Workplane.add, Workplane.offset2D, Workplane.placeSketch = add, offset2d, place_sketch
    Workplane.toPending, Workplane.val = lambda self: self, val
    Workplane.polyline, Workplane.close = polyline, close
    cq.known = {"bar_corners": bar_corners, "bent_bar": bent_bar}
    cq.Sketch = Sketch
    Solid.rotate = rotate_solid
    Solid.scale = lambda self, factor: Solid(
        c.node("scale", {"factor": c.e(factor)}, {"shape": self.shape}))
    Solid.moved = Solid.located = lambda self, loc: Solid(c.move(self.shape, loc.frame.ops))
    Solid.toCompound = lambda self: self
    Solid.makeSolid = staticmethod(make_solid)
    Solid.makeLoft = staticmethod(make_loft)
    Solid.extrudeLinear = staticmethod(extrude_linear)
    cq.Compound.makeCompound = staticmethod(make_compound)
    cq.Assembly, cq.Edge, cq.Wire, cq.Face, cq.Shell = Assembly, Edge, Wires, Face3, Shell3
    cq.Color = lambda *_, **__: None
    cq.RadiusNthSelector, cq.NearestToPointSelector, cq.BoxSelector = by_radius, nearest, inside
    cq.selectors = SimpleNamespace(RadiusNthSelector=by_radius, NearestToPointSelector=nearest,
                                   BoxSelector=inside)
    cq.exporters = SimpleNamespace(export=lambda *_, **__: None)
    cq.group = group
    return cq


# ── What a script finds around it ─────────────────────────────────────────────

def surround(environment: dict, settings: dict, part: str) -> dict:
    """The names a script run as a program reads: its arguments, ``json`` and ``len``."""
    given = {k: v for k, v in settings.items() if not k.startswith("__")}
    given["target_part"] = part

    class Parser:
        def __init__(self, *_, **__):
            pass

        def add_argument(self, *_, **__):
            return None

        def parse_args(self, *_, **__):
            return SimpleNamespace(params="{}", out="")

        def parse_known_args(self, *_, **__):
            return self.parse_args(), []

    built = environment["__builtins__"]
    load, plain_len = built["__import__"], built["len"]

    def imported(name, *args, **kwargs):
        if name == "argparse":
            return SimpleNamespace(ArgumentParser=Parser)
        if name == "json":
            return SimpleNamespace(loads=lambda *_, **__: dict(given), dumps=json.dumps)
        if name.split(".")[0] == "cadquery" and "." in name:
            return environment["cq"].selectors if name.endswith("selectors") \
                else environment["cq"]
        return load(name, *args, **kwargs)

    def length(item):
        return item.length() if isinstance(item, Typed) else plain_len(item)

    built["__import__"], built["len"] = imported, length
    environment["__name__"] = "__main__"
    for name, stand_in in environment["cq"].known.items():
        environment[f"__known_{name}__"] = stand_in
    return environment


def outcome(environment: dict):
    """The body a run leaves behind, found the way the renderer finds it."""
    cq = environment["cq"]
    kinds = (cq.Workplane, cq.Solid)
    for name in ("result", "assembly", "part", "show_object"):
        if isinstance(environment.get(name), kinds):
            return environment[name]
    for value in reversed(list(environment.values())):
        if isinstance(value, kinds):
            return value
    return None


__all__ = ["Shape", "Typed", "Words", "extend", "outcome", "surround"]
