"""hyperobjects_schemas — the bundled JSON Schemas of the MADFAM hyperobject commons.

One place to read the contracts from, whichever side of the commons you author on:

    from hyperobjects_schemas import load, schema_path, list_schemas

    load("project-manifest")        # the Yantra4D cartridge manifest (solid side)
    load("garment-manifest")        # the Fashion Cabinet cartridge manifest (soft side)
    load("cross-commons-identity")  # the identity key that pairs the two
    load("generator-output")        # GOC-1: one generator instance (variables.json)
    load("sheet-behaviour")         # how a thin sheet behaves, across the commons
    load("assembly")                # ASM-1: a type-level assembly (assembly.json)
    load("sheet-manifest")          # the Pliego cartridge manifest (sheet side)
    load("device-controls")         # a device cartridge's `device` block (controls)
    load("instrument-parts")        # an instrument cartridge's `instrument` block
    load("sound-complex")          # one declarative sound cartridge
    load("instrument-sound")       # sound complexes resolved against a twin
    load("instrument-twin")         # the data file of a twin pack (instrument.twin.v1)

Names are given without the ``.schema.json`` suffix; the suffixed filename works too.

Provenance and the compat rule
------------------------------
These files are copies of the schemas each platform repo publishes:

  * ``project-manifest``   ← yantra4d/packages/schemas/
  * ``garment-manifest``, ``fabric-manifest``, ``body-measurements``
                           ← fashion-cabinet/packages/schemas/
  * ``cross-commons-identity``, ``lexicon-term``, ``commons-vocabulary``,
    ``article-frontmatter``, ``generator-output``, ``fabrication-vocabulary``,
    ``assembly``, ``standard-part``, ``reference-object``, ``sheet-manifest`` — authored
    HERE; this package is their home. The lexicon term schema formalizes RFC 0039 §3, the
    vocabulary schema its G3 controlled vocabularies, and the article schema its G2
    elevation of the per-cartridge README; the corpus and the vocabularies they validate
    ship in ``hyperobjects_lexicon``.
    The generator-output schema is GOC-1 (the ``variables.json`` a yantra4d or Fashion
    Cabinet render writes next to its geometry); its digests and checker live in
    ``hyperobjects_schemas.generator_output``. No platform keeps a copy of it.
    The fabrication-vocabulary schema validates the SEM-1 §4 reference vocabularies
    (processes, material classes, process parameters, machine capabilities, interface
    sizes), which ship in ``hyperobjects_lexicon.vocabularies.fabrication``.
    The sheet-manifest schema is the third commons' cartridge manifest (Pliego,
    sheet-hyperobjects), authored here from day one rather than copied from a platform;
    its checker is ``pliego_spec``. The sheet DOCUMENT contract (the FOLD file the
    Pliego kernel writes) is not here: it is vendored, hash-locked, in
    ``pliego_spec/schemas/`` because Pliego is its home.
    The standard-part schema validates one entry of the ASM-1 §4 standard-parts catalog
    (COTS parts an assembly references), which ships in ``hyperobjects_standard_parts``.
    The reference-object schema validates one entry of the reference-objects catalog
    (a real product's published facts, which a commons family turns into a named
    preset), which ships in ``hyperobjects_reference``.
    The ``sheet-behaviour`` schema is authored here too: the cross-commons thin-sheet
    description (paper, fabric, felt, foam, thin prints, laminates). Its validator, mapping
    rules, ``material_ref`` resolver and laminate calculator live in ``hyperobjects_sheet``.
    The ``device-controls`` schema is authored here: the ``device`` block of a solid
    cartridge that models a device a person operates (which part is a button, a stick, a
    screen, a light or a port, and the input it sends). Its rules live in
    ``y4d_spec.device``; the contract is ``docs/DEVICE_CONTROLS.md``.
    The ``instrument-parts`` schema is its sibling for musical instruments: the
    ``instrument`` block that says which part is a string, a fret, a key or a pad, what it
    sounds and where it is played. Rules: ``y4d_spec.instrument``; contract:
    ``docs/INSTRUMENT_PARTS.md``. ``instrument-twin`` is the data file ``y4d-spec twin
    build`` writes beside a model (``docs/TWIN_PACKS.md``).

``fc_spec`` deliberately keeps loading its own bundled copies from
``fc_spec/schemas/`` rather than reaching into this package: the FC runner's
loading path is a published contract that downstream CI lanes depend on, and
compat comes first. ``hyperobjects_schemas`` is the consolidation surface, and a
test in this repo asserts the two copies are byte-equal, so they cannot drift.
"""

from __future__ import annotations

import json
from functools import cache
from importlib import resources
from pathlib import Path

__all__ = ["load", "schema_path", "list_schemas", "SCHEMAS", "__version__"]

__version__ = "0.2.0"

# The schemas this package bundles: name -> the repo that publishes it.
SCHEMAS: dict[str, str] = {
    "project-manifest": "yantra4d",
    "garment-manifest": "fashion-cabinet",
    "fabric-manifest": "fashion-cabinet",
    "body-measurements": "fashion-cabinet",
    "cross-commons-identity": "hyperobjects-spec",
    "lexicon-term": "hyperobjects-spec",
    "commons-vocabulary": "hyperobjects-spec",
    "article-frontmatter": "hyperobjects-spec",
    "generator-output": "hyperobjects-spec",
    "sheet-behaviour": "hyperobjects-spec",
    "fabrication-vocabulary": "hyperobjects-spec",
    "assembly": "hyperobjects-spec",
    "standard-part": "hyperobjects-spec",
    "reference-object": "hyperobjects-spec",
    "sheet-manifest": "hyperobjects-spec",
    "device-controls": "hyperobjects-spec",
    "instrument-parts": "hyperobjects-spec",
    "instrument-twin": "hyperobjects-spec",
    "sound-complex": "hyperobjects-spec",
    "instrument-sound": "hyperobjects-spec",
}


def _filename(name: str) -> str:
    return name if name.endswith(".schema.json") else f"{name}.schema.json"


def list_schemas() -> list[str]:
    """The bundled schema names (without the ``.schema.json`` suffix)."""
    return sorted(SCHEMAS)


def schema_path(name: str) -> Path:
    """Filesystem path to a bundled schema. Raises KeyError on an unknown name."""
    fname = _filename(name)
    stem = fname[: -len(".schema.json")]
    if stem not in SCHEMAS:
        raise KeyError(f"unknown schema {name!r}; known: {', '.join(list_schemas())}")
    return Path(str(resources.files("hyperobjects_schemas.schemas").joinpath(fname)))


@cache
def _load_cached(fname: str) -> dict:
    with resources.files("hyperobjects_schemas.schemas").joinpath(fname).open(
        encoding="utf-8"
    ) as f:
        return json.load(f)


def load(name: str) -> dict:
    """Load a bundled schema as a dict. Raises KeyError on an unknown name.

    The result is cached and SHARED — treat it as read-only, or copy before mutating.
    """
    fname = _filename(name)
    stem = fname[: -len(".schema.json")]
    if stem not in SCHEMAS:
        raise KeyError(f"unknown schema {name!r}; known: {', '.join(list_schemas())}")
    return _load_cached(fname)
