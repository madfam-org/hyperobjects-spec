"""A strap with a curved tab, for the converter's tests. Not a commons cartridge.

It does once each what the garments do often: clamp, choose, count, halve an interval until
one curve is as long as another, refuse a setting, and write a measured length into words.
"""

import math

import fc


def PARAM(getter, default):
    try:
        v = getter()
        return default if v is None else v
    except Exception:
        return default


width = float(PARAM(lambda: width, 60.0))
length = float(PARAM(lambda: length, 300.0))
holes = int(PARAM(lambda: holes, 3))
lined = bool(PARAM(lambda: lined, True))
tip = str(PARAM(lambda: tip, "round"))

width = max(30.0, min(width, 120.0))
if length < 2.0 * width:
    raise ValueError("a strap is at least twice as long as it is wide")

if lined:
    allowance = 10.0
    layers = 2
else:
    allowance = 6.0
    layers = 1


def tip_edge(bow):
    return fc.Edge("tip", [fc.curve_through(fc.P(length, 0.0), fc.P(length, width),
                                            bulge=bow, side=-1.0)])


def bow_for(target):
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2.0
        if tip_edge(mid).length(0.05) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def build():
    if tip == "round":
        end = tip_edge(bow_for(width * 1.2))
    else:
        end = fc.Edge("tip", [
            fc.Line(fc.P(length, 0.0), fc.P(length + width / 3.0, width / 2.0)),
            fc.Line(fc.P(length + width / 3.0, width / 2.0), fc.P(length, width)),
        ])
    marks = [fc.Internal(f"hole {i + 1}", [fc.P(length - 20.0 - 25.0 * i, width / 2.0)],
                         kind="drill") for i in range(holes)]
    marks.append(fc.Internal("wave", [
        fc.P(10.0 + 5.0 * i, width / 2.0 + 3.0 * (math.sin(i * width / 40.0) + 0.5))
        for i in range(5)]))
    strap = fc.Piece(
        "strap",
        [fc.Edge("bottom", [fc.Line(fc.P(0.0, 0.0), fc.P(length, 0.0))]), end,
         fc.Edge("top", [fc.Line(fc.P(length, width), fc.P(0.0, width))]),
         fc.Edge("end", [fc.Line(fc.P(0.0, width), fc.P(0.0, 0.0))])],
        seam_allowance=allowance, allowances={"end": 15.0},
        notches=[fc.Notch("top", 0.5, "centre")],
        grainline=fc.Grainline(fc.P(20.0, width / 2.0), fc.P(length - 20.0, width / 2.0)),
        internals=marks, cut=fc.CutSpec(quantity=layers), label="Strap",
    )
    pattern = fc.PatternSet("belt-loop-strap")
    pattern.add(strap)
    pattern.declare_seam(("strap", "top"), ("strap", "bottom"), tol=1.0)
    around = strap.edge("tip").length()
    pattern.bom = [{"item": "webbing", "qty": round(strap.area() * layers / 1000.0, 1),
                    "note": f"{layers} layers, tip {around:.1f} mm"}]
    pattern.metadata = {"holes": holes, "tip_mm": round(around, 1), "lined": lined}
    return pattern


result = build()
