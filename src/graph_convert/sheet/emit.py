"""The graph document: formulas as text, named values in order, nodes with plain labels."""

from __future__ import annotations

import re
from collections import Counter

from . import fit, terms
from .fit import Gap, Sample
from .terms import Term, num, var

MOST_WORKINGS = 32     # Pliego allows w1 through w32 in one item
LONGEST = 240          # characters of a formula (the core allows 256)
MOST_PARTS = 110       # tokens of a formula (the core allows 128)

#: What each kind of node is called when the script gives it no words of its own.
LABELS = {
    "panel": ("Sheet", "Hoja"), "shaped_panel": ("Shaped sheet", "Hoja con forma"),
    "place": ("Place in space", "Lugar en el espacio"),
    "present": ("How it is shown", "Cómo se muestra"),
    "valley_fold": ("Valley folds", "Pliegues en valle"),
    "mountain_fold": ("Mountain folds", "Pliegues en monte"),
    "score_line": ("Scores", "Hendidos"), "bend_line": ("Bend lines", "Líneas de curvado"),
    "crease_line": ("Creases", "Marcas de pliegue"),
    "perforation": ("Perforations", "Perforados"), "cut": ("Cuts", "Cortes"),
    "kiss_cut": ("Kiss cuts", "Medios cortes"), "window": ("Windows", "Ventanas"),
    "glue_flap": ("Glue flap", "Solapa de pegado"), "name_edge": ("Named edge", "Borde con nombre"),
    "print_text": ("Printed text", "Texto impreso"), "print_art": ("Printed art", "Arte impreso"),
    "require": ("Only if", "Solo si"),
    "assemble": ("Put together", "Reunir"), "glue": ("Glue", "Pegado"),
    "brad": ("Brad", "Broche"), "string": ("String", "Hilo"), "pin": ("Pin", "Alfiler"),
    "slider": ("Slider", "Corredera"), "hinge": ("Hinge", "Bisagra"),
    "slide": ("Slide", "Deslizar"),
    "wheel": ("Wheel", "Rueda"), "page": ("Page", "Página"), "lift": ("Lift", "Elevar"),
    "control": ("Control", "Control"), "fold_step": ("Fold step", "Paso de plegado"),
    "starting_pose": ("Starting pose", "Postura inicial"),
    "finished_pose": ("Finished pose", "Postura final"), "finish": ("Finished model",
                                                                    "Modelo terminado"),
}
#: Settings that are lists of things, each with its own workings.
_LISTS = ("folds", "release", "sheets", "moving", "remove", "untie", "count")
#: Nodes with no workings of their own.
_NO_WORK = ("panel", "require", "print_art", "assemble", "finish", "name_edge", "cut", "window",
            "kiss_cut", "valley_fold", "mountain_fold", "score_line", "bend_line", "crease_line",
            "perforation", "print_text", "glue_flap")


