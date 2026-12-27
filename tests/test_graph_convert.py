"""The converter must preserve separate bodies until a script asks to fuse them."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("numpy")

from graph_census.sweep import _shape, compare_solids
from graph_convert.convert import convert
from graph_convert.symbolic import Unsupported
from hyperobject_graph import evaluate, parse_expression, validate
from y4d_spec.graph.graph_engine import transpile
from y4d_spec.solid_pack import SOLID_PACK


def _draft(folder, script, parameters=(), constraints=()):
    manifest = {"modes": [{"id": "row", "parts": ["body"], "cq_file": "main.py"}],
                "parameters": parameters}
    if constraints:
        manifest["constraints"] = constraints
    (folder / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "main.py").write_text(script, encoding="utf-8")
    doc, missing = convert(folder)
    assert not missing
    assert validate(doc, SOLID_PACK) == []
    compile(transpile(doc), "row.graph.json", "exec")
    return doc


_UNIT = 'import cadquery as cq\nunit = cq.Workplane("XY").box(2, 2, 2)\n'
_COUNT = [{"id": "n", "type": "slider", "default": 3, "min": 2, "max": 5, "step": 1}]


@pytest.mark.parametrize(("finish", "kind"), [("", "group"), (".combine()", "union"),
                                              (".union()", "union")])
def test_add_extends_the_workplane_even_if_its_return_value_is_unused(tmp_path, finish, kind):
    doc = _draft(tmp_path, _UNIT + "unit.add(unit.translate((1, 0, 0)))\nresult = unit" + finish)
    assert doc["nodes"][-1]["type"] == kind


def test_repeated_reference_keeps_both_entries_on_the_stack(tmp_path):
    doc = _draft(tmp_path, _UNIT + "result = unit.newObject([unit.val(), unit.val()])")
    group = doc["nodes"][-1]
    assert group["type"] == "group"
    assert group["inputs"]["a"] == group["inputs"]["b"]


def _row(finish):
    return (_UNIT + "items = [unit.translate((i, 0, 0)).val() for i in range(n)]\n"
            + "result = unit.newObject(items)" + finish)


@pytest.mark.parametrize("finish", ["", ".combine()"])
def test_a_row_preserves_the_count_and_the_join_choice(tmp_path, finish):
    doc = _draft(tmp_path, _row(finish), _COUNT)
    row = doc["nodes"][-1]
    assert row["type"] == "repeat"
    assert row["params"].get("joined", True) is bool(finish)
    assert row["params"]["count"] == {"expr": "n"}


@pytest.mark.geometry
@pytest.mark.parametrize("finish", ["", ".combine()"])
def test_overlapping_copies_have_the_original_body_count_and_volume(tmp_path, finish):
    graph = transpile(_draft(tmp_path, _row(finish), _COUNT))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for count in (2, 5):
        original, converted = (_shape(str(tmp_path / s), {"n": count}, "body")
                               for s in ("main.py", "graph.py"))
        assert len(converted.Solids()) == (1 if finish else count)
        assert compare_solids(original, converted)[1] == []


def test_vertical_repeat_keeps_the_zero_horizontal_step(tmp_path):
    script = _UNIT + (
        "items = [unit.translate((0, i*i, 0)).val() for i in range(n)]\n"
        "result = unit.newObject(items)"
    )
    repeat = next(node for node in _draft(tmp_path, script, _COUNT)["nodes"]
                  if node["type"] == "repeat")
    # Omitting x would ask the engine to move every copy by another 20 mm.
    assert repeat["params"]["x"] == 0


_RIM = [
    {"id": "end", "type": "slider", "default": 40, "min": 15, "max": 120, "step": 1},
    {"id": "rim", "type": "slider", "default": 3.0, "min": 1.5, "max": 8.0, "step": 0.5},
]


@pytest.mark.parametrize("limit", [
    "min(rim, end / 2 - 1)", "min(end / 2 - 1, rim)",
    "-max(-rim, 1 - end / 2)", "-max(1 - end / 2, -rim)",
])
def test_clamp_keeps_limits_between_samples(tmp_path, monkeypatch, limit):
    # Each endpoint on its own leaves the rim unchanged. Only a wide rim at
    # a narrow end needs the second limit.
    monkeypatch.setattr("graph_convert.convert.SAMPLES", 0)
    script = ("import cadquery as cq\n"
              f"lip = {limit}\n"
              'result = cq.Workplane("XY").box(end - 2 * lip, 2, 3)')
    doc = _draft(tmp_path, script, _RIM)
    width = next(n["params"]["w"] for n in doc["nodes"] if n["type"] == "box")
    for end in (15, 17, 40, 120):
        for rim in (1.5, 3, 6.5, 7.5, 8):
            env = {"end": end, "rim": rim}
            for item in doc.get("derived", []):
                env[item["id"]] = evaluate(parse_expression(item["expr"]), env)
            assert evaluate(parse_expression(width), env) == max(2, end - 2 * rim)


def _lip_width(folder, constraint, parameters=_RIM, depth="2"):
    script = f"""import cadquery as cq
result = cq.Workplane("XY").box(min(rim, end / 2 - 1), end, {depth})
"""
    doc = _draft(folder, script, parameters, [constraint])
    return next(n["params"]["w"] for n in doc["nodes"] if n["type"] == "box")


@pytest.mark.parametrize("severity", ["error", "warning"])
def test_only_hard_constraints_exclude_a_pair_of_limits(tmp_path, monkeypatch, severity):
    monkeypatch.setattr("graph_convert.convert.SAMPLES", 0)
    width = _lip_width(tmp_path, {"expression": "rim <= end / 2 - 1", "severity": severity})
    if severity == "error":
        # The manifest already enforces the same limit in this case.
        assert width == {"expr": "rim"}
    else:
        assert evaluate(parse_expression(width), {"end": 15, "rim": 8}) == 6.5


def test_clamp_checks_smaller_crossings_when_the_extreme_is_forbidden(tmp_path, monkeypatch):
    samples = [{"end": 15, "rim": 3}, {"end": 17, "rim": 3}, {"end": 40, "rim": 8}]
    monkeypatch.setattr("graph_convert.convert.samples_of", lambda _manifest: samples)
    width = _lip_width(tmp_path, {"expression": "2 * rim < end"})
    assert evaluate(parse_expression(width), {"end": 17, "rim": 8}) == 7.5


def test_clamp_keeps_the_limit_if_pair_budget_runs_out(tmp_path, monkeypatch):
    monkeypatch.setattr("graph_convert.convert.SAMPLES", 0)
    monkeypatch.setattr("graph_convert.convert._PAIR_BUDGET", 0, raising=False)
    width = _lip_width(tmp_path, {"expression": "end > 0"})
    assert evaluate(parse_expression(width), {"end": 15, "rim": 8}) == 6.5


def test_clamp_deduplicates_controls_before_charging_the_budget(tmp_path, monkeypatch):
    rows = [{"end": 15, "rim": 3, "depth": d} for d in range(1, 4)]
    rows += [{"end": 40, "rim": 8, "depth": d} for d in range(1, 4)]
    monkeypatch.setattr("graph_convert.convert.samples_of", lambda _manifest: rows)
    monkeypatch.setattr("graph_convert.convert._PAIR_BUDGET", 1, raising=False)
    params = [*_RIM, {"id": "depth", "type": "slider", "default": 2, "min": 1, "max": 3}]
    # Nine pairs of rows describe a single, forbidden combination.
    width = _lip_width(tmp_path, {"expression": "rim <= end / 2 - 1"}, params, "depth")
    assert width == {"expr": "rim"}


def test_clamp_tries_a_sample_when_defaults_conflict(tmp_path, monkeypatch):
    rows = [{"end": 15, "rim": 3, "base": 10}, {"end": 40, "rim": 8, "base": 30}]
    monkeypatch.setattr("graph_convert.convert.samples_of", lambda _manifest: rows)
    params = [*_RIM, {"id": "base", "type": "slider", "default": 30, "min": 10, "max": 30}]
    width = _lip_width(tmp_path, {"expression": "end >= base"}, params, "base")
    assert evaluate(parse_expression(width), {"end": 15, "rim": 8, "base": 10}) == 6.5


_WALL = {"id": "wall", "type": "slider", "default": 1, "min": 0.5, "max": 1.5, "step": 0.5}


@pytest.mark.parametrize("inner", [
    "min(rim - wall, (end - 2 * wall) / 2 - 1)",
    "-max(wall - rim, 1 - (end - 2 * wall) / 2)",
])
def test_clamp_replays_shared_wall_for_both_radii(tmp_path, monkeypatch, inner):
    monkeypatch.setattr("graph_convert.convert.SAMPLES", 0)
    script = f"""import cadquery as cq
