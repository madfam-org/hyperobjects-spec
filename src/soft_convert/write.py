"""Parts and formulas, as the nodes of a soft graph."""

from __future__ import annotations

import json
import keyword
import re
from collections import Counter

import numpy as np

from fc_spec.formula import OPERANDS
from fc_spec.soft_pack import NODES, NUMBERS, RESERVED, STATES, plain_number
from hyperobject_graph.validate import MAX_DERIVED, MAX_NODES

from . import merge
from . import symbols as sym
from .symbols import Expr, Unsupported

_LEVEL = {"if": 0, "||": 1, "&&": 2, "<": 3, "<=": 3, ">": 3, ">=": 3, "==": 3, "!=": 3,
          "+": 4, "-": 4, "*": 5, "/": 5, "%": 5, "neg": 6, "!": 6}
_MEASURED = frozenset({"length", "area", "point", "solve", "state", "unknown"})
_CORE_LENGTH, _FORMULA_OPERANDS = 180, 20


def _identifier(text, fallback):
    name = re.sub(r"[^A-Za-z0-9]+", "_", str(text)).strip("_").lower()
    name = name if name[:1].isalpha() else f"{fallback}_{name}".strip("_")
    return name if not keyword.iskeyword(name) and name not in RESERVED else f"{name}_{fallback}"


