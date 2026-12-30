"""The playable-part vocabulary (instrument-parts 1.2, `y4d_spec.instrument`).

The manifest and graph passes need no CAD kernel. The render pass reads a bounding box and
nothing else, so its verdicts are exercised on stand-in renders on any machine, and once on
the fixture's real meshes where the kernel is installed.
"""

from __future__ import annotations

import copy
import json
import math
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from y4d_spec import check_cartridge, check_manifest
from y4d_spec import instrument as ins

CARTRIDGE = Path(__file__).parent / "fixtures" / "instrument" / "one-string-trainer"


@pytest.fixture
def doc() -> dict:
    return json.loads((CARTRIDGE / "project.json").read_text(encoding="utf-8"))


def playable(doc: dict, pid: str) -> dict:
    return next(p for p in doc["instrument"]["playables"] if p["id"] == pid)


def parameter(doc: dict, pid: str) -> dict:
    return next(p for p in doc["parameters"] if p["id"] == pid)


def problems(doc: dict) -> list[str]:
    return ins.manifest_rules(doc)[0]


def has(found: list[str], *needles: str) -> str:
    hits = [f for f in found if all(n in f for n in needles)]
    assert hits, (needles, found)
    return hits[0]


# ── the fixture, and a manifest with no block ────────────────────────────────────────


def test_the_fixture_is_clean_without_a_render(doc):
    assert ins.manifest_rules(doc) == ([], [])
    assert ins.graph_rules(CARTRIDGE, doc) == ([], [])
    result = check_cartridge(CARTRIDGE)
    assert result.ok, result.problems


def test_a_manifest_without_the_block_is_untouched(doc):
    del doc["instrument"]
    assert ins.manifest_rules(doc) == ([], [])
    assert ins.graph_rules(CARTRIDGE, doc) == ([], [])
    assert ins.render_checks(doc, []) == []
    assert ins.resolve(doc) == []


def test_the_pass_is_part_of_check_manifest(doc):
    playable(doc, "snare")["sound"]["percussion"] = "snare-drum"
    result = check_manifest(doc)
    assert not result.ok
    has(result.problems, "snare", "General MIDI")


# ── the law ──────────────────────────────────────────────────────────────────────────


def test_the_fret_law():
    assert ins.fret_distance(650, 12) == pytest.approx(325)
    assert ins.fret_distance(650, 24) == pytest.approx(487.5)
    assert ins.fret_distance(650, 1) == pytest.approx(650 * (1 - 2 ** (-1 / 12)))
    # every fret divides what is left of the string in the same ratio
    for n in range(1, 24):
        left = 650 - ins.fret_distance(650, n)
        assert (650 - ins.fret_distance(650, n + 1)) / left == pytest.approx(2 ** (-1 / 12))


@pytest.mark.parametrize(("error", "refused"), [(0.04, False), (0.06, True), (-0.06, True)])
def test_a_fret_off_its_law_is_refused(doc, error, refused):
    frame = doc["hyperobject"]["cdg_interfaces"][1]["frame"]  # fret_2
    frame["origin"][0] += f" + {error}"
    found = problems(doc)
    if refused:
        has(found, "fret_2", "equal_tempered_string puts it at", "mode 'trainer' at its defaults")
        has(found, "fret_2", "preset 'three_frets'")
    else:
        assert found == []


def test_a_fret_with_the_wrong_index_is_refused(doc):
    playable(doc, "fret_2")["sound"]["index"] = 3
    found = problems(doc)
    has(found, "fret_2", "fret 3 sits")
    has(found, "fret 3 is also 'fret_2'")


def test_a_string_that_is_not_its_scale_length_is_refused(doc):
    playable(doc, "string_1")["saddle"][0] = "scale_length + 1"
    has(problems(doc), "string_1", "the saddle end sits 121.0000 mm")


def test_a_string_that_does_not_start_at_the_nut_is_refused(doc):
    doc["instrument"]["nut"]["origin"][0] = 2
    has(problems(doc), "string_1", "the nut end sits -2.0000 mm")


def test_a_law_needs_a_nut(doc):
    del doc["instrument"]["nut"]
    has(problems(doc), "fret_1", "declares no nut")