inside = {inner}
outside = min(rim, end / 2 - 1)
result = cq.Workplane("XY").box(outside, inside, wall)
"""
    doc = _draft(tmp_path, script, [*_RIM, _WALL])
    box = next(n["params"] for n in doc["nodes"] if n["type"] == "box")
    for end, rim in ((40, 3), (15, 7.5), (15, 8), (17, 8)):
        for wall in (0.5, 1, 1.5):
            env = {"end": end, "rim": rim, "wall": wall}
            for item in doc.get("derived", []):
                env[item["id"]] = evaluate(parse_expression(item["expr"]), env)
            width = evaluate(parse_expression(box["w"]), env)
            depth = evaluate(parse_expression(box["d"]), env)
            assert width == min(rim, end / 2 - 1)
            assert width - depth == wall


@pytest.mark.parametrize("limit", [
    "min(rim, width / 2 - 1, height / 2 - 1)",
    "-max(-rim, 1 - width / 2, 1 - height / 2)",
])
def test_clamp_replays_both_dimensions_when_the_part_turns(tmp_path, monkeypatch, limit):
    # The flipped checkbox at the default end must describe a rectangle.
    monkeypatch.setattr("graph_convert.convert.SAMPLES", 0)
    params = [*_RIM, {"id": "turned", "type": "checkbox", "default": False}]
    script = f"""import cadquery as cq
width = 45 if turned else end
height = end if turned else 45
inside = {limit}
result = cq.Workplane("XY").box(inside, width, height)
"""
    doc = _draft(tmp_path, script, params)
    box = next(n["params"] for n in doc["nodes"] if n["type"] == "box")
    for turned in (False, True):
        env = {"end": 15, "rim": 8, "turned": turned}
        for item in doc.get("derived", []):
            env[item["id"]] = evaluate(parse_expression(item["expr"]), env)
        assert evaluate(parse_expression(box["w"]), env) == 6.5
        assert evaluate(parse_expression(box["d"]), env) == (45 if turned else 15)
        assert evaluate(parse_expression(box["h"]), env) == (15 if turned else 45)


def test_clamp_replays_only_an_allowed_crossing_once(tmp_path, monkeypatch):
    from graph_convert import convert as converter

    rows = [{"end": end, "rim": rim, "wall": 1} for end, rim in ((15, 3), (17, 3), (40, 8))]
    monkeypatch.setattr(converter, "samples_of", lambda _manifest: rows)
    calls = []
    trace = converter._trace

    def observe(folder, manifest, settings, tracer, code):
        calls.append(settings)
        return trace(folder, manifest, settings, tracer, code)

    monkeypatch.setattr(converter, "_trace", observe)
    script = """import cadquery as cq
outside = min(rim, end / 2 - 1)
bis = min(end / 2 - 1, rim)
inside = min(rim - wall, (end - 2 * wall) / 2 - 1)
result = cq.Workplane("XY").box(outside + bis, inside, wall)
"""
    _draft(tmp_path, script, [*_RIM, _WALL], [{"expression": "2 * rim < end"}])
    assert len(rows) == 3
    assert calls == [rows, [*rows, {"end": 17, "rim": 8, "wall": 1}]]


def test_clamp_does_not_replay_inputs_outside_the_common_mode(tmp_path, monkeypatch):
    # The narrow sample comes from a mode where base is adjustable. In the
    # only mode offering both inputs the default base rules out the crossing.
    rows = [{"end": 15, "rim": 3, "base": 10}, {"end": 40, "rim": 8, "base": 30}]
    monkeypatch.setattr("graph_convert.convert.samples_of", lambda _manifest: rows)
    params = [_RIM[0], {**_RIM[1], "modes": ["row"]},
              {"id": "base", "type": "slider", "default": 30, "min": 10, "max": 30,
               "modes": ["other"]}]
    manifest = {
        "modes": [{"id": name, "parts": [name], "cq_file": "main.py"}
                  for name in ("row", "other")],
        "parameters": params,
        "constraints": [{"expression": "end >= base"}],
    }
    script = """import cadquery as cq
result = cq.Workplane("XY").box(min(rim, end / 2 - 1), end, base)
"""
    (tmp_path / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "main.py").write_text(script, encoding="utf-8")
    doc, missing = convert(tmp_path)
    assert not missing and not validate(doc, SOLID_PACK)
    width = next(n["params"]["w"] for n in doc["nodes"] if n["type"] == "box")
    assert width == {"expr": "rim"}


def test_clamp_does_not_combine_sliders_from_unrelated_modes(tmp_path, monkeypatch):
    monkeypatch.setattr("graph_convert.convert.SAMPLES", 0)
    manifest = {
        "modes": [{"id": name, "parts": [name], "cq_file": "main.py"}
                  for name in ("first", "second")],
        "parameters": [{**_RIM[0], "modes": ["first"]},
                       {**_RIM[1], "visible_in_modes": ["second"]}],
    }
    script = """import cadquery as cq
result = cq.Workplane("XY").box(min(rim, end / 2 - 1), end, 2)
"""
    (tmp_path / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "main.py").write_text(script, encoding="utf-8")
    doc, missing = convert(tmp_path)
    assert not missing and not validate(doc, SOLID_PACK)
    width = next(n["params"]["w"] for n in doc["nodes"] if n["type"] == "box")
    assert width == {"expr": "rim"}


def test_disjoint_ranges_and_shared_inputs_stay_compact(tmp_path):
    # The rim alone can never exceed the entire end. Each use of end in the
    # final dimension must refer to the same value.
    script = """import cadquery as cq
result = cq.Workplane("XY").box(min(rim, end), max(rim, end), min(end, end + 4))
"""
    doc = _draft(tmp_path, script, _RIM)
    box = next(n["params"] for n in doc["nodes"] if n["type"] == "box")
    assert [box[key] for key in ("w", "d", "h")] == [
        {"expr": "rim"}, {"expr": "end"}, {"expr": "end"}]


@pytest.mark.geometry
def test_clamp_keeps_the_inner_edge_at_the_combined_limits(tmp_path, monkeypatch):
    monkeypatch.setattr("graph_convert.convert.SAMPLES", 0)
    script = """import cadquery as cq
lip = max(1.5, min(rim, end / 2 - 1))
gap = end - 2 * lip
result = (cq.Workplane("XY").polyline([(-10, 0), (10, 0), (gap / 2, 8), (-gap / 2, 8)])
          .close().extrude(3))
