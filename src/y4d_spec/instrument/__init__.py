"""The playable-part vocabulary (instrument-parts 1.1): its rules for a solid cartridge.

A cartridge that is a musical instrument, or a part of one, can say in an ``instrument``
block of its manifest which of its parts a player plays, what each one sounds, how it
moves, where it is touched and by what. Contract: ``docs/INSTRUMENT_PARTS.md``. Shape:
``instrument-parts.schema.json`` (``hyperobjects_schemas``). Percussion sounds are named by
the General MIDI percussion key map, ``gm-percussion.json`` beside this file.

It is the second vocabulary on the core the device controls use
(``y4d_spec.part_declarations``), and like them it is checked in three passes:

* :func:`manifest_rules` — no directory, no render. The shape; every part is accounted
  for; every name, expression and vector resolves; and at each parameter point a run
  renders, every number is sound and **every string and fret sits where its law puts it**.
* :func:`graph_rules` — a part a playable sits on is an output of its mode's graph
  (RFC 0067).
* :func:`render_checks` — after ``--render``: one verdict per (playable, rendered point),
  the declared contact against the mesh of the part it is declared on.

:func:`resolve` evaluates a declaration at one parameter point. The twin-pack builder
(``y4d_spec.twin``) writes what it returns.

Every rule is a failure from birth: no cartridge carried an ``instrument`` block before
this module, so there is no healthy cartridge for a rule to misfire on.
"""

from __future__ import annotations

import datetime
import json
import math
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from importlib import resources
from pathlib import Path

import hyperobject_graph as core
from hyperobjects_schemas import load as load_schema

from ..frame_eval import (
    FrameEvaluationError,
    evaluate_frame,
    evaluate_vector,
    find_interface,
    resolve_let,
    resolve_parameters,
)
from ..part_declarations import (
    axis,
    env,
    graph_names,
    is_expr,
    mode_parts,
    modes,
    number,
    parse,
    points,
    present,
    preset_values,
    read_graph,
    scope,
    structure_entries,
    where,
)

__all__ = [
    "KNOWN_MINOR",
    "LAW_TOLERANCE_MM",
    "ROLES",
    "RULE_ID",
    "SCHEMA",
    "VOCABULARY",
    "InstrumentCheck",
    "fret_distance",
    "point_problems",
    "graph_rules",
    "manifest_rules",
    "percussion_notes",
    "render_checks",
    "resolve",
    "string_length_ratio",
]

RULE_ID = "instrument-parts"
VOCABULARY = "instrument-parts"
KNOWN_MINOR = 1
SCHEMA = "instrument-parts"
ROLES = (
    "string", "fret", "key", "pad", "bar", "tine", "valve", "tone_hole", "pedal", "button",
    "slide", "air_inlet", "aerial",
)
#: How far a declared fret, or a string's end, may sit from where the law puts it. The
#: closure tolerance of an assembly mate (ASM-1 step 5), so a fretted neck that passes here
#: also closes there.
LAW_TOLERANCE_MM = 0.05
#: How near a contact point must come to the surface of its part's bounding box, from
#: outside or from inside: the device controls' convention (``DETACHED_MM``).
CONTACT_MM = 1.0


# ── laws ─────────────────────────────────────────────────────────────────────────────


def string_length_ratio(semitones: int) -> float:
    """The share of an equal-tempered string's length between its nut and the fret that
    raises it by ``semitones``: ``1 - 2^(-n/12)``."""
    return 1.0 - 2.0 ** (-semitones / 12.0)


def fret_distance(scale_length: float, index: int) -> float:
    """Law ``equal_tempered_string``: how far fret ``index`` sits from the nut, in the unit
    of ``scale_length``."""
    return scale_length * string_length_ratio(index)


@cache
def percussion_notes() -> dict[str, int]:
    """General MIDI percussion sound name → note number (35 to 81)."""
    text = resources.files(__name__).joinpath("gm-percussion.json").read_text(encoding="utf-8")
    return json.loads(text)["notes"]


# ── reading the block ────────────────────────────────────────────────────────────────


def _schema_problems(block: object) -> list[str]:
    from jsonschema import Draft202012Validator

    validator = Draft202012Validator(load_schema(SCHEMA))
    out = []
    for err in sorted(validator.iter_errors(block), key=lambda e: list(map(str, e.absolute_path))):
        at = "/".join(str(p) for p in err.absolute_path) or "<root>"
        out.append(f"{RULE_ID} schema instrument/{at}: {err.message}")
    return out


