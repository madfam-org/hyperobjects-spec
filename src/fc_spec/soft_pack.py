"""The soft node pack: drafting nodes behind the core's node-pack interface.

The vocabulary is what a pattern cutter does: draw curves, name them as the edges of a
piece, mark it, say how it is cut, sew edges together, measure what was drawn, and solve
for the one length that makes two seams meet. ``transpile`` writes the program those nodes
stand for, a cartridge script on the ``fc`` drafting kernel, and the platform runs it in
the sandbox it already runs every cartridge in. The pack imports no kernel: like the rest
of ``fc_spec`` it is public and stands alone, and only the program it writes needs ``fc``.

Three things differ from the solid pack:

* **A graph ends in a pattern, not in parts.** Seams, materials and notes belong to the
  whole, so one node of type ``pattern`` collects them. ``outputs`` names each piece, as
  the manifest does, and that node.
* **A node may be absent.** ``when`` is a number slot on every node that makes something;
  zero means the node makes nothing, and what it feeds goes on without it.
* **Numbers travel.** A measured length can set a coordinate, so ``number`` is a socket
  type and a number slot can read one (see ``formula``).
"""

from __future__ import annotations

import json
import math
from decimal import Decimal

from hyperobject_graph import NodeSpec, ParamKind, ParamSpec, ScriptContract, SocketSpec
from hyperobject_graph.expression import parse_expression

from .formula import FormulaError, formula_to_python

PATTERN_OUTPUT = "pattern"
#: Number sockets on a node: what its slots may read from other nodes.
NUMBERS = 96
#: How many of each a node takes. Engine limits, not facts about sewing.
CURVES, EDGES, NOTCHES, INTERNALS = 64, 128, 96, 400
PIECES, SEAMS, LINES, STATES = 48, 96, 48, 12


class SoftGraphError(ValueError):
    """What the soft pack refuses, in its own words."""


def _sockets(**counts) -> dict[str, SocketSpec]:
    return {
        f"{kind}_{i}": SocketSpec(kind, required=False)
        for kind, count in counts.items() for i in range(1, count + 1)
    }


_NUMBER_SOCKETS = {f"n{i}": SocketSpec("number", required=False) for i in range(1, NUMBERS + 1)}

_KINDS = {
    "number": ParamKind("number", True, True, "a number slot"),
    "point": ParamKind("point", False, True, "[x, y], each a number slot"),
    "points": ParamKind("points", False, True, "points, each optional by ['when', slot, point]"),
    "name": ParamKind("name", False, False, "plain text"),
    "text": ParamKind("text", False, True, "text, or ['text', part, ...]"),
    "allowances": ParamKind("allowances", False, True, "[edge name, number slot] pairs"),
    "edges": ParamKind("edges", False, True, "[piece name, edge name] pairs"),
    "data": ParamKind("data", False, True, "['object', [key, value], ...]"),
    "refusals": ParamKind("refusals", False, True, "[number slot, message] pairs"),
}


def _node(output, inputs=None, numbers=True, optional=True, **params) -> NodeSpec:
    specs = {}
    for name, (kind, default) in params.items():
        contract = _KINDS[kind]
        specs[name] = ParamSpec(kind, default, contract.bindable, contract.expr)
    if optional:
        specs["when"] = ParamSpec("number", 1, True, True)
    return NodeSpec("", output, specs, {**(inputs or {}), **(_NUMBER_SOCKETS if numbers else {})})


