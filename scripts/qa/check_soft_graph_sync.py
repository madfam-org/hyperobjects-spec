#!/usr/bin/env python3
"""Soft graph-engine drift guard: the vendored garment engine must match its lock.

The mirror of ``check_graph_sync.py`` for garments. The canonical source is Fashion Cabinet;
``src/fc_spec/graph/`` holds a byte-identical copy, so that a verdict here is about the program
the platform would run. An edit here, or a copy left stale, fails.

    python scripts/qa/check_soft_graph_sync.py            # verify (CI)
    python scripts/qa/check_soft_graph_sync.py --update   # re-pin after copying again
    python scripts/qa/check_soft_graph_sync.py --platform ../fashion-cabinet   # and compare
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "fc_spec" / "graph"
LOCK = "graph.lock.json"
CANONICAL = {
    "graph_engine.py": "apps/api/services/engine/graph_engine.py",
    "graph-node-catalog.json": "packages/schemas/graph-node-catalog.json",
}


def _hashes(paths: dict[str, Path]) -> dict[str, str]:
    return {n: hashlib.sha256(p.read_bytes()).hexdigest() for n, p in paths.items() if p.is_file()}


def problems(package: Path = PACKAGE, platform: Path | None = None) -> list[str]:
    if not (package / LOCK).is_file():
        return [f"{LOCK} is missing (run with --update to create it)"]
    locked = json.loads((package / LOCK).read_text(encoding="utf-8")).get("hashes", {})
    here = _hashes({name: package / name for name in CANONICAL})
    out = [f"{name}: does not match the lock; copy it from Fashion Cabinet's {path} and re-pin"
           for name, path in CANONICAL.items()
           if name not in here or here[name] != locked.get(name)]
    if platform is not None:
        theirs = _hashes({name: platform / path for name, path in CANONICAL.items()})
        out += [f"{name}: Fashion Cabinet's {path} is another version"
                for name, path in CANONICAL.items() if theirs.get(name) != here.get(name)]
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--update", action="store_true", help="re-pin the copies as they are")
    parser.add_argument("--platform", type=Path, help="also compare with this checkout")
    args = parser.parse_args()
    if args.update:
        hashes = _hashes({name: PACKAGE / name for name in CANONICAL})
        (PACKAGE / LOCK).write_text(json.dumps({
            "_comment": "sha256 of the vendored Fashion Cabinet graph engine and its node "
                        "catalogue. Re-pin only after copying them again; see VENDORED.md.",
            "canonical_repo": "madfam-org/fashion-cabinet",
            "canonical_paths": CANONICAL,
            "hashes": hashes,
        }, indent=2) + "\n", encoding="utf-8")
        print(f"check_soft_graph_sync: re-pinned {len(hashes)} files")
        return 0
    found = problems(platform=args.platform)
    for problem in found:
        print(f"  FAIL {problem}")
    print(f"check_soft_graph_sync: guarded={len(CANONICAL)} problems={len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
