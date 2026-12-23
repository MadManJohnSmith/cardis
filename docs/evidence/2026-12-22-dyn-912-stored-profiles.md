---
sources:
  - docs/evidence/data/dyn-912-stored-profiles-records.csv
  - docs/evidence/data/dyn-912-stored-profiles-files.csv
  - docs/evidence/data/dyn-912-stored-profiles-checks.csv
  - docs/evidence/data/dyn-912-stored-profiles-distinct.csv
  - docs/evidence/data/dyn-912-stored-profiles-claims.csv
---
# dyn-912: one reader for stored B-spline curves, revolutions and extrusions (2026-12-22)

Issue #1232. It follows dyn-820 (CRV-06), dyn-826 (SRF-06) and dyn-852 (SRF-07).

## Question

Three L3 constructs are not `decoded` because their law lives only in triage scripts, or had
too few records: CRV-06 (B-spline curve), SRF-06 (surface of revolution) and SRF-07 (extruded
surface). Does one reader in `src/` take all of their records on Dev, also the ones in the
length-framed store, and do other records of the file agree with what it reads?

## Method

`src/catpart/brep/stored_profiles.py` has one function for each law. The same law reads two stores:

| record | E5 class | framed class |
|---|---|---|
| B-spline curve | `0x82` | `0x16` |
| Hermite curve (a B-spline of degree 5) | `0x78` | `0x15` |
| revolution | `0xd3` | `0x2d` |
| extrusion | `0xd2` | `0x2c` |

A payload has to have the exact length, finite numbers, knots that grow, limits in order, and
unit and orthogonal axes within 1e-9. Any other payload is refused.