_ORIGIN = [0, 0]
NODES: dict[str, NodeSpec] = {
    # Curves
    "line": _node("curve", start=("point", _ORIGIN), end=("point", [100, 0])),
    "polyline": _node("curve", points=("points", [[0, 0], [100, 0]])),
    "bezier": _node("curve", start=("point", _ORIGIN), control_1=("point", [30, 0]),
                    control_2=("point", [70, 0]), end=("point", [100, 0])),
    "bezier_run": _node("curve", start=("point", _ORIGIN), control_1=("point", [30, 0]),
                        control_2=("point", [70, 0]), end=("point", [100, 0]),
                        flatness=("number", 0.2)),
    "curve_through": _node("curve", start=("point", _ORIGIN), end=("point", [100, 0]),
                           bulge=("number", 0.25), side=("number", 1)),
    # The parts of a piece
    "edge": _node("edge", _sockets(curve=CURVES), name=("text", "edge")),
    "notch": _node("notch", edge=("text", ""), at=("number", 0.5), label=("text", "")),
    "notch_row": _node("notch", {"unknown": SocketSpec("number")},
                       edge=("text", ""), at=("number", 0.5), label=("text", ""),
                       first=("number", 0), **{"while": ("number", 0)}),
    "internal": _node("internal", {"trace": SocketSpec("trace", required=False)},
                      label=("text", ""), points=("points", []), kind=("text", "marking")),
    "internal_row": _node("internal", {"unknown": SocketSpec("number")},
                          first=("number", 0), stop=("number", 1), keep=("number", 1),
                          label=("text", ""),
                          points=("points", []), kind=("text", "marking")),
    "trace": _node("trace", {"edge": SocketSpec("edge")}, start=("number", 0),
                   end=("number", 1), count=("number", 13), offset=("number", 0),
                   flatness=("number", 0.2)),
    "grainline": _node("grainline", start=("point", _ORIGIN), end=("point", [0, 100])),
    "cut": _node("cut", quantity=("number", 1), on_fold=("number", 0),
                 fold_edge=("text", ""), mirror=("number", 0)),
    "piece": _node(
        "piece",
        _sockets(edge=EDGES, notch=NOTCHES, internal=INTERNALS, grainline=4, cut=4),
        name=("text", "piece"), label=("text", ""), seam_allowance=("number", 10),
        allowances=("allowances", []),
    ),
    # The whole
    "seam": _node("seam", side_a=("edges", []), side_b=("edges", []),
                  tolerance=("number", 1.5), ease=("number", 0.0)),
    "material": _node("material", line=("data", ["object"])),
    "notes": _node("notes", entries=("data", ["object"])),
    "pattern": _node(
        "pattern",
        _sockets(piece=PIECES, seam=SEAMS, material=LINES, notes=4),
        optional=False, name=("text", "pattern"), refuse=("refusals", []),
    ),
    # Numbers
    "value": _node("number", optional=False, value=("number", 0)),
    "measure_length": _node("number", {"edge": SocketSpec("edge"), **_sockets(edge=EDGES)},
                            optional=False, flatness=("number", 0.2)),
    "measure_area": _node("number", _sockets(edge=EDGES), optional=False,
                          flatness=("number", 0.2)),
    "measure_point": _node("number", {"edge": SocketSpec("edge")}, optional=False,
                           at=("number", 0.5), read=("name", "x"), flatness=("number", 0.2)),
    "unknown": _node("number", numbers=False, optional=False),
    "solve": _node("number", {"unknown": SocketSpec("number")}, optional=False,
                   low=("number", 0), high=("number", 100), steps=("number", 48),
                   raise_when=("number", 0), take=("name", "middle")),
    "settle": _node(
        "states", {
            f"unknown_{i}": SocketSpec("number", required=False) for i in range(1, STATES + 1)},
        optional=False, turns=("number", 40), stop=("number", 0),
        **{f"start_{i}": ("number", 0) for i in range(1, STATES + 1)},
        **{f"next_{i}": ("number", 0) for i in range(1, STATES + 1)}),
    "settled": _node("number", {"states": SocketSpec("states")}, numbers=False, optional=False,
                     state=("number", 1), read=("name", "after")),
}
NODES = {name: NodeSpec(name, s.output, s.params, s.inputs) for name, s in NODES.items()}

MEASURED = {"x": "[0].x", "y": "[0].y", "tangent_x": "[1].x", "tangent_y": "[1].y"}
TAKEN = ("low", "high", "middle", "last")

