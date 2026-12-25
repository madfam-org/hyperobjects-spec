"""A traced garment as a graph document.

Nodes are made on demand and in the order they are needed: a piece asks for its edges, an
edge for its points, a formula for the lines it measures. A formula that only reads settings
is written where it is used, or declared as a named value when it is long or used often. One
that reads something measured cannot be declared, so where it would be, it becomes a
``value`` node.
"""

from __future__ import annotations

import numpy as np

from fc_spec.graph.graph_engine import LETTERS, MOST_EDGES, MOST_FOLLOWED, MOST_IN_A_SEAM
from hyperobject_graph.expression import FUNCTIONS

from ..emit import MAX_SIZE, MAX_TEXT, Formulas, literal
from ..symbolic import Expr, Num, Unsupported
from ..trace import Choice
from .joins import EitherEdge, EitherPiece, OneOf
from .recorder import Recorder, Restart, Values, exprs_in, measured_in, use, walk
from .rows import Book, Many, Only, Rounded, Shelf, Whole
from .standin import Bow, Edge, Line, Piece, Segment, Walk, _settled, _shapes
from .text import Shown, Text, Which, is_condition, spelled
from .words import Labels

MOST_NODES, LONGEST = 500, 250


class Full(Exception):
    """More measured numbers than a node has sockets for."""


class Scope:
    """What the formulas of one node may read: its number sockets, and its local names."""

    def __init__(self, local=None, drawn=None):
        self.letters: dict[str, str] = {}
        self.local, self.drawn = local or {}, drawn or {}
        self.edges: dict[str, str] = {}
        #: Set when the node ran out of sockets: every measured formula gets its own node.
        self.apart = False

    def letter(self, node: str) -> str:
        if node not in self.letters:
            if len(self.letters) == len(LETTERS):
                raise Full
            self.letters[node] = LETTERS[len(self.letters)]
        return self.letters[node]

    def sockets(self) -> dict:
        return {**self.edges, **{letter: node for node, letter in self.letters.items()}}


class Written(Formulas):
    """Formulas as text, where some of the numbers come out of nodes."""

    def __init__(self, reserved, drawing: Drawing):
        super().__init__(reserved)
        self.d, self.r = drawing, drawing.r
        self.scope = Scope()
        self.values: dict[int, str] = {}
        self.tight = False
        self._read: dict[int, frozenset] = {}

    def reads(self, expr: Expr) -> frozenset:
        """The names it reads that are not settings: ``@n`` and ``#n``."""
        found = self._read.get(expr.uid)
        if found is None:
            if expr.op == "var":
                found = frozenset(expr.args) if expr.args[0][0] in "@#" else frozenset()
            else:
                found = frozenset().union(*(self.reads(a) for a in expr.args
                                            if isinstance(a, Expr)))
            self._read[expr.uid] = found
        return found

    def only_here(self, names) -> bool:
        """Whether some of the names mean something inside one node only."""
        return any(n[0] == "#" or n in self.scope.drawn or self.r.free(self.r.variable_named(n).e)
                   for n in names)

    def count(self, expr: Expr):
        self.used[expr.uid] += 1
        if self.used[expr.uid] == 1:
            for arg in expr.args:
                if isinstance(arg, Expr):
                    self.count(arg)

    def text(self, expr: Expr, at: int = 0) -> str:
        names = self.reads(expr)
        if not names:
            if self.tight and expr.hint is None and expr.size > 3:
                expr.hint = "step"
            return super().text(expr, at)
        here = self.only_here(names)
        if expr.op == "var":
            name = expr.args[0]
            if name in self.scope.local:
                return self.scope.local[name]
            if name in self.scope.drawn:
                return self.scope.drawn[name]
            if here:
                raise Loose(sorted(self.r.free(expr))[0])
            return self.scope.letter(self.d.number_node(name))
        if here:
            level, body = self._body(expr)
            if len(body) > LONGEST and not self.tight:
                # Whatever is the same for every copy gets a name of its own.
                self.tight = True
                level, body = self._body(expr)
                self.tight = False
            if len(body) > LONGEST:
                raise Unsupported("a formula for one copy that is too long")
            return f"({body})" if level < at else body
        if expr.uid in self.values:
            return self.scope.letter(self.values[expr.uid])
        if (expr.hint is not None or self.scope.apart or self.tight or expr.size > MAX_SIZE
                or self.used[expr.uid] > 2 and expr.size > 3):
            return self.scope.letter(self.value_node(expr))
        level, body = self._body(expr)
        if len(body) > MAX_TEXT:
            return self.scope.letter(self.value_node(expr))
        return f"({body})" if level < at else body

    def value_node(self, expr: Expr) -> str:
        hint, expr.hint = expr.hint, None
        node = self.d.node("value", hint or "worked_out", {}, lambda w: {
            "value": {"expr": self._body(expr)[1]}})
        expr.hint = hint
        self.values[expr.uid] = node
        return node

    def __call__(self, value):
        """A number as a parameter takes it: plain, or a formula."""
        value = value.e if isinstance(value, Num) else value
        if isinstance(value, Expr):
            if value.op == "num":
                return literal(value.args[0])
            return {"expr": self.text(value)}
        return literal(float(value)) if not isinstance(value, bool) else value

    def condition(self, value):
        value = value.e if isinstance(value, Num) else value
        if value is None or isinstance(value, bool):
            return value is None or value
        return bool(value.args[0]) if value.op == "num" else self(value)


