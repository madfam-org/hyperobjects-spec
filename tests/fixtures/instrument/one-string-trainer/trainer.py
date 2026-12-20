"""One-string trainer: the script half of the playable-part fixture (see project.json)."""

import cadquery as cq


def PARAM(getter, default):
    """Return an injected global if present, else the default."""
    try:
        v = getter()
        return default if v is None else v
    except Exception:
        return default


scale_length = float(PARAM(lambda: scale_length, 120.0))
fret_count = float(PARAM(lambda: fret_count, 4))
board_t = float(PARAM(lambda: board_t, 6.0))
key_dip = float(PARAM(lambda: key_dip, 4.0))
target_part = str(PARAM(lambda: target_part, "base"))

RATIOS = (0.05612569, 0.10910128, 0.15910358, 0.20629947, 0.25084646)


def block(w, d, h, x, y, z):
    """A box w x d x h centred on (x, y) with its base at z."""
    return cq.Workplane("XY").box(w, d, h).translate((x, y, z + h / 2))


if target_part == "board":
    result = block(scale_length, 20, board_t, scale_length / 2 - 5, 0, 0)
    for n, ratio in enumerate(RATIOS, start=1):
        x = scale_length * ratio if n <= fret_count else -100.0
        result = result.cut(block(0.6, 30, 3, x, 0, board_t - 1.5))
elif target_part == "key":
    result = block(20, 30, 6 - key_dip / 10, 0, 45, key_dip / 10)
elif target_part == "pad":
    result = cq.Workplane("XY").circle(12).extrude(4).translate((60, 45, 0))
else:
    result = block(scale_length, 80, 5, scale_length / 2 - 5, 25, -5)
