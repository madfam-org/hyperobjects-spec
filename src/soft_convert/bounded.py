"""Keep two common uses of a variable range symbolic.

The converter can count a filtered range with a numeric loop and describe a small
rectangular table with conditional list entries. Both have hard limits. A sample
maximum cannot establish the size of either.
"""

from __future__ import annotations

import ast
import symtable
from functools import cache

from . import standin
from . import symbols as sym
from .symbols import Unsupported, expr_of

MAX_TURNS = 200  # The existing settle node's upper limit.
MAX_CELLS = 256
MAX_WORK = 65_536  # Total steps and cells, across all branches of one conversion.


def _names(expr):
    return {n.id for n in ast.walk(expr) if isinstance(n, ast.Name)}


def _scalar(value):
    return type(value) in (int, float) and abs(value) <= 2**53


def _numeric(expr):
    """Pure arithmetic only. In particular, an absent table cell cannot raise."""
    if isinstance(expr, ast.Name):
        return True
    if isinstance(expr, ast.Constant):
        return _scalar(expr.value)
    if isinstance(expr, ast.UnaryOp):
        return isinstance(expr.op, (ast.UAdd, ast.USub)) and _numeric(expr.operand)
    if isinstance(expr, ast.BinOp):
        if isinstance(expr.op, (ast.Div, ast.Mod)):
            if not isinstance(expr.right, ast.Constant) or not expr.right.value:
                return False
        elif not isinstance(expr.op, (ast.Add, ast.Sub, ast.Mult)):
            return False
        return _numeric(expr.left) and _numeric(expr.right)
    return False


def _comparison(expr):
    return (isinstance(expr, ast.Compare) and len(expr.ops) == 1
            and isinstance(expr.ops[0], (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE))
            and _numeric(expr.left) and _numeric(expr.comparators[0]))


def _entry(expr, indices):
    if isinstance(expr, ast.IfExp):
        return (_names(expr.test) <= indices and (_comparison(expr.test) or _numeric(expr.test))
                and _entry(expr.body, indices) and _entry(expr.orelse, indices))
    if isinstance(expr, ast.List):
        return all(_numeric(item) for item in expr.elts)
    return _numeric(expr) or (isinstance(expr, ast.Constant) and isinstance(expr.value, str))


def _called(expr, name):
    return (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
            and expr.func.id == name and len(expr.args) == 1 and not expr.keywords)


def _range(loop):
    if (isinstance(loop.target, ast.Name) and _called(loop.iter, "range")
            and _numeric(loop.iter.args[0])):
        return loop.iter.args[0]
    return None


def _call(name, bounds, indices, body):
    args = ast.arguments([], [ast.arg(i) for i in indices], None, [], [], None, [])
    captured = [ast.Name(n, ast.Load()) for n in sorted(_names(body).difference(indices))]
    return ast.Call(ast.Name(name, ast.Load()),
                    [*bounds, ast.Tuple(captured, ast.Load()), ast.Lambda(args, body)], [])


def _count(call):
    if not _called(call, "sum"):
        return None
    gen = call.args[0]
    if not (isinstance(gen, ast.GeneratorExp) and len(gen.generators) == 1
            and isinstance(gen.elt, ast.Constant) and type(gen.elt.value) is int
            and gen.elt.value == 1):
        return None
    loop = gen.generators[0]
    end = _range(loop)
    if (end is not None and _names(end) and not loop.is_async and len(loop.ifs) == 1
            and _comparison(loop.ifs[0])):
        return _call("_ho_count", [end], [loop.target.id], loop.ifs[0])
    return None


