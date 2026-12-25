"""Run a garment script once for every way it can go, and join what comes back."""

from __future__ import annotations

import builtins
import math
import re
from pathlib import Path
from types import SimpleNamespace

from ..symbolic import Num, Unroll, Unsupported, call
from ..trace import Choice, Flag, _Branches, _not
from .joins import Fork, Join, NoFork, choose
from .recorder import Recorder, Restart, use
from .rewrite import rewrite
from .rows import (
    Book,
    Holder,
    Many,
    Only,
    Shelf,
    Span,
    Whole,
    backwards,
    certain,
    neighbours,
    numbered,
    raw_items,
    rounded,
    side_by_side,
    span,
)
from .standin import Distance, Line, PatternSet, Recorded, length_of, make_fc
from .text import Shown, Text, Which, is_condition, text

MOST_RUNS = 400


class Entry:
    __slots__ = ("value", "live")

    def __init__(self, value, live=True):
        self.value, self.live = value, live


class Branches(_Branches):
    """What the rewritten script calls where it had an ``if``, a loop or a search."""

    def __init__(self, recorder: Recorder):
        self.r, self.t = recorder, recorder.t

    def fork(self, site, test):
        if isinstance(test, Holder):
            count = test.count() if isinstance(test, Shelf) else len(test)
            test = count > 0
        found = self.open(site, test)
        return Fork(site, found) if found is not None else NoFork(bool(test))

    def pick(self, site, test, yes, no):
        found = self.open(site, test)
        if found is None:
            return yes() if test else no()
        fork = Fork(site, found)
        for side, run in (("yes", yes), ("no", no)):
            fork.enter(side)
            fork.keep(side, "value", run())
            fork.leave()
        return fork.get("joined", "value")

    def live(self, site, when):
        return NoFork(True) if when is True else self.fork(site, when)

    def among(self, value, options):
        if isinstance(value, (Choice, Text)):
            return self.either(*((lambda o=o: value == o) for o in options))
        if isinstance(options, Shelf):
            return self.either(*((lambda o=o: o is value or o == value) for o in options))
        return value in options

    def refuse(self, test, error):
        if not isinstance(test, Num):
            if test:
                raise error()
            return
        sure = certain(test.e)
        if sure is False:
            return
        if sure or any(seen is test.e for seen, _ in self.t.taken):
            if test:
                raise error()
            return
        if self.r.free(test.e):
            self.r.spread_out(sorted(self.r.free(test.e))[0])
        when = test.e
        for held in self.r.conditions:
            when = self.t.table.make("&&", held, when)
        said = error()
        self.r.refusals.append((when, said.args[0] if said.args else "this setting"))
        self.t.mask = self.t.mask & (test.e.vals == 0)

    # ── loops ─────────────────────────────────────────────────────────────────
    def _entries(self, site, items):
        if isinstance(items, Span):
            return items.rows(site).raw
        return raw_items(items)

    def loop(self, site, items, alone):
        if not isinstance(items, (Span, Holder)):
            yield from (Entry(v) for v in items)
            return
        if alone and isinstance(items, Span):
            self.r.spread.add(site)
        for item in self._entries(site, items):
            if isinstance(item, Many):
                yield from self._many(site, item, alone)
            elif isinstance(item, Only):
                sure = certain(item.when)
                if sure is not False:
                    yield Entry(item.value, sure or Num(self.t, item.when))
            else:
                yield Entry(item)

    def _many(self, site, item, alone):
        item = self._own_counter(site, item)
        if alone:
            self.r.spread_out(item.counter)
        self.r.loops.append(item.counter)
        inner = item.value
        if isinstance(inner, Many):
            yield from self._many(site, inner, alone)
        elif isinstance(inner, Only):
            yield Entry(inner.value, Num(self.t, inner.when))
        else:
            yield Entry(inner)
        self.r.loops.remove(item.counter)

    def _own_counter(self, site, item):
        """A loop inside a loop over the same list counts for itself."""
        if item.counter not in self.r.loops:
            return item
        other = self.r.counter(Num(self.t, item.count), (site, len(self.r.loops)))
        name = other.e.args[0]
        return Many(name, item.count, self.r.swap(item.value, {item.counter: other.e}))

    def rows(self, site, items, make, test, flat):
        if not isinstance(items, (Span, Holder)):
            items = list(items)
        out = []
        for item in self._entries(site, items):
            out += self._row(site, item, make, test, flat)
        return Shelf(out)

    def _row(self, site, item, make, test, flat):
        if isinstance(item, Many):
            item = self._own_counter(site, item)
            self.r.loops.append(item.counter)
            inside = self._row(site, item.value, make, test, flat)
            self.r.loops.remove(item.counter)
            if len(inside) > 1:
                self.r.spread_out(item.counter)
            return [Many(item.counter, item.count, i) for i in inside]
        if isinstance(item, Only):
            fork = self.live(site, Num(self.t, item.when))
            if not fork.both:
                return self._row(site, item.value, make, test, flat) if fork.go else []
            fork.enter("yes")
            inside = self._row(site, item.value, make, test, flat)
            fork.leave()
            fork.enter("no")
            fork.leave()
            return [self._only(item.when, i) for i in inside]
        if test is None:
            made = make(item)
            return raw_items(made) if flat else [made]
        when = test(item)
        fork = self.live(site, when if isinstance(when, Num) else bool(when))
        if not fork.go:
            return []
        fork.enter("yes")
        made = make(item)
        fork.leave()
        fork.enter("no")
        fork.leave()
        made = raw_items(made) if flat else [made]
        return [self._only(when.e, i) for i in made] if fork.both else made

    def _only(self, when, item):
        if isinstance(item, Many):
            return Many(item.counter, item.count, self._only(when, item.value))
        if isinstance(item, Only):
            return Only(self.t.table.make("&&", when, item.when), item.value)
        return Only(when, item)

    # ── searches ──────────────────────────────────────────────────────────────
    def seek(self, low, high):
        return self.r.unknown(low, high)

    def found(self, unknown, low, high, miss, within, narrowed):
        return self.r.fitted(unknown, low, high, miss, within, narrowed)