"""
    graph = transpile(_draft(tmp_path, script, _RIM))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for values in ({"end": 40, "rim": 3}, {"end": 15, "rim": 7.5}, {"end": 15, "rim": 8}):
        source, converted = (_shape(str(tmp_path / name), values, "body")
                             for name in ("main.py", "graph.py"))
        assert source.isValid() and converted.isValid()
        assert compare_solids(source, converted)[1] == []


_SPACING = [
    {"id": "span", "type": "slider", "default": 240, "min": 80, "max": 400, "step": 5},
    {"id": "pitch", "type": "slider", "default": 20, "min": 8, "max": 60, "step": 0.5},
]
_SPACED = """import cadquery as cq
span = max(80, min(span, 400))
pitch = max(8, min(pitch, 60))
bar = cq.Workplane("XY").box(12, span, 2, centered=(True, True, False))
cutters = []
for j in range(int(span / pitch) + 1):
    y = -span / 2 + pitch * j
    if abs(y) > span / 2 - 2:
        continue
    for x in (-3, 3):
        cutters.append(cq.Solid.makeCylinder(1, 4, cq.Vector(x, y, -1), cq.Vector(0, 0, 1)))
if cutters:
    bar = bar.cut(cq.Workplane(obj=cq.Compound.makeCompound(cutters)))
result = bar
"""


@pytest.mark.parametrize("xs", [(-3,), (-3, 3), (-5, -2, 2, 5)])
def test_spaced_cutters_keep_every_position_in_order(tmp_path, xs):
    doc = _draft(tmp_path, _SPACED.replace("(-3, 3)", repr(xs)), _SPACING)
    row, = [n["params"] for n in doc["nodes"] if n["type"] == "repeat"]
    # The common shift may sit on either side of the repeat.
    shift, = [n["params"] for n in doc["nodes"]
              if n["type"] == "translate" and "y" in n["params"]]
    assert row["joined"] is False

    for span, pitch in ((80, 60), (80, 40), (80, 39.5), (80, 39), (390, 10.5), (400, 8)):
        env = {"span": span, "pitch": pitch}

        def read(value, scope=env):
            return evaluate(parse_expression(value), scope) if isinstance(value, dict) else value

        for item in doc.get("derived", []):
            env[item["id"]] = evaluate(parse_expression(item["expr"]), env)
        expected = []
        for j in range(int(span / pitch) + 1):
            y = -span / 2 + pitch * j
            if abs(y) <= span / 2 - 2:
                expected.extend((x, y) for x in xs)
        assert read(row["count"]) == len(expected)
        dx, dy = read(shift.get("x", 0)), read(shift["y"])
        points = []
        for i in range(len(expected)):
            env["i"] = i
            points.append((dx + read(row["x"]), dy + read(row["y"])))
        assert points == expected


@pytest.mark.parametrize(("find", "replace"), [
    ("abs(y) >", "abs(y) >="),
    ("span / 2 - 2", "span / 2 - 5"),
    ("span / 2 - 2", "span / 2 - 1e-20"),
    ("max(8, min(pitch, 60))", "pitch"),
    ("min(span, 400)", "min(span, 900)"),
    ("(-3, 3)", "(-4, -2, 0, 2, 4)"),
    ("makeCylinder(1,", "makeCylinder(1 + x / 10,"),
    ("cq.Vector(x, y, -1)", "cq.Vector(x, 2 * y, -1)"),
])
def test_spaced_cutters_require_explicit_bounds_and_the_exact_guard(tmp_path, find, replace):
    params = [{**_SPACING[0], "default": 100, "max": 110}, {**_SPACING[1], "min": 15}]
    doc = _draft(tmp_path, _SPACED.replace(find, replace), params)
    assert not any(n["type"] == "repeat" for n in doc["nodes"])


@pytest.mark.geometry
def test_spaced_cutters_keep_the_last_pair_at_the_exact_clearance(tmp_path):
    graph = transpile(_draft(tmp_path, _SPACED, _SPACING))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for span, pitch, pairs in ((100, 24.5, 4), (100, 25, 3), (140, 10, 13)):
        source, converted = (_shape(str(tmp_path / path), {"span": span, "pitch": pitch}, "body")
                             for path in ("main.py", "graph.py"))
        for body in (source, converted):
            assert body.isValid() and len(body.Solids()) == 1
            assert len(body.Faces()) == 6 + 2 * pairs
        assert compare_solids(source, converted)[1] == []


_CORNERS = [
    {"id": "upright", "type": "checkbox", "default": False},
    {"id": "corner", "type": "slider", "default": 0.8, "min": 0, "max": 2, "step": 0.1},
]
_TURNED_BOX = """import cadquery as cq
if upright:
    plane = "XZ"
else:
    plane = "XY"
body = cq.Workplane(plane).box(18, 12, 6)
if corner > 0.05:
    body = body.edges("|Z").fillet(corner)
