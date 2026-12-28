# Counting native graphs, and keeping the count honest

> Package `graph_census`: `graph-census` (seconds, no CAD kernel) and `graph-sweep`
> (renders; needs the `[geometry]` extra).

Every hyperobject in the solid, soft and sheet commons is to have a node graph that **makes**
its geometry, not one that only describes it. Three questions follow, and each has a command.

| Question | Command |
| :-- | :-- |
| Which hyperobjects have one, and why do the others not? | `graph-census <commons>…` |
| Can a new one get in without it? | `graph-census <commons> --gate <waiting list>` |
| Does a graph make the same geometry as the script beside it? | `graph-sweep <cartridge>…` |

## 1. The census

The unit is the cartridge: a top-level folder with a `project.json`. A mode is **native** when

1. it names a graph (`graph_file`, or a source that is itself a `.graph.json`);
2. the graph loads: the shared core finds no problem and the kernel's node pack transpiles it,
   which is what a platform does before it shows or renders one;
3. it outputs every part the mode renders;
4. no `script` node feeds those parts;
5. at least two nodes build each part, so one box standing in for a design does not count;
6. every parameter the mode lists drives something, so a frozen picture of the defaults does not
   count. `fn` (OpenSCAD's segments per circle) is exempt: a graph's circles are exact.

| Status | Meaning |
| :-- | :-- |
| `native` | every mode is |
| `partial` | some modes are, or a graph breaks rule 3, 4, 5 or 6 |
| `wrapper` | the only graphs are one `script` node each |
| `none` | no mode names a graph |
| `broken` | a graph is named and does not load |
| `unmeasured` | the manifest cannot be read, so nothing can be said |

The total is always the sum of the six. A manifest inside another cartridge (a vendored copy) is
listed and not counted. `--json FILE` writes every row with its reasons; `--list` prints them all.

For a [sound cartridge](SOUND_COMPLEXES.md), the single render mode is `voice`.
Its frequency components belong to that voice. The census runs the same reader as
`ho-sound check`, including compilation, connectedness and limits on the resulting
parameters. It requires no twin. Use `ho-sound verify` for a particular pairing.

The census validates and transpiles solid and soft graphs without a CAD or drafting
kernel. This is a structural check. Compare solids with their scripts using `graph-sweep`.
For soft patterns use [the soft converter and the drafting kernel](SOFT_GRAPHS.md)
to check piece geometry, seam allowances, marks, cutting instructions and materials.
A missing pack keeps the graph out of the native count. The census also rejects solid
graphs larger than the renderer's file limit, currently 256 KiB of UTF-8 including
whitespace. The limit applies to the saved file.

## 2. The entry gate

A commons commits a **waiting list**, the cartridges with no native graph on the day the gate goes
in (`graph-census . --write-waiting graph-waiting.json`). After that, `--gate graph-waiting.json
--before <the same file on the base branch>` fails when

* a cartridge that is not on the list has no native graph: a new one, or one that lost it;
* a cartridge on the list has one now, so its entry must go;
* an entry names a cartridge that is no longer there;
* the list holds a name the base branch's list does not. It only shrinks.

## 3. The sweep

`y4d-spec check --render --parity` compares a graph with its CadQuery script at the defaults and
the presets. A graph can pass that and be wrong the first time somebody moves a slider. The sweep
also takes every slider at each end, every option, every checkbox flipped, and a seeded set of
random settings. Settings that the cartridge's own `error` constraints refuse are counted and
skipped. A setting where only one side builds is a failure.

The default random sequence depends on the cartridge directory name and the mode.
For an independent second run, use `graph-sweep --seed second <cartridge>`.
Keep that seed, the directory name and the sample count to reproduce a discrepancy.
Defaults, presets, slider ends and choices stay the same across seeds. Random slider
values are rounded to a step and then clamped to the manifest's exact endpoints.
A rounded decimal just beyond a computed bound would otherwise test an illegal value.

Free text gets fixed examples including empty and padded strings, plus a separate
seeded stream for each field. Samples respect `maxlength` up to 64 characters and do
not change the random sequence for other controls. The converter and the sweep use
the same sampler. The graph measures `len(title.strip())`. A script that needs
`len(title)` counts surrounding spaces, so that draft stays on the waiting list.

For a batch, use `graph-sweep --jobs 2 --samples 200 --seed second --log checks.jsonl a b`.
Each parallel worker checks one cartridge before exiting. The log appends one JSON
record per completed cartridge, including the seed and requested sample count. Match
records by slug because workers can finish in either order. An unreadable cartridge
fails the command and the other workers continue.

**Against a CadQuery script** it compares exact solids: volume, area, centre of mass, bounding box,
number of bodies, and the volume that belongs to one side only, to one part in a million.
When subtraction returns a spurious volume for coincident solids, the fallback checks
one-to-one matches of face, edge and vertex measurements within one trillionth of the
bounding-box diagonal. A non-finite volume fails the comparison.

**Against an OpenSCAD script** nothing can be exact, because OpenSCAD's circles are polygons. The
script is rendered at 64 and at 128 segments; every gap to the graph must be at most 1 % and must
fall to a third or less from one to the other. A polygon's error does that. A wrong dimension does
not. Surface area is left out, because OpenSCAD can keep the wall between two bodies that touch.
Set `OPENSCADPATH` to the folder with the libraries the script uses.

**The mesh.** Equal solids are not enough. Where two bodies only touch along a line, OpenSCAD
writes two closed meshes, and the exact solid writes one that is not closed and cannot be printed.
So a graph's STL must also pass the mesh bar of `y4d-spec check --render` wherever its script's
does. When it fails for that reason, look at the script first: a contact with no thickness is
usually a fault in the design.

This is the only comparison an OpenSCAD-only cartridge has: `--parity` does not pair
(openscad, graph).

## 4. Drafting a solid graph

Install the `geometry` extra for NumPy and CadQuery. Run `graph-convert <cartridge>`
to trace a CadQuery script and report the proposed node count without changing files.
For a batch, add `--waiting reasons.json` to record which scripts could not be converted
and why. Check the waiting list even if the process exited successfully.
The converter tries compact JSON if indentation alone would put a graph over the
renderer's file limit. If the compact form is too large, the cartridge stays on the list.

For repeated vertices, a pass that adds multiple points preserves their order within
each pass. If a row formula is too long and the outline fits the polyline limit, the
converter tries one fresh trace with those vertices listed individually. The same
point, expression, node and file limits apply. A loop that leaves the final shape
unresolved must be followed through before an earlier body can be used.

A loop that both cuts and adds material to the same body follows each pass in
order. A later cut can remove an earlier addition. Mixed loops that require
more than 40 passes stay on the waiting list.

Run `graph-convert --write <cartridge>` in a working copy to write the draft to
`<slug>.graph.json` and point the manifest at it. This can replace an existing graph.
The script remains the reference. Inspect the diff, check the census, and sweep the
saved graph against the script with independent seeds before publishing it.

## Checking saved sheet drafts

A sheet cartridge still runs its script. Its manifest has no graph field. Keep the
candidate graphs in a separate directory and check every mode with the same trusted
Pliego checkout. These receipts support review of the tested settings. They do not
change the census, the manifest contract or the Pliego runtime.

Use Python 3.11 or later with this Spec package and its dependencies. Drafting also
requires NumPy. Set `PLIEGO` to a checkout with the kernel, stock cards, sandbox runner
and sheet graph engine. The [Pliego sheet engine](https://github.com/madfam-org/pliego/tree/d024a5bdd2c6a3078ad4db4b45a4d7b6774728fb)
is one compatible revision. Set `SHEET` to a cartridge directory, for example
`tests/fixtures/sheet/valley-fold`. The drafter traces Python directly, so use only
reviewed sources in an isolated offline environment.

```sh
GRAPHS=$(mktemp -d)
python -m graph_convert.sheet.convert "$SHEET" --pliego "$PLIEGO" --out "$GRAPHS" --strict
python -m graph_census.sheet_proof "$SHEET" --pliego "$PLIEGO" --graphs "$GRAPHS" \
  --seed 311033 --seed 719371 --samples 200
```

The first command drafts `<slug>.<mode>.json` for each mode. Strict drafting checks a
small sample and writes the group only after every mode passes. Strict drafting
stops fitting a mode if a successful trace uses an unsupported model feature or
produces different sheet IDs from the declaration. It compares IDs with their
multiplicity, in any order. Refused settings do not trigger this check. Other modes
still run.
Use a fresh directory to avoid retaining earlier files after a failed comparison.
Without `--strict`, drafting continues through unsupported features and can
produce incomplete graphs.

The second command only reads saved files. A missing mode, reported gap, graph-core
error, or mismatch in script, manifest, defaults or declared sheet IDs fails the check.
It transpiles each graph once through Pliego's catalogue and compares both snapshots in
the platform sandbox. The runner stamps the original cartridge slug, mode and active
parameters on both documents, as it does for a platform render. Comparison covers cuts,
folds, joins, sequence, controls, artwork and metadata except the digest. Simultaneous
items compare independently of ordering. Numeric comparisons use the sheet sweep's
existing rounding allowance. Kernel errors, differing warnings and one-sided
refusals fail. For a pair of model `ValueError` refusals, the runner's reasons must
match exactly. Each sweep counts those pairs separately and needs a rendered pair.

Supply two different integer seeds. Each sweep uses defaults, presets, control endpoints
and choices, plus seeded draws. The shared sampler removes duplicate settings. The JSON
Lines receipt gives the requested draw count, distinct random cases, total settings,
rendered pairs, paired refusals and SHA-256 digests. Fewer than 200 requested draws
per seed marks the result as a smoke test. A sweep with no distinct random cases fails.

The command emits a successful row for each mode only after the entire cartridge passes.
A failed cartridge emits one failure row and makes the command exit nonzero. Keep the
receipt with the exact source revisions. Rerun it whenever the graph, script, manifest,
runtime or stock data changes.
