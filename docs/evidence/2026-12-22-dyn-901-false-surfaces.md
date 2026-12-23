---
sources:
  - docs/evidence/data/dyn-901-parts.csv
  - docs/evidence/data/dyn-901-false-faces.csv
---
# dyn-901: exact parts with a surface that is not in the file (2026-12-22)

Issue #1210.

## Question

Rules 1 to 3 (ADR-0006) look at the mesh vertices. A wrong surface can go
through all of them. How many of the parts that are `exact_ok` have a surface
that is not the one of the model?

## Method and reproduce

The E5 records of a part store its true surfaces: planes, cylinders, cones,
spheres and tori. `scripts/triage/n901_false_surface_census.py` compares each
fitted face of the emitted solids with them, at the middle of every triangle
and of every edge. The docstring has the four verdicts. A face is `false` when
stored surfaces go through all its triangles and the fitted one is more than
2e-3 mm away from them somewhere between the vertices. That is twice the limit
of Rule 3, because each of the two surfaces can be 1e-3 mm off.

The count is a lower bound. A triangle takes the nearest of the stored surfaces
that go through it, and a face with a triangle that no record explains is not
judged. `e5_planar` does not read every form of the plane record, so the script
reads the others with their law: byte 25 is a mask of the numbers of the two axes
that are zero and left out. Without that, only 347 parts of `main` had every face
read as the one of the file, and 49 had a false surface, as now.

```sh
python scripts/triage/n901_false_surface_census.py --selftest
python scripts/triage/n901_false_surface_census.py --census main.jsonl \
  --parts docs/evidence/data/dyn890-dev-parts.csv --source-root CHECKOUT --corpus-root DIR
python scripts/triage/n901_false_surface_census.py --build main=main.jsonl
python scripts/triage/n901_false_surface_census.py --check
```

The column `main` is the official list of #1184 at `4b950a4f`. The other columns
are the gains of seven open pull requests, each with its own code: #1199 at
`9474e39a` (fit the whole face first), #1202 at `26bf5eef` (the surfaces of the
file), #1205 at `a225d257` (small faces), #1208 at `71ffd6ac` (sphere fit), #1209
at `e32eadf9` (joined strips), #1212 at `ce43ac09` (class `0x34`) and #1226 at
`a23ed907` (walls of thin raised shapes). Their parts overlap, so the columns do
not add up. The gains of #1212 have no E5 surface record, so it has no column.

## Result

<!-- dyn-901:result-table:begin (written by the script from the CSVs; do not edit) -->
| | main | #1199 | #1202 | #1205 | #1208 | #1209 | #1226 |
|---|---:|---:|---:|---:|---:|---:|---:|
| exact parts read | 519 | 22 | 35 | 7 | 7 | 16 | 12 |
| parts with a false surface | 49 | 9 | 6 | 3 | 1 | 0 | 1 |
| of those, over 0.01 mm | 43 | 4 | 6 | 3 | 0 | 0 | 1 |
| of those, over 0.1 mm | 32 | 3 | 1 | 0 | 0 | 0 | 0 |
| parts where every face is the one of the file | 365 | 8 | 18 | 2 | 5 | 0 | 1 |
| faces | 19518 | 3520 | 2581 | 636 | 364 | 92 | 4133 |
| faces, the surface of the file | 14816 | 2584 | 2061 | 414 | 357 | 38 | 3285 |
| faces, false surface | 2093 | 201 | 117 | 36 | 1 | 0 | 8 |
| faces, partly covered | 342 | 78 | 22 | 2 | 0 | 0 | 33 |
| faces, not measured | 2267 | 657 | 381 | 184 | 6 | 54 | 807 |
<!-- dyn-901:result-table:end -->

**The false surfaces are facets.** A stored sphere, torus, cylinder or cone comes
out as many flat faces or narrow strips, one per facet of the mesh.
`26ff109400d0` (`Billes.CATPart`) is the clearest case: one stored sphere is
hundreds of planes in the STEP file.

**No false torus and no false sphere was found**, in `main` or in the gains. In
the gains of #1199, every torus and every sphere that could be judged is the one
of the file, and its false faces are planes and cylinders.

**The false faces of the gains are facets too.** #1228 joins the facets of a
stored surface. With #1199, #1226 and #1228 in one tree, the nine parts of #1199
and #1226 that have a false face here are exact, and none has a false face left.
This was measured by hand, with OCCT, and is not in the CSVs.

## What this does NOT show

- The exact parts that were not read: those with no E5 surface record, one that
  passed the time limit of the census, and those that this machine does not
  have. They can have false surfaces too.
- Faces on fillets, extrusions and B-splines of the file. They have no analytic
  record, so they count as not measured.
- That the parts should lose their `exact_ok`. Rules 1 to 3 hold for them as
  they are written. A change of the rules is a decision of the owner (ADR-0006).
- An OCCT run of the gains. Each pull request has its own.

## Reopen criterion (ADR-0008)

A false torus, sphere or cone in a part that this census reads as `same`, or a
reader for the fillet and extrusion records, which would judge more faces.

## Sources

- `docs/evidence/data/dyn-901-parts.csv` (generated)
- `docs/evidence/data/dyn-901-false-faces.csv` (generated)
- `scripts/triage/n901_false_surface_census.py`
- `docs/adr/0006-preregistered-occt-exact-step-metric.md`
- Issue #1210
