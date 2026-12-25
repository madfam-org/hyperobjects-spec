"""Plain names for a garment's nodes, in English and Spanish."""

from __future__ import annotations


class Labels:
    def __init__(self, manifest: dict):
        self.pieces = {p["id"]: p.get("label") for p in manifest.get("pieces") or []}
        self.used: dict[str, int] = {}

    def __call__(self, kind, stem, piece, label, given) -> dict:
        said = stem.replace("_", " ")
        n = self.used[said] = self.used.get(said, 0) + 1
        said = said if n == 1 else f"{said} {n}"
        return {"en": said, "es": said}
