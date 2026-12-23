---
sources:
  - docs/evidence/data/dyn-909-e5-laws.csv
  - docs/evidence/data/dyn-909-e5-bodies.csv
  - docs/evidence/data/dyn-909-exports.csv
---
# dyn-909: E5 fillets on cylinders and spheres, and the angle words of cones and ellipses (2026-12-23)

Issues #1237 (child of #820) and #1214 (child of #829).

## Question

`03212512bd13` (`SP02_BETA_Support-Servo-Para`) was the last part of #820. Its
E5 body has fillets that no law read ([dyn-862](2026-12-21-dyn-862-n250-f1-kind2-route.md)).
Which laws does it need, do they hold in the other Dev files, and what do they change?

#1214 says that `e5_planar` reads the angle of a cone record as the wrong one. Is that so?

## Method and reproduce

Each law is evaluated at the ends of the edges that use it. The result is compared
with the point that **another** form of the same vertex gives, a straight form on a
plane or on a cylinder. So no law is compared with itself. This matters: the point that
the decoder takes for a vertex can come from a cone, and against that point the old
reading of the cones looked right.

The limit is 1e-5 mm, or 2e-7 of the coordinate if that is more. It is only for the
count. No tolerance of the decoder changes.

`--base-src` is `src/` at `27259aa2`, the head of #1201 that this work stands on. The
scan read 1,319 of the 1,381 Dev parts. The other files are not public any more in the
version of the manifest.

```sh
python scripts/triage/build_dyn909_e5_laws.py --scan --corpus-root <corpus> --base-src <base>/src
python scripts/triage/build_dyn909_e5_laws.py --check
```

## Result

**Two parts get a mesh, and none loses one.** The other two rows are parts that had a
mesh: `7defbc3a9392` loses some triangles that went across a bore, and `3d9e3fe61afd`
changes only in the last bits of an ellipse.

<!-- dyn-909:exports:begin (written by the builder from the CSV; do not edit) -->
| sha12 | path | before | after | triangles | closed | volume_mm3 |
|---|---|---|---|---|---|---|
| 03212512bd13 | CATIA/CATIA_vol/SP02_BETA/SP02_BETA_Support-Servo-Para.CATPart | empty-mesh | mesh | 1356 | true | 20373.96 |
| 3d9e3fe61afd | sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiUdfFor2DProfileContouringInstance.CATPart | mesh | mesh | 688 | true | 90673.69 |
| 5983e0b638d3 | sample/CAAMechanicalModeler.edu/CAAMechanicalModelerEduRscCNext.m/src/CNext/resources/graphic/PadFillet.CATPart | missing-geometry-store | mesh | 684 | true | 116155.68 |
| 7defbc3a9392 | sample/CAAAssemblyUI.edu/CNext/resources/graphic/Jack_Frame.CATPart | mesh | mesh | 988 | true | 68418.54 |
<!-- dyn-909:exports:end -->

`5983e0b638d3` (`PadFillet`) is one of the parts of #810, which waits for the owner.
Nothing here is about that part: the early B-rep reader gives its records to this same
decoder. In the body of `03212512bd13` every vertex is within 4.7e-6 mm of the surface
of its face. `5983e0b638d3` is a box with rounded edges, and its volume is 0.13 % under the
exact one [derived: 100 x 60 x 20 mm with a radius of 5 mm gives 116304.6 mm3], because a
flat triangle cuts a round edge.

### The laws

<!-- dyn-909:laws:begin (written by the builder from the CSV; do not edit) -->
| law | points | within_limit | within_1e-3_mm | farther | parts |
|---|---|---|---|---|---|
| cone, angle from the axis (before) | 288 | 0 | 0 | 288 | 34 |
| cone, angle from the plane across | 288 | 288 | 0 | 0 | 34 |
| cone, scale word is the middle radius | 127 | 103 | 0 | 24 | 64 |
| cone, the same with the old angle | 127 | 0 | 0 | 127 | 64 |
| ellipse, angle is the start (before) | 41 | 0 | 0 | 41 | 3 |
| ellipse, angle is the tilt | 41 | 41 | 0 | 0 | 3 |
| end that only the curve keys | 428 | 424 | 4 | 0 | 75 |
| fillet on a cylinder | 1705 | 1689 | 16 | 0 | 50 |
| fillet on a sphere | 176 | 172 | 4 | 0 | 27 |
| fillet on a torus | 369 | 361 | 8 | 0 | 43 |
| form that runs down along its edge | 65089 | 64126 | 830 | 133 | 569 |
| spline with a trimmed range | 7707 | 0 | 0 | 0 | 153 |
<!-- dyn-909:laws:end -->