def _shown(t, value, conversion, spec, flags=()):
    if isinstance(value, (Choice, Text)):
        return value
    if isinstance(value, Num) and not spec and not isinstance(value, Whole) \
            and is_condition(value.e, flags):
        return Text(t, [Which(value.e, "True", "False")])
    if not isinstance(value, Num):
        value = {-1: lambda v: v, 114: repr, 115: str}[conversion](value)
        return format(value, spec)
    if spec.startswith(".") and spec.endswith("f") and spec[1:-1].isdigit():
        return Shown(value.e, int(spec[1:-1]))
    if spec == "d" or (spec == "" and isinstance(value, Whole)):
        return Shown(value.e, "whole")
    if spec == "":
        return Shown(value.e, "plain")
    raise Unsupported(f"a number written as {spec!r}")


class _Kind(type):
    """A builtin type whose instances may also be formulas or texts with settings in them."""

    def __instancecheck__(cls, value):
        return isinstance(value, cls.kinds)


def _mathematics(t) -> SimpleNamespace:
    """``math``, for numbers and formulas alike."""
    out = SimpleNamespace(**{k: getattr(math, k) for k in dir(math) if not k.startswith("_")})

    def wrap(name):
        real = getattr(math, name)

        def run(*args):
            return call(t, name, *args) if any(isinstance(a, Num) for a in args) else real(*args)
        return run

    for name in ("sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "exp", "log",
                 "pow"):
        setattr(out, name, wrap(name))
    for name in ("floor", "ceil"):
        real = wrap(name)
        setattr(out, name, lambda v, f=real: Whole(t, f(v).e) if isinstance(v, Num) else f(v))
    turn = math.pi / 180
    out.fabs = abs
    out.radians = lambda v: v * turn if isinstance(v, Num) else math.radians(v)
    out.degrees = lambda v: v * (180 / math.pi) if isinstance(v, Num) else math.degrees(v)
    out.isfinite = lambda v: True if isinstance(v, Num) else math.isfinite(v)

    def hypot(*args):
        if not any(isinstance(a, Num) for a in args):
            return math.hypot(*args)
        return call(t, "hypot", *args) if len(args) == 2 else call(
            t, "sqrt", sum(a * a for a in args))

    out.hypot = hypot
    out.dist = lambda p, q: hypot(*(a - b for a, b in zip(p, q, strict=True)))
    return out


