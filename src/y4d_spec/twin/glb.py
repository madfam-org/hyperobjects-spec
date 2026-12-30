"""Pack a twin's model: one binary glTF, ready to draw, standard library only.

Generalised from MADFAM's own twin scripts. It reads the glTF that OCCT writes (one node
per part, one primitive per B-Rep face, float positions and normals) and writes one that a
page draws with one draw call per part:

- each part's faces merged into one primitive, duplicate vertices welded (same quantised
  position and normal), triangles that weld flat dropped;
- positions as signed 16-bit integers in hundredths of a millimetre, and normals as signed
  normalised 8-bit integers: the extension KHR_mesh_quantization, which three.js reads with
  no decoder. The node's scale undoes the step;
- a part too long for that (a bass string is 864 mm, and 16 bits hold 655) is centred on its
  own node and, if that is not enough, stepped twice as coarsely until it fits;
- in the optional analysis profile, both attributes retain the export's 32-bit precision
  and only identical vertices are welded. The mesh needs no extension;
- two nodes with one shape share one mesh;
- no texture coordinates, tangents, colours or material: the page sets its own.

The root node is named after the twin and keeps the writer's Z-up to Y-up rotation, so a
glTF viewer shows the model upright. Every node under it is in the twin's own frame, in
millimetres.
"""

from __future__ import annotations

import json
import math
import struct
from collections.abc import Mapping, Sequence

__all__ = ["GENERATOR", "GlbError", "STEP_MM", "node_names", "pack", "read_glb"]

GENERATOR = "hyperobjects-spec y4d-spec twin build (from an OCCT export)"
#: One integer step of a packed position, in millimetres, before any coarsening.
STEP_MM = 0.01
_INT16 = 32767
_COMPONENT = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4),
              5126: ("f", 4)}
_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
_MAGIC, _JSON, _BIN = 0x46546C67, 0x4E4F534A, 0x004E4942


class GlbError(ValueError):
    """The file is not a binary glTF this module can read or pack."""


def read_glb(data: bytes) -> tuple[dict, bytes]:
    """``(document, binary chunk)``."""
    if len(data) < 12:
        raise GlbError("not a whole binary glTF file")
    magic, _version, length = struct.unpack_from("<III", data, 0)
    if magic != _MAGIC or length != len(data):
        raise GlbError("not a whole binary glTF file")
    offset, doc, binary = 12, None, b""
    while offset < length:
        size, kind = struct.unpack_from("<II", data, offset)
        chunk = data[offset + 8: offset + 8 + size]
        if kind == _JSON:
            doc = json.loads(chunk)
        elif kind == _BIN:
            binary = chunk
        offset += 8 + size
    if doc is None:
        raise GlbError("the file has no JSON chunk")
    return doc, binary


def node_names(data: bytes) -> list[str]:
    """The names of the nodes under the root, in order."""
    doc, _binary = read_glb(data)
    root = doc["nodes"][doc["scenes"][doc.get("scene", 0)]["nodes"][0]]
    return [doc["nodes"][i].get("name", "") for i in root.get("children", [])]


def _accessor(doc: dict, binary: bytes, index: int) -> list[tuple]:
    acc = doc["accessors"][index]
    view = doc["bufferViews"][acc["bufferView"]]
    fmt, size = _COMPONENT[acc["componentType"]]
    width = _WIDTH[acc["type"]]
    stride = view.get("byteStride") or size * width
    base = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    return [struct.unpack_from("<" + fmt * width, binary, base + i * stride)
            for i in range(acc["count"])]


def _pad4(b: bytes, fill: bytes = b"\x00") -> bytes:
    return b + fill * (-len(b) % 4)


def _quaternion(m: Sequence[Sequence[float]]) -> list[float]:
    """The rotation block of a rigid matrix as a glTF quaternion (x, y, z, w).

    Each row below is the quaternion times four of its own components, so the row of the
    largest component loses no precision, half turns included."""
    (a, b, c), (d, e, f), (g, h, i) = (row[:3] for row in m[:3])
    rows = (
        (1 + a - e - i, b + d, c + g, h - f),
        (b + d, 1 - a + e - i, f + h, c - g),
        (c + g, f + h, 1 - a - e + i, d - b),
        (h - f, c - g, d - b, 1 + a + e + i),
    )
    best = max(range(4), key=lambda k: rows[k][k])
    norm = math.sqrt(sum(v * v for v in rows[best]))
    return [round(v / norm, 9) + 0.0 for v in rows[best]]


