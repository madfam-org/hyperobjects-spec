"""A copied marking list can share a return tuple with independent measurements."""

from __future__ import annotations

import shutil
from pathlib import Path
from types import CodeType

import pytest

import hyperobject_graph as core
from fc_spec.soft_pack import SOFT_PACK

pytest.importorskip("numpy")

from soft_convert import convert, prove  # noqa: E402
from soft_convert.rewrite import rewrite  # noqa: E402

STRAP = Path(__file__).parent / "fixtures" / "soft" / "belt-loop-strap"
PRODUCER = """
def _guides(span, count, tag):
    intervals = max(1, count)
    pitch = span / intervals
    drawn = []
    for i in range(intervals + 1):
        x = span * i / intervals
        drawn.append(fc.Internal(f"{tag} {i}", [fc.P(x, 0), fc.P(x, 4)]))
    for j in range(count):
        mid = pitch * (j + 0.5)
        drawn.append(fc.Internal(f"hole {j}", [fc.P(mid, 2)], kind="drill"))
    return drawn, intervals, pitch

"""
CONSUMER = """    raw, columns, pitch = _guides(length, holes, "guide")
    marks = list(raw)
    if lined:
        marks.append(fc.Internal("lining", [fc.P(4, 0), fc.P(4, width)]))
"""
SMALL = PRODUCER + "\ndef panel():\n" + CONSUMER + """
    piece = fc.Piece("panel", edges, internals=marks)
    return piece, columns, pitch
"""


def emitted(source, parameters=()):
    program = rewrite(source, "strap.py", parameters)
    helper = next(c for c in program.co_consts if isinstance(c, CodeType)
                  and c.co_name == "_guides")
    return "_ho_row" in helper.co_names


def test_multiple_callers_must_each_consume_the_complete_list():
    second = SMALL[len(PRODUCER):].replace("panel()", "second()")
    assert emitted(SMALL + second)
    assert not emitted(SMALL + second.replace("list(raw)", "list(raw[:1])"))


@pytest.mark.parametrize("read", ["", "    observed = len(marks)\n"])
def test_rows_keep_their_order_endpoints_and_companion_measurements(tmp_path, read):
    home = tmp_path / "strap"
    shutil.copytree(STRAP, home)
    script = home / "main.py"
    source = script.read_text(encoding="utf-8").replace("def build():", PRODUCER + "def build():")
    start, end = source.index("    marks = ["), source.index("    marks.append")
    source = source[:start] + CONSUMER + read + source[end:]
    source = source.replace('{"holes": holes',
                            '{"columns": columns, "pitch": pitch, "holes": holes')
    script.write_text(source, encoding="utf-8")
    doc = convert(home)
    rows = [n for n in doc["nodes"] if n["type"] == "internal_row"]
    assert len(rows) == (0 if read else 2)
    assert core.validate(doc, SOFT_PACK) == []
    entries = next(n["params"]["entries"] for n in doc["nodes"] if n["type"] == "notes")
    assert {"columns", "pitch"} <= {key for key, _ in entries[1:]}
    pytest.importorskip("fc", reason="the proof needs the optional drafting kernel")
    assert prove(home, doc, 24, seed=193).equal


@pytest.mark.parametrize("source", [
    SMALL + "alias = _guides\n",
    SMALL + "def other():\n    return _guides(length, holes, 'tag')[0]\n",
    SMALL + "def shadow(_guides):\n    pass\n",
    SMALL + "def read(piece):\n    return piece.internals\n",
    SMALL + "def read(piece):\n    return getattr(piece, 'internals')\n",
    SMALL.replace("list(raw)", "list(raw[:1])"),
    SMALL.replace("list(raw)", "raw"),
    SMALL.replace("list(raw)", "list(raw)\n    alias = raw"),
    SMALL.replace("list(raw)", "list(raw)\n    alias = marks"),
    SMALL.replace("list(raw)", "list(raw)\n    captured = lambda: len(marks)"),
    SMALL.replace("if lined:", "def delayed():"),
    SMALL.replace("list(raw)", "list(raw)\n    marks.reverse()"),
    SMALL.replace("list(raw)", "list(raw)\n    marks.append(raw)"),
    SMALL.replace("list(raw)", "list(raw)\n    marks.append(other())"),
    SMALL.replace("list(raw)", "list(raw)\n    save = marks.append"),
    SMALL.replace("list(raw)", "list(raw)\n    raw = []"),
    SMALL.replace("if lined:", "if len(marks):"),
    SMALL.replace("if lined:", "if len(raw):"),
    SMALL.replace("return piece", "size = len(marks)\n    return piece"),
    SMALL.replace("return drawn", "observed = len(drawn)\n    return drawn"),
    SMALL.replace("return drawn, intervals, pitch", "return drawn, intervals, drawn"),
    SMALL.replace("columns, pitch =", "columns, raw ="),
    SMALL.replace("columns, pitch =", "*rest ="),
    SMALL.replace("    raw, columns", "    global raw\n    raw, columns"),
    SMALL.replace("    raw, columns", "    global marks\n    raw, columns"),
    SMALL.replace("def _guides", "@wrapper\ndef _guides"),
    SMALL.replace("def panel():", "def panel(list):"),
    SMALL.replace("def panel():", "def panel(fc):"),
    SMALL.replace("piece = fc.Piece", "other = fc.Piece('copy', edges, internals=marks)\n"
                                      "    piece = fc.Piece"),
    "list = other\n" + SMALL,
    "range = other\n" + SMALL,
    "import other as fc\n" + SMALL,
    "from other import fc\n" + SMALL,
    "_ho_row = other\n" + SMALL,
])
def test_other_observers_and_uncertain_ownership_keep_the_original_loops(source):
    assert not emitted(source)


@pytest.mark.parametrize("setting", ["list", "range", "_guides", "_ho_row", "fc"])
def test_injected_names_can_also_shadow_the_call(setting):
    assert not emitted(SMALL, [setting])
