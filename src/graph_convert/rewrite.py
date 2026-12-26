"""The script, rewritten so that what it does can be followed.

Four changes, none of which alters what a branch computes:

* ``x = …`` tells the tracer the value is called ``x``, which is where node names come from;
* an ``if`` on a setting runs both sides and joins what they leave behind, so ten optional
  features cost ten joins and not a thousand runs. A side that cannot be joined (it leaves
  lists of different lengths, say) falls back to one run for each side;
* ``and``, ``or``, ``not`` and ``a if c else b`` become formulas instead of branches;
* a ``for`` or a list comprehension asks ``loops.py`` for its passes, which are as few as one.
"""

from __future__ import annotations

import ast
import hashlib

_CHANGES = frozenset({"append", "extend", "insert", "pop", "remove", "sort", "reverse", "clear"})


def _call(name, *args):
    return ast.Call(ast.Name(name, ast.Load()), list(args), [])


def _lambda(body):
    return ast.Lambda(ast.arguments([], [], None, [], [], None, []), body)


def _ends(body):
    return bool(body) and isinstance(body[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break))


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


def _escapes(statements, raising=True) -> bool:
    """Whether control can leave the statements other than by reaching their end."""
    stack = [(node, False) for node in statements]
    leaves = (ast.Return, ast.Yield, ast.ClassDef, ast.Import, ast.ImportFrom, ast.Global,
              ast.Nonlocal, *((ast.Raise,) if raising else ()))
    while stack:
        node, inner = stack.pop()
        if isinstance(node, leaves) or (isinstance(node, (ast.Break, ast.Continue)) and not inner):
            return True
        if isinstance(node, (ast.FunctionDef, ast.Lambda)):
            continue
        inner = inner or isinstance(node, (ast.For, ast.While))
        stack.extend((child, inner) for child in ast.iter_child_nodes(node))
    return False


def _reads(node) -> set[str]:
    """Names an expression reads. Growing a list, ``x.append(…)``, does not read it."""
    if node is None:
        return set()
    own, names, grown = set(), set(), set()
    for part in ast.walk(node):
        if isinstance(part, ast.comprehension):
            own |= {n.id for n in ast.walk(part.target) if isinstance(n, ast.Name)}
        elif isinstance(part, ast.arg):
            own.add(part.arg)
        elif isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute) \
                and part.func.attr in ("append", "extend") \
                and isinstance(part.func.value, ast.Name):
            grown.add(id(part.func.value))
    for part in ast.walk(node):
        if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Load) \
                and id(part) not in grown:
            names.add(part.id)
    return names - own


