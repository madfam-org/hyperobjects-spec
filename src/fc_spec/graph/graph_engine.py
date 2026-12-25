"""The soft graph engine: a garment drafted as a node graph → a program for ``fc_runner``.

A graph (``*.graph.json``, format 1.2, ``kernel: soft``) says how a pattern is drafted with
the words a pattern cutter uses: a point, a line, a curve, a piece, its seam allowance, its
notches, its grain line, a line measured, a curve bent until it is long enough. This module
turns one into a script for the drafting kernel, and the script runs in the same sandbox as
every cartridge. It draws nothing itself.

What is common to every graph (the format, typed sockets, formulas, cycles, provenance) is
checked by the shared core, ``hyperobject_graph``, before this module sees the document; see
``NODE_TYPES`` for what is particular to garments. The keystone (``hyperobjects-spec``)
vendors this file by hash, so what it proves about a graph is about this program.

How a graph becomes a pattern:

* every node is worked out at most once, and only when something needs it, so the side of a
  choice that is not taken may be impossible to draw;
* ``outputs`` lists the pieces in order. ``target_piece`` may name one of them; anything
  else asks for the whole set;
* ``seam``, ``materials``, ``facts`` and ``refuse`` nodes have no output to follow. The
  engine collects them all: a seam is declared when all its pieces are in the set.
"""

from __future__ import annotations

import builtins
import json

from hyperobject_graph.errors import GraphCoreError
from hyperobject_graph.expression import is_expression, parse_expression

ENGINE_VERSION = "1.0.0"

#: Numbers a node takes in through its number sockets; its formulas read them by letter.
LETTERS = tuple("abcdefghjlmnopqrstuw")
#: The number of a copy, and the number of a point along a line.
COPY, POINT = "i", "k"
#: What a ``fit`` tries, and how long the lines drawn with it are.
TRIED, DRAWN = "v", ("drawn", "drawn_2", "drawn_3")
#: A place along an edge, and the way the edge runs there.
PLACE = ("x", "y", "dx", "dy")
RESERVED = frozenset({"fc", "math", "result", "target_piece", *LETTERS, COPY, POINT, TRIED,
                      *DRAWN, *PLACE})
MOST_EDGES, MOST_IN_A_SEAM, MOST_FOLLOWED = 48, 12, 4
_DEEPEST = 60


# ── The vocabulary ────────────────────────────────────────────────────────────

def _kind(literal, expr=True, reads=LETTERS):
    return {"bindable": False, "expr": expr, "literal": literal,
            **({"reads": list(reads)} if expr else {})}


PARAM_KINDS = {
    "number": _kind("a number"),
    "condition": _kind("true, false or a formula"),
    "name": _kind("a plain name", expr=False),
    "word": _kind("one of a few words", expr=False),
    "text": _kind("a text, or a list of its parts: texts, [formula, decimals] and "
                  "[\"if\", formula, text, text]"),
    "position": _kind("[x, y]"),
    "steps": _kind("a list of [\"line\", x, y], [\"curve\", x1, y1, x2, y2, x, y] and "
                   "[\"bow\", bulge, x, y], the last one without its x, y; also [\"each\", "
                   "count, step], where k counts, and [\"if\", formula, step]",
                   reads=(*LETTERS, POINT)),
    "copied_text": _kind("a text, where i counts the copies", reads=(*LETTERS, COPY)),
    "copied_number": _kind("a number, where i counts the copies", reads=(*LETTERS, COPY)),
    "copied_points": _kind("a list of [x, y]; [\"each\", count, x, y], where k counts the points; "
                           "and [\"along\", edge socket, count, share, x, y], where x, y is the "
                           "place that share of the way along the edge and dx, dy the way it runs "
                           "there; i counts the copies", reads=(*LETTERS, COPY, POINT, *PLACE)),
    "marks": _kind("a list of [edge, share of its length, text, copies, when], where i counts "
                   "the copies", reads=(*LETTERS, COPY)),
    "widths": _kind("a list of [edge, width, when]"),
    "sides": _kind("a list of [piece, edge]", expr=False),
    "materials": _kind("a list of [item, quantity, unit, note, when]"),
    "facts": _kind("a list of [[name, …], value, when]", reads=(*LETTERS, COPY)),
    "sets": _kind("a list of [mode, [piece, …]]: the pieces drawn when that mode "
                  "is asked for", expr=False),
    "tried_number": _kind("a number, where v is the value tried and drawn the length it gives",
                          reads=(*LETTERS, TRIED, *DRAWN)),
    "tried_steps": _kind("a line that starts [\"from\", x, y], where v is the value tried",
                         reads=(*LETTERS, TRIED, POINT)),
}


