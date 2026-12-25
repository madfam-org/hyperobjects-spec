"""Lists and dictionaries whose length depends on a setting.

A list holds plain things, and two kinds of thing that a setting decides: an :class:`Only`
(there when its condition holds) and a :class:`Many` (one thing standing for ``count`` copies,
written in terms of a counter). Loops over them run once for each entry, not for each copy.
"""

from __future__ import annotations

from ..symbolic import Expr, Num, Unsupported, call
from .recorder import Recorder, Restart, now


class Only:
    __slots__ = ("when", "value")

    def __init__(self, when: Expr, value):
        self.when, self.value = when, value

    def parts(self):
        return self.when, self.value


class Many:
    __slots__ = ("counter", "count", "value")

    def __init__(self, counter: str, count: Expr, value):
        self.counter, self.count, self.value = counter, count, value

    def parts(self):
        return self.count, self.value


class Whole(Num):
    """A whole number: it is written ``6``, where another is written ``6.0``."""

    __slots__ = ()


def _whole(op):
    real = getattr(Num, op)

    def method(self, *others):
        out = real(self, *others)
        if isinstance(out, Num) and all(isinstance(o, (int, Whole)) for o in others):
            return Whole(out.t, out.e)
        return out
    return method


for _op in ("add", "radd", "sub", "rsub", "mul", "rmul", "mod", "rmod", "floordiv", "rfloordiv",
            "neg", "abs"):
    setattr(Whole, f"__{_op}__", _whole(f"__{_op}__"))


class Rounded(Num):
    """``round(x, 1)``: a formula like any other, that remembers how it was asked for."""

    __slots__ = ("source", "digits")

    def __init__(self, value: Num, digits: int):
        super().__init__(value.t, value.e)


def rounded(value, digits=None):
    if not isinstance(value, Num):
        return round(value, digits) if digits is not None else round(value)
    if not digits:
        out = call(value.t, "round", value)
        return Whole(value.t, out.e) if digits is None else out
    out = Rounded(round(value, digits), digits)
    out.source, out.digits = value.e, digits
    return out


class Holder:
    """A list or a dictionary. It tells the recorder before it changes."""

    __slots__ = ("raw", "depth", "serial", "fork")

    def __init__(self, raw):
        self.raw, self.depth, self.serial = raw, len(now().loops), now().tick()
        #: The branch this is one of two lists by, as long as it was not copied.
        self.fork = None

    def state(self):
        return self.raw.copy()

    def restore(self, state):
        self.raw = state

    def parts(self):
        return tuple(self.raw) if isinstance(self.raw, list) else tuple(self.raw.values())

    def _change(self):
        if self.fork is not None:
            now().t.unjoined.add(self.fork)
            raise Restart
        now().changing(self)


def certain(when: Expr):
    """True, False, or None when it depends on the setting."""
    truth = when.vals[now().t.mask] != 0
    return True if truth.all() else None if truth.any() else False


