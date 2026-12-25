"""One run of a sheet script on the real kernel, with everything it made and where it made it.

The kernel's own modules keep formulas through the few places they turn a number into a float.
Every sheet, line, join, motion, control and step the script makes is noted with the script lines
that made it and the turn of every loop around it, so that runs can be laid side by side.
"""

from __future__ import annotations

import contextlib
import functools
import importlib
import inspect
import sys
import types
from dataclasses import dataclass, field

import pliego
import pliego.assembly
import pliego.geometry
import pliego.linalg
import pliego.params
import pliego.sheet

from . import tagged, terms, tracing
from .tagged import Real, Whole, keep

_DRAWN = ("crease", "valley", "mountain", "path", "score", "bend", "perforate", "cut", "halfcut",
          "tab", "hole", "text", "label_edge", "present", "art", "copy")
_MADE = {"assembly": ("glue", "pivot", "string", "pin", "slider", "hinge", "slide", "rotate",
                      "leaf", "translate", "control", "angle_control", "sequence_control")}
#: Checks inside the kernel that need no formulas.
_CHECKS = ("point_in_polygon", "is_simple_polygon", "polygon_area", "segments_touch",
           "dist_point_segment", "segment_intersection", "offset_ring", "simplify")


@dataclass
class Made:
    """Where the script made something: its lines, the turn of each loop, and which one it is."""

    kind: str
    path: tuple
    turns: tuple
    which: int
    thing: object = None
    args: dict = field(default_factory=dict)
    sheet: object = None

    @property
    def key(self) -> tuple:
        return (self.kind, self.path, tuple(site for site, _ in self.turns), self.which)


@dataclass
class Trace:
    """What one run left: the model, everything made on the way, and the run's own notes."""

    params: dict
    run: tracing.Run
    model: object = None
    error: str | None = None
    made: dict = field(default_factory=dict)     # id(thing) → Made
    drawn: dict = field(default_factory=dict)    # id(sheet) → [Made, …] in the order drawn
    spaces: dict = field(default_factory=dict)
    shapes: dict = field(default_factory=dict)   # loop inside a kernel shape → its count

    def env(self) -> dict:
        """The numbers a formula may read in this run."""
        return {**self.spaces, **{name: value for name, (value, _) in self.run.named.items()}}


def plain(value):
    """The value without its formulas, however deep they sit."""
    kind = type(value)
    if kind is Real:
        return float.__add__(value, 0.0)
    if kind is Whole:
        return int.__add__(value, 0)
    if kind is tagged.Word or kind is tagged.Phrase:
        return "".join(str.__iter__(value))
    if kind is pliego.geometry.Vec2:
        return kind(plain(value.x), plain(value.y))
    if kind in (list, tuple):
        return kind(plain(one) for one in value)
    if kind is dict:
        return {plain(key): plain(one) for key, one in value.items()}
    if kind is pliego.arrangement.SegmentInput:
        return kind(*(plain(getattr(value, name)) for name in kind.__dataclass_fields__))
    return value


#: The kernel's builders that draw with the same plain calls a script would: read like a part of
#: the script, so that what they draw comes out as plain lines and folds with their formulas.
_BUILDERS = ("cutfold", "popup", "tunnel", "book", "tessellate", "envelope", "dieline_cartons",
             "dieline_boxes")
#: What they only use to check their own work.
_OWN_CHECKS = {"popup": ("PopUp", "closure"), "tunnel": ("PleatedTunnel", "pose_error")}


