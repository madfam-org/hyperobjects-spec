# Twin packs

> Contract `instrument.twin.v1`. Schema: `instrument-twin.schema.json` (`hyperobjects_schemas`).
> Command: `y4d-spec twin build`. Code: `y4d_spec.twin`.

A twin pack is an instrument as a program plays it: a small 3D model whose parts have names,
and a data file that says where every string, fret, key and pad is. It is built from the same
cartridges a person makes the instrument from, at the same size. A page loads it and never
computes geometry: for «string 3, fret 5» it reads a point.

```bash
y4d-spec twin build ./fretted-neck --preset preset.json --out pack/
y4d-spec twin build assemblies/fretted-neck-assembly/assembly.json --commons . --out pack/
```

| File | What it holds |
|---|---|
| `<slug>.<preset>.glb` | one node per part, named after it |
| `<slug>.<preset>.twin.json` | what can be played, evaluated at the preset |
| `PROVENANCE.json` | what it was built from, with what, and its status |

The command needs the geometry extra (`pip install "hyperobjects-spec[geometry]"`). Reading a
pack needs nothing.

## What it builds from

**A cartridge**: every part of one mode, at the preset. **An assembly** (ASM-1): every component
in its place. Its cartridges come from `--commons`, and its standard parts from the bundled
catalogue or `--standard-parts`. A standard part has no CAD, so it is drawn from its
**envelope**, the boxes and cylinders its catalogue entry builds from cited dimensions: a string
is a cylinder, a fret is a bar. A component with no envelope is refused, never left out in
silence.

A part is rendered from the mode's CadQuery script when it has one, and from its graph when it
does not, in the sandbox `check --render` uses, and goes through the same B-Rep gate.

### The preset file

```json
{ "id": "classical-650", "values": { "scale_length": 650, "fret_count": 19 } }
```

```json
{ "id": "short", "components": { "neck": { "scale_length": 630 },
                                 "fingerboard": { "scale_length": 630 } } }
```

`values` sets a cartridge over its defaults, and `mode` picks one (the first, if absent).
`components` sets an assembly's components over what the document gives them. A value may be an
object with a `value` and whatever its author records beside it, such as a source. `id` names
the files. With no `--preset` the pack is built at the source's own defaults and is called
`defaults`. Nothing is clamped: a value out of range is a refusal.

## The model

- One root node, named after the slug, that turns the cartridge's Z up into glTF's Y up. Under it,
  one node per part. In a cartridge a node is named after the part; in an assembly, after the
  component, or `<component>__<part>` when the component has several.
- Every node under the root is in the twin's frame, in **millimetres**. A node's own frame is its
  component's, so a consumer can move a string across its own axis.
- By default, positions are 16-bit integers with a step of 0.01 mm and normals are 8-bit
  (`KHR_mesh_quantization`, which three.js reads with no decoder). A part too long for that is
  centred on its node, and stepped twice as coarsely until it fits.
- Equal shapes share one mesh. There is no material: the page sets its own.
- `--tolerance` (0.2 mm) and `--angular-tolerance` (0.5 rad) set how finely curves are cut.

### Models for dimensional analysis

An instrument can be metres long and still have vibrating features a fraction of a
millimetre thick. Use `--analysis --tolerance 0.02 --angular-tolerance 0.09` to request
a mesh for dimensional analysis. With `--analysis`, the CAD mesher uses absolute
deflection in millimetres. The writer preserves the exported single-precision positions,
uses float normals and omits `KHR_mesh_quantization`. Vertices shared by two faces still
weld when their attributes agree. Before welding, components below 1e-12 in absolute
value (mm for positions, unitless for normalized directions) become positive zero.
This removes sign and roundoff differences near the coordinate planes. The source
solid is unchanged. The tessellation entry
in `PROVENANCE.json` records the profile and requested settings. The compact profile
remains the default for previews.

The angular limit is in radians. Both settings are requests to the mesher. Verify
critical dimensions against the source and check convergence before using a mesh for
physics. Increasing mesh density cannot establish that a physical instrument matches a
design.