def _quantisation(points: list[tuple]) -> tuple[tuple[float, float, float], float]:
    """``(centre, step)``: the origin and the finest step that hold every point in 16 bits."""
    if max(abs(v) for p in points for v in p) / STEP_MM <= _INT16:
        return (0.0, 0.0, 0.0), STEP_MM
    low = [min(p[i] for p in points) for i in range(3)]
    high = [max(p[i] for p in points) for i in range(3)]
    centre = tuple(round((a + b) / 2, 2) for a, b in zip(low, high, strict=True))
    reach = max(max(b - c, c - a) for a, b, c in zip(low, high, centre, strict=True))
    step = STEP_MM
    while reach / step > _INT16 - 1:
        step *= 2
    return centre, step


def _weld(doc: dict, binary: bytes, node: dict, *, floating: bool = False) -> dict:
    """One node's faces as a single welded primitive."""
    faces, points = [], []
    for prim in doc["meshes"][node["mesh"]]["primitives"]:
        if prim.get("mode", 4) != 4:
            raise GlbError(f"{node['name']}: a primitive that is not triangles")
        p = _accessor(doc, binary, prim["attributes"]["POSITION"])
        n = _accessor(doc, binary, prim["attributes"]["NORMAL"])
        ix = ([i[0] for i in _accessor(doc, binary, prim["indices"])] if "indices" in prim
              else list(range(len(p))))
        faces.append((p, n, ix))
        points += p
    if not points:
        raise GlbError(f"{node['name']}: no triangles")
    centre, step = ((0.0, 0.0, 0.0), 1.0) if floating else _quantisation(points)
    verts: dict[tuple, int] = {}
    index: list[int] = []
    for p, n, ix in faces:
        local = []
        for point, normal in zip(p, n, strict=True):
            length = math.sqrt(sum(v * v for v in normal)) or 1.0
            if floating:
                # OCCT can return either zero or a few ulps from a plane through
                # the origin. Canonicalize before welding, bounds and hashing.
                q = tuple(0.0 if abs(v) < 1e-12 else v for v in point)
                m = tuple(0.0 if abs(v / length) < 1e-12 else v / length for v in normal)
            else:
                q = tuple(round((v - c) / step) for v, c in zip(point, centre, strict=True))
                m = tuple(max(-127, min(127, round(v / length * 127))) for v in normal)
            local.append(verts.setdefault(q + m, len(verts)))
        for k in range(0, len(ix) - 2, 3):
            tri = (local[ix[k]], local[ix[k + 1]], local[ix[k + 2]])
            if len(set(tri)) == 3:  # a triangle welded flat is dropped
                index.extend(tri)
    if floating:
        # A fixed OCCT version can enumerate identical facets in different
        # orders. Preserve every face, sharp edge, winding and diagonal.
        # The compact profile keeps its historic traversal order.
        ordered = sorted(verts)
        remap = [0] * len(ordered)
        for dest, vertex in enumerate(ordered):
            remap[verts[vertex]] = dest
        faces_by_index = []
        for start in range(0, len(index), 3):
            a, b, c = (remap[index[start + i]] for i in range(3))
            faces_by_index.append(min((a, b, c), (b, c, a), (c, a, b)))
        index = [i for tri in sorted(faces_by_index) for i in tri]
        vertices = ordered
    else:
        vertices = list(verts)
    return {"positions": [v[:3] for v in vertices], "normals": [v[3:] for v in vertices],
            "index": index, "centre": centre, "step": step, "vertices_in": len(points)}


