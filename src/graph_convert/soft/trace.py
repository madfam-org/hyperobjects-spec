"""Run a garment script once for every way it can go, and join what comes back."""

from __future__ import annotations

import re
from pathlib import Path

from ..symbolic import Num, Unsupported, call
from ..trace import Choice, _Branches, _environment, _not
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
    numbered,
    raw_items,
    rounded,
    side_by_side,
    span,
)
from .standin import Line, PatternSet, Recorded, length_of, make_fc
from .text import Shown, Text, text

MOST_RUNS = 400


class _Canvas:
    """What the shared environment asks of the solid converter's canvas: nothing, here."""

    trying = 0

    def __init__(self, tracer):
        self.t = tracer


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

    def found(self, unknown, low, high, miss, within):
        return self.r.fitted(unknown, low, high, miss, within)


def _shown(t, value, conversion, spec):
    if isinstance(value, (Choice, Text)):
        return value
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


def environment(r: Recorder, settings: dict) -> dict:
    t = r.t
    base = _environment(t, _Canvas(t), settings, "")
    maths, branches, fc = base["math"], Branches(r), make_fc()
    safe = base["__builtins__"]
    exact = {"int": safe["int"], "max": safe["max"], "min": safe["min"]}

    class Int(metaclass=type(exact["int"])):
        real = int

        def __new__(cls, value=0, *more):
            out = exact["int"](value, *more)
            return Whole(t, out.e) if isinstance(out, Num) else out

    def total(items, start=0):
        items = raw_items(items)
        spans = [t_ for t_ in (r.spans_of.get(i.e.uid) if isinstance(i, Num) else None
                               for i in items) if t_]
        if len(spans) == len(items) > 2 and start == 0:
            return length_of([Line(p, q) for p, q in spans], 0.1)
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
            extra = {} if default is None else {"default": default}
            if key is not None:
                extra["key"] = key
            return exact[name](items, **extra)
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
            if value.e.hint is None and value.e.op not in ("num", "var"):
                value.e.hint = name
        elif isinstance(value, Recorded) and name not in value.names:
            value.names.append(name)
        return value

    def written(*bits):
        return text(t, [b if isinstance(b, str) else _shown(t, *b) for b in bits])

    def percent(pattern, values):
        """``"%.1f mm" % x``."""
        values, bits = list(values) if isinstance(values, tuple) else [values], []
        for plain, spec in re.findall(r"((?:[^%]|%%)*)(?:%([-+0-9.]*[a-z]))?", pattern):
            bits.append(plain.replace("%%", "%"))
            if spec:
                bits.append((values.pop(0), -1, "" if spec == "s" else spec))
        return written(*bits)

    class Str(metaclass=type(safe["str"])):
        def __new__(cls, value=""):
            out = value if isinstance(value, Text) else None
            if isinstance(value, Num) and not (
                    value.e.op == "var" and value.e.args[0] in settings["__flags__"]):
                out = written((value, -1, ""))
            return safe_str(value) if out is None else out

    safe_str = safe["str"]
    maths.dist = lambda p, q: maths.hypot(*(a - b for a, b in zip(p, q, strict=True)))
    safe.update(
        int=Int, sum=total, min=extreme("min"), max=extreme("max"), len=counted, range=span,
        round=rounded, enumerate=numbered, reversed=backwards, zip=side_by_side, list=listed,
        dict=Book, sorted=ordered, any=whether("any", True), all=whether("all", False),
        next=one_after, set=lambda items=(): set(items), tuple=lambda items=(): tuple(items),
        iter=iter, str=Str, __import__=load)
    return {**base, "fc": fc, "__named__": named, "__fork__": branches.fork,
            "__pick__": branches.pick, "__in__": branches.among, "__both__": branches.both,
            "__either__": branches.either, "__not__": branches.negate, "__text__": written, "__percent__": percent,
            "__shelf__": shelf, "__book__": book, "__pairs__": pairs, "__item__": item_of,
            "__rows__": branches.rows, "__loop__": branches.loop, "__live__": branches.live,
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
        space.pop("target_part")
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
            out, _ = _joined(r, r.t.explore(run))
            loose = r.free_in(out)
            if loose:
                r.spread_out(sorted(loose)[0])
            break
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
