"""A graph of the sheet pack from many runs of one script: its nodes, one kind after another."""

from __future__ import annotations

from collections import Counter, OrderedDict

import pliego

from . import fit, tagged, terms, tracing
from .emit import Emit
from .fit import Gap, Sample
from .lay import Item, Seen, _shape
from .record import Between, plain
from .terms import num, var

LOOPS = ("i", "j", "k")
_LINES = ("crease", "valley", "mountain", "path", "score", "bend", "perforate", "cut", "halfcut")
_NODES = {"V": "valley_fold", "M": "mountain_fold", "C": "cut"}
_JOINS = {"glue": "glue", "pivot": "brad", "string": "string", "pin": "pin", "slider": "slider"}
_MOTIONS = {"hinge": "hinge", "slide": "slide", "rotate": "wheel", "leaf": "page",
            "translate": "lift"}
_NOT_YET = ("stacks", "pieces", "dielines", "finishes", "artwork", "face_orders", "stocks",
            "pages")


class Plan:
    """What the runs have in common, and the graph as it is put together."""

    def __init__(self, traces, manifest: dict, mode: str, refused=()):
        self.refused = refused
        self.traces, self.manifest, self.mode = traces, manifest, mode
        self.options = {}
        for spec in manifest["parameters"]:
            known = tagged.OPTIONS.get(spec["id"])
            if known and len({t.spaces.get(spec["id"]) for t in traces}) > 1:
                self.options[spec["id"]] = len(known)
            elif spec["id"] in tracing.BOOLEANS:
                self.options[spec["id"]] = 2
        self.envs: dict = {}
        self.gaps: list[str] = []
        #: Loops walked turn by turn, so that every turn is a thing of its own in the graph.
        self.apart: set[str] = set()
        widths = Counter()
        for trace in traces[:12]:
            for _, count in trace.run.loops.values():
                if count is not None and not terms.leaves(count, "loop") and count.size < 12:
                    widths[count] += 1
        self.widths = [term for term, _ in widths.most_common(12)
                       if terms.known(term) not in (0.0, 1.0)]
        self.graph = Emit(self)
        self._looped: dict = {}
        #: The tests outside every loop, which are the same for everything in the graph.
        self.tests = {test: None for trace in traces for test in trace.run.tests
                      if not terms.leaves(test, "loop") and test.op != "num" and test.size < 60}

    def looped(self, trace) -> list:
        """The tests a run made inside loops, one for each kind, and which loops they read."""
        if id(trace) not in self._looped:
            found: dict = {}
            for test in trace.run.tests:
                leaves = terms.leaves(test, "loop")
                if leaves and test.size < 60:
                    turnless = terms.replace(test, lambda t: terms.loop(t.args[0], 0)
                                             if t.op == "loop" else None)
                    found.setdefault(turnless, frozenset(leaf.args[0] for leaf in leaves))
            self._looped[id(trace)] = list(found.items())
        return self._looped[id(trace)]

    def env(self, trace) -> dict:
        if id(trace) not in self.envs:
            self.envs[id(trace)] = trace.env()
        return self.envs[id(trace)]

    def number(self, samples, hints, what: str):
        """A fitted formula; a gap is noted and its first value stands in for it."""
        try:
            return fit.number(samples, hints)
        except Gap as gap:
            self.gap(what, gap)
            return num(samples[0].value)

    def gap(self, what: str, why="") -> None:
        some = ""
        if isinstance(why, Gap) and why.samples:
            values = [one.value for one in why.samples]
            some = f" ({len(set(values))} values, such as {[round(v, 6) for v in values[:4]]})"
        self.gaps.append(f"{what}: {why}{some}")

    # ── the whole graph ───────────────────────────────────────────────────────

    def build(self) -> dict:
        for name in _NOT_YET:
            if any(getattr(trace.model, name, None) for trace in self.traces):
                self.gap(f"the model's {name}", "the pack has no node for these yet")
        self.sheets()
        self.refusals()
        for sheet in self.panels:
            self.lines(sheet)
        self.assembled()
        for kind in ("joins", "mechanisms", "controls"):
            self.parts(kind)
        self.pose("initial", None)
        self.steps()
        names = OrderedDict((name, None) for trace in self.traces for name in trace.model.targets)
        for name in names:
            self.pose("targets", name)
        self.finish()
        return self.graph.document()

    # ── one by one ────────────────────────────────────────────────────────────

    def key(self, made) -> tuple:
        """What makes two things of two runs the same thing: the place, and the turn of every
        loop that is walked one by one."""
        kind, path, sites, which = made.key
        turns = dict(made.turns)
        return kind, path, tuple((site, turns[site]) if site in self.apart else site
                                 for site in sites), which

    def split(self, mades, say) -> None:
        """Walk a loop one by one where it always turns as often and says other words each time.

        ``mades`` are (trace, made) of one kind. A script that lists its folds in a table and
        draws them in a loop means that many different folds, not one fold many times."""
        by: dict = {}
        for trace, made in mades:
            by.setdefault(self.key(made), []).append((trace, made))
        for some in by.values():
            for site, _ in some[0][1].turns:
                if site in self.apart or not self._steady(site):
                    continue
                said: dict = {}
                for _, made in some:
                    said.setdefault(dict(made.turns)[site], set()).add(_shape(say(made.thing)))
                if len(said) > 1 and len({frozenset(words) for words in said.values()}) > 1:
                    self.apart.add(site)

    def _steady(self, site: str, most: int = 40) -> bool:
        """Whether a loop turns as often in every run, and not very often."""
        counts = {entry[0] for trace in self.traces
                  for (where, _), entry in trace.run.loops.items() if where == site}
        return len(counts) == 1 and 1 < max(counts) <= most

    def loose(self, items) -> bool:
        """Walk every steady loop of these items one by one; False where there is none left."""
        sites = {site for item in items for one in item.seen if one.made
                 for site, _ in one.made.turns
                 if site not in self.apart and self._steady(site)}
        self.apart |= sites
        return bool(sites)

    # ── sheets ────────────────────────────────────────────────────────────────

    def grouped(self, things, kind: str) -> list[Item]:
        """Items for the things of a list, one for each place of the script that made them."""
        if kind in ("sheet", "step"):
            self.split([(trace, trace.made[id(thing)]) for trace in self.traces
                        for thing in things(trace) if id(thing) in trace.made],
                       lambda thing: thing.label)
        by_name = kind == "step" and self._own_names(things)
        groups: OrderedDict = OrderedDict()
        order, single = {}, True
        for trace in self.traces:
            at: Counter = Counter()
            for place, thing in enumerate(things(trace)):
                made = trace.made.get(id(thing))
                key = self.key(made) if made else (kind, "by hand", place)
                if by_name:
                    key = (kind, "named", plain(thing.id))
                if key not in groups:
                    groups[key] = Item(self, f"{kind} {len(groups) + 1}")
                    groups[key].key = key
                seen = Seen(trace, {}, dict(made.turns) if made else {}, made)
                seen.thing, seen.place = thing, place
                seen.counters = {"n" if kind == "sheet" else "s": float(at[key])}
                at[key] += 1
                groups[key].seen.append(seen)
            for key, item in groups.items():
                item.counts = getattr(item, "counts", {})
                item.counts[id(trace)] = at[key]
        items = self._in_turn(list(groups.values()))
        for item in items:
            for trace in self.traces:
                item.counts.setdefault(id(trace), 0)
            # where a copy stands in the script's order, when its group is broken up by others
            order[id(item)] = [seen.place for seen in item.seen]
            single = single and max(item.counts.values()) <= 1
        for item in items:
            item.order = None
        for trace in self.traces:
            places = [seen.place for item in items for seen in item.seen if seen.trace is trace]
            if places != sorted(places):
                for item in items:
                    item.order = True
                break
        for item in items:
            if item.order:
                item.order = item.value(lambda one: one.place, "order")
        return items

    def _own_names(self, things) -> bool:
        """Whether every step is known by a name of its own, and a loop that turns more often in
        some runs than in others made some of them."""
        names, ragged = set(), False
        for trace in self.traces:
            for thing in things(trace):
                names.add(plain(thing.id))
                made = trace.made.get(id(thing))
                ragged = ragged or made is not None and any(
                    site not in self.apart and not self._steady(site) for site, _ in made.turns)
        return ragged and len(names) <= 80

    def _in_turn(self, items: list) -> list:
        """The groups in an order that holds in every run, where there is one."""
        after: dict = {id(item): set() for item in items}
        for trace in self.traces:
            spans = [(min(places), max(places), item) for item in items if (places := [
                one.place for one in item.seen if one.trace is trace])]
            spans.sort(key=lambda span: span[:2])
            for (_, _, one), (_, _, other) in zip(spans, spans[1:], strict=False):
                after[id(other)].add(id(one))
        out, left = [], list(items)
        while left:
            done = {id(item) for item in out}
            free = next((item for item in left if not after[id(item)] - done), left[0])
            out.append(free)
            left.remove(free)
        return out

    def copies(self, item) -> tuple:
        """(how many copies, the test for there being any)."""
        most = max(item.counts.values())
        samples = []
        for trace in self.traces:
            many = item.counts[id(trace)]
            samples.append(Sample(self.env(trace), float(many), self._loop_count(item, trace)
                                  if many else None))
        hints = fit.Hints([test for test in item.hints().tests
                           if not set(_names(test)) & set(fit.COUNTERS)], self.options)
        if most == 1:
            if all(one.value for one in samples):
                return None, None
            try:
                return None, fit.truth(samples, hints)
            except Gap as gap:
                self.gap(f"{item.name}: when", gap)
                return None, None
        return self.number(samples, hints, f"{item.name}: count"), None

    def only(self, item, what: str = "when"):
        """The test for where an item is there; noted as a gap where none is found."""
        try:
            return item.when(what)
        except Gap as gap:
            self.gap(item.name, gap)
            return None

    def _loop_count(self, item, trace):
        made = next((one.made for one in item.seen if one.trace is trace), None)
        if made is None or not made.turns:
            return None
        total = terms.ONE
        for at, (site, _) in enumerate(made.turns):
            if site in self.apart:
                continue
            entry = trace.run.loops.get((site, made.turns[:at]))
            if entry is None:
                return None
            term = entry[1] if entry[1] is not None else num(entry[0])
            if terms.leaves(term, "loop"):
                return None
            total = terms.multiply(total, term)
        return total

    def sheets(self) -> None:
        self.panels = self.grouped(lambda trace: trace.model.sheets, "sheet")
        self.many = len(self.panels) > 1 or any(max(item.counts.values()) > 1
                                                for item in self.panels)
        for item in self.panels:
            item.copies, item.only = self.copies(item)
            item.title = item.text(lambda one: one.thing.id, "name")
            params = {"name": item.title, "count": item.copies, "order": item.order,
                      "stock": item.word(lambda one: one.thing.stock, "stock"),
                      "grain": item.value(lambda one: one.thing.grain_deg, "grain"),
                      "label": item.text(lambda one: one.thing.label, "label"),
                      "front": item.word(lambda one: _colour(one.thing.front), "front"),
                      "back": item.word(lambda one: _colour(one.thing.back), "back"),
                      "moved_by": item.text(lambda one: one.thing.kinematic, "moved by")}
            outline = self.points(item, lambda one: _ring(
                one.made.args["outline"] if one.made else one.thing.outline), "outline")
            box = _box(outline)
            kind = "panel" if box else "shaped_panel"
            params.update({"width": box[0], "height": box[1]} if box else {"outline": outline})
            item.last = self.graph.node(kind, params, {}, item.text(
                lambda one: one.thing.label, "label"))
            self.initial_art(item)
            if any(not one.thing.placement.is_identity for one in item.seen
                   if not callable(one.thing.placement.is_identity)) or any(
                       callable(one.thing.placement.is_identity)
                       and not one.thing.placement.is_identity() for one in item.seen):
                self.placed(item)

    def initial_art(self, item) -> None:
        """Preserve art passed to the sheet constructor, ahead of later calls to art()."""
        params = {}
        for side in ("front", "back"):
            def artwork(one, key=side):
                face = one.made.args.get(key) if one.made else getattr(one.thing, key)
                return getattr(face, "art", None)

            seen = [artwork(one) for one in item.there()]
            if all(value is None for value in seen):
                continue
            if None in seen:
                self.gap(item.name, f"{side} art is present at only some settings")
            elif len({_shape(value) for value in seen}) > 1 and any(
                    value.startswith("data:") for value in seen):
                self.gap(item.name, f"{side} art varies between embedded images")
            else:
                params[side] = item.text(artwork, f"{side} art")
        if params:
            item.last = self.graph.node("print_art", params, {"sheet": item.last})

    def refusals(self) -> None:
        """What the script will not make: the test before each refusal, as a requirement."""
        places: OrderedDict = OrderedDict()
        for trace in (*self.traces, *self.refused):
            for place, turns, _, _, _ in trace.run.guards:
                places.setdefault(place, bool(turns))
        for place, looped in places.items():
            item = Item(self, f"refusal at {place}")
            for trace in (*self.traces, *self.refused):
                found = [one for one in trace.run.guards if one[0] == place]
                if not found and trace in self.refused:
                    continue  # it stopped before this test, or never came to it
                seen = Seen(trace, {}, {}, None, bool(found))
                seen.guard = found[-1] if found else None
                item.seen.append(seen)
            refused = any(one.guard[3] for one in item.there())
            if looped:
                if refused:
                    self.gap(item.name, f"tested inside a loop: {plain(item.there()[-1].guard[4])}")
                continue
            try:
                samples = [Sample(self.env(one.trace), float(one.guard[3]), one.guard[2])
                           for one in item.there()]
                terms_seen = [one.term for one in samples]
                test = terms_seen[0] if all(t == terms_seen[0] for t in terms_seen) else \
                    fit.number(samples, item.hints())
                only = item.when()
            except Gap as gap:
                self.gap(item.name, gap)
                continue
            if terms.known(test) is not None:
                continue
            fine = terms.negate(test)
            if only is not None:
                fine = terms.Term("or", (terms.negate(only), fine))
            before = len(self.gaps)
            message = item.text(lambda one: one.guard[4] or "not possible", "message")
            if len(self.gaps) > before and not refused:
                # the script checks its own arithmetic here, and says how far off it was: a
                # check that never fails, of numbers the graph does not work out that way
                del self.gaps[before:]
                continue
            first, stood = self.panels[0], self.graph.mark()
            try:
                first.last = self.graph.node("require", {"when": fine, "message": message},
                                             {"sheet": first.last})
            except Gap as gap:
                self.graph.back(stood)
                if refused:
                    self.gap(item.name, gap)
        heard = {one.error for one in self.refused if one.own_refusal
                 and not any(guard[3] for guard in one.run.guards)}
        for error in sorted(heard)[:4]:
            self.gap("a refusal", f"the script worked out its reason: {error[:160]}")

    def placed(self, item) -> None:
        def part(name, at):
            return lambda one: getattr(one.thing.placement, name)[at]
        first = item.seen[0].thing.placement
        names = [name for name in first.__dataclass_fields__]
        params = {"origin": [item.value(part(names[0], at), f"origin {at}") for at in range(3)],
                  "turn": [item.value(part(names[1], at), f"turn {at}") for at in range(4)]}
        item.last = self.graph.node("place", params, {"sheet": item.last})

    # ── points ────────────────────────────────────────────────────────────────

    def points(self, item, get, what: str) -> list:
        """An outline or a line: its points, and runs of points where the script looped."""
        found = [(one, list(get(one))) for one in item.there()]
        kinds: OrderedDict = OrderedDict()
        for one, points in found:
            runs = _runs(points, one.turns)
            kinds.setdefault(tuple((site, None if site else len(some)) for site, some in runs),
                             []).append((one, runs))
        if len(kinds) > 8:
            self.gap(f"{item.name}: {what}", f"{len(kinds)} different shapes")
            kinds = OrderedDict([next(iter(kinds.items()))])
        out = []
        for shape, some in kinds.items():
            entries = []
            for at, (site, _) in enumerate(shape):
                part = [(one, runs[at][1]) for one, runs in some]
                entries += self._run(item, part, site, f"{what} {at + 1}") if site else [
                    self._point(item, [(one, points[p]) for one, points in part],
                                f"{what} point {p + 1}") for p in range(len(part[0][1]))]
            if len(kinds) == 1:
                return entries
            there = {id(one) for one, _ in some}
            test = item.test(lambda one, ids=there: id(one) in ids, f"{what} shape")
            out.append({"repeat": terms.ONE, "when": test, "points": entries})
        return out

    def _point(self, item, some, what: str) -> tuple:
        sub = Item(self, item.name)
        sub.seen, sub._sites, sub._hints = [one for one, _ in some], item._sites, item._hints
        lookup = {id(one): point for one, point in some}
        return tuple(sub.value(lambda one, a=axis: getattr(lookup[id(one)], a), f"{what} {axis}")
                     for axis in ("x", "y"))

    def _run(self, item, part, site: str, what: str) -> list:
        sub = Item(self, item.name)
        counts, rows = [], []
        for one, points in part:
            turns: list = []
            for point in points:
                at = _turn(point, site)
                if not turns or turns[-1][0] != at:
                    turns.append((at, []))
                turns[-1][1].append(point)
            count = {entry[1] if entry[1] is not None else num(entry[0])
                     for (where, _), entry in one.trace.run.loops.items() if where == site}
            count |= {one.trace.shapes[site]} if site in one.trace.shapes else set()
            counts.append(Sample(item.env(one), float(len(turns)), item.local(
                count.pop(), one) if len(count) == 1 else None))
            for at, (turn, some) in enumerate(turns):
                seen = Seen(one.trace, {**one.counters, "p": float(at)},
                            {**one.turns, site: turn}, one.made)
                seen.points = some
                rows.append(seen)
        sub.seen = rows
        wide = {len(one.points) for one in rows}
        if len(wide) != 1:
            self.gap(f"{item.name}: {what}", f"a loop that gives {sorted(wide)} points by turns")
        points = [self._point(sub, [(one, one.points[at]) for one in rows],
                              f"{what} point {at + 1}") for at in range(min(wide))]
        return [{"repeat": self.number(counts, item.hints(), f"{item.name}: {what} repeat"),
                 "points": points}]

    # ── what is drawn on a sheet ──────────────────────────────────────────────

    def lines(self, sheet) -> None:
        self.split([(one.trace, made) for one in sheet.seen
                    for made in one.trace.drawn.get(id(one.thing), ()) if made.kind in _LINES],
                   lambda mark: mark.label if mark.label is not None else mark.name)
        groups: OrderedDict = OrderedDict()
        for one in sheet.seen:
            for made in one.trace.drawn.get(id(one.thing), ()):
                mark = made.thing if made.kind in _LINES else None
                key = (*self.key(made), mark.assignment if mark else None,
                       "halfcut" if mark and mark.treatment == "halfcut" else None)
                groups.setdefault(key, {}).setdefault(id(one), []).append(made)
        waiting: list = []
        for number, (key, by) in enumerate(groups.items(), 1):
            item = Item(self, f"{sheet.name} {key[0]} {number}")
            item.key = key
            item.kind = key[0]
            item.sheet = sheet
            self._loops(item, sheet, by)
            self._draw(item, waiting)
        self._flush(waiting)

    def _loops(self, item, sheet, by) -> None:
        """The counters of a line's own loops, how far each goes, and where the line is not."""
        sites = [site for site, _ in next(iter(by.values()))[0].turns]
        own: list[str] = []
        for site in sites:
            samples = [Sample({**self.env(one.trace), "n": one.counters["n"]},
                              float(dict(made.turns)[site]))
                       for one in sheet.seen for made in by.get(id(one), ())]
            if fit.law(samples, fit.Hints(), False) is None and not self._wide(samples):
                own.append(site)
        if len(own) > 3:
            raise Gap(f"{item.name}: {len(own)} loops one inside the other")
        counts: list[list] = [[] for _ in own]
        for one in sheet.seen:
            some = by.get(id(one), ())
            there = {tuple(dict(made.turns)[site] for site in own): made for made in some}
            if len(there) != len(some):
                raise Gap(f"{item.name}: drawn more than once in one turn")
            base = {**one.counters}
            todo = {()}
            for at, site in enumerate(own):
                wider = set()
                for before in todo:
                    made = next((m for m in some
                                 if tuple(dict(m.turns)[s] for s in own[:at]) == before), None)
                    counters = {**base, **dict(zip(LOOPS, map(float, before), strict=False))}
                    if made is None:
                        wider.add((*before, 0))
                        continue
                    where = [place for place, (s, _) in enumerate(made.turns) if s == site][0]
                    many, term = one.trace.run.loops[(site, made.turns[:where])]
                    seen = Seen(one.trace, counters, dict(made.turns), made)
                    counts[at].append((seen, many, term))
                    wider |= {(*before, turn) for turn in range(many)}
                todo = wider
            for turn in sorted(todo):
                made = there.get(turn)
                counters = {**base, **dict(zip(LOOPS, map(float, turn), strict=False))}
                turns = {**one.turns, **dict(zip(own, turn, strict=True))}
                item.seen.append(Seen(one.trace, counters, dict(made.turns) if made else turns,
                                      made, made is not None))
        item.loops = []
        for some in counts:
            samples = [Sample({**self.env(one.trace), **one.counters}, float(many),
                              item.local(term, one)) for one, many, term in some]
            item.loops.append(self.number(samples, item.hints(), f"{item.name}: count"))
        item.only = self.only(item)

    def _wide(self, samples) -> bool:
        return any(fit.holds(guess, samples) for wide in self.widths for guess in
                   (terms.fn("floor", terms.multiply(var("n"), wide, -1)),
                    terms.fn("mod", var("n"), wide)))

    def _draw(self, item, waiting) -> None:
        kind = item.kind
        entry = {"count": item.loops or None, "when": item.only}
        if kind in _LINES:
            def mark(one):
                return one.made.thing
            first = mark(item.there()[0])
            closed = {bool(one.made.args.get("closed")) for one in item.there()} == {True}
            entry["points"] = self.points(
                item, lambda one: mark(one).points[:-1] if closed else mark(one).points, "points")
            entry["closed"] = True if closed else None
            entry["label"] = item.text(lambda one: mark(one).label, "label")
            entry["edge_name"] = item.text(lambda one: mark(one).name, "edge name")
            treatment = item.word(lambda one: mark(one).treatment, "treatment")
            settings = {}
            node = _NODES.get(first.assignment)
            if first.treatment == "halfcut":
                node = "kiss_cut"
            elif node == "cut" and treatment != "cut":
                node, settings = "perforation", {"kind": "cut"}
            elif node is None and treatment == "score" and first.assignment == "F":
                node = "score_line"
            elif node is None and treatment == "none" and first.assignment == "F":
                node = "bend_line"
            elif node is None:
                node = "crease_line"
                settings = {"treatment": treatment,
                            "kind": "flat" if first.assignment == "F" else "unassigned"}
            if node in ("valley_fold", "mountain_fold"):
                settings = {} if treatment == "crease" else {"treatment": treatment}
                entry["angle"] = item.value(lambda one: abs(mark(one).fold_angle), "angle")
            if node not in ("cut", "kiss_cut", "bend_line"):
                rest = item.value(lambda one: mark(one).rest, "rest", default=None)
                entry["rest"] = rest if first.assignment == "F" or rest is None else \
                    item.value(lambda one: abs(mark(one).rest), "rest")
            simple = not item.loops and item.only is None
            if waiting and (not simple or waiting[0][0] != (node, repr(settings))
                            or waiting[0][1].sheet is not item.sheet or not waiting[0][3]):
                self._flush(waiting)
            waiting.append(((node, repr(settings)), item, entry, simple, node, settings))
            return
        self._flush(waiting)
        sheet = item.sheet

        def given(name):
            return lambda one: one.made.args[name]
        if kind == "hole":
            entry["points"] = self.points(item, lambda one: _ring(one.made.args["polygon"]),
                                          "window")
            params = {"shapes": [entry]}
            node = "window"
        elif kind == "text":
            entry["at"] = self._point(item, [(one, pliego.geometry.as_vec(one.made.args["at"]))
                                             for one in item.there()], "place")
            entry["text"] = item.text(given("text"), "text")
            entry["size"] = item.value(given("size"), "size")
            entry["turn"] = item.value(given("angle"), "turn")
            params, node = {"texts": [entry]}, "print_text"
        elif kind == "label_edge":
            entry["points"] = self.points(item, lambda one: [
                pliego.geometry.as_vec(one.made.args[name]) for name in ("a", "b")], "edge")
            params, node = {"edges": [entry], "edge_name": item.text(given("name"), "name")}, \
                "name_edge"
        elif kind == "tab":
            def ends(one):
                edge = one.made.args["edge"]
                if isinstance(edge, tuple | list):
                    return [pliego.geometry.as_vec(p) for p in edge]
                return [one.made.thing.mark.points[0], one.made.thing.mark.points[-1]]
            entry["points"] = self.points(item, ends, "edge")
            item.node = self.graph.fresh("flap")
            params = {"name": item.node, "edges": [entry],
                      "width": item.value(given("width"), "width"),
                      "taper": item.value(given("taper"), "taper"),
                      "kind": plain(item.there()[0].made.args["kind"]),
                      "angle": item.value(given("angle"), "angle"),
                      "treatment": item.word(given("treatment"), "treatment"),
                      "edge_name": item.text(given("name"), "edge name")}
            item.at = None
            node = "glue_flap"
            sheet.drawn = [*getattr(sheet, "drawn", []), item]
        elif kind == "present":
            params, node = self._presented(item), "present"
        elif kind == "art":
            params = {"front": item.text(given("front"), "front art"),
                      "back": item.text(given("back"), "back art"), "when": item.only}
            node = "print_art"
        else:
            self.gap(item.name, f"the script calls {kind}, which the pack has no node for")
            return
        sheet.last = self.graph.node(node, params, {"sheet": sheet.last})

    def _presented(self, item) -> dict:
        def root(one):
            return one.made.args["root"]
        params = {"when": item.only}
        if any(root(one) is not None for one in item.there()):
            params["root"] = self._point(item, [(one, pliego.geometry.as_vec(root(one)))
                                                for one in item.there()], "root")
        if any(one.made.args["end"] is not None for one in item.there()):
            first = item.there()[0].made.args["end"]
            a, b = list(first.__dataclass_fields__)[:2]
            params["origin"] = [item.value(lambda one, at=at: getattr(one.made.args["end"], a)[at],
                                           "origin") for at in range(3)]
            params["turn"] = [item.value(lambda one, at=at: getattr(one.made.args["end"], b)[at],
                                         "turn") for at in range(4)]
        return params

    def _flush(self, waiting) -> None:
        """One node for lines of one kind drawn one after another."""
        if not waiting:
            return
        _, first, _, _, node, settings = waiting[0]
        name = self.graph.fresh({"valley_fold": "valley", "mountain_fold": "mountain",
                                 "kiss_cut": "kiss"}.get(node, node.split("_")[0]))
        entries = []
        for at, (_, item, entry, simple, _, _) in enumerate(waiting):
            item.node, item.at = name, at if simple and len(waiting) > 1 else None
            entries.append(entry)
            item.sheet.drawn = [*getattr(item.sheet, "drawn", []), item]
        params = {"name": name, "lines": entries, **settings}
        for key in ("angle", "rest", "label", "edge_name"):
            values = [entry.get(key) for entry in entries]
            if values[0] is not None and not _reads(values[0], LOOPS) \
                    and all(repr(value) == repr(values[0]) for value in values):
                params[key] = values[0]
                for entry in entries:
                    entry.pop(key)
        sheet = first.sheet
        sheet.last = self.graph.node(node, params, {"sheet": sheet.last}, params.get("label"))
        waiting.clear()

    # ── the model ─────────────────────────────────────────────────────────────

    def assembled(self) -> None:
        self.last = None
        for sheet in self.panels:
            inputs = {"sheet": sheet.last, **({"model": self.last} if self.last else {})}
            self.last = self.graph.node("assemble", {"when": sheet.only}, inputs)

    def model(self, node: str, params: dict, label=None) -> None:
        self.last = self.graph.node(node, params, {"model": self.last}, label)

    def spot(self, item, get, what: str):
        """A place on a sheet: {"sheet", "at"} from the kernel's own form of it."""
        out = {"at": self._point(item, [(one, pliego.geometry.as_vec(get(one)["at"]))
                                        for one in item.there()], what)}
        if self.many:
            out["sheet"] = item.text(lambda one: get(one)["sheet"], f"{what} sheet")
        return out

    def parts(self, kind: str) -> None:
        """Joins, motions and controls."""
        for item in self.grouped(lambda trace: getattr(trace.model, kind), kind[:-1]):
            self._part(item)

    def _part(self, item) -> None:
        """Bind this item to its value readers, including those used later in the graph."""
        count, only = self.copies(item)
        first = item.seen[0].thing

        def of(*path):
            def get(one):
                out = one.thing
                for key in path:
                    out = out.get(key) if isinstance(out, dict) else out[key]
                    if out is None:
                        return None
                return out
            return get

        def three(*path):
            return [item.value(of(*path, at), f"{path[-1]} {at}") for at in range(3)]

        def pair(*path):
            return self.points(item, lambda one: [pliego.geometry.as_vec(p)
                                                  for p in of(*path)(one)], path[-1])

        def moving():
            return self.moving(item)
        params = {"name": item.text(of("id"), "name"), "count": count, "when": only}
        sort = first.get("type") or "control"
        if item.order is not None:
            self.gap(item.name, "is made in turns with others")
        if sort == "glue":
            params.update(sheet=item.text(of("a", "sheet"), "sheet"),
                          area=pair("a", "region"), onto=item.text(of("b", "sheet"), "onto"),
                          map=[item.value(of("map", at), f"map {at}") for at in range(6)],
                          side=item.word(of("side"), "side"))
        elif sort in ("pivot", "string", "slider"):
            params["a"] = self.spot(item, of("a"), "a")
            if sort == "slider":
                params.update(track=item.text(of("track", "sheet"), "track"),
                              motion=item.text(of("mechanism"), "motion"),
                              along=self.points(item, lambda one: [
                                  pliego.geometry.as_vec(one.thing["track"][end])
                                  for end in ("from", "to")], "track"))
            elif "world" in first["b"]:
                params["world"] = three("b", "world")
            else:
                params["b"] = self.spot(item, of("b"), "b")
            if sort == "string":
                params["length"] = item.value(of("length"), "length")
        elif sort == "pin":
            params.update(sheet=item.text(of("a", "sheet"), "sheet") if self.many else None,
                          motion=item.text(of("mechanism"), "motion"),
                          at=pair("a", "along") if "along" in first["a"] else [self._point(
                              item, [(one, pliego.geometry.as_vec(one.thing["a"]["at"]))
                                     for one in item.there()], "at")])
            if first.get("world") is not None:
                params["world"] = three("world")
        elif sort == "hinge":
            params.update(control=item.text(of("angle_control"), "control"),
                          origin=three("axis", "origin"), axis=three("axis", "direction"),
                          rest=item.value(of("rest"), "rest"), moving=moving())
        elif sort == "slide":
            params.update(control=item.text(of("control"), "control"),
                          travel=item.value(of("travel"), "travel"))
        elif sort == "rotate":
            params.update(control=item.text(of("control"), "control"), moving=moving(),
                          centre=self.spot(item, of("center"), "centre"))
        elif sort == "leaf":
            params.update(control=item.text(of("control"), "control"),
                          sheet=item.text(of("sheet"), "sheet") if self.many else None,
                          spine=pair("spine"))
        elif sort == "translate":
            params.update(control=item.text(of("control"), "control"),
                          axis=three("direction"), moving=moving(),
                          travel=item.value(of("travel"), "travel"))
        else:
            params.update(kind=item.word(of("kind"), "kind"),
                          label=item.text(of("label"), "label"),
                          start=item.value(of("default"), "start"))
            if plain(first["kind"]) != "sequence":
                params.update(low=item.value(of("min"), "low"),
                              high=item.value(of("max"), "high"),
                              unit=item.text(of("unit"), "unit"))
        self.model({**_JOINS, **_MOTIONS}.get(sort, "control"), params,
                   params.get("label"))

    def moving(self, item) -> list:
        """The sheets a motion carries: one entry, counted, or one for each."""
        lists = [(one, one.thing.get("sheets_moving") or []) for one in item.there()]
        many = {len(names) for _, names in lists}
        if many == {0}:
            return []
        if len(many) == 1 and max(many) <= 3:
            return [{"sheet": item.text(lambda one, a=at: one.thing["sheets_moving"][a],
                                        f"moving {at + 1}")} for at in range(max(many))]
        sub = Item(self, item.name)
        for one, names in lists:
            for at, name in enumerate(names):
                seen = Seen(one.trace, {**one.counters, "i": float(at)}, one.turns, one.made)
                seen.name = name
                sub.seen.append(seen)
        count = self.number([Sample(item.env(one), float(len(names))) for one, names in lists],
                            item.hints(), f"{item.name}: how many move")
        return [{"count": [count], "sheet": sub.text(lambda one: one.name, "moving")}]

    # ── folding ───────────────────────────────────────────────────────────────

    def folds(self, item, get, what: str) -> list:
        """What a step or a pose folds: the lines by their nodes, and how far."""
        out, loose = [], Counter()
        wanted: dict = {}
        strays: OrderedDict = OrderedDict()
        for one in item.there():
            given = [(target, angle) for target, angle in get(one)]
            marks, edges = self._lifted(one.trace, given)
            wanted[id(one)] = {id(mark): angle for mark, angle in marks}
            for at, (sheet, point, angle) in enumerate(edges):
                strays.setdefault(at, []).append((one, sheet, point, angle))
        for sheet in self.panels:
            for line in getattr(sheet, "drawn", ()):
                entry = self._fold(item, sheet, line, wanted, what)
                if entry is not None:
                    out.append((line, entry))
        for at, some in strays.items():
            loose[at] += 1
            out.append((None, self._stray(item, some, at, what)))
        return _gathered(out)

    def _lifted(self, trace, given):
        """Whole lines where every edge of one is folded alike; loose edges by their middle."""
        marks, by = [], OrderedDict()
        for target, angle in given:
            if isinstance(target, pliego.sheet.Mark):
                marks.append((target, angle))
            else:
                edge = target.edge if hasattr(target, "edge") else int(target)
                sheet = getattr(target, "sheet", None) or trace.model.sheets[0]
                by.setdefault(id(sheet), (sheet, OrderedDict()))[1][edge] = angle
        loose = []
        for sheet, edges in by.values():
            left = OrderedDict(edges)
            for mark in sheet.marks:
                own = mark.edges()
                angles = [edges[e] for e in own if e in edges]
                if own and len(angles) == len(own) and all(e in left for e in own) and (
                        all(a is None for a in angles) or None not in angles
                        and max(angles) - min(angles) < 1e-9):
                    marks.append((mark, angles[0]))
                    for e in own:
                        del left[e]
            arr = sheet.build()
            for e, angle in left.items():
                a, b = (arr.vertices[v] for v in arr.edges[e])
                loose.append((sheet, pliego.P((a.x + b.x) / 2.0, (a.y + b.y) / 2.0), angle))
        return marks, loose

    def _fold(self, item, sheet, line, wanted, what: str):
        sub = Item(self, f"{item.name} {what} {line.node}")
        by: dict = {}
        for one in line.there():
            by.setdefault(id(one.trace), []).append(one)
        any_here = False
        for one in item.there():
            angles = wanted[id(one)]
            for drawn in by.get(id(one.trace), ()):
                mark = drawn.made.thing
                mark = mark.mark if line.kind == "tab" else mark
                counters = {**drawn.counters, **one.counters}
                seen = Seen(one.trace, counters, {**drawn.turns, **one.turns}, drawn.made,
                            id(mark) in angles)
                seen.angle = angles.get(id(mark))
                any_here = any_here or seen.here
                sub.seen.append(seen)
        if not any_here:
            return None
        entry = {"line": line.node}
        if line.at is not None:
            entry["which"] = [num(line.at)]
        entry["when"] = self.only(sub, what)
        entry["angle"] = sub.value(lambda one: one.angle, "angle")
        if self.many:
            entry["sheet"] = sheet.title
            if _present(sheet) is not None:
                entry["sheets"] = _present(sheet)
        return entry

    def _stray(self, item, some, at: int, what: str):
        sub = Item(self, f"{item.name} {what} edge {at + 1}")
        there = {id(one): rest for one, *rest in some}
        for one in item.there():
            sub.seen.append(Seen(one.trace, one.counters, one.turns, one.made, id(one) in there))
            sub.seen[-1].found = there.get(id(one))
        entry = {"at": self._point(sub, [(one, one.found[1]) for one in sub.there()], "place"),
                 "when": self.only(sub, what),
                 "angle": sub.value(lambda one: one.found[2], "angle")}
        if self.many:
            entry["sheet"] = sub.text(lambda one: one.found[0].id, "sheet")
        return entry

    def steps(self) -> None:
        def keys(trace):
            sequence = trace.model.sequence
            if sequence is None or sequence.auto:
                return []
            return sequence.asked["steps"] if isinstance(sequence, Between) else sequence.steps
        items = self.grouped(keys, "step")
        before = len(self.gaps), self.graph.mark(), self.last
        self._steps(items)
        if len(self.gaps) > before[0] and self.loose(items):
            del self.gaps[before[0]:]
            self.graph.back(before[1])
            self.last = before[2]
            self._steps(self.grouped(keys, "step"))

    def _steps(self, items) -> None:
        for item in items:
            count, only = self.copies(item)
            label = item.text(lambda one: one.thing.label, "label")
            params = {"name": item.text(lambda one: one.thing.id, "name"), "label": label,
                      "folds": self.folds(item, lambda one: one.thing.targets, "fold"),
                      "note": item.text(lambda one: one.thing.note, "note"),
                      "time": item.value(lambda one: one.thing.duration_ms, "time"),
                      "release": self.folds(item, lambda one: [
                          (mark, None) for mark in one.thing.release], "release"),
                      "remove": self.names(item, "remove"),
                      "untie": self.names(item, "release_joins"),
                      "order": item.order, "count": count, "when": only}
            self.model("fold_step", params, label)

    def names(self, item, field: str) -> list:
        lists = [(one, getattr(one.thing, field)) for one in item.there()]
        if not any(names for _, names in lists):
            return []
        sub = Item(self, item.name)
        for one, names in lists:
            for at, name in enumerate(names):
                seen = Seen(one.trace, {**one.counters, "i": float(at)}, one.turns, one.made)
                seen.name = name
                sub.seen.append(seen)
        count = self.number([Sample(item.env(one), float(len(names))) for one, names in lists],
                            item.hints(), f"{item.name}: {field}")
        return [{"count": [count], "text": sub.text(lambda one: one.name, field)}]

    def pose(self, field: str, name) -> None:
        """The starting pose, or one finished pose, of every sheet."""
        def spec(trace):
            given = trace.model.initial if name is None else trace.model.targets.get(name)
            if isinstance(given, dict) and set(given) <= {"angles", "root"} and given:
                return {trace.model.sheets[0].id: given}
            return given
        item = Item(self, f"pose {name or 'at the start'}")
        for trace in self.traces:
            given = spec(trace)
            seen = Seen(trace, {"s": 0.0}, {}, None, given is not None and given != "flat")
            seen.thing = given
            item.seen.append(seen)
        if not item.there():
            if any(one.thing == "flat" for one in item.seen):
                self.model("starting_pose", {"sheets": []})
            return
        params = {"when": item.when(), "sheets": []}
        if name is not None:
            params["name"] = item.text(lambda one: name, "name")
        for sheet in self.panels:
            if all(callable(one.thing) for one in item.there()):
                params["sheets"].append(self._bent(item, sheet))
                continue
            sub = Item(self, f"{item.name} {sheet.name}")
            for one in item.there():
                for panel in sheet.seen:
                    if panel.trace is not one.trace:
                        continue
                    seen = Seen(one.trace, {**panel.counters, "s": 0.0}, panel.turns, panel.made,
                                panel.thing.id in one.thing)
                    seen.thing = one.thing.get(panel.thing.id)
                    seen.panel = panel.thing
                    sub.seen.append(seen)
            if not sub.there():
                continue
            entry = {}
            if self.many:
                entry["sheet"] = sheet.title
                if _present(sheet) is not None:
                    entry["count"], entry["per_sheet"] = [_present(sheet)], True
            entry["when"] = self.only(sub)
            entry["folds"] = self._pose_folds(sub, sheet)
            if any("root" in one.thing for one in sub.there()):
                entry["root"] = self._point(sub, [(one, pliego.geometry.as_vec(one.thing["root"]))
                                                  for one in sub.there()], "root")
            params["sheets"].append(entry)
        self.model("starting_pose" if name is None else "finished_pose", params)

    def _pose_folds(self, sub, sheet) -> list:
        wanted, strays = {}, OrderedDict()
        for one in sub.there():
            angles = one.thing.get("angles") or {}
            marks, edges = self._lifted(one.trace, [
                (key if not isinstance(key, int) else pliego.assembly.EdgeRef(one.panel, key),
                 angle) for key, angle in angles.items()])
            wanted[id(one)] = {id(mark): angle for mark, angle in marks}
            for at, (on, point, angle) in enumerate(edges):
                strays.setdefault(at, []).append((one, on, point, angle))
        out = []
        for line in getattr(sheet, "drawn", ()):
            entry = self._fold(sub, sheet, line, wanted, "fold")
            if entry is not None:
                entry.pop("sheet", None)
                entry.pop("sheets", None)
                out.append((line, entry))
        for at, some in strays.items():
            entry = self._stray(sub, some, at, "fold")
            entry.pop("sheet", None)
            out.append((None, entry))
        return _gathered(out)

    def _bent(self, item, sheet) -> dict:
        """A pose given as a rule from a point of the paper to a place in space."""
        sub = Item(self, f"{item.name} {sheet.name}")
        for one in item.there():
            for panel in sheet.seen:
                if panel.trace is not one.trace:
                    continue
                for at in _tried(panel.thing):
                    tracing.use(one.trace.run)
                    u = tagged.keep(at[0], var("u"))
                    v = tagged.keep(at[1], var("v"))
                    place = one.thing(panel.thing.id, (u, v))
                    seen = Seen(one.trace, {**panel.counters, "u": at[0], "v": at[1]},
                                panel.turns, panel.made)
                    seen.place = place
                    sub.seen.append(seen)
        entry = {"shape": [sub.value(lambda one, a=axis: one.place[a], "xyz"[axis])
                           for axis in range(3)]}
        if self.many:
            entry["sheet"] = sheet.title
            if _present(sheet) is not None:
                entry["count"], entry["per_sheet"] = [_present(sheet)], True
        return entry

    def finish(self) -> None:
        item = Item(self, "finish")
        for trace in self.traces:
            seen = Seen(trace, {}, {})
            seen.thing = trace.model
            item.seen.append(seen)

        def motion(one):
            sequence = one.thing.sequence
            return "physical" if sequence is None else "each" if sequence.auto else sequence.mode
        params = {"title": item.text(lambda one: one.thing.title, "title"),
                  "motion": item.word(motion, "motion"),
                  "smallest": item.value(_smallest, "smallest")}
        if params["motion"] == "each":
            params["time"] = item.value(lambda one: one.thing.sequence.auto_duration_ms, "time")
        if any(isinstance(one.thing.sequence, Between) for one in item.seen):
            params["between"] = self._between(item)
        if any(isinstance(one.thing.layout, dict) for one in item.seen):
            params["rows"] = self._rows(item)
        self.model("finish", params)

    def _between(self, item) -> list:
        def asked(one):
            return one.thing.sequence.asked["substeps"]
        if not all(isinstance(asked(one), dict) for one in item.there()):
            return [{"states": item.value(asked, "states between")}]
        names = OrderedDict((plain(name), None) for one in item.there() for name in asked(one))
        out = []
        for name in names:
            sub = Item(self, item.name)
            sub.seen = [one for one in item.seen if name in asked(one)]
            out.append({"step": name, "states": sub.value(lambda one, n=name: asked(one)[n],
                                                          f"states {name}")})
        return out

    def _rows(self, item) -> list:
        out = []
        for sheet in self.panels:
            sub = Item(self, f"place of {sheet.name}")
            for one in sheet.seen:
                seen = Seen(one.trace, {"i": one.counters["n"]}, one.turns, one.made)
                seen.at = pliego.geometry.as_vec(one.trace.model.layout[one.thing.id])
                seen.name = one.thing.id
                sub.seen.append(seen)
            out.append({"sheet": sub.text(lambda one: one.name, "sheet"),
                        "at": self._point(sub, [(one, one.at) for one in sub.seen], "place"),
                        **({"count": [_present(sheet)]} if _present(sheet) is not None
                           else {})})
        return out