def _table(init, outer, later, closed):
    """A new list, filled by two independent loops and handed straight to metadata."""
    if not (isinstance(init, ast.Assign) and len(init.targets) == 1
            and isinstance(init.targets[0], ast.Name)
            and isinstance(init.value, ast.List) and not init.value.elts
            and isinstance(outer, ast.For) and not outer.orelse and len(outer.body) == 1):
        return None
    inner = outer.body[0]
    if not (isinstance(inner, ast.For) and not inner.orelse and len(inner.body) == 1
            and isinstance(inner.body[0], ast.Expr)):
        return None
    name = init.targets[0].id
    call = inner.body[0].value
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            and call.func.attr == "append" and isinstance(call.func.value, ast.Name)
            and call.func.value.id == name and len(call.args) == 1 and not call.keywords
            and isinstance(call.args[0], ast.Dict)):
        return None
    ends = [_range(outer), _range(inner)]
    if any(end is None for end in ends) or not any(_names(end) for end in ends):
        return None
    indices = [outer.target.id, inner.target.id]
    local = {name, *indices}
    if (len(local) != 3 or local & closed or any(local & _names(end) for end in ends)):
        return None

    # A terminal metadata assignment may be followed by `result = pattern`.
    # No observer may see a compact table or miss the final loop index.
    if not later:
        return None
    last = later[-1]
    result = None
    if (len(later) > 1 and isinstance(last, ast.Assign) and len(last.targets) == 1
            and isinstance(last.targets[0], ast.Name) and last.targets[0].id == "result"
            and isinstance(last.value, ast.Name)):
        result, last = last.value.id, later[-2]
    if not (isinstance(last, ast.Assign) and len(last.targets) == 1
            and isinstance(last.targets[0], ast.Attribute) and last.targets[0].attr == "metadata"
            and isinstance(last.targets[0].value, ast.Name) and isinstance(last.value, ast.Dict)
            and (result is None or last.targets[0].value.id == result)):
        return None
    sinks = [v for v in last.value.values if isinstance(v, ast.Name) and v.id == name]
    uses = [node for stmt in later for node in ast.walk(stmt)
            if isinstance(node, ast.Name) and node.id in local]
    if len(sinks) != 1 or uses != sinks:
        return None

    body = call.args[0]
    words = [n.value for n in ast.walk(body)
             if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    if (name in _names(body) or sum(1 for _ in ast.walk(body)) > 96
            or sum(len(word.encode()) for word in words) > 512
            or any(not isinstance(k, ast.Constant) or not isinstance(k.value, str)
                   for k in body.keys)
            or not all(_entry(v, set(indices)) for v in body.values)):
        return None
    return ast.Assign(init.targets, _call("_ho_table", ends, indices, body))


def lower(tree, source, name, parameters=()):
    """Only top-level loops with the ordinary builtins have this meaning."""
    if not any((isinstance(n, ast.Assign) and _called(n.value, "sum"))
               or (isinstance(n, ast.For) and len(n.body) == 1 and isinstance(n.body[0], ast.For))
               for n in tree.body):
        return
    scope = symtable.symtable(source, name, "exec")
    bound = {s.get_name() for s in scope.get_symbols() if s.is_assigned() or s.is_imported()}
    bound.update(parameters)  # The converter injects settings into the script's globals.
    closed = set()
    todo = list(scope.get_children())
    while todo:
        child = todo.pop()
        for symbol in child.get_symbols():
            if symbol.is_global():
                closed.add(symbol.get_name())
                if symbol.is_assigned() or symbol.is_imported():
                    bound.add(symbol.get_name())
        todo.extend(child.get_children())
    if bound & {"range", "_ho_count", "_ho_table"}:
        return
    for i, stmt in enumerate(tree.body):
        if isinstance(stmt, ast.Assign) and "sum" not in bound:
            if (count := _count(stmt.value)) is not None:
                stmt.value = count
        if i and isinstance(stmt, ast.For):
            table = _table(tree.body[i - 1], stmt, tree.body[i + 1:], closed)
            if table is not None:
                tree.body[i] = table


def _upper(stop, limits, used):
    """Bound a whole count by the slider domain and the operations that built it."""
    @cache
    def interval(e):
        a, b = span(e)
        if not _scalar(a) or not _scalar(b) or a > b:
            raise Unsupported("a count outside the supported numeric range")
        return a, b

    def distance(a, b):
        return max(abs(a[1] - b[0]), abs(b[1] - a[0]))

    def span(e):
        op, args = e.op, e.args
        if op == "num":
            return args[0], args[0]
        if op == "var" and args[0] in limits:
            used[args[0]] = e
            return limits[args[0]]
        if op in ("float", "trunc", "round") and len(args) == 1:
            apply = {"float": float, "trunc": int, "round": round}[op]
            a, b = interval(args[0])
            return apply(a), apply(b)
        if op == "length" and args[0].op == "edge" and len(args[0].args) == 2:
            # A single straight segment is bounded by the sum of its axis spans.
            line = args[0].args[1]
            if line.op == "line":
                x, y, u, v = map(interval, line.args)
                return 0, distance(x, u) + distance(y, v)
        if op in ("+", "-", "*", "/", "max", "min") and len(args) == 2:
            a, b = map(interval, args)
            if op == "/" and b[0] <= 0 <= b[1]:
                raise Unsupported("a count with a divisor that can be zero")
            vals = [sym.operate(op, x, y) for x in a for y in b]
            return min(vals), max(vals)
        raise Unsupported("a count without a known upper bound")

    if stop.kind != "i":
        raise Unsupported("a count that is not a whole number")
    return max(0, interval(stop)[1])


class Table:
    def __init__(self, cells):
        self.cells = cells


class Loops:
    """Bound expansion across the entire conversion, independently of branch samples."""

    def __init__(self, parameters):
        self.limits = {p["id"]: (p["min"], p["max"]) for p in parameters
                       if p["type"] == "slider"}
        self.used = {}
        self.work = 0

    def guards(self):
        # The branch merger simplifies conditions by their truth on sampled settings.
        # A range guard is false on every such setting and must survive independently.
        for name, var in sorted(self.used.items()):
            low, high = self.limits[name]
            outside = sym.either(sym.TRACER.make("<", var, expr_of(low)),
                                 sym.TRACER.make(">", var, expr_of(high)))
            yield outside, f"{name} is outside the declared range used for a count"

    def reserve(self, amount):
        self.work += amount
        if self.work > MAX_WORK:
            raise Unsupported("too many count steps or table cells across branches")

    def bound(self, stop):
        return _upper(expr_of(stop), self.limits, self.used)

    def count(self, stop, captured, matches):
        turns = self.bound(stop)
        if turns > MAX_TURNS:
            raise Unsupported("a filtered count needs more than 200 steps")
        if not all(isinstance(v, sym.NUMBERS) for v in captured):
            raise Unsupported("a filtered count reads a nonnumeric value")
        if turns == 0:
            return 0
        self.reserve(turns)

        def step(index, total):
            yes = sym.both(sym.as_condition(expr_of(index < stop)),
                           sym.as_condition(expr_of(matches(index))))
            hit = sym.select(yes, 1, 0)
            return index + 1 >= stop, (False, 0.0, index + 1, total + hit)

        # Keep the original comparison, including its treatment of ties.
        return standin.to_int(standin.settle(step, turns, (0, 0))[-1])

    def table(self, rows, columns, captured, make):
        height, width = self.bound(rows), self.bound(columns)
        if max(height * width, height, width) > MAX_CELLS:
            raise Unsupported("a table needs more than 256 cells")
        self.reserve(height * width)
        if not all(isinstance(v, sym.NUMBERS) for v in captured):
            raise Unsupported("a table reads a nonnumeric value")
        cells = []
        for r in range(height):
            for c in range(width):
                include = sym.both(sym.as_condition(expr_of(r < rows)),
                                   sym.as_condition(expr_of(c < columns)))
                cells.append((include, make(r, c)))
        return Table(cells)
