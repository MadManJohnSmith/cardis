# Evidence: SRF-06 surface of revolution in the store records (dyn-826, N-304, #830)

**Date**: 2026-12-15
**Status**: COMPLETE for the Dev census; the decode is a **candidate**
(ADR-0009): it holds on every record, but there are 22 records, fewer than
the 30 a `confirmed` law needs.
**Issue**: #830 (`N-304`, parent #826, map #798).
**Method**: `scripts/triage/dyn826_srf06_revolution_store.py` (`--check`,
`--selftest`, `--exact`); test `tests/test_dyn826_srf06_revolution_store.py`.
Read-only over the Dev corpus. `src/` is untouched.

Data committed with this note (every figure below is a cell or a row of
these CSVs):

- [`dyn-826-srf06-kinds.csv`](data/dyn-826-srf06-kinds.csv): one row per
  surface record kind referenced by a decoded face;
- [`dyn-826-srf06-d3-records.csv`](data/dyn-826-srf06-d3-records.csv): one
  row per 0xd3 record, with its layout, profile and vertex checks;
- [`dyn-826-srf06-files.csv`](data/dyn-826-srf06-files.csv): one row per Dev
  part read;
- [`dyn-826-srf06-exact-parts.csv`](data/dyn-826-srf06-exact-parts.csv): the
  exact-path cross-check, one row per Dev part;
- [`dyn-826-srf06-exact-d3-groups.csv`](data/dyn-826-srf06-exact-d3-groups.csv):
  the exact-path groups of the 0xd3 parts that lie on a 0xd3 surface;
- [`dyn-826-srf06-claims.csv`](data/dyn-826-srf06-claims.csv): the claim rows
  and their ADR-0009 labels.

## 1. Question and answer

BR4 left SRF-06 documented-open
([2026-11-17-br4-quadrics.md](2026-11-17-br4-quadrics.md) §SRF-06): a
cylinder, cone or sphere is also a surface of revolution, so the
tessellation cannot show construction history. The issue asks whether the
store has a surface record that names a profile curve and an axis.

**Answer: yes, class 0xd3.** Out of the 15 surface kinds that decoded faces
reference on Dev, two reference a curve and carry a unit axis: 0xd2 (the
extrusion, one direction) and 0xd3. Only 0xd3 also carries an orthonormal
frame (`DYN826_curve_axis_kinds`, `DYN826_curve_frame_kinds`). On all 22
0xd3 records:

- the bytes close on one 180-byte layout (`DYN826_d3_layout`, 22/22);
- the profile curve, which is a separate record, lies in one plane through
  the axis line within 1e-6 mm (`DYN826_d3_meridian`, 22/22);
- L2 mesh vertices lie on the revolved surface within 1e-3 mm for 18/22
  records (`DYN826_d3_vertex_support`).

0xd3 is rare. It appears in 6 of the 1,381 Dev parts, 4 of them L2-pass
(`DYN826_srf06_presence_dev`, `DYN826_srf06_presence_l2pass_dev`), and 5 of
those 6 parts come from one repository (`SSadayuki/B31CAADoc`).

## 2. Scope: where the surface records are

The issue says "located stores". The decoded surface records are not in the
`locate_store` bodies. They are E5 records (the `e5 0d` typed object graph of
[2026-11-22-e5-class-table.md](2026-11-22-e5-class-table.md)) in the part's
`CATPrtCont` regions. The census runs the same E5 record walker
(`grid._records`) over the located store spans of every Dev part and finds 0
records (`DYN826_e5_in_store_spans`). What those spans do hold, the BR3
`33 3X` families, is documented as curve records
([2026-11-17-br3-curves.md](2026-11-17-br3-curves.md) §2), except `33 36`,
which BR3 leaves undecoded. This census does not walk those families (§7),
so it does not rule out a surface record among them.

The population is therefore the E5 record index
(`e5_planar._record_index`, unchanged). It builds on 875 of the 1,381 Dev
parts (`DYN826_e5_index_dev`). A **face** is a class-0x00 record that passes
the face law of `e5_planar._decode_face`: two or more references and a
measured face tail. The face's first reference is its **surface record**,
and the class byte of that record is the **surface kind**. Held-out parts
were never opened. The manifest rows are filtered to `split == dev` before
any path is built.

## 3. Record-kind census

`face records` counts distinct surface records referenced by faces.
`class records` counts every record of that class in the index, including
records no face references. The length is the payload length in bytes,
including the reference tokens.