# ── the shape and the names ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(("pid", "change", "needle"), [
    ("snare", {"role": "drum"}, "'drum' is not one of"),
    ("snare", {"sound": {"note": 38, "percussion": "acoustic-snare"}}, "sound"),
    ("string_1", {"sound": {"note": 40}}, "sound"),
    ("string_1", {"movement": {"mode": "strike"}}, "transverse_vibration"),
    ("fret_1", {"movement": {"axis": "-z", "depth": 1}}, "movement"),
    ("key_c", {"saddle": [0, 0, 0]}, "Additional properties"),
    ("key_c", {"played_by": []}, "played_by"),
    ("key_c", {"played_by": ["elbow"]}, "'elbow' is not one of"),
    ("key_c", {"contact": {"origin": [0, 0, 0]}}, "contact"),
])
def test_the_schema_refuses(doc, pid, change, needle):
    playable(doc, pid).update(change)
    found = problems(doc)
    assert found and all("schema" in f for f in found)
    has(found, needle)


@pytest.mark.parametrize("role", ["valve", "slide", "tone_hole"])
def test_a_part_that_sounds_nothing_alone_declares_no_sound(doc, role):
    entry = playable(doc, "key_c")
    entry["role"] = role
    entry["movement"] = {"mode": "fixed"} if role == "tone_hole" else {"axis": "-z", "depth": 2}
    assert problems(doc)
    del entry["sound"]
    assert problems(doc) == []


@pytest.mark.parametrize("raw", [None, 3, "x", [], {"vocabulary": "instrument-parts/1.0"}])
def test_a_block_of_the_wrong_shape_is_one_schema_report_and_no_crash(doc, raw):
    doc["instrument"] = raw
    assert problems(doc) and all("schema" in f for f in problems(doc))
    assert ins.graph_rules(CARTRIDGE, doc) == ([], [])
    assert ins.render_checks(doc, [render("board", BOARD)]) == []
    with pytest.raises(ValueError, match="schema"):
        ins.resolve(doc)


def test_a_later_minor_is_checked_and_noted(doc):
    doc["instrument"]["vocabulary"] = "instrument-parts/1.4"
    found, notes = ins.manifest_rules(doc)
    assert found == []
    has(notes, "instrument-parts/1.4", "instrument-parts/1.2")
    playable(doc, "snare")["role"] = "gong"  # what a later minor might add
    found, notes = ins.manifest_rules(doc)
    has(found, "schema", "'gong' is not one of")
    has(notes, "instrument-parts/1.4")


def test_a_measured_cartridge_says_when_and_where(doc):
    doc["instrument"]["measured"] = {"on": "2027-01-31", "preset": "three_frets",
                                     "record": "https://example.org/measured"}
    assert problems(doc) == [] and ins.graph_rules(CARTRIDGE, doc)[0] == []
    doc["instrument"]["measured"].update(on="2027-02-31", preset="four", record="../trainer.py")
    has(problems(doc), "'2027-02-31' is not a day")
    has(problems(doc), "'four' is not a preset")
    has(ins.graph_rules(CARTRIDGE, doc)[0], "'../trainer.py' is neither a file")
    doc["instrument"]["measured"]["record"] = "trainer.py"
    assert ins.graph_rules(CARTRIDGE, doc)[0] == []
    doc["instrument"]["measured"] = {"on": "soon", "preset": "three_frets", "record": ""}
    assert len(problems(doc)) == 2


def test_strings_and_frets_state_one_scale_length(doc):
    """Each is where its own scale puts it, and they are two instruments."""
    string = playable(doc, "string_1")
    string["sound"]["scale_length"] = {"expr": "scale_length + 10"}
    string["saddle"][0] = "scale_length + 10"
    has(problems(doc), "different scale lengths", "120 mm ('fret_1')", "130 mm ('string_1')")


@pytest.mark.parametrize(("axis", "refused"), [("-z", False), ("+x", False), ("+z", True)])
def test_a_part_does_not_travel_toward_the_player(doc, axis, refused):
    playable(doc, "key_c")["movement"] = {"axis": axis, "depth": 4}
    assert bool(problems(doc)) is refused
    if refused:
        has(problems(doc), "key_c", "toward the player")


def test_any_point_can_be_asked(doc):
    assert ins.point_problems(doc, {"scale_length": 173}) == []
    playable(doc, "string_1")["saddle"][0] = "120"
    assert problems(doc)  # the preset's 100 mm shows it
    doc["presets"] = []
    assert problems(doc) == []  # the defaults do not
    has(ins.point_problems(doc, {"scale_length": 173}), "string_1", "the saddle end")


def test_every_part_is_accounted_for_once(doc):
    doc["instrument"]["structure"] = ["board", "bridge"]
    found = problems(doc)
    has(found, "'board' carries a playable and is listed")
    has(found, "'bridge' is not a part of this cartridge")
    has(found, "part 'base' carries no playable")


