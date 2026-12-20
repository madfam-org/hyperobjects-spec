"""Tests for hyperobjects_schemas — the bundled contracts and their loaders."""

import json

import pytest

import hyperobjects_schemas as hs


def test_every_declared_schema_is_actually_bundled():
    for name in hs.list_schemas():
        assert hs.schema_path(name).is_file(), f"{name} is declared but not shipped"


def test_every_bundled_schema_is_valid_json_schema():
    from jsonschema import Draft202012Validator

    for name in hs.list_schemas():
        Draft202012Validator.check_schema(hs.load(name))


def test_load_accepts_both_name_forms():
    assert hs.load("project-manifest") == hs.load("project-manifest.schema.json")


def test_unknown_schema_raises_keyerror():
    with pytest.raises(KeyError):
        hs.load("no-such-schema")
    with pytest.raises(KeyError):
        hs.schema_path("no-such-schema")


def test_the_y4d_manifest_schema_is_the_real_one():
    schema = hs.load("project-manifest")
    assert schema["required"] == ["project", "modes", "parts", "parameters"]


def test_provenance_is_recorded_for_every_schema():
    """Each bundled schema says which repo publishes it — without that a contributor
    cannot tell where to send a fix."""
    assert set(hs.SCHEMAS) == set(hs.list_schemas())
    for name, repo in hs.SCHEMAS.items():
        assert repo in {"yantra4d", "fashion-cabinet", "hyperobjects-spec"}, name


def test_loaded_schemas_are_cached_by_identity():
    assert hs.load("project-manifest") is hs.load("project-manifest")


def test_schema_files_are_utf8_and_parse():
    for name in hs.list_schemas():
        json.loads(hs.schema_path(name).read_text(encoding="utf-8"))


def test_the_constraints_description_names_the_real_evaluator():
    """`constraints[]` is evaluated by the Studio's hand-rolled `safeFormula` parser,
    NOT by expr-eval, which the Studio dropped on 2026-05-14.

    This is not pedantry about a dependency name. The two dialects differ in exactly
    the way that matters to a cartridge author: expr-eval has function calls
    (`min`, `max`, `abs`, `sqrt`) and safeFormula has none. A rule written against the
    stale description does not error — `useConstraints` swallows the exception — it
    silently never fires, so an unenforceable constraint is indistinguishable from a
    satisfied one. A description that misnames the evaluator therefore teaches authors
    to write rules that protect nothing.
    """
    description = hs.load("project-manifest")["properties"]["constraints"]["description"]
    assert "safeFormula" in description
    assert "expr-eval" not in description.replace("NOT expr-eval", "")
    # The three limits an author actually trips over.
    assert "NO function calls" in description or "no function calls" in description.lower()
    assert "256" in description and "128" in description


def test_manifest_enums_carry_the_device_geometry_vocabulary():
    """yantra4d#141 (2ed564d) extended the manifest vocabulary for the device-geometry
    families: `hinge`, `screen` and `port` interface types and the `consumer-electronics`
    domain, plus the values already in use across the commons. The commons CI validates
    with THIS copy of the schema (solid-hyperobjects ci.yml pins hyperobjects-spec), so
    the two copies must carry the same closed lists or a cartridge that is green in
    yantra4d fails here."""
    schema = hs.load("project-manifest")
    hyperobject = schema["properties"]["hyperobject"]["properties"]
    nested = schema["properties"]["project"]["properties"]["hyperobject"]["properties"]
    interfaces = hyperobject["cdg_interfaces"]["items"]["properties"]
    geometry_types = interfaces["geometry_type"]["enum"]
    expected_types = (
        "hinge", "screen", "port", "flange", "boss", "threaded_socket",
        "seal", "engraving", "polyhedron", "fem_mesh",
    )
    for value in expected_types:
        assert value in geometry_types, value
    expected_domains = (
        "consumer-electronics", "wearable", "agriculture", "construction",
        "energy", "soft-robotics", "play", "infrastructure",
    )
    for domains in (hyperobject["domain"]["enum"], nested["domain"]["enum"]):
        for value in expected_domains:
            assert value in domains, value
    assert hyperobject["domain"]["enum"] == nested["domain"]["enum"], "domain enums drifted"


def test_a_manifest_may_be_filed_under_music():
    """`music` is in both copies of the closed list, a manifest filed under it validates,
    and the list is still closed: a near miss is refused."""
    from jsonschema import Draft202012Validator

    schema = hs.load("project-manifest")
    nested = schema["properties"]["project"]["properties"]["hyperobject"]["properties"]
    filed = schema["properties"]["hyperobject"]["properties"]
    for domain in (filed["domain"], nested["domain"]):
        validator = Draft202012Validator(domain)
        assert validator.is_valid("music")
        assert not validator.is_valid("musical")