| kind | face records | files | class records | length mode (min..max) | refs | referenced classes (top) | curve ref | axis | frame |
| :--- | ---: | ---: | ---: | :--- | ---: | :--- | ---: | ---: | ---: |
| `0xc8` | 39,260 | 873 | 44,892 | 90 (90..122) | 0 | none | 0 | 2,795 | 4 |
| `0xc9` | 25,981 | 581 | 34,091 | 137 (129..137) | 0 | none | 0 | 25,976 | 4 |
| `0xca` | 1,568 | 151 | 1,823 | 185 (185..185) | 0 | none | 0 | 1,568 | 1,564 |
| `0xcb` | 1,060 | 56 | 2,528 | 153 (145..153) | 0 | none | 0 | 1 | 1 |
| `0xcc` | 1,348 | 60 | 3,128 | 201 (201..201) | 0 | none | 0 | 1,348 | 1,348 |
| `0xd2` | 134 | 32 | 144 | 85 (84..85) | 1 | 0xc0 79, 0x82 31, 0xa0 22, 0xbf 1 | 133 | 134 | 0 |
| **`0xd3`** | **16** | **6** | **22** | 184 (183..185) | 1 | 0xc0 12, 0x82 4 | **16** | **16** | **16** |
| `0xd4` | 910 | 109 | 974 | 4 (3..5) | 1 | 0xe7 908, missing 2 | 0 | 0 | 0 |
| `0xd6` | 67 | 15 | 80 | 49 (47..51) | 2 | 0xc8+0xc8 41, … | 0 | 6 | 0 |
| `0xe7` | 7,442 | 165 | 10,665 | 431 (335..54,083) | 0 | none | 0 | 31 | 0 |
| `0xf1` | 1,674 | 97 | 1,704 | 44 (34..49) | 5 | surfaces + two p-curves | 1,673 | 0 | 0 |
| `0xf2` | 8 | 2 | 8 | 67 (67..67) | 1 | 0xc8 8 | 0 | 0 | 0 |
| `0xf3` | 4 | 3 | 12 | 697 (541..853) | 0 | none | 0 | 2 | 0 |
| `0xf4` | 546 | 46 | 7,834 | 30 (24..30) | 5 | surfaces + two p-curves | 546 | 0 | 0 |
| `0xfb` | 14 | 4 | 14 | 141 (46..141) | 2 | 0xf3 + a p-curve | 14 | 0 | 0 |

Flags: **curve ref** means the record references a 3D curve record (0xc0,
0xbf, 0xc1, 0x82, 0x78) or a p-curve (0x96, 0x97, 0x98, 0x9b, 0xa0, 0xaa).
**axis** means an 8-aligned f64 triple of unit norm (`|n²−1| ≤ 1e-9`, the
`e5_planar` frame tolerance) appears after the references. **frame** means
three consecutive unit triples are orthonormal and right-handed. A record
counts toward "references a curve plus an axis" only when it has both a
curve ref and an axis. That holds for 0xd2 (133/134) and for 0xd3 (16/16),
and for no other kind. 0xf1, 0xf4 and 0xfb reference p-curves but carry no
axis. They are surface-and-p-curve records, read here only by their
reference pattern.

The kinds with no references are the known analytic records: 0xc8 plane,
0xc9 cylinder, 0xca cone, 0xcc torus (`e5_planar`), and 0xe7 the exact
B-spline surface. 0xcb sits between the cone and the torus in the class order and has
1,060 face records of 145–153 bytes. Its reading as a sphere is an
inference from the class order and is not tested here.

## 4. The 0xd3 record

Layout, measured on all 22 records (offsets after the reference token; the
reference is the profile curve):

| offset | field | reading |
| ---: | :--- | :--- |
| 0 | 3 × f64 | origin O |
| 24 / 48 / 72 | 3 × (3 × f64) | U, V, W: orthonormal, `W = U × V` (1e-9) |
| 96 | 4 × f64 | `u_min, u_max, v_min, v_max` |
| 128 | 2 × u32 | `(0, k)`: undecoded |
| 136 | f64 | scale (> 0) |
| 144 | 2 × f64 | markers `1.0, 1.0` |
| 160 | f64 | `0.0` |
| 168 | u32 | `0` |
| 172 | f64 | undecoded |

The total is 180 bytes. The payload is 183–185 bytes, depending on the
width of the reference token. The layout law (`parse_d3`) gates the frame,
the markers, ordered limits, `scale > 0` and
`(u_max − u_min) / scale ≤ 2π`. 22/22 records pass (`DYN826_d3_layout`).
The measured angle spans `(u_max − u_min) / scale` are exactly π (16
records) and 2π (6 records): `u` is an arc parameter, `angle × scale`, the
same convention as the 0xca cone.