#: The names the written program defines or calls. A setting may not take one.
RESERVED = frozenset({
    "fc", "math", "result", "pattern", "pattern_set", "PARAM", "NODES", "MADE", "ALONG",
    "abs", "all", "any", "bool", "dict", "float", "format", "int", "len", "max", "min",
    "pow", "range", "round", "str", "zip", "isinstance", "list", "NameError", "ValueError",
})
SCRIPT_CONTRACT = ScriptContract(
    languages={"fc": (".py",)}, outputs=("pattern",), part_parameter="target_piece",
    reserved=frozenset({"fc", "math"}),
)

_PRELUDE = '''\
import math

import fc


def PARAM(getter, default):
    """An injected setting, or its default."""
    try:
        value = getter()
        return default if value is None else value
    except NameError:
        return default


def _option(value, table):
    """The number an option stands for."""
    return table[str(value)] if str(value) in table else float(value)


def _choose(condition, yes, no):
    """Both sides are worked out, as the graph's expressions do."""
    return yes if condition else no


def _floordiv(a, b):
    return a // b


def _points(*points):
    return [p for p in points if p is not None]


def _present(*made):
    return [m for m in made if m is not None]


def _marks(limit, *made):
    """Rows fill a single place in the piece in the order they were drawn."""
    marks = []
    for mark in _present(*made):
        marks.extend(mark if isinstance(mark, list) else [mark])
        if len(marks) > limit:
            raise ValueError("a piece exceeds its marking or notch budget")
    return marks


def _notches(unknown, moving, first, matches, make):
    if int(first) != first:
        raise ValueError("a notch row needs a whole first index")
    out = []
    for index in range(int(first), int(first) + 97):
        for node in moving:
            MADE.pop(node, None)
        MADE[unknown] = index
        if not matches():
            break
        if len(out) >= 96:
            raise ValueError("a notch row exceeds 96 notches")
        out.append(make())
    for node in moving:
        MADE.pop(node, None)
    return out


def _row(unknown, moving, first, stop, make):
    if int(first) != first or int(stop) != stop or stop - first > 400:
        raise ValueError("an internal row needs whole bounds and at most 400 marks")
    out = []
    for index in range(int(first), int(stop)):
        for node in moving:
            MADE.pop(node, None)
        MADE[unknown] = index
        mark = make()
        if mark is not None:
            out.append(mark)
    for node in moving:
        MADE.pop(node, None)
    return out


def _only(*made):
    """The one that is there, if any is."""
    there = _present(*made)
    if len(there) > 1:
        raise ValueError("two nodes fill a place meant for one")
    return there[0] if there else None


def _edge(name, *curves):
    return fc.Edge(name, [segment for curve in curves if curve for segment in curve])


def _run(points):
    return [fc.Line(points[i], points[i + 1]) for i in range(len(points) - 1)]


def _accept(*refusals):
    for refused, why in refusals:
        if refused():
            raise ValueError(why)
    return True


def _pattern(name, pieces, seams, materials, notes):
    pattern = fc.PatternSet(name)
    for piece in pieces:
        pattern.add(piece)
    for side_a, side_b, tolerance, ease in seams:
        pattern.declare_seam(side_a, side_b, tol=tolerance, ease=ease)
    pattern.bom = materials
    pattern.metadata = {key: value for part in notes for key, value in part.items()}
    return pattern


MADE = {}
ALONG = {}


def _use(node):
    """What a node makes. It is made once, when first asked for."""
    if node not in MADE:
        MADE[node] = NODES[node]()
    return MADE[node]


def _along(edge, at, flatness):
    """The point and direction at a fraction of an edge, worked out once for all four."""
    held = ALONG.get((at, flatness))
    if held is None or held[0] is not edge:
        held = ALONG[at, flatness] = edge, edge.point_at_fraction(at, flatness)
    return held[1]


def _trace(edge, start, end, count, offset, flatness):
    """Points spaced evenly along an edge, moved to its left by ``offset``."""
    out = []
    for i in range(int(count)):
        spot, along = _along(edge, start + (end - start) * i / (count - 1), flatness)
        out.append(fc.P(spot.x - along.y * offset, spot.y + along.x * offset))
    return out


def _settle(unknowns, moving, turns, start, turn):
    """Refine some numbers together, ``turns`` times or until a turn says stop."""
    before = after = start
    for _ in range(turns):
        before = after
        for node in moving:
            MADE.pop(node, None)
        MADE.update(zip(unknowns, before))
        stop, after = turn()
        if stop:
            break
    for node in moving:
        MADE.pop(node, None)
    return {"before": before, "after": after}


def _solve(unknown, moving, low, high, steps, raise_when, take):
    """Halve the interval ``steps`` times, keeping the half the answer is in."""
    middle = (low + high) / 2.0
    for _ in range(steps):
        middle = (low + high) / 2.0
        for node in moving:
            MADE.pop(node, None)
        MADE[unknown] = middle
        if raise_when():
            low = middle
        else:
            high = middle
    for node in moving:
        MADE.pop(node, None)
    return {"low": low, "high": high, "middle": (low + high) / 2.0, "last": middle}[take]
'''


