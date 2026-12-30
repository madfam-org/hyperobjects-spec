"""Typed graph operations for self-contained, playable instrument models.

The passive response remains the sound.complex.v1 projection. A performance
program is resolved through typed sockets and contains literal data only.
Neither branch needs a CAD installation or access to a recording archive.
"""

from __future__ import annotations

from hyperobject_graph import NodeSpec, ParamSpec, SocketSpec

from .physical import check_instrument

ELEMENTS = {
    "string_span": {"wire", "magnetic", "friction", "curved"},
    "air_column": {"lip", "jet", "single-reed", "double-reed", "drone-reed", "vessel"},
    "elastic_bar": {"beam"},
    "tongue": {"free-reed", "jaw-spring"},
    "membrane": {"open-film", "kettle", "coupled-heads", "loaded-skin", "snares"},
    "shell": {"metal-shell"},
    "circuit": {"oscillator", "heterodyne"},
}
SOCKETS = frozenset({"solid", "gesture", "element", "instrument_map", "radiator", "voicing"})
KINDS = {
    "provenance": "immutable source, assembly and twin digests",
    "driver": "actuation law and initial gesture",
    "element": "one vibrating element or configuration in SI and stated units",
    "radiation": "radiating modes by frequency, phase and T60",
    "structure": "spatial fields and contact projections",
    "properties": "numeric acoustic observations",
    "routes": "labelled gestures and ordered source indices",
    "voicing": "optional measured pitch and effort surfaces",
    "family": "physical family identifier",
}


def catalogue():
    def op(name, out, params=None, inputs=None):
        return NodeSpec(
            name,
            out,
            {k: ParamSpec(v, None) for k, v in (params or {}).items()},
            {k: SocketSpec(v) for k, v in (inputs or {}).items()},
        )

    operations = [
        op("assembly_source", "solid", {"origin": "provenance"}),
        op("actuate", "gesture", {"actuator": "driver"}, {"drive": "drive"}),
        *(
            op(name, "element", {"system": "element"}, {"body": "solid", "act": "gesture"})
            for name in ELEMENTS
        ),
        op("parallel", "element", inputs={"left": "element", "right": "element"}),
        op("parallel8", "element", inputs={f"lane_{i}": "element" for i in range(8)}),
        op("route", "instrument_map", {"ports": "routes"}, {"elements": "element"}),
        op(
            "radiate",
            "radiator",
            {"radiation": "radiation", "structure": "structure", "properties": "properties"},
            {"body": "solid"},
        ),
        op("voicing", "voicing", {"response": "voicing"}),
        op(
            "perform",
            "synthesis",
            {"reference_hz": "frequency", "family": "family"},
            {"model": "voice", "map": "instrument_map", "radiator": "radiator", "fit": "voicing"},
        ),
    ]
    return {s.type: s for s in operations}


OPERATIONS = frozenset(catalogue())


def lower(end, nodes, *, validate=True):
    """Read each leaf exactly once, even when a document tries to share a subtree.

    The core has already checked every type and edge. Order comes from the
    parallel sockets, never the spelling of the ids or the source file order.
    """
    inputs = end["inputs"]
    control = nodes[inputs["map"]]
    sound = nodes[inputs["radiator"]]
    source = sound["inputs"]["body"]
    act = None
    systems = []
    pending = [control["inputs"]["elements"]]
    seen = set()
    while pending:
        name = pending.pop()
        if name in seen:
            raise ValueError("instrument elements must form a tree, share via routes")
        seen.add(name)
        element = nodes[name]
        links = element["inputs"]
        if element["type"] == "parallel8":
            pending.extend(links[f"lane_{i}"] for i in reversed(range(8)))
            continue
        if element["type"] == "parallel":
            pending.extend((links["right"], links["left"]))
            continue
        if act is None:
            act = links["act"]
        if source != links["body"] or act != links["act"]:
            raise ValueError("elements need the same assembly and actuator")
        sys = element["params"]["system"]
        if (
            not isinstance(sys, dict)
            or not isinstance(sys.get("law"), str)
            or sys["law"] not in ELEMENTS[element["type"]]
        ):
            raise ValueError(f"{name}: incompatible element law")
        systems.append(sys)
        if len(systems) > 2048:
            raise ValueError("instrument too large")
    if act is None:
        raise ValueError("expected a vibrating element")
    frame = sound["params"]
    instrument = {
        "origin": nodes[source]["params"]["origin"],
        "actuator": nodes[act]["params"]["actuator"],
        "family": end["params"]["family"],
        "systems": systems,
        "ports": control["params"]["ports"],
        "radiation": frame["radiation"],
        "properties": frame["properties"],
        **({"structure": frame["structure"]} if frame["structure"] != {} else {}),
        "response": nodes[inputs["fit"]]["params"]["response"],
    }
    reference = end["params"]["reference_hz"]
    if validate:
        check_instrument(instrument, reference)
    return {"instrument": instrument, "reference_hz": reference}