result = body
"""


def _corner_rows(radius=0.8):
    return [{"upright": False, "corner": 0.8}, {"upright": False, "corner": 0.0},
            {"upright": True, "corner": radius}]


def _trace_rows(monkeypatch, rows):
    from graph_convert.trace import settings_of

    calls = []

    def capture(tracer, manifest, samples):
        calls.append(samples)
        return settings_of(tracer, manifest, samples)

    monkeypatch.setattr("graph_convert.convert.samples_of", lambda _: rows)
    monkeypatch.setattr("graph_convert.convert.settings_of", capture)
    return calls


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("radius", [0.0, 0.8])
def test_sparse_guard_keeps_both_finishes_in_either_order(tmp_path, monkeypatch, reverse, radius):
    # The vertical box was sampled with only one finish. The horizontal box
    # reached the very same condition with both finishes.
    rows = _corner_rows(radius)
    if reverse:
        rows.reverse()
    calls = _trace_rows(monkeypatch, rows)
    doc = _draft(tmp_path, _TURNED_BOX, _CORNERS)
    missing = {"upright": True, "corner": 0.0 if radius else 0.8}
    assert calls == [rows, [*rows, missing]]
    final = doc["nodes"][-1]
    assert final["type"] == "select"
    for side in (True, False):
        for corner in (0, 0.8):
            env = {"upright": side, "corner": corner}
            assert bool(evaluate(parse_expression(final["params"]["when"]), env)) == bool(corner)


@pytest.mark.parametrize("severity", ["error", "warning"])
def test_sparse_guard_honors_hard_rules(tmp_path, monkeypatch, severity):
    rows = _corner_rows()
    calls = _trace_rows(monkeypatch, rows)
    rule = {"severity": severity, "expression": "!upright || corner > 0.05"}
    _draft(tmp_path, _TURNED_BOX, _CORNERS, [rule])
    assert calls == ([rows] if severity == "error"
                     else [rows, [*rows, {"upright": True, "corner": 0.0}]])


@pytest.mark.parametrize("limit", ["_PAIR_BUDGET", "_EXTRA_SETTINGS"])
def test_sparse_guard_respects_both_budgets(tmp_path, monkeypatch, limit):
    rows = _corner_rows()
    calls = _trace_rows(monkeypatch, rows)
    monkeypatch.setattr("graph_convert.convert." + limit, 0)
    _draft(tmp_path, _TURNED_BOX, _CORNERS)
    assert calls == [rows]


def test_sparse_guard_requires_a_mixed_path(tmp_path, monkeypatch):
    rows = _corner_rows()[1:]
    calls = _trace_rows(monkeypatch, rows)
    _draft(tmp_path, _TURNED_BOX, _CORNERS)
    assert calls == [rows]


def test_sparse_guard_does_not_move_an_off_grid_preset(tmp_path, monkeypatch):
    rows = _corner_rows()
    rows[1]["corner"] = 0.03
    calls = _trace_rows(monkeypatch, rows)
    _draft(tmp_path, _TURNED_BOX, _CORNERS)
    assert calls == [rows]


def test_sparse_guard_does_not_move_a_control_used_by_the_path(tmp_path, monkeypatch):
    rows = [{"corner": 0.8, "depth": 10}, {"corner": 0.0, "depth": 10},
            {"corner": 2.0, "depth": 12}]
    calls = _trace_rows(monkeypatch, rows)
    params = [_CORNERS[1], {"id": "depth", "default": 10, "type": "slider", "min": 8, "max": 12}]
    script = _TURNED_BOX.replace("if upright:", "if corner > 1:").replace("18, 12", "18, depth")
    _draft(tmp_path, script, params)
    assert calls == [rows]


def test_sparse_guard_leaves_room_for_a_crossed_limit(tmp_path, monkeypatch):
    rows = [{**row, "end": 40 if i else 15, "rim": 8.0 if i else 3.0}
            for i, row in enumerate(_corner_rows())]
    calls = _trace_rows(monkeypatch, rows)
    monkeypatch.setattr("graph_convert.convert._EXTRA_SETTINGS", 1)
    script = _TURNED_BOX.replace("box(18,", "box(min(rim, end / 2 - 1),")
    _draft(tmp_path, script, [*_CORNERS, *_RIM])
    assert calls == [rows, [*rows, {**rows[0], "rim": 8.0}]]


def test_sparse_guard_needs_a_common_mode_for_this_part(tmp_path, monkeypatch):
    rows = _corner_rows()
    calls = _trace_rows(monkeypatch, rows)
    manifest = {
        "modes": [{"id": mode, "parts": [mode], "cq_file": "main.py"}
                  for mode in ("flat", "turned")],
        "parameters": [{**_CORNERS[0], "modes": ["turned"]},
                       {**_CORNERS[1], "visible_in_modes": ["flat"]}],
    }
    (tmp_path / "main.py").write_text(_TURNED_BOX, encoding="utf-8")
    (tmp_path / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    convert(tmp_path)
    assert calls == [rows]


@pytest.mark.geometry
def test_sparse_guard_never_fillets_at_zero(tmp_path, monkeypatch):
    _trace_rows(monkeypatch, _corner_rows())
    graph = transpile(_draft(tmp_path, _TURNED_BOX, _CORNERS))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for side in (True, False):
        for corner in (0, 0.8):
            env = {"upright": side, "corner": corner}
            source, converted = (_shape(str(tmp_path / file), env, "body")
                                 for file in ("main.py", "graph.py"))
            assert converted.isValid() and len(converted.Solids()) == 1
            assert len(converted.Faces()) == (10 if corner else 6)
            assert compare_solids(source, converted)[1] == []


def test_checkbox_text_length_keeps_the_input_boolean(tmp_path):
    script = ('import cadquery as cq\n'
              'result = cq.Workplane("XY").box(len(str(checked)), 2, 3)')
    parameters = [{"id": "checked", "type": "checkbox", "default": True}]
    doc = _draft(tmp_path, script, parameters)
    assert doc["parameters"]["checked"]["default"] is True
    width = next(n["params"]["w"] for n in doc["nodes"] if n["type"] == "box")
    for value in (False, True):
        env = {"checked": value}
        for item in doc.get("derived", []):
            env[item["id"]] = evaluate(parse_expression(item["expr"]), env)
        assert evaluate(parse_expression(width), env) == len(str(value))


@pytest.mark.geometry
@pytest.mark.parametrize("width", [
    '5 if str(checked) == "True" else 2',
    '5 if str(checked).strip().lower() in ("1", "true", "yes", "on") else 2',
    '5 if str(checked).upper() != "FALSE" else 2',
    '5 if str(checked)[0] == "T" else 2',
    '5 if str(checked).casefold().startswith("t") else 2',
    '{"False": 2, "True": 5}[str(checked)]',
    '{"false": 2, "true": 5}[str(checked).lower()]',
])
def test_checkbox_text_keeps_both_branches(tmp_path, width):
    script = ('import cadquery as cq\n'
              f'width = {width}\n'
              'result = cq.Workplane("XY").box(width, 2, 3)\n')
    parameters = [{"id": "checked", "type": "checkbox", "default": False}]
    doc = _draft(tmp_path, script, parameters)
    (tmp_path / "graph.py").write_text(transpile(doc), encoding="utf-8")
    for value, volume in ((False, 12), (True, 30)):
        source, converted = (_shape(str(tmp_path / name), {"checked": value}, "body")
                             for name in ("main.py", "graph.py"))
        assert source.isValid() and converted.isValid()
        assert source.Volume() == pytest.approx(volume)
        assert compare_solids(source, converted)[1] == []


def test_move_to_replaces_the_previous_points_in_local_coordinates(tmp_path):
    script = """import cadquery as cq
result = (cq.Workplane("XY").pushPoints([(2, 3), (4, 5)])
          .moveTo(7, -2).rect(2, 4).extrude(1))
"""
    doc = _draft(tmp_path, script)
    profiles = [n["params"] for n in doc["nodes"] if n["type"] == "profile_rect"]
    assert [(p["x"], p["y"]) for p in profiles] == [(7, -2)]


@pytest.mark.geometry
@pytest.mark.parametrize("drawing", [
    '.center(3, -1).rect(24, 18).moveTo(0, n).rect(6, 3).extrude(2)',
    '.rect(20, 12).moveTo(-n, 0).rect(2, 4).moveTo(n, 0).rect(2, 4).extrude(1)',
    '.moveTo(n, 2).move(1, -3).circle(2).extrude(1)',
    '.pushPoints([(1, 2), (3, 4)]).move(n, 0).box(2, 3, 4)',
    '.pushPoints([(3, 4)]).moveTo(n, 1).line(2, 0).line(0, 3).close().extrude(1)',
])
def test_moved_workplane_point_is_used_by_the_next_drawing(tmp_path, drawing):
    script = 'import cadquery as cq\nresult = cq.Workplane("XY")' + drawing
    graph = transpile(_draft(tmp_path, script, _COUNT))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for count in (2, 5):
        source, converted = (_shape(str(tmp_path / name), {"n": count}, "body")
                             for name in ("main.py", "graph.py"))
        assert source.isValid() and converted.isValid()
        assert compare_solids(source, converted)[1] == []


@pytest.mark.geometry
@pytest.mark.parametrize("direction", [
    (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, -1),
    (1, 1, 0), (1, 2, 3), (2, 3, 1), (3, 1, 2), (-1, 1, -1),
])
def test_oriented_box_keeps_the_local_axes_and_anchor(tmp_path, direction):
    script = f"""import cadquery as cq
