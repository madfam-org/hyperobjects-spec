"""The recorded nodes as a graph document."""

from __future__ import annotations

import re
from collections import Counter

from hyperobject_graph.expression import FUNCTIONS
from y4d_spec.graph.graph_engine import MAX_POLYLINE_POINTS

from .library import Words
from .shapes import Shape
from .symbolic import COMPARISONS, Expr, Unroll, Unsupported

_BINDING = {"?": 0, "||": 1, "&&": 2, "==": 3, "!=": 3, "<": 4, "<=": 4, ">": 4, ">=": 4,
            "+": 5, "-": 5, "*": 6, "/": 6, "%": 6, "neg": 7, "!": 7, "leaf": 9}
MAX_TEXT = 160
MAX_NAMED = 256
MAX_SIZE = 45


def number(value: float) -> str:
    text = repr(value)
    if "e" in text:
        text = f"{value:.20f}".rstrip("0")
    return text[:-2] if text.endswith(".0") else text.rstrip(".")


def literal(value: float):
    return int(value) if value == int(value) and abs(value) < 1e9 else value


class Crowded(Exception):
    """More named values than a graph may declare."""


class LongFormula(Unsupported):
    """A counter-dependent formula that cannot be written as a named value."""


class Formulas:
    """Formulas as text, with the ones worth a name declared as derived values.

    ``thrift`` is how reluctant it is to name one: at 0 every value the script names keeps
    its name, and above that only values used often enough, or too long to write out.
    """

    def __init__(self, reserved, thrift: int = 0):
        self.thrift = thrift
        self.used = Counter()
        self.taken = set(reserved)
        self.names: dict[int, str] = {}
        self.derived: list[dict] = []
        self.parameters: set[str] = set()
        self.functions: set[str] = set()

    def count(self, expr: Expr):
        self.used[expr.uid] += 1
        expr.hint = None if expr.loops else expr.hint
        if self.used[expr.uid] == 1:
            for arg in expr.args:
                if isinstance(arg, Expr):
                    self.count(arg)

    def claim(self, wanted: str) -> str:
        base = re.sub(r"[^A-Za-z0-9_]", "_", wanted).strip("_") or "value"
        base = base if base[0].isalpha() else f"v_{base}"
        name, n = base, 2
        while name in self.taken:
            name, n = f"{base}_{n}", n + 1
        self.taken.add(name)
        return name

    def text(self, expr: Expr, at: int = 0) -> str:
        name = self.names.get(expr.uid)
        if name:
            return name
        op = expr.op
        if op == "num":
            text = number(expr.args[0])
            return f"({text})" if text.startswith("-") and at > 5 else text
        if op == "var":
            if expr.loops:
                return "i"
            self.parameters.add(expr.args[0])
            return expr.args[0]
        if expr.loops:
            # Only the node that counts knows its `i`, so no part of this gets a name.
            level, body = self._body(expr)
            if len(body) > 250:
                raise LongFormula("a formula in a loop that is too long")
            return f"({body})" if level < at else body
        used = self.used[expr.uid]
        if self.thrift:
            named = used > self.thrift and expr.size > 2 + 2 * self.thrift
        else:
            named = expr.hint is not None or (used > 2 and expr.size > 5)
        level, body = self._body(expr)
        if named or len(body) > MAX_TEXT or expr.size > MAX_SIZE:
            if not (len(body) > MAX_TEXT and op in COMPARISONS and not named):
                name = self.claim(expr.hint or "step")
                self.names[expr.uid] = name
                self.derived.append({"id": name, "expr": body})
                if len(self.derived) > MAX_NAMED:
                    raise Crowded
                return name
        return f"({body})" if level < at else body

    def _body(self, expr):
        op, args = expr.op, expr.args
        if op == "if":
            parts = (self.text(args[0], 1), self.text(args[1], 1), self.text(args[2], 1))
            return 0, "{} ? {} : {}".format(*parts)
        if op == "neg":
            return 7, "-" + self.text(args[0], 8)
        if op == "!":
            return 7, "!" + self.text(args[0], 8)
        if op in _BINDING:
            level = _BINDING[op]
            under = self.text(args[1], level + 1)
            if op in ("/", "%") and (args[1].vals == 0).any():
                # The script never divides here when this is 0; a formula works out both
                # sides of a choice, so it must be able to.
                under = f"({self.text(args[1], 4)} == 0 ? 1 : {self.text(args[1], 1)})"
            return level, f"{self.text(args[0], level)} {op} {under}"
        self.functions.add(op)
        if op in ("min", "max"):
            args = self._flat(expr)
        return 9, f"{op}({', '.join(self.text(a) for a in args)})"

    def _flat(self, expr) -> list[Expr]:
        """The smallest of a smallest is one call, unless a step in it has its own name."""
        out = []
        for arg in expr.args:
            inner = [arg]
            if arg.op == expr.op and arg.hint is None and self.used[arg.uid] == 1:
                inner = self._flat(arg)
            out += inner
        return out if len(out) <= FUNCTIONS[expr.op][1] else list(expr.args)


_SUFFIX = {"profile": "outline", "translate": "placed", "rotate": "turned", "reflect": "mirrored"}
#: A node that only carries another one along: what it carries is the same thing, unplaced.
_CARRIERS = frozenset({"translate", "rotate", "reflect", "extrude", "revolve", "extrude_taper"})