def _param(kind, default=None):
    return {"kind": kind, "default": default, "bindable": False,
            "expr": PARAM_KINDS[kind]["expr"]}


def _node(output, inputs=None, **params):
    numbers = {letter: {"type": "number", "required": False} for letter in LETTERS}
    return {"output": output, "inputs": {**(inputs or {}), **numbers}, "params": params}


def _optional(kind, name, count, first=1):
    return {f"{name}_{n}": {"type": kind, "required": n < first} for n in range(1, count + 1)}


_ENDS = {"from": "point", "to": "point"}
_PIECE = {"piece": "piece"}

NODE_TYPES = {
    # Drawing
    "point": _node("point", x=_param("number", 0), y=_param("number", 0)),
    "line": _node("edge", _ENDS, name=_param("name", "")),
    "curve": _node("edge", _ENDS, name=_param("name", ""), handle_1=_param("position", [0, 0]),
                   handle_2=_param("position", [0, 0])),
    "bow": _node("edge", _ENDS, name=_param("name", ""), bulge=_param("number", 0.25)),
    "path": _node("edge", _ENDS, name=_param("name", ""), steps=_param("steps", []),
                  straight_within=_param("number", 0)),
    "either_edge": _node("edge", {"if_true": "edge", "if_false": "edge"},
                         when=_param("condition", True)),
    # The piece and what is marked on it
    "piece": _node("piece", {**_optional("edge", "edge", MOST_EDGES, first=2)},
                   name=_param("name", ""), label=_param("text", "")),
    "seam_allowance": _node("piece", _PIECE, width=_param("number", 10),
                            edges=_param("widths", [])),
    "notches": _node("piece", _PIECE, marks=_param("marks", [])),
    "grain_line": _node("piece", _PIECE, start=_param("position", [0, 0]),
                        end=_param("position", [0, 100]), when=_param("condition", True)),
    "marking": _node("piece", {**_PIECE, **_optional("edge", "edge", MOST_FOLLOWED, first=0)},
                     tolerance=_param("number", 0.2), label=_param("copied_text", ""),
                     kind=_param("word", "marking"), points=_param("copied_points", []),
                     copies=_param("number", 1), when=_param("copied_number", True)),
    "cut": _node("piece", _PIECE, quantity=_param("number", 1), on_fold=_param("condition", False),
                 fold_edge=_param("text", ""), mirror=_param("condition", False)),
    "either_piece": _node("piece", {"if_true": "piece", "if_false": "piece"},
                          when=_param("condition", True)),
    "optional_piece": _node("piece", _PIECE, when=_param("condition", True)),
    # Measuring
    "measure": _node("number", {"edge": "edge"}, tolerance=_param("number", 0.2)),
    "area": _node("number", _PIECE, tolerance=_param("number", 0.2),
                  even_undrawn=_param("condition", False)),
    "along": _node("number", {"edge": "edge"}, at=_param("number", 0.5),
                   read=_param("word", "x"), tolerance=_param("number", 0.2)),
    "value": _node("number", value=_param("number", 0)),
    "fit": _node("number", low=_param("number", 0), high=_param("number", 1),
                 line=_param("tried_steps", []), line_2=_param("tried_steps", []),
                 line_3=_param("tried_steps", []), tolerance=_param("number", 0.2),
                 makes=_param("tried_number", {"expr": "drawn"}),
                 target=_param("tried_number", 0), within=_param("number", 0),
                 narrowed_to=_param("number", 0)),
    # The whole set
    "seam": _node("seam", {**_optional("edge", "this", MOST_IN_A_SEAM, first=2),
                           **_optional("edge", "that", MOST_IN_A_SEAM, first=2)},
                  tolerance=_param("number", 1.5), ease=_param("number", 0),
                  when=_param("condition", True)),
    "materials": _node("materials", lines=_param("materials", [])),
    "facts": _node("facts", pattern=_param("name", ""), sets=_param("sets", []),
                   entries=_param("facts", [])),
    "refuse": _node("rule", when=_param("condition", False), say=_param("text", "")),
}
#: Nodes whose output nothing takes: the engine collects them.
COLLECTED = ("refuse", "seam", "materials", "facts")
MARKING_KINDS = ("marking", "drill", "trace", "dart", "fold", "cut")
SOCKET_TYPES = frozenset({"point", "edge", "piece", "number", "seam", "materials", "facts",
                          "rule"})


