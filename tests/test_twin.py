"""Twin packs (`y4d-spec twin build`, `y4d_spec.twin`).

The packer is standard library only and is tested on a glTF written here. The builder is
tested on the playable-part fixture, alone and strung as an assembly from two test parts.
"""

from __future__ import annotations

import json
import math
import shutil
import struct
from pathlib import Path

import pytest

from hyperobjects_schemas import load
from y4d_spec import twin
from y4d_spec.assembly.transforms import apply_point
from y4d_spec.constraint_dialect import broken_constraints
from y4d_spec.instrument import fret_distance
from y4d_spec.twin import glb

FIXTURES = Path(__file__).parent / "fixtures"
CARTRIDGE = FIXTURES / "instrument" / "one-string-trainer"
ASSEMBLY = FIXTURES / "twin" / "trainer-assembly" / "assembly.json"
PARTS = FIXTURES / "twin" / "parts"


# ── the packer ───────────────────────────────────────────────────────────────────────


def raw_glb(parts: dict[str, list[tuple]], root: str = "thing") -> bytes:
    """A glTF as OCCT writes one: float positions and normals, one primitive per face (here
    one triangle each), nodes under a root that turns Z up into Y up."""
    blob, views, accessors, meshes, nodes = b"", [], [], [], [
        {"name": root, "rotation": [-0.7071068, 0, 0, 0.7071068], "children": []}]
    for name, triangles in parts.items():
        prims = []
        for tri in triangles:
            first = len(accessors)
            for data in (tri, [(0.0, 0.0, 1.0)] * 3):
                packed = b"".join(struct.pack("<fff", *v) for v in data)
                views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(packed)})
                accessors.append({"bufferView": len(views) - 1, "componentType": 5126,
                                  "count": 3, "type": "VEC3"})
                blob += packed
            prims.append({"attributes": {"POSITION": first, "NORMAL": first + 1}})
        meshes.append({"primitives": prims})
        nodes.append({"name": name, "mesh": len(meshes) - 1})
        nodes[0]["children"].append(len(nodes) - 1)
    js = json.dumps({"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
                     "nodes": nodes, "meshes": meshes, "accessors": accessors,
                     "bufferViews": views, "buffers": [{"byteLength": len(blob)}]}).encode()
    js += b" " * (-len(js) % 4)
    return (struct.pack("<III", 0x46546C67, 2, 28 + len(js) + len(blob))
            + struct.pack("<II", len(js), 0x4E4F534A) + js
            + struct.pack("<II", len(blob), 0x004E4942) + blob)


def points_of(data: bytes) -> dict[str, list[tuple]]:
    """Every node's vertices in the root's frame, through its own transform."""
    doc, binary = glb.read_glb(data)
    out = {}
    for i in doc["nodes"][0]["children"]:
        node = doc["nodes"][i]
        prim = doc["meshes"][node["mesh"]]["primitives"][0]
        x, y, z, w = node.get("rotation", (0, 0, 0, 1))
        move, scale = node.get("translation", (0, 0, 0)), node["scale"][0]
        rows = ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
                (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
                (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))
        out[node["name"]] = [
            tuple(sum(r * v * scale for r, v in zip(row, p, strict=True)) + m
                  for row, m in zip(rows, move, strict=True))
            for p in glb._accessor(doc, binary, prim["attributes"]["POSITION"])]
    return out


SQUARE = [((0, 0, 0), (10, 0, 0), (10, 10, 0)), ((0, 0, 0), (10, 10, 0), (0, 10, 0))]


def test_faces_are_welded_and_counted():
    packed, info = glb.pack(raw_glb({"plate": SQUARE}), "thing", "twin")
    assert info["per_part"]["plate"] == {"vertices_in": 6, "vertices": 4, "triangles": 2,
                                         "step_mm": 0.01}
    assert info["summary"]["bytes"] == len(packed)
    doc, _binary = glb.read_glb(packed)
    assert doc["extensionsRequired"] == ["KHR_mesh_quantization"] and "materials" not in doc
    assert doc["nodes"][0]["rotation"][0] == pytest.approx(-0.7071068)
    assert glb.node_names(packed) == ["plate"]
    corners = {tuple(round(v, 6) for v in p) for p in points_of(packed)["plate"]}
    assert corners == {(0, 0, 0), (0, 10, 0), (10, 0, 0), (10, 10, 0)}


