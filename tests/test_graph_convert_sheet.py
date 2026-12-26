"""Check sheet formulas without importing the Pliego geometry kernel."""

import math

import pytest

pytest.importorskip("numpy")

from graph_convert.sheet import emit, fit, tagged, terms
from graph_convert.sheet.terms import add, fn, multiply, num, scale, var


def test_fit_mixed_products_and_check_other_dimensions():
    samples = [fit.Sample({"width": w, "height": h}, w * h + 5)
               for w in range(1, 9) for h in range(2, 10)]
    assert fit.law(samples, fit.Hints(), deep=False) is None
    area = fit.law(samples, fit.Hints())
    assert fit.holds(area, samples)
    assert fit.gives(area, {"width": 12, "height": 3}) == 41


def test_fast_fit_checks_every_sample():
    samples = [fit.Sample({"width": w}, w * 2 + 3) for w in range(60)]
    assert fit.holds(fit.law(samples, fit.Hints()), samples)
    samples[-1].value += 1
    assert fit.law(samples, fit.Hints()) is None


def test_checkerboard_condition_extends_to_larger_tiles():
    samples = [fit.Sample({"i": i, "j": j}, (i + j) % 2) for i in range(7) for j in range(7)]
    condition = fit.truth(samples, fit.Hints())
    assert fit.holds(condition, samples)
    assert fit.gives(condition, {"i": 7, "j": 8})
    assert not fit.gives(condition, {"i": 7, "j": 9})


@pytest.mark.parametrize("low,high,divisor", [(-6, 6, 3), (0, 6, 3), (0, 6, -3), (-6, 6, -3)])
def test_remainder_preserves_python_sign(monkeypatch, low, high, divisor):
    monkeypatch.setitem(tagged.BOUNDS.of, "offset", (low, high))
    value = tagged.keep(low, terms.var("offset")) % divisor
    for offset in range(low, high + 1):
        assert fit.gives(value.term, {"offset": offset}) == offset % divisor


def test_curved_outline_reuses_angle_workings_across_points():
    """A long decimal can save more space than a larger expression full of short names."""
    p = var("p")
    turn = add(scale(p, 2 * math.pi / 3), num(math.pi / 2))
    radius = add(scale(var("fillet"), 1.1547005383792517), scale(var("width"), 0.5773502691896258))
    centre = multiply(radius, fn("cos", turn))
    start, end = fn("atan2", p, var("width")), fn("atan2", p, var("fillet"))

    def arc(index, offset):
        delta = add(add(end, start, -1), num(offset))
        angle = add(multiply(scale(delta, index), var("segments"), -1), start)
        return multiply(var("fillet"), fn("cos", angle))

    points = [(add(add(centre, arc(i, -2 * math.pi)), arc(i, 0)), num(2))
              for i in range(1, 43)]
    result = emit.Emit(None).tabled({"points": points}, ())
    assert 0 < len(result["work"]) <= 32
    for blade in range(3):
        env = {"p": blade, "fillet": 6.5, "width": 21, "segments": len(points)}
        for index, term in enumerate(result["work"], 1):
            env[f"w{index}"] = fit.gives(term, env)
        for (original, _), (written, _) in zip(points, result["points"], strict=True):
            assert fit.gives(written, env) == pytest.approx(fit.gives(original, env))


def test_strict_rejects_an_empty_or_duplicate_mode_before_loading_pliego(tmp_path, capsys):
    import json
    from pathlib import Path

    from graph_convert.sheet import convert

    source = Path(__file__).parent / "fixtures/sheet/valley-fold"
    folder = tmp_path / source.name
    folder.mkdir()
    (folder / "main.py").write_bytes((source / "main.py").read_bytes())
    data = json.loads((source / "project.json").read_bytes())
    mode, = data["modes"]
    for modes in ([], [mode, mode]):
        data["modes"] = modes
        (folder / "project.json").write_text(json.dumps(data))
        result = convert.main([str(folder), "--pliego", str(tmp_path / "unused"),
                               "--out", str(tmp_path / "out"), "--strict"])
        assert result == 1
        assert "error" in json.loads(capsys.readouterr().out)
        assert not list((tmp_path / "out").glob("*.json"))


def test_strict_does_not_write_a_failed_candidate(tmp_path, monkeypatch, capsys):
    import json
    from pathlib import Path
    from types import SimpleNamespace

    from graph_convert.sheet import convert

    source = Path(__file__).parent / "fixtures/sheet/valley-fold"
    out = tmp_path / "out"
    monkeypatch.setattr(convert, "platform", lambda _: SimpleNamespace(runner=None))
    monkeypatch.setattr(convert, "draft", lambda *args, **kwargs: ({"nodes": []}, ["missing art"]))
    result = convert.main([str(source), "--pliego", str(tmp_path), "--out", str(out), "--strict"])
    assert result == 1
    assert json.loads(capsys.readouterr().out)["gaps"] == ["missing art"]
    assert not list(out.glob("*.json"))