class Writer:
    """One graph being written. ``thrift`` names fewer intermediate values."""

    def __init__(self, parameters: dict, thrift: int = 0):
        self.parameters, self.thrift = parameters, thrift
        self.nodes, self.keys, self.ids = [], {}, set()
        self.derived, self.names, self.used = [], {}, set()
        self.taken = set(parameters) | set(RESERVED)
        self.uses: dict[int, int] = {}
        self.fits: dict[int, bool] = {}
        self.known: dict[int, str] = {}
        self.weights: dict[int, int] = {}
        self.cut: set[int] = set()

    # ── Which formulas the core can say ──────────────────────────────────────
    def count(self, e: Expr):
        self.uses[e.uid] = self.uses.get(e.uid, 0) + 1
        if self.uses[e.uid] == 1:
            for a in e.args:
                if isinstance(a, Expr):
                    self.count(a)

    def core(self, e: Expr) -> bool:
        """Whether the core's dialect can write ``e`` and work it out at every setting."""
        if e.uid not in self.fits:
            self.fits[e.uid] = self._core(e)
        return self.fits[e.uid]

    def _core(self, e):
        if e.op in ("num", "var"):
            return True
        if e.free or e.op in _MEASURED or not all(self.core(a) for a in e.args):
            return False
        if not np.isfinite(sym.TRACER.vals(e)).all():
            return False
        if e.op in ("==", "!="):
            return all(a.kind != "b" for a in e.args)
        if e.op == "round" and len(e.args) > 1:
            return False
        if e.op in ("%", "trunc", "floor", "ceil", "round"):
            return all((sym.TRACER.vals(a) >= 0).all() for a in e.args)
        if e.op == "pow":
            return e.args[1].op == "num" and e.args[1].args[0] == 2
        return e.op in _LEVEL or e.op in ("min", "max", "abs", "float")

    def weight(self, e: Expr) -> int:
        """How many operands a formula for ``e`` reads. Where it would be too many, the
        heaviest part is cut out into a node of its own."""
        if e.op == "num":
            return 0
        if e.op in _MEASURED or self.core(e):
            return 1
        if e.uid not in self.weights:
            sides = {a.uid: self.weight(a) for a in e.args}
            while sum(sides.values()) > _FORMULA_OPERANDS:
                heaviest = max(sides, key=sides.get)
                self.cut.add(heaviest)
                sides[heaviest] = 1
            self.weights[e.uid] = sum(sides.values())
        return self.weights[e.uid]

    def shared(self, e: Expr) -> bool:
        """Whether a number the core cannot write is worth a node of its own."""
        return self.uses.get(e.uid, 0) > 1 and e.size > (3, 12, 30, 80)[self.thrift]

    # ── Core formulas ────────────────────────────────────────────────────────
    def name(self, e: Expr, rendered: str) -> str:
        stem = _identifier(e.hint or "calc", "v")
        name, n = stem, 1
        while name in self.taken:
            n += 1
            name = f"{stem}_{n}"
        self.taken.add(name)
        self.derived.append({"id": name, "expr": rendered})
        self.names[e.uid] = name
        return name

    def worth_naming(self, e: Expr) -> bool:
        uses = self.uses.get(e.uid, 0)
        if self.thrift == 0:
            return (e.hint is not None and (uses > 1 or e.size > 4)) or (uses > 1 and e.size > 5)
        return uses > 1 and e.size > (5, 9, 16)[min(self.thrift, 3) - 1]

    def render(self, e: Expr, level=0) -> str:
        """``e`` in the core's dialect, bracketed for a place that binds at ``level``."""
        if e.uid in self.names:
            return self.names[e.uid]
        if e.op == "num":
            text = plain_number(e.args[0])
            return f"({text})" if text[0] == "-" and level > 4 else text
        if e.op == "var":
            self.used.add(e.args[0])
            return e.args[0]
        if e.op == "float":
            return self.render(e.args[0], level)
        if e.uid not in self.known:
            text = self._render(e)
            if self.worth_naming(e):
                return self.name(e, text)
            self.known[e.uid] = text
        text = self.known[e.uid]
        return f"({text})" if _LEVEL.get(e.op, 0) < level else text

    def atom(self, e: Expr) -> str:
        """``e`` as one word, for a formula that has to say it twice."""
        text = self.render(e, 7)
        if re.fullmatch(r"[A-Za-z]\w*|[\d.]+|\(-[\d.]+\)", text):
            return text
        while e.op == "float":
            e = e.args[0]
        return self.name(e, self.render(e))

    def _render(self, e):
        op, args = e.op, e.args
        if op in ("min", "max"):
            a, b = self.atom(args[0]), self.atom(args[1])
            return f"{a} {'<' if op == 'min' else '>'} {b} ? {a} : {b}"
        if op == "abs":
            a = self.atom(args[0])
            return f"{a} < 0 ? -{a} : {a}"
        if op in ("trunc", "floor"):
            a = self.atom(args[0])
            return f"({a} - {a} % 1)"
        if op == "ceil":
            a = self.atom(args[0])
            return f"{a} % 1 == 0 ? {a} : {a} - {a} % 1 + 1"
        if op == "round":  # halves go to the even side, as Python's do
            a = self.atom(args[0])
            return (f"{a} % 1 < 0.5 || {a} % 1 == 0.5 && ({a} - {a} % 1) % 2 == 0 "
                    f"? {a} - {a} % 1 : {a} - {a} % 1 + 1")
        if op == "pow":
            a = self.atom(args[0])
            return f"({a} * {a})"
        if op in ("neg", "!"):
            return f"{'-' if op == 'neg' else '!'}{self.render(args[0], 7)}"
        level = _LEVEL[op]
        if op == "if":
            sides = [self.render(a, 1) for a in args]
        else:
            sides = [self.render(args[0], level), self.render(args[1], level + 1)]
        while sum(map(len, sides)) > _CORE_LENGTH:
            at = max(range(len(sides)), key=lambda i: len(sides[i]))
            sides[at] = self.atom(args[at])
            if len(sides[at]) > 60:
                break
        if op == "if":
            return f"{sides[0]} ? {sides[1]} : {sides[2]}"
        return f"{sides[0]} {op} {sides[1]}"

    # ── Nodes ────────────────────────────────────────────────────────────────
    def add(self, kind, stem, params, inputs, meta=None) -> str:
        spec = NODES[kind]
        params = {k: v for k, v in params.items() if spec.params[k].default != v
                  or type(spec.params[k].default) is not type(v)}
        for socket in inputs:
            if socket not in spec.inputs:
                raise Unsupported(f"more {socket.rsplit('_', 1)[0]}s than a {kind} node takes")
        key = json.dumps([kind, params, inputs], sort_keys=True)
        if key in self.keys and kind != "unknown":
            return self.keys[key]
        stem = _identifier(stem, kind)
        name, n = stem, 1
        while name in self.ids:
            n += 1
            name = f"{stem}_{n}"
        self.ids.add(name)
        self.keys[key] = name
        node = {"id": name, "type": kind, "params": params, "inputs": inputs}
        if meta:
            node["meta"] = meta
        self.nodes.append(node)
        return name

    def check_size(self):
        if len(self.derived) > MAX_DERIVED:
            raise Unsupported(f"more than {MAX_DERIVED} named formulas")
        if len(self.nodes) > MAX_NODES:
            most = Counter(n["type"] for n in self.nodes).most_common(3)
            raise Unsupported(f"more than {MAX_NODES} nodes, mostly {most[0][0]}: {most}")

    def number_node(self, e: Expr) -> str:
        """The node that measures, solves or holds ``e``."""
        found = self.names.get(("node", e.uid))
        if found:
            return found
        slots = Slots(self)
        stem = e.hint or e.op
        if e.op == "unknown":
            node = self.add("unknown", "unknown", {}, {})
        elif e.op == "length":
            outline = {f"edge_{i}": self.part(merge.edge_part(a), None, "")
                       for i, a in enumerate(e.args[2:], 1)}
            node = self.add("measure_length", e.hint or f"{e.args[0].args[0]}_length",
                            {"flatness": slots.number(e.args[1])},
                            {"edge": self.part(merge.edge_part(e.args[0]), None, ""),
                             **outline, **slots.inputs})
        elif e.op == "point":
            node = self.add("measure_point", e.hint or f"{e.args[0].args[0]}_{e.args[2]}", {
                "at": slots.number(e.args[1]), "read": e.args[2],
                "flatness": slots.number(e.args[3])},
                {"edge": self.part(merge.edge_part(e.args[0]), None, ""), **slots.inputs})
        elif e.op == "area":
            edges = [self.part(merge.edge_part(a), None, "") for a in e.args[1:]]
            node = self.add("measure_area", e.hint or "area", {
                "flatness": slots.number(e.args[0])},
                {f"edge_{i}": edge for i, edge in enumerate(edges, 1)})
        elif e.op == "solve":
            unknown, low, high, test, steps, take = e.args
            node = self.add("solve", stem, {
                "low": slots.number(low), "high": slots.number(high), "steps": steps,
                "raise_when": slots.number(test), "take": take,
            }, {"unknown": self.number_node(unknown), **slots.inputs})
        elif e.op == "state":
            node = self.add("settled", e.hint or "settled",
                            {"state": e.args[1] + 1, "read": e.args[2]},
                            {"states": self.loop_node(e.args[0])})
        else:
            node = self.add("value", e.hint or "value", {"value": slots.formula(e)},
                            slots.inputs)
        self.names[("node", e.uid)] = node
        return node

    def loop_node(self, e: Expr) -> str:
        found = self.names.get(("node", e.uid))
        if found:
            return found
        slots, (turns, count, stop) = Slots(self), e.args[:3]
        unknowns, begin, after = (e.args[3 + i * count:][:count] for i in range(3))
        params = {"turns": turns, "stop": slots.number(stop)}
        inputs = {}
        for i in range(count):
            inputs[f"unknown_{i + 1}"] = self.number_node(unknowns[i])
            params[f"start_{i + 1}"] = slots.number(begin[i])
            params[f"next_{i + 1}"] = slots.number(after[i])
        if count > STATES:
            raise Unsupported(f"a loop that refines more than {STATES} numbers")
        node = self.add("settle", "settle", params, {**inputs, **slots.inputs})
        self.names[("node", e.uid)] = node
        return node

    def part(self, part: merge.Part, condition: Expr | None, owner: str) -> str:
        slots, params, inputs = Slots(self), {}, {}
        for name, value in part.values.items():
            if part.op in ("internal_row", "notch_row") and name == "index":
                inputs["unknown"] = self.number_node(value)
            else:
                params[name] = slots.any(name, value)
        if condition is not None:
            params["when"] = slots.number(condition)
        label = part.values.get("name") or part.values.get("label") or part.values.get("edge")
        stem = f"{owner} {_first_words(label) or part.op}"
        if part.op == "notch":
            stem += " notch"
        for name, items in part.lists.items():
            if name == "curve":
                items = _runs(items)
            for i, (when, child) in enumerate(items, 1):
                socket = name if part.op in ("internal", "trace") else f"{name}_{i}"
                if socket in inputs:
                    raise Unsupported("a mark that follows a different line at some settings")
                owner = "" if part.op in ("pattern", "trace") else stem
                inputs[socket] = self.part(child, when, owner)
        return self.add(part.op, stem, params, {**inputs, **slots.inputs})