_BEZIER_RUN = '''
def _bezier_run(a, b, c, d, flatness):
    """Bound the control box before subdividing, then check the actual line count."""
    if not 0.01 <= flatness <= 1:
        raise ValueError("a bezier run needs flatness between 0.01 and 1 mm")
    for axis in ((a.x, b.x, c.x, d.x), (a.y, b.y, c.y, d.y)):
        if not all(math.isfinite(x) for x in axis) or max(axis) - min(axis) > 8192 * flatness:
            raise ValueError("a bezier run needs a finite control box within 8192 flatness units")
    points = fc.Bezier(a, b, c, d).flatten(flatness)
    if not 2 <= len(points) <= 129:
        raise ValueError("a bezier run needs between 1 and 128 lines")
    return _run(points)
'''


def plain_number(value: float) -> str:
    """A number as the expression dialect writes it: digits, no exponent."""
    if float(value) == int(value) and abs(value) < 1e15:
        return str(int(value))
    return format(Decimal(repr(float(value))), "f")


# ── Slots, to Python ──────────────────────────────────────────────────────────

_ARITH = {"+": "+", "-": "-", "*": "*", "/": "/"}


def _expression(tree: tuple) -> str:
    """A core expression's syntax tree as Python, with the dialect's strict ``?:``."""
    head = tree[0]
    if head == "number":
        return repr(tree[1])
    if head == "name":
        return tree[1]
    if head == "unary":
        return f"({'not ' if tree[1] == '!' else tree[1]}{_expression(tree[2])})"
    if head == "arith":
        left, right = _expression(tree[2]), _expression(tree[3])
        if tree[1] == "%":
            return f"math.fmod({left}, {right})"
        return f"({left} {_ARITH[tree[1]]} {right})"
    if head == "compare":
        operator = tree[1][:2] if tree[1] in ("===", "!==") else tree[1]
        return f"({_expression(tree[2])} {operator} {_expression(tree[3])})"
    if head in ("and", "or"):
        word = "all" if head == "and" else "any"
        return f"{word}([{_expression(tree[1])}, {_expression(tree[2])}])"
    return f"_choose({_expression(tree[1])}, {_expression(tree[2])}, {_expression(tree[3])})"


