"""Sound reads the named geometry of a twin, without rebuilding CAD."""

import hashlib
import json
import math

import pytest

from hyperobjects_sound.twin import load_twin, read_object, targets
from sound_fixture import write_pack


def test_pack_and_named_stops(tmp_path):
    expected = write_pack(tmp_path)
    twin, provenance = load_twin(tmp_path)
    assert twin == expected
    assert provenance == json.loads((tmp_path / "PROVENANCE.json").read_bytes())
    string, fret = twin["playables"]
    string["component"], fret["component"] = "neck", "board"
    span = math.hypot(650, 6, 8)
    assert targets(twin) == [
        {"role": "string", "node": "board", "target": {"playable": "neck/string_1"},
         "note": 45, "length_mm": span},
        {"role": "string", "node": "board", "target": {"playable": "neck/string_1",
                                                      "fret": "board/octave"},
         "note": 57, "length_mm": span / 2},
    ]


@pytest.mark.parametrize("raw", [
    b'{"pitch": 440, "pitch": 442}', b'{"a": 1e999}', b'{"a": NaN}', b'[]',
])
def test_refuse_ambiguous_or_nonfinite_objects(raw):
    with pytest.raises(ValueError):
        read_object(raw)


@pytest.mark.parametrize("edit", [
    lambda twin: twin.update(units="cm"),
    lambda twin: twin["nodes"][0].update(name="new_board"),
    lambda twin: twin["model"].update(sha256="1" * 64),
])
def test_even_a_matching_digest_needs_the_schema_and_model(tmp_path, edit):
    twin = write_pack(tmp_path)
    edit(twin)
    proof = tmp_path / "PROVENANCE.json"
    doc = json.loads(proof.read_bytes())
    raw = json.dumps(twin).encode()
    (tmp_path / doc["twin"]["file"]).write_bytes(raw)
    doc["twin"]["sha256"] = hashlib.sha256(raw).hexdigest()
    proof.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        load_twin(tmp_path)


@pytest.mark.parametrize("suffix", ["*.glb", "*.twin.json"])
def test_changed_or_linked_pack_member(tmp_path, suffix):
    write_pack(tmp_path)
    file = next(tmp_path.glob(suffix))
    original = file.rename(tmp_path / "original")
    file.symlink_to(original)
    with pytest.raises(ValueError, match="regular file"):
        load_twin(tmp_path)
    file.unlink()
    file.write_bytes(original.read_bytes() + b" ")
    with pytest.raises(ValueError, match="sha256"):
        load_twin(tmp_path)


@pytest.mark.parametrize("edit", [
    lambda d: d["twin"].update(file="../other.twin.json"),
    lambda d: d["source"].update(clean=False),
    lambda d: d["source"].update(commit="short"),
    lambda d: d["cartridges"][0].update(commit="c" * 40),
    lambda d: d["cartridges"][0].update(licence="CC-BY-NC-ND-4.0"),
    lambda d: d["cartridges"][0].update(status="measured"),
])
def test_unusable_provenance(tmp_path, edit):
    write_pack(tmp_path)
    path = tmp_path / "PROVENANCE.json"
    doc = json.loads(path.read_bytes())
    edit(doc)
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        load_twin(tmp_path)


@pytest.mark.parametrize("edit", [
    lambda s, f: s["frets"][0].update(point=[325, 2, 11]),
    lambda s, f: s["frets"][0].update(note=58),
    lambda s, f: s["frets"][0].update(distance=325),
    lambda s, f: s["frets"].clear(),
    lambda s, f: s.update(saddle=s["contact"]["origin"]),
    lambda s, f: f.update(id="other"),
    lambda s, f: f.update(id=s["id"]),
    lambda s, f: f.update(node="absent"),
])
def test_invalid_or_ambiguous_stop(tmp_path, edit):
    twin = write_pack(tmp_path)
    edit(*twin["playables"])
    with pytest.raises(ValueError):
        targets(twin)


def test_fixed_notes_controls_and_percussion(tmp_path):
    twin = write_pack(tmp_path)
    _, fret = twin["playables"]
    silent = {**fret, "role": "pedal", "id": "sustain"}
    del silent["sound"]
    keys = [dict(silent, role=role, id=role, sound={"note": 60})
            for role in ("key", "bar", "tine")]
    twin["playables"] = [silent, *keys]
    assert targets(twin) == [
        {"target": {"playable": p["id"]}, "node": "board", "role": p["role"], "note": 60}
        for p in keys
    ]
    keys[-1]["sound"] = {"percussion": "acoustic-snare", "note": 38}
    with pytest.raises(ValueError, match="unsupported sound"):
        targets(twin)


def test_short_strings_use_only_their_own_reachable_crossings(tmp_path):
    import copy

    pack = write_pack(tmp_path)
    string, fret = pack["playables"]
    start = copy.deepcopy(fret)
    start["id"] = "fifth"
    start["sound"]["index"] = 5
    fret["id"] = "seventeen"
    fret["sound"]["index"] = 17
    scale = 650 * 2 ** (5 / 12)
    fret["sound"]["scale_length"] = start["sound"]["scale_length"] = scale
    string["frets"][0]["fret"] = "seventeen"
    string["sound"]["nut_fret"] = 5
    pack["playables"].append(start)
    assert [row["note"] for row in targets(pack)] == [45, 57]
    start["sound"]["scale_length"] += 3
    with pytest.raises(ValueError, match="inconsistent"):
        targets(pack)
    pack["playables"].pop()
    with pytest.raises(ValueError, match="missing nut fret"):
        targets(pack)
