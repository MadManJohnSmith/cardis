# ADR-0012: The winding in the file says what is a cavity

Amends the volume part of Rule 3 in
[ADR-0006](0006-preregistered-occt-exact-step-metric.md), which stays as
written. A CATPart can hold a closed shell inside another one. It is either a
cavity, which the solid does not fill, or a body of its own. The mesh in the
file tells them apart: a body is wound outward and a cavity inward.

The exact-STEP path did not read that. `close_shells` turned every closed shell
outward, and `extract_closed_components` then wrote every inner shell as a void
of the solid around it (`BREP_WITH_VOIDS`). The reference volume of Rule 3 is
the signed volume of the mesh after `close_shells`, so it added the same shell
that the STEP subtracted. A correct solid with a cavity failed Rule 3, and a
body inside another one came out as a hole.

The owner decided on 2026-12-22 to follow the file:

- `close_shells` keeps the winding of a shell that the file stores inward inside
  another closed shell. It still turns every other closed shell outward;
- `extract_closed_components` writes an inward shell as a void of the smallest
  shell around it, and every outward shell as a solid of its own;
- the reference volume of Rule 3 is still the signed volume of that mesh. It now
  subtracts a cavity and adds an inner body, as the STEP does.

No tolerance, threshold or other rule changes. The code is in
[`src/catpart/brep/shell_closure.py`](../../src/catpart/brep/shell_closure.py)
and [`src/catpart/brep/exact_solid.py`](../../src/catpart/brep/exact_solid.py).

Measured on the Dev parts
([dyn-867](../evidence/2026-12-21-dyn-867-cavity-reference-volume.md)): 28 inner
shells in 5 parts. 4 are stored inward, all in `995383c2e6aa`; the other 24 are
stored outward. An exact A/B of 340 parts, among them the 153 with more than one
closed shell, has 0 changes
([rows](../evidence/data/ab-c803031-26402b6-multishell-and-regression.csv)). The
5 parts are refused before Rule 3 for other reasons. When the exporter closes
open shells with planar caps, 4 more parts have an inner shell, all stored
outward. One of them, `35bb681feef8`, failed Rule 3 and now passes
([rows](../evidence/data/ab-c803031-06de361-capped-inner.csv)).

## Considered Options

- Subtract every inner shell in the reference volume: rejected. It was the first
  decision, taken when all 28 shells were thought to be cavities. Rule 3 would
  accept a hole where the file stores a body, in 4 of the 5 parts.
- Leave Rule 3 and the export as they were: rejected. A correct solid with a
  cavity could never pass.

## Consequences

- Two solids of one STEP can overlap, when the file stores one body inside
  another. Rule 2 checks each solid, not the overlap.
- An inner shell whose triangles do not all have the same winding in the file
  gives no answer. It is made consistent, turned outward and written as a body.
  No Dev part has one.