def test_names_that_do_not_resolve(doc):
    playable(doc, "fret_4")["present_when"] = "frets >= 4"
    playable(doc, "string_1")["sound"]["open_note"] = {"expr": "open_note +"}
    playable(doc, "string_1")["saddle"] = ["scale", 0, 0]
    playable(doc, "key_c")["parameters"] = ["dip"]
    playable(doc, "key_c")["label"] = {"en": "C"}
    playable(doc, "fret_1")["contact"] = {"interface": "fret_9"}
    playable(doc, "snare")["contact"] = {"interface": "fret_1"}
    playable(doc, "fret_3")["id"] = "fret_2"
    found = problems(doc)
    has(found, "fret_4", "reads 'frets'")
    has(found, "string_1", "sound.open_note")
    has(found, "string_1", "saddle[0]", "scale")
    has(found, "key_c", "names 'dip'")
    has(found, "key_c", "missing its 'es'")
    has(found, "fret_1", "no cdg_interface 'fret_9'")
    has(found, "snare", "sits on part 'board'")
    has(found, "playable 'fret_2' is declared twice")


@pytest.mark.parametrize(("value", "needle"), [(128, "0 to 127"), (60.5, "whole number")])
def test_an_open_note_is_a_midi_note(doc, value, needle):
    parameter(doc, "open_note")["default"] = value
    has(problems(doc), "string_1", needle)


def test_a_depth_is_above_zero(doc):
    playable(doc, "key_c")["movement"]["depth"] = {"expr": "key_dip - 4"}
    has(problems(doc), "key_c", "must be above 0")


# ── presence ─────────────────────────────────────────────────────────────────────────


def test_only_the_frets_that_exist_are_resolved(doc):
    def frets(values):
        return [p["id"] for p in ins.resolve(doc, values) if p["role"] == "fret"]

    assert frets({}) == ["fret_1", "fret_2", "fret_3", "fret_4"]
    assert frets({"fret_count": 3}) == ["fret_1", "fret_2", "fret_3"]
    assert len(frets({"fret_count": 5})) == 5


def test_resolve_evaluates_everything(doc):
    found = {p["id"]: p for p in ins.resolve(doc, {"scale_length": 100, "open_note": 45})}
    string = found["string_1"]
    assert string["sound"] == {"law": "equal_tempered_string", "open_note": 45,
                               "scale_length": 100.0}
    assert string["contact"]["origin"] == [0.0, 0.0, 8.0]
    assert string["contact"]["interface"] == "string_1_nut"
    assert string["saddle"] == [100.0, 0.0, 8.0]
    assert string["toward_saddle"] == [1.0, 0.0, 0.0]
    assert found["fret_3"]["contact"]["origin"][0] == pytest.approx(
        ins.fret_distance(100, 3), abs=1e-5)
    assert found["snare"]["sound"] == {"percussion": "acoustic-snare", "note": 38}
    assert found["key_c"]["movement"]["depth"] == 4.0


# ── percussion ───────────────────────────────────────────────────────────────────────


def test_the_percussion_table_is_the_general_midi_map():
    notes = ins.percussion_notes()
    assert sorted(notes.values()) == list(range(35, 82))
    expected = {"acoustic-bass-drum": 35, "electric-bass-drum": 36, "acoustic-snare": 38,
                "closed-hi-hat": 42, "pedal-hi-hat": 44, "open-hi-hat": 46,
                "crash-cymbal-1": 49, "ride-cymbal-1": 51, "high-bongo": 60, "maracas": 70,
                "claves": 75, "open-triangle": 81}
    assert {k: notes[k] for k in expected} == expected


# ── the graph ────────────────────────────────────────────────────────────────────────


def test_a_playable_part_is_an_output_of_its_graph(doc, tmp_path):
    root = tmp_path / "trainer"
    shutil.copytree(CARTRIDGE, root)
    graph = json.loads((root / "trainer.graph.json").read_text())
    del graph["outputs"]["key"]
    (root / "trainer.graph.json").write_text(json.dumps(graph))
    found, _notes = ins.graph_rules(root, doc)
    assert len(found) == 1
    has(found, "'key'", "not one of the graph's outputs")
    del doc["modes"][0]["graph_file"]
    has(ins.graph_rules(root, doc)[0], "names no graph")


# ── the rendered parts ───────────────────────────────────────────────────────────────

BOARD = ((-5.0, -10.0, 0.0), (115.0, 10.0, 6.0))


def render(part, bounds, ok=True, skipped=None, preset=None):
    return SimpleNamespace(mode="trainer", part=part, preset=preset, engine="cadquery", ok=ok,
                           skipped=skipped, bounds=bounds)


def verdicts(doc, *renders):
    return {c.playable: c for c in ins.render_checks(doc, list(renders))}


