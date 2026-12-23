---
sources:
  - docs/evidence/data/dyn-902-framed-brep-parts.csv
  - docs/evidence/data/dyn-902-framed-brep-laws.csv
---
# dyn-902: which Dev parts hold their B-rep in the framed records of CATPrtCont (2026-12-22)

Issue #1203, child of #813.

## Question

[dyn-896](2026-12-22-dyn-896-last-two-parts-of-813.md) found the whole B-rep of one part in the
length-framed records of `CATPrtCont`, which no route reads. How many Dev parts have such a
B-rep, which surfaces do its faces use, and do its laws hold on parts that already have a mesh?

## Method

`build_framed_brep_census.py` walks the records with `probe_bulk_stream.clusters` in every Dev
part that this machine has. It leaves out the parts whose public file changed and the ones of
20 MB or more, `cachete_soporte_mirror` among them. The scan counts runs of three records or
more, with a payload of at most 1 MiB, so a record alone is not in the table.

- **With ids:** the token of each record is its id, and no id repeats. The references can be
  followed, so the laws are tested on these parts.
- **No ids:** the token is one short number that repeats. The surface records are readable
  ([dyn-900](2026-12-22-dyn-900-stored-surface-retry.md)), and the references are not read yet.

## Result

<!-- dyn-902:parts-table:begin (written by the builder from the CSV; do not edit) -->
| form | parts | fail L2 | records | faces | of them, reference planes | edges |
|---|---:|---:|---:|---:|---:|---:|
| ids | 81 | 7 | 1193755 | 82443 | 2248 | 139684 |
| no ids | 279 | 9 | 5670937 | 475664 | not read | 653225 |
| no faces | 4 | 0 | 15 | 0 | not read | 0 |

| surface | faces, form with ids | records, all forms | parts, all forms |
|---|---:|---:|---:|
| plane | 74332 | 243971 | 360 |
| cylinder | 1208 | 14124 | 264 |
| cone | 12 | 832 | 64 |
| sphere | 13 | 1569 | 64 |
| torus | 12 | 9109 | 111 |
| extrusion | 730 | 1222 | 51 |
| wrapped_nurbs | 656 | 24142 | 73 |
| offset | 65 | 848 | 57 |
| nurbs | 4031 | 27299 | 93 |
| fillet | 1033 | 39857 | 136 |
| chamfer | 42 | 1424 | 57 |
| other | 44 | | |
<!-- dyn-902:parts-table:end -->

- **For L2 this stream gives little.** In each failing part of the form with ids, every face is a
  reference plane, the kind that a new part has, with corners 1 km away or more. They bound no
  solid. `d6aa6e71a25e` is one of them, so its negative in dyn-842 stands. What is left is
  `cachete_soporte_mirror` and the failing parts without ids, whose faces are not read here.
- **For exact STEP it gives surfaces.** #1202 uses the cylinders, cones, spheres and tori.
  The extrusions, offsets, fillets, chamfers and NURBS surfaces of these files are not read.

## The laws

<!-- dyn-902:laws-table:begin (written by the builder from the CSV; do not edit) -->
| law | parts | cases | hold | control | control_cases | control_hold |
|---|---:|---:|---:|---|---:|---:|
| the edges of a vertex end at one point | 81 | 12250 | 12203 | kind 2 of the line forms read as kind 1 | 12250 | 5796 |
| the vertex is a vertex of the mesh | 74 | 54533 | 26454 | the vertices moved by 0.5 mm on each axis | 54533 | 6 |
<!-- dyn-902:laws-table:end -->

- **The tree:** a body (`0x65`) names a shell list (`0x60`), then a shell (`0x61`), then faces
  (`0x5f`), loops (`0x62`), edges (`0x5e`) and vertices (`0x5d`).
- **Parameter record (`0x06`):** the ids of the curve and of its forms, a count, then one number
  and one mark for each id, of one byte or of four. So a value always says which form it belongs to.
- **Line form (`0x18`):** kind 0 has u0, v0, du, dv and two limits, as the short `0x96` form of
  E5. Kind 1 has u, and v is the parameter. Kind 2 has v, and u is the parameter. The kind is
  one byte, four times the kind and one more, or a number of two bytes.
- **The first law** takes the vertices where two edges or more give a point, and at least one
  form is of kind 1 or 2. It asks for all the points within 1e-6 mm. The control reads kind 2 as
  kind 1, which changes nothing at a corner where u and v are the same.
- **The second law** asks for a mesh vertex in the same cell of 0.01 mm, or in one beside it.
  The mesh comes from another store of the file. About half of the vertices are there, and
  almost none after a move of 0.5 mm. The other half can be of an older state of the model or a
  reference plane; this note does not separate them.

**The four classes that the issue asks for:**

- **`0x2c` is an extrusion:** a curve, a direction, two limits along it, the number 1, two zeros
  and the length of the profile, the order of the E5 `0xd2` record.
- **`0x37` is a fillet:** a guide surface, its two support surfaces and one form on each.
- **`0x3b` is a chamfer:** its own plane, its two support surfaces and one form on each.
- **`0x3d`** is under no face of the form with ids here, so it stays open.

## Can `8497f19a04c4` be read?

Yes for its planes and cylinders, 478 [derived: 380 + 98] of its 615 faces in dyn-896. The
others need the extrusion, the fillet, the chamfer and `0x3d`, and a mesh of the part needs all of
them. So the proposal is a reader of the form with ids that gives its records to the E5 reader
under their E5 classes. It is worth one part in L2, so exact STEP goes first.

## Reproduce

```sh
python scripts/triage/build_framed_brep_census.py --measure CORPUS_ROOT
python scripts/triage/build_framed_brep_census.py --ab docs/evidence/data/ab-ec05e84-66f829c-all-dev.csv
python scripts/triage/build_framed_brep_census.py --check
```

`tests/test_framed_brep_census.py` plants one square face in a synthetic stream and finds it,
with its corners.

## What this does NOT show

- That the bodies are closed, or that they are the last state of the model.
- The references of the form without ids.
- The Dev parts that this machine does not have.
- Anything about held-out files. None was opened (ADR-0005).

## Reopen criterion (ADR-0008)

- **L2:** a failing part of the form without ids whose faces are not only reference planes.
- **A law:** a part where the edges of a vertex end at different points.

## Sources

- `docs/evidence/data/dyn-902-framed-brep-parts.csv`
- `docs/evidence/data/dyn-902-framed-brep-laws.csv`
- `docs/evidence/data/ab-ec05e84-66f829c-all-dev.csv`, for the L2 status
- `docs/evidence/2026-11-19-bulk-stream.md`
- Issues #1203, #1202, #1197, #813
