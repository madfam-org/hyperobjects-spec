"""Offline sound-commons tooling. Never write into a geometry pack."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hyperobjects_schemas.generator_output import canonical_json

from . import build_bank, catalog, voice_for
from .render import render_wav


def _write(path: Path, content: bytes, pack: Path) -> None:
    if path.resolve().is_relative_to(pack.resolve()):
        raise ValueError("write outside the immutable twin pack")
    # Never truncate an existing file, including a symlink or a hard link to an input.
    with path.open("xb") as output:
        output.write(content)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ho-sound", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for action, help_text in (
        ("check", "validate one cartridge or a whole commons"),
        ("build", "compile a sound bank alongside a twin"),
        ("verify", "compare a bank byte for byte with a fresh compilation"),
        ("render", "audition one target as 48 kHz mono WAV"),
    ):
        cmd = commands.add_parser(action, help=help_text)
        cmd.add_argument("root", type=Path, help="cartridge or commons directory")
        if action != "check":
            cmd.add_argument("--reference-hz", type=float, default=440, help="A4, 400–480 Hz")
            cmd.add_argument("--twin", type=Path, required=True, help="twin pack directory")
        if action in ("build", "render"):
            cmd.add_argument("--out", type=Path, required=True, help="new file")
        if action == "verify":
            cmd.add_argument("--bank", type=Path, required=True)
        if action == "render":
            cmd.add_argument("--complex", required=True, help="sound cartridge slug")
            cmd.add_argument("--playable", required=True)
            cmd.add_argument("--fret", help="omit for an open string")
            cmd.add_argument("--velocity", type=float, default=0.8)

    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            sources = catalog(args.root)
            for source in sources:
                print(source["slug"], source["version"], source["excitation"]["role"],
                      source["licence"] or "local draft")
            print(f"cartridges={len(sources)} (no twin checked)")
            return 0

        bank = build_bank(args.root, args.twin, reference_hz=args.reference_hz)
        if args.command == "render":
            voice = voice_for(bank, args.complex, args.playable, args.fret)
            _write(args.out, render_wav(voice, args.velocity), args.twin)
            print(f"simulated: {voice['fundamental_hz']:.3f} Hz, {len(voice['modes'])} modes")
            return 0

        data = canonical_json(bank) + b"\n"
        if args.command == "verify":
            if args.bank.read_bytes() != data:
                raise ValueError("bank differs from this twin and sound catalog")
        else:
            _write(args.out, data, args.twin)
        sounds = bank["complexes"]
        print(f"{args.command}: simulated, geometry={bank['geometry']['status']}, "
              f"complexes={len(sounds)}, voices={sum(len(s['voices']) for s in sounds)}")
    except (ValueError, OverflowError, RecursionError) as exc:
        print(f"ho-sound: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"ho-sound: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