def test_the_board_carries_its_string_and_its_frets(doc):
    found = verdicts(doc, render("board", BOARD))
    assert set(found) == {"string_1", "fret_1", "fret_2", "fret_3", "fret_4"}
    assert {c.status for c in found.values()} == {"pass"}
    assert "2.00 mm clear" in found["string_1"].detail


@pytest.mark.parametrize(("bounds", "pid", "needle"), [
    (((-5, -10, 0), (115, 10, 4)), "fret_1", "2.00 mm away"),
    (((-5, -10, 0), (115, 10, 9)), "fret_1", "3.00 mm inside"),
    (((-5, -10, 8), (115, 10, 14)), "fret_1", "points into the part"),
    (((4, -10, 0), (115, 10, 6)), "string_1", "4.00 mm beside"),
    (((-5, -10, 0), (115, 10, 10)), "string_1", "2.00 mm inside"),
])
def test_a_contact_off_its_part_fails(doc, bounds, pid, needle):
    check = verdicts(doc, render("board", bounds))[pid]
    assert check.status == "fail" and needle in check.detail, check.detail


def test_a_failed_render_is_unverified(doc):
    check = verdicts(doc, render("key", None, ok=False))["key_c"]
    assert check.status == "unverified"


def test_the_presets_values_are_the_ones_judged(doc):
    found = verdicts(doc, render("board", BOARD, preset="three_frets"))
    assert "fret_4" not in found and found["fret_3"].status == "pass"


@pytest.mark.geometry
def test_the_fixture_passes_on_its_real_meshes(capsys):
    pytest.importorskip("cadquery")
    from y4d_spec.cli import main

    result = check_cartridge(CARTRIDGE, render=True, parity=True)
    assert result.ok, result.problems
    assert result.instrument and {c.status for c in result.instrument} == {"pass"}
    assert {c.engine for c in result.instrument} == {"cadquery", "graph"}
    assert main(["check", str(CARTRIDGE), "--render"]) == 0
    total = len(result.instrument)
    assert f"instrument={total}/{total} ok, unverified=0, failures=0" in capsys.readouterr().out


@pytest.mark.geometry
def test_a_misplaced_contact_fails_the_check_and_the_cli(tmp_path, capsys):
    pytest.importorskip("cadquery")
    from y4d_spec.cli import main

    root = tmp_path / "one-string-trainer"
    shutil.copytree(CARTRIDGE, root)
    broken = json.loads((root / "project.json").read_text())
    playable(broken, "snare")["contact"]["origin"] = [60, 45, 12]
    (root / "project.json").write_text(json.dumps(broken))
    assert main(["check", str(root), "--render", "--no-presets"]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "8.00 mm away from the part" in out


def test_ids_survive_a_deep_copy(doc):
    """resolve never edits the manifest it reads."""
    before = copy.deepcopy(doc)
    ins.resolve(doc, {"fret_count": 5})
    assert doc == before
    assert math.isclose(ins.string_length_ratio(12), 0.5)


@pytest.mark.parametrize("role,actor,wrong", [
    ("aerial", "palm", "breath"),
    ("air_inlet", "breath", "finger"),
])
def test_continuous_inputs_reference_a_fixed_surface(doc, role, actor, wrong):
    control = playable(doc, "snare")
    control.update(role=role, played_by=[actor], movement={"mode": "fixed"})
    del control["sound"]
    has(problems(doc), "schema")  # unavailable in the original minor
    doc["instrument"]["vocabulary"] = "instrument-parts/1.1"
    assert ins.manifest_rules(doc) == ([], [])
    output = next(item for item in ins.resolve(doc) if item["role"] == role)
    assert output["movement"] == {"mode": "fixed"}
    assert output["played_by"] == [actor]
    assert "sound" not in output
    for bad_field in ({"sound": {"note": 60}}, {"played_by": [wrong]},
                      {"movement": {"mode": "strike"}}):
        candidate = copy.deepcopy(doc)
        playable(candidate, "snare").update(bad_field)
        has(problems(candidate), "schema")


def test_short_string_requires_a_board_ordinal_and_minor_2(doc):
    line = playable(doc, "string_1")["sound"]
    line["nut_fret"] = 5
    for minor in ("1.0", "1.1"):
        doc["instrument"]["vocabulary"] = f"instrument-parts/{minor}"
        has(problems(doc), "schema")
    doc["instrument"]["vocabulary"] = "instrument-parts/1.2"
    assert ins.manifest_rules(doc) == ([], [])
    for value in (0, -1, 37, 2.4, True):
        line["nut_fret"] = value
        has(problems(doc), "schema")