def test_a_flat_triangle_is_dropped():
    sliver = ((0, 0, 0), (10, 0, 0), (10, 0.001, 0))
    _packed, info = glb.pack(raw_glb({"plate": [*SQUARE, sliver]}), "thing", "twin")
    assert info["summary"]["triangles"] == 2


@pytest.mark.parametrize(("length", "step"), [(300, 0.01), (650, 0.01), (1000, 0.02)])
def test_a_long_part_is_centred_then_stepped(length, step):
    tri = [((0, 0, 0), (length, 0, 0), (length, 1, 0))]
    packed, info = glb.pack(raw_glb({"string": tri}), "thing", "twin")
    assert info["per_part"]["string"]["step_mm"] == step
    for got, wanted in zip(sorted(points_of(packed)["string"]), sorted(tri[0]), strict=True):
        assert got == pytest.approx(wanted, abs=step)


@pytest.mark.parametrize("length", [10, 900])
@pytest.mark.parametrize("matrix", [
    ((1, 0, 0, 5), (0, 1, 0, -3), (0, 0, 1, 2), (0, 0, 0, 1)),
    ((0, -1, 0, 0), (1, 0, 0, 0), (0, 0, 1, 7), (0, 0, 0, 1)),
    ((1, 0, 0, 0), (0, -1, 0, 0), (0, 0, -1, 0), (0, 0, 0, 1)),
    ((-1, 0, 0, 0), (0, 1, 0, 0), (0, 0, -1, 1), (0, 0, 0, 1)),
    ((-1, 0, 0, 0), (0, -1, 0, 0), (0, 0, 1, 1), (0, 0, 0, 1)),
    ((0, 1, 0, 0), (1, 0, 0, 0), (0, 0, -1, 0), (0, 0, 0, 1)),
    ((0, -1, 0, 0), (-1, 0, 0, 0), (0, 0, -1, 0), (0, 0, 0, 1)),
    ((0, 0, 1, 4), (1, 0, 0, 5), (0, 1, 0, 6), (0, 0, 0, 1)),
    ((0.6, 0, 0.8, 1), (0, 1, 0, 0), (-0.8, 0, 0.6, 0), (0, 0, 0, 1)),
])
def test_a_placed_node_lands_where_its_matrix_says(matrix, length):
    tri = [((0, 0, 0), (length, 0, 0), (length, 4, 2))]
    packed, _info = glb.pack(raw_glb({"part": tri}), "thing", "twin", {"part": matrix})
    got = points_of(packed)["part"]
    for want in (apply_point(matrix, p) for p in tri[0]):
        assert min(math.dist(g, want) for g in got) < 0.02, (want, got)


def test_one_shape_twice_is_one_mesh():
    packed, info = glb.pack(raw_glb({"a": SQUARE, "b": SQUARE}), "thing", "twin",
                            {"b": ((1, 0, 0, 50), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1))})
    assert (info["summary"]["parts"], info["summary"]["meshes"]) == (2, 1)
    assert min(p[0] for p in points_of(packed)["b"]) == pytest.approx(50)


@pytest.mark.parametrize("data", [b"", b"glTF", b"\x00" * 40, raw_glb({"a": SQUARE})[:-4]])
def test_a_file_that_is_not_a_glb_is_refused(data):
    with pytest.raises(glb.GlbError):
        glb.pack(data, "thing", "twin")