def _reads(value, names) -> bool:
    """Does a value read any of these counters?"""
    if isinstance(value, terms.Term):
        return bool(_names(value) & set(names))
    if isinstance(value, dict):
        return any(_reads(one, names) for one in value.values())
    return isinstance(value, list | tuple) and any(_reads(one, names) for one in value)


def _names(term):
    return {leaf.args[0] for leaf in terms.leaves(term, "var")}


def _smallest(one):
    model = one.thing
    return model.min_feature_mm if model.min_feature_mm is not None else \
        model.meta.get("min_feature_mm")


def _present(sheet):
    """How many of a sheet the model has: its copies, or none where it is left out."""
    if sheet.only is None:
        return sheet.copies
    return fit.either(sheet.only, terms.ONE if sheet.copies is None else sheet.copies, terms.ZERO)


def _colour(face):
    return None if face is None or face.color is None else face.color


def _ring(points) -> list:
    """An outline as the script gave it, in its own direction."""
    ring = pliego.geometry.flatten_path(points, pliego.sheet.FLATTEN_TOL)
    return ring[:-1] if len(ring) > 3 and ring[0].distance(ring[-1]) <= 1e-9 else ring


def _box(outline):
    """(width, height) when an outline is a plain rectangle from the corner."""
    if len(outline) != 4 or any(isinstance(entry, dict) for entry in outline):
        return None
    zero = terms.ZERO
    (ax, ay), (bx, by), (cx, cy), (dx, dy) = outline
    if {ax, ay, by, dx} == {zero} and bx == cx and cy == dy and zero not in (bx, cy):
        return bx, cy
    return None