class Shelf(Holder):
    __slots__ = ()

    def __init__(self, items=()):
        super().__init__(raw_items(items))

    # ── reading ───────────────────────────────────────────────────────────────
    def each(self, change) -> Shelf:
        """A list of the same length with every entry changed."""
        def one(item):
            if isinstance(item, Only):
                return Only(item.when, one(item.value))
            if isinstance(item, Many):
                return Many(item.counter, item.count, one(item.value))
            return change(item)
        return Shelf([one(i) for i in self.raw])

    def __iter__(self):
        for item in list(self.raw):
            if isinstance(item, Many):
                now().spread_out(item.counter)
            if isinstance(item, Only):
                if not Num(now().t, item.when):
                    continue
                item = item.value
            yield item

    def count(self):
        r, total, more = now(), 0, None
        for item in self.raw:
            if isinstance(item, Only):
                sure = certain(item.when)
                if sure is None:
                    one = Num(r.t, item.when)
                    more = one if more is None else more + one
                else:
                    total += sure
            elif isinstance(item, Many):
                if isinstance(item.value, (Only, Many)):
                    r.spread_out(item.counter)
                more = Num(r.t, item.count) if more is None else more + Num(r.t, item.count)
            else:
                total += 1
        return total if more is None else Whole(r.t, (more + total).e)

    def __len__(self):
        count = self.count()
        return count.concrete() if isinstance(count, Num) else count

    def __bool__(self):
        count = self.count()
        return bool(count > 0)

    def __contains__(self, wanted):
        return any(item is wanted or bool(item == wanted) for item in self)

    def plain(self) -> bool:
        return not any(isinstance(i, (Only, Many)) for i in self.raw)

    def __getitem__(self, at):
        if isinstance(at, slice):
            return self._part(at)
        if isinstance(at, Num) and len({*at.e.vals[at.t.mask]}) > 1:
            return self._at(at)
        at = at.concrete() if isinstance(at, Num) else at
        if self.plain():
            return self.raw[at]
        ends = self.raw if at >= 0 else self.raw[::-1]
        step = at if at >= 0 else -1 - at
        for item in ends:
            if isinstance(item, Only) and certain(item.when) is not True:
                break
            if isinstance(item, Many):
                r, there = now(), item.count.vals[now().t.mask]
                if len({*there}) == 1 and step >= there[0]:
                    step -= int(there[0])  # it is further on than these
                    continue
                if (there <= step).any():
                    break
                place = r.t.table.num(step) if at >= 0 \
                    else (Num(r.t, item.count) - (step + 1)).e
                return r.swap(item.value, {item.counter: place})
            if step == 0:
                return item.value if isinstance(item, Only) else item
            step -= 1
        return list(self)[at]

    def _from_the_start(self) -> bool:
        """Whether an entry is only ever there when all before it are, so that its place in
        the list is its number."""
        there = now().t.mask
        for item in self.raw:
            if isinstance(item, Many):
                return False
            here = there & (item.when.vals != 0) if isinstance(item, Only) else now().t.mask
            if (here & ~there).any():
                return False
            there = here
        return True

    def _at(self, at: Num):
        r = now()
        if len(self.raw) == 1 and isinstance(self.raw[0], Many):
            return r.swap(self.raw[0].value, {self.raw[0].counter: at.e})
        if not self._from_the_start() or len(self.raw) > 12:
            for name in r.free(at.e):
                r.spread_out(name)
            return self[at.concrete()]
        from .joins import choose

        wanted = [k for k in range(len(self.raw)) if (at.e.vals[at.t.mask] == k).any()]
        if not wanted:
            raise IndexError("list index out of range")
        return choose([(at == k, i.value if isinstance(i := self.raw[k], Only) else i)
                       for k in wanted])

    def _part(self, at):
        start, stop, step = (v.concrete() if isinstance(v, Num) else v
                             for v in (at.start, at.stop, at.step))
        if self.plain():
            return Shelf(self.raw[start:stop:step])
        r, every = now(), 1 if step is None else step
        if len(self.raw) == 1 and isinstance(self.raw[0], Many) and every > 0 \
                and (start or 0) >= 0 and (stop is None or stop < 0):
            item, first = self.raw[0], start or 0
            count = Num(r.t, item.count) - (first - (stop or 0))
            if every > 1:
                count = Whole(r.t, call(r.t, "ceil", count / every).e)
            new = r.counter(count, r.locals[item.counter]["site"])
            return Shelf([Many(new.e.args[0], count.e,
                               r.swap(item.value, {item.counter: (new * every + first).e}))])
        for item in self.raw:
            if isinstance(item, Many):
                r.spread_out(item.counter)
        return Shelf(list(self)[start:stop:step])

    def index(self, wanted):
        return list(self).index(wanted)

    def copy(self):
        return Shelf(self)

    def __add__(self, other):
        return Shelf([*self.raw, *raw_items(other)])

    def __radd__(self, other):
        return Shelf([*raw_items(other), *self.raw])

    def __mul__(self, times):
        return Shelf(self.raw * times)

    # ── changing ──────────────────────────────────────────────────────────────
    def _repeated(self, items):
        """What a loop run once adds, it adds for every round."""
        r = now()
        for counter in reversed(r.loops[self.depth:]):
            items = [Many(counter, r.locals[counter]["count"], i) for i in items]
        return items

    def append(self, item):
        self._change()
        loops = now().loops
        if len(loops) > self.depth and not getattr(type(item), "any_order", False) and any(
                isinstance(i, Many) and i.counter == loops[-1] for i in self.raw):
            now().spread_out(loops[-1])  # one of each in turn, not all of one and then the other
        self.raw += self._repeated([item])

    def extend(self, items):
        items = raw_items(items)
        self._change()
        if len(items) > 1 and len(now().loops) > self.depth:
            now().spread_out(now().loops[-1])  # the copies would come out in another order
        self.raw += self._repeated(items)

    def __iadd__(self, items):
        self.extend(items)
        return self

    def _alone(self):
        self._change()
        if len(now().loops) > self.depth:
            now().spread_out(now().loops[-1])

    def insert(self, at, item):
        self._alone()
        self.raw.insert(at, item)

    def __setitem__(self, at, item):
        self._alone()
        self.raw[at.concrete() if isinstance(at, Num) else at] = item

    def pop(self, at=-1):
        self._alone()
        if not self.plain():
            self.raw = list(self)
        return self.raw.pop(at)

    def remove(self, item):
        self._alone()
        self.raw = list(self)
        self.raw.remove(item)

    def clear(self):
        self._alone()
        self.raw = []

    def reverse(self):
        self._alone()
        self.raw = backwards(self).raw

    def sort(self, key=None, reverse=False):
        self._alone()
        self.raw = sorted(self, key=key, reverse=reverse)

    def __eq__(self, other):
        return isinstance(other, Shelf) and self.raw == other.raw

    __hash__ = None