def catalogue() -> dict:
    """The vocabulary as the JSON every editor and the shared core read."""
    return {"engine_version": ENGINE_VERSION, "kernel": "soft", "param_kinds": PARAM_KINDS,
            "nodes": NODE_TYPES}


# ── Formulas ──────────────────────────────────────────────────────────────────

def _fail(where: str, message: str) -> GraphCoreError:
    return GraphCoreError(f"{where}: {message}", code="soft-graph")


def _python(tree, names: dict, where: str) -> str:
    """Python for a formula's syntax tree. ``names`` maps what it reads to what holds it."""
    head = tree[0]
    if head == "number":
        return repr(tree[1])
    if head == "name":
        if tree[1] not in names:
            raise _fail(where, f"reads {tree[1]!r}, which is not connected or declared")
        return names[tree[1]]
    parts = [_python(child, names, where) for child in tree[1:] if isinstance(child, tuple)]
    if head == "unary":
        return f"(not _truth({parts[0]}))" if tree[1] == "!" else f"({tree[1]}float({parts[0]}))"
    if head == "arith":
        if tree[1] in "/%":
            return f"_{'divide' if tree[1] == '/' else 'remainder'}({parts[0]}, {parts[1]})"
        return f"(float({parts[0]}) {tree[1]} float({parts[1]}))"
    if head == "compare":
        if tree[1] in ("==", "===", "!=", "!=="):
            same = f"_same({parts[0]}, {parts[1]})"
            return same if tree[1][0] == "=" else f"(not {same})"
        return f"(float({parts[0]}) {tree[1]} float({parts[1]}))"
    if head in ("and", "or"):
        return f"_{'both' if head == 'and' else 'either'}({parts[0]}, {parts[1]})"
    if head == "if":
        # Only the side taken: the other may measure a line that cannot be drawn there.
        return f"({parts[1]} if _truth({parts[0]}) else {parts[2]})"
    return f"_call({json.dumps(tree[1])}, {', '.join(parts)})"


