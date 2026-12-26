"""Runs of one script laid side by side: what is one thing drawn many times, and its values.

An :class:`Item` is one line of the script that makes something, with every time it did so in
every run. Its loops become the counters of the graph (``n`` for copies of a sheet, ``i``, ``j``,
``k`` inside one, ``s`` for copies of a step), and :meth:`Item.value` answers what formula of
those a number there is.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import fit, tagged, terms
from .fit import Gap, Sample
from .record import Made, Trace, plain
from .terms import Term, num, var


@dataclass
class Seen:
    """One time an item was made: the run, its counters, and the turns of the loops then."""

    trace: Trace
    counters: dict
    turns: dict
    made: Made | None = None
    here: bool = True


class Item:
    def __init__(self, plan, name: str):
        self.plan, self.name = plan, name
        self.seen: list[Seen] = []
        self._sites: dict = {}
        self._hints = None

    def there(self) -> list[Seen]:
        return [one for one in self.seen if one.here]

    # ── loops ─────────────────────────────────────────────────────────────────

    def site(self, site: str) -> Term | None:
        """The turn of a loop of the script as a formula of this item's counters."""
        if site not in self._sites:
            samples = [Sample(self.env(one), float(one.turns[site])) for one in self.there()
                       if site in one.turns]
            found = None
            if samples:
                for wide in self.plan.widths:
                    for name in ("n", "s"):
                        if found is None and all(name in one.env for one in samples):
                            for guess in (terms.fn("floor", terms.multiply(var(name), wide, -1)),
                                          terms.fn("mod", var(name), wide)):
                                if found is None and fit.holds(guess, samples):
                                    found = guess
                found = fit.law(samples, fit.Hints(), False) or found
            self._sites[site] = found
        return self._sites[site]

    def env(self, one: Seen) -> dict:
        return {**self.plan.env(one.trace), **one.counters}

    def local(self, term: Term | None, one: Seen) -> Term | None:
        """A formula of the script in this item's counters instead of the script's loops."""
        if term is None or term.op == "num":
            return term
        loops = terms.leaves(term, "loop")
        if not loops:
            return term
        turns: dict = {}
        for leaf in loops:
            turns.setdefault(leaf.args[0], set()).add(leaf.args[1])

        def swap(part):
            if part.op != "loop":
                return None
            site, at = part.args
            if len(turns[site]) == 1 and one.turns.get(site) == at:
                known = self.site(site)
                if known is not None:
                    return known
            return num(at)
        return terms.replace(term, swap)

    def hints(self) -> fit.Hints:
        """The tests of the script that can be told here: those outside every loop, and those of
        the loops around this item, in its counters."""
        if self._hints is None:
            tests = dict(self.plan.tests)
            for one in self.there()[:: max(1, len(self.there()) // 60)] or self.seen[:1]:
                for test, sites in self.plan.looped(one.trace):
                    if not sites <= one.turns.keys():
                        continue
                    test = self.local(terms.replace(test, lambda t, o=one: terms.loop(
                        t.args[0], o.turns[t.args[0]]) if t.op == "loop" else None), one)
                    if test.op != "num" and test.size < 60:
                        tests.setdefault(test, None)
            self._hints = fit.Hints(list(tests), self.plan.options)
        return self._hints

    # ── values ────────────────────────────────────────────────────────────────

    def value(self, get, what: str, default=None):
        """The formula of a number, or None when it is not there in any run."""
        found = [(one, get(one)) for one in self.there()]
        if all(value is None for _, value in found):
            return None
        if any(value is None for _, value in found):
            if default is None:
                raise Gap(f"{self.name}: {what} is there in some runs only")
            found = [(one, default if value is None else value) for one, value in found]
        samples = [Sample(self.env(one), float(value),
                          self.local(tagged.term_of(value), one)) for one, value in found]
        return self.plan.number(samples, self.hints(), f"{self.name}: {what}")

    def when(self, what: str = "when") -> Term | None:
        """The test for where the item is there, or None when it always is."""
        samples = [Sample(self.env(one), float(one.here)) for one in self.seen]
        if all(one.here for one in self.seen):
            return None
        try:
            return fit.truth(samples, self.hints())
        except Gap as gap:
            raise Gap(f"{self.name}: {what}: {gap}", gap.samples) from None

    def test(self, get, what: str) -> Term | None:
        """The test for which times ``get`` is true, over every time the item was made."""
        samples = [Sample(self.env(one), float(bool(get(one)))) for one in self.there()]
        try:
            return fit.truth(samples, self.hints())
        except Gap as gap:
            raise Gap(f"{self.name}: {what}: {gap}", gap.samples) from None

    # ── words ─────────────────────────────────────────────────────────────────

    def word(self, get, what: str):
        """A plain word: a string, or {"pick", "from"} by an option or a counter."""
        found = [(one, get(one)) for one in self.there()]
        words = [None if value is None else plain(value) for _, value in found]
        kinds = list(dict.fromkeys(words))
        if len(kinds) == 1:
            return kinds[0]
        samples = [Sample(self.env(one), float(kinds.index(word)))
                   for (one, _), word in zip(found, words, strict=True)]
        by = self.plan.number(samples, self.hints(), f"{self.name}: {what}")
        return {"pick": by, "from": kinds}

    def text(self, get, what: str):
        """A text of the script with its filled places: a string or languages, and values."""
        found = [(one, get(one)) for one in self.there()]
        if all(value is None for _, value in found):
            return None
        found = [(one, "" if value is None else value) for one, value in found]
        shapes: dict = {}
        for one, value in found:
            shapes.setdefault(_shape(value), []).append((one, value))
        if len(shapes) == 1:
            return self._filled(found, what)
        if len(shapes) > 200:
            raise Gap(f"{self.name}: {what}: {len(shapes)} different texts")
        order = list(shapes)
        samples = [Sample(self.env(one), float(order.index(_shape(value))))
                   for one, value in found]
        by = self.plan.number(samples, self.hints(), f"{self.name}: {what}")
        choices = [self._filled(shapes[shape], what) for shape in order]
        langs = next((list(one) for one in choices if isinstance(one, dict)), ["text"])
        langs = [lang for lang in langs if lang != "values"]
        return {**dict.fromkeys(langs, "{1}"), "values": [{"pick": by, "from": choices}]}

    def _filled(self, found, what: str):
        first = found[0][1]
        if isinstance(first, dict):
            out, values = {}, []
            for lang in first:
                out[lang] = self._one([(one, value[lang]) for one, value in found], values, what)
            if len(out) == 1 and "en" in out:
                out = {"text": out["en"]}
        else:
            values = []
            out = {"text": self._one(found, values, what)}
        if values:
            return {**out, "values": values}
        return out["text"] if "text" in out else out

    def _one(self, found, values, what: str) -> str:
        """One language's words with ``{1}`` places; what fills them is added to ``values``."""
        words = ""
        for at, piece in enumerate(tagged.pieces_of(found[0][1])):
            if isinstance(piece, str):
                words += piece.replace("{", "{{").replace("}", "}}")
                continue
            some = [(one, tagged.pieces_of(value)[at]) for one, value in found]
            filled, spec = self._filling(some, piece[1], what)
            if isinstance(filled, str):
                words += filled.replace("{", "{{").replace("}", "}}")
                continue
            if filled not in values:
                values.append(filled)
            words += "{" + str(values.index(filled) + 1) + (f":{spec}" if spec else "") + "}"
        return words

    def _filling(self, some, spec: str, what: str):
        first = some[0][1][0]
        if isinstance(first, str):
            sub = Item(self.plan, self.name)
            sub.seen, sub._sites, sub._hints = [one for one, _ in some], self._sites, None
            lookup = {id(one): piece[0] for one, piece in some}
            return sub.word(lambda one: lookup[id(one)], what), ""
        samples = [Sample(self.env(one), float(piece[0]),
                          self.local(tagged.term_of(piece[0]), one)) for one, piece in some]
        filled = self.plan.number(samples, self.hints(), f"{self.name}: {what}")
        if isinstance(first, int) and not isinstance(first, bool) and spec in ("", "d"):
            spec = "d"
        return filled, spec


def _shape(value):
    """What two texts must share to be one text with places in it."""
    if value is None:
        return None
    if isinstance(value, dict):
        return tuple((lang, _shape(value[lang])) for lang in value)
    return tuple(piece if isinstance(piece, str) else ("#", piece[1], isinstance(piece[0], str))
                 for piece in tagged.pieces_of(value))
