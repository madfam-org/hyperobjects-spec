"""Rewrite a pattern script so that both sides of a small choice are read at once.

Following every branch of a script on its own doubles the work at each one. Most of them
only pick a number: ``a if wide else b``, or an ``if`` that assigns one. Those are turned
into calls that work both sides out and keep the condition. So is the halving loop that
half the garments use to fit one curve to another. Everything else is left as it is and is
followed branch by branch.
"""

from __future__ import annotations

import ast

from .bounded import lower

#: Methods that change what they are called on. An assignment that uses one is no choice.
_CHANGES = frozenset({"append", "add", "extend", "insert", "pop", "update", "declare_seam",
                      "remove", "clear", "setdefault", "sort", "reverse"})


def _call(name, *args):
    return ast.Call(ast.Name(name, ast.Load()), list(args), [])


def _thunk(body):
    return ast.Lambda(ast.arguments([], [], None, [], [], None, []), body)


def _targets(statements) -> list[str] | None:
    """The names plain assignments set, or None when a statement does anything else."""
    names: list[str] = []
    for s in statements:
        if isinstance(s, ast.Pass):
            continue
        if isinstance(s, ast.If):
            inner = _targets(s.body), _targets(s.orelse)
            if None in inner:
                return None
            names += inner[0] + inner[1]
            continue
        if isinstance(s, ast.Assign):
            targets = s.targets
        elif isinstance(s, (ast.AugAssign, ast.AnnAssign)) and s.value is not None:
            targets = [s.target]
        else:
            return None
        for target in targets:
            for t in target.elts if isinstance(target, ast.Tuple) else [target]:
                if not isinstance(t, ast.Name):
                    return None
                names.append(t.id)
        if any(isinstance(n, ast.Attribute) and n.attr in _CHANGES for n in ast.walk(s)):
            return None
    return list(dict.fromkeys(names))


def _same(a, b):
    return ast.dump(a) == ast.dump(b)


def _halving(loop: ast.For):
    """``(steps, middle, low, high, between, test, raises)`` of a bisection, or None."""
    it = loop.iter
    if not (isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id == "range"
            and len(it.args) == 1 and isinstance(it.args[0], ast.Constant)
            and not loop.orelse and len(loop.body) >= 2):
        return None
    first, *between, last = loop.body
    if not (isinstance(first, ast.Assign) and isinstance(first.targets[0], ast.Name)
            and isinstance(last, ast.If) and len(last.body) == len(last.orelse) == 1):
        return None
    if _targets(between) is None:
        return None
    middle = first.targets[0].id
    moves = []
    for s in (last.body[0], last.orelse[0]):
        if not (isinstance(s, ast.Assign) and isinstance(s.targets[0], ast.Name)
                and isinstance(s.value, ast.Name) and s.value.id == middle):
            return None
        moves.append(s.targets[0].id)
    for low, high, raises in ((*moves, True), (*moves[::-1], False)):
        for text in (f"({low} + {high}) / 2.0", f"0.5 * ({low} + {high})",
                     f"({low} + {high}) * 0.5", f"({low} + {high}) / 2"):
            if _same(ast.parse(text, mode="eval").body, first.value):
                return it.args[0].value, middle, low, high, between, last.test, raises
    return None


def _leaves(statement):
    """``(condition, assignments, what leaves the loop)`` for ``if ...: break`` or return."""
    if isinstance(statement, ast.If) and not statement.orelse \
            and isinstance(statement.body[-1], (ast.Break, ast.Return)) \
            and _targets(statement.body[:-1]) is not None \
            and getattr(statement.body[-1], "value", 1) is not None:
        return statement.test, statement.body[:-1], statement.body[-1]
    return None


def _settling(loop: ast.For) -> list[str] | None:
    """The names a loop that only refines numbers assigns, or None for any other loop."""
    it = loop.iter
    if not (isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id == "range"
            and len(it.args) == 1 and isinstance(it.args[0], ast.Constant)
            and it.args[0].value > 4 and not loop.orelse and isinstance(loop.target, ast.Name)):
        return None
    if any(isinstance(n, ast.Name) and n.id == loop.target.id
           for s in loop.body for n in ast.walk(s)):
        return None
    names: list[str] = []
    for s in loop.body:
        left = _leaves(s)
        found = _targets(left[1]) if left else _targets([s])
        if found is None:
            return None
        names += found
    return list(dict.fromkeys(names))


