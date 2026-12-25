---
sources:
  - docs/evidence/data/dyn-910-l2-parts-left.csv
---
# dyn-910: the Dev parts that still fail L2, one by one (2026-12-23)

Issue #1237, child of #820. On `main` at `c97b5d39`, 87 Dev parts fail L2
([L2 on all Dev](data/ab-ec05e84-66f829c-all-dev.csv)). Most of them have no solid, so an
empty mesh is the right answer for them. This note gives each part one reason, so that nobody
looks for a shape that is not there.

## Question

Which of these parts have a shape that the reader misses?

## Method and reproduce

A reference plane has no end, but the file still writes it as a face with four edges. The edges
are put very far away. So the test asks how far **every** edge of a face is:

- **Reference plane:** a plane with four line edges, all of them 1e6 mm away or more. This is
  the test of [dyn-825](2026-12-15-dyn-825-reference-plane-no-bounded-face.md).
- **Plane of an axis system:** the same, but the edges are 1e5 mm away. CATIA writes three of
  these for each axis system. dyn-825 does not name them, so they have a column of their own.
- **Other face:** all the rest. A curved surface, another number of edges, an edge that is no
  line, or a reference that names nothing is always `other`.

A part is negative only if it has three faces or more and none of them is `other`. So a face
that the scan reads badly stops the builder. It does not give a negative.

The scan looks for faces in the three forms that hold a B-rep, in every part:

- **E5 records**, with the readers of `src/catpart/geometry/e5_planar.py`.
- **The early chain**, with the ones of `src/catpart/geometry/early_brep.py`.
- **Length-framed records** ([bulk-stream note](2026-11-19-bulk-stream.md)). Some have ids and
  use the references of [dyn-896](2026-12-22-dyn-896-last-two-parts-of-813.md). The others have
  relative references, see below.

The scan reads the 27 parts of the second table, the control parts, `PalmDown5motors2` and the
four files that are not CATIA. The other rows come from CSVs that are already in the repo.

```sh
python scripts/triage/build_dyn910_l2_parts_left.py --scan --corpus-root DIR
python scripts/triage/build_dyn910_l2_parts_left.py --check
```

### Relative references

In the framed records without ids, each reference says how many records to go back or forward.
The two low bits of its first byte say which:

| first byte | meaning |
|---|---|
| low bits `01` | back by the byte divided by 4 |
| low bits `11` | forward by the byte divided by 4, plus one |
| `04` | back by the next byte |
| `08` | back by the next two bytes, low byte first |

The token in the header of the record uses the same code. It says how far the id is from the id
of the record before. With this law, every face of these parts in the two tables names one
surface and its loops.

## Result

**None of the 27 parts that were looked at again has a bounded face.** They hold planes, axis
systems, points, lines and sketches. Four more files are not CATIA files: three short text files
and one web page.

