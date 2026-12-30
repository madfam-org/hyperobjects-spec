# The playable-part vocabulary

> `instrument-parts/1.2`. Reads 1.0 and 1.1 unchanged. Schema: `instrument-parts.schema.json` (`hyperobjects_schemas`).
> Rules: `y4d_spec.instrument`. Percussion sounds: `src/y4d_spec/instrument/gm-percussion.json`.

Some solid cartridges model a musical instrument, or one part of it: a neck, a fingerboard,
a key, a drum shell. This vocabulary lets such a cartridge say **which of its parts a player
plays, what each one sounds, how it moves, where it is touched and by what**, in an
`instrument` block of its `project.json`. Two kinds of program read it:

- a **viewer** lights the target that is next, moves the part when it is played and places a
  hand on it;
- the **twin-pack builder** evaluates the block at a preset and writes the result as data, so
  that a program asking for «string 3, fret 5» reads a position instead of computing one.

The block declares. It draws nothing and plays nothing.

It is the second vocabulary on the core of the [device controls](DEVICE_CONTROLS.md)
(`y4d_spec.part_declarations`): the same `present_when`, the same `{"expr"}` numbers, the same
parameter points and the same tie to the graph. The role names are its own. An accordion's
`button` here and a handheld's `button` there are different things in different blocks.

## 1. The block

```json
"instrument": {
  "vocabulary": "instrument-parts/1.0",
  "structure": ["base"],
  "let": { "top": "board_t" },
  "nut": { "origin": [0, 0, "top"], "toward_saddle": [1, 0, 0] },
  "playables": [
    { "id": "string_1", "part": "board", "role": "string",
      "sound": { "law": "equal_tempered_string",
                 "open_note": { "expr": "open_note" },
                 "scale_length": { "expr": "scale_length" } },
      "movement": { "mode": "transverse_vibration" },
      "contact": { "interface": "string_1_nut" },
      "saddle": ["scale_length", 0, "top + 2"],
      "played_by": ["finger", "thumb"] },
    { "id": "fret_4", "part": "board", "role": "fret",
      "sound": { "law": "equal_tempered_string", "index": 4,
                 "scale_length": { "expr": "scale_length" } },
      "movement": { "mode": "fixed" },
      "contact": { "interface": "fret_4" },
      "present_when": "fret_count >= 4",
      "played_by": ["finger"] },
    { "id": "key_c", "part": "key", "role": "key",
      "sound": { "note": 60 },
      "movement": { "mode": "hinge", "origin": [0, 60, 6], "direction": [1, 0, 0],
                    "depth": { "expr": "key_dip" } },
      "contact": { "origin": [0, 35, 6], "normal": [0, 0, 1] },
      "played_by": ["finger"] }
  ]
}
```

| Key | Meaning |
| :-- | :-- |
| `vocabulary` | `instrument-parts/1.<minor>`. A keystone that knows an earlier minor says so in a note; a role or a field it does not know is a schema failure. |
| `structure` | The parts that carry no playable: a base, a heel. A part id, or `{"part": id, "present_when": expr}`. **Every part of the cartridge is listed here or carries a playable.** |
| `let` | Named derived numbers the vectors may read, exactly as an interface's `let` ([ASSEMBLIES.md](ASSEMBLIES.md#let-derived-values)). This is how a vector reads a `select`. |
| `nut` | Where every string's vibrating length starts, and the direction in which frets are measured. Required when a part uses the string law. |
| `measured` | `{"on": day, "preset": id, "record": where}`, only once a unit has been built to that preset and measured; `record` is a file of the cartridge or an https address. **Absent means unmeasured**: the cartridge claims nothing about how it sounds or plays, and a twin built from it says so. A twin at any other size stays unmeasured too. |
| `playables` | One entry per target a player can play. |

Several playables may sit on one part. A fingerboard is one part and carries every fret; that
is why a playable has an `id` of its own beside its `part`.

### Fields

| Field | Required | Meaning |
| :-- | :-- | :-- |
| `id` | yes | The name a consumer uses for the target. Unique in the cartridge. |
| `part` | yes | The part it is on. |
| `role` | yes | One of the roles below. |
| `sound` | by role | What it sounds (section 2). |
| `movement` | yes | How it moves when it is played (section 3). |
| `contact` | yes | Where it is touched (section 4). |
| `played_by` | yes | One or more of `finger`, `thumb`, `palm`, `stick`, `mallet`, `foot`, `breath`, `bow`. |
| `saddle` | `string` only | The point where the string's vibrating length ends. |
| `label`, `present_when`, `parameters` | no | As in the device controls. A label carries `en` and `es`. |

