"""What a garment script needs rewritten beyond what every script does.

* a text with a setting in it is kept as its parts;
* lists and dictionaries become ones whose length may depend on a setting;
* a loop runs once for all its rounds, or once for each with the round as a condition;
* ``if …: raise …`` becomes a rule about the settings the draft refuses;
* a search that halves an interval until a line is long enough becomes the number it finds.
"""

from __future__ import annotations

import ast

from ..rewrite import Rewriter, _call, _changed, _escapes, _lambda, _tidy

NAME, LOAD, STORE = ast.Name, ast.Load(), ast.Store()


def _name(name, ctx=LOAD):
    return ast.Name(name, ctx)


def _carried(body, targets) -> set[str]:
    """Names a round reads before it sets them, so what one round leaves the next one needs."""
    stored, carried = set(targets), set()
    everything = _changed(body)

    class Walk(ast.NodeVisitor):
        def visit_Name(self, node):  # noqa: N802
            if isinstance(node.ctx, ast.Store):
                stored.add(node.id)
            elif node.id in everything and node.id not in stored:
                carried.add(node.id)

        def visit_Assign(self, node):  # noqa: N802
            self.visit(node.value)
            for target in node.targets:
                self.visit(target)

        def visit_AugAssign(self, node):  # noqa: N802
            if isinstance(node.target, ast.Name) and node.target.id not in stored:
                carried.add(node.target.id)
            self.visit(node.value)

        def visit_Call(self, node):  # noqa: N802
            # Adding to a list is not reading it.
            inner = node.func
            if isinstance(inner, ast.Attribute) and isinstance(inner.value, ast.Name) \
                    and inner.attr in ("append", "extend", "add"):
                for child in [*node.args, *node.keywords]:
                    self.visit(child)
            else:
                self.generic_visit(node)

    walk = Walk()
    for statement in body:
        walk.visit(statement)
    return carried


def _next_to_each_other(generator: ast.comprehension, body: list) -> str | None:
    """``for i in range(len(p) - 1)`` where the body only reads ``p[i]`` and ``p[i + 1]``."""
    source = ast.unparse(generator.iter)
    target = generator.target
    if not isinstance(target, ast.Name) or not source.startswith("range(len(") \
            or not source.endswith(") - 1)"):
        return None
    name = source[len("range(len("):-len(") - 1)")]
    if not name.isidentifier():
        return None
    here, after = f"{name}[{target.id}]", f"{name}[{target.id} + 1]"

    class Reads(ast.NodeVisitor):
        good = True

        def visit_Subscript(self, node):  # noqa: N802
            if ast.unparse(node) not in (here, after):
                self.generic_visit(node)

        def visit_Name(self, node):  # noqa: N802
            if node.id in (target.id, name):
                self.good = False

    reads = Reads()
    for node in body:
        reads.visit(node)
    return name if reads.good else None


# ── Searches ──────────────────────────────────────────────────────────────────

def _halves(node) -> tuple[str, str] | None:
    """``(a + b) / 2`` → the two names."""
    if not isinstance(node, ast.BinOp):
        return None
    total, factor = node.left, node.right
    if isinstance(node.op, ast.Mult) and isinstance(total, ast.Constant):
        total, factor = factor, total
    wanted = {ast.Div: 2, ast.Mult: 0.5}.get(type(node.op))
    if wanted is None or not isinstance(factor, ast.Constant) or factor.value != wanted:
        return None
    if isinstance(total, ast.BinOp) and isinstance(total.op, ast.Add) \
            and isinstance(total.left, ast.Name) and isinstance(total.right, ast.Name):
        return total.left.id, total.right.id
    return None


def _sets(body, middle) -> set[str]:
    """The names a branch gives the middle to."""
    out = set()
    for statement in body:
        if not isinstance(statement, ast.Assign):
            return set()
        targets, values = statement.targets, [statement.value] * len(statement.targets)
        if isinstance(targets[0], ast.Tuple) and isinstance(statement.value, ast.Tuple):
            targets, values = targets[0].elts, statement.value.elts
        out |= {t.id for t, v in zip(targets, values, strict=False)
                if isinstance(t, ast.Name) and isinstance(v, ast.Name) and v.id == middle}
    return out


def _miss(test):
    """What the search brings to nothing, from the question it asks about the middle."""
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1
            and isinstance(test.ops[0], (ast.Lt, ast.LtE, ast.Gt, ast.GtE))):
        return None
    left, right = test.left, test.comparators[0]
    zero = isinstance(right, ast.Constant) and right.value == 0
    if zero and isinstance(left, ast.BinOp) and isinstance(left.op, ast.Mult):
        return left.right  # f(low) * f(middle) <= 0
    return left if zero else ast.BinOp(left, ast.Sub(), right)


