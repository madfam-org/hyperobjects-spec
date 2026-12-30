"""One pattern out of a script's branches.

Each branch leaves a finished pattern. Two patterns become one by walking them side by
side: a number that differs becomes a choice, and an edge, mark or piece only one of them
has is kept with the condition under which it is there.
"""

from __future__ import annotations

import math
from difflib import SequenceMatcher

from . import standin
from . import symbols as sym
from .bounded import Table
from .symbols import Expr, Num, Unsupported, expr_of


class Part:
    """One thing a pattern is made of, before it is a node."""

    __slots__ = ("lists", "op", "values")

    def __init__(self, op, values, lists=None):
        self.op, self.values, self.lists = op, values, lists or {}

    def __repr__(self):
        return f"<{self.op} {self.key()[1:]}>"

    def key(self):
        v = self.values
        if self.op == "internal_row":
            return self.op, v["index"].uid, v["label"], v["kind"]
        if self.op == "notch_row":
            return self.op, v["index"].uid, v["label"], v["edge"]
        names = {"edge": ("name",), "piece": ("name",), "notch": ("edge", "label"),
                 "internal": ("label", "kind"), "trace": ("count",),
                 "seam": ("side_a", "side_b")}.get(self.op, ())
        if self.op == "material":
            return "material", v["line"][1:2]
        return (self.op, *(v[n] for n in names))


# ── A finished pattern, as parts ──────────────────────────────────────────────

def words(value):
    if value is None:
        return ""
    if isinstance(value, standin.Text):
        return value.value()
    if isinstance(value, Num):
        return standin.text_of(value).value()
    return str(value)


def _place(p):
    return expr_of(p.x), expr_of(p.y)


def _always(items):
    return tuple((None, item) for item in items)


