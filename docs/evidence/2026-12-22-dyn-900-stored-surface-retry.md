---
sources:
  - docs/evidence/data/dyn-900-stored-surface-retry.csv
  - docs/evidence/data/dyn-900-stored-surface-retry-summary.csv
---
# dyn-900: after a refusal, try again with the surfaces that the file stores (2026-12-22)

Issue #1202, child of #846.

## Question

Many Dev parts hold the exact cylinders, cones, spheres and tori of the model. The exact STEP
route does not look at them: the ladder of `surface_fit` finds each surface again from the
vertices. When that ends in a refusal, do the stored surfaces close the part?

## Method

`src/catpart/brep/stored_surfaces.py` reads them in two places:

- **The E5 records:** cylinder (`0xc9`), cone (`0xca`), sphere (`0xcb`, with the law of dyn-888
  in #822) and ring torus (`0xcc`). The mesh reader already uses three of them.
- **The length-framed records of `CATPrtCont`:** the classes `0x28`, `0x29`, `0x2a` and `0x2b`,
  which no route read. The laws are the E5 ones.

Then, only after `unfitted-faces` or `edge-spline-exceeded`:

- A face takes the stored surface that is closest to all its vertices, if each one is within
  the `tol_mm` of today, 1e-3 mm. A flat face stays a plane. The other faces go to the ladder.
- The second result counts only if it is not a refusal. So a part that is good today never
  takes this path.
- No tolerance, rule or limit changes, and `surface_fit.py` does not change.

**The parts.** The Dev parts of the N-421 census of `unfitted-faces`, the ones with E5 records
that dyn-888 found in the same refusal, and the ones that ended in `edge-spline-exceeded` in
dyn-882 and dyn-883. Parts whose public file changed are not in the table, because this
machine does not have them.

## Result

<!-- dyn-900:result-table:begin (written by the builder from the CSV; do not edit) -->
| key | value |
|---|---:|
| parts | 313 |
| before: edge-spline-exceeded | 94 |
| before: edge-spline-exceeded, after: edge-spline-exceeded | 58 |
| before: edge-spline-exceeded, after: emitted | 36 |
| before: emitted | 2 |
| before: emitted, after: emitted | 2 |
| before: timeout | 4 |
| before: timeout, after: timeout | 4 |
| before: unfitted-faces | 213 |
| before: unfitted-faces, after: emitted | 35 |
| before: unfitted-faces, after: unfitted-faces | 178 |
| parts that the second try emits | 71 |
| of them, with surfaces in the E5 records | 48 |
| of them, with surfaces in the framed records | 23 |
| faces of those parts on a stored surface | 4135 |
| faces where another stored surface also fits | 0 |
| largest distance from one of them to its surface (mm) | 4.3e-04 |
| parts of the second try with planar caps | 1 |
<!-- dyn-900:result-table:end -->

**`emitted` is not `exact_ok`.** It means that the writer reached its end. Rules 1 to 3 need
OCCT, which this machine does not have. Three other machines ran the official runner on the
parts, and the counts are in the pull request. `claude` compared this change with `main`: L2 on
all Dev and exact STEP on the regression sample are the same.

## The framed records

The [bulk-stream note](2026-11-19-bulk-stream.md) framed these records and gave no meaning to
the classes. The payload of a surface comes in one of these forms:

- **Whole:** the E5 payload, byte for byte.
- **Without its first byte:** the same numbers. Cones, spheres and tori use it.
- **Compact cylinder:** the origin, then one byte whose bits 0 to 5 say which of the six
  numbers of the U and V axes are zero and left out, then the other ones, the radius and the
  four limits. One byte ends the record, or one byte and a number that is not read.

Each reading has to give three axes of length one at right angles, within 1e-9, so bytes that
only look like a header do not pass.

## What the stored surfaces show

- **The vertices agree on one surface.** The table counts the faces where a second stored
  surface also passes every vertex and is somewhere else at the centre of a facet.

- **The ladder is close, but not on the model.** In `19b939afa509` the file says a radius of
  1.5 mm, and the ladder fits 1.49995 mm [derived: `refine_face_groups` on faces 16 and 17],
  with a smaller residual. The residual of a fit does not say which one is right.
- **The angle of a cone record is not STEP's semi-angle.** It is the angle between the wall
  and the plane across the axis, so the semi-angle is the rest of the right angle. At 45
  degrees both are the same, and that hid it. `e5_planar._cone_point` uses the stored value as
  the semi-angle. That is a defect of the mesh reader, with an issue of its own.

## Reproduce

```sh
python scripts/triage/build_stored_surface_retry.py --measure CORPUS_ROOT SHA12 [SHA12 ...]
python scripts/triage/build_stored_surface_retry.py --check
```

`tests/test_stored_surfaces.py` has a synthetic cone wall that the ladder does not solve. The
part is refused without its record and emitted with it. With a record that does not fit, the
first refusal stays.

## What this does NOT show

- An official rate. It moves only with the owner's run on all Dev.
- Why each part that stays refused does so. A face on an extrusion or on a NURBS surface has
  no stored surface here.
- That each facet follows its surface. In `df2ef82709e3` the mesh of some very small round edges is
  coarse, and a few facets stand across the stored surface. Their vertices are on it.
- That a part with planar caps has the right shape. The table counts those parts. #1204 has
  the case where a cap turns a hole into a solid.
- The faces, loops and edges of the framed records (#1203). Only their surfaces are read here.

## Reopen criterion (ADR-0008)

- A part that the second try makes exact, with a face that is not on its stored surface.
- A reader for the extrusion or NURBS records of either place.

## Sources

- `docs/evidence/data/dyn-900-stored-surface-retry.csv`, written by
  `scripts/triage/build_stored_surface_retry.py --measure`
- `docs/evidence/data/dyn-900-stored-surface-retry-summary.csv`, the counts of the table
- `docs/evidence/data/n421-unfitted-parts-shard-*.csv` and
  `docs/evidence/2026-12-22-dyn-882-n429-generic-bspline-fit.md`, the lists of parts
- `docs/evidence/data/ab-e4ced5a-2c0fdf1-all-dev.csv` and
  `docs/evidence/data/ab-e4ced5a-2c0fdf1-dyn126-regression-200.csv`, the comparison with `main`
- Issues #1202, #846