**Profile.** The reference resolves to a 0x82 3D B-spline (8 records), to a
0xc0 curve with one 0x82 form (8), or to a 0xc0 curve with a 0xa0 or 0x98
p-curve on a 0xc8 plane (6) (`DYN826_d3_profile_evaluable`, 22/22). Two of
the 0x98 records end before a full turn. `e5_planar._ellipse98` refuses
those because it reads that word as the total. The script reads them as a
partial range with every other field law unchanged (`0x98p` in the CSV),
and does not change the shipped parser.

### 4.1 Independent checks

1. **Meridian law** (`DYN826_d3_meridian`, 22/22). The profile is
   evaluated on 257 parameters across its domain. All points lie in one
   plane through the axis line `(O, W)` within 1e-6 mm. The worst deviation
   is 6.9e-16 mm (`meridian_dev_mm`). This check uses the profile record,
   which is a different record from the one the layout law reads. A generic
   frame would not put the profile in a plane through W. The profile sits
   at azimuth 0 from U (the U–W half-plane) on the 16 0x82 records and at
   −90° (the −V side) on the 6 plane-carried records
   (`profile_azimuth_deg`).
2. **v window** (`DYN826_d3_v_window`, 22/22). `[v_min, v_max]`, read as an
   offset from the profile's first parameter, lies inside the profile
   domain. On 18 records it equals the whole domain; on 4 (the two
   0xa0 profiles and the two 0x98 records with a full-turn domain) it is
   part of it.
3. **Vertex support** (`DYN826_d3_vertex_support`, 18/22). The L2 mesh of
   the part (`export_mesh_with_faces`, unique vertices) is tested against
   the revolved profile. Over all records, 21,870 vertices lie within 1e-3
   mm (`surface_fit.TOL_MM`) inside the `v` window, and 21,337 of those
   also lie inside the `u` window read as an angle from U toward V. The
   control swaps the axis to the U line, the other axis of the plane that
   holds the profile, and finds 40. The four records with no support are
   the hair-dryer's (`4d28b245678f`) two small profiles (17.85 and 5.77
   long), stored twice. The mesh has no vertex on them. In
   `19be2c11ec1b` the u reading separates the two halves of each corner
   surface. The face-referenced half has 30–31 vertices in its window. The
   unreferenced half (the other π) has 8, which are the shared edge
   vertices. On 16/22 records the support exceeds the control
   (`DYN826_d3_axis_beats_control`). The other six are the four records
   with no support and two unreferenced halves where both counts are 8.

## 5. Cross-check against the exact path

`--exact` runs the fitness exact path on every Dev part:
`export_mesh_with_faces` and then `refine_face_groups` with its defaults, as
in `catpart.fitness.runner._exact_step_export`. Each part has a 300 s limit,
the dyn-125 cap. The run records each group that `fit_revolution_group`
turns into a `SURFACE_OF_REVOLUTION`.

| measurement | value | claim |
| :--- | ---: | :--- |
| parts that finished (29 `ExportError`, 9 timeouts) | 1,343 / 1,381 | `DYN826_exact_ran` |
| parts with ≥ 1 fitted revolution | 182 / 1,343 (1,154 groups) | `DYN826_exact_revolution_parts` |
| … of which carry a 0xd3 face surface | **2 / 182** | `DYN826_exact_revolution_with_d3` |
| 0xd3 parts with a fitted revolution | 2 / 6 | `DYN826_exact_d3_parts_revolution` |
| those fitted revolutions on a 0xd3 axis (≤ 0.5°, ≤ 0.05 mm) | **0 / 2** | `DYN826_exact_axis_agree` |
| groups of ≥ 10 points with ≥ 90 % of them on a 0xd3 surface, fitted as a revolution | **0 / 16** | `DYN826_exact_d3_groups_revolution` |

The angle and distance bins are reporting bins, not tolerances, and no
pipeline gate reads them.

The cross-check runs both ways, and both are negative:

- **Mesh to store.** `fit_revolution_group` succeeds on 182 Dev parts, and
  only 2 of them carry a 0xd3 surface. In both, the fitted axis is far from
  every 0xd3 axis: 83.8° and 0.54 mm on `19be2c11ec1b`, 67.5° and 128 mm on
  `636b13f6c12e` (`revolution_best_deg`, `revolution_best_mm`). This is the
  superset problem BR4 named. A fitted revolution is mostly a surface that
  the store writes as something else, such as a fillet band or a B-spline
  region of a one-group part, so a fitted revolution does not point to a
  0xd3 record.
