"""Run a sheet script on the real kernel and remember how it got every number.

The script's syntax tree is changed in ways that do not change what it does: arithmetic and
comparisons go through functions that keep formulas, a loop reports its turns, an ``if`` reports
what it tested, a filled-in text keeps its pieces, and a value given a name at the top of the
script becomes a named value of the graph. Then it runs, once per setting.
"""

from __future__ import annotations

import ast
import builtins
import functools
import operator
import re
import string
import sys

from . import tagged, terms
from .tagged import Real, Whole, keep, phrase, term_of
from .tagged import tagged as is_tagged

_BIN = {ast.Add: "add", ast.Sub: "sub", ast.Mult: "mul", ast.Div: "truediv",
        ast.FloorDiv: "floordiv", ast.Mod: "mod", ast.Pow: "pow"}
_CMP = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!="}
_PLAIN = {"add": operator.add, "sub": operator.sub, "mul": operator.mul,
          "truediv": operator.truediv, "floordiv": operator.floordiv, "mod": operator.mod,
          "pow": operator.pow}
_TEST = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
         "==": operator.eq, "!=": operator.ne}


class Rewrite(ast.NodeTransformer):
    """The changes to the script's syntax tree."""

    def __init__(self):
        self.guards = 0
        self.loops = 0

    def _call(self, name, *args, at):
        return ast.copy_location(ast.Call(ast.Name(name, ast.Load()), list(args), []), at)

    def visit_BinOp(self, node):
        self.generic_visit(node)
        name = _BIN.get(type(node.op))
        if name is None:
            return node
        return self._call("t_bin", ast.Constant(name), node.left, node.right, at=node)

    def visit_AugAssign(self, node):
        self.generic_visit(node)
        name = _BIN.get(type(node.op))
        if name is None or not isinstance(node.target, ast.Name):
            return node
        value = self._call("t_bin", ast.Constant(name),
                           ast.Name(node.target.id, ast.Load()), node.value, at=node)
        return ast.copy_location(ast.Assign([node.target], value), node)

    def visit_Compare(self, node):
        self.generic_visit(node)
        if len(node.ops) != 1 or type(node.ops[0]) not in _CMP:
            if len(node.ops) == 1 and isinstance(node.ops[0], ast.In | ast.NotIn):
                out = self._call("t_in", node.left, node.comparators[0], at=node)
                return out if isinstance(node.ops[0], ast.In) else self._call("t_not", out, at=node)
            if all(type(op) in _CMP for op in node.ops):
                signs = ast.Tuple([ast.Constant(_CMP[type(op)]) for op in node.ops], ast.Load())
                return self._call("t_chain", signs, node.left, *node.comparators, at=node)
            return node
        return self._call("t_cmp", ast.Constant(_CMP[type(node.ops[0])]), node.left,
                          node.comparators[0], at=node)

    def visit_BoolOp(self, node):
        self.generic_visit(node)
        sides = [ast.copy_location(ast.Lambda(_NO_ARGS, side), node) for side in node.values]
        return self._call("t_and" if isinstance(node.op, ast.And) else "t_or", *sides, at=node)

    def visit_UnaryOp(self, node):
        self.generic_visit(node)
        return self._call("t_not", node.operand, at=node) if isinstance(node.op, ast.Not) else node

    def visit_If(self, node):
        last = node.body[-1]
        words = last.exc.args[0] if isinstance(last, ast.Raise) and len(node.body) == 1 \
            and isinstance(last.exc, ast.Call) and last.exc.args and not node.orelse else None
        node = self._tested(node)
        if words is not None:
            self.guards += 1
            node.test = self._call("t_guard", ast.Constant(self.guards), node.test.args[0],
                                   ast.copy_location(ast.Lambda(_NO_ARGS, last.exc.args[0]),
                                                     node), at=node.test)
        return node

    def _tested(self, node):
        self.generic_visit(node)
        node.test = self._call("t_test", node.test, at=node.test)
        return node

    visit_IfExp = _tested

    def visit_While(self, node):
        self.generic_visit(node)
        self.loops += 1
        test = ast.copy_location(ast.Lambda(_NO_ARGS, node.test), node.test)
        turns = self._call("t_while", ast.Constant(self.loops), test, at=node.test)
        return ast.copy_location(ast.For(ast.Name("_", ast.Store()), turns, node.body,
                                         node.orelse), node)

    def visit_For(self, node):
        self.generic_visit(node)
        self.loops += 1
        node.iter = self._call("t_loop", ast.Constant(self.loops), node.iter, at=node.iter)
        return node

    def visit_comprehension(self, node):
        self.generic_visit(node)
        self.loops += 1
        node.iter = self._call("t_loop", ast.Constant(self.loops), node.iter, at=node.iter)
        node.ifs = [self._call("t_test", test, at=test) for test in node.ifs]
        return node

    def visit_Call(self, node):
        self.generic_visit(node)
        name = getattr(node.func, "attr", None)
        if name in ("join", "format") and isinstance(node.func, ast.Attribute):
            return ast.copy_location(ast.Call(ast.Name(f"t_{name}s", ast.Load()),
                                              [node.func.value, *node.args], node.keywords), node)
        return node

    def visit_JoinedStr(self, node):
        pieces = []
        for part in node.values:
            if isinstance(part, ast.Constant):
                pieces.append(part)
                continue
            value = self.visit(part.value)
            if part.conversion not in (-1, 115):
                value = self._call("repr", value, at=node)
            spec = self.visit(part.format_spec) if part.format_spec else ast.Constant("")
            pieces.append(ast.Tuple([value, spec], ast.Load()))
        return self._call("t_words", *[ast.copy_location(p, node) for p in pieces], at=node)

    def visit_Assign(self, node):
        self.generic_visit(node)
        if len(node.targets) == 1:
            names = _names(node.targets[0])
            if names is not None:
                node.value = self._call("t_name", names, node.value, at=node.value)
        return node

    def visit_AnnAssign(self, node):
        self.generic_visit(node)
        return node


