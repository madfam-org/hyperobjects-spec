"""Native sound nodes, from a synthetic cartridge to the PCM of a played voice."""

import io
import json
import struct
import wave

import pytest

import hyperobject_graph as core
from graph_census import census, gate_problems
from hyperobjects_schemas.generator_output import canonical_json
from hyperobjects_sound import _BANK, build_bank, catalog, response
from hyperobjects_sound.graph import SOUND_PACK, compile_graph
from hyperobjects_sound.render import render_wav
from sound_fixture import write_pack


@pytest.fixture
def graph():
    return {
        "kernel": "sound", "version": "1.2.0", "units": "mm", "outputs": {"voice": "final"},
        "nodes": [
            {"id": "start", "type": "drive"},
            {"id": "hit", "type": "pluck", "inputs": {"drive": "start"},
             "params": {"from_saddle_mm": 60}},
            {"id": "tones", "type": "partials", "params": {"modes": [
                {"ratio": 1, "gain": 1, "t60_s": 0.4},
                {"ratio": 2, "gain": 0.3, "t60_s": 0.24},
            ]}},
            {"id": "damping", "type": "decay", "params": {"factor": 0.5},
             "inputs": {"modes": "tones"}},
            {"id": "body", "type": "resonate", "inputs": {"excitation": "hit", "modes": "damping"}},
            {"id": "final", "type": "envelope", "params": {"attack_ms": 3},
             "inputs": {"spectrum": "body"}},
        ],
    }


def node(graph, name):
    return next(n for n in graph["nodes"] if n["id"] == name)


def write_cartridge(folder, graph):
    folder.mkdir(parents=True)
    metadata = {
        "contract": "sound.complex.v1", "slug": folder.name, "version": "1.0.0",
        "name": {"en": "Study", "es": "Estudio"}, "licence": None,
        "basis": "Synthetic test values.", "graph_file": "sound.graph.json",
    }
    (folder / "project.json").write_text(json.dumps(metadata))
    (folder / "sound.graph.json").write_text(json.dumps(graph))
    return folder


@pytest.fixture
def cartridge(tmp_path, graph):
    return write_cartridge(tmp_path / "sounds" / "study", graph)


def test_sound_pack_and_order_independent_law(graph):
    assert isinstance(SOUND_PACK, core.NodePack)
    assert core.validate(graph, SOUND_PACK) == []
    catalogue = core.export_catalogue(SOUND_PACK)
    assert catalogue["kernel"] == "sound"
    assert core.catalogue_from_json(catalogue) == (SOUND_PACK.catalogue(), SOUND_PACK.param_kinds())
    expected = {
        "excitation": {"kind": "pluck", "role": "string", "from_saddle_mm": 60},
        "attack_ms": 3,
        "modes": [{"ratio": 1, "gain": 1, "t60_s": 0.2},
                  {"ratio": 2, "gain": 0.3, "t60_s": 0.12}],
    }
    assert compile_graph(graph) == expected
    graph["nodes"].reverse()
    assert compile_graph(graph) == expected
    node(graph, "hit").update(type="strike", params={"role": "tine"})
    assert compile_graph(graph) == {**expected, "excitation": {"kind": "strike", "role": "tine"}}


def test_excite_uses_only_the_driving_frequency(graph, tmp_path):
    catalogue = core.export_catalogue(SOUND_PACK)
    assert catalogue["nodes"]["excite"] == {
        "output": "excitation", "inputs": {"drive": {"type": "drive"}}, "params": {},
    }
    node(graph, "hit").update(type="excite")
    node(graph, "hit").pop("params")
    node(graph, "tones")["params"]["modes"][1]["ratio"] = 1.75
    graph["meta"] = {"study": {"label": "Synthetic resonance"}}
    folder = write_cartridge(tmp_path / "resonance", graph)
    source, = catalog(folder)
    assert source["excitation"] == {"kind": "excite", "role": "probe"}
    assert source["graph"]["meta"] == graph["meta"]
    assert census(tmp_path)[0].status == "native"
    result = response(source, 200)
    assert [mode["hz"] for mode in result["modes"]] == [200, 350]
    assert "length_mm" not in result
    with pytest.raises(ValueError, match="length_mm"):
        response(source, 200, 650)


@pytest.mark.parametrize("edit", [
    {"inputs": {}}, {"inputs": {"drive": "tones"}}, {"params": {"role": "probe"}},
    {"params": {"from_saddle_mm": 60}},
])
def test_excite_requires_one_drive_and_no_parameters(graph, edit):
    node(graph, "hit").update(type="excite", params={})
    node(graph, "hit").update(edit)
    with pytest.raises(ValueError):
        compile_graph(graph)


def test_probe_cannot_supply_an_instrument_voice(cartridge, graph, tmp_path):
    root, pack = cartridge.parent, tmp_path / "pack"
    write_pack(pack)
    bank = build_bank(root, pack)
    node(graph, "hit").update(type="excite", params={})
    probe = write_cartridge(root / "probe", graph)
    assert canonical_json(build_bank(root, pack)) == canonical_json(bank)
    with pytest.raises(ValueError, match="no sound complex for string"):
        build_bank(probe, pack)
    bank["complexes"][0]["source"], = catalog(probe)
    assert not _BANK.is_valid(bank)