# ── the constraints ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("rule", "holds"), [
    ("a < b", True), ("a >= b", False), ("a == 2", True), ("a != 2", False), ("a === 2", True),
    ("a + b * 2 == 8", True), ("(a + b) * 2 == 10", True), ("-a < 0 && !(b < a)", True),
    ("a > b || on", True), ("on ? a < b : a > b", True), ("!on ? a < b : a > b", False),
    ("b % a == 1", True), ("size - 1 == 622", True), ("a < b < 2", True),
    ("a / (b - 3) > 0", False), ("a < missing", False), ("a <", False), ("word == 1", False),
])
def test_a_constraint_is_read_as_the_studio_reads_it(rule, holds):
    doc = {"constraints": [{"expression": rule}]}
    values = {"a": 2, "b": 3, "on": True, "size": "623", "word": "flat"}
    found = broken_constraints(doc, values)
    assert (found == []) is holds, found
    assert all(severity == "error" for severity, _message in found)


# ── the preset file ──────────────────────────────────────────────────────────────────


def preset(tmp_path, **doc) -> Path:
    path = tmp_path / "preset.json"
    path.write_text(json.dumps({"id": "short", **doc}))
    return path


def test_a_preset_value_may_carry_its_source(tmp_path):
    read = twin.read_preset(preset(tmp_path, values={
        "scale_length": {"value": 100, "source": "a published standard"}, "fret_count": 3}))
    assert read["values"] == {"scale_length": 100, "fret_count": 3} and len(read["sha256"]) == 64
    assert twin.read_preset(None)["id"] == "defaults"


@pytest.mark.parametrize(("text", "needle"), [
    ("[", "not JSON"), ("[]", "not an object"), ('{"id": "A B"}', "hyphens"),
    ('{"id": "../x"}', "hyphens"), ('{"id": "a", "value": {}}', "does not read: value"),
    ('{"id": "a", "values": 3}', "values must be"), ('{"id": "a", "components": 3}', "components"),
])
def test_a_preset_of_the_wrong_shape_is_refused(tmp_path, text, needle):
    path = tmp_path / "p.json"
    path.write_text(text)
    with pytest.raises(twin.TwinError, match=needle):
        twin.read_preset(path)


# ── a cartridge ──────────────────────────────────────────────────────────────────────


def playables(pack) -> dict[str, dict]:
    return {p["id"]: p for p in pack.twin["playables"]}


@pytest.mark.geometry
def test_a_cartridge_becomes_a_pack(tmp_path):
    pytest.importorskip("cadquery")
    pack = twin.build(CARTRIDGE, preset(tmp_path, values={"scale_length": 100, "fret_count": 3}))
    assert glb.node_names(pack.model) == ["base", "board", "key", "pad"]
    assert pack.twin["status"] == pack.provenance["status"] == "unmeasured"
    found = playables(pack)
    assert found["key_c"]["movement"] == {
        "mode": "hinge", "origin": [0, 60, 6], "direction": [1, 0, 0], "depth": 4.0}
    assert found["snare"]["sound"] == {"percussion": "acoustic-snare", "note": 38}
    string = found["string_1"]
    assert string["node"] == "board"  # no assembly strings it: it is drawn on its board
    assert [f["index"] for f in string["frets"]] == [1, 2, 3]
    for fret in string["frets"]:
        assert fret["distance"] == pytest.approx(fret_distance(100, fret["index"]), abs=1e-4)
        assert fret["point"] == pytest.approx([fret["distance"], 0, 8])
        assert fret["note"] == 60 + fret["index"]
    # the model is the cartridge's geometry, in its own frame, in millimetres
    board = points_of(pack.model)["board"]
    assert min(p[0] for p in board) == pytest.approx(-5, abs=0.01)
    assert max(p[0] for p in board) == pytest.approx(95, abs=0.01)

    paths = twin.write(pack, tmp_path / "out")
    assert [p.name for p in paths] == ["one-string-trainer.short.glb",
                                       "one-string-trainer.short.twin.json", "PROVENANCE.json"]
    provenance = json.loads(paths[2].read_text())
    assert provenance["cartridges"][0]["licence"] == "CERN-OHL-W-2.0"
    assert provenance["model"]["bytes"] == paths[0].stat().st_size
    assert provenance["preset"]["id"] == "short"
    assert set(provenance["tools"]["sha256"]) == {
        "y4d_spec/twin/__init__.py", "y4d_spec/twin/cli.py", "y4d_spec/twin/glb.py"}


