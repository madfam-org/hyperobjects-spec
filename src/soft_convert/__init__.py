"""Read a soft cartridge's script and write the graph that draws the same pattern.

``convert`` runs the script against a stand-in kernel that records what is drawn and how
every number came about, and writes that down as nodes of the soft pack. It is a drafting
aid and may be wrong: ``prove`` runs script and graph on the real kernel, over every end
of every setting, and is the only judge.
"""

from .convert import convert
from .prove import prove

__all__ = ["convert", "prove"]
