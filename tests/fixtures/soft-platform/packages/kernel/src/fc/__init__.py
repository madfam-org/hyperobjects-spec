"""A drafting kernel just big enough for the tests of the garment graphs.

It has the names a garment script uses and plain arithmetic behind them. It is not Fashion
Cabinet's kernel and nothing outside the tests may judge a garment with it: a real sweep takes
``--platform``, a checkout of Fashion Cabinet.
"""

from .geometry import EPS, Bezier, Line, P, Vec2, curve_through
from .pattern import PatternSet
from .piece import CutSpec, Edge, Grainline, Internal, Notch, Piece

__all__ = ["EPS", "Bezier", "CutSpec", "Edge", "Grainline", "Internal", "Line", "Notch", "P",
           "PatternSet", "Piece", "Vec2", "curve_through"]
