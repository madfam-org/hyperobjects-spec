"""Twin packs: an instrument as a small model with named nodes, and the data to play it.

``y4d-spec twin build <cartridge or assembly.json> --preset <file> --out <dir>`` renders a
cartridge, or every component of an ASM-1 assembly in its place, at one parameter point and
writes three files:

* ``<slug>.<preset>.glb``: one node per part, welded, compact by default, no material (``glb.py``);
* ``<slug>.<preset>.twin.json``: contract ``instrument.twin.v1``, what the cartridges'
  ``instrument`` blocks declare, evaluated there, in millimetres in the twin's frame;
* ``PROVENANCE.json``: what it was built from, with what, and that it is unmeasured.

Contract: ``docs/TWIN_PACKS.md``. Generalised from MADFAM's own twin scripts.

**It refuses rather than write something wrong.** A constraint that does not hold, a part that
does not render as a valid solid, an assembly that does not check, a playable whose part is not
a node of the result, a fret that is not where a string's law puts it: each raises
:class:`TwinError` with every reason found, and nothing is written.

CadQuery (the ``geometry`` extra) is needed to build. Nothing here needs it to read a pack.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import platform
import re
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path

from hyperobjects_schemas import load as load_schema
from hyperobjects_schemas.generator_output import tree_sha256

from .. import instrument
from ..assembly import transforms
from ..assembly.resolution import parameter_value_problems
from ..constraint_dialect import broken_constraints
from ..frame_eval import resolve_parameters
from ..part_declarations import (
    axis,
    env,
    present,
    preset_values,
    scope,
    structure_entries,
)
from . import glb

__all__ = ["CONTRACT", "SCHEMA", "TwinError", "TwinPack", "build", "read_preset", "write"]

CONTRACT = "instrument.twin.v1"
SCHEMA = "instrument-twin"
UNMEASURED = "unmeasured"
#: Tessellation: a 0.2 mm chord is under a pixel at 4 px per mm, a page's closest view.
TOLERANCE_MM = 0.2
ANGULAR_TOLERANCE_RAD = 0.5
#: Positions in the twin's data are rounded to this many decimals of a millimetre.
_DIGITS = 4
#: The export's root, a name no part or component id can have.
_EXPORT_ROOT = "twin:root"
_IDENTITY = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0),
             (0.0, 0.0, 0.0, 1.0))


class TwinError(ValueError):
    """The twin was refused. ``problems`` holds every reason."""

    def __init__(self, problems: Sequence[str] | str):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("; ".join(self.problems))


@dataclass
class TwinPack:
    """A built pack, not yet written."""

    slug: str
    preset: str
    model: bytes
    twin: dict
    provenance: dict
    counts: dict
    warnings: list[str] = field(default_factory=list)

    @property
    def stem(self) -> str:
        return f"{self.slug}.{self.preset}"


@dataclass
class _Node:
    """One node of the model: a solid in its component's frame, and where that goes."""

    name: str
    shape: object
    matrix: Sequence[Sequence[float]]
    source: dict


@dataclass
class _Component:
    """One cartridge at one parameter point, with what it declares."""

    id: str | None
    manifest: dict
    directory: Path
    values: dict
    matrix: Sequence[Sequence[float]]
    nodes: dict[str, str]  # part id → node name


# ── the preset ───────────────────────────────────────────────────────────────────────