def _first_words(value):
    while isinstance(value, tuple):
        value = next((v for v in value[1:] if isinstance(v, (str, tuple))), "")
    return " ".join(re.sub(r"[^A-Za-z0-9]+", " ", value or "").split()[:4])


def _runs(items):
    """Lines that follow on from one another, as one polyline."""
    out = []
    for when, part in items:
        if when is None and part.op == "line" and out and out[-1][0] is None:
            last = out[-1][1]
            end = last.values["end"] if last.op == "line" else (
                last.values["points"][-1][1] if last.op == "polyline" else None)
            if end == part.values["start"]:
                held = (((None, last.values["start"]), (None, end)) if last.op == "line"
                        else last.values["points"])
                out[-1] = (None, merge.Part("polyline", {
                    "points": (*held, (None, part.values["end"]))}))
                continue
        out.append((when, part))
    return out


class Slots:
    """The parameters of one node, and the number sockets they come to need."""

    def __init__(self, writer: Writer):
        self.w, self.inputs = writer, {}

    def socket(self, node: str) -> dict:
        for name, held in self.inputs.items():
            if held == node:
                return {"input": name}
        name = f"n{len(self.inputs) + 1}"
        if len(self.inputs) >= NUMBERS:
            raise Unsupported(f"a node that reads more than {NUMBERS} measured numbers")
        self.inputs[name] = node
        return {"input": name}

    def number(self, e: Expr):
        if e.op == "num":
            value = e.args[0]
            return int(value) if float(value) == int(value) else value
        if self.w.core(e):
            return {"expr": self.w.render(e)}
        if e.op in _MEASURED or self.w.shared(e):
            return self.socket(self.w.number_node(e))
        return self.formula(e)

    def formula(self, e: Expr, exact=False):
        """``e`` over its operands. ``exact`` keeps whole numbers whole, which the core's
        dialect does not, by leaving it only the settings themselves."""
        text, operands = self._formula(e, exact)
        if text == OPERANDS[0]:
            return operands[0]
        return ["formula", text, *operands]

    def _formula(self, top: Expr, exact: bool):
        operands: list = []
        self.w.weight(top)

        def operand(slot):
            if slot not in operands:
                operands.append(slot)
            return OPERANDS[operands.index(slot)]

        def write(e, level=0):
            if e.op == "num":
                text = repr(e.args[0]) if e.kind != "b" else str(int(e.args[0]))
                return f"({text})" if text[0] == "-" else text
            if e.op == "var" or self.w.core(e) and not exact:
                return operand({"expr": self.w.render(e)})
            if e is not top and (e.op in _MEASURED
                                 or self.w.shared(e) and not exact
                                 or e.uid in self.w.cut):
                return operand(self.socket(self.w.number_node(e)))
            if e.op == "if":
                sides = [write(a, 1) for a in e.args]
                text = f"{sides[0]} ? {sides[1]} : {sides[2]}"
            elif e.op in ("neg", "!"):
                text = f"{'-' if e.op == 'neg' else '!'}{write(e.args[0], 7)}"
            elif e.op in _LEVEL:
                own = _LEVEL[e.op]
                text = f"{write(e.args[0], own)} {e.op} {write(e.args[1], own + 1)}"
            else:
                return f"{e.op}({', '.join(write(a) for a in e.args)})"
            return f"({text})" if _LEVEL[e.op] < level else text

        text = write(top)
        # An operand left behind by a branch that became its own node is dropped.
        read = [o for o in OPERANDS[:len(operands)] if re.search(rf"\b{o}\b(?!\()", text)]
        if len(read) < len(operands):
            swap = {old: OPERANDS[i] for i, old in enumerate(read)}
            text = re.sub(r"\b[a-z]1?\b(?!\()", lambda m: swap[m.group()], text)
            operands = [operands[OPERANDS.index(o)] for o in read]
        return text, operands

    def text(self, value):
        if isinstance(value, str):
            return value
        head = value[0]
        if head == "text":
            return ["text", *(self.text(v) for v in value[1:])]
        if head in ("number", "integer"):
            return [head, self.number(value[1]), value[2]]
        if head == "value":
            return [head, self.formula(value[1], exact=True), value[2]]
        return ["choose", self.number(value[1]), self.text(value[2]), self.text(value[3])]

    def data(self, value):
        if not isinstance(value, tuple):
            return value
        head = value[0]
        if head == "num":
            if value[1].kind == "m":
                return ["value", self.formula(value[1], exact=True)]
            kind = {"f": "number", "i": "integer", "b": "boolean"}[value[1].kind]
            return [kind, self.number(value[1])]
        if head == "object":
            return ["object", *([k, self.data(v)] if c is None
                                else ["when", self.number(c), k, self.data(v)]
                                for c, k, v in value[1:])]
        if head == "list":
            return ["list", *(self.data(v) if c is None else ["when", self.number(c), self.data(v)]
                              for c, v in value[1:])]
        if head == "choose":
            return ["choose", self.number(value[1]), self.data(value[2]), self.data(value[3])]
        return self.text(value)

    def point(self, value):
        return [self.number(value[0]), self.number(value[1])]

    def any(self, name, value):
        if isinstance(value, Expr):
            return self.number(value)
        if name in ("line", "entries"):
            return self.data(value)
        if name == "points":
            return [self.point(p) if c is None else ["when", self.number(c), self.point(p)]
                    for c, p in value]
        if name == "allowances":
            return [[self.text(k), self.number(v)] if c is None
                    else ["when", self.number(c), self.text(k), self.number(v)]
                    for c, k, v in value]
        if name in ("side_a", "side_b"):
            return [[self.text(p), self.text(e)] if c is None
                    else ["when", self.number(c), [self.text(p), self.text(e)]]
                    for c, p, e in value]
        if isinstance(value, tuple) and value and isinstance(value[0], Expr):
            return self.point(value)
        return self.text(value)


