"""The soft node pack: Fashion Cabinet's graph engine behind the core's node-pack interface.

The counterpart of ``y4d_spec.solid_pack`` for garments, and as thin: the catalogue is the
engine's own, published as JSON beside it, and ``transpile`` is the engine's.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from hyperobject_graph import ScriptContract, catalogue_from_json

from .graph import graph_engine

_CATALOG = Path(graph_engine.__file__).with_name("graph-node-catalog.json")

RESERVED = graph_engine.RESERVED

SCRIPT_CONTRACT = ScriptContract(
    languages={"fc": (".py",)},
    outputs=("piece",),
    part_parameter="target_piece",
    reserved=frozenset({"fc", "math"}),
)


@cache
def _catalogue():
    return catalogue_from_json(json.loads(_CATALOG.read_text(encoding="utf-8")))


class SoftPack:
    """``hyperobject_graph.NodePack`` for the soft commons."""

    kernel = "soft"
    name = "fashion-cabinet-soft"
    socket_types = graph_engine.SOCKET_TYPES
    output_types = frozenset({"piece"})
    fan_out: dict[str, int] = {}
    reserved_identifiers = RESERVED
    script = SCRIPT_CONTRACT
    embedded_scripts = False

    @property
    def version(self) -> str:
        """The vocabulary's identity: the sha256 of the vendored engine, as locked."""
        lock = json.loads(_CATALOG.with_name("graph.lock.json").read_text(encoding="utf-8"))
        return "engine-" + lock["hashes"]["graph_engine.py"][:12]

    def catalogue(self):
        return _catalogue()[0]

    def param_kinds(self):
        return _catalogue()[1]

    def transpile(self, pack_doc: dict, bindings: dict, source_name: str) -> str:
        return graph_engine.transpile(pack_doc, bindings, source_name=source_name)


SOFT_PACK = SoftPack()

__all__ = ["RESERVED", "SCRIPT_CONTRACT", "SOFT_PACK", "SoftPack"]
