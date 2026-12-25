# Soft graphs: where the conversion stands

Where to continue if the work stops. How it works is in [SOFT_GRAPHS.md](SOFT_GRAPHS.md).

- Done: the pack, the converter, the proof, tests. All 538 cartridges have been run.
- Graphs that pass the full proof go into `soft-hyperobjects`, branch
  `feat/native-graphs-soft`: `<slug>/main.graph.json`, and `"graph_file"` in each mode.
- To rerun: `soft-convert <soft-hyperobjects> --jobs 4 --limit 400 --out DIR --report FILE`,
  with `fc` importable. One JSON row per cartridge; only `"status": "equal"` may be installed.

What is left, and what it needs:

| Reason | Needs |
|---|---|
| `idle: <setting>` (about 45) | A person: the script never uses a setting its manifest offers. Use it, remove it, or declare it `intentionally_unused`. |
| The points of a flattened curve (about 6) | A node for "where a curve crosses a height" or similar. |
| More than 500 nodes, or 256 formulas | A shared node for a row of marks around a rectangle, or a repeat node. |
| `graph_census.default_packs()` lists only the solid pack | One line: `"soft": SOFT_PACK`. Until then the census shows these graphs as unmeasured. |