def environment(r: Recorder, settings: dict) -> dict:
    t = r.t
    maths, branches, fc = _mathematics(t), Branches(r), make_fc()
    flags = r.flags = settings["__flags__"]

    class Float(metaclass=_Kind):
        kinds = (float, Num)

        def __new__(cls, value=0.0):
            if isinstance(value, Choice):
                return value.amount()
            return Num(t, value.e) if isinstance(value, Num) else float(value)

    class Int(metaclass=_Kind):
        kinds = (int, Num)

        def __new__(cls, value=0, *base):
            if isinstance(value, Choice):
                value = value.amount()
            if not isinstance(value, Num):
                return int(value, *base)
            if value.is_integer():
                return Whole(t, value.e)
            if (value.e.vals[t.mask] >= 0).all():
                return Whole(t, call(t, "floor", value).e)
            raise Unsupported("int() of a setting that can be negative")

    class Bool(metaclass=_Kind):
        kinds = (bool, Num)

        def __new__(cls, value=False):
            if not isinstance(value, Num):
                return bool(value)
            return Num(t, value.e) if is_condition(value.e, flags) else value != 0

    class Str(metaclass=_Kind):
        kinds = (str, Text, Choice)

        def __new__(cls, value=""):
            if isinstance(value, Num):
                if value.e.op == "var" and value.e.args[0] in flags:
                    return Flag(t, value.e, ["False", "True"])
                return written((value, -1, ""))
            return value if isinstance(value, (Text, Choice)) else str(value)

    def between(item):
        """The line a distance was measured along."""
        if isinstance(item, Many):
            line = between(item.value)
            return line and Many(item.counter, item.count, line)
        return Line(*item.ends) if isinstance(item, Distance) else None

    def total(items, start=0):
        items = raw_items(items)
        spans = [between(i) for i in items]
        if spans and all(spans) and start == 0 and (
                len(spans) > 2 or isinstance(items[0], Many)):
            return length_of(spans, 0.1)
        for item in items:
            if isinstance(item, Many):
                inner = item.value
                if isinstance(inner, (Only, Many)) or r.free_in(inner) & {item.counter}:
                    r.spread_out(item.counter)
                item = inner * Num(t, item.count)
            elif isinstance(item, Only):
                nothing = 0 if isinstance(item.value, (int, Whole)) else 0.0
                item = choose([(Num(t, item.when), item.value), (None, nothing)])
            start = start + item
        return start

    def extreme(name):
        def pick(*args, key=None, default=None):
            items = raw_items(args[0]) if len(args) == 1 else list(args)
            if any(isinstance(i, (Only, Many)) for i in items):
                items = list(Shelf(items))
            if key is not None or not any(isinstance(i, Num) for i in items):
                extra = {} if default is None else {"default": default}
                return getattr(builtins, name)(items, key=key, **extra)
            out = items[0]
            for item in items[1:]:
                made = call(t, name, out, item)
                out = Whole(t, made.e) if all(isinstance(v, (int, Whole))
                                              for v in (out, item)) else made
            return out
        return pick

    def whether(name, stops):
        def ask(items):
            parts = []
            for item in raw_items(items):
                if isinstance(item, Many):
                    r.spread_out(item.counter)
                if isinstance(item, Only):
                    here, value = Num(t, item.when), item.value
                    parts.append(lambda h=here, v=value: branches.both(lambda: h, lambda: v)
                                 if stops else branches.either(lambda: _not(t, h), lambda: v))
                else:
                    parts.append(lambda v=item: v)
            if not parts:
                return not stops
            out = branches._logic(parts, "||" if stops else "&&", stops)
            return out if isinstance(out, Num) else bool(out)
        return ask

    def counted(value):
        if isinstance(value, Shelf):
            return value.count()
        if isinstance(value, Span):
            return Whole(t, call(t, "max", value.count, 0).e)
        return len(value)

    def listed(items=()):
        return Shelf(items)

    def one_after(items, *default):
        for item in items if not isinstance(items, Shelf) else iter(items):
            return item
        if default:
            return default[0]
        raise StopIteration

    def shelf(*parts):
        out = []
        for many, value in parts:
            out += raw_items(value) if many else [value]
        return Shelf(out)

    def book(*pairs):
        out = {}
        for key, value in pairs:
            if key is None:
                out.update(value.raw if isinstance(value, Book) else value)
            else:
                out[key] = value
        return Book(out)

    def pairs(rows):
        out = {}
        for item in raw_items(rows):
            if isinstance(item, Many):
                r.spread_out(item.counter)
            if isinstance(item, Only):
                out[item.value[0]] = Only(item.when, item.value[1])
            else:
                out[item[0]] = item[1]
        return Book(out)

    def item_of(value, at):
        if isinstance(value, dict) and isinstance(at, Choice):
            value = Book(value)
        if isinstance(value, (tuple, str)) and isinstance(at, Num):
            value = Shelf(value)
        if isinstance(at, slice) and not isinstance(value, Shelf):
            at = slice(*(p.concrete() if isinstance(p, Num) else p
                         for p in (at.start, at.stop, at.step)))
        return value[at]

    def ordered(items, key=None, reverse=False):
        items = list(items)
        found = [key(i) if key else i for i in items]
        if any(isinstance(k, Num) for k in found):
            raise Unsupported("sorting by a setting")
        return Shelf(sorted(items, key=key, reverse=reverse))

    def load(name, *_, **__):
        if name in ("math", "fc"):
            return maths if name == "math" else fc
        if name == "__future__":
            return __import__(name, fromlist=["*"])
        raise Unsupported(f"import {name}")

    def named(name, value):
        name = name.strip("_")
        if isinstance(value, Num):
            if value.e.hint is None and value.e.op not in ("num", "var") and not value.e.loops:
                value.e.hint = name
        elif isinstance(value, Recorded) and name not in value.names:
            value.names.append(name)
        return value

    def written(*bits):
        return text(t, [b if isinstance(b, str) else _shown(t, *b, flags) for b in bits])

    def percent(pattern, values):
        """``"%.1f mm" % x``."""
        values, bits = list(values) if isinstance(values, tuple) else [values], []
        for plain, spec in re.findall(r"((?:[^%]|%%)*)(?:%([-+0-9.]*[a-z]))?", pattern):
            bits.append(plain.replace("%%", "%"))
            if spec:
                bits.append((values.pop(0), -1, "" if spec == "s" else spec))
        return written(*bits)

    safe = {k: getattr(builtins, k) for k in (
        "abs", "divmod", "filter", "frozenset", "isinstance", "map", "pow", "repr", "slice",
        "Exception", "ValueError", "TypeError", "KeyError", "IndexError", "ZeroDivisionError",
        "ArithmeticError", "NameError", "RuntimeError", "AssertionError", "AttributeError",
        "StopIteration", "UnboundLocalError", "True", "False", "None")}
    safe.update(
        float=Float, bool=Bool, print=lambda *_, **__: None, int=Int, sum=total,
        min=extreme("min"), max=extreme("max"), len=counted, range=span,
        round=rounded, enumerate=numbered, reversed=backwards, zip=side_by_side, list=listed,
        dict=Book, sorted=ordered, any=whether("any", True), all=whether("all", False),
        next=one_after, set=lambda items=(): set(items), tuple=lambda items=(): tuple(items),
        iter=iter, str=Str, __import__=load)
    return {"__builtins__": safe, "__name__": "__cartridge__", "math": maths, **settings,
            "fc": fc, "__named__": named, "__fork__": branches.fork,
            "__pick__": branches.pick, "__in__": branches.among, "__both__": branches.both,
            "__either__": branches.either, "__not__": branches.negate,
            "__text__": written, "__percent__": percent,
            "__shelf__": shelf, "__book__": book, "__pairs__": pairs, "__item__": item_of,
            "__rows__": branches.rows, "__loop__": branches.loop,
            "__links__": lambda site, items: neighbours(items, site), "__live__": branches.live,
            "__refuse__": branches.refuse, "__seek__": branches.seek, "__found__": branches.found}