@pytest.mark.geometry
def test_the_same_inputs_give_the_same_bytes():
    pytest.importorskip("cadquery")
    assert twin.build(CARTRIDGE).model == twin.build(CARTRIDGE).model


@pytest.mark.geometry
def test_the_graph_alone_gives_the_same_twin(tmp_path):
    pytest.importorskip("cadquery")
    root = tmp_path / "one-string-trainer"
    shutil.copytree(CARTRIDGE, root)
    doc = json.loads((root / "project.json").read_text())
    for key in ("cq_file", "scad_file"):
        doc["modes"][0][key] = "trainer.graph.json"
    (root / "project.json").write_text(json.dumps(doc))
    (root / "trainer.py").unlink()
    built, script = twin.build(root), twin.build(CARTRIDGE)
    assert built.twin["playables"] == script.twin["playables"]
    assert built.counts["summary"]["parts"] == 4


def broken(tmp_path, edit) -> Path:
    root = tmp_path / "one-string-trainer"
    shutil.copytree(CARTRIDGE, root)
    doc = json.loads((root / "project.json").read_text())
    edit(doc)
    (root / "project.json").write_text(json.dumps(doc))
    return root


def shift_fret(doc):
    doc["hyperobject"]["cdg_interfaces"][1]["frame"]["origin"][0] += " + 0.5"


def declare_elsewhere(doc):
    doc["parts"].append({"id": "bell", "label": {"en": "Bell", "es": "Campana"}})
    doc["instrument"]["playables"][-1]["part"] = "bell"


@pytest.mark.geometry
@pytest.mark.parametrize(("edit", "values", "needle"), [
    (lambda doc: doc["constraints"][0].update(expression="board_t >= 7"), {}, "does not hold"),
    (lambda doc: doc["constraints"][0].update(expression="thickness >= 7"), {}, "thickness"),
    (shift_fret, {}, "fret_2.: fret 2 sits"),
    (declare_elsewhere, {}, "'bell' is rendered by no mode"),
    (lambda doc: doc["instrument"]["playables"][0]["saddle"].__setitem__(0, "120"),
     {"scale_length": 150}, "the saddle end sits 120"),
    (lambda doc: doc["instrument"]["playables"][1].update(id="snare"), {}, "declared twice"),
    (lambda doc: doc, {"fret_count": 9}, "fret_count"),
    (lambda doc: doc, {"frets": 3}, "frets"),
])
def test_it_refuses(tmp_path, edit, values, needle):
    pytest.importorskip("cadquery")
    with pytest.raises(twin.TwinError, match=needle):
        twin.build(broken(tmp_path, edit), preset(tmp_path, values=values))


@pytest.mark.geometry
def test_a_cartridge_named_after_its_only_part(tmp_path):
    pytest.importorskip("cadquery")

    def only_the_board(doc):
        doc["modes"][0]["parts"] = ["board"]
        doc["parts"] = [p for p in doc["parts"] if p["id"] == "board"]
        doc["instrument"]["structure"] = []
        doc["instrument"]["playables"] = [p for p in doc["instrument"]["playables"]
                                          if p["part"] == "board"]
        doc["project"]["slug"] = "board"

    pack = twin.build(broken(tmp_path, only_the_board))
    doc, _binary = glb.read_glb(pack.model)
    assert [n["name"] for n in doc["nodes"]] == ["board", "board"]


