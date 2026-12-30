"""Native sound graphs, with a common modal projection and optional synthesis layers."""

from __future__ import annotations

import json
from graphlib import TopologicalSorter

import hyperobject_graph as core
from hyperobject_graph import NodeSpec, ParamKind, ParamSpec, SocketSpec

from . import performance
from .controls import check_controls


class SoundPack:
    kernel = "sound"
    name = "vibes-sound"
    version = "1.3.0"
    socket_types = frozenset({
        "drive", "excitation", "modes", "spectrum", "voice",
        "tones", "bursts", "noise", "motion", "synthesis",
    }) | performance.SOCKETS
    output_types = frozenset({"voice", "synthesis"})
    fan_out = {}
    reserved_identifiers = frozenset()
    script = None
    embedded_scripts = False

    def param_kinds(self):
        return {
            name: ParamKind(name, False, False, description)
            for name, description in (
                ("length", "distance from the saddle in mm"),
                ("role", "pitched key, bar or tine"),
                ("modes", "ordered ratio, gain and t60_s records"),
                ("time", "attack time in ms"),
                ("factor", "dimensionless decay multiplier"),
                ("window", "Hann window length in samples"),
                ("gain", "layer trim in dB"),
                ("rows", "time-ordered rows of bounded controls"),
                ("events", "short oscillator bursts with explicit frame numbers"),
                ("seed", "nonzero unsigned 32-bit noise seed"),
                ("channels", "one or two channels"),
                ("samples", "duration in frames at 44100 Hz"),
                ("levels", "shared RMS contour in quarter dB steps"),
                ("frequency", "reference frequency in Hz"),
                *performance.KINDS.items(),
            )
        }

    def catalogue(self):
        return {
            **performance.catalogue(),
            "drive": NodeSpec("drive", "drive"),
            "pluck": NodeSpec("pluck", "excitation",
                              {"from_saddle_mm": ParamSpec("length", None)},
                              {"drive": SocketSpec("drive")}),
            "strike": NodeSpec("strike", "excitation", {"role": ParamSpec("role", None)},
                               {"drive": SocketSpec("drive")}),
            "excite": NodeSpec("excite", "excitation", inputs={"drive": SocketSpec("drive")}),
            "partials": NodeSpec("partials", "modes", {"modes": ParamSpec("modes", None)}),
            "decay": NodeSpec("decay", "modes", {"factor": ParamSpec("factor", None)},
                              {"modes": SocketSpec("modes")}),
            "resonate": NodeSpec("resonate", "spectrum", inputs={
                "excitation": SocketSpec("excitation"), "modes": SocketSpec("modes"),
            }),
            "envelope": NodeSpec("envelope", "voice", {"attack_ms": ParamSpec("time", None)},
                                 {"spectrum": SocketSpec("spectrum")}),
            "sinusoids": NodeSpec("sinusoids", "tones", {
                "window": ParamSpec("window", None), "gain_db": ParamSpec("gain", None),
                "rows": ParamSpec("rows", None),
            }),
            "transients": NodeSpec("transients", "bursts", {
                "gain_db": ParamSpec("gain", None), "events": ParamSpec("events", None),
            }),
            "noise_bands": NodeSpec("noise_bands", "noise", {
                "seed": ParamSpec("seed", None), "gain_db": ParamSpec("gain", None),
                "rows": ParamSpec("rows", None),
            }),
            "contour": NodeSpec("contour", "motion", {
                "samples": ParamSpec("samples", None), "channels": ParamSpec("channels", None),
                "levels": ParamSpec("levels", None),
            }),
            "resynthesize": NodeSpec("resynthesize", "synthesis", {
                "reference_hz": ParamSpec("frequency", None),
            }, {
                "model": SocketSpec("voice"), "steady": SocketSpec("tones"),
                "attacks": SocketSpec("bursts"),
                "detail": SocketSpec("tones"), "texture": SocketSpec("noise"),
                "motion": SocketSpec("motion"),
            }),
        }

    def transpile(self, pack_doc: dict, bindings: dict, source_name: str) -> str:
        """Fold static operations. Drive values stay late-bound to a twin or lab probe."""
        if set(pack_doc["outputs"]) != {"voice"} or bindings:
            raise ValueError("a sound graph has one voice output and no script bindings")
        nodes = {node["id"]: node for node in pack_doc["nodes"]}
        edges = {key: node.get("inputs", {}) for key, node in nodes.items()}
        order = TopologicalSorter({key: tuple(ins.values()) for key, ins in edges.items()})
        output = pack_doc["outputs"]["voice"]
        unused = nodes.keys() - {ref for ins in edges.values() for ref in ins.values()} - {output}
        if unused:
            raise ValueError(f"nodes outside the voice path: {sorted(unused)}")
        specs = self.catalogue()
        values = {}
        for key in order.static_order():
            node = nodes[key]
            kind = node["type"]
            params = node.get("params", {})
            if params.keys() != specs[kind].params.keys():
                raise ValueError(f"{key}: missing parameter")
            inputs = {k: values[v] for k, v in edges[key].items()}
            if kind == "drive":
                # Slot for the external driving frequency and optional vibrating length.
                value = {}
            elif kind in ("pluck", "strike"):
                value = {**inputs["drive"], "kind": kind, "role": "string", **params}
            elif kind == "excite":
                value = {"kind": "excite", "role": "probe"}
            elif kind == "partials":
                value = params["modes"]
                if not isinstance(value, list) or not 1 <= len(value) <= 32:
                    raise ValueError(f"{key}: expected 1 to 32 partials")
            elif kind == "decay":
                factor = params["factor"]
                if type(factor) not in (int, float) or not 0.01 <= factor <= 100:
                    raise ValueError(f"{key}: expected a decay factor between 0.01 and 100")
                value = []
                for mode in inputs["modes"]:
                    if not isinstance(mode, dict) or type(mode.get("t60_s")) not in (int, float):
                        raise ValueError(f"{key}: expected a numeric decay time")
                    value.append({**mode, "t60_s": round(mode["t60_s"] * factor, 9)})
            elif kind == "resonate":
                value = inputs
            elif kind == "envelope":
                value = {**inputs["spectrum"], **params}
            elif kind in ("sinusoids", "transients", "noise_bands", "contour"):
                value = params
            elif kind == "perform":
                if inputs["model"].get("excitation", {}).get("kind") != "excite":
                    raise ValueError("an instrument needs a passive frequency projection")
                performance.lower(node, nodes)
                value = inputs["model"]
            elif kind in performance.OPERATIONS:
                # The final operation resolves the linked physical tree once.
                value = None
            elif kind == "resynthesize":
                check_controls(inputs, params["reference_hz"])
                # Keep the sound.complex.v1 projection small. A synthesizer can
                # address the validated layers by socket through compile_program.
                value = inputs["model"]
            else:
                raise ValueError(f"unknown sound operation {kind}")
            values[key] = value
        return json.dumps(values[output], allow_nan=False)


SOUND_PACK = SoundPack()


def compile_graph(doc: dict) -> dict:
    """Use the shared core to check all edges before lowering the graph. No eval or scripts."""
    if not isinstance(doc, dict) or set(doc) - {"kernel", "version", "units", "nodes",
                                               "outputs", "meta"}:
        raise ValueError("expected a native sound graph with literal parameters")
    return json.loads(core.transpile(doc, SOUND_PACK))


def compile_program(doc: dict) -> dict:
    """Resolve the complete program by socket. No sidecar or metadata is needed."""
    model = compile_graph(doc)
    nodes = {node["id"]: node for node in doc["nodes"]}
    end = nodes[doc["outputs"]["voice"]]
    if end["type"] == "perform":
        return {"model": model, **performance.lower(end, nodes, validate=False)}
    if end["type"] != "resynthesize":
        return {"model": model}
    layers = {k: nodes[v]["params"] for k, v in end["inputs"].items() if k != "model"}
    return {"model": model, **layers, **end["params"]}
