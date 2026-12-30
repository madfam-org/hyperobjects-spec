"""`y4d-spec twin build <cartridge or assembly.json> [--preset FILE] --out DIR`.

Writes `<slug>.<preset>.glb`, `<slug>.<preset>.twin.json` and `PROVENANCE.json`, and prints
what they hold. Exit 0 when the pack was written, 1 when it was refused (every reason is
printed and nothing is written), 2 when an input does not exist or CadQuery is missing."""

from __future__ import annotations

from pathlib import Path

__all__ = ["add_twin_parser"]


def _cmd_build(args) -> int:
    from ..geometry import GeometryUnavailable
    from . import ANGULAR_TOLERANCE_RAD, TOLERANCE_MM, TwinError, build, write

    inputs = [args.source, *([args.preset] if args.preset else []),
              *([args.commons] if args.commons else []), *(args.standard_parts or [])]
    for path in inputs:
        if not Path(path).exists():
            print(f"  ERROR {path}: does not exist")
            return 2
    try:
        pack = build(args.source, args.preset, commons=args.commons,
                     standard_parts=args.standard_parts or _bundled_parts(),
                     tolerance=args.tolerance if args.tolerance is not None else TOLERANCE_MM,
                     angular_tolerance=(args.angular_tolerance if args.angular_tolerance is not None
                                        else ANGULAR_TOLERANCE_RAD),
                     analysis=args.analysis)
        written = write(pack, args.out)
    except GeometryUnavailable as exc:
        print(f"  ERROR {exc}")
        return 2
    except TwinError as exc:
        for problem in exc.problems:
            print(f"  REFUSED {problem}")
        print(f"y4d-spec twin build: {Path(args.source).name} refused, nothing written")
        return 1
    for warning in pack.warnings:
        print(f"  warn {warning}")
    for path in written:
        print(f"  wrote {path}")
    s = pack.counts["summary"]
    strings = [p for p in pack.twin["playables"] if p["role"] == "string"]
    print(f"y4d-spec twin build: {pack.stem} parts={s['parts']} meshes={s['meshes']} "
          f"triangles={s['triangles']} bytes={s['bytes']} "
          f"playables={len(pack.twin['playables'])} strings={len(strings)} "
          f"status={pack.twin['status']}")
    return 0


def _bundled_parts() -> list[Path]:
    """The catalogue this package ships, when no `--standard-parts` is given."""
    import hyperobjects_standard_parts as catalogue

    return [Path(catalogue.__file__).resolve().parent / "parts"]


def add_twin_parser(sub) -> None:
    twin = sub.add_parser("twin", help="build a twin pack: a model with named nodes, and the "
                          "data to play it (docs/TWIN_PACKS.md)")
    verbs = twin.add_subparsers(dest="twin_cmd", required=True)
    b = verbs.add_parser("build", help="render a cartridge or an assembly at a preset into "
                         "one glb, its twin.json and its PROVENANCE.json")
    b.add_argument("source", help="a cartridge directory, or an assembly.json")
    b.add_argument("--preset", metavar="FILE", help="a preset file (default: the source's own "
                   "defaults, named 'defaults')")
    b.add_argument("--out", required=True, metavar="DIR", help="where the three files go")
    b.add_argument("--commons", metavar="DIR", help="the commons checkout an assembly's "
                   "cartridges are read from")
    b.add_argument("--standard-parts", action="append", metavar="DIR", help="a catalogue of "
                   "standard parts; repeatable, tried in order (default: the bundled one)")
    b.add_argument("--tolerance", type=float, metavar="MM",
                   help="largest chord error of a curved face (default 0.2)")
    b.add_argument("--angular-tolerance", type=float, metavar="RAD",
                   help="largest angle between two facets (default 0.5)")
    b.add_argument("--analysis", action="store_true", help="mesh with absolute chord "
                   "deflection in mm and retain 32-bit positions and normals")
    b.set_defaults(func=_cmd_build)
