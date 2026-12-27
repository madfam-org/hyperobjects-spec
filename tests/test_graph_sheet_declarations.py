"""Verify the early sheet declaration check using a stand-in recorder."""

from types import SimpleNamespace

import pytest

pytest.importorskip("numpy")

from graph_convert import sheet
from graph_convert.sheet import convert


def _traces(tmp_path, monkeypatch, models, declared, calls, strict=True):
    class Sheet:
        def __init__(self, name):
            self.id = name

    def assembly(sheets):
        return SimpleNamespace(sheets=sheets)

    def run(_code, _path, values, _manifest, _mode):
        index = values["index"]
        calls.append(index)
        ids = models[index]
        if ids is None:
            return SimpleNamespace(error="refused", model=None)
        model = Sheet(ids) if isinstance(ids, str) else assembly([Sheet(name) for name in ids])
        return SimpleNamespace(error=None, model=model)

    kernel = SimpleNamespace(Sheet=Sheet, Assembly=assembly)
    monkeypatch.setattr(sheet, "record", SimpleNamespace(pliego=kernel), raising=False)
    monkeypatch.setattr(convert, "drafting", lambda *_: enumerate(
        {"index": i} for i in range(len(models))))
    mode = {"id": "flat", "sheets": declared}
    return convert.traces_of(SimpleNamespace(run=run), tmp_path, {"parameters": []},
                             mode, 4, 60.0, source=b"pass\n", strict=strict)


@pytest.mark.parametrize("wrong", [[], ["cover"], ["cover", "inside", "extra"],
                                   ["cover", "other"], ["cover", "cover"]])
def test_strict_stops_at_the_first_successful_trace_with_wrong_ids(tmp_path, monkeypatch, wrong):
    declared = ["cover", "inside"]
    models = [None, ["inside", "cover"], wrong, declared]
    calls = []
    with pytest.raises(convert.UnsupportedModel, match="sheet IDs"):
        _traces(tmp_path, monkeypatch, models, declared, calls)
    assert calls == [0, 1, 2]
    calls.clear()
    good, refused = _traces(tmp_path, monkeypatch, models, declared, calls, strict=False)
    assert calls == [0, 1, 2, 3] and len(good) == 3 and len(refused) == 1


def test_strict_accepts_a_single_sheet_and_ignores_refused_settings(tmp_path, monkeypatch):
    calls = []
    good, refused = _traces(tmp_path, monkeypatch, [None, "panel", ["panel"]], ["panel"], calls)
    assert len(good) == 2 and len(refused) == 1
    assert calls == [0, 1, 2]