class _Writer:
    """One node's parameters as Python source."""

    def __init__(self, node: dict, bindings: dict, spec: NodeSpec):
        self.id, self.inputs = node["id"], node.get("inputs") or {}
        self.params, self.spec, self.bindings = node.get("params") or {}, spec, bindings
        self.read: set[str] = set()

    def fail(self, message):
        raise SoftGraphError(f"node '{self.id}': {message}")

    def value(self, name):
        return self.params.get(name, self.spec.params[name].default)

    def number(self, name) -> str:
        bound = self.bindings.get((self.id, name))
        return bound if bound is not None else self.slot(self.value(name))

    def slot(self, value) -> str:
        if isinstance(value, bool):
            return repr(value)
        if isinstance(value, (int, float)):
            if not math.isfinite(value):
                self.fail("a number must be finite")
            return repr(value)
        if isinstance(value, dict) and set(value) == {"expr"}:
            return _expression(parse_expression(value, f"node '{self.id}'"))
        if isinstance(value, dict) and set(value) == {"input"}:
            socket = value["input"]
            if socket not in _NUMBER_SOCKETS or socket not in self.inputs:
                self.fail(f"reads number input {socket!r}, which is not connected")
            self.read.add(socket)
            return f"_use({self.inputs[socket]!r})"
        if isinstance(value, list) and len(value) >= 2 and value[0] == "formula":
            try:
                return formula_to_python(value[1], [self.slot(v) for v in value[2:]])
            except FormulaError as exc:
                self.fail(str(exc))
        return self.fail(f"{value!r} is not a number slot")

    def point(self, value) -> str:
        if not isinstance(value, list) or len(value) != 2:
            self.fail(f"{value!r} is not a point")
        return f"fc.P({self.slot(value[0])}, {self.slot(value[1])})"

    def points(self, value) -> str:
        if not isinstance(value, list):
            self.fail("points are a list")
        out = []
        for item in value:
            if isinstance(item, list) and len(item) == 3 and item[0] == "when":
                out.append(f"({self.point(item[2])} if {self.slot(item[1])} else None)")
            else:
                out.append(self.point(item))
        return f"_points({', '.join(out)})"

    def text(self, value) -> str:
        if isinstance(value, str):
            return repr(value)
        if not isinstance(value, list) or not value:
            self.fail(f"{value!r} is not text")
        if value[0] == "text":
            return "(" + " + ".join(["''", *(self.text(v) for v in value[1:])]) + ")"
        if value[0] in ("number", "integer", "value") and len(value) == 3 \
                and isinstance(value[2], str):
            make = {"number": "float", "integer": "int", "value": ""}[value[0]]
            return f"format({make}({self.slot(value[1])}), {value[2]!r})"
        if value[0] == "choose" and len(value) == 4:
            return (f"({self.text(value[2])} if {self.slot(value[1])} "
                    f"else {self.text(value[3])})")
        return self.fail(f"{value!r} is not text")

    def data(self, value) -> str:
        if value is None or isinstance(value, (bool, int, float, str)):
            return repr(value)
        if isinstance(value, list) and value:
            head, rest = value[0], value[1:]
            if head == "object":
                parts = []
                for entry in rest:
                    if len(entry) == 4 and entry[0] == "when":
                        parts.append(f"**({{{entry[2]!r}: {self.data(entry[3])}}} "
                                     f"if {self.slot(entry[1])} else {{}})")
                    else:
                        parts.append(f"{entry[0]!r}: {self.data(entry[1])}")
                return "{" + ", ".join(parts) + "}"
            if head == "list":
                parts = []
                for entry in rest:
                    if isinstance(entry, list) and len(entry) == 3 and entry[0] == "when":
                        parts.append(f"*([{self.data(entry[2])}] if {self.slot(entry[1])} else [])")
                    else:
                        parts.append(self.data(entry))
                return "[" + ", ".join(parts) + "]"
            if head == "text":
                return self.text(value)
            if head in ("number", "integer", "boolean", "value") and len(rest) == 1:
                make = {"number": "float", "integer": "int", "boolean": "bool", "value": ""}[head]
                return f"{make}({self.slot(rest[0])})"
            if head == "choose" and len(rest) == 3:
                return (f"({self.data(rest[1])} if {self.slot(rest[0])} "
                        f"else {self.data(rest[2])})")
        return self.fail(f"{value!r} is not data")

    def pairs(self, value) -> str:
        """Edge references: ``[[piece, edge], ...]``, each optional."""
        out = []
        for item in value:
            if len(item) == 3 and item[0] == "when":
                piece, edge = item[2]
                out.append(f"(({self.text(piece)}, {self.text(edge)}) "
                           f"if {self.slot(item[1])} else None)")
            else:
                out.append(f"({self.text(item[0])}, {self.text(item[1])})")
        return f"_present({', '.join(out)})"

    def allowances(self, value) -> str:
        parts = []
        for item in value:
            if len(item) == 4 and item[0] == "when":
                parts.append(f"**({{{self.text(item[2])}: {self.slot(item[3])}}} "
                             f"if {self.slot(item[1])} else {{}})")
            else:
                parts.append(f"{self.text(item[0])}: {self.slot(item[1])}")
        return "{" + ", ".join(parts) + "}"

    def made(self, kind) -> str:
        """Everything connected to ``kind_1``, ``kind_2`` ..., in socket order."""
        names = sorted((s for s in self.inputs if s.startswith(f"{kind}_")),
                       key=lambda s: int(s.rsplit("_", 1)[1]))
        return ", ".join(f"_use({self.inputs[s]!r})" for s in names)


