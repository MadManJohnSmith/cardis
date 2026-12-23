---
sources:
  - docs/evidence/data/dyn-905-facet-repair.csv
---
# dyn-905: faces made of facets take the surface that the file stores (2026-12-22)

Issue #1217. It follows the census of dyn-901 (#1210).

## Question

A small ball or fillet can reach exact STEP as many flat faces: every vertex of
the mesh is on them, so Rules 1 to 3 pass, but the surface is not the one of
the model. The file often stores the true one. Can the writer use it, and does
it lose a part?

## Method and reproduce

`src/catpart/brep/facet_repair.py` looks at the faces after the fits. A triangle
is false when its corners are within 1e-3 mm of a stored sphere, torus, cylinder
or cone that it follows, but its face is more than 2e-3 mm away from it between
the corners. These stay as they are:

- a flat face on a plane that the file stores
- a flat face with more than four corners, which is a flat of the model
- a face that is on its stored surface already

The false triangles that touch each other on one stored surface become one face.
Their neighbours on the same surface join them, and a face beside them takes the
exact numbers of its own stored surface. A triangle with all its three neighbours
in the face closes a gap of the mesh, so it joins too. If it is on a stored plane,
it joins only as a sliver, with its third corner on the short arc over its longest
side. Without that, the flat end of a wall with three facets was lost, which no
Dev part has but the second review of #1228 built. The writer runs again with the new
faces, and the result counts only if it is not a refusal. A part with no false
face does not run twice, and its STEP file does not change. The second run counts
in the time limit of the part, so a slow part can end in a timeout there. Only the E5 records
are used, because no plane is read in the framed ones.

The planes matter as much as the curved surfaces, because a real flat with four
corners on a shaft looks like a facet. `e5_planar` reads some forms of the plane
record. All the forms that leave numbers out follow one law: byte 25 is a mask of
the six numbers of the two axes that are zero. With it, the 38,262 records of the
Dev parts that `e5_planar` reads this way give the same plane, and 3,460 more can
be read. Nine records in nine parts cannot, and those parts have no repair. The
review of #1228 found this: before it, four flats of `0b21494c92d9` went into a
cone.

The CSV has the 71 Dev parts where the writer finds such facets. They come from
a search of the exact parts of #1184, the parts that #1202 brings to the end of
the writer, and the ones that OCCT refuses today, on top of #1202. A part that
the writer refuses in all its tries cannot change, so it is not in the search.
Of the 1,381 Dev parts, 62 were not available on this machine. The runner has
200 s per part and OCP 8.0.1.1:

```sh
export PYTHONPATH=src:scripts/triage
python scripts/triage/exact_step_corpus_run.py --split dev --corpus-root DIR \
  --part-timeout-s 200 --out-jsonl after.jsonl
python scripts/triage/exact_step_corpus_run.py --split dev --corpus-root DIR \
  --part-timeout-s 200 --out-jsonl before.jsonl \
  --emitter exact_step_emitter:emit_exact_step_no_facet_repair
python scripts/triage/n901_false_surface_census.py --census census.jsonl \
  --parts LIST --source-root CHECKOUT --corpus-root DIR
python scripts/triage/build_dyn905_facet_repair.py --check
```

## Result

<!-- dyn-905:result-table:begin (written by the builder from the CSV; do not edit) -->
| | facets | repaired |
|---|---:|---:|
| parts | 71 | 71 |
| exact STEP | 65 | 68 |
| parts with a false face | 60 | 4 |
| false faces | 2417 | 35 |
| faces | 12623 | 9552 |
| planes | 9440 | 6514 |
| cylinders | 2659 | 2303 |
| cones | 299 | 386 |
| spheres | 86 | 149 |
| tori | 137 | 198 |
<!-- dyn-905:result-table:end -->

**No part is lost, and three are gained:** `2b7d5e73dd24`, `5ec5c865235e` and
`d8c1bbc27d9f`, which fail Rule 2 or Rule 3 with their facets. Three parts fail
before and after.

**Almost every false face is gone.** The two `Billes.CATPart` (`26ff109400d0` and
`c56e46173d4d`) had 416 faces for eight balls, and now they have eight, all of
them spheres. `f4d15246bacc`, the worst part of dyn-901, goes from 76 faces to 6.

The parts that still have a false face:

- `76a2bb524e3a`: the writer refuses the second result with
  `edge-spline-exceeded`, so the part keeps the first one.
- `5e5e9258eeb6`: its facets are on a torus whose tube is wider than its ring.
  The writer takes only ring tori, so they stay.
- `04adbcb7d69e`: nine flat faces of three triangles with five corners. The rule
  of four corners takes them for flats of the model.
- `356c3a7daada`: one cylinder that goes over two stored cylinders and a plane.

## Verdict

**CONFIRMED**: the parts of dyn-901 stay exact with the surfaces of the file, and
all but four of these parts have no false face left.

## What this does not show

- Parts with no E5 records. Nothing says there if a flat face is a facet.
- A real flat with three or four corners on a curved surface, if the file does
  not store its plane. The writer would bend it. The volume check of Rule 3 is
  the only guard.
- Files that OCCT accepts and CATIA draws in another way.
