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
that are zero and left out. Without that, only 347 parts of dyn-890 had every face
read as the one of the file, and 49 had a false surface, as now.

```sh
python scripts/triage/n901_false_surface_census.py --selftest
python scripts/triage/n901_false_surface_census.py --census RUN.jsonl \
  --parts docs/evidence/data/dyn930-dev-parts.csv --source-root CHECKOUT --corpus-root DIR
python scripts/triage/n901_false_surface_census.py --build dyn-890=OLD.jsonl dyn-930=RUN.jsonl
python scripts/triage/n901_false_surface_census.py --check
```

Each column is an official list of exact parts and the `main` that wrote them:
`dyn-890` is the list of #1184 with `4b950a4f`, and `dyn-930` is the list of #1267
with `99b6f9d6`, after #1271.

## Result

<!-- dyn-901:result-table:begin (written by the script from the CSVs; do not edit) -->
| | dyn-890 | dyn-930 |
|---|---:|---:|
| exact parts read | 519 | 604 |
| parts with a false surface | 49 | 3 |
| of those, over 0.01 mm | 43 | 2 |
| of those, over 0.1 mm | 32 | 1 |
| parts where every face is the one of the file | 365 | 436 |
| faces | 19518 | 24657 |
| faces, the surface of the file | 14816 | 21426 |
| faces, false surface | 2093 | 31 |
| faces, partly covered | 342 | 658 |
| faces, not measured | 2267 | 2542 |
<!-- dyn-901:result-table:end -->

**The false surfaces of dyn-890 are facets.** A stored sphere, torus, cylinder or
cone came out as many flat faces or narrow strips, one per facet of the mesh.
`26ff109400d0` (`Billes.CATPart`) was the clearest case: one stored sphere was
hundreds of planes in the STEP file. #1228 joins the facets of a stored surface.

**Three parts of dyn-930 still have one:** `04adbcb7d69e`, `5e5e9258eeb6` and
`76a2bb524e3a`. Almost all their false faces are planes on a stored torus.

**49 before and 3 now does not mean that 46 are proved.** Of the 49 parts of dyn-890
with a false surface, 38 have every face equal to the file now, 2 still have a false
one, and in the other 9 some faces are partly covered or not measured. Four of the
eight spheres of `26ff109400d0` are like that.

## What this does NOT show

- The exact parts that were not read: those with no E5 surface record, one that
  passed the time limit of the census, and those that this machine does not
  have. They can have false surfaces too.
- Faces on fillets, extrusions and B-splines of the file. They have no analytic
  record, so they count as not measured.
- That the parts should lose their `exact_ok`. Rules 1 to 3 hold for them as
  they are written. A change of the rules is a decision of the owner (ADR-0006).
- The parts that are exact only since #1271. They are not in the list of dyn-930.

## Reopen criterion (ADR-0008)

A false torus, sphere or cone in a part that this census reads as `same`, or a
reader for the fillet and extrusion records, which would judge more faces.

## Sources

- `docs/evidence/data/dyn-901-parts.csv` (generated)
- `docs/evidence/data/dyn-901-false-faces.csv` (generated)
- `scripts/triage/n901_false_surface_census.py`
- `docs/adr/0006-preregistered-occt-exact-step-metric.md`
- Issue #1210