@pytest.mark.geometry
def test_a_part_the_point_does_not_have_is_left_out(tmp_path):
    pytest.importorskip("cadquery")

    def optional_base(doc):
        doc["instrument"]["structure"] = [{"part": "base", "present_when": "fret_count >= 3"}]
        doc["parameters"][1]["min"] = 2
        doc["instrument"]["playables"][3]["present_when"] = "fret_count >= 3"

    root = broken(tmp_path, optional_base)
    assert "base" in glb.node_names(twin.build(root).model)
    pack = twin.build(root, preset(tmp_path, values={"fret_count": 2}))
    assert "base" not in glb.node_names(pack.model)


@pytest.mark.geometry
def test_only_the_size_that_was_built_is_measured(tmp_path):
    pytest.importorskip("cadquery")

    def measure(doc):
        doc["instrument"]["measured"] = {"on": "2027-01-31", "preset": "three_frets",
                                         "record": "https://example.org/measured"}

    root = broken(tmp_path, measure)
    built = preset(tmp_path, values={"fret_count": 3, "scale_length": 100.0})
    assert twin.build(root, built).twin["status"] == "measured"
    assert twin.build(root).twin["status"] == "unmeasured"


def test_a_twin_of_bought_parts_alone_is_unmeasured():
    provenance = twin._provenance(ASSEMBLY, "x", twin.read_preset(None), [], {}, 0.2, 0.5)
    assert provenance["status"] == "unmeasured"


def test_a_movement_turns_with_its_component():
    quarter = ((0, -1, 0, 10), (1, 0, 0, 20), (0, 0, 1, 0), (0, 0, 0, 1))
    assert twin._movement({"axis": "-x", "depth": 3}, quarter) == {
        "mode": "travel", "direction": [0, -1, 0], "depth": 3}
    hinge = {"mode": "hinge", "origin": [5, 0, 0], "direction": [1, 0, 0], "depth": 4}
    assert twin._movement(hinge, quarter) == {
        "mode": "hinge", "origin": [10, 25, 0], "direction": [0, 1, 0], "depth": 4}


@pytest.mark.geometry
def test_a_part_that_raises_is_named(tmp_path):
    pytest.importorskip("cadquery")
    root = broken(tmp_path, lambda doc: doc)
    (root / "trainer.py").write_text("raise RuntimeError('no board today')")
    with pytest.raises(twin.TwinError, match="part 'base' raised RuntimeError"):
        twin.build(root)


# ── an assembly ──────────────────────────────────────────────────────────────────────


#: The size keys the assembly's mates need. They are this test's own, not vocabulary keys, so
#: the cartridge fixture does not carry them: `y4d-spec check` would refuse it.
SIZE_KEYS = {"rail": "fret-slot-test", "custom": "string-end-test"}