class Recorder:
    """The kernel with its makers noted. One recorder patches the kernel; many runs use it."""

    def __init__(self):
        self.trace: Trace | None = None
        self.depth = 0
        self.undo: list = []

    # ── noting ────────────────────────────────────────────────────────────────

    def _note(self, kind, thing, args, sheet=None):
        trace = self.trace
        path, turns = trace.run.path(2), trace.run.turns()
        same = (kind, path, turns, id(sheet))
        which = self.seen[same] = self.seen.get(same, -1) + 1
        made = Made(kind, path, turns, which, thing, args, sheet)
        trace.made[id(thing)] = made
        self.kept.append(thing)
        return made

    def _wrap(self, kind, plain_call, method=False):
        shape = inspect.signature(plain_call)

        @functools.wraps(plain_call)
        def call(*args, **more):
            if self.trace is None or self.depth:
                return plain_call(*args, **more)
            self.depth += 1
            try:
                out = plain_call(*args, **more)
            finally:
                self.depth -= 1
            bound = shape.bind(*args, **more)
            bound.apply_defaults()
            given = dict(bound.arguments)
            if method:
                sheet = given.pop("self")
                thing = out if kind not in ("text", "label_edge", "present", "art") else object()
                made = self._note(kind, thing, given, sheet)
                if kind == "tab":
                    self.trace.made[id(out.mark)] = made
                self.trace.drawn.setdefault(id(sheet), []).append(made)
            else:
                self._note(kind, out, given)
            return out
        return call

    def _wrap_init(self, kind, cls):
        start = cls.__init__
        shape = inspect.signature(start)

        @functools.wraps(start)
        def init(this, *args, **more):
            if self.trace is None or self.depth and kind != "sheet":
                return start(this, *args, **more)
            self.depth += 1
            try:
                start(this, *args, **more)
            finally:
                self.depth -= 1
            made = self._note(kind, this, dict(shape.bind(this, *args, **more).arguments))
            made.which = made.which if not self.depth else -1 - made.which
        return init

    # ── patching ──────────────────────────────────────────────────────────────

    def _set(self, where, name, value):
        missing = object()
        old = vars(where).get(name, missing)
        self.undo.append(functools.partial(setattr, where, name, old) if old is not missing
                         else functools.partial(delattr, where, name))
        setattr(where, name, value)

    def __enter__(self):
        modules = [module for name, module in list(sys.modules.items())
                   if name.split(".")[0] == "pliego" and module is not None]

        def everywhere(old, new):
            for module in modules:
                for name, value in list(vars(module).items()):
                    if value is old:
                        self._set(module, name, new)

        for name in _CHECKS:
            old = getattr(pliego.geometry, name)
            everywhere(old, _plainly(old))
        for name in ("geometry", "assembly", "sheet"):
            module = getattr(pliego, name)
            self._set(module, "float", tracing._Float)
            self._set(module, "math", tagged.t_math)
        self._set(pliego.linalg, "svd", _quick_svd(pliego.linalg.svd))
        for name in ("cached_arrangement", "build_arrangement"):
            if hasattr(pliego.sheet, name):
                self._set(pliego.sheet, name, _plainly(getattr(pliego.sheet, name)))
        for name in _MADE["assembly"]:
            old = getattr(pliego.assembly, name)
            everywhere(old, self._wrap(name, old))
        for name in _DRAWN:
            self._set(pliego.Sheet, name, self._wrap(name, getattr(pliego.Sheet, name), True))
        for kind, cls in (("sheet", pliego.Sheet), ("step", pliego.assembly.Step),
                          ("assembly", pliego.Assembly)):
            self._set(cls, "__init__", self._wrap_init(kind, cls))
        build = pliego.Assembly.build

        @functools.wraps(build)
        def later(this, *args, **more):
            if self.trace is None or self.depth:
                return build(this, *args, **more)
            return Built(this, lambda: build(this, *args, **more))
        self._set(pliego.Assembly, "build", later)
        path = pliego.Sequence.__dict__["kinematic_path"]
        self._set(pliego.Sequence, "kinematic_path", classmethod(self._between(path.__func__)))
        everywhere(pliego.geometry.regular_polygon, self._polygon)
        clamp = pliego.params.clamp
        everywhere(clamp, lambda value, low, high: tagged.t_max(
            low, tagged.t_min(high, value)) if tagged.tagged(value) else clamp(value, low, high))
        self.builders = {}
        for name in _BUILDERS:
            self._read(name, modules)
        return self

    def _read(self, name: str, modules) -> None:
        """Put a builder of the kernel in place that keeps formulas and tells where it is."""
        full = f"pliego.{name}"
        old = importlib.import_module(full)
        with open(old.__file__, encoding="utf-8") as text:
            code = tracing.changed(text.read(), f"<{name}>")
        new = types.ModuleType(full)
        vars(new).update(tracing.namespace({}, full), __package__="pliego", __file__=old.__file__)
        idle = tracing.Run({}, f"<{name}>")
        idle.done = True
        tracing.use(idle)
        exec(code, vars(new))
        self.builders[f"<{name}>"] = f"{name}."
        if name in _OWN_CHECKS:
            owner, check = getattr(new, _OWN_CHECKS[name][0]), _OWN_CHECKS[name][1]
            setattr(owner, check, tracing.quietly(getattr(owner, check)))
        for word, value in list(vars(old).items()):
            fresh = vars(new).get(word)
            if getattr(value, "__module__", None) == full and fresh is not None:
                for module in modules:
                    if module is not old and vars(module).get(word) is value:
                        self._set(module, word, fresh)
        self.undo.append(functools.partial(sys.modules.__setitem__, full, old))
        sys.modules[full] = new
        self._set(pliego, name, new)

    def _polygon(self, n, radius, center=(0.0, 0.0), start_deg=90.0):
        """The kernel's regular polygon, its corners counted by a loop of their own."""
        if n < 3:
            raise ValueError("a polygon needs at least 3 sides")
        middle = pliego.geometry.as_vec(center)
        site = f"{self.trace.run.site()}/corner" if self.trace else "corner"
        if self.trace:
            self.trace.shapes[site] = tagged.term_of(n)
        out = []
        for at in range(plain(n)):
            corner = keep(float(at), terms.loop(site, at)) if self.trace else at
            turn = tagged.t_math.radians(tracing.t_bin("add", start_deg, tracing.t_bin(
                "truediv", tracing.t_bin("mul", 360.0, corner), n)))
            out.append(pliego.geometry.Vec2(
                tracing.t_bin("add", middle.x, tracing.t_bin(
                    "mul", radius, tagged.t_math.cos(turn))),
                tracing.t_bin("add", middle.y, tracing.t_bin(
                    "mul", radius, tagged.t_math.sin(turn)))))
        return out

    def _between(self, solve):
        """The exact motion between key poses is the kernel's; only what was asked is noted."""
        def path(cls, system, steps, *, start=None, substeps=8):
            out = Between(solve, cls, system, list(steps), start, substeps)
            return out
        return path

    def __exit__(self, *_):
        while self.undo:
            self.undo.pop()()

    # ── running ───────────────────────────────────────────────────────────────

    def run(self, code, filename: str, params: dict, manifest: dict, mode: str) -> Trace:
        """One run of a changed script (``tracing.changed``) at one setting."""
        given, spaces = tag_params(params, manifest)
        run = tracing.Run(given, filename, self.builders)
        self.trace, self.seen, self.kept = Trace(params, run, spaces=spaces), {}, []
        tracing.use(run)
        space = tracing.namespace({**given, "mode": mode})
        try:
            exec(code, space)
            model = space.get("result")
            self.trace.model = model.assembly if isinstance(model, Built) else model
        except Exception as exc:  # noqa: BLE001 - a setting the script refuses is a finding
            self.trace.error = f"{type(exc).__name__}: {exc}"
            self.trace.words = exc.args[0] if exc.args and isinstance(exc.args[0], str) else ""
            last = exc.__traceback__
            while last.tb_next is not None:
                last = last.tb_next
            self.trace.own_refusal = last.tb_frame.f_code.co_filename in run.files
        run.done = True
        trace, self.trace = self.trace, None
        trace.kept = self.kept
        return trace


