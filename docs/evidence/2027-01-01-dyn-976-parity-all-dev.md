---
sources:
  - docs/evidence/data/dyn-976-parity-all-dev.csv
---

# Python, native Rust and shipped WASM over every Dev part (dyn-976, 2027-01-01)

Base `e814a16d`. Every `kind=part`, `split=dev` manifest row (1381 files, each one's sha256
checked against the manifest). No held-out file was opened (ADR-0005). The native binary and the
test bridge were built from that commit; the WASM side is the committed `site/viewer/pkg`, whose
source digest `scripts/check_wasm_freshness.py` accepts for it.

Per-part rows: `docs/evidence/data/dyn-976-parity-all-dev.csv`.

## Compared

| column | Python | other side | equal means |
| --- | --- | --- | --- |
| `inspect_native` | `build_inspect_report` | `fidelity-cli inspect` | parsed document, or error class |
| `inspect_wasm` | same | `decode_inspect` | same; JSON numbers have no int/float split |
| `export_native` | `_export_data` | `fidelity-cli export` | summary and PLY bytes, or error class |
| `export_wasm` | same | `decode_export` | summary, vertices, triangles, colors, or error class |
| `byte_map` | `map_document_bytes` | `port/tests/byte_map_parity.rs` bridge | parsed document |

## Result

```
parts: 1381
python_outcome: ok 1359, empty-geometry-store 15, missing-geometry-store 7
inspect_native: match 1381
inspect_wasm: null-keys-omitted 1363, match 18
export_native: match 1380, outcome-mismatch 1
export_wasm: match 1380, outcome-mismatch 1
byte_map: match 1381
```

`byte_map` was run a second time on `bbdfe77d`, where `catpart/parametric/spec_tree.py` (which it
uses) had changed: all parts matched again. The other four columns were not rerun there.

## Divergences and their causes

### `8497f19a04c4`: Python meshes it, Rust and WASM refuse it

`cachete_soporte_mirror.CATPart`. Python exports 8966 vertices and 18096 triangles
(`framed-brep-body-meshed`). Rust and WASM answer `empty-geometry-store`.

Cause, by calling each Python rung on the file: `e5_planar.decode` and `early_brep.decode` give
nothing; `framed_solid.read_framed_records` gives 12316 records; `e5_planar._decode_records` over
the adapted records gives nothing; `catpart.brep.stored_mesh.decode` gives the mesh. The port has
no twin of `stored_mesh` (nor of the `stored_solid` surface reader under it), which
`2027-01-01-dyn-949-stored-solid-mesh.md` already lists. Not fixed here: it is a port of that
reader, and shipping it means rebuilding `site/viewer/pkg`.

### `inspect_wasm`, 1363 parts: null keys are absent in the browser

Python and `fidelity-cli` write `header_dword16`, `header_dword20`, `document_name` and `trailer`
as `null` when there is no value. `decode_inspect` leaves the key out. After removing `null`
values from the Python document the two are equal on all of them; the CSV `detail` column names
the absent keys per part.

Cause: `decode_inspect_inner` in `port/src/wasm_boundary.rs` serializes with
`serde_wasm_bindgen::to_value`, whose default turns `None` into `undefined`. A caller sees it only
if it tells `undefined` from `null` or lists the keys. The change would be
`serialize_missing_as_null(true)` on that serializer plus a rebuild of `port/pkg` and
`site/viewer/pkg`; neither was done here.

## Reproduce

```sh
(cd port && cargo build --release && cargo test --release --test byte_map_parity --no-run)
python scripts/triage/parity_all_dev.py --corpus-root <root> --out /tmp/s0.jsonl --shard 0/2
python scripts/triage/parity_all_dev.py --corpus-root <root> --out /tmp/s1.jsonl --shard 1/2
python scripts/triage/parity_all_dev.py --merge /tmp/s0.jsonl /tmp/s1.jsonl --csv /tmp/all.csv
python scripts/triage/parity_all_dev.py --check
```

The run used 2 shards and then one rerun for 13 files that arrived after it started.

## What this does NOT show

- **CATProduct files.** No Dev product was on the machine, so `decode_product_structure` and
  `fidelity-cli tree` were not run.
- **`decode_part`** (the viewer's combined entry) was not compared on its own.
- **Commands with no Rust twin** (diff, render, patch, exact STEP) are outside the comparison.
- **Held-out files.**

## Reopen criterion (ADR-0008)

A Dev part whose row in a new run differs from the CSV in any capability column.