def _unshared(statement):
    """``x += y`` as ``x = x + y``: a list the other side also reads must not grow."""
    if isinstance(statement, ast.AugAssign) and isinstance(statement.target, ast.Name):
        name = statement.target.id
        return ast.Assign([ast.Name(name, ast.Store())],
                          ast.BinOp(ast.Name(name, ast.Load()), statement.op, statement.value))
    return statement


def _piece_inputs(tree, name):
    return {k.value for call in ast.walk(tree)
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name) and call.func.value.id == "fc"
            and call.func.attr == "Piece"
            for k in call.keywords if k.arg == name}


def _binds(node, name):
    if isinstance(node, ast.Name):
        return node.id == name and not isinstance(node.ctx, ast.Load)
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                         ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
        return node.name == name
    if isinstance(node, ast.MatchMapping):
        return node.rest == name
    if isinstance(node, ast.arg):
        return node.arg == name
    if isinstance(node, ast.alias):
        return (node.asname or node.name.split(".")[0]) in (name, "*")
    return False


def _only_drawn(tree, fn, calls):
    """Every reference must be a direct Piece argument with no rebinding."""
    for node in ast.walk(tree):
        if node is not fn and _binds(node, fn.name):
            return False
        if isinstance(node, ast.Name) and node.id == fn.name and node not in calls:
            return False
    return True


def _entire_list(value, unshadowed):
    """A shallow copy and an empty default both preserve the complete row."""
    if (unshadowed and isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
            and value.func.id == "list" and len(value.args) == 1 and not value.keywords):
        value = value.args[0]
    if (isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or)
            and len(value.values) == 2 and isinstance(value.values[1], ast.List)
            and not value.values[1].elts):
        value = value.values[0]
    return value


def _name_tuple(value):
    return (isinstance(value, ast.Tuple) and len(value.elts) > 1
            and len({v.id for v in value.elts if isinstance(v, ast.Name)}) == len(value.elts))


def _internal_append(call, name):
    """Only the receiver of a plain append of a new mark can go unread."""
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            and call.func.attr == "append" and isinstance(call.func.value, ast.Name)
            and call.func.value.id == name and len(call.args) == 1 and not call.keywords
            and isinstance(call.args[0], ast.Call)):
        return False
    maker = call.args[0].func
    return (isinstance(maker, ast.Attribute) and maker.attr == "Internal"
            and isinstance(maker.value, ast.Name) and maker.value.id == "fc")


def _copied_to_piece(owner, targets, copy, direct):
    """Only the first return value becomes a row. Its copy may gain more marks."""
    raw = targets.elts[0]
    if not (isinstance(copy, ast.Assign) and len(copy.targets) == 1
            and isinstance(copy.targets[0], ast.Name) and isinstance(copy.value, ast.Call)
            and isinstance(copy.value.func, ast.Name) and copy.value.func.id == "list"
            and len(copy.value.args) == 1 and not copy.value.keywords):
        return False
    dest, source = copy.targets[0], copy.value.args[0]
    if (not isinstance(source, ast.Name) or source.id != raw.id
            or any(t.id == dest.id for t in targets.elts)):
        return False
    nodes = list(ast.walk(owner))
    uses = [n for n in nodes if isinstance(n, ast.Name) and n.id == dest.id and n in direct]
    if len(uses) != 1 or uses[0].lineno <= copy.lineno:
        return False
    allowed = {raw, source, dest, uses[0]}
    for n in nodes:
        if (isinstance(n, ast.Expr) and copy.lineno < n.lineno < uses[0].lineno
                and _internal_append(n.value, dest.id)):
            allowed.add(n.value.func.value)
    names = {raw.id, dest.id}
    for n in nodes:
        if n in allowed:
            continue
        if n is not owner and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                                               ast.Lambda, ast.ClassDef, ast.GeneratorExp)):
            if any(isinstance(v, ast.Name) and v.id in names for v in ast.walk(n)):
                return False
        if (isinstance(n, (ast.Global, ast.Nonlocal))
                or isinstance(n, ast.Name) and n.id in names
                or any(_binds(n, k) for k in names)):
            return False
    return True


