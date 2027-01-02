---
sources:
  - docs/evidence/data/dyn-989-parity-all-dev.csv
---

# WASM `inspect` keeps the null keys (dyn-989, 2027-01-01)

Base `dbb47596`. This closes one of the two gaps of
`2027-01-01-dyn-979-parity-all-dev.md`: the keys `decode_inspect` dropped. It does not close the
other one, `8497f19a04c4`, which Python meshes and the port refuses.

## Cause and change

`decode_inspect_inner` (`port/src/wasm_boundary.rs`) serialized with
`serde_wasm_bindgen::to_value`, which turns `None` into `undefined`, so a key Python writes as
`null` was absent in the browser. It now serializes with `serialize_missing_as_null(true)`.
`port/pkg` and `site/viewer/pkg` are rebuilt with `scripts/rebuild_wasm.sh`.

## Result

Every `kind=part`, `split=dev` manifest row, as in dyn-979. No held-out file was opened
(ADR-0005). Per-part rows: `docs/evidence/data/dyn-989-parity-all-dev.csv`.

```
parts: 1381
python_outcome: ok 1359, empty-geometry-store 15, missing-geometry-store 7
inspect_native: match 1381
inspect_wasm: match 1381
export_native: match 1380, outcome-mismatch 1
export_wasm: match 1380, outcome-mismatch 1
byte_map: match 1381
```

## Why the other gap is not in this change

Closing it means porting `stored_mesh`, which was tried in
[PR #1829](https://github.com/MadManJohnSmith/cardis/pull/1829). The figures below are the ones
reported there, in
[the review comment](https://github.com/MadManJohnSmith/cardis/pull/1829#issuecomment-8294974932);
they were not measured again here.

| `port_bg.wasm` | bytes |
| --- | ---: |
| `main` | 987,494 |
| `main` plus the full port, `opt-level = "s"` | 1,168,918 |
| size gate (`.github/workflows/ci.yml`) | 1,050,000 |

With the full port, `opt-level = "z"` made the WASM `decode_export` total +27% slower than `main`.

This change alone keeps `opt-level = "s"`; its `port_bg.wasm` is 987,497 bytes.

## Reproduce

```sh
scripts/rebuild_wasm.sh
(cd port && cargo build --release && cargo test --release --test byte_map_parity --no-run)
python scripts/triage/parity_all_dev.py --corpus-root <root> --out /tmp/s0.jsonl --shard 0/4
# ... shards 1/4, 2/4 and 3/4
python scripts/triage/parity_all_dev.py --merge /tmp/s*.jsonl --csv /tmp/all.csv
python scripts/triage/parity_all_dev.py --check
```

## What this does NOT show

- **CATProduct files.** `decode_product_structure` still uses the default serializer and was not
  compared.
- **`decode_part`** was not compared on its own.
- **Speed.** No timing was taken for this change.
- **Held-out files.**

## Reopen criterion (ADR-0008)

A Dev part whose `inspect_wasm` cell in a new run is not `match`.
