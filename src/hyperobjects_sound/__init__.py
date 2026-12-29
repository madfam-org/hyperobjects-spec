"""Compile declarative sound cartridges against instrument twins, without a CAD kernel."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable, Iterator
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from hyperobjects_schemas import load
from hyperobjects_schemas.generator_output import canonical_json, normalize_numbers

from .graph import compile_graph
from .render import SAMPLE_RATE
from .twin import load_twin, read_object, targets

COMPLEX = load("sound-complex")
_SOURCE = Draft202012Validator(COMPLEX)
# Resolve the source schema locally even when a consumer is completely offline.
_BANK = Draft202012Validator(
    load("instrument-sound"),
    registry=Registry().with_resource(COMPLEX["$id"], Resource.from_contents(COMPLEX)),
)


def validate_complex(source: dict) -> None:
    """Check authored modes, independently of any instrument or listener."""
    _validate(source, compiled=False)


def _validate(source: dict, *, compiled: bool) -> None:
    canonical_json(source)  # Reject non-finite numbers before schema comparisons.
    error = next(_SOURCE.iter_errors(source), None)
    if error:
        raise ValueError(f"{error.json_path}: {error.message}")
    if "graph" in source and not compiled:
        expected = compile_graph(source["graph"])
        if any(source[k] != value for k, value in expected.items()):
            raise ValueError("compiled parameters disagree with the source graph")
    ratios = [mode["ratio"] for mode in source["modes"]]
    if ratios[0] != 1 or ratios != sorted(set(ratios)):
        raise ValueError("ratios must start at 1 and strictly increase")
    if source["excitation"]["kind"] == "pluck" and any(int(r) != r for r in ratios):
        raise ValueError("a plucked string needs integer harmonic numbers")


def read_complex(path: Path) -> dict:
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise ValueError(f"expected a local cartridge at {path}")
    try:
        source = read_object(path.read_bytes())
        if path.parent.resolve().name != source.get("slug"):
            raise ValueError("slug does not name the cartridge directory")
        graph_path = path.with_name("sound.graph.json")
        if (source.pop("graph_file", None) != graph_path.name or graph_path.is_symlink()
                or not graph_path.is_file()):
            raise ValueError("expected a local sound.graph.json")
        if source.keys() & {"graph", "modes", "attack_ms", "excitation"}:
            raise ValueError("the graph alone declares the synthesis parameters")
        graph = read_object(graph_path.read_bytes())
        source = {**source, "graph": graph, **compile_graph(graph)}
        _validate(source, compiled=True)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    return normalize_numbers(source)


def catalog(root: Path) -> list[dict]:
    """Read one cartridge or each direct child of a commons root, in slug order."""
    return list(iter_catalog(root))


def iter_catalog(root: Path) -> Iterator[dict]:
    """Validate each cartridge without keeping a whole synthesis library in RAM."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"expected a cartridge directory or commons root: {root}")
    if (root / "project.json").is_file():
        yield read_complex(root / "project.json")
        return
    # Do not silently lose a cartridge whose manifest was removed.
    paths = sorted(
        child / "project.json"
        for child in root.iterdir()
        if child.is_dir() and not child.name.startswith(".") and child.name != "docs"
    )
    if not paths:
        raise ValueError(f"no sound cartridges in {root}")
    for path in paths:
        yield read_complex(path)


def response(source: dict, frequency_hz: float, length_mm: float | None = None) -> dict:
    """Inspect an excitation in Hz without assuming an instrument or assigning a note."""
    validate_complex(source)
    if type(frequency_hz) not in (float, int) or not 1 <= frequency_hz <= 20_000:
        raise ValueError("frequency_hz must be between 1 and 20000")
    if source["excitation"]["role"] == "string":
        if type(length_mm) not in (float, int) or not 0 < length_mm <= 10_000:
            raise ValueError("a string needs length_mm in (0, 10000]")
    elif length_mm is not None:
        raise ValueError("length_mm applies to strings only")
    return _spectrum(source, frequency_hz, length_mm)