**References without ids.** [dyn-902](https://github.com/MadManJohnSmith/cardis/issues/1203) left
the references of the framed runs without ids unread. They are steps. The token of a record is
the step from the id of the record before it. A reference is the step back from the record that
holds it. The two low bits of the first byte say where the number is and its sign.

**What was not read before:**

- The two u32 that dyn-826 and dyn-852 left open are knot segments. The profile range is an offset
  inside a first segment and an offset inside a last one.
- The u32 of the revolution after its marks is the knot of the profile where segment 1 starts.
- The angle of a revolution is 0 at the profile itself, and not at the U axis. dyn-826 took it
  from U, which is the same only when the profile is on U.
- The start angle of an ellipse p-curve (`0x98`) is a turn of its axes.

`build_dyn912_stored_profiles.py --measure` reads the Dev parts that are here with their own
sha256. The rest of the public files changed or went away. Each check uses a record that is not
the one under test, or the mesh, and has a control that reads one thing wrong on purpose:

- **range**: the profile range of a surface against the range in the curve record;
- **edge**: an edge has one p-curve on each of its two surfaces, and both have to give the same
  three points in space. Edges between two surfaces of the same class count apart. For an
  extrusion only edges along its direction count, because on the others the direction can cancel
  out. An edge with an ellipse p-curve is not compared, because that record can hold a longer
  range than the edge;
- **vertex**: the end of a curve against another curve at the same vertex. Copies do not count;
- **mesh**: vertices of the mesh on a surface that a stored curve sweeps;
- **meridian**: the profile of a revolution in one plane with the axis.

The bars are the ones that exist: 1e-3 mm (`surface_fit.TOL_MM`), 1e-6 mm (dyn-140), 1e-9 for
frames and ranges, and 0.98 on 30 cases for `confirmed` (ADR-0009). Many Dev parts are copies or
versions of others, so here 30 of the cases have to be distinct.

## Result

<!-- dyn-912:records-table:begin (written by the builder from the CSV; do not edit) -->
| record | store | parts | records | keep the law |
|---|---|---:|---:|---:|
| B-spline curve | E5 | 54 | 149 | 149 |
| B-spline curve | framed, ids | 7 | 10 | 10 |
| B-spline curve | framed, no ids | 6 | 90 | 90 |
| Hermite curve | E5 | 55 | 68 | 68 |
| Hermite curve | framed, ids | 2 | 2 | 1 |
| Hermite curve | framed, no ids | 21 | 128 | 128 |
| revolution | E5 | 8 | 26 | 26 |
| revolution | framed, ids | 0 | 0 | 0 |
| revolution | framed, no ids | 24 | 183 | 183 |
| extrusion | E5 | 40 | 163 | 163 |
| extrusion | framed, ids | 21 | 161 | 161 |
| extrusion | framed, no ids | 35 | 1862 | 1862 |
<!-- dyn-912:records-table:end -->

<!-- dyn-912:claims-table:begin (written by the builder from the CSV; do not edit) -->
| claim | parts | cases | distinct | hold | rate | label | control | control cases | control holds |
|---|---:|---:|---:|---:|---:|---|---|---:|---:|
| DYN912_files_read | 1319 | 1381 |  | 1319 | 0.955105 | fact |  |  |  |
| DYN912_crv06_layout_bspline | 67 | 249 | 210 | 249 | 1.000000 | confirmed |  |  |  |
| DYN912_crv06_layout_hermite | 77 | 198 | 176 | 197 | 0.994949 | confirmed |  |  |  |
| DYN912_srf06_layout | 32 | 209 | 135 | 209 | 1.000000 | confirmed | records of other classes, of 73 to 190 bytes | 878123 | 0 |
| DYN912_srf07_layout | 96 | 2186 | 407 | 2186 | 1.000000 | confirmed | records of other classes, of 73 to 190 bytes | 878123 | 0 |
| DYN912_crv06_range | 132 | 601 | 440 | 601 | 1.000000 | confirmed | the offset without its segment | 601 | 425 |
| DYN912_crv06_vertex | 16 | 96 | 32 | 96 | 1.000000 | confirmed | the poles read one number later | 96 | 0 |
| DYN912_crv06_edge | 1 | 4 | 4 | 4 | 1.000000 | candidate | the poles read one number later | 4 | 0 |
| DYN912_crv06_mesh | 13 | 67 | 55 | 54 | 0.805970 | candidate | the poles read one number later | 67 | 0 |
| DYN912_srf06_range | 17 | 104 | 88 | 104 | 1.000000 | confirmed | the offset without its segment | 104 | 35 |
| DYN912_srf06_meridian | 17 | 104 | 88 | 95 | 0.913462 | candidate | the line between U and V as the axis | 104 | 0 |
| DYN912_srf06_edge | 11 | 34 | 16 | 34 | 1.000000 | candidate | the axes U, V, W read as V, W, U | 34 | 9 |
| DYN912_srf06_edge_same_class | 8 | 68 | 60 | 68 | 1.000000 | confirmed | the axes U, V, W read as V, W, U | 68 | 0 |
| DYN912_srf07_range | 91 | 1551 | 511 | 1521 | 0.980658 | confirmed | the offset without its segment | 1551 | 124 |
| DYN912_srf07_edge | 43 | 1187 | 814 | 1187 | 1.000000 | confirmed | the direction x, y, z read as y, z, x | 1187 | 0 |
| DYN912_srf07_edge_same_class | 35 | 773 | 575 | 773 | 1.000000 | confirmed | the direction x, y, z read as y, z, x | 773 | 0 |
| DYN912_ellipse_turn | 2 | 14 | 14 | 14 | 1.000000 | candidate | the start angle added to the angle, as in e5_planar._ellipse98_points | 14 | 0 |
| DYN912_step_reference_profile | 47 | 2042 |  | 2038 | 0.998041 | confirmed | the same step, counted in records | 2042 | 1308 |
| DYN912_step_reference_edge | 287 | 8894207 |  | 8886516 | 0.999135 | confirmed | the same step, counted in records | 8894207 | 5924685 |
| DYN912_crv06_presence | 144 | 1319 |  | 144 | 0.109174 | fact |  |  |  |
| DYN912_srf06_presence | 32 | 1319 |  | 32 | 0.024261 | fact |  |  |  |
| DYN912_srf07_presence | 96 | 1319 |  | 96 | 0.072782 | fact |  |  |  |
<!-- dyn-912:claims-table:end -->

- **SRF-07, confirmed.** The law holds on 2186 of 2186 records, and on none of the 878123 other
  records of a like size. On all the 1187 edges with a plane, a cylinder or a revolution, both
  surfaces give the same points. With the direction read in another order, none does.
- **SRF-06, confirmed with one reserve.** The law holds on 209 of 209 records, where dyn-826 had
  fewer than the 30 that `confirmed` needs. The range agrees with the curve record in 104 of 104.
  All the 34 edges with a surface of another class agree too, but only 16 of them are distinct,
  so that claim stays a `candidate`. The 68 edges between two revolutions agree, with 60 distinct.
  There the two records are different, but the same function reads both.
- **CRV-06, confirmed, and the B-spline half has the better evidence.** All the 96 ends agree at a
  vertex, and 32 are distinct: 86 are of B-spline curves and 10 of Hermite curves. In most of them
  the other curve is of the same class. All the 47 surfaces that a B-spline curve sweeps have
  the mesh on them, so its inside is tested too. For Hermite curves that is only 7 of 20. The
  other 13 surfaces have too few vertices on them, so they say nothing.
- **The reference law holds** on 8886516 of 8894207 references of edges. One part has 3411576 of
  them. Another 396849 name an id that is not in the run, because a stream has gaps between runs.
- **One record is refused:** a Hermite curve of `4c6f26c2d87e`. It writes its number of knots a
  second time in a code that was not seen anywhere else.
- **The meridian law of dyn-826 is not a law.** The nine profiles that break it are all in
  `dcf614b94334`. There a curve that is not in a plane with the axis turns about it, and the edges
  of those surfaces agree. The reader does not ask for it.
- **The range law just passes.** Of 1551 extrusions, 30 [derived: 1551 - 1521] use a longer or a
  shorter part of the curve than the curve record says.

**A lead for the E5 mesh reader.** `e5_planar._ellipse98_points` and `_d2_point` add the start
angle of an ellipse to the angle. As a turn of the axes it agrees on 14 of 14 edges, and added to
the angle on none. For a circle both are the same. There are two parts with such edges, so the
label is `candidate`, and `src/catpart/geometry/` is not changed here.

## What this does NOT show

- Dev only, and only the parts that are still public. No held-out file was opened (ADR-0005).
- No fitness row moves, no STEP is written, and `l3.py` is not changed.
- Which records are the last state of the model. Most of the framed records are in runs that hold
  more than one state.
- Every profile. One on a NURBS surface, on a torus or on another extrusion is not evaluated, and
  neither is one whose plane is not in the run. Those surfaces have the law and no other check.
- The multiplicities of a B-spline curve in a run without ids. The file leaves them out, and such
  curves were only seen with two knots. A curve with more knots is refused.
- The last number of a revolution, and the number after the range of a B-spline curve whose flag
  is 1.
- Rational curves. No record with weights was seen.

## Reopen criterion (ADR-0008)

- **A law:** a record of one of the eight classes that the reader refuses, other than the one named
  above. `valid` is then below `records` in the files CSV.
- **CRV-06:** a surface swept by a Hermite curve, with a mesh near it, that is not on the mesh.
- **SRF-06, SRF-07:** an edge whose two surfaces do not agree within 1e-3 mm.

## Reproduce

```sh
python scripts/triage/build_dyn912_stored_profiles.py --measure CORPUS_ROOT
python scripts/triage/build_dyn912_stored_profiles.py --check
python -m pytest -q tests/test_stored_profiles.py
```

The measure takes about two minutes with two processes. The tests build each record from its law,
byte by byte, for each store, and plant one at both ends of a region.

## Sources

- `docs/evidence/data/dyn-912-stored-profiles-files.csv`, `-records.csv`, `-checks.csv`,
  `-distinct.csv` and `-claims.csv`
- `docs/evidence/2026-12-14-dyn-820-crv06-bspline-curves.md`
- `docs/evidence/2026-12-15-dyn-826-srf06-revolution-store.md`
- `docs/evidence/2026-12-17-dyn-852-n305-srf07-extrusion-store.md`
- `docs/evidence/2026-11-19-bulk-stream.md`
- Issues #1232, #1203, #861
