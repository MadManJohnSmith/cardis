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
starts the fit from every axis and every seed that `fit_torus_group` has, as a
deeper search would. Of the tori that pass the vertices, it keeps the one nearest to
the facets, so a real torus cannot hide behind another one. Then it compares this
torus with the facets, and not only with the vertices.

**Positive control** (added on 2026-12-23, after the review of #1219 by Neon). The
first version of the script did not find a real torus patch away from the origin, so
its negative result had no support. `tests/test_n427_torus_deep_seed.py` gives it a
patch of 60° by 60° with radii of 10 and 2 mm, at the origin and at (300, -120, 75),
with the right axis, a wrong one and none. The search finds it in all of them, and its
facets turn less than 15°. The two faces were measured again with this search, and
the conclusion is the same.

```sh
python scripts/triage/n427_torus_deep_seed.py --measure --corpus-root CORPUS
python scripts/triage/n427_torus_deep_seed.py --check
```

## Result

**The torus exists only at the vertices, so the deeper search must not go in.**

| part | face | vertices | best torus, major and minor radius | farthest vertex | farthest facet middle | least turn of a facet |
|---|---:|---:|---|---:|---:|---:|
| `96a08dd2f098` | 14 | 13 | 3.499 and 0.5001 mm | 3.963e-05 mm | 0.3984 mm | 88.82° |
| `9b8fc438a6cc` | 12 | 13 | 3.499 and 0.5001 mm | 3.963e-05 mm | 0.3984 mm | 88.82° |

The face is almost flat: a plane is 0.01217 mm from its farthest vertex. Its
vertices are on two arcs, and the best torus has one arc on each side of its tube.
So every facet crosses the tube through the middle, almost at a right angle to the
surface. Both files are samples of bent sheet metal, and the face looks like the
edge of a sheet at a bend. That last point is a reading of the shape, not a
measurement.

With the deeper search, the exact STEP would have a half tube there in place of the
edge of the sheet. The vertices alone would not show it, as in the review of
#1199.

An earlier note for this issue, on a branch that is not in `main`, took the same
residual as a good fit. It did not look at the facets.

## What this does NOT show

- Which surface the two faces have. The best plane and the best cone are over the
  tolerance.
- Anything about other faces. Only the two faces of the issue were measured.
- Only Dev. No held-out file was opened (ADR-0005).

## Reopen criterion (ADR-0008)

Open it again if a file with one of these faces shows a stored torus for it, or if
a coarse torus with facets that follow it is missed by the search.

## Sources

- `docs/evidence/data/dyn-906-torus-deep-seed.csv` (one row per face)
- `docs/evidence/data/dyn-127-unfitted-face-census.csv` (the list of faces)
- `scripts/triage/n427_torus_deep_seed.py`
- Issue #853