def _block(doc: object) -> dict | None:
    """The ``instrument`` block, when there is one and its shape is right. The manifest
    pass reports a wrong shape; nothing else reads one."""
    block = doc.get("instrument") if isinstance(doc, dict) else None
    if block is None or _schema_problems(block):
        return None
    return block


def _numbers(entry: dict) -> Iterator[tuple[str, object]]:
    """Every ``(field, raw)`` of a playable that is a number in the core's dialect."""
    for group, keys in (
        ("sound", ("note", "open_note", "scale_length")), ("movement", ("depth",)),
    ):
        for key in keys:
            if key in entry.get(group, {}):
                yield f"{group}.{key}", entry[group][key]


def _vectors(entry: dict) -> Iterator[tuple[str, list]]:
    """Every ``(field, vector)`` of a playable in the frame grammar."""
    for group, keys in (("contact", ("origin", "normal")), ("movement", ("origin", "direction"))):
        for key in keys:
            if key in entry.get(group, {}):
                yield f"{group}.{key}", entry[group][key]
    if "saddle" in entry:
        yield "saddle", entry["saddle"]


def _interface(entry: dict) -> str | None:
    return entry["contact"].get("interface")


# ── pass 1: the manifest alone ───────────────────────────────────────────────────────


def _version_note(block: object) -> list[str]:
    declared = block.get("vocabulary") if isinstance(block, dict) else None
    if not isinstance(declared, str) or not declared.startswith(f"{VOCABULARY}/1."):
        return []
    minor = declared.rsplit(".", 1)[1]
    if not minor.isdigit() or int(minor) <= KNOWN_MINOR:
        return []
    return [
        f"{RULE_ID}: the declaration is written in {block['vocabulary']}; this keystone knows "
        f"{VOCABULARY}/1.{KNOWN_MINOR} and checked it as far as that goes"
    ]


def _part_problems(doc: dict, block: dict) -> list[str]:
    out = []
    parts = [
        p["id"] for p in doc.get("parts") or []
        if isinstance(p, dict) and isinstance(p.get("id"), str)
    ]
    rendered = {pid for mode in modes(doc) for pid in mode_parts(mode)}
    structure = [e["part"] for e in structure_entries(block)]
    played = list(dict.fromkeys(p["part"] for p in block["playables"]))
    for pid in sorted({p for p in structure if structure.count(p) > 1}):
        out.append(f"{RULE_ID}: structure part '{pid}' is listed twice")
    for pid in sorted(set(structure) & set(played)):
        out.append(
            f"{RULE_ID}: part '{pid}' carries a playable and is listed in "
            "instrument.structure; a part is one or the other"
        )
    for pid in dict.fromkeys([*structure, *played]):
        if pid not in parts:
            out.append(
                f"{RULE_ID}: '{pid}' is not a part of this cartridge (parts[]: "
                f"{', '.join(parts) or 'none'})"
            )
        elif pid not in rendered:
            out.append(f"{RULE_ID}: part '{pid}' is rendered by no mode; nothing can show it")
    for pid in parts:
        if pid not in structure and pid not in played:
            out.append(
                f"{RULE_ID}: part '{pid}' carries no playable and is not listed in "
                "instrument.structure; every part of an instrument cartridge is one or the other"
            )
    return out


def _measured_problems(doc: dict, block: dict) -> list[str]:
    """``measured`` is a claim about one built unit: a real day, and a preset it was built to."""
    measured = block.get("measured")
    if measured is None:
        return []
    out = []
    try:
        datetime.date.fromisoformat(measured["on"])
    except ValueError:
        out.append(f"{RULE_ID}: measured.on '{measured['on']}' is not a day of the calendar")
    if measured["preset"] not in preset_values(doc):
        out.append(
            f"{RULE_ID}: measured.preset '{measured['preset']}' is not a preset of this "
            "cartridge; a measurement is of a unit built to one size"
        )
    return out