result = cq.Solid.makeBox(2, 3, 5, pnt=(7, -2, 9), dir={direction})
"""
    graph = transpile(_draft(tmp_path, script))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    source, converted = (_shape(str(tmp_path / name), {}, "body")
                         for name in ("main.py", "graph.py"))
    assert source.isValid() and converted.isValid()
    assert compare_solids(source, converted)[1] == []


@pytest.mark.geometry
@pytest.mark.parametrize("body", [
    "cq.Solid.makeCylinder(2, 3, dir=(1, 0, 0))",
    "cq.Solid.makeCone(3, 2, 1, dir=(0, 1, 0))",
    "cq.Solid.makeTorus(4, 1, dir=(1, 0, 0))",
    'cq.Workplane("XY").cylinder(3, 2, direct=(1, 0, 0))',
])
def test_directed_primitive_preserves_the_seam(tmp_path, body):
    graph = transpile(_draft(tmp_path, "import cadquery as cq\nresult = " + body))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    source, converted = (_shape(str(tmp_path / name), {}, "body")
                         for name in ("main.py", "graph.py"))
    assert compare_solids(source, converted)[1] == []
    assert len(source.Vertices()) == len(converted.Vertices())
    for point in source.Vertices():
        assert any((point.Center() - vertex.Center()).Length < 1e-10
                   for vertex in converted.Vertices())


@pytest.mark.geometry
def test_plane_uses_the_implied_or_explicit_x_direction(tmp_path):
    for x in (None, (0, 1, 0)):
        script = f"""import cadquery as cq
plane = cq.Plane((3, 4, 5), xDir={x}, normal=(1, 0, 0))
result = cq.Workplane(plane).box(2, 4, 6, centered=False)
"""
        graph = transpile(_draft(tmp_path, script))
        (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
        source, converted = (_shape(str(tmp_path / name), {}, "body")
                             for name in ("main.py", "graph.py"))
        assert compare_solids(source, converted)[1] == []


def _spokes(axis):
    return f"""import cadquery as cq
hub = cq.Workplane("XY").cylinder(8, 10)
rod = (cq.Workplane("XY").circle(1.8).extrude(24).translate((0, 0, -6))
       .rotate((0, 0, 0), {axis}, 70))
for i in range(n):
    spoke = rod.rotate((0, 0, 0), (0, 0, 1), 360 / n * i)
    hub = hub.union(spoke)
result = hub
"""


@pytest.mark.parametrize(("axis", "maximum", "compact"), [
    ((1, 0, 0), 5, False), ((0, 1, 0), 5, False),
    ((0, 0, 1), 5, True), ((0, 1, 0), 40, False), ((0, 1, 0), 41, True),
])
def test_only_short_tilted_spokes_are_joined_one_at_a_time(tmp_path, axis, maximum, compact):
    doc = _draft(tmp_path, _spokes(axis), [{**_COUNT[0], "max": maximum}])
    types = [node["type"] for node in doc["nodes"]]
    assert ("pattern_polar" in types) is compact
    if not compact:
        assert types.count("union") == maximum


@pytest.mark.geometry
def test_each_tilted_spoke_joins_the_hub_in_source_order(tmp_path):
    graph = transpile(_draft(tmp_path, _spokes((0, 1, 0)), _COUNT))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for count in (2, 3, 5):
        source, converted = (_shape(str(tmp_path / name), {"n": count}, "body")
                             for name in ("main.py", "graph.py"))
        assert source.isValid() and converted.isValid()
        assert len(source.Solids()) == len(converted.Solids()) == 1
        assert compare_solids(source, converted)[1] == []


_GROUPED_SPOKES = """import cadquery as cq
hub = cq.Workplane("XY").cylinder(8, 10)
rod = cq.Workplane("XY").circle(2).extrude(24).rotate((0, 0, 0), (0, 1, 0), 70)
row = None
for i in range(n):
    spoke = rod.rotate((0, 0, 0), (0, 0, 1), 360 / n * i)
    row = spoke if row is None else row.union(spoke)
"""


@pytest.mark.parametrize("finish", [
    "result = hub.union(row)",
    "for j in range(n + 40):\n    hub = hub.union(row)\nresult = hub",
])
def test_tilted_spokes_grouped_before_the_hub_keep_the_group(tmp_path, finish):
    # An existing row can be reused by another loop. Its spoke count
    # must not force that unrelated loop to expand.
    doc = _draft(tmp_path, _GROUPED_SPOKES + finish, _COUNT)
    nodes = {node["id"]: node for node in doc["nodes"]}
    join = doc["nodes"][-1]
    assert join["type"] == "union"
    assert nodes[join["inputs"]["b"]]["type"] == "pattern_polar"


def test_reusing_tilted_spokes_does_not_group_separate_joins(tmp_path):
    # The two loops can produce an identical, shared pattern node.
    # Only the first loop groups the spokes before joining the hub.
    script = _GROUPED_SPOKES + """
for j in range(n):
    spoke = rod.rotate((0, 0, 0), (0, 0, 1), 360 / n * j)
    hub = hub.union(spoke)
result = hub.union(row.translate((0, 0, 3)))
"""
    doc = _draft(tmp_path, script, _COUNT)
    types = [node["type"] for node in doc["nodes"]]
    assert types.count("pattern_polar") == 1
    assert types.count("union") == _COUNT[0]["max"] + 1


def test_tilted_spokes_used_as_cutters_keep_their_pattern(tmp_path):
    script = _spokes((1, 0, 0)).replace("hub.union(spoke)", "hub.cut(spoke)")
    doc = _draft(tmp_path, script, _COUNT)
    assert any(n["type"] == "pattern_polar" for n in doc["nodes"])


def _cross_drill(axis=(1, 0, 0), profile="circle(2)", both=True, offset=1, maximum=5):
    return f"""import cadquery as cq
n = max(2, min(n, {maximum}))
body = cq.Workplane("XY").cylinder(16, 12)
for i in range(n):
    tool = (cq.Workplane("XY").{profile}.extrude(17, both={both})
            .rotate((0, 0, 0), {axis}, 90)
            .rotate((0, 0, 0), (0, 0, 1), 360 / n * i)
            .translate((0, 0, {offset})))
    body = body.cut(tool)
result = body
"""


@pytest.mark.parametrize(("axis", "maximum", "offset", "compact"), [
    ((1, 0, 0), 6, 1, False), ((0, 1, 0), 6, 0, False),
    ((0, 0, 1), 6, 1, True), ((1, 0, 0), 40, 2, False), ((1, 0, 0), 41, 2, True),
])
def test_only_short_cross_drills_keep_each_cut(tmp_path, axis, maximum, offset, compact):
    params = [{**_COUNT[0], "max": maximum}]
    doc = _draft(tmp_path, _cross_drill(axis, offset=offset, maximum=maximum), params)
    types = [node["type"] for node in doc["nodes"]]
    assert ("pattern_polar" in types) is compact
    assert types.count("cut") == (1 if compact else maximum)


@pytest.mark.parametrize(("profile", "both"), [
    ("circle(2)", False), ("rect(2, 4)", True), ("center(2, 0).circle(2)", True),
])
def test_other_polar_cutters_stay_compact(tmp_path, profile, both):
    doc = _draft(tmp_path, _cross_drill(profile=profile, both=both), _COUNT)
    assert any(node["type"] == "pattern_polar" for node in doc["nodes"])


@pytest.mark.parametrize(("radius", "length"), [(2, 15), (3, 17)])
def test_unequal_halves_keep_the_polar_pattern(tmp_path, radius, length):
    tools = ('circle(2).extrude(17).union('
             f'cq.Workplane("XY").circle({radius}).extrude(-{length}))')
    script = _cross_drill().replace("circle(2).extrude(17, both=True)", tools)
    doc = _draft(tmp_path, script, _COUNT)
    assert any(node["type"] == "pattern_polar" for node in doc["nodes"])


def test_cross_drills_respect_the_authors_grouping(tmp_path):
    script = _cross_drill().replace("for i", "row = None\nfor i").replace(
        "body = body.cut(tool)\nresult = body",
        "row = tool if row is None else row.union(tool)\nresult = body.cut(row)")
    types = [node["type"] for node in _draft(tmp_path, script, _COUNT)["nodes"]]
    assert types.count("pattern_polar") == types.count("cut") == 1


def test_symbolic_cross_drill_keeps_both_halves_and_the_start_angle(tmp_path):
    script = _cross_drill().replace("17, both", "15 + n, both").replace("360 / n", "15 + 360 / n")
    doc = _draft(tmp_path, script, _COUNT)
    types = [node["type"] for node in doc["nodes"]]
    assert "pattern_polar" not in types
    assert types.count("cut") == _COUNT[0]["max"]
    env = {"n": _COUNT[0]["max"]}
    for item in doc.get("derived", []):
        env[item["id"]] = evaluate(parse_expression(item["expr"]), env)

    def read(value):
        return evaluate(parse_expression(value), env) if isinstance(value, dict) else value

    angles = [read(node["params"]["angle"]) for node in doc["nodes"]
              if node["type"] == "rotate" and node["params"]["axis"] == "z"]
    assert angles == [15 + 360 / env["n"] * i for i in range(env["n"])]
    heights = {read(node["params"]["height"]) for node in doc["nodes"]
               if node["type"] == "extrude"}
    assert {15 + env["n"], -(15 + env["n"])} <= heights


def _radial_spokes(plane="YZ", shift=0, offset=2):
    return f"""import cadquery as cq
