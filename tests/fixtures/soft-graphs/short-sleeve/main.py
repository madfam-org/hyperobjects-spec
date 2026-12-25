"""A body front and a sleeve bent to its armhole: a garment made up for the tests."""

import math

import fc


def PARAM(getter, default):
    try:
        v = getter()
        return default if v is None else v
    except Exception:
        return default


target_piece = str(PARAM(lambda: target_piece, "set"))
chest = float(PARAM(lambda: chest, 960.0))
length = float(PARAM(lambda: length, 620.0))
sleeve = float(PARAM(lambda: sleeve, 210.0))
buttons = int(PARAM(lambda: buttons, 5))
pocket = bool(PARAM(lambda: pocket, True))
hem = str(PARAM(lambda: hem, "turned"))

W = max(150.0, chest / 4.0)
DEPTH = min(W * 0.75, length - 150.0)
HEM = 30.0 if hem == "turned" else 10.0


def armhole():
    return fc.Edge("armhole", [fc.Bezier(fc.P(W, length - DEPTH), fc.P(W - 40, length - DEPTH),
                                        fc.P(W - 40, length - 60), fc.P(W - 30, length))])


def front():
    internals = []
    if pocket:
        x, y = W * 0.4, length * 0.6
        internals.append(fc.Internal("pocket", [fc.P(x, y), fc.P(x + 90, y), fc.P(x + 90, y - 100),
                                                fc.P(x, y - 100), fc.P(x, y)]))
    for k in range(buttons):
        internals.append(fc.Internal(
            f"button {k + 1}", [fc.P(12, 40 + k * (length - 80) / buttons)], kind="drill"))
    return fc.Piece("front", [
        fc.Edge("hem", [fc.Line(fc.P(0, 0), fc.P(W, 0))]),
        fc.Edge("side", [fc.Line(fc.P(W, 0), fc.P(W, length - DEPTH))]),
        armhole(),
        fc.Edge("top", [fc.Line(fc.P(W - 30, length), fc.P(0, length))]),
        fc.Edge("centre", [fc.Line(fc.P(0, length), fc.P(0, 0))]),
    ], label="Front", seam_allowance=12.0, allowances={"hem": HEM, "centre": 0.0},
        notches=[fc.Notch("armhole", 0.5, "sleeve")],
        grainline=fc.Grainline(fc.P(W / 2, 60), fc.P(W / 2, length - 60)), internals=internals,
        cut=fc.CutSpec(quantity=1, on_fold=True, fold_edge="centre"))


def cap(half):
    rise = DEPTH * 0.7
    return fc.Edge("cap", [fc.Bezier(fc.P(half, sleeve), fc.P(half * 0.6, sleeve),
                                    fc.P(half * 0.5, sleeve + rise), fc.P(0, sleeve + rise))])


target = armhole().length()
low, high = 20.0, 600.0
for _ in range(60):
    middle = (low + high) / 2
    if cap(middle).length() < target:
        low = middle
    else:
        high = middle
HALF = (low + high) / 2

pattern = fc.PatternSet("short-sleeve")
if target_piece in ("front", "set"):
    pattern.add(front())
if target_piece in ("sleeve", "set"):
    pattern.add(fc.Piece("sleeve", [
        fc.Edge("hem", [fc.Line(fc.P(0, 0), fc.P(HALF * 0.9, 0))]),
        fc.Edge("underarm", [fc.Line(fc.P(HALF * 0.9, 0), fc.P(HALF, sleeve))]),
        cap(HALF),
        fc.Edge("fold", [fc.Line(fc.P(0, sleeve + DEPTH * 0.7), fc.P(0, 0))]),
    ], label="Sleeve", seam_allowance=12.0,
        cut=fc.CutSpec(quantity=2, on_fold=True, fold_edge="fold")))
if target_piece == "set":
    pattern.declare_seam(("sleeve", "cap"), ("front", "armhole"), tol=2.0)
pattern.bom.append({"item": "button", "qty": buttons, "unit": "pcs"})
pattern.metadata["solved"] = {"half_sleeve_mm": round(HALF, 1), "pocket": pocket,
                              "hem": hem, "slope": round(math.degrees(math.atan2(1, W)), 2)}
result = pattern
