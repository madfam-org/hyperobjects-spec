"""Shape, units and cross-reference checks for the physical sound graph vocabulary."""

from __future__ import annotations

import math
import re

NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}")
WIRES = frozenset({"wire", "friction", "curved", "magnetic"})


def require(ok, message):
    if not ok:
        raise ValueError(f"instrument: {message}")


def fields(value, required, optional=""):
    names = set(required.split())
    require(
        isinstance(value, dict) and names <= value.keys() <= names | set(optional.split()),
        f"expected fields {required}",
    )


def sequence(x, lo=0, hi=512):
    require(isinstance(x, list) and lo <= len(x) <= hi, f"expected {lo} to {hi} values")
    return x


def number(x, lo=-1e12, hi=1e12):
    require(type(x) in (float, int) and lo <= x <= hi, f"number outside {lo} to {hi}")
    return x


def integer(x, lo, hi):
    require(type(x) is int and lo <= x <= hi, f"integer outside {lo} to {hi}")
    return x


def identifier(x):
    require(
        isinstance(x, str) and NAME.fullmatch(x) and x not in ("constructor", "prototype"),
        "invalid name",
    )


def vector(row, size, bound=1e7):
    for x in sequence(row, size, size):
        number(x, -bound, bound)


def ascending(xs, lo, hi):
    for x in xs:
        require(number(x, lo, hi) > lo, "unordered values")
        lo = x


def numeric(obj):
    require(isinstance(obj, dict) and len(obj) <= 256, "expected numeric attributes")
    for k, v in obj.items():
        identifier(k)
        number(v)


def digest(x, length=64):
    require(isinstance(x, str) and re.fullmatch(rf"[a-f0-9]{{{length}}}", x), "invalid digest")


def origin(d):
    fields(d, "slug preset status repository commit assembly model twin licences")
    for k in ("slug", "preset", "status"):
        identifier(d[k])
    repo = d["repository"]
    require(
        isinstance(repo, str)
        and re.fullmatch(r"https://[a-zA-Z0-9.-]+/[\w.-]+/[\w.-]+", repo)
        and ".." not in repo,
        "invalid source repository",
    )
    digest(d["commit"], 40)
    for k in ("assembly", "model", "twin"):
        digest(d[k])
    for licence in sequence(d["licences"], 1, 16):
        require(
            isinstance(licence, str) and re.fullmatch(r"[a-zA-Z0-9.+-]{1,60}", licence),
            "invalid licence identifier",
        )


def driver(a):
    fields(a, "kind contact hardness duration_ms texture edge sustain")
    identifier(a["kind"])
    for k in ("contact", "hardness", "texture", "edge"):
        number(a[k], 0, 1)
    number(a["duration_ms"], 0.001, 2000)
    require(type(a["sustain"]) is bool, "invalid sustain")


def modes(rows):
    prev = 0
    for m in sequence(rows, 0, 2048):
        sequence(m, 5, 8)
        f = number(m[0], 0.01, 21800)
        require(f >= prev, "modes out of order")
        prev = f
        number(m[1], 0.002, 180)
        number(m[2], -1e5, 1e5)
        integer(m[3], 0, 4096)
        integer(m[4], 0, 4)
        if len(m) > 5:
            for a in sequence(m[5], 0, 513):
                integer(a, -32767, 32767)
        if len(m) > 6:
            number(m[6], -20, 20)
        if len(m) > 7:
            number(m[7], -10, 10)


def signed(row, n, maxvalue=32767):
    for q in sequence(row, n, n):
        integer(q, -maxvalue, maxvalue)


def surface(data, radiation):
    fields(data, "node rows columns x_mm y_mm z_mm axes solid order scale shapes")
    identifier(data["node"])
    x = integer(data["rows"], 2, 128)
    y = integer(data["columns"], 2, 128)
    for size, k in ((x, "x_mm"), (y, "y_mm")):
        ascending(sequence(data[k], size, size), -1e7, 1e7)
    vector(data["z_mm"], x * y)
    for v in sequence(data["axes"], 3, 3):
        vector(v, 3, 1.001)
        require(abs(sum(t * t for t in v) - 1) < 1e-5, "non-unit axis")
    for i, a in enumerate(data["axes"]):
        for b in data["axes"][:i]:
            require(
                abs(sum(u * v for u, v in zip(a, b, strict=True))) < 1e-5, "non-orthogonal axes"
            )
    for val in sequence(data["solid"], x * y, x * y):
        integer(val, 0, 1)
    require(any(data["solid"]), "empty surface mask")
    order = sequence(data["order"], 1, min(128, radiation))
    for i in order:
        integer(i, 0, radiation - 1)
    require(sorted(set(order)) == order, "duplicate or unordered surface modes")
    for a in sequence(data["scale"], len(order), len(order)):
        number(a, 0, 1e7)
    for row in sequence(data["shapes"], len(order), len(order)):
        signed(row, x * y)