def _tuple_drawn(tree, function, result, direct):
    """Every call must unpack the same tuple and immediately copy the entire list."""
    calls = set()
    for owner in tree.body:
        if not isinstance(owner, ast.FunctionDef) or owner is function or owner.decorator_list:
            continue
        for i, s in enumerate(owner.body[:-1]):
            if (isinstance(s, ast.Assign) and len(s.targets) == 1 and _name_tuple(s.targets[0])
                    and len(s.targets[0].elts) == len(result.elts)
                    and isinstance(s.value, ast.Call) and isinstance(s.value.func, ast.Name)
                    and s.value.func.id == function.name
                    and _copied_to_piece(owner, s.targets[0], owner.body[i + 1], direct)):
                calls.add(s.value.func)
    return bool(calls) and _only_drawn(tree, function, calls)


def _sinks(tree: ast.Module, parameters=()):
    """Lists consumed as-is by a Piece, directly or through a single helper."""
    direct = _piece_inputs(tree, "internals")
    nodes = list(ast.walk(tree))
    unshadowed = not any(_binds(node, "list") for node in nodes)
    direct = {_entire_list(v, unshadowed) for v in direct}
    safe = direct.copy()
    # A piece returned by PatternSet.add may receive its row directly.
    # Allow only one attribute access, so no other read can observe the
    # compressed list, even through an alias to the piece or its pattern.
    accesses = [n for n in nodes if isinstance(n, ast.Attribute) and n.attr == "internals"]
    indirect = any(isinstance(n, ast.Name) and n.id == "getattr" for n in nodes)
    if len(accesses) == 1 and not indirect:
        safe.add(accesses[0])
    imports = {a for n in nodes if isinstance(n, ast.Import) for a in n.names
               if a.name == "fc" and a.asname in (None, "fc")}
    tuple_safe = (unshadowed and not accesses and not indirect
                  and {"list", "range", "_ho_row", "fc"}.isdisjoint(parameters)
                  and not any(_binds(n, "range") or _binds(n, "_ho_row")
                              or (_binds(n, "fc") and n not in imports) for n in nodes))
    terminal = {call.func for call in direct if isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name) and not call.args and not call.keywords}
    for function in tree.body:
        if not isinstance(function, ast.FunctionDef) or function.decorator_list:
            continue
        for i, arg in enumerate([*function.args.posonlyargs, *function.args.args]):
            uses = {n for n in ast.walk(function) if isinstance(n, ast.Name) and n.id == arg.arg}
            if uses and uses <= direct:
                for call in ast.walk(tree):
                    if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                            and call.func.id == function.name and i < len(call.args)
                            and not any(isinstance(a, ast.Starred) for a in call.args)):
                        safe.add(call.args[i])
        if any(isinstance(n, (ast.Global, ast.Nonlocal)) for n in ast.walk(function)):
            continue
        returns = [n for n in ast.walk(function) if isinstance(n, ast.Return)]
        if len(returns) != 1 or returns[0] is not function.body[-1]:
            continue
        result = returns[0].value
        if (tuple_safe and function.name not in parameters and _name_tuple(result)
                and _tuple_drawn(tree, function, result, direct)):
            safe.add(result.elts[0])
        # A local list returned only to Piece(internals=helper()) has no
        # other consumer. Leave factories with another observer sequential.
        args = function.args
        if (args.args or args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg
                or not any(n.id == function.name for n in terminal)):
            continue
        if isinstance(result, ast.Name) and _only_drawn(tree, function, terminal):
            safe.add(result)
    return safe


def _added_piece(earlier, target):
    """An immediate assignment to the result of adding a piece to a new pattern."""
    if not earlier or not isinstance(target.value, ast.Name):
        return False
    last = earlier[-1]
    if not (isinstance(last, ast.Assign) and len(last.targets) == 1
            and isinstance(last.targets[0], ast.Name) and last.targets[0].id == target.value.id
            and isinstance(last.value, ast.Call) and isinstance(last.value.func, ast.Attribute)
            and last.value.func.attr == "add" and isinstance(last.value.func.value, ast.Name)):
        return False
    name = last.value.func.value.id
    stores = [n for s in earlier for n in ast.walk(s) if _binds(n, name)]
    return any(isinstance(s, ast.Assign) and len(s.targets) == 1 and s.targets == stores
               and isinstance(s.value, ast.Call) and isinstance(s.value.func, ast.Attribute)
               and isinstance(s.value.func.value, ast.Name) and s.value.func.value.id == "fc"
               and s.value.func.attr == "PatternSet" for s in earlier)


