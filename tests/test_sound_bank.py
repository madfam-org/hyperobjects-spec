"""A local sound commons paired with a generated, mesh-free instrument twin."""

import hashlib
import json
import math

import pytest

from hyperobjects_schemas.generator_output import canonical_json
from hyperobjects_sound import bank_from_catalog, build_bank, catalog, validate_complex, voice_for
from hyperobjects_sound.cli import main
from hyperobjects_sound.render import render_wav
from hyperobjects_sound.twin import load_twin
from sound_fixture import write_pack
from y4d_spec.twin import TwinPack, write


def source(slug="pluck", role="string"):
    excitation = {"kind": "strike", "role": role}
    if role == "string":
        excitation.update(kind="pluck", from_saddle_mm=math.hypot(650, 6, 8) / 4)
    return {
        "contract": "sound.complex.v1", "slug": slug, "version": "1.0.0",
        "name": {"en": "Two modes", "es": "Dos modos"}, "licence": None,
        "basis": "Synthetic modes for a test.", "excitation": excitation, "attack_ms": 1,
        "modes": [{"ratio": 1, "gain": 0.5, "t60_s": 0.12},
                  {"ratio": 2, "gain": 0.5, "t60_s": 0.06}],
    }


def save(root, document):
    path = root / document["slug"] / "project.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    kind = document["excitation"]["kind"]
    params = {k: v for k, v in document["excitation"].items()
              if k == ("from_saddle_mm" if kind == "pluck" else "role")}
    graph = {"version": "1.2", "kernel": "sound", "outputs": {"voice": "out"}, "nodes": [
        {"id": "drive", "type": "drive"},
        {"id": "hit", "type": kind, "params": params, "inputs": {"drive": "drive"}},
        {"id": "shape", "type": "partials", "params": {"modes": document["modes"]}},
        {"id": "body", "type": "resonate", "inputs": {"excitation": "hit", "modes": "shape"}},
        {"id": "out", "type": "envelope", "inputs": {"spectrum": "body"},
         "params": {"attack_ms": document["attack_ms"]}},
    ]}
    fields = {k: v for k, v in document.items() if k not in ("excitation", "modes", "attack_ms")}
    path.write_text(json.dumps(dict(fields, graph_file="sound.graph.json")))
    path.with_name("sound.graph.json").write_text(json.dumps(graph))
    return path


@pytest.fixture
def pair(tmp_path):
    root, pack = tmp_path / "sounds", tmp_path / "pack"
    write_pack(pack)
    save(root, source())
    return root, pack


@pytest.mark.parametrize("edit", [
    lambda s: s.update(fundamental_hz=440),
    lambda s: s.update(name={"en": "Missing translation"}),
    lambda s: s.update(basis=" "),
    lambda s: s.update(attack_ms=math.nan),
    lambda s: s["excitation"].update(role="bar"),
    lambda s: s["excitation"].update(from_saddle_mm=0),
    lambda s: s["modes"][0].update(ratio=2),
    lambda s: s["modes"][1].update(ratio=1),
    lambda s: s["modes"][1].update(ratio=1.5),
    lambda s: s["modes"][1].update(t60_s=0),
])
def test_invalid_source(edit):
    document = source()
    edit(document)
    with pytest.raises(ValueError):
        validate_complex(document)


def test_catalog_fails_on_missing_misnamed_linked_or_ambiguous_source(pair):
    root, _ = pair
    path = root / "pluck" / "project.json"
    original = path.rename(root / "copy")
    with pytest.raises(ValueError):
        catalog(root)
    path.symlink_to(original)
    with pytest.raises(ValueError):
        catalog(root)
    path.unlink()
    path.write_text(json.dumps(source("other")))
    with pytest.raises(ValueError, match="slug"):
        catalog(root)
    path.write_text('{"slug": 1, ' + original.read_text()[1:])
    with pytest.raises(ValueError, match="duplicate"):
        catalog(root)


def test_reproducible_sources_and_provenance(pair):
    root, pack = pair
    save(root, source("bright"))
    save(root, source("keys", "key"))
    bank = build_bank(root, pack)
    assert bank_from_catalog(reversed(catalog(root)), pack) == bank
    with pytest.raises(ValueError, match="duplicate"):
        bank_from_catalog(catalog(root)*2, pack)
    assert (bank["contract"], bank["status"], bank["sample_rate"]) == (
        "instrument.sound.v1", "simulated", 48000
    )
    assert [c["source"]["slug"] for c in bank["complexes"]] == ["bright", "pluck"]
    item = bank["complexes"][1]
    assert item["source_sha256"] == hashlib.sha256(canonical_json(item["source"])).hexdigest()
    geometry = bank["geometry"]
    proof = json.loads((pack / "PROVENANCE.json").read_bytes())
    assert geometry["status"] == "unmeasured"
    assert geometry["cartridges"][0]["licence"] == "CERN-OHL-W-2.0"
    assert geometry["commit"] == proof["source"]["commit"]
    for kind in ["twin", "model"]:
        assert geometry[f"{kind}_sha256"] == proof[kind]["sha256"]
    # Different order, whitespace and integral float spelling give the same bank bytes.
    path = root / "pluck" / "project.json"
    save(root, dict(source(), attack_ms=1.0))
    path.write_text(json.dumps(json.loads(path.read_bytes()), sort_keys=True, indent=4))
    assert canonical_json(build_bank(root, pack)) == canonical_json(bank)
    assert catalog(path.parent) == [item["source"]]


