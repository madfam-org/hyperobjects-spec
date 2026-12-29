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

## Render an independent, time-varying study

Sound pack 1.2 adds an optional `resynthesize` output to a native 1.2 graph. A
single graph is sufficient, even without its manifest, metadata, a twin or any
media. Install the base package, then run the following in an empty output
directory with a fitted graph. The renderer uses the Python standard library for
signal processing. It creates a new mono or stereo 24-bit WAV at 44,100 Hz.

```sh
ho-sound audition path/to/sound.graph.json --out study.wav
```

The five other inputs join an `excite` → `resonate` → `envelope` model. Each
can be edited by socket, independent of node names or array order.

| Socket | Operation | Controls |
| --- | --- | --- |
| `model` | `envelope` | Probe resonances, mode gains, T60 and attack |
| `steady` | `sinusoids` | 2,048-sample window, up to 40 moving oscillators per frame |
| `detail` | `sinusoids` | 512-sample window, up to 20 moving oscillators per frame |
| `attacks` | `transients` | Sparse 128-sample windows, up to 7 oscillators per event |
| `texture` | `noise_bands` | 48 bands, seed, and stereo coherence when applicable |
| `motion` | `contour` | Sample count, channel count and one shared RMS target every 32 samples |

The output's `reference_hz` is the natural playback rate of the model. Each of
the four sound-producing layers has an independent `gain_db` from −96 to +12.
`compile_graph` validates all controls and yields the same compact modal
projection used for probes. `compile_program` also resolves every layer. As an
example, inspect frequencies, channel levels in dB and phases in cycles, then
turn the short bursts down by 6 dB before rendering.

```python
import json
from pathlib import Path
from hyperobjects_sound.controls import unpack
from hyperobjects_sound.graph import compile_program
from hyperobjects_sound.synthesis import audition

graph = json.loads(Path("sound.graph.json").read_bytes())
program = compile_program(graph)
for frame, row in enumerate(program["steady"]["rows"]):
    for hz, channels in unpack(row, program["motion"]["channels"]):
        print((frame - 1) * 512 / 44100, hz, channels)
program["attacks"]["gain_db"] = -6
with Path("softer.wav").open("xb") as out:
    out.write(audition(graph))
```

### Control field layout

All integer fields use unsigned radix 64, most significant digit first. The
digit order is `0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_`.
Values are quantized model parameters. There is no media decoder, PCM sequence,
complete transform, residual waveform or network fetch. See
[validation and unpacking](../src/hyperobjects_sound/controls.py) and the
[reference renderer](../src/hyperobjects_sound/synthesis.py).

* `motion.samples` is 64–176,400 frames at 44,100 Hz. `channels` is 1 or 2.
  `levels` uses two digits per 32-frame block, including the last partial block.
  Code `q` means −q/4 dB for 0–510. Code 511 is silence.
* Windows of size N advance by H = N/4. Row j is centered at (j−1)H samples.
  There are ceil(samples/H)+3 rows, including overlap at both edges.
  `sinusoids.rows` contains one string per row, possibly empty. Each oscillator
  has three digits for frequency in tenths of Hz (100–220000), then three digits
  per channel for 512q+p, where q is the attenuation code above and p/512 is
  phase in cycles at the window center. `transients.events` prefixes each
  nonempty row with its three-digit row number in strictly increasing order.
* `noise_bands.rows` uses N = 1024. One digit per band per channel gives
  attenuation in steps of 1.5 dB. Code 63 is silence. Stereo rows concatenate
  left, right and 48 coherence digits. Digit d from 0 to 62 maps to (d−31)/31.
  The boundaries in `controls.BANDS` are inclusive lower FFT bins with a
  final exclusive bound of 512. Starting from a nonzero unsigned 32-bit seed,
  xorshift32 (left 13, right 17, left 5) advances once per bin for uniform
  phase and once more in stereo for the sign of the interchannel phase offset.
  The cosine of that offset equals the band coherence. Noise amplitude is
  multiplied by 1.45 before overlap to account for randomized phase.

The resonator colors long-window oscillators using each mode's tuning, gain
and decaying strength. The reference renderer deposits the eleven nearest
samples of each oscillator's Hann lobe, folds negative frequencies by
conjugation and omits DC and Nyquist. A second Hann window overlaps inverse
frames. The untrimmed mix drives a shared, interpolated gain capped at 8×.
The attack scales the level target from 30% to 100% over `attack_ms`. A
common monitor gain limits peak to 0.125 and RMS to 0.025, with cosine
tapers at the two ends. The synthesized noise and sparse, quantized oscillators
make this a reproducible approximation. An exact copy of recorded audio
cannot be recovered from the graph.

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
