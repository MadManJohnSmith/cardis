---
sources:
  - docs/evidence/data/exact-step-stored-arcs-2027-01-01.csv
---

# Exact STEP: arcs on wide tori, and patches that cover themselves (2027-01-01)

Dev only. Base `47a9c21f`. The change is in `src/catpart/brep/stored_solid.py`,
so it reaches only parts written from the stored or the framed solid. Per part:
[`exact-step-stored-arcs-2027-01-01.csv`](data/exact-step-stored-arcs-2027-01-01.csv).

It corrects two causes given in
[the r23-b note](exact-step-rule2-r23b-2026-12-31.md): the volume error of the
two grippers was not a second fault beside Rule 2, and the crank does not need
written pcurves.

## Causes

**The grippers `58ed8b2875b2` and `6c6a2e9f3d5f`.** A torus whose tube radius is
at least its ring radius has no STEP entity, so it is written as a B-spline
patch. For such a torus `Surface.flipped` says which side the patch faces, but
`_circle` read it as "the frame is left-handed" and gave the circles round the
axis the wrong way. STEP then draws the rest of the circle: 5 edges of the first
part and 12 of the second were the complement of the stored arc. The bad wire,
the 2 mm vertex distance and the 41 % and 44 % of volume are all this one fault.
The hand now comes from the frame.

**The crank `f41155d2d1eb`.** Several faces are on one stored tube patch whose
section parameter covers about four turns (62.4 units, 15.7 a turn), so each
point is at several parameters. OCCT projects an edge point by point and jumps
from one turn to another. The stored (u, v) forms say where the face is, except
that an edge on the seam can have the form of the next turn. `_own_part` puts the
forms of a loop end to end, moves an edge only to where the surface has the same
points (within 0.001 mm), and writes the patch cut to that box with exact knot
insertion. It leaves the patch whole when the patch turns less than once, the
face has more than one loop, an edge has no form there, or the loop goes all the
way round.

## Method

Official runner (`exact_step_corpus_run.py`), default 300 s part limit, one
process, validator limit raised to 120 s or 500 s because the machine was shared.
Tolerances and Rules 1-3 are unchanged.

To find every part the change can reach, a screen wrote the stored and the
framed solid of the 1,319 Dev parts available locally and recorded whether one
of the two rules changes it.

## Result

| Part | Base | Head | Volume error (tolerance) | Largest vertex distance, mm |
|---|---|---|---|---|
| `58ed8b2875b2` | validation_failed | exact_ok | 0.000588 (0.0164) | 5.4e-06 |
| `6c6a2e9f3d5f` | validation_failed | exact_ok | 0.0011 (0.0224) | 7.1e-06 |
| `f41155d2d1eb` | validation_failed | exact_ok | 0.00197 (0.0145) | 1.5e-05 |

`dyn126-regression-200`: all 193 parts available locally are `exact_ok` at head.

One of the two rules fires in 57 parts, the crank included: the cut in 35 and the
arcs in 22. The 21 of them that were exact in the last committed all-Dev run
(`8fa5728`) are still exact. Besides the three parts above, `0eff8ecfb84e` is exact
at head and was not in that run, but it is exact at base too with the longer
limit, so it is no gain.

## Limits

- 11 of the 57 were not run at head (`not-run` in the CSV). None was exact in the
  `8fa5728` run: 10 failed validation and one timed out.
- The screen stopped after 40 s on 9 parts, and could not read the mesh of 27.
- 7 parts of the regression sample are not available locally.
- The crank is no longer at its manifest URL with the manifest's hash. The file
  used is an earlier commit of the same public repository and has that SHA-256.
- Nothing here is an official figure.