n = max(2, min(n, 6))
body = cq.Workplane("XY").cylinder(10, 6)
for i in range(n):
    spoke = (cq.Workplane("{plane}").center({shift}, 0).circle(1).extrude(12)
             .rotate((0, 0, 0), (0, 0, 1), 360 / n * i + 180 / n)
             .translate((0, 0, {offset})))
    body = body.union(spoke)
result = body
"""


@pytest.mark.parametrize(("plane", "shift", "offset", "compact"), [
    ("YZ", 0, 2, False), ("XZ", 0, 0, False), ("XY", 0, 2, True), ("YZ", 2, 2, True),
])
def test_centred_radial_spokes_meet_the_hub_in_order(tmp_path, plane, shift, offset, compact):
    script = _radial_spokes(plane, shift, offset)
    doc = _draft(tmp_path, script, [{**_COUNT[0], "max": 6}])
    types = [node["type"] for node in doc["nodes"]]
    assert ("pattern_polar" in types) is compact
    assert types.count("union") == (1 if compact else 6)


@pytest.mark.parametrize("script", [_cross_drill(maximum=6), _radial_spokes()],
                         ids=["drill", "spoke"])
@pytest.mark.parametrize(("first", "last"), [(3, 6), (2, 5)])
def test_missing_either_count_limit_keeps_the_pattern(tmp_path, monkeypatch, script, first, last):
    monkeypatch.setattr("graph_convert.convert.samples_of",
                        lambda _: [{"n": first}, {"n": 4}, {"n": last}])
    doc = _draft(tmp_path, script, [{**_COUNT[0], "max": 6}])
    assert any(node["type"] == "pattern_polar" for node in doc["nodes"])


def test_a_fractional_sample_does_not_prove_an_integer_run(tmp_path, monkeypatch):
    samples = [{"n": n} for n in (2, 3.5, 5)]
    monkeypatch.setattr("graph_convert.convert.samples_of", lambda _: samples)
    script = _cross_drill().replace("range(n)", "range(int(n))")
    doc = _draft(tmp_path, script, [{**_COUNT[0], "step": 0.5}])
    assert any(node["type"] == "pattern_polar" for node in doc["nodes"])


@pytest.mark.parametrize("bound", ["min", "max"])
def test_sampled_limits_alone_cannot_bound_a_cross_drill(tmp_path, bound):
    params = [{**_COUNT[0], "id": name, "max": 40} for name in ("left", "right")]
    script = _cross_drill().replace("max(2, min(n, 5))", f"{bound}(left, right)")
    doc = _draft(tmp_path, script, params)
    assert any(node["type"] == "pattern_polar" for node in doc["nodes"])


def test_cross_drill_truncates_a_count_between_sampled_values(tmp_path):
    # A pair of integer settings outside the trace gives a fractional input
    # to int(). The compact pattern would still take the whole passes only.
    script = "import math\n" + _cross_drill(maximum=6).replace(
        "n = max(2, min(n, 6))",
        "extra = math.floor(1 / (1 + abs(left - 7) + abs(right - 9)))\n"
        "n = max(2, min(int(n + 0.5 * extra), 6))").replace("360 / n * i", "60 * i")
    params = [{**_COUNT[0], "id": name, "max": 6 if name == "n" else 40}
              for name in ("n", "left", "right")]
    doc = _draft(tmp_path, script, params)
    guards = [parse_expression(node["params"]["when"]) for node in doc["nodes"]
              if node["type"] == "select"]
    assert len(guards) == 4
    for n in range(2, 7):
        env = {"left": 7, "right": 9, "n": n}
        for item in doc.get("derived", []):
            env[item["id"]] = evaluate(parse_expression(item["expr"]), env)
        assert [bool(evaluate(when, env)) for when in guards] == [n >= i for i in range(3, 7)]


def test_cross_drill_does_not_expand_another_call_to_the_same_loop(tmp_path):
    script = """import cadquery as cq
def drills(body, count, z):
    for i in range(count):
        tool = (cq.Workplane("XY").circle(1).extrude(15, both=True)
                .rotate((0, 0, 0), (1, 0, 0), 90)
                .rotate((0, 0, 0), (0, 0, 1), 360 / count * i)
                .translate((0, 0, z)))
        body = body.cut(tool)
    return body
body = cq.Workplane("XY").cylinder(12, 10)
body = drills(body, max(2, min(n, 6)), 3)
result = drills(body, min(left, right), -3)
"""
    params = [{**_COUNT[0], "id": name, "max": 6 if name == "n" else 40}
              for name in ("n", "left", "right")]
    types = [node["type"] for node in _draft(tmp_path, script, params)["nodes"]]
    assert types.count("cut") == 7
    assert types.count("pattern_polar") == 1


def test_cross_drill_does_not_split_multiple_operations_per_pass(tmp_path):
    script = _cross_drill().replace(
        "body.cut(tool)", "body.cut(tool).cut(tool.translate((0, 0, 4)))")
    types = [node["type"] for node in _draft(tmp_path, script, _COUNT)["nodes"]]
    assert types.count("cut") == 2
    assert "pattern_polar" in types


@pytest.mark.geometry
@pytest.mark.parametrize("script", [_cross_drill(), _radial_spokes()], ids=["drill", "spoke"])
def test_radial_solids_follow_the_source(tmp_path, script):
    doc = _draft(tmp_path, script, [{**_COUNT[0], "max": 6}])
    (tmp_path / "graph.py").write_text(transpile(doc), encoding="utf-8")
    for n in (3, 4):
        source, converted = (_shape(str(tmp_path / name), {"n": n}, "body")
                             for name in ("main.py", "graph.py"))
        assert source.isValid() and converted.isValid()
        assert len(source.Solids()) == len(converted.Solids()) == 1
        assert compare_solids(source, converted)[1] == []


_HOOK_ROW = """import cadquery as cq
plate = cq.Workplane("XY").box(40, 42 * n, 1.2, centered=(True, True, False))
for i in range(n):
    y = (n - 1) * 21 - 42 * i
    post = (cq.Workplane("XY").center(0, y).circle(1.95).extrude(9.95)
            .translate((0, 0, -0.4)))
    ring = cq.Solid.makeTorus(8.75, 1.95, pnt=(0, y, 9.95), dir=(1, 0, 0))
    block = (cq.Workplane("XY").box(26.25, 26.25, 26.25, centered=(True, False, True))
             .translate((0, y, 9.95)))
    arc = cq.Workplane(obj=ring).cut(block)
    hook = post.union(arc)
    plate = plate.union(hook)
