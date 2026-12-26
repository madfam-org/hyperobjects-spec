"""Marks placed along a measured edge, on the public strap fixture."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import hyperobject_graph as core
from fc_spec.soft_pack import SOFT_PACK

pytest.importorskip("numpy")

from soft_convert import convert, prove  # noqa: E402

STRAP = Path(__file__).parent / "fixtures" / "soft" / "belt-loop-strap"

PLACEMENT = """
    count = int(round(strap.edge("bottom").length() / 50)) + holes
    drills = []
    for j in range(count):
        fraction = (j + 0.25) / count
        point, tangent = strap.edge("bottom").point_at_fraction(fraction)
        drills.append(fc.Internal(f"mark {j}", [fc.P(point.x, point.y + 4)], kind="drill"))
    drills.append(fc.Internal("centre", [fc.P(length / 2, width / 2)]))
    strap.internals = drills
    return strap


def build():
    strap = panel()
"""


def measured(tmp_path, placement=PLACEMENT):
    directory = tmp_path / "strap"
    shutil.copytree(STRAP, directory)
    path = directory / "main.py"
    source = path.read_text().replace("def build():", "def panel():")
    head = source[:source.index("    marks = [")]
    piece = source[source.index("    strap = fc.Piece("):source.index("    pattern =")]
    path.write_text(head + piece.replace("internals=marks, ", "") + placement +
                    source[source.index("    pattern ="):])
    return directory


def test_a_measured_count_and_position_travel_with_the_index(tmp_path):
    directory = measured(tmp_path)
    doc = convert(directory)
    assert not core.validate(doc, SOFT_PACK)
    nodes = {n["id"]: n for n in doc["nodes"]}
    row, = (node for node in nodes.values() if node["type"] == "internal_row")
    assert nodes[row["inputs"]["unknown"]]["type"] == "unknown"
    assert any(nodes[n]["type"] == "measure_point" for n in row["inputs"].values())
    pytest.importorskip("fc", reason="the proof needs the optional drafting kernel")
    assert prove(directory, doc, 24, seed=494).equal


@pytest.mark.parametrize(("before", "after"), [
    ("drills = []", "drills = []\n    alias = drills"),
    ("drills = []", "drills = []\n    def read():\n        return len(drills)"),
    ("strap = panel()", "strap = panel()\n    seen = len(strap.internals)"),
    ("strap = panel()",
     "strap = panel()\n    def read():\n        return getattr(strap, 'internals')"),
    ("strap = panel()", "strap = panel()\n    strap.internals += []"),
    ("strap.internals = drills", "seen = j\n    strap.internals = drills"),
    ("strap.internals = drills", "seen = point.x\n    strap.internals = drills"),
    ("strap.internals = drills", "strap.internals = drills[:2]"),
    ("strap.internals = drills", "strap.internals = drills\n    strap.label = 'Tab'"),
    ("strap = panel()", "strap = panel()\n    def shadow(range):\n        return range"),
])
def test_a_row_must_have_no_other_observer(tmp_path, before, after):
    assert before in PLACEMENT
    doc = convert(measured(tmp_path, PLACEMENT.replace(before, after)))
    assert all(node["type"] != "internal_row" for node in doc["nodes"])
