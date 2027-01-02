---
sources:
  - docs/evidence/data/dyn-1003-stored-edges.csv
  - docs/evidence/data/dyn-1003-stored-edges-parts.csv
  - docs/evidence/data/dyn-1003-dev-status.csv
---
# dyn-1003: Edges of a stored solid near both of their faces (2027-01-02)

Issue #1895, after dyn-1001. Writer only: Rules 1 to 3, the tolerances and the
published figures are not touched.

## Question

With every edge measured, how many `exact_ok` Dev parts have one more than
0.001 mm from the surface of its own face, and how many can the writer correct
without losing a part?

## Cause

dyn-1001 left the solids that the file stores as they were. There an edge has one
curve for each of its two faces, and the writer takes one of them. On a tolerant
edge the two curves part, so the edge is off the other face by that distance.

Two more causes were in the way:

* a knot that a file has twice, but for rounding (0 and 4.4e-16), made the fit of
  an edge fail;
* on the mesh road, a projected spline was checked at three points of each span,
  and one between a cone and a cylinder was 0.00116 mm away before the first of
  them.

## Change

* `settled_edges.py`: an edge more than 0.001 mm from one of its faces moves toward
  both, half of the way, three quarters or all of it, whichever is the first to put
  it within the limit. Where the faces cross, all of the way is their intersection;
  where they are side by side, the middle.
* The facets of the file have corners on the stored edge, and Rule 3 lets each be
  0.001 mm from its face. So the edge does not move when that would leave a corner
  further behind.
* It is all or nothing for each body. If one of its edges has no such place, the
  body is written as before.
* `_chain_curve` measures a relaxed spline at eight points of each span, and builds
  it again with half of the bound when one is over it.
* Two cuts of a fitted edge that are one knot become one.

## Method and reproduce

* `dyn-1003-dev-status.csv`: the Dev parts that dyn-1001 ran, with the change of
  dyn-1001 (before) and with this one (after), by `exact_step_corpus_run.py` with
  its default limits. `same_step` compares the two STEP texts without the
  `FILE_NAME` line. `*_mm` is the largest distance from any edge to the surface of
  any of its faces in the STEP as OCCT 8.0.1 reads it, at 65 points of each edge or
  four of each knot span, whichever is more.
* `dyn-1003-stored-edges-parts.csv`: the parts over 0.001 mm before. `half_gap_mm`
  is half of the distance between the two surfaces next to the worst edge, found by
  projecting from one to the other until it stops falling, so an edge there is at
  least that far from one of them. `angle_deg` is the angle between the two. `corner_gap_mm` is the largest distance from a facet corner on such an edge
  to the other face: over 0.002 mm, an edge within 0.001 mm of that face is more
  than 0.001 mm from the corner.

`scripts/triage/build_dyn1003_stored_edges.py` writes
`docs/evidence/data/dyn-1003-stored-edges.csv` and the table under Result from
them; `--check` recomputes both and writes nothing. The official A/B is
`docs/evidence/data/ab-fdd6381-cf4d7f3-dyn126-regression-200.csv`.

```sh
python scripts/triage/build_dyn1003_stored_edges.py
python scripts/triage/build_dyn1003_stored_edges.py --check
```

## Result

<!-- dyn-1003:result-table:begin (written by the builder from the CSV; do not edit) -->
| measure | before | after |
|---|---|---|
| Dev parts exact_ok in the runs compared | 1162 | 1162 |
| of them with an edge over 0.001 mm from the surface of its face | 44 | 34 |
| of them with an edge over 0.002 mm from the surface of its face | 35 | 34 |
| of them with an edge over 0.005 mm from the surface of its face | 20 | 20 |
| of them with an edge over 0.01 mm from the surface of its face | 3 | 3 |
| parts that the writer corrects: edge over the limit | 10 | 0 |
| parts at 0.001000000 mm: edge over the limit | 0 | 0 |
| parts where the facet corners hold the edge: edge over the limit | 5 | 5 |
| parts where the two surfaces are too far apart: edge over the limit | 29 | 29 |
<!-- dyn-1003:result-table:end -->

No part is lost. 10 parts have another STEP text, and for the rest it is the same.
The official A/B over `dyn126-regression-200` gives the same result on both sides; none
of the 10 is in that sample, so for them the evidence is the run of the table.
OpenCascade's self-interference check gives the same findings for those 10 before
and after.

The parts that stay over the limit are of two kinds, and the numbers are of the
file:

* **The two surfaces are too far apart**, 29 parts. 21 [derived: 13 + 8]
  of them look like threads: a B-spline flank at 60 or 75 degrees [derived: column
  angle_deg] that ends before it gets to the cylinder. In the others the two faces run side by side. The best edge
  that the search finds is from 0.00152 mm
  (`89f6f5ec67dd`) to 0.00493 mm (`ae857334925e`) from one of the two. To write a
  thread closer, the flank would have to go on past the border that the file gives
  it, and that surface is not in the file.
* **The facets hold the edge**, 5 parts: the surfaces cross, but the facet corners
  are on one of them from 0.00202 to 0.00324 mm from the other. Written on the
  intersection, `1734e1ea9cfb` and `2bfc85fd0179` fail Rule 3 (0.00286 and
  0.00203 mm [derived: runner rows of a trial with no such guard]).

5 more parts are at 0.001000000 mm: letters that stand one micrometre out of their
ground, where the edge is on one of the two planes. They are not over the limit.

## What this does NOT show

- The full Dev run is on `c766419e`. The later commits change only what happens to
  an edge that is over the limit, and the speed of that test. On the last one I ran
  the 49 [derived: rows of the parts CSV] parts of the second table.
- 49 [derived: 1381 - 1332] Dev parts were not in the full run, most of them slow and
  not exact before. `a61588e5fe2c` and `17930babf0fd`, exact before, are in the table
  by their STEP text, which is the same: the second one runs out of the 60 s of the
  validator here in some runs, with and without this change.
- `88fe100d5480` also gets to that limit on this machine: it was over it with other
  work running and under it alone, and its STEP text is the same as before.
- The test of every edge costs time: 13 s of 257 on `a61588e5fe2c`, the slowest part
  with many patches [derived: one timed run of the emitter]. The limit is 300 s.
- The distance is measured at points, not proved along the whole edge.
- The environment had `cadquery-ocp` 8.0.1.2.0; the repo pins 8.0.1.1.0. Both carry
  OCCT 8.0.1.
- Held-out was not opened. The official figures are the owner's run, not this one.

## Reopen criterion (ADR-0008)

A Dev part that is `exact_ok` with dyn-1001 and not with this change, or a part of
the two groups that stay over the limit with an edge within 0.001 mm of both faces
that passes Rule 3.

## Sources

- `docs/evidence/data/dyn-1003-stored-edges.csv` (generated)
- `docs/evidence/data/dyn-1003-stored-edges-parts.csv`, `dyn-1003-dev-status.csv`
- `scripts/triage/build_dyn1003_stored_edges.py`
- `docs/evidence/2027-01-02-dyn-1001-far-edges.md`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #1895
