# Soft graphs: where the conversion stands

Where to continue if the work stops. How it works is in [SOFT_GRAPHS.md](SOFT_GRAPHS.md).

- Of 538 cartridges, 454 passed the first comparison. Additional settings exposed
  differences and one graph exceeded the size budget. The remaining candidates are in
  `soft-hyperobjects`, branch `feat/native-graphs-soft`: `<slug>/main.graph.json`, and
  `"graph_file"` in each mode.
- To rerun: `soft-convert <soft-hyperobjects> [slug ...] --jobs 4 --limit 400 --out DIR
  --report FILE`, with `fc` importable. One JSON row per cartridge; only
  `"status": "equal"` may be installed.
- `graph-census` includes the soft pack by default. Its structural count alone does
  not establish agreement with a script. Rerun the saved graph against the kernel on
  independent settings before publishing it.

## Independent checks on the first batch

The first review held back 12 of the 454 graphs. A second check of the 442 remaining
files, using seed `4242` and 200 random settings each, exposed 12 more differences.
Most involved how many marks a pattern draws. The converter now retains the index,
spacing and choice of each mark for the repeat forms described in
[Repeated markings](SOFT_GRAPHS.md#repeated-markings).

Run [the saved pattern check](SOFT_GRAPHS.md#recheck-a-saved-pattern) on **each**
candidate with at least two independent seeds and 200 random settings per seed.
When a failure guides a repair, include fresh seeds after the repair. Keep the
script, graph and manifest unchanged between checks. Count only identical files
that pass all comparisons and land in the commons.

## Limits recorded during the first conversion

62 cartridges convert and match, but offer a setting that changes nothing. See the list
below. The other 22:

| Cartridges | Reason | Needs |
|---|---|---|
| `conduit-cable-harness-tee`, `marching-band-tunic`, `one-hand-wrap-top`, `sensor-cycling-jersey`, `shirt-dress`, `thermal-waffle-henley` | The script walks the points of a flattened curve | A node that gives a curve as straight steps, and one for where a curve crosses a height |
| `battery-pocket-liner`, `commedia-harlequin-suit`, `raglan-knit-pullover`, `boot-shaper-sleeve`, `seated-rain-cape`, `sew-through-button`, `tudor-kirtle` | More than 500 nodes or 256 formulas | Shared nodes for an arc in steps, a grid, and marks around a rectangle; or a repeat node |
| `cord-couching-ornament`, `parametric-ruff` | A loop of more than 400 turns | The same |
| `scalloped-anklet-panel`, `rehab-sensor-cuff` | More edges, or measured numbers, than one node takes | The same, or wider nodes |
| `palazzo-pants`, `puffer-jacket` | `Piece.bbox`, `Piece.stitch_outline` | Two measuring nodes |
| `jewelry-roll` | Conversion takes more than 400 seconds | A longer run |
| `nursing-bra` | 7 of 51 settings differ | The proof found a case the samples miss |
| `ski-base-layer-set` | Its manifest has no way to choose the bottom mode | A person: declare the `garment` setting |

## Settings that change nothing

In these the script reads the setting, clamps it and never uses it. Checked on the scripts
alone, over 25 random settings of everything else. Each needs a person: use it, remove it,
or declare it `intentionally_unused`. The converter then has nothing more to do.

- `agbada-boubou`: `chest_girth`
- `baby-sleeper`: `hip_girth`
- `bandhgala-jacket`: `neck_girth`
- `bra-ring-slider`: `strap_width`
- `bralette-soft`: `bust_girth`
- `chalk-bag`: `cord_dia`
- `collar-stay`: `stay_len`, `base_w`
- `compression-tri-suit`: `waist_girth`
- `covert-coat`: `hip_girth`
- `d-ring-slider`: `strap_width`
- `dirndl-bodice`: `underbust_girth`
- `drawcord-anchor`: `cord_dia`
- `ecg-monitoring-vest`: `channel_w`
- `espadrille-upper-wrap`: `heel_height`
- `fair-isle-yoke`: `yoke_depth`
- `five-panel-cap`: `snap_dia`
- `formal-bib-shirt`: `neck_girth`
- `gaucho-pants`: `waist_girth`
- `gho-wrap-robe`: `shoulder_width`
- `guayabera-shirt`: `waist_girth`, `neck_girth`
- `hakama`: `leg_width`
- `haori`: `neck_drop`
- `harem-pants`: `waist_girth`
- `jalabiya`: `neck_girth`
- `jeans-button`: `head_dia`
- `kente-wrap`: `wearer_reach`
- `kilt-wrap`: `waist_girth`
- `kimono-haori`: `neck_drop`
- `knit-tank-dress`: `neck_girth`
- `lattice-drape-skirt`: `wall`
- `led-costume-panel`: `strip_w`
- `leotard-princess-seam`: `strap_width`
- `magnetic-clasp`: `disc_dia`
- `moccasin-driver-upper`: `foot_length`, `plug_length`
- `molle-webbing`: `columns`
- `morning-coat-tailcoat`: `waist_girth`
- `nehru-collar-suit`: `neck_girth`
- `nursing-clip-bra`: `bust_girth`
- `one-hand-wrap-shirt`: `waist_girth`, `neck_girth`
- `overall-buckle`: `strap_width`
- `painter-pant`: `waist_girth`
- `printed-corset-busk`: `plate_t`, `knobs`
- `printed-epaulette`: `narrow_w`
- `printed-gusset-flexure`: `wall`
- `printed-hinge-collar`: `wall`
- `radio-chest-pack`: `chest_girth`
- `rash-guard-zip`: `waist_girth`, `hip_girth`, `neck_girth`
- `rash-guard-zip-hood`: `neck_girth`
- `rivet-burr`: `cap_dia`
- `salwar-kameez-set`: `shoulder_width`
- `scale-mail-bodice`: `neck_scoop`
- `shaping-bodysuit`: `strap_w`
- `stirrup-legging-knit`: `inside_leg`
- `suspender-clip`: `webbing`
- `swimsuit-one-piece`: `waist_girth`
- `three-piece-vest-back`: `waist_girth`
- `toddler-dungaree`: `bib_width`
- `toggle-closure`: `barrel_len`, `cord_dia`
- `vyshyvanka-shirt`: `neck_gather`
- `waistcoat`: `waist_girth`
- `waistcoat-lapelled`: `waist_girth`
- `zip-pull-assist-bootie`: `foot_length`