def attach(nodes: list[dict], model: str, drive: str, network: dict, reference: float) -> str:
    """Add independently editable elements and a balanced tree to a graph."""

    def add(name, kind, params=None, inputs=None):
        node = {"id": name, "type": kind}
        if params is not None:
            node["params"] = params
        if inputs is not None:
            node["inputs"] = inputs
        nodes.append(node)
        return name

    source = add("source", "assembly_source", {"origin": network["origin"]})
    act = add("act", "actuate", {"actuator": network["actuator"]}, {"drive": drive})
    branches = []
    for i, system in enumerate(network["systems"]):
        family = next((k for k, laws in ELEMENTS.items() if system["law"] in laws), None)
        if family is None:
            raise ValueError(f"unknown vibrating element {system['law']}")
        branches.append(
            add(f"element_{i}", family, {"system": system}, {"body": source, "act": act})
        )
    if not branches:
        raise ValueError("missing vibrating element")
    count = 0
    while len(branches) > 1:
        pairs = []
        end = len(branches) // 8 * 8
        for i in range(0, end, 8):
            lanes = {f"lane_{j}": branches[i + j] for j in range(8)}
            pairs.append(add(f"join_{count}", "parallel8", inputs=lanes))
            count += 1
        for i in range(end, len(branches) - 1, 2):
            pairs.append(
                add(
                    f"join_{count}",
                    "parallel",
                    inputs={"left": branches[i], "right": branches[i + 1]},
                )
            )
            count += 1
        branches = pairs + (branches[-1:] if len(branches) % 2 else [])
    controls = add("contacts", "route", {"ports": network["ports"]}, {"elements": branches[0]})
    radiator = add(
        "emission",
        "radiate",
        {
            "structure": network.get("structure", {}),
            "properties": network["properties"],
            "radiation": network["radiation"],
        },
        {"body": source},
    )
    fit = add("voicing", "voicing", {"response": network.get("response", {})})
    return add(
        "perform",
        "perform",
        {"family": network["family"], "reference_hz": reference},
        {"model": model, "map": controls, "radiator": radiator, "fit": fit},
    )


def check_geometry(program: dict, twin: dict, provenance: dict) -> None:
    """Compare against the pair returned by load_twin, after checking its file hashes."""
    import math

    if "instrument" not in program:
        raise ValueError("a physical graph is required to bind a verified assembly")
    g = program["instrument"]
    ref = g["origin"]
    source = provenance["source"]
    if source.get("type") != "assembly" or not provenance.get("assembly_digest"):
        raise ValueError("a verified assembly is required")
    expected = {
        "slug": twin["slug"],
        "preset": twin["preset"],
        "status": twin["status"],
        "repository": source["repository"],
        "commit": source["commit"],
        "assembly": provenance["assembly_digest"],
        "model": provenance["model"]["sha256"],
        "twin": provenance["twin"]["sha256"],
        "licences": sorted({c["licence"] for c in provenance["cartridges"]}),
    }
    for k, value in expected.items():
        if ref[k] != value:
            raise ValueError(f"instrument and geometry disagree on {k}")

    present = {n["name"] for n in twin["nodes"]}
    used = {s["node"] for s in g["systems"]}
    for p in g["ports"]:
        used.update([p["node"], *p["also"]])
    if "structure" in g:
        st = g["structure"]
        used.add(st["surface"]["node"])
        strings = {t["node"]: t for t in twin["playables"] if t["role"] == "string"}
        plain = {
            n["name"]
            for n in twin["nodes"]
            if n["source"].get("key") == "instrument-string" and n["source"]["type"] == "standard"
        }
        for row in st["contacts"]:
            if "bridge" in row:
                used.add(row["bridge"]["node"])
            if row["node"] not in strings and row["node"] not in plain:
                raise ValueError(f"{row['node']}: expected a string at the bridge")
            if row["node"] in strings:
                t = strings[row["node"]]
                start, end = row["ends_mm"]
                if (
                    math.dist(start, t["contact"]["origin"]) > 0.002
                    or math.dist(end, t["saddle"]) > 0.002
                ):
                    raise ValueError(f"{row['node']}: wire endpoints disagree with the twin")
    if used - present:
        raise ValueError(f"contact missing from the twin: {sorted(used - present)}")