def order(roots: list[Shape]) -> list[Shape]:
    out, seen = [], set()

    def visit(node):
        stack = [(node, iter(node.inputs.values()))]
        if node.uid in seen:
            return
        seen.add(node.uid)
        while stack:
            current, inputs = stack[-1]
            for child in inputs:
                if child.uid not in seen:
                    seen.add(child.uid)
                    stack.append((child, iter(child.inputs.values())))
                    break
            else:
                out.append(current)
                stack.pop()

    for root in roots:
        visit(root)
    return out


def _own_outlines(nodes: list[Shape]) -> list[Shape]:
    """An outline drawn once and used twice becomes two: the engine lets it feed one node."""
    out, used = [], set()

    def own(outline: Shape) -> Shape:
        inputs = {socket: own(child) for socket, child in outline.inputs.items()}
        if outline.uid in used:
            copy = Shape()
            copy.type, copy.params, copy.hints = outline.type, outline.params, outline.hints[:]
            copy.uid = -len(out) - 1
            outline = copy
        outline.inputs = inputs
        used.add(outline.uid)
        out.append(outline)
        return outline

    for node in nodes:
        if not node.type.startswith("profile_"):
            node.inputs = {socket: own(child) if child.type.startswith("profile_") else child
                           for socket, child in node.inputs.items()}
            out.append(node)
    return out


#: Settings an outline or a move may leave out, because the engine fills them in the same
#: way. No other node may: a repeat with no x steps along x, a mirror with no plane has YZ.
_ASSUMED = {"x": 0, "y": 0, "z": 0, "plane": "XY"}


def _name_nodes(nodes: list[Shape], outputs: dict[str, Shape], formulas: Formulas):
    users: dict[int, list[Shape]] = {}
    for node in nodes:
        for child in node.inputs.values():
            users.setdefault(child.uid, []).append(node)
    wanted: dict[int, tuple[str, str]] = {}
    ends = {shape.uid: part for part, shape in reversed(outputs.items())}
    for node in reversed(nodes):
        hints = [h for h in node.hints if h not in ("result", "r", "body", "s", "out")]
        if node.uid in ends:
            wanted[node.uid] = (ends[node.uid], "")
        elif hints:
            wanted[node.uid] = (hints[0], "")
        else:
            user = users[node.uid][0]
            stem = wanted[user.uid][0]
            if node.type.startswith("profile_"):
                kind = "outline"
            elif user.type in _CARRIERS:
                kind = "blank"
            else:
                kind = {"cut": "cut", "union": "join"}.get(node.type, "part")
            wanted[node.uid] = (stem, kind)
    names = {}
    for node in nodes:
        stem, kind = wanted[node.uid]
        names[node.uid] = formulas.claim(f"{stem}_{kind}" if kind else stem)
    return names, wanted


def document(outputs: dict[str, Shape], declared: dict, title: str, reserved, labels) -> tuple:
    nodes = _own_outlines(order(list(outputs.values())))
    if len(nodes) > 500:
        raise Unsupported(f"more than 500 nodes ({len(nodes)})")
    for thrift in range(5):
        try:
            return _document(nodes, outputs, declared, title,
                             Formulas([*reserved, *declared], thrift), labels)
        except Crowded:
            continue
    raise Unsupported(f"more than {MAX_NAMED} named values")


def _document(nodes, outputs, declared, title, formulas: Formulas, labels) -> tuple:

    def each(value):
        if isinstance(value, Expr):
            yield value
        elif isinstance(value, dict):
            for v in value.values():
                yield from each(v)
        elif isinstance(value, list):
            for v in value:
                yield from each(v)

    for node in nodes:
        for expr in each(node.params):
            formulas.count(expr)

    def written(value):
        if isinstance(value, Expr):
            if value.op == "num":
                return literal(value.args[0])
            return {"expr": formulas.text(value)}
        if isinstance(value, dict):
            return {k: written(v) for k, v in value.items()}
        if isinstance(value, list):
            return [written(v) for v in value]
        if isinstance(value, Words):
            return value.default
        return value

    params = []
    for node in nodes:
        try:
            params.append(written(node.params))
        except LongFormula:
            if node.type != "profile_series" or len(node.turns) != 1:
                raise
            count = node.params["count"]
            # Bound the work before expanding. Samples on another branch may
            # have no row at all. The engine checks every resulting polygon.
            if count.loops or not ((count.vals >= 0) & (count.vals <= MAX_POLYLINE_POINTS)).all():
                raise Unsupported(f"cannot expand within {MAX_POLYLINE_POINTS} points") from None
            raise Unroll(node.turns) from None
    names, wanted = _name_nodes(nodes, outputs, formulas)
    ends = {shape.uid for shape in outputs.values()}
    bound = {}
    for node in nodes:
        for key, value in node.params.items():
            if isinstance(value, Words):
                bound.setdefault(value.name, []).append(f"{names[node.uid]}.{key}")
    out = []
    for node, values in zip(nodes, params, strict=True):
        entry = {"id": names[node.uid], "type": node.type}
        if node.inputs:
            entry["inputs"] = {k: names[v.uid] for k, v in node.inputs.items()}
        if node.type == "translate" or node.type.startswith("profile_"):
            values = {k: v for k, v in values.items() if k not in _ASSUMED or v != _ASSUMED[k]}
        if values:
            entry["params"] = values
        entry["meta"] = {"label": labels(node, *wanted[node.uid], node.uid in ends)}
        out.append(entry)
    return {
        "version": "1.1.0", "units": "mm",
        "meta": {"title": title},
        "parameters": {k: v for k, v in declared.items() if k in formulas.parameters},
        "derived": formulas.derived,
        "nodes": out,
        "outputs": {part: names[shape.uid] for part, shape in outputs.items()},
    }, formulas.functions, bound