def raw_items(items) -> list:
    if isinstance(items, Shelf):
        return list(items.raw)
    if isinstance(items, Span):
        return items.rows().raw
    if isinstance(items, Book):
        return list(items.raw)
    return list(items)


class Book(Holder):
    __slots__ = ()

    def __init__(self, items=(), **more):
        raw = dict(items.raw) if isinstance(items, Book) else dict(items)
        super().__init__({**raw, **more})

    @staticmethod
    def fromkeys(keys, value=None):
        return Book({k: value for k in keys})

    def _there(self, key):
        item = self.raw[key]
        if isinstance(item, Only):
            if not Num(now().t, item.when):
                raise KeyError(key)
            return item.value
        return item

    def __getitem__(self, key):
        from ..trace import Choice

        if isinstance(key, Choice):
            return self._picked(key, None)
        return self._there(key)

    def _picked(self, choice, default):
        from .joins import choose

        words = [w for i, w in enumerate(choice.words)
                 if (choice.e.vals[choice.t.mask] == i).any()]
        if default is None and any(w not in self.raw for w in words):
            return self._there(choice.word())
        return choose([(choice == w, self._there(w) if w in self.raw else default)
                       for w in words])

    def get(self, key, default=None):
        from ..trace import Choice

        if isinstance(key, Choice):
            return self._picked(key, default)
        return self._there(key) if key in self else default

    def __contains__(self, key):
        if key not in self.raw:
            return False
        item = self.raw[key]
        return bool(Num(now().t, item.when)) if isinstance(item, Only) else True

    def __iter__(self):
        return (k for k in list(self.raw) if k in self)

    def __len__(self):
        return sum(1 for _ in self)

    def __bool__(self):
        return len(self) > 0

    def keys(self):
        return Shelf(iter(self))

    def values(self):
        return Shelf(self.raw.values())

    def items(self):
        return Shelf(Only(v.when, (k, v.value)) if isinstance(v, Only) else (k, v)
                     for k, v in self.raw.items())

    def copy(self):
        return Book(self)

    def __setitem__(self, key, value):
        self._change()
        r = now()
        if len(r.loops) > self.depth:
            r.spread_out(r.loops[-1])
        self.raw[key] = value

    def __delitem__(self, key):
        self._change()
        del self.raw[key]

    def setdefault(self, key, value):
        if key not in self:
            self[key] = value
        return self[key]

    def pop(self, key, *default):
        if key not in self and default:
            return default[0]
        value = self[key]
        del self[key]
        return value

    def update(self, other=(), **more):
        for key, value in {**(other.raw if isinstance(other, Book) else dict(other)),
                           **more}.items():
            self[key] = value

    def __eq__(self, other):
        return isinstance(other, Book) and self.raw == other.raw

    __hash__ = None


class Span:
    """``range()`` with a setting in it."""

    def __init__(self, start, count: Num, step=1):
        self.start, self.count, self.step, self.known = start, count, step, None

    def at(self, i):
        return self.start + i * self.step

    def rows(self, site=None) -> Shelf:
        """Once, with a counter; or, where that did not work, one entry for each round."""
        r = now()
        if site is None:
            site = self.known = self.known or ("span", r.serial_of(self))
        if site not in r.spread:
            count = call(r.t, "max", self.count, 0) if self.count.e.op != "num" else self.count
            i = r.counter(count, site)
            return Shelf([Many(i.e.args[0], count.e, self.at(Whole(r.t, i.e)))])
        vals = self.count.e.vals[r.t.mask]
        if len(vals) and vals.max() > (60 if self.count.e.op != "num" else 200):
            raise Unsupported("a count that can pass 60")
        out = []
        for i in range(int(vals.max()) if len(vals) else 0):
            here = self.count > i
            sure = certain(here.e)
            if sure is not False:
                out.append(self.at(i) if sure else Only(here.e, self.at(i)))
        return Shelf(out)


