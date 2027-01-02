---
sources:
  - docs/evidence/data/parity-415cc39-dev-all.csv
---
# Python, native Rust and WASM on `main` `415cc39c`, clean Dev parts (2027-01-02)

Issue #798. Follow-up of
[the run on `4da6deb9`](2027-01-01-parity-main-4da6deb9.md), which compared the
mesh export only.

## Method and reproduce

`scripts/triage/parity_all_dev.py` in two shards, then `--merge`, with
`fidelity-cli` and the byte-map test bridge built from `415cc39c` and the
committed `port/pkg` WASM run in Node. It compares, per `dev` part: `inspect`
(native and WASM), export (native summary and PLY, WASM summary and buffers) and
the byte map (native). Held-out parts were not opened.

## Result

Rows in the [CSV](data/parity-415cc39-dev-all.csv): 1,381.

| column | match | not measured |
|---|---:|---:|
| `inspect_native` | 1,319 | 62 |
| `inspect_wasm` | 1,319 | 62 |
| `export_native` | 1,319 | 62 |
| `export_wasm` | 1,319 | 62 |
| `byte_map` | 1,319 | 62 |

No part measured here differs. Python outcome: 1,297 `ok`, 15
`empty-geometry-store`, 7 `missing-geometry-store`.

## What this does NOT show

- 62 parts of one upstream repository were not on this machine (the files at
  `source_url` changed). The run on `4da6deb9` had them.
- STEP output and assemblies are not compared.
- The browser itself was not run.
