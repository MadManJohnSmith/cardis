---
sources:
  - docs/evidence/data/dyn-887-n443-wrong-surface.csv
  - docs/evidence/data/dyn-887-n443-parts.csv
  - docs/evidence/data/dyn-887-n443-refused-edges.csv
  - docs/evidence/data/dyn-887-n443-whole-faces.csv
---
# dyn-887: some edges do not close because a face has the wrong surface (2026-12-22)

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
3. Three more lists run the same way: the regression sample
   `dyn126-regression-200`, the parts of dyn-886 that miss a surface only because of
   the split (before the change: `main` at `1e72db04`), and the exact parts of the
   official run dyn-890 (before the change: that run). The last list ran with the
   change on top of #1220, the second try with the surfaces of the file.
4. `n443_whole_faces_in_file.py` takes every face of the edge list, of the
   regression sample and of the ten parts gained in dyn-886 that the change reads as one cone, sphere or torus where the split gave several surfaces, and
   looks for it among the exact surfaces that the file stores (E5 records).

```sh
# for each part of the list
python scripts/triage/n443_refused_edges.py --corpus-root CORPUS --part SHA12 --out DIR/edges
python scripts/triage/n443_whole_faces_in_file.py --corpus-root CORPUS --part SHA12 --out DIR/whole
# for each arm and each list, with a manifest that has only those rows
python scripts/triage/exact_step_corpus_run.py --manifest LIST.csv --corpus-root CORPUS \
  --split dev --out-jsonl DIR/after94/p0.jsonl --emitter exact_step_emitter:emit_exact_step
python scripts/triage/build_dyn887_n443_wrong_surface.py --from-run DIR
python scripts/triage/build_dyn887_n443_wrong_surface.py --check
```

The public files of a few parts of the samples changed, so this machine does not
have them. They are not in the tables. The edges of two more parts (`2f1a6c001d9e` and
`f32351260640`) are not listed, because the first step takes too long on them here.
Both stay refused after the change.

## Result

<!-- dyn-887:result-table:begin (written by the builder from the CSVs; do not edit) -->
| key | value |
|---|---|
| parts, edge-spline-exceeded | 94 |
| exact_ok before, edge-spline-exceeded | 0 |
| exact_ok after, edge-spline-exceeded | 28 |
| lost, edge-spline-exceeded | 0 |
| parts, unfitted-faces, wrong split | 20 |
| exact_ok before, unfitted-faces, wrong split | 0 |
| exact_ok after, unfitted-faces, wrong split | 10 |
| lost, unfitted-faces, wrong split | 0 |
| parts, dyn126-regression-200 | 193 |
| exact_ok before, dyn126-regression-200 | 193 |
| exact_ok after, dyn126-regression-200 | 193 |
| lost, dyn126-regression-200 | 0 |
| parts, exact in dyn-890 | 718 |
| exact_ok before, exact in dyn-890 | 718 |
| exact_ok after, exact in dyn-890 | 716 |
| lost, exact in dyn-890 | 2 |
| after, edge-spline-exceeded | 59 |
| after, rule2 | 1 |
| after, rule3 | 4 |
| after, timeout | 2 |
| refused edges before | 881 |
| parts with a refused edge | 92 |
| with the whole mesh chain on both surfaces | 881 |
| with a curve through that chain on both surfaces | 147 |
| without one, and with two vertices only | 644 |
| whole faces read as CONICAL_SURFACE, where the file stores them | 151 |
| of those, in the file, CONICAL_SURFACE | 151 |
| whole faces read as SPHERICAL_SURFACE, where the file stores them | 77 |
| of those, in the file, SPHERICAL_SURFACE | 77 |
| whole faces read as TOROIDAL_SURFACE, where the file stores them | 59 |
| of those, in the file, TOROIDAL_SURFACE | 47 |
<!-- dyn-887:result-table:end -->

The two parts that the last list loses, `343b75614cc4` and `f23efa7773a9`, are not
lost by this change. `main` at `1e72db04` refuses both, since the better trimmed
meshes of #1187.

The rows on exact parts and on whole faces are the result. The rows on edges are weaker than the
first version of this note said. Most refused edges have only two vertices, so the
script measures the straight line between them. That does not prove that no curve on
both surfaces fits. The gain itself comes from the surfaces, because nothing else
changed.

Two of the 94 parts (`f32351260640` and `ff716a8865e0`) ended in a timeout here
before and after the change, and not in `edge-spline-exceeded`.

### Are the new surfaces in the file?

