"""A ``cadquery`` that records instead of building."""

from __future__ import annotations

from types import SimpleNamespace

from .loops import Leftover, Many, is_loop, unfolded, unrolled
from .shapes import Canvas, Frame, Shape, Wire, named_frame, nested
from .symbolic import Num, Unsupported, call, constant_value

_FACES = {">Z": ((), 2, 1), "<Z": ((("r", "x", 180),), 2, 0),
          ">X": ((("p", "YZ"),), 0, 1), "<X": ((("r", "z", 180), ("p", "YZ")), 0, 0),
          "<Y": ((("p", "XZ"),), 1, 0), ">Y": ((("r", "z", 180), ("p", "XZ")), 1, 1)}


class Spot(tuple):
    """(x, y, turn) on a workplane, and the loops it stands in from the outermost."""

    turns = ()

    @classmethod
    def of(cls, x, y, turn=0, turns=()):
        out = cls((x, y, turn))
        out.turns = turns
        return out


class Vector:
    def __init__(self, *args):
        if len(args) == 1:
            args = args[0].toTuple() if isinstance(args[0], Vector) else tuple(args[0])
        self.x, self.y, self.z = (*args, 0.0, 0.0, 0.0)[:3]

    def toTuple(self):  # noqa: N802 - CadQuery's own name
        return (self.x, self.y, self.z)

    def __iter__(self):
        return iter(self.toTuple())

    def __add__(self, o):
        return Vector(*(a + b for a, b in zip(self, Vector(o), strict=True)))

    def __sub__(self, o):
        return Vector(*(a - b for a, b in zip(self, Vector(o), strict=True)))

    def __mul__(self, k):
        return Vector(*(a * k for a in self))

    __rmul__ = __mul__
    add, sub, multiply = __add__, __sub__, __mul__

    def __neg__(self):
        return self * -1

    def dot(self, o):
        return self.x * o.x + self.y * o.y + self.z * o.z

    def cross(self, o):
        return Vector(self.y * o.z - self.z * o.y, self.z * o.x - self.x * o.z,
                      self.x * o.y - self.y * o.x)

    @property
    def Length(self):  # noqa: N802
        total = self.dot(self)
        return call(total.t, "sqrt", total) if isinstance(total, Num) else total ** 0.5

    def normalized(self):
        return self * (1 / self.Length)