- **Store to mesh** (`--exact-d3`, [`dyn-826-srf06-exact-d3-groups.csv`](data/dyn-826-srf06-exact-d3-groups.csv)).
  On the six 0xd3 parts, a refined group counts as "on 0xd3" when at least
  90 % of its points lie on a 0xd3 surface inside its u and v windows. There
  are 16 such groups with 10 or more points. 12 stay unfitted: 6 corner
  groups in `19be2c11ec1b` and the three 2,521-point head groups of each
  vessel, `5a4dcd70ac92` and `e3d4c2d11fdf`, whose profile is an ellipse.
  One became a B-spline, two became cylinders and one a plane. None became a
  revolution. Another 30 groups have fewer than 10 points and become planes
  (22) or cylinders (8). Groups that small fit those families trivially.

Read together, the exact path today neither finds the 0xd3 revolutions
(12/16 of their large groups stay unfitted) nor produces revolutions that
belong to them. A store-side read of 0xd3 would supply the surface those
unfitted groups lack. That is a lead for the owner, not a measured gain: no
fitness or exact-STEP row was run with such a read.

## 6. Claim rows and the registry

The issue's "Done when" asks for a census CSV and a claim row or a negative
note. This note delivers both CSVs and claim rows:

- `DYN826_srf06_presence_dev`: 6/1,381 Dev parts carry a 0xd3 face surface.
  The label is `candidate`.
- `DYN826_d3_layout`, `DYN826_d3_meridian`, `DYN826_d3_v_window`: 22/22
  each, all `candidate`, because each rests on fewer than 30 records.
- The exact-path rows (`DYN826_exact_*`, §5) measure today's pipeline.
  `DYN826_exact_axis_agree` and `DYN826_exact_d3_groups_revolution` are
  `negative`: the mesh fit does not recover the 0xd3 revolutions.

No registry row changes. The construct vocabulary row for SRF-06
([`brep-construct-vocabulary.csv`](data/brep-construct-vocabulary.csv))
stays as it is, and so does the L3 resolution in `catpart.fitness.l3`. L3
moves only through an accepted fitness row (ADR-0001), and a `candidate`
decode is not a landed decoder. These would move the label to `confirmed`:
30 or more 0xd3 records under the same three laws, or a held-out
measurement by the owner's fitness run (ADR-0003). The owner decides
whether the read belongs in `src/` (`e5_planar` next to `_d2_basis`) and
the exact emitter (`SURFACE_OF_REVOLUTION` from the store instead of the
mesh fit).

## 7. What this does NOT show

- **Dev only, local corpus.** All 1,381 Dev CATParts were read, with sha256
  verified. 7 Dev `.CATProduct` files are missing on this host, and the
  census does not use them. Held-out files were never opened. These counts
  are not a fitness row and do not replace the owner's run (ADR-0003).
- **Small population.** 22 records in 6 parts, 5 of them from one
  repository. No label is `confirmed`.
- **Only E5 runs.** Records outside the admitted `e5 0d` runs are not looked
  at: the a5-family frames, the BR3 `33 3X` families and the CGM bulk.
  Parts with no E5 index (506/1,381) cannot show a 0xd3 here.
- **Undecoded words.** The `(0, k)` u32 pair, the `0.0`, the u32 `0` and
  the last f64 of the 0xd3 body are not read. Why the hair-dryer stores
  each profile twice (four record pairs with the same profile and limits)
  is not explained.
- **The other kinds.** 0xcb (probably a sphere), 0xd4 (one reference to
  an 0xe7), 0xd6, 0xf1–0xf4 and 0xfb are listed with their reference
  patterns only. Their layouts are out of scope.
- **Exact-path run.** The `--exact` run ran locally (4 workers, about 50
  minutes), not on the VM. Which parts hit the 300 s limit depends on the
  host: 9 here. A census rerun with `--jobs 1` gave byte-identical census
  CSVs. The exact CSVs were not run twice. No exact STEP was emitted or
  validated: the cross-check stops at `refine_face_groups`.
- **Cargo steps.** `port/` is untouched, so the cargo and wasm steps were
  not run locally.

## Reproduce

```sh
PYTHONPATH=src python scripts/triage/dyn826_srf06_revolution_store.py \
    --corpus-root <corpus-root> --jobs 4            # census CSVs + claims
PYTHONPATH=src python scripts/triage/dyn826_srf06_revolution_store.py \
    --corpus-root <corpus-root> --jobs 4 --exact    # exact-path CSV + claims
PYTHONPATH=src python scripts/triage/dyn826_srf06_revolution_store.py \
    --corpus-root <corpus-root> --jobs 4 --exact-d3 # 0xd3 group CSV + claims
python scripts/triage/dyn826_srf06_revolution_store.py --check
python scripts/triage/dyn826_srf06_revolution_store.py --selftest
```
