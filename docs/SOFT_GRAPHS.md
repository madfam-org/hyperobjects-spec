# Soft graphs: patterns as nodes, and the program that writes them

A soft hyperobject (a sewing pattern) can carry a native node graph beside its script. This
page is about the soft side only. The document format, the expression language and the caps
are the core's, in [GRAPH_CORE.md](GRAPH_CORE.md); what counts as native is in
[GRAPH_CENSUS.md](GRAPH_CENSUS.md).

## The node pack

`fc_spec.soft_pack.SOFT_PACK` is the pack for `"kernel": "soft"`. It holds no code of the
soft kernel: a graph becomes a program with the same contract as a cartridge script
(`import fc`, `result = <PatternSet>`), so whatever runs a script today runs a graph.

| What | Nodes |
|---|---|
| Curves | `line`, `polyline`, `bezier`, `bezier_run`, `curve_through` |
| A piece | `edge`, `notch`, `notch_row`, `internal`, `internal_row`, `trace`, `grainline`, `cut`, `piece` |
| A pattern | `seam`, `material`, `notes`, `pattern` |
| Numbers | `value`, `measure_length`, `measure_area`, `measure_point` |
| Searches | `unknown` + `solve` (halving), `unknown_N` + `settle` + `settled` (refining) |

Two rules go beyond the core's:

- **A number slot** is a number, `{"expr": "..."}` as everywhere, `{"input": "n1"}` for the
  number on socket `n1`, or `["formula", "sqrt(a) + b", slot, slot]`. A formula reads only
  its operands, called `a`, `b`, `c` in order, so the core still sees every setting used.
  It adds to the core's dialect the functions of `fc_spec.formula.FUNCTIONS` (`min`, `max`,
  `round`, `sin`, `cos`, `sqrt`, `hypot` and so on).
- **`when`** on a node that makes something: where it is zero, that thing is absent. One
  graph covers settings that change how many pieces, edges or holes there are.

A graph's outputs are its pieces, each once under its own fixed name, and `"pattern"`.

### Measuring a seam

`measure_length` reads the edge in drawing order when only its `edge` socket is connected.
When measuring an edge read back from a piece, also connect the closed outline in drawing
order to `edge_1`, `edge_2`, and so on. Include the measured edge in that sequence. The
kernel then orients the piece for the current settings before adding segment lengths.
Even a tiny difference in the order of addition can change a measurement rounded to the
nearest hundredth of a millimetre. This optional input is available in soft pack 1.1.

### Drawing the lines of a curve

Soft pack 1.2 adds `bezier_run`. Give it the four points of a `bezier` and a
`flatness` in millimetres (default 0.2). It asks the drafting kernel to flatten
that cubic, then joins each consecutive pair of points with a straight line.
Changing a setting can change the number of lines. Use the run in both the
search and the finished edge when the script measures these same steps.

Flatness must be between 0.01 and 1 mm inclusive. The four points must be
finite and span at most 8192 times the flatness on each axis. The pack checks
these limits before subdivision and accepts only 1 to 128 lines per run. A
setting outside the limits fails instead of substituting a coarser outline.

The converter recognises a complete walk over adjacent points in a distance
sum or a list of lines passed directly to an edge. To join flattened cubics,
each next run must skip exactly its first point (`[1:]`), share its start
with the preceding end and use the same fixed flatness. Individual interior
points and readback of the expanded segment list remain unsupported.
Before distributing a graph that uses this node, verify the receiving pack
advertises `bezier_run` and run the saved-file checks with its drafting kernel.

### Repeated markings

An `internal_row` draws one internal mark per integer in `range(first, stop)`. Its
`unknown` input names the loop index. A mark can use that index in its label, points
and `keep` condition. Each index gets its own evaluation. A false `keep` skips just that
mark, while a false `when` skips the whole row.

A `notch_row` tests `while` at each index starting at `first`. It stops at the first false
value. This preserves a match notch just inside a pattern repeat without adding one
on the end of the seam. The total limits per piece still apply after expansion.
A piece can contain at most 400 internal marks and 96 notches.

The converter recognizes independent range loops, simple list comprehensions and
helpers that return a sequence of match notches. It leaves a loop sequential when
the next mark depends on the previous one or the script reads the list back.

A piece can also receive a list of marks just before a helper returns it.
If the marks read a point and direction from a named edge of that piece at
each index, the row measures the point again at each index. The number of
marks can then follow a measured seam even at settings the samples missed.
The helper must own the list and the piece. Observing the list, its indices
or its temporary points afterwards keeps the original loop.