#: Names a graph keeps for itself.
_TAKEN = re.compile(r"^(w\d+|[gG]_.*|param|clamp|mode|result|math|pliego|sin|cos|tan|"
                    r"asin|acos|atan|atan2|sqrt|floor|ceil|round|abs|exp|log|hypot|"
                    r"pow|min|max|len|sum|int|float)$")
_NO_ARGS = ast.arguments(posonlyargs=[], args=[], kwonlyargs=[], kw_defaults=[], defaults=[])


def _names(target):
    """The names an assignment gives, as a constant the helper can match to the value."""
    if isinstance(target, ast.Name):
        return ast.Constant(target.id)
    if isinstance(target, ast.Tuple) and all(isinstance(e, ast.Name) for e in target.elts):
        return ast.Tuple([ast.Constant(e.id) for e in target.elts], ast.Load())
    return None


class TaggedRange:
    """``range`` whose numbers are the counter of the loop that walks it."""

    def __init__(self, *bounds):
        plain = [int(b) for b in bounds]
        self.plain = range(*plain)
        self.start = bounds[0] if len(bounds) > 1 else 0
        self.step = bounds[2] if len(bounds) > 2 else 1
        stop = bounds[1] if len(bounds) > 1 else bounds[0]
        self.count = None
        if int(self.step) == 1:
            self.count = terms.add(term_of(stop), term_of(self.start), -1.0)
        elif int(self.step) == -1:
            self.count = terms.add(term_of(self.start), term_of(stop), -1.0)

    def at(self, turn, counter):
        term = terms.add(term_of(self.start), terms.multiply(counter, term_of(self.step)))
        return keep(self.plain[turn], term)

    def __len__(self):
        return len(self.plain)

    def __iter__(self):
        site = NOW.site(1)
        for turn in range(len(self.plain)):
            yield self.at(turn, terms.loop(site, turn))

    def __getitem__(self, index):
        if isinstance(index, slice):
            return list(self)[index]
        return self.at(range(len(self.plain))[index], terms.num(range(len(self.plain))[index]))

    def __contains__(self, value):
        return value in self.plain

    def __reversed__(self):
        return iter(list(self)[::-1])


class TaggedEnumerate:
    def __init__(self, values, start=0):
        self.values, self.start = values, start

    def __iter__(self):
        site = NOW.site(1)
        for turn, value in enumerate(self.values):
            yield self.at(turn, terms.loop(site, turn)), value

    def at(self, turn, counter):
        return keep(turn + int(self.start), terms.add(counter, term_of(self.start)))


