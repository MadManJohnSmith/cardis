---
sources:
  - docs/evidence/data/parity-29eb7ff7-dev.csv
---
# Python, native Rust and WASM on `main` `29eb7ff7`, Dev parts (2027-01-01)

Issue #798 (the parity row that was awaiting a new run).

## Question

Do the Python reference, the native Rust port and the committed WASM bundle
still give the same output on the Dev parts?

## Method and reproduce

The parts are the `dev`, `part` rows of `manifests/corpus-manifest.csv` whose
`source_url` still serves a file with the manifest's hash (or that were already
on disk with that hash). The other rows of that set were not read.

- **Native:** for each part, `catpart-export` against `fidelity-cli export`,
  judged by `compare_row_export` of `scripts/fidelity_run.py` (summary equal as
  a parsed document, PLY equal byte for byte, same error class on a refusal).
- **WASM:** `python scripts/wasm_parity.py --files <parts> --out report.json`
  (summary, vertex and triangle buffers, per-triangle colours, error class).
  It refuses to run when `port/pkg` and `site/viewer/pkg` differ.

## Result

- Parts compared: 1319.
- Native Rust: 1319 match.
- WASM: 1319 match.
- Exported by both sides: 1292. Refused with the same class by both: 27, of
  which 15 `empty-geometry-store` and 12 `missing-geometry-store`.
- Parts with per-triangle colours: 123.

## What this does NOT show

- It is not the full Dev set: the parts whose source file changed are missing.
  `claude` holds a copy of them.
- Only the mesh export is compared: not STEP, not `inspect`, not the byte map,
  not assemblies.
- The browser itself was not run: the WASM was run in Node.
- Held-out parts were not opened.

## Reopen criterion (ADR-0008)

A change under `port/src/` or to the Python decoder makes these rows stale.

## Sources

- [Per-part rows](data/parity-29eb7ff7-dev.csv)
- [`scripts/wasm_parity.py`](../../scripts/wasm_parity.py), [`scripts/fidelity_run.py`](../../scripts/fidelity_run.py)
