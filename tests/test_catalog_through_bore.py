"""Through-bores must clear actual journals without exempting an entire pair."""
from __future__ import annotations

import math

import pytest

from hyperobjects_standard_parts import envelope_solids, load_part
from hyperobjects_standard_parts.check import _envelope_problems


def test_existing_solids_keep_their_evaluated_shape():
    cylinder = {"base": (0, 0, 0), "axis": "y", "shape": "cylinder", "radius": 6, "length": 8}
    assert envelope_solids({"solids": [cylinder]}) == [cylinder]


def test_bore_parameter_is_part_of_the_declared_geometry():
    part = load_part("bearing-608")
    envelope = part["envelope"]
    assert "bore" in envelope["solids"][0]["from"]
    assert _envelope_problems(part) == []
    envelope["solids"][0]["bore_radius"] = "diameter/2"
    assert any("diameter" in message for message in _envelope_problems(part))
    assert envelope_solids(envelope, {"diameter": 8})[0]["bore_radius"] == 4


@pytest.mark.parametrize("bad", [-1, 0, 11, 12])
def test_bore_lies_strictly_inside_the_cylinder(bad):
    envelope = load_part("bearing-608")["envelope"]
    envelope["solids"][0]["bore_radius"] = bad
    with pytest.raises(ValueError, match="bore_radius"):
        envelope_solids(envelope)


@pytest.mark.geometry
@pytest.mark.parametrize("axis", ["x", "y", "z"])
def test_shaft_clearance_keeps_interference_detection(axis):
    from y4d_spec.assembly.collision import _envelope_shape

    ring, = envelope_solids(load_part("bearing-608")["envelope"])
    ring.update(axis=axis, base=(9, -3, 1))
    body = _envelope_shape([ring])
    assert body.Volume() == pytest.approx(math.pi * (11**2 - 4**2) * 7)

    def overlap(radius, offset=0):
        base = list(ring["base"])
        base[("xyz".index(axis) + 1) % 3] += offset
        shaft = _envelope_shape([{
            "shape": "cylinder", "base": base, "axis": axis, "radius": radius, "length": 7
        }])
        return body.intersect(shaft).Volume()

    assert overlap(3.996) == pytest.approx(0)
    assert overlap(4.2) == pytest.approx(math.pi * (4.2**2 - 4**2) * 7)
    assert overlap(3.996, 0.5) > 1
