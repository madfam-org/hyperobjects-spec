"""Exercise settings that the solid converter must carry through to a saved graph."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("numpy")

from graph_convert.cli import _prepared, draft, wired
from hyperobject_graph import validate
from y4d_spec.graph.graph_engine import extract_bindings, transpile
from y4d_spec.solid_pack import SOLID_PACK


def _script(folder, body, parameters=()):
    manifest = {"modes": [{"id": "tag", "parts": ["body"], "cq_file": "main.py"}],
                "parameters": parameters}
    (folder / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "main.py").write_text("import cadquery as cq\n" + body, encoding="utf-8")


_TITLE = {"id": "title", "type": "text", "default": "Hola"}
_LETTERS = 'part = cq.Workplane("XY").text(title.strip(), 12+len(title.strip()), 1, combine=False)'
_SIZE = {"id": "size", "type": "slider", "default": 2, "min": 1, "max": 3, "step": 0.01}


def test_words_reach_the_text_node_and_length_controls_size(tmp_path):
    _script(tmp_path, _LETTERS, [_TITLE])
    _, why, doc, text = _prepared(tmp_path)
    assert why == ""
    parameters = json.loads(text)["parameters"]
    assert parameters == [{**_TITLE, "binding": "body.text"}]
    assert doc["parameters"] == {"title": {"default": "Hola", "measure": "length"}}
    assert doc["nodes"][0]["params"]["size"] == {"expr": "12 + title"}
    assert validate(doc, SOLID_PACK, parameters=parameters) == []
    code = transpile(doc, extract_bindings(parameters))
    assert "_param(lambda: title" in code
    compile(code, "tag.graph.json", "exec")


def test_rewiring_multiple_modes_preserves_other_fields_and_is_repeatable():
    manifest = {"modes": [{"graph_file": "old.json", "cq_file": "main.py"},
                          {"cq_file": "second.py"}],
                "parameters": [_TITLE], "project": {"name": "Rótulo", "graph_file": "art.json"}}
    targets = {"title": ["first.text", "second.text"]}
    text = wired(json.dumps(manifest), "both.json", targets)
    result = json.loads(text)
    assert result["parameters"] == [{**_TITLE, "binding": targets["title"]}]
    assert result["project"] == manifest["project"]
    assert result["modes"] == [{**mode, "graph_file": "both.json"} for mode in manifest["modes"]]
    assert wired(text, "both.json", targets) == text


def test_conflicting_binding_waits_without_writing_a_draft(tmp_path):
    _script(tmp_path, _LETTERS, [{**_TITLE, "binding": "before.text"}])
    _, why, doc, text = _prepared(tmp_path)
    assert "already has a different binding" in why
    assert doc is text is None
    assert not list(tmp_path.glob("*.graph.json"))


def test_list_length_still_uses_the_traced_loop(tmp_path):
    _script(tmp_path, 'items = [i*2 for i in range(size)]\n'
                      'part = cq.Workplane("XY").box(len(items), 2, 1)',
            [{**_SIZE, "step": 1}])
    _, why, doc = draft(tmp_path)
    assert why == ""
    assert doc["nodes"][0]["params"]["w"] == {"expr": "size"}


def test_formatted_measurements_can_be_logged_but_cannot_freeze_into_lettering(tmp_path):
    _script(tmp_path, 'print(f"value {size:.1f}")\nresult = cq.Workplane("XY").box(size,2,1)',
            [_SIZE])
    _, why, doc = draft(tmp_path)
    assert why == ""
    assert doc["nodes"][0]["params"]["w"] == {"expr": "size"}
    _script(tmp_path, 'result = cq.Workplane("XY").text(f"{size:.1f}",12,1,combine=False)',
            [_SIZE])
    _, why, doc = draft(tmp_path)
    assert why == "a setting written into text"
    assert doc is None


@pytest.mark.parametrize("measure", [
    "len(title)", "len(title[:2].strip())", "len(title.strip()[:-1])",
    "len((title or 'A').strip())", "len(title.strip() or ' padded ')",
])
def test_text_measures_the_node_cannot_represent_stay_waiting(tmp_path, measure):
    _script(tmp_path, f'result = cq.Workplane("XY").box(10+{measure},2,1)', [_TITLE])
    _, why, doc, manifest = _prepared(tmp_path)
    assert "text" in why
    assert doc is manifest is None


def test_text_samples_cover_blanks_and_preserve_other_controls(tmp_path):
    from graph_census.sweep import settings
    from graph_convert.convert import samples_of

    title = {**_TITLE, "default": "AB", "maxlength": 3}
    _script(tmp_path, _LETTERS, [title, _SIZE])
    manifest = json.loads((tmp_path / "project.json").read_bytes())

    def tried(seed):
        return dict(settings(manifest, "tag", 12, seed))

    first = tried("first")
    assert first == tried("first")
    second = tried("second")
    assert first != second
    numeric = dict(settings({**manifest, "parameters": [_SIZE]}, "tag", 12, "first"))
    assert all(first[k]["size"] == row["size"] for k, row in numeric.items())
    for rows in (first.values(), samples_of(manifest)):
        values = {v["title"] for v in rows}
        assert {"", " ", " A "} <= values
        assert max(map(len, values)) == 3
    assert any(r["title"] != second[k]["title"]
               for k, r in first.items() if k.startswith("random") and k in second)


@pytest.mark.geometry
def test_saved_graph_must_match_at_padded_text_even_when_default_matches(tmp_path):
    from graph_census.sweep import sweep

    body = 'result = cq.Workplane("XY").box(10+len(title.strip()[:2][:8]),2,1)'
    _script(tmp_path, body, [_TITLE])
    _, why, doc, text = _prepared(tmp_path)
    assert not why
    (tmp_path / "project.json").write_text(text, encoding="utf-8")
    (tmp_path / f"{tmp_path.name}.graph.json").write_text(json.dumps(doc), encoding="utf-8")
    assert sweep(tmp_path, samples=0).ok
    script = tmp_path / "main.py"
    script.write_text(script.read_text(encoding="utf-8").replace(".strip()", ""), encoding="utf-8")
    report = sweep(tmp_path, samples=0)
    assert not report.ok
    assert any(f.params["title"] == " A " for f in report.failures)


def test_saved_graph_fits_the_encoded_file_limit_or_stays_waiting(tmp_path, monkeypatch):
    from graph_convert import cli
    from y4d_spec.graph import graph_engine

    _script(tmp_path, _LETTERS, [{**_TITLE, "default": "Ñu"}])
    _, why, doc, _ = _prepared(tmp_path)
    assert not why
    compact = json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n"
    size = len(compact.encode("utf-8"))
    assert size > len(compact)
    assert size < len(cli.written(doc).encode("utf-8"))
    monkeypatch.setattr(graph_engine, "MAX_GRAPH_BYTES", size)
    _, why, small, _ = _prepared(tmp_path)
    assert not why and small == doc
    assert cli.written(doc) == compact
    monkeypatch.setattr(graph_engine, "MAX_GRAPH_BYTES", size - 1)
    _, why, small, manifest = _prepared(tmp_path)
    assert "bytes" in why
    assert small is manifest is None


def test_drafting_does_not_patch_the_next_tracers_wires(tmp_path):
    from graph_convert.shapes import Wire

    before = Wire.profile, Wire.points, getattr(Wire, "translate", None)
    _script(tmp_path, 'result = cq.Workplane("XY").circle(size).extrude(2)', [_SIZE])
    for _ in range(3):
        _, why, doc = draft(tmp_path)
        assert why == ""
        assert doc is not None
        assert (Wire.profile, Wire.points, getattr(Wire, "translate", None)) == before


def test_script_mode_uses_the_declared_string_default(tmp_path):
    _script(tmp_path, """import argparse
parser = argparse.ArgumentParser()
parser.add_argument("--render-mode", type=str, default=target_part)
parser.add_argument("--params", type=str, default="fallback")
parser.add_argument("--out", type=str, default="unused")
args = parser.parse_args()
height = 4 if args.render_mode == "body" and not args.out and args.params == "{}" else 1
result = cq.Workplane("XY").box(size, 2, height)
""", [_SIZE])
    _, why, doc = draft(tmp_path)
    assert why == ""
    assert doc["nodes"][-1]["params"]["h"] == 4


def test_missing_required_mode_stays_unresolved(tmp_path):
    _script(tmp_path, """import argparse
parser = argparse.ArgumentParser()
parser.add_argument("--mode", type=str, default="body", required=True)
args = parser.parse_args()
height = 4 if args.mode == "body" else 1
result = cq.Workplane("XY").box(size, 2, height)
""", [_SIZE])
    _, why, doc = draft(tmp_path)
    assert doc is None
    assert "mode" in why
