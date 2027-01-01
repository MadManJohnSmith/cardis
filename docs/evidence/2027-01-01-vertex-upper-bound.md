---
sources:
  - docs/evidence/data/vertex-upper-bound-identity.csv
---

# Rule 3 vertex distance: skip vertices already within the maximum (2027-01-01)

Owner decision D1 (2026-12-26, issue #1175): a faster vertex distance goes in if
the exact distance reproduces, or after documenting zero verdict changes.

## What changed

Rule 3 reports the largest vertex-to-face distance. Near a B-spline face each
vertex now gets an upper bound first: the distance to a projected point of the
surface that is inside the trim. Vertices are taken from the largest bound down,
and a vertex whose bound is at or under the running maximum is skipped, since it
cannot raise it. Tolerances and Rules 1-3 are unchanged.

## Method

For each Dev part with a B-spline face in an earlier run (269), one STEP was
emitted and `_max_vertex_face_distance` was run on it twice, with `main`'s
validator and with this change (OCCT 8.0.1.1, 4 processes, 600 s per part).
254 finished; 15 did not and are not compared.

## Result

The Rule 3 distance verdict is the same on all 254. The maximum differs on the four parts
below, and on each the new one is lower; on the rest it is equal:

- `8269ca4e5257`: lower by about 2e-13 mm.
- `aa84a202df09`: 1.14e-4 mm to 5.8e-5 mm.
- `7bfee99f85f2` and `f5f7741ebcaa`: 1.95 mm to 0.0039 mm, fail both ways. On
  `7bfee99f85f2`, `BRepExtrema_DistShapeShape` gives 1.95 mm from a vertex to one
  B-spline face, while a point of that face lies 8.7e-5 mm from it. The old
  value was the kernel's miss.

So the change can lower the maximum where the kernel missed the nearest point,
and a part failing only for that reason would now pass. None did here.

The total distance time over the compared parts fell by about half (columns
`old_seconds` and `new_seconds`). Of the parts whose validation timed out in this
container, one more finishes inside the limit.
