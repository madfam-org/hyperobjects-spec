"""Small, synthetic graphs check routing and physical constraints without CAD."""

from copy import deepcopy

import pytest

import hyperobject_graph as core
from hyperobjects_sound.graph import SOUND_PACK, compile_graph, compile_program
from hyperobjects_sound.performance import attach


def candidate(n=2):
    nodes = [
        {"id": "input", "type": "drive"},
        {"id": "probe", "type": "excite", "inputs": {"drive": "input"}},
        {
            "id": "tones",
            "type": "partials",
            "params": {"modes": [{"ratio": 1, "gain": 1, "t60_s": 1}]},
        },
        {"id": "table", "type": "resonate", "inputs": {"excitation": "probe", "modes": "tones"}},
        {
            "id": "model",
            "type": "envelope",
            "inputs": {"spectrum": "table"},
            "params": {"attack_ms": 10},
        },
    ]
    net = {
        "origin": {
            "slug": "study",
            "status": "unmeasured",
            "preset": "defaults",
            "repository": "https://example.org/music/commons",
            "commit": "a" * 40,
            "assembly": "b" * 64,
            "model": "c" * 64,
            "twin": "d" * 64,
            "licences": ["MIT"],
        },
        "family": "beam",
        "actuator": {
            "kind": "mallet",
            "contact": 0.2,
            "hardness": 0.2,
            "duration_ms": 0.4,
            "texture": 0.3,
            "edge": 0.4,
            "sustain": False,
        },
        "systems": [
            {
                "node": f"bar_{i}",
                "law": "beam",
                "note": 60,
                "hz": 262 + i,
                "attributes": {},
                "pan": 0,
                "colour": "main",
                "modes": [[262 + i, 1.0, 1.0, 0, 1, [1, 0, -1]]],
            }
            for i in range(n)
        ],
        "ports": [
            {
                "node": "key",
                "label": {"en": "A pair", "es": "Un par"},
                "note": 60,
                "controls": {},
                "sources": list(range(n)),
                "also": [],
            }
        ],
        "radiation": [],
        "properties": {"width_mm": 80},
        "response": {},
    }
    output = attach(nodes, "model", "input", net, 262)
    return net, {
        "version": "1.2.0",
        "kernel": "sound",
        "units": "mm",
        "nodes": nodes,
        "outputs": {"voice": output},
    }


def node(d, name):
    return next(n for n in d["nodes"] if n["id"] == name)


@pytest.mark.parametrize("n", [1, 2, 3, 7, 8, 9, 17, 351])
def test_core_and_order(n):
    net, d = candidate(n)
    d["nodes"].reverse()
    assert core.validate(d, SOUND_PACK) == []
    program = compile_program(d)
    assert program["instrument"] == net
    assert program["reference_hz"] == 262
    assert compile_graph(d) == program["model"]
    assert len(program["model"]["modes"]) == 1
    assert len(d["nodes"]) <= 500


def test_ports_not_file_order_determine_the_sound():
    _, d = candidate()
    pair = node(d, "join_0")
    pair["inputs"].update(left="element_1", right="element_0")
    assert compile_program(d)["instrument"]["systems"][0]["node"] == "bar_1"
    pair["inputs"]["left"] = "element_0"
    d["nodes"].remove(node(d, "element_1"))
    with pytest.raises(ValueError, match="tree"):
        compile_graph(d)


def test_actuator_is_shared_and_checked():
    _, d = candidate()
    other = deepcopy(node(d, "act"))
    other["id"] = "other"
    d["nodes"].append(other)
    node(d, "element_0")["inputs"]["act"] = "other"
    with pytest.raises(ValueError, match="same assembly"):
        compile_graph(d)
    node(d, "element_0")["inputs"]["act"] = "source"
    with pytest.raises(ValueError):
        compile_graph(d)


@pytest.mark.parametrize(
    ("where", "value"),
    [
        ("hz", float("nan")),
        ("hz", False),
        ("hz", 30000),
        ("pan", -1.3),
        ("law", "friction"),
        ("note", 128),
        ("note", True),
        ("modes", []),
        ("modes", [[270, -0.9, 1, 0, 1]]),
        ("modes", [[270, 0.3, 1, 0, 1, [32768]]]),
        ("modes", [[220, 0.3, 1, 0, 1], [170, 0.3, 1, 0, 1]]),
        (
            "motion",
            {"kind": "bore", "orders": [1], "pressure": [[1, 2]], "profile_mm": [[1, 1], [2, 1]]},
        ),
        ("motion", {"kind": "reed", "shape": [2, 1], "audio": "example"}),
        ("attributes", {"width_mm": float("inf")}),
        ("attributes", {"__proto__": 1}),
        ("attributes", {"body": ["not", "numbers"]}),
        ("node", "../other"),
        ("colour", "<img>"),
    ],
)
def test_bad_element(where, value):
    net, d = candidate()
    net["systems"][0][where] = value
    with pytest.raises(ValueError):
        compile_program(d)


def test_orphan_and_wrong_index():
    for v in ([], [0, 2], [0], [0, True], [-1, 0], [0, 1, 0]):
        net, d = candidate()
        net["ports"][0]["sources"] = v
        with pytest.raises(ValueError):
            compile_graph(d)


def test_no_acoustic_sidecar():
    _, d = candidate()
    box = node(d, "emission")["params"]
    box["structure"] = {"recording": "https://example.org/audio.wav"}
    with pytest.raises(ValueError):
        compile_graph(d)