## The data

```json
{ "contract": "instrument.twin.v1", "slug": "fretted-neck-assembly", "preset": "defaults",
  "units": "mm", "status": "unmeasured",
  "model": { "file": "fretted-neck-assembly.defaults.glb", "sha256": "…" },
  "nodes": [ { "name": "string_3", "source": { "type": "standard", "key": "instrument-string" } } ],
  "playables": [
    { "id": "string_3", "component": "neck", "node": "string_3", "role": "string",
      "sound": { "law": "equal_tempered_string", "open_note": 55, "scale_length": 650.0 },
      "movement": { "mode": "transverse_vibration" },
      "contact": { "origin": [0.0, 4.3, 7.7], "normal": [-0.0089, 0.0, 1.0] },
      "played_by": ["finger", "thumb"],
      "saddle": [650.0, 5.8, 13.5],
      "frets": [ { "fret": "fret_5", "index": 5, "note": 60, "distance": 163.0571,
                   "point": [163.0502, 4.6763, 9.1549] } ] } ] }
```

It is what the cartridges' `instrument` blocks declare ([INSTRUMENT_PARTS.md](INSTRUMENT_PARTS.md)),
evaluated at the preset and placed in the twin's frame:

- **`node`** is what to light, move or vibrate. When an assembly mates a component at the interface a
  playable touches, that component is the node: the bought string, not the neck it runs over.
- **`id`** with `component` is unique in the twin. A twin of one cartridge has no `component`.
- **A string lists every reachable fret** of the twin, with its distance from the nut, the point where
  the string crosses it, and the note it gives. The frets may come from another cartridge than the
  strings. A fretless instrument's strings have an empty list.
  For a short string, `sound.nut_fret` gives the absolute board index of the
  string’s starting fret. `crossing.fret` still names the physical fret and
  `crossing.index` is the positive semitone count above the string’s open note.
  Board fret 6 on a fifth string beginning at fret 5 is crossing 1. A full
  string omits `nut_fret` and its indices remain unchanged.
- **`movement`** always has a `mode`. A part that moves along an axis has `travel`, with the direction
  as a vector.

Positions are rounded to 0.0001 mm.

## What it refuses

It prints every reason and writes nothing when:

- a constraint of severity `error` does not hold at the preset, or cannot be evaluated (a `warning` is
  printed and kept in the provenance);
- a value is unknown or out of range, or the assembly does not pass `assembly check --collision`:
  a string that runs through a thicker fingerboard is found here;
- an `instrument` block breaks a rule of `y4d-spec check`, or the law, at the very point built;
- a part raises, renders nothing, or fails the B-Rep gate, or a component has nothing to draw;
- a playable's part is not a node of the model;
- **a fret is not where the law puts it on some string** of the twin, within 0.05 mm: a fingerboard made
  to another scale length than its neck, or one out of place;
- a bought string does not reach both ends of its line, within 1 mm;
- the output directory holds another pack's `PROVENANCE.json`. One directory holds one pack.

Exit code 0 when the pack was written, 1 when it was refused, 2 when an input does not exist or CadQuery
is missing.

## Provenance

`PROVENANCE.json` records the repository and commit of the source and of every cartridge, and whether the
checkout was clean there; each cartridge's version, licence and tree digest; the assembly's digest and
each standard part's; the preset's sha256; the tessellation; the versions of this package, Python,
CadQuery and OCP, and the sha256 of the builder's own files; and the sha256 of both files beside it.

A consumer that commits a pack pins a commit of the commons' `main` with `clean` true, and carries the
cartridges' licence with it: a pack is derived from them.

**`status` is `unmeasured`** until every cartridge in the twin says that a unit of exactly this size has
been built and measured (`instrument.measured`). An unmeasured twin is a drawing at true size. It claims nothing about how the
instrument sounds or plays.

## Where it comes from

The packer and the render step are generalised from MADFAM's own twin scripts, written for one device,
and are offered here under this repository's licence by their author.
