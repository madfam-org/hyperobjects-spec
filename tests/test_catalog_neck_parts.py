"""The bought parts of a fretted neck, by placement: each lands where its instrument says.

The instrument's side is stated here as an external design (numbers only), so the catalogue is
tested without a commons checkout.
"""

from __future__ import annotations

import math

import pytest

import hyperobjects_standard_parts as catalogue
from y4d_spec.assembly.resolvers import CompositeResolver
from y4d_spec.assembly.transforms import apply_point, apply_vector
from y4d_spec.assembly.validate import validate_assembly

PARTS = catalogue.__path__[0] + "/parts"


def seated(key: str, interface: str, size_key: str, frame: dict, symmetry: int, **parameters):
    """The placement of ``key`` mated to a female interface with this frame."""
    kinds = {"fret-slot-0.6mm": "rail", "string-line": "custom", "tuner-hole-10mm": "socket"}
    doc = {
        "format": "hyperobjects.assembly", "format_version": "1.0.0", "slug": "neck-part",
        "kind": "product", "name": {"en": "Neck part", "es": "Parte de mástil"},
        "license": "CERN-OHL-W-2.0", "root": "neck",
        "components": [
            {"id": "neck", "source": {
                "type": "external", "name": "neck", "license": "CC0-1.0",
                "url": "https://example.org/neck",
                "interfaces": [{"id": "here", "geometry_type": kinds[size_key],
                                "polarity": "female", "size_key": size_key,
                                "symmetry": symmetry, "frame": frame}]}},
            {"id": "part", "source": {"type": "standard", "key": key, "parameters": parameters}},
        ],
        "mates": [{"id": "m", "a": {"component": "neck", "interface": "here"},
                   "b": {"component": "part", "interface": interface}, "rotation_index": 0}],
    }
    report = validate_assembly(doc, CompositeResolver.for_directories(None, PARTS))
    assert report.ok, report.errors
    return report.placements["part"]


def solids(key: str, **parameters) -> list[dict]:
    part = catalogue.load_part(key)
    values = catalogue.resolve_parameters(part, parameters)
    return catalogue.envelope_solids(part["envelope"], values, key)


def test_a_fret_lies_across_the_board_with_its_crown_up():
    frame = {"origin": [36.5, 0, 6], "normal": [0, 0, 1], "x_axis": [0, 1, 0]}
    place = seated("fret-wire", "seat", "fret-slot-0.6mm", frame, 2, length_mm=54)
    crown, tang = solids("fret-wire", length_mm=54)
    assert apply_point(place, crown["max"])[2] == pytest.approx(6 + 1.09)
    assert apply_point(place, tang["min"])[2] == pytest.approx(6 - 1.27)
    ends = sorted(apply_point(place, (x, 0, 0))[1] for x in (-27, 27))
    assert ends == pytest.approx([-27, 27])
    slot = catalogue.load_part("fret-wire")["dimensions"]["slot_width"]["value"]
    assert tang["max"][1] - tang["min"][1] < slot


def test_a_string_runs_from_its_nut_end_to_its_saddle():
    nut, saddle = (0.0, 21.5, 7.7), (650.0, 29.0, 13.5)
    run = [b - a for a, b in zip(nut, saddle, strict=True)]
    frame = {"origin": list(nut), "normal": [-run[2], 0, run[0]], "x_axis": run}
    length = math.dist(nut, saddle)
    place = seated("instrument-string", "nut_end", "string-line", frame, 1, length_mm=length)
    assert apply_point(place, (length, 0, 0)) == pytest.approx(saddle, abs=1e-6)
    assert apply_vector(place, (0, 0, 1))[2] > 0.99  # its top looks at the player
    (body,) = solids("instrument-string", length_mm=length, diameter_mm=1.092)
    assert (body["radius"], body["length"]) == pytest.approx((0.546, length))


@pytest.mark.parametrize(("x_axis", "outward"), [([-1, 0, 0], 1), ([1, 0, 0], -1)])
def test_a_tuner_stands_up_through_the_headstock(x_axis, outward):
    """Framed on the back of a 14 mm headstock. The button is on the machine's -y side, and the
    two rows of a headstock turn it opposite ways, each past its own edge."""
    frame = {"origin": [0, 0, -14], "normal": [0, 0, -1], "x_axis": x_axis}
    place = seated("tuning-machine", "mount", "tuner-hole-10mm", frame, 1)
    box, _boss, shank, post = solids("tuning-machine")
    assert apply_point(place, (0, 0, post["length"]))[2] == pytest.approx(24.5 - 14)
    assert apply_point(place, box["min"])[2] == pytest.approx(-14 - 9.0)
    assert apply_vector(place, (0, -1, 0))[1] == pytest.approx(outward)
    assert shank["length"] <= 14  # the shank does not stand proud of the front


def test_every_figure_of_the_three_is_cited():
    for key in ("fret-wire", "instrument-string", "tuning-machine"):
        part = catalogue.load_part(key)
        assert part["category"] == "musical-instrument"
        for solid in part["envelope"]["solids"]:
            assert solid["from"] and set(solid["from"]) <= set(part["dimensions"]), key