class _Writer:
    def __init__(self, *, floating: bool = False) -> None:
        self.floating = floating
        self.blob = bytearray()
        self.views: list[dict] = []
        self.accessors: list[dict] = []
        self.meshes: list[dict] = []
        self.known: dict[tuple, int] = {}

    def _view(self, data: bytes, stride: int | None, target: int) -> int:
        self.blob += b"\x00" * (-len(self.blob) % 4)
        view = {"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(data),
                "target": target}
        if stride:
            view["byteStride"] = stride
        self.blob += data
        self.views.append(view)
        return len(self.views) - 1

    def mesh(self, name: str, part: dict) -> int:
        """The index of the mesh with this geometry, written once however often it is used."""
        pos, nor, idx = part["positions"], part["normals"], part["index"]
        key = (tuple(pos), tuple(nor), tuple(idx))
        if key in self.known:
            return self.known[key]
        big = len(pos) > 65535
        if self.floating:
            pv = self._view(b"".join(struct.pack("<fff", *q) for q in pos), 12, 34962)
            nv = self._view(b"".join(struct.pack("<fff", *m) for m in nor), 12, 34962)
        else:
            pv = self._view(b"".join(struct.pack("<hhhh", *q, 0) for q in pos), 8, 34962)
            nv = self._view(b"".join(struct.pack("<bbbb", *m, 0) for m in nor), 4, 34962)
        iv = self._view(_pad4(struct.pack("<" + ("I" if big else "H") * len(idx), *idx)), None,
                        34963)
        first = len(self.accessors)
        self.accessors += [
            {"bufferView": pv, "componentType": 5126 if self.floating else 5122,
             "count": len(pos), "type": "VEC3",
             "min": [min(q[i] for q in pos) for i in range(3)],
             "max": [max(q[i] for q in pos) for i in range(3)]},
            {"bufferView": nv, "componentType": 5126 if self.floating else 5120,
             **({} if self.floating else {"normalized": True}),
             "count": len(nor), "type": "VEC3"},
            {"bufferView": iv, "componentType": 5125 if big else 5123, "count": len(idx),
             "type": "SCALAR"},
        ]
        self.meshes.append({"name": name, "primitives": [
            {"attributes": {"POSITION": first, "NORMAL": first + 1}, "indices": first + 2}]})
        self.known[key] = len(self.meshes) - 1
        return self.known[key]


def pack(raw: bytes, root: str, name: str,
         placements: Mapping[str, Sequence[Sequence[float]]] | None = None, *,
         floating: bool = False) -> tuple[bytes, dict]:
    """``(packed glb, counts)`` of an OCCT export whose root node is named ``root``. The packed
    file's root is named ``name``.

    ``placements`` maps a node's name to the rigid matrix that places it in the twin's frame;
    a node it lacks is already there. `floating` preserves the mesh export's single
    precision for thin sections where snapping positions to a grid would bias dimensions."""
    doc, binary = read_glb(raw)
    source = next((n for n in doc["nodes"] if n.get("name") == root), None)
    if source is None:
        raise GlbError(f"the export has no root node named '{root}'")
    nodes = [{"name": name, "rotation": source.get("rotation", [0, 0, 0, 1]), "children": []}]
    out, per_part = _Writer(floating=floating), {}
    for child in source.get("children", []):
        node = doc["nodes"][child]
        if "mesh" not in node:
            raise GlbError(f"node '{node.get('name')}' of the export carries no mesh")
        if node["name"] in per_part:
            raise GlbError(f"two nodes of the export are named '{node['name']}'")
        part = _weld(doc, binary, node, floating=floating)
        packed = {"name": node["name"], "mesh": out.mesh(node["name"], part)}
        centre, matrix = part["centre"], (placements or {}).get(node["name"])
        if matrix is not None:
            centre = tuple(sum(matrix[r][c] * centre[c] for c in range(3)) + matrix[r][3]
                           for r in range(3))
            rotation = _quaternion(matrix)
            if rotation[:3] != [0.0, 0.0, 0.0]:
                packed["rotation"] = rotation
        if any(abs(v) > 1e-9 for v in centre):
            packed["translation"] = [round(v, 6) + 0.0 for v in centre]
        packed["scale"] = [part["step"]] * 3
        nodes.append(packed)
        nodes[0]["children"].append(len(nodes) - 1)
        per_part[node["name"]] = {
            "vertices_in": part["vertices_in"], "vertices": len(part["positions"]),
            "triangles": len(part["index"]) // 3, "step_mm": None if floating else part["step"]}

    document = {
        "asset": {"version": "2.0", "generator": GENERATOR},
        "extensionsUsed": ["KHR_mesh_quantization"],
        "extensionsRequired": ["KHR_mesh_quantization"],
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes, "meshes": out.meshes,
        "accessors": out.accessors, "bufferViews": out.views,
        "buffers": [{"byteLength": len(_pad4(bytes(out.blob)))}],
    }
    if floating:
        del document["extensionsUsed"]
        del document["extensionsRequired"]
    js = _pad4(json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode(), b" ")
    bn = _pad4(bytes(out.blob))
    glb = struct.pack("<III", _MAGIC, 2, 12 + 8 + len(js) + 8 + len(bn))
    glb += struct.pack("<II", len(js), _JSON) + js + struct.pack("<II", len(bn), _BIN) + bn
    summary = {"parts": len(per_part), "meshes": len(out.meshes),
               "triangles": sum(s["triangles"] for s in per_part.values()),
               "vertices": sum(s["vertices"] for s in per_part.values()), "bytes": len(glb)}
    return glb, {"summary": summary, "per_part": per_part}
