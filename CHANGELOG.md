# Changelog

All notable changes to `hyperobjects-spec` are recorded here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Sound complexes and instrument banks

- Graph core 1.4.0 adds the `sound` kernel to format 1.2. Consumers that vendor the
  core need to refresh their copies when adopting this version.
- [Sound complexes](docs/SOUND_COMPLEXES.md) can be evaluated directly in Hz or paired
  with an existing `instrument.twin.v1` pack. `ho-sound` checks the cartridges, builds
  and verifies a simulated `instrument.sound.v1` bank, and renders a target as WAV.
- `graph-census` checks each sound graph as one voice and includes it in the native count.
- Sound pack 1.1.0 adds `excite` for free-frequency modal studies. Its `probe` role
  keeps these studies out of instrument banks.
- Sound pack 1.3.0 adds physical elements, gesture routing and spatial modes.
  `ho-sound program` exports the resolved graph and can verify the link to a
  local assembly. Existing graph, probe and instrument bank formats stay valid.

### Solid graph source names

- The vendored Yantra4D engine escapes backslashes and nonprinting characters in
  the file name shown in the script header. This keeps the header on one line.
  Printable names with spaces or accented letters retain their spelling.
- The engine digest and graph lock follow the new platform bytes. All 15 fixture
  programs retain their digests. Consuming projects keep their current release pins.

### Counting native graphs: `graph-census` and `graph-sweep`

- **`graph-census <commons>…`** gives every hyperobject one status: `native`, `partial`,
  `wrapper`, `none`, `broken` or `unmeasured`, by commons and by engine, with the reason for each
  that is not native. Static: all three commons take a few seconds. Contract:
  `docs/GRAPH_CENSUS.md`.
- **`graph-census <commons> --gate FILE`** is an entry gate for a commons' CI: a cartridge that is
  not on the committed waiting list needs a native graph, and the list only shrinks. No commons
  runs it yet.
- **`graph-sweep <cartridge>…`** compares a graph with the script beside it at the defaults, the
  presets, both ends of every slider, every option and a seeded set of random settings: exact
  solids against CadQuery, two facet counts against OpenSCAD. `--parity` looks only at the defaults
  and presets, and does not pair (openscad, graph).

### What a part is drawn as: `parts[].look`

- A part in a project manifest can say what the real object is made of, for viewers: `look` is
  `print`, `metal`, `wood`, `clear` (glass or acrylic), `fabric` or `plain` (no texture).
  `look_grain: "frame"` runs the grain along each side of a flat frame instead of the part's
  longest side.
- **Appearance only.** It does not say what to make the part from, and no rule, render or estimate
  reads it. A viewer shows a part without `look` as printed plastic.
- Additive: the schema already ignored unknown part fields, so a manifest that uses these names
  validated before. From here a misspelt value fails.

### Twin packs: `y4d-spec twin build` (contract `instrument.twin.v1`, 0.25.0)

- **`y4d-spec twin build <cartridge or assembly.json> [--preset FILE] --out DIR`** renders a
  cartridge, or an ASM-1 assembly with every component in its place, into one GLB with a named
  node per part, a data file that says where everything a player touches is, and a
  `PROVENANCE.json`. Contract: `docs/TWIN_PACKS.md`; schema: `instrument-twin`.
- **Bought parts are drawn from their envelopes**, as named nodes. A playable declared at an
  interface where an assembly mates a component is played on that component's node.
- **Every string lists the place of every fret**, in millimetres.
- **It refuses rather than write something wrong:** a constraint that does not hold, a part that is
  not a valid solid, an assembly that does not check, a playable on no node, a fret off its law.
- `y4d_spec.constraint_dialect.broken_constraints` evaluates a manifest's constraints at a
  parameter point, in the Studio's own dialect.
- Generalised from MADFAM's own twin scripts, offered under this repository's licence by their
  author. CadQuery stays in the `geometry` extra.

### The playable-part vocabulary (`instrument-parts/1.0`, 0.24.0)

A solid cartridge that is a musical instrument, or a part of one, can now say which of its
parts a player plays, what each one sounds, how it moves, where it is touched and by what, in
an `instrument` block of its manifest. Contract: `docs/INSTRUMENT_PARTS.md`.

