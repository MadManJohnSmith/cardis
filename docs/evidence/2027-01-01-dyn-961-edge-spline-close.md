---
sources:
  - docs/evidence/data/dyn-961-edge-spline.csv
---
# dyn-961: the `edge-spline-exceeded` part stays non-exact (2027-01-01)

Issue [#798](https://github.com/MadManJohnSmith/cardis/issues/798); the free
row of [dyn-952](2027-01-01-dyn-952-metric-gaps.md). The one part is
`40d765c7896d` (`M2.5_Nut.CATPart`, Dev) of
[dyn-939](2026-12-25-dyn-939-dev-rerun.md).

**Result: no emitter change.** Getting past the refusal does not make the part
exact: the STEP file that comes out fails Rule 3 on volume.

## Method and reproduce

The builder runs the emitter on the part with its two internal steps wrapped,
and reads what each attempt produced. The moves of face 77 exist only in the
builder.

    python scripts/triage/build_dyn961_edge_spline_close.py --part <part> --occ-python <python with cadquery-ocp 8.0.1.1.0>

## Result

| Attempt | Faces | Decoded | Fitted, up to 5 vertices | Fitted, more | Refusal |
|---|---|---|---|---|---|
| mesh ladder | 517 | 28 | 473 | 15 | `edge-spline-exceeded` |
| stored surfaces | 498 | 61 | 436 | 1 | `edge-spline-exceeded` |
| patches first | 79 | 78 | 1 | 0 | `edge-spline-exceeded` |
| face 77 joined to face 35 (experiment) | 78 | 78 | 0 | 0 | `corner-refit-residual-exceeded` |

* The first two attempts cut the faces into hundreds of small fits. The failing
  edge of each lies between a decoded surface and a fit through 4 or 5 vertices.
* The third attempt is one face short: face 77, one triangle, gets a plane
  through its three vertices, and that plane is not the surface of the face.
  The matcher of decoded surfaces asks at least four points, so it does not try.
* A decoded B-spline holds the three vertices within 2.19316e-06 mm, and a
  second one within 2.19357e-06 mm, of 6023 stored and decoded surfaces.
* With face 77 on that surface (experiment) the emitter writes one shell of 79
  decoded faces, and OCCT passes Rules 1 and 2. **Rule 3 fails:** the relative
  volume error is 0.003953 against a tolerance of 0.0001 (30.8105 mm³ against
  30.6892 mm³ of the mesh).
* Joining face 77 to face 35 instead is refused: the surface of face 35 misses
  vertex 424 by more than the corner refit allows.

## What this does NOT show

* The cause of the volume error was not looked for. It may be a curved face
  whose chord volume the metric counts, or a wrong face; neither is shown.
* It does not show that a match of three-point faces would gain nothing on
  other parts. Three points lie on many surfaces, and no corpus A/B was run.
* Only this one Dev part was run.

## Reopen criterion (ADR-0008)

A change to the decoded-surface matcher, to the patches-first path or to the
volume rule of the emitter's check.