class _Writer:
    """Python for one node's settings, with the names its formulas may read."""

    def __init__(self, names: dict, where: str):
        self.names, self.where = names, where

    def also(self, **names):
        return _Writer({**self.names, **names}, self.where)

    def formula(self, value) -> str:
        out = _python(parse_expression(value, self.where), self.names, self.where)
        depth = deepest = 0
        for char in out:
            depth += (char == "(") - (char == ")")
            deepest = max(deepest, depth)
        if deepest > _DEEPEST:
            raise _fail(self.where, "a formula nests too deeply")
        return out

    def number(self, value) -> str:
        if is_expression(value):
            return f"float({self.formula(value)})"
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _fail(self.where, f"{value!r} is not a number")
        return repr(float(value))

    def condition(self, value) -> str:
        if is_expression(value):
            return f"_truth({self.formula(value)})"
        if not isinstance(value, bool):
            raise _fail(self.where, f"{value!r} is not a condition")
        return repr(value)

    def point(self, value) -> str:
        if not isinstance(value, list) or len(value) != 2:
            raise _fail(self.where, f"{value!r} is not [x, y]")
        return f"fc.P({self.number(value[0])}, {self.number(value[1])})"

    def text(self, value) -> str:
        if isinstance(value, str):
            return repr(value)
        if not isinstance(value, list):
            raise _fail(self.where, f"{value!r} is not a text")
        if value and value[0] == "if" and len(value) == 4 and is_expression(value[1]):
            return f"({self.text(value[2])} if {self.condition(value[1])} " \
                   f"else {self.text(value[3])})"
        return "(" + " + ".join(["''", *(self._part(p) for p in value)]) + ")"

    def _part(self, part) -> str:
        if isinstance(part, list) and len(part) == 2 and is_expression(part[0]):
            how = part[1]
            if how == "whole":
                return f"str(int(round({self.number(part[0])})))"
            if how == "plain":
                return f"str({self.number(part[0])})"
            if isinstance(how, int) and not isinstance(how, bool) and 0 <= how <= 12:
                return f"format({self.number(part[0])}, '.{how}f')"
            raise _fail(self.where, f"{how!r} is not a way to write a number")
        return self.text(part)

    # ── lines ─────────────────────────────────────────────────────────────────
    def steps(self, value, start: str, end: str | None) -> str:
        """The segments a list of steps draws. The last one ends at ``end``, when given."""
        if not isinstance(value, list) or not value:
            raise _fail(self.where, "a path needs at least one step")
        drawn = [self.step(step, end if at == len(value) - 1 else None)
                 for at, step in enumerate(value)]
        return f"_draw({start}, [{', '.join(drawn)}], {end})"

    def step(self, step, end) -> str:
        kind = step[0] if isinstance(step, list) and step else None
        if kind in ("each", "if") and len(step) == 3 and isinstance(step[2], list) \
                and step[2][:1] not in (["each"], ["if"]):
            if kind == "if":
                return f"({self.step(step[2], None)} if {self.condition(step[1])} else None)"
            inner = self.also(**{POINT: "k"}).step(step[2], None)
            return f"('each', {self.number(step[1])}, lambda k: {inner})"
        size = {"line": 3, "curve": 7, "bow": 4}.get(kind, 0) - (2 if end else 0)
        if size < 1 or len(step) != size:
            raise _fail(self.where, f"{step!r} is not a step"
                                    + (" that ends where the path does" if end else ""))
        numbers = step[1:] if end else step[1:-2]
        to = end or self.point(step[-2:])
        if kind == "line":
            return f"('line', {to})"
        if kind == "bow":
            return f"('bow', {self.number(numbers[0])}, {to})"
        return f"('curve', {self.point(numbers[:2])}, {self.point(numbers[2:])}, {to})"

    def tried_line(self, value) -> str:
        first = value[0] if isinstance(value, list) and value else None
        if not (isinstance(first, list) and len(first) == 3 and first[0] == "from"):
            raise _fail(self.where, "a line that is tried starts with [\"from\", x, y]")
        return self.steps(value[1:], self.point(first[1:]), None)

    def points(self, value, edges, tolerance) -> str:
        out = []
        for item in value if isinstance(value, list) else [None]:
            if isinstance(item, list) and len(item) == 4 and item[0] == "each":
                inner = self.also(**{POINT: "k"})
                out.append(f"*[{inner.point(item[2:])} for k in _count({self.number(item[1])})]")
            elif isinstance(item, list) and len(item) == 6 and item[0] == "along":
                if item[1] not in edges:
                    raise _fail(self.where, f"follows {item[1]!r}, which is not connected")
                inner = self.also(**{POINT: "k"})
                there = inner.also(**{name: name for name in PLACE})
                out.append(f"*[(lambda x, y, dx, dy: {there.point(item[4:])})(*_place("
                           f"{edges[item[1]]}, {inner.number(item[3])}, {tolerance})) "
                           f"for k in _count({self.number(item[2])})]")
            else:
                out.append(self.point(item))
        return "[" + ", ".join(out) + "]"

    # ── rows ──────────────────────────────────────────────────────────────────
    def rows(self, value, least, most, write) -> str:
        """A list of rows, each there when its last entry says so."""
        if not isinstance(value, list):
            raise _fail(self.where, f"{value!r} is not a list")
        out = []
        for row in value:
            if not isinstance(row, list) or not least <= len(row) <= most:
                raise _fail(self.where, f"{row!r} is not a row of {least} to {most} entries")
            when = f" if {self.condition(row[most - 1])} else []" if len(row) == most else ""
            made = write(row)
            out.append(f"*({made}{when})")
        return "[" + ", ".join(out) + "]"

    def marks(self, value) -> str:
        """Notches: a share of the way along an edge, each with its copies."""
        out, inner = [], self.also(**{COPY: "i"})
        for row in value if isinstance(value, list) else [None]:
            if not isinstance(row, list) or not 2 <= len(row) <= 5:
                raise _fail(self.where, f"{row!r} is not a notch")
            edge, share, text, copies, when = [*row, *["", 1, True][len(row) - 2:]]
            out.append(f"*[fc.Notch({_name(edge, self.where)}, {inner.number(share)}, "
                       f"{inner.text(text)}) for i in _count({self.number(copies)}) "
                       f"if {inner.condition(when)}]")
        return "[" + ", ".join(out) + "]"

    def width(self, row) -> str:
        return f"[({_name(row[0], self.where)}, {self.number(row[1])})]"

    def material(self, row) -> str:
        fields = []
        for key, value in zip(("item", "qty", "unit", "note"), row, strict=False):
            if value is not None:
                fields.append(f"{key!r}: {self.value(value)}")
        return "[{" + ", ".join(fields) + "}]"

    def fact(self, row) -> str:
        if not isinstance(row[0], list) or not row[0] or not all(
                isinstance(k, str) for k in row[0]):
            raise _fail(self.where, f"{row[0]!r} is not a list of names")
        return f"[({tuple(row[0])!r}, {self.value(row[1])})]"

    def value(self, value) -> str:
        """Anything a fact or a material may say."""
        if value is None or isinstance(value, (bool, str, int, float)):
            return repr(value)
        if is_expression(value):
            return self.number(value)
        head = value[0] if isinstance(value, list) and value else None
        if head == "text":
            return self.text(value[1] if len(value) == 2 else value[1:])
        if head == "round" and len(value) == 3 and isinstance(value[2], int):
            return f"round({self.number(value[1])}, {value[2]})"
        if head == "whole" and len(value) == 2:
            return f"int(round({self.number(value[1])}))"
        if head == "yes_no" and len(value) == 2:
            return self.condition(value[1])
        if head == "if" and len(value) == 4:
            return f"({self.value(value[2])} if {self.condition(value[1])} " \
                   f"else {self.value(value[3])})"
        if head == "list":
            out = []
            for item in value[1:]:
                if isinstance(item, list) and len(item) == 3 and item[0] == "each":
                    inner = self.also(**{COPY: "i"})
                    out.append(f"*[{inner.value(item[2])} for i in _count({self.number(item[1])})]")
                elif isinstance(item, list) and len(item) == 3 and item[0] == "when":
                    out.append(f"*([{self.value(item[2])}] if {self.condition(item[1])} else [])")
                else:
                    out.append(self.value(item))
            return "[" + ", ".join(out) + "]"
        if head == "table":
            return "{" + ", ".join(f"{str(k)!r}: {self.value(v)}" for k, v in value[1:]) + "}"
        raise _fail(self.where, f"{value!r} is not a value")


