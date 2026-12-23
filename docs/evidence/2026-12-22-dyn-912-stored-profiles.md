---
sources:
  - docs/evidence/data/dyn-912-stored-profiles-records.csv
  - docs/evidence/data/dyn-912-stored-profiles-files.csv
  - docs/evidence/data/dyn-912-stored-profiles-checks.csv
  - docs/evidence/data/dyn-912-stored-profiles-distinct.csv
  - docs/evidence/data/dyn-912-stored-profiles-claims.csv
  - docs/evidence/data/dyn-912-stored-profiles-all-dev-claims.csv
---
# dyn-912: one reader for stored B-spline curves, revolutions and extrusions (2026-12-22)

Issue #1232. It follows dyn-820 (CRV-06), dyn-826 (SRF-06) and dyn-852 (SRF-07).

## Question

Three L3 constructs are not `decoded` because their law lives only in triage scripts, or had
too few records: CRV-06 (B-spline curve), SRF-06 (surface of revolution) and SRF-07 (extruded
surface). Does one reader in `src/` take their records on Dev, also the ones in the length-framed
store, and do other records of the file agree with what it reads?

## Method

`src/catpart/brep/stored_profiles.py` has one function for each law. The same law reads two stores:

| record | E5 class | framed class |
|---|---|---|
| B-spline curve | `0x82` | `0x16` |
| Hermite curve (a B-spline of degree 5) | `0x78` | `0x15` |
| revolution | `0xd3` | `0x2d` |
| extrusion | `0xd2` | `0x2c` |

A payload has to have the exact length, finite numbers, knots that grow, limits in order, and
unit and orthogonal axes within 1e-9. Any other payload is refused. A frame of more than 1 MiB is
not read, and neither is a curve of more than 4096 knots.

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
  range than the edge. The control is wrong on both surfaces when one function reads both;
- **sense** and **zero**: the same edges of a revolution against two more wrong readings, the angle
  with the other sign and the angle measured from U. Only edges where the two readings differ are
  cases;
- **vertex**: the end of a curve against another curve at the same vertex. Copies do not count. The
  vertices where another law gives the second point count apart;
- **mesh**: vertices of the mesh on a surface that a stored curve sweeps. An empty mesh is not a
  case;
- **meridian**: the profile of a revolution in one plane with the axis.

The bars are the ones that exist: 1e-3 mm (`surface_fit.TOL_MM`), 1e-6 mm (dyn-140), 1e-9 for
frames and ranges, and 0.98 on 30 cases for `confirmed` (ADR-0009). Many Dev parts are copies or
versions of others, and copies are not more evidence. So the 0.98 is for the distinct cases too, and
a distinct case holds when all its copies do. A case where the control holds as well says nothing,
so 30 distinct ones have to hold where the control does not. The column `control fails` counts them.
The laws of the two curve records and the last claim of the range of SRF-07 have no control. For the
first two the 30 are the distinct ones that hold, and what tests a curve is the other claims.

## Result

<!-- dyn-912:records-table:begin (written by the builder from the CSV; do not edit) -->
| record | store | parts | records | keep the law |
|---|---|---:|---:|---:|
| B-spline curve | E5 | 54 | 149 | 149 |
| B-spline curve | framed, ids | 7 | 10 | 10 |
| B-spline curve | framed, no ids | 6 | 90 | 90 |
| Hermite curve | E5 | 56 | 69 | 69 |
| Hermite curve | framed, ids | 2 | 2 | 1 |
| Hermite curve | framed, no ids | 21 | 128 | 128 |
| revolution | E5 | 8 | 26 | 26 |
| revolution | framed, ids | 0 | 0 | 0 |
| revolution | framed, no ids | 24 | 183 | 183 |
| extrusion | E5 | 41 | 164 | 164 |
| extrusion | framed, ids | 21 | 161 | 161 |
| extrusion | framed, no ids | 35 | 1862 | 1862 |
<!-- dyn-912:records-table:end -->

