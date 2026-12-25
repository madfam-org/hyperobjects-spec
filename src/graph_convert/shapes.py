"""The graph being recorded: interned nodes, where they stand, and how far they reach."""

from __future__ import annotations

import numpy as np

from .symbolic import Num, Tracer, Unroll, Unsupported, arithmetic, call, constant_value, expr_of


class Shape:
    """One node of the graph under construction. Equal nodes are the same object."""

    __slots__ = ("type", "params", "inputs", "uid", "hints", "loops", "turns")

    def __repr__(self):
        return f"<{self.type}#{self.uid}>"


class Canvas:
    def __init__(self, tracer: Tracer):
        self.t = tracer
        self.known: dict = {}
        #: How many `try` blocks the script is inside: what it builds there may fail.
        self.trying = 0

    # ── numbers ───────────────────────────────────────────────────────────────
    def num(self, value) -> Num:
        return Num(self.t, expr_of(self.t, value))

    def is_zero(self, value) -> bool:
        return constant_value(expr_of(self.t, value)) == 0

    def plain(self, value, what) -> float:
        value = expr_of(self.t, value)
        found = constant_value(value)
        if found is None:
            if value.loops:
                raise Unroll(value.loops)
            raise Unsupported(f"{what} that depends on a setting")
        return found

    # ── nodes ─────────────────────────────────────────────────────────────────
    def node(self, kind: str, params: dict | None = None, inputs: dict | None = None,
             turns=frozenset()) -> Shape:
        """``turns``: the counters this node itself runs through, so nothing outside does."""
        params, inputs = params or {}, inputs or {}
        key = (kind, _key(params), tuple((k, v.uid) for k, v in sorted(inputs.items())))
        found = self.known.get(key)
        if found is None:
            found = Shape()
            found.type, found.params, found.inputs = kind, params, inputs
            found.uid, found.hints, found.turns = len(self.known), [], turns
            found.loops = _loops(params).union(*(v.loops for v in inputs.values())) - turns
            self.known[key] = found
        return found

    def e(self, value):
        return expr_of(self.t, value)

    def translate(self, shape: Shape, x, y, z) -> Shape:
        if shape.type == "translate" and not shape.hints:
            p = shape.params
            x, y, z = (Num(self.t, p[k]) + v for k, v in zip("xyz", (x, y, z), strict=True))
            shape = shape.inputs["shape"]
        if all(self.is_zero(v) for v in (x, y, z)):
            return shape
        return self.node("translate", {"x": self.e(x), "y": self.e(y), "z": self.e(z)},
                         {"shape": shape})

    def rotate(self, shape: Shape, axis: str, angle) -> Shape:
        if self.is_zero(angle):
            return shape
        return self.node("rotate", {"axis": axis, "angle": self.e(angle)}, {"shape": shape})

    def union(self, a: Shape | None, b: Shape) -> Shape:
        if a is None or a is b:
            return b
        return self.node("union", {}, {"a": a, "b": b})

    def cut(self, a: Shape, b: Shape) -> Shape:
        return self.node("cut", {}, {"a": a, "b": b})

    def move(self, shape: Shape, ops) -> Shape:
        """``shape`` carried by a frame's operations, innermost last in the list."""
        for op in reversed(ops):
            if op[0] == "t":
                shape = self.translate(shape, *op[1])
            elif op[0] == "r":
                shape = self.rotate(shape, op[1], op[2])
            elif op[1] == "XZ":
                shape = self.rotate(shape, "x", 90)
            else:
                shape = self.rotate(self.rotate(shape, "x", 90), "z", 90)
        return shape

    # ── how far a shape reaches, for a face picked by name ────────────────────
    def reach(self, shape: Shape, axis: int):
        """(low, high) of the bounding box along one axis, as numbers a formula can use.

        A subtraction is taken to leave the box alone, and a rounding too. The sweep is
        what finds the cartridge where that is not so.
        """
        p = {k: (Num(self.t, v) if hasattr(v, "vals") else v) for k, v in shape.params.items()}
        kind, n = shape.type, self.num
        if kind == "box":
            half = p["wdh"[axis]] / 2
            return -half, half
        if kind == "sphere":
            return -p["r"], p["r"]
        if kind == "cylinder":
            half = p["h"] / 2 if axis == 2 else p["r"]
            return -half, half
        if kind == "translate":
            low, high = self.reach(shape.inputs["shape"], axis)
            return low + p["xyz"[axis]], high + p["xyz"[axis]]
        if kind == "rotate":
            angle = constant_value(shape.params["angle"])
            turn = "xyz".index(p["axis"])
            if angle is None or angle % 90:
                raise Unsupported("the extent of a tilted shape")
            if axis == turn or angle % 360 == 0:
                return self.reach(shape.inputs["shape"], axis)
            low, high = self.reach(shape.inputs["shape"], 3 - axis - turn)
            if angle % 180 == 0:
                low, high = self.reach(shape.inputs["shape"], axis)
                return -high, -low
            positive = (axis == (turn + 2) % 3) == (angle % 360 == 90)
            return (low, high) if positive else (-high, -low)
        if kind == "extrude":
            profile = shape.inputs["profile"]
            plane = profile.params["plane"]
            along = {"XY": 2, "XZ": 1, "YZ": 0}[plane]
            if axis == along:
                h = -p["height"] if plane == "XZ" else p["height"]
                return (n(0), h) if (h.e.vals >= 0).all() else (h, n(0))
            return self._outline(profile, {"XY": "xy.", "XZ": "x.y", "YZ": ".xy"}[plane][axis])
        if kind in ("cut", "fillet", "chamfer", "intersect"):
            return self.reach(shape.inputs["a" if kind in ("cut", "intersect") else "shape"], axis)
        if kind == "require":
            return self.reach(shape.inputs["shape"], axis)
        if kind == "select":
            sides = [self.reach(shape.inputs[k], axis) for k in ("if_true", "if_false")]
            return tuple(Num(self.t, self.t.table.make("if", shape.params["when"], self.e(a),
                                                       self.e(b)))
                         for a, b in zip(*sides, strict=True))
        if kind == "cone":
            half = p["h"] / 2 if axis == 2 else call(self.t, "max", p["r1"], p["r2"])
            return -half, half
        if kind == "torus":
            half = p["minor"] if axis == 2 else p["major"] + p["minor"]
            return -half, half
        if kind == "revolve" and constant_value(shape.params["angle"]) == 360:
            profile = shape.inputs["profile"]
            turn = "xyz".index(shape.params["axis"])
            drawn = {"XY": "xy.", "XZ": "x.y", "YZ": ".xy"}[profile.params["plane"]]
            if axis == turn:
                return self._outline(profile, drawn[turn])
            low, high = self._outline(profile, drawn.replace(drawn[turn], "").strip("."))
            far = call(self.t, "max", high, -low)
            return -far, far
        if kind == "union":
            a, b = (self.reach(shape.inputs[k], axis) for k in "ab")
            return call(self.t, "min", a[0], b[0]), call(self.t, "max", a[1], b[1])
        if kind == "pattern_linear":
            low, high = self.reach(shape.inputs["shape"], axis)
            far = p["d" + "xyz"[axis]] * (p["count"] - 1)
            return low + call(self.t, "min", far, 0), high + call(self.t, "max", far, 0)
        if kind == "pattern_polar" and axis == 2:
            return self.reach(shape.inputs["shape"], axis)
        if shape.turns:
            raise Unroll(shape.turns)
        raise Unsupported(f"the extent of a {kind}")

    def is_round(self, shape: Shape) -> bool:
        """Whether turning the shape about its own Z axis leaves it as it is."""
        if shape.type in ("cylinder", "sphere", "cone", "torus"):
            return True
        if shape.type == "translate":
            return self.is_zero(Num(self.t, shape.params["x"])) and self.is_zero(
                Num(self.t, shape.params["y"])) and self.is_round(shape.inputs["shape"])
        if shape.type in ("extrude", "extrude_taper"):
            drawn = shape.inputs["profile"]
            return drawn.type == "profile_circle" and drawn.params["plane"] == "XY" and all(
                self.is_zero(Num(self.t, drawn.params[k])) for k in "xy")
        if shape.type in ("fillet", "chamfer", "union", "cut", "intersect"):
            return all(self.is_round(v) for v in shape.inputs.values())
        return False

    def _outline(self, profile: Shape, side: str):
        p = profile.params
        get = {k: (Num(self.t, v) if hasattr(v, "vals") else v) for k, v in p.items()}
        if profile.type == "profile_circle":
            return get[side] - get["r"], get[side] + get["r"]
        if profile.type == "profile_rect":
            half = get["w" if side == "x" else "d"] / 2
            return get[side] - half, get[side] + half
        if profile.type == "profile_polyline":
            values = [Num(self.t, point["xy".index(side)]) for point in p["points"]]
            low = high = values[0]
            for value in values[1:]:
                low, high = call(self.t, "min", low, value), call(self.t, "max", high, value)
            return low, high
        raise Unsupported(f"the extent of a {profile.type}")