class Emit:
    def __init__(self, plan):
        self.plan = plan
        self.nodes: list[dict] = []
        self.taken: set[str] = set()
        self.used: dict[str, None] = {}
        self.parts: dict[Term, str] = {}
        self.extra: list[tuple[str, Term]] = []

    def fresh(self, name: str) -> str:
        known, more = name, 2
        while known in self.taken:
            known, more = f"{name}{more}", more + 1
        self.taken.add(known)
        return known

    def mark(self) -> tuple:
        """Where the graph stands, to come back to with :meth:`back`."""
        return len(self.nodes), set(self.taken), dict(self.used), dict(self.parts), \
            list(self.extra)

    def back(self, mark: tuple) -> None:
        many, self.taken, self.used, self.parts, self.extra = mark
        del self.nodes[many:]

    # ── nodes ─────────────────────────────────────────────────────────────────

    def node(self, kind: str, params: dict, inputs: dict, label=None) -> str:
        name = self.fresh(f"{kind}_node" if kind in self.taken else kind)
        params = {key: value for key, value in params.items()
                  if value is not None and value != []}
        if kind == "shaped_panel":
            params = self.tabled(params, tuple(key for key in params if key != "outline"))
        elif kind in ("place", "present"):
            params = self.tabled(params, ("when",))
        elif kind not in _NO_WORK:
            params = self.tabled(params, _LISTS)
        given = {key: self.value(value, key) for key, value in params.items()}
        if kind == "require":
            # Pliego reads the English entry after filling the message's placeholders.
            message = given.get("message", "not possible")
            if isinstance(message, str):
                given["message"] = {"en": message}
            elif isinstance(message, dict) and "text" in message:
                given["message"] = {"en" if k == "text" else k: v for k, v in message.items()}
        said = LABELS[kind]
        words = {"en": said[0], "es": said[1]}
        if isinstance(label, dict) and {"en", "es"} <= set(label) and "values" not in label:
            words = {"en": label["en"][:60], "es": label["es"][:60]}
        self.nodes.append({"id": name, "type": kind, "params": given, "inputs": inputs,
                           "meta": {"label": words}})
        return name

    # ── values ────────────────────────────────────────────────────────────────

    def value(self, value, key: str = ""):
        if isinstance(value, Term):
            return self.number(value)
        if isinstance(value, tuple):
            return [self.value(one) for one in value]
        if isinstance(value, list):
            return [self.item(one) if isinstance(one, dict) and "from" not in one
                    else self.value(one) for one in value]
        if isinstance(value, dict):
            if "from" in value:
                return {"pick": self.number(value["pick"]),
                        "from": [self.value(one) for one in value["from"]]}
            return {k: self.value(v) if k in ("values", "at", "sheet") or isinstance(v, Term)
                    else v for k, v in value.items() if v is not None}
        return value

    def tabled(self, entry: dict, apart: tuple) -> dict:
        """The entry with every table a formula reads worked out first, as ``w1``, ``w2`` …"""
        work: list[Term] = []
        saved: dict[Term, Term] = {}

        def lifted(value, top: bool):
            if isinstance(value, Term):
                tables = _tables(value)
                if top and value.op == "pick" and len(tables) == 1:
                    return value
                # Visit nested tables first. Independent tables can occur on
                # either side of a sum or product, so neither gets priority.
                names = {}
                for table in sorted(tables, key=lambda t: (t.size, _order(t))):
                    if not {v.args[0] for v in terms.leaves(table, "var")} & set(fit.COUNTERS):
                        continue
                    whole = terms.replace(table, names.get)
                    if whole not in work:
                        work.append(whole)
                    names[table] = var(f"w{work.index(whole) + 1}")
                return terms.replace(value, names.get)
            if isinstance(value, dict):
                if "repeat" in value:
                    return value
                return {key: lifted(one, top) for key, one in value.items()}
            if isinstance(value, list | tuple):
                return type(value)(lifted(one, top) for one in value)
            return value

        def shorter(value):
            """Split long formulas, favouring repeated calculations."""
            if isinstance(value, Term):
                if value.op == "pick":
                    return Term("pick", tuple(shorter(one) for one in value.args))
                for _ in range(40):
                    if saved:
                        value = terms.replace(value, saved.get)
                    if not _too_long(value):
                        return value
                    part = _largest(value)
                    if part is not None:  # what reads no counter is a value of the graph
                        named = var(self._part(part))
                        value = terms.replace(value, lambda one, p=part, n=named: n if one == p
                                              else None)
                        continue
                    part = _largest(value, counted=True)
                    if part is None:
                        return value
                    if part not in work:
                        work.append(part)
                    saved[part] = var(f"w{work.index(part) + 1}")
                return value
            if isinstance(value, dict):
                return value if "repeat" in value else {k: shorter(v) for k, v in value.items()}
            if isinstance(value, list | tuple):
                return type(value)(shorter(one) for one in value)
            return value
        out = {key: value if key in apart else shorter(lifted(value, True))
               for key, value in entry.items()}
        if work:
            values = [*entry.get("work", []), *work]
            if len(values) > MOST_WORKINGS:
                raise Gap(f"one item needs {len(values)} workings, the limit is {MOST_WORKINGS}")
            out["bend" if "shape" in entry else "work"] = values
        return out

    def item(self, entry: dict) -> dict:
        """One of a list of lines, folds or points, its long or tabled numbers worked out first."""
        out = {}
        inner = entry.pop("per_sheet", False)
        entry = self.tabled(entry, ("count", "repeat", "folds", *(("points",) if "repeat" in entry
                                                                  else ())))
        if "repeat" in entry:
            entry = self._run_tabled(entry)
        for key, value in entry.items():
            if value is None or value == [] and key != "points":
                continue
            if inner:
                value = _renamed(value, "n", "i") if key != "folds" else value
            out[key] = self.value(value, key)
            if key == "count" and len(out[key]) == 1:
                out[key] = out[key][0]
        return out

    def _run_tabled(self, entry: dict) -> dict:
        """A run of points works out its own tables, which may read its counter."""
        inner = self.tabled({"when": entry.get("when"), "one": entry["points"]}, ())
        out = {**entry, "when": inner["when"], "points": inner["one"]}
        if "work" in inner:
            out["work"] = inner["work"]
        return out

    def number(self, term: Term):
        if term.op == "num":
            value = term.args[0]
            return int(value) if value == int(value) and abs(value) < 1e12 else value
        if term.op == "pick" and len(term.args) > 1:
            return {"pick": self.number(term.args[0]),
                    "from": [self.number(one) for one in term.args[1:]]}
        return {"expr": self.formula(term)}

    # ── formulas ──────────────────────────────────────────────────────────────

    def formula(self, term: Term) -> str:
        term = terms.replace(term, _unpicked)
        for _ in range(60):
            text = terms.text(term, _named)
            if not _long(text):
                break
            part = _largest(term)
            whole = part
            if part is None:  # a test made of many tests: one of them as 1 or 0
                part = _largest(term, tests=True)
                whole = part and Term("if", (part, terms.ONE, terms.ZERO))
            if part is None:
                raise Gap(f"a formula of {len(text)} characters reads counters throughout: "
                          f"{text[:200]}")
            name = var(self._part(whole))
            term = terms.replace(term, lambda one, p=part, n=name: n if one == p else None)
        for leaf in sorted(terms.leaves(term, "var"), key=lambda t: t.args[0]):
            self.need(leaf.args[0])
        return terms.text(term, _named)

    def _part(self, term: Term) -> str:
        if term not in self.parts:
            self.parts[term] = self.fresh("part")
            self.extra.append((self.parts[term], term))
        return self.parts[term]

    def need(self, name: str) -> None:
        if name not in fit.COUNTERS and not _WORKING.match(name):
            self.used.setdefault(name, None)

    # ── the document ──────────────────────────────────────────────────────────

    def document(self) -> dict:
        given = {spec["id"]: spec for spec in self.plan.manifest["parameters"]}
        derived: dict[str, str] = {}
        parts = dict(self.extra)
        doing: list[str] = []

        def settle(name: str) -> None:
            if name in given or name in derived:
                return
            if name in doing:
                raise Gap(f"the value {name} is worked out from itself")
            doing.append(name)
            term = parts.get(name)
            if term is None:
                term = dict(self.extra).get(name) or self.named(name)
            text = self.formula(term)
            parts.update(self.extra)
            for other in re.findall(r"[A-Za-z_]\w*(?!\w*\()", text):
                settle(other)
            derived[name] = text
            doing.pop()

        while True:
            missing = [name for name in self.used if name not in given and name not in derived]
            if not missing:
                break
            for name in missing:
                settle(name)
        params = {}
        for name, spec in given.items():
            if name not in self.used:
                continue
            from .record import options_of
            params[name] = {"default": spec["default"]}
            if name in self.plan.options and isinstance(spec["default"], str):
                params[name]["map"] = {word: at for at, word in enumerate(options_of(spec))}
        last = self.nodes[-1]["id"]
        mode = next(one for one in self.plan.manifest["modes"] if one["id"] == self.plan.mode)
        return {"version": "1.2", "units": "mm", "kernel": "sheet", "parameters": params,
                "derived": [{"id": name, "expr": text} for name, text in derived.items()],
                "nodes": self.nodes, "outputs": {sheet: last for sheet in mode["sheets"]}}

    def named(self, name: str) -> Term:
        """The formula of a value the script named, from every run that gave it one."""
        samples = []
        for trace in self.plan.traces:
            if name not in trace.run.named:
                continue
            env = dict(trace.spaces)
            for other, (value, _) in trace.run.named.items():
                if other == name:
                    break
                env[other] = value
            value, term = trace.run.named[name]
            # one turn of a loop that is over: its number is all that is left of it
            term = terms.replace(term, lambda one: num(one.args[1]) if one.op == "loop" else None)
            samples.append(Sample(env, value, term))
        if not samples:
            raise Gap(f"no run named {name}")
        return self.plan.number(samples, fit.Hints(list(self.plan.tests), self.plan.options),
                                f"the value {name}")