<!-- dyn-912:claims-table:begin (written by the builder from the CSV; do not edit) -->
| claim | parts | cases | hold | rate | distinct | distinct hold | control fails | label | control | control cases | control holds |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|---:|---:|
| DYN912_files_read | 1319 | 1381 | 1319 | 0.955105 |  |  |  | fact |  |  |  |
| DYN912_crv06_layout_bspline | 67 | 249 | 249 | 1.000000 | 210 | 210 |  | confirmed |  |  |  |
| DYN912_crv06_layout_hermite | 78 | 199 | 198 | 0.994975 | 178 | 177 |  | confirmed |  |  |  |
| DYN912_srf06_layout | 32 | 209 | 209 | 1.000000 | 135 | 135 | 135 | confirmed | records of other classes, of 73 to 190 bytes | 878123 | 0 |
| DYN912_srf07_layout | 97 | 2187 | 2187 | 1.000000 | 408 | 408 | 408 | confirmed | records of other classes, of 73 to 190 bytes | 878123 | 0 |
| DYN912_crv06_range_bspline | 59 | 237 | 237 | 1.000000 | 160 | 160 | 64 | confirmed | the offset without its segment | 237 | 130 |
| DYN912_crv06_range_hermite | 73 | 364 | 364 | 1.000000 | 280 | 280 | 58 | confirmed | the offset without its segment | 364 | 295 |
| DYN912_crv06_vertex_bspline | 15 | 86 | 86 | 1.000000 | 24 | 24 | 19 | candidate | the poles read one number later | 86 | 10 |
| DYN912_crv06_vertex_hermite | 1 | 10 | 10 | 1.000000 | 8 | 8 | 8 | candidate | the poles read one number later | 10 | 0 |
| DYN912_crv06_other_law_bspline | 0 | 0 | 0 |  | 0 | 0 | 0 | unknown | the poles read one number later | 0 | 0 |
| DYN912_crv06_other_law_hermite | 1 | 6 | 6 | 1.000000 | 6 | 6 | 6 | candidate | the poles read one number later | 6 | 0 |
| DYN912_crv06_edge_bspline | 1 | 4 | 4 | 1.000000 | 4 | 4 | 4 | candidate | the poles read one number later | 4 | 0 |
| DYN912_crv06_edge_hermite | 0 | 0 | 0 |  | 0 | 0 | 0 | unknown | the poles read one number later | 0 | 0 |
| DYN912_crv06_mesh_bspline | 3 | 47 | 47 | 1.000000 | 47 | 47 | 47 | confirmed | the poles read one number later | 47 | 0 |
| DYN912_crv06_mesh_hermite | 4 | 8 | 7 | 0.875000 | 6 | 5 | 5 | candidate | the poles read one number later | 8 | 0 |
| DYN912_srf06_range | 17 | 104 | 104 | 1.000000 | 88 | 88 | 63 | confirmed | the offset without its segment | 104 | 35 |
| DYN912_srf06_meridian | 17 | 104 | 95 | 0.913462 | 88 | 79 | 79 | candidate | the line between U and V as the axis | 104 | 0 |
| DYN912_srf06_edge | 11 | 34 | 34 | 1.000000 | 16 | 16 | 11 | candidate | the axes U, V, W read as V, W, U | 34 | 9 |
| DYN912_srf06_edge_same_class | 8 | 68 | 68 | 1.000000 | 60 | 60 | 0 | candidate | the axes U, V, W read as V, W, U | 68 | 68 |
| DYN912_srf06_sense | 11 | 25 | 25 | 1.000000 | 11 | 11 | 11 | candidate | the angle with the other sign | 25 | 0 |
| DYN912_srf06_sense_same_class | 0 | 0 | 0 |  | 0 | 0 | 0 | unknown | the angle with the other sign | 0 | 0 |
| DYN912_srf06_zero | 7 | 16 | 16 | 1.000000 | 6 | 6 | 6 | candidate | the angle measured from the U axis, as in dyn-826 | 16 | 0 |
| DYN912_srf06_zero_same_class | 0 | 0 | 0 |  | 0 | 0 | 0 | unknown | the angle measured from the U axis, as in dyn-826 | 0 | 0 |
| DYN912_srf07_range | 91 | 1551 | 1521 | 0.980658 | 511 | 486 | 459 | candidate | the offset without its segment | 1551 | 124 |
| DYN912_srf07_range_longer | 9 | 30 | 22 | 0.733333 | 25 | 22 |  | candidate |  |  |  |
| DYN912_srf07_edge | 43 | 1187 | 1187 | 1.000000 | 814 | 814 | 814 | confirmed | the direction x, y, z read as y, z, x | 1187 | 0 |
| DYN912_srf07_edge_same_class | 35 | 773 | 773 | 1.000000 | 575 | 575 | 0 | candidate | the direction x, y, z read as y, z, x | 773 | 773 |
| DYN912_ellipse_turn | 2 | 14 | 14 | 1.000000 | 14 | 14 | 14 | candidate | the start angle added to the angle, as in e5_planar._ellipse98_points | 14 | 0 |
| DYN912_step_reference_profile | 47 | 2042 | 2038 | 0.998041 |  |  |  | confirmed | the same step, counted in records | 2042 | 1308 |
| DYN912_step_reference_edge | 287 | 8894207 | 8886516 | 0.999135 |  |  |  | confirmed | the same step, counted in records | 8894207 | 5924685 |
| DYN912_repeated_ids | 11 | 1319 | 11 | 0.008340 |  |  |  | fact |  |  |  |
| DYN912_crv06_presence | 145 | 1319 | 145 | 0.109932 |  |  |  | fact |  |  |  |
| DYN912_srf06_presence | 32 | 1319 | 32 | 0.024261 |  |  |  | fact |  |  |  |
| DYN912_srf07_presence | 97 | 1319 | 97 | 0.073541 |  |  |  | fact |  |  |  |
<!-- dyn-912:claims-table:end -->