def _entry_problems(doc: dict, block: dict) -> list[str]:
    """Each playable on its own: its id, names, label, expressions and vectors."""
    from ..rules import _i18n_missing
    from ..semantic_rules import frame_expression_problems

    out = []
    readable = scope(doc)
    declared = {
        p["id"] for p in doc.get("parameters") or []
        if isinstance(p, dict) and isinstance(p.get("id"), str)
    }
    names = declared | set(block.get("let") or {})
    ids = [p["id"] for p in block["playables"]]
    for pid in sorted({p for p in ids if ids.count(p) > 1}):
        out.append(f"{RULE_ID}: playable '{pid}' is declared twice; an id names one target")

    entries = [(f"structure part '{e['part']}'", e) for e in structure_entries(block)]
    entries += [(f"playable '{p['id']}'", p) for p in block["playables"]]
    for who, entry in entries:
        sources = [("present_when", entry["present_when"])] if "present_when" in entry else []
        sources += [(field, raw) for field, raw in _numbers(entry) if is_expr(raw)]
        for field, source in sources:
            tree, error = parse(source, f"instrument {who} {field}")
            if tree is None:
                out.append(f"{RULE_ID}: {who}: {field}: {error}")
                continue
            for name in sorted(core.expression_names(tree) - set(readable)):
                reason = (
                    "is not a number or a boolean, and the dialect reads nothing else"
                    if name in declared else "is not a declared parameter"
                )
                out.append(f"{RULE_ID}: {who}: {field} reads '{name}', which {reason}")

    vectors = [(f"nut.{k}", v) for k, v in (block.get("nut") or {}).items()]
    for entry in block["playables"]:
        vectors += [(f"playable '{entry['id']}': {f}", v) for f, v in _vectors(entry)]
    for field, vector in vectors:
        for i, component in enumerate(vector):
            if isinstance(component, str):
                for problem in frame_expression_problems(component, names):
                    out.append(f"{RULE_ID}: {field}[{i}]: expression '{component}' {problem}")

    for entry in block["playables"]:
        who = f"{RULE_ID}: playable '{entry['id']}'"
        out += [
            f"{who}: label is missing its '{loc}' translation"
            for loc in (_i18n_missing(entry["label"]) if "label" in entry else [])
        ]
        out += [
            f"{who}: parameters names '{name}', which is not a declared parameter"
            for name in entry.get("parameters", []) if name not in declared
        ]
        sound = entry.get("sound", {})
        if "percussion" in sound and sound["percussion"] not in percussion_notes():
            out.append(
                f"{who}: '{sound['percussion']}' is not a sound of the General MIDI percussion "
                "key map (gm-percussion.json)"
            )
        if "law" in sound and "nut" not in block:
            out.append(
                f"{who}: sounds by the law {sound['law']}, which measures from the nut, and the "
                "block declares no nut"
            )
        interface = _interface(entry)
        if interface is not None:
            try:
                frame = find_interface(doc, interface).get("frame")
            except FrameEvaluationError as exc:
                out.append(f"{who}: contact: {exc}")
                continue
            if not isinstance(frame, dict):
                out.append(f"{who}: contact: cdg_interface '{interface}' declares no frame")
            elif frame.get("part") != entry["part"]:
                out.append(
                    f"{who}: contact: cdg_interface '{interface}' sits on part "
                    f"'{frame.get('part')}', and the playable is declared on '{entry['part']}'"
                )
    return out


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _minus(a, b) -> tuple[float, ...]:
    return tuple(x - y for x, y in zip(a, b, strict=True))


def _unit(vector, what: str) -> tuple[float, ...]:
    length = math.sqrt(_dot(vector, vector))
    if length == 0.0:
        raise ValueError(f"{what} is the zero vector")
    return tuple(v / length for v in vector)