def settings_of(r: Recorder, manifest: dict, samples: list[dict]) -> tuple[dict, dict]:
    """The script's globals as symbols, and what the graph must declare for each."""
    from ..trace import settings_of as solid

    kept = {**manifest, "parameters": [p for p in manifest.get("parameters") or []
                                       if p["id"] != "target_piece"]}
    out, declared = solid(r.t, kept, samples)
    for name, value in out.items():
        if isinstance(value, Num) and name not in out["__flags__"] and all(
                isinstance(s[name], int) for s in samples):
            out[name] = Whole(r.t, value.e)
    return out, declared


def compile_script(path: Path):
    return rewrite(path.read_text(encoding="utf-8"), str(path))


def _joined(r: Recorder, tree):
    if tree[0] == "leaf":
        return tree[1], tree[2]
    _, condition, yes, no = tree
    (a, am), (b, bm) = _joined(r, yes), _joined(r, no)
    mask = am | bm
    join = Join(condition, am, bm, final=True)
    for lost, kept, side in ((a, b, True), (b, a, False)):
        if isinstance(lost, str):
            if isinstance(kept, str):
                return kept, mask
            kept.refusals = [(join.both(None, side), lost),
                             *((join.both(e, not side), s) for e, s in kept.refusals)]
            return kept, mask
    return join(a, b), mask


