"""Text that has settings in it: ``button 3``, ``Slim fit``, ``cut 120 mm``.

A text is a list of parts: plain strings; a :class:`Shown` number; and a :class:`Which`, one
text or another by a condition. A plain string stays a plain ``str``.
"""

from __future__ import annotations

from ..symbolic import Expr, Num, Unsupported
from ..trace import Choice


class Shown:
    """A number as text. ``how`` is a count of decimals, ``whole`` or ``plain``."""

    __slots__ = ("e", "how")

    def __init__(self, e: Expr, how):
        self.e, self.how = e, how

    def parts(self):
        return (self.e,)

    def key(self):
        return ("shown", self.e.uid, self.how)


class Which:
    __slots__ = ("when", "yes", "no")

    def __init__(self, when: Expr, yes, no):
        self.when, self.yes, self.no = when, yes, no

    def parts(self):
        return (self.when, self.yes, self.no)

    def key(self):
        return ("which", self.when.uid, key_of(self.yes), key_of(self.no))


class Text:
    __slots__ = ("bits", "t")

    def __init__(self, t, bits):
        self.t, self.bits = t, bits

    def parts(self):
        return tuple(self.bits)

    def key(self):
        return ("text", *(b if isinstance(b, str) else b.key() for b in self.bits))

    def skeleton(self) -> str:
        return "".join(b if isinstance(b, str) else "\0" for b in self.bits)

    # ── what a script does with text ──────────────────────────────────────────
    def __add__(self, other):
        return text(self.t, [self, other])

    def __radd__(self, other):
        return text(self.t, [other, self])

    def __eq__(self, other):
        if other is None:
            return False
        if isinstance(other, Text) and other.key() == self.key():
            return True
        if len(self.bits) == 1 and isinstance(self.bits[0], Which):
            one = self.bits[0]
            yes, no = one.yes == other, one.no == other
            if yes is no:
                return yes
            table = self.t.table
            yes, no = (table.num(v) if isinstance(v, bool) else v.e for v in (yes, no))
            if yes is table.num(1) and no is table.num(0):
                return Num(self.t, one.when)
            return Num(self.t, table.make("if", one.when, yes, no))
        if isinstance(other, str):
            solid = [b for b in self.bits if isinstance(b, str)]
            if not all(b in other for b in solid):
                return False
        raise Unsupported("comparing a text that has a number in it")

    def __ne__(self, other):
        from ..trace import _not

        same = self == other
        return _not(self.t, same) if isinstance(same, Num) else not same

    def __hash__(self):
        return hash(self.key())

    def _each(self, how, *args):
        out = []
        for bit in self.bits:
            if isinstance(bit, Shown):
                out.append(bit)
            elif isinstance(bit, Which):
                out.append(Which(bit.when, *(getattr(v, how)(*args) for v in (bit.yes, bit.no))))
            else:
                out.append(getattr(bit, how)(*args))
        return Text(self.t, out)

    def lower(self):
        return self._each("lower")

    def upper(self):
        return self._each("upper")

    def replace(self, old, new):
        return self._each("replace", old, new)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise Unsupported(f"text.{name}() of a text with a setting in it")

    def __str__(self):
        raise Unsupported("a text with a setting in it used as a plain one")


def key_of(value):
    if isinstance(value, Text):
        return value.key()
    if isinstance(value, Choice):
        return ("choice", value.e.uid, *value.words)
    return value


def spelled(choice: Choice):
    """A setting picked from a list of words, as one word or another."""
    t = choice.t
    vals = {int(v) for v in choice.e.vals[t.mask]}
    ways = [(i, w) for i, w in enumerate(choice.words) if i in vals]
    out = ways[-1][1]
    for i, word in reversed(ways[:-1]):
        if word != out:
            same = t.table.make("==", choice.e, t.table.num(i))
            out = Text(t, [Which(same, word, out)])
    return out


def text(t, bits):
    """The bits joined up; a plain ``str`` when none of them depends on a setting."""
    out: list = []
    for bit in bits:
        if isinstance(bit, Choice):
            bit = spelled(bit)
        for one in bit.bits if isinstance(bit, Text) else [bit]:
            if isinstance(one, str) and out and isinstance(out[-1], str):
                out[-1] += one
            elif one != "" or not isinstance(one, str):
                out.append(one)
    if not out:
        return ""
    return out[0] if len(out) == 1 and isinstance(out[0], str) else Text(t, out)


def is_condition(e: Expr, flags) -> bool:
    """Whether a formula is true or false, not a number."""
    if e.op in ("<", "<=", ">", ">=", "==", "!=", "!", "&&", "||"):
        return True
    if e.op == "if":
        return is_condition(e.args[1], flags) and is_condition(e.args[2], flags)
    return e.op == "var" and e.args[0] in flags


def is_text(value) -> bool:
    return isinstance(value, (str, Text, Choice))


__all__ = ["Shown", "Text", "Which", "is_condition", "is_text", "key_of", "spelled", "text"]