def _exposed(statements, bound: frozenset) -> tuple[set[str], frozenset | None]:
    """(names read before the statements set them, names set by the end of them).

    The second is None when the end is never reached.
    """
    seen: set[str] = set()

    def read(*nodes):
        for node in nodes:
            seen.update(_reads(node) - bound)

    def inside(body, known):
        found, after = _exposed(body, known)
        seen.update(found)
        return after

    for node in statements:
        if isinstance(node, ast.If):
            read(node.test)
            ends = [inside(side, bound) for side in (node.body, node.orelse)]
            ends = [end for end in ends if end is not None]
            if not ends:
                return seen, None
            bound = frozenset.intersection(*ends)
        elif isinstance(node, (ast.For, ast.While)):
            read(getattr(node, "iter", None), getattr(node, "test", None))
            target = _changed([ast.Assign([node.target], ast.Constant(None))]) \
                if isinstance(node, ast.For) else set()
            inside(node.body, bound | target)
            inside(node.orelse, bound)
        elif isinstance(node, ast.Try):
            after = inside(node.body, bound)
            for handler in node.handlers:
                inside(handler.body, bound)
            inside(node.orelse, after or bound)
            inside(node.finalbody, bound)
            if not node.handlers and after:
                bound = after
        elif isinstance(node, ast.With):
            read(*(item.context_expr for item in node.items))
            bound = inside(node.body, bound) or bound
        elif isinstance(node, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
            read(*ast.iter_child_nodes(node))
            return seen, None
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Add) \
                and isinstance(node.target, ast.Name) and isinstance(node.value, ast.List):
            # Extending with a literal list is like .extend(...). A later
            # read of the list still sees values from earlier iterations.
            read(node.value)
        elif isinstance(node, ast.FunctionDef):
            own = {a.arg for a in ast.walk(node) if isinstance(a, ast.arg)}
            inside(node.body, bound | own)
            bound |= {node.name}
        else:
            read(node)
            if isinstance(node, ast.AugAssign):
                read(ast.Name(node.target.id, ast.Load())
                     if isinstance(node.target, ast.Name) else node.target)
            bound |= {n.id for n in ast.walk(node)
                      if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    return seen, bound


def _running(target, statements) -> list[str]:
    """Names one pass hands on to the next: set in a pass, and read before that."""
    own = frozenset(_changed([ast.Assign([target], ast.Constant(None))]))
    return sorted(_exposed(statements, own)[0] & _changed(statements))


def _method(owner, name, *args):
    return ast.Call(ast.Attribute(ast.Name(owner, ast.Load()), name, ast.Load()), list(args), [])


def _keep(owner, slot, names):
    """Each name's value now, or that it has none yet."""
    return [ast.Try([ast.Expr(_method(owner, "keep", slot, ast.Constant(n),
                                      ast.Name(n, ast.Load())))],
                    [ast.ExceptHandler(ast.Name("NameError", ast.Load()), None, [ast.Pass()])],
                    [], []) for n in names]


def _give(owner, slot, names):
    return [ast.If(_method(owner, "has", ast.Constant(slot), ast.Constant(n)),
                   [ast.Assign([ast.Name(n, ast.Store())],
                               _method(owner, "get", ast.Constant(slot), ast.Constant(n)))], [])
            for n in names]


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

    # ── tables ────────────────────────────────────────────────────────────────
    def visit_Subscript(self, node):  # noqa: N802
        self.generic_visit(node)
        if not isinstance(node.ctx, ast.Load) or isinstance(node.slice, ast.Tuple):
            return node
        at = node.slice
        if isinstance(at, ast.Slice):
            at = _call("__slice__", *(v or ast.Constant(None)
                                      for v in (at.lower, at.upper, at.step)))
        return _call("__item__", node.value, at)

    def visit_Call(self, node):  # noqa: N802
        self.generic_visit(node)
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get" \
                and len(node.args) in (1, 2) and not node.keywords:
            return _call("__get__", node.func.value, *node.args)
        return node

    # ── branches ──────────────────────────────────────────────────────────────
    def visit_FunctionDef(self, node):  # noqa: N802
        outer, self.function = self.function, node.name
        node.body = _tidy(node.body, loop="")
        self.generic_visit(node)
        self.function = outer
        return node

    def visit_For(self, node):  # noqa: N802
        self.count += 1
        going = f"going_on_{self.count}"
        if node.orelse:  # it runs unless the loop was broken off
            return self._for(node)
        node.body, before = _tidy(node.body, loop=going), []
        if any(isinstance(n, ast.Name) and n.id == going
               for s in node.body for n in ast.walk(s)):
            before = [ast.Assign([ast.Name(going, ast.Store())], ast.Constant(True))]
            node.body = [ast.If(ast.Name(going, ast.Load()), node.body, [])]
        made = self._for(node)
        return [*before, made] if before else made

    def _for(self, node):
        apart = bool(node.orelse) or _escapes(node.body, raising=False)
        running = _running(node.target, node.body)
        names = sorted(_changed([ast.Assign([node.target], ast.Constant(None)), *node.body]))
        self.generic_visit(node)
        if apart:
            node.iter = _method("__loop__", "plain", node.iter)
            return node
        self.count += 1
        step = f"__step{self.count}"
        node.iter = _method("__loop__", "steps", ast.Constant(self.count), node.iter,
                            ast.Constant(tuple(running)))
        node.body = [*_keep(step, ast.Constant("before"), names), *_give(step, "start", names),
                     ast.Assign([node.target], ast.Attribute(ast.Name(step, ast.Load()), "value",
                                                             ast.Load())),
                     *node.body, *_keep(step, ast.Constant("after"), names),
                     ast.Expr(_method(step, "leave")), *_give(step, "joined", names)]
        node.target = ast.Name(step, ast.Store())
        return node

    def visit_ListComp(self, node):  # noqa: N802
        self.generic_visit(node)
        out = node.elt
        for depth, part in enumerate(reversed(node.generators)):
            self.count += 1
            made = ast.List([out], ast.Load())
            if part.ifs:
                test = part.ifs[0] if len(part.ifs) == 1 else _call(
                    "__both__", *map(_lambda, part.ifs))
                made = _method("__loop__", "only", ast.Constant(self.count), _lambda(test),
                               _lambda(out))
                self.count += 1
            made = ast.ListComp(made, [ast.comprehension(part.target, ast.List(
                [ast.Name("__value__", ast.Load())], ast.Load()), [], 0)])
            make = ast.Lambda(ast.arguments([], [ast.arg("__value__")], None, [], [], None, []),
                              made)
            out = _method("__loop__", "listed", ast.Constant(self.count), part.iter, make,
                          ast.Constant(depth > 0))
        return out

    visit_GeneratorExp = visit_ListComp

    def visit_If(self, node):  # noqa: N802
        self.generic_visit(node)
        yes, no = node.body, node.orelse
        returns = bool(yes) and bool(no) and all(isinstance(b[-1], ast.Return) for b in (yes, no))
        ends = [b[-1].value or ast.Constant(None) for b in (yes, no)] if returns else ()
        if returns:
            yes, no = yes[:-1], no[:-1]
        if _escapes(yes) or _escapes(no):
            return node
        self.count += 1
        fork, side = f"__fork{self.count}", f"__side{self.count}"
        names = sorted(_changed([*yes, *no]))
        slot = ast.Name(side, ast.Load())
        result = [[ast.Expr(_method(fork, "keep", slot, ast.Constant("return"), value))]
                  for value in ends] or [[], []]
        sides = ast.For(ast.Name(side, ast.Store()), _method(fork, "sides"), [
            *_give(fork, "now", names),
            ast.If(ast.Compare(slot, [ast.Eq()], [ast.Constant("yes")]),
                   [*yes, *result[0]] or [ast.Pass()], [*no, *result[1]]),
            *_keep(fork, slot, names)], [])
        return [ast.Assign([ast.Name(fork, ast.Store())],
                           _call("__fork__", ast.Constant(self.count), node.test)),
                *_keep(fork, ast.Constant("before"), names), sides,
                *(([ast.Return(_method(fork, "get", ast.Constant("joined"),
                                       ast.Constant("return")))])
                  if returns else _give(fork, "joined", names))]


def _tidy(body, loop):
    """Put what follows ``if c: return x`` in its ``else``, so both sides end alike.

    In a loop the same goes for ``continue`` and ``break``. ``loop`` names the flag that a
    ``break`` turns off; the passes after it then do nothing.
    """
    out = list(body)
    for at, statement in enumerate(out):
        if isinstance(statement, ast.If):
            leaves = _ends(statement.body) and not isinstance(statement.body[-1], ast.Raise)
            stops = leaves and isinstance(statement.body[-1], ast.Break)
            if leaves and (stops or (not statement.orelse and at + 1 < len(out))):
                skip = stops or isinstance(statement.body[-1], ast.Continue)
                if skip != bool(loop):
                    continue
                statement.orelse = _tidy([*statement.orelse, *out[at + 1:]], loop)
                if skip:
                    statement.body[-1] = ast.Assign(
                        [ast.Name(loop, ast.Store())], ast.Constant(False)) if stops \
                        else ast.Pass()
                statement.body = _tidy(statement.body, loop)
                return out[:at + 1]
            statement.body = _tidy(statement.body, loop)
            statement.orelse = _tidy(statement.orelse, loop)
    return out


#: Functions of the commons' shared hardware file that a library node stands for, by the hash
#: of their text without the comment on top. Another function of the same name is left alone.
KNOWN = {"bar_corners": "c0f2a5e8428a9ee7", "bent_bar": "3504f9b5839fe687"}


def _is_known(node) -> bool:
    if not isinstance(node, ast.FunctionDef) or node.name not in KNOWN:
        return False
    plain = [n for n in node.body if not (isinstance(n, ast.Expr)
                                          and isinstance(n.value, ast.Constant))]
    text = "\n".join([ast.unparse(node.args), *map(ast.unparse, plain)])
    return hashlib.sha256(text.encode()).hexdigest()[:16] == KNOWN[node.name]


def rewrite(source: str, name: str):
    tree = ast.parse(source)
    tree.body = [ast.Assign([ast.Name(n.name, ast.Store())],
                            ast.Name(f"__known_{n.name}__", ast.Load()))
                 if _is_known(n) else n for n in tree.body]
    tree = Rewriter().visit(tree)
    return compile(ast.fix_missing_locations(tree), name, "exec")