result = plate
"""


@pytest.mark.parametrize(("maximum", "compact"), [(4, False), (40, False), (41, True)])
def test_hooks_built_in_place_only_expand_short_rows(tmp_path, maximum, compact):
    doc = _draft(tmp_path, _HOOK_ROW, [{**_COUNT[0], "max": maximum}])
    types = [node["type"] for node in doc["nodes"]]
    assert ("pattern_linear" in types) is compact
    if not compact:
        assert types.count("union") == 2 * maximum


@pytest.mark.parametrize(("original", "replacement"), [
    ("plate.union(hook)", "plate.cut(hook)"),
    ("post.union(arc)", "post.union(cq.Workplane(obj=ring))"),
    ("post.union(arc)", "post.union(block)"),
])
def test_unrelated_linear_rows_stay_compact(tmp_path, original, replacement):
    doc = _draft(tmp_path, _HOOK_ROW.replace(original, replacement), _COUNT)
    assert any(node["type"] == "pattern_linear" for node in doc["nodes"])


def test_repeated_complete_hook_keeps_its_translation(tmp_path):
    # Moving a finished assembly and building its features in place are different.
    script = _HOOK_ROW.replace("y = (n - 1) * 21 - 42 * i", "y = 0")
    script = script.replace("plate.union(hook)", "plate.union(hook.translate((0, 42 * i, 0)))")
    doc = _draft(tmp_path, script, _COUNT)
    assert any(node["type"] == "pattern_linear" for node in doc["nodes"])


@pytest.mark.geometry
def test_independent_hook_joins_keep_both_arches(tmp_path):
    graph = transpile(_draft(tmp_path, _HOOK_ROW, _COUNT))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    source, converted = (_shape(str(tmp_path / name), {"n": 2}, "body")
                         for name in ("main.py", "graph.py"))
    assert source.isValid() and converted.isValid()
    assert len(source.Solids()) == len(converted.Solids()) == 1
    for y in (21, -21):
        for shape in (source, converted):
            assert shape.Solids()[0].isInside((0, y - 8.75, 9.95))
    assert compare_solids(source, converted)[1] == []


def _alternating(first, second):
    return f"""import cadquery as cq
body = cq.Workplane("XY").box(40, 6, 2)
for i in range(n):
    first = cq.Workplane("XY").box(1, 2, 6).translate((3 * i, 0, 0))
    second = cq.Workplane("XY").box(1, 2, 4).translate((3 * (i + 1), 0, 0))
    body = body.{first}(first).{second}(second)
result = body
"""


@pytest.mark.geometry
@pytest.mark.parametrize(("first", "second"), [("cut", "union"), ("union", "cut")])
def test_a_later_pass_can_change_an_earlier_join_or_cut(tmp_path, first, second):
    graph = transpile(_draft(tmp_path, _alternating(first, second), _COUNT))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for count in (2, 3, 5):
        source, converted = (_shape(str(tmp_path / name), {"n": count}, "body")
                             for name in ("main.py", "graph.py"))
        assert source.isValid() and converted.isValid()
        assert compare_solids(source, converted)[1] == []


@pytest.mark.parametrize("operation", ["cut", "union"])
def test_consistent_operations_can_still_use_a_long_row(tmp_path, operation):
    script = _alternating(operation, operation).replace("range(n)", "range(41)")
    doc = _draft(tmp_path, script)
    assert any(node["type"] in ("pattern_linear", "repeat") for node in doc["nodes"])
    assert doc["nodes"][-1]["type"] == operation


def test_long_mixed_operations_stay_on_the_waiting_list(tmp_path):
    with pytest.raises(Unsupported, match="40"):
        _draft(tmp_path, _alternating("cut", "union").replace("range(n)", "range(41)"))


def test_symmetric_extrusion_uses_both_sides_of_the_profile(tmp_path):
    script = 'import cadquery as cq\nresult = cq.Workplane("YZ").circle(2).extrude(4, both=True)'
    doc = _draft(tmp_path, script)
    heights = [node["params"]["height"] for node in doc["nodes"] if node["type"] == "extrude"]
    assert sorted(heights) == [-4, 4]
    assert doc["nodes"][-1]["type"] == "union"


@pytest.mark.geometry
def test_symmetric_crossbar_matches_the_posts_at_both_joints(tmp_path):
    script = """import cadquery as cq

def post(y):
    return cq.Workplane("XY").center(3.9, y).circle(0.8).extrude(4.75).translate((0, 0, -0.4))

bar = cq.Workplane("XZ").center(3.9, 4.35).circle(0.8).extrude(2.3, both=True)
result = post(-1.9).union(post(1.9)).union(bar)
"""
    graph = transpile(_draft(tmp_path, script))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    source, converted = (_shape(str(tmp_path / name), {}, "body")
                         for name in ("main.py", "graph.py"))
    assert source.isValid() and converted.isValid()
    assert len(source.Solids()) == len(converted.Solids()) == 1
    assert compare_solids(source, converted)[1] == []


@pytest.mark.geometry
def test_double_ended_lead_keeps_two_watertight_connections(tmp_path):
    script = """import cadquery as cq

def rod(radius, reach):
    return (cq.Workplane("YZ").transformed(offset=cq.Vector(0, 110.5, 0))
            .circle(radius).extrude(reach, both=True))

result = rod(65, 133.25).union(rod(5.525, 296.14))
for x in (-290.615, 290.615):
    pin = (cq.Workplane("XY").transformed(offset=cq.Vector(x, 0, -0.01))
           .circle(5.525).extrude(110.52))
    result = result.union(pin)
"""
    graph = transpile(_draft(tmp_path, script))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    source, converted = (_shape(str(tmp_path / name), {}, "body")
                         for name in ("main.py", "graph.py"))
    assert source.isValid() and converted.isValid()
    assert len(source.Solids()) == len(converted.Solids()) == 1
    assert compare_solids(source, converted)[1] == []


_BRANCH = """import cadquery as cq
pts = [(0, 0), (3, 0), (3, 2)]
if n > 3:
    pts += [(2, 2), (2, n), (0, n)]
else:
    pts.append((0, 2))
result = cq.Workplane("XY").polyline(pts).close().extrude(1)
"""


def test_conditional_corners_use_both_shapes(tmp_path):
    doc = _draft(tmp_path, _BRANCH, _COUNT)
    outlines = [node for node in doc["nodes"] if node["type"] == "profile_polyline"]
    assert sorted(len(node["params"]["points"]) for node in outlines) == [4, 6]
    assert doc["nodes"][-1]["type"] == "select"


@pytest.mark.geometry
def test_conditional_outline_matches_each_branch(tmp_path):
    graph = transpile(_draft(tmp_path, _BRANCH, _COUNT))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for count in (2, 3, 4, 5):
        source, converted = (_shape(str(tmp_path / name), {"n": count}, "body")
                             for name in ("main.py", "graph.py"))
        assert source.isValid() and converted.isValid()
        assert compare_solids(source, converted)[1] == []


@pytest.mark.geometry
def test_generated_outline_keeps_its_hole_between_drafts(tmp_path):
    script = """import math
import cadquery as cq
pts = [(10 * math.cos(2 * math.pi * i / n), 10 * math.sin(2 * math.pi * i / n))
       for i in range(n)]
