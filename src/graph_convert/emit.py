"""The recorded nodes as a graph document."""

from __future__ import annotations

import re
from collections import Counter

from .shapes import Shape
from .symbolic import COMPARISONS, Expr, Unsupported

_BINDING = {"?": 0, "||": 1, "&&": 2, "==": 3, "!=": 3, "<": 4, "<=": 4, ">": 4, ">=": 4,
            "+": 5, "-": 5, "*": 6, "/": 6, "%": 6, "neg": 7, "!": 7, "leaf": 9}
MAX_TEXT = 160
MAX_SIZE = 45


def number(value: float) -> str:
    text = repr(value)
    if "e" in text:
        text = f"{value:.20f}".rstrip("0")
    return text[:-2] if text.endswith(".0") else text.rstrip(".")


def literal(value: float):
    return int(value) if value == int(value) and abs(value) < 1e9 else value


class Formulas:
    """Formulas as text, with the ones worth a name declared as derived values."""

    def __init__(self, reserved):
        self.used = Counter()
        self.taken = set(reserved)
        self.names: dict[int, str] = {}
        self.derived: list[dict] = []
        self.parameters: set[str] = set()
        self.functions: set[str] = set()
        self.doubled: set[int] = set()

    def count(self, expr: Expr):
        self.used[expr.uid] += 1
        if self.used[expr.uid] == 1:
            for arg in expr.args:
                if isinstance(arg, Expr):
                    self.count(arg)
                    if expr.op in ("min", "max", "abs") and arg.size > 3:
                        self.doubled.add(arg.uid)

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
            self.parameters.add(expr.args[0])
            return expr.args[0]
        # `min` and `max` write each side twice, so a side worth a name gets one here.
        named = expr.hint is not None or expr.uid in self.doubled \
            or (self.used[expr.uid] > 2 and expr.size > 5)
        level, body = self._body(expr)
        if named or len(body) > MAX_TEXT or expr.size > MAX_SIZE:
            if not (len(body) > MAX_TEXT and op in COMPARISONS and not named):
                name = self.claim(expr.hint or "step")
                self.names[expr.uid] = name
                self.derived.append({"id": name, "expr": body})
                return name
        return f"({body})" if level < at else body

    def _body(self, expr):
        op, args = expr.op, expr.args
        if op == "if":
            parts = (self.text(args[0], 1), self.text(args[1], 1), self.text(args[2], 1))
            return 0, "{} ? {} : {}".format(*parts)
        if op in ("min", "max"):
            # The dialect has no calls; the smaller of two is still one formula.
            a, b = (self.text(x, 5) for x in args)
            return 0, f"{a} {'<' if op == 'min' else '>'} {b} ? {a} : {b}"
        if op == "abs":
            a = self.text(args[0], 5)
            return 0, f"{a} < 0 ? -({a}) : {a}"
        if op == "neg":
            return 7, "-" + self.text(args[0], 8)
        if op == "!":
            return 7, "!" + self.text(args[0], 8)
        if op in _BINDING:
            level = _BINDING[op]
            return level, f"{self.text(args[0], level)} {op} {self.text(args[1], level + 1)}"
        self.functions.add(op)
        return 9, f"{op}({', '.join(self.text(a) for a in args)})"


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
    for node in nodes:
        if node.type.startswith("profile_"):
            continue
        for socket, child in list(node.inputs.items()):
            if child.type.startswith("profile_"):
                if child.uid in used:
                    copy = Shape()
                    copy.type, copy.params, copy.inputs = child.type, child.params, {}
                    copy.hints, copy.uid = list(child.hints), -len(used) - len(out) * 1000 - 1
                    child = copy
                    node.inputs = {**node.inputs, socket: copy}
                used.add(child.uid)
                out.append(child)
        out.append(node)
    return out


#: Settings a node may leave out, because the engine fills them in the same way.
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


def document(outputs: dict[str, Shape], declared: dict, title: str, reserved, labels) -> dict:
    nodes = _own_outlines(order(list(outputs.values())))
    if len(nodes) > 500:
        raise Unsupported(f"more than 500 nodes ({len(nodes)})")
    formulas = Formulas([*reserved, *declared])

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
        return value

    params = [written(node.params) for node in nodes]
    names, wanted = _name_nodes(nodes, outputs, formulas)
    out = []
    for node, values in zip(nodes, params, strict=True):
        entry = {"id": names[node.uid], "type": node.type}
        if node.inputs:
            entry["inputs"] = {k: names[v.uid] for k, v in node.inputs.items()}
        values = {k: v for k, v in values.items() if k not in _ASSUMED or v != _ASSUMED[k]}
        if values:
            entry["params"] = values
        entry["meta"] = {"label": labels(node, *wanted[node.uid])}
        out.append(entry)
    if len(formulas.derived) > 256:
        raise Unsupported(f"more than 256 named values ({len(formulas.derived)})")
    return {
        "version": "1.1.0", "units": "mm",
        "meta": {"title": title},
        "parameters": {k: v for k, v in declared.items() if k in formulas.parameters},
        "derived": formulas.derived,
        "nodes": out,
        "outputs": {part: names[shape.uid] for part, shape in outputs.items()},
    }, formulas.functions