def _tables(term: Term) -> set[Term]:
    todo, seen, found = [term], set(), set()
    while todo:
        one = todo.pop()
        if one in seen:
            continue
        seen.add(one)
        if one.op == "pick":
            found.add(one)
        todo.extend(terms.children(one))
    return found


def _order(term: Term) -> tuple:
    """A structural key independent of the process hash order for sums and products."""
    if term.op in ("sum", "product"):
        *prefix, parts = term.args
        return term.op, *prefix, tuple(sorted((_order(t), n) for t, n in parts))
    return term.op, tuple(_order(a) if isinstance(a, Term) else a for a in term.args)


def _named(leaf: Term) -> str:
    if leaf.op != "var":
        raise Gap("a loop of the script is left in a formula")
    return leaf.args[0]


_WORKING = re.compile(r"^w\d+$")


def _tokens(text: str) -> int:
    return len(re.findall(r"[A-Za-z_]\w*|[\d.]+|[<>=!&|]+|[^\s\w]", text))


def _unpicked(term: Term) -> Term | None:
    """A choice inside a formula as a chain of tests."""
    if term.op != "pick":
        return None
    by, *choices = term.args
    by = terms.replace(by, _unpicked)
    choices = [terms.replace(one, _unpicked) for one in choices]
    out = choices[-1]
    for at in range(len(choices) - 2, -1, -1):
        if choices[at] != out:
            out = Term("if", (Term("cmp", ("==", by, num(at))), choices[at], out))
    return out