def _name(value, where) -> str:
    if not isinstance(value, str):
        raise _fail(where, f"{value!r} is not a name")
    return repr(value)


# ── Nodes ─────────────────────────────────────────────────────────────────────

def _node_code(node: dict, scope: dict) -> str:
    kind, where = node["type"], f"node '{node['id']}'"
    spec = NODE_TYPES[kind]
    inputs = node.get("inputs") or {}
    given = node.get("params") or {}
    p = {name: given.get(name, param["default"]) for name, param in spec["params"].items()}
    got = {socket: f"_at({ref!r})" for socket, ref in inputs.items()}
    w = _Writer({**scope, **{x: got[x] for x in LETTERS if x in got}}, where)
    group = lambda name: [got[s] for s in spec["inputs"] if s in got  # noqa: E731
                          and s.rpartition("_")[0] == name]

    if kind == "point":
        return w.point([p["x"], p["y"]])
    if kind in ("line", "curve", "bow", "path"):
        name = _name(p["name"], where)
        steps = p["steps"] if kind == "path" else [
            ["line"] if kind == "line" else ["bow", p["bulge"]] if kind == "bow"
            else ["curve", *p["handle_1"], *p["handle_2"]]]
        drawn = w.steps(steps, got["from"], got["to"])
        if p.get("straight_within", 0) != 0:
            drawn = f"_straightened({drawn}, {w.number(p['straight_within'])})"
        return f"fc.Edge({name}, {drawn})"
    if kind in ("either_edge", "either_piece"):
        return f"({got['if_true']} if {w.condition(p['when'])} else {got['if_false']})"
    if kind == "piece":
        return f"_piece({_name(p['name'], where)}, {w.text(p['label'])}, " \
               f"[{', '.join(group('edge'))}])"
    if kind == "seam_allowance":
        edges = w.rows(p["edges"], 2, 3, w.width)
        return f"_with({got['piece']}, seam_allowance={w.number(p['width'])}, " \
               f"allowances=dict({edges}))"
    if kind == "notches":
        return f"_with({got['piece']}, notches={w.marks(p['marks'])})"
    if kind == "grain_line":
        return f"_with({got['piece']}, grainline=fc.Grainline({w.point(p['start'])}, " \
               f"{w.point(p['end'])}) if {w.condition(p['when'])} else None)"
    if kind == "marking":
        if p["kind"] not in MARKING_KINDS:
            raise _fail(where, f"{p['kind']!r} is not one of {list(MARKING_KINDS)}")
        inner, tolerance = w.also(**{COPY: "i"}), w.number(p["tolerance"])
        followed = {s: at for s, at in got.items() if s.startswith("edge_")}
        return f"_marked({got['piece']}, [fc.Internal({inner.text(p['label'])}, " \
               f"{inner.points(p['points'], followed, tolerance)}, kind={p['kind']!r}) " \
               f"for i in _count({w.number(p['copies'])}) if {inner.condition(p['when'])}])"
    if kind == "cut":
        return f"_with({got['piece']}, cut=fc.CutSpec(quantity=int(round(" \
               f"{w.number(p['quantity'])})), on_fold={w.condition(p['on_fold'])}, " \
               f"fold_edge={w.text(p['fold_edge'])} or None, mirror={w.condition(p['mirror'])}))"
    if kind == "optional_piece":
        return f"({got['piece']} if {w.condition(p['when'])} else None)"
    if kind == "measure":
        return f"{got['edge']}.length({w.number(p['tolerance'])})"
    if kind == "area":
        return f"_area({got['piece']}, {w.number(p['tolerance'])}, "\
               f"{w.condition(p['even_undrawn'])})"
    if kind == "along":
        if p["read"] not in ("x", "y", "dx", "dy"):
            raise _fail(where, f"{p['read']!r} is not one of ['x', 'y', 'dx', 'dy']")
        return f"_along({got['edge']}, {w.number(p['at'])}, {w.number(p['tolerance'])}, " \
               f"{p['read']!r})"
    if kind == "value":
        return w.number(p["value"])
    if kind == "fit":
        return _fit_code(p, w)
    if kind == "seam":
        return f"_seam([{', '.join(group('this'))}], [{', '.join(group('that'))}], " \
               f"{w.number(p['tolerance'])}, {w.number(p['ease'])}) " \
               f"if {w.condition(p['when'])} else None"
    if kind == "materials":
        return w.rows(p["lines"], 1, 5, w.material)
    if kind == "facts":
        return w.rows(p["entries"], 2, 3, w.fact)
    return f"_refuse({w.text(p['say'])}) if {w.condition(p['when'])} else None"