def structure(data, n):
    fields(data, "contacts airflow surface")
    vector(data["airflow"], n)
    surface(data["surface"], n)
    seen = set()
    for p in sequence(data["contacts"], 1, 2048):
        fields(p, "node ends_mm normal", "other lateral bridge blades_mm impulse")
        identifier(p["node"])
        require(p["node"] not in seen, "duplicate physical contact")
        seen.add(p["node"])
        a, b = sequence(p["ends_mm"], 2, 2)
        vector(a, 3)
        vector(b, 3)
        require(math.dist(a, b) > 0.01, "coincident supports")
        for k in ("normal", "other", "lateral"):
            if k in p:
                vector(p[k], n)
        if "impulse" in p:
            size = None
            for row in sequence(p["impulse"], 3, 3):
                sequence(row, 2, 1024)
                if size is None:
                    size = len(row)
                require(size % 2 == 0, "hammer needs complex pairs")
                signed(row, size)
        if "bridge" in p:
            bridge = p["bridge"]
            fields(bridge, "node gap_mm")
            identifier(bridge["node"])
            last = -1.0
            for row in sequence(bridge["gap_mm"], 2, 128):
                u, gap = sequence(row, 2, 2)
                require(number(u, 0, 500) > last, "invalid bridge profile")
                number(gap, 0, 100)
                last = u
        if "blades_mm" in p:
            for row in sequence(p["blades_mm"], 1, 16):
                for x in sequence(row, 3, 3):
                    number(x, 1e-6, 1e5)


def motion(item, contacts):
    m = item.get("motion")
    if m is None:
        require("motion" not in item and item["law"] not in WIRES, "missing motion")
        return
    require(isinstance(m, dict), "invalid motion")
    kind = m.get("kind")
    require((kind == "wire") == (item["law"] in WIRES), "incompatible string motion")
    if kind == "wire":
        fields(m, "kind contact start_mm action", "hammer")
        identifier(m["action"])
        c = contacts[integer(m["contact"], 0, len(contacts) - 1)]
        require(c["node"] == item["node"], "string attached to the wrong contact")
        vector(m["start_mm"], 3)
        a = item["attributes"]
        require(a.get("contact") == m["contact"], "inconsistent bridge index")
        for k in (
            "length_mm",
            "linear_kg_m",
            "tension_n",
            "gauge_mm",
            "impedance_ns_m",
            "bending_nm2",
            "axial_n",
            "intended_hz",
        ):
            number(a.get(k), 1e-16, 1e8)
        number(a.get("dispersion"), 0, 10)
        if "strike" in a:
            number(a["strike"], 1e-6, 1 - 1e-6)
        length = math.dist(m["start_mm"], c["ends_mm"][1])
        require(abs(length - a["length_mm"]) < 0.005, "speaking length disagrees with wire ends")
        if item["law"] == "curved":
            require("bridge" in c, "missing curved contact")
        if item["law"] == "magnetic":
            require("blades_mm" in c, "missing pickup positions")
        if "hammer" in m:
            hammer = contacts[integer(m["hammer"], 0, len(contacts) - 1)]
            require("impulse" in hammer, "missing contact impulses")
    elif kind == "reed":
        require(item["law"] in ("free-reed", "jaw-spring"), "unexpected tongue displacement")
        fields(m, "kind shape", "profile_mm")
        row = sequence(m["shape"], 2, 513)
        signed(row, len(row))
    elif kind == "bore":
        require(
            item["law"] in ("lip", "jet", "single-reed", "double-reed", "drone-reed", "vessel"),
            "unexpected bore pressure",
        )
        fields(m, "kind profile_mm orders pressure")
        orders = sequence(m["orders"], 1, 32)
        for i in orders:
            integer(i, 1, 4096)
        require(len(set(orders)) == len(orders), "repeated bore order")
        rows = sequence(m["profile_mm"], 2, 1024)
        for q in sequence(m["pressure"], len(orders), len(orders)):
            signed(q, 2 * len(rows), 127)
    elif kind in ("meridian", "aerial"):
        require(
            item["law"] == ("heterodyne" if kind == "aerial" else "metal-shell"),
            "incompatible profile",
        )
        fields(m, "kind profile_mm")
    else:
        raise ValueError("instrument: unknown motion")
    if "profile_mm" in m:
        for row in sequence(m["profile_mm"], 2, 1024):
            vector(row, 2)


