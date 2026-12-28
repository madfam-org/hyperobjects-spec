"""Which hyperobjects have a native node graph, across every commons.

A **native** graph is one whose own nodes produce the geometry or sound. The kernel's node pack
turns the document into a program, and no cartridge script takes part. A **wrapper** is a
graph with one ``script`` node that calls the cartridge's source; it is configurable, but
there is nothing inside to read or rewire, so it is counted apart (RFC 0067, G-1).

``graph-census <commons> [<commons> ...]`` classifies every hyperobject; ``--gate``
compares one commons with its committed list of cartridges still waiting for a graph.
"""

from .census import (
    STATUSES,
    CartridgeRow,
    ModeRow,
    census,
    classify_cartridge,
    summarise,
)
from .gate import gate_problems, waiting_list

__all__ = [
    "STATUSES",
    "CartridgeRow",
    "ModeRow",
    "census",
    "classify_cartridge",
    "gate_problems",
    "summarise",
    "waiting_list",
]
