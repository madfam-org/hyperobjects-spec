# Hyperobjects Spec Agent Operating Guide

> Last Updated: 2026-10-18

<!-- MADFAM-AGENTS-CANONICAL v1 -->

This is the canonical instruction file for Claude, Codex, and any other LLM
agent working in this repository. `CLAUDE.md` is kept only as a compatibility
redirect and should not become the source of truth again.

## Required operating doctrine

- Read this file before making repo changes.
- Prefer existing repo conventions, scripts, and docs over introducing new
  patterns.
- Preserve user work and never revert unrelated changes.
- Treat production operations as Enclii-first: use Enclii web, API, or CLI for
  provisioning, deployment, observability, domains, secrets, provider
  operations, scaling, rollback, and remediation.
- Use direct `kubectl`, `helm`, SSH, provider CLIs/APIs, `docker exec`, or
  direct container access only for platform bootstrap or documented break-glass
  emergencies when Enclii is unavailable or lacks an implemented adapter.
- Record any missing Enclii adapter gap instead of normalizing raw production
  access in docs or runbooks.

## Repo entrypoints

- `README.md`
- `docs/`
- `.github/workflows/`

## LLM context files

- `llms.txt` is the compact context index.
- `llms-full.txt` is the durable full-context map and operating contract.
- `AGENTS.md` is canonical for agent instructions.
- `CLAUDE.md` redirects here for Claude compatibility.

## Maintenance

Regenerate or repair these files with
`internal-devops/scripts/sync-agent-docs.py` from the labspace ecosystem.

---

## Repo boundary — this repository is PUBLIC

`hyperobjects-spec` is a public, Apache-2.0 package that third parties install to
check a cartridge. The MADFAM repo-boundary contract applies with no exceptions:
**no secrets, no credentials, no internal hostnames or IPs, no client names, no
private-repo paths, and no operational runbook content.** Every rule cites a
*public* yantra4d/fashion-cabinet source; if a rule's justification can only be
stated by naming something internal, the rule does not belong here.

The commons rulings this package encodes (G27, G31, G33, G38, G39) are recorded
in the internal `repo-boundary contract` register alongside the coordination
runbooks. Cite the **ruling id and its public effect** here — never the runbook.

## What this repo is