def response(d):
    if d == {}:
        return
    fields(d, "relation ids time_ms bands_hz track_index gestures")
    require(d["relation"] in ("direct", "components", "related"), "invalid evidence relation")
    ids = sequence(d["ids"], 1, 32768)
    for uid in ids:
        digest(uid, 40)
    require(sorted(set(ids)) == ids, "duplicate or unordered measurements")
    times = sequence(d["time_ms"], 2, 96)
    ascending(times, 0, 120000)
    bands = sequence(d["bands_hz"], 2, 128)
    ascending(bands, 0, 24000)
    tracks = sequence(d["track_index"], 1, len(times))
    for t in tracks:
        integer(t, 0, len(times) - 1)
    require(sorted(set(tracks)) == tracks, "duplicate or unordered times")
    count, names = 0, set()
    for group in sequence(d["gestures"], 1, 64):
        fields(group, "name count notes touch anchors")
        identifier(group["name"])
        require(group["name"] not in names, "duplicate gesture")
        names.add(group["name"])
        count += integer(group["count"], 1, len(ids))
        notes = sequence(group["notes"], 1, 128)
        touch = sequence(group["touch"], 1, 16)
        ascending(notes, -1, 127)
        ascending(touch, -1e-6, 1)
        n = len(notes) * len(touch)
        for a in sequence(group["anchors"], n, n):
            fields(a, "level bands harmonics coherence")
            for v in sequence(a["level"], len(times), len(times)):
                integer(v, 0, 192)
            for row in sequence(a["bands"], len(times), len(times)):
                for v in sequence(row, len(bands), len(bands)):
                    require(integer(v, 0, 255) <= 192 or v == 255, "invalid band level")
            for v in sequence(a["coherence"], len(tracks), len(tracks)):
                integer(v, 0, 100)
            if a["harmonics"] != []:
                for row in sequence(a["harmonics"], len(tracks), len(tracks)):
                    for v in sequence(row, 72, 72):
                        require(integer(v, 0, 255) <= 192 or v == 255, "invalid harmonic level")
    require(count == len(ids), "measurement count disagrees with gestures")


def check_instrument(d: dict, reference: float) -> None:
    number(reference, 1, 21800)
    identifier(d["family"])
    origin(d["origin"])
    driver(d["actuator"])
    modes(d["radiation"])
    numeric(d["properties"])
    response(d["response"])
    contacts = []
    if "structure" in d:
        structure(d["structure"], len(d["radiation"]))
        contacts = d["structure"]["contacts"]
    found = set()
    systems = sequence(d["systems"], 1, 2048)
    n_modes = 0
    for sys in systems:
        fields(sys, "node law note hz attributes modes colour pan", "motion")
        for k in ("node", "law", "colour"):
            identifier(sys[k])
        integer(sys["note"], 0, 127)
        number(sys["hz"], 1, 21800)
        number(sys["pan"], -1, 1)
        numeric(sys["attributes"])
        modes(sys["modes"])
        n_modes += len(sys["modes"])
        require(n_modes <= 150000, "too many modes")
        require(bool(sys["modes"]) != (sys["law"] in WIRES), "expected modes or a wire")
        motion(sys, contacts)
        if sys["law"] in WIRES:
            found.add(sys["motion"]["contact"])
    require(found == set(range(len(contacts))), "unconnected bridge")
    played = set()
    for port in sequence(d["ports"], 1, 4096):
        fields(port, "node note label controls sources also")
        integer(port["note"], 0, 127)
        identifier(port["node"])
        fields(port["label"], "en es")
        for text in port["label"].values():
            require(
                isinstance(text, str) and 1 <= len(text) <= 160 and text.isprintable(),
                "invalid gesture label",
            )
        numeric(port["controls"])
        for other in sequence(port["also"], 0, 512):
            identifier(other)
        for i in sequence(port["sources"], 1, 512):
            played.add(integer(i, 0, len(systems) - 1))
        require(len(set(port["sources"])) == len(port["sources"]), "duplicate routed element")
    require(played == set(range(len(systems))), "unrouted element")