class Run:
    """One run of a script: what it tested, how often each loop turned, what it named."""

    def __init__(self, params: dict, filename: str, builders: dict | None = None):
        self.params, self.filename = params, filename
        #: Files read like the script itself, and the letter their lines carry in a place.
        self.files = {filename: "", **(builders or {})}
        #: The loops being walked now: [site, turn, count].
        self.stack: list[list] = []
        #: (site, turns of the loops around it) → how many turns, and the formula of that.
        self.loops: dict[tuple, list] = {}
        #: Tests of ``if``: formula → outcome.
        self.tests: dict[terms.Term, bool] = {}
        #: name → (value, formula) for every value the script named.
        self.named: dict[str, tuple] = {}
        self.known: dict[tuple, str] = {}
        self.times: dict[tuple, int] = {}
        #: Tests before a refusal: (place, turns, formula, refused, words).
        self.guards: list[tuple] = []
        #: Set once the script is through: what a pose rule works out later gets no name.
        self.done = False
        #: The last test before now, and how it came out: what a refusal was about.
        self.last: tuple | None = None

    def path(self, depth: int = 1) -> tuple:
        """The script's own lines on the way here, outermost first."""
        frame, out = sys._getframe(depth + 1), []
        while frame is not None:
            letter = self.files.get(frame.f_code.co_filename)
            if letter is not None:
                out.append(f"{letter}{frame.f_lineno}" if letter else frame.f_lineno)
            frame = frame.f_back
        return tuple(reversed(out))

    def site(self, depth: int = 1) -> str:
        return "/".join(map(str, self.path(depth + 1)))

    def turns(self) -> tuple:
        return tuple((entry[0], entry[1]) for entry in self.stack)


NOW: Run | None = None


def use(run: Run | None) -> None:
    global NOW
    NOW = run


# ── what the changed script calls ────────────────────────────────────────────


#: Set while the kernel checks its own work: its numbers need no formulas then.
QUIET = [False]


def quietly(call):
    """The same call with no formulas kept inside it."""
    @functools.wraps(call)
    def quiet(*args, **more):
        before, QUIET[0] = QUIET[0], True
        try:
            return call(*args, **more)
        finally:
            QUIET[0] = before
    return quiet


def t_bin(name, a, b):
    if not (type(a) in _TAGGED or type(b) in _TAGGED):
        return _PLAIN[name](a, b)
    if QUIET[0]:
        return _PLAIN[name](_bare(a), _bare(b))
    if isinstance(a, str) or isinstance(b, str) or not isinstance(a, _NUMBERS) \
            or not isinstance(b, _NUMBERS):
        return _PLAIN[name](a, b)
    value = _PLAIN[name](_bare(a), _bare(b))
    asked = (name, term_of(a), term_of(b))
    made = _WORKED.get(asked)
    if made is None:
        if asked in _WORKED:
            return value
        try:
            made = tagged._OPS[name](*asked[1:])
        except (ZeroDivisionError, AttributeError):
            made = None
        _WORKED[asked] = made
    return value if made is None else keep(value, made)


#: What each sum, product and so on of two formulas came to, for as long as one draft takes.
_WORKED: dict = {}


_TAGGED = (Real, Whole)
_NUMBERS = (int, float)


def _bare(value):
    if type(value) is Real:
        return float.__add__(value, 0.0) if value == value else float("nan")
    return int.__add__(value, 0) if type(value) is Whole else value


def t_cmp(sign, a, b):
    if QUIET[0]:
        return _TEST[sign](a, b)
    if type(a) in _TAGGED or type(b) in _TAGGED:
        if isinstance(a, _NUMBERS) and isinstance(b, _NUMBERS):
            left, right = term_of(a), term_of(b)
            value = _TEST[sign](_bare(a), _bare(b))
            if left is None or right is None:
                return value
            return keep(value, terms.Term("cmp", (sign, left, right)))
    if sign in ("==", "!="):
        a, b = (b, a) if type(b) is tagged.Word else (a, b)
        if type(a) is tagged.Word and isinstance(b, str):
            return keep(_TEST[sign](str.__str__(a), str.__str__(b)), tagged.is_word(a, b, sign))
    return _TEST[sign](a, b)