- **Fillets (`0xf1`).** The kind names the surface of the first reference: 1 is a
  cylinder, 2 a torus and 3 a `0xcb` sphere. On the sphere both parameters are arc lengths.
- **Cones (`0xca`).** #1214 is right. The stored angle is the one between the wall and
  the plane across the axis. The table leaves out the points where both readings agree
  (half of a right angle, or no height). The record says it a second time: its scale word is the
  radius in the middle of its limits. That does not hold in every record, and the ones
  that fail it fail it with both readings.
- **Ellipses (`0x98`).** The word that was read as the angle of the start is the tilt of
  the first axis, and the next two words are the start and the end. The session of #861
  found this, and it is the same here.
- **An edge can run down its form**, so the value at its start is the larger one. And one
  end can carry only the value of the curve, when it is an end of the form. Before, the
  decoder took the whole range of the form in both cases.
- **A spline (`0xa0`) can use a part of its range.** The last two words say which. The
  table counts those records, and does not compare them with a point.

### More closed bodies

These laws let the decoder close more E5 bodies. No body is lost. Most of these parts
already have a mesh from the display facets of the file, and that mesh stays the one that
is exported, so L2 does not move with them. It gives a check: the facets are another copy
of the same shape.

<!-- dyn-909:bodies:begin (written by the builder from the CSV; do not edit) -->
| change | parts |
|---|---|
| changed | 16 |
| gained | 48 |
| same shape, last bits | 4 |
<!-- dyn-909:bodies:end -->

In most rows of `dyn-909-e5-bodies.csv` the two volumes differ by about one percent or
less, and the two boxes agree. A cone or a torus of the facets has other steps than this
one. Where the volumes are far apart, the facets are open (`export_open_edges`), or they
hold more bodies than the one that this decoder takes. In `5a43f2f9e07e`, for example, the
facets are three closed bodies, and the outer one has the volume of the E5 body.

## What this does NOT show

- The rows farther than 1e-3 mm of the forms that run down: the decoder tries that range
  and then compares the ends with the vertices of the part, so a wrong one is refused.
  Their cause is not known.
- Exact STEP: neither of the two new parts is exact yet. `03212512bd13` stops at
  `unfitted-faces` and `5983e0b638d3` at `edge-spline-exceeded`. `7defbc3a9392` is still
  exact with the official check. [derived: single runs of `exact_step_emitter.py --validate`]
- dyn-820 and n254 counted cones with the old angle, and dyn-826 and dyn-852 ellipses with
  the old reading. Their CSVs stay as they were measured. The two scripts for ellipses keep
  the old reading under its own name, so that they give the same rows.
- A strip between two torus fillets is still one flat step across the tube, so its middle
  is off the torus: up to 15.99 mm in `161c93cab0ca` and `b4011ed92ecc` (tube of 50 mm),
  1.31 mm in `51ec64afaa8f` and `933fbef3bc22`, 0.32 mm in `3ddf27f7b9f0` and 0.15 mm in
  `ea2c21b75376`. Those meshes are not the ones that are exported: the display facets are.
  The strip can not just be refused, because `b90b748115f4` passes L2 with one.
  [derived: independent review of the pull request, distance of the triangles to the torus]
- 62 Dev parts are not in this scan. The L2 comparison on all Dev is the one of the pull request.

## Reopen criterion (ADR-0008)

Reopen if a file has a cone or an ellipse whose ends agree only with the old reading, or
if a part that gets its mesh here differs from another copy of its shape.

## Sources

- `docs/evidence/data/dyn-909-e5-laws.csv`, `docs/evidence/data/dyn-909-e5-bodies.csv` and
  `docs/evidence/data/dyn-909-exports.csv` (generated)
- `scripts/triage/build_dyn909_e5_laws.py`
- `tests/test_e5_fillet_body.py` and `tests/test_e5_cone_angle.py`