def test_same_pluck_position_hits_a_node_only_on_the_stopped_string(pair):
    bank = build_bank(*pair)
    assert len(bank["complexes"][0]["voices"]) == 2
    opened = voice_for(bank, "pluck", "string_1")
    stopped = voice_for(bank, "pluck", "string_1", "octave")
    assert [opened["fundamental_hz"], stopped["fundamental_hz"]] == [110, 220]
    assert opened["length_mm"] == pytest.approx(2 * stopped["length_mm"])
    first, second = opened["modes"]
    assert second["hz"] == 220
    assert first["gain"] + second["gain"] == pytest.approx(0.9)
    assert first["gain"] / second["gain"] == pytest.approx(math.sqrt(0.5))
    assert stopped["modes"] == [{"hz": 220, "gain": 0.9, "t60_s": 0.12}]


def test_pluck_must_be_within_every_sounding_segment(pair):
    root, pack = pair
    document = source()
    document["excitation"]["from_saddle_mm"] = 400
    save(root, document)
    with pytest.raises(ValueError, match="outside"):
        build_bank(root, pack)


@pytest.mark.parametrize("role", ["key", "bar", "tine"])
def test_partial_coverage_and_pitched_strikes(pair, role):
    root, pack = pair
    twin, proof = load_twin(pack)
    model = (pack / twin["model"]["file"]).read_bytes()
    for component in ("left", "right"):
        twin["playables"].append(dict(
            twin["playables"][1], role=role, id="face", component=component,
            movement={"mode": "strike"}, sound={"note": 69},
        ))
    write(TwinPack(twin["slug"], twin["preset"], model, twin, proof, {}), pack)
    with pytest.raises(ValueError, match=role):
        build_bank(root, pack)
    strike = source("strike", role)
    strike["modes"][1]["ratio"] = 2.5
    strike["modes"].append({"ratio": 60, "gain": 0.1, "t60_s": 0.08})
    save(root, strike)
    bank = build_bank(root, pack)
    voice = voice_for(bank, "strike", "left/face")
    assert "length_mm" not in voice
    assert [m["hz"] for m in voice["modes"]] == [440, 1100]  # 26.4 kHz omitted.
    with pytest.raises(ValueError, match="ambiguous"):
        voice_for(bank, "strike", "face")


def test_cli_check_build_verify_and_render(pair, tmp_path, capsys):
    root, pack = pair
    bank, wav = tmp_path / "bank.json", tmp_path / "sound.wav"
    args = [str(root), "--twin", str(pack)]
    assert main(["check", str(root)]) == 0
    assert "local draft" in capsys.readouterr().out
    assert main(["build", *args, "--out", str(bank)]) == 0
    assert "voices=2" in capsys.readouterr().out
    assert main(["verify", *args, "--bank", str(bank)]) == 0
    assert main(["render", *args, "--out", str(wav), "--complex", "pluck", "--playable",
                 "string_1", "--fret", "octave", "--velocity", "0.3"]) == 0
    voice = voice_for(json.loads(bank.read_bytes()), "pluck", "string_1", "octave")
    assert wav.read_bytes() == render_wav(voice, 0.3)
    save(root, dict(source(), attack_ms=2))
    assert main(["verify", *args, "--bank", str(bank)]) == 1
    assert "differs" in capsys.readouterr().err


def test_cli_refuses_existing_output_pack_writes_and_invalid_targets(pair, tmp_path):
    root, pack = pair
    args = [str(root), "--twin", str(pack)]
    manifest = root / "pluck" / "project.json"
    before = manifest.read_bytes()
    assert main(["build", *args, "--out", str(manifest)]) == 2
    assert manifest.read_bytes() == before
    inside = pack / "bank.json"
    assert main(["build", *args, "--out", str(inside)]) == 1
    assert not inside.exists()
    wav = tmp_path / "bad.wav"
    render = ["render", *args, "--complex", "pluck", "--playable", "string_1", "--out", str(wav)]
    assert main([*render, "--fret", "absent"]) == 1
    assert main([*render, "--velocity", "nan"]) == 1
    assert not wav.exists()


def test_raw_frequency_and_exported_reference_share_the_spectrum(pair):
    from hyperobjects_sound import response

    bank = build_bank(*pair, reference_hz=432)
    assert bank["reference_hz"] == 432
    voice = voice_for(bank, "pluck", "string_1")
    assert voice["fundamental_hz"] == 108 and voice["note"] == 45
    assert voice["modes"] == response(source(), 108, math.hypot(650, 6, 8))["modes"]
    assert response(source(role="tine"), 123.45)["fundamental_hz"] == 123.45
    with pytest.raises(ValueError, match="strings only"):
        response(source(role="tine"), 123.45, 650)
    for invalid in (0, True, math.inf, math.nan, 40000):
        with pytest.raises(ValueError):
            response(source(), invalid, 650)
        with pytest.raises(ValueError):
            build_bank(*pair, reference_hz=invalid)
    with pytest.raises(ValueError, match="length_mm"):
        response(source(), 440)