- **The block.** A playable has a role (`string`, `fret`, `key`, `pad`, `bar`, `tine`, `valve`,
  `tone_hole`, `pedal`, `button`, `slide`), a sound (a MIDI note, a General MIDI percussion
  sound by name, or a named law), a movement (an axis and a depth, a hinge, or a named mode), a
  contact (a point and a normal, or one of the cartridge's framed interfaces) and who plays it.
  Schema: `instrument-parts` in `hyperobjects_schemas`.
- **The law `equal_tempered_string`.** Fret `n` sits `scale_length × (1 − 2^(−n/12))` from the
  nut. The frame grammar has no power function, so a cartridge writes literal coefficients and
  `y4d-spec check` holds every declared fret, and both ends of every string, to the law within
  0.05 mm, at the defaults and at every preset.
- **`y4d-spec check`** (`y4d_spec.instrument`), three passes: the manifest, the graph, and with
  `--render` each contact against the mesh of its part. The summary gains
  `instrument=P/M ok, unverified=U, failures=F`.
- **`resolve(manifest, values)`** returns the playables present at a parameter point, evaluated.
- **A shared core.** What both part vocabularies read the same way (modes, parameter points,
  `{"expr"}` numbers, `present_when`, a mode's graph, box distances) moved from
  `y4d_spec.device` to `y4d_spec.part_declarations`. No device rule changed.

Every rule is a failure from birth: no cartridge carried an `instrument` block, so no existing
verdict moves.

### The device-control vocabulary (`device-controls/1.0`, 0.23.0)

A solid cartridge that models a device a person operates can now say which of its parts is
a control and what the control sends, in a `device` block of its manifest. Contract:
`docs/DEVICE_CONTROLS.md`.

- **The block.** Each part is either structure or one control. A control has a role
  (`button`, `stick`, `trigger`, `switch`, `screen`, `light`, `port`, `motor`), the Linux
  input event name it sends (a key, a hat direction, a stick's two axes and its click, a
  trigger's key and axis, a switch), its travel (an axis of the model frame, a depth in
  millimetres, a stick's tilt), a screen's pixel count and lit face, a light's colours, a
  port's connector, and `present_when`, an expression that says where on the parameter
  space the control exists. A structure entry is a part id, or `{"part", "present_when"}`
  for a part only some of the parameter space has. Schema: `device-controls` in
  `hyperobjects_schemas`.
- **Input names.** `src/y4d_spec/device/input-codes.json` holds the `EV_KEY`, `EV_REL`,
  `EV_ABS`, `EV_SW` and `EV_LED` names and numbers of the kernel's user-space header
  `include/uapi/linux/input-event-codes.h` at tag v6.12 (634, 12, 42, 18 and 11 names; the
  `_RESERVED` placeholders are left out), generated by
  `scripts/refresh_device_input_codes.py`, which records the tag and the header's sha256. A
  name the table lacks is a failure. The table holds only names and numbers generated from
  that header, whose `SPDX-License-Identifier` line is `GPL-2.0-only WITH
  Linux-syscall-note`; no text of the header is copied. The table says so in its own
  `contents` field, and the wheel check loads it from an unpacked wheel.
- **Tied to the graph (RFC 0067).** A control is an output of its mode's graph: a mode that
  lists a control names a graph, the graph outputs the part, and a 1.2 graph declares every
  parameter the declaration reads. The expressions are the graph core's dialect, parsed and
  evaluated by `hyperobject_graph`. The core is not changed: the block lives in the
  manifest, and moving it into a graph's `declarations` (an additive minor of the core) is
  left for a ruling.
- **`y4d-spec check`** (`y4d_spec.device`), three passes. From the manifest: the shape;
  every declared part, control or structure, is a part some mode renders, declared once,
  and every part is accounted for; names and their event types; labels in `en` and `es`;
  expressions; and at each point a run renders (a mode at its defaults, each preset in its
  mode) no listed control or structure part is absent and every number is sound. From the
  directory: the graph rules above. With `--render`, one verdict per (control, rendered
  point, engine), against the control's host, the structure part rendered and present at
  that point whose box is nearest the control's (among those it touches, the one it shares
  the most volume with). With a 1 mm tolerance, between bounding boxes: the control is
  neither more than 1 mm from its host's box (detached) nor more than 1 mm inside it on
  every side (buried); a button's, a trigger's or a stick's press points toward the host's
  centre and its back reaches the host's face it is pressed into; and a screen's
  `surface.normal` is the part's thin direction, points away from the host's centre, and
  the screen reaches the host's face on that side. With no structure part rendered and
  present at the point, a control is unverified, never passed. The summary gains
  `device=P/M ok, unverified=U, failures=F`. Two controls on one code, non-square pixels, a
  press deeper than its part and a control in several bodies are notes.
- **`RenderCheck.bounds`**: every measured render now records its mesh's bounding box in
  the model frame, beside `extents`, as the dataclass's last field so no earlier field
  moves. Nothing else in the render lane changes.
- **`resolve(manifest, values)`** returns the controls at a parameter point, with presence
  and numbers computed, for a viewer or an input bridge.

Every rule is a failure from birth: no cartridge carried a `device` block, so no existing
cartridge's verdict moves (a manifest without the block is checked exactly as before). The
fixture `tests/fixtures/device/candybar-handheld` is a copy of the generic handheld proposed
to the solid commons, with thirty-one controls; it passes all three passes, and the tests
break a copy of it once per rule. A failing device check turns `check_cartridge(...).ok`
false and the CLI's exit code to 1; the tests show both through a real render.

### The mesh gate, report-only (owner rulings M4–M7, 0.22.0)

Owner rulings of 2026-11-22 on the Yantra4D mesh proposal (design: yantra4d
`docs/architecture/tessellation-profiles-and-mesh-gate.md`). Step 1 of four: report-only,
with a switch per check. Nothing that passed before fails now.

- **`y4d_spec.mesh_gate`.** Under `--render` every judged mesh is checked for non-manifold
  edges, zero-area triangles, duplicate faces, chord error over 0.05 mm and full circles
  of radius ≥ 1 mm under 32 segments, and warned above 200,000 triangles. CadQuery and
  graph parts are measured against their own solid after the export; OpenSCAD parts by a
  circle fit on the mesh (axis-aligned full circles only, said in every such note). Sliver
  share is never judged.
- **Report-only.** Findings are `mesh-gate <check>:` notes. `--mesh-strict CHECK`
  (repeatable) or `Y4D_SPEC_MESH_STRICT` (a list, or `all`) turns a check into a failure;
  an unknown name exits 2. `size` and the lint never fail. The summary line gains
  `mesh-gate[report-only]: manifold=… zero-area=… duplicate-faces=… chord-error=…
  segments=… exempt=… size=… facet-lint=…`, counting cartridges per check.
- **`facet-lint`.** A source lint for faceting drawn into a CadQuery solid (`polyline`
  built from `sin`/`cos`; `polygon(n, …)` with 7 ≤ n < 32), warning only (M5). No circle
  fit runs on CadQuery output.
- **The opt-out (M6).** `{"enabled": false, "reason": …}` at
  `verification.stages.geometry.checks.mesh_resolution` for the cartridge, replaced whole
  by `"geometry.mesh_resolution"` in a mode's `overrides` or a part's `part_overrides`;
  switches off `chord-error` and `segments` only, printed as `exempt` and counted. Without a reason it is a conformance
  failure (`mesh_resolution_policy_rules`, manifest lane) and exempts nothing. No schema
  change was needed: the bundled schema already admits the block.
- **Every oracle.** `MeshMeasure` gains `nonmanifold_edges`, `degenerate_faces` and
  `triangles` from trimesh and from geom-core (`assess_integrity()`,
  `get_triangle_count()`); duplicates are trimesh's under every selection, as geom-core
  does not count them. Under `both`, a disagreement in the three is part of the
  `oracle-parity` note.
- **A clearer failure.** A non-watertight mesh with non-manifold edges now says how many,
  instead of reading "0 boundary edge(s)".

Not changed, reported: the `[geometry]` extra still pins `cadquery>=2.4,<2.8`, while the
platform renders with CadQuery 2.8.0, so CI re-exports with an older kernel than the file
a user downloads. Moving the pin is a separate decision (the cap exists for CPython 3.13
wheels).

### The `music` domain

`hyperobject.domain` gains one value, `music`: musical instruments, their parts and the
accessories made for playing or keeping them. The list stays closed, now at sixteen values,
in both of the places the manifest schema carries it. Additive: no manifest that validated
before changes verdict.

A commons can file a cartridge under `music` once its `SPEC_PIN` includes this change. The
solid commons' instrument accessories move to it after that, one cartridge at a time; none
is moved here.

### `y4d-spec check` no longer stops on a graph whose `nodes` is not a list

`default_drift.graph_binding_literals` iterated `graph["nodes"]` without checking its type,
so a `.graph.json` with `"nodes": 5` raised a TypeError out of `all_structure_rules`: no
verdict, just a traceback. That graph now contributes no drift note, and the render lane
reports the malformed document as itself. A type-mutation sweep of every top-level key and
the first node of three graph fixtures, through `all_structure_rules` and `check_cartridge`,
found no other crash site. No rule changes.

### Standard parts for a fretted neck: a string, a fret wire, a tuning machine

- **Three entries** in the standard-parts catalog, in a new category `musical-instrument`:
  `fret-wire` (a 2.03 × 1.09 mm crown, `length_mm`), `instrument-string` (`length_mm`,
  `diameter_mm`) and `tuning-machine` (closed, for a 10 mm hole). Each has an envelope of cited
  dimensions, so an assembly checks them for collision and a program can draw them.
- **Five size keys** in a new supplement, `interface-sizes.instrument-parts.json`:
  `fret-slot-0.6mm`, `string-line`, `tuner-hole-10mm`, `fingerboard-glue-face` and `nut-seat`.
- What the sources do not give is left out and said so (`docs/STANDARD_PARTS.md`, "The bought
  parts of a fretted neck").

Data only: no rule changes and no version bump. `y4d-spec vocab`: standard parts go from 72 to
75, fabrication entries from 165 to 170, interface-sizes from 94 to 99 entries and from 298 to
306 cited dimensions.

### Graph core 1.0.1: the part parameter and a wrapper's foreign bindings (0.21.1)

The RFC 0067 P1 pre-check ran the keystone's 1.2 rules over a mechanical wrapper for every
manifest in the solid commons (612 at solid main `8b41d7b7`). Two rule gaps refused healthy
cartridges; with them closed and the recommended generator shape, 610 of 612 pass with no
problem, and the other two are already native graphs.

- **The part parameter.** A declared parameter named after the pack's part parameter
  (`target_part` on solid) counts as wired, and a preset may set it without declaring it.
  The runner passes it and a script node passes it through by contract (it still may not be
  bound). Six cartridges declare it as a part picker; one preset sets it undeclared.
- **Foreign bindings in a pure wrapper.** A wrapper's declarations copy the manifest's
  parameters byte-equal, including a `binding` into a native graph of the same cartridge.
  A pure wrapper has no node to bind, so it ignores them; a native 1.2 graph still resolves
  its own. Two cartridges mix a native graph mode with script modes (177 false
  dangling references). The keystone makes up for what the core no longer checks: in
  `graph_core_rules`, every binding a wrapper ignores must resolve to a node of a native
  graph that the cartridge's modes name. A stale binding fails, because G-DEADPARAM counts
  a manifest binding as a reference and would otherwise keep a dead control alive. The
  re-run pre-check still gives 610/612.

`CORE_VERSION` 1.0.0 → 1.0.1; `core.lock.json` re-pinned. Both changes only accept more
documents. A kernel that vendors the core re-vendors with its next `SPEC_PIN` move, in the
same change (Yantra4D's `--spec` guard compares the copy with the keystone at its pin).

### The graph core and the `script` node (RFC 0067 P0, 0.21.0)

RFC 0067 (owner rulings G-1 to G-8, 2026-11-20): every hyperobject in the solid, soft and
sheet commons is to have a configurable graph. This lands the shared half, in this repo
as ruling G-2 placed it. Contract: `docs/GRAPH_CORE.md`.

- **`hyperobject_graph`**, a new stdlib-only package and graph format **1.2**: the
  document, typed sockets, `parameters`/`derived` and the 1.1 expression dialect (a port
  of the solid engine's parser, held to it by a differential test over every formula in
  the solid commons and 2,500 generated ones, plus an evaluator with the same JavaScript
  semantics), validation that returns every problem with a code (cycles, socket types,
  dangling references, unbound inputs, fan-out, expressions, bindings, unread names),
  `declarations` (parameters, groups, presets, constraints, interfaces in the manifest's
  own shapes, projected back with `manifest_projection`), i18n label keys and gaps
  (en/es/fr/pt), `licence` and `provenance`, the **node-pack interface** a kernel
  implements, and `graph-core.schema.json`.
- **The `script` node, contract 1.0** (G-1): a typed node that runs a cartridge's existing
  source in the kernel's sandbox. Pass-through bindings hand the source the injected value
  with its type unchanged and leave an absent one absent, so a **wrapper graph** (one
  script node, everything declared by the graph) renders exactly as its script at the
  defaults and every preset. Specified for the soft and sheet kernels to implement.
- **The solid pack** (`y4d_spec.solid_pack`): the vendored Yantra4D engine behind the
  interface. Its output did not move: all **15** graphs in the solid commons validate with
  zero problems and transpile byte-identically to the engine called directly
  (`scripts/qa/check_graph_core_solid.py`, blocking in CI, with the 15 program digests
  pinned; `--commons` run against solid-hyperobjects main `8317c177`: 15/15 identical).
  The five commons graph cartridges not already under `tests/fixtures/assembly-golden`
  are copied byte-identically to `tests/fixtures/graph-core/` (CERN-OHL-W-2.0, NOTICE.md).
- **Wrappers in `y4d-spec check`.** With no render (`y4d_spec.graph_core_rules`): a 1.2
  graph is validated by the core, its source digests must match (`source-drift`), its
  declarations must equal the manifest's entries (and cover them when every mode has a
  1.2 graph), and a wrapper must wrap its own mode's script and parts. These are
  **failures from birth** (no 1.2 graph existed); on a 1.0/1.1 graph the core's findings
  are **notes** and the engine stays the enforcing validator. The whole-commons pass found
  none. With `--render --parity`: a wrapper renders its source on its own path (CadQuery
  or OpenSCAD), filed as `graph` with `wraps`, and the parity pass requires the two STLs
  **identical byte for byte** — not exemptable, no tolerance. A wrapper passes every
  parameter its mode lists through under its own name and binds nothing else, so
  "identical" holds at every parameter point, not only those parity samples. A
  pass-through is **not** a G-DEADPARAM reference (a generated wrapper passes everything
  through); the wrapped script's own door decides.
- Fixtures `graph-wrapper` (CadQuery; slider, string select, boolean checkbox; one graph per
  mode) and `graph-wrapper-scad` (OpenSCAD; one graph for two modes): 16 renders, 8 parity
  pairs, all identical. A self-check step in CI counts them.
- **Vendoring the core** (G-2): `src/hyperobject_graph/core.lock.json` pins every file;
  `scripts/qa/check_graph_core_lock.py` (blocking) keeps it true. A kernel copies the
  directory, guards its copy against the lock, and guards the lock against the keystone
  installed at its `SPEC_PIN` — the mirror of the engine's guard pair.
- The core never raises on a malformed document (a type-mutation sweep over every field of
  four documents found 0 crashes), refuses a format newer than 1.2, refuses a script node
  its pack cannot lower (anything but a pure wrapper, for solid), and checks a
  parameter's `visible_when` as a 1.1 expression.
- `render_part_openscad` gains `stl_engine` (the retained file's name only) and
  `RenderCheck` gains `wraps`. Nothing else in the render or parity path changes for a
  cartridge without a 1.2 graph.

Not in this change (RFC 0067 P1 and later): the wrapper generator, any surface or editor,
the soft and sheet packs, a script node inside a native solid graph.

### Interface sizes: the 75 mm and 100 mm square display mounting patterns

Adds two size keys to the supplement `interface-sizes.machine-elements.json`:
`vesa-mis-d-75` and `vesa-mis-d-100`, four M4 screws on a 75 mm or a 100 mm square, the
patterns the VESA Flat Display Mounting Interface names MIS-D 75 and MIS-D 100. The solid
commons needs them so the display face of a display arm, plate or adapter carries a key
and a display can mate to it; until now those faces could only declare the standard's
name as text. The mount's clearance-hole side is male and the display's threads female,
as on the screw joints. Hole count, spacing and thread are cited from a mount maker's
size chart, with a manufacturer's summary that agrees on the spacing and the MIS-D type,
both read on 2026-11-19. The VESA document itself was not read: the keys state no weight
limit and no screw length, and the larger patterns (MIS-E, MIS-F) are not added.

No schema, validator or catalog change. `y4d-spec vocab`: fabrication entries go from
163 to 165, interface-sizes from 92 to 94 entries and from 292 to 298 cited dimensions.

### Interface sizes: M6 and M10 screw joints

Adds two size keys to the supplement `interface-sizes.machine-elements.json`, beside
`m8-screw-joint` and with its definition and polarity: `m6-screw-joint` and
`m10-screw-joint`. The solid commons needs them so a hinge block bolted to a frame and
a post bolted to its base each carry the key of the screw the joint is drawn for.
Thread, pitch and nominal diameter are cited from the same DIN EN ISO 4762 dimensions
table as M8 (M6: P 1 mm; M10: P 1.5 mm), with the second table that agrees, both read
on 2026-11-18.

No schema, validator or catalog change. `y4d-spec vocab`: fabrication entries go from
161 to 163, interface-sizes from 90 to 92 entries and from 286 to 292 cited dimensions.

### Interface sizes: a 10 mm plain pin and an M8 screw joint

Adds two size keys to the supplement `interface-sizes.machine-elements.json`. The
solid commons needs them before a pull pin can mate the sleeve and the column it locks,
and before a structural bolted joint can carry an honest key (until now the only screw
joints were M3 and M5):

- `pin-10mm`: a plain cylindrical pin of 10 mm nominal diameter, and the hole or guide
  bore that takes it. Cited from Table 1 of ISO 2338:1997 (the standard's public
  preview): d = 10 mm, tolerance class m6 or h8, chamfer about 2 mm. The key fixes the
  nominal diameter only; the clearance is each part's design choice.
- `m8-screw-joint`: one M8 screw through a clearance hole into an M8 thread, with the
  polarity of `m5-screw-joint`. Thread, pitch and nominal diameter are cited from a
  DIN EN ISO 4762 dimensions table, with a second table that agrees.

No schema, validator or catalog change. `y4d-spec vocab`: fabrication entries go from
159 to 161, interface-sizes from 88 to 90 entries and from 281 to 286 cited dimensions.

### Interface sizes: a square hollow section and a keyed shaft end

Adds the supplement `interface-sizes.machine-elements.json` with two size keys the
solid commons needs before three cartridges can declare mating frames:

- `square-tube-80mm`: a square hollow section 80 mm across the outside, and the
  socket, cap or sliding sleeve that takes it. The wall thickness is not part of the
  key. Cited from a stockist's BS EN 10219 dimensions table.
- `shaft-19mm-key-6mm`: a 19 mm shaft end with a 6 x 6 mm parallel key, and the keyed
  bore that takes it. The key assignment (6 x 6 for shafts of 17 to 22 mm) is cited
  from a manufacturer's DIN 6885 product table; the two keyway depths are cited from a
  reproduction of the 1968 edition, which is withdrawn, and each says so in its note.

No schema, validator or catalog change. `y4d-spec vocab`: interface-sizes goes from 86
to 88 entries and from 275 to 281 cited dimensions.

### Reference objects: two catalogued black GameCube controller specimens

Adds two partial museum-specific DOL-003 controller references for RCGS DEVICE0000438
and DEVICE0000515. Each preserves its own published size literal and unlabelled
cm-to-mm values in literal order. The earlier labelled `catalogued` dimensional
states are withdrawn: the manual's p.24 axis convention describes packages/carriers,
while its Device chapter p.49 is under drafting. Device axes, pose, projection/cable
inclusion and the reason for differing extents remain unknown. Family stays null;
no generated family preset, generic controller dimensions, retail pack-in relationship,
new schema or fit claim.


### Reference editions: documented RCGS dimension semantics for five Japanese issues

Adds 31 derived numeric features to the five exact Japanese SKU records from R5:
package width/height/depth, each issue’s media width/height/depth or disc diameter,
and booklet height. RCGS’s own Game Cataloging Manual v1.00 (2019-03-28), p.24,
explicitly defines height × width × depth in cm, circular diameter, and height-only
booklet size. Each derivation cites both the record’s unchanged raw literal and
this documented convention, then converts cm to mm. Data only; no schema, checker,
package keys, version change or universal N64 cartridge dimensions.

The three N64 issues retain their differing reported carrier heights/depths. No
interior cavity, tray, wall, manufacturing tolerance, full booklet trim or geometry
is inferred. Manual p.23 excludes covers for unnumbered pagination and analyses
numbered pagination; neither justifies automatically adding four cover pages to
these records. Booklet pages/binding stay null. Precision is not improved by unit
conversion. The previous opaque catalog_* strings remain as source evidence.

### GBA SP display coverage

Nintendo UK's complete Screen specification sources the original frontlit AGS-001's
single listed display and 2.9-inch diagonal. Active area follows the existing
diagonal/resolution law (61.3 × 40.9 mm); the maker's unlabeled 40.8 × 61.2 mm pair
and rounded-diagonal discrepancy remain explicit. AGS-101 stays unresolved.

### Reference objects: controllers, NES pad to DualSense Edge (lane RA3)

Data only: 47 new `kind: controller` objects in `src/hyperobjects_reference/objects/`, no
schema, checker or version change. Facts for the `gamepad` (32), `stick-controller` (6) and
`handset-controller` (9) families; every value is quoted from a maker's page, press release or
manual, or a museum record; unit changes (HORI's cm/kg, CHM's cm) carry a `derived` source.
Status: 19 verified, 18 partial, 10 unverified (legacy pads with no published figures stay
`null`). Face buttons are `face_button`; back/grip buttons are `rear_button`. `host_console`
uses the home-console lane's keys (launch model where several exist). Legacy manual
control facts were checked against the page scans. Sony-hosted instruction manuals now
source the DUALSHOCK 2 controls and wired connection, plus the DUALSHOCK 3 battery,
Mini-B port and 180 g mass; their unpublished envelopes remain `null`. The left Joy-Con 2
wireless source quotes its own Bluetooth cell.
### Reference objects: handheld and single-screen clamshell devices (lane RA2)

Data only: 48 new reference objects, with no schema or version change: 42
`slab-handheld` devices and six `clamshell-dual-screen-handheld` devices. All
41 entries with value-tier evidence remain `partial`; seven are explicitly
`unverified`. Twenty-six have a complete sourced body or closed envelope.
Nintendo Switch dimensions that include controllers are kept in
`with_controllers`, with tablet-only dimensions unresolved.

- Nintendo Game Boy, Pocket, Light, Color, Advance, Micro, SP, Game & Watch,
  Switch, OLED, Lite and Switch 2; Sony PSP, Vita, PocketStation and Portal;
  Steam Deck LCD/OLED, ROG Ally, Legion Go, Analogue Pocket, Evercade and
  Playdate; Microvision, Lynx, Game Gear, Neo Geo Pocket, WonderSwan and N-Gage.
- Nine explicit conflicts preserve differences in body axes, battery-inclusive
  masses, resolution, display diagonal and AA/AAA cell format. A second
  Nintendo primary resolves the Switch Lite specification's repeated `wide`
  label as `thick`; no dimension is inferred from a photograph.
- Derived areas use the existing Decimal/half-up law. Centimetre conversions
  cite their raw museum or maker values and exact multiplication by ten.
  Maker axis labels and projecting-parts qualifications are preserved in each
  record; unlabelled triples stay in notes rather than becoming body axes.
- AGS-101, Lynx II, TurboExpress, monochrome Neo Geo Pocket, Oil Panic, the
  original 2017 HAC-001 and Snoopy Tennis have no usable value-tier evidence in
  the examined sources. Their envelopes remain null. Boxed museum records and
  unresolved OCR-damaged values are withheld; another model's dimensions are never copied.
- Visual inspection of the original Lynx manual resolves its damaged OCR: the
  maker prints a 3.4-inch display and 160×102 colour pixels (480×102 subpixel
  dots), plus labelled 270 / 40 / 105 mm width / height / depth.
- The family-loader regression now compares its full key set with the catalog
  instead of assuming that the clamshell family always contains 16 devices.

### Reference editions: 40 regional game issues, five exact Japanese SKUs (lane R5)

Data only: 40 `kind: edition` records across Nintendo 64 (eight titles plus the
separate Japanese Majora’s Mask Expansion Pak bundle), GameCube/Wii Twilight
Princess, Wii Super Paper Mario and Xbox 360/PlayStation 3 Sonic Unleashed,
covering JP, NA and EU. Every record remains `partial`: unresolved product codes,
release days, manufacturing revisions, package keys and physical booklet facts
stay null. There is no schema, checker or version change.

- Maker software pages, original manuals and a post-launch Nintendo release table
  establish regional title/platform/release metadata. Virtual Console, HD remake,
  future schedule and archive capture dates are never substituted for retail dates.
- Five Japanese issues have verbatim RCGS physical-package catalogue product codes
  and EANs: Ocarina of Time, cartridge-only and Expansion Pak Majora’s Mask, and
  both Twilight Princess platforms. The bundle is a separate issue, not a cartridge
  revision. Museum catalogue facts are distinct from the pages’ embedded secondary
  summaries; manufacturer pages supply release dates.
- RCGS bibliographic extents are retained as labelled `catalog_*` strings. Unlabelled
  three-axis sizes do not become an envelope or an inside measurement; single manual
  sizes do not become complete trims; page extents with an unknown cover convention
  do not populate `booklet.pages`. No PDF page-box, scan count, manual publication
  code, cover art or image scale is promoted into a retail SKU or physical dimension.
- Nintendo’s Europe-hosted Ocarina English PDF reproduces a USA manual; European
  metadata uses the publisher’s product page instead. Hosting region is not issue
  identity. Missing N64 cartridge/accessory reference keys are explicit catalog notes,
  not verified geometry or fit.

Validation: `ho-reference check` and the reference-catalog/edition tests; all records
pass source coverage. No geometry or packaging-fit claim is made.

### Reference objects: game media formats, docks, stands, AC adapters, cables (lane RA4)

Data only: 16 new objects in `src/hyperobjects_reference/objects/`, no schema, checker or
version change. Facts for the `plug-in-media`, `disc-media`, `console-dock`, `console-stand`,
`power-adapter` and `cable-assembly` families of the gaming-hardware plan; every value is
quoted from a maker's page or manual or a museum record, and what no source publishes is
`null`. Most cartridge shells, memory cards, proprietary discs and game cases are published
nowhere, so they are not filed: they wait for the `measured` tier.

#### Added

- **console-dock** (4): `nintendo-switch-dock`, `nintendo-switch-dock-with-lan-port`,
  `nintendo-switch-2-dock` (Nintendo Japan spec pages, labelled axes, mass, complete port
  lists), `sony-dualsense-charging-station-cfi-zds1` (PlayStation.com).
- **console-stand** (3): `nintendo-wii-console-stand-rvl-017` (Wii page and setup manual),
  `nintendo-switch-charging-stand-free-stop`, `sony-ps5-vertical-stand-cfi-zvs1` (instruction
  manual vs store page, decided in `conflicts[]`).
- **power-adapter** (5): `nintendo-switch-ac-adapter-hac-002`, `nintendo-switch-2-ac-adapter`
  (envelope, input, every output rail, cord length), `nintendo-wii-ac-adapter-rvl-002` (Japan
  unit, from the setup manual's specification table), `nintendo-gamecube-ac-adapter` and
  `nintendo-famicom-ac-adapter-hvc-002` (output rating only).
- **cable-assembly** (1): `nintendo-wii-av-cable-rvl-009` (length and mass).
- **disc-media** (2): `nintendo-wii-disc` (12 cm), `nintendo-gamecube-disc` (8 cm vs
  Nintendo of Europe's "3 inch", decided in `conflicts[]`).
- **plug-in-media** (1): `atari-2600-cartridge`, a quarter-inch museum envelope from three
  Computer History Museum records (envelope only).

#### Changed

- `tests/test_reference_catalog.py::test_cli_check_and_digest` no longer pins the object
  count to the 84 imported objects. The later console lane compares it to the catalog
  loader’s exact key count, so research PRs that add objects stay green.


### Reference objects: 59 home consoles, Magnavox Odyssey to PlayStation 5 Pro (lane RA1)

Data only: no schema, checker or package-version change. The `home-console` family of the
gaming-hardware hyperobjects plan reads these objects (`kind: device`, `family: home-console`)
for its presets, under the fact contract of the gaming lanes (`states.body`, optional
`states.vertical`; `media[]`, `ports[]`, `controls[]` kinds; `features.role`,
`hardwired_controllers`, `controller_bays`, `host_console`, …).

#### Added

- **59 objects** (catalog 100 → 159), 2 add-ons (`nintendo-64dd`, `sega-mega-cd`) and 2 minis
  (`nintendo-nes-classic-edition`, `sony-playstation-classic`); 18 `verified`, 41 `partial`.
  - Generation 1–2: Odyssey, Channel F and System II, Atari 2600 (heavy sixer, light sixer,
    CX2600A, Jr.), Odyssey², Intellivision and II, ColecoVision, Atari 5200, Vectrex.
  - Generation 3–4: Famicom HVC-001, NES-001, NES-101, Atari 7800, Master System II,
    TurboGrafx-16, Mega Drive / Genesis 1 and 2, Mega-CD, SNES SNS-001, Neo Geo AES.
  - Generation 5–6: 3DO FZ-1, Jaguar, Saturn, PlayStation SCPH-1000, PS one, Nintendo 64 and
    64DD, Dreamcast, PS2 SCPH-10000/30000/50000/70000, GameCube, Xbox.
  - Generation 7–9: Xbox 360, PS3 CECHA00/CECH-2000/CECH-4000, Wii, Wii U, PS4
    CUH-1000/2000/7000, Xbox One S and X, Xbox Series X (disc and all-digital) and S, PS5
    CFI-1000 (disc and digital), CFI-2000 (disc and digital), Pro CFI-7000.
- **36 sourced `body` envelopes** (25 primary, 11 museum); the Wii and the three Xbox Series
  consoles are published standing up and carry `states.vertical` instead.
- Sources: Sony's press-release archive, JP release PDFs and PS5 safety guides; Nintendo JP and
  Nintendo of Europe pages; xbox.com and Microsoft Ecoprofile PDFs; the makers' own manuals as
  archive.org scans (quoted from the OCR text layer, each object's notes say where a line was
  read from the page image instead); Computer History Museum, V&A and Georgia Tech retroTECH
  records (bare devices only, axes as labelled, no whole-pound masses).
- Inch and pound figures enter only through a `derived` source that names the factor and the
  quoted line; unlabelled triples and partial port mentions stay in `notes`.

#### Changed

- `tests/test_reference_catalog.py::test_cli_check_and_digest` counts the catalog's keys instead
  of the literal 84 the import shipped with.

### Game editions, container contents and the box ↔ content fit, gate G-X2 (package 0.20.0)

The gaming-hardware plan's title editions (wave W4) need a record that joins a title's
cartridge or disc, its case or carton, its booklet and its inserts, and a rule that says
whether a box holds what it is meant to hold. Both halves live here because the box comes from
the sheet commons and the cartridge from the solid commons, and neither pins the other.

**Version.** 0.20.0 is the next free minor after 0.19.0 (#69). #57 still declares 0.11.0 and
renumbers when it rebases.

#### Added

- **`reference-object.schema.json`**:
  - kind `edition`, with its `edition` block: `title`, `platform`, `region` (a market region or
    an ISO 3166-1 alpha-2 country), `product_code`, `released`, `media` `{key, count}`,
    `package`, `booklet` `{pages, page_width_mm, page_height_mm, binding, cover_stock?}`,
    `inserts[]` `{kind, width_mm, height_mm, folds?}` and `bundled[]`;
  - only an edition carries the block, and it is required there; an edition needs no
    `dimensions_mm`, which every other kind still requires;
  - a generic top-level `contents[]` (`{key, count}`) for a container that states what it
    holds;
  - `features` documents a container's inside: `inside_width_mm` / `inside_height_mm` /
    `inside_depth_mm`, or the `closed` state less twice `wall_mm`.
- **`hyperobjects_reference`**: `edition` and `contents` are fact roots, so every value in them
  is sourced. A `contents[]` item's `key` is a label, sourced when anything about the item is
  (as a port's `kind`).
- **`hyperobjects_reference.check`**, three rules, each with a failure test:
  8. a booklet's pages are positive, and a multiple of 4 when saddle-stitched;
  9. a container never holds itself, and never lists a key twice;
  10. over the whole catalog (`check_references`): `edition.platform` names a `device`,
      `edition.media.key` a `media` object, `edition.package` a `case` or `carton`, and
      `edition.bundled[]` anything but an edition. A key the catalog does not hold is a
      **note**, never a failure, so editions can land before their formats; `contents[]` keys
      resolve the same way, note-only.
- **`CatalogResult.notes`**. `ho-reference check` prints `note …` lines, and its summary ends
  `failures=N notes=M`.
- **`hyperobjects_reference.fit`** and **`ho-reference fit --container KEY --content KEY
  [--clearance-mm X]`** (gate G-X2, the keystone half that Pliego's `content_ref` and the
  title-edition kits will call). Per axis, compared as labelled: the container's inside against
  the content's `shell` / `body` / `closed` envelope plus the clearance per side, in decimal
  arithmetic. The verdict is `fits` (exit 0), `does not fit` (1, as soon as one known axis is
  short) or `unknown (null input)` (3, never a pass, with every null path listed); 2 is a key
  the catalog does not hold or a negative clearance.
- **Fixtures** (`tests/fixtures/reference/`): two fictional editions (one on the bundled
  `nintendo-3ds`, one naming N64 formats the catalog lacks), a game card and a keep case. Each
  says it is fictional in its first note. None is in the bundled catalog: real editions arrive
  with measured data.
- **Tests** (`tests/test_reference_editions.py`).
- **Docs**: `docs/REFERENCE_OBJECTS.md`, "Editions, containers and the fit (gate G-X2)"; the
  README catalog section and package row; `llms.txt`, `llms-full.txt`.

#### For consumers

- The bundled catalog is unchanged: `ho-reference check: objects=84 values=2231 failures=0
  notes=0`.
- A consumer that parsed the old summary line exactly sees ` notes=N` appended. The CI reference
  lane's grep now accepts it (`failures=0 notes=[0-9]+`).
- `item_path` now treats `[n].key` as a label, as it does `[n].role` and `[n].kind`. No
  bundled object has such a path.

### Console and game-media standard parts: connectors, couplers, cells, cards, discs (lane console-parts)

Additive catalog, vocabulary and schema-enum data; no grammar, gate or validator change, and
no package version (the next free minor belongs to the PR that changes code). The console,
handheld, controller, cable and power-adapter families of the gaming-hardware hyperobjects
plan size their port cutouts, plugs, battery bays and media pockets from these entries.
Facts only, every one cited; what no source read publishes is left out, never inferred.
Sources: the USB-IF document library, MIL-DTL-24308 on ASSIST, the free ECMA-130/267/365,
and maker datasheets where the standard is paywalled or adopter-only (IEC 60320, IEC 60086,
HDMI, the SD physical specification).

#### Added

- **28 standard parts** (catalog 44 → 72 parts, 123 → 159 interfaces):
  - USB `usb-c-receptacle`, `usb-c-plug` (symmetry 2), `usb-a-receptacle`, `usb-a-plug`,
    `usb-micro-b-receptacle`, `usb-micro-b-plug`; `hdmi-type-a-receptacle`,
    `hdmi-type-a-plug` (provisional: one discontinued drawing);
  - `dsub-de9-male`, `dsub-de9-female` (MIL-DTL-24308 shell size 1, inches governing; the
    socket side's mating frame .265 in ahead of its flange, the standard's mated spacing; a
    `panel` interface with NorComp's cut-out);
  - classes `trs-3-5mm-jack`, `trs-3-5mm-plug`, `rca-jack`, `rca-plug`, `f-type-port` (the
    3/8-32 UNEF thread only, as `sma-bulkhead-jack`), `dc-barrel-jack-5-5x2-1`,
    `dc-barrel-plug-5-5x2-1`;
  - datasheets `iec-60320-c8`, `iec-60320-c14`;
  - classes `arcade-button-24mm`, `arcade-button-30mm` (provisional: one maker);
  - `cell-aa`, `cell-aaa` (IEC LR6 / LR03 through Energizer and Duracell drawings; separate
    plus and minus contact keys, as the CR2032);
  - category `media`: `sd-card`, `microsd-card`, `optical-disc-cd-120mm`,
    `optical-disc-dvd-120mm`, `umd-cartridge`.
- **Vocabulary**: `interface-sizes.console-parts.json`, 25 cited size keys (two
  provisional). A CD and a DVD share `optical-disc-120mm` and
  `optical-disc-centre-hole-15mm`.
- **`standard-part.schema.json`**: category `media`.
- **Conventions** (docs/STANDARD_PARTS.md): a receptacle framed at its opening's front face,
  a plug at its overmold face, a mate seating one on the other (a convention unless the
  source states the seated relation); a keyed plug's mating `x_axis` is −x so the mate's
  half-turn lands its +y on the receptacle's +y.
- **Tests** (`tests/test_catalog_console_parts.py`): Type-C closes at both rotations with
  the shell tip 6.65 inside; the keyed USB-A, Micro-B and HDMI plugs land +y on +y; the
  DE-9 flanges sit .265 in apart, wide side to wide side; an AA cell closes between its two
  contacts and a reversed one is refused; `test_catalog_v1_1`'s axis audit covers every new
  socket and thread interface (`f-type-port.coupling` takes the `sma-bulkhead-jack.coupling`
  exception); a CD and a DVD share a tray's pocket and hub; a
  UMD, a foreign plug and an SD card in a microSD slot are refused.

#### Not added (no source read publishes the facts)

The 80 mm CD (ECMA-130 covers 120 mm only; IEC 60908 is not free), the C7 and C13
connectors (no datasheet read dimensions the C7's face or the C13's nose that enters the inlet),
the male F connector and the SCTE F-port details (not retrievable), a second arcade-button
maker, mini-USB and Blu-ray.

### The reference-objects catalog: the facts behind commons presets (package 0.19.0)

A new package, `hyperobjects_reference`, with its schema `reference-object.schema.json` and the
lane `ho-reference check`. A **reference object** is a real product described by its published
facts (a console, a handheld, a phone, a controller, a media format, a case, a carton, a
booklet). A commons family cartridge turns those facts into a named preset.

The owner's separation ruling of 2026-11-01 places all geometry, and the facts it is generated
from, on the geometry side: the keystone and the commons. Consumers read prerendered artifacts
and hold neither. Until now the 84 devices behind the commons' `clamshell-dual-screen-handheld`
and `book-fold-phone` presets lived in a consumer (Telesia's
`data/registry/device-geometry.json`). They open this catalog.

**Version.** 0.19.0 is the next free minor after 0.18.0 (#68). #57 still declares 0.11.0 and
renumbers when it rebases.

#### Added

- `reference-object.schema.json` (authored here): identity, `dimensions_mm.states` with axes
  labelled as the source labels them, displays, hinge, `controls` / `ports` / `media` as
  counted kinds, materials, family-specific `features`, `sources[]` with six tiers, and
  `conflicts[]`.
- `hyperobjects_reference`:
  - the loader (`list_keys`, `load_object`, `load_catalog`, `load_family`);
  - the paths (`value_at`, `field_exists`, `covers` with `[]` wildcards);
  - the absence rule generators rely on (`is_sourced`);
  - `leaves`;
  - the digests (`object_digest`, `catalog_digest`, `family_digest`).
- `hyperobjects_reference.check`, seven rules, each with a failure test built from a real
  object:
  1. schema and file name;
  2. every value covered by a value-tier source;
  3. sources name real paths;
  4. per-tier required fields (a `measured` value carries instrument, resolution, specimen and
     measurer role, and no URL);
  5. derived display areas equal the derivation law;
  6. conflicts are decided;
  7. status is honest.
- `ho-reference check | status | digest --family`.
- The 84 imported objects. The import is lossless (a round trip back to
  `telesia.device_geometry.v1` differs only by the documented edits) apart from an **evidence
  sweep**: 17 objects carried list items no source covered (a port in 14 Samsung entries;
  placeholder display slots in two OPPO entries and the Sony Tablet P). They were removed under
  the registry's own rule and kept verbatim in each object's `notes`.
- `docs/REFERENCE_OBJECTS.md`: rules, tiers, the measuring protocol, how a commons consumes it,
  and the import's provenance.

#### For consumers

- The commons' preset generators move to the commons and read this catalog at the keystone pin.
- Because of the sweep, the six Samsung Fold presets of `book-fold-phone` now name
  `usb-c port` as an archetype fallback. Their value is unchanged, because the archetype default
  is also "present". The eight Samsung Flip entries belong to `flip-fold-phone`, which has no
  cartridge yet. Regenerated from this catalog, every other preset value of the two device
  families is identical (solid-hyperobjects, W0-c).

### Pliego RFC 0045 phase 2: laminate stocks re-vendored, hardware_ref resolved name-level (package 0.18.0)

Pliego's sheet documents may now carry **laminate stocks** (Pliego spec §5.40–§5.42, the
`case-binding` cartridge, the first object built from all three commons): a stock snapshot's
`laminate` block (layers by Pliego stock or `material_ref`, A, B, D, `coupled`,
`coupling_ratio`, `governing_layer`), the laminate-only derived `D12`/`D66`, and stock cards
that carry their own `sheet_behaviour` block (rule `pliego-stock/1`). The vendored schemas
refused all three, so `pliego-spec check sheet-document` failed every `case-binding` document
(`'laminate' was unexpected`).

**Version.** 0.18.0 is the next free minor after 0.17.0 (#67). #57 (kinematic export) still
declares 0.11.0 and renumbers when it rebases; it takes the next free minor then.

#### Changed

- **Re-vendored** `sheet-document.schema.json` and `stock-card.schema.json` from pliego#37
  (`pliego@c4589df`, its squash merge on main; vendored from the pushed head, bytes unchanged);
  the lock is re-pinned. The change is additive: every document the earlier copy accepted is
  still accepted.
- `UNCHECKED_RULES` lists `8.40` (laminate consistency) and `8.41` (a join's `hardware_ref`,
  name-level); the Pliego kernel checks both.

#### Added

- **`pliego-spec check cartridge --resolve CATALOG`**: a linked `hardware_ref` is resolved
  name-level against a yantra4d catalog (`docs/commons-catalog.json`, or a vendored slice such
  as Pliego's `pliego/data/yantra4d-hardware.snapshot.json`): the slug exists, `mode` is one of
  its modes, every `params_map` key is one of its parameters (bridge handshake rule 1). The
  note says the part was not rendered at the mapped values. An empty catalog fails.
  `rules.load_hardware_catalog`, `rules.hardware_ref_resolution`.

### geom-core as an optional mesh oracle, with parity notes (package 0.17.0)

The solid mesh bar (watertight, signed volume > 0, the body count `body-count` compares)
was measured by trimesh only. `Y4D_SPEC_MESH_ORACLE` now selects who measures it
(`y4d_spec.mesh_oracle`): `trimesh` (the default; unset means it, and the results are
unchanged), `geomcore` (the verdict reads geom-core), or `both` (the verdict reads
trimesh, and geom-core measures every judged mesh too). Owner direction 2026-10-18
(geom-core is the one shared mesh-analysis layer of the geometry factories; G5 of that
programme).

**Version.** 0.17.0 is the next free minor after 0.16.0 (#66). #57 (kinematic export)
still declares 0.11.0 and renumbers when it rebases; it takes the next free minor then
(0.18.0 if this lands first).

#### Added

- **`oracle-parity`** (NOTE ONLY, under `--render` with `Y4D_SPEC_MESH_ORACLE=both`):
  one note per mesh on which trimesh and geom-core disagree beyond tolerance (signed
  volume 1e-6 relative, body count exact, watertight exact), naming the target and both
  numbers. A mesh geom-core cannot load is a note too ("not compared"). The exit code
  never changes.
- `MeshOracle` (protocol), `TrimeshOracle` (the previous code, moved behind the seam),
  `GeomCoreOracle` (geom-core v0.1.0 `Analyzer.assess_integrity()`, the port of yantra4d
  `mesh_integrity.assess`).
- The `geometry-core` extra, deliberately empty (pip extras cannot point at a URL and
  geom-core is not on PyPI), and `scripts/qa/install_geom_core.sh`, which installs the
  v0.1.0 GitHub Release wheel for the running interpreter and OS, pinned by sha256.
- CI: a `geom-core-parity` job (Python 3.11, the CAD kernel, OpenSCAD, geom-core) runs
  `pytest -m geometry` and renders every bundled fixture with `both`, and writes the
  `oracle-parity` count into the job summary. It is not a required check.

#### Behaviour that is not a fall back

- An unknown `Y4D_SPEC_MESH_ORACLE`, or `geomcore`/`both` with geom-core not importable,
  makes `y4d-spec check --render` exit 2 before anything renders. It never quietly
  measures with trimesh instead.
- trimesh still loads every mesh under every selection: the extents, the printability
  notes and the per-body signed volumes that name an inverted body are trimesh's, because
  geom-core reports one `inverted` flag for the whole mesh and no volume per body.
- geom-core's `get_volume()` is the ABSOLUTE volume and would pass an inside-out solid;
  the adapter reads the signed `assess_integrity().volume`. geom-core's `load_stl` writes a
  line to the C++ standard output; descriptor 1 is silenced for the load so it never lands
  in `y4d-spec check` output.

#### Parity so far (macOS, Python 3.11, geom-core v0.1.0 built from the tag)

- Synthetic STLs (`tests/test_mesh_oracle_geometry.py`): closed box, open box, two
  disjoint bodies, a disjoint degenerate face and an inside-out box agree on all three
  numbers. Two boxes touching at ONE vertex disagree on the body count, trimesh 2 and
  geom-core 1: trimesh joins faces that share an edge, geom-core faces that share a vertex.
  That is a definitional difference, and the reason the default does not flip yet.
- Every bundled fixture, `y4d-spec check --render --parity tests/fixtures/y4d/*/` with
  `both` (OpenSCAD 2026.02.13, the macOS app): 53 renders, 0 skipped, **0 `oracle-parity`
  notes**. `pytest -m geometry` with `both`: 183 passed. With `geomcore` taking the
  verdict, dual-block, graph-twin, scad-block and thimble: 18 renders, the same verdicts
  (`failures=0`, `parity=6/6 ok`).
- The whole solid commons has not been measured with `both` yet.

#### Flip condition

The default moves to `geomcore` in a separate change, after a whole-commons pass with
`both` at the new pin is written down here with every `oracle-parity` note explained
(a geom-core defect fixed, or a definitional difference such as vertex-touching bodies
ruled on). Until then nothing may claim that geom-core decides a verdict.

#### Found on the way

- The v0.1.0 macOS wheel is tagged `universal2` but its extension is arm64 only
  (`lipo -info`: "Non-fat file … architecture: arm64"). On an Intel Mac it installs and then
  fails to import. The install script refuses Intel macOS before pip; build from source
  there.

### Declared body counts and the constraint dialect are checked (note-first, package 0.16.0)

Two declarations every solid-commons manifest carries were read by nothing. Both are now
compared with what they describe, as **notes**: the exit code does not change.

**Version.** 0.16.0 is the next free minor: no merged or open change declares it. The
2026-10-18 commons audit suggested 0.16.0 for #57 (kinematic export) when it rebases, but
#57 is a conflicting draft that still declares 0.11.0 and must renumber whatever it lands
as; it takes the next free minor then (0.17.0 if this lands first).

#### Added

- **`body-count`** (`y4d_spec.body_count`, under `--render`). The keystone counted every
  render's connected bodies (`RenderCheck.bodies`) and never compared the count with
  `verification.stages.geometry.checks.body_count`. solid-hyperobjects' voronoi declares
  one body; its vase renders 2 at defaults and 26 and 46 at presets, all `ok`, with
  nothing said. The declaration for a `(mode, part)` is the part's
  `part_overrides.<part>["geometry.body_count"]`, else the mode's
  `overrides["geometry.body_count"]`, else the base, each replacing the other whole;
  `enabled: false` and a mode whose `stages` omit `geometry` are not judged, and
  `expected` defaults to 1 (yantra4d `verify_design.py`). Counts and `part_quantities` may
  be expressions over parameters (`"hinge_knuckle_count"`, `'3 if joint_type == "locking"
  else 2'`), evaluated at the render's parameter point by an `ast` walk with no `eval`. A
  part with a quantity may render one copy or all of them, so `expected × quantity` is
  accepted too. Only passed, measured renders are judged. Each note names the rule, the
  target (mode, part, preset, engine), the observed and declared numbers and the
  declaring key; an unevaluable declaration is its own note.
- **`constraint-dialect`** (`y4d_spec.constraint_dialect`, no `--render`). A static port
  of the Studio's `safeFormula.ts` tokenizer and parser (yantra4d `827ad49f`). It notes
  every `constraints[]` expression the Studio would throw on, which `useConstraints`
  swallows so the rule never fires: over 256 characters or 128 tokens, an unsupported
  character, a function call, a syntax error, an identifier that is not a declared
  parameter or whose default is not a number, or no expression at all.

#### Whole-commons false-positive analysis

- `constraint-dialect`, solid-hyperobjects `e6aebc7` (512 cartridges, 1,111
  constraints): **8 notes on 6 cartridges, every one a real defect**. x-carriage
  `abs(belt_a_level - belt_b_level) >= 9` (a call; rewritten in the commons); `and`/`or`
  spelled as words in battery-pocket-frame, boot-hook-puller, heel-tip-blank (2) and
  voronoi (the parser stops at the word, a trailing token); julia-vase's two
  `condition`-shaped entries with no expression. No unknown-identifier or non-numeric
  finding fired on a healthy constraint.
- `body-count`, the static half on solid-hyperobjects `e6aebc7`: every judged
  declaration evaluates at every parameter point the renders use, 3,927 (target or
  preset) points and 489 quantities, after numeric select values were read as numbers
  (sentinel-gripper's `finger_count * 2` on a select valued "3"). The comparison itself
  needs renders, so its whole-commons pass is the commons nightly at a pin that includes
  this change. It has not run yet. Two cartridges were rendered locally (macOS,
  OpenSCAD 2026.02.13, `--render --require-openscad --parity`): x-carriage, 10 renders,
  no body-count note; voronoi with `libs/dotSCAD`, 19 renders, **7 notes, all on the
  vase** (2 bodies at defaults and at three presets, 26, 46 and 38 at the others),
  the defect the audit reported. Without dotSCAD the vase renders 1 body (its Voronoi
  module is ignored with a compiler note), so the note depends on a complete
  OpenSCAD library path, as the render lane already requires.

**Flip condition.** Each rule becomes a failure in a separate change once a run over
`main` of every commons that declares it prints none of its notes, or every remaining
note is written down here as explained. For `body-count` that run is a full nightly
(`render_scope=everything`) at the new pin.

### Sheet behaviour: all 28 Pliego stock cards, boards and foam, seven fabric bend classes (package 0.15.0)

Closes the gaps #62 left. Additive for every document that already had a golden: none of
the 29 moves, and no commons check calls any of this yet.

#### Added

- **Goldens for all 28 Pliego stock cards.** #62's 14 were cut at pliego `8928b4e`, before
  the board, corrugated and foam cards. The other 14 are now vendored byte for byte from
  Pliego main `870e098` (7 corrugated boards, folding boxboard, greyboard, kraftliner, SBS
  board and 3 EVA foams), blob-checked, with provenance in the fixtures' `NOTICE.md`. The
  first 14 are unchanged at `870e098`. CI checks 43 goldens and greps `pliego=28`; the
  refresh script now prints its counts per source.
- **Built-up boards are `layered`** (`hyperobjects_sheet.board`). A card with a
  `construction` block (pliego.board v1) is rebuilt as a classical laminate with
  pliego.board's own per-layer contributions. Liners and plies are orthotropic laminae;
  a medium is a CD-only slab as thick as its flute height, with the sinusoid's spread as
  its own bending. The document carries the `laminate` block (A, B, D about the
  mid-plane). Every board card's layers add up to its caliper, and the free-stack D*
  gives back the card's `D_md` and `D_cd` to rounding. The single-face sheet's CD is the
  exception at −2.50 %, from the Poisson cross terms; a note states the agreement on
  every document. Single-face, BC, AAC and folding boxboard are `coupled`. The symmetric
  single walls are not.
- **Foams are `compressible`.** The three EVA cards carry `compression.Ez` = the card's
  compressive initial modulus (`estimated`; Chen et al. 2023, as the card cites). They are
  not `inextensible`, because their tear strain is 1.3. A foam is recognised by
  `stock.finish`, since stock-card v1 has no structured foam field. An anisotropic foam is
  refused.
- **`bend_stiffness_class` lists fashion-cabinet main's seven values** in both copies of
  `fabric-manifest.schema.json`: very-soft, soft, medium-soft, medium, medium-stiff, stiff,
  very-stiff. `fc-fabric/1` already mapped all seven. Its test now requires the schema enum
  and the ladder to be equal, in order. medium-soft (0.07 gf·cm²/cm) and very-stiff (0.6)
  are pinned to an `estimated` bending stiffness. No vendored fabric card uses either.

#### Fixed

- **D66 of a built-up board.** It was G12·t³/12, a solid plate of the full caliper, beside a
  D11 and D22 from sandwich theory. A single-face sheet therefore twisted about 80 times
  stiffer than it bent in MD. D12 and D66 of a constructed board now come from the
  stack's D*. D66 is a lower bound, because the medium carries no shear. D11 and D22 keep
  the card's values, and their basis now says sandwich bending (pliego.board v1) instead
  of the plate formula. Plain cards keep the plate reading.

#### Notes, not failures

All 43 goldens are valid (`fc-spec sheet check: files=43 failures=0 notes=32`). Every
number on each of the 14 new cards is an estimate. So the all-estimated note now covers 18
Pliego cards, plus the 2 thin prints and 2 laminates. Non-plate bending is noted on 10 of
the 11 fabric cards. Being layered, the single-face sheet no longer draws the non-plate
note; its D11 is 0.004 × the plate value.

### The sheet-behaviour contract, cross-commons (package 0.14.0)

Pliego (paper, board, foam), Fashion Cabinet (fabric, felt) and Yantra4D (thin prints) keep
their own kernels, engines and cards. The keystone gains the link between them: a shared
thin-sheet description any card may carry, `material_ref`, and laminates. There is no
shared solver. Additive throughout: no existing verdict, digest, golden or identifier
moves, and **no commons check calls any of it yet** (data first; see
`docs/SHEET_BEHAVIOUR.md`).

#### Added

- **`sheet-behaviour` schema** (`hyperobjects_schemas`, authored here). It covers caliper
  and areal density; membrane `E1t`/`E2t`/`G12t` (N/m) and `nu12` in the principal axes;
  bending `D11`/`D22`/`D12`/`D66` (N·m, optional `D16`/`D26`); optional crease
  (`crease_length_scale_t`, `crease_yield_deg`, `crease_set_rate`, `score_factor`),
  compression (`Ez`, Pa), self-folding (trigger and target curvature), contact (friction,
  damping) and laminate (A, B, D, `coupled`, pre-strain response) blocks; regime flags
  `inextensible`, `stretchy`, `compressible`, `layered` and `self_folding`; a fixed `units`
  block; and **provenance per number** (`measured` / `derived` / `estimated`, each with a
  `basis`). `$defs/material_ref` is `{platform, material_slug, behaviour: "sheet"}` (with
  `role` and `linked` accepted).
- **`hyperobjects_sheet`**:
  - `validate` reports errors for schema violations, a membrane or bending stiffness that
    is not positive definite, contradictory regimes, missing blocks or units, and
    provenance that does not match the numbers one to one. Implausible density, non-plate
    bending and all-estimated documents are notes.
  - Mapping rules `pliego-stock/1` (the stock card's derived block, engine units → SI,
    statuses carried through), `fc-fabric/1` (bend class → D on a stated KES-FB2 ladder,
    stretch % → secant membrane stiffness at an assumed 500 gf/cm, all `estimated`) and
    `y4d-thin-print/1` (filament card plus layer count, layer height, rectilinear rasters
    and infill, through a classical laminate of the layers, all `estimated`; the TPU 95A
    moduli cite Bambu Lab's public datasheet because the card carries none).
  - `resolve_material_ref`, name-level, reports `carries`, `maps`, `needs-descriptor` or
    `unresolved` against supplied materials directories.
  - The laminate calculator (`hyperobjects_sheet.laminate`) gives A, B and D, card
    own-bending for fabric layers, layer pre-strain and the free-stack curvature, and flags
    a non-zero B as `coupled`. It is tested against Kaw's Examples 2.6, 2.7 and 4.2 and the
    closed forms.
- **`fc-spec sheet` / `y4d-spec sheet`** `check | map | resolve | laminate`.
- **Golden tests on real cards:** byte-identical copies of all 14 Pliego stock cards, all
  11 Fashion Cabinet fabric cards and the Yantra4D TPU 95A card
  (`tests/fixtures/sheet-behaviour/`, provenance in its `NOTICE.md`), plus two thin
  prints and two laminates. All 29 goldens are regenerated and `--check`ed by
  `scripts/refresh_sheet_behaviour_golden.py`, and a CI lane runs it.

#### Notes, not failures

Every real card maps to a valid document. The validator's notes over the goldens:
- non-plate bending on 10 of 11 fabric cards (expected: yarns slide);
- all-estimated provenance on 4 Pliego cards (amate, foil-paper, papel-de-china,
  washi-kozo-30), whose every input is an estimate, and on the 2 thin prints and 2
  laminates, which are estimates by construction.

Nothing fails, and nothing is wired into a commons yet.

#### Found in passing

- The vendored `fabric-manifest` schema lists five `bend_stiffness_class` values;
  fashion-cabinet main lists seven (`medium-soft` and `very-stiff` added). `fc-fabric/1`
  maps all seven. The vendored copy wants a refresh in its own change (done in 0.15.0).

### The keystone follows Pliego kernel 0.3.0 (package 0.13.0)

Pliego main moved to kernel 0.3.0 (madfam-org/pliego#18, #19, #22, #23). The keystone
follows it. Nothing in the solid or soft commons moves: no GOC-1 vector, AAS id, assembly
digest or golden changes. The version is 0.13.0, the next on main; the held #62, which also claimed 0.13.0, takes the next version when it lands.

#### Changed: the sheet-document digest is spec §5.15 (RFC 8785), not GOC-1

- **`pliego_spec.canonical`** (new): `canonical_bytes`, `es_number` and
  `sheet_document_digest`. The serialisation is RFC 8785 (JCS), as Pliego's
  `pliego.canonical_bytes` writes it: numbers spelled as ECMAScript's
  `Number.prototype.toString` (`1.5e-05` → `0.000015`, `1e-07` → `1e-7`, `1e+16` →
  `10000000000000000`, `1e21` → `1e+21`), keys sorted by UTF-16 code units, and lone
  surrogates, NaN, infinities and integers beyond 2^53 refused.
  `pliego_spec.document.document_digest` (rule 10, §8.10) now hashes it.
- **Why it is its own function.** GOC-1's `canonical_json` spells floats with Python's
  `repr` and sorts by code point. Its golden vectors, the AAS content ids, the assembly
  digest and the standard-parts entry digests all hash those bytes, so it is unchanged.
  The two forms agree only when every non-integral number lies in 1e-4 ≤ |x| < 1e16 and
  every key stays in the BMP.
- **The shared vector** (Pliego `packages/kernel/tests/fixtures/digest_vector.json`, copied
  byte for byte and blob-pinned) now passes: `sha256:1c9d6a6a…`. GOC-1 gives `cf5240c2…`
  for it.
- **Fixtures.** `sheet-documents/kernel-0.3/` holds the same six documents re-rendered by
  kernel 0.3.0 (pliego `2f85906`, commons `ddc3ed3`), and CI checks them. `kernel-0.2/`
  is kept unmodified as the record of the change. Its digests are GOC-1. Three of its six
  files carry a number below 1e-4, so they now fail rule 10 and nothing else, exactly as
  in Pliego's own `verify`. The hand-written `valley-fold.fold` is re-stamped.

#### Changed: the vendored contracts follow `pliego@2f85906` (kernel 0.3.0)

- **Re-vendored** (its own commit): `sheet-document.schema.json` gains a sheet's
  `presentation` (§5.16, pliego#19), mechanism `keys`, `period` and `ride`, join
  `active_from` and step `release_joins` (§5.18–§5.20, pliego#18), and the `trace` finish
  with `material`, `width_mm`, `path` and `pads` (§5.30, pliego#23). `stock-card` is
  unchanged. `pliego.lock.json` and `VENDORED.md` are re-pinned.
- **New structural checks** (`pliego_spec.document_engine`, following the kernel's own
  code at `2f85906`). Each is a failure, as every sheet rule is:
  - checked: rule 17 (`presentation.root_face` is a face of its sheet; `end` has a finite
    origin and a unit quaternion);
  - checked: rule 19 (`keys` only on hinge, rotate, leaf, translate and slide, strictly
    increasing, within the travel; `period` > 0, only with keys, spanning them; `ride`
    names a hinge, rotate or translate mechanism, and rides form no cycle);
  - checked: rule 20 (`active_from` only on glue, pivot, string and pin joins of a
    document with a fold program, naming one of its step ids or indexes);
  - checked: rule 21 (`release_joins` names an existing glue, pivot, string or pin join,
    releases it at most once, and only at a step after the one that activates it);
  - checked: §5.30 trace records, the part of rule 13 that needs no polygon (`depth_mm`
    0, no zero-length segment, no turn sharper than 120°, unique pad ids, every pad
    touching its trace);
  - NOT verified, and printed with every verdict: a trace's `region` being its stroked
    path and the path not crossing itself, rule 15 (a kernel warning), rule 18 (printed
    art sources) and rule 30 (circuit nets).
- **Fixtures.** Three more kernel-0.3 documents: glue joins with a fold program, a rotate
  mechanism and three traces with pads. CI checks all nine.

#### Whole-commons document check (2026-10-10)

`scripts/check_sheet_commons.py` (new) asks a Pliego checkout's kernel to render every
mode and preset of every sheet cartridge, then runs `check_document` on each document.
It is run by hand: CI has no Pliego checkout. Against Pliego main `2f85906` (kernel
0.3.0) and sheet-hyperobjects main `ddc3ed3`:

```
check_sheet_commons: cartridges=139 modes=196 documents=732 failures=9 kernel_errors=0
```

Every mode wrote its default document, and every kernel verify line says `errors=0`. The
9 failures are one real document problem, not a keystone bug: `curved-crease-sculpture`
(6 documents) and `pleated-hypar` (3) write a `segmentation` key into `pliego:meta`.
Pliego's own schema refuses it (meta is closed, §5.7), and the kernel reports it as the
rule 16 warning `meta_unknown_key` ("put cartridge data in params or step notes"). The
fix belongs in the commons. The kernel also warns on rule 15
(`mechanism_moves_physical`) for the 3 `tulip` documents. The keystone does not check
rule 15 and says so.

#### Added: the sheet commons' vocabulary, as data (nothing enforces it yet)

Landed before any rule reads it (COMMONS_VOCABULARY.md, "land the data before enforcing
it"). No manifest check, membership rule or verdict changes. Every entry is a
`generated` draft with cited sources; Spanish is the bar a reviewer should read first.

- **Processes** (supplement `processes.sheet.json`): `drag_knife`, `die_cut`, `crease`,
  `score` (the partial-depth pass, kept apart from `crease` as the Pliego document keeps
  the two treatments apart), `perforate`, `emboss_deboss`, `foil_stamp`, `print`.
  Laser-cut paper is the existing `laser_2d`, not a new key. No Cotiza code is written,
  because Cotiza quotes none of these yet. The schema's process `family` gains `forming`
  and `finishing`.
- **Material classes** (supplement `material-classes.sheet.json`, kind `sheet`): `paper`,
  `board` (solid and corrugated), `eva-foam`, `tissue-paper`. Each lists only the
  processes its sources back. `cards` is left out: no Pliego stock card is in the
  bundled slug snapshot yet.
- **Interfaces** (`interfaces.json`): the sheet manifest's 11 interface types (`tab`,
  `slot`, `glue_flap`, `glue_zone`, `hinge`, `spine`, `gutter`, `page_edge`, `pivot`,
  `track`, `custom`) as `pliego` entries, counted at sheet-hyperobjects `ddc3ed3`.
  `pliego/pivot` is `equivalent_to` the solid `yantra4d/rivet_bore` (a new, provisional
  `interface_id` entry, kept for that equivalence), and `pliego/custom` joins the
  `custom` equivalence on both other sides. No soft or solid entry is an eyelet, so the
  eyelet half of "rivet/eyelet" has no edge. `scripts/refresh_vocabulary_counts.py`
  gains an optional `--sheet-hyperobjects`; re-run at the captured revs it reports
  `changed=0`.
- **Lexicon** (8 new `sheet-folding` terms, contract 4): `paper-hinge`, `pivot-joint`,
  `tab-and-slot`, `glue-flap`, `glue-zone`, `slide-track`, `book-spine`, `page-edge`.
  Every interface key two or more cartridges write must have a term, and these do.
- **Standard parts** (7 entries, 11 size keys in `interface-sizes.sheet-parts.json`):
  `led-3mm`, `led-5mm`, `coin-cell-cr2032`, `brad-round-head-brass`, `eyelet-gs-4-4`,
  `elastic-cord-round` and `magnet-disc-6x2`. The `category` enum gains `led`,
  `battery`, `magnet` and `cord`. The catalog grows from 37 parts and 109 interfaces to
  44 and 123.
- **Domain**: the sheet manifest's `hyperobject.domain` gains `paper-electronics`. No
  cartridge uses it yet: `paper-circuit-card` is `stationery`, and moving it is the
  commons' call.

#### Added: the sheet commons in the reader

- `pliego` joins the reader's `REPOS` (third, after the solid and soft commons). Nav,
  home page, language table and `reader_status` iterate the commons instead of naming two.
- `catalogs/pliego-catalog.snapshot.json` (new): the 139 sheet-hyperobjects manifests at
  `ddc3ed3` with their article frontmatter. Every entry has a quadrilingual name (the
  article title) and summary, the domain as its group, facts read from the manifest, the
  interfaces, and the paths of the manifest and of the article (`article_path`). The
  article body is linked, never copied (RFC 0039 §2).
- `scripts/refresh_reader_snapshots.py --sheet-hyperobjects PATH` refreshes that
  snapshot alone; the solid and soft pair still refreshes together.
- The reader grows from 1228 to 1368 pages (139 pliego entries plus their index), all
  four languages on every pliego page. Every existing page's footer now names the third
  snapshot, so the whole `docs/reader` tree is rebuilt.

### The third kernel: `pliego-spec` for the sheet commons (package 0.12.0)

The keystone learns a third commons before its first cartridge exists:
`sheet-hyperobjects` (origami, kirigami, papercut, pop-up and paper engineering, book
structures, paper dioramas), rendered by the Pliego platform. Additive throughout: no
solid or soft verdict, digest, golden or identifier moves.

#### Added

- **`sheet-manifest` schema** (`hyperobjects_schemas`, home `hyperobjects-spec`, no second
  copy): authored here from the sibling manifests' lessons. Top-level-only `hyperobject`
  block (`kernel: "sheet"`, thirteen domains including `packaging` and `stationery`, interfaces binding sheet edges with polarity,
  symmetry, size key and a folded-state frame, `heritage` requiring sources); required
  attribution with licence and lineage; every text object born quadrilingual
  (en/es/fr/pt), `project.name` included (an i18n object, never a bare string, as the
  Pliego API enforces); strict kebab slugs; closed objects; `controls` (an informational mirror
  of `pliego:controls`), `stock`, `hardware_ref` (to yantra4d, FC's shape) and
  `material_ref`: a material another platform owns (`fashion-cabinet`, `pliego`,
  `yantra4d`), as a role bridge (`{platform, material_slug, role[, linked]}`) or as the
  sheet-behaviour contract's (cross-commons) reference with `behaviour: "sheet"`; at
  least one of `role` and `behaviour`, closed otherwise.
- **`pliego_spec`** and the **`pliego-spec`** console script: `list`, `check
  sheet-manifest|sheet-document|stock-card|cartridge`, `rules`, and the shared `lexicon`, `vocab`,
  `article`, `define`, `lookup`, `related`. House rules: licence (both fields equal
  `SHEET_COMMONS_LICENSE = "CERN-OHL-W-2.0"`, owner ruling 2026-10-10, and agree), blank
  translations, slugs, references and duplicate ids, heritage sources, the local half of
  `hardware_ref`, the `safeFormula` constraint dialect, control ranges, SEM-1 §4
  vocabulary membership. On disk: the triple, directory = slug, no licence file at any
  depth, no `vendor/`, scripts import only `pliego` and `math`, G-DEADPARAM (y4d's rule,
  reused). Summary lines say `documents=NOT built` and `geometry=NOT verified`.
- **The vendored Pliego contracts** (`pliego_spec/schemas/`, `pliego.lock.json`): the
  `sheet-document` and `stock-card` schemas, byte-identical copies of
  `packages/schemas/` at `pliego@6b6243a` (published main: kernel 0.2.0 with the stock
  snapshot's `appearance`, `G12`, `score_yield_deg` and `perf_*` keys; `pliego:pieces`,
  `pliego:stacks` and the step `remove` from pliego#6; `pliego:meta.min_feature_mm`; the
  packaging blocks `pliego:dielines`, `pliego:finishes` and `pliego:artwork` from
  pliego#8; the print layout `pliego:annotations` and `pliego:pages` from pliego#9; the
  stock card's board `construction` block). Each is pinned by sha-256, size and git blob
  id. A sheet document is checked against the schema plus the structural subset of the
  spec's §8 (lengths and ranges, sheet membership, treatment pairs, references, sequence
  targets, frame sizes, the GOC-1 canonical digest, and the structural halves of rules 13
  and 14: packaging blocks and annotations name a declared sheet, annotation text is
  printable, print pages have a margin under half the page, unique ids and no overlap).
  The containment halves of rules 13 and 14, and rules 11 and 12, are listed as NOT
  verified. A stock card is checked against the schema only; derive drift is Pliego's own
  gate.
- **Lexicon term contract 4** (additive over 3): the `sheet-folding` domain and the
  `pliego` repo in `aliases` and `embodied_by`, with the lane refusing either under a
  lower `spec_version`. 21 seed terms, born quadrilingual, `generated`, cited where they
  make a historical or cultural claim (papel picado credits San Salvador Huixcolotla,
  Puebla); no `embodied_by` (the commons is empty).
- Fixtures: three faithful minimal sheet cartridges (`tests/fixtures/sheet/`) and one
  hand-written sheet document, to be replaced by real commons cartridges in the first
  re-pin. Real kernel-0.2 documents (`sheet-documents/kernel-0.2/`: `valley-fold`,
  `reveal-block`'s preview, which uses `pliego:pieces` and `remove`, and packaging and
  print-layout documents) and three real stock cards (`sheet-stock/`, one a corrugated
  board with a `construction` block) are added, each with a NOTICE. The CI self-check runs `pliego-spec`
  with read-proof greps.

#### Changed (additive widening of two-commons hard-codes)

- `generator-output`: `kind` + `sheet`, `platform` + `pliego`, `commons.repo` +
  `sheet-hyperobjects`, `engine` + `pliego` (no digest or golden vector changes).
- `lexicon-term` (`cartridgeSlug`, alias `repo`), `article-frontmatter` (`objectSlug`),
  `fabrication-vocabulary` (`cardRef`), `commons-vocabulary` (`repo`, `captured.sources`):
  + `pliego`. The lexicon's catalog loops read a `pliego` key when a snapshot has one.
- Two existing tests that pinned contract numbers exactly (`== 3`, `== 2`) now pin the
  invariant instead (the marker only moves up; a later contract is additive).

#### Not changed (deferred, listed in the PR)

- AAS kinds and ids, the cross-commons identity key, ASM-1 `commons`, `bridge_check`,
  `fc_spec.rules.hardware_ref_rules`, the reader's `REPOS` (added in 0.13.0), sheet interface-size keys, the sheet geometry rules (§8.3, §8.5, §8.9).

### Shipped licence bodies are compared with the canonical SPDX texts (note-first)

The declared-vs-shipped rule (`structure.shipped_license_rules`) reads only a LICENSE's
title line. solid-hyperobjects therefore shipped the CERN-OHL-S-2.0 body under a
"Weakly Reciprocal" title, in its root LICENSE and 12 cartridges, with CI green
(fixed by solid-hyperobjects#177).

#### Added

- **`hyperobjects_licenses`.** Canonical texts copied byte for byte from SPDX
  license-list-data v3.29.0 (`31ba1a5`): CERN-OHL-W/S/P-2.0, plus Apache-2.0,
  CC-BY-SA-4.0, CC-BY-NC-ND-4.0 and GPL-2.0-only, which solid manifests cite in
  attribution. They are pinned by `licenses.lock.json` (sha256, git blob id, size) and
  covered by a lock test. `classify_license_text` normalises (NFC, whitespace) and
  folds three documented GitHub-catalogue spellings (`DOCUMENTED_VARIANTS`). It then
  returns canonical, notice (a short CERN-OHL v2 notice; a malformed URL is a finding),
  mismatch (naming the closest canonical body) or unjudged.
- **`y4d-spec check`** runs it on every LICENSE/COPYING a cartridge ships
  (`structure.shipped_license_bodies`, `CartridgeResult.license_bodies`). Findings are
  **notes**, so the exit code is unchanged. The summary line gains
  `licence-body: files=N canonical=C notices=S mismatched=M unjudged=U` when a licence
  file was checked.
- **`y4d-spec license-body` / `fc-spec license-body <file|dir> [--declared ID]`** run
  the same check on any tree, including a commons root LICENSE, which belongs to no
  cartridge. fc-spec had no licence check before. Both exit 0 whatever they find, and
  2 when there is nothing to check.

#### Whole-commons false-positive analysis (2026-10-10)

solid `b299908` (after #177): 52 files, 15 canonical, 27 notices (all with the one-slash
`https:/cern.ch/cern-ohl` URL), 10 mismatched (the 184-line reworded W text, closest
canonical CERN-OHL-W-2.0 at 24%). soft `c7edcd9`: its one LICENSE (the root) is the same
reworded text. Nothing healthy was flagged: every flagged file is a real defect, and
the PR records the per-file list. Under `y4d-spec check` over solid's 512 top-level
cartridges: `failures=0`, notes 36 → 72.

**Flip condition.** Mismatches and malformed notice URLs become failures in a separate
change once the replacement texts (lane licB, in solid, soft, fashion-cabinet and
yantra4d) have merged and a re-run over both commons' `main` prints `mismatched=0` and
no URL note. Unjudged stays a note.

### One digest, one projection: project from the canonical document (SEM-1 §1, package 0.10.0, lane P6-PROJFIX) — projection version 3

BREAKING for id consumers: every shell and submodel id is now `…/p3`. No store is live yet
(asset-shells is not deployed), so no stored shell moves; asset-shells accepts p3 next to
p1 and p2.

Finding F1 of lane P6-ASM. An assembly's shell id hashes the **canonical** document
(GOC-1 §3.1: `20.0` and `20` hash the same), but the projection read the document as
written. A cartridge parameter written `20.0` projected `xs:double` in
BillOfMaterials → Parameters, while asset-shells re-projecting the stored
`AssemblyDocument` blob (canonical JSON, so `20`) got `xs:integer`. The digest was the
same and the bytes were not, under one id: a latent 409.

#### Fixed

- **Assemblies.** `project_assembly` projects the canonical document
  (`normalize_numbers`), the same form the digest hashes and the blob stores. A standard
  part's parameter values come from its resolved identity, so they are normalised too.
  A whole number's `valueType` now follows its canonical value whatever the spelling.
  The goldens do not move: the drift guard reports `drifted=0 immutable_drift=0` at
  projection version 2, because every fixture already writes whole numbers as integers.
- **Material cards, same hazard.** A card's shell id hashes the canonical card
  (`content16`), but the card was projected as written. So a card reserialised by a tool
  that writes `220` for `220.0` (any JavaScript `JSON.stringify`) had the same id and
  different bytes. `MaterialProjection` now projects `normalize_numbers(card)`. This one
  moves golden bytes: in `bambu-tpu-95a`'s `MaterialData`, six whole-float values go from
  `xs:double` to `xs:integer`. They are `nanoscale.glass_transition_temp`,
  `thermodynamics.glass_transition_temp`, `melting_temp` and `yield_strength`, and
  `am_compensations.clearances.press_fit` and `minimum_features.hole_diameter`. The drift
  guard therefore refused the refresh at version 2 (`immutable_drift=1`, on
  `…/sm/material/bambu-tpu-95a/d97e07cfc05d7329/p2/MaterialData`), so
  **`PROJECTION_VERSION` is 3**. All 18 goldens are refreshed. Apart from the version in
  their ids and extension, only those six `valueType`s change.
- Package 0.10.0.

#### Added

- `tests/test_projection_canonical.py`:
  - F1 reproduced on both paths: the golden refresh, and the blob →
    `EnvironmentCartridgeResolver` → `build_assembly_environment` round trip. It covers
    a cartridge parameter (`z0_z_joint.c_end`) and a standard-part parameter
    (`u0.length_mm`).
  - The property `project(doc) == project(canonical(doc))`, byte for byte, over every
    assembly fixture (A, B, the kinematic gantry) and every material card fixture
    (`bambu-tpu-95a`, `manta-cruda`). Each is checked with every integer respelt as a
    float and with two seeded random halves.
  - A respelt cartridge manifest mints a new id, because a cartridge id hashes file
    bytes, so it cannot collide.

#### Not changed

- The validator checks a fabrication-capability value against its vocabulary's
  `value_type` as written, so `capability_profile.toolhead_count: 1.0` is a finding
  ("is not a integer") while `1` passes. No shell is minted, so it fails visibly and
  cannot cause a 409. It is reported, not changed here.

### The golden assembly A is the full Voron 2.4-class 350 motion system (Phase 6, lane P6-ASM)

Test fixtures and goldens only; no projection, schema, grammar, gate or validator change.

#### Changed

- **Fixture A** (`tests/fixtures/assembly-golden/commons/assemblies/voron-2-4-class-350-motion-frame/`)
  is solid #164's posable A: 235 components, 292 mates, 25 joints (driven `x_carriage`,
  `gantry_y`, `gantry_z`, bound to Klipper's `corexy` axes; followers for the right Y block,
  three Z blocks, the CoreXY motors and the Z drives; eight passive), 10 belt paths, 23
  poses. Digest `cb80b679…` (was the phase-4 static subset, `8172f814…`).
- **Fixture commons:** the ten cartridges the new A uses are copied in (`z-drive-housing`,
  `bed-extrusion-mount`, `corner-idler-bracket`, `z-joint`, `z-belt-clamp`, `xy-joint`,
  `ab-front-idler`, `ab-drive`, `toolhead-proxy`, `x-carriage`); the five the old A used
  (`tslot-corner`, `tslot-2020`, `endstop-mount`, `chain-mount`, `nema-bracket`) and their
  golden cartridge shells leave. NOTICE.md records each source.
- **Goldens:** A's projection (`golden/voron-2-4-class-350-motion-frame.aas.json`, still
  projection version 2: the drift guard reports no immutable drift) and A's golden pose file
  (`poses/voron-2-4-class-350-motion-frame.poses.json`, 23 poses: the file P7-VIEW
  reproduces) are regenerated by the two refresh scripts.
- **Tests:** the A expectations follow (digest, counts, a `motor_l` standard node); A is
  checked as a posed machine (`test_golden_a_poses_over_the_whole_sweep_with_constant_belts`)
  and B stays the rigid golden. The external-component BoM node is now projected from a
  small in-test document, since neither golden carries an external design any more (A's
  toolhead is the original `toolhead-proxy`, owner decision D3). The checkbox read-back test
  uses `z-joint`'s `mirrored`.

### Collision envelopes for MGN9 and the 6 mm XY idler; the toolhead mount key (Phase 6, lane P6-XCAR)

Additive catalog and vocabulary data; no schema, grammar, gate or validator change.

#### Added

- **Envelopes** (ASM-1 §3.7, for `--collision`), each from the entry's cited dimensions:
  `mgn9-rail` (the 9 × 6.5 section, HIWIN WR × HR, over `length_mm`); `mgn9h-carriage` (a
  top slab and two skirts down to HIWIN H1 = 2 that leave the 9 mm rail channel open, as
  `mgn12h-carriage`; the entry now cites `rail_width` 9, HIWIN WR); `gt2-idler-20t-6mm`
  (the OD 18 cylinder over `width_mm`). The Y and Z rails of a 2.4-class assembly and the
  XY joints' toothed idlers are no longer `collision-unchecked`.
- **Vocabulary** (`interface-sizes.standard-parts.json`): **`toolhead-mount-20x20-m3`**, the
  face where a printer toolhead (or a stand-in body for one) bolts to its X carriage: four
  M3 on a 20 mm square, the MGN12H's own pattern (HIWIN). Used by the commons
  `x-carriage` and `toolhead-proxy` cartridges.
- **Tests** (`tests/test_catalog_xcarriage_envelopes.py`): an MGN9H on its rail and the
  6 mm idler on its M5x40 do not interfere beyond the declared bore overlap; the block's
  envelope stays clear of the rail's at every station along it; the new key is in the
  vocabulary.

#### Not added

- Flange envelopes for `gt2-pulley-16t-5mm` and `gt2-pulley-20t-9mm`: no source this lane may
  read states the flange diameter unambiguously (P6-ZBED's MISUMI F/E question stands).
- No 6 mm belt-end clamp key: a jaw that receives a `gt2-belt-6mm` end carries that key,
  female, which mates the belt's own `end_a` / `end_b` (male) as they are.

### `bearing-f695` as a smooth belt via: its running diameter (ASM-1 §9, lane P6-GANTRY)

Catalog data and tests only. #45 gave the two GT2 entries a `belt_engagement`; a 2.4-class
gantry's A/B belts also run round F695 stacks (Voron 2.4r2 build guide, cited by page only:
pp. 65, 69, 97, 99), so a belt path through one needs the bearing's.

#### Added

- **`bearing-f695.belt_engagement`**: `running_diameter` 13 (NSK F695ZZ, D), `center`
  [0, 0, 4], axis +z. The mid-plane is **a convention**: the plain-face junction of the
  guide's flanges-outward pair, so a via may name either bearing of the pair and lands on the
  same circle. A path adds the belt's side offset: teeth 13 + 2 × 1.014 = 15.028, back
  13 + 2 × 0.506 = 14.012 for the 2 mm GT2 section.
- **Tests** (`tests/test_catalog_f695_belt.py`): the entry's cited diameter and junction
  plane; `effective_diameter` gives 15.028 / 14.012; a belt turning 90° round an M5x40 →
  shim → F695 → F695 → shim stack measures two spans plus a quarter of the effective circle
  for either side and either bearing of the pair; a belt without the side's offset is
  refused; anchors 1 mm off the junction fail planarity. No golden moves: no fixture
  assembly places an F695.

### The 2.4 gantry's standard parts: MGN9, the A/B belt, the XY-joint idler (Phase 6, lane P6-GANTRY)

Additive catalog, vocabulary and schema-enum data; no grammar, gate or validator change.
Facts cite the HIWIN MG series table, SDP/SI's Technical Section, Pfeifer's belt-profile table
and a retailer listing; the Voron 2.4r2 build guide (GPL-3.0) and the VORON 2.4 sourcing
sheet are cited by page and row only, and none of Voron's geometry is used.

#### Added

- **`mgn9-rail`** (HIWIN MGN9: WR 9, HR 6.5, P 20, E 7.5, M3x8): `track` (`mgn9-rail`,
  male, sym 2), `base_first_hole` and the new **`base_at_station`** (`tslot-2020-6mm`, male,
  sym 2, at `base_station_mm`, so a rail set back 25 mm from an extrusion end, guide p. 88,
  mates the extrusion's slot station). `length_mm` defaults to 400, the 350 build's Y rail
  (sourcing sheet).
- **`mgn9h-carriage`** (HIWIN MGN9H: H 10, W 20, B 15 × C 16, M3x3, L 39.9): `top`
  (`mgn9-carriage`, female, sym 2: the pattern is a rectangle) and `rail_way` (z −3.5).
- **`gt2-belt-6mm`**, category **`belt`** (class: Gates PowerGrip GT2 2MR, 6 mm, the A/B
  belts, guide p. 131 and sourcing sheet LL-2GT-6): pitch 2, width 6, height B 1.52, tooth
  depth T 0.76 (Pfeifer 2MR/PGGT2), pitch-line differential U 0.254 (SDP/SI Table 4), and the
  derived `teeth_side_offset` 1.014 and `back_side_offset` 0.506 that ASM-1 §9 (v1.3) belt
  paths use on smooth vias. `end_a` / `end_b` (`gt2-belt-6mm`, male, sym 1) on the pitch
  line. The belt facts sit in the ASM-1 §9 `belt` block.
- **`gt2-idler-20t-6mm`** (class: Motedis listing, 20 T, Ø5 bore, 6 mm belt, OD 18, 9 wide;
  `belt_engagement.pitch_diameter` 12.73, SDP/SI Table 33): the XY joints' toothed idlers (guide pp. 98, 100;
  the sourcing sheet lists 6 mm toothed idlers there). Same interfaces as
  `gt2-idler-20t-9mm`; belt mid-plane at `width_mm` / 2, a convention.
- **Vocabulary** (`interface-sizes.standard-parts.json`): `mgn9-rail`, `mgn9-carriage`.
- **`standard-part.schema.json`**: category `belt` (the line #45 also added; merged cleanly).
- **Tests** (`tests/test_catalog_gantry.py`): a C extrusion → MGN9 rail at its 25 mm setback
  → MGN9H block → an XY joint framed as the commons cartridge `xy-joint` frames it → M5x40 →
  shim → F695 → F695 → shim between the joint's floor and roof, and M5x40 → 6 mm idler, close
  and put the stack on the low belt level (22 above the C) and the idler on the high one
  (31); the block runs along the rail; the mirrored joint swaps the levels; a roof 1 mm low
  fails closure; an MGN12H block on an MGN9 rail, an MGN12-pattern part on an MGN9H block and
  a belt end in a bore are refused. The axis audit covers the new idler's bore.

### The 350 build plate and its M3 T-nut (Phase 6, lane P6-ZBED; owner approval 2026-10-04)

Additive catalog and vocabulary data, plus the schema category `plate` (coordinator-approved
one-liner); no grammar, gate or validator change. The guide gives the bed's mounting but not the plate's size, so the plate is cited from vendor
listings, as the frame lengths were.

#### Added

- **`bed-plate-350`** (class): 355 × 355 mm cast aluminium (Spool3D, LDO via DREMC and
  HoneyBadger via Fabreeko agree). `thickness_mm` 8–10 by maker, default 9.525 (3/8 in:
  HoneyBadger, West3D); `standoff_mm` defaults to a DIN 466 M4 thumb nut's 9.5 (Aspen
  Fasteners), the guide's spacer (p. 58). Four mount interfaces (`m3-screw-joint`, male) on
  the rail lines x = ±65 (p. 20; the plate centred on them is a convention) under the
  spacers, each with `travel` along its rail over its half of the plate: no listing
  publishes the hole pattern, so a mate offset sets each hole. Envelope: the outline over
  the thickness. The alloy (ATP5, MIC6, 5083) varies by maker and is not stated as a fact.
- **`tnut-2020-m3`** (MISUMI HNTAP5-3: M3; 15 × 8 body): `slot` (`tslot-2020-6mm`) and
  `thread` (`m3-screw-joint`), as `tnut-2020-m5`.
- **Vocabulary:** `m3-screw-joint`.
- **`standard-part.schema.json`**: category `plate` (after `structural-profile`), for the
  build plate.
- **Tests** (`tests/test_catalog_bed_plate.py`): the bottom of the 350 cube, the two bed
  rails on four `bed-extrusion-mount` plates, four M3 T-nuts and the plate close with no
  warning; the plate lands centred between the rails, 9.5 above them, its front edge 38
  behind the frame's front face (p. 60), inside the uprights; a hole station that disagrees
  with its nut fails closure; a hole beyond the plate is an `offset` error.

### The Voron 2.4-class Z drive, Z belt and bed hardware (Phase 6, lane P6-ZBED)

Additive catalog and vocabulary data; no schema, grammar, gate or validator change. Phase 6 (D1) models the full 2.4 motion system, the four Z drives and
the bed included, with belts as declared paths (ASM-1 §9, P6-JOINT). Facts cite datasheets
and listings; the Voron 2.4r2 build guide (GPL-3.0) is cited by page and section only, and
none of its geometry is used.

#### Added

- **`gt2-pulley-16t-5mm`** (class; MISUMI GPA 2GT: P.D. 10.19, O.D. 9.68, 6 mm belt, L 18,
  W 10.3; Gates 2MR-16S 0.401 in), **`gt2-pulley-20t-9mm`** (class; MISUMI GPA: P.D. 12.73,
  9 mm belt, L 21, W 13.3) and **`gt2-pulley-80t-5mm`** (class; Spool3D listing: 5 mm bore,
  overall 18, hub 8, flange 54.7; Gates 2MR-80S: P.D. 2.005 in = 50.93). Each carries a
  `belt_engagement` (ASM-1 §9): the cited `pitch_diameter` (on the 2 mm GT2 circle, N·2/π)
  and the belt mid-plane's centre, derived from cited lengths (`plane_note` says how). Interfaces `bore` (face A, the hub end) and `bore_b` (face B,
  the flange end), so a pulley mounts either way round: the 16-tooth on the NEMA 17 shaft
  (`nema-17-shaft-5mm`), the 20- and 80-tooth on the Z drive's output shaft
  (`z-drive-pulley-hub-5mm`). 80 / 16 = 5:1 (guide pp. 33, 38).
- **`bearing-625`** (SKF 625: 5 × 16 × 5): `outer_race` (`bearing-625`, male) and `bore`
  (`bearing-625-bore`, female, at face B), framed as `bearing-608`.
- **`shaft-5mm`** (MISUMI SFJ D5 g6, L 10–400; default 60, the guide's 5x60, p. 32):
  journals `journal_a/b/c` (`bearing-625-bore`, male) and pulley hubs `hub_a` / `hub_b`
  (`z-drive-pulley-hub-5mm`, male) at station parameters whose defaults are the commons
  `z-drive-housing`'s (conventions).
- **`gt2-belt-9mm`**, the open Z belt (category `belt`; its `belt` block from Gates 2MR
  long-length belting, 17195 p. 90: pitch 2, width 9, height 1.52, tooth depth 0.76): `end_a` / `end_b`
  (`z-belt-gt2-9mm-clamp`, male, sym 2) on the back face at the clamp stations;
  `length_mm` defaults to the guide's minimum cut length for the 350 (1200, p. 111). The
  pitch-line differential is not cited, so the teeth-/back-side offsets are not stated; the
  Z path runs teeth-on-toothed parts only.
- **`gt2-belt-loop-188mm`**, the Z drive's reduction loop (category `belt`, no interfaces):
  `belt.loop_length` 188 (guide p. 34), width 6 (the Voron 2.4 motion set's Gates loop),
  pitch 2, height 1.52, tooth depth 0.76 (Gates 17195 p. 90); 94 teeth.
- **`bhcs-m5x10`** and **`bhcs-m5x16`** (ISO 7380-1; Keller & Kalmbach): `head_seat` only.
  The guide fixes the Z drives and the bed extrusions with M5x10 (pp. 19, 42–43) and the
  frame's blind joints with M5x16 (p. 14).
- **Envelopes** (ASM-1 §3.7, for `--collision`): `bearing-625`, `shaft-5mm`, `bhcs-m5x10`,
  `bhcs-m5x16` and `gt2-pulley-80t-5mm`, each from its cited dimensions. The 16- and
  20-tooth pulleys have none (no flange diameter cited), and the belts have none (paths).
- **Vocabulary** (`interface-sizes.standard-parts.json`): `bearing-625-bore`,
  `z-drive-pulley-hub-5mm`, `z-belt-gt2-9mm-clamp`.
- No schema change: the `belt` category, the `belt` and `belt_engagement` blocks and
  minItems 0 for belts arrived with ASM-1 §9 (0.7.0, P6-JOINT); this lane's entries use them.
- **Tests** (`tests/test_catalog_z_drive.py`): (i) a bottom corner — upright, two
  horizontals by blind joints, the Z drive housing framed as the commons cartridge
  `z-drive-housing` frames it, keyed into both bottom slots, T-nuts and M5x10s, three 625s,
  the shaft through all three (two closed cycles), the 20- and 80-tooth pulleys, the NEMA 17
  and its 16-tooth pulley — closes; the reduction pulleys are coplanar at the 40.8 mm centre
  distance that closes a 188 mm loop within 0.05 mm; a bearing seat or a corner station 1 mm
  off fails closure; (ii) the same upright's top corner with `corner-idler-bracket`: the Z
  idler and the Z pulley share one belt plane and one vertical; (iii) a 9 mm belt end in
  `z-belt-clamp`'s jaws on a gantry beam; (iv) `bed-extrusion-mount` holding a bed
  extrusion square, flush and butted; (v) the whole 350 frame cube at its cited cut lengths
  (530 uprights, 470 horizontals, 16 blind joints; Spool3D and LDO kit listings, guide
  pp. 13, 20) with a Z drive at each bottom corner, keyed into both bottom horizontals (into
  the x-running ones by a v1.4 mate offset of ∓160, since they carry the bed rails' station
  170), and both bed rails on four bed mounts —
  64 + 6 components close; a 471 horizontal or a 469 bed rail fails; (vi) ASM-1 §9: the
  16 → 80-tooth loop declared as a closed path in the Z drive closes at 188.006 mm with no
  `path-length` warning, and 2 mm further out it warns at the open-belt formula's length.
  Negative controls for every new key.

### `--collision`: rigid-body interference at every pose (ASM-1 §3.7, package 0.9.0)

Phase 6c, lane P6-JOINT. `--collision` is no longer a stub. The phase-4 lanes' scratch clash probes
(P4-ASM2's render probe and P4-AUTH-E's `authe_probe_clash.py`) are promoted into the
keystone.

#### Added

- **`y4d_spec.assembly.collision`.** Bodies:
  - cartridges are rendered at the assembly's parameters (full injection, every part the
    component produces);
  - standard parts and external designs use their `envelope`.

  They are placed at home, at every limit and at every Halton sample of the sweep. Pairs
  whose boxes overlap are intersected (OCCT common), once per relative placement.

  An overlap above 1 mm³ (a convention: the phase-4 probes' bar) is a `collision` error,
  unless `allowed_overlaps: [{a, b, max_mm3, reason}]` declares it. Other findings:
  - `allowed-overlap-unused`, `collision-unchecked` (warnings);
  - `allowed-overlap` (errors).

  `report.collision` is `checked`, `partial` or `unavailable`, never a silent pass. The
  JSON report adds `collision_pairs` and `collision_unchecked`.
- **Catalog `envelope`** (`standard-part.schema.json`, catalog rule 10): boxes and
  cylinders, each naming the cited `dimensions` it is built from. Entries with one:
  - extrusion, rail, carriage, NEMA 17, the GT2 pulley and idler;
  - the 608 and F695 bearings, shim, shaft and the two M5 screws;
  - prop, stack, antenna and PSU.

  The rest are listed in docs/STANDARD_PARTS.md with the missing fact.
  `mgn12h-carriage` gains the cited `rail_width` (HIWIN WR 12).
- **External `envelope`** (numbers only): an original proxy body (D3).
- **Tests** (`tests/test_assembly_collision.py`):
  - a slider driven into a stop fails at `slide@upper` with exactly 2000 mm³;
  - an allowance passes within it and fails above it;
  - an unused allowance warns;
  - a body-less component is named;
  - a rendered cartridge against a catalog envelope.

#### Changed

- **Fixture A's digest moves** `35867ffd…` → `8172f814…`, through catalog digests (an
  ordinary refresh; `PROJECTION_VERSION` stays 2).


### Stations on the mate: `offset` and interface `travel` (ASM-1 §9 v1.4, package 0.8.0)

P6-ZBED found that `extrusion-2020` has one `slot_station_mm` shared by its eight slots, so
two parts on one extrusion at different stations could not both mate. The full 2.4 hits
this constantly. The coordinator approved the fix on 2026-10-04. Lane P6-JOINT.

#### Added

- **`mate.offset: {side?, axis, value, note?}`.** The named side's interface frame
  (default `a`) slides `value` mm along its own axis before the mate is formed: a
  prismatic joint fixed at that value (`H(F)·J(value)`). A mate carries an offset or a
  joint, never both (schema).
- **Interface `travel: {axis, range}`** (catalog: frame-grammar bounds; external:
  numbers), with two findings:
  - an `offset` error when an offset runs along another axis or leaves the range (never
    clamped);
  - an `offset-unchecked` warning when the interface declares no travel.
- **Catalog lane rule 7** evaluates every `travel.range` bound at each parameter point and
  requires lower < upper.
- **`extrusion-2020`**: every `slot_*` interface travels along x (the extrusion axis,
  toward end B) over the slot's run, end A to end B, measured from the station. This adds
  no new number.
- **`Mates`** carries `OffsetSide`, `OffsetAxis` and `OffsetMm` on a mate with an
  offset. Nothing is written for a mate without one, so there is no projection-version
  bump.
- **Tests** in `tests/test_assembly_offset.py`:
  - two T-nuts on one slot at different stations;
  - side b;
  - the run's bounds;
  - the wrong axis;
  - undeclared travel;
  - offset XOR joint;
  - parity with `slot_station_mm`.

#### Changed

- **Fixture A's digest moves** `296caa36…` → `35867ffd…`, through `extrusion-2020`'s
  catalog digest. This is an ordinary refresh: `PROJECTION_VERSION` stays 2.


### Kinematics: joints, axis bindings, belt paths, the pose sweep (ASM-1 §9, contract v1.3, package 0.7.0) — projection version 2

Phase 6 of the Voron live-twin programme, lane P6-JOINT. It applies owner decisions D1–D5
(2026-10-04): belts are declared paths (D1), there is one logical Z joint with followers
(D2), and forward kinematics live in the keystone as the reference and in the viewer,
never in pravara (D4). The contract lands as **ASM-1 §9**, because §8 remains the frame
authoring gate. Everything is optional: assemblies A and B validate unchanged, with one
pose each.

#### Added

- **Joints on mates** (`assembly.schema.json` `mate.joint`; `y4d_spec.assembly.kinematics`):
  - `prismatic` (mm) or `revolute` (degrees) about `x`/`y`/`z` of side a's interface
    frame;
  - value 0 is the mate;
  - `T_b = T_a · H(F_a) · J(q) · Flip · Rz(θ) · H(F_b)^-1`;
  - three roles: **driven** (`home`), **follower** (`follows: {terms, offset}`), and
    **passive** (`passive: true`, measured: its mate only closes a cycle, with the degree
    of freedom free).
- **Machine-axis bindings** (`machine: {kinematics, axes: [{axis, joint, scale, offset}]}`):
  identity by default; only a driven joint may be bound.
- **Belt paths** (`paths[]`; `y4d_spec.assembly.paths`):
  - vias are pulleys and idlers with a `belt_engagement` (`wrap` ccw/cw, `side`
    teeth/back) or clamp anchors;
  - the path must be planar at home (0.5°, 0.5 mm, conventions);
  - the pitch-line length is reported at every pose. The tests prove it against the
    textbook open-belt and crossed-belt formulas;
  - `path-length` warns on a spread above 0.1 mm across the sweep, or a loop more than
    0.5 mm off its catalog `loop_length` (conventions);
  - the belt's catalog identity enters the digest (`path_parts`) only when a document
    declares paths.
- **The pose sweep** in `assembly check`, run once home passes:
  - home, each driven joint's limits, and `--pose-samples N` (default 16, a convention)
    Halton samples, seed 1;
  - new findings: `joint`, `machine`, `pose-closure`, `joint-limit`, `path` (errors) and
    `path-length` (a warning);
  - the report gains `joints`, `poses` and `paths`; the summary line gains
    `joints= poses=ok/total paths=`;
  - the 21 poses of the 14-component fixture run in about 0.08 s.
- **The reference forward kinematics.** `pose(doc, resolver, joint_values)`,
  `pose_from_axes(...)`, `compile_kinematics`, `golden_poses(_json)` and
  `y4d-spec assembly poses`.
- **Golden pose files** (`hyperobjects.assembly-poses` 1.0.0):
  - every computed number is a string in the canonical fixed format (6 decimals, ties
    away from zero, which is JavaScript's `toFixed(6)`);
  - a `tie_guard` lists the near-boundary entries;
  - `scripts/refresh_pose_golden.py [--check]` is a new CI step;
  - goldens exist for A, B and the new `tests/fixtures/kinematics/kinematic-gantry` (a
    passive carriage closing a cycle, an X carriage, a follower pulley, a closed GT2 loop).
- **Catalog** (`standard-part.schema.json`, `hyperobjects_standard_parts`):
  - category `belt` and a `belt` block: `pitch` and `width`, plus optional `height`,
    `tooth_depth`, `pitch_line_differential`, `teeth_side_offset`, `back_side_offset` and
    `loop_length`. A belt may have no interfaces;
  - an optional `belt_engagement` holding exactly one of `pitch_diameter` and
    `running_diameter`, plus `center`, `axis`, `parameters` and `plane_note`;
  - `belt_engagement()` and `belt_facts()`, and catalog-lane rule 9.
- **`gt2-pulley-20t-5mm` and `gt2-idler-20t-9mm`** carry `belt_engagement`:
  - pitch diameter 12.73 mm, cited from the Gates 20-2MR-PS-4 stock-pulley table via
    CMT Co. (= 20 × 2 / π);
  - the mid-planes (pulley z = 8; idler z = width / 2) are labelled conventions.
- **`--standard-parts` is repeatable** (`FirstOfResolver`): directories are tried in order.

#### Changed

- **`PROJECTION_VERSION` 1 → 2.** Every assembly shell gains the **`Kinematics`**
  submodel (MADFAM `smt/assembly-kinematics/1/0`): joints, axis bindings, paths and the
  pose sweep. It is not an extension of `Mates`: followers and paths span several mates.
  The drift guard refused the new bytes under the p1 ids until the bump. All 13
  projection goldens were refreshed.
- **`gt2-idler-20t-9mm`** no longer cites guide pp. 98/100. The XY-joint idlers carry the
  6 mm A/B belt (guide p. 131); this entry keeps p. 8 and p. 48 (Z).
- **Fixture A's digest moves** `24322cc0…` → `296caa36…`, through the pulley's catalog
  digest. This is an ordinary refresh, not immutable drift.
- `y4d_spec.assembly.validate` is split: the §9 steps live in `sweep.py`, and the mating
  tolerances in `tolerances.py` (still re-exported).


### Graph engine Wave D re-vendored: graph format 1.1 (lane P8-ENGINE, 2026-10-04)

The vendored Yantra4D graph engine (`src/y4d_spec/graph/`) moves in lockstep with the
platform's Wave D. Byte-identical copies of `graph_engine.py`, `graph.schema.json` and
`graph-node-catalog.json`; `graph.lock.json` is re-pinned. No change to the parity bar,
the projection or any gate threshold.

#### Added

- **Graph format 1.1.** `{"expr": ...}` inputs in the safeFormula dialect, top-level
  `parameters` (the manifest ids a graph reads, with defaults and an option `map`) and
  ordered `derived` values; the nodes `select`, `reflect`, `profile_polyline` and a
  bounded `revolve` (angle in (0, 360], axis in the profile plane, no axis crossing,
  1000 mm reach, valid positive-volume result).
- **`tests/fixtures/y4d/graph-twin-expr`**, the 1.1 golden twin. A script and a graph
  exercise every new feature, are compared under `--parity` at the defaults and two
  presets, and are wired into CI's self-check step.

#### Changed

- **G-DEADPARAM learns the expression door.** In a `.graph.json` mode, a manifest
  parameter is now also alive when the graph declares it in its own `parameters` object
  (`rules.graph_expression_parameters`). The transpiler refuses a declaration that no
  expression reads, so a declared id is a read one.


### M5 idler hardware and the 2020 blind joint (owner instruction 2026-10-04, lane P4-AUTH-E)

Additive catalog, vocabulary and schema-enum data; no grammar, gate or validator change.
The owner asked for a GT2 20-tooth idler, its M5 screws and a Z-idler corner bracket's
hardware (a Voron-style top corner), and for the F695 + shim stack, catalogued now and placed
once an assembly models a gantry. Facts cite datasheets; the Voron 2.4r2 build guide
(GPL-3.0) is cited by page and section only, and none of its geometry is used.

#### Added

- **`bhcs-m5x30`** (ISO 7380-1; Keller & Kalmbach: d 5, l 30, dk 9.5, k 2.75, s 3) and
  **`shcs-m5x40`** (ISO 4762; d 5, l 40, dk 8.5, k 5, s 4, b 22): `head_seat`
  (`m5-clearance-hole`, male) and `journal` (`m5-bolt-axle`, male, at the convention
  `journal_offset_mm`). One entry per length: ISO lengths are discrete.
- **`gt2-idler-20t-9mm`** (class; KB-3D listing of Gates G2GT-I-20-9: 20 T, Ø5 bore, 9 mm
  belt, 14 mm overall; Makersupplies: OD 18): `bore` (`m5-bolt-axle`, female) and
  `face_a` / `face_b` (`m5-axle-stack-face`, neutral). `width_mm` defaults to the Gates 14.
- **`bearing-f695`** (NSK F695ZZ: 5 × 13 × 4, flange 15 × 1): `bore`, `flange_face`,
  `plain_face`, and `outer_race` (`bearing-f695`, male, under the flange).
- **`shim-5x10`** (DIN 988; Keller & Kalmbach: d1 5, d2 10; 0.1–1.5 mm): `bore`,
  `face_a`, `face_b`; `thickness_mm` defaults to 1, a convention (the guide names none).
- **`tnut-2020-m5`** (MISUMI HNTAP5-5 post-assembly nut: M5, thread length 5, 15 × 8):
  `slot` (`tslot-2020-6mm`, male, sym 2) and `thread` (`m5-screw-joint`, female).
- **`extrusion-2020`: the blind joint.** `end_a_blind` / `end_b_blind` (male) and eight
  side stations `blind_{xp,xn,yp,yn}_{a,b}` (female) at the new `blind_station_mm`
  (default 10, flush corner), key `tslot-2020-blind-joint-m5`, symmetry 4. The ten
  existing interfaces are unchanged. This closes P4-ASM2 finding 2 for this joint: a butt
  joint off its station now fails closure. The access hole is not modelled (no cited
  diameter or position: MISUMI's alteration pages refuse automated reads).
- **Vocabulary** (`interface-sizes.standard-parts.json`): `m5-bolt-axle`,
  `m5-clearance-hole`, `m5-screw-joint`, `m5-axle-stack-face` (the catalog's first neutral
  key), `bearing-f695`, `tslot-2020-blind-joint-m5`.
- **`standard-part.schema.json`**: categories `fastener` and `spacer`.
- **Tests** (`tests/test_catalog_m5_idlers.py`): (i) a top corner — an upright, two
  horizontals by blind joints, a T-nut, the corner idler bracket framed as the commons
  cartridge `corner-idler-bracket` frames it, keyed into the other horizontal and the
  upright, its M5x30 and the idler — closes and places every part; a blind station 1 mm off
  fails closure; (ii) M5x40 → shim → F695 → F695 → shim between two host walls closes,
  flanges outward; a thicker shim fails until the walls move. The axis audit covers the
  new axis interfaces.

#### Changed

- The assembly golden for A moves only through `extrusion-2020`'s catalog digest:
  `58caf081…` → `24322cc0…` (`scripts/refresh_assembly_golden.py`).
### The projection version in every shell id (SEM-1 §1, package 0.6.0) — BREAKING for id consumers

Owner decision 2026-10-04: "go with versioning the projection into the shell id". A shell
id named a design revision but not the projection that produced its bytes, so once a store
that keeps shells immutable (asset-shells) went live, any projection change would have been
a 409 for every revision already published (P4-GRAPH decision 7).

#### Changed

- **Every shell and submodel id carries the projection version** as a path segment after
  the revision digest: `…/aas/{kind}/{slug}/{tree16}/p{N}`,
  `…/sm/{kind}/{slug}/{tree16}/p{N}/{idShort}`, materials
  `…/aas/material/{slug}/{content16}/p{N}` (and `…/sm/material/…/p{N}/{idShort}`). Solid,
  soft, assembly and material shells alike. `N` is `hyperobjects_aas.PROJECTION_VERSION`,
  `1` for this projection (the 0.5.0 projection plus the version itself). Asset, concept,
  template and standard-part ids are unchanged.
- **The shell records its version** in a `ProjectionVersion` extension
  (`xs:positiveInteger`), so a reader need not parse the id. `administration` stays the
  manifest semver.
- **BoM `DerivedFrom`** (assembly → type shell) names the type shell at the assembly's
  own projection version. The stored-shell resolver (`resolver.py`) parses versioned ids
  of any version; a pre-0.6.0 unversioned id no longer parses.
- **`aas check`**: the shell id must be versioned, its `ProjectionVersion` extension must
  state the same version (`projection-version`), and every submodel id must carry it.
- `hyperobjects_aas` 0.3.0; `ids.py` gains `PROJECTION_VERSION`, `parse_shell_id`,
  `parse_submodel_id`, `projection_extension`, `shell_projection_version`, and a
  keyword-only `version=` on every shell/submodel id function.

#### Added

- **The drift guard** (`hyperobjects_aas.drift`). When the bytes under an id the golden
  already carries change, the projection moved for the same inputs. `scripts/refresh_assembly_golden.py`
  then refuses to write, and `--check` fails, until `PROJECTION_VERSION` is bumped.
  ConceptDescription-only changes (lexicon text) are ordinary drift. `--check` is now a CI
  step.
- **Goldens for every kind of shell** (13): assemblies A and B, now also their nine solid
  cartridges (`tests/fixtures/assembly-golden/golden/cartridges/`), a soft garment
  (`sem1-garment`) and a material card (`bambu-tpu-95a`) in `tests/fixtures/aas/golden/`.
  Each records the version it was made with (ids and extension).
- `tests/test_projection_version.py`.

### The 608 idler axle: `shaft-8mm` (assembly A's idler)

Additive catalog, vocabulary and schema-enum data; no grammar, gate or validator change.
Nothing in the catalog carried a MALE `bearing-608-bore`, so a 608 (and a pulley on its
outer ring, such as the commons `idler-608`) could not reach a frame.

#### Added

- **`shaft-8mm`** (datasheet: MISUMI SFJ / PSFJ straight linear shaft, D 8 g6
  −0.005/−0.014, L 20–800 mm in 1 mm increments): a plain ground Ø8 shaft, the idler axle.
  - `host_end` → `shaft-8mm`, male, symmetry 0: end A in a host's 8 mm bore, framed at the
    host face, `host_depth_mm` from end A (a convention, default 8).
  - `bearing_journal` → `bearing-608-bore`, male, symmetry 0: where the 608's face B
    lands, `host_depth_mm + bearing_gap_mm + 7` from end A (7 = the 608's width).
    Both normals point −z, toward end A, so the bearing lies between the journal and the
    host and its face A looks at the host across `bearing_gap_mm`, whose default is one
    ISO 7089 size-8 washer, 1.6 mm (Keller & Kalmbach datasheet).
  - Retention (collars, retaining rings, the host's press or clamp fit) is not modelled.
- **Vocabulary** (`interface-sizes.standard-parts.json`): `shaft-8mm`, the Ø8 g6 shaft in a
  host's 8 mm bore, distinct from the 608's inner ring (`bearing-608-bore`).
- **`standard-part.schema.json`**: the category `shaft`.
- **Tests** (`tests/test_catalog_idler_axle.py`): the chain host bore → axle → 608 bore,
  then 608 outer ring → pulley seat, framed as the commons frames roller-bracket's 2020
  bracket bore and idler-608's seat, closes and places each part (axle end A flush with a
  web 8 mm thick, the 608's face A 1.6 mm off the host face, the pulley's top face flush
  with face A); it spins freely about the axle; a thicker host and a wider gap move the
  bearing with them; the two male interfaces cannot be swapped, a 608 does not seat in the
  host directly, and a host bore of another size refuses the axle. The axis audit in
  `tests/test_catalog_v1_1.py` covers the two new interfaces.

### Assembly AAS projection, closing-angle check, capability `process` list (ASM-1 §5–§6, package 0.5.0)

The assembly projection the asset-shells twin graph is built from, and the two keystone
findings of P4-ASM2. Assemblies A and B (solid-hyperobjects main `00e1765`, B with the camera
cage, 13 mates) validate unchanged. A's digest is the commons CI's (`58caf081…`); B's is
`96166430…` on this catalog (`f0db7bdb…` at the commons' SPEC_PIN 8c12194: #41 changed the
`fpv-frame-5in-x-225` entry, whose catalog digest enters the assembly digest).

#### Added

- **`hyperobjects_aas.assembly`** (ASM-1 §5): a checked assembly → one AAS Environment.
  Shell `aas/assembly/{slug}/{digest16}`, asset `asset/assembly/{slug}`, specificAssetIds
  `commons`, `slug`, `assembly_digest`. Submodels: `Nameplate`; `AssemblyDocument` (the
  document as a canonical-JSON `Blob`, with its digest); `BillOfMaterials` (IDTA 02011-1-1
  HSEBoM: one `Node` per component, `HasPart` from the entry node; cartridge nodes carry
  the GOC-1 `instance_id` and a `DerivedFrom` reference to the exact type shell revision);
  `Mates` (one `AnnotatedRelationshipElement` per mate: interfaces, stated rotation,
  residuals, `Validated`); `AssemblyPlacement` (4 × 4 world transforms); producers:
  `CapabilityDescription` (IDTA 02020-1-0, identifiers copied from the published template
  at the pinned `IDTA_COMMIT`); products with `requirements_rollup`: `RequirementProfile`.
  A failing assembly is never projected.
- **`hyperobjects_aas.resolver`**: `EnvironmentCartridgeResolver` resolves cartridge
  components from stored type shells (`ParametricModel`, `GeometryProvision`,
  `MatingInterfaces`, `RequirementProfile`) at the revision a node's `DerivedFrom` names;
  `component_type_shells(env)`, `assembly_document_from_environment(env)`,
  `bundled_standard_parts_dir()`. It reproduces A's and B's digests and environments byte
  for byte, and agrees with the manifest resolver on every cartridge mode of the solid
  commons (502 cartridges, 1490 modes, 3056 interfaces at the defaults, solid `00e1765`).
- **`y4d-spec aas build <assembly-dir | assembly.json>`** with `--commons-dir` and
  `--standard-parts`; **`aas check`** applies the assembly rules (the document decodes,
  validates, names the shell's slug and states its digest).
- **Golden fixtures**: `tests/fixtures/assembly-golden/` (assemblies A and B and their
  nine cartridges copied byte-identical from the commons, CERN-OHL-W-2.0, NOTICE.md) and
  the golden environments; `scripts/refresh_assembly_golden.py [--check]`.
- `hyperobjects_lexicon.capability_profile_problems`.
- MADFAM templates `assembly-document`, `assembly-mates`, `assembly-placement`,
  `capability-description`; IDTA template `capability-description` (02020-1-0).

#### Changed

- **Continuous-symmetry closing mates are checked** (P4-ASM2 finding 3b): when both
  frames declare an `x_axis`, the stated `angle_deg` must agree with the realised angle
  within 0.5° (the x-axis residual, measured on the full circle). Before, any angle
  passed on a symmetry-0 cycle. Without an `x_axis` a closing mate warns
  `angle-unchecked`. Stricter: an assembly that stated a wrong closing angle now fails.
- **`capability_profile.process` is a list** (P4-ASM2 finding 5): the
  `fabrication-capabilities` vocabulary types `process` as `array` of `processes` keys,
  the assembly schema refuses a bare string, and step 1 of `assembly check` checks the
  whole profile against the vocabulary (`capability` findings).
- **The P4-STD lexicon terms are attached** (that lane's deviation 3): `SizeKey` /
  `SizeKeyMap` → `interface-size-key`, `Frame` → `interface-frame`, `Polarity` →
  `interface-polarity`, `Symmetry` → `interface-symmetry`, a parameter's `Unit` →
  `parameter-unit`. Every cartridge environment gains these semanticIds and their
  ConceptDescriptions.
- A checkbox default written as `0`/`1` also projects as `DefaultAsWritten` (integer), so
  the GOC-1 identity survives a read-back (`custom-msh.stack_along_y` was the one case in
  the commons).
- `CommonsManifestResolver` details carry the produced parts and the manifest
  `requirements` (informative, never hashed).
- `standard_part_id` accepts a catalog key as well as an interface-sizes key.
- Package 0.5.0; `hyperobjects_aas` 0.2.0.

#### Documented, not built

- Butt joints (an extrusion end against a face) have no mate and are invisible to the
  mating rule (P4-ASM2 finding 3a); only the `--collision` stub or a planar end-face
  interface would catch them (docs/ASSEMBLIES.md, "Limits in v1").

### FPV antenna mount on the frame: rear 20 × 20 VTX seat (owner decision O3(a))

Additive catalog and vocabulary data; no grammar, gate or validator change.

#### Added

- **`fpv-frame-5in-x-225`**: `rear_vtx_mount`, the 20 × 20 mm VTX pattern (GEPRC MK5:
  "VTX mounting 30.5 × 30.5 / 20 × 20") on the top plate's UPPER face (female, symmetry 4),
  at the new parameter `rear_mount_x_mm` (default −45) — a convention, not a sourced fact,
  worded exactly like `camera_axis_x_mm`; and the dimension `vtx_hole_spacing`.
- **Vocabulary**: `vtx-mount-20x20` (in `interface-sizes.fpv.json`), cited to GEPRC MK5;
  the thread is not cited, so it is not a fact of the key.
- **Tests** (`tests/test_catalog_antenna_chain.py`): the full chain frame rear seat ↔
  antenna-mount foot (one 20 mm row, `rotation_index` 3 = the rear row) → jack seat ↔
  `sma-bulkhead-jack` → `vtx-antenna-sma` closes at back_angle 0 / 20 / 25 / 45, the two
  foot bolts landing on two of the four holes and the antenna leaning back; a foot keyed for
  another pattern, and the stack pattern, are refused.

### FPV camera cage on the frame: side plates' outer faces (owner decision O1(a))

Additive catalog and vocabulary data; no grammar, gate or validator change.

#### Added

- **`fpv-frame-5in-x-225`**: `camera_plate_left_outer` and `camera_plate_right_outer`, the
  side plates' OUTER faces on the camera side-screw axis (female: the plate's hole
  receives the screw of a part bolted on from outside; symmetry 0), and the parameter
  `side_plate_thickness_mm` (2.5, GEPRC Mark4). The outer faces stand
  `camera_bay_width_mm + 2 × side_plate_thickness_mm` apart (24 mm at the defaults).
- **Vocabulary**: `fpv-camera-side-plate-screw` (in `interface-sizes.fpv.json`): the
  camera side screw through a side plate; plate 2.5 mm, bay 19–20 mm (GEPRC). The thread
  is not cited, so it is not a fact of the key.
- **Tests** (`tests/test_catalog_camera_chain.py`): the full chain frame outer faces →
  cage ears → cage cradle ↔ camera `front_face` closes at tilt 0 / 15 / 30 / 45 / 55; the
  cage sits level and ahead of the frame, and the camera looks forward and up by the
  printed tilt; ears at the bay width (19) miss the second plate by 5 mm; a 20 mm bay
  needs ears 25 mm apart; an ear does not mate a plate's inner face.

### FPV camera chain: side plates, camera faces, two size keys (ASM-1 v1.1 follow-up)

Additive catalog and vocabulary data for assembly B (the 5-inch FPV quad); no grammar,
gate or validator change.

#### Added

- **`fpv-frame-5in-x-225`**: `camera_plate_left` and `camera_plate_right`, the side
  plates' inner faces on the camera side-screw axis (male: the plate carries the screw
  head; symmetry 0, so `angle_deg` is the camera tilt), and the parameter
  `camera_bay_width_mm` (the cited 19–20 mm; default 19).
- **`fpv-camera-micro-19mm`**: planar faces a printed part can mate:
  `side_face_left` / `side_face_right` (female, at the cited half-width), and
  `front_face` / `back_face` (male, symmetry 4). Where the side screws sit along the
  20 mm body is not published, so it is the convention parameter
  `screw_axis_to_front_mm` (default 10), not a fact.
- **Vocabulary supplement `interface-sizes.fpv.json`**: `fpv-camera-mini-21mm` (the mini
  class, cited at 21.8–22 mm; Pyrodrone, Foxeer) and `u-fl-cable-exit` (a coax route for a
  Hirose U.FL-terminated lead, Ø0.81–Ø1.37 cable, 2.5 mm max mated height; Hirose
  catalogue). Both cover options of commons selects (`fpv-camera-cage.cam_size`,
  `fpv-antenna-mount.connector`) that had no key.
- **`tests/test_catalog_camera_chain.py`**: the plates → camera cycle closes with the
  existing `camera_bay ↔ side_mount` mate at any tilt; a 20 mm bay seats a 19 mm body
  on one plate only; a cradle framed like `fpv-camera-cage`'s floor closes with the camera,
  and lens-first (`front_face`) is the face that makes it look UP by the tilt; a mini
  cradle refuses a micro camera; a cage wider than the bay (23.8 mm at the cage's
  defaults) cannot close on both plates.

### Frame grammar v1.1, gate radius, catalog and vocabulary (ASM-1 v1.1, package 0.4.0)

ASM-1 becomes v1.1.0. Every change is additive: every v1.0 manifest and assembly
validates unchanged (full-commons regression: 502 solid cartridges with `y4d-spec check`
and 516 soft ones with `fc-spec`, identical verdicts under 0.3.0 and 0.4.0).

#### Added

- **`let` on interfaces (D1)**: named derived numbers. Each is an expression, or a
  `{param, map}` lookup of a select's option value in a map of numbers.
  - Evaluated in dependency order, independent of key order.
  - Refused at check time: cycles (named in full), unknown names, a name that shadows a
    parameter or a function, and a map that does not cover the select's options exactly.
  - Accepted by the project-manifest and standard-part schemas.
- **Functions and comparisons (D2)**: `sin`, `cos`, `tan`, `asin`, `acos`, `atan` and
  `atan2(y, x)` in degrees, exact at OpenSCAD's exact angles; `sqrt`, `floor`, `ceil` and
  `round` (half away from zero); the comparisons `< <= > >= == !=`, which yield 1 or 0,
  with chains refused; and a lazy `iif(cond, a, b)`.
  - Domain errors (`asin(2)`, `sqrt(-1)`, `tan(90)`, `atan2(0, 0)`) are evaluation errors,
    never NaN.
- **Slider size keys (D3)**: `size_key {param: <slider>, map}` with exact canonical values.
  - A value with no entry has no size key.
  - The mate check names that reason (`ResolvedInterface.size_key_absent_reason`,
    `slider_size_key_miss`).
- **Version constants**: `FRAME_GRAMMAR_VERSION = "1.1.0"` and
  `FRAME_GRAMMAR_MIN_KEYSTONE = "0.4.0"`.
  - `frame_grammar_features(doc)` lists the v1.1 features a manifest uses, and
    `check_manifest` prints one note naming them and the minimum keystone.
  - An unknown call or character names the grammar version, so a newer grammar explains
    itself to this one.
- **Standard part `sma-bulkhead-jack`** (new category `connector`): a male `panel` and a
  male `coupling`, both `sma-bulkhead`. It is the part between an antenna mount's bore and
  an SMA antenna.
- **interface-sizes keys (D6)**, each cited: `tslot-3030-8mm`, `tslot-4040-8mm` (with a
  note naming MISUMI HFS8-4040's 10 mm variant, which is not minted), `nema-23-face`,
  `bearing-623` and `bearing-6900`.
- **AAS**: `MatingInterfaces` projects an interface's `let` block as a `Let` collection, so
  a service holding the stored shell can evaluate frames that read `let` names.

#### Changed

- **The frame gate's face search is progressive (D4).** It starts at 15 mm and widens ×1.5
  per step up to the part's bounding-box half-diagonal, stopping at the first ring that
  holds a face.
  - The radius used is the `search_radius_mm` residual, and the verdict message states it.
  - A verdict found within 15 mm is unchanged, so widening only turns a fail into a pass.
  - Re-gating the frames of solid-hyperobjects #111–#120 changed one verdict, from FAIL to
    ok: nema-bracket's `nema23_flat` face, at 22.5 mm.

#### Fixed

- **`bearing-608.outer_race.frame.normal` is `[0, 0, 1]` (finding C1).** The old −z normal
  placed a 608 outside a seat framed at its entrance. A placement test now puts it in the
  idler-608 seat (z 3..10).
- **`fpv-frame-5in-x-225` motor mounts**: `x_axis` points outward along each arm, through a
  catalog `let`, so a symmetry-4 clamp pod aligns at `rotation_index` 0.
- **The ASM-1 §2 example** mates the frame to the pod's `arm_clamp`, not to its
  `motor_bolt_pattern` (docs/ASSEMBLIES.md).

### Standard-parts catalog (ASM-1 §4)

#### Added

- `standard-part.schema.json` and the `hyperobjects_standard_parts` package: one JSON
  entry per COTS part under `parts/`, a loader, GOC-1 full-injection
  `resolve_parameters` (out of range is an error, never clamped), `interface_frames`
  (evaluated with `y4d_spec.frame_eval`, ASM-1 §1), and `part_digest` (sha256 of the canonical JSON, for the assembly digest).
- Fourteen entries covering ASM-1 §4's minimum set: `nema-17-48mm`, `extrusion-2020`,
  `mgn12-rail`, `mgn12h-carriage`, `bearing-608`, `gt2-pulley-20t-5mm`,
  `psu-meanwell-lrs-200`, `microswitch-d2f`, `motor-2207`, `fpv-frame-5in-x-225`
  (a COTS class, not a copied design), `fc-stack-30x30`, `fpv-camera-micro-19mm`,
  `prop-5in`, `vtx-antenna-sma`. 37 interfaces; 106 dimensions, each citing a source.
- The catalog lane runs as the third verdict of `vocab`
  (`vocab standard-parts: …`; `--standard-parts DIR` checks another directory). It checks
  schema, citations, `size_key` membership, geometry types, frame evaluation at the
  defaults and at every parameter bound, and exact unit, orthogonal axes.
- `interface-sizes.standard-parts.json`, a supplement of `interface-sizes` with eight cited
  draft keys: `tslot-2020-end-tap-m5`, `mgn12-rail`, `bearing-608-bore`, `prop-shaft-m5`,
  `battery-strap-20mm` (provisional), `meanwell-lrs-200-base-m4`,
  `meanwell-lrs-200-side-m4`, `omron-d2f-mount-m2`. The fabrication loader now merges
  `{vocabulary}.{label}.json` supplements.
- Ten draft lexicon terms for the field concepts the AAS projection needs ids for:
  `interface-polarity`, `interface-size-key`, `interface-frame`, `interface-symmetry`,
  `parameter-unit`, `assembly`, `mate`, `assembly-placement`, `standard-part`,
  `external-design-reference`. The reader and the README counts are rebuilt.
- `docs/STANDARD_PARTS.md`.

### Frame evaluator and render-time frame gate (ASM-1 §1, §8)

#### Added

- `y4d_spec.frame_eval`: `evaluate_frame(manifest, interface, params)` returns a
  `Frame(part, origin, normal, x_axis)` with unit vectors and an `x_axis` made exactly
  orthogonal to the normal. Expressions are vetted by the SEM-1 grammar check, then
  walked by hand; nothing is passed to `eval`. Parameters resolve as GOC-1 full
  injection (checkbox 1/0, select option value).
- The render-time frame gate in `y4d-spec check --render` (`y4d_spec.frame_gate`,
  `y4d_spec.frame_geometry`). It runs for every interface with a `frame`, at the
  defaults and at every preset. It uses a planar test for face types and an axis test
  for `socket`, `thread`, `threaded_socket` and `hinge`. Other types are reported as
  UNVERIFIED notes. A mismatch is a failure with residuals. The summary line gains
  `frames=P/M ok, unverified=U, failures=F` only when frames were checked.
- Fixtures `frame-plate` and `frame-plate-wrong`.

#### Unchanged

- A manifest without frames is checked exactly as before, which is every commons
  cartridge today.

### Assemblies (ASM-1 §2–§3)

#### Added

- `assembly.schema.json` (`hyperobjects_schemas.load("assembly")`). It describes a
  type-level assembly made of cartridge, standard and external components, with one
  instance per component and mates that state either `rotation_index` or `angle_deg`.
  It also carries a `capability_profile` (for producers) and the document licence.
- `y4d_spec.assembly`:
  - `validate_assembly(doc, resolver)` covers schema, resolution, the mating rule, BFS
    placement with `T_b = T_a·H(F_a)·Flip·Rz(θ)·H(F_b)^-1`, closure of every mate
    (0.05 mm, 0.5°, x-axis modulo symmetry), reachability and the
    `hyperobjects-assembly-v1` digest.
  - The `ComponentResolver` protocol, with commons-manifest, standard-parts and external
    resolvers. Parameters are checked and never clamped; frames are evaluated with
    `y4d_spec.frame_eval`; a cartridge's identity is its GOC-1 `instance_id`.
- `y4d-spec assembly check <assembly.json> --commons DIR [--standard-parts DIR] [--json]`.
  `--collision` is accepted and reported as not run, because it is not implemented in v1.
- `docs/ASSEMBLIES.md`: the document, the checks, the math with worked examples, and
  the resolver API.

### Manifest semantic fields (SEM-1 §2–§3)

#### Fixed

- `project-manifest.schema.json`: `hyperobject`, `materials`, `source` and
  `estimate_constants` were defined at the schema root, where JSON Schema ignores them.
  They now sit under `properties` and are applied. As a result,
  `hyperobject.cdg_interfaces` is validated for the first time.
- `parts` was required but not defined. It is now defined as
  `{id, label|name, render_mode?, color?, default_color?, glass?}`.
- `i18nString` declares `fr` and `pt`, following the quadrilingual ruling in RFC 0039.
- Two relaxations keep all 502 solid manifests valid, with no commons content changed:
  - `material_awareness` accepts a bare `true` (2 cartridges);
  - `materials[]` accepts `label` and `density_g_cm3` as alternative spellings
    (1 cartridge, 3 entries).

#### Added

- `parameters[].unit` (`mm`, `deg`, `count`, `ratio`, `percent`) in both the project
  and garment manifests.
- `cdg_interfaces[]` gains `frame`, `polarity`, `size_key` and `symmetry`.
  - `frame` is `{part, origin, normal, x_axis?}`. Each component is a number or an
    expression.
  - The schema requires `frame.x_axis` when `symmetry` is not 0.
- A top-level `requirements` profile with per-part overrides, in both manifests.
- `y4d_spec.semantic_rules`, which provides `interface_frame_rules` and
  `requirements_rules`. Both are wired into `check` and listed by `y4d-spec rules`.
  Vocabulary membership is out of scope here; the lexicon rule owns it.

### Lexicon contract 3 and the fabrication vocabularies (SEM-1 §4)

- **Term contract 3** (additive over 2): optional `exact_match` / `close_match` arrays of
  external identifiers — absolute IRIs, or ECLASS IRDIs as strings (identifiers only, no
  ECLASS content). The lane refuses a contract-3 field without `spec_version: 3` and an
  identifier listed in both arrays. `concept_iri(id)` derives a term's permanent IRI,
  `https://id.madfam.io/concept/{id}`; it is never stored. All 147 shipped terms are
  unchanged.
- **Five fabrication vocabularies** under `hyperobjects_lexicon/vocabularies/fabrication/`
  with a sibling schema, `fabrication-vocabulary.schema.json`: `processes` (7, mapped to
  Cotiza's codes), `material-classes` (22, cross-mapped to the yantra4d and Fashion Cabinet
  material cards and their EMMO classes), `process-parameters` (17 OrcaSlicer keys, each
  pinned to its `PrintConfig.cpp` line), `fabrication-capabilities` (13, machine-side and
  distinct from the garment `capabilities` vocabulary), `interface-sizes` (19, every
  dimension citing a public source). Labels and definitions in es/en/fr/pt, all
  `generated` (drafts) pending native review. `entry_concept_iri(vocabulary, key)` derives
  `https://id.madfam.io/concept/{vocabulary}/{key}`.
- **The fabrication lane** runs on the existing `vocab` command as a second verdict
  (`<tool> vocab fabrication: …`); `--fabrication DIR` checks another set. `--status`
  output is unchanged.
- **Vocabulary-membership rule** (`manifest_vocabulary_problems`): every interface
  `size_key` (including each value of a `{param, map}`), `requirements.process`,
  `requirements.materials.any_of` / `none_of` and `requirements.process_parameters` key —
  at the top level and per part — must resolve. Runs in `y4d-spec check` and
  `fc-spec check garment-manifest`; silent on manifests without the fields (all 502 solid
  and 516 soft manifests on 2026-10-02).