def _long(text: str) -> bool:
    return len(text) > LONGEST or _tokens(text) > MOST_PARTS


def _too_long(term: Term) -> bool:
    return term.size > 12 and _long(terms.text(terms.replace(term, _unpicked), _named))


def _parts(term: Term):
    """Each occurrence counts, even when several terms share the same subexpression."""
    if term.size >= 3:
        yield term
        for child in terms.children(term):
            yield from _parts(child)


def _largest(term: Term, counted: bool = False, tests: bool = False) -> Term | None:
    """The largest part of a formula that is short enough and not all of it; one that reads
    no counter unless ``counted``, and a number unless a test is looked for."""
    counts = Counter(_parts(term)) if counted else None
    best, score = None, 0
    todo, seen = list(terms.children(term)), set()
    while todo:
        one = todo.pop()
        if one in seen:
            continue
        seen.add(one)
        todo.extend(terms.children(one))
        names = {leaf.args[0] for leaf in terms.leaves(one, "var")}
        reads = names & set(fit.COUNTERS) or any(map(_WORKING.match, names))
        if one.size < (3 if counted else 4) or bool(reads) != counted or tests != (
                one.op in ("cmp", "and", "or", "not")):
            continue
        if _too_long(one):
            continue
        # Constants such as angles can cost many characters but occupy only one leaf.
        saving = ((len(terms.text(terms.replace(one, _unpicked), _named)) - 3) * counts[one]
                  if counts else one.size)
        if saving > score or saving == score and best is not None and _order(one) < _order(best):
            best, score = one, saving
    return best


def _renamed(value, old: str, new: str):
    if isinstance(value, Term):
        return terms.replace(value, lambda one: var(new) if one.op == "var"
                             and one.args[0] == old else None)
    if isinstance(value, dict):
        return {key: _renamed(one, old, new) for key, one in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(_renamed(one, old, new) for one in value)
    return value