- **SRF-07 stands on its edges.** The law holds on 2187 of 2187 records, and on none of the 878123
  other records of a like size. On all the 1187 edges with a surface of another class both surfaces
  give the same points, and 814 of them are distinct. With the direction read in another order, none
  does. The 773 edges between two extrusions agree too, but there the wrong direction also agrees on
  all, so they do not test it.
- **The range of SRF-07 is only a `candidate`.** It is the used range of the curve record in 1521 of
  1551 extrusions, but in 486 of 511 distinct ones, which is under 0.98. The 25 distinct ones that
  differ are in 9 parts. In 22 of them the surface has all the used range of its curve and more. In
  the other 3 it has only a part of it. So the range that counts is the one of the surface.
- **SRF-06: the law of the record is confirmed, and the angle has little evidence.** The law holds on
  209 of 209 records, where dyn-826 had fewer than the 30 that `confirmed` needs. The range agrees
  with the curve record in 104 of 104. All the 34 edges with a surface of another class agree. But
  the wrong axes also agree on 9 of them, so only 25 say something, and 11 of these are distinct. The
  sense of the turn rests on the same number, 25 edges and 11 distinct. That the angle is 0 at the
  profile rests on 16 edges, and only 6 are distinct. The 68 edges between two revolutions agree, but
  they agree with the wrong axes, the other sense and the other zero too. They test the profile and
  no more.
- **CRV-06, B-spline curves: the mesh is the independent evidence.** All the 47 surfaces that a
  B-spline curve sweeps have the mesh on them, so the inside of the curve is tested. They come from
  3 parts. The 4 edges agree too. The 86 ends at a vertex, 24 of them distinct, say less: each one
  only meets another stored 3D curve, which the same module reads. None meets a p-curve that could
  be evaluated.
- **CRV-06, Hermite curves: the law is confirmed, and there are few points outside it.** All the 10
  ends at a vertex agree. In 6 of them another law gives the second point, all in one part. The mesh
  is on 7 of 8 surfaces, and 5 of the 7 are distinct. The eighth is in `4f0dcd4a52d2`. It is the face
  of a second body, and the mesh of that part ends before it, so the mesh does not have that body.
  Another 14 surfaces are in 7 parts whose mesh export gives no vertex, so there was nothing to
  compare.
- **The reference law holds** on 8886516 of 8894207 references of edges. One part has 3411576 of
  them. Another 396849 name an id that is not in the run. A stream has gaps between runs, and that
  can explain the ids before the first one of the run or after its last one. It does not explain the
  28747 [derived: the note of `DYN912_step_reference_edge`] that are between them. If those count as
  failures the rate is still 0.996.
- **Ids can repeat.** In `da0802ee47c7` 166 E5 records have the id of one before them. The reader
  gives the two records of that part that have one of the eight classes. The checks follow no
  reference there. In 10 parts ids repeat inside a framed run without ids, in
  805 [derived: the note of `DYN912_repeated_ids`] records. There the checks use the last record with
  that id.
- **One record is refused:** a Hermite curve of `4c6f26c2d87e`. It writes its number of knots a
  second time in a code that was not seen anywhere else.
