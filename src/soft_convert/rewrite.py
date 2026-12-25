"""Rewrite a pattern script so that both sides of a small choice are read at once.

Following every branch of a script on its own doubles the work at each one. Most of them
only pick a number: ``a if wide else b``, or an ``if`` that assigns one. Those are turned
into calls that work both sides out and keep the condition. So is the halving loop that
half the garments use to fit one curve to another. Everything else is left as it is and is
followed branch by branch.
"""

from __future__ import annotations

import ast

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

    def visit_For(self, node):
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
                [*(_unshared(s) for s in body), ast.Return(ast.Tuple([ast.Name(n, ast.Load()) for n in names],
                                             ast.Load()))], [], None))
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


def rewrite(source: str, name: str):
    """The compiled script, ready for the stand-in's names."""
    tree = _Rewrite().visit(ast.parse(source))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and not hasattr(node, "type_params"):
            node.type_params = []
    ast.fix_missing_locations(tree)
    return compile(tree, name, "exec")