result = cq.Workplane("XY").polyline(pts).close().circle(2).extrude(1)
"""
    sizes = [{**_COUNT[0], "min": 5, "default": 8, "max": 11}]
    doc = _draft(tmp_path, script, sizes)
    assert any(node["type"] == "profile_series" for node in doc["nodes"])
    assert _draft(tmp_path, script, sizes) == doc
    (tmp_path / "graph.py").write_text(transpile(doc), encoding="utf-8")
    for count in (5, 8, 11):
        source, converted = (_shape(str(tmp_path / name), {"n": count}, "body")
                             for name in ("main.py", "graph.py"))
        assert source.isValid() and converted.isValid()
        assert compare_solids(source, converted)[1] == []


_TEETH = """import cadquery as cq
pts = [(0, 0), (2, 0)]
for k in range(n):
    pts.append((3, k + 0.5))
    pts.append((2, k + 1))
pts.append((0, n))
result = cq.Workplane("XZ").polyline(pts).close().revolve(360, (0, 0, 0), (0, 1, 0))
"""


def _vertices(doc, n):
    from hyperobject_graph.expression import evaluate, parse_expression

    env = {"n": n}

    def read(value):
        return evaluate(parse_expression(value), env) if isinstance(value, dict) else value

    for entry in doc["derived"]:
        env[entry["id"]] = evaluate(parse_expression(entry["expr"]), env)
    profile = next(node["params"] for node in doc["nodes"] if node["type"] == "profile_series")
    points = []
    for index in range(int(read(profile["count"]))):
        env["i"] = index
        points.append((read(profile["x"]), read(profile["y"])))
    return points


def test_loop_keeps_the_points_of_each_tooth_together(tmp_path):
    doc = _draft(tmp_path, _TEETH, _COUNT)
    for n in (2, 3, 5):
        expected = [(0, 0), (2, 0)]
        for k in range(n):
            expected.extend([(3, k + 0.5), (2, k + 1)])
        assert _vertices(doc, n) == [*expected, (0, n)]


def test_loop_keeps_groups_of_three_points_together(tmp_path):
    script = """import cadquery as cq
pts = []
for k in range(n):
    pts += [(3*k, 1), (3*k + 1, 2), (3*k + 2, 1)]
pts += [(3*n, 0), (0, 0)]
result = cq.Workplane("XY").polyline(pts).close().extrude(1)
"""
    doc = _draft(tmp_path, script, _COUNT)
    for n in (2, 3, 5):
        expected = [(i, 2 if i % 3 == 1 else 1) for i in range(3 * n)]
        assert _vertices(doc, n) == [*expected, (3 * n, 0), (0, 0)]


def test_two_calls_to_the_same_loop_stay_in_sequence(tmp_path):
    script = """import cadquery as cq
def run(y):
    return [(i if y == 0 else n - 1 - i, y) for i in range(n)]
pts = run(0) + run(1)
result = cq.Workplane("XY").polyline(pts).close().extrude(1)
"""
    doc = _draft(tmp_path, script, _COUNT)
    assert _vertices(doc, 4) == [(i, 0) for i in range(4)] + [(3 - i, 1) for i in range(4)]


@pytest.mark.geometry
def test_tooth_profile_matches_the_revolved_source(tmp_path):
    graph = transpile(_draft(tmp_path, _TEETH, _COUNT))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for n in (2, 3, 5):
        source, converted = (_shape(str(tmp_path / name), {"n": n}, "body")
                             for name in ("main.py", "graph.py"))
        assert source.isValid() and converted.isValid()
        assert compare_solids(source, converted)[1] == []


def test_extending_a_list_still_tracks_reads_of_the_previous_pass():
    import ast

    from graph_convert.rewrite import _running

    def carried(script):
        return _running(ast.Name("k", ast.Store()), ast.parse(script).body)

    assert carried("pts += [(k, 1), (k, 2)]") == []
    assert carried("pts += [(k, 1)]\nx = len(pts)") == ["pts"]
    assert carried("pts += [(len(pts), 1)]") == ["pts"]
    assert carried("x += k") == ["x"]


def _moving_stack(name):
    return f"""import cadquery as cq
origin = cq.Workplane("XY").box(n, 1, 1)
def moved():
    body = origin
    for step in range(n):
        body = body.translate((step + 1, 0, 0))
    return body
{name} = moved()
"""


@pytest.mark.parametrize("name", ["result", "part", "last_stack"])
def test_a_pending_loop_result_precedes_an_earlier_body(tmp_path, name):
    doc = _draft(tmp_path, _moving_stack(name), _COUNT)
    assert any(node["type"] == "translate" for node in doc["nodes"])


@pytest.mark.geometry
def test_a_loop_carried_stack_reaches_the_last_position(tmp_path):
    graph = transpile(_draft(tmp_path, _moving_stack("result"), _COUNT))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for n in (2, 3, 5):
        source, converted = (_shape(str(tmp_path / name), {"n": n}, "body")
                             for name in ("main.py", "graph.py"))
        assert converted.Center().x == pytest.approx(n * (n + 1) / 2)
        assert compare_solids(source, converted)[1] == []


def _fluted(count):
    return f"""import cadquery as cq
import math
pts = []
for k in range({count}):
    for j in (0, 1, 2, 3, 4):
        a = 2 * math.pi * (5*k + j) / {5 * count}
        radius = n + 0.1 * j
        pts.append((radius * math.cos(a), radius * math.sin(a)))
result = cq.Workplane("XY").polyline(pts).close().extrude(1)
"""


def test_a_long_row_can_be_drawn_at_its_original_point_count(tmp_path):
    doc = _draft(tmp_path, _fluted(6), _COUNT)
    outline = next(node for node in doc["nodes"] if node["type"] == "profile_polyline")
    assert len(outline["params"]["points"]) == 30


@pytest.mark.geometry
def test_expanding_a_long_row_preserves_the_closed_outline(tmp_path):
    graph = transpile(_draft(tmp_path, _fluted(6), _COUNT))
    (tmp_path / "graph.py").write_text(graph, encoding="utf-8")
    for n in (2, 3, 5):
        source, converted = (_shape(str(tmp_path / name), {"n": n}, "body")
                             for name in ("main.py", "graph.py"))
        assert source.isValid() and converted.isValid()
        assert compare_solids(source, converted)[1] == []


def test_expanding_a_long_row_respects_the_polyline_limit(tmp_path):
    from graph_convert.cli import _prepared

    manifest = {"modes": [{"id": "row", "parts": ["body"], "cq_file": "main.py"}],
                "parameters": _COUNT}
    (tmp_path / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "main.py").write_text(_fluted(60), encoding="utf-8")
    _, why, doc, text = _prepared(tmp_path)
    assert doc is text is None
    assert "256" in why


def test_a_long_row_can_be_absent_on_another_branch(tmp_path):
    script = """import cadquery as cq
import math
if n <= 2:
    pts = [(0, 0), (2, 0), (2, 2), (0, 2)]
else:
    pts = []
    for k in range(n - 2):
        for j in (0, 1, 2, 3, 4):
            a = 2 * math.pi * (5*k + j) / (5 * (n - 2))
            radius = n + 0.1 * j
            pts.append((radius * math.cos(a), radius * math.sin(a)))
result = cq.Workplane("XY").polyline(pts).close().extrude(1)
"""
    doc = _draft(tmp_path, script, _COUNT)
    lengths = [len(node["params"]["points"]) for node in doc["nodes"]
               if node["type"] == "profile_polyline"]
    assert sorted(lengths) == [4, 5, 10, 15]
