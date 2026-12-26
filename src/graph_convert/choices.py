"""Settings picked from a list of words, and tables looked up by one.

A word is a number underneath: its place in the list. So asking which word it is makes a
formula, and so does looking up a table by it, as long as every entry has the same form.
"""

from __future__ import annotations

import numpy as np

from .symbolic import Num

_MOST = 40


def chosen(tracer, expr, entries):
    """What a table gives: ``entries`` are (the value ``expr`` has there, the entry).

    Raises ``LookupError`` when the entries differ in more than their numbers and words.
    """
    values = [value for _, value in entries]
    first = values[0]
    if all(v is first for v in values) or all(
            type(v) is type(first) and not isinstance(v, (Num, Choice, list, dict, tuple))
            and v == first for v in values):
        return first
    if all(isinstance(v, (int, float, Num)) for v in values):
        return _number(tracer, expr, entries)
    if all(isinstance(v, str) for v in values):
        words = [""] * (int(max(at for at, _ in entries)) + 1)
        for at, value in entries:
            if at < 0 or at != int(at):
                raise LookupError
            words[int(at)] = value
        return Choice(tracer, expr, words)
    if any(type(v) is not type(first) for v in values):
        raise LookupError
    if isinstance(first, (list, tuple)) and all(len(v) == len(first) for v in values):
        return type(first)(chosen(tracer, expr, [(at, v[k]) for at, v in entries])
                           for k in range(len(first)))
    if isinstance(first, dict) and all(v.keys() == first.keys() for v in values):
        return {k: chosen(tracer, expr, [(at, v[k]) for at, v in entries]) for k in first}
    raise LookupError


def _number(tracer, expr, entries) -> Num:
    table = tracer.table
    groups: dict = {}
    for at, value in entries:
        made = value.e if isinstance(value, Num) else table.num(value)
        groups.setdefault(made.uid, (made, []))[1].append(at)
    # The commonest entry goes last, where it needs no condition of its own.
    ordered = sorted(groups.values(), key=lambda g: len(g[1]))
    out = ordered[-1][0]
    for made, places in reversed(ordered[:-1]):
        out = table.make("if", _is_one_of(table, expr, places), made, out)
    return Num(tracer, out)


def _is_one_of(table, expr, places):
    out = None
    for at in places:
        same = table.make("==", expr, table.num(at))
        out = same if out is None else table.make("||", out, same)
    return out


def looked_up(tracer, table, key, *default):
    """``table[key]`` or ``table.get(key, default)`` as one value, where that is possible."""
    if isinstance(key, Choice) and isinstance(table, dict):
        places = np.unique(key.e.vals[tracer.mask])
        names = [key.words[int(at)] for at in places]
    elif isinstance(key, Num) and isinstance(table, (list, tuple, dict)):
        places = np.unique(key.e.vals[tracer.mask])
        names = [int(at) if at == int(at) else at for at in places]
    else:
        raise LookupError
    if not len(places) or len(places) > (12 if key.e.loops else _MOST):
        raise LookupError
    entries = []
    for at, name in zip(places, names, strict=True):
        try:
            entries.append((float(at), table[name]))
        except (KeyError, IndexError):
            if not default:
                raise LookupError from None
            entries.append((float(at), default[0]))
    return chosen(tracer, key.e, entries)


class Choice:
    """A setting picked from a list of words. Asking which word it is makes a formula."""

    def __init__(self, tracer, expr, words):
        self.t, self.e, self.words = tracer, expr, words

    def word(self) -> str:
        """The word itself, one run of the script for each it can be."""
        return self.words[Num(self.t, self.e).concrete()]

    def __eq__(self, other):
        if isinstance(other, Choice):
            other = other.word()
        places = [at for at, word in enumerate(self.words) if word == other]
        if not places:
            return False
        return Num(self.t, _is_one_of(self.t.table, self.e, places))

    def __ne__(self, other):
        same = self == other
        return negated(self.t, same) if isinstance(same, Num) else not same

    def each(self, make):
        """``make(word)`` for every word it can be, as one value where that is possible."""
        places = np.unique(self.e.vals[self.t.mask])
        try:
            made = [(float(at), make(self.words[int(at)])) for at in places]
            return chosen(self.t, self.e, made)
        except LookupError:
            return make(self.word())

    def __getitem__(self, at):
        if isinstance(at, (Num, Choice)):
            return self.word()[at]
        return self.each(lambda word: word[at])

    def __add__(self, more):
        return self.each(lambda word: word + more)

    def __radd__(self, before):
        return self.each(lambda word: before + word)

    def __str__(self):
        return self.word()

    def __format__(self, spec):
        return format(self.word(), spec)

    def __hash__(self):
        return hash(self.word())

    def __getattr__(self, name):
        getattr(str, name)

        def method(*args, **named):
            return self.each(lambda word: getattr(word, name)(*args, **named))
        return method

    def amount(self) -> Num:
        """The number each word spells, as one formula."""
        table = self.t.table
        out = table.num(float(self.words[-1]))
        for at in range(len(self.words) - 2, -1, -1):
            chosen = table.make("==", self.e, table.num(at))
            out = table.make("if", chosen, table.num(float(self.words[at])), out)
        return Num(self.t, out)


class Flag(Choice):
    """What ``str()`` makes of a checkbox: the word False or the word True."""

    def __init__(self, tracer, expr):
        self.flag = Num(tracer, expr)
        # Graph equality distinguishes booleans from numbers. A transformed
        # word or a table lookup uses the numeric position of the word.
        table = tracer.table
        position = table.make("if", expr, table.num(1), table.num(0))
        super().__init__(tracer, position, ["False", "True"])

    def __eq__(self, other):
        if other not in self.words:
            return False
        return self.flag if self.words.index(other) else negated(self.t, self.flag)

    __hash__ = Choice.__hash__


def negated(tracer, value: Num) -> Num:
    flip = {"<": ">=", ">=": "<", ">": "<=", "<=": ">", "==": "!=", "!=": "=="}
    if value.e.op in flip:
        return Num(tracer, tracer.table.make(flip[value.e.op], *value.e.args))
    if value.e.op == "!":
        return Num(tracer, value.e.args[0])
    return Num(tracer, tracer.table.make("!", value.e))