def _notch_loops(tree):
    """A helper may return a row of match notches when its callers only draw them.

    Keep the exact comparison in the source, including strict inequality and
    rounding. Only a unit increment of a single counter is supported.
    """
    sinks = _piece_inputs(tree, "notches")
    calls = sinks | {v.value for s in sinks if isinstance(s, (ast.List, ast.Tuple))
                     for v in s.elts if isinstance(v, ast.Starred)}
    helpers = {c.func for c in calls if isinstance(c, ast.Call)}
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or fn.decorator_list or len(fn.body) < 4:
            continue
        init, start, loop, end = fn.body[-4:]
        if not (isinstance(loop, ast.While) and not loop.orelse and len(loop.body) == 2
                and isinstance(end, ast.Return) and isinstance(end.value, ast.Name)
                and isinstance(start, ast.Assign) and len(start.targets) == 1
                and isinstance(start.targets[0], ast.Name) and isinstance(start.value, ast.Constant)
                and type(start.value.value) is int and isinstance(init, ast.Assign)
                and len(init.targets) == 1 and isinstance(init.targets[0], ast.Name)
                and init.targets[0].id == end.value.id and isinstance(init.value, ast.List)):
            continue
        append, step = loop.body
        index = start.targets[0].id
        if not (isinstance(step, ast.AugAssign) and isinstance(step.target, ast.Name)
                and step.target.id == index and isinstance(step.op, ast.Add)
                and isinstance(step.value, ast.Constant) and step.value.value == 1
                and isinstance(append, ast.Expr) and isinstance(append.value, ast.Call)):
            continue
        call = append.value
        if not (isinstance(call.func, ast.Attribute) and call.func.attr == "append"
                and isinstance(call.func.value, ast.Name) and call.func.value.id == end.value.id
                and not call.keywords and len(call.args) == 1):
            continue
        mark = call.args[0]
        if not (isinstance(mark, ast.Call) and isinstance(mark.func, ast.Attribute)
                and isinstance(mark.func.value, ast.Name) and mark.func.value.id == "fc"
                and mark.func.attr == "Notch"):
            continue
        if any((isinstance(n, ast.Call) and n is not mark)
               or (isinstance(n, ast.Name) and n.id == end.value.id)
               or isinstance(n, ast.NamedExpr)
               for expr in (loop.test, mark) for n in ast.walk(expr)):
            continue
        uses = {n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == fn.name}
        if uses and uses <= helpers:
            loop._notches = call, index, mark


def _local_list(earlier, target, comprehension):
    """Only collapse a list we know is local and that no alias can observe."""
    # A comprehension constructs a new list. An append loop needs an earlier
    # ordinary list literal. In either case an older closure can read the name.
    owned = comprehension
    for statement in earlier:
        declaration = None
        if (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                and isinstance(statement.value, ast.List)):
            declaration = statement.targets[0]
        appends = {n.func.value for n in ast.walk(statement)
                   if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                   and n.func.attr == "append"}
        for node in ast.walk(statement):
            if isinstance(node, ast.Name) and node.id == target:
                if node is declaration:
                    owned = True
                elif node not in appends:
                    return False
    return owned


def _edge_read(line, piece):
    """The two calls in p, tangent = piece.edge("name").point_at_fraction(t)."""
    pair, call = line.targets[0], line.value
    if not (isinstance(pair, ast.Tuple) and len(pair.elts) == 2
            and all(isinstance(n, ast.Name) for n in pair.elts)
            and isinstance(call, ast.Call) and len(call.args) == 1 and not call.keywords
            and isinstance(call.func, ast.Attribute) and call.func.attr == "point_at_fraction"):
        return None
    edge = call.func.value
    if (isinstance(edge, ast.Call) and not edge.keywords and len(edge.args) == 1
            and isinstance(edge.args[0], ast.Constant) and isinstance(edge.args[0].value, str)
            and isinstance(edge.func, ast.Attribute) and edge.func.attr == "edge"
            and isinstance(edge.func.value, ast.Name) and edge.func.value.id == piece):
        return {edge, call}
    return None