class Built:
    """The document of an assembly, made only if the script reads it."""

    def __init__(self, assembly, build):
        self.assembly, self._build = assembly, build

    def stamp(self):
        return self

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        self._real = self.__dict__.get("_real") or self._build()
        return getattr(self._real, name)


class Between(pliego.assembly.Sequence_):
    """An exact motion between key poses: what was asked, solved only if the script looks."""

    def __init__(self, solve, cls, system, keys, start, substeps):
        self.asked = {"system": system, "steps": keys, "start": start, "substeps": substeps}
        self.mode, self.auto, self.auto_duration_ms = "kinematic", False, 1500
        self._solve = lambda: solve(cls, system, [_bare_step(one) for one in keys],
                                    start=plain(start), substeps=plain(substeps))
        self._solved = None

    @property
    def solved(self):
        if self._solved is None:
            self._solved = self._solve()
        return self._solved

    steps = property(lambda self: self.solved.steps)
    report = property(lambda self: self.solved.report)


def _bare_step(step):
    import copy
    out = copy.copy(step)
    out.targets = [(target, plain(angle)) for target, angle in step.targets]
    out.duration_ms = plain(step.duration_ms)
    return out


def _quick_svd(exact):
    """The same split of a matrix by a faster library. A draft only looks at what a script does
    with a solved motion; the sweep solves every motion with the kernel's own code."""
    try:
        import numpy
    except ImportError:
        return exact

    def svd(a, n, sweeps=80):
        if not a or not n:
            return exact(a, n, sweeps)
        u, sigma, v = numpy.linalg.svd(numpy.array(a, dtype=float), full_matrices=True)
        found = [*map(float, sigma), *[0.0] * (n - len(sigma))]
        left = u[:, :n].tolist()
        for row in left:
            row.extend([0.0] * (n - len(row)))
        return found, left, v.T.tolist()
    return svd


def _plainly(call):
    @functools.wraps(call)
    def bare(*args, **more):
        return call(*(plain(one) for one in args), **{k: plain(v) for k, v in more.items()})
    return bare


def tag_params(params: dict, manifest: dict) -> tuple[dict, dict]:
    """The parameters with their formulas, and the numbers a graph sees for them."""
    given, spaces = {}, {}
    for spec in manifest["parameters"]:
        name = spec["id"]
        if name not in params:
            continue
        value = params[name]
        if isinstance(value, bool):
            tagged.BOUNDS.whole.add(name)
            tracing.BOOLEANS.add(name)
            given[name] = keep(value, terms.var(name))
            spaces[name] = float(value)
        elif isinstance(value, str):
            options = options_of(spec)
            tagged.OPTIONS[name] = options
            if value in options:
                given[name] = tagged.word(value, name)
                spaces[name] = float(options.index(value))
            else:
                given[name] = value
        else:
            low, high, step = spec.get("min"), spec.get("max"), spec.get("step")
            if low is not None and high is not None:
                tagged.BOUNDS.of[name] = (float(low), float(high))
            if isinstance(step, int) and isinstance(low, int) or isinstance(value, int) \
                    and isinstance(spec.get("default"), int) and step in (1, 2, 1.0, 2.0):
                tagged.BOUNDS.whole.add(name)
            given[name] = keep(value, terms.var(name))
            spaces[name] = float(value)
    return given, spaces


def options_of(spec: dict) -> list[str]:
    """A choice's options, in the manifest's order."""
    out = []
    for option in spec.get("options") or spec.get("choices") or []:
        value = option.get("value", option.get("id")) if isinstance(option, dict) else option
        out.append(str(value))
    return out


@contextlib.contextmanager
def recording():
    with Recorder() as recorder:
        yield recorder