def _evaluate(doc: dict, block: dict, entry: dict, given: dict, readable: dict) -> dict:
    """One present playable with every expression replaced by its value. Raises ValueError
    (``FrameEvaluationError`` and ``GraphCoreError`` included), naming the field."""
    values = resolve_parameters(doc, given)
    table = {**values, **resolve_let(block.get("let"), values)}
    out = {k: json.loads(json.dumps(entry[k]))
           for k in ("id", "part", "role", "label", "sound", "movement", "played_by")
           if k in entry}

    def numeric(field: str, raw: object) -> float:
        try:
            return number(raw, readable)
        except (core.GraphCoreError, ValueError) as exc:
            raise ValueError(f"{field} {exc}") from None

    def vector(field: str, raw: object) -> tuple[float, ...]:
        try:
            return evaluate_vector(raw, table)
        except FrameEvaluationError as exc:
            raise ValueError(f"{field}{exc}") from None

    for field, raw in _numbers(entry):
        group, key = field.split(".")
        value = numeric(field, raw)
        if key in ("note", "open_note"):
            if value != int(value) or not 0 <= value <= 127:
                raise ValueError(f"{field} is {value:g}; a MIDI note is a whole number, 0 to 127")
            value = int(value)
        elif value <= 0:
            raise ValueError(f"{field} is {value:g}; it must be above 0 mm")
        out[group][key] = value
    if "percussion" in out.get("sound", {}):
        out["sound"]["note"] = percussion_notes()[out["sound"]["percussion"]]

    if out["movement"].get("mode") == "hinge":
        out["movement"]["origin"] = list(vector("movement.origin", entry["movement"]["origin"]))
        out["movement"]["direction"] = list(_unit(
            vector("movement.direction", entry["movement"]["direction"]), "movement.direction"))

    interface = _interface(entry)
    if interface is not None:
        frame = evaluate_frame(doc, interface, given)
        out["contact"] = {"origin": list(frame.origin), "normal": list(frame.normal),
                          "interface": interface}
    else:
        contact = entry["contact"]
        out["contact"] = {
            "origin": list(vector("contact.origin", contact["origin"])),
            "normal": list(_unit(vector("contact.normal", contact["normal"]), "contact.normal")),
        }
    if "saddle" in entry:
        out["saddle"] = list(vector("saddle", entry["saddle"]))
        out["toward_saddle"] = list(_nut(doc, block, given)[1])
    return out


def _nut(doc: dict, block: dict, given: dict) -> tuple[tuple, tuple]:
    """``(origin, unit direction toward the saddle)``."""
    values = resolve_parameters(doc, given)
    table = {**values, **resolve_let(block.get("let"), values)}
    nut = block["nut"]
    return evaluate_vector(nut["origin"], table), _unit(
        evaluate_vector(nut["toward_saddle"], table), "nut.toward_saddle")


def _law_problems(entry: dict, nut: tuple[tuple, tuple]) -> list[str]:
    """Where the law ``equal_tempered_string`` puts this playable, against where it is."""
    origin, along = nut
    sound, at = entry["sound"], entry["contact"]["origin"]
    scale = sound["scale_length"]
    if entry["role"] == "fret":
        checks = [(f"fret {sound['index']}", at, fret_distance(scale, sound["index"]))]
    else:
        checks = [("the nut end", at, 0.0), ("the saddle end", entry["saddle"], scale)]
    out = []
    for what, point, expected in checks:
        distance = _dot(_minus(point, origin), along)
        if abs(distance - expected) > LAW_TOLERANCE_MM:
            out.append(
                f"{what} sits {distance:.4f} mm from the nut, and {sound['law']} puts it at "
                f"{expected:.4f} mm for a scale length of {scale:g} mm (tolerance "
                f"{LAW_TOLERANCE_MM:g} mm)"
            )
    return out


def _movement_problems(entry: dict) -> list[str]:
    """A part that travels when it is played does not travel toward the player."""
    direction = axis(entry["movement"].get("axis"))
    if direction is None or entry["contact"]["normal"][direction[0]] * direction[1] <= 1e-9:
        return []
    return [f"movement.axis {entry['movement']['axis']} points along the contact's normal, "
            "toward the player; a part moves away from what plays it, or across it"]


def point_problems(doc: dict, values: dict | None = None,
                   parts: set[str] | None = None) -> list[str]:
    """What is wrong with the declaration at one parameter point: numbers, the law, and the
    frets and strings against each other. ``parts`` limits it to the parts a mode shows.

    ``values`` may be any point, not only one ``check`` visits: the twin-pack builder asks this
    at the point it builds."""
    block = _block(doc)
    if block is None:
        return []
    given = values or {}
    readable = env(scope(doc), given)
    out: list[str] = []
    frets: dict[int, str] = {}
    scales: dict[float, str] = {}
    for entry in block["playables"]:
        if parts is not None and entry["part"] not in parts:
            continue
        who = f"playable '{entry['id']}'"
        try:
            if not present(entry, readable):
                continue
            here = _evaluate(doc, block, entry, given, readable)
            out += [f"{who}: {p}" for p in _movement_problems(here)]
            if "law" not in here.get("sound", {}):
                continue
            out += [f"{who}: {p}" for p in _law_problems(here, _nut(doc, block, given))]
        except (core.GraphCoreError, ValueError) as exc:
            out.append(f"{who}: {exc}")
            continue
        scales.setdefault(here["sound"]["scale_length"], entry["id"])
        if entry["role"] == "fret":
            index = entry["sound"]["index"]
            if index in frets:
                out.append(f"{who}: fret {index} is also '{frets[index]}'")
            frets[index] = entry["id"]
    if len(scales) > 1:
        stated = ", ".join(f"{s:g} mm ('{who}')" for s, who in sorted(scales.items()))
        out.append(f"the strings and frets state different scale lengths: {stated}; one nut and "
                   "one set of frets serve one scale length")
    return out