def read_preset(path: str | Path | None) -> dict:
    """A preset file as ``{"id", "mode", "values", "components", "sha256"}``.

    ``{"id": "…", "values": {parameter: value}}`` sets a cartridge, and
    ``{"id": "…", "components": {component: {parameter: value}}}`` sets an assembly's
    components over what the assembly document gives them. A value may be an object with a
    ``value`` and whatever else its author records beside it (a source, a note). With no
    file the preset is ``defaults``: nothing is set."""
    if path is None:
        return {"id": "defaults", "mode": None, "values": {}, "components": {}, "sha256": None}
    raw = Path(path).read_bytes()
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        raise TwinError(f"the preset is not JSON: {exc}") from None
    problems = []
    if not isinstance(doc, dict):
        raise TwinError("the preset is not an object")
    unknown = sorted(set(doc) - {"id", "mode", "values", "components", "notes"})
    if unknown:
        problems.append(f"the preset has fields this command does not read: {', '.join(unknown)}")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", str(doc.get("id", ""))):
        problems.append("the preset's id must be lower-case words joined by hyphens")

    def plain(values: object, where: str) -> dict:
        if not isinstance(values, dict):
            problems.append(f"{where} must be an object of parameter → value")
            return {}
        return {k: v["value"] if isinstance(v, dict) and "value" in v else v
                for k, v in values.items()}

    values = plain(doc.get("values", {}), "values")
    components = doc.get("components", {})
    if not isinstance(components, dict):
        problems.append("components must be an object of component → its values")
        components = {}
    components = {c: plain(v, f"components.{c}") for c, v in components.items()}
    if problems:
        raise TwinError(problems)
    return {"id": doc["id"], "mode": doc.get("mode"), "values": values,
            "components": components, "sha256": hashlib.sha256(raw).hexdigest()}


# ── rendering ────────────────────────────────────────────────────────────────────────


def _shape(directory: Path, manifest: dict, mode: dict, part: str, values: dict):
    """One part's solid, from the mode's CadQuery script or its graph, through the sandbox
    and the B-Rep gate that ``check --render`` uses. Raises TwinError."""
    from ..assembly.collision import _to_shape
    from ..geometry import _brep_problems, _exec_cartridge, mode_sources
    from ..graph_render import graph_script_path, wrapper_for

    sources = dict(reversed(mode_sources(mode)))
    params = {**values, "target_part": part}
    try:
        if "cadquery" in sources:
            script = str(directory / sources["cadquery"])
        elif "graph" in sources:
            plan = wrapper_for(directory / sources["graph"], manifest)
            if plan is None:
                script = graph_script_path(directory / sources["graph"], manifest)
            elif plan.language == "openscad":
                raise TwinError("its graph wraps an OpenSCAD source, which gives no solid")
            else:
                script, params = str(directory / plan.source), plan.script_params(params)
        else:
            raise TwinError("the mode has no CadQuery source and no graph to render")
        result = _exec_cartridge(script, params)
        shape = _to_shape(result) if result is not None else None
        if shape is None:
            raise TwinError("it rendered no solid")
        problems = _brep_problems(result)
        if problems:
            raise TwinError(problems)
    except TwinError as exc:
        raise TwinError([f"part '{part}': {p}" for p in exc.problems]) from None
    except Exception as exc:  # a cartridge raising is a reason, never a crash
        raise TwinError(f"part '{part}' raised {type(exc).__name__}: {exc}") from None
    return shape


def _absent_parts(manifest: dict, values: dict) -> set[str]:
    """The parts a declaration says do not exist at this point."""
    from .. import device

    readable = env(scope(manifest), values)
    blocks = [b for b in (manifest.get("instrument"), manifest.get("device"))
              if isinstance(b, dict)]
    absent = {e["part"] for b in blocks for e in structure_entries(b)
              if not present(e, readable)}
    return absent | {c["part"] for c in device.resolve(manifest, values) if not c["present"]}


def _constraint_findings(manifest: dict, values: dict, who: str) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    for severity, message in broken_constraints(manifest, values):
        (warnings if severity == "warning" else errors).append(f"{who}constraint {message}")
    return errors, warnings


# ── a cartridge, or an assembly ──────────────────────────────────────────────────────


