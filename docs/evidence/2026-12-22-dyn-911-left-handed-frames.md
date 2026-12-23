---
sources:
  - docs/evidence/data/dyn-911-left-handed-frames.csv
---
# dyn-911: the stored cones, tori and cylinders that the first laws drop (2026-12-22)

Issue #1235, child of #846.

## Question

[dyn-900](2026-12-22-dyn-900-stored-surface-retry.md) tries a refused part again with the
cylinders, cones, spheres and tori that the file stores. Some records of these classes gave no
surface. Which law drops them, and do more parts reach the end of the writer with them?

## Result

<!-- dyn-911:result-table:begin (written by the builder from the CSV; do not edit) -->
| with the laws of #1202 | now | parts |
|---|---|---:|
| unfitted-faces | unfitted-faces | 30 |
| emitted | emitted | 10 |
| timeout | timeout | 7 |
| edge-spline-exceeded | edge-spline-exceeded | 5 |
| edge-spline-exceeded | emitted | 3 |
| no-closed-shell | no-closed-shell | 1 |
| unfitted-faces | emitted | 1 |
| **all** | | 57 |

| part that reaches the end now | new surfaces | worst mm | official |
|---|---|---:|---|
| `45bda541e4ef` | cones: 5 | 3.4e-04 | not run |
| `72e19c621908` | cones: 1 | 4.1e-07 | not run |
| `80ee427d7905` | tori: 88 | 3.1e-04 | not run |
| `eaccbb5627f6` | tori: 1 | 1.5e-06 | not run |
<!-- dyn-911:result-table:end -->

**Four refused parts reach the end of the writer now, and no part stops earlier.** Most of the others
have faces on surfaces that this module does not read: fillets, extrusions, B-spline patches and
tori that cross their axis. The other issues of #846 have those, so these records can help
once more in a tree with all of them.

## The laws

The records come from the E5 store and from the framed records of `CATPrtCont`.

- **Cones and tori with a left-handed frame.** The record has two axes, U and V, and the axis of
  the surface, W. The law of the mesh reader wants `W = U x V`, and in these records it is
  `W = -(U x V)`. The frame only says where the angle starts and which way it turns. The cone
  opens along W in both cases, and the torus is the same on both sides.
- **Cylinders with other limits.** The mesh reader wants limits of one turn at most, and 1.0 as
  the scale of the arc length. Some records have more than one turn, another scale, or 137 bytes
  that end in other numbers. The point, the two axes and the radius are the same as always, and
  they are all that the surface needs.

The frame has to be square within 1e-9, as before. The surface has to pass every vertex of the
face within the `tol_mm` of the writer, as before. The mesh reader does not change.

**Not read:** the tori whose tube crosses their own axis. The writer has no entity for them.

## Method and reproduce

`--measure` emits each part twice in the same tree, first without the new records. The list is
the Dev parts that are refused in dyn-890, are on this machine and have such a record. A part that
is exact today does not take the second try, so it cannot change.

```sh
python scripts/triage/build_dyn911_left_handed_frames.py --measure CORPUS_ROOT SHA12 ...
python scripts/triage/build_dyn911_left_handed_frames.py --ab AB_CSV
python scripts/triage/build_dyn911_left_handed_frames.py --check
```

`tests/test_stored_surfaces.py` has the left-handed frame, the three ends of a cylinder record,
and the frames that are still refused.

## What this does NOT show

- The official rate. "Reaches the end" is not a verdict: the column `official` has it.
- The Dev parts that this machine does not have.
- Anything about held-out files. None was opened (ADR-0005).

## Reopen criterion (ADR-0008)

A face whose vertices are on the mirror image of such a cone, along W, and not on the cone.

## Sources

- `docs/evidence/data/dyn-911-left-handed-frames.csv`, written by
  `scripts/triage/build_dyn911_left_handed_frames.py --measure`
- `docs/evidence/2026-12-22-dyn-900-stored-surface-retry.md`
- Issues #1235, #1202, #846
