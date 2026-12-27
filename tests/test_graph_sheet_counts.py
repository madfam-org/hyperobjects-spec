"""Trace count limits without loading the Pliego kernel."""

from types import SimpleNamespace

import pytest

pytest.importorskip("numpy")

from graph_convert.sheet import convert, emit, fit, tagged, terms
from graph_convert.sheet.terms import add, fn, num, var
from hyperobject_graph import expression


def _controls():
    return {"parameters": [
        {"id": "count", "type": "slider", "unit": "count", "min": 1, "max": 16,
         "default": 4, "step": 1},
        {"id": "height", "type": "slider", "unit": "mm", "min": 18, "max": 140,
         "default": 58, "step": 2},
        {"id": "width", "type": "slider", "unit": "mm", "min": 2, "max": 80,
         "default": 20, "step": 1},
        {"id": "depth", "type": "slider", "unit": "mm", "min": 5, "max": 40,
         "default": 10, "step": 1, "modes": ["elsewhere"]},
    ]}


def _trace(params=None):
    derived = fn("floor", terms.multiply(add(var("height"), num(-2)), num(3), -1))
    tests = [
        terms.Term("cmp", (">", var("count"), var("limit"))),
        terms.Term("cmp", ("<", var("depth"), var("count"))),
        terms.Term("cmp", ("!=", var("width"), var("count"))),
    ]
    run = SimpleNamespace(named={"limit": (18, derived)}, tests=tests)
    return SimpleNamespace(run=run, params=params or {})


def test_count_measurements_only_for_an_observed_limit_in_the_present_mode():
    manifest, mode = _controls(), {"id": "here"}
    corners = [vals for _, vals in convert._count_corners(manifest, mode, [_trace(), _trace()])]
    assert corners == [{"count": 16, "height": h, "width": 20, "depth": 10} for h in (18, 20, 28)]
    seen = [_trace(corners[0])]
    assert [x for _, x in convert._count_corners(manifest, mode, seen)] == corners[1:]


def test_count_corners_obey_the_grid_and_stop_after_four_pairs():
    manifest, mode = _controls(), {"id": "here"}
    trace = _trace()
    for i in range(9):
        name = f"length{i}"
        manifest["parameters"].append(dict(manifest["parameters"][1], id=name))
        trace.run.tests.append(terms.Term("cmp", ("<", var(name), var("count"))))
    assert len(list(convert._count_corners(manifest, mode, [trace]))) == 12
    single = _controls()
    single["parameters"][1].update(max=18, default=18)
    assert len(list(convert._count_corners(single, mode, [_trace()]))) == 1
    assert not list(convert._count_corners(manifest, mode, []))


def test_skip_inactive_and_unrelated_limits_but_accept_either_comparison_order():
    manifest, mode = _controls(), {"id": "here"}
    trace = _trace()
    count, width, height = var("count"), var("width"), var("height")
    trace.run.tests = [
        terms.Term("cmp", ("<=", var("depth"), count)),
        terms.Term("cmp", ("==", width, count)),
        terms.Term("cmp", ("<", add(width, height), count)),
        terms.Term("cmp", (">=", count, add(width, terms.loop("row", 0)))),
    ]
    assert not list(convert._count_corners(manifest, mode, [trace]))
    trace.run.tests.append(terms.Term("cmp", ("<=", var("limit"), count)))
    assert [p["height"] for _, p in convert._count_corners(manifest, mode, [trace])] == [18, 20, 28]


@pytest.mark.parametrize("step", [3, 6, 7, 11, 49, -3, -6, -7, -11, -49])
def test_integer_floor_bound_rounds_the_quotient_of_the_original_difference(step):
    length = tagged.keep(196.0, terms.var("length"))
    term = ((length - 16) // step + 1).term
    written = expression.parse_expression(emit.Emit(None).formula(term))
    for height in range(-200, 251):
        env = {"length": height}
        expected = (height - 16) // step + 1
        assert fit.gives(term, env) == expected
        assert expression.evaluate(written, env) == expected


def test_count_probe_follows_the_primary_training_calls_only_for_the_observed_pair(
    tmp_path, monkeypatch,
):
    from graph_convert import sheet

    manifest, mode = _controls(), {"id": "here", "sheets": ["card"]}
    defaults = {p["id"]: p["default"] for p in manifest["parameters"]}
    training = [defaults, {**defaults, "height": 18}, {**defaults, "count": 16}]
    visited = []

    class Sheet:
        id = "card"

    def record(_code, _script, params, _manifest, _mode):
        visited.append(params)
        trace = _trace(params)
        trace.model, trace.error = Sheet(), None
        return trace

    kernel = SimpleNamespace(Sheet=Sheet, Assembly=lambda src: SimpleNamespace(sheets=src))
    fake = SimpleNamespace(pliego=kernel, options_of=lambda _: [])
    monkeypatch.setattr(sheet, "record", fake, raising=False)
    monkeypatch.setattr(convert, "drafting", lambda *_: enumerate(training))
    convert.traces_of(SimpleNamespace(run=record), tmp_path, manifest, mode, 4, 60,
                      source=b"pass\n", strict=True)
    assert visited == training + [{**defaults, "height": h, "count": 16} for h in (18, 20, 28)]
    assert all(row["width"] == 20 and row["depth"] == 10 for row in visited)

    visited.clear()
    clock = iter([0.0, 5.0])
    monkeypatch.setattr(convert, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    convert.traces_of(SimpleNamespace(run=record), tmp_path, manifest, mode, 4, 1.0,
                      source=b"pass\n", strict=True)
    assert visited == [defaults]


def test_a_formula_registers_dependencies_in_a_repeatable_order(monkeypatch):
    alpha, beta = var("alpha"), var("beta")
    node = emit.Emit(None)
    monkeypatch.setattr(terms, "leaves", lambda *_: [beta, alpha])
    assert node.formula(add(alpha, beta)) == "alpha + beta"
    assert list(node.used) == ["alpha", "beta"]
