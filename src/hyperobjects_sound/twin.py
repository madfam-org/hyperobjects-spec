"""Read a pinned instrument.twin.v1 pack and index its pitched positions.

The model, names and evaluated law all come from the same pack (docs/TWIN_PACKS.md).
No CAD kernel, network lookup, or second evaluation of a cartridge's parameters.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import struct
from pathlib import Path

from jsonschema import Draft202012Validator

from hyperobjects_schemas import load
from y4d_spec.instrument import LAW_TOLERANCE_MM, string_length_ratio
from y4d_spec.twin import CONTRACT, SCHEMA, glb

# Reuse the conservative bridge target list (ADR-013) for this reader.
# Source: fashion-cabinet/packages/spec/src/fc_spec/rules.py:281, COMMONS_LICENSE_ALLOWLIST.
# The vendored text inventory also contains licences outside this list.
TWIN_LICENCES = (
    "CERN-OHL-W-2.0", "CERN-OHL-P-2.0", "MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0",
)
_VALIDATOR = Draft202012Validator(load(SCHEMA))
_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_ID = re.compile(r"[a-z][a-z0-9_]*")  # instrument-parts playable id and ASM-1 componentId
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _read(path: Path, expected: dict | None = None) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected a regular file beside the pack: {path.name}")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ValueError(f"cannot read {path.name}") from exc
    if expected is not None:
        if expected.get("sha256") != hashlib.sha256(raw).hexdigest():
            raise ValueError(f"sha256 mismatch for {path.name}")
        if expected.get("bytes", len(raw)) != len(raw):
            raise ValueError(f"byte count mismatch for {path.name}")
    return raw


def _object(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _number(text: str) -> float | int:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite number in JSON")
    return int(text) if text.lstrip("-").isdigit() else value


def read_object(raw: bytes) -> dict:
    """Read one UTF-8 object. Reject ambiguous keys and values outside finite audio math."""
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_int=_number,
                         parse_constant=_number, parse_float=_number)
    except RecursionError as exc:
        raise ValueError("JSON nested too deeply") from exc
    if not isinstance(doc, dict):
        raise ValueError("expected a JSON object")
    return doc


def _check_source(provenance: dict, twin: dict) -> None:
    source, cards = provenance["source"], provenance.get("cartridges")
    repo, commit = source.get("repository"), source.get("commit")
    if not (isinstance(repo, str) and re.fullmatch(r"https://[\w.-]+(?:/[\w.-]+){2,}", repo)
            and isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit)
            and source.get("clean") is True):
        raise ValueError("the source must name a clean, pinned HTTPS repository and full commit")
    if not isinstance(cards, list) or not cards:
        raise ValueError("the provenance lists no cartridges")
    slugs = set()
    for card in cards:
        if (not isinstance(card, dict) or not isinstance(card.get("slug"), str)
                or not _SLUG.fullmatch(card["slug"])):
            raise ValueError("missing cartridge identity")
        if (card.get("clean") is not True or card.get("commit") != commit
                or card.get("repository") != repo):
            raise ValueError("cartridges must share the source's clean repository and commit")
        if card.get("licence") not in TWIN_LICENCES:
            raise ValueError(f"unsupported cartridge licence for {card['slug']}")
        digest = card.get("tree_sha256")
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest) or card["slug"] in slugs:
            raise ValueError("missing tree digest or duplicate cartridge")
        if card.get("status") not in ("measured", "unmeasured"):
            raise ValueError("missing cartridge measurement status")
        slugs.add(card["slug"])
    used = {n["source"]["slug"] for n in twin["nodes"] if n["source"]["type"] == "cartridge"}
    if used != slugs or (source["type"] == "cartridge" and slugs != {twin["slug"]}):
        raise ValueError("model cartridges disagree with provenance")
    measured = all(c["status"] == "measured" for c in cards)
    if provenance.get("status") != twin["status"] or measured != (twin["status"] == "measured"):
        raise ValueError("inconsistent measurement status in twin pack")


def load_twin(directory: Path) -> tuple[dict, dict]:
    """Check the local evidence in a three-file pack. Return the twin and its provenance.

    Publishing consumers still check the source commit's ancestry and carry the notices.
    The builder records the input preset's hash but writes no copy. Check it if included.
    """
    directory = Path(directory)
    if directory.is_symlink():
        raise ValueError("the pack directory may not be a symbolic link")
    doc = read_object(_read(directory / "PROVENANCE.json"))
    if doc.get("contract") != CONTRACT or not all(
        isinstance(doc.get(key), dict) for key in ("source", "preset", "twin", "model")
    ):
        raise ValueError(f"expected {CONTRACT} provenance naming a source, preset, twin and model")
    source, preset = doc["source"], doc["preset"]
    slug, name = source.get("slug"), preset.get("id")
    if (source.get("type") not in ("cartridge", "assembly")
            or not all(isinstance(s, str) and _SLUG.fullmatch(s) for s in (slug, name))):
        raise ValueError("invalid source slug, type or preset id")
    stem = f"{slug}.{name}"
    if doc["twin"].get("file") != f"{stem}.twin.json" or doc["model"].get("file") != f"{stem}.glb":
        raise ValueError(f"expected {stem}.twin.json and {stem}.glb beside the provenance")
    twin = read_object(_read(directory / doc["twin"]["file"], doc["twin"]))
    error = next(_VALIDATOR.iter_errors(twin), None)
    if error:
        raise ValueError(f"invalid {CONTRACT} at {error.json_path}: {error.message}")
    if (slug, name) != (twin["slug"], twin["preset"]):
        raise ValueError("twin identity disagrees with provenance")
    if any(doc["model"].get(k) != v for k, v in twin["model"].items()):
        raise ValueError("twin and provenance disagree on the model")
    _check_source(doc, twin)
    if preset.get("sha256") is not None or name != "defaults":
        if not isinstance(preset.get("sha256"), str) or not _SHA256.fullmatch(preset["sha256"]):
            raise ValueError("missing preset digest")
        path = directory / f"{name}.preset.json"
        if path.exists() or path.is_symlink():
            if read_object(_read(path, preset)).get("id") != name:
                raise ValueError("preset identity disagrees with provenance")

    model = _read(directory / doc["model"]["file"], doc["model"])
    try:
        scene, _ = glb.read_glb(model)
        root_index, = scene["scenes"][scene.get("scene", 0)]["nodes"]
        root = scene["nodes"][root_index]
        if model[4:8] != struct.pack("<I", 2) or root["name"] != slug:
            raise ValueError("expected glTF 2.0 rooted at the twin slug")
        names = sorted(scene["nodes"][i]["name"] for i in root["children"])
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, struct.error) as exc:
        raise ValueError("cannot read twin model nodes") from exc
    if names != sorted(n["name"] for n in twin["nodes"]) or len(names) != len(set(names)):
        raise ValueError("twin and model nodes must agree and be unique")
    return twin, doc


def _ref(part: dict) -> str:
    return f"{part['component']}/{part['id']}" if "component" in part else part["id"]


def _string_targets(part: dict, frets: dict[str, dict]) -> list[dict]:
    ref, sound = _ref(part), part["sound"]
    nut, saddle = part["contact"]["origin"], part["saddle"]
    length = math.dist(nut, saddle)
    scale = sound.get("scale_length", 0)
    # Scale is a projection. A string that fans out can be longer than its scale.
    if ("open_note" not in sound or part["movement"]["mode"] != "transverse_vibration"
            or not math.isfinite(length) or length <= 0
            or not 0 < scale <= length + LAW_TOLERANCE_MM):
        raise ValueError(f"{ref}: invalid string law or vibrating length")
    base = {"role": "string", "node": part["node"]}
    note = int(sound["open_note"])
    result = [{**base, "target": {"playable": ref}, "note": note, "length_mm": length}]
    start = sound.get("nut_fret", 0)
    if start and not any(f["sound"]["index"] == start for f in frets.values()):
        raise ValueError(f"{ref}: missing nut fret {start}")
    board_scale = scale * 2.0 ** (start / 12)
    for fret in frets.values():
        if abs(fret["sound"]["scale_length"] - board_scale) > LAW_TOLERANCE_MM:
            raise ValueError(f"{ref}: unknown, duplicate or inconsistent fret {fret['id']}")
    seen = set()
    for crossing in part["frets"]:
        name, index = crossing["fret"], crossing["index"]
        fret = frets.get(name)
        if fret is None or name in seen or index <= 0 or fret["sound"]["index"] != index + start:
            raise ValueError(f"{ref}: unknown, duplicate or inconsistent fret {name}")
        seen.add(name)
        if crossing["note"] != note + index or crossing["note"] > 127:
            raise ValueError(f"{ref}: invalid note at {name}")
        ratio = string_length_ratio(index)
        expected = [n + (s - n) * ratio for n, s in zip(nut, saddle, strict=True)]
        distance, point = crossing["distance"], crossing["point"]
        vibrating = math.dist(point, saddle)
        # Twin coordinates and distances round independently to 0.0001 mm.
        if (not 0 < distance < length or not 0 < vibrating < length
                or abs(distance - length * ratio) > 0.0002
                or math.dist(point, expected) > 0.0002):
            raise ValueError(f"{ref}: inconsistent string geometry at {name}")
        result.append({**base, "target": {"playable": ref, "fret": _ref(fret)},
                       "note": int(crossing["note"]), "length_mm": vibrating})
    if seen != {key for key, f in frets.items() if f["sound"]["index"] > start}:
        raise ValueError(f"{ref}: missing fret crossings")
    return result


def targets(twin: dict) -> list[dict]:
    """Index a schema-checked twin in its own order. A fret never sounds alone."""
    nodes = {n["name"] for n in twin["nodes"]}
    refs, frets, indices = set(), {}, set()
    for part in twin["playables"]:
        if (part["node"] not in nodes or _ref(part) in refs or not _ID.fullmatch(part["id"])
                or ("component" in part and not _ID.fullmatch(part["component"]))):
            raise ValueError(f"missing node or ambiguous playable {_ref(part)}")
        refs.add(_ref(part))
        if part["role"] == "fret":
            index = part.get("sound", {}).get("index")
            # A v1 crossing names the fret by bare id, even on an assembly.
            if (index is None or index in indices or part["id"] in frets
                    or part["movement"]["mode"] != "fixed" or part["sound"]["scale_length"] <= 0):
                raise ValueError(f"ambiguous or invalid fret {_ref(part)}")
            indices.add(index)
            frets[part["id"]] = part

    result = []
    for part in twin["playables"]:
        role, sound = part["role"], part.get("sound")
        if role == "string":
            result.extend(_string_targets(part, frets))
        elif role == "fret":
            continue
        elif role in ("key", "bar", "tine") and sound and set(sound) == {"note"}:
            result.append({"target": {"playable": _ref(part)}, "role": role,
                           "node": part["node"], "note": int(sound["note"])})
        elif sound is not None or role in ("key", "bar", "tine", "pad"):
            raise ValueError(f"{_ref(part)}: unsupported sound for {role}")
    if not result:
        raise ValueError("no pitched targets in twin")
    return result