def test_bounded_calibration():
    _, d = candidate()
    p = node(d, "voicing")["params"]
    anchor = {"level": [0, 12], "bands": [[0, 1], [12, 13]], "coherence": [0], "harmonics": []}
    p["response"] = {
        "relation": "direct",
        "ids": ["a" * 40],
        "time_ms": [1, 2],
        "bands_hz": [160, 315],
        "track_index": [1],
        "gestures": [
            {"name": "main", "count": 1, "notes": [60], "touch": [0.5], "anchors": [anchor]}
        ],
    }
    assert compile_program(d)["instrument"]["response"] == p["response"]
    anchor["bands"][0].append(2)
    with pytest.raises(ValueError):
        compile_graph(d)
    anchor["bands"][0].pop()
    p["response"]["ids"] *= 2
    with pytest.raises(ValueError):
        compile_graph(d)


def wire_example():
    net, d = candidate(1)
    row = net["systems"][0]
    row.update(
        node="string",
        law="wire",
        modes=[],
        motion={"kind": "wire", "action": "pluck", "start_mm": [0, 0, 0], "contact": 0},
        attributes={
            "length_mm": 650,
            "linear_kg_m": 0.0001,
            "tension_n": 60,
            "gauge_mm": 0.7,
            "impedance_ns_m": 0.1,
            "bending_nm2": 1e-6,
            "axial_n": 1000,
            "intended_hz": 262,
            "contact": 0,
            "dispersion": 0.0002,
        },
    )
    node(d, "element_0")["type"] = "string_span"
    contact = {"node": "string", "ends_mm": [[0, 0, 0], [650, 0, 0]], "normal": [0.5]}
    surf = {
        "node": "board",
        "rows": 2,
        "columns": 2,
        "x_mm": [0, 1],
        "y_mm": [0, 1],
        "z_mm": [0] * 4,
        "axes": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        "solid": [1] * 4,
        "order": [0],
        "scale": [2],
        "shapes": [[32767, 0, 0, -32767]],
    }
    node(d, "emission")["params"].update(
        structure={"surface": surf, "airflow": [0.1], "contacts": [contact]},
        radiation=[[100, 0.5, 1, 0, 0]],
    )
    return d, row, contact


def test_string_length_and_referenced_hammer_are_validated():
    d, row, contact = wire_example()
    assert compile_program(d)["instrument"]["structure"]["contacts"] == [contact]
    row["attributes"]["strike"] = 1.01
    with pytest.raises(ValueError, match="outside"):
        compile_graph(d)
    row["attributes"]["strike"] = 0.35
    row["motion"]["start_mm"] = [1, 0, 0]
    with pytest.raises(ValueError, match="length"):
        compile_graph(d)
    row["attributes"]["length_mm"] = 649
    row["motion"]["hammer"] = 0
    with pytest.raises(ValueError, match="impulses"):
        compile_graph(d)


def test_program_cli(tmp_path):
    import json

    from hyperobjects_sound.cli import main

    net, d = candidate()
    f = tmp_path / "sound.graph.json"
    f.write_text(json.dumps(d))
    out = tmp_path / "program.json"
    args = ["program", str(f), "--out", str(out)]
    assert main(args) == 0
    assert json.loads(out.read_bytes())["instrument"] == net
    assert main(args) == 2
    out.unlink()
    assert main([*args, "--twin", str(tmp_path / "missing")]) != 0
    assert not out.exists()


def pair(program):
    origin = program["instrument"]["origin"]
    twin = {
        "nodes": [{"name": s} for s in ("bar_0", "bar_1", "key")],
        **{k: origin[k] for k in ("slug", "preset", "status")},
    }
    cert = {
        "source": {"type": "assembly", "repository": origin["repository"], "commit": "a" * 40},
        "assembly_digest": origin["assembly"],
        "model": {"sha256": origin["model"]},
        "twin": {"sha256": origin["twin"]},
        "cartridges": [{"licence": "MIT"}],
    }
    return twin, cert


def test_program_checks_assembly_identity_and_port_names():
    from hyperobjects_sound.performance import check_geometry

    net, d = candidate()
    program = compile_program(d)
    twin, cert = pair(program)
    check_geometry(program, twin, cert)
    for k in net["origin"]:
        altered = deepcopy(program)
        altered["instrument"]["origin"][k] = None
        with pytest.raises(ValueError, match="disagree"):
            check_geometry(altered, twin, cert)
    twin["nodes"].pop()
    with pytest.raises(ValueError, match="missing"):
        check_geometry(program, twin, cert)


def test_wire_binding_checks_the_kind_and_endpoints():
    from hyperobjects_sound.performance import check_geometry

    d, _, contact = wire_example()
    program = compile_program(d)
    twin, cert = pair(program)
    twin["playables"] = []
    twin["nodes"] = [
        {"name": name, "source": {"type": "cartridge"}} for name in ("key", "board", "string")
    ]
    with pytest.raises(ValueError, match="expected a string"):
        check_geometry(program, twin, cert)
    twin["nodes"][-1]["source"] = {"type": "standard", "key": "instrument-string"}
    check_geometry(program, twin, cert)
    start, end = contact["ends_mm"]
    twin["playables"] = [
        {"node": "string", "role": "string", "contact": {"origin": start}, "saddle": end}
    ]
    check_geometry(program, twin, cert)
    twin["playables"][0]["saddle"] = [640, 0, 0]
    with pytest.raises(ValueError, match="wire endpoints"):
        check_geometry(program, twin, cert)


def test_modes_need_an_orthogonal_frame_and_material():
    d, _, _ = wire_example()
    surface = node(d, "emission")["params"]["structure"]["surface"]
    surface["axes"][0] = [0, 1, 0]
    with pytest.raises(ValueError, match="orthogonal"):
        compile_graph(d)
    surface["axes"][0] = [1, 0, 0]
    surface["solid"] = [0] * 4
    with pytest.raises(ValueError, match="empty surface"):
        compile_graph(d)