def _search(node: ast.For, serial: int):
    """The statements a halving search comes down to, or None when this is not one."""
    body = node.body
    if not (isinstance(node.iter, ast.Call) and isinstance(node.iter.func, ast.Name)
            and node.iter.func.id == "range" and len(body) >= 2
            and isinstance(body[0], ast.Assign) and isinstance(body[0].targets[0], ast.Name)):
        return None
    ends = _halves(body[0].value)
    if ends is None:
        return None
    middle, work, miss = body[0].targets[0].id, [], None
    within = narrowed = ast.Constant(0.0)
    for statement in body[1:]:
        if isinstance(statement, ast.If) and miss is None:
            stops = isinstance(statement.body[-1], (ast.Return, ast.Break))
            if stops:
                test = statement.test
                if not (isinstance(test, ast.Compare) and isinstance(test.left, ast.Call)
                        and isinstance(test.left.func, ast.Name) and test.left.func.id == "abs"):
                    return None
                within = test.comparators[0]
            elif _sets(statement.body, middle) | _sets(statement.orelse, middle) == set(ends):
                miss = _miss(statement.test)
                if miss is None:
                    return None
            else:
                return None
        elif isinstance(statement, ast.If) and isinstance(statement.body[-1], ast.Break):
            test = statement.test  # it stops once what is left to search is small enough
            if not (isinstance(test, ast.Compare) and isinstance(test.ops[0], ast.Lt)
                    and ast.unparse(test.left) in (f"{ends[1]} - {ends[0]}",
                                                   f"abs({ends[1]} - {ends[0]})")):
                return None
            narrowed = test.comparators[0]
        elif isinstance(statement, ast.Assign) and miss is None:
            work.append(statement)
        else:
            return None
    if miss is None:
        return None
    import copy

    low, high = ends
    seek = f"__seek{serial}"
    set_all = [ast.Name(n, ast.Store()) for n in (low, high, middle)]
    return [
        ast.Assign([_name(seek, STORE)], _call("__seek__", _name(low), _name(high))),
        ast.Assign([_name(middle, STORE)], _name(seek)),
        *copy.deepcopy(work),
        ast.Assign(set_all, _call("__found__", _name(seek), _name(low), _name(high), miss, within,
                                  narrowed)),
        *copy.deepcopy(work)]


def _too_far(node) -> bool:
    """``f_lo * f_hi > 0``: the search asking whether there is anything to find."""
    test = node.test
    return (isinstance(test, ast.Compare) and len(test.ops) == 1
            and isinstance(test.ops[0], ast.Gt) and isinstance(test.left, ast.BinOp)
            and isinstance(test.left.op, ast.Mult) and isinstance(test.left.left, ast.Name)
            and isinstance(test.left.right, ast.Name)
            and isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value == 0)