def _row(loop: ast.For, after: list[ast.stmt], sinks, earlier, *, comprehension=False,
         piece=None):
    """Recognise one independent drawing operation per index.

    Keep Python's ordinary loop for carried state, an escaping index, or a
    collection that the script reads back before handing it to the piece.
    """
    it = loop.iter
    if not (isinstance(it, ast.Call) and isinstance(it.func, ast.Name)
            and it.func.id == "range" and not it.keywords and len(it.args) in (1, 2)
            and isinstance(loop.target, ast.Name) and not loop.orelse):
        return None
    *before, last = loop.body
    keep = ast.Constant(1)
    if isinstance(last, ast.If) and not last.orelse and len(last.body) == 1:
        keep, last = last.test, last.body[0]
    if not isinstance(last, ast.Expr) or not isinstance(last.value, ast.Call):
        return None
    call = last.value
    if not (isinstance(call.func, ast.Attribute) and call.func.attr == "append"
            and len(call.args) == 1 and not call.keywords):
        return None
    receiver = call.func.value
    if isinstance(receiver, ast.Name) and _local_list(earlier, receiver.id, comprehension):
        target = receiver.id
    elif (isinstance(receiver, ast.Attribute) and receiver.attr == "internals"
          and receiver in sinks and _added_piece(earlier, receiver)):
        target = receiver.value.id
    else:
        return None
    mark = call.args[0]
    if not (isinstance(mark, ast.Call) and isinstance(mark.func, ast.Attribute)
            and isinstance(mark.func.value, ast.Name) and mark.func.value.id == "fc"
            and mark.func.attr == "Internal"):
        return None
    local = {loop.target.id}
    reads, targets = set(), {}
    for line in before:
        if not (isinstance(line, ast.Assign) and len(line.targets) == 1):
            return None
        if isinstance(line.targets[0], ast.Name):
            targets[line] = [line.targets[0].id]
        elif piece and (calls := _edge_read(line, piece)):
            reads.update(calls)
            targets[line] = [n.id for n in line.targets[0].elts]
        else:
            return None
        for name in targets[line]:
            if name in local or name in (target, piece):
                return None
            local.add(name)
    if piece and not reads:
        return None
    assigned = {loop.target.id}
    for expr in [*before, keep, mark]:
        for n in ast.walk(expr):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                if n.id == target or n.id in local - assigned:
                    return None
            if isinstance(n, ast.Call) and n not in reads and not (
                isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                and (n.func.value.id == "math"
                     or n.func.value.id == "fc" and n.func.attr in {"Internal", "P"})
            ):
                return None
        if isinstance(expr, ast.Assign):
            assigned.update(targets[expr])
    later = [n for s in after for n in ast.walk(s)]
    safe = sinks | {n.value for n in later if isinstance(n, ast.Attribute) and n.attr == "append"}
    for n in later:
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            if (not comprehension and n.id in local) or (n.id == target and n not in safe):
                return None
    return call, before, ast.Tuple([mark, keep], ast.Load()), [ast.Constant(0), *it.args][-2:]


def _comprehension(statement, after, sinks, earlier):
    """Try the same row check for an assignment with one range comprehension."""
    if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1
            and isinstance(statement.targets[0], ast.Name)
            and isinstance(statement.value, ast.ListComp) and len(statement.value.generators) == 1):
        return None
    seq = statement.value
    gen = seq.generators[0]
    name = statement.targets[0].id
    if gen.is_async or len(gen.ifs) > 1 or any(
        isinstance(n, ast.Name) and n.id == name for n in ast.walk(seq)
    ):
        return None
    append = ast.Attribute(ast.Name(name, ast.Load()), "append", ast.Load())
    body = [ast.Expr(ast.Call(append, [seq.elt], []))]
    if gen.ifs:
        body = [ast.If(gen.ifs[0], body, [])]
    loop = ast.For(gen.target, gen.iter, body, [])
    row = _row(loop, after, sinks, earlier, comprehension=True)
    if row is None:
        return None
    loop._row = row
    statement.value = ast.List([], ast.Load())
    return loop