#: A loop of this many rounds or more is kept as one repeated thing.
FEW = 5


def span(*args):
    if not any(isinstance(a, Num) for a in args):
        plain = range(*args)
        return plain if len(plain) < FEW else Span(plain.start, now().num(len(plain)), plain.step)
    start, stop, step = (0, args[0], 1) if len(args) == 1 else (*args, 1)[:3]
    if isinstance(step, Num):
        step = step.concrete()
    r = now()
    count = r.num(stop) - start if step == 1 else call(
        r.t, "ceil", (r.num(stop) - start) / step)
    if len({*count.e.vals[r.t.mask]}) == 1:
        rounds = int(count.e.vals[r.t.mask][0])
        if rounds >= FEW:
            return Span(start, r.num(rounds), step)
        if not isinstance(start, Num):
            return range(start, start + rounds * step, step)
    return Span(start, count, step)


def backwards(items) -> Shelf:
    r = now()
    out = []
    for item in reversed(raw_items(items)):
        if isinstance(item, Many):
            last = Num(r.t, item.count) - 1 - r.variable_named(item.counter)
            item = Many(item.counter, item.count, r.swap(item.value, {item.counter: last.e}))
        out.append(item)
    return Shelf(out)


def numbered(items, start=0) -> Shelf:
    """``enumerate``."""
    r, at, out = now(), start, []
    for item in raw_items(items):
        if isinstance(item, Only):
            out.append(Only(item.when, (at, item.value)))
            at = Whole(r.t, (at + Num(r.t, item.when)).e)
        elif isinstance(item, Many):
            if isinstance(item.value, (Only, Many)):
                r.spread_out(item.counter)
            i = Whole(r.t, r.variable_named(item.counter).e)
            out.append(Many(item.counter, item.count, (at + i, item.value)))
            at = Whole(r.t, (at + Num(r.t, item.count)).e)
        else:
            out.append((at, item))
            at = at + 1
    return Shelf(out)


def neighbours(items, site) -> Shelf:
    """Each entry with the one after it: how the points of a line become its segments."""
    from .standin import OnWalk, Walk

    if isinstance(items, Walk):
        return Shelf([(OnWalk(items), OnWalk(items))])
    r, out, before = now(), [], None
    for item in raw_items(items):
        if isinstance(item, Only):
            sure = certain(item.when)
            if sure is None:
                sure = bool(Num(r.t, item.when))
            if not sure:
                continue
            item = item.value
        if isinstance(item, Many):
            if isinstance(item.value, (Only, Many)):
                r.spread_out(item.counter)
            count, zero = Num(r.t, item.count), r.t.table.num(0)
            if (count.e.vals[r.t.mask] < 1).any():
                r.spread_out(item.counter)
            if before is not None:
                out.append((before[0], r.swap(item.value, {item.counter: zero})))
            before = (r.swap(item.value, {item.counter: (count - 1).e}),)
            fewer = count - 1
            i = r.counter(fewer, (site, len(out)))
            out.append(Many(i.e.args[0], fewer.e, (
                r.swap(item.value, {item.counter: i.e}),
                r.swap(item.value, {item.counter: (i + 1).e}))))
        else:
            if before is not None:
                out.append((before[0], item))
            before = (item,)
    return Shelf(out)


def side_by_side(*lists, strict=False) -> Shelf:
    """``zip``."""
    r, lists = now(), [raw_items(x) for x in lists]
    if all(len(x) == 1 and isinstance(x[0], Many) for x in lists):
        first = lists[0][0]
        if all(x[0].count is first.count for x in lists):
            i = r.variable_named(first.counter).e
            return Shelf([Many(first.counter, first.count, tuple(
                r.swap(x[0].value, {x[0].counter: i}) for x in lists))])
    for x in lists:
        for item in x:
            if isinstance(item, Many):
                r.spread_out(item.counter)
    return Shelf(zip(*(Shelf(x) for x in lists), strict=False))


__all__ = ["Book", "Holder", "Many", "Only", "Recorder", "Shelf", "Span", "Whole", "Rounded",
           "backwards", "certain", "neighbours", "numbered", "raw_items", "rounded",
           "side_by_side", "span"]