def _loops(value) -> frozenset:
    if isinstance(value, dict):
        value = value.values()
    elif not isinstance(value, (list, tuple)):
        return getattr(value, "loops", frozenset())
    return frozenset().union(*map(_loops, value))


def _key(value):
    if isinstance(value, dict):
        return tuple((k, _key(v)) for k, v in sorted(value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_key(v) for v in value)
    return ("#", value.uid) if hasattr(value, "vals") else value


# ── Where a workplane stands ──────────────────────────────────────────────────

class Frame:
    """A workplane as the list of moves that carries local coordinates to the world."""

    def __init__(self, canvas: Canvas, ops=()):
        self.c, self.ops = canvas, tuple(ops)

    def then(self, op) -> Frame:
        c, ops = self.c, list(self.ops)
        if op[0] == "t" and all(c.is_zero(v) for v in op[1]):
            return self
        if op[0] == "r" and c.is_zero(op[2]):
            return self
        if op[0] == "t" and ops and ops[-1][0] == "p":
            x, y, z = op[1]
            world = (x, -z, y) if ops[-1][1] == "XZ" else (z, x, y)
            return Frame(c, [*Frame(c, ops[:-1]).then(("t", world)).ops, ops[-1]])
        if op[0] == "t" and ops and ops[-1][0] == "t":
            moved = tuple(c.num(a) + b for a, b in zip(ops[-1][1], op[1], strict=True))
            return Frame(c, ops[:-1]).then(("t", moved))
        return Frame(c, [*ops, op])

    def shift(self, x=0, y=0, z=0) -> Frame:
        return self.then(("t", (x, y, z)))

    def turn(self, axis, angle) -> Frame:
        return self.then(("r", axis, angle))

    def apart(self, other):
        """How far ``other`` lies from here, in local coordinates, if it is parallel."""
        def split(ops):
            named = ops[-1:] if ops and ops[-1][0] == "p" else ()
            rest = ops[:len(ops) - len(named)]
            shift = rest[-1][1] if rest and rest[-1][0] == "t" else (0, 0, 0)
            return rest[:-1] if rest and rest[-1][0] == "t" else rest, named, shift
        (mine, named, a), (its, its_named, b) = split(self.ops), split(other.ops)
        if named != its_named or len(mine) != len(its) or any(
                not self._same(p, q) for p, q in zip(mine, its, strict=True)):
            return None
        x, y, z = (self.c.num(q) - p for p, q in zip(a, b, strict=True))
        return {"XY": (x, y, z), "XZ": (x, z, -y), "YZ": (y, z, x)}[self.plane]

    def _same(self, p, q):
        if p[0] != q[0]:
            return False
        flat = [(*op[1:2], op[2]) if op[0] == "r" else op[1] for op in (p, q)]
        return all(a == b if isinstance(a, str) else self.c.is_zero(self.c.num(a) - b)
                   for a, b in zip(*flat, strict=True))

    @property
    def plane(self) -> str:
        return self.ops[-1][1] if self.ops and self.ops[-1][0] == "p" else "XY"

    @property
    def outer(self):
        """The moves left once a profile is drawn on the frame's own named plane."""
        return self.ops[:-1] if self.plane != "XY" else self.ops


_TURNED = {"XY": (), "XZ": (("p", "XZ"),), "YZ": (("p", "YZ"),),
           "front": (), "right": (("p", "YZ"),),
           "YX": (("r", "z", 90), ("r", "x", 180)), "bottom": (("r", "x", 180),),
           "back": (("r", "y", 180),), "left": (("r", "z", 180), ("p", "YZ")),
           "top": (("r", "x", -90),),
           "ZX": (("r", "z", 90), ("r", "x", 90), ("r", "z", 90)),
           "ZY": (("r", "y", -90),)}


def named_frame(canvas: Canvas, name: str, origin=(0, 0, 0)) -> Frame:
    if name not in _TURNED:
        raise Unsupported(f"the workplane {name}")
    return Frame(canvas).shift(*origin).__class__(
        canvas, [*Frame(canvas).shift(*origin).ops, *_TURNED[name]])


# ── Outlines ──────────────────────────────────────────────────────────────────

class Wire:
    """A closed outline in a workplane's own coordinates."""

    def __init__(self, kind, data, x=0, y=0, angle=0, frame=None, turns=()):
        self.kind, self.data, self.x, self.y, self.angle = kind, data, x, y, angle
        #: The workplane it was drawn on, and the loops it stands in, outermost first.
        self.frame, self.turns = frame, tuple(turns)

    def on(self, frame) -> Wire:
        """The same outline, remembering the workplane it was drawn on."""
        return Wire(self.kind, self.data, self.x, self.y, self.angle, frame, self.turns)

    def looped(self, turns) -> Wire:
        return Wire(self.kind, self.data, self.x, self.y, self.angle, self.frame,
                    (*turns, *self.turns))

    def at(self, canvas, x, y, angle=0) -> Wire:
        if canvas.is_zero(angle):
            return Wire(self.kind, self.data, canvas.num(self.x) + x, canvas.num(self.y) + y,
                        self.angle, self.frame, self.turns)
        if canvas.is_zero(self.x) and canvas.is_zero(self.y):
            return Wire(self.kind, self.data, x, y, canvas.num(self.angle) + angle,
                        self.frame, self.turns)
        raise Unsupported("an offset outline in a turned array")

    def points(self, canvas, at: int) -> np.ndarray:
        """The outline as a polygon at one sample setting: enough to see what lies in what."""
        def v(value):
            return float(expr_of(canvas.t, value).vals[at])
        if self.kind in ("circle", "ellipse", "polygon"):
            rx, ry = {"circle": lambda: (v(self.data["r"]),) * 2,
                      "ellipse": lambda: (v(self.data["rx"]), v(self.data["ry"])),
                      "polygon": lambda: (v(self.data["diameter"]) / 2,) * 2}[self.kind]()
            sides = self.data["sides"] if self.kind == "polygon" else 48
            a = np.linspace(0, 2 * np.pi, int(sides), endpoint=False)
            local = np.c_[rx * np.cos(a), ry * np.sin(a)]
        elif self.kind in ("rect", "slot"):
            w, d = v(self.data["w"]) / 2, v(self.data["d"]) / 2
            local = np.array([[-w, -d], [w, -d], [w, d], [-w, d]])
        elif self.kind == "polyline":
            local = np.array([[v(x), v(y)] for x, y in self.data["points"]])
        else:
            local = np.array([[v(x), v(y)] for segment in self.data["segments"]
                              for x, y in (*segment.get("through", ()), *(
                                  segment[k] for k in ("via", "to") if k in segment))])
        turn = np.radians(v(self.angle))
        spin = np.array([[np.cos(turn), np.sin(turn)], [-np.sin(turn), np.cos(turn)]])
        return local @ spin + np.array([v(self.x), v(self.y)])

    def profile(self, c: Canvas, plane: str) -> tuple[Shape, list]:
        """The profile node, and the moves still owed when the node cannot hold them."""
        x, y, e = self.x, self.y, c.e
        if e(self.angle).loops:
            axis, sign = {"XY": ("z", 1), "XZ": ("y", -1), "YZ": ("x", 1)}[plane]
            at = {"XY": (x, y, 0), "XZ": (x, 0, y), "YZ": (0, x, y)}[plane]
            return Wire(self.kind, self.data).profile(c, plane)[0], [
                ("t", at), ("r", axis, c.num(self.angle) * sign)]
        turned = not c.is_zero(self.angle)
        if self.kind == "polyline" and not turned:
            points = [[e(c.num(px) + x), e(c.num(py) + y)] for px, py in self.data["points"]]
            return c.node("profile_polyline", {"points": points, "plane": plane}), []
        if self.kind == "path" and not turned:
            def put(point):
                return [e(c.num(point[0]) + x), e(c.num(point[1]) + y)]

            segments = [{k: [put(q) for q in v] if k == "through" else
                         [e(q) for q in v] if k == "radii" else put(v)
                         for k, v in s.items()} for s in self.data["segments"]]
            return c.node("profile_path", {"segments": segments, "plane": plane}), []
        if self.kind in ("slot", "ellipse"):
            names = {"slot": {"length": "w", "width": "d"}, "ellipse": {"rx": "rx", "ry": "ry"}}
            params = {k: e(self.data[v]) for k, v in names[self.kind].items()}
            return c.node(f"profile_{self.kind}", {**params, "x": e(x), "y": e(y),
                                                   "angle": e(self.angle), "plane": plane}), []
        owed = [("t", (x, y, 0)), ("r", "z", self.angle)] if turned else []
        if turned:
            if plane != "XY":
                raise Unsupported("a turned outline on an upright plane")
            x = y = 0
        if self.kind in ("polyline", "path"):
            return Wire(self.kind, self.data).profile(c, plane)[0], owed
        keep = {"circle": ("r",), "rect": ("w", "d"), "polygon": ("diameter",)}[self.kind]
        params = {k: e(self.data[k]) for k in keep}
        if self.kind == "polygon":
            params["sides"] = c.e(self.data["sides"])
        return c.node(f"profile_{self.kind}", {**params, "x": e(x), "y": e(y),
                                               "plane": plane}), owed


def nested(canvas: Canvas, wires: list[Wire]) -> list[tuple[Wire, list[Wire]]]:
    """Which outlines are bodies and which are the holes in them, as CadQuery sorts them."""
    if len(wires) == 1:
        return [(wires[0], [])]
    at = int(np.argmax(canvas.t.mask))
    shapes = [w.points(canvas, at) for w in wires]

    def area(poly):
        x, y = poly[:, 0], poly[:, 1]
        return abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))) / 2

    def inside(point, poly):
        x, y = point
        a, b = poly, np.roll(poly, -1, axis=0)
        crosses = (a[:, 1] > y) != (b[:, 1] > y)
        with np.errstate(all="ignore"):
            at_x = (b[:, 0] - a[:, 0]) * (y - a[:, 1]) / (b[:, 1] - a[:, 1]) + a[:, 0]
        return bool(np.sum(crosses & (x < at_x)) % 2)

    areas = [area(s) for s in shapes]
    parents = [[j for j in range(len(wires)) if areas[j] > areas[i]
                and all(inside(p, shapes[j]) for p in shapes[i])] for i in range(len(wires))]
    out = [(wires[i], [wires[j] for j in range(len(wires))
                       if len(parents[j]) == len(parents[i]) + 1 and i in parents[j]])
           for i in range(len(wires)) if len(parents[i]) % 2 == 0]
    return out


__all__ = ["Canvas", "Frame", "Shape", "Wire", "arithmetic", "named_frame", "nested"]