def t_chain(signs, *values):
    return t_and(*[lambda s=s, a=a, b=b: t_cmp(s, a, b)
                   for s, a, b in zip(signs, values, values[1:], strict=False)])


def t_in(value, group):
    found = value in group
    if type(value) is tagged.Word and isinstance(group, tuple | list | set | frozenset | dict):
        parts = [tagged.is_word(value, one, "==") for one in group if isinstance(one, str)]
        parts = [part for part in parts if part is not None]
        if parts and len(parts) < len(tagged.OPTIONS[value.term.args[0]]):
            return keep(found, parts[0] if len(parts) == 1 else terms.Term("or", tuple(parts)))
    if type(value) in _TAGGED and isinstance(group, tuple | list | set | frozenset) \
            and 0 < len(group) <= 12 and all(isinstance(one, _NUMBERS) for one in group):
        parts = [terms.Term("cmp", ("==", value.term, term_of(one))) for one in group]
        return keep(found, parts[0] if len(parts) == 1 else terms.Term("or", tuple(parts)))
    return found


def _joined(sides, name, stop):
    kept, last = [], None
    for side in sides:
        last = side()
        if is_tagged(last) and not isinstance(last, str):
            kept.append(_truth(last))
        if bool(last) is stop:
            break
    if not kept or not isinstance(last, bool | int):
        return last
    return keep(bool(last), kept[0] if len(kept) == 1 else terms.Term(name, tuple(kept)))


def _truth(value) -> terms.Term:
    term = value.term
    if term.op in ("cmp", "and", "or", "not") or term.op == "var" and term.args[0] in BOOLEANS:
        return term
    return terms.Term("cmp", ("!=", term, terms.ZERO))


#: The parameters that are true or false.
BOOLEANS: set[str] = set()


def t_and(*sides):
    return _joined(sides, "and", False)


def t_or(*sides):
    return _joined(sides, "or", True)


def t_not(value):
    if is_tagged(value) and not isinstance(value, str):
        return keep(not value, terms.negate(_truth(value)))
    return not value


def t_test(value):
    if is_tagged(value) and not isinstance(value, str):
        NOW.last = (_truth(value), bool(value))
        if not NOW.stack or NOW.stack[-1][1] < _TURNS:
            NOW.tests[NOW.last[0]] = NOW.last[1]
    return value


#: After so many turns of a loop its tests say nothing new.
_TURNS = 24


def t_guard(number, value, words):
    """A test before a refusal: noted with what the script would say."""
    value = t_test(value)
    if is_tagged(value) and not isinstance(value, str):
        try:
            said = words()
        except Exception:  # noqa: BLE001 - words that only work once the test has failed
            said = ""
        NOW.guards.append((f"{NOW.site()}:{number}", NOW.turns(), _truth(value), bool(value),
                           said))
    return value


def t_loop(number, values):
    run = NOW
    site = f"{run.site()}:{number}"
    around = run.turns()
    count = values.count if type(values) is TaggedRange else None
    entry = [site, 0]
    log = run.loops[(site, around)] = [0, count]
    if type(values) is TaggedEnumerate:
        inner = values.values
        if type(inner) is TaggedRange:
            log[1] = inner.count
        walk = ((values.at(turn, terms.loop(site, turn)), one) for turn, one in enumerate(inner))
    elif type(values) is TaggedRange:
        walk = (values.at(turn, terms.loop(site, turn)) for turn in range(len(values)))
    else:
        walk = iter(values)
    depth = len(run.stack)
    turn = 0
    try:
        while True:
            del run.stack[depth:]
            try:
                one = next(walk)
            except StopIteration:
                return
            entry = [site, turn]
            run.stack.append(entry)
            log[0] = turn + 1
            yield one
            turn += 1
    finally:
        del run.stack[depth:]


def t_while(number, test):
    run = NOW
    site = f"{run.site()}:{number}"
    log = run.loops[(site, run.turns())] = [0, None]
    depth, turn = len(run.stack), 0
    try:
        while True:
            del run.stack[depth:]
            if not test():
                return
            run.stack.append([site, turn])
            log[0] = turn + 1
            yield turn
            turn += 1
    finally:
        del run.stack[depth:]