class Loose(Exception):
    """Something measured on one copy of a repeated thing, asked for outside of it."""


class Drawing:
    """The nodes of one graph, made as they are asked for."""

    def __init__(self, recorder: Recorder, reserved, labels: Labels):
        self.r, self.t, self.labels = recorder, recorder.t, labels
        self.nodes: list[dict] = []
        self.w = Written(reserved, self)
        self.names: set[str] = set()
        #: Lines already drawn, by what they look like: the shapes of their segments.
        self.drawn: dict = {}
        self.edges: dict[tuple, str] = {}
        self.points: dict[tuple, str] = {}
        self.outlines: dict[int, str] = {}
        self.measures: dict[str, str] = {}
        self.piece = ""

    # ── making nodes ──────────────────────────────────────────────────────────
    def claim(self, wanted: str) -> str:
        return self.w.claim(wanted)

    def node(self, kind, wanted, inputs, params, label=None, scope=None) -> str:
        """One node. ``params`` writes the settings and is told how to write a number."""
        name = self.claim(wanted)
        outer = self.w.scope
        for apart in (False, True):
            self.w.scope = scope = Scope(scope and scope.local, scope and scope.drawn)
            scope.apart = apart
            try:
                given = params(self.w) if params else {}
                break
            except Full:
                if apart:
                    self.w.scope = outer
                    raise Unsupported(
                        f"a {kind} that depends on more than {len(LETTERS)} measured numbers"
                    ) from None
        self.w.scope = outer
        entry = {"id": name, "type": kind}
        connected = {**inputs, **scope.sockets()}
        if connected:
            entry["inputs"] = connected
        if given:
            entry["params"] = given
        entry["meta"] = {"label": self.labels(kind, wanted, self.piece, label, given)}
        self.nodes.append(entry)
        if len(self.nodes) > MOST_NODES:
            raise Unsupported(f"more than {MOST_NODES} nodes")
        return name

    # ── points and lines ──────────────────────────────────────────────────────
    def point(self, vec, stem="point") -> str:
        x, y = vec.pair()
        key = (self.piece, x.uid, y.uid)
        if key in self.points:
            return self.points[key]
        for (piece, ax, ay), node in self.points.items():
            if piece == self.piece and self._same(ax, x) and self._same(ay, y):
                self.points[key] = node
                return node
        node = self.node("point", f"{self.piece}_{(vec.names or [stem])[0]}", {},
                         lambda w: {"x": w(x), "y": w(y)})
        self.points[key] = node
        return node

    def _same(self, uid, expr):
        other = self.by_uid(uid)
        return np.allclose(other.vals, expr.vals, rtol=0, atol=1e-9)

    def by_uid(self, uid):
        if not hasattr(self, "_uids"):
            self._uids = {}
        if len(self._uids) != len(self.t.table.known):
            self._uids = {e.uid: e for e in self.t.table.known.values()}
        return self._uids[uid]

    def _step(self, w, segment, last):
        """One segment as a step of a path; the last one stops where the path does."""
        def pair(p):
            return [w(v) for v in p.pair()]
        end = [] if last else pair(segment.p1)
        if isinstance(segment, Line):
            return ["line", *end]
        if isinstance(segment, Bow):
            return ["bow", w(segment.bulge * segment.side), *end]
        return ["curve", *pair(segment.c0), *pair(segment.c1), *end]

    def steps(self, w, segments, snapped=True) -> list:
        out = []
        for at, item in enumerate(segments):
            last = snapped and at == len(segments) - 1
            if isinstance(item, Many):
                with self.local(w, {item.counter: "k"}):
                    step = self._step(w, item.value, False)
                out.append(["each", w(item.count), step])
            else:
                out.append(self._step(w, item, last))
        return out

    def local(self, w, names):
        return _Local(w.scope, names)

    def edge(self, edge: Edge) -> str:
        """The node that draws an edge."""
        key = (self.piece, id(edge))
        if key in self.edges:
            return self.edges[key]
        stem = f"{self.piece}_{edge.name}" if self.piece else edge.name
        if isinstance(edge, EitherEdge):
            yes, no = self.edge(edge.yes), self.edge(edge.no)
            look = (stem, yes, no, edge.when.uid)
            node = self.edges.get(look) or self.node(
                "either_edge", stem, {"if_true": yes, "if_false": no},
                lambda w: {"when": w.condition(edge.when)}, label=edge.name)
        else:
            segments = _settled(edge.segments)
            look = (stem, edge.flat, self._look(segments))
            node = self.edges.get(look) or self.line(edge.name, segments, stem, edge.name,
                                                     edge.flat)
        self.edges[key] = self.edges[look] = node
        return node

    def line(self, name, segments, stem, label=None, flat=None) -> str:
        first, last = segments[0], segments[-1]
        start = self._end(first, 0, "p0")
        ends = {"from": self.point(start, "corner"),
                "to": self.point(self._end(last, None, "p1"), "corner")}
        named = {"name": name} if name else {}
        if flat is not None:
            named["straight_within"] = literal(flat)
        if len(segments) == 1 and not isinstance(first, Many) and flat is None:
            kind = "line" if isinstance(first, Line) else \
                "bow" if isinstance(first, Bow) else "curve"

            def params(w):
                if kind == "line":
                    return dict(named)
                if kind == "bow":
                    return {**named, "bulge": w(first.bulge * first.side)}
                return {**named, "handle_1": [w(v) for v in first.c0.pair()],
                        "handle_2": [w(v) for v in first.c1.pair()]}
        else:
            kind = "path"

            def params(w):
                return {**named, "steps": self.steps(w, segments)}
        node = self.node(kind, stem, ends, params, label=label)
        self.drawn.setdefault(self._look(segments), node)
        return node

    def _end(self, segment, which, side):
        if not isinstance(segment, Many):
            return getattr(segment, side)
        at = self.t.table.num(0) if which == 0 else (Num(self.t, segment.count) - 1).e
        return self.r.swap(getattr(segment.value, side), {segment.counter: at})

    def _look(self, segments):
        out = []
        for s in _shapes(segments):
            if isinstance(s, Many):
                out.append((s.counter, s.count.uid, *(v.uid for p in s.value for v in p)))
            else:
                out.append(tuple(v.uid for p in s for v in p))
        return tuple(out)

    # ── what is measured ──────────────────────────────────────────────────────
    def number_node(self, name: str) -> str:
        """The node that gives the measured number called ``@n``."""
        if name not in self.measures:
            piece, self.piece = self.piece, ""
            about = self.r.measured[name]
            self.measures[name] = getattr(self, f"_{about['kind']}")(about)
            self.piece = piece
        return self.measures[name]

    def _measured_line(self, segments, either_way=False) -> str:
        segments = _settled(segments)
        look = self._look(segments)
        if look not in self.drawn:
            back = [s.reversed() for s in reversed(segments) if not isinstance(s, Many)]
            behind = self._look(back) if either_way and len(back) == len(segments) else None
            if behind in self.drawn:
                return self.drawn[behind]
            self.line("", segments, "drawn_line")
        return self.drawn[look]

    def _tolerance(self, value, assumed=0.2):
        return {} if value == assumed else {"tolerance": literal(value)}

    def _length(self, about) -> str:
        edge = self._measured_line(about["of"], either_way=True)
        return self.node("measure", f"{edge}_length", {"edge": edge},
                         lambda w: self._tolerance(about["tol"]))

    def _along(self, about) -> str:
        edge = self._measured_line(about["of"])
        what = about["what"]
        return self.node("along", f"{edge}_at_{what}", {"edge": edge}, lambda w: {
            "at": w(about["t"]), "read": what, **self._tolerance(about["tol"])})

    def _area(self, about) -> str:
        piece = self.outline(about["of"])
        return self.node("area", f"{piece}_area", {"piece": piece},
                         lambda w: {**self._tolerance(about["tol"]),
                                    **({"even_undrawn": True} if self.sum_all else {})})

    def _fit(self, about) -> str:
        tried, miss = about["unknown"].args[0], about["miss"]
        lines = [n for n in measured_in(miss) if tried in self.r.free(self.r.variable_named(n).e)]
        if any(self.r.measured[n]["kind"] != "length" for n in lines):
            raise Unsupported("fitting by something other than a length")
        if len(lines) > 3:
            raise Unsupported("fitting more than three lines at once")
        tols = {self.r.measured[n]["tol"] for n in lines}
        if len(tols) > 1:
            raise Unsupported("fitting lines measured at two tolerances")
        drawn = dict(zip(lines, ("drawn", "drawn_2", "drawn_3"), strict=False))
        makes, target = miss, None
        if miss.op == "-" and tried not in self.r.free(miss.args[1]):
            makes, target = miss.args

        def params(w):
            out = {"low": w(about["low"]), "high": w(about["high"])}
            for at, name in enumerate(lines):
                segments = _settled(self.r.measured[name]["of"])
                start = self._end(segments[0], 0, "p0")
                out["line" if not at else f"line_{at + 1}"] = [
                    ["from", *(w(v) for v in start.pair())], *self.steps(w, segments, False)]
            if tols:
                out.update(self._tolerance(tols.pop()))
                tols.add(self.r.measured[lines[0]]["tol"])
            written = w(makes)
            if written != {"expr": "drawn"}:
                out["makes"] = written
            if target is not None:
                out["target"] = w(target)
            if about["within"]:
                out["within"] = about["within"]
            if about["narrowed"] > 1e-7:
                out["narrowed_to"] = about["narrowed"]
            return out
        return self.node("fit", "fitted", {}, params, scope=Scope({tried: "v"}, drawn))

    # ── pieces ────────────────────────────────────────────────────────────────
    def outline(self, piece: Piece) -> str:
        """The node that joins a piece's edges up, before anything is marked on it."""
        before, self.piece = self.piece, piece.name.replace("-", "_")
        edges = [self.edge(e) for e in piece.edges]
        key = (piece.name, *edges)
        node = self.outlines.get(key)
        if node is None:
            if len(edges) > MOST_EDGES:
                raise Unsupported(f"a piece with more than {MOST_EDGES} edges")
            sockets = {f"edge_{n}": e for n, e in enumerate(edges, 1)}
            node = self.outlines[key] = self.node("piece", self.piece, sockets, lambda w: {
                "name": piece.name, "label": self.text(w, piece.label)}, label=piece.name)
        self.piece = before
        return node

    def finished(self, piece) -> str:
        if isinstance(piece, EitherPiece):
            yes, no = self.finished(piece.yes), self.finished(piece.no)
            return self.node("either_piece", f"{piece.name}_either",
                             {"if_true": yes, "if_false": no},
                             lambda w: {"when": w.condition(piece.when)}, label=piece.name)
        at = self.outline(piece)
        self.piece = piece.name.replace("-", "_")

        def then(kind, stem, params, label=None):
            nonlocal at
            at = self.node(kind, f"{self.piece}_{stem}", {"piece": at}, params, label=label)

        def widths(w):
            rows = []
            for edge, width in piece.allowances.raw.items():
                when = []
                if isinstance(width, Only):
                    when, width = [w.condition(width.when)], width.value
                rows.append([edge, w(width), *when])
            return {"width": w(piece.seam_allowance), **({"edges": rows} if rows else {})}

        then("seam_allowance", "allowance", widths)
        if piece.notches.raw:
            then("notches", "notches", lambda w: {"marks": [
                self.notch(w, *_when(n)) for n in piece.notches.raw]})
        grain, when = piece.grainline, None
        if isinstance(grain, Only):
            grain, when = grain.value, grain.when
        if grain is not None:
            then("grain_line", "grain", lambda w: {
                "start": self.pair(w, grain.start), "end": self.pair(w, grain.end),
                **({"when": w.condition(when)} if when is not None else {})})
        for mark in piece.internals.raw:
            mark, when = _when(mark)
            then("marking", _stem(mark), lambda w, m=mark, c=when: self.marking(w, m, c),
                 label=_plain(mark))
        cut = piece.cut
        if (cut.quantity, cut.on_fold, cut.fold_edge, cut.mirror) != (1, False, None, False):
            def spec(w):
                out = {"quantity": w(cut.quantity), "on_fold": w.condition(cut.on_fold),
                       "fold_edge": self.text(w, cut.fold_edge or ""),
                       "mirror": w.condition(cut.mirror)}
                return {k: v for k, v in out.items() if v is not False and v != ""}
            then("cut", "cut", spec)
        self.piece = ""
        return at

    def pair(self, w, vec):
        return [w(v) for v in vec.pair()]

    def notch(self, w, mark, when):
        copies = None
        if isinstance(mark, Many):
            copies, counter, mark = w(mark.count), mark.counter, mark.value
            mark, inner = _when(mark)
            if inner is not None and when is not None:
                raise Unsupported("a notch with two conditions")
            when = when if inner is None else inner
        else:
            counter = None
        with self.local(w, {counter: "i"} if counter else {}):
            if not isinstance(mark.edge, str):
                raise Unsupported("a notch on an edge a setting picks")
            row = [mark.edge, w(mark.t), self.text(w, mark.label)]
            row += [copies if copies is not None else 1, w.condition(when)] \
                if when is not None else [copies] if copies is not None else []
        return row

    def placed(self, w, item):
        """A point of a marking, or a row of them."""
        if not isinstance(item, Many):
            return self.pair(w, item)
        with self.local(w, {item.counter: "k"}):
            return ["each", w(item.count), *self.pair(w, item.value)]

    def followed(self, w, item, tols):
        """The same for points that sit along an edge, or beside it."""
        point = item.value if isinstance(item, Many) else item
        names = frozenset().union(*(w.reads(e) for e in point.pair()))
        places = {n: self.r.measured[n] for n in names
                  if n[0] == "@" and self.r.measured[n]["kind"] == "along"}
        if isinstance(item, Many):
            places = {n: a for n, a in places.items()
                      if item.counter in self.r.free(self.r.variable_named(n).e)}
        if not places:
            return None
        about = next(iter(places.values()))
        if any((a["t"], a["tol"]) != (about["t"], about["tol"])
               or a["segments"] != about["segments"] for a in places.values()):
            return None
        edge = self.follow(w, self._measured_line(about["of"]))
        if edge is None:
            return None
        tols.add(about["tol"])
        with self.local(w, {item.counter: "k"} if isinstance(item, Many) else {}):
            share = w(about["t"])
            before, w.scope.drawn = w.scope.drawn, {n: a["what"] for n, a in places.items()}
            pair = self.pair(w, point)
            w.scope.drawn = before
            return ["along", edge, w(item.count) if isinstance(item, Many) else 1, share, *pair]

    def follow(self, w, node):
        """The socket of this node that an edge is connected to."""
        for socket, connected in w.scope.edges.items():
            if connected == node:
                return socket
        if len(w.scope.edges) == MOST_FOLLOWED:
            return None
        socket = f"edge_{len(w.scope.edges) + 1}"
        w.scope.edges[socket] = node
        return socket

    def marking(self, w, mark, when):
        copies, counter = None, None
        if isinstance(mark, Many):
            copies, counter, mark = w(mark.count), mark.counter, mark.value
            mark, inner = _when(mark)
            if inner is not None and when is not None:
                raise Unsupported("a marking with two conditions")
            when = when if inner is None else inner
        if not isinstance(mark.kind, str):
            raise Unsupported("a marking whose kind a setting picks")
        with self.local(w, {counter: "i"} if counter else {}):
            points, tols = [], set()
            for item in mark.points.raw:
                if isinstance(item, Only) or isinstance(item, Many) and isinstance(item.value, Only):
                    raise Unsupported("a marking with a point that is not always there")
                points.append(self.followed(w, item, tols) or self.placed(w, item))
            out = {"label": self.text(w, mark.label), "kind": mark.kind, "points": points}
            if len(tols) > 1:
                raise Unsupported("a marking that follows edges at two tolerances")
            out.update(self._tolerance(*tols) if tols else {})
            if copies is not None:
                out["copies"] = copies
            if when is not None:
                out["when"] = w.condition(when)
        return out

    # ── texts and facts ───────────────────────────────────────────────────────
    def text(self, w, value):
        if isinstance(value, Choice):
            value = spelled(value)
        if isinstance(value, str):
            return value
        if not isinstance(value, Text):
            raise Unsupported(f"{type(value).__name__} where a text belongs")
        bits = [self._bit(w, bit) for bit in value.bits]
        return bits[0] if len(bits) == 1 and bits[0][0] == "if" else bits

    def _bit(self, w, bit):
        if isinstance(bit, Shown):
            return [{"expr": w.text(bit.e)}, bit.how]
        if isinstance(bit, Which):
            return ["if", {"expr": w.text(bit.when)}, self.text(w, bit.yes), self.text(w, bit.no)]
        return bit

    def value(self, w, value):
        """Anything a script says about the pattern beside its shape."""
        if value is None or isinstance(value, (bool, str, int, float)):
            return value
        if isinstance(value, (Text, Choice)):
            said = self.text(w, value)
            return said if isinstance(said, str) else ["text", said]
        if isinstance(value, OneOf):
            return ["if", {"expr": w.text(value.when)}, self.value(w, value.yes),
                    self.value(w, value.no)]
        if isinstance(value, Rounded):
            return ["round", {"expr": w.text(value.source)}, value.digits]
        if isinstance(value, Num):
            if value.e.op == "num":
                number = value.e.args[0]
                return int(number) if isinstance(value, Whole) else number
            if is_condition(value.e, self.flags) and not isinstance(value, Whole):
                return ["yes_no", {"expr": w.text(value.e)}]
            formula = {"expr": w.text(value.e)}
            return ["whole", formula] if isinstance(value, Whole) else formula
        if isinstance(value, (Shelf, list, tuple)):
            out = ["list"]
            for item in value.raw if isinstance(value, Shelf) else value:
                item, when = _when(item)
                if isinstance(item, Many):
                    if when is not None or isinstance(item.value, Only):
                        raise Unsupported("a list of facts with a condition for each copy")
                    with self.local(w, {item.counter: "i"}):
                        out.append(["each", w(item.count), self.value(w, item.value)])
                elif when is not None:
                    out.append(["when", w.condition(when), self.value(w, item)])
                else:
                    out.append(self.value(w, item))
            return out
        if isinstance(value, (Book, dict)):
            rows = value.raw if isinstance(value, Book) else value
            if any(isinstance(v, Only) for v in rows.values()):
                raise Unsupported("a table with an entry that is not always there")
            return ["table", *([str(k), self.value(w, v)] for k, v in rows.items())]
        raise Unsupported(f"{type(value).__name__} among the facts")

    def facts(self, w, book, path=(), when=None):
        """A table of facts as rows, each with the whole path of names to it."""
        for key, value in (book.raw if isinstance(book, Book) else book).items():
            value, only = _when(value)
            if only is not None and when is not None:
                raise Unsupported("a fact with two conditions")
            there = when if only is None else only
            if isinstance(value, (Book, dict)) and (value.raw if isinstance(value, Book)
                                                    else value):
                yield from self.facts(w, value, (*path, str(key)), there)
                continue
            yield (*path, str(key)), value, there

    # ── the whole pattern ─────────────────────────────────────────────────────
    def side(self, ends, pattern) -> list[str]:
        """The edges one side of a seam is made of."""
        out = []
        for end in ends:
            if not isinstance(end, tuple) or not all(isinstance(e, str) for e in end):
                raise Unsupported("a seam whose edges a setting picks")
            piece = next((_when(p)[0] for p in pattern.pieces.raw
                          if _when(p)[0].name == end[0]), None)
            if piece is None:
                raise Unsupported(f"a seam with a piece that is never there ({end[0]})")
            out.append(self.edge_of(piece, end[1]))
        if len(out) > MOST_IN_A_SEAM:
            raise Unsupported(f"a seam of more than {MOST_IN_A_SEAM} edges")
        return out

    def edge_of(self, piece, name) -> str:
        if isinstance(piece, EitherPiece):
            having = [p for p in (piece.yes, piece.no) if _has(p, name)]
            if len(having) == 1:  # the seam is there when that outline is
                return self.edge_of(having[0], name)
            yes, no = self.edge_of(piece.yes, name), self.edge_of(piece.no, name)
            if yes == no:
                return yes
            key = (piece.name, name, "either")
            if key not in self.edges:
                self.edges[key] = self.node(
                    "either_edge", f"{piece.name}_{name}", {"if_true": yes, "if_false": no},
                    lambda w: {"when": w.condition(piece.when)}, label=name)
            return self.edges[key]
        before, self.piece = self.piece, piece.name.replace("-", "_")
        node = self.edge(piece.edge(name))
        self.piece = before
        return node