def trace(code, r: Recorder, settings: dict, mode: str | None = None) -> PatternSet:
    """The whole pattern the script drafts, with every number in it a formula."""
    use(r)

    def run():
        r.begin()
        space = environment(r, settings)
        if mode is not None:
            space["target_piece"] = mode
        try:
            exec(code, space)  # noqa: S102 - the commons' own source, with no I/O
        except RecursionError as exc:
            raise Unsupported("a formula nested too deep") from exc
        except Exception as exc:  # noqa: BLE001 - the script refusing a setting
            if r.sides:
                r.t.unjoined.update(f.site for f in r.sides)
                raise Restart from exc
            if isinstance(exc, (AttributeError, TypeError)):
                raise Unsupported(f"{type(exc).__name__}: {exc}"[:200]) from exc
            said = exc.args[0] if exc.args and isinstance(exc.args[0], str) else "this setting"
            return f"{type(exc).__name__}: {said}"
        found = space.get("result")
        if not isinstance(found, PatternSet):
            return "no result"
        found.refusals = list(r.refusals)
        return found

    for _ in range(MOST_RUNS):
        try:
            r.begin_again()
            ways = r.t.explore(run)
            r.finish()
            out, _ = _joined(r, ways)
            loose = r.free_in(out) | {p.counter for p in out.pieces.raw if isinstance(p, Many)} \
                if isinstance(out, PatternSet) else ()
            if loose:
                r.spread_out(sorted(loose)[0])
            break
        except Restart:
            continue
        except Unroll as exc:
            try:
                for counter in sorted(exc.loops):
                    r.spread_out(counter)
            except Restart:
                continue
        except LookupError as exc:
            raise Unsupported(f"two patterns that cannot be joined: {exc}") from exc
    else:
        raise Unsupported("branches that cannot be joined")
    if isinstance(out, str):
        raise Unsupported(f"the script failed on every branch ({out[:120]})")
    return out


__all__ = ["compile_script", "environment", "settings_of", "trace"]
