---
sources:
  - docs/evidence/data/dyn-906-torus-deep-seed.csv
  - docs/evidence/data/dyn-127-unfitted-face-census.csv
---
# dyn-906: the two torus faces with no fit are not tori (2026-12-22)

Issue #853. Negative result.

## Question

dyn-127 left two torus faces as `search-miss`: a torus passes through their
vertices, but `fit_torus_group` does not find it, because the best start axis is
below the cut of its shortlist. Should the search try every axis?

## Method and reproduce

`n427_torus_deep_seed.py` takes the two faces from the census of dyn-127. It
starts the fit from every axis, as a deeper search would, and keeps the best torus.
Then it compares this torus with the facets, and not only with the vertices.

**Corrected on 2026-12-23, after a review.** The first search had no positive
control, and it was weak: with one start for each axis it finds 3 of 48
[derived: control] patches of known tori far from the origin. Now it also starts
from the normals of the facets, from the rows of the mesh and from tubes of many
radii, and finds 47 of 48 [derived: control]. The one that it misses has one row of
facets that turn 90°, so they do not follow the torus at their corners. A triangle
with no area no longer stops the script.

```sh
python scripts/triage/n427_torus_deep_seed.py --control
python scripts/triage/n427_torus_deep_seed.py --measure --corpus-root CORPUS
python scripts/triage/n427_torus_deep_seed.py --check
```

## Result

**The torus exists only at the vertices, so the deeper search must not go in.**

| part | face | vertices | best torus, major and minor radius | farthest vertex | farthest facet middle | least turn of a facet |
|---|---:|---:|---|---:|---:|---:|
| `96a08dd2f098` | 14 | 13 | 3.5 and 0.5 mm | 2.685e-05 mm | 0.3988 mm | 89.22° |
| `9b8fc438a6cc` | 12 | 13 | 3.5 and 0.5 mm | 2.685e-05 mm | 0.3988 mm | 89.22° |

**No torus that the facets follow is within 0.001 mm of the vertices.** The best one
has 3.501 and 1.067 mm, and its farthest vertex is at 0.004504 mm, in both parts.
"Follow" means that each facet is within 45° of the torus at its corners. So the
result stays, now with a search that finds the tori of the control.

The face is almost flat: a plane is 0.01217 mm from its farthest vertex. Its
vertices are on two arcs, and the best torus has one arc on each side of its tube.
So every facet crosses the tube through the middle, at a right angle to the
surface. Both files are samples of bent sheet metal, and the face looks like the
edge of a sheet at a bend. That last point is a reading of the shape, not a
measurement.

With the deeper search, the exact STEP would have a half tube there in place of the
edge of the sheet. The vertices alone would not show it, as in the review of
#1199.

An earlier note for this issue, on a branch that is not in `main`, took the same
residual as a good fit. It did not look at the facets.

## What this does NOT show

- That no torus exists. The search has many starts and one control, and it is no proof.
- Which surface the two faces have. The best plane and the best cone are over the
  tolerance.
- Anything about other faces. Only the two faces of the issue were measured.
- Only Dev. No held-out file was opened (ADR-0005).

## Reopen criterion (ADR-0008)

Open it again if a file with one of these faces shows a stored torus for it, or if
a coarse torus with facets that follow it is missed by the search.

## Sources

- `docs/evidence/data/dyn-906-torus-deep-seed.csv` (one row per face; `follows_*` is the best torus that the facets follow)
- `docs/evidence/data/dyn-127-unfitted-face-census.csv` (the list of faces)
- `scripts/triage/n427_torus_deep_seed.py`
- Issue #853
