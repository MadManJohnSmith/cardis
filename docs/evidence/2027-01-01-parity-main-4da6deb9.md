---
sources:
  - docs/evidence/data/parity-4da6deb-dev.csv
---
# Python, native Rust and WASM on `main` `4da6deb9`, all Dev parts (2027-01-01)

Issue #798. The earlier runs covered 1,319 of the Dev parts
([on `eeeea07c`](2027-01-01-parity-main-eeeea07c.md)); the rest had changed
upstream or were not served. This run has every Dev part.

## Question

Do the Python reference, the native Rust port and the committed WASM bundle
give the same mesh export on all Dev parts?

## Method and reproduce

The parts are the `dev`, `part` rows of `manifests/corpus-manifest.csv`. Where
`source_url` serves a changed file, the file was taken from an older commit of
the same repository (`git log` of the path) and checked against the manifest
hash. Held-out parts were not downloaded or opened.

- **Native:** `catpart-export` against `fidelity-cli export` (built from this
  commit), judged by `compare_row_export` of `scripts/fidelity_run.py`.
- **WASM:** `python scripts/wasm_parity.py --files <parts> --out report.json`,
  in two halves.

## Result

- Parts compared: 1,381.
- Native Rust: 1,380 match, 1 differs.
- WASM: 1,380 match, 1 differs.
- Exported by Python: 1,359. Refused: 22, of which 15 `empty-geometry-store`
  and 7 `missing-geometry-store`.
- Parts with per-triangle colours: 123.

The one difference is `8497f19a04c4`: Python meshes it and both ports refuse
it. It is the known gap of [dyn-949](2027-01-01-dyn-949-stored-solid-mesh.md),
whose mesher has no Rust twin.

An export that succeeds can hold no triangle, so "exported" here is not the L2
pass count.

## What this does NOT show

- Only the mesh export is compared: not STEP, `inspect`, the byte map or
  assemblies.
- The browser itself was not run: the WASM was run in Node.

## Reopen criterion (ADR-0008)

A change under `port/src/` or to the Python decoder makes these rows stale.
