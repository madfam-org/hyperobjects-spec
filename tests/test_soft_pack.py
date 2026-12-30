"""The soft node pack: its slots, what it refuses, and the program it writes."""

from __future__ import annotations

import copy

import pytest

import hyperobject_graph as core
from commons_sandbox import SAFE_BUILTINS
from fc_spec.formula import FUNCTIONS, FormulaError, formula_to_python
from fc_spec.soft_pack import NODES, RESERVED, SOFT_PACK, SoftGraphError

SQUARE = {
    "version": "1.2", "kernel": "soft", "units": "mm",
    "parameters": {"side": {"default": 100}},
    "nodes": [
        {"id": "outline", "type": "polyline", "params": {"points": [
            [0, 0], [{"expr": "side"}, 0], [{"expr": "side"}, {"expr": "side"}],
            [0, {"expr": "side"}], [0, 0]]}, "inputs": {}},
        {"id": "edge", "type": "edge", "params": {"name": "outline"},
         "inputs": {"curve_1": "outline"}},
        {"id": "around", "type": "measure_length", "params": {}, "inputs": {"edge": "edge"}},
        {"id": "square", "type": "piece",
         "params": {"name": "square", "seam_allowance": ["formula", "a / 40", {"input": "n1"}]},
         "inputs": {"edge_1": "edge", "n1": "around"}},
        {"id": "all", "type": "pattern", "params": {"name": "square"},
         "inputs": {"piece_1": "square"}},
    ],
    "outputs": {"square": "square", "pattern": "all"},
}


def edited(node, **changes):
    doc = copy.deepcopy(SQUARE)
    target = next(n for n in doc["nodes"] if n["id"] == node)
    for part, values in changes.items():
        target[part] = {**target[part], **values}
    return doc


def test_a_graph_validates_and_becomes_a_script():
    assert core.validate(SQUARE, SOFT_PACK) == []
    program = core.transpile(SQUARE, SOFT_PACK, source_name="square.graph.json")
    compile(program, "square", "exec")
    assert "side = PARAM(lambda: side, 100)" in program
    assert "_use('around')) / 40)" in program


def test_a_measurement_cannot_select_an_unrelated_edge_with_the_same_name():
    doc = edited("around", inputs={"edge_1": "other"})
    doc["nodes"].insert(2, {**copy.deepcopy(doc["nodes"][1]), "id": "other"})
    assert core.validate(doc, SOFT_PACK) == []
    with pytest.raises(SoftGraphError, match="must belong to its outline"):
        core.transpile(doc, SOFT_PACK)


def test_the_program_needs_only_what_the_sandbox_gives():
    """Every builtin the program calls is on the commons whitelist and reserved, so no
    setting can take its name."""
    import builtins
    program = core.transpile(SQUARE, SOFT_PACK)
    names = compile(program, "square", "exec").co_names
    todo = [c for c in compile(program, "square", "exec").co_consts if hasattr(c, "co_names")]
    while todo:
        code = todo.pop()
        names += code.co_names
        todo += [c for c in code.co_consts if hasattr(c, "co_names")]
    called = {n for n in names if hasattr(builtins, n) and not n.startswith("__")}
    assert called <= set(SAFE_BUILTINS)
    assert called <= RESERVED | {"format"}


def test_the_core_guards_the_soft_sockets():
    doc = edited("square", inputs={"edge_1": "outline"})
    assert [p.code for p in core.validate(doc, SOFT_PACK)] == ["socket-type"]
    doc = edited("around", inputs={"edge": "square"})
    assert {"socket-type", "cycle"} == {p.code for p in core.validate(doc, SOFT_PACK)}


def test_a_name_with_quotes_or_a_newline_is_only_a_label():
    source = 'piece "test"\na second line with \'quotes\''
    compile(core.transpile(SQUARE, SOFT_PACK, source_name=source), "quoted", "exec")


def _repeated_mark(count):
    doc = edited("square", inputs={"internal_1": "row"})
    doc["nodes"][:0] = [
        {"id": "i", "type": "unknown", "params": {}, "inputs": {}},
        {"id": "row", "type": "internal_row", "inputs": {"unknown": "i", "n1": "i"},
         "params": {"stop": count, "label": "mark", "points": [[{"input": "n1"}, 1]]}},
    ]
    return doc


def test_an_index_must_be_a_local_unknown():
    doc = _repeated_mark(3)
    doc["nodes"][1]["inputs"]["unknown"] = "around"
    with pytest.raises(SoftGraphError, match="unknown for its index"):
        core.transpile(doc, SOFT_PACK)


@pytest.mark.parametrize("count", [401, 0.5])
def test_rows_do_not_evade_the_piece_budget(count):
    doc = _repeated_mark(count)
    assert core.validate(doc, SOFT_PACK) == []
    program = core.transpile(doc, SOFT_PACK)
    fc = pytest.importorskip("fc", reason="rendering needs the private fc kernel")
    with pytest.raises(ValueError, match="whole bounds and at most 400"):
        exec(program, {"fc": fc})  # noqa: S102 - the constant fixture above


def test_an_unbounded_match_run_stops_before_adding_a_97th_notch():
    doc = edited("square", inputs={"notch_1": "row"})
    doc["nodes"][:0] = [
        {"id": "i", "type": "unknown", "params": {}, "inputs": {}},
        {"id": "row", "type": "notch_row", "inputs": {"unknown": "i"},
         "params": {"while": 1, "edge": "edge", "label": "match"}},
    ]
    assert core.validate(doc, SOFT_PACK) == []
    program = core.transpile(doc, SOFT_PACK)
    fc = pytest.importorskip("fc", reason="rendering needs the private fc kernel")
    with pytest.raises(ValueError, match="exceeds 96"):
        exec(program, {"fc": fc})  # noqa: S102 - the constant fixture above