def _fit_code(p: dict, w: _Writer) -> str:
    inner = w.also(**{TRIED: "v"})
    lines = [value for value in (p["line"], p["line_2"], p["line_3"]) if value]
    tolerance = w.number(p["tolerance"])
    lengths = [f"fc.Edge('tried', {inner.tried_line(value)}).length({tolerance})"
               for value in lines]
    reads = inner.also(**dict(zip(DRAWN, DRAWN[:len(lines)], strict=False)))
    miss = f"{reads.number(p['makes'])} - {reads.number(p['target'])}"
    taken = ", ".join(DRAWN[:len(lines)])
    return f"_fit({w.number(p['low'])}, {w.number(p['high'])}, " \
           f"lambda v: (lambda {taken}: {miss})({', '.join(lengths)}), {w.number(p['within'])}, " \
           f"{w.number(p['narrowed_to'])})"


_HELPERS = '''
def _param(getter, default):
    try:
        value = getter()
    except Exception:
        return default
    return default if value is None else value


def _setting(value, name, table):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    if table is not None and value in table:
        return float(table[value])
    try:
        return float(value)
    except Exception:
        raise ValueError("graph parameter " + name + " is not numeric: " + repr(value))


def _truth(value):
    return bool(value) and value == value


def _same(left, right):
    return type(left) is type(right) and left == right


def _both(left, right):
    return _truth(left) and _truth(right)


def _either(left, right):
    return _truth(left) or _truth(right)


def _divide(left, right):
    if float(right) == 0:
        raise ZeroDivisionError("Division by zero")
    return float(left) / float(right)


def _remainder(left, right):
    if float(right) == 0:
        raise ZeroDivisionError("Division by zero")
    return math.fmod(float(left), float(right)) if math.isfinite(float(left)) else math.nan


_FUNCTIONS = {
    "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin,
    "acos": math.acos, "atan": math.atan, "atan2": math.atan2, "hypot": math.hypot,
    "exp": math.exp, "log": math.log, "pow": math.pow, "abs": abs, "min": min, "max": max,
    "floor": math.floor, "ceil": math.ceil, "round": round,
}


def _call(name, *values):
    values = [float(value) for value in values]
    if any(value != value for value in values):
        return math.nan
    try:
        return float(_FUNCTIONS[name](*values))
    except Exception:
        return math.nan


def _count(number):
    return range(max(0, int(round(number))))


_made, _owner, _places = {}, {}, {}


def _at(name):
    if name not in _made:
        _made[name] = _NODES[name]()
    return _made[name]


def _segment(at, step, to):
    if step[0] == "line":
        return fc.Line(at, to)
    if step[0] == "bow":
        return fc.curve_through(at, to, bulge=abs(step[1]), side=1.0 if step[1] >= 0 else -1.0)
    return fc.Bezier(at, step[1], step[2], to)


def _draw(at, steps, end):
    plain = []
    for step in steps:
        if step is not None and step[0] == "each":
            plain.extend(step[2](k) for k in _count(step[1]))
        elif step is not None:
            plain.append(step)
    out = []
    for step in plain:
        to = end if end is not None and len(out) == len(plain) - 1 else step[-1]
        out.append(_segment(at, step, to))
        at = to
    return out


def _straightened(segments, tolerance):
    if tolerance <= 0:
        return segments
    points = [segments[0].p0]
    for segment in segments:
        points += segment.flatten(tolerance)[1:]
    return [fc.Line(a, b) for a, b in zip(points, points[1:], strict=False)]


def _piece(name, label, edges):
    for edge in edges:
        _owner[id(edge)] = (name, edge.name)
    return {"name": name, "label": label, "edges": edges}


def _with(piece, **more):
    return None if piece is None else {**piece, **more}


def _marked(piece, marks):
    return _with(piece, internals=[*((piece or {}).get("internals") or []), *marks])


def _asked(outputs, sets):
    """The pieces to draw: all of them, those of a mode, or one asked for by name."""
    return {**{part: [part] for part in outputs}, **sets}.get(
        _param(lambda: target_piece, None), outputs)


def _area(piece, tolerance, even_undrawn):
    if piece is None or not even_undrawn and piece["name"] not in _WANTED:
        return 0.0
    return fc.Piece(piece["name"], piece["edges"]).area(tolerance)


def _place(edge, at, tolerance):
    key = (id(edge), at, tolerance)
    if key not in _places:
        point, way = edge.point_at_fraction(at, tolerance)
        _places[key] = (point.x, point.y, way.x, way.y)
    return _places[key]


def _along(edge, at, tolerance, read):
    return _place(edge, at, tolerance)[("x", "y", "dx", "dy").index(read)]


def _fit(low, high, miss, within, narrowed_to):
    at_low, at_high = miss(low), miss(high)
    if at_low * at_high > 0:
        return low if abs(at_low) < abs(at_high) else high
    for _ in range(80):
        middle = (low + high) / 2.0
        if middle in (low, high):
            return low
        here = miss(middle)
        if abs(here) < within:
            return middle
        if at_low * here <= 0:
            high = middle
        else:
            low, at_low = middle, here
        if high - low < narrowed_to:
            break
    return (low + high) / 2.0


def _seam(this, that, tolerance, ease):
    return ([_owner.get(id(edge)) for edge in this], [_owner.get(id(edge)) for edge in that],
            tolerance, ease)


def _refuse(said):
    raise ValueError(said)


def _pattern(name, outputs, refusals, seams, materials, facts):
    for rule in refusals:
        _at(rule)
    pattern = fc.PatternSet(name)
    for part, node in outputs:
        if part not in _WANTED:
            continue
        piece = _at(node)
        if piece is not None:
            pattern.add(fc.Piece(**piece))
    there = {(piece.name, edge.name) for piece in pattern.pieces for edge in piece.edges}
    for node in seams:
        seam = _at(node)
        if seam is not None and all(end in there for end in [*seam[0], *seam[1]]):
            pattern.declare_seam(seam[0], seam[1], tol=seam[2], ease=seam[3])
    for node in materials:
        pattern.bom.extend(_at(node))
    for node in facts:
        for path, value in _at(node):
            table = pattern.metadata
            for key in path[:-1]:
                table = table.setdefault(key, {})
            table[path[-1]] = value
    return pattern
'''