def _read_json(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TwinError(f"cannot read {path.name}: {exc}") from None
    if not isinstance(doc, dict):
        raise TwinError(f"{path.name} is not an object")
    return doc


def _from_cartridge(directory: Path, preset: dict):
    manifest = _read_json(directory / "project.json")
    slug = (manifest.get("project") or {}).get("slug") or directory.name
    if preset["components"]:
        raise TwinError("the preset sets components, and this is a cartridge; use `values`")
    modes = {m["id"]: m for m in manifest.get("modes") or []}
    mode = modes.get(preset["mode"]) if preset["mode"] else next(iter(modes.values()), None)
    if mode is None:
        raise TwinError(f"cartridge '{slug}' has no mode {preset['mode']!r} (modes: "
                        f"{', '.join(modes) or 'none'})")
    problems = parameter_value_problems(manifest.get("parameters"), preset["values"])
    if problems:
        raise TwinError(problems)
    values = resolve_parameters(manifest, preset["values"])
    errors, warnings = _constraint_findings(manifest, values, "")
    if errors:
        raise TwinError(errors)
    absent = _absent_parts(manifest, values)
    nodes = [
        _Node(part, _shape(directory, manifest, mode, part, values), _IDENTITY,
              {"type": "cartridge", "slug": slug, "part": part})
        for part in mode["parts"] if part not in absent
    ]
    component = _Component(None, manifest, directory, values, _IDENTITY,
                           {n.name: n.name for n in nodes})
    return slug, nodes, [component], {}, warnings, {"mode": mode["id"]}


def _from_assembly(path: Path, preset: dict, commons: Path | None,
                   standard_parts: Sequence[Path]):
    from ..assembly.collision import _envelope_shape
    from ..assembly.resolvers import CompositeResolver
    from ..assembly.validate import validate_assembly

    doc = copy.deepcopy(_read_json(path))
    if preset["values"] or preset["mode"]:
        raise TwinError("the preset sets values, and this is an assembly; use `components`")
    listed = {c.get("id"): c for c in doc.get("components") or [] if isinstance(c, dict)}
    unknown = sorted(set(preset["components"]) - set(listed))
    if unknown:
        raise TwinError(f"the preset names components the assembly lacks: {', '.join(unknown)}")
    for cid, values in preset["components"].items():
        source = listed[cid]["source"]
        source["parameters"] = {**(source.get("parameters") or {}), **values}

    report = validate_assembly(
        doc, CompositeResolver.for_directories(commons, list(standard_parts)),
        collision=True, pose_samples=0)
    if report.errors:
        raise TwinError([str(f) for f in report.errors])
    warnings = [str(f) for f in report.warnings]

    nodes, components, problems = [], [], []
    for cid, resolved in report.components.items():
        matrix, geometry = report.placements[cid], resolved.geometry
        source = listed[cid]["source"]
        if resolved.source_type == "cartridge":
            directory = Path(geometry["dir"])
            manifest = _read_json(directory / "project.json")
            values = dict(geometry["parameters"])
            errors, warned = _constraint_findings(manifest, values, f"{cid}: ")
            problems += errors
            warnings += warned
            if errors:
                continue
            absent = _absent_parts(manifest, values)
            parts = [p for p in geometry["parts"] if p not in absent]
            names = {p: cid if len(parts) == 1 else f"{cid}__{p}" for p in parts}
            for part, name in names.items():
                try:
                    shape = _shape(directory, manifest, geometry["mode"], part, values)
                except TwinError as exc:
                    problems += [f"{cid}: {p}" for p in exc.problems]
                    continue
                nodes.append(_Node(name, shape, matrix, {
                    "type": "cartridge", "slug": source["slug"], "part": part}))
            components.append(_Component(cid, manifest, directory, values, matrix, names))
        elif geometry is None:
            problems.append(f"{cid}: {resolved.label} has no envelope, so nothing can draw it")
        else:
            what = ({"type": "standard", "key": source["key"]}
                    if resolved.source_type == "standard"
                    else {"type": "external", "name": source["name"]})
            nodes.append(_Node(cid, _envelope_shape(geometry["solids"]), matrix, what))
    if problems:
        raise TwinError(problems)

    mated = {}
    for mate in doc["mates"]:
        for here, there in ((mate["a"], mate["b"]), (mate["b"], mate["a"])):
            mated[(here["component"], here["interface"])] = there["component"]
    catalogue = {listed[c]["source"]["key"]: r.details["catalog_sha256"]
                 for c, r in report.components.items() if r.source_type == "standard"}
    identities = {
        "assembly_digest": report.digest,
        "standard_parts": [{"key": k, "catalog_sha256": v} for k, v in sorted(catalogue.items())],
    }
    return doc["slug"], nodes, components, mated, warnings, identities


# ── what is played ───────────────────────────────────────────────────────────────────


def _rounded(values) -> list[float]:
    return [round(float(v), _DIGITS) + 0.0 for v in values]


def _movement(movement: dict, matrix) -> dict:
    """The movement in the twin's frame: always a ``mode``, and directions as vectors."""
    if "axis" in movement:
        index, sign = axis(movement["axis"])
        local = [float(sign) if i == index else 0.0 for i in range(3)]
        return {"mode": "travel", "direction": _rounded(transforms.apply_vector(matrix, local)),
                "depth": movement["depth"]}
    if movement["mode"] == "hinge":
        return {"mode": "hinge",
                "origin": _rounded(transforms.apply_point(matrix, movement["origin"])),
                "direction": _rounded(transforms.apply_vector(matrix, movement["direction"])),
                "depth": movement["depth"]}
    return {"mode": movement["mode"]}


def _playables(components: list[_Component], mated: dict, names: set[str]) -> list[dict]:
    """Every present playable in the twin's frame, strings with the place of every fret."""
    found, lines, problems = [], [], []
    for comp in components:
        who = f"{comp.id}: " if comp.id else ""
        # The whole declaration, and then this very point: a preset may name one that `check`,
        # which visits the cartridge's own presets, never saw.
        wrong = instrument.manifest_rules(comp.manifest)[0]
        wrong = wrong or instrument.point_problems(comp.manifest, comp.values)
        if wrong:
            problems += [f"{who}{p}" for p in wrong]
            continue
        for entry in instrument.resolve(comp.manifest, comp.values):
            interface = entry["contact"].get("interface")
            node = mated.get((comp.id, interface)) or comp.nodes.get(entry["part"])
            if node is None or node not in names:
                problems.append(f"{who}playable '{entry['id']}' is on part '{entry['part']}', "
                                "which is not a node of the model")
                continue
            origin = transforms.apply_point(comp.matrix, entry["contact"]["origin"])
            out = {"id": entry["id"], "node": node, "role": entry["role"]}
            if comp.id:
                out["component"] = comp.id
            if "label" in entry:
                out["label"] = entry["label"]
            if "sound" in entry:
                out["sound"] = entry["sound"]
            out["movement"] = _movement(entry["movement"], comp.matrix)
            out["contact"] = {
                "origin": _rounded(origin),
                "normal": _rounded(transforms.apply_vector(
                    comp.matrix, entry["contact"]["normal"])),
            }
            out["played_by"] = entry["played_by"]
            if entry["role"] == "string":
                saddle = transforms.apply_point(comp.matrix, entry["saddle"])
                along = transforms.apply_vector(comp.matrix, entry["toward_saddle"])
                out["saddle"] = _rounded(saddle)
                lines.append((out, origin, saddle, along))
            found.append((out, origin))
    for string, nut, saddle, along in lines:
        string["frets"], wrong = _frets(string, nut, saddle, along, found)
        problems += wrong
    if problems:
        raise TwinError(problems)
    return [entry for entry, _origin in found]


def _frets(string: dict, nut, saddle, along, found) -> tuple[list[dict], list[str]]:
    """Where a string crosses each fret, and every fret that is not where the law puts it
    for THIS string: a fingerboard of another scale length, or one that is out of place."""
    scale = string["sound"]["scale_length"]
    length = math.dist(nut, saddle)
    frets, problems = [], []
    start = string["sound"].get("nut_fret", 0)
    if start and not any(e["role"] == "fret" and e["sound"]["index"] == start for e, _ in found):
        problems.append(f"string '{string['id']}' starts at missing board fret {start}")
    for entry, origin in found:
        if entry["role"] != "fret":
            continue
        # Validate the entire board. Negative distances are behind this nut.
        index = entry["sound"]["index"] - start
        expected = instrument.fret_distance(scale, index)
        actual = sum((o - n) * a for o, n, a in zip(origin, nut, along, strict=True))
        if abs(actual - expected) > instrument.LAW_TOLERANCE_MM:
            problems.append(
                f"fret '{entry['id']}' sits {actual:.4f} mm from the nut of string "
                f"'{string['id']}', and {string['sound']['law']} puts fret {index} at "
                f"{expected:.4f} mm for its scale length of {scale:g} mm")
        if index <= 0:
            continue
        ratio = instrument.string_length_ratio(index)
        frets.append({
            "fret": entry["id"], "index": index,
            "note": string["sound"]["open_note"] + index,
            "distance": round(length * ratio, _DIGITS),
            "point": _rounded(n + (s - n) * ratio for n, s in zip(nut, saddle, strict=True)),
        })
    return sorted(frets, key=lambda f: f["index"]), problems


def _string_nodes(playables: list[dict], nodes: list[_Node]) -> list[str]:
    """A bought string must be drawn along its line: both its ends lie on its node."""
    from ..assembly.collision import _placed

    by_name = {n.name: n for n in nodes}
    problems = []
    for entry in playables:
        node = by_name[entry["node"]]
        if entry["role"] != "string" or node.source["type"] == "cartridge":
            continue
        box = _placed(node.shape, node.matrix).BoundingBox()
        low, high = (box.xmin, box.ymin, box.zmin), (box.xmax, box.ymax, box.zmax)
        for what, point in (("nut", entry["contact"]["origin"]), ("saddle", entry["saddle"])):
            gap = math.sqrt(sum(max(a - p, p - b, 0.0) ** 2
                                for a, p, b in zip(low, point, high, strict=True)))
            if gap > instrument.CONTACT_MM:
                problems.append(f"string '{entry['id']}' is drawn by '{node.name}', which ends "
                                f"{gap:.2f} mm short of its {what} end")
    return problems


# ── provenance ───────────────────────────────────────────────────────────────────────


def _git(directory: Path, *args: str) -> str | None:
    try:
        run = subprocess.run(["git", "-C", str(directory), *args], capture_output=True,
                             text=True, check=False, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return run.stdout.strip() if run.returncode == 0 else None


def _repository(directory: Path) -> dict:
    """The checkout a source was read from. ``commit`` is null outside a git checkout, and
    ``clean`` is false when the files built from are not the ones that commit holds, and null
    when git could not say."""
    commit = _git(directory, "rev-parse", "HEAD")
    url = _git(directory, "remote", "get-url", "origin")
    if url:
        url = re.sub(r"^(https?://)[^/]*@", r"\1", url)  # never a credential
        url = re.sub(r"^(?:ssh://)?git@([^:/]+)[:/]", r"https://\1/", url).removesuffix(".git")
        if not url.startswith("https://"):
            url = None  # a path on someone's machine names no repository
    changes = None if commit is None else _git(directory, "status", "--porcelain", "--", ".")
    return {"repository": url, "commit": commit, "clean": None if changes is None else not changes}


def _version(package: str) -> str | None:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def _is_measured(comp: _Component) -> bool:
    """Whether the cartridge says a unit of exactly this size has been built and measured."""
    measured = (comp.manifest.get("instrument") or {}).get("measured")
    if measured is None:
        return False
    built = resolve_parameters(comp.manifest, preset_values(comp.manifest)[measured["preset"]])
    return built == comp.values


def _provenance(source: Path, slug: str, preset: dict, components: list[_Component],
                identities: dict, tolerance: float, angular: float) -> dict:
    cartridges, seen = [], set()
    for comp in components:
        project = comp.manifest.get("project") or {}
        name = project.get("slug") or comp.directory.name
        if name in seen:
            if not _is_measured(comp):  # two sizes of one cartridge: both must be measured
                next(c for c in cartridges if c["slug"] == name)["status"] = UNMEASURED
            continue
        seen.add(name)
        cartridges.append({
            "slug": name, "version": project.get("version"),
            "licence": (comp.manifest.get("hyperobject") or {}).get("commons_license")
            or (project.get("attribution") or {}).get("license"),
            **_repository(comp.directory),
            "tree_sha256": tree_sha256(comp.directory),
            "status": "measured" if _is_measured(comp) else UNMEASURED,
        })
    here = Path(__file__).resolve().parent
    measured = bool(cartridges) and all(c["status"] == "measured" for c in cartridges)
    return {
        "contract": CONTRACT,
        "source": {"type": "assembly" if source.is_file() else "cartridge", "slug": slug,
                   **_repository(source.parent if source.is_file() else source)},
        "cartridges": cartridges,
        **identities,
        "preset": {"id": preset["id"], "sha256": preset["sha256"]},
        "status": "measured" if measured else UNMEASURED,
        "tessellation": {"tolerance_mm": tolerance, "angular_tolerance_rad": angular},
        "tools": {
            "hyperobjects_spec": _version("hyperobjects-spec"),
            "python": platform.python_version(),
            "cadquery": _version("cadquery"),
            "ocp": _version("cadquery-ocp"),
            "sha256": {f"y4d_spec/twin/{p.name}": hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in sorted(here.glob("*.py"))},
        },
    }


# ── the build ────────────────────────────────────────────────────────────────────────


def _analysis_mesh(shape, tolerance: float, angular: float):
    """Mesh a copy in physical units. CadQuery otherwise scales deflection by edge size."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh

    copy = shape.copy(mesh=False)
    mesher = BRepMesh_IncrementalMesh(copy.wrapped, tolerance, False, angular, False)
    if not mesher.IsDone():
        raise TwinError("absolute tessellation failed")
    return copy


def _model(slug: str, nodes: list[_Node], tolerance: float, angular: float, *,
           analysis: bool = False) -> tuple[bytes, dict]:
    """Export each solid in its own frame with OCCT, then pack the nodes into their places."""
    import cadquery as cq

    names = [n.name for n in nodes]
    if len(set(names)) != len(names):
        raise TwinError("two parts of the model have one name")
    # CadQuery wants every name in an assembly to be unique, its root's included, and a
    # cartridge may well be named after its only part. `pack` gives the root its real name.
    assembly = cq.Assembly(name=_EXPORT_ROOT)
    for node in nodes:
        shape = _analysis_mesh(node.shape, tolerance, angular) if analysis else node.shape
        assembly.add(shape, name=node.name)
    with tempfile.TemporaryDirectory(prefix="twin-") as tmp:
        raw = Path(tmp) / "raw.glb"
        # All analysis shapes are already tessellated. A coarse reuse threshold avoids
        # a second, relative triangulation of faces slightly above the target deflection.
        assembly.export(str(raw), exportType="GLTF",
                        tolerance=max(1.0, tolerance) if analysis else tolerance,
                        angularTolerance=angular)
        try:
            return glb.pack(raw.read_bytes(), _EXPORT_ROOT, slug,
                            {n.name: n.matrix for n in nodes}, floating=analysis)
        except glb.GlbError as exc:
            raise TwinError(str(exc)) from None


def build(source: str | Path, preset: str | Path | None = None, *,
          commons: str | Path | None = None, standard_parts: Sequence[str | Path] = (),
          tolerance: float = TOLERANCE_MM, angular_tolerance: float = ANGULAR_TOLERANCE_RAD,
          analysis: bool = False) -> TwinPack:
    """Build a twin pack in memory. ``source`` is a cartridge directory or an
    ``assembly.json``. Raises :class:`TwinError` with every reason it refused, and
    ``GeometryUnavailable`` without the geometry extra."""
    from ..geometry import _require_geometry

    _require_geometry()
    if not all(math.isfinite(v) and v > 0 for v in (tolerance, angular_tolerance)):
        raise TwinError("mesh tolerances must be finite and positive")
    source, read = Path(source), read_preset(preset)
    if source.is_dir():
        slug, nodes, components, mated, warnings, identities = _from_cartridge(source, read)
    else:
        slug, nodes, components, mated, warnings, identities = _from_assembly(
            source, read, Path(commons) if commons else None, [Path(p) for p in standard_parts])
    playables = _playables(components, mated, {n.name for n in nodes})
    problems = _string_nodes(playables, nodes)
    if problems:
        raise TwinError(problems)

    model, counts = _model(slug, nodes, tolerance, angular_tolerance, analysis=analysis)
    missing = sorted({n.name for n in nodes} - set(glb.node_names(model)))
    if missing:
        raise TwinError(f"the model has no node named {', '.join(missing)}")

    provenance = _provenance(source, slug, read, components, identities, tolerance,
                             angular_tolerance)
    if analysis:
        provenance["tessellation"].update(profile="analysis", position="float32",
                                          normal="float32", relative=False)
    stem = f"{slug}.{read['id']}"
    digest = hashlib.sha256(model).hexdigest()
    twin = {
        "contract": CONTRACT, "slug": slug, "preset": read["id"], "units": "mm",
        "status": provenance["status"],
        "model": {"file": f"{stem}.glb", "sha256": digest},
        "nodes": [{"name": n.name, "source": n.source} for n in nodes],
        "playables": playables,
    }
    from jsonschema import Draft202012Validator

    wrong = [f"{'/'.join(map(str, e.absolute_path))}: {e.message}"
             for e in Draft202012Validator(load_schema(SCHEMA)).iter_errors(twin)]
    if wrong:
        raise TwinError([f"the twin does not match its own contract: {w}" for w in wrong])
    provenance["model"] = {"file": f"{stem}.glb", "sha256": digest, **counts["summary"]}
    provenance["warnings"] = warnings
    return TwinPack(slug, read["id"], model, twin, provenance, counts, warnings)


def _text(doc: Mapping) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def write(pack: TwinPack, out: str | Path) -> list[Path]:
    """Write the three files of a pack into ``out`` and return their paths. One directory holds
    one pack: another one's ``PROVENANCE.json`` is never overwritten."""
    out = Path(out)
    existing = out / "PROVENANCE.json"
    if existing.exists():
        try:
            held = json.loads(existing.read_text(encoding="utf-8"))["model"]["file"]
        except (OSError, ValueError, KeyError, TypeError):
            held = None
        if held != f"{pack.stem}.glb":
            raise TwinError(f"{out} holds the provenance of another pack ({held or 'unreadable'}); "
                            "give each pack a directory of its own")
    out.mkdir(parents=True, exist_ok=True)
    twin = _text(pack.twin)
    provenance = {**pack.provenance, "twin": {
        "file": f"{pack.stem}.twin.json", "sha256": hashlib.sha256(twin.encode()).hexdigest()}}
    paths = [out / f"{pack.stem}.glb", out / f"{pack.stem}.twin.json", out / "PROVENANCE.json"]
    paths[0].write_bytes(pack.model)
    paths[1].write_text(twin, encoding="utf-8")
    paths[2].write_text(_text(provenance), encoding="utf-8")
    return paths
