---
sources:
  - docs/evidence/data/ab-b00f37f-c0aecb9-curve-loop-salvage.csv
  - docs/evidence/data/ab-b00f37f-c0aecb9-all-dev.csv
  - docs/evidence/data/ab-b00f37f-c0aecb9-dyn126-regression-200.csv
---
# Curve-entry loops reach the B-rep whole (65329ee154d0)

## The loss

`65329ee154d0` was `exact_ok` at `29eb7ff7` and failed Rule 3 at `6a730b6b`
(max vertex distance 4.17 mm, one of two solids omitted as an open sheet).
`git bisect` with `exact_step_corpus_run.py` gives `04d83768b` (#1484).

## Cause

#1484 welds the triangles of a planar curve-entry loop that fit, when the whole
loop does not. This part has half-disc caps whose radius edge two other faces
already use. The cap was welded without one triangle. That notch cannot be
filled, since its third edge is full, so the shell stayed open.

## Change

The exact emitter takes its mesh inside `composite.whole_curve_loops()`: a
curve-entry loop is welded whole or not at all. The exported mesh does not
change, so the Rust and WASM exporters need no twin. Rules and tolerances do not
change.

## Result

Base `b00f37fb` (wave claude-at), head `c0aecb94`.

- Partial welding of a curve-entry loop fires on 7 Dev parts (a scan, not committed, of the Dev
  rows of the manifest on `83c7e7a4`). On those 7, one changes exact status:
  `65329ee154d0`, `validation_failed` to `exact_ok`
  (`data/ab-b00f37f-c0aecb9-curve-loop-salvage.csv`).
- L2, all Dev: 1381 same (`data/ab-b00f37f-c0aecb9-all-dev.csv`).
- Exact, dyn126 regression 200: 200 same
  (`data/ab-b00f37f-c0aecb9-dyn126-regression-200.csv`).

Not run: exact on all Dev.