class _Rewrite(ast.NodeTransformer):
    def __init__(self):
        self.count = 0

    def fresh(self, stem):
        self.count += 1
        return f"_ho_{stem}{self.count}"

    def all(self, statements):
        out = []
        for s in statements:
            made = self.visit(s)
            out += made if isinstance(made, list) else [made]
        return out

    def visit_JoinedStr(self, node):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append(value)
            else:
                spec = value.format_spec
                spec = ast.Constant("") if spec is None else self.visit(spec)
                parts.append(ast.Tuple([self.visit(value.value), ast.Constant(value.conversion),
                                        spec], ast.Load()))
        return _call("_ho_text", *parts)

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant) \
                and isinstance(node.left.value, str):
            return _call("_ho_percent", node.left, node.right)
        return node

    def visit_IfExp(self, node):
        self.generic_visit(node)
        return _call("_ho_ifexp", node.test, _thunk(node.body), _thunk(node.orelse))

    def visit_BoolOp(self, node):
        self.generic_visit(node)
        name = "_ho_and" if isinstance(node.op, ast.And) else "_ho_or"
        return _call(name, *(_thunk(v) for v in node.values))

    def visit_UnaryOp(self, node):
        self.generic_visit(node)
        return _call("_ho_not", node.operand) if isinstance(node.op, ast.Not) else node

    def visit_Compare(self, node):
        self.generic_visit(node)
        if len(node.ops) == 1:
            return node
        sides = [node.left, *node.comparators]
        return _call("_ho_and", *(
            _thunk(ast.Compare(sides[i], [op], [sides[i + 1]])) for i, op in enumerate(node.ops)))

    def visit_Assign(self, node):
        self.generic_visit(node)
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            node.value = _call("_ho_named", ast.Constant(node.targets[0].id), node.value)
        return node

    def visit_While(self, node):
        if not hasattr(node, "_notches"):
            return self.generic_visit(node)
        call, index, mark = node._notches
        args = ast.arguments([], [ast.arg(index)], None, [], [], None, [])
        call.args = [_call("_ho_notches", ast.Name(index, ast.Load()),
                           ast.Lambda(args, ast.Tuple([node.test, mark], ast.Load())))]
        return self.visit(ast.Expr(call))

    def visit_For(self, node):
        if hasattr(node, "_row"):
            call, initial, mark, bounds = node._row
            name = self.fresh("mark")
            maker = ast.FunctionDef(
                name, ast.arguments([], [ast.arg(node.target.id)], None, [], [], None, []),
                [*initial, ast.Return(mark)], [], None)
            call.args = [_call("_ho_row", *bounds, ast.Name(name, ast.Load()))]
            return self.all([maker, ast.Expr(call)])
        found = _halving(node)
        if found is None:
            names = _settling(node)
            return self.generic_visit(node) if names is None else self.settle(node, names)
        steps, middle, low, high, between, test, raises = found
        name = self.fresh("test")
        body = ast.unparse(ast.Module(between, []))
        source = (f"def {name}({middle}):\n"
                  + "".join(f"    {line}\n" for line in body.splitlines())
                  + f"    return {ast.unparse(test)}\n"
                  f"{low}, {high}, {middle} = _ho_halve({name}, {low}, {high}, {steps}, {raises})\n"
                  + body)
        return self.all(ast.parse(source).body)

    def settle(self, node, names):
        """One turn of the loop as a function of what it refines."""
        step, stop, leave, value, turn = (self.fresh(n) for n in (
            "step", "stop", "leave", "value", "turn"))
        lines, stops, returns = [f"{stop} = False", f"{leave} = False", f"{value} = 0.0"], 0, 0

        def under(condition, statements):
            return [f"if {condition}:", *(
                f"    {line}" for s in statements for line in ast.unparse(s).splitlines())]
        for s in node.body:
            left = _leaves(s)
            if not left:
                lines += under(f"not {stop}", [s]) if stops else ast.unparse(s).splitlines()
                continue
            test, before, end = left
            lines.append(f"{turn} = not {stop} and ({ast.unparse(test)})" if stops
                         else f"{turn} = {ast.unparse(test)}")
            if before:
                lines += under(turn, before)
            if isinstance(end, ast.Return):
                returns += 1
                lines += [f"{value} = ({ast.unparse(end.value)}) if {turn} else {value}",
                          f"{leave} = {leave} or {turn}"]
            lines.append(f"{stop} = {stop} or {turn}")
            stops += 1
        states = ", ".join(names)
        source = "\n".join([
            f"def {step}({states}):", *(f"    {line}" for line in lines),
            f"    return {stop}, ({leave}, {value}, {states})",
            f"{leave}, {value}, {states} = _ho_settle({step}, {node.iter.args[0].value}, ["
            + ", ".join(f"_ho_held(lambda: {n})" for n in names) + "])",
            *([f"if {leave}:", f"    return {value}"] if returns else []), ""])
        return self.all(ast.parse(source).body)

    def visit_If(self, node):
        yes, no = _targets(node.body), _targets(node.orelse)
        plain = yes is not None and no is not None and (yes or no)
        read = {n.id for part in (node.body, node.orelse) for s in part for n in ast.walk(s)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)} if plain else set()
        augmented = {s.target.id for part in (node.body, node.orelse) for s in part
                     if isinstance(s, ast.AugAssign) and isinstance(s.target, ast.Name)}
        self.generic_visit(node)
        if len(node.body) == 1 and isinstance(node.body[0], ast.Raise):
            node.test = _call("_ho_guard", node.test, ast.Constant(self.fresh("guard")))
        if not plain:
            return node
        names = list(dict.fromkeys(yes + no))
        need = [n for n in names if (n in yes) != (n in no) or n in read or n in augmented]
        test, merged = self.fresh("if"), self.fresh("both")
        functions = []
        for body in (node.body, node.orelse):
            functions.append(ast.FunctionDef(
                self.fresh("side"),
                ast.arguments([], [ast.arg(n) for n in need], None, [], [], None, []),
                [*(_unshared(s) for s in body), ast.Return(ast.Tuple(
                    [ast.Name(n, ast.Load()) for n in names], ast.Load()))], [], None))
        load = ast.Name(test, ast.Load())
        call = _call("_ho_both", load, *(ast.Name(f.name, ast.Load()) for f in functions),
                     _thunk(ast.Tuple([ast.Name(n, ast.Load()) for n in need], ast.Load())))
        store = ast.Tuple([ast.Name(n, ast.Store()) for n in names], ast.Store())
        return [
            ast.Assign([ast.Name(test, ast.Store())], node.test),
            *functions,
            ast.Assign([ast.Name(merged, ast.Store())], call),
            ast.If(ast.Compare(ast.Name(merged, ast.Load()), [ast.IsNot()], [ast.Constant(None)]),
                   [ast.Assign([store], ast.Name(merged, ast.Load()))],
                   [ast.If(load, node.body, node.orelse)]),
        ]


