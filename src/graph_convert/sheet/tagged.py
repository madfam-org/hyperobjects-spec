"""Numbers and words that remember the formula they came from, and the ``math`` that keeps it.

``Real`` is a float, ``Whole`` an int and ``Word`` a str: the kernel cannot tell them from plain
ones, so the script runs exactly as it does in the sandbox. A plain number met on the way is a
constant of this run; whether it is one in every run is found out later, by comparing runs.
"""

from __future__ import annotations

import math
import types

from . import terms
from .terms import Term, num


class Bounds:
    """What the manifest says a parameter may be, so that a clamp that never bites is dropped."""

    def __init__(self):
        self.of: dict[str, tuple[float, float]] = {}
        self.whole: set[str] = set()


BOUNDS = Bounds()


def term_of(value) -> Term | None:
    """The formula of a value: its own, or the constant it is."""
    kind = type(value)
    if kind is Real or kind is Whole:
        return value.term
    if isinstance(value, bool):
        return num(1.0 if value else 0.0)
    if isinstance(value, int | float):
        return num(value) if math.isfinite(value) else None
    return None


def tagged(value) -> bool:
    return type(value) in (Real, Whole, Word) and value.term.op != "num"


def keep(value, term: Term | None):
    """``value`` with its formula; without one when the formula is a constant or too large."""
    if term is None or term.op == "num" or term.size > terms.LARGEST:
        return value
    if isinstance(value, bool | int):
        out = Whole(value)
    elif isinstance(value, float):
        out = Real(value)
    else:
        return value
    out.term = term
    return out


def _two(op, plain, whole):
    """An arithmetic method: the plain result, with the formula beside it."""
    def method(self, other):
        value = plain(self, other)
        if value is NotImplemented:
            if type(other) is not float and type(other) is not Real:
                return value
            value = getattr(float, plain.__name__)(float(self), float(other))
        b = term_of(other)
        if b is None:
            return value
        try:
            return keep(value, op(self.term, b))
        except ZeroDivisionError:
            return value
    return method


def _swapped(op, plain):
    def method(self, other):
        value = plain(self, other)
        if value is NotImplemented:
            return value
        a = term_of(other)
        if a is None:
            return value
        try:
            return keep(value, op(a, self.term))
        except ZeroDivisionError:
            return value
    return method


def _over(a, b):
    return terms.multiply(a, b, -1)


def _floor_over(a, b):
    # Distributing a reciprocal over a sum can move an exact integer just below
    # its floor. Preserve the whole numerator until division for integer strides.
    divisor = terms.known(b)
    if divisor is not None and divisor.is_integer() and int(divisor).bit_count() > 1:
        return terms.fn("floor", terms.fn("quotient", a, b))
    return terms.fn("floor", _over(a, b))


def _mod(a, b):
    """Python's remainder, which has the sign of what it divides by; the graph's own has the sign
    of what is divided. The two agree for a nonnegative dividend and a positive divisor."""
    low, divisor = _bounds(a), _bounds(b)
    if low is not None and low[0] >= 0 and divisor is not None and divisor[0] > 0:
        return terms.fn("mod", a, b)
    return terms.add(a, terms.multiply(b, _floor_over(a, b)), -1.0)


def _power(a, b):
    to = terms.known(b)
    if to is not None and to == int(to) and 1 <= abs(to) <= 6:
        out = terms.ONE
        for _ in range(int(abs(to))):
            out = terms.multiply(out, a, 1 if to > 0 else -1)
        return out
    if to == 0.5:
        return terms.fn("sqrt", a)
    return terms.fn("pow", a, b)


_OPS = {"add": terms.add, "sub": lambda a, b: terms.add(a, b, -1.0), "mul": terms.multiply,
        "truediv": _over, "floordiv": _floor_over, "mod": _mod, "pow": _power}
def _methods(base):
    out = {"__slots__": ("term",) if base is not int else (), "__hash__": base.__hash__}
    for name, op in _OPS.items():
        out[f"__{name}__"] = _two(op, getattr(base, f"__{name}__"), base is int)
        out[f"__r{name}__"] = _swapped(op, getattr(base, f"__r{name}__"))
    out["__neg__"] = lambda self: keep(base.__neg__(self), terms.scale(self.term, -1.0))
    out["__pos__"] = lambda self: self
    out["__abs__"] = lambda self: keep(base.__abs__(self), _absolute(self.term))
    out["__reduce__"] = lambda self: (base, (base(self),))
    return out


def _new(name, base):
    body = _methods(base)
    if base is int:
        del body["__slots__"]  # an int subclass has a dict; it cannot have slots with a value
    return types.new_class(name, (base,), {}, lambda ns: ns.update(body))


Real = _new("Real", float)
Whole = _new("Whole", int)


class Word(str):
    """A text option, with the parameter it is the value of."""

    term: Term

    def __str__(self):
        return self

    __hash__ = str.__hash__


