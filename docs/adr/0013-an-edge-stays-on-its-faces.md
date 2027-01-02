# ADR-0013: An edge stays within 0.001 mm of the faces that it bounds

Adds a condition to Rule 2 of
[ADR-0006](0006-preregistered-occt-exact-step-metric.md), which stays as written.
An edge of a STEP solid is a curve, and each face beside it is a surface with its
own equation. `BRepCheck_Analyzer` accepts any distance between them that the
tolerance of the edge covers, and the STEP reader sets that tolerance itself, as
large as it has to be. So a solid can be valid with an edge that is nowhere near
its face: in `b4367e2d05b1` one was 19.6 mm away, with a tolerance of 19.6 mm, and
Rules 1 to 3 passed it
([dyn-1001](../evidence/2027-01-02-dyn-1001-far-edges.md), issue #1895).

The owner decided on 2027-01-02 to correct the writer first and then add a limit:

- a solid passes Rule 2 only if every edge is within **0.001 mm** of the surface of
  each face that it bounds;
- the distance is to the surface without its trim, up to the borders of a B-spline,
  and not along its normal. It is measured at 65 points of each edge, or four of
  each knot span when that is more;
- a distance that is equal to 0.001 mm passes. Some files have a step of exactly one
  micrometre, which reads as 0.0010000000011 mm, so the comparison has 1e-9 mm for
  rounding, like the margin of
  [ADR-0011](0011-corner-envelope-rounding-margin.md);
- a validator that does not report the distance is a refusal.

No other rule, tolerance or threshold changes. 0.001 mm is the distance that Rule 3
already has for the facet corners. The code is in
[`scripts/triage/exact_step_validate.py`](../../scripts/triage/exact_step_validate.py)
(`MAX_EDGE_FACE_DIST_MM`).

Measured on Dev with the writer of
[dyn-1003](../evidence/2027-01-02-dyn-1003-stored-edges.md): of 1,162 parts that were
`exact_ok`, 34 are not any more, and none is gained
([dyn-1006](../evidence/2027-01-02-dyn-1006-edge-rule.md)). In all 34 the two
surfaces, or the surface and the facets, are that far apart in the file.

## Considered Options

- Leave the rules as they were: rejected. Nothing would stop the next writer fault
  of this kind, and `b4367e2d05b1` was counted for a while.
- Add the limit before the writer was corrected: rejected by the owner. 82 parts
  were over it, among them many that the writer itself had made wrong.
- Use the tolerance that the kernel gives the edge: rejected. It is not the
  distance: in the Dev parts it goes from 0.14 to more than one time the measured
  one.
- Allow more distance where the file has it: rejected. ADR-0006 does not relax a
  tolerance for a cohort that fails, and the number would say less.

## Consequences

- The count of exact parts goes down without any part getting worse. A run from
  here on is not comparable with one from before without saying so.
- The published figure was measured before this rule. It changes only with its own
  run and the owner's approval.
- A part whose file is less precise than 0.001 mm at one edge cannot be exact, as
  already happened with the facet corners of Rule 3.
- A point between two measured ones can be further away. The limit is for the
  measured points.