def _point_rules(doc: dict, block: dict) -> list[str]:
    out: list[str] = []
    defaults = scope(doc)
    listed = {m["id"]: set(mode_parts(m)) for m in modes(doc)}
    for mode_id, preset_id, given in points(doc):
        here = where(mode_id, preset_id)
        readable = env(defaults, given)
        for entry in structure_entries(block):
            if entry["part"] in listed[mode_id] and not present(entry, readable):
                out.append(
                    f"{RULE_ID}: {here}: the mode lists structure part '{entry['part']}', and the "
                    f"declaration says it is absent there (present_when "
                    f"'{entry['present_when']}' is false)"
                )
        out += [f"{RULE_ID}: {here}: {problem}"
                for problem in point_problems(doc, given, listed[mode_id])]
    return out


def manifest_rules(doc: dict) -> tuple[list[str], list[str]]:
    """``(problems, notes)`` from the manifest alone. Empty without an ``instrument`` block."""
    if not isinstance(doc, dict) or "instrument" not in doc:
        return [], []
    problems = _schema_problems(doc["instrument"])
    if problems:
        # Every later rule reads the shape the schema promises. A later minor's new role or
        # field lands here, and the note says why it is not known.
        return problems, _version_note(doc["instrument"])
    from ..semantic_rules import let_problems

    block = doc["instrument"]
    problems += _part_problems(doc, block) + _measured_problems(doc, block)
    if "let" in block:
        problems += let_problems(f"{RULE_ID}:", block["let"], doc)
    problems += _entry_problems(doc, block)
    if not problems:
        # A name that does not resolve has been reported once; evaluating it at every
        # point would repeat the same finding per point.
        problems += _point_rules(doc, block)
    return problems, _version_note(block)


# ── pass 2: the graph (RFC 0067) ─────────────────────────────────────────────────────


def graph_rules(cartridge_dir: Path, doc: dict) -> tuple[list[str], list[str]]:
    """``(problems, notes)``: every part a playable sits on is an output of its mode's graph.

    A graph the render lane or the graph core refuses is theirs to report."""
    block = _block(doc)
    if block is None:
        return [], []
    problems: list[str] = []
    record = block.get("measured", {}).get("record", "https://")
    if not record.startswith("https://"):
        root = Path(cartridge_dir).resolve()
        path = (root / record).resolve()
        if root not in path.parents or not path.is_file():
            problems.append(f"{RULE_ID}: measured.record '{record}' is neither a file of this "
                            "cartridge nor an https address")
    played = {p["part"] for p in block["playables"]}
    for mode in modes(doc):
        shown = [pid for pid in mode_parts(mode) if pid in played]
        if not shown:
            continue
        names = graph_names(mode)
        if not names:
            problems.append(
                f"{RULE_ID}: mode '{mode['id']}' shows playable parts ({', '.join(shown)}) and "
                "names no graph; a playable part is an output of its mode's graph (a graph_file "
                "beside the script, or a graph source)"
            )
        for name in names:
            graph = read_graph(Path(cartridge_dir), name)
            if graph is None:
                continue
            outputs = graph.get("outputs") if isinstance(graph.get("outputs"), dict) else {}
            problems += [
                f"{RULE_ID}: graph {name}: mode '{mode['id']}' shows playable part '{pid}', "
                "which is not one of the graph's outputs"
                for pid in shown if pid not in outputs
            ]
    return problems, []


# ── pass 3: the rendered parts ───────────────────────────────────────────────────────


@dataclass
class InstrumentCheck:
    """The verdict on one playable at one rendered point."""

    playable: str
    part: str
    role: str
    mode: str
    preset: str | None
    engine: str | None
    #: "pass", "fail", or "unverified" when the part's render failed or was skipped (a
    #: failed render is already a failure of the render lane).
    status: str
    detail: str

    @property
    def summary(self) -> str:
        suffix = f", {self.engine}" if self.engine else ""
        point = f"preset '{self.preset}'" if self.preset else "defaults"
        target = f"'{self.playable}' ({self.mode}, {self.part}, {point}{suffix})"
        verdict = {"pass": "ok", "fail": "FAIL", "unverified": "unverified"}[self.status]
        return f"{RULE_ID}: {self.role} {target}: {verdict} — {self.detail}"