def _program_of(w: _Writer, kind: str, moving: list[str]) -> str:
    """The Python expression one node stands for."""
    v = w.value
    if kind == "line":
        return f"[fc.Line({w.point(v('start'))}, {w.point(v('end'))})]"
    if kind == "polyline":
        return f"_run({w.points(v('points'))})"
    if kind in ("bezier", "bezier_run"):
        corners = ", ".join(w.point(v(p)) for p in ("start", "control_1", "control_2", "end"))
        if kind == "bezier_run":
            return f"_bezier_run({corners}, {w.number('flatness')})"
        return f"[fc.Bezier({corners})]"
    if kind == "curve_through":
        return (f"[fc.curve_through({w.point(v('start'))}, {w.point(v('end'))}, "
                f"bulge={w.number('bulge')}, side={w.number('side')})]")
    if kind == "edge":
        return f"_edge({w.text(v('name'))}, {w.made('curve')})"
    if kind in ("notch", "notch_row"):
        mark = f"fc.Notch({w.text(v('edge'))}, {w.number('at')}, {w.text(v('label'))})"
        if kind == "notch_row":
            return (f"_notches({w.inputs['unknown']!r}, {moving!r}, {w.number('first')}, "
                    f"lambda: {w.number('while')}, lambda: {mark})")
        return mark
    if kind in ("internal", "internal_row"):
        points = w.points(v("points"))
        if "trace" in w.inputs:
            points = f"{points} + (_use({w.inputs['trace']!r}) or [])"
        mark = f"fc.Internal({w.text(v('label'))}, {points}, kind={w.text(v('kind'))})"
        if kind == "internal_row":
            return (f"_row({w.inputs['unknown']!r}, {moving!r}, {w.number('first')}, "
                    f"{w.number('stop')}, lambda: {mark} if {w.number('keep')} else None)")
        return mark
    if kind == "trace":
        return (f"_trace(_use({w.inputs['edge']!r}), {w.number('start')}, {w.number('end')}, "
                f"{w.number('count')}, {w.number('offset')}, {w.number('flatness')})")
    if kind == "grainline":
        return f"fc.Grainline({w.point(v('start'))}, {w.point(v('end'))})"
    if kind == "cut":
        return (f"fc.CutSpec(quantity=int({w.number('quantity')}), "
                f"on_fold=bool({w.number('on_fold')}), "
                f"fold_edge={w.text(v('fold_edge'))} or None, "
                f"mirror=bool({w.number('mirror')}))")
    if kind == "piece":
        return (f"fc.Piece({w.text(v('name'))}, _present({w.made('edge')}), "
                f"seam_allowance={w.number('seam_allowance')}, "
                f"allowances={w.allowances(v('allowances'))}, "
                f"notches=_marks({NOTCHES}, {w.made('notch')}), "
                f"grainline=_only({w.made('grainline')}), "
                f"internals=_marks({INTERNALS}, {w.made('internal')}), cut=_only({w.made('cut')}), "
                f"label={w.text(v('label'))} or None)")
    if kind == "seam":
        return (f"({w.pairs(v('side_a'))}, {w.pairs(v('side_b'))}, "
                f"{w.number('tolerance')}, {w.number('ease')})")
    if kind in ("material", "notes"):
        return w.data(v("line" if kind == "material" else "entries"))
    if kind == "pattern":
        refusals = ", ".join(f"(lambda: {w.slot(c)}, {why!r})" for c, why in v("refuse"))
        return (f"_accept({refusals}) and "
                f"_pattern({w.text(v('name'))}, _present({w.made('piece')}), "
                f"_present({w.made('seam')}), _present({w.made('material')}), "
                f"_present({w.made('notes')}))")
    if kind == "value":
        return w.number("value")
    if kind == "unknown":
        return "_unknown()"
    if kind == "solve":
        if v("take") not in TAKEN:
            w.fail(f"'take' is one of {list(TAKEN)}")
        steps = v("steps")
        if not isinstance(steps, int) or not 1 <= steps <= 200:
            w.fail("'steps' is a whole number from 1 to 200")
        return (f"_solve({w.inputs['unknown']!r}, {moving!r}, {w.number('low')}, "
                f"{w.number('high')}, {steps}, lambda: {w.number('raise_when')}, {v('take')!r})")
    if kind == "settle":
        turns = v("turns")
        if not isinstance(turns, int) or not 1 <= turns <= 200:
            w.fail("'turns' is a whole number from 1 to 200")
        states = [i for i in range(1, STATES + 1) if f"unknown_{i}" in w.inputs]
        unknowns = [w.inputs[f"unknown_{i}"] for i in states]
        start, after = ("".join(f"{w.number(f'{part}_{i}')}, " for i in states)
                        for part in ("start", "next"))
        return (f"_settle({unknowns!r}, {moving!r}, {turns}, ({start}), "
                f"lambda: ({w.number('stop')}, ({after})))")
    if kind == "settled":
        if v("read") not in ("before", "after") or not isinstance(v("state"), int):
            w.fail("'state' is a whole number and 'read' is 'before' or 'after'")
        return f"_use({w.inputs['states']!r})[{v('read')!r}][{v('state') - 1}]"
    flat = w.number("flatness")
    if kind == "measure_length":
        edge = f"_use({w.inputs['edge']!r})"
        if outline := w.made("edge"):
            if w.inputs["edge"] not in (i for s, i in w.inputs.items() if s.startswith("edge_")):
                w.fail("the measured edge must belong to its outline")
            edge = f"fc.Piece('measured', _present({outline})).edge({edge}.name)"
        return f"{edge}.length({flat})"
    if kind == "measure_area":
        return f"fc.Piece('measured', _present({w.made('edge')})).area({flat})"
    if v("read") not in MEASURED:
        w.fail(f"'read' is one of {sorted(MEASURED)}")
    return (f"_along(_use({w.inputs['edge']!r}), {w.number('at')}, {flat})"
            f"{MEASURED[v('read')]}")


