"""Write a cartridge's native node graph from its own CadQuery script.

``graph-convert`` runs the script against a stand-in for CadQuery that builds nothing and
records everything: a setting is a symbol, so the script's arithmetic becomes the graph's
formulas, and each modelling call becomes a node. Where the script branches on a setting,
every reachable branch is run and the results are joined by ``select`` nodes.

The converter is allowed to be wrong; it is never the judge. A graph it writes counts for
nothing until ``graph-sweep`` finds it equal to the script at every setting tried. What it
cannot express it refuses by name (:class:`Unsupported`), so the refusals are the list of
nodes still missing.
"""

from .symbolic import Unsupported

__all__ = ["Unsupported"]