When a loop draws several marks per turn, two consecutive turns can look identical
to the converter if the sample misses a count between them. For a simple numeric
`range(stop)`, the converter checks the discrete slider combinations used by the
stop expression. It adds a setting for each missed count.

Seeing a count once may still miss marks that depend on spacing. For example,
three copies might fit at one pitch but overlap at another. After checking the
counts, the converter looks for arithmetic comparisons that use the exact count
expression and at least one other slider. For each such comparison it looks for
both outcomes at each reachable count. This also covers a loop whose traced stop
selects between the count and zero.

The converter keeps the original samples and traces the script once more with
the extra settings. Both checks share a budget of 300,000 combinations per
cartridge and 400 extra rows. They skip complex expressions, measured values
and larger grids. Each comparison is checked separately, so this does not test
every combination of conditions. Always rerun the independent saved-file checks.

## The converter

```bash
soft-convert path/to/soft-hyperobjects patch-pocket briefs --out graphs --report report.jsonl
soft-convert path/to/soft-hyperobjects --no-proof --jobs 4 --out graphs
```

`soft_convert` runs `main.py` against a stand-in `fc` that records what is drawn, with the
settings as symbols. It follows the branches reached by its samples and folds them into
one pattern, and writes that pattern as nodes. It needs `numpy`, which is not a dependency
of this package (the `geometry` extra brings it).

For a direct `if …: raise`, the converter can retain the same size check across
branches even when only one branch sampled a failure. The check must use the same
expression at the same location on every successful path, with a consistent refusal.
For example, a mark count should not decide whether an arc can span its chord.

A clamp or a branch missed by the samples can be missing from the result. Check each
finished graph independently of the settings that produced it.

### Filtered counts and crossing tables

A top-level `sum(1 for i in range(n) if ...)` with a variable limit and a simple
numeric comparison can use a `settle` node. It tests each index, so a mark
exactly on a seam stays on the intended side. Two independent ranges appending
records to a fresh list can become a row-major table of conditional entries in
`notes`. The list must go straight into the pattern's final metadata. Reading the
list or the final indices elsewhere keeps the original loops.

The converter bounds both forms from the declared slider ranges and the arithmetic
that computes the counts. It can bound the length of a straight segment from its
endpoints. It rejects expansions with uncertain bounds, more than 200 steps in a
count, more than 256 cells in a table, or more than 65,536 steps and cells across
all traced branches. The pattern rejects settings outside the ranges used for
these bounds. Check both ends of the ranges and the order and contents of the
table against the script.

### Marks returned with measurements

A helper can return `marks, count, spacing` together. The converter can keep its
independent marking loops as rows when every caller unpacks the tuple, immediately
copies the full list with `list(marks)` and passes that copy to one piece. The copy
may receive additional marks before drawing. Counts and spacing remain available
for labels, materials and notes.

Reading, slicing or sharing either list keeps the ordinary loops. The existing
limits of 400 marks per piece and 256 named formulas per graph still apply.

## The proof

The converter is not the judge. `soft_convert.prove` renders script and graph with the real
kernel at the defaults, with nothing set, at every preset, at both ends of every slider, at
every choice, and at 24 seeded random settings. It compares pieces, edges, every defining
point of every curve, notches, internals, grainline, cut, allowances, seams, materials and
notes. Coordinates may differ by 1e-9 mm
(by 1e-12 of itself for a number above 1,000, such as an area); words, whole numbers and
names must be the same. Where the script refuses a setting the graph must refuse it. Every setting must change
something, or be declared `intentionally_unused`.

The `fc` kernel is private to the Fashion Cabinet platform. Without it `--no-proof` still
writes graphs, and an unproven graph is not to be published.


### Recheck a saved pattern

`--check-saved` reads the actual `main.graph.json` named by the modes. It never converts
the script again. The graph must name the same script as its oracle, and the bytes of
every listed source must still match its recorded digest. The comparison applies the
parameter bindings in `project.json` and rejects non-finite measurements. Keep all
three files fixed across runs and use different seeds. Each comparison records the
seed, sample count and the SHA-256 of the graph, script and manifest bytes.

```bash
soft-convert path/to/soft-hyperobjects patch-pocket --check-saved --random 200 --seed 20261225 --report first.jsonl
soft-convert path/to/soft-hyperobjects patch-pocket --check-saved --random 200 --seed 4242 --report second.jsonl
```

Check that the hashes match, both commands exit successfully and each result is
`equal`. An idle setting, missing cartridge, absent graph or failed comparison blocks
that pattern. Include a newly independent seed after using a failure to improve
the conversion. These comparisons cover the settings tried. They do not establish a
guarantee for every measurement or physical fit.
