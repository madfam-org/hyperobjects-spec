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