@pytest.mark.parametrize(("doc", "why"), [
    (edited("square", params={"seam_allowance": 10}), "connected and never read"),
    (edited("square", params={"label": ["words"]}), "not text"),
    (edited("square", params={"seam_allowance": ["formula", "a / 4 + b", {"input": "n1"}]}),
     "not an operand"),
    (edited("square", params={"seam_allowance": {"input": "n2"}}), "not connected"),
    ({**SQUARE, "outputs": {"square": "square"}}, "'pattern'"),
    ({**SQUARE, "outputs": {"other": "square", "pattern": "all"}}, "piece"),
    ({**SQUARE, "outputs": {"pattern": "all"}}, "piece"),
])
def test_what_the_pack_refuses(doc, why):
    with pytest.raises(SoftGraphError, match=why):
        core.transpile(doc, SOFT_PACK)


def test_every_node_type_is_published():
    published = core.export_catalogue(SOFT_PACK)
    assert set(published["nodes"]) == {*NODES, "script"}
    assert "expr" in published["param_kinds"]["points"]


@pytest.mark.parametrize(("span", "flatness", "count", "refusal"), [
    (80, 0.01, 1, None), (100, 0.2, 19, None), (8192, 1, 128, None),
    (100, 0, 4, "flatness"), (100, 0.009, 4, "flatness"), (100, 1.01, 4, "flatness"),
    (8193, 1, 4, "control box"), (float("nan"), 1, 4, "control box"),
    (float("inf"), 1, 4, "control box"), (100, 0.2, 0, "lines"), (100, 0.2, 129, "lines"),
])
def test_bezier_run_bounds_and_order(monkeypatch, span, flatness, count, refusal):
    import sys
    from collections import namedtuple
    from types import SimpleNamespace

    from commons_sandbox import build_sandbox_builtins

    doc = copy.deepcopy(SQUARE)
    doc["nodes"][0].update(type="bezier_run", params={"flatness": flatness,
                                                     "end": [{"expr": "side"}, 0]})
    doc["nodes"].pop(2)
    doc["nodes"][2].update(inputs={"edge_1": "edge"}, params={"name": "square"})
    assert not core.validate(doc, SOFT_PACK)
    assert "_bezier_run" not in core.transpile(SQUARE, SOFT_PACK)
    program = core.transpile(doc, SOFT_PACK)
    # Test the generated program without a kernel. The stand-in records exactly
    # when subdivision happened and which pairs the program connected.
    calls, lines, edges = [], [], []

    def flatten(tolerance):
        calls.append(tolerance)
        return list(range(count + 1))

    fc = SimpleNamespace(
        P=namedtuple("Point", ("x", "y")),
        Bezier=lambda *points: SimpleNamespace(flatten=flatten),
        Line=lambda a, b: lines.append((a, b)) or (a, b),
        Edge=lambda name, segments: segments, Piece=lambda name, outline, **kw: outline,
        PatternSet=lambda name: SimpleNamespace(add=edges.extend),
    )
    monkeypatch.setitem(sys.modules, "fc", fc)
    env = {"__builtins__": build_sandbox_builtins("run"), "side": span}
    if refusal:
        with pytest.raises(ValueError, match=refusal):
            exec(program, env)  # noqa: S102 - generated from the constant fixture
        assert calls == ([flatness] if refusal == "lines" else [])
        assert not lines and not edges
    else:
        exec(program, env)  # noqa: S102 - generated from the constant fixture
        assert calls == [flatness]
        assert edges == [lines] == [[(i, i + 1) for i in range(count)]]


@pytest.mark.parametrize(("text", "values", "answer"), [
    ("a + b * 2", (1, 2), 5), ("(a + b) * 2", (1, 2), 6), ("a - b - 1", (5, 2), 2),
    ("a < b ? a : b", (3, 2), 2), ("a && !b || b > 1", (0, 2), True),
    ("round(a, 1)", (0.25,), 0.2), ("round(a)", (2.5,), 2), ("-a % 3", (1,), 2),
    ("a == 0 ? 0 : 1 / a", (0,), 0), ("floordiv(a, b)", (7.5, 2), 3.0),
    ("min(a, b, 0.5e0)", (3, 2), 0.5), ("trunc(a) / 2", (3.9,), 1.5),
])
def test_a_formula_means_what_python_means(text, values, answer):
    import math
    program = formula_to_python(text, [repr(v) for v in values])
    found = eval(program, {"math": math, "_floordiv": lambda a, b: a // b})  # noqa: S307
    assert found == answer
    assert type(found) is type(answer)


@pytest.mark.parametrize(("text", "operands", "why"), [
    ("a.b", 1, "cannot read"), ("open(a)", 1, "unknown function"), ("a", 2, "never read"),
    ("sqrt(a, a)", 1, "takes 1 to 1"), ("a b", 2, "unexpected"), ("", 0, "non-empty"),
    ("a if a else a", 1, "unexpected"), ("(a", 1, r"expected '\)'"),
])
def test_what_a_formula_refuses(text, operands, why):
    with pytest.raises(FormulaError, match=why):
        formula_to_python(text, ["1"] * operands)


def test_functions_are_named_once():
    assert all(fewest <= most for fewest, most, _ in FUNCTIONS.values())