class _Local:
    """Names that mean something inside one repeated thing only."""

    def __init__(self, scope, names):
        self.scope, self.names = scope, names

    def __enter__(self):
        self.before, self.scope.local = self.scope.local, {**self.scope.local, **self.names}

    def __exit__(self, *_):
        self.scope.local = self.before


def _has(piece, name) -> bool:
    if isinstance(piece, EitherPiece):
        return _has(piece.yes, name) or _has(piece.no, name)
    return any(e.name == name for e in piece.edges.raw)


def _when(item):
    return (item.value, item.when) if isinstance(item, Only) else (item, None)


def _bare(item):
    while isinstance(item, (Only, Many)):
        item = item.value
    return item


def _plain(mark) -> str:
    label = _bare(mark).label
    return label if isinstance(label, str) else ""


def _stem(mark) -> str:
    words = "".join(c if c.isalnum() and c.isascii() else " " for c in _plain(mark)).split()
    return "_".join(words[:4]).lower() or _bare(mark).kind


def _count_all(d: Drawing, pattern):
    """How often each formula is used, counting those behind what is measured."""
    def everything(thing):
        yield from exprs_in(thing)

    seen, todo = set(), list(everything(pattern))
    while todo:
        expr = todo.pop()
        d.w.count(expr)
        for name in measured_in(expr):
            if name not in seen:
                seen.add(name)
                about = d.r.measured[name]
                todo += [e for k, v in about.items() if k not in ("of", "kind", "unknown")
                         for e in everything(v)]


