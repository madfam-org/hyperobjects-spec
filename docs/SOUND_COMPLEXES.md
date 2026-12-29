# Sound complexes

A sound cartridge describes how a vibration starts, which frequencies contribute and
how fast each one dies away. You can inspect any response at a frequency in Hz.
Plucks and strikes can also pair with an [instrument twin](TWIN_PACKS.md) to hear a
named string, key, bar or tine. The result is **simulated**. A measured twin still
uses the authored sound model.

## Make a two-mode study

Create `sounds/study/project.json`. The slug must match the directory. Record the basis
of the values and give the study an English and Spanish name. A null licence marks a
local draft.

```json
{
  "contract": "sound.complex.v1", "slug": "study", "version": "1.0.0",
  "name": {"en": "Two partials", "es": "Dos parciales"},
  "licence": null, "basis": "Synthetic example for comparing two vibrating lengths.",
  "graph_file": "sound.graph.json"
}
```

Put the synthesis parameters in `sounds/study/sound.graph.json` only.

```json
{
  "kernel": "sound", "version": "1.2.0", "units": "mm",
  "nodes": [
    {"id": "start", "type": "drive"},
    {"id": "contact", "type": "pluck", "inputs": {"drive": "start"},
     "params": {"from_saddle_mm": 60}},
    {"id": "tones", "type": "partials", "params": {"modes": [
      {"ratio": 1, "gain": 1, "t60_s": 0.4},
      {"ratio": 2, "gain": 0.3, "t60_s": 0.24}
    ]}},
    {"id": "damping", "type": "decay", "inputs": {"modes": "tones"},
     "params": {"factor": 0.5}},
    {"id": "body", "type": "resonate", "inputs": {"excitation": "contact", "modes": "damping"}},
    {"id": "final", "type": "envelope", "inputs": {"spectrum": "body"},
     "params": {"attack_ms": 3}}
  ],
  "outputs": {"voice": "final"}
}
```

The [graph core](GRAPH_CORE.md) checks the connections. Every node must contribute to
the single `voice` output. The sound pack accepts literal parameters only.

- `drive` receives the fundamental at evaluation. A `pluck` uses a distance of up to
  5,000 mm from the saddle, strictly inside every vibrating segment. For a pitched
  strike, set the contact node's type to `strike` and its params to `{"role": "bar"}`.
  The other supported strike roles are `key` and `tine`.
- `partials` supplies 1–32 modes. Frequency ratios start at 1 and increase strictly up
  to 128. Plucks require integers. Each gain is positive and at most 1.
- An optional `decay` scales each `t60_s` by a factor of 0.01–100. The resulting time
  for amplitude to fall by 60 dB must be 0.06–8 seconds. Here it is 0.2 and 0.12 seconds.
- `resonate` combines the excitation and modes. `envelope` applies a linear attack
  of 0.1–50 milliseconds.

## Inspect a vibration

With the base package installed, run this from the directory containing `sounds/`.
The direct response takes 1–20,000 Hz. Only plucks require a length, up to 10,000 mm.

```python
from pathlib import Path
from hyperobjects_sound import catalog, response

study, = catalog(Path("sounds/study"))
for length in (240, 120):
    result = response(study, frequency_hz=110, length_mm=length)
    print([mode["hz"] for mode in result["modes"]])
```

At 240 mm the string contributes 110 and 220 Hz. At 120 mm the pluck is at the
midpoint, where the second mode has zero displacement. Only 110 Hz remains.
The weight for ratio `r` is `gain × |sin(π × r × from_saddle_mm / length_mm)|`.
Modes at or above 24 kHz and weights at or below 10⁻¹² are omitted. The fundamental
must survive. The remaining gains are scaled to sum to 0.9 before rounding.

## Study a sound without an instrument

Use `excite` to explore the resonances of a water drop, a human vowel or an
animal call. In the example above, replace the entire contact node with

```json
{"id": "contact", "type": "excite", "inputs": {"drive": "start"}}
```

The node takes a single `drive` and has no parameters. It compiles to
`{"kind": "excite", "role": "probe"}`. After reloading the study, call
`response(study, frequency_hz=200)` without a length. The example gives modes at
200 and 400 Hz. Change the second ratio to 1.75 to move that mode to 350 Hz.
Describe the basis of your chosen ratios and decay times in the manifest.

These studies count as native graphs. They stay in the catalogue for direct
inspection and never supply a voice or satisfy a required role in a twin bank.

## Listen to a target

Use a local `fretted-neck-assembly` twin pack in `pack/`. Its existing GLB, twin JSON
and provenance are sufficient. The sound commands work offline without a CAD kernel.

```sh
ho-sound check sounds/
ho-sound build sounds/ --twin pack/ --out study.bank.json
ho-sound verify sounds/ --twin pack/ --bank study.bank.json
ho-sound render sounds/ --twin pack/ --complex study \
  --playable neck/string_3 --fret fingerboard/fret_5 --out study.wav
```

`check` accepts one cartridge or a directory of cartridges. It checks the graphs
independently of the twin. `build` also checks local digests, provenance, node names and
fret crossings. Each sounding role needs a matching cartridge. An unsupported sound,
including a percussion mapping, stops the build. Frets supply stops, never separate voices.

The twin supplies the MIDI note and the endpoints of each vibrating segment. Omit
`--fret` for an open string. Bare names work when unambiguous. Pitch follows
`reference_hz × 2^((note − 69) / 12)`. A4 defaults to 440 Hz. To change it, pass the
same `--reference-hz` value (400–480) to `build`, `verify` and `render`.

The [bank](../src/hyperobjects_schemas/schemas/instrument-sound.schema.json) carries the
geometry identity and hashes, each [compiled source](../src/hyperobjects_schemas/schemas/sound-complex.schema.json)
with its graph and digest, and a voice for each compatible target. `verify` rebuilds
the bank and compares its canonical bytes. It checks local consistency only.

`render` compiles from the same inputs and writes one 48 kHz, 16-bit mono WAV.
`--velocity` ranges from 0 to 1 and defaults to 0.8. The sine modes decay from the
start of the attack. The longest decay sets the duration, with a 10 ms final fade.
Choose new output files outside the twin pack. The model predicts neither absolute
sound pressure nor the acoustics of a finished instrument.

Boundary — [public specification](PUBLIC_REPO_BOUNDARY.md). This contract contains no deployment configuration.