<!-- dyn-910:groups:begin (written by the builder from the CSV; do not edit) -->
| group | verdict | parts |
|---|---|---|
| only reference planes (dyn-825) | negative | 44 |
| looked at again here | negative | 27 |
| no geometry found (#810) | waits for the owner | 8 |
| not a CATIA file | negative | 4 |
| fillets (#1237) | has a fix | 1 |
| framed B-rep (#1203) | open | 1 |
| one degenerate facet (PalmDown5motors2) | waits for the owner | 1 |
| torus caps (#1201) | has a fix | 1 |
| **all** |  | 87 |
<!-- dyn-910:groups:end -->

So a reader can still gain the parts of #1201, #1203 and #1237. The parts of #810 and
`PalmDown5motors2` wait for the owner. The rest are negatives.

### The 27 parts

<!-- dyn-910:faces:begin (written by the builder from the CSV; do not edit) -->
| sha12 | name | form | faces | reference_planes | axis_system_planes | other_faces | note |
|---|---|---|---|---|---|---|---|
| 01bd888df54c | CAASddCreatePlate.CATPart | framed, no ids | 252 | 252 | 0 | 0 | the planes of a grid; the plate is not made yet |
| 05fe6c233d50 | CAAV5V6ExtCombinedCurve.CATPart | framed, no ids | 3 | 3 | 0 | 0 | two extrusion records that no face names, for a combined curve |
| 17aee4b024b1 | BENDABLE-PIPE-BW-4in.CATPart | E5 | 13 | 7 | 6 | 0 | axis systems, planes and lines of a catalog pipe, with no body |
| 1cb43c32e512 | Sample_Part.CATPart | E5 | 9 | 3 | 6 | 0 | axis systems and points |
| 258b2f1b47a8 | piston_wireframe.CATPart | E5 | 4 | 4 | 0 | 0 | points and lines of a wireframe |
| 3590d6f9f029 | WELD-W1.CATPart | framed, no ids | 17 | 11 | 6 | 0 | axis systems, planes and lines of a catalog weld, with no body |
| 3b9452edecb4 | CAASfdCreatePlate.CATPart | framed, no ids | 252 | 252 | 0 | 0 | the planes of a grid; the plate is not made yet |
| 4e8feabe34c9 | WT15x54.CATPart | framed, with ids | 4 | 4 | 0 | 0 | the sketch of a steel section, with no face on it |
| 540d2d33d9e9 | gsd_analytic_elements.CATPart | framed, no ids | 7 | 7 | 0 | 0 | two points, a line, an offset plane and an axis system |
| 550e4e2673be | 511.000_NOTE A.CATPart | framed, no ids | 3 | 3 | 0 | 0 | points, short lines and more planes that no face names |
| 61765d51d3d7 | BENDABLE-PIPE-BW-4in.CATPart | E5 | 13 | 7 | 6 | 0 | axis systems, planes and lines of a catalog pipe, with no body |
| 65564a9bbcaf | WT18x179.5.CATPart | framed, with ids | 4 | 4 | 0 | 0 | the sketch of a steel section, with no face on it |
| 67b37d06c40d | negative_empty_surface_imported.CATPart | framed, no ids | 3 | 3 | 0 | 0 | an empty set with one line |
| 7bd0eeed0006 | grid.CATPart | early chain | 6 | 6 | 0 | 0 | three offset planes and their intersection lines |
| 853788c3cb1f | WT15x54.CATPart | framed, with ids | 4 | 4 | 0 | 0 | the sketch of a steel section, with no face on it |
| 8b4ff4016014 | rod_wireframe.CATPart | E5 | 5 | 5 | 0 | 0 | points and lines of a wireframe |
| 94c525cd7c08 | CAAAxisSystemBRep.CATPart | E5 | 8 | 5 | 3 | 0 | an axis system, a plane and the lines of a sketch |
| 989d1329852d | WELD-W1.CATPart | E5 | 17 | 11 | 6 | 0 | axis systems, planes and lines of a catalog weld, with no body |
| 9fa8cb5a11b7 | WT18x179.5.CATPart | framed, with ids | 4 | 4 | 0 | 0 | the sketch of a steel section, with no face on it |
| b1f88de57714 | WELD-W1.CATPart | E5 | 17 | 11 | 6 | 0 | axis systems, planes and lines of a catalog weld, with no body |
| b859a61d1ab6 | 550.000_NOTE A.CATPart | framed, no ids | 3 | 3 | 0 | 0 | nothing else |
| be3ff6914600 | WT15x54.CATPart | framed, with ids | 4 | 4 | 0 | 0 | the sketch of a steel section, with no face on it |
| d6aa6e71a25e | curva_ejemplo.CATPart | framed, with ids | 10 | 10 | 0 | 0 | one spline with its points and planes |
| e1cef8ab71c5 | C10x15.3.CATPart | framed, with ids | 4 | 4 | 0 | 0 | the sketch of a steel section, with no face on it |
| e7bc62593f30 | BENDABLE-PIPE-BW-2in.CATPart | E5 | 13 | 7 | 6 | 0 | axis systems, planes and lines of a catalog pipe, with no body |
| e87d1693be70 | BENDABLE-PIPE-BW-4in.CATPart | framed, no ids | 13 | 7 | 6 | 0 | axis systems, planes and lines of a catalog pipe, with no body |
| ed72c188c83a | CAAInfReadDocument.CATPart | E5 | 3 | 3 | 0 | 0 | nothing else |
<!-- dyn-910:faces:end -->

### The control

The same test on parts that do have solids. It finds bounded faces in each form, so an empty
`other_faces` column above is not a blind test. The builder stops if a form has fewer than two
control parts, or if one of them has no bounded face.

<!-- dyn-910:control:begin (written by the builder from the CSV; do not edit) -->
| sha12 | name | form | faces | reference_planes | axis_system_planes | other_faces |
|---|---|---|---|---|---|---|
| 002e03ea0325 | CAACafSearch.CATPart | E5 | 25 | 8 | 0 | 17 |
| 026d67260073 | _NPart#308450.CATPart | framed, no ids | 11 | 3 | 0 | 8 |
| 06df2565c259 | version_fta_v1_scaffold.CATPart | framed, no ids | 23 | 8 | 0 | 15 |
| 084841b3a206 | CAAPstPad1_1.CATPart | early chain | 7 | 3 | 0 | 4 |
| 0dbe12085caa | Deck_014.1.CATPart | framed, with ids | 10 | 3 | 0 | 7 |
| 118170412e86 | pd_multibody_booleans.CATPart | framed, no ids | 67 | 11 | 0 | 56 |
| 221df959a653 | SP02_ALPHA_RETREINT.CATPart | E5 | 15 | 4 | 0 | 11 |
| 2e1684b0e046 | CAAGsiCreateJoinSurface.CATPart | early chain | 7 | 5 | 0 | 2 |
| 2f59686f3623 | BranchableBundleSegment41.CATPart | framed, with ids | 12 | 7 | 0 | 5 |
| 7defbc3a9392 | Jack_Frame.CATPart | E5 | 216 | 3 | 0 | 213 |
| c807a7adb074 | CAAPriPad.CATPart | early chain | 13 | 3 | 0 | 10 |
<!-- dyn-910:control:end -->

## PalmDown5motors2

This part has a good mesh and fails only because one facet is counted as degenerate:

<!-- dyn-910:palm:begin (written by the builder from the CSV; do not edit) -->
| sha12 | name | note |
|---|---|---|
| bad44bdf52f5 | PalmDown5motors2.CATPart | triangles 187180; of zero area 0; manifold true; open edges 28; counted as degenerate 1: loop 47132 47132 47117 of the record 0x49 of 2 triangles at byte 217075157; other triangles on its edge 2 |
<!-- dyn-910:palm:end -->

The mesh is manifold. It has open edges, and L2 allows an open sheet. No triangle of the mesh
has zero area. The counted facet is one of the two in its record, and the file itself writes the
same vertex twice in it. The record has the right length, so this is no reading error. The facet
has no area, and other triangles already use its edge two times. So the reader loses no surface.

To pass this part, the gate would have to stop counting a facet that the file writes with a
repeated vertex. `src/catpart/geometry/composite.py` already takes such facets out of the
records with an extended header. For the others it counts them, and that is what L2 reads as a
failure. A change here changes what the gate means, so the owner decides.

## What this does NOT show

- **#810:** its parts were not measured here. The scan does not say that they have no shape.
- **Other places in the file:** the test sees faces in the three forms above. A shape in a form
  that nobody has found would not show.
- **The `note` column:** it comes from the names in the file and from the first look at each
  part. No test checks it. The verdict does not use it.
- **The relative references in general:** the law is checked on the parts of these tables only.
  In larger Dev parts some faces still do not resolve with it, so a reader needs more work.
- **Edges without a number:** some p-curves have a short form with no readable number. Such an
  edge does not count against a reference plane, but one edge at least must have a number.
- **The fixes:** the L2 comparison of #1201 and #1237 is in their pull requests.
- **Held-out parts:** none was opened.

## Reopen criterion (ADR-0008)

- **A negative part:** a face in it that has an end, in any form.
- **`PalmDown5motors2`:** the owner's decision about a facet with a repeated vertex.
- **The parts of #810:** the owner's decision there.

## Sources

- `docs/evidence/data/dyn-910-l2-parts-left.csv`, written by
  `scripts/triage/build_dyn910_l2_parts_left.py --scan`
- `docs/evidence/data/ab-ec05e84-66f829c-all-dev.csv`, column `head_status`, for the failing parts
- `docs/evidence/data/dyn-825-reference-plane-no-bounded-face.csv`, for the parts of dyn-825
- `docs/evidence/data/dyn-129-census.csv`, for the files that are not CATIA
- `docs/evidence/data/dyn-151-store-probes.csv`, for the parts of #810
- `docs/evidence/2026-11-19-bulk-stream.md`
- `docs/evidence/2026-12-22-dyn-896-last-two-parts-of-813.md`
- Issues #810, #820, #1201, #1203, #1237
