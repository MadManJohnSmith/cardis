---
sources:
  - docs/evidence/data/dyn-988-parity-all-dev.csv
  - docs/evidence/data/dyn-988-stored-mesh-twin.csv
---

# dyn-988: the two parity gaps of dyn-979 are closed (2027-01-01)

Rerun of [dyn-979](2027-01-01-dyn-979-parity-all-dev.md), whose run was at `e814a16d`, after the two gaps that
it found were closed. Every `kind=part`, `split=dev` manifest row. No
held-out file was opened (ADR-0005). The native binary and the test bridge were built from the
branch; the WASM side is its committed `site/viewer/pkg`.

Per-part rows: `docs/evidence/data/dyn-988-parity-all-dev.csv`.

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
inspect_wasm: match 1381
export_native: match 1381
export_wasm: match 1381
byte_map: match 1381
```

## What dyn-979 found, and the fix

| column | parts in dyn-979 | cause | fix |
| --- | --- | --- | --- |
| `inspect_wasm` | 1363 | `decode_inspect` left out every `null` key (`serde_wasm_bindgen` writes `None` as `undefined`) | `serialize_missing_as_null(true)` |
| `export_native`, `export_wasm` | 1 (`8497f19a04c4`) | the port had no twin of `catpart.brep.stored_mesh` or of the `stored_solid` reader under it | `port/src/geometry/stored_{mesh,solid,sweeps}.rs`, asked after `e5_planar` refuses |

Closing the second one took three more things:

- **Framed records.** The port did not read classes `0x0e`, `0x31` and `0x3d`, and gave no extent
  to a surface behind `0xf1` or `0xd7`, or to a fillet or ruled one, so it dropped some short lines.
- **Math in the browser.** With the `libm` of `wasm32`, that part got other triangles than in
  Python. On `wasm32` only, `port/src/geometry/stored_math.rs` now gives correctly rounded `sin`,
  `cos`, `atan2` and cube; the native build keeps the platform `libm`, as Python does.
- **Size.** `[profile.release]` is now `opt-level = "z"`. The gate of `port_bg.wasm` did not move.

## Result 2: the mesher alone, on every Dev part with framed records

On Dev only one part reaches `stored_mesh` through export. A one-off hook (not committed) called
`stored_mesh` alone, on the joined stream, on 435 parts that have framed records, and compared
vertex bits, triangles and face ids with `stored_mesh.decode` in Python.
Per part: `docs/evidence/data/dyn-988-stored-mesh-twin.csv`.

| Python gives | parts | native | WASM |
| --- | ---: | --- | --- |
| no mesh | 323 | no mesh | no mesh |
| a mesh | 91 | identical | identical |
| a mesh | 19 | identical | same triangles, last bits of some coordinates differ |
| a mesh | 2 | identical | other triangles |

The last two rows are the limit of the browser build: `glibc` is not correctly rounded on every
argument, and the exact tests of the triangulation can turn one such bit into another triangle.
None of these parts reaches the mesher through export, so no export column differs. A host whose
`libm` is not `glibc` can differ from these Python results in the same way.

## Reproduce

```sh
(cd port && cargo build --release && cargo test --release --test byte_map_parity --no-run)
python scripts/triage/parity_all_dev.py --corpus-root <root> --out /tmp/s0.jsonl --shard 0/2
python scripts/triage/parity_all_dev.py --corpus-root <root> --out /tmp/s1.jsonl --shard 1/2
python scripts/triage/parity_all_dev.py --merge /tmp/s0.jsonl /tmp/s1.jsonl --csv /tmp/all.csv
python scripts/triage/parity_all_dev.py --check
```

The rerun used 2 shards.

## What this does NOT show

- **CATProduct files.** No Dev product was on the machine, so `decode_product_structure` and
  `fidelity-cli tree` were not run.
- **`decode_part`** (the viewer's combined entry) was not compared on its own.
- **`decode_product_structure`** still uses the default serializer, so its `None` fields may be
  `undefined` in the browser; with no Dev product it was not measured or changed.
- **Speed.** The effect of `opt-level = "z"` on decode time was not measured.
- **Commands with no Rust twin** (diff, render, patch, exact STEP) are outside the comparison.
- **Held-out files.**

## Reopen criterion (ADR-0008)

A Dev part whose row in a new run differs from the CSV in any capability column.