def _loops_in(point, turns) -> set:
    out = set()
    for value in (point.x, point.y):
        term = tagged.term_of(value)
        for leaf in terms.leaves(term, "loop") if term is not None else ():
            if turns.get(leaf.args[0]) != leaf.args[1]:
                out.add(leaf.args[0])
    return out


def _turn(point, site) -> int:
    for value in (point.x, point.y):
        term = tagged.term_of(value)
        for leaf in terms.leaves(term, "loop") if term is not None else ():
            if leaf.args[0] == site:
                return leaf.args[1]
    return -1


def _runs(points, turns) -> list:
    """The points cut into those written one by one (None) and those a loop gave."""
    out: list = []
    for point in points:
        sites = _loops_in(point, turns)
        if out and out[-1][0] in sites:
            out[-1][1].append(point)
            continue
        site = min(sites) if sites else None
        if out and site is None and out[-1][0] is None:
            out[-1][1].append(point)
        else:
            out.append((site, [point]))
    for at, (site, some) in enumerate(out):  # one turn is not a loop
        if site is not None and len(some) == 1 and len(out) > 1:
            out[at] = (site, some)
    return out


def _gathered(found) -> list:
    """Lines of one node folded alike as one entry, so that a list says each thing once."""
    out, by = [], {}
    for line, entry in found:
        if line is None or line.at is None:
            out.append(entry)
            continue
        same = (line.node, repr({k: v for k, v in entry.items() if k != "which"}))
        by.setdefault(same, []).append((line, entry))
        if len(by[same]) == 1:
            out.append(entry)
    for some in by.values():
        line, first = some[0]
        whole = [one for one in line.sheet.drawn if one.node == line.node]
        if len(some) == len(whole):
            first.pop("which")
            continue
        at = out.index(first)
        out[at:at + 1] = [entry for _, entry in some]
    return out


def _tried(sheet) -> list:
    """Points of a sheet to try a shape at: its corners, and some inside."""
    arr = sheet.build()
    some = [(plain(p.x), plain(p.y)) for p in arr.vertices]
    some = some[:: max(1, len(some) // 14)]
    x0, x1 = min(p[0] for p in some), max(p[0] for p in some)
    y0, y1 = min(p[1] for p in some), max(p[1] for p in some)
    return some + [(x0 + (x1 - x0) * a, y0 + (y1 - y0) * b)
                   for a, b in ((0.31, 0.27), (0.73, 0.61), (0.52, 0.83), (0.12, 0.44))]
