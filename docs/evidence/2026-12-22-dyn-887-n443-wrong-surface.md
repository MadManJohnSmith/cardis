---
sources:
  - docs/evidence/data/dyn-887-n443-wrong-surface.csv
  - docs/evidence/data/dyn-887-n443-parts.csv
  - docs/evidence/data/dyn-887-n443-refused-edges.csv
---
# dyn-887: most edges that do not close are between faces with the wrong surface (2026-12-22)

Issue #860.

## Question

`edge-spline-exceeded` refuses a part when no curve on both fitted surfaces of
an edge follows the mesh. dyn-173 split the 86 parts of that time into three
causes, and dyn-278 closed the largest one, branch bridge, as a structural
limit: the two ends of the edge are on different branches of the intersection.
The issue asks for one more attempt. Is the edge the problem, or are the
surfaces?

## Method and reproduce

1. `n443_refused_edges.py` lists every refused edge of the 94 [derived: 91 + 3]
   Dev parts that end in `edge-spline-exceeded` with the code of `4b950a4f`:
   the 91 of dyn-882 and the 3 more of dyn-883. For each edge it measures how
   far the mesh chain is from both surfaces.
2. The parts are run before (`4b950a4f`) and after the change with the official
   per-part runner, its Rules 1 to 3 and its limit of 300 s
   [derived: default of `--part-timeout-s`].
3. The same two runs on the regression sample `dyn126-regression-200`.

```sh
# for each part of the list
python scripts/triage/n443_refused_edges.py --corpus-root CORPUS --part SHA12 --out DIR/edges
# for each arm and each list, with a manifest that has only those rows
python scripts/triage/exact_step_corpus_run.py --manifest LIST.csv --corpus-root CORPUS \
  --split dev --out-jsonl DIR/after94/p0.jsonl --emitter exact_step_emitter:emit_exact_step
python scripts/triage/build_dyn887_n443_wrong_surface.py --from-run DIR
python scripts/triage/build_dyn887_n443_wrong_surface.py --check
```

The public files of a few parts of the samples changed, so this machine does not
have them. They are not in the tables. Three parts of the list took more than
10 minutes in the first step here (`2f1a6c001d9e`, `f32351260640` and
`ff716a8865e0`), so their edges are not listed. All three stay refused after the
change.

## Result

<!-- dyn-887:result-table:begin (written by the builder from the CSVs; do not edit) -->
| key | value |
|---|---|
| parts, edge-spline-exceeded | 94 |
| exact_ok before, edge-spline-exceeded | 0 |
| exact_ok after, edge-spline-exceeded | 29 |
| lost, edge-spline-exceeded | 0 |
| parts, dyn126-regression-200 | 193 |
| exact_ok before, dyn126-regression-200 | 193 |
| exact_ok after, dyn126-regression-200 | 193 |
| lost, dyn126-regression-200 | 0 |
| after, edge-spline-exceeded | 60 |
| after, rule2 | 1 |
| after, rule3 | 4 |
| refused edges before | 880 |
| parts with a refused edge | 91 |
| edges with the whole mesh chain on both surfaces | 880 |
| edges with a curve through that chain on both surfaces | 147 |
<!-- dyn-887:result-table:end -->

The mesh is not the problem. All 880 refused edges have a chain whose vertices
lie on both fitted surfaces inside the rule-3 budget. In 733 [derived: 880 - 147]
of them, a curve through that chain leaves one of the surfaces by more than the
budget: two surfaces that share a few vertices do not share the line between
them. The other 147 have such a curve and are refused all the same; this note
does not explain them.

With the change, 29 of the 94 parts become exact, and no part of the regression
sample is lost. In 5 more parts every edge closes, but the solid then
fails rule 2 or rule 3, so they stay refused. The other 60 still have at least
one refused edge.

## The three causes and the change

All three are in `src/catpart/brep/surface_fit.py`. No tolerance, rule or limit
changed.

- **The split came before the curved surfaces.** `refine_face_groups` tried a
  plane and a cylinder on a face, and then split it at each dihedral over 15°.
  A coarse mesh of one torus has such dihedrals. Each strip then fitted a cone
  that is not in the model: `ae20200ac6ed` is a tube with 30° facets, and its
  bends became cones. The whole face now tries cone, sphere and torus first. A
  guard refuses a surface that a facet leaves by more than 45°, because the
  flats of a step can share their few vertices with a cone.
- **Two cylinders pass through the same few vertices.** A face with two rows of
  four vertices lies on its own cylinder and on a second one about a transverse
  axis. In `7ded692876be` the wrong one has the smaller residual, 3.7e-6 mm
  against 2.1e-5 mm, and both are far inside the tolerance. A face with 16
  vertices or fewer now takes the cylinder closest to the middle of its facet
  edges, because a tessellator keeps its chords near the surface.
- **The torus search started from the centroid of the face.** That is far from
  the axis of a bend or a fillet. When the two older searches fail, a third one
  takes the axis from the centre of the mesh rows.

## What this does NOT show

- It is not the official exact rate, which moves only with a whole-Dev run.
- It says nothing yet about `unfitted-faces`. The same change gives some of those
  parts a surface, and #846 and #1191 measure them.
- The parts that stay refused are not explained one by one, and neither are the
  147 edges that have a curve on both surfaces.
- Only Dev. No held-out file was opened (ADR-0005).

## Reopen criterion (ADR-0008)

Measure again if a part that is exact here is refused on another machine, or if
the regression sample loses a part.

## Sources

- `docs/evidence/data/dyn-887-n443-parts.csv` (both samples, one row per part)
- `docs/evidence/data/dyn-887-n443-refused-edges.csv` (one row per refused edge)
- `docs/evidence/data/dyn-887-n443-wrong-surface.csv` (generated from them)
- `scripts/triage/n443_refused_edges.py`
- `scripts/triage/build_dyn887_n443_wrong_surface.py`
- `tests/test_surface_fit_whole_face.py`
- Issue #860