#: parameter → its options, in the order a graph numbers them.
OPTIONS: dict[str, list[str]] = {}


def is_word(value: Word, other: str, sign: str) -> Term | None:
    """The test of an option against a word, or None when the word is no option of it."""
    known = OPTIONS.get(value.term.args[0], [])
    plain = str.__str__(other)
    return Term("cmp", (sign, value.term, num(known.index(plain)))) if plain in known else None


def word(value: str, name: str) -> Word:
    out = Word(value)
    out.term = terms.var(name)
    return out


class Phrase(str):
    """A text built from pieces: words, and (value, format) where a value was put in."""

    pieces: tuple

    def __str__(self):
        return self

    def __add__(self, other):
        return phrase([*self.pieces, *pieces_of(other)]) if isinstance(other, str) \
            else NotImplemented

    def __radd__(self, other):
        return phrase([*pieces_of(other), *self.pieces]) if isinstance(other, str) \
            else NotImplemented

    __hash__ = str.__hash__


def pieces_of(text) -> tuple:
    if type(text) is Phrase:
        return text.pieces
    if type(text) is Word:
        return ((text, ""),)
    return (str.__str__(text),)


def phrase(pieces) -> str:
    """One text from pieces; a plain one when nothing in it was put in."""
    flat: list = []
    for piece in pieces:
        if isinstance(piece, tuple) and type(piece[0]) is Phrase and not piece[1]:
            flat.extend(piece[0].pieces)
        elif isinstance(piece, str) and flat and isinstance(flat[-1], str):
            flat[-1] += piece
        else:
            flat.append(piece)
    words = "".join(piece if isinstance(piece, str) else
                    format(_plain(piece[0]), piece[1]) for piece in flat)
    if all(isinstance(piece, str) for piece in flat):
        return words
    out = Phrase(words)
    out.pieces = tuple(flat)
    return out