### Roles

| Role | What it is | `sound` | `movement` |
| :-- | :-- | :-- | :-- |
| `string` | a line along which pitch follows a law | the string law, with its open note | `transverse_vibration` |
| `fret` | a mark on every string's line: where a finger may stop it | the string law, with its index | `fixed` |
| `key` | a piano or accordion key | a note | any |
| `pad` | a drum head, a cymbal, a struck face | a note or a percussion sound | any |
| `bar` | a marimba or xylophone bar | a note or a percussion sound | any |
| `tine` | a kalimba tine | a note or a percussion sound | any |
| `pedal` | a pedal | optional | any |
| `button` | an accordion button | optional | any |
| `valve` | a brass valve | none | any |
| `slide` | a trombone slide | none | any |
| `tone_hole` | a wind instrument's hole | none | `fixed` |
| `air_inlet` | lip, mouthpiece or air-channel entrance | none | `fixed` |
| `aerial` | non-contact reference on a field sensor | none | `fixed` |

**Continuous input (1.1).** A breath stream can start a wind voice without any finger
holes. Mark its entrance with `air_inlet`, `played_by: ["breath"]`. A theremin has two
independent control fields. Give each antenna its own `aerial` using `palm` or `finger`.
For an aerial `contact` marks the zero-distance reference **on the antenna**. The hand
moves in free space, the antenna stays still. The positive normal points into the
playing space. Neither role specifies a note. Breath, distance and tuning belong to the
instrument's voice. A reader that understands only discrete notes can skip these targets.
Both roles require a declaration of 1.1 or later.

A valve, a slide and a tone hole sound nothing by themselves: the note depends on the others
and on the breath. The voice determines fingering, pressure and whether an accordion
button sounds a different note on the push and the pull.

## 2. Sound

| Form | Meaning |
| :-- | :-- |
| `{"note": n}` | A MIDI note number, 0 to 127. Middle C is 60. |
| `{"percussion": "closed-hi-hat"}` | A sound of the General MIDI percussion key map (notes 35 to 81), by name. The kick of a drum kit is `electric-bass-drum`, note 36. |
| `{"law": "equal_tempered_string", …}` | A pitch that depends on where the string is stopped. |

### The law `equal_tempered_string`

```
d(n) = scale_length × (1 − 2^(−n/12))
```

`d(n)` is the distance from the nut to fret `n`, and stopping the string there raises it by
`n` semitones. A **string** states its `open_note` and its `scale_length`; a **fret** states its
`index` and the same `scale_length`.

The frame grammar has no power function. So a cartridge writes each fret's position as a
literal coefficient of its scale length (`"scale_length * 0.25084646"` for the fifth), and the
law is what checks the literal: a fret more than 0.05 mm (`LAW_TOLERANCE_MM`, the closure
tolerance of an assembly mate) from `d(n)` is a failure.

**A string is a line, and frets are marks on it.** A fretted string and a fretless one are
declared the same way; the fretless one's cartridge declares no `fret`. Strings that fan out
toward the saddle need nothing special: frets are measured along `nut.toward_saddle`, and a
straight fret divides every string it crosses in the same ratio.

### Short strings on a shared board (1.2)

An optional positive integer `sound.nut_fret` (1 through 36) on a `string` identifies
the board fret where that string starts. Use a separate nut-bearing component with
its own `nut` and its own shorter `scale_length`. A banjo fifth string starting at
board fret 5 uses the projected board scale times `2^(-5/12)`. Its `open_note` is
the pitch at that shortened nut. Omit the field for full strings.

The twin builder checks the nut fret, all earlier positions projected backwards
and all reachable frets. The named nut fret must exist. Only the reachable
crossings enter the playing data. The string ending at the saddle and the board
must still agree to within 0.05 mm.

## 3. Movement