def make_cadquery(canvas: Canvas) -> SimpleNamespace:  # noqa: C901 - one stand-in, one scope
    c = canvas

    class Solid:
        """What ``.val()`` hands back: a shape a script may pass around, not measure."""

        def __init__(self, shape):
            self.shape = shape

        def __getattr__(self, name):
            raise Unsupported(f"Shape.{name}")

        def translate(self, v):
            return Solid(c.translate(self.shape, *Vector(v)))

        moved_by = translate

        def rotate(self, a, b, angle):
            return Solid(_rotate(self.shape, a, b, angle))

        def mirror(self, plane="XY", base=(0, 0, 0)):
            return Solid(_mirror(self.shape, plane, base))

        def cut(self, *others, **_):
            shape = self.shape
            for other in others:
                shape = c.cut(shape, _shape(other))
            return Solid(shape)

        def fuse(self, *others, **_):
            shape = self.shape
            for other in others:
                shape = c.union(shape, _shape(other))
            return Solid(shape)

        def intersect(self, other, **_):
            return Solid(c.node("intersect", {}, {"a": self.shape, "b": _shape(other)}))

        def clean(self):
            return self

        def copy(self, *_):
            return self

        def isValid(self):  # noqa: N802
            return True

        def Solids(self):  # noqa: N802
            return [self]

        def BoundingBox(self, *_):  # noqa: N802
            return _bounds(self.shape)

        @staticmethod
        def makeBox(length, width, height, pnt=(0, 0, 0), dir=(0, 0, 1)):  # noqa: N802, A002
            shape = c.node("box", {"w": c.e(length), "d": c.e(width), "h": c.e(height)})
            half = [c.num(v) / 2 for v in (length, width, height)]
            return Solid(c.move(shape, _aim(pnt, dir).shift(*half).ops))

        @staticmethod
        def makeCylinder(radius, height, pnt=(0, 0, 0), dir=(0, 0, 1), angle=360):  # noqa: N802, A002
            _whole(angle)
            shape = c.node("cylinder", {"r": c.e(radius), "h": c.e(height)})
            return Solid(c.move(shape, _aim(pnt, dir).shift(0, 0, c.num(height) / 2).ops))

        @staticmethod
        def makeCone(r1, r2, height, pnt=(0, 0, 0), dir=(0, 0, 1), angle=360):  # noqa: N802, A002
            _whole(angle)
            shape = c.node("cone", {"r1": c.e(r1), "r2": c.e(r2), "h": c.e(height)})
            return Solid(c.move(shape, _aim(pnt, dir).shift(0, 0, c.num(height) / 2).ops))

        @staticmethod
        def makeTorus(r1, r2, pnt=(0, 0, 0), dir=(0, 0, 1), a1=0, a2=360, a3=360):  # noqa: N802, A002
            if (a1, a2, a3) not in ((0, 360, 360), (0, 0, 360)):
                raise Unsupported("part of a torus")
            shape = c.node("torus", {"major": c.e(r1), "minor": c.e(r2)})
            return Solid(c.move(shape, _aim(pnt, dir).ops))

        @staticmethod
        def makeSphere(radius, pnt=(0, 0, 0), dir=(0, 0, 1), a1=0, a2=90, a3=360):  # noqa: N802, A002
            if (a1, a2, a3) != (-90, 90, 360):
                raise Unsupported("part of a sphere")
            return Solid(c.move(c.node("sphere", {"r": c.e(radius)}), _aim(pnt, dir).ops))

    class Compound(Solid):
        @staticmethod
        def makeCompound(shapes):  # noqa: N802
            shape = None
            for item, turns in unfolded(shapes):
                shape = c.group(shape, _again(_shape(item), turns, joined=False))
            if shape is None:
                raise Unsupported("an empty compound")
            return Solid(shape)

    class Helix:
        """``Wire.makeHelix``: the one path a sweep follows here."""

        def __init__(self, pitch, height, radius, center=(0, 0, 0), dir=(0, 0, 1),  # noqa: A002
                     angle=360, lefthand=False):
            if not all(c.is_zero(v) for v in Vector(center)) or angle != 360 or \
                    [constant_value(c.e(v)) for v in Vector(dir)] != [0, 0, 1]:
                raise Unsupported("a helix off the Z axis")
            self.size = {"pitch": c.e(pitch), "height": c.e(height), "radius": c.e(radius),
                         "left_handed": bool(lefthand)}

        def __getattr__(self, name):
            raise Unsupported(f"a helix's {name}")

    class Missing:
        def __init__(self, name):
            self.name = name

        def __call__(self, *_, **__):
            raise Unsupported(self.name)

        def __getattr__(self, name):
            raise Unsupported(f"{self.name}.{name}")

    class Location:
        def __init__(self, *args):
            if args and isinstance(args[0], Plane):
                self.frame = args[0].frame
                return
            self.frame = Frame(c).shift(*Vector(args[0])) if args else Frame(c)
            if len(args) == 3:
                self.frame = _along(self.frame, args[1], args[2])
            elif len(args) == 2:
                raise Unsupported("Location with two arguments")

        def __mul__(self, other):
            frame = self.frame
            for op in other.frame.ops:
                frame = frame.then(op)
            out = Location()
            out.frame = frame
            return out

    class Plane:
        def __init__(self, origin=(0, 0, 0), xDir=None, normal=(0, 0, 1)):  # noqa: N803
            z = [c.plain(v, "a plane's normal") for v in Vector(normal)]
            if xDir is None:
                self.frame = _aim(origin, z, workplane=True)
                return
            x = [c.plain(v, "a plane's x direction") for v in Vector(xDir)]
            self.frame = _basis(Frame(c).shift(*Vector(origin)), x, z)

        @staticmethod
        def named(name, origin=(0, 0, 0)):
            out = Plane()
            out.frame = named_frame(c, name, Vector(origin))
            return out

    for _name in ("XY", "XZ", "YZ", "ZX", "ZY", "YX"):
        setattr(Plane, _name, staticmethod(
            lambda origin=(0, 0, 0), _name=_name: Plane.named(_name, origin)))

    # ── helpers ───────────────────────────────────────────────────────────────
    def _whole(angle):
        if constant_value(c.e(angle)) != 360:
            raise Unsupported("part of a turn")

    def _shape(item) -> Shape:
        if isinstance(item, Workplane):
            if item.picked:
                raise Unsupported("a face or an edge used as a shape")
            shapes = [s for s in item.stack if isinstance(s, Shape)]
            if not shapes:
                if item.solid is None:
                    raise Unsupported("a workplane with no solid used as a shape")
                return item.solid
            shape = None
            for s in shapes:
                shape = c.group(shape, s)
            return shape
        if isinstance(item, Solid):
            return item.shape
        if isinstance(item, (Leftover, Many)):
            item._unroll()
        raise Unsupported(f"a {type(item).__name__} used as a shape")

    def _again(shape, turns, joined=True):
        """``shape`` once for every pass of the loops it stands in."""
        for turn in reversed(turns):
            again = c.loop.repeat if joined else c.loop.apart
            shape = again(shape, *turn) if is_loop(turn) else c.maybe(shape, turn[0])
        return shape

    def _along(frame, direction, angle):
        """``frame`` turned by ``angle`` about a direction through its origin."""
        import math

        d = [c.plain(v, "a turning axis") for v in Vector(direction)]
        length = math.sqrt(sum(v * v for v in d))
        d = [v / length for v in d]
        for axis, v in zip("xyz", d, strict=True):
            if abs(abs(v) - 1) < 1e-12:
                return frame.turn(axis, c.num(angle) if v > 0 else -c.num(angle))
        lean = math.degrees(math.acos(max(-1, min(1, d[2]))))
        swing = math.degrees(math.atan2(d[1], d[0]))
        return (frame.turn("z", swing).turn("y", lean).turn("z", angle)
                .turn("y", -lean).turn("z", -swing))

    def _aim(origin, direction, workplane=False):
        """A frame at ``origin`` whose z is ``direction``."""
        import math

        d = [c.plain(v, "a direction") for v in Vector(direction)]
        frame = Frame(c).shift(*Vector(origin))
        length = math.sqrt(sum(v * v for v in d))
        d = [v / length for v in d]
        if abs(d[2] - 1) < 1e-12:
            return frame
        if abs(d[2] + 1) < 1e-12:
            return frame.turn("x", 180)
        if workplane:
            return _basis(frame, (-d[1], d[0], 0), d)
        lean = math.degrees(math.acos(max(-1, min(1, d[2]))))
        return frame.turn("z", math.degrees(math.atan2(d[1], d[0]))).turn("y", lean)

    def _basis(frame, x, z):
        import numpy as np

        z = np.array(z, float) / np.linalg.norm(z)
        x = np.array(x, float)
        x = x - z * x.dot(z)
        x = x / np.linalg.norm(x)
        m = np.c_[x, np.cross(z, x), z]
        for name, rows in (("XY", np.eye(3)),
                           ("XZ", np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]])),
                           ("YZ", np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]]))):
            if np.allclose(m, rows, atol=1e-12):
                return frame if name == "XY" else frame.then(("p", name))
        lean = np.degrees(np.arctan2(np.hypot(m[0, 2], m[1, 2]), m[2, 2]))
        if abs(np.sin(np.radians(lean))) < 1e-12:
            return frame.turn("x", 180 if m[2, 2] < 0 else 0).turn(
                "z", float(np.degrees(np.arctan2(-m[1, 0] if m[2, 2] < 0 else m[1, 0], m[0, 0]))))
        first = np.degrees(np.arctan2(m[1, 2], m[0, 2]))
        last = np.degrees(np.arctan2(m[2, 1], -m[2, 0]))
        return frame.turn("z", float(first)).turn("y", float(lean)).turn("z", float(last))

    def _rotate(shape, a, b, angle):
        a, b = Vector(a), Vector(b)
        d = b - a
        for axis, others in (("x", (d.y, d.z)), ("y", (d.x, d.z)), ("z", (d.x, d.y))):
            if all(c.is_zero(v) for v in others):
                along = c.e(getattr(d, axis))
                if (along.vals > 0).all() or (along.vals < 0).all():
                    turn = c.num(angle) if (along.vals > 0).all() else -c.num(angle)
                    off = [0 if k == axis else getattr(a, k) for k in "xyz"]
                    shape = c.translate(shape, *(-c.num(v) for v in off))
                    return c.translate(c.rotate(shape, axis, turn), *off)
        shape = c.translate(shape, *(-c.num(v) for v in a))
        return c.translate(c.move(shape, _along(Frame(c), d, angle).ops), *a)

    def _mirror(shape, plane, base):
        if not isinstance(plane, str):
            raise Unsupported("a mirror plane given by a face")
        plane = {"YX": "XY", "ZX": "XZ", "ZY": "YZ"}.get(plane, plane)
        across = {"XY": "z", "XZ": "y", "YZ": "x"}[plane]
        at = getattr(Vector(base), across)
        off = [at if k == across else 0 for k in "xyz"]
        shape = c.translate(shape, *(-c.num(v) for v in off))
        return c.translate(c.node("reflect", {"plane": plane}, {"shape": shape}), *off)

    def _bounds(shape):
        (x0, x1), (y0, y1), (z0, z1) = (c.reach(shape, k) for k in range(3))
        return SimpleNamespace(xmin=x0, xmax=x1, ymin=y0, ymax=y1, zmin=z0, zmax=z1,
                               xlen=x1 - x0, ylen=y1 - y0, zlen=z1 - z0,
                               center=Vector((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))

    def _xy(point):
        point = tuple(point)
        if len(point) > 2 and not c.is_zero(point[2]):
            raise Unsupported("a point off its workplane")
        return point[0], point[1]

    class Workplane:
        def __init__(self, inPlane="XY", origin=(0, 0, 0), obj=None):  # noqa: N803
            self.frame, self.stack, self.wires = Frame(c), [], []
            self.solid, self.pen, self.path, self.picked, self.parent = None, None, None, None, None
            if isinstance(inPlane, str):
                self.frame = named_frame(c, inPlane, Vector(origin))
            elif isinstance(inPlane, Plane):
                self.frame = inPlane.frame
            elif isinstance(inPlane, (Solid, Workplane)):
                obj = inPlane
            else:
                raise Unsupported(f"a workplane from a {type(inPlane).__name__}")
            if isinstance(obj, Helix):
                self.path = obj
            elif obj is not None:
                self._hold(_shape(obj))

        def __getattr__(self, name):
            raise Unsupported(f"Workplane.{name}")

        # ── the chain ─────────────────────────────────────────────────────────
        def _next(self, **changes):
            out = Workplane()
            for key in ("frame", "stack", "wires", "solid", "pen", "path"):
                setattr(out, key, getattr(self, key))
            out.wires = list(self.wires)
            out.parent = self
            for key, value in changes.items():
                setattr(out, key, value)
            return out

        def _hold(self, shape):
            self.stack, self.solid, self.picked = [shape], shape, None
            return self

        def _with(self, shape, wires=()):
            out = self._next(wires=list(wires), path=None)
            return out._hold(shape)

        def _spots(self):
            """(x, y, turn) for each thing on the stack, in this workplane's coordinates."""
            spots = [s for s in self.stack if isinstance(s, tuple)]
            if self.stack and not spots:
                if self.picked:
                    raise Unsupported("drawing at the centre of a picked face or edge")
                raise Unsupported("drawing at the centre of a solid")
            return spots or [Spot.of(0, 0)]

        def _draw(self, wire):
            made = [wire.at(c, *spot).on(self.frame).looped(spot.turns)
                    for spot in self._spots()]
            return self._next(wires=[*self.wires, *made], stack=[])

        def _solids(self, shape, combine, moves=()):
            """``shape`` (in local coordinates) at every spot, joined as CadQuery joins it."""
            out = None
            for spot in self._spots():
                x, y, turn = spot
                frame = self.frame.shift(x, y).turn("z", turn)
                for op in moves:
                    frame = frame.then(op)
                out = c.union(out, _again(self._place(shape, frame), spot.turns))
            return self._combine(out, combine)

        def _place(self, shape, frame):
            if shape.type == "box" and frame.plane != "XY":
                w, d, h = (shape.params[k] for k in "wdh")
                w, d, h = (w, h, d) if frame.plane == "XZ" else (h, w, d)
                return c.move(c.node("box", {"w": w, "d": d, "h": h}), frame.outer)
            return c.move(shape, frame.ops)

        def _combine(self, shape, combine):
            if combine in ("cut", "s"):
                return self._with(c.cut(self.solid, shape))
            if combine and self.solid is not None:
                shape = c.union(self.solid, shape)
            return self._with(shape)

        # ── moving the workplane ──────────────────────────────────────────────
        def workplane(self, offset=0.0, invert=False, centerOption="ProjectedOrigin",  # noqa: N803
                      origin=None):
            frame = self.frame
            if self.picked:
                kind, selector, shape = self.picked
                if kind != "faces" or selector not in _FACES:
                    raise Unsupported(f"a workplane on {kind}({selector!r})")
                moves, axis, end = _FACES[selector]
                at = c.reach(shape, axis)[end]
                if centerOption == "ProjectedOrigin":
                    spot = list(Vector(origin)) if origin is not None else self._origin()
                elif centerOption == "CenterOfBoundBox":
                    spot = [0 if k == axis else sum(c.face(shape, axis, end, k)) / 2
                            for k in range(3)]
                else:
                    raise Unsupported("a workplane at a face's centre of mass")
                spot[axis] = at
                frame = Frame(c, [*Frame(c).shift(*spot).ops, *moves])
            elif self.stack and isinstance(self.stack[0], Shape):
                raise Unsupported("a workplane from a solid's centre")
            elif self.stack and centerOption == "ProjectedOrigin":
                pass
            if invert:
                frame = frame.turn("x", 180)
            return self._next(frame=frame.shift(0, 0, offset), stack=[], picked=None)

        def _origin(self):
            spot = [c.num(0)] * 3
            for op in self.frame.ops:
                if op[0] == "t":
                    spot = [a + b for a, b in zip(spot, op[1], strict=True)]
                elif op[0] == "r":
                    return self._deep_origin()
            return spot

        def _deep_origin(self):
            if any(op[0] == "t" for op in self.frame.ops[1:]):
                raise Unsupported("a face workplane from a turned one")
            first = self.frame.ops[0]
            return [c.num(v) for v in (first[1] if first[0] == "t" else (0, 0, 0))]

        def transformed(self, rotate=(0, 0, 0), offset=(0, 0, 0)):
            rx, ry, rz = Vector(rotate)
            frame = self.frame.shift(*Vector(offset))
            frame = frame.turn("x", rx).turn("y", ry).turn("z", rz)
            return self._next(frame=frame, stack=[], picked=None)

        def center(self, x, y):
            return self._next(frame=self.frame.shift(x, y), stack=[], picked=None)

        def copyWorkplane(self, other):  # noqa: N802
            return self._next(frame=other.frame, picked=None)

        def end(self, n=1):
            out = self
            for _ in range(n):
                out = out.parent
            return out

        def tag(self, name):
            self.__dict__.setdefault("tags", {})[name] = self
            return self

        def pushPoints(self, points):  # noqa: N802
            spots = []
            for p, turns in unfolded(points):
                if isinstance(p, Location):
                    raise Unsupported("a Location on the stack")
                spots.append(Spot.of(*_xy(p), 0, turns))
            if not spots:
                raise Unsupported("no points pushed")
            return self._next(stack=spots, picked=None)

        def polarArray(self, radius, startAngle, angle, count, fill=True, rotate=True):  # noqa: N802, N803
            if fill:
                whole = constant_value(c.e(angle))
                if whole is None:
                    raise Unsupported("an array over an angle that is a setting")
                if whole % 360 == 0:
                    angle = angle / c.num(count)
                else:
                    count = count if isinstance(count, int) else count.concrete()
                    angle = angle / (count - 1) if count > 1 else startAngle
            spots = []
            for i, turns in c.loop.spread("polarArray", count):
                turn = c.num(startAngle) + c.num(angle) * i
                rad = turn * (3.141592653589793 / 180)
                spots.append(Spot.of(c.num(radius) * call(c.t, "cos", rad),
                                     c.num(radius) * call(c.t, "sin", rad),
                                     turn if rotate else 0, turns))
            return self._next(stack=spots, picked=None)

        def rarray(self, xSpacing, ySpacing, xCount, yCount, center=True):  # noqa: N803
            cx, cy = (center, center) if isinstance(center, bool) else center
            rows = [[(c.num(step) * (i - (c.num(n) - 1) / 2 * int(bool(mid))), turns)
                     for i, turns in c.loop.spread(name, n)]
                    for name, step, n, mid in (("rarray x", xSpacing, xCount, cx),
                                               ("rarray y", ySpacing, yCount, cy))]
            return self._next(picked=None, stack=[Spot.of(x, y, 0, (*tx, *ty))
                                                  for x, tx in rows[0] for y, ty in rows[1]])

        # ── drawing ───────────────────────────────────────────────────────────
        def circle(self, radius, forConstruction=False):  # noqa: N803
            _drawn(forConstruction)
            return self._draw(Wire("circle", {"r": radius}))

        def ellipse(self, x_radius, y_radius, rotation_angle=0.0, forConstruction=False):  # noqa: N803
            _drawn(forConstruction)
            return self._draw(Wire("ellipse", {"rx": x_radius, "ry": y_radius}, 0, 0,
                                   rotation_angle))

        def rect(self, xLen, yLen, centered=True, forConstruction=False):  # noqa: N803
            cx, cy = (centered, centered) if isinstance(centered, bool) else centered
            x = 0 if cx else c.num(xLen) / 2
            y = 0 if cy else c.num(yLen) / 2
            if forConstruction:
                w, d = c.num(xLen) / 2, c.num(yLen) / 2
                return self._next(stack=[], picked=("vertices of a rectangle", None, None),
                                  corners=[(x + i * w, y + j * d) for i, j in
                                           ((-1, -1), (1, -1), (1, 1), (-1, 1))])
            return self._draw(Wire("rect", {"w": xLen, "d": yLen}, x, y))

        def vertices(self, selector=None):
            corners = self.__dict__.get("corners")
            if corners is None or selector is not None:
                raise Unsupported("Workplane.vertices")
            return self._next(stack=[Spot.of(x, y) for x, y in corners], picked=None)

        def polygon(self, nSides, diameter, forConstruction=False, circumscribed=False):  # noqa: N803
            _drawn(forConstruction)
            sides = nSides if isinstance(nSides, int) else nSides.concrete()
            if circumscribed:
                import math
                diameter = diameter / math.cos(math.pi / sides)
            return self._draw(Wire("polygon", {"sides": sides, "diameter": diameter}))

        def slot2D(self, length, diameter, angle=0):  # noqa: N802
            return self._draw(Wire("slot", {"w": length, "d": diameter}, 0, 0, angle))

        def moveTo(self, x=0.0, y=0.0):  # noqa: N802
            ox, oy = self._base()
            return self._next(pen=(ox + x, oy + y), path=None, stack=[], picked=None)

        def move(self, xDist=0.0, yDist=0.0):  # noqa: N803
            x, y = self._at()
            return self._next(pen=(x + xDist, y + yDist), path=None, stack=[], picked=None)

        def _base(self):
            spots = [s for s in self.stack if isinstance(s, tuple)]
            if spots and spots[0].turns:
                raise unrolled(spots[0].turns)
            return (c.num(spots[0][0]), c.num(spots[0][1])) if spots and not self.pen \
                else (c.num(0), c.num(0))

        def _at(self):
            return self.pen or self._base()

        def _segment(self, to, via=None):
            start = self._at()
            path = self.path or {"start": start, "segments": []}
            step = {"to": to} if via is None else {"via": via, "to": to}
            return self._next(pen=to, stack=[], picked=None, path={
                "start": path["start"], "segments": [*path["segments"], step]})

        def lineTo(self, x, y, forConstruction=False):  # noqa: N802, N803
            _drawn(forConstruction)
            return self._segment((c.num(x), c.num(y)))

        def line(self, xDist, yDist, forConstruction=False):  # noqa: N803
            _drawn(forConstruction)
            x, y = self._at()
            return self._segment((x + xDist, y + yDist))

        def hLine(self, distance, forConstruction=False):  # noqa: N802, N803
            return self.line(distance, 0, forConstruction)

        def vLine(self, distance, forConstruction=False):  # noqa: N802, N803
            return self.line(0, distance, forConstruction)

        def hLineTo(self, xCoord, forConstruction=False):  # noqa: N802, N803
            return self.lineTo(xCoord, self._at()[1], forConstruction)

        def vLineTo(self, yCoord, forConstruction=False):  # noqa: N802, N803
            return self.lineTo(self._at()[0], yCoord, forConstruction)

        def polyline(self, listOfXYTuple, forConstruction=False, includeCurrent=False):  # noqa: N803
            _drawn(forConstruction)
            points = [tuple(c.num(v) for v in _xy(p)) for p in listOfXYTuple]
            if includeCurrent:
                points = [self._at(), *points]
            path = {"start": points[0], "segments": [{"to": p} for p in points[1:]]}
            return self._next(path=path, pen=points[-1], stack=[], picked=None)

        def threePointArc(self, point1, point2, forConstruction=False):  # noqa: N802, N803
            _drawn(forConstruction)
            via, to = (tuple(c.num(v) for v in _xy(p)) for p in (point1, point2))
            return self._segment(to, via)

        def radiusArc(self, endPoint, radius, forConstruction=False):  # noqa: N802, N803
            sag = constant_value(c.e(radius))
            if sag is None:
                raise Unsupported("radiusArc with a radius that is a setting")
            x0, y0 = self._at()
            x1, y1 = (c.num(v) for v in _xy(endPoint))
            half = call(c.t, "hypot", x1 - x0, y1 - y0) / 2
            rise = abs(sag) - call(c.t, "sqrt", sag * sag - half * half)
            return self.sagittaArc(endPoint, rise if sag > 0 else -rise, forConstruction)

        def sagittaArc(self, endPoint, sag, forConstruction=False):  # noqa: N802, N803
            x0, y0 = self._at()
            x1, y1 = (c.num(v) for v in _xy(endPoint))
            length = call(c.t, "hypot", x1 - x0, y1 - y0)
            nx, ny = -(y1 - y0) / length, (x1 - x0) / length
            return self.threePointArc(((x0 + x1) / 2 + nx * sag, (y0 + y1) / 2 + ny * sag),
                                      endPoint, forConstruction)

        def close(self):
            if not self.path:
                raise Unsupported("closing nothing")
            start, segments = self.path["start"], list(self.path["segments"])
            last = segments[-1]["to"]
            if len(segments) > 1 and all(a.e is b.e for a, b in zip(start, last, strict=True)):
                if set(segments[-1]) == {"to"}:
                    segments.pop()
            if any(set(s) != {"to"} for s in segments):
                last = segments[-1]["to"]
                if not all(a.e is b.e for a, b in zip(start, last, strict=True)):
                    segments.append({"to": start})
                wire = Wire("path", {"segments": segments})
            else:
                wire = Wire("polyline", {"points": [start, *(s["to"] for s in segments)]})
            return self._next(wires=[*self.wires, wire], path=None, pen=None, stack=[])

        def wire(self, forConstruction=False):  # noqa: N803
            if self.path:
                raise Unsupported("an open wire")
            return self

        # ── outlines to solids ────────────────────────────────────────────────
        def _wires(self, loops=False):
            if not self.wires:
                raise Unsupported("a solid from no outline")
            if not loops:
                self._apart()
            return nested(c, self.wires)

        def _apart(self):
            turns = [turn for w in self.wires for turn in w.turns]
            if turns:
                raise unrolled(turns)

        def _sweep(self, build):
            """Each body with its holes taken out, then placed in the world."""
            frame, out = self.frame, None
            for outer, holes in self._wires(loops=True):
                parts = []
                for wire in (outer, *holes):
                    profile, owed = wire.profile(c, frame.plane)
                    solid = c.move(build(profile), owed)
                    # A hole that repeats with its outline is taken out before they do.
                    along = outer.turns and wire.turns == outer.turns
                    parts.append(solid if along else _again(solid, wire.turns))
                body = parts[0]
                for hole in parts[1:]:
                    body = c.cut(body, hole)
                out = c.union(out, _again(body, outer.turns))
            return c.move(out, frame.outer)

        def _extruded(self, distance, both=False, taper=None):
            if isinstance(distance, str) or isinstance(distance, Workplane):
                raise Unsupported("extruding up to a face")
            if taper is not None and not c.is_zero(taper):
                kind, extra = "extrude_taper", {"taper": c.e(taper)}
            else:
                kind, extra = "extrude", {}

            def build(profile, height=distance):
                return c.node(kind, {"height": c.e(height), **extra}, {"profile": profile})

            shape = self._sweep(build)
            if both:
                if extra:
                    raise Unsupported("a taper both ways")
                double = self._sweep(lambda p: build(p, c.num(distance) * 2))
                back = self.frame.shift(0, 0, -c.num(distance))
                here = self.frame
                if here.plane == "XY" and any(op[0] == "r" for op in here.ops):
                    local = Workplane()
                    local.wires = self.wires
                    double = local._sweep(lambda p: build(p, c.num(distance) * 2))
                    return c.move(double, back.ops)
                x, y, z = (0, c.num(distance), 0) if here.plane == "XZ" else (
                    (-c.num(distance), 0, 0) if here.plane == "YZ" else (0, 0, -c.num(distance)))
                return c.translate(double, x, y, z)
            return shape

        def extrude(self, until, combine=True, clean=True, both=False, taper=None):
            return self._combine(self._extruded(until, both, taper), combine)

        def cutBlind(self, until, clean=True, both=False, taper=None):  # noqa: N802
            return self._with(c.cut(self.solid, self._extruded(until, both, taper)))

        def cutThruAll(self, clean=True, taper=0):  # noqa: N802
            far = self._far()
            return self._with(c.cut(self.solid, self._extruded(far, True, taper or None)))

        def _far(self):
            sizes = [c.reach(self.solid, k) for k in range(3)]
            total = c.num(0)
            for low, high in sizes:
                total = total + (high - low)
            return total + 1

        def revolve(self, angleDegrees=360.0, axisStart=None, axisEnd=None,  # noqa: N803
                    combine=True, clean=True):
            start = tuple(axisStart or (0, 0))[:2]
            if axisEnd is None:
                end = (start[0], c.num(start[1]) + 1) if axisStart else (0, 1)
            else:
                end = tuple(axisEnd)[:2]
            dx, dy = (c.num(b) - a for a, b in zip(start, end, strict=True))
            if c.is_zero(dx):
                axis, along = "y", dy
            elif c.is_zero(dy):
                axis, along = "x", dx
            else:
                raise Unsupported("a revolve about a slanted axis")
            sign = 1 if (along.e.vals > 0).all() else -1
            whole = constant_value(c.e(angleDegrees)) == 360
            frame, out = self.frame, None
            plane = frame.plane
            named = {"XY": {"x": "x", "y": "y"}, "XZ": {"x": "x", "y": "z"},
                     "YZ": {"x": "y", "y": "z"}}[plane][axis]
            # The engine turns about the world axis itself, and always the positive way.
            offset = start[0] if axis == "y" else start[1]
            shift = (offset, 0, 0) if axis == "y" else (0, offset, 0)
            back = {"XY": shift, "XZ": (shift[0], 0, shift[1]),
                    "YZ": (0, shift[0], shift[1])}[plane]
            for outer, holes in self._wires():
                parts = []
                for wire in (outer, *holes):
                    moved = wire.at(c, *(-c.num(v) for v in shift[:2]))
                    profile, owed = moved.profile(c, plane)
                    if owed:
                        raise Unsupported("revolving a turned outline")
                    solid = c.node("revolve", {"angle": c.e(angleDegrees), "axis": named},
                                   {"profile": profile})
                    if sign < 0 and not whole:
                        solid = c.rotate(solid, named, -c.num(angleDegrees))
                    parts.append(solid)
                body = parts[0]
                for hole in parts[1:]:
                    body = c.cut(body, hole)
                out = c.union(out, body)
            out = c.translate(out, *back)
            return self._combine(c.move(out, frame.outer), combine)

        def loft(self, ruled=False, combine=True, clean=True):
            if len(self.wires) < 2:
                raise Unsupported("a loft of one outline")
            self._apart()
            base, stack = self.wires[0].frame, None
            for wire in self.wires:
                apart = base.apart(wire.frame)
                if apart is None:
                    raise Unsupported("a loft between tilted sections")
                x, y, up = apart
                drawn, owed = wire.at(c, x, y).profile(c, base.plane)
                if owed:
                    raise Unsupported("a loft of a turned outline")
                stack = drawn if stack is None else c.node(
                    "profile_stack", {"height": c.e(up)}, {"lower": stack, "upper": drawn})
            solid = c.node("loft", {"ruled": bool(ruled)}, {"profile": stack})
            return self._combine(c.move(solid, base.outer), combine)

        def sweep(self, path, multisection=False, sweepAlongWires=None,  # noqa: N803
                  makeSolid=True, isFrenet=False, combine=True, clean=True, **more):  # noqa: N803
            path = path.path if isinstance(path, Workplane) else path
            if not isinstance(path, Helix):
                raise Unsupported("a sweep along a path that is not a helix")
            if multisection or not makeSolid or not isFrenet or more:
                raise Unsupported("a sweep that is not a plain solid along its helix")
            ops = [op for op in self.frame.ops if op[0] != "p"]
            if any(op[0] != "t" for op in ops):
                raise Unsupported("a swept outline on a tilted workplane")
            wx, wy, wz = ops[0][1] if ops else (0, 0, 0)
            # The path stays where it is, so the outline carries the workplane's own shift.
            x, y, off = {"XY": (wx, wy, wz), "XZ": (wx, wz, wy), "YZ": (wy, wz, wx)}[
                self.frame.plane]
            if not c.is_zero(off):
                raise Unsupported("a swept outline off the plane its path starts in")
            out = None
            for outer, holes in self._wires():
                parts = []
                for wire in (outer, *holes):
                    drawn, owed = wire.at(c, x, y).profile(c, self.frame.plane)
                    if owed:
                        raise Unsupported("a turned outline swept along a helix")
                    parts.append(c.node("sweep_helix", dict(path.size), {"profile": drawn}))
                body = parts[0]
                for hole in parts[1:]:
                    body = c.cut(body, hole)
                out = c.union(out, body)
            return self._combine(out, combine)

        def box(self, length, width, height, centered=True, combine=True, clean=True):
            cx, cy, cz = (centered,) * 3 if isinstance(centered, bool) else centered
            off = [0 if k else c.num(v) / 2
                   for k, v in ((cx, length), (cy, width), (cz, height))]
            shape = c.node("box", {"w": c.e(length), "d": c.e(width), "h": c.e(height)})
            return self._solids(shape, combine, [("t", tuple(off))])

        def cylinder(self, height, radius, direct=(0, 0, 1), angle=360, centered=True,
                     combine=True, clean=True):
            _whole(angle)
            cx, cy, cz = (centered,) * 3 if isinstance(centered, bool) else centered
            if not (cx and cy):
                raise Unsupported("a cylinder off its centre")
            shape = c.node("cylinder", {"r": c.e(radius), "h": c.e(height)})
            moves = [*_aim((0, 0, 0), direct).ops,
                     ("t", (0, 0, 0 if cz else c.num(height) / 2))]
            return self._solids(shape, combine, moves)

        def sphere(self, radius, direct=(0, 0, 1), angle1=-90, angle2=90, angle3=360,
                   centered=True, combine=True, clean=True):
            if (angle1, angle2, angle3, centered) != (-90, 90, 360, True):
                raise Unsupported("part of a sphere")
            return self._solids(c.node("sphere", {"r": c.e(radius)}), combine)

        def _bore(self, bits):
            out = None
            for spot in self._spots():
                for radius, top, depth in bits:
                    shape = c.node("cylinder", {"r": c.e(radius), "h": c.e(depth)})
                    frame = self.frame.shift(*spot[:2], -c.num(depth) / 2 - top)
                    out = c.union(out, _again(c.move(shape, frame.ops), spot.turns))
            return self._with(c.cut(self.solid, out))

        def hole(self, diameter, depth=None, clean=True):
            return self._bore([(c.num(diameter) / 2, 0, self._far() if depth is None else depth)])

        def cboreHole(self, diameter, cboreDiameter, cboreDepth, depth=None, clean=True):  # noqa: N802, N803
            return self._bore([(c.num(diameter) / 2, 0, self._far() if depth is None else depth),
                               (c.num(cboreDiameter) / 2, 0, cboreDepth)])

        # ── joining ───────────────────────────────────────────────────────────
        def union(self, toUnion=None, clean=True, glue=False, tol=None):  # noqa: N803
            if toUnion is None:
                return self.combine()
            return self._with(c.union(_shape(self), _shape(toUnion)))

        __or__ = __add__ = union

        def add(self, obj):
            shapes = obj if isinstance(obj, (list, tuple, Many)) else [obj]
            stack = [s for s in self.stack if isinstance(s, Shape)]
            # CadQuery's add mutates this workplane. Assign a fresh stack so a parent
            # created by _next keeps its own copy when the chain branches.
            stack.extend(_again(_shape(s), turns, joined=False) for s, turns in unfolded(shapes))
            self.stack, self.picked = stack, None
            self.solid = stack[0] if stack else None
            return self

        def newObject(self, objs):  # noqa: N802
            found = list(unfolded(objs))
            if len(found) == 1 and isinstance(found[0][0], Helix):
                return self._next(path=found[0][0], stack=[], picked=None, wires=[])
            if not found or not all(isinstance(o, (Solid, Workplane)) for o, _ in found):
                raise Unsupported("newObject with something other than solids")
            out = self._next(stack=[_again(_shape(o), turns, joined=False) for o, turns in found],
                             picked=None, wires=[])
            out.solid = out.stack[0]
            return out

        def combine(self, *_, **__):
            shape = None
            for s in self.stack if isinstance(self.stack, list) else ():
                if isinstance(s, Shape):
                    shape = c.union(shape, s)
            return self._with(c.joined(_shape(self) if shape is None else shape))

        def cut(self, toCut, clean=True, tol=None):  # noqa: N803
            base = self.solid if self.solid is not None else _shape(self)
            return self._with(c.cut(base, _shape(toCut)))

        __sub__ = cut

        def intersect(self, toIntersect, clean=True, tol=None):  # noqa: N803
            return self._with(c.node("intersect", {}, {
                "a": _shape(self), "b": _shape(toIntersect)}))

        __and__ = intersect

        # ── moving solids ─────────────────────────────────────────────────────
        def translate(self, vec):
            return self._with(c.translate(_shape(self), *Vector(vec)), self.wires)

        def rotate(self, axisStartPoint, axisEndPoint, angleDegrees):  # noqa: N803
            return self._with(_rotate(_shape(self), axisStartPoint, axisEndPoint, angleDegrees))

        def mirror(self, mirrorPlane="XY", basePointVector=(0, 0, 0), union=False):  # noqa: N803
            shape = _shape(self)
            flipped = _mirror(shape, mirrorPlane, basePointVector or (0, 0, 0))
            return self._with(c.union(shape, flipped) if union else flipped)

        # ── picking and finishing ─────────────────────────────────────────────
        def _pick(self, kind, selector, tag):
            if tag or not (selector is None or isinstance(selector, str)):
                raise Unsupported(f"{kind} picked by a {'tag' if tag else 'selector object'}")
            shape = self.picked[2] if self.picked else _shape(self)
            if self.picked:
                if kind == "edges" and self.picked[0] == "faces":
                    return self._next(picked=("edges", selector or "", shape,
                                              self.picked[1] or ""), stack=[shape])
                if kind == "edges" and self.picked[0] == "edges" and len(self.picked) == 3 \
                        and selector and self.picked[1]:
                    # The second pick is made among the first's edges. Where that is not
                    # the same as asking for both at once, the sweep says so.
                    both = f"({self.picked[1]}) and ({selector})"
                    return self._next(picked=("edges", both, shape), stack=[shape])
                raise Unsupported(f"{self.picked[0]}() then {kind}()")
            return self._next(picked=(kind, selector or "", shape), stack=[shape])

        def edges(self, selector=None, tag=None):
            return self._pick("edges", selector, tag)

        def faces(self, selector=None, tag=None):
            return self._pick("faces", selector, tag)

        def solids(self, selector=None, tag=None):
            if selector is not None:
                raise Unsupported("picking one solid of several")
            return self

        def _finish(self, kind, key, size):
            if not self.picked:
                raise Unsupported(f"{kind} of nothing picked")
            what, selector, shape, *faces = self.picked
            params = {"edges": selector, key: c.e(size)}
            if what == "faces":
                params = {"edges": "", key: c.e(size), "faces": selector}
            elif faces:
                params["faces"] = faces[0]
            if c.trying:
                params["if_possible"] = True
            return self._with(c.node(kind, params, {"shape": shape}))

        def fillet(self, radius):
            return self._finish("fillet", "radius", radius)

        def chamfer(self, length, length2=None):
            if length2 is not None:
                raise Unsupported("an uneven chamfer")
            return self._finish("chamfer", "distance", length)

        def shell(self, thickness, kind="arc"):
            if not self.picked or self.picked[0] != "faces" or kind != "arc":
                raise Unsupported("a shell with no open face")
            return self._with(c.node("shell", {"face": self.picked[1],
                                               "thickness": c.e(-c.num(thickness))},
                                     {"shape": self.picked[2]}))

        # ── reading back ──────────────────────────────────────────────────────
        def val(self):
            if self.picked:
                raise Unsupported("measuring a face or an edge")
            return Solid(_shape(self)) if len(self.stack) != 1 or \
                not isinstance(self.stack[0], Shape) else Solid(self.stack[0])

        findSolid = val

        def vals(self):
            if self.picked:
                raise Unsupported("measuring faces or edges")
            shapes = [s for s in self.stack if isinstance(s, Shape)]
            return [Solid(s) for s in shapes] or [self.val()]

        def size(self):
            if self.picked:
                raise Unsupported("counting faces or edges")
            return len(self.vals())

        def clean(self):
            return self

        def first(self):
            return self

        def __iter__(self):
            return iter(Workplane(obj=v) for v in self.vals())

    def _drawn(construction):
        if construction:
            raise Unsupported("construction geometry")

    known = {"Workplane": Workplane, "Vector": Vector, "Solid": Solid, "Compound": Compound,
             "Shape": Solid, "Plane": Plane, "Location": Location}
    module = SimpleNamespace(**known)
    module.Wire = Missing("Wire")
    module.Wire.makeHelix = Helix
    for name in ("Assembly", "Color", "Edge", "Face", "Shell", "Sketch", "Matrix",
                 "NearestToPointSelector", "RadiusNthSelector", "exporters", "selectors",
                 "BoxSelector", "StringSyntaxSelector"):
        setattr(module, name, Missing(name))
    module.shape_of = _shape
    module.Missing = Missing
    return module