def _own_names(function) -> set[str]:
    """The names a function sets, and does not only change what they hold."""
    args = function.args
    names = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    names |= {n.id for n in ast.walk(function)
              if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    return names | {a.arg for a in (args.vararg, args.kwarg) if a}


class _Borrowed(ast.NodeTransformer):
    """A list of the module that a function adds to is never given back to it as its own."""

    def __init__(self, own):
        self.own = own

    def visit_FunctionDef(self, node):  # noqa: N802
        return self.generic_visit(node)

    def visit_If(self, node):  # noqa: N802
        self.generic_visit(node)
        test = node.test
        if isinstance(test, ast.Call) and isinstance(test.func, ast.Attribute) \
                and test.func.attr == "has" and len(test.args) == 2 \
                and isinstance(test.func.value, ast.Name) \
                and test.func.value.id.startswith("__") \
                and test.args[1].value not in self.own:
            return ast.Pass()
        return node


class SoftRewriter(Rewriter):
    def _site(self):
        self.count += 1
        return ast.Constant(self.count)

    def visit_Try(self, node):  # noqa: N802 - ast's own names, here and below
        self.generic_visit(node)
        return node

    # ── text, lists, dictionaries ─────────────────────────────────────────────
    def visit_JoinedStr(self, node):  # noqa: N802
        bits = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                bits.append(value)
                continue
            spec = "".join(v.value for v in value.format_spec.values
                           if isinstance(v, ast.Constant)) if value.format_spec else ""
            bits.append(ast.Tuple([self.visit(value.value), ast.Constant(value.conversion),
                                   ast.Constant(spec)], LOAD))
        return _call("__text__", *bits)

    def visit_BinOp(self, node):  # noqa: N802
        self.generic_visit(node)
        if isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant) \
                and isinstance(node.left.value, str):
            return _call("__percent__", node.left, node.right)
        return node

    def visit_List(self, node):  # noqa: N802
        if not isinstance(node.ctx, ast.Load):
            return node
        self.generic_visit(node)
        return _call("__shelf__", *(
            ast.Tuple([ast.Constant(isinstance(e, ast.Starred)),
                       e.value if isinstance(e, ast.Starred) else e], LOAD) for e in node.elts))

    def visit_Dict(self, node):  # noqa: N802
        self.generic_visit(node)
        return _call("__book__", *(ast.Tuple([k or ast.Constant(None), v], LOAD)
                                   for k, v in zip(node.keys, node.values, strict=True)))

    def visit_Subscript(self, node):  # noqa: N802
        self.generic_visit(node)
        if not isinstance(node.ctx, ast.Load):
            return node
        at = node.slice
        if isinstance(at, ast.Slice):
            at = _call("slice", *(p or ast.Constant(None) for p in (at.lower, at.upper, at.step)))
        return _call("__item__", node.value, at)

    # ── loops in an expression ────────────────────────────────────────────────
    def _opened(self, target, body):
        """A function of one entry, which takes the entry apart the way the loop does."""
        if isinstance(target, ast.Name):
            return ast.Lambda(ast.arguments([], [ast.arg(target.id)], None, [], [], None, []), body)
        self.count += 1
        names, inner = [], body
        for at, one in enumerate(target.elts):
            if isinstance(one, ast.Name):
                names.append(one.id)
            else:
                names.append(f"__part{self.count}_{at}")
                inner = ast.Call(self._opened(one, inner), [_name(names[-1])], [])
        whole = f"__whole{self.count}"
        apart = ast.Lambda(ast.arguments([], [ast.arg(n) for n in names], None, [], [], None, []),
                           inner)
        return ast.Lambda(ast.arguments([], [ast.arg(whole)], None, [], [], None, []),
                          ast.Call(apart, [ast.Starred(_name(whole), LOAD)], []))

    def _linked(self, node, parts):
        """Segments drawn between neighbouring points, asked for as pairs of points."""
        if len(node.generators) != 1:
            return
        loop = node.generators[0]
        source = ast.unparse(loop.iter)
        if source.startswith("zip(") and isinstance(loop.iter, ast.Call) \
                and len(loop.iter.args) == 2 and isinstance(loop.iter.args[0], ast.Name) \
                and ast.unparse(loop.iter.args[1]) == f"{loop.iter.args[0].id}[1:]":
            loop.iter = _call("__links__", self._site(), loop.iter.args[0])
            return
        name = _next_to_each_other(loop, [*parts, *loop.ifs])
        if name is None:
            return
        i, ends = loop.target.id, (f"__a{self.count}", f"__b{self.count}")

        class Named(ast.NodeTransformer):
            def visit_Subscript(self, node):  # noqa: N802
                text = ast.unparse(node)
                if text in (f"{name}[{i}]", f"{name}[{i} + 1]"):
                    return _name(ends[text.endswith("+ 1]")])
                return self.generic_visit(node)

        change = Named()
        for field in ("elt", "key", "value"):
            if hasattr(node, field):
                setattr(node, field, change.visit(getattr(node, field)))
        loop.ifs = [change.visit(i) for i in loop.ifs]
        loop.target = ast.Tuple([_name(e, STORE) for e in ends], STORE)
        loop.iter = _call("__links__", self._site(), _name(name))

    def _rows(self, node, element):
        self._linked(node, [getattr(node, f) for f in ("elt", "key", "value")
                            if hasattr(node, f)])
        self.generic_visit(node)
        out = element(node)
        for depth, loop in enumerate(reversed(node.generators)):
            test = loop.ifs[0] if len(loop.ifs) == 1 else _call(
                "__both__", *(_lambda(i) for i in loop.ifs)) if loop.ifs else None
            out = _call("__rows__", self._site(), loop.iter, self._opened(loop.target, out),
                        self._opened(loop.target, test) if test is not None else ast.Constant(None),
                        ast.Constant(depth > 0))
        return out

    def visit_ListComp(self, node):  # noqa: N802
        return self._rows(node, lambda n: n.elt)

    visit_GeneratorExp = visit_ListComp

    def visit_SetComp(self, node):  # noqa: N802
        return _call("set", self.visit_ListComp(node))

    def visit_DictComp(self, node):  # noqa: N802
        return _call("__pairs__", self._rows(node, lambda n: ast.Tuple([n.key, n.value], LOAD)))

    # ── loops ─────────────────────────────────────────────────────────────────
    def visit_For(self, node):  # noqa: N802
        self.count += 1
        found = _search(node, self.count)
        if found is not None:
            out = []
            for statement in found:
                done = self.visit(statement)
                out += done if isinstance(done, list) else [done]
            return out
        node.body = _tidy(node.body, loop=True)
        names = [n.id for n in ast.walk(node.target) if isinstance(n, ast.Name)]
        alone = _escapes(node.body) or bool(_carried(node.body, names))
        leaves = _escapes(node.body)
        changed = sorted(_changed(node.body))
        site = self._site()
        self.generic_visit(node)
        entry, live = f"__entry{site.value}", f"__fork{site.value}"
        take = ast.Assign([node.target], ast.Attribute(_name(entry), "value", LOAD))
        when = ast.Attribute(_name(entry), "live", LOAD)
        if leaves:
            body = [ast.If(when, [take, *node.body], [])]
        else:
            def method(name, *args):
                return ast.Expr(ast.Call(ast.Attribute(_name(live), name, LOAD), list(args), []))

            keep, give = self._keeping(live, changed)
            side = ast.Constant
            body = [ast.Assign([_name(live, STORE)], _call("__live__", site, when)),
                    ast.If(ast.Attribute(_name(live), "go", LOAD), [
                        *keep("before"), method("enter", side("yes")), take, *node.body,
                        *keep("yes"), method("leave"), *give("before"),
                        method("enter", side("no")), *keep("no"), method("leave"),
                        *give("joined")], [])]
        return ast.For(_name(entry, STORE),
                       _call("__loop__", site, node.iter, ast.Constant(alone)), body, node.orelse)

    def _keeping(self, fork, names):
        def method(name, *args):
            return ast.Call(ast.Attribute(_name(fork), name, LOAD), list(args), [])

        def keep(slot):
            return [ast.Try([ast.Expr(method("keep", ast.Constant(slot), ast.Constant(n),
                                             _name(n)))],
                            [ast.ExceptHandler(_name("NameError"), None, [ast.Pass()])], [], [])
                    for n in names]

        def give(slot):
            return [ast.If(method("has", ast.Constant(slot), ast.Constant(n)),
                           [ast.Assign([_name(n, STORE)],
                                       method("get", ast.Constant(slot), ast.Constant(n)))], [])
                    for n in names]
        return keep, give

    # ── branches ──────────────────────────────────────────────────────────────
    def _searched(self, body):
        """The body with what surrounds its searches brought down to what they find."""
        found = {}
        for statement in body:
            for node in ast.walk(statement):
                if isinstance(node, ast.For) and _search(node, 0) is not None:
                    found[_halves(node.body[0].value)] = node
        if not found:
            return body

        class Settle(ast.NodeTransformer):
            def visit_FunctionDef(self, node):  # noqa: N802 - it has searches of its own
                return node

            def visit_If(self, node):  # noqa: N802
                self.generic_visit(node)
                return node.orelse if _too_far(node) else node

            def visit_For(self, node):  # noqa: N802
                return node if node in found.values() else self.generic_visit(node)

            def visit_BinOp(self, node):  # noqa: N802
                ends = _halves(node)
                return _name(ends[0]) if ends in found else self.generic_visit(node)

        out = []
        for statement in body:
            done = Settle().visit(statement)
            out += done if isinstance(done, list) else [done]
        return out

    def visit_Module(self, node):  # noqa: N802
        node.body = self._searched(node.body)
        return self.generic_visit(node)

    def visit_FunctionDef(self, node):  # noqa: N802
        node.body = self._searched(node.body)
        own = _own_names(node)
        return _Borrowed(own).visit(super().visit_FunctionDef(node))

    def visit_If(self, node):  # noqa: N802
        if len(node.body) == 1 and isinstance(node.body[0], ast.Raise) and not node.orelse \
                and node.body[0].exc is not None:
            self.generic_visit(node)
            return ast.Expr(_call("__refuse__", node.test, _lambda(node.body[0].exc)))
        return super().visit_If(node)


def rewrite(source: str, name: str):
    tree = SoftRewriter().visit(ast.parse(source))
    return compile(ast.fix_missing_locations(tree), name, "exec")
