"""The graph pack gives a shaped pose to every sheet or none."""

from types import SimpleNamespace

import pytest

pytest.importorskip("numpy")

from graph_convert import sheet
from graph_convert.sheet import convert


def _shape(*args):
    raise AssertionError("detecting a pose must not call the shape")


def _traces(tmp_path, monkeypatch, poses, calls, strict):
    def run(_code, _path, values, _manifest, _mode):
        index = values["index"]
        calls.append(index)
        initial, targets, error = poses[index]
        sheets = [SimpleNamespace(id=name) for name in ("panel", "tab")]
        model = SimpleNamespace(sheets=sheets, initial=initial, targets=targets)
        return SimpleNamespace(model=model, error=error)

    kernel = SimpleNamespace(Sheet=type("Sheet", (), {}))
    monkeypatch.setattr(sheet, "record", SimpleNamespace(pliego=kernel), raising=False)
    monkeypatch.setattr(convert, "drafting", lambda *_: enumerate(
        {"index": i} for i in range(len(poses))))
    return convert.traces_of(SimpleNamespace(run=run), tmp_path, {"parameters": []},
                             {"id": "fold", "sheets": ["panel", "tab"]}, 4, 60.0,
                             source=b"pass\n", strict=strict)


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("pose", [
    {"panel": _shape, "tab": {"angles": {1: 90}}},
    {"panel": "flat", "tab": _shape},
    {"tab": _shape, "absent": _shape},
])
@pytest.mark.parametrize("initial", [True, False])
def test_stop_before_fitting_a_mixed_shape_pose(tmp_path, monkeypatch, strict, pose, initial):
    cases = [(pose, {}, "refused"), ("flat", {}, None),
             (pose, {}, None) if initial else (None, {"open": "flat", "close": pose}, None),
             (None, {}, None)]
    calls = []
    with pytest.raises(convert.UnsupportedModel, match="every sheet or none"):
        _traces(tmp_path, monkeypatch, cases, calls, strict)
    assert calls == [0, 1, 2]


def test_other_pose_forms_and_source_refusals_do_not_trigger_the_mixed_check(tmp_path, monkeypatch):
    cases = [
        ({"panel": _shape}, {}, "refused"),
        (None, {"open": "flat"}, None),
        ({"angles": {}, "root": (1.0, 1.0)}, {}, None),
        ({"panel": {"angles": {}}, "absent": _shape}, {}, None),
        (_shape, {"closed": {"panel": _shape, "tab": _shape}}, None),
    ]
    calls = []
    good, refused = _traces(tmp_path, monkeypatch, cases, calls, strict=True)
    assert len(good) == 4 and len(refused) == 1
    assert calls == list(range(len(cases)))