def t_joins(between, *args):
    """``between.join(texts)``, the pieces of the texts kept."""
    if not isinstance(between, str) or len(args) != 1:
        return between.join(*args)
    out: list = []
    for text in args[0]:
        out += [between, *tagged.pieces_of(text)] if out else list(tagged.pieces_of(text)) or [""]
    return phrase(out) if out else ""


def t_formats(text, *args, **more):
    """``text.format(...)``, what fills it kept."""
    if not isinstance(text, str) or type(text) in (tagged.Word, tagged.Phrase):
        return text.format(*args, **more)
    out, number = [], 0
    for words, field, spec, _ in string.Formatter().parse(text):
        out.append(words)
        if field is None:
            continue
        if not field.isidentifier() and field and not field.isdigit():
            return text.format(*args, **more)
        value = more[field] if field in more else args[int(field) if field else number]
        number += field == ""
        out.append((value, spec or ""))
    return phrase(out)


def t_words(*pieces):
    return phrase([piece if isinstance(piece, str) or isinstance(piece[0], (*_NUMBERS, str))
                   else format(piece[0], piece[1]) for piece in pieces])


def t_name(names, value):
    """A number given a name outside every loop becomes a value the graph can name."""
    run = NOW
    if run.stack or run.done:
        return value
    if isinstance(names, tuple):
        if isinstance(value, tuple | list) and len(value) == len(names) \
                and all(isinstance(one, _NUMBERS) for one in value):
            return type(value)(t_name(name, one) for name, one in zip(names, value, strict=True))
        return value
    if isinstance(value, bool) or not isinstance(value, _NUMBERS) or value != value \
            or value in (float("inf"), float("-inf")):
        return value
    path = run.path()
    term = term_of(value)
    if len(path) > 1 and term.size < 12 or term.op == "var":
        return value
    again = run.times[(names, path)] = run.times.get((names, path), -1) + 1
    path = (*path, again)
    known = run.known.get((names, path))
    if known is None:
        names = names.strip("_") or "value"
        names = names if len(names) > 1 and not _TAKEN.match(names) else \
            f"{names}_value"
        known, more = names, 2
        while known in run.named or known in run.params:
            known, more = f"{names}_{more}", more + 1
        run.known[(names, path)] = known
    run.named[known] = (float(value), term)
    return keep(value if type(value) not in _TAGGED else _bare(value), terms.var(known))


def t_zip(*values, strict=False):
    return zip(*values, strict=strict)


def t_sorted(values, *, key=None, reverse=False):
    return sorted(values, key=key, reverse=reverse)


def namespace(params: dict, name: str = "cartridge") -> dict:
    """The globals the changed script runs with, parameters and all."""
    own = {name: value for name, value in globals().items() if name.startswith("t_")}
    base = {name: getattr(builtins, name) for name in dir(builtins)}
    base.update({"range": TaggedRange, "enumerate": TaggedEnumerate, "int": _Int, "float": _Float,
                 "round": tagged.t_round, "min": tagged.t_min, "max": tagged.t_max,
                 "sum": tagged.t_sum, "str": _Str, "bool": _Bool, "format": tagged.t_format,
                 "pow": tagged.t_pow, "divmod": tagged.t_divmod, "print": lambda *a, **k: None})
    base["__import__"] = _import
    return {"__builtins__": base, "__name__": name, **own, **params}


def _import(name, *args, **more):
    """The script's ``math`` is the one that keeps formulas."""
    return tagged.t_math if name == "math" else builtins.__import__(name, *args, **more)


class _Kind(type):
    """``int`` and the like as a script uses them: called to convert, or named in a test."""

    def __instancecheck__(cls, value):
        return isinstance(value, cls.plain)


class _Int(metaclass=_Kind):
    plain = int

    def __new__(cls, *args):
        return tagged.t_int(*args)


class _Float(metaclass=_Kind):
    plain = float

    def __new__(cls, *args):
        return tagged.t_float(*args)


class _Str(metaclass=_Kind):
    plain = str

    def __new__(cls, *args):
        return tagged.t_str(*args)


class _Bool(metaclass=_Kind):
    plain = bool

    def __new__(cls, *args):
        return tagged.t_bool(*args)


@functools.cache
def changed(source: str, filename: str):
    """The script's code with the changes above, compiled under its own line numbers."""
    tree = Rewrite().visit(ast.parse(source))
    return compile(ast.fix_missing_locations(tree), filename, "exec")