def data(value):
    if isinstance(value, Table):
        return ("list", *((when, data(cell)) for when, cell in value.cells))
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Num):
        return ("num", value.e)
    if isinstance(value, standin.Text):
        return value.value()
    if isinstance(value, dict):
        if not all(isinstance(k, str) for k in value):
            raise Unsupported("notes keyed by something other than text")
        return ("object", *((None, k, data(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return ("list", *((None, data(v)) for v in value))
    raise Unsupported(f"a {type(value).__name__} in the notes")


def curve_part(expr: Expr) -> Part:
    coords = expr.args[:-1] if expr.op == "bezier_run" else expr.args
    pairs = tuple(zip(coords[::2], coords[1::2], strict=True))
    if expr.op == "line":
        return Part("line", {"start": pairs[0], "end": pairs[1]})
    if expr.op in ("bezier", "bezier_run"):
        names = ("start", "control_1", "control_2", "end")
        values = dict(zip(names, pairs, strict=True))
        if expr.op == "bezier_run":
            values["flatness"] = expr.args[-1]
        return Part(expr.op, values)
    return Part("curve_through", {"start": pairs[0], "end": pairs[1],
                                  "bulge": expr.args[4], "side": expr.args[5]})


def edge_part(expr: Expr) -> Part:
    return Part("edge", {"name": expr.args[0]},
                {"curve": _always(curve_part(c) for c in expr.args[1:])})


def _edge(edge) -> Part:
    return Part("edge", {"name": words(edge.name)},
                {"curve": _always(curve_part(c) for c in edge._curves())})


def _side(side):
    return tuple((None, words(piece), words(edge)) for piece, edge in side)


def _beside(point):
    """``(edge, at, flatness, offset)`` of a point set off to the left of an edge."""
    found = []
    for coordinate, sign, across in ((point[0], "-", "tangent_y"), (point[1], "+", "tangent_x")):
        if coordinate.op not in "+-" or coordinate.args[0].op != "point":
            return None
        spot, moved = coordinate.args
        if moved.op != "*" or "point" not in (moved.args[0].op, moved.args[1].op):
            return None
        way, offset = moved.args if moved.args[0].op == "point" else moved.args[::-1]
        edge, at, read, flat = spot.args
        if read != ("x" if across == "tangent_y" else "y") \
                or way.args != (edge, at, across, flat):
            return None
        found.append((edge, at, flat, offset if coordinate.op == sign
                      else expr_of(sym.negative(sym.wrap(offset)))))
    return found[0] if found[0] == found[1] else None


def _trace(points) -> Part | None:
    """Points spaced evenly along one edge, as the one node that draws them."""
    if len(points) < 3:
        return None
    spots = [_beside(p) for p in points]
    if None in spots or len({(s[0], s[2], s[3]) for s in spots}) != 1:
        return None
    edge, start, flat, offset = spots[0]
    # An ulp can put a sample on the next segment and change the tangent at a
    # corner. Keep explicit points for varying fractions: matching a sample of
    # settings cannot prove that interpolation is exact at every setting.
    if any(s[1].op != "num" for s in spots):
        return None
    at = [s[1].args[0] for s in spots]
    last = len(at) - 1
    # Computing the last sample can round away from the original endpoint.
    # Try its neighbours too, but only use a trace that replays every fraction
    # in the order of operations used by the soft pack's _trace.
    for end in (at[-1], math.nextafter(at[-1], -math.inf), math.nextafter(at[-1], math.inf)):
        if all(v == at[0] + (end - at[0]) * i / last for i, v in enumerate(at)):
            return Part("trace", {"start": start, "end": expr_of(end), "count": expr_of(len(at)),
                                  "offset": offset, "flatness": flat},
                        {"edge": _always([edge_part(edge)])})
    return None


def _internal(i) -> Part:
    if isinstance(i, standin.InternalRow):
        body = _internal(i.mark)
        if body.lists["trace"]:
            raise Unsupported("a repeated internal tracing a curve")
        return Part("internal_row", {
            **body.values, "first": i.first, "stop": i.stop, "index": i.index, "keep": i.keep,
        })
    points = [_place(q) for q in i.points]
    trace = _trace(points)
    return Part("internal", {"label": words(i.label), "kind": words(i.kind),
                             "points": () if trace else _always(points)},
                {"trace": _always([trace] if trace else [])})


def _at(piece, notch) -> Expr:
    """Where the graph's piece must be told a notch is. The kernel counts from the other end
    of an edge it turned around, but not for a notch added to the piece afterwards."""
    if id(notch) in piece.given or not piece.turned():
        return expr_of(notch.t)
    return expr_of(1.0 - notch.t)


def _notch(piece, notch) -> Part:
    if isinstance(notch, standin.NotchRow):
        if id(notch) not in piece.given:
            raise Unsupported("a row of notches added after drawing")
        n = notch.mark
        return Part("notch_row", {"edge": words(n.edge), "at": expr_of(n.t),
                                  "label": words(n.label), "index": notch.index,
                                  "first": notch.first, "while": notch.condition})
    return Part("notch", {"edge": words(notch.edge), "at": _at(piece, notch),
                          "label": words(notch.label)})


def _piece(p) -> Part:
    grain = [] if p.grainline is None else [Part("grainline", {
        "start": _place(p.grainline.start), "end": _place(p.grainline.end)})]
    cut = Part("cut", {"quantity": expr_of(p.cut.quantity), "on_fold": expr_of(p.cut.on_fold),
                       "fold_edge": words(p.cut.fold_edge), "mirror": expr_of(p.cut.mirror)})
    return Part(
        "piece",
        {"name": words(p.name), "label": words(p.label),
         "seam_allowance": expr_of(p.seam_allowance),
         "allowances": tuple((None, words(k), expr_of(v)) for k, v in p.allowances.items())},
        {"edge": _always(_edge(e) for e in p.drawn),
         "notch": _always(_notch(p, n) for n in p.notches),
         "internal": _always(_internal(i) for i in p.internals),
         "grainline": _always(grain), "cut": _always([cut])},
    )


def pattern_part(pattern) -> Part:
    return Part("pattern", {"name": words(pattern.name)}, {
        "piece": _always(_piece(p) for p in pattern.pieces),
        "seam": _always(Part("seam", {
            "side_a": _side(s.side_a), "side_b": _side(s.side_b),
            "tolerance": expr_of(s.tol_mm), "ease": expr_of(s.ease_mm)})
            for s in pattern.seam_checks),
        "material": _always(Part("material", {"line": data(line)}) for line in pattern.bom),
        "notes": _always([Part("notes", {"entries": data(pattern.metadata)})]
                         if pattern.metadata else []),
    })


# ── Two patterns, one ─────────────────────────────────────────────────────────

def simplest(condition: Expr | None) -> Expr | None:
    """``condition``, or the shortest one met so far that agrees with it at every sample.
    None when it always holds. Where the samples miss a difference the proof finds it."""
    if condition is None:
        return None
    truth = sym.TRACER.vals(condition) != 0
    if truth.all():
        return None
    known = sym.TRACER.conditions
    key = truth.tobytes()
    if key not in known or condition.size < known[key].size:
        known[key] = condition
    return known[key]


def _under(c, condition):
    return simplest(c if condition is None else sym.both(c, condition))


def _either(c, a, b):
    if a is b:
        return a
    yes = c if a is None else sym.both(c, a)
    no = sym.negate(c) if b is None else sym.both(sym.negate(c), b)
    return simplest(sym.either(yes, no))


def number(c, a, b):
    if a is b:
        return a
    # Two choices that share a side are one choice.
    if a.op == "if" and a.args[2] is b:
        c, a = simplest(sym.both(c, a.args[0])), a.args[1]
    elif b.op == "if" and b.args[1] is a:
        c, b = simplest(sym.either(c, b.args[0])), b.args[2]
    return a if c is None else expr_of(sym.select(c, sym.wrap(a), sym.wrap(b)))


def text(c, a, b):
    return a if a == b else ("text", ("choose", c, a, b))


def _sequence(c, one, two, key, join):
    """Two lists of ``(condition, ...)`` entries, matched by ``key`` in order."""
    if one == two:
        return one
    keys = [[key(e) for e in side] for side in (one, two)]
    if keys[0] == keys[1]:
        pairs = [("equal", 0, len(one), 0, len(two))]
    else:
        pairs = SequenceMatcher(None, *keys, autojunk=False).get_opcodes()
    out, other = [], sym.negate(c)
    for tag, a0, a1, b0, b1 in pairs:
        if tag == "equal":
            out += [(_either(c, a[0], b[0]), *join(c, a[1:], b[1:]))
                    for a, b in zip(one[a0:a1], two[b0:b1], strict=True)]
        else:
            out += [(_under(c, e[0]), *e[1:]) for e in one[a0:a1]]
            out += [(_under(other, e[0]), *e[1:]) for e in two[b0:b1]]
    return tuple(out)


def points(c, one, two):
    def join(c, a, b):
        return ((number(c, a[0][0], b[0][0]), number(c, a[0][1], b[0][1])),)
    if len(one) == len(two):
        return _sequence(c, one, two, lambda e: 0, join)
    return _sequence(c, one, two, lambda e: (e[1][0].uid, e[1][1].uid), join)


def any_data(c, a, b):
    if a == b and type(a) is type(b):
        return a
    heads = [v[0] if isinstance(v, tuple) else type(v).__name__ for v in (a, b)]
    if heads == ["object", "object"]:
        return ("object", *_sequence(c, a[1:], b[1:], lambda e: e[1],
                                     lambda c, x, y: (x[0], any_data(c, x[1], y[1]))))
    if heads == ["list", "list"] and len(a) == len(b):
        return ("list", *_sequence(c, a[1:], b[1:], lambda e: 0,
                                   lambda c, x, y: (any_data(c, x[0], y[0]),)))
    if heads == ["num", "num"] and a[1].kind == b[1].kind:
        return ("num", number(c, a[1], b[1]))
    return ("choose", c, a, b)


_JOIN = {
    "points": points,
    "line": any_data, "entries": any_data,
    "allowances": lambda c, a, b: _sequence(
        c, a, b, lambda e: e[1], lambda c, x, y: (x[0], number(c, x[1], y[1]))),
    "side_a": lambda c, a, b: _sequence(c, a, b, lambda e: e[1:], lambda c, x, y: x),
    "side_b": lambda c, a, b: _sequence(c, a, b, lambda e: e[1:], lambda c, x, y: x),
}


def parts(c, a: Part, b: Part) -> Part:
    values = {}
    for name, x in a.values.items():
        y = b.values[name]
        if name in _JOIN:
            values[name] = _JOIN[name](c, x, y)
        elif isinstance(x, Expr):
            values[name] = number(c, x, y)
        elif isinstance(x, tuple) and isinstance(x[0], Expr):
            values[name] = tuple(number(c, p, q) for p, q in zip(x, y, strict=True))
        else:
            values[name] = text(c, x, y)
    lists = {
        name: _sequence(c, a.lists[name], b.lists[name], lambda e: e[1].key(),
                        lambda c, x, y: (parts(c, x[0], y[0]),))
        for name in a.lists
    }
    return Part(a.op, values, lists)


def whole(tree):
    """The branch tree as ``(pattern or None, [(condition, why it is refused)])``."""
    if tree[0] == "leaf":
        return tree[1]
    _, c, yes, no = tree
    if tree[0] == "guard":
        yes = sym.TRACER.guards.get((yes, c))
        if yes is None:
            return whole(no)
    (one, refused), (two, refused_too) = whole(yes), whole(no)
    # Identical guards on both sides do not depend on this branch. Otherwise
    # preserve their exact path: sample equivalence can erase an untried combination.
    if refused == refused_too:
        refusals = refused
    else:
        other = sym.negate(c)
        refusals = [(c if r is None else sym.both(c, r), why) for r, why in refused]
        refusals += [(other if r is None else sym.both(other, r), why)
                     for r, why in refused_too]
    if one is None or two is None:
        return one or two, refusals
    return parts(c, one, two), refusals