def test_census_checks_one_connected_voice_and_the_compiled_values(cartridge, graph):
    row, = census(cartridge.parent)
    assert (row.kernel, row.engine, row.status) == ("sound", "graph", "native")
    voice, = row.modes
    assert (voice.id, voice.renders, voice.nodes) == ("voice", "graph", 6)
    assert gate_problems([row], []) == []
    assert census(cartridge.parent, packs={})[0].status == "broken"
    node(graph, "tones")["params"]["modes"][0]["ratio"] = 0
    (cartridge / "sound.graph.json").write_text(json.dumps(graph))
    broken, = census(cartridge.parent)
    assert broken.status == "broken"
    assert gate_problems([broken], [])
    (cartridge / "sound.graph.json").unlink()
    assert census(cartridge.parent)[0].status == "broken"


@pytest.mark.parametrize(("edit", "code"), [
    (lambda g: g.update(kernel="solid"), "kernel"),
    (lambda g: g.update(units="cm"), "units"),
    (lambda g: node(g, "start").update(type="script"), "script-node"),
    (lambda g: node(g, "hit").update(type="unknown"), "node"),
    (lambda g: node(g, "final").update(id="body"), "node"),
    (lambda g: node(g, "body")["inputs"].pop("modes"), "unbound-input"),
    (lambda g: node(g, "hit")["inputs"].update(drive="elsewhere"), "dangling-ref"),
    (lambda g: node(g, "body")["inputs"].update(excitation="tones"), "socket-type"),
    (lambda g: node(g, "damping")["inputs"].update(modes="damping"), "cycle"),
    (lambda g: g["outputs"].update(voice="body"), "socket-type"),
    (lambda g: node(g, "final")["params"].update(attack_ms={"expr": "2 + 1"}), "expression"),
])
def test_core_checks_run_before_compilation(graph, edit, code):
    edit(graph)
    with pytest.raises(core.GraphCoreError) as error:
        compile_graph(graph)
    assert error.value.code == code


@pytest.mark.parametrize("edit", [
    lambda g: g["outputs"].update(extra="final"),
    lambda g: g.update(parameters={}),
    lambda g: g["nodes"].append({"id": "unused", "type": "drive"}),
    lambda g: node(g, "body")["inputs"].update(modes="tones"),  # bypassed damping
    lambda g: node(g, "hit").pop("params"),
    lambda g: node(g, "damping")["params"].update(factor=True),
    lambda g: node(g, "damping")["params"].update(factor=0),
    lambda g: node(g, "tones")["params"]["modes"].clear(),
    lambda g: node(g, "tones")["params"]["modes"][0].update(t60_s="slow"),
])
def test_pack_rejects_invalid_or_dead_operations(graph, edit):
    edit(graph)
    with pytest.raises(ValueError):
        compile_graph(graph)


def test_folded_decay_must_stay_in_the_voice_range(cartridge, graph):
    # The factor is legal on its own but reduces the second mode below 60 ms.
    node(graph, "damping")["params"]["factor"] = 0.2
    (cartridge / "sound.graph.json").write_text(json.dumps(graph))
    with pytest.raises(ValueError, match="t60_s"):
        catalog(cartridge)


@pytest.mark.parametrize("field", ["graph", "excitation", "attack_ms", "modes", "graph_file"])
def test_manifest_cannot_override_graph_or_read_a_different_path(cartridge, field):
    path = cartridge / "project.json"
    fields = json.loads(path.read_bytes())
    fields[field] = "../other.json" if field == "graph_file" else None
    path.write_text(json.dumps(fields))
    with pytest.raises(ValueError, match="graph"):
        catalog(cartridge)


def test_missing_or_linked_graph_is_refused(cartridge, tmp_path):
    path = cartridge / "sound.graph.json"
    moved = path.rename(tmp_path / "other.json")
    with pytest.raises(ValueError, match="sound.graph.json"):
        catalog(cartridge)
    path.symlink_to(moved)
    with pytest.raises(ValueError, match="sound.graph.json"):
        catalog(cartridge)


@pytest.mark.parametrize("edit", [
    lambda source: source.update(attack_ms=2),
    lambda source: source["excitation"].update(from_saddle_mm=30),
    lambda source: source["modes"][1].update(gain=0.2),
    lambda source: node(source["graph"], "damping")["params"].update(factor=1),
])
def test_a_probe_cannot_play_a_stale_compilation(cartridge, edit):
    source, = catalog(cartridge)
    edit(source)
    with pytest.raises(ValueError, match="graph"):
        response(source, 110, 650)


def test_bank_coordinates_replay_the_same_modes_in_the_lab(cartridge, tmp_path):
    pack = tmp_path / "pack"
    write_pack(pack)
    # Exercise both the fanned string's nonintegral length and frequency rounding.
    item = build_bank(cartridge, pack, reference_hz=441.123456789)["complexes"][0]
    for voice in item["voices"]:
        probe = response(item["source"], voice["fundamental_hz"], voice["length_mm"])
        assert voice["modes"] == probe["modes"]


def test_damping_changes_the_bank_and_the_audible_decay(cartridge, graph, tmp_path):
    pack = tmp_path / "pack"
    write_pack(pack)
    damped = build_bank(cartridge, pack)["complexes"][0]
    node(graph, "damping")["params"]["factor"] = 1
    (cartridge / "sound.graph.json").write_text(json.dumps(graph))
    ringing = build_bank(cartridge, pack)["complexes"][0]
    assert damped["source_sha256"] != ringing["source_sha256"]
    assert ringing["source"]["graph"] == graph

    def peak_after_50_ms(item):
        voice = item["voices"][0]
        assert voice["fundamental_hz"] == 110
        with wave.open(io.BytesIO(render_wav(voice))) as audio:
            audio.setpos(audio.getframerate() // 20)
            return max(map(abs, struct.unpack("<480h", audio.readframes(480))))

    assert peak_after_50_ms(damped) < peak_after_50_ms(ringing) / 2