def _sets(value, outputs) -> dict[str, list[str]]:
    """The pieces of each mode, or what is wrong with them."""
    for row in value:
        if not (isinstance(row, list) and len(row) == 2 and isinstance(row[0], str)
                and isinstance(row[1], list) and row[1] and all(p in outputs for p in row[1])):
            raise _fail("facts", f"a mode is [name, [piece, …]] with pieces the graph draws, "
                                 f"not {row!r}")
    return dict(value)


def transpile(doc: dict, bindings: dict | None = None, source_name: str = "graph") -> str:
    """The program for a document the shared core has already checked."""
    if bindings:
        raise _fail(source_name, "a soft graph reads its parameters in formulas, not bindings")
    scope, lines = {}, []
    for pid, spec in (doc.get("parameters") or {}).items():
        if hasattr(builtins, pid):  # the platform sets it as a global: it would hide the real one
            raise _fail(source_name, f"a setting cannot be called {pid!r}")
        scope[pid] = f"_p_{pid}"
        lines.append(f"_p_{pid} = _setting(_param(lambda: {pid}, {spec['default']!r}), {pid!r}, "
                     f"{spec.get('map')!r})")
    for entry in doc.get("derived") or []:
        writer = _Writer(dict(scope), f"derived '{entry['id']}'")
        lines.append(f"_d_{entry['id']} = {writer.formula({'expr': entry['expr']})}")
        scope[entry["id"]] = f"_d_{entry['id']}"
    nodes, collected, name, sets = [], {kind: [] for kind in COLLECTED}, None, {}
    outputs = [(part, node) for part, node in doc["outputs"].items()]
    for node in doc["nodes"]:
        nodes.append(f"    {node['id']!r}: lambda: {_node_code(node, scope)},")
        if node["type"] in COLLECTED:
            collected[node["type"]].append(node["id"])
        if node["type"] == "facts":
            name = (node.get("params") or {}).get("pattern") or name
            sets.update(_sets((node.get("params") or {}).get("sets") or [], doc["outputs"]))
    called = ", ".join(repr(collected[kind]) for kind in COLLECTED)
    return "\n".join([
        f'"""Drafted from {json.dumps(source_name)[1:-1]} by the soft graph engine '
        f'{ENGINE_VERSION}. Edit the graph, not this."""',
        "import math", "", "import fc", "", _HELPERS, "", *lines, "",
        "_NODES = {", *nodes, "}",
        f"_WANTED = _asked({[part for part, _ in outputs]!r}, {sets!r})", "",
        f"result = _pattern({name or source_name!r}, {outputs!r}, {called})", ""])


__all__ = ["COLLECTED", "ENGINE_VERSION", "LETTERS", "NODE_TYPES", "PARAM_KINDS", "RESERVED",
           "SOCKET_TYPES", "catalogue", "transpile"]
