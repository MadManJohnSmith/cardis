---
sources:
  - docs/evidence/data/dyn-900-stored-surface-retry.csv
---
# dyn-900: after a refusal, try again with the surfaces that the file stores (2026-12-22)

Issue #1202, child of #846.

## Question

Many Dev parts hold the exact cylinders, cones, spheres and tori of the model in their E5 records.
`catpart.geometry.e5_planar` reads them for the mesh. The exact STEP route does not look at
them: the ladder of `surface_fit` finds each surface again from the vertices. When that ends
in a refusal, do the stored surfaces close the part?

## Method

- `src/catpart/brep/stored_surfaces.py` reads the cylinder (`0xc9`), cone (`0xca`),
  sphere (`0xcb`) and ring torus (`0xcc`) records. The sphere law is the one of dyn-888 (#822).
- A face takes the stored surface that is closest to all its vertices, if each one is within
  the `tol_mm` of today, 1e-3 mm. A flat face stays a plane. The other faces go to the ladder.
- `emit_exact_step` does this only after `unfitted-faces` or `edge-spline-exceeded`, and keeps
  the second result only if it is not a refusal. So a part that is good today never takes
  this path.
- No tolerance, rule or limit changes, and `surface_fit.py` does not change.

**The parts.** The Dev parts of the N-421 census of `unfitted-faces`, and the ones that
ended in `edge-spline-exceeded` in dyn-882 and dyn-883. Parts whose public file changed are
not in the table, because this machine does not have them.

## Result

<!-- dyn-900:result-table:begin (written by the builder from the CSV; do not edit) -->
| key | value |
|---|---:|
| parts | 224 |
| before: edge-spline-exceeded | 87 |
| before: edge-spline-exceeded, after: edge-spline-exceeded | 67 |
| before: edge-spline-exceeded, after: emitted | 20 |
| before: emitted | 2 |
| before: emitted, after: emitted | 2 |
| before: timeout | 2 |
| before: timeout, after: timeout | 2 |
| before: unfitted-faces | 133 |
| before: unfitted-faces, after: emitted | 15 |
| before: unfitted-faces, after: unfitted-faces | 118 |
| parts that the second try emits | 35 |
| faces of those parts on a stored surface | 1277 |
| largest distance from one of them to its surface (mm) | 4.3e-04 |
| parts of the second try with planar caps | 1 |
<!-- dyn-900:result-table:end -->

**`emitted` is not `exact_ok`.** It means that the writer reached its end. Rules 1 to 3 need
OCCT, which this machine does not have.

## What the stored surfaces show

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
- That a part with planar caps has the right shape. The table counts those parts. #1204 has
  the case where a cap turns a hole into a solid.
- Faces of the framed stream of `CATPrtCont` (#1203), which no route reads.

## Reopen criterion (ADR-0008)

- A part that the second try makes exact, with a face that is not on its stored surface.
- A reader for the extrusion or NURBS records of E5.

## Sources

- `docs/evidence/data/dyn-900-stored-surface-retry.csv`, written by
  `scripts/triage/build_stored_surface_retry.py --measure`
- `docs/evidence/data/n421-unfitted-parts-shard-*.csv` and
  `docs/evidence/2026-12-22-dyn-882-n429-generic-bspline-fit.md`, the lists of parts
- Issues #1202, #846
