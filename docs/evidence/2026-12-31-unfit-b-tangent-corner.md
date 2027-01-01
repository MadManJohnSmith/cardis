---
sources:
  - docs/evidence/data/unfit-b-unfitted-census.csv
  - docs/evidence/data/ab-c1f853a-821c440-dyn126-regression-200.csv
---

# unfit-b: a corner between two tangent surfaces (#846)

## Question

What stops the remaining `unfitted-faces` parts of the `912a8c7c` run, and which cause can be fixed with no tolerance change?

## Method

The 39 parts were exported at `66e2b3ee` (the census CSV has the refusals). `scripts/triage/n886_unfitted_census.py` counted the faces with no surface on the last pass. `render_exact_solid_step` was then traced on single parts.

## Result

- Some parts have a surface on every face on a retry and are refused later: corner refit (`28b45358ed37`, `8372dba76349`), edge spline (`5a982112b4f5`, `ed2637160af5`), a stored B-spline that misses its vertices by 0.0034 mm against 0.0020 mm (`a7237029f4ac`).
- Corner refit of `28b45358ed37`: a torus and a stored B-spline are tangent at the corner, 5.9e-6 mm apart, limit 4.6e-6 mm. The solve keeps one of the two parallel normals, so the corner stays on one surface. `_tangent_balance` now puts such a corner between the two, with the same two limits. It runs only for a corner that was refused.
- **No part gained.** `28b45358ed37` then stops at `edge-spline-exceeded`: one edge lies between two stored cylinders on one axis whose radii are 4.5 and 4.500006753 mm. There is no curve of intersection. The join of `unfit-a` allows 1e-6 mm and was not changed.
- The faces of `d665cd12f7be` that OCCT refuses are three wires: one on a B-spline face whose edges need up to 3.47 mm of tolerance, and two on cylinders of radius 2.

On `dyn126-regression-200`, level exact, `c1f853ac` against `821c4408`: 199 same, 1 lost with `worker_timeout`, at a load average near 30. That part (`20c8d54cb2e2`), run alone, is `exact_ok` on both commits.

## What this does NOT show

This is not the official exact-STEP figure. The rerun of the one part is not in the A/B CSV. The refusals of `c3d7913303cc` and `531350af90bc` were not found: the trace ran out of time.

## Reopen criterion (ADR-0008)

Reopen if the writer can make the edge between two stored cylinders of one axis, or if a part that was exact is lost to the new corner solve.

## Sources

- `docs/evidence/data/unfit-b-unfitted-census.csv`
- `docs/evidence/data/ab-c1f853a-821c440-dyn126-regression-200.csv`