@pytest.fixture(scope="module")
def commons(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("commons")
    shutil.copytree(CARTRIDGE, root / CARTRIDGE.name)
    path = root / CARTRIDGE.name / "project.json"
    doc = json.loads(path.read_text())
    for interface in doc["hyperobject"]["cdg_interfaces"]:
        interface["size_key"] = SIZE_KEYS[interface["geometry_type"]]
    path.write_text(json.dumps(doc))
    return root


def build_assembly(commons, path=ASSEMBLY, preset=None):
    return twin.build(path, preset, commons=commons, standard_parts=[PARTS])


@pytest.mark.geometry
def test_an_assembly_draws_its_bought_parts_and_plays_them(commons):
    pytest.importorskip("cadquery")
    pack = build_assembly(commons)
    names = glb.node_names(pack.model)
    assert names == ["trainer__base", "trainer__board", "trainer__key", "trainer__pad",
                     "string_1", "wire_1", "wire_2", "wire_3", "wire_4"]
    assert pack.counts["summary"]["meshes"] == 6  # four wires, one mesh
    found = playables(pack)
    assert found["string_1"]["node"] == "string_1" and found["fret_3"]["node"] == "wire_3"
    assert found["key_c"]["node"] == "trainer__key"
    assert found["string_1"]["component"] == "trainer"
    sources = {n["name"]: n["source"] for n in pack.twin["nodes"]}
    assert sources["wire_1"] == {"type": "standard", "key": "test-fret-wire"}
    points = points_of(pack.model)
    for n in range(1, 5):
        xs = [p[0] for p in points[f"wire_{n}"]]
        assert (min(xs) + max(xs)) / 2 == pytest.approx(fret_distance(120, n), abs=0.02)
    assert max(p[0] for p in points["string_1"]) == pytest.approx(120, abs=0.02)
    assert len(pack.provenance["assembly_digest"]) == 64
    assert [p["key"] for p in pack.provenance["standard_parts"]] == ["test-fret-wire",
                                                                     "test-string"]


def edited(tmp_path, edit) -> Path:
    doc = json.loads(ASSEMBLY.read_text())
    edit(doc)
    path = tmp_path / "assembly.json"
    path.write_text(json.dumps(doc))
    return path


@pytest.mark.geometry
@pytest.mark.parametrize(("edit", "needle"), [
    (lambda d: d["components"][1]["source"]["parameters"].update(length_mm=100),
     "20.00 mm short of its saddle end"),
    (lambda d: d["mates"].pop(), "unreachable"),
    (lambda d: d["components"][1]["source"]["parameters"].update(diameter_mm=8), "collision"),
    (lambda d: d["components"][0]["source"]["parameters"].update(board_t=99), "board_t"),
])
def test_an_assembly_that_is_wrong_is_refused(commons, tmp_path, edit, needle):
    pytest.importorskip("cadquery")
    with pytest.raises(twin.TwinError, match=needle):
        build_assembly(commons, edited(tmp_path, edit))


@pytest.mark.geometry
def test_a_preset_sets_an_assemblys_components(commons, tmp_path):
    pytest.importorskip("cadquery")
    values = {"trainer": {"scale_length": 150}, "string_1": {"length_mm": 150}}
    pack = build_assembly(commons, preset=preset(tmp_path, components=values))
    string = playables(pack)["string_1"]
    assert string["saddle"][0] == 150
    assert string["frets"][0]["distance"] == pytest.approx(fret_distance(150, 1), abs=1e-4)
    with pytest.raises(twin.TwinError, match="lacks: neck"):
        build_assembly(commons, preset=preset(tmp_path, components={"neck": {}}))
    with pytest.raises(twin.TwinError, match="use `components`"):
        build_assembly(commons, preset=preset(tmp_path, values={"scale_length": 150}))


@pytest.mark.geometry
def test_two_components_that_disagree_on_the_scale_are_refused(commons, tmp_path):
    """A neck's strings and a fingerboard's frets are two cartridges. Here the second copy of
    the fixture stands in for a board made to another scale length."""
    pytest.importorskip("cadquery")

    def add_board(doc):
        other = json.loads(json.dumps(doc["components"][0]))
        other["id"] = "other"
        other["source"]["parameters"] = {"scale_length": 130}
        doc["components"].append(other)
        doc["components"].append({"id": "link", "source": {
            "type": "external", "name": "link", "license": "CC0-1.0", "url": "https://example.org",
            "interfaces": [
                {"id": side, "geometry_type": "custom", "polarity": "male",
                 "size_key": "string-end-test", "symmetry": 1,
                 "frame": {"origin": [0, y, 0], "normal": [0, 0, -1], "x_axis": [1, 0, 0]}}
                for side, y in (("one", 0), ("two", 200))],
            "envelope": {"note": "a stand-in for the parts between the two",
                         "solids": [{"shape": "box", "min": [0, 0, 0], "max": [1, 1, 1]}]}}})
        doc["mates"][0]["b"] = {"component": "link", "interface": "one"}
        doc["mates"].append({"id": "m_link", "a": {"component": "link", "interface": "two"},
                             "b": {"component": "other", "interface": "string_1_nut"},
                             "rotation_index": 0})
        doc["components"] = [c for c in doc["components"] if c["id"] != "string_1"]

    with pytest.raises(twin.TwinError, match="for its scale length of 120 mm"):
        build_assembly(commons, edited(tmp_path, add_board))


# ── the command and the contract ─────────────────────────────────────────────────────


@pytest.mark.geometry
def test_the_command(commons, tmp_path, capsys):
    pytest.importorskip("cadquery")
    from y4d_spec.cli import main

    out = tmp_path / "pack"
    args = ["twin", "build", str(ASSEMBLY), "--commons", str(commons),
            "--standard-parts", str(PARTS), "--out", str(out)]
    assert main(args) == 0
    assert "parts=9 meshes=6" in capsys.readouterr().out
    assert sorted(p.name for p in out.iterdir()) == [
        "PROVENANCE.json", "trainer-assembly.defaults.glb", "trainer-assembly.defaults.twin.json"]

    short = preset(tmp_path, components={})
    assert main([*args, "--preset", str(short)]) == 1  # another pack's directory
    assert "a directory of its own" in capsys.readouterr().out and len(list(out.iterdir())) == 3
    assert main(args) == 0  # the same pack again

    refused = tmp_path / "refused"
    bad = preset(tmp_path, values={"fret_count": 99})
    assert main(["twin", "build", str(CARTRIDGE), "--preset", str(bad), "--out",
                 str(refused)]) == 1
    assert "nothing written" in capsys.readouterr().out and not refused.exists()
    assert main(["twin", "build", str(tmp_path / "nowhere"), "--out", str(refused)]) == 2


def test_the_contract_holds_a_string_to_its_frets():
    from jsonschema import Draft202012Validator

    playable = {"id": "s", "node": "n", "role": "string", "movement": {"mode": "fixed"},
                "contact": {"origin": [0, 0, 0], "normal": [0, 0, 1]}, "played_by": ["finger"],
                "sound": {"law": "equal_tempered_string", "open_note": 40, "scale_length": 650}}
    doc = {"contract": "instrument.twin.v1", "slug": "x", "preset": "y", "units": "mm",
           "status": "unmeasured", "model": {"file": "f", "sha256": "0" * 64},
           "nodes": [{"name": "n", "source": {"type": "standard", "key": "k"}}],
           "playables": [playable]}
    check = Draft202012Validator(load("instrument-twin"))
    assert not check.is_valid(doc)
    playable.update(saddle=[650, 0, 0], frets=[])
    assert check.is_valid(doc)
    playable["role"] = "valve"
    assert not check.is_valid(doc)


def test_a_remote_address_never_carries_a_credential(monkeypatch):
    answers = {"rev-parse": "a" * 40, "status": "", "remote": ""}
    monkeypatch.setattr(twin, "_git", lambda _d, *args: answers[args[0]])
    for remote, shown in (
        ("https://user:token@github.com/org/repo.git", "https://github.com/org/repo"),
        ("https://user:p@ss@host.example/repo", "https://host.example/repo"),
        ("git@github.com:org/repo.git", "https://github.com/org/repo"),
        ("/Users/someone/repo", None),
    ):
        answers["remote"] = remote
        assert twin._repository(Path("."))["repository"] == shown
    assert twin._repository(Path("."))["clean"] is True
    answers["status"] = None  # git could not say
    assert twin._repository(Path("."))["clean"] is None
    assert math.isfinite(twin.TOLERANCE_MM)


def test_analysis_welds_roundoff_at_the_origin_before_computing_bounds_and_hashes():
    def mesh(z):
        pieces = [((0, 0, z), (1, 0, 0), (1, 1, 0)),
                  ((0, 0, 0), (1, 1, 0), (0, 1, 0))]
        return glb.pack(raw_glb({"seat": pieces}), "thing", "twin", floating=True)

    exact = mesh(0)
    assert mesh(-0.0) == mesh(-(2**-53)) == mesh(2**-53) == exact
    assert mesh(2e-12)[0] != exact[0]
    assert len(points_of(exact[0])["seat"]) == 4


def test_analysis_orders_faces_and_vertices_without_changing_topology():
    a, b, c, d = (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)

    def mesh(faces, analysis=True):
        return glb.pack(raw_glb({"rim": faces}), "thing", "twin", floating=analysis)[0]

    original = [(a, b, c), (a, c, d)]
    permuted = [(d, a, c), (c, a, b)]
    model = mesh(original)
    assert mesh(permuted) == model
    assert mesh(original, False) != mesh(permuted, False)
    assert mesh([(a, c, b), (a, c, d)]) != model  # reversed winding
    assert mesh([(a, b, d), (b, c, d)]) != model  # flipped diagonal
    assert mesh([*original, original[0]]) != model  # facet multiplicity


def test_analysis_profile_resolves_a_thin_reed_and_keeps_identical_parts_shared():
    reed = [((0, 0, 0), (2000, 0, 0), (2000, 0.135, 0)),
            ((0, 0, 0), (2000, 0.135, 0), (0, 0.135, 0))]
    raw = raw_glb({"reed": reed, "reed_copy": reed})
    compact, _ = glb.pack(raw, "thing", "twin")
    model, info = glb.pack(raw, "thing", "twin", floating=True)
    precise = max(v[1] for v in points_of(model)["reed"])
    assert precise == pytest.approx(0.135, abs=1e-7)
    assert abs(max(v[1] for v in points_of(compact)["reed"]) - precise) > 0.001
    assert info["per_part"]["reed"]["step_mm"] is None
    assert info["summary"]["meshes"] == 1
    doc, _ = glb.read_glb(model)
    assert "extensionsRequired" not in doc and "extensionsUsed" not in doc
    assert all(a["componentType"] == 5126 and not a.get("normalized")
               for a in doc["accessors"] if a["type"] == "VEC3")


@pytest.mark.geometry
def test_analysis_build_records_its_units_and_reuses_the_declarations(tmp_path):
    pytest.importorskip("cadquery")
    setup = preset(tmp_path, values={"scale_length": 100, "fret_count": 3})
    compact = twin.build(CARTRIDGE, setup)
    pack = twin.build(CARTRIDGE, setup, tolerance=0.018, angular_tolerance=0.09,
                      analysis=True)
    assert pack.provenance["tessellation"] == {
        "profile": "analysis", "position": "float32", "normal": "float32", "relative": False,
        "tolerance_mm": 0.018, "angular_tolerance_rad": 0.09}
    assert "profile" not in compact.provenance["tessellation"]
    assert glb.node_names(pack.model) == glb.node_names(compact.model)
    assert compact.twin["playables"] == pack.twin["playables"]
    assert compact.model != pack.model


@pytest.mark.geometry
@pytest.mark.parametrize("value", [0, -0.01, float("inf"), float("nan")])
def test_mesh_settings_must_be_finite_and_positive(value):
    pytest.importorskip("cadquery")
    for key in ("tolerance", "angular_tolerance"):
        with pytest.raises(twin.TwinError, match="finite and positive"):
            twin.build(CARTRIDGE, analysis=True, **{key: value})


def test_a_short_string_keeps_physical_names_and_relative_notes():
    scale = 670
    start = fret_distance(scale, 5)
    string = {"id": "fifth", "sound": {"law": "equal_tempered_string", "nut_fret": 5,
              "scale_length": scale - start, "open_note": 67}}
    board = [({"role": "fret", "id": f"f{i}", "sound": {"index": i}},
              [fret_distance(scale, i), 0, 0]) for i in range(1, 12)]
    args = string, [start, 0, 0], [scale, 0, 0], [1, 0, 0]
    stops, bad = twin._frets(*args, board)
    assert not bad
    assert [s["index"] for s in stops] == list(range(1, 7))
    assert stops[0]["fret"] == "f6" and stops[0]["note"] == 68
    assert stops[0]["point"][0] == pytest.approx(fret_distance(scale, 6), abs=1e-4)
    assert "missing board fret" in twin._frets(*args, board[5:])[1][0]
    board[0][1][0] += 1
    assert "f1" in twin._frets(*args, board)[1][0]