- **The meridian law of dyn-826 is not a law.** The nine profiles that break it are all in
  `dcf614b94334`. There a curve that is not in a plane with the axis turns about it, and the edges
  of those surfaces agree. The reader does not ask for it.

## On all the Dev parts

The other 62 Dev parts are on another machine, with their own sha256. The agent `claude` ran the
measure there on all 1381 parts, with the first version of this builder and the two corrections
below. Its claims are in `dyn-912-stored-profiles-all-dev-claims.csv`. That version gives a label to
the cases and not to the distinct ones, so only the counts are used here.

- **Every law of a surface holds:** 2705 of 2705 extrusions and 355 of 355 revolutions. So do 214 of
  215 Hermite curves. The one that is refused is the one named above.
- **The range of SRF-07 is a `candidate` there too:** 1805 of 1848.
- **Four edges break SRF-07.** They are in the
  [review of `claude`](https://github.com/MadManJohnSmith/cardis/pull/1248#issuecomment-7978478384),
  and they were not measured again here, because this machine does not have the part. On 1268 of
  1272 edges with a surface of another class both surfaces agree. The other four are the edges
  3558546, 3558563, 3558571 and 3558585 of `4558990e1366`. Both surfaces agree at the start of the
  edge, and they are 142.84 mm apart at its end, which is twice its length. Each one joins the
  p-curve that an earlier edge has on the plane to a later extrusion, whose direction is the
  opposite one. The earlier edges agree. It is not known which of the two the model uses. The rate
  is over 0.98, so the law stays `confirmed`, and this is an open point.

That run found two errors in the reader, and both are corrected here:

- **An id can have four bytes.** `70d6aabc39b6` has ids over 2^24, and all its 65 extrusions were
  refused for that.
- **The fifth number of the wide lane of a Hermite curve is the knot where segment 1 starts**, and
  not a 0. Three curves of `321f6e7c8683` and `f41155d2d1eb` have a 2 there.

**A lead for the E5 mesh reader.** `e5_planar._ellipse98_points` and `_d2_point` add the start
angle of an ellipse to the angle. As a turn of the axes it agrees on 14 of 14 edges, and added to
the angle on none. For a circle both are the same. There are two parts with such edges, so the
label is `candidate`, and `src/catpart/geometry/` is not changed here.

## What this does NOT show

- Dev only, and only the parts that are still public. No held-out file was opened (ADR-0005).
- No STEP is written. The rows of `l3.py` cite the presence claims of this note, and no other.
- That a revolution turns in the right sense from the right place on every part. See the few edges
  above.
- Which records are the last state of the model. Most of the framed records are in runs that hold
  more than one state.
- Every profile. One on a NURBS surface, on a torus or on another extrusion is not evaluated, and
  neither is one whose plane is not in the run. Those surfaces have the law and no other check.
- The multiplicities of a B-spline curve in a run without ids. The file leaves them out, and such
  curves were only seen with two knots. A curve with more knots is refused.
- The last number of a revolution, and the number after the range of a B-spline curve whose flag
  is 1.
- Rational curves. No record with weights was seen.
- A B-spline curve whose segment 1 does not start at the first knot. The record has a place for that
  number, it was always 0, and any other is refused.

## Reopen criterion (ADR-0008)

- **A law:** a record of one of the eight classes that the reader refuses, other than the one named
  above. `valid` is then below `records` in the files CSV.
- **CRV-06:** a surface swept by a Hermite curve, with the mesh of its own body, that is not on it.
- **SRF-06, SRF-07:** an edge whose two surfaces do not agree within 1e-3 mm. The four of
  `4558990e1366` already meet this. They are left as an open point, because they are 4 of 1272 and it
  is not known if the model uses them, so only a fifth one opens the note by itself. If the model
  does use those extrusions, the direction of SRF-07 is not the whole law.
- **The angle of SRF-06:** 30 distinct edges with a surface of another class where the other sense, or
  the other zero, gives other points. That would confirm it or refuse it.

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
  `-distinct.csv`, `-claims.csv` and `-all-dev-claims.csv`
- `docs/evidence/2026-12-14-dyn-820-crv06-bspline-curves.md`
- `docs/evidence/2026-12-15-dyn-826-srf06-revolution-store.md`
- `docs/evidence/2026-12-17-dyn-852-n305-srf07-extrusion-store.md`
- `docs/evidence/2026-11-19-bulk-stream.md`
- Issues #1232, #1203, #861