def _spectrum(source: dict, fundamental: float, length_mm: float | None) -> dict:
    """The twin sets tuning. A fixed pluck point samples each standing wave's shape."""
    fundamental = round(fundamental, 8)
    excitation = source["excitation"]
    fraction = None
    if length_mm is not None:
        fraction = excitation["from_saddle_mm"] / length_mm
        if not 0 < fraction < 1:
            raise ValueError("pluck outside the vibrating segment")
    modes = []
    for mode in source["modes"]:
        hz = round(fundamental * mode["ratio"], 8)
        if hz >= SAMPLE_RATE / 2:
            break  # Ordered. Never fold an ultrasonic partial into the audible band.
        weight = mode["gain"]
        if fraction is not None:
            weight *= abs(math.sin(math.pi * mode["ratio"] * fraction))
        if weight > 1e-12:  # Floating-point residue at a node is silence.
            modes.append({"hz": hz, "gain": weight, "t60_s": mode["t60_s"]})
    if not modes or modes[0]["hz"] != fundamental:
        raise ValueError("no audible fundamental")
    # One voice has a conservative peak bound even if every sine aligns.
    total = math.fsum(m["gain"] for m in modes)
    for mode in modes:
        mode["gain"] = round(0.9 * mode["gain"] / total, 12)
    return {
        **({"length_mm": length_mm} if length_mm is not None else {}),
        "fundamental_hz": modes[0]["hz"],
        "attack_ms": source["attack_ms"],
        "modes": modes,
    }


def build_bank(root: Path, pack: Path, *, reference_hz: float = 440) -> dict:
    """Resolve every compatible complex. Refuse partial coverage of a sounding role."""
    return _bank(iter_catalog(root), pack, reference_hz)


def bank_from_catalog(sources: Iterable[dict], pack: Path, *, reference_hz: float = 440) -> dict:
    """Tune a selection of compiled cartridges, checking each against its graph again."""
    def checked():
        seen = set()
        for source in sources:
            validate_complex(source)
            if source["slug"] in seen:
                raise ValueError("duplicate sound complex")
            seen.add(source["slug"])
            yield source

    return _bank(checked(), pack, reference_hz)


def _bank(candidates: Iterable[dict], pack: Path, reference_hz: float) -> dict:
    if type(reference_hz) not in (float, int) or not 400 <= reference_hz <= 480:
        raise ValueError("reference_hz must be between 400 and 480")
    twin, proof = load_twin(pack)
    positions = targets(twin)
    roles = {p["role"] for p in positions}
    sources = sorted((s for s in candidates if s["excitation"]["role"] in roles),
                     key=lambda source: source["slug"])
    missing = roles - {s["excitation"]["role"] for s in sources}
    if missing:
        raise ValueError(f"no sound complex for {', '.join(sorted(missing))}")
    complexes = []
    for source in sources:
        role = source["excitation"]["role"]
        voices = []
        for position in positions:
            if position["role"] != role:
                continue
            fundamental = reference_hz * 2 ** ((position["note"] - 69) / 12)
            try:
                modes = _spectrum(source, fundamental, position.get("length_mm"))
            except ValueError as error:
                raise ValueError(f"{source['slug']} at {position['target']}: {error}") from error
            voices.append({**position, **modes})
        complexes.append({
            "source": source,
            "source_sha256": hashlib.sha256(canonical_json(source)).hexdigest(),
            "voices": voices,
        })
    geometry = {
        "slug": twin["slug"],
        "preset": twin["preset"],
        "status": twin["status"],
        "model_sha256": twin["model"]["sha256"],
        "twin_sha256": proof["twin"]["sha256"],
        "repository": proof["source"]["repository"],
        "commit": proof["source"]["commit"],
        "cartridges": [
            {key: c[key] for key in ("slug", "licence", "tree_sha256")}
            for c in proof["cartridges"]
        ],
    }
    bank = normalize_numbers({
        "contract": "instrument.sound.v1",
        "status": "simulated",
        "sample_rate": SAMPLE_RATE,
        "reference_hz": reference_hz,
        "geometry": geometry,
        "complexes": complexes,
    })
    error = next(_BANK.iter_errors(bank), None)
    if error:
        raise ValueError(f"invalid bank at {error.json_path}: {error.message}")
    return bank


def voice_for(bank: dict, slug: str, playable: str, fret: str | None = None) -> dict:
    """Resolve a stage target by qualified name or an unambiguous bare name."""
    def matches(actual: str | None, wanted: str | None) -> bool:
        return actual == wanted or (actual is not None and actual.split("/")[-1] == wanted)

    found = [
        v for item in bank["complexes"] if item["source"]["slug"] == slug
        for v in item["voices"] if matches(v["target"]["playable"], playable)
        and matches(v["target"].get("fret"), fret)
    ]
    if len(found) != 1:
        raise ValueError(f"unknown or ambiguous target: {slug}, {playable}, {fret or 'open'}")
    return found[0]