def _mark_rows(statements, sinks, tail=(), prefix=()):
    body = []
    for i, statement in enumerate(statements):
        body.append(statement)
        after = [*statements[i + 1:], *tail]
        earlier = [*prefix, *statements[:i]]
        if isinstance(statement, ast.For):
            row = _row(statement, after, sinks, earlier)
            if row is not None:
                statement._row = row
        elif isinstance(statement, ast.If):
            earlier.append(statement.test)
            statement.body = _mark_rows(statement.body, sinks, after, earlier)
            statement.orelse = _mark_rows(statement.orelse, sinks, after, earlier)
        elif (extra := _comprehension(statement, after, sinks, earlier)) is not None:
            body.append(extra)
    return body


def _ordinary_calls(nodes, parameters, names):
    imports = {a for n in nodes if isinstance(n, ast.Import) for a in n.names
               if a.name == "fc" and a.asname in (None, "fc")}
    return (names.isdisjoint(parameters)
            and not any(_binds(n, name) for n in nodes if n not in imports for name in names))


def _measured_rows(tree, parameters):
    """An already drawn piece may receive marks measured along its own edges."""
    nodes = list(ast.walk(tree))
    accesses = [n for n in nodes if isinstance(n, ast.Attribute) and n.attr == "internals"]
    if (not accesses or any(not isinstance(n.ctx, ast.Store) for n in accesses)
            or any(isinstance(n, ast.AugAssign) and n.target in accesses
                   or isinstance(n, ast.Attribute) and n.attr.startswith("__")
                   or isinstance(n, ast.Name) and n.id == "getattr" for n in nodes)
            or not _ordinary_calls(nodes, parameters, {"fc", "range", "_ho_row"})):
        return
    for fn in tree.body:
        if not (isinstance(fn, ast.FunctionDef) and not fn.decorator_list and len(fn.body) >= 4):
            continue
        write, result = fn.body[-2:]
        if not (isinstance(write, ast.Assign) and len(write.targets) == 1
                and write.targets[0] in accesses and isinstance(write.value, ast.Name)
                and isinstance(result, ast.Return) and isinstance(result.value, ast.Name)
                and _same(write.targets[0].value, result.value)):
            continue
        piece = result.value.id
        if any(isinstance(n, (ast.Global, ast.Nonlocal, ast.Lambda, ast.GeneratorExp))
               or isinstance(n, ast.FunctionDef) and n is not fn for n in ast.walk(fn)):
            continue
        stores = [n for n in ast.walk(fn) if _binds(n, piece)]
        if len(stores) != 1:
            continue
        for i, stmt in enumerate(fn.body[:-2]):
            if not (isinstance(stmt, ast.For) and any(
                    isinstance(s, ast.Assign) and s.targets == stores
                    and isinstance(s.value, ast.Call) and isinstance(s.value.func, ast.Attribute)
                    and s.value.func.attr == "Piece" and isinstance(s.value.func.value, ast.Name)
                    and s.value.func.value.id == "fc" for s in fn.body[:i])):
                continue
            row = _row(stmt, fn.body[i + 1:], {write.value}, fn.body[:i], piece=piece)
            if row and row[0].func.value.id == write.value.id:
                stmt._row = row