Many files store the exact surfaces, and the whole faces can be compared with them.
The comparison is by size: both radii of a torus, the radius of a sphere, the angle
of a cone. It does not compare the position.
In the parts that become exact, every whole face that can be compared is in the
file. In all these parts together, two parts have tori that are not there, and both
stay refused:

- `a34acec5af99` stores one torus, of another size. The radii of the faces are
  round numbers in inches, so the file seems to store only some of its surfaces.
- `df2ef82709e3` is a chip with pins. The bend of a pin is within the tolerance of
  a torus, but its radii are not round, so it may be a free blend.

The other files have no record of that kind, and this check says nothing about
them.

## The three causes and the change

These three are in `src/catpart/brep/surface_fit.py`. No tolerance, rule or limit
changed.

- **The split came before the curved surfaces.** `refine_face_groups` tried a
  plane and a cylinder on a face, and then split it at each dihedral over 15°.
  A coarse mesh of one torus has such dihedrals. Each strip then fitted a cone
  that is not in the model: `ae20200ac6ed` is a tube with 30° facets, and its
  bends became cones. The whole face now tries cone, sphere and torus first, up to
  512 vertices.
- **Two cylinders pass through the same few vertices.** A face with two rows of
  four vertices lies on its own cylinder and on a second one about a transverse
  axis. In `7ded692876be` the wrong one has the smaller residual, and both are far
  inside the tolerance. But the facet edges cut right through the wrong one. A face
  with 16 vertices or fewer now leaves out a cylinder when one of its facet edges
  turns more than 90° about the axis, and takes the one with the smallest residual
  among the rest.
- **The torus search started from the centroid of the face.** That is far from
  the axis of a bend or a fillet. When the two older searches fail, a third one
  takes the axis from the centre of the mesh rows.

### The axis of a sphere

A fourth change is in the writer, `src/catpart/brep/exact_solid.py`. It placed every
sphere on the axis +Z. The round bottom of a hole along X has a rim that passes
through both poles of that axis, and OCCT then took the other half of the ball.
Before, the split wrote that bottom as flat facets, so the fault did not show. The
first version of this change lost three exact parts that way: `a404256f8d3d`,
`bda049b6795a` and `9864e388e223`. The regression sample has none of them. Now the
writer keeps +Z unless the rim is near a pole, and then takes the axis whose poles are
farthest from it. The three are exact again, and their round bottom is one sphere.

### When the whole face is not taken

Vertices alone do not prove a surface. Three circles about one axis always lie on
some torus, so a flat ring and its chamfer in one record would become a torus with
error 0. The review of the first version found this. Three checks look at the
mesh as well:

- A torus with only three rows of vertices needs two equal steps between them,
  within 10%. More rows check the torus by themselves.
- A cone or a sphere cannot have a flat region of more than 8 vertices.
- No facet may turn more than 45° from the surface at its own vertices.

## What this does NOT show

- It is not the official exact rate, which moves only with a whole-Dev run.
- What it does alone on the exact parts of dyn-890. `f55f6ba7c826` needs #1220: with
  the change alone, its cone and its torus are right, and one edge between them is
  0.002 mm off. So this change goes in after #1220.
- The parts that stay refused are not explained one by one, and neither are the
  147 edges that have a curve on both surfaces.
- That every whole face is right. Flat bevels in one record whose corners lie on a
  cone, and that turn less than 45° from it, still become that cone.
- That the result does not depend on rounding. `aa35a372d154` and `edd35192eac6`
  are almost the same very small part. One is exact and the other stops at rule 3,
  and a change in the last digits of an axis swaps them.
- Only Dev. No held-out file was opened (ADR-0005).

## Reopen criterion (ADR-0008)

Measure again if a part that is exact here is refused on another machine, or if
the regression sample loses a part.

## Sources

- `docs/evidence/data/dyn-887-n443-parts.csv` (every list, one row per part)
- `docs/evidence/data/dyn-887-n443-refused-edges.csv` (one row per refused edge)
- `docs/evidence/data/dyn-887-n443-wrong-surface.csv` (generated from them)
- `docs/evidence/data/dyn-887-n443-whole-faces.csv` (one row per part and entity)
- `scripts/triage/n443_refused_edges.py`
- `scripts/triage/n443_whole_faces_in_file.py`
- `scripts/triage/build_dyn887_n443_wrong_surface.py`
- `tests/test_surface_fit_whole_face.py`
- `docs/evidence/data/dyn890-dev-parts.csv` (the exact parts of the official run)
- Issue #860
