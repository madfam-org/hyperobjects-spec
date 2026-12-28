"""A local, mesh-free instrument.twin.v1 pack for sound tests."""

import hashlib
import json
import struct

from y4d_spec.twin import CONTRACT, TwinPack, write


def write_pack(directory):
    """One board, one fanned string, one octave. Stand in for the mesh with its GLB nodes."""
    slug, name = "one-string-trainer", "defaults"
    chunk = json.dumps({"asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}],
                        "nodes": [{"name": slug, "children": [1]}, {"name": "board"}]}).encode()
    chunk += b" " * (-len(chunk) % 4)
    model = struct.pack("<4sIII4s", b"glTF", 2, len(chunk) + 20, len(chunk), b"JSON") + chunk
    model_ref = {"file": f"{slug}.{name}.glb", "sha256": hashlib.sha256(model).hexdigest()}
    origin = {"repository": "https://example.org/test/geometry", "commit": "a" * 40,
              "clean": True, "slug": slug}
    provenance = {
        "contract": CONTRACT, "source": {**origin, "type": "cartridge"},
        "cartridges": [{**origin, "licence": "CERN-OHL-W-2.0", "tree_sha256": "b" * 64,
                        "status": "unmeasured", "version": "1.0.0"}],
        "preset": {"id": name, "sha256": None}, "status": "unmeasured", "model": model_ref,
    }
    law = {"law": "equal_tempered_string", "scale_length": 650}
    crossing = {"index": 12, "fret": "octave", "note": 57, "distance": 325.0385,
                "point": [325, 2, 12]}
    string = {"id": "string_1", "role": "string", "node": "board", "played_by": ["finger"],
              "contact": {"origin": [0, -1, 8], "normal": [0, 0, 1]}, "saddle": [650, 5, 16],
              "movement": {"mode": "transverse_vibration"}, "frets": [crossing],
              "sound": {**law, "open_note": 45}}
    fret = {"id": "octave", "role": "fret", "node": "board", "played_by": ["finger"],
            "contact": {"origin": [325, 0, 8], "normal": [0, 0, 1]},
            "movement": {"mode": "fixed"}, "sound": {**law, "index": 12}}
    twin = {
        "contract": CONTRACT, "slug": slug, "preset": name, "model": model_ref,
        "units": "mm", "status": "unmeasured", "playables": [string, fret],
        "nodes": [{"name": "board", "source": {"type": "cartridge", "slug": slug,
                                               "part": "board"}}],
    }
    write(TwinPack(slug, name, model, twin, provenance, {}), directory)
    return twin