class _PointRuns(ast.NodeTransformer):
    """Recognise only a complete, ordered walk over adjacent points."""

    def visit_Call(self, node):
        self.generic_visit(node)
        if node.keywords:
            return node
        length = (isinstance(node.func, ast.Name) and node.func.id == "sum"
                  and len(node.args) == 1 and isinstance(node.args[0], ast.GeneratorExp))
        edge = (isinstance(node.func, ast.Attribute) and node.func.attr == "Edge"
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "fc"
                and len(node.args) == 2 and isinstance(node.args[0], (ast.Name, ast.Constant))
                and isinstance(node.args[1], ast.ListComp))
        if not (length or edge):
            return node
        walk = node.args[-1]
        index = walk.generators[0].target
        if not isinstance(walk.elt, ast.Call):
            return node
        if length and isinstance(walk.elt.func, ast.Attribute):
            first = walk.elt.func.value
        elif edge and walk.elt.args:
            first = walk.elt.args[0]
        else:
            return node
        if not (isinstance(index, ast.Name) and isinstance(first, ast.Subscript)
                and isinstance(first.value, ast.Name) and first.value.id != index.id):
            return node
        p, i = first.value.id, index.id
        over = f"for {i} in range(len({p}) - 1)"
        expected = (f"({p}[{i}].distance({p}[{i} + 1]) {over})" if length
                    else f"[fc.Line({p}[{i}], {p}[{i} + 1]) {over}]")
        if not _same(walk, ast.parse(expected, mode="eval").body):
            return node
        run = (_call("_ho_distance", first.value) if length
               else _call("_ho_run", node.args[0], first.value))
        # Ordinary lists must keep their original behaviour. This choice runs
        # after _Rewrite so only the applicable arm is evaluated.
        return ast.IfExp(_call("_ho_flat", first.value), run, node)


def _point_runs(tree, parameters):
    nodes = list(ast.walk(tree))
    if not any(isinstance(n, ast.Attribute) and n.attr == "flatten" for n in nodes):
        return
    names = {"fc", "sum", "len", "range", "_ho_flat", "_ho_run", "_ho_distance"}
    if _ordinary_calls(nodes, parameters, names):
        _PointRuns().visit(tree)


def rewrite(source: str, name: str, parameters=()):
    """The compiled script, ready for the stand-in's names."""
    tree = ast.parse(source)
    _notch_loops(tree)
    parameters = frozenset(parameters)
    sinks = _sinks(tree, parameters)
    for owner in ast.walk(tree):
        if isinstance(owner, (ast.FunctionDef, ast.Module)):
            owner.body = _mark_rows(owner.body, sinks)
    _measured_rows(tree, parameters)
    lower(tree, source, name, parameters)
    tree = _Rewrite().visit(tree)
    _point_runs(tree, parameters)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and not hasattr(node, "type_params"):
            node.type_params = []
    ast.fix_missing_locations(tree)
    return compile(tree, name, "exec")
