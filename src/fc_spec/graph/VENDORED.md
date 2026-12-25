# Vendored: the soft graph engine

A byte-identical copy of Fashion Cabinet's node-graph engine for garments. The canonical
source is the platform, `madfam-org/fashion-cabinet`:

| Vendored here | Canonical source |
|:--|:--|
| `graph_engine.py` | `apps/api/services/engine/graph_engine.py` |
| `graph-node-catalog.json` | `packages/schemas/graph-node-catalog.json` (generated from it) |

Do **not** edit either here. `__init__.py` and this page belong to the keystone.

The engine turns a graph into a program for the `fc` drafting kernel. It holds none of that
kernel, needs only the standard library and `hyperobject_graph`, and is copied for the reason
`src/y4d_spec/graph/VENDORED.md` gives for solids: a verdict has to be about the program the
platform would run.

The arrangement is the mirror of the core's (RFC 0067): `src/hyperobject_graph/` is canonical
here and vendored there, the engine is canonical there and vendored here. Each side guards its
copy: here `scripts/qa/check_soft_graph_sync.py`, a blocking CI step; there
`scripts/qa/check_graph_core_vendor.py`.

## Copying it again

```sh
# with both repositories side by side
cp ../fashion-cabinet/apps/api/services/engine/graph_engine.py    src/fc_spec/graph/
cp ../fashion-cabinet/packages/schemas/graph-node-catalog.json    src/fc_spec/graph/
python scripts/qa/check_soft_graph_sync.py --update
python -m pytest tests/test_soft_graphs.py
```

`graph_engine.py` is left out of the linter: it follows its own repository's rules, and
reformatting it here would break the hash.