def _count(writer, value):
    if isinstance(value, Expr):
        writer.count(value)
    elif isinstance(value, merge.Part):
        for v in value.values.values():
            _count(writer, v)
        for items in value.lists.values():
            _count(writer, items)
    elif isinstance(value, (tuple, list)):
        for v in value:
            _count(writer, v)


def write(pattern: merge.Part, refusals, parameters: dict) -> dict:
    """The graph document for a merged pattern. ``parameters`` is every setting's
    ``{default, map?}``; the graph declares those a core formula reads."""
    for thrift in range(4):
        w = Writer(parameters, thrift)
        _count(w, pattern)
        _count(w, [c for c, _ in refusals])
        try:
            top = w.part(pattern, None, "")
            w.check_size()
            break
        except Unsupported:
            if thrift == 3:
                raise
    slots = Slots(w)
    node = next(n for n in w.nodes if n["id"] == top)
    refuse = [[slots.number(c) if c is not None else 1, why] for c, why in refusals]
    if refuse:
        node["params"]["refuse"] = refuse
        for name, held in slots.inputs.items():
            node["inputs"][name] = held
        w.nodes.remove(node)
        w.nodes.append(node)
    outputs = {}
    by_id = {n["id"]: n for n in w.nodes}
    for socket, held in node["inputs"].items():
        if socket.startswith("piece_"):
            name = by_id[held]["params"].get("name", "piece")
            if isinstance(name, str):
                outputs.setdefault(name, held)
    outputs["pattern"] = top
    doc = {"version": "1.2", "kernel": "soft", "units": "mm",
           "parameters": {k: v for k, v in parameters.items() if k in w.used},
           "derived": w.derived, "nodes": w.nodes, "outputs": outputs}
    return {k: v for k, v in doc.items() if v != {} and v != []}