def _plain(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return int(value)
    return float(value) if isinstance(value, float) else value


# ── the functions a script calls ─────────────────────────────────────────────


def _bounds(term: Term) -> tuple[float, float] | None:
    if term.op == "num":
        return term.args[0], term.args[0]
    if term.op == "var":
        return BOUNDS.of.get(term.args[0])
    if term.op == "sum":
        low = high = term.args[0]
        for t, f in term.args[1]:
            inner = _bounds(t)
            if inner is None:
                return None
            ends = (inner[0] * f, inner[1] * f)
            low, high = low + min(ends), high + max(ends)
        return low, high
    if term.op == "loop":
        return 0.0, math.inf
    if term.op == "product":
        inner = [_bounds(t) for t, _ in term.args[0]]
        return (0.0, math.inf) if all(b is not None and b[0] >= 0 for b in inner) else None
    if term.op == "fn" and term.args[0] in ("abs", "sqrt", "hypot"):
        return 0.0, math.inf
    if term.op == "fn" and term.args[0] in ("floor", "round", "ceil"):
        inner = _bounds(term.args[1])
        return (0.0, math.inf) if inner is not None and inner[0] >= 0 else None
    return None


def _extreme(name, plain):
    def call(*values, **more):
        if more or len(values) == 1:
            values = list(values[0]) if len(values) == 1 else list(values)
            return plain(values, **more) if values or more else plain(values)
        value = plain(*values)
        found = [term_of(one) for one in values]
        if any(term is None for term in found) or not any(tagged(one) for one in values):
            return value
        kept: list[Term] = []
        for term in found:  # one that can never win is not written
            for other in found:
                if other is term:
                    continue
                a, b = _bounds(term), _bounds(other)
                if a and b and (a[1] <= b[0] if name == "max" else a[0] >= b[1]):
                    break
            else:
                kept.append(term)
        if len(kept) == 1:
            return keep(value, kept[0])
        return keep(value, terms.fn(name, *(kept or found)))
    return call


t_min, t_max = _extreme("min", min), _extreme("max", max)


def _is_whole(term: Term) -> bool:
    if term.op == "num":
        return term.args[0] == int(term.args[0])
    if term.op == "loop":
        return True
    if term.op == "var":
        return term.args[0] in BOUNDS.whole
    if term.op == "sum":
        return term.args[0] == int(term.args[0]) and all(
            f == int(f) and _is_whole(t) for t, f in term.args[1])
    if term.op == "product":
        return all(p > 0 and _is_whole(t) for t, p in term.args[0])
    return term.op == "fn" and term.args[0] in ("floor", "ceil", "round")


def t_int(value=0, *more):
    if more:
        return int(value, *more)
    out = int(value)
    term = term_of(value)
    if not tagged(value) or type(value) is Word:
        return out
    if _is_whole(term):
        return keep(out, term)
    down = terms.fn("floor", term)
    low = _bounds(term)
    if value < 0 or low is not None and low[0] < 0:
        up = terms.scale(terms.fn("floor", terms.scale(term, -1.0)), -1.0)
        return keep(out, Term("if", (Term("cmp", ("<", term, terms.ZERO)), up, down)))
    return keep(out, down)


def t_float(value=0.0):
    if type(value) is Word:
        return keep(float(str.__str__(value)), value.term)
    return keep(float(value), term_of(value)) if tagged(value) else float(value)


def t_round(value, digits=None):
    if not tagged(value):
        return round(value) if digits is None else round(value, digits)
    term = value.term
    if digits is None:
        return keep(round(value), term if _is_whole(term) else terms.fn("round", term))
    plain = round(float(value), digits)
    if _is_whole(term) and digits >= 0:
        return keep(plain, term)
    ten = 10.0 ** digits
    return keep(plain, terms.scale(terms.fn("round", terms.scale(term, ten)), 1.0 / ten))


def t_abs(value):
    return abs(value)


def t_bool(value=False):
    if type(value) is Word:
        return bool(str.__str__(value))
    if not tagged(value):
        return bool(value)
    if value.term.op in ("cmp", "and", "or", "not") or value.term.op == "var" \
            and value.term.args[0] in BOUNDS.whole and isinstance(value, int):
        return keep(bool(value), value.term)
    return keep(bool(value), Term("cmp", ("!=", value.term, terms.ZERO)))


def t_str(value=""):
    if type(value) in (Word, Phrase):
        return value
    return phrase([(value, "")]) if tagged(value) else str(value)


def t_format(value, spec=""):
    return phrase([(value, str(spec))])


def t_sum(values, start=0):
    out = start
    for value in values:
        out = out + value
    return out


def t_pow(a, b, *more):
    return pow(a, b, *more) if more else a ** b


def t_divmod(a, b):
    return a // b, a % b


def _absolute(term: Term) -> Term:
    """|x|, left out where x cannot be negative."""
    low = _bounds(term)
    if low is not None and (low[0] >= 0 or low[1] <= 0):
        return term if low[0] >= 0 else terms.scale(term, -1.0)
    if term.op == "sum" and term.args[0] == 0.0 and len(term.args[1]) == 1:
        inner, factor = term.args[1][0]
        return terms.scale(_absolute(inner), abs(factor))
    return term if term.op == "fn" and term.args[0] in ("abs", "sqrt", "hypot") else \
        terms.fn("abs", term)


def _call(name, plain, formula=None):
    def call(*values):
        value = plain(*values)
        if not any(tagged(one) for one in values):
            return value
        found = [term_of(one) for one in values]
        if any(term is None for term in found):
            return value
        return keep(value, formula(*found) if formula else terms.fn(name, *found))
    call.__name__ = name
    return call


_RAD = math.pi / 180.0


def _hypot(*found):
    if len(found) == 2:
        return terms.fn("hypot", *found)
    total = terms.ZERO
    for term in found:
        total = terms.add(total, terms.multiply(term, term))
    return terms.fn("sqrt", total)


def _dist(p, q):
    value = math.dist(p, q)
    if not any(tagged(one) for one in (*p, *q)):
        return value
    gaps = [terms.add(term_of(a), term_of(b), -1.0) for a, b in zip(p, q, strict=True)]
    return keep(value, _hypot(*gaps))


def _rounding(name, plain):
    def call(value):
        out = plain(value)
        if not tagged(value):
            return out
        term = term_of(value)
        return keep(out, term if _is_whole(term) else terms.fn(name, term))
    return call


t_math = types.SimpleNamespace(**{name: getattr(math, name) for name in dir(math)
                                  if not name.startswith("_")})
for _name in ("sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "exp", "atan2"):
    setattr(t_math, _name, _call(_name, getattr(math, _name)))
t_math.pow = _call("pow", math.pow, _power)
t_math.hypot = _call("hypot", math.hypot, _hypot)
t_math.fabs = _call("abs", math.fabs, _absolute)
t_math.radians = _call("radians", math.radians, lambda a: terms.scale(a, _RAD))
t_math.degrees = _call("degrees", math.degrees, lambda a: terms.scale(a, 1.0 / _RAD))
t_math.fmod = _call("mod", math.fmod)
t_math.dist = _dist
t_math.fsum = t_sum
t_math.ceil = _rounding("ceil", math.ceil)
t_math.floor = _rounding("floor", math.floor)
t_math.trunc = t_int


def _log(value, base=None):
    if base is None:
        return _call("log", math.log)(value)
    return _log(value) / math.log(base)


t_math.log = _log
t_math.copysign = _call("copysign", math.copysign, lambda a, b: Term(
    "if", (Term("cmp", ("<", b, terms.ZERO)), terms.scale(terms.fn("abs", a), -1.0),
           terms.fn("abs", a))))
