---
sources:
  - docs/evidence/data/dyn-978-unfit-c-blockers.csv
  - docs/evidence/data/dyn-978-unfit-c-parts.csv
  - docs/evidence/data/ab-e814a16-8165891-dyn126-regression-200.csv
---
# dyn-978: Unfit c blockers (2027-01-01)

Issue #846.

## Question

What stops each Dev part that the exact export refused as `unfitted-faces`, or that an earlier census listed so, and can the largest cause be fixed with no tolerance change?

## Method and reproduce

The parts are those refused as `unfitted-faces` or `fit-budget-exceeded` in the full Dev run at `d52fdc4eb`, and those of the `unfit-b` census that were not `exact_ok` there. Each part was traced at `e814a16d` with a limit of 600 s: every pass of the emitter and both stored-solid roads, whose refusals the run files do not keep. Parts that emit STEP, and the ones that the change can touch, were then run with the official runner (Rules 1-3, 300 s) at the head commit. The per-part CSV says which measure each row has (`measured_by`). The stored-solid reason of the parts with an offset surface was read again at the head commit.

The runner is `scripts/triage/exact_step_corpus_run.py`. `scripts/triage/build_dyn978_unfit_c_blockers.py` counts the rows of the per-part CSV.

```sh
python scripts/triage/build_dyn978_unfit_c_blockers.py
python scripts/triage/build_dyn978_unfit_c_blockers.py --check
```

## Result

<!-- dyn-978:result-table:begin (written by the builder from the CSV; do not edit) -->
| blocker | parts | float32_spacing_above_rule3 |
|---|---|---|
| emitter-timeout, stored road: surface-0xd7 | 5 | 5 |
| unfitted-faces, stored road: mesh-with-no-body | 5 | 1 |
| unfitted-faces, stored road: mesh-face-on-no-stored-face | 4 | 0 |
| unfitted-faces, stored road: form-0xff | 3 | 0 |
| unfitted-faces, stored road: surface-0xd7 | 3 | 2 |
| emitter-timeout | 2 | 0 |
| rule2-invalid-brep | 2 | 0 |
| rule3-distance | 2 | 2 |
| unfitted-faces, stored road: form-0x6e | 2 | 0 |
| unfitted-faces, stored road: no-store | 2 | 0 |
| fit-budget-exceeded, stored road: mesh-with-no-body | 1 | 0 |
| rule3-volume | 1 | 0 |
| unfitted-faces, stored road: edge-forms-apart | 1 | 0 |
| unfitted-faces, stored road: edge-with-too-many-segments | 1 | 1 |
| unfitted-faces, stored road: parameter | 1 | 0 |
| unfitted-faces, stored road: surface-0xbf | 1 | 0 |
| unfitted-faces, stored road: surface-0xd8 | 1 | 0 |
| unfitted-faces, stored road: surface-0xff | 1 | 0 |
| validator-timeout | 1 | 0 |
| total | 39 | 11 |
<!-- dyn-978:result-table:end -->

- **Change.** An offset of a B-spline surface that the even cuts (up to 25 points each way) do not fit to 1e-4 mm is now cut only in the spans that miss, up to 97 [derived: _OFFSET_NURBS_MAX_SPAN_GRID] points. The limit of 1e-4 mm is the same. A surface that the even cuts fit is written as before.
- **No part gained.** `44e63faa2d9a` now gets its stored solid and fails Rule 3 on volume (relative error 0.2551 against 0.25). `a61588e5fe2c` gets one too, and the emitter passes 300 [derived: runner limit] s.
- **No part lost.** On `dyn126-regression-200`, level exact, `e814a16d` against `81658910`, every part is the same. The exact parts of the `d52fdc4eb` run with an offset surface that only the new cuts fit are `7bfee99f85f2`, `9303831cfd3a`, `f5b90eec19df` and `f5f7741ebcaa`; all are `exact_ok` on the new code.
- **Coarse mesh.** In the parts counted in the last column, the float32 spacing at the farthest coordinate is above the 0.001 mm of Rule 3. This is a reason to expect a Rule 3 failure once a solid is written. It is not a proof for any one part, except where the runner measured the distance (`3ede5b2dcb71` also has a distance far above the spacing, so its solid is wrong for another reason).
- **Offset surfaces that still do not fit.** `ba5505989006` stayed above the limit at every grid tried. The large parts with `surface-0xd7` were not examined surface by surface, except `1467e3df5f65`, where the base has a corner whose normal turns over.
- **Missing records.** In `3f72f37af40d` and `ddb5df3a75c6` (one design) the profile of an extrusion is a framed record of class `0x14`, which has no reader. It names a curve and carries an offset of -40. Its law is not proven.

## What this does NOT show

This is not the official exact-STEP figure. A refusal names the first record or face that stopped a road, and a part can have more causes behind it. Times depend on the load of the machine. The trace is at the base commit, so its mesh-road refusals were not measured again at the head.

## Reopen criterion (ADR-0008)

Reopen when a reader for class `0x14` or `0x6e` exists, when offsets of the large surfaces can be written within the time limit, or if a part that was exact is lost to the new cuts.

## Sources

- `docs/evidence/data/dyn-978-unfit-c-blockers.csv`
- `docs/evidence/data/dyn-978-unfit-c-parts.csv`
- `docs/evidence/data/ab-e814a16-8165891-dyn126-regression-200.csv`
