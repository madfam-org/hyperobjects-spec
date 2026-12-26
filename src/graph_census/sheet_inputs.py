"""Bind sheet drafts to the exact inputs they describe. Leave the cartridge alone."""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from pliego_spec import check_manifest


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite JSON number")
    return number


def parsed(data: bytes | str) -> dict:
    doc = json.loads(data, object_pairs_hook=_unique, parse_float=_finite, parse_constant=_finite)
    if not isinstance(doc, dict):
        raise ValueError("expected a JSON object")
    return doc


def local_bytes(folder: Path, name: str) -> bytes:
    path = folder / name
    if (not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", name)
            or folder.is_symlink() or path.is_symlink() or not path.is_file()):
        raise ValueError("expected a regular file in the selected directory")
    return path.read_bytes()


@dataclass
class Project:
    folder: Path
    manifest: dict
    raw: bytes
    scripts: dict[str, bytes]

    @classmethod
    def read(cls, folder: Path, *, validate: bool = True) -> Project:
        raw = local_bytes(folder, "project.json")
        manifest = parsed(raw)
        if validate and (check_manifest(manifest) or manifest["project"]["slug"] != folder.name):
            raise ValueError("invalid sheet manifest or slug")
        modes = manifest.get("modes") or []
        if not modes or len({mode["id"] for mode in modes}) != len(modes):
            raise ValueError("expected unique, non-empty modes")
        scripts = {}
        for mode in modes:
            name = mode.get("script_file", "main.py")
            if (not re.fullmatch(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", mode["id"])
                    or not name.endswith(".py")):
                raise ValueError("invalid mode or script name")
            if name not in scripts:
                scripts[name] = local_bytes(folder, name)
        return cls(folder, manifest, raw, scripts)

    def filename(self, mode: dict) -> str:
        return f"{self.folder.name}.{mode['id']}.json"

    def provenance(self, mode: dict) -> dict:
        script = mode.get("script_file", "main.py")
        return {
            "authored": "generated",
            "generator": {"name": "graph-convert-sheet", "version": "1.0.0"},
            "sources": [
                {"role": "oracle", "path": script, "sha256": digest(self.scripts[script])},
                {"role": "reference", "path": "project.json", "sha256": digest(self.raw)},
            ],
        }

    def stamp(self, graph: dict, mode: dict, gaps: list[str]) -> None:
        graph["provenance"] = self.provenance(mode)
        graph.setdefault("meta", {})["sheet"] = {
            "slug": self.folder.name, "mode": mode["id"], "gaps": len(gaps),
        }

    def validate_graph(self, graph: dict, mode: dict) -> None:
        record = graph.get("meta", {}).get("sheet", {})
        if (graph.get("provenance") != self.provenance(mode)
                or type(record.get("gaps")) is not int
                or record != {"slug": self.folder.name, "mode": mode["id"], "gaps": 0}):
            raise ValueError("incomplete draft or wrong mode, manifest or oracle")
        if set(graph.get("outputs", {})) != set(mode["sheets"]):
            raise ValueError("graph outputs do not match the mode's sheets")
        # Every sample supplies explicit values, so a stale graph default would be invisible.
        defaults = {p["id"]: p["default"] for p in self.manifest["parameters"]}
        for name, spec in graph.get("parameters", {}).items():
            if (name not in defaults
                    or json.dumps(spec.get("default")) != json.dumps(defaults[name])):
                raise ValueError(f"graph default does not match the manifest for {name}")