def document(r: Recorder, pattern, declared: dict, flags, title: str, reserved,
             labels: Labels, sets=(), sum_all=False) -> dict:
    """``sets``: the pieces of each mode this graph also stands for. ``sum_all``: whether the
    script counts the cloth of pieces such a mode leaves out."""
    use(r)
    d = Drawing(r, [*reserved, *declared], labels)
    d.sum_all = sum_all
    d.flags = flags
    _count_all(d, pattern)
    try:
        return _document(d, pattern, declared, title, sets)
    except Loose as exc:
        r.spread_out(exc.args[0])  # raises Restart


def piece_names(pattern) -> list[str]:
    """The pieces a pattern can have, in order."""
    out = []
    for item in pattern.pieces.raw:
        item = _when(item)[0]
        name = (item.value if isinstance(item, Many) else item).name
        out += [name] if name not in out else []
    return out


def _document(d: Drawing, pattern, declared, title, sets) -> dict:
    outputs = {}
    for item in pattern.pieces.raw:
        piece, when = _when(item)
        if isinstance(piece, Many):
            d.r.spread_out(piece.counter)
        node = d.finished(piece)
        if when is not None:
            node = d.node("optional_piece", f"{piece.name}_when_asked_for", {"piece": node},
                          lambda w, c=when: {"when": w.condition(c)}, label=piece.name)
        outputs[piece.name] = node
    if not outputs:
        raise Unsupported("a pattern without pieces")
    for item in pattern.seam_checks.raw:
        seam, when = _when(item)
        if isinstance(seam, Many):
            d.r.spread_out(seam.counter)
        this, that = d.side(seam.side_a, pattern), d.side(seam.side_b, pattern)

        def params(w, seam=seam, when=when):
            out = {"tolerance": w(seam.tol_mm), "ease": w(seam.ease_mm)}
            out = {k: v for k, v in out.items() if v != {"tolerance": 1.5, "ease": 0}[k]}
            return {**out, **({"when": w.condition(when)} if when is not None else {})}
        d.node("seam", f"sew_{this[0]}", {
            **{f"this_{n}": node for n, node in enumerate(this, 1)},
            **{f"that_{n}": node for n, node in enumerate(that, 1)}}, params,
            label=(this[0], that[0]))
    if pattern.bom.raw:
        def lines(w):
            rows = []
            for item in pattern.bom.raw:
                item, when = _when(item)
                if isinstance(item, Many):
                    d.r.spread_out(item.counter)
                raw = dict(item.raw if isinstance(item, Book) else item)
                row = [d.value(w, raw.pop(k)) if k in raw else None
                       for k in ("item", "qty", "unit", "note")]
                if raw:
                    raise Unsupported(f"a material that also says {sorted(raw)}")
                if when is not None:
                    row.append(w.condition(when))
                else:
                    while row and row[-1] is None:
                        row.pop()
                rows.append(row)
            return {"lines": rows}
        d.node("materials", "materials", {}, lines)

    def facts(w):
        return {"pattern": pattern.name, **({"sets": list(sets)} if sets else {}), "entries": [
            [list(path), d.value(w, value), *([w.condition(when)] if when is not None else [])]
            for path, value, when in d.facts(w, pattern.metadata)]}
    if not isinstance(pattern.name, str) or pattern.units != "mm":
        raise Unsupported("a pattern whose name or units a setting picks")
    d.node("facts", "facts", {}, facts)
    for when, said in pattern.refusals:
        d.node("refuse", "refusal", {}, lambda w, c=when, s=said: {
            "when": w.condition(c), "say": d.text(w, s)})
    if len(d.w.derived) > 256:
        raise Unsupported(f"more than 256 named values ({len(d.w.derived)})")
    unknown = d.w.functions - set(FUNCTIONS)
    if unknown:
        raise Unsupported(f"functions a formula does not have: {sorted(unknown)}")
    return {
        "version": "1.2.0", "kernel": "soft", "units": "mm", "meta": {"title": title},
        "parameters": {k: v for k, v in declared.items() if k in d.w.parameters},
        "derived": d.w.derived, "nodes": d.nodes, "outputs": outputs,
    }


__all__ = ["document", "piece_names"]
