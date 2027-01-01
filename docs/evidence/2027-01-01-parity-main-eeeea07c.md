---
sources:
  - docs/evidence/data/parity-eeeea07c-dev.csv
---
# Python, native Rust and WASM on `main` `eeeea07c`, Dev parts (2027-01-01)

Issue #798. The run on `29eb7ff7`
([note](2027-01-01-parity-main-29eb7ff7.md)) is stale by its own reopen
criterion: wave AS changed `port/src/` and the Python decoder.

## Question

Do the Python reference, the native Rust port and the committed WASM bundle
still give the same output on the Dev parts after wave AS?

## Method and reproduce

The parts are the `dev`, `part` rows of `manifests/corpus-manifest.csv` whose
`source_url` serves a file with the manifest's hash. Of 1,381 rows, 1,319 did,
61 served a changed file and 1 answered HTTP 404. Held-out parts were not
downloaded or opened.

- **Native:** `catpart-export` against `fidelity-cli export` (built from this
  commit), judged by `compare_row_export` of `scripts/fidelity_run.py`.
- **WASM:** `python scripts/wasm_parity.py --files <parts> --out report.json`,
  in two halves.

## Result

- Parts compared: 1319, the same set as the `29eb7ff7` run.
- Native Rust: 1319 match.
- WASM: 1319 match.
- Exported by both native sides: 1292. Refused with the same class: 27, of
  which 15 `empty-geometry-store` and 12 `missing-geometry-store`.
- Parts with per-triangle colours: 123.

## What this does NOT show

- It is not the full Dev set: 62 parts are missing.
- Only the mesh export is compared: not STEP, `inspect`, the byte map or
  assemblies.
- The browser itself was not run: the WASM was run in Node.
- It says nothing about #1756 or other unmerged branches.

## Reopen criterion (ADR-0008)

A change under `port/src/` or to the Python decoder makes these rows stale.

## Sources

- [Per-part rows](data/parity-eeeea07c-dev.csv)
- [`scripts/wasm_parity.py`](../../scripts/wasm_parity.py), [`scripts/fidelity_run.py`](../../scripts/fidelity_run.py)