def _downstream(nodes: dict[str, dict], start: str) -> list[str]:
    """Every node that moves when ``start`` does, itself included."""
    moving = {start}
    changed = True
    while changed:
        changed = False
        for node_id, node in nodes.items():
            if node_id not in moving and moving & set((node.get("inputs") or {}).values()):
                moving.add(node_id)
                changed = True
    return sorted(moving)


def transpile(pack_doc: dict, bindings: dict, source_name: str = "graph") -> str:
    """The cartridge script a validated soft graph stands for."""
    nodes = {n["id"]: n for n in pack_doc["nodes"]}
    ends = [i for i, n in nodes.items() if n["type"] == "pattern"]
    outputs = pack_doc["outputs"]
    if len(ends) != 1 or outputs.get(PATTERN_OUTPUT) != ends[0]:
        raise SoftGraphError(
            f"{source_name}: a soft graph has one 'pattern' node, and its '{PATTERN_OUTPUT}' "
            f"output names it")
    # The pattern is evaluated as a whole. Comparing its pieces at runtime
    # cannot detect an invented output alias or two names swapped in the file.
    expected = {PATTERN_OUTPUT: ends[0]}
    for socket, node_id in (nodes[ends[0]].get("inputs") or {}).items():
        if not socket.startswith("piece_"):
            continue
        name = (nodes[node_id].get("params") or {}).get("name", "piece")
        if not isinstance(name, str) or name in expected:
            raise SoftGraphError(
                f"{source_name}: each output piece needs a distinct, fixed name")
        expected[name] = node_id
    if outputs != expected:
        raise SoftGraphError(
            f"{source_name}: each piece must be output once under its own name")

    lines = [repr(f"Written from {source_name} by the soft node pack. Edit the graph."),
             _PRELUDE]
    if any(node["type"] == "bezier_run" for node in nodes.values()):
        lines.append(_BEZIER_RUN)
    for name, spec in (pack_doc.get("parameters") or {}).items():
        read = f"PARAM(lambda: {name}, {spec['default']!r})"
        table = spec.get("map")
        lines.append(f"{name} = _option({read}, {json.dumps(table)})" if table
                     else f"{name} = {read}")
    for entry in pack_doc.get("derived") or []:
        tree = parse_expression({"expr": entry["expr"]}, entry["id"])
        lines.append(f"{entry['id']} = {_expression(tree)}")

    lines.append("\n\ndef _unknown():\n    raise ValueError('an unknown is read outside "
                 "the solve that owns it')\n\n")
    lines.append("NODES = {")
    for node_id, node in nodes.items():
        spec = NODES[node["type"]]
        writer = _Writer(node, bindings, spec)
        owned = [n for s, n in writer.inputs.items() if s.split("_")[0] == "unknown"]
        if node["type"] in ("internal_row", "notch_row") and any(
                nodes[n]["type"] != "unknown" for n in owned):
            writer.fail("a row needs an unknown for its index")
        moving = sorted({m for u in owned for m in _downstream(nodes, u)} - {node_id})
        made = _program_of(writer, node["type"], moving)
        if "when" in spec.params and ("when" in writer.params or (node_id, "when") in bindings):
            made = f"{made} if {writer.number('when')} else None"
        idle = sorted(set(writer.inputs) & set(_NUMBER_SOCKETS) - writer.read)
        if idle:
            writer.fail(f"number input {idle[0]!r} is connected and never read")
        lines.append(f"    {node_id!r}: lambda: {made},")
    lines.append("}")
    lines.append(f"result = _use({ends[0]!r})\n")
    return "\n".join(lines)


class SoftPack:
    """``hyperobject_graph.NodePack`` for the soft commons."""

    kernel = "soft"
    name = "fashion-cabinet-soft"
    version = "1.2.0"
    socket_types = frozenset(s.output for s in NODES.values())
    output_types = frozenset({"piece", "pattern"})
    fan_out: dict[str, int] = {}
    reserved_identifiers = RESERVED
    script = SCRIPT_CONTRACT
    embedded_scripts = False

    def catalogue(self):
        return NODES

    def param_kinds(self):
        return _KINDS

    def transpile(self, pack_doc: dict, bindings: dict, source_name: str) -> str:
        return transpile(pack_doc, bindings, source_name)


SOFT_PACK = SoftPack()

__all__ = ["NODES", "PATTERN_OUTPUT", "SOFT_PACK", "SoftGraphError", "SoftPack", "transpile"]