def _judge(entry: dict, bounds) -> tuple[bool, str]:
    """``(ok, detail)``: a contact point against the bounding box of its part.

    A string does not touch the part it runs over, so it is asked for the weaker thing: its
    nut end lies over the part, on the side its normal points to."""
    low, high = bounds
    origin, normal = entry["contact"]["origin"], entry["contact"]["normal"]
    centre = [(a + b) / 2 for a, b in zip(low, high, strict=True)]
    if _dot(_minus(origin, centre), normal) <= 0:
        return False, "the contact's normal points into the part, not toward the player"
    outside = [max(a - o, o - b, 0.0) for a, o, b in zip(low, origin, high, strict=True)]
    if entry["role"] == "string":
        up = max(range(3), key=lambda i: abs(normal[i]))
        face = high[up] if normal[up] > 0 else low[up]
        clearance = (origin[up] - face) * math.copysign(1.0, normal[up])
        beside = max(d for i, d in enumerate(outside) if i != up)
        if beside > CONTACT_MM:
            return False, f"the string's nut end lies {beside:.2f} mm beside the part it runs over"
        if clearance < -CONTACT_MM:
            return False, f"the string's nut end lies {-clearance:.2f} mm inside the part"
        return True, f"runs {clearance:.2f} mm clear of the part at the nut"
    gap = math.sqrt(sum(d * d for d in outside))
    if gap > CONTACT_MM:
        return False, f"the contact lies {gap:.2f} mm away from the part (more than {CONTACT_MM:g})"
    inside = min(min(o - a, b - o) for a, o, b in zip(low, origin, high, strict=True))
    if inside > CONTACT_MM:
        return False, (f"the contact lies {inside:.2f} mm inside the part on every side (more "
                       f"than {CONTACT_MM:g})")
    return True, "the contact is on the part, facing the player"


def render_checks(doc: dict, renders: list) -> list[InstrumentCheck]:
    """One :class:`InstrumentCheck` per (present playable, rendered point, engine)."""
    block = _block(doc)
    if block is None:
        return []
    defaults, presets = scope(doc), preset_values(doc)
    by_part: dict[str, list[dict]] = {}
    for entry in block["playables"]:
        by_part.setdefault(entry["part"], []).append(entry)
    out = []
    for check in renders:
        given = presets.get(check.preset) or {} if check.preset else {}
        readable = env(defaults, given)
        for entry in by_part.get(check.part, []):
            base = dict(playable=entry["id"], part=check.part, role=entry["role"],
                        mode=check.mode, preset=check.preset, engine=check.engine)
            try:
                if not present(entry, readable):
                    continue
                at_point = _evaluate(doc, block, entry, given, readable)
            except (core.GraphCoreError, ValueError):
                continue  # the manifest pass has reported it
            bounds = getattr(check, "bounds", None)
            if check.skipped or not check.ok or bounds is None:
                out.append(InstrumentCheck(
                    **base, status="unverified", detail=check.skipped or "its render failed"))
                continue
            ok, detail = _judge(at_point, bounds)
            out.append(InstrumentCheck(**base, status="pass" if ok else "fail", detail=detail))
    return out


# ── for a consumer: the declaration at one parameter point ───────────────────────────


def resolve(doc: dict, values: dict | None = None) -> list[dict]:
    """The playables present at one parameter point, with every expression evaluated.

    ``values`` are parameter values over the manifest defaults. Positions are in the
    cartridge's model frame, in millimetres. A percussion sound carries its ``note``; a
    string carries ``saddle`` beside its contact (its nut end), and ``toward_saddle``, the
    unit direction frets are measured in. Raises ``ValueError`` when
    the declaration does not evaluate there, and returns ``[]`` without a block.
    """
    if not isinstance(doc, dict) or "instrument" not in doc:
        return []
    block = _block(doc)
    if block is None:
        raise ValueError("the instrument block does not match its schema")
    given = values or {}
    readable = env(scope(doc), given)
    return [
        _evaluate(doc, block, entry, given, readable)
        for entry in block["playables"] if present(entry, readable)
    ]