The **keystone** of the MADFAM hyperobjects commons: the conformance bar for a
cartridge, as an installable package, with no platform checkout. Two commons
consume it — [yantra4d](https://github.com/madfam-org/yantra4d) (solid) and
[fashion-cabinet](https://github.com/madfam-org/fashion-cabinet) (soft) — and
both pin it **by SHA**. A change here reaches their CI on the next repin, so
treat every rule as a fleet-wide change. A third commons, the sheet one
(`sheet-hyperobjects`, the Pliego platform), is checked by `pliego-spec`; it held no
cartridge when its kernel landed (2026-10-10) and will pin this package the same way.

`README.md` is the human document and stays authoritative on *why* each gate
exists. This file is the operating summary an agent needs before it edits a
cartridge or this package.

## Reading `y4d-spec check` output

Three tiers, and they are not interchangeable:

| Tier | Exit code | Means |
|---|---|---|
| `FAIL` | 1 | a conformance failure — the cartridge does not meet the bar |
| `note` | 0 | true, worth saying, not a failure (printability, an unresolved include, a placement offset, an exemption) |
| `skip` | 0 | **not verified** — a target nothing judged (e.g. no OpenSCAD binary) |

A skip is never a pass. The summary line separates them deliberately:

```
y4d-spec check: cartridges=1 failures=0 notes=1 geometry=verified renders=5 presets=2 skipped=0
```

- `geometry=NOT verified` — the run had no `--render`. It proved nothing about
  meshes; do not report it as a geometry pass.
- `renders=` counts meshes actually judged; `skipped=` counts the rest.
- With `--parity` a second clause is appended:

```
parity=N/M ok, warn=K, exempt=E, placement=P, failures=J
```

`N + K + E + J = M`. `placement=P` is a **subset of `N`**, not a fifth bucket —
those pairs agreed; `P` says how many owe that agreement to nothing but a
re-centring. An exemption is counted in `E` rather than removed from `M`, so a
manifest cannot shrink the denominator to look cleaner.

- With `--render` and at least one interface `frame`, a frame-gate clause is
  appended (ASM-1 §8, `y4d_spec.frame_gate`):

```
frames=P/M ok, unverified=U, failures=F
```

`P + U + F = M`, one per (framed interface, parameter point). `unverified` is a
`geometry_type` with no frame rule, or a part nothing here could render: a note,
never a pass. A manifest without frames prints no `frames=` clause and renders
nothing extra. A planar verdict states the face-search radius it used (15 mm,
widened ×1.5 up to the part's half-diagonal; `search_radius_mm`).

A manifest that uses frame grammar v1.1 (`let`, trig, rounding, comparisons, `iif`,
slider size keys) prints one `frame grammar:` note naming the features and the
minimum keystone (0.4.0). An older pin fails those manifests on the features
themselves, so a commons repins before it merges its first v1.1 cartridge
(docs/ASSEMBLIES.md, "Forward compatibility").

When a checked cartridge ships a LICENSE, a licence-body clause is appended
(`hyperobjects_licenses`, note-first):

```
licence-body: files=N canonical=C notices=S mismatched=M unjudged=U
```

`C + S + M + U = N`. A mismatched body is a note, never a failure, until its flip
condition is met (CHANGELOG). The texts in `src/hyperobjects_licenses/texts/` are
**vendored** from SPDX license-list-data and sha256-locked, so never hand-edit them. A
spelling that legitimately differs from SPDX goes in `DOCUMENTED_VARIANTS`, with a test.

With `Y4D_SPEC_MESH_ORACLE=both` (`y4d_spec.mesh_oracle`), every judged mesh is measured
by trimesh **and** geom-core. The verdict is still trimesh's; a disagreement is a note:

```
note thimble: oracle-parity: (default, thimble, cadquery): trimesh and geom-core disagree
  — bodies trimesh=2 geom-core=1; the verdict used trimesh (Y4D_SPEC_MESH_ORACLE=both), a
  note until the parity pass is written down
```

→ watertight and body count are compared exactly, the signed volume within 1e-6
relative. A body-count disagreement is usually definitional: trimesh joins faces that
share an edge, geom-core faces that share a vertex, so solids touching at one corner
count differently. A note, never a failure, and `--render` prints a `mesh oracle:` line
whenever the selection is not the default. An unknown value, or `geomcore`/`both` with
geom-core not importable, is exit `2`, never a quiet fall back to trimesh. Install
geom-core with `scripts/qa/install_geom_core.sh` (the `geometry-core` extra is empty:
pip extras cannot point at the release URL). Do not flip the default before the
whole-commons parity is written down (CHANGELOG, "oracle-parity").

Under `--render` the **mesh gate** (`y4d_spec.mesh_gate`, owner rulings M4–M7,
2026-11-22) appends one more clause, always:

```
mesh-gate[report-only]: manifold=0 zero-area=0 duplicate-faces=0 chord-error=C segments=S exempt=E size=Z facet-lint=L
```

→ every number but `exempt` counts CARTRIDGES that would fail that check. Step 1 of the
rollout is report-only: each finding is a `mesh-gate <check>:` note, and becomes a failure
only for the checks named in `--mesh-strict` / `Y4D_SPEC_MESH_STRICT` (`[strict=…]`). Do
not flip a check to strict in a commons or platform lane as part of an unrelated change:
steps 2–4 (fix or opt out, block on pull requests, block nightly) are separate, ruled
steps. Never add a sliver-share check. The opt-out is `{"enabled": false, "reason": …}`
at `verification.stages.geometry.checks.mesh_resolution` (the cartridge), replaced whole
by `"geometry.mesh_resolution"` in a mode's `overrides` or a part's `part_overrides`. It
switches off `chord-error` and `segments` only, and needs its reason.

New rules land as notes first. A rule that fires on healthy cartridges is not
strict, it is wrong; nothing becomes a failure until its false-positive analysis
against the whole commons is written down (see `rules.py` for the killed ones).

## Reading a parity line

Four gates run per `(mode, part, preset)` that rendered on **both** kernels.
Gate 1 AABB extents (>0.001 mm fails, `--parity-tolerance` overrides this gate
and only this gate); gate 2 volume (>max(tolerance×100, 2 % of the larger),
watertight sides only); gate 3 **placement**; gate 4 **shape**.

```
parity (planter, planter): warn (faceting) — Bounding boxes differ by 0.033569mm
  (faceting warn, within 0.05mm; surfaces agree to 0.033569mm).
```
→ an OpenSCAD `$fn` chord approximation of a circle CadQuery models
analytically. A **note**. The downgrade is conjunctive: inside the 0.05 mm band
**and** the surfaces agree. A 0.04 mm dimensional error fits in the band, moves
a surface, and still fails.

```
parity (plaque, plaque): ok (placement) — placement offset
  d=(-40.000000, -20.000000, 0.000000) |d|=44.721360mm — the same shape at a
  different origin (surfaces agree to 0.374485mm after alignment)
```
→ same part, different origin (44.72 = √(40²+20²), half the plate diagonal). A
**note** by default: a slicer re-centres the part. Declare `"placement":
"strict"` to make it a failure — assemblies and animations place parts by their
model origin, and there the offset *is* the bug.

```
parity (slip_joint, blade): FAIL — surfaces diverge by 3.436337mm after
  alignment (placement offset d=(0.000000, 0.000000, 0.000000) |d|=0.000000mm)
```
→ zero offset, so origins explain nothing: the two kernels model a different
blade. Fix the cartridge. An **unmeasurable** shape proxy fails too — absence of
evidence is not agreement.

```
parity (block, block): exempt — the two kernels model this block with different
  idioms by design: …
```
→ declared in the manifest, printed every run, counted in `exempt=`.

## Declaring `verification`

```jsonc
"verification": {
  "stages": { "geometry": { "checks": {
    "parity": { "enabled": true, "tolerance": 0.05,
                "placement": "free", "reason": "…" }      // the base
  } } },
  "mode_overrides": { "<mode>": { "part_overrides": { "<part>": {
    "geometry.parity": { "enabled": false, "reason": "…" }  // per part
  } } } }
}
```

Rules, all enforced by `y4d-spec check` with **no `--render`** — in seconds, with
no CAD kernel, because a check that only ran where the comparison ran could be
switched off by switching the comparison off:

- A part override **replaces the base object whole**; it does not merge. One
  block carries that part's entire policy.
- `enabled: false` or a **widened** `tolerance` **requires a non-empty
  `reason`**. Silence is the thing being outlawed.
- The reason must name the **kernel idiom** that differs — "BOSL2 helical thread
  against a revolved sawtooth ring stack", never "known issue". An exemption is
  visible debt, reviewed whenever either kernel changes.
- `placement` is `"free"` (default) or `"strict"`. Strict needs no reason (it
  only tightens), but a **misspelled** value is a conformance failure rather
  than a silent fall back to the loose one.
- A **tightened** tolerance needs no reason. Writing the default longhand is not
  a departure. An explicit `--parity-tolerance` beats a manifest one; no number
  overrides an exemption.

### The declared body count (`body-count`, note-first)

`y4d-spec check --render` compares every passed render's connected bodies with the
declared count (`y4d_spec/body_count.py`): the base
`verification.stages.geometry.checks.body_count`, replaced whole by a mode's
`overrides["geometry.body_count"]`, replaced whole by a part's
`part_overrides.<part>["geometry.body_count"]`. `part_quantities` widens what is
accepted to `expected × quantity` (all copies in one mesh). It is a **note**. Do not
make it a failure until a whole-commons pass at the new pin is written down in the
CHANGELOG with every mismatch explained (a wrong declaration fixed, or a geometry
defect fixed), the same flip condition `licence-body` has. Until then, a commons doc
must not claim that `--render` enforces the declared count.

## Graph cartridges and the VENDORED transpiler — read before touching `src/y4d_spec/graph/`

A `.graph.json` mode is **not** a fourth renderer. The document is transpiled into a
CadQuery script and rendered on the CadQuery path, so it clears the identical bar
(watertight, body counts, B-Rep validity, assembly export, presets, `--parity`).

**`src/y4d_spec/graph/graph_engine.py`, `graph.schema.json` and `graph-node-catalog.json`
are VENDORED and must never be hand-edited.** They are byte-identical copies of
yantra4d's `apps/api/services/engine/graph_engine.py` and `packages/schemas/*`, pinned by
sha256 in `graph.lock.json` and enforced by the blocking
`scripts/qa/check_graph_sync.py` lane. The byte-identity is the mechanism, not a tidiness
preference: it is what makes a verdict here a verdict about the script the platform
actually runs. If you need different behaviour, change the platform and re-vendor —
`src/y4d_spec/graph/VENDORED.md` has the copy commands and the `--update` re-pin step.

Two consequences that trip agents:

- The vendored engine is **excluded from ruff** (`pyproject.toml`
  `extend-exclude`). Two of its lines are 102 characters, which is yantra4d's limit.
  Reformatting them would break the hash. Do not "fix" the lint by editing the copy.
- **Do not bump `SPEC_PIN`** in the commons or on the platform as part of a re-vendoring
  change. Re-vendor, re-pin the lock, land it; moving the consuming pins is a separate,
  deliberate step.

Everything the keystone *authors* around the engine — `graph_render.py`, the package
`__init__.py`, the guard, the tests — is ordinary repo code and is linted normally.

**The parameter contract.** `.py` cartridges get their parameters as bare globals
(`exec_globals.update(params)`), and the transpiler emits against exactly that
(`_param(lambda: plate_radius, 45.0)`, `_param(lambda: target_part, …)`, `result = …`),
so no adapter lives in the emission. The keystone side is two calls to the platform's own
code: `extract_bindings(manifest["parameters"])`, and `prepare_graph_script()` to
materialise the script as a real `.py` (the sandbox gates on the suffix). Transpiling
**without** the manifest produces a script whose every dimension is the graph's literal —
it renders, and it ignores every preset — which is why `render_part_graph` takes it.

**The golden-twin rule (write-up §3.7).** A graph is an authoring format verified through
its transpiled output. Where a mode declares **both** a script and a graph
(`"cq_file"` + `"graph_file"`), `--parity` compares them at the *same* bar as the
cross-kernel comparison, and the graph must agree before the script may be retired. The
line names the pairing (`parity (block, block, cadquery vs graph)`) whenever it is not
the cross-kernel one. `(openscad, graph)` is deliberately not compared — it is a
redundant edge that would report one of the other two failures twice.
## Native graphs: `graph-census`, `graph-sweep`

- `graph-census <commons>` says which cartridges have a graph that makes their geometry, and why
  the others do not; `--gate` is the entry gate for a commons' CI. `graph-sweep <cartridge>`
  compares a graph with its script across settings, not only at the presets. Run both on a graph
  you wrote before you open its pull request. Contract: `docs/GRAPH_CENSUS.md`.
- A `script` node, one node standing in for a design, or a slider that drives nothing is not
  native, by rule and not by review.

## The graph core (`hyperobject_graph`, RFC 0067) — read before touching `src/hyperobject_graph/`

- **Canonical here, vendored elsewhere.** The opposite direction from `y4d_spec/graph/`:
  Yantra4D, Fashion Cabinet and Pliego copy `src/hyperobject_graph/` and pin it by
  `core.lock.json`. Any edit to the package needs `scripts/qa/check_graph_core_lock.py
  --update` in the same commit (CI blocks otherwise), a `CORE_VERSION` bump when what a
  valid document is moves, and a PR note that the kernels must re-vendor. Keep it
  **stdlib-only and self-contained** (a test enforces it): a kernel vendors the directory
  and nothing else. Contract: `docs/GRAPH_CORE.md`.
- **Kernel-neutral.** The core never names a kernel's nodes, sockets or runner. Anything
  geometric belongs to a pack (`y4d_spec.solid_pack` for solid). The tests run the core
  against a toy sheet pack for exactly this reason; a rule that only works for solid
  fails there first.
- **The expression parser is a port** of the vendored engine's. Change it only with
  `tests/test_graph_core_expression.py` green: the differential run against the engine is
  what makes the port the same dialect.
- **Byte-identity of the solid pack.** `scripts/qa/check_graph_core_solid.py` (blocking)
  proves every solid-commons graph transpiles through the core to the engine's own bytes,
  against digests pinned at the engine lock. After a re-vendor of the engine, run it with
  `--update-golden` and review which graphs moved.
- **Wrappers.** A pure wrapper (one `script` node) is never transpiled: it is lowered to
  its source's own render path, and `--parity` requires the two meshes byte for byte
  (`parity.wrapper_identity`, not exemptable). Pass-through bindings must keep the
  injected value's type and leave an absent one absent; that is what makes a wrapper
  identical at the defaults render, which injects nothing.
- **Two postures.** On a 1.2 graph the core's rules are failures (none existed before the
  core); on a 1.0/1.1 graph they are `graph-core:` notes and the engine is the enforcing
  validator. Do not promote the notes without a whole-commons pass written down.

## The device-control vocabulary (`y4d_spec.device`) — read before touching it

- **What it is.** A `device` block in a solid manifest says which part is a control, the
  Linux input event it sends, its travel, a screen's pixels and face, a light's colours and
  where the control is present. Contract: `docs/DEVICE_CONTROLS.md`. Nothing runs on a
  manifest without the block.
- **`input-codes.json` is GENERATED.** Never hand-edit it. A new name comes from
  `scripts/refresh_device_input_codes.py <header> --tag <kernel tag>`, which records the
  tag and the header's sha256. An unknown name in a cartridge is a failure by design: the
  cartridge waits for the table, as it waits for an interface size key.
- **Expressions are the graph core's.** `present_when` and `{"expr"}` are parsed and
  evaluated by `hyperobject_graph`; do not write a second evaluator here. Numbers go in as
  floats, because the dialect's `==` is strict.
- **The render pass reads `RenderCheck.bounds` and `extents` and nothing else.** That is
  why its tests run on stand-in renders with no CAD kernel. Keep it that way: a verdict
  that needs the mesh belongs in `geometry.py`, recorded on the `RenderCheck`. Each
  control is judged against one **host**, the nearest structure part rendered at its point,
  never against the union of all structure; with no host rendered it is unverified.
- **Failures from birth, notes for what a healthy device can do.** No cartridge carried
  the block before the module. A new observation that could be true of a real device (two
  controls on one code, non-square pixels) is a note.
- **The fixture is a copy** of the solid commons' `candybar-handheld`
  (`tests/fixtures/device/NOTICE.md`). Refresh it from the commons; break a copy in a test.
  The two must stay byte-identical until the commons' `SPEC_PIN` reaches this vocabulary.
- The summary clause is `device=P/M ok, unverified=U, failures=F` (`P + U + F = M`),
  printed only when a declaration was checked against renders.

## The playable-part vocabulary (`y4d_spec.instrument`) — read before touching it

- **What it is.** An `instrument` block in a solid manifest says which part is a string, a
  fret, a key or a pad, what it sounds, how it moves and where it is touched. Contract:
  `docs/INSTRUMENT_PARTS.md`. Nothing runs on a manifest without the block.
- **`y4d_spec.part_declarations` is shared** with the device controls: reading a manifest, not
  judging it. A role or a finding never goes there.
- **The law checks the literal.** The frame grammar has no power function on purpose. Do not add
  one to make a fret easier to write; a cartridge writes the coefficient and the law refuses a
  wrong one. A new law is a new name with its own formula, documented and tested.
- **Two dialects.** Vectors are frame-grammar strings and read the block's `let`; every other
  number is `{"expr"}` in the graph core's dialect.
- **The schema first.** The manifest pass stops at a wrong shape, and the other passes read
  nothing, so no rule has to defend itself against a field of the wrong type.
- The summary clause is `instrument=P/M ok, unverified=U, failures=F` (`P + U + F = M`).

## Twin packs (`y4d_spec.twin`) — read before touching it

- **What it is.** `y4d-spec twin build` writes a model with named nodes, the data of
  `instrument.twin.v1` and its provenance. Contract: `docs/TWIN_PACKS.md`.
- **`glb.py` is standard library only** and stays so: it is tested without a CAD kernel.
- **Refuse, never repair.** A check that fails raises `TwinError` with every reason and nothing is
  written. Do not add a flag that writes anyway.
- **A change to a field's meaning is `instrument.twin.v2`.** Consumers commit packs and read them for
  years; a new optional field is not a new version.
- **Provenance never carries a credential or a local path.** A remote that is not an https address is
  recorded as null.

## Every declared parameter must be referenced (G-DEADPARAM)

A `parameters[]` entry no source reads is a **conformance failure**: the UI offers a
control that changes nothing. Enforced by `y4d-spec check` with no `--render`.

**Why OpenSCAD is where this hides.** The platform passes every parameter as
`-D name=value`, and OpenSCAD accepts a `-D` for an identifier the file never
mentions **without any error**. So a `.scad` whose top says `phone_angle = 65;`
and which never reads it again renders an identical solid at every position of
the slider. Four dead sliders reached the solid commons this way.

How each dialect is asked:

- `.py` / `.cq` — the **bare identifier** in the executable text. Parameters
  arrive as bare globals (`cq_runner.py:43 exec_globals.update(params)`), so
  `PARAM(lambda: wall, 4.0)` counts because `wall` is inside it. `PARAM` is a
  cartridge-side idiom, **not** the accessor. Comments and string literals are
  stripped — naming a parameter in a docstring does not wire it. The
  `params["x"]` minority form is matched on the raw text.
- `.scad` — the identifier **outside its own declaration line**, because the
  `-D` overrides that line. `w = w * 2;` counts (the RHS reads the injected
  value); a `//` or `/* */` mention does not.
- `.graph.json` — a `parameters[].binding` naming a node param
  (`"outline.r"`, or a list of them). Graph cartridges bind from the **manifest**
  side; a graph parameter with no binding drives nothing.

Scope and exemptions:

- A parameter is judged **only against the modes that list it** (`modes` /
  `visible_in_modes`, intersected). One scoped to `over_center` and used there is
  alive even though six sibling modes never mention it.
- A reference in a library the cartridge **ships** counts — `include <>` is
  textual inclusion into the same variable scope. A target resolving outside the
  cartridge (`BOSL2/std.scad`, `../../libs/…`) is **skipped, never assumed**:
  treating an unreadable file as a reference would exempt every parameter of all
  43 BOSL2 cartridges. The rule can miss a dead parameter; it cannot invent one.
- `target_part` is exempt — the runner injects it to select a body.
- A mode whose sources are missing is not evidence; `mode_source_rules` already
  fails that cartridge.

The deliberate case, same shape and same argument as a parity exemption:

```jsonc
"intentionally_unused": { "reason": "reserved for a mode not yet written" }
```

The `reason` is **required and non-empty**, in the rule and in the schema. A
`reason` that is blank or absent is itself a failure. Do not reach for this to
quiet a finding you have not read: the three honest answers to a dead parameter
are **wire it, remove it, or allow-list it with a reason someone can review**.

## The sheet commons (`pliego_spec`) — read before touching `src/pliego_spec/`

- **`src/pliego_spec/schemas/sheet-document.schema.json` and `stock-card.schema.json` are
  VENDORED** from Pliego (github.com/madfam-org/pliego) and locked by sha-256, size and
  git blob id in `pliego.lock.json` (test `test_vendored_pliego_contracts_match_their_lock`).
  Never hand-edit them: change Pliego and re-vendor (`VENDORED.md`). A re-vendor is its own
  commit, and it does not move any commons `SPEC_PIN`.
- `sheet-manifest` is authored here (`hyperobjects_schemas`); keep no copy in `pliego_spec`.
- The sheet-document digest (rule 10) is Pliego spec §5.15, RFC 8785
  (`pliego_spec.canonical`), and it is **not** GOC-1's `canonical_json`: the two spell
  numbers and sort keys differently. Never route one through the other. Pliego's shared
  vector (`tests/fixtures/sheet-documents/digest_vector.json`) is copied byte for byte.
- Before a sheet rule changes, run `scripts/check_sheet_commons.py --pliego <pliego>
  --commons <sheet-hyperobjects>`: it renders every mode and preset with the kernel and
  checks every document. A failure is a keystone bug (fix it) or a real document problem
  (report it to the commons); the CHANGELOG records the last run.
- The licence is the single constant `pliego_spec.rules.SHEET_COMMONS_LICENSE`
  (CERN-OHL-W-2.0, owner ruling 2026-10-10). Do not type it anywhere else in code.
- Every sheet rule is a failure from birth: the commons was empty when they landed, and
  the false-positive analysis that licenses that is written in `pliego_spec/rules.py`.
  When real cartridges arrive they replace `tests/fixtures/sheet/`; a rule that fires on
  one of them is re-examined before that re-pin merges.

## `default-drift` and the generator-output contract (GOC-1)

- `default-drift` (`y4d_spec/default_drift.py`) is a **note**, never a failure: a
  manifest `default` that differs from the literal the source falls back to. It
  reads `PARAM(lambda: id, <literal>)` with `ast`, top-level `.scad` assignments
  (and `id = is_undef(id) ? <literal> : id;`), and graph binding literals, and
  reports per `(file, line)` with the modes that use the file, with no mode
  scoping (`visible_in_modes` is a UI hint; GOC-1 v1.0.1 §4.1). Do not promote it
  to a failure without a whole-commons false-positive analysis; some per-mode
  drift is deliberate.
- `generator-output.schema.json` and `hyperobjects_schemas/generator_output.py`
  (GOC-1, `variables.json`) are **owned here**; platforms import them and keep no
  copy. The golden vectors in `tests/test_generator_output.py` are a fleet-wide
  contract: change them only with a contract version, never to make a test pass.
  Since v1.0.1, `canonical_json` turns integral floats into ints before hashing.
  `y4d-spec bundle check` and `fc-spec check generator-output` share one body and
  exit 1 on errors only.

## The AAS projection (`hyperobjects_aas`, SEM-1 §5)

- Identifiers are permanent (`https://id.madfam.io/…`, `ids.py`). Never change a
  pattern; a new object kind gets a new pattern. The one owner-sanctioned change
  (2026-10-04, package 0.6.0) put the projection version into every shell and
  submodel id (`…/{rev16}/p{N}`), before any store went live.
- **Changing what the projection writes?** If the shell or submodel bytes move for
  the same inputs, bump `ids.PROJECTION_VERSION`, then run
  `scripts/refresh_assembly_golden.py`. It refuses to write changed bytes under an id
  a golden already carries (`hyperobjects_aas.drift`), because asset-shells answers
  that with a 409. Lexicon text edits move only ConceptDescriptions: refresh, no bump.
- **Project the canonical input.** A content-addressed id hashes canonical JSON (an
  assembly's `digest16`, a material card's `content16`; GOC-1 §3.1: `20.0` == `20`), so
  project the `normalize_numbers` form too. Otherwise the spelling of a whole number moves
  the bytes under one id (F1, projection version 3). `tests/test_projection_canonical.py`
  is the property; extend it when you add a content-addressed kind.
- IDTA semanticIds are **copied** from the published template JSON (path and commit
  in `templates.py`), never typed from memory. A submodel claims one only when
  every mandatory element is present; `aas check` fails an over-claim (R85).
- `schemas/aas.json` is the official v3.1.2 schema, vendored under CC-BY-4.0
  (`VENDORED.md`, `aas.lock.json`, hash-tested). Do not edit it; validation speed
  comes from `check.dispatch_view`, which is tested equivalent to the file.
- Read manifests defensively: a missing or odd field omits an element, it never
  fails the build. The SEM-1 §2–§3 fields are optional by design.

## Assembly kinematics (`y4d_spec.assembly`, ASM-1 §9)

- Joints, machine bindings and belt paths are **optional**; a document without them must
  validate exactly as before (one pose, unchanged digest). Never make one required.
- The keystone's forward kinematics is the **reference**; the viewer reproduces the
  golden pose files string for string, and pravara never computes kinematics (owner
  decision D4). Changing placement, the sweep or the number format moves the goldens:
  run `scripts/refresh_pose_golden.py`, review the diff, and say in the PR that every
  viewer must follow.
- Every tolerance and the sample count are labelled **conventions** (`kinematics.py`,
  `paths.py`); a new one is labelled too. Numbers in catalog belt facts cite a source.

## The sheet-behaviour contract (`hyperobjects_sheet`, cross-commons)

- `sheet_behaviour` v1 (`sheet-behaviour.schema.json`) describes how a thin sheet behaves,
  across Pliego, Fashion Cabinet and Yantra4D. Every number needs a provenance entry
  (`measured` / `derived` / `estimated` plus a `basis`). A number without a basis, or a
  basis without a number, is an error, never a warning.
- The mapping rules (`pliego-stock/1`, `fc-fabric/1`, `y4d-thin-print/1`) read the
  platforms' **own** cards. The cards in `tests/fixtures/sheet-behaviour/cards/` are
  byte-identical copies (`NOTICE.md`): refresh them from the platform, never edit them.
  Every golden is regenerated by `scripts/refresh_sheet_behaviour_golden.py`. A moved
  golden number is reviewed, not just refreshed.
- Fabric stiffness is a **stated convention** (an assumed 500 gf/cm test load, a bend-class
  ladder, one shear value). Never upgrade those numbers to `measured` or `derived` without
  a card field that records the measurement.
- `hyperobjects_sheet.board` rebuilds a Pliego `construction` block (pliego.board v1) as a
  laminate with pliego.board's own per-layer terms, and its flute table is Pliego's. The
  board tests hold it to each card's caliper and `D_md`/`D_cd`. If Pliego changes its board
  model, re-vendor the cards and let those tests say what moved; do not loosen them.
- Laminate checks are textbook cases (Kaw Examples 2.6, 2.7, 4.2 and the closed forms).
  Change `laminate.py` only with those tests green.
- Nothing here gates a commons yet. A new rule lands as a note; see
  `docs/SHEET_BEHAVIOUR.md`.

## The `constraints[]` dialect — `safeFormula`, not expr-eval

`project.json`'s `constraints[]` are evaluated **client-side in the Studio** by a
hand-rolled parser, `apps/studio/src/lib/safeFormula.ts`, reached through
`hooks/editor/useConstraints.ts`. The Studio **dropped `expr-eval` on
2026-05-14**; anything (including older schema descriptions in the platform
repo) that still names it is stale.

Supported: numeric literals, bare parameter identifiers, `+ - * / %`,
`< <= > >= == != === !==`, `&& || !`, the ternary `c ? a : b`, parentheses.

**Not** supported, and this is where authored constraints go wrong:

- **No function calls.** No `min`, `max`, `abs`, `sqrt`, `floor`, `ceil`.
- **No string literals**, so a `select` parameter cannot be compared at all.
- Caps of **256 characters** and **128 tokens** per expression.

Semantics: the expression is the **satisfied** condition — truthy passes, falsy
raises `message` at the declared `severity` (`error` blocks, `warning` does
not). Either `expression` (what the commons authors) or the legacy `rule` key is
read.

**Linted, note-first.** `y4d-spec check` (no `--render`) runs every expression through a
static port of `safeFormula.ts` (`y4d_spec/constraint_dialect.py`, rule
`constraint-dialect`) and notes what would throw: the caps, an unsupported character,
a call, a syntax error, an identifier that is not a declared parameter or whose
default is not a number, and a constraint with no expression. Keep the port in step
with `safeFormula.ts` (it cites the yantra4d commit it was read from); it becomes a
failure only after its whole-commons false-positive analysis is written down.

**The trap:** `useConstraints` wraps evaluation in `try { … } catch {}`. An
expression that throws — unknown identifier, non-numeric parameter, division by
zero, an unsupported token such as a function call — is **swallowed and silently
never fires**. An untestable rule is indistinguishable from a satisfied one, so
a constraint that uses `min(a,b)` does not error: it simply never protects
anything. Evaluate a new rule against real parameter defaults before shipping
it.

## Changing this package

- Every ported rule **cites its origin** (file and line) in `y4d_spec/rules.py`
  and `y4d_spec/structure.py`. Keep the citation current — it is what makes a
  divergence from the platform visible instead of silent.
- The render environment (`y4d_spec/render_environment.py`) is the **single
  source** the platform image, the commons CI and the CI runner image all read.
  Do not add a fourth copy of the OpenSCAD version; read
  `y4d-spec render-env --openscad-version`. The pin is a **floor**: BOSL2
  v2.0.753 does not render below `2026.02.13`.
- Test fixtures are **real cartridges**. A rule that flags them is wrong.
- Geometry tests are marked `@pytest.mark.geometry` and **skip** (never fail)
  where the CAD kernel cannot import — `conftest.py` does that off the marker.
  Put `pytest.importorskip` **before** any module-scope `numpy`/`trimesh`
  import, or the whole run is interrupted at collection instead. CI installs the
  extra and fails the job when `geometry_available()` is False, so nothing
  skips there.
- `docs/reader/` and the count blocks in `README.md` are **generated and
  committed**; rebuild them in the same commit (`fc-spec reader`,
  `scripts/refresh_reader_counts.py`) or CI says so.

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[geometry,dev]"
.venv/bin/python -m pytest -ra
.venv/bin/ruff check src tests
```
