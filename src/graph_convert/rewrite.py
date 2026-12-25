"""The script, rewritten so that what it does can be followed.

Three changes, none of which alters what a branch computes:

* ``x = …`` tells the tracer the value is called ``x``, which is where node names come from;
* an ``if`` on a setting runs both sides and joins what they leave behind, so ten optional
  features cost ten joins and not a thousand runs. A side that cannot be joined (it leaves
  lists of different lengths, say) falls back to one run for each side;
* ``and``, ``or``, ``not`` and ``a if c else b`` become formulas instead of branches.
"""

from __future__ import annotations

import ast

_CHANGES = frozenset({"append", "extend", "insert", "pop", "remove", "sort", "reverse", "clear"})


def _call(name, *args):
    return ast.Call(ast.Name(name, ast.Load()), list(args), [])


def _lambda(body):
    return ast.Lambda(ast.arguments([], [], None, [], [], None, []), body)


def _ends(body):
    return bool(body) and isinstance(body[-1], (ast.Return, ast.Raise, ast.Continue))


def _changed(statements) -> set[str]:
    """Every local name the statements bind, or whose list they change in place."""
    names = set()
    for statement in statements:
        for node in ast.walk(statement):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                names.add(node.id)
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store) \
                    and isinstance(node.value, ast.Name):
                names.add(node.value.id)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr in _CHANGES and isinstance(node.func.value, ast.Name):
                names.add(node.func.value.id)
    return {n for n in names if not n.startswith("__")}


def _escapes(statements) -> bool:
    """Whether control can leave the statements other than by reaching their end."""
    stack = list(statements)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Return, ast.Raise, ast.Break, ast.Continue, ast.Yield,
                             ast.FunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom,
                             ast.Global, ast.Nonlocal, ast.Try)):
            return True
        stack.extend(ast.iter_child_nodes(node))
    return False


class Rewriter(ast.NodeTransformer):
    def __init__(self):
        self.function, self.count = None, 0

    # ── names ─────────────────────────────────────────────────────────────────
    def visit_Assign(self, node):  # noqa: N802 - ast's own names, here and below
        self.generic_visit(node)
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            node.value = _call("__named__", ast.Constant(node.targets[0].id), node.value)
        return node

    def visit_Return(self, node):  # noqa: N802
        self.generic_visit(node)
        if node.value is not None and self.function:
            node.value = _call("__named__", ast.Constant(self.function), node.value)
        return node

    def visit_Try(self, node):  # noqa: N802
        self.generic_visit(node)
        mark = [ast.Expr(_call("__try__", ast.Constant(s))) for s in (1, -1)]
        node.body = [mark[0], ast.Try(node.body, [], [], [mark[1]])]
        return node

    # ── conditions as formulas ────────────────────────────────────────────────
    def visit_BoolOp(self, node):  # noqa: N802
        self.generic_visit(node)
        name = "__both__" if isinstance(node.op, ast.And) else "__either__"
        return _call(name, *(_lambda(v) for v in node.values))

    def visit_UnaryOp(self, node):  # noqa: N802
        self.generic_visit(node)
        return _call("__not__", node.operand) if isinstance(node.op, ast.Not) else node

    def visit_IfExp(self, node):  # noqa: N802
        self.generic_visit(node)
        self.count += 1
        return _call("__pick__", ast.Constant(self.count), node.test, _lambda(node.body),
                     _lambda(node.orelse))

    def visit_Compare(self, node):  # noqa: N802
        self.generic_visit(node)
        if len(node.ops) == 1:
            if isinstance(node.ops[0], (ast.In, ast.NotIn)):
                found = _call("__in__", node.left, node.comparators[0])
                return _call("__not__", found) if isinstance(node.ops[0], ast.NotIn) else found
            return node
        sides = [node.left, *node.comparators]
        return _call("__both__", *(_lambda(ast.Compare(a, [op], [b])) for a, op, b in
                                   zip(sides, node.ops, sides[1:], strict=False)))

    # ── branches ──────────────────────────────────────────────────────────────
    def visit_FunctionDef(self, node):  # noqa: N802
        outer, self.function = self.function, node.name
        node.body = _tidy(node.body, loop=False)
        self.generic_visit(node)
        self.function = outer
        return node

    def visit_For(self, node):  # noqa: N802
        node.body = _tidy(node.body, loop=True)
        self.generic_visit(node)
        return node

    def visit_If(self, node):  # noqa: N802
        self.generic_visit(node)
        yes, no = node.body, node.orelse
        returns = bool(yes) and bool(no) and all(isinstance(b[-1], ast.Return) for b in (yes, no))
        if returns:
            yes, no = yes[:-1], no[:-1]
        if _escapes(yes) or _escapes(no):
            return node
        self.count += 1
        fork, names = f"__fork{self.count}", sorted(_changed([*yes, *no]))
        out = [ast.Assign([ast.Name(fork, ast.Store())],
                          _call("__fork__", ast.Constant(self.count), node.test))]

        def method(name, *args):
            return ast.Call(ast.Attribute(ast.Name(fork, ast.Load()), name, ast.Load()),
                            list(args), [])

        def keep(slot):
            """Each name's value now, or that it has none yet."""
            return [ast.Try([ast.Expr(method("keep", ast.Constant(slot), ast.Constant(n),
                                             ast.Name(n, ast.Load())))],
                            [ast.ExceptHandler(ast.Name("NameError", ast.Load()), None,
                                               [ast.Pass()])], [], []) for n in names]

        def give(slot):
            return [ast.If(method("has", ast.Constant(slot), ast.Constant(n)),
                           [ast.Assign([ast.Name(n, ast.Store())],
                                       method("get", ast.Constant(slot), ast.Constant(n)))], [])
                    for n in names]

        def side(which, statements, last):
            result = [ast.Expr(method("keep", ast.Constant(which), ast.Constant("return"),
                                      last.value or ast.Constant(None)))] if returns else []
            return [ast.Expr(method("enter", ast.Constant(which))), *_copy(statements), *result,
                    *keep(which), ast.Expr(method("leave"))]

        both = [*keep("before"), *side("yes", yes, node.body[-1] if returns else None),
                *give("before"), *side("no", no, node.orelse[-1] if returns else None),
                *([] if returns else give("joined"))]
        if returns:
            both.append(ast.Return(method("get", ast.Constant("joined"), ast.Constant("return"))))
        split = ast.If(ast.Attribute(ast.Name(fork, ast.Load()), "both", ast.Load()), both, [
            ast.If(ast.Attribute(ast.Name(fork, ast.Load()), "truth", ast.Load()),
                   node.body, node.orelse)])
        return [*out, split]


def _copy(statements):
    import copy

    return copy.deepcopy(statements)


def _tidy(body, loop):
    """Put what follows ``if c: return x`` in its ``else``, so both sides end alike."""
    out = list(body)
    for at, statement in enumerate(out):
        if isinstance(statement, ast.If):
            leaves = _ends(statement.body) and not isinstance(statement.body[-1], ast.Raise)
            if leaves and not statement.orelse and at + 1 < len(out):
                skip = isinstance(statement.body[-1], ast.Continue)
                if skip != loop:
                    continue
                statement.orelse = _tidy(out[at + 1:], loop)
                if skip:
                    statement.body[-1] = ast.Pass()
                statement.body = _tidy(statement.body, loop)
                return out[:at + 1]
            statement.body = _tidy(statement.body, loop)
            statement.orelse = _tidy(statement.orelse, loop)
    return out


def rewrite(source: str, name: str):
    tree = Rewriter().visit(ast.parse(source))
    return compile(ast.fix_missing_locations(tree), name, "exec")