| Form | Meaning |
| :-- | :-- |
| `{"axis": "-z", "depth": 4}` | The part moves along one axis of the model frame, in millimetres. |
| `{"mode": "hinge", "origin": […], "direction": […], "depth": 10}` | It turns about the line through `origin` along `direction`, by the right-hand rule. `depth` is how far the contact point travels: a key's dip. |
| `{"mode": "transverse_vibration"}` | It vibrates across its length. |
| `{"mode": "strike"}` | It is struck along the contact's normal and flexes back. |
| `{"mode": "fixed"}` | It does not move. |

## 4. Contact

A point and the direction that points away from the part toward the player. Either written out,
`{"origin": […], "normal": […]}`, or the frame of one of the cartridge's interfaces on the
same part, `{"interface": "fret_4"}`. A string's contact is its **nut end**; a finger may land
anywhere from there to `saddle`.

**Naming an interface says who supplies the part.** Strings and fret wire are bought: they are
`standard` components of the instrument's assembly, not parts of the cartridge. The assembly
mates them at these interfaces. A consumer of the assembly takes the component mated at a
playable's interface as the thing that is played: the string that vibrates, the wire that is
drawn. On the cartridge alone, the playable is drawn on its own `part`.

### Two dialects, one rule

A **vector** (`contact`, `saddle`, `nut`, a hinge's line) is a frame, and is written in the frame
grammar ([ASSEMBLIES.md](ASSEMBLIES.md#frame-expressions-asm-1-1-grammar-v11)), with the
block's `let`. Every **other number** and `present_when` is in the graph core's dialect
([GRAPH_CORE.md](GRAPH_CORE.md)), as in the device controls.

## 5. What `y4d-spec check` verifies

Nothing runs on a manifest without an `instrument` block. A finding is prefixed
`instrument-parts:`.

**With no render**, from the manifest. A block whose shape is wrong is reported once, and
nothing else is judged.

| Failure | Rule |
| :-- | :-- |
| schema | the block's shape, including the fields each role takes |
| not a part, rendered by no mode, unaccounted for | as in the device controls |
| declared twice | two playables with one `id` |
| a name that does not resolve | in an expression, a vector, `parameters`, `let`, or a `percussion` sound |
| contact | the interface does not exist, has no frame, or sits on another part |
| no nut | a playable uses the string law and the block has no `nut` |
| number | at a mode's defaults or at a preset: a note that is not a whole number from 0 to 127; a depth or a scale length that is not above 0 |
| **the law** | at each of those points: a fret that is not at `d(n)`; a string that does not start at the nut or does not end one scale length from it; two present frets with one index; strings and frets that state different scale lengths |
| movement | an `axis` that points along the contact's normal, toward the player |
| measured | a day that is not in the calendar, a preset the cartridge lacks, or a record that is neither its file nor an https address |

**From the cartridge directory:** a mode that shows a playable part names a graph, and the graph
outputs the part.

**With `--render`**, one verdict per (playable that is present, rendered point, engine), against the
bounding box of its part, within 1 mm (`CONTACT_MM`):

- the contact's normal points out of the part;
- the contact is neither away from the part nor buried in it;
- a string does not touch the part it runs over, so it is asked for less: its nut end lies over the
  part, on the side its normal points to. The clearance is printed.

A playable is **unverified**, a note and never a pass, when its part's render failed or was skipped.
The summary line gains `instrument=P/M ok, unverified=U, failures=F`, with `P + U + F = M`.

**What this does not check.** A box is not a surface, so a contact on a hollow passes. Nothing
here says that an instrument plays, or that a person can reach a target.

Every failure is a failure from birth: no cartridge carried the block before the vocabulary.

## 6. For a program that reads the block

```python
from y4d_spec.instrument import fret_distance, point_problems, resolve

for target in resolve(manifest, values):   # only what is present at these parameters
    target["contact"]["origin"]            # millimetres, in the cartridge's model frame
    target["sound"]                        # a percussion sound carries its note
fret_distance(650, 12)                     # 325.0
point_problems(manifest, values)           # the law at a point `check` did not visit
```

## 7. Versioning

`instrument-parts/1.x` is additive: a new role, a new law, a new optional field. A change to what
an existing field means is 2.0.

## 8. The fixture

`tests/fixtures/instrument/one-string-trainer` is a test input, not a commons cartridge: one
string over a board of up to five frets, one hinged key and one pad, as a script with a native
graph beside it. The tests break a copy of it once per rule.
